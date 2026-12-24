"""Serialize and validate portable topology configuration."""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Mapping
from hashlib import sha256
from ipaddress import IPv4Address
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID

import probatio as vol
import yaml
from homeassistant.helpers.storage import Store

from .alert_settings import ALERT_SCHEMA, ALERT_SETTINGS
from .const import (
    APPEARANCE,
    APPEARANCES,
    BACKBONE_IP_ALERT,
    BACKBONE_IP_ALERT_TARGET,
    DISCOVERY_NOTIFY_TARGETS,
    MERGED_NODES,
    NETWORK_CONTROLS,
    KNOWN_REFUSED,
    MAX_KNOWN_REFUSED,
    REFUSED_PROPOSALS,
    WIFI_SECURITY_SEEN,
    REPORT_REVIEWS,
    SHOW_SIDEBAR_PANEL,
    STATUS_ANIMATIONS,
    PROBE_START_HOUR,
    SUPERVISION_RANGES,
    VIRTUAL_NEIGHBORS,
)
from .coordinator import parse_nodes
from .discovery import EXCLUDED_DEVICES
from .icons import ICON_PATTERN
from .inventory_insights import PROFILE_FIELDS, PROFILE_MAX_LENGTH
from .listeners import LISTENER_RADIOS
from .models import MAX_CONNECTIVITY_MAX_AGE, Source
from .provider_settings import DISABLED_SOURCES
from .address_plan import ASSIGNMENTS, validated_ranges
from .ports import validated_ports
from .radio_changes import MAX_SEEN
from .radios import BACKHAULS, MESH_ROLES, validated_radios
from .thresholds import THRESHOLDS
from .thresholds import updated as updated_thresholds
from .tree_yaml import KEY, keyed, meaning, pack, unpack
from .wan import MAX_LINE_ENTITIES, WAN_AGES, WAN_FIELDS, WAN_LINE

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

    from .topology import Topology


FORMAT_VERSION = 1
MAX_DOCUMENT_BYTES = 512 * 1024
MAX_NODES = 1000


def _speed(value: Any) -> int:
    if type(value) is not int or not 1 <= value <= 10000000:
        raise vol.Invalid("Expected a positive integer in Mbit/s")
    return value


def _uuid(value: Any) -> str:
    try:
        return str(UUID(value))
    except ValueError as err:
        raise vol.Invalid("Invalid node ID") from err


def _ip(value: Any) -> str:
    try:
        return str(IPv4Address(value))
    except ValueError as err:
        raise vol.Invalid("Invalid IPv4 address") from err


