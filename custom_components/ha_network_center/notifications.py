"""Bounded delivery through Home Assistant notify entities."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


_LOGGER = logging.getLogger(__name__)

# A notify platform that never answers must not hold an inventory scan, the alert queue or an
# unload waiting on them. Past this delay the delivery counts as uncertain: the caller posts its
# local notification instead, which is the same recovery as after an interrupted send.
NOTIFY_TIMEOUT_SECONDS = 10

# The outcome of the last external send, shown under the alert rules in Configuration. The
# integration has one configuration entry, so one record serves it; it holds a time, the
# flow and the outcome, never a recipient or a message.
DELIVERY_KEY = "ha_network_center_last_delivery"


def delivery_store(hass: HomeAssistant) -> Store[dict[str, Any]]:
    return Store(hass, 1, "ha_network_center.delivery", private=True)


async def last_delivery(hass: HomeAssistant) -> dict[str, Any] | None:
    """The last recorded send, read from storage once per run."""
    if DELIVERY_KEY not in hass.data:
        hass.data[DELIVERY_KEY] = await delivery_store(hass).async_load()
    delivery: dict[str, Any] | None = hass.data[DELIVERY_KEY]
    return delivery


def _record(hass: HomeAssistant, purpose: str, outcome: str) -> None:
    record = {"at": dt_util.utcnow().timestamp(), "purpose": purpose, "outcome": outcome}
    hass.data[DELIVERY_KEY] = record
    delivery_store(hass).async_delay_save(lambda: record, 1)


async def send_message(hass: HomeAssistant, targets: Sequence[str], message: str, purpose: str) -> bool:
    """Send one message to notify entities; return False when the caller must notify locally instead.

    ``purpose`` names the flow (discovery, absence, group or address) in the log line; recipients, names
    and the raw error text stay out of the logs.
    """
    try:
        async with asyncio.timeout(NOTIFY_TIMEOUT_SECONDS):
            await hass.services.async_call("notify", "send_message", {"message": message},
                                           target={"entity_id": targets}, blocking=True)
    except TimeoutError:
        _LOGGER.warning("Notification delivery timed out; using persistent notification: purpose=%s, timeout_seconds=%d",
                        purpose, NOTIFY_TIMEOUT_SECONDS)
        _record(hass, purpose, "timeout")
        return False
    except HomeAssistantError as err:
        _LOGGER.warning("Notification delivery failed; using persistent notification: purpose=%s, error=%s",
                        purpose, type(err).__name__)
        _record(hass, purpose, "failed")
        return False
    _record(hass, purpose, "delivered")
    return True
