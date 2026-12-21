"""Wi-Fi listeners read through Home Assistant: recognition, placement, presence, inventory and slots."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from homeassistant.core import State
from homeassistant.helpers import device_registry as dr

from custom_components.ha_network_center import listeners
from custom_components.ha_network_center.listeners import (
    LISTENER_SOURCE,
    Heard,
    ListenerCache,
    ListenerIndex,
    ListenerSlots,
    declared_bssids,
    heard_clients,
    heard_radios,
    is_listener_device,
    is_listener_tracker,
    listener_rows,
    slot_values,
)
from custom_components.ha_network_center.refresh_readings import RefreshReadings
from custom_components.ha_network_center.source_reading import SourceReading
from custom_components.ha_network_center.sources import _tracker_kind

from custom_components.ha_network_center.coordinator import parse_nodes
from custom_components.ha_network_center.transfer import NODE

ROUTER, UPSTAIRS, CELLAR, CLIENT, OTHER = (str(UUID(int=n)) for n in range(1, 6))
UP_24, UP_5, CELLAR_24 = "5e:e9:31:7a:40:05", "5e:e9:31:7a:40:06", "5e:e9:31:7a:50:16"
LISTENER = "020000000001"
PHONE = "02:00:00:00:00:21"
LAPTOP = "02:00:00:00:00:22"


def house(**changes):
    """A synthetic house: a router, two access points and a client on the router's network."""
    base = {
        ROUTER: {"name": "Router", "node_type": "router", "is_root": True},
        UPSTAIRS: {"name": "Upstairs", "node_type": "access_point", "parent_id": ROUTER, "link": "wired", "wifi_radios": [
            {"band_ghz": 2.4, "networks": [{"ssid": "home", "bssid": UP_24}]},
            {"band_ghz": 5, "standard": "wifi6", "networks": [{"ssid": "home", "bssid": UP_5}]}]},
        CELLAR: {"name": "Cellar", "node_type": "access_point", "parent_id": ROUTER, "link": "wired",
                 "wifi_radios": [{"band_ghz": 2.4, "networks": [{"ssid": "cellar", "bssid": CELLAR_24}]}]},
        CLIENT: {"name": "Tablet", "link": "wifi", "assigned_router_id": ROUTER},
        OTHER: {"name": "Other router", "node_type": "router", "is_root": True},
    }
    for key, change in changes.items():
        base[globals()[key]] = {**base[globals()[key]], **change}
    return parse_nodes([NODE({"node_id": key, **{field: item for field, item in value.items() if item is not None}})
                        for key, value in base.items()])


def entry(entity_id, object_id, *, listener=LISTENER, platform="mqtt", disabled=None, device="listener-device"):
    return SimpleNamespace(entity_id=entity_id, unique_id=f"hnc_listener_{listener}_{object_id}", platform=platform,
                           disabled_by=disabled, device_id=device)


def registry(*entries):
    return SimpleNamespace(entities={item.entity_id: item for item in entries})


def client_state(entity_id, mac, bssid, *, state="home", band="5", seen=100.0):
    return State(entity_id, state, {"mac": mac, "bssid": bssid, "band": band, "last_seen_ts": seen, "source_type": "router"})


class Index(dict):
    """States by entity, read as Home Assistant's state machine is."""


def slot_entries():
    return [entry(f"text.listener_bssids_{n}", f"bssids_{n}") for n in range(1, 5)]


