"""WebSocket commands of the inventory: Wi-Fi sources, network sources, record merge, device review and identity."""

from __future__ import annotations

import logging
from functools import partial
from typing import TYPE_CHECKING, Any
from uuid import UUID

import probatio as vol
from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from ..connectors.ping import CONNECTOR as PING
from ..const import DOMAIN, MERGED_NODES, PROFILE_FIELDS, PROFILE_MAX_LENGTH, REPORT_REVIEWS, VIRTUAL_NEIGHBORS
from ..inventory.equipment_merge import merge_plan
from ..inventory.inventory_insights import (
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
from ..inventory.known_devices import annotate_known
from ..inventory.network_inventory import arp_neighbors, presentation
from ..inventory.network_inventory import decision as inventory_decision
from ..inventory.network_inventory import preview as inventory_preview
from ..model.document import _uuid, fingerprint
from ..model.equipment_edits import tracking as tracking_of
from ..model.models import node_identifier
from ..model.topology import parse_nodes
from ..sources.listener_versions import LISTENER_VERSIONS_SEEN, MAX_VERSIONS_SEEN, seen_versions
from ..sources.listeners import LISTENER_RADIOS, ListenerIndex, chosen_radios, direct_listeners, followed_radio, shown_radio, supported_bands
from ..sources.network_info import add_vendors, describe_network_identity
from ..sources.provider_settings import DISABLED_SOURCES, source_catalog
from ..sources.wifi import inventory
from ..storage.journal import record_change
from .association_commands import undoable
from .websocket_api import _entry

if TYPE_CHECKING:
    from homeassistant.components.websocket_api import ActiveConnection
    from homeassistant.core import HomeAssistant


_LOGGER = logging.getLogger(__name__)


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
@websocket_api.async_response
async def manage_sources(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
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
    # What the watch published of each source, and what it brings now: the counts of an open detail.
    runtime = entry.runtime_data
    published = {row["key"]: row for row in runtime.sources or ()}
    brings = await runtime.source_watch.contributions() if runtime.source_watch else {}
    connection.send_result(msg["id"], [
        {**row, "enabled": row["key"] not in disabled,
         # A change just made is not read by the watch yet: the panel then goes by the switch.
         **({"health": {name: value for name, value in health.items() if name not in ("key", "name", "native", "provides")}}
            if (health := published.get(row["key"])) and (health["state"] != "off") == (row["key"] not in disabled) else {}),
         **({"brings": brings[row["key"]]} if row["key"] in brings else {})}
        for row in rows])


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_listener_radio",
    vol.Required("listener_id"): vol.Match(r"^[0-9a-f]{12}$"),
    # One BSSID of the radio to follow, which names the radio; null for none.
    vol.Required("bssid"): vol.Any(None, vol.Match(r"^(?:[0-9a-f]{2}:){5}[0-9a-f]{2}$")),
    # The choice the list was drawn with: the write is refused when it changed meanwhile.
    vol.Optional("previous"): vol.Any(None, vol.Match(r"^(?:[0-9a-f]{2}:){5}[0-9a-f]{2}$")),
})
@websocket_api.require_admin
@callback
def set_listener_radio(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Choose the declared radio a Wi-Fi listener follows, or none.

    The listener then stays on the channel of that radio and follows it when it changes
    channel; without a choice it shares its time between the declared radios. The choice is
    kept in the options and written to the listener at the next refresh, with the BSSIDs
    that radio declares. A listener that is unknown, or that cannot be told a radio to follow,
    answers ``not_found``; a BSSID no radio declares, or a radio on a band the listener does
    not hear, answers ``invalid_radio``; a choice that changed since the list was drawn
    answers ``settings_changed``.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    index = ListenerIndex.read(er.async_get(hass), direct_listeners(entry.runtime_data))
    listener = index.listeners.get(msg["listener_id"])
    if listener is None or not listener.follow:
        connection.send_error(msg["id"], "not_found", "Listener does not exist")
        return
    topology = entry.runtime_data.topology
    stored = chosen_radios(entry.options.get(LISTENER_RADIOS))
    status = index.over(hass.states).get(listener.status) if listener.status else None
    # The choice the list shows, not the stored one: a radio that left the bands the listener
    # hears reads as automatic there, and a window drawn that way must still be able to choose.
    current = shown_radio(topology, stored.get(listener.listener_id), status)
    if "previous" in msg and (followed_radio(topology, msg["previous"]) or {}).get("bssids") != (current or {}).get("bssids"):
        connection.send_error(msg["id"], "settings_changed", "The radio to follow changed meanwhile")
        return
    if msg["bssid"] is None:
        stored.pop(listener.listener_id, None)
    else:
        radio = followed_radio(topology, msg["bssid"])
        if radio is None or radio["band_ghz"] not in supported_bands(status):
            _LOGGER.warning("Radio to follow rejected: reason=%s", "undeclared" if radio is None else "band")
            connection.send_error(msg["id"], "invalid_radio", "The listener cannot follow this radio")
            return
        stored[listener.listener_id] = radio["bssids"][0]
    if stored != chosen_radios(entry.options.get(LISTENER_RADIOS)):
        options = {key: value for key, value in entry.options.items() if key != LISTENER_RADIOS}
        # The options listener hands the choice to the runtime, which writes it to the listener.
        hass.config_entries.async_update_entry(entry, options={**options, **({LISTENER_RADIOS: stored} if stored else {})})
        _LOGGER.info("Radio to follow saved: followed=%s, listeners_following=%d", msg["bssid"] is not None, len(stored))
    connection.send_result(msg["id"])


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/acknowledge_listener_versions",
    vol.Required("listener_ids"): vol.All([vol.Match(r"^[0-9a-f]{12}$")], vol.Length(min=1, max=MAX_VERSIONS_SEEN), vol.Unique()),
})
@websocket_api.require_admin
@callback
def acknowledge_listener_versions(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Stop saying that a listener and the integration are not on the same version.

    It holds for as long as the listener stays on the version it announces now and differs the
    same way: another version, or an integration updated past it, is told again. A listener
    whose version does not differ answers ``not_found`` and nothing is written.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    differing = {item.listener_id: item.token for item in entry.runtime_data.listener_versions if item.gap}
    if not all(key in differing for key in msg["listener_ids"]):
        connection.send_error(msg["id"], "not_found", "This listener is on the version of the integration")
        return
    stored = {key: value for key, value in seen_versions(entry.options.get(LISTENER_VERSIONS_SEEN)).items() if key not in msg["listener_ids"]}
    stored = dict([*stored.items(), *((key, differing[key]) for key in msg["listener_ids"])][-MAX_VERSIONS_SEEN:])
    if stored != entry.options.get(LISTENER_VERSIONS_SEEN):
        # The options listener publishes what is left to update.
        hass.config_entries.async_update_entry(entry, options={**entry.options, LISTENER_VERSIONS_SEEN: stored})
        _LOGGER.info("Listener versions set aside: listeners=%d, stored=%d", len(msg["listener_ids"]), len(stored))
    connection.send_result(msg["id"])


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
    scanned = await monitor.scan_now() if msg["scan"] and not msg.get("decision") else None
    neighbors = None if scanned or "arp" in entry.options.get(DISABLED_SOURCES, ()) else await hass.async_add_executor_job(partial(
        arp_neighbors, include_virtual=entry.options.get(VIRTUAL_NEIGHBORS, False)))
    if entry.state is not ConfigEntryState.LOADED:
        connection.send_error(msg["id"], "not_loaded", "Network Center is not loaded")
        return
    runtime = entry.runtime_data
    undo = None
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
        prior_options = dict(entry.options)
        hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": records}, options=options)
        subject = dr.async_get(hass).async_get(change["key"])
        joined = (subject.name_by_user or subject.name) if subject else change["key"].removeprefix("mac:")
        gathering = change["owner"] if change.get("report_action") == "attach" else change.get("target")
        if gathering in prior_records and gathering != change["key"]:
            # A device joined this equipment: what it wrote is given back when the administrator undoes it.
            undo = undoable(entry, joined, (prior_records[gathering], prior_options),
                            (next(row for row in records if row["node_id"] == gathering), options), joined=True)
        if "report_action" in change:
            if prior_review != options.get(REPORT_REVIEWS, {}).get(change["key"]):
                owner = next(row for row in records if row["node_id"] == change["owner"])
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
            if (target := change.get("target")) and target in prior_records and target != change["key"]:
                # A new device joined this equipment: told like the report an administrator attaches.
                owner = next(row for row in records if row["node_id"] == target)
                record_change(hass, entry.entry_id, "review_confirmed", key=target, node=target, name=owner["name"],
                              device=owner.get("device_id"), sources=["manual"],
                              after=joined)
            _LOGGER.info("Applied network inventory decision: policy=%s, optional_entities=%d",
                         change["policy"], len(change["publish"]))
    result = presentation(scanned or inventory_preview(hass, entry, neighbors), msg["include_optional"])
    await add_vendors(result["rows"], entry.options.get(DISABLED_SOURCES, ()))
    if (addresses := getattr(entry.runtime_data, "address_monitor", None)) is not None:
        addresses.annotate(result["rows"])
    annotate_known(entry, result["rows"])
    result["scan_status"] = monitor.status()
    result["aliases"] = entry.options.get(MERGED_NODES, {})
    if undo is not None:
        result["undo"] = undo
    _LOGGER.debug("Network inventory reviewed: rows=%d", len(result["rows"]))
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/diagnose", vol.Required("node_id"): vol.All(str, _uuid),
})
@websocket_api.require_admin
@websocket_api.async_response
async def diagnose_equipment(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    from ..addresses.on_demand import diagnose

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
        # An address of another network names another device here: it is not asked from here.
        away = runtime.agent_watch.elsewhere(node.get("mac_addresses", ())) is not None
        checks = await diagnose({**node, "ip": None} if away else node, nodes, PING.domain not in entry.options.get(DISABLED_SOURCES, ()))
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
