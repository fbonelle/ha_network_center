"""Panel commands that write what an administrator declares on an equipment: its radios and
Wi-Fi networks, the ports of a switch, the address ranges of a router.

All are for administrators. Each validates the whole graph first, changes nothing on refusal
and refuses a declaration that changed since its window was opened. They are registered with
the other commands of the `ha_network_center/` namespace.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, cast

import probatio as vol
from homeassistant.components import websocket_api
from homeassistant.core import callback

from ..const import REFUSED_PROPOSALS, WIFI_SECURITY_SEEN
from ..model.address_plan import MAX_STATIC_RANGES, NETWORK_OWNERS, RANGE_FIELDS, in_another_network
from ..model.address_plan import declared as declared_ranges
from ..model.command_payloads import SetAddressRanges, SetSwitchPorts, SetWifiRadios
from ..model.document import NODE, configuration
from ..model.ports import MAX_PORTS, port_errors
from ..model.ports import applied as applied_ports
from ..model.ports import declared as declared_ports
from ..model.radios import BACKHAULS, MAX_NETWORKS, MAX_RADIOS, MESH_ROLES, network_name, radios_of, validated_radios
from ..model.topology import parse_nodes
from ..model.wifi_networks import declared_by, edited_uses, head_of, published_radios, settled_for, uses_of, wifi_networks, without_uses
from ..runtime.radio_changes import MAX_SEEN, seen_tokens_in_order
from .equipment_commands import _uuid
from .websocket_api import _entry

if TYPE_CHECKING:
    from homeassistant.components.websocket_api import ActiveConnection
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
# The refused proposals one equipment keeps at most: as many as the networks it could declare.
MAX_REFUSALS = MAX_RADIOS * MAX_NETWORKS
RADIO_TYPES = ("access_point", "router", "gateway")


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_wifi_radios",
    vol.Required("node_id"): vol.All(str, _uuid),
    vol.Required("radios"): list,
    # The radios the window was opened with: the write is refused when they changed meanwhile.
    vol.Required("previous"): list,
    vol.Optional("mesh_role"): vol.Any(None, vol.In(MESH_ROLES)),
    vol.Optional("backhaul"): vol.Any(None, vol.In(BACKHAULS)),
})
@websocket_api.require_admin
@callback
def set_wifi_radios(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Declare the radios of an access point, router or gateway, with the networks each broadcasts.

    The record then holds `wifi_radios`; the two older lists are dropped, since the radios
    say the same and more. What a network is for is not declared here any more, but a page of an
    earlier version still may (``declared_by``). A radio or a BSSID the graph refuses (a BSSID another equipment
    declares, a standard that does not exist on a band) answers `invalid_radios`; radios
    that changed since the window was opened answer `settings_changed`.
    """
    # What the schema above accepted, read through its type.
    request = cast(SetWifiRadios, msg)
    if not (entry := _entry(hass, connection, msg)):
        return
    current = configuration(entry.data)
    records = {node["node_id"]: node for node in current["nodes"]}
    record = records.get(request["node_id"])
    if record is None or record.get("node_type") not in RADIO_TYPES:
        _LOGGER.debug("Radio declaration rejected: the record is absent or is not a radio equipment")
        connection.send_error(request["id"], "not_found", "Radio equipment does not exist")
        return
    try:
        radios = validated_radios(request["radios"])
        previous = validated_radios(request["previous"])
    except vol.Invalid:
        _LOGGER.warning("Radio declaration rejected: reason=invalid_radios")
        connection.send_error(request["id"], "invalid_radios", "The radios are invalid")
        return
    # Each network is shown with the use in force, which the record of its router may hold.
    visible = [item for item in records.values() if not item.get("inventory_hidden")]
    networks = wifi_networks(visible)
    stored = validated_radios(radios_of(record))
    shown = published_radios(networks, {request["node_id"]: stored})[request["node_id"]]
    uses, opened, current_uses = edited_uses(radios, previous), uses_of(previous), uses_of(shown)
    # What the networks are for may have changed elsewhere meanwhile: it only matters to a page that changes it here.
    if without_uses(previous) != without_uses(shown) or any(opened.get(name) != current_uses.get(name) for name in uses):
        _LOGGER.debug("Radio declaration rejected: the radios changed since the window was opened")
        connection.send_error(request["id"], "settings_changed", "The radios changed meanwhile")
        return
    holders = settled_for(networks, head_of({item["node_id"]: item for item in visible}, request["node_id"]), request["node_id"])
    radios = declared_by(radios, uses, stored, holders.keys())
    uses = {name: purpose for name, purpose in uses.items() if name in holders}
    proposed = {key: value for key, value in record.items() if key not in ("radio_bssids", "broadcast_ssids", "wifi_radios")}
    if radios:
        proposed["wifi_radios"] = radios
    for field in ("mesh_role", "backhaul"):
        if field in request:
            if request[field] is None:
                proposed.pop(field, None)
            else:
                proposed[field] = request[field]
    records[request["node_id"]] = proposed
    for name, purpose in uses.items():
        # A page of an earlier version changed what a settled network is for: it is said on its router, for every access point.
        holder = records[holders[name].router_id]
        records[holder["node_id"]] = {**holder, "wifi_networks": [
            {"ssid": name, **({"purpose": purpose} if purpose else {}), **({"goal": item["goal"]} if "goal" in item else {})} if item["ssid"] == name else item
            for item in holder["wifi_networks"]]}
    try:
        for key in {request["node_id"], *(holders[name].router_id for name in uses)}:
            records[key] = NODE(records[key])
        topology = parse_nodes(records.values())
    except (ValueError, vol.Invalid):
        _LOGGER.warning("Radio declaration rejected: reason=invalid_radios")
        connection.send_error(request["id"], "invalid_radios", "The radios are invalid")
        return
    # No await between reading, validating and replacing the config entry.
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": list(records.values())})
    entry.runtime_data.update_topology(topology, entry.runtime_data.observer_id)
    _LOGGER.info("Declared equipment radios: radios=%d, networks=%d, mesh_role=%s, backhaul=%s", len(radios),
                 sum(len(radio["networks"]) for radio in radios), proposed.get("mesh_role", "unset"),
                 proposed.get("backhaul", "unset"))
    connection.send_result(request["id"], {"radios": radios})


