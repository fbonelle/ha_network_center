"""Entry-local switches for native evidence and HA integration platforms."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import SOURCE_IGNORE
from homeassistant.core import CoreState
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import LoaderError, async_get_loaded_integration

from ..connectors import CONNECTORS, connector
from ..const import DOMAIN, VERSION
from ..model.freshness import observation_issue
from .listener_versions import listener_versions
from .listeners import LISTENER_RADIOS, LISTENER_SOURCE, ListenerIndex, chosen_radios, direct_listeners, listener_object, listener_rows
from .wan import wan_entities
from .wifi import identity_sensor
from .withdrawn import Withdrawn

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant, State


DISABLED_SOURCES = "disabled_network_sources"
NATIVE = {"network_manager": "NetworkManager", "arp": "ARP", "dhcp": "DHCP", "ssdp": "SSDP / UPnP", "mdns": "mDNS / DNS-SD", "oui": "IEEE OUI"}


def configured_entry(entry: Any) -> bool:
    """Whether a configuration entry is one a user keeps: not an ignored discovery, not one turned off."""
    return getattr(entry, "source", None) != SOURCE_IGNORE and not getattr(entry, "disabled_by", None)


def _configured_capabilities(entry: ConfigEntry) -> tuple[defaultdict[str, set[str]], set[str]]:
    """Return what each configured entity is used for, and the devices bound to equipment."""
    configured: defaultdict[str, set[str]] = defaultdict(set)
    for entity_id in wan_entities(entry.options):
        configured[entity_id].add("wan")
    configured_devices = set()
    for row in entry.data.get("nodes", ()):
        if device := row.get("device_id"):
            configured_devices.add(device)
        for field, capability in (("state_entity", "reachability"), ("router_tracker", "tracker"),
                                  ("inventory_tracker", "tracker"), ("ssid_entity", "wifi"), ("bssid_entity", "wifi"),
                                  ("power_switch", "power"), ("power_sensor", "power"), ("traffic_sensor", "traffic")):
            if entity_id := row.get(field):
                configured[entity_id].add(capability)
        for entity_id in row.get("service_entities", ()):
            configured[entity_id].add("services")
    return configured, configured_devices


def entity_capability(entity: Any, domain: str, lists_clients: bool) -> str | None:
    """What one entity, other than a device tracker, can tell this integration about the network.

    ``lists_clients``: the integration also follows the clients of a network.
    """
    from .presence import CONNECTIVITY_PROVIDERS, is_monitor_status

    measures = connector(domain).measures
    device_class = entity.device_class or entity.original_device_class
    if entity.domain in ("sensor", "binary_sensor") and device_class in measures.internet:
        return "wan"
    if measures.equipment and entity.domain == "sensor":
        if measured := measures.equipment.get(device_class or ""):
            return measured
    elif entity.domain == "binary_sensor" and device_class == "connectivity":
        return "reachability" if lists_clients or domain in CONNECTORS or domain in CONNECTIVITY_PROVIDERS else None
    if is_monitor_status(entity):
        return "services"
    if any(identity_sensor(entity, None, key) for key in ("ssid", "bssid")):
        return "wifi"
    return None


def source_catalog(hass: HomeAssistant, entry: ConfigEntry) -> list[dict[str, Any]]:
    """Discover the contributors by their actual capabilities, including custom domains.

    An integration that fails to start is listed like any other: its devices and its entities are
    still in the registries, and it is precisely the one to look at (see ``source_health``). An
    ignored discovery, or a connection turned off in Home Assistant, contributes nothing.
    """
    from .registry import device_macs, follows_connection

    loaded = set(hass.config.components)
    entries = {item.entry_id: item.domain for item in hass.config_entries.async_entries()
               if configured_entry(item)}
    loaded.update(entries.values())
    configured, configured_devices = _configured_capabilities(entry)
    disabled = set(entry.options.get(DISABLED_SOURCES, ()))
    evidence = defaultdict(set)
    used = set()
    devices = dr.async_get(hass)
    eligible_devices = set()
    for dev in [*devices.devices, *devices.child_devices]:
        if dev.disabled_by:
            continue
        eligible_devices.add(dev.id)
        has_mac = bool(device_macs(dev, hass, disabled))
        for entry_id in device_entry_ids(dev):
            if domain := entries.get(entry_id):
                if has_mac:
                    evidence[domain].add("mac")
                    used.add(domain)
                if dev.id in configured_devices:
                    evidence[domain].add("device")
                    used.add(domain)
    entities = [entity for entity in er.async_get(hass).entities.values() if entity.platform in loaded and entity.platform != DOMAIN]
    listing = {entity.platform for entity in entities
               if entity.domain == "device_tracker" and follows_connection(entity, hass.states.get(entity.entity_id))}
    for entity in entities:
        domain = entity.platform
        if entity.entity_id in configured:
            evidence[domain].update(configured[entity.entity_id])
            used.add(domain)
        if entity.domain == "device_tracker":
            if follows_connection(entity, hass.states.get(entity.entity_id)):
                evidence[domain].add("tracker")
                if entity.device_id in eligible_devices and not entity.disabled_by:
                    used.add(domain)
        elif capability := entity_capability(entity, domain, domain in listing):
            evidence[domain].add(capability)
    evidence.pop("ha_network_center", None)
    rows = []
    for key, name in NATIVE.items():
        dependency = {"dhcp":"dhcp", "mdns":"zeroconf", "ssdp":"ssdp"}.get(key)
        rows.append({"key": key, "name": name, "native": True, "enabled": key not in disabled,
                     "provides": [key], "state": "available" if not dependency or dependency in loaded else "unavailable"})
    rows.append(listener_source(hass, entry))
    for key in sorted((set(evidence) | disabled) - NATIVE.keys() - {LISTENER_SOURCE}):
        capabilities = sorted(evidence.get(key, ()))
        usage = "used" if key in used and key not in disabled else "available" if capabilities else "unavailable"
        rows.append({"key": key, "name": source_name(hass, key), "native": False, "enabled": key not in disabled,
                     "state": usage, "provides": capabilities or ["absent"]})
    return rows


def listener_source(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    """The Wi-Fi listeners as one source, whatever integration carries them (MQTT today), with each listener's state.

    Network Center reads their trackers and radios, and fills their slots.
    """
    runtime, devices = getattr(entry, "runtime_data", None), dr.async_get(hass)
    index = ListenerIndex.read(er.async_get(hass), direct_listeners(runtime))
    listeners = listener_rows(hass, index, devices, getattr(runtime, "topology", None),
                              chosen_radios(entry.options.get(LISTENER_RADIOS)),
                              **({"limits": limits} if (limits := getattr(runtime, "thresholds", None)) else {}))
    said = {item.listener_id: item for item in listener_versions(hass, index, devices, VERSION)}
    listeners = [{**row, **({"version": item.version, **({"version_gap": item.gap} if item.gap else {})} if (item := said.get(row["id"])) else {})}
                 for row in listeners]
    enabled = LISTENER_SOURCE not in entry.options.get(DISABLED_SOURCES, ())
    return {"key": LISTENER_SOURCE, "name": "Wi-Fi listeners", "native": False, "enabled": enabled,
            "state": ("used" if enabled else "available") if listeners else "unavailable",
            "provides": ["listener"] if listeners else ["absent"], "listeners": listeners}


def source_name(hass: HomeAssistant, domain: str) -> str:
    """The name of an integration: its connector's, else the one it gives itself once Home Assistant has loaded it."""
    if domain in CONNECTORS:
        return CONNECTORS[domain].name
    try:
        return async_get_loaded_integration(hass, domain).name
    except LoaderError:
        return domain


