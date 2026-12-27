"""The direct connection, on a real port and with the real handshake: the key, the callers refused, and one session at a time."""

from __future__ import annotations

import asyncio
import contextlib
import json
import socket
import ssl
import unittest
from collections.abc import AsyncIterator, Mapping
from typing import Any
from unittest import mock

import aiohttp
from harness import until
from hnc_agent.core.clock import Clock
from hnc_agent.core.config import Direct
from hnc_agent.links import direct, link
from hnc_agent.links.direct import DirectLink, DirectServer
from hnc_agent.links.link import Identity, Order, Session

KEY, OTHER = bytes(range(32)), bytes(range(1, 33))
BASE = "ha_network_center/agent/02005e00aa01"


def caller(key: bytes | None) -> ssl.SSLContext:
    """What Network Center calls with; a certificate would never be accepted instead of the key."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.check_hostname = False
    if key is not None:
        context.set_psk_client_callback(lambda _hint: ("network-center", key))
    return context


class Talker:
    """A speaker that keeps what it is told, and says its name."""

    def __init__(self, name: str = "agent") -> None:
        self.name = name
        self.found: list[tuple[str, bytes]] = []
        self.told: list[str] = []
        self.sessions = 0
        self.error: Exception | None = None
        self.link: DirectLink | None = None

    async def prepare(self, session: Session) -> None:
        self.found, _cut = await session.read_kept([f"{BASE}/config", f"{BASE}/client/+/state"])

    async def announce(self, *, first: bool) -> None:
        assert first and self.link is not None
        self.sessions += 1
        assert await self.link.publish(f"{BASE}/{self.name}", "{}")

    def orders(self) -> Mapping[str, Order]:
        async def answer(payload: str) -> None:
            if self.error:
                raise self.error
            self.told.append(payload)

        return {f"{BASE}/{self.name}/set": answer}

    def answering(self) -> None:
        """Nothing to add."""


class DirectCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        with socket.create_server(("127.0.0.1", 0)) as free:
            self.port = free.getsockname()[1]
        self.now = 1000.0
        self.server = DirectServer(Direct(self.port, KEY), Clock(lambda: self.now, lambda: self.now))
        self.running = [asyncio.create_task(self.server.run())]
        self.addAsyncCleanup(self.end)
        await until(lambda: self.server.listening, "the port")
        self.client = aiohttp.ClientSession()
        self.addAsyncCleanup(self.client.close)

    async def end(self) -> None:
        for task in reversed(self.running):
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    def speak(self, talker: Talker) -> DirectLink:
        """Give a speaker a link of its own, and let it run."""
        talker.link = self.server.new_link()
        talker.link.introduce(Identity("agent", f"{BASE}/{talker.name}/status"))
        self.running.append(asyncio.create_task(talker.link.run(talker)))
        return talker.link

    @contextlib.asynccontextmanager
    async def call(self, key: bytes | None = KEY, kept: Any = None) -> AsyncIterator[aiohttp.ClientWebSocketResponse]:
        """Call the agent as Network Center does."""
        async with self.client.ws_connect(f"wss://127.0.0.1:{self.port}/", ssl=caller(key), timeout=aiohttp.ClientWSTimeout(ws_close=2)) as opened:
            await opened.send_str("kept\n" + json.dumps(kept or {}))
            yield opened

    async def heard(self, opened: aiohttp.ClientWebSocketResponse) -> tuple[str, str]:
        topic, _, payload = (await opened.receive_str(timeout=2)).partition("\n")
        return topic.removeprefix(f"{BASE}/"), payload


class Sessions(DirectCase):
    async def test_a_session_gives_back_what_was_kept_and_carries_both_ways(self) -> None:
        talker = Talker()
        held = self.speak(talker)
        self.assertFalse(held.connected)
        self.assertFalse(await held.publish("x", "y"), "nobody is there to hear")
        kept = {f"{BASE}/config": "{}", f"{BASE}/client/02005e000011/state": "home", f"{BASE}/info": "left out", f"{BASE}/other": 3}
        async with self.call(kept=kept) as opened:
            self.assertEqual([await self.heard(opened) for _ in range(2)], [("agent", "{}"), ("agent/status", "online")])
            self.assertEqual(talker.found, [(f"{BASE}/config", b"{}"), (f"{BASE}/client/02005e000011/state", b"home")])
            self.assertTrue(held.connected and held.encrypted)
            self.assertEqual((held.published, held.reachable(1)), (1, True))
            await opened.send_str(f"{BASE}/agent/set\none\ntwo")
            await opened.send_str(f"{BASE}/nobody/set\nlost")
            await until(lambda: talker.told == ["one\ntwo"], "the order")
        await until(lambda: not held.connected, "the end of the session")
        async with self.call() as opened:
            self.assertEqual(await self.heard(opened), ("agent", "{}"), "everything is said again to whoever comes back")

    async def test_the_agent_and_its_listener_share_the_session(self) -> None:
        agent, listener = Talker(), Talker("listener")
        self.speak(agent)
        async with self.call() as opened:
            await self.heard(opened), await self.heard(opened)
            self.speak(listener)
            self.assertEqual([await self.heard(opened) for _ in range(2)], [("listener", "{}"), ("listener/status", "online")])
            self.running.pop().cancel()
            self.assertEqual(await self.heard(opened), ("listener/status", "offline"), "one that is turned off says so while the agent goes on")
            await opened.send_str(f"{BASE}/agent/set\nstill")
            await until(lambda: agent.told == ["still"], "the order")

    async def test_one_session_at_a_time(self) -> None:
        self.speak(Talker())
        async with self.call() as opened:
            await self.heard(opened)
            with self.assertRaises(aiohttp.WSServerHandshakeError) as refused:
                async with self.call():
                    pass
            self.assertEqual(refused.exception.status, 409)

    async def test_an_error_of_the_speaker_ends_the_session_and_not_the_agent(self) -> None:
        talker = Talker()
        talker.error = ValueError("private")
        self.speak(talker)
        with self.assertLogs("hnc_agent", "ERROR") as logs:
            async with self.call() as opened:
                await self.heard(opened), await self.heard(opened)
                await opened.send_str(f"{BASE}/agent/set\nx")
                self.assertEqual((await opened.receive(timeout=2)).type, aiohttp.WSMsgType.CLOSE)
        self.assertIn("ValueError", logs.output[0])
        self.assertNotIn("private", "".join(logs.output))
        talker.error = None
        async with self.call() as opened:
            self.assertEqual(await self.heard(opened), ("agent", "{}"))

    async def test_a_caller_that_does_not_open_as_it_should_is_refused(self) -> None:
        self.speak(talker := Talker())
        for first in ("kept\n[", "kept\n[]", "hello", "kept\n" + "[" * 100_000):
            async with self.client.ws_connect(f"wss://127.0.0.1:{self.port}/", ssl=caller(KEY)) as opened:
                await opened.send_str(first)
                self.assertEqual((await opened.receive(timeout=2)).type, aiohttp.WSMsgType.CLOSE)
        self.assertEqual(talker.sessions, 0)
        with mock.patch.object(direct, "OPENING", 0.05):
            async with self.client.ws_connect(f"wss://127.0.0.1:{self.port}/", ssl=caller(KEY)) as opened:
                self.assertEqual((await opened.receive(timeout=2)).type, aiohttp.WSMsgType.CLOSE, "nor one that says nothing")

    async def test_more_orders_than_can_be_answered_end_the_session(self) -> None:
        self.speak(Talker())
        with mock.patch.object(DirectLink, "take", side_effect=asyncio.QueueFull):
            async with self.call() as opened:
                await self.heard(opened), await self.heard(opened)
                await opened.send_str("x\ny")
                self.assertEqual((await opened.receive(timeout=2)).type, aiohttp.WSMsgType.CLOSE)

    async def test_the_agent_stops_with_a_session_open(self) -> None:
        self.speak(Talker())
        async with self.call() as opened:
            await self.heard(opened), await self.heard(opened)
            self.running[0].cancel()
            closed = await opened.receive(timeout=3)
            self.assertEqual((closed.type, closed.data), (aiohttp.WSMsgType.CLOSE, aiohttp.WSCloseCode.GOING_AWAY))


class Refusals(DirectCase):
    async def refused(self, key: bytes | None) -> None:
        with self.assertRaises((aiohttp.ClientConnectorError, aiohttp.ServerDisconnectedError, aiohttp.ClientOSError)):
            async with self.call(key):
                pass

    async def test_without_the_key_nothing_is_answered(self) -> None:
        with self.assertLogs("hnc_agent", "WARNING") as logs:
            for key in (OTHER, None, KEY[:16]):
                await self.refused(key)
                await until(lambda: not self.server._greeted and bool(self.server._refused), "the refusal")
                self.now += 100
            reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
            writer.write(b"GET / HTTP/1.1\r\nHost: agent\r\n\r\n")
            with contextlib.suppress(ConnectionError):
                self.assertNotIn(b"HTTP", await reader.read(), "in clear, not a word of a page")
            writer.close()
        self.assertEqual(len(logs.output), 1, "told once in a row")
        self.assertNotIn("127.0.0.1", "".join(logs.output))

    async def test_a_caller_that_failed_waits_longer_each_time(self) -> None:
        waits = []
        for _ in range(8):
            before = self.server._refused.get("127.0.0.1", (0, 0.0))[0]
            await self.refused(OTHER)
            await until(lambda count=before: self.server._refused.get("127.0.0.1", (0, 0.0))[0] == count + 1, "the refusal")
            waits.append(self.server._refused["127.0.0.1"][1] - self.now)
            self.now += waits[-1]
        self.assertEqual(waits, [1, 2, 4, 8, 10, 10, 10, 10])
        # The next one is not turned away: it waits, then is judged like any other.
        self.now -= 0.2
        began = asyncio.get_running_loop().time()
        async with self.call():
            await until(lambda: not self.server._refused, "the key")
        self.assertGreater(asyncio.get_running_loop().time() - began, 0.15)

    async def test_a_caller_that_leaves_proves_nothing(self) -> None:
        for _ in range(2):
            _reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
            writer.close()
            await until(lambda: not self.server._greeted, "the end of the call")
        self.assertEqual(self.server._refused, {})

    def test_only_what_the_internet_cannot_reach_is_answered(self) -> None:
        for address, answered in (("192.168.7.9", True), ("10.0.0.4", True), ("172.20.1.1", True), ("100.101.102.103", True), ("127.0.0.1", True),
                                  ("8.8.8.8", False), ("172.32.0.1", False), ("169.254.1.1", False), ("0.0.0.0", False), ("::1", False)):  # noqa: S104
            self.assertEqual(self.server._welcome(address), answered, address)
        self.server._greeted.update({"192.168.7.9": direct.GREETED_EACH})
        self.assertFalse(self.server._welcome("192.168.7.9"), "a few prove themselves at a time")
        self.assertTrue(self.server._welcome("192.168.7.10"))
        self.server._greeted.update({f"192.168.7.{index}": 1 for index in range(20, 20 + direct.GREETED)})
        self.assertFalse(self.server._welcome("192.168.7.10"), "from whatever address")

    async def test_a_caller_that_comes_while_as_many_as_may_be_prove_themselves_waits_and_is_not_dropped(self) -> None:
        """Dropped, it read the drop as its key being refused, although the agent had not looked at it."""
        # One caller short of as many as may be, then the one that fills the last place: it is taken, and only then
        # does the agent see that it has no room left (the bench fills the places itself, without their handshakes).
        self.server._greeted.update({f"192.168.7.{index}": 1 for index in range(direct.GREETED)})
        _reader, last = await asyncio.open_connection("127.0.0.1", self.port)
        last.close()
        await asyncio.sleep(0.05)
        talker = Talker("agent")
        self.speak(talker)
        opened: list[str] = []

        async def call() -> None:
            async with self.call() as session:
                opened.append("open")
                await session.close()

        calling = asyncio.create_task(call())
        await asyncio.sleep(0.2)
        self.assertEqual((opened, calling.done(), self.server._refused), ([], False, {}), "it waits: nothing was answered, nothing refused")
        # One of the others is done: there is room, and the caller that waited is taken with its key.
        self.server._greeted.clear()
        self.server._room.set()
        await asyncio.wait_for(calling, 3)
        self.assertEqual(opened, ["open"])
        await until(lambda: not self.server._greeted, "the end of the call")

    async def test_the_callers_kept_in_mind_are_bounded(self) -> None:
        self.server._refused = {f"192.168.7.{index}": (1, 0.0) for index in range(direct.CALLERS)}
        await self.refused(OTHER)
        await until(lambda: "127.0.0.1" in self.server._refused, "the refusal")
        self.assertEqual((len(self.server._refused), "192.168.7.0" in self.server._refused), (direct.CALLERS, False))

    async def test_a_port_that_is_taken_is_tried_again(self) -> None:
        with mock.patch.object(direct, "PORT_EVERY", 0.01), self.assertLogs("hnc_agent", "ERROR") as logs:
            second = DirectServer(Direct(self.port, KEY), Clock(lambda: 0.0, lambda: 0.0))
            self.running.append(asyncio.create_task(second.run()))
            await asyncio.sleep(0.1)
            self.assertFalse(second.new_link().reachable(1e9))
            self.running.pop(0).cancel()
            await until(lambda: second.listening, "the port")
        self.assertEqual(len(logs.output), 1)


class Topics(unittest.TestCase):
    def test_a_topic_is_matched_as_a_broker_does(self) -> None:
        for topic, wanted, found in (("a/b", "a/b", True), ("a/b", "a/+", True), ("a/b/c", "a/+", False), ("a/b/c", "a/#", True), ("a", "a/#", True),
                                     ("a/b/c", "a/+/c", True), ("a/b/c", "a/+/d", False), ("b/c", "a/#", False), ("a/b", "a/b/c", False)):
            self.assertEqual(link.matches(topic, [wanted]), found, (topic, wanted))
        self.assertFalse(link.matches("a", []))
        self.assertTrue(link.matches("a", ["b", "a"]))