NODE_FIELDS = vol.Schema({
    vol.Required("node_id"): vol.All(str, _uuid),
    vol.Required("name"): vol.All(str, vol.Length(min=1, max=120)),
    vol.Optional("area_id"): vol.All(str, vol.Length(min=1, max=255)),
    vol.Optional("label_ids"): vol.All([vol.All(str, vol.Length(min=1, max=255))], vol.Unique()),
    vol.Optional("icon"): vol.Match(ICON_PATTERN),
    vol.Optional("node_type"): vol.In(("gateway", "router", "switch", "access_point", "server", "device", "observer")),
    vol.Optional("parent_id"): vol.Any(None, vol.All(str, _uuid)),
    vol.Optional("is_root"): bool,
    vol.Optional("link"): vol.In(("wired", "wifi", "mesh", "unknown")),
    vol.Optional("yaml_key"): vol.Match(KEY),
    vol.Optional("inventory_tracker"): vol.Match(r"^device_tracker\.[a-z0-9_]+$"),
    vol.Optional("inventory_hidden"): bool,
    vol.Optional("inventory_entities"): vol.All([vol.In(("presence", "band", "access_point"))], vol.Unique()),
    vol.Optional("mac_addresses"): vol.All([vol.Match(r"^(?:[0-9a-f]{2}:){5}[0-9a-f]{2}$")], vol.Unique()),
    vol.Optional("hostname"): vol.All(str, vol.Length(min=1, max=253)),
    vol.Optional("unmanaged"): bool,
    vol.Optional("speed_mbps"): _speed,
    vol.Optional("port_count"): int,
    vol.Optional("port_speed_mbps"): int,
    vol.Optional("fast_port_count"): int,
    vol.Optional("fast_port_speed_mbps"): int,
    vol.Optional("uplink_port"): int,
    vol.Optional("parent_port"): int,
    vol.Optional("dhcp_range"): list,
    vol.Optional("static_ranges"): list,
    vol.Optional("ip_assignment"): vol.In(ASSIGNMENTS),
    vol.Optional("link_confirmed"): bool,
    vol.Optional("family"): vol.All(str, vol.Length(max=120)),
    vol.Optional("router_tracker"): vol.Match(r"^device_tracker\.[a-z0-9_]+$"),
    vol.Optional("assigned_router_id"): vol.All(str, _uuid),
    vol.Optional("tracker_router_id"): vol.All(str, _uuid),
    vol.Optional("ssid_entity"): vol.Match(r"^sensor\.[a-z0-9_]+$"),
    vol.Optional("usual_ssid"): vol.All(str, vol.Length(max=32)),
    vol.Optional("broadcast_ssids"): vol.All(str, vol.Length(max=2048)),
    vol.Optional("bssid_entity"): vol.Match(r"^sensor\.[a-z0-9_]+$"),
    vol.Optional("radio_bssids"): vol.All(str, vol.Length(max=512)),
    vol.Optional("wifi_radios"): validated_radios,
    vol.Optional("mesh_role"): vol.In(MESH_ROLES),
    vol.Optional("backhaul"): vol.In(BACKHAULS),
    vol.Optional("reported_ap_name"): vol.All(str, vol.Length(max=120)),
    vol.Optional("access_point_unknown"): bool,
    vol.Optional("link_unknown"): bool,
    vol.Optional("network_max_age"): vol.All(int, vol.Range(min=1, max=MAX_CONNECTIVITY_MAX_AGE)),
    vol.Optional("wifi_subnets"): vol.All(str, vol.Length(max=512)),
    vol.Optional("lan_subnets"): vol.All(str, vol.Length(max=512)),
    vol.Optional("ip"): vol.All(str, _ip),
    vol.Optional("device_id"): vol.All(str, vol.Length(min=1, max=128)),
    vol.Optional("state_entity"): vol.Match(r"^(binary_sensor|sensor)\.[a-z0-9_]+$"),
    vol.Optional("state_source"): vol.In((Source.KUMA.value, Source.PING_ENTITY.value, Source.CONNECTIVITY_ENTITY.value, Source.MQTT.value)),
    vol.Optional("connectivity_max_age"): vol.All(int, vol.Range(min=1, max=MAX_CONNECTIVITY_MAX_AGE)),
    vol.Optional("service_entities"): vol.All([vol.Match(r"^sensor\.[a-z0-9_]+$")], vol.Unique()),
    vol.Optional("kuma_mode"): vol.In(("service", "reachability")),
    vol.Optional("strict"): bool,
    vol.Optional("power_switch"): vol.Match(r"^switch\.[a-z0-9_]+$"),
    vol.Optional("power_sensor"): vol.Match(r"^sensor\.[a-z0-9_]+$"),
    vol.Optional("traffic_sensor"): vol.Match(r"^sensor\.[a-z0-9_]+$"),
    vol.Optional("sleepy"): bool,
    vol.Optional("expected_checkin_interval"): vol.All(int, vol.Range(min=1, max=604800)),
    vol.Optional("checkin_tolerance"): vol.All(int, vol.Range(min=0, max=604800)),
    vol.Optional("importance"): vol.In(("normal", "critical", "ignored")),
    vol.Optional("absence_alert_minutes"): vol.All(int, vol.Range(min=0, max=43200)),
    vol.Optional("absence_notify_recovery"): bool,
    vol.Optional("absence_notify_target"): vol.Match(r"^notify\.[a-z0-9_]+$"),
    vol.Optional("grace_period"): vol.All(int, vol.Range(min=0, max=86400)),
})


