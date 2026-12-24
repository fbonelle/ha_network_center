"""Versioned topology configuration transfer."""

from types import SimpleNamespace
import unittest

from custom_components.ha_network_center.model.document import MAX_DOCUMENT_BYTES, configuration, export_yaml, fingerprint, parse_yaml, prepare_import
from custom_components.ha_network_center.panel.backup import full_backup, parse_backup


ROOT = "00000000-0000-0000-0000-000000000001"
CHILD = "00000000-0000-0000-0000-000000000002"


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.root = {"node_id": ROOT, "name": "Réseau de test", "is_root": True}
        self.child = {"node_id": CHILD, "name": "Client", "parent_id": ROOT, "ip": "192.0.2.8"}
        self.current = configuration({"nodes": [self.root], "observer_node_id": ROOT})

    def test_full_backup_round_trips_every_supervision_option(self):
        # Every option written by full_backup must survive parse_backup unchanged.
        options = {
            "wan_connectivity_entity": "binary_sensor.synthetic_wan",
            "wan_download_entity": "sensor.synthetic_download",
            "wan_upload_entity": "sensor.synthetic_upload",
            "wan_latency_entity": "sensor.synthetic_latency",
            "wan_connectivity_max_age": 300,
            "wan_metrics_max_age": 7200,
            "wan_line_entities": ["sensor.synthetic_rx_power", "binary_sensor.synthetic_line"],
            "show_sidebar_panel": False,
            "status_animations": False,
            "failure_grace_seconds": 300,
            "incident_history_limit": 1000,
            "discovery_excluded_devices": ["synthetic-device"],
            "backbone_ip_alert": True,
            "backbone_ip_alert_target": "notify.synthetic",
            # Alert rules and typed identities are settings too: a restore that lost them would lose work.
            "alert_rules": {"label:synthetic_label": {"minutes": 30, "target": "notify.synthetic", "quiet_start": "22:00",
                                                      "quiet_end": "07:00", "recovery": True, "connected": False, "digest": True},
                            "device:" + ROOT: {"minutes": 0, "recovery": False, "connected": True, "digest": False}},
            "identity_profiles": {"mac:02:00:00:00:00:01": {"manufacturer": "Synthetic Co.", "model": "Box 2"}},
            # Only the changed thresholds are stored; a refused Wi-Fi proposal is a decision to keep.
            "thresholds": {"signal_good_dbm": -55, "availability_good_percent": 99.5},
            "refused_wifi_proposals": [[ROOT, "Synthetic guests", None], [ROOT, "Synthetic", "02:00:00:00:00:0a"]],
            # The access points a router names that nobody knows.
            "access_points_left": [[ROOT, "fritz.box"], [ROOT, "02:00:5e:10:00:61"]],
            # The radio a Wi-Fi listener follows: the listener, then one BSSID of that radio.
            "listener_radios": {"020000000001": "02:00:00:00:00:0a"},
        }
        entry = SimpleNamespace(data={"nodes": [self.root], "observer_node_id": ROOT},
                                options={**options, "unrelated_runtime_option": True})
        backup = full_backup(entry)
        self.assertEqual(backup["supervision"], options)
        topology, supervision = parse_backup(export_yaml(backup))
        self.assertEqual(supervision, options)
        self.assertEqual(topology, backup["topology"])

    def test_full_backup_rejects_invalid_line_measurements(self):
        entry = SimpleNamespace(data={"nodes": [self.root], "observer_node_id": ROOT}, options={})
        backup = full_backup(entry)
        for invalid in (["switch.synthetic_line"], ["sensor.synthetic"] * 17, "sensor.synthetic"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                parse_backup(export_yaml({**backup, "supervision": {"wan_line_entities": invalid}}))

    def test_full_backup_rejects_malformed_alert_rules_and_identities(self):
        entry = SimpleNamespace(data={"nodes": [self.root], "observer_node_id": ROOT}, options={})
        backup = full_backup(entry)
        for invalid in ({"alert_rules": {"nowhere:x": {"minutes": 5}}}, {"alert_rules": {"area:a": {"minutes": -1}}},
                        {"alert_rules": {"area:a": {"minutes": 5, "quiet_start": "25:00"}}},
                        {"identity_profiles": {"key": {"colour": "blue"}}}, {"identity_profiles": {"key": {"model": ""}}}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                parse_backup(export_yaml({**backup, "supervision": invalid}))

    def test_a_typed_identity_of_any_accepted_length_round_trips(self):
        from custom_components.ha_network_center.const import PROFILE_MAX_LENGTH

        entry = SimpleNamespace(data={"nodes": [self.root], "observer_node_id": ROOT},
                                options={"identity_profiles": {"mac:02:00:00:00:00:01": {"model": "x" * PROFILE_MAX_LENGTH}}})
        backup = full_backup(entry)
        self.assertEqual(parse_backup(export_yaml(backup))[1], backup["supervision"],
                         "what the panel accepts for an identity, the backup accepts too")
        backup["supervision"]["identity_profiles"]["mac:02:00:00:00:00:01"]["model"] += "x"
        with self.assertRaises(ValueError):
            parse_backup(export_yaml(backup))

    def test_an_earlier_backup_keeps_the_rules_and_identities_it_could_not_carry(self):
        from custom_components.ha_network_center.panel.backup import kept_options

        rules = {"area:synthetic_area": {"minutes": 15}}
        current = {"alert_rules": rules, "identity_profiles": {"key": {"model": "Box 2"}}, "status_animations": True}
        # A backup always says what it holds of them, empty when there are none.
        empty = full_backup(SimpleNamespace(data={"nodes": [self.root], "observer_node_id": ROOT}, options={}))["supervision"]
        self.assertEqual((empty["alert_rules"], empty["identity_profiles"]), ({}, {}))
        self.assertEqual(kept_options(current, empty), empty, "a backup that carries none removes them")
        self.assertEqual(kept_options(current, {"status_animations": False}),
                         {"alert_rules": rules, "identity_profiles": {"key": {"model": "Box 2"}}, "status_animations": False},
                         "a backup made before they were carried leaves the current ones")
        self.assertEqual(kept_options({}, {"status_animations": False}), {"status_animations": False})

    def test_export_round_trip_excludes_entry_metadata(self):
        document = configuration({
            "nodes": [self.root, self.child], "observer_node_id": ROOT, "metadata": "excluded",
        })
        yaml = export_yaml(document)
        self.assertIn("Réseau", yaml)
        self.assertNotIn("excluded", yaml)
        self.assertEqual(parse_yaml(yaml), document)

    def test_kuma_source_options_round_trip(self):
        child = {**self.child, "area_id": "studio", "label_ids": ["media"], "icon": "mdi:nas",
                 "state_entity": "sensor.synthetic_kuma", "kuma_mode": "service",
                 "service_entities": ["sensor.synthetic_dns", "sensor.synthetic_http"], "connectivity_max_age": 45}
        document = configuration({"nodes": [self.root, child], "observer_node_id": ROOT})
        imported, topology, _, _ = prepare_import(self.current, parse_yaml(export_yaml(document)), "replace")
        self.assertEqual(imported, document)
        restored = topology.nodes[next(node_id for node_id in topology.nodes if str(node_id) == CHILD)]
        self.assertEqual(restored.connectivity_max_age, 45)
        self.assertEqual(restored.kuma_mode, "service")

    def test_wifi_subnets_round_trip_without_writing_a_parent(self):
        root = {**self.root, "node_type": "router", "wifi_subnets": "192.0.2.0/24"}
        child = {**self.child, "parent_id": None, "link": "wifi"}
        document = configuration({"nodes": [root, child], "observer_node_id": ROOT})
        imported, topology, _, _ = prepare_import(self.current, parse_yaml(export_yaml(document)), "replace")
        self.assertEqual(imported, document)
        self.assertEqual({str(client): str(parent) for client, parent in topology.estimated_wifi_parents.items()},
                         {CHILD: ROOT})

    def test_merge_resolves_parent_from_existing_configuration(self):
        incoming = configuration({"nodes": [self.child], "observer_node_id": ROOT})
        document, topology, observer, diff = prepare_import(self.current, incoming, "merge")
        self.assertEqual(len(topology.nodes), 2)
        self.assertEqual(str(observer), ROOT)
        self.assertEqual(diff, {"added": 1, "updated": 0, "removed": 0, "observer_changed": False,
                                "changes": [{"kind": "added", "name": "Client"}]})
        self.assertNotEqual(fingerprint(self.current, incoming, "merge"),
                            fingerprint(document, incoming, "merge"))
        with self.assertRaisesRegex(ValueError, "Missing parent"):
            prepare_import(self.current, incoming, "replace")

    def test_replace_reports_removal_and_observer_change(self):
        empty = configuration({})
        _, _, _, diff = prepare_import(self.current, empty, "replace")
        self.assertEqual(diff, {"added": 0, "updated": 0, "removed": 1, "observer_changed": True,
                                "changes": [{"kind": "removed", "name": "Réseau de test"}]})

    def test_preview_names_each_change_and_the_fields_it_touches(self):
        current = configuration({"nodes": [self.root, self.child], "observer_node_id": ROOT})
        renamed = {**self.child, "name": "Client renommé", "ip": "192.0.2.9", "yaml_key": "ignored-key"}
        extra = {"node_id": "00000000-0000-0000-0000-000000000003", "name": "Borne", "parent_id": ROOT}
        incoming = configuration({"nodes": [renamed, extra], "observer_node_id": ROOT})
        _, _, _, diff = prepare_import(current, incoming, "merge")
        # Added first, then changed, then removed; the portable key alone is not a change.
        self.assertEqual(diff["changes"], [
            {"kind": "added", "name": "Borne"},
            {"kind": "updated", "name": "Client renommé", "fields": ["ip", "name"]},
        ])

    def test_preview_leaves_out_what_only_the_writing_changes(self):
        """A form stores a default a tree leaves out, and the older radio lists mean the same radios: neither is a change."""
        stored = {**self.child, "link": "unknown", "sleepy": False, "strict": False, "importance": "normal", "node_type": "access_point",
                  "inventory_hidden": False, "inventory_entities": [], "label_ids": [], "wifi_subnets": "",
                  "radio_bssids": "02:00:00:00:00:0a@5", "ip": "192.0.2.9"}
        current = configuration({"nodes": [self.root, stored], "observer_node_id": ROOT})
        written = parse_yaml(export_yaml(current))
        self.assertNotEqual(written["nodes"], current["nodes"], "the two are written differently")
        _, _, _, diff = prepare_import(current, written, "replace")
        self.assertEqual(diff, {"added": 0, "updated": 0, "removed": 0, "observer_changed": False, "changes": []})
        for change, fields in (({"sleepy": True}, ["sleepy"]), ({"absence_alert_minutes": 0}, ["absence_alert_minutes"]),
                               ({"ip": "192.0.2.10", "strict": False}, ["ip"])):
            with self.subTest(fields=fields):
                incoming = {**written, "nodes": [{**node, **change} if node["node_id"] == CHILD else node for node in written["nodes"]]}
                _, _, _, diff = prepare_import(current, configuration(incoming), "merge")
                self.assertEqual((diff["updated"], diff["changes"]), (1, [{"kind": "updated", "name": "Client", "fields": fields}]))

    def test_rejects_ambiguous_or_unsupported_yaml(self):
        samples = [
            "schema_version: 1\nschema_version: 1\nnodes: []\nobserver_node_id: null",
            "schema_version: 1\nnodes: &x []\nobserver_node_id: *x",
            "schema_version: 1\nnodes: []\nobserver_node_id: null\nother: true",
            "schema_version: 2\nnodes: []\nobserver_node_id: null",
            "[" * 20 + "]" * 20,
            "é" * MAX_DOCUMENT_BYTES,
        ]
        for sample in samples:
            with self.subTest(prefix=sample[:40]), self.assertRaises(ValueError):
                parse_yaml(sample)

    def test_duplicate_node_ids_are_rejected(self):
        duplicate = configuration({"nodes": [self.root, self.root]})
        with self.assertRaisesRegex(ValueError, "Duplicate node ID"):
            prepare_import(self.current, duplicate, "merge")


class ImportReasonTests(unittest.TestCase):
    """Refused imports reach the panel as a stable reason and the place in the document."""

    def test_reasons_and_locations(self):
        from custom_components.ha_network_center.model.document import import_reason
        cases = {
            "nodes.nas.uplink.speed_mbps requires ethernet": "invalid_value:nodes.nas.uplink.speed_mbps",
            "Physical topology contains a cycle": "cycle",
            "Topology document is too large": "too_large",
            "Topology exceeds 1000 nodes": "too_many_nodes",
            "Invalid topology YAML or unsupported fields": "yaml",
            "Duplicate node ID": "duplicate",
            "Unknown field nodes.nas.colour": "unknown_field:nodes.nas.colour",
            "Unknown field colour": "unknown_field",
            "nodes.nas.uplink.parent: Unknown node key": "reference:nodes.nas.uplink.parent",
            "Unknown observer": "reference",
            "Missing parent": "reference",
            "something else": "invalid_value",
        }
        for message, expected in cases.items():
            with self.subTest(message=message):
                self.assertEqual(import_reason(ValueError(message)), expected)
