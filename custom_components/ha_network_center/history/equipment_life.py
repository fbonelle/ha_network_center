"""The last days of one equipment: how steady it was, its access points, its signal, and what to remember.

It is read from what Home Assistant already records: the equipment's own status, the network
changes, and the hourly statistics of its signal sensor when it has one. Nothing is recorded
for it.

When an equipment is there says when somebody is home. Its presence is only told for a
supervised equipment that follows nobody: for the others, the Wi-Fi is summed up without a day
nor an hour, and the lines that would date a presence are left out.

``summarize_life`` is a pure function of its inputs; ``read_life`` gathers them.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from datetime import timedelta
from math import isfinite
from typing import TYPE_CHECKING, Any
from uuid import UUID

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from ..model.attachment import named_or_heard
from ..model.thresholds import SIGNAL_FAIR_DBM, SIGNAL_GOOD_DBM, signal_level
from ..sources.link_quality import link_sources
from ..sources.registry import follows_position
from .journal_day import assemble_day, read_history
from .journal_sources import JournalEntities, journal_entities, journal_inputs
from .readings import HistoryUnavailable, period_start, quality_report

if TYPE_CHECKING:
    from datetime import datetime

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

    from ..model.models import Node

_LOGGER = logging.getLogger(__name__)
PERIODS = (7, 30)
# How many lines are given, the latest first; the others are counted.
MOST_LINES = 20
# Beyond this many, the moves of a device that roams are counted with its access points and no longer listed one by one.
MOST_MOVES = 5
_MOVES = frozenset({"ap_changed", "ap_named_changed"})
_ROAMING = _MOVES | {"band_changed"}
# The families worth keeping in mind. Of an equipment whose presence is not told, only what an administrator did
# is kept: whatever a source reports (a new address, a name, an answer after a switch-off) says that it was there.
_KEPT = frozenset({"faults", "availability", "interventions", "wifi", "discovery"})
_DATING = frozenset({"switched_off_ended", "setting_applied"})
# What the radios of an access point were heard doing: of equipment that is only observed, it says nothing of anybody.
_RADIOS = frozenset({"radio_channel_changed", "radio_channel_unstable", "network_security_changed", "uplink_lost", "uplink_restored"})

type Span = tuple[float, float]


def _overlap(first: float, last: float, spans: Iterable[Span]) -> float:
    return sum(max(0.0, min(last, right) - max(first, left)) for left, right in spans)


def access_points(lines: Iterable[Mapping[str, Any]], online: Sequence[Span], current: str | None, start: float, end: float,
                  disproved: str | None = None) -> dict[str, Any] | None:
    """The share of its time online the equipment spent on each access point, and how many times it moved.

    A move says where the equipment came from and where it went. Between two moves that do not
    follow each other (one a router reported for many clients at once is told on its own) the
    access point is not known, and that time counts for none. The Journal tells what the
    router says: when the last move is to the access point the Wi-Fi listeners prove wrong now
    (``disproved``), the equipment has been under ``current`` since, and has not moved if it came from there.
    """
    moves = sorted((line for line in lines if line["kind"] in _MOVES), key=lambda line: float(line["at"]))
    if not moves and current is None:
        return None
    told = len(moves)
    if moves and disproved is not None and (last := moves[-1]["detail"]).get("after") == disproved:
        moves[-1] = {**moves[-1], "detail": {**last, "after": current}}
        told -= last.get("before") == current
    spent: dict[str, float] = {}

    def stay(name: Any, first: float, last: float) -> None:
        if isinstance(name, str) and name and (seconds := _overlap(first, last, online)):
            spent[name] = spent.get(name, 0.0) + seconds

    if not moves:
        stay(current, start, end)
    else:
        stay(moves[0]["detail"].get("before"), start, float(moves[0]["at"]))
        for move, following in zip(moves, [*moves[1:], None], strict=True):
            after = move["detail"].get("after")
            if following is None or following["detail"].get("before") == after:
                stay(after, float(move["at"]), float(following["at"]) if following else end)
    total = sum(spent.values())
    return {"moves": told, "shares": [{"name": name, "share": seconds / total}
                                            for name, seconds in sorted(spent.items(), key=lambda item: (-item[1], item[0].casefold()))]}


def _paused(told: Mapping[str, Any]) -> dict[str, float]:
    """The part of the unknown time that is known: asleep, under maintenance or switched off on purpose."""
    return {"paused": told["paused"]} if told.get("paused") else {}


def summarize_life(start: float, end: float, lines: Sequence[Mapping[str, Any]], presence: str, report: Mapping[str, Any] | None,
                   online: Sequence[Span], current: str | None, signal: Sequence[tuple[float, float, float]],
                   limits: Mapping[str, float], disproved: str | None = None) -> dict[str, Any]:
    """What the last days of an equipment say, from its Journal lines (the latest first) and what was measured of it."""
    told = presence == "told"
    roams = sum(1 for line in lines if line["kind"] in _MOVES) > MOST_MOVES
    kept = [line for line in lines if line["family"] in _KEPT and not line["routine"] and not (roams and line["kind"] in _ROAMING)
            and (told or (line["family"] == "interventions" and line["kind"] not in _DATING)
                 or (presence == "observed" and line["kind"] in _RADIOS))]
    found: dict[str, Any] = {"start": start, "end": end, "presence": presence, "lines": kept[:MOST_LINES], "more": max(0, len(kept) - MOST_LINES)}
    if told and report is not None and (device := report.get("device")):
        # What Home Assistant no longer keeps is no day without a measurement: the period starts after it.
        days = [bucket for bucket in report["buckets"] if bucket["end"] > start and "device" in bucket["networks"]]
        forgotten = max(0.0, start - report["buckets"][0]["start"]) if report["buckets"] else 0.0
        found["availability"] = {
            "available": device["available"], "down": device["down"], "unknown": max(0.0, device["unknown"] - forgotten), **_paused(device),
            "outages": len(device["outages"]),
            "days": [{"at": bucket["start"], "available": bucket["networks"]["device"]["available"], "down": bucket["networks"]["device"]["down"],
                      "unknown": max(0.0, bucket["networks"]["device"]["unknown"] - max(0.0, start - bucket["start"])), **_paused(bucket["networks"]["device"]),
                      "outages": bucket["networks"]["device"]["outages"]} for bucket in days]}
    if (places := access_points(lines, online, current, start, end, disproved)) is not None:
        found["access_points"] = places
    if signal:
        mean = sum(value for _, value, _ in signal) / len(signal)
        found["signal"] = {"mean": round(mean), "low": round(min(low for *_, low in signal)), "level": signal_level(mean, limits),
                           "good": limits[SIGNAL_GOOD_DBM], "fair": limits[SIGNAL_FAIR_DBM],
                           # A day without a signal is a day away: only an equipment whose presence is told has its days.
                           "days": [{"at": at, "mean": round(value), "low": round(low), "level": signal_level(value, limits)}
                                    for at, value, low in signal] if told else []}
    return found


def _read_states(hass: HomeAssistant, entities: JournalEntities, start: datetime, end: datetime) -> dict[str, list[tuple[float, str, dict[str, Any]]]]:
    """The changes of the equipment's status, and the network changes with what they say; run in the Recorder executor."""
    history = read_history(hass, list(entities.status.values()), start, end, changes_only=True) if entities.status else {}
    return {**history, **(read_history(hass, [entities.changes], start, end) if entities.changes else {})}


