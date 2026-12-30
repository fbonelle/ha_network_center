"""Shareable counters and state data with topology identities removed.

The download of one device follows the same rule as the one of the integration: what is told is
an allowlist of states, classifications and numbers. No name, address, network name, entity or
registry identifier is in it.
"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from typing import TYPE_CHECKING, Any

from .const import VERSION
from .inventory.own_devices import device_record

if TYPE_CHECKING:
    from collections.abc import Mapping

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.device_registry import DeviceEntry

_LOGGER = logging.getLogger(__name__)
# What the row of an equipment says without naming anything.
ROW_FIELDS = (
    "node_type", "is_root", "effective_status", "own_status", "reason", "confidence", "silent", "maintenance",
    "maintenance_inherited", "switched_off", "last_answer", "checkin_due", "link", "speed_mbps", "link_unknown", "link_to_specify",
    "detected_link", "detected_link_source", "detected_link_at", "detected_band_ghz", "reported_medium", "wifi_band_ghz",
    "wifi_band_source", "wifi_standard", "wifi_rate_mbps", "wifi_capabilities", "estimated_wifi_source", "wifi_issues",
    "access_point_unknown", "mesh_role", "backhaul", "uplink_lost_at", "ip_source", "ip_assignment", "ip_assignment_source", "unmanaged", "address_missing", "mac_off_link",
    "suggested_name_source")
QUALITY_FIELDS = ("signal_dbm", "signal_level", "signal_source", "signal_stale", "signal_at", "rate_down_mbps", "rate_up_mbps",
                  "response_ms", "response_level")
CONNECTIVITY_FIELDS = ("provider", "scope", "quality", "max_age", "reported_at", "last_checkin")
TRACKER_FIELDS = ("kind", "quality", "at", "home", "current", "decides")


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    runtime = getattr(entry, "runtime_data", None)
    _LOGGER.debug("Generating redacted diagnostics: loaded=%s", runtime is not None)
    if runtime is None:
        return {"version": VERSION, "loaded": False}
    source_counts: defaultdict[str, Counter[str]] = defaultdict(Counter)
    for node in runtime.detailed_nodes():
        connectivity = node["source_diagnostics"]["connectivity"]
        source_counts[connectivity.get("provider", "none")][connectivity["quality"]] += 1
    return {
        "version": VERSION,
        "loaded": True,
        "node_count": len(runtime.topology.nodes),
        "effective_status_counts": dict(Counter(
            state.effective.value for state in runtime.health.values()
        )),
        "confidence_counts": dict(Counter(
            state.confidence for state in runtime.health.values()
        )),
        "connectivity_quality_by_provider": {provider: dict(counts) for provider, counts in source_counts.items()},
        "active_incident_count": len(runtime.incidents),
        "resolved_incident_count": len(runtime.journal.resolved),
        "global_maintenance": runtime.global_maintenance,
        "revision": runtime.revision,
    }


async def async_get_device_diagnostics(hass: HomeAssistant, entry: ConfigEntry, device: DeviceEntry) -> dict[str, Any]:
    """What Network Center reads and decides of one equipment; for the device of the whole network, the counters above."""
    if (node_id := device_record(entry.entry_id, device)) is None:
        return await async_get_config_entry_diagnostics(hass, entry)
    runtime = getattr(entry, "runtime_data", None)
    row = next((row for row in runtime.detailed_nodes() if row["node_id"] == node_id), None) if runtime else None
    _LOGGER.debug("Generating redacted device diagnostics: loaded=%s, known=%s", runtime is not None, row is not None)
    if row is None:
        return {"version": VERSION, "loaded": runtime is not None, "known": False}
    sources = row.get("source_diagnostics", {})
    identity = row.get("identity") or {}
    alert = row.get("alert")
    return {
        "version": VERSION,
        "loaded": True,
        "known": True,
        "equipment": _only(row, ROW_FIELDS),
        "address_count": len(row.get("mac_addresses", ())),
        "ip_known": bool(row.get("ip")),
        "identity_sources": {field: identity.get(f"{field}_source") for field in ("manufacturer", "model")},
        "connectivity": _only(sources.get("connectivity", {}), CONNECTIVITY_FIELDS),
        "trackers": [_only(tracker, TRACKER_FIELDS) for tracker in sources.get("trackers", ())],
        "service_count": len(row.get("services", ())),
        "link_quality": _only(row.get("link_quality", {}), QUALITY_FIELDS),
        "radios": [{"band_ghz": radio.get("band_ghz"), "network_count": len(radio.get("networks", ()))}
                   for radio in row.get("wifi_radios", ())],
        "alert": {"minutes": alert.get("minutes"), "reason": alert.get("reason")} if alert else None,
    }


def _only(values: Mapping[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    return {field: values[field] for field in fields if values.get(field) is not None}
