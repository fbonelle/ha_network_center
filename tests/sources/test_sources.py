"""Provider semantics for synthetic Home Assistant states."""

from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
import unittest
from uuid import UUID

from homeassistant.core import State

from custom_components.ha_network_center.model.models import Node, Source
from custom_components.ha_network_center.sources.presence import read_connectivity, read_services, silence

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

    def test_a_push_integration_state_stays_current_while_its_entity_is_available(self):
        node = Node(NODE_ID, "Synthetic display", state_entity="binary_sensor.synthetic_display_status",
                    state_source=Source.CONNECTIVITY_ENTITY)
        entry = SimpleNamespace(platform="esphome", domain="binary_sensor", translation_key=None, disabled_by=None)
        registry = SimpleNamespace(async_get=lambda _: entry)

        class States(dict):
            started_at = 1_000.0

            def __init__(self, pushing, *args):
                super().__init__(*args)
                self.pushing = pushing

            def push_class(self, platform):
                return self.pushing

        def read(value, *, pushing="local", changed_at=2_000, now=50_000):
            moment = datetime.fromtimestamp(changed_at, UTC)
            state = State(node.state_entity, value, {"device_class": "connectivity"}, last_changed=moment, last_reported=moment)
            return read_connectivity(node, States(pushing, {node.state_entity: state}), registry, None, True, now)

        evidence, diagnostic = read("on")
        self.assertTrue(evidence.reachable, "an 'on' written once, hours ago, still says the device is connected")
        self.assertEqual((evidence.observed_at, diagnostic["quality"]), (50_000, "observed"))
        self.assertFalse(read("off")[0].reachable, "a disconnection is current too")
        evidence, diagnostic = read("unavailable")
        self.assertFalse(evidence.reachable, "an entity turned unavailable is the integration losing its device")
        evidence, diagnostic = read("unavailable", changed_at=900, now=1_100)
        self.assertIsNone(evidence, "just after a start, the integration has not reached the device yet")
        self.assertEqual(diagnostic["quality"], "awaiting_announcement")
        self.assertIsNotNone(read("unavailable", changed_at=900, now=1_400)[0], "once the reading age has passed, it is an absence")
        evidence, diagnostic = read("on", pushing=None)
        self.assertIsNone(evidence, "a polling integration's old reading expires")
        self.assertEqual(diagnostic["quality"], "stale")
        self.assertIsNone(read("unavailable", pushing=None)[0])
        # A cloud integration also publishes on change, but loses its entities with its service
        # or the Internet access: unavailable then says nothing about the device.
        self.assertTrue(read("on", pushing="cloud")[0].reachable)
        self.assertFalse(read("off", pushing="cloud")[0].reachable)
        evidence, diagnostic = read("unavailable", pushing="cloud")
        self.assertIsNone(evidence, "a cloud integration's unavailable entity is not an absence")
        self.assertEqual(diagnostic["quality"], "unavailable")

    def test_an_intermittent_equipment_on_a_push_integration_checks_in_while_it_answers(self):
        """An "on" written once, hours ago, is a check-in of now: the device is still connected."""
        node = Node(NODE_ID, "Synthetic display", state_entity="binary_sensor.synthetic_display_status",
                    state_source=Source.CONNECTIVITY_ENTITY, sleepy=True, expected_checkin_interval=3600, checkin_tolerance=300)
        entry = SimpleNamespace(platform="esphome", domain="binary_sensor", translation_key=None, disabled_by=None)
        registry = SimpleNamespace(async_get=lambda _: entry)

        class States(dict):
            started_at = 1_000.0

            def __init__(self, pushing, *args):
                super().__init__(*args)
                self.pushing = pushing

            def push_class(self, platform):
                return self.pushing

        def checkin(value, pushing, *, changed_at=2_000, now=9_200):
            moment = datetime.fromtimestamp(changed_at, UTC)
            state = State(node.state_entity, value, {"device_class": "connectivity"}, last_changed=moment, last_reported=moment)
            return read_connectivity(node, States(pushing, {node.state_entity: state}), registry, None, True, now)[1].get("last_checkin")

        self.assertEqual(checkin("on", "local"), 9_200, "connected since two hours: it checks in now")
        self.assertEqual(checkin("on", "cloud"), 9_200)
        self.assertEqual(checkin("on", None, changed_at=9_100), 9_100, "a polled integration dates the check-in by its last report")
        self.assertEqual(checkin("on", None), 2_000, "an old report of a polled integration is the last check-in known")
        self.assertIsNone(checkin("off", "local"), "a device that left has not checked in")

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

    def test_an_equipment_without_news_says_what_is_missing(self):
        """Each reason nothing is known reads as its cause, with the source and, once stale, since when."""
        node = Node(NODE_ID, "Synthetic Ping", state_entity=PING, connectivity_max_age=12)
        for value, fields, expected in (
            ("on", {"now": 112}, {"cause": "stale", "provider": "ping_entity", "since": 100.0}),
            ("unavailable", {}, {"cause": "unavailable", "provider": "ping_entity"}),
            (None, {}, {"cause": "unavailable", "provider": "ping_entity"}),
            ("on", {"restored": True}, {"cause": "unavailable", "provider": "ping_entity"}),
            ("on", {"disabled": True}, {"cause": "disabled", "provider": "ping_entity"}),
            ("on", {"now": 99}, {"cause": "other", "provider": "ping_entity"}),
        ):
            with self.subTest(expected=expected, value=value):
                _evidence, diagnostic = self.read(node, value, platform="ping", device_class="connectivity", **fields)
                self.assertEqual(silence(diagnostic), expected)
        # A fresh reading keeps no date: only a stale source says since when it is silent.
        _evidence, fresh = self.read(node, "on", platform="ping", device_class="connectivity")
        self.assertNotIn("reported_at", fresh)
        # Without a presence source there is nothing to name, and nothing known says "other".
        self.assertEqual(silence({"quality": "not_configured", "provider": "children"}), {"cause": "none"})
        self.assertEqual(silence({"quality": "awaiting_announcement", "provider": "mqtt"}), {"cause": "starting", "provider": "mqtt"})
        self.assertEqual(silence({"quality": "broker_disconnected", "provider": "mqtt"}), {"cause": "broker", "provider": "mqtt"})
        self.assertEqual(silence({}), {"cause": "other"})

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


