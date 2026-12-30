"""The link of an equipment without a declared one: detected, remembered, asked for when nothing tells it."""

from __future__ import annotations

from collections import defaultdict
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock
from uuid import UUID

from homeassistant.core import State

from custom_components.ha_network_center.model.uplinks import Uplinks
from custom_components.ha_network_center.runtime.named_access_points import NamedAccessPoints
from custom_components.ha_network_center.runtime.coordinator import Runtime
from custom_components.ha_network_center.model.equipment_edits import edited_record
from custom_components.ha_network_center.model.link_detection import current_link, detected_payload
from custom_components.ha_network_center.model.models import Node
from custom_components.ha_network_center.model.refresh_readings import RefreshReadings
from custom_components.ha_network_center.model.thresholds import DEFAULTS, LAST_RADIO_DAYS, LINK_UNKNOWN_DAYS
from custom_components.ha_network_center.model.topology import Topology

ROUTER = Node(UUID(int=1), "Router", node_type="router", is_root=True)
SWITCH = Node(UUID(int=2), "Switch", node_type="switch", parent_id=ROUTER.node_id, link="wired")
LAMP = Node(UUID(int=3), "Lamp")
SENSOR = Node(UUID(int=4), "Sensor")
PRINTER = Node(UUID(int=5), "Printer", link="wired")
PLUGGED = Node(UUID(int=6), "Plugged", parent_id=SWITCH.node_id)
DAY = 86400


def runtime(*nodes):
    fake = SimpleNamespace(topology=Topology(nodes or (ROUTER, SWITCH, LAMP, SENSOR, PRINTER, PLUGGED)),
                           last_link={}, _links_saved_at=0.0, link_unknown_since={}, _detected_links={},
                           radio_seen={}, source_states={},
                           maintenance_store=MagicMock(), thresholds=dict(DEFAULTS))
    fake.save_kept = lambda delay: fake.maintenance_store.async_delay_save(dict, delay)
    return fake


def readings(**values):
    return RefreshReadings(**{"network_routers": {}, "estimated_wifi": {}, "wifi": defaultdict(dict), "sources": None, **values})


class CurrentLinkTests(TestCase):
    def test_a_radio_reading_means_wifi_whatever_the_router_reports(self):
        self.assertEqual(current_link({"reported_medium": "wired"}, 5.0, None), ("wifi", "radio"),
                         "the router sees the clients of an access point outside its mesh as wired")
        self.assertEqual(current_link({"observed_ssid": "Home"}, None, None), ("wifi", "radio"))
        self.assertEqual(current_link({}, None, "access-point"), ("wifi", "radio"))
        self.assertEqual(current_link({"reported_medium": "wired"}, None, None), ("wired", "router"))
        self.assertIsNone(current_link({}, None, None))
        self.assertEqual(detected_payload(("wifi", "last_known", 10.0, 2.4)),
                         {"detected_link": "wifi", "detected_link_source": "last_known", "detected_link_at": 10.0, "detected_band_ghz": 2.4})
        self.assertEqual(detected_payload(None), {})


