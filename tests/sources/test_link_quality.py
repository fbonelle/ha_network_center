"""Link quality: what is read, what is set aside, and when a published figure is told again."""

from datetime import UTC, datetime
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from homeassistant.core import State
from homeassistant.helpers import device_registry as dr

from custom_components.ha_network_center.sources import link_quality
from custom_components.ha_network_center.sources.link_quality import (
    history_buckets, link_sources, published_links, read_link_from, response_history, response_level, response_sensor,
    sensor_signal, signal_level, signal_sensors, tracker_reading,
)
from custom_components.ha_network_center.model.models import Node
from custom_components.ha_network_center.model.thresholds import (
    DEFAULTS, LINK_STALE_MINUTES, RESPONSE_FAST_MS, SIGNAL_FAIR_DBM, SIGNAL_GOOD_DBM,
)

NODE_ID = UUID(int=1)
TRACKER = "device_tracker.synthetic_client"
MONITOR = "sensor.synthetic_monitor_status"
RESPONSE = "sensor.synthetic_monitor_response_time"
NOW = 1_000.0


def state(entity_id, value, attributes=None, at=NOW - 10):
    return State(entity_id, value, attributes or {}, last_reported=datetime.fromtimestamp(at, UTC),
                 last_changed=datetime.fromtimestamp(at, UTC))


def entry(entity_id, platform, *, device_id=None, key=None, disabled=None):
    return SimpleNamespace(entity_id=entity_id, platform=platform, domain=entity_id.partition(".")[0],
                           device_id=device_id, translation_key=key, disabled_by=disabled)


class Registry:
    """The part of the entity registry the link readings use."""

    def __init__(self, *entries):
        self.entries = {item.entity_id: item for item in entries}
        self.entities = SimpleNamespace(get_entries_for_device_id=lambda device_id, include_disabled=False: [
            item for item in self.entries.values() if item.device_id == device_id and (include_disabled or not item.disabled_by)])

    def async_get(self, entity_id):
        return self.entries.get(entity_id)


class Devices:
    """The part of the device registry the link readings use: how each device is connected."""

    def __init__(self, **connections):
        self.devices = {key: SimpleNamespace(connections=set(found)) for key, found in connections.items()}

    def async_get(self, device_id):
        return self.devices.get(device_id)


ON_NETWORK = Devices(device=[("mac", "02:00:00:00:00:01")], monitor=[])


def tracker(**attributes):
    return state(TRACKER, "home", {"source_type": "router", "connection": "wifi", **attributes})


def signal_sensor(entity_id, value, at=NOW - 10, **attributes):
    return state(entity_id, value, {"device_class": "signal_strength", "unit_of_measurement": "dBm", **attributes}, at)


class SignalTests(unittest.TestCase):
    def test_the_levels_turn_at_minus_60_and_minus_70(self):
        self.assertEqual([signal_level(value) for value in (-40, -60, -60.5, -70, -70.5, -95)],
                         ["good", "good", "fair", "fair", "weak", "weak"])

    def test_a_router_tracker_gives_the_signal_and_the_rates_of_a_present_wireless_client(self):
        reading = tracker_reading(tracker(signal=-58, tx_rate=866000, rx_rate=780000), "tplink_router", NOW, 300)
        self.assertEqual(reading, {"signal_dbm": -58.0, "signal_source": "router", "signal_at": NOW - 10, "rate_down_mbps": 866.0,
                                   "rate_up_mbps": 780.0})

    def test_zero_a_percentage_and_an_impossible_power_are_no_measurement(self):
        for value in (0, 72, -121, "n/a", None, True):
            with self.subTest(value=value):
                self.assertEqual(tracker_reading(tracker(signal=value, tx_rate=0), "tplink_router", NOW, 300), {})

    def test_a_rate_is_read_only_where_its_unit_is_known(self):
        self.assertEqual(tracker_reading(tracker(tx_rate=866000, rx_rate=780000), "another_router", NOW, 300), {})
        self.assertEqual(tracker_reading(tracker(rssi="-61"), None, NOW, 300),
                         {"signal_dbm": -61.0, "signal_source": "router", "signal_at": NOW - 10})

    def test_an_absent_stale_or_wired_client_has_no_radio_link(self):
        away = state(TRACKER, "not_home", {"signal": -58})
        old = state(TRACKER, "home", {"signal": -58, "connection": "wifi"}, at=NOW - 3_600)
        wired = tracker(signal=-58, connection="wired")
        for reported in (None, away, old, wired):
            with self.subTest(reported=reported and reported.state):
                self.assertEqual(tracker_reading(reported, "tplink_router", NOW, 300), {})


