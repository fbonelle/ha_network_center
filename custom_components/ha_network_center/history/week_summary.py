"""The last seven days in a page: what happened, what to look at now, and what changed.

It is assembled from what already exists: the seven Journal days, the quality report of the same
period, and the network as it is published now. Nothing is recorded for it. A count says what the
Journal says, so that opening the day gives the same facts; what to look at is what still holds
at the end of the week, never something that is over.

``summarize_week`` is a pure function of its inputs; ``read_week`` gathers them.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping, Sequence
from datetime import timedelta
from functools import partial
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..const import WIFI_ADVICE_ASIDE
from ..inventory.network_inventory import neighbor_reader, presentation
from ..inventory.network_inventory import preview as inventory_preview
from ..model.wifi_advice import wifi_advice
from ..model.wifi_modes import WIFI_MODES, modes_in_force
from ..runtime.radio_changes import MAX_CHANNELS, seen_tokens_in_order
from ..sources.home_radios import read_home_networks
from ..sources.provider_settings import DISABLED_SOURCES
from .readings import journal_view, quality_report

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
DAYS = 7
# How many lines each list gives; what is left out is counted.
MOST_LINES = 8
_ABSENT = frozenset({"offline", "unreachable"})
_EQUIPMENT = {"equipment_added": "added", "equipment_removed": "removed", "equipment_moved": "moved", "equipment_merged": "merged"}

type Entry = Mapping[str, Any]


def _lines(days: Sequence[Mapping[str, Any]]) -> list[tuple[str, Entry]]:
    """Every line of the week with its date, the oldest first."""
    return [(str(day["date"]), line) for day in days for line in sorted(day["entries"], key=lambda item: item["at"])]


def _internet(report: Mapping[str, Any]) -> dict[str, Any]:
    """The outages of the week as the quality report counts them, one that spans midnight once."""
    network = report.get("networks", {}).get("wan")
    if not network:
        return {"outages": 0, "seconds": 0, "measured": False}
    return {"outages": len(network["outages"]), "seconds": round(sum(last - first for first, last in network["outages"])),
            "measured": bool(network.get("available") or network.get("down"))}


def _absences(lines: Iterable[tuple[str, Entry]]) -> dict[str, Any]:
    """The short absences no fault tells, by equipment, the longest first."""
    rows: dict[str, dict[str, Any]] = {}
    for _, line in lines:
        if line["family"] != "availability" or line["kind"] not in _ABSENT or not line["node_id"]:
            continue
        row = rows.setdefault(line["node_id"], {"node_id": line["node_id"], "name": line["name"], "count": 0, "seconds": 0, "at": 0})
        row["count"] += 1
        # An absence that ends another day has no duration of its own: it is counted, its time is not.
        row["seconds"] += round(line["detail"].get("duration") or 0)
        row["at"] = line["at"]
    found = sorted(rows.values(), key=lambda row: (-row["seconds"], row["name"].casefold()))
    return {"count": sum(row["count"] for row in found), "seconds": sum(row["seconds"] for row in found),
            "devices": len(found), "items": found[:MOST_LINES]}


def _changes(lines: Iterable[tuple[str, Entry]]) -> list[dict[str, Any]]:
    """What is no longer as it was, the equipment first, then the network, then the settings."""
    equipment = dict.fromkeys(_EQUIPMENT.values(), 0)
    channels: dict[tuple[Any, ...], dict[str, Any]] = {}
    others: list[dict[str, Any]] = []
    addresses = settings = 0
    for date, line in lines:
        kind, detail = line["kind"], line["detail"]
        subject = {"node_id": line["node_id"], "name": line["name"], "dates": [date]}
        if kind in _EQUIPMENT:
            equipment[_EQUIPMENT[kind]] += 1
        elif kind == "radio_channel_changed" and detail.get("after"):
            # A radio that moves several times makes one line, with every channel it went through.
            key = (line["node_id"], detail.get("band_ghz"), detail.get("index"))
            row = channels.setdefault(key, {"kind": "channel", **subject, "band_ghz": detail.get("band_ghz"),
                                            **({"index": detail["index"]} if detail.get("index") else {}),
                                            "path": [detail["before"]] if detail.get("before") else []})
            row["path"].append(detail["after"])
            row["dates"] = list(dict.fromkeys([*row["dates"], date]))
        elif kind == "network_security_changed":
            others.append({"kind": "security", **subject, "ssid": detail.get("ssid"), "before": detail.get("before"), "after": detail.get("after")})
        elif kind == "ip_changed":
            if "backbone" in (detail.get("flags") or ()):
                others.append({"kind": "address", **subject, "before": detail.get("before"), "after": detail.get("after")})
            else:
                addresses += 1
        elif kind in ("infra_gateway", "infra_gateway_mac", "infra_dhcp_server"):
            others.append({"kind": kind, **subject, "before": detail.get("before"), "after": detail.get("after")})
        elif kind == "settings_changed":
            settings += 1
    found = [{"kind": "equipment", **{name: count for name, count in equipment.items() if count}}] if any(equipment.values()) else []
    found += [*channels.values(), *others]
    if addresses:
        found.append({"kind": "addresses", "count": addresses})
    if settings:
        found.append({"kind": "settings", "count": settings})
    return found


def _unsettled_radios(lines: Iterable[tuple[str, Entry]], names: Mapping[str, str]) -> list[dict[str, Any]]:
    """The radios that kept changing channel without holding one, one line each, the one that changed the most first."""
    radios: dict[tuple[Any, ...], dict[str, Any]] = {}
    for date, line in lines:
        if line["kind"] != "radio_channel_unstable" or line["node_id"] not in names:
            continue
        detail = line["detail"]
        row = radios.setdefault((line["node_id"], detail.get("band_ghz"), detail.get("index")), {
            "kind": "radio_unstable", "node_id": line["node_id"], "name": line["name"], "band_ghz": detail.get("band_ghz"),
            **({"index": detail["index"]} if detail.get("index") else {}), "count": 0, "channels": [], "dates": []})
        row["count"] += int(detail.get("count") or 0)
        row["channels"] = list(dict.fromkeys([*row["channels"], *detail.get("channels", ())]))[:MAX_CHANNELS]
        row["dates"].append(date)
    return sorted(radios.values(), key=lambda row: -row["count"])


def _to_look_at(lines: Sequence[tuple[str, Entry]], report: Mapping[str, Any], snapshot: Mapping[str, Any], waiting: int,
                advice: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """What still holds and asks for a look, the gravest first."""
    names = {row["node_id"]: row.get("name", "") for row in snapshot["nodes"]}
    found = [{"kind": "fault_open", "node_id": str(item["cause"]), "name": names[str(item["cause"])], "since": item["opened_at"]}
             for item in snapshot.get("incidents", ()) if str(item["cause"]) in names]
    if failing := [row["name"] for row in snapshot.get("sources") or () if row.get("state") in ("failing", "partial")]:
        found.append({"kind": "sources", "names": failing})
    found += [{"kind": "recurring", "what": pattern["kind"], "hour": pattern["hour"], "dates": pattern["dates"],
               **{key: round(pattern[key]) for key in ("median", "baseline") if pattern.get(key) is not None}}
              for pattern in report.get("patterns", ())]
    unstable: dict[str, dict[str, Any]] = {}
    for _, line in lines:
        if line["kind"] == "flapping" and line["node_id"] in names:
            row = unstable.setdefault(line["node_id"], {"kind": "unstable", "node_id": line["node_id"], "name": line["name"], "count": 0})
            row["count"] += int(line["detail"].get("count") or 0)
    found += sorted(unstable.values(), key=lambda row: -row["count"])
    found += _unsettled_radios(lines, names)
    kept = [item for item in advice if item["level"] == "act" and not item["aside"]]
    # One line for the week, whatever the cards the advice shares these devices between.
    if weak := sorted((client for item in kept if item["kind"] == "weak" for client in item["clients"]), key=lambda client: client["signal_dbm"]):
        found.append({"kind": "weak", "clients": [client["node_id"] for client in weak], "names": [names.get(client["node_id"], "") for client in weak],
                      "signal_dbm": weak[0]["signal_dbm"]})
    if wifi := sum(item["kind"] != "weak" for item in kept):
        found.append({"kind": "wifi", "count": wifi})
    if waiting:
        found.append({"kind": "waiting", "count": waiting})
    return found


def summarize_week(days: Sequence[Mapping[str, Any]], report: Mapping[str, Any], snapshot: Mapping[str, Any], waiting: int,
                   advice: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The summary of consecutive Journal days, the oldest first, and of the network as it stands at their end."""
    lines = _lines(days)
    start, end = float(days[0]["start"]), float(days[-1]["end"])
    faults = [{"node_id": line["node_id"], "name": line["name"], "at": line["at"], "severity": line["detail"].get("severity"),
               "duration": line["detail"].get("duration")} for _, line in lines if line["kind"] == "fault"]
    look, changes = _to_look_at(lines, report, snapshot, waiting, advice), _changes(lines)
    latency = report.get("metrics", {}).get("latency") or {}
    network = report.get("networks", {}).get("wan") or report.get("networks", {}).get("lan") or {}
    return {
        "start": start, "end": end, "first": days[0]["date"], "last": days[-1]["date"],
        # Recorder keeps less than a week, or did not run for a part of it.
        "partial": any(day.get("partial") for day in days), "unmeasured": round(network.get("unknown") or 0),
        "internet": _internet(report),
        "faults": {"count": len(faults), "items": faults[-MOST_LINES:]},
        "absences": _absences(lines),
        "discovered": sum(int(line["detail"].get("count") or 1) for _, line in lines if line["kind"] in ("device_discovered", "devices_discovered")),
        "latency": round(latency["median"], 1) if latency.get("median") is not None else None,
        "look": look, "changes": changes,
    }