def _read_signal(hass: HomeAssistant, entity: str, start: datetime, end: datetime) -> list[tuple[float, float, float]]:
    """The mean and the lowest signal of each day, from the statistics Home Assistant keeps; run in the Recorder executor."""
    from homeassistant.components.recorder.statistics import statistics_during_period  # noqa: PLC0415

    rows = statistics_during_period(hass, start, end, {entity}, "day", None, {"mean", "min"})
    return [(float(row["start"]), float(mean), float(low if (low := row.get("min")) is not None else mean)) for row in rows.get(entity, ())
            if (mean := row.get("mean")) is not None and isfinite(mean) and -120 <= mean < 0]


def _presence(hass: HomeAssistant, node: Node, trackers: Iterable[str]) -> str:
    """Whether the hours of an equipment may be told: not those of one that follows somebody, nor of one that is only observed."""
    entities = er.async_get(hass)
    mine = {entity for entity in (*trackers, node.router_tracker, node.inventory_tracker) if entity}
    if node.device_id:
        mine |= {entry.entity_id for entry in er.async_entries_for_device(entities, node.device_id) if entry.domain == "device_tracker"}
    followed = {str(entity) for person in hass.states.async_all("person") for entity in person.attributes.get("device_trackers") or ()}
    position = any(follows_position(entities.async_get(entity), hass.states.get(entity)) for entity in mine)
    if position or mine & followed:
        return "personal"
    return "observed" if node.importance == "ignored" or node.inventory_hidden else "told"


