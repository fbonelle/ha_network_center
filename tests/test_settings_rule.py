"""A setting never invents an event: an edited record keeps its state, or is read again at once and told as a setting."""

from __future__ import annotations

import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import UUID

from custom_components.ha_network_center.refresh_effects import EffectGuard
from custom_components.ha_network_center.absence_alerts import Absence, due_alerts
from custom_components.ha_network_center.alert_delivery import AlertQueue
from custom_components.ha_network_center.coordinator import Runtime
from custom_components.ha_network_center.setting_preview import PRESENCE_FIELDS
from custom_components.ha_network_center.health import Health, evaluate
from custom_components.ha_network_center.incidents import Incident, reconcile
from custom_components.ha_network_center.journal_day import DayInputs, assemble_day
from custom_components.ha_network_center.models import Node, Observation, Source, Status
from custom_components.ha_network_center.topology import Topology

ROOT, DEVICE, OTHER = (UUID(int=n) for n in range(1, 4))


def nodes(**device):
    return (Node(ROOT, "Synthetic router", node_type="router", is_root=True),
            Node(DEVICE, "Synthetic screen", parent_id=ROOT, state_entity="binary_sensor.screen", **device),
            Node(OTHER, "Synthetic lamp", parent_id=ROOT))


def reading(reachable, entity="binary_sensor.screen", at=0.0):
    return Observation(entity, "ping", DEVICE, Source.PING_ENTITY, at, at + 500, reachable, entity_id=entity)


class EvaluationTests(unittest.TestCase):
    def test_a_new_failure_waits_for_its_grace_but_a_changed_reading_decides_at_once(self):
        topology = Topology(nodes())
        online = evaluate(topology, [reading(True)], now=10)
        self.assertEqual(online[DEVICE].own, Status.ONLINE)
        waiting = evaluate(topology, [reading(False)], now=20, previous=online)
        self.assertEqual((waiting[DEVICE].own, waiting[DEVICE].reason), (Status.ONLINE, "pending"))
        decided = evaluate(topology, [reading(False)], now=20, previous=online, settled={DEVICE})
        self.assertEqual((decided[DEVICE].own, decided[DEVICE].reason), (Status.OFFLINE, "no_response"),
                         "the evidence at hand decides, without grace and without waiting as unknown")
        self.assertEqual(evaluate(topology, [reading(False)], now=20, previous=online, settled={OTHER})[DEVICE].reason, "pending")

    def test_declaring_an_absent_equipment_intermittent_and_back_never_reads_unknown(self):
        absent = evaluate(Topology(nodes()), [reading(False)], now=300, previous={DEVICE: Health(own=Status.OFFLINE)})
        self.assertEqual(absent[DEVICE].own, Status.OFFLINE)
        sleepy = Topology(nodes(sleepy=True))
        asleep = evaluate(sleepy, [reading(False)], now=310, previous=absent, settled={DEVICE})
        self.assertEqual(asleep[DEVICE].own, Status.SLEEPING)
        back = evaluate(Topology(nodes()), [reading(False)], now=320, previous=asleep, settled={DEVICE})
        self.assertEqual(back[DEVICE].own, Status.OFFLINE)
        # Without the rule the same change waits as unknown for the whole grace.
        self.assertEqual(evaluate(Topology(nodes()), [reading(False)], now=320, previous=asleep)[DEVICE].own, Status.UNKNOWN)

    def test_what_is_read_under_maintenance_or_a_declared_switch_off_is_kept(self):
        topology = Topology(nodes())
        paused = evaluate(topology, [reading(False)], now=100, previous={DEVICE: Health(own=Status.OFFLINE)}, maintenance={DEVICE})
        self.assertEqual((paused[DEVICE].own, paused[DEVICE].read), (Status.MAINTENANCE, Status.OFFLINE))
        off = evaluate(topology, [reading(True)], now=100, powered_off={DEVICE})
        self.assertEqual((off[DEVICE].own, off[DEVICE].read, off[DEVICE].reason), (Status.POWERED_OFF, Status.ONLINE, "power_conflict"))
        self.assertIsNone(evaluate(topology, [reading(True)], now=100)[DEVICE].read)


