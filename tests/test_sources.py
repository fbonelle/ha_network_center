"""Provider semantics for synthetic Home Assistant states."""

from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
import unittest
from uuid import UUID

from homeassistant.core import State

from custom_components.ha_network_center.models import Node, Source
from custom_components.ha_network_center.sources import read_connectivity, read_services

NODE_ID = UUID(int=1)
OBSERVER = UUID(int=2)
SENSOR = "sensor.synthetic_monitor"
PING = "binary_sensor.synthetic_ping"


class ConnectivitySourceTests(unittest.TestCase):
    def read(self, node, value, *, platform="uptime_kuma", key="status",
             device_class="enum", reported_at=100, now=101, observer=OBSERVER,
             same_tree=True, disabled=False, restored=False, default_age=300):
        state = State(node.state_entity, value, {
            "device_class": device_class, "restored": restored,
        }, last_reported=datetime.fromtimestamp(reported_at, UTC)) if value is not None else None
        entry = SimpleNamespace(platform=platform, domain=node.state_entity.partition(".")[0],
                                translation_key=key, disabled_by=disabled)
        registry = SimpleNamespace(async_get=lambda _: entry if platform else None)
        return read_connectivity(node, {node.state_entity: state}, registry, observer, same_tree, now, default_age)

    def test_native_kuma_defaults_to_service_and_only_reports_positive_evidence(self):
        node = Node(NODE_ID, "Synthetic device", state_entity=SENSOR)
        evidence, diagnostic = self.read(node, "up")
        self.assertEqual(evidence.source, Source.KUMA)
        self.assertTrue(evidence.service)
        self.assertIsNone(evidence.observer_node_id)
        self.assertEqual(diagnostic, {"provider": "uptime_kuma", "max_age": 300,
                                      "quality": "observed", "scope": "service"})
        for value, quality in (
            ("down", "service_down"), ("maintenance", "monitor_maintenance"),
            ("pending", "monitor_pending"), ("broken", "invalid_value"),
        ):
            with self.subTest(value=value):
                evidence, diagnostic = self.read(node, value)
                self.assertIsNone(evidence)
                self.assertEqual(diagnostic["quality"], quality)

    def test_native_kuma_reachability_and_legacy_binary_sources(self):
        native = Node(NODE_ID, "Synthetic host", state_entity=SENSOR, kuma_mode="reachability")
        evidence, diagnostic = self.read(native, "down")
        self.assertFalse(evidence.reachable)
        self.assertFalse(evidence.service)
        self.assertEqual(diagnostic["scope"], "reachability")
        binary = Node(NODE_ID, "Synthetic legacy device", state_entity=PING)
        evidence, diagnostic = self.read(binary, "off", device_class="connectivity")
        self.assertFalse(evidence.reachable)
        self.assertEqual(diagnostic["scope"], "reachability")
        service = replace(binary, kuma_mode="service")
        self.assertEqual(self.read(service, "off", device_class="connectivity")[1]["quality"], "service_down")

    def test_only_the_authenticated_registry_status_shape_is_used(self):
        node = Node(NODE_ID, "Synthetic device", state_entity=SENSOR)
        for fields in ({"key": "type"}, {"platform": None}, {"device_class": "temperature"}):
            with self.subTest(fields=fields):
                evidence, diagnostic = self.read(node, "down", **fields)
                self.assertIsNone(evidence)
                self.assertEqual(diagnostic["quality"], "incompatible_source")
        forced_ping = replace(node, state_source=Source.PING_ENTITY)
        self.assertEqual(self.read(forced_ping, "down")[1]["quality"], "incompatible_source")

    def test_ping_scope_and_freshness_states(self):
        node = Node(NODE_ID, "Synthetic Ping", state_entity=PING, connectivity_max_age=12)
        for fields, scope in (
            ({}, "declared_path"), ({"observer": None}, "missing_observer"),
            ({"same_tree": False}, "no_declared_path"),
        ):
            with self.subTest(scope=scope):
                evidence, diagnostic = self.read(node, "off", platform="ping", device_class="connectivity", **fields)
                self.assertEqual(diagnostic["scope"], scope)
                self.assertEqual(evidence.expires_at, 112)
        for value, fields, quality in (
            (None, {}, "missing"), ("on", {"restored": True}, "restored"),
            ("unavailable", {}, "unavailable"), ("on", {"disabled": True}, "disabled"),
            ("on", {"now": 112}, "stale"), ("on", {"now": 99}, "timestamp_ahead"),
        ):
            with self.subTest(quality=quality):
                evidence, diagnostic = self.read(node, value, platform="ping", device_class="connectivity", **fields)
                self.assertIsNone(evidence)
                self.assertEqual(diagnostic["quality"], quality)

    def test_equipment_without_its_own_age_follows_the_shared_default(self):
        node = Node(NODE_ID, "Synthetic Ping", state_entity=PING)
        evidence, diagnostic = self.read(node, "on", platform="ping", device_class="connectivity", default_age=40)
        self.assertEqual((evidence.expires_at, diagnostic["max_age"]), (140, 40))
        # Its own value always wins over the shared default.
        own = Node(NODE_ID, "Synthetic Ping", state_entity=PING, connectivity_max_age=12)
        evidence, diagnostic = self.read(own, "on", platform="ping", device_class="connectivity", default_age=40)
        self.assertEqual((evidence.expires_at, diagnostic["max_age"]), (112, 12))

    def test_multiple_services_remain_independent(self):
        monitors = tuple(f"sensor.service_{i}" for i in range(7))
        node = Node(NODE_ID, "Server", service_entities=monitors)
        entries = {entity: SimpleNamespace(platform="uptime_kuma", domain="sensor", translation_key="status",
                                           disabled_by=i == 4) for i, entity in enumerate(monitors[:5])}
        states = {entity: State(entity, value, {"device_class": "enum", "friendly_name": entity},
                                last_reported=datetime.fromtimestamp(100, UTC))
                  # The seventh monitor deliberately has no state.
                  for entity, value in zip(monitors, ("up", "down", "maintenance", "pending", "up", "up"), strict=False)}
        registry = SimpleNamespace(async_get=entries.get)
        results = read_services(node, states, registry, 101)
        self.assertEqual([s["entity_id"] for s in results], list(monitors))
        self.assertEqual([s["quality"] for s in results], ["online", "service_down", "monitor_maintenance",
                         "monitor_pending", "disabled", "incompatible_source", "missing"])
        self.assertEqual(read_services(node, states, registry, 401)[0]["quality"], "stale")
        self.assertIsNone(read_connectivity(node, states, registry, None, False, 101)[0])
