"""The settings of the agents, the rows the panel shows, the commands and the link over MQTT."""

from __future__ import annotations

from ipaddress import ip_address
from types import SimpleNamespace as Obj
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from homeassistant.config_entries import ConfigEntryState

from custom_components.ha_network_center.agents import hub as hub_module
from custom_components.ha_network_center.agents.mqtt_link import MqttLink
from custom_components.ha_network_center.agents.settings import AGENTS_LIMIT, read_settings, with_settings, without_agent
from custom_components.ha_network_center.model.models import Node
from custom_components.ha_network_center.panel import agent_commands
from custom_components.ha_network_center.runtime import agent_watch
from custom_components.ha_network_center.runtime.agent_watch import AgentWatch
from tests.agents.bench import BOX, CARD, GARAGE, OFFICE, PHONE, FakeLink, device, found, info, introduce

ROUTER, SERVER = UUID(int=1), UUID(int=2)


class Settings(TestCase):
    def test_what_is_stored_is_read_field_by_field(self):
        good = {"functions": ["sweep", "telepathy", 3], "followed": [str(SERVER), str(SERVER), 7]}
        for stored in (None, [], "x", {"x": good}, {OFFICE: 3}, {3: good}):
            self.assertEqual(read_settings({"agents": stored}), {}, stored)
        self.assertEqual(read_settings({"agents": {OFFICE: good, GARAGE: {"functions": "sweep", "followed": 3}}}),
                         {OFFICE: {"functions": ["sweep"], "followed": [str(SERVER)]}, GARAGE: {}})
        self.assertEqual(len(read_settings({"agents": {f"{index:012x}": good for index in range(90)}})), AGENTS_LIMIT)

    def test_one_agent_changes_alone(self):
        options = with_settings(with_settings({"other": 1}, OFFICE, functions=["sweep"]), GARAGE, followed=[str(SERVER)])
        options = with_settings(options, OFFICE, functions=[])
        self.assertEqual(options, {"other": 1, "agents": {OFFICE: {"functions": []}, GARAGE: {"followed": [str(SERVER)]}}})
        self.assertEqual(without_agent(without_agent(options, OFFICE), GARAGE), {"other": 1})


class WatchCase(IsolatedAsyncioTestCase):
    def setUp(self):
        nodes = [Node(ROUTER, "Demo router", node_type="router", mac_addresses=(BOX,)),
                 Node(SERVER, "Demo server", ip=ip_address("192.168.7.20"))]
        self.topology = Obj(nodes={node.node_id: node for node in nodes})
        self.published, self.arrived = [], MagicMock()
        hass = MagicMock()
        self.tasks = []
        hass.async_create_task.side_effect = lambda work, _name: self.tasks.append(work)
        self.link = FakeLink()
        self.enterContext(patch.object(agent_watch, "MqttLink", return_value=self.link))
        self.enterContext(patch.object(hub_module, "async_track_time_interval"))
        self.watch = AgentWatch(hass, self.published.append, lambda: self.topology, self.arrived)

    async def asyncSetUp(self):
        await self.watch.start()

    async def settle(self):
        while self.tasks:
            await self.tasks.pop(0)