class IncidentTests(unittest.TestCase):
    def setUp(self):
        self.topology = Topology(nodes())
        self.active = {DEVICE: Incident(UUID(int=99), DEVICE, frozenset({DEVICE}), 0, 0, "confirmed", "normal")}

    def resolution(self, state, topology=None, settings=frozenset()):
        states = {ROOT: Health(own=Status.ONLINE, effective=Status.ONLINE), OTHER: Health(), DEVICE: state}
        active, changes = reconcile(topology or self.topology, states, self.active, 100, settings)
        return (changes[0].resolution if changes else None), DEVICE in active

    def test_an_incident_that_ends_because_of_a_setting_is_not_a_return(self):
        asleep = Health(own=Status.SLEEPING, effective=Status.SLEEPING)
        online = Health(own=Status.ONLINE, effective=Status.ONLINE, reason="reachable")
        self.assertEqual(self.resolution(asleep, settings={DEVICE}), ("setting_changed", False))
        self.assertEqual(self.resolution(online, settings={DEVICE}), ("setting_changed", False))
        self.assertEqual(self.resolution(asleep), ("suppressed", False))
        self.assertEqual(self.resolution(online), ("reachable", False))
        # Without evidence the incident stays, setting or not: nothing says the fault is over.
        self.assertEqual(self.resolution(Health(), settings={DEVICE}), (None, True))

    def test_an_equipment_observed_from_now_on_ends_its_incident(self):
        offline = Health(own=Status.OFFLINE, effective=Status.OFFLINE)
        observed = Topology(nodes(importance="ignored"))
        self.assertEqual(self.resolution(offline, observed), ("setting_changed", False))
        self.assertEqual(self.resolution(offline), (None, True))


def coordinator(topology, health, **values):
    fake = SimpleNamespace(
        topology=topology, health=dict(health), reassess={}, absences={}, ssid_history={}, observer_id=None,
        configuration_revision=0, _candidate_memo={}, _link_sources={}, stop=MagicMock(), start=MagicMock(),
        node_entities=MagicMock(), offline_since={}, setting_changes=frozenset(), hass=MagicMock(), entry_id="entry")
    fake.__dict__.update(values)
    fake.effects = EffectGuard()
    fake._tell_setting = lambda *args: Runtime._tell_setting(fake, *args)
    return fake


