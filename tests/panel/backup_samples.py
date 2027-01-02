"""One configuration that holds everything a full backup carries, each value other than its default.

The tests of the backup compare these samples with the dictionaries of the code: a field or an
option added to the integration without a sample here makes them fail, until somebody has said how
it is saved and restored. The native Home Assistant test restores the same configuration on the
exact Core. Every name, address and identifier is invented.
"""

from __future__ import annotations

from typing import Any

from custom_components.ha_network_center.model.thresholds import SPEC

GATEWAY, SWITCH, ACCESS_POINT, OLDER, CLIENT, SLEEPER, SPARE, OBSERVER = (
    f"00000000-0000-0000-00b0-{index:012d}" for index in range(1, 9))
#: A name that YAML would read as something else than a text, once written without care.
AWKWARD = "no: 'été' #12 \"☂\""

#: The records of the topology: together they hold every field of the dictionary of an equipment.
RECORDS: list[dict[str, Any]] = [
    {"node_id": GATEWAY, "name": "Synthetic gateway", "yaml_key": "synthetic-gateway", "node_type": "gateway", "is_root": True,
     "icon": "mdi:router-wireless", "family": "Synthetic", "area_id": "synthetic_area", "label_ids": ["synthetic_label"],
     "ip": "10.20.0.1", "mac_addresses": ["02:00:00:00:b0:01"], "hostname": "gateway.synthetic",
     "lan_subnets": "10.20.0.0/24", "wifi_subnets": "10.20.1.0/24", "dhcp_range": ["10.20.0.100", "10.20.0.199"],
     "static_ranges": [["10.20.0.2", "10.20.0.49"], ["10.20.0.50", "10.20.0.99"]], "mesh_role": "controller", "backhaul": "wired",
     "wifi_radios": [
         {"band_ghz": 2.4, "standard": "wifi6", "max_rate_mbps": 574, "channel_width_mhz": 20, "networks": [
             {"ssid": AWKWARD, "bssid": "02:00:00:00:b0:24", "purpose": "main"}, {"ssid": "null", "purpose": "iot"}]},
         {"band_ghz": 6, "standard": "wifi7", "max_rate_mbps": 11520, "channel_width_mhz": 320, "networks": [
             {"ssid": "Synthetic guests ", "purpose": "guest"}, {"bssid": "02:00:00:00:b0:60"}]},
         {"networks": [{"ssid": "12:30:45"}]}],
     "wifi_networks": [{"ssid": "12:30:45", "purpose": "custom", "label": AWKWARD, "goal": "stability"}, {"ssid": "Synthetic", "purpose": "secondary", "goal": "mobility"},
                       {"ssid": "no longer broadcast "}],
     "traffic_sensor": "sensor.synthetic_backup_traffic", "importance": "critical", "absence_alert_minutes": 7,
     "absence_notify_recovery": True, "absence_notify_target": "notify.synthetic_phone", "grace_period": 45},
    {"node_id": SWITCH, "name": "Synthetic switch", "yaml_key": "synthetic-switch", "node_type": "switch", "parent_id": GATEWAY,
     "link": "wired", "link_confirmed": True, "speed_mbps": 10000, "unmanaged": True, "port_count": 10, "port_speed_mbps": 2500,
     "fast_port_count": 2, "fast_port_speed_mbps": 10000, "uplink_port": 9, "power_switch": "switch.synthetic_backup_plug",
     "power_sensor": "sensor.synthetic_backup_power"},
    {"node_id": ACCESS_POINT, "name": "Synthetic access point", "yaml_key": "synthetic-access-point", "node_type": "access_point",
     "parent_id": SWITCH, "link": "wired", "parent_port": 3, "mesh_role": "agent", "backhaul": "wireless",
     "reported_ap_name": "Hall\nHall 2", "wifi_radios": [{"band_ghz": 5, "networks": [{"ssid": "Synthetic"}]}],
     "wifi_networks": [{"ssid": "Synthetic"}]},
    # The older form of the radios, kept as it was stored when a described radio cannot hold it.
    {"node_id": OLDER, "name": "Synthetic older access point", "yaml_key": "synthetic-older-access-point", "node_type": "access_point",
     "parent_id": GATEWAY, "link": "mesh", "broadcast_ssids": "Synthetic\nSynthetic guests",
     "radio_bssids": " ".join(f"02:00:00:00:b1:{index:02x}@5" for index in range(17))},
    {"node_id": CLIENT, "name": AWKWARD, "yaml_key": "synthetic-client", "node_type": "server", "parent_id": ACCESS_POINT, "link": "wifi",
     "ip": "10.20.0.60", "ip_assignment": "reserved", "mac_addresses": ["02:00:00:00:b0:05", "02:00:00:00:b0:06"],
     "device_id": "synthetic_backup_device", "assigned_router_id": GATEWAY, "router_tracker": "device_tracker.synthetic_backup_router",
     "tracker_router_id": GATEWAY, "inventory_tracker": "device_tracker.synthetic_backup_adopted",
     "inventory_entities": ["presence", "band", "access_point"], "ssid_entity": "sensor.synthetic_backup_ssid",
     "bssid_entity": "sensor.synthetic_backup_bssid", "usual_ssid": "Synthetic", "network_max_age": 600,
     "state_entity": "sensor.synthetic_backup_host", "state_source": "uptime_kuma", "kuma_mode": "reachability",
     "connectivity_max_age": 90, "service_entities": ["sensor.synthetic_backup_https", "sensor.synthetic_backup_dns"], "strict": True},
    {"node_id": SLEEPER, "name": "Synthetic sleeper", "yaml_key": "synthetic-sleeper", "assigned_router_id": GATEWAY,
     "access_point_unknown": True, "link_unknown": True, "sleepy": True, "expected_checkin_interval": 3600, "checkin_tolerance": 600,
     "importance": "ignored", "ip": "10.20.0.61", "ip_assignment": "static"},
    {"node_id": SPARE, "name": "Synthetic spare", "yaml_key": "synthetic-spare", "inventory_hidden": True},
    {"node_id": OBSERVER, "name": "Synthetic observer", "yaml_key": "synthetic-observer", "node_type": "observer", "parent_id": SWITCH,
     "link": "wired", "state_entity": "binary_sensor.synthetic_backup_ping", "state_source": "ping_entity"},
]