class Watch(WatchCase):
    async def test_an_agent_reads_as_the_panel_shows_it(self):
        introduce(self.watch.hub, self.link, on=("sweep",), functions={"sweep": {"state": "on", "every": 300, "count": 1},
                  "wifi": {"state": "unavailable", "reason": "no_monitor", "listener": CARD, "interface": "wl0"}})
        self.watch.hub.take(self.link, OFFICE, "found/sweep", found(device(10), device(11, PHONE), device(12, None)))
        row = self.published[-1][0]
        self.assertEqual(row["networks"], [{"network": "192.168.7.0/24", "address": "192.168.7.5", "router": "192.168.7.1", "router_id": str(ROUTER)}])
        self.assertEqual(row["functions"], {"sweep": {"on": True, "state": "on", "every": 300, "count": 1},
                                            "wifi": {"on": False, "state": "unavailable", "reason": "no_monitor"}})
        self.assertEqual({key: row[key] for key in ("id", "name", "mode", "online", "encrypted", "devices", "listener", "interface", "version")},
                         {"id": OFFICE, "name": "Office", "mode": "mqtt", "online": True, "encrypted": False, "devices": 3, "listener": CARD,
                          "interface": "wl0", "version": "2026.12.3.18"})
        self.assertNotIn("gone_at", row)
        self.arrived.assert_called()
        await self.settle()

    async def test_agents_are_told_by_name_and_one_that_said_nothing_is_not_shown(self):
        introduce(self.watch.hub, self.link, GARAGE, name="Attic")
        introduce(self.watch.hub, self.link, OFFICE, name="cellar")
        self.watch.hub.take(self.link, "02005e00aa09", "status", b"online")
        self.assertEqual([row["name"] for row in self.watch.rows()], ["Attic", "cellar"])
        await self.settle()

    async def test_a_setting_reaches_the_agent_and_its_addresses_follow_the_records(self):
        introduce(self.watch.hub, self.link, on=("sweep",))
        await self.settle()
        self.assertEqual(self.link.sent, [], "nobody decided anything")
        await self.watch.apply(with_settings({}, OFFICE, followed=[str(SERVER), str(UUID(int=9)), "x"]))
        self.assertEqual(self.link.sent[-1][1:], ("config", '{"functions":["sweep"],"followed":["192.168.7.20"]}'), "the functions stay as they were")
        self.topology.nodes[SERVER] = Node(SERVER, "Demo server", ip=ip_address("192.168.7.21"))
        await self.watch.hub.enforce()
        self.assertIn("192.168.7.21", self.link.sent[-1][2])
        sent = len(self.link.sent)
        await self.watch.apply(with_settings({}, OFFICE, followed=[str(SERVER), str(UUID(int=9)), "x"]))
        self.assertEqual(len(self.link.sent), sent, "the same settings again")

    async def test_nothing_is_published_after_the_end(self):
        await self.watch.close()
        count = len(self.published)
        self.watch.publish()
        self.assertEqual(len(self.published), count)


class Commands(WatchCase):
    def setUp(self):
        super().setUp()
        self.entry = Obj(entry_id="test", options={}, runtime_data=Obj(agent_watch=self.watch), state=ConfigEntryState.LOADED)

        def save(entry, *, options):
            entry.options = options

        self.hass = Obj(config_entries=Obj(async_entries=lambda _domain: [self.entry], async_update_entry=save))
        self.target = MagicMock()
        self.target.user.is_admin = True

    async def ask(self, command, **message):
        self.target.reset_mock()
        # The function behind the decorators of Home Assistant, which run it in a task of their own.
        await command.__wrapped__.__wrapped__(self.hass, self.target, {"id": 1, **message}) if hasattr(command.__wrapped__, "__wrapped__") \
            else await command.__wrapped__(self.hass, self.target, {"id": 1, **message})
        return [call.args[1] for call in self.target.send_error.call_args_list]

    async def test_a_function_is_turned_on_and_off_alone(self):
        introduce(self.watch.hub, self.link, on=("sweep",))
        await self.settle()
        self.assertEqual(await self.ask(agent_commands.set_agent_function, agent_id=OFFICE, function="mdns", on=True), [])
        self.assertEqual(self.entry.options, {"agents": {OFFICE: {"functions": ["sweep", "mdns"]}}})
        self.assertEqual(self.link.sent[-1], (OFFICE, "config", '{"functions":["mdns","sweep"],"followed":[]}'))
        self.assertTrue(self.target.send_result.call_args.args[1]["agents"][0]["functions"]["mdns"]["on"])
        await self.ask(agent_commands.set_agent_function, agent_id=OFFICE, function="sweep", on=False)
        self.assertEqual(self.entry.options["agents"][OFFICE], {"functions": ["mdns"]})

    async def test_an_unknown_agent_or_function_is_refused(self):
        self.assertEqual(await self.ask(agent_commands.set_agent_function, agent_id=OFFICE, function="sweep", on=True), ["not_found"])
        introduce(self.watch.hub, self.link, functions={"sweep": {"state": "off"}})
        self.assertEqual(await self.ask(agent_commands.set_agent_function, agent_id=OFFICE, function="ping", on=True), ["not_found"])
        self.assertEqual(await self.ask(agent_commands.remove_agent, agent_id=GARAGE), ["not_found"])
        self.assertEqual(self.entry.options, {})
        await self.settle()

    async def test_a_card_is_looked_at_again(self):
        introduce(self.watch.hub, self.link)
        self.assertEqual(await self.ask(agent_commands.check_agent_function, agent_id=OFFICE, function="wifi"), [])
        self.assertEqual(await self.ask(agent_commands.check_agent_function, agent_id=GARAGE, function="wifi"), ["unavailable"])
        await self.settle()

    async def test_an_agent_that_is_gone_is_removed_with_its_settings(self):
        introduce(self.watch.hub, self.link)
        self.entry.options = with_settings({"other": 1}, OFFICE, functions=[])
        self.assertEqual(await self.ask(agent_commands.remove_agent, agent_id=OFFICE), ["in_use"], "one that runs would come back at once")
        self.watch.hub.take(self.link, OFFICE, "status", b"offline")
        self.link.error = OSError("private")
        with self.assertLogs(hub_module.__name__, "WARNING"):
            self.assertEqual(await self.ask(agent_commands.remove_agent, agent_id=OFFICE), ["unavailable"])
        self.link.error = None
        self.assertEqual(await self.ask(agent_commands.remove_agent, agent_id=OFFICE), [])
        self.assertEqual((self.entry.options, self.link.cleared), ({"other": 1}, [OFFICE]))
        await self.settle()


