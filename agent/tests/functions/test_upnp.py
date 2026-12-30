"""UPnP: the devices that announce themselves, and the page each one names, served here by a real server."""

from __future__ import annotations

import asyncio
import itertools
from types import SimpleNamespace
from typing import Any
from unittest import mock

from aiohttp import web
from async_upnp_client.const import SsdpSource
from functions.bench import BOTH, BOX, NOWHERE, Bench
from harness import until
from hnc_agent.core.host import Neighbour
from hnc_agent.functions import upnp
from hnc_agent.functions.upnp import ROOT_DEVICES, Upnp

PAGE = """<?xml version="1.0"?><root xmlns="urn:schemas-upnp-org:device-1-0"><device>
<deviceType>urn:schemas-upnp-org:device:InternetGatewayDevice:1</deviceType><friendlyName> Demo box </friendlyName>
<manufacturer>Acme</manufacturer><modelName>Box 7</modelName></device></root>"""


class Listener:
    """A listener of announcements the test speaks through."""

    all: list[Listener] = []

    def __init__(self, callback: Any, source: tuple[str, int], search_target: str) -> None:
        self.tell, self.source, self.wanted = callback, source, search_target
        self.searches = 0
        self.open: bool | None = None
        Listener.all.append(self)

    async def async_start(self) -> None:
        self.open = True

    async def async_stop(self) -> None:
        self.open = False

    async def async_search(self) -> None:
        self.searches += 1

    def announce(self, location: Any, sender: Any = "127.0.0.1", source: SsdpSource = SsdpSource.SEARCH_ALIVE) -> None:
        self.tell(SimpleNamespace(location=location, combined_headers=lambda kind: {"_host": sender}), ROOT_DEVICES, source)


