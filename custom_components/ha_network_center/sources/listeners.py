"""Passive Wi-Fi listeners: what they hear, read through Home Assistant, and the BSSIDs they listen to.

A listener (the Docker service in ``agent/`` or an ESPHome device) hears, without
transmitting, the frames exchanged with the access points Network Center declares, and
publishes them to Home Assistant through MQTT discovery, following ``docs/listener-contract.md``.
Network Center reads a listener through its entities only. What it tells one (the BSSIDs to
keep, in four slots, the radio to follow when an administrator chose one for it, and the start
of an analysis of the channels, see ``channel_analysis``) it publishes with Home Assistant's ``mqtt.publish`` on the command topics the contract derives
from the listener's identifier, never through an entity: the discovery message of an entity
names its own command topic, and must not decide where Home Assistant publishes. Those
topics are the only place outside itself Network Center writes to, and they only ever carry
declared BSSIDs, or the word that starts an analysis.

Entities are recognised by the unique identifiers the contract gives them
(``hnc_listener_<id>_<object_id>``, on the MQTT platform), so a listener needs no setting:
its client trackers are matched to equipment by the client's MAC address.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from math import isfinite
from typing import TYPE_CHECKING, Any

from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_state_change_event

from ..model.declared_radios import bssid as parse_bssid
from ..model.radios import BAND_CHANNELS, BAND_WIDTHS, STANDARD_BANDS
from ..model.thresholds import DEFAULTS as THRESHOLD_DEFAULTS
from ..model.thresholds import signal_level
from .direct_listeners import DirectListener, Over
from ..model.spans import span

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant, State

    from ..model.topology import Topology

_LOGGER = logging.getLogger(__name__)
# How a network is protected, as a listener reports it (docs/listener-contract.md).
SECURITIES = ("open", "owe", "wep", "wpa", "wpa_wpa2", "wpa2", "wpa2_wpa3", "wpa3", "enterprise")
# The aids to roaming a radio announces: 802.11k, 802.11v and 802.11r.
ROAMING = ("k", "v", "r")

# The key of the source switch that turns the listeners off for Network Center.
LISTENER_SOURCE = "wifi_listener"
# The manufacturer and model prefix the contract gives a listener's device.
LISTENER_MANUFACTURER = "Network Center"
LISTENER_MODEL_PREFIX = "Wi-Fi listener"
# Four slots of 19 BSSIDs (12 hexadecimal digits and a space: 246 characters out of 255).
SLOT_COUNT = 4
SLOT_SIZE = 19
# A slot written with a value is not written again with the same value before this many
# seconds: a listener that does not apply it (offline, or refusing it) is not flooded.
WRITE_RETRY_SECONDS = 60.0
# The root of the listener contract's topics: a listener's own lie under it, by its identifier.
COMMAND_ROOT = "ha_network_center/listener"
# How long a write may take before it is given up; it is tried again at a later refresh.
WRITE_TIMEOUT_SECONDS = 10.0
# While supervision is paused with the listeners' source off, a listener that still holds a
# value is emptied again after this long, doubling up to the longest wait.
CLEAR_RETRY_SECONDS = 10.0
CLEAR_RETRY_LONGEST_SECONDS = 300.0
# How long the list of listener entities is kept before the entity registry is read again.
INDEX_SECONDS = 30.0

# The option that keeps the radio an administrator chose for a listener to follow: the
# listener's identifier, then one BSSID of that radio, which names the radio.
LISTENER_RADIOS = "listener_radios"
# A followed radio searched for this long makes its listener one to check: a radio that
# changes channel is found again within seconds.
FOLLOW_SILENT_SECONDS = 120.0
# How far ahead of Home Assistant's own clock a time written by a listener may lie and still
# be read: the two clocks need not agree to the second, but a later time is no time at all.
CLOCK_TOLERANCE_SECONDS = 86_400.0
# How long a listener may not hear a client before it says it away, unless it says another delay.
AWAY_SECONDS = 900.0

# The bands a listener that does not say which it supports is read as hearing. One that
# hears 6 GHz says so, and is then given the 6 GHz radios too.
DEFAULT_BANDS = frozenset({2.4, 5.0})
BANDS = {"2.4": 2.4, "5": 5.0, "6": 6.0}
# The Wi-Fi generations a client may announce, oldest first.
_STANDARDS = ("wifi4", "wifi5", "wifi6", "wifi6e", "wifi7")

_UNIQUE_ID = re.compile(
    r"hnc_listener_([0-9a-f]{12})_(client_[0-9a-f]{12}|radio_[0-9a-f]{12}(?:_stations|_utilization|_signal)?"
    r"|bssids_[1-4]|status|follow|analysis|frames|dropped|clients)")
# The measures of a radio a listener publishes as sensors of their own, by the end of their object:
# the load the radio announces about itself, and the signal this listener receives it with.
_RADIO_LOAD = ("stations", "utilization")
_RADIO_MEASURES = (*_RADIO_LOAD, "signal")
# What a listener measures of itself, as sensors too: the frames it hears and drops a minute, the clients it hears.
_HEALTH = ("frames", "dropped", "clients")
# At most this many radios a listener hears weakly are named.
MAX_WEAK_RADIOS = 8
_LISTENER_ID = re.compile(r"[0-9a-f]{12}")
_UNAVAILABLE = frozenset({"unavailable"})


def is_listener_device(device: Any) -> bool:
    """Whether a registry device is a Wi-Fi listener: it hears clients, it is not one.

    A child device (a part of another device) is never one, and has no manufacturer to read.
    """
    if isinstance(device, dr.ChildDeviceEntry):
        return False
    model = getattr(device, "model", None)
    return getattr(device, "manufacturer", None) == LISTENER_MANUFACTURER and isinstance(model, str) and (
        model.startswith(LISTENER_MODEL_PREFIX))


def listener_object(entry: Any) -> tuple[str, str] | None:
    """The listener and the object of one of its entities, from the entity's unique identifier."""
    if getattr(entry, "platform", None) != "mqtt" or not isinstance(getattr(entry, "unique_id", None), str):
        return None
    match = _UNIQUE_ID.fullmatch(entry.unique_id)
    return (match[1], match[2]) if match else None


