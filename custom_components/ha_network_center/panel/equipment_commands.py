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
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er

from ..alerts.alert_settings import (
    ALERT_DEFAULTS,
    ALERT_QUIET_END,
    ALERT_QUIET_START,
    ALERT_SCHEMA,
    ALERT_SETTINGS,
    ALERTS_LOCAL_ACCEPTED,
    INTERNET_ALERT,
    INTERNET_ALERT_MINUTES,
    MAX_TARGETS,
    OUTAGE_ALERT,
    OUTAGE_ALERT_MINUTES,
    WEEK_REPORT,
    WEEK_REPORT_DAY,
    WEEK_REPORT_HOUR,
    AlertSettings,
)
from ..const import ALERT_TARGETS, BACKBONE_IP_ALERT, BACKBONE_IP_ALERT_TARGET
from ..inventory.equipment_removal import departing, erase_departed, read_neighbors
from ..inventory.lost_sources import acknowledged, to_review, with_tree
from ..model.document import NODE, configuration
from ..model.equipment_edits import edited_record, still_referenced, tracking, with_setting
from ..model.topology import parse_nodes
from ..runtime.setting_changes import watched
from ..sources.link_quality import response_history, response_sensor
from ..storage.journal import record_change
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
@websocket_api.async_response
async def remove_ignored(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Remove ignored records the administrator confirmed, in one write.

    Only records whose tracking is `ignore` are accepted (`invalid_format` otherwise), and a
    record another one still refers to is refused as `in_use`. A device Home Assistant still
    lists comes back among the new devices of the inventory.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    neighbors = await read_neighbors(hass, entry)
    if entry.state is not ConfigEntryState.LOADED:
        connection.send_error(msg["id"], "not_loaded", "Network Center is not loaded")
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
        connection.send_error(msg["id"], "invalid_topology", "The change would make the tree invalid")
        return
    runtime = entry.runtime_data
    erased, options = departing(hass, entry, selected, kept, neighbors)
    hass.config_entries.async_update_entry(entry, data=with_tree(entry.data, kept, current.get("observer_node_id")), options=options)
    # The removal has its own Journal line: what goes with the record is no setting saved.
    runtime.settings_seen = watched(entry.options, entry.data)
    runtime.update_topology(topology, runtime.observer_id)
    runtime.publish_fields(address_findings={**runtime.address_findings, "stale_ignored": [
        item for item in runtime.address_findings["stale_ignored"] if item["node_id"] not in selected]})
    for uid in selected:
        record_change(hass, entry.entry_id, "equipment_removed", key=uid, name=records[uid]["name"], sources=["panel"],
                      node=uid)
    await erase_departed(hass, runtime, erased, selected)
    _LOGGER.info("Removed ignored records: count=%d", len(selected))
    connection.send_result(msg["id"], {"removed": len(selected)})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_alerts",
    vol.Optional("targets"): ALERT_SCHEMA[ALERT_TARGETS],
    # One recipient added or taken out, whatever the others are now.
    vol.Optional("recipient"): {vol.Required("entity_id"): vol.Match(r"^notify\.[a-z0-9_]+$"), vol.Required("chosen"): bool},
    # Both hours, or null for no silent hours.
    vol.Optional("quiet"): vol.Any(None, vol.All([ALERT_SCHEMA[ALERT_QUIET_START]], vol.Length(min=2, max=2))),
    vol.Optional("outage"): bool,
    vol.Optional("outage_minutes"): ALERT_SCHEMA[OUTAGE_ALERT_MINUTES],
    vol.Optional("internet"): bool,
    vol.Optional("internet_minutes"): ALERT_SCHEMA[INTERNET_ALERT_MINUTES],
    # The summary of the week: whether it is sent, its day (0 for Monday) and its hour.
    vol.Optional("week"): bool,
    vol.Optional("week_day"): ALERT_SCHEMA[WEEK_REPORT_DAY],
    vol.Optional("week_hour"): ALERT_SCHEMA[WEEK_REPORT_HOUR],
    vol.Optional("accepted"): bool,
})
@websocket_api.require_admin
@callback
def set_alerts(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Change the common alert settings: who is told, the silent hours, and what is told without a rule.

    Only the settings named are written. A ``recipient`` is added to the list in force, or taken out
    of it, so that two changes made one after the other never undo each other. A recipient Home
    Assistant does not hold is refused as ``unknown_recipient``, unless it was already chosen; one
    more than a list may hold, and two equal hours, as ``invalid_format``.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    options = dict(entry.options)
    chosen = AlertSettings.read(entry.options).targets
    targets = list(msg.get("targets", chosen))
    if one := msg.get("recipient"):
        named = one["entity_id"]
        targets = list(dict.fromkeys([*targets, named])) if one["chosen"] else [target for target in targets if target != named]
    if any(target not in chosen and not hass.states.get(target) for target in targets):
        connection.send_error(msg["id"], "unknown_recipient", "Unknown notification recipient")
        return
    if len(targets) > MAX_TARGETS:
        connection.send_error(msg["id"], "invalid_format", "Too many notification recipients")
        return
    if targets != list(chosen):
        options[ALERT_TARGETS] = targets
    if "quiet" in msg:
        if msg["quiet"] and msg["quiet"][0] == msg["quiet"][1]:
            connection.send_error(msg["id"], "invalid_format", "Silent hours start and end at the same time")
            return
        for key, hour in zip((ALERT_QUIET_START, ALERT_QUIET_END), msg["quiet"] or (None, None), strict=True):
            options[key] = hour
    options.update({key: msg[name] for name, key in (
        ("outage", OUTAGE_ALERT), ("outage_minutes", OUTAGE_ALERT_MINUTES), ("internet", INTERNET_ALERT),
        ("internet_minutes", INTERNET_ALERT_MINUTES), ("week", WEEK_REPORT), ("week_day", WEEK_REPORT_DAY), ("week_hour", WEEK_REPORT_HOUR),
        ("accepted", ALERTS_LOCAL_ACCEPTED)) if name in msg})
    # What equals its default is not stored: a later version may change the default for whoever never touched it.
    options = {key: value for key, value in options.items()
               if key not in ALERT_SETTINGS or value not in (None, []) and value != ALERT_DEFAULTS.get(key)}
    if options != dict(entry.options):
        # The options listener publishes the settings to every open panel.
        hass.config_entries.async_update_entry(entry, options=options)
        settings = AlertSettings.read(options)
        _LOGGER.info("Alert settings saved: recipients=%d, silent_hours=%s, important=%s, internet=%s, week=%s",
                     len(settings.targets), settings.quiet_start is not None, settings.outage, settings.internet, settings.week)
    connection.send_result(msg["id"], AlertSettings.read(options).payload())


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


# What the equipment form and the tracking window may change in how a presence is read.
PREVIEW_FIELDS = ("state_entity", "state_source", "kuma_mode", "connectivity_max_age", "network_max_age", "strict", "sleepy",
                  "expected_checkin_interval", "checkin_tolerance", "router_tracker", "tracker_router_id", "device_id")


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/setting_preview",
    vol.Required("node_id"): vol.All(str, _uuid),
    vol.Required("changes"): vol.All(
        {vol.In(PREVIEW_FIELDS): vol.Any(None, bool, vol.All(vol.Coerce(int), vol.Range(min=0, max=604800)),
                                         vol.All(str, vol.Length(max=255))),
         vol.Optional("tracking"): vol.In(("supervise", "observe", "ignore"))},
        vol.Length(min=1)),
})
@websocket_api.require_admin
@callback
def setting_preview(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Say what saving these settings would do to an equipment, without saving anything.

    ``changes`` holds the fields the form or the tracking window shows, as they stand: a
    named field replaces the record's, an emptied one removes it. The answer is empty when
    saving would change nothing worth telling, or while the answers do not make a valid
    record yet (the form says so itself when it is saved).
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    records = {item["node_id"]: item for item in entry.data.get("nodes", [])}
    record = records.get(msg["node_id"])
    if record is None:
        connection.send_error(msg["id"], "not_found", "Equipment not found")
        return
    try:
        records[msg["node_id"]] = NODE(with_setting(record, msg["changes"]))
        topology = parse_nodes(records.values())
    except (ValueError, vol.Invalid):
        _LOGGER.debug("Setting preview skipped: the answers do not make a valid record")
        connection.send_result(msg["id"], {})
        return
    result = entry.runtime_data.preview_setting(topology, UUID(msg["node_id"]))
    _LOGGER.debug("Setting previewed: state_changes=%s, incident=%s, push=%s",
                  "after" in result, result.get("incident"), result.get("push"))
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/tracking_preview",
    vol.Required("node_ids"): vol.All([vol.All(str, _uuid)], vol.Length(min=1, max=1000)),
    vol.Required("tracking"): vol.In(("supervise", "observe", "ignore")),
})
@websocket_api.require_admin
@callback
def tracking_preview(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Say which incidents a tracking applied to a selection would close or open, without applying it.

    The answer lists the equipment concerned (``closes``, ``opens``); both are empty when
    the tracking would change no incident, or while it cannot be applied as it stands (the
    apply itself says why).
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    chosen = set(msg["node_ids"])
    stored = {item["node_id"]: item for item in entry.data.get("nodes", [])}
    try:
        # The same steps as the apply (``update_nodes``): its refusal first, then the edited records.
        if msg["tracking"] == "ignore" and still_referenced(entry.data.get("observer_node_id"), stored, chosen & stored.keys()):
            raise ValueError("in use")
        topology = parse_nodes(NODE(edited_record(item, {"tracking": msg["tracking"]})) if key in chosen else item
                               for key, item in stored.items())
    except (ValueError, vol.Invalid):
        _LOGGER.debug("Tracking preview skipped: the tree would not be valid")
        connection.send_result(msg["id"], {"closes": [], "opens": []})
        return
    result = entry.runtime_data.preview_tracking(topology, [UUID(key) for key in chosen])
    _LOGGER.debug("Tracking previewed: selected=%d, closes=%d, opens=%d", len(chosen), len(result["closes"]), len(result["opens"]))
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/acknowledge_lost_sources",
    vol.Required("node_ids"): vol.All([vol.All(str, _uuid)], vol.Length(min=1, max=1000), vol.Unique()),
})
@websocket_api.require_admin
@callback
def acknowledge_lost_sources(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Take the sources records lost out of review, and give them up.

    The Journal keeps its lines. The records no longer get these entities back by themselves:
    an administrator chooses them again.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    waiting = to_review(entry.data)
    selected = [key for key in msg["node_ids"] if key in waiting]
    if selected:
        # The listener of the entry publishes the shorter list to every open panel.
        hass.config_entries.async_update_entry(entry, data=acknowledged(entry.data, selected))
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
