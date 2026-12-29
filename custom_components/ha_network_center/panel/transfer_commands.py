"""WebSocket commands that move a tree in and out: YAML export, import preview and apply, full settings backup."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import probatio as vol
from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState

from ..inventory.equipment_removal import departing, erase_departed, read_neighbors
from ..inventory.lost_sources import with_tree
from ..model.document import MAX_DOCUMENT_BYTES, configuration, export_yaml, fingerprint, import_reason, parse_import_yaml, prepare_import
from ..model.tree_yaml import PATHS, meaning
from ..runtime.setting_changes import watched
from ..storage.incident_journal import import_backup
from ..storage.journal import record_change
from .backup import full_backup
from .websocket_api import _entry, _serves

if TYPE_CHECKING:
    from homeassistant.components.websocket_api import ActiveConnection
    from homeassistant.core import HomeAssistant


_LOGGER = logging.getLogger(__name__)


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
        paths = {**PATHS, "wifi_radios": "wifi.radios"}
        cleared = {n["yaml_key"]: fields for n in document["nodes"] if n["node_id"] in previous
                   and (fields := sorted(paths[field] for field in meaning(previous[n["node_id"]]).keys() - meaning(n).keys() if field in paths))}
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
        departed = sorted(previous.keys() - {n["node_id"] for n in document["nodes"]})
        erased = None
        if any(diff[part] for part in ("added", "removed", "updated", "observer_changed")):
            neighbors = await read_neighbors(hass, entry) if departed else ()
            backup = import_backup(hass, entry.entry_id)
            await backup.async_save(current)
            if await backup.async_load() != current:
                _LOGGER.error("YAML import stopped: could not verify the recovery backup")
                connection.send_error(msg["id"], "backup_failed", "Could not save the current tree")
                return
            if entry.state is not ConfigEntryState.LOADED or configuration(entry.data) != current:
                _LOGGER.debug("YAML import stopped: configuration changed during backup")
                connection.send_error(msg["id"], "revision_conflict", "Preview the import again")
                return
            options = dict(entry.options)
            if departed:
                erased, options = departing(hass, entry, departed, document["nodes"], neighbors)
            hass.config_entries.async_update_entry(entry, data=with_tree(entry.data, document["nodes"], document["observer_node_id"]),
                                                   options=options)
            # The import has its own Journal line: what goes with a removed record is no setting saved.
            runtime.settings_seen = watched(entry.options, entry.data)
            runtime.update_topology(topology, observer)
            record_change(hass, entry.entry_id, "topology_imported", key="topology", name="", sources=["panel"],
                          before=msg["mode"], after=f"+{diff['added']} ~{diff['updated']} -{diff['removed']}")
            _LOGGER.info("Applied YAML import: mode=%s, added=%d, updated=%d, removed=%d, backup_verified=true",
                         msg["mode"], diff["added"], diff["updated"], diff["removed"])
        else:
            _LOGGER.debug("YAML import was already applied: configuration is unchanged")
    if erased is not None:
        # A record the document no longer holds is removed for good, except from the copy this
        # import has just made, which is the way back from it.
        await erase_departed(hass, runtime, erased, departed, backups=False)
    connection.send_result(msg["id"], {**result, "applied": True})
