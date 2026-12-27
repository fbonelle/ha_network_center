"""Open the affected topology options directly from Home Assistant Repairs."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, cast

import probatio as vol
from homeassistant.components.repairs import FlowType, RepairsFlow
from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import selector

from .const import DOMAIN
from .inventory.source_repairs import REPAIR_TARGET

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigFlowContext
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)


class SourceRepairFlow(RepairsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> Any:
        data = self.data or {}
        entry_id = data.get("entry_id")
        entry = self.hass.config_entries.async_get_entry(entry_id) if isinstance(entry_id, str) else None
        issue = ir.async_get(self.hass).async_get_issue(DOMAIN, self.issue_id)
        if entry is None or entry.domain != DOMAIN or entry.state is not ConfigEntryState.LOADED or issue is None:
            _LOGGER.debug("Source repair could not open: entry or issue is no longer active")
            return self.async_abort(reason="settings_changed")

        runtime = entry.runtime_data
        nodes, wan = runtime.source_repairs.targets(self.issue_id, runtime.topology, runtime.wan_settings)
        targets = [str(node.node_id) for node in nodes]
        if wan:
            targets.append("wan")
        target = (user_input or {}).get("target")
        if not targets or (target is not None and target not in targets):
            _LOGGER.debug("Source repair could not open: affected settings changed")
            return self.async_abort(reason="settings_changed")
        if target is not None:
            # The options flow reads which settings to open from this key of its context.
            context = cast("ConfigFlowContext", {REPAIR_TARGET: target})
            result = await self.hass.config_entries.options.async_init(entry.entry_id, context=context)
            if result["type"] is not FlowResultType.FORM:
                _LOGGER.debug("Source repair could not open: the network settings are no longer available")
                return self.async_abort(reason="settings_changed")
            _LOGGER.info("Opened settings from source repair: scope=%s", "wan" if target == "wan" else "node")
            return self.async_abort(reason="opening_settings", next_flow=(FlowType.OPTIONS_FLOW, result["flow_id"]))

        choices: list[selector.SelectOptionDict] = [{"value": str(node.node_id), "label": node.name} for node in nodes]
        if wan:
            choices.append({"value": "wan", "label": "WAN"})
        _LOGGER.debug("Opened source repair: affected_nodes=%d, wan_affected=%s", len(nodes), wan)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({vol.Required("target"): selector.SelectSelector({"options": choices})}),
            description_placeholders=issue.translation_placeholders,
        )


async def async_create_fix_flow(hass: HomeAssistant, issue_id: str, data: dict[str, Any] | None) -> RepairsFlow:
    return SourceRepairFlow()
