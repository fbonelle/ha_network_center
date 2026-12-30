"""The devices an equipment gathers: which can be taken apart, how, and how each answer is undone."""

from __future__ import annotations

import random
from types import SimpleNamespace as Obj
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from homeassistant.config_entries import ConfigEntryState

from custom_components.ha_network_center.inventory import known_devices
from custom_components.ha_network_center.inventory.gathered_devices import changes, gathered, restored
from custom_components.ha_network_center.panel import association_commands
from custom_components.ha_network_center.panel.undo import MAX_UNDO
from custom_components.ha_network_center.sources.withdrawn import Withdrawn

EQUIPMENT, ROUTER = str(UUID(int=1)), str(UUID(int=2))
A, B, C, D = (f"02:00:5e:10:00:0{number}" for number in range(1, 5))


def report(key, *macs, status="confirmed", auto=False, name=None):
    return {"key": key, "name": name or key, "macs": list(macs), "node": None,
            "report_review": {"owner": EQUIPMENT, "status": status, **({"auto": True} if auto else {})}}


def equipment(*macs, own=(), reports=(), name=None):
    return {"key": EQUIPMENT, "node": EQUIPMENT, "macs": list(macs), "own_macs": list(own), "own_name": name, "reports": list(reports)}


class GatheredTests(TestCase):
    def parts(self, row, refused=()):
        return [(part["kind"], part["macs"], part["keys"]) for part in gathered(row, refused)]

    def test_an_equipment_of_one_device_gathers_nothing(self):
        self.assertEqual(gathered(equipment()), [])
        self.assertEqual(gathered(equipment(A)), [])
        self.assertEqual(gathered(equipment(A, B, own=[A, B], reports=[report("scan", A, auto=True), report("mesh", B, auto=True)])), [],
                         "two interfaces of one device of Home Assistant")
        self.assertEqual(gathered(equipment(A, B, reports=[report("scan", A, B)])), [], "or of one report")

    def test_the_device_an_administrator_added_is_the_one_offered(self):
        row = equipment(A, B, own=[A], reports=[report("scan", A, auto=True), report("mesh", B, auto=True), report("phone", B, name="Phone")])
        self.assertEqual(gathered(row), [{"kind": "report", "macs": [B], "keys": ["mesh", "phone"], "by_hand": True, "name": "Phone"}])

    def test_when_what_was_added_cannot_be_told_each_one_is_offered(self):
        self.assertEqual(self.parts(equipment(A, B, own=[B], name="Phone")), [("address", [A], []), ("own", [B], [])])
        self.assertEqual(self.parts(equipment(A, B)), [("address", [A], []), ("address", [B], [])])
        self.assertEqual(self.parts(equipment(A, B, C, own=[A], reports=[report("phone", B)])), [("report", [B], ["phone"]), ("address", [C], []), ("own", [A], [])])
        self.assertEqual(self.parts(equipment(A, B, own=[A]), [report("phone", B, status="rejected")]), [("report", [B], []), ("own", [A], [])])

    def test_whatever_the_reports_say_each_address_is_in_one_part(self):
        chance = random.Random(2026)
        for _ in range(400):
            macs = [A, B, C, D][:chance.randint(0, 4)]
            some = lambda: chance.sample([A, B, C, D], chance.randint(0, 3))  # noqa: E731, B023 - drawn anew each time
            row = equipment(*macs, own=some(), reports=[report(f"r{n}", *some(), auto=chance.random() < 0.5) for n in range(chance.randint(0, 3))])
            found = gathered(row, [report("apart", *some(), status="rejected")])
            told = [mac for part in found for mac in part["macs"]]
            self.assertEqual(len(told), len(set(told)))
            self.assertLessEqual(set(told), set(macs))
            for part in found:
                self.assertTrue(set(macs) - set(part["macs"]), "one always stays with the equipment")