#: Every option a restore applies, at the far end of what an administrator can save.
OPTIONS: dict[str, Any] = {
    "wan_connectivity_entity": "binary_sensor.synthetic_backup_wan",
    "wan_download_entity": "sensor.synthetic_backup_download",
    "wan_upload_entity": "sensor.synthetic_backup_upload",
    "wan_latency_entity": "sensor.synthetic_backup_latency",
    "wan_connectivity_max_age": 604800,
    "wan_metrics_max_age": 1,
    "wan_line_entities": ["binary_sensor.synthetic_backup_line", *(f"sensor.synthetic_backup_line_{index}" for index in range(15))],
    "show_sidebar_panel": False,
    "status_animations": False,
    "appearance": "home_assistant",
    "discovery_excluded_devices": ["synthetic_backup_device"],
    "failure_grace_seconds": 0,
    "connectivity_max_age_default": 604800,
    "incident_retention_days": 365,
    "incident_history_limit": 5000,
    "stale_fault_days": 30,
    "address_sweep_minutes": 1440,
    "probe_interval_hours": 720,
    "probe_start_hour": 23,
    "automatic_discovery": True,
    "discovery_events": True,
    "discovery_notifications": True,
    "supervision_enabled": False,
    "address_sweep": True,
    "reverse_dns": True,
    "probe_mdns": True,
    "probe_netbios": True,
    "probe_snmp": True,
    "discovery_notify_targets": ["notify.synthetic_phone", "notify.synthetic_backup_tablet"],
    "inventory_virtual_neighbors": True,
    "disabled_network_sources": ["dhcp", "wifi_listener"],
    "merged_node_aliases": {"00000000-0000-0000-00b0-0000000000aa": GATEWAY},
    "inventory_report_reviews": {"synthetic_backup_device": {"owner": CLIENT, "status": "confirmed"},
                                 "synthetic_backup_report": {"owner": GATEWAY, "status": "rejected"}},
    "backbone_ip_alert": True,
    "backbone_ip_alert_target": "notify.synthetic_phone",
    "alert_targets": ["notify.synthetic_phone", *(f"notify.synthetic_backup_{index}" for index in range(9))],
    "alert_quiet_start": "22:30",
    "alert_quiet_end": "07:00",
    "outage_alert": False,
    "outage_alert_minutes": 1440,
    "internet_alert": False,
    "internet_alert_minutes": 1,
    "alerts_local_accepted": True,
    "alert_rules": {
        "device:" + CLIENT: {"minutes": 43200, "target": "notify.synthetic_phone", "quiet_start": "23:00", "quiet_end": "06:30",
                             "recovery": True, "connected": True, "digest": True},
        "network:" + GATEWAY: {"minutes": 0, "recovery": False, "connected": True, "digest": False},
        "area:synthetic_area": {"minutes": 5, "recovery": True, "connected": False, "digest": False},
        "label:synthetic_label": {"minutes": 5, "recovery": True, "connected": False, "digest": False}},
    "identity_profiles": {"mac:02:00:00:00:b0:05": {"manufacturer": AWKWARD, "type": "y", "model": "x" * 160}},
    # Each threshold one step away from its default, which keeps every ordered pair in order.
    "thresholds": {key: item.default + 1 if item.default + 1 <= item.high else item.default - 1 for key, item in SPEC.items()},
    "refused_wifi_proposals": [[ACCESS_POINT, "é" * 16, None], [ACCESS_POINT, "null", "02:00:00:00:b0:0b"]],
    "known_refused": {CLIENT: ["02:00:00:00:b0:0c", "02:00:00:00:b0:0d"]},
    "listener_radios": {"020000000001": "02:00:00:00:b0:24"},
    "agents": {"02005e00aa01": {"functions": ["sweep", "mdns", "ping"], "followed": [GATEWAY], "name": "Demo garage", "values": {
        "log_level": "DEBUG", "sweep_every": 900, "ping_every": 30, "wifi_dwell_ms": 250, "wifi_away_after": 600}}, "02005e00aa02": {"functions": []}},
    "agent_networks_left": ["02:00:5e:00:bb:09", "02005e00aa01/10.30.0.0/24"],
    "listener_versions_seen": {"020000000001": "older:2026.12.3.9", "020000000002": "newer:2027.1.0.0"},
    "week_report": True,
    "channel_analysis_hourly": True,
    "wifi_modes": {"2.4": "performance", "5": "compatibility", "6": "compatibility"},
    "week_report_day": 2,
    "week_report_hour": 7,
    "wifi_advice_aside": ["0123456789012345", "00000000000001e1"],
    "wifi_security_seen": ["0123456789012345", "00000000000001e1"],
    "access_points_left": [[GATEWAY, "fritz.box"], [GATEWAY, "02:00:00:00:b0:0e"]],
}
