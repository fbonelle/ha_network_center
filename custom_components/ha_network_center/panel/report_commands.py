"""Panel commands that read Recorder: the network quality report, a Journal day, the summary of a
week, the last days of an equipment and the inventory comparison.

All are for administrators and read only. A report read a moment ago is answered from the
copy kept for it. They are registered with the other commands of the `ha_network_center/` namespace.
"""

from __future__ import annotations

from collections.abc import Awaitable
from typing import TYPE_CHECKING, Any
from uuid import UUID

import probatio as vol
from homeassistant.components import websocket_api

from ..history.equipment_life import PERIODS, read_life
from ..history.journal_day import gather_roaming
from ..history.readings import HistoryUnavailable, journal_view, quality_report
from ..history.week_summary import read_week
from ..model.document import _uuid
from ..sources.provider_settings import DISABLED_SOURCES
from .websocket_api import _entry

if TYPE_CHECKING:
    from homeassistant.components.websocket_api import ActiveConnection
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/inventory_report",
    vol.Optional("start"): vol.Match(r"^\d{4}-\d{2}-\d{2}$"),
    vol.Optional("end"): vol.Match(r"^\d{4}-\d{2}-\d{2}$"),
    vol.Optional("review"): {vol.Required("id"): vol.Match(r"^[0-9a-f]{64}$"), vol.Required("recognized"): bool},
})
@websocket_api.require_admin
@websocket_api.async_response
async def inventory_report(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    if entry := _entry(hass, connection, msg):
        try:
            result = await entry.runtime_data.inventory_monitor.report(msg.get("start"), msg.get("end"), msg.get("review"))
        except ValueError:
            connection.send_error(msg["id"], "stale", "Refresh inventory observations")
            return
        from ..sources.infrastructure import host_network
        disabled = entry.options.get(DISABLED_SOURCES, ())
        if result["current"]:
            current = await host_network() if "network_manager" not in disabled else {}
            if "dhcp" in disabled:
                current.pop("dhcp_server", None)
            result["live_host"] = current
        connection.send_result(msg["id"], result)


async def _answered(connection: ActiveConnection, msg: dict[str, Any], reading: Awaitable[dict[str, Any]]) -> None:
    """Send what a reading of Recorder gives, or why it gives nothing."""
    try:
        result = await reading
    except HistoryUnavailable as err:
        connection.send_error(msg["id"], "unavailable", str(err))
        return
    connection.send_result(msg["id"], result)


def _known(connection: ActiveConnection, msg: dict[str, Any], entry: ConfigEntry) -> bool:
    """Whether the equipment asked about, when there is one, is still in the topology."""
    if (key := msg.get("node_id")) and UUID(key) not in entry.runtime_data.topology.nodes:
        connection.send_error(msg["id"], "unknown_node", "Unknown equipment")
        return False
    return True


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/network_quality",
    vol.Required("days"): vol.In((1, 7, 30)),
    vol.Optional("node_id"): vol.All(str, _uuid),
})
@websocket_api.require_admin
@websocket_api.async_response
async def network_quality(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Read a bounded period from Recorder without performing network probes."""
    if (entry := _entry(hass, connection, msg)) and _known(connection, msg, entry):
        await _answered(connection, msg, quality_report(hass, entry, msg["days"], msg.get("node_id")))


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/journal_day",
    vol.Optional("date"): vol.Match(r"^\d{4}-\d{2}-\d{2}$"),
    vol.Optional("node_id"): vol.All(str, _uuid),
    # The browser has words for the line that gathers the moves of one client; one that runs an earlier
    # bundle does not say so, and is given them one by one, as before.
    vol.Optional("roaming", default=False): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def journal_day(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Assemble one Journal day, or the last 24 hours of one equipment, from what is recorded."""
    if not (entry := _entry(hass, connection, msg)) or not _known(connection, msg, entry):
        return
    async def day() -> dict[str, Any]:
        found = await journal_view(hass, entry, msg.get("date"), msg.get("node_id"))
        # The history of one equipment keeps each of its moves.
        return gather_roaming(found) if msg.get("roaming") and "node_id" not in msg else found
    try:
        await _answered(connection, msg, day())
    except ValueError:
        connection.send_error(msg["id"], "invalid_format", "Unknown date")


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/week_summary",
    # The browser has words for a radio that does not settle on a channel; one that runs an earlier
    # bundle does not say so, and is not given what it would read as something else.
    vol.Optional("radios", default=False): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def week_summary(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """The last seven days in a page: what happened, what to look at and what changed."""
    if entry := _entry(hass, connection, msg):
        async def week() -> dict[str, Any]:
            found = await read_week(hass, entry)
            return found if msg["radios"] else {**found, "look": [point for point in found["look"] if point["kind"] != "radio_unstable"]}
        await _answered(connection, msg, week())


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/equipment_life",
    vol.Required("node_id"): vol.All(str, _uuid),
    vol.Required("days"): vol.In(PERIODS),
})
@websocket_api.require_admin
@websocket_api.async_response
async def equipment_life(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """The last days of one equipment: its availability, its access points, its signal and what to remember."""
    if (entry := _entry(hass, connection, msg)) and _known(connection, msg, entry):
        await _answered(connection, msg, read_life(hass, entry, msg["node_id"], msg["days"]))
