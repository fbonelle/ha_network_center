"""Admin-only access to the topology snapshot and validated graph replacement."""

from __future__ import annotations

import functools
import logging
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID

import probatio as vol
from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from ..addresses.probe_runner import announced_names
from ..const import (
    DOMAIN,
    PANEL_STEPS,
    SCHEMA_VERSION,
)
from ..inventory.discovery import EXCLUDED_DEVICES, candidates
from ..inventory.known_devices import former_addresses
from ..inventory.placement import placement_candidates, placement_rows
from ..inventory.source_repairs import READER_LANGUAGE, REPAIR_TARGET
from ..model.alert_rules import DEFAULT_SCOPE
from ..model.attachment import named_or_heard
from ..model.command_payloads import UpdateNodes
from ..model.document import NODE, _uuid, configuration, fingerprint
from ..model.equipment_edits import CHANGE_FIELDS, edited_record, still_referenced
from ..model.equipment_edits import tracking as tracking_of
from ..model.models import node_identifier
from ..model.topology import parse_nodes
from ..runtime.maintenance_state import MAX_MAINTENANCE_SECONDS
from ..runtime.setting_changes import setting_origin
from ..sources.network_info import network_info
from ..sources.provider_settings import DISABLED_SOURCES
from ..storage.incident_journal import encode
from ..storage.journal import record_change
from .undo import undoable

if TYPE_CHECKING:
    from homeassistant.components.websocket_api import ActiveConnection
    from homeassistant.config_entries import ConfigEntry, ConfigFlowContext
    from homeassistant.core import HomeAssistant

    from ..model.models import Node
    from ..runtime.coordinator import Runtime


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
    # The browser applies the fields a delta removes from a row (``node_removed``); without
    # it, such a revision is sent whole, as browsers that predate it expect.
    vol.Optional("removals", default=False): bool,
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
        event: dict[str, Any]
        if (msg["incremental"] and delta is not None and delta["base_revision"] == revision
                and (msg["removals"] or "node_removed" not in delta)):
            event = delta
        else:
            event = runtime.get_snapshot()
        connection.send_event(msg["id"], event)
        revision = runtime.revision

    runtime.listeners.add(send_snapshot)
    _LOGGER.debug("Subscribed to network updates at revision %d", runtime.revision)

    @callback
    def unsubscribe() -> None:
        """Stop sending updates when the browser ends the subscription."""
        runtime.listeners.discard(send_snapshot)
        runtime.subscription_closers.discard(close)
        _LOGGER.debug("Unsubscribed from network updates")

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
        extra["network_info"] = await network_info(hass, topology, node, entry.options.get(DISABLED_SOURCES, ()),
                                                   elsewhere=runtime.agent_watch.elsewhere(node.mac_addresses) is not None)
        if (entry.state is not ConfigEntryState.LOADED or entry.runtime_data is not runtime
                or runtime.topology is not topology):
            connection.send_error(msg["id"], "stale", "The network changed while loading details")
            return
    state = runtime.health[node_id]
    summary = next(node for node in runtime.snapshot["nodes"] if node["node_id"] == msg["node_id"])
    hops = {}
    seen = {node_id}
    current = summary
    indexed = {row["node_id"]: row for row in runtime.snapshot["nodes"]}
    while parent := named_or_heard(current) or current.get("parent_id") or current.get("network_router_id"):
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
            # The addresses of the equipment nothing has seen for thirty days while another one was.
            "former_macs": former_addresses(node.mac_addresses, _address_state(runtime, msg["node_id"]).get("mac_seen", {}),
                                            dt_util.utcnow().timestamp()),
            # The names the device announces to the identification probes, each with its probe and its times.
            "announced_names": announced_names(runtime.address_monitor.probes.results_for(node.mac_addresses))
            if runtime.address_monitor else [],
            "diagnostic_sources": _diagnostic_sources(hass, runtime, node),
            "hop_times": hops,
            # The delay in force: the record's own, a rule's, or the one of the important equipment.
            "absence_alert_minutes": runtime.covered[node_id][0] if node_id in runtime.covered else 0,
            "alert_scope": (runtime.scope_name(scope) if not node.individual_delay and (scope := runtime.rule_scopes.get(node_id))
                            and scope != DEFAULT_SCOPE else None),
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


