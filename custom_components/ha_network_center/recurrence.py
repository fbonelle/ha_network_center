"""Detect repeated independent observations in local four-hour windows."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import datetime, tzinfo
from statistics import median
from typing import Any


def recurring(latencies: Iterable[tuple[float, float]], networks: Mapping[str, Any], zone: tzinfo, *,
              min_days: int = 3, factor: float = 2, extra_ms: float = 30) -> list[dict[str, Any]]:
    """Patterns that come back in the same four-hour window on at least ``min_days`` local dates.

    A latency window is affected on a date when its median is both ``factor`` times the
    median of the other hours of that date and ``extra_ms`` above it. The three values are
    thresholds an administrator may change (Configuration › Thresholds).
    """
    def window(stamp: float) -> tuple[int, str]:
        local = datetime.fromtimestamp(stamp, zone)
        return local.hour // 4 * 4, local.date().isoformat()

    groups: defaultdict[int, defaultdict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for stamp, value in latencies:
        hour, day = window(stamp)
        groups[hour][day].append(value)
    findings = []
    for hour, days in sorted(groups.items()):
        affected = {}
        references = []
        for day, samples in days.items():
            peers = [v for slot, dates in groups.items() if slot != hour for v in dates.get(day, [])]
            if len(samples) < 3 or len(peers) < 3:
                continue
            baseline = median(peers)
            if median(samples) >= max(factor * baseline, baseline + extra_ms):
                affected[day] = samples
                references.append(baseline)
        if len(affected) >= min_days:
            findings.append({"kind":"latency", "hour":hour, "dates":sorted(affected), "count":sum(map(len, affected.values())),
                             "baseline":median(references), "median":median([median(v) for v in affected.values()])})
    for role, network in networks.items():
        by_hour = defaultdict(list)
        for start, stop in network["outages"]:
            if stop - start >= 60:
                hour, day = window(start)
                by_hour[hour].append(day)
        for hour, dates in sorted(by_hour.items()):
            if len(set(dates)) >= min_days:
                findings.append({"kind":role, "hour":hour, "dates":sorted(set(dates)), "count":len(dates)})
    return findings
