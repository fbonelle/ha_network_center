"""The automatic passes of the discovery mechanisms, counted per local day for the Journal.

Every pass of automatic discovery, every address reading, every reading in which the
identification probes or reverse DNS asked something, adds to the counters of its local day:
the Journal shows one routine line per mechanism and per day instead of one line per pass
(about three hundred a day at the default period). The counters are local operational state,
kept for 40 days across restarts and removed with the integration; nothing is written to the
Recorder for a pass. A manual discovery and a failed pass have their own Journal lines.

A pass only moves counters, so they are written like the reading times of the other stores
(see ``store_writes``): one write an hour at most, with Home Assistant's delayed write, which
is also made when Home Assistant stops, and at once at an unload. A crash loses at most an
hour of counts, never a Journal line.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any
from uuid import uuid4

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from ..model.finite import is_finite
from .store_writes import GROUPED_WRITE_SECONDS

_LOGGER = logging.getLogger(__name__)

# The mechanisms counted, in the order the Journal lists them.
MECHANISMS = ("discovery", "addresses", "probes", "reverse_dns")
# Days kept, the day in progress included: as long as the Journal keeps its assembled days.
KEPT_DAYS = 40


def run_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"ha_network_center.{entry_id}.runs", private=True)


def failure_line(entry_id: str, mechanism: str, stage: str, error: str, automatic: bool) -> dict[str, Any]:
    """The Journal record of a pass that failed: the mechanism, the step it failed at and the error type, never its text."""
    return {"kind": "discovery_failed", "change_id": uuid4().hex, "occurred_at": dt_util.utcnow().isoformat(),
            "key": entry_id, "name": "", "sources": [], "facts": {"mechanism": mechanism, "stage": stage, "error": error[:60],
                                                                 "automatic": automatic}}


def _number(value: Any) -> bool:
    return is_finite(value)


class RunLog:
    """Counters of the automatic passes, per local day and per mechanism."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self.store = run_store(hass, entry_id)
        # Local date (YYYY-MM-DD) → mechanism → counter or latest value → number.
        self.days: dict[str, dict[str, dict[str, float]]] = {}
        # Counters waiting for their grouped write: the unload writes them at once (see ``payload``).
        self.pending = False

    async def restore(self) -> None:
        """Read the saved counters, setting aside a day or a counter that cannot be read."""
        stored = await self.store.async_load()
        days = stored.get("days") if isinstance(stored, dict) else None
        if not isinstance(days, dict):
            return
        dropped = 0
        for day, mechanisms in days.items():
            try:
                date.fromisoformat(day)
            except (TypeError, ValueError):
                dropped += 1
                continue
            if not isinstance(mechanisms, dict):
                dropped += 1
                continue
            kept = {mechanism: {name: value for name, value in counters.items() if isinstance(name, str) and _number(value)}
                    for mechanism, counters in mechanisms.items() if mechanism in MECHANISMS and isinstance(counters, dict)}
            self.days[day] = {mechanism: counters for mechanism, counters in kept.items() if counters}
        if dropped:
            _LOGGER.debug("Discarded unreadable pass counters: days=%d", dropped)
        self._prune(dt_util.now().date())

    def add(self, mechanism: str, at: float, counts: Mapping[str, float] | None = None,
            latest: Mapping[str, float] | None = None) -> None:
        """Count one pass: ``counts`` add up over the day, ``latest`` keep the value of the last pass."""
        today = dt_util.as_local(dt_util.utc_from_timestamp(at)).date()
        bucket = self.days.setdefault(today.isoformat(), {}).setdefault(mechanism, {})
        for name, value in (counts or {}).items():
            bucket[name] = bucket.get(name, 0) + value
        bucket.update(latest or {})
        bucket["last"] = at
        self._prune(today)
        if not self.pending:
            # Scheduled once and never pushed back: the write that is waiting is made at its time, with the
            # counters of every pass that came meanwhile.
            self.pending = True
            self.store.async_delay_save(self.payload, GROUPED_WRITE_SECONDS)

    def payload(self) -> dict[str, Any]:
        """What the store holds; reading it for a write means nothing waits any longer."""
        self.pending = False
        return {"days": self.days}

    def day(self, local_date: str) -> dict[str, dict[str, float]]:
        """The counters of one local day, by mechanism."""
        return {mechanism: dict(counters) for mechanism, counters in self.days.get(local_date, {}).items()}

    def _prune(self, today: date) -> None:
        oldest = (today - timedelta(days=KEPT_DAYS - 1)).isoformat()
        for day in [day for day in self.days if day < oldest]:
            del self.days[day]
