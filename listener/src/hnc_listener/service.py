"""The listener service: the card, the capture, the channel plan and the MQTT session.

Logs carry counts, states and error types only: never an address, a network name, a host
name, a user name or a topic. A radio is named by its place in the lists (``logs`` says how),
a client by a number of the run in progress.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import ssl
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

import aiomqtt

from . import __version__, health, logs
from .addresses import FOLLOW, SLOTS, colon, normalize, parse_slot
from .airtime import AirtimeMeter
from .capture import Capture, CaptureError, Event, threadsafe
from .channels import WIDTHS, band_of, frequency_of, wide_centre
from .clock import Clock
from .config import Config
from .contract import (
    ANALYSED,
    ANALYSING,
    ANALYSIS_FAILED,
    ERROR,
    HOME,
    IDLE,
    LISTENING,
    NOT_ANALYSED,
    NOT_HOME,
    OFFLINE,
    ONLINE,
    START,
    Contract,
    analysis_payload,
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
from .tracker import NEVER, RADIO_SILENT, Action, Change, Client, Kind, Radio, Tracker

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
# The summary line of the log: a first one soon after the start, when it helps most, then at
# a steady interval.
_SUMMARY_FIRST, _SUMMARY_EVERY = 60.0, 900.0
# A radio that announced a change of channel is also listened for where it said it goes, for
# this long after its last announcement: a switch that was called off is then forgotten.
_SWITCH_WATCH = 120.0
# The longest time a sweep stays on each frequency: two beacons of a radio, whatever the time
# given to the channels of the declared radios.
_SWEEP_DWELL = 0.25
# An analysis stays this long on each channel, less when the card has so many of them that the
# whole would last longer than this, and never under the last one: a radio beacons ten times in it.
_ANALYSIS_DWELL, _ANALYSIS_LONGEST, _ANALYSIS_SHORTEST = 3.0, 150.0, 1.0
# The time the reader is given to take the last frames of an analysis.
_ANALYSIS_REST = 0.3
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
        # The frequency and the width the card is tuned on; the width listened on for each
        # frequency of the pass; and the wide channels the card refused, which are not asked again.
        self._tuned: tuple[int, int] | None = None
        self._widths: dict[int, int] = {}
        self._width_refused: set[tuple[int, int]] = set()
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
        # The clients whose announcement the broker acknowledged: one it holds no more was removed.
        self._received: set[str] = set()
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
        # What the log counts: the messages the broker received between two summary lines, and
        # what was heard on each frequency (each frame says the one the card was on, whenever it
        # is read); and when the next summary is due.
        self._published = 0
        self._heard_on: Counter[int] = Counter()
        self._summary_due = self._time.now() + _SUMMARY_FIRST
        # The numbers that name clients in the log: they mean nothing outside this run.
        self._client_numbers: dict[str, int] = {}
        self._client_count = 0
        # The radio and the band each client was last placed with, whatever the level: the log
        # tells a move from this, not from a message published for another reason.
        self._client_places: dict[str, tuple[str, str | None]] = {}
        self._queue: asyncio.Queue[Event] = asyncio.Queue(_QUEUE_SIZE)
        self._hop_wake = asyncio.Event()
        # An analysis of the channels was asked, and what is published of the last one.
        self._analysis_asked = False
        self._analysis = analysis_payload(NOT_ANALYSED)

    @property
    def declared(self) -> frozenset[str]:
        return frozenset().union(*self._slots)

    @property
    def followed(self) -> frozenset[str]:
        """The BSSIDs to follow that are declared: only the frames of a declared BSSID are kept."""
        return self._follow & self.declared

    # What the log calls things ------------------------------------------------------------

    def _place(self, bssid: str) -> str:
        """How the log names a radio: its list and its position there, never its address.

        ``1.3`` is the third BSSID of the first list, in the order the text entity of that
        list shows them in Home Assistant; ``-`` is a BSSID that is no longer declared.
        """
        for number, slot in enumerate(self._slots, 1):
            if bssid in slot:
                return f"{number}.{sorted(slot).index(bssid) + 1}"
        return "-"

    def _client_number(self, mac: str) -> int:
        """How the log names a client: a number given in the order clients are met in this run."""
        number = self._client_numbers.get(mac)
        if number is None:
            self._client_count += 1
            number = self._client_numbers[mac] = self._client_count
        return number

    # Lifecycle ---------------------------------------------------------------------------

    async def run(self, stop: asyncio.Event) -> None:
        """Listen until ``stop`` is set, then give the card back."""
        _LOGGER.info("Wi-Fi listener %s starting: language=%s away_after=%ds dwell=%dms level=%s", __version__,
                     self._config.language, self._config.away_after, self._config.dwell * 1000, logs.current_level())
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
            _LOGGER.info("The card is in monitor mode and the capture is open: frequencies=%d bands=%s (GHz) width=20MHz",
                         len(self._frequencies), "/".join(bands))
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
        topics = {topic for topic, _payload in [contract.info_config(), *contract.health_configs(), *contract.slot_configs(), contract.follow_config(), contract.log_level_config(), contract.analysis_config()]}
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
        else:
            await self._forget_withdrawn(client)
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
        await client.subscribe(contract.log_level_command_topic, qos=1)
        await client.subscribe(contract.forget_command_topic, qos=1)
        await client.subscribe(contract.analysis_command_topic, qos=1)
        await client.subscribe(contract.birth_topic, qos=1)
        self._commanded = True
        _LOGGER.info("Connected to the MQTT broker and announced to Home Assistant: declared=%d radios=%d clients=%d",
                     len(self.declared), len(self._tracker.radios), len(self._tracker.clients))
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
            if topic == contract.log_level_command_topic:
                await self._set_log_level(payload)
                continue
            if topic == contract.forget_command_topic:
                await self._forget(payload)
                continue
            if topic == contract.analysis_command_topic:
                self._ask_analysis(payload)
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
        contract = self._require_contract()
        found = await self._read_retained(client, [
            f"{contract.base}/bssids/+",
            contract.follow_topic,
            f"{contract.base}/client/+/attributes",
            f"{contract.base}/client/+/state",
            f"{contract.base}/radio/+/attributes",
            f"{contract.base}/radio/+/measures",
        ])
        self._take_back(found)
        # A client taken back was placed by the last run: its first move is told from there.
        self._client_places = {mac: _client_place(known) for mac, known in self._tracker.clients.items()}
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

    async def _forget_withdrawn(self, client: aiomqtt.Client) -> None:
        """Forget the clients removed from Network Center while this listener had no session.

        The command to forget them is not retained and was lost, but their messages were cleared
        from the broker. A client the broker had received and holds no more was therefore
        removed: announced again from memory, it would come back without having been heard. One
        that is still there is met again at its next frame. A broker that lost everything,
        the BSSID lists included, says nothing: all is then announced again.
        """
        if not self._received:
            return
        base = self._require_contract().base
        found = await self._read_retained(client, [f"{base}/bssids/+", f"{base}/client/+/state"])
        if found.cut or not found.slots:
            return
        gone = sorted((self._received & self._tracker.clients.keys()) - found.seen_clients)
        for mac in gone:
            self._drop_client(mac)
            # Cleared once more: whatever is left of it goes too.
            self._removals[Kind.CLIENT, mac] = None
        if gone:
            _LOGGER.info("Forgot clients removed from Network Center while the broker was out of reach: count=%d", len(gone))

    def _drop_client(self, mac: str) -> None:
        """Erase one client from the memory of the listener, its number and its place in the log included."""
        self._tracker.forget(mac)
        self._received.discard(mac)
        self._client_numbers.pop(mac, None)
        self._client_places.pop(mac, None)

    async def _read_retained(self, client: aiomqtt.Client, topics: list[str]) -> _Retained:
        """Read what the broker retained under ``topics``, until it falls silent.

        Retained messages arrive right after a subscription: the reading ends after
        ``_RESTORE_QUIET`` without one, and is cut after ``_RESTORE_LONGEST`` whatever arrives.
        """
        contract = self._require_contract()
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

    async def _forget(self, payload: str) -> None:
        """Forget the clients removed from Network Center, and clear what the broker holds of them.

        A client the listener does not know is cleared all the same: the broker may hold what
        an earlier run left of it.
        """
        clients = parse_slot(payload)
        if not clients:
            _LOGGER.warning("A list of clients to forget was refused: it does not follow the slot form")
            return
        for mac in sorted(clients):
            self._drop_client(mac)
            await self._publish_change(Change(Kind.CLIENT, mac, Action.REMOVE))
        _LOGGER.info("Forgot clients removed from Network Center: count=%d", len(clients))

    def _ask_analysis(self, payload: str) -> None:
        """An analysis starts at the next change of channel; one asked while another runs is that one."""
        if payload.strip().lower() != START:
            _LOGGER.warning("A command of the analysis was refused: it is none the listener knows")
            return
        if self._analysis_asked:
            _LOGGER.info("An analysis of the channels is already asked or running")
            return
        self._analysis_asked = True
        self._hop_wake.set()

    async def _set_log_level(self, payload: str) -> None:
        """Apply the level chosen in Home Assistant; it holds until the listener restarts."""
        contract = self._require_contract()
        wanted, former = payload.strip().upper(), logs.current_level()
        if wanted not in logs.LEVELS:
            _LOGGER.warning("A log level was refused: it is none of the levels of the listener; the level stays %s", former)
            await self._publish(contract.log_level_topic, former)
            return
        # The change is told while the more talkative of the two levels applies.
        quieter = logs.LEVELS.index(wanted) > logs.LEVELS.index(former)
        if not quieter:
            logs.set_level(wanted)
        if wanted != former:
            _LOGGER.info("Log level changed: from=%s to=%s (until the next restart)", former, wanted)
        logs.set_level(wanted)
        await self._publish(contract.log_level_topic, wanted)

    def _apply_declared(self) -> list[Change]:
        declared = self.declared
        if self._capture is not None:
            self._capture.set_declared(declared)
        return self._tracker.set_declared(declared)

    async def _announce_all(self) -> None:
        contract = self._require_contract()
        for topic, payload in [contract.info_config(), *contract.health_configs(), *contract.slot_configs(), contract.follow_config(),
                               contract.log_level_config(), contract.analysis_config()]:
            await self._publish(topic, payload)
        await self._publish(contract.analysis_topic, self._analysis)
        await self._publish(contract.log_level_topic, logs.current_level())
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
            if change.kind is Kind.CLIENT:
                self._received.discard(change.key)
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
            received = all([await self._publish(topic, payload) for topic, payload in sent])
            if received and change.action is Action.ANNOUNCE:
                self._received.add(change.key)
            return received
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
            widths=[self._widths.get(frequency, 20) for frequency in self._listening],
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
        self._published += 1
        return True

    # Capture, channels and time ----------------------------------------------------------

    async def _event_loop(self) -> None:
        while True:
            event = await self._queue.get()
            now = self._time.now()
            self._heard_on[event.frequency] += 1
            if isinstance(event, ClientFrame):
                changes = self._tracker.client_frame(event, now)
            else:
                known = self._tracker.radios.get(event.bssid)
                channel, switching = (None, None) if known is None else (known.channel, known.switch_to)
                changes = self._tracker.beacon(event, now)
                self._tell_radio(event.bssid, channel, changes)
                radio = self._tracker.radios.get(event.bssid)
                if radio is not None and radio.switch_to is not None and radio.switch_to != switching:
                    # The plan also listens where the radio says it goes, from the next pass on.
                    _LOGGER.info("Radio announces a change of channel: radio=%s band=%s channel=%s to_frequency=%d",
                                 self._place(event.bssid), band_of(radio.frequency) or "?", radio.channel or "?", radio.switch_to)
                    self._hop_wake.set()
                if any(c.action is Action.ANNOUNCE for c in changes) or (
                    self._following == "searching" and event.bssid in self._follow
                ):
                    # A radio found, or the followed radio heard again: the plan may leave the sweep.
                    self._hop_wake.set()
            for change in changes:
                self._tell_client(change)
                await self._publish_change(change)

    def _tell_radio(self, bssid: str, channel_before: int | None, changes: list[Change]) -> None:
        """Say in the log that a radio was found, or is on another channel."""
        radio = self._tracker.radios.get(bssid)
        if radio is None:
            return
        band = band_of(radio.frequency) or "?"
        if Change(Kind.RADIO, bssid, Action.ANNOUNCE) in changes:
            _LOGGER.info("Radio found: radio=%s band=%s channel=%s width=%s standard=%s", self._place(bssid), band,
                         radio.channel or "?", radio.channel_width or "?", radio.standard or "?")
        elif channel_before is not None and radio.channel is not None and radio.channel != channel_before:
            _LOGGER.info("Radio on another channel: radio=%s band=%s channel=%d was=%d width=%s", self._place(bssid), band,
                         radio.channel, channel_before, radio.channel_width or "?")

    def _tell_client(self, change: Change) -> None:
        """Say at DEBUG what happens to a client, named by its number of this run."""
        if change.kind is not Kind.CLIENT:
            return
        client = self._tracker.clients.get(change.key)
        if change.action is Action.REMOVE or client is None:
            if _LOGGER.isEnabledFor(logging.DEBUG):
                _LOGGER.debug("Client forgotten: client=%d", self._client_number(change.key))
            self._client_numbers.pop(change.key, None)
            self._client_places.pop(change.key, None)
            return
        place = _client_place(client)
        moved = self._client_places.get(change.key, place) != place
        self._client_places[change.key] = place
        if change.action is Action.ATTRIBUTES and not moved:
            # Attributes follow a departure or a return, which has its line, and are published
            # for what the client said it can do or for its links: none of these is a move.
            return
        if not _LOGGER.isEnabledFor(logging.DEBUG):
            return
        what = {Action.ANNOUNCE: "Client met", Action.ATTRIBUTES: "Client moved"}.get(
            change.action, "Client present" if client.home else "Client away")
        _LOGGER.debug("%s: client=%d radio=%s band=%s", what, self._client_number(change.key), self._place(client.bssid), place[1] or "?")

    async def _hop_loop(self) -> None:
        plan = HopPlan(self._frequencies)
        failed_until = self._failed_until
        # The sweep in progress, as the log told it: why it runs and since when; None outside one.
        sweep_told: tuple[str, float] | None = None
        # What the last sweep told at INFO found, among which BSSIDs: a sweep that finds the same
        # again is told at DEBUG, so that a listener out of reach of a radio does not repeat itself.
        result_told: tuple[frozenset[str], frozenset[str]] | None = None
        while True:
            if self._analysis_asked:
                await self._analyse()
            now = self._time.now()
            heard = {b: (self._home_frequency(r), r.last_beacon) for b, r in self._tracker.radios.items() if r.last_beacon != NEVER}
            followed = self.followed
            cycle, sweep = plan.cycle(now, self.declared, heard, followed, self._announced_switches(now))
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
                sweep_told = None
                self._hop_wake.clear()
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._hop_wake.wait(), 60.0)
                continue
            reason = plan.reason or "none"
            if sweep and (sweep_told is None or sweep_told[0] != reason):
                sweep_told = (reason, now)
                _LOGGER.info("Sweep of every frequency: reason=%s frequencies=%d declared=%d", reason, len(cycle), len(self.declared))
            elif not sweep and sweep_told is not None:
                sweep_told = None
            completed = True
            # What is heard on each frequency during this pass and what its hops cost, for the DEBUG line.
            heard_before = self._heard_on.copy()
            hops, hop_time = 0, 0.0
            widths: dict[int, int] = {}
            for frequency in cycle:
                tuned_before, started = self._tuned, self._time.now()
                try:
                    widths[frequency] = await self._tune(frequency)
                except RadioError as err:
                    # A frequency the card refuses is left out for an hour.
                    self._tuned = None
                    failed_until[frequency] = self._time.now() + 3600.0
                    _LOGGER.warning("Tuning failed (%s); the frequency is left out for an hour", err)
                    continue
                if self._tuned != tuned_before:
                    hops, hop_time = hops + 1, hop_time + self._time.now() - started
                await self._listen(sweep, following == "searching", now)
                if following == "searching" and self._followed_heard_since(now):
                    # Found: the search ends here, and the next pass stays on its frequency.
                    completed = False
                    break
                if self._hop_wake.is_set() and not sweep:
                    break
            if not sweep and widths != self._widths:
                # Outside a sweep the pass listens where declared radios are: the width of each
                # channel is part of the listener's state, and told when it changes.
                for frequency, width in sorted(widths.items()):
                    if width != self._widths.get(frequency, 20):
                        _LOGGER.info("Listening on a %d MHz channel: frequency=%d announced=%d", width, frequency,
                                     self._announced_width(frequency))
                self._widths = widths
                await self._publish_info()
            if _LOGGER.isEnabledFor(logging.DEBUG):
                _LOGGER.debug("Pass: sweep=%s reason=%s following=%s hops=%d hop_ms=%.1f frames=%s", sweep, reason, following, hops,
                              1000 * hop_time / hops if hops else 0.0,
                              ",".join(f"{f}/{w}:{self._heard_on[f] - heard_before[f]}" for f, w in widths.items()) or "-")
            if sweep and completed:
                result_told = self._sweep_done(plan, now, result_told)

    async def _analyse(self) -> None:
        """Listen to every channel in turn and publish how busy each one was.

        The clients heard on the way stay followed; those of the other channels are heard less
        while it lasts. An analysis the card or the capture does not allow ends as failed, and
        the listener goes on as before.
        """
        now, usable = self._time.now(), [f for f in self._frequencies if self._failed_until.get(f, NEVER) <= self._time.now()]
        dwell = max(min(_ANALYSIS_DWELL, _ANALYSIS_LONGEST / max(len(usable), 1)), _ANALYSIS_SHORTEST)
        started, expected = self._time.wall(now), dwell * len(usable)
        capture, topic = self._capture, self._require_contract().analysis_topic
        meter = AirtimeMeter(self.declared, frozenset(self._tracker.clients))
        lost = self._dropped_in_all()
        try:
            if capture is None or not usable:
                raise CaptureError("no channel can be listened to")
            capture.measure(meter)
            self._analysis = analysis_payload(ANALYSING, dwell=dwell, expected=expected, started=started)
            await self._publish(topic, self._analysis)
            _LOGGER.info("Analysis of the channels: frequencies=%d dwell=%.1f s", len(usable), dwell)
            try:
                listened = await self._listen_to_each(capture, usable, dwell)
                # What the socket still holds belongs to the last channel.
                await asyncio.sleep(_ANALYSIS_REST)
            finally:
                capture.measure(None)
        except (CaptureError, RadioError) as err:
            self._analysis = analysis_payload(ANALYSIS_FAILED, dwell=dwell, expected=expected, started=started, finished=self._time.wall())
            _LOGGER.warning("The analysis of the channels failed: %s", err)
        else:
            found = [meter.occupancy(frequency, microseconds, counted) for frequency, microseconds, counted in listened]
            self._analysis = analysis_payload(ANALYSED, dwell=dwell, expected=expected, started=started, finished=self._time.wall(), channels=found)
            _LOGGER.info("Analysis done: channels=%d frames=%d counted_by_card=%d dropped=%d in %.0f s", len(found), meter.frames,
                         sum(item.counted is not None for item in found), self._dropped_in_all() - lost, self._time.now() - now)
        self._analysis_asked = False
        await self._publish(topic, self._analysis)

    async def _listen_to_each(self, capture: Capture, frequencies: list[int], dwell: float) -> list[tuple[int, float, int | None]]:
        """Stay ``dwell`` on each frequency; how long it was listened to, in microseconds, and the share the card counted busy.

        A frequency the card refuses is left out. RadioError when it refuses them all, CaptureError
        when the capture stopped on the way, even opened again since: a channel nobody listened to
        would read as a free one.
        """
        ticking, opened = asyncio.get_running_loop().time, capture.openings
        found: list[tuple[int, float, int | None]] = []
        for frequency in frequencies:
            self._tuned = None
            try:
                await self._card.tune(frequency)
            except RadioError as err:
                self._failed_until[frequency] = self._time.now() + 3600.0
                _LOGGER.warning("Tuning failed (%s); the frequency is left out for an hour", err)
                continue
            before, since = await self._card.survey(frequency), ticking()
            await asyncio.sleep(dwell)
            elapsed = ticking() - since
            if not capture.running or capture.openings != opened:
                raise CaptureError("the capture stopped")
            found.append((frequency, elapsed * 1_000_000, _counted(before, await self._card.survey(frequency), elapsed)))
        if not found:
            raise RadioError("tuning: no frequency was accepted")
        return found

    def _announced_switches(self, now: float) -> dict[str, int]:
        """The frequency each radio said it is about to move to, while that is recent and it is not there yet."""
        return {bssid: radio.switch_to for bssid, radio in self._tracker.radios.items()
                if radio.switch_to is not None and now - radio.switch_heard < _SWITCH_WATCH
                and radio.switch_to != self._home_frequency(radio)}

    async def _listen(self, sweep: bool, searching: bool, since: float) -> None:
        """Stay on the frequency the card is tuned on for the time of a dwell.

        Among the frequencies of the declared radios that time is long: each change of channel
        costs some work and a moment without hearing anything. A sweep only looks for beacons,
        which come ten times a second, and takes the card away from its radios: it is short.
        Outside a sweep, a wake-up means the plan changed: the listening ends there. In a sweep
        every frequency keeps its whole time, or the radios found first (each one wakes the plan)
        would take it from the frequencies that follow; only the followed radio heard again
        since ``since`` ends a search early. The time is counted on the clock the wait itself uses.
        """
        ticking = asyncio.get_running_loop().time
        listen_until = ticking() + (min(self._config.dwell, _SWEEP_DWELL) if sweep else self._config.dwell)
        while (remaining := listen_until - ticking()) > 0:
            self._hop_wake.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._hop_wake.wait(), remaining)
            if not sweep or (searching and self._followed_heard_since(since)):
                break

    def _sweep_done(self, plan: HopPlan, started: float, told: tuple[frozenset[str], frozenset[str]] | None,
                    ) -> tuple[frozenset[str], frozenset[str]]:
        """Record a sweep that went through every frequency and say what it found; returns what was told.

        A sweep that finds the same radios among the same BSSIDs as the last one told is said at
        DEBUG only: a listener out of reach of a declared radio does not repeat itself.
        """
        ended = self._time.now()
        declared = self.declared
        found = frozenset(b for b in declared if (radio := self._tracker.radios.get(b)) is not None and radio.last_beacon >= started)
        plan.swept(ended, declared, found)
        level = logging.DEBUG if told == (found, declared) else logging.INFO
        _LOGGER.log(level, "Sweep done: heard=%d of declared=%d on frequencies=%d in %.0f s", len(found), len(declared),
                    len({self._home_frequency(self._tracker.radios[b]) for b in found}), ended - started)
        if len(found) < len(declared):
            _LOGGER.log(level, "Not heard in this sweep: %s", ", ".join(
                f"radio={place}" for place in sorted(self._place(b) for b in declared - found)))
        return found, declared

    def _announced_width(self, frequency: int) -> int:
        """The widest channel the declared radios heard on ``frequency`` announce, in MHz; 20 when none says more."""
        declared = self.declared
        return max((radio.channel_width or 20 for bssid, radio in self._tracker.radios.items()
                    if bssid in declared and radio.last_beacon != NEVER and self._home_frequency(radio) == frequency), default=20)

    async def _tune(self, frequency: int) -> int:
        """Tune the card on ``frequency``, as wide as the radios there announce and the card accepts; returns the width.

        A radio sends most of its data frames as wide as its channel, and a card on 20 MHz
        does not decode them: its clients would then be heard through their narrow frames
        only. The card is asked for the widest channel that is not wider than the radios
        announce; a width it refuses on a frequency is not asked there again, and the next
        narrower one is used, down to 20 MHz, which every card accepts.
        """
        announced = self._announced_width(frequency)
        for width in WIDTHS:
            if width > announced:
                continue
            centre = wide_centre(frequency, width)
            if width > 20 and (centre is None or (frequency, width) in self._width_refused):
                continue
            if self._tuned == (frequency, width):
                return width
            try:
                await self._card.tune(frequency, width, centre)
            except RadioError:
                if width == 20:
                    raise
                self._width_refused.add((frequency, width))
                _LOGGER.warning("The card refused a %d MHz channel: frequency=%d; a narrower one is used, and clients that "
                                "send wider may be heard less often", width, frequency)
                continue
            self._tuned = (frequency, width)
            return width
        raise RadioError("tuning: no channel width is left to try")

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
                self._tell_client(change)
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
            if now >= self._summary_due:
                self._summary_due = now + _SUMMARY_EVERY
                self._tell_summary(now)
            await asyncio.sleep(_HEALTH_EVERY)

    def _tell_summary(self, now: float) -> None:
        """One line that says where the listener stands; the counts start again after it."""
        radios = self._tracker.radios
        declared = self.declared
        heard = sum(1 for b in declared if (radio := radios.get(b)) is not None and now - radio.last_beacon < RADIO_SILENT)
        clients = self._tracker.clients.values()
        state = ERROR if (self._capture is not None and not self._capture.running) or self._deaf else LISTENING if declared else IDLE
        _LOGGER.info(
            "Summary: state=%s broker=%s radios_heard=%d of declared=%d clients_present=%d of known=%d frames_per_minute=%d "
            "dropped_per_minute=%d frequencies=%d following=%s published=%d",
            state, "connected" if self._client is not None else "disconnected", heard, len(declared),
            sum(1 for client in clients if client.home), len(self._tracker.clients), self._rates[0], self._rates[1],
            len(self._listening), self._following, self._published)
        self._published = 0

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
        with contextlib.suppress(OSError):
            health.write(self._config.health_file, healthy, round(self._time.wall()))

    def _require_contract(self) -> Contract:
        if self._contract is None:
            raise RuntimeError("the listener has not started")
        return self._contract


def _client_place(client: Client) -> tuple[str, str | None]:
    """The radio and the band a client is placed with, which a move changes."""
    return client.bssid, band_of(client.frequency)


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


def _counted(before: tuple[int, int] | None, after: tuple[int, int] | None, elapsed: float) -> int | None:
    """The share of ``elapsed`` seconds the card counted as busy, in percent; None when its counters say nothing of it.

    Some cards count from their start and others from each change of channel; counters that
    moved for less than half of the time did not follow the listening.
    """
    if after is None:
        return None
    active, busy = after
    if before is not None and before[0] <= active and before[1] <= busy:
        active, busy = active - before[0], busy - before[1]
    return round(100 * min(busy / active, 1)) if active >= 500 * elapsed else None
