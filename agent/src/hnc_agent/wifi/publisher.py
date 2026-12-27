"""What the Wi-Fi listener publishes: its own state, and every change of a client or of a radio."""

from __future__ import annotations

import asyncio

from ..core import logs
from ..links.link import Link
from .addresses import SLOTS, slot_text
from .contract import (
    HOME,
    NOT_HOME,
    client_attributes,
    health_payload,
    info_payload,
    radio_attributes,
    radio_measures,
    radio_state,
)
from .state import State
from .tracker import Action, Change, Kind

# The frames a minute are told again when they moved by this share of what was told, and by
# at least this many: a steady listener publishes nothing, each publication being a state
# write in Home Assistant's Recorder.
_RATE_STEP, _RATE_FLOOR = 0.2, 20


class Publisher:
    """The messages of the listener, one change at a time, until the broker has them all."""

    def __init__(self, state: State, link: Link) -> None:
        self._state = state
        self._link = link
        # One change is published at a time: the messages of a removal and those of an announcement
        # of the same client or radio never interleave, whichever loop asked for them.
        self._one_at_a_time = asyncio.Lock()
        # The removals the broker has not received yet, in order: a client or a radio forgotten
        # while no broker was connected stays to remove, or its entity would outlive it.
        self.removals: dict[tuple[Kind, str], None] = {}
        # The clients whose announcement the broker acknowledged: one it holds no more was removed.
        self.received: set[str] = set()
        # The clients and radios one of whose messages the broker did not acknowledge: they
        # are published again, whole, until it does.
        self.unsent: dict[tuple[Kind, str], None] = {}
        # The health last published: frames and drops a minute, clients heard.
        self._health_told: tuple[int, int, int] | None = None
        # The level of the log last published: it is also set for the whole agent, from Network Center.
        self._level_told: str | None = None

    async def publish(self, topic: str, payload: str) -> bool:
        """Publish one retained message; whether the broker received it."""
        return await self._link.publish(topic, payload)

    def new_session(self) -> None:
        """Everything is about to be announced again: nothing is left to publish again from the last session."""
        self.unsent.clear()
        self._health_told = None

    async def announce_all(self) -> None:
        """The discovery and the state of the listener, then every radio and every client it knows."""
        contract = self._state.require_contract()
        for topic, payload in contract.own_configs():
            await self.publish(topic, payload)
        await self.publish(contract.analysis_topic, self._state.analysis_told)
        await self.level(always=True)
        await self.health(always=True)
        for n in range(1, SLOTS + 1):
            await self.publish(contract.slot_topic(n), slot_text(self._state.slots[n - 1]))
        await self.publish(contract.follow_topic, slot_text(self._state.follow))
        for bssid, radio in list(self._state.tracker.radios.items()):
            if radio.announced:
                await self.change(Change(Kind.RADIO, bssid, Action.ANNOUNCE))
            if radio.load_announced or radio.signal_announced:
                await self.change(Change(Kind.RADIO, bssid, Action.MEASURES_ANNOUNCE))
        for mac in list(self._state.tracker.clients):
            await self.change(Change(Kind.CLIENT, mac, Action.ANNOUNCE))
        await self.info()

    async def change(self, change: Change) -> None:
        """Publish one change, whole, before the next one starts.

        The capture, the clock and the broker session each ask for changes. Without an order
        between them, a client heard again while its removal was being published had its
        announcement cleared by the end of that removal, or the removal found its own entry
        gone. Changes are therefore published one at a time, in the order they were asked.
        """
        async with self._one_at_a_time:
            received = await self._send(change)
        if not received and change.action is not Action.REMOVE and self._link.connected:
            # The session holds, and the broker did not acknowledge: published again at the next tick.
            self.unsent[change.kind, change.key] = None

    async def _send(self, change: Change) -> bool:
        """Publish the messages of one change; whether the broker received them all."""
        if change.action is Action.REMOVE:
            await self._send_removal(change)
            return True
        if change.action is Action.ANNOUNCE:
            # Heard again: its messages replace the ones a removal still waiting would have cleared.
            self.removals.pop((change.kind, change.key), None)
        messages = self._client_messages(change) if change.kind is Kind.CLIENT else self._radio_messages(change)
        received = all([await self.publish(topic, payload) for topic, payload in messages])
        if messages and received and change.kind is Kind.CLIENT and change.action is Action.ANNOUNCE:
            self.received.add(change.key)
        return received

    async def _send_removal(self, change: Change) -> None:
        """Clear what the broker holds of a client or a radio, unless it was heard again meanwhile."""
        contract, tracker = self._state.require_contract(), self._state.tracker
        client = change.kind is Kind.CLIENT
        if change.key in (tracker.clients if client else tracker.radios):
            # Heard again while this removal waited its turn: it is never withdrawn, and its
            # announcement, already published or about to be, stands.
            self.removals.pop((change.kind, change.key), None)
            return
        # Kept until every message of the removal has reached the broker: the next session sends it again.
        self.removals[change.kind, change.key] = None
        self.unsent.pop((change.kind, change.key), None)
        if client:
            self.received.discard(change.key)
        topics = contract.client_removal(change.key) if client else contract.radio_removal(change.key)
        if all([await self.publish(topic, "") for topic in topics]):
            del self.removals[change.kind, change.key]

    def _client_messages(self, change: Change) -> list[tuple[str, str]]:
        """What a change of a client publishes; nothing for one that left meanwhile."""
        contract, tracker = self._state.require_contract(), self._state.tracker
        client = tracker.clients.get(change.key)
        if client is None:
            return []
        messages: list[tuple[str, str]] = []
        if change.action is Action.ANNOUNCE:
            messages.append(contract.client_config(change.key))
        if change.action in (Action.ANNOUNCE, Action.STATE):
            messages.append((contract.client_topic(change.key, "state"), HOME if client.home else NOT_HOME))
        if change.action in (Action.ANNOUNCE, Action.ATTRIBUTES):
            messages.append((contract.client_topic(change.key, "attributes"),
                             client_attributes(client, tracker.radios.get(client.bssid), self._state.time.wall)))
        return messages

    def _radio_messages(self, change: Change) -> list[tuple[str, str]]:
        """What a change of a radio publishes; nothing for one that is no longer declared."""
        contract, radio = self._state.require_contract(), self._state.tracker.radios.get(change.key)
        if radio is None:
            return []
        if change.action in (Action.MEASURES_ANNOUNCE, Action.MEASURES):
            configs = contract.radio_measure_configs(change.key, load=radio.load_announced, signal=radio.signal_announced) if (
                change.action is Action.MEASURES_ANNOUNCE) else []
            return [*configs, (contract.radio_topic(change.key, "measures"), radio_measures(radio))]
        return [*([contract.radio_config(change.key)] if change.action is Action.ANNOUNCE else []),
                (contract.radio_topic(change.key, "state"), radio_state(radio)),
                (contract.radio_topic(change.key, "attributes"), radio_attributes(radio, self._state.time.wall))]

    async def info(self) -> None:
        """The state of the listener and what describes it: its card, its pass, the radio it follows."""
        state = self._state
        await self.publish(state.require_contract().info_topic, info_payload(
            state.status,
            interface=state.config.interface,
            declared=len(state.declared),
            frequencies=list(state.listening),
            usable=state.frequencies,
            widths=[state.widths.get(frequency, 20) for frequency in state.listening],
            dropped=state.dropped(),
            follow=state.following,
            follow_since=None if state.follow_since is None else state.time.wall(state.follow_since),
        ))

    async def level(self, *, always: bool = False) -> None:
        """The level of the log, once it is another one."""
        current = logs.current_level()
        if always or current != self._level_told:
            self._level_told = current
            await self.publish(self._state.require_contract().log_level_topic, current)

    async def health(self, always: bool = False) -> None:
        """What the listener measured of itself over the last minute, and the clients it hears now.

        Published when it moved: the clients heard, frames dropped where there were none (or
        none where there were), or a rate that moved by ``_RATE_STEP`` of what was told and
        by ``_RATE_FLOOR`` frames at least. ``always`` publishes whatever it reads.
        """
        frames, dropped = self._state.rates
        clients = sum(1 for client in self._state.tracker.clients.values() if client.home)
        told = self._health_told
        if not always and told is not None and clients == told[2] and (dropped > 0) == (told[1] > 0) and not (
                _moved(frames, told[0]) or _moved(dropped, told[1])):
            return
        if await self.publish(self._state.require_contract().health_topic, health_payload(
                frames_per_minute=frames, dropped_per_minute=dropped, clients=clients)):
            self._health_told = (frames, dropped, clients)

    async def send_again(self) -> None:
        """Publish again, whole, what the broker did not acknowledge, while the session holds."""
        for kind, key in list(self.unsent):
            if not self._link.connected:
                break
            # Each publication waits for the broker, and meanwhile a new session may have
            # announced everything again, or a removal taken the entry: what is no longer
            # waiting is left alone.
            if (kind, key) not in self.unsent:
                continue
            del self.unsent[kind, key]
            await self.change(Change(kind, key, Action.ANNOUNCE))
            if kind is Kind.RADIO and (radio := self._state.tracker.radios.get(key)) is not None and (
                    radio.load_announced or radio.signal_announced):
                await self.change(Change(kind, key, Action.MEASURES_ANNOUNCE))


def _moved(now: int, told: int) -> bool:
    """Whether a number of frames a minute moved enough, since it was told, to be told again."""
    return abs(now - told) >= max(_RATE_FLOOR, _RATE_STEP * told)