def _one_radio_form(record: dict[str, Any]) -> dict[str, Any]:
    """A record describes its radios once: as `wifi_radios`, or with the two older lists."""
    if "wifi_radios" in record and ("radio_bssids" in record or "broadcast_ssids" in record):
        raise vol.Invalid("Radios are declared twice", path=["wifi_radios"])
    return record


NODE = vol.All(NODE_FIELDS, _one_radio_form, validated_ports, validated_ranges)


DOCUMENT = vol.Schema({
    vol.Required("schema_version"): vol.All(int, FORMAT_VERSION),
    vol.Required("nodes"): vol.All([NODE], vol.Length(max=MAX_NODES)),
    vol.Required("observer_node_id"): vol.Any(None, vol.All(str, _uuid)),
})


class TopologyLoader(yaml.SafeLoader):
    """Reject duplicate keys and bound structural depth before construction."""

    depth = 0
    max_depth = 8

    def compose_node(self, parent: Any, index: Any) -> Any:
        event = self.peek_event()
        if self.depth >= self.max_depth or getattr(event, "anchor", None) is not None:
            raise ValueError("YAML nesting or references are unsupported")
        self.depth += 1
        try:
            return super().compose_node(parent, index)
        finally:
            self.depth -= 1

    def construct_mapping(self, node: Any, deep: bool = False) -> Any:
        keys = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in keys:
                raise ValueError("YAML mapping keys must be unique strings")
            keys.add(key)
        return super().construct_mapping(node, deep=deep)


class ImportLoader(TopologyLoader):
    """Allow the bounded nesting of exported topology and backup documents."""

    max_depth = 40


def configuration(data: Mapping[str, Any]) -> dict[str, Any]:
    """Project config entry data onto the portable versioned format."""
    return cast(dict[str, Any], DOCUMENT({
        "schema_version": FORMAT_VERSION,
        "nodes": keyed(data.get("nodes", [])),
        "observer_node_id": data.get("observer_node_id"),
    }))


def export_yaml(document: Mapping[str, Any]) -> str:
    document = ({**document, "topology": pack(document["topology"])} if "backup_version" in document
                else pack(document))
    return str(yaml.safe_dump(document, sort_keys=False, allow_unicode=True))


def parse_import_yaml(content: str, existing: Collection[Any] = (), default_observer: str | None = None) -> dict[str, Any]:
    """Read a native topology export: the keyed tree YAML or the versioned node list."""
    if len(content.encode("utf-8")) > MAX_DOCUMENT_BYTES:
        raise ValueError("Topology document is too large")
    try:
        raw = yaml.load(content, Loader=ImportLoader)
        if isinstance(raw, dict) and isinstance(raw.get("nodes"), dict):
            graph = unpack(raw, existing, NODE)
            if "observer" not in raw:
                graph["observer_node_id"] = default_observer
            return cast(dict[str, Any], DOCUMENT(graph))
        return cast(dict[str, Any], DOCUMENT(raw))
    except (yaml.YAMLError, vol.Invalid, RecursionError) as err:
        raise ValueError("Invalid topology YAML or unsupported fields") from err


def parse_yaml(content: str) -> dict[str, Any]:
    """Read a native export."""
    return parse_import_yaml(content)


