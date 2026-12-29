"""What an administrator decides while supervision is paused shows at once, on what was read when the pause began."""

from __future__ import annotations

import unittest
from contextlib import contextmanager
from datetime import UTC, datetime
from unittest.mock import MagicMock, patch
from uuid import UUID

from homeassistant.core import CoreState, State

from custom_components.ha_network_center.model.topology import parse_nodes
from custom_components.ha_network_center.runtime import coordinator
from custom_components.ha_network_center.runtime.coordinator import Runtime
from custom_components.ha_network_center.sources.provider_settings import DISABLED_SOURCES, SourceStates

ROUTER, SWITCH, SCREEN, NAS = (UUID(int=index) for index in range(1, 5))
START = 1_800_000_000.0
PACKAGE = "custom_components.ha_network_center"
PAUSED = {"supervision_enabled": False}
RECORDS = [
    {"node_id": str(ROUTER), "name": "Synthetic router", "node_type": "router", "is_root": True, "state_entity": "binary_sensor.router"},
    {"node_id": str(SWITCH), "name": "Synthetic switch", "node_type": "switch", "parent_id": str(ROUTER), "link": "wired",
     "state_entity": "binary_sensor.switch"},
    {"node_id": str(SCREEN), "name": "Synthetic screen", "parent_id": str(SWITCH), "link": "wired", "state_entity": "binary_sensor.screen"},
    {"node_id": str(NAS), "name": "Synthetic NAS", "parent_id": str(ROUTER), "link": "wired", "state_entity": "binary_sensor.nas",
     "service_entities": ["binary_sensor.web"], "power_switch": "switch.nas"},
]


