"""One local daily recurrence assessment when supervision and Recorder are enabled."""

from __future__ import annotations

import logging
from asyncio import Lock
from collections.abc import Callable, Coroutine, Iterable, Mapping
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from homeassistant.components.recorder import get_instance
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_time_change
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from ..const import DOMAIN, SUPERVISION_ENABLED
from ..model.thresholds import LATENCY_FAILED_MS, RECURRING_LATENCY_FACTOR, RECURRING_LATENCY_MS, RECURRING_MIN_DAYS
from ..storage.journal import journal_committed, record_change
from ..storage.stored_records import decode_patterns
from .network_quality import read_quality

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


_LOGGER = logging.getLogger(__name__)
# The thresholds that decide which patterns a report finds.
PATTERN_THRESHOLDS = (LATENCY_FAILED_MS, RECURRING_MIN_DAYS, RECURRING_LATENCY_FACTOR, RECURRING_LATENCY_MS)


def pattern_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"ha_network_center.{entry_id}.quality_patterns", private=True)


def assessed_sources(hass: HomeAssistant, entry_id: str, runtime: Any) -> dict[str, str]:
    """The integration's LAN and Internet status sensors, and the latency sensor when it reports."""
    registry = er.async_get(hass)
    sources = {}
    for role, suffix in (("lan", "status"), ("wan", "wan")):
        if entity := registry.async_get_entity_id("sensor", DOMAIN, f"{entry_id}_{suffix}"):
            sources[role] = entity
    latency = runtime.wan_settings.get("wan_latency_entity")
    if latency and runtime.source_states.get(latency) is not None:
        sources["latency"] = latency
    return sources


def new_pattern_entries(active: Mapping[str, Mapping[str, Any]], known: Iterable[str], sources: Mapping[str, str],
                        owner: Mapping[str, Any], end: datetime, entry_id: str) -> list[dict[str, Any]]:
    """One Journal entry per recurring pattern that was not active at the previous assessment."""
    pending = []
    for key in sorted(active.keys() - set(known)):
        p = active[key]
        source = sources.get("lan" if p["kind"] == "degraded" else p["kind"])
        pending.append({"kind": "recurring_" + p["kind"], "facts": {
            "change_id": uuid4().hex, "occurred_at": end.isoformat(), "key": owner.get("node_id", entry_id),
            "node": owner.get("node_id"), "name": owner.get("name", "Home Assistant"),
            "sources": [source] if source else [],
            "after": f"{p['hour']:02d}:00–{p['hour']+4:02d}:00 · " + ", ".join(p["dates"])}})
    return pending


async def deliver_pending(hass: HomeAssistant, entry_id: str, store: Store[dict[str, Any]], checkpoint: Mapping[str, Any],
                          active: Callable[[], bool]) -> bool:
    """Write the pending Journal entries one at a time, acknowledging each once Recorder has it.

    Returns False when the assessment stops (unloaded or paused); what is left stays pending.
    """
    pending = checkpoint.get("pending", [])
    while pending:
        if not active():
            return False
        item, *remaining = pending
        record_change(hass, entry_id, item["kind"], **item["facts"])
        await journal_committed(hass)
        await store.async_save({**checkpoint, "pending": remaining})
        pending = remaining
    return True


def _after_start(hass: HomeAssistant, seconds: float, action: Callable[[datetime], Coroutine[Any, Any, None]]) -> Callable[[], None]:
    """Run ``action`` some seconds after Home Assistant has started, or from now once it has; the answer cancels it.

    What it writes waits for Recorder, which waits for the start (see ``has_started``).
    """
    timer: Callable[[], None] | None = None

    @callback
    def started(_hass: HomeAssistant) -> None:
        nonlocal timer
        timer = async_call_later(hass, seconds, action)

    waiting = async_at_started(hass, started)

    def cancel() -> None:
        waiting()
        if timer:
            timer()

    return cancel


def schedule_quality(hass: HomeAssistant, entry: ConfigEntry) -> Callable[[], None]:
    store = pattern_store(hass, entry.entry_id)

    def enabled() -> bool:
        return (entry.state is ConfigEntryState.LOADED and entry.options.get(SUPERVISION_ENABLED, True)
                and "recorder" in hass.config.components)

    lock = Lock()
    retry = None
    finished_day = None
    failed_day = None
    failures = 0
    closed = False

    async def assess(now: datetime) -> None:
        nonlocal retry, finished_day, failed_day, failures
        local = dt_util.as_local(now)
        if (lock.locked() or not enabled()
                or closed or finished_day == local.date()):
            return
        async with lock:
            due = (local.hour, local.minute) >= (8, 5)
            if await evaluate(now, due):
                if due:
                    finished_day = local.date()
            elif not closed:
                if failed_day != local.date():
                    failed_day, failures = local.date(), 0
                failures += 1
                if failures <= 3 and retry is None:
                    retry = async_call_later(hass, 900, retry_once)

    async def retry_once(now: datetime) -> None:
        nonlocal retry
        retry = None
        await assess(now)

    async def deliver(checkpoint: Any) -> bool:
        return await deliver_pending(hass, entry.entry_id, store, checkpoint, lambda: not closed and enabled())

    async def evaluate(now: datetime, due: bool) -> bool:
        try:
            # Read field by field, like every store of the integration: a line that cannot be written is set
            # aside alone, so that it never holds back the ones behind it, nor the search itself.
            prior, rejected = decode_patterns(await store.async_load())
            if rejected:
                _LOGGER.warning("Recurring patterns set aside: reason=unreadable, count=%d", rejected)
                await store.async_save(prior)
            day = dt_util.as_local(now).date().isoformat()
            if not await deliver(prior):
                return False
            if not due or prior.get("day") == day:
                return True
            runtime = entry.runtime_data
            sources = assessed_sources(hass, entry.entry_id, runtime)
            end = dt_util.as_utc(now)
            units = {role: current.attributes.get("unit_of_measurement") for role, entity in sources.items()
                     if role == "latency" and (current := runtime.source_states.get(entity)) is not None}
            report = await get_instance(hass).async_add_executor_job(read_quality, hass, sources, end-timedelta(days=7), end, None, units,
                                                                         dict(runtime.thresholds))
            if closed or not enabled() or entry.runtime_data is not runtime:
                return False
            active = {f"{p['kind']}/{p['hour']}":p for p in report["patterns"]}
            owner: dict[str, Any] = next((n for n in runtime.snapshot.get("nodes", []) if n["node_id"] == str(runtime.observer_id)), {})
            # A pattern is new against the patterns of the last assessment made with the same thresholds:
            # after a threshold change the patterns are taken as they are, without a Journal entry.
            limits = [runtime.thresholds[key] for key in PATTERN_THRESHOLDS]
            known = prior.get("keys", []) if prior.get("limits", limits) == limits else list(active)
            pending = new_pattern_entries(active, known, sources, owner, end, entry.entry_id)
            checkpoint = {"day": day, "keys": sorted(active), "limits": limits, "pending": pending}
            await store.async_save(checkpoint)
            if not await deliver(checkpoint):
                return False
            _LOGGER.debug("Completed daily quality assessment: patterns=%d", len(active))
            return True
        except Exception as err:  # noqa: BLE001 - optional report must not stop supervision
            _LOGGER.warning("Daily quality assessment unavailable: error=%s", type(err).__name__)
            return False

    daily = async_track_time_change(hass, assess, hour=8, minute=5, second=0)
    startup = _after_start(hass, 30, assess)

    def cancel() -> None:
        nonlocal closed
        closed = True
        daily()
        startup()
        if retry:
            retry()
    return cancel
