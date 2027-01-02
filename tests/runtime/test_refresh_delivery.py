"""The three steps of a supervision refresh: construction, delivery and the effects kept apart."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import UUID

from homeassistant.core import CoreState, State

from custom_components.ha_network_center.runtime import refresh_effects, snapshot_publisher
from custom_components.ha_network_center.runtime.coordinator import Runtime
from custom_components.ha_network_center.model.topology import parse_nodes
from custom_components.ha_network_center.model.models import Node
from custom_components.ha_network_center.sources.provider_settings import SourceStates
from custom_components.ha_network_center.runtime.refresh_effects import EffectGuard, failure_of
from custom_components.ha_network_center.runtime.snapshot_builder import (
    SnapshotInputs,
    annotate_row,
    build_snapshot,
    keep_unchanged,
    lost_source_rows,
    node_evidence,
)
from custom_components.ha_network_center.runtime.snapshot_publisher import SnapshotPublisher
from custom_components.ha_network_center.model.topology import Topology
from custom_components.ha_network_center.model.updates import snapshot_delta

NODE = UUID(int=1)
OTHER = UUID(int=2)


def inputs(**changes):
    values = dict(
        schema_version=1, configuration_revision=3, lan={"status": "ok"}, wan=None, animations=True,
        appearance="integration", last_export=None, discovery_settings={}, address_alert={}, alert_settings={}, alerts_unreached=[], storage_failed_at=None, network_controls={},
        address_sweep={"state": "off"}, reverse_dns={"state": "off"}, identity_probes={}, probe_cycle=None,
        address_plans=None, address_findings={}, access_point_doubts=[], access_point_detail_missing=[], unknown_access_points=[], agents=[], listener_attention=[], listener_versions=[], channel_analysis=None, wifi_modes={}, sources=None,
        radio_proposals=[{"node_id": "ap", "ssid": "Home", "entity": "sensor.x"},
                         {"node_id": "ap", "ssid": "Guest", "bssid": "02:00:00:00:00:01"}],
        refused_proposals=frozenset({("ap", "Guest", "02:00:00:00:00:01"), ("ap", "Attic", None)}),
        wifi_networks=[], wifi_security=[], lost_sources=[], supervision={"failure_grace_seconds": 120}, thresholds={"signal_good_dbm": -60},
        paused_since=None, global_maintenance=False, global_maintenance_until=None, observer_id=NODE,
        incidents=[SimpleNamespace(incident_id=OTHER, cause=NODE, severity="minor", opened_at=5.0,
                                   affected={OTHER, NODE})])
    values.update(changes)
    return SnapshotInputs(**values)


class EffectGuardTests(unittest.TestCase):
    def test_a_failing_effect_is_logged_once_per_episode_and_its_recovery_once(self):
        guard = EffectGuard()

        def failing():
            raise ValueError("synthetic text that must not reach the log")
        with self.assertLogs(refresh_effects._LOGGER, "WARNING") as logs:
            self.assertFalse(guard.run("journal_transitions", failing))
            self.assertFalse(guard.run("journal_transitions", failing))
        self.assertEqual(len(logs.records), 1, "the same failure is told once")
        self.assertIn("effect=journal_transitions, error=ValueError, location=test_refresh_delivery.py:", logs.output[0])
        self.assertNotIn("synthetic text", logs.output[0])

        def other():
            raise KeyError("x")
        with self.assertLogs(refresh_effects._LOGGER, "WARNING"):
            self.assertFalse(guard.run("journal_transitions", other))
        seen = []
        with self.assertLogs(refresh_effects._LOGGER, "INFO") as logs:
            self.assertTrue(guard.run("journal_transitions", seen.append, 1))
        self.assertEqual((seen, guard.failing), ([1], {}))
        self.assertIn("effect=journal_transitions", logs.output[0])
        with self.assertNoLogs(refresh_effects._LOGGER, "INFO"):
            self.assertTrue(guard.run("journal_transitions", seen.append, 2))

    def test_a_failure_without_its_frames_still_names_its_type(self):
        self.assertEqual(failure_of(RuntimeError()), ("RuntimeError", "unknown"))


class PublisherTests(unittest.TestCase):
    def test_a_stored_snapshot_moves_the_revision_and_keeps_its_delta(self):
        publisher = SnapshotPublisher()
        row = {"node_id": str(NODE), "status": "online"}
        publisher.store({"configuration_revision": 1, "nodes": [row], "lan": "ok"})
        self.assertEqual((publisher.revision, publisher.last_delta), (1, None), "the first snapshot is sent whole")
        publisher.store({"configuration_revision": 1, "nodes": [{**row, "status": "offline"}], "lan": "degraded"})
        self.assertEqual(publisher.revision, 2)
        self.assertEqual(publisher.last_delta, {"base_revision": 1, "revision": 2, "changes": {"lan": "degraded"},
                                                "node_changes": {str(NODE): {"status": "offline"}}})

    def test_a_failing_subscriber_keeps_the_revision_from_none_of_the_others(self):
        publisher = SnapshotPublisher()
        seen = []

        def failing():
            raise RuntimeError("synthetic")
        publisher.listeners = {failing, lambda: seen.append(publisher.revision)}
        publisher.store({"configuration_revision": 0, "nodes": []})
        with self.assertLogs(snapshot_publisher._LOGGER, "WARNING") as logs:
            publisher.notify()
        self.assertEqual(seen, [1])
        self.assertIn("error=RuntimeError", logs.output[0])

    def test_fields_are_published_only_once_a_snapshot_exists_and_when_they_change(self):
        publisher = SnapshotPublisher()
        self.assertIsNone(publisher.changed_fields({"address_sweep": {"state": "ok"}}), "nothing was published yet")
        publisher.store({"configuration_revision": 0, "address_sweep": {"state": "off"}, "nodes": []})
        self.assertIsNone(publisher.changed_fields({"address_sweep": {"state": "off"}}))
        self.assertEqual(publisher.changed_fields({"address_sweep": {"state": "ok"}}),
                         {"configuration_revision": 0, "address_sweep": {"state": "ok"}, "nodes": []})


def applied(previous, delta):
    """A delta applied the way the panel's feed applies it: changed fields set, removed fields deleted."""
    rows = []
    for row in previous["nodes"]:
        row = {**row, **delta["node_changes"].get(row["node_id"], {})}
        for field in delta.get("node_removed", {}).get(row["node_id"], ()):
            del row[field]
        rows.append(row)
    return {**previous, **delta["changes"], "nodes": rows}


