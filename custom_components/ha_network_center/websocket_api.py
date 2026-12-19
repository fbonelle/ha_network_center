"""Admin-only access to the topology snapshot and validated graph replacement."""

from __future__ import annotations

import logging
from asyncio import shield
from functools import partial
from time import monotonic
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID

import probatio as vol
from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import (
    APPEARANCE,
    APPEARANCES,
    DISCOVERY_NOTIFY_TARGETS,
    DOMAIN,
    MERGED_NODES,
    INCIDENT_LIMIT,
    INCIDENT_RETENTION,
    NETWORK_CONTROLS,
    OPTIONAL_SUPERVISION,
    REFUSED_PROPOSALS,
    REPORT_REVIEWS,
    SCHEMA_VERSION,
    STATUS_ANIMATIONS,
    SUPERVISION_RANGES,
    VIRTUAL_NEIGHBORS,
    set_network_control,
)
from .config_flow import PANEL_STEPS
from .coordinator import parse_nodes
from .discovery import EXCLUDED_DEVICES, candidates
from .equipment_edits import CHANGE_FIELDS, edited_record, still_referenced
from .equipment_edits import tracking as tracking_of
from .equipment_merge import merge_plan
from .event import record_change
from .inventory_insights import (
    PROFILE_FIELDS,
    PROFILE_MAX_LENGTH,
    attachment,
    confirmed_reports,
    identify,
    identity_facts,
    observation_times,
    reported_network,
    subnet_rules,
    unique_address,
    updated_profiles,
)
from .network_info import add_vendors, describe_network_identity, network_info
from .network_inventory import arp_neighbors, presentation
from .network_inventory import decision as inventory_decision
from .network_inventory import preview as inventory_preview
from .node_entities import node_identifier
from .notifications import last_delivery, send_message
from .placement import placement_candidates, placement_rows
from .provider_settings import DISABLED_SOURCES, source_catalog
from .thresholds import ORDERED, SPEC, THRESHOLDS
from .thresholds import catalogue as threshold_catalogue
from .thresholds import resolve as resolve_thresholds
from .thresholds import updated as updated_thresholds
from .source_repairs import REPAIR_TARGET
from .storage import encode
from .transfer import (
    MAX_DOCUMENT_BYTES,
    NODE,
    _uuid,
    configuration,
    export_yaml,
    fingerprint,
    full_backup,
    import_backup,
    import_reason,
    parse_import_yaml,
    prepare_import,
)
from .tree_yaml import PATHS
from .wifi import inventory

if TYPE_CHECKING:
    from homeassistant.components.websocket_api import ActiveConnection
    from homeassistant.config_entries import ConfigEntry, ConfigFlowContext
    from homeassistant.core import HomeAssistant

    from .coordinator import Runtime
    from .models import Node


_LOGGER = logging.getLogger(__name__)


