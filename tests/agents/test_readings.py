"""What the agents found, where the integration reads it: the inventory, the presence of an equipment and its names."""

from __future__ import annotations

import time
from ipaddress import ip_network
from types import SimpleNamespace as Obj
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from homeassistant.core import CoreState

from custom_components.ha_network_center.addresses.address_readings import followed_addresses, released_addresses
from custom_components.ha_network_center.addresses.address_sweep import unknown_devices
from custom_components.ha_network_center.addresses.probe_runner import ProbeRunner, probe_key
from custom_components.ha_network_center.agents.findings import Findings
from custom_components.ha_network_center.agents.hub import AgentHub
from custom_components.ha_network_center.agents.places import Place
from custom_components.ha_network_center.inventory.network_inventory import (
    LAST_KNOWN, NETWORK, fill_from_evidence, inventory_rows, preview,
)
from custom_components.ha_network_center.model.models import Node
from custom_components.ha_network_center.runtime import inventory_monitor
from custom_components.ha_network_center.runtime.inventory_monitor import InventoryMonitor
from custom_components.ha_network_center.sources.presence import read_agent_ping, read_trackers, silence, tracker_silence
from .bench import ALONE, BOX, GARAGE, NOW, OFFICE, PHONE, PRINTER, FakeLink, device, found, introduce

NODE, ROUTER = UUID(int=1), UUID(int=2)


class ReadingCase(TestCase):
    def setUp(self):
        self.now = time.time()
        self.link = FakeLink()
        hass = MagicMock()
        hass.async_create_task.side_effect = lambda work, _name: work.close()
        self.hub = AgentHub(hass, lambda: None, lambda: None, lambda _agent: None, lambda: self.now)
        self.watch = Obj(hub=self.hub, direct_listeners=tuple, findings=lambda: Findings(self.hub.agents.values(), self.now))

    def says(self, agent_id=OFFICE, **functions):
        for function, devices in functions.items():
            self.hub.take(self.link, agent_id, f"found/{function}", found(*devices))