class TopologyChangeTests(unittest.TestCase):
    def setUp(self):
        self.before = Topology(nodes())
        self.state = Health(own=Status.OFFLINE, effective=Status.OFFLINE, pending_since=40.0, failure_key=("ping",), reason="no_response")
        self.episode = Absence(10.0, 30, notified_at=50.0)

    def changed(self, **device):
        fake = coordinator(self.before, {DEVICE: self.state, ROOT: Health(own=Status.ONLINE)}, absences={DEVICE: self.episode})
        Runtime.update_topology(fake, Topology(nodes(**device)), None)
        return fake

    def test_an_edit_that_does_not_change_how_presence_is_read_keeps_everything(self):
        moved = Topology((*nodes()[:2], Node(OTHER, "Synthetic lamp", parent_id=ROOT, node_type="switch"),))
        for device in ({"name": "Renamed"}, {"grace_period": 600}, {"importance": "critical"}, {"absence_alert_minutes": 5},
                       {"link": "wired", "speed_mbps": 1000}, {"notes": "Synthetic"}, {"area_id": "cellar"}):
            with self.subTest(device=device):
                device = dict(device)
                name = device.pop("name", None)
                fake = self.changed(**device) if name is None else coordinator(
                    self.before, {DEVICE: self.state}, absences={DEVICE: self.episode})
                if name is not None:
                    Runtime.update_topology(fake, Topology((nodes()[0], replace(nodes()[1], name=name), nodes()[2])), None)
                self.assertIs(fake.health[DEVICE], self.state)
                self.assertEqual((fake.reassess, fake.absences), ({}, {DEVICE: self.episode}))
        fake = coordinator(self.before, {DEVICE: self.state})
        Runtime.update_topology(fake, moved, None)
        self.assertIs(fake.health[DEVICE], self.state)

    def test_a_changed_way_of_reading_presence_is_read_again_at_once(self):
        for field, device in (("state_entity", {}), ("sleepy", {"sleepy": True}), ("connectivity_max_age", {"connectivity_max_age": 60}),
                              ("kuma_mode", {"kuma_mode": "service"}), ("tracking", {"importance": "ignored"}),
                              ("router_tracker", {"router_tracker": "device_tracker.screen", "tracker_router_id": ROOT})):
            with self.subTest(field=field):
                self.assertTrue(field == "tracking" or field in PRESENCE_FIELDS)
                if field == "state_entity":
                    fake = coordinator(self.before, {DEVICE: self.state}, absences={DEVICE: self.episode})
                    Runtime.update_topology(fake, Topology((nodes()[0], replace(nodes()[1], state_entity="binary_sensor.other"), nodes()[2])), None)
                else:
                    fake = self.changed(**device)
                self.assertEqual(fake.reassess, {DEVICE: ((field,), "offline")})
                self.assertEqual((fake.health[DEVICE].own, fake.health[DEVICE].pending_since, fake.health[DEVICE].failure_key),
                                 (Status.OFFLINE, None, ()), "the state is kept, the failure window of the old reading is not")
                self.assertEqual(fake.absences, {DEVICE: self.episode}, "the absence alert waits for what the new reading says")

    def test_two_edits_before_a_refresh_keep_the_state_held_before_the_first(self):
        fake = self.changed(sleepy=True)
        fake.health[DEVICE] = replace(fake.health[DEVICE], own=Status.SLEEPING)
        Runtime.update_topology(fake, Topology(nodes(sleepy=True, connectivity_max_age=60)), None)
        self.assertEqual(fake.reassess[DEVICE], (("connectivity_max_age",), "offline"))

    def test_another_observer_forgets_nothing_and_a_removed_record_is_dropped(self):
        fake = coordinator(self.before, {DEVICE: self.state, ROOT: Health(own=Status.ONLINE)}, absences={DEVICE: self.episode})
        Runtime.update_topology(fake, self.before, OTHER)
        self.assertEqual((fake.observer_id, fake.health[DEVICE], fake.absences), (OTHER, self.state, {DEVICE: self.episode}))
        fake.reassess = {DEVICE: (("sleepy",), "offline")}
        Runtime.update_topology(fake, Topology((nodes()[0], nodes()[2])), None)
        self.assertEqual((set(fake.health), fake.reassess), ({ROOT}, {}))