_PORT_NUMBER = vol.All(int, vol.Range(min=1, max=MAX_PORTS))
_PORTS = vol.Any(None, vol.Schema({
    vol.Required("count"): _PORT_NUMBER,
    vol.Optional("speed_mbps"): vol.Any(None, int),
    vol.Optional("fast"): vol.Any(None, vol.Schema({vol.Required("count"): int, vol.Required("speed_mbps"): int})),
    vol.Optional("uplink_port"): vol.Any(None, int),
}))
_ASSIGNMENTS = vol.Schema({vol.All(str, _uuid): vol.Any(None, int)})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_switch_ports",
    vol.Required("node_id"): vol.All(str, _uuid),
    vol.Required("ports"): _PORTS,
    vol.Optional("assignments"): vol.Any(None, _ASSIGNMENTS),
    # What the window was opened with (`ports` and `assignments`): the write is refused when it changed meanwhile.
    vol.Required("previous"): vol.Schema({vol.Required("ports"): _PORTS, vol.Required("assignments"): _ASSIGNMENTS}),
})
@websocket_api.require_admin
@callback
def set_switch_ports(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Declare the ports of a switch, and the port of the records plugged into it.

    `ports: null` withdraws the declaration and the port numbers given on that switch. A
    count or a speed out of range, a port that does not exist, one used twice or one given to
    a record that is not declared under the switch answers `invalid_ports`; a declaration
    that changed since the window was opened answers `settings_changed`.
    """
    # What the schema above accepted, read through its type.
    request = cast(SetSwitchPorts, msg)
    if not (entry := _entry(hass, connection, msg)):
        return
    current = configuration(entry.data)
    records = {node["node_id"]: node for node in current["nodes"]}
    record = records.get(request["node_id"])
    if record is None or record.get("node_type") != "switch":
        _LOGGER.debug("Port declaration rejected: the record is absent or is not a switch")
        connection.send_error(request["id"], "not_found", "Switch does not exist")
        return
    if request["previous"] != declared_ports(records, request["node_id"]):
        _LOGGER.debug("Port declaration rejected: the ports changed since the window was opened")
        connection.send_error(request["id"], "settings_changed", "The ports changed meanwhile")
        return
    try:
        changed = applied_ports(records, request["node_id"], request["ports"], request.get("assignments") or {})
        for key, proposed in changed.items():
            records[key] = NODE(proposed)
        # A contradiction on the switch or on any record plugged into it refuses the whole declaration.
        if any(key == request["node_id"] or records[key].get("parent_id") == request["node_id"]
               for key, _ in port_errors(records.values())):
            raise ValueError("The ports contradict the tree")
        topology = parse_nodes(records.values())
    except (ValueError, vol.Invalid):
        _LOGGER.warning("Port declaration rejected: reason=invalid_ports")
        connection.send_error(request["id"], "invalid_ports", "The ports are invalid")
        return
    # No await between reading, validating and replacing the config entry.
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": list(records.values())})
    entry.runtime_data.update_topology(topology, entry.runtime_data.observer_id)
    result = declared_ports(records, request["node_id"])
    _LOGGER.info("Declared switch ports: declared=%s, ports=%d, numbered=%d", result["ports"] is not None,
                 (result["ports"] or {}).get("count", 0), len(result["assignments"]))
    connection.send_result(request["id"], result)


_RANGE = vol.All([str], vol.Length(min=2, max=2))
_RANGES = vol.Schema({vol.Required("dhcp_range"): vol.Any(None, _RANGE),
                      vol.Required("static_ranges"): vol.All([_RANGE], vol.Length(max=MAX_STATIC_RANGES))})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_address_ranges",
    vol.Required("node_id"): vol.All(str, _uuid),
    vol.Required("dhcp_range"): vol.Any(None, _RANGE),
    vol.Required("static_ranges"): vol.All([_RANGE], vol.Length(max=MAX_STATIC_RANGES)),
    # The ranges the window was opened with: the write is refused when they changed meanwhile.
    vol.Required("previous"): _RANGES,
})
@websocket_api.require_admin
@callback
def set_address_ranges(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Declare the address ranges of the network a router or gateway owns.

    The DHCP range is the one the router hands out, which may cover the whole network; the
    static ranges are optional. Nothing is read from the router or written to it. Ranges
    that are not private IPv4 addresses, run backwards or overlap answer `invalid_ranges`;
    ranges that changed since the window was opened answer `settings_changed`.
    """
    # What the schema above accepted, read through its type.
    request = cast(SetAddressRanges, msg)
    if not (entry := _entry(hass, connection, msg)):
        return
    current = configuration(entry.data)
    records = {node["node_id"]: node for node in current["nodes"]}
    record = records.get(request["node_id"])
    monitor = getattr(entry.runtime_data, "address_monitor", None)
    # Two routers of one network: its ranges belong to the one the plan is drawn for.
    if record is None or record.get("node_type") not in NETWORK_OWNERS or in_another_network(
            current["nodes"], monitor.networks if monitor else (), record, entry.runtime_data.agent_watch.routers_elsewhere()):
        _LOGGER.debug("Range declaration rejected: the record is absent or owns no network")
        connection.send_error(request["id"], "not_found", "Router does not exist")
        return
    if request["previous"] != declared_ranges(record):
        _LOGGER.debug("Range declaration rejected: the ranges changed since the window was opened")
        connection.send_error(request["id"], "settings_changed", "The ranges changed meanwhile")
        return
    proposed = {key: value for key, value in record.items() if key not in RANGE_FIELDS}
    if request["dhcp_range"]:
        proposed["dhcp_range"] = request["dhcp_range"]
    if request["static_ranges"]:
        proposed["static_ranges"] = request["static_ranges"]
    try:
        records[request["node_id"]] = NODE(proposed)
        topology = parse_nodes(records.values())
    except (ValueError, vol.Invalid):
        _LOGGER.warning("Range declaration rejected: reason=invalid_ranges")
        connection.send_error(request["id"], "invalid_ranges", "The ranges are invalid")
        return
    # No await between reading, validating and replacing the config entry.
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": list(records.values())})
    entry.runtime_data.update_topology(topology, entry.runtime_data.observer_id)
    result = declared_ranges(records[request["node_id"]])
    _LOGGER.info("Declared network address ranges: dhcp=%s, static_ranges=%d", result["dhcp_range"] is not None,
                 len(result["static_ranges"]))
    connection.send_result(request["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/refuse_wifi_proposal",
    vol.Required("node_id"): vol.All(str, _uuid),
    # A network name as a radio declares it: 1 to 32 octets.
    vol.Required("ssid"): network_name,
    vol.Optional("bssid"): vol.Any(None, vol.Match(r"^(?:[0-9a-f]{2}:){5}[0-9a-f]{2}$")),
    vol.Required("refused"): bool,
})
@websocket_api.require_admin
@callback
def refuse_wifi_proposal(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Refuse a network the clients report for an access point, or withdraw that refusal.

    A refused proposal is no longer made for that equipment; nothing is declared and nothing
    is forgotten of what the clients report. The refusal goes with its record: removing the
    equipment removes it. An unknown equipment answers ``not_found``; an equipment keeps at
    most ``MAX_REFUSALS`` refusals, as many as the networks it could declare, and answers
    ``too_many`` beyond.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    if not any(record.get("node_id") == msg["node_id"] for record in entry.data.get("nodes", [])):
        connection.send_error(msg["id"], "not_found", "Node does not exist")
        return
    item = [msg["node_id"], msg["ssid"], msg.get("bssid")]
    stored = [value for value in entry.options.get(REFUSED_PROPOSALS, []) if value != item]
    if msg["refused"]:
        if sum(value[0] == msg["node_id"] for value in stored if isinstance(value, list) and value) >= MAX_REFUSALS:
            _LOGGER.warning("Wi-Fi proposal refusal rejected: reason=too_many")
            connection.send_error(msg["id"], "too_many", "Too many refused proposals for this equipment")
            return
        stored.append(item)
    if stored != entry.options.get(REFUSED_PROPOSALS, []):
        # The options listener publishes the proposals again without the refused one.
        hass.config_entries.async_update_entry(entry, options={**entry.options, REFUSED_PROPOSALS: stored})
        _LOGGER.info("Wi-Fi proposal decision saved: refused=%s, stored=%d", msg["refused"], len(stored))
    connection.send_result(msg["id"], {"refused": msg["refused"]})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/acknowledge_wifi_security",
    vol.Required("token"): vol.Match(r"^[0-9a-f]{16}$"),
    vol.Required("seen"): bool,
})
@websocket_api.require_admin
@callback
def acknowledge_wifi_security(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Mark a finding about the protection of a Wi-Fi network as seen, or put it back to review.

    A finding stays seen while it says the same thing: another protection makes another
    finding. Only a finding the snapshot lists can be marked (``not_found`` otherwise);
    putting one back to review is always accepted. At most ``MAX_SEEN`` are remembered, the
    oldest leaving first.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    runtime = entry.runtime_data
    stored = [token for token in seen_tokens_in_order(entry.options.get(WIFI_SECURITY_SEEN)) if token != msg["token"]]
    if msg["seen"]:
        if not any(finding["token"] == msg["token"] for finding in runtime.wifi_security()):
            connection.send_error(msg["id"], "not_found", "Finding does not exist")
            return
        stored = [*stored, msg["token"]][-MAX_SEEN:]
    if stored != entry.options.get(WIFI_SECURITY_SEEN, []):
        # The options listener publishes the findings again with their new review.
        hass.config_entries.async_update_entry(entry, options={**entry.options, WIFI_SECURITY_SEEN: stored})
        _LOGGER.info("Wi-Fi protection finding reviewed: seen=%s, stored=%d", msg["seen"], len(stored))
    connection.send_result(msg["id"], {"seen": msg["seen"]})
