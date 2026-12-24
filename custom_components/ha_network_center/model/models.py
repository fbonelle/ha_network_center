"""Declared topology and provider observation contract."""

import re
from dataclasses import dataclass
from enum import StrEnum
from ipaddress import IPv4Address
from uuid import UUID

from .radios import Radio

DEFAULT_CONNECTIVITY_MAX_AGE = 300
MAX_CONNECTIVITY_MAX_AGE = 604800
# The longest name of an equipment.
MAX_NAME_LENGTH = 120
_MAC_NAME = re.compile(r"(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}", re.I)


# Host names that say nothing about a device: the defaults operating systems, firmware and
# routers send or show when a device names nothing, and the placeholders of name services.
GENERIC_HOST_NAMES = frozenset({
    "localhost", "unknown", "none", "null", "host", "client", "device", "dhcp",
    "linux", "android", "espressif", "private", "network device",
})

def named_by_mac(name: str) -> bool:
    """Whether a name is a MAC address: an equipment added before any source named it."""
    return bool(_MAC_NAME.fullmatch(name.strip()))


def meaningful_hostname(name: str | None) -> bool:
    """Whether a reported host name says something: not empty, not a MAC address, not a generic default."""
    text = (name or "").strip()
    return bool(text) and not named_by_mac(text) and not named_by_mac(text.replace("-", ":")) \
        and text.casefold() not in GENERIC_HOST_NAMES


class Status(StrEnum):
    """Health status of one equipment."""
    ONLINE = "online"
    OFFLINE = "offline"
    POWERED_OFF = "powered_off"
    SLEEPING = "sleeping"
    MAINTENANCE = "maintenance"
    UNKNOWN = "unknown"
    UNREACHABLE = "unreachable"


class Source(StrEnum):
    """Kind of integration providing a connectivity reading."""
    KUMA = "uptime_kuma"
    PING_ENTITY = "ping_entity"
    CONNECTIVITY_ENTITY = "entity"
    INTERNAL_PING = "internal_ping"
    DEVICE = "device"
    CHILDREN = "children"
    MQTT = "mqtt"


@dataclass(frozen=True, slots=True)
class Node:
    """One configured equipment with its place in the tree and its source entities."""
    node_id: UUID
    name: str
    node_type: str = "device"
    parent_id: UUID | None = None
    is_root: bool = False
    link: str = "unknown"
    link_confirmed: bool = False
    family: str | None = None
    ip: IPv4Address | None = None
    wifi_subnets: str = ""
    lan_subnets: str = ""
    hostname: str | None = None
    inventory_tracker: str | None = None
    inventory_hidden: bool = False
    inventory_entities: tuple[str, ...] = ()
    mac_addresses: tuple[str, ...] = ()
    # An equipment that has no address of its own, such as an unmanaged switch: it is never
    # reported as lacking a MAC or an IP address.
    unmanaged: bool = False
    device_id: str | None = None
    state_source: Source | None = None
    state_entity: str | None = None
    # None follows the integration-wide default set in Configuration › Supervision.
    connectivity_max_age: int | None = None
    kuma_mode: str | None = None
    strict: bool = False
    power_switch: str | None = None
    power_sensor: str | None = None
    traffic_sensor: str | None = None
    sleepy: bool = False
    expected_checkin_interval: int | None = None
    checkin_tolerance: int = 0
    importance: str = "normal"
    icon: str | None = None
    individual_delay: bool = False
    absence_alert_minutes: int = 0
    absence_notify_recovery: bool = False
    absence_notify_target: str | None = None
    grace_period: int | None = None
    notes: str | None = None
    area_id: str | None = None
    label_ids: tuple[str, ...] = ()
    service_entities: tuple[str, ...] = ()
    router_tracker: str | None = None
    assigned_router_id: UUID | None = None
    tracker_router_id: UUID | None = None
    ssid_entity: str | None = None
    usual_ssid: str = ""
    broadcast_ssids: str = ""
    bssid_entity: str | None = None
    radio_bssids: str = ""
    # The radios of an access point, router or gateway with the networks each broadcasts.
    # `broadcast_ssids` and `radio_bssids` above always hold the same names and BSSIDs as
    # flat lists, whichever form the record was written in.
    wifi_radios: tuple[Radio, ...] = ()
    # The place of a radio equipment in a mesh, and how it reaches the wired network.
    mesh_role: str | None = None
    backhaul: str | None = None
    # The names a router gives this access point, one per line.
    reported_ap_name: str = ""
    # The administrator accepts that no source names this client's access point: it stays
    # on its router's network without being offered for placement again.
    access_point_unknown: bool = False
    # The administrator accepts that no source tells how this equipment is linked: Administration
    # stops asking until the equipment changes parent or its link is declared.
    link_unknown: bool = False
    network_max_age: int = DEFAULT_CONNECTIVITY_MAX_AGE
    yaml_key: str | None = None
    speed_mbps: int | None = None
    # What a switch declares about its ports: how many, their speed, how many are faster
    # and the port it uses towards its parent. An unmanaged switch reports none of it.
    port_count: int | None = None
    port_speed_mbps: int | None = None
    fast_port_count: int | None = None
    fast_port_speed_mbps: int | None = None
    uplink_port: int | None = None
    # The port of its parent switch this equipment is plugged into, when the administrator names it.
    parent_port: int | None = None
    # What a router or gateway declares about its network: the range its DHCP server hands
    # out, and the ranges kept for addresses set by hand. Never read from the router.
    dhcp_range: tuple[str, str] | None = None
    static_ranges: tuple[tuple[str, str], ...] = ()
    # How the equipment gets its address: `dynamic`, `reserved` (fixed by DHCP) or `static` (set on the equipment).
    ip_assignment: str = "dynamic"


@dataclass(frozen=True, slots=True)
class Observation:
    """One connectivity reading used by the health evaluation."""
    observation_id: str
    provider_id: str
    node_id: UUID
    source: Source
    observed_at: float
    expires_at: float
    reachable: bool | None
    observer_node_id: UUID | None = None
    entity_id: str | None = None
    service: bool = False
    reason: str | None = None


def node_identifier(entry_id: str, node_id: UUID | str) -> str:
    """Return the stable identifier shared by one equipment's device and entities."""
    return f"{entry_id}_{node_id}"
