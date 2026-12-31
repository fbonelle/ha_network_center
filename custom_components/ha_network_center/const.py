"""Integration and protocol constants."""

from __future__ import annotations

from collections.abc import Mapping
from time import time
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


DOMAIN = "ha_network_center"
MIN_CORE = "2026.12.4"
VERSION = "2026.12.4.10"
SCHEMA_VERSION = 1
PANEL_PATH = "ha_network_center"
MERGED_NODES = "merged_node_aliases"
REPORT_REVIEWS = "inventory_report_reviews"
SHOW_SIDEBAR_PANEL = "show_sidebar_panel"
# Animated status bubbles in the panel and the cards (each card can still turn them off).
STATUS_ANIMATIONS = "status_animations"
# Colours of the panel and cards: the integration's own ("integration", the default) or the
# active Home Assistant theme ("home_assistant").
APPEARANCE = "appearance"
APPEARANCES = ("integration", "home_assistant")
# Supervision settings shared by every equipment, each with its default and accepted range.
# Grace period before an equipment that stopped responding is declared absent; an
# equipment may still set its own.
FAILURE_GRACE = "failure_grace_seconds"
# Age after which a connectivity reading no longer counts, for equipment without their own.
CONNECTIVITY_DEFAULT_AGE = "connectivity_max_age_default"
# Resolved incidents kept in the history: for how many days, and how many at most.
INCIDENT_RETENTION = "incident_retention_days"
INCIDENT_LIMIT = "incident_history_limit"
# Days after which an equipment that still does not answer is listed under Administration ›
# To do, with the offer to declare it switched off on purpose.
STALE_FAULT_DAYS = "stale_fault_days"
# Minutes between two address readings, and between two sweeps when the sweep is on.
ADDRESS_SWEEP_MINUTES = "address_sweep_minutes"
# Hours between two interrogations of a device by the identification probes and reverse DNS:
# each device is asked once per cycle (1 hour to 30 days, one day by default).
PROBE_INTERVAL_HOURS = "probe_interval_hours"
# The local hour a cycle opens at (0–23), or absent: each device is then asked again once
# the interval has passed since its last question, as the readings find it.
PROBE_START_HOUR = "probe_start_hour"
SUPERVISION_DEFAULTS = {FAILURE_GRACE: 120, CONNECTIVITY_DEFAULT_AGE: 300, INCIDENT_RETENTION: 30, INCIDENT_LIMIT: 500,
                        STALE_FAULT_DAYS: 3, ADDRESS_SWEEP_MINUTES: 5, PROBE_INTERVAL_HOURS: 24}
SUPERVISION_RANGES = {FAILURE_GRACE: (0, 3600), CONNECTIVITY_DEFAULT_AGE: (10, 604800),
                      INCIDENT_RETENTION: (1, 365), INCIDENT_LIMIT: (50, 5000), STALE_FAULT_DAYS: (1, 30),
                      ADDRESS_SWEEP_MINUTES: (1, 1440), PROBE_INTERVAL_HOURS: (1, 720)}
ASSET_URL = f"/ha_network_center/{VERSION}/ha_network_center.js"
# The quality charts and their drawing library, loaded only when the Quality tab opens.
CHARTS_URL = f"/ha_network_center/{VERSION}/quality-charts.js"
# The frontend's languages other than English, each a script the panel loads when a reader needs it.
CATALOG_LANGUAGES = ("ca", "cs", "da", "de", "es", "fi", "fr", "hu", "it", "nb", "nl", "pl", "pt-BR", "ro", "sv", "uk")
CATALOG_URL = f"/ha_network_center/{VERSION}/catalog-{{language}}.js"

AUTO_DISCOVERY = "automatic_discovery"
DISCOVERY_EVENTS = "discovery_events"
DISCOVERY_NOTIFICATIONS = "discovery_notifications"
SUPERVISION_ENABLED = "supervision_enabled"
# Address sweep: resolve every address of the host's own private IPv4 networks, so that
# equipment no source reports still shows its address. Off unless an administrator turns it on.
ADDRESS_SWEEP = "address_sweep"
# Reverse DNS: ask the network's own private name server for the name of equipment still known
# by its MAC address only. Off unless an administrator turns it on.
REVERSE_DNS = "reverse_dns"
# Identification probes: ask the equipment itself for its name (mDNS, NetBIOS) and for its
# name, manufacturer and model (SNMP, read only). Each is off unless an administrator turns it on.
PROBE_MDNS = "probe_mdns"
PROBE_NETBIOS = "probe_netbios"
PROBE_SNMP = "probe_snmp"
# The option of each probe, by the probe's name.
PROBE_OPTIONS = {"mdns": PROBE_MDNS, "netbios": PROBE_NETBIOS, "snmp": PROBE_SNMP}
NETWORK_CONTROLS = {AUTO_DISCOVERY: False, DISCOVERY_EVENTS: False,
                    DISCOVERY_NOTIFICATIONS: False, SUPERVISION_ENABLED: True, ADDRESS_SWEEP: False,
                    REVERSE_DNS: False, PROBE_MDNS: False, PROBE_NETBIOS: False, PROBE_SNMP: False}

