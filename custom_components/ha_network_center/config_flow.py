"""Home Assistant singleton configuration flow."""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID, uuid4

import probatio as vol
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector
from homeassistant.util import dt as dt_util

from .branding import async_display_name
from .const import (
    APPEARANCE,
    APPEARANCES,
    BACKBONE_IP_ALERT,
    BACKBONE_IP_ALERT_TARGET,
    DISCOVERY_NOTIFY_TARGETS,
    DOMAIN,
    INCIDENT_LIMIT,
    INCIDENT_RETENTION,
    NETWORK_CONTROLS,
    SHOW_SIDEBAR_PANEL,
    STATUS_ANIMATIONS,
    SUPERVISION_DEFAULTS,
    SUPERVISION_RANGES,
    VIRTUAL_NEIGHBORS,
    network_options,
)
from .coordinator import parse_nodes
from .dhcp_discovery import preview as dhcp_preview
from .discovery import EXCLUDED_DEVICES, candidates, device_macs, router_trackers, suggested_sources, tracker_matches
from .event import record_change
from .lifecycle import ENTITY_FIELDS
from .measurements import MEASUREMENTS
from .models import MAX_CONNECTIVITY_MAX_AGE, Source
from .organization import missing_organization
from .address_plan import ASSIGNMENTS, without_ranges
from .ports import without_switch_ports
from .provider_settings import DISABLED_SOURCES, source_catalog
from .source_repairs import REPAIR_TARGET
from .sources import is_kuma_status
from .transfer import NODE, configuration, export_yaml, full_backup, import_backup, kept_options, parse_backup, prepare_import, recovery_store
from .tree_yaml import keyed
from .wan import MAX_LINE_ENTITIES, WAN_AGES, WAN_FIELDS, WAN_LINE

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry, ConfigFlowResult
    from homeassistant.core import HomeAssistant


_LOGGER = logging.getLogger(__name__)


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if user_input is not None:
            _LOGGER.debug("Configuration flow confirmed for a new topology")
            return self.async_create_entry(title=await async_display_name(self.hass), data={"nodes": []})
        _LOGGER.debug("Opened Network Center configuration form")
        return self.async_show_form(step_id="user")

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> TopologyOptions:
        return TopologyOptions()


# The equipment form in sections, in this order; the first two open. Each field belongs to
# one section. Wi-Fi radios appear for access points, routers and gateways, for a new record,
# and whenever the record already sets one of them. The Wi-Fi client section leaves a switch
# and a wired record that set none of its fields, and the alerts leave an observed record.
NODE_SECTIONS: dict[str, tuple[str, ...]] = {
    "identity": ("name", "node_type", "area_id", "label_ids", "icon", "family", "device_id", "is_root"),
    "position": ("parent_id", "link", "speed_mbps", "link_confirmed"),
    "presence": ("state_entity", "state_source", "connectivity_max_age", "mac_addresses", "ip", "ip_assignment", "unmanaged",
                 "router_tracker", "tracker_router_id",
                 "grace_period", "sleepy", "expected_checkin_interval", "checkin_tolerance", "strict"),
    "services": ("service_entities", "kuma_mode"),
    "measurements": ("power_switch", "power_sensor", "traffic_sensor"),
    "alerts": ("importance", "absence_alert_minutes", "absence_notify_recovery", "absence_notify_target"),
    "wifi": ("ssid_entity", "usual_ssid", "bssid_entity", "access_point_unknown"),
    "radios": ("broadcast_ssids", "radio_bssids", "reported_ap_name", "network_max_age", "wifi_subnets", "lan_subnets"),
}
OPEN_SECTIONS = ("identity", "position")
RADIO_TYPES = ("access_point", "router", "gateway")


def flatten_sections(user_input: dict[str, Any]) -> dict[str, Any]:
    """The values of a sectioned form as one mapping, as the record stores them."""
    flat: dict[str, Any] = {}
    for key, value in user_input.items():
        if key in NODE_SECTIONS and isinstance(value, dict):
            flat.update(value)
        else:
            flat[key] = value
    return flat


# Option steps the panel may open directly from Administration (see open_equipment_options).
PANEL_STEPS = ("add_node", "detect_trackers", "dhcp_preview", "discover", "discovery_exclusions", "remove_node", "restore_settings")


def strands_clients(original: Mapping[str, Any], proposed: Mapping[str, Any], records: Mapping[str, Mapping[str, Any]]) -> bool:
    """Whether an edit takes the router role from an equipment other records are on the network of.

    The clients it reports, or that are assigned to it, would be left on the network of no
    router: the form refuses the edit and says to attach them to another router first.
    """
    node_id = proposed.get("node_id")
    return (original.get("node_type") in ("gateway", "router") and proposed.get("node_type", "device") not in ("gateway", "router")
            and any(record.get(field) == node_id for uid, record in records.items() if uid != node_id
                    for field in ("assigned_router_id", "tracker_router_id")))


