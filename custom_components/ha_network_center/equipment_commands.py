"""Panel commands that write one part of the configuration: declared radios, stale ignored records,
the backbone address alert and the acknowledgement of its changes; and the read of a recorded response time.

All are for administrators. Those that write records validate the whole graph first and change
nothing on refusal. They are registered with the other commands of the `ha_network_center/` namespace.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any
from uuid import UUID

import probatio as vol
from homeassistant.components import websocket_api
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er

from .address_plan import MAX_STATIC_RANGES, NETWORK_OWNERS, RANGE_FIELDS
from .address_plan import declared as declared_ranges
from .address_plan import in_another_network
from .const import BACKBONE_IP_ALERT, BACKBONE_IP_ALERT_TARGET
from .coordinator import parse_nodes
from .equipment_edits import still_referenced, tracking
from .event import record_change
from .link_quality import response_history, response_sensor
from .ports import MAX_PORTS, port_errors
from .ports import applied as applied_ports
from .ports import declared as declared_ports
from .radios import BACKHAULS, MESH_ROLES, radios_of, validated_radios
from .transfer import NODE, configuration
from .websocket_api import _entry

if TYPE_CHECKING:
    from homeassistant.components.websocket_api import ActiveConnection
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
RADIO_TYPES = ("access_point", "router", "gateway")


def _uuid(value: Any) -> str:
    try:
        return str(UUID(value))
    except (AttributeError, TypeError, ValueError) as err:
        raise vol.Invalid("Invalid node ID") from err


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
    say the same and more. A radio or a BSSID the graph refuses (a BSSID another equipment
    declares, a standard that does not exist on a band) answers `invalid_radios`; radios
    that changed since the window was opened answer `settings_changed`.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    current = configuration(entry.data)
    records = {node["node_id"]: node for node in current["nodes"]}
    record = records.get(msg["node_id"])
    if record is None or record.get("node_type") not in RADIO_TYPES:
        _LOGGER.debug("Radio declaration rejected: the record is absent or is not a radio equipment")
        connection.send_error(msg["id"], "not_found", "Radio equipment does not exist")
        return
    try:
        radios = validated_radios(msg["radios"])
        previous = validated_radios(msg["previous"])
    except vol.Invalid:
        _LOGGER.warning("Radio declaration rejected: reason=invalid_radios")
        connection.send_error(msg["id"], "invalid_radios", "The radios are invalid")
        return
    if previous != validated_radios(radios_of(record)):
        _LOGGER.debug("Radio declaration rejected: the radios changed since the window was opened")
        connection.send_error(msg["id"], "settings_changed", "The radios changed meanwhile")
        return
    proposed = {key: value for key, value in record.items() if key not in ("radio_bssids", "broadcast_ssids", "wifi_radios")}
    if radios:
        proposed["wifi_radios"] = radios
    for field in ("mesh_role", "backhaul"):
        if field in msg:
            if msg[field] is None:
                proposed.pop(field, None)
            else:
                proposed[field] = msg[field]
    try:
        records[msg["node_id"]] = NODE(proposed)
        topology = parse_nodes(records.values())
    except (ValueError, vol.Invalid):
        _LOGGER.warning("Radio declaration rejected: reason=invalid_radios")
        connection.send_error(msg["id"], "invalid_radios", "The radios are invalid")
        return
    # No await between reading, validating and replacing the config entry.
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": list(records.values())})
    entry.runtime_data.update_topology(topology, entry.runtime_data.observer_id)
    _LOGGER.info("Declared equipment radios: radios=%d, networks=%d, mesh_role=%s, backhaul=%s", len(radios),
                 sum(len(radio["networks"]) for radio in radios), proposed.get("mesh_role", "unset"),
                 proposed.get("backhaul", "unset"))
    connection.send_result(msg["id"], {"radios": radios})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/remove_ignored",
    vol.Required("node_ids"): vol.All([vol.All(str, _uuid)], vol.Length(min=1, max=1000), vol.Unique()),
})
@websocket_api.require_admin
@callback
def remove_ignored(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Remove ignored records the administrator confirmed, in one write.

    Only records whose tracking is `ignore` are accepted (`invalid_format` otherwise), and a
    record another one still refers to is refused as `in_use`. A device Home Assistant still
    lists comes back among the new devices of the inventory.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    current = configuration(entry.data)
    records = {node["node_id"]: node for node in current["nodes"]}
    selected = msg["node_ids"]
    if any(uid not in records for uid in selected):
        _LOGGER.debug("Removal of ignored records rejected: a record is absent from the current graph")
        connection.send_error(msg["id"], "not_found", "Node does not exist")
        return
    if any(tracking(records[uid]) != "ignore" for uid in selected):
        _LOGGER.debug("Removal of ignored records rejected: a record is not ignored")
        connection.send_error(msg["id"], "invalid_format", "Only ignored records can be removed here")
        return
    if still_referenced(current.get("observer_node_id"), records, selected):
        _LOGGER.debug("Removal of ignored records rejected: a record is still referenced")
        connection.send_error(msg["id"], "in_use", "Other records depend on a selected record")
        return
    kept = [record for uid, record in records.items() if uid not in selected]
    try:
        topology = parse_nodes(kept)
    except (ValueError, vol.Invalid):
        connection.send_error(msg["id"], "invalid_topology", "The change would make the topology invalid")
        return
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": kept})
    runtime = entry.runtime_data
    runtime.update_topology(topology, runtime.observer_id)
    runtime.publish_address_findings({**runtime.address_findings, "stale_ignored": [
        item for item in runtime.address_findings["stale_ignored"] if item["node_id"] not in selected]})
    for uid in selected:
        record_change(hass, entry.entry_id, "equipment_removed", key=uid, name=records[uid]["name"], sources=["panel"],
                      node=uid)
    _LOGGER.info("Removed ignored records: count=%d", len(selected))
    connection.send_result(msg["id"], {"removed": len(selected)})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_address_alert",
    vol.Optional("enabled"): bool,
    vol.Optional("target"): vol.Any(None, vol.Match(r"^notify\.[a-z0-9_]+$")),
})
@websocket_api.require_admin
@callback
def set_address_alert(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Turn the backbone address alert on or off, or choose its recipient (null: a persistent notification)."""
    if not (entry := _entry(hass, connection, msg)):
        return
    options = dict(entry.options)
    if "enabled" in msg:
        options[BACKBONE_IP_ALERT] = msg["enabled"]
    if "target" in msg:
        target = msg["target"]
        if target and target != entry.options.get(BACKBONE_IP_ALERT_TARGET) and not hass.states.get(target):
            connection.send_error(msg["id"], "unknown_recipient", "Unknown notification recipient")
            return
        if target:
            options[BACKBONE_IP_ALERT_TARGET] = target
        else:
            options.pop(BACKBONE_IP_ALERT_TARGET, None)
    if options != dict(entry.options):
        # The options listener publishes the setting to every open panel.
        hass.config_entries.async_update_entry(entry, options=options)
        _LOGGER.info("Backbone address alert saved: enabled=%s, external=%s", options.get(BACKBONE_IP_ALERT, False),
                     BACKBONE_IP_ALERT_TARGET in options)
    connection.send_result(msg["id"])


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/acknowledge_address_changes",
    vol.Required("node_ids"): vol.All([vol.All(str, _uuid)], vol.Length(min=1, max=1000), vol.Unique()),
})
@websocket_api.require_admin
@websocket_api.async_response
async def acknowledge_address_changes(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Take address changes out of review, in To do and in the address plan at once; the Journal keeps its lines."""
    if not (entry := _entry(hass, connection, msg)):
        return
    monitor = entry.runtime_data.address_monitor
    count = await monitor.acknowledge_changes(msg["node_ids"]) if monitor else 0
    _LOGGER.info("Acknowledged address changes: count=%d", count)
    connection.send_result(msg["id"], {"acknowledged": count})


_PORT_NUMBER = vol.All(int, vol.Range(min=1, max=MAX_PORTS))
_PORTS = vol.Any(None, vol.Schema({
    vol.Required("count"): _PORT_NUMBER,
    vol.Optional("speed_mbps"): vol.Any(None, int),
    vol.Optional("fast"): vol.Any(None, vol.Schema({vol.Required("count"): int, vol.Required("speed_mbps"): int})),
    vol.Optional("uplink_port"): vol.Any(None, int),
}))
_ASSIGNMENTS = vol.Schema({vol.All(str, _uuid): vol.Any(None, int)})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/link_history",
    vol.Required("node_id"): vol.All(str, _uuid),
})
@websocket_api.require_admin
@websocket_api.async_response
async def link_history(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Return the last 24 hours of the response time Home Assistant records for one equipment.

    The values are those of the Uptime Kuma response time sensor bound to the record as its
    host reachability, read from Recorder as half-hour medians. Nothing is measured or
    stored by this command: a record without such a sensor answers `not_found`, and a
    Recorder that cannot be read answers `unavailable`.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    runtime = entry.runtime_data
    node = runtime.topology.nodes.get(UUID(msg["node_id"]))
    entity_id = response_sensor(node, er.async_get(hass)) if node else None
    if entity_id is None:
        _LOGGER.debug("Response time history unavailable: the record has no response time sensor")
        connection.send_error(msg["id"], "not_found", "No response time is recorded for this equipment")
        return
    history = await response_history(hass, entity_id, runtime.thresholds)
    if history is None:
        connection.send_error(msg["id"], "unavailable", "The recorded history cannot be read")
        return
    connection.send_result(msg["id"], {"entity_id": entity_id, **history})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_switch_ports",
    vol.Required("node_id"): vol.All(str, _uuid),
    vol.Required("ports"): _PORTS,
    vol.Optional("assignments"): _ASSIGNMENTS,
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
    if not (entry := _entry(hass, connection, msg)):
        return
    current = configuration(entry.data)
    records = {node["node_id"]: node for node in current["nodes"]}
    record = records.get(msg["node_id"])
    if record is None or record.get("node_type") != "switch":
        _LOGGER.debug("Port declaration rejected: the record is absent or is not a switch")
        connection.send_error(msg["id"], "not_found", "Switch does not exist")
        return
    if msg["previous"] != declared_ports(records, msg["node_id"]):
        _LOGGER.debug("Port declaration rejected: the ports changed since the window was opened")
        connection.send_error(msg["id"], "settings_changed", "The ports changed meanwhile")
        return
    try:
        changed = applied_ports(records, msg["node_id"], msg["ports"], msg.get("assignments", {}))
        for key, proposed in changed.items():
            records[key] = NODE(proposed)
        # A contradiction on the switch or on any record plugged into it refuses the whole declaration.
        if any(key == msg["node_id"] or records[key].get("parent_id") == msg["node_id"]
               for key, _ in port_errors(records.values())):
            raise ValueError("The ports contradict the tree")
        topology = parse_nodes(records.values())
    except (ValueError, vol.Invalid):
        _LOGGER.warning("Port declaration rejected: reason=invalid_ports")
        connection.send_error(msg["id"], "invalid_ports", "The ports are invalid")
        return
    # No await between reading, validating and replacing the config entry.
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": list(records.values())})
    entry.runtime_data.update_topology(topology, entry.runtime_data.observer_id)
    result = declared_ports(records, msg["node_id"])
    _LOGGER.info("Declared switch ports: declared=%s, ports=%d, numbered=%d", result["ports"] is not None,
                 (result["ports"] or {}).get("count", 0), len(result["assignments"]))
    connection.send_result(msg["id"], result)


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
    if not (entry := _entry(hass, connection, msg)):
        return
    current = configuration(entry.data)
    records = {node["node_id"]: node for node in current["nodes"]}
    record = records.get(msg["node_id"])
    monitor = getattr(entry.runtime_data, "address_monitor", None)
    # Two routers of one network: its ranges belong to the one the plan is drawn for.
    if record is None or record.get("node_type") not in NETWORK_OWNERS or in_another_network(
            current["nodes"], monitor.networks if monitor else (), record):
        _LOGGER.debug("Range declaration rejected: the record is absent or owns no network")
        connection.send_error(msg["id"], "not_found", "Router does not exist")
        return
    if msg["previous"] != declared_ranges(record):
        _LOGGER.debug("Range declaration rejected: the ranges changed since the window was opened")
        connection.send_error(msg["id"], "settings_changed", "The ranges changed meanwhile")
        return
    proposed = {key: value for key, value in record.items() if key not in RANGE_FIELDS}
    if msg["dhcp_range"]:
        proposed["dhcp_range"] = msg["dhcp_range"]
    if msg["static_ranges"]:
        proposed["static_ranges"] = msg["static_ranges"]
    try:
        records[msg["node_id"]] = NODE(proposed)
        topology = parse_nodes(records.values())
    except (ValueError, vol.Invalid):
        _LOGGER.warning("Range declaration rejected: reason=invalid_ranges")
        connection.send_error(msg["id"], "invalid_ranges", "The ranges are invalid")
        return
    # No await between reading, validating and replacing the config entry.
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": list(records.values())})
    entry.runtime_data.update_topology(topology, entry.runtime_data.observer_id)
    result = declared_ranges(records[msg["node_id"]])
    _LOGGER.info("Declared network address ranges: dhcp=%s, static_ranges=%d", result["dhcp_range"] is not None,
                 len(result["static_ranges"]))
    connection.send_result(msg["id"], result)
