"""Panel commands that remove equipment: what a removal would change, and the removal.

A removal hands what the removed equipment carries to another record, or removes the whole
branch, in one write. A device something sees on the network now would come back at the next
reading: a configured one is removed all the same and is discovered again like a device never
seen; one the inventory only found is refused, since ignoring it is what keeps it out.
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Mapping, Sequence
from typing import TYPE_CHECKING, Any

import probatio as vol
from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.util import dt as dt_util

from ..inventory.entity_uses import uses
from ..inventory.equipment_removal import Removal, erase, read_neighbors
from ..model.document import _uuid
from ..model.equipment_edits import branch_of
from ..model.topology import parse_nodes
from ..runtime.setting_changes import watched
from ..storage.journal import record_change
from .websocket_api import _entry

if TYPE_CHECKING:
    from uuid import UUID

    from homeassistant.components.websocket_api import ActiveConnection
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

_SELECTION: dict[str | vol.Marker, Any] = {
    vol.Optional("node_ids", default=list): vol.All([vol.All(str, _uuid)], vol.Length(max=1000), vol.Unique()),
    vol.Optional("keys", default=list): vol.All([vol.All(str, vol.Length(min=1, max=200))], vol.Length(max=1000), vol.Unique()),
}


async def _read(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any], entry: ConfigEntry,
                neighbors: Sequence[Any] | None) -> Removal | None:
    """The removal a request names, or None once its refusal is answered."""
    if entry.state is not ConfigEntryState.LOADED:
        connection.send_error(msg["id"], "not_loaded", "Network Center is not loaded")
        return None
    if not msg["node_ids"] and not msg["keys"]:
        connection.send_error(msg["id"], "invalid_format", "Choose what to remove")
        return None
    removal = Removal(hass, entry, msg["node_ids"], msg["keys"], neighbors)
    if not removal.known():
        connection.send_error(msg["id"], "not_found", "A device is no longer listed")
        return None
    return removal


@websocket_api.websocket_command({vol.Required("type"): "ha_network_center/removal_preview", **_SELECTION})
@websocket_api.require_admin
@websocket_api.async_response
async def removal_preview(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Say what a removal would change, for each device and everything declared under it; write nothing."""
    if not (entry := _entry(hass, connection, msg)):
        return
    if removal := await _read(hass, connection, msg, entry, await read_neighbors(hass, entry)):
        # What uses the entities that go: those of the chosen equipment, and with the branch when it goes too.
        payload = {**removal.payload(), "uses": await uses(hass, entry, removal.node_ids)}
        if removal.branch:
            payload["branch_uses"] = await uses(hass, entry, [*removal.node_ids, *(node for node, _ in removal.branch)])
        connection.send_result(msg["id"], payload)


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/remove_equipment", **_SELECTION,
    vol.Required("token"): str,
    # What becomes of the equipment declared under the removed one: attached elsewhere, or removed too.
    vol.Optional("branch"): vol.In(("attach", "remove")),
    vol.Optional("parent_id"): vol.Any(None, vol.All(str, _uuid)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def remove_equipment(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Remove records and discovered devices, with what depends on them, in one write.

    ``token`` is the one of the preview: a tree changed since then is refused as
    ``settings_changed``. A selection that carries other records says what becomes of them
    (``branch``), or is refused as ``invalid_format``; a parent that cannot take them is refused
    as ``invalid_placement``. A discovered device something sees now is refused as
    ``still_seen``. Nothing is written on refusal.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    neighbors = await read_neighbors(hass, entry)
    runtime = entry.runtime_data
    monitor = runtime.inventory_monitor
    async with monitor.lock:
        # Nothing is awaited between reading the records and writing them.
        if not (removal := await _read(hass, connection, msg, entry, neighbors)):
            return
        refusal = _refusal(removal, msg, runtime.import_lock.locked())
        if refusal is None:
            removed = [*removal.node_ids, *((node for node, _ in removal.branch) if msg.get("branch") == "remove" else ())]
            try:
                nodes, observer = removal.without(removed, msg.get("parent_id"))
                topology = parse_nodes(nodes)
            except (ValueError, vol.Invalid):
                refusal = "invalid_placement"
        if refusal is not None:
            _LOGGER.warning("Equipment removal rejected: reason=%s", refusal)
            connection.send_error(msg["id"], refusal, "Nothing was removed")
            return
        erased = removal.erased(removed, dt_util.utcnow().timestamp())
        returning = sum(removal.returns(node) for node in removed)
        hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": nodes, "observer_node_id": observer},
                                               options=removal.options(removed, nodes))
        # The removal has its own Journal line: the rule or the followed radio that goes with it is no setting saved.
        runtime.settings_seen = watched(entry.options, entry.data)
        if removed:
            runtime.update_topology(topology, _node_id(topology, observer))
            _drop_findings(runtime, removed)
        monitor.forget(erased.keys, erased.macs, erased.traces)
        await monitor.keep_erased()
    _tell(hass, entry, removal, msg)
    cleared = await erase(hass, runtime, erased, removed)
    _LOGGER.info("Equipment removed: records=%d, discovered=%d, still_seen=%d, traces=%d",
                 len(removed), len(removal.keys), returning, len(erased.traces))
    connection.send_result(msg["id"], {"removed": len(removed) + len(removal.keys), "returning": returning,
                                          **({} if cleared else {"broker_failed": True})})


def _refusal(removal: Removal, msg: Mapping[str, Any], importing: bool) -> str | None:
    """Why a removal cannot be written, or None."""
    if importing or removal.token() != msg["token"]:
        return "settings_changed"
    if removal.branch and "branch" not in msg:
        return "invalid_format"
    if any(removal.seen(key) for key in removal.keys):
        return "still_seen"
    return None


def _node_id(topology: Any, observer: str | None) -> UUID | None:
    return next((node for node in topology.nodes if str(node) == observer), None)


def _drop_findings(runtime: Any, removed: Collection[str]) -> None:
    """Take the removed records out of the address findings at once, without waiting for the next reading."""
    findings = runtime.address_findings
    kept = {name: [item for item in items if item.get("node_id") not in removed] for name, items in findings.items()}
    kept["address_gaps"] = [{**gap, "node_ids": left} for gap in findings["address_gaps"]
                            if (left := [node for node in gap["node_ids"] if node not in removed])]
    if kept != findings:
        runtime.publish_fields(address_findings=kept)


def _tell(hass: HomeAssistant, entry: ConfigEntry, removal: Removal, msg: Mapping[str, Any]) -> None:
    """One Journal line per removed device, with what became of the equipment under it."""
    parent = removal.records.get(msg.get("parent_id") or "", {}).get("name")
    for node in removal.node_ids:
        below = [uid for uid, _ in branch_of(removal.records.values(), [node]) if uid not in removal.node_ids]
        record_change(hass, entry.entry_id, "equipment_removed", key=node, name=removal.records[node]["name"], sources=["panel"],
                      node=node, count=len(below) or None, facts={"branch": msg["branch"]} if below else None,
                      after=parent if below and msg["branch"] == "attach" else None)
    for key in removal.keys:
        record_change(hass, entry.entry_id, "equipment_removed", key=key, name=removal.rows[key]["name"], sources=["panel"])