class DetectionTests(TestCase):
    def test_a_detected_link_is_kept_as_the_last_known_one_while_the_client_is_away(self):
        coordinator = runtime()
        current = readings(wifi_bands={LAMP.node_id: (2.4, "tracker")})
        Runtime._detect_links(coordinator, current, 1000)
        self.assertEqual(current.detected_links[LAMP.node_id], ("wifi", "radio", None, None))
        self.assertNotIn(PRINTER.node_id, current.detected_links, "a declared link is never detected")
        self.assertNotIn(ROUTER.node_id, current.detected_links)
        away = readings()
        Runtime._detect_links(coordinator, away, 1035)
        self.assertEqual(away.detected_links[LAMP.node_id], ("wifi", "last_known", 1000, 2.4),
                         "a client that drops off for a few seconds keeps its link and its band")
        later = readings(observed_wifi={LAMP.node_id: "access-point"})
        Runtime._detect_links(coordinator, later, 1100)
        self.assertEqual(coordinator.last_link[LAMP.node_id], ("wifi", 1100, 2.4), "a reading without a band keeps the band known")
        gone = readings()
        Runtime._detect_links(coordinator, gone, 1100 + DEFAULTS[LAST_RADIO_DAYS] * DAY)
        self.assertNotIn(LAMP.node_id, gone.detected_links, "after the retention of the last access point it is unknown")

    def test_a_fresh_cable_report_replaces_a_remembered_radio_link(self):
        coordinator = runtime()
        Runtime._detect_links(coordinator, readings(wifi_bands={LAMP.node_id: (5.0, "tracker")}), 1000)
        # The tracker disappears: the radio link is remembered, with its band.
        away = readings()
        Runtime._detect_links(coordinator, away, 1600)
        self.assertEqual(away.detected_links[LAMP.node_id], ("wifi", "last_known", 1000, 5.0))
        # Plugged in meanwhile: the router reports a cable now, which wins over the memory. (For a
        # tracker a radio described within last_radio_days the report is first read as seen
        # through a bridge: see BridgedCableTests.)
        wired = readings()
        wired.wifi[LAMP.node_id]["reported_medium"] = "wired"
        Runtime._detect_links(coordinator, wired, 2000)
        self.assertEqual(wired.detected_links[LAMP.node_id], ("wired", "router", None, None))
        self.assertEqual(coordinator.last_link[LAMP.node_id], ("wired", 2000, None), "a cable keeps no band")
        # A radio reading again means Wi-Fi, whatever the router reports.
        both = readings(wifi_bands={LAMP.node_id: (2.4, "tracker")})
        both.wifi[LAMP.node_id]["reported_medium"] = "wired"
        Runtime._detect_links(coordinator, both, 2100)
        self.assertEqual(both.detected_links[LAMP.node_id], ("wifi", "radio", None, None))

    def test_a_declared_link_overrides_detection_and_its_withdrawal_brings_the_memory_back(self):
        coordinator = runtime()
        Runtime._detect_links(coordinator, readings(wifi_bands={LAMP.node_id: (2.4, "tracker")}), 1000)
        declared = Node(LAMP.node_id, "Lamp", link="wired")
        coordinator.topology = Topology((ROUTER, SWITCH, declared, SENSOR, PRINTER, PLUGGED))
        override = readings(wifi_bands={LAMP.node_id: (2.4, "tracker")})
        Runtime._detect_links(coordinator, override, 1100)
        self.assertNotIn(LAMP.node_id, override.detected_links, "a declared link is never detected")
        coordinator.topology = Topology((ROUTER, SWITCH, LAMP, SENSOR, PRINTER, PLUGGED))
        withdrawn = readings()
        Runtime._detect_links(coordinator, withdrawn, 1200)
        self.assertEqual(withdrawn.detected_links[LAMP.node_id], ("wifi", "last_known", 1000, 2.4),
                         "the declaration withdrawn, the last link the sources gave stands again")

    def test_a_declared_link_ends_the_wait_and_the_store_is_written_once_an_hour(self):
        coordinator = runtime()
        Runtime._detect_links(coordinator, readings(), 1000)
        self.assertIn(SENSOR.node_id, coordinator.link_unknown_since)
        declared = runtime(ROUTER, SWITCH, LAMP, Node(SENSOR.node_id, "Sensor", link="wifi"), PRINTER, PLUGGED)
        declared.link_unknown_since = dict(coordinator.link_unknown_since)
        Runtime._detect_links(declared, readings(), 2000)
        self.assertNotIn(SENSOR.node_id, declared.link_unknown_since,
                         "a declaration withdrawn later starts the wait again instead of asking at once")
        # The times of the links still read are written once an hour, for every equipment at once.
        store = MagicMock()
        coordinator = runtime()
        coordinator.maintenance_store = store
        lamp = {LAMP.node_id: (2.4, "tracker")}
        Runtime._detect_links(coordinator, readings(wifi_bands=lamp), 1000)
        writes = store.async_delay_save.call_count
        for now in range(1005, 4610, 5):
            Runtime._detect_links(coordinator, readings(wifi_bands=lamp), now)
        self.assertEqual(store.async_delay_save.call_count, writes + 1, "an unchanged link is written once an hour")

    def test_an_equipment_nothing_describes_is_dated_and_asked_about_once_the_threshold_has_passed(self):
        coordinator = runtime()
        Runtime._detect_links(coordinator, readings(), 1000)
        self.assertEqual(set(coordinator.link_unknown_since), {SENSOR.node_id, LAMP.node_id, PLUGGED.node_id})
        Runtime._detect_links(coordinator, readings(), 5000)
        self.assertEqual(coordinator.link_unknown_since[SENSOR.node_id], 1000, "the first refresh dates it")
        late = 1000 + DEFAULTS[LINK_UNKNOWN_DAYS] * DAY

        def payload(node, online=True, now=late):
            coordinator._detected_links = {}
            return Runtime._link_payload(coordinator, node, online, now)

        self.assertEqual(payload(SENSOR), {"link_to_specify": True})
        self.assertEqual(payload(SENSOR, now=late - 1), {}, "not before the threshold")
        self.assertEqual(payload(SENSOR, online=False), {}, "an absent equipment is never asked about")
        self.assertEqual(payload(PLUGGED), {}, "under a switch the link can only be a cable")
        accepted = Node(SENSOR.node_id, "Sensor", link_unknown=True)
        self.assertEqual(payload(accepted), {"link_unknown": True}, "the administrator said nobody knows")
        Runtime._detect_links(coordinator, readings(wifi=defaultdict(dict, {SENSOR.node_id: {"reported_medium": "wired"}})), late)
        self.assertNotIn(SENSOR.node_id, coordinator.link_unknown_since, "a source that tells the link ends the question")

    def test_an_answer_or_another_parent_lets_the_question_be_asked_again(self):
        record = {"node_id": str(SENSOR.node_id), "name": "Sensor", "link_unknown": True}
        self.assertNotIn("link_unknown", edited_record(record, {"link": "wifi"}))
        self.assertNotIn("link_unknown", edited_record(record, {"parent_id": str(SWITCH.node_id), "link": "wired"}))
        self.assertTrue(edited_record({"node_id": str(SENSOR.node_id), "name": "Sensor"}, {"link_unknown": True})["link_unknown"])
        self.assertNotIn("link_unknown", edited_record(record, {"link_unknown": False}))


