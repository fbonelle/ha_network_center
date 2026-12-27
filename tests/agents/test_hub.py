"""The agents as Network Center knows them: who is there, what each is asked, and what a link that fails changes."""

from __future__ import annotations

import asyncio
import json
from unittest import IsolatedAsyncioTestCase
from unittest.mock import MagicMock, patch

from custom_components.ha_network_center.agents import hub as hub_module
from custom_components.ha_network_center.agents.hub import AgentHub
from custom_components.ha_network_center.agents.messages import Asked
from custom_components.ha_network_center.agents.settings import AGENTS_LIMIT
from .bench import CARD, GARAGE, NOW, OFFICE, PHONE, PRINTER, FakeLink, device, found, info, introduce


class HubCase(IsolatedAsyncioTestCase):
    def setUp(self):
        self.now, self.changes, self.arrivals = NOW, 0, 0
        self.wanted: dict[str, Asked] = {}
        self.link = FakeLink()
        hass = MagicMock()
        hass.async_create_task.side_effect = lambda work, _name: asyncio.get_running_loop().create_task(work)
        self.stopped = MagicMock()
        self.enterContext(patch.object(hub_module, "async_track_time_interval", return_value=self.stopped))
        self.hub = AgentHub(hass, self.changed, self.arrived, lambda agent: self.wanted.get(agent.agent_id), lambda: self.now)

    async def asyncSetUp(self):
        await self.hub.start([self.link])
        self.addAsyncCleanup(self.hub.close)

    def changed(self):
        self.changes += 1

    def arrived(self):
        self.arrivals += 1

    async def settle(self):
        """Run what the hub left to run."""
        while self.hub._tasks:
            await asyncio.gather(*self.hub._tasks)

    def orders(self, kind="config"):
        return [json.loads(payload) if kind != "check" else payload for _agent, order, payload in self.link.sent if order == kind]