class Inventory(ReadingCase):
    def setUp(self):
        super().setUp()
        self.entry = Obj(data={"nodes": [{"node_id": str(NODE), "name": "Demo printer", "mac_addresses": [PRINTER]}]}, options={},
                         runtime_data=Obj(agent_watch=self.watch))
        self.hass = Obj(config=Obj(components=set()), states=Obj(get=lambda key: None))
        module = "custom_components.ha_network_center.inventory.network_inventory"
        self.enterContext(patch(f"{module}.dr.async_get", return_value=Obj(child_devices=[], devices=[])))
        self.enterContext(patch(f"{module}.er.async_get", return_value=Obj(entities={})))
        self.enterContext(patch(f"{module}.er.async_entries_for_device", return_value=[]))

    def test_a_device_joins_its_record_and_an_unknown_one_waits_for_an_answer(self):
        introduce(self.hub, self.link, networks=ALONE, on=("sweep",), at=self.now)
        self.says(sweep=[device(10, at=self.now), device(11, PHONE, self.now - 5)], dhcp=[device(11, PHONE, self.now - 5, hostname="demo-phone")])
        rows = {row["key"]: row for row in preview(self.hass, self.entry)["rows"]}
        printer, phone = rows[str(NODE)], rows["mac:" + PHONE]
        self.assertEqual((printer["sources"], printer["ips"], printer["ip_sources"], printer["agents"]),
                         (["topology", "agent"], ["192.168.7.10"], {"192.168.7.10": ["agent"]}, [OFFICE]))
        self.assertEqual((phone["policy"], phone["name"], phone["sources"]), ("review", "demo-phone", ["agent"]))
        self.assertIn(("hostname", "demo-phone", "dhcp"), [(fact["field"], fact["value"], fact["source"]) for fact in phone["identity"]])

    def test_what_an_agent_remembers_is_the_last_address_and_no_new_device(self):
        introduce(self.hub, self.link, networks=ALONE, on=("sweep",), at=self.now)
        self.says(sweep=[device(10, at=self.now - 7200), device(11, PHONE, self.now - 90000)])
        rows = inventory_rows(self.hass, self.entry)
        self.assertEqual(set(rows), {str(NODE)}, "one nobody has seen for a day is not there to be sorted")
        self.assertEqual(rows[str(NODE)]["ip_rank"], {"192.168.7.10": LAST_KNOWN})
        self.assertNotIn("located_at", rows[str(NODE)])

    def test_two_agents_that_see_one_device_make_one_line(self):
        introduce(self.hub, self.link, networks=ALONE)
        introduce(self.hub, self.link, GARAGE, networks=ALONE)
        tokens = []
        for agent in (OFFICE, GARAGE):
            self.says(agent, sweep=[device(11, PHONE, self.now)])
            tokens.append(preview(self.hass, self.entry)["token"])
        rows = inventory_rows(self.hass, self.entry)
        self.assertEqual(rows["mac:" + PHONE]["agents"], [OFFICE, GARAGE])
        self.assertEqual(rows["mac:" + PHONE]["seen_now"], ["agent"])
        self.assertEqual(*tokens, "another agent that sees the device refuses no answer about it")

    def elsewhere(self, router_id=None):
        """The network of an agent is another one, of the same addresses."""
        site = Place(router_id or BOX, router_id, router_id is None)
        self.watch.findings = lambda: Findings(self.hub.agents.values(), self.now, lambda _agent, _network: site)
        introduce(self.hub, self.link, on=("sweep",), at=self.now)

    def test_a_device_that_went_from_one_network_to_another_is_where_it_was_seen_last(self):
        """Two networks of the same addresses, where the device took the same one: each agent still names it."""
        former, latest = Place("former", str(NODE)), Place("latest", str(ROUTER))
        self.watch.findings = lambda: Findings(self.hub.agents.values(), self.now, lambda agent, _network: latest if agent == OFFICE else former)
        for agent, last in ((OFFICE, 10), (GARAGE, 300)):
            introduce(self.hub, self.link, agent, on=("sweep",), at=self.now)
            self.says(agent, sweep=[device(10, PHONE, self.now - last)])
        for gone in (False, True):
            with self.subTest("the agent it left is away" if gone else "both agents are there"):
                if gone:
                    self.hub.take(self.link, GARAGE, "status", b"offline")
                phone = inventory_rows(self.hass, self.entry)["mac:" + PHONE]
                self.assertEqual((phone["ip_sites"], phone["network_router"], phone["ips"]), ({"192.168.7.10": "latest"}, str(ROUTER), ["192.168.7.10"]))

    def test_two_devices_at_one_address_of_two_networks_are_no_conflict(self):
        self.elsewhere(str(ROUTER))
        self.says(sweep=[device(10, PHONE, self.now)])
        neighbors = [(PRINTER, "192.168.7.10")]
        rows = {row["key"]: row for row in preview(self.hass, self.entry, neighbors)["rows"]}
        printer, phone = rows[str(NODE)], rows["mac:" + PHONE]
        self.assertEqual((printer["ips"], printer["ip_conflict"], phone["ips"], phone["ip_conflict"]), (["192.168.7.10"], False, ["192.168.7.10"], False))
        self.assertEqual((printer["ip_sites"], phone["ip_sites"], phone["network_router"]), ({}, {"192.168.7.10": str(ROUTER)}, str(ROUTER)))
        records = {str(NODE): {"ip": "192.168.7.10", "mac_addresses": [PRINTER]}}
        self.assertEqual(followed_addresses([printer, {**phone, "node": "other", "policy": "monitor"}], {**records, "other": {}}),
                         {str(NODE): ("192.168.7.10", NETWORK, ["arp"]), "other": ("192.168.7.10", NETWORK, ["agent"])}, "each follows its own")
        printer["ips"], printer["ip_rank"], printer["ip_sources"] = [], {}, {}
        self.assertEqual(released_addresses([printer, phone], records), {}, "a device of another network does not take the address of this one")
        self.assertEqual(unknown_devices([phone]), [{"ip": "192.168.7.10", "name": phone["name"], "site": str(ROUTER)}])
        record = {"node_id": "new"}
        fill_from_evidence(self.hass, self.entry, phone, record)
        self.assertEqual((record["assigned_router_id"], record["ip"]), (str(ROUTER), "192.168.7.10"))
        kept = {"node_id": "new", "parent_id": "switch"}
        fill_from_evidence(self.hass, self.entry, phone, kept)
        self.assertNotIn("assigned_router_id", kept, "a declared place is not replaced")

    def test_a_device_seen_on_both_networks_keeps_the_address_of_here(self):
        self.elsewhere()
        self.says(sweep=[device(10, PRINTER, self.now), device(12, PRINTER, self.now - 9)])
        row = inventory_rows(self.hass, self.entry, [(PRINTER, "192.168.7.10")])[str(NODE)]
        self.assertEqual((row["ip_sites"], row.get("network_router"), row["ips"]), ({}, None, ["192.168.7.10"]))
        row = inventory_rows(self.hass, self.entry)[str(NODE)]
        self.assertEqual(row["ips"], ["192.168.7.10", "192.168.7.12"], "without an address here, those of there are its own")

    def test_a_probe_and_a_name_server_ask_nothing_of_an_address_of_another_network(self):
        self.elsewhere()
        self.says(sweep=[device(10, PRINTER, self.now)])
        self.assertEqual(self.watch.findings().elsewhere([PRINTER]), Place(BOX, None, True))
        self.assertIsNone(self.watch.findings().elsewhere([PHONE]))
        row = inventory_rows(self.hass, self.entry)[str(NODE)]
        asked = {"node_id": "printer"}, [ip_network("192.168.7.0/24")], {"printer": ("192.168.7.10", NETWORK, ["agent"])}
        self.assertIsNone(ProbeRunner.address(row, *asked))
        row["ip_sites"] = {}
        self.assertEqual(ProbeRunner.address(row, *asked), "192.168.7.10")

    def test_an_agent_that_is_away_gives_no_address_of_now(self):
        introduce(self.hub, self.link, networks=ALONE)
        self.says(sweep=[device(10, at=self.now)])
        self.hub.take(self.link, OFFICE, "status", b"offline")
        row = inventory_rows(self.hass, self.entry)[str(NODE)]
        self.assertEqual(row["ip_rank"], {"192.168.7.10": LAST_KNOWN})
        self.assertNotIn("located_at", row)

    def test_without_a_runtime_nor_agents_nothing_changes(self):
        self.assertEqual(inventory_rows(self.hass, self.entry)[str(NODE)]["sources"], ["topology"])
        self.entry.runtime_data = None
        self.assertEqual(inventory_rows(self.hass, self.entry)[str(NODE)]["agents"], [])

    def test_the_names_an_agent_read_stand_beside_those_of_the_integration(self):
        introduce(self.hub, self.link, networks=ALONE)
        self.says(names=[device(10, at=self.now, netbios="PRN01")])
        runner = MagicMock(entry=self.entry, results={probe_key([PRINTER]): {"mdns": {"name": "printer", "at": 5}}})
        self.assertEqual(set(ProbeRunner.results_for(runner, [PRINTER])), {"mdns", "netbios"})
        self.assertEqual(ProbeRunner.results_for(runner, [PHONE]), {})


