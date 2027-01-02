"""Wi-Fi listeners read through Home Assistant: recognition, placement, presence, inventory and slots."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import UTC, datetime
from functools import partial
from ipaddress import ip_network
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from homeassistant.core import State
from homeassistant.helpers import device_registry as dr
import probatio as vol

from custom_components.ha_network_center.agents.places import Place
from custom_components.ha_network_center.sources import listeners
from custom_components.ha_network_center.sources.listeners import (
    ListenerClearing,
    LISTENER_SOURCE,
    Heard,
    ListenerCache,
    ListenerIndex,
    ListenerSlots,
    chosen_radios,
    client_capabilities,
    declared_bssids,
    declared_radio_count,
    follow_state,
    follow_value,
    given_bssids,
    followed_radio,
    heard_clients,
    heard_radios,
    last_heard,
    is_listener_device,
    is_listener_tracker,
    listener_name,
    listener_rows,
    listeners_to_check,
    listener_state,
    reception,
    slot_values,
    supported_bands,
    told_radio,
    tracker_is_current,
)
from custom_components.ha_network_center.sources.link_quality import tracker_reading
from custom_components.ha_network_center.model.models import Node
from custom_components.ha_network_center.sources.network_sources import NetworkSources
from custom_components.ha_network_center.runtime.named_access_points import NamedAccessPoints
from custom_components.ha_network_center.runtime.node_rows import NodeRows
from custom_components.ha_network_center.sources.provider_settings import SourceStates
from custom_components.ha_network_center.sources.withdrawn import Withdrawal, Withdrawn
from custom_components.ha_network_center.model.refresh_readings import RefreshReadings
from custom_components.ha_network_center.model.thresholds import DEFAULTS as THRESHOLD_DEFAULTS, LAST_RADIO_DAYS
from custom_components.ha_network_center.runtime.source_reading import SourceReading
from custom_components.ha_network_center.sources.presence import _tracker_kind, read_trackers

from custom_components.ha_network_center.model.topology import parse_nodes
from custom_components.ha_network_center.model.document import NODE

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


def clients_of(index):
    """The client trackers of every listener."""
    return [entity for listener in index.listeners.values() for entity in listener.clients]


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
        self.assertEqual(clients_of(index), ["device_tracker.phone"])
        self.assertEqual(ListenerIndex.read(SimpleNamespace()).listeners, {}, "a registry without entities lists none")

    def test_a_listener_tracker_ranks_as_a_scan_and_a_listener_device_is_not_a_client(self):
        tracker = entry("device_tracker.phone", "client_020000000021")
        self.assertTrue(is_listener_tracker(tracker))
        self.assertFalse(is_listener_tracker(entry("sensor.listener_status", "status")))
        self.assertEqual(_tracker_kind(tracker, client_state("device_tracker.phone", PHONE, UP_5)), "scan")
        for capabilities, kind in (({"tracking_type": "position"}, "gps"), ({"tracking_type": "connection"}, "router"), (None, "router")):
            silent = SimpleNamespace(entity_id="device_tracker.car", unique_id="car", platform="synthetic", capabilities=capabilities)
            self.assertEqual(_tracker_kind(silent, None), kind, "a tracker that says nothing yet is read by what the registry keeps of it")
        # MQTT writes every tracker as a position, whatever it follows: only what it says tells one.
        written = SimpleNamespace(entity_id="device_tracker.client", unique_id="client", platform="mqtt", capabilities={"tracking_type": "position"})
        for state, kind in ((None, "router"), (State("device_tracker.client", "unavailable"), "router"),
                            (State("device_tracker.client", "home", {"source_type": "router"}), "router"),
                            (State("device_tracker.client", "home", {"source_type": "gps"}), "gps")):
            with self.subTest(state=state and state.state):
                self.assertEqual(_tracker_kind(written, state), kind)
        self.assertTrue(is_listener_device(SimpleNamespace(manufacturer="Network Center", model="Wi-Fi listener (Docker)")))
        self.assertTrue(is_listener_device(SimpleNamespace(manufacturer="Network Center", model="Wi-Fi listener (ESPHome)")))
        self.assertFalse(is_listener_device(SimpleNamespace(manufacturer="Network Center", model=None)))
        self.assertFalse(is_listener_device(SimpleNamespace(manufacturer="Other", model="Wi-Fi listener (Docker)")))
        child = MagicMock(spec=dr.ChildDeviceEntry)
        self.assertFalse(is_listener_device(child), "a child device has no manufacturer to read")

    def test_the_index_is_read_again_only_after_its_delay(self):
        cache = ListenerCache()
        first = registry(entry("device_tracker.phone", "client_020000000021"))
        self.assertEqual(clients_of(cache.get(first, now=0)), ["device_tracker.phone"])
        self.assertEqual(clients_of(cache.get(registry(), now=listeners.INDEX_SECONDS - 1)), ["device_tracker.phone"])
        self.assertEqual(clients_of(cache.get(registry(), now=listeners.INDEX_SECONDS)), [])
        self.assertEqual(clients_of(cache.get(first, now=2 * listeners.INDEX_SECONDS)), ["device_tracker.phone"],
                         "a listener that appears is read at the next delay")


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
        # A Wi-Fi 6 radio on 6 GHz is announced as Wi-Fi 6E, the name the declarations give it on
        # that band; "wifi6" there is no value a declaration accepts and is left out.
        for announced, kept in (("wifi6e", "wifi6e"), ("wifi6", None)):
            with self.subTest(standard=announced):
                states = Index({"sensor.listener_status": status(supported_bands=["5", "6"]),
                                "sensor.radio_6": State("sensor.radio_6", "37", {"bssid": UP_6, "band": "6", "channel": 37,
                                                                                   "channel_width": 160, "standard": announced})})
                self.assertEqual(heard_radios(index, states, radios)[UP_6].get("standard"), kept)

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
        since = self.listening["sensor.second_status"].last_changed.timestamp()
        self.assertEqual(heard, {PHONE: Heard("device_tracker.phone_other", UP_24, 2.4, 200.0, 200.0, since, "020000000002")},
                         "the most recent frame wins and an undeclared BSSID places nothing")
        states["device_tracker.phone_other"] = client_state("device_tracker.phone_other", PHONE, UP_24, state="not_home")
        self.assertEqual(heard_clients(self.index, states, self.radios)[PHONE].bssid, UP_5, "an absent tracker says nothing")
        states["device_tracker.phone"] = State("device_tracker.phone", "home", {"mac": "not a mac", "bssid": UP_5})
        self.assertEqual(heard_clients(self.index, states, self.radios), {})

    def test_a_client_no_listener_hears_now_keeps_the_radio_and_the_time_of_its_last_frame(self):
        states = Index({
            **self.listening,
            "device_tracker.phone": client_state("device_tracker.phone", PHONE, UP_5, state="not_home", seen=100),
            "device_tracker.phone_other": client_state("device_tracker.phone_other", PHONE, UP_24, state="not_home", band="2.4", seen=200),
            "device_tracker.laptop": client_state("device_tracker.laptop", LAPTOP, "5e:e9:31:7a:40:99", state="not_home")})
        self.assertEqual(last_heard(self.index, states, self.radios, 1000.0), {PHONE: Heard("device_tracker.phone_other", UP_24, 2.4, 200.0)},
                         "the latest of two listeners, and nothing of a BSSID nobody declares")
        states["device_tracker.phone"] = client_state("device_tracker.phone", PHONE, UP_5, seen=900)
        self.assertEqual(last_heard(self.index, states, self.radios, 1000.0)[PHONE].at, 200.0, "what a listener hears now is not past")
        # A capture that stopped, or an idle listener: what it wrote before stays a fact of the past.
        for state in ("error", "idle"):
            with self.subTest(state=state):
                stopped = Index({**states, "sensor.listener_status": status(state=state)})
                self.assertEqual(last_heard(self.index, stopped, self.radios, 1000.0)[PHONE], Heard("device_tracker.phone", UP_5, 5.0, 900.0))
        # Without the time of the last frame, or with one that cannot be one, nothing is said; a clock ahead is brought back to now.
        for seen, expected in ((None, None), (float("nan"), None), (True, None), ("100", None), (1000.0 + 2 * 86400, None), (1500.0, 1000.0)):
            with self.subTest(seen=seen):
                alone = Index({**self.listening, "device_tracker.phone": client_state("device_tracker.phone", PHONE, UP_5, state="not_home", seen=seen)})
                self.assertEqual([found.at for found in last_heard(self.index, alone, self.radios, 1000.0).values()], [] if expected is None else [expected])
        for state in ("unavailable", "unknown"):
            gone = Index({**self.listening, "device_tracker.phone": client_state("device_tracker.phone", PHONE, UP_5, state=state)})
            self.assertEqual(last_heard(self.index, gone, self.radios, 1000.0), {}, state)

    def test_what_a_client_said_it_can_do_is_read_from_every_listener(self):
        def tracker(entity_id, state, capabilities, mac=PHONE):
            return State(entity_id, state, {"mac": mac, "bssid": UP_5, "band": "5", "capabilities": capabilities})

        states = Index({
            "device_tracker.phone": tracker("device_tracker.phone", "not_home", {"standard": "wifi4", "bands": ["2.4"], "heard_ts": 1000}),
            "device_tracker.phone_other": tracker("device_tracker.phone_other", "home", {"standard": "wifi6", "bands": ["5", "60"], "heard_ts": 3000}),
            "device_tracker.laptop": tracker("device_tracker.laptop", "home", {"standard": None, "bands": ["5"], "heard_ts": 2000}, LAPTOP)})
        self.assertEqual(client_capabilities(self.index, states), {
            PHONE: {"standard": "wifi6", "bands": [2.4, 5.0], "at": 3000.0},
            LAPTOP: {"bands": [5.0], "at": 2000.0}},
            "the newest generation and every band any listener heard, whether the client is heard now or not")
        # A listener that is offline leaves unavailable trackers: they say nothing; nor does what cannot be read.
        states["device_tracker.phone_other"] = State("device_tracker.phone_other", "unavailable", {"mac": PHONE})
        self.assertEqual(client_capabilities(self.index, states)[PHONE], {"standard": "wifi4", "bands": [2.4], "at": 1000.0})
        for damaged in (None, "wifi6", {"standard": "wifi9", "bands": "5", "heard_ts": 1}, {"standard": "wifi6", "bands": []},
                        {"standard": None, "bands": [], "heard_ts": 5}):
            states["device_tracker.phone"] = tracker("device_tracker.phone", "home", damaged)
            self.assertNotIn(PHONE, client_capabilities(self.index, states), damaged)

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

    def test_a_listener_that_comes_back_with_old_facts_does_not_outrank_a_newer_observation(self):
        def radio(entity_id, channel, reported, **attributes):
            moment = datetime.fromtimestamp(reported, UTC)
            return State(entity_id, str(channel), {"bssid": UP_5, "band": "5", "channel": channel, **attributes},
                         last_changed=moment, last_reported=moment, last_updated=moment)

        # The first listener last heard the radio at 1000, on channel 36, then followed another one.
        # The second heard it move to channel 100 at 2000. The first reconnects at 3000 and publishes
        # again what it knew: its report is the newest, its observation the oldest.
        states = Index({"sensor.radio_5": radio("sensor.radio_5", 36, 3000, last_beacon_ts=1000),
                        "sensor.radio_5_second": radio("sensor.radio_5_second", 100, 2000, last_beacon_ts=2000)})
        self.assertEqual(heard_radios(self.index, states, self.radios)[UP_5]["channel"], 100)
        # A listener that does not say when it heard the radio is dated by its report.
        states["sensor.radio_5"] = radio("sensor.radio_5", 36, 3000)
        self.assertEqual(heard_radios(self.index, states, self.radios)[UP_5]["channel"], 36)
        # A time that cannot be one (not finite, out of reach, later than the report) is no time.
        for wrong in (float("nan"), 1e20, -5, True, "2000", 3000 + 2 * 86400):
            with self.subTest(wrong=wrong):
                states["sensor.radio_5"] = radio("sensor.radio_5", 36, 1500, last_beacon_ts=wrong)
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
        self.assertEqual(declared.wifi_bands, {}, "heard with another access point than the declared one: nothing is said")
        same = self.place(house(CLIENT={"mac_addresses": [PHONE], "parent_id": UPSTAIRS, "assigned_router_id": None}), heard)
        self.assertEqual((same.estimated_wifi, same.listener_wifi, same.wifi_bands), ({}, set(), {UUID(CLIENT): (5.0, "listener")}),
                         "declared under the access point it is heard with: nothing is placed, and the band of the frame is read")
        observed = self.place(topology, heard, observed_wifi={UUID(CLIENT): UPSTAIRS})
        self.assertEqual((observed.estimated_wifi, observed.wifi_bands), ({}, {UUID(CLIENT): (5.0, "listener")}),
                         "named by a source under that access point: the band is read too")
        wired = self.place(house(CLIENT={"mac_addresses": [PHONE], "link": "wired"}), heard)
        self.assertEqual(wired.estimated_wifi, {}, "a declared cable is not placed under an access point")
        measured = self.place(topology, heard, wifi_bands={UUID(CLIENT): (2.4, "tracker")})
        self.assertEqual(measured.wifi_bands[UUID(CLIENT)], (2.4, "tracker"), "a measured band is kept")
        self.assertEqual(measured.estimated_wifi, {UUID(CLIENT): UPSTAIRS})

    def test_a_network_that_only_the_address_suggests_gives_way_to_the_listener(self):
        heard = {PHONE: Heard("device_tracker.phone", UP_5, 5.0, 100.0)}
        topology = house(CLIENT={"mac_addresses": [PHONE], "assigned_router_id": None})
        client = UUID(CLIENT)
        # Its last known address lies in the other router's LAN: an estimate, and nothing more.
        estimated = self.place(topology, heard, network_routers={client: OTHER}, estimated_networks={client})
        self.assertEqual(estimated.estimated_wifi, {client: UPSTAIRS}, "heard now under an access point of this router")
        self.assertEqual(estimated.network_routers, {client: ROUTER}, "its network follows the access point it is heard with")
        self.assertEqual((estimated.listener_wifi, estimated.estimated_networks), ({client}, set()))
        # The same client, reported by the other router: an observation, which the listener leaves alone.
        reported = self.place(topology, heard, network_routers={client: OTHER})
        self.assertEqual((reported.estimated_wifi, reported.network_routers, reported.listener_wifi), ({}, {client: OTHER}, set()))
        # An estimate that names the router of the access point is simply confirmed.
        same = self.place(topology, heard, network_routers={client: ROUTER}, estimated_networks={client})
        self.assertEqual((same.estimated_wifi, same.network_routers), ({client: UPSTAIRS}, {client: ROUTER}))
        # A declared network is never an estimate, whatever the set says.
        declared = self.place(house(CLIENT={"mac_addresses": [PHONE], "assigned_router_id": OTHER}), heard,
                              network_routers={client: OTHER}, estimated_networks={client})
        self.assertEqual(declared.estimated_wifi, {})

    def test_infrastructure_is_never_placed_by_a_listener(self):
        topology = house(CELLAR={"mac_addresses": [PHONE]})
        readings = self.place(topology, {PHONE: Heard("device_tracker.phone", UP_5, 5.0, 100.0)})
        self.assertEqual(readings.estimated_wifi, {})

    def test_the_row_names_the_listener_as_the_origin_and_the_access_point_what_it_hears(self):
        from custom_components.ha_network_center.runtime.coordinator import Runtime
        from custom_components.ha_network_center.model.topology import Topology

        with patch("custom_components.ha_network_center.storage.incident_journal.Store"):
            target = Runtime(MagicMock(), Topology([]), "synthetic-entry", None)
        topology = target.topology = house()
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

    def crowded(self):
        """A house that declares 82 BSSIDs a listener hears: 80 on the cellar's five 5 GHz radios, which sort first."""
        many = [{"band_ghz": 5, "networks": [{"ssid": f"n{n}", "bssid": f"02:00:00:00:{radio:02x}:{n:02x}"} for n in range(16)]}
                for radio in range(1, 6)]
        return house(CELLAR={"wifi_radios": many})

    def test_the_followed_radio_is_always_among_the_bssids_a_listener_is_given(self):
        topology = self.crowded()
        last = UP_5.replace(":", "")
        declared = declared_bssids(topology, {2.4, 5.0})
        self.assertEqual((len(declared), declared[-1]), (82, last), "the radio to follow sorts after the 76 the slots carry")
        without, left_out = given_bssids(topology, {2.4, 5.0})
        self.assertEqual((without, left_out), (declared[:76], 6), "without a radio to follow: the first 76, as before")
        follow = follow_value(topology, UP_5, {2.4, 5.0}, True)
        given, left_out = given_bssids(topology, {2.4, 5.0}, follow)
        self.assertEqual((len(given), left_out, given == sorted(given)), (76, 6, True), "still 76, sorted")
        self.assertIn(last, given, "the BSSID of the followed radio takes its place first")
        self.assertEqual(given[:75], declared[:75], "the others fill what is left, in their order")
        self.assertEqual(given_bssids(house(), {2.4, 5.0}, UP_5.replace(":", "")), (declared_bssids(house(), {2.4, 5.0}), 0),
                         "a house that fits in the slots is given everything, whatever it follows")
        self.assertEqual(given_bssids(topology, {2.4, 5.0}, "020000000099")[0], declared[:76], "a value that is not declared takes no place")

    def test_a_listener_is_written_the_radio_it_follows_with_its_slots(self):
        topology = self.crowded()
        index = ListenerIndex.read(registry(*slot_entries(), entry("text.listener_follow", "follow"), entry("sensor.listener_status", "status")))
        hass, tasks = self.hass({**{f"text.listener_bssids_{n}": "" for n in range(1, 5)}, "text.listener_follow": ""})
        slots = ListenerSlots(hass)
        with self.assertLogs("custom_components.ha_network_center.sources.listeners", "WARNING") as logs:
            self.assertEqual(slots.reconcile(index, topology, True, 0.0, {LISTENER: UP_5}), 5)
        self.assertIn("left_out=6", logs.output[0])
        for task in tasks:
            asyncio.run(task)
        sent = {call.args[2]["topic"].split("/", 3)[3]: call.args[2]["payload"] for call in hass.services.async_call.await_args_list}
        declared = {address for n in range(1, 5) for address in sent[f"bssids/{n}/set"].split()}
        followed = set(sent["follow/set"].split())
        # A listener follows what it was told to follow among what it was given as declared.
        self.assertEqual((len(declared), followed, followed & declared), (76, {UP_5.replace(":", "")}, followed))

    def test_only_a_slot_that_differs_is_written_and_not_again_at_once(self):
        index = ListenerIndex.read(registry(*slot_entries()))
        topology = house()
        wanted = slot_values(declared_bssids(topology), True)[0][0]
        hass, tasks = self.hass({"text.listener_bssids_1": "", "text.listener_bssids_2": "", "text.listener_bssids_3": "unavailable"})
        slots = ListenerSlots(hass)
        self.assertEqual(slots.reconcile(index, topology, True, 0.0), 1, "an equal slot, an offline one and a missing one wait")
        asyncio.run(tasks.pop())
        # The value goes to the topic the contract derives from the listener's identifier, never
        # through the entity, whose discovery message could name any topic.
        hass.services.async_call.assert_awaited_once_with(
            "mqtt", "publish", {"topic": f"ha_network_center/listener/{LISTENER}/bssids/1/set", "payload": wanted,
                                "qos": 1, "retain": False}, blocking=True)
        self.assertEqual(slots.reconcile(index, topology, True, 10.0), 0, "the same value is not written again at once")
        self.assertEqual(slots.reconcile(index, topology, True, listeners.WRITE_RETRY_SECONDS), 1)
        asyncio.run(tasks.pop())
        hass.states.get = lambda entity: State(entity, wanted if entity.endswith("_1") else "")
        self.assertEqual(slots.reconcile(index, topology, True, 1000.0), 0, "a slot that holds its value is left alone")
        self.assertEqual(slots.reconcile(index, topology, False, 1001.0), 1, "turning the source off empties the slot")
        asyncio.run(tasks.pop())
        self.assertEqual(hass.services.async_call.await_args.args[2],
                         {"topic": f"ha_network_center/listener/{LISTENER}/bssids/1/set", "payload": "", "qos": 1, "retain": False})

    def test_a_cancelled_write_that_ends_late_leaves_its_replacement_known(self):
        # A pause with the source off cancels the write in flight and starts a clearing at once:
        # the cancelled write only ends afterwards, when the clearing already stands for its entity.
        index = ListenerIndex.read(registry(*slot_entries()))
        topology = house()
        hass, coroutines = self.hass({"text.listener_bssids_1": ""})
        started = []

        def create_task(coroutine, eager_start=False):
            coroutines.append(coroutine)
            started.append(MagicMock())
            return started[-1]

        hass.async_create_task = create_task
        slots = ListenerSlots(hass)
        self.assertEqual(slots.reconcile(index, topology, True, 0.0), 1)
        slots.cancel()
        started[0].cancel.assert_called_once()
        hass.states.get = lambda entity: State(entity, "020000000041") if entity == "text.listener_bssids_1" else None
        self.assertEqual(slots.reconcile(index, topology, False, 1.0), 1, "the clearing that replaces it")
        hass.services.async_call = AsyncMock(side_effect=asyncio.CancelledError)
        with self.assertRaises(asyncio.CancelledError):
            asyncio.run(coroutines[0])
        self.assertEqual(slots.reconcile(index, topology, False, 2.0), 0, "the clearing is still in flight, and known")
        slots.cancel()
        started[1].cancel.assert_called_once()
        coroutines[1].close()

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
        with self.assertLogs("custom_components.ha_network_center.sources.listeners", "WARNING") as logs:
            slots.reconcile(index, house(), True, 0.0)
            asyncio.run(tasks.pop())
            slots.reconcile(index, house(), True, listeners.WRITE_RETRY_SECONDS)
            asyncio.run(tasks.pop())
        self.assertEqual(logs.output, ["WARNING:custom_components.ha_network_center.sources.listeners:"
                                       "Listener slot write failed: error=RuntimeError; tried again later"])

    def test_the_network_sources_describe_each_listener(self):
        index = ListenerIndex.read(registry(
            entry("sensor.listener_status", "status"), entry("sensor.listener_clients", "clients"),
            entry("sensor.listener_frames", "frames"), entry("sensor.listener_dropped", "dropped")))
        measures = {"sensor.listener_clients": "4", "sensor.listener_frames": "unknown", "sensor.listener_dropped": "unavailable"}
        hass = MagicMock()
        hass.states.get = lambda entity: State(entity, measures[entity]) if entity in measures else State(entity, "listening", {"declared": 6})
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

    def test_a_listener_says_what_it_measures_of_itself(self):
        index = ListenerIndex.read(registry(
            entry("sensor.listener_status", "status"), entry("sensor.listener_clients", "clients"),
            entry("sensor.listener_frames", "frames"), entry("sensor.listener_dropped", "dropped")))
        self.assertEqual(index.listeners[LISTENER].health, {"clients": "sensor.listener_clients", "frames": "sensor.listener_frames",
                                                           "dropped": "sensor.listener_dropped"})
        self.assertEqual(index.listeners[LISTENER].radios, [], "a measure of the listener is no radio")
        measures = {"sensor.listener_clients": "7", "sensor.listener_frames": "1240", "sensor.listener_dropped": "0"}
        hass = MagicMock()
        hass.states.get = lambda entity: State(entity, measures[entity]) if entity in measures else State(entity, "listening", {"declared": 6})
        devices = MagicMock()
        devices.async_get = lambda device_id: SimpleNamespace(name_by_user=None, name="Synthetic listener")
        row = listener_rows(hass, index, devices)[0]
        self.assertEqual((row["clients"], row["frames_per_minute"], row["dropped_per_minute"]), (7, 1240, 0))
        measures["sensor.listener_frames"] = "-3"
        self.assertNotIn("frames_per_minute", listener_rows(hass, index, devices)[0], "a count is never negative")

    def test_a_listener_says_how_well_it_hears_each_radio(self):
        topology = house(ROUTER={"wifi_radios": [
            {"band_ghz": 5, "networks": [{"ssid": "home", "bssid": "5e:e9:31:7a:10:05"}, {"ssid": "guests", "bssid": "5e:e9:31:7a:10:15"}]},
            {"band_ghz": 5, "networks": [{"ssid": "home", "bssid": "5e:e9:31:7a:10:06"}]},
            {"band_ghz": 6, "networks": [{"ssid": "home", "bssid": "5e:e9:31:7a:10:07"}]}]})
        signals = {"5ee9317a4005": "-52", "5ee9317a4006": "-66", "5ee9317a5016": "-81", "5ee9317a1005": "-90", "5ee9317a1015": "-78",
                   "5ee9317a1006": "unknown", "5ee9317a1007": "-40"}
        found = registry(entry("sensor.listener_status", "status"),
                         *(entry(f"sensor.signal_{compact}", f"radio_{compact}_signal") for compact in signals))
        index = ListenerIndex.read(found)
        self.assertEqual(index.listeners[LISTENER].measures["5ee9317a4005"], {"signal": "sensor.signal_5ee9317a4005"})
        states = Index({f"sensor.signal_{compact}": State(f"sensor.signal_{compact}", value) for compact, value in signals.items()})
        heard = reception(index.listeners[LISTENER], states, topology, {2.4, 5.0})
        self.assertEqual({key: heard[key] for key in ("good", "fair", "weak", "silent")}, {"good": 1, "fair": 1, "weak": 2, "silent": 1},
                         "the 6 GHz radio is not one of its bands; a radio is heard as its best BSSID is")
        self.assertEqual(heard["weak_radios"], [{"name": "Cellar", "band_ghz": 2.4}, {"name": "Router", "band_ghz": 5.0, "index": 1}],
                         "the weakest first, named like any radio")
        # The thresholds in force decide the levels.
        strict = reception(index.listeners[LISTENER], states, topology, {2.4, 5.0}, {"signal_good_dbm": -50, "signal_fair_dbm": -60})
        self.assertEqual((strict.get("good"), strict["fair"], strict["weak"]), (None, 1, 3))
        self.assertEqual(reception(index.listeners[LISTENER], Index(), topology, {2.4, 5.0}), {"silent": 5}, "nothing heard yet")
        self.assertNotIn("signal", heard_radios(index, states, {UP_5: UPSTAIRS}).get(UP_5, {}), "a listener's own reading is no fact of the radio")
        # The network sources carry it for a listener that listens.
        hass = MagicMock()
        hass.states.get = lambda entity: states.get(entity) or (State(entity, "listening", {"declared": 7}) if entity == "sensor.listener_status" else None)
        devices = MagicMock()
        devices.async_get = lambda device_id: SimpleNamespace(name_by_user=None, name="Synthetic listener")
        self.assertEqual(listener_rows(hass, index, devices, topology)[0]["reception"], heard)
        self.assertNotIn("reception", listener_rows(hass, index, devices)[0], "without the topology nothing is compared")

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
                         [{"id": SECOND, "name": "Renamed", "state": "error"}, {"id": "020000000003", "name": "Renamed", "state": "offline"}])
        self.assertEqual([item["id"] for item in listeners_to_check(hass, index, devices, True, quiet={SECOND})], ["020000000003"],
                         "an agent says itself why its listener does not listen")
        self.assertEqual(listeners_to_check(hass, index, devices, False), [], "nothing while the source is off")
        self.assertEqual(listeners_to_check(hass, ListenerIndex(), devices, True), [], "a listener is optional")