async def _waiting(hass: HomeAssistant, entry: ConfigEntry) -> int:
    """The new devices of the inventory nobody answered about yet."""
    off = "arp" in entry.options.get(DISABLED_SOURCES, ())
    neighbors = None if off else await hass.async_add_executor_job(neighbor_reader(hass, entry.options))
    rows = presentation(inventory_preview(hass, entry, neighbors))["rows"]
    return sum(row["policy"] == "review" and not row["node"] for row in rows)


async def read_week(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    """The week that ends now, today included; ``HistoryUnavailable`` when Recorder cannot be read."""
    # Held before the readings: an unload meanwhile takes it from the entry.
    runtime, today = entry.runtime_data, dt_util.now().date()
    # One day after the other: the past ones are kept once read, and the memory of one read stays bounded.
    days = [await journal_view(hass, entry, (today - timedelta(days=before)).isoformat()) for before in range(DAYS - 1, -1, -1)]
    # The same days as the Journal, from the midnight the first one starts at.
    report = await quality_report(hass, entry, DAYS, since=dt_util.utc_from_timestamp(float(days[0]["start"])))
    waiting = await _waiting(hass, entry)
    home = await read_home_networks(hass, entry)
    snapshot, now = runtime.get_snapshot(), dt_util.utcnow().timestamp()
    advice = (await hass.async_add_executor_job(partial(
        wifi_advice, snapshot["nodes"], snapshot["wifi_networks"], snapshot["thresholds"], seen_tokens_in_order(entry.options.get(WIFI_ADVICE_ASIDE)),
        snapshot.get("wifi_security") or (), home, runtime.channel_watch.usage(now), runtime.radio_loads.averages(now),
        modes_in_force(entry.options.get(WIFI_MODES)))))["advice"]
    found = summarize_week(days, report, snapshot, waiting, advice)
    _LOGGER.debug("Week summarized: faults=%d, outages=%d, absences=%d, to_look_at=%d, changes=%d", found["faults"]["count"],
                  found["internet"]["outages"], found["absences"]["count"], len(found["look"]), len(found["changes"]))
    return found