class UndoTests(TestCase):
    def test_what_an_answer_wrote_is_given_back(self):
        before = {"node_id": EQUIPMENT, "name": "Phone", "mac_addresses": [A]}, {"other": 1, "discovery_excluded_devices": ["old", "phone"], "known_refused": {ROUTER: [C]}}
        after = ({**before[0], "mac_addresses": [A, B], "device_id": "phone"},
                 {**before[1], "discovery_excluded_devices": ["old"], "inventory_report_reviews": {"phone": {"owner": EQUIPMENT, "status": "confirmed"}}})
        answer = changes(before, after)
        self.assertEqual(restored(answer, *after), before)
        renamed = {**after[0], "name": "Phone of Lea"}
        self.assertEqual(restored(answer, renamed, {**after[1], "other": 2}), ({**before[0], "name": "Phone of Lea"}, {**before[1], "other": 2}),
                         "what the answer did not write stays")

    def test_nothing_is_given_back_over_a_later_change(self):
        before = {"node_id": EQUIPMENT, "mac_addresses": [A]}, {}
        after = {"node_id": EQUIPMENT, "mac_addresses": [A, B]}, {"inventory_report_reviews": {"phone": {"owner": EQUIPMENT, "status": "confirmed"}}}
        answer = changes(before, after)
        self.assertIsNone(restored(answer, {**after[0], "mac_addresses": [A, B, C]}, after[1]))
        self.assertIsNone(restored(answer, after[0], {}))


