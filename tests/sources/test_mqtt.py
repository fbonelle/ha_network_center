"""MQTT devices: presence from their own entities, interface addresses they publish."""

from __future__ import annotations

from types import SimpleNamespace
from unittest import TestCase
from uuid import UUID

from custom_components.ha_network_center.inventory import discovery
from custom_components.ha_network_center.sources.registry import interface_mac_sensor, mqtt_device, published_macs
from custom_components.ha_network_center.model.models import Node, Source
from custom_components.ha_network_center.sources.presence import mqtt_presence, read_connectivity
from homeassistant.core import State
from homeassistant.util.dt import utc_from_timestamp


def state(entity, value, at=100, **attrs):
    return State(entity, value, attrs, last_reported=utc_from_timestamp(at), last_changed=utc_from_timestamp(at))


def entry(entity_id, original_name=None, platform="mqtt", unique_id=None):
    return SimpleNamespace(entity_id=entity_id, domain=entity_id.partition(".")[0], platform=platform,
                           original_name=original_name, translation_key=None, unique_id=unique_id,
                           disabled_by=None, device_id="device")


class States(dict):
    """Source states with an MQTT client connection flag."""

    def __init__(self, *args, connected=True):
        super().__init__(*args)
        self.connected = connected
        self.disabled = ()

    def mqtt_connected(self):
        return self.connected


class Registry:
    def __init__(self, *entries):
        self.entries = {item.entity_id: item for item in entries}

    def async_get(self, entity_id):
        return self.entries.get(entity_id)


class PresenceTests(TestCase):
    NODE = Node(UUID(int=1), "Heat pump", state_entity="sensor.heat_pump_signal", connectivity_max_age=300)

    def read(self, states, now=200):
        registry = Registry(entry("sensor.heat_pump_signal", "Wifi - Signal"))
        return read_connectivity(self.NODE, states, registry, None, False, now)

    def test_an_intermittent_mqtt_device_checks_in_with_each_message(self):
        """Whatever entity is bound as its presence, its last message dates the check-in."""
        node = Node(UUID(int=1), "Synthetic probe", state_entity="sensor.heat_pump_signal", connectivity_max_age=300,
                    sleepy=True, expected_checkin_interval=3600, checkin_tolerance=300)
        registry = Registry(entry("sensor.heat_pump_signal", "Wifi - Signal"))

        def read(value, reported_at, now=10_000):
            moment = utc_from_timestamp(reported_at)
            held = State("sensor.heat_pump_signal", value, {}, last_changed=moment, last_reported=moment)
            return read_connectivity(node, States({"sensor.heat_pump_signal": held}), registry, None, False, now)

        observation, diagnostic = read("-63", 9_970)
        self.assertTrue(observation.reachable)
        self.assertEqual(diagnostic["last_checkin"], 9_970)
        observation, diagnostic = read("-63", 8_800)
        self.assertIsNone(observation, "an old message proves nothing about now")
        self.assertEqual((diagnostic["quality"], diagnostic["last_checkin"]), ("stale", 8_800), "it still dates the last check-in")
        observation, diagnostic = read("unavailable", 9_970)
        self.assertFalse(observation.reachable)
        self.assertNotIn("last_checkin", diagnostic, "the last will of a device is no check-in")

    def test_a_recent_message_proves_presence(self):
        observation, diagnostic = self.read(States({"sensor.heat_pump_signal": state("sensor.heat_pump_signal", "-63")}))
        self.assertTrue(observation.reachable)
        self.assertEqual((observation.source, observation.observed_at), (Source.MQTT, 100))
        self.assertEqual(diagnostic, {"provider": "mqtt", "max_age": 300, "quality": "observed"})

    def test_an_unavailable_entity_is_a_current_absence_while_the_client_is_connected(self):
        observation, _ = self.read(States({"sensor.heat_pump_signal": state("sensor.heat_pump_signal", "unavailable")}),
                                   now=5000)
        self.assertFalse(observation.reachable)
        self.assertEqual(observation.observed_at, 5000, "the last will is a current fact, not an old reading")

    def test_a_broker_outage_says_nothing_about_the_devices(self):
        states = States({"sensor.heat_pump_signal": state("sensor.heat_pump_signal", "unavailable")}, connected=False)
        observation, diagnostic = self.read(states)
        self.assertIsNone(observation)
        self.assertEqual(diagnostic["quality"], "broker_disconnected")

    def test_an_entity_unavailable_since_the_start_waits_for_its_device(self):
        # Home Assistant finished starting at 1000; the entity has been unavailable since 900.
        quiet = state("sensor.x", "unavailable", at=900)
        self.assertEqual(mqtt_presence(quiet, 1100, 300, True, None), ("awaiting_announcement", None))
        self.assertEqual(mqtt_presence(quiet, 1100, 300, True, 1000), ("awaiting_announcement", None))
        self.assertEqual(mqtt_presence(quiet, 1300, 300, True, 1000), ("observed", False),
                         "a device still silent after the reading age is absent")
        # A last will received after the start is a current absence at once.
        self.assertEqual(mqtt_presence(state("sensor.x", "unavailable", at=1050), 1100, 300, True, 1000), ("observed", False))

    def test_the_start_time_is_read_from_the_source_states(self):
        states = States({"sensor.heat_pump_signal": state("sensor.heat_pump_signal", "unavailable", at=900)})
        states.started_at = 1000
        observation, diagnostic = self.read(states, now=1100)
        self.assertIsNone(observation)
        self.assertEqual(diagnostic["quality"], "awaiting_announcement")

    def test_an_old_value_without_news_says_nothing(self):
        self.assertEqual(mqtt_presence(state("sensor.x", "-63"), 400, 300, True), ("stale", None))
        self.assertEqual(mqtt_presence(state("sensor.x", "-63", restored=True), 150, 300, True), ("restored", None))
        self.assertEqual(mqtt_presence(state("sensor.x", "-63", at=500), 400, 300, True), ("timestamp_ahead", None))
        self.assertEqual(mqtt_presence(None, 400, 300, True), ("missing", None))

    def test_an_mqtt_connectivity_binary_sensor_keeps_its_own_meaning(self):
        node = Node(UUID(int=2), "Plug", state_entity="binary_sensor.plug_status")
        registry = Registry(entry("binary_sensor.plug_status", "Status"))
        states = States({"binary_sensor.plug_status": state("binary_sensor.plug_status", "off", device_class="connectivity")})
        observation, _ = read_connectivity(node, states, registry, None, False, 150)
        self.assertFalse(observation.reachable)
        self.assertEqual(observation.observed_at, 100)


