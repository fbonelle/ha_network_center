"""What the log says of the radios and the clients, without ever naming one.

A radio is named by its place in the lists Network Center writes, a client by a number given
in the order clients are met, which means nothing outside the run in progress.
"""

from __future__ import annotations

import logging

from .channels import band_of
from .state import State
from .tracker import Action, Change, Client, Kind

_LOGGER = logging.getLogger(__name__)


class Narrator:
    """The lines of the log about what is heard."""

    def __init__(self, state: State) -> None:
        self._state = state
        self._numbers: dict[str, int] = {}
        self._count = 0
        # The radio and the band each client was last placed with, whatever the level: the log
        # tells a move from this, not from a message published for another reason.
        self._places: dict[str, tuple[str, str | None]] = {}

    def take_back(self) -> None:
        """The clients taken back from the broker were placed by the last run: their first move is told from there."""
        self._places = {mac: _place(known) for mac, known in self._state.tracker.clients.items()}

    def forget(self, mac: str) -> None:
        """A client that is erased leaves its number and its place."""
        self._numbers.pop(mac, None)
        self._places.pop(mac, None)

    def client_number(self, mac: str) -> int:
        """How the log names a client: a number given in the order clients are met in this run."""
        number = self._numbers.get(mac)
        if number is None:
            self._count += 1
            number = self._numbers[mac] = self._count
        return number

    def radio(self, bssid: str, channel_before: int | None, changes: list[Change]) -> None:
        """Say that a radio was found, or is on another channel."""
        radio = self._state.tracker.radios.get(bssid)
        if radio is None:
            return
        band = band_of(radio.frequency) or "?"
        if Change(Kind.RADIO, bssid, Action.ANNOUNCE) in changes:
            _LOGGER.info("Radio found: radio=%s band=%s channel=%s width=%s standard=%s", self._state.place(bssid), band,
                         radio.channel or "?", radio.channel_width or "?", radio.standard or "?")
        elif channel_before is not None and radio.channel is not None and radio.channel != channel_before:
            _LOGGER.info("Radio on another channel: radio=%s band=%s channel=%d was=%d width=%s", self._state.place(bssid), band,
                         radio.channel, channel_before, radio.channel_width or "?")

    def switching(self, bssid: str) -> None:
        """Say that a radio announces the channel it is about to move to."""
        radio = self._state.tracker.radios[bssid]
        _LOGGER.info("Radio announces a change of channel: radio=%s band=%s channel=%s to_frequency=%d",
                     self._state.place(bssid), band_of(radio.frequency) or "?", radio.channel or "?", radio.switch_to)

    def client(self, change: Change) -> None:
        """Say at DEBUG what happens to a client, named by its number of this run."""
        if change.kind is not Kind.CLIENT:
            return
        client = self._state.tracker.clients.get(change.key)
        if change.action is Action.REMOVE or client is None:
            if _LOGGER.isEnabledFor(logging.DEBUG):
                _LOGGER.debug("Client forgotten: client=%d", self.client_number(change.key))
            self.forget(change.key)
            return
        place = _place(client)
        moved = self._places.get(change.key, place) != place
        self._places[change.key] = place
        if change.action is Action.ATTRIBUTES and not moved:
            # Attributes follow a departure or a return, which has its line, and are published
            # for what the client said it can do or for its links: none of these is a move.
            return
        if not _LOGGER.isEnabledFor(logging.DEBUG):
            return
        what = {Action.ANNOUNCE: "Client met", Action.ATTRIBUTES: "Client moved"}.get(
            change.action, "Client present" if client.home else "Client away")
        _LOGGER.debug("%s: client=%d radio=%s band=%s", what, self.client_number(change.key), self._state.place(client.bssid), place[1] or "?")


def _place(client: Client) -> tuple[str, str | None]:
    """The radio and the band a client is placed with, which a move changes."""
    return client.bssid, band_of(client.frequency)
