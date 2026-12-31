"""The full settings backup: what it carries, how it is read back and what a restore keeps.

A backup names every setting this version knows, and writes ``null`` for one that is not set.
A setting it does not name is one its version did not know: a restore leaves it as it is.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

import probatio as vol
import yaml

from ..agents.messages import FUNCTIONS, LOG_LEVEL, LOG_LEVELS
from ..agents.places import AGENT_NETWORKS_LEFT, MAX_NETWORKS_LEFT
from ..agents.settings import AGENTS, AGENTS_LIMIT, DECIDED_BOUNDS, NAME_LIMIT
from ..alerts.alert_settings import ALERT_SCHEMA
from ..const import (
    ACCESS_POINTS_LEFT,
    ALERT_RULES,
    APPEARANCE,
    APPEARANCES,
    BACKBONE_IP_ALERT,
    BACKBONE_IP_ALERT_TARGET,
    CHANNEL_ANALYSIS_HOURLY,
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
    WIFI_ADVICE_ASIDE,
    WIFI_SECURITY_SEEN,
    network_options,
)
from ..inventory.discovery import EXCLUDED_DEVICES
from ..model.declared_radios import MAX_AP_NAME
from ..model.document import DOCUMENT, MAX_DOCUMENT_BYTES, NODE, ImportLoader, _uuid, configuration, parse_import_yaml
from ..model.thresholds import THRESHOLDS
from ..model.thresholds import updated as updated_thresholds
from ..model.tree_yaml import unpack
from ..model.wifi_advice import MAX_ASIDE
from ..model.wifi_modes import DEFAULT_MODES, MODES, WIFI_MODES
from ..runtime.radio_changes import MAX_SEEN
from ..runtime.setting_changes import effective_setting
from ..sources.listener_versions import LISTENER_VERSIONS_SEEN, MAX_VERSIONS_SEEN, SEEN_PATTERN
from ..sources.listeners import LISTENER_RADIOS
from ..sources.provider_settings import DISABLED_SOURCES
from ..sources.wan import MAX_LINE_ENTITIES, WAN_AGES, WAN_FIELDS, WAN_LINE

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry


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
    CHANNEL_ANALYSIS_HOURLY: bool,
    # What each Wi-Fi band is for, where it differs from the default.
    WIFI_MODES: {vol.Optional(band): vol.In(MODES) for band in DEFAULT_MODES},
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
    # What each agent is asked: the functions to run, the equipment its ping follows, its name and its settings.
    AGENTS: vol.All({vol.Match(r"^[0-9a-f]{12}$"): {
        vol.Optional("functions"): [vol.In(FUNCTIONS)], vol.Optional("followed"): [vol.All(str, _uuid)],
        vol.Optional("name"): vol.All(str, vol.Length(min=1, max=NAME_LIMIT)),
        vol.Optional("values"): {vol.Optional(LOG_LEVEL): vol.In(LOG_LEVELS), **{
            vol.Optional(key): vol.All(int, vol.Range(min=low, max=high)) for key, (low, high) in DECIDED_BOUNDS.items()}},
    }}, vol.Length(max=AGENTS_LIMIT)),
    # The networks an agent stands on that nobody knows.
    AGENT_NETWORKS_LEFT: vol.All([vol.All(str, vol.Length(min=1, max=48))], vol.Length(max=MAX_NETWORKS_LEFT)),
    # The versions of a listener an administrator asked not to hear of any more.
    LISTENER_VERSIONS_SEEN: vol.All({vol.Match(r"^[0-9a-f]{12}$"): vol.Match(SEEN_PATTERN)}, vol.Length(max=MAX_VERSIONS_SEEN)),
    # The findings about the protection of the Wi-Fi networks marked as seen.
    WIFI_ADVICE_ASIDE: vol.All([vol.Match(r"^[0-9a-f]{16}$")], vol.Length(max=MAX_ASIDE)),
    WIFI_SECURITY_SEEN: vol.All([vol.Match(r"^[0-9a-f]{16}$")], vol.Length(max=MAX_SEEN)),
    # The access points a router names that nobody knows: no longer asked.
    ACCESS_POINTS_LEFT: vol.All([vol.ExactSequence([vol.All(str, _uuid), vol.All(str, vol.Length(min=1, max=MAX_AP_NAME))])],
                                vol.Length(max=MAX_ACCESS_POINTS_LEFT)),
}
# What the options hold that no administrator set, with the reason why a backup leaves it out.
LOCAL_OPTIONS = {
    SUPERVISION_CHANGED_AT: "when supervision was last paused or resumed here",
    LOST_SOURCES: "written up to version 2026.12.4.4: what the records lost here, moved to the data of the entry at the start",
}


def full_backup(entry: ConfigEntry) -> dict[str, Any]:
    """Collect the topology and every supervision option that a restore can apply."""
    return {"backup_version": 1, "topology": configuration(entry.data),
            "supervision": {key: entry.options.get(key) for key in CARRIED_OPTIONS}}


def restored_options(current: Mapping[str, Any], restored: Mapping[str, Any], now: float) -> dict[str, Any]:
    """The options after a restore: those the backup names, and the current ones for all the others.

    What a backup does not name stays: the settings that appeared after it was made, and what
    the integration remembers of this Home Assistant (``LOCAL_OPTIONS``). Supervision that the
    backup pauses or resumes changes now, not when it did on the day of the backup.
    """
    return network_options(current, restored, now)


def left_alone(current: Mapping[str, Any], restored: Mapping[str, Any]) -> int:
    """How many settings in force a backup says nothing about."""
    return sum(effective_setting(key, current.get(key)) != effective_setting(key, None)
               for key in CARRIED_OPTIONS if key not in restored)


def changed_settings(before: Mapping[str, Any], after: Mapping[str, Any]) -> int:
    """How many settings do not act the same before and after a restore."""
    return sum(effective_setting(key, before.get(key)) != effective_setting(key, after.get(key)) for key in CARRIED_OPTIONS)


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
            vol.Required("supervision"): {vol.Optional(key): vol.Any(None, check) for key, check in CARRIED_OPTIONS.items()}})(raw)
        return validated["topology"], validated["supervision"]
    except (yaml.YAMLError, vol.Invalid, RecursionError) as err:
        raise ValueError("Invalid backup") from err