class RecognitionTests(TestCase):
    def test_entities_are_recognised_by_the_unique_identifiers_of_the_contract(self):
        index = ListenerIndex.read(registry(
            *slot_entries(),
            entry("sensor.listener_status", "status"),
            entry("device_tracker.phone", "client_020000000021"),
            entry("sensor.radio", "radio_5ee9317a4006"),
            entry("device_tracker.other", "client_020000000022", platform="tplink_router"),
            entry("device_tracker.disabled", "client_020000000023", disabled="user"),
            SimpleNamespace(entity_id="sensor.unrelated", unique_id="something", platform="mqtt", disabled_by=None, device_id=None),
        ))
        listener = index.listeners[LISTENER]
        self.assertEqual(listener.slots, {n: f"text.listener_bssids_{n}" for n in range(1, 5)})
        self.assertEqual((listener.status, listener.clients, listener.radios),
                         ("sensor.listener_status", ["device_tracker.phone"], ["sensor.radio"]))
        self.assertEqual(index.client_trackers(), ["device_tracker.phone"])
        self.assertEqual(ListenerIndex.read(SimpleNamespace()).listeners, {}, "a registry without entities lists none")

    def test_a_listener_tracker_ranks_as_a_scan_and_a_listener_device_is_not_a_client(self):
        tracker = entry("device_tracker.phone", "client_020000000021")
        self.assertTrue(is_listener_tracker(tracker))
        self.assertFalse(is_listener_tracker(entry("sensor.listener_status", "status")))
        self.assertEqual(_tracker_kind(tracker, client_state("device_tracker.phone", PHONE, UP_5)), "scan")
        self.assertTrue(is_listener_device(SimpleNamespace(manufacturer="Network Center", model="Wi-Fi listener (Docker)")))
        self.assertTrue(is_listener_device(SimpleNamespace(manufacturer="Network Center", model="Wi-Fi listener (ESPHome)")))
        self.assertFalse(is_listener_device(SimpleNamespace(manufacturer="Network Center", model=None)))
        self.assertFalse(is_listener_device(SimpleNamespace(manufacturer="Other", model="Wi-Fi listener (Docker)")))
        child = MagicMock(spec=dr.ChildDeviceEntry)
        self.assertFalse(is_listener_device(child), "a child device has no manufacturer to read")

    def test_the_index_is_read_again_only_after_its_delay(self):
        cache = ListenerCache()
        first = registry(entry("device_tracker.phone", "client_020000000021"))
        self.assertEqual(cache.get(first, now=0).client_trackers(), ["device_tracker.phone"])
        self.assertEqual(cache.get(registry(), now=listeners.INDEX_SECONDS - 1).client_trackers(), ["device_tracker.phone"])
        self.assertEqual(cache.get(registry(), now=listeners.INDEX_SECONDS).client_trackers(), [])
        cache.forget()
        self.assertEqual(cache.get(first, now=listeners.INDEX_SECONDS + 1).client_trackers(), ["device_tracker.phone"])


class HeardTests(TestCase):
    def setUp(self):
        self.index = ListenerIndex.read(registry(
            entry("device_tracker.phone", "client_020000000021"),
            entry("device_tracker.phone_other", "client_020000000021", listener="020000000002"),
            entry("device_tracker.laptop", "client_020000000022"),
            entry("sensor.radio_5", "radio_5ee9317a4006"),
            entry("sensor.radio_24", "radio_5ee9317a4005")))
        self.radios = {UP_5: UPSTAIRS, UP_24: UPSTAIRS}

    def test_the_latest_frame_with_a_declared_bssid_places_a_present_client(self):
        states = Index({
            "device_tracker.phone": client_state("device_tracker.phone", PHONE, UP_5, seen=100),
            "device_tracker.phone_other": client_state("device_tracker.phone_other", PHONE, UP_24, band="2.4", seen=200),
            "device_tracker.laptop": client_state("device_tracker.laptop", LAPTOP, "5e:e9:31:7a:40:99")})
        heard = heard_clients(self.index, states, self.radios)
        self.assertEqual(heard, {PHONE: Heard("device_tracker.phone_other", UP_24, 2.4, 200.0)},
                         "the most recent frame wins and an undeclared BSSID places nothing")
        states["device_tracker.phone_other"] = client_state("device_tracker.phone_other", PHONE, UP_24, state="not_home")
        self.assertEqual(heard_clients(self.index, states, self.radios)[PHONE].bssid, UP_5, "an absent tracker says nothing")
        states["device_tracker.phone"] = State("device_tracker.phone", "home", {"mac": "not a mac", "bssid": UP_5})
        self.assertEqual(heard_clients(self.index, states, self.radios), {})

    def test_radio_facts_keep_only_what_the_declarations_accept(self):
        states = Index({
            "sensor.radio_5": State("sensor.radio_5", "36", {"bssid": UP_5, "band": "5", "channel": 36,
                                                             "channel_width": 160, "standard": "wifi6"}),
            "sensor.radio_24": State("sensor.radio_24", "1", {"bssid": UP_24, "band": "2.4", "channel": 1,
                                                              "channel_width": 80, "standard": "wifi5"})})
        self.assertEqual(heard_radios(self.index, states, self.radios), {
            UP_5: {"bssid": UP_5, "band_ghz": 5.0, "channel": 36, "channel_width_mhz": 160, "standard": "wifi6"},
            UP_24: {"bssid": UP_24, "band_ghz": 2.4, "channel": 1}})
        states["sensor.radio_5"] = State("sensor.radio_5", "unavailable", {"bssid": UP_5, "band": "5"})
        self.assertNotIn(UP_5, heard_radios(self.index, states, self.radios))