def is_listener_tracker(entry: Any) -> bool:
    """Whether an entity is the tracker of a client a listener hears."""
    found = listener_object(entry)
    return found is not None and found[1].startswith("client_")


def listener_state(status: State | None) -> str:
    """What a listener's status entity says: ``listening``, ``idle``, ``error`` or ``offline``.

    A listener whose entity is missing or unavailable (its last will) is offline, and so is
    one that says anything the contract does not name.
    """
    if status is None or status.state not in ("listening", "idle", "error"):
        return "offline"
    return status.state


def supported_bands(status: State | None) -> frozenset[float]:
    """The bands a listener can listen on, from its status; ``DEFAULT_BANDS`` when it does not say.

    Only the bands the contract names are kept. A listener that does not say is not sent a
    6 GHz BSSID; one that names 6 GHz is.
    """
    listed = status.attributes.get("supported_bands") if status is not None else None
    if not isinstance(listed, (list, tuple)):
        return DEFAULT_BANDS
    # A listener that names no band it knows says nothing: it is read as the default.
    return frozenset(BANDS[band] for band in listed if isinstance(band, str) and band in BANDS) or DEFAULT_BANDS


def listener_listens(entry: Any, states: Any, entities: Any) -> bool:
    """Whether the listener of one of its entities is online and listening now.

    A listener that is idle (nothing declared) or whose capture stopped hears nothing, while
    its entities stay available and keep their last state. It then says nothing through
    them, present or away: it turns each of its clients away by itself once it has heard
    none for its away delay, which is no observation of their absence.
    """
    found = listener_object(entry)
    if found is None:
        return False
    status = entities.async_get_entity_id("sensor", "mqtt", f"hnc_listener_{found[0]}_status")
    return status is not None and listener_state(states.get(status)) == "listening"


def tracker_is_current(entry: Any, state: State | None, states: Any, entities: Any) -> bool:
    """Whether a listener's client tracker says, now, that the client is heard.

    A listener publishes a client when it joins, moves, leaves or comes back, never on a
    schedule: a tracker that says ``home`` holds for as long as its listener is online and
    listening, whatever its age, since the listener itself turns it ``not_home`` once the
    client has not been heard for its away delay. A listener that is offline, idle or in
    error says nothing through the trackers it left.
    """
    return state is not None and state.state == "home" and listener_listens(entry, states, entities)


@dataclass
class Listener:
    """The entities of one listener, by what they are."""
    listener_id: str
    device_id: str | None = None
    status: str | None = None
    # The entity through which the listener is told the radio to follow; an older listener has none.
    follow: str | None = None
    # The entity that tells the analyses of the channels; an older listener has none.
    analysis: str | None = None
    slots: dict[int, str] = field(default_factory=dict)
    clients: list[str] = field(default_factory=list)
    radios: list[str] = field(default_factory=list)
    # The measure sensors of each radio (its announced clients, how busy its channel is, the
    # signal this listener receives it with): the radio's BSSID without separators, then the measure.
    measures: dict[str, dict[str, str]] = field(default_factory=dict)
    # The sensors of what the listener measures of itself, by measure.
    health: dict[str, str] = field(default_factory=dict)

    def add(self, object_id: str, entity_id: str) -> None:
        """Keep one entity by what it is, which its object says."""
        if object_id == "status":
            self.status = entity_id
        elif object_id == "follow":
            self.follow = entity_id
        elif object_id == "analysis":
            self.analysis = entity_id
        elif object_id.startswith("bssids_"):
            self.slots[int(object_id[-1])] = entity_id
        elif object_id.startswith("client_"):
            self.clients.append(entity_id)
        elif object_id in _HEALTH:
            self.health[object_id] = entity_id
        elif (measure := object_id.rpartition("_")[2]) in _RADIO_MEASURES:
            self.measures.setdefault(object_id.split("_")[1], {})[measure] = entity_id
        else:
            self.radios.append(entity_id)


@dataclass
class ListenerIndex:
    """Every listener: those on a broker by their entities, those reached directly by what they say."""
    listeners: dict[str, Listener] = field(default_factory=dict)
    # The listeners reached through the direct connection of their agent, by identifier.
    direct: dict[str, DirectListener] = field(default_factory=dict)

    @classmethod
    def read(cls, registry: Any, direct: Collection[DirectListener] = ()) -> ListenerIndex:
        """Read the entities of every listener from the entity registry (``er.async_get``), and those of ``direct``."""
        index = cls()
        entries: Mapping[str, Any] | None = getattr(registry, "entities", None)
        for entry in entries.values() if entries is not None else ():
            if (found := listener_object(entry)) is None or entry.disabled_by:
                continue
            listener_id, object_id = found
            listener = index.listeners.setdefault(listener_id, Listener(listener_id))
            listener.device_id = listener.device_id or entry.device_id
            listener.add(object_id, entry.entity_id)
        return index.with_direct(direct)

    def with_direct(self, direct: Collection[DirectListener]) -> ListenerIndex:
        """This index with the listeners reached directly: one that was on a broker before is read there no more."""
        if not direct:
            return self
        listeners = dict(self.listeners)
        for source in direct:
            listener = listeners[source.listener_id] = Listener(source.listener_id)
            for object_id, entity_id in source.objects().items():
                listener.add(object_id, entity_id)
        return ListenerIndex(listeners, {source.listener_id: source for source in direct})

    def over(self, states: Any) -> Any:
        """What gives the state of anything this index names, ``states`` being those of Home Assistant."""
        return Over(states, self.direct) if self.direct else states

    def radio_sensors(self) -> list[str]:
        return [entity for listener in self.listeners.values() for entity in listener.radios]