class Heard(HubCase):
    async def test_an_agent_that_comes_and_goes_is_told(self):
        introduce(self.hub, self.link, on=("sweep",))
        agent = self.hub.agents[OFFICE]
        self.assertTrue(agent.online and agent.works("sweep") and not agent.works("ping"))
        self.now += 100
        self.hub.take(self.link, OFFICE, "status", b"offline")
        self.assertEqual((agent.online, agent.gone_at, agent.works("sweep")), (False, NOW + 100, False))
        self.hub.take(self.link, OFFICE, "status", b"online")
        self.assertEqual((agent.online, agent.gone_at), (True, None))
        self.link.connected = False
        self.assertFalse(agent.online, "a link that is down says nothing of who is there")
        await self.settle()

    async def test_an_agent_already_gone_at_the_start_has_no_time(self):
        self.hub.take(self.link, OFFICE, "status", b"offline")
        self.hub.take(self.link, OFFICE, "info", info())
        self.assertEqual((self.hub.agents[OFFICE].online, self.hub.agents[OFFICE].gone_at), (False, None))
        await self.settle()

    async def test_the_same_message_changes_nothing(self):
        introduce(self.hub, self.link)
        before = self.changes
        self.hub.take(self.link, OFFICE, "info", info())
        self.assertEqual(self.changes, before)
        self.hub.take(self.link, OFFICE, "info", info(name="Cellar"))
        self.assertEqual(self.changes, before + 1)
        await self.settle()

    async def test_what_names_no_agent_or_no_message_is_left_aside(self):
        for agent_id, what in (("x", "status"), ("02005E00AA01", "status"), ("../../config", "info"), (OFFICE, "found/telepathy"), (OFFICE, "secret")):
            self.hub.take(self.link, agent_id, what, b"online")
        self.hub.take(self.link, OFFICE, "info", b"")
        self.assertTrue(all(agent.info is None and not agent.there for agent in self.hub.agents.values()))
        introduce(self.hub, self.link)
        held = self.hub.agents[OFFICE].info
        with self.assertLogs(hub_module.__name__, "DEBUG") as logs:
            self.hub.take(self.link, OFFICE, "info", b"{broken 192.168.7.5")
            self.hub.take(self.link, OFFICE, "found/sweep", b"{broken 192.168.7.5")
        self.assertIs(self.hub.agents[OFFICE].info, held, "what cannot be read replaces nothing")
        self.assertNotIn("192.168", " ".join(logs.output))
        await self.settle()

    async def test_the_agents_of_a_home_are_bounded(self):
        with self.assertLogs(hub_module.__name__, "WARNING") as logs:
            for index in range(AGENTS_LIMIT + 5):
                self.hub.take(self.link, f"{index:012x}", "status", b"online")
        self.assertEqual((len(self.hub.agents), len(logs.output)), (AGENTS_LIMIT, 1))
        await self.settle()

    async def test_an_agent_that_is_back_is_told_its_settings_at_once(self):
        introduce(self.hub, self.link)
        await self.settle()
        self.hub.take(self.link, OFFICE, "status", b"offline")
        self.wanted[OFFICE] = Asked(frozenset({"sweep"}))
        await self.settle()
        self.assertEqual(self.orders(), [], "an agent that is away is told nothing")
        self.hub.take(self.link, OFFICE, "status", b"online")
        await self.settle()
        self.assertEqual(self.orders(), [{"functions": ["sweep"], "followed": []}], "it says that it is there last")

    async def test_a_new_device_is_told_once(self):
        introduce(self.hub, self.link)
        self.hub.take(self.link, OFFICE, "found/sweep", found(device(10)))
        self.assertEqual(self.arrivals, 1)
        self.hub.take(self.link, OFFICE, "found/sweep", found(device(10)))
        self.hub.take(self.link, OFFICE, "found/names", found(device(10, netbios="PC")))
        self.assertEqual(self.arrivals, 1, "known by another function already")
        self.hub.take(self.link, OFFICE, "found/dhcp", found(device(11, PHONE), device(12, None)))
        self.assertEqual(self.arrivals, 2)
        self.hub.take(self.link, OFFICE, "found/sweep", b"")
        self.assertEqual(self.hub.agents[OFFICE].found["sweep"], ())
        await self.settle()

    async def test_the_listener_of_an_agent_is_known_by_its_card(self):
        introduce(self.hub, self.link)
        self.assertEqual(self.hub.listeners(), {CARD: OFFICE})
        await self.settle()