class Presence(ReadingCase):
    def read(self, **node):
        record = Node(NODE, "Demo printer", mac_addresses=(PRINTER,), **node)
        said = Findings(self.hub.agents.values(), self.now).presence(record.mac_addresses)
        return read_trackers(record, Obj(get=lambda _: None, disabled=()), Obj(async_get=lambda _: None), self.now, (), said)

    def test_a_sweep_that_finds_an_equipment_says_it_is_there(self):
        introduce(self.hub, self.link, networks=ALONE, on=("sweep",), at=self.now)
        self.says(sweep=[device(10, at=self.now)])
        observation, listed = self.read()
        self.assertTrue(observation.reachable)
        self.assertEqual((observation.entity_id, listed[0]["agent"], listed[0]["decides"]), (None, OFFICE, True))
        self.says(sweep=[device(10, at=self.now - 3000)])
        self.assertFalse(self.read()[0].reachable)

    def test_an_agent_that_is_away_is_the_cause_of_the_silence(self):
        introduce(self.hub, self.link, networks=ALONE, on=("sweep",), at=self.now)
        self.says(sweep=[device(10, at=self.now)])
        self.hub.take(self.link, OFFICE, "status", b"offline")
        observation, listed = self.read()
        self.assertIsNone(observation)
        self.assertEqual(silence(tracker_silence(listed, self.now)), {"cause": "agent", "provider": "agent", "source": f"agent:{OFFICE}"})

    def test_an_equipment_with_a_presence_of_its_own_is_not_judged_by_an_agent(self):
        introduce(self.hub, self.link, networks=ALONE, on=("sweep",), at=self.now)
        self.says(sweep=[device(10, at=self.now)])
        self.assertEqual(self.read(state_entity="binary_sensor.printer"), (None, []))