# Alert when the IP address of a backbone equipment changes: off unless an administrator turns
# it on, sent to one notify entity or, without one, as a Home Assistant persistent notification.
BACKBONE_IP_ALERT = "backbone_ip_alert"
BACKBONE_IP_ALERT_TARGET = "backbone_ip_alert_target"
# The common recipients of the alerts (the other common alert settings are named in ``alerts/alert_settings.py``):
# named here because what follows a renamed entity reads it before the alerts do.
ALERT_TARGETS = "alert_targets"

# Networks the clients report for an access point that an administrator refused to declare:
# each is ``[node_id, ssid, bssid or None]`` and is no longer proposed until the refusal is withdrawn.
REFUSED_PROPOSALS = "refused_wifi_proposals"
# The new devices answered to be another one than a known equipment: record identifier → their MAC addresses.
KNOWN_REFUSED = "known_refused"
# How many of them are kept per equipment: the oldest leaves first.
MAX_KNOWN_REFUSED = 64
# The findings about the protection of the Wi-Fi networks an administrator marked as seen.
WIFI_SECURITY_SEEN = "wifi_security_seen"
# The Wi-Fi advice an administrator set aside.
WIFI_ADVICE_ASIDE = "wifi_advice_aside"
# Whether the Wi-Fi listeners analyse the channels every hour.
CHANNEL_ANALYSIS_HOURLY = "channel_analysis_hourly"
# The access points a router names that an administrator does not know: [router, name or MAC address], no longer asked.
ACCESS_POINTS_LEFT = "access_points_left"
MAX_ACCESS_POINTS_LEFT = 64
# The fields of a record that name the entities it reads: losing one is told, and repaired when it can be.
SOURCE_FIELDS = ("state_entity", "power_sensor", "power_switch", "traffic_sensor", "router_tracker", "inventory_tracker",
                 "ssid_entity", "bssid_entity")
# What records lost when Home Assistant deleted an entity they read, or their device, and nothing certainly
# replaced it: record identifier → what is known of each lost entity by field (``entity_id``, registry ``id``,
# ``platform`` and the fields that went with it), the lost services, the lost ``device_id``, the time of the
# loss (``at``) and ``seen`` once an administrator acknowledged it. It is given back when what replaces it exists.
# Kept in the entry's data (see ``inventory/lost_sources.py``): it is no setting.
LOST_SOURCES = "lost_sources"
VIRTUAL_NEIGHBORS = "inventory_virtual_neighbors"
DISCOVERY_NOTIFY_TARGETS = "discovery_notify_targets"
SUPERVISION_CHANGED_AT = "supervision_changed_at"


def network_options(options: Mapping[str, Any], changes: Mapping[str, Any], now: float) -> dict[str, Any]:
    """Preserve the pause/resume boundary across restarts and unrelated option updates; ``None`` takes an option out."""
    updated = {key: value for key, value in {**options, **changes}.items() if value is not None}
    if options.get(SUPERVISION_ENABLED, True) != updated.get(SUPERVISION_ENABLED, True):
        updated[SUPERVISION_CHANGED_AT] = now
    return updated

def set_network_control(hass: HomeAssistant, entry: ConfigEntry, key: str, enabled: bool) -> None:
    """Update just one option for both the panel and native switches."""
    if entry.options.get(key, NETWORK_CONTROLS[key]) != enabled:
        hass.config_entries.async_update_entry(entry, options=network_options(entry.options, {key: enabled}, time()))
# Option steps the panel may open directly from Administration (see open_equipment_options).
PANEL_STEPS = ("add_node", "detect_trackers", "dhcp_preview", "discover", "discovery_exclusions", "remove_node", "restore_settings")
# Settings kept in the entry's options under a plain name, carried by the full backup.
ALERT_RULES = "alert_rules"
IDENTITY_PROFILES = "identity_profiles"
# The descriptive fields an administrator may type for one inventory record, and their length.
PROFILE_FIELDS = ("manufacturer", "type", "model")
PROFILE_MAX_LENGTH = 160
