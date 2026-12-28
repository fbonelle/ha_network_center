"""The settings of the agents, the rows the panel shows, the commands and the link over MQTT."""

from __future__ import annotations

import asyncio
import json
from ipaddress import ip_address, ip_network
from types import SimpleNamespace as Obj
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from homeassistant.config_entries import ConfigEntryState

from custom_components.ha_network_center.agents import hub as hub_module
from custom_components.ha_network_center.agents.mqtt_link import MqttLink
from custom_components.ha_network_center.agents.places import Place
from custom_components.ha_network_center.agents.settings import AGENTS_LIMIT, read_settings, with_settings, without_agent
from custom_components.ha_network_center.model.models import Node
from custom_components.ha_network_center.model.topology import Topology
from custom_components.ha_network_center.panel import agent_commands
from custom_components.ha_network_center.runtime import agent_watch
from custom_components.ha_network_center.runtime.agent_watch import AgentWatch
from .bench import BOX, CARD, GARAGE, NOW, OFFICE, PHONE, FakeLink, device, found, info, introduce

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
        hass.async_create_task.side_effect = lambda work, _name: asyncio.get_running_loop().create_task(work)
        self.link = FakeLink()
        self.enterContext(patch.object(agent_watch, "MqttLink", return_value=self.link))
        self.enterContext(patch.object(hub_module, "async_track_time_interval"))
        self.store = AsyncMock(async_load=AsyncMock(return_value=None), async_delay_save=MagicMock())
        self.enterContext(patch.object(agent_watch, "direct_store", return_value=self.store))
        self.host, self.neighbours, self.routers = (), {}, {}
        self.watch = AgentWatch(hass, "test", self.published.append, lambda: self.topology, self.arrived, lambda: (self.host, self.neighbours),
                                routers=lambda: self.routers)

    async def asyncSetUp(self):
        await self.watch.start({})

    async def settle(self):
        while self.watch.hub._tasks:
            await asyncio.gather(*self.watch.hub._tasks)


