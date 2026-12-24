"""Ask an equipment itself for its name and its hardware identity: mDNS, NetBIOS and SNMP.

These identification probes are the one way this integration questions equipment. Each is
off unless an administrator turns it on, and each only:

- asks a private IPv4 address (RFC 1918) already observed, on a network the Home Assistant
  host is directly attached to, for a configured or inventory device that is not ignored;
- asks it once a day at most, answered or not, and asks at most 50 devices per reading,
  four at a time, waiting 2 s for each answer;
- reads and never writes. SNMP sends one GET (version 2c, community ``public``); mDNS and
  NetBIOS send one name question.

A name obtained is only proposed. A manufacturer or a model fills the record's identity at
the lowest rank, above the vendor of the MAC prefix only.

- **mDNS** asks the device, at its address on port 5353, for the name of its own address
  (a reverse PTR question). The question leaves from a port other than 5353, which makes
  the responder answer the asker directly, as an ordinary DNS reply (RFC 6762, §6.7),
  instead of announcing it to the whole network.
- **NetBIOS** sends a node status request (RFC 1002, §4.2.17) and keeps the name the
  device registered for itself.
- **SNMP** reads the name, the description, and the manufacturer and model of the chassis
  (ENTITY-MIB) the device declares. The description is shown and never parsed into a model.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import struct
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from .datagram import exchange, same_id
from .reverse_dns import answer, question, usable_name

_LOGGER = logging.getLogger(__name__)
PROBES = ("mdns", "netbios", "snmp")
TIMEOUT_SECONDS = 2.0
# Devices asked in one reading at most, per probe; the others wait for the next reading.
MAX_PER_READING = 50
# Questions of one probe waiting for their answer at the same time.
CONCURRENCY = 4
MDNS_PORT = 5353
NETBIOS_PORT = 137
SNMP_PORT = 161
# A probe result is forgotten once the device has not been seen for this long.
FORGET_SECONDS = 30 * 86400
_NBSTAT = 0x21
_IN = 1
# The name "*" padded with NUL bytes to 16 characters, in NetBIOS first-level encoding.
_ANY_NAME = b"\x20" + b"CK" + b"AA" * 15 + b"\x00"
# The NetBIOS names a machine registers for itself: workstation (0x00), then file server (0x20).
_OWN_SUFFIXES = (0x00, 0x20)
_GROUP = 0x8000
# What SNMP reads: sysDescr, sysName, then the manufacturer and model of the first physical entity.
SYS_DESCR = "1.3.6.1.2.1.1.1.0"
SYS_NAME = "1.3.6.1.2.1.1.5.0"
ENT_MFG_NAME = "1.3.6.1.2.1.47.1.1.1.1.12.1"
ENT_MODEL_NAME = "1.3.6.1.2.1.47.1.1.1.1.13.1"
SNMP_OIDS = (SYS_DESCR, SYS_NAME, ENT_MFG_NAME, ENT_MODEL_NAME)
_SNMP_FIELDS = {SYS_DESCR: "description", SYS_NAME: "name", ENT_MFG_NAME: "manufacturer", ENT_MODEL_NAME: "model"}
# A manufacturer or model that says nothing about the device.
_EMPTY_VALUES = frozenset({"", "unknown", "n/a", "na", "none", "null", "not available", "default", "-", "0"})


async def mdns_name(address: str) -> tuple[str | None, bool]:
    """Ask a device the mDNS name of its own address. Returns the usable name and whether it answered."""
    query_id = secrets.randbelow(0x10000)
    packet = await exchange(address, MDNS_PORT, question(address, query_id), same_id(query_id), TIMEOUT_SECONDS)
    if packet is None:
        return None, False
    return usable_name(answer(packet, query_id), address), True


def nbstat_question(query_id: int) -> bytes:
    """A NetBIOS node status request for the name "*", which every NetBIOS node answers."""
    return struct.pack("!HHHHHH", query_id, 0x0000, 1, 0, 0, 0) + _ANY_NAME + struct.pack("!HH", _NBSTAT, _IN)


def nbstat_name(packet: bytes, query_id: int) -> str | None:
    """The name a node status reply gives the machine itself, or None when it gives none or cannot be read.

    Group names (a workgroup, a domain) are set aside: they name several machines.
    """
    try:
        reply_id, flags, questions, answers, _, _ = struct.unpack("!HHHHHH", packet[:12])
        if reply_id != query_id or not flags & 0x8000 or flags & 0x000F or not answers:
            return None
        offset = 12
        for _ in range(questions):
            offset = _skip_name(packet, offset) + 4
        offset = _skip_name(packet, offset)
        kind, klass, _, length = struct.unpack("!HHIH", packet[offset:offset + 10])
        offset += 10
        if kind != _NBSTAT or klass != _IN or offset + length > len(packet) or not length:
            return None
        count = packet[offset]
        entries = []
        for index in range(count):
            start = offset + 1 + index * 18
            if start + 18 > offset + length:
                break
            name = packet[start:start + 15].decode("ascii", "replace").rstrip(" \x00")
            suffix, name_flags = packet[start + 15], struct.unpack("!H", packet[start + 16:start + 18])[0]
            if not name_flags & _GROUP and suffix in _OWN_SUFFIXES:
                entries.append((_OWN_SUFFIXES.index(suffix), name))
    except (ValueError, IndexError, struct.error):
        return None
    return min(entries)[1] if entries else None


def _skip_name(packet: bytes, offset: int) -> int:
    """The offset after a name of the packet (labels, or a compression pointer)."""
    for _ in range(128):
        if offset >= len(packet):
            raise ValueError("truncated name")
        length = packet[offset]
        if length & 0xC0 == 0xC0:
            return offset + 2
        if length & 0xC0:
            raise ValueError("bad label")
        offset += 1 + length
        if not length:
            return offset
    raise ValueError("name too long")


async def netbios_name(address: str) -> tuple[str | None, bool]:
    """Ask a device the NetBIOS name it registered for itself. Returns the usable name and whether it answered."""
    query_id = secrets.randbelow(0x10000)
    packet = await exchange(address, NETBIOS_PORT, nbstat_question(query_id), same_id(query_id), TIMEOUT_SECONDS)
    if packet is None:
        return None, False
    return usable_name(nbstat_name(packet, query_id), address), True


def _text(value: Any) -> str | None:
    """A text value an agent returned, readable and bounded; None for an empty or placeholder value."""
    from pyasn1.type import univ

    from ..inventory.network_inventory import readable  # the inventory imports the topology, which imports this module

    # No such object or instance (a Null), or no value at all: the agent does not hold that variable.
    if not isinstance(value, univ.OctetString) or isinstance(value, univ.Null) or not value.isValue:
        return None
    text = readable(value.asOctets().decode("utf-8", "replace")).replace("\x00", "").strip()
    text = " ".join(text.split())
    return text[:160] if text.casefold() not in _EMPTY_VALUES else None


def snmp_values(binds: Sequence[tuple[Any, Any]]) -> dict[str, str]:
    """What the variables an agent returned say: name, description, manufacturer and model, each when present."""
    found: dict[str, str] = {}
    for oid, value in binds:
        field = _SNMP_FIELDS.get(str(oid))
        if field and (text := _text(value)):
            found[field] = text
    if "name" in found:
        # A system name is a host name, often qualified: its first label is kept, unless it says nothing.
        if name := usable_name(found["name"], "0.0.0.0"):
            found["name"] = name
        else:
            del found["name"]
    return found


class SnmpReader:
    """The SNMP engine, created once outside the event loop, and the GET of one device."""

    def __init__(self) -> None:
        self.engine: Any = None
        self.api: Any = None

    @staticmethod
    def _create() -> tuple[Any, Any]:
        # Importing the library, building its engine and loading its MIB modules read files from
        # disk: never in the event loop. pysnmp loads the modules lazily at its first request
        # otherwise, so they are loaded here, into the view the engine keeps in its cache, as
        # Home Assistant's own SNMP integration does.
        from pysnmp.hlapi.v3arch import asyncio as api
        from pysnmp.smi import view

        engine = api.SnmpEngine()
        controller = view.MibViewController(engine.message_dispatcher.mib_instrum_controller.get_mib_builder())
        engine.cache["mibViewController"] = controller
        controller.mibBuilder.load_modules()
        return engine, api

    async def ready(self, run_in_executor: Callable[[Callable[[], tuple[Any, Any]]], Any]) -> None:
        if self.engine is None:
            self.engine, self.api = await run_in_executor(self._create)

    async def identity(self, address: str) -> tuple[dict[str, str], bool]:
        """One GET of the identity variables. Returns what the device declares and whether it answered."""
        api = self.api
        try:
            target = await api.UdpTransportTarget.create((address, SNMP_PORT), timeout=TIMEOUT_SECONDS, retries=0)
            error, status, _, binds = await api.get_cmd(
                self.engine, api.CommunityData("public", mpModel=1), target, api.ContextData(),
                *(api.ObjectType(api.ObjectIdentity(oid)) for oid in SNMP_OIDS), lookupMib=False)
        except Exception as err:  # noqa: BLE001 - the library raises its own errors for an unreachable target
            _LOGGER.debug("SNMP question failed: error=%s", type(err).__name__)
            return {}, False
        if error:
            return {}, False
        if status:
            # An agent that refuses the whole request answered all the same: it holds no such variables.
            return {}, True
        return snmp_values([(oid, value) for oid, value in binds]), True

    def close(self) -> None:
        """Close the engine's transports, at unload."""
        if self.engine is not None:
            self.engine.close_dispatcher()
            self.engine = None


async def ask_all(targets: Sequence[tuple[str, str]], ask: Callable[[str], Any]) -> tuple[dict[str, Any], int]:
    """Ask each (key, address), four at a time and 50 at most. Returns what each asked key obtained and how many answered."""
    limit = asyncio.Semaphore(CONCURRENCY)
    found: dict[str, Any] = {}
    answered = 0

    async def one(key: str, address: str) -> None:
        nonlocal answered
        async with limit:
            value, replied = await ask(address)
        found[key] = value
        answered += replied

    await asyncio.gather(*(one(key, address) for key, address in targets[:MAX_PER_READING]))
    return found, answered


def proposed_name(results: Mapping[str, Mapping[str, Any]]) -> tuple[str, str] | None:
    """The name the probes propose and the probe that gave it: mDNS, then NetBIOS, then SNMP."""
    for probe in PROBES:
        if isinstance(result := results.get(probe), Mapping) and isinstance(name := result.get("name"), str) and name:
            return name, probe
    return None
