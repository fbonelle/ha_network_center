"""The channels: which one the card listens on, for how long and how wide.

``HopPlan`` says which frequencies the next pass goes through; the tuner drives the card
through them, stays where a radio is followed, and says what each sweep found.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections import Counter

from ..core.logs import span
from . import delays
from .analysis import Analysis
from .channels import WIDTHS, wide_centre
from .hopper import HopPlan
from .publisher import Publisher
from .radio import RadioError
from .state import State
from .tracker import NEVER

_LOGGER = logging.getLogger(__name__)


class Tuner:
    """The channel plan at work, one pass after the other."""

    def __init__(self, state: State, publisher: Publisher, analysis: Analysis) -> None:
        self._state = state
        self._publisher = publisher
        self._analysis = analysis
        # The wide channels the card refused, which are not asked again.
        self._width_refused: set[tuple[int, int]] = set()
        # The sweep in progress, as the log told it: why it runs; None outside one.
        self._sweep_told: str | None = None
        # What the last sweep told at INFO found, among which BSSIDs: a sweep that finds the same
        # again is told at DEBUG, so that a listener out of reach of a radio does not repeat itself.
        self._result_told: tuple[frozenset[str], frozenset[str]] | None = None

    async def run(self) -> None:
        """Go through the channels for as long as the listener runs, and measure them all when asked."""
        plan = HopPlan(self._state.frequencies)
        while True:
            if self._state.analysis_asked:
                await self._analysis.run()
            await self._pass(plan)

    async def _pass(self, plan: HopPlan) -> None:
        """One pass over the frequencies the plan names now, or a wait when there is nothing to listen to."""
        state = self._state
        now = state.time.now()
        heard = {bssid: (state.home_frequency(radio), radio.last_beacon)
                 for bssid, radio in state.tracker.radios.items() if radio.last_beacon != NEVER}
        followed = state.followed
        wanted, sweep = plan.cycle(now, state.declared, heard, followed, self._announced_switches(now))
        cycle = tuple(f for f in wanted if state.failed_until.get(f, NEVER) <= now)
        # Frequencies to listen on, and the card accepts none of them: the listener is deaf.
        await self._tell_deaf(bool(wanted) and not cycle)
        # With a radio to follow, the pass stays on it, or searches it on every frequency.
        await self._tell_pass(cycle, "off" if not followed or not cycle else "searching" if sweep else "tuned", now)
        if not cycle:
            self._sweep_told = None
            state.plan_changed.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(state.plan_changed.wait(), delays.IDLE_PLAN)
            return
        reason = plan.reason or "none"
        if sweep and self._sweep_told != reason:
            _LOGGER.info("Sweep of every frequency: reason=%s frequencies=%d declared=%d", reason, len(cycle), len(state.declared))
        self._sweep_told = reason if sweep else None
        completed = await self._go_through(cycle, sweep, reason, now)
        if sweep and completed:
            self._sweep_done(plan, now)

    async def _tell_deaf(self, deaf: bool) -> None:
        """Say that the card accepts none of the frequencies to listen on, or that it does again."""
        if deaf == self._state.deaf:
            return
        self._state.deaf = deaf
        if deaf:
            _LOGGER.error("The card accepts none of the frequencies to listen on; nothing is heard")
        await self._publisher.info()

    async def _tell_pass(self, cycle: tuple[int, ...], following: str, now: float) -> None:
        """Say what is listened to, and what is done with the radio to follow, when either changed."""
        state = self._state
        if cycle == state.listening and following == state.following:
            return
        if following != state.following:
            state.following, state.follow_since = following, now
            _LOGGER.info("The radio to follow: %s", following)
        state.listening = cycle
        await self._publisher.info()

    async def _go_through(self, cycle: tuple[int, ...], sweep: bool, reason: str, now: float) -> bool:
        """Listen on each frequency of the pass; whether it went through all of them."""
        state = self._state
        searching, completed = state.following == "searching", True
        # What is heard on each frequency during this pass and what its hops cost, for the DEBUG line.
        heard_before = state.heard_on.copy()
        hops, hop_time = 0, 0.0
        widths: dict[int, int] = {}
        for frequency in cycle:
            tuned_before, started = state.tuned, state.time.now()
            try:
                widths[frequency] = await self._tune(frequency)
            except RadioError as err:
                state.tuned = None
                state.failed_until[frequency] = state.time.now() + delays.REFUSED_FOR
                _LOGGER.warning("Tuning failed (%s); the frequency is left out for an hour", err)
                continue
            if state.tuned != tuned_before:
                hops, hop_time = hops + 1, hop_time + state.time.now() - started
            await self._listen(sweep, searching, now)
            if searching and self._followed_heard_since(now):
                # Found: the search ends here, and the next pass stays on its frequency.
                completed = False
                break
            if state.plan_changed.is_set() and not sweep:
                completed = False
                break
        # A pass cut short did not reach every frequency: it says nothing of the others.
        if completed and not sweep:
            await self._tell_widths(widths)
        if _LOGGER.isEnabledFor(logging.DEBUG):
            _LOGGER.debug("Pass: sweep=%s reason=%s following=%s hops=%d hop_ms=%.1f frames=%s", sweep, reason, state.following, hops,
                          1000 * hop_time / hops if hops else 0.0, _heard_since(state.heard_on, heard_before, widths))
        return completed

    async def _tell_widths(self, widths: dict[int, int]) -> None:
        """Say how wide each channel is listened on, when that changed.

        Outside a sweep the pass listens where declared radios are: the width of each channel
        is part of the listener's state.
        """
        if widths == self._state.widths:
            return
        for frequency, width in sorted(widths.items()):
            if width != self._state.widths.get(frequency, 20):
                _LOGGER.info("Listening on a %d MHz channel: frequency=%d announced=%d", width, frequency, self._announced_width(frequency))
        self._state.widths = widths
        await self._publisher.info()

    def _announced_switches(self, now: float) -> dict[str, int]:
        """The frequency each radio said it is about to move to, while that is recent and it is not there yet."""
        return {bssid: radio.switch_to for bssid, radio in self._state.tracker.radios.items()
                if radio.switch_to is not None and now - radio.switch_heard < delays.SWITCH_WATCH
                and radio.switch_to != self._state.home_frequency(radio)}

    async def _listen(self, sweep: bool, searching: bool, since: float) -> None:
        """Stay on the frequency the card is tuned on for the time of a dwell.

        Among the frequencies of the declared radios that time is long: each change of channel
        costs some work and a moment without hearing anything. A sweep only looks for beacons,
        which come ten times a second, and takes the card away from its radios: it is short.
        Outside a sweep, a wake-up means the plan changed: the listening ends there. In a sweep
        every frequency keeps its whole time, or the radios found first (each one wakes the plan)
        would take it from the frequencies that follow; only the followed radio heard again
        since ``since`` ends a search early. The time is counted on the clock the wait itself uses.
        """
        dwell, changed = self._state.config.dwell, self._state.plan_changed
        ticking = asyncio.get_running_loop().time
        listen_until = ticking() + (min(dwell, delays.SWEEP_DWELL) if sweep else dwell)
        while (remaining := listen_until - ticking()) > 0:
            changed.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(changed.wait(), remaining)
            if not sweep or (searching and self._followed_heard_since(since)):
                break

    def _sweep_done(self, plan: HopPlan, started: float) -> None:
        """Record a sweep that went through every frequency and say what it found.

        A sweep that finds the same radios among the same BSSIDs as the last one told is said at
        DEBUG only: a listener out of reach of a declared radio does not repeat itself.
        """
        state = self._state
        ended, declared = state.time.now(), state.declared
        found = frozenset(b for b in declared if (radio := state.tracker.radios.get(b)) is not None and radio.last_beacon >= started)
        plan.swept(ended, declared, found)
        level = logging.DEBUG if self._result_told == (found, declared) else logging.INFO
        _LOGGER.log(level, "Sweep done: heard=%d of declared=%d on frequencies=%d in %s", len(found), len(declared),
                    len({state.home_frequency(state.tracker.radios[b]) for b in found}), span(ended - started))
        if len(found) < len(declared):
            _LOGGER.log(level, "Not heard in this sweep: %s", ", ".join(
                f"radio={place}" for place in sorted(state.place(b) for b in declared - found)))
        self._result_told = found, declared

    def _announced_width(self, frequency: int) -> int:
        """The widest channel the declared radios heard on ``frequency`` announce, in MHz; 20 when none says more."""
        state = self._state
        declared = state.declared
        return max((radio.channel_width or 20 for bssid, radio in state.tracker.radios.items()
                    if bssid in declared and radio.last_beacon != NEVER and state.home_frequency(radio) == frequency), default=20)

    async def _tune(self, frequency: int) -> int:
        """Tune the card on ``frequency``, as wide as the radios there announce and the card accepts; returns the width.

        A radio sends most of its data frames as wide as its channel, and a card on 20 MHz
        does not decode them: its clients would then be heard through their narrow frames
        only. The card is asked for the widest channel that is not wider than the radios
        announce; a width it refuses on a frequency is not asked there again, and the next
        narrower one is used, down to 20 MHz, which every card accepts.
        """
        announced = self._announced_width(frequency)
        for width in WIDTHS:
            if width > announced:
                continue
            centre = wide_centre(frequency, width)
            if width > 20 and (centre is None or (frequency, width) in self._width_refused):
                continue
            if self._state.tuned == (frequency, width):
                return width
            try:
                await self._state.card.tune(frequency, width, centre)
            except RadioError:
                if width == 20:
                    raise
                self._width_refused.add((frequency, width))
                _LOGGER.warning("The card refused a %d MHz channel: frequency=%d; a narrower one is used, and clients that "
                                "send wider may be heard less often", width, frequency)
                continue
            self._state.tuned = (frequency, width)
            return width
        raise RadioError("tuning: no channel width is left to try")

    def _followed_heard_since(self, moment: float) -> bool:
        """Whether the radio to follow was heard since ``moment``."""
        radios = self._state.tracker.radios
        return any((radio := radios.get(bssid)) is not None and radio.last_beacon >= moment for bssid in self._state.followed)


def _heard_since(heard: Counter[int], before: Counter[int], widths: dict[int, int]) -> str:
    """The frames heard on each frequency of a pass, as ``frequency/width:frames``; ``-`` when it had none."""
    return ",".join(f"{frequency}/{width}:{heard[frequency] - before[frequency]}" for frequency, width in widths.items()) or "-"