def _address_state(runtime: Any, node_id: str) -> dict[str, Any]:
    """What the address readings keep of an equipment."""
    state: dict[str, Any] = runtime.address_monitor.nodes.get(node_id, {}) if runtime.address_monitor else {}
    return state


def _address_time(runtime: Any, node_id: str, ip: str | None) -> float | None:
    """The last time a source gave the address an equipment carries."""
    seen = _address_state(runtime, node_id)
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
    vol.Required("type"): "ha_network_center/open_equipment_options",
    vol.Required("target"): vol.Any("wan", "observer", "alert_rules", vol.In(PANEL_STEPS), vol.All(str, _uuid)),
    # What the form says of the present is written in this language; without it, in that of Home Assistant.
    vol.Optional("language"): vol.All(str, vol.Match(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8}){0,2}$")),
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
    context = cast("ConfigFlowContext", {REPAIR_TARGET: target, **({READER_LANGUAGE: msg["language"]} if "language" in msg else {})})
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
    vol.Required("type"): "ha_network_center/set_maintenance",
    vol.Required("enabled"): bool,
    # ``node_id`` names a single equipment, as a browser that runs the bundle of an earlier version does.
    vol.Exclusive("node_id", "scope"): vol.All(str, _uuid),
    vol.Exclusive("node_ids", "scope"): vol.All([vol.All(str, _uuid)], vol.Length(min=1, max=1000), vol.Unique()),
    vol.Exclusive("duration_seconds", "end"): vol.All(int, vol.Range(min=1, max=MAX_MAINTENANCE_SECONDS)),
    vol.Exclusive("extend_seconds", "end"): vol.All(int, vol.Range(min=1, max=MAX_MAINTENANCE_SECONDS)),
})
@websocket_api.require_admin
@callback
def set_maintenance(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Start, extend or end the maintenance of the whole network or of the equipment named, all of them or none.

    The answer is the snapshot, with the token ``undo_maintenance`` takes to give everything back as it stood.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    if entry.state is not ConfigEntryState.LOADED:
        connection.send_error(msg["id"], "not_loaded", "Network Center is not loaded")
        return
    runtime = entry.runtime_data
    named = [UUID(value) for value in msg.get("node_ids", [msg["node_id"]] if "node_id" in msg else [])]
    if absent := sum(node_id not in runtime.topology.nodes for node_id in named):
        _LOGGER.debug("Maintenance update rejected: selected=%d, absent from the current graph=%d", len(named), absent)
        connection.send_error(msg["id"], "not_found", "Node does not exist")
        return
    change = runtime.set_maintenance(msg["enabled"], *named, duration=msg.get("duration_seconds"), extend=msg.get("extend_seconds"))
    connection.send_result(msg["id"], {**runtime.get_snapshot(), "undo": undoable(runtime.maintenance_answers, change)})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/undo_maintenance",
    vol.Required("token"): vol.Match(r"^[0-9a-f]{32}$"),
})
@websocket_api.require_admin
@callback
def undo_maintenance(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Give each maintenance back as it stood before the change the token names.

    A change that is no longer kept is ``not_found``; one of which a maintenance changed since,
    or ended, is ``settings_changed`` and writes nothing.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    runtime = entry.runtime_data
    if (change := runtime.maintenance_answers.get(msg["token"])) is None:
        connection.send_error(msg["id"], "not_found", "Nothing to undo")
        return
    if not runtime.undo_maintenance(change):
        connection.send_error(msg["id"], "settings_changed", "The maintenance changed meanwhile")
        return
    del runtime.maintenance_answers[msg["token"]]
    connection.send_result(msg["id"], {})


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
    vol.Required("type"): "ha_network_center/match_clients",
    vol.Required("text"): vol.All(str, vol.Length(min=1, max=32768)),
})
@websocket_api.require_admin
@callback
def match_pasted_clients(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Tell which configured record each line of a pasted list names, and place nothing.

    The placement window reads a pasted list once, before any destination is chosen: each
    line names one record (``matched``), a record another line named already (``duplicate``),
    several records (``ambiguous``) or none (``unknown``). Each device is then placed like
    any other, with a preview of its own.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    if len(msg["text"].splitlines()) > 1000:
        connection.send_error(msg["id"], "invalid_placement", "Client list exceeds 1000 lines")
        return
    records = {n["node_id"]: n for n in configuration(entry.data)["nodes"]}
    rows = placement_rows(hass, msg, records)
    _LOGGER.debug("Matched a pasted client list: rows=%d, matched=%d", len(rows), sum(row["status"] == "matched" for row in rows))
    connection.send_result(msg["id"], {"rows": rows})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/place_clients",
    vol.Required("target"): vol.All(str, _uuid),
    vol.Required("mode"): vol.In(("network", "wifi", "wired")),
    vol.Exclusive("node", "input"): vol.All(str, _uuid),
    vol.Exclusive("text", "input"): vol.All(str, vol.Length(min=1, max=32768)),
    vol.Optional("selected"): vol.All([vol.All(str, _uuid)], vol.Length(min=1, max=1000), vol.Unique()),
    vol.Optional("confirmation"): vol.Match(r"^[0-9a-f]{64}$"),
    # The attachment each selected client had when the window that sends the change saw it.
    vol.Optional("previous"): vol.All({vol.All(str, _uuid): {
        vol.Required("parent_id"): vol.Any(None, vol.All(str, _uuid)),
        vol.Required("link"): vol.Any(None, vol.In(("wired", "wifi", "mesh", "unknown"))),
        # The router whose network alone the record was declared on; a browser that predates it sends none.
        vol.Optional("router_id"): vol.Any(None, vol.All(str, _uuid)),
    }}, vol.Length(max=1000)),
})
@websocket_api.require_admin
@callback
def place_clients(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Attach discovered Wi-Fi clients under the selected access point or router.

    The confirmation token refuses a write when the clients changed after the preview. A write
    sent with `previous`, the parent, the link and the router network each selected client had
    when the window saw it, is also refused as `settings_changed` when another window changed
    one of them before that preview. Nothing is written on refusal.
    """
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
    if (seen := msg.get("previous")) is not None and any(
            uid not in seen or _attachment_changed(records[uid], seen[uid]) for uid in selected):
        _LOGGER.debug("Client placement rejected: an attachment changed since the window saw it")
        connection.send_error(msg["id"], "settings_changed", "The attachment changed in the meantime")
        return
    records.update({key: candidates[key] for key in selected})
    try:
        topology = parse_nodes(records.values())
    except ValueError:
        connection.send_error(msg["id"], "invalid_placement", "Invalid resulting tree")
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
    vol.Required("type"): "ha_network_center/update_nodes",
    vol.Required("node_ids"): vol.All([vol.All(str, _uuid)], vol.Length(min=1, max=1000), vol.Unique()),
    vol.Optional("parent_id"): vol.Any(None, vol.All(str, _uuid)),
    vol.Optional("link"): vol.In(("wired", "wifi", "mesh", "unknown")),
    vol.Optional("tracking"): vol.In(("supervise", "observe", "ignore")),
    vol.Optional("access_point_unknown"): bool,
    vol.Optional("link_unknown"): bool,
    vol.Optional("name"): vol.All(str, vol.Length(min=1, max=120)),
    vol.Optional("unmanaged"): bool,
    vol.Optional("ip_assignment"): vol.In(("dynamic", "reserved", "static")),
    # The attachment each record had when the window that sends the change was opened.
    vol.Optional("previous"): vol.All({vol.All(str, _uuid): {
        vol.Required("parent_id"): vol.Any(None, vol.All(str, _uuid)),
        vol.Required("link"): vol.Any(None, vol.In(("wired", "wifi", "mesh", "unknown"))),
        # The router whose network alone the record was declared on; a browser that predates it sends none.
        vol.Optional("router_id"): vol.Any(None, vol.All(str, _uuid)),
    }}, vol.Length(max=1000)),
})
@websocket_api.require_admin
@callback
def update_nodes(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Move several equipment under one parent, or change their tracking, in one write.

    The Administration equipment table sends the selected records; the placement dialog
    also uses it to stop or resume asking for the access point of clients that no source
    names (`access_point_unknown`), Administration stops asking how equipment that no source
    describes is linked (`link_unknown`), one record takes the host name its sources report as
    its name (`name`), the To do section declares switches without a network address
    (`unmanaged`), and the address plan declares how addresses are assigned (`ip_assignment`).
    Ignoring a record that
    other records hang from, or that is the observer, is refused as `in_use`; a move that
    would create a loop is refused as `invalid_topology`. A change sent with `previous`, the
    parent and link each record had when the window was opened, is refused as
    `settings_changed` when another window has changed them since. Nothing is written on refusal.
    """
    # What the schema above accepted, read through its type.
    request = cast(UpdateNodes, msg)
    if not (entry := _entry(hass, connection, msg)):
        return
    if not (CHANGE_FIELDS & request.keys()) or ("name" in request and len(request["node_ids"]) != 1):
        connection.send_error(request["id"], "invalid_format", "Choose a change")
        return
    current = configuration(entry.data)
    records = {node["node_id"]: node for node in current["nodes"]}
    selected = request["node_ids"]
    parent = request.get("parent_id")
    if any(uid not in records for uid in selected) or (parent is not None and parent not in records):
        _LOGGER.debug("Equipment update rejected: a record is absent from the current graph")
        connection.send_error(request["id"], "not_found", "Node does not exist")
        return
    if parent in selected:
        connection.send_error(request["id"], "invalid_topology", "A record cannot be its own parent")
        return
    if (previous := request.get("previous")) is not None and any(
            uid not in previous or _attachment_changed(records[uid], previous[uid]) for uid in selected):
        _LOGGER.debug("Equipment update rejected: an attachment changed since the window was opened")
        connection.send_error(request["id"], "settings_changed", "The attachment changed in the meantime")
        return
    tracking = request.get("tracking")
    if tracking == "ignore" and still_referenced(current.get("observer_node_id"), records, selected):
        _LOGGER.debug("Equipment update rejected: an ignored record is still referenced")
        connection.send_error(request["id"], "in_use", "Other records depend on a selected record")
        return
    change = {key: value for key, value in request.items() if key in CHANGE_FIELDS}
    try:
        for uid in selected:
            records[uid] = NODE(edited_record(records[uid], change))
        topology = parse_nodes(records.values())
    except (ValueError, vol.Invalid):
        _LOGGER.debug("Equipment update rejected: the resulting graph is invalid")
        connection.send_error(request["id"], "invalid_topology", "The change would make the tree invalid")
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
                 "access_point_unknown=%s, link_unknown=%s", len(selected), "parent_id" in request, request.get("link", "unchanged"),
                 tracking or "unchanged", request.get("access_point_unknown", "unchanged"), request.get("link_unknown", "unchanged"))
    connection.send_result(request["id"], {"updated": len(selected)})


