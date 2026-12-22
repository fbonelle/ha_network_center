"""Passive Wi-Fi listeners: what they hear, read through Home Assistant, and the BSSIDs they listen to.

A listener (the Docker service in ``listener/`` or an ESPHome device) hears, without
transmitting, the frames exchanged with the access points Network Center declares, and
publishes them to Home Assistant through MQTT discovery, following ``docs/listener-contract.md``.
Network Center never speaks to a listener directly: it reads its entities, and it fills the
four ``text`` entities through which the listener receives the BSSIDs to keep. Those slots
are the only entities of another integration Network Center writes to.

Entities are recognised by the unique identifiers the contract gives them
(``hnc_listener_<id>_<object_id>``, on the MQTT platform), so a listener needs no setting:
its client trackers are matched to equipment by the client's MAC address.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from homeassistant.helpers import device_registry as dr

from .network_sources import bssid as parse_bssid
from .radios import BAND_WIDTHS, STANDARD_BANDS

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant, State

    from .topology import Topology

_LOGGER = logging.getLogger(__name__)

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
# How long a write may take before it is given up; it is tried again at a later refresh.
WRITE_TIMEOUT_SECONDS = 10.0
# How long the list of listener entities is kept before the entity registry is read again.
INDEX_SECONDS = 30.0

# The bands a listener that does not say which it supports is read as hearing. One that
# hears 6 GHz says so, and is then given the 6 GHz radios too.
DEFAULT_BANDS = frozenset({2.4, 5.0})
_BANDS = {"2.4": 2.4, "5": 5.0, "6": 6.0}

_UNIQUE_ID = re.compile(r"hnc_listener_([0-9a-f]{12})_(client_[0-9a-f]{12}|radio_[0-9a-f]{12}|bssids_[1-4]|status)")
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
    return frozenset(_BANDS[band] for band in listed if isinstance(band, str) and band in _BANDS) or DEFAULT_BANDS


def tracker_is_current(entry: Any, state: State | None, states: Any, entities: Any) -> bool:
    """Whether a listener's client tracker says, now, that the client is heard.

    A listener publishes a client when it joins, moves, leaves or comes back, never on a
    schedule: a tracker that says ``home`` holds for as long as its listener is online and
    listening, whatever its age, since the listener itself turns it ``not_home`` once the
    client has not been heard for its away delay. A listener that is offline, idle or in
    error says nothing through the trackers it left.
    """
    found = listener_object(entry)
    if found is None or state is None or state.state != "home":
        return False
    status = entities.async_get_entity_id("sensor", "mqtt", f"hnc_listener_{found[0]}_status")
    return status is not None and listener_state(states.get(status)) == "listening"


@dataclass
class Listener:
    """The entities of one listener, by what they are."""
    listener_id: str
    device_id: str | None = None
    status: str | None = None
    slots: dict[int, str] = field(default_factory=dict)
    clients: list[str] = field(default_factory=list)
    radios: list[str] = field(default_factory=list)


@dataclass
class ListenerIndex:
    """Every listener's entities, read from the entity registry."""
    listeners: dict[str, Listener] = field(default_factory=dict)

    @classmethod
    def read(cls, registry: Any) -> ListenerIndex:
        """Read the entities of every listener from the entity registry (``er.async_get``)."""
        index = cls()
        entries: Mapping[str, Any] | None = getattr(registry, "entities", None)
        for entry in entries.values() if entries is not None else ():
            if (found := listener_object(entry)) is None or entry.disabled_by:
                continue
            listener_id, object_id = found
            listener = index.listeners.setdefault(listener_id, Listener(listener_id))
            listener.device_id = listener.device_id or entry.device_id
            if object_id == "status":
                listener.status = entry.entity_id
            elif object_id.startswith("bssids_"):
                listener.slots[int(object_id[-1])] = entry.entity_id
            elif object_id.startswith("client_"):
                listener.clients.append(entry.entity_id)
            else:
                listener.radios.append(entry.entity_id)
        return index

    def client_trackers(self) -> list[str]:
        return [entity for listener in self.listeners.values() for entity in listener.clients]

    def radio_sensors(self) -> list[str]:
        return [entity for listener in self.listeners.values() for entity in listener.radios]


class ListenerCache:
    """The listener index, read again from the entity registry at most every ``INDEX_SECONDS``."""

    def __init__(self) -> None:
        self._index = ListenerIndex()
        self._read_at = float("-inf")

    def get(self, entities: Any, now: float | None = None) -> ListenerIndex:
        moment = time.monotonic() if now is None else now
        if moment - self._read_at >= INDEX_SECONDS:
            self._index = ListenerIndex.read(entities)
            self._read_at = moment
        return self._index

    def forget(self) -> None:
        """Read the registry again at the next request (a listener appeared or went)."""
        self._read_at = float("-inf")


