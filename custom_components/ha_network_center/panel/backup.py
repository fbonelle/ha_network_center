"""The full settings backup: what it carries, how it is read back and what a restore keeps."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

import probatio as vol
import yaml

from ..alerts.alert_settings import ALERT_SCHEMA
from ..const import (
    ACCESS_POINTS_LEFT,
    ALERT_RULES,
    APPEARANCE,
    APPEARANCES,
    BACKBONE_IP_ALERT,
    BACKBONE_IP_ALERT_TARGET,
    DISCOVERY_NOTIFY_TARGETS,
    IDENTITY_PROFILES,
    KNOWN_REFUSED,
    LOST_SOURCES,
    MAX_ACCESS_POINTS_LEFT,
    MAX_KNOWN_REFUSED,
    MERGED_NODES,
    NETWORK_CONTROLS,
    PROBE_START_HOUR,
    PROFILE_FIELDS,
    PROFILE_MAX_LENGTH,
    REFUSED_PROPOSALS,
    REPORT_REVIEWS,
    SHOW_SIDEBAR_PANEL,
    STATUS_ANIMATIONS,
    SUPERVISION_CHANGED_AT,
    SUPERVISION_RANGES,
    VIRTUAL_NEIGHBORS,
    WIFI_SECURITY_SEEN,
)
from ..inventory.discovery import EXCLUDED_DEVICES
from ..model.declared_radios import MAX_AP_NAME
from ..model.document import DOCUMENT, MAX_DOCUMENT_BYTES, NODE, ImportLoader, _uuid, configuration, parse_import_yaml
from ..model.thresholds import THRESHOLDS
from ..model.thresholds import updated as updated_thresholds
from ..model.tree_yaml import unpack
from ..runtime.radio_changes import MAX_SEEN
from ..sources.listener_versions import LISTENER_VERSIONS_SEEN, MAX_VERSIONS_SEEN, SEEN_PATTERN
from ..sources.listeners import LISTENER_RADIOS
from ..sources.provider_settings import DISABLED_SOURCES
from ..sources.wan import MAX_LINE_ENTITIES, WAN_AGES, WAN_FIELDS, WAN_LINE

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry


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


ENTITY_NAME = r"\.[a-z0-9_]+$"
MAC = r"^(?:[0-9a-f]{2}:){5}[0-9a-f]{2}$"
NOTIFY = r"^notify" + ENTITY_NAME

# The dictionary of the settings: every option the full backup carries, with what a restore
# accepts for it. The backup writes and reads this one list, so an option cannot be saved and
# then refused, or accepted and never saved. A new option goes here or in LOCAL_OPTIONS: the
# tests read the code and fail for an option neither of them names.
CARRIED_OPTIONS: dict[str, Any] = {
    # The Internet access and the measurements of its line.
    **{field: vol.Match(r"^" + ("binary_sensor" if role == "connectivity" else "sensor") + ENTITY_NAME) for role, field in WAN_FIELDS.items()},
    **{key: vol.All(int, vol.Range(min=1, max=604800)) for key in WAN_AGES},
    # Line measurements are displayed as Home Assistant formats them, so any sensor qualifies.
    WAN_LINE: vol.All([vol.Match(r"^(binary_sensor|sensor)" + ENTITY_NAME)], vol.Length(max=MAX_LINE_ENTITIES)),
    SHOW_SIDEBAR_PANEL: bool,
    STATUS_ANIMATIONS: bool,
    APPEARANCE: vol.In(APPEARANCES),
    EXCLUDED_DEVICES: [str],
    **{key: vol.All(int, vol.Range(min=low, max=high)) for key, (low, high) in SUPERVISION_RANGES.items()},
    PROBE_START_HOUR: vol.All(int, vol.Range(min=0, max=23)),
    **{key: bool for key in NETWORK_CONTROLS},
    DISCOVERY_NOTIFY_TARGETS: [vol.Match(NOTIFY)],
    VIRTUAL_NEIGHBORS: bool,
    DISABLED_SOURCES: vol.All([vol.Match(r"^[a-z0-9_]+$")], vol.Unique()),
    MERGED_NODES: {vol.All(str, _uuid): vol.All(str, _uuid)},
    REPORT_REVIEWS: {str: {vol.Required("owner"): vol.All(str, _uuid), vol.Required("status"): vol.In(("confirmed", "rejected"))}},
    BACKBONE_IP_ALERT: bool,
    BACKBONE_IP_ALERT_TARGET: vol.Match(NOTIFY),
    **ALERT_SCHEMA,
    ALERT_RULES: {vol.Match(ALERT_SCOPE): ALERT_RULE},
    IDENTITY_PROFILES: {str: {vol.Optional(field): vol.All(str, vol.Length(min=1, max=PROFILE_MAX_LENGTH)) for field in PROFILE_FIELDS}},
    THRESHOLDS: backup_thresholds,
    REFUSED_PROPOSALS: [vol.ExactSequence([vol.All(str, _uuid), vol.All(str, vol.Length(min=1, max=64)), vol.Any(None, vol.Match(MAC))])],
    # The new devices answered to be another one than a known equipment.
    KNOWN_REFUSED: {vol.All(str, _uuid): vol.All([vol.Match(MAC)], vol.Length(max=MAX_KNOWN_REFUSED))},
    # The radio each Wi-Fi listener follows: the listener, then one BSSID of that radio.
    LISTENER_RADIOS: {vol.Match(r"^[0-9a-f]{12}$"): vol.Match(MAC)},
    # The versions of a listener an administrator asked not to hear of any more.
    LISTENER_VERSIONS_SEEN: vol.All({vol.Match(r"^[0-9a-f]{12}$"): vol.Match(SEEN_PATTERN)}, vol.Length(max=MAX_VERSIONS_SEEN)),
    # The findings about the protection of the Wi-Fi networks marked as seen.
    WIFI_SECURITY_SEEN: vol.All([vol.Match(r"^[0-9a-f]{16}$")], vol.Length(max=MAX_SEEN)),
    # The access points a router names that nobody knows: no longer asked.
    ACCESS_POINTS_LEFT: vol.All([vol.ExactSequence([vol.All(str, _uuid), vol.All(str, vol.Length(min=1, max=MAX_AP_NAME))])],
                                vol.Length(max=MAX_ACCESS_POINTS_LEFT)),
}
# What the options hold that no administrator set, with the reason why a backup leaves it out.
LOCAL_OPTIONS = {
    SUPERVISION_CHANGED_AT: "when supervision was last paused or resumed here",
    LOST_SOURCES: "what the records lost in this Home Assistant, kept thirty days to give it back",
}


def full_backup(entry: ConfigEntry) -> dict[str, Any]:
    """Collect the topology and every supervision option that a restore can apply."""
    # The alert rules, the typed identities and the changed thresholds are always written, empty
    # when there are none: a backup without them was made by a version that did not carry them
    # (see kept_options).
    return {"backup_version": 1, "topology": configuration(entry.data),
            "supervision": {**{k: entry.options[k] for k in CARRIED_OPTIONS if k in entry.options},
                            **{k: entry.options.get(k, {}) for k in CARRIED_SINCE}}}


def kept_options(current: Mapping[str, Any], restored: Mapping[str, Any]) -> dict[str, Any]:
    """The options a restore applies: those of the backup, and what it could not carry.

    A backup made before the alert rules, the typed identities and the thresholds were carried
    says nothing about them: restoring it keeps the current ones instead of removing them.
    """
    return {**{k: current[k] for k in CARRIED_SINCE if k in current and k not in restored}, **restored}


def parse_backup(content: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Validate a full backup; every option written by full_backup is accepted here."""
    if len(content.encode()) > MAX_DOCUMENT_BYTES:
        raise ValueError("Backup is too large")
    try:
        raw = yaml.load(content, Loader=ImportLoader)
        if not isinstance(raw, dict) or "backup_version" not in raw:
            return parse_import_yaml(content), None
        if isinstance(raw.get("topology"), dict) and isinstance(raw["topology"].get("nodes"), dict):
            raw["topology"] = unpack(raw["topology"], (), NODE)
        validated = vol.Schema({
            vol.Required("backup_version"): 1, vol.Required("topology"): DOCUMENT,
            vol.Required("supervision"): {vol.Optional(key): check for key, check in CARRIED_OPTIONS.items()}})(raw)
        return validated["topology"], validated["supervision"]
    except (yaml.YAMLError, vol.Invalid, RecursionError) as err:
        raise ValueError("Invalid backup") from err
