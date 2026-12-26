"""The agents of one entry at work: what they are asked, what the refresh reads of them, and what the panel shows.

The agents answer whether supervision runs or is paused: their state is published as it
changes, and what they found is read at the next refresh or address reading.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Collection, Mapping
from typing import TYPE_CHECKING, Any
from uuid import UUID

from homeassistant.util import dt as dt_util

from ..agents.findings import Findings
from ..agents.hub import Agent, AgentHub
from ..agents.messages import FUNCTIONS, Asked
from ..agents.mqtt_link import MqttLink
from ..agents.settings import AgentSettings, read_settings

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from ..model.models import Node
    from ..model.topology import Topology

_LOGGER = logging.getLogger(__name__)
# What the agents found is read again at most this often: a refresh reads it for every equipment.
FINDINGS_SECONDS = 2.0


class AgentWatch:
    """What the integration does with its agents."""

    def __init__(self, hass: HomeAssistant, publish: Callable[[list[dict[str, Any]]], None], topology: Callable[[], Topology],
                 arrived: Callable[[], None]) -> None:
        self.hass = hass
        self._publish = publish
        self._topology = topology
        self.settings: dict[str, AgentSettings] = {}
        self.hub = AgentHub(hass, self.publish, arrived, self.wanted)
        self._read: tuple[float, Findings] | None = None
        self.running = False

    async def start(self) -> None:
        """Reach the agents from now on."""
        self.running = True
        await self.hub.start([MqttLink(self.hass, self.hub)])

    async def close(self) -> None:
        """Leave nothing open."""
        self.running = False
        await self.hub.close()

    async def apply(self, options: Mapping[str, Any]) -> None:
        """Take the settings an administrator just saved, and send what changed."""
        settings = read_settings(options)
        if settings != self.settings:
            self.settings = settings
            self.publish()
            await self.hub.enforce()

    # What each agent is asked --------------------------------------------------------------------

    def functions(self, agent: Agent) -> frozenset[str]:
        """The functions an agent is asked to run: those decided here, else those it says it was asked."""
        decided = self.settings.get(agent.agent_id, {}).get("functions")
        if decided is not None:
            return frozenset(decided)
        return agent.applied.functions if agent.applied is not None else frozenset()

    def wanted(self, agent: Agent) -> Asked | None:
        """What an agent is asked, once somebody decided something of it."""
        if agent.agent_id not in self.settings:
            return None
        return Asked(self.functions(agent), self.followed(agent))

    def followed(self, agent: Agent) -> tuple[str, ...]:
        """The addresses an agent follows: those of the equipment chosen for it, as their records give them now."""
        nodes = self._topology().nodes
        found = []
        for key in self.settings.get(agent.agent_id, {}).get("followed", ()):
            try:
                node = nodes.get(UUID(key))
            except ValueError:
                continue
            if node is not None and node.ip is not None:
                found.append(str(node.ip))
        return tuple(dict.fromkeys(found))

    # What a refresh reads -----------------------------------------------------------------------------

    def findings(self) -> Findings:
        """What the agents found, read once for everything that asks for it at the same moment."""
        now = dt_util.utcnow().timestamp()
        if self._read is None or not 0 <= now - self._read[0] < FINDINGS_SECONDS:
            self._read = (now, Findings(self.hub.agents.values(), now))
        return self._read[1]

    def presence(self, node: Node) -> list[dict[str, Any]]:
        """What the agents say of the presence of an equipment, for the readings of its trackers."""
        return self.findings().presence(node.mac_addresses) if self.hub.agents and node.mac_addresses else []

    async def forget(self, macs: Collection[str]) -> bool:
        """Erase removed devices from every agent; whether each one that knew them was told."""
        self._read = None
        return await self.hub.forget(macs)

    # What the panel shows --------------------------------------------------------------------------------

    def publish(self) -> None:
        """Publish the agents as they stand; what they found is read again."""
        self._read = None
        if self.running:
            self._publish(self.rows())

    def rows(self) -> list[dict[str, Any]]:
        """Each agent as the panel shows it, by name."""
        routers = {mac: str(node.node_id) for node in self._topology().nodes.values()
                   if node.node_type in ("router", "gateway") for mac in node.mac_addresses}
        found = [self._row(agent, routers) for agent in self.hub.agents.values() if agent.info is not None]
        return sorted(found, key=lambda row: (row["name"].casefold(), row["id"]))

    def _row(self, agent: Agent, routers: Mapping[str, str]) -> dict[str, Any]:
        info, asked = agent.info, self.functions(agent)
        assert info is not None  # an agent that has said nothing of itself is not shown
        row: dict[str, Any] = {
            "id": agent.agent_id, "name": info.name, "mode": agent.link.mode, "online": agent.online,
            "encrypted": info.encrypted, "devices": len({device.mac or device.ip for found in agent.found.values() for device in found}),
            "networks": [{"network": str(network.network), "address": network.address, **({"router": network.router} if network.router else {}),
                          **({"router_id": router} if (router := routers.get(network.router_mac or "")) else {})} for network in info.networks],
            "functions": {},
        }
        for key in FUNCTIONS:
            if (state := info.functions.get(key)) is not None:
                row["functions"][key] = {"on": key in asked, "state": state.state, **({"reason": state.reason} if state.reason else {}), **state.figures}
        for key, value in (("version", info.version), ("listener", info.listener), ("interface", info.interface),
                           ("gone_at", None if agent.online else agent.gone_at)):
            if value is not None:
                row[key] = value
        return row
