"""What the broker kept from the last run: read as data, taken back, or withdrawn.

Nothing the broker holds is trusted: a message that cannot be read is set aside alone and
counted, and the tracker keeps only the values the contract allows.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

import aiomqtt

from ..links.link import Session
from ..links.mqtt import clear, read_kept
from .addresses import FOLLOW, SLOTS, colon, normalize, parse_slot
from .capture import CaptureError
from .contract import HOME, Contract
from .narrator import Narrator
from .publisher import Publisher
from .state import State
from .tracker import Change, Kind

_LOGGER = logging.getLogger(__name__)
# The slots, as the last part of their topic: nothing else names one, whatever reads as a digit.
_SLOT_NUMBERS = {str(n): n for n in range(1, SLOTS + 1)}


@dataclass(slots=True)
class Retained:
    """What the broker kept from the last run, as it was read: nothing of it is trusted yet.

    ``seen_clients`` and ``seen_radios`` name every client and radio the broker holds a
    message for, readable or not: one that is not taken back is withdrawn from the broker.
    """

    slots: dict[int, frozenset[str]] = field(default_factory=dict)
    follow: frozenset[str] | None = None
    clients: dict[str, dict[str, object]] = field(default_factory=dict)
    present: dict[str, bool] = field(default_factory=dict)
    radios: dict[str, dict[str, object]] = field(default_factory=dict)
    measures: dict[str, dict[str, object]] = field(default_factory=dict)
    seen_clients: set[str] = field(default_factory=set)
    seen_radios: set[str] = field(default_factory=set)
    # Messages that could not be read, and whether the reading was cut by its longest delay.
    set_aside: int = 0
    cut: bool = False


class Memory:
    """What the listener remembers from one run, and from one session, to the next."""

    def __init__(self, state: State, publisher: Publisher, narrator: Narrator) -> None:
        self._state = state
        self._publisher = publisher
        self._narrator = narrator

    async def restore(self, session: Session) -> list[Change]:
        """Take back the slots, the radio to follow, the clients and the radios the broker kept from the last run.

        A client or a radio the broker holds a message for and that is not taken back (a time
        that cannot be one, an access point that is no address, attributes that cannot be read)
        is withdrawn from the broker: left there, a client the last run left present would read
        as present for good.

        Returns the removals of the radios kept for BSSIDs no longer declared.
        """
        contract, tracker = self._state.require_contract(), self._state.tracker
        found = await _read_retained(session, contract, [
            f"{contract.base}/bssids/+",
            contract.follow_topic,
            f"{contract.base}/client/+/attributes",
            f"{contract.base}/client/+/state",
            f"{contract.base}/radio/+/attributes",
            f"{contract.base}/radio/+/measures",
        ])
        self._take_back(found)
        self._narrator.take_back()
        removals = self._apply_restored()
        # Whatever was read and is not known now is withdrawn, with what was forgotten offline.
        withdrawn = 0
        for kind, seen, known in ((Kind.CLIENT, found.seen_clients, tracker.clients), (Kind.RADIO, found.seen_radios, tracker.radios)):
            for address in sorted(seen - known.keys() - {change.key for change in removals if change.kind is kind}):
                self._publisher.removals[kind, address] = None
                withdrawn += 1
        # The channel plan started before the broker answered, with nothing declared: it is told
        # that the BSSIDs and the radio to follow are back, or it would wait out its idle delay.
        self._state.plan_changed.set()
        _LOGGER.info("Restored %d slots, %d clients and %d radios from the broker",
                     len(found.slots), len(tracker.clients), len(tracker.radios))
        if found.set_aside or withdrawn or found.cut:
            _LOGGER.warning("Retained messages not taken back: unreadable=%d, withdrawn=%d, cut_short=%s",
                            found.set_aside, withdrawn, found.cut)
        return removals

    async def forget_withdrawn(self, session: Session) -> None:
        """Forget the clients removed from Network Center while this listener had no session.

        The command to forget them is not retained and was lost, but their messages were cleared
        from the broker. A client the broker had received and holds no more was therefore
        removed: announced again from memory, it would come back without having been heard. One
        that is still there is met again at its next frame. A broker that lost everything,
        the BSSID lists included, says nothing: all is then announced again.
        """
        if not self._publisher.received:
            return
        contract = self._state.require_contract()
        found = await _read_retained(session, contract, [f"{contract.base}/bssids/+", f"{contract.base}/client/+/state"])
        if found.cut or not found.slots:
            return
        gone = sorted((self._publisher.received & self._state.tracker.clients.keys()) - found.seen_clients)
        for mac in gone:
            self.drop_client(mac)
            # Cleared once more: whatever is left of it goes too.
            self._publisher.removals[Kind.CLIENT, mac] = None
        if gone:
            _LOGGER.info("Forgot clients removed from Network Center while the broker was out of reach: count=%d", len(gone))

    def drop_client(self, mac: str) -> None:
        """Erase one client from the memory of the listener, its number and its place in the log included."""
        self._state.tracker.forget(mac)
        self._publisher.received.discard(mac)
        self._narrator.forget(mac)

    def _take_back(self, found: Retained) -> None:
        """Hand what was read to the tracker, which keeps only what the contract allows."""
        state = self._state
        now, wall_now = state.time.now(), state.time.wall()
        for number, bssids in found.slots.items():
            state.slots[number - 1] = bssids
        if found.follow is not None:
            state.follow = found.follow
        for address, attributes in found.radios.items():
            state.tracker.restore_radio(address, attributes, now, wall_now)
        for address, told in found.measures.items():
            state.tracker.restore_measures(address, told)
        for address, attributes in found.clients.items():
            state.tracker.restore_client(address, attributes, now, found.present.get(address), wall_now)

    def _apply_restored(self) -> list[Change]:
        """Apply the slots taken back; slots the capture cannot take are given up, and nothing is declared."""
        try:
            return self._state.apply_declared()
        except CaptureError:
            _LOGGER.warning("The BSSID lists taken back were refused by the capture; nothing is declared until they are written again")
            self._state.slots = [frozenset()] * SLOTS
            return self._state.apply_declared()


async def _read_retained(session: Session, contract: Contract, topics: list[str]) -> Retained:
    """Read what the broker kept under ``topics``, each message sorted or set aside alone."""
    messages, cut = await session.read_kept(topics)
    found = Retained(cut=cut)
    for topic, payload in messages:
        try:
            _sort(found, topic.removeprefix(contract.base + "/").split("/"), payload.decode("utf-8", errors="replace"))
        except Exception:  # noqa: BLE001 - whatever a retained message holds, it is set aside alone
            found.set_aside += 1
    return found


def _sort(found: Retained, parts: list[str], payload: str) -> None:
    """Sort one retained message into ``found``; a message that says nothing usable is left out."""
    if len(parts) == 2 and parts[0] == "bssids":
        number = _SLOT_NUMBERS.get(parts[1])
        if number is not None and (parsed := parse_slot(payload)) is not None:
            found.slots[number] = parsed
        return
    if parts == [FOLLOW]:
        found.follow = parse_slot(payload) or frozenset()
        return
    if len(parts) != 3 or not payload or len(parts[1]) != 12 or (address := normalize(colon(parts[1]))) is None:
        return
    kind, leaf = parts[0], parts[2]
    if kind == "client":
        # Known to the broker from here on, readable or not.
        found.seen_clients.add(address)
        if leaf == "state":
            found.present[address] = payload == HOME
        elif leaf == "attributes" and isinstance(attributes := json.loads(payload), dict):
            found.clients[address] = attributes
    elif kind == "radio":
        found.seen_radios.add(address)
        if leaf in ("attributes", "measures") and isinstance(told := json.loads(payload), dict):
            (found.radios if leaf == "attributes" else found.measures)[address] = told


async def withdraw(client: aiomqtt.Client, contract: Contract) -> int:
    """Clear from the broker every message a listener retained; returns how many topics were cleared.

    What the listener retained is read under its own topics; the discovery of each client and
    radio found there, and of its own entities, is cleared with it, and so is every discovery
    message the broker holds for this listener and lets it read: an entity whose announcement
    was interrupted after its discovery has no other message. A broker that only lets the
    listener write its discovery sends nothing for that filter: the discovery of what the
    listener retained is then cleared from its topics.
    """
    topics = {topic for topic, _payload in contract.own_configs()}
    kept, _cut = await read_kept(client, [f"{contract.base}/#", contract.discovery_filter])
    for topic, _payload in kept:
        topics.add(topic)
        parts = topic.removeprefix(contract.base + "/").split("/")
        if len(parts) == 3 and len(parts[1]) == 12 and (address := normalize(colon(parts[1]))) is not None:
            if parts[0] == "client":
                topics.update(contract.client_removal(address))
            elif parts[0] == "radio":
                topics.update(contract.radio_removal(address))
    return await clear(client, topics)