def prepare_import(current: Mapping[str, Any], incoming: Mapping[str, Any], mode: str) -> tuple[dict[str, Any], Topology, UUID | None, dict[str, Any]]:
    before = {node["node_id"]: node for node in current["nodes"]}
    supplied = {node["node_id"]: node for node in incoming["nodes"]}
    if len(supplied) != len(incoming["nodes"]):
        raise ValueError("Duplicate node ID")
    after = before | supplied if mode == "merge" else supplied
    if len(after) > MAX_NODES:
        raise ValueError("Topology exceeds 1000 nodes")
    for uid, record in after.items():
        if uid in before and "yaml_key" not in record and "yaml_key" in before[uid]:
            after[uid] = {**record, "yaml_key": before[uid]["yaml_key"]}
    document = {**incoming, "nodes": keyed(after.values())}
    topology = parse_nodes(document["nodes"])
    observer = UUID(document["observer_node_id"]) if document["observer_node_id"] else None
    if observer is not None and observer not in topology.nodes:
        raise ValueError("Unknown observer")
    updated = [node_id for node_id in before.keys() & after.keys()
               if before[node_id] != after[node_id] and meaning(before[node_id]) != meaning(after[node_id])]
    diff = {
        "added": len(after.keys() - before.keys()),
        "removed": len(before.keys() - after.keys()),
        "updated": len(updated),
        "observer_changed": current["observer_node_id"] != document["observer_node_id"],
        "changes": import_changes(before, after, updated),
    }
    return document, topology, observer, diff


# The preview lists at most this many changed records; the counts above stay complete.
MAX_LISTED_CHANGES = 200


def import_changes(before: Mapping[str, Any], after: Mapping[str, Any], updated: list[str]) -> list[dict[str, Any]]:
    """Name each added, changed or removed record, and the fields a change touches."""
    def name(record: Mapping[str, Any]) -> str:
        return str(record.get("name") or "")
    rows: list[dict[str, Any]] = [{"kind": "added", "name": name(after[uid])} for uid in after.keys() - before.keys()]
    for uid in updated:
        old, new = meaning(before[uid]), meaning(after[uid])
        fields = sorted(key for key in old.keys() | new.keys() if key != "yaml_key" and old.get(key) != new.get(key))
        rows.append({"kind": "updated", "name": name(after[uid]), "fields": fields})
    rows += [{"kind": "removed", "name": name(before[uid])} for uid in before.keys() - after.keys()]
    order = {"added": 0, "updated": 1, "removed": 2}
    rows.sort(key=lambda row: (order[row["kind"]], row["name"].casefold()))
    return rows[:MAX_LISTED_CHANGES]


def fingerprint(current: Any, incoming: Any, mode: str) -> str:
    encoded = json.dumps([current, incoming, mode], sort_keys=True).encode("utf-8")
    return sha256(encoded).hexdigest()


def import_backup(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"ha_network_center.{entry_id}.import-backup", private=True)

def recovery_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"ha_network_center.{entry_id}.supervision_backup", private=True)


# Settings kept in the entry's options under a plain name, carried by the full backup.
ALERT_RULES = "alert_rules"
IDENTITY_PROFILES = "identity_profiles"
# Options the full backup carries since 2026.12.2.3: an earlier backup holds neither.
CARRIED_SINCE = (ALERT_RULES, IDENTITY_PROFILES, THRESHOLDS)
# One alert rule, as the native rule form saves it, keyed by its scope.
ALERT_SCOPE = r"^(device|network|area|label):[A-Za-z0-9_-]+$"
ALERT_RULE = {
    vol.Required("minutes"): vol.All(int, vol.Range(min=0, max=43200)),
    vol.Optional("target"): vol.Match(r"^notify\.[a-z0-9_]+$"),
    vol.Optional("quiet_start"): vol.Match(r"^([01]\d|2[0-3]):[0-5]\d$"),
    vol.Optional("quiet_end"): vol.Match(r"^([01]\d|2[0-3]):[0-5]\d$"),
    vol.Optional("recovery"): bool, vol.Optional("connected"): bool, vol.Optional("digest"): bool,
}


def backup_thresholds(value: Any) -> dict[str, float]:
    """The changed thresholds of a backup, as the configuration entry stores them."""
    if not isinstance(value, dict):
        raise vol.Invalid("Thresholds must be a mapping")
    stored, reason = updated_thresholds({}, value)
    if stored is None or any(item is None for item in value.values()):
        raise vol.Invalid(f"Invalid thresholds: {reason or 'null'}")
    return stored