class AppliedSettingTests(unittest.TestCase):
    def applied(self, before, after, episode=None):
        fake = coordinator(Topology(nodes()), {DEVICE: after}, reassess={DEVICE: (("sleepy",), before)},
                           absences={DEVICE: episode} if episode else {}, offline_since={str(DEVICE): 5.0, "kept": 1.0})
        with patch("custom_components.ha_network_center.coordinator.record_change") as record, \
                patch("custom_components.ha_network_center.coordinator.persistent_notification") as notification:
            Runtime._apply_settings(fake)
        return fake, record, notification

    def test_a_state_a_setting_gave_is_told_as_an_intervention_and_ends_the_alert_silently(self):
        fake, record, notification = self.applied("offline", Health(own=Status.SLEEPING), Absence(10.0, 30, notified_at=50.0))
        self.assertEqual(record.call_args.args[2], "setting_applied")
        details = record.call_args.kwargs
        self.assertEqual((details["key"], details["before"], details["after"], details["facts"]),
                         (str(DEVICE), "offline", "sleeping", {"setting": ["sleepy"]}))
        notification.async_dismiss.assert_called_once_with(fake.hass, f"ha_network_center_absence_entry_{DEVICE}")
        self.assertEqual((fake.absences, fake.offline_since, fake.setting_changes, fake.reassess),
                         ({}, {"kept": 1.0}, frozenset({DEVICE}), {}))

    def test_a_setting_that_leaves_the_state_as_it_was_tells_nothing_and_keeps_the_alert(self):
        episode = Absence(10.0, 30, notified_at=50.0)
        fake, record, notification = self.applied("offline", Health(own=Status.OFFLINE), episode)
        record.assert_not_called()
        notification.async_dismiss.assert_not_called()
        self.assertEqual((fake.absences, fake.setting_changes, fake.reassess), ({DEVICE: episode}, frozenset(), {}))

    def test_a_return_a_setting_gave_is_neither_a_reconnection_nor_a_return_after_a_day(self):
        topology = Topology(nodes())
        row = {"node_id": str(DEVICE), "own_status": "online", "source": "ping_entity", "link": "wifi"}
        old = {"node_id": str(DEVICE), "own_status": "offline", "source": "ping_entity"}
        rule = {"connected": True, "minutes": 0}
        for by_setting in (True, False):
            fake = SimpleNamespace(
                snapshot={"nodes": [old]}, topology=topology, rule_scopes={DEVICE: "device:x"}, alert_rules={"device:x": rule},
                alerts_ready=True, offline_since={str(DEVICE): 0.0}, node_evidence={}, hass=MagicMock(), entry_id="entry",
                setting_changes=frozenset({DEVICE}) if by_setting else frozenset(), digests=MagicMock(),
                rule_text={"connected": "connected"}, scope_name=lambda scope: "scope", _deliver_group=MagicMock())
            with patch("custom_components.ha_network_center.alert_delivery.record_change") as record:
                AlertQueue._record_transitions(fake, {"nodes": [row]}, 90_000.0)
            self.assertEqual(fake._deliver_group.called, not by_setting)
            self.assertEqual(record.called, not by_setting)

    def test_a_changed_delay_keeps_the_absence_already_observed(self):
        topology = Topology(nodes(absence_alert_minutes=10))
        health = {key: Health(own=Status.ONLINE) for key in topology.nodes}
        health[DEVICE] = Health(own=Status.OFFLINE, reason="no_response")
        episodes: dict[UUID, Absence] = {}
        self.assertEqual(due_alerts(episodes, topology, health, 0.0), [])
        self.assertEqual(due_alerts(episodes, topology, health, 300.0), [])
        shorter = Topology(nodes(absence_alert_minutes=4))
        self.assertEqual([node.node_id for node in due_alerts(episodes, shorter, health, 310.0)], [DEVICE],
                         "five minutes were already observed: the shorter delay is due, not restarted")
        longer = Topology(nodes(absence_alert_minutes=60))
        self.assertEqual(due_alerts(episodes, longer, health, 400.0), [], "already notified, it is not notified again")
        self.assertEqual(episodes[DEVICE].minutes, 60)