class DeltaTests(unittest.TestCase):
    def test_a_row_that_gains_and_loses_fields_is_sent_as_a_delta_that_rebuilds_the_snapshot(self):
        import random

        chooser = random.Random(58)
        optional = ("silent", "last_answer", "address_missing", "link_quality", "suggested_name")
        snapshot = {"configuration_revision": 4, "lan": {"status": "ok"},
                    "nodes": [{"node_id": str(UUID(int=n)), "effective_status": "online"} for n in range(30)]}
        for revision in range(200):
            rows = []
            for row in snapshot["nodes"]:
                row = dict(row)
                if chooser.random() < 0.3:
                    field = chooser.choice(optional)
                    if field in row and chooser.random() < 0.5:
                        del row[field]
                    else:
                        row[field] = chooser.randint(0, 3)
                if chooser.random() < 0.1:
                    row["effective_status"] = chooser.choice(("online", "offline", "unknown"))
                rows.append(row)
            current = {**snapshot, "lan": {"status": chooser.choice(("ok", "degraded"))}, "nodes": rows}
            delta = snapshot_delta(snapshot, current, revision)
            self.assertIsNotNone(delta, "only the configuration or the list of rows needs the whole snapshot")
            self.assertEqual(applied(snapshot, delta), current)
            self.assertTrue(all(delta.get("node_removed", {}).values()), "a row is named only for fields it lost")
            snapshot = current

    def test_a_removed_field_is_named_and_an_added_one_carries_its_value(self):
        before = {"configuration_revision": 1, "nodes": [{"node_id": "a", "silent": {"cause": "stale"}, "x": 1},
                                                          {"node_id": "b", "x": 1}]}
        after = {"configuration_revision": 1, "nodes": [{"node_id": "a", "x": 1}, {"node_id": "b", "x": 1, "last_answer": 5.0}]}
        self.assertEqual(snapshot_delta(before, after, 7), {"base_revision": 7, "revision": 8, "changes": {},
                                                            "node_changes": {"b": {"last_answer": 5.0}},
                                                            "node_removed": {"a": ["silent"]}})
        self.assertNotIn("node_removed", snapshot_delta(after, after, 8))

    def test_another_configuration_or_another_list_of_rows_needs_the_whole_snapshot(self):
        rows = [{"node_id": "a"}, {"node_id": "b"}]
        base = {"configuration_revision": 1, "nodes": rows}
        self.assertIsNone(snapshot_delta({}, base, 0))
        self.assertIsNone(snapshot_delta(base, {**base, "configuration_revision": 2}, 1))
        self.assertIsNone(snapshot_delta(base, {**base, "nodes": rows[::-1]}, 1))
        self.assertIsNone(snapshot_delta(base, {**base, "nodes": rows[:1]}, 1))


