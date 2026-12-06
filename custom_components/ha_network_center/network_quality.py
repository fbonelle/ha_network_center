"""Summarize retained Recorder evidence without bridging recording gaps."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta, tzinfo
from math import isfinite
from statistics import median
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from .measurements import MEASUREMENTS
from .recurrence import recurring

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


# A latency above this is a failed measurement (a probe timeout, for instance), not a
# round trip: it is counted as discarded and kept out of medians, charts and patterns.
LATENCY_CEILING_MS = 10_000.0


def summarize_period(rows: list[tuple[float, str]], runs: list[tuple[float, float]], start: float, end: float, *,
                     lan: bool) -> dict[str, Any]:
    """Report seconds and observed outage intervals within known recorder runs."""
    available = {"ok", "degraded"} if lan else {"online"}
    down = "down" if lan else "offline"
    totals = {"available": 0.0, "down": 0.0, "degraded": 0.0}
    outages: list[dict[str, Any]] = []
    for left, right in runs:
        first, stop = max(start, left), min(end, right)
        if first >= stop:
            continue
        state = None
        cursor = first
        for stamp, value in rows:
            if stamp < left:
                continue
            if stamp <= first:
                state = value
                continue
            if stamp >= stop:
                break
            if value == state:
                continue
            _interval(state, cursor, stamp, available, down, totals, outages)
            state, cursor = value, stamp
        _interval(state, cursor, stop, available, down, totals, outages)
    unknown = max(0, end - start - totals["available"] - totals["down"])
    return {**totals, "unknown": unknown, "outages": outages}


def _interval(state: Any, start: Any, end: Any, available: Any, down: Any, totals: Any, outages: Any) -> None:
    if state in available:
        totals["available"] += end - start
        if state == "degraded":
            totals["degraded"] += end - start
    elif state == down and end > start:
        totals["down"] += end - start
        outages.append([start, end])


def bucket_bounds(start: datetime, end: datetime, days: int | None, zone: tzinfo) -> list[float]:
    """Hour buckets over one day, local calendar days over longer periods.

    Bounds follow the local clock, so a day keeps its calendar date across daylight
    saving changes; the first and last buckets are cut to the requested period.
    """
    local = start.astimezone(zone)
    if days == 1:
        edge = local.replace(minute=0, second=0, microsecond=0)
        step = timedelta(hours=1)
    else:
        edge = local.replace(hour=0, minute=0, second=0, microsecond=0)
        step = timedelta(days=1)
    bounds = [start.timestamp()]
    while True:
        edge = (edge.replace(tzinfo=None) + step).replace(tzinfo=zone)
        if edge.timestamp() >= end.timestamp():
            break
        # A wall-clock hour skipped by a daylight saving change maps onto the next one.
        if edge.timestamp() > bounds[-1]:
            bounds.append(edge.timestamp())
    bounds.append(end.timestamp())
    return bounds


def summarize_buckets(states: Any, samples: Any, runs: Any, bounds: list[float], discarded: Any = None) -> list[dict[str, Any]]:
    """Availability and measurements per bucket, from the same evidence as the totals."""
    discarded = discarded or {}
    buckets = []
    for first, last in zip(bounds, bounds[1:], strict=False):
        bucket: dict[str, Any] = {"start": first, "end": last, "networks": {}, "metrics": {}}
        for key, rows in states.items():
            if key == "device":
                continue
            period = summarize_period(rows, runs, first, last, lan=key == "lan")
            bucket["networks"][key] = {"available": period["available"], "down": period["down"],
                                       "degraded": period["degraded"], "unknown": period["unknown"],
                                       "outages": len(period["outages"])}
        for role in sorted({*samples, *discarded}):
            inside = [value for stamp, value in samples.get(role, ()) if first <= stamp < last]
            dropped = sum(1 for stamp in discarded.get(role, ()) if first <= stamp < last)
            if not inside and not dropped:
                continue
            bucket["metrics"][role] = {"value": (median(inside) if role == "latency" else sum(inside) / len(inside)) if inside else None,
                                       "count": len(inside), **({"discarded": dropped} if dropped else {})}
        buckets.append(bucket)
    return buckets


def _measured_value(role: str, row: Any, current_unit: str | None = None) -> float | None:
    """Return a recorded measurement in the report's unit, or None when it cannot be converted.

    Measurements are read without their attributes (much lighter for sensors that report
    every few seconds): their unit is then the one the entity declares now.
    """
    converter, unit = MEASUREMENTS[role]
    source_unit = row.attributes.get("unit_of_measurement") or current_unit
    if source_unit not in converter.VALID_UNITS:
        return None
    try:
        return float(converter.convert(float(row.state), source_unit, unit))
    except (ValueError, OverflowError):
        return None


def _recorder_runs(hass: HomeAssistant, start: datetime, end: datetime) -> list[tuple[float, float]]:
    """The Recorder runs that overlap the period, closed correctly, as epoch intervals."""
    from homeassistant.components.recorder.db_schema import RecorderRuns
    from homeassistant.helpers.recorder import session_scope
    from sqlalchemy import or_, select

    with session_scope(hass=hass, read_only=True) as session:
        query = select(RecorderRuns.start, RecorderRuns.end, RecorderRuns.closed_incorrect).where(
            RecorderRuns.start < end, or_(RecorderRuns.end.is_(None), RecorderRuns.end > start)
        ).order_by(RecorderRuns.start)
        return [(a.replace(tzinfo=UTC).timestamp(), (b or end).replace(tzinfo=UTC).timestamp())
                for a, b, incorrect in session.execute(query) if not incorrect]


def _measurement_totals(metrics: Mapping[str, Mapping[str, Any]], discarded: Mapping[str, list[float]],
                        latencies: list[float]) -> dict[str, dict[str, Any]]:
    """Mean, sample count and unit per measurement, the latency median and discarded readings."""
    measurements = {key: {"mean": item["sum"] / item["count"], "count": item["count"], "unit": item["unit"]}
                    for key, item in metrics.items()}
    for role, stamps in discarded.items():
        measurements.setdefault(role, {"count": 0, "unit": MEASUREMENTS[role][1]})["discarded"] = len(stamps)
    if latencies:
        measurements["latency"]["median"] = median(latencies)
    return measurements


def _onset_episodes(states: Mapping[str, list[tuple[float, str]]], runs: list[tuple[float, float]],
                    start: float, end: float) -> dict[str, dict[str, list[tuple[float, float]]]]:
    """Outages and degradations whose onset is known inside a Recorder run, per network."""
    episodes = {}
    for role, status in (("wan", "offline"), ("lan", "down"), ("degraded", "degraded")):
        rows = states["lan" if role == "degraded" else role]
        periods = []
        for index, (stamp, value) in enumerate(rows):
            if index == 0 or value != status or rows[index - 1][1] not in {"online", "ok", "degraded", "down"}:
                continue
            run_end = next((right for left, right in runs if left <= rows[index - 1][0] <= stamp < right), None)
            if run_end is not None and stamp >= start:
                periods.append((stamp, min(run_end, rows[index + 1][0] if index + 1 < len(rows) else end)))
        episodes[role] = {"outages": periods}
    return episodes


def read_quality(hass: HomeAssistant, sources: Mapping[str, Any], start: datetime, end: datetime, days: int | None = None,
                 units: Mapping[str, str | None] | None = None) -> Any:
    """Read only configured entities, one day per query to bound raw history memory.

    Only the equipment's own status needs its attributes (``own_status``); the network
    statuses and the measurements are read without them, which spares Recorder the
    attribute join and decoding for every reading. ``units`` gives each measurement's
    current unit of measurement.
    """
    from homeassistant.components.recorder.history import get_significant_states

    runs = _recorder_runs(hass, start, end)
    states: dict[str, list[tuple[float, str]]] = {"lan": [], "wan": []}
    if "device" in sources:
        states["device"] = []
    metrics: dict[str, Any] = {}
    samples: dict[str, list[tuple[float, float]]] = {}
    discarded: dict[str, list[float]] = {}
    latencies: list[float] = []
    analyze_patterns = end - start >= timedelta(days=3)
    timed_latency = []
    cursor = start
    while sources and cursor < end:
        stop = min(end, cursor + timedelta(days=1))
        history = {}
        groups = (({"device"}, True, False), ({"lan", "wan"}, True, True), (set(MEASUREMENTS), False, True))
        for roles, status_history, bare in groups:
            ids = {entity for role, entity in sources.items() if role in roles}
            if ids:
                history.update(get_significant_states(hass, cursor, stop, list(ids), no_attributes=bare,
                    include_start_time_state=status_history and cursor == start, significant_changes_only=False))
        for role, entity in sources.items():
            for row in history.get(entity, ()):
                # Full rows only: the compressed form, a plain mapping, carries no attributes to read.
                if isinstance(row, dict):
                    continue
                stamp = row.last_updated.timestamp()
                if role in states:
                    value = row.attributes.get("own_status", "unknown") if role == "device" else row.state
                    if not states[role] or states[role][-1][1] != value or any(
                        states[role][-1][0] < left <= stamp for left, _ in runs
                    ):
                        states[role].append((stamp, value))
                    continue
                # A restored placeholder is "unavailable" and converts to no value.
                if stamp < start.timestamp() or row.attributes.get("restored"):
                    continue
                unit = MEASUREMENTS[role][1]
                if (value := _measured_value(role, row, (units or {}).get(role))) is None:
                    continue
                if role == "latency" and isfinite(value) and value > LATENCY_CEILING_MS:
                    discarded.setdefault(role, []).append(stamp)
                    continue
                if isfinite(value) and value >= 0:
                    item = metrics.setdefault(role, {"sum": 0.0, "count": 0, "unit": unit})
                    samples.setdefault(role, []).append((stamp, value))
                    if role == "latency":
                        latencies.append(value)
                        if analyze_patterns and any(left <= stamp < right for left, right in runs):
                            timed_latency.append((stamp, value))
                    item["sum"] += value
                    item["count"] += 1
        cursor = stop
    networks = {key: summarize_period(rows, runs, start.timestamp(), end.timestamp(), lan=key == "lan")
                for key, rows in states.items() if key != "device"}
    correlation = []
    if "device" in states:
        for first, last in networks["wan"]["outages"][-10:]:
            evidence = summarize_period(states["device"], runs, first, last, lan=False)
            correlation.append({"start": first, "online": evidence["available"], "offline": evidence["down"],
                                "unknown": evidence["unknown"]})
    measurements = _measurement_totals(metrics, discarded, latencies)
    patterns = []
    if analyze_patterns:
        episodes = _onset_episodes(states, runs, start.timestamp(), end.timestamp())
        patterns = recurring(timed_latency, episodes, dt_util.get_time_zone(hass.config.time_zone) or UTC)
    zone = (hass and dt_util.get_time_zone(hass.config.time_zone)) or UTC
    period_days = days or max(1, round((end - start) / timedelta(days=1)))
    buckets = summarize_buckets(states, samples, runs, bucket_bounds(start, end, period_days, zone), discarded)
    return {"patterns": patterns, "start": start.timestamp(), "end": end.timestamp(),
            "networks": networks, "correlation": correlation, "metrics": measurements, "buckets": buckets,
            "metric_sources": {role: entity for role, entity in sources.items() if role in MEASUREMENTS}}