def disabled_sources(hass: HomeAssistant) -> set[str]:
    """The sources turned off in this integration's single configuration entry."""
    entries = hass.config_entries.async_entries(DOMAIN)
    return set(entries[0].options.get(DISABLED_SOURCES, ())) if entries else set()


def device_entry_ids(device: Any) -> set[str]:
    """Return the config entries a registry device belongs to.

    Since Core 2026.12 a device belongs to a single config entry, config_entry_id; reading
    config_entries is deprecated for such devices. Composite devices, still shared by
    several entries until Core 2027.8, keep their full set without a warning. Objects
    without config_entry_id (test doubles) fall back to their config_entries.
    """
    entry_id = getattr(device, "config_entry_id", None)
    if entry_id is None or getattr(device, "is_composite_device", False) is True:
        return set(getattr(device, "config_entries", None) or ())
    return {entry_id}


def device_enabled(hass: HomeAssistant, device: Any, disabled: Iterable[str]) -> bool:
    """Whether a registry device still has a source that is turned on.

    A device counts while one of the integrations it belongs to is not among the sources
    turned off; a device no integration owns always counts. The owners are read with
    ``device_entry_ids``, never through the deprecated ``config_entries`` of a device that
    belongs to a single entry: once Home Assistant removes that property, reading it would
    silently name no owner and count again every device whose only source is turned off.
    """
    owners = {item.domain for entry_id in device_entry_ids(device)
              if (item := hass.config_entries.async_get_entry(entry_id))}
    return not owners or bool(owners - set(disabled))


