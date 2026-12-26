"""What the agents found, as evidence about devices: where each one is, whether it is there, and what it says of itself.

A device is known by its MAC address. One an agent only knows by its IP address (an
announcement read before the kernel resolved it) takes the MAC address that agent gives to
that address elsewhere; without one it says nothing, since an address alone names nobody.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from ipaddress import IPv4Address
from typing import Any

from ..probes.names import usable_name
from .hub import Agent
from .messages import DHCP, MDNS, NAMES, PING, SWEEP, UPNP, AgentNetwork, Device
from .places import Place

# Where each network of an agent lies.
Places = Callable[[str, AgentNetwork], Place]

# The name the sources of a device give the agents by.
AGENT = "agent"
# A device is there for as long after it was last seen: two sweeps, and the time one takes.
THERE_SECONDS = 660.0
# A sweep that ended longer ago than this no longer says who is there.
SWEEP_SECONDS = 660.0
# How long an address an agent gave is read as the one a device has now, and how recently a device
# nobody else knows must have been seen to be listed as a new one.
ADDRESS_SECONDS, NEW_SECONDS = 3600.0, 86400.0
# The name each function reads, with the probe it stands beside, the most telling first.
_NAMES = ((MDNS, "name", "mdns"), (NAMES, "netbios", "netbios"), (NAMES, "snmp", "snmp"), (NAMES, "dns", "reverse_dns"))
# What a source of Home Assistant would have called the maker and the model an announcement gives.
_DECLARED = ((UPNP, "ssdp"), (MDNS, "mdns"))


@dataclass(slots=True)
class Finding:
    """What one agent knows of one device."""

    agent_id: str
    mac: str
    # When any of its functions last saw the device, and the address it had then.
    at: float
    ip: str | None = None
    ip_at: float = 0.0
    # Where the network of that address lies.
    place: Place = field(default_factory=Place)
    # Whether it is there now: yes, no once a sweep that works no longer finds it, or nothing to say.
    home: bool | None = None
    # Whether the agent itself is there to say it.
    online: bool = True
    hostname: str | None = None
    # Facts about the hardware, and the names the device announced, in the words the inventory uses.
    facts: list[dict[str, Any]] = field(default_factory=list)
    names: dict[str, dict[str, Any]] = field(default_factory=dict)
    services: tuple[str, ...] = ()


def _known_macs(agent: Agent) -> dict[str, str]:
    """The MAC address an agent gives each IP address, the latest reading of it."""
    found: dict[str, tuple[float, str]] = {}
    for devices in agent.found.values():
        for device in devices:
            if device.ip and device.mac and device.at >= found.get(device.ip, (0.0, ""))[0]:
                found[device.ip] = (device.at, device.mac)
    return {ip: mac for ip, (_, mac) in found.items()}


def _around(agent: Agent, now: float) -> Iterable[tuple[str, Device]]:
    """What stands around an agent that is there: its own host, and the router of each of its networks."""
    if not agent.online or agent.info is None:
        return
    for network in agent.info.networks:
        for mac, ip in ((network.mac, network.address), (network.router_mac, network.router)):
            if mac and ip:
                yield SWEEP, Device(now, ip, mac)


def findings(agent: Agent, now: float, places: Places) -> dict[str, Finding]:
    """What one agent knows of each device, by MAC address."""
    by_ip = _known_macs(agent)
    networks = [(network.network, places(agent.agent_id, network)) for network in agent.info.networks] if agent.info is not None else []
    found: dict[str, Finding] = {}
    reported = [(function, device) for function, devices in agent.found.items() if function != PING for device in devices]
    for function, device in (*reported, *_around(agent, now)):
        mac = device.mac or (by_ip.get(device.ip) if device.ip else None)
        if mac is None:
            continue
        item = found.setdefault(mac, Finding(agent.agent_id, mac, device.at, online=agent.online))
        item.at = max(item.at, device.at)
        if device.ip and device.at >= item.ip_at:
            item.ip, item.ip_at = device.ip, device.at
        _describe(item, function, device)
    swept = agent.info.functions[SWEEP].figures.get("at") if agent.works(SWEEP) and agent.info is not None else None
    for item in found.values():
        if item.ip:
            address = IPv4Address(item.ip)
            item.place = next((place for network, place in networks if address in network), item.place)
        if agent.online and now - item.at <= THERE_SECONDS:
            item.home = True
        elif swept is not None and now - swept <= SWEEP_SECONDS and item.at < swept:
            item.home = False
    return found


def _describe(item: Finding, function: str, device: Device) -> None:
    """Add what one function says of a device beside its addresses."""
    if function == DHCP and (hostname := device.facts.get("hostname")):
        item.hostname = hostname
    for source, name, probe in _NAMES:
        if source == function and device.ip and (said := usable_name(device.facts.get(name), device.ip)):
            item.names[probe] = {"name": said, "at": device.at}
    if function == NAMES:
        # What the device declares over SNMP goes with its name, as the integration's own probe keeps it.
        declared = {key: device.facts[key] for key in ("manufacturer", "model", "description") if key in device.facts}
        if declared:
            item.names["snmp"] = {**item.names.get("snmp", {"at": device.at}), **declared}
    for source, label in _DECLARED:
        if source == function:
            item.facts.extend({"field": key, "value": device.facts[key], "source": label}
                              for key in ("type", "manufacturer", "model") if key in device.facts)
    if function == MDNS:
        item.services = device.services


class Findings:
    """What every agent found, read once for a refresh or a reading."""

    def __init__(self, agents: Collection[Agent], now: float, places: Places = lambda _agent, _network: Place()) -> None:
        self.now = now
        self.by_mac: dict[str, list[Finding]] = defaultdict(list)
        for agent in agents:
            for mac, item in findings(agent, now, places).items():
                self.by_mac[mac].append(item)
        for items in self.by_mac.values():
            items.sort(key=lambda item: -item.at)

    def of(self, macs: Collection[str]) -> list[Finding]:
        """What the agents know of a device, by its addresses, the latest first."""
        return sorted((item for mac in macs for item in self.by_mac.get(mac, ())), key=lambda item: -item.at)

    def presence(self, macs: Collection[str]) -> list[dict[str, Any]]:
        """What each agent says of the presence of a device, as the trackers of a record are read."""
        said: dict[str, dict[str, Any]] = {}
        for item in self.of(macs):
            if item.agent_id in said and not (item.home and not said[item.agent_id].get("home")):
                continue
            entry: dict[str, Any] = {"agent": item.agent_id, "kind": "scan", "at": item.at}
            if not item.online:
                entry["quality"] = "agent_offline"
            elif item.home is None:
                entry["quality"] = "stale"
            else:
                entry.update(quality="observed", home=item.home, current=True)
            said[item.agent_id] = entry
        return list(said.values())

    def elsewhere(self, macs: Collection[str]) -> Place | None:
        """The other network a device was last seen on, when the latest agent that saw it stands on another one than Home Assistant's."""
        latest = next(iter(self.of(macs)), None)
        return latest.place if latest is not None and latest.place.site is not None else None

    def announced(self, macs: Collection[str]) -> dict[str, dict[str, Any]]:
        """What a device announced to the agents, by the probe it answers to: the latest of each."""
        found: dict[str, dict[str, Any]] = {}
        for item in self.of(macs):
            for probe, said in item.names.items():
                if probe not in found or said["at"] > found[probe]["at"]:
                    found[probe] = dict(said)
        return found


def newest(first: Mapping[str, Any], second: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """The answers of the integration's own probes, completed by what the agents were told.

    A name the integration read itself wins while it is the latest; a fact only one of them has is kept.
    """
    merged = dict(first)
    for probe, said in second.items():
        own = merged.get(probe)
        if not isinstance(own, Mapping) or not own.get("name"):
            merged[probe] = {**said, **(own if isinstance(own, Mapping) else {})}
        elif said.get("name") and said["at"] > (own.get("named_at") or own.get("at") or 0):
            merged[probe] = {**own, **said}
        else:
            merged[probe] = {**said, **own}
    return merged