class Watch(WatchCase):
    async def test_an_agent_reads_as_the_panel_shows_it(self):
        introduce(self.watch.hub, self.link, on=("sweep",), functions={"sweep": {"state": "on", "every": 300, "count": 1},
                  "wifi": {"state": "unavailable", "reason": "no_monitor", "listener": CARD, "interface": "wl0"}})
        self.watch.hub.take(self.link, OFFICE, "found/sweep", found(device(10), device(11, PHONE), device(12, None)))
        row = self.published[-1][0]
        self.assertEqual(row["networks"], [{"network": "192.168.7.0/24", "address": "192.168.7.5", "router": "192.168.7.1", "router_mac": BOX,
                                            "router_id": str(ROUTER), "devices": 3}])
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

    async def test_a_listener_its_agent_answers_for_is_not_to_check(self):
        introduce(self.watch.hub, self.link, on=("wifi",))
        self.assertEqual(self.watch.quiet_listeners(), frozenset(), "it listens: what its listener says is what counts")
        introduce(self.watch.hub, self.link)
        self.assertEqual(self.watch.quiet_listeners(), {CARD}, "its listening is off")
        introduce(self.watch.hub, self.link, on=("wifi",))
        self.watch.hub.take(self.link, OFFICE, "status", b"offline")
        self.assertEqual(self.watch.quiet_listeners(), {CARD})
        await self.settle()

    async def test_a_ping_is_read_for_the_equipment_chosen_and_at_its_address(self):
        introduce(self.watch.hub, self.link, on=("ping",))
        node = self.topology.nodes[SERVER]
        self.assertEqual(self.watch.ping(node), [], "nobody chose it")
        self.watch.settings = {OFFICE: {"followed": [str(SERVER)]}}
        self.assertEqual(self.watch.ping(node), [{"agent": OFFICE, "online": True}], "not asked yet")
        self.watch.hub.take(self.link, OFFICE, "found/ping", found({"ip": "192.168.7.20", "at": NOW, "alive": False}, {"ip": "192.168.7.21", "at": NOW, "alive": True}))
        self.assertEqual(self.watch.ping(node), [{"agent": OFFICE, "online": True, "at": NOW, "alive": False}])
        self.watch.settings = {OFFICE: {"followed": [str(SERVER)], "functions": ["sweep"]}}
        self.assertEqual(self.watch.ping(node), [], "its ping was turned off")
        await self.settle()

    async def test_two_homes_of_the_same_addresses_keep_each_its_ping(self):
        """The agent of here and the one of a second home both have 192.168.7.0/24: neither follows what stands on the network of the other."""
        there = "02:00:5e:00:bb:09"
        far, bulb, lamp, plug, probe = (UUID(int=number) for number in range(10, 15))
        nodes = (Node(ROUTER, "Demo router", node_type="router", mac_addresses=(BOX,), ip=ip_address("192.168.7.1")),
                 Node(SERVER, "Demo server", ip=ip_address("192.168.7.20"), parent_id=ROUTER),
                 Node(far, "Second home", node_type="router", mac_addresses=(there,), ip=ip_address("192.168.7.1")),
                 # Its access point stands between it and its router.
                 Node(bulb, "Bulb", ip=ip_address("192.168.7.20"), parent_id=UUID(int=15)),
                 Node(UUID(int=15), "Access point", node_type="router", parent_id=far),
                 Node(lamp, "Lamp", ip=ip_address("192.168.7.21"), assigned_router_id=far),
                 Node(plug, "Plug", ip=ip_address("192.168.7.22")), Node(probe, "Probe", ip=ip_address("192.168.7.23"), mac_addresses=(PHONE,)))
        self.topology = Topology(nodes)
        self.host, self.neighbours = (ip_network("192.168.7.0/24"),), {"192.168.7.1": BOX}
        remote = FakeLink()
        network = {"interface": "eth0", "network": "192.168.7.0/24", "address": "192.168.7.5", "router": "192.168.7.1", "router_mac": there}
        introduce(self.watch.hub, self.link, OFFICE, on=("ping",))
        introduce(self.watch.hub, remote, GARAGE, on=("ping",), name="Garage", networks=[network])
        everybody = {node.node_id: str(node.node_id) for node in nodes}
        self.watch.settings = {key: {"followed": list(everybody.values()), "functions": ["ping"]} for key in (OFFICE, GARAGE)}

        def reached() -> dict[str, set[UUID]]:
            rows = {row["id"]: set(row.get("same_addresses", ())) for row in self.watch.rows()}
            return {key: {node.node_id for node in nodes if node.ip and str(node.node_id) not in same} for key, same in rows.items()}

        # One that says nothing of itself has an address of here.
        self.assertEqual(reached(), {OFFICE: {ROUTER, SERVER, plug, probe}, GARAGE: {far, bulb, lamp}})
        orders = [self.watch.followed(self.watch.hub.agents[key]) for key in (OFFICE, GARAGE)]
        self.assertEqual(orders, [("192.168.7.1", "192.168.7.20", "192.168.7.22", "192.168.7.23"), ("192.168.7.1", "192.168.7.20", "192.168.7.21")])
        # The agent of the second home saw one of them, and the last refresh read the network of another.
        self.watch.hub.take(remote, GARAGE, "found/sweep", found(device(23, PHONE)))
        self.routers[plug] = str(far)
        self.assertEqual(reached(), {OFFICE: {ROUTER, SERVER}, GARAGE: {far, bulb, lamp, plug, probe}})
        # What answers at the same address there is no answer of the server of here.
        self.watch.hub.take(remote, GARAGE, "found/ping", found({"ip": "192.168.7.20", "alive": True, "at": NOW}))
        self.assertEqual(self.watch.ping(self.topology.nodes[SERVER]), [{"agent": OFFICE, "online": True}])
        self.assertEqual(self.watch.ping(self.topology.nodes[bulb]), [{"agent": GARAGE, "online": True, "at": NOW, "alive": True}])

    async def test_an_agent_on_a_network_nobody_knows_follows_nothing_of_here(self):
        self.host, self.neighbours = (ip_network("192.168.7.0/24"),), {"192.168.7.1": BOX}
        self.topology = Topology((Node(ROUTER, "Demo router", node_type="router", mac_addresses=(BOX,)), Node(SERVER, "Demo server", ip=ip_address("192.168.7.20"))))
        introduce(self.watch.hub, self.link, networks=[{"interface": "eth0", "network": "192.168.7.0/24", "address": "192.168.7.5", "router": "192.168.7.1",
                                                        "router_mac": "02:00:5e:00:bb:09"}])
        self.assertEqual(self.watch.rows()[0]["same_addresses"], [str(SERVER)])
        # The addresses of that network are none of here: a record at one of them stands there.
        self.host = (ip_network("192.168.1.0/24"),)
        self.assertNotIn("same_addresses", self.watch.rows()[0])

    async def test_what_the_agents_found_is_read_once_until_something_changes(self):
        introduce(self.watch.hub, self.link, on=("sweep",))
        with patch.object(self.watch, "_now", return_value=NOW) as clock:
            read = self.watch.findings()
            clock.return_value = NOW + 20
            self.assertIs(self.watch.findings(), read, "a refresh asks for it every few seconds")
            for change in (lambda: setattr(clock, "return_value", NOW + 31), lambda: setattr(clock, "return_value", NOW - 5),
                           lambda: setattr(self.link, "connected", False), lambda: setattr(self.link, "connected", True),
                           lambda: setattr(self, "host", (ip_network("10.7.0.0/24"),)),
                           lambda: self.watch.hub.take(self.link, OFFICE, "found/sweep", found(device(10)))):
                change()
                again = self.watch.findings()
                self.assertIsNot(again, read)
                self.assertIs(self.watch.findings(), again)
                read = again
        self.watch.hub.take(self.link, OFFICE, "status", b"")
        self.assertIs(self.watch.findings(), self.watch.findings(), "without any agent too")
        await self.settle()

    async def test_a_box_replaced_by_another_at_its_address_makes_no_new_network(self):
        introduce(self.watch.hub, self.link)
        self.host, self.neighbours = (ip_network("192.168.7.0/24"),), {"192.168.7.1": BOX}
        network = self.watch.hub.agents[OFFICE].info.networks[0]
        self.assertEqual(self.watch.place(OFFICE, network), Place(router_id=str(ROUTER)))
        # The agent sees the new box first: nothing was read here since.
        changed = "02:00:5e:00:bb:77"
        said = json.loads(info())
        said["networks"][0]["router_mac"] = changed
        self.watch.hub.take(self.link, OFFICE, "info", json.dumps(said).encode())
        network = self.watch.hub.agents[OFFICE].info.networks[0]
        self.assertEqual(self.watch.place(OFFICE, network), Place(router_id=str(ROUTER)))
        self.neighbours = {"192.168.7.1": changed}
        self.assertIsNone(self.watch.place(OFFICE, network).site, "read here too, it is the box of here")
        # An agent carried behind another box of the same addresses: the next reading of here says so.
        said["networks"][0]["router_mac"] = "02:00:5e:00:bb:78"
        self.watch.hub.take(self.link, OFFICE, "info", json.dumps(said).encode())
        network = self.watch.hub.agents[OFFICE].info.networks[0]
        self.assertIsNone(self.watch.place(OFFICE, network).site)
        self.neighbours = {"192.168.7.1": changed}
        self.assertEqual(self.watch.place(OFFICE, network), Place("02:00:5e:00:bb:78", None, True))
        await self.settle()

    async def test_nothing_is_published_after_the_end(self):
        await self.watch.close()
        count = len(self.published)
        self.watch.publish()
        self.assertEqual(len(self.published), count)


