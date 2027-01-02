"""The outcome of the last external send and of the last test, shown under the alerts in Configuration.

The configuration entry that is loaded owns one record: read from its store once, before
anything can be sent, written a second after a send and by the unload. Once closed it takes
nothing more, so a send that ends after an unload neither comes back in memory nor on the
disk. A send keeps its time, its flow and its outcome. A test an administrator asks for is
apart: it keeps what each of its recipients answered, and never replaces an automatic send.
No message is kept.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from ..model.finite import is_finite

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

DELIVERED, FAILED, TIMEOUT, UNAVAILABLE = OUTCOMES = ("delivered", "failed", "timeout", "unavailable")
# The flow of a test an administrator asks for.
TEST = "test"
# How far ahead of the clock a stored time may lie: a clock put right since, never another era.
AHEAD_SECONDS = 86400


class DeliveryLog:
    """The last automatic send and the last test of the loaded entry, their store and the write that waits."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.store: Store[dict[str, Any]] = Store(hass, 1, "ha_network_center.delivery", private=True)
        self.last: dict[str, Any] | None = None
        self.test: dict[str, Any] | None = None
        self.pending = False
        self.closed = False

    async def open(self) -> None:
        """Read what the last run kept, then answer for the sends; what was told meanwhile is newer and wins.

        A store that cannot be read holds an indicator only: nothing waits for it.
        """
        try:
            stored = await self.store.async_load()
        except (OSError, HomeAssistantError) as err:
            _LOGGER.warning("The outcome of the last notification could not be read: error=%s", type(err).__name__)
            stored = None
        if self.closed:
            return
        self.last = self.last or _record(stored)
        self.test = self.test or _test(stored)
        self.hass.data[DELIVERIES] = self

    def note(self, purpose: str, outcome: str) -> None:
        """Keep the outcome of a send, unless its entry was unloaded meanwhile."""
        if self.closed:
            return
        self.last = {"at": dt_util.utcnow().timestamp(), "purpose": purpose, "outcome": outcome}
        self._save_soon()

    def note_test(self, test: dict[str, Any]) -> None:
        """Keep what the recipients of one test answered, in place of the test before."""
        if self.closed:
            return
        self.test = test
        self._save_soon()

    def latest(self) -> dict[str, Any] | None:
        """The last send of either kind as one record, as a page of an earlier version reads it."""
        if self.test and (not self.last or self.test["at"] >= self.last["at"]):
            return as_send(self.test)
        return self.last

    def payload(self) -> dict[str, Any]:
        # The automatic send stays where an earlier version reads it.
        return {**(self.last or {}), **({"test": self.test} if self.test else {})}

    def _save_soon(self) -> None:
        self.pending = True
        self.store.async_delay_save(self._written, 1)

    def _written(self) -> dict[str, Any]:
        self.pending = False
        return self.payload()

    def close(self) -> None:
        """Take nothing more; what waits is written by the unload, or goes with the store."""
        self.closed = True
        if self.hass.data.get(DELIVERIES) is self:
            self.hass.data.pop(DELIVERIES)


DELIVERIES: HassKey[DeliveryLog] = HassKey("ha_network_center_deliveries")


def as_send(test: dict[str, Any]) -> dict[str, Any]:
    """A test as one send: delivered when everybody accepted it, else the first other outcome."""
    missed = [outcome for outcome in test["results"].values() if outcome != DELIVERED]
    return {"at": test["at"], "purpose": TEST, "outcome": missed[0] if missed else DELIVERED}


def _moment(value: Any) -> bool:
    """Whether a stored time can be one."""
    return is_finite(value) and 0 < value <= dt_util.utcnow().timestamp() + AHEAD_SECONDS


def _record(stored: Any) -> dict[str, Any] | None:
    """The automatic send read back from the store; None for anything that is not one."""
    if not isinstance(stored, dict) or not stored.keys() - {"test"}:
        return None
    at, purpose, outcome = (stored.get(key) for key in ("at", "purpose", "outcome"))
    if not _moment(at) or not isinstance(purpose, str) or outcome not in OUTCOMES:
        _LOGGER.warning("The outcome of the last notification cannot be read back and was set aside")
        return None
    # An earlier version kept a test in the same place, without saying who answered.
    return None if purpose == TEST else {"at": at, "purpose": purpose, "outcome": outcome}


def _test(stored: Any) -> dict[str, Any] | None:
    """The test read back from the store, a damaged answer left out alone; None without any."""
    if not isinstance(stored, dict) or "test" not in stored:
        return None
    test = stored["test"]
    if isinstance(test, dict) and _moment(test.get("at")) and isinstance(test.get("results"), dict):
        results = {target: outcome for target, outcome in test["results"].items() if outcome in OUTCOMES}
        if results:
            return {"at": test["at"], "results": results}
    _LOGGER.warning("The outcome of the last test notification cannot be read back and was set aside")
    return None


async def remove_deliveries(hass: HomeAssistant) -> None:
    """Forget the last send with the integration, in memory and on the disk, a write that still waits included."""
    log = hass.data.get(DELIVERIES) or DeliveryLog(hass)
    log.close()
    await log.store.async_remove()
