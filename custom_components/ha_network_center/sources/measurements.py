"""Read valid Home Assistant observations and normalize measurement units."""

from __future__ import annotations

import math

from homeassistant.const import ATTR_DEVICE_CLASS, ATTR_UNIT_OF_MEASUREMENT, UnitOfDataRate, UnitOfPower, UnitOfTime
from homeassistant.core import State
from homeassistant.util.unit_conversion import DataRateConverter, DurationConverter, PowerConverter

from ..model.freshness import observation_issue


def connectivity(state: State | None, now: float, max_age: float) -> tuple[str, str]:
    issue = observation_issue(state, now, max_age)
    if issue is not None or state is None:
        return "unknown", issue or "missing"
    if state.domain != "binary_sensor" or state.attributes.get(ATTR_DEVICE_CLASS) != "connectivity":
        return "unknown", "incompatible_source"
    if state.state not in ("on", "off"):
        return "unknown", "invalid_value"
    return ("online" if state.state == "on" else "offline"), "observed"


# A latency of this much or more is a failed measurement, not a round trip: a speed test whose
# probe timed out reports the wait (five seconds and its usual few milliseconds, or half an
# hour). The current reading is shown as failed, and the quality report counts it as
# discarded and keeps it out of medians, charts and patterns. This is the default of the
# threshold an administrator may change (Configuration › Thresholds).
LATENCY_CEILING_MS = 5_000.0

MEASUREMENTS = {
    "download": (DataRateConverter, UnitOfDataRate.MEGABITS_PER_SECOND),
    "traffic": (DataRateConverter, UnitOfDataRate.MEGABITS_PER_SECOND),
    "upload": (DataRateConverter, UnitOfDataRate.MEGABITS_PER_SECOND),
    "latency": (DurationConverter, UnitOfTime.MILLISECONDS),
    "power": (PowerConverter, UnitOfPower.WATT),
}


def measurement(state: State | None, kind: str, now: float, max_age: float,
                ceiling: float = LATENCY_CEILING_MS) -> tuple[float | None, str]:
    """Read one measurement in its normalized unit; ``ceiling`` is the latency that counts as failed."""
    issue = observation_issue(state, now, max_age)
    if issue is not None or state is None:
        return None, issue or "missing"
    converter, target = MEASUREMENTS[kind]
    unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
    # An attribute can hold anything: only a text can be one of the units.
    if state.domain != "sensor" or not isinstance(unit, str) or unit not in converter.VALID_UNITS:
        return None, "incompatible_unit"
    try:
        value = float(state.state)
        if math.isfinite(value) and value >= 0:
            normalized = converter.convert(value, unit, target)
            if kind == "latency" and math.isfinite(normalized) and normalized >= ceiling:
                return None, "failed_measurement"
            if math.isfinite(normalized):
                return round(normalized, 3), "observed"
    except (ValueError, OverflowError):
        pass
    return None, "invalid_value"