def full_backup(entry: ConfigEntry) -> dict[str, Any]:
    """Collect the topology and every supervision option that a restore can apply."""
    keys = (*WAN_FIELDS.values(), *WAN_AGES, WAN_LINE, SHOW_SIDEBAR_PANEL, STATUS_ANIMATIONS, APPEARANCE, EXCLUDED_DEVICES,
            *SUPERVISION_RANGES, PROBE_START_HOUR, *NETWORK_CONTROLS, DISCOVERY_NOTIFY_TARGETS, VIRTUAL_NEIGHBORS, DISABLED_SOURCES, MERGED_NODES, REPORT_REVIEWS,
            BACKBONE_IP_ALERT, BACKBONE_IP_ALERT_TARGET, *ALERT_SETTINGS, ALERT_RULES, IDENTITY_PROFILES, REFUSED_PROPOSALS, KNOWN_REFUSED, LISTENER_RADIOS,
            WIFI_SECURITY_SEEN)
    # The alert rules, the typed identities and the changed thresholds are always written, empty
    # when there are none: a backup without them was made by a version that did not carry them
    # (see kept_options).
    return {"backup_version": 1, "topology": configuration(entry.data),
            "supervision": {**{k: entry.options[k] for k in keys if k in entry.options},
                            **{k: entry.options.get(k, {}) for k in CARRIED_SINCE}}}


def kept_options(current: Mapping[str, Any], restored: Mapping[str, Any]) -> dict[str, Any]:
    """The options a restore applies: those of the backup, and what it could not carry.

    A backup made before the alert rules, the typed identities and the thresholds were carried
    says nothing about them: restoring it keeps the current ones instead of removing them.
    """
    return {**{k: current[k] for k in CARRIED_SINCE if k in current and k not in restored}, **restored}