class PlacementTests(TestCase):
    def place(self, topology, heard, **values):
        readings = RefreshReadings(**{"network_routers": {}, "estimated_wifi": {}, "wifi": {}, "sources": None, **values})
        runtime = SimpleNamespace(topology=topology)
        for node in topology.nodes.values():
            SourceReading._place_heard(runtime, node, readings, heard)
        return readings

    def test_a_heard_client_is_placed_under_the_access_point_of_its_bssid(self):
        topology = house(CLIENT={"mac_addresses": [PHONE], "assigned_router_id": None})
        readings = self.place(topology, {PHONE: Heard("device_tracker.phone", UP_5, 5.0, 100.0)},
                              estimated_wifi={UUID(CLIENT): CELLAR})
        self.assertEqual(readings.estimated_wifi, {UUID(CLIENT): UPSTAIRS}, "the listener wins over a subnet estimate")
        self.assertEqual(readings.listener_wifi, {UUID(CLIENT)})
        self.assertEqual(readings.network_routers, {UUID(CLIENT): ROUTER})
        self.assertEqual(readings.wifi_bands, {UUID(CLIENT): (5.0, "listener")})

    def test_a_source_that_places_the_client_or_another_network_wins(self):
        heard = {PHONE: Heard("device_tracker.phone", UP_5, 5.0, 100.0)}
        topology = house(CLIENT={"mac_addresses": [PHONE]})
        named = self.place(topology, heard, observed_wifi={UUID(CLIENT): CELLAR}, wifi_bands={UUID(CLIENT): (2.4, "tracker")})
        self.assertEqual((named.estimated_wifi, named.listener_wifi), ({}, set()), "an access point a source names wins")
        other = self.place(topology, heard, network_routers={UUID(CLIENT): OTHER})
        self.assertEqual(other.estimated_wifi, {}, "a router that places the client elsewhere wins")
        declared = self.place(house(CLIENT={"mac_addresses": [PHONE], "parent_id": CELLAR, "assigned_router_id": None}), heard)
        self.assertEqual(declared.estimated_wifi, {}, "a declared parent wins")
        wired = self.place(house(CLIENT={"mac_addresses": [PHONE], "link": "wired"}), heard)
        self.assertEqual(wired.estimated_wifi, {}, "a declared cable is not placed under an access point")
        measured = self.place(topology, heard, wifi_bands={UUID(CLIENT): (2.4, "tracker")})
        self.assertEqual(measured.wifi_bands[UUID(CLIENT)], (2.4, "tracker"), "a measured band is kept")
        self.assertEqual(measured.estimated_wifi, {UUID(CLIENT): UPSTAIRS})

    def test_infrastructure_is_never_placed_by_a_listener(self):
        topology = house(CELLAR={"mac_addresses": [PHONE]})
        readings = self.place(topology, {PHONE: Heard("device_tracker.phone", UP_5, 5.0, 100.0)})
        self.assertEqual(readings.estimated_wifi, {})

    def test_the_row_names_the_listener_as_the_origin_and_the_access_point_what_it_hears(self):
        from custom_components.ha_network_center.coordinator import Runtime
        from custom_components.ha_network_center.topology import Topology

        with patch("custom_components.ha_network_center.storage.Store"):
            target = Runtime(MagicMock(), Topology([]), "synthetic-entry", None)
        topology = house()
        client = topology.nodes[UUID(CLIENT)]
        target._listener_wifi = {client.node_id}
        self.assertEqual(target._radio_payload(client, {client.node_id: UPSTAIRS})["estimated_wifi_source"], "listener")
        target._heard_radios = {UP_5: {"bssid": UP_5, "band_ghz": 5.0, "standard": "wifi6"}}
        payload = target._radio_payload(topology.nodes[UUID(UPSTAIRS)], {})
        self.assertEqual(payload["heard_radios"], [{"bssid": UP_5, "band_ghz": 5.0, "standard": "wifi6"}])
        self.assertNotIn("heard_radios", target._radio_payload(topology.nodes[UUID(CELLAR)], {}))


