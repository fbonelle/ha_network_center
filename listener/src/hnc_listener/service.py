"""The listener service: the card, the capture, the channel plan and the MQTT session.

Logs carry counts, states and error types only: never an address, a network name, a host
name or a user name.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import ssl
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import aiomqtt

from .addresses import FOLLOW, SLOTS, colon, normalize, parse_slot
from .capture import Capture, CaptureError, Event, threadsafe
from .channels import band_of, frequency_of
from .clock import Clock
from .config import Config
from .contract import (
    ERROR,
    HOME,
    IDLE,
    LISTENING,
    NOT_HOME,
    OFFLINE,
    ONLINE,
    Contract,
    client_attributes,
    health_payload,
    info_payload,
    radio_attributes,
    radio_measures,
    radio_state,
)
from .frames import ClientFrame
from .hopper import HopPlan
from .radio import Card, RadioError
from .tracker import NEVER, Action, Change, Kind, Radio, Tracker

_LOGGER = logging.getLogger(__name__)
_MODEL = "Wi-Fi listener (Docker)"
_QUEUE_SIZE = 4096
_TICK = 5.0
_HEALTH_EVERY = 10.0
# The listener's state and what it measures of itself are published this often.
_MEASURE_EVERY = 60.0
# Retained messages arrive right after a subscription: the restore ends after this quiet time.
_RESTORE_QUIET = 1.0
_RESTORE_LONGEST = 10.0
_RECONNECT_FIRST, _RECONNECT_LONGEST = 1.0, 30.0
# The service reports itself unhealthy after this long without a broker.
_MQTT_GRACE = 300.0
# How long the last message of a service that stops may take: the stop never waits for a broker.
_GOODBYE = 2.0
# A capture that stopped is opened again after this long, doubling up to the longest wait.
_RECOVER_FIRST, _RECOVER_LONGEST = 10.0, 300.0
# The frames a minute are told again when they moved by this share of what was told, and by
# at least this many: a steady listener publishes nothing, each publication being a state
# write in Home Assistant's Recorder.
_RATE_STEP, _RATE_FLOOR = 0.2, 20
# The slots, as the last part of their topic: nothing else names one, whatever reads as a digit.
_SLOT_NUMBERS = {str(n): n for n in range(1, SLOTS + 1)}


@dataclass(slots=True)
class _Retained:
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


class Service:
    """One listener, from the start of the card to its release."""

    def __init__(self, config: Config, card: Card | None = None, clock: Callable[[], float] = time.time,
                 elapsed: Callable[[], float] = time.monotonic) -> None:
        self._config = config
        self._card = card or Card(config.interface)
        # ``clock`` dates what is published; ``elapsed`` measures every delay, and only moves forward.
        self._time = Clock(clock, elapsed)
        self._tracker = Tracker(config.away_after, config.forget_after)
        self._slots: list[frozenset[str]] = [frozenset()] * SLOTS
        # The BSSIDs of the radio to follow, as Network Center wrote them; empty for none.
        self._follow: frozenset[str] = frozenset()
        # What is done with that radio (``off``, ``tuned`` or ``searching``), and since when.
        self._following = "off"
        self._follow_since: float | None = None
        self._client: aiomqtt.Client | None = None
        # Since when no broker is connected (the start counts as such).
        self._mqtt_down_since: float | None = self._time.now()
        self._tuned: int | None = None
        self._restored = False
        # Whether the session in progress reached the point where it listens to its commands.
        self._commanded = False
        self._frequencies: tuple[int, ...] = ()
        self._listening: tuple[int, ...] = ()
        self._dropped = [0]
        # The frames heard and dropped a minute, as last measured; and the counts and the time of that measure.
        self._rates = (0, 0)
        self._counted = (0, 0, self._time.now())
        self._capture: Capture | None = None
        self._contract: Contract | None = None
        # The removals the broker has not received yet, in order: a client or a radio forgotten
        # while no broker was connected stays to remove, or its entity would outlive it.
        self._removals: dict[tuple[Kind, str], None] = {}
        # The clients and radios one of whose messages the broker did not acknowledge: they
        # are published again, whole, until it does.
        self._unsent: dict[tuple[Kind, str], None] = {}
        # No frequency the card accepts, while BSSIDs are declared: the listener hears nothing.
        self._deaf = False
        # The health last published, and the refusals of new clients last told in the log.
        self._health_told: tuple[int, int, int] | None = None
        self._refused_told = 0
        # The frequencies the card refused, and until when each is left out of the plan.
        self._failed_until: dict[int, float] = {}
        # When a capture that stopped is next opened again, and the wait that follows a failure.
        self._recover_at: float | None = None
        self._recover_delay = _RECOVER_FIRST
        # One change is published at a time: the messages of a removal and those of an announcement
        # of the same client or radio never interleave, whichever loop asked for them.
        self._publishing = asyncio.Lock()
        self._queue: asyncio.Queue[Event] = asyncio.Queue(_QUEUE_SIZE)
        self._hop_wake = asyncio.Event()

    @property
    def declared(self) -> frozenset[str]:
        return frozenset().union(*self._slots)

    @property
    def followed(self) -> frozenset[str]:
        """The BSSIDs to follow that are declared: only the frames of a declared BSSID are kept."""
        return self._follow & self.declared

    # Lifecycle ---------------------------------------------------------------------------

    async def run(self, stop: asyncio.Event) -> None:
        """Listen until ``stop`` is set, then give the card back."""
        try:
            listener_id = self._card.mac().replace(":", "")
            self._frequencies = await self._card.frequencies()
            await self._card.enter_monitor()
        except RadioError as err:
            _LOGGER.error("The card could not be prepared: %s", err)
            raise
        self._contract = Contract(listener_id, self._config.name, self._config.language, _MODEL, self._config.discovery_prefix)
        self._capture = Capture(self._config.interface, threadsafe(asyncio.get_running_loop(), self._queue, self._dropped))
        try:
            self._capture.open(self.declared)
            # The bands say at a glance whether the card hears 6 GHz: a band its regulatory
            # domain keeps disabled is simply absent.
            bands = sorted({band for band in map(band_of, self._frequencies) if band})
            _LOGGER.info("Listening on %d frequencies, bands: %s GHz", len(self._frequencies), ", ".join(bands))
            async with asyncio.TaskGroup() as group:
                tasks = [
                    group.create_task(self._mqtt_loop()),
                    group.create_task(self._event_loop()),
                    group.create_task(self._hop_loop()),
                    group.create_task(self._tick_loop()),
                    group.create_task(self._health_loop()),
                ]
                await stop.wait()
                for task in tasks:
                    task.cancel()
        finally:
            self._capture.close()
            with contextlib.suppress(RadioError):
                await self._card.leave_monitor()
            self._write_health(False)
            _LOGGER.info("Stopped; the card is back in station mode")

    async def withdraw(self) -> int:
        """Clear from the broker every message this listener retained; returns how many topics were cleared.

        For a listener taken out of service, once it is stopped: its entities then leave Home
        Assistant, and Network Center no longer lists it. What the listener retained is read
        under its own topics; the discovery of each client and radio found there, and of its
        own entities, is cleared with it, and so is every discovery message the broker holds
        for this listener and lets it read: an entity whose announcement was interrupted after
        its discovery has no other message. Nothing touches the card.
        """
        self._contract = contract = Contract(
            self._card.mac().replace(":", ""), self._config.name, self._config.language, _MODEL, self._config.discovery_prefix)
        topics = {topic for topic, _payload in [contract.info_config(), *contract.health_configs(), *contract.slot_configs(), contract.follow_config()]}
        async with self._mqtt_client() as client:
            await client.subscribe(f"{contract.base}/#", qos=1)
            # A broker that only lets the listener write its discovery sends nothing for this
            # filter: the discovery of what the listener retained is then cleared from its topics.
            await client.subscribe(contract.discovery_filter, qos=1)
            deadline = asyncio.get_running_loop().time() + _RESTORE_LONGEST
            messages = client.messages
            while asyncio.get_running_loop().time() < deadline:
                try:
                    message = await asyncio.wait_for(anext(messages), _RESTORE_QUIET)
                except TimeoutError:
                    break
                topic = str(message.topic)
                if not message.payload:
                    continue
                topics.add(topic)
                parts = topic.removeprefix(contract.base + "/").split("/")
                if len(parts) == 3 and len(parts[1]) == 12 and (address := normalize(colon(parts[1]))) is not None:
                    if parts[0] == "client":
                        topics.update(contract.client_removal(address))
                    elif parts[0] == "radio":
                        topics.update(contract.radio_removal(address))
            for topic in sorted(topics):
                await client.publish(topic, "", qos=1, retain=True)
        _LOGGER.info("Withdrawn from the broker: %d topics cleared", len(topics))
        return len(topics)

    # MQTT --------------------------------------------------------------------------------

    def _mqtt_client(self) -> aiomqtt.Client:
        contract = self._require_contract()
        tls_context = None
        if self._config.mqtt_tls:
            tls_context = ssl.create_default_context(cafile=self._config.mqtt_ca_file)
        return aiomqtt.Client(
            self._config.mqtt_host,
            self._config.mqtt_port,
            username=self._config.mqtt_username,
            password=self._config.mqtt_password,
            identifier=f"hnc_listener_{contract.listener_id}",
            will=aiomqtt.Will(contract.status_topic, OFFLINE, qos=1, retain=True),
            tls_context=tls_context,
            keepalive=30,
        )

    async def _mqtt_loop(self) -> None:
        """One session after the other, for as long as the service runs.

        A session that ends is tried again after a delay that doubles up to the longest one,
        and returns to the first once a session listened to its commands: a broker that was
        reached is expected back at once. An error that is no MQTT error ends its session like
        any other and never the service: the capture, the clients and the card stay as they are.
        """
        delay = _RECONNECT_FIRST
        while True:
            self._commanded = False
            ended, foreseen = "closed", True
            try:
                async with self._mqtt_client() as client:
                    try:
                        await self._session(client)
                    except asyncio.CancelledError:
                        await self._say_offline(client)
                        raise
            except aiomqtt.MqttError as err:
                ended = type(err).__name__
            except Exception as err:  # noqa: BLE001 - whatever a session meets ends that session, never the listener
                ended, foreseen = type(err).__name__, False
            finally:
                if self._client is not None:
                    self._mqtt_down_since = self._time.now()
                self._client = None
            if self._commanded:
                delay = _RECONNECT_FIRST
            if foreseen:
                _LOGGER.warning("The MQTT session ended (%s); next attempt in %.0f s", ended, delay)
            else:
                _LOGGER.error("The MQTT session failed (%s); next attempt in %.0f s", ended, delay)
            await asyncio.sleep(delay)
            delay = min(delay * 2, _RECONNECT_LONGEST)

    async def _say_offline(self, client: aiomqtt.Client) -> None:
        """Tell the broker that the listener stops, before the session is closed.

        The broker publishes the last will only for a session that broke. A service that stops
        closes its session cleanly, so it says ``offline`` itself: otherwise Home Assistant
        would go on reading the listener as available, and the clients it left as present.
        """
        with contextlib.suppress(aiomqtt.MqttError, TimeoutError):
            async with asyncio.timeout(_GOODBYE):
                await client.publish(self._require_contract().status_topic, OFFLINE, qos=1, retain=True)

    async def _session(self, client: aiomqtt.Client) -> None:
        contract = self._require_contract()
        pending: list[Change] = []
        if not self._restored:
            pending = await self._restore(client)
            self._restored = True
        self._client = client
        self._mqtt_down_since = None
        # Everything is announced again below: nothing is left to publish again from the last session.
        self._unsent.clear()
        self._health_told = None
        # What was forgotten while no broker was connected is removed first. A client or a radio
        # heard again since has left this list when it was announced: it is never withdrawn.
        for kind, key in list(self._removals):
            await self._publish_change(Change(kind, key, Action.REMOVE))
        await self._announce_all()
        for change in pending:
            await self._publish_change(change)
        await client.publish(contract.status_topic, ONLINE, qos=1, retain=True)
        for n in range(1, SLOTS + 1):
            await client.subscribe(contract.slot_command_topic(n), qos=1)
        await client.subscribe(contract.follow_command_topic, qos=1)
        await client.subscribe(contract.birth_topic, qos=1)
        self._commanded = True
        _LOGGER.info("Connected to the MQTT broker; %d BSSIDs declared", len(self.declared))
        async for message in client.messages:
            payload = message.payload.decode("utf-8", errors="replace") if isinstance(message.payload, bytes) else str(message.payload or "")
            topic = str(message.topic)
            if topic == contract.birth_topic:
                if payload == ONLINE:
                    _LOGGER.info("Home Assistant started; the discovery is sent again")
                    await self._announce_all()
                    await client.publish(contract.status_topic, ONLINE, qos=1, retain=True)
                continue
            if topic == contract.follow_command_topic:
                await self._set_follow(payload)
                continue
            for n in range(1, SLOTS + 1):
                if topic == contract.slot_command_topic(n):
                    await self._set_slot(n, payload)

    async def _restore(self, client: aiomqtt.Client) -> list[Change]:
        """Take back the slots, the radio to follow, the clients and the radios the broker kept from the last run.

        Whatever the broker holds is read as data: a message that cannot be read is set aside
        alone and counted, and never keeps the listener from starting. A client or a radio the
        broker holds a message for and that is not taken back (a time that cannot be one, an
        access point that is no address, attributes that cannot be read) is withdrawn from the
        broker: left there, a client the last run left present would read as present for good.

        Returns the removals of the radios kept for BSSIDs no longer declared.
        """
        found = await self._read_retained(client)
        self._take_back(found)
        removals = self._apply_restored()
        # Whatever was read and is not known now is withdrawn, with what was forgotten offline.
        withdrawn = 0
        for kind, seen, known in ((Kind.CLIENT, found.seen_clients, self._tracker.clients),
                                  (Kind.RADIO, found.seen_radios, self._tracker.radios)):
            for address in sorted(seen - known.keys() - {change.key for change in removals if change.kind is kind}):
                self._removals[kind, address] = None
                withdrawn += 1
        # The channel plan started before the broker answered, with nothing declared: it is told
        # that the BSSIDs and the radio to follow are back, or it would wait out its idle delay.
        self._hop_wake.set()
        _LOGGER.info("Restored %d slots, %d clients and %d radios from the broker",
                     len(found.slots), len(self._tracker.clients), len(self._tracker.radios))
        if found.set_aside or withdrawn or found.cut:
            _LOGGER.warning("Retained messages not taken back: unreadable=%d, withdrawn=%d, cut_short=%s",
                            found.set_aside, withdrawn, found.cut)
        return removals

    async def _read_retained(self, client: aiomqtt.Client) -> _Retained:
        """Read what the broker retained under the listener's topics, until it falls silent.

        Retained messages arrive right after a subscription: the reading ends after
        ``_RESTORE_QUIET`` without one, and is cut after ``_RESTORE_LONGEST`` whatever arrives.
        """
        contract = self._require_contract()
        topics = [
            f"{contract.base}/bssids/+",
            contract.follow_topic,
            f"{contract.base}/client/+/attributes",
            f"{contract.base}/client/+/state",
            f"{contract.base}/radio/+/attributes",
            f"{contract.base}/radio/+/measures",
        ]
        for topic in topics:
            await client.subscribe(topic, qos=1)
        found = _Retained()
        deadline = asyncio.get_running_loop().time() + _RESTORE_LONGEST
        messages = client.messages
        while True:
            if asyncio.get_running_loop().time() >= deadline:
                found.cut = True
                break
            try:
                message = await asyncio.wait_for(anext(messages), _RESTORE_QUIET)
            except TimeoutError:
                break
            parts = str(message.topic).removeprefix(contract.base + "/").split("/")
            payload = message.payload.decode("utf-8", errors="replace") if isinstance(message.payload, bytes) else ""
            try:
                _read_retained_message(found, parts, payload)
            except Exception:  # noqa: BLE001 - whatever a retained message holds, it is set aside alone
                found.set_aside += 1
        for topic in topics:
            await client.unsubscribe(topic)
        return found

    def _take_back(self, found: _Retained) -> None:
        """Hand what was read to the tracker, which keeps only what the contract allows."""
        now, wall_now = self._time.now(), self._time.wall()
        for number, bssids in found.slots.items():
            self._slots[number - 1] = bssids
        if found.follow is not None:
            self._follow = found.follow
        for address, attributes in found.radios.items():
            self._tracker.restore_radio(address, attributes, now, wall_now)
        for address, told in found.measures.items():
            self._tracker.restore_measures(address, told)
        for address, attributes in found.clients.items():
            self._tracker.restore_client(address, attributes, now, found.present.get(address), wall_now)

    def _apply_restored(self) -> list[Change]:
        """Apply the slots taken back; slots the capture cannot take are given up, and nothing is declared."""
        try:
            return self._apply_declared()
        except CaptureError:
            _LOGGER.warning("The BSSID lists taken back were refused by the capture; nothing is declared until they are written again")
            self._slots = [frozenset()] * SLOTS
            return self._apply_declared()

    async def _set_slot(self, n: int, payload: str) -> None:
        parsed = parse_slot(payload)
        if parsed is None:
            _LOGGER.warning("A BSSID list was refused: it does not follow the slot form")
            return
        contract = self._require_contract()
        former = self._slots[n - 1]
        self._slots[n - 1] = parsed
        try:
            changes = self._apply_declared()
        except CaptureError:
            # A list the capture cannot take is refused like one that is malformed: the former
            # list stays applied and published, and the session goes on.
            self._slots[n - 1] = former
            self._apply_declared()
            _LOGGER.warning("BSSID list %d was refused: the capture could not take it; the former list stays", n)
            await self._publish(contract.slot_topic(n), _slot_text(former))
            return
        await self._publish(contract.slot_topic(n), _slot_text(parsed))
        for change in changes:
            await self._publish_change(change)
        await self._publish_info()
        self._hop_wake.set()
        _LOGGER.info("BSSID list %d changed; %d BSSIDs declared", n, len(self.declared))

    async def _set_follow(self, payload: str) -> None:
        parsed = parse_slot(payload)
        if parsed is None:
            _LOGGER.warning("A radio to follow was refused: it does not follow the slot form")
            return
        self._follow = parsed
        await self._publish(self._require_contract().follow_topic, _slot_text(parsed))
        self._hop_wake.set()
        _LOGGER.info("The radio to follow changed: %d BSSIDs, %d of them declared", len(parsed), len(self.followed))

    def _apply_declared(self) -> list[Change]:
        declared = self.declared
        if self._capture is not None:
            self._capture.set_declared(declared)
        return self._tracker.set_declared(declared)

    async def _announce_all(self) -> None:
        contract = self._require_contract()
        for topic, payload in [contract.info_config(), *contract.health_configs(), *contract.slot_configs(), contract.follow_config()]:
            await self._publish(topic, payload)
        await self._publish_health(always=True)
        for n in range(1, SLOTS + 1):
            await self._publish(contract.slot_topic(n), _slot_text(self._slots[n - 1]))
        await self._publish(contract.follow_topic, _slot_text(self._follow))
        for bssid, radio in list(self._tracker.radios.items()):
            if radio.announced:
                await self._publish_change(Change(Kind.RADIO, bssid, Action.ANNOUNCE))
            if radio.load_announced or radio.signal_announced:
                await self._publish_change(Change(Kind.RADIO, bssid, Action.MEASURES_ANNOUNCE))
        for mac in list(self._tracker.clients):
            await self._publish_change(Change(Kind.CLIENT, mac, Action.ANNOUNCE))
        await self._publish_info()

    async def _publish_change(self, change: Change) -> None:
        """Publish one change, whole, before the next one starts.

        The capture, the clock and the broker session each ask for changes. Without an order
        between them, a client heard again while its removal was being published had its
        announcement cleared by the end of that removal, or the removal found its own entry
        gone. Changes are therefore published one at a time, in the order they were asked.
        """
        async with self._publishing:
            received = await self._publish_one(change)
        if not received and change.action is not Action.REMOVE and self._client is not None:
            # The session holds, and the broker did not acknowledge: published again at the next tick.
            self._unsent[change.kind, change.key] = None

    async def _publish_one(self, change: Change) -> bool:
        """Publish the messages of one change; whether the broker received them all."""
        contract = self._require_contract()
        if change.action is Action.REMOVE:
            known = self._tracker.clients if change.kind is Kind.CLIENT else self._tracker.radios
            if change.key in known:
                # Heard again while this removal waited its turn: it is never withdrawn, and its
                # announcement, already published or about to be, stands.
                self._removals.pop((change.kind, change.key), None)
                return True
            # Kept until every message of the removal has reached the broker: the next session sends it again.
            self._removals[change.kind, change.key] = None
            self._unsent.pop((change.kind, change.key), None)
            topics = contract.client_removal(change.key) if change.kind is Kind.CLIENT else contract.radio_removal(change.key)
            if all([await self._publish(topic, "") for topic in topics]):
                del self._removals[change.kind, change.key]
            return True
        if change.action is Action.ANNOUNCE:
            # Heard again: its messages replace the ones a removal still waiting would have cleared.
            self._removals.pop((change.kind, change.key), None)
        if change.kind is Kind.CLIENT:
            client = self._tracker.clients.get(change.key)
            if client is None:
                return True
            radio = self._tracker.radios.get(client.bssid)
            sent: list[tuple[str, str]] = []
            if change.action is Action.ANNOUNCE:
                sent.append(contract.client_config(change.key))
            if change.action in (Action.ANNOUNCE, Action.STATE):
                sent.append((contract.client_topic(change.key, "state"), HOME if client.home else NOT_HOME))
            if change.action in (Action.ANNOUNCE, Action.ATTRIBUTES):
                sent.append((contract.client_topic(change.key, "attributes"), client_attributes(client, radio, self._time.wall)))
            return all([await self._publish(topic, payload) for topic, payload in sent])
        found = self._tracker.radios.get(change.key)
        if found is None:
            return True
        if change.action in (Action.MEASURES_ANNOUNCE, Action.MEASURES):
            sent = contract.radio_measure_configs(change.key, load=found.load_announced, signal=found.signal_announced) if (
                change.action is Action.MEASURES_ANNOUNCE) else []
            sent.append((contract.radio_topic(change.key, "measures"), radio_measures(found)))
            return all([await self._publish(topic, payload) for topic, payload in sent])
        sent = [contract.radio_config(change.key)] if change.action is Action.ANNOUNCE else []
        sent.append((contract.radio_topic(change.key, "state"), radio_state(found)))
        sent.append((contract.radio_topic(change.key, "attributes"), radio_attributes(found, self._time.wall)))
        return all([await self._publish(topic, payload) for topic, payload in sent])

    async def _publish_info(self) -> None:
        contract = self._require_contract()
        state = LISTENING if self.declared else IDLE
        if (self._capture is not None and not self._capture.running) or self._deaf:
            # The capture stopped, or the card accepts no frequency: nothing is heard.
            state = ERROR
        payload = info_payload(
            state,
            interface=self._config.interface,
            declared=len(self.declared),
            frequencies=list(self._listening),
            usable=self._frequencies,
            dropped=self._dropped_in_all(),
            follow=self._following,
            follow_since=None if self._follow_since is None else self._time.wall(self._follow_since),
        )
        await self._publish(contract.info_topic, payload)

    async def _publish_health(self, always: bool = False) -> None:
        """What the listener measured of itself over the last minute, and the clients it hears now.

        Published when it moved: the clients heard, frames dropped where there were none (or
        none where there were), or a rate that moved by ``_RATE_STEP`` of what was told and
        by ``_RATE_FLOOR`` frames at least. ``always`` publishes whatever it reads.
        """
        frames, dropped = self._rates
        clients = sum(1 for c in self._tracker.clients.values() if c.home)
        told = self._health_told
        if not always and told is not None and clients == told[2] and (dropped > 0) == (told[1] > 0) and not (
                _rate_moved(frames, told[0]) or _rate_moved(dropped, told[1])):
            return
        if await self._publish(self._require_contract().health_topic, health_payload(
                frames_per_minute=frames, dropped_per_minute=dropped, clients=clients)):
            self._health_told = (frames, dropped, clients)

    def _dropped_in_all(self) -> int:
        """Frames lost since the start: those the kernel dropped, and those the service's own queue refused."""
        return self._dropped[0] + (self._capture.dropped() if self._capture is not None else 0)

    def _measure_rates(self, now: float) -> None:
        """Count the frames heard and dropped since the last measure, as a number a minute."""
        heard = self._capture.frames if self._capture is not None else 0
        lost = self._dropped_in_all()
        counted, dropped, since = self._counted
        elapsed = now - since
        if elapsed > 0:
            # A capture opened again counts from zero.
            self._rates = (round(max(heard - counted, 0) * 60 / elapsed), round(max(lost - dropped, 0) * 60 / elapsed))
        self._counted = (heard, lost, now)

    async def _publish(self, topic: str, payload: str) -> bool:
        """Publish a retained message, and say whether the broker received it.

        While no broker is connected nothing is sent: the next session publishes it all again.
        """
        client = self._client
        if client is None:
            return False
        try:
            await client.publish(topic, payload, qos=1, retain=True)
        except aiomqtt.MqttError as err:
            _LOGGER.debug("A publication was lost (%s); the next session publishes again", type(err).__name__)
            return False
        return True

    # Capture, channels and time ----------------------------------------------------------

    async def _event_loop(self) -> None:
        while True:
            event = await self._queue.get()
            now = self._time.now()
            if isinstance(event, ClientFrame):
                changes = self._tracker.client_frame(event, now)
            else:
                changes = self._tracker.beacon(event, now)
                if any(c.action is Action.ANNOUNCE for c in changes) or (
                    self._following == "searching" and event.bssid in self._follow
                ):
                    # A radio found, or the followed radio heard again: the plan may leave the sweep.
                    self._hop_wake.set()
            for change in changes:
                await self._publish_change(change)

    async def _hop_loop(self) -> None:
        plan = HopPlan(self._frequencies)
        failed_until = self._failed_until
        while True:
            now = self._time.now()
            heard = {b: (self._home_frequency(r), r.last_beacon) for b, r in self._tracker.radios.items() if r.last_beacon != NEVER}
            followed = self.followed
            cycle, sweep = plan.cycle(now, self.declared, heard, followed)
            wanted = bool(cycle)
            cycle = tuple(f for f in cycle if failed_until.get(f, NEVER) <= now)
            # Frequencies to listen on, and the card accepts none of them: the listener is deaf.
            deaf = wanted and not cycle
            if deaf != self._deaf:
                self._deaf = deaf
                if deaf:
                    _LOGGER.error("The card accepts none of the frequencies to listen on; nothing is heard")
                await self._publish_info()
            # With a radio to follow, the pass stays on it, or searches it on every frequency.
            following = "off" if not followed or not cycle else "searching" if sweep else "tuned"
            if cycle != self._listening or following != self._following:
                if following != self._following:
                    self._following, self._follow_since = following, now
                    _LOGGER.info("The radio to follow: %s", following)
                self._listening = cycle
                await self._publish_info()
            if not cycle:
                self._hop_wake.clear()
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._hop_wake.wait(), 60.0)
                continue
            completed = True
            for frequency in cycle:
                if frequency != self._tuned:
                    try:
                        await self._card.tune(frequency)
                    except RadioError as err:
                        # A frequency the card refuses is left out for an hour.
                        self._tuned = None
                        failed_until[frequency] = self._time.now() + 3600.0
                        _LOGGER.warning("Tuning failed (%s); the frequency is left out for an hour", err)
                        continue
                    self._tuned = frequency
                self._hop_wake.clear()
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._hop_wake.wait(), self._config.dwell)
                if following == "searching" and self._followed_heard_since(now):
                    # Found: the search ends here, and the next pass stays on its frequency.
                    completed = False
                    break
                if self._hop_wake.is_set() and not sweep:
                    break
            if sweep and completed:
                plan.swept(self._time.now(), self.declared)

    def _home_frequency(self, radio: Radio) -> int:
        """The frequency of the channel a radio announces, when the card can listen on it.

        A 2.4 GHz beacon is also received one or two channels away from its own, and a wide
        6 GHz radio may repeat its beacon on each 20 MHz part of its channel: the channel the
        beacon names is where the radio is, and where the card hears it best.
        """
        band = band_of(radio.frequency)
        announced = frequency_of(radio.channel, band) if radio.channel is not None and band is not None else None
        return announced if announced in self._frequencies else radio.frequency

    def _followed_heard_since(self, moment: float) -> bool:
        return any((radio := self._tracker.radios.get(bssid)) is not None and radio.last_beacon >= moment for bssid in self.followed)

    async def _tick_loop(self) -> None:
        while True:
            await asyncio.sleep(_TICK)
            for change in self._tracker.tick(self._time.now()):
                await self._publish_change(change)
            # What the broker did not acknowledge is published again, whole, while the session holds.
            for kind, key in list(self._unsent):
                if self._client is None:
                    break
                # Each publication waits for the broker, and meanwhile a new session may have
                # announced everything again, or a removal taken the entry: what is no longer
                # waiting is left alone.
                if (kind, key) not in self._unsent:
                    continue
                del self._unsent[kind, key]
                await self._publish_change(Change(kind, key, Action.ANNOUNCE))
                if kind is Kind.RADIO and (radio := self._tracker.radios.get(key)) is not None and (
                        radio.load_announced or radio.signal_announced):
                    await self._publish_change(Change(kind, key, Action.MEASURES_ANNOUNCE))

    async def _health_loop(self) -> None:
        last_info = 0.0
        while True:
            now = self._time.now()
            capture_ok = self._capture is not None and self._capture.running
            if not capture_ok:
                capture_ok = await self._recover_capture(now)
            down = self._mqtt_down_since
            mqtt_ok = down is None or now - down < _MQTT_GRACE
            self._write_health(capture_ok and mqtt_ok and not self._deaf)
            if now - last_info >= _MEASURE_EVERY:
                last_info = now
                self._measure_rates(now)
                await self._publish_info()
                await self._publish_health()
                if self._tracker.refused != self._refused_told:
                    _LOGGER.warning("New clients refused, beyond the clients kept or the announcements a minute: count=%d",
                                    self._tracker.refused - self._refused_told)
                    self._refused_told = self._tracker.refused
            await asyncio.sleep(_HEALTH_EVERY)

    async def _recover_capture(self, now: float) -> bool:
        """Open again a capture that stopped; whether it reads again.

        An interface that went down for a moment ends the reading. The card is put back in
        monitor mode and the capture opened again with the declared BSSIDs, after
        ``_RECOVER_FIRST`` then twice as long each time up to ``_RECOVER_LONGEST``; the
        listener reports ``error`` until it reads again.
        """
        if self._capture is None:
            return False
        if self._recover_at is None:
            self._recover_at = now + self._recover_delay
            await self._publish_info()
            return False
        if now < self._recover_at:
            return False
        try:
            self._capture.close()
            await self._card.enter_monitor()
            self._capture.open(self.declared)
        except (RadioError, CaptureError) as err:
            self._recover_delay = min(self._recover_delay * 2, _RECOVER_LONGEST)
            self._recover_at = now + self._recover_delay
            _LOGGER.warning("The capture could not be opened again (%s); next attempt in %.0f s", type(err).__name__, self._recover_delay)
            return False
        self._recover_at, self._recover_delay, self._tuned = None, _RECOVER_FIRST, None
        # The frequencies the card refused while it was away are tried again at once.
        self._failed_until.clear()
        self._hop_wake.set()
        _LOGGER.info("The capture reads again")
        await self._publish_info()
        return True

    def _write_health(self, healthy: bool) -> None:
        path: Path = self._config.health_file
        with contextlib.suppress(OSError):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"healthy": healthy, "at": round(self._time.wall())}), encoding="ascii")

    def _require_contract(self) -> Contract:
        if self._contract is None:
            raise RuntimeError("the listener has not started")
        return self._contract


def _rate_moved(now: int, told: int) -> bool:
    """Whether a number of frames a minute moved enough, since it was told, to be told again."""
    return abs(now - told) >= max(_RATE_FLOOR, _RATE_STEP * told)


def _slot_text(bssids: frozenset[str]) -> str:
    """BSSIDs as a text entity carries them: 12 hexadecimal digits each, sorted, one space apart."""
    return " ".join(sorted(b.replace(":", "") for b in bssids))


def _read_retained_message(found: _Retained, parts: list[str], payload: str) -> None:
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
