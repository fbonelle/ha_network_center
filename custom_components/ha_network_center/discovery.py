"""Read discovery candidates from Home Assistant's existing device registry."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Collection
from itertools import chain
from typing import TYPE_CHECKING, Any

from homeassistant.const import ATTR_DEVICE_CLASS, ATTR_UNIT_OF_MEASUREMENT
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import LoaderError, async_get_loaded_integration

from .const import DOMAIN
from .listeners import is_listener_device, is_listener_tracker
from .measurements import MEASUREMENTS
from .provider_settings import device_enabled, device_entry_ids
from .sources import CONNECTIVITY_PROVIDERS, is_kuma_status

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .topology import Topology


EXCLUDED_DEVICES = "discovery_excluded_devices"


def names_its_tool(hass: HomeAssistant, device: Any) -> bool:
    """Whether the manufacturer of a registry device is the tool that watches it, and not its maker.

    A supervision integration (Ping, Glances, an uptime monitor) registers a device for each
    host it watches and gives its own name as the manufacturer. Home Assistant tells it apart: its
    manifest declares a ``service``, not a device nor a hub, under the name that manufacturer starts with.
    """
    if isinstance(device, dr.ChildDeviceEntry):
        # It states no manufacturer: asking for it is a deprecated use of the registry.
        return False
    if not (maker := _bare(getattr(device, "manufacturer", None))):
        return False
    for entry_id in device_entry_ids(device):
        if (entry := hass.config_entries.async_get_entry(entry_id)) is None:
            continue
        try:
            integration = async_get_loaded_integration(hass, entry.domain)
        except LoaderError:
            # Not loaded: nothing says what it is.
            continue
        if integration.integration_type == "service" and any(
                maker.startswith(name) for name in (_bare(entry.domain), _bare(integration.name)) if name):
            return True
    return False


def _bare(name: Any) -> str:
    """A name reduced to its letters and digits, to compare how two sources write it."""
    return re.sub(r"[\W_]", "", name.casefold()) if isinstance(name, str) else ""


def hardware_identity(hass: HomeAssistant, device: Any) -> dict[str, str]:
    """The manufacturer and the model a registry device states, as read.

    A child device carries none. The device of a supervision tool says nothing of either (``names_its_tool``).
    """
    if isinstance(device, dr.ChildDeviceEntry) or names_its_tool(hass, device):
        return {}
    return {field: value for field in ("manufacturer", "model") if isinstance(value := getattr(device, field, None), str) and value.strip()}


def device_macs(device: Any, hass: HomeAssistant | None = None, disabled: Collection[str] | None = None) -> set[str]:
    """Return normalized MAC connections for a registry device.

    With ``hass``, an MQTT device that publishes its own interface address in a sensor
    (MQTT discovery rarely fills the registry connections) contributes that address too,
    unless the MQTT source is turned off for this integration. A caller that already holds
    the turned-off sources passes them as ``disabled``; otherwise they are read from the entry.
    """
    if isinstance(device, dr.ChildDeviceEntry):
        return set()
    macs = {dr.format_mac(value) for kind, value in device.connections
            if kind == dr.CONNECTION_NETWORK_MAC}
    if hass is not None:
        macs |= published_macs(hass, device, disabled)
    return macs


# The last name tokens of a sensor that carries a device's own network interface address.
# A bare "MAC" is not enough: MQTT bridges also publish the addresses of the Bluetooth or
# radio devices they read, which are not on the network.
_INTERFACE_MAC_NAMES = {("mac", "address"), ("mac", "adresse"), ("adresse", "mac"), ("wifi", "mac"),
                        ("mac", "wifi"), ("ethernet", "mac"), ("eth", "mac"), ("macaddress",), ("macadresse",)}


def interface_mac_sensor(entry: Any) -> bool:
    """Identify a sensor naming the device's own interface address by its field names."""
    if entry.domain != "sensor":
        return False
    for field in (entry.translation_key, entry.original_name, entry.entity_id.split(".", 1)[1], entry.unique_id):
        tokens = tuple(re.findall(r"[^\W_]+", (field or "").casefold()))
        if tokens[-2:] in _INTERFACE_MAC_NAMES or tokens[-1:] in _INTERFACE_MAC_NAMES:
            return True
    return False


def mqtt_device(device: Any) -> bool:
    """An MQTT device on the IP network: Zigbee2MQTT devices are radio nodes behind their bridge."""
    identifiers = [item[1] for item in getattr(device, "identifiers", ()) if len(item) > 1 and item[0] == "mqtt"]
    return bool(identifiers) and not any(str(value).startswith("zigbee2mqtt_") for value in identifiers)