class BuilderTests(unittest.TestCase):
    def test_the_snapshot_is_built_from_its_inputs_alone(self):
        rows = [{"node_id": str(NODE)}]
        first = build_snapshot(inputs(), rows)
        self.assertEqual(first, build_snapshot(inputs(), rows), "the same inputs build the same snapshot")
        self.assertEqual(first["wifi_proposals"], [{"node_id": "ap", "ssid": "Home"}],
                         "a refused proposal is no longer made, and the entity behind one stays out")
        self.assertEqual(first["wifi_refusals"], [{"node_id": "ap", "ssid": "Attic"},
                                                  {"node_id": "ap", "ssid": "Guest", "bssid": "02:00:00:00:00:01"}])
        self.assertEqual(first["incidents"], [{"incident_id": str(OTHER), "cause": str(NODE), "severity": "minor",
                                               "opened_at": 5.0, "affected": sorted([str(NODE), str(OTHER)])}])
        self.assertEqual((first["observer_node_id"], first["display"], first["nodes"]),
                         (str(NODE), {"animations": True, "appearance": "integration"}, rows))
        self.assertEqual(list(first)[:3], ["schema_version", "configuration_revision", "lan"])
        self.assertIsNone(build_snapshot(inputs(observer_id=None), rows)["observer_node_id"])

    def test_rows_get_their_inventory_readings_and_what_is_missing_without_news(self):
        rows = [{"node_id": str(NODE), "effective_status": "unknown"}, {"node_id": str(OTHER), "effective_status": "online"}]
        for row in rows:
            annotate_row(row, {OTHER: {"band": "5"}}, {NODE: {"connectivity": {"quality": "stale", "provider": "ping",
                                                                                "observed_at": 10.0}}})
        self.assertEqual(rows[1], {"node_id": str(OTHER), "effective_status": "online", "inventory_readings": {"band": "5"}})
        self.assertEqual(rows[0]["silent"]["cause"], "stale")

    def test_the_evidence_kept_for_an_open_record_carries_the_time_of_a_signal(self):
        wifi = {node: {"wifi_evidence": [], "wifi_diagnostics": {}} for node in (NODE, OTHER)}
        evidence = node_evidence([NODE, OTHER], wifi, {NODE: {"a": 1}, OTHER: {}}, {NODE: {"signal_at": 9.0}})
        self.assertEqual(evidence[str(NODE)], {"wifi_evidence": [], "wifi_diagnostics": {}, "source_diagnostics": {"a": 1},
                                               "signal_at": 9.0})
        self.assertNotIn("signal_at", evidence[str(OTHER)])

    def test_what_did_not_change_keeps_the_object_already_held(self):
        held = {"a": {"band": "5", "seen": [1, 2]}, "b": {"band": "2.4"}, "gone": {"band": "6"}}
        fresh = {"a": {"band": "5", "seen": [1, 2]}, "b": {"band": "5"}, "new": {"band": "6"}}
        kept = keep_unchanged(fresh, held)
        self.assertEqual(kept, fresh, "it says what the fresh values say")
        self.assertIs(kept["a"], held["a"], "an equal value is the object already held")
        self.assertIs(kept["b"], fresh["b"], "a changed one is the fresh object")
        self.assertEqual(list(kept), ["a", "b", "new"], "in the order of the fresh values, without what is gone")
        self.assertEqual(held, {"a": {"band": "5", "seen": [1, 2]}, "b": {"band": "2.4"}, "gone": {"band": "6"}}, "nothing held is changed")
        # The evidence of an equipment that reads as before is the object of the refresh before.
        wifi = {node: {"wifi_evidence": {}, "wifi_diagnostics": {}} for node in (NODE, OTHER)}
        first = node_evidence([NODE, OTHER], wifi, {NODE: {"a": 1}, OTHER: {}}, {})
        again = node_evidence([NODE, OTHER], {node: {"wifi_evidence": {}, "wifi_diagnostics": {}} for node in (NODE, OTHER)},
                              {NODE: {"a": 2}, OTHER: {}}, {}, first)
        self.assertIs(again[str(OTHER)], first[str(OTHER)])
        self.assertEqual((again[str(NODE)]["source_diagnostics"], first[str(NODE)]["source_diagnostics"]), ({"a": 2}, {"a": 1}))


