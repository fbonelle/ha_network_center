"""Summarize retained Recorder evidence without bridging recording gaps."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, tzinfo
from math import isfinite
from statistics import median
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from ..model.models import Status
from ..model.recurrence import recurring
from ..model.thresholds import DEFAULTS, LATENCY_FAILED_MS, RECURRING_LATENCY_FACTOR, RECURRING_LATENCY_MS, RECURRING_MIN_DAYS
from ..sources.measurements import LATENCY_CEILING_MS, MEASUREMENTS

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

# The states an equipment is put in on purpose, or that are its own way of working: known time, neither available nor an outage.
_PAUSED = frozenset({Status.SLEEPING, Status.MAINTENANCE, Status.POWERED_OFF})


def summarize_period(rows: list[tuple[float, str]], runs: list[tuple[float, float]], start: float, end: float, *,
                     lan: bool) -> dict[str, Any]:
    """Report seconds and observed outage intervals within known recorder runs.

    ``unknown`` is all that is neither available nor an outage. The part of it that is known, an
    equipment asleep, under maintenance or switched off on purpose, is ``paused``, left out when there is none.
    """
    available = {"ok", "degraded"} if lan else {"online"}
    down = "down" if lan else "offline"
    totals = {"available": 0.0, "down": 0.0, "degraded": 0.0, "paused": 0.0}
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
    if not totals["paused"]:
        del totals["paused"]
    return {**totals, "unknown": unknown, "outages": outages}


def _interval(state: Any, start: Any, end: Any, available: Any, down: Any, totals: Any, outages: Any) -> None:
    if state in available:
        totals["available"] += end - start
        if state == "degraded":
            totals["degraded"] += end - start
    elif state in _PAUSED:
        totals["paused"] += end - start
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
            # The chosen equipment is read like a network: its own status, bucket by bucket.
            period = summarize_period(rows, runs, first, last, lan=key == "lan")
            bucket["networks"][key] = {**period, "outages": len(period["outages"])}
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


HOURLY_RATES = ("download", "upload")


def _hourly_rates(hass: HomeAssistant, sources: Mapping[str, Any], start: datetime, end: datetime,
                  samples: dict[str, list[tuple[float, float]]], metrics: dict[str, Any]) -> set[str]:
    """Fill the hourly mean transfer rates from Recorder's long-term statistics; return the roles filled.

    A sensor without statistics (no state class) is left out and read from its recorded
    states like any other measurement.
    """
    roles = {sources[role]: role for role in HOURLY_RATES if role in sources}
    if not roles:
        return set()
    from homeassistant.components.recorder.statistics import statistics_during_period

    unit = MEASUREMENTS[HOURLY_RATES[0]][1]
    rows = statistics_during_period(hass, start, end, set(roles), "hour", {"data_rate": unit}, {"mean"})
    filled = set()
    for entity, role in roles.items():
        means = [(float(row["start"]), float(mean)) for row in rows.get(entity, ())
                 if (mean := row.get("mean")) is not None and isfinite(mean) and mean >= 0]
        if means:
            samples[role] = means
            metrics[role] = {"sum": sum(value for _, value in means), "count": len(means), "unit": unit}
            filled.add(role)
    return filled


def _note_row(recorded: list[tuple[float, float, bool]], last_row: dict[int, float], stamp: float) -> None:
    """Remember a recorded row as the latest of the incorrectly closed run it falls in."""
    for index, seen in last_row.items():
        if seen < stamp < recorded[index][1]:
            last_row[index] = stamp


def _observed_runs(recorded: list[tuple[float, float, bool]], last_row: Mapping[int, float]) -> list[tuple[float, float]]:
    """The observed interval of each run: whole when closed correctly, up to its last recorded row otherwise."""
    return [(left, last_row.get(index, right)) for index, (left, right, _) in enumerate(recorded)
            if last_row.get(index, right) > left]


def _recorder_runs(hass: HomeAssistant, start: datetime, end: datetime) -> list[tuple[float, float, bool]]:
    """The Recorder runs that overlap the period, as epoch intervals, and whether each closed incorrectly."""
    from homeassistant.components.recorder.db_schema import RecorderRuns
    from homeassistant.helpers.recorder import session_scope
    from sqlalchemy import or_, select

    with session_scope(hass=hass, read_only=True) as session:
        query = select(RecorderRuns.start, RecorderRuns.end, RecorderRuns.closed_incorrect).where(
            RecorderRuns.start < end, or_(RecorderRuns.end.is_(None), RecorderRuns.end > start)
        ).order_by(RecorderRuns.start)
        return [(a.replace(tzinfo=UTC).timestamp(), (b or end).replace(tzinfo=UTC).timestamp(), bool(incorrect))
                for a, b, incorrect in session.execute(query)]


def _last_status_rows(hass: HomeAssistant, entities: list[str],
                      spans: Mapping[int, tuple[float, float]]) -> dict[int, float]:
    """The time of the last row these entities recorded inside each span, by span index.

    The network statuses are read as their changes only. A run Home Assistant did not close is
    still dated to the last row written before it stopped, changed or not: one indexed
    aggregate per such run finds it, without reading the rows.
    """
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.db_schema import States
    from homeassistant.helpers.recorder import session_scope
    from sqlalchemy import func, select

    found: dict[int, float] = {}
    with session_scope(hass=hass, read_only=True) as session:
        known = get_instance(hass).states_meta_manager.get_many(entities, session, False)
        ids = [metadata_id for metadata_id in known.values() if metadata_id is not None]
        if not ids:
            return found
        for index, (left, right) in spans.items():
            stamp = session.execute(select(func.max(States.last_updated_ts)).where(
                States.metadata_id.in_(ids), States.last_updated_ts > left, States.last_updated_ts < right)).scalar()
            if stamp is not None:
                found[index] = float(stamp)
    return found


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


@dataclass
class _Readings:
    """What a report gathers while it reads Recorder rows."""

    start: float
    recorded: list[tuple[float, float, bool]]
    runs: list[tuple[float, float]]
    # Latest row seen in each run Home Assistant did not close, by run index.
    last_row: dict[int, float]
    states: dict[str, list[tuple[float, str]]]
    units: Mapping[str, str | None]
    analyze_patterns: bool
    # The latency from which a measurement counts as failed.
    ceiling: float = LATENCY_CEILING_MS
    metrics: dict[str, Any] = field(default_factory=dict)
    samples: dict[str, list[tuple[float, float]]] = field(default_factory=dict)
    discarded: dict[str, list[float]] = field(default_factory=dict)
    latencies: list[float] = field(default_factory=list)
    timed_latency: list[tuple[float, float]] = field(default_factory=list)

    def consume(self, role: str, rows: Any) -> None:
        """Take the rows of one source: a status keeps its changes, a measurement its valid readings."""
        for row in rows:
            # Full rows only: the compressed form, a plain mapping, carries no attributes to read.
            if isinstance(row, dict):
                continue
            stamp = row.last_updated.timestamp()
            _note_row(self.recorded, self.last_row, stamp)
            if role in self.states:
                value = row.attributes.get("own_status", "unknown") if role == "device" else row.state
                kept = self.states[role]
                if not kept or kept[-1][1] != value or any(kept[-1][0] < left <= stamp for left, _ in self.runs):
                    kept.append((stamp, value))
            # A restored placeholder is "unavailable" and converts to no value.
            elif stamp >= self.start and not row.attributes.get("restored"):
                self._measure(role, row, stamp)

    def _measure(self, role: str, row: Any, stamp: float) -> None:
        if (value := _measured_value(role, row, self.units.get(role))) is None:
            return
        if role == "latency" and isfinite(value) and value >= self.ceiling:
            self.discarded.setdefault(role, []).append(stamp)
            return
        if isfinite(value) and value >= 0:
            item = self.metrics.setdefault(role, {"sum": 0.0, "count": 0, "unit": MEASUREMENTS[role][1]})
            self.samples.setdefault(role, []).append((stamp, value))
            if role == "latency":
                self.latencies.append(value)
                if self.analyze_patterns and any(left <= stamp < right for left, right in self.runs):
                    self.timed_latency.append((stamp, value))
            item["sum"] += value
            item["count"] += 1


def read_quality(hass: HomeAssistant, sources: Mapping[str, Any], start: datetime, end: datetime, days: int | None = None,
                 units: Mapping[str, str | None] | None = None, limits: Mapping[str, float] = DEFAULTS) -> Any:
    """Read only configured entities, keeping what Recorder returns small.

    The network statuses are read once for the whole period, as their changes only and
    without attributes: a status sensor is written far more often than its status changes,
    and those rows say nothing more. The equipment's own status needs its attributes
    (``own_status``) and the measurements every reading: both are read one day per query,
    to bound raw history memory, the measurements without attributes. ``units`` gives each
    measurement's current unit of measurement, ``limits`` the thresholds in force.

    With an equipment among the sources, the report also gives that equipment's own
    availability (``device``: the time its own status was online or offline, its absences)
    and the same per bucket, beside its status during each Internet outage.
    """
    from homeassistant.components.recorder.history import get_significant_states

    measured = sources
    recorded = _recorder_runs(hass, start, end)
    # A run that Home Assistant did not close ends at an unknown moment: it is kept up to
    # its last recorded row, found while reading, and what follows it stays unobserved.
    last_row = {index: left for index, (left, _, incorrect) in enumerate(recorded) if incorrect}
    analyze_patterns = end - start >= timedelta(days=3)
    read = _Readings(start.timestamp(), recorded, [(left, right) for left, right, _ in recorded], last_row,
                     {"lan": [], "wan": [], **({"device": []} if "device" in sources else {})}, units or {}, analyze_patterns,
                     limits[LATENCY_FAILED_MS])
    states, metrics, samples, discarded = read.states, read.metrics, read.samples, read.discarded
    # Over several days the transfer rates come from Recorder's hourly statistics: a rate
    # sampled every few seconds would otherwise cost tens of thousands of rows per day.
    hourly = _hourly_rates(hass, sources, start, end, samples, metrics) if analyze_patterns else set()
    sources = {role: entity for role, entity in sources.items() if role not in hourly}
    statuses = {role: entity for role, entity in sources.items() if role in {"lan", "wan"}}
    if statuses:
        history = get_significant_states(hass, start, end, list(statuses.values()), no_attributes=True,
                                         include_start_time_state=True, significant_changes_only=True)
        for role, entity in statuses.items():
            read.consume(role, history.get(entity, ()))
        if last_row:
            spans = {index: (recorded[index][0], recorded[index][1]) for index in last_row}
            for index, stamp in _last_status_rows(hass, list(statuses.values()), spans).items():
                last_row[index] = max(last_row[index], stamp)
    daily = {role: entity for role, entity in sources.items() if role not in statuses}
    cursor = start
    while daily and cursor < end:
        stop = min(end, cursor + timedelta(days=1))
        history = {}
        for roles, status_history, bare in (({"device"}, True, False), (set(MEASUREMENTS), False, True)):
            ids = {entity for role, entity in daily.items() if role in roles}
            if ids:
                history.update(get_significant_states(hass, cursor, stop, list(ids), no_attributes=bare,
                    include_start_time_state=status_history and cursor == start, significant_changes_only=False))
        for role, entity in daily.items():
            read.consume(role, history.get(entity, ()))
        cursor = stop
    latencies, timed_latency = read.latencies, read.timed_latency
    runs = _observed_runs(recorded, last_row)
    networks = {key: summarize_period(rows, runs, start.timestamp(), end.timestamp(), lan=key == "lan")
                for key, rows in states.items() if key != "device"}
    correlation = []
    device = None
    if "device" in states:
        device = summarize_period(states["device"], runs, start.timestamp(), end.timestamp(), lan=False)
        for first, last in networks["wan"]["outages"][-10:]:
            evidence = summarize_period(states["device"], runs, first, last, lan=False)
            correlation.append({"start": first, "online": evidence["available"], "offline": evidence["down"],
                                "unknown": evidence["unknown"]})
    measurements = _measurement_totals(metrics, discarded, latencies)
    patterns = []
    if analyze_patterns:
        episodes = _onset_episodes(states, runs, start.timestamp(), end.timestamp())
        patterns = recurring(timed_latency, episodes, dt_util.get_time_zone(hass.config.time_zone) or UTC,
                             min_days=int(limits[RECURRING_MIN_DAYS]), factor=limits[RECURRING_LATENCY_FACTOR],
                             extra_ms=limits[RECURRING_LATENCY_MS])
    zone = (hass and dt_util.get_time_zone(hass.config.time_zone)) or UTC
    period_days = days or max(1, round((end - start) / timedelta(days=1)))
    buckets = summarize_buckets(states, samples, runs, bucket_bounds(start, end, period_days, zone), discarded)
    return {"patterns": patterns, "start": start.timestamp(), "end": end.timestamp(),
            "networks": networks, "correlation": correlation, "metrics": measurements, "buckets": buckets,
            **({"device": device} if device is not None else {}),
            "metric_sources": {role: entity for role, entity in measured.items() if role in MEASUREMENTS},
            "hourly_metrics": sorted(hourly)}