class FakeHass:
    def __init__(self, entries, states, disabled=()):
        self.entries = entries
        self.states = SimpleNamespace(get=states.get)
        options = {"disabled_network_sources": list(disabled)}
        self.config_entries = SimpleNamespace(async_entries=lambda domain: [SimpleNamespace(options=options)])


class InterfaceAddressTests(TestCase):
    def setUp(self):
        self.entries = [
            entry("sensor.heat_pump_mac_address", "MAC-Address", unique_id="HVAC_1_wifi_mac"),
            # A bridge also publishes the address of a Bluetooth thermometer it reads.
            entry("sensor.heat_pump_sensor_mac", "Sensor - MAC", unique_id="HVAC_1_sensor_thermometer_mac"),
            entry("sensor.heat_pump_ip", "IP-Address"),
        ]
        self.states = {
            "sensor.heat_pump_mac_address": state("sensor.heat_pump_mac_address", "02:11:22:33:44:55"),
            "sensor.heat_pump_sensor_mac": state("sensor.heat_pump_sensor_mac", "a4:c1:38:00:00:01"),
            "sensor.heat_pump_ip": state("sensor.heat_pump_ip", "192.0.2.10"),
        }
        self.device = SimpleNamespace(id="device", identifiers={("mqtt", "273152240597684")}, connections=set())
        self.registry = SimpleNamespace()
        self.original = discovery.er.async_entries_for_device, discovery.er.async_get
        discovery.er.async_entries_for_device = lambda registry, device_id: self.entries
        discovery.er.async_get = lambda hass: self.registry

    def tearDown(self):
        discovery.er.async_entries_for_device, discovery.er.async_get = self.original

    def test_only_the_device_own_interface_address_counts(self):
        hass = FakeHass(self.entries, self.states)
        self.assertEqual(published_macs(hass, self.device), {"02:11:22:33:44:55"})
        self.assertEqual(discovery.device_macs(self.device, hass), {"02:11:22:33:44:55"})
        self.assertEqual(discovery.device_macs(self.device), set(), "without hass only registry connections count")

    def test_the_devices_of_this_integration_are_no_source(self):
        # Each declares the addresses of its record so that Home Assistant links it to the others.
        own = SimpleNamespace(id="own", connections={("mac", "02:11:22:33:44:55")}, identifiers={("ha_network_center", "entry_node")})
        other = SimpleNamespace(id="other", connections=own.connections, identifiers={("synthetic", "x")})
        self.assertEqual(discovery.device_macs(own), set())
        self.assertEqual(discovery.device_macs(other), {"02:11:22:33:44:55"})

    def test_names_that_identify_an_interface_address(self):
        for name in ("MAC-Address", "Adresse MAC", "WiFi MAC", "mac_address", "Ethernet MAC"):
            with self.subTest(name=name):
                self.assertTrue(interface_mac_sensor(entry("sensor.x", name)))
        for name in ("Sensor - MAC", "MAC", "IP-Address", "Signal"):
            with self.subTest(name=name):
                self.assertFalse(interface_mac_sensor(entry("sensor.x", name)))
        self.assertFalse(interface_mac_sensor(entry("binary_sensor.mac_address", "MAC-Address")))

    def test_unavailable_invalid_and_multicast_values_are_ignored(self):
        for value in ("unavailable", "unknown", "not a mac", "00:00:00:00:00:00", "01:00:5e:00:00:01"):
            with self.subTest(value=value):
                self.states["sensor.heat_pump_mac_address"] = state("sensor.heat_pump_mac_address", value)
                self.assertEqual(published_macs(FakeHass(self.entries, self.states), self.device), set())

    def test_zigbee2mqtt_devices_and_a_disabled_source_contribute_nothing(self):
        zigbee = SimpleNamespace(id="device", identifiers={("mqtt", "zigbee2mqtt_0x00158d0001")}, connections=set())
        self.assertFalse(mqtt_device(zigbee))
        self.assertEqual(published_macs(FakeHass(self.entries, self.states), zigbee), set())
        self.assertEqual(published_macs(FakeHass(self.entries, self.states, disabled=["mqtt"]), self.device), set())
        other = SimpleNamespace(id="device", identifiers={("esphome", "abc")}, connections=set())
        self.assertEqual(published_macs(FakeHass(self.entries, self.states), other), set())
