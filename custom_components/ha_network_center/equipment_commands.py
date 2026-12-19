"""Panel commands on equipment records: the removal of stale ignored records, the backbone
address alert and the acknowledgement of its changes; and the read of a recorded response time.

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

from .const import BACKBONE_IP_ALERT, BACKBONE_IP_ALERT_TARGET, LOST_SOURCES
from .coordinator import parse_nodes
from .equipment_edits import still_referenced, tracking
from .event import record_change
from .link_quality import response_history, response_sensor
from .transfer import configuration
from .websocket_api import _entry

if TYPE_CHECKING:
    from homeassistant.components.websocket_api import ActiveConnection
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)


def _uuid(value: Any) -> str:
    try:
        return str(UUID(value))
    except (AttributeError, TypeError, ValueError) as err:
        raise vol.Invalid("Invalid node ID") from err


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


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/acknowledge_lost_sources",
    vol.Required("node_ids"): vol.All([vol.All(str, _uuid)], vol.Length(min=1, max=1000), vol.Unique()),
})
@websocket_api.require_admin
@callback
def acknowledge_lost_sources(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Take the sources records lost out of review.

    The Journal keeps its lines, and the records still get back what they lost when the
    entity that replaces it exists: only the reminder goes.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    stored = entry.options.get(LOST_SOURCES, {})
    selected = [key for key in msg["node_ids"] if key in stored and not stored[key].get("seen")]
    if selected:
        # The options listener publishes the shorter list to every open panel.
        hass.config_entries.async_update_entry(entry, options={**entry.options, LOST_SOURCES: {
            key: {**memory, "seen": True} if key in selected else memory for key, memory in stored.items()}})
    _LOGGER.info("Acknowledged lost sources: count=%d", len(selected))
    connection.send_result(msg["id"], {"acknowledged": len(selected)})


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
