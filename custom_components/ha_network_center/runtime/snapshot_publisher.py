"""Delivery of the published snapshot: its revision, the delta from the previous one and its subscribers.

The supervision refresh decides what the network looks like and builds one snapshot of it
(``snapshot_builder``). This module only keeps what was published and hands it on: the
WebSocket subscriptions of the panel and the cards, and the entities that follow the
snapshot. It knows nothing of Home Assistant, of health or of incidents, so its behaviour
is checked on its own.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from ..model.updates import snapshot_delta

_LOGGER = logging.getLogger(__name__)


class SnapshotPublisher:
    """The last published snapshot, its revision, the delta that led to it and who follows it."""

    def __init__(self) -> None:
        self.snapshot: dict[str, Any] = {}
        # The change from the previous revision, or None when a subscriber needs the whole snapshot.
        self.last_delta: dict[str, Any] | None = None
        self.revision = 0
        self.listeners: set[Callable[..., None]] = set()

    def store(self, payload: dict[str, Any]) -> None:
        """Keep a new snapshot with the delta from the previous one, and move to the next revision."""
        self.last_delta = snapshot_delta(self.snapshot, payload, self.revision)
        self.snapshot = payload
        self.revision += 1

    def notify(self) -> None:
        """Tell every subscriber; one that fails never keeps the revision from the others.

        A subscriber fails when its connection closed or its entity is being removed: the
        error type is logged, never its text, which can quote device names.
        """
        for notify in tuple(self.listeners):
            try:
                notify()
            except Exception as err:  # noqa: BLE001 - the error type only; its text can quote device names
                _LOGGER.warning("Topology subscriber failed on revision %d: error=%s", self.revision, type(err).__name__)

    def changed_fields(self, fields: dict[str, Any]) -> dict[str, Any] | None:
        """The snapshot with these top-level fields, or None when nothing was published yet or nothing changes."""
        if not self.snapshot or all(self.snapshot.get(key) == value for key, value in fields.items()):
            return None
        return {**self.snapshot, **fields}
