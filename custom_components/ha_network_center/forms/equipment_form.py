"""The equipment form of the options flow: its sections, its checks and its step.

Mixed into the options flow, which keeps the steps that lead to it (choosing, adding or
discovering an equipment) and the helpers it shares with the other steps.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Collection, Mapping
from ipaddress import IPv4Network
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import probatio as vol
from homeassistant.data_entry_flow import section
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector

from ..connectors import CONNECTORS, connector
from ..const import CATALOG_LANGUAGES, DOMAIN
from ..model.address_plan import ASSIGNMENTS, without_ranges
from ..model.alert_rules import DEFAULT_SCOPE
from ..model.document import NODE
from ..model.link_detection import INFRASTRUCTURE_ROLES, current_link
from ..model.models import MAX_CONNECTIVITY_MAX_AGE, Source
from ..model.ports import without_switch_ports
from ..model.tree_yaml import meaning
from ..sources.organization import missing_organization
from ..sources.presence import is_monitor_status
from ..sources.registry import device_macs
from ..storage.journal import record_change
from .flow_base import FlowBase, entity_field, seconds_field, select_field, with_durations

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigFlowResult
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

# The fields typed as a duration and kept in seconds.
DURATION_FIELDS = ("network_max_age", "connectivity_max_age", "expected_checkin_interval", "checkin_tolerance", "grace_period")

# The equipment form in sections, each field in one, in the order they are read; the first two open.
# What does not concern a record is not asked, unless it already sets it: a radio of its own for
# network equipment, whose radios are declared in the panel, or for what hangs from a cable; a
# network served for what is no network equipment; an alert for what is only observed.
NODE_SECTIONS: dict[str, tuple[str, ...]] = {
    "identity": ("name", "node_type", "area_id", "label_ids", "family", "icon", "device_id"),
    "position": ("is_root", "parent_id", "link", "speed_mbps", "link_confirmed"),
    "addresses": ("mac_addresses", "ip", "ip_assignment", "unmanaged"),
    "presence": ("state_entity", "state_source", "strict", "connectivity_max_age",
                 "router_tracker", "tracker_router_id", "network_max_age",
                 "grace_period", "sleepy", "expected_checkin_interval", "checkin_tolerance"),
    "services": ("service_entities", "kuma_mode"),
    "measurements": ("power_switch", "power_sensor", "traffic_sensor"),
    "alerts": ("importance", "absence_alert_minutes", "absence_notify_recovery", "absence_notify_target"),
    "wifi": ("ssid_entity", "usual_ssid", "bssid_entity", "access_point_unknown"),
    "served": ("reported_ap_name", "lan_subnets", "wifi_subnets"),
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


def strands_clients(original: Mapping[str, Any], proposed: Mapping[str, Any], records: Mapping[str, Mapping[str, Any]]) -> bool:
    """Whether an edit takes the router role from an equipment other records are on the network of.

    The clients it reports, or that are assigned to it, would be left on the network of no
    router: the form refuses the edit and says to attach them to another router first.
    """
    node_id = proposed.get("node_id")
    return (original.get("node_type") in ("gateway", "router") and proposed.get("node_type", "device") not in ("gateway", "router")
            and any(record.get(field) == node_id for uid, record in records.items() if uid != node_id
                    for field in ("assigned_router_id", "tracker_router_id")))


class EquipmentForm(FlowBase):
    """The step that adds or edits one equipment, with the checks of its answers."""

    # State carried from the steps that lead to the form.
    node_id: str | None
    discovery_id: str | None
    original: dict[str, Any]
    selected_tracker: str
    tracker_device_id: str
    tracker_defaults: dict[str, Any]
    presence_warning: str
    # The fields this form has shown. One that holds a value stays when the form is shown again,
    # whatever the record became meanwhile: an answer is never dropped out of sight.
    shown_fields: frozenset[str] = frozenset()

    if TYPE_CHECKING:
        # Defined by the discovery steps, which lead to this form.
        def _discovered(self, *, include_excluded: bool = False) -> dict[str, dict[str, Any]]: ...
        def _trackers(self) -> dict[str, Any]: ...

    def _fit_node_fields(self, fields: dict[Any, Any], has_parents: bool, has_routers: bool, answers: Mapping[str, Any]) -> None:
        """Drop the equipment form's fields that do not apply to this record or this way in, but for those already shown that hold a value."""
        kept = {field for field in self.shown_fields if _said(field, answers.get(field)) or _said(field, self.original.get(field))}
        if getattr(self, "selected_tracker", None):
            fields.pop(vol.Optional("router_tracker"))
            fields[vol.Required("router_tracker", default=self.selected_tracker)] = select_field([self.selected_tracker])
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
            for key in set(NODE_SECTIONS["alerts"]) - (kept - {"importance"}):
                fields.pop(vol.Optional(key), None)
        # The sources of a Wi-Fi client are not offered to network equipment nor to a record that
        # declares a wired link, unless the record already sets one.
        role = self.original.get("node_type", "device")
        wifi = NODE_SECTIONS["wifi"]
        if ((role in INFRASTRUCTURE_ROLES or self.original.get("link") == "wired")
                and not any(self.original.get(key) for key in wifi)):
            for key in set(wifi) - kept:
                fields.pop(vol.Optional(key), None)
        # What a record serves is asked of access points, routers and gateways, of a new record,
        # or of a record that already sets it; a local network, of routers and gateways only.
        served = NODE_SECTIONS["served"]
        if self.original and role not in RADIO_TYPES and not any(self.original.get(key) for key in served):
            for key in set(served) - kept:
                fields.pop(vol.Optional(key), None)
        if self.original and role == "access_point" and not self.original.get("lan_subnets") and "lan_subnets" not in kept:
            fields.pop(vol.Optional("lan_subnets"), None)

    def _parent_choices(self) -> list[dict[str, str]]:
        """The records this one can hang from: neither itself nor one of its own branch, which would make a loop."""
        branch = {self.node_id} if self.node_id else set()
        below: dict[str | None, list[str]] = {}
        for record in self.config_entry.data.get("nodes", []):
            below.setdefault(record.get("parent_id"), []).append(record["node_id"])
        reached = list(branch)
        for node_id in reached:
            reached.extend(below.get(node_id, ()))
        return [choice for choice in self._node_choices() if choice["value"] not in reached]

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

    def _binding_errors(self, proposed: Mapping[str, Any], user_input: Mapping[str, Any]) -> dict[str, str]:
        """The bound entities that cannot play their role, and the organisation references that are gone, each by its field."""
        errors: dict[str, str] = {}
        if proposed.get("router_tracker") and not proposed.get("tracker_router_id"):
            errors["tracker_router_id"] = "router_required"
        if (state_entity := user_input.get("state_entity")) and not self._valid_node_connectivity(state_entity, proposed.get("state_source")):
            errors["state_entity"] = "incompatible_source"
        for field in ("area_id", "label_ids"):
            if missing_organization(self.hass, {field: proposed[field]} if field in proposed else {}):
                errors[field] = "missing_references"
        if any(not is_monitor_status(er.async_get(self.hass).async_get(entity)) for entity in proposed.get("service_entities", [])):
            errors["service_entities"] = "incompatible_source"
        for field, role in (("power_sensor", "power"), ("power_switch", "switch"), ("traffic_sensor", "traffic")):
            if user_input.get(field) and not self._valid_source(user_input[field], role):
                errors[field] = "incompatible_source"
        return errors

    def _node_fields(self, parents: list[dict[str, str]], router_ids: set[str]) -> dict[Any, Any]:
        """Every field the equipment form knows, before those that do not apply to this record are dropped."""
        unrelated_sensors = _unrelated_monitor_sensors(self.hass)
        return {
            vol.Required("name"): selector.TextSelector(),
            vol.Optional("area_id"): selector.AreaSelector(),
            vol.Optional("label_ids"): selector.LabelSelector(selector.LabelSelectorConfig(multiple=True)),
            vol.Optional("icon"): selector.IconSelector(),
            vol.Required("node_type", default="device"): select_field(
                ["gateway", "router", "switch", "access_point", "server", "device", "observer"],
                translate=True,
            ),
            vol.Optional("is_root", default=False): selector.BooleanSelector(),
            vol.Optional("device_id"): selector.DeviceSelector(),
            vol.Optional("parent_id"): select_field(parents),
            vol.Optional("link"): select_field(["wired", "wifi", "mesh", "unknown"], translate=True),
            vol.Optional("speed_mbps"): selector.SelectSelector({"options": ["10", "100", "1000", "2500", "5000", "10000", "25000", "40000", "100000"], "custom_value": True, "mode": selector.SelectSelectorMode.DROPDOWN}),
            vol.Optional("link_confirmed", default=False): selector.BooleanSelector(),
            vol.Optional("family"): selector.TextSelector(),
            vol.Optional("ip"): selector.TextSelector(),
            vol.Optional("mac_addresses"): selector.TextSelector(selector.TextSelectorConfig(multiple=True)),
            vol.Optional("unmanaged", default=False): selector.BooleanSelector(),
            vol.Optional("ip_assignment", default="dynamic"): select_field(list(ASSIGNMENTS), translate=True),
            vol.Optional("router_tracker"): entity_field("device_tracker"),
            vol.Optional("tracker_router_id"): select_field([p for p in parents if p["value"] in router_ids]),
            vol.Optional("ssid_entity"): entity_field("sensor"),
            vol.Optional("usual_ssid"): selector.TextSelector(),
            vol.Optional("bssid_entity"): entity_field("sensor"),
            vol.Optional("access_point_unknown", default=False): selector.BooleanSelector(),
            vol.Optional("reported_ap_name"): selector.TextSelector(selector.TextSelectorConfig(multiline=True)),
            vol.Optional("network_max_age"): seconds_field(1, MAX_CONNECTIVITY_MAX_AGE),
            vol.Optional("wifi_subnets"): selector.TextSelector(),
            vol.Optional("lan_subnets"): selector.TextSelector(),
            vol.Optional("state_entity"): selector.EntitySelector(selector.EntitySelectorConfig(
                filter=[
                    {"domain": "binary_sensor", "device_class": "connectivity"},
                    *_monitor_filters(),
                    # An MQTT device's own readings: their availability and freshness say
                    # whether it is still connected to the broker.
                    {"domain": "sensor", "integration": "mqtt"},
                    {"domain": "binary_sensor", "integration": "mqtt"},
                ],
                exclude_entities=unrelated_sensors,
            )),
            vol.Optional("state_source"): select_field(
                [source.value for source in (Source.CONNECTIVITY_ENTITY, Source.PING_ENTITY, Source.KUMA, Source.MQTT)], translate=True),
            vol.Optional("connectivity_max_age"): seconds_field(1, MAX_CONNECTIVITY_MAX_AGE),
            vol.Optional("service_entities"): selector.EntitySelector(selector.EntitySelectorConfig(
                multiple=True, filter=_monitor_filters(),
                exclude_entities=unrelated_sensors,
            )),
            vol.Optional("kuma_mode"): select_field(["service", "reachability"], translate=True),
            vol.Optional("power_switch"): entity_field("switch"),
            vol.Optional("power_sensor"): entity_field("sensor"),
            vol.Optional("traffic_sensor"): entity_field("sensor"),
            # Normal or critical: observation only is the tracking, chosen in the panel.
            vol.Optional("importance"): select_field(["normal", "critical"], translate=True),
            vol.Optional("expected_checkin_interval"): seconds_field(1, 604800),
            vol.Optional("checkin_tolerance"): seconds_field(0, 604800),
            vol.Optional("sleepy", default=False): selector.BooleanSelector(),
            vol.Optional("strict", default=False): selector.BooleanSelector(),
            vol.Optional("absence_alert_minutes"): selector.NumberSelector(selector.NumberSelectorConfig(
                min=0, max=43200, step=1, mode=selector.NumberSelectorMode.BOX, unit_of_measurement="min",
            )),
            vol.Optional("absence_notify_recovery", default=False): selector.BooleanSelector(),
            vol.Optional("absence_notify_target"): entity_field("notify"),
            vol.Optional("grace_period"): seconds_field(0, 86400),
        }

    def _way_in_gone(self, user_input: Mapping[str, Any]) -> bool:
        """Whether what led to the form no longer holds: the router's tracker that was chosen, or the candidate that was discovered."""
        if getattr(self, "selected_tracker", None):
            selected = self._trackers().get(self.selected_tracker)
            if not selected or selected[1].id != self.tracker_device_id:
                return True
            if user_input.get("router_tracker") != self.selected_tracker:
                return True
        if self.discovery_id and self.discovery_id not in self._discovered():
            _LOGGER.debug("Discovery import rejected: candidate already linked or no longer eligible")
            return True
        return False

    def _proposed(self, user_input: Mapping[str, Any], offered: set[str]) -> dict[str, Any]:
        """The record as the answers leave it: what the form does not offer is kept, what the answers make meaningless leaves."""
        proposed = {key: value for key, value in self.original.items() if key not in offered}
        proposed.update(user_input)
        # Ports are declared in the panel: the form keeps them, unless its answers make them
        # meaningless (another parent, a link that is no longer a cable, a role that is not a switch).
        if proposed.get("parent_id") != self.original.get("parent_id") or proposed.get("link") in ("wifi", "mesh"):
            proposed.pop("parent_port", None)
        # Another parent or a declared link answers the question of the link: it may be asked again.
        if proposed.get("parent_id") != self.original.get("parent_id") or proposed.get("link", "unknown") != "unknown":
            proposed.pop("link_unknown", None)
        without_switch_ports(proposed)
        # Address ranges are declared in the address plan: they leave with the role that owns a network.
        without_ranges(proposed)
        if proposed.get("ip_assignment") == "dynamic":
            proposed.pop("ip_assignment", None)
        if not proposed.get("parent_id"):
            proposed.pop("uplink_port", None)
        return proposed

    def _answer_errors(self, proposed: dict[str, Any], user_input: Mapping[str, Any], records: Mapping[str, Mapping[str, Any]],
                       node_id: str, offered: Collection[str]) -> dict[str, str]:
        """What the answers are refused for, each by its field; the numbers and the MAC addresses typed are written as records hold them.

        What is wrong with a field the form does not show is said of the whole form: the tree refuses the record.
        """
        errors = {**_whole_numbers(proposed), **_normalized_macs(proposed)}
        proposed["node_id"] = node_id
        if error := self._device_error(proposed, records, node_id):
            errors["device_id"] = error
        errors = {**_declaration_errors(proposed), **errors, **self._binding_errors(proposed, user_input)}
        if not errors and strands_clients(self.original, proposed, records):
            errors["node_type"] = "router_has_clients"
        # Said once: the same answer sent again goes on without that presence.
        linked = proposed.get("device_id") or ""
        if not errors and self._loses_tracker_presence(proposed) and getattr(self, "presence_warning", None) != linked:
            self.presence_warning = linked
            errors["device_id"] = "tracker_presence_lost"
        return {field if field in offered else "base": error if field in offered or error != "invalid_value" else "invalid_topology"
                for field, error in errors.items()}

    def _save_node(self, node_id: str, proposed: dict[str, Any], records: dict[str, Any], data: Mapping[str, Any]) -> bool:
        """Write the record among the others and tell the Journal; False when the tree refuses it, nothing being written."""
        try:
            records[node_id] = NODE(proposed)
            if len(records) > 1000:
                raise ValueError("Too many nodes")
            self._apply_graph(list(records.values()), data.get("observer_node_id"))
        except (ValueError, vol.Invalid):
            return False
        _LOGGER.info("Equipment form applied: operation=%s",
                     "adopt candidate" if self.discovery_id
                     else "update node" if self.node_id else "add node")
        self._journal_node(node_id, proposed, data.get("nodes", []))
        return True

    async def _show_node(self, fields: dict[Any, Any], answered: dict[str, Any] | None, errors: dict[str, str]) -> ConfigFlowResult:
        """The form in its sections, filled with what is kept or with the answers that were refused."""
        # What is kept, and what a refused answer holds, are seconds: the duration fields show them as durations.
        suggested = with_durations(answered if answered is not None else {
            **self.original, **getattr(self, "tracker_defaults", {}),
            **({"speed_mbps": str(self.original["speed_mbps"])} if "speed_mbps" in self.original else {}),
        }, DURATION_FIELDS)
        grouped: dict[str, dict[Any, Any]] = {}
        markers = {marker.schema: marker for marker in fields}
        for name, names in NODE_SECTIONS.items():
            if offered := {markers[field]: fields[markers[field]] for field in names if field in markers}:
                grouped[name] = offered
        # Home Assistant's own pages show what is wrong with a section, never what is wrong with a
        # field inside one: a refused field is told on its section too. The panel reads the field.
        for field, error in tuple(errors.items()):
            if held_by := next((key for key, names in NODE_SECTIONS.items() if field in names), None):
                errors = {**errors, held_by: errors.get(held_by, error)}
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
            description_placeholders={"detected": await self._detected_link_text(), "inherited": await self._inherited_alert_text()},
        )

    def _offered_fields(self, answers: Mapping[str, Any]) -> dict[Any, Any]:
        """The fields the form shows for the record it edits, as that record is, with those answered in it."""
        parents = self._parent_choices()
        router_ids = {r["node_id"] for r in self.config_entry.data.get("nodes", [])
                      if r.get("node_type") in ("router", "gateway") and r["node_id"] != self.node_id}
        fields = self._node_fields(parents, router_ids)
        self._fit_node_fields(fields, bool(parents), bool(router_ids), answers)
        self.shown_fields |= {field.schema for field in fields}
        return fields

    async def async_step_node(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the equipment form, or check its answers and save the record.

        The answers are refused whole, and the form shown again with them, while one of them
        cannot be kept. A record that changed meanwhile keeps what changed, beside the answers;
        the flow ends without a change when both changed one field, when the record left, or when
        what led to the form no longer holds.
        """
        if user_input is not None:
            user_input = flatten_sections(user_input)
        fields = self._offered_fields(user_input or {})
        errors: dict[str, str] = {}
        if user_input is not None:
            if self._way_in_gone(user_input):
                return self.async_abort(reason="configuration_changed")
            data = self.config_entry.data
            records = {node["node_id"]: node for node in data.get("nodes", [])}
            offered = {field.schema for field in fields}
            if self.node_id and (current := records.get(self.node_id)) != self.original:
                followed = None if current is None else rebased(self.original, current, user_input, offered)
                if current is None or followed is None:
                    return self.async_abort(reason="configuration_changed")
                _LOGGER.debug("Equipment form carried over to the record as it is now")
                self.original, user_input = dict(current), followed
            node_id = self.node_id or str(uuid4())
            proposed = self._proposed(user_input, offered)
            errors = self._answer_errors(proposed, user_input, records, node_id, offered)
            if not errors:
                if self._save_node(node_id, proposed, records, data):
                    return self.async_create_entry(title="", data=dict(self.config_entry.options))
                errors["base"] = "invalid_topology"
            _LOGGER.warning("Equipment form rejected: reason=%s", next(iter(errors.values())))
            fields = self._offered_fields(user_input)
        return await self._show_node(fields, user_input, errors)

    async def _detected_link_text(self) -> str:
        """The link the sources detect for this equipment, in the reader's language, for the help of the link field.

        "Following the observations" is the link left undeclared: the help names what it
        follows today (the medium, and the band of a Wi-Fi link), that nothing is detected yet, or
        that nothing ever is: the link of network equipment, and of what others hang from, is declared.
        """
        language, words = await self._selector_words()

        def word(key: str) -> str:
            return words.get(f"component.{DOMAIN}.selector.node.options.{key}", key)

        runtime = getattr(self.config_entry, "runtime_data", None)
        rows = getattr(runtime, "snapshot", None) or {}
        row: dict[str, Any] = next((item for item in rows.get("nodes", ()) if item.get("node_id") == self.node_id), {}) if self.node_id else {}
        # A declared link stops the detection, not the readings: what they show now is said beside it.
        link, origin = row.get("detected_link"), row.get("detected_link_source")
        if link is None and (found := current_link(row, row.get("wifi_band_ghz"), row.get("observed_wifi_parent_id"))):
            link, origin = found
        if link not in ("wired", "wifi"):
            carries = any(record.get("parent_id") == self.node_id for record in self.config_entry.data.get("nodes", ())) if self.node_id else False
            return word("detected_never" if carries or self.original.get("is_root") or self.original.get("node_type") in INFRASTRUCTURE_ROLES
                        else "detected_none")
        text = word(link)
        band = row.get("detected_band_ghz") or row.get("wifi_band_ghz")
        if link == "wifi" and isinstance(band, (int, float)):
            # Every catalogue but the English one, which also serves the other languages, writes the decimal comma.
            figure = f"{band:g}".replace(".", ",") if language in CATALOG_LANGUAGES or language.split("-")[0] in CATALOG_LANGUAGES else f"{band:g}"
            text = f"{text} · {figure} GHz"
        # Where the detection comes from: the router, a radio reading, or the last link known.
        if origin in ("router", "radio", "last_known"):
            text = f"{text}, {word('detected_' + origin)}"
        return text

    async def _inherited_alert_text(self) -> str:
        """What tells the absence of this equipment while its own delay is left empty, for the help of that field."""
        word = await self._alert_words()
        runtime = getattr(self.config_entry, "runtime_data", None)
        if runtime is None or not self.node_id or UUID(self.node_id) not in runtime.topology.nodes:
            return word("new")
        minutes, scope = runtime.inherited_alert(UUID(self.node_id))
        if scope is None:
            return word("none")
        text = word("important") if scope == DEFAULT_SCOPE else f"{word('rule')} {word(scope.partition(':')[0])} · {runtime.scope_name(scope)}"
        return f"{text} ({minutes} min)" if minutes else f"{text} ({word('none')})"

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


def _said(field: str, value: Any) -> dict[str, Any]:
    """What an answer, or the value a record keeps, says of one field, however each writes it.

    An answer is compared before it is checked: one nobody can read is only another value here,
    and the form then refuses it by its field.
    """
    if field == "mac_addresses":
        typed = {field: list(value or ())}
        _normalized_macs(typed)
        value = sorted(typed.get(field, ()))
    elif field == "speed_mbps" and value is not None:
        value = str(value)
    return meaning({field: value})


def rebased(original: Mapping[str, Any], current: Mapping[str, Any], answers: Mapping[str, Any], offered: Collection[str]) -> dict[str, Any] | None:
    """The answers of a form opened on ``original``, for the record as it is now; None when both changed one field.

    An address reading writes a record at any time. A field it changed, and that the answers leave
    as the form showed it, follows the record: neither what was typed nor what was read is lost.
    """
    result = dict(answers)
    for field in sorted((original.keys() | current.keys()) & set(offered)):
        was, now, answer = (_said(field, source.get(field)) for source in (original, current, answers))
        if now in (was, answer):
            continue
        if answer != was:
            return None
        if field in current:
            result[field] = current[field]
        else:
            result.pop(field, None)
    return result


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
            errors["absence_alert_minutes"] = "invalid_value"
        else:
            proposed["absence_alert_minutes"] = int(delay)
    if "speed_mbps" in proposed:
        speed = str(proposed["speed_mbps"])
        if proposed.get("link") != "wired" or not speed.isascii() or not speed.isdecimal() or len(speed) > 8 or not 1 <= int(speed) <= 10000000:
            errors["speed_mbps"] = "invalid_speed"
        else:
            proposed["speed_mbps"] = int(speed)
    return errors


def _declaration_errors(proposed: Mapping[str, Any]) -> dict[str, str]:
    """What a record cannot hold, by the field that says it: the tree itself only knows that it refuses the record."""
    errors: dict[str, str] = {}
    try:
        NODE(dict(proposed))
    except vol.MultipleInvalid as refused:
        errors.update({str(error.path[0]): "invalid_value" for error in refused.errors if error.path})
    except vol.Invalid as refused:
        errors.update({str(refused.path[0]): "invalid_value"} if refused.path else {})
    if not str(proposed.get("name") or "").strip():
        errors["name"] = "invalid_value"
    if proposed.get("is_root") and proposed.get("parent_id"):
        errors["is_root"] = "root_has_parent"
    if len(str(proposed.get("usual_ssid") or "").encode()) > 32:
        errors["usual_ssid"] = "invalid_value"
    role = proposed.get("node_type", "device")
    for field, roles in (("lan_subnets", ("gateway", "router")), ("wifi_subnets", RADIO_TYPES)):
        if not proposed.get(field):
            continue
        if role not in roles:
            errors["node_type"] = "role_declares_network"
        elif not _networks(proposed[field]):
            errors[field] = "invalid_subnet"
    if role not in RADIO_TYPES and any(proposed.get(field) for field in ("wifi_radios", "broadcast_ssids", "wifi_networks", "mesh_role", "backhaul")):
        errors["node_type"] = "role_declares_network"
    return errors


def _networks(written: str) -> bool:
    """Whether every word is an IPv4 network."""
    try:
        return all(IPv4Network(value) for value in written.split())
    except ValueError:
        return False


def _monitor_filters() -> list[selector.EntityWithDeviceFilterSelectorConfig]:
    """The status sensors of the supervision tools that have a connector."""
    return [{"domain": "sensor", "device_class": "enum", "integration": domain} for domain, found in CONNECTORS.items() if found.monitor]


def _unrelated_monitor_sensors(hass: HomeAssistant) -> list[str]:
    """The sensors of a supervision tool that are not a monitor status: kept out of the connectivity choices."""
    return [entry.entity_id for entry in er.async_get(hass).entities.values()
            if connector(entry.platform).monitor and entry.domain == "sensor" and not is_monitor_status(entry)]
