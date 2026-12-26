"""Panel commands that take back an association: at once, by undoing it, or later, by taking the device apart."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import probatio as vol
from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import callback

from ..inventory.equipment_removal import read_neighbors
from ..inventory.gathered_devices import changes, restored
from ..inventory.known_devices import separated
from ..inventory.network_inventory import presentation, preview
from ..model.document import _uuid
from ..storage.journal import record_change
from .known_commands import write_record
from .websocket_api import _entry

if TYPE_CHECKING:
    from homeassistant.components.websocket_api import ActiveConnection
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
# How many answers can be undone: more than one window gives before it is closed.
MAX_UNDO = 32
_MAC = vol.Match(r"^(?:[0-9a-f]{2}:){5}[0-9a-f]{2}$")


def undoable(entry: ConfigEntry, name: str | None, before: tuple[Mapping[str, Any], Mapping[str, Any]],
             after: tuple[Mapping[str, Any], Mapping[str, Any]], *, joined: bool) -> str:
    """Keep what an answer wrote, so that it can be undone; return the token that names it."""
    answers = entry.runtime_data.inventory_answers
    while len(answers) >= MAX_UNDO:
        answers.pop(next(iter(answers)))
    token = uuid4().hex
    answers[token] = {**changes(before, after), "name": name, "joined": joined}
    return token


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/separate_device",
    vol.Required("node_id"): vol.All(str, _uuid),
    # The addresses of the device, all of them, as the inventory lists it under the equipment.
    vol.Required("mac_addresses"): vol.All([_MAC], vol.Length(min=1, max=64), vol.Unique()),
    vol.Required("token"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def separate_device(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Take apart a device an equipment gathers: it gets its addresses back and is a new device to sort.

    Refused as ``inventory_changed`` when the inventory is no longer the one the window shows, or
    when the equipment does not gather that device any more.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    neighbors = await read_neighbors(hass, entry)
    if entry.state is not ConfigEntryState.LOADED:
        connection.send_error(msg["id"], "not_loaded", "Network Center is not loaded")
        return
    runtime = entry.runtime_data
    current = preview(hass, entry, neighbors)
    row = next((row for row in presentation(current, include_optional=True)["rows"] if row["node"] == msg["node_id"]), None)
    macs = sorted(msg["mac_addresses"])
    part = next((part for part in (row or {}).get("gathered", ()) if part["macs"] == macs), None)
    if current["token"] != msg["token"] or part is None or runtime.import_lock.locked():
        connection.send_error(msg["id"], "inventory_changed", "Inventory changed")
        return
    record = next(record for record in entry.data["nodes"] if record["node_id"] == msg["node_id"])
    # The reports that name this device, one that was already said to be apart included.
    keys = {item["key"] for item in current["rows"] if not item["node"] and set(item["macs"]) & set(macs)}
    before, after = (dict(record), dict(entry.options)), separated(hass, entry.options, record, macs, keys)
    if not write_record(hass, entry, *after):
        connection.send_error(msg["id"], "invalid_topology", "The device cannot be taken apart")
        return
    # What still names these addresses as those of the equipment does not give them back to it.
    await runtime.address_monitor.leave_out(msg["node_id"], macs)
    name = part["name"] or ", ".join(macs)
    _told(hass, entry, record, "review_rejected", name)
    _LOGGER.info("Device taken apart from an equipment: addresses=%d, reports=%d", len(macs), len(keys))
    connection.send_result(msg["id"], {"undo": undoable(entry, name, before, after, joined=False)})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/undo_inventory_answer",
    vol.Required("token"): vol.All(str, vol.Length(min=1, max=64)),
})
@websocket_api.require_admin
@callback
def undo_inventory_answer(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Give back every field an association, or its end, wrote.

    An answer that is no longer kept is ``not_found``; one whose fields no longer hold what it
    wrote, because something changed them since, is ``settings_changed``.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    runtime = entry.runtime_data
    answer = runtime.inventory_answers.get(msg["token"])
    record = next((record for record in entry.data["nodes"] if answer and record["node_id"] == answer["node"]), None)
    if answer is None or record is None:
        connection.send_error(msg["id"], "not_found", "Nothing to undo")
        return
    former = None if runtime.import_lock.locked() else restored(answer, record, entry.options)
    if former is None:
        connection.send_error(msg["id"], "settings_changed", "The equipment changed meanwhile")
        return
    if not write_record(hass, entry, *former):
        connection.send_error(msg["id"], "invalid_topology", "The tree refuses the former state")
        return
    del runtime.inventory_answers[msg["token"]]
    _told(hass, entry, record, "review_cleared" if answer["joined"] else "review_confirmed", answer["name"])
    _LOGGER.info("Inventory answer undone: fields=%d", len(answer["fields"]) + len(answer["entries"]))
    connection.send_result(msg["id"], {})


def _told(hass: HomeAssistant, entry: ConfigEntry, record: Mapping[str, Any], kind: str, device: str | None) -> None:
    record_change(hass, entry.entry_id, kind, key=record["node_id"], node=record["node_id"], name=record["name"],
                  device=record.get("device_id"), sources=["manual"], after=device)