UP_5B = "5e:e9:31:7a:40:09"


class FollowTests(TestCase):
    """A listener may be told one declared radio to follow."""

    def topology(self):
        return house(UPSTAIRS={"wifi_radios": [
            {"band_ghz": 2.4, "networks": [{"ssid": "home", "bssid": UP_24}]},
            {"band_ghz": 5, "networks": [{"ssid": "home", "bssid": UP_5B}, {"ssid": "guests", "bssid": UP_5}, {"ssid": "later"}]},
            {"band_ghz": 6, "networks": [{"ssid": "home", "bssid": UP_6}]},
            {"networks": [{"ssid": "loose", "bssid": UP_LOOSE}]}]})

    def hass(self, values):
        hass = MagicMock()
        hass.states.get = lambda entity: (values[entity] if isinstance(values[entity], State) else State(entity, values[entity])
                                          ) if entity in values else None
        tasks = []
        hass.async_create_task = lambda coroutine, eager_start=False: tasks.append(coroutine)
        hass.services.async_call = AsyncMock()
        return hass, tasks

    def test_the_entity_of_the_radio_to_follow_is_recognised(self):
        index = ListenerIndex.read(registry(entry("text.listener_follow", "follow"), entry("sensor.listener_status", "status"),
                                            entry("text.second_bssids_1", "bssids_1", listener=SECOND)))
        self.assertEqual(index.listeners[LISTENER].follow, "text.listener_follow")
        self.assertIsNone(index.listeners[SECOND].follow, "an older listener has none")
        self.assertEqual((index.listeners[LISTENER].slots, index.listeners[LISTENER].radios), ({}, []), "it is neither a slot nor a radio")

    def test_the_entity_that_chooses_the_log_level_is_no_slot_no_radio_and_nothing_to_follow(self):
        index = ListenerIndex.read(registry(entry("select.listener_log_level", "log_level"), entry("sensor.listener_status", "status"),
                                            entry("text.listener_bssids_1", "bssids_1")))
        found = index.listeners[LISTENER]
        self.assertEqual((found.slots, found.radios, found.follow), ({1: "text.listener_bssids_1"}, [], None),
                         "an entity of the listener that Network Center neither reads nor writes")

    def test_the_stored_choice_is_read_field_by_field(self):
        self.assertEqual(chosen_radios({LISTENER: " 5E-E9-31-7A-40-06 ", SECOND: "nothing", "wide": UP_5, 3: UP_5,
                                        "020000000003": "01:00:5e:00:00:01", "020000000004": None}), {LISTENER: UP_5})
        for damaged in (None, [], "text", 3):
            with self.subTest(value=damaged):
                self.assertEqual(chosen_radios(damaged), {})

    def test_a_bssid_names_its_radio_with_its_place_among_those_of_its_band(self):
        topology = self.topology()
        self.assertEqual(followed_radio(topology, UP_5),
                         {"node_id": UPSTAIRS, "name": "Upstairs", "band_ghz": 5, "bssids": [UP_5, UP_5B]},
                         "any BSSID of a radio names it, with every BSSID it declares")
        self.assertEqual(followed_radio(topology, UP_5), followed_radio(topology, UP_5B))
        for nothing in (None, "", UP_LOOSE, "02:00:00:00:00:99"):
            with self.subTest(bssid=nothing):
                self.assertIsNone(followed_radio(topology, nothing), "the names without a band are no radio to follow")
        twice = house(UPSTAIRS={"wifi_radios": [
            {"band_ghz": 5, "networks": [{"ssid": "home", "bssid": UP_5}]},
            {"band_ghz": 2.4, "networks": [{"ssid": "home", "bssid": UP_24}]},
            {"band_ghz": 5, "networks": [{"ssid": "home", "bssid": UP_5B}]}]})
        self.assertEqual([followed_radio(twice, address).get("index") for address in (UP_5, UP_5B, UP_24)], [1, 2, None],
                         "two radios of one band are told apart by their place; a single one needs none")
        self.assertEqual(told_radio(twice, UP_5B), {"name": "Upstairs", "band_ghz": 5, "index": 2})
        self.assertEqual(told_radio(twice, UP_24), {"name": "Upstairs", "band_ghz": 2.4})
        self.assertIsNone(told_radio(twice, None))

    def test_the_listener_is_given_the_bssids_of_the_radio_chosen_for_it(self):
        topology = self.topology()
        self.assertEqual(follow_value(topology, UP_5B, {2.4, 5.0}, True), "5ee9317a4006 5ee9317a4009")
        self.assertEqual(follow_value(topology, None, {2.4, 5.0}, True), "", "no choice: the listener shares its time")
        self.assertEqual(follow_value(topology, UP_5B, {2.4, 5.0}, False), "", "the source turned off empties it")
        self.assertEqual(follow_value(topology, UP_6, {2.4, 5.0}, True), "", "a radio the listener cannot hear is not followed")
        self.assertEqual(follow_value(topology, UP_6, {2.4, 5.0, 6.0}, True), "5ee9317a4007", "a listener that hears 6 GHz may follow it")
        self.assertEqual(follow_value(topology, "02:00:00:00:00:99", {2.4, 5.0}, True), "", "a radio no longer declared is not followed")

    def test_a_listener_is_written_on_its_contract_topics_and_nowhere_else(self):
        self.assertEqual([listeners.command_topic(LISTENER, slot) for slot in (1, 4, None)],
                         [f"ha_network_center/listener/{LISTENER}/bssids/1/set", f"ha_network_center/listener/{LISTENER}/bssids/4/set",
                          f"ha_network_center/listener/{LISTENER}/follow/set"])
        # Whatever an entity is called, and whatever its discovery message says of its own
        # commands, the write names the contract topic and never the entity.
        index = ListenerIndex.read(registry(entry("text.anything_at_all", "bssids_2"), entry("text.elsewhere", "follow"),
                                            entry("sensor.listener_status", "status")))
        hass, tasks = self.hass({"text.anything_at_all": "020000000099", "text.elsewhere": "020000000099",
                                 "sensor.listener_status": "listening"})
        self.assertEqual(ListenerSlots(hass).reconcile(index, house(), False, 0.0), 2)
        for task in tasks:
            asyncio.run(task)
        calls = hass.services.async_call.await_args_list
        self.assertEqual({(call.args[0], call.args[1]) for call in calls}, {("mqtt", "publish")})
        self.assertEqual({call.args[2]["topic"] for call in calls},
                         {listeners.command_topic(LISTENER, 2), listeners.command_topic(LISTENER, None)})
        self.assertTrue(all("entity_id" not in call.args[2] and call.args[2]["retain"] is False for call in calls))

    def test_only_a_radio_to_follow_that_differs_is_written(self):
        index = ListenerIndex.read(registry(entry("text.listener_follow", "follow"), entry("sensor.listener_status", "status")))
        topology = self.topology()
        hass, tasks = self.hass({"text.listener_follow": "", "sensor.listener_status": "listening"})
        slots = ListenerSlots(hass)
        self.assertEqual(slots.reconcile(index, topology, True, 0.0), 0, "no choice and an empty entity: nothing to write")
        self.assertEqual(slots.reconcile(index, topology, True, 0.0, {LISTENER: UP_5}), 1)
        asyncio.run(tasks.pop())
        hass.services.async_call.assert_awaited_once_with(
            "mqtt", "publish", {"topic": f"ha_network_center/listener/{LISTENER}/follow/set",
                                "payload": "5ee9317a4006 5ee9317a4009", "qos": 1, "retain": False}, blocking=True)
        self.assertEqual(slots.reconcile(index, topology, True, 10.0, {LISTENER: UP_5}), 0, "not again at once")
        hass.states.get = lambda entity: State(entity, "5ee9317a4006 5ee9317a4009" if entity.startswith("text.") else "listening")
        self.assertEqual(slots.reconcile(index, topology, True, 1000.0, {LISTENER: UP_5B}), 0,
                         "another BSSID of the same radio names the same radio")
        self.assertEqual(slots.reconcile(index, topology, False, 1001.0, {LISTENER: UP_5}), 1, "the source turned off empties it")
        asyncio.run(tasks.pop())
        self.assertEqual(hass.services.async_call.await_args.args[2],
                         {"topic": f"ha_network_center/listener/{LISTENER}/follow/set", "payload": "", "qos": 1, "retain": False})
        hass.states.get = lambda entity: State(entity, "unavailable")
        self.assertEqual(slots.reconcile(index, topology, True, 2000.0, {LISTENER: UP_5}), 0, "never while the listener is offline")

    def test_a_listener_says_what_it_does_with_the_radio_it_follows(self):
        silent_after = listeners.FOLLOW_SILENT_SECONDS
        self.assertEqual(follow_state(status(follow="tuned", follow_since_ts=100), 5000.0), ("tuned", 100.0))
        self.assertEqual(follow_state(status(follow="searching", follow_since_ts=100), 100 + silent_after - 1), ("searching", 100.0),
                         "a radio that changes channel is found again within seconds")
        self.assertEqual(follow_state(status(follow="searching", follow_since_ts=100), 100 + silent_after), ("silent", 100.0))
        self.assertEqual(follow_state(status(follow="searching"), 9000.0), ("searching", None), "without a time nothing is dated")
        for nothing in (None, status(), status(follow="off", follow_since_ts=1), status(follow="wide"),
                        status(state="idle", follow="tuned"), status(state="unavailable", follow="searching", follow_since_ts=1)):
            with self.subTest(status=nothing):
                self.assertEqual(follow_state(nothing, 9000.0), ("off", None))

    def rows(self, state, chosen, registry_entries=None):
        index = ListenerIndex.read(registry(*(registry_entries or [entry("text.listener_follow", "follow"),
                                                                   entry("sensor.listener_status", "status")])))
        hass = MagicMock()
        hass.states.get = lambda entity: state if entity == "sensor.listener_status" else None
        devices = MagicMock()
        devices.async_get = lambda device_id: SimpleNamespace(name_by_user=None, name="Synthetic listener")
        return hass, index, devices, listener_rows(hass, index, devices, self.topology(), chosen, 1000.0)

    def test_the_network_sources_say_which_radio_a_listener_follows_and_what_it_does(self):
        tuned = status(follow="tuned", follow_since_ts=900)
        row = self.rows(tuned, {LISTENER: UP_5B})[3][0]
        self.assertEqual({key: row[key] for key in ("can_follow", "follow", "follow_state", "follow_since")},
                         {"can_follow": True, "follow": UP_5, "follow_state": "tuned",
                          "follow_since": "1970-01-01T00:15:00+00:00"}, "the radio is named by its first BSSID")
        row = self.rows(status(), {})[3][0]
        self.assertEqual((row["can_follow"], "follow" in row, "follow_state" in row), (True, False, False))
        row = self.rows(status(), {LISTENER: UP_5})[3][0]
        self.assertEqual((row["follow"], "follow_state" in row), (UP_5, False), "a choice the listener has not applied yet has no state")
        row = self.rows(status(), {LISTENER: UP_6})[3][0]
        self.assertNotIn("follow", row, "a radio the listener cannot hear is not followed")
        row = self.rows(State("sensor.listener_status", "unavailable"), {LISTENER: UP_6})[3][0]
        self.assertEqual((row["state"], row["follow"]), ("offline", UP_6), "an offline listener keeps its choice")
        row = self.rows(tuned, {LISTENER: UP_5}, [entry("sensor.listener_status", "status")])[3][0]
        self.assertNotIn("can_follow", row, "a listener without the entity cannot be told a radio")

    def test_a_listener_that_no_longer_hears_the_radio_it_follows_is_to_check(self):
        searching = status(follow="searching", follow_since_ts=1000 - listeners.FOLLOW_SILENT_SECONDS)
        hass, index, devices, rows = self.rows(searching, {LISTENER: UP_5})
        self.assertEqual(rows[0]["follow_state"], "silent")
        topology = self.topology()
        self.assertEqual(listeners_to_check(hass, index, devices, True, topology, {LISTENER: UP_5}, 1000.0),
                         [{"id": LISTENER, "name": "Synthetic listener", "state": "silent"}])
        self.assertEqual(listeners_to_check(hass, index, devices, True, topology, {LISTENER: UP_5}, 999.0), [],
                         "a search that just began is no alarm")
        self.assertEqual(listeners_to_check(hass, index, devices, True, topology, {}, 1000.0), [],
                         "without a radio chosen for it, what the listener says of one is not read")
        self.assertEqual(listeners_to_check(hass, index, devices, False, topology, {LISTENER: UP_5}, 1000.0), [])

    def test_a_listener_is_named_by_its_device(self):
        devices = MagicMock()
        kept = {("mqtt", f"hnc_listener_{LISTENER}"): SimpleNamespace(name_by_user="Attic", name="Wi-Fi listener")}
        devices.async_get_devices = lambda identifiers: [kept[key] for key in identifiers if key in kept]
        self.assertEqual((listener_name(devices, LISTENER), listener_name(devices, SECOND)), ("Attic", None))


