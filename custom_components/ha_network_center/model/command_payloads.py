"""The messages of the richest administrator commands, typed as their voluptuous schemas leave them.

Home Assistant hands a command its message as a plain mapping once the schema registered with
the command has accepted it. Each handler below reads that message through its type, so a key
it reads is one the schema declares, with the type the schema guarantees: the schema stays the
one check of what a client sends, and these types are what the type checker sees of it.
"""

from __future__ import annotations

from typing import Any, Literal, NotRequired, TypedDict

Link = Literal["wired", "wifi", "mesh", "unknown"]


class Attachment(TypedDict):
    """The parent, the declared link and the router network a record had when a window was opened."""

    parent_id: str | None
    link: Link | None
    router_id: NotRequired[str | None]


class UpdateNodes(TypedDict):
    """``ha_network_center/update_nodes``: one change for several records."""

    id: int
    node_ids: list[str]
    parent_id: NotRequired[str | None]
    link: NotRequired[Link]
    tracking: NotRequired[Literal["supervise", "observe", "ignore"]]
    access_point_unknown: NotRequired[bool]
    link_unknown: NotRequired[bool]
    name: NotRequired[str]
    unmanaged: NotRequired[bool]
    ip_assignment: NotRequired[Literal["dynamic", "reserved", "static"]]
    previous: NotRequired[dict[str, Attachment]]


class SetWifiRadios(TypedDict):
    """``ha_network_center/set_wifi_radios``: the radios of an access point, checked by the tree."""

    id: int
    node_id: str
    radios: list[Any]
    previous: list[Any]
    mesh_role: NotRequired[str | None]
    backhaul: NotRequired[str | None]


class WifiNetworkAnswer(TypedDict):
    """What one Wi-Fi network is for, and the access points where its name is another network."""

    router_id: str
    ssid: str
    token: str
    purpose: str | None
    label: NotRequired[str | None]
    goal: NotRequired[str | None]
    apart: NotRequired[list[str]]
    join: NotRequired[bool]
    forget: NotRequired[bool]


class SetWifiNetworks(TypedDict):
    """``ha_network_center/set_wifi_networks``: what one or several networks are for."""

    id: int
    networks: list[WifiNetworkAnswer]


class PortsPrevious(TypedDict):
    """The port declaration a window was opened with."""

    ports: dict[str, Any] | None
    assignments: dict[str, int | None] | None


class SetSwitchPorts(TypedDict):
    """``ha_network_center/set_switch_ports``: the ports of a switch, or null to withdraw them."""

    id: int
    node_id: str
    ports: dict[str, Any] | None
    assignments: NotRequired[dict[str, int | None] | None]
    previous: PortsPrevious


class Ranges(TypedDict):
    """The address ranges of a network, as declared on its router."""

    dhcp_range: list[str] | None
    static_ranges: list[list[str]]


class SetAddressRanges(TypedDict):
    """``ha_network_center/set_address_ranges``: the ranges of one router or gateway."""

    id: int
    node_id: str
    dhcp_range: list[str] | None
    static_ranges: list[list[str]]
    previous: Ranges


class SetThresholds(TypedDict):
    """``ha_network_center/set_thresholds``: a number sets a threshold, null restores its default."""

    id: int
    values: dict[str, float | None]
    previous: dict[str, float]