@dataclass(frozen=True)
class Heard:
    """A client a listener hears now with a declared BSSID."""
    entity_id: str
    bssid: str
    band_ghz: float | None
    at: float


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def heard_clients(index: ListenerIndex, states: Any, radios: Mapping[str | None, str]) -> dict[str, Heard]:
    """The clients heard now, by MAC address: the latest report of each among every listener.

    A tracker counts while it is ``home`` (heard within its listener's away delay) with a
    BSSID the topology declares, and while its listener is listening: one that is offline,
    idle or in error says nothing through the trackers it left. A listener publishes a
    client when it joins, moves or comes back, so between two listeners that hear one
    client the most recent of those changes decides.
    """
    heard: dict[str, Heard] = {}
    for listener in index.listeners.values():
        if listener_state(states.get(listener.status) if listener.status else None) != "listening":
            continue
        for entity_id in listener.clients:
            state = states.get(entity_id)
            if state is None or state.state != "home":
                continue
            attributes = state.attributes
            mac = parse_bssid(attributes["mac"]) if isinstance(attributes.get("mac"), str) else None
            address = parse_bssid(attributes["bssid"]) if isinstance(attributes.get("bssid"), str) else None
            if mac is None or address is None or address not in radios:
                continue
            at = _number(attributes.get("last_seen_ts")) or state.last_reported.timestamp()
            if (previous := heard.get(mac)) is None or at > previous.at:
                heard[mac] = Heard(entity_id, address, _BANDS.get(str(attributes.get("band"))), at)
    return heard


def heard_radios(index: ListenerIndex, states: Any, radios: Mapping[str | None, str]) -> dict[str, dict[str, Any]]:
    """What the listeners hear of each declared radio: its band, channel, channel width and standard.

    Only values the radio declarations accept are kept (a standard that exists on the band, a
    width the band allows), so that the panel can offer them as they are. A listener publishes
    a radio when what it announces changes: between two listeners that hear one radio, the one
    that reported last tells it. Times are left out: a radio's facts change rarely, and the
    published rows change with them only.
    """
    found: dict[str, dict[str, Any]] = {}
    reported: dict[str, float] = {}
    for entity_id in index.radio_sensors():
        state = states.get(entity_id)
        if state is None or state.state in _UNAVAILABLE:
            continue
        attributes = state.attributes
        address = parse_bssid(attributes["bssid"]) if isinstance(attributes.get("bssid"), str) else None
        band = _BANDS.get(str(attributes.get("band")))
        if address is None or address not in radios or band is None:
            continue
        at = state.last_reported.timestamp()
        if address in reported and at <= reported[address]:
            continue
        reported[address] = at
        facts: dict[str, Any] = {"bssid": address, "band_ghz": band}
        if isinstance(channel := attributes.get("channel"), int) and not isinstance(channel, bool) and channel > 0:
            facts["channel"] = channel
        standard = attributes.get("standard")
        if isinstance(standard, str) and band in STANDARD_BANDS.get(standard, ()):
            facts["standard"] = standard
        width = attributes.get("channel_width")
        if isinstance(width, int) and not isinstance(width, bool) and width in BAND_WIDTHS[band]:
            facts["channel_width_mhz"] = width
        found[address] = facts
    return found


def declared_bssids(topology: Topology, bands: Collection[float] | None = None) -> list[str]:
    """The BSSIDs the topology declares, sorted, as the slots carry them (12 hexadecimal digits).

    With ``bands``, those a listener of these bands can hear: the BSSIDs of the radios
    declared on them, and those whose band is not declared, which any listener may hear.
    """
    sources = topology.network_sources
    return sorted(address.replace(":", "") for address in sources.radios
                  if address and (bands is None or (band := sources.radio_bands.get(address)) is None or band in bands))


def declared_radio_count(topology: Topology, bands: Collection[float]) -> int:
    """How many declared radios a listener of these bands is given a BSSID of.

    A radio counts once however many networks it broadcasts; the names whose band is not
    declared stand for one radio, which any listener may hear.
    """
    return sum(1 for node in topology.nodes.values() for radio in node.wifi_radios
               if (radio.band_ghz is None or radio.band_ghz in bands) and any(network.bssid for network in radio.networks))


def slot_values(bssids: Collection[str], enabled: bool) -> tuple[list[str], int]:
    """The value of each of the four slots, filled in order, and how many BSSIDs did not fit.

    With the source turned off every slot is empty: the listener then keeps no frame at all.
    """
    if not enabled:
        return [""] * SLOT_COUNT, 0
    listed = list(bssids)
    values = [" ".join(listed[n * SLOT_SIZE:(n + 1) * SLOT_SIZE]) for n in range(SLOT_COUNT)]
    return values, max(0, len(listed) - SLOT_COUNT * SLOT_SIZE)