def direct_listeners(runtime: Any) -> Collection[DirectListener]:
    """The listeners a runtime reaches through the direct connection of their agent."""
    watch = getattr(runtime, "agent_watch", None)
    return watch.direct_listeners() if watch is not None else ()


class ListenerCache:
    """The listener index, read again from the entity registry at most every ``INDEX_SECONDS``."""

    def __init__(self, direct: Callable[[], Collection[DirectListener]] = tuple) -> None:
        self._index = ListenerIndex()
        self._read_at = float("-inf")
        self._direct = direct

    def get(self, entities: Any, now: float | None = None) -> ListenerIndex:
        moment = time.monotonic() if now is None else now
        if moment - self._read_at >= INDEX_SECONDS:
            self._index = ListenerIndex.read(entities)
            self._read_at = moment
        # What an agent tells is at hand: it is read each time.
        return self._index.with_direct(self._direct())


@dataclass(frozen=True)
class Heard:
    """A client a listener hears, or heard last, with a declared BSSID, and when."""
    entity_id: str
    bssid: str
    band_ghz: float | None
    at: float
    # The time of its last frame, when the listener gives it, since when that listener listens, and which one it is.
    frame_at: float | None = None
    listening_since: float = 0.0
    listener: str = ""


def listener_time(value: Any, latest: float) -> float | None:
    """A time a listener wrote, in seconds since the epoch, or nothing when it cannot be one.

    A listener's attributes arrive through MQTT, where any number can be written: a time is
    read only when it is a finite number, after the epoch and no later than ``latest``. A
    text, a boolean, a number that is not finite and a date out of reach say nothing, so
    that no caller ever converts or compares a value that is not a time.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        moment = float(value)
    except OverflowError:
        return None
    return moment if isfinite(moment) and 0 < moment <= latest else None


def heard_clients(index: ListenerIndex, states: Any, radios: Mapping[str | None, str]) -> dict[str, Heard]:
    """The clients heard now, by MAC address: the latest report of each among every listener.

    A tracker counts while it is ``home`` (heard within its listener's away delay) with a
    BSSID the topology declares, and while its listener is listening: one that is offline,
    idle or in error says nothing through the trackers it left. A listener publishes a
    client when it joins, moves or comes back, so between two listeners that hear one
    client the most recent of those changes decides.
    """
    heard: dict[str, Heard] = {}
    states = index.over(states)
    for name, listener in index.listeners.items():
        if not _listening(listener, states):
            continue
        since = states.get(listener.status).last_changed.timestamp()
        for entity_id in listener.clients:
            state = states.get(entity_id)
            if state is None or state.state != "home" or (client := _declared_client(state, radios)) is None:
                continue
            mac, address = client
            reported = state.last_reported.timestamp()
            seen = listener_time(state.attributes.get("last_seen_ts"), reported + CLOCK_TOLERANCE_SECONDS)
            at = seen or reported
            if (previous := heard.get(mac)) is None or at > previous.at:
                # A frame is never later than the message that tells it, whatever the listener's clock says.
                heard[mac] = Heard(entity_id, address, BANDS.get(str(state.attributes.get("band"))), at,
                                   min(seen, reported) if seen else None, since, name)
    return heard


def last_heard(index: ListenerIndex, states: Any, radios: Mapping[str | None, str], now: float) -> dict[str, Heard]:
    """The clients no listener hears now, by MAC address: the declared BSSID each was last heard with, and when.

    A listener that no longer hears a client keeps, with its tracker, the BSSID and the time
    of its last frame (``last_seen_ts``): a fact of the past, which stays true while the
    listener is idle or its capture stopped. Silence is no departure: a client that talks
    rarely, or that a listener shared between several channels misses, is still where it was.
    Without that time a report says nothing, and the latest one decides between two listeners.
    """
    found: dict[str, Heard] = {}
    states = index.over(states)
    for listener in index.listeners.values():
        listening = _listening(listener, states)
        for entity_id in listener.clients:
            state = states.get(entity_id)
            if (state is None or state.state not in ("home", "not_home") or (listening and state.state == "home")
                    or (client := _declared_client(state, radios)) is None):
                continue
            at = listener_time(state.attributes.get("last_seen_ts"), now + CLOCK_TOLERANCE_SECONDS)
            if at is None:
                continue
            mac, address = client
            if (previous := found.get(mac)) is None or at > previous.at:
                found[mac] = Heard(entity_id, address, BANDS.get(str(state.attributes.get("band"))), min(at, now))
    return found


def listening_now(index: ListenerIndex, states: Any) -> frozenset[str]:
    """The listeners that hear now, whatever they hear."""
    states = index.over(states)
    return frozenset(name for name, listener in index.listeners.items() if _listening(listener, states))


def listened_bands(index: ListenerIndex, states: Any) -> frozenset[float]:
    """The bands the listeners that listen now can hear, all of them together."""
    states = index.over(states)
    return frozenset().union(*(supported_bands(states.get(listener.status) if listener.status else None)
                               for listener in index.listeners.values() if _listening(listener, states)))


def _listening(listener: Listener, states: Any) -> bool:
    """Whether a listener hears now what its trackers say."""
    return listener_state(states.get(listener.status) if listener.status else None) == "listening"


def _declared_client(state: State, radios: Mapping[str | None, str]) -> tuple[str, str] | None:
    """The MAC address of a client's tracker and the declared BSSID it names, when it gives both."""
    attributes = state.attributes
    mac = parse_bssid(attributes["mac"]) if isinstance(attributes.get("mac"), str) else None
    address = parse_bssid(attributes["bssid"]) if isinstance(attributes.get("bssid"), str) else None
    return (mac, address) if mac is not None and address is not None and address in radios else None


def client_capabilities(index: ListenerIndex, states: Any) -> dict[str, dict[str, Any]]:
    """What each client said it can do when it asked to join, by MAC address.

    A listener keeps it with the client's tracker (``capabilities``: the newest Wi-Fi
    generation the client announced, the bands of the operating classes it listed, and when
    that was learnt). It is a fact of the device, read whether the client is heard now or
    not, from every listener that is available: the newest generation and every band any of
    them heard, dated from the latest. Only values the radio declarations know are kept.
    """
    found: dict[str, dict[str, Any]] = {}
    states = index.over(states)
    for listener in index.listeners.values():
        for entity_id in listener.clients:
            state = states.get(entity_id)
            if state is None or state.state in _UNAVAILABLE:
                continue
            attributes = state.attributes
            mac = parse_bssid(attributes["mac"]) if isinstance(attributes.get("mac"), str) else None
            said = attributes.get("capabilities")
            if mac is None or not isinstance(said, Mapping):
                continue
            standard = said.get("standard") if said.get("standard") in _STANDARDS else None
            listed = said.get("bands")
            bands = {BANDS[str(band)] for band in (listed if isinstance(listed, list) else ()) if str(band) in BANDS}
            at = listener_time(said.get("heard_ts"), state.last_reported.timestamp() + CLOCK_TOLERANCE_SECONDS)
            if at is None or (standard is None and not bands):
                continue
            known = found.setdefault(mac, {"bands": [], "at": at})
            if standard is not None and ("standard" not in known or _STANDARDS.index(standard) > _STANDARDS.index(known["standard"])):
                known["standard"] = standard
            known["bands"] = sorted(bands.union(known["bands"]))
            known["at"] = max(known["at"], at)
    return found


def heard_radios(index: ListenerIndex, states: Any, radios: Mapping[str | None, str]) -> dict[str, dict[str, Any]]:
    """What the listeners hear of each declared radio: its band, channel, channel width, standard,
    the protection of its network, the aids to roaming and the load it announces.

    Only values the radio declarations accept are kept (a standard that exists on the band, a
    width the band allows), so that the panel can offer them as they are. A listener publishes
    a radio when what it announces changes: between two listeners that hear one radio, the one
    that heard it last tells it (``last_beacon_ts``, else the time of its report). Times are left out: a radio's facts change rarely, and the
    published rows change with them only. The load (``stations``, ``utilization`` in percent)
    comes from the radio's measure sensors, the most recent reading of each between two
    listeners; a measure that reads unknown says nothing.
    """
    found: dict[str, dict[str, Any]] = {}
    reported: dict[str, float] = {}
    states = index.over(states)
    for entity_id in index.radio_sensors():
        state = states.get(entity_id)
        if state is None or state.state in _UNAVAILABLE:
            continue
        attributes = state.attributes
        address = parse_bssid(attributes["bssid"]) if isinstance(attributes.get("bssid"), str) else None
        band = BANDS.get(str(attributes.get("band")))
        if address is None or address not in radios or band is None:
            continue
        # A listener that comes back publishes again what it last knew: the time of its report is
        # then new while its facts are old. The last beacon it heard dates them; a listener that
        # does not say when is dated by its report.
        told = state.last_reported.timestamp()
        at = listener_time(attributes.get("last_beacon_ts"), told + CLOCK_TOLERANCE_SECONDS) or told
        if address in reported and at <= reported[address]:
            continue
        reported[address] = at
        found[address] = _radio_facts(address, band, attributes)
    _read_radio_loads(index, states, found)
    return found


def _radio_facts(address: str, band: float, attributes: Mapping[str, Any]) -> dict[str, Any]:
    """What one radio sensor says of its radio, kept to the values the radio declarations accept."""
    facts: dict[str, Any] = {"bssid": address, "band_ghz": band}
    # A channel is kept only when it exists on the band of the frame: a beacon can announce any number.
    if type(channel := attributes.get("channel")) is int and channel in BAND_CHANNELS[band]:
        facts["channel"] = channel
    standard = attributes.get("standard")
    if isinstance(standard, str) and band in STANDARD_BANDS.get(standard, ()):
        facts["standard"] = standard
    width = attributes.get("channel_width")
    if isinstance(width, int) and not isinstance(width, bool) and width in BAND_WIDTHS[band]:
        facts["channel_width_mhz"] = width
    if (security := attributes.get("security")) in SECURITIES:
        facts["security"] = security
    if isinstance(roaming := attributes.get("roaming"), list):
        facts["roaming"] = [aid for aid in ROAMING if aid in roaming]
    return facts


def _read_radio_loads(index: ListenerIndex, states: Any, found: dict[str, dict[str, Any]]) -> None:
    """Add to each radio heard the load it announces: the most recent reading of each measure between two listeners."""
    measured: dict[tuple[str, str], float] = {}
    for listener in index.listeners.values():
        for compact, sensors in listener.measures.items():
            address = parse_bssid(":".join(compact[n:n + 2] for n in range(0, 12, 2)))
            if address not in found:
                continue
            # The signal a listener receives a radio with is that listener's own: it is no fact of the radio.
            for measure in _RADIO_LOAD:
                state = states.get(sensors[measure]) if measure in sensors else None
                value = _measure(state)
                if state is None or value is None or value < 0:
                    continue
                at = state.last_reported.timestamp()
                if at > measured.get((address, measure), float("-inf")):
                    measured[address, measure] = at
                    found[address][measure] = round(value)


def _measure(state: State | None) -> float | None:
    """The number a measure sensor reads, or nothing while it is unknown or unavailable."""
    try:
        value = float(state.state) if state is not None else None
    except ValueError:
        return None
    return value if value is not None and isfinite(value) else None


def reception(listener: Listener, states: Any, topology: Topology, bands: Collection[float],
              limits: Mapping[str, float] = THRESHOLD_DEFAULTS, followed: str | None = None) -> dict[str, Any]:
    """How well a listener hears the declared radios it is given: how many read good, fair and weak, and how many it does not hear.

    A radio is heard as its best BSSID is; the levels are those of a Wi-Fi signal, from the
    thresholds in force. The radios heard weakly are named (their equipment, band and place
    among the radios of that band), the weakest first, at most ``MAX_WEAK_RADIOS``. With
    ``followed``, one BSSID of the radio chosen for the listener to follow, ``followed`` is the
    level that radio is heard at, when it is heard: a listener that stays on one radio does not
    listen to the others, and the panel then says so instead of counting them as not heard. A
    listener whose card reports no signal has no such sensor, and says nothing here.
    """
    if not any("signal" in sensors for sensors in listener.measures.values()):
        return {}
    counts = {"good": 0, "fair": 0, "weak": 0, "silent": 0}
    followed_level: str | None = None
    weak: list[tuple[float, dict[str, Any]]] = []
    for node in topology.nodes.values():
        for radio in node.wifi_radios:
            addresses = sorted(network.bssid for network in radio.networks if network.bssid)
            if not addresses or radio.band_ghz is None or radio.band_ghz not in bands:
                continue
            sensors = [entity for address in addresses if (entity := listener.measures.get(address.replace(":", ""), {}).get("signal"))]
            signals = [value for entity in sensors if (value := _measure(states.get(entity))) is not None]
            if not signals:
                counts["silent"] += 1
                continue
            level = signal_level(max(signals), limits)
            counts[level] += 1
            if followed in addresses:
                followed_level = level
            if level == "weak":
                named = followed_radio(topology, addresses[0]) or {}
                weak.append((max(signals), {key: named[key] for key in ("name", "band_ghz", "index") if key in named}))
    found: dict[str, Any] = {key: value for key, value in counts.items() if value}
    if followed_level is not None:
        found["followed"] = followed_level
    if weak:
        found["weak_radios"] = [radio for _signal, radio in sorted(weak, key=lambda item: (item[0], item[1].get("name", "")))][:MAX_WEAK_RADIOS]
    return found


def declared_bssids(topology: Topology, bands: Collection[float] | None = None) -> list[str]:
    """The BSSIDs the topology declares, sorted, as the slots carry them (12 hexadecimal digits).

    With ``bands``, those a listener of these bands can hear: the BSSIDs of the radios
    declared on them, and those whose band is not declared, which any listener may hear.
    """
    declared = topology.declared_radios
    return sorted(address.replace(":", "") for address in declared.radios
                  if address and (bands is None or (band := declared.bands.get(address)) is None or band in bands))


def declared_radio_count(topology: Topology, bands: Collection[float]) -> int:
    """How many declared radios a listener of these bands is given a BSSID of.

    A radio counts once however many networks it broadcasts; the names whose band is not
    declared stand for one radio, which any listener may hear.
    """
    return sum(1 for node in topology.nodes.values() for radio in node.wifi_radios
               if (radio.band_ghz is None or radio.band_ghz in bands) and any(network.bssid for network in radio.networks))


def chosen_radios(value: Any) -> dict[str, str]:
    """The radio each listener follows, as the options keep it: listener → one BSSID of the radio.

    Read field by field: a key that is no listener identifier, or a value that is no unicast
    BSSID, is set aside alone.
    """
    if not isinstance(value, Mapping):
        return {}
    return {key: address for key, raw in value.items()
            if isinstance(key, str) and _LISTENER_ID.fullmatch(key) and isinstance(raw, str) and (address := parse_bssid(raw))}


def followed_radio(topology: Topology, bssid: str | None) -> dict[str, Any] | None:
    """The declared radio a BSSID names: its equipment, its band, its place and its BSSIDs.

    ``index`` is the place of the radio among those the equipment declares on that band
    (1, 2…), present only when it declares several. A BSSID nobody declares, or one that
    stands among the names without a band, names no radio.
    """
    if not bssid:
        return None
    for node in topology.nodes.values():
        for radio in node.wifi_radios:
            addresses = sorted(network.bssid for network in radio.networks if network.bssid)
            if bssid not in addresses or radio.band_ghz is None:
                continue
            same = [item for item in node.wifi_radios if item.band_ghz == radio.band_ghz]
            found: dict[str, Any] = {"node_id": str(node.node_id), "name": node.name, "band_ghz": radio.band_ghz,
                                     "bssids": addresses}
            if len(same) > 1:
                found["index"] = next(n for n, item in enumerate(same, 1) if item is radio)
            return found
    return None


def shown_radio(topology: Topology, bssid: str | None, status: State | None) -> dict[str, Any] | None:
    """The radio chosen for a listener as the network sources show it, or None for automatic.

    A choice holds while its radio is declared on a band the listener hears. An offline
    listener keeps its choice: its bands are not known until it is back. What a window was
    drawn with is this radio, so a write compares its ``previous`` with it and with nothing else.
    """
    radio = followed_radio(topology, bssid)
    if radio is None or (listener_state(status) != "offline" and radio["band_ghz"] not in supported_bands(status)):
        return None
    return radio


def told_radio(topology: Topology, bssid: str | None) -> dict[str, Any] | None:
    """A followed radio as a Journal line keeps it: its equipment, its band and its place on that band."""
    radio = followed_radio(topology, bssid)
    return None if radio is None else {key: radio[key] for key in ("name", "band_ghz", "index") if key in radio}


def listener_name(devices: Any, listener_id: str) -> str | None:
    """The name of a listener's device, as its user named it, from the device registry."""
    device = next(iter(devices.async_get_devices(identifiers={("mqtt", f"hnc_listener_{listener_id}")})), None)
    return (device.name_by_user or device.name) if device else None


def given_bssids(topology: Topology, bands: Collection[float] | None, follow: str = "") -> tuple[list[str], int]:
    """The declared BSSIDs one listener is given through its slots, sorted, and how many did not fit.

    ``follow`` is the value of its radio to follow (``follow_value``). A listener follows only
    BSSIDs it was also given as declared: beyond what the slots carry, the BSSIDs of the
    followed radio take their place first and the others fill what is left, in their order,
    so that a radio chosen for a listener is always one it can follow.
    """
    declared = declared_bssids(topology, bands)
    room = SLOT_COUNT * SLOT_SIZE
    if len(declared) <= room:
        return declared, 0
    first = set(follow.split()) & set(declared)
    others = [address for address in declared if address not in first][:room - len(first)]
    return sorted(first | set(others)), len(declared) - room


def follow_value(topology: Topology, chosen: str | None, bands: Collection[float], enabled: bool) -> str:
    """What a listener's radio-to-follow entity holds: the BSSIDs of the radio chosen for it.

    As a slot carries them (12 hexadecimal digits, sorted, ``SLOT_SIZE`` at most). Empty
    without a choice, while the source is off, and for a radio that is no longer declared or
    that the listener cannot hear: it then shares its time between the declared radios.
    """
    radio = followed_radio(topology, chosen) if enabled else None
    if radio is None or radio["band_ghz"] not in bands:
        return ""
    return " ".join(address.replace(":", "") for address in radio["bssids"][:SLOT_SIZE])


def follow_state(status: State | None, now: float) -> tuple[str, float | None]:
    """What a listener says it does with the radio it follows, and since when.

    ``tuned`` while it stays on that radio, ``searching`` while the radio is silent and
    looked for on every frequency, ``silent`` once that search has lasted
    ``FOLLOW_SILENT_SECONDS``, and ``off`` without a radio to follow or when the listener is
    not listening.
    """
    if status is None or listener_state(status) != "listening":
        return "off", None
    state, since = status.attributes.get("follow"), status.attributes.get("follow_since_ts")
    if state not in ("tuned", "searching"):
        return "off", None
    moment = listener_time(since, now + CLOCK_TOLERANCE_SECONDS)
    if state == "searching" and moment is not None and now - moment >= FOLLOW_SILENT_SECONDS:
        return "silent", moment
    return state, moment


def slot_values(bssids: Collection[str], enabled: bool) -> tuple[list[str], int]:
    """The value of each of the four slots, filled in order, and how many BSSIDs did not fit.

    With the source turned off every slot is empty: the listener then keeps no frame at all.
    """
    if not enabled:
        return [""] * SLOT_COUNT, 0
    listed = list(bssids)
    values = [" ".join(listed[n * SLOT_SIZE:(n + 1) * SLOT_SIZE]) for n in range(SLOT_COUNT)]
    return values, max(0, len(listed) - SLOT_COUNT * SLOT_SIZE)


def command_topic(listener_id: str, slot: int | None) -> str:
    """The contract topic a listener is told a slot on (1 to 4), or its radio to follow (None).

    Derived from the listener's identifier and from nothing else. What Network Center tells a
    listener is published there, never through the listener's entity: the discovery message of
    an entity names the topic, the template and the retain flag of its own commands, so a
    write through it would publish, with Home Assistant's rights on the broker, wherever the
    one who published that discovery chose.
    """
    return f"{COMMAND_ROOT}/{listener_id}/" + ("follow" if slot is None else f"bssids/{slot}") + "/set"


async def tell_listener(hass: HomeAssistant, direct: DirectListener | None, topic: str, payload: str) -> None:
    """Send one order of the contract: through the direct connection of a listener that has one, else through the broker."""
    if direct is not None:
        await direct.tell(topic, payload)
    else:
        await hass.services.async_call("mqtt", "publish", {"topic": topic, "payload": payload, "qos": 1, "retain": False}, blocking=True)


class ListenerSlots:
    """Keeps the BSSID slots of every listener equal to what Network Center declares.

    At each refresh the four slots of each listener are compared with the declared BSSIDs of
    the bands that listener supports (several listeners need not hear the same bands), and
    its radio-to-follow entity, when it has one, with the BSSIDs of the radio chosen for it;
    only a slot whose published value differs is written, with ``mqtt.publish`` on the command
    topic of the listener contract (``command_topic``; QoS 1, not retained), and the
    same value is not written again to the same slot within ``WRITE_RETRY_SECONDS``. The
    entity is only read, to know what the listener applied. A slot
    whose listener is offline is left alone: the value would be lost, and it is written when
    the listener publishes its slots again. Writes run as tasks, never in the refresh itself,
    and stopping the runtime cancels those still in flight. While supervision is paused no
    refresh writes to them: ``ListenerClearing`` then keeps them empty once their source is off.
    """

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._written: dict[str, tuple[str, float]] = {}
        # The writes in flight, by slot: an unload or a pause cancels them.
        self._pending: dict[str, Any] = {}
        # Counts the cancellations: a write cancelled by one ends after it, and must leave alone
        # the write that took its place for the same entity.
        self._round = 0
        self.overflow = 0
        self._failing: str | None = None

    def reconcile(self, index: ListenerIndex, topology: Topology, enabled: bool, now: float,
                  chosen: Mapping[str, str] | None = None, again_after: float = WRITE_RETRY_SECONDS) -> int:
        """Write the slots and the radio to follow that differ; returns how many writes were started.

        ``chosen`` gives, by listener, one BSSID of the radio an administrator chose for it.
        ``again_after`` is how long the same value is not written again to the same entity.
        """
        started = overflow = 0
        states = index.over(self.hass.states)
        for listener in index.listeners.values():
            status = states.get(listener.status) if listener.status else None
            bands = supported_bands(status)
            # The radio chosen for a listener that can be told one; its BSSIDs come first among those it is given.
            follow = follow_value(topology, (chosen or {}).get(listener.listener_id), bands, enabled) if listener.follow else ""
            given, left_out = given_bssids(topology, bands, follow)
            values, _beyond = slot_values(given, enabled)
            if enabled:
                overflow = max(overflow, left_out)
            # Per entity read: the contract topic its listener is commanded on, and the value wanted there.
            wanted_by_entity = {entity_id: (command_topic(listener.listener_id, number), values[number - 1])
                                for number, entity_id in listener.slots.items()}
            if listener.follow:
                wanted_by_entity[listener.follow] = (command_topic(listener.listener_id, None), follow)
            for entity_id, (topic, wanted) in wanted_by_entity.items():
                state = states.get(entity_id)
                if state is None or state.state in _UNAVAILABLE:
                    continue
                if state.state == wanted:
                    # Confirmed, even by a state published while its write is still in flight:
                    # a later change of that entity is then written at once.
                    self._written.pop(entity_id, None)
                    continue
                if entity_id in self._pending:
                    continue
                last = self._written.get(entity_id)
                if last is not None and last[0] == wanted and now - last[1] < again_after:
                    continue
                self._written[entity_id] = (wanted, now)
                self._pending[entity_id] = self.hass.async_create_task(
                    self._write(entity_id, topic, wanted, self._round, index.direct.get(listener.listener_id)), eager_start=False)
                started += 1
        if overflow != self.overflow:
            # The largest number of BSSIDs one listener could not be given.
            self.overflow = overflow
            if overflow:
                _LOGGER.warning("Declared BSSIDs exceed the listener slots: left_out=%d", overflow)
        if started:
            _LOGGER.debug("Listener slots written: count=%d, enabled=%s", started, enabled)
        return started

    async def _write(self, entity_id: str, topic: str, value: str, started_in: int, direct: DirectListener | None) -> None:
        """Send one value on its contract topic; ``entity_id`` names the write in flight, nothing more.

        ``started_in`` is the round the write was started in. A cancelled write ends after
        ``cancel`` returned, when another write may already stand for the same entity: it then
        leaves that entry alone, so the write that replaced it stays known and can be cancelled.
        """
        try:
            async with asyncio.timeout(WRITE_TIMEOUT_SECONDS):
                await tell_listener(self.hass, direct, topic, value)
        except Exception as err:  # noqa: BLE001 - a failed write is tried again at a later refresh
            if self._failing != type(err).__name__:
                self._failing = type(err).__name__
                _LOGGER.warning("Listener slot write failed: error=%s; tried again later", type(err).__name__)
        else:
            if self._failing is not None:
                self._failing = None
                _LOGGER.info("Listener slot writes recovered")
        finally:
            if started_in == self._round:
                self._pending.pop(entity_id, None)

    def cancel(self) -> None:
        """Cancel the writes in flight: the runtime stops, and leaves no task behind."""
        self._round += 1
        for task in self._pending.values():
            if task is not None:
                task.cancel()
        self._pending.clear()


def _commanded(index: ListenerIndex) -> frozenset[str]:
    """The entities that show what the listeners were told: their slots and their radio to follow."""
    return frozenset(entity_id for listener in index.listeners.values()
                     for entity_id in (*listener.slots.values(), *((listener.follow,) if listener.follow else ())))


class ListenerClearing:
    """Keeps every listener empty while supervision is paused and the listeners' source is off.

    While supervision runs, each refresh empties the slots and the radio to follow of the
    listeners once their source is off, and tries a failed write again. No refresh writes
    during a pause, so this watch takes its place for that one case. Armed, it empties the
    listeners at once, then again whenever one of their slot or follow entities changes (a
    listener back online, an earlier write acknowledged late, an entity registered
    meanwhile), and, while an available entity still holds a value, after
    ``CLEAR_RETRY_SECONDS``, doubling up to ``CLEAR_RETRY_LONGEST_SECONDS``: a write that
    failed and a write the listener never acknowledged are tried again alike. Nothing is
    written, and no timer runs, once every entity is empty or unavailable.

    Disarmed (supervision resumes, the source is turned on, the runtime stops), it removes
    its subscriptions and its timer and cancels the clears in flight, so that no clear
    lands after the source is on again.

    ``clear(index, again_after)`` empties the listeners of ``index`` without writing again
    a value written less than ``again_after`` seconds ago; ``cancel()`` cancels the writes
    in flight; ``read_index()`` reads the listeners from the entity registry.
    """

    def __init__(self, hass: HomeAssistant, clear: Callable[[ListenerIndex, float], object],
                 cancel: Callable[[], object], read_index: Callable[[], ListenerIndex]) -> None:
        self.hass = hass
        self._clear = clear
        self._cancel = cancel
        self._read_index = read_index
        self._index: ListenerIndex | None = None
        self._watched: frozenset[str] = frozenset()
        self._unlisten: Callable[[], None] | None = None
        self._untrack: Callable[[], None] | None = None
        self._timer: Callable[[], None] | None = None
        self._delay = CLEAR_RETRY_SECONDS

    @property
    def armed(self) -> bool:
        return self._index is not None

    @callback
    def arm(self) -> None:
        """Start keeping the listeners empty; a watch already armed is left as it is."""
        if self.armed:
            return
        self._unlisten = self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._registry_changed)
        self._watch(self._read_index())
        _LOGGER.debug("Listener clearing armed: entities=%d", len(self._watched))
        # The pause cancelled the writes in flight: whatever was written a moment ago is written again.
        self._run(0.0)

    @callback
    def disarm(self) -> None:
        """Stop, leaving no subscription, timer or clear in flight; a watch that is not armed is left alone."""
        if not self.armed:
            return
        for remove in (self._unlisten, self._untrack, self._timer):
            if remove is not None:
                remove()
        self._unlisten = self._untrack = self._timer = None
        self._index = None
        self._watched = frozenset()
        self._delay = CLEAR_RETRY_SECONDS
        self._cancel()
        _LOGGER.debug("Listener clearing disarmed")

    def _watch(self, index: ListenerIndex) -> None:
        """Follow the slot and follow entities of ``index``, in place of those followed before."""
        if self._untrack is not None:
            self._untrack()
        self._index = index
        self._watched = _commanded(index)
        self._untrack = (async_track_state_change_event(self.hass, self._watched, self._changed)
                         if self._watched else None)

    @callback
    def _registry_changed(self, _event: Any) -> None:
        """A listener registered, renamed or removed during the pause: follow its entities."""
        index = self._read_index()
        if _commanded(index) != self._watched:
            self._watch(index)
            self._run(self._delay)

    @callback
    def _changed(self, _event: Any) -> None:
        self._run(self._delay)

    @callback
    def told(self) -> None:
        """A listener reached directly said something: no event of Home Assistant tells it."""
        if self.armed:
            self._watch(self._read_index())
            self._run(self._delay)

    @callback
    def _retry(self, _moment: Any) -> None:
        self._timer = None
        self._delay = min(self._delay * 2, CLEAR_RETRY_LONGEST_SECONDS)
        self._run(0.0)

    def _held(self) -> int:
        """How many available entities still hold a value."""
        known = self._index.over(self.hass.states) if self._index is not None else self.hass.states
        states = (known.get(entity_id) for entity_id in self._watched)
        return sum(1 for state in states if state is not None and state.state not in _UNAVAILABLE and state.state != "")

    def _run(self, again_after: float) -> None:
        """Empty what still holds a value, and come back while something does."""
        if self._index is None:
            return
        self._clear(self._index, again_after)
        held = self._held()
        if not held:
            if self._timer is not None:
                self._timer()
                self._timer = None
            self._delay = CLEAR_RETRY_SECONDS
        elif self._timer is None:
            self._timer = async_call_later(self.hass, self._delay, self._retry)
            _LOGGER.debug("Listener clearing waits for confirmation: held=%d, retry=%s", held, span(self._delay))