class Asking(HubCase):
    async def test_an_agent_nobody_set_is_left_as_it_is(self):
        introduce(self.hub, self.link, on=("sweep",))
        await self.settle()
        self.assertEqual(self.link.sent, [])

    async def test_it_is_asked_until_it_says_that_it_applies_it(self):
        self.wanted[OFFICE] = Asked(frozenset({"sweep", "ping"}), ("192.168.7.10",))
        introduce(self.hub, self.link)
        await self.settle()
        self.assertEqual(self.orders(), [{"functions": ["ping", "sweep"], "followed": ["192.168.7.10"]}])
        await self.hub.look_after()
        self.assertEqual(len(self.orders()), 1, "not twice within the minute")
        self.now += 61
        await self.hub.look_after()
        self.assertEqual(len(self.orders()), 2)
        self.hub.take(self.link, OFFICE, "config", self.wanted[OFFICE].message().encode())
        self.now += 61
        await self.settle()
        await self.hub.look_after()
        self.assertEqual(len(self.orders()), 2, "applied")
        self.wanted[OFFICE] = Asked()
        await self.hub.enforce()
        self.assertEqual(self.orders()[-1], {"functions": [], "followed": []}, "another wish leaves at once")

    async def test_an_agent_that_is_away_is_asked_when_it_is_back(self):
        introduce(self.hub, self.link)
        self.hub.take(self.link, OFFICE, "status", b"offline")
        self.wanted[OFFICE] = Asked(frozenset({"sweep"}))
        await self.settle()
        await self.hub.enforce()
        self.assertEqual(self.orders(), [])
        self.hub.take(self.link, OFFICE, "status", b"online")
        await self.hub.look_after()
        self.assertEqual(len(self.orders()), 1)

    async def test_a_function_an_older_agent_does_not_have_is_not_asked_of_it(self):
        self.wanted[OFFICE] = Asked(frozenset({"sweep", "ping"}))
        introduce(self.hub, self.link, functions={"sweep": {"state": "off"}})
        await self.settle()
        self.assertEqual(self.orders(), [{"functions": ["sweep"], "followed": []}])

    async def test_only_what_an_agent_has_to_set_is_asked_of_it(self):
        introduce(self.hub, self.link, settings={"log_level": "INFO", "sweep_every": 300})
        self.wanted[OFFICE] = Asked(frozenset(), (), {"sweep_every": 900, "wifi_dwell_ms": 250})
        await self.hub.enforce()
        self.assertEqual(self.link.sent, [(OFFICE, "config", '{"functions":[],"followed":[],"settings":{"sweep_every":900}}')])
        self.hub.take(self.link, OFFICE, "config", self.link.sent[-1][2].encode())
        await self.hub.enforce()
        self.assertEqual(len(self.link.sent), 1, "it says that it applies it")
        # An agent of an earlier version names no setting: it is not asked the same thing for ever.
        introduce(self.hub, self.link, GARAGE)
        self.wanted[GARAGE] = Asked(frozenset(), (), {"sweep_every": 900})
        await self.hub.enforce()
        self.assertEqual(len(self.link.sent), 1)

    async def test_a_link_that_fails_is_told_once_and_the_order_leaves_again(self):
        self.wanted[OFFICE] = Asked(frozenset({"sweep"}))
        self.link.error = OSError("192.168.7.5 refused")
        with self.assertLogs(hub_module.__name__, "WARNING") as logs:
            introduce(self.hub, self.link)
            await self.settle()
            await self.hub.look_after()
            await self.hub.look_after()
        self.assertEqual(len(logs.output), 2, "the link, then the order, once each")
        self.assertNotIn("192.168", " ".join(logs.output))
        self.link.error = None
        await self.hub.look_after()
        self.assertEqual(len(self.orders()), 1, "without waiting for the minute")

    async def test_a_card_is_looked_at_again_when_asked(self):
        introduce(self.hub, self.link)
        self.assertTrue(await self.hub.check(OFFICE, "wifi"))
        self.assertEqual(self.orders("check"), ["wifi"])
        self.assertFalse(await self.hub.check(OFFICE, "telepathy") or await self.hub.check(GARAGE, "wifi"))
        self.hub.take(self.link, OFFICE, "status", b"offline")
        self.assertFalse(await self.hub.check(OFFICE, "wifi"))
        await self.settle()


class OnTime(HubCase):
    async def test_an_agent_whose_clock_is_not_on_time_is_read_all_the_same(self):
        late, seen = 7200.0, lambda: [(item.at, item.ip) for item in self.hub.agents[OFFICE].found["sweep"]]
        introduce(self.hub, self.link, on=("sweep",), at=NOW - late - 30)
        self.hub.take(self.link, OFFICE, "found/sweep", found(device(10, at=NOW - late - 60)), live=False)
        self.assertEqual(seen(), [(NOW - late - 60, "192.168.7.10")], "it did not say what time it is")
        with self.assertLogs(hub_module.__name__, "WARNING") as logs:
            for _again in range(2):
                self.hub.take(self.link, OFFICE, "info", info(on=("sweep",), at=NOW - late - 30, clock=NOW - late))
        self.assertEqual(len(logs.output), 1, "told once")
        self.assertEqual(self.hub.agents[OFFICE].info.functions["sweep"].figures["at"], NOW - 30)
        self.hub.take(self.link, OFFICE, "found/sweep", found(device(10, at=NOW - late - 60), device(11, at=NOW - late + 50)))
        self.assertEqual(seen(), [(NOW - 60, "192.168.7.10"), (NOW, "192.168.7.11")], "never ahead of the clock of here")
        # What the broker kept was written some time ago: its clock says nothing of now.
        self.hub.take(self.link, OFFICE, "info", info(clock=NOW - 90000), live=False)
        self.assertEqual(self.hub.agents[OFFICE].skew, late)
        for ahead in (400000.0, 5.0):
            self.hub.take(self.link, OFFICE, "info", info(clock=NOW + ahead))
            self.hub.take(self.link, OFFICE, "found/sweep", found(device(10, at=NOW + ahead - 60)))
            self.assertAlmostEqual(seen()[0][0], NOW - 60, delta=6)
        self.assertEqual(self.hub.agents[OFFICE].skew, 0.0, "a few seconds are the time a message takes")
        for clock in ("x", None, True, -5, 1e300):
            self.hub.take(self.link, OFFICE, "info", info(clock=clock))
        self.assertEqual(self.hub.agents[OFFICE].skew, 0.0)
        await self.settle()


