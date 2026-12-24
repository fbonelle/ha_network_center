"""Panel commands about the MAC addresses of an equipment: a new one that is its own, a former one to give up."""

from __future__ import annotations

import logging
from collections.abc import Collection, Mapping, Sequence
from typing import TYPE_CHECKING, Any

import probatio as vol
from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState

from ..inventory.equipment_removal import read_neighbors
from ..inventory.known_devices import abandoned, annotate_known, refusing, taking, without_addresses
from ..inventory.listener_forget import forget_clients
from ..inventory.network_inventory import presentation, preview
from ..model.document import _uuid
from ..model.topology import parse_nodes
from ..runtime.setting_changes import watched
from ..storage.journal import record_change
from .websocket_api import _entry

if TYPE_CHECKING:
    from homeassistant.components.websocket_api import ActiveConnection
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)


async def _give_up(hass: HomeAssistant, entry: ConfigEntry, node: str, macs: Collection[str], neighbors: Sequence[Any] | None) -> None:
    """Erase addresses an equipment gave up, wherever Network Center and its listeners keep them.

    One of them that shows itself again goes through the discovery like a device never seen. The
    readings do not give it back to the equipment meanwhile, whatever still names it as its own.
    """
    if not macs:
        return
    runtime = entry.runtime_data
    await runtime.address_monitor.leave_out(node, macs)
    keys, traces = abandoned(hass, entry, macs, neighbors)
    await runtime.inventory_monitor.erase(keys, set(macs), traces)
    await runtime.address_monitor.forget((), [sorted(macs)])
    if not await forget_clients(hass, macs):
        await runtime.inventory_monitor.forget_later(set(macs))


def _write(hass: HomeAssistant, entry: ConfigEntry, record: Mapping[str, Any], options: Mapping[str, Any]) -> bool:
    """Write one changed record with the options in a single write; False when the tree refuses it."""
    records = [dict(record) if item["node_id"] == record["node_id"] else item for item in entry.data["nodes"]]
    try:
        topology = parse_nodes(records)
    except (ValueError, vol.Invalid):
        return False
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": records}, options=dict(options))
    entry.runtime_data.settings_seen = watched(entry.options, entry.data)
    entry.runtime_data.update_topology(topology, entry.runtime_data.observer_id)
    return True


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/known_device",
    # The new device, as the inventory names it, and the equipment it was said to be.
    vol.Required("key"): vol.All(str, vol.Length(min=1, max=200)),
    vol.Required("node_id"): vol.All(str, _uuid),
    vol.Required("same"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def known_device(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Answer whether a new device is the known equipment the inventory proposes.

    ``same``: the equipment takes its address and gives up the former one, in one write. Else the
    question is no longer asked for these two. A device the inventory no longer proposes as this
    equipment is refused as ``inventory_changed``.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    neighbors = await read_neighbors(hass, entry)
    if entry.state is not ConfigEntryState.LOADED:
        connection.send_error(msg["id"], "not_loaded", "Network Center is not loaded")
        return
    rows = presentation(preview(hass, entry, neighbors), include_optional=True)["rows"]
    if entry.runtime_data.address_monitor is not None:
        entry.runtime_data.address_monitor.annotate(rows)
    annotate_known(entry, rows)
    row = next((row for row in rows if row["key"] == msg["key"] and row.get("known_as") == msg["node_id"]), None)
    if row is None or entry.runtime_data.import_lock.locked():
        connection.send_error(msg["id"], "inventory_changed", "Inventory changed")
        return
    if not msg["same"]:
        hass.config_entries.async_update_entry(entry, options=refusing(entry.options, msg["node_id"], row["macs"]))
        _LOGGER.info("New device answered to be another one than the equipment proposed")
        connection.send_result(msg["id"], {})
        return
    record = next(record for record in entry.data["nodes"] if record["node_id"] == msg["node_id"])
    changed, options, dropped = taking(hass, entry, record, row)
    if not _write(hass, entry, changed, options):
        connection.send_error(msg["id"], "invalid_topology", "The equipment cannot take this address")
        return
    record_change(hass, entry.entry_id, "mac_replaced", key=msg["node_id"], node=msg["node_id"], name=record["name"], sources=["panel"],
                  before=", ".join(sorted(dropped)) or None, after=", ".join(row["macs"]))
    await _give_up(hass, entry, msg["node_id"], dropped, neighbors)
    _LOGGER.info("Known equipment took a new address: given_up=%d", len(dropped))
    connection.send_result(msg["id"], {})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/drop_address",
    vol.Required("node_id"): vol.All(str, _uuid),
    vol.Required("mac"): vol.Match(r"^(?:[0-9a-f]{2}:){5}[0-9a-f]{2}$"),
})
@websocket_api.require_admin
@websocket_api.async_response
async def drop_address(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Take a former MAC address out of an equipment that has another one.

    Refused as ``not_found`` for an address the equipment does not hold, and as ``in_use`` for
    its only one: nothing would identify it any more.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    neighbors = await read_neighbors(hass, entry)
    if entry.state is not ConfigEntryState.LOADED:
        connection.send_error(msg["id"], "not_loaded", "Network Center is not loaded")
        return
    record = next((record for record in entry.data["nodes"] if record["node_id"] == msg["node_id"]), None)
    if record is None or msg["mac"] not in record.get("mac_addresses", ()) or entry.runtime_data.import_lock.locked():
        connection.send_error(msg["id"], "not_found", "The equipment does not hold this address")
        return
    if len(record["mac_addresses"]) < 2:
        connection.send_error(msg["id"], "in_use", "It is the only address of the equipment")
        return
    if not _write(hass, entry, without_addresses(hass, record, {msg["mac"]}), entry.options):
        connection.send_error(msg["id"], "invalid_topology", "The address cannot be taken out")
        return
    record_change(hass, entry.entry_id, "mac_replaced", key=msg["node_id"], node=msg["node_id"], name=record["name"], sources=["panel"],
                  before=msg["mac"])
    await _give_up(hass, entry, msg["node_id"], {msg["mac"]}, neighbors)
    _LOGGER.info("Former address taken out of an equipment")
    connection.send_result(msg["id"], {})