class ListenerSlots:
    """Keeps the BSSID slots of every listener equal to what Network Center declares.

    At each refresh the four slots of each listener are compared with the declared BSSIDs of
    the bands that listener supports (several listeners need not hear the same bands);
    only a slot whose published value differs is written, with ``text.set_value``, and the
    same value is not written again to the same slot within ``WRITE_RETRY_SECONDS``. A slot
    whose listener is offline is left alone: the value would be lost, and it is written when
    the listener publishes its slots again. Writes run as tasks, never in the refresh itself,
    and stopping the runtime cancels those still in flight.
    """

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._written: dict[str, tuple[str, float]] = {}
        # The writes in flight, by slot: an unload or a pause cancels them.
        self._pending: dict[str, Any] = {}
        self.overflow = 0
        self._failing: str | None = None

    def reconcile(self, index: ListenerIndex, topology: Topology, enabled: bool, now: float) -> int:
        """Write the slots that differ; returns how many writes were started."""
        started = overflow = 0
        for listener in index.listeners.values():
            status = self.hass.states.get(listener.status) if listener.status else None
            values, left_out = slot_values(declared_bssids(topology, supported_bands(status)), enabled)
            overflow = max(overflow, left_out)
            for number, entity_id in listener.slots.items():
                state = self.hass.states.get(entity_id)
                if state is None or state.state in _UNAVAILABLE or entity_id in self._pending:
                    continue
                wanted = values[number - 1]
                if state.state == wanted:
                    self._written.pop(entity_id, None)
                    continue
                last = self._written.get(entity_id)
                if last is not None and last[0] == wanted and now - last[1] < WRITE_RETRY_SECONDS:
                    continue
                self._written[entity_id] = (wanted, now)
                self._pending[entity_id] = self.hass.async_create_task(self._write(entity_id, wanted), eager_start=False)
                started += 1
        if overflow != self.overflow:
            # The largest number of BSSIDs one listener could not be given.
            self.overflow = overflow
            if overflow:
                _LOGGER.warning("Declared BSSIDs exceed the listener slots: left_out=%d", overflow)
        if started:
            _LOGGER.debug("Listener slots written: count=%d, enabled=%s", started, enabled)
        return started

    async def _write(self, entity_id: str, value: str) -> None:
        try:
            async with _timeout(WRITE_TIMEOUT_SECONDS):
                await self.hass.services.async_call("text", "set_value", {"entity_id": entity_id, "value": value},
                                                    blocking=True)
        except Exception as err:  # noqa: BLE001 - a failed write is tried again at a later refresh
            if self._failing != type(err).__name__:
                self._failing = type(err).__name__
                _LOGGER.warning("Listener slot write failed: error=%s; tried again later", type(err).__name__)
        else:
            if self._failing is not None:
                self._failing = None
                _LOGGER.info("Listener slot writes recovered")
        finally:
            self._pending.pop(entity_id, None)

    def cancel(self) -> None:
        """Cancel the writes in flight: the runtime stops, and leaves no task behind."""
        for task in self._pending.values():
            if task is not None:
                task.cancel()
        self._pending.clear()


def _timeout(seconds: float) -> Any:
    import asyncio
    return asyncio.timeout(seconds)


def listener_rows(hass: HomeAssistant, index: ListenerIndex, devices: Any,
                  topology: Topology | None = None) -> list[dict[str, Any]]:
    """Each listener as the network sources describe it.

    Its identifier and name, its state, and, while it is online, the bands it hears, the
    BSSIDs it listens to and the clients it hears; for one that is offline, since when.
    With the topology, a listener that listens also says how many declared radios it is
    given: a radio counts once, whatever the number of its networks.
    """
    rows = []
    for listener in sorted(index.listeners.values(), key=lambda item: item.listener_id):
        device = devices.async_get(listener.device_id) if listener.device_id else None
        status = hass.states.get(listener.status) if listener.status else None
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
            for key in ("declared", "clients"):
                if isinstance(value := attributes.get(key), int) and not isinstance(value, bool):
                    row[key] = value
        rows.append(row)
    return rows


def listeners_to_check(hass: HomeAssistant, index: ListenerIndex, devices: Any, enabled: bool) -> list[dict[str, Any]]:
    """The listeners that need attention: one that is offline, or whose capture stopped.

    Each with its name and what is wrong, in the order of their identifiers. Nothing while
    the source is off, and nothing without a listener: a listener is optional.
    """
    if not enabled:
        return []
    return [{"name": row["name"], "state": row["state"]} for row in listener_rows(hass, index, devices)
            if row["state"] in ("offline", "error")]


def client_states(index: ListenerIndex, states: Any) -> Mapping[str, State]:
    """The current states of the client trackers, by entity."""
    return {entity: state for entity in index.client_trackers() if (state := states.get(entity)) is not None}
