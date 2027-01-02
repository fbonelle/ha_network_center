"""Panel commands that say what each Wi-Fi network of the home is for.

Both are for administrators. What is written only changes what Network Center says: nothing is sent
to an access point. Several networks are settled by one write, all of them or none, and an answer
can be undone while nothing it wrote changed since.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, cast

import probatio as vol
from homeassistant.components import websocket_api
from homeassistant.core import callback

from ..model.command_payloads import SetWifiNetworks, WifiNetworkAnswer
from ..model.document import NODE, _uuid
from ..model.radios import network_name, radios_of
from ..model.topology import parse_nodes
from ..model.wifi_networks import GOALS, MAX_LABEL, MAX_PROFILES, PURPOSES, WifiNetwork, profile, wifi_networks
from .undo import undoable
from .websocket_api import _entry

if TYPE_CHECKING:
    from homeassistant.components.websocket_api import ActiveConnection
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
# The fields of a record an answer may write.
_FIELDS = ("wifi_networks", "wifi_radios", "radio_bssids", "broadcast_ssids")
_ANSWER = vol.Schema({
    # The network as the window shows it: its router, or its access point for one of its own, its name, and what it said then.
    vol.Required("router_id"): vol.All(str, _uuid),
    vol.Required("ssid"): network_name,
    vol.Required("token"): vol.Match(r"^[0-9a-f]{16}$"),
    vol.Required("purpose"): vol.Any(None, vol.In(PURPOSES)),
    vol.Optional("label"): vol.Any(None, vol.All(str, vol.Length(max=MAX_LABEL))),
    vol.Optional("goal"): vol.Any(None, vol.In(GOALS)),
    # The access points where this name is another network.
    vol.Optional("apart"): vol.All([vol.All(str, _uuid)], vol.Unique()),
    # A network of its own that is the one of its router after all.
    vol.Optional("join"): bool,
    # A network nobody broadcasts any more.
    vol.Optional("forget"): bool,
})


class _Refused(Exception):
    """An answer that cannot be written, with the code the panel is told."""


def _without(networks: list[Mapping[str, str]], name: str) -> list[Mapping[str, str]]:
    return [item for item in networks if item["ssid"] != name]


def _silenced(record: Mapping[str, Any], name: str) -> dict[str, Any]:
    """A record whose radios no longer say what a network is for; the same record when they said nothing."""
    radios = radios_of(record)
    if not any(item.get("ssid") == name and "purpose" in item for radio in radios for item in radio["networks"]):
        return dict(record)
    return {**record, "wifi_radios": [{**radio, "networks": [{key: value for key, value in item.items() if key != "purpose"} if item.get("ssid") == name else item
                                                             for item in radio["networks"]]} for radio in radios]}


def _settle(records: dict[str, dict[str, Any]], network: WifiNetwork, answer: WifiNetworkAnswer) -> None:
    """Write one answer in the records: the use on the record that holds the network, and nothing left on its radios."""
    held = network.router_id
    others = _without(list(records[held].get("wifi_networks", ())), network.ssid)
    apart = set(answer.get("apart", ()))
    if answer.get("forget"):
        if network.points:
            raise _Refused("invalid_format")
    elif answer.get("join"):
        if not network.own:
            raise _Refused("invalid_format")
    else:
        if apart - network.points.keys() or held in apart or network.own and apart or apart and apart == network.points.keys():
            raise _Refused("invalid_format")
        said = {key: value for key in ("purpose", "label", "goal") if (value := answer.get(key))}
        settled = profile({"ssid": network.ssid, **said})
        # A network nothing is said of needs no line of its own, but the one that keeps an access point apart.
        others = [*others, settled] if said or network.own else others
    records[held] = {**records[held], "wifi_networks": others}
    for key in network.points:
        if key in apart:
            # What its own radios said of it goes with it, when they agree.
            mine = {item for item in network.points[key].said if item}
            line = {"ssid": network.ssid, **({"purpose": next(iter(mine))} if len(mine) == 1 else {})}
            records[key] = {**records[key], "wifi_networks": [*_without(list(records[key].get("wifi_networks", ())), network.ssid), line]}
        records[key] = _silenced(records[key], network.ssid)


def _write(hass: HomeAssistant, entry: ConfigEntry, records: Mapping[str, Mapping[str, Any]]) -> bool:
    """Validate the whole tree and write it; False when it refuses the change."""
    try:
        nodes = [NODE({key: value for key, value in record.items() if key != "wifi_networks" or value}) for record in records.values()]
        topology = parse_nodes(nodes)
    except (ValueError, vol.Invalid):
        return False
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": nodes})
    entry.runtime_data.update_topology(topology, entry.runtime_data.observer_id)
    return True


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_wifi_networks",
    vol.Required("networks"): vol.All([_ANSWER], vol.Length(min=1, max=MAX_PROFILES)),
})
@websocket_api.require_admin
@callback
def set_wifi_networks(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Say what one or several networks are for, once for all the access points that broadcast each.

    The use goes to the record of the router and leaves the radios of its access points. ``apart``
    names those where the name is another network, which then has a line of its own; ``join`` gives
    such a network back to its router, ``forget`` drops one nobody broadcasts. A network the tree
    does not hold answers ``not_found``, one that says something else than the window showed
    ``settings_changed``, an answer that makes no sense ``invalid_format``: nothing is written then.
    """
    request = cast(SetWifiNetworks, msg)
    if not (entry := _entry(hass, connection, msg)):
        return
    records: dict[str, dict[str, Any]] = {record["node_id"]: dict(record) for record in entry.data["nodes"]}
    before = dict(records)
    visible = [record for record in records.values() if not record.get("inventory_hidden")]
    known = {(network.router_id, network.ssid): network for network in wifi_networks(visible)}
    try:
        for answer in request["networks"]:
            if (network := known.pop((answer["router_id"], answer["ssid"]), None)) is None:
                raise _Refused("not_found")
            if network.payload()["token"] != answer["token"]:
                raise _Refused("settings_changed")
            _settle(records, network, answer)
    except (_Refused, vol.Invalid) as refused:
        code = str(refused) if isinstance(refused, _Refused) else "invalid_format"
        _LOGGER.debug("Wi-Fi network answer rejected: reason=%s", code)
        connection.send_error(request["id"], code, "The Wi-Fi networks cannot be written")
        return
    changed = {key: record for key, record in records.items() if record != before[key]}
    if changed and not _write(hass, entry, records):
        _LOGGER.warning("Wi-Fi network answer rejected: reason=invalid_topology")
        connection.send_error(request["id"], "invalid_topology", "The tree refuses these networks")
        return
    written = {record["node_id"]: record for record in entry.data["nodes"]}
    # What an undo gives back, as long as nothing else changed it.
    token = undoable(entry.runtime_data.network_answers, {
        key: {field: (written[key].get(field), before[key].get(field)) for field in _FIELDS} for key in changed})
    _LOGGER.info("Wi-Fi networks settled: networks=%d, records=%d, apart=%d, joined=%d, forgotten=%d", len(request["networks"]), len(changed),
                 sum(len(answer.get("apart", ())) for answer in request["networks"]), sum(bool(answer.get("join")) for answer in request["networks"]),
                 sum(bool(answer.get("forget")) for answer in request["networks"]))
    connection.send_result(request["id"], {"undo": token, "networks": entry.runtime_data.topology.wifi_networks})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/undo_wifi_networks",
    vol.Required("token"): vol.Match(r"^[0-9a-f]{32}$"),
})
@websocket_api.require_admin
@callback
def undo_wifi_networks(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Give back every field an answer wrote, what the radios said before included.

    One that is no longer kept is ``not_found``; one whose records were edited since is ``settings_changed``.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    answers = entry.runtime_data.network_answers
    if (answer := answers.get(msg["token"])) is None:
        connection.send_error(msg["id"], "not_found", "Nothing to undo")
        return
    records = {record["node_id"]: dict(record) for record in entry.data["nodes"]}
    if any(key not in records or any(records[key].get(field) != value for field, (value, _) in fields.items()) for key, fields in answer.items()):
        connection.send_error(msg["id"], "settings_changed", "The Wi-Fi networks changed meanwhile")
        return
    for key, fields in answer.items():
        records[key] = {field: value for field, value in {**records[key], **{field: former for field, (_, former) in fields.items()}}.items()
                        if field not in _FIELDS or value is not None}
    if not _write(hass, entry, records):
        connection.send_error(msg["id"], "invalid_topology", "The tree refuses the former state")
        return
    del answers[msg["token"]]
    _LOGGER.info("Wi-Fi network answer undone: records=%d", len(answer))
    connection.send_result(msg["id"], {})
