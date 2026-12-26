"""The arrivals: what a device says of itself when it asks for an address."""

from __future__ import annotations

import asyncio
import struct
from types import TracebackType
from typing import Any
from unittest import mock

from functions.bench import BOTH, NOWHERE, PHONE, PRINTER, Bench
from harness import until
from hnc_agent.functions import arrivals
from hnc_agent.functions.arrivals import Arrivals
from pyroute2.dhcp.dhcp4msg import dhcp4msg
from pyroute2.dhcp.messages import ReceivedDHCPMessage


def message(kind: int, mac: str = PHONE, *options: bytes, ciaddr: str = "0.0.0.0") -> bytes:
    """A DHCP message a client sends, as it stands on the wire."""
    head = struct.pack("!BBBBIHH4s4s4s4s16s192x4s", 1, 1, 6, 0, 7, 0, 0x8000, bytes(map(int, ciaddr.split("."))), bytes(4), bytes(4), bytes(4),
                       bytes.fromhex(mac.replace(":", "")), b"\x63\x82\x53\x63")
    return head + bytes((53, 1, kind)) + b"".join(options) + b"\xff"


def option(code: int, value: bytes) -> bytes:
    return bytes((code, len(value))) + value


def decoded(data: bytes) -> Any:
    """What the library gives of a message."""
    return ReceivedDHCPMessage(dhcp=dhcp4msg(buf=data).decode(), eth_src=PHONE, eth_dst="ff:ff:ff:ff:ff:ff", ip_src="0.0.0.0", ip_dst="255.255.255.255", sport=68, dport=67)


class Socket:
    """One interface where the test puts what devices send."""

    def __init__(self) -> None:
        self.waiting: asyncio.Queue[Any] = asyncio.Queue()
        self.open = False

    async def __aenter__(self) -> Socket:
        self.open = True
        return self

    async def __aexit__(self, kind: type[BaseException] | None, value: BaseException | None, trace: TracebackType | None) -> None:
        self.open = False

    async def get(self) -> Any:
        if isinstance(given := await self.waiting.get(), Exception):
            raise given
        return given


class TheArrivals(Bench):
    def setUp(self) -> None:
        super().setUp()
        patch = mock.patch.object(arrivals, "holds", lambda wanted: True)
        patch.start()
        self.addCleanup(patch.stop)
        self.sockets: dict[str, Socket] = {}
        self.arrivals = Arrivals(self.clock, self.changed, self.read_host, self.socket)

    def socket(self, interface: str) -> Socket:
        self.sockets[interface] = Socket()
        return self.sockets[interface]

    async def test_a_device_that_joins_is_seen_at_once(self) -> None:
        self.host = BOTH
        await self.working(self.arrivals)
        await until(lambda: set(self.sockets) == {"eth0", "eth1"} and all(item.open for item in self.sockets.values()), "a socket on each network")
        self.sockets["eth0"].waiting.put_nowait(decoded(message(1, PHONE, option(12, b"Demo phone"), option(60, b"android-dhcp-16"))))
        await self.finds(self.arrivals, bool, "the phone")
        self.assertEqual(self.devices(self.arrivals), [{"mac": PHONE, "hostname": "Demo phone", "vendor": "android-dhcp-16", "at": 1_700_001_000}])
        self.sockets["eth1"].waiting.put_nowait(decoded(message(3, PHONE, option(50, bytes((192, 168, 1, 11))))))
        self.sockets["eth1"].waiting.put_nowait(decoded(message(3, PRINTER, ciaddr="192.168.1.10")))
        found = await self.finds(self.arrivals, lambda devices: len(devices) == 2 and "ip" in devices[0], "the addresses")
        self.assertEqual([(item["ip"], item["mac"], item.get("hostname")) for item in found],
                         [("192.168.1.10", PRINTER, None), ("192.168.1.11", PHONE, "Demo phone")])
        self.assertEqual(self.arrivals.report(), {"count": 2})

    async def test_an_address_a_device_only_wishes_for_is_not_its_own(self) -> None:
        await self.working(self.arrivals)
        await until(lambda: "eth0" in self.sockets and self.sockets["eth0"].open, "the socket")
        hear, there = self.sockets["eth0"].waiting.put_nowait, lambda: [(item.get("ip"), item.get("hostname")) for item in self.devices(self.arrivals)]
        # Back from another network, a phone asks for the address it had there, then looks for one here.
        hear(decoded(message(3, PHONE, option(50, bytes((10, 20, 30, 40))), option(12, b"Demo phone"))))
        await until(lambda: there() == [(None, "Demo phone")], "the phone, without an address")
        hear(decoded(message(1, PHONE, option(50, bytes((192, 168, 1, 90))))))
        hear(decoded(message(3, PHONE, option(50, bytes((192, 168, 1, 11))))))
        await until(lambda: there() == [("192.168.1.11", "Demo phone")], "the address it took")
        # Given another one later, it holds that one alone.
        hear(decoded(message(3, PHONE, option(50, bytes((192, 168, 1, 12))))))
        await until(lambda: [ip for ip, _name in there()] == ["192.168.1.12"], "the new address alone")

    async def test_what_is_no_request_of_a_device_is_left_aside(self) -> None:
        await self.working(self.arrivals)
        await until(lambda: self.sockets, "the socket")
        line = self.sockets["eth0"].waiting
        for given in (decoded(message(7, PHONE)), decoded(message(1, "ff:ff:ff:ff:ff:ff")), ValueError(PHONE), KeyError("options"), object()):
            line.put_nowait(given)
        line.put_nowait(decoded(message(1, PRINTER)))
        found = await self.finds(self.arrivals, bool, "the device that follows")
        self.assertEqual([item["mac"] for item in found], [PRINTER])

    async def test_a_socket_that_only_gives_what_cannot_be_read_is_opened_again(self) -> None:
        run = await self.working(self.arrivals)
        await until(lambda: self.sockets, "the socket")
        for _ in range(arrivals.UNREADABLE_LIMIT):
            self.sockets["eth0"].waiting.put_nowait(ValueError("x"))
        await until(run.done, "the end of the function")
        self.assertIsInstance(run.exception(), ExceptionGroup)
        self.assertFalse(self.sockets["eth0"].open)

    async def test_it_takes_a_network_and_a_right(self) -> None:
        with mock.patch.object(arrivals, "holds", lambda wanted: False):
            await self.refused(self.arrivals, "no_rights")
        self.host = NOWHERE
        await self.refused(self.arrivals, "no_network")

    async def test_a_device_erased_leaves_nothing(self) -> None:
        await self.working(self.arrivals)
        await until(lambda: self.sockets, "the socket")
        self.sockets["eth0"].waiting.put_nowait(decoded(message(1, PRINTER)))
        await self.finds(self.arrivals, bool, "the printer")
        self.arrivals.forget(frozenset({PRINTER}))
        self.assertEqual(self.devices(self.arrivals), [])
