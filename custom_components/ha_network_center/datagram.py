"""One UDP question and its answer: the exchange the name probes and the reverse DNS probe share.

The question leaves from a port the system chooses and only a datagram from the address and
port asked, which the caller's test accepts (most often: carrying the question's identifier),
is taken as the answer. Anything else that reaches the port is ignored.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any


class _Exchange(asyncio.DatagramProtocol):
    """One question to one address and port: only a reply from there, accepted by ``accept``, is kept."""

    def __init__(self, address: str, port: int, accept: Callable[[bytes], bool]) -> None:
        self.address, self.port, self.accept = address, port, accept
        self.reply: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()

    def datagram_received(self, data: bytes, addr: Any) -> None:
        if addr[0] == self.address and addr[1] == self.port and not self.reply.done() and self.accept(data):
            self.reply.set_result(data)

    def error_received(self, exc: Exception) -> None:
        # A refusal (an ICMP port unreachable) ends the wait at once.
        if not self.reply.done():
            self.reply.set_exception(OSError("refused"))


async def exchange(address: str, port: int, packet: bytes, accept: Callable[[bytes], bool], wait: float) -> bytes | None:
    """Send one datagram and wait at most ``wait`` seconds for the matching reply; None when none came."""
    transport = None
    try:
        transport, protocol = await asyncio.get_running_loop().create_datagram_endpoint(
            lambda: _Exchange(address, port, accept), remote_addr=(address, port))
        transport.sendto(packet)
        async with asyncio.timeout(wait):
            return await protocol.reply
    except (OSError, TimeoutError):
        return None
    finally:
        if transport is not None:
            transport.close()


def same_id(query_id: int) -> Callable[[bytes], bool]:
    """Accept a DNS-shaped reply (DNS, mDNS, NetBIOS name service) that carries the question's identifier."""
    return lambda data: len(data) >= 12 and int.from_bytes(data[:2], "big") == query_id
