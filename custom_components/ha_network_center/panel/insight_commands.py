"""Panel commands that draw conclusions from the network as it is published.

All are for administrators and read only: they work on the rows of the current snapshot, ask
nothing of the network and store nothing. They are registered with the other commands of the
`ha_network_center/` namespace.
"""

from __future__ import annotations

import logging
from time import monotonic
from typing import TYPE_CHECKING, Any

import probatio as vol
from homeassistant.components import websocket_api
from homeassistant.core import callback

from ..model.document import _uuid
from ..model.impact import node_impact, weak_points
from .websocket_api import _entry

if TYPE_CHECKING:
    from homeassistant.components.websocket_api import ActiveConnection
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