class SlotTests(TestCase):
    def test_declared_bssids_fill_the_slots_in_order(self):
        bssids = [f"02000000{n:04x}" for n in range(80)]
        values, overflow = slot_values(bssids, True)
        self.assertEqual([len(value.split()) for value in values], [19, 19, 19, 19])
        self.assertEqual(values[0].split()[0], "020000000000")
        self.assertEqual(overflow, 4)
        self.assertTrue(all(len(value) <= 255 for value in values))
        self.assertEqual(slot_values(bssids[:3], True), (["020000000000 020000000001 020000000002", "", "", ""], 0))
        self.assertEqual(slot_values(bssids, False), (["", "", "", ""], 0), "a source turned off empties every slot")
        self.assertEqual(declared_bssids(house()), ["5ee9317a4005", "5ee9317a4006", "5ee9317a5016"])

    def hass(self, values):
        hass = MagicMock()
        hass.states.get = lambda entity: State(entity, values[entity]) if entity in values else None
        tasks = []
        hass.async_create_task = lambda coroutine, eager_start=False: tasks.append(coroutine)
        hass.services.async_call = AsyncMock()
        return hass, tasks

    def test_only_a_slot_that_differs_is_written_and_not_again_at_once(self):
        index = ListenerIndex.read(registry(*slot_entries()))
        topology = house()
        wanted = slot_values(declared_bssids(topology), True)[0][0]
        hass, tasks = self.hass({"text.listener_bssids_1": "", "text.listener_bssids_2": "", "text.listener_bssids_3": "unavailable"})
        slots = ListenerSlots(hass)
        self.assertEqual(slots.reconcile(index, topology, True, 0.0), 1, "an equal slot, an offline one and a missing one wait")
        asyncio.run(tasks.pop())
        hass.services.async_call.assert_awaited_once_with("text", "set_value",
                                                          {"entity_id": "text.listener_bssids_1", "value": wanted}, blocking=True)
        self.assertEqual(slots.reconcile(index, topology, True, 10.0), 0, "the same value is not written again at once")
        self.assertEqual(slots.reconcile(index, topology, True, listeners.WRITE_RETRY_SECONDS), 1)
        asyncio.run(tasks.pop())
        hass.states.get = lambda entity: State(entity, wanted if entity.endswith("_1") else "")
        self.assertEqual(slots.reconcile(index, topology, True, 1000.0), 0, "a slot that holds its value is left alone")
        self.assertEqual(slots.reconcile(index, topology, False, 1001.0), 1, "turning the source off empties the slot")
        asyncio.run(tasks.pop())
        self.assertEqual(hass.services.async_call.await_args.args[2], {"entity_id": "text.listener_bssids_1", "value": ""})

    def test_stopping_cancels_the_writes_in_flight(self):
        index = ListenerIndex.read(registry(*slot_entries()))
        hass, _ = self.hass({"text.listener_bssids_1": "x"})
        task = MagicMock()
        hass.async_create_task = lambda coroutine, eager_start=False: (coroutine.close(), task)[1]
        slots = ListenerSlots(hass)
        self.assertEqual(slots.reconcile(index, house(), True, 0.0), 1)
        self.assertEqual(slots.reconcile(index, house(), True, 100.0), 0, "a slot being written waits for its write")
        slots.cancel()
        task.cancel.assert_called_once_with()
        self.assertEqual(slots.reconcile(index, house(), True, 100.0), 1, "a cancelled write is tried again")

    def test_a_failed_write_is_logged_once_by_its_type(self):
        index = ListenerIndex.read(registry(*slot_entries()))
        hass, tasks = self.hass({"text.listener_bssids_1": "x"})
        hass.services.async_call = AsyncMock(side_effect=RuntimeError("raw text with an address"))
        slots = ListenerSlots(hass)
        with self.assertLogs("custom_components.ha_network_center.listeners", "WARNING") as logs:
            slots.reconcile(index, house(), True, 0.0)
            asyncio.run(tasks.pop())
            slots.reconcile(index, house(), True, listeners.WRITE_RETRY_SECONDS)
            asyncio.run(tasks.pop())
        self.assertEqual(logs.output, ["WARNING:custom_components.ha_network_center.listeners:"
                                       "Listener slot write failed: error=RuntimeError; tried again later"])

    def test_the_network_sources_describe_each_listener(self):
        index = ListenerIndex.read(registry(entry("sensor.listener_status", "status")))
        hass = MagicMock()
        hass.states.get = lambda entity: State(entity, "listening", {"declared": 6, "clients": 4})
        devices = MagicMock()
        devices.async_get = lambda device_id: SimpleNamespace(name_by_user=None, name="Synthetic listener")
        self.assertEqual(listener_rows(hass, index, devices),
                         [{"name": "Synthetic listener", "state": "listening", "declared": 6, "clients": 4}])
        hass.states.get = lambda entity: State(entity, "unavailable")
        self.assertEqual(listener_rows(hass, index, devices), [{"name": "Synthetic listener", "state": "offline"}])
        self.assertEqual(LISTENER_SOURCE, "wifi_listener")