def published_macs(hass: HomeAssistant, device: Any, disabled: Collection[str] | None = None) -> set[str]:
    """Interface addresses an MQTT device publishes about itself, while its sensor is available."""
    if isinstance(device, dr.ChildDeviceEntry) or not mqtt_device(device):
        return set()
    if disabled is None:
        from .provider_settings import disabled_sources
        disabled = disabled_sources(hass)
    if "mqtt" in disabled:
        return set()
    macs = set()
    for entry in er.async_entries_for_device(er.async_get(hass), device.id):
        if entry.platform != "mqtt" or not interface_mac_sensor(entry):
            continue
        state = hass.states.get(entry.entity_id)
        value = state.state.strip().lower().replace("-", ":") if state is not None else ""
        if re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", value) and value != "00:00:00:00:00:00" \
                and not int(value[:2], 16) & 1:
            macs.add(dr.format_mac(value))
    return macs


# The last name tokens of a sensor that carries the device's own IPv4 address, and the words
# that name another host's address instead (a router's WAN side, its gateway, a server).
_INTERFACE_IP_NAMES = {("ip", "address"), ("adresse", "ip"), ("ip", "adresse"), ("ip", "adress"), ("ipv4", "address"),
                       ("local", "ip"), ("lan", "ip"), ("wifi", "ip"), ("ipaddress",), ("ipadresse",), ("ip",), ("ipv4",)}
_OTHER_HOST_WORDS = frozenset({"wan", "external", "externe", "public", "publique", "gateway", "passerelle", "dns",
                               "server", "serveur", "router", "routeur", "remote", "broker", "peer", "client"})


def interface_ip_sensor(entry: Any) -> bool:
    """Identify a sensor stating the device's own IPv4 address by its field names."""
    if entry.domain != "sensor":
        return False
    for field in (entry.translation_key, entry.original_name, entry.entity_id.split(".", 1)[1], entry.unique_id):
        tokens = tuple(re.findall(r"[^\W_]+", (field or "").casefold()))
        if (tokens[-2:] in _INTERFACE_IP_NAMES or tokens[-1:] in _INTERFACE_IP_NAMES) and _OTHER_HOST_WORDS.isdisjoint(tokens):
            return True
    return False


def declared_addresses(hass: HomeAssistant, device: Any, members: Collection[Any]) -> list[tuple[str, str]]:
    """Addresses a registry device states about itself: its address sensor, then its configuration page.

    A sensor counts only while it is available, and only when every such sensor of the device
    agrees; the configuration page counts when its host is a literal private IPv4 address.
    """
    from .network_inventory import private_ipv4

    found: list[tuple[str, str]] = []
    stated = set()
    for entry in members:
        if entry.platform == DOMAIN or getattr(entry, "disabled_by", None) or not interface_ip_sensor(entry):
            continue
        state = hass.states.get(entry.entity_id)
        if state is not None and (ip := private_ipv4(state.state)):
            stated.add(ip)
    if len(stated) == 1:
        found.append((next(iter(stated)), "device"))
    url = getattr(device, "configuration_url", None)
    if isinstance(url, str):
        host = re.match(r"^https?://(\d{1,3}(?:\.\d{1,3}){3})(?::\d+)?(?:/|$)", url)
        if host and (ip := private_ipv4(host[1])):
            found.append((ip, "configuration_url"))
    return found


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
        if (entry.domain == "binary_sensor" and device_class == "connectivity") or is_kuma_status(entry):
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
        if entry.platform not in ("tplink_router", "livebox") and attrs.get("source_type") != "router":
            continue
        if "is_main_router" in attrs:  # TP-Link mesh infrastructure tracker
            continue
        result[entry.entity_id] = (entry, device)
    return result


def tracker_router(hass: HomeAssistant, records: Collection[Any], tracker: str,
                   own_id: str | None = None) -> str | None:
    """The configured router whose integration provides this client tracker, when exactly one does.

    A router is recognised by its linked device, or by another record that already declares
    it for a tracker of the same integration entry.
    """
    entities = er.async_get(hass)
    entity = entities.async_get(tracker)
    # A Wi-Fi listener's tracker belongs to the listener's integration (MQTT), never to a router.
    if entity is None or not entity.config_entry_id or is_listener_tracker(entity):
        return None
    devices = dr.async_get(hass)
    routers = set()
    for record in records:
        linked = devices.async_get(record["device_id"]) if record.get("device_id") else None
        if (record.get("node_type") in ("router", "gateway") and linked is not None
                and entity.config_entry_id in device_entry_ids(linked)):
            routers.add(record["node_id"])
        other = entities.async_get(record["router_tracker"]) if record.get("router_tracker") else None
        if other is not None and other.config_entry_id == entity.config_entry_id and record.get("tracker_router_id"):
            routers.add(record["tracker_router_id"])
    routers.discard(own_id)
    return next(iter(routers)) if len(routers) == 1 else None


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
