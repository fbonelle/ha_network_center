"""The networks a question may be asked on: private, and directly attached to whoever asks."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from ipaddress import IPv4Address, IPv4Network
from typing import Any

# The private address blocks of RFC 1918: nothing is ever asked outside them.
PRIVATE_BLOCKS = tuple(IPv4Network(block) for block in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
_CONTAINER = re.compile(r"(?:lo|hassio|docker[0-9]+|podman[0-9]+|br-[a-fA-F0-9]{12}|veth[a-fA-F0-9]+)")


def is_private(address: Any) -> bool:
    """Whether a value is an IPv4 address of one of the private blocks."""
    try:
        ip = address if isinstance(address, IPv4Address) else IPv4Address(address)
    except ValueError:
        return False
    return any(ip in block for block in PRIVATE_BLOCKS)


# What reaches a machine without the Internet beside those: itself, and the addresses an overlay
# network such as Tailscale gives (RFC 6598), which are no more routed on the Internet.
_OVERLAY_BLOCKS = tuple(IPv4Network(block) for block in ("127.0.0.0/8", "100.64.0.0/10"))


def is_off_internet(address: Any) -> bool:
    """Whether a value is an IPv4 address the Internet cannot reach: private, of an overlay network, or of the machine itself."""
    try:
        ip = IPv4Address(address)
    except ValueError:
        return False
    return is_private(ip) or any(ip in block for block in _OVERLAY_BLOCKS)


def is_container_interface(name: str) -> bool:
    """Whether a network interface belongs to containers or to the host itself, not to a network of the home."""
    return bool(_CONTAINER.fullmatch(name))


def private_resolver(candidates: Iterable[Any], networks: Sequence[IPv4Network]) -> str | None:
    """The first name server that is private and on a network whoever asks is directly attached to."""
    for candidate in candidates:
        if isinstance(candidate, str) and is_private(candidate) and any(IPv4Address(candidate) in network for network in networks):
            return candidate
    return None
