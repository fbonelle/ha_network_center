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
from pathlib import Path

import aiomqtt

from .addresses import FOLLOW, SLOTS, colon, normalize, parse_slot
from .capture import Capture, Event, threadsafe
from .channels import band_of, frequency_of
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
from .tracker import Action, Change, Kind, Radio, Tracker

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


class Service:
    """One listener, from the start of the card to its release."""

    def __init__(self, config: Config, card: Card | None = None, clock: Callable[[], float] = time.time) -> None:
        self._config = config
        self._card = card or Card(config.interface)
        self._clock = clock
        self._tracker = Tracker(config.away_after, config.forget_after)
        self._slots: list[frozenset[str]] = [frozenset()] * SLOTS
        # The BSSIDs of the radio to follow, as Network Center wrote them; empty for none.
        self._follow: frozenset[str] = frozenset()
        # What is done with that radio (``off``, ``tuned`` or ``searching``), and since when.
        self._following = "off"
        self._follow_since: float | None = None
        self._client: aiomqtt.Client | None = None
        # Since when no broker is connected (the start counts as such).
        self._mqtt_down_since: float | None = clock()
        self._tuned: int | None = None
        self._restored = False
        self._frequencies: tuple[int, ...] = ()
        self._listening: tuple[int, ...] = ()
        self._dropped = [0]
        # The frames heard and dropped a minute, as last measured; and the counts and the time of that measure.
        self._rates = (0, 0)
        self._counted = (0, 0, clock())
        self._capture: Capture | None = None
        self._contract: Contract | None = None
        # The removals the broker has not received yet, in order: a client or a radio forgotten
        # while no broker was connected stays to remove, or its entity would outlive it.
        self._removals: dict[tuple[Kind, str], None] = {}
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
        delay = _RECONNECT_FIRST
        while True:
            try:
                async with self._mqtt_client() as client:
                    try:
                        await self._session(client)
                    except asyncio.CancelledError:
                        await self._say_offline(client)
                        raise
            except aiomqtt.MqttError as err:
                _LOGGER.warning("The MQTT session ended (%s); next attempt in %.0f s", type(err).__name__, delay)
            finally:
                if self._client is not None:
                    self._mqtt_down_since = self._clock()
                self._client = None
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

        Returns the removals of the radios kept for BSSIDs no longer declared.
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
        now, deadline = self._clock(), asyncio.get_running_loop().time() + _RESTORE_LONGEST
        counts = {"slots": 0, "clients": 0, "radios": 0}
        # A client's state and attributes arrive in any order: they are read together at the end.
        kept: dict[str, dict[str, object]] = {}
        present: dict[str, bool] = {}
        # A radio's measures may arrive before its attributes: they are read once the radios are back.
        measures: dict[str, dict[str, object]] = {}
        messages = client.messages
        while asyncio.get_running_loop().time() < deadline:
            try:
                message = await asyncio.wait_for(anext(messages), _RESTORE_QUIET)
            except TimeoutError:
                break
            parts = str(message.topic).removeprefix(contract.base + "/").split("/")
            payload = message.payload.decode("utf-8", errors="replace") if isinstance(message.payload, bytes) else ""
            if len(parts) == 2 and parts[0] == "bssids" and parts[1].isdigit() and 1 <= int(parts[1]) <= SLOTS:
                parsed = parse_slot(payload)
                if parsed is not None:
                    self._slots[int(parts[1]) - 1] = parsed
                    counts["slots"] += 1
                continue
            if parts == [FOLLOW]:
                self._follow = parse_slot(payload) or frozenset()
                continue
            if len(parts) != 3 or not payload:
                continue
            address = normalize(colon(parts[1])) if len(parts[1]) == 12 else None
            if address is None:
                continue
            if parts[0] == "client" and parts[2] == "state":
                present[address] = payload == HOME
                continue
            try:
                attributes = json.loads(payload)
            except ValueError:
                continue
            if not isinstance(attributes, dict):
                continue
            if parts[0] == "client":
                kept[address] = attributes
            elif parts[0] == "radio" and parts[2] == "measures":
                measures[address] = attributes
            elif parts[0] == "radio":
                self._tracker.restore_radio(address, attributes, now)
                counts["radios"] += 1
        for address, told in measures.items():
            self._tracker.restore_measures(address, told)
        for address, attributes in kept.items():
            self._tracker.restore_client(address, attributes, now, present.get(address))
            counts["clients"] += 1
        for topic in topics:
            await client.unsubscribe(topic)
        removals = self._apply_declared()
        # The channel plan started before the broker answered, with nothing declared: it is told
        # that the BSSIDs and the radio to follow are back, or it would wait out its idle delay.
        self._hop_wake.set()
        _LOGGER.info(
            "Restored %d slots, %d clients and %d radios from the broker", counts["slots"], counts["clients"], counts["radios"]
        )
        return removals

    async def _set_slot(self, n: int, payload: str) -> None:
        parsed = parse_slot(payload)
        if parsed is None:
            _LOGGER.warning("A BSSID list was refused: it does not follow the slot form")
            return
        contract = self._require_contract()
        self._slots[n - 1] = parsed
        await self._publish(contract.slot_topic(n), _slot_text(parsed))
        for change in self._apply_declared():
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
        await self._publish_health()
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
            await self._publish_one(change)

    async def _publish_one(self, change: Change) -> None:
        contract = self._require_contract()
        if change.action is Action.REMOVE:
            known = self._tracker.clients if change.kind is Kind.CLIENT else self._tracker.radios
            if change.key in known:
                # Heard again while this removal waited its turn: it is never withdrawn, and its
                # announcement, already published or about to be, stands.
                self._removals.pop((change.kind, change.key), None)
                return
            # Kept until every message of the removal has reached the broker: the next session sends it again.
            self._removals[change.kind, change.key] = None
            topics = contract.client_removal(change.key) if change.kind is Kind.CLIENT else contract.radio_removal(change.key)
            if all([await self._publish(topic, "") for topic in topics]):
                del self._removals[change.kind, change.key]
            return
        if change.action is Action.ANNOUNCE:
            # Heard again: its messages replace the ones a removal still waiting would have cleared.
            self._removals.pop((change.kind, change.key), None)
        if change.kind is Kind.CLIENT:
            client = self._tracker.clients.get(change.key)
            if client is None:
                return
            radio = self._tracker.radios.get(client.bssid)
            if change.action is Action.ANNOUNCE:
                await self._publish(*contract.client_config(change.key))
            if change.action in (Action.ANNOUNCE, Action.STATE):
                await self._publish(contract.client_topic(change.key, "state"), HOME if client.home else NOT_HOME)
            if change.action in (Action.ANNOUNCE, Action.ATTRIBUTES):
                await self._publish(contract.client_topic(change.key, "attributes"), client_attributes(client, radio))
            return
        found = self._tracker.radios.get(change.key)
        if found is None:
            return
        if change.action in (Action.MEASURES_ANNOUNCE, Action.MEASURES):
            if change.action is Action.MEASURES_ANNOUNCE:
                for topic, payload in contract.radio_measure_configs(change.key, load=found.load_announced, signal=found.signal_announced):
                    await self._publish(topic, payload)
            await self._publish(contract.radio_topic(change.key, "measures"), radio_measures(found))
            return
        if change.action is Action.ANNOUNCE:
            await self._publish(*contract.radio_config(change.key))
        await self._publish(contract.radio_topic(change.key, "state"), radio_state(found))
        await self._publish(contract.radio_topic(change.key, "attributes"), radio_attributes(found))

    async def _publish_info(self) -> None:
        contract = self._require_contract()
        state = LISTENING if self.declared else IDLE
        if self._capture is not None and not self._capture.running:
            state = ERROR
        payload = info_payload(
            state,
            interface=self._config.interface,
            declared=len(self.declared),
            frequencies=list(self._listening),
            usable=self._frequencies,
            dropped=self._dropped[0],
            follow=self._following,
            follow_since=self._follow_since,
        )
        await self._publish(contract.info_topic, payload)

    async def _publish_health(self) -> None:
        """What the listener measured of itself over the last minute, and the clients it hears now."""
        frames, dropped = self._rates
        await self._publish(self._require_contract().health_topic, health_payload(
            frames_per_minute=frames, dropped_per_minute=dropped,
            clients=sum(1 for c in self._tracker.clients.values() if c.home)))

    def _measure_rates(self, now: float) -> None:
        """Count the frames heard and dropped since the last measure, as a number a minute."""
        heard = self._capture.frames if self._capture is not None else 0
        counted, dropped, since = self._counted
        elapsed = now - since
        if elapsed > 0:
            # A capture opened again counts from zero.
            self._rates = (round(max(heard - counted, 0) * 60 / elapsed), round(max(self._dropped[0] - dropped, 0) * 60 / elapsed))
        self._counted = (heard, self._dropped[0], now)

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
            now = self._clock()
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
        failed_until: dict[int, float] = {}
        while True:
            now = self._clock()
            heard = {b: (self._home_frequency(r), r.last_beacon) for b, r in self._tracker.radios.items() if r.last_beacon}
            followed = self.followed
            cycle, sweep = plan.cycle(now, self.declared, heard, followed)
            cycle = tuple(f for f in cycle if failed_until.get(f, 0.0) <= now)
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
                        failed_until[frequency] = self._clock() + 3600.0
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
                plan.swept(self._clock(), self.declared)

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
            for change in self._tracker.tick(self._clock()):
                await self._publish_change(change)

    async def _health_loop(self) -> None:
        last_info = 0.0
        while True:
            now = self._clock()
            capture_ok = self._capture is not None and self._capture.running
            down = self._mqtt_down_since
            mqtt_ok = down is None or now - down < _MQTT_GRACE
            self._write_health(capture_ok and mqtt_ok)
            if now - last_info >= _MEASURE_EVERY:
                last_info = now
                self._measure_rates(now)
                await self._publish_info()
                await self._publish_health()
            await asyncio.sleep(_HEALTH_EVERY)

    def _write_health(self, healthy: bool) -> None:
        path: Path = self._config.health_file
        with contextlib.suppress(OSError):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"healthy": healthy, "at": round(self._clock())}), encoding="ascii")

    def _require_contract(self) -> Contract:
        if self._contract is None:
            raise RuntimeError("the listener has not started")
        return self._contract


def _slot_text(bssids: frozenset[str]) -> str:
    """BSSIDs as a text entity carries them: 12 hexadecimal digits each, sorted, one space apart."""
    return " ".join(sorted(b.replace(":", "") for b in bssids))
