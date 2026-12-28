"""The agents of one entry at work: what they are asked, what the refresh reads of them, and what the panel shows.

The agents answer whether supervision runs or is paused: their state is published as it
changes, and what they found is read at the next refresh or address reading.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Collection, Mapping, Sequence
from ipaddress import IPv4Address, IPv4Network
from typing import TYPE_CHECKING, Any
from uuid import UUID

from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from ..agents.direct_link import DirectLink, Target
from ..agents.direct_store import direct_payload, direct_store, read_direct
from ..agents.findings import Findings
from ..agents.hub import Agent, AgentHub
from ..agents.messages import ASK_EVERY, FUNCTIONS, PING, WIFI, AgentNetwork, Asked
from ..agents.mqtt_link import MqttLink
from ..agents.places import Place, networks_left, place
from ..agents.settings import AgentSettings, read_settings
from ..inventory.listener_forget import withdraw_listener
from ..model.probe_schedule import interval_hours
from ..sources.direct_listeners import DirectListener
from ..sources.listeners import AWAY_SECONDS
from ..storage.store_writes import GROUPED_WRITE_SECONDS

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from ..model.models import Node
    from ..model.topology import Topology

_LOGGER = logging.getLogger(__name__)
# How long what the agents found is read once for all, when nothing changed: only its age moves on, and is counted in minutes.
FINDINGS_SECONDS = 30.0
# The setting of an agent that says how long a Wi-Fi client is not heard before it is away.
AWAY_SETTING = "wifi_away_after"
# Where the networks lie when no agent stands on any.
_NOWHERE: dict[tuple[str, AgentNetwork], Place] = {}


class AgentWatch:
    """What the integration does with its agents."""

    def __init__(self, hass: HomeAssistant, entry_id: str, publish: Callable[[list[dict[str, Any]]], None], topology: Callable[[], Topology],
                 arrived: Callable[[], None], own_networks: Callable[[], tuple[Sequence[IPv4Network], Mapping[str, str]]],
                 listener_told: Callable[[], None] = lambda: None, routers: Callable[[], Mapping[UUID, str]] = dict) -> None:
        self.hass = hass
        self._publish = publish
        self._topology = topology
        # The networks Home Assistant is on, and the MAC address it reads at each address there.
        self._own_networks = own_networks
        # The router whose network each equipment was on at the last refresh.
        self._routers = routers
        # Called when a Wi-Fi listener reached directly says what it applies.
        self._listener_told = listener_told
        self.left: list[str] = []
        self.settings: dict[str, AgentSettings] = {}
        # How often the devices are asked who they are, in seconds: the interrogation cycle, for the agents too.
        self.ask_every = interval_hours({}) * 3600
        self.hub = AgentHub(hass, self.publish, arrived, self.wanted)
        # The agents called with a key, and where these connections are kept.
        self._store = direct_store(hass, entry_id)
        self._mqtt = MqttLink(hass, self.hub)
        self._connecting = asyncio.Lock()
        self._save_waits = False
        # What the agents found as it was last read: when, with which agents there, and their networks lying where.
        self._read: tuple[float, list[str], dict[tuple[str, AgentNetwork], Place], Findings] | None = None
        self._placed: tuple[Any, dict[tuple[str, AgentNetwork], Place]] = (None, {})
        # The networks of the agents that were Home Assistant's own, each with the reading of here that said so.
        self._here: dict[tuple[str, IPv4Network], Mapping[str, str]] = {}
        # The connection being tried with an agent that is added.
        self._trying: DirectLink | None = None
        self.running = False

    async def start(self, options: Mapping[str, Any]) -> None:
        """Reach the agents from now on, with the settings kept."""
        self.settings, self.left, self.ask_every = read_settings(options), networks_left(options), interval_hours(options) * 3600
        self.running = True
        await self.hub.start([self._mqtt, *await self._restore()])

    async def _restore(self) -> list[DirectLink]:
        """The agents called with a key, as the last run left them, each shown with what it said last."""
        try:
            stored = await self._store.async_load()
        except (HomeAssistantError, OSError) as err:
            _LOGGER.error("The direct connections could not be read: error=%s", type(err).__name__)
            return []
        kept, set_aside = read_direct(stored)
        if set_aside:
            _LOGGER.warning("Direct connections set aside: count=%d", set_aside)
        links = []
        for agent_id, (target, said) in kept.items():
            link = DirectLink(self.hass, self.hub, target, agent_id, self.publish, self._listener_told)
            for topic, payload in said.items():
                link.keep(topic, payload)
            self.hub.owners[agent_id] = link
            self.hub.take(link, agent_id, "status", b"offline")
            for topic, payload in said.items():
                self.hub.take(link, agent_id, topic.rpartition("/")[2], payload.encode(), live=False)
            links.append(link)
        return links

    def _direct(self) -> list[DirectLink]:
        """The agents called with a key."""
        return [link for link in self.hub.owners.values() if isinstance(link, DirectLink)]

    def direct_listeners(self) -> tuple[DirectListener, ...]:
        """The Wi-Fi listeners that run in these agents."""
        return tuple(link.listener for link in self._direct() if link.listener is not None)

    def listener_name(self, listener_id: str) -> str | None:
        """The name of the agent a Wi-Fi listener runs in, or None when no agent holds it."""
        return next((self.name(agent) for agent in self.hub.agents.values() if agent.info is not None and agent.info.listener == listener_id), None)

    def name(self, agent: Agent) -> str:
        """The name of an agent: the one given here, else the one of its own."""
        return self.settings.get(agent.agent_id, {}).get("name") or (agent.info.name if agent.info is not None else "")

    def _kept(self) -> dict[str, Any]:
        self._save_waits = False
        return direct_payload(self._direct())

    async def _save(self) -> None:
        try:
            await self._store.async_save(self._kept())
        except (HomeAssistantError, OSError) as err:
            _LOGGER.error("The direct connections could not be written: error=%s", type(err).__name__)

    def _save_later(self) -> None:
        """Write what the agents last said once an hour at most, and when Home Assistant stops."""
        if self.hub.owners and not self._save_waits:
            self._save_waits = True
            self._store.async_delay_save(self._kept, GROUPED_WRITE_SECONDS)

    async def connect(self, target: Target, agent_id: str | None = None) -> str | None:
        """Call an agent with a key from now on, once it has answered; None, else why it was refused.

        ``agent_id`` is an agent already known, whose key changes or that was on the broker.
        Nothing changes unless the agent answers with this key and is the one expected.
        """
        async with self._connecting:
            others = [link for key, link in self.hub.owners.items() if isinstance(link, DirectLink) and key != agent_id]
            if any((link.target.address, link.target.port) == (target.address, target.port) for link in others):
                return "in_use"
            former = self.hub.owners.get(agent_id) if agent_id is not None else None
            if isinstance(former, DirectLink):
                # Its calls with the key it had would keep the agent from answering this one.
                await former.close()
            link = self._trying = DirectLink(self.hass, self.hub, target, None, self.publish, self._listener_told)
            refused = await link.verify()
            self._trying = None
            if not self.running:
                # Unloaded meanwhile: nothing is kept of it.
                await link.close()
                return "unreachable"
            if refused is None and (link.agent_id != agent_id if agent_id is not None else link.agent_id in self.hub.owners):
                refused = "in_use" if link.agent_id in self.hub.owners else "other_agent"
            if refused is not None or link.agent_id is None:
                await link.close()
                if isinstance(former, DirectLink) and self.running and self.hub.owners.get(former.agent_id or "") is former:
                    await former.reopen()
                return refused or "unreachable"
            listener = known.info.listener if (known := self.hub.agents.get(link.agent_id)) is not None and known.info is not None else None
            before = await self.hub.adopt(link, link.agent_id)
            link.accept()
            await self._save()
            if before is self._mqtt:
                # What the agent and its Wi-Fi listener left on the broker names them still, and says that they are gone.
                await self.hub.clear_on(self._mqtt, link.agent_id)
                if listener is not None:
                    await withdraw_listener(self.hass, listener)
            self.publish()
            _LOGGER.info("Agent reached with its key: agents=%d", len(self.hub.agents))
            return None

    async def remove(self, agent_id: str) -> bool:
        """Leave nothing of an agent, its key and its Wi-Fi listener included; False when it could not be cleared."""
        direct, agent = agent_id in self.hub.owners, self.hub.agents.get(agent_id)
        if not direct and agent is not None and agent.info is not None and agent.info.listener is not None and not (
                await withdraw_listener(self.hass, agent.info.listener)):
            return False
        if not await self.hub.remove(agent_id):
            return False
        if direct:
            await self._save()
        return True

    async def close(self) -> None:
        """Leave nothing open; what the agents said last is kept for the next start."""
        self.running = False
        if self._trying is not None:
            await self._trying.close()
        direct = bool(self.hub.owners)
        await self.hub.close()
        if direct:
            await self._save()

    async def apply(self, options: Mapping[str, Any]) -> None:
        """Take the settings an administrator just saved, and send what changed."""
        settings, left, ask_every = read_settings(options), networks_left(options), interval_hours(options) * 3600
        if (settings, left, ask_every) != (self.settings, self.left, self.ask_every):
            self.settings, self.left, self.ask_every = settings, left, ask_every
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
        """What an agent is asked, once somebody decided something of it, given back since or not."""
        if agent.agent_id not in self.settings:
            return None
        return Asked(self.functions(agent), self.followed(agent), self.values(agent))

    def values(self, agent: Agent) -> dict[str, str | int]:
        """The settings an agent is asked: those decided here, and the interrogation cycle."""
        return {**self.settings.get(agent.agent_id, {}).get("values", {}), ASK_EVERY: self.ask_every}

    def followed(self, agent: Agent) -> tuple[str, ...]:
        """The addresses an agent follows: those of the equipment chosen for it, as their records give them now."""
        nodes = self._topology().nodes
        found = []
        for key in self.settings.get(agent.agent_id, {}).get("followed", ()):
            try:
                node = nodes.get(UUID(key))
            except ValueError:
                continue
            if node is not None and self._can_ping(agent, node):
                found.append(str(node.ip))
        return tuple(dict.fromkeys(found))

    def _routers_of(self, node: Node) -> tuple[str, ...]:
        """What an equipment lies behind, the nearest first: as its record says, else as the last refresh read it."""
        topology, router = self._topology(), node.assigned_router_id or node.parent_id
        if router is None:
            router = UUID(read) if (read := self._routers().get(node.node_id)) else node.tracker_router_id
        if router is None or router not in topology.nodes:
            return ()
        return tuple(str(hub) for hub in topology.path(router, topology.roots[router]))

    def _can_ping(self, agent: Agent, node: Node) -> bool:
        """Whether an equipment stands on a network of an agent: its address is there, and nothing says that it is on another network of the same addresses."""
        if node.ip is None or agent.info is None:
            return False
        address = IPv4Address(str(node.ip))
        on = [self.place(agent.agent_id, network) for network in agent.info.networks if address in network.network]
        others = {found.router_id for (_, network), found in self.places().items() if found.site is not None and address in network.network}
        if not on or not others:
            return bool(on)
        # The router of another network that holds this address, when the equipment is that router or lies behind it.
        behind = (str(node.node_id), *self._routers_of(node))
        site = next((router for router in behind if router in others), None)
        if site is not None:
            return any(found.site is not None and found.router_id == site for found in on)
        if len(behind) == 1 and (seen := self.elsewhere(node.mac_addresses)) is not None:
            # Its record names nothing: it is where an agent saw it last.
            return any(found.site == seen.site for found in on)
        # Behind any other router, or at an address of Home Assistant's own networks, it is an equipment of here until its record says otherwise.
        here = len(behind) > 1 or any(address in network for network in self.own_networks())
        return any((found.site is None) == here for found in on)

    def _same_addresses(self, agent: Agent) -> list[str]:
        """The equipment that has an address of the networks of an agent while it stands on another one: the ping of that agent cannot follow it."""
        if agent.info is None or all(found.site is None for found in self.places().values()):
            return []
        networks = [network.network for network in agent.info.networks]
        there = [node for node in self._topology().nodes.values() if node.ip is not None and any(IPv4Address(str(node.ip)) in network for network in networks)]
        return [str(node.node_id) for node in there if not self._can_ping(agent, node)]

    # What a refresh reads -----------------------------------------------------------------------------

    def findings(self) -> Findings:
        """What the agents found, read once for everything that asks for it.

        It is read again when an agent said something, came or left, when their networks lie
        elsewhere, or when it is old: a refresh asks for it for every equipment, every few seconds.
        """
        now, places, there = self._now(), self.places(), [agent.agent_id for agent in self.hub.agents.values() if agent.online]
        if self._read is None or self._read[1] != there or self._read[2] is not places or not 0 <= now - self._read[0] < FINDINGS_SECONDS:
            self._read = (now, there, places, Findings(self.hub.agents.values(), now, self.place, self._own_networks()[1].values()))
        return self._read[3]

    @staticmethod
    def _now() -> float:
        return dt_util.utcnow().timestamp()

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
            return _NOWHERE
        topology, (networks, neighbours) = self._topology(), self._own_networks()
        # The objects are kept with the answer: one of the same identity is the same object.
        read_for = (id(topology), networks, id(neighbours), tuple(self.left), tuple(stood))
        if self._placed[0] is None or self._placed[0][0] != read_for:
            before, placed = self._placed[1], {}
            for agent_id, network in stood:
                found, key = place(agent_id, network, topology.nodes.values(), networks, neighbours, self.left), (agent_id, network.network)
                if found.site is None:
                    self._here[key] = neighbours
                elif self._here.get(key) is neighbours:
                    # Its router just changed there, a new box at the same address for instance, and
                    # nothing was read here since: the next reading tells whether it changed here too.
                    found = next((former for (one, other), former in before.items() if (one, other.network) == key), Place())
                else:
                    self._here.pop(key, None)
                placed[agent_id, network] = found
            self._placed = ((read_for, topology, neighbours), placed)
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

    def wifi_away_delay(self) -> float:
        """How long a Wi-Fi listener may not hear a client before it says it away: the longest of theirs, in seconds."""
        said = [{**agent.info.settings, **self.values(agent)}.get(AWAY_SETTING) for agent in self.hub.agents.values() if agent.info is not None]
        return max([AWAY_SECONDS, *(float(value) for value in said if isinstance(value, int))])

    def ping(self, node: Node) -> list[dict[str, Any]]:
        """What the agents chosen to follow an equipment say of its last ping, one entry each; empty for one that nobody follows."""
        found = []
        for agent in self.hub.agents.values() if node.ip is not None else ():
            if str(node.node_id) not in self.settings.get(agent.agent_id, {}).get("followed", ()) or PING not in self.functions(agent):
                continue
            if not self._can_ping(agent, node):
                # What answers at this address there is another equipment.
                continue
            said = next((device for device in agent.found.get(PING, ()) if device.ip == str(node.ip)), None)
            found.append({"agent": agent.agent_id, "online": agent.works(PING), **({"at": said.at, "alive": bool(said.alive)} if said else {})})
        return found

    def presence(self, node: Node) -> list[dict[str, Any]]:
        """What the agents say of the presence of an equipment, for the readings of its trackers."""
        if not self.hub.agents or not node.mac_addresses:
            return []
        said = self.findings().presence(node.mac_addresses)
        for link in self._direct():
            if link.listener is not None and link.agent_id is not None and (
                    heard := link.listener.presence(node.mac_addresses, self._now(), node.network_max_age)):
                said.append({"agent": link.agent_id, "kind": "scan", **heard})
        return said

    async def forget(self, macs: Collection[str]) -> bool:
        """Erase removed devices from every agent; whether each one that knew them was told."""
        self._read = None
        told = [await link.forget(set(macs)) for link in self._direct()]
        return await self.hub.forget(macs) and all(told)

    # What the panel shows --------------------------------------------------------------------------------

    def publish(self) -> None:
        """Publish the agents as they stand; what they found is read again."""
        self._read = None
        if self.running:
            self._save_later()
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
            "id": agent.agent_id, "name": self.name(agent), "mode": agent.link.mode, "online": agent.online,
            "encrypted": info.encrypted, "devices": len({device.mac or device.ip for found in agent.found.values() for device in found}),
            "networks": [self._network(agent, network) for network in info.networks],
            "functions": {},
        }
        for key in FUNCTIONS:
            if (state := info.functions.get(key)) is not None:
                row["functions"][key] = {"on": key in asked, "state": state.state, **({"reason": state.reason} if state.reason else {}), **state.figures}
        for key, value in (("version", info.version), ("listener", info.listener), ("interface", info.interface),
                           ("gone_at", None if agent.online else agent.gone_at), ("followed", self.settings.get(agent.agent_id, {}).get("followed")),
                           ("same_addresses", self._same_addresses(agent) or None)):
            if value is not None:
                row[key] = value
        if row["name"] != info.name:
            row["own_name"] = info.name
        if info.settings:
            # Each setting as it is asked, else as the agent has it of its own.
            decided = self.settings.get(agent.agent_id, {}).get("values", {})
            row["settings"] = {key: {"value": decided.get(key, own), "own": own} for key, own in info.settings.items() if key != ASK_EVERY}
        if isinstance(agent.link, DirectLink):
            row.update(address=agent.link.target.address, port=agent.link.target.port)
            if not agent.online and agent.link.trouble:
                row["trouble"] = agent.link.trouble
        return row