class Leaving(HubCase):
    async def test_removed_devices_are_erased_where_they_were_found(self):
        introduce(self.hub, self.link)
        introduce(self.hub, self.link, GARAGE)
        self.hub.take(self.link, OFFICE, "found/sweep", found(device(10), device(11, PHONE)))
        self.hub.take(self.link, GARAGE, "found/sweep", found(device(11, PHONE)))
        self.assertTrue(await self.hub.forget({PRINTER}))
        self.assertEqual([(agent, payload) for agent, order, payload in self.link.sent if order == "forget"], [(OFFICE, json.dumps([PRINTER]))])
        self.assertEqual([item.mac for item in self.hub.agents[OFFICE].found["sweep"]], [PHONE])
        self.assertTrue(await self.hub.forget({"02:00:5e:00:00:99"}), "nobody knew it")
        await self.settle()

    async def test_an_agent_that_is_away_is_told_later(self):
        introduce(self.hub, self.link)
        self.hub.take(self.link, OFFICE, "found/sweep", found(device(10)))
        self.hub.take(self.link, OFFICE, "status", b"offline")
        self.assertFalse(await self.hub.forget({PRINTER}))
        await self.hub.enforce()
        self.assertEqual(self.link.sent, [], "nothing is sent to an agent that is away")
        self.hub.take(self.link, OFFICE, "status", b"online")
        self.link.error = ConnectionError("synthetic")
        with self.assertLogs(hub_module.__name__, "WARNING"):
            await self.hub.enforce()
        self.link.error = None
        for _look in range(2):
            await self.hub.enforce()
        self.assertEqual(self.link.sent, [(OFFICE, "forget", json.dumps([PRINTER]))], "told once it is back, and once")
        self.assertEqual(self.hub.agents[OFFICE].found["sweep"], ())
        await self.settle()

    async def test_an_agent_removed_leaves_nothing(self):
        introduce(self.hub, self.link)
        self.assertTrue(await self.hub.remove(OFFICE))
        self.assertEqual(self.link.cleared, [OFFICE])
        self.hub.take(self.link, OFFICE, "status", b"")
        self.assertEqual(self.hub.agents, {})
        self.assertFalse(await self.hub.remove(OFFICE))
        await self.settle()

    async def test_the_end_closes_the_links_and_the_timer(self):
        await self.hub.close()
        self.stopped.assert_called_once()
        self.assertTrue(self.link.closed)
        self.assertEqual(self.hub.links, [])

    async def test_the_end_leaves_no_order_nor_look_under_way(self):
        self.wanted[OFFICE] = Asked(frozenset({"sweep"}))
        never = asyncio.Event()
        with patch.object(self.link, "send", lambda *_args: never.wait()), patch.object(self.link, "look_after", never.wait):
            introduce(self.hub, self.link)
            self.hub._look(None)
            await asyncio.sleep(0.01)
            under_way = {task for task in self.hub._tasks if not task.done()}
            self.assertGreaterEqual(len(under_way), 2, "an order waits for the broker, and a look for a link")
            await self.hub.close()
            self.assertTrue(all(task.done() for task in under_way))
            introduce(self.hub, self.link)
            self.hub._look(None)
        self.assertIsNone(self.hub._tasks, "what an agent says after the end starts nothing")
