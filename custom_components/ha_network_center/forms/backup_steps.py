"""The backup steps of the options flow: tree and settings export, previous backup, restore."""

from __future__ import annotations

import logging
from collections.abc import Collection, Mapping
from time import time
from typing import TYPE_CHECKING, Any
from uuid import UUID

import probatio as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector

from ..inventory.equipment_removal import departing, erase_departed, options_without
from ..inventory.lifecycle import Missing, Restored, reconcile, tell
from ..model.document import configuration, export_yaml, prepare_import
from ..model.topology import parse_nodes
from ..panel.backup import changed_settings, full_backup, left_alone, parse_backup, restored_options
from ..sources.presence import is_monitor_status
from ..sources.wan import WAN_FIELDS, WAN_LINE
from ..storage.incident_journal import import_backup, recovery_store
from .flow_base import FlowBase

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigFlowResult

_LOGGER = logging.getLogger(__name__)
# How many names of a kind the confirmation gives before it counts the others.
MAX_NAMED = 10


def _named(names: Collection[str]) -> str:
    """A list as a sentence of the form gives it: the first names, then the count of the others."""
    found = sorted(names)
    return ", ".join([*found[:MAX_NAMED], *([f"+{len(found) - MAX_NAMED}"] if len(found) > MAX_NAMED else [])]) or "—"


class BackupSteps(FlowBase):
    """Export the tree or the full settings, and restore a settings backup after a confirmation."""

    # State carried from the restore step to its confirmation.
    original_backup: dict[str, Any]
    restore_graph: dict[str, Any]
    restore_options: dict[str, Any] | None
    restore_diff: dict[str, str]
    restore_step: str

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
        """Read a backup and say what restoring it does, before anything is written.

        What it names and this Home Assistant does not hold withholds nothing: the equipment
        are restored without it, and the confirmation names it. An entity that exists and
        cannot serve for what it is named for is still refused.
        """
        errors = {}
        unfit: list[str] = []
        text = user_input["yaml"] if user_input else ""
        if user_input is not None:
            entry = self.config_entry
            try:
                graph, self.restore_options = await self.hass.async_add_executor_job(parse_backup, text)
                self.original_backup = full_backup(entry)
                # A tree that cannot be restored is refused here, before anything is read of its sources.
                prepare_import(self.original_backup["topology"], graph, "replace")
                self.restore_graph = graph
                missing = Missing()
                data, options = self._restored(missing)
                if unfit := self._unfit_sources(data["nodes"], options, missing):
                    errors["base"] = "incompatible_source"
                    _LOGGER.warning("Restore preview rejected: incompatible_sources=%d", len(unfit))
                else:
                    diff = prepare_import(self.original_backup["topology"], {**graph, "nodes": data["nodes"]}, "replace")[3]
                    self.restore_diff = {
                        **{key: str(diff[key]) for key in ("added", "removed", "updated")},
                        "observer": str(int(diff["observer_changed"])),
                        "settings": str(changed_settings(entry.options, options)),
                        "kept": str(left_alone(entry.options, self.restore_options or {})),
                        "entities": _named(missing.entities), "places": _named(missing.places), "devices": _named(missing.devices)}
                    self.restore_step = "confirm_partial_restore" if missing.entities or missing.places or missing.devices else "confirm_restore"
                    _LOGGER.debug("Restore previewed: missing_entities=%d, missing_places=%d, missing_devices=%d",
                                  len(missing.entities), len(missing.places), len(missing.devices))
                    return await self.async_step_confirm_restore()
            except (ValueError, vol.Invalid):
                errors["base"] = "invalid_topology"
        return self.async_show_form(step_id="restore_settings", errors=errors,
            description_placeholders={"missing": _named(unfit)},
            data_schema=vol.Schema({vol.Required("yaml", default=text): selector.TextSelector({"multiline": True})}))

    def _restored(self, missing: Missing, notes: list[dict[str, Any]] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
        """The configuration this restore writes: the one of the backup, reconciled with what this Home Assistant holds."""
        entry, graph = self.config_entry, self.restore_graph
        options = dict(entry.options) if self.restore_options is None else restored_options(entry.options, self.restore_options, time())
        runtime = getattr(entry, "runtime_data", None)
        return reconcile(
            self.hass, Restored(entry.entry_id, {**entry.data, **graph}, options_without(options, self._departed(), graph["nodes"])),
            notes, given=runtime.node_entities.given if runtime is not None else None, missing=missing)

    def _departed(self) -> list[str]:
        """The records in place the backup does not hold."""
        return sorted({record["node_id"] for record in self.config_entry.data.get("nodes", [])}
                      - {record["node_id"] for record in self.restore_graph["nodes"]})

    def _unfit_sources(self, records: list[dict[str, Any]], options: Mapping[str, Any], missing: Missing) -> list[str]:
        """The entities that exist here and cannot serve for what the backup names them for."""
        registry = er.async_get(self.hass)
        unfit: list[str] = []
        for record in records:
            unfit.extend(entity for entity in record.get("service_entities", []) if not is_monitor_status(registry.async_get(entity)))
            entity = record.get("state_entity")
            if entity and not self._valid_node_connectivity(entity, record.get("state_source")):
                unfit.append(entity)
            unfit.extend(record[field] for field, role in (("traffic_sensor", "traffic"), ("power_sensor", "power"), ("power_switch", "switch"))
                         if record.get(field) and not self._valid_source(record[field], role))
        if self.restore_options is not None:
            unfit.extend(entity for role, field in WAN_FIELDS.items()
                         if (entity := options.get(field)) and not self._valid_source(entity, role))
            unfit.extend(self._invalid_line_entities(options.get(WAN_LINE) or []))
        return [entity for entity in unfit if entity not in missing.entities]

    async def async_step_confirm_partial_restore(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The same confirmation, whose text names what this Home Assistant does not hold."""
        return await self.async_step_confirm_restore(user_input)

    async def async_step_confirm_restore(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id=self.restore_step, data_schema=vol.Schema({}),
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
            departed = self._departed()
            erased = departing(self.hass, entry, departed, self.restore_graph["nodes"], ())[0] if departed else None
            # Read again what this Home Assistant holds: it may have changed since the preview.
            missing, notes = Missing(), list[dict[str, Any]]()
            data, options = self._restored(missing, notes)
            observer = data["observer_node_id"]
            self.hass.config_entries.async_update_entry(entry, data=data, options=options)
            runtime.update_topology(parse_nodes(data["nodes"]), UUID(observer) if observer else None)
            tell(self.hass, entry.entry_id, notes)
            _LOGGER.info("Restored configuration: nodes=%d, supervision=%s, missing_entities=%d, missing_devices=%d",
                         len(data["nodes"]), self.restore_options is not None, len(missing.entities), len(missing.devices))
        if erased is not None:
            # A record the backup does not hold is removed for good, except from the copy this
            # restore has just made, which is the way back from it.
            await erase_departed(self.hass, runtime, erased, departed, backups=False)
        return self.async_create_entry(title="", data=dict(entry.options))
