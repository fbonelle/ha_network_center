"""Verify the published examples, import identities and optional Ethernet speed."""

import json
from pathlib import Path
from unittest import TestCase
from uuid import UUID

import jsonschema
import yaml

from custom_components.ha_network_center.model.document import NODE_FIELDS, configuration, export_yaml, parse_import_yaml, prepare_import
from custom_components.ha_network_center.panel.backup import parse_backup
from custom_components.ha_network_center.model.tree_yaml import PATHS

DOCS = Path(__file__).resolve().parents[2] / "docs"


class TreeTests(TestCase):
    def test_examples_validate_and_round_trip(self):
        schema = json.loads((DOCS / "tree.schema.json").read_text())
        for path in sorted((DOCS / "examples/tree").glob("*.yaml")):
            text = path.read_text()
            jsonschema.validate(yaml.safe_load(text), schema)
            doc = parse_import_yaml(text)
            graph, _, _, _ = prepare_import(configuration({}), doc, "replace")
            exported = export_yaml(graph)
            jsonschema.validate(yaml.safe_load(exported), schema)
            self.assertEqual(export_yaml(parse_import_yaml(exported)), exported)
            self.assertEqual(parse_backup(exported)[0], parse_import_yaml(exported))
        self.assertEqual({k.schema for k in NODE_FIELDS.schema}, {*PATHS, "yaml_key", "wifi_radios"})

    def test_a_link_nobody_knows_round_trips_and_is_left_out_when_false(self):
        doc = parse_import_yaml("""schema_version: 1
nodes:
  gateway: {name: Gateway, role: gateway, root: true}
  sensor: {name: Sensor, uplink: {parent: gateway, type_unknown: true}}
  lamp: {name: Lamp, uplink: {parent: gateway, type_unknown: false}}
""")
        graph, _, _, _ = prepare_import(configuration({}), doc, "replace")
        exported = export_yaml(graph)
        jsonschema.validate(yaml.safe_load(exported), json.loads((DOCS / "tree.schema.json").read_text()))
        nodes = yaml.safe_load(exported)["nodes"]
        self.assertTrue(nodes["sensor"]["uplink"]["type_unknown"])
        self.assertNotIn("type_unknown", nodes["lamp"]["uplink"])

    def test_tracking_is_one_word_and_older_documents_are_still_read(self):
        older = parse_import_yaml("""schema_version: 1
nodes:
  gateway: {name: Gateway, role: gateway, root: true}
  camera: {name: Camera, uplink: {parent: gateway, type: wifi}, supervision: {importance: ignored}}
  spare: {name: Spare, home_assistant: {inventory_hidden: true}}
""")
        graph, _, _, _ = prepare_import(configuration({}), older, "replace")
        exported = yaml.safe_load(export_yaml(graph))["nodes"]
        self.assertEqual(exported["camera"]["supervision"], {"tracking": "observe"})
        self.assertEqual(exported["spare"]["supervision"], {"tracking": "ignore"})
        self.assertNotIn("home_assistant", exported["spare"])
        self.assertNotIn("supervision", exported["gateway"])
        again, _, _, _ = prepare_import(configuration({}), parse_import_yaml(export_yaml(graph)), "replace")
        self.assertEqual(again, graph, "the new form reads back to the same records")
        with self.assertRaisesRegex(ValueError, "supervision.tracking"):
            parse_import_yaml("schema_version: 1\nnodes:\n  a: {name: A, supervision: {tracking: sometimes}}\n")

    def test_merge_existing_key_forward_reference_and_identity_conflicts(self):
        old = configuration({"nodes":[{"name":"Existing", "node_id":str(UUID(int=4))}]})
        def load(nodes):
            return parse_import_yaml(yaml.safe_dump({"schema_version":1,"nodes":nodes}),old["nodes"])
        child = load({"child":{"name":"Child","uplink":{"parent":"existing","type":"ethernet"}}})
        self.assertEqual(child["nodes"][0]["parent_id"],old["nodes"][0]["node_id"])
        self.assertEqual(load({"existing":{"name":"Renamed"}})["nodes"][0]["node_id"], str(UUID(int=4)))
        for nodes in ({"existing":{"id":str(UUID(int=5))}}, {"another":{"id":str(UUID(int=4))}},
                      {"a":{"id":"bad"}}, {"a":{"uplink":{"parent":"missing"}}},
                      {"a":{"name":"A","bogus":1}}, {"a":{"name":"A","network":[]}},
                      {"a":{"name":"A","wifi":{"radios":[{"bssid":"bad"}]}}},
                      {"a":{"name":"A","wifi":{"subnets":"192.0.2.0/24"}}}):
            with self.subTest(nodes=nodes), self.assertRaises(ValueError):
                load(nodes)

    def test_speed_and_readable_error_paths(self):
        for medium, speed in (("wifi",100),("ethernet",0),("ethernet",True),("ethernet","2.5G")):
            with self.subTest(speed=speed), self.assertRaisesRegex(ValueError,"nodes.lab.uplink.speed_mbps"):
                parse_import_yaml(yaml.safe_dump({"schema_version":1,"nodes":{"lab":{
                    "name":"Lab","uplink":{"type":medium,"speed_mbps":speed}}}}))

    def test_colliding_names_and_backup(self):
        graph = configuration({"nodes":[{"name":"Lab","node_id":str(UUID(int=i))} for i in (1,2)]})
        self.assertEqual([n["yaml_key"] for n in graph["nodes"]], ["lab","lab-2"])
        text = export_yaml({"backup_version":1,"topology":graph,"supervision":{}})
        self.assertEqual(parse_backup(text),(graph,{}))