def device_signal(states, entities, devices, device_id, now):
    """The signal the linked device measures itself, as a refresh reads it."""
    return sensor_signal(states, signal_sensors(entities, devices, device_id), now)


class DeviceSignalTests(unittest.TestCase):
    def read(self, states, *entries):
        return device_signal(states, Registry(*entries), ON_NETWORK, "device", NOW)

    def test_the_single_signal_sensor_of_the_linked_device_is_its_own_link(self):
        sensor = entry("sensor.synthetic_wifi_signal", "esphome", device_id="device")
        other = entry("sensor.synthetic_temperature", "esphome", device_id="device")
        states = {sensor.entity_id: signal_sensor(sensor.entity_id, "-67"),
                  other.entity_id: state(other.entity_id, "21", {"device_class": "temperature", "unit_of_measurement": "°C"})}
        self.assertEqual(self.read(states, sensor, other), (-67.0, NOW - 10), "the signal comes with the time it was measured")
        self.assertIsNone(device_signal(states, Registry(sensor), ON_NETWORK, None, NOW), "a record without a device has no sensor")

    def test_a_signal_measured_by_a_bluetooth_or_zigbee_device_is_not_a_wifi_signal(self):
        sensor = entry("sensor.synthetic_beacon_signal", "bluetooth", device_id="device")
        states = {sensor.entity_id: signal_sensor(sensor.entity_id, "-67")}
        for devices in (Devices(device=[("bluetooth", "02:00:00:00:00:01")]), Devices(device=[("zigbee", "00:11")]), Devices(), None):
            with self.subTest(devices=devices and devices.devices):
                self.assertIsNone(device_signal(states, Registry(sensor), devices, "device", NOW))
        both = Devices(device=[("bluetooth", "02:00:00:00:00:01"), ("mac", "02:00:00:00:00:02")])
        self.assertEqual(device_signal(states, Registry(sensor), both, "device", NOW)[0], -67.0, "a device with a network address is on the network")
        self.assertEqual(device_signal(states, Registry(sensor), Devices(device=[]), "device", NOW)[0], -67.0,
                         "a device registered without any address (an MQTT device) is not known to be another radio")

    def test_a_child_device_has_no_link_of_its_own_and_its_connections_are_not_read(self):
        sensor = entry("sensor.synthetic_channel_signal", "esphome", device_id="child")
        states = {sensor.entity_id: signal_sensor(sensor.entity_id, "-67")}
        # What a child device lacks cannot be read here (Home Assistant reports the read as
        # deprecated use, which needs a running instance): the test fails if the reading touches it.
        child = dr.ChildDeviceEntry(id="child", config_entry_id="entry", parent_device_id="device")
        self.assertIsNone(device_signal(states, Registry(sensor), SimpleNamespace(async_get=lambda key: child), "child", NOW))

    def test_two_signal_sensors_or_a_silent_one_say_nothing(self):
        first = entry("sensor.synthetic_wifi_signal", "esphome", device_id="device")
        second = entry("sensor.synthetic_beacon_signal", "esphome", device_id="device")
        states = {first.entity_id: signal_sensor(first.entity_id, "-67"), second.entity_id: signal_sensor(second.entity_id, "-80")}
        self.assertIsNone(self.read(states, first, second), "a device that reads other devices is ambiguous")
        states[second.entity_id] = signal_sensor(second.entity_id, "unavailable")
        self.assertIsNone(self.read(states, first, second), "a silent second sensor keeps the doubt")
        self.assertIsNone(self.read({first.entity_id: signal_sensor(first.entity_id, "-67", unit_of_measurement="%")}, first))
        self.assertIsNone(self.read({first.entity_id: signal_sensor(first.entity_id, "-67")},
                                    entry(first.entity_id, "ha_network_center", device_id="device")))


