"""Read discovery candidates from Home Assistant's existing device registry."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Collection, Mapping
from itertools import chain
from typing import TYPE_CHECKING, Any

from homeassistant.const import ATTR_DEVICE_CLASS, ATTR_UNIT_OF_MEASUREMENT
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from ..connectors import connector
from ..const import DOMAIN
from ..sources.listeners import is_listener_device, is_listener_tracker
from ..sources.measurements import MEASUREMENTS
from ..sources.presence import CONNECTIVITY_PROVIDERS, is_monitor_status
from ..sources.provider_settings import device_enabled, device_entry_ids
from ..sources.registry import device_macs, follows_connection

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from ..model.topology import Topology


EXCLUDED_DEVICES = "discovery_excluded_devices"


def registered_trackers(entries: Any) -> list[Any]:
    """List external tracker entities attached to this registry device."""
    return sorted(entry.entity_id for entry in entries if entry.domain == "device_tracker" and entry.platform != DOMAIN)


def candidates(hass: HomeAssistant, topology: Topology, excluded: Collection[str] = (), disabled: Collection[str] = ()) -> list[dict[str, Any]]:
    """Report unlinked devices with a MAC or a registered device tracker."""
    linked = {node.device_id for node in topology.nodes.values() if node.device_id}
    ineligible = linked | set(excluded)
    registry = dr.async_get(hass)
    devices = [device for device in chain(registry.devices, registry.child_devices) if not device.disabled_by]
    entities = er.async_get(hass)
    macs_by_device = {device.id: device_macs(device, hass, disabled) for device in devices}
    mac_counts = Counter(mac for macs in macs_by_device.values() for mac in macs)
    result: list[dict[str, Any]] = []
    for device in devices:
        # A Wi-Fi listener hears clients and is not one of them.
        if device.id in ineligible or (disabled and not device_enabled(hass, device, disabled)) or is_listener_device(device):
            continue
        macs = macs_by_device[device.id]
        if not macs and not registered_trackers(er.async_entries_for_device(entities, device.id, include_disabled_entities=True)):
            continue
        result.append({
            "device_id": device.id,
            "name": device.name_by_user or device.name or device.id,
            "source": "ha_registry",
            "mac_addresses": sorted(macs),
            "identity_conflict": any(mac_counts[mac] > 1 for mac in macs),
        })
    result.sort(key=lambda item: (item["name"].casefold(), item["device_id"]))
    return result

def source_candidates(hass: HomeAssistant, device_id: str, disabled: Collection[str] = ()) -> dict[str, list[Any]]:
    """Use live metadata first and registry metadata before an entity is loaded."""
    connectivity = []
    power = []
    registry = er.async_get(hass)
    for entry in er.async_entries_for_device(registry, device_id):
        if entry.platform in disabled or entry.platform == DOMAIN or entry.device_id != device_id:
            continue
        state = hass.states.get(entry.entity_id)
        if state is None or state.attributes.get("restored"):
            device_class = entry.device_class or entry.original_device_class
            unit = entry.unit_of_measurement
        else:
            device_class = state.attributes.get(ATTR_DEVICE_CLASS)
            unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        if (entry.domain == "binary_sensor" and device_class == "connectivity") or is_monitor_status(entry):
            connectivity.append(entry)
        elif (
            entry.domain == "sensor" and device_class == "power"
            and unit in MEASUREMENTS["power"][0].VALID_UNITS
        ):
            power.append(entry)
    return {"state_entity": connectivity, "power_sensor": power}


def suggested_sources(hass: HomeAssistant, device_id: str, disabled: Collection[str] = ()) -> dict[str, Any]:
    """Prefill only uniquely associated measurements."""
    matches = source_candidates(hass, device_id, disabled)
    suggestions = {key: entries[0].entity_id for key, entries in matches.items() if len(entries) == 1}
    if len(connectivity := matches["state_entity"]) == 1:
        if provider := CONNECTIVITY_PROVIDERS.get(connectivity[0].platform):
            suggestions["state_source"] = provider.value
    return suggestions


def router_trackers(hass: HomeAssistant, records: list[dict[str, Any]], excluded: Collection[str], disabled: Collection[str] = ()) -> dict[str, Any]:
    """Find unassigned router client trackers, including registered offline clients."""
    excluded = set(excluded) | {r["device_id"] for r in records if r.get("inventory_hidden") and r.get("device_id")}
    registry = dr.async_get(hass)
    used = {r.get("router_tracker") for r in records}
    assigned_devices = {r["device_id"] for r in records if r.get("router_tracker") and r.get("device_id")}
    result = {}
    for entry in er.async_get(hass).entities.values():
        if entry.platform in disabled or entry.platform == DOMAIN or entry.domain != "device_tracker" or entry.disabled_by or entry.entity_id in used:
            continue
        device = registry.async_get(entry.device_id) if entry.device_id else None
        if not device or device.disabled_by or device.id in excluded or device.id in assigned_devices:
            continue
        state = hass.states.get(entry.entity_id)
        attrs = state.attributes if state else {}
        if not follows_connection(entry, state) or connector(entry.platform).tracker.follows_infrastructure(attrs):
            continue
        result[entry.entity_id] = (entry, device)
    return result


def routers_by_entry(hass: HomeAssistant, records: Collection[Any]) -> dict[str, set[str]]:
    """The configured routers behind each integration entry that lists clients.

    A router is recognised by its linked device, or by another record that already declares
    it for a tracker of the same integration entry.
    """
    devices, entities = dr.async_get(hass), er.async_get(hass)
    found: defaultdict[str, set[str]] = defaultdict(set)
    for record in records:
        if record.get("node_type") in ("router", "gateway") and record.get("device_id"):
            if (linked := devices.async_get(record["device_id"])) is not None:
                for entry_id in device_entry_ids(linked):
                    found[entry_id].add(record["node_id"])
        if record.get("router_tracker") and record.get("tracker_router_id"):
            other = entities.async_get(record["router_tracker"])
            if other is not None and other.config_entry_id:
                found[other.config_entry_id].add(record["tracker_router_id"])
    return dict(found)


def tracker_router(hass: HomeAssistant, records: Collection[Any], tracker: str, own_id: str | None = None,
                   routers: Mapping[str, set[str]] | None = None) -> str | None:
    """The configured router whose integration provides this client tracker, when exactly one does.

    ``routers`` is what ``routers_by_entry`` read of these records, for a caller that asks for
    several trackers.
    """
    entity = er.async_get(hass).async_get(tracker)
    # A Wi-Fi listener's tracker belongs to the listener's integration (MQTT), never to a router.
    if entity is None or not entity.config_entry_id or is_listener_tracker(entity):
        return None
    found = (routers_by_entry(hass, records) if routers is None else routers).get(entity.config_entry_id, set()) - {own_id}
    return next(iter(found)) if len(found) == 1 else None


def tracker_matches(hass: HomeAssistant, entry: er.RegistryEntry, device: Any, records: list[dict[str, Any]]
                    ) -> tuple[list[Any], list[Any], list[str]]:
    """Prefer device or interface identity; never match a client by IP or AP name."""
    devices = dr.async_get(hass)
    macs = device_macs(device, hass)
    known = []
    possible = []
    routers = set()
    entities = er.async_get(hass)
    for record in records:
        linked = devices.async_get(record["device_id"]) if record.get("device_id") else None
        if linked and (linked.id == device.id or macs & device_macs(linked, hass)):
            known.append(record["node_id"])
        elif record["name"].casefold() == (device.name_by_user or device.name or "").casefold():
            possible.append(record["node_id"])
        if (record.get("node_type") in ("router", "gateway") and linked and entry.config_entry_id
                and entry.config_entry_id in device_entry_ids(linked)):
            routers.add(record["node_id"])
        previous = entities.async_get(record["router_tracker"]) if record.get("router_tracker") else None
        if (previous and entry.config_entry_id and previous.config_entry_id == entry.config_entry_id
                and record.get("tracker_router_id")):
            routers.add(record["tracker_router_id"])
    return known, possible, sorted(routers)
