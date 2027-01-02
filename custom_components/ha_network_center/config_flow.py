"""Home Assistant singleton configuration flow."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, cast

import probatio as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.util import dt as dt_util

from .alerts.alert_settings import AlertSettings
from .const import (
    APPEARANCE,
    APPEARANCES,
    BACKBONE_IP_ALERT,
    BACKBONE_IP_ALERT_TARGET,
    CONNECTIVITY_DEFAULT_AGE,
    DISCOVERY_NOTIFY_TARGETS,
    DOMAIN,
    FAILURE_GRACE,
    INCIDENT_LIMIT,
    INCIDENT_RETENTION,
    NETWORK_CONTROLS,
    PANEL_STEPS,
    PROBE_START_HOUR,
    SHOW_SIDEBAR_PANEL,
    STATUS_ANIMATIONS,
    SUPERVISION_DEFAULTS,
    SUPERVISION_RANGES,
    VIRTUAL_NEIGHBORS,
    network_options,
)
from .forms.backup_steps import BackupSteps
from .forms.discovery_steps import DiscoverySteps
from .forms.equipment_form import EquipmentForm
from .forms.flow_base import as_duration, entity_field, seconds_field, select_field, with_durations
from .inventory.discovery import EXCLUDED_DEVICES
from .inventory.equipment_removal import Removal, erase_departed, read_neighbors
from .inventory.source_repairs import REPAIR_TARGET
from .model.document import configuration
from .model.equipment_edits import parent_choices
from .model.tree_yaml import keyed
from .panel.branding import async_display_name
from .runtime.setting_changes import watched
from .sources.provider_settings import DISABLED_SOURCES, source_catalog
from .sources.wan import WAN_AGES, WAN_FIELDS, WAN_LINE
from .storage.journal import record_change

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry, ConfigFlowResult


_LOGGER = logging.getLogger(__name__)


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if user_input is not None:
            _LOGGER.debug("Configuration flow confirmed for a new network")
            return self.async_create_entry(title=await async_display_name(self.hass), data={"nodes": []})
        _LOGGER.debug("Opened Network Center configuration form")
        return self.async_show_form(step_id="user")

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> TopologyOptions:
        return TopologyOptions()


class TopologyOptions(EquipmentForm, DiscoverySteps, BackupSteps):
    """Configure the topology and its observation sources from Home Assistant."""

    # State carried from one step of the flow to the next.
    node_id: str | None
    discovery_id: str | None
    original: dict[str, Any]
    original_exclusions: set[str]
    dhcp_matches: dict[str, Any]
    selected_tracker: str
    tracker_device_id: str
    tracker_defaults: dict[str, Any]
    removing: str
    before_remove: dict[str, Any]
    original_backup: dict[str, Any]
    restore_graph: dict[str, Any]
    restore_options: dict[str, Any] | None
    restore_diff: dict[str, str]
    rule_key: str
    prior_rule: dict[str, Any] | None

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        # A source repair names the settings to open with a key of its own in the flow context.
        if (target := cast("dict[str, Any]", self.context).pop(REPAIR_TARGET, None)) is not None:
            if target == "alert_rules":
                return await self.async_step_alert_rules()
            if target == "wan":
                return await self.async_step_wan()
            if target == "observer":
                return await self.async_step_observer()
            if target in PANEL_STEPS:
                return cast("ConfigFlowResult", await getattr(self, f"async_step_{target}")())
            return await self.async_step_choose_node({"node_id": target})
        return self.async_show_menu(step_id="init", menu_options=[
            "equipment", "wan", "inventory_settings", "sidebar", "supervision", "alert_rules", "backup",
        ])

    async def async_step_equipment(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The equipment steps, grouped: the panel offers the same in Administration › Equipment."""
        steps = ["add_node"]
        discovered = self._discovered()
        if any(r.get("node_type") in ("router", "gateway") for r in self.config_entry.data.get("nodes", [])) and self._trackers():
            steps.append("detect_trackers")
        if "dhcp" in self.hass.config.components and "dhcp" not in self.config_entry.options.get(DISABLED_SOURCES, ()):
            steps.append("dhcp_preview")
        if discovered:
            steps.append("discover")
        if discovered or self.config_entry.options.get(EXCLUDED_DEVICES):
            steps.append("discovery_exclusions")
        if self.config_entry.data.get("nodes"):
            steps.extend(("choose_node", "observer", "remove_node"))
        return self.async_show_menu(step_id="equipment", menu_options=steps)

    async def async_step_add_node(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        self.node_id = None
        self.discovery_id = None
        self.original = {}
        return await self.async_step_node(user_input)

    async def async_step_choose_node(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self.node_id = user_input["node_id"]
            self.discovery_id = None
            original = next(
                (node for node in self.config_entry.data.get("nodes", []) if node["node_id"] == self.node_id),
                None,
            )
            if original is None:
                return self.async_abort(reason="configuration_changed")
            self.original = original
            return await self.async_step_node()
        return self.async_show_form(step_id="choose_node", data_schema=vol.Schema({
            vol.Required("node_id"): select_field(self._node_choices()),
        }))

    async def async_step_remove_node(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="remove_node", data_schema=vol.Schema({
                vol.Required("node_id"): select_field(self._node_choices()),
            }))
        self.removing = user_input["node_id"]
        self.before_remove = configuration(self.config_entry.data)
        return await self.async_step_confirm_remove()

    async def async_step_confirm_remove(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self.config_entry
        if configuration(entry.data) != self.before_remove:
            return self.async_abort(reason="configuration_changed")
        records = self.before_remove["nodes"]
        by_id = {r["node_id"]: r for r in records}
        if self.removing not in by_id:
            return self.async_abort(reason="configuration_changed")
        children = [r for r in records if r.get("parent_id") == self.removing]
        records = keyed(records)
        allowed = set(parent_choices(records, [self.removing]))
        parents = [item for item in self._node_choices() if item["value"] in allowed]
        observer = entry.data.get("observer_node_id")
        if user_input is not None:
            # The same removal as the panel's: what it forgets stays out of the inventory until something sees it again.
            removal = Removal(self.hass, entry, [self.removing], [], await read_neighbors(self.hass, entry))
            if configuration(entry.data) != self.before_remove:
                return self.async_abort(reason="configuration_changed")
            erased = removal.erased([self.removing], dt_util.utcnow().timestamp())
            try:
                left, observer_left = removal.without([self.removing], user_input.get("parent_id") or None)
                # The records and the options in one write: what follows waits for the discovery
                # and the broker, and a setting saved meanwhile must not be written over.
                self._apply_graph(left, observer_left, removal.options([self.removing], left))
            except ValueError:
                return self.async_abort(reason="configuration_changed")
            if (runtime := getattr(entry, "runtime_data", None)) is not None:
                # The removal has its own Journal line: the rule that goes with it is no setting saved.
                runtime.settings_seen = watched(entry.options, entry.data)
                await erase_departed(self.hass, runtime, erased, [self.removing])
            _LOGGER.info("Removed equipment: direct_children=%d, observer_cleared=%s",
                         len(children), observer == self.removing)
            gone: dict[str, Any] = next((r for r in records if r["node_id"] == self.removing), {})
            record_change(self.hass, entry.entry_id, "equipment_removed", key=self.removing, name=gone.get("name", ""),
                          sources=["options"], node=self.removing)
            return self.async_create_entry(title="", data=dict(entry.options))
        return self.async_show_form(step_id="confirm_remove", data_schema=vol.Schema({
            vol.Optional("parent_id"): select_field(parents),
        } if children and parents else {}), description_placeholders={
            "node": by_id[self.removing]["name"], "children": ", ".join(r["name"] for r in children) or "—",
            "observer": by_id[observer]["name"] if observer in by_id else "—",
        })

    async def async_step_observer(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors = {}
        if user_input is not None:
            try:
                self._apply_graph(self.config_entry.data.get("nodes", []), user_input.get("observer_node_id"))
            except ValueError:
                errors["base"] = "invalid_topology"
                _LOGGER.warning("Observer selection rejected: graph changed or import is active")
            else:
                _LOGGER.info("Observer selection applied: configured=%s", bool(user_input.get("observer_node_id")))
                return self.async_create_entry(title="", data=dict(self.config_entry.options))
        schema = vol.Schema({vol.Optional("observer_node_id"): select_field(self._node_choices())})
        return self.async_show_form(
            step_id="observer",
            data_schema=self.add_suggested_values_to_schema(schema, self.config_entry.data),
            errors=errors,
        )

    async def async_step_sidebar(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        options = self.config_entry.options
        if user_input is not None:
            return self.async_create_entry(title="", data={**options, **user_input})
        _LOGGER.debug("Opened display configuration: sidebar=%s, animations=%s",
                      options.get(SHOW_SIDEBAR_PANEL, True), options.get(STATUS_ANIMATIONS, True))
        return self.async_show_form(
            step_id="sidebar",
            data_schema=vol.Schema({
                vol.Required(SHOW_SIDEBAR_PANEL, default=options.get(SHOW_SIDEBAR_PANEL, True)):
                    selector.BooleanSelector(),
                vol.Required(STATUS_ANIMATIONS, default=options.get(STATUS_ANIMATIONS, True)):
                    selector.BooleanSelector(),
                vol.Required(APPEARANCE, default=options.get(APPEARANCE, "integration")):
                    select_field(list(APPEARANCES), translate=True),
            }),
        )

    async def async_step_inventory_settings(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        options = self.config_entry.options
        if user_input is not None:
            _LOGGER.info("Updated inventory settings: include virtual ARP neighbors=%s", user_input[VIRTUAL_NEIGHBORS])
            values = {DISCOVERY_NOTIFY_TARGETS: [], DISABLED_SOURCES: [], **user_input}
            return self.async_create_entry(title="", data=network_options(options, values, dt_util.utcnow().timestamp()))
        # The sources of this integration are named in the reader's language; the integrations
        # keep the name their catalogue row carries.
        _, words = await self._selector_words()
        return self.async_show_form(step_id="inventory_settings", data_schema=vol.Schema({
            vol.Optional(DISABLED_SOURCES, default=options.get(DISABLED_SOURCES, [])): selector.SelectSelector(
                selector.SelectSelectorConfig(multiple=True, options=[
                    selector.SelectOptionDict(value=row["key"], label=words.get(
                        f"component.{DOMAIN}.selector.source.options.{row['key']}", row["name"]))
                    for row in source_catalog(self.hass, self.config_entry)])),
            vol.Optional(DISCOVERY_NOTIFY_TARGETS, default=options.get(DISCOVERY_NOTIFY_TARGETS, [])):
                selector.EntitySelector(selector.EntitySelectorConfig(domain="notify", multiple=True)),
            **{vol.Required(key, default=options.get(key, default)): selector.BooleanSelector()
               for key, default in NETWORK_CONTROLS.items()},
            vol.Required(VIRTUAL_NEIGHBORS, default=options.get(VIRTUAL_NEIGHBORS, False)): selector.BooleanSelector(),
        }))

    async def async_step_alert_rules(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose an equipment, network, HA area or label using stable registry IDs."""
        rules = self.config_entry.options.get("alert_rules", {})
        scopes = await self._rule_scopes()
        if user_input is not None:
            self.rule_key = user_input["scope"]
            self.prior_rule = rules.get(self.rule_key)
            return await self.async_step_edit_alert_rule()
        choices: list[selector.SelectOptionDict] = [{"value": key, "label": ("✓ " if key in rules else "") + name}
                   for key, name in sorted(scopes.items(), key=lambda item: (item[1].casefold(), item[0]))]
        return self.async_show_form(step_id="alert_rules", data_schema=vol.Schema({
            vol.Required("scope"): selector.SelectSelector(selector.SelectSelectorConfig(options=choices)),
        }))

    async def _rule_scopes(self) -> dict[str, str]:
        """What a rule can be about, each under its kind and its present name, those of the stored rules included."""
        from homeassistant.helpers import area_registry as ar
        from homeassistant.helpers import label_registry as lr

        word = await self._alert_words()
        scopes = {}
        for node in self.config_entry.data.get("nodes", ()):
            scopes["device:" + node["node_id"]] = node["name"]
            if node.get("node_type") in {"router", "gateway"}:
                scopes["network:" + node["node_id"]] = node["name"]
        for area in ar.async_get(self.hass).async_list_areas():
            scopes["area:" + area.id] = area.name
        for label in lr.async_get(self.hass).async_list_labels():
            scopes["label:" + label.label_id] = label.name
        named = {key: word(key.partition(":")[0]) + " · " + name for key, name in scopes.items()}
        return {**{key: key for key in self.config_entry.options.get("alert_rules", {})}, **named}

    async def async_step_edit_alert_rule(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show one alert rule, or check its answers and save it.

        A rule is about more than one equipment, most often: the form says what it is about and
        how many it decides for. A new one starts with the delay of the important equipment rather
        than with zero, which would silence what it covers, and offers nothing to remove.
        """
        options = self.config_entry.options
        rules = dict(options.get("alert_rules", {}))
        previous = self.prior_rule or {}
        errors = {}
        if user_input is not None:
            if rules.get(self.rule_key) != self.prior_rule:
                return self.async_abort(reason="configuration_changed")
            if user_input.get("remove"):
                rules.pop(self.rule_key, None)
            elif bool(user_input.get("quiet_start")) != bool(user_input.get("quiet_end")):
                errors["base"] = "invalid_rule_hours"
            else:
                rules[self.rule_key] = {**user_input, "minutes": int(user_input["minutes"])}
                rules[self.rule_key].pop("remove", None)
                for key in ("quiet_start", "quiet_end"):
                    if key in rules[self.rule_key]:
                        rules[self.rule_key][key] = rules[self.rule_key][key][:5]
            if not errors:
                _LOGGER.info("Updated alert rules: count=%d", len(rules))
                return self.async_create_entry(title="", data={**options, "alert_rules": rules})
        fields: dict[Any, Any] = {
            vol.Required("minutes"): selector.NumberSelector(selector.NumberSelectorConfig(
                min=0, max=43200, step=1, mode=selector.NumberSelectorMode.BOX, unit_of_measurement="min")),
            vol.Optional("target"): selector.EntitySelector(selector.EntitySelectorConfig(domain="notify")),
            vol.Optional("quiet_start"): selector.TimeSelector(),
            vol.Optional("quiet_end"): selector.TimeSelector(),
            vol.Required("recovery", default=False): selector.BooleanSelector(),
            vol.Required("connected", default=False): selector.BooleanSelector(),
            vol.Required("digest", default=False): selector.BooleanSelector(),
        }
        if self.prior_rule is not None:
            fields[vol.Optional("remove", default=False)] = selector.BooleanSelector()
        runtime = getattr(self.config_entry, "runtime_data", None)
        return self.async_show_form(step_id="edit_alert_rule", errors=errors,
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(fields), user_input or previous or {"minutes": AlertSettings.read(options).outage_minutes}),
            description_placeholders={"scope": (await self._rule_scopes()).get(self.rule_key, self.rule_key),
                                      "covered": str(runtime.ruled_by(self.rule_key)) if runtime else "–"})

    async def async_step_supervision(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Supervision settings shared by every equipment, also offered in the panel."""
        options = self.config_entry.options
        errors: dict[str, str] = {}
        removed = 0
        if user_input is not None:
            # Lowering the retention or the limit cuts the incident history at once and for good:
            # said once with the count, and the same answer sent again is applied.
            wanted = (int(user_input[INCIDENT_RETENTION]), int(user_input[INCIDENT_LIMIT]))
            runtime = getattr(self.config_entry, "runtime_data", None)
            if runtime is not None and getattr(self, "retention_warning", None) != wanted:
                removed = runtime.journal.would_remove(dt_util.utcnow().timestamp(), *wanted)
            if removed:
                self.retention_warning = wanted
                errors["base"] = "retention_removes"
        if user_input is not None and not errors:
            _LOGGER.debug("Saved supervision settings from the options flow")
            saved = {key: value for key, value in options.items() if key != BACKBONE_IP_ALERT_TARGET}
            saved.update({key: int(user_input[key]) for key in SUPERVISION_RANGES})
            # An hour left empty means no fixed hour: each device is asked again once its interval has passed.
            saved.pop(PROBE_START_HOUR, None)
            if user_input.get(PROBE_START_HOUR) is not None:
                saved[PROBE_START_HOUR] = int(user_input[PROBE_START_HOUR])
            saved[BACKBONE_IP_ALERT] = bool(user_input.get(BACKBONE_IP_ALERT))
            if target := user_input.get(BACKBONE_IP_ALERT_TARGET):
                saved[BACKBONE_IP_ALERT_TARGET] = target
            return self.async_create_entry(title="", data=saved)
        fields: dict[Any, Any] = {}
        for key, (low, high) in SUPERVISION_RANGES.items():
            value = (user_input or options).get(key, SUPERVISION_DEFAULTS[key])
            # The two delays kept in seconds are typed as durations; the others are counts of days, minutes or hours.
            if key in (FAILURE_GRACE, CONNECTIVITY_DEFAULT_AGE):
                fields[vol.Required(key, default=as_duration(value))] = seconds_field(low, high)
                continue
            fields[vol.Required(key, default=value)] = vol.All(
                selector.NumberSelector(selector.NumberSelectorConfig(min=low, max=high, step=1, mode=selector.NumberSelectorMode.BOX)),
                vol.Coerce(int))
        # The local hour the interrogation cycle opens at, optional.
        fields[vol.Optional(PROBE_START_HOUR)] = vol.All(
            selector.NumberSelector(selector.NumberSelectorConfig(min=0, max=23, step=1, mode=selector.NumberSelectorMode.BOX)),
            vol.Coerce(int))
        # The alert on a backbone address change: off by default; without a recipient it is a persistent notification.
        fields[vol.Required(BACKBONE_IP_ALERT, default=(user_input or options).get(BACKBONE_IP_ALERT) is True)] = selector.BooleanSelector()
        fields[vol.Optional(BACKBONE_IP_ALERT_TARGET)] = selector.EntitySelector(selector.EntitySelectorConfig(domain="notify"))
        suggested = {BACKBONE_IP_ALERT_TARGET: (user_input or options).get(BACKBONE_IP_ALERT_TARGET),
                     PROBE_START_HOUR: (user_input or options).get(PROBE_START_HOUR)}
        return self.async_show_form(step_id="supervision", errors=errors,
                                    description_placeholders={"removed": str(removed)},
                                    data_schema=self.add_suggested_values_to_schema(vol.Schema(fields), suggested))

    async def async_step_wan(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors = {}
        if user_input is not None:
            for role, field in WAN_FIELDS.items():
                if (entity_id := user_input.get(field)) and not self._valid_source(entity_id, role):
                    errors[field] = "incompatible_source"
            if self._invalid_line_entities(user_input.get(WAN_LINE) or ()):
                errors[WAN_LINE] = "incompatible_source"
            if not errors:
                options = {key: value for key, value in self.config_entry.options.items()
                           if key not in (*WAN_FIELDS.values(), *WAN_AGES, WAN_LINE)}
                options.update(user_input)
                return self.async_create_entry(title="", data=options)
            _LOGGER.warning("WAN configuration rejected: incompatible measurement sources=%d", len(errors))
        fields: dict[Any, Any] = {
            vol.Optional(field): entity_field("binary_sensor", device_class="connectivity")
            if role == "connectivity" else entity_field("sensor")
            for role, field in WAN_FIELDS.items()
        }
        # Line measurements are shown as Home Assistant formats them; any sensor fits.
        fields[vol.Optional(WAN_LINE)] = selector.EntitySelector(selector.EntitySelectorConfig(
            filter={"domain": ["sensor", "binary_sensor"]}, multiple=True))
        fields.update({vol.Required(key, default=as_duration(value)): seconds_field(1, 604800)
                       for key, value in WAN_AGES.items()})
        return self.async_show_form(
            step_id="wan",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(fields), with_durations(user_input or self.config_entry.options, tuple(WAN_AGES))),
            errors=errors,
        )
