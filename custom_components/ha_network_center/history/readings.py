"""What the panel and the weekly summary read from Recorder: a Journal day and a quality report.

Each reading is shared by the requests made at the same time, and kept for as long as it cannot
change: a past day once it is over, a report for a few minutes. What was read with a former time
zone or former thresholds is answered to whoever asked for it, and never kept.
"""

from __future__ import annotations

import logging
from asyncio import shield
from datetime import datetime, timedelta
from time import monotonic
from typing import TYPE_CHECKING, Any
from uuid import UUID

from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from ..const import DOMAIN
from ..model.models import node_identifier
from .journal_day import assemble_day, day_bounds, read_history
from .journal_sources import journal_entities, journal_inputs
from .network_quality import read_quality

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
# Past Journal days kept assembled, newest last.
JOURNAL_CACHE_DAYS = 40
# How long a network quality report, or a Journal view that includes the present, is answered
# again without reading Recorder: reopening a tab stays immediate, and the present moves little.
QUALITY_CACHE_SECONDS = 300
RECENT_JOURNAL_SECONDS = 30


class HistoryUnavailable(Exception):
    """Recorder is not there, or could not be read."""


def period_start(now: datetime, days: int) -> datetime:
    """The midnight a period of calendar days starts at: today and the days before it, in the time zone of Home Assistant.

    Seven days are seven days on the calendar, as the summary of the week counts them: the last
    168 hours would reach an eighth one, and show it as a day of the period.
    """
    return dt_util.as_utc(dt_util.start_of_local_day(dt_util.as_local(now).date() - timedelta(days=days - 1)))


async def quality_report(hass: HomeAssistant, entry: ConfigEntry, days: int, node_id: str | None = None, *, alone: bool = False,
                         since: datetime | None = None) -> dict[str, Any]:
    """The network quality over the last days, beside one equipment when it is named.

    ``alone`` reads that equipment without the Internet access nor the measurements: the status
    of the local network stays, which dates the last moments of a run Home Assistant did not close.
    One day is the last 24 hours; several are days of the calendar, today included. ``since``
    starts the period at another moment.
    """
    from homeassistant.components.recorder import get_instance

    if "recorder" not in hass.config.components:
        raise HistoryUnavailable("Recorder unavailable")
    runtime = entry.runtime_data
    registry = er.async_get(hass)
    sources = {}
    if node_id:
        entity = registry.async_get_entity_id("sensor", DOMAIN, f"{node_identifier(entry.entry_id, UUID(node_id))}_status")
        if entity:
            sources["device"] = entity
    for role, suffix in (("lan", "status"), *(() if alone else (("wan", "wan"),))):
        if entity := registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{suffix}"):
            sources[role] = entity
    # Measurements are read without their attributes: their unit is the one they declare now.
    units: dict[str, str | None] = {}
    for role in () if alone else ("latency", "upload", "download"):
        entity = runtime.wan_settings.get(f"wan_{role}_entity")
        if entity and (current := runtime.source_states.get(entity)) is not None:
            sources[role] = entity
            units[role] = current.attributes.get("unit_of_measurement")
    end = dt_util.utcnow()
    if since is None and days > 1:
        since = period_start(end, days)
    key = (days, since.timestamp() if since else None, tuple(sorted(sources.items())))
    # A report read in the last few minutes is answered again: the past it describes is
    # fixed, and the period still running moves by minutes only.
    if (cached := runtime.quality_cache.get(key)) and monotonic() - cached[0] < QUALITY_CACHE_SECONDS:
        _LOGGER.debug("Network quality answered from the recent read: days=%d", days)
        kept: dict[str, Any] = cached[1]
        return kept
    generation = runtime.assembled_generation
    job = (generation, *key)
    if job not in runtime.quality_reads:
        future = get_instance(hass).async_add_executor_job(
            read_quality, hass, sources, since or end - timedelta(days=days), end, days, units, dict(runtime.thresholds))
        runtime.quality_reads[job] = future
        future.add_done_callback(lambda _: runtime.quality_reads.pop(job, None))
    started = monotonic()
    try:
        result: dict[str, Any] = await shield(runtime.quality_reads[job])
    except Exception as err:
        # The error type only: a database message can quote recorded states.
        _LOGGER.warning("Network quality could not be read: days=%d, error=%s", days, type(err).__name__)
        raise HistoryUnavailable("Recorder read failed") from None
    now = monotonic()
    # Reports past their few minutes are dropped: the cache holds what can still be answered.
    for stale in [item for item, (read_at, _) in runtime.quality_cache.items() if now - read_at >= QUALITY_CACHE_SECONDS]:
        del runtime.quality_cache[stale]
    if runtime.assembled_generation == generation:
        runtime.quality_cache[key] = (now, result)
    else:
        _LOGGER.debug("Network quality read with former settings not kept: days=%d", days)
    _LOGGER.debug("Read network quality: days=%d, sources=%d, hourly_metrics=%d, duration_ms=%d",
                  days, len(sources), len(result.get("hourly_metrics", ())), (monotonic() - started) * 1000)
    return result