class CommandTests(IsolatedAsyncioTestCase):
    def setUp(self):
        phone = Obj(id="phone", connections={("mac", B)})
        self.states = {"device_tracker.lone": Obj(attributes={"mac": B.upper()}), "device_tracker.kept": Obj(attributes={"mac": A})}
        self.record = {"node_id": EQUIPMENT, "name": "Tablet", "is_root": True, "mac_addresses": [A, B], "device_id": "phone", "ip": "192.0.2.60",
                       "power_sensor": "sensor.phone_power", "router_tracker": "device_tracker.lone", "tracker_router_id": ROUTER,
                       "inventory_tracker": "device_tracker.kept", "service_entities": ["sensor.phone_web", "sensor.web"]}
        entities = {"sensor.phone_power": Obj(device_id="phone"), "sensor.phone_web": Obj(device_id="phone"), "sensor.web": Obj(device_id="kuma")}
        self.enterContext(patch.object(known_devices.dr, "async_get", return_value=Obj(async_get={"phone": phone}.get)))
        self.enterContext(patch.object(known_devices.er, "async_get", return_value=Obj(async_get=entities.get)))
        self.enterContext(patch.object(known_devices, "device_macs", side_effect=lambda device, hass=None: {mac for _, mac in device.connections}))
        self.rows = [equipment(A, B, own=[B], name="Phone"), {**report("scan", B, status="rejected"), "node": None}]
        self.rows[0]["gathered"] = gathered(self.rows[0], [self.rows[1]])
        self.enterContext(patch.object(association_commands, "preview", return_value={"token": "now", "rows": self.rows}))
        self.enterContext(patch.object(association_commands, "presentation", side_effect=lambda current, **kwargs: current))
        self.enterContext(patch.object(association_commands, "read_neighbors", AsyncMock(return_value=[])))
        self.journal = self.enterContext(patch.object(association_commands, "record_change"))
        self.runtime = MagicMock(inventory_answers={})
        self.runtime.source_states.withdrawn = Withdrawn()
        self.runtime.import_lock.locked.return_value = False
        self.runtime.address_monitor.leave_out = AsyncMock()
        self.entry = Obj(entry_id="test", state=ConfigEntryState.LOADED, runtime_data=self.runtime,
                         options={"inventory_report_reviews": {"scan": {"owner": EQUIPMENT, "status": "rejected"}}},
                         data={"nodes": [self.record, {"node_id": ROUTER, "name": "Router", "node_type": "router", "parent_id": EQUIPMENT}]})
        self.hass = MagicMock()
        self.hass.states.get = self.states.get
        self.hass.config_entries.async_entries.return_value = [self.entry]
        self.hass.config_entries.async_update_entry.side_effect = self.write

    def write(self, entry, data=None, options=None):
        entry.data, entry.options = data or entry.data, options if options is not None else entry.options

    async def separate(self, macs=(B,), token="now", node=EQUIPMENT):
        target = MagicMock()
        await association_commands.separate_device.__wrapped__.__wrapped__(self.hass, target, {"id": 1, "node_id": node, "mac_addresses": list(macs), "token": token})
        return target.send_error.call_args.args[1] if target.send_error.called else target.send_result.call_args.args[1]

    def undo(self, token):
        target = MagicMock()
        association_commands.undo_inventory_answer.__wrapped__(self.hass, target, {"id": 1, "token": token})
        return target.send_error.call_args.args[1] if target.send_error.called else target.send_result.call_args.args[1]

    async def test_a_device_taken_apart_leaves_with_what_was_its_own_and_comes_back_whole(self):
        before = self.entry.data["nodes"], self.entry.options
        answer = await self.separate()
        self.assertEqual(self.entry.data["nodes"][0], {"node_id": EQUIPMENT, "name": "Tablet", "is_root": True, "mac_addresses": [A], "ip": "192.0.2.60",
                                                       "inventory_tracker": "device_tracker.kept", "service_entities": ["sensor.web"]})
        self.assertEqual(self.entry.options, {"inventory_report_reviews": {}, "known_refused": {EQUIPMENT: [B]}})
        self.runtime.address_monitor.leave_out.assert_awaited_once_with(EQUIPMENT, [B])
        self.assertEqual([(call.args[2], call.kwargs["name"], call.kwargs["after"]) for call in self.journal.call_args_list], [("review_rejected", "Tablet", "Phone")])
        self.assertEqual(self.undo(answer["undo"]), {})
        self.assertEqual((self.entry.data["nodes"], self.entry.options), before)
        self.assertEqual(self.journal.call_args.args[2], "review_confirmed")
        self.assertEqual(self.undo(answer["undo"]), "not_found", "once")

    async def test_nothing_is_written_when_the_inventory_or_the_equipment_changed(self):
        self.assertEqual(await self.separate(token="before"), "inventory_changed")
        self.assertEqual(await self.separate([C]), "inventory_changed")
        self.assertEqual(await self.separate(node=ROUTER), "inventory_changed")
        self.runtime.import_lock.locked.return_value = True
        self.assertEqual(await self.separate(), "inventory_changed")
        self.runtime.import_lock.locked.return_value = False
        with patch.object(association_commands, "write_record", return_value=False):
            self.assertEqual(await self.separate(), "invalid_topology")
        self.entry.state = ConfigEntryState.NOT_LOADED
        self.assertEqual(await self.separate(), "not_loaded")
        self.hass.config_entries.async_update_entry.assert_not_called()
        self.assertEqual(self.runtime.inventory_answers, {})

    async def test_an_answer_is_undone_only_while_nothing_changed_it(self):
        self.assertEqual(self.undo("unknown"), "not_found")
        token = (await self.separate())["undo"]
        self.runtime.import_lock.locked.return_value = True
        self.assertEqual(self.undo(token), "settings_changed", "an import is on its way")
        self.runtime.import_lock.locked.return_value = False
        with patch.object(association_commands, "write_record", return_value=False):
            self.assertEqual(self.undo(token), "invalid_topology")
        self.entry.data["nodes"][0]["mac_addresses"] = [A, C]
        self.assertEqual(self.undo(token), "settings_changed")
        self.entry.data["nodes"].pop(0)
        self.assertEqual(self.undo(token), "not_found")

    def test_the_answers_kept_are_bounded(self):
        for number in range(MAX_UNDO + 5):
            association_commands.undoable_association(self.entry, str(number), (self.record, {}), (self.record, {}), joined=True)
        kept = [answer["name"] for answer in self.runtime.inventory_answers.values()]
        self.assertEqual((len(kept), kept[0]), (MAX_UNDO, "5"))