def _online(rows: Iterable[tuple[Any, ...]], start: float, end: float) -> list[Span]:
    """When the recorded status said online."""
    spans: list[Span] = []
    since: float | None = None
    for stamp, state, *_ in rows:
        moment = min(max(stamp, start), end)
        if state == "online":
            since = moment if since is None else since
        elif since is not None:
            spans.append((since, moment))
            since = None
    if since is not None:
        spans.append((since, end))
    return spans


def _serving(row: Mapping[str, Any], names: Mapping[str, str]) -> str | None:
    """The access point a source names for the equipment now."""
    return names.get(named_or_heard(row) or "") if row.get("link") != "wired" else None


async def read_life(hass: HomeAssistant, entry: ConfigEntry, node_id: str, days: int) -> dict[str, Any]:
    """The last days of one equipment, today included; ``HistoryUnavailable`` when Recorder cannot be read."""
    from homeassistant.components.recorder import get_instance

    if "recorder" not in hass.config.components:
        raise HistoryUnavailable("Recorder unavailable")
    runtime, recorder = entry.runtime_data, get_instance(hass)
    node, now = runtime.topology.nodes[UUID(node_id)], dt_util.utcnow()
    retention = now - timedelta(days=recorder.keep_days)
    first = period_start(now, days)
    start = max(first, retention)
    found = journal_entities(er.async_get(hass), entry.entry_id, [node.node_id])
    entities = JournalEntities(found.status, {}, None, found.changes)
    sensors = link_sources(node, er.async_get(hass), dr.async_get(hass)).signal_sensors or ()
    try:
        history = await recorder.async_add_executor_job(_read_states, hass, entities, start, now)
        # Two signal sensors may be reading other devices: none is taken, as for the signal of now.
        signal = await recorder.async_add_executor_job(_read_signal, hass, sensors[0], first, now) if len(sensors) == 1 else []
    except Exception as err:
        _LOGGER.warning("Equipment history could not be read: days=%d, error=%s", days, type(err).__name__)
        raise HistoryUnavailable("Recorder read failed") from None
    presence = _presence(hass, node, runtime.attached_trackers(node))
    # The same days as the cells of the record, from the midnight the first one starts at.
    report = await quality_report(hass, entry, days, node_id, alone=True, since=first) if presence == "told" else None
    # Each change is told: a period this long would otherwise read as one that keeps changing.
    inputs = replace(journal_inputs(runtime, start.timestamp(), now.timestamp(), history, entities, node_id, now.timestamp()), flapping=1_000_000)
    snapshot = runtime.get_snapshot()
    names = {str(row["node_id"]): str(row.get("name", "")) for row in snapshot["nodes"]}
    row: Mapping[str, Any] = next((item for item in snapshot["nodes"] if item["node_id"] == node_id), {})
    online = _online(history.get(entities.status.get(node_id, ""), ()), start.timestamp(), now.timestamp())
    result = summarize_life(start.timestamp(), now.timestamp(), assemble_day(inputs)["entries"], presence, report, online,
                            _serving(row, names), signal, runtime.thresholds, names.get(row.get("named_wifi_parent_id") or ""))
    _LOGGER.debug("Equipment history read: days=%d, presence=%s, lines=%d, access_points=%d, signal_days=%d", days, presence,
                  len(result["lines"]), len(result.get("access_points", {}).get("shares", ())), len(signal))
    return {"node_id": node_id, "days": days, **({"kept_days": recorder.keep_days} if recorder.keep_days < days else {}), **result}