async def journal_view(hass: HomeAssistant, entry: ConfigEntry, date: str | None, node: str | None = None) -> dict[str, Any]:
    """One Journal day, or the 24 hours before now without a date, of the network or of one equipment.

    A past day no longer changes and is kept assembled; identical requests share one Recorder
    read. A date that is none raises ``ValueError``.
    """
    from homeassistant.components.recorder import get_instance

    if "recorder" not in hass.config.components:
        raise HistoryUnavailable("Recorder unavailable")
    runtime = entry.runtime_data
    now = dt_util.utcnow()
    if date is not None:
        start, end = day_bounds(date, dt_util.get_time_zone(hass.config.time_zone))
    else:
        start, end = now - timedelta(hours=24), now
    key = (date or "last_24_hours", node)
    past = end <= now - timedelta(minutes=1)
    if past and key in runtime.journal_days:
        held: dict[str, Any] = runtime.journal_days[key]
        return held
    if not past and (recent := runtime.journal_recent.get(key)) and monotonic() - recent[0] < RECENT_JOURNAL_SECONDS:
        return recent[1]
    chosen = [UUID(node)] if node is not None else list(runtime.topology.nodes)
    entities = journal_entities(er.async_get(hass), entry.entry_id, chosen)
    generation = runtime.assembled_generation
    job = (generation, *key)
    if job not in runtime.journal_reads:
        future = get_instance(hass).async_add_executor_job(read_history, hass, entities.all(), start, min(end, now))
        runtime.journal_reads[job] = future
        future.add_done_callback(lambda _: runtime.journal_reads.pop(job, None))
    started = monotonic()
    try:
        history = await shield(runtime.journal_reads[job])
    except Exception as err:
        _LOGGER.warning("Journal day could not be read: error=%s", type(err).__name__)
        raise HistoryUnavailable("Recorder read failed") from None
    inputs = journal_inputs(runtime, start.timestamp(), end.timestamp(), history, entities, node, now.timestamp())
    result = assemble_day(inputs)
    retention = now - timedelta(days=get_instance(hass).keep_days)
    result.update(date=date, partial=start < retention, retention_start=retention.timestamp())
    _LOGGER.debug("Assembled a Journal day: scope=%s, entries=%d, routine=%d, past=%s, duration_ms=%d",
                  "equipment" if node else "network", len(result["entries"]), result["counts"]["routine"], past,
                  (monotonic() - started) * 1000)
    if runtime.assembled_generation != generation:
        # Read with a former time zone or thresholds: answered, never kept.
        _LOGGER.debug("Journal day read with former settings not kept")
    elif past:
        runtime.journal_days[key] = result
        while len(runtime.journal_days) > JOURNAL_CACHE_DAYS:
            runtime.journal_days.pop(next(iter(runtime.journal_days)))
    else:
        # Views of the present expire quickly: drop the expired ones while adding this one.
        moment = monotonic()
        runtime.journal_recent = {view: kept for view, kept in runtime.journal_recent.items()
                                  if moment - kept[0] < RECENT_JOURNAL_SECONDS}
        runtime.journal_recent[key] = (moment, result)
    return result
