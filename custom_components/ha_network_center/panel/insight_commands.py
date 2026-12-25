"""Panel commands that draw conclusions from the network as it is published.

All are for administrators: they work on the rows of the current snapshot, ask
nothing of the network and change nothing on it. The channels of Zigbee and Thread come from what
Home Assistant holds. The only thing written is which advice an
administrator set aside. They are registered with the other commands of the `ha_network_center/`
namespace.
"""

from __future__ import annotations

import logging
from time import monotonic
from typing import TYPE_CHECKING, Any

import probatio as vol
from homeassistant.components import websocket_api
from homeassistant.core import callback

from ..const import WIFI_ADVICE_ASIDE
from ..model.document import _uuid
from ..model.impact import node_impact, weak_points
from ..model.wifi_advice import MAX_ASIDE
from ..model.wifi_advice import wifi_advice as read_advice
from ..runtime.radio_changes import seen_tokens_in_order
from ..sources.home_radios import read_home_networks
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


async def _advice(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    """The Wi-Fi advice of the current snapshot, beside the Zigbee and Thread networks, with what the administrator set aside."""
    home = await read_home_networks(hass, entry)
    snapshot = entry.runtime_data.get_snapshot()
    return read_advice(snapshot["nodes"], snapshot["thresholds"], seen_tokens_in_order(entry.options.get(WIFI_ADVICE_ASIDE)),
                       snapshot.get("wifi_security") or (), home)


@websocket_api.websocket_command({vol.Required("type"): "ha_network_center/wifi_advice"})
@websocket_api.require_admin
@websocket_api.async_response
async def wifi_advice(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """What the radios heard and the signals read suggest changing in the Wi-Fi."""
    if not (entry := _entry(hass, connection, msg)):
        return
    found = await _advice(hass, entry)
    _LOGGER.debug("Wi-Fi advice read: advice=%d, to_do=%d, aside=%d, radios=%d, home=%d", len(found["advice"]),
                  sum(item["level"] == "act" and not item["aside"] for item in found["advice"]),
                  sum(item["aside"] for item in found["advice"]), len(found["radios"]), len(found["home"]))
    connection.send_result(msg["id"], found)


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_aside_wifi_advice",
    vol.Required("token"): vol.Match(r"^[0-9a-f]{16}$"),
    vol.Required("aside"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def set_aside_wifi_advice(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Set a piece of advice aside, or take it back; the answer is the advice as it then reads.

    Advice stays aside while it says the same thing: another channel or another equipment makes
    another one. Only advice given now can be set aside (``not_found`` otherwise); taking one
    back is always accepted. At most ``MAX_ASIDE`` are kept, the oldest leaving first.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    if msg["aside"] and not any(item["token"] == msg["token"] for item in (await _advice(hass, entry))["advice"]):
        connection.send_error(msg["id"], "not_found", "Advice does not exist")
        return
    # Read once the advice is known: another answer may have been saved meanwhile.
    stored = [token for token in seen_tokens_in_order(entry.options.get(WIFI_ADVICE_ASIDE)) if token != msg["token"]]
    if msg["aside"]:
        stored = [*stored, msg["token"]][-MAX_ASIDE:]
    if stored != entry.options.get(WIFI_ADVICE_ASIDE, []):
        hass.config_entries.async_update_entry(entry, options={**entry.options, WIFI_ADVICE_ASIDE: stored})
        _LOGGER.info("Wi-Fi advice reviewed: aside=%s, stored=%d", msg["aside"], len(stored))
    connection.send_result(msg["id"], await _advice(hass, entry))