def parse_backup(content: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Validate a full backup; every option written by full_backup must be accepted here."""
    if len(content.encode()) > MAX_DOCUMENT_BYTES:
        raise ValueError("Backup is too large")
    try:
        raw = yaml.load(content, Loader=ImportLoader)
        if not isinstance(raw, dict) or "backup_version" not in raw:
            return parse_import_yaml(content), None
        if isinstance(raw.get("topology"), dict) and isinstance(raw["topology"].get("nodes"), dict):
            raw["topology"] = unpack(raw["topology"], (), NODE)
        options: dict[Any, Any] = {vol.Optional(field): vol.Match(r"^" + ("binary_sensor" if role == "connectivity" else "sensor")
                   + r"\.[a-z0-9_]+$") for role, field in WAN_FIELDS.items()}
        options.update({vol.Optional(k): vol.All(int, vol.Range(min=1, max=604800)) for k in WAN_AGES})
        # Line measurements are displayed as Home Assistant formats them, so any sensor qualifies.
        options[vol.Optional(WAN_LINE)] = vol.All(
            [vol.Match(r"^(binary_sensor|sensor)\.[a-z0-9_]+$")], vol.Length(max=MAX_LINE_ENTITIES))
        options[vol.Optional(SHOW_SIDEBAR_PANEL)] = bool
        options[vol.Optional(MERGED_NODES)] = {vol.All(str, _uuid): vol.All(str, _uuid)}
        options[vol.Optional(REPORT_REVIEWS)] = {str: {vol.Required("owner"): vol.All(str, _uuid),
                                                       vol.Required("status"): vol.In(("confirmed", "rejected"))}}
        options[vol.Optional(DISABLED_SOURCES)] = vol.All([vol.Match(r"^[a-z0-9_]+$")], vol.Unique())
        options[vol.Optional(VIRTUAL_NEIGHBORS)] = bool
        options[vol.Optional(DISCOVERY_NOTIFY_TARGETS)] = [vol.Match(r"^notify\.[a-z0-9_]+$")]
        options[vol.Optional(BACKBONE_IP_ALERT)] = bool
        options.update({vol.Optional(key): check for key, check in ALERT_SCHEMA.items()})
        options[vol.Optional(BACKBONE_IP_ALERT_TARGET)] = vol.Match(r"^notify\.[a-z0-9_]+$")
        options[vol.Optional(ALERT_RULES)] = {vol.Match(ALERT_SCOPE): ALERT_RULE}
        options[vol.Optional(IDENTITY_PROFILES)] = {str: {vol.Optional(field): vol.All(str, vol.Length(min=1, max=PROFILE_MAX_LENGTH))
                                                          for field in PROFILE_FIELDS}}
        options[vol.Optional(THRESHOLDS)] = backup_thresholds
        options[vol.Optional(REFUSED_PROPOSALS)] = [vol.ExactSequence([
            vol.All(str, _uuid), vol.All(str, vol.Length(min=1, max=64)),
            vol.Any(None, vol.Match(r"^(?:[0-9a-f]{2}:){5}[0-9a-f]{2}$"))])]
        # The new devices answered to be another one than a known equipment.
        options[vol.Optional(KNOWN_REFUSED)] = {vol.All(str, _uuid): vol.All(
            [vol.Match(r"^(?:[0-9a-f]{2}:){5}[0-9a-f]{2}$")], vol.Length(max=MAX_KNOWN_REFUSED))}
        # The findings about the protection of the Wi-Fi networks marked as seen.
        options[vol.Optional(WIFI_SECURITY_SEEN)] = vol.All([vol.Match(r"^[0-9a-f]{16}$")], vol.Length(max=MAX_SEEN))
        # The radio each Wi-Fi listener follows: the listener, then one BSSID of that radio.
        options[vol.Optional(LISTENER_RADIOS)] = {vol.Match(r"^[0-9a-f]{12}$"): vol.Match(r"^(?:[0-9a-f]{2}:){5}[0-9a-f]{2}$")}
        options.update({vol.Optional(key): bool for key in NETWORK_CONTROLS})
        options[vol.Optional(STATUS_ANIMATIONS)] = bool
        options[vol.Optional(APPEARANCE)] = vol.In(APPEARANCES)
        options[vol.Optional(EXCLUDED_DEVICES)] = [str]
        options.update({vol.Optional(key): vol.All(int, vol.Range(min=low, max=high))
                        for key, (low, high) in SUPERVISION_RANGES.items()})
        options[vol.Optional(PROBE_START_HOUR)] = vol.All(int, vol.Range(min=0, max=23))
        validated = vol.Schema({vol.Required("backup_version"): 1, vol.Required("topology"): DOCUMENT,
                                vol.Required("supervision"): options})(raw)
        return validated["topology"], validated["supervision"]
    except (yaml.YAMLError, vol.Invalid, RecursionError) as err:
        raise ValueError("Invalid backup") from err

# Import refusals reach the panel as a stable reason, optionally followed by ":" and the
# location in the administrator's own document, so that the panel can explain them in the
# reader's language. Order matters: the first matching phrase gives the reason.
IMPORT_REASONS = (
    ("cycle", "cycle"),
    ("too large", "too_large"),
    ("exceeds 1000 nodes", "too_many_nodes"),
    ("nesting or references", "yaml"),
    ("mapping keys must be unique", "yaml"),
    ("Invalid topology YAML", "yaml"),
    ("Duplicate", "duplicate"),
    ("Unknown field", "unknown_field"),
    # A key that names no record of the document: a parent, an observer or a router that does not exist.
    ("Unknown node key", "reference"),
    ("Unsupported tree document", "unknown_field"),
    ("Unknown observer", "reference"),
    ("Missing parent", "reference"),
    ("Invalid network membership", "reference"),
    ("Invalid node type for", "reference"),
)
# Where the refusal lies, wherever the sentence names it ("nodes.nas.uplink: …", "Unknown field nodes.nas.colour").
_LOCATION = re.compile(r"(?:^|\s)(nodes\.[a-z0-9][a-z0-9-]*(?:\.[a-z_.]+)?)")


def import_reason(err: Exception) -> str:
    """Return the panel's reason for a refused import, such as ``invalid_value:nodes.nas.uplink``."""
    text = str(err)
    reason = next((code for phrase, code in IMPORT_REASONS if phrase in text), "invalid_value")
    location = _LOCATION.search(text)
    return f"{reason}:{location.group(1)}" if location else reason
