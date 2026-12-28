"""Sends the summary of the week to the recipients of the alerts, on the day and at the hour chosen.

Off until an administrator turns it on. A week with nothing to look at and nothing broken sends
nothing. The hour is looked at every hour: a summary missed because Home Assistant was stopped
leaves when it is back, within a day; later it is given up, the next one being near. Turning the
summary on, or changing its day or its hour, never sends the one of a moment already past.
"""

from __future__ import annotations

import logging
from asyncio import Lock
from collections.abc import Callable, Mapping
from datetime import datetime, time, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import callback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util

from ..alerts.alert_messages import band_text, plain
from ..alerts.alert_settings import AlertSettings
from ..const import DOMAIN, SUPERVISION_ENABLED
from ..model.finite import is_finite
from .readings import HistoryUnavailable
from .week_summary import read_week

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
# How late a summary may still leave.
LATE = timedelta(days=1)
# How many devices or sources a line names; the others are counted.
MOST_NAMES = 5
# The words of the message, in English until those of Home Assistant's language are read. Each line
# is a label and its figure, so that no language has to agree with a count.
WEEK_WORDS = {
    "title": "Network Center: your week", "figures": "Failures: {faults} · Internet outages: {outages} · short absences: {absences}",
    "outage_time": "Time without Internet: {duration}", "fault_open": "Not answering: {names}", "sources": "Sources that no longer answer: {names}",
    "latency": "High latency from {start} to {end}: {median} ms, against {baseline} ms", "recurring_wan": "Internet outages from {start} to {end}, on several days",
    "recurring_lan": "Local network trouble from {start} to {end}, on several days", "unstable": "Often change state: {names}",
    "radio_unstable": "Radios that keep changing channel: {names}",
    "weak": "Weak Wi-Fi signal: {names}", "wifi": "Wi-Fi advice to read: {count}", "waiting": "New devices to sort: {count}", "more": "{names} and {count} more",
}


def week_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """The schedule last seen and the moment last dealt with."""
    return Store(hass, 1, f"ha_network_center.{entry_id}.week_report", private=True)


def last_moment(now: datetime, day: int, hour: int) -> datetime:
    """The latest moment of the schedule, at ``now`` (local) or before it."""
    date = now.date() - timedelta(days=(now.weekday() - day) % 7)
    found = datetime.combine(date, time(hour), now.tzinfo)
    return found if found <= now else datetime.combine(date - timedelta(days=7), time(hour), now.tzinfo)


def _named(words: Mapping[str, str], names: list[str]) -> str:
    kept = ", ".join(names[:MOST_NAMES])
    return kept if len(names) <= MOST_NAMES else words["more"].replace("{names}", kept).replace("{count}", str(len(names) - MOST_NAMES))


def _radio(item: Mapping[str, Any], language: str) -> str:
    """A radio by its equipment and its band, with its place among the radios of that band when there are several."""
    band = band_text(f"{item['band_ghz']:g}", language) if item.get("band_ghz") else ""
    place = f"{band} – {item['index']}" if band and item.get("index") else band
    return plain(item["name"]) + (f" ({place})" if place else "")


