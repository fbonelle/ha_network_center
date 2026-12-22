"""Wi-Fi listeners read through Home Assistant: recognition, placement, presence, inventory and slots."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import UTC, datetime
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
    declared_radio_count,
    heard_clients,
    heard_radios,
    is_listener_device,
    is_listener_tracker,
    listener_rows,
    listeners_to_check,
    listener_state,
    slot_values,
    supported_bands,
    tracker_is_current,
)
from custom_components.ha_network_center.link_quality import tracker_reading
from custom_components.ha_network_center.models import Node
from custom_components.ha_network_center.provider_settings import SourceStates
from custom_components.ha_network_center.refresh_readings import RefreshReadings
from custom_components.ha_network_center.source_reading import SourceReading
from custom_components.ha_network_center.sources import _tracker_kind, read_trackers

from custom_components.ha_network_center.coordinator import parse_nodes
from custom_components.ha_network_center.transfer import NODE

ROUTER, UPSTAIRS, CELLAR, CLIENT, OTHER = (str(UUID(int=n)) for n in range(1, 6))
UP_24, UP_5, CELLAR_24 = "5e:e9:31:7a:40:05", "5e:e9:31:7a:40:06", "5e:e9:31:7a:50:16"
UP_6, UP_LOOSE = "5e:e9:31:7a:40:07", "5e:e9:31:7a:40:08"
LISTENER = "020000000001"
SECOND = "020000000002"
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
    """The entity registry: its entities, read by entity and by unique identifier."""
    by_entity = {item.entity_id: item for item in entries}
    by_unique = {(item.platform, item.unique_id): item.entity_id for item in entries}
    return SimpleNamespace(entities=by_entity, async_get=by_entity.get,
                           async_get_entity_id=lambda domain, platform, unique_id: by_unique.get((platform, unique_id)))


def status(entity_id="sensor.listener_status", state="listening", **attributes):
    return State(entity_id, state, attributes)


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
            entry("sensor.listener_status", "status"),
            entry("sensor.second_status", "status", listener=SECOND),
            entry("device_tracker.phone", "client_020000000021"),
            entry("device_tracker.phone_other", "client_020000000021", listener=SECOND),
            entry("device_tracker.laptop", "client_020000000022"),
            entry("sensor.radio_5", "radio_5ee9317a4006"),
            entry("sensor.radio_5_second", "radio_5ee9317a4006", listener=SECOND),
            entry("sensor.radio_24", "radio_5ee9317a4005")))
        self.radios = {UP_5: UPSTAIRS, UP_24: UPSTAIRS}
        self.listening = {"sensor.listener_status": status(), "sensor.second_status": status("sensor.second_status")}

    def test_without_a_listener_nothing_is_heard(self):
        none = ListenerIndex.read(registry())
        self.assertEqual((heard_clients(none, Index(), self.radios), heard_radios(none, Index(), self.radios)), ({}, {}))
        self.assertEqual(declared_bssids(house()), ["5ee9317a4005", "5ee9317a4006", "5ee9317a5016"])

    def test_a_listener_that_is_not_listening_says_nothing_through_the_trackers_it_left(self):
        phone = {"device_tracker.phone": client_state("device_tracker.phone", PHONE, UP_5)}
        for state in ("error", "idle", "unavailable", "unknown"):
            with self.subTest(state=state):
                states = Index({**phone, "sensor.listener_status": status(state=state)})
                self.assertEqual(heard_clients(self.index, states, self.radios), {})
        self.assertEqual(heard_clients(self.index, Index(phone), self.radios), {}, "a listener without a status is offline")
        self.assertEqual([listener_state(found) for found in (None, status(state="unavailable"), status(state="error"), status())],
                         ["offline", "offline", "error", "listening"])

    def test_a_listener_that_hears_6_ghz_tells_the_band(self):
        index = ListenerIndex.read(registry(
            entry("sensor.listener_status", "status"), entry("device_tracker.phone", "client_020000000021"),
            entry("sensor.radio_6", "radio_5ee9317a4007")))
        states = Index({"sensor.listener_status": status(supported_bands=["5", "6"]),
                        "device_tracker.phone": client_state("device_tracker.phone", PHONE, UP_6, band="6"),
                        "sensor.radio_6": State("sensor.radio_6", "37", {"bssid": UP_6, "band": "6", "channel": 37,
                                                                           "channel_width": 320, "standard": "wifi7"})})
        radios = {UP_6: UPSTAIRS}
        self.assertEqual(heard_clients(index, states, radios)[PHONE].band_ghz, 6.0)
        self.assertEqual(heard_radios(index, states, radios),
                         {UP_6: {"bssid": UP_6, "band_ghz": 6.0, "channel": 37, "channel_width_mhz": 320, "standard": "wifi7"}})

    def test_one_listener_offline_silences_its_own_clients_only(self):
        states = Index({
            "sensor.listener_status": status(state="unavailable"), "sensor.second_status": status("sensor.second_status"),
            "device_tracker.phone": client_state("device_tracker.phone", PHONE, UP_5, seen=900),
            "device_tracker.phone_other": client_state("device_tracker.phone_other", PHONE, UP_24, band="2.4", seen=200)})
        self.assertEqual(heard_clients(self.index, states, self.radios)[PHONE].bssid, UP_24,
                         "the listener still listening places the client, whatever the offline one last said")

    def test_the_latest_frame_with_a_declared_bssid_places_a_present_client(self):
        states = Index({
            **self.listening,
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
            **self.listening,
            "sensor.radio_5": State("sensor.radio_5", "36", {"bssid": UP_5, "band": "5", "channel": 36,
                                                             "channel_width": 160, "standard": "wifi6"}),
            "sensor.radio_24": State("sensor.radio_24", "1", {"bssid": UP_24, "band": "2.4", "channel": 1,
                                                              "channel_width": 80, "standard": "wifi5"})})
        self.assertEqual(heard_radios(self.index, states, self.radios), {
            UP_5: {"bssid": UP_5, "band_ghz": 5.0, "channel": 36, "channel_width_mhz": 160, "standard": "wifi6"},
            UP_24: {"bssid": UP_24, "band_ghz": 2.4, "channel": 1}})
        states["sensor.radio_5"] = State("sensor.radio_5", "unavailable", {"bssid": UP_5, "band": "5"})
        self.assertNotIn(UP_5, heard_radios(self.index, states, self.radios))

    def test_between_two_listeners_the_one_that_reported_a_radio_last_tells_it(self):
        def radio(entity_id, channel, at):
            moment = datetime.fromtimestamp(at, UTC)
            return State(entity_id, str(channel), {"bssid": UP_5, "band": "5", "channel": channel},
                         last_changed=moment, last_reported=moment, last_updated=moment)

        # The radio moved from channel 36 to 100: the listener out of reach still holds the old one.
        for first, second in ((1000, 2000), (2000, 1000)):
            with self.subTest(first=first):
                states = Index({"sensor.radio_5": radio("sensor.radio_5", 36 if first < second else 100, first),
                                "sensor.radio_5_second": radio("sensor.radio_5_second", 100 if first < second else 36, second)})
                self.assertEqual(heard_radios(self.index, states, self.radios)[UP_5]["channel"], 100)


class PlacementTests(TestCase):
    def place(self, topology, heard, **values):
        readings = RefreshReadings(**{"network_routers": {}, "estimated_wifi": {}, "wifi": {}, "sources": None, **values})
        runtime = SimpleNamespace(topology=topology)
        for node in topology.nodes.values():
            if frames := [found for mac in node.mac_addresses if (found := heard.get(mac))]:
                SourceReading._place_heard(runtime, node, readings, max(frames, key=lambda item: item.at))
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
        listening = {"id": LISTENER, "name": "Synthetic listener", "state": "listening", "bands": [2.4, 5.0],
                     "declared": 6, "clients": 4}
        self.assertEqual(listener_rows(hass, index, devices), [listening])
        self.assertEqual(listener_rows(hass, index, devices, house()), [{**listening, "radios": 3}],
                         "with the topology, the declared radios it is given: three radios, one BSSID each")
        hass.states.get = lambda entity: State(entity, "listening", {"declared": 6, "clients": 4, "supported_bands": ["2.4"]})
        self.assertEqual(listener_rows(hass, index, devices, house())[0]["radios"], 2, "only the radios of its bands")
        left = datetime.fromtimestamp(1_000, UTC)
        hass.states.get = lambda entity: State(entity, "unavailable", last_changed=left)
        self.assertEqual(listener_rows(hass, index, devices, house()),
                         [{"id": LISTENER, "name": "Synthetic listener", "state": "offline", "since": left.isoformat()}],
                         "an offline listener says since when, and nothing of what it heard")
        hass.states.get = lambda entity: None
        self.assertEqual(listener_rows(hass, index, devices), [{"id": LISTENER, "name": "Synthetic listener", "state": "offline"}])
        self.assertEqual(LISTENER_SOURCE, "wifi_listener")

    def test_a_radio_counts_once_whatever_its_networks(self):
        topology = house(UPSTAIRS={"wifi_radios": [
            {"band_ghz": 5, "networks": [{"ssid": "home", "bssid": UP_5}, {"ssid": "guests", "bssid": UP_6}]},
            {"band_ghz": 2.4, "networks": [{"ssid": "home"}]},
            {"networks": [{"ssid": "loose", "bssid": UP_LOOSE}]}]})
        self.assertEqual(declared_radio_count(topology, {2.4, 5.0}), 3,
                         "a radio with two networks, the names without a band, and the cellar; a radio without a BSSID is not listened to")
        self.assertEqual(declared_radio_count(topology, {6.0}), 1, "the names without a band may be heard on any band")

    def test_a_listener_offline_or_whose_capture_stopped_is_to_check(self):
        index = ListenerIndex.read(registry(
            entry("sensor.listener_status", "status"), entry("sensor.second_status", "status", listener=SECOND),
            entry("sensor.third_status", "status", listener="020000000003")))
        states = {"sensor.listener_status": State("sensor.listener_status", "listening"),
                  "sensor.second_status": State("sensor.second_status", "error"),
                  "sensor.third_status": State("sensor.third_status", "unavailable")}
        hass = MagicMock()
        hass.states.get = states.get
        devices = MagicMock()
        devices.async_get = lambda device_id: SimpleNamespace(name_by_user="Renamed", name="Synthetic listener")
        self.assertEqual(listeners_to_check(hass, index, devices, True),
                         [{"name": "Renamed", "state": "error"}, {"name": "Renamed", "state": "offline"}])
        self.assertEqual(listeners_to_check(hass, index, devices, False), [], "nothing while the source is off")
        self.assertEqual(listeners_to_check(hass, ListenerIndex(), devices, True), [], "a listener is optional")


def at(moment):
    """The three times of a state written at ``moment`` (epoch seconds)."""
    found = datetime.fromtimestamp(moment, UTC)
    return {"last_changed": found, "last_reported": found, "last_updated": found}


class BandTests(TestCase):
    """Each listener receives the BSSIDs of the bands it supports."""

    def topology(self):
        return house(UPSTAIRS={"wifi_radios": [
            {"band_ghz": 2.4, "networks": [{"ssid": "home", "bssid": UP_24}]},
            {"band_ghz": 5, "networks": [{"ssid": "home", "bssid": UP_5}]},
            {"band_ghz": 6, "networks": [{"ssid": "home", "bssid": UP_6}]},
            {"networks": [{"ssid": "guests", "bssid": UP_LOOSE}]}]})

    def test_a_listener_says_its_bands_and_is_read_as_two_bands_when_it_does_not(self):
        self.assertEqual(supported_bands(status(supported_bands=["2.4"])), {2.4})
        self.assertEqual(supported_bands(status(supported_bands=["5", "2.4"])), {2.4, 5.0})
        self.assertEqual(supported_bands(status(supported_bands=["2.4", "5", "6"])), {2.4, 5.0, 6.0},
                         "a listener that hears 6 GHz says so")
        self.assertEqual(supported_bands(status(supported_bands=["6", 5, "wide"])), {6.0}, "what is no band is left out")
        for unsaid in (None, status(), status(supported_bands=[]), status(supported_bands="2.4"),
                       status(supported_bands=[5, "wide"])):
            with self.subTest(status=unsaid):
                self.assertEqual(supported_bands(unsaid), listeners.DEFAULT_BANDS)

    def test_a_bssid_goes_to_the_listeners_that_can_hear_its_band(self):
        topology = self.topology()
        self.assertEqual(declared_bssids(topology), ["5ee9317a4005", "5ee9317a4006", "5ee9317a4007", "5ee9317a4008", "5ee9317a5016"])
        self.assertEqual(declared_bssids(topology, {2.4}), ["5ee9317a4005", "5ee9317a4008", "5ee9317a5016"],
                         "a BSSID whose band is not declared goes to every listener")
        self.assertEqual(declared_bssids(topology, listeners.DEFAULT_BANDS),
                         ["5ee9317a4005", "5ee9317a4006", "5ee9317a4008", "5ee9317a5016"],
                         "a listener that does not name 6 GHz is not sent a 6 GHz BSSID")
        self.assertEqual(declared_bssids(topology, {2.4, 5.0, 6.0}), declared_bssids(topology),
                         "a listener that supports 6 GHz receives the 6 GHz radios too")
        self.assertEqual(declared_bssids(topology, {6.0}), ["5ee9317a4007", "5ee9317a4008"])

    def reconcile(self, topology, **statuses):
        index = ListenerIndex.read(registry(
            entry("text.first_1", "bssids_1"), entry("sensor.first_status", "status"),
            entry("text.second_1", "bssids_1", listener=SECOND), entry("sensor.second_status", "status", listener=SECOND)))
        states = {"text.first_1": State("text.first_1", ""), "text.second_1": State("text.second_1", ""), **statuses}
        hass, tasks = MagicMock(), []
        hass.states.get = states.get
        hass.async_create_task = lambda coroutine, eager_start=False: tasks.append(coroutine)
        hass.services.async_call = AsyncMock()
        slots = ListenerSlots(hass)
        started = slots.reconcile(index, topology, True, 0.0)
        for task in tasks:
            asyncio.run(task)
        return started, slots, {call.args[2]["entity_id"]: call.args[2]["value"]
                                for call in hass.services.async_call.await_args_list}

    def test_each_listener_receives_the_bssids_of_its_own_bands(self):
        started, _, written = self.reconcile(
            self.topology(), **{"sensor.first_status": status("sensor.first_status", supported_bands=["2.4"]),
                                "sensor.second_status": status("sensor.second_status")})
        self.assertEqual(started, 2)
        self.assertEqual(written, {"text.first_1": "5ee9317a4005 5ee9317a4008 5ee9317a5016",
                                   "text.second_1": "5ee9317a4005 5ee9317a4006 5ee9317a4008 5ee9317a5016"})
        _, _, wide = self.reconcile(
            self.topology(), **{"sensor.first_status": status("sensor.first_status", supported_bands=["2.4", "5", "6"]),
                                "sensor.second_status": status("sensor.second_status", supported_bands=["6"])})
        self.assertEqual(wide, {"text.first_1": "5ee9317a4005 5ee9317a4006 5ee9317a4007 5ee9317a4008 5ee9317a5016",
                                "text.second_1": "5ee9317a4007 5ee9317a4008"},
                         "the 6 GHz radios go to the listeners that support 6 GHz")

    def test_what_does_not_fit_is_counted_for_the_listener_that_lacks_room(self):
        def networks(prefix):
            return [{"ssid": f"net{n}", "bssid": f"5e:e9:31:{prefix}:{n // 256:02x}:{n % 256:02x}"} for n in range(16)]

        # 48 BSSIDs on 2.4 GHz and 48 on 5 GHz: one listener of both bands lacks 20 places.
        crowded = house(UPSTAIRS={"wifi_radios": [
            *({"band_ghz": 2.4, "networks": networks(f"a{n}")} for n in range(3)),
            *({"band_ghz": 5, "networks": networks(f"b{n}")} for n in range(3))]})
        with self.assertLogs("custom_components.ha_network_center.listeners", "WARNING") as logs:
            _, slots, _ = self.reconcile(crowded, **{
                "sensor.first_status": status("sensor.first_status", supported_bands=["2.4"]),
                "sensor.second_status": status("sensor.second_status")})
        self.assertEqual(slots.overflow, 21, "the 2.4 GHz listener has room; the other lacks room for 97 BSSIDs")
        self.assertEqual(len(logs.output), 1)
        self.assertIn("left_out=21", logs.output[0])


class PresenceTests(TestCase):
    """A listener publishes on change: its tracker holds while it listens, and only then."""

    def read(self, now=1000.0, tracker="home", reported=10.0, listener="listening", disabled=(), nmap=None):
        found = registry(
            entry("device_tracker.heard", "client_020000000021"), entry("sensor.listener_status", "status"),
            SimpleNamespace(entity_id="device_tracker.nmap", unique_id="scan", platform="nmap_tracker", disabled_by=None,
                            device_id="scan-device"))
        states = {"device_tracker.heard": State("device_tracker.heard", tracker, {"source_type": "router"}, **at(reported)),
                  "sensor.listener_status": status(state=listener)}
        if nmap:
            states["device_tracker.nmap"] = State("device_tracker.nmap", nmap[0], {"source_type": "router"}, **at(nmap[1]))
        node = Node(UUID(CLIENT), "Tablet", network_max_age=300)
        return read_trackers(node, SimpleNamespace(get=states.get, disabled=set(disabled)), found, now,
                             ("device_tracker.heard", "device_tracker.nmap"))

    def test_a_client_heard_stays_present_while_its_listener_listens_whatever_the_age(self):
        observation, listed = self.read()
        self.assertTrue(observation.reachable, "the listener said so once, 990 seconds ago, and still listens")
        self.assertEqual((observation.observed_at, observation.expires_at), (1000.0, 1300.0), "the statement holds now")
        self.assertEqual(listed[0], {"entity_id": "device_tracker.heard", "kind": "scan", "quality": "observed", "current": True,
                                     "at": 10.0, "home": True, "decides": True})

    def test_a_listener_that_stopped_listening_leaves_the_usual_age(self):
        for state in ("error", "idle", "unavailable"):
            with self.subTest(listener=state):
                observation, listed = self.read(listener=state)
                self.assertIsNone(observation)
                self.assertEqual(listed[0]["quality"], "stale")
        self.assertTrue(self.read(listener="error", reported=900.0)[0].reachable, "a recent report still counts by its age")

    def test_a_client_no_longer_heard_is_read_like_any_tracker(self):
        observation, listed = self.read(tracker="not_home", reported=900.0)
        self.assertFalse(observation.reachable)
        self.assertNotIn("current", listed[0])
        self.assertEqual(observation.observed_at, 900.0)
        self.assertIsNone(self.read(tracker="not_home")[0], "an old absence says nothing")

    def test_a_current_listener_tracker_is_the_most_recent_scan(self):
        observation, listed = self.read(nmap=("not_home", 990.0))
        self.assertTrue(observation.reachable, "heard now, against a scan that missed the client ten seconds ago")
        self.assertEqual([item.get("decides") for item in listed], [True, None])
        away, _ = self.read(tracker="not_home", reported=900.0, nmap=("home", 990.0))
        self.assertTrue(away.reachable, "an absence is an event: the scan that saw the client since decides")

    def test_the_other_trackers_keep_their_reading_age(self):
        _, listed = self.read(nmap=("home", 10.0))
        self.assertEqual(listed[1]["quality"], "stale", "only a listener's tracker holds beyond the reading age")
        scan = SimpleNamespace(unique_id="scan", platform="nmap_tracker")
        self.assertFalse(tracker_is_current(scan, State("device_tracker.nmap", "home"), None, None))

    def test_the_source_turned_off_is_read_nowhere_at_once(self):
        observation, listed = self.read(disabled={LISTENER_SOURCE})
        self.assertIsNone(observation)
        self.assertEqual(listed[0]["quality"], "disabled")
        found = registry(entry("device_tracker.heard", "client_020000000021"), entry("sensor.listener_status", "status"),
                         SimpleNamespace(entity_id="sensor.other", unique_id="other", platform="mqtt", disabled_by=None,
                                         device_id=None))
        hass = MagicMock()
        hass.states.get = lambda entity: State(entity, "home")
        with patch("custom_components.ha_network_center.provider_settings.er.async_get", return_value=found):
            off, on = SourceStates(hass, {LISTENER_SOURCE}), SourceStates(hass, set())
            self.assertIsNone(off.get("device_tracker.heard"))
            self.assertIsNone(off.get("sensor.listener_status"))
            self.assertIsNotNone(off.get("sensor.other"), "the other MQTT entities are still read")
            self.assertIsNotNone(on.get("device_tracker.heard"))

    def test_a_listener_tracker_is_never_adopted_with_a_record(self):
        from custom_components.ha_network_center import network_inventory

        found = registry(entry("device_tracker.heard", "client_020000000021"),
                         SimpleNamespace(entity_id="device_tracker.listed", unique_id="listed", platform="synthetic_router",
                                         disabled_by=None, device_id="tablet-device"))
        hass = MagicMock()
        hass.states.get = lambda entity: State(entity, "home", {"source_type": "router"})
        config = SimpleNamespace(options={}, data={"nodes": []})

        def adopted(*trackers):
            record = {"state_entity": "binary_sensor.tablet"}
            item = {"device": "tablet-device", "trackers": list(trackers), "macs": [], "conflict": False,
                    "ip_conflict": False, "ips": []}
            with patch.object(network_inventory.er, "async_get", return_value=found), \
                    patch.object(network_inventory, "adopt_router_tracker"):
                network_inventory._fill_from_evidence(hass, config, item, record)
            return record.get("inventory_tracker")

        self.assertIsNone(adopted("device_tracker.heard"), "the tracker belongs to the listener, not to the client's device")
        self.assertEqual(adopted("device_tracker.heard", "device_tracker.listed"), "device_tracker.listed",
                         "the router's tracker is adopted beside it")

    def test_the_signal_at_the_listener_is_never_link_quality(self):
        heard = State("device_tracker.heard", "home", {"source_type": "router", "listener_rssi": -47, "band": "5"})
        self.assertNotIn("signal_dbm", tracker_reading(heard, "mqtt", 1000.0, 300))


class RefreshWiringTests(TestCase):
    """One refresh reads the listeners, or nothing: without a listener, and with their source off."""

    def read(self, found, states, disabled=()):
        topology = house(CLIENT={"mac_addresses": [PHONE], "assigned_router_id": None})
        steps = ("_read_wan", "_place_node", "_read_node", "_set_aside_bridged_wired", "_deduce_from_networks",
                 "_read_ports", "_remember_radios", "_detect_links")
        target = SimpleNamespace(
            topology=topology, source_states=SimpleNamespace(get=states.get, disabled=set(disabled)), ssid_history={},
            hass=MagicMock(), listener_cache=ListenerCache(), observer_id=None, **{step: MagicMock() for step in steps})
        target._place_heard = lambda node, readings, latest: SourceReading._place_heard(target, node, readings, latest)
        with patch("custom_components.ha_network_center.source_reading.wifi_report", return_value=defaultdict(dict)), \
                patch("custom_components.ha_network_center.source_reading.dr"):
            return SourceReading._read_sources(target, found, 1000.0, False)

    def heard(self):
        found = registry(entry("sensor.listener_status", "status"), entry("device_tracker.phone", "client_020000000021"),
                         entry("sensor.radio_5", "radio_5ee9317a4006"))
        states = {"sensor.listener_status": status(), "device_tracker.phone": client_state("device_tracker.phone", PHONE, UP_5),
                  "sensor.radio_5": State("sensor.radio_5", "48", {"bssid": UP_5, "band": "5", "channel": 48})}
        return found, states

    def test_a_refresh_places_the_client_a_listener_hears(self):
        readings = self.read(*self.heard())
        self.assertEqual(readings.estimated_wifi, {UUID(CLIENT): UPSTAIRS})
        self.assertEqual(readings.listener_wifi, {UUID(CLIENT)})
        self.assertEqual(readings.heard_bssids, {UUID(CLIENT): UP_5})
        self.assertEqual(readings.heard_radios, {UP_5: {"bssid": UP_5, "band_ghz": 5.0, "channel": 48}})

    def test_a_refresh_reads_nothing_with_the_source_off_or_without_a_listener(self):
        found, states = self.heard()
        for readings in (self.read(found, states, disabled={LISTENER_SOURCE}), self.read(registry(), {})):
            self.assertEqual((readings.estimated_wifi, readings.listener_wifi, readings.heard_bssids, readings.heard_radios),
                             ({}, set(), {}, {}))
