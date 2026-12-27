"""The analysis of the channels: once through every channel the card can use, when it is asked."""

from __future__ import annotations

import asyncio
import logging

from ..core.logs import span
from . import delays
from .airtime import AirtimeMeter
from .capture import Capture, CaptureError
from .contract import ANALYSED, ANALYSING, ANALYSIS_FAILED, analysis_payload
from .publisher import Publisher
from .radio import RadioError
from .state import State
from .tracker import NEVER

_LOGGER = logging.getLogger(__name__)


class Analysis:
    """How busy each channel is, measured one after the other."""

    def __init__(self, state: State, publisher: Publisher) -> None:
        self._state = state
        self._publisher = publisher

    async def run(self) -> None:
        """Listen to every channel in turn and publish how busy each one was.

        The clients heard on the way stay followed; those of the other channels are heard less
        while it lasts. An analysis the card or the capture does not allow ends as failed, and
        the listener goes on as before.
        """
        state = self._state
        now, usable = state.time.now(), [f for f in state.frequencies if state.failed_until.get(f, NEVER) <= state.time.now()]
        dwell = max(min(delays.ANALYSIS_DWELL, delays.ANALYSIS_LONGEST / max(len(usable), 1)), delays.ANALYSIS_SHORTEST)
        started, expected = state.time.wall(now), dwell * len(usable)
        capture, topic = state.capture, state.require_contract().analysis_topic
        meter = AirtimeMeter(state.declared, frozenset(state.tracker.clients))
        lost = state.dropped()
        try:
            if capture is None or not usable:
                raise CaptureError("no channel can be listened to")
            capture.measure(meter)
            state.analysis_told = analysis_payload(ANALYSING, dwell=dwell, expected=expected, started=started)
            await self._publisher.publish(topic, state.analysis_told)
            _LOGGER.info("Analysis of the channels: frequencies=%d dwell=%s", len(usable), span(dwell))
            try:
                listened = await self._listen_to_each(capture, usable, dwell)
                # What the socket still holds belongs to the last channel.
                await asyncio.sleep(delays.ANALYSIS_REST)
            finally:
                capture.measure(None)
        except (CaptureError, RadioError) as err:
            state.analysis_told = analysis_payload(
                ANALYSIS_FAILED, dwell=dwell, expected=expected, started=started, finished=state.time.wall())
            _LOGGER.warning("The analysis of the channels failed: %s", err)
        else:
            found = [meter.occupancy(frequency, microseconds, counted) for frequency, microseconds, counted in listened]
            state.analysis_told = analysis_payload(
                ANALYSED, dwell=dwell, expected=expected, started=started, finished=state.time.wall(), channels=found)
            _LOGGER.info("Analysis done: channels=%d frames=%d counted_by_card=%d dropped=%d in %s", len(found), meter.frames,
                         sum(item.counted is not None for item in found), state.dropped() - lost, span(state.time.now() - now))
        state.analysis_asked = False
        await self._publisher.publish(topic, state.analysis_told)

    async def _listen_to_each(self, capture: Capture, frequencies: list[int], dwell: float) -> list[tuple[int, float, int | None]]:
        """Stay ``dwell`` on each frequency; how long it was listened to, in microseconds, and the share the card counted busy.

        A frequency the card refuses is left out. RadioError when it refuses them all, CaptureError
        when the capture stopped on the way, even opened again since: a channel nobody listened to
        would read as a free one.
        """
        state = self._state
        ticking, opened = asyncio.get_running_loop().time, capture.openings
        found: list[tuple[int, float, int | None]] = []
        for frequency in frequencies:
            state.tuned = None
            try:
                await state.card.tune(frequency)
            except RadioError as err:
                state.failed_until[frequency] = state.time.now() + delays.REFUSED_FOR
                _LOGGER.warning("Tuning failed (%s); the frequency is left out for an hour", err)
                continue
            before, since = await state.card.survey(frequency), ticking()
            await asyncio.sleep(dwell)
            elapsed = ticking() - since
            if not capture.running or capture.openings != opened:
                raise CaptureError("the capture stopped")
            found.append((frequency, elapsed * 1_000_000, counted_busy(before, await state.card.survey(frequency), elapsed)))
        if not found:
            raise RadioError("tuning: no frequency was accepted")
        return found


def counted_busy(before: tuple[int, int] | None, after: tuple[int, int] | None, elapsed: float) -> int | None:
    """The share of ``elapsed`` seconds the card counted as busy, in percent; None when its counters say nothing of it.

    Some cards count from their start and others from each change of channel; counters that
    moved for less than half of the time did not follow the listening.
    """
    if after is None:
        return None
    active, busy = after
    if before is not None and before[0] <= active and before[1] <= busy:
        active, busy = active - before[0], busy - before[1]
    return round(100 * min(busy / active, 1)) if active >= 500 * elapsed else None