def _entry(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> ConfigEntry | None:
    entry = next(
        (entry for entry in hass.config_entries.async_entries(DOMAIN) if entry.state is ConfigEntryState.LOADED and getattr(entry, "runtime_data", None) is not None),
        None,
    )
    if entry is None:
        _LOGGER.debug("WebSocket request ignored: integration unavailable")
        connection.send_error(msg["id"], "not_loaded", "Network Center is not loaded")
    return entry


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/get_topology",
    vol.Optional("schema_version", default=SCHEMA_VERSION): SCHEMA_VERSION,
})
@websocket_api.require_admin
@callback
def get_topology(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Return the current topology snapshot to an administrator."""
    if entry := _entry(hass, connection, msg):
        connection.send_result(msg["id"], entry.runtime_data.get_snapshot())


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/subscribe_topology",
    vol.Optional("incremental", default=False): bool,
    vol.Optional("schema_version", default=SCHEMA_VERSION): SCHEMA_VERSION,
})
@websocket_api.require_admin
@callback
def subscribe_topology(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Stream snapshots, or deltas when the browser is up to date, until the subscription ends."""
    if not (entry := _entry(hass, connection, msg)):
        return
    runtime = entry.runtime_data

    revision = None

    @callback
    def send_snapshot() -> None:
        """Send the last delta when it starts from the browser's revision, otherwise a full snapshot."""
        nonlocal revision
        delta = runtime.last_delta
        event = delta if msg["incremental"] and delta and delta["base_revision"] == revision else runtime.get_snapshot()
        connection.send_event(msg["id"], event)
        revision = runtime.revision

    runtime.listeners.add(send_snapshot)
    _LOGGER.debug("Subscribed to topology updates at revision %d", runtime.revision)

    @callback
    def unsubscribe() -> None:
        """Stop sending updates when the browser ends the subscription."""
        runtime.listeners.discard(send_snapshot)
        runtime.subscription_closers.discard(close)
        _LOGGER.debug("Unsubscribed from topology updates")

    @callback
    def close() -> None:
        # The runtime is unloading: end this subscription and tell the browser to subscribe
        # again, so open cards follow the next runtime instead of freezing on this one.
        """End the subscription from the server side when the runtime unloads."""
        unsubscribe()
        connection.subscriptions.pop(msg["id"], None)
        connection.send_event(msg["id"], {"unloaded": True})

    runtime.subscription_closers.add(close)
    connection.subscriptions[msg["id"]] = unsubscribe
    connection.send_result(msg["id"])
    send_snapshot()


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/replace_nodes",
    vol.Required("expected_revision"): vol.All(int, vol.Range(min=1)),
    vol.Required("nodes"): vol.All([NODE], vol.Length(max=1000)),
    vol.Optional("observer_node_id"): vol.Any(None, vol.All(str, _uuid)),
})
@websocket_api.require_admin
@callback
def replace_nodes(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Replace the node list when the caller still holds the current revision."""
    if not (entry := _entry(hass, connection, msg)):
        return
    runtime = entry.runtime_data
    if msg["expected_revision"] != runtime.revision:
        _LOGGER.debug("Topology replacement rejected: expected_revision=%d, current_revision=%d",
                      msg["expected_revision"], runtime.revision)
        connection.send_error(msg["id"], "revision_conflict", "Topology has changed")
        return
    try:
        topology = parse_nodes(msg["nodes"])
        raw_observer_id = msg.get("observer_node_id", entry.data.get("observer_node_id"))
        observer_id = UUID(raw_observer_id) if raw_observer_id else None
        if observer_id is not None and observer_id not in topology.nodes:
            raise ValueError("Unknown observer")
    except ValueError as err:
        _LOGGER.warning("Topology replacement rejected: declared graph is invalid")
        connection.send_error(msg["id"], "invalid_topology", import_reason(err))
        return
    hass.config_entries.async_update_entry(entry, data={
        **entry.data, "nodes": msg["nodes"], "observer_node_id": raw_observer_id,
    })
    runtime.update_topology(topology, observer_id)
    connection.send_result(msg["id"], runtime.get_snapshot())


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/get_incidents",
    vol.Optional("state", default="active"): vol.In(("active", "resolved")),
    vol.Optional("severity"): vol.In(("normal", "critical")),
    vol.Optional("node_ids"): [vol.All(str, _uuid)],
    vol.Optional("offset", default=0): vol.All(int, vol.Range(min=0)),
    vol.Optional("limit", default=50): vol.All(int, vol.Range(min=1, max=100)),
})
@websocket_api.require_admin
@callback
def get_incidents(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Return active incidents and the retained history."""
    if not (entry := _entry(hass, connection, msg)):
        return
    journal = entry.runtime_data.journal
    incidents = (
        journal.active.values() if msg["state"] == "active" else journal.resolved
    )
    severity = msg.get("severity")
    if "node_ids" in msg:
        scope = {UUID(value) for value in msg["node_ids"]}
        incidents = (item for item in incidents if item.cause in scope or not scope.isdisjoint(item.affected))
    incidents = sorted(
        (incident for incident in incidents if severity is None or incident.severity == severity),
        key=lambda incident: incident.opened_at, reverse=True,
    )
    _LOGGER.debug("Read incident page: state=%s, severity=%s, total=%d",
                  msg["state"], severity or "all", len(incidents))
    start = msg["offset"]
    connection.send_result(msg["id"], {
        "schema_version": SCHEMA_VERSION,
        "total": len(incidents),
        "incidents": [encode(item) for item in incidents[start:start + msg["limit"]]],
    })


def _diagnostic_sources(hass: HomeAssistant, runtime: Runtime, node: Node) -> dict[str, Any]:
    """Use polling capability of the loaded entity, never a guessed probe target."""
    from homeassistant.helpers.entity_component import DATA_INSTANCES
    result = {}
    components = hass.data.get(DATA_INSTANCES, {})
    for entity in filter(None, (node.state_entity, *node.service_entities)):
        state = runtime.source_states.get(entity)
        component = components.get(entity.partition(".")[0])
        instance = component.get_entity(entity) if component else None
        if state and not state.attributes.get("restored"):
            result[entity] = {"at": state.last_reported.timestamp(), "poll": bool(instance and instance.should_poll)}
    return result


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/get_node",
    vol.Optional("include_network_info", default=False): bool,
    vol.Required("node_id"): vol.All(str, _uuid),
    vol.Optional("schema_version", default=SCHEMA_VERSION): SCHEMA_VERSION,
})
@websocket_api.require_admin
@websocket_api.async_response
async def get_node(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Return the details of one configured equipment."""
    if not (entry := _entry(hass, connection, msg)):
        return
    runtime = entry.runtime_data
    node_id = UUID(msg["node_id"])
    if node_id not in runtime.topology.nodes:
        _LOGGER.debug("Node details unavailable: node is absent from the current graph")
        connection.send_error(msg["id"], "not_found", "Node does not exist")
        return
    topology = runtime.topology
    node = topology.nodes[node_id]
    extra = {}
    if msg["include_network_info"]:
        extra["network_info"] = await network_info(hass, topology, node, entry.options.get(DISABLED_SOURCES, ()))
        if (entry.state is not ConfigEntryState.LOADED or entry.runtime_data is not runtime
                or runtime.topology is not topology):
            connection.send_error(msg["id"], "stale", "Topology changed while loading details")
            return
    state = runtime.health[node_id]
    summary = next(node for node in runtime.snapshot["nodes"] if node["node_id"] == msg["node_id"])
    hops = {}
    seen = {node_id}
    current = summary
    indexed = {row["node_id"]: row for row in runtime.snapshot["nodes"]}
    while parent := current.get("observed_wifi_parent_id") or current.get("parent_id") or current.get("network_router_id"):
        parent_id = UUID(parent)
        if parent_id in seen or parent not in indexed:
            break
        seen.add(parent_id)
        current = indexed[parent]
        parent_node = topology.nodes[parent_id]
        source = runtime.source_states.get(parent_node.state_entity) if parent_node.state_entity else None
        if source and not source.attributes.get("restored"):
            hops[parent] = source.last_reported.timestamp()
    wan_source = runtime.wan_settings.get("wan_connectivity_entity")
    if wan_source and (source := runtime.source_states.get(wan_source)) and not source.attributes.get("restored"):
        hops["wan"] = source.last_reported.timestamp()
    connection.send_result(msg["id"], {
        "schema_version": SCHEMA_VERSION,
        "revision": runtime.revision,
        "node": {
            **summary,
            # Wi-Fi readings and source quality with their times, read when the record opens.
            **runtime.node_evidence.get(msg["node_id"], {}),
            **extra,
            "source_device_id": node.device_id,
            # When the address the record carries was last observed; None for a typed address.
            "ip_at": _address_time(runtime, msg["node_id"], summary.get("ip")),
            "diagnostic_sources": _diagnostic_sources(hass, runtime, node),
            "hop_times": hops,
            "absence_alert_minutes": (node.absence_alert_minutes if node.individual_delay else
                runtime.alert_rules.get(runtime.rule_scopes.get(node_id), {}).get("minutes", node.absence_alert_minutes)),
            "alert_scope": (runtime.scope_name(scope) if not node.individual_delay and (scope := runtime.rule_scopes.get(node_id)) else None),
            "status_entity": er.async_get(hass).async_get_entity_id(
                "sensor", DOMAIN, f"{node_identifier(entry.entry_id, node_id)}_status"
            ),
            "state_entity": node.state_entity,
            "power_sensor": node.power_sensor,
            "traffic_sensor": node.traffic_sensor,
            "power_switch": node.power_switch,
            "pending_since": state.pending_since,
            "last_evidence": state.last_evidence,
            "source": state.source.value if state.source else None,
            "incident_ids": [
                str(incident.incident_id)
                for incident in runtime.incidents.values()
                if node_id in incident.affected
            ],
        },
    })


def _address_time(runtime: Any, node_id: str, ip: str | None) -> float | None:
    """The last time a source gave the address an equipment carries."""
    seen = runtime.address_monitor.nodes.get(node_id, {}) if runtime.address_monitor else {}
    return seen.get("ip_at") if ip and seen.get("ip") == ip else None


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/get_candidates",
    vol.Optional("offset", default=0): vol.All(int, vol.Range(min=0)),
    vol.Optional("limit", default=50): vol.All(int, vol.Range(min=1, max=100)),
})
@websocket_api.require_admin
@callback
def get_candidates(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Return Home Assistant devices that could be added to the topology."""
    if not (entry := _entry(hass, connection, msg)):
        return
    discovered = candidates(
        hass, entry.runtime_data.topology, {*entry.options.get(EXCLUDED_DEVICES, ()),
            *(r["device_id"] for r in entry.data.get("nodes", ()) if r.get("device_id"))}, entry.options.get(DISABLED_SOURCES, ()),
    )
    _LOGGER.debug("Registry discovery returned %d candidates: identity_conflicts=%d",
                  len(discovered), sum(item["identity_conflict"] for item in discovered))
    start = msg["offset"]
    connection.send_result(msg["id"], {
        "schema_version": SCHEMA_VERSION,
        "total": len(discovered),
        "candidates": discovered[start:start + msg["limit"]],
    })


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/export_topology",
    vol.Optional("backup", default=False): bool,
    vol.Optional("settings", default=False): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def export_topology(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Export the topology as YAML, the full settings backup, or the last automatic backup taken before an import."""
    if not (entry := _entry(hass, connection, msg)):
        return
    if msg["settings"]:
        backup = full_backup(entry)
        content = await hass.async_add_executor_job(export_yaml, backup)
        _LOGGER.info("Exported YAML: source=settings backup, nodes=%d", len(backup["topology"]["nodes"]))
        entry.runtime_data.record_export()
        connection.send_result(msg["id"], {"yaml": content})
        return
    if msg["backup"]:
        async with entry.runtime_data.import_lock:
            document = await import_backup(hass, entry.entry_id).async_load()
        if document is None:
            _LOGGER.debug("YAML backup export requested before a backup exists")
            connection.send_error(msg["id"], "not_found", "No import backup exists")
            return
    else:
        document = configuration(entry.data)
    content = await hass.async_add_executor_job(export_yaml, document)
    _LOGGER.info("Exported YAML: source=%s, nodes=%d",
                 "backup" if msg["backup"] else "active configuration", len(document["nodes"]))
    entry.runtime_data.record_export()
    connection.send_result(msg["id"], {"yaml": content})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/import_topology",
    vol.Required("yaml"): vol.All(str, vol.Length(max=MAX_DOCUMENT_BYTES)),
    vol.Required("mode"): vol.In(("merge", "replace")),
    vol.Optional("confirmation"): vol.Match(r"^[0-9a-f]{64}$"),
})
@websocket_api.require_admin
@websocket_api.async_response
async def import_topology(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Preview or apply a YAML topology, replacing or merging with the current one."""
    if not (entry := _entry(hass, connection, msg)):
        return
    runtime = entry.runtime_data
    try:
        baseline = configuration(entry.data)
        incoming = await hass.async_add_executor_job(parse_import_yaml, msg["yaml"], baseline["nodes"],
                                                          baseline["observer_node_id"] if msg["mode"] == "merge" else None)
    except ValueError as err:
        _LOGGER.warning("YAML import rejected: document could not be parsed or validated")
        connection.send_error(msg["id"], "invalid_topology", import_reason(err))
        return
    async with runtime.import_lock:
        if entry.state is not ConfigEntryState.LOADED or not _serves(entry, runtime):
            connection.send_error(msg["id"], "not_loaded", "Network Center is not loaded")
            return
        try:
            current = configuration(entry.data)
            if baseline != current:
                connection.send_error(msg["id"], "revision_conflict", "Preview the import again")
                return
            document, topology, observer, diff = prepare_import(current, incoming, msg["mode"])
        except (ValueError, vol.Invalid) as err:
            _LOGGER.warning("YAML import rejected: resulting graph is invalid")
            connection.send_error(msg["id"], "invalid_topology", import_reason(err))
            return
        confirmation = fingerprint(current, incoming, msg["mode"])
        previous = {n["node_id"]: n for n in current["nodes"]}
        cleared = {n["yaml_key"]: sorted(PATHS[field] for field in previous[n["node_id"]].keys() - n.keys() if field in PATHS)
                   for n in document["nodes"] if n["node_id"] in previous and previous[n["node_id"]].keys() - n.keys()}
        result = {"diff": diff, "cleared_fields": cleared}
        if msg.get("confirmation") is None:
            _LOGGER.debug("Prepared YAML import preview: mode=%s, added=%d, updated=%d, removed=%d",
                          msg["mode"], diff["added"], diff["updated"], diff["removed"])
            connection.send_result(msg["id"], {**result, "confirmation": confirmation})
            return
        if msg["confirmation"] != confirmation:
            _LOGGER.debug("YAML confirmation rejected: preview is out of date")
            connection.send_error(msg["id"], "revision_conflict", "Preview the import again")
            return
        if current != document:
            backup = import_backup(hass, entry.entry_id)
            await backup.async_save(current)
            if await backup.async_load() != current:
                _LOGGER.error("YAML import stopped: could not verify the recovery backup")
                connection.send_error(msg["id"], "backup_failed", "Could not save the current topology")
                return
            if entry.state is not ConfigEntryState.LOADED or configuration(entry.data) != current:
                _LOGGER.debug("YAML import stopped: configuration changed during backup")
                connection.send_error(msg["id"], "revision_conflict", "Preview the import again")
                return
            hass.config_entries.async_update_entry(entry, data={
                **entry.data, "nodes": document["nodes"], "observer_node_id": document["observer_node_id"],
            })
            runtime.update_topology(topology, observer)
            record_change(hass, entry.entry_id, "topology_imported", key="topology", name="", sources=["panel"],
                          before=msg["mode"], after=f"+{diff['added']} ~{diff['updated']} -{diff['removed']}")
            _LOGGER.info("Applied YAML import: mode=%s, added=%d, updated=%d, removed=%d, backup_verified=true",
                         msg["mode"], diff["added"], diff["updated"], diff["removed"])
        else:
            _LOGGER.debug("YAML import was already applied: configuration is unchanged")
        connection.send_result(msg["id"], {**result, "applied": True})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_network_control",
    vol.Required("key"): vol.In(NETWORK_CONTROLS),
    vol.Required("enabled"): bool,
})
@websocket_api.require_admin
@callback
def update_network_control(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Apply one panel switch through the same option used by HA automations."""
    if entry := _entry(hass, connection, msg):
        set_network_control(hass, entry, msg["key"], msg["enabled"])
        _LOGGER.debug("Network control confirmed: control=%s, enabled=%s", msg["key"], msg["enabled"])
        connection.send_result(msg["id"], msg["enabled"])


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/open_equipment_options",
    vol.Required("target"): vol.Any("wan", "observer", "alert_rules", vol.In(PANEL_STEPS), vol.All(str, _uuid)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def open_equipment_options(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Start the existing options form for exactly the selected equipment or network settings."""
    if not (entry := _entry(hass, connection, msg)):
        return
    target = msg["target"]
    if (target not in ("wan", "observer", "alert_rules", *PANEL_STEPS)
            and not any(n["node_id"] == target for n in entry.data.get("nodes", ()))):
        connection.send_error(msg["id"], "unknown_node", "Unknown equipment")
        return
    # The options flow reads which settings to open from this key of its context.
    context = cast("ConfigFlowContext", {REPAIR_TARGET: target})
    result = await hass.config_entries.options.async_init(entry.entry_id, context=context)
    if result["type"] != "form":
        # A source with nothing to offer (no tracker, no DHCP match) ends its flow at once.
        _LOGGER.debug("Panel options ended at once: target_kind=%s, outcome=%s",
                      "step" if target in PANEL_STEPS else "settings", result["type"])
        connection.send_error(msg["id"], "settings_unavailable" if target in PANEL_STEPS else "settings_changed",
                              "Settings are unavailable")
        return
    _LOGGER.debug("Opened panel options: step=%s", result["step_id"])
    connection.send_result(msg["id"], result["flow_id"])


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_discovery_setting",
    vol.Required("setting"): vol.In(("recipient", "virtual_neighbors")),
    vol.Required("enabled"): bool,
    vol.Optional("entity_id"): vol.Match(r"^notify\.[a-z0-9_]+$"),
})
@websocket_api.require_admin
@callback
def set_discovery_setting(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Patch one preference without overwriting concurrent recipient selections."""
    if not (entry := _entry(hass, connection, msg)):
        return
    recipient = msg.get("entity_id")
    enabled = msg["enabled"]
    if (msg["setting"] == "recipient") != bool(recipient):
        connection.send_error(msg["id"], "invalid_setting", "Invalid discovery setting")
        return
    if recipient:
        targets = list(entry.options.get(DISCOVERY_NOTIFY_TARGETS, []))
        if enabled and recipient not in targets and not hass.states.get(recipient):
            connection.send_error(msg["id"], "unknown_recipient", "Unknown notification recipient")
            return
        value = list(dict.fromkeys([*targets, recipient])) if enabled else [t for t in targets if t != recipient]
        key = DISCOVERY_NOTIFY_TARGETS
    else:
        key, value = VIRTUAL_NEIGHBORS, enabled
    if entry.options.get(key, [] if recipient else False) != value:
        hass.config_entries.async_update_entry(entry, options={**entry.options, key: value})
        _LOGGER.info("Updated discovery setting: setting=%s, enabled=%s", msg["setting"], enabled)
    connection.send_result(msg["id"])


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_display",
    vol.Optional("animations"): bool,
    vol.Optional("appearance"): vol.In(APPEARANCES),
})
@websocket_api.require_admin
@callback
def set_display(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Store the integration-wide display preferences set in Configuration › Display."""
    if not (entry := _entry(hass, connection, msg)):
        return
    changes = {key: msg[name] for key, name in ((STATUS_ANIMATIONS, "animations"), (APPEARANCE, "appearance")) if name in msg}
    current = {STATUS_ANIMATIONS: entry.options.get(STATUS_ANIMATIONS, True),
               APPEARANCE: entry.options.get(APPEARANCE, "integration")}
    if any(current[key] != value for key, value in changes.items()):
        # The options listener publishes the change to every open panel and card.
        hass.config_entries.async_update_entry(entry, options={**entry.options, **changes})
        _LOGGER.info("Display preference saved: fields=%s", ",".join(sorted(changes)))
    result = {**current, **changes}
    connection.send_result(msg["id"], {"animations": result[STATUS_ANIMATIONS], "appearance": result[APPEARANCE]})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_supervision",
    # Settings that came later are optional: a client that predates them leaves them unchanged.
    **{(vol.Optional(key) if key in OPTIONAL_SUPERVISION else vol.Required(key)): vol.All(int, vol.Range(min=low, max=high))
       for key, (low, high) in SUPERVISION_RANGES.items()},
})
@websocket_api.require_admin
@callback
def set_supervision(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Store the supervision settings shared by every equipment (Configuration › Supervision)."""
    if not (entry := _entry(hass, connection, msg)):
        return
    settings = {key: msg[key] for key in SUPERVISION_RANGES if key in msg}
    if any(entry.options.get(key) != value for key, value in settings.items()):
        # The options listener applies them and refreshes every open panel and card.
        hass.config_entries.async_update_entry(entry, options={**entry.options, **settings})
        _LOGGER.info("Supervision settings saved from the panel")
    connection.send_result(msg["id"], settings)


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/retention_preview",
    vol.Required(INCIDENT_RETENTION): vol.All(int, vol.Range(min=SUPERVISION_RANGES[INCIDENT_RETENTION][0],
                                                              max=SUPERVISION_RANGES[INCIDENT_RETENTION][1])),
    vol.Required(INCIDENT_LIMIT): vol.All(int, vol.Range(min=SUPERVISION_RANGES[INCIDENT_LIMIT][0],
                                                          max=SUPERVISION_RANGES[INCIDENT_LIMIT][1])),
})
@websocket_api.require_admin
@callback
def retention_preview(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Say how many resolved incidents a retention and a history limit would remove, before they are saved.

    Lowering either cuts the history at once and for good: the panel asks for confirmation
    with this count. Nothing is changed by this command.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    journal = entry.runtime_data.journal
    connection.send_result(msg["id"], {
        "removed": journal.would_remove(dt_util.utcnow().timestamp(), msg[INCIDENT_RETENTION], msg[INCIDENT_LIMIT]),
        "kept": len(journal.resolved)})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/refuse_wifi_proposal",
    vol.Required("node_id"): vol.All(str, _uuid),
    vol.Required("ssid"): vol.All(str, vol.Length(min=1, max=64)),
    vol.Optional("bssid"): vol.Any(None, vol.Match(r"^(?:[0-9a-f]{2}:){5}[0-9a-f]{2}$")),
    vol.Required("refused"): bool,
})
@websocket_api.require_admin
@callback
def refuse_wifi_proposal(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Refuse a network the clients report for an access point, or withdraw that refusal.

    A refused proposal is no longer made for that equipment; nothing is declared and nothing
    is forgotten of what the clients report. The refusal goes with its record: removing the
    equipment removes it. An unknown equipment answers ``not_found``.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    if not any(record.get("node_id") == msg["node_id"] for record in entry.data.get("nodes", [])):
        connection.send_error(msg["id"], "not_found", "Node does not exist")
        return
    item = [msg["node_id"], msg["ssid"], msg.get("bssid")]
    stored = [value for value in entry.options.get(REFUSED_PROPOSALS, []) if value != item]
    if msg["refused"]:
        stored.append(item)
    if stored != entry.options.get(REFUSED_PROPOSALS, []):
        # The options listener publishes the proposals again without the refused one.
        hass.config_entries.async_update_entry(entry, options={**entry.options, REFUSED_PROPOSALS: stored})
        _LOGGER.info("Wi-Fi proposal decision saved: refused=%s, stored=%d", msg["refused"], len(stored))
    connection.send_result(msg["id"], {"refused": msg["refused"]})


@websocket_api.websocket_command({vol.Required("type"): "ha_network_center/thresholds"})
@websocket_api.require_admin
@callback
def read_thresholds(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Return the thresholds in force with the default and the range of each (Configuration › Thresholds)."""
    if not (entry := _entry(hass, connection, msg)):
        return
    connection.send_result(msg["id"], {"values": resolve_thresholds(entry.options.get(THRESHOLDS)),
                                       "catalogue": threshold_catalogue(), "ordered": [list(pair) for pair in ORDERED]})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_thresholds",
    # A number sets a threshold, null restores its default; thresholds left out keep their value.
    vol.Required("values"): {vol.In(SPEC): vol.Any(None, vol.All(vol.Coerce(float), vol.Range(min=-1_000_000, max=1_000_000)))},
    # The values the form was opened with, for the thresholds it changes.
    vol.Required("previous"): {vol.In(SPEC): vol.Coerce(float)},
})
@websocket_api.require_admin
@callback
def set_thresholds(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Store changed thresholds, all of them or none.

    Refused as ``settings_changed`` when a threshold no longer holds the value the form was
    opened with, and as ``invalid_thresholds`` with the reason (``range:<key>`` or
    ``order:<lower>:<higher>``) when the values are out of range or contradict each other.
    A threshold applies from the next reading and writes nothing to the Journal.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    current = resolve_thresholds(entry.options.get(THRESHOLDS))
    if any(current[key] != value for key, value in msg["previous"].items()):
        connection.send_error(msg["id"], "settings_changed", "Thresholds changed since the form was opened")
        return
    values = {key: None if value is None else (int(value) if SPEC[key].decimals == 0 and value == int(value) else value)
              for key, value in msg["values"].items()}
    stored, reason = updated_thresholds(entry.options.get(THRESHOLDS), values)
    if stored is None:
        _LOGGER.warning("Thresholds refused: reason=%s", reason)
        connection.send_error(msg["id"], "invalid_thresholds", reason or "invalid")
        return
    if stored != entry.options.get(THRESHOLDS, {}):
        # The options listener applies them and refreshes every open panel and card.
        hass.config_entries.async_update_entry(entry, options={**entry.options, THRESHOLDS: stored})
        _LOGGER.info("Thresholds saved from the panel: changed=%d", len(stored))
    connection.send_result(msg["id"], {"values": resolve_thresholds(stored)})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_maintenance",
    vol.Required("enabled"): bool,
    vol.Optional("node_id"): vol.All(str, _uuid),
    vol.Optional("duration_seconds"): vol.All(int, vol.Range(min=1, max=604800)),
})
@websocket_api.require_admin
@callback
def set_maintenance(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Start or end maintenance for the whole network or for one equipment."""
    if not (entry := _entry(hass, connection, msg)):
        return
    if entry.state is not ConfigEntryState.LOADED:
        connection.send_error(msg["id"], "not_loaded", "Network Center is not loaded")
        return
    runtime = entry.runtime_data
    node_id = UUID(msg["node_id"]) if "node_id" in msg else None
    if node_id is not None and node_id not in runtime.topology.nodes:
        _LOGGER.debug("Maintenance update rejected: node is absent from the current graph")
        connection.send_error(msg["id"], "not_found", "Node does not exist")
        return
    runtime.set_maintenance(msg["enabled"], node_id, msg.get("duration_seconds"))
    connection.send_result(msg["id"], runtime.get_snapshot())


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_switched_off",
    vol.Required("node_id"): vol.All(str, _uuid),
    vol.Required("enabled"): bool,
})
@websocket_api.require_admin
@callback
def set_switched_off(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Declare one equipment switched off on purpose until it answers again, or withdraw it."""
    if not (entry := _entry(hass, connection, msg)):
        return
    if entry.state is not ConfigEntryState.LOADED:
        connection.send_error(msg["id"], "not_loaded", "Network Center is not loaded")
        return
    runtime = entry.runtime_data
    node_id = UUID(msg["node_id"])
    if node_id not in runtime.topology.nodes:
        _LOGGER.debug("Intentional power off rejected: node is absent from the current graph")
        connection.send_error(msg["id"], "not_found", "Node does not exist")
        return
    runtime.set_switched_off(node_id, msg["enabled"])
    connection.send_result(msg["id"], runtime.get_snapshot())


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/place_clients",
    vol.Required("target"): vol.All(str, _uuid),
    vol.Required("mode"): vol.In(("network", "wifi", "wired")),
    vol.Exclusive("node", "input"): vol.All(str, _uuid),
    vol.Exclusive("text", "input"): vol.All(str, vol.Length(min=1, max=32768)),
    vol.Optional("selected"): vol.All([vol.All(str, _uuid)], vol.Length(min=1, max=1000), vol.Unique()),
    vol.Optional("confirmation"): vol.Match(r"^[0-9a-f]{64}$"),
})
@websocket_api.require_admin
@callback
def place_clients(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Attach discovered Wi-Fi clients under the selected access point or router."""
    if not (entry := _entry(hass, connection, msg)):
        return
    current = configuration(entry.data)
    records = {n["node_id"]: n for n in current["nodes"]}
    target = records.get(msg["target"])
    if not target or not ("node" in msg or "text" in msg):
        connection.send_error(msg["id"], "invalid_placement", "Select an existing destination and source")
        return
    if "text" in msg and len(msg["text"].splitlines()) > 1000:
        connection.send_error(msg["id"], "invalid_placement", "Client list exceeds 1000 lines")
        return
    rows = placement_rows(hass, msg, records)
    candidates = placement_candidates(rows, records, target, msg["mode"], entry.runtime_data.topology)
    token = fingerprint(current, [msg["target"], msg["mode"], rows], "placement")
    if "confirmation" not in msg:
        _LOGGER.debug("Prepared placement preview: rows=%d, eligible=%d", len(rows), len(candidates))
        connection.send_result(msg["id"], {"rows": rows, "confirmation": token})
        return
    if token != msg["confirmation"]:
        _LOGGER.debug("Rejected outdated placement preview")
        connection.send_error(msg["id"], "revision_conflict", "Preview again")
        return
    selected = msg.get("selected", [])
    if not selected or not set(selected) <= candidates.keys():
        connection.send_error(msg["id"], "invalid_placement", "Select eligible rows")
        return
    records.update({key: candidates[key] for key in selected})
    try:
        topology = parse_nodes(records.values())
    except ValueError:
        connection.send_error(msg["id"], "invalid_placement", "Invalid resulting topology")
        return
    # No await between reading, validating and replacing the config entry.
    previous = {node["node_id"]: node for node in current["nodes"]}
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": list(records.values())})
    entry.runtime_data.update_topology(topology, entry.runtime_data.observer_id)
    for uid in selected:
        record_change(hass, entry.entry_id, "equipment_moved", key=uid, name=records[uid]["name"], sources=["panel"], node=uid,
                      before=previous.get(previous[uid].get("parent_id") or "", {}).get("name"), after=target["name"])
    _LOGGER.info("Applied client placement: mode=%s, count=%d", msg["mode"], len(selected))
    connection.send_result(msg["id"], {"applied": len(selected)})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/delivery_status",
})
@websocket_api.require_admin
@websocket_api.async_response
async def delivery_status(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """The outcome of the last external notification, shown under the alert rules."""
    if not _entry(hass, connection, msg):
        return
    connection.send_result(msg["id"], {"last": await last_delivery(hass)})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/test_notification",
    vol.Required("entity_id"): vol.Match(r"^notify\.[a-z0-9_]+$"),
    vol.Required("message"): vol.All(str, vol.Length(min=1, max=200)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def test_notification(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Send one test message to a notify entity, with the same bound as every alert."""
    if not _entry(hass, connection, msg):
        return
    if hass.states.get(msg["entity_id"]) is None:
        connection.send_error(msg["id"], "not_found", "Unknown notification entity")
        return
    delivered = await send_message(hass, [msg["entity_id"]], msg["message"], "test")
    _LOGGER.info("Test notification sent: delivered=%s", delivered)
    connection.send_result(msg["id"], {"delivered": delivered, "last": await last_delivery(hass)})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/update_nodes",
    vol.Required("node_ids"): vol.All([vol.All(str, _uuid)], vol.Length(min=1, max=1000), vol.Unique()),
    vol.Optional("parent_id"): vol.Any(None, vol.All(str, _uuid)),
    vol.Optional("link"): vol.In(("wired", "wifi", "mesh", "unknown")),
    vol.Optional("tracking"): vol.In(("supervise", "observe", "ignore")),
    vol.Optional("access_point_unknown"): bool,
    vol.Optional("name"): vol.All(str, vol.Length(min=1, max=120)),
    vol.Optional("unmanaged"): bool,
    vol.Optional("ip_assignment"): vol.In(("dynamic", "reserved", "static")),
})
@websocket_api.require_admin
@callback
def update_nodes(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Move several equipment under one parent, or change their tracking, in one write.

    The Administration equipment table sends the selected records; the placement dialog
    also uses it to stop or resume asking for the access point of clients that no source
    names (`access_point_unknown`), one record takes the host name its sources report as
    its name (`name`), the To do section declares switches without a network address
    (`unmanaged`), and the address plan declares how addresses are assigned (`ip_assignment`).
    Ignoring a record that
    other records hang from, or that is the observer, is refused as `in_use`; a move that
    would create a loop is refused as `invalid_topology`. Nothing is written on refusal.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    if not (CHANGE_FIELDS & msg.keys()) or ("name" in msg and len(msg["node_ids"]) != 1):
        connection.send_error(msg["id"], "invalid_format", "Choose a change")
        return
    current = configuration(entry.data)
    records = {node["node_id"]: node for node in current["nodes"]}
    selected = msg["node_ids"]
    parent = msg.get("parent_id")
    if any(uid not in records for uid in selected) or (parent is not None and parent not in records):
        _LOGGER.debug("Equipment update rejected: a record is absent from the current graph")
        connection.send_error(msg["id"], "not_found", "Node does not exist")
        return
    if parent in selected:
        connection.send_error(msg["id"], "invalid_topology", "A record cannot be its own parent")
        return
    tracking = msg.get("tracking")
    if tracking == "ignore" and still_referenced(current.get("observer_node_id"), records, selected):
        _LOGGER.debug("Equipment update rejected: an ignored record is still referenced")
        connection.send_error(msg["id"], "in_use", "Other records depend on a selected record")
        return
    change = {key: msg[key] for key in CHANGE_FIELDS & msg.keys()}
    try:
        for uid in selected:
            records[uid] = NODE(edited_record(records[uid], change))
        topology = parse_nodes(records.values())
    except (ValueError, vol.Invalid):
        _LOGGER.debug("Equipment update rejected: the resulting graph is invalid")
        connection.send_error(msg["id"], "invalid_topology", "The change would make the topology invalid")
        return
    before = {node["node_id"]: node for node in current["nodes"]}
    # No await between reading, validating and replacing the config entry.
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": list(records.values())})
    entry.runtime_data.update_topology(topology, entry.runtime_data.observer_id)
    for uid in selected:
        old, new = before[uid], records[uid]
        if old.get("parent_id") != new.get("parent_id") or old.get("link") != new.get("link"):
            record_change(hass, entry.entry_id, "equipment_moved", key=uid, name=new["name"], sources=["panel"], node=uid,
                          before=before.get(old.get("parent_id") or "", {}).get("name"),
                          after=before.get(new.get("parent_id") or "", {}).get("name"))
        if tracking is not None and tracking_of(old) != tracking:
            record_change(hass, entry.entry_id, "tracking_changed", key=uid, name=new["name"], sources=["panel"], node=uid,
                          before=tracking_of(old), after=tracking)
    _LOGGER.info("Updated equipment from Administration: count=%d, moved=%s, link=%s, tracking=%s, "
                 "access_point_unknown=%s", len(selected), "parent_id" in msg, msg.get("link", "unchanged"),
                 tracking or "unchanged", msg.get("access_point_unknown", "unchanged"))
    connection.send_result(msg["id"], {"updated": len(selected)})


@websocket_api.websocket_command({vol.Required("type"): "ha_network_center/wifi_sources",
                                 vol.Optional("enable"): vol.All([str], vol.Length(max=256))})
@websocket_api.require_admin
@callback
def wifi_sources(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """List the Wi-Fi entities the review can use and enable those the user selected."""
    if not (entry := _entry(hass, connection, msg)):
        return
    registry = er.async_get(hass)
    nodes = entry.runtime_data.topology.nodes.values()
    rows = inventory(registry, entry.runtime_data.source_states, nodes, entry.options.get(DISABLED_SOURCES, ()))
    requested = set(msg.get("enable", ()))
    eligible = {row["entity"] for row in rows if row["disabled"] in {"user", "integration"}}
    enabled = []
    for entity in sorted(requested & eligible):
        registry.async_update_entity(entity, disabled_by=None)
        enabled.append(entity)
    if requested:
        _LOGGER.info("Wi-Fi source activation: requested=%d, enabled=%d", len(requested), len(enabled))
        rows = inventory(registry, entry.runtime_data.source_states, nodes, entry.options.get(DISABLED_SOURCES, ()))
    connection.send_result(msg["id"], {"rows": rows, "enabled": enabled, "skipped": sorted(requested-set(enabled))})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/network_sources",
    vol.Optional("change"): {vol.Required("key"): str, vol.Required("enabled"): bool},
})
@websocket_api.require_admin
@callback
def manage_sources(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Read or patch one source without changing the HA integration that provides it."""
    if not (entry := _entry(hass, connection, msg)):
        return
    rows = source_catalog(hass, entry)
    disabled = set(entry.options.get(DISABLED_SOURCES, ()))
    if change := msg.get("change"):
        key = change["key"]
        if key not in {row["key"] for row in rows}:
            connection.send_error(msg["id"], "unknown_source", "Unknown network source")
            return
        if change["enabled"]:
            disabled.discard(key)
        else:
            disabled.add(key)
        hass.config_entries.async_update_entry(entry, options={**entry.options, DISABLED_SOURCES: sorted(disabled)})
        _LOGGER.info("Updated network source policy: enabled=%s, disabled_count=%d", change["enabled"], len(disabled))
    connection.send_result(msg["id"], [{**row, "enabled": row["key"] not in disabled} for row in rows])


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/merge_equipment",
    vol.Required("keep"): vol.All(str, _uuid), vol.Required("remove"): vol.All(str, _uuid),
    vol.Optional("choices", default=dict): {str: vol.In(("primary", "secondary"))},
    vol.Optional("confirmation"): str,
})
@websocket_api.require_admin
@callback
def merge_equipment(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Preview and commit exactly the reviewed transition in a single event-loop turn."""
    if not (entry := _entry(hass, connection, msg)):
        return
    keep, remove = msg["keep"], msg["remove"]
    runtime = entry.runtime_data
    entry_nodes_before = list(entry.data.get("nodes", ()))
    try:
        if runtime.import_lock.locked():
            raise ValueError("inventory_changed")
        plan, document, options = merge_plan(entry.data, entry.options, keep, remove, msg["choices"])
        registry = er.async_get(hass)
        prefix = node_identifier(entry.entry_id, remove) + "_"
        plan["retired_entities"] = sorted(e.entity_id for e in er.async_entries_for_config_entry(registry, entry.entry_id)
                                          if e.platform == DOMAIN and e.unique_id.startswith(prefix))
        plan["token"] = fingerprint(plan["token"], plan["retired_entities"], "registry")
        if "confirmation" in msg:
            if not plan["ready"] or msg["confirmation"] != plan["token"]:
                raise ValueError("inventory_changed")
            topology = parse_nodes(document["nodes"])
            observer = UUID(document["observer_node_id"]) if document["observer_node_id"] else None
            hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": document["nodes"],
                                                   "observer_node_id": document["observer_node_id"]}, options=options)
            runtime.update_topology(topology, observer)
            survivor: dict[str, Any] = next((node for node in document["nodes"] if node["node_id"] == keep), {})
            removed: dict[str, Any] = next((node for node in entry_nodes_before if node["node_id"] == remove), {})
            record_change(hass, entry.entry_id, "equipment_merged", key=keep, name=survivor.get("name", ""), sources=["panel"],
                          node=keep, before=removed.get("name"))
            _LOGGER.info("Merged topology equipment: redirected=%d", len(plan["moved"]))
        else:
            _LOGGER.debug("Previewed equipment merge: conflicts=%d", len(plan["conflicts"]))
    except (ValueError, vol.Invalid) as err:
        code = "inventory_changed" if str(err) == "inventory_changed" else "invalid_association"
        _LOGGER.warning("Equipment merge rejected: reason=%s", code)
        connection.send_error(msg["id"], code, "Review the equipment and its connections")
        return
    connection.send_result(msg["id"], plan)


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/network_inventory",
    vol.Optional("scan", default=False): bool,
    vol.Optional("include_optional", default=False): bool,
    vol.Optional("decision"): vol.Any({
        vol.Required("key"): str, vol.Required("owner"): str, vol.Required("token"): str,
        vol.Required("report_action"): vol.In(("confirm", "reject", "clear", "attach")),
    }, {
        vol.Required("key"): str, vol.Required("token"): str,
        vol.Required("policy"): vol.In(("supervise", "observe", "ignore")),
        vol.Optional("target"): str,
        vol.Required("publish"): vol.All([vol.In(("presence", "access_point", "band"))], vol.Unique()),
    }),
})
@websocket_api.require_admin
@websocket_api.async_response
async def network_inventory(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Review candidates or atomically apply one explicit inventory decision."""
    if not (entry := _entry(hass, connection, msg)):
        return
    monitor = entry.runtime_data.inventory_monitor
    scanned = await monitor.scan() if msg["scan"] and not msg.get("decision") else None
    neighbors = None if scanned or "arp" in entry.options.get(DISABLED_SOURCES, ()) else await hass.async_add_executor_job(partial(
        arp_neighbors, include_virtual=entry.options.get(VIRTUAL_NEIGHBORS, False)))
    if entry.state is not ConfigEntryState.LOADED:
        connection.send_error(msg["id"], "not_loaded", "Network Center is not loaded")
        return
    runtime = entry.runtime_data
    if change := msg.get("decision"):
        if runtime.import_lock.locked():
            connection.send_error(msg["id"], "inventory_changed", "Inventory changed")
            return
        try:
            records, options = inventory_decision(hass, entry, change, neighbors)
            topology = parse_nodes(records)
        except (ValueError, vol.Invalid) as err:
            reason = str(err)
            if reason not in ("inventory_changed", "invalid_association", "inventory_in_use", "existing_tracker"):
                reason = "invalid_topology"
            _LOGGER.warning("Inventory decision rejected: reason=%s", reason)
            connection.send_error(msg["id"], reason, "Review the inventory before applying changes")
            return
        prior_review = entry.options.get(REPORT_REVIEWS, {}).get(change["key"])
        prior_records = {node["node_id"]: node for node in entry.data.get("nodes", ())}
        hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": records}, options=options)
        if "report_action" in change:
            if prior_review != options.get(REPORT_REVIEWS, {}).get(change["key"]):
                owner = next(row for row in records if row["node_id"] == change["owner"])
                subject = dr.async_get(hass).async_get(change["key"])
                kind = {"confirm": "review_confirmed", "attach":"review_confirmed", "reject": "review_rejected", "clear": "review_cleared"}[change["report_action"]]
                record_change(hass, entry.entry_id, kind, key=change["owner"], node=change["owner"],
                              name=owner["name"], device=owner.get("device_id"), sources=["manual"],
                              after=(subject.name_by_user or subject.name) if subject else None)
            _LOGGER.info("Applied network inventory report decision: action=%s", change["report_action"])
        else:
            runtime.update_topology(topology, runtime.observer_id)
            # A record created from the inventory is an addition; one already there changes its tracking.
            for record in records:
                prior = prior_records.get(record["node_id"])
                if prior is None:
                    record_change(hass, entry.entry_id, "equipment_added", key=record["node_id"], name=record["name"],
                                  sources=["panel"], node=record["node_id"])
                elif tracking_of(prior) != tracking_of(record):
                    record_change(hass, entry.entry_id, "tracking_changed", key=record["node_id"], name=record["name"],
                                  sources=["panel"], node=record["node_id"], before=tracking_of(prior), after=tracking_of(record))
            _LOGGER.info("Applied network inventory decision: policy=%s, optional_entities=%d",
                         change["policy"], len(change["publish"]))
    result = presentation(scanned or inventory_preview(hass, entry, neighbors), msg["include_optional"])
    await add_vendors(result["rows"], entry.options.get(DISABLED_SOURCES, ()))
    result["scan_status"] = monitor.status()
    result["aliases"] = entry.options.get(MERGED_NODES, {})
    _LOGGER.debug("Network inventory reviewed: rows=%d", len(result["rows"]))
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/diagnose", vol.Required("node_id"): vol.All(str, _uuid),
})
@websocket_api.require_admin
@websocket_api.async_response
async def diagnose_equipment(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    from .on_demand import diagnose

    if not (entry := _entry(hass, connection, msg)):
        return
    runtime = entry.runtime_data
    nodes = {n["node_id"]: n for n in runtime.snapshot.get("nodes", [])}
    if not (node := nodes.get(msg["node_id"])):
        connection.send_error(msg["id"], "unknown_node", "Unknown equipment")
        return
    if runtime.diagnostic_lock.locked():
        connection.send_error(msg["id"], "busy", "Diagnostic in progress")
        return
    async with runtime.diagnostic_lock:
        checks = await diagnose(node, nodes, "ping" not in entry.options.get(DISABLED_SOURCES, ()))
    connection.send_result(msg["id"], {"checks": checks})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/inventory_identity", vol.Required("key"): str,
    vol.Optional("profile"): {vol.Optional(field): vol.All(str, vol.Length(max=PROFILE_MAX_LENGTH))
                              for field in PROFILE_FIELDS},
    vol.Optional("expected"): {str: str},
})
@websocket_api.require_admin
@websocket_api.async_response
async def inventory_identity(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    if not (entry := _entry(hass, connection, msg)):
        return
    disabled = entry.options.get(DISABLED_SOURCES, ())
    neighbors = () if "arp" in disabled else await hass.async_add_executor_job(partial(
        arp_neighbors, include_virtual=entry.options.get(VIRTUAL_NEIGHBORS, False)))
    rows = presentation(inventory_preview(hass, entry, neighbors), True)["rows"]
    row = next((r for r in rows if r["key"] == msg["key"]), None)
    if not row:
        connection.send_error(msg["id"], "not_found", "Inventory changed")
        return
    reports = confirmed_reports(row)
    nodes = {n["node_id"]: n for n in entry.runtime_data.snapshot.get("nodes", [])}
    node = nodes.get(row["node"], {})
    router, ap = attachment(node, nodes)
    ip = unique_address(row, reports, node, nodes, rows)
    router = router or reported_network(subnet_rules(entry.data.get("nodes", [])), [ip] if ip else [])
    runtime = entry.runtime_data
    configuration = entry.data
    info = await describe_network_identity(hass, {m for r in reports for m in r["macs"]}, ip, disabled, detailed=True)
    facts = identity_facts(reports, info)
    if entry.state is not ConfigEntryState.LOADED:
        connection.send_error(msg["id"], "not_loaded", "Inventory changed")
        return
    if (entry.runtime_data is not runtime or entry.data is not configuration
            or entry.options.get(DISABLED_SOURCES, ()) != disabled
            or next((r for r in presentation(inventory_preview(hass, entry, neighbors), True)["rows"]
                     if r["key"] == msg["key"]), None) != row):
        connection.send_error(msg["id"], "stale", "Refresh identity")
        return
    profiles = entry.options.get("identity_profiles", {})
    profile = profiles.get(row["key"], {})
    if "profile" in msg:
        if msg.get("expected") != profile:
            connection.send_error(msg["id"], "stale", "Refresh identity")
            return
        profiles, profile = updated_profiles(profiles, row["key"], msg["profile"])
        hass.config_entries.async_update_entry(entry, options={**entry.options, "identity_profiles": profiles})
        _LOGGER.info("Updated assisted identification: fields=%d", len(profile))
    connection.send_result(msg["id"], {"candidates": identify(facts), "profile": profile, "facts": facts, "read_at": dt_util.utcnow().isoformat(),
        "router": nodes.get(router, {}).get("name"), "ap": nodes.get(ap, {}).get("name"),
        "band": node.get("wifi_band_ghz"), "link": node.get("link"), "observations": observation_times(reports)})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/inventory_report",
    vol.Optional("start"): vol.Match(r"^\d{4}-\d{2}-\d{2}$"),
    vol.Optional("end"): vol.Match(r"^\d{4}-\d{2}-\d{2}$"),
    vol.Optional("review"): {vol.Required("id"): vol.Match(r"^[0-9a-f]{64}$"), vol.Required("recognized"): bool},
})
@websocket_api.require_admin
@websocket_api.async_response
async def inventory_report(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    if entry := _entry(hass, connection, msg):
        try:
            result = await entry.runtime_data.inventory_monitor.report(msg.get("start"), msg.get("end"), msg.get("review"))
        except ValueError:
            connection.send_error(msg["id"], "stale", "Refresh inventory observations")
            return
        from .infrastructure import host_network
        disabled = entry.options.get(DISABLED_SOURCES, ())
        if result["current"]:
            current = await host_network() if "network_manager" not in disabled else {}
            if "dhcp" in disabled:
                current.pop("dhcp_server", None)
            result["live_host"] = current
        connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/network_quality",
    vol.Required("days"): vol.In((1, 7, 30)),
    vol.Optional("node_id"): vol.All(str, _uuid),
})
@websocket_api.require_admin
@websocket_api.async_response
async def network_quality(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Read a bounded period from Recorder without performing network probes."""
    from datetime import timedelta

    from homeassistant.components.recorder import get_instance

    from .network_quality import read_quality

    if not (entry := _entry(hass, connection, msg)):
        return
    if "recorder" not in hass.config.components:
        connection.send_error(msg["id"], "unavailable", "Recorder unavailable")
        return
    registry = er.async_get(hass)
    sources = {}
    if key := msg.get("node_id"):
        if UUID(key) not in entry.runtime_data.topology.nodes:
            connection.send_error(msg["id"], "unknown_node", "Unknown equipment")
            return
        entity = registry.async_get_entity_id("sensor", DOMAIN, f"{node_identifier(entry.entry_id, UUID(key))}_status")
        if entity:
            sources["device"] = entity
    for role, suffix in (("lan", "status"), ("wan", "wan")):
        if entity := registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{suffix}"):
            sources[role] = entity
    # Measurements are read without their attributes: their unit is the one they declare now.
    units: dict[str, str | None] = {}
    for role in ("latency", "upload", "download"):
        entity = entry.runtime_data.wan_settings.get(f"wan_{role}_entity")
        if entity and (current := entry.runtime_data.source_states.get(entity)) is not None:
            sources[role] = entity
            units[role] = current.attributes.get("unit_of_measurement")
    end = dt_util.utcnow()
    runtime = entry.runtime_data
    key = (msg["days"], tuple(sorted(sources.items())))
    # A report read in the last few minutes is answered again: the past it describes is
    # fixed, and the period still running moves by minutes only.
    if (cached := runtime.quality_cache.get(key)) and monotonic() - cached[0] < QUALITY_CACHE_SECONDS:
        _LOGGER.debug("Network quality answered from the recent read: days=%d", msg["days"])
        connection.send_result(msg["id"], cached[1])
        return
    if key not in runtime.quality_reads:
        future = get_instance(hass).async_add_executor_job(
            read_quality, hass, sources, end - timedelta(days=msg["days"]), end, msg["days"], units, dict(runtime.thresholds))
        runtime.quality_reads[key] = future
        future.add_done_callback(lambda _: runtime.quality_reads.pop(key, None))
    started = monotonic()
    try:
        result = await shield(runtime.quality_reads[key])
    except Exception as err:  # noqa: BLE001 - a failed Recorder read must reach the panel as an error
        # The error type only: a database message can quote recorded states.
        _LOGGER.warning("Network quality could not be read: days=%d, error=%s", msg["days"], type(err).__name__)
        connection.send_error(msg["id"], "unavailable", "Recorder read failed")
        return
    now = monotonic()
    # Reports past their few minutes are dropped: the cache holds what can still be answered.
    for stale in [item for item, (read_at, _) in runtime.quality_cache.items() if now - read_at >= QUALITY_CACHE_SECONDS]:
        del runtime.quality_cache[stale]
    runtime.quality_cache[key] = (now, result)
    _LOGGER.debug("Read network quality: days=%d, sources=%d, hourly_metrics=%d, duration_ms=%d",
                  msg["days"], len(sources), len(result.get("hourly_metrics", ())), (monotonic() - started) * 1000)
    connection.send_result(msg["id"], result)


# Past Journal days kept assembled, newest last.
JOURNAL_CACHE_DAYS = 40
# How long a network quality report, or a Journal view that includes the present, is answered
# again without reading Recorder: reopening a tab stays immediate, and the present moves little.
QUALITY_CACHE_SECONDS = 300
RECENT_JOURNAL_SECONDS = 30


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/journal_day",
    vol.Optional("date"): vol.Match(r"^\d{4}-\d{2}-\d{2}$"),
    vol.Optional("node_id"): vol.All(str, _uuid),
})
@websocket_api.require_admin
@websocket_api.async_response
async def journal_day(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Assemble one Journal day, or the last 24 hours of one equipment, from what is recorded.

    A date reads that local calendar day; without one, the 24 hours before now. A past day
    no longer changes and is kept assembled; identical requests share one Recorder read.
    """
    from datetime import timedelta

    from homeassistant.components.recorder import get_instance

    from .journal_day import assemble_day, day_bounds, read_history
    from .journal_sources import journal_entities, journal_inputs

    if not (entry := _entry(hass, connection, msg)):
        return
    if "recorder" not in hass.config.components:
        connection.send_error(msg["id"], "unavailable", "Recorder unavailable")
        return
    runtime = entry.runtime_data
    node = msg.get("node_id")
    if node is not None and UUID(node) not in runtime.topology.nodes:
        connection.send_error(msg["id"], "unknown_node", "Unknown equipment")
        return
    now = dt_util.utcnow()
    if "date" in msg:
        try:
            start, end = day_bounds(msg["date"], dt_util.get_time_zone(hass.config.time_zone))
        except ValueError:
            connection.send_error(msg["id"], "invalid_format", "Unknown date")
            return
    else:
        start, end = now - timedelta(hours=24), now
    key = (msg.get("date") or "last_24_hours", node)
    past = end <= now - timedelta(minutes=1)
    if past and key in runtime.journal_days:
        connection.send_result(msg["id"], runtime.journal_days[key])
        return
    if not past and (recent := runtime.journal_recent.get(key)) and monotonic() - recent[0] < RECENT_JOURNAL_SECONDS:
        connection.send_result(msg["id"], recent[1])
        return
    chosen = [UUID(node)] if node is not None else list(runtime.topology.nodes)
    entities = journal_entities(er.async_get(hass), entry.entry_id, chosen)
    if key not in runtime.journal_reads:
        future = get_instance(hass).async_add_executor_job(read_history, hass, entities.all(), start, min(end, now))
        runtime.journal_reads[key] = future
        future.add_done_callback(lambda _: runtime.journal_reads.pop(key, None))
    started = monotonic()
    try:
        history = await shield(runtime.journal_reads[key])
    except Exception as err:  # noqa: BLE001 - a failed Recorder read must reach the panel as an error
        _LOGGER.warning("Journal day could not be read: error=%s", type(err).__name__)
        connection.send_error(msg["id"], "unavailable", "Recorder read failed")
        return
    inputs = journal_inputs(runtime, start.timestamp(), end.timestamp(), history, entities, node, now.timestamp())
    result = assemble_day(inputs)
    retention = now - timedelta(days=get_instance(hass).keep_days)
    result.update(date=msg.get("date"), partial=start < retention, retention_start=retention.timestamp())
    _LOGGER.debug("Assembled a Journal day: scope=%s, entries=%d, routine=%d, past=%s, duration_ms=%d",
                  "equipment" if node else "network", len(result["entries"]), result["counts"]["routine"], past,
                  (monotonic() - started) * 1000)
    if past:
        runtime.journal_days[key] = result
        while len(runtime.journal_days) > JOURNAL_CACHE_DAYS:
            runtime.journal_days.pop(next(iter(runtime.journal_days)))
    else:
        # Views of the present expire quickly: drop the expired ones while adding this one.
        moment = monotonic()
        runtime.journal_recent = {view: entry for view, entry in runtime.journal_recent.items()
                                  if moment - entry[0] < RECENT_JOURNAL_SECONDS}
        runtime.journal_recent[key] = (moment, result)
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({vol.Required("type"): "ha_network_center/alert_rules"})
@websocket_api.require_admin
@callback
def list_alert_rules(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """List the stored alert rules in the order they apply, with current scope names."""
    from homeassistant.helpers import area_registry as ar
    from homeassistant.helpers import label_registry as lr

    from .alert_rules import describe_rules

    if not (entry := _entry(hass, connection, msg)):
        return
    names = {}
    for node in entry.data.get("nodes", ()):
        names["device:" + node["node_id"]] = node["name"]
        names["network:" + node["node_id"]] = node["name"]
    for area in ar.async_get(hass).async_list_areas():
        names["area:" + area.id] = area.name
    for label in lr.async_get(hass).async_list_labels():
        names["label:" + label.label_id] = label.name
    rules = describe_rules(entry.options.get("alert_rules", {}), names)
    _LOGGER.debug("Listed alert rules: count=%d", len(rules))
    connection.send_result(msg["id"], {"rules": rules})


@callback
def _serves(entry: ConfigEntry, runtime: Runtime) -> bool:
    """Whether the entry is still served by this runtime (a reload replaces it)."""
    return getattr(entry, "runtime_data", None) is runtime


def register(hass: HomeAssistant) -> None:
    """Register every Network Center WebSocket command with Home Assistant."""
    from .equipment_commands import (
        acknowledge_address_changes, link_history, remove_ignored, set_address_alert, set_address_ranges, set_switch_ports,
        set_wifi_radios,
    )

    for command in (
        set_wifi_radios, remove_ignored, set_address_alert, acknowledge_address_changes, set_switch_ports,
        set_address_ranges, link_history,
        get_topology, subscribe_topology, replace_nodes, get_incidents, get_node, get_candidates,
        export_topology, import_topology, set_maintenance, set_switched_off, set_display, set_supervision, read_thresholds, set_thresholds, refuse_wifi_proposal, retention_preview, update_network_control, set_discovery_setting, open_equipment_options, wifi_sources, place_clients, update_nodes, delivery_status, test_notification, journal_day, network_inventory, merge_equipment, manage_sources, inventory_report, inventory_identity, network_quality, diagnose_equipment, list_alert_rules,
    ):
        websocket_api.async_register_command(hass, command)
