"""Writing a store without wearing the disk of the Home Assistant host.

The address readings and the automatic discovery run every few minutes, and most of their
passes change nothing but reading times: when an address was last observed, when a device was
last seen, when the last scan ran, the inventory of the day. Writing the whole store at each
pass wears the SSD of a small host for nothing.

A store is therefore written at once when something that matters changed (a Journal line
waiting to be written, a followed address, a name, a decision, a request), and otherwise
grouped: one write at most per hour, with Home Assistant's own delayed write, which is also
made when Home Assistant stops. What is waiting is written at once when the integration is
unloaded or reloaded (``flush``), so that a delayed write never lands after another instance
has read the store, nor after the store was removed. A crash loses at most an hour of reading
times, never a Journal line or a decision.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable, Mapping
from typing import Any

from homeassistant.helpers.storage import Store
from ..model.spans import span

_LOGGER = logging.getLogger(__name__)
# The longest a change of reading times alone waits before it is written.
GROUPED_WRITE_SECONDS = 3600


def mark(lasting: Any) -> str:
    """A short fingerprint of what matters in a payload, to tell whether it changed since the last write."""
    text = json.dumps(lasting, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.blake2b(text.encode(), digest_size=16).hexdigest()


class GroupedWrites:
    """The writes of one store: what matters at once, the reading times grouped."""

    def __init__(self, store: Store[dict[str, Any]], payload: Callable[[], dict[str, Any]],
                 lasting: Callable[[Mapping[str, Any]], Any], label: str) -> None:
        self.store = store
        # The payload as the integration holds it now, read again when a grouped write is made.
        self.payload = payload
        # What matters in a payload: the payload without its reading times.
        self.lasting = lasting
        # Which store, for the logs: a fixed word, never an identifier.
        self.label = label
        # The fingerprint of what matters in the last payload written or read back.
        self.written: str | None = None
        # Whether a grouped write is scheduled and not made yet.
        self.waiting = False

    def loaded(self, data: Mapping[str, Any]) -> None:
        """Take the store as read back as written: a first pass that moves only reading times is grouped."""
        self.written = mark(self.lasting(data))

    async def save(self, data: dict[str, Any] | None = None) -> None:
        """Write at once when what matters changed, else schedule one grouped write.

        ``data`` is the payload to write when the caller holds it before taking it as its
        state; a grouped write reads the state again when it is made.
        """
        data = self.payload() if data is None else data
        fingerprint = mark(self.lasting(data))
        if fingerprint != self.written:
            # An immediate write replaces a grouped one that was waiting.
            self.waiting = False
            await self.store.async_save(data)
            self.written = fingerprint
            return
        if not self.waiting:
            # Scheduled once and never pushed back: a write that is waiting is made at its time,
            # whatever passes come meanwhile.
            self.waiting = True
            self.store.async_delay_save(self._grouped, GROUPED_WRITE_SECONDS)
            _LOGGER.debug("Store write grouped: store=%s, delay=%s", self.label, span(GROUPED_WRITE_SECONDS))

    def _grouped(self) -> dict[str, Any]:
        """The payload of a grouped write, read when Home Assistant makes it."""
        self.waiting = False
        data = self.payload()
        self.written = mark(self.lasting(data))
        _LOGGER.debug("Grouped store write made: store=%s", self.label)
        return data

    async def flush(self) -> None:
        """Make at once the grouped write that is waiting, before an unload or a reload."""
        if not self.waiting:
            return
        self.waiting = False
        data = self.payload()
        await self.store.async_save(data)
        self.written = mark(self.lasting(data))
        _LOGGER.debug("Grouped store write made at unload: store=%s", self.label)