class Commands(WatchCase):
    def setUp(self):
        super().setUp()
        nodes = [{"node_id": str(node.node_id), "name": node.name, "node_type": node.node_type, "mac_addresses": list(node.mac_addresses),
                  **({"ip": str(node.ip)} if node.ip else {})} for node in self.topology.nodes.values()]
        self.entry = Obj(entry_id="test", options={}, data={"nodes": nodes, "observer_id": None}, state=ConfigEntryState.LOADED,
                         runtime_data=Obj(agent_watch=self.watch, topology=self.topology, observer_id=None, last_answer={SERVER: 5.0}))
        self.entry.runtime_data.update_topology = self.take

        def save(entry, *, options=None, data=None):
            entry.options = entry.options if options is None else options
            entry.data = entry.data if data is None else data

        self.hass = Obj(config_entries=Obj(async_entries=lambda _domain: [self.entry], async_update_entry=save))
        self.target = MagicMock()
        self.target.user.is_admin = True

    def take(self, topology, _observer):
        """The tree of the runtime, once a command changed it."""
        self.topology = self.entry.runtime_data.topology = topology

    async def ask(self, command, **message):
        self.target.reset_mock()
        # The function behind the decorators of Home Assistant, which run it in a task of their own.
        await command.__wrapped__.__wrapped__(self.hass, self.target, {"id": 1, **message}) if hasattr(command.__wrapped__, "__wrapped__") \
            else await command.__wrapped__(self.hass, self.target, {"id": 1, **message})
        return [call.args[1] for call in self.target.send_error.call_args_list]

    async def test_the_broker_a_new_agent_is_told_is_read_when_it_is_asked(self):
        proposed = {"host": "192.0.2.10", "port": 1883, "tls": False}
        with patch.object(agent_commands, "home_broker", AsyncMock(return_value=proposed)) as read:
            self.assertEqual(await self.ask(agent_commands.agent_broker), [])
        read.assert_awaited_once_with(self.hass)
        self.target.send_result.assert_called_once_with(1, proposed)

    async def test_a_function_is_turned_on_and_off_alone(self):
        introduce(self.watch.hub, self.link, on=("sweep",))
        await self.settle()
        self.assertEqual(await self.ask(agent_commands.set_agent_function, agent_id=OFFICE, function="mdns", on=True), [])
        self.assertEqual(self.entry.options, {"agents": {OFFICE: {"functions": ["sweep", "mdns"]}}})
        self.assertEqual(self.link.sent[-1], (OFFICE, "config", '{"functions":["mdns","sweep"],"followed":[]}'))
        self.assertTrue(self.target.send_result.call_args.args[1]["agents"][0]["functions"]["mdns"]["on"])
        await self.ask(agent_commands.set_agent_function, agent_id=OFFICE, function="sweep", on=False)
        self.assertEqual(self.entry.options["agents"][OFFICE], {"functions": ["mdns"]})

    async def test_an_agent_is_named_and_set(self):
        own = {"log_level": "INFO", "sweep_every": 300, "ping_every": 60, "ask_every": 86_400}
        introduce(self.watch.hub, self.link, on=("sweep",), settings=own)
        self.assertEqual(self.watch.rows()[0]["settings"], {key: {"value": own[key], "own": own[key]} for key in ("log_level", "sweep_every", "ping_every")})
        self.assertEqual(await self.ask(agent_commands.set_agent_settings, agent_id=OFFICE, name="  Attic \n agent ", values={"sweep_every": 900}), [])
        self.assertEqual(self.entry.options, {"agents": {OFFICE: {"name": "Attic agent", "values": {"sweep_every": 900}}}})
        # What it runs stays as it said, and the interrogation cycle goes with what is set.
        self.assertEqual(self.link.sent[-1], (OFFICE, "config", '{"functions":["sweep"],"followed":[],"settings":{"ask_every":86400,"sweep_every":900}}'))
        row = self.target.send_result.call_args.args[1]["agents"][0]
        self.assertEqual((row["name"], row["own_name"], row["settings"]["sweep_every"]), ("Attic agent", "Office", {"value": 900, "own": 300}))
        self.assertEqual(self.watch.listener_name(CARD), "Attic agent")
        await self.ask(agent_commands.set_agent_settings, agent_id=OFFICE, values={"log_level": "DEBUG"})
        self.assertEqual(self.entry.options["agents"][OFFICE]["values"], {"sweep_every": 900, "log_level": "DEBUG"}, "one at a time")
        await self.ask(agent_commands.set_agent_settings, agent_id=OFFICE, name=None, values={"log_level": None, "sweep_every": None})
        self.assertEqual(self.entry.options, {"agents": {OFFICE: {}}}, "back to its own")
        self.assertNotIn("own_name", self.watch.rows()[0])
        await self.ask(agent_commands.set_agent_settings, agent_id=OFFICE, name="Office")
        self.assertEqual(self.entry.options, {"agents": {OFFICE: {}}}, "the name it has already is none given to it")
        # The cycle an administrator changes is asked of it too.
        await self.watch.apply({**self.entry.options, "probe_interval_hours": 6})
        self.assertIn('"ask_every":21600', self.link.sent[-1][2])
        for agent_id, values in ((GARAGE, {}), (OFFICE, {"wifi_dwell_ms": 250})):
            self.assertEqual(await self.ask(agent_commands.set_agent_settings, agent_id=agent_id, values=values), ["not_found"])
        await self.settle()

    async def test_a_client_is_away_after_the_longest_delay_a_listener_is_given(self):
        self.assertEqual(self.watch.wifi_away_delay(), 900.0, "a listener that runs in no agent says none: the usual one")
        introduce(self.watch.hub, self.link, on=("wifi",), settings={"log_level": "INFO", "wifi_away_after": 1_800})
        self.assertEqual(self.watch.wifi_away_delay(), 1_800.0, "its own")
        await self.ask(agent_commands.set_agent_settings, agent_id=OFFICE, values={"wifi_away_after": 3_600})
        await self.watch.apply(self.entry.options)
        self.assertEqual(self.watch.wifi_away_delay(), 3_600.0, "the one decided here")
        await self.ask(agent_commands.set_agent_settings, agent_id=OFFICE, values={"wifi_away_after": 60})
        await self.watch.apply(self.entry.options)
        self.assertEqual(self.watch.wifi_away_delay(), 900.0, "never under the usual one, which another listener may have")
        await self.settle()

    async def test_what_is_no_key_calls_nobody_and_is_written_nowhere(self):
        """Home Assistant logs the value a schema refuses: the schema takes whatever is sent as a key, and the command refuses it."""
        schema = agent_commands.connect_agent._ws_schema
        message = {"id": 1, "type": "ha_network_center/connect_agent", "address": "192.168.7.20", "port": 8765}
        secret = "S3cret-" * 30
        wrong = (secret, "short", "", "é" * 43, "A" * 42 + "=", 5, None, [secret], {"key": secret}, 1.5, True)
        self.watch.connect = AsyncMock(return_value=None)
        with self.assertLogs("custom_components.ha_network_center", "INFO") as logs:
            for key in wrong:
                schema({**message, "key": key})
                self.assertEqual(await self.ask(agent_commands.connect_agent, address="192.168.7.20", port=8765, key=key), ["refused"], repr(key)[:20])
        self.watch.connect.assert_not_awaited()
        self.assertEqual({record.getMessage() for record in logs.records}, {"Direct connection refused: reason=refused"})
        # A key that is one is tried, at an address the Internet cannot reach only.
        key = agent_commands.new_key()
        self.assertEqual(await self.ask(agent_commands.connect_agent, address="8.8.8.8", port=8765, key=key), ["invalid_address"])
        self.watch.connect.assert_not_awaited()
        self.assertEqual(await self.ask(agent_commands.connect_agent, address="192.168.7.20", port=8765, key=key, agent_id=OFFICE), [])
        target, agent_id = self.watch.connect.await_args.args
        self.assertEqual((target.address, target.port, target.key, agent_id, key in repr(target)), ("192.168.7.20", 8765, key, OFFICE, False))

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
        self.entry.options = {**with_settings({"other": 1}, OFFICE, functions=[]), "agent_networks_left": [f"{OFFICE}/10.1.0.0/24"]}
        self.assertEqual(await self.ask(agent_commands.remove_agent, agent_id=OFFICE), ["in_use"], "one that runs would come back at once")
        self.watch.hub.take(self.link, OFFICE, "status", b"offline")
        self.link.error = OSError("private")
        with self.assertLogs(hub_module.__name__, "WARNING"):
            self.assertEqual(await self.ask(agent_commands.remove_agent, agent_id=OFFICE), ["unavailable"])
        self.link.error = None
        with patch.object(agent_watch, "withdraw_listener", AsyncMock(return_value=False)) as withdrawn:
            self.assertEqual(await self.ask(agent_commands.remove_agent, agent_id=OFFICE), ["unavailable"], "its listener is still on the broker")
        withdrawn.assert_awaited_once_with(self.watch.hass, CARD)
        self.assertEqual(await self.ask(agent_commands.remove_agent, agent_id=OFFICE), [])
        self.assertEqual((self.entry.options, self.link.cleared), ({"other": 1}, [OFFICE]))
        await self.settle()

    async def test_the_equipment_a_ping_follows_is_chosen_once_for_two_windows(self):
        introduce(self.watch.hub, self.link, on=("ping",))
        chosen = [str(SERVER)]
        self.assertEqual(await self.ask(agent_commands.set_agent_followed, agent_id=OFFICE, node_ids=chosen, previous=[]), [])
        self.assertEqual(self.entry.options, {"agents": {OFFICE: {"followed": chosen}}})
        self.assertEqual(self.link.sent[-1], (OFFICE, "config", '{"functions":["ping"],"followed":["192.168.7.20"]}'))
        self.assertEqual(self.entry.runtime_data.last_answer, {}, "what another source answered says nothing of a ping")
        for refused, message in (("settings_changed", {"node_ids": [], "previous": []}), ("not_found", {"node_ids": [str(UUID(int=9))], "previous": chosen}),
                                 ("not_found", {"agent_id": GARAGE, "node_ids": [], "previous": []})):
            self.assertEqual(await self.ask(agent_commands.set_agent_followed, **{"agent_id": OFFICE, **message}), [refused])
        self.entry.runtime_data.last_answer = {SERVER: 5.0}
        self.assertEqual(await self.ask(agent_commands.set_agent_followed, agent_id=OFFICE, node_ids=chosen, previous=chosen), [])
        self.assertEqual(self.entry.runtime_data.last_answer, {SERVER: 5.0}, "one already followed keeps what its ping answered")
        await self.settle()

    async def elsewhere(self, **given):
        """An agent on a network of the same addresses as Home Assistant's, behind another router."""
        self.topology.nodes[ROUTER] = Node(ROUTER, "Demo router", node_type="router", mac_addresses=(PHONE,))
        self.entry.data["nodes"][0]["mac_addresses"] = [PHONE]
        self.host = (ip_network("192.168.7.0/24"),) if given.pop("same", True) else (ip_network("10.7.0.0/24"),)
        self.neighbours = {"192.168.7.1": PHONE}
        introduce(self.watch.hub, self.link, **given)
        await self.settle()

    async def test_a_new_router_takes_the_network_of_the_agent(self):
        await self.elsewhere()
        self.watch.hub.take(self.link, OFFICE, "found/upnp", found(device(1, BOX, model="Demo Box 5")))
        self.assertTrue(self.watch.rows()[0]["networks"][0]["unknown"])
        with patch.object(agent_commands, "record_change") as told:
            self.assertEqual(await self.ask(agent_commands.answer_agent_network, agent_id=OFFICE, network="192.168.7.0/24", answer="router"), [])
        record = self.entry.data["nodes"][-1]
        self.assertEqual({key: record.get(key) for key in ("name", "node_type", "importance", "ip", "mac_addresses", "lan_subnets", "is_root")},
                         {"name": "Demo Box 5", "node_type": "router", "importance": "ignored", "ip": "192.168.7.1", "mac_addresses": [BOX],
                          "lan_subnets": None, "is_root": None}, "the same addresses as here stay with the agent")
        self.assertEqual(told.call_args.args[2], "equipment_added")
        self.assertEqual(self.target.send_result.call_args.args[1], {"node_id": record["node_id"], "name": "Demo Box 5"})
        network = self.watch.rows()[0]["networks"][0]
        self.assertEqual((network["router_id"], network["elsewhere"], network.get("unknown")), (record["node_id"], True, None))
        self.assertEqual(await self.ask(agent_commands.answer_agent_network, agent_id=OFFICE, network="192.168.7.0/24", answer="skip"), ["not_found"],
                         "the question no longer stands")

    async def test_a_long_name_an_agent_read_is_cut_to_what_a_record_holds(self):
        await self.elsewhere()
        self.watch.hub.take(self.link, OFFICE, "found/upnp", found(device(1, BOX, model="Demo Box " + "5" * 150)))
        with patch.object(agent_commands, "record_change"):
            self.assertEqual(await self.ask(agent_commands.answer_agent_network, agent_id=OFFICE, network="192.168.7.0/24", answer="router"), [])
        self.assertEqual(self.entry.data["nodes"][-1]["name"], "Demo Box " + "5" * 111)

    async def test_another_place_is_a_gateway_at_the_top_and_its_own_addresses_are_declared(self):
        await self.elsewhere(same=False)
        with patch.object(agent_commands, "record_change"):
            await self.ask(agent_commands.answer_agent_network, agent_id=OFFICE, network="192.168.7.0/24", answer="place", name="Holiday home")
        record = self.entry.data["nodes"][-1]
        self.assertEqual((record["name"], record["node_type"], record["is_root"], record["lan_subnets"]), ("Holiday home", "gateway", True, "192.168.7.0/24"))

    async def test_a_known_router_gets_the_address_the_agent_reads(self):
        await self.elsewhere()
        ask = {"agent_id": OFFICE, "network": "192.168.7.0/24", "answer": "known"}
        self.assertEqual(await self.ask(agent_commands.answer_agent_network, **ask), ["not_found"])
        self.assertEqual(await self.ask(agent_commands.answer_agent_network, **ask, node_id=str(SERVER)), ["not_found"], "a server owns no network")
        self.assertEqual(await self.ask(agent_commands.answer_agent_network, **ask, node_id=str(ROUTER)), [])
        self.assertEqual(self.entry.data["nodes"][0]["mac_addresses"], [PHONE, BOX])
        self.assertEqual(len(self.entry.data["nodes"]), 2)

    async def test_what_the_tree_refuses_or_another_record_holds_writes_nothing(self):
        await self.elsewhere()
        ask = {"agent_id": OFFICE, "network": "192.168.7.0/24", "answer": "router"}
        before = dict(self.entry.data)
        self.entry.data["nodes"][1]["mac_addresses"] = [BOX]
        self.assertEqual(await self.ask(agent_commands.answer_agent_network, **ask), ["in_use"])
        self.entry.data["nodes"][1]["mac_addresses"] = []
        with patch.object(agent_commands, "parse_nodes", side_effect=ValueError("private")), self.assertLogs(agent_commands.__name__, "WARNING") as logs:
            self.assertEqual(await self.ask(agent_commands.answer_agent_network, **ask), ["invalid_topology"])
        self.assertNotIn("private", "".join(logs.output))
        self.assertEqual(self.entry.data, before)
        for changed in ({"agent_id": GARAGE}, {"network": "10.1.0.0/24"}):
            self.assertEqual(await self.ask(agent_commands.answer_agent_network, **{**ask, **changed}), ["not_found"])

    async def test_a_network_nobody_knows_is_asked_no_more(self):
        await self.elsewhere()
        await self.ask(agent_commands.answer_agent_network, agent_id=OFFICE, network="192.168.7.0/24", answer="skip")
        self.assertEqual(self.entry.options, {"agent_networks_left": [BOX]})
        network = self.watch.rows()[0]["networks"][0]
        self.assertEqual((network["elsewhere"], network.get("unknown"), network.get("router_id")), (True, None, None))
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
        received(Obj(topic=f"ha_network_center/agent/{OFFICE}/found/sweep", payload=b"{}", retain=True))
        received(Obj(topic=f"ha_network_center/agent/{OFFICE}/config/set", payload=b"{}", retain=False))
        self.hub.take.assert_called_once_with(self.link, OFFICE, "found/sweep", b"{}", live=False)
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