SENSOR, CLIENT = UUID(int=11), UUID(int=12)
NOW = 1_800_000_000.0


class UnchangedRowsTests(unittest.TestCase):
    """A refresh leaves behind what changed: the rows that read as before are those already published."""

    def runtime(self, states):
        hass = MagicMock()
        hass.state = CoreState.running
        hass.config.components = set()
        hass.states.get = states.get
        topology = parse_nodes([
            {"node_id": str(NODE), "name": "Synthetic router", "node_type": "router", "is_root": True},
            {"node_id": str(SENSOR), "name": "Sensor", "parent_id": str(NODE), "link": "wired", "state_entity": "binary_sensor.sensor"},
            {"node_id": str(CLIENT), "name": "Client", "parent_id": str(NODE), "link": "wired", "state_entity": "binary_sensor.client"},
        ])
        with patch("custom_components.ha_network_center.storage.incident_journal.Store"):
            target = Runtime(hass, topology, "synthetic-entry", None)
        target.source_states = SourceStates(hass, set())
        return target

    def state(self, entity_id, value):
        moment = datetime.fromtimestamp(NOW - 5, UTC)
        return State(entity_id, value, {"device_class": "connectivity"}, last_changed=moment, last_reported=moment, last_updated=moment)

    def build(self, target):
        registry = MagicMock()
        registry.entities = {}
        registry.async_get = lambda entity_id: None
        with patch("custom_components.ha_network_center.runtime.source_reading.dr"), \
                patch("custom_components.ha_network_center.runtime.coordinator.dr"), \
                patch("custom_components.ha_network_center.sources.provider_settings.er") as registries:
            registries.async_get.return_value = registry
            readings, _changes, _old = target._evaluate(NOW, registry, False)
            return target._build_snapshot(readings, registry, NOW)[0]

    def test_rows_that_read_as_before_are_the_rows_already_published(self):
        states = {name: self.state(name, "on") for name in ("binary_sensor.sensor", "binary_sensor.client")}
        target = self.runtime(states)
        target.grace_period = 0
        first = self.build(target)
        rows = {row["node_id"]: row for row in first["nodes"]}
        self.assertEqual(rows[str(SENSOR)]["own_status"], "online")
        # Not published yet: nothing is held, and a second pass builds its own rows.
        again = self.build(target)
        self.assertEqual(again["nodes"], first["nodes"])
        self.assertTrue(all(new is not old for new, old in zip(again["nodes"], first["nodes"], strict=True)))
        target._publish(first, False)
        evidence, kept = target.node_evidence, target.inventory_values
        copy = {key: dict(row) for key, row in rows.items()}
        same = self.build(target)
        self.assertTrue(all(new is old for new, old in zip(same["nodes"], first["nodes"], strict=True)),
                        "every row reads as before: the published objects are kept")
        self.assertTrue(all(target.node_evidence[key] is evidence[key] for key in evidence), "and so is the evidence of each equipment")
        self.assertTrue(all(target.inventory_values[key] is kept[key] for key in kept))
        self.assertEqual(same, first)
        # One equipment stops answering: its row is a new object, the others are still the published ones.
        states["binary_sensor.client"] = self.state("binary_sensor.client", "off")
        changed = {row["node_id"]: row for row in self.build(target)["nodes"]}
        self.assertIsNot(changed[str(CLIENT)], rows[str(CLIENT)])
        self.assertNotEqual(changed[str(CLIENT)], rows[str(CLIENT)])
        self.assertIs(changed[str(SENSOR)], rows[str(SENSOR)])
        self.assertEqual({key: dict(row) for key, row in rows.items()}, copy, "a published row is never completed or changed again")

    def test_a_lost_source_is_listed_while_its_record_names_nothing_in_its_place(self):
        topology = Topology([Node(NODE, "Camera", power_sensor="sensor.chosen")])
        lost = {str(NODE): ("state_entity", "power_sensor"), str(OTHER): ("state_entity",), "damaged": ("x",)}
        self.assertEqual(lost_source_rows(lost, topology), [{"node_id": str(NODE), "fields": ["state_entity"]}])


