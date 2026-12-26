"""Where the networks of the agents lie: the one Home Assistant is on, another one that a record owns, or one nobody declared.

Two networks can use the same addresses: two homes often do. What tells them apart is the
MAC address of their router, which an agent reads beside its network, and which Home
Assistant reads too on its own. An address found on another network is kept with the
``site`` that names this network, so that it is never compared with one of here.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from ipaddress import IPv4Network
from typing import TYPE_CHECKING, Any

from ..model.address_plan import NETWORK_OWNERS
from .messages import AgentNetwork

if TYPE_CHECKING:
    from ..model.models import Node

# The networks an administrator does not know, kept so that they are not asked again.
AGENT_NETWORKS_LEFT = "agent_networks_left"
MAX_NETWORKS_LEFT = 32


@dataclass(frozen=True, slots=True)
class Place:
    """Where one network of an agent lies."""

    # What names the network when it is another one than Home Assistant's; None when it is that one.
    site: str | None = None
    # The record whose network it is, when one is known.
    router_id: str | None = None
    # Whether nobody said yet whose network it is.
    unknown: bool = False


def with_network_left(options: Mapping[str, Any], key: str) -> dict[str, Any]:
    """The options once a network is one nobody knows: the oldest leaves first beyond the bound."""
    return {**options, AGENT_NETWORKS_LEFT: [*(item for item in networks_left(options) if item != key), key][-MAX_NETWORKS_LEFT:]}


def without_networks_of(options: Mapping[str, Any], agent_id: str) -> dict[str, Any]:
    """The options once an agent is removed: the networks that its identifier names go with it."""
    left = [item for item in networks_left(options) if not item.startswith(f"{agent_id}/")]
    return {**{key: value for key, value in options.items() if key != AGENT_NETWORKS_LEFT}, **({AGENT_NETWORKS_LEFT: left} if left else {})}


def network_key(agent_id: str, network: AgentNetwork) -> str:
    """What names a network from one start to the next: its router's MAC address, else the agent that stands on it."""
    return network.router_mac or f"{agent_id}/{network.network}"


def networks_left(options: Mapping[str, Any]) -> list[str]:
    """The networks nobody knows, as they are stored."""
    stored = options.get(AGENT_NETWORKS_LEFT)
    return [item for item in stored if isinstance(item, str)][-MAX_NETWORKS_LEFT:] if isinstance(stored, (list, tuple)) else []


def _is_here(network: AgentNetwork, host_networks: Sequence[IPv4Network], neighbours: Mapping[str, str]) -> bool:
    """Whether a network of an agent is one Home Assistant is on itself.

    Without the networks of the host, nothing is called another one. The same addresses are
    the same network unless the router proves otherwise: Home Assistant sees another MAC
    address than the agent at the address of that router.
    """
    if not host_networks:
        return True
    if not any(network.network.overlaps(own) for own in host_networks):
        return False
    seen = neighbours.get(network.router) if network.router else None
    return not (network.router_mac and seen and seen != network.router_mac)


def place(agent_id: str, network: AgentNetwork, nodes: Iterable[Node], host_networks: Sequence[IPv4Network],
          neighbours: Mapping[str, str], left: Collection[str]) -> Place:
    """Where a network of an agent lies, from the records and from what Home Assistant reads of its own networks."""
    owners = [node for node in nodes if node.node_type in NETWORK_OWNERS]
    here = _is_here(network, host_networks, neighbours)
    named = [node for node in owners if network.router_mac and network.router_mac in node.mac_addresses]
    if not named and here:
        named = [node for node in owners if network.router and str(node.ip) == network.router]
    elif not named and not network.router_mac:
        # A router the agent cannot name is recognised by the network its record declares.
        named = [node for node in owners if str(network.network) in node.lan_subnets.split()]
    router = str(named[0].node_id) if len(named) == 1 else None
    if here:
        return Place(router_id=router)
    key = network_key(agent_id, network)
    return Place(router or key, router, router is None and key not in left)