class ResponseTests(unittest.TestCase):
    def registry(self, **monitor):
        return Registry(entry(MONITOR, "uptime_kuma", device_id="monitor", key="status", **monitor),
                        entry(RESPONSE, "uptime_kuma", device_id="monitor", key="response_time"),
                        entry("sensor.synthetic_monitor_port", "uptime_kuma", device_id="monitor", key="port"))

    def test_the_response_time_is_the_one_of_the_host_monitor_bound_to_the_record(self):
        host = Node(NODE_ID, "Synthetic host", state_entity=MONITOR, kuma_mode="reachability")
        self.assertEqual(response_sensor(host, self.registry()), RESPONSE)
        service = Node(NODE_ID, "Synthetic service", state_entity=MONITOR)
        self.assertIsNone(response_sensor(service, self.registry()), "an application monitor times the application")
        self.assertIsNone(response_sensor(Node(NODE_ID, "No source"), self.registry()))
        ping = Node(NODE_ID, "Ping", state_entity="binary_sensor.synthetic_ping", kuma_mode="reachability")
        self.assertIsNone(response_sensor(ping, Registry(entry("binary_sensor.synthetic_ping", "ping", device_id="monitor"))))

    def test_a_record_gathers_what_each_source_gives_and_the_router_wins_for_the_signal(self):
        node = Node(NODE_ID, "Synthetic client", state_entity=MONITOR, kuma_mode="reachability", router_tracker=TRACKER,
                    tracker_router_id=UUID(int=2), device_id="device", link="wifi")
        own = entry("sensor.synthetic_wifi_signal", "esphome", device_id="device")
        registry = self.registry()
        registry.entries.update({TRACKER: entry(TRACKER, "tplink_router"), own.entity_id: own})
        states = {TRACKER: tracker(signal=-72, tx_rate=433000), own.entity_id: signal_sensor(own.entity_id, "-60"),
                  RESPONSE: state(RESPONSE, "4.2", {"unit_of_measurement": "ms"})}
        self.assertEqual(read_link_from(node, states, link_sources(node, registry, ON_NETWORK), NOW), {
            "signal_dbm": -72.0, "signal_source": "router", "signal_at": NOW - 10, "rate_down_mbps": 433.0, "response_ms": 4.2,
            "response_entity": RESPONSE})
        states[TRACKER] = tracker(signal=0)
        self.assertEqual(read_link_from(node, states, link_sources(node, registry, ON_NETWORK), NOW)["signal_source"], "device", "without a router figure the device's own counts")
        self.assertNotIn("signal_dbm", read_link_from(node, states, link_sources(node, registry, None), NOW), "without the device registry nothing says the device is on the network")
        states[RESPONSE] = state(RESPONSE, "5032", {"unit_of_measurement": "ms"})
        self.assertNotIn("response_ms", read_link_from(node, states, link_sources(node, registry, None), NOW), "a monitor that timed out measured nothing")
        registry.entries[TRACKER] = entry(TRACKER, "tplink_router", disabled="user")
        states[TRACKER] = tracker(signal=-50)
        self.assertEqual(read_link_from(node, states, link_sources(node, registry, ON_NETWORK), NOW)["signal_source"], "device", "a disabled tracker is not read")
        self.assertEqual(read_link_from(Node(NODE_ID, "Bare"), {}, link_sources(Node(NODE_ID, "Bare"), Registry(), None), NOW), {})