class StoredLinkTests(TestCase):
    def test_links_survive_a_restart_and_damaged_entries_are_dropped(self):
        stored = {"last_link": {str(LAMP.node_id): ["wifi", 1000.0, 5.0], str(SENSOR.node_id): ["wired", 900.0],
                                "bad": ["wifi", 1.0], str(PRINTER.node_id): ["laser", 1.0]},
                  "link_unknown_since": {str(SENSOR.node_id): 900.0, str(PLUGGED.node_id): "never"}}
        restored = runtime()
        rejected = Runtime._restore_links(restored, stored)
        self.assertEqual((restored.last_link, restored.link_unknown_since, rejected),
                         ({LAMP.node_id: ("wifi", 1000.0, 5.0), SENSOR.node_id: ("wired", 900.0, None)}, {SENSOR.node_id: 900.0}, 3))

    def test_after_a_restart_a_remembered_radio_link_meets_fresh_readings_and_expires_on_time(self):
        keep = DEFAULTS[LAST_RADIO_DAYS] * DAY
        restored = runtime()
        Runtime._restore_links(restored, {"last_link": {str(LAMP.node_id): ["wifi", 1000.0, 5.0],
                                                        str(SENSOR.node_id): ["wifi", 1000.0, 2.4]}})
        # The first refresh after the start reads nothing yet: the remembered links stand, with their time and band.
        first = readings()
        Runtime._detect_links(restored, first, 2000)
        self.assertEqual(first.detected_links[LAMP.node_id], ("wifi", "last_known", 1000.0, 5.0))
        # A fresh cable report replaces the remembered radio link of one equipment, and only its own.
        wired = readings()
        wired.wifi[LAMP.node_id]["reported_medium"] = "wired"
        Runtime._detect_links(restored, wired, 3000)
        self.assertEqual(wired.detected_links[LAMP.node_id], ("wired", "router", None, None))
        self.assertEqual(wired.detected_links[SENSOR.node_id], ("wifi", "last_known", 1000.0, 2.4))
        # The tracker that reported the cable disappears: the cable is what is remembered now.
        gone = readings()
        Runtime._detect_links(restored, gone, 3100)
        self.assertEqual(gone.detected_links[LAMP.node_id], ("wired", "last_known", 3000, None))
        # The remembered radio link lasts as long as the last access point, to the second.
        still = readings()
        Runtime._detect_links(restored, still, 1000 + keep - 1)
        self.assertEqual(still.detected_links[SENSOR.node_id][1], "last_known")
        expired = readings()
        Runtime._detect_links(restored, expired, 1000 + keep)
        self.assertNotIn(SENSOR.node_id, expired.detected_links, "expired radio evidence leaves the link unknown")
        self.assertIn(SENSOR.node_id, restored.link_unknown_since, "and the wait for an answer starts from then")
        # A link declared by hand wins over a remembered or a fresh reading alike.
        restored.topology = Topology((ROUTER, SWITCH, Node(LAMP.node_id, "Lamp", link="wifi"), SENSOR, PRINTER, PLUGGED))
        declared = readings()
        declared.wifi[LAMP.node_id]["reported_medium"] = "wired"
        Runtime._detect_links(restored, declared, 1000 + keep + 1)
        self.assertNotIn(LAMP.node_id, declared.detected_links)


