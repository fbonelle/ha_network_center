"""The name of an address, asked as DNS asks it (dnspython): of the name server of the network, or of the device itself.

- **Reverse DNS** asks a name server for what it knows itself (its leases, its local names):
  recursion is not asked for, so a private address never leaves the network through it.
- **mDNS** asks a device, at its address on port 5353, for the name of its own address. The
  question leaves from a port other than 5353, which makes the responder answer the asker
  directly, as an ordinary DNS reply (RFC 6762, §6.7), instead of announcing it to the network.

Only the server or the device asked, answering the question asked, is listened to.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

import dns.asyncbackend
import dns.asyncquery
import dns.exception
import dns.message
import dns.rcode
import dns.rdata
import dns.rdatatype
import dns.reversename

from . import asking
from .names import usable_name

_LOGGER = logging.getLogger(__name__)
DNS_PORT, MDNS_PORT = 53, 5353
# Unanswered questions in a row after which a name server is left alone until the next reading.
MAX_SILENT = 3
# Taken when the module loads, which reads files, rather than at the first question, while the event loop waits:
# the way dnspython speaks, and how it reads each type of record an answer may hold.
_BACKEND = dns.asyncbackend.get_backend("asyncio")
dns.rdata.load_all_types()


async def _ask(server: str, port: int, address: str) -> tuple[str | None, bool]:
    """One PTR question about ``address``, asked of ``server`` without recursion: the usable name, and whether it answered."""
    question = dns.message.make_query(dns.reversename.from_address(address), dns.rdatatype.PTR, flags=0)
    try:
        reply = await dns.asyncquery.udp(question, server, asking.TIMEOUT_SECONDS, port, ignore_unexpected=True, ignore_errors=True, backend=_BACKEND)
    except (dns.exception.DNSException, OSError):
        return None, False
    if reply.rcode() != dns.rcode.NOERROR:
        return None, True
    for records in reply.answer:
        if records.rdtype == dns.rdatatype.PTR:
            return usable_name(str(records[0].target), address), True
    return None, True


async def reverse_name(resolver: str, address: str) -> tuple[str | None, bool]:
    """Ask a name server the name of an address. Returns the usable name and whether the server answered."""
    return await _ask(resolver, DNS_PORT, address)


async def mdns_name(address: str) -> tuple[str | None, bool]:
    """Ask a device the mDNS name of its own address. Returns the usable name and whether it answered."""
    return await _ask(address, MDNS_PORT, address)


async def reverse_names(resolver: str, addresses: Sequence[tuple[str, str]]) -> tuple[dict[str, str | None], int]:
    """Ask for each (key, address) in turn. Returns what each asked key obtained, and how many questions were sent.

    A server that leaves several questions in a row unanswered is left alone: the keys not
    asked are absent from the result and wait for the next reading.
    """
    found: dict[str, str | None] = {}
    silent = 0
    for key, address in addresses[:asking.MAX_PER_READING]:
        name, answered = await reverse_name(resolver, address)
        found[key] = name
        silent = 0 if answered else silent + 1
        if silent >= MAX_SILENT:
            _LOGGER.debug("Reverse DNS stopped for this reading: unanswered=%d", silent)
            break
    return found, len(found)
