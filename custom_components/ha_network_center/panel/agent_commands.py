"""Panel commands about the agents: turn a function on or off, set how it works, choose what a ping follows, look at a card
again, say what a new network is, propose the broker of a new agent, remove an agent.

All are for administrators. What an agent is asked is kept in the options of the entry, and
the agent is told by the hub (``agents/hub.py``) as soon as it is there to hear it.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import probatio as vol
from homeassistant.components import websocket_api
from homeassistant.core import callback

from ..addresses.home_broker import home_broker
from ..agents.direct_link import REFUSED, Target, new_key, read_key
from ..agents.messages import FUNCTIONS, LOG_LEVEL, LOG_LEVELS
from ..agents.places import network_key, with_network_left, without_networks_of
from ..agents.settings import DECIDED_BOUNDS, FOLLOWED_LIMIT, with_settings, without_agent
from ..agents.settings import NAME_LIMIT as AGENT_NAME_LIMIT
from ..model.address_plan import NETWORK_OWNERS
from ..model.document import NODE, _uuid
from ..model.models import meaningful_hostname
from ..model.topology import parse_nodes
from ..probes.names import readable
from ..runtime.setting_changes import setting_origin, watched
from ..storage.journal import record_change
from .websocket_api import _entry

if TYPE_CHECKING:
    from homeassistant.components.websocket_api import ActiveConnection
    from homeassistant.core import HomeAssistant

    from ..agents.messages import AgentNetwork
    from ..runtime.agent_watch import AgentWatch

_LOGGER = logging.getLogger(__name__)
AGENT_ID = vol.Match(r"^[0-9a-f]{12}$")
# The characters of a record's name at most, as the forms bound it.
NAME_LIMIT = 120


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_agent_function",
    vol.Required("agent_id"): AGENT_ID,
    vol.Required("function"): vol.In(FUNCTIONS),
    vol.Required("on"): bool,
})
@websocket_api.require_admin
@websocket_api.async_response
async def set_agent_function(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Turn one function of an agent on or off; the others stay as they are."""
    if not (entry := _entry(hass, connection, msg)):
        return
    watch = entry.runtime_data.agent_watch
    agent = watch.hub.agents.get(msg["agent_id"])
    if agent is None or agent.info is None or msg["function"] not in agent.info.functions:
        connection.send_error(msg["id"], "not_found", "This agent has no such function")
        return
    now = watch.functions(agent)
    wanted = now | {msg["function"]} if msg["on"] else now - {msg["function"]}
    with setting_origin("panel"):
        hass.config_entries.async_update_entry(entry, options=with_settings(
            entry.options, agent.agent_id, functions=[key for key in FUNCTIONS if key in wanted]))
    await watch.apply(entry.options)
    _LOGGER.info("Agent function %s: function=%s", "turned on" if msg["on"] else "turned off", msg["function"])
    connection.send_result(msg["id"], {"agents": watch.rows()})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_agent_settings",
    vol.Required("agent_id"): AGENT_ID,
    # None goes back to what the agent has of its own.
    vol.Optional("name"): vol.Any(None, vol.All(str, vol.Length(max=AGENT_NAME_LIMIT))),
    vol.Optional("values"): {
        vol.Optional(LOG_LEVEL): vol.Any(None, vol.In(LOG_LEVELS)),
        **{vol.Optional(key): vol.Any(None, vol.All(int, vol.Range(min=low, max=high))) for key, (low, high) in DECIDED_BOUNDS.items()},
    },
})
@websocket_api.require_admin
@websocket_api.async_response
async def set_agent_settings(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Name an agent, or set its log and how often it works; what is not given stays as it is."""
    if not (entry := _entry(hass, connection, msg)):
        return
    watch, given = entry.runtime_data.agent_watch, msg.get("values", {})
    agent = watch.hub.agents.get(msg["agent_id"])
    if agent is None or agent.info is None or not given.keys() <= agent.info.settings.keys():
        connection.send_error(msg["id"], "not_found", "This agent has no such setting")
        return
    changed: dict[str, Any] = {}
    if "name" in msg:
        # The name it has of its own is no name given to it.
        name = " ".join(readable(msg["name"] or "").split())
        changed["name"] = name if name and name != agent.info.name else None
    if given:
        values = {**watch.settings.get(agent.agent_id, {}).get("values", {}), **given}
        changed["values"] = {key: value for key, value in values.items() if value is not None} or None
    with setting_origin("panel"):
        hass.config_entries.async_update_entry(entry, options=with_settings(entry.options, agent.agent_id, **changed))
    await watch.apply(entry.options)
    _LOGGER.info("Agent set: settings=%s", ",".join(sorted([*given, *(["name"] if "name" in msg else [])])) or "none")
    connection.send_result(msg["id"], {"agents": watch.rows()})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_agent_followed",
    vol.Required("agent_id"): AGENT_ID,
    vol.Required("node_ids"): vol.All([vol.All(str, _uuid)], vol.Unique(), vol.Length(max=FOLLOWED_LIMIT)),
    # What the window was opened with: the write is refused when it changed meanwhile.
    vol.Required("previous"): [vol.All(str, _uuid)],
})
@websocket_api.require_admin
@websocket_api.async_response
async def set_agent_followed(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Choose the equipment whose presence the ping of an agent follows."""
    if not (entry := _entry(hass, connection, msg)):
        return
    runtime = entry.runtime_data
    watch, chosen = runtime.agent_watch, msg["node_ids"]
    if msg["agent_id"] not in watch.hub.agents or any(UUID(node_id) not in runtime.topology.nodes for node_id in chosen):
        connection.send_error(msg["id"], "not_found", "This agent or this equipment does not exist")
        return
    before = watch.settings.get(msg["agent_id"], {}).get("followed", [])
    if set(msg["previous"]) != set(before):
        connection.send_error(msg["id"], "settings_changed", "The choice changed meanwhile")
        return
    for node_id in set(chosen) - set(before):
        # What another source once answered says nothing of a ping: the first answer to one starts it.
        if not runtime.topology.nodes[UUID(node_id)].state_entity:
            runtime.last_answer.pop(UUID(node_id), None)
    with setting_origin("panel"):
        hass.config_entries.async_update_entry(entry, options=with_settings(entry.options, msg["agent_id"], followed=chosen))
    await watch.apply(entry.options)
    _LOGGER.info("Equipment followed by an agent: count=%d", len(chosen))
    connection.send_result(msg["id"])


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/answer_agent_network",
    vol.Required("agent_id"): AGENT_ID,
    vol.Required("network"): vol.All(str, vol.Length(max=18)),
    # A new router of this home, one that has a record, another place with an Internet access of its own, or nobody knows.
    vol.Required("answer"): vol.In(("router", "known", "place", "skip")),
    vol.Optional("node_id"): vol.All(str, _uuid),
    # The name of a record that is created, when the agent read none.
    vol.Optional("name"): vol.All(str, vol.Strip, vol.Length(min=1, max=NAME_LIMIT)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def answer_agent_network(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Say what a network that an agent stands on is; answers the record that owns it from now on, or none.

    A question that no longer stands answers ``not_found``, a router address another record
    carries ``in_use``, and a tree that refuses the change ``invalid_topology``.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    runtime = entry.runtime_data
    watch, agent = runtime.agent_watch, runtime.agent_watch.hub.agents.get(msg["agent_id"])
    network = next((item for item in agent.info.networks if str(item.network) == msg["network"]), None) if agent is not None and agent.info else None
    if agent is None or network is None or not watch.place(agent.agent_id, network).unknown:
        connection.send_error(msg["id"], "not_found", "This network is no longer to declare")
        return
    if msg["answer"] == "skip":
        hass.config_entries.async_update_entry(entry, options=with_network_left(entry.options, network_key(agent.agent_id, network)))
        await watch.apply(entry.options)
        _LOGGER.info("Network of an agent left unanswered on request")
        connection.send_result(msg["id"], {"node_id": None})
        return
    records = [dict(record) for record in entry.data["nodes"]]
    known = next((record for record in records if record["node_id"] == msg.get("node_id")), None) if msg["answer"] == "known" else None
    if msg["answer"] == "known" and (known is None or known.get("node_type") not in NETWORK_OWNERS):
        connection.send_error(msg["id"], "not_found", "Router does not exist")
        return
    if network.router_mac and any(network.router_mac in record.get("mac_addresses", ()) for record in records if record is not known):
        connection.send_error(msg["id"], "in_use", "Another equipment carries the address of this router")
        return
    record = known if known is not None else _new_router(watch, network, msg)
    if network.router_mac:
        record["mac_addresses"] = list(dict.fromkeys([*record.get("mac_addresses", ()), network.router_mac]))
    if not any(network.network.overlaps(own) for own in watch.own_networks()):
        # The same addresses as here are kept with the agent alone: declared, they would name devices of here.
        record["lan_subnets"] = " ".join(dict.fromkeys([*str(record.get("lan_subnets") or "").split(), str(network.network)]))
    if known is None:
        records.append(record)
    try:
        topology = parse_nodes([NODE(item) for item in records])
    except (ValueError, vol.Invalid):
        _LOGGER.warning("Network of an agent rejected: reason=invalid_topology")
        connection.send_error(msg["id"], "invalid_topology", "The tree refuses this router")
        return
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": records})
    runtime.settings_seen = watched(entry.options, entry.data)
    runtime.update_topology(topology, runtime.observer_id)
    if known is None:
        record_change(hass, entry.entry_id, "equipment_added", key=record["node_id"], name=record["name"], sources=["panel"], node=record["node_id"])
    watch.publish()
    _LOGGER.info("Network of an agent declared: answer=%s", msg["answer"])
    connection.send_result(msg["id"], {"node_id": record["node_id"], "name": record["name"]})


@websocket_api.websocket_command({vol.Required("type"): "ha_network_center/new_agent_key"})
@websocket_api.require_admin
@callback
def new_agent_key(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """A key for an agent that is being added: shown once, and kept only once the agent answered with it."""
    connection.send_result(msg["id"], {"key": new_key()})


@websocket_api.websocket_command({vol.Required("type"): "ha_network_center/agent_broker"})
@websocket_api.require_admin
@websocket_api.async_response
async def agent_broker(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """The broker a new agent is told to call, as the window that installs it proposes it: never its account."""
    connection.send_result(msg["id"], await home_broker(hass))


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/connect_agent",
    vol.Required("address"): vol.All(str, vol.Length(max=15)),
    vol.Required("port"): vol.All(int, vol.Range(min=1, max=65_535)),
    # Whatever is sent as a key is taken here and judged below: Home Assistant writes in its log the value a schema
    # refuses, and hides a password or a token there, not a field of this name.
    vol.Required("key"): object,
    # An agent already known, whose key changes or that spoke through the broker.
    vol.Optional("agent_id"): AGENT_ID,
})
@websocket_api.require_admin
@websocket_api.async_response
async def connect_agent(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Call an agent with a key, and keep the connection once it has answered."""
    if not (entry := _entry(hass, connection, msg)):
        return
    key = msg["key"]
    if not isinstance(key, str) or read_key(key) is None:
        # What is no key matches none: nobody is called, and nothing of it is kept or written.
        refused: str | None = REFUSED
    else:
        target = Target(msg["address"], msg["port"], key)
        refused = await entry.runtime_data.agent_watch.connect(target, msg.get("agent_id")) if target.usable else "invalid_address"
    if refused is not None:
        _LOGGER.info("Direct connection refused: reason=%s", refused)
        connection.send_error(msg["id"], refused, "The agent was not added")
        return
    connection.send_result(msg["id"])


def _new_router(watch: AgentWatch, network: AgentNetwork, msg: dict[str, Any]) -> dict[str, Any]:
    """The record of a router an agent stands behind, with what the agent knows of it: observed until somebody supervises it."""
    macs = [network.router_mac] if network.router_mac else []
    found = watch.findings().of(macs)
    said = [name for item in found for name in (item.hostname, *(entry.get("name") for entry in item.names.values()),
                                                *(fact["value"] for fact in item.facts if fact["field"] == "model")) if name and meaningful_hostname(name)]
    return {"node_id": str(uuid4()), "name": said[0][:NAME_LIMIT] if said else msg.get("name") or str(network.network), "importance": "ignored",
            "node_type": "gateway" if msg["answer"] == "place" else "router", **({"is_root": True} if msg["answer"] == "place" else {}),
            **({"ip": network.router} if network.router else {})}


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/check_agent_function",
    vol.Required("agent_id"): AGENT_ID,
    vol.Required("function"): vol.In(FUNCTIONS),
})
@websocket_api.require_admin
@websocket_api.async_response
async def check_agent_function(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Ask an agent to look again, at once, whether a function is possible."""
    if not (entry := _entry(hass, connection, msg)):
        return
    if not await entry.runtime_data.agent_watch.hub.check(msg["agent_id"], msg["function"]):
        connection.send_error(msg["id"], "unavailable", "The agent could not be asked")
        return
    connection.send_result(msg["id"])


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/remove_agent",
    vol.Required("agent_id"): AGENT_ID,
})
@websocket_api.require_admin
@websocket_api.async_response
async def remove_agent(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Forget an agent that is gone for good: its settings here, and what it left on the broker."""
    if not (entry := _entry(hass, connection, msg)):
        return
    watch = entry.runtime_data.agent_watch
    agent = watch.hub.agents.get(msg["agent_id"])
    if agent is None:
        connection.send_error(msg["id"], "not_found", "Agent does not exist")
        return
    if agent.online:
        # It would be back at once: it is stopped where it runs first.
        connection.send_error(msg["id"], "in_use", "The agent is still running")
        return
    if not await watch.remove(agent.agent_id):
        connection.send_error(msg["id"], "unavailable", "What the agent left could not be cleared")
        return
    options = without_networks_of(without_agent(entry.options, agent.agent_id), agent.agent_id)
    if options != entry.options:
        with setting_origin("panel"):
            hass.config_entries.async_update_entry(entry, options=options)
    _LOGGER.info("Agent removed")
    connection.send_result(msg["id"])