class PublicationTests(unittest.TestCase):
    def test_a_figure_is_kept_until_it_moves_enough_to_be_told(self):
        first = published_links({}, {NODE_ID: {"signal_dbm": -55.0, "signal_source": "router", "rate_down_mbps": 866.0,
                                               "response_ms": 10.0, "response_entity": RESPONSE}})
        self.assertEqual(first[NODE_ID]["signal_level"], "good")
        near = published_links(first, {NODE_ID: {"signal_dbm": -57.0, "signal_source": "router", "rate_down_mbps": 780.0,
                                                 "response_ms": 13.0, "response_entity": RESPONSE}})
        self.assertEqual(near, first, "two decibels, ten per cent and three milliseconds are not news")
        far = published_links(first, {NODE_ID: {"signal_dbm": -58.5, "signal_source": "router", "rate_down_mbps": 433.0,
                                                "response_ms": 40.0, "response_entity": RESPONSE}})
        self.assertEqual((far[NODE_ID]["signal_dbm"], far[NODE_ID]["rate_down_mbps"], far[NODE_ID]["response_ms"]), (-58.5, 433.0, 40.0))

    def test_a_level_a_source_or_a_reading_that_changes_is_told_at_once(self):
        first = published_links({}, {NODE_ID: {"signal_dbm": -59.0, "signal_source": "router"}})
        crossed = published_links(first, {NODE_ID: {"signal_dbm": -61.0, "signal_source": "router"}})
        self.assertEqual((crossed[NODE_ID]["signal_dbm"], crossed[NODE_ID]["signal_level"]), (-61.0, "fair"))
        other = published_links(first, {NODE_ID: {"signal_dbm": -60.0, "signal_source": "device"}})
        self.assertEqual((other[NODE_ID]["signal_dbm"], other[NODE_ID]["signal_source"]), (-60.0, "device"))
        self.assertEqual(published_links(first, {}), {}, "a reading that stops is no longer published")
        gained = published_links(first, {NODE_ID: {"signal_dbm": -59.0, "signal_source": "router", "rate_up_mbps": 6.0}})
        self.assertEqual(gained[NODE_ID]["rate_up_mbps"], 6.0)


    def test_an_old_signal_is_published_as_old_with_its_time_and_a_fresh_one_without(self):
        fresh = published_links({}, {NODE_ID: {"signal_dbm": -55.0, "signal_source": "device", "signal_at": NOW - 60}}, NOW)
        self.assertEqual(fresh[NODE_ID], {"signal_dbm": -55.0, "signal_source": "device", "signal_level": "good"},
                         "a time that moves at every report stays out of what is published")
        again = published_links(fresh, {NODE_ID: {"signal_dbm": -55.0, "signal_source": "device", "signal_at": NOW - 30}}, NOW + 30)
        self.assertEqual(again, fresh)
        # Fifteen minutes without a measurement: the figure is kept, said old, with the time it was taken.
        old = published_links(fresh, {NODE_ID: {"signal_dbm": -55.0, "signal_source": "device", "signal_at": NOW - 60}}, NOW + 840)
        self.assertEqual((old[NODE_ID].get("signal_stale"), old[NODE_ID].get("signal_at")), (True, NOW - 60))
        just = published_links(fresh, {NODE_ID: {"signal_dbm": -55.0, "signal_source": "device", "signal_at": NOW - 60}}, NOW + 839)
        self.assertNotIn("signal_stale", just[NODE_ID])
        # The threshold in force decides what is old.
        sooner = published_links({}, {NODE_ID: {"signal_dbm": -55.0, "signal_source": "device", "signal_at": NOW - 120}}, NOW,
                                 {**DEFAULTS, LINK_STALE_MINUTES: 2})
        self.assertTrue(sooner[NODE_ID]["signal_stale"])

    def test_a_sensor_keeps_its_last_measurement_whatever_its_age(self):
        sensor = entry("sensor.synthetic_wifi_signal", "esphome", device_id="device")
        states = {sensor.entity_id: signal_sensor(sensor.entity_id, "-58", at=NOW - 10_800)}
        self.assertEqual(device_signal(states, Registry(sensor), ON_NETWORK, "device", NOW), (-58.0, NOW - 10_800))
        states[sensor.entity_id] = state(sensor.entity_id, "unavailable", {"device_class": "signal_strength", "unit_of_measurement": "dBm"})
        self.assertIsNone(device_signal(states, Registry(sensor), ON_NETWORK, "device", NOW), "an unavailable sensor measures nothing")

    def test_a_response_time_reads_fast_fair_or_slow_and_its_level_is_told_at_once(self):
        self.assertEqual([response_level(ms) for ms in (0.4, 19.9, 20, 100, 100.1, 4_000)],
                         ["fast", "fast", "fair", "fair", "slow", "slow"])
        self.assertEqual(response_level(30, {**DEFAULTS, RESPONSE_FAST_MS: 50}), "fast")
        first = published_links({}, {NODE_ID: {"response_ms": 98.0, "response_entity": RESPONSE}})
        self.assertEqual(first[NODE_ID]["response_level"], "fair")
        crossed = published_links(first, {NODE_ID: {"response_ms": 102.0, "response_entity": RESPONSE}})
        self.assertEqual((crossed[NODE_ID]["response_ms"], crossed[NODE_ID]["response_level"]), (102.0, "slow"),
                         "four milliseconds are not news, another level is")
        held = published_links(first, {NODE_ID: {"response_ms": 95.0, "response_entity": RESPONSE}})
        self.assertEqual(held, first)

    def test_the_signal_thresholds_in_force_decide_the_level(self):
        self.assertEqual([signal_level(dbm) for dbm in (-60, -60.1, -70, -70.1)], ["good", "fair", "fair", "weak"])
        stricter = {**DEFAULTS, SIGNAL_GOOD_DBM: -50, SIGNAL_FAIR_DBM: -65}
        self.assertEqual([signal_level(dbm, stricter) for dbm in (-50, -55, -65, -66)], ["good", "fair", "fair", "weak"])


