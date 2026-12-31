"""The settings of the integration an administrator changes, told in the Journal's System family.

Every saved change of a setting of Configuration (the Operation switches, the supervision
delays, the thresholds, the alerts and their rules, the recipients, the
network sources, what an agent is asked, the radio a Wi-Fi listener
follows, the analysis of the channels every hour and what each Wi-Fi band is for, the display, the Internet access and the observer) becomes one Journal line,
whatever the way it was saved: the panel, the integration options, or a Configuration switch
entity of Home Assistant (an automation included). A save that changes several settings at once
(a bar of thresholds or delays) is one line that lists them, each with its value before and
after.

Only the settings named here are told: what the integration keeps by itself in its options
(review decisions, lost sources, refused proposals, the time supervision was paused) is not a
setting, and an equipment edit is told by its own lines under Interventions.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from ..agents.messages import FUNCTIONS
from ..agents.settings import read_settings
from ..alerts.alert_settings import ALERT_DEFAULTS, ALERT_SETTINGS, ALERTS_LOCAL_ACCEPTED
from ..const import (
    ADDRESS_SWEEP,
    ADDRESS_SWEEP_MINUTES,
    APPEARANCE,
    AUTO_DISCOVERY,
    BACKBONE_IP_ALERT,
    BACKBONE_IP_ALERT_TARGET,
    CHANNEL_ANALYSIS_HOURLY,
    CONNECTIVITY_DEFAULT_AGE,
    DISCOVERY_EVENTS,
    DISCOVERY_NOTIFICATIONS,
    DISCOVERY_NOTIFY_TARGETS,
    FAILURE_GRACE,
    INCIDENT_LIMIT,
    INCIDENT_RETENTION,
    PROBE_INTERVAL_HOURS,
    PROBE_MDNS,
    PROBE_NETBIOS,
    PROBE_SNMP,
    PROBE_START_HOUR,
    REVERSE_DNS,
    SHOW_SIDEBAR_PANEL,
    STALE_FAULT_DAYS,
    STATUS_ANIMATIONS,
    SUPERVISION_DEFAULTS,
    SUPERVISION_ENABLED,
    VIRTUAL_NEIGHBORS,
)
from ..model.thresholds import THRESHOLDS
from ..model.wifi_modes import WIFI_MODES, modes_in_force
from ..sources.listeners import LISTENER_RADIOS, chosen_radios
from ..sources.provider_settings import DISABLED_SOURCES
from ..sources.wan import WAN_AGES, WAN_FIELDS, WAN_LINE

# The settings stored in the options, in the order a line lists them.
OPTION_SETTINGS = (
    SUPERVISION_ENABLED, AUTO_DISCOVERY, DISCOVERY_EVENTS, DISCOVERY_NOTIFICATIONS, ADDRESS_SWEEP, REVERSE_DNS,
    PROBE_MDNS, PROBE_NETBIOS, PROBE_SNMP,
    FAILURE_GRACE, CONNECTIVITY_DEFAULT_AGE, INCIDENT_RETENTION, INCIDENT_LIMIT, STALE_FAULT_DAYS, ADDRESS_SWEEP_MINUTES,
    PROBE_INTERVAL_HOURS, PROBE_START_HOUR, "alert_rules", *(key for key in ALERT_SETTINGS if key != ALERTS_LOCAL_ACCEPTED), BACKBONE_IP_ALERT, BACKBONE_IP_ALERT_TARGET, DISCOVERY_NOTIFY_TARGETS, VIRTUAL_NEIGHBORS,
    DISABLED_SOURCES, CHANNEL_ANALYSIS_HOURLY, *WAN_FIELDS.values(), *WAN_AGES, WAN_LINE, SHOW_SIDEBAR_PANEL, STATUS_ANIMATIONS, APPEARANCE,
)
# What an absent setting means, so that a form writing a default for the first time tells nothing.
# A setting not named here means none when absent or empty.
DEFAULTS: dict[str, Any] = {SUPERVISION_ENABLED: True, SHOW_SIDEBAR_PANEL: True, STATUS_ANIMATIONS: True,
                            APPEARANCE: "integration", **SUPERVISION_DEFAULTS, **WAN_AGES, **ALERT_DEFAULTS,
                            **dict.fromkeys((AUTO_DISCOVERY, DISCOVERY_EVENTS, DISCOVERY_NOTIFICATIONS, ADDRESS_SWEEP, REVERSE_DNS,
                                             PROBE_MDNS, PROBE_NETBIOS, PROBE_SNMP, BACKBONE_IP_ALERT, VIRTUAL_NEIGHBORS, CHANNEL_ANALYSIS_HOURLY), False)}
# The setting stored with the topology: the equipment Home Assistant is seen from.
OBSERVER = "observer_node_id"
# The radio a Wi-Fi listener follows is told listener by listener: this prefix, then the listener.
LISTENER_RADIO = "listener_radio."
# What each agent is asked: this prefix, the agent, then one of its functions, ``followed``, ``name`` or one of its settings.
AGENT_SETTINGS = "agent."
# What a line keeps of a value: enough to read it, never a whole document.
MAX_TEXT = 80
MAX_ITEMS = 8

# Where the change being saved comes from: the panel, a Configuration switch entity, or, by
# default, the integration options. The update listener runs in a task created during the
# save, which carries this value with it.
_ORIGIN: ContextVar[str] = ContextVar("ha_network_center_setting_origin", default="options")


@contextmanager
def setting_origin(origin: str) -> Iterator[None]:
    """Mark the settings saved inside this block as coming from ``origin`` (``panel`` or ``switch``)."""
    token = _ORIGIN.set(origin)
    try:
        yield
    finally:
        _ORIGIN.reset(token)


def current_origin() -> str:
    return _ORIGIN.get()


def _shown(value: Any) -> Any:
    """A value as a Journal line keeps it: short text, a few items of a list, a count for the rest."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value[:MAX_TEXT]
    if isinstance(value, (list, tuple, set, frozenset)) and any(isinstance(item, Mapping) for item in value):
        # Records (the alert rules): their count; the line says that they changed.
        return {"count": len(value)}
    if isinstance(value, (list, tuple, set, frozenset)):
        items = sorted(str(item)[:MAX_TEXT] for item in value)
        return items[:MAX_ITEMS] + ([f"+{len(items) - MAX_ITEMS}"] if len(items) > MAX_ITEMS else [])
    if isinstance(value, Mapping):
        return {"count": len(value)}
    return str(value)[:MAX_TEXT]


