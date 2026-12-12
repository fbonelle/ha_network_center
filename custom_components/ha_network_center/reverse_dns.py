"""Ask the network's own name server for the name of an equipment known only by its MAC address.

This is a probe, off unless an administrator turns it on. It sends one reverse DNS question
(PTR) per address, and only:

- to the name server the network itself gave to the Home Assistant host (its DHCP name
  servers, else its gateway), when that server has a private address on a network the host
  is directly attached to. A private address is never asked of a public server;
- for a private address a source or the sweep already observed. It discovers no address
  and speaks to no equipment.

The name obtained is a proposal: nothing is renamed without the administrator. Names that
only rewrite the address, or say nothing, are set aside.
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import struct
from collections.abc import Iterable, Sequence
from ipaddress import IPv4Address, IPv4Network
from typing import Any

from .models import named_by_mac

_LOGGER = logging.getLogger(__name__)
DNS_PORT = 53
TIMEOUT_SECONDS = 2.0
# One question per equipment and per day at most, answered or not.
RETRY_SECONDS = 86400
# Questions asked in one reading at most; the others wait for the next reading.
MAX_PER_READING = 50
# Unanswered questions in a row after which the server is left alone until the next reading.
MAX_SILENT = 3
_PRIVATE = tuple(IPv4Network(block) for block in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9_-]{0,61}[A-Za-z0-9])?")
_EMPTY_NAMES = frozenset({"localhost", "unknown", "none", "null", "host", "client", "device", "dhcp"})
_PTR, _IN = 12, 1


def is_private(address: str) -> bool:
    try:
        ip = IPv4Address(address)
    except ValueError:
        return False
    return any(ip in block for block in _PRIVATE)


def private_resolver(candidates: Iterable[Any], networks: Sequence[IPv4Network]) -> str | None:
    """The first name server that is private and on a network the host is directly attached to."""
    for candidate in candidates:
        if not isinstance(candidate, str) or not is_private(candidate):
            continue
        if any(IPv4Address(candidate) in network for network in networks):
            return candidate
    return None


def question(address: str, query_id: int) -> bytes:
    """One PTR question for an IPv4 address, without asking for recursion.

    The server is asked for what it knows itself (its own leases and local names): a
    question it would have to pass on to another server is not to be passed on, so a
    private address never leaves the network through it.
    """
    name = b"".join(bytes([len(label)]) + label.encode() for label in (*reversed(address.split(".")), "in-addr", "arpa"))
    return struct.pack("!HHHHHH", query_id, 0x0000, 1, 0, 0, 0) + name + b"\x00" + struct.pack("!HH", _PTR, _IN)


def _name(packet: bytes, offset: int) -> tuple[str, int]:
    """A domain name of the packet, compression followed; returns it and the offset after it."""
    labels: list[str] = []
    after = -1
    jumps = 0
    while True:
        if offset >= len(packet):
            raise ValueError("truncated name")
        length = packet[offset]
        if length & 0xC0 == 0xC0:
            if offset + 1 >= len(packet) or jumps >= 16:
                raise ValueError("bad pointer")
            if after < 0:
                after = offset + 2
            offset = ((length & 0x3F) << 8) | packet[offset + 1]
            jumps += 1
            continue
        if length & 0xC0:
            raise ValueError("bad label")
        offset += 1
        if not length:
            break
        if offset + length > len(packet) or len(labels) >= 127:
            raise ValueError("truncated label")
        labels.append(packet[offset:offset + length].decode("ascii", "replace"))
        offset += length
    return ".".join(labels), after if after >= 0 else offset


def answer(packet: bytes, query_id: int) -> str | None:
    """The name a reply gives for the question asked, or None when it gives none or cannot be read."""
    try:
        reply_id, flags, questions, answers, _, _ = struct.unpack("!HHHHHH", packet[:12])
        if reply_id != query_id or not flags & 0x8000 or flags & 0x000F or not answers:
            return None
        offset = 12
        for _ in range(questions):
            _, offset = _name(packet, offset)
            offset += 4
        for _ in range(min(answers, 8)):
            _, offset = _name(packet, offset)
            kind, klass, _, length = struct.unpack("!HHIH", packet[offset:offset + 10])
            offset += 10
            if kind == _PTR and klass == _IN:
                return _name(packet, offset)[0]
            offset += length
    except (ValueError, struct.error):
        return None
    return None


def usable_name(name: str | None, address: str) -> str | None:
    """The host part of a reverse name, unless it says nothing: the address rewritten, a MAC address, a placeholder."""
    if not name:
        return None
    host = name.rstrip(".").split(".", 1)[0]
    if not _LABEL.fullmatch(host) or host.lower() in _EMPTY_NAMES or named_by_mac(host) or named_by_mac(host.replace("-", ":")):
        return None
    octets = address.split(".")
    numbers = re.findall(r"\d+", name.rstrip("."))
    # `192-0-2-41`, `ip-192-0-2-41`, `41.2.0.192.in-addr.arpa`, `host41`: the address, or its last part, rewritten.
    for start in range(len(numbers) - 3):
        if numbers[start:start + 4] in (octets, octets[::-1]):
            return None
    if re.fullmatch(r"[A-Za-z]*[-_]?" + re.escape(octets[-1]), host) and host.lower().rstrip("0123456789-_") in _EMPTY_NAMES | {"ip", "pc", ""}:
        return None
    return host


class _Question(asyncio.DatagramProtocol):
    def __init__(self, resolver: str, query_id: int) -> None:
        self.resolver, self.query_id = resolver, query_id
        self.reply: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()

    def datagram_received(self, data: bytes, addr: Any) -> None:
        # Only the server asked, answering the question asked, is listened to.
        if addr[0] == self.resolver and addr[1] == DNS_PORT and len(data) >= 12 and not self.reply.done() \
                and struct.unpack("!H", data[:2])[0] == self.query_id:
            self.reply.set_result(data)

    def error_received(self, exc: Exception) -> None:
        if not self.reply.done():
            self.reply.set_exception(OSError("refused"))


async def reverse_name(resolver: str, address: str) -> tuple[str | None, bool]:
    """Ask one server for the name of one address. Returns the usable name and whether the server answered."""
    query_id = secrets.randbelow(0x10000)
    transport = None
    try:
        transport, protocol = await asyncio.get_running_loop().create_datagram_endpoint(
            lambda: _Question(resolver, query_id), remote_addr=(resolver, DNS_PORT))
        transport.sendto(question(address, query_id))
        async with asyncio.timeout(TIMEOUT_SECONDS):
            packet = await protocol.reply
    except (OSError, TimeoutError):
        return None, False
    finally:
        if transport is not None:
            transport.close()
    return usable_name(answer(packet, query_id), address), True


async def reverse_names(resolver: str, addresses: Sequence[tuple[str, str]]) -> tuple[dict[str, str | None], int]:
    """Ask for each (key, address) in turn. Returns what each asked key obtained, and how many questions were sent.

    A server that leaves several questions in a row unanswered is left alone: the keys not
    asked are absent from the result and wait for the next reading.
    """
    found: dict[str, str | None] = {}
    silent = 0
    for key, address in addresses[:MAX_PER_READING]:
        name, answered = await reverse_name(resolver, address)
        found[key] = name
        silent = 0 if answered else silent + 1
        if silent >= MAX_SILENT:
            _LOGGER.debug("Reverse DNS stopped for this reading: unanswered=%d", silent)
            break
    return found, len(found)
