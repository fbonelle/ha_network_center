"""What the tests of the functions share: a clock they move, a host, and its neighbours."""

from __future__ import annotations

import asyncio
import dataclasses
import unittest
from collections.abc import Callable
from ipaddress import IPv4Address, IPv4Interface
from typing import Any
from unittest import mock

from harness import HOST, follows_contract, until
from hnc_agent.core import host as host_module
from hnc_agent.core.clock import Clock
from hnc_agent.core.function import Function, Unavailable
from hnc_agent.core.host import Host, Neighbour, Network

NOWHERE = Host("tun0", None, (), frozenset())
# Two networks at once: a home and its guest network.
BOTH = Host("eth0", HOST.uplink_mac, (*HOST.networks, Network("eth1", "02:00:5e:00:aa:02", IPv4Interface("10.0.0.5/29"), "10.0.0.1", None)), frozenset({"eth0", "eth1"}))
PRINTER, PHONE, BOX = "02:00:5e:00:00:10", "02:00:5e:00:00:11", "02:00:5e:00:bb:01"


class Bench(unittest.IsolatedAsyncioTestCase):
    """One function at work until the end of its test."""

    def setUp(self) -> None:
        self.time = [1000.0]
        self.clock = Clock(lambda: 1_700_000_000.0 + self.time[0], lambda: self.time[0])
        self.host = HOST
        self.neighbours: list[Neighbour] = []
        self.changes = 0

    def on_loopback(self) -> None:
        """The loopback stands for the network of the host: what is asked there is really asked."""
        self.host = dataclasses.replace(HOST, networks=(dataclasses.replace(HOST.networks[0], address=IPv4Interface("127.0.0.1/8")),))
        self.enterContext(mock.patch.object(host_module, "is_private", lambda address: IPv4Address(address).is_loopback))

    def changed(self) -> None:
        self.changes += 1

    async def read_host(self) -> Host:
        return self.host

    async def read_neighbours(self) -> list[Neighbour]:
        return list(self.neighbours)

    async def working(self, function: Function) -> asyncio.Task[None]:
        """Check a function and run it, once it says it is at work."""
        await function.check()
        started = asyncio.Event()
        run = asyncio.create_task(function.run(started.set))

        async def end() -> None:
            run.cancel()
            await asyncio.gather(run, return_exceptions=True)

        self.addAsyncCleanup(end)
        await until(lambda: started.is_set() or run.done(), "the function at work")
        if run.done():
            run.result()
        return run

    async def refused(self, function: Function, reason: str) -> None:
        with self.assertRaises(Unavailable) as caught:
            await function.check()
        self.assertEqual(caught.exception.reason, reason)

    def devices(self, function: Function) -> list[dict[str, Any]]:
        found = function.found()
        assert found is not None
        follows_contract(f"found/{function.key}", found)
        devices = found["devices"]
        assert isinstance(devices, list)
        return devices

    async def finds(self, function: Function, condition: Callable[[list[dict[str, Any]]], Any], what: str) -> list[dict[str, Any]]:
        await until(lambda: condition(self.devices(function)), what)
        return self.devices(function)
