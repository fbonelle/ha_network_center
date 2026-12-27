"""The agents Network Center calls with a key: the real handshake against an agent that is not real, what is kept, and what is refused."""

from __future__ import annotations

import asyncio
import json
import logging
import socket
import ssl
from types import SimpleNamespace as Obj
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

import aiohttp
from aiohttp import web

from custom_components.ha_network_center.agents import direct_link, hub as hub_module
from custom_components.ha_network_center.agents.direct_link import DirectLink, Target, new_key, read_key, tls_context
from custom_components.ha_network_center.agents.direct_store import read_direct
from custom_components.ha_network_center.agents.messages import ROOT
from custom_components.ha_network_center.agents.settings import with_settings
from custom_components.ha_network_center.model.models import Node
from custom_components.ha_network_center.runtime import agent_watch
from custom_components.ha_network_center.runtime.agent_watch import AgentWatch
from custom_components.ha_network_center.sources.listeners import COMMAND_ROOT
from .bench import CARD, GARAGE, OFFICE, PHONE, FakeLink, info

KEY = new_key()


class FakeAgent:
    """What answers on the port of an agent: the handshake is real, what it says is given."""

    def __init__(self, port: int, key: str = KEY, agent_id: str = OFFICE) -> None:
        self.port, self.key, self.agent_id = port, key, agent_id
        self.busy = False
        self.kept: list[dict[str, str]] = []
        self.told: list[str] = []
        self.opened: list[web.WebSocketResponse] = []

    async def start(self) -> None:
        """Answer from now on."""
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_3
        context.num_tickets = 0
        secret = read_key(self.key)
        context.set_psk_server_callback(lambda _identity: secret, "agent")
        application = web.Application()
        application.router.add_get("/", self._hold)
        self.runner = web.AppRunner(application, shutdown_timeout=0.1)
        await self.runner.setup()
        await web.TCPSite(self.runner, "127.0.0.1", self.port, ssl_context=context).start()

    async def stop(self) -> None:
        """Answer no more."""
        for opened in self.opened:
            await opened.close()
        await self.runner.cleanup()

    async def say(self, what: str, payload: bytes | str) -> None:
        """One message of the agent."""
        await self.opened[-1].send_str(f"{ROOT}/{self.agent_id}/{what}\n{payload.decode() if isinstance(payload, bytes) else payload}")

    async def _hold(self, request: web.Request) -> web.StreamResponse:
        if self.busy:
            raise web.HTTPConflict
        opened = web.WebSocketResponse()
        await opened.prepare(request)
        self.kept.append(json.loads((await opened.receive_str()).removeprefix("kept\n")))
        self.opened.append(opened)
        await self.say("config", '{"functions":[],"followed":[]}')
        await self.say("info", info())
        await self.say("status", "online")
        async for message in opened:
            self.told.append(message.data)
        return opened


