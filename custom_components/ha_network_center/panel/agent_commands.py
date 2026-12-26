"""Panel commands about the agents: turn a function on or off, look at a card again, remove an agent.

All are for administrators. What an agent is asked is kept in the options of the entry, and
the agent is told by the hub (``agents/hub.py``) as soon as it is there to hear it.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import probatio as vol
from homeassistant.components import websocket_api

from ..agents.messages import FUNCTIONS
from ..agents.settings import with_settings, without_agent
from .websocket_api import _entry

if TYPE_CHECKING:
    from homeassistant.components.websocket_api import ActiveConnection
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
AGENT_ID = vol.Match(r"^[0-9a-f]{12}$")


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
    hass.config_entries.async_update_entry(entry, options=with_settings(
        entry.options, agent.agent_id, functions=[key for key in FUNCTIONS if key in wanted]))
    await watch.apply(entry.options)
    _LOGGER.info("Agent function %s: function=%s", "turned on" if msg["on"] else "turned off", msg["function"])
    connection.send_result(msg["id"], {"agents": watch.rows()})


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
    if not await watch.hub.remove(agent.agent_id):
        connection.send_error(msg["id"], "unavailable", "What the agent left could not be cleared")
        return
    options = without_agent(entry.options, agent.agent_id)
    if options != entry.options:
        hass.config_entries.async_update_entry(entry, options=options)
    _LOGGER.info("Agent removed")
    connection.send_result(msg["id"])
