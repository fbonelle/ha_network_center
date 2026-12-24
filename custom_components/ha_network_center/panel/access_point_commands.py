"""Panel commands that say which record is the access point a router names for its clients.

Both are for administrators. An answer validates the whole graph first, changes nothing on
refusal, and can be undone while nothing it wrote changed since.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import probatio as vol
from homeassistant.components import websocket_api
from homeassistant.core import callback

from ..const import ACCESS_POINTS_LEFT, MAX_ACCESS_POINTS_LEFT
from ..model.access_point_names import left_access_points, name_key, serves_below, tree_records, with_name
from ..model.declared_radios import MAX_AP_NAME, bssid, reported_names
from ..model.document import NODE, _uuid
from ..model.topology import parse_nodes
from ..runtime.setting_changes import watched
from ..storage.journal import record_change
from .websocket_api import _entry

if TYPE_CHECKING:
    from homeassistant.components.websocket_api import ActiveConnection
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
# How many answers can be undone: those one window saves at once, in the reverse order.
MAX_UNDO = 32
# What a record that becomes an access point under a router no longer says of its place.
_FORMER_PLACE = ("assigned_router_id", "access_point_unknown")


def _holder(records: Mapping[str, Mapping[str, Any]], scope: list[str], key: str) -> str | None:
    """The record that holds a name as given by its router."""
    return next((node for node in scope if key in map(name_key, reported_names(records[node].get("reported_ap_name")))), None)


def _write(hass: HomeAssistant, entry: ConfigEntry, changed: Mapping[str, Mapping[str, Any]], left: list[list[str]]) -> bool:
    """Write the changed fields, None withdrawing one, and the questions left; False when the tree refuses them."""
    try:
        records = [NODE({field: value for field, value in {**record, **changed.get(record["node_id"], {})}.items()
                         if value is not None or field not in changed.get(record["node_id"], {})})
                   if record["node_id"] in changed else record for record in entry.data["nodes"]]
        topology = parse_nodes(records)
    except (ValueError, vol.Invalid):
        return False
    options = {**entry.options, ACCESS_POINTS_LEFT: left}
    if not left and ACCESS_POINTS_LEFT not in entry.options:
        del options[ACCESS_POINTS_LEFT]
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": records}, options=options)
    entry.runtime_data.settings_seen = watched(entry.options, entry.data)
    entry.runtime_data.update_topology(topology, entry.runtime_data.observer_id)
    return True


def _told(hass: HomeAssistant, entry: ConfigEntry, record: Mapping[str, Any], *, count: int | None = None,
          before: str | None = None, after: str | None = None) -> None:
    """The Journal line of a record that takes, or gives up, the name or the address of an access point."""
    record_change(hass, entry.entry_id, "access_point_identified", key=record["node_id"], node=record["node_id"],
                  name=record["name"], device=record.get("device_id"), sources=["panel"], before=before, after=after, count=count)


def _moved(hass: HomeAssistant, entry: ConfigEntry, record: Mapping[str, Any], before: str | None, after: str | None) -> None:
    """The Journal line of a record the answer attached under its router, or gave back its former place."""
    record_change(hass, entry.entry_id, "equipment_moved", key=record["node_id"], node=record["node_id"], name=record["name"],
                  device=record.get("device_id"), sources=["panel"], before=before, after=after)


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/identify_access_point",
    vol.Required("router_id"): vol.All(str, _uuid),
    # The access point as its router names it: a name, or a MAC address (`by`).
    vol.Required("reported"): vol.All(str, vol.Length(min=1, max=MAX_AP_NAME)),
    vol.Required("by"): vol.In(("name", "mac")),
    # The record it is; null when nobody knows, and it is then no longer asked.
    vol.Required("node_id"): vol.Any(None, vol.All(str, _uuid)),
    # The record that held the name when the window was opened: the write is refused when it changed meanwhile.
    vol.Optional("previous"): vol.Any(None, vol.All(str, _uuid)),
})
@websocket_api.require_admin
@callback
def identify_access_point(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Say which record is the access point a router names, or that nobody knows.

    The record takes the name beside its own, or the MAC address beside its others; a plain
    device becomes an access point, and one that hangs from nothing is attached under the
    router. The name leaves the record that held it. An unknown router or record answers
    ``not_found``, one that cannot be that access point ``invalid_placement``, a MAC address
    another record carries ``in_use`` and a name that changed hands ``settings_changed``.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    runtime, node, router = entry.runtime_data, msg["node_id"], msg["router_id"]
    records = {record["node_id"]: record for record in entry.data["nodes"]}
    topology = runtime.topology
    if UUID(router) not in topology.nodes or (node is not None and UUID(node) not in topology.nodes):
        connection.send_error(msg["id"], "not_found", "Node does not exist")
        return
    by_mac = msg["by"] == "mac"
    reported = bssid(msg["reported"]) if by_mac else msg["reported"].strip()
    if not reported or len(reported.splitlines()) != 1:
        connection.send_error(msg["id"], "invalid_format", "This names no access point")
        return
    scope, key = tree_records(topology, router, records), name_key(reported)
    held = None if by_mac else _holder(records, scope, key)
    if "previous" in msg and msg["previous"] != held:
        _LOGGER.debug("Access point answer rejected: the name changed hands since the window was opened")
        connection.send_error(msg["id"], "settings_changed", "The access point changed meanwhile")
        return
    changed: dict[str, dict[str, Any]] = {}
    if node is not None:
        if (place := serves_below(topology, topology.nodes[UUID(node)], UUID(router))) is None:
            connection.send_error(msg["id"], "invalid_placement", "This equipment cannot be that access point")
            return
        if by_mac and any(reported in record.get("mac_addresses", ()) for uid, record in records.items() if uid != node):
            connection.send_error(msg["id"], "in_use", "Another equipment carries this address")
            return
        if place:
            changed[node] = {**place, **({field: None for field in _FORMER_PLACE if field in records[node]} if "parent_id" in place else {})}
        if by_mac and reported not in (own := records[node].get("mac_addresses", [])):
            changed.setdefault(node, {})["mac_addresses"] = [*own, reported]
    if not by_mac:
        for uid, change in with_name(records, {*scope, *([node] if node else [])}, node, reported).items():
            changed.setdefault(uid, {}).update(change)
    before = left_access_points(entry.options)
    left = [item for item in before if item != [router, key]]
    if node is None:
        left = [*left, [router, key]][-MAX_ACCESS_POINTS_LEFT:]
    clients = sum(len(question["node_ids"]) for question in runtime.snapshot.get("unknown_access_points", ())
                  if question["router_id"] == router and name_key(question["reported"]) == key)
    if not _write(hass, entry, changed, left):
        _LOGGER.warning("Access point answer rejected: reason=invalid_topology")
        connection.send_error(msg["id"], "invalid_topology", "The tree refuses this access point")
        return
    # What an undo gives back, as long as nothing else changed it.
    token = uuid4().hex
    answers = runtime.ap_answers
    while len(answers) >= MAX_UNDO:
        answers.pop(next(iter(answers)))
    answers[token] = {
        "left": (left, before), "node": node, "held": held, "reported": reported,
        "under": records[router]["name"] if node is not None and "parent_id" in changed.get(node, {}) else None,
        "records": {uid: {field: (value, records[uid].get(field)) for field, value in change.items()} for uid, change in changed.items()}}
    if node is not None and (under := answers[token]["under"]):
        _moved(hass, entry, records[node], None, under)
    if node is not None and node != held:
        _told(hass, entry, records[node], after=reported, count=clients or None)
    if held is not None and held != node:
        _told(hass, entry, records[held], before=reported)
    _LOGGER.info("Access point named by a router was answered: known=%s, by=%s, clients=%d, records=%d",
                 node is not None, msg["by"], clients, len(changed))
    connection.send_result(msg["id"], {"clients": clients, "undo": token})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/undo_access_point",
    vol.Required("token"): vol.Match(r"^[0-9a-f]{32}$"),
})
@websocket_api.require_admin
@callback
def undo_access_point(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Give back what the last answer about an access point changed, field by field.

    A window that saved several answers undoes them from the last to the first. An answer that
    is no longer kept is ``not_found``; one whose fields no longer hold what it wrote, because
    a later answer or an edit changed them, is ``settings_changed``.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    runtime = entry.runtime_data
    if (answer := runtime.ap_answers.get(msg["token"])) is None:
        connection.send_error(msg["id"], "not_found", "Nothing to undo")
        return
    records = {record["node_id"]: record for record in entry.data["nodes"]}
    written, former = answer["left"]
    if left_access_points(entry.options) != written or any(
            uid not in records or any(records[uid].get(field) != value for field, (value, _) in change.items())
            for uid, change in answer["records"].items()):
        connection.send_error(msg["id"], "settings_changed", "The access point changed meanwhile")
        return
    if not _write(hass, entry, {uid: {field: value for field, (_, value) in change.items()}
                                for uid, change in answer["records"].items()}, former):
        connection.send_error(msg["id"], "invalid_topology", "The tree refuses the former state")
        return
    del runtime.ap_answers[msg["token"]]
    if answer["node"] is not None and answer["node"] != answer["held"]:
        _told(hass, entry, records[answer["node"]], before=answer["reported"])
    if answer["under"]:
        _moved(hass, entry, records[answer["node"]], answer["under"], None)
    if answer["held"] is not None and answer["held"] != answer["node"]:
        _told(hass, entry, records[answer["held"]], after=answer["reported"])
    _LOGGER.info("Access point answer undone: records=%d", len(answer["records"]))
    connection.send_result(msg["id"], {})
