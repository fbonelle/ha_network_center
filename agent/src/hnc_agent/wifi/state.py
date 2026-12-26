"""What the Wi-Fi listener knows and is doing, shared by its parts.

One object holds it all, so that no part keeps a copy that could differ. Each field has one
writer, named beside it; the others only read it.
"""

from __future__ import annotations

import asyncio
from collections import Counter

from ..core.clock import Clock
from ..core.config import WifiConfig
from .addresses import SLOTS
from .capture import Capture
from .channels import band_of, frequency_of
from .contract import ERROR, IDLE, LISTENING, NOT_ANALYSED, Contract, analysis_payload
from .radio import Card
from .tracker import Change, Radio, Tracker


class State:
    """The card, what is declared, what is heard, and what is being done about it."""

    def __init__(self, config: WifiConfig, card: Card, clock: Clock) -> None:
        self.config = config
        self.card = card
        self.time = clock
        self.tracker = Tracker(config.away_after, config.forget_after)
        # Written by the listener when it starts: its topics, the frequencies its card may use, its socket.
        self.contract: Contract | None = None
        self.frequencies: tuple[int, ...] = ()
        self.capture: Capture | None = None
        # The BSSID lists and the radio to follow, as Network Center wrote them (``orders``, ``retained``).
        self.slots: list[frozenset[str]] = [frozenset()] * SLOTS
        self.follow: frozenset[str] = frozenset()
        # What is done with the radio to follow (``off``, ``tuned`` or ``searching``), since when,
        # the frequencies of the pass and the width listened on for each (``tuner``).
        self.following = "off"
        self.follow_since: float | None = None
        self.listening: tuple[int, ...] = ()
        self.widths: dict[int, int] = {}
        # The frequency and the width the card is tuned on; None once something else moved it.
        self.tuned: tuple[int, int] | None = None
        # The frequencies the card refused, and until when each is left out of the plan (``tuner``, ``analysis``).
        self.failed_until: dict[int, float] = {}
        # No frequency the card accepts, while BSSIDs are declared: the listener hears nothing (``tuner``).
        self.deaf = False
        # Set to end a wait of the channel plan: what it listens for changed.
        self.plan_changed = asyncio.Event()
        # What the queue of the service refused, counted by the thread of the capture.
        self.queue_dropped = [0]
        # The frames heard and dropped a minute, as last measured (the listener).
        self.rates = (0, 0)
        # What was heard on each frequency: each frame says the one the card was on, whenever it is read.
        self.heard_on: Counter[int] = Counter()
        # Whether an analysis of the channels was asked, and what is published of the last one (``analysis``).
        self.analysis_asked = False
        self.analysis_told = analysis_payload(NOT_ANALYSED)

    def require_contract(self) -> Contract:
        """The topics of this listener, named by its card: known once it has started."""
        if self.contract is None:
            raise RuntimeError("the listener has not started")
        return self.contract

    @property
    def declared(self) -> frozenset[str]:
        """Every BSSID Network Center declared, whatever the list it is in."""
        return frozenset().union(*self.slots)

    @property
    def followed(self) -> frozenset[str]:
        """The BSSIDs to follow that are declared: only the frames of a declared BSSID are kept."""
        return self.follow & self.declared

    @property
    def status(self) -> str:
        """``error`` when nothing is heard (a capture that stopped, no usable frequency), else ``listening`` or ``idle``."""
        if (self.capture is not None and not self.capture.running) or self.deaf:
            return ERROR
        return LISTENING if self.declared else IDLE

    def apply_declared(self) -> list[Change]:
        """Give the declared BSSIDs to the capture and to the tracker; CaptureError when the capture cannot take them."""
        declared = self.declared
        if self.capture is not None:
            self.capture.set_declared(declared)
        return self.tracker.set_declared(declared)

    def place(self, bssid: str) -> str:
        """How the log names a radio: its list and its position there, never its address.

        ``1.3`` is the third BSSID of the first list, in the order the text entity of that
        list shows them in Home Assistant; ``-`` is a BSSID that is no longer declared.
        """
        for number, slot in enumerate(self.slots, 1):
            if bssid in slot:
                return f"{number}.{sorted(slot).index(bssid) + 1}"
        return "-"

    def home_frequency(self, radio: Radio) -> int:
        """The frequency of the channel a radio announces, when the card can listen on it.

        A 2.4 GHz beacon is also received one or two channels away from its own, and a wide
        6 GHz radio may repeat its beacon on each 20 MHz part of its channel: the channel the
        beacon names is where the radio is, and where the card hears it best.
        """
        band = band_of(radio.frequency)
        announced = frequency_of(radio.channel, band) if radio.channel is not None and band is not None else None
        return announced if announced in self.frequencies else radio.frequency

    def dropped(self) -> int:
        """Frames lost since the start: those the kernel dropped, and those the service's own queue refused."""
        return self.queue_dropped[0] + (self.capture.dropped() if self.capture is not None else 0)