def effective_setting(key: str, value: Any) -> Any:
    """A setting as it acts: its default when absent, and nothing for an empty value."""
    if value is None:
        value = DEFAULTS.get(key)
    if not isinstance(value, bool) and value in ("", [], {}, ()):
        return None
    return value


def watched(options: Mapping[str, Any], data: Mapping[str, Any]) -> dict[str, Any]:
    """The settings an entry holds now, as they act, for the next comparison.

    The thresholds are told one by one, and so are what each Wi-Fi band is for, the radio each Wi-Fi
    listener follows and the settings of each agent.
    """
    found = {key: effective_setting(key, options.get(key)) for key in OPTION_SETTINGS}
    thresholds = options.get(THRESHOLDS)
    for key, value in (thresholds.items() if isinstance(thresholds, Mapping) else ()):
        found[f"{THRESHOLDS}.{key}"] = value
    found |= {f"{WIFI_MODES}.{band}": mode for band, mode in modes_in_force(options.get(WIFI_MODES)).items()}
    for listener, address in chosen_radios(options.get(LISTENER_RADIOS)).items():
        found[f"{LISTENER_RADIO}{listener}"] = address
    for agent_id, settings in read_settings(options).items():
        found |= {f"{AGENT_SETTINGS}{agent_id}.{function}": True for function in settings.get("functions", ())}
        # The equipment is told by its number: the panel lists it where it is chosen.
        found[f"{AGENT_SETTINGS}{agent_id}.followed"] = len(settings.get("followed", ()))
        found |= {f"{AGENT_SETTINGS}{agent_id}.{key}": value for key, value in settings.get("values", {}).items()}
        found[f"{AGENT_SETTINGS}{agent_id}.name"] = settings.get("name")
    found[OBSERVER] = data.get(OBSERVER)
    return found


def setting_changes(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The settings that differ between two readings, each with its value before and after.

    A threshold back to its default leaves the stored values: it reads as absent (null),
    which the panel names as the default.
    """
    changes = []
    for key in dict.fromkeys([*before, *after]):
        old, new = before.get(key), after.get(key)
        if old == new:
            continue
        if key.startswith(AGENT_SETTINGS):
            # A function that is not asked is off, and an agent nobody set follows nothing.
            kind = key.rpartition(".")[2]
            absent = False if kind in FUNCTIONS else 0 if kind == "followed" else None
            old, new = (absent if value is None else value for value in (old, new))
            if old == new:
                continue
        changes.append({"key": key, "before": _shown(old), "after": _shown(new)})
    return changes
