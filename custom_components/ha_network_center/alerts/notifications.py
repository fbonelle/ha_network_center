"""Bounded delivery through Home Assistant notify entities."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from homeassistant.components.notify import NotifyEntityFeature
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from homeassistant.util import slugify

from ..model.spans import span
from .delivery_log import DELIVERED, DELIVERIES, FAILED, TEST, TIMEOUT, UNAVAILABLE

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


_LOGGER = logging.getLogger(__name__)

# A notify platform that never answers must not hold an inventory scan, the alert queue or an
# unload waiting on them. Past this delay the delivery counts as uncertain: the caller posts its
# local notification instead, which is the same recovery as after an interrupted send.
NOTIFY_TIMEOUT_SECONDS = 10


async def send_test(hass: HomeAssistant, targets: Sequence[str], message: str) -> dict[str, Any]:
    """Write one test to each recipient, and keep what each one answered as one test.

    ``delivered`` says that the service of the recipient took the message, which is all Home
    Assistant knows. A test has no fallback: nothing else shows it. Recipients and the raw
    error text stay out of the logs.
    """
    log = hass.data.get(DELIVERIES)
    outcomes = await asyncio.gather(*(_test_one(hass, target, message) for target in targets))
    test = {"at": dt_util.utcnow().timestamp(), "results": dict(zip(targets, outcomes, strict=True))}
    if log:
        log.note_test(test)
    _LOGGER.info("Test notification sent: recipients=%d, accepted=%d", len(targets), outcomes.count(DELIVERED))
    return test


async def _test_one(hass: HomeAssistant, target: str, message: str) -> str:
    if not _reachable(hass, target):
        _LOGGER.warning("Notification recipient unavailable: purpose=%s", TEST)
        return UNAVAILABLE
    try:
        return await _attempt(hass, [("send_message", {"message": message}, {"entity_id": [target]})], TEST)
    except Exception as err:  # noqa: BLE001 - its text can quote a recipient, and the others are still to be told
        _LOGGER.warning("Notification delivery failed: purpose=%s, error=%s", TEST, type(err).__name__)
        return FAILED


def _reachable(hass: HomeAssistant, target: str) -> bool:
    """Whether a recipient is there: Home Assistant leaves out an unavailable entity without saying so."""
    state = hass.states.get(target)
    return state is not None and state.state != "unavailable"


async def send_notice(hass: HomeAssistant, targets: Sequence[str], title: str, text: str, path: str, action: str, purpose: str) -> bool:
    """Send a titled message that opens a page of Home Assistant to the recipients that can; through their notify entity otherwise.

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
    if state is None or not _reachable(hass, target):
        _LOGGER.warning("Notification recipient unavailable: purpose=%s", purpose)
        if log := hass.data.get(DELIVERIES):
            log.note(purpose, UNAVAILABLE)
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
    # Taken before the send: one that ends after an unload is told to the entry that made it, which ignores it.
    log = hass.data.get(DELIVERIES)
    outcome = await _attempt(hass, calls, purpose)
    if log:
        log.note(purpose, outcome)
    return outcome == DELIVERED


async def _attempt(hass: HomeAssistant, calls: Sequence[tuple[str, dict[str, Any], dict[str, Any] | None]], purpose: str) -> str:
    """Run notify actions together, within one delay, and say how they ended."""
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
        _LOGGER.warning("Notification delivery timed out: purpose=%s, timeout=%s", purpose, span(NOTIFY_TIMEOUT_SECONDS))
        return TIMEOUT
    if failures := [outcome for outcome in outcomes if isinstance(outcome, HomeAssistantError)]:
        _LOGGER.warning("Notification delivery failed: purpose=%s, error=%s", purpose, type(failures[0]).__name__)
        return FAILED
    return DELIVERED
