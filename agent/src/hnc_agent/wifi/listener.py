"""The Wi-Fi listener at work: the card, the capture, and what is made of each thing heard.

The listener puts its parts together and runs them; each part is a module of its own. It
speaks through the link it is given: it is the ``Speaker`` of its sessions.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Coroutine, Mapping
from typing import Any

from ..core.clock import Clock
from ..core.config import WifiConfig
from ..core.logs import span
from ..links.link import Identity, Link, Order, Session
from . import delays, retained
from .analysis import Analysis
from .capture import Capture, CaptureError, Event, threadsafe
from .channels import band_of
from .contract import Contract
from .frames import ClientFrame, RadioBeacon
from .narrator import Narrator
from .orders import Orders
from .publisher import Publisher
from .radio import Card, RadioError
from .state import State
from .tracker import RADIO_SILENT, Action, Change
from .tuner import Tuner

_LOGGER = logging.getLogger(__name__)
# What Home Assistant and Network Center know the listener of this repository by.
MODEL = "Wi-Fi listener (Docker)"
_QUEUE_SIZE = 4096


class WifiListener:
    """One card, from the moment it is prepared to the moment it is given back."""

    def __init__(self, config: WifiConfig, link: Link, clock: Clock, card: Card | None = None) -> None:
        self.state = State(config, card or Card(config.interface), clock)
        self.link = link
        self.publisher = Publisher(self.state, link)
        self.narrator = Narrator(self.state)
        self.memory = retained.Memory(self.state, self.publisher, self.narrator)
        self.order_book = Orders(self.state, self.publisher, self.memory)
        self.analysis = Analysis(self.state, self.publisher)
        self.tuner = Tuner(self.state, self.publisher, self.analysis)
        self._queue: asyncio.Queue[Event] = asyncio.Queue(_QUEUE_SIZE)
        # Whether what the broker kept was taken back, and what it leaves to remove once announced.
        self._restored = False
        self._to_remove: list[Change] = []
        # When a capture that stopped is next opened again, and the wait that follows a failure.
        self._recover_at: float | None = None
        self._recover_delay = delays.RECOVER_FIRST
        # The counts and the time of the last measure, and when the next one is due.
        self._counted = (0, 0, clock.now())
        self._measure_due = clock.now()
        # The refusals of new clients last told in the log, and when the next summary is due.
        self._refused_told = 0
        self._summary_due = clock.now() + delays.SUMMARY_FIRST

    # The card ----------------------------------------------------------------------------

    def introduce(self) -> Contract:
        """Name the listener after its card, on the link too; RadioError when the interface does not exist."""
        config = self.state.config
        contract = self.state.contract = Contract(
            self.state.card.mac().replace(":", ""), config.name, config.language, MODEL, config.discovery_prefix)
        self.link.introduce(Identity(f"hnc_listener_{contract.listener_id}", contract.status_topic, contract.birth_topic))
        return contract

    async def start(self) -> None:
        """Put the card in monitor mode; RadioError when it cannot be."""
        self.introduce()
        self.state.frequencies = await self.state.card.frequencies()
        await self.state.card.enter_monitor()

    def open(self) -> None:
        """Open the capture; CaptureError when it cannot be."""
        state = self.state
        state.capture = Capture(state.config.interface, threadsafe(asyncio.get_running_loop(), self._queue, state.queue_dropped))
        state.capture.open(state.declared)
        # The bands say at a glance whether the card hears 6 GHz: a band its regulatory
        # domain keeps disabled is simply absent.
        bands = sorted({band for band in map(band_of, state.frequencies) if band})
        _LOGGER.info("The card is in monitor mode and the capture is open: frequencies=%d bands=%s (GHz) width=20MHz",
                     len(state.frequencies), "/".join(bands))

    async def close(self) -> None:
        """Close the capture and give the card back in station mode."""
        if self.state.capture is not None:
            self.state.capture.close()
        with contextlib.suppress(RadioError):
            await self.state.card.leave_monitor()
        _LOGGER.info("Listening stopped; the card is back in station mode")

    def loops(self) -> list[Coroutine[Any, Any, None]]:
        """What runs for as long as the listener does: what is heard, the channels, and the clock."""
        return [self._hear(), self.tuner.run(), self._tick()]

    # What is said in a session --------------------------------------------------------------

    async def prepare(self, session: Session) -> None:
        """Take back what was kept, or forget the clients it was told to drop meanwhile."""
        if self._restored:
            await self.memory.forget_withdrawn(session)
        else:
            self._to_remove = await self.memory.restore(session)
            self._restored = True

    async def announce(self, *, first: bool) -> None:
        """Say everything the listener knows; in a new session, what was forgotten offline is removed first.

        A client or a radio heard again since it was forgotten has left that list when it was
        announced: it is never withdrawn.
        """
        if first:
            self.publisher.new_session()
            for kind, key in list(self.publisher.removals):
                await self.publisher.change(Change(kind, key, Action.REMOVE))
        await self.publisher.announce_all()
        if first:
            to_remove, self._to_remove = self._to_remove, []
            for change in to_remove:
                await self.publisher.change(change)

    def orders(self) -> Mapping[str, Order]:
        """What Network Center may ask, by topic."""
        return self.order_book.table()

    def answering(self) -> None:
        """The session is open both ways."""
        state = self.state
        _LOGGER.info("Connected to %s and announced to Home Assistant: declared=%d radios=%d clients=%d", self.link.where,
                     len(state.declared), len(state.tracker.radios), len(state.tracker.clients))

    # What is heard -------------------------------------------------------------------------

    async def _hear(self) -> None:
        """Hand each thing heard to the tracker, and publish what it changes."""
        while True:
            event = await self._queue.get()
            now = self.state.time.now()
            self.state.heard_on[event.frequency] += 1
            changes = self.state.tracker.client_frame(event, now) if isinstance(event, ClientFrame) else self._beacon(event, now)
            await self._publish(changes)

    def _beacon(self, event: RadioBeacon, now: float) -> list[Change]:
        """What a beacon changes; the channel plan is woken when it says something the plan waits for."""
        state = self.state
        known = state.tracker.radios.get(event.bssid)
        channel, switching = (None, None) if known is None else (known.channel, known.switch_to)
        changes = state.tracker.beacon(event, now)
        self.narrator.radio(event.bssid, channel, changes)
        radio = state.tracker.radios.get(event.bssid)
        if radio is not None and radio.switch_to is not None and radio.switch_to != switching:
            # The plan also listens where the radio says it goes, from the next pass on.
            self.narrator.switching(event.bssid)
            state.plan_changed.set()
        if any(change.action is Action.ANNOUNCE for change in changes) or (
                state.following == "searching" and event.bssid in state.follow):
            # A radio found, or the followed radio heard again: the plan may leave the sweep.
            state.plan_changed.set()
        return changes

    async def _tick(self) -> None:
        """Follow the clock: who is away or forgotten, and what the broker did not acknowledge."""
        while True:
            await asyncio.sleep(delays.TICK)
            await self._publish(self.state.tracker.tick(self.state.time.now()))
            await self.publisher.send_again()

    async def _publish(self, changes: list[Change]) -> None:
        for change in changes:
            self.narrator.client(change)
            await self.publisher.change(change)

    # How it is doing -----------------------------------------------------------------------

    async def check(self, now: float) -> bool:
        """Whether the listener hears; a capture that stopped is opened again when its time comes."""
        capture = self.state.capture
        reads = (capture is not None and capture.running) or await self._recover(now)
        return reads and not self.state.deaf

    def tune(self, config: WifiConfig) -> None:
        """Take another time on each channel, and another silence after which a client is away."""
        self.state.config = config
        self.state.tracker.away_after = config.away_after
        self.state.plan_changed.set()

    async def measure(self, now: float) -> None:
        """Publish what the listener measures of itself, and write its summary, each when it is due."""
        await self.publisher.level()
        if now >= self._measure_due:
            self._measure_due = now + delays.MEASURE_EVERY
            self._measure_rates(now)
            await self.publisher.info()
            await self.publisher.health()
            refused = self.state.tracker.refused
            if refused != self._refused_told:
                _LOGGER.warning("New clients refused, beyond the clients kept or the announcements a minute: count=%d",
                                refused - self._refused_told)
                self._refused_told = refused
        if now >= self._summary_due:
            self._summary_due = now + delays.SUMMARY_EVERY
            self._tell_summary(now)

    def _measure_rates(self, now: float) -> None:
        """Count the frames heard and dropped since the last measure, as a number a minute."""
        state = self.state
        heard, lost = state.capture.frames if state.capture is not None else 0, state.dropped()
        counted, dropped, since = self._counted
        elapsed = now - since
        if elapsed > 0:
            # A capture opened again counts from zero.
            state.rates = (round(max(heard - counted, 0) * 60 / elapsed), round(max(lost - dropped, 0) * 60 / elapsed))
        self._counted = (heard, lost, now)

    def _tell_summary(self, now: float) -> None:
        """One line that says where the listener stands; the counts start again after it."""
        state, link = self.state, self.link
        radios, clients, declared = state.tracker.radios, state.tracker.clients, state.declared
        heard = sum(1 for b in declared if (radio := radios.get(b)) is not None and now - radio.last_beacon < RADIO_SILENT)
        _LOGGER.info(
            "Summary: state=%s broker=%s radios_heard=%d of declared=%d clients_present=%d of known=%d frames_per_minute=%d "
            "dropped_per_minute=%d frequencies=%d following=%s published=%d",
            state.status, "connected" if link.connected else "disconnected", heard, len(declared),
            sum(1 for client in clients.values() if client.home), len(clients), state.rates[0], state.rates[1],
            len(state.listening), state.following, link.published)
        link.published = 0

    async def _recover(self, now: float) -> bool:
        """Open again a capture that stopped; whether it reads again.

        An interface that went down for a moment ends the reading. The card is put back in
        monitor mode and the capture opened again with the declared BSSIDs, after
        ``RECOVER_FIRST`` then twice as long each time up to ``RECOVER_LONGEST``; the
        listener reports ``error`` until it reads again.
        """
        state = self.state
        if state.capture is None:
            return False
        if self._recover_at is None:
            self._recover_at = now + self._recover_delay
            await self.publisher.info()
            return False
        if now < self._recover_at:
            return False
        try:
            state.capture.close()
            await state.card.enter_monitor()
            state.capture.open(state.declared)
        except (RadioError, CaptureError) as err:
            self._recover_delay = min(self._recover_delay * 2, delays.RECOVER_LONGEST)
            self._recover_at = now + self._recover_delay
            _LOGGER.warning("The capture could not be opened again (%s); next attempt in %s", type(err).__name__, span(self._recover_delay))
            return False
        self._recover_at, self._recover_delay, state.tuned = None, delays.RECOVER_FIRST, None
        # The frequencies the card refused while it was away are tried again at once.
        state.failed_until.clear()
        state.plan_changed.set()
        _LOGGER.info("The capture reads again")
        await self.publisher.info()
        return True