class JournalTests(unittest.TestCase):
    def day(self, **values):
        base = {"start": 0.0, "end": 86_400.0, "names": {str(DEVICE): "Synthetic screen", str(ROOT): "Synthetic router"},
                "supervised": frozenset({str(DEVICE)}), "intermittent": frozenset(), "status": {}}
        return assemble_day(DayInputs(**{**base, **values}))

    @staticmethod
    def event(at, kind, node=DEVICE, **attributes):
        return (at, f"change-{at}-{kind}", {"event_type": kind, "equipment_key": str(node), "equipment_name": "Synthetic screen",
                                           "node_id": str(node), "change_id": f"{kind}-{at}", **attributes})

    def test_a_transition_a_setting_gave_is_told_by_the_setting_alone(self):
        status = {str(DEVICE): [(-10.0, "online"), (1_000.0, "sleeping"), (5_000.0, "online"), (9_000.0, "offline")]}
        result = self.day(status=status, events=[self.event(1_004.0, "setting_applied", before="online", after="sleeping",
                                                            facts={"setting": ["sleepy"], "ignored": "x"})])
        kinds = [(item["kind"], item["at"]) for item in result["entries"]]
        self.assertIn(("setting_applied", 1_004.0), kinds)
        self.assertNotIn(1_000.0, [at for _kind, at in kinds], "the transition of that moment is the setting's")
        self.assertIn(9_000.0, [at for _kind, at in kinds], "later transitions are told as before")
        line = next(item for item in result["entries"] if item["kind"] == "setting_applied")
        self.assertEqual((line["family"], line["detail"]["setting"], line["detail"]["before"], line["detail"]["after"]),
                         ("interventions", ["sleepy"], "online", "sleeping"))
        self.assertNotIn("ignored", line["detail"])

    def test_a_fault_a_setting_opened_says_so(self):
        incident = {"incident_id": "i", "cause": str(DEVICE), "affected": [str(DEVICE)], "opened_at": 2_000.0, "resolved_at": None,
                    "severity": "normal", "resolution": None}
        result = self.day(incidents=[incident], events=[self.event(2_003.0, "setting_applied", before="sleeping", after="offline",
                                                                   facts={"setting": ["sleepy"]})])
        fault = next(item for item in result["entries"] if item["kind"] == "fault")
        self.assertTrue(fault["detail"]["after_setting"])
        unrelated = self.day(incidents=[incident], events=[self.event(40_000.0, "setting_applied", facts={"setting": ["sleepy"]})])
        self.assertNotIn("after_setting", next(item for item in unrelated["entries"] if item["kind"] == "fault")["detail"])

    def test_the_devices_one_scan_discovers_together_make_one_line(self):
        found = [(500.0 + index, f"s{index}", {"event_type": "device_discovered", "equipment_key": f"mac:{index}",
                                              "equipment_name": name, "occurred_at": 500.0, "change_id": f"c{index}",
                                              "sources": ["dhcp"]})
                 for index, name in enumerate(("Synthetic plug", "Synthetic bulb", "Synthetic camera"))]
        alone = (9_000.0, "later", {"event_type": "device_discovered", "equipment_key": "mac:9", "equipment_name": "Synthetic kettle",
                                    "occurred_at": 9_000.0, "change_id": "c9"})
        result = self.day(events=[*found, alone])
        lines = [item for item in result["entries"] if item["family"] == "discovery"]
        self.assertEqual([item["kind"] for item in lines], ["device_discovered", "devices_discovered"])
        group = lines[1]["detail"]
        self.assertEqual((group["count"], [item["name"] for item in group["items"]], group["sources"]),
                         (3, ["Synthetic bulb", "Synthetic camera", "Synthetic plug"], ["dhcp"]))
        self.assertEqual(result["counts"]["discovery"], 2)

    def test_the_identities_one_reading_updates_together_make_one_line_but_not_in_one_equipments_history(self):
        def updated(node, name, after):
            return (600.0, f"i-{name}", {"event_type": "identity_updated", "equipment_key": str(node), "equipment_name": name,
                                         "node_id": str(node), "occurred_at": 600.0, "change_id": f"i-{name}",
                                         "before": "Synthetic", "after": after, "sources": ["snmp"]})
        events = [updated(DEVICE, "Synthetic screen", "Synthetic S1"), updated(ROOT, "Synthetic router", "Synthetic R1")]
        lines = [item for item in self.day(events=events)["entries"] if item["family"] == "wifi"]
        self.assertEqual([item["kind"] for item in lines], ["identities_updated"])
        group = lines[0]["detail"]
        self.assertEqual((group["count"], group["sources"], [(item["name"], item["after"]) for item in group["items"]]),
                         (2, ["snmp"], [("Synthetic router", "Synthetic R1"), ("Synthetic screen", "Synthetic S1")]))
        own = [item for item in self.day(events=events, node=str(DEVICE))["entries"] if item["family"] == "wifi"]
        self.assertEqual([(item["kind"], item["node_id"]) for item in own], [("identity_updated", str(DEVICE))])

    def test_the_names_one_reading_found_announced_differently_make_one_line(self):
        def renamed(node, name, after):
            return (700.0, f"n-{name}", {"event_type": "announced_name_changed", "equipment_key": str(node), "equipment_name": name,
                                         "node_id": str(node), "occurred_at": 700.0, "change_id": f"n-{name}",
                                         "before": "old-" + after, "after": after, "sources": ["netbios"]})
        events = [renamed(DEVICE, "Synthetic screen", "SCREEN"), renamed(ROOT, "Synthetic router", "ROUTER")]
        lines = [item for item in self.day(events=events)["entries"] if item["family"] == "wifi"]
        self.assertEqual([item["kind"] for item in lines], ["announced_names_changed"])
        self.assertEqual([(item["name"], item["before"], item["after"]) for item in lines[0]["detail"]["items"]],
                         [("Synthetic router", "old-ROUTER", "ROUTER"), ("Synthetic screen", "old-SCREEN", "SCREEN")])
        alone = [item for item in self.day(events=events[:1])["entries"] if item["family"] == "wifi"]
        self.assertEqual([(item["kind"], item["detail"]["before"], item["detail"]["after"]) for item in alone],
                         [("announced_name_changed", "old-SCREEN", "SCREEN")])

    def test_a_burst_says_whether_it_is_still_in_progress_and_opens_the_days_it_lasts(self):
        burst = {"id": "b1", "source": str(ROOT), "field": "access_point", "after": "Synthetic router", "started": 40_000.0,
                 "ended": None, "total": 20, "remaining": 14, "returned": 5, "moved": 1, "left": [50_000.0] * 2 + [100_000.0] * 4}
        start = self.event(40_600.0, "clients_reassigned", ROOT, after="Synthetic router", field="access_point", count=20,
                           facts={"burst": "b1"})
        first = self.day(events=[start], bursts=[burst], now=200_000.0)
        line = next(item for item in first["entries"] if item["kind"] == "clients_reassigned")
        self.assertEqual((line["detail"]["open"], line["detail"]["remaining"]), (True, 18), "a past day counts as of its end")
        today = self.day(events=[start], bursts=[burst], now=60_000.0)
        self.assertEqual(next(item for item in today["entries"] if item["kind"] == "clients_reassigned")["detail"]["remaining"], 14)
        # The next day opens with the burst still in progress.
        second = self.day(start=86_400.0, end=172_800.0, bursts=[burst], now=100_500.0)
        self.assertEqual(second["context"], [{"kind": "clients_reassigned", "node_id": str(ROOT), "name": "Synthetic router",
                                              "since": 40_000.0, "field": "access_point", "after": "Synthetic router",
                                              "count": 20, "remaining": 14}])
        # Ended, it no longer opens the days after its end, and its end line carries its counts.
        ended = {**burst, "ended": 150_000.0, "remaining": 0}
        self.assertEqual(self.day(start=172_800.0, end=259_200.0, bursts=[ended], now=300_000.0)["context"], [])
        end = self.event(150_600.0, "clients_reassigned_ended", ROOT, after="Synthetic router", field="access_point", count=20,
                         occurred_at=150_000.0, facts={"burst": "b1", "started": 40_000.0, "returned": 19, "moved": 1})
        closing = self.day(start=86_400.0, end=172_800.0, events=[end], bursts=[ended], now=300_000.0)
        line = next(item for item in closing["entries"] if item["kind"] == "clients_reassigned_ended")
        self.assertEqual((line["at"], line["detail"]["started"], line["detail"]["returned"], line["detail"]["moved"], line["detail"]["count"]),
                         (150_000.0, 40_000.0, 19, 1, 20))
        self.assertEqual(closing["context"][0]["remaining"], 14, "the day it ended on opens with what remained at midnight")


if __name__ == "__main__":
    unittest.main()
