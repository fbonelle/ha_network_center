"""Entry-local switches for native evidence and HA integration platforms."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CoreState
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from ..const import DOMAIN
from .listeners import LISTENER_RADIOS, LISTENER_SOURCE, ListenerIndex, chosen_radios, listener_object, listener_rows
from .wan import wan_entities
from .wifi import identity_sensor

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant, State


DISABLED_SOURCES = "disabled_network_sources"
NATIVE = {"network_manager": "NetworkManager", "arp": "ARP", "dhcp": "DHCP", "ssdp": "SSDP / UPnP", "mdns": "mDNS / DNS-SD", "oui": "IEEE OUI"}
PROVIDERS = {"ping": "Ping (ICMP)", "uptime_kuma": "Uptime Kuma", "tplink_router": "TP-Link Router",
             "livebox": "Livebox", "asusrouter": "ASUSRouter", "asuswrt": "ASUSWRT",
             "speedtestdotnet": "Speedtest.net", "unifi": "UniFi Network", "nmap_tracker": "Nmap Tracker",
             "upnp": "UPnP/IGD", "glances": "Glances", "nut": "Network UPS Tools (NUT)", "mqtt": "MQTT"}
# Integrations whose sensors describe the Internet access rather than one host, with the
# device classes that do: a gateway's WAN status is not the reachability of a device.
WAN_PROVIDERS = {"speedtestdotnet": {"duration", "data_rate"}, "upnp": {"connectivity", "data_rate"}}
# Supervision integrations whose sensors can measure one equipment, by device class: a host's
# interface rates are its traffic, a UPS output power the power of what it feeds. Their other
# readings (load, disk, battery) are not network evidence.
MEASUREMENT_PROVIDERS = {"glances": {"data_rate": "traffic"}, "nut": {"power": "power"}}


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


def _entity_capability(entity: Any, domain: str) -> str | None:
    """What one entity, other than a device tracker, can tell this integration about the network."""
    from .presence import is_kuma_status

    device_class = entity.device_class or entity.original_device_class
    if domain in WAN_PROVIDERS and entity.domain in ("sensor", "binary_sensor") and device_class in WAN_PROVIDERS[domain]:
        return "wan"
    if domain in MEASUREMENT_PROVIDERS and entity.domain == "sensor":
        if measured := MEASUREMENT_PROVIDERS[domain].get(device_class or ""):
            return measured
    elif entity.domain == "binary_sensor" and device_class == "connectivity":
        return "reachability" if domain in PROVIDERS else None
    if domain == "uptime_kuma" and is_kuma_status(entity):
        return "services"
    if any(identity_sensor(entity, None, key) for key in ("ssid", "bssid")):
        return "wifi"
    return None


def source_catalog(hass: HomeAssistant, entry: ConfigEntry) -> list[dict[str, Any]]:
    """Discover loaded contributors by their actual capabilities, including custom domains."""
    from .registry import device_macs

    loaded = set(hass.config.components)
    entries = {item.entry_id: item.domain for item in hass.config_entries.async_entries()
               if item.state is ConfigEntryState.LOADED}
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
    for entity in er.async_get(hass).entities.values():
        domain = entity.platform
        if domain not in loaded or domain == "ha_network_center":
            continue
        if entity.entity_id in configured:
            evidence[domain].update(configured[entity.entity_id])
            used.add(domain)
        if entity.domain == "device_tracker":
            state = hass.states.get(entity.entity_id)
            source_type = state.attributes.get("source_type") if state else None
            if source_type == "router" or (domain in PROVIDERS and source_type != "gps"):
                evidence[domain].add("tracker")
                if entity.device_id in eligible_devices and not entity.disabled_by:
                    used.add(domain)
        elif capability := _entity_capability(entity, domain):
            evidence[domain].add(capability)
    evidence.pop("ha_network_center", None)
    rows = []
    for key, name in NATIVE.items():
        dependency = {"dhcp":"dhcp", "mdns":"zeroconf", "ssdp":"ssdp"}.get(key)
        rows.append({"key": key, "name": name, "native": True, "enabled": key not in disabled,
                     "provides": [key], "state": "available" if not dependency or dependency in loaded else "unavailable"})
    # The Wi-Fi listeners are one source whatever integration carries them (MQTT today), with
    # each listener's state: Network Center reads their trackers and radios, and fills their slots.
    runtime = getattr(entry, "runtime_data", None)
    listeners = listener_rows(hass, ListenerIndex.read(er.async_get(hass)), devices, getattr(runtime, "topology", None),
                              chosen_radios(entry.options.get(LISTENER_RADIOS)),
                              **({"limits": limits} if (limits := getattr(runtime, "thresholds", None)) else {}))
    enabled = LISTENER_SOURCE not in disabled
    rows.append({"key": LISTENER_SOURCE, "name": "Wi-Fi listeners", "native": False, "enabled": enabled,
                 "state": ("used" if enabled else "available") if listeners else "unavailable",
                 "provides": ["listener"] if listeners else ["absent"], "listeners": listeners})
    for key in sorted((set(evidence) | disabled) - NATIVE.keys() - {LISTENER_SOURCE}):
        capabilities = sorted(evidence.get(key, ()))
        usage = "used" if key in used and key not in disabled else "available" if capabilities else "unavailable"
        rows.append({"key": key, "name": PROVIDERS.get(key, key), "native": False, "enabled": key not in disabled,
                     "state": usage, "provides": capabilities or ["absent"]})
    return rows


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
        self._push: dict[str, str | None] = {}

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
            from homeassistant.loader import LoaderError, async_get_loaded_integration
            try:
                iot_class = async_get_loaded_integration(self.hass, platform).iot_class
            except LoaderError:
                # Not loaded yet: its entities are read as polled until it is, and asked again then.
                return None
            except (KeyError, AttributeError):
                iot_class = None
            self._push[platform] = {"local_push": "local", "cloud_push": "cloud"}.get(iot_class or "")
        return self._push[platform]

    def get(self, entity_id: str | None) -> State | None:
        if entity_id is None:
            return None
        if self.disabled and (entry := er.async_get(self.hass).async_get(entity_id)) and (
                entry.platform in self.disabled or (LISTENER_SOURCE in self.disabled and listener_object(entry) is not None)):
            # A source turned off is read nowhere, at once: its platform's entities, and those
            # of the Wi-Fi listeners, which are one source whatever integration carries them.
            return None
        return self.hass.states.get(entity_id)