def week_message(words: Mapping[str, str], week: Mapping[str, Any], duration: Callable[[float], str], language: str = "en") -> tuple[str, str] | None:
    """The title and the text of the summary; None for a week with nothing to look at and nothing broken."""
    look, internet, faults = week["look"], week["internet"], week["faults"]["count"]
    if not look and not internet["outages"] and not faults:
        return None

    def say(key: str, **values: object) -> str:
        text = words[key]
        for name, value in values.items():
            text = text.replace("{" + name + "}", str(value))
        return text

    lines = [say("figures", faults=faults, outages=internet["outages"], absences=week["absences"]["count"])]
    if internet["outages"]:
        lines.append(say("outage_time", duration=duration(internet["seconds"])))
    if silent := [plain(item["name"]) for item in look if item["kind"] == "fault_open"]:
        lines.append(say("fault_open", names=_named(words, silent)))
    if unstable := [plain(item["name"]) for item in look if item["kind"] == "unstable"]:
        lines.append(say("unstable", names=_named(words, unstable)))
    if radios := [_radio(item, language) for item in look if item["kind"] == "radio_unstable"]:
        lines.append(say("radio_unstable", names=_named(words, radios)))
    for item in look:
        if item["kind"] == "recurring":
            span = {"start": f"{item['hour']:02d}:00", "end": f"{(item['hour'] + 4) % 24:02d}:00"}
            key = "latency" if item["what"] == "latency" else "recurring_wan" if item["what"] == "wan" else "recurring_lan"
            lines.append(say(key, **span, median=item.get("median", ""), baseline=item.get("baseline", "")))
        elif item["kind"] in ("sources", "weak"):
            lines.append(say(item["kind"], names=_named(words, [plain(name) for name in item["names"]])))
        elif item["kind"] in ("wifi", "waiting"):
            lines.append(say(item["kind"], count=item["count"]))
    return words["title"], "\n".join(lines)


def schedule_week_report(hass: HomeAssistant, entry: ConfigEntry) -> Callable[[], None]:
    """Look at the hour every hour, and at once when the settings change; the answer ends it all.

    Each look is a task of the entry: an unload cancels it and waits for its end.
    """
    store, lock = week_store(hass, entry.entry_id), Lock()

    async def words() -> dict[str, str]:
        messages = await async_get_translations(hass, hass.config.language, "exceptions", [DOMAIN])
        return {key: messages.get(f"component.{DOMAIN}.exceptions.week_{key}.message", text) for key, text in WEEK_WORDS.items()}

    async def look() -> None:
        async with lock:
            settings = AlertSettings.read(entry.options)
            if entry.state is not ConfigEntryState.LOADED:
                return
            stored = await store.async_load()
            known = stored if isinstance(stored, dict) else {}
            if not settings.week:
                # Turned off: a later start does not send what was missed meanwhile.
                if known:
                    await store.async_remove()
                return
            now = dt_util.now()
            moment, schedule = last_moment(now, settings.week_day, settings.week_hour), [settings.week_day, settings.week_hour]
            told = known.get("told")
            if known.get("schedule") != schedule or not is_finite(told) or not 0 <= told <= (now + LATE).timestamp():
                # A first look, another moment chosen, or a store that holds no time a clock can have written.
                await store.async_save({"schedule": schedule, "told": moment.timestamp()})
                return
            if told >= moment.timestamp():
                return
            if now - moment <= LATE:
                if not entry.options.get(SUPERVISION_ENABLED, True):
                    # Nothing is told during a pause: the summary leaves with the resume, while it is not too late.
                    return
                try:
                    message = week_message(await words(), await read_week(hass, entry), entry.runtime_data.alert_writer.duration,
                                           hass.config.language)
                except HistoryUnavailable as err:
                    _LOGGER.info("Weekly summary waits for the next hour: %s", err)
                    return
                if entry.state is not ConfigEntryState.LOADED or AlertSettings.read(entry.options) != settings:
                    # The settings changed while the week was read: the look they asked for decides, right after this one.
                    return
                if message:
                    entry.runtime_data.queue_notification(f"ha_network_center_{entry.entry_id}_week", *message, purpose="week")
                _LOGGER.info("Weekly summary dealt with: sent=%s", message is not None)
            await store.async_save({"schedule": schedule, "told": moment.timestamp()})

    @callback
    def start(_now: Any = None) -> None:
        entry.async_create_background_task(hass, look(), "ha_network_center weekly summary")

    async def changed(_hass: HomeAssistant, _entry: ConfigEntry) -> None:
        start()

    # A few seconds after the hour, once the states of the hour are written.
    ends = [async_track_time_change(hass, start, minute=0, second=20), async_at_started(hass, start), entry.add_update_listener(changed)]

    def stop() -> None:
        for end in ends:
            end()

    return stop
