"""The discovery steps of the options flow: DHCP leases, router trackers, registry devices and their exclusions."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import probatio as vol
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import selector

from ..inventory.dhcp_discovery import preview as dhcp_preview
from ..inventory.discovery import EXCLUDED_DEVICES, candidates, router_trackers, suggested_sources, tracker_matches
from ..model.topology import parse_nodes
from ..sources.provider_settings import DISABLED_SOURCES
from .flow_base import FlowBase, select_field

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigFlowResult

_LOGGER = logging.getLogger(__name__)


class DiscoverySteps(FlowBase):
    """The ways into the equipment form that start from what Home Assistant already knows."""

    # State carried from one discovery step to the next, and to the equipment form.
    node_id: str | None
    discovery_id: str | None
    original: dict[str, Any]
    original_exclusions: set[str]
    dhcp_matches: dict[str, Any]
    selected_tracker: str
    tracker_device_id: str
    tracker_defaults: dict[str, Any]

    if TYPE_CHECKING:
        # Defined by the equipment form, which these steps lead to.
        async def async_step_node(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult: ...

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
                                    data_schema=vol.Schema({vol.Required("node_id"): select_field(choices)}))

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
            vol.Required("router_tracker"): select_field(sorted(choices, key=lambda x: x["label"].casefold())),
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
        fields: dict[Any, Any] = {vol.Required("tracker_router_id"): select_field(routers)}
        if choices:
            fields[(vol.Required if known else vol.Optional)("node_id")] = select_field(choices)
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
            vol.Required("device_id"): select_field(options),
        }))
