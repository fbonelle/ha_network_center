"""What the declared radios announce, as the Wi-Fi listeners hear it: load, protection, and the changes worth telling."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch
from uuid import UUID
from zoneinfo import ZoneInfo

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import State
import probatio as vol

from custom_components.ha_network_center.panel import declaration_commands
from custom_components.ha_network_center.const import WIFI_SECURITY_SEEN
from custom_components.ha_network_center.runtime.coordinator import Runtime
from custom_components.ha_network_center.model.topology import parse_nodes
from custom_components.ha_network_center.history.journal_day import FACTS
from custom_components.ha_network_center.sources.listeners import ListenerIndex, heard_radios, listener_object
from custom_components.ha_network_center.runtime.node_rows import NodeRows
from custom_components.ha_network_center.runtime.radio_changes import (
    CHANNEL,
    KEPT_DAYS,
    MAX_SEEN,
    SECURITY,
    Change,
    RadioChangeTracker,
    Reading,
    declared_subjects,
    finding_token,
    radio_load,
    radio_readings,
    security_findings,
    seen_tokens,
    seen_tokens_in_order,
)
from custom_components.ha_network_center.runtime.radio_loads import RadioLoads
from custom_components.ha_network_center.model.thresholds import DEFAULTS, RADIO_LOADED_PERCENT, SPEC
from custom_components.ha_network_center.model.topology import Topology
from custom_components.ha_network_center.model.document import NODE
from custom_components.ha_network_center.panel.backup import full_backup
from custom_components.ha_network_center.runtime.wifi_refresh import WifiRefresh
from custom_components.ha_network_center.storage.store_writes import GROUPED_WRITE_SECONDS

ROUTER, HALL, CELLAR, PHONE = (str(UUID(int=n)) for n in range(1, 5))
# Locally administered addresses: the router's three radios, then the two access points.
R_24, R_5A, R_5B, R_6 = "02:00:5e:20:00:11", "02:00:5e:20:00:12", "02:00:5e:20:00:13", "02:00:5e:20:00:14"
R_24_GUEST, R_5A_GUEST = "02:00:5e:20:00:31", "02:00:5e:20:00:32"
H_24, H_5 = "02:00:5e:20:01:11", "02:00:5e:20:01:12"
C_24 = "02:00:5e:20:02:11"
LISTENER = "020000000001"
STABLE, WINDOW = 600.0, 120.0


def house():
    """A synthetic mesh: a router with two 5 GHz radios and a 6 GHz one, and two access points."""
    records = {
        ROUTER: {"name": "Router", "node_type": "router", "is_root": True, "wifi_radios": [
            {"band_ghz": 2.4, "networks": [{"ssid": "Demo", "bssid": R_24}, {"ssid": "Demo-Guests", "bssid": R_24_GUEST}]},
            {"band_ghz": 5, "networks": [{"ssid": "Demo", "bssid": R_5A}, {"ssid": "Demo-Guests", "bssid": R_5A_GUEST}]},
            {"band_ghz": 5, "networks": [{"ssid": "Demo", "bssid": R_5B}]},
            {"band_ghz": 6, "standard": "wifi6e", "networks": [{"ssid": "Demo", "bssid": R_6}]},
            {"networks": [{"ssid": "Demo-Lab"}]}]},
        HALL: {"name": "Hall", "node_type": "access_point", "parent_id": ROUTER, "link": "wired", "wifi_radios": [
            {"band_ghz": 2.4, "networks": [{"ssid": "Demo", "bssid": H_24}]},
            {"band_ghz": 5, "networks": [{"ssid": "Demo", "bssid": H_5}]}]},
        CELLAR: {"name": "Cellar", "node_type": "access_point", "parent_id": ROUTER, "link": "wired",
                 "wifi_radios": [{"band_ghz": 2.4, "networks": [{"ssid": "Demo", "bssid": C_24}]}]},
        PHONE: {"name": "Phone", "link": "wifi", "assigned_router_id": ROUTER},
    }
    return parse_nodes([NODE({"node_id": key, **value}) for key, value in records.items()])


def radio_nodes(topology):
    return [node for node in topology.nodes.values() if node.wifi_radios]


def heard(**facts):
    """What the listeners hear of each BSSID named: ``R_24=(1, "wpa2")`` is a channel and a protection."""
    names = {name: value for name, value in globals().items() if isinstance(value, str) and len(value) == 17}
    return {names[name]: {"bssid": names[name], "channel": channel, **({"security": security} if security else {})}
            for name, (channel, security) in facts.items()}


class ReadingTests(TestCase):
    def test_a_radio_gives_one_channel_and_a_network_one_protection_per_equipment(self):
        readings = radio_readings(radio_nodes(house()), heard(
            R_24=(1, "wpa2"), R_24_GUEST=(1, "open"), R_5A=(48, "wpa2"), R_5A_GUEST=(48, "open"), R_5B=(100, "wpa2"), H_5=(48, "wpa2_wpa3")))
        self.assertEqual(sorted(readings), sorted([
            Reading(CHANNEL, ROUTER, R_24, 1, 2.4, None),
            Reading(CHANNEL, ROUTER, R_5A, 48, 5.0, 1),
            Reading(CHANNEL, ROUTER, R_5B, 100, 5.0, 2),
            Reading(CHANNEL, HALL, H_5, 48, 5.0, None),
            Reading(SECURITY, ROUTER, "Demo", "wpa2", "Demo"),
            Reading(SECURITY, ROUTER, "Demo-Guests", "open", "Demo-Guests"),
            Reading(SECURITY, HALL, "Demo", "wpa2_wpa3", "Demo"),
        ]))

    def test_a_radio_is_read_by_the_first_of_its_bssids_that_is_heard(self):
        readings = radio_readings(radio_nodes(house()), heard(R_24_GUEST=(6, None)))
        self.assertEqual(readings, [Reading(CHANNEL, ROUTER, R_24, 6, 2.4, None)], "named by its first BSSID, whichever is heard")

    def test_the_6_ghz_protection_is_read_only_for_a_network_broadcast_nowhere_else(self):
        nodes = radio_nodes(house())
        both = [item for item in radio_readings(nodes, heard(R_5A=(48, "wpa2_wpa3"), R_6=(37, "wpa3"))) if item.field == SECURITY]
        self.assertEqual(both, [Reading(SECURITY, ROUTER, "Demo", "wpa2_wpa3", "Demo")])
        alone = [item for item in radio_readings(nodes, heard(R_6=(37, "wpa3"))) if item.field == SECURITY]
        self.assertEqual(alone, [Reading(SECURITY, ROUTER, "Demo", "wpa3", "Demo")])

    def test_two_protections_of_one_network_on_one_equipment_read_together(self):
        found = radio_readings(radio_nodes(house()), heard(R_24=(1, "wpa2"), R_5A=(48, "wpa2_wpa3")))
        self.assertIn(Reading(SECURITY, ROUTER, "Demo", "wpa2+wpa2_wpa3", "Demo"), found)

    def test_what_is_not_heard_or_not_readable_gives_nothing(self):
        nodes = radio_nodes(house())
        self.assertEqual(radio_readings(nodes, {}), [])
        self.assertEqual(radio_readings(nodes, {R_24: {"bssid": R_24, "security": "wpa9"}, "02:00:5e:20:09:99": {"channel": 1}}), [])


class TrackerTests(TestCase):
    def read(self, tracker, now, **facts):
        """One refresh: the readings are observed, then the changes that held are told."""
        tracker.observe(radio_readings(radio_nodes(house()), heard(**facts)), now)
        return tracker.settle(now, STABLE, WINDOW)

    def test_the_first_value_is_a_starting_point_and_a_change_must_hold(self):
        tracker = RadioChangeTracker()
        self.assertEqual(self.read(tracker, 1000, R_5B=(100, "wpa2")), [])
        self.assertEqual(self.read(tracker, 1000 + STABLE, R_5B=(100, "wpa2")), [])
        self.assertEqual(self.read(tracker, 2000, R_5B=(116, "wpa2")), [])
        self.assertEqual(self.read(tracker, 2000 + STABLE - 1, R_5B=(116, "wpa2")), [])
        # A reading that is missing says nothing: the candidate keeps waiting.
        self.assertEqual(self.read(tracker, 2000 + STABLE), [])
        self.assertEqual(self.read(tracker, 2000 + STABLE + 5, R_5B=(116, "wpa2")), [Change(CHANNEL, 5.0, 100, 116, 2000, ((ROUTER, 2),))])
        self.assertEqual(self.read(tracker, 2000 + 2 * STABLE, R_5B=(116, "wpa2")), [], "told once")
        self.assertEqual(tracker.held[CHANNEL, ROUTER, R_5B], 116)

    def test_a_value_seen_once_before_the_readings_stopped_is_never_told(self):
        tracker = RadioChangeTracker()
        self.read(tracker, 1000, R_5B=(100, None))
        self.read(tracker, 2000, R_5B=(116, None))
        # The listeners' source is turned off, or the listener follows another radio: nothing is read.
        for now in (2000 + STABLE, 2000 + 10 * STABLE):
            self.assertEqual(self.read(tracker, now), [])
        self.assertEqual(self.read(tracker, 2000 + 11 * STABLE, R_5B=(100, None)), [], "back on the value it held")
        self.assertEqual(tracker.candidate, {})

    def test_a_value_that_does_not_hold_is_never_told(self):
        tracker = RadioChangeTracker()
        for now, channel in ((1000, 100), (2000, 116), (2300, 100), (2400, 116), (2400 + STABLE - 1, 100), (9999, 100)):
            self.assertEqual(self.read(tracker, now, R_5B=(channel, None)), [])

    def test_a_radar_hop_then_another_channel_is_told_from_the_value_held(self):
        tracker = RadioChangeTracker()
        for now, channel in ((1000, 100), (2000, 116), (2100, 132)):
            self.read(tracker, now, R_5B=(channel, None))
        self.assertEqual(self.read(tracker, 2000 + STABLE, R_5B=(132, None)), [], "the second value started its own wait")
        self.assertEqual(self.read(tracker, 2100 + STABLE, R_5B=(132, None)), [Change(CHANNEL, 5.0, 100, 132, 2100, ((ROUTER, 2),))])

    def test_the_radios_of_a_mesh_that_change_together_are_one_change(self):
        tracker = RadioChangeTracker()
        self.read(tracker, 1000, R_24=(1, "wpa2"), H_24=(1, "wpa2"), C_24=(1, "wpa2"), R_5A=(48, "wpa2"))
        self.read(tracker, 2000, R_24=(6, "wpa2"), H_24=(1, "wpa2"), C_24=(1, "wpa2"), R_5A=(48, "wpa2"))
        self.read(tracker, 2060, R_24=(6, "wpa2"), H_24=(6, "wpa2"), C_24=(1, "wpa2"), R_5A=(48, "wpa2"))
        moved = {"R_24": (6, "wpa2"), "H_24": (6, "wpa2"), "C_24": (6, "wpa2"), "R_5A": (48, "wpa2")}
        self.read(tracker, 2000 + WINDOW, **moved)
        changes = self.read(tracker, 2000 + STABLE, **moved)
        self.assertEqual(len(changes), 1, "one line, although the last one has not held the stable time yet")
        self.assertEqual((changes[0].before, changes[0].after, changes[0].since), (1, 6, 2000))
        self.assertEqual(sorted(changes[0].members), sorted([(ROUTER, None), (HALL, None), (CELLAR, None)]))
        self.assertEqual(self.read(tracker, 2000 + STABLE + WINDOW, **moved), [], "none of them is told again")

    def test_an_access_point_no_longer_read_is_not_brought_along(self):
        tracker = RadioChangeTracker()
        self.read(tracker, 1000, R_24=(1, None), H_24=(1, None))
        self.read(tracker, 2000, R_24=(6, None), H_24=(6, None))
        changes = self.read(tracker, 2000 + STABLE, R_24=(6, None))
        self.assertEqual([change.members for change in changes], [((ROUTER, None),)])
        self.assertEqual(tracker.held[CHANNEL, HALL, H_24], 1, "it keeps the value it held until it is read again")

    def test_changes_far_apart_or_of_other_values_are_told_apart(self):
        tracker = RadioChangeTracker()
        self.read(tracker, 1000, R_24=(1, None), H_24=(1, None), C_24=(1, None))
        self.read(tracker, 2000, R_24=(6, None), H_24=(1, None), C_24=(1, None))
        self.read(tracker, 2010, R_24=(6, None), H_24=(11, None), C_24=(1, None))
        last = {"R_24": (6, None), "H_24": (11, None), "C_24": (6, None)}
        self.read(tracker, 2001 + WINDOW, **last)
        first = self.read(tracker, 2000 + STABLE, **last)
        self.assertEqual([(change.after, change.members) for change in first], [(6, ((ROUTER, None),))])
        self.assertEqual([(change.after, change.members) for change in self.read(tracker, 2010 + STABLE, **last)], [(11, ((HALL, None),))])
        self.assertEqual([(change.after, change.members) for change in self.read(tracker, 2001 + WINDOW + STABLE, **last)],
                         [(6, ((CELLAR, None),))])

    def test_two_radios_of_one_band_on_one_equipment_name_it_once(self):
        tracker = RadioChangeTracker()
        self.read(tracker, 1000, R_5A=(36, None), R_5B=(36, None))
        self.read(tracker, 2000, R_5A=(44, None), R_5B=(44, None))
        self.assertEqual(self.read(tracker, 2000 + STABLE, R_5A=(44, None), R_5B=(44, None)),
                         [Change(CHANNEL, 5.0, 36, 44, 2000, ((ROUTER, None),))])

    def test_a_protection_that_changes_on_every_access_point_is_one_change(self):
        tracker = RadioChangeTracker()
        self.read(tracker, 1000, R_24=(1, "wpa2"), H_24=(1, "wpa2"), R_24_GUEST=(1, "open"))
        newer = {"R_24": (1, "wpa2_wpa3"), "H_24": (1, "wpa2_wpa3"), "R_24_GUEST": (1, "open")}
        self.read(tracker, 2000, **newer)
        changes = self.read(tracker, 2000 + STABLE, **newer)
        self.assertEqual([(c.field, c.label, c.before, c.after) for c in changes], [(SECURITY, "Demo", "wpa2", "wpa2_wpa3")])
        self.assertEqual(sorted(changes[0].members), sorted([(ROUTER, None), (HALL, None)]))

    def test_the_values_held_survive_a_restart_and_damaged_entries_are_set_aside(self):
        tracker = RadioChangeTracker()
        self.read(tracker, 1000, R_5B=(100, "wpa2"))
        self.assertTrue(tracker.dirty)
        stored = tracker.export()
        self.assertEqual(stored, [[CHANNEL, ROUTER, R_5B, 100], [SECURITY, ROUTER, "Demo", "wpa2"]])
        restored = RadioChangeTracker()
        damaged = [[CHANNEL, ROUTER, R_24, "1"], [CHANNEL, ROUTER, R_24, True], [SECURITY, ROUTER, "Demo", "wpa9"],
                   ["width", ROUTER, R_24, 80], [CHANNEL, ROUTER, R_24], "text", [SECURITY, 7, "Demo", "wpa2"]]
        self.assertEqual(restored.restore([*stored, *damaged]), len(damaged))
        self.assertEqual(restored.restore({"not": "a list"}), 0)
        self.assertEqual(restored.held, tracker.held)
        # A start is not a change: the same value says nothing, another one is compared with the value held before.
        self.assertEqual(self.read(restored, 5000, R_5B=(116, "wpa2")), [])
        self.assertEqual(self.read(restored, 5000 + STABLE, R_5B=(116, "wpa2")), [Change(CHANNEL, 5.0, 100, 116, 5000, ((ROUTER, 2),))])

    def test_what_is_no_longer_declared_is_forgotten(self):
        tracker, nodes = RadioChangeTracker(), radio_nodes(house())
        self.read(tracker, 1000, R_24=(1, "wpa2"), H_24=(1, "wpa2"))
        self.read(tracker, 2000, R_24=(1, "wpa2"), H_24=(6, "wpa2"))
        tracker.dirty = False
        declared = declared_subjects(nodes)
        self.assertIn((CHANNEL, ROUTER, R_5B), declared)
        self.assertIn((SECURITY, ROUTER, "Demo-Guests"), declared)
        self.assertNotIn((SECURITY, ROUTER, "Demo-Lab"), declared, "a name without a BSSID is heard nowhere")
        tracker.forget(declared)
        self.assertFalse(tracker.dirty, "everything read is still declared")
        tracker.forget({key for key in declared if key[1] == ROUTER})
        self.assertTrue(tracker.dirty)
        self.assertEqual({key[1] for key in tracker.held}, {ROUTER})
        self.assertEqual(self.read(tracker, 2000 + STABLE, R_24=(1, "wpa2")), [])

    def flap(self, tracker, day, start, channels, step=180):
        """A radio that takes each channel in turn, ``step`` seconds apart: none holds the stable time."""
        for n, channel in enumerate(channels):
            tracker.observe(radio_readings(radio_nodes(house()), heard(R_5B=(channel, None))), start + n * step, day)
            self.assertEqual(tracker.settle(start + n * step, STABLE, WINDOW), [], "no channel holds: nothing is told on its own")

    def test_a_radio_that_keeps_changing_channel_is_counted_on_its_local_day(self):
        tracker = RadioChangeTracker()
        self.flap(tracker, "2026-12-20", 1000, [100, 116, 100, 132, 100, 116, 132])
        self.assertEqual(tracker.unsettled(["2026-12-20"]), [{
            "node_id": ROUTER, "band_ghz": 5.0, "index": 2, "count": 6, "unheld": 6, "first": 1180, "last": 2080,
            "channels": [100, 116, 132]}])
        self.assertTrue(tracker.counted, "counts wait for the grouped write")
        self.assertEqual(tracker.unsettled(["2026-12-19", "2026-12-21"]), [], "each local day has its own count")
        # A reading that says the same, or that is missing, is no change.
        tracker.observe(radio_readings(radio_nodes(house()), heard(R_5B=(132, None))), 2100, "2026-12-20")
        tracker.observe([], 2200, "2026-12-20")
        self.assertEqual(tracker.unsettled(["2026-12-20"])[0]["count"], 6)
        # The next day starts its own count, from the channel read last.
        self.flap(tracker, "2026-12-21", 90000, [100, 132])
        self.assertEqual([(item["count"], item["channels"]) for item in tracker.unsettled(["2026-12-20", "2026-12-21"])],
                         [(6, [100, 116, 132]), (2, [132, 100])])

    def test_a_change_that_holds_is_told_on_its_own_and_is_not_one_of_an_unsettled_radio(self):
        tracker = RadioChangeTracker()
        for now, channel in ((1000, 100), (2000, 116), (2000 + STABLE, 116)):
            tracker.observe(radio_readings(radio_nodes(house()), heard(R_5B=(channel, None))), now, "2026-12-20")
            told = tracker.settle(now, STABLE, WINDOW)
        self.assertEqual(len(told), 1)
        self.assertEqual([(item["count"], item["unheld"]) for item in tracker.unsettled(["2026-12-20"])], [(1, 0)])

    def test_a_change_that_holds_after_midnight_is_credited_to_the_day_it_was_heard(self):
        tracker = RadioChangeTracker()
        # Five changes that do not hold, then a sixth, heard just before midnight, that holds after it.
        self.flap(tracker, "2026-12-20", 1000, [100, 116, 100, 132, 100, 116])
        tracker.observe(radio_readings(radio_nodes(house()), heard(R_5B=(149, None))), 2000, "2026-12-20")
        self.assertEqual(tracker.settle(2000, STABLE, WINDOW), [])
        tracker.observe(radio_readings(radio_nodes(house()), heard(R_5B=(149, None))), 2000 + STABLE, "2026-12-21")
        self.assertEqual(len(tracker.settle(2000 + STABLE, STABLE, WINDOW)), 1, "the change is told once it has held")
        self.assertEqual([(item["count"], item["unheld"]) for item in tracker.unsettled(["2026-12-20"])], [(6, 5)],
                         "the day it was heard on no longer counts it among those that did not hold")
        self.assertEqual(tracker.unsettled(["2026-12-21"]), [], "the day it settled on heard no change")
        # A later change of the new day is not given the credit of that one.
        self.flap(tracker, "2026-12-21", 90000, [100, 149])
        self.assertEqual([(item["count"], item["unheld"]) for item in tracker.unsettled(["2026-12-21"])], [(2, 2)])

    def test_the_channels_kept_and_the_days_kept_are_bounded(self):
        tracker = RadioChangeTracker()
        self.flap(tracker, "2026-12-20", 1000, [36, 40, 44, 48, 52, 56, 60, 64, 100, 104, 108])
        self.assertEqual(tracker.unsettled(["2026-12-20"])[0]["channels"], [36, 40, 44, 48, 52, 56, 60, 64])
        self.assertEqual(tracker.unsettled(["2026-12-20"])[0]["count"], 10)
        for n in range(1, 60):
            day = (datetime(2026, 12, 20, tzinfo=UTC) + timedelta(days=n)).date().isoformat()
            self.flap(tracker, day, 1000 + n * 86400, [36, 40])
        self.assertEqual(len(tracker.moves), KEPT_DAYS)
        self.assertNotIn("2026-12-20", tracker.moves, "the oldest days leave first")

    def test_the_counts_survive_a_restart_and_damaged_ones_are_set_aside(self):
        tracker = RadioChangeTracker()
        self.flap(tracker, "2026-12-20", 1000, [100, 116, 100])
        stored = tracker.export_moves()
        self.assertEqual(stored, {"2026-12-20": [[ROUTER, R_5B, 5.0, 2, 2, 0, 1180, 1360, [100, 116]]]})
        sound = stored["2026-12-20"][0]
        damaged = {"2026-12-20": [sound, [ROUTER, R_24, 2.4, None, "2", 0, 1.0, 2.0, [1]], [ROUTER, R_24, 2.4, None, 2, 0, float("nan"), 2.0, [1]],
                                  [ROUTER, R_24, 2.4, None, 10**400, 0, 1.0, 2.0, [1]], [ROUTER, R_24, 2.4, None, 2, 0, 1.0, 2.0, [1, 999]],
                                  [ROUTER, R_24, 2.4, None, True, 0, 1.0, 2.0, [1]], [ROUTER, R_24], "text"],
                   "yesterday": [sound], "2026-12-21": "none", 7: [sound]}
        restored = RadioChangeTracker()
        self.assertEqual(restored.restore_moves(damaged), 10)
        self.assertEqual(restored.restore_moves(["not", "a mapping"]), 0)
        self.assertEqual(restored.export_moves(), stored)
        self.assertEqual(restored.unsettled(["2026-12-20"]), tracker.unsettled(["2026-12-20"]))
        # After a restart nothing was read yet: the channel held stands for the one read before, and the count goes on.
        restored.restore(tracker.export())
        self.flap(restored, "2026-12-20", 5000, [116, 100])
        self.assertEqual(restored.unsettled(["2026-12-20"])[0]["count"], 4)

    def test_the_counts_of_a_radio_no_longer_declared_are_forgotten(self):
        tracker = RadioChangeTracker()
        self.flap(tracker, "2026-12-20", 1000, [100, 116, 100])
        declared = declared_subjects(radio_nodes(house()))
        tracker.forget(declared)
        self.assertEqual(len(tracker.unsettled(["2026-12-20"])), 1)
        tracker.forget({key for key in declared if key[2] != R_5B})
        self.assertEqual(tracker.unsettled(["2026-12-20"]), [])

    def test_an_equipment_tells_a_bounded_number_of_changes_a_day(self):
        tracker = RadioChangeTracker()
        self.assertEqual([tracker.tell(ROUTER, 1000 + n, 2) for n in range(3)], [True, True, False])
        self.assertTrue(tracker.tell(HALL, 1000, 2), "each equipment has its own count")
        self.assertTrue(tracker.tell(ROUTER, 1000 + 86400, 2), "and a new day starts again")


class LoadAndFindingTests(TestCase):
    def test_the_load_of_a_radio_and_from_where_it_counts_as_loaded(self):
        self.assertEqual(radio_load({"stations": 14, "utilization": 78}, 70), {"stations": 14, "utilization": 78, "loaded": True})
        self.assertEqual(radio_load({"stations": 6, "utilization": 69}, 70), {"stations": 6, "utilization": 69})
        self.assertEqual(radio_load({"stations": 0, "utilization": 70}, 70), {"stations": 0, "utilization": 70, "loaded": True})
        self.assertEqual(radio_load({"utilization": 41}, 40), {"utilization": 41, "loaded": True}, "the threshold in force decides")
        for damaged in ({}, {"stations": -1, "utilization": 101}, {"stations": True, "utilization": "41"}, {"utilization": float("nan")}):
            self.assertEqual(radio_load(damaged, 70), {})

    def test_the_threshold_has_its_default_and_range(self):
        self.assertEqual((DEFAULTS[RADIO_LOADED_PERCENT], SPEC[RADIO_LOADED_PERCENT].low, SPEC[RADIO_LOADED_PERCENT].high), (70, 10, 100))

    def test_a_row_carries_the_load_with_the_threshold_in_force(self):
        topology = house()
        router = topology.nodes[UUID(ROUTER)]
        for limit, expected in ((70, {"bssid": R_5A, "stations": 14, "utilization": 60}),
                                (50, {"bssid": R_5A, "stations": 14, "utilization": 60, "loaded": True})):
            rows = SimpleNamespace(_heard_radios={R_5A: {"bssid": R_5A, "stations": 14, "utilization": 60}},
                                   thresholds={**DEFAULTS, RADIO_LOADED_PERCENT: limit})
            self.assertEqual(NodeRows._radios_heard(rows, router), [expected])

    def test_an_open_network_is_a_finding_with_the_equipment_that_broadcasts_it(self):
        nodes = radio_nodes(house())
        found = security_findings(nodes, heard(R_24_GUEST=(1, "open"), R_5A_GUEST=(48, "open"), R_24=(1, "wpa2")), ())
        token = finding_token("open", "Demo-Guests", ["open"])
        self.assertEqual(found, [{"kind": "open", "ssid": "Demo-Guests", "node_ids": [ROUTER], "token": token, "seen": False}])
        self.assertTrue(security_findings(nodes, heard(R_24_GUEST=(1, "open")), {token})[0]["seen"])

    def test_a_network_protected_in_two_ways_is_a_finding_that_names_each_way(self):
        nodes = radio_nodes(house())
        found = security_findings(nodes, heard(R_24=(1, "wpa2_wpa3"), R_5A=(48, "wpa2_wpa3"), H_24=(1, "wpa2"), C_24=(1, "wpa2")), ())
        self.assertEqual(found, [{
            "kind": "mismatch", "ssid": "Demo", "token": finding_token("mismatch", "Demo", ["wpa2", "wpa2_wpa3"]), "seen": False,
            "protections": [{"security": "wpa2", "node_ids": sorted([HALL, CELLAR])}, {"security": "wpa2_wpa3", "node_ids": [ROUTER]}]}])
        same = security_findings(nodes, heard(R_24=(1, "wpa2"), H_24=(1, "wpa2"), C_24=(1, "wpa2")), ())
        self.assertEqual(same, [], "protected the same way everywhere")

    def test_a_6_ghz_radio_is_not_compared_with_the_others(self):
        nodes = radio_nodes(house())
        self.assertEqual(security_findings(nodes, heard(R_5A=(48, "wpa2_wpa3"), R_6=(37, "wpa3"), H_5=(48, "wpa2_wpa3")), ()), [])

    def test_a_finding_seen_stays_seen_while_it_says_the_same_thing(self):
        nodes = radio_nodes(house())
        before = security_findings(nodes, heard(R_24=(1, "wpa2_wpa3"), H_24=(1, "wpa2")), ())[0]["token"]
        self.assertTrue(security_findings(nodes, heard(R_24=(1, "wpa2_wpa3"), H_24=(1, "wpa2"), C_24=(1, "wpa2")), {before})[0]["seen"],
                        "another access point of the same kind changes nothing")
        self.assertFalse(security_findings(nodes, heard(R_24=(1, "wpa3"), H_24=(1, "wpa2")), {before})[0]["seen"],
                         "another protection is another finding")

    def test_the_findings_seen_are_read_back_one_by_one(self):
        good = finding_token("open", "Demo", ["open"])
        stored = [good, "short", 7, None, "Z" * 16, good.upper()]
        self.assertEqual(seen_tokens(stored), frozenset({good}))
        self.assertEqual(seen_tokens_in_order(stored), [good])
        self.assertEqual(seen_tokens("text"), frozenset())
        self.assertGreaterEqual(MAX_SEEN, 64)

    def test_the_options_publish_the_findings_seen_and_ask_for_a_refresh(self):
        token = finding_token("open", "Demo", ["open"])
        with patch("custom_components.ha_network_center.storage.incident_journal.Store"):
            runtime = Runtime(MagicMock(), Topology([]), "synthetic-entry", None)
        runtime.request_refresh = MagicMock()
        runtime.apply_supervision_options({WIFI_SECURITY_SEEN: [token, "damaged", 3]})
        self.assertEqual(runtime.security_seen, frozenset({token}))
        runtime.request_refresh.assert_called_once_with(None)
        runtime.request_refresh.reset_mock()
        runtime.apply_supervision_options({WIFI_SECURITY_SEEN: [token]})
        runtime.request_refresh.assert_not_called()

    def test_the_backup_carries_the_findings_seen(self):
        token = finding_token("open", "Demo", ["open"])
        entry = SimpleNamespace(data={"nodes": []}, options={WIFI_SECURITY_SEEN: [token]})
        self.assertEqual(full_backup(entry)["supervision"][WIFI_SECURITY_SEEN], [token])


class ReviewCommandTests(TestCase):
    def command(self, findings, options=None):
        stored = SimpleNamespace(state=ConfigEntryState.LOADED, options=dict(options or {}), data={"nodes": []}, entry_id="entry",
                                 runtime_data=SimpleNamespace(wifi_security=lambda: findings))
        hass = MagicMock()
        hass.config_entries.async_entries.return_value = [stored]
        hass.config_entries.async_update_entry.side_effect = lambda entry, options=None, **_: setattr(entry, "options", options)
        connection = MagicMock()
        connection.user.is_admin = True
        return hass, stored, connection, declaration_commands.acknowledge_wifi_security.__wrapped__

    def test_a_listed_finding_is_marked_as_seen_and_can_be_put_back_to_review(self):
        token, other = finding_token("open", "Demo-Guests", ["open"]), finding_token("open", "Other", ["open"])
        hass, entry, connection, handler = self.command([{"kind": "open", "token": token}])
        handler(hass, connection, {"id": 1, "token": token, "seen": True})
        self.assertEqual(entry.options[WIFI_SECURITY_SEEN], [token])
        connection.send_result.assert_called_with(1, {"seen": True})
        writes = hass.config_entries.async_update_entry.call_count
        handler(hass, connection, {"id": 2, "token": token, "seen": True})
        self.assertEqual(hass.config_entries.async_update_entry.call_count, writes, "the same answer writes nothing")
        handler(hass, connection, {"id": 3, "token": other, "seen": True})
        self.assertEqual(connection.send_error.call_args.args[:2], (3, "not_found"))
        self.assertEqual(entry.options[WIFI_SECURITY_SEEN], [token])
        handler(hass, connection, {"id": 4, "token": token, "seen": False})
        self.assertEqual(entry.options[WIFI_SECURITY_SEEN], [])
        handler(hass, connection, {"id": 5, "token": other, "seen": False})
        connection.send_result.assert_called_with(5, {"seen": False})

    def test_the_oldest_findings_seen_leave_first_and_damaged_ones_are_dropped(self):
        token = finding_token("open", "Demo-Guests", ["open"])
        kept = [finding_token("open", f"Network {index}", ["open"]) for index in range(MAX_SEEN)]
        hass, entry, connection, handler = self.command([{"kind": "open", "token": token}], {WIFI_SECURITY_SEEN: ["damaged", *kept]})
        handler(hass, connection, {"id": 1, "token": token, "seen": True})
        self.assertEqual(entry.options[WIFI_SECURITY_SEEN], [*kept[1:], token])

    def test_only_a_token_is_accepted(self):
        schema = declaration_commands.acknowledge_wifi_security._ws_schema
        for refused in ("", "abc", "g" * 16, "A" * 16, "0" * 17):
            with self.subTest(token=refused), self.assertRaises(vol.Invalid):
                schema({"type": "ha_network_center/acknowledge_wifi_security", "id": 1, "token": refused, "seen": True})


class ListenerFactTests(TestCase):
    def entry(self, entity_id, object_id, listener=LISTENER):
        return SimpleNamespace(entity_id=entity_id, unique_id=f"hnc_listener_{listener}_{object_id}", platform="mqtt",
                               disabled_by=None, device_id="listener-device")

    def index(self, *entries):
        return ListenerIndex.read(SimpleNamespace(entities={item.entity_id: item for item in entries}))

    def test_the_measure_sensors_of_a_radio_are_recognised_apart_from_the_radio(self):
        compact = R_5A.replace(":", "")
        index = self.index(self.entry("sensor.radio", f"radio_{compact}"), self.entry("sensor.stations", f"radio_{compact}_stations"),
                           self.entry("sensor.busy", f"radio_{compact}_utilization"))
        listener = index.listeners[LISTENER]
        self.assertEqual(listener.radios, ["sensor.radio"])
        self.assertEqual(listener.measures, {compact: {"stations": "sensor.stations", "utilization": "sensor.busy"}})
        self.assertIsNone(listener_object(self.entry("sensor.x", f"radio_{compact}_signal_2")))

    def test_protection_aids_and_load_are_read_with_the_radio(self):
        compact = R_5A.replace(":", "")
        index = self.index(self.entry("sensor.radio", f"radio_{compact}"), self.entry("sensor.stations", f"radio_{compact}_stations"),
                           self.entry("sensor.busy", f"radio_{compact}_utilization"))
        states = {"sensor.radio": State("sensor.radio", "48", {"bssid": R_5A, "band": "5", "channel": 48, "security": "wpa2_wpa3",
                                                               "roaming": ["v", "k", "x"]}),
                  "sensor.stations": State("sensor.stations", "14"), "sensor.busy": State("sensor.busy", "78")}
        self.assertEqual(heard_radios(index, states, {R_5A: ROUTER}), {R_5A: {
            "bssid": R_5A, "band_ghz": 5.0, "channel": 48, "security": "wpa2_wpa3", "roaming": ["k", "v"], "stations": 14, "utilization": 78}})
        states["sensor.radio"] = State("sensor.radio", "48", {"bssid": R_5A, "band": "5", "security": "wpa9", "roaming": "kv"})
        states["sensor.stations"], states["sensor.busy"] = State("sensor.stations", "unknown"), State("sensor.busy", "unavailable")
        self.assertEqual(heard_radios(index, states, {R_5A: ROUTER}), {R_5A: {"bssid": R_5A, "band_ghz": 5.0}})

    def test_the_most_recent_measure_between_two_listeners_is_read(self):
        compact, second = R_5A.replace(":", ""), "020000000002"
        index = self.index(self.entry("sensor.radio", f"radio_{compact}"), self.entry("sensor.busy", f"radio_{compact}_utilization"),
                           self.entry("sensor.busy_2", f"radio_{compact}_utilization", second))

        def busy(entity_id, value, at):
            moment = datetime.fromtimestamp(at, UTC)
            return State(entity_id, value, last_changed=moment, last_reported=moment, last_updated=moment)

        states = {"sensor.radio": State("sensor.radio", "48", {"bssid": R_5A, "band": "5"}),
                  "sensor.busy": busy("sensor.busy", "20", 1000), "sensor.busy_2": busy("sensor.busy_2", "80", 2000)}
        self.assertEqual(heard_radios(index, states, {R_5A: ROUTER})[R_5A]["utilization"], 80)
        states["sensor.busy_2"] = busy("sensor.busy_2", "unknown", 3000)
        self.assertEqual(heard_radios(index, states, {R_5A: ROUTER})[R_5A]["utilization"], 20, "the listener that no longer hears it says nothing")
        self.assertNotIn(R_5B, heard_radios(index, states, {R_5A: ROUTER}), "a measure alone names no radio")


class JournalTests(TestCase):
    """One refresh tells a change that held: its subject, its values and what the Journal reads."""

    def runtime(self, topology):
        return SimpleNamespace(
            topology=topology, paused_since=None, radio_changes=RadioChangeTracker(), radio_loads=RadioLoads(), _radio_changes_topology=None,
            thresholds=dict(DEFAULTS), hass=MagicMock(), entry_id="entry", save_kept=MagicMock(),
            _radio_nodes=lambda: radio_nodes(topology))

    def track(self, runtime, facts, now):
        with patch("custom_components.ha_network_center.runtime.wifi_refresh.record_change") as record:
            WifiRefresh._track_radios(runtime, SimpleNamespace(heard_radios=facts), now)
        return [(call.args[2], call.kwargs) for call in record.call_args_list]

    def test_a_channel_change_names_the_radio_by_its_band_and_place(self):
        runtime = self.runtime(house())
        self.assertEqual(self.track(runtime, heard(R_5B=(100, "wpa2")), 1000), [])
        self.assertTrue(runtime.save_kept.called, "the starting point is kept")
        self.assertEqual(self.track(runtime, heard(R_5B=(116, "wpa2")), 2000), [])
        told = self.track(runtime, heard(R_5B=(116, "wpa2")), 2000 + STABLE)
        self.assertEqual(len(told), 1)
        kind, change = told[0]
        self.assertEqual(kind, "radio_channel_changed")
        self.assertEqual((change["key"], change["name"], change["node"], change["sources"]), (ROUTER, "Router", ROUTER, ["wifi_listener"]))
        self.assertEqual((change["before"], change["after"], change["field"], change["count"]), (100, 116, "channel", 1))
        self.assertNotIn("occurred_at", change, "dated from the moment it is told, like the other Wi-Fi changes")
        self.assertEqual(change["facts"], {"band_ghz": 5.0, "index": 2})
        self.assertLessEqual(set(change["facts"]), set(FACTS["radio_channel_changed"]), "the Journal keeps these facts")

    def test_a_mesh_that_changes_together_names_the_router_first_and_the_others(self):
        runtime = self.runtime(house())
        self.track(runtime, heard(R_24=(1, "wpa2"), H_24=(1, "wpa2"), C_24=(1, "wpa2")), 1000)
        self.track(runtime, heard(R_24=(6, "wpa2"), H_24=(6, "wpa2"), C_24=(6, "wpa2")), 2000)
        told = self.track(runtime, heard(R_24=(6, "wpa2"), H_24=(6, "wpa2"), C_24=(6, "wpa2")), 2000 + STABLE)
        self.assertEqual(len(told), 1)
        change = told[0][1]
        self.assertEqual((change["name"], change["count"], change["facts"]), ("Router", 3, {"others": ["Cellar", "Hall"], "band_ghz": 2.4}))

    def test_a_protection_change_names_the_network(self):
        runtime = self.runtime(house())
        self.track(runtime, heard(H_24=(1, "wpa2")), 1000)
        self.track(runtime, heard(H_24=(1, "wpa2_wpa3")), 2000)
        kind, change = self.track(runtime, heard(H_24=(1, "wpa2_wpa3")), 2000 + STABLE)[0]
        self.assertEqual((kind, change["name"], change["before"], change["after"], change["field"], change["facts"]),
                         ("network_security_changed", "Hall", "wpa2", "wpa2_wpa3", "security", {"ssid": "Demo"}))
        self.assertLessEqual(set(change["facts"]), set(FACTS["network_security_changed"]))

    def test_a_refresh_counts_the_changes_on_the_local_day_and_groups_the_write_of_the_counts(self):
        runtime = self.runtime(house())
        zone = ZoneInfo("Pacific/Auckland")
        # 11:00 UTC on the 20th is already the 21st there: the count belongs to the local day.
        start = datetime(2026, 12, 20, 11, 0, tzinfo=UTC).timestamp()
        with patch("custom_components.ha_network_center.runtime.wifi_refresh.dt_util.DEFAULT_TIME_ZONE", zone):
            self.track(runtime, heard(R_5B=(100, None)), start)
            runtime.save_kept.reset_mock()
            for n, channel in enumerate((116, 100, 116), 1):
                self.assertEqual(self.track(runtime, heard(R_5B=(channel, None)), start + n * 120), [])
        self.assertEqual([item["count"] for item in runtime.radio_changes.unsettled(["2026-12-21"])], [3])
        self.assertEqual(runtime.radio_changes.unsettled(["2026-12-20"]), [])
        self.assertEqual({call.args[0] for call in runtime.save_kept.call_args_list}, {GROUPED_WRITE_SECONDS},
                         "counts alone wait for the grouped write")

    def test_nothing_is_told_while_supervision_is_paused_or_nothing_is_heard(self):
        runtime = self.runtime(house())
        self.track(runtime, heard(R_5B=(100, None)), 1000)
        runtime.paused_since = 1500.0
        self.assertEqual(self.track(runtime, heard(R_5B=(116, None)), 2000), [])
        self.assertEqual(self.track(runtime, heard(R_5B=(116, None)), 2000 + STABLE), [])
        runtime.paused_since = None
        # The listeners' source turned off: nothing is heard, and nothing is concluded from it.
        self.assertEqual(self.track(runtime, {}, 9000), [])
        self.assertEqual(runtime.radio_changes.held[CHANNEL, ROUTER, R_5B], 100)

    def test_the_daily_bound_of_the_wifi_changes_applies(self):
        runtime = self.runtime(house())
        runtime.thresholds["attachment_daily_lines"] = 1
        now, told = 1000.0, 0
        for channel in (100, 116, 132):
            self.track(runtime, heard(R_5B=(channel, None)), now)
            told += len(self.track(runtime, heard(R_5B=(channel, None)), now + STABLE))
            now += STABLE + 10
        self.assertEqual(told, 1)


class UnnamedNetworkTests(TestCase):
    """A BSSID declared without a network name gives its radio's channel, and no protection to tell."""

    UNNAMED = "02:00:5e:20:03:12"

    def nodes(self):
        records = {
            ROUTER: {"name": "Router", "node_type": "router", "is_root": True, "wifi_radios": [
                {"band_ghz": 5, "networks": [{"ssid": "Demo", "bssid": R_5A}, {"bssid": self.UNNAMED}]},
                {"band_ghz": 2.4, "networks": [{"bssid": R_24}]}]},
        }
        return radio_nodes(parse_nodes([NODE({"node_id": key, **value}) for key, value in records.items()]))

    def test_a_named_and_an_unnamed_network_heard_together_break_nothing(self):
        nodes = self.nodes()
        facts = heard(R_5A=(36, "wpa2"), R_24=(1, "open"))
        facts[self.UNNAMED] = {"bssid": self.UNNAMED, "channel": 36, "security": "wpa3"}
        self.assertEqual(security_findings(nodes, facts, ()), [], "an unnamed network is neither open nor a second protection")
        readings = radio_readings(nodes, facts)
        self.assertEqual([(r.field, r.subject, r.value) for r in readings],
                         [(CHANNEL, R_5A, 36), (CHANNEL, R_24, 1), (SECURITY, "Demo", "wpa2")],
                         "the unnamed BSSIDs still give the channel of their radio")
        tracker = RadioChangeTracker()
        tracker.observe(readings, 0.0)
        tracker.settle(STABLE, STABLE, WINDOW)
        self.assertEqual(tracker.export(), [[CHANNEL, ROUTER, R_24, 1], [CHANNEL, ROUTER, R_5A, 36], [SECURITY, ROUTER, "Demo", "wpa2"]])
        self.assertEqual(declared_subjects(nodes), {(CHANNEL, ROUTER, R_5A), (CHANNEL, ROUTER, R_24), (SECURITY, ROUTER, "Demo")})

    def test_any_declaration_heard_with_anything_is_read_without_failing(self):
        """A fixed-seed probe: declared radios with or without names, bands and BSSIDs, heard with any facts."""
        import json
        import random
        chance = random.Random(20261222)
        addresses = [f"02:00:5e:21:00:{n:02x}" for n in range(1, 13)]
        junk = [None, True, 0, -1, 1, 36, 149, 251, 2 ** 40, 1.5, float("nan"), "", "open", "wpa2", "wpa3", "x", [], {}, ["k", 7]]
        for _ in range(1500):
            free = addresses[:]
            chance.shuffle(free)
            radios = []
            for _radio in range(chance.randint(1, 4)):
                networks = []
                for name in chance.sample(["Demo", "Demo-IoT", "Demo-Guests", None, None], chance.randint(1, 3)):
                    network = {"ssid": name} if name else {}
                    if free and (name is None or chance.random() < 0.8):
                        network["bssid"] = free.pop()
                    if network and network not in networks:
                        networks.append(network)
                band = chance.choice([2.4, 5, 6, None])
                if networks and not (band is None and any(radio.get("band_ghz") is None for radio in radios)):
                    radios.append({**({"band_ghz": band} if band else {}), "networks": networks})
            try:
                nodes = radio_nodes(parse_nodes([NODE({"node_id": ROUTER, "name": "Router", "node_type": "router",
                                                       "is_root": True, "wifi_radios": radios})]))
            except vol.Invalid:
                continue
            facts = {address: {key: chance.choice(junk) for key in chance.sample(["bssid", "band_ghz", "channel", "security", "roaming",
                                                                                  "stations", "utilization"], chance.randint(0, 7))}
                     for address in addresses if chance.random() < 0.8}
            tracker = RadioChangeTracker()
            tracker.observe(radio_readings(nodes, facts), 0.0)
            tracker.settle(STABLE, STABLE, WINDOW)
            json.dumps([security_findings(nodes, facts, ()), tracker.export(), sorted(declared_subjects(nodes))], allow_nan=False)
