"""Thresholds an administrator may change (Configuration › Thresholds).

Each threshold says from where a reading counts as good, slow, old or unstable. None of
them changes what is probed on the network: the limits of the address sweep and of reverse
DNS are safety bounds and stay fixed. A threshold applies from the next reading and never
creates a Journal line, an incident or an alert by being changed.

The configuration entry stores only the values that differ from their default, under one
option, so a later release may change a default for everyone who never touched it.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, NamedTuple

# The configuration entry option that holds the changed thresholds.
THRESHOLDS = "thresholds"

# Link quality.
SIGNAL_GOOD_DBM = "signal_good_dbm"
SIGNAL_FAIR_DBM = "signal_fair_dbm"
LINK_STALE_MINUTES = "link_stale_minutes"
RESPONSE_FAST_MS = "response_fast_ms"
RESPONSE_SLOW_MS = "response_slow_ms"
RADIO_LOADED_PERCENT = "radio_loaded_percent"
# Wi-Fi changes told in the Journal.
ATTACHMENT_STABLE_MINUTES = "attachment_stable_minutes"
ATTACHMENT_DAILY_LINES = "attachment_daily_lines"
BURST_MIN_CLIENTS = "burst_min_clients"
BURST_WINDOW_MINUTES = "burst_window_minutes"
FLAPPING_TRANSITIONS = "flapping_transitions"
# Network quality report.
AVAILABILITY_GOOD_PERCENT = "availability_good_percent"
AVAILABILITY_FAIR_PERCENT = "availability_fair_percent"
DEGRADED_MINUTES = "degraded_minutes"
LATENCY_FAILED_MS = "latency_failed_ms"
RECURRING_MIN_DAYS = "recurring_min_days"
RECURRING_LATENCY_FACTOR = "recurring_latency_factor"
RECURRING_LATENCY_MS = "recurring_latency_ms"
# Addresses.
ADDRESS_GAP_HOURS = "address_gap_hours"
STALE_IGNORED_DAYS = "stale_ignored_days"
BACKBONE_REVIEW_DAYS = "backbone_review_days"
LAST_RADIO_DAYS = "last_radio_days"
LINK_UNKNOWN_DAYS = "link_unknown_days"
FORGET_SEEN_DAYS = "forget_seen_days"


class Threshold(NamedTuple):
    """One threshold: its default, its accepted range and how many decimals it keeps."""

    default: float
    low: float
    high: float
    decimals: int = 0


# In the order Configuration shows them, group after group.
SPEC: dict[str, Threshold] = {
    SIGNAL_GOOD_DBM: Threshold(-60, -90, -30),
    SIGNAL_FAIR_DBM: Threshold(-70, -100, -40),
    LINK_STALE_MINUTES: Threshold(15, 1, 1440),
    RESPONSE_FAST_MS: Threshold(20, 1, 1000),
    RESPONSE_SLOW_MS: Threshold(100, 2, 4000),
    RADIO_LOADED_PERCENT: Threshold(70, 10, 100),
    ATTACHMENT_STABLE_MINUTES: Threshold(10, 1, 1440),
    ATTACHMENT_DAILY_LINES: Threshold(12, 1, 100),
    BURST_MIN_CLIENTS: Threshold(3, 2, 50),
    BURST_WINDOW_MINUTES: Threshold(2, 1, 60),
    FLAPPING_TRANSITIONS: Threshold(6, 2, 100),
    AVAILABILITY_GOOD_PERCENT: Threshold(99, 50, 100, 1),
    AVAILABILITY_FAIR_PERCENT: Threshold(95, 0, 99.9, 1),
    DEGRADED_MINUTES: Threshold(5, 1, 1440),
    LATENCY_FAILED_MS: Threshold(5000, 500, 60000),
    RECURRING_MIN_DAYS: Threshold(3, 2, 30),
    RECURRING_LATENCY_FACTOR: Threshold(2, 1.1, 10, 1),
    RECURRING_LATENCY_MS: Threshold(30, 1, 1000),
    ADDRESS_GAP_HOURS: Threshold(24, 1, 720),
    STALE_IGNORED_DAYS: Threshold(30, 1, 365),
    BACKBONE_REVIEW_DAYS: Threshold(7, 1, 90),
    LAST_RADIO_DAYS: Threshold(30, 1, 365),
    LINK_UNKNOWN_DAYS: Threshold(3, 1, 90),
    FORGET_SEEN_DAYS: Threshold(365, 30, 3650),
}

# Pairs that only make sense in this order: the first value stays strictly below the second.
ORDERED: tuple[tuple[str, str], ...] = (
    (SIGNAL_FAIR_DBM, SIGNAL_GOOD_DBM),
    (RESPONSE_FAST_MS, RESPONSE_SLOW_MS),
    (RESPONSE_SLOW_MS, LATENCY_FAILED_MS),
    (AVAILABILITY_FAIR_PERCENT, AVAILABILITY_GOOD_PERCENT),
)

DEFAULTS: Mapping[str, float] = {key: spec.default for key, spec in SPEC.items()}


def signal_level(dbm: float, limits: Mapping[str, float] = DEFAULTS) -> str:
    """How a signal reads: `good` from the good level, `fair` down to the fair one, `weak` below."""
    return "good" if dbm >= limits[SIGNAL_GOOD_DBM] else "fair" if dbm >= limits[SIGNAL_FAIR_DBM] else "weak"


def _number(key: str, value: Any) -> float | None:
    """A stored or received value as this threshold keeps it, or nothing when it is not acceptable."""
    spec = SPEC[key]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:  # noqa: PLR0124 - NaN
        return None
    number = round(float(value), spec.decimals)
    if not spec.low <= number <= spec.high or (spec.decimals == 0 and number != value):
        return None
    return int(number) if spec.decimals == 0 else number


def refusal(values: Mapping[str, float]) -> str | None:
    """Why a complete set of thresholds is refused: ``order:<lower>:<higher>``, or nothing."""
    for lower, higher in ORDERED:
        if values[lower] >= values[higher]:
            return f"order:{lower}:{higher}"
    return None


def resolve(stored: Any) -> dict[str, float]:
    """The thresholds in force: the defaults, replaced by each acceptable stored value.

    A stored value out of its range is ignored. A stored pair that contradicts itself, which
    only a hand-edited or damaged entry can hold, falls back to the defaults of that pair.
    """
    values = dict(DEFAULTS)
    if isinstance(stored, Mapping):
        for key in SPEC:
            if key in stored and (number := _number(key, stored[key])) is not None:
                values[key] = number
    for lower, higher in ORDERED:
        if values[lower] >= values[higher]:
            values[lower], values[higher] = DEFAULTS[lower], DEFAULTS[higher]
    # Restoring one pair can only widen it, yet the pairs share a value: check once more.
    if refusal(values):
        return dict(DEFAULTS)
    return values


def changed(values: Mapping[str, float]) -> dict[str, float]:
    """What the configuration entry stores: only the values that differ from their default."""
    return {key: values[key] for key in SPEC if key in values and values[key] != DEFAULTS[key]}


def updated(stored: Any, changes: Mapping[str, Any]) -> tuple[dict[str, float] | None, str | None]:
    """Apply received changes (a number, or None to restore the default) to the stored thresholds.

    Returns the option to store, or nothing with the reason of the refusal:
    ``unknown:<key>``, ``range:<key>`` or ``order:<lower>:<higher>``.
    """
    values = resolve(stored)
    for key, value in changes.items():
        if key not in SPEC:
            return None, f"unknown:{key}"
        if value is None:
            values[key] = DEFAULTS[key]
        elif (number := _number(key, value)) is None:
            return None, f"range:{key}"
        else:
            values[key] = number
    if reason := refusal(values):
        return None, reason
    return changed(values), None


def catalogue() -> dict[str, dict[str, float]]:
    """Default, range and decimals of each threshold, for the forms that edit them."""
    return {key: {"default": spec.default, "min": spec.low, "max": spec.high, "decimals": spec.decimals}
            for key, spec in SPEC.items()}
