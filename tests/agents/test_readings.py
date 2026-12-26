"""What the agents found, where the integration reads it: the inventory, the presence of an equipment and its names."""

from __future__ import annotations

import time
from types import SimpleNamespace as Obj
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from custom_components.ha_network_center.addresses.probe_runner import ProbeRunner, probe_key
from custom_components.ha_network_center.agents.findings import Findings
from custom_components.ha_network_center.agents.hub import AgentHub
from custom_components.ha_network_center.inventory.network_inventory import LAST_KNOWN, inventory_rows, preview
from custom_components.ha_network_center.model.models import Node
from custom_components.ha_network_center.runtime import inventory_monitor
from custom_components.ha_network_center.runtime.inventory_monitor import InventoryMonitor
from custom_components.ha_network_center.sources.presence import read_trackers, silence, tracker_silence
from tests.agents.bench import GARAGE, NOW, OFFICE, PHONE, PRINTER, FakeLink, device, found, introduce

NODE = UUID(int=1)


class ReadingCase(TestCase):
    def setUp(self):
        self.now = time.time()
        self.link = FakeLink()
        hass = MagicMock()
        hass.async_create_task.side_effect = lambda work, _name: work.close()
        self.hub = AgentHub(hass, lambda: None, lambda: None, lambda _agent: None, lambda: self.now)
        self.watch = Obj(hub=self.hub, findings=lambda: Findings(self.hub.agents.values(), self.now))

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
        introduce(self.hub, self.link, networks=[], on=("sweep",), at=self.now)
        self.says(sweep=[device(10, at=self.now), device(11, PHONE, self.now - 5)], dhcp=[device(11, PHONE, self.now - 5, hostname="demo-phone")])
        rows = {row["key"]: row for row in preview(self.hass, self.entry)["rows"]}
        printer, phone = rows[str(NODE)], rows["mac:" + PHONE]
        self.assertEqual((printer["sources"], printer["ips"], printer["ip_sources"], printer["agents"]),
                         (["topology", "agent"], ["192.168.7.10"], {"192.168.7.10": ["agent"]}, [OFFICE]))
        self.assertEqual((phone["policy"], phone["name"], phone["sources"]), ("review", "demo-phone", ["agent"]))
        self.assertIn(("hostname", "demo-phone", "dhcp"), [(fact["field"], fact["value"], fact["source"]) for fact in phone["identity"]])

    def test_what_an_agent_remembers_is_the_last_address_and_no_new_device(self):
        introduce(self.hub, self.link, networks=[], on=("sweep",), at=self.now)
        self.says(sweep=[device(10, at=self.now - 7200), device(11, PHONE, self.now - 90000)])
        rows = inventory_rows(self.hass, self.entry)
        self.assertEqual(set(rows), {str(NODE)}, "one nobody has seen for a day is not there to be sorted")
        self.assertEqual(rows[str(NODE)]["ip_rank"], {"192.168.7.10": LAST_KNOWN})
        self.assertNotIn("located_at", rows[str(NODE)])

    def test_two_agents_that_see_one_device_make_one_line(self):
        introduce(self.hub, self.link, networks=[])
        introduce(self.hub, self.link, GARAGE, networks=[])
        for agent in (OFFICE, GARAGE):
            self.says(agent, sweep=[device(11, PHONE, self.now)])
        rows = inventory_rows(self.hass, self.entry)
        self.assertEqual(rows["mac:" + PHONE]["agents"], [OFFICE, GARAGE])
        self.assertEqual(rows["mac:" + PHONE]["seen_now"], ["agent"])

    def test_an_agent_that_is_away_gives_no_address_of_now(self):
        introduce(self.hub, self.link, networks=[])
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
        introduce(self.hub, self.link, networks=[])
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
        introduce(self.hub, self.link, networks=[], on=("sweep",), at=self.now)
        self.says(sweep=[device(10, at=self.now)])
        observation, listed = self.read()
        self.assertTrue(observation.reachable)
        self.assertEqual((observation.entity_id, listed[0]["agent"], listed[0]["decides"]), (None, OFFICE, True))
        self.says(sweep=[device(10, at=self.now - 3000)])
        self.assertFalse(self.read()[0].reachable)

    def test_an_agent_that_is_away_is_the_cause_of_the_silence(self):
        introduce(self.hub, self.link, networks=[], on=("sweep",), at=self.now)
        self.says(sweep=[device(10, at=self.now)])
        self.hub.take(self.link, OFFICE, "status", b"offline")
        observation, listed = self.read()
        self.assertIsNone(observation)
        self.assertEqual(silence(tracker_silence(listed, self.now)), {"cause": "agent", "provider": "agent"})

    def test_an_equipment_with_a_presence_of_its_own_is_not_judged_by_an_agent(self):
        introduce(self.hub, self.link, networks=[], on=("sweep",), at=self.now)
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
            with patch.object(inventory_monitor, "forget_clients", AsyncMock(return_value=True)) as listeners:
                self.assertFalse(await monitor.forget_heard({PRINTER}), "one agent is still to be told")
            listeners.assert_awaited_once()
            entry.runtime_data.agent_watch.forget.assert_awaited_once_with({PRINTER})