class FollowCommandTests(TestCase):
    """The panel chooses the radio a listener follows; the choice is kept in the options."""

    def setUp(self):
        from homeassistant.config_entries import ConfigEntryState

        from custom_components.ha_network_center.panel import inventory_commands
        self.commands = inventory_commands
        topology = FollowTests().topology()
        self.entry = SimpleNamespace(state=ConfigEntryState.LOADED, options={"kept": True}, data={},
                                     runtime_data=SimpleNamespace(topology=topology), entry_id="entry")
        self.hass = MagicMock()
        self.hass.config_entries.async_entries.return_value = [self.entry]
        self.hass.config_entries.async_update_entry.side_effect = lambda entry, options=None, **_: setattr(entry, "options", options)
        self.hass.states.get = lambda entity: status(supported_bands=["2.4", "5"]) if entity == "sensor.listener_status" else None
        self.connection = MagicMock()
        self.connection.user.is_admin = True
        self.registry = registry(entry("text.listener_follow", "follow"), entry("sensor.listener_status", "status"),
                                 entry("sensor.second_status", "status", listener=SECOND))

    def call(self, **message):
        self.connection.reset_mock()
        with patch.object(self.commands.er, "async_get", return_value=self.registry):
            self.commands.set_listener_radio.__wrapped__(self.hass, self.connection, {"id": 1, "listener_id": LISTENER, **message})
        error = self.connection.send_error.call_args
        return error.args[1] if error else None

    def test_a_choice_is_kept_by_the_first_bssid_of_its_radio(self):
        self.assertIsNone(self.call(bssid=UP_5B, previous=None))
        self.assertEqual(self.entry.options, {"kept": True, "listener_radios": {LISTENER: UP_5}})
        writes = self.hass.config_entries.async_update_entry.call_count
        self.assertIsNone(self.call(bssid=UP_5, previous=UP_5B), "the same radio again writes nothing")
        self.assertEqual(self.hass.config_entries.async_update_entry.call_count, writes)
        self.assertIsNone(self.call(bssid=UP_24, previous=UP_5))
        self.assertEqual(self.entry.options["listener_radios"], {LISTENER: UP_24})
        self.assertIsNone(self.call(bssid=None, previous=UP_24))
        self.assertEqual(self.entry.options, {"kept": True}, "no choice left: nothing is stored")

    def test_a_radio_the_listener_cannot_follow_is_refused(self):
        self.assertEqual(self.call(bssid=UP_6), "invalid_radio", "a band the listener does not hear")
        self.assertEqual(self.call(bssid=UP_LOOSE), "invalid_radio", "the names without a band are no radio")
        self.assertEqual(self.call(bssid="02:00:00:00:00:99"), "invalid_radio", "a BSSID nobody declares")
        self.assertEqual(self.entry.options, {"kept": True})
        self.hass.states.get = lambda entity: status(supported_bands=["2.4", "5", "6"])
        self.assertIsNone(self.call(bssid=UP_6), "a listener that hears 6 GHz may follow a 6 GHz radio")

    def test_an_unknown_listener_and_a_choice_changed_meanwhile_are_refused(self):
        self.assertEqual(self.call(listener_id="02000000000f", bssid=UP_5), "not_found")
        self.assertEqual(self.call(listener_id=SECOND, bssid=UP_5), "not_found", "a listener that cannot be told a radio to follow")
        self.entry.options = {"listener_radios": {LISTENER: UP_24}}
        self.assertEqual(self.call(bssid=UP_5, previous=None), "settings_changed")
        self.assertEqual(self.call(bssid=UP_5, previous=UP_5), "settings_changed")
        self.assertEqual(self.entry.options, {"listener_radios": {LISTENER: UP_24}})
        self.assertIsNone(self.call(bssid=UP_5), "a write without the choice it saw is checked by nothing")

    def test_a_choice_the_list_no_longer_shows_does_not_refuse_the_next_one(self):
        # The radio chosen earlier lies on 6 GHz, which the listener no longer says it hears: the
        # list shows Automatic, so the window sends no previous choice and must still be able to choose.
        self.entry.options = {"listener_radios": {LISTENER: UP_6}}
        self.assertIsNone(self.call(bssid=UP_5, previous=None))
        self.assertEqual(self.entry.options["listener_radios"], {LISTENER: UP_5})
        # A window drawn while the listener still heard 6 GHz saw that choice: it is refused.
        self.entry.options = {"listener_radios": {LISTENER: UP_6}}
        self.assertEqual(self.call(bssid=UP_5, previous=UP_6), "settings_changed")
        # An offline listener keeps its choice in the list, so the window sends it.
        self.hass.states.get = lambda entity: None
        self.assertEqual(self.call(bssid=None, previous=None), "settings_changed")
        self.assertIsNone(self.call(bssid=None, previous=UP_6))
        self.assertNotIn("listener_radios", self.entry.options)
        schema = self.commands.set_listener_radio._ws_schema
        for wrong in ({"listener_id": "wide", "bssid": None}, {"listener_id": LISTENER, "bssid": "5ee9317a4006"}):
            with self.subTest(message=wrong), self.assertRaises(vol.Invalid):
                schema({"type": "ha_network_center/set_listener_radio", "id": 1, **wrong})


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
        # Each listener is written on its own contract topic: the slot is named here by its entity.
        entity = {listeners.command_topic(LISTENER, 1): "text.first_1", listeners.command_topic(SECOND, 1): "text.second_1"}
        return started, slots, {entity[call.args[2]["topic"]]: call.args[2]["payload"]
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
        with self.assertLogs("custom_components.ha_network_center.sources.listeners", "WARNING") as logs:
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

    def test_a_listener_that_stopped_listening_says_nothing_through_its_trackers(self):
        # Idle (nothing declared) or in error (its capture stopped), a listener hears nothing while
        # its trackers stay available: what they still say was not heard now, however recent.
        for state in ("error", "idle"):
            for tracker, reported in (("home", 10.0), ("home", 990.0), ("not_home", 990.0)):
                with self.subTest(listener=state, tracker=tracker, reported=reported):
                    observation, listed = self.read(tracker=tracker, listener=state, reported=reported)
                    self.assertIsNone(observation)
                    self.assertEqual(listed[0], {"entity_id": "device_tracker.heard", "kind": "scan", "quality": "listener_idle",
                                                 "at": reported})
        # A listener that turned every client away because it hears none does not outvote a scan that saw the client.
        observation, listed = self.read(tracker="not_home", listener="error", reported=995.0, nmap=("home", 900.0))
        self.assertTrue(observation.reachable)
        self.assertEqual([item.get("decides") for item in listed], [None, True])
        # An offline listener makes its entities unavailable; a tracker that kept its state all the same says nothing either.
        self.assertEqual(self.read(listener="unavailable")[1][0]["quality"], "listener_idle")
        self.assertEqual(self.read(tracker="unavailable", listener="unavailable")[1][0]["quality"], "unavailable")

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
        with patch("custom_components.ha_network_center.sources.provider_settings.er.async_get", return_value=found):
            off, on = SourceStates(hass, {LISTENER_SOURCE}), SourceStates(hass, set())
            self.assertIsNone(off.get("device_tracker.heard"))
            self.assertIsNone(off.get("sensor.listener_status"))
            self.assertIsNotNone(off.get("sensor.other"), "the other MQTT entities are still read")
            self.assertIsNotNone(on.get("device_tracker.heard"))

    def test_a_listener_tracker_is_never_adopted_with_a_record(self):
        from custom_components.ha_network_center.inventory import network_inventory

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
                network_inventory.fill_from_evidence(hass, config, item, record)
            return record.get("inventory_tracker")

        self.assertIsNone(adopted("device_tracker.heard"), "the tracker belongs to the listener, not to the client's device")
        self.assertEqual(adopted("device_tracker.heard", "device_tracker.listed"), "device_tracker.listed",
                         "the router's tracker is adopted beside it")

    def test_the_signal_at_the_listener_is_never_link_quality(self):
        heard = State("device_tracker.heard", "home", {"source_type": "router", "listener_rssi": -47, "band": "5"})
        self.assertNotIn("signal_dbm", tracker_reading(heard, "mqtt", 1000.0, 300))


class RefreshWiringTests(TestCase):
    """One refresh reads the listeners, or nothing: without a listener, and with their source off."""

    def read(self, found, states, disabled=(), topology=None, wifi=None, placing=False, agents=None, now=1000.0, withdrawn=None, **held):
        topology = topology or house(CLIENT={"mac_addresses": [PHONE], "assigned_router_id": None})
        steps = ("_read_wan", "_place_node", "_read_node", "_set_aside_bridged_wired", "_deduce_from_networks", "_name_access_points",
                 "_read_ports", "_remember_radios", "_detect_links")
        target = SimpleNamespace(
            topology=topology, network_sources=NetworkSources(topology), ssid_history={},
            source_states=SimpleNamespace(get=states.get, disabled=set(disabled), withdrawn=withdrawn or Withdrawn()),
            hass=MagicMock(), listener_cache=ListenerCache(), observer_id=None, thresholds=dict(THRESHOLD_DEFAULTS),
            agent_watch=agents or SimpleNamespace(routers_elsewhere=dict, elsewhere=lambda macs: None, wifi_away_delay=lambda: 900.0),
            **{"named_access_points": NamedAccessPoints(), "last_radio": {}, "_tracker_owners": (None, {}), "_doubts_told": 0, "_followed_told": 0,
               "address_monitor": None, **held}, **{step: MagicMock() for step in steps})
        for step in ("_read_heard", "_place_heard", "_weigh_named_access_points", "_tell_doubts", "_follow_present_trackers", "_seen_by",
                     "_reported_trackers"):
            setattr(target, step, partial(getattr(SourceReading, step), target))
        self.target = target
        if placing:
            # The real placement of each equipment, with what its router tracker reports.
            target._place_node = lambda node, readings, entities, now: SourceReading._place_node(target, node, readings, entities, now)
        report = wifi if wifi is not None else defaultdict(dict)
        with patch("custom_components.ha_network_center.runtime.source_reading.wifi_report", return_value=report), \
                patch("custom_components.ha_network_center.runtime.source_reading.dr"):
            return SourceReading._read_sources(target, found, now, False)

    def two_networks(self, **client):
        """Two routers that each declare a LAN, an access point under the first, and a client whose address lies in the second's."""
        return house(ROUTER={"lan_subnets": "192.0.2.0/24"}, OTHER={"lan_subnets": "198.51.100.0/24"},
                     CLIENT={"mac_addresses": [PHONE], "assigned_router_id": None, "ip": "198.51.100.40", **client})

    def test_an_address_in_another_lan_gives_way_to_the_access_point_the_client_is_heard_with(self):
        topology = self.two_networks()
        client = UUID(CLIENT)
        self.assertEqual(dict(topology.network_routers), {client: UUID(OTHER)}, "the address alone names the other router")
        readings = self.read(*self.heard(), topology=topology)
        self.assertEqual(readings.estimated_wifi, {client: UPSTAIRS}, "placed under the access point it is heard with")
        self.assertEqual(readings.network_routers[client], ROUTER, "on the network of that access point's router")
        self.assertEqual(readings.listener_wifi, {client})

    def test_a_client_its_router_reports_or_seen_on_its_network_name_is_left_where_it_is(self):
        client = UUID(CLIENT)
        found, states = self.heard()
        # The other router reports the client: its tracker places it on that router's network.
        topology = self.two_networks(router_tracker="device_tracker.router_phone", tracker_router_id=OTHER)
        wifi = defaultdict(lambda: {"radio_ap": None})
        with patch.object(NetworkSources, "attachment", return_value=(OTHER, None)), \
                patch.object(NetworkSources, "band", return_value=(None, None)):
            reported = self.read(found, states, topology=topology, wifi=wifi, placing=True)
        self.assertEqual((reported.estimated_wifi.get(client), reported.network_routers[client]), (None, OTHER))
        self.assertEqual(reported.listener_wifi, set(), "a router that reports the client wins over the listener")
        # The network name the client is seen on names the other router too: an observation.
        seen = defaultdict(dict, {client: {"ssid_router": OTHER}})
        named = self.read(found, states, topology=self.two_networks(), wifi=seen)
        self.assertEqual((named.estimated_wifi.get(client), named.network_routers[client], named.listener_wifi), (None, OTHER, set()))

    def test_only_what_an_agent_saw_is_on_a_network_home_assistant_is_not_on(self):
        client = UUID(CLIENT)
        away = SimpleNamespace(routers_elsewhere=lambda: {OTHER: ip_network("198.51.100.0/24")}, elsewhere=lambda macs: None,
                               wifi_away_delay=lambda: 900.0)
        here = self.read(registry(), {}, topology=self.two_networks(), placing=True, agents=away)
        self.assertEqual((here.network_routers, here.estimated_networks, here.estimated_wifi), ({}, set(), {}),
                         "an address alone does not place a device on a network of the same addresses that an agent stands on")
        seen = defaultdict(dict, {client: {"ssid_router": OTHER}})
        named = self.read(registry(), {}, topology=self.two_networks(), wifi=seen, placing=True, agents=away)
        self.assertEqual(named.network_routers[client], OTHER, "the network name it is seen on does")
        away.elsewhere = lambda macs: Place(OTHER, OTHER) if PHONE in macs else None
        found = self.read(registry(), {}, topology=self.two_networks(), placing=True, agents=away)
        self.assertEqual((found.network_routers[client], found.estimated_networks), (OTHER, set()))
        away.elsewhere = lambda macs: Place("02:00:00:00:00:99")
        self.assertEqual(self.read(registry(), {}, topology=self.two_networks(), placing=True, agents=away).network_routers, {},
                         "a network nobody declared has no router to place it on")
        declared = self.two_networks(parent_id=CELLAR)
        away.elsewhere = lambda macs: Place(OTHER, OTHER)
        self.assertNotIn(client, self.read(registry(), {}, topology=declared, placing=True, agents=away).network_routers)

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

    def test_a_refresh_keeps_where_a_listener_last_heard_a_client(self):
        found, states = self.heard()
        client = UUID(CLIENT)
        readings = self.read(found, states)
        self.assertEqual((readings.left_radios, readings.radio_macs), ({}, {client: {PHONE: 1000.0}}), "heard now: nothing is past")
        states["device_tracker.phone"] = client_state("device_tracker.phone", PHONE, UP_5, state="not_home", seen=400.0)
        readings = self.read(found, states)
        self.assertEqual(readings.left_radios, {client: (UPSTAIRS, 400.0, 5.0)})
        self.assertEqual(readings.radio_macs, {client: {PHONE: 400.0}})
        self.assertEqual((readings.estimated_wifi, readings.listener_wifi, readings.heard_bssids), ({}, set(), {}), "it places nothing now")
        # A declared place or a declared cable needs no memory; the address stays one of a radio.
        for change in ({"parent_id": CELLAR}, {"link": "wired"}):
            with self.subTest(change=change):
                declared = self.read(found, states, topology=house(CLIENT={"mac_addresses": [PHONE], "assigned_router_id": None, **change}))
                self.assertEqual((declared.left_radios, declared.radio_macs), ({}, {client: {PHONE: 400.0}}))
        # Older than the last access point is kept for, it says nothing.
        old = client_state("device_tracker.phone", PHONE, UP_5, state="not_home", seen=1.0)
        with patch.dict(THRESHOLD_DEFAULTS, {LAST_RADIO_DAYS: 0.01}):
            past = self.read(found, {**states, "device_tracker.phone": old})
        self.assertEqual((past.left_radios, past.radio_macs), ({}, {}))

    def test_a_refresh_reads_nothing_with_the_source_off_or_without_a_listener(self):
        found, states = self.heard()
        for readings in (self.read(found, states, disabled={LISTENER_SOURCE}), self.read(registry(), {})):
            self.assertEqual((readings.estimated_wifi, readings.listener_wifi, readings.heard_bssids, readings.heard_radios,
                              readings.wifi_capabilities), ({}, set(), {}, {}, {}))

    def test_a_refresh_gives_the_record_what_its_device_said_it_can_do(self):
        found, states = self.heard()
        self.assertEqual(self.read(found, states).wifi_capabilities, {}, "nothing was heard of what it can do")
        states["device_tracker.phone"] = State("device_tracker.phone", "not_home", {
            "mac": PHONE, "bssid": UP_5, "band": "5", "capabilities": {"standard": "wifi4", "bands": ["2.4"], "heard_ts": 500}})
        readings = self.read(found, states)
        self.assertEqual(readings.wifi_capabilities, {UUID(CLIENT): {"standard": "wifi4", "bands": [2.4], "at": 500.0}},
                         "kept while the client is away: it is a fact of the device")
        # The row of the client carries it, and nothing while nothing was heard.
        topology = house(CLIENT={"mac_addresses": [PHONE], "assigned_router_id": None})
        rows = SimpleNamespace(_wifi_links={}, _wifi_capabilities=readings.wifi_capabilities, _listener_wifi=set(), _deduced_wifi=set())
        self.assertEqual(NodeRows._radio_payload(rows, topology.nodes[UUID(CLIENT)], {}),
                         {"wifi_capabilities": {"standard": "wifi4", "bands": [2.4], "at": 500.0}})
        rows._wifi_capabilities = {}
        self.assertEqual(NodeRows._radio_payload(rows, topology.nodes[UUID(CLIENT)], {}), {})


class ContradictedRouterTests(TestCase):
    """A refresh when a router names one access point for a client and a Wi-Fi listener hears another."""

    PHONES = [f"02:00:00:00:01:{n:02x}" for n in range(1, 6)]
    KEYS = [str(UUID(int=n)) for n in range(101, 106)]
    START = 1_800_000_000.0

    def setUp(self):
        self.wiring = RefreshWiringTests()
        self.held = {"named_access_points": NamedAccessPoints(), "last_radio": {}, "save_kept": MagicMock()}
        # The router and the listener have agreed on each of these BSSIDs before.
        self.held["named_access_points"].agreed = {UP_5: UPSTAIRS, CELLAR_24: CELLAR, "5e:e9:31:7a:30:05": ROUTER}
        self.now = self.START
        # What the router names for each client, and where the listener heard its last frame.
        self.named = dict.fromkeys(self.KEYS, "Router")
        self.frames = {}
        self.listener = "listening"
        self.changes = {}
        self.reported = {}
        self.entries = []
        # The address the router lists, for an equipment that has several.
        self.listed = {}

    def topology(self):
        base = {ROUTER: {"name": "Router", "node_type": "router", "is_root": True, "reported_ap_name": "Router",
                         "wifi_radios": [{"band_ghz": 2.4, "networks": [{"ssid": "home", "bssid": "5e:e9:31:7a:30:05"}]}]},
                UPSTAIRS: {"name": "Upstairs", "node_type": "access_point", "parent_id": ROUTER, "link": "wired", "reported_ap_name": "Up",
                           "wifi_radios": [{"band_ghz": 5, "networks": [{"ssid": "home", "bssid": UP_5}]}]},
                CELLAR: {"name": "Cellar", "node_type": "access_point", "parent_id": ROUTER, "link": "wired", "reported_ap_name": "Low",
                         "wifi_radios": [{"band_ghz": 2.4, "networks": [{"ssid": "home", "bssid": CELLAR_24}]}]}}
        for n, (key, mac) in enumerate(zip(self.KEYS, self.PHONES, strict=True)):
            base[key] = {"name": f"Phone {n}", "link": "wifi", "mac_addresses": [mac], "router_tracker": f"device_tracker.router_{n}",
                         "tracker_router_id": ROUTER, **self.changes.get(key, {})}
        return parse_nodes([NODE({"node_id": key, **{field: item for field, item in value.items() if item is not None}})
                            for key, value in base.items()])

    def read(self, **wiring):
        """One refresh, each source having just been read."""
        moment = datetime.fromtimestamp(self.now, UTC)
        def state(entity, value, attributes, changed=moment):
            return State(entity, value, attributes, last_changed=changed, last_reported=moment, last_updated=moment)
        found, states = [entry("sensor.listener_status", "status"), *self.entries], dict(self.reported)
        states["sensor.listener_status"] = state("sensor.listener_status", self.listener, {}, datetime.fromtimestamp(self.START - 5_000, UTC))
        for n, (key, mac) in enumerate(zip(self.KEYS, self.PHONES, strict=True)):
            tracker, heard = f"device_tracker.router_{n}", f"device_tracker.heard_{n}"
            if tracker in self.taken_out:
                continue
            found.append(SimpleNamespace(entity_id=tracker, unique_id=mac, platform="tplink_router", disabled_by=None, device_id=None,
                                         config_entry_id="router-entry"))
            found.append(entry(heard, f"client_{mac.replace(':', '')}"))
            states.setdefault(tracker, state(tracker, "home" if key in self.named else "not_home", {
                "connection": "wifi", "band": "2.4G", **({"ap_name": self.named[key]} if key in self.named else {}),
                **({"mac": self.listed[key]} if key in self.listed else {})}))
            if key in self.frames:
                bssid, frame = self.frames[key]
                states[heard] = state(heard, "home", {"mac": mac, "bssid": bssid, "band": "5" if bssid == UP_5 else "2.4", "last_seen_ts": frame})
        self.wifi = defaultdict(lambda: {"radio_ap": None, "wifi_evidence": {}, "wifi_issues": []})
        readings = self.wiring.read(registry(*found), states, topology=self.topology(), wifi=self.wifi, placing=True, now=self.now,
                                    **{**self.held, **wiring})
        self.target = self.wiring.target
        return readings

    # The trackers the router's integration took out: neither an entity nor a state is left.
    taken_out = ()

    def after(self, seconds, **wiring):
        end = self.now + seconds
        while self.now + 5 <= end:
            self.now += 5
            last = self.read(**wiring)
        return last

    def fault(self):
        """The router's integration starts and names the router for everybody, then each client is heard where it is."""
        self.held["last_radio"].update({UUID(self.KEYS[4]): (CELLAR, self.START - 60)})
        self.read()
        self.frames = {key: (UP_5 if n % 2 else CELLAR_24, self.now + 20) for n, key in enumerate(self.KEYS[:4])}

    def test_a_router_that_names_itself_for_everybody_is_overruled_by_the_frames(self):
        self.fault()
        before = self.after(60)
        self.assertEqual(set(before.observed_wifi.values()), {ROUTER}, "the router is believed until the contradiction has held")
        self.assertEqual((before.overruled, self.target.access_point_doubts), (frozenset(), []))
        with self.assertLogs("custom_components.ha_network_center.runtime.source_reading", "WARNING") as logged:
            readings = self.after(60)
        self.assertNotIn("Phone", logged.output[0])
        for n, key in enumerate(self.KEYS[:4]):
            with self.subTest(client=n):
                self.assertEqual(readings.estimated_wifi[UUID(key)], UPSTAIRS if n % 2 else CELLAR)
                self.assertEqual(readings.wifi_bands[UUID(key)], (5.0 if n % 2 else 2.4, "listener"), "the frame gives the band too")
                self.assertEqual(readings.network_routers[UUID(key)], ROUTER)
                self.assertEqual(readings.inventory_values.get(UUID(key)), None)
                self.assertEqual(self.wifi[UUID(key)]["named_wifi_parent_id"], ROUTER, "the row says what the router names")
                self.assertEqual((readings.named_wifi[UUID(key)], readings.named_bands[UUID(key)]), (ROUTER, (2.4, "tracker")), "for the Journal")
        silent = UUID(self.KEYS[4])
        self.assertNotIn(silent, readings.observed_wifi)
        self.assertEqual((readings.kept_wifi, self.held["last_radio"][silent]), (frozenset({silent}), (CELLAR, self.START - 60)))
        self.assertEqual(self.target.access_point_doubts, [], "a router that starts may still correct itself")
        doubt = {"router_id": ROUTER, "access_point_id": ROUTER, "clients": 5, "domain": "tplink_router"}
        for number, (page, given) in enumerate({"https://example.com/router/issues": {"issues_url": "https://example.com/router/issues"},
                                                None: {}, "javascript:alert(1)": {}, "http://example.com/issues": {}}.items()):
            with self.subTest(page=page), patch(
                    "custom_components.ha_network_center.runtime.source_reading.async_get_issue_tracker", return_value=page) as tracker:
                self.after(60 if number else 600)
                self.assertEqual(self.target.access_point_doubts, [{**doubt, **given}])
                self.assertEqual(tracker.call_args.kwargs, {"integration_domain": "tplink_router"})

    def test_a_client_left_in_place_takes_nothing_from_another_of_its_interfaces(self):
        """The interface the router lists is silent while another one of the same equipment is heard upstairs."""
        silent, other = UUID(self.KEYS[4]), "02:00:00:00:02:05"
        self.changes[self.KEYS[4]] = {"mac_addresses": [self.PHONES[4], other]}
        self.fault()
        self.entries.append(entry("device_tracker.heard_other", f"client_{other.replace(':', '')}"))
        moment = datetime.fromtimestamp(self.START, UTC)
        self.reported["device_tracker.heard_other"] = State(
            "device_tracker.heard_other", "home", {"mac": other, "bssid": UP_5, "band": "5", "last_seen_ts": self.START - 30},
            last_changed=moment, last_reported=moment, last_updated=moment)
        # Its router lists the first one: it is the one that is placed, or left where it was.
        self.listed[self.KEYS[4]] = self.PHONES[4]
        readings = self.after(180)
        self.assertEqual(readings.kept_wifi, frozenset({silent}))
        self.assertNotIn(silent, readings.estimated_wifi)
        self.assertNotIn(silent, readings.heard_bssids, "the radio of another interface tells nothing of its link")
        self.assertEqual(self.held["last_radio"][silent], (CELLAR, self.START - 60))

    def test_the_router_is_believed_again_once_it_names_the_access_points(self):
        self.fault()
        self.after(150)
        self.named = {key: "Up" if n % 2 else "Low" for n, key in enumerate(self.KEYS)}
        readings = self.after(5)
        self.assertEqual([readings.observed_wifi[UUID(key)] for key in self.KEYS], [CELLAR, UPSTAIRS, CELLAR, UPSTAIRS, CELLAR])
        self.assertEqual((readings.overruled, readings.kept_wifi, self.target.access_point_doubts), (frozenset(), frozenset(), []))

    def test_without_a_listener_or_with_one_that_does_not_listen_nothing_changes(self):
        for listener in ("idle", "error", "unavailable"):
            with self.subTest(listener=listener):
                self.setUp()
                self.listener = listener
                self.fault()
                readings = self.after(1_500)
                self.assertEqual(set(readings.observed_wifi.values()), {ROUTER})
                self.assertEqual((readings.overruled, readings.kept_wifi, self.target.access_point_doubts), (frozenset(), frozenset(), []))
        self.setUp()
        self.fault()
        self.assertEqual(set(self.after(300, disabled={LISTENER_SOURCE}).observed_wifi.values()), {ROUTER})
        self.assertEqual(self.held["named_access_points"].claims, {}, "nothing is followed for a source turned off")

    def test_one_client_gives_way_to_its_router_until_the_away_delay_has_passed(self):
        self.named = dict.fromkeys(self.KEYS, "Up")
        self.frames = {self.KEYS[0]: (CELLAR_24, self.now - 60)}
        client = UUID(self.KEYS[0])
        self.assertEqual(self.after(1_000).observed_wifi[client], UPSTAIRS)
        readings = self.after(60)
        self.assertEqual((readings.estimated_wifi[client], client in readings.observed_wifi), (CELLAR, False))
        self.assertEqual(self.target.access_point_doubts, [], "one client says nothing of its router")
        slow = SimpleNamespace(routers_elsewhere=dict, elsewhere=lambda macs: None, wifi_away_delay=lambda: 3_600.0)
        self.assertEqual(self.after(60, agents=slow).observed_wifi[client], UPSTAIRS, "the delay is the one its listener is given")

    def test_a_client_that_names_its_own_radio_or_another_network_is_never_in_question(self):
        self.changes = {self.KEYS[0]: {"bssid_entity": "sensor.phone_bssid"}}
        self.fault()
        self.held["last_radio"].clear()
        entity = {"bssid": {"entity": "sensor.phone_bssid"}}
        with patch.object(NetworkSources, "attachment", return_value=(ROUTER, ROUTER)):
            self.wiring.read_wifi = None
            original = self.wiring.read
            def own(*values, wifi, **others):
                wifi[UUID(self.KEYS[0])] = {"radio_ap": None, "wifi_evidence": entity, "wifi_issues": []}
                return original(*values, wifi=wifi, **others)
            self.wiring.read = own
            readings = self.after(150)
        self.assertEqual(readings.observed_wifi[UUID(self.KEYS[0])], ROUTER)
        self.assertEqual(len(readings.overruled), 3)

    def test_only_the_address_its_router_lists_is_compared(self):
        """A computer with two Wi-Fi cards: the listener hears the other one, on another access point."""
        client, other = UUID(self.KEYS[0]), "02:00:00:00:02:01"
        self.named = dict.fromkeys(self.KEYS, "Up")
        self.changes = {self.KEYS[0]: {"mac_addresses": [self.PHONES[0], other]}}
        tracker = "device_tracker.router_0"
        for listed, place in ((other, CELLAR), (self.PHONES[0], UPSTAIRS), (None, UPSTAIRS)):
            with self.subTest(listed=listed):
                self.held["named_access_points"].claims.clear()
                self.frames = {}
                for _ in range(230):
                    self.now += 5
                    moment = datetime.fromtimestamp(self.now, UTC)
                    self.reported = {tracker: State(tracker, "home", {"connection": "wifi", "ap_name": "Up", **({"mac": listed} if listed else {})},
                                                    last_changed=moment, last_reported=moment, last_updated=moment),
                                     "device_tracker.heard_other": State("device_tracker.heard_other", "home", {
                                         "mac": other, "bssid": CELLAR_24, "band": "2.4", "last_seen_ts": self.now - 60},
                                         last_changed=moment, last_reported=moment, last_updated=moment)}
                    self.entries = [entry("device_tracker.heard_other", f"client_{other.replace(':', '')}")]
                    readings = self.read()
                self.assertEqual(readings.observed_wifi.get(client) or readings.estimated_wifi.get(client), place)

    def test_an_equipment_heard_elsewhere_than_declared_stays_there_and_says_so(self):
        client = UUID(self.KEYS[0])
        self.changes = {self.KEYS[0]: {"parent_id": UPSTAIRS, "router_tracker": None, "tracker_router_id": None}}
        self.frames = {self.KEYS[0]: (CELLAR_24, self.now)}
        self.after(1_000)
        self.assertEqual(self.wifi[client]["wifi_issues"], [])
        readings = self.after(60)
        self.assertEqual((self.wifi[client]["wifi_issues"], self.wifi[client]["heard_wifi_parent_id"]), (["ap_conflict"], CELLAR))
        self.assertNotIn(client, readings.estimated_wifi, "the declaration stands")
        # Declared under equipment without a radio: where it is heard contradicts nothing.
        self.changes[self.KEYS[0]]["parent_id"] = self.KEYS[1]
        self.after(5)
        self.assertEqual(self.wifi[client]["wifi_issues"], [])

    def test_a_phone_with_several_addresses_is_read_through_the_one_it_is_connected_with(self):
        client = UUID(self.KEYS[0])
        self.named = {key: "Up" for key in self.KEYS[1:]}
        moment = datetime.fromtimestamp(self.START + 5, UTC)
        for name, place, source in (("private", "Low", "router-entry"), ("older", "Up", "router-entry"), ("elsewhere", "Up", "another-entry")):
            tracker = f"device_tracker.{name}"
            self.entries.append(SimpleNamespace(entity_id=tracker, unique_id=name, platform="tplink_router", disabled_by=None, device_id=None,
                                                config_entry_id=source))
            changed = datetime.fromtimestamp(self.START - (60 if name == "private" else 600), UTC)
            self.reported[tracker] = State(tracker, "home", {"connection": "wifi", "band": "5G", "ap_name": place},
                                           last_changed=changed, last_reported=moment, last_updated=moment)
        monitor = SimpleNamespace(nodes={self.KEYS[0]: {"trackers": ["device_tracker.elsewhere", "device_tracker.older", "device_tracker.private"]}})
        readings = self.after(5, address_monitor=monitor)
        self.assertEqual(readings.followed[client].router_tracker, "device_tracker.private", "the address it came with last")
        self.assertEqual(readings.observed_wifi[client], CELLAR)
        self.assertEqual(readings.wifi_bands[client], (5.0, "tracker"))
        self.assertEqual(self.topology().nodes[client].router_tracker, "device_tracker.router_0", "the record does not change")
        # The declared one sees it again.
        self.named[self.KEYS[0]] = "Up"
        readings = self.after(5, address_monitor=monitor)
        self.assertEqual((readings.followed, readings.observed_wifi[client]), ({}, UPSTAIRS))
        # The router's integration took out the tracker of an address the phone gave up: it still names that integration.
        del self.named[self.KEYS[0]]
        self.taken_out = ("device_tracker.router_0",)
        self.assertEqual(self.after(5, address_monitor=monitor).followed, {}, "nothing says whose tracker it was")
        out = Withdrawn({"device_tracker.router_0": Withdrawal("router-entry", "tplink_router", "id", "02:00:00:00:00:01")})
        readings = self.after(5, address_monitor=monitor, withdrawn=out)
        self.assertEqual((readings.followed[client].router_tracker, readings.observed_wifi[client]), ("device_tracker.private", CELLAR))
        self.taken_out = ()
        # A tracker that is off, or that another record declares, is not read for this one.
        self.changes = {self.KEYS[1]: {"router_tracker": "device_tracker.private"}}
        self.entries[1].disabled_by = "user"
        self.assertEqual(self.after(5, address_monitor=monitor).followed, {})


class BoundedReadingTests(TestCase):
    """What a listener writes arrives through MQTT, where anything can be written: nothing of it may fail a reading."""

    NOT_A_TIME = (1e18, -1e18, 0, -5, float("inf"), float("nan"), 10 ** 400, True, "900", None, [900])

    def follow_rows(self, since):
        index = ListenerIndex.read(registry(entry("text.listener_follow", "follow"), entry("sensor.listener_status", "status")))
        state = status(follow="searching", follow_since_ts=since)
        hass = MagicMock()
        hass.states.get = lambda entity: state if entity == "sensor.listener_status" else None
        devices = MagicMock()
        devices.async_get = lambda device_id: SimpleNamespace(name_by_user=None, name="Synthetic listener")
        return (follow_state(state, 1000.0), listener_rows(hass, index, devices, house(), {LISTENER: UP_5}, 1000.0)[0],
                listeners_to_check(hass, index, devices, True, house(), {LISTENER: UP_5}, 1000.0))

    def test_a_time_a_listener_wrote_is_read_only_when_it_can_be_one(self):
        doing, row, to_check = self.follow_rows(900)
        self.assertEqual((doing, row["follow_since"]), (("searching", 900.0), "1970-01-01T00:15:00+00:00"))
        doing, row, to_check = self.follow_rows(800)
        self.assertEqual((doing, [item["state"] for item in to_check]), (("silent", 800.0), ["silent"]))
        for since in self.NOT_A_TIME:
            with self.subTest(since=repr(since)[:12]):
                doing, row, to_check = self.follow_rows(since)
                self.assertEqual((doing, "follow_since" in row, to_check), (("searching", None), False, []),
                                 "the listener still says what it does, without a time that is none")
        doing, row, _ = self.follow_rows(1000.0 + listeners.CLOCK_TOLERANCE_SECONDS + 1)
        self.assertEqual((doing, "follow_since" in row), (("searching", None), False), "later than the clocks may differ by")
        self.assertEqual(self.follow_rows(1000.0 + listeners.CLOCK_TOLERANCE_SECONDS)[0], ("searching", 1000.0 + 86_400.0))

    def test_a_client_time_that_is_none_falls_back_on_the_report_of_its_tracker(self):
        index = ListenerIndex.read(registry(entry("sensor.listener_status", "status"), entry("device_tracker.phone", "client_020000000021")))
        radios = {UP_5: UPSTAIRS}
        for seen in self.NOT_A_TIME:
            with self.subTest(seen=repr(seen)[:12]):
                tracker = State("device_tracker.phone", "home", {"mac": PHONE, "bssid": UP_5, "band": "5", "last_seen_ts": seen,
                                                                "capabilities": {"standard": "wifi6", "bands": ["5"], "heard_ts": seen}})
                states = Index({"sensor.listener_status": status(), "device_tracker.phone": tracker})
                self.assertEqual(heard_clients(index, states, radios)[PHONE].at, tracker.last_reported.timestamp())
                self.assertEqual(client_capabilities(index, states), {}, "what it said is kept with the time it was learnt, or not at all")

    def test_a_channel_is_kept_only_when_it_exists_on_the_band_of_the_frame(self):
        index = ListenerIndex.read(registry(entry("sensor.listener_status", "status"), entry("sensor.radio", "radio_5ee9317a4006")))
        for band, channel, kept in (("5", 36, True), ("5", 177, True), ("5", 6, False), ("5", 251, False), ("5", 0, False),
                                    ("2.4", 14, True), ("2.4", 149, False), ("6", 233, True), ("6", 234, False), ("5", True, False),
                                    ("5", 36.0, False), ("5", "36", False)):
            with self.subTest(band=band, channel=channel):
                states = Index({"sensor.listener_status": status(),
                                "sensor.radio": State("sensor.radio", "x", {"bssid": UP_5, "band": band, "channel": channel})})
                self.assertEqual("channel" in heard_radios(index, states, {UP_5: UPSTAIRS})[UP_5], kept)

    def test_any_attributes_are_read_without_failing(self):
        """A fixed-seed probe: every entity of a listener holding any state and any attributes."""
        import json
        import random
        chance = random.Random(20261222)
        junk = [None, True, False, 0, -1, 1, 900, 1_700_000_000, 2 ** 40, -2 ** 40, 10 ** 400, 3.5, float("nan"), float("inf"), "", "x" * 300,
                "5", "2.4", "6", "wifi6", "home", PHONE, UP_5, UP_24, [], [1, "a", None], ["k", "v", "r", 7], {},
                {"standard": 1, "bands": "x", "heard_ts": "y"}, {"standard": "wifi6e", "bands": ["2.4", 5, None, "6"], "heard_ts": float("nan")},
                {"standard": "wifi4", "bands": ["2.4"], "heard_ts": 1e308}, "tuned", "searching", ["2.4", "5", "6", 7], -52, "-52", 251, 149, 36]
        keys = ["mac", "bssid", "band", "last_seen_ts", "channel", "channel_width", "standard", "security", "roaming", "capabilities",
                "supported_bands", "follow", "follow_since_ts", "declared", "dropped", "frequency", "listener_rssi", "ssid"]
        values = ["home", "not_home", "unknown", "unavailable", "listening", "idle", "error", "", "36", "-52", "nan", "1e400", "70", "-1"]
        compacts = ["5ee9317a4005", "5ee9317a4006", "5ee9317a5016"]
        entries = [entry("sensor.listener_status", "status"), entry("text.listener_follow", "follow"), *slot_entries(),
                   entry("device_tracker.phone", "client_020000000021"), entry("device_tracker.laptop", "client_020000000022"),
                   entry("sensor.frames", "frames"), entry("sensor.dropped", "dropped"), entry("sensor.clients", "clients")]
        for compact in compacts:
            entries += [entry(f"sensor.radio_{compact}", f"radio_{compact}"), entry(f"sensor.st_{compact}", f"radio_{compact}_stations"),
                        entry(f"sensor.ut_{compact}", f"radio_{compact}_utilization"), entry(f"sensor.sig_{compact}", f"radio_{compact}_signal")]
        found = registry(*entries)
        index = ListenerIndex.read(found)
        topology, radios = house(), {UP_5: UPSTAIRS, UP_24: UPSTAIRS, CELLAR_24: CELLAR}
        devices = MagicMock()
        devices.async_get = lambda device_id: SimpleNamespace(name_by_user=None, name="Synthetic listener")
        for _ in range(2000):
            states = Index({item.entity_id: State(item.entity_id, chance.choice(values),
                                                  {key: chance.choice(junk) for key in chance.sample(keys, chance.randint(0, len(keys)))})
                            for item in entries if chance.random() < 0.9})
            if chance.random() < 0.6:
                listening = states.get("sensor.listener_status")
                states["sensor.listener_status"] = State("sensor.listener_status", "listening", listening.attributes if listening else {})
            hass = MagicMock()
            hass.states.get = states.get
            state = states.get("sensor.listener_status")
            read = [listener_state(state), sorted(supported_bands(state)), follow_state(state, 1000.0),
                    {mac: [heard.bssid, heard.band_ghz, heard.at] for mac, heard in heard_clients(index, states, radios).items()},
                    {mac: [heard.bssid, heard.band_ghz, heard.at] for mac, heard in last_heard(index, states, radios, 1000.0).items()},
                    client_capabilities(index, states), heard_radios(index, states, radios),
                    reception(index.listeners[LISTENER], states, topology, {2.4, 5.0}),
                    listener_rows(hass, index, devices, topology, {LISTENER: UP_5}, 1000.0),
                    listeners_to_check(hass, index, devices, True, topology, {LISTENER: UP_5}, 1000.0),
                    [tracker_is_current(found.entities[tracker], states.get(tracker), states, found)
                     for tracker in ("device_tracker.phone", "device_tracker.laptop")]]
            # What is published holds no number that is not finite: such a number has no JSON form.
            json.dumps(read, allow_nan=False)


class PausedSourceTests(TestCase):
    """Turning the listeners' source off leaves them nothing to listen to, supervision paused or not."""

    def runtime(self, paused, *, wired=True):
        from custom_components.ha_network_center.runtime.coordinator import Runtime
        from custom_components.ha_network_center.model.topology import Topology

        with patch("custom_components.ha_network_center.storage.incident_journal.Store"):
            runtime = Runtime(MagicMock(), Topology([]), "synthetic-entry", None)
        runtime.absence_store = MagicMock()
        runtime.paused_since = 100.0 if paused else None
        runtime.listener_clearing = MagicMock()
        if wired:
            # The option update is read alone: what a start and a stop do has its own test below.
            for name in ("request_refresh", "refresh", "publish_fields", "start", "stop"):
                setattr(runtime, name, MagicMock())
        return runtime

    def options(self, *, off, enabled):
        from custom_components.ha_network_center.const import SUPERVISION_CHANGED_AT, SUPERVISION_ENABLED
        from custom_components.ha_network_center.sources.provider_settings import DISABLED_SOURCES

        return {DISABLED_SOURCES: [LISTENER_SOURCE] if off else [], SUPERVISION_ENABLED: enabled, SUPERVISION_CHANGED_AT: 100.0}

    def watch(self, runtime):
        """What the option update asked of the watch, in order."""
        return [call[0] for call in runtime.listener_clearing.method_calls]

    def test_the_source_turned_off_during_a_pause_arms_the_watch(self):
        runtime = self.runtime(paused=True)
        runtime.apply_supervision_options(self.options(off=True, enabled=False))
        self.assertEqual(self.watch(runtime), ["arm"], "the watch empties the listeners at once and keeps them empty")

    def test_the_source_turned_on_again_during_the_pause_ends_the_watch(self):
        runtime = self.runtime(paused=True)
        runtime.apply_supervision_options(self.options(off=True, enabled=False))
        runtime.apply_supervision_options(self.options(off=False, enabled=False))
        self.assertEqual(self.watch(runtime), ["arm", "disarm"], "no clear lands once the source is on again")

    def test_while_supervision_runs_the_refresh_empties_them(self):
        runtime = self.runtime(paused=False)
        runtime.apply_supervision_options(self.options(off=True, enabled=True))
        self.assertEqual(self.watch(runtime), ["disarm"], "the refresh empties them and tries a failed write again")
        runtime.request_refresh.assert_called()

    def test_the_options_read_at_setup_ask_nothing_before_the_start(self):
        runtime = self.runtime(paused=True)
        runtime.apply_supervision_options(self.options(off=True, enabled=False), refresh=False)
        self.assertEqual(self.watch(runtime), [])

    def test_a_start_during_a_pause_arms_the_watch_and_a_stop_ends_it(self):
        from custom_components.ha_network_center.runtime.coordinator import Runtime

        for off, expected in ((True, ["arm"]), (False, ["disarm"])):
            runtime = self.runtime(paused=True, wired=False)
            runtime.source_states.disabled = {LISTENER_SOURCE} if off else set()
            runtime._refresh = MagicMock()
            Runtime.start(runtime)
            self.assertEqual(self.watch(runtime), expected)
            Runtime.stop(runtime)
            self.assertEqual(self.watch(runtime), [*expected, "disarm"], "an unload leaves no watch behind")

    def test_a_pause_with_the_source_off_arms_it_and_the_resume_ends_it(self):
        runtime = self.runtime(paused=False, wired=False)
        runtime._refresh = MagicMock()
        runtime.publish_fields = MagicMock()
        runtime.source_states.disabled = {LISTENER_SOURCE}
        with patch("custom_components.ha_network_center.runtime.coordinator.async_track_time_interval"), \
                patch("custom_components.ha_network_center.runtime.coordinator.er"), \
                patch("custom_components.ha_network_center.runtime.coordinator.ir"):
            runtime.apply_supervision_options(self.options(off=True, enabled=False))
            self.assertEqual(self.watch(runtime)[-1], "arm", "a pause and the source off in one state")
            runtime.apply_supervision_options(self.options(off=True, enabled=True))
            self.assertEqual(self.watch(runtime)[-1], "disarm", "the refresh takes over")


class ClearingTests(TestCase):
    """During a pause with the source off, the listeners are emptied until they confirm it."""

    SLOT, FOLLOW = "text.listener_bssids_1", "text.listener_follow"
    # The entity that shows what the listener applied, by the contract topic it is commanded on.
    ENTITY = {listeners.command_topic(LISTENER, 1): SLOT, listeners.command_topic(LISTENER, None): FOLLOW,
              listeners.command_topic("b2c3d4e5f6a7", 1): "text.second_bssids_1"}

    def setUp(self):
        self.values = {self.SLOT: "5ee9317a4006", self.FOLLOW: "5ee9317a4006"}
        self.found = registry(entry(self.SLOT, "bssids_1"), entry(self.FOLLOW, "follow"), entry("sensor.listener_status", "status"))
        self.now = 1000.0
        self.writes, self.answers = [], []
        self.tasks, self.started = [], []
        self.timers, self.tracked, self.removed = [], [], []
        hass = MagicMock()
        hass.states.get = lambda entity: State(entity, self.values[entity]) if entity in self.values else None
        hass.async_create_task = self.create_task
        hass.services.async_call = self.call
        hass.bus.async_listen = lambda event, action: self.tracked.append(("registry", action)) or (lambda: self.removed.append("registry"))
        self.slots = ListenerSlots(hass)
        self.clearing = ListenerClearing(
            hass, lambda index, again_after: self.slots.reconcile(index, house(), False, self.now, None, again_after),
            self.slots.cancel, lambda: ListenerIndex.read(self.found))
        for name, stub in (("async_track_state_change_event", self.track), ("async_call_later", self.later)):
            patcher = patch.object(listeners, name, side_effect=stub)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(lambda: [task.close() for task in self.tasks])

    def create_task(self, coroutine, eager_start=False):
        self.tasks.append(coroutine)
        self.started.append(MagicMock())
        return self.started[-1]

    async def call(self, domain, service, data, blocking):
        """One write: it fails, is lost, or is acknowledged by the listener, as the test queued it."""
        self.writes.append((self.ENTITY[data["topic"]], data["payload"]))
        answer = self.answers.pop(0) if self.answers else "acknowledged"
        if answer == "timeout":
            raise TimeoutError
        if answer == "acknowledged":
            self.values[self.ENTITY[data["topic"]]] = data["payload"]

    def track(self, hass, entities, action):
        self.tracked.append((set(entities), action))
        return lambda: self.removed.append("states")

    def later(self, hass, delay, action):
        timer = (delay, action)
        self.timers.append(timer)
        return lambda: (self.timers.remove(timer), self.removed.append("timer"))

    def settle(self):
        """Let the writes in flight finish, then tell the watch about the states that changed."""
        before = dict(self.values)
        while self.tasks:
            asyncio.run(self.tasks.pop(0))
        if self.values != before and self.clearing.armed:
            self.tracked[-1][1](None)

    def fire_timer(self):
        delay, action = self.timers.pop()
        self.now += delay
        action(None)

    def test_a_write_that_times_out_is_tried_again_without_resuming_supervision(self):
        self.answers = ["timeout"]
        with self.assertLogs("custom_components.ha_network_center.sources.listeners", "WARNING"):
            self.clearing.arm()
            self.assertEqual(self.tracked[-1][0], {self.SLOT, self.FOLLOW}, "the slots and the radio to follow are watched")
            self.settle()
        self.assertEqual(self.values, {self.SLOT: "5ee9317a4006", self.FOLLOW: ""}, "the slot still holds its value")
        self.assertEqual([delay for delay, _ in self.timers], [listeners.CLEAR_RETRY_SECONDS], "one retry waits, not two")
        self.fire_timer()
        self.settle()
        self.assertEqual(self.writes, [(self.SLOT, ""), (self.FOLLOW, ""), (self.SLOT, "")])
        self.assertEqual(self.values, {self.SLOT: "", self.FOLLOW: ""})
        self.assertEqual(self.timers, [], "nothing is asked once every entity is empty")

    def test_a_write_never_acknowledged_is_tried_again_less_and_less_often(self):
        self.values = {self.SLOT: "5ee9317a4006"}
        self.found = registry(entry(self.SLOT, "bssids_1"))
        self.answers = ["lost"] * 7
        self.clearing.arm()
        waits = []
        for _ in range(7):
            self.settle()
            self.assertEqual(len(self.timers), 1, "one retry waits, never two")
            waits.append(self.timers[-1][0])
            self.fire_timer()
        self.assertEqual(waits, [10.0, 20.0, 40.0, 80.0, 160.0, 300.0, 300.0])
        self.settle()
        self.assertEqual(self.writes, [(self.SLOT, "")] * 8, "one write per wait")
        self.assertEqual(self.values[self.SLOT], "", "the listener confirms at last")
        self.assertEqual(self.timers, [], "and nothing waits any more")
        self.values[self.SLOT] = "5ee9317a4006"
        self.tracked[-1][1](None)
        self.assertEqual(self.timers[-1][0], listeners.CLEAR_RETRY_SECONDS, "a later episode starts from the short wait again")

    def test_an_earlier_write_acknowledged_late_is_emptied_again(self):
        self.clearing.arm()
        self.settle()
        self.assertEqual(self.values, {self.SLOT: "", self.FOLLOW: ""})
        self.assertEqual(self.timers, [])
        # The listener then publishes the value an earlier write gave it: its acknowledgement came late.
        self.now += 2
        self.values[self.SLOT] = "5ee9317a4006"
        self.tracked[-1][1](None)
        self.settle()
        self.assertEqual(self.writes[-1], (self.SLOT, ""), "a slot confirmed empty that takes a value is emptied at once")
        self.assertEqual(self.values[self.SLOT], "")
        self.assertEqual(self.timers, [])

    def test_a_confirmation_published_before_the_write_returns_counts(self):
        # Home Assistant tells a state change at once: the listener's answer can reach the watch
        # while the service call that caused it has not returned yet.
        self.values = {self.SLOT: "5ee9317a4006"}
        self.found = registry(entry(self.SLOT, "bssids_1"))

        async def call(domain, service, data, blocking):
            self.writes.append((self.ENTITY[data["topic"]], data["payload"]))
            self.values[self.ENTITY[data["topic"]]] = data["payload"]
            self.tracked[-1][1](None)

        self.clearing.hass.services.async_call = call
        self.clearing.arm()
        self.settle()
        self.assertEqual(self.timers, [])
        self.now += 2
        self.values[self.SLOT] = "5ee9317a4006"
        self.tracked[-1][1](None)
        self.settle()
        self.assertEqual(self.writes, [(self.SLOT, ""), (self.SLOT, "")], "emptied at once, two seconds after its confirmation")

    def test_a_change_elsewhere_does_not_write_again_what_waits_for_its_confirmation(self):
        self.answers = ["lost", "lost"]
        self.clearing.arm()
        self.settle()
        self.now += 3
        self.tracked[-1][1](None)
        self.assertEqual((len(self.tasks), len(self.timers)), (0, 1), "written three seconds ago: its retry is the one that waits")

    def test_a_listener_back_online_is_emptied_without_resuming_supervision(self):
        self.values = {self.SLOT: "unavailable", self.FOLLOW: "unavailable"}
        self.clearing.arm()
        self.assertEqual((self.tasks, self.timers), ([], []), "an offline listener is asked nothing, and nothing waits")
        self.now += 3600
        self.values.update({self.SLOT: "5ee9317a4006", self.FOLLOW: "5ee9317a4009"})
        self.tracked[-1][1](None)
        self.settle()
        self.assertEqual(self.values, {self.SLOT: "", self.FOLLOW: ""})
        self.assertEqual(sorted(self.writes), [(self.SLOT, ""), (self.FOLLOW, "")])

    def test_a_listener_registered_during_the_pause_is_watched_and_emptied(self):
        self.values = {self.SLOT: ""}
        self.found = registry(entry(self.SLOT, "bssids_1"))
        self.clearing.arm()
        registry_changed = self.tracked[0][1]
        registry_changed(None)
        self.assertEqual(len(self.tracked), 2, "a registry change that moves no listener entity changes nothing")
        other = "text.second_bssids_1"
        self.found = registry(entry(self.SLOT, "bssids_1"), entry(other, "bssids_1", listener="b2c3d4e5f6a7"))
        self.values[other] = "5ee9317a4006"
        registry_changed(None)
        self.assertEqual(self.tracked[-1][0], {self.SLOT, other})
        self.assertIn("states", self.removed, "the former subscription is removed")
        self.settle()
        self.assertEqual(self.values[other], "")

    def test_disarming_leaves_no_subscription_timer_or_clear_in_flight(self):
        self.answers = ["lost", "lost"]
        self.clearing.arm()
        self.clearing.arm()
        self.assertEqual(len(self.tracked), 2, "arming twice is one watch")
        self.assertEqual(len(self.timers), 1)
        stale = (self.tracked[-1][1], self.timers[-1][1])
        self.clearing.disarm()
        self.assertEqual(sorted(self.removed), ["registry", "states", "timer"])
        self.assertEqual(self.timers, [])
        for task in self.started:
            task.cancel.assert_called_once_with()
        for callback in stale:
            callback(None)
        self.assertEqual(len(self.tasks), 2, "a callback already queued starts no clear once the source is on again")
        self.assertFalse(self.clearing.armed)
        self.clearing.disarm()
        self.assertEqual(len(self.removed), 3, "disarming twice removes nothing twice")


class FollowedReceptionTests(TestCase):
    """A listener that follows a radio says how well it hears that one: the others are not listened to."""

    def heard(self, signals, followed):
        found = registry(entry("sensor.listener_status", "status"),
                         *(entry(f"sensor.signal_{compact}", f"radio_{compact}_signal") for compact in signals))
        index = ListenerIndex.read(found)
        states = Index({f"sensor.signal_{compact}": State(f"sensor.signal_{compact}", value) for compact, value in signals.items()})
        return reception(index.listeners[LISTENER], states, house(), {2.4, 5.0}, followed=followed)

    def test_the_level_of_the_followed_radio_is_told_when_it_is_heard(self):
        signals = {"5ee9317a4005": "unknown", "5ee9317a4006": "-52", "5ee9317a5016": "unknown"}
        self.assertEqual(self.heard(signals, UP_5), {"good": 1, "silent": 2, "followed": "good"})
        self.assertEqual(self.heard({**signals, "5ee9317a4006": "-81"}, UP_5)["followed"], "weak")
        self.assertNotIn("followed", self.heard(signals, None), "no radio is chosen for it")
        self.assertNotIn("followed", self.heard(signals, UP_24), "the radio it follows gives no signal")
        self.assertNotIn("followed", self.heard(signals, "5e:e9:31:7a:99:99"), "a BSSID no radio declares")

    def test_the_row_of_the_network_sources_carries_it(self):
        index = ListenerIndex.read(registry(entry("text.listener_follow", "follow"), entry("sensor.listener_status", "status"),
                                            entry("sensor.signal", "radio_5ee9317a4006_signal")))
        states = {"sensor.listener_status": status(follow="tuned", follow_since_ts=900), "sensor.signal": State("sensor.signal", "-66")}
        hass = MagicMock()
        hass.states.get = states.get
        devices = MagicMock()
        devices.async_get = lambda device_id: SimpleNamespace(name_by_user=None, name="Synthetic listener")
        row = listener_rows(hass, index, devices, house(), {LISTENER: UP_5}, 1000.0)[0]
        self.assertEqual((row["follow_state"], row["reception"]["followed"]), ("tuned", "fair"))
        self.assertNotIn("followed", listener_rows(hass, index, devices, house(), {}, 1000.0)[0]["reception"])