class PushIntegrationTests(unittest.TestCase):
    def test_an_integration_publishes_on_change_as_its_manifest_says_and_the_answer_is_kept(self):
        from unittest.mock import MagicMock, patch

        from homeassistant.core import CoreState

        from custom_components.ha_network_center.sources.provider_settings import SourceStates

        from homeassistant.loader import IntegrationNotLoaded

        classes = {"esphome": "local_push", "synthetic_cloud": "cloud_push", "ping": "local_polling"}
        hass = MagicMock(state=CoreState.running)

        def loaded_integration(_hass, domain):
            # The loader refuses an integration it has not loaded with its own error.
            if domain not in classes:
                raise IntegrationNotLoaded(domain)
            return SimpleNamespace(iot_class=classes[domain])

        with patch("custom_components.ha_network_center.sources.provider_settings.async_get_loaded_integration", side_effect=loaded_integration) as loaded:
            states = SourceStates(hass, ())
            self.assertEqual([states.push_class(name) for name in ("esphome", "synthetic_cloud", "ping", "esphome")],
                             ["local", "cloud", None, "local"])
            self.assertEqual(loaded.call_count, 3, "each integration is looked up once")
            self.assertIsNone(states.push_class(None))
            self.assertIsNone(states.push_class("not_loaded"), "an integration that is not loaded is read as polled")
            # An entity is read as its integration publishes; one nobody registered is read as polled.
            registered = {"binary_sensor.wan": SimpleNamespace(platform="esphome"), "binary_sensor.ping": SimpleNamespace(platform="ping")}
            with patch("custom_components.ha_network_center.sources.provider_settings.er.async_get") as registry:
                registry.return_value.async_get.side_effect = registered.get
                self.assertEqual([states.publishes_on_change(name) for name in ("binary_sensor.wan", "binary_sensor.ping", "binary_sensor.file")],
                                 ["local", None, None])
            # Once it has loaded it is asked again: a refusal is not kept.
            classes["not_loaded"] = "local_push"
            self.assertEqual(states.push_class("not_loaded"), "local")