PHONE = Node(UUID(int=7), "Phone", router_tracker="device_tracker.phone", tracker_router_id=ROUTER.node_id)


def bridged_runtime(*nodes):
    coordinator = runtime(*(nodes or (ROUTER, SWITCH, PHONE)))
    coordinator.radio_seen, coordinator._radio_seen_saved_at = {}, 0.0
    return coordinator


def cable_report(node=PHONE, **values):
    """A refresh where the router reports ``node`` on a cable, as wifi_report leaves it."""
    current = readings(**values)
    current.wifi[node.node_id].update(reported_medium="wired", wifi_issues=["reported_wired"],
                                      wifi_evidence={"link": {"entity": node.router_tracker, "at": 1.0, "value": "wired"}})
    return current


def radio_report(node=PHONE, band=6.0):
    """A refresh where the router lists ``node`` among its Wi-Fi clients, on ``band``."""
    current = readings(wifi_bands={node.node_id: (band, "tracker")})
    current.wifi[node.node_id].update(reported_medium="wifi", wifi_issues=[], wifi_evidence={})
    return current


class BridgedCableTests(TestCase):
    """A Wi-Fi interface its router reports on a cable is seen through a bridge (a roam to a mesh access point)."""

    def test_the_roam_seen_in_production_tells_no_change_of_medium(self):
        # 16:30 on 6 GHz, 16:51 on 5 GHz, then 16 minutes "wired" without band, signal or access
        # point while the router had not learnt the client of the mesh access point, then 6 GHz again.
        coordinator, minute = bridged_runtime(), 60
        sequence = [radio_report(band=6.0), radio_report(band=5.0), *[cable_report() for _ in range(16)], radio_report(band=6.0)]
        media, links = [], []
        for step, current in enumerate(sequence):
            now = 1000 + step * minute
            Runtime._set_aside_bridged_wired(coordinator, current, now, None)
            Runtime._detect_links(coordinator, current, now)
            media.append(current.wifi[PHONE.node_id]["reported_medium"])
            links.append(current.detected_links[PHONE.node_id][0])
        self.assertEqual(set(media), {"wifi"}, "the medium the Journal follows never becomes wired")
        self.assertEqual(set(links), {"wifi"}, "nor does the detected link")
        during = cable_report()
        Runtime._set_aside_bridged_wired(coordinator, during, 5000, None)
        info = during.wifi[PHONE.node_id]
        self.assertTrue(info["bridged_wired"])
        self.assertEqual(info["wifi_issues"], [], "a Wi-Fi declaration is not flagged as contradicted")
        self.assertEqual(info["wifi_evidence"]["link"], {"entity": PHONE.router_tracker, "at": 1.0, "value": "wired", "bridged": True},
                         "the raw report stays in the evidence, marked as seen through a bridge")
        Runtime._detect_links(coordinator, during, 5000)
        seen_at = 1000 + 18 * minute
        self.assertEqual(during.detected_links[PHONE.node_id], ("wifi", "last_known", seen_at, 6.0))
        self.assertEqual(detected_payload(during.detected_links[PHONE.node_id]),
                         {"detected_link": "wifi", "detected_link_source": "last_known", "detected_link_at": seen_at,
                          "detected_band_ghz": 6.0}, "the published link carries the band and the time of the last radio")

    def test_the_time_of_the_radio_reading_is_kept_after_the_cable_reports(self):
        # A radio reading at 1000, cable reports at 2000, then nothing: the link stays dated from
        # the radio reading and expires last_radio_days after it.
        keep = DEFAULTS[LAST_RADIO_DAYS] * DAY
        coordinator = bridged_runtime()
        for now, current in ((1000, radio_report()), (2000, cable_report())):
            Runtime._set_aside_bridged_wired(coordinator, current, now, None)
            Runtime._detect_links(coordinator, current, now)
        self.assertEqual(coordinator.last_link[PHONE.node_id], ("wifi", 1000, 6.0))
        away = readings()
        Runtime._detect_links(coordinator, away, 2100)
        self.assertEqual(away.detected_links[PHONE.node_id], ("wifi", "last_known", 1000, 6.0))
        gone = readings()
        Runtime._detect_links(coordinator, gone, 1000 + keep)
        self.assertNotIn(PHONE.node_id, gone.detected_links, "the memory ends last_radio_days after the radio reading")

    def test_an_address_never_described_by_a_radio_keeps_its_cable(self):
        coordinator = bridged_runtime()
        current = cable_report()
        Runtime._set_aside_bridged_wired(coordinator, current, 1000, None)
        self.assertEqual(current.wifi[PHONE.node_id]["reported_medium"], "wired")
        self.assertEqual(current.wifi[PHONE.node_id]["wifi_issues"], ["reported_wired"])
        self.assertNotIn(PHONE.node_id, coordinator.radio_seen)

    def test_only_the_router_tracker_itself_describes_its_address(self):
        # A band read by another tracker of the record (a laptop's Wi-Fi beside its dock), or a
        # network name from another sensor, says nothing of the address the router reports wired.
        coordinator = bridged_runtime()
        other = cable_report(wifi_bands={PHONE.node_id: (5.0, "tracker")})
        other.wifi[PHONE.node_id]["wifi_evidence"]["ssid"] = {"entity": "sensor.laptop_ssid", "at": 1.0, "value": "Home"}
        Runtime._set_aside_bridged_wired(coordinator, other, 1000, None)
        self.assertEqual(other.wifi[PHONE.node_id]["reported_medium"], "wired")
        self.assertNotIn(PHONE.node_id, coordinator.radio_seen)
        # The network name or the band the router tracker itself gives describes its address.
        named = cable_report()
        named.wifi[PHONE.node_id].update(reported_medium=None, wifi_evidence={
            "ssid": {"entity": PHONE.router_tracker, "at": 1.0, "value": "Home"}})
        Runtime._set_aside_bridged_wired(coordinator, named, 1000, None)
        self.assertEqual(coordinator.radio_seen[PHONE.node_id], (PHONE.router_tracker, 1000))
        banded = bridged_runtime()
        banded.source_states = {PHONE.router_tracker: MagicMock(
            state="home", attributes={"band": "6G", "connection": "host"},
            last_reported=MagicMock(timestamp=lambda: 1995.0), last_updated=MagicMock(timestamp=lambda: 1995.0))}
        current = readings()
        current.wifi[PHONE.node_id].update(reported_medium=None, wifi_issues=[], wifi_evidence={})
        Runtime._set_aside_bridged_wired(banded, current, 2000, None)
        self.assertEqual(banded.radio_seen.get(PHONE.node_id), (PHONE.router_tracker, 2000))

    def test_an_address_a_listener_heard_on_a_radio_is_never_on_a_cable(self):
        # The router sees the clients of an access point outside its mesh through that access point's
        # cable, and never says anything else of them: only the listener knows.
        mac, client = "02:00:5e:10:00:21", PHONE.node_id
        def heard(address=mac, at=1000.0, followed=mac, **values):
            coordinator = bridged_runtime()
            coordinator.source_states = {PHONE.router_tracker: State(PHONE.router_tracker, "home", {"connection": "wired", "mac": followed})}
            current = cable_report(radio_macs={client: {address: at}}, **values)
            Runtime._set_aside_bridged_wired(coordinator, current, 2000, None)
            Runtime._detect_links(coordinator, current, 2000)
            return coordinator, current
        # Heard last twenty minutes ago (a device that talks rarely): the last known link, dated from that frame.
        coordinator, current = heard(left_radios={client: (str(ROUTER.node_id), 1000.0, 2.4)})
        info = current.wifi[client]
        self.assertEqual((info["reported_medium"], info["bridged_wired"], info["wifi_issues"]), ("wifi", True, []))
        self.assertEqual(coordinator.radio_seen, {client: (PHONE.router_tracker, 1000.0)})
        self.assertEqual(current.detected_links[client][:3], ("wifi", "last_known", 1000.0))
        # Heard now: a radio describes the link now.
        _, now = heard(at=2000, estimated_wifi={client: str(ROUTER.node_id)}, wifi_bands={client: (2.4, "listener")})
        self.assertEqual(now.detected_links[client], ("wifi", "radio", None, None))
        # The address of another interface (a laptop's Wi-Fi beside its dock), or one its tracker does not give, proves nothing.
        for followed in ("02:00:5e:10:00:22", None, 5, "not an address"):
            with self.subTest(followed=followed):
                coordinator, current = heard(followed=followed)
                self.assertEqual(current.wifi[client]["reported_medium"], "wired")
                self.assertEqual(coordinator.radio_seen, {})

    def test_a_link_nothing_reads_any_more_is_the_last_one_a_listener_heard(self):
        coordinator, client = bridged_runtime(), PHONE.node_id
        first = readings(left_radios={client: (str(ROUTER.node_id), 1000.0, 5.0)})
        Runtime._detect_links(coordinator, first, 2000)
        self.assertEqual(first.detected_links[client], ("wifi", "last_known", 1000.0, 5.0), "a device only the listener ever described")
        coordinator.maintenance_store.async_delay_save.assert_called_once()
        coordinator.last_link[client] = ("wired", 1500.0, None)
        older = readings(left_radios={client: (str(ROUTER.node_id), 1000.0, 5.0)})
        Runtime._detect_links(coordinator, older, 2000)
        self.assertEqual(older.detected_links[client], ("wired", "last_known", 1500.0, None), "a later reading stays")

    def test_the_memory_belongs_to_one_tracker_and_lasts_last_radio_days(self):
        keep = DEFAULTS[LAST_RADIO_DAYS] * DAY
        coordinator = bridged_runtime()
        Runtime._set_aside_bridged_wired(coordinator, radio_report(), 1000, None)
        late = cable_report()
        Runtime._set_aside_bridged_wired(coordinator, late, 1000 + keep, None)
        self.assertEqual(late.wifi[PHONE.node_id]["reported_medium"], "wired", "an old radio reading proves nothing now")
        rebound = Node(PHONE.node_id, "Phone", router_tracker="device_tracker.dock", tracker_router_id=ROUTER.node_id)
        coordinator = bridged_runtime(ROUTER, SWITCH, rebound)
        coordinator.radio_seen[PHONE.node_id] = (PHONE.router_tracker, 1000)
        other = cable_report(rebound)
        Runtime._set_aside_bridged_wired(coordinator, other, 2000, None)
        self.assertEqual(other.wifi[PHONE.node_id]["reported_medium"], "wired", "another tracker is another address")

    def test_declared_cables_infrastructure_and_parents_are_left_as_reported(self):
        cabled = Node(PHONE.node_id, "Phone", link="wired", router_tracker=PHONE.router_tracker, tracker_router_id=ROUTER.node_id)
        access_point = Node(UUID(int=8), "Access point", node_type="access_point", router_tracker="device_tracker.ap",
                            tracker_router_id=ROUTER.node_id)
        for node in (cabled, access_point):
            with self.subTest(node=node.name):
                coordinator = bridged_runtime(ROUTER, SWITCH, node)
                coordinator.radio_seen[node.node_id] = (node.router_tracker, 1000)
                current = cable_report(node)
                Runtime._set_aside_bridged_wired(coordinator, current, 2000, None)
                self.assertEqual(current.wifi[node.node_id]["reported_medium"], "wired")

    def test_the_store_is_written_on_a_first_reading_and_then_once_an_hour(self):
        coordinator = bridged_runtime()
        store = coordinator.maintenance_store
        Runtime._set_aside_bridged_wired(coordinator, radio_report(), 1000, None)
        self.assertEqual(store.async_delay_save.call_count, 1)
        for now in range(1005, 4600, 5):
            Runtime._set_aside_bridged_wired(coordinator, radio_report(), now, None)
        self.assertEqual(store.async_delay_save.call_count, 1)
        Runtime._set_aside_bridged_wired(coordinator, radio_report(), 4600, None)
        self.assertEqual(store.async_delay_save.call_count, 2)

    def test_the_memory_survives_a_restart_and_damaged_entries_are_dropped(self):
        stored = {"radio_seen": {str(PHONE.node_id): ["device_tracker.phone", 1000.0], str(LAMP.node_id): ["sensor.x", 1.0],
                                 "bad": ["device_tracker.y", 1.0], str(SENSOR.node_id): ["device_tracker.z", "never"]}}
        restored = bridged_runtime()
        rejected = Runtime._restore_links(restored, stored)
        self.assertEqual((restored.radio_seen, rejected), ({PHONE.node_id: ("device_tracker.phone", 1000.0)}, 3))
        restored.last_answer, restored.last_seen, restored.last_radio, restored.switched_off, restored.maintenance = {}, {}, {}, {}, {}
        restored.global_maintenance, restored.global_maintenance_until, restored.last_export = False, None, None
        restored.attachments, restored.radio_changes, restored.source_failures = MagicMock(export=dict), MagicMock(export=list), {}
        restored.named_access_points, restored.uplinks = NamedAccessPoints(), Uplinks()
        self.assertEqual(Runtime.maintenance_payload(restored)["radio_seen"], {str(PHONE.node_id): ["device_tracker.phone", 1000.0]})