class OverMqtt(IsolatedAsyncioTestCase):
    def setUp(self):
        self.mqtt = MagicMock(async_subscribe=AsyncMock(return_value=MagicMock()), is_connected=MagicMock(return_value=True))
        from homeassistant import components

        self.enterContext(patch.dict("sys.modules", {"homeassistant.components.mqtt": self.mqtt}))
        self.enterContext(patch.object(components, "mqtt", self.mqtt, create=True))
        self.loaded = []
        self.hass = Obj(config=Obj(components={"mqtt"}), config_entries=Obj(async_loaded_entries=lambda _domain: self.loaded),
                        services=Obj(async_call=AsyncMock()))
        self.hub = MagicMock()
        self.link = MqttLink(self.hass, self.hub)

    async def test_one_subscription_once_mqtt_is_there(self):
        await self.link.look_after()
        self.mqtt.async_subscribe.assert_not_called()
        self.assertFalse(self.link.connected)
        self.loaded.append(object())
        await self.link.look_after()
        await self.link.look_after()
        self.assertEqual(self.mqtt.async_subscribe.call_args.args[1], "ha_network_center/agent/+/#")
        self.mqtt.async_subscribe.assert_called_once()
        self.assertTrue(self.link.connected)
        self.mqtt.is_connected.side_effect = KeyError
        self.assertFalse(self.link.connected)
        received = self.mqtt.async_subscribe.call_args.args[2]
        received(Obj(topic=f"ha_network_center/agent/{OFFICE}/found/sweep", payload=b"{}"))
        received(Obj(topic=f"ha_network_center/agent/{OFFICE}/config/set", payload=b"{}"))
        self.hub.take.assert_called_once_with(self.link, OFFICE, "found/sweep", b"{}")
        stop = self.mqtt.async_subscribe.return_value
        await self.link.close()
        await self.link.close()
        stop.assert_called_once()

    async def test_orders_and_the_end_of_an_agent_stay_under_its_own_topics(self):
        await self.link.send(OFFICE, "config", "{}")
        await self.link.clear(OFFICE)
        published = [call.args[2] for call in self.hass.services.async_call.await_args_list]
        self.assertEqual(published[0], {"topic": f"ha_network_center/agent/{OFFICE}/config/set", "payload": "{}", "qos": 1, "retain": False})
        self.assertTrue(all(item["retain"] and item["payload"] == "" for item in published[1:]))
        self.assertEqual((published[1]["topic"].rsplit("/", 2)[1:], published[-1]["topic"].rsplit("/", 1)[1]), (["found", "sweep"], "status"))
        self.assertEqual(len({item["topic"] for item in published[1:]}), 10)


class Info(TestCase):
    def test_the_bench_writes_what_the_contract_says(self):
        self.assertIn(b'"contract": 1', info())
