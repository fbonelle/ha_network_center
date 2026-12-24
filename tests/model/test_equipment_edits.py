"""Bulk edits of configured records, and the descriptive identification of inventory records."""

from __future__ import annotations

from unittest import TestCase

from custom_components.ha_network_center.model.equipment_edits import edited_record, still_referenced, tracking
from custom_components.ha_network_center.inventory.inventory_insights import updated_profiles

ROOT = "00000000-0000-0000-0000-000000000001"
SWITCH = "00000000-0000-0000-0000-000000000002"
CLIENT = "00000000-0000-0000-0000-000000000003"


class EditedRecordTests(TestCase):
    def test_a_move_under_a_parent_leaves_the_root_and_a_wireless_link_drops_the_speed(self):
        record = {"node_id": CLIENT, "name": "Client", "is_root": True, "link": "wired", "speed_mbps": 1000}
        moved = edited_record(record, {"parent_id": SWITCH, "link": "wifi"})
        self.assertEqual(moved, {"node_id": CLIENT, "name": "Client", "parent_id": SWITCH, "link": "wifi",
                                 "link_confirmed": True})
        self.assertIn("speed_mbps", record, "the stored record is left unchanged")
        self.assertNotIn("parent_id", edited_record(moved, {"parent_id": None}))

    def test_a_declared_parent_replaces_the_router_network_and_answers_the_access_point(self):
        record = {"node_id": CLIENT, "name": "Client", "link": "wifi", "assigned_router_id": ROOT,
                  "access_point_unknown": True}
        attached = edited_record(record, {"parent_id": SWITCH, "link": "wifi"})
        self.assertEqual(attached, {"node_id": CLIENT, "name": "Client", "parent_id": SWITCH, "link": "wifi",
                                    "link_confirmed": True})
        # A move that names no link keeps the declared one as it was, unconfirmed.
        moved = edited_record(record, {"parent_id": SWITCH})
        self.assertNotIn("link_confirmed", moved)
        self.assertNotIn("assigned_router_id", moved)
        # Detaching a record says nothing about its router's network.
        detached = edited_record(record, {"parent_id": None})
        self.assertEqual(detached["assigned_router_id"], ROOT)
        self.assertTrue(detached["access_point_unknown"])

    def test_tracking_round_trip(self):
        record = {"node_id": CLIENT, "name": "Client"}
        observed = edited_record(record, {"tracking": "observe"})
        self.assertEqual((tracking(observed), observed["importance"]), ("observe", "ignored"))
        ignored = edited_record(observed, {"tracking": "ignore"})
        self.assertEqual(tracking(ignored), "ignore")
        supervised = edited_record(ignored, {"tracking": "supervise"})
        self.assertEqual((tracking(supervised), supervised["importance"]), ("supervise", "normal"))
        self.assertNotIn("inventory_hidden", supervised)

    def test_the_unknown_access_point_flag_is_set_and_cleared(self):
        flagged = edited_record({"node_id": CLIENT, "name": "Client"}, {"access_point_unknown": True})
        self.assertTrue(flagged["access_point_unknown"])
        self.assertNotIn("access_point_unknown", edited_record(flagged, {"access_point_unknown": False}))

    def test_a_referenced_record_cannot_be_ignored(self):
        records = {ROOT: {"node_id": ROOT}, SWITCH: {"node_id": SWITCH, "parent_id": ROOT},
                   CLIENT: {"node_id": CLIENT, "parent_id": SWITCH}}
        self.assertTrue(still_referenced(None, records, [SWITCH]))
        self.assertFalse(still_referenced(None, records, [SWITCH, CLIENT]), "a branch ignored together is free")
        self.assertTrue(still_referenced(CLIENT, records, [CLIENT]), "the observer is in use")
        self.assertFalse(still_referenced(None, records, [CLIENT]))


class IdentityProfileTests(TestCase):
    def test_blank_fields_are_dropped_and_an_empty_profile_clears_the_record(self):
        profiles, profile = updated_profiles({"other": {"type": "printer"}}, "key", {"type": " camera ", "model": "  "})
        self.assertEqual(profile, {"type": "camera"})
        self.assertEqual(profiles, {"other": {"type": "printer"}, "key": {"type": "camera"}})
        cleared, empty = updated_profiles(profiles, "key", {"type": ""})
        self.assertEqual((cleared, empty), ({"other": {"type": "printer"}}, {}))
