"""Whether Home Assistant can still write to its disk.

A full or read-only disk fails nothing an administrator would notice: Home Assistant logs the
error of each store it cannot write and goes on, and what was changed since is lost at the
next restart. The disk is therefore asked, every few minutes, to take a few bytes in a file
that is never listed and leaves with its closing. A failure is shown in the panel and in
Repairs for as long as it lasts, and logged once.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from datetime import timedelta
from tempfile import TemporaryFile
from typing import TYPE_CHECKING, Any

from homeassistant.core import callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import STORAGE_DIR
from homeassistant.util import dt as dt_util

from ..const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
INTERVAL = timedelta(minutes=5)
_BYTES = 4096


def write_failure(directory: str) -> str | None:
    """The error type of a write in the directory of the stores, or None when it took it."""
    try:
        with TemporaryFile(dir=directory) as probe:
            probe.write(bytes(_BYTES))
            probe.flush()
            os.fsync(probe.fileno())
    except OSError as err:
        return type(err).__name__
    return None


class StorageCheck:
    """Asks the disk at start, then every ``INTERVAL``; ``publish`` receives since when it refuses, or None."""

    def __init__(self, hass: HomeAssistant, entry_id: str, publish: Callable[[float | None], None]) -> None:
        self.hass = hass
        self.issue_id = f"{entry_id}_storage_unwritable"
        self.publish = publish
        self.failed_at: float | None = None
        self.unsubscribe: Callable[[], None] | None = None

    @callback
    def start(self) -> None:
        self.unsubscribe = async_track_time_interval(self.hass, self.check, INTERVAL)

    @callback
    def stop(self) -> None:
        if self.unsubscribe is not None:
            self.unsubscribe()
            self.unsubscribe = None
        ir.async_delete_issue(self.hass, DOMAIN, self.issue_id)

    async def check(self, _now: Any = None) -> None:
        failure = await self.hass.async_add_executor_job(write_failure, self.hass.config.path(STORAGE_DIR))
        if self.unsubscribe is None:
            return
        if failure is None:
            if self.failed_at is not None:
                self.failed_at = None
                ir.async_delete_issue(self.hass, DOMAIN, self.issue_id)
                _LOGGER.info("Home Assistant can write to its disk again")
                self.publish(None)
        elif self.failed_at is None:
            self.failed_at = dt_util.utcnow().timestamp()
            _LOGGER.error("Home Assistant can no longer write to its disk: error=%s", failure)
            ir.async_create_issue(self.hass, DOMAIN, self.issue_id, is_fixable=False, severity=ir.IssueSeverity.ERROR,
                                  translation_key="storage_unwritable")
            self.publish(self.failed_at)
