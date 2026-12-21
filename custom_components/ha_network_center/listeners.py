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
    """The clients heard now, by MAC address: the latest frame of each among every listener.

    A tracker counts while it is ``home`` (heard within the listener's away delay) with a
    BSSID the topology declares; the most recent frame wins when two listeners hear it.
    """
    heard: dict[str, Heard] = {}
    for entity_id in index.client_trackers():
        state = states.get(entity_id)
        if state is None or state.state != "home":
            continue
        attributes = state.attributes
        mac = parse_bssid(attributes["mac"]) if isinstance(attributes.get("mac"), str) else None
        address = parse_bssid(attributes["bssid"]) if isinstance(attributes.get("bssid"), str) else None
        if mac is None or address is None or address not in radios:
            continue
        band = {"2.4": 2.4, "5": 5.0}.get(str(attributes.get("band")))
        at = _number(attributes.get("last_seen_ts")) or state.last_reported.timestamp()
        if (previous := heard.get(mac)) is None or at > previous.at:
            heard[mac] = Heard(entity_id, address, band, at)
    return heard


def heard_radios(index: ListenerIndex, states: Any, radios: Mapping[str | None, str]) -> dict[str, dict[str, Any]]:
    """What the listeners hear of each declared radio: its band, channel, channel width and standard.

    Only values the radio declarations accept are kept (a standard that exists on the band, a
    width the band allows), so that the panel can offer them as they are. Times are left out:
    a radio's facts change rarely, and the published rows change with them only.
    """
    found: dict[str, dict[str, Any]] = {}
    for entity_id in index.radio_sensors():
        state = states.get(entity_id)
        if state is None or state.state in _UNAVAILABLE:
            continue
        attributes = state.attributes
        address = parse_bssid(attributes["bssid"]) if isinstance(attributes.get("bssid"), str) else None
        band = {"2.4": 2.4, "5": 5.0}.get(str(attributes.get("band")))
        if address is None or address not in radios or band is None:
            continue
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


def declared_bssids(topology: Topology) -> list[str]:
    """Every BSSID the topology declares, sorted, as the slots carry them (12 hexadecimal digits)."""
    return sorted(address.replace(":", "") for address in topology.network_sources.radios if address)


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

    At each refresh the four slots of each listener are compared with the declared BSSIDs;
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
        values, overflow = slot_values(declared_bssids(topology), enabled)
        if overflow != self.overflow:
            self.overflow = overflow
            if overflow:
                _LOGGER.warning("Declared BSSIDs exceed the listener slots: left_out=%d", overflow)
        started = 0
        for listener in index.listeners.values():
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


def listener_rows(hass: HomeAssistant, index: ListenerIndex, devices: Any) -> list[dict[str, Any]]:
    """Each listener as the network sources describe it: its name, state, BSSIDs and clients heard."""
    rows = []
    for listener in sorted(index.listeners.values(), key=lambda item: item.listener_id):
        device = devices.async_get(listener.device_id) if listener.device_id else None
        status = hass.states.get(listener.status) if listener.status else None
        state = "offline" if status is None or status.state in _UNAVAILABLE else status.state
        if state not in ("listening", "idle", "error", "offline"):
            state = "offline"
        attributes = status.attributes if status is not None else {}
        row: dict[str, Any] = {"name": (device.name_by_user or device.name) if device else None, "state": state}
        for key in ("declared", "clients"):
            if isinstance(value := attributes.get(key), int) and not isinstance(value, bool) and state != "offline":
                row[key] = value
        rows.append(row)
    return rows


def client_states(index: ListenerIndex, states: Any) -> Mapping[str, State]:
    """The current states of the client trackers, by entity."""
    return {entity: state for entity in index.client_trackers() if (state := states.get(entity)) is not None}