class SourceStates:
    """Expose only enabled readings while retaining explicit equipment bindings."""

    def __init__(self, hass: HomeAssistant, disabled: Collection[str]) -> None:
        self.hass = hass
        self.disabled = disabled
        # When Home Assistant finished starting (epoch seconds): MQTT entities unavailable
        # since before then may only be waiting for their device to announce itself.
        # None until it has started; 0 when the integration is set up on a running instance.
        self.started_at: float | None = 0.0 if hass.state is CoreState.running else None
        # The trackers the records name and their integration took out while the devices are away.
        self.withdrawn = Withdrawn()
        self._push: dict[str, str | None] = {}
        # Whether an integration names the clients it sees, as last asked (see lists_clients).
        self._listing: dict[tuple[str, float], tuple[float, bool]] = {}

    def lists_clients(self, entry_id: str, now: float, max_age: float) -> bool:
        """Whether a router integration was read within the reading age: one of its client trackers was.

        A client its integration no longer names is then absent from that list, not unread. The
        answer holds for one refresh, whatever the number of clients that ask it.
        """
        held = self._listing.get((entry_id, max_age))
        if held is not None and held[0] == now:
            return held[1]
        listed = any(
            entity.domain == "device_tracker" and (state := self.get(entity.entity_id)) is not None
            and state.attributes.get("source_type") == "router" and observation_issue(state, now, max_age) is None
            for entity in er.async_entries_for_config_entry(er.async_get(self.hass), entry_id))
        self._listing[(entry_id, max_age)] = (now, listed)
        return listed

    def mqtt_connected(self) -> bool:
        """Whether Home Assistant's MQTT client is connected to its broker.

        Without that connection no MQTT entity state is current, so MQTT presence readings
        are set aside rather than read as every device leaving at once.
        """
        if "mqtt" not in self.hass.config.components:
            return False
        try:
            from homeassistant.components.mqtt import is_connected
            return is_connected(self.hass)
        except (ImportError, KeyError, AttributeError):
            return False

    def push_class(self, platform: str | None) -> str | None:
        """How an integration that publishes its states when they change reaches its devices.

        Its manifest says so (``iot_class``): ``local`` for ``local_push``, ``cloud`` for
        ``cloud_push``, None for an integration that reads on a schedule. A push integration
        writes a connectivity state again only when it changes: an old "on" is still current
        while the entity is available. Only a local one loses its entity with the device
        itself; a cloud one also loses it with its service or the Internet access.
        """
        if not platform:
            return None
        if platform not in self._push:
            try:
                iot_class = async_get_loaded_integration(self.hass, platform).iot_class
            except LoaderError:
                # Not loaded yet: its entities are read as polled until it is, and asked again then.
                return None
            except (KeyError, AttributeError):
                iot_class = None
            self._push[platform] = {"local_push": "local", "cloud_push": "cloud"}.get(iot_class or "")
        return self._push[platform]

    def publishes_on_change(self, entity_id: str) -> str | None:
        """``local`` or ``cloud`` when the integration of an entity publishes its states when they change, else None."""
        entry = er.async_get(self.hass).async_get(entity_id)
        return self.push_class(entry.platform) if entry is not None else None

    def get(self, entity_id: str | None) -> State | None:
        if entity_id is None:
            return None
        if self.disabled and (entry := er.async_get(self.hass).async_get(entity_id)) and (
                entry.platform in self.disabled or (LISTENER_SOURCE in self.disabled and listener_object(entry) is not None)):
            # A source turned off is read nowhere, at once: its platform's entities, and those
            # of the Wi-Fi listeners, which are one source whatever integration carries them.
            return None
        return self.hass.states.get(entity_id)