class HistoryTests(unittest.IsolatedAsyncioTestCase):
    def test_half_hour_medians_with_silent_half_hours_left_empty(self):
        points = history_buckets([(10, 4.0), (20, 8.0), (30, 5.0), (3_700, 9.0), (9_999, 1.0), (-5, 1.0)], 0, 5_400)
        self.assertEqual(points, [[0, 5.0], [1_800, None], [3_600, 9.0]])

    async def test_the_history_is_read_from_recorder_and_never_from_a_probe(self):
        hass = MagicMock()
        hass.config.components = set()
        self.assertIsNone(await response_history(hass, RESPONSE), "without Recorder there is no history")
        hass.config.components = {"recorder"}
        recorded = [state(RESPONSE, "4"), state(RESPONSE, "unavailable"), state(RESPONSE, "5032"), state(RESPONSE, "6")]
        instance = MagicMock()
        instance.async_add_executor_job = AsyncMock(side_effect=lambda job, *args: job(*args))
        with patch("homeassistant.components.recorder.get_instance", return_value=instance), \
                patch("homeassistant.components.recorder.history.state_changes_during_period",
                      return_value={RESPONSE: recorded}) as read:
            history = await response_history(hass, RESPONSE)
        self.assertEqual(read.call_args.kwargs["entity_id"], RESPONSE)
        self.assertTrue(read.call_args.kwargs["descending"], "a bounded read keeps the latest hours")
        self.assertEqual((history["samples"], history["bucket_seconds"], len(history["points"])), (2, 1_800, 48))
        self.assertEqual(history["end"] - history["start"], 86_400)
        instance.async_add_executor_job = AsyncMock(side_effect=RuntimeError("synthetic"))
        with patch("homeassistant.components.recorder.get_instance", return_value=instance), \
                self.assertLogs(link_quality._LOGGER, "WARNING") as logs:
            self.assertIsNone(await response_history(hass, RESPONSE))
        self.assertNotIn("synthetic", "".join(logs.output))
        self.assertNotIn(RESPONSE, "".join(logs.output))


class CommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_history_command_answers_for_a_record_that_has_a_response_time_only(self):
        from homeassistant.config_entries import ConfigEntryState

        from custom_components.ha_network_center.panel import equipment_commands as commands

        host = Node(NODE_ID, "Synthetic host", state_entity=MONITOR, kuma_mode="reachability")
        bare = Node(UUID(int=2), "Bare")
        entry_ = SimpleNamespace(state=ConfigEntryState.LOADED, entry_id="entry", options={}, data={"nodes": []},
                                 runtime_data=SimpleNamespace(topology=SimpleNamespace(nodes={NODE_ID: host, bare.node_id: bare}),
                                                              thresholds=dict(DEFAULTS)))
        hass = MagicMock()
        hass.config_entries.async_entries.return_value = [entry_]
        connection = MagicMock()
        connection.user.is_admin = True
        handler = commands.link_history.__wrapped__.__wrapped__
        registry = ResponseTests().registry()
        history = {"start": 0.0, "end": 86_400.0, "bucket_seconds": 1_800, "samples": 3, "points": []}
        with patch.object(commands.er, "async_get", return_value=registry), \
                patch.object(commands, "response_history", AsyncMock(return_value=history)) as read:
            await handler(hass, connection, {"id": 1, "node_id": str(bare.node_id)})
            connection.send_error.assert_called_once_with(1, "not_found", "No response time is recorded for this equipment")
            read.assert_not_awaited()
            await handler(hass, connection, {"id": 2, "node_id": str(NODE_ID)})
            connection.send_result.assert_called_once_with(2, {"entity_id": RESPONSE, **history})
            read.return_value = None
            await handler(hass, connection, {"id": 3, "node_id": str(NODE_ID)})
            connection.send_error.assert_called_with(3, "unavailable", "The recorded history cannot be read")


if __name__ == "__main__":
    unittest.main()


class LinkSourceMemoTests(unittest.TestCase):
    """The coordinator looks a record's link entities up once, until a registry changes."""

    def test_link_entities_are_looked_up_once_and_again_after_a_registry_change(self):
        from unittest.mock import patch

        from custom_components.ha_network_center.runtime.coordinator import Runtime
        from custom_components.ha_network_center.sources.link_quality import LinkSources

        node = Node(NODE_ID, "Synthetic client", device_id="device")
        runtime = SimpleNamespace(_link_sources={}, source_states={}, thresholds=dict(DEFAULTS))
        readings = SimpleNamespace(devices=None, link_quality={}, sources=None)
        found = LinkSources(None, False, (), None)
        with patch("custom_components.ha_network_center.runtime.source_reading.link_sources", return_value=found) as lookup:
            Runtime._read_link(runtime, node, readings, None, NOW)
            Runtime._read_link(runtime, node, readings, None, NOW)
            self.assertEqual(lookup.call_count, 1, "a second refresh reads the states only")
            Runtime.forget_link_sources(runtime)
            Runtime._read_link(runtime, node, readings, None, NOW)
            self.assertEqual(lookup.call_count, 2, "an entity registry change looks the entities up again")
        from homeassistant.core import is_callback

        # A registry listener that is not a callback would run in another thread than the refresh.
        self.assertTrue(is_callback(Runtime.forget_link_sources) and is_callback(Runtime.forget_organizations))
