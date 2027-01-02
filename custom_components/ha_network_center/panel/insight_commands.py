"""Panel commands that draw conclusions from the network as it is published.

All are for administrators: they work on the rows of the current snapshot, ask
nothing of the network and change nothing on it. The channels of Zigbee and Thread, and the
updates of the equipment, come from what Home Assistant holds. What is written is which advice
an administrator set aside, what each Wi-Fi band is for, and whether the listeners analyse the channels every hour; an
analysis is asked of the Wi-Fi listeners, which only listen. They are registered with the other commands of the `ha_network_center/`
namespace.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from functools import partial
from time import monotonic, time
from typing import TYPE_CHECKING, Any

import probatio as vol
from homeassistant.components import websocket_api
from homeassistant.core import callback

from ..const import CHANNEL_ANALYSIS_HOURLY, REPORT_REVIEWS, WIFI_ADVICE_ASIDE
from ..model.document import _uuid
from ..model.impact import node_impact, weak_points
from ..model.wifi_advice import set_aside
from ..model.wifi_advice import wifi_advice as read_advice
from ..model.wifi_advice_former import told_before, told_without_modes
from ..model.wifi_modes import MODES, WIFI_MODES, modes_in_force, with_mode
from ..runtime.radio_changes import seen_tokens_in_order
from ..sources.equipment_updates import equipment_updates as read_updates
from ..sources.home_radios import read_home_networks
from ..sources.provider_settings import DISABLED_SOURCES
from .websocket_api import _entry

if TYPE_CHECKING:
    from homeassistant.components.websocket_api import ActiveConnection
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/failure_impact",
    vol.Optional("node_id"): vol.All(str, _uuid),
})
@websocket_api.require_admin
@callback
def failure_impact(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """What stops with one equipment, device by device; without one, the weak points of the network."""
    if not (entry := _entry(hass, connection, msg)):
        return
    snapshot = entry.runtime_data.get_snapshot()
    started = monotonic()
    if key := msg.get("node_id"):
        if (found := node_impact(snapshot["nodes"], snapshot.get("observer_node_id"), key)) is None:
            connection.send_error(msg["id"], "not_found", "Unknown equipment")
            return
        _LOGGER.debug("Failure impact read: cut=%d, movable=%d, local=%d, silences=%s",
                      len(found["cut"]), len(found["movable"]), len(found["local"]), found["silences"])
    else:
        found = weak_points(snapshot["nodes"], snapshot.get("observer_node_id"))
        _LOGGER.debug("Weak points read: carriers=%d, unplaced=%d, network_only=%d, duration_ms=%d",
                      len(found["carriers"]), found["unplaced"], found["network_only"], (monotonic() - started) * 1000)
    connection.send_result(msg["id"], found)


@websocket_api.websocket_command({vol.Required("type"): "ha_network_center/equipment_updates"})
@websocket_api.require_admin
@callback
def equipment_updates(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """The updates Home Assistant knows of for each equipment; nothing is installed from here."""
    if not (entry := _entry(hass, connection, msg)):
        return
    found = read_updates(hass, tuple(entry.runtime_data.topology.nodes.values()), entry.options.get(REPORT_REVIEWS, {}),
                         frozenset(entry.options.get(DISABLED_SOURCES, ())))
    _LOGGER.debug("Equipment updates read: followed=%d, available=%d, version_only=%d", sum(bool(item["updates"]) for item in found),
                  sum(any(update["state"] == "available" for update in item["updates"]) for item in found), sum(not item["updates"] for item in found))
    connection.send_result(msg["id"], {"equipment": found})


async def _advice(hass: HomeAssistant, entry: ConfigEntry, msg: Mapping[str, Any]) -> dict[str, Any]:
    """The Wi-Fi advice of the current snapshot, beside the Zigbee and Thread networks, with what the administrator set aside.

    It is told in the words the page that asks knows: one of an earlier version names neither
    ``modes`` nor, before the arrangements, ``arranged``.
    """
    # Held before the reading: an unload meanwhile takes it from the entry.
    runtime = entry.runtime_data
    home = await read_home_networks(hass, entry)
    snapshot, now = runtime.get_snapshot(), time()
    # The rows published are never changed again: the arrangement of a large network is worked out beside the event loop.
    found = await hass.async_add_executor_job(partial(
        read_advice, snapshot["nodes"], snapshot["wifi_networks"], snapshot["thresholds"], seen_tokens_in_order(entry.options.get(WIFI_ADVICE_ASIDE)),
        snapshot.get("wifi_security") or (), home, runtime.channel_watch.usage(now), runtime.radio_loads.averages(now),
        modes_in_force(entry.options.get(WIFI_MODES)), sharing=not msg.get("modes", True),
        listened=runtime.listened_bands()))
    if msg.get("modes", True):
        return found
    return told_without_modes(found) if msg["arranged"] else told_before(told_without_modes(found))


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/wifi_advice",
    vol.Optional("arranged", default=False): bool,
    vol.Optional("modes", default=False): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def wifi_advice(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """What the radios heard and the signals read suggest changing in the Wi-Fi."""
    if not (entry := _entry(hass, connection, msg)):
        return
    found = await _advice(hass, entry, msg)
    _LOGGER.debug("Wi-Fi advice read: advice=%d, to_do=%d, aside=%d, radios=%d, home=%d", len(found["advice"]),
                  sum(item["level"] == "act" and not item["aside"] for item in found["advice"]),
                  sum(item["aside"] for item in found["advice"]), len(found["radios"]), len(found["home"]))
    connection.send_result(msg["id"], found)


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_aside_wifi_advice",
    vol.Required("token"): vol.Match(r"^[0-9a-f]{16}$"),
    vol.Required("aside"): bool,
    vol.Optional("arranged", default=False): bool,
    vol.Optional("modes", default=False): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def set_aside_wifi_advice(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Set a piece of advice aside, or take it back; the answer is the advice as it then reads.

    Advice stays aside while it says the same thing: another channel or another equipment makes
    another one. A card about weak signals, or one of its devices, is set aside device by device.
    Only advice given now can be set aside (``not_found`` otherwise); taking one back is always
    accepted. At most ``MAX_ASIDE`` are kept, the oldest leaving first.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    answer = await _advice(hass, entry, msg)
    # Read once the advice is known: another answer may have been saved meanwhile.
    stored = set_aside(answer, seen_tokens_in_order(entry.options.get(WIFI_ADVICE_ASIDE)), msg["token"], msg["aside"])
    if stored is None:
        connection.send_error(msg["id"], "not_found", "Advice does not exist")
        return
    if stored != entry.options.get(WIFI_ADVICE_ASIDE, []):
        hass.config_entries.async_update_entry(entry, options={**entry.options, WIFI_ADVICE_ASIDE: stored})
        _LOGGER.info("Wi-Fi advice reviewed: aside=%s, stored=%d", msg["aside"], len(stored))
    connection.send_result(msg["id"], await _advice(hass, entry, msg))


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_wifi_mode",
    vol.Required("band_ghz"): vol.All(vol.Any(int, float), vol.In((2.4, 5, 6))),
    vol.Required("mode"): vol.In(MODES),
})
@websocket_api.require_admin
@websocket_api.async_response
async def set_wifi_mode(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Say what a Wi-Fi band is for: every device on the market, or the most speed; the answer is the advice as it then reads."""
    if not (entry := _entry(hass, connection, msg)):
        return
    chosen = with_mode(entry.options.get(WIFI_MODES), msg["band_ghz"], msg["mode"])
    if modes_in_force(chosen) != modes_in_force(entry.options.get(WIFI_MODES)):
        options = {key: value for key, value in entry.options.items() if key != WIFI_MODES}
        hass.config_entries.async_update_entry(entry, options={**options, **({WIFI_MODES: chosen} if chosen else {})})
        _LOGGER.info("Wi-Fi mode changed: band=%s, mode=%s", msg["band_ghz"], msg["mode"])
    connection.send_result(msg["id"], await _advice(hass, entry, msg))


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/analyze_channels",
    # Whether the listeners analyse the channels every hour; without it, one analysis is asked now.
    vol.Optional("hourly"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def analyze_channels(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Ask the Wi-Fi listeners how busy each channel is, once now or every hour from now on.

    An analysis asked now answers ``not_found`` when no listener is ready for one, and
    ``unavailable`` when the broker does not take the command. Where it stands, and what it
    found, come with the snapshot (``channel_analysis``) and the Wi-Fi advice.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    if "hourly" in msg:
        if msg["hourly"] != (entry.options.get(CHANNEL_ANALYSIS_HOURLY) is True):
            options = {key: value for key, value in entry.options.items() if key != CHANNEL_ANALYSIS_HOURLY}
            hass.config_entries.async_update_entry(entry, options={**options, **({CHANNEL_ANALYSIS_HOURLY: True} if msg["hourly"] else {})})
            _LOGGER.info("Hourly channel analysis changed: enabled=%s", msg["hourly"])
        connection.send_result(msg["id"])
        return
    watch = entry.runtime_data.channel_watch
    try:
        asked = await watch.ask() if watch.enabled() and not watch.paused() else 0
    except Exception as err:  # noqa: BLE001 - whatever Home Assistant or the broker answers, the panel says it could not be asked
        _LOGGER.warning("Channel analysis could not be asked: error=%s", type(err).__name__)
        connection.send_error(msg["id"], "unavailable", "The command could not be published")
        return
    if not asked:
        connection.send_error(msg["id"], "not_found", "No Wi-Fi listener is ready for an analysis")
        return
    connection.send_result(msg["id"])
