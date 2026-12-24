"""Panel commands that read Recorder: the network quality report, a Journal day and the
inventory comparison.

All are for administrators and read only. A report read a moment ago is answered from the
copy kept for it. They are registered with the other commands of the `ha_network_center/` namespace.
"""

from __future__ import annotations

import logging
from asyncio import shield
from time import monotonic
from typing import TYPE_CHECKING, Any
from uuid import UUID

import probatio as vol
from homeassistant.components import websocket_api
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from ..const import (
    DOMAIN,
)
from ..model.document import _uuid
from ..model.models import node_identifier
from ..sources.provider_settings import DISABLED_SOURCES
from .websocket_api import _entry

if TYPE_CHECKING:
    from homeassistant.components.websocket_api import ActiveConnection
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/inventory_report",
    vol.Optional("start"): vol.Match(r"^\d{4}-\d{2}-\d{2}$"),
    vol.Optional("end"): vol.Match(r"^\d{4}-\d{2}-\d{2}$"),
    vol.Optional("review"): {vol.Required("id"): vol.Match(r"^[0-9a-f]{64}$"), vol.Required("recognized"): bool},
})
@websocket_api.require_admin
@websocket_api.async_response
async def inventory_report(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    if entry := _entry(hass, connection, msg):
        try:
            result = await entry.runtime_data.inventory_monitor.report(msg.get("start"), msg.get("end"), msg.get("review"))
        except ValueError:
            connection.send_error(msg["id"], "stale", "Refresh inventory observations")
            return
        from ..sources.infrastructure import host_network
        disabled = entry.options.get(DISABLED_SOURCES, ())
        if result["current"]:
            current = await host_network() if "network_manager" not in disabled else {}
            if "dhcp" in disabled:
                current.pop("dhcp_server", None)
            result["live_host"] = current
        connection.send_result(msg["id"], result)


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/network_quality",
    vol.Required("days"): vol.In((1, 7, 30)),
    vol.Optional("node_id"): vol.All(str, _uuid),
})
@websocket_api.require_admin
@websocket_api.async_response
async def network_quality(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Read a bounded period from Recorder without performing network probes."""
    from datetime import timedelta

    from homeassistant.components.recorder import get_instance

    from ..history.network_quality import read_quality

    if not (entry := _entry(hass, connection, msg)):
        return
    if "recorder" not in hass.config.components:
        connection.send_error(msg["id"], "unavailable", "Recorder unavailable")
        return
    registry = er.async_get(hass)
    sources = {}
    if key := msg.get("node_id"):
        if UUID(key) not in entry.runtime_data.topology.nodes:
            connection.send_error(msg["id"], "unknown_node", "Unknown equipment")
            return
        entity = registry.async_get_entity_id("sensor", DOMAIN, f"{node_identifier(entry.entry_id, UUID(key))}_status")
        if entity:
            sources["device"] = entity
    for role, suffix in (("lan", "status"), ("wan", "wan")):
        if entity := registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{suffix}"):
            sources[role] = entity
    # Measurements are read without their attributes: their unit is the one they declare now.
    units: dict[str, str | None] = {}
    for role in ("latency", "upload", "download"):
        entity = entry.runtime_data.wan_settings.get(f"wan_{role}_entity")
        if entity and (current := entry.runtime_data.source_states.get(entity)) is not None:
            sources[role] = entity
            units[role] = current.attributes.get("unit_of_measurement")
    end = dt_util.utcnow()
    runtime = entry.runtime_data
    key = (msg["days"], tuple(sorted(sources.items())))
    # A report read in the last few minutes is answered again: the past it describes is
    # fixed, and the period still running moves by minutes only.
    if (cached := runtime.quality_cache.get(key)) and monotonic() - cached[0] < QUALITY_CACHE_SECONDS:
        _LOGGER.debug("Network quality answered from the recent read: days=%d", msg["days"])
        connection.send_result(msg["id"], cached[1])
        return
    generation = runtime.assembled_generation
    job = (generation, *key)
    if job not in runtime.quality_reads:
        future = get_instance(hass).async_add_executor_job(
            read_quality, hass, sources, end - timedelta(days=msg["days"]), end, msg["days"], units, dict(runtime.thresholds))
        runtime.quality_reads[job] = future
        future.add_done_callback(lambda _: runtime.quality_reads.pop(job, None))
    started = monotonic()
    try:
        result = await shield(runtime.quality_reads[job])
    except Exception as err:  # noqa: BLE001 - a failed Recorder read must reach the panel as an error
        # The error type only: a database message can quote recorded states.
        _LOGGER.warning("Network quality could not be read: days=%d, error=%s", msg["days"], type(err).__name__)
        connection.send_error(msg["id"], "unavailable", "Recorder read failed")
        return
    now = monotonic()
    # Reports past their few minutes are dropped: the cache holds what can still be answered.
    for stale in [item for item, (read_at, _) in runtime.quality_cache.items() if now - read_at >= QUALITY_CACHE_SECONDS]:
        del runtime.quality_cache[stale]
    if runtime.assembled_generation == generation:
        runtime.quality_cache[key] = (now, result)
    else:
        _LOGGER.debug("Network quality read with former settings not kept: days=%d", msg["days"])
    _LOGGER.debug("Read network quality: days=%d, sources=%d, hourly_metrics=%d, duration_ms=%d",
                  msg["days"], len(sources), len(result.get("hourly_metrics", ())), (monotonic() - started) * 1000)
    connection.send_result(msg["id"], result)


# Past Journal days kept assembled, newest last.
JOURNAL_CACHE_DAYS = 40
# How long a network quality report, or a Journal view that includes the present, is answered
# again without reading Recorder: reopening a tab stays immediate, and the present moves little.
QUALITY_CACHE_SECONDS = 300
RECENT_JOURNAL_SECONDS = 30


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/journal_day",
    vol.Optional("date"): vol.Match(r"^\d{4}-\d{2}-\d{2}$"),
    vol.Optional("node_id"): vol.All(str, _uuid),
})
@websocket_api.require_admin
@websocket_api.async_response
async def journal_day(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Assemble one Journal day, or the last 24 hours of one equipment, from what is recorded.

    A date reads that local calendar day; without one, the 24 hours before now. A past day
    no longer changes and is kept assembled; identical requests share one Recorder read.
    """
    from datetime import timedelta

    from homeassistant.components.recorder import get_instance

    from ..history.journal_day import assemble_day, day_bounds, read_history
    from ..history.journal_sources import journal_entities, journal_inputs

    if not (entry := _entry(hass, connection, msg)):
        return
    if "recorder" not in hass.config.components:
        connection.send_error(msg["id"], "unavailable", "Recorder unavailable")
        return
    runtime = entry.runtime_data
    node = msg.get("node_id")
    if node is not None and UUID(node) not in runtime.topology.nodes:
        connection.send_error(msg["id"], "unknown_node", "Unknown equipment")
        return
    now = dt_util.utcnow()
    if "date" in msg:
        try:
            start, end = day_bounds(msg["date"], dt_util.get_time_zone(hass.config.time_zone))
        except ValueError:
            connection.send_error(msg["id"], "invalid_format", "Unknown date")
            return
    else:
        start, end = now - timedelta(hours=24), now
    key = (msg.get("date") or "last_24_hours", node)
    past = end <= now - timedelta(minutes=1)
    if past and key in runtime.journal_days:
        connection.send_result(msg["id"], runtime.journal_days[key])
        return
    if not past and (recent := runtime.journal_recent.get(key)) and monotonic() - recent[0] < RECENT_JOURNAL_SECONDS:
        connection.send_result(msg["id"], recent[1])
        return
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
    except Exception as err:  # noqa: BLE001 - a failed Recorder read must reach the panel as an error
        _LOGGER.warning("Journal day could not be read: error=%s", type(err).__name__)
        connection.send_error(msg["id"], "unavailable", "Recorder read failed")
        return
    inputs = journal_inputs(runtime, start.timestamp(), end.timestamp(), history, entities, node, now.timestamp())
    result = assemble_day(inputs)
    retention = now - timedelta(days=get_instance(hass).keep_days)
    result.update(date=msg.get("date"), partial=start < retention, retention_start=retention.timestamp())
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
        runtime.journal_recent = {view: entry for view, entry in runtime.journal_recent.items()
                                  if moment - entry[0] < RECENT_JOURNAL_SECONDS}
        runtime.journal_recent[key] = (moment, result)
    connection.send_result(msg["id"], result)