class Announced(Bench):
    async def asyncSetUp(self) -> None:
        self.on_loopback()
        self.page, self.status, self.read = PAGE, 200, 0
        self.pages: dict[str, str] = {}
        Listener.all = []

        async def answer(request: web.Request) -> web.Response:
            self.read += 1
            return web.Response(text=self.pages.get(request.match_info["page"], self.page), status=self.status, headers={"Location": "/other"} if self.status == 302 else {})

        served = web.Application()
        served.router.add_get("/{page}", answer)
        runner = web.AppRunner(served)
        await runner.setup()
        self.addAsyncCleanup(runner.cleanup)
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        self.port = runner.addresses[0][1]
        for patch in (mock.patch.object(upnp, "SsdpListener", Listener), mock.patch.object(upnp, "ASKED_AGAIN_AFTER", 0.01)):
            patch.start()
            self.addCleanup(patch.stop)
        self.upnp = Upnp(self.clock, self.changed, self.read_host, self.read_neighbours)

    def url(self, page: str = "root.xml") -> str:
        return f"http://127.0.0.1:{self.port}/{page}"

    async def test_a_device_is_told_with_what_its_page_declares(self) -> None:
        self.neighbours = [Neighbour(BOX, "127.0.0.1", 1.0)]
        run = await self.working(self.upnp)
        listener = Listener.all[0]
        self.assertEqual((listener.source, listener.wanted), (("127.0.0.1", 0), ROOT_DEVICES))
        await until(lambda: listener.searches == 2, "the question of the day, sent twice")
        listener.announce(self.url())
        found = await self.finds(self.upnp, lambda devices: devices and "mac" in devices[0], "the box")
        self.assertEqual(found, [{"ip": "127.0.0.1", "mac": BOX, "type": "InternetGatewayDevice", "manufacturer": "Acme", "model": "Box 7",
                                  "name": "Demo box", "at": 1_700_001_000}])
        listener.announce(self.url())
        await asyncio.sleep(0.02)
        self.assertEqual(self.read, 1, "its page is read once a day")
        self.time[0] += 86401
        listener.announce(self.url())
        await until(lambda: self.read == 2, "the page of the next day")
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)
        self.assertIs(listener.open, False)

    async def test_the_same_page_speaks_for_a_box_whatever_the_order(self) -> None:
        def page(kind: str, model: str) -> str:
            return PAGE.replace("InternetGatewayDevice", kind).replace("Demo box", kind).replace("<modelName>Box 7</modelName>", model and f"<modelName>{model}</modelName>")

        self.pages = {"b.xml": page("MediaServer", "Demo media"), "c.xml": page("InternetGatewayDevice", "Box 7"),
                      "a.xml": page("WFADevice", "Wi-Fi Protected Setup Router"), "d.xml": page("Basic", "")}

        async def read(function: Upnp, listener: Listener, name: str) -> dict[str, Any]:
            def heard() -> object:
                known = function._finds._devices.get("127.0.0.1")
                return known and known.voices.get(self.url(name))

            # A page read again is there already: what it says now is awaited, not what it said the time before.
            before, former = self.read, heard()
            listener.announce(self.url(name))
            await until(lambda: self.read == before + 1 and heard() not in (None, former), "the page")
            return {key: value for key, value in self.devices(function)[0].items() if key not in ("ip", "at")}

        box = {"type": "InternetGatewayDevice", "manufacturer": "Acme", "model": "Box 7", "name": "InternetGatewayDevice"}
        for order in itertools.permutations(self.pages):
            function = Upnp(self.clock, self.changed, self.read_host, self.read_neighbours)
            run = await self.working(function)
            said = [await read(function, Listener.all[-1], name) for name in order]
            self.assertEqual(said[-1], box, order)
            self.assertNotIn("Wi-Fi Protected Setup Router", [item.get("model") for item in said])
            run.cancel()
            await asyncio.gather(run, return_exceptions=True)
        # A page the box no longer names is given up, and what it said goes with it.
        await self.working(function)
        self.time[0] += 3 * 86400
        self.assertEqual(await read(function, Listener.all[-1], "a.xml"), {"manufacturer": "Acme"})
        for index in range(2 * upnp.PAGES_LIMIT):
            function._whole("127.0.0.1", f"{index}.xml", {"type": "Basic"})
        self.assertEqual(len(function._finds._devices["127.0.0.1"].voices), upnp.PAGES_LIMIT)
        # Another device takes the address: the pages of the former one say nothing of it.
        self.neighbours = [Neighbour(BOX, "127.0.0.1", 1.0)]
        await read(function, Listener.all[-1], "c.xml")
        self.assertEqual(self.devices(function)[0]["model"], "Box 7")
        self.neighbours = [Neighbour("02:00:5e:00:aa:77", "127.0.0.1", 1.0)]
        said = await read(function, Listener.all[-1], "b.xml")
        self.assertEqual((said["mac"], said["model"], said["type"]), ("02:00:5e:00:aa:77", "Demo media", "MediaServer"))
        function.leave(())
        self.assertEqual(self.devices(function), [])

    async def test_nobody_heard_is_told_once_it_has_asked(self) -> None:
        with mock.patch.object(upnp, "ASKED_AGAIN_AFTER", 0.05):
            await self.working(self.upnp)
            self.assertEqual(self.upnp.report(), {"every": 86400, "count": 0}, "it is still asking")
            await until(lambda: "at" in self.upnp.report(), "the end of the questions")
        self.assertEqual(self.upnp.report()["count"], 0)

    async def test_a_page_that_is_not_the_one_of_the_device_is_never_read(self) -> None:
        await self.working(self.upnp)
        tell = Listener.all[0].announce
        with mock.patch.object(upnp, "_description") as read:
            for location in (f"http://192.0.2.9:{self.port}/root.xml", f"https://127.0.0.1:{self.port}/root.xml", f"http://user@127.0.0.1:{self.port}/root.xml",
                             "http://demo.example/root.xml", "file:///etc/passwd", "http://127.0.0.1:99999/", "http://[", None):
                tell(location)
            tell(self.url(), sender="8.8.8.8")
            tell(self.url(), sender=None)
            tell(self.url(), source=SsdpSource.ADVERTISEMENT_BYEBYE)
            await asyncio.sleep(0.02)
            read.assert_not_called()
        self.assertEqual([sorted(item) for item in self.devices(self.upnp)], [["at", "ip"]], "the device itself was seen")

    async def test_a_page_that_says_nothing_leaves_the_others(self) -> None:
        await self.working(self.upnp)
        bomb = '<!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;">]><root><device><modelName>&b;</modelName></device></root>'
        tell = Listener.all[0].announce
        with self.assertLogs("hnc_agent", "DEBUG") as logs:
            for index, (status, page) in enumerate(((404, PAGE), (302, PAGE), (200, "<root>"), (200, "<root/>"), (200, bomb), (200, PAGE + " " * upnp.DESCRIPTION_LIMIT))):
                self.status, self.page = status, page
                tell(self.url(f"{index}.xml"))
                await until(lambda index=index: self.read == index + 1, "the page")  # type: ignore[misc]
                await until(lambda index=index: len(logs.output) == index + 1, "its refusal")  # type: ignore[misc]
        self.assertNotIn("127.0.0.1", " ".join(logs.output))
        self.assertEqual([sorted(item) for item in self.devices(self.upnp)], [["at", "ip"]])
        self.status, self.page = 200, PAGE
        tell(self.url("good.xml"))
        await self.finds(self.upnp, lambda devices: "model" in devices[0], "the page that follows")

    async def test_the_pages_that_wait_are_bounded(self) -> None:
        with mock.patch.object(upnp.asyncio, "TaskGroup") as group:
            group.return_value.__aenter__ = mock.AsyncMock(return_value=mock.Mock(create_task=lambda task: task.close()))
            group.return_value.__aexit__ = mock.AsyncMock()
            await self.upnp.check()
            for index in range(upnp.WAITING_LIMIT + 20):
                self.upnp._hear(SimpleNamespace(location=self.url(f"{index}.xml"), combined_headers=lambda kind: {"_host": "127.0.0.1"}),  # type: ignore[arg-type]
                                ROOT_DEVICES, SsdpSource.SEARCH_ALIVE)
        self.assertEqual(self.upnp._waiting.qsize(), upnp.WAITING_LIMIT)

    async def test_a_page_that_waits_is_not_read_on_the_next_network(self) -> None:
        await self.upnp.check()
        self.upnp._hear(SimpleNamespace(location=self.url("root.xml"), combined_headers=lambda kind: {"_host": "127.0.0.1"}),  # type: ignore[arg-type]
                        ROOT_DEVICES, SsdpSource.SEARCH_ALIVE)
        self.assertEqual((len(self.devices(self.upnp)), self.upnp._waiting.qsize()), (1, 1))
        self.upnp.leave(())
        self.assertEqual((self.devices(self.upnp), self.upnp._waiting.qsize(), self.upnp._read), ([], 0, {}))

    async def test_one_listener_for_each_network_and_a_reason_without_any(self) -> None:
        self.host = BOTH
        await self.working(self.upnp)
        self.assertEqual([listener.source[0] for listener in Listener.all], ["10.0.0.5", "192.168.1.5"])
        self.host = NOWHERE
        await self.refused(self.upnp, "no_network")

    async def test_a_listener_that_cannot_open_leaves_none_behind(self) -> None:
        self.host = BOTH
        failing = mock.AsyncMock(side_effect=OSError(98, "in use"))
        with mock.patch.object(Listener, "async_start", failing), self.assertRaises(OSError):
            await self.working(self.upnp)
        self.assertEqual([listener.open for listener in Listener.all], [False, None])

    async def test_a_device_erased_is_heard_again(self) -> None:
        self.neighbours = [Neighbour(BOX, "127.0.0.1", 1.0)]
        await self.working(self.upnp)
        Listener.all[0].announce(self.url())
        await self.finds(self.upnp, lambda devices: devices and "mac" in devices[0], "the box")
        self.upnp.forget(frozenset({BOX}))
        self.assertEqual(self.devices(self.upnp), [])