class FormHelpTests(TestCase):
    def test_the_link_field_names_the_link_it_follows_in_the_readers_language(self):
        import asyncio
        from unittest.mock import AsyncMock, patch

        from custom_components.ha_network_center.forms import equipment_form
        from custom_components.ha_network_center.forms.equipment_form import EquipmentForm

        words = {"component.ha_network_center.selector.node.options.wifi": "Wi-Fi",
                 "component.ha_network_center.selector.node.options.wired": "Filaire",
                 "component.ha_network_center.selector.node.options.detected_none": "rien de détecté pour l’instant",
                 "component.ha_network_center.selector.node.options.detected_router": "détectée par le routeur"}

        def help_text(row, language="fr"):
            entry = SimpleNamespace(runtime_data=SimpleNamespace(snapshot={"nodes": [{"node_id": "n", **row}]}))
            form = SimpleNamespace(node_id="n", config_entry=entry, hass=SimpleNamespace(config=SimpleNamespace(language=language)))
            with patch.object(equipment_form, "async_get_translations", AsyncMock(return_value=words)):
                return asyncio.run(EquipmentForm._detected_link_text(form))

        self.assertEqual(help_text({"detected_link": "wifi", "detected_band_ghz": 2.4, "detected_link_source": "router"}),
                         "Wi-Fi · 2,4 GHz, détectée par le routeur")
        self.assertEqual(help_text({"detected_link": "wifi", "detected_band_ghz": 5}, "en"), "Wi-Fi · 5 GHz")
        self.assertEqual(help_text({"detected_link": "wired"}), "Filaire")
        self.assertEqual(help_text({}), "rien de détecté pour l’instant")
