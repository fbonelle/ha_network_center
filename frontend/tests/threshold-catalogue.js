// Written from custom_components/ha_network_center/model/thresholds.py by tests/test_thresholds.py
// (UPDATE_FIXTURES=1 writes it again): the fixtures answer the panel with the backend's own catalogue.
window.thresholdCatalogue = {
 "signal_good_dbm": {
  "default": -60,
  "min": -90,
  "max": -30,
  "decimals": 0
 },
 "signal_fair_dbm": {
  "default": -70,
  "min": -100,
  "max": -40,
  "decimals": 0
 },
 "link_stale_minutes": {
  "default": 15,
  "min": 1,
  "max": 1440,
  "decimals": 0
 },
 "response_fast_ms": {
  "default": 20,
  "min": 1,
  "max": 1000,
  "decimals": 0
 },
 "response_slow_ms": {
  "default": 100,
  "min": 2,
  "max": 4000,
  "decimals": 0
 },
 "radio_loaded_percent": {
  "default": 70,
  "min": 10,
  "max": 100,
  "decimals": 0
 },
 "attachment_stable_minutes": {
  "default": 10,
  "min": 1,
  "max": 1440,
  "decimals": 0
 },
 "attachment_daily_lines": {
  "default": 12,
  "min": 1,
  "max": 100,
  "decimals": 0
 },
 "burst_min_clients": {
  "default": 3,
  "min": 2,
  "max": 50,
  "decimals": 0
 },
 "burst_window_minutes": {
  "default": 2,
  "min": 1,
  "max": 60,
  "decimals": 0
 },
 "flapping_transitions": {
  "default": 6,
  "min": 2,
  "max": 100,
  "decimals": 0
 },
 "availability_good_percent": {
  "default": 99,
  "min": 50,
  "max": 100,
  "decimals": 1
 },
 "availability_fair_percent": {
  "default": 95,
  "min": 0,
  "max": 99.9,
  "decimals": 1
 },
 "degraded_minutes": {
  "default": 5,
  "min": 1,
  "max": 1440,
  "decimals": 0
 },
 "latency_failed_ms": {
  "default": 5000,
  "min": 500,
  "max": 60000,
  "decimals": 0
 },
 "recurring_min_days": {
  "default": 3,
  "min": 2,
  "max": 30,
  "decimals": 0
 },
 "recurring_latency_factor": {
  "default": 2,
  "min": 1.1,
  "max": 10,
  "decimals": 1
 },
 "recurring_latency_ms": {
  "default": 30,
  "min": 1,
  "max": 1000,
  "decimals": 0
 },
 "address_gap_hours": {
  "default": 24,
  "min": 1,
  "max": 720,
  "decimals": 0
 },
 "stale_ignored_days": {
  "default": 30,
  "min": 1,
  "max": 365,
  "decimals": 0
 },
 "backbone_review_days": {
  "default": 7,
  "min": 1,
  "max": 90,
  "decimals": 0
 },
 "last_radio_days": {
  "default": 30,
  "min": 1,
  "max": 365,
  "decimals": 0
 },
 "link_unknown_days": {
  "default": 3,
  "min": 1,
  "max": 90,
  "decimals": 0
 },
 "forget_seen_days": {
  "default": 365,
  "min": 30,
  "max": 3650,
  "decimals": 0
 }
};
window.thresholdOrdered = [["signal_fair_dbm", "signal_good_dbm"], ["response_fast_ms", "response_slow_ms"], ["response_slow_ms", "latency_failed_ms"], ["availability_fair_percent", "availability_good_percent"]];
