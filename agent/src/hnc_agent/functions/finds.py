"""What a function found: devices by their address, each with when it was last seen, bounded and forgotten in time."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable, Iterable, Mapping
from ipaddress import IPv4Address, IPv4Network
from typing import Any, NamedTuple

from ..core.clock import Clock
from ..core.host import Neighbour
from ..probes.sweep import resolve_addresses

# Devices one function keeps, and how long one stays after it was last seen, in seconds.
DEVICES_LIMIT, KEPT_FOR = 512, 7 * 86400.0
# How often the times alone are told again: a device that says nothing new is no news.
TIMES_EVERY = 300.0
# How long the devices that answer one question are given to do so before their MAC addresses are looked
# for, and how long the kernel is given to resolve them: it asks three times, one second apart.
NAMED_AFTER, RESOLVED_AFTER = 2.0, 3.0
# The longest text a device may give, in characters: a name, a model, a service.
TEXT_LIMIT, SERVICES_LIMIT = 160, 24


def text(value: Any, limit: int = TEXT_LIMIT) -> str | None:
    """A text a device gave: on one line, bounded, without what cannot be printed; None when nothing is left."""
    if not isinstance(value, str):
        return None
    kept = " ".join("".join(char if char.isprintable() else " " for char in value[:4 * limit]).split())
    return kept[:limit] or None


def said(value: Any) -> str | None:
    """A text as a device gave it, or an empty one, which erases what was kept: what it announces now says so."""
    return "" if value == "" else text(value)


class _Found(NamedTuple):
    """A device: what was found of it, when it was last seen on the clock of the delays, and what each of its voices said, and when."""

    facts: dict[str, Any]
    seen: float
    voices: dict[str, tuple[Any, float]]


class Finds:
    """The devices a function found, by their IP address, or by their MAC address until they have one."""

    def __init__(self, clock: Clock, changed: Callable[[], None]) -> None:
        self._time = clock
        self._changed = changed
        self._devices: dict[str, _Found] = {}
        # What was last told, until a device says something new or the times are due, and when that was.
        self._told: list[dict[str, Any]] | None = None
        self._told_at = clock.now()
        # Set when a device is found whose MAC address is not known.
        self.unnamed = asyncio.Event()

    def __len__(self) -> int:
        return len(self._devices)

    def see(self, ip: str, facts: dict[str, Any], age: float = 0.0, *, mac: str | None = None) -> None:
        """A device was seen at ``ip``, ``age`` seconds ago; what it did not say this time is kept from before, an empty text erases it."""
        now = self._time.now()
        before = self._devices.pop(ip, None)
        former, voices = ({}, {}) if before is None else (before.facts, before.voices)
        if mac is not None and mac != ip and (unplaced := self._devices.pop(mac, None)) is not None:
            # Seen before it had an address, it has one now.
            former = {**former, **unplaced.facts}
        if mac is not None and former.get("mac") not in (None, mac):
            # Another device took the address: nothing of the former one is its own.
            former, voices = {}, {}
        while len(self._devices) >= DEVICES_LIMIT:
            # The device that has not been seen for the longest leaves first.
            del self._devices[min(self._devices, key=lambda item: self._devices[item].seen)]
        found = {**{key: value for key, value in former.items() if facts.get(key) != ""}, **({"mac": mac} if mac is not None else {}),
                 **{key: value for key, value in facts.items() if value}}
        self._devices[ip] = _Found(found, now - age, voices)
        if before is None and "mac" not in found:
            self.unnamed.set()
        if before is None or before.facts != found or now - self._told_at >= TIMES_EVERY:
            self.say()

    def hear(self, ip: str, said: Mapping[str, Any], kept_for: float, limit: int) -> dict[str, Any]:
        """All that the device at ``ip`` said in the last ``kept_for`` seconds, by voice, with what it says now.

        A box has a page for each service it offers, and several programs may announce one machine: the one heard last
        does not speak for the device. Beyond ``limit`` voices, the one silent for the longest leaves.
        """
        now, found = self._time.now(), self._devices.get(ip)
        if found is None:
            return dict(said)
        found.voices.update({voice: (what, now) for voice, what in said.items()})
        for voice in [voice for voice, (_what, at) in found.voices.items() if now - at > kept_for]:
            del found.voices[voice]
        while len(found.voices) > limit:
            del found.voices[min(found.voices, key=lambda voice: found.voices[voice][1])]
        return {voice: what for voice, (what, _at) in found.voices.items()}

    def say(self) -> None:
        """What was told is no longer what is known: it is told again, times included."""
        self._told = None
        self._changed()

    def known(self, ip: str) -> dict[str, Any] | None:
        """What was found of the device at ``ip``."""
        found = self._devices.get(ip)
        return None if found is None else found.facts

    def name_macs(self, neighbours: Iterable[Neighbour]) -> None:
        """Give each device the MAC address the kernel resolved for it."""
        for item in neighbours:
            if (found := self._devices.get(item.ip)) is not None and found.facts.get("mac") != item.mac:
                self.see(item.ip, {}, self._time.now() - found.seen, mac=item.mac)

    def only_at(self, held: str, mac: str) -> None:
        """A device that just took an address, or asks for one, holds no other: what was kept of it elsewhere goes."""
        for other in [other for other, found in self._devices.items() if other != held and found.facts.get("mac") == mac]:
            del self._devices[other]
            self.say()

    def without_mac(self, lately: float) -> list[str]:
        """The addresses seen in the last ``lately`` seconds whose MAC address nobody gave yet."""
        now = self._time.now()
        return sorted(ip for ip, found in self._devices.items() if "mac" not in found.facts and now - found.seen <= lately)

    def forget(self, macs: frozenset[str]) -> None:
        """Erase devices by their MAC address."""
        for ip in [ip for ip, found in self._devices.items() if found.facts.get("mac") in macs]:
            del self._devices[ip]
        self.say()

    def leave(self, kept: tuple[IPv4Network, ...]) -> None:
        """Erase the devices that stand on none of these networks, and those whose address is not known: nothing tells where they were."""
        for held in [held for held in self._devices if ":" in held or not any(IPv4Address(held) in network for network in kept)]:
            del self._devices[held]
        self.say()

    def devices(self) -> list[dict[str, Any]]:
        """Every device, as the contract writes it: its address, what was found, and when it was last seen."""
        now = self._time.now()
        if self._told is not None and now - self._told_at < TIMES_EVERY:
            return self._told
        for ip in [ip for ip, found in self._devices.items() if now - found.seen > KEPT_FOR]:
            del self._devices[ip]
        # A device seen before it had an address is held by its MAC address.
        self._told = [{**({} if ":" in ip else {"ip": ip}), **found.facts, "at": round(self._time.wall(found.seen))}
                      for ip, found in sorted(self._devices.items())]
        self._told_at = now
        return self._told


async def holders(addresses: Iterable[str], read_neighbours: Callable[[], Awaitable[list[Neighbour]]]) -> dict[str, str]:
    """The MAC address of the device that holds each of these addresses now; an address nobody answers at is left out.

    The kernel follows an address that changes hands: a device that takes one says so to the whole network
    (ARP), which replaces what the kernel held of it. An address the kernel holds nothing for gets one empty
    packet, as in a sweep, and the time the kernel needs to ask who is there.
    """
    wanted = sorted(set(addresses))
    if not wanted:
        return {}
    found = {item.ip: item.mac for item in await read_neighbours()}
    if unknown := [ip for ip in wanted if ip not in found]:
        await resolve_addresses(unknown)
        await asyncio.sleep(RESOLVED_AFTER)
        found = {item.ip: item.mac for item in await read_neighbours()}
    return {ip: found[ip] for ip in wanted if ip in found}


async def name_macs(finds: Finds, read_neighbours: Callable[[], Awaitable[list[Neighbour]]], lately: float) -> None:
    """Give each device the MAC address of its address: Network Center knows a device by it.

    A device that announces itself is seldom one the kernel has spoken with. One that was seen
    in the last ``lately`` seconds gets one empty packet, as in a sweep, so that the kernel resolves it.
    """
    if unknown := finds.without_mac(lately):
        finds.name_macs(await read_neighbours())
        if unknown := finds.without_mac(lately):
            await resolve_addresses(unknown)
            await asyncio.sleep(RESOLVED_AFTER)
    finds.name_macs(await read_neighbours())


async def keep_named(finds: Finds, read_neighbours: Callable[[], Awaitable[list[Neighbour]]], every: float) -> None:
    """Give the devices their MAC address, soon after one is first found, then every ``every`` seconds."""
    while True:
        finds.unnamed.clear()
        await name_macs(finds, read_neighbours, every)
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(every):
                await finds.unnamed.wait()
                await asyncio.sleep(NAMED_AFTER)