class TopologyOptions(config_entries.OptionsFlow):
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

    async def async_step_dhcp_preview(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self.config_entry
        if "dhcp" not in self.hass.config.components or "dhcp" in entry.options.get(DISABLED_SOURCES, ()):
            return self.async_abort(reason="configuration_changed")
        records = entry.data.get("nodes", [])
        matches, counts = dhcp_preview(self.hass, records, entry.options.get(EXCLUDED_DEVICES, ()), entry.options.get(DISABLED_SOURCES, ()))
        totals = {key: str(counts[key]) for key in ("ambiguous", "unmatched", "unavailable")}
        if user_input is not None:
            node = user_input["node_id"]
            match = matches.get(node)
            if not match or match != getattr(self, "dhcp_matches", {}).get(node):
                _LOGGER.warning("Rejected obsolete DHCP association preview")
                return self.async_abort(reason="configuration_changed")
            updated = [{**r, "device_id": match.device_id} if r["node_id"] == node else r for r in records]
            try:
                self._apply_graph(updated, entry.data.get("observer_node_id"))
            except ValueError:
                return self.async_abort(reason="configuration_changed")
            _LOGGER.info("Confirmed one DHCP registry association")
            return self.async_create_entry(title="", data=dict(entry.options))
        self.dhcp_matches = matches
        _LOGGER.debug("DHCP preview: eligible=%d, ambiguous=%d, unmatched=%d, unavailable=%d",
                      len(matches), counts["ambiguous"], counts["unmatched"], counts["unavailable"])
        if not matches:
            return self.async_abort(reason="dhcp_no_matches", description_placeholders=totals)
        choices = [{"value": m.node_id, "label": m.label} for m in sorted(matches.values(), key=lambda m: m.label.casefold())]
        return self.async_show_form(step_id="dhcp_preview", description_placeholders=totals,
                                    data_schema=vol.Schema({vol.Required("node_id"): _select(choices)}))

    def _discovered(self, *, include_excluded: bool = False) -> dict[str, dict[str, Any]]:
        topology = parse_nodes(self.config_entry.data.get("nodes", []))
        excluded = {r["device_id"] for r in self.config_entry.data.get("nodes", ()) if r.get("device_id")}
        if not include_excluded:
            excluded.update(self.config_entry.options.get(EXCLUDED_DEVICES, ()))
        return {item["device_id"]: item for item in candidates(self.hass, topology, excluded, self.config_entry.options.get(DISABLED_SOURCES, ()))}

    def _trackers(self) -> dict[str, Any]:
        return router_trackers(self.hass, self.config_entry.data.get("nodes", []),
                               self.config_entry.options.get(EXCLUDED_DEVICES, ()), self.config_entry.options.get(DISABLED_SOURCES, ()))

    async def async_step_detect_trackers(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        trackers = self._trackers()
        if not trackers:
            return self.async_abort(reason="configuration_changed")
        if user_input is not None:
            self.selected_tracker = user_input["router_tracker"]
            if self.selected_tracker not in trackers:
                return self.async_abort(reason="configuration_changed")
            return await self.async_step_tracker_target()
        choices = [{"label": f"{device.name_by_user or device.name or entity} ({entity})", "value": entity}
                   for entity, (_, device) in trackers.items()]
        return self.async_show_form(step_id="detect_trackers", data_schema=vol.Schema({
            vol.Required("router_tracker"): _select(sorted(choices, key=lambda x: x["label"].casefold())),
        }))

    async def async_step_tracker_target(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        match = self._trackers().get(self.selected_tracker)
        if not match:
            return self.async_abort(reason="configuration_changed")
        entry, device = match
        records = self.config_entry.data.get("nodes", [])
        known, names, sources = tracker_matches(self.hass, entry, device, records)
        choices = [{"label": r["name"], "value": r["node_id"]} for r in records
                   if not r.get("router_tracker") and (not known or r["node_id"] in known)]
        routers = [{"label": r["name"], "value": r["node_id"]} for r in records
                  if r.get("node_type") in ("router", "gateway")]
        if not routers or (known and not choices):
            return self.async_abort(reason="configuration_changed")
        if user_input is not None:
            target = user_input.get("node_id")
            router = user_input["tracker_router_id"]
            if (target == router or router not in {r["value"] for r in routers}
                    or (known and not target) or (target and target not in {r["value"] for r in choices})):
                return self.async_abort(reason="configuration_changed")
            self.node_id = target
            self.discovery_id = None
            self.original = next((r for r in records if r["node_id"] == target), {})
            self.tracker_device_id = device.id
            self.tracker_defaults = {"router_tracker": entry.entity_id, "tracker_router_id": router}
            if not self.original.get("device_id"):
                self.tracker_defaults["device_id"] = device.id
            if not self.original:
                self.tracker_defaults.update(suggested_sources(self.hass, device.id, self.config_entry.options.get(DISABLED_SOURCES, ())))
                self.tracker_defaults["name"] = device.name_by_user or device.name or entry.entity_id
            if device.area_id and not self.original.get("area_id"):
                self.tracker_defaults["area_id"] = device.area_id
            return await self.async_step_node()
        fields: dict[Any, Any] = {vol.Required("tracker_router_id"): _select(routers)}
        if choices:
            fields[(vol.Required if known else vol.Optional)("node_id")] = _select(choices)
        defaults = {}
        preferred = known or names
        if len(preferred) == 1 and preferred[0] in {r["value"] for r in choices}:
            defaults["node_id"] = preferred[0]
        if len(sources) == 1:
            defaults["tracker_router_id"] = sources[0]
        _LOGGER.debug("Tracker discovery preview: identity_matches=%d, name_matches=%d, reporting_routers=%d",
                      len(known), len(names), len(sources))
        return self.async_show_form(step_id="tracker_target",
                                   data_schema=self.add_suggested_values_to_schema(vol.Schema(fields), defaults))

    async def async_step_discovery_exclusions(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        current = self.config_entry.options
        excluded = set(current.get(EXCLUDED_DEVICES, ()))
        if user_input is not None:
            if excluded != self.original_exclusions:
                _LOGGER.debug("Discovery exclusion update rejected: settings changed")
                return self.async_abort(reason="configuration_changed")
            updated = set(user_input.get(EXCLUDED_DEVICES, ()))
            if updated != excluded:
                _LOGGER.info("Discovery exclusions updated: added=%d, restored=%d",
                             len(updated - excluded), len(excluded - updated))
            return self.async_create_entry(title="", data={**current, EXCLUDED_DEVICES: sorted(updated)})

        self.original_exclusions = excluded
        labels = {device_id: item["name"] for device_id, item in self._discovered(include_excluded=True).items()}
        registry = dr.async_get(self.hass)
        for device_id in excluded - labels.keys():
            device = registry.async_get(device_id)
            labels[device_id] = (device.name_by_user or device.name or device_id) if device else device_id
        choices: list[selector.SelectOptionDict] = [{"label": labels[device_id], "value": device_id}
                   for device_id in sorted(labels, key=lambda value: (labels[value].casefold(), value))]
        schema = vol.Schema({
            vol.Optional(EXCLUDED_DEVICES): selector.SelectSelector({
                "options": choices, "multiple": True, "mode": selector.SelectSelectorMode.LIST,
            }),
        })
        return self.async_show_form(
            step_id="discovery_exclusions",
            data_schema=self.add_suggested_values_to_schema(schema, current),
        )

    async def async_step_discover(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        discovered = self._discovered()
        if user_input is not None:
            candidate = discovered.get(user_input["device_id"])
            if candidate is None:
                _LOGGER.debug("Discovery selection rejected: candidate is no longer eligible")
                return self.async_abort(reason="configuration_changed")
            self.node_id = None
            self.discovery_id = candidate["device_id"]
            sources = suggested_sources(self.hass, self.discovery_id, self.config_entry.options.get(DISABLED_SOURCES, ()))
            self.original = {"name": candidate["name"], "device_id": self.discovery_id, **sources}
            _LOGGER.debug("Prepared discovery form: suggested_measurements=%d, provider_suggested=%s, identity_conflict=%s",
                          len(sources) - ("state_source" in sources), "state_source" in sources,
                          candidate["identity_conflict"])
            return await self.async_step_node()
        if not discovered:
            return self.async_abort(reason="configuration_changed")
        options = [
            {"label": item["name"], "value": item["device_id"]}
            for item in discovered.values()
        ]
        return self.async_show_form(step_id="discover", data_schema=vol.Schema({
            vol.Required("device_id"): _select(options),
        }))

    def _node_choices(self, exclude: str | None = None) -> list[dict[str, str]]:
        return [
            {"label": node["name"], "value": node["node_id"]}
            for node in self.config_entry.data.get("nodes", [])
            if node["node_id"] != exclude
        ]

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
            vol.Required("node_id"): _select(self._node_choices()),
        }))

    async def async_step_remove_node(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="remove_node", data_schema=vol.Schema({
                vol.Required("node_id"): _select(self._node_choices()),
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
        blocked = {self.removing}
        records = keyed(records)
        topology = parse_nodes(records)
        for node_id in topology.order:
            if str(topology.nodes[node_id].parent_id) in blocked:
                blocked.add(str(node_id))
        parents = [item for item in self._node_choices() if item["value"] not in blocked]
        observer = entry.data.get("observer_node_id")
        if user_input is not None:
            parent = user_input.get("parent_id")
            if parent and parent not in {item["value"] for item in parents}:
                return self.async_abort(reason="configuration_changed")
            updated = [{**r, "parent_id": parent} if r.get("parent_id") == self.removing else r for r in records
                       if r["node_id"] != self.removing]
            updated = [{k: v for k, v in r.items() if k not in {"tracker_router_id", "router_tracker"}}
                       if r.get("tracker_router_id") == self.removing else r for r in updated]
            for record in updated:
                if record.get("assigned_router_id") == self.removing:
                    record.pop("assigned_router_id")
            try:
                self._apply_graph(updated, None if observer == self.removing else observer)
            except ValueError:
                return self.async_abort(reason="configuration_changed")
            _LOGGER.info("Removed topology node: direct_children=%d, observer_cleared=%s",
                         len(children), observer == self.removing)
            gone: dict[str, Any] = next((r for r in records if r["node_id"] == self.removing), {})
            record_change(self.hass, entry.entry_id, "equipment_removed", key=self.removing, name=gone.get("name", ""),
                          sources=["options"], node=self.removing)
            return self.async_create_entry(title="", data=dict(entry.options))
        return self.async_show_form(step_id="confirm_remove", data_schema=vol.Schema({
            vol.Optional("parent_id"): _select(parents),
        } if children and parents else {}), description_placeholders={
            "node": by_id[self.removing]["name"], "children": ", ".join(r["name"] for r in children) or "—",
            "observer": by_id[observer]["name"] if observer in by_id else "—",
        })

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
                                       if not is_kuma_status(registry.async_get(entity)))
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
            self.hass.config_entries.async_update_entry(entry, data={**entry.data, **graph}, options=options)
            runtime.update_topology(parse_nodes(graph["nodes"]), UUID(graph["observer_node_id"]) if graph["observer_node_id"] else None)
            _LOGGER.info("Restored configuration: nodes=%d, supervision=%s", len(graph["nodes"]), self.restore_options is not None)
            return self.async_create_entry(title="", data=options)

    def _fit_node_fields(self, fields: dict[Any, Any], has_parents: bool, has_routers: bool) -> None:
        """Drop the equipment form's fields that do not apply to this record or this way in."""
        if getattr(self, "selected_tracker", None):
            fields.pop(vol.Optional("router_tracker"))
            fields[vol.Required("router_tracker", default=self.selected_tracker)] = _select([self.selected_tracker])
        elif not has_routers:
            fields.pop(vol.Optional("tracker_router_id"))
            fields.pop(vol.Optional("router_tracker"))
        if self.discovery_id:
            fields.pop(vol.Optional("device_id"))
        if not has_parents:
            fields.pop(vol.Optional("parent_id"))
        # An equipment that is only observed has no importance to choose, and absence alerts
        # skip it: its alert settings stay as stored and are not offered.
        if self.original.get("importance") == "ignored":
            for key in NODE_SECTIONS["alerts"]:
                fields.pop(vol.Optional(key), None)
        # The sources of a Wi-Fi client are not offered to a switch nor to a record that
        # declares a wired link, unless the record already sets one.
        wifi = NODE_SECTIONS["wifi"]
        if ((self.original.get("node_type") == "switch" or self.original.get("link") == "wired")
                and not any(self.original.get(key) for key in wifi)):
            for key in wifi:
                fields.pop(vol.Optional(key), None)
        # Radio identities are offered to access points, routers and gateways, to a new record,
        # or to a record that already sets one.
        radios = NODE_SECTIONS["radios"]
        if (self.original and self.original.get("node_type", "device") not in RADIO_TYPES
                and not any(self.original.get(key) for key in radios)):
            for key in radios:
                fields.pop(vol.Optional(key), None)
        # Once the radios are described with their networks (the panel's window), the two
        # older lists no longer say everything: they are not offered, and the radios are kept.
        if "wifi_radios" in self.original:
            for key in ("broadcast_ssids", "radio_bssids"):
                fields.pop(vol.Optional(key), None)

    def _device_error(self, proposed: Mapping[str, Any], records: Mapping[str, Mapping[str, Any]], node_id: str) -> str | None:
        """Refuse an unknown Home Assistant device, or one another record already holds by id or MAC."""
        device_id = proposed.get("device_id")
        registry = dr.async_get(self.hass)
        device = registry.async_get(device_id) if device_id else None
        if device_id and device is None:
            return "unknown_device"
        if device is None or device_id == records.get(node_id, {}).get("device_id"):
            return None
        macs = device_macs(device, self.hass)
        linked = {node.get("device_id") for key, node in records.items() if key != node_id}
        if device_id in linked or any(
            macs & device_macs(existing, self.hass) for linked_id in linked if linked_id
            if (existing := registry.async_get(linked_id)) is not None
        ):
            return "duplicate_device"
        return None

    def _loses_tracker_presence(self, proposed: Mapping[str, Any]) -> bool:
        """Say whether linking another device leaves the record without the presence its adopted tracker gave.

        The tracker adopted with a record counts only while it belongs to the linked
        device. A record with a reachability entity or a declared router tracker keeps
        its presence whatever the link.
        """
        tracker = self.original.get("inventory_tracker")
        before = self.original.get("device_id")
        if (not tracker or not before or proposed.get("device_id") == before
                or proposed.get("state_entity") or proposed.get("router_tracker")):
            return False
        entry = er.async_get(self.hass).async_get(tracker)
        return entry is not None and entry.device_id == before

    def _binding_error(self, proposed: Mapping[str, Any], user_input: Mapping[str, Any], refused: bool) -> str | None:
        """Refuse bound entities that cannot play their role, or organisation references that are gone.

        ``refused`` says an earlier check already failed: the entity checks then wait for it to
        be corrected, while a missing area or label and a non-service monitor are still named.
        """
        error = None
        if proposed.get("router_tracker") and not proposed.get("tracker_router_id"):
            error = "router_required"
        if not refused and (state_entity := user_input.get("state_entity")) and not self._valid_node_connectivity(
            state_entity, proposed.get("state_source"),
        ):
            error = "incompatible_source"
        if missing_organization(self.hass, proposed):
            error = "missing_references"
        if any(not is_kuma_status(er.async_get(self.hass).async_get(entity))
               for entity in proposed.get("service_entities", [])):
            error = "incompatible_source"
        if not (refused or error) and any(not self._valid_source(user_input[key], role) for key, role in (
            ("power_sensor", "power"), ("power_switch", "switch"), ("traffic_sensor", "traffic"),
        ) if user_input.get(key)):
            error = "incompatible_source"
        return error

    async def async_step_node(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        parents = self._node_choices(self.node_id)
        router_ids = {r["node_id"] for r in self.config_entry.data.get("nodes", [])
                      if r.get("node_type") in ("router", "gateway") and r["node_id"] != self.node_id}
        unrelated_kuma_sensors = _unrelated_kuma_sensors(self.hass)
        fields = {
            vol.Required("name"): selector.TextSelector(),
            vol.Optional("area_id"): selector.AreaSelector(),
            vol.Optional("label_ids"): selector.LabelSelector(selector.LabelSelectorConfig(multiple=True)),
            vol.Optional("icon"): selector.IconSelector(),
            vol.Required("node_type", default="device"): _select(
                ["gateway", "router", "switch", "access_point", "server", "device", "observer"],
                translate=True,
            ),
            vol.Optional("is_root", default=False): selector.BooleanSelector(),
            vol.Optional("device_id"): selector.DeviceSelector(),
            vol.Optional("parent_id"): _select(parents),
            vol.Optional("link"): _select(["wired", "wifi", "mesh", "unknown"], translate=True),
            vol.Optional("speed_mbps"): selector.SelectSelector({"options": ["10", "100", "1000", "2500", "5000", "10000", "25000", "40000", "100000"], "custom_value": True, "mode": selector.SelectSelectorMode.DROPDOWN}),
            vol.Optional("link_confirmed", default=False): selector.BooleanSelector(),
            vol.Optional("family"): selector.TextSelector(),
            vol.Optional("ip"): selector.TextSelector(),
            vol.Optional("mac_addresses"): selector.TextSelector(selector.TextSelectorConfig(multiple=True)),
            vol.Optional("unmanaged", default=False): selector.BooleanSelector(),
            vol.Optional("ip_assignment", default="dynamic"): _select(list(ASSIGNMENTS), translate=True),
            vol.Optional("router_tracker"): _entity("device_tracker"),
            vol.Optional("tracker_router_id"): _select([p for p in parents if p["value"] in router_ids]),
            vol.Optional("ssid_entity"): _entity("sensor"),
            vol.Optional("usual_ssid"): selector.TextSelector(),
            vol.Optional("broadcast_ssids"): selector.TextSelector(selector.TextSelectorConfig(multiline=True)),
            vol.Optional("bssid_entity"): _entity("sensor"),
            vol.Optional("access_point_unknown", default=False): selector.BooleanSelector(),
            vol.Optional("radio_bssids"): selector.TextSelector(),
            vol.Optional("reported_ap_name"): selector.TextSelector(),
            vol.Optional("network_max_age"): _seconds(1, MAX_CONNECTIVITY_MAX_AGE),
            vol.Optional("wifi_subnets"): selector.TextSelector(),
            vol.Optional("lan_subnets"): selector.TextSelector(),
            vol.Optional("state_entity"): selector.EntitySelector(selector.EntitySelectorConfig(
                filter=[
                    {"domain": "binary_sensor", "device_class": "connectivity"},
                    {"domain": "sensor", "device_class": "enum", "integration": "uptime_kuma"},
                    # An MQTT device's own readings: their availability and freshness say
                    # whether it is still connected to the broker.
                    {"domain": "sensor", "integration": "mqtt"},
                    {"domain": "binary_sensor", "integration": "mqtt"},
                ],
                exclude_entities=unrelated_kuma_sensors,
            )),
            vol.Optional("state_source"): _select(["entity", "ping_entity", "uptime_kuma", "mqtt"], translate=True),
            vol.Optional("connectivity_max_age"): _seconds(1, MAX_CONNECTIVITY_MAX_AGE),
            vol.Optional("service_entities"): selector.EntitySelector(selector.EntitySelectorConfig(
                multiple=True, filter={"domain": "sensor", "integration": "uptime_kuma", "device_class": "enum"},
                exclude_entities=unrelated_kuma_sensors,
            )),
            vol.Optional("kuma_mode"): _select(["service", "reachability"], translate=True),
            vol.Optional("power_switch"): _entity("switch"),
            vol.Optional("power_sensor"): _entity("sensor"),
            vol.Optional("traffic_sensor"): _entity("sensor"),
            # Normal or critical: observation only is the tracking, chosen in the panel.
            vol.Optional("importance"): _select(["normal", "critical"], translate=True),
            vol.Optional("expected_checkin_interval"): _seconds(1, 604800),
            vol.Optional("checkin_tolerance"): _seconds(0, 604800),
            vol.Optional("sleepy", default=False): selector.BooleanSelector(),
            vol.Optional("strict", default=False): selector.BooleanSelector(),
            vol.Optional("absence_alert_minutes"): selector.NumberSelector(selector.NumberSelectorConfig(
                min=0, max=43200, step=1, mode=selector.NumberSelectorMode.BOX, unit_of_measurement="min",
            )),
            vol.Optional("absence_notify_recovery", default=False): selector.BooleanSelector(),
            vol.Optional("absence_notify_target"): _entity("notify"),
            vol.Optional("grace_period"): _seconds(0, 86400),
        }
        self._fit_node_fields(fields, bool(parents), bool(router_ids))
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = flatten_sections(user_input)
            if getattr(self, "selected_tracker", None):
                selected = self._trackers().get(self.selected_tracker)
                if not selected or selected[1].id != self.tracker_device_id:
                    return self.async_abort(reason="configuration_changed")
                if user_input.get("router_tracker") != self.selected_tracker:
                    return self.async_abort(reason="configuration_changed")
            if self.discovery_id and self.discovery_id not in self._discovered():
                _LOGGER.debug("Discovery import rejected: candidate already linked or no longer eligible")
                return self.async_abort(reason="configuration_changed")
            data = self.config_entry.data
            records = {node["node_id"]: node for node in data.get("nodes", [])}
            if self.node_id and records.get(self.node_id) != self.original:
                return self.async_abort(reason="configuration_changed")
            fields_names = {field.schema for field in fields}
            node_id = self.node_id or str(uuid4())
            proposed = {key: value for key, value in self.original.items() if key not in fields_names}
            proposed.update(user_input)
            # Ports are declared in the panel: the form keeps them, unless its answers make them
            # meaningless (another parent, a link that is no longer a cable, a role that is not a switch).
            if proposed.get("parent_id") != self.original.get("parent_id") or proposed.get("link") in ("wifi", "mesh"):
                proposed.pop("parent_port", None)
            without_switch_ports(proposed)
            # Address ranges are declared in the address plan: they leave with the role that owns a network.
            without_ranges(proposed)
            if proposed.get("ip_assignment") == "dynamic":
                proposed.pop("ip_assignment", None)
            if not proposed.get("parent_id"):
                proposed.pop("uplink_port", None)
            errors.update(_whole_numbers(proposed))
            errors.update(_normalized_macs(proposed))
            proposed["node_id"] = node_id
            if error := self._device_error(proposed, records, node_id):
                errors["base"] = error
            if error := self._binding_error(proposed, user_input, bool(errors)):
                errors["base"] = error
            if not errors and strands_clients(self.original, proposed, records):
                errors["base"] = "router_has_clients"
            # Said once: the same answer sent again goes on without that presence.
            linked = proposed.get("device_id") or ""
            if not errors and self._loses_tracker_presence(proposed) and getattr(self, "presence_warning", None) != linked:
                self.presence_warning = linked
                errors["base"] = "tracker_presence_lost"
            if not errors:
                try:
                    records[node_id] = NODE(proposed)
                    if len(records) > 1000:
                        raise ValueError("Too many nodes")
                    self._apply_graph(list(records.values()), data.get("observer_node_id"))
                except (ValueError, vol.Invalid):
                    errors["base"] = "invalid_topology"
                else:
                    _LOGGER.info("Topology configuration form applied: operation=%s",
                                 "adopt candidate" if self.discovery_id
                                 else "update node" if self.node_id else "add node")
                    self._journal_node(node_id, proposed, data.get("nodes", []))
                    return self.async_create_entry(title="", data=dict(self.config_entry.options))
            _LOGGER.warning("Topology configuration form rejected: reason=%s", next(iter(errors.values())))
        suggested = user_input if user_input is not None else {
            **self.original, **getattr(self, "tracker_defaults", {}),
            **({"speed_mbps": str(self.original["speed_mbps"])} if "speed_mbps" in self.original else {}),
        }
        grouped: dict[str, dict[Any, Any]] = {}
        for marker, validator in fields.items():
            name = next(key for key, names in NODE_SECTIONS.items() if marker.schema in names)
            grouped.setdefault(name, {})[marker] = validator
        schema = vol.Schema({
            vol.Required(name): section(vol.Schema(grouped[name]), {"collapsed": name not in OPEN_SECTIONS})
            for name in NODE_SECTIONS if name in grouped
        })
        return self.async_show_form(
            step_id="node",
            data_schema=self.add_suggested_values_to_schema(schema, {
                name: {key: suggested[key] for key in names if key in suggested}
                for name, names in NODE_SECTIONS.items() if name in grouped
            }),
            errors=errors,
        )

    def _journal_node(self, node_id: str, proposed: dict[str, Any], records: list[dict[str, Any]]) -> None:
        """Tell the Journal that a record was added, or moved under another parent."""
        entry_id = self.config_entry.entry_id
        if not self.node_id:
            record_change(self.hass, entry_id, "equipment_added", key=node_id, name=proposed["name"],
                          sources=["options"], node=node_id)
        elif self.original.get("parent_id") != proposed.get("parent_id"):
            names = {r["node_id"]: r["name"] for r in records}
            record_change(self.hass, entry_id, "equipment_moved", key=node_id, name=proposed["name"], sources=["options"],
                          node=node_id, before=names.get(self.original.get("parent_id") or ""),
                          after=names.get(proposed.get("parent_id") or ""))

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
        schema = vol.Schema({vol.Optional("observer_node_id"): _select(self._node_choices())})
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
                    _select(list(APPEARANCES), translate=True),
            }),
        )

    async def async_step_inventory_settings(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        options = self.config_entry.options
        if user_input is not None:
            _LOGGER.info("Updated inventory settings: include virtual ARP neighbors=%s", user_input[VIRTUAL_NEIGHBORS])
            values = {DISCOVERY_NOTIFY_TARGETS: [], DISABLED_SOURCES: [], **user_input}
            return self.async_create_entry(title="", data=network_options(options, values, dt_util.utcnow().timestamp()))
        return self.async_show_form(step_id="inventory_settings", data_schema=vol.Schema({
            vol.Optional(DISABLED_SOURCES, default=options.get(DISABLED_SOURCES, [])): selector.SelectSelector(
                selector.SelectSelectorConfig(multiple=True, options=[
                    selector.SelectOptionDict(value=row["key"], label=row["name"])
                    for row in source_catalog(self.hass, self.config_entry)])),
            vol.Optional(DISCOVERY_NOTIFY_TARGETS, default=options.get(DISCOVERY_NOTIFY_TARGETS, [])):
                selector.EntitySelector(selector.EntitySelectorConfig(domain="notify", multiple=True)),
            **{vol.Required(key, default=options.get(key, default)): selector.BooleanSelector()
               for key, default in NETWORK_CONTROLS.items()},
            vol.Required(VIRTUAL_NEIGHBORS, default=options.get(VIRTUAL_NEIGHBORS, False)): selector.BooleanSelector(),
        }))

    async def async_step_alert_rules(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose an equipment, network, HA area or label using stable registry IDs."""
        from homeassistant.helpers import area_registry as ar
        from homeassistant.helpers import label_registry as lr

        rules = self.config_entry.options.get("alert_rules", {})
        scopes = {}
        for node in self.config_entry.data.get("nodes", ()):
            scopes["device:" + node["node_id"]] = node["name"]
            if node.get("node_type") in {"router", "gateway"}:
                scopes["network:" + node["node_id"]] = "LAN · " + node["name"]
        for area in ar.async_get(self.hass).async_list_areas():
            scopes["area:" + area.id] = area.name
        for label in lr.async_get(self.hass).async_list_labels():
            scopes["label:" + label.label_id] = label.name
        for key in rules:
            scopes.setdefault(key, key)
        if user_input is not None:
            self.rule_key = user_input["scope"]
            self.prior_rule = rules.get(self.rule_key)
            return await self.async_step_edit_alert_rule()
        choices: list[selector.SelectOptionDict] = [{"value": key, "label": ("✓ " if key in rules else "") + name}
                   for key, name in sorted(scopes.items(), key=lambda item: (item[1].casefold(), item[0]))]
        return self.async_show_form(step_id="alert_rules", data_schema=vol.Schema({
            vol.Required("scope"): selector.SelectSelector(selector.SelectSelectorConfig(options=choices)),
        }))

    async def async_step_edit_alert_rule(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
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
            vol.Required("minutes", default=0): selector.NumberSelector(selector.NumberSelectorConfig(
                min=0, max=43200, step=1, mode=selector.NumberSelectorMode.BOX)),
            vol.Optional("target"): selector.EntitySelector(selector.EntitySelectorConfig(domain="notify")),
            vol.Optional("quiet_start"): selector.TimeSelector(),
            vol.Optional("quiet_end"): selector.TimeSelector(),
            vol.Required("recovery", default=False): selector.BooleanSelector(),
            vol.Required("connected", default=False): selector.BooleanSelector(),
            vol.Required("digest", default=False): selector.BooleanSelector(),
            vol.Optional("remove", default=False): selector.BooleanSelector(),
        }
        return self.async_show_form(step_id="edit_alert_rule", errors=errors,
            data_schema=self.add_suggested_values_to_schema(vol.Schema(fields), user_input or previous))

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
            saved[BACKBONE_IP_ALERT] = bool(user_input.get(BACKBONE_IP_ALERT))
            if target := user_input.get(BACKBONE_IP_ALERT_TARGET):
                saved[BACKBONE_IP_ALERT_TARGET] = target
            return self.async_create_entry(title="", data=saved)
        fields: dict[Any, Any] = {}
        for key, (low, high) in SUPERVISION_RANGES.items():
            fields[vol.Required(key, default=(user_input or options).get(key, SUPERVISION_DEFAULTS[key]))] = vol.All(
                selector.NumberSelector(selector.NumberSelectorConfig(min=low, max=high, step=1, mode=selector.NumberSelectorMode.BOX)),
                vol.Coerce(int))
        # The alert on a backbone address change: off by default; without a recipient it is a persistent notification.
        fields[vol.Required(BACKBONE_IP_ALERT, default=(user_input or options).get(BACKBONE_IP_ALERT) is True)] = selector.BooleanSelector()
        fields[vol.Optional(BACKBONE_IP_ALERT_TARGET)] = selector.EntitySelector(selector.EntitySelectorConfig(domain="notify"))
        suggested = {BACKBONE_IP_ALERT_TARGET: (user_input or options).get(BACKBONE_IP_ALERT_TARGET)}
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
            vol.Optional(field): _entity("binary_sensor", device_class="connectivity")
            if role == "connectivity" else _entity("sensor")
            for role, field in WAN_FIELDS.items()
        }
        # Line measurements are shown as Home Assistant formats them; any sensor fits.
        fields[vol.Optional(WAN_LINE)] = selector.EntitySelector(selector.EntitySelectorConfig(
            filter={"domain": ["sensor", "binary_sensor"]}, multiple=True))
        fields.update({vol.Required(key, default=value): _seconds(1, 604800)
                       for key, value in WAN_AGES.items()})
        return self.async_show_form(
            step_id="wan",
            data_schema=self.add_suggested_values_to_schema(vol.Schema(fields), user_input or self.config_entry.options),
            errors=errors,
        )

    def _invalid_line_entities(self, entity_ids: Sequence[str]) -> list[str]:
        """Return line measurements that are unknown, too many, or produced by Network Center itself."""
        registry = er.async_get(self.hass)
        invalid = []
        for entity_id in entity_ids:
            entry = registry.async_get(entity_id)
            if (entry is not None and entry.platform == DOMAIN) or (entry is None and self.hass.states.get(entity_id) is None):
                invalid.append(entity_id)
        if len(entity_ids) > MAX_LINE_ENTITIES:
            invalid.extend(entity_ids[MAX_LINE_ENTITIES:])
        return invalid

    def _valid_node_connectivity(self, entity_id: str, source: str | None) -> bool:
        entry = er.async_get(self.hass).async_get(entity_id)
        if entry is not None and entry.platform == "mqtt" and source in (None, Source.MQTT):
            return entity_id.partition(".")[0] in ("sensor", "binary_sensor")
        if not entity_id.startswith("sensor."):
            return source != Source.MQTT and self._valid_source(entity_id, "connectivity")
        return is_kuma_status(entry) and source in (None, Source.KUMA)

    def _valid_source(self, entity_id: str, role: str) -> bool:
        domain = {"connectivity": "binary_sensor", "switch": "switch"}.get(role, "sensor")
        if entity_id.partition(".")[0] != domain:
            return False
        entry = er.async_get(self.hass).async_get(entity_id)
        if entry is not None and entry.platform == DOMAIN:
            return False
        state = self.hass.states.get(entity_id)
        if state is None:
            return entry is not None
        if role == "connectivity":
            return state.attributes.get("device_class") == "connectivity"
        if role == "switch":
            return True
        unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        return unit in MEASUREMENTS[role][0].VALID_UNITS or (
            state.state in ("unknown", "unavailable") and unit is None
        )

    def _apply_graph(self, records: list[dict[str, Any]], raw_observer: str | None) -> None:
        entry = self.config_entry
        records = keyed(records)
        topology = parse_nodes(records)
        observer = UUID(raw_observer) if raw_observer else None
        if observer is not None and observer not in topology.nodes:
            raise ValueError("Unknown observer")
        runtime = getattr(entry, "runtime_data", None)
        if runtime is not None and (entry.state is not ConfigEntryState.LOADED or runtime.import_lock.locked()):
            raise ValueError("Configuration update already in progress")
        self.hass.config_entries.async_update_entry(entry, data={
            **entry.data, "nodes": records, "observer_node_id": raw_observer,
        })
        if runtime is not None:
            runtime.update_topology(topology, observer)


def _normalized_macs(proposed: dict[str, Any]) -> dict[str, str]:
    """Write typed MAC addresses the way records hold them (lower case, colons); name the field on a bad one."""
    typed = [value.strip() for value in proposed.get("mac_addresses") or () if value.strip()]
    if not typed:
        proposed.pop("mac_addresses", None)
        return {}
    macs = []
    for value in typed:
        digits = re.sub(r"[:.\-\s]", "", value).lower()
        if not re.fullmatch(r"[0-9a-f]{12}", digits) or int(digits[:2], 16) & 1 or digits == "0" * 12:
            return {"mac_addresses": "invalid_mac"}
        macs.append(":".join(digits[i:i + 2] for i in range(0, 12, 2)))
    proposed["mac_addresses"] = sorted(dict.fromkeys(macs))
    return {}


def _whole_numbers(proposed: dict[str, Any]) -> dict[str, str]:
    """Turn the absence delay and the declared speed into integers; return the form errors."""
    errors = {}
    if "absence_alert_minutes" in proposed:
        delay = proposed["absence_alert_minutes"]
        if int(delay) != delay:
            errors["base"] = "invalid_topology"
        else:
            proposed["absence_alert_minutes"] = int(delay)
    if "speed_mbps" in proposed:
        speed = str(proposed["speed_mbps"])
        if proposed.get("link") != "wired" or not speed.isascii() or not speed.isdecimal() or len(speed) > 8 or not 1 <= int(speed) <= 10000000:
            errors["speed_mbps"] = "invalid_speed"
        else:
            proposed["speed_mbps"] = int(speed)
    return errors


def _unrelated_kuma_sensors(hass: HomeAssistant) -> list[str]:
    """Uptime Kuma sensors that are not a monitor status: kept out of the connectivity choices."""
    return [entry.entity_id for entry in er.async_get(hass).entities.values()
            if entry.platform == "uptime_kuma" and entry.domain == "sensor" and not is_kuma_status(entry)]


def _select(options: Sequence[Any], *, translate: bool = False) -> selector.SelectSelector:
    config = selector.SelectSelectorConfig(options=options, mode=selector.SelectSelectorMode.DROPDOWN)
    if translate:
        config["translation_key"] = "node"
    return selector.SelectSelector(config)


def _entity(domain: str, **filters: Any) -> selector.EntitySelector:
    return selector.EntitySelector(selector.EntitySelectorConfig(filter=cast(
        "selector.EntityWithDeviceFilterSelectorConfig", {"domain": domain, **filters})))


def _seconds(minimum: int, maximum: int) -> Any:
    return vol.All(vol.Coerce(int), vol.Range(min=minimum, max=maximum))
