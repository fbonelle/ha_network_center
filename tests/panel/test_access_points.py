"""The answer about an access point a router names: what it writes, what it refuses, and what an undo gives back."""

from __future__ import annotations

from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import MagicMock, patch
from uuid import UUID

from custom_components.ha_network_center.const import ACCESS_POINTS_LEFT
from custom_components.ha_network_center.model.topology import parse_nodes
from custom_components.ha_network_center.panel import access_point_commands
from custom_components.ha_network_center.panel.undo import MAX_UNDO

BOX, UPSTAIRS, PHONE, SPARE, SWITCH = (str(UUID(int=number)) for number in range(1, 6))
MAC = "02:00:5e:10:00:61"


class AnswerTests(TestCase):
    def setUp(self):
        self.records = [
            {"node_id": BOX, "name": "Box", "node_type": "router", "is_root": True},
            {"node_id": UPSTAIRS, "name": "Upstairs", "node_type": "access_point", "parent_id": BOX},
            {"node_id": PHONE, "name": "Phone"},
            {"node_id": SPARE, "name": "Spare", "assigned_router_id": BOX, "access_point_unknown": True, "mac_addresses": ["02:00:5e:10:00:70"]},
            {"node_id": SWITCH, "name": "Switch", "node_type": "switch", "parent_id": BOX}]
        self.runtime = MagicMock(ap_answers={}, topology=parse_nodes(self.records), snapshot={"unknown_access_points": [
            {"router_id": BOX, "reported": "fritz.box", "node_ids": [PHONE, "other"]}]})
        self.runtime.update_topology.side_effect = lambda topology, _observer: setattr(self.runtime, "topology", topology)
        self.entry = Obj(entry_id="test", options={"kept": 1}, data={"nodes": self.records}, runtime_data=self.runtime)
        self.hass, self.target = MagicMock(), MagicMock()
        self.hass.config_entries.async_update_entry.side_effect = self.write
        self.enterContext(patch.object(access_point_commands, "_entry", return_value=self.entry))
        self.journal = self.enterContext(patch.object(access_point_commands, "record_change"))
        self.enterContext(patch.object(access_point_commands, "watched", return_value={}))

    def write(self, entry, data, options):
        entry.data, entry.options = data, options

    def record(self, node):
        return next(record for record in self.entry.data["nodes"] if record["node_id"] == node)

    def call(self, command, **message):
        self.target.reset_mock()
        command.__wrapped__(self.hass, self.target, {"id": 1, **message})
        return self.target.send_error.call_args.args[1] if self.target.send_error.called else self.target.send_result.call_args.args[1]

    def answer(self, node, reported="fritz.box", by="name", **more):
        return self.call(access_point_commands.identify_access_point, router_id=BOX, reported=reported, by=by, node_id=node, **more)

    def undo(self, token):
        return self.call(access_point_commands.undo_access_point, token=token)

    def told(self):
        return [(call.args[2], call.kwargs["node"], call.kwargs["before"], call.kwargs["after"]) for call in self.journal.call_args_list]

    def test_the_record_takes_the_name_and_keeps_its_own(self):
        result = self.answer(BOX, previous=None)
        self.assertEqual(result["clients"], 2)
        self.assertEqual((self.record(BOX)["name"], self.record(BOX)["reported_ap_name"]), ("Box", "fritz.box"))
        self.assertEqual(self.entry.options, {"kept": 1}, "no question was left: the option does not appear")
        self.assertEqual(self.told(), [("access_point_identified", BOX, None, "fritz.box")])
        self.assertEqual(self.journal.call_args.kwargs["count"], 2)
        self.assertEqual(self.undo(result["undo"]), {})
        self.assertEqual(self.entry.data["nodes"], self.records, "the undo gives everything back")
        self.assertEqual(self.told()[-1], ("access_point_identified", BOX, "fritz.box", None))
        self.assertEqual(self.undo(result["undo"]), "not_found", "once")

    def test_a_second_name_joins_the_first_and_a_correction_moves_it(self):
        self.answer(BOX)
        self.answer(BOX, reported="*fritz.box")
        self.assertEqual(self.record(BOX)["reported_ap_name"], "fritz.box\n*fritz.box")
        self.assertEqual(self.answer(UPSTAIRS, previous=None), "settings_changed", "another window answered meanwhile")
        result = self.answer(UPSTAIRS, previous=BOX)
        self.assertEqual((self.record(BOX)["reported_ap_name"], self.record(UPSTAIRS)["reported_ap_name"]), ("*fritz.box", "fritz.box"))
        self.assertEqual(self.told()[-2:], [("access_point_identified", UPSTAIRS, None, "fritz.box"), ("access_point_identified", BOX, "fritz.box", None)])
        self.undo(result["undo"])
        self.assertEqual(self.record(BOX)["reported_ap_name"], "fritz.box\n*fritz.box")
        self.assertNotIn("reported_ap_name", self.record(UPSTAIRS))

    def test_a_plain_device_becomes_an_access_point_under_the_router(self):
        result = self.answer(SPARE)
        record = self.record(SPARE)
        self.assertEqual((record["node_type"], record["parent_id"], record["reported_ap_name"]), ("access_point", BOX, "fritz.box"))
        self.assertFalse({"assigned_router_id", "access_point_unknown"} & set(record))
        self.assertIn(("equipment_moved", SPARE, None, "Box"), self.told())
        self.undo(result["undo"])
        self.assertEqual(self.entry.data["nodes"], self.records)
        self.assertIn(("equipment_moved", SPARE, "Box", None), self.told())

    def test_an_address_joins_the_others_and_is_never_shared(self):
        self.answer(SPARE, reported=MAC.upper().replace(":", "-"), by="mac")
        self.assertEqual(self.record(SPARE)["mac_addresses"], ["02:00:5e:10:00:70", MAC])
        self.assertNotIn("reported_ap_name", self.record(SPARE))
        self.assertEqual(self.answer(UPSTAIRS, reported=MAC, by="mac"), "in_use")
        self.assertEqual(self.answer(UPSTAIRS, reported="fritz.box", by="mac"), "invalid_format", "no address")

    def test_nobody_knows_is_kept_until_somebody_does(self):
        self.answer(None)
        self.assertEqual(self.entry.options, {"kept": 1, ACCESS_POINTS_LEFT: [[BOX, "fritz.box"]]})
        self.assertEqual((self.told(), self.entry.data["nodes"]), ([], self.records))
        self.answer(None)
        self.assertEqual(len(self.entry.options[ACCESS_POINTS_LEFT]), 1, "once")
        self.answer(BOX)
        self.assertEqual(self.entry.options[ACCESS_POINTS_LEFT], [])

    def test_nothing_is_written_on_refusal(self):
        for title, expected, message in (
            ("an unknown record", "not_found", {"node": str(UUID(int=99))}), ("a switch", "invalid_placement", {"node": SWITCH}),
            ("a blank name", "invalid_format", {"node": BOX, "reported": "  "}), ("two lines", "invalid_format", {"node": BOX, "reported": "a\nb"})):
            with self.subTest(title):
                self.assertEqual(self.answer(message["node"], reported=message.get("reported", "fritz.box")), expected)
        with patch.object(access_point_commands, "parse_nodes", side_effect=ValueError):
            self.assertEqual(self.answer(BOX), "invalid_topology")
        self.assertEqual(self.entry.data["nodes"], self.records)
        self.hass.config_entries.async_update_entry.assert_not_called()

    def test_the_answers_of_one_window_are_undone_from_the_last_to_the_first(self):
        first, second = self.answer(BOX), self.answer(BOX, reported="*fritz.box")
        self.assertEqual(self.undo(first["undo"]), "settings_changed", "the second answer stands on the first")
        self.assertEqual([self.undo(answer["undo"]) for answer in (second, first)], [{}, {}])
        self.assertEqual(self.entry.data["nodes"], self.records)
        for _ in range(MAX_UNDO + 3):
            last = self.answer(None)
        self.assertEqual((len(self.runtime.ap_answers), self.undo("0" * 32)), (MAX_UNDO, "not_found"))
        self.assertEqual(self.undo(last["undo"]), {})

    def test_what_changed_since_is_not_undone(self):
        result = self.answer(BOX)
        self.record(BOX)["ip"] = "192.0.2.1"
        self.assertEqual(self.undo(result["undo"]), {}, "an address read meanwhile is no obstacle, and stays")
        self.assertEqual(self.record(BOX)["ip"], "192.0.2.1")
        result = self.answer(BOX)
        self.record(BOX)["reported_ap_name"] = "Hall"
        self.assertEqual(self.undo(result["undo"]), "settings_changed")