class PauseTests(unittest.TestCase):
    def setUp(self):
        self.now = START
        self.states = {}
        for name in ("router", "switch", "screen", "nas", "web"):
            self.says(name, "on")
        self.timers = []
        self.hass = MagicMock()
        self.hass.state = CoreState.running
        self.hass.config.components = set()
        self.hass.states.get = self.states.get
        with patch(f"{PACKAGE}.storage.incident_journal.Store"):
            self.target = Runtime(self.hass, parse_nodes(RECORDS), "synthetic-entry", None)
        self.target.source_states = SourceStates(self.hass, set())
        self.target.alerts_ready = True
        self.target.node_entities = MagicMock()
        self.told = []
        registry = MagicMock()
        registry.entities = {}
        registry.async_get = lambda entity_id: None
        for module in ("runtime.coordinator", "sources.provider_settings"):
            self.enterContext(patch(f"{PACKAGE}.{module}.er")).async_get.return_value = registry
        for module in ("runtime.source_reading", "runtime.coordinator"):
            self.enterContext(patch(f"{PACKAGE}.{module}.dr"))
        for module in ("runtime.coordinator", "runtime.maintenance_state", "alerts.alert_delivery"):
            self.enterContext(patch(f"{PACKAGE}.{module}.record_change", side_effect=lambda _hass, _entry, kind, **_facts: self.told.append(kind)))
        for module in ("async_track_state_change_event", "async_track_time_interval"):
            self.enterContext(patch.object(coordinator, module))
        self.enterContext(patch.object(coordinator, "async_track_point_in_utc_time", side_effect=self.track))
        clock = self.enterContext(patch.object(coordinator.dt_util, "utcnow"))
        clock.side_effect = lambda: datetime.fromtimestamp(self.now, UTC)

    def says(self, name, value):
        """What an entity says from now on."""
        moment = datetime.fromtimestamp(self.now, UTC)
        entity_id = ("switch." if name == "plug" else "binary_sensor.") + ("nas" if name == "plug" else name)
        self.states[entity_id] = State(entity_id, value, {"device_class": "connectivity"},
                                       last_changed=moment, last_reported=moment, last_updated=moment)

    def track(self, _hass, action, point):
        timer = [point.timestamp(), action]
        self.timers.append(timer)
        return lambda: self.timers.remove(timer)

    @contextmanager
    def unread(self):
        """Nothing of what happens inside reads a source, nor tells anything but the decision itself."""
        fired = self.hass.bus.async_fire.call_count
        with patch.object(self.target, "_read_sources", side_effect=AssertionError("a source is read")), \
                patch.object(self.target, "tell_listener_versions") as versions, \
                patch.object(self.target.listener_slots, "reconcile") as slots, \
                patch.object(self.target.channel_watch, "follow") as channels:
            yield
        for effect in (versions, slots, channels):
            effect.assert_not_called()
        self.assertIsNone(self.target.refresh_failure)
        self.assertEqual(self.hass.bus.async_fire.call_count, fired, "no incident is announced")

    def pause(self, **options):
        self.target.apply_supervision_options({**PAUSED, "supervision_changed_at": self.now, **options})

    def resume(self):
        self.target.apply_supervision_options({"supervision_changed_at": self.now})

    def rows(self):
        return {UUID(row["node_id"]): row for row in self.target.snapshot["nodes"]}

    def status(self, *node_ids):
        rows = self.rows()
        return [str(rows[node_id]["effective_status"]) for node_id in node_ids]

    def test_a_maintenance_shows_at_once_and_its_undo_too(self):
        self.target.start()
        self.pause()
        before = self.target.snapshot
        self.assertEqual(self.status(SWITCH, SCREEN, NAS), ["online"] * 3)
        self.now += 3600
        for name in ("screen", "nas"):
            self.says(name, "off")
        del self.states["binary_sensor.web"]
        with self.unread():
            change = self.target.set_maintenance(True, SWITCH, duration=600)
        rows = self.rows()
        self.assertEqual((rows[SWITCH]["maintenance"], rows[SWITCH]["maintenance_until"]), (True, self.now + 600))
        self.assertEqual((self.status(SWITCH), rows[SCREEN]["maintenance_inherited"]), (["maintenance"], True))
        held = {UUID(row["node_id"]): row for row in before["nodes"]}
        self.assertIs(rows[NAS], held[NAS], "what is not concerned keeps what was read, its services included")
        self.assertEqual([service["quality"] for service in rows[NAS]["services"]], ["incompatible_source"])
        self.assertEqual(self.target.health[SWITCH].read, "online")
        with self.unread():
            self.assertTrue(self.target.undo_maintenance(change))
        self.assertEqual({key: value for key, value in self.target.snapshot.items() if key != "address_plans"},
                         {key: value for key, value in before.items() if key != "address_plans"})
        self.assertEqual((self.told, self.timers), ([], []))

    def test_the_maintenance_of_the_whole_network_and_its_end_show_at_their_hour(self):
        self.target.start()
        self.pause()
        with self.unread():
            self.target.set_maintenance(True, duration=600)
            self.target.set_maintenance(True, NAS, duration=60)
        self.assertTrue(self.target.snapshot["global_maintenance"])
        self.assertEqual(self.target.snapshot["lan"]["status"], "maintenance")
        self.assertEqual([at for at, _action in self.timers], [START + 60], "one timer, for the first to end")
        self.now = START + 60
        with self.unread():
            self.timers[0][1](None)
        self.assertEqual((self.rows()[NAS]["maintenance"], self.target.snapshot["global_maintenance"]), (False, True))
        self.assertEqual([at for at, _action in self.timers], [START + 600])
        self.now = START + 600
        with self.unread():
            self.timers[0][1](None)
        self.assertEqual((self.target.snapshot["global_maintenance"], self.target.snapshot["global_maintenance_until"]), (False, None))
        self.assertEqual((self.status(ROUTER, SWITCH, SCREEN, NAS), self.timers), (["online"] * 4, []))

    def test_no_timer_is_left_by_the_resume_nor_by_an_unload(self):
        self.target.start()
        self.assertTrue(self.target.set_maintenance(True, NAS, duration=60).written)
        self.assertEqual(self.timers, [], "the refreshes end it while supervision runs")
        self.pause()
        self.assertEqual([at for at, _action in self.timers], [START + 60], "one set before the pause ends during it too")
        self.resume()
        self.assertEqual((self.timers, self.target._held), ([], None))
        self.pause()
        self.target.stop()
        self.assertEqual(self.timers, [])

    def test_a_failed_refresh_leaves_the_end_of_a_maintenance_planned(self):
        self.target.start()
        self.pause()
        with patch.object(self.target, "_build_snapshot", side_effect=ValueError("synthetic")), \
                self.assertLogs(coordinator._LOGGER, "ERROR"), patch.object(coordinator, "ir"):
            self.target.set_maintenance(True, NAS, duration=60)
        self.assertEqual([at for at, _action in self.timers], [START + 60])
        self.now = START + 60
        with patch.object(coordinator, "ir"):
            self.timers[0][1](None)
        self.assertEqual((self.rows()[NAS]["maintenance"], self.target.refresh_failure), (False, None))

    def test_a_declared_switch_off_shows_at_once_whatever_was_read(self):
        self.says("plug", "off")
        self.target.start()
        self.pause()
        self.assertEqual(self.status(NAS, SCREEN), ["powered_off", "online"], "the plug says off")
        with self.unread():
            self.target.set_switched_off(SCREEN, True)
        self.assertEqual((self.status(NAS, SCREEN), self.rows()[SCREEN]["switched_off_since"]), (["powered_off"] * 2, START))
        with self.unread():
            self.target.set_switched_off(SCREEN, False)
        self.assertEqual(self.status(NAS, SCREEN), ["powered_off", "online"])
        self.assertEqual(self.told, ["switched_off", "switched_off_withdrawn"], "the decision alone is told")

    def test_what_was_failing_stands_and_its_incident_waits_for_the_resume(self):
        self.target.start()
        self.says("nas", "off")
        self.target.refresh()
        self.now += 130
        self.says("nas", "off")
        self.says("screen", "off")
        self.target.refresh()
        self.assertEqual((self.status(NAS, SCREEN), len(self.target.incidents)), (["offline", "online"], 1))
        incidents = dict(self.target.incidents)
        waiting = self.target.health[SCREEN].pending_since
        self.pause()
        with self.unread():
            self.target.set_maintenance(True, NAS, SCREEN)
            self.assertEqual(self.status(NAS, SCREEN), ["maintenance"] * 2)
            self.target.set_maintenance(False, NAS, SCREEN)
        self.assertEqual((self.status(NAS, SCREEN), self.target.incidents), (["offline", "online"], incidents))
        self.assertEqual(self.target.health[SCREEN].pending_since, waiting, "the grace that was under way goes on")
        with self.unread():
            self.target.set_maintenance(True, NAS)
        self.resume()
        self.assertEqual((self.status(NAS), self.target.incidents), (["maintenance"], {}), "it ends once supervision is back")

    def test_a_failure_that_shows_with_the_end_of_a_maintenance_waits_its_grace_from_the_resume(self):
        self.target.start()
        self.target.set_maintenance(True, NAS)
        self.says("nas", "off")
        self.target.refresh()
        self.pause()
        with self.unread():
            self.target.set_maintenance(False, NAS)
        self.assertEqual((self.status(NAS), self.target.health[NAS].pending_since), (["unknown"], None))
        self.now += 7200
        self.says("nas", "off")
        self.resume()
        self.assertEqual((self.status(NAS), self.target.health[NAS].pending_since, self.target.incidents), (["unknown"], self.now, {}))
        self.now += 121
        self.says("nas", "off")
        self.target.refresh()
        self.assertEqual((self.status(NAS), len(self.target.incidents)), (["offline"], 1))

    def test_a_failure_a_maintenance_covered_before_the_pause_goes_on_as_it_was(self):
        """Another decision neither restarts its grace nor makes its connectivity unknown at the resume."""
        self.target.start()
        self.says("nas", "off")
        self.target.refresh()
        self.now += 130
        self.says("nas", "off")
        self.target.set_maintenance(True, NAS)
        since = self.target.health[NAS].pending_since
        self.assertEqual((self.target.health[NAS].read, since), ("offline", START))
        self.pause()
        with self.unread():
            self.target.set_maintenance(True, SCREEN)
        self.assertEqual((self.target.health[NAS].read, self.target.health[NAS].pending_since), ("offline", since))
        self.now += 3600
        self.says("nas", "off")
        self.resume()
        self.assertEqual((self.status(NAS), self.target.health[NAS].read, self.target.health[NAS].pending_since), (["maintenance"], "offline", since))

    def test_a_start_during_a_pause_reads_again_once_the_sources_answer(self):
        states = dict(self.states)
        self.states.clear()
        self.target.paused_since = START
        self.target.start()
        self.assertEqual(self.status(ROUTER, NAS), ["unknown"] * 2, "nothing has given its entities back yet")
        self.states.update(states)
        self.target.read_once_started()
        self.assertEqual(self.status(ROUTER, SWITCH, SCREEN, NAS), ["online"] * 4)
        self.assertEqual((self.told, self.target.incidents), ([], {}))
        self.resume()
        with patch.object(self.target, "refresh") as refresh:
            self.target.read_once_started()
        refresh.assert_not_called()

    def test_a_shorter_grace_opens_nothing_during_a_pause(self):
        self.target.start()
        self.says("nas", "off")
        self.target.refresh()
        self.now += 10
        self.target.refresh()
        self.pause()
        with self.unread():
            self.pause(failure_grace_seconds=0)
        self.assertEqual((self.target.snapshot["supervision"]["failure_grace_seconds"], self.status(NAS)), (0, ["online"]))

    def test_the_sources_are_read_again_only_when_something_else_is_to_be_read(self):
        self.target.start()
        self.assertIsNone(self.target._held, "nothing is kept while supervision runs")
        reads = MagicMock(side_effect=self.target._read_sources)
        self.target._read_sources = reads
        self.pause()
        self.assertEqual(reads.call_count, 1, "once when the pause begins")
        self.target.apply_display_options({"status_animations": False})
        self.assertEqual((self.target.snapshot["display"]["animations"], reads.call_count), (False, 1))
        self.says("nas", "off")
        self.target.update_topology(parse_nodes([{**record, "name": record["name"] + " 2"} for record in RECORDS]), None)
        self.assertEqual((reads.call_count, self.rows()[NAS]["name"]), (2, "Synthetic NAS 2"), "another tree")
        self.target.apply_wan_options({"wan_connectivity_entity": "binary_sensor.wan"})
        self.assertEqual(reads.call_count, 3, "another sensor of the Internet access")
        self.hass.loop.call_soon.side_effect = lambda action: action()
        self.pause(**{DISABLED_SOURCES: ["mqtt"]})
        self.assertEqual(reads.call_count, 4, "a source turned off")
        self.pause(**{DISABLED_SOURCES: ["mqtt"], "thresholds": {"signal_good_dbm": -50}})
        self.assertEqual(reads.call_count, 5, "a threshold: the levels shown follow the ones in force")
        self.target.set_maintenance(True, NAS)
        self.assertEqual(reads.call_count, 5)
        self.assertEqual(self.target.incidents, {})
        self.resume()
        self.assertGreater(reads.call_count, 5)

    def test_an_answer_in_to_do_shows_at_once(self):
        """Every decision the snapshot tells is taken into account when it is built, not when the sources are read."""
        self.target.start()
        self.pause()
        question = {"router_id": str(ROUTER), "reported": "Synthetic box", "by": "name", "integration": "Synthetic", "node_ids": [str(SCREEN)],
                    "state": "ask", "suggestion": {"node_id": str(ROUTER), "reason": "only"}}
        proposal = {"node_id": str(ROUTER), "ssid": "Demo", "entity": "sensor.synthetic"}
        self.target._held.readings.ap_questions.append(question)
        self.target._held.readings.radio_proposals.append(proposal)
        self.hass.loop.call_soon.side_effect = lambda action: action()
        self.target.refresh()
        self.assertEqual((self.target.snapshot["unknown_access_points"], len(self.target.snapshot["wifi_proposals"])), ([question], 1))
        with self.unread():
            self.pause(access_points_left=[[str(ROUTER), "synthetic box"]], refused_wifi_proposals=[[str(ROUTER), "Demo", None]],
                       identity_profiles={str(NAS): {"manufacturer": "Synthetic maker"}})
            self.target.apply_lost_sources({str(NAS): ("power_sensor",)})
        left = {key: value for key, value in question.items() if key != "suggestion"} | {"state": "left"}
        self.assertEqual(self.target.snapshot["unknown_access_points"], [left])
        self.assertEqual((self.target.snapshot["wifi_proposals"], self.rows()[NAS]["identity"]["manufacturer"]), ([], "Synthetic maker"))
        self.assertEqual(self.target.snapshot["lost_sources"], [{"node_id": str(NAS), "fields": ["power_sensor"]}])
        with self.unread():
            self.pause()
        self.assertEqual(self.target.snapshot["unknown_access_points"], [question], "asked again once the answer is taken back")


if __name__ == "__main__":
    unittest.main()
