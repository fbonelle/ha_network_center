"""The agents of one entry at work: what they are asked, what the refresh reads of them, and what the panel shows.

The agents answer whether supervision runs or is paused: their state is published as it
changes, and what they found is read at the next refresh or address reading.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Collection, Mapping, Sequence
from ipaddress import IPv4Address, IPv4Network
from typing import TYPE_CHECKING, Any
from uuid import UUID

from homeassistant.util import dt as dt_util

from ..agents.findings import Findings
from ..agents.hub import Agent, AgentHub
from ..agents.messages import FUNCTIONS, PING, WIFI, AgentNetwork, Asked
from ..agents.mqtt_link import MqttLink
from ..agents.places import Place, networks_left, place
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
                 arrived: Callable[[], None], own_networks: Callable[[], tuple[Sequence[IPv4Network], Mapping[str, str]]]) -> None:
        self.hass = hass
        self._publish = publish
        self._topology = topology
        # The networks Home Assistant is on, and the MAC address it reads at each address there.
        self._own_networks = own_networks
        self.left: list[str] = []
        self.settings: dict[str, AgentSettings] = {}
        self.hub = AgentHub(hass, self.publish, arrived, self.wanted)
        self._read: tuple[float, Findings] | None = None
        self._placed: tuple[Any, dict[tuple[str, AgentNetwork], Place]] = (None, {})
        self.running = False

    async def start(self, options: Mapping[str, Any]) -> None:
        """Reach the agents from now on, with the settings kept."""
        self.settings, self.left = read_settings(options), networks_left(options)
        self.running = True
        await self.hub.start([MqttLink(self.hass, self.hub)])

    async def close(self) -> None:
        """Leave nothing open."""
        self.running = False
        await self.hub.close()

    async def apply(self, options: Mapping[str, Any]) -> None:
        """Take the settings an administrator just saved, and send what changed."""
        settings, left = read_settings(options), networks_left(options)
        if (settings, left) != (self.settings, self.left):
            self.settings, self.left = settings, left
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
            self._read = (now, Findings(self.hub.agents.values(), now, self.place))
        return self._read[1]

    def own_networks(self) -> Sequence[IPv4Network]:
        """The networks Home Assistant is on."""
        return self._own_networks()[0]

    def place(self, agent_id: str, network: AgentNetwork) -> Place:
        """Where a network of an agent lies now."""
        return self.places().get((agent_id, network)) or Place()

    def places(self) -> dict[tuple[str, AgentNetwork], Place]:
        """Where every network of every agent lies, worked out again when the agents, the tree or the readings of here changed."""
        stood = [(agent.agent_id, network) for agent in self.hub.agents.values() if agent.info is not None for network in agent.info.networks]
        if not stood:
            return {}
        topology, (networks, neighbours) = self._topology(), self._own_networks()
        # The objects are kept with the answer: one of the same identity is the same object.
        read_for = (id(topology), networks, id(neighbours), tuple(self.left), tuple(stood))
        if self._placed[0] is None or self._placed[0][0] != read_for:
            self._placed = ((read_for, topology, neighbours),
                            {(agent_id, network): place(agent_id, network, topology.nodes.values(), networks, neighbours, self.left) for agent_id, network in stood})
        return self._placed[1]

    def elsewhere(self, macs: Collection[str]) -> Place | None:
        """The other network an equipment stands on, as the agent that saw it last tells it."""
        return self.findings().elsewhere(macs) if self.hub.agents and macs else None

    def routers_elsewhere(self) -> dict[str, IPv4Network]:
        """The routers whose network an agent stands on while Home Assistant does not, each with that network."""
        return {found.router_id: network.network for (_, network), found in self.places().items() if found.site is not None and found.router_id is not None}

    def reads(self, address: str) -> bool:
        """Whether an agent stands on a network that holds an address: it can read the device behind it."""
        return any(IPv4Address(address) in network.network for agent in self.hub.agents.values() if agent.info is not None for network in agent.info.networks)

    def quiet_listeners(self) -> frozenset[str]:
        """The Wi-Fi listeners that do not listen because of what their agent says of itself: it is away, or its listening is off or impossible."""
        return frozenset(agent.info.listener for agent in self.hub.agents.values()
                         if agent.info is not None and agent.info.listener and not agent.works(WIFI))

    def ping(self, node: Node) -> list[dict[str, Any]]:
        """What the agents chosen to follow an equipment say of its last ping, one entry each; empty for one that nobody follows."""
        found = []
        for agent in self.hub.agents.values() if node.ip is not None else ():
            if str(node.node_id) not in self.settings.get(agent.agent_id, {}).get("followed", ()) or PING not in self.functions(agent):
                continue
            said = next((device for device in agent.found.get(PING, ()) if device.ip == str(node.ip)), None)
            found.append({"agent": agent.agent_id, "online": agent.works(PING), **({"at": said.at, "alive": bool(said.alive)} if said else {})})
        return found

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
        found = [self._row(agent) for agent in self.hub.agents.values() if agent.info is not None]
        return sorted(found, key=lambda row: (row["name"].casefold(), row["id"]))

    def _network(self, agent: Agent, network: AgentNetwork) -> dict[str, Any]:
        """One network of an agent: its addresses, whose it is, and how many devices the agent sees there."""
        found = self.place(agent.agent_id, network)
        seen = {device.mac or device.ip for devices in agent.found.values() for device in devices
                if device.ip is not None and IPv4Address(device.ip) in network.network}
        row = {"network": str(network.network), "address": network.address, "router": network.router, "router_mac": network.router_mac,
               "router_id": found.router_id, "elsewhere": found.site is not None, "unknown": found.unknown, "devices": len(seen)}
        return {key: value for key, value in row.items() if value}

    def _row(self, agent: Agent) -> dict[str, Any]:
        info, asked = agent.info, self.functions(agent)
        assert info is not None  # an agent that has said nothing of itself is not shown
        row: dict[str, Any] = {
            "id": agent.agent_id, "name": info.name, "mode": agent.link.mode, "online": agent.online,
            "encrypted": info.encrypted, "devices": len({device.mac or device.ip for found in agent.found.values() for device in found}),
            "networks": [self._network(agent, network) for network in info.networks],
            "functions": {},
        }
        for key in FUNCTIONS:
            if (state := info.functions.get(key)) is not None:
                row["functions"][key] = {"on": key in asked, "state": state.state, **({"reason": state.reason} if state.reason else {}), **state.figures}
        for key, value in (("version", info.version), ("listener", info.listener), ("interface", info.interface),
                           ("gone_at", None if agent.online else agent.gone_at), ("followed", self.settings.get(agent.agent_id, {}).get("followed"))):
            if value is not None:
                row[key] = value
        return row