class DirectCase(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        loop = asyncio.get_running_loop()
        with socket.create_server(("127.0.0.1", 0)) as free:
            self.port = free.getsockname()[1]
        self.agent = FakeAgent(self.port)
        self.session = aiohttp.ClientSession()
        self.addAsyncCleanup(self.session.close)
        self.enterContext(patch.object(direct_link, "async_get_clientsession", return_value=self.session))
        self.enterContext(patch.object(direct_link, "WAIT_FIRST", 0.01))
        self.enterContext(patch.object(hub_module, "async_track_time_interval"))
        self.store = AsyncMock(async_load=AsyncMock(return_value=None), async_delay_save=MagicMock())
        self.enterContext(patch.object(agent_watch, "direct_store", return_value=self.store))
        self.hass = MagicMock()
        self.hass.async_create_background_task = self.hass.async_create_task = lambda work, _name: loop.create_task(work)
        self.told = MagicMock()
        self.watch = AgentWatch(self.hass, "test", lambda _rows: None, lambda: Obj(nodes={}), MagicMock(), lambda: ((), {}), self.told)
        self.broker = FakeLink()
        self.watch._mqtt = self.broker
        self.addAsyncCleanup(self.watch.close)

    async def begin(self, *, answering=True, options=None):
        if answering:
            await self.agent.start()
            self.addAsyncCleanup(self.agent.stop)
        await self.watch.start(options or {})

    def target(self, key=KEY, address="127.0.0.1"):
        return Target(address, self.port, key)

    async def until(self, met):
        async with asyncio.timeout(5):
            while not met():  # noqa: ASYNC110
                await asyncio.sleep(0.005)  # what is waited for is a state, which no event tells

    @property
    def row(self):
        return self.watch.rows()[0]


class Called(DirectCase):
    async def test_an_agent_is_kept_once_it_answered_with_its_key(self):
        await self.begin()
        self.assertIsNone(await self.watch.connect(self.target()))
        await self.until(lambda: self.watch.rows() and self.row["online"])
        self.assertEqual({key: self.row.get(key) for key in ("id", "name", "mode", "address", "port", "trouble")},
                         {"id": OFFICE, "name": "Office", "mode": "direct", "address": "127.0.0.1", "port": self.port, "trouble": None})
        kept = self.store.async_save.call_args.args[0]["agents"][OFFICE]
        self.assertEqual((kept["address"], kept["port"], kept["key"], sorted(kept["said"])), ("127.0.0.1", self.port, KEY, ["config", "info"]))
        await self.watch.apply(with_settings({}, OFFICE, functions=["sweep"]))
        await self.until(lambda: self.agent.told)
        self.assertEqual(self.agent.told, [f'{ROOT}/{OFFICE}/config/set\n{{"functions":["sweep"],"followed":[]}}'])

    async def test_what_is_kept_goes_back_to_an_agent_that_restarts(self):
        await self.begin()
        await self.watch.connect(self.target())
        await self.until(lambda: self.row["online"])
        self.assertEqual(self.agent.kept, [{}])
        await self.agent.say("config", '{"functions":["mdns"],"followed":[]}')
        await self.agent.say("found/mdns", '{"devices":[]}')
        await self.agent.say("other", "x")
        await self.agent.say("other", "")
        await self.until(lambda: "mdns" in self.watch.hub.agents[OFFICE].found)
        with self.assertLogs(hub_module.__name__, "INFO"):
            await self.agent.opened[-1].close()
            await self.until(lambda: len(self.agent.kept) == 2)
        self.assertEqual(self.agent.kept[1], {f"{ROOT}/{OFFICE}/config": '{"functions":["mdns"],"followed":[]}'})

    async def test_what_is_kept_of_an_agent_is_bounded_and_its_own(self):
        await self.begin()
        await self.watch.connect(self.target())
        await self.until(lambda: self.row["online"])
        (link,) = self.watch.hub.owners.values()
        before = dict(link.kept)
        for topic in ("ha_network_center/other", "homeassistant/sensor/x/config", f"{ROOT}/{OFFICE}/found/sweep"):
            link.keep(topic, "x")
        self.assertEqual(link.kept, before)
        long, client = "x" * (direct_link.KEPT_SIZE // 4), f"{COMMAND_ROOT}/{CARD}/client"
        for index in range(9):
            link.keep(f"{client}/{index}/attributes", long)
        self.assertEqual(len(link.kept) - len(before), 3, "within its bound")
        link.keep(f"{client}/0/attributes", "")
        link.keep(f"{client}/9/attributes", long)
        self.assertIn(f"{client}/9/attributes", link.kept, "what is forgotten makes room")
        self.assertEqual(link._kept_size, sum(len(topic) + len(payload) for topic, payload in link.kept.items()))

    async def test_whatever_fails_while_an_agent_speaks_it_is_called_again_and_nothing_it_said_is_logged(self):
        await self.begin()
        await self.watch.connect(self.target())
        await self.until(lambda: self.row["online"])
        with patch.object(DirectLink, "_deliver", side_effect=RuntimeError("private text")), self.assertLogs(direct_link.__name__, "ERROR") as logs:
            await self.agent.say("info", info(name="Changed"))
            await self.until(lambda: len(self.agent.kept) > 1)
        self.assertIn("RuntimeError", logs.output[0])
        self.assertNotIn("private", "".join(logs.output))
        await self.until(lambda: self.row["online"])

    async def test_an_end_while_an_agent_is_being_added_leaves_nothing_at_work(self):
        await self.begin(answering=False)
        # Somebody takes the call, and never says a word.
        with socket.create_server(("127.0.0.1", self.port)):
            adding = asyncio.create_task(self.watch.connect(self.target()))
            await self.until(lambda: self.watch._trying is not None and self.watch._trying._task is not None)
            tried = self.watch._trying
            await asyncio.sleep(0.02)
            self.assertFalse(adding.done())
            await self.watch.close()
            async with asyncio.timeout(2):
                self.assertEqual(await adding, "unreachable")
        self.assertIsNone(tried._task)
        self.assertEqual(self.watch.hub.owners, {})

    async def test_an_agent_that_is_not_there_is_called_again(self):
        await self.begin()
        await self.watch.connect(self.target())
        await self.until(lambda: self.row["online"])
        await self.agent.stop()
        with self.assertLogs(direct_link.__name__, "WARNING") as logs:
            await self.until(lambda: self.row.get("trouble") == "unreachable")
            await asyncio.sleep(0.1)
        self.assertEqual(len(logs.output), 1, "told once")
        self.assertNotIn("127.0.0.1", logs.output[0])
        self.assertFalse(self.row["online"])
        self.assertIsNotNone(self.row["gone_at"])
        await self.agent.start()
        await self.until(lambda: self.row["online"] and "trouble" not in self.row)

    async def test_nothing_changes_when_the_agent_is_refused(self):
        self.enterContext(patch.object(direct_link, "VERIFY_SECONDS", 0.5))
        await self.begin(answering=False)
        logging.getLogger(direct_link.__name__).setLevel(logging.ERROR)
        self.addCleanup(logging.getLogger(direct_link.__name__).setLevel, logging.NOTSET)
        self.assertEqual(await self.watch.connect(self.target()), "unreachable")
        await self.agent.start()
        self.addAsyncCleanup(self.agent.stop)
        self.assertEqual(await self.watch.connect(self.target(new_key())), "refused")
        self.agent.busy = True
        self.assertEqual(await self.watch.connect(self.target()), "busy", "another Home Assistant holds it")
        self.agent.busy = False
        with patch.object(DirectLink, "_read"):
            self.assertEqual(await self.watch.connect(self.target()), "unreachable", "it never says who it is")
        self.assertEqual((self.watch.rows(), self.watch.hub.owners, self.watch.hub.links), ([], {}, [self.broker]))
        self.store.async_save.assert_not_called()

    async def test_one_agent_is_called_once(self):
        await self.begin()
        await self.watch.connect(self.target())
        self.assertEqual(await self.watch.connect(self.target()), "in_use", "the same place")
        self.assertEqual(await self.watch.connect(self.target(), GARAGE), "in_use")
        with socket.create_server(("127.0.0.1", 0)) as free:
            port = free.getsockname()[1]
        other = FakeAgent(port)
        await other.start()
        self.addAsyncCleanup(other.stop)
        self.assertEqual(await self.watch.connect(Target("127.0.0.1", port, KEY)), "in_use", "the same agent elsewhere")
        other.agent_id = "02005e00aa09"
        self.assertEqual(await self.watch.connect(Target("127.0.0.1", port, KEY), GARAGE), "other_agent", "not the one that was expected")
        self.assertEqual(len(self.watch.hub.links), 2)

    async def test_a_key_is_changed_without_losing_the_agent(self):
        self.enterContext(patch.object(direct_link, "VERIFY_SECONDS", 1))
        await self.begin()
        await self.watch.connect(self.target())
        await self.until(lambda: self.row["online"])
        with self.assertLogs(direct_link.__name__, "WARNING"):
            self.assertEqual(await self.watch.connect(self.target(new_key()), OFFICE), "refused")
        await self.until(lambda: self.row["online"])
        self.agent.key = other = new_key()
        await self.agent.stop()
        await self.agent.start()
        self.assertIsNone(await self.watch.connect(self.target(other), OFFICE))
        await self.until(lambda: self.row["online"])
        self.assertEqual((len(self.watch.hub.links), self.store.async_save.call_args.args[0]["agents"][OFFICE]["key"]), (2, other))

    async def test_the_former_key_calls_nobody_while_another_is_tried_nor_after(self):
        self.enterContext(patch.object(direct_link, "VERIFY_SECONDS", 1))
        await self.begin()
        await self.watch.connect(self.target())
        await self.until(lambda: self.row["online"])
        former, seen, verify = self.watch.hub.owners[OFFICE], [], direct_link.DirectLink.verify

        async def looked_at_meanwhile(link):
            # The look at every link comes round every ten seconds, and a key can take longer to be tried.
            await self.watch.hub.look_after()
            seen.append(former._task)
            return await verify(link)

        with patch.object(direct_link.DirectLink, "verify", looked_at_meanwhile):
            with self.assertLogs(direct_link.__name__, "WARNING"):
                self.assertEqual(await self.watch.connect(self.target(new_key()), OFFICE), "refused")
            await self.until(lambda: self.row["online"])
            self.assertIs(self.watch.hub.owners[OFFICE], former, "the key it had still holds")
            self.assertIsNone(await self.watch.connect(self.target(), OFFICE))
        await self.watch.hub.look_after()
        self.assertEqual((seen, former._task), ([None, None], None))
        self.assertIsNot(self.watch.hub.owners[OFFICE], former)

    async def test_an_agent_removed_while_a_key_is_tried_is_not_called_again(self):
        self.enterContext(patch.object(direct_link, "VERIFY_SECONDS", 1))
        await self.begin()
        await self.watch.connect(self.target())
        await self.until(lambda: self.row["online"])
        former, verify = self.watch.hub.owners[OFFICE], direct_link.DirectLink.verify

        async def removed_meanwhile(link):
            await self.watch.remove(OFFICE)
            return await verify(link)

        with patch.object(direct_link.DirectLink, "verify", removed_meanwhile), self.assertLogs(direct_link.__name__, "WARNING"):
            self.assertEqual(await self.watch.connect(self.target(new_key()), OFFICE), "refused")
        self.assertEqual((former._task, self.watch.rows(), self.watch.hub.owners), (None, [], {}))

    async def test_a_look_that_ends_after_the_unload_opens_nothing_again(self):
        await self.begin()
        await self.watch.connect(self.target())
        await self.until(lambda: self.row["online"])
        link, held = self.watch.hub.owners[OFFICE], asyncio.Event()
        with patch.object(self.broker, "look_after", held.wait):
            looking = asyncio.create_task(self.watch.hub.look_after())
            await asyncio.sleep(0)
            await self.watch.close()
            held.set()
            await looking
        self.assertIsNone(link._task)

    async def test_an_agent_that_was_on_the_broker_leaves_it(self):
        await self.begin()
        for what, payload in (("status", b"online"), ("info", info(name="Old name"))):
            self.watch.hub.take(self.broker, OFFICE, what, payload)
        self.assertIsNone(await self.watch.connect(self.target(), OFFICE))
        self.assertEqual(self.broker.cleared, [OFFICE])
        for payload in (b"offline", b""):
            self.watch.hub.take(self.broker, OFFICE, "status", payload)
        await self.until(lambda: self.row["online"])
        self.assertEqual(self.row["name"], "Office", "what the broker still says is old")

    async def test_a_removed_agent_leaves_no_key(self):
        await self.begin()
        await self.watch.connect(self.target())
        self.assertTrue(await self.watch.remove(OFFICE))
        self.assertEqual((self.watch.rows(), self.watch.hub.owners, self.watch.hub.links), ([], {}, [self.broker]))
        self.assertEqual(self.store.async_save.call_args.args[0], {"agents": {}})
        self.assertFalse(await self.watch.remove(OFFICE))

    async def test_an_order_without_a_session_does_not_leave(self):
        link = DirectLink(self.hass, self.watch.hub, self.target(), OFFICE, lambda: None)
        with self.assertRaises(ConnectionError):
            await link.send(OFFICE, "config", "{}")
        self.assertFalse(link.connected)


class Listening(DirectCase):
    """The Wi-Fi listener of an agent speaks through the same connection."""

    async def hear(self, **clients):
        base = f"ha_network_center/listener/{CARD}"
        for what, payload in {"info": '{"state":"listening"}', "bssids/1": "", "status": "online",
                              **{f"client/{key}/state": value for key, value in clients.items()}}.items():
            await self.agent.opened[-1].send_str(f"{base}/{what}\n{payload}")

    async def test_its_listener_is_read_told_and_given_back_what_it_said(self):
        await self.begin()
        await self.watch.connect(self.target())
        await self.until(lambda: self.watch.rows() and self.row["online"])
        self.assertEqual((self.watch.direct_listeners(), self.watch.listener_name(CARD)), ((), self.row["name"]))
        node = Node(UUID(int=1), "Demo phone", mac_addresses=(PHONE,))
        await self.hear(**{PHONE.replace(":", ""): "home"})
        await self.until(lambda: self.watch.presence(node))
        self.assertEqual([(item["agent"], item["home"]) for item in self.watch.presence(node)], [(OFFICE, True)])
        self.told.assert_called()
        (listener,) = self.watch.direct_listeners()
        await listener.tell(f"ha_network_center/listener/{CARD}/bssids/1/set", "02005e000001")
        await self.until(lambda: self.agent.told)
        self.assertEqual(self.agent.told, [f"ha_network_center/listener/{CARD}/bssids/1/set\n02005e000001"])
        await self.agent.opened[-1].send_str("homeassistant/sensor/x/config\n{}")
        await self.agent.opened[-1].send_str("ha_network_center/listener/elsewhere/status\nonline")
        await self.agent.opened[-1].close()
        await self.until(lambda: len(self.agent.kept) == 2)
        self.assertEqual(self.agent.kept[1], {f"{ROOT}/{OFFICE}/config": '{"functions":[],"followed":[]}',
                                              f"ha_network_center/listener/{CARD}/client/{PHONE.replace(':', '')}/state": "home"},
                         "what its listener remembers, not what a broker would announce")

    async def test_a_removed_device_is_forgotten_by_the_listener_too(self):
        await self.begin()
        await self.watch.connect(self.target())
        self.assertTrue(await self.watch.forget({PHONE}), "no listener yet")
        await self.until(lambda: self.watch.rows() and self.row["online"])
        clients = {PHONE.replace(":", ""): "home", "02005e000099": "home"}
        await self.hear(**clients)
        await self.until(lambda: self.watch.direct_listeners() and len(self.watch.direct_listeners()[0].clients()) == 2)
        self.assertTrue(await self.watch.forget({PHONE}))
        await self.until(lambda: self.agent.told)
        self.assertEqual(self.agent.told, [f"ha_network_center/listener/{CARD}/forget/set\n{PHONE.replace(':', '')}"])
        self.assertEqual(self.watch.direct_listeners()[0].clients(), {"02:00:5e:00:00:99"})
        await self.agent.stop()
        with self.assertLogs(direct_link.__name__, "WARNING"):
            await self.until(lambda: not self.row["online"])
            self.assertFalse(await self.watch.forget({"02:00:5e:00:00:99"}), "it is told once it is back")
            await self.until(lambda: self.row.get("trouble"))
        await self.agent.start()

    async def test_a_listener_that_leaves_the_broker_leaves_nothing_there(self):
        await self.begin()
        for what, payload in (("status", b"online"), ("info", info())):
            self.watch.hub.take(self.broker, OFFICE, what, payload)
        with patch.object(agent_watch, "withdraw_listener", AsyncMock(return_value=True)) as withdrawn:
            await self.watch.connect(self.target(), OFFICE)
        withdrawn.assert_awaited_once_with(self.hass, CARD)


class Kept(DirectCase):
    async def test_the_agents_are_shown_and_called_after_a_start(self):
        said = {"info": info().decode(), "config": '{"functions":["sweep"],"followed":[]}', "status": "online"}
        self.store.async_load.return_value = {"agents": {OFFICE: {"address": "127.0.0.1", "port": self.port, "key": KEY, "said": said}, "x": 3}}
        with self.assertLogs(level="WARNING"):
            await self.begin(answering=False)
            self.assertEqual((self.row["name"], self.row["online"]), ("Office", False), "shown before it answers")
            await self.until(lambda: self.row.get("trouble") == "unreachable")
        await self.agent.start()
        self.addAsyncCleanup(self.agent.stop)
        await self.until(lambda: self.row["online"])
        self.assertEqual(self.agent.kept, [{f"{ROOT}/{OFFICE}/config": said["config"]}])

    async def test_a_file_that_cannot_be_read_or_written_stops_nothing(self):
        self.store.async_load.side_effect = OSError("private")
        self.store.async_save.side_effect = OSError("private")
        with self.assertLogs(agent_watch.__name__, "ERROR") as logs:
            await self.begin()
            self.assertIsNone(await self.watch.connect(self.target()))
        self.assertEqual(len(logs.output), 2)
        self.assertNotIn("private", "".join(logs.output))

    async def test_what_the_agents_say_is_written_once_an_hour_at_most(self):
        await self.begin()
        self.watch.publish()
        self.store.async_delay_save.assert_not_called()
        await self.watch.connect(self.target())
        await self.until(lambda: self.row["online"])
        write = self.store.async_delay_save.call_args.args[0]
        self.assertIn(OFFICE, write()["agents"])
        self.store.async_delay_save.reset_mock()
        for _ in range(3):
            self.watch.publish()
        self.store.async_delay_save.assert_called_once()


class Keys(TestCase):
    def test_a_key_is_256_bits_and_never_written(self):
        self.assertNotEqual(new_key(), new_key())
        self.assertEqual(len(read_key(KEY) or b""), 32)
        self.assertNotIn(KEY, repr(Target("192.168.7.5", 28473, KEY)))
        for written in ("", "x", KEY + "A", KEY[:-1] + "!", KEY[:-1] + "é"):
            self.assertIsNone(read_key(written))
        with self.assertRaises(ValueError) as refused:
            tls_context("secret")
        self.assertNotIn("secret", str(refused.exception))

    def test_no_certificate_is_accepted_instead_of_the_key(self):
        context = tls_context(KEY)
        self.assertEqual((context.verify_mode, context.get_ca_certs(), context.minimum_version), (ssl.CERT_REQUIRED, [], ssl.TLSVersion.TLSv1_3))

    def test_an_address_of_the_internet_is_never_called(self):
        # A private address, one of an overlay network, or the machine itself; the first and last address of each block, and those beside them.
        blocks = (("10.0.0.0", "10.255.255.255", "9.255.255.255", "11.0.0.0"), ("172.16.0.0", "172.31.255.255", "172.15.255.255", "172.32.0.0"),
                  ("192.168.0.0", "192.168.255.255", "192.167.255.255", "192.169.0.0"), ("100.64.0.0", "100.127.255.255", "100.63.255.255", "100.128.0.0"),
                  ("127.0.0.0", "127.255.255.255", "126.255.255.255", "128.0.0.0"))
        for first, last, before, after in blocks:
            self.assertEqual([Target(address, 28473, KEY).usable for address in (first, last, before, after)], [True, True, False, False], first)
        for address, usable in (("192.168.7.5", True), ("100.101.1.2", True), ("127.0.0.1", True), ("8.8.8.8", False), ("agent.example", False), ("172.32.0.1", False),
                                ("", False), ("169.254.1.1", False), ("0.0.0.0", False), ("::1", False), ("192.168.7.5 ", False)):
            self.assertEqual(Target(address, 28473, KEY).usable, usable, address)
        self.assertFalse(Target("192.168.7.5", 0, KEY).usable)

    def test_the_stored_connections_are_read_one_by_one(self):
        good = {"address": "192.168.7.5", "port": 28473, "key": KEY, "said": {"info": "{}", "config": 3, "found/sweep": "{}"}}
        wrong = [3, {}, {**good, "address": "8.8.8.8"}, {**good, "port": True}, {**good, "key": "x"}, {**good, "key": 3}, {**good, "port": "1"}]
        stored = {"agents": {OFFICE: good, "nobody": good, **{f"02005e00bb{index:02x}": item for index, item in enumerate(wrong)}}}
        found, set_aside = read_direct(stored)
        self.assertEqual((list(found), set_aside), ([OFFICE], len(wrong) + 1))
        self.assertEqual(found[OFFICE][1], {f"{ROOT}/{OFFICE}/info": "{}"})
        self.assertEqual(read_direct({"agents": {OFFICE: {**good, "said": 3}}})[0][OFFICE][1], {})
        for nothing in (None, 3, [], {}, {"agents": 3}):
            self.assertEqual(read_direct(nothing)[0], {})
