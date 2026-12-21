"""When the identification probes and reverse DNS ask a device again: the interrogation cycle.

An administrator sets how often a device is asked (``probe_interval_hours``, 1 hour to
30 days) and, optionally, the local hour a cycle opens at (``probe_start_hour``). Without an
hour, a device is asked again once the interval has passed since its last question, as the
address readings find it. With an hour, cycles open at that hour: every day, or every N days
for an interval in whole days, counted in calendar days so that daylight saving changes do
not move them; every N hours from that hour within the day for an interval under a day. A
device absent when its cycle opens is asked as soon as a reading finds it, before the cycle
ends. An interrogation the administrator asks (``forced_at``) makes every device due once,
even one already asked in the cycle.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

from .const import PROBE_INTERVAL_HOURS, PROBE_START_HOUR, SUPERVISION_DEFAULTS, SUPERVISION_RANGES

# The calendar day cycles of several days are counted from, so that they fall on the same days whatever the start.
_REFERENCE = date(2026, 1, 1)


def interval_hours(options: Mapping[str, Any]) -> int:
    """The interval in force: the stored one when it is a whole number in range, else the default."""
    low, high = SUPERVISION_RANGES[PROBE_INTERVAL_HOURS]
    value = options.get(PROBE_INTERVAL_HOURS)
    if isinstance(value, int) and not isinstance(value, bool) and low <= value <= high:
        return value
    return SUPERVISION_DEFAULTS[PROBE_INTERVAL_HOURS]


def start_hour(options: Mapping[str, Any]) -> int | None:
    """The local hour a cycle opens at, or None when no hour is fixed."""
    value = options.get(PROBE_START_HOUR)
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 23 else None


def _at(day: date, hour: int) -> float:
    """The timestamp of a local hour on a local day, in Home Assistant's time zone."""
    return datetime.combine(day, time(hour), tzinfo=dt_util.get_default_time_zone()).timestamp()


def _anchor_day(now: float, hour: int) -> date:
    """The local day whose opening hour is the latest at or before now: today, else yesterday."""
    today = dt_util.as_local(dt_util.utc_from_timestamp(now)).date()
    return today if _at(today, hour) <= now else today - timedelta(days=1)


def cycle_start(now: float, hours: int, hour: int | None) -> float | None:
    """When the cycle in progress opened, or None when no hour is fixed (each device keeps its own interval)."""
    if hour is None:
        return None
    day = _anchor_day(now, hour)
    if hours % 24 == 0:
        # Every N days, counted in calendar days from a fixed day.
        days = hours // 24
        day -= timedelta(days=(day - _REFERENCE).days % days)
        return _at(day, hour)
    if hours < 24:
        # Every N hours from the hour of the day; the count starts again at that hour each day.
        opened = _at(day, hour)
        return opened + math.floor((now - opened) / (hours * 3600)) * hours * 3600
    # An interval over a day that is not whole days: every N hours from the hour of the fixed day.
    origin = _at(_REFERENCE, hour)
    return origin + math.floor((now - origin) / (hours * 3600)) * hours * 3600


def next_cycle(now: float, hours: int, hour: int | None) -> float | None:
    """When the next cycle opens, or None when no hour is fixed."""
    opened = cycle_start(now, hours, hour)
    if opened is None or hour is None:
        return None
    if hours % 24 == 0:
        day = dt_util.as_local(dt_util.utc_from_timestamp(opened)).date() + timedelta(days=hours // 24)
        return _at(day, hour)
    following = opened + hours * 3600
    if hours < 24:
        # The count of a day stops at the next opening hour, counted from the day the count
        # started on: a cycle that crossed midnight still ends at that morning's hour.
        return min(following, _at(_anchor_day(now, hour) + timedelta(days=1), hour))
    return following


def due(asked_at: Any, now: float, hours: int, hour: int | None, forced_at: float | None = None) -> bool:
    """Whether a device last asked at ``asked_at`` (None: never) is to be asked now."""
    if not isinstance(asked_at, (int, float)) or isinstance(asked_at, bool) or not math.isfinite(asked_at):
        return True
    if forced_at is not None and asked_at < forced_at:
        return True
    opened = cycle_start(now, hours, hour)
    if opened is None:
        return now - asked_at >= hours * 3600
    return asked_at < opened