class RefreshDeliveryTests(unittest.TestCase):
    """An effect that fails never withholds the snapshot nor the other effects."""

    def runtime(self):
        with patch("custom_components.ha_network_center.storage.incident_journal.Store"):
            target = Runtime(MagicMock(), Topology([]), "synthetic-entry", None)
        readings = SimpleNamespace(wifi={})
        target._evaluate = MagicMock(return_value=(readings, ["incident"], set()))
        target._build_snapshot = MagicMock(return_value=({"configuration_revision": 0, "nodes": [], "lan": "degraded"}, {}))
        return target

    def test_failing_effects_are_logged_and_the_snapshot_is_still_published(self):
        target = self.runtime()
        target._announce_incidents = MagicMock(side_effect=RuntimeError("synthetic"))
        target._record_transitions = MagicMock(side_effect=KeyError("synthetic"))
        seen = []
        target.listeners.add(lambda: seen.append(target.revision))
        with patch("custom_components.ha_network_center.runtime.coordinator.er"), \
                self.assertLogs(refresh_effects._LOGGER, "WARNING") as logs:
            target._refresh()
        self.assertEqual((target.revision, target.snapshot, seen), (1, {"configuration_revision": 0, "nodes": [], "lan": "degraded"}, [1]))
        target._record_transitions.assert_called_once()
        self.assertEqual([line.split("effect=")[1].split(",")[0] for line in logs.output],
                         ["incident_events", "journal_transitions"])

    def test_an_unchanged_snapshot_publishes_nothing_and_tells_no_transition(self):
        target = self.runtime()
        target._announce_incidents = MagicMock()
        target._record_transitions = MagicMock()
        target.publisher.store({"configuration_revision": 0, "nodes": [], "lan": "degraded"})
        with patch("custom_components.ha_network_center.runtime.coordinator.er"):
            target._refresh()
        self.assertEqual(target.revision, 1)
        target._record_transitions.assert_not_called()
        target._announce_incidents.assert_called_once_with(["incident"], set())

    def test_a_paused_supervision_tells_no_transition(self):
        target = self.runtime()
        target._announce_incidents = MagicMock()
        target._record_transitions = MagicMock()
        target.paused_since = 5.0
        with patch("custom_components.ha_network_center.runtime.coordinator.er"):
            target._refresh()
        target._record_transitions.assert_not_called()
        self.assertEqual(target.revision, 1)

    def test_fields_published_between_refreshes_are_kept_on_the_runtime(self):
        target = self.runtime()
        target.publish_fields(address_sweep={"state": "ok", "addresses": 4})
        self.assertEqual((target.address_sweep, target.revision), ({"state": "ok", "addresses": 4}, 0),
                         "nothing is published before the first snapshot")
        target.publisher.store({"configuration_revision": 0, "address_sweep": {"state": "off"}, "nodes": []})
        target.publish_fields(address_sweep={"state": "ok", "addresses": 4})
        self.assertEqual((target.snapshot["address_sweep"], target.revision), ({"state": "ok", "addresses": 4}, 2))
        with self.assertRaises(ValueError, msg="a field the snapshot does not carry is a programming error"):
            target.publish_fields(adress_sweep={"state": "ok"})
        self.assertFalse(hasattr(target, "adress_sweep"))


if __name__ == "__main__":
    unittest.main()
