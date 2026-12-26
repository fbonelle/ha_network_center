"""The address sweep: the datagrams that make a host resolve the addresses around it (ARP).

One empty datagram to each address makes the network stack of the host resolve that address:
who answered is then read in the neighbour table of the host. No port is opened, and what
was sent asks nothing of the device that receives it.
"""

from __future__ import annotations

import asyncio
import socket
from collections.abc import Collection, Iterable, Sequence
from ipaddress import IPv4Address, IPv4Network

from .networks import is_private

# Addresses resolved by one sweep at most: beyond a /23 the neighbour table of the host could
# overflow, so a larger network is left to the passive sources.
SWEEP_LIMIT = 510
# The discard service: the datagram only has to leave the host for the address to be resolved.
SWEEP_PORT = 9
# How many addresses are asked in a row, and the pause after them, in seconds.
BURST, BURST_PAUSE = 32, 0.05
# How long the neighbours are given to answer before the table is read.
SWEEP_SETTLE = 1.5


def host_count(networks: Iterable[IPv4Network]) -> int:
    """How many addresses these networks hold for hosts."""
    return sum(max(network.num_addresses - 2, 0) for network in networks)


def in_order(hosts: Iterable[IPv4Address]) -> list[str]:
    """Addresses as texts, in the order of the network."""
    return [str(host) for host in sorted(hosts)]


def whole_networks(networks: Collection[IPv4Network], own: Collection[IPv4Address]) -> tuple[list[str], str]:
    """Every address of these networks but ``own``, and ``ok``; else none, and why.

    Every address is checked against the private blocks, not only the networks: one whose
    prefix reaches beyond them never takes the sweep outside them.
    """
    if not networks:
        return [], "no_network"
    if host_count(networks) > SWEEP_LIMIT:
        return [], "too_large"
    return in_order({host for network in networks for host in network.hosts() if host not in own and is_private(host)}), "ok"


async def resolve_addresses(targets: Sequence[str]) -> int:
    """Make the host resolve each address: one empty datagram, sent in small bursts.

    Each burst has a socket of its own. The kernel holds a datagram until its address is
    resolved, seconds for one that nobody has, and counts it against its socket: a single one
    would have no room left for the last addresses of a network, at every sweep.

    Returns how many datagrams the network stack accepted. The answers are not read here:
    they land in the neighbour table of the host.
    """
    sent = 0
    for start in range(0, len(targets), BURST):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.setblocking(False)
            for target in targets[start:start + BURST]:
                try:
                    sock.sendto(b"", (target, SWEEP_PORT))
                    sent += 1
                except OSError:
                    # A full table or an unreachable network: the next sweep tries again.
                    pass
        await asyncio.sleep(BURST_PAUSE)
    await asyncio.sleep(SWEEP_SETTLE)
    return sent
