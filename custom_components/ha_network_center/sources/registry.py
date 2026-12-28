"""What Home Assistant's registries say of one device: its network addresses, its maker and its model."""

from __future__ import annotations

import re
from collections.abc import Collection
from typing import TYPE_CHECKING, Any

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import LoaderError, async_get_loaded_integration

from ..const import DOMAIN
from ..model.address_plan import private_ipv4
from ..model.declared_radios import bssid
from .provider_settings import device_entry_ids

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


def follows_connection(entry: Any, state: Any) -> bool:
    """Whether a tracker lists the clients of a network, rather than following a position or a Bluetooth beacon."""
    return _tracks(entry, state, "router", "connection")


def follows_position(entry: Any, state: Any) -> bool:
    """Whether a tracker follows a position (a phone's GPS), which says nothing of the network.

    MQTT writes each of its trackers as a position in the registry, a client of a router or
    of a Wi-Fi listener included: a silent one is not told to follow anything.
    """
    silent = state is None or state.attributes.get("source_type") is None
    return may_follow_position(entry, state) and not (silent and getattr(entry, "platform", None) == "mqtt")


def may_follow_position(entry: Any, state: Any) -> bool:
    """Whether nothing says that a tracker follows anything but a position, a silent MQTT one included."""
    return _tracks(entry, state, "gps", "position")


def _tracks(entry: Any, state: Any, source_type: str, tracking_type: str) -> bool:
    """What a tracker follows, by its state, else by Home Assistant's registry.

    Its state says what it reads. While it says nothing (the entity is unavailable, or its
    integration has not started yet), the registry keeps whether it follows a connection or a position.
    """
    said = state.attributes.get("source_type") if state is not None else None
    if said is not None:
        return bool(said == source_type)
    return (getattr(entry, "capabilities", None) or {}).get("tracking_type") == tracking_type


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

    A child device carries none. The device of a supervision tool says nothing of either (``names_its_tool``),
    nor do the devices of this integration, which repeat what its own records say.
    """
    if isinstance(device, dr.ChildDeviceEntry) or is_own_device(device) or names_its_tool(hass, device):
        return {}
    return {field: value for field in ("manufacturer", "model") if isinstance(value := getattr(device, field, None), str) and value.strip()}


def is_own_device(device: Any) -> bool:
    """Whether this integration registered the device, for one of its own records."""
    return any(identifier[0] == DOMAIN for identifier in device.identifiers)


def device_macs(device: Any, hass: HomeAssistant | None = None, disabled: Collection[str] | None = None) -> set[str]:
    """Return normalized MAC connections for a registry device.

    With ``hass``, an MQTT device that publishes its own interface address in a sensor
    (MQTT discovery rarely fills the registry connections) contributes that address too,
    unless the MQTT source is turned off for this integration. A caller that already holds
    the turned-off sources passes them as ``disabled``; otherwise they are read from the entry.

    The devices of this integration give none: they repeat the addresses of its own records,
    and must never count as another source that saw them.
    """
    if isinstance(device, dr.ChildDeviceEntry) or is_own_device(device):
        return set()
    macs = {dr.format_mac(value) for kind, value in device.connections
            if kind == dr.CONNECTION_NETWORK_MAC}
    if hass is not None:
        macs |= published_macs(hass, device, disabled)
    return macs


def names_by_mac(hass: HomeAssistant, entry_id: str) -> dict[str, list[str]]:
    """The names one integration gives each MAC address it knows, the name of its device first.

    Home Assistant defines both ways it says them, for every integration: the devices it
    registers with their network connections, and the host name and MAC address of its trackers.
    """
    found: dict[str, list[str]] = {}

    def note(mac: str, name: Any) -> None:
        if isinstance(name, str) and name.strip() and name not in found.setdefault(mac, []):
            found[mac].append(name)

    for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry_id):
        for mac in device_macs(device):
            note(mac, device.name)
    for entity in er.async_entries_for_config_entry(er.async_get(hass), entry_id):
        if entity.domain != "device_tracker" or (state := hass.states.get(entity.entity_id)) is None:
            continue
        written = state.attributes.get("mac")
        if isinstance(written, str) and (address := bssid(written)) is not None:
            note(address, state.attributes.get("host_name"))
    return found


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
