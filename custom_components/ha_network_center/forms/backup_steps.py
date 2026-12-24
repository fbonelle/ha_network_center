"""The backup steps of the options flow: tree and settings export, previous backup, restore."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any
from uuid import UUID

import probatio as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector

from ..inventory.discovery import EXCLUDED_DEVICES
from ..inventory.equipment_removal import departing, erase_departed, options_without
from ..inventory.lifecycle import ENTITY_FIELDS
from ..model.document import configuration, export_yaml, prepare_import
from ..model.topology import parse_nodes
from ..panel.backup import full_backup, kept_options, parse_backup
from ..sources.organization import missing_organization
from ..sources.presence import is_monitor_status
from ..sources.wan import WAN_FIELDS, WAN_LINE
from ..storage.incident_journal import import_backup, recovery_store
from .flow_base import FlowBase

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigFlowResult

_LOGGER = logging.getLogger(__name__)


class BackupSteps(FlowBase):
    """Export the tree or the full settings, and restore a settings backup after a confirmation."""

    # State carried from the restore step to its confirmation.
    original_backup: dict[str, Any]
    restore_graph: dict[str, Any]
    restore_options: dict[str, Any] | None
    restore_diff: dict[str, str]

    async def async_step_backup(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="backup", menu_options=[
            "export_graph", "export_settings", "previous_backup", "restore_settings",
        ])

    async def _show_export(self, document: dict[str, Any]) -> ConfigFlowResult:
        content = await self.hass.async_add_executor_job(export_yaml, document)
        return self.async_show_form(step_id="export_document", data_schema=vol.Schema({
            vol.Required("yaml", default=content): selector.TextSelector({"multiline": True}),
        }))

    async def async_step_export_document(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_create_entry(title="", data=dict(self.config_entry.options))

    async def async_step_export_graph(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._show_export(configuration(self.config_entry.data))

    async def async_step_export_settings(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._show_export(full_backup(self.config_entry))

    async def async_step_previous_backup(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self.config_entry
        document = await recovery_store(self.hass, entry.entry_id).async_load()
        if document is None:
            document = await import_backup(self.hass, entry.entry_id).async_load()
        if document is None:
            return self.async_abort(reason="no_backup")
        return await self._show_export(document)

    async def async_step_restore_settings(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors = {}
        missing = []
        text = user_input["yaml"] if user_input else ""
        if user_input is not None:
            try:
                graph, options = await self.hass.async_add_executor_job(parse_backup, text)
                self.original_backup = full_backup(self.config_entry)
                self.restore_graph, _, _, diff = prepare_import(self.original_backup["topology"], graph, "replace")
                self.restore_options = options
                refs = {r[k] for r in graph["nodes"] for k in ENTITY_FIELDS if r.get(k)}
                refs.update(entity for node in graph["nodes"] for entity in node.get("service_entities", []))
                refs.update((options or {}).get(key) for key in WAN_FIELDS.values())
                refs.update((options or {}).get(WAN_LINE) or ())
                registry = er.async_get(self.hass)
                missing = sorted(ref for ref in refs if ref and registry.async_get(ref) is None
                                 and self.hass.states.get(ref) is None)
                devices = dr.async_get(self.hass)
                missing += [r["device_id"] for r in graph["nodes"] if r.get("device_id")
                            and devices.async_get(r["device_id"]) is None]
                missing.extend(device_id for device_id in (options or {}).get(EXCLUDED_DEVICES, [])
                               if devices.async_get(device_id) is None)
                for record in graph["nodes"]:
                    missing.extend(missing_organization(self.hass, record))
                if missing:
                    errors["base"] = "missing_references"
                else:
                    for record in graph["nodes"]:
                        missing.extend(entity for entity in record.get("service_entities", [])
                                       if not is_monitor_status(registry.async_get(entity)))
                        entity = record.get("state_entity")
                        if entity and not self._valid_node_connectivity(entity, record.get("state_source")):
                            missing.append(entity)
                        for field, role in (("traffic_sensor", "traffic"), ("power_sensor", "power"),
                                            ("power_switch", "switch")):
                            if record.get(field) and not self._valid_source(record[field], role):
                                missing.append(record[field])
                    for role, field in WAN_FIELDS.items():
                        if (entity := (options or {}).get(field)) and not self._valid_source(entity, role):
                            missing.append(entity)
                    missing.extend(self._invalid_line_entities((options or {}).get(WAN_LINE) or []))
                    if missing:
                        errors["base"] = "incompatible_source"
                if not errors:
                    self.restore_diff = {k: str(diff[k]) for k in ("added", "removed", "updated")}
                    old_options = self.original_backup["supervision"]
                    self.restore_diff["settings"] = str(sum(
                        old_options.get(key) != options.get(key) for key in old_options.keys() | options.keys()
                    ) if options is not None else 0)
                    self.restore_diff["observer"] = str(int(diff["observer_changed"]))
                    return await self.async_step_confirm_restore()
                _LOGGER.warning("Restore preview rejected: invalid_references=%d", len(missing))
            except (ValueError, vol.Invalid):
                errors["base"] = "invalid_topology"
        return self.async_show_form(step_id="restore_settings", errors=errors,
            description_placeholders={"missing": ", ".join(missing) or "—"},
            data_schema=vol.Schema({vol.Required("yaml", default=text): selector.TextSelector({"multiline": True})}))

    async def async_step_confirm_restore(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="confirm_restore", data_schema=vol.Schema({}),
                                        description_placeholders=self.restore_diff)
        entry = self.config_entry
        runtime = entry.runtime_data
        async with runtime.import_lock:
            if entry.state is not ConfigEntryState.LOADED or full_backup(entry) != self.original_backup:
                return self.async_abort(reason="configuration_changed")
            store = recovery_store(self.hass, entry.entry_id)
            try:
                await store.async_save(self.original_backup)
                verified = await store.async_load() == self.original_backup
            except (HomeAssistantError, OSError):
                verified = False
            if not verified:
                _LOGGER.error("Configuration restore stopped: backup verification failed")
                return self.async_abort(reason="backup_failed")
            if entry.state is not ConfigEntryState.LOADED or entry.runtime_data is not runtime or full_backup(entry) != self.original_backup:
                return self.async_abort(reason="configuration_changed")
            graph = self.restore_graph
            options = dict(entry.options) if self.restore_options is None else kept_options(entry.options, self.restore_options)
            departed = sorted({record["node_id"] for record in entry.data.get("nodes", [])} - {record["node_id"] for record in graph["nodes"]})
            erased = departing(self.hass, entry, departed, graph["nodes"], ())[0] if departed else None
            options = options_without(options, departed, graph["nodes"])
            self.hass.config_entries.async_update_entry(entry, data={**entry.data, **graph}, options=options)
            runtime.update_topology(parse_nodes(graph["nodes"]), UUID(graph["observer_node_id"]) if graph["observer_node_id"] else None)
            _LOGGER.info("Restored configuration: nodes=%d, supervision=%s", len(graph["nodes"]), self.restore_options is not None)
        if erased is not None:
            # A record the backup does not hold is removed for good, except from the copy this
            # restore has just made, which is the way back from it.
            await erase_departed(self.hass, runtime, erased, departed, backups=False)
        return self.async_create_entry(title="", data=dict(entry.options))