class Soon(IsolatedAsyncioTestCase):
    async def test_a_new_device_calls_one_scan_when_the_discovery_is_automatic(self):
        entry = Obj(entry_id="test", options={"automatic_discovery": True}, runtime_data=Obj(agent_watch=Obj(forget=AsyncMock(return_value=False))))
        with patch.object(inventory_monitor, "history_store"), patch.object(inventory_monitor, "async_call_later") as later:
            monitor = InventoryMonitor(MagicMock(), entry)
            monitor.tick = AsyncMock()
            monitor.look_soon()
            monitor.look_soon()
            later.assert_called_once()
            await later.call_args.args[2](NOW)
            monitor.tick.assert_awaited_once()
            monitor.look_soon()
            self.assertEqual(later.call_count, 2)
            monitor.cancel_soon = None
            entry.options = {}
            monitor.look_soon()
            self.assertEqual(later.call_count, 2, "a discovery that is not automatic waits to be asked")
            entry.options = {"automatic_discovery": True}
            for state in (CoreState.not_running, CoreState.starting):
                monitor.hass.state = state
                monitor.look_soon()
            self.assertEqual(later.call_count, 2, "the scan of the start comes once every integration gave its entities back")
            monitor.hass.state = CoreState.running
            monitor.look_soon()
            self.assertEqual(later.call_count, 3)
            with patch.object(inventory_monitor, "forget_clients", AsyncMock(return_value=True)) as listeners:
                self.assertFalse(await monitor.forget_heard({PRINTER}), "one agent is still to be told")
            listeners.assert_awaited_once()
            entry.runtime_data.agent_watch.forget.assert_awaited_once_with({PRINTER})


class Ping(TestCase):
    """The ping of an agent stands for the presence entity of a record that has none."""

    def judge(self, *said, before=True, **node):
        record = Node(NODE, "Demo printer", mac_addresses=(PRINTER,), **node)
        observation, diagnostic = read_agent_ping(record, said, before, NOW, 300)
        return None if observation is None else observation.reachable, (diagnostic or {}).get("quality")

    def test_an_answer_is_a_proof_and_a_silence_one_once_the_device_has_answered(self):
        alive, silent = ({"agent": OFFICE, "online": True, "at": NOW - 20, "alive": answers} for answers in (True, False))
        self.assertEqual(self.judge(alive, before=False), (True, "observed"))
        self.assertEqual(self.judge(silent), (False, "observed"))
        self.assertEqual(self.judge(silent, before=False), (None, None), "many devices never answer a ping")
        self.assertEqual(self.judge(silent, {**alive, "agent": GARAGE, "at": NOW - 60}), (True, "observed"), "one agent that reaches it is enough")

    def test_nothing_is_said_without_a_recent_reading(self):
        old = {"agent": OFFICE, "online": True, "at": NOW - 900, "alive": True}
        self.assertEqual(self.judge(), (None, None))
        self.assertEqual(self.judge(old), (None, None))
        self.assertEqual(self.judge({"agent": OFFICE, "online": True}), (None, None), "not asked yet")
        self.assertEqual(self.judge({**old, "online": False, "at": NOW}), (None, "agent_offline"))
        self.assertEqual(self.judge({**old, "online": False}, before=False), (None, None))
        self.assertEqual(self.judge({**old, "at": NOW}, state_entity="binary_sensor.printer"), (None, None), "its own presence entity decides")