def _attachment(record: Mapping[str, Any]) -> tuple[str | None, str | None]:
    """The parent and the declared link of a record, an unknown link being no link."""
    link = record.get("link")
    return record.get("parent_id") or None, None if link in (None, "", "unknown") else link


def _attachment_changed(record: Mapping[str, Any], seen: Mapping[str, Any]) -> bool:
    """Whether a record is no longer attached as a window saw it.

    The parent and the declared link are compared, and the router whose network alone the
    record is declared on when the window says which it saw (``router_id``): a record moved
    from one router's network to another's keeps its parent and its link, so only that field
    tells the change. A browser that predates the field is checked on the first two.
    """
    if _attachment(record) != _attachment(seen):
        return True
    return "router_id" in seen and (record.get("assigned_router_id") or None) != (seen["router_id"] or None)


@callback
def _serves(entry: ConfigEntry, runtime: Runtime) -> bool:
    """Whether the entry is still served by this runtime (a reload replaces it)."""
    return getattr(entry, "runtime_data", None) is runtime


def _from_panel(handler: Any) -> Any:
    """Run a command with the settings it saves marked as coming from the panel, for the Journal.

    The work a command hands to a task carries the mark with it, since a task copies the
    context it is created in; ``functools.wraps`` keeps the schema Home Assistant reads.
    """
    @functools.wraps(handler)
    def marked(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> Any:
        with setting_origin("panel"):
            return handler(hass, connection, msg)
    return marked


def register(hass: HomeAssistant) -> None:
    """Register every Network Center WebSocket command with Home Assistant."""
    from .access_point_commands import identify_access_point, undo_access_point
    from .agent_commands import (
        agent_broker, answer_agent_network, check_agent_function, connect_agent, new_agent_key, remove_agent, set_agent_followed, set_agent_function, set_agent_settings,
    )
    from .declaration_commands import (
        acknowledge_wifi_security,
        refuse_wifi_proposal,
        set_address_ranges,
        set_switch_ports,
        set_wifi_radios,
    )
    from .equipment_commands import (
        acknowledge_address_changes,
        acknowledge_lost_sources,
        link_history,
        remove_ignored,
        set_address_alert,
        set_alerts,
        setting_preview,
        tracking_preview,
    )
    from .inventory_commands import (
        acknowledge_listener_versions,
        diagnose_equipment,
        inventory_identity,
        manage_sources,
        merge_equipment,
        network_inventory,
        set_listener_radio,
        wifi_sources,
    )
    from .insight_commands import analyze_channels, equipment_updates, failure_impact, set_aside_wifi_advice, set_wifi_mode, wifi_advice
    from .association_commands import separate_device, undo_inventory_answer
    from .known_commands import drop_address, known_device
    from .removal_commands import removal_preview, remove_equipment
    from .report_commands import equipment_life, inventory_report, journal_day, network_quality, week_summary
    from .settings_commands import (
        delivery_status,
        interrogate_now,
        list_alert_rules,
        read_thresholds,
        retention_preview,
        set_discovery_setting,
        set_display,
        set_supervision,
        set_thresholds,
        test_notification,
        update_network_control,
    )
    from .transfer_commands import export_topology, import_topology
    from .wifi_network_commands import set_wifi_networks, undo_wifi_networks

    for command in (
        removal_preview, remove_equipment, known_device, drop_address, separate_device, undo_inventory_answer, identify_access_point, undo_access_point,
        set_wifi_radios, set_wifi_networks, undo_wifi_networks, acknowledge_wifi_security, set_listener_radio, acknowledge_listener_versions, remove_ignored, set_address_alert, set_alerts, acknowledge_address_changes, set_switch_ports,
        set_address_ranges, link_history, acknowledge_lost_sources, setting_preview, tracking_preview,
        interrogate_now, get_topology, subscribe_topology, get_incidents, get_node, get_candidates,
        export_topology, import_topology, set_maintenance, undo_maintenance, set_switched_off, set_display, set_supervision, read_thresholds, set_thresholds, refuse_wifi_proposal, retention_preview, update_network_control, set_discovery_setting, open_equipment_options, wifi_sources, place_clients, match_pasted_clients, update_nodes, delivery_status, test_notification, journal_day, network_inventory, merge_equipment, manage_sources, inventory_report, inventory_identity, network_quality, diagnose_equipment, list_alert_rules,
        failure_impact, wifi_advice, set_aside_wifi_advice, set_wifi_mode, analyze_channels, equipment_updates, week_summary, equipment_life,
        set_agent_function, set_agent_settings, set_agent_followed, answer_agent_network, check_agent_function, remove_agent, new_agent_key, agent_broker, connect_agent,
    ):
        websocket_api.async_register_command(hass, _from_panel(command))
