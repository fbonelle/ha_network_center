"""The analyses of the Wi-Fi channels: asked by an administrator or every hour, and kept for a day.

An analysis runs in a Wi-Fi listener, which listens to every channel in turn. Network Center
asks for it on the command topic of the listener contract, reads what it found through Home
Assistant, and keeps the analyses of the last day in a private store: shares of the time and
counts, channel by channel, never an address nor a name.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from homeassistant.core import callback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store

from ..model.channel_usage import Usage, combine
from ..model.radios import BAND_CHANNELS
from ..sources.channel_analysis import WRITE_TIMEOUT_SECONDS, Analysis, analysis_command, read_analysis
from ..sources.listeners import tell_listener

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

    from ..sources.listeners import ListenerIndex

_LOGGER = logging.getLogger(__name__)
# The analyses of this long before the last one are read together; they are forgotten after a month.
WINDOW_SECONDS = 86_400.0
_FORGOTTEN_SECONDS = 30 * 86_400.0
# Analyses of several listeners this close to each other are one.
_TOGETHER_SECONDS = 600.0
_MAX_PASSES = 200
# The minute of the hour an hourly analysis starts at: away from the hour, where much else runs.
_MINUTE = 23


def analysis_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"ha_network_center.{entry_id}.channel_analysis", private=True)


def _whole(value: Any, least: int, most: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and least <= value <= most


def _stored(value: Any) -> dict[str, Any] | None:
    """One analysis read back from the store, None when it is damaged."""
    if not isinstance(value, Mapping) or not isinstance(value.get("listener"), str) or not isinstance(value.get("channels"), list):
        return None
    times = [value.get("at"), value.get("finished")]
    if any(isinstance(item, bool) or not isinstance(item, (int, float)) or not 0 < item < 1e11 for item in times):
        return None
    channels = [item for item in value["channels"] if isinstance(item, (list, tuple)) and len(item) == 5
                and isinstance(item[0], (int, float)) and not isinstance(item[0], bool) and item[0] in BAND_CHANNELS and _whole(item[1], 1, 233)
                and _whole(item[2], 0, 100) and _whole(item[3], 0, 100) and _whole(item[4], 0, 10_000)]
    return {"listener": value["listener"], "at": float(value["at"]), "finished": float(value["finished"]), "channels": channels}


class ChannelWatch:
    """Asks the listeners for an analysis, follows the one that runs and keeps what was found."""

    def __init__(self, hass: HomeAssistant, entry_id: str, index: Callable[[], ListenerIndex]) -> None:
        self.hass = hass
        self._index = index
        self.store = analysis_store(hass, entry_id)
        self._passes: list[dict[str, Any]] = []
        # An analysis kept since the last write of the store.
        self.waiting = False
        self._loaded = False
        self._last: list[Analysis] = []
        # Set from the options: whether an analysis runs every hour, whether the listeners are read at all, and whether supervision is paused.
        self.hourly = False
        self.enabled: Callable[[], bool] = lambda: True
        self.paused: Callable[[], bool] = lambda: False

    async def load(self) -> None:
        """Take back the analyses kept; a damaged one is set aside alone."""
        stored = await self.store.async_load()
        listed = stored.get("passes") if isinstance(stored, dict) else None
        found = [_stored(item) for item in listed] if isinstance(listed, list) else []
        self._passes = [item for item in found if item is not None]
        if len(self._passes) < len(found):
            _LOGGER.warning("Damaged channel analyses set aside: count=%d", len(found) - len(self._passes))
        self._loaded = True

    @callback
    def schedule(self, entry: ConfigEntry) -> Callable[[], None]:
        """Ask every hour while the option is on; the answer ends it.

        The question is a task of the entry: an unload cancels it and waits for its end, so that
        no listener is asked by a runtime that no longer exists.
        """
        async def ask() -> None:
            try:
                await self.ask()
            except Exception as err:  # noqa: BLE001 - whatever the broker answers, the next hour asks again
                _LOGGER.warning("Hourly channel analysis could not be asked: error=%s", type(err).__name__)

        @callback
        def hour(_now: Any) -> None:
            if self.hourly and self.enabled() and not self.paused():
                entry.async_create_background_task(self.hass, ask(), "ha_network_center hourly channel analysis")
        return async_track_time_change(self.hass, hour, minute=_MINUTE, second=0)

    async def ask(self) -> int:
        """Ask every listener that is ready for an analysis; how many were asked."""
        index = self._index()
        ready = [item.listener_id for item in read_analysis(self.hass, index, time.time()) if item.ready]
        async with asyncio.timeout(WRITE_TIMEOUT_SECONDS):
            for listener_id in ready:
                await tell_listener(self.hass, index.direct.get(listener_id), *analysis_command(listener_id))
        _LOGGER.info("Channel analysis asked: listeners=%d", len(ready))
        return len(ready)

    def follow(self, now: float) -> None:
        """Read where the listeners stand, and keep an analysis that ended since."""
        self._last = read_analysis(self.hass, self._index(), now) if self.enabled() else []
        if not self._loaded:
            return
        kept = {(item["listener"], item["finished"]) for item in self._passes}
        found: list[dict[str, Any]] = [
            {"listener": item.listener_id, "at": min(item.finished, now), "finished": item.finished, "channels": [list(channel) for channel in item.channels]}
            for item in self._last if item.finished is not None and item.channels and (item.listener_id, item.finished) not in kept]
        # A listener tells its last analysis for as long as it has no other: one out of the last day is not taken again.
        latest = max((item["at"] for item in (*self._passes, *found)), default=now)
        new = [item for item in found if item["at"] > latest - WINDOW_SECONDS]
        if not new:
            return
        self._passes = sorted((item for item in (*self._passes, *new) if item["at"] > latest - WINDOW_SECONDS), key=lambda item: item["at"])[-_MAX_PASSES:]
        self.waiting = True
        self.store.async_delay_save(self._written, 1.0)
        _LOGGER.info("Channel analysis kept: channels=%d, kept=%d", sum(len(item["channels"]) for item in new), len(self._passes))

    def payload(self) -> dict[str, Any]:
        return {"passes": self._passes}

    def _written(self) -> dict[str, Any]:
        self.waiting = False
        return self.payload()

    def _together(self, now: float) -> list[list[dict[str, Any]]]:
        """The analyses kept, those several listeners made at the same time being one."""
        groups: list[list[dict[str, Any]]] = []
        for item in self._passes if self._passes and now - self._passes[-1]["at"] < _FORGOTTEN_SECONDS else ():
            last = groups[-1] if groups else []
            if last and item["at"] - last[0]["at"] < _TOGETHER_SECONDS and all(other["listener"] != item["listener"] for other in last):
                last.append(item)
            else:
                groups.append([item])
        return groups

    def usage(self, now: float) -> dict[tuple[float, int], Usage]:
        """How busy each channel was over the analyses kept; nothing once no listener can make one."""
        if not self._last:
            return {}
        return combine([channel for item in group for channel in item["channels"]] for group in self._together(now))

    def published(self, now: float) -> dict[str, Any] | None:
        """What the panel says of the analyses; None without a listener that can make one."""
        if not self._last:
            return None
        running = [item.ends for item in self._last if item.state == "running" and item.ends is not None]
        groups = self._together(now)
        return {"hourly": self.hourly, "ready": not self.paused() and any(item.ready for item in self._last),
                **({"ends": round(max(running))} if running else {}),
                **({"failed": True} if not running and any(item.state == "failed" for item in self._last) else {}),
                **({"at": round(groups[-1][-1]["at"]), "passes": len(groups)} if groups else {})}
