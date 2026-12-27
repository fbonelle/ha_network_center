"""Bounded delivery through Home Assistant notify entities."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from homeassistant.components.notify import NotifyEntityFeature
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util import slugify
from ..model.spans import span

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
    return await _send(hass, [("send_message", {"message": message}, {"entity_id": targets})], purpose)


async def send_notice(hass: HomeAssistant, targets: Sequence[str], title: str, text: str, path: str, action: str, purpose: str) -> bool:
    """Send a titled message that opens a page of Home Assistant to the recipients that can; as ``send_message`` otherwise.

    A phone of the companion app gets the page on a tap and as a button, through the action
    its integration registers for it: Home Assistant's notify entities carry a title and a
    text only. A recipient whose entity takes no title gets it as the first line of the text.
    """
    calls: list[tuple[str, dict[str, Any], dict[str, Any] | None]] = []
    titled, plain = [], []
    for target in targets:
        if phone := _phone_action(hass, target):
            calls.append((phone, {"title": title, "message": text or title, "data": {
                # iOS reads ``url`` and Android ``clickAction``; both read the button.
                "url": path, "clickAction": path, "actions": [{"action": "URI", "title": action, "uri": path}]}}, None))
        elif (state := hass.states.get(target)) is not None and state.attributes.get("supported_features", 0) & NotifyEntityFeature.TITLE:
            titled.append(target)
        else:
            plain.append(target)
    if titled:
        calls.append(("send_message", {"title": title, "message": text or title}, {"entity_id": titled}))
    if plain:
        calls.append(("send_message", {"message": f"{title}\n{text}" if text else title}, {"entity_id": plain}))
    return await _send(hass, calls, purpose)


async def send_alert(hass: HomeAssistant, target: str, title: str, text: str, purpose: str) -> bool:
    """Send one alert to one recipient; False when it certainly did not leave.

    An alert goes through the notify entity of a phone, never through the action of the
    companion app: that action keeps its failures for itself, and an alert must be known not
    to have been delivered. A recipient that is not there is not written to.
    """
    state = hass.states.get(target)
    if state is None or state.state == "unavailable":
        _LOGGER.warning("Notification recipient unavailable: purpose=%s", purpose)
        _record(hass, purpose, "unavailable")
        return False
    if state.attributes.get("supported_features", 0) & NotifyEntityFeature.TITLE:
        message = {"title": title, "message": text or title}
    else:
        message = {"message": f"{title}\n{text}" if text else title}
    return await _send(hass, [("send_message", message, {"entity_id": [target]})], purpose)


def _phone_action(hass: HomeAssistant, entity_id: str) -> str | None:
    """The notify action of the companion app behind a notify entity, when it certainly is that phone's own.

    The app names its action after the device. Two devices of one name share it, and the
    message could reach the other one: such a phone is written to through its entity.
    """
    entry = er.async_get(hass).async_get(entity_id)
    if entry is None or entry.platform != "mobile_app" or not entry.config_entry_id:
        return None
    names = {device.entry_id: slugify(f"mobile_app_{device.data.get('device_name')}")
             for device in hass.config_entries.async_entries("mobile_app")}
    name = names.get(entry.config_entry_id)
    if name is None or list(names.values()).count(name) != 1 or not hass.services.has_service("notify", name):
        return None
    return name


async def _send(hass: HomeAssistant, calls: Sequence[tuple[str, dict[str, Any], dict[str, Any] | None]], purpose: str) -> bool:
    """Run the notify actions of one message together, within one delay; record the outcome."""
    try:
        async with asyncio.timeout(NOTIFY_TIMEOUT_SECONDS):
            outcomes = await asyncio.gather(*(
                hass.services.async_call("notify", service, data, target=target, blocking=True)
                for service, data, target in calls), return_exceptions=True)
            for outcome in outcomes:
                # What is not a refusal of Home Assistant leaves the send uncertain: it is the caller's.
                if isinstance(outcome, BaseException) and not isinstance(outcome, HomeAssistantError):
                    raise outcome
    except TimeoutError:
        _LOGGER.warning("Notification delivery timed out; using persistent notification: purpose=%s, timeout=%s",
                        purpose, span(NOTIFY_TIMEOUT_SECONDS))
        _record(hass, purpose, "timeout")
        return False
    if failures := [outcome for outcome in outcomes if isinstance(outcome, HomeAssistantError)]:
        _LOGGER.warning("Notification delivery failed; using persistent notification: purpose=%s, error=%s",
                        purpose, type(failures[0]).__name__)
        _record(hass, purpose, "failed")
        return False
    _record(hass, purpose, "delivered")
    return True