def listener_rows(hass: HomeAssistant, index: ListenerIndex, devices: Any, topology: Topology | None = None,
                  chosen: Mapping[str, str] | None = None, now: float | None = None,
                  limits: Mapping[str, float] = THRESHOLD_DEFAULTS) -> list[dict[str, Any]]:
    """Each listener as the network sources describe it.

    Its identifier and name, its state, and, while it is online, the bands it hears, the
    BSSIDs it listens to, the clients it hears and the frames it hears and drops a minute
    (``frames_per_minute``, ``dropped_per_minute``), each from its measure sensor while it
    reads a number; for one that is offline, since when.
    With the topology, a listener that listens also says how many declared radios it is
    given (a radio counts once, whatever the number of its networks), how well it hears them
    (``reception``, see ``reception``, with the level of the radio it follows), whether it can be told
    a radio to follow (``can_follow``), the BSSID that names the radio chosen for it while
    that radio is declared on a band it hears (``follow``), and what it does with it
    (``follow_state``: ``tuned``, ``searching`` or ``silent``, with ``follow_since``).
    """
    rows, states = [], index.over(hass.states)
    for listener in sorted(index.listeners.values(), key=lambda item: item.listener_id):
        device = devices.async_get(listener.device_id) if listener.device_id else None
        status = states.get(listener.status) if listener.status else None
        state = listener_state(status)
        attributes = status.attributes if status is not None else {}
        row: dict[str, Any] = {"id": listener.listener_id, "name": (device.name_by_user or device.name) if device else None,
                               "state": state}
        if state == "offline":
            if status is not None:
                row["since"] = status.last_changed.isoformat()
        else:
            bands = supported_bands(status)
            row["bands"] = sorted(bands)
            if topology is not None and state == "listening":
                row["radios"] = declared_radio_count(topology, bands)
                if heard := reception(listener, states, topology, bands, limits, (chosen or {}).get(listener.listener_id)):
                    row["reception"] = heard
            if isinstance(value := attributes.get("declared"), int) and not isinstance(value, bool):
                row["declared"] = value
            for key, measure in (("clients", "clients"), ("frames_per_minute", "frames"), ("dropped_per_minute", "dropped")):
                value = _measure(states.get(listener.health[measure])) if measure in listener.health else None
                if value is not None and value >= 0:
                    row[key] = round(value)
        if topology is not None and listener.follow:
            row["can_follow"] = True
            radio = shown_radio(topology, (chosen or {}).get(listener.listener_id), status)
            if radio is not None:
                row["follow"] = radio["bssids"][0]
                doing, since = follow_state(status, time.time() if now is None else now)
                if doing != "off":
                    row["follow_state"] = doing
                    if since is not None:
                        row["follow_since"] = datetime.fromtimestamp(since, UTC).isoformat()
        rows.append(row)
    return rows


def listeners_to_check(hass: HomeAssistant, index: ListenerIndex, devices: Any, enabled: bool,
                       topology: Topology | None = None, chosen: Mapping[str, str] | None = None,
                       now: float | None = None, quiet: Collection[str] = ()) -> list[dict[str, Any]]:
    """The listeners that need attention, each with its identifier, its name and what is wrong.

    One that is offline (``offline``), one whose capture stopped (``error``), and one that no
    longer hears the radio it follows (``silent``), in the order of their identifiers.
    Nothing while the source is off, and nothing without a listener: a listener is optional.
    Nor of one whose agent says itself why it does not listen (``quiet``).
    """
    if not enabled:
        return []
    found = []
    for row in listener_rows(hass, index, devices, topology, chosen, now):
        state = row["state"] if row["state"] in ("offline", "error") else "silent" if row.get("follow_state") == "silent" else None
        if state and row["id"] not in quiet:
            found.append({"id": row["id"], "name": row["name"], "state": state})
    return found
