"""Removing equipment: what depends on it, what stays out until something sees it again, and the way back."""

from __future__ import annotations

from types import SimpleNamespace as Obj
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from custom_components.ha_network_center.inventory import equipment_removal as removal
from custom_components.ha_network_center.runtime import inventory_monitor
from custom_components.ha_network_center.inventory import listener_forget, network_inventory, removed_devices
from custom_components.ha_network_center.panel import device_removal
from custom_components.ha_network_center.panel import removal_commands as commands
from custom_components.ha_network_center.model.topology import parse_nodes
from custom_components.ha_network_center.model.equipment_edits import branch_of, parent_choices, without_records
from custom_components.ha_network_center.runtime.inventory_monitor import InventoryMonitor
from custom_components.ha_network_center.sources.listeners import given_bssids
from custom_components.ha_network_center.inventory.network_inventory import inventory_rows, presentation, preview
from custom_components.ha_network_center.inventory.removed_devices import Traces, decode_trace, settle, trace
from custom_components.ha_network_center.runtime.setting_changes import setting_changes, watched
from custom_components.ha_network_center.storage.incident_journal import IncidentJournal

ROUTER, POINT, SWITCH, NAS, PHONE, TABLET = (str(UUID(int=number)) for number in range(1, 7))
MACS = {name: f"02:00:00:00:00:0{number}" for number, name in enumerate(("nas", "phone", "tablet", "point"), 1)}
BSSID = "02:00:5e:00:53:10"


def records():
    """A router, a declared access point under it, a switch and two Wi-Fi clients under the access point."""
    return [
        {"node_id": ROUTER, "name": "Router", "node_type": "router", "is_root": True},
        {"node_id": POINT, "name": "Hall access point", "node_type": "access_point", "parent_id": ROUTER, "link": "wired",
         "mac_addresses": [MACS["point"]],
         "wifi_radios": [{"band_ghz": 5, "networks": [{"ssid": "Demo", "bssid": BSSID}]}]},
        {"node_id": SWITCH, "name": "Office switch", "node_type": "switch", "parent_id": POINT, "link": "wired"},
        {"node_id": NAS, "name": "NAS", "parent_id": SWITCH, "link": "wired", "parent_port": 2, "mac_addresses": [MACS["nas"]]},
        {"node_id": PHONE, "name": "Phone", "parent_id": POINT, "link": "wifi", "mac_addresses": [MACS["phone"]]},
        {"node_id": TABLET, "name": "Tablet", "parent_id": POINT, "mac_addresses": [MACS["tablet"]]},
    ]


class BranchTests(TestCase):
    def test_a_branch_is_read_at_every_level_in_the_order_of_the_tree(self):
        self.assertEqual(branch_of(records(), [POINT]), [(SWITCH, 1), (NAS, 2), (PHONE, 1), (TABLET, 1)])
        self.assertEqual(branch_of(records(), [POINT, SWITCH]), [(PHONE, 1), (TABLET, 1), (NAS, 1)],
                         "a record that is itself removed is not listed under another one")
        self.assertEqual(branch_of(records(), [NAS]), [])
        chain = [{"node_id": str(number), "parent_id": str(number - 1) if number else None} for number in range(3000)]
        self.assertEqual(branch_of(chain, ["0"])[-1], ("2999", 2999), "a long chain is not a recursion")

    def test_only_a_record_outside_the_branch_takes_what_a_removed_one_carried(self):
        self.assertEqual(parent_choices(records(), [POINT]), [ROUTER])
        self.assertEqual(parent_choices([*records(), {"node_id": "x", "inventory_hidden": True}], [NAS]),
                         [ROUTER, POINT, SWITCH, PHONE, TABLET], "an ignored record carries nothing")
        with self.assertRaises(ValueError):
            without_records(records(), None, [POINT], NAS)
        with self.assertRaises(ValueError):
            without_records(records(), None, [POINT], POINT)

    def test_the_equipment_below_moves_and_a_wireless_client_waits_for_an_access_point(self):
        kept, observer = without_records(records(), NAS, [POINT], ROUTER, {PHONE})
        left = {record["node_id"]: record for record in kept}
        self.assertEqual((left[SWITCH]["parent_id"], left[PHONE]["parent_id"], left[NAS]["parent_id"]), (ROUTER, ROUTER, SWITCH))
        self.assertEqual((left[NAS]["parent_port"], observer), (2, NAS), "what lies deeper is untouched")
        garage = {"node_id": "garage", "name": "Garage switch", "node_type": "switch", "parent_id": ROUTER}
        kept, _ = without_records([*records(), garage], None, [POINT], "garage", {PHONE})
        left = {record["node_id"]: record for record in kept}
        self.assertEqual((left[TABLET]["parent_id"], left[PHONE].get("parent_id"), left[PHONE]["assigned_router_id"]),
                         ("garage", None, ROUTER), "a switch has no radio: the phone stays on the router's network")
        kept, _ = without_records(records(), None, [SWITCH], None)
        self.assertNotIn("parent_id", next(record for record in kept if record["node_id"] == NAS))

    def test_a_removed_router_leaves_no_reference_behind(self):
        nodes = [{"node_id": ROUTER, "node_type": "router"}, {"node_id": PHONE, "assigned_router_id": ROUTER},
                 {"node_id": TABLET, "tracker_router_id": ROUTER, "router_tracker": "device_tracker.tablet"}]
        kept, observer = without_records(nodes, ROUTER, [ROUTER], None)
        self.assertEqual((kept, observer), ([{"node_id": PHONE}, {"node_id": TABLET}], None))


SALT = "synthetic-entry"


def row(key="device", **values):
    return {"key": key, "node": None, "device": None, "macs": [MACS["nas"]], "ip_sources": {}, "seen_now": [], "reports": [], "ips": [], **values}


def item(*parts, keys=(), at=100.0):
    return trace(SALT, parts or [row()], keys, at)


def left_out(salt, found, removed):
    return Traces(salt, removed).leaves_out(found)


class TraceTests(TestCase):
    def test_a_trace_reads_as_nothing(self):
        kept = item(row(device="registry", ip_sources={"192.0.2.5": ["arp"]}))
        self.assertEqual({len(text.split()[-1]) for text in (*kept["keys"], *kept["macs"], *kept["held"])}, {32})
        for told in ("device", "registry", MACS["nas"], "192.0.2.5"):
            self.assertNotIn(told, str({**kept, "keys": [], "macs": kept["macs"], "held": kept["held"]}))
        self.assertNotEqual(kept, trace("another-entry", [row(device="registry", ip_sources={"192.0.2.5": ["arp"]})], (), 100.0))

    def test_a_removed_device_is_recognised_by_its_keys_or_its_own_addresses(self):
        self.assertTrue(left_out(SALT, row(), [item()]))
        self.assertTrue(left_out(SALT, row("mac:" + MACS["nas"]), [item()]))
        self.assertTrue(left_out(SALT, row("other", device="device", macs=[]), [item()]))
        self.assertFalse(left_out(SALT, row("other", macs=[MACS["nas"], MACS["phone"]]), [item()]),
                         "a device that also has another address is another device")
        self.assertFalse(left_out(SALT, row("other", macs=[]), [item()]), "nothing in common")
        self.assertFalse(left_out(SALT, row(node=NAS), [item()]), "a record is never left out")

    def test_what_a_cache_still_gave_proves_nothing_and_a_new_address_does(self):
        cached = row(ip_sources={"192.0.2.5": ["arp", "dhcp"]})
        kept = [item(cached)]
        self.assertTrue(left_out(SALT, cached, kept))
        self.assertFalse(left_out(SALT, row(ip_sources={"192.0.2.9": ["dhcp"]}), kept))
        self.assertFalse(left_out(SALT, row(seen_now=["tplink_router"]), kept))
        self.assertTrue(left_out(SALT, row(ip_sources={"192.0.2.7": ["device"]}), kept),
                        "an address the device states about itself places nobody on the network")

    def test_an_address_that_goes_away_and_comes_back_is_the_device_coming_back(self):
        held = row(ip_sources={"192.0.2.5": ["arp"]})
        kept = [item(held)]
        self.assertEqual(settle(SALT, kept, [held], (), ["device"]), kept)
        gone = settle(SALT, kept, [row()], (), ["device"])
        self.assertEqual(gone[0]["held"], [])
        self.assertEqual(settle(SALT, gone, [held], (), ["device"]), [], "it is a new device again")
        self.assertEqual(settle(SALT, kept, [row()], {"arp"}, ["device"]), kept, "a source that was not read says nothing")

    def test_a_record_or_a_device_nothing_names_any_more_leaves_no_trace(self):
        self.assertEqual(settle(SALT, [item()], [row(NAS, node=NAS)], (), ["device"]), [])
        self.assertEqual(settle(SALT, [item()], [], (), []), [])
        self.assertEqual(settle(SALT, [item()], [], (), ["device"]), [item()], "Home Assistant still holds the device")

    def test_an_address_shared_with_an_equipment_that_stays_is_no_part_of_the_trace(self):
        kept = trace(SALT, [row(macs=[MACS["nas"], MACS["phone"]])], (), 100.0, {MACS["phone"]})
        self.assertEqual(len(kept["macs"]), 1)
        self.assertIsNotNone(settle(SALT, [kept], [row(PHONE, node=PHONE, macs=[MACS["phone"]]), row()], (), []),
                             "the equipment that stays does not end it")
        self.assertEqual(len(settle(SALT, [kept], [row(PHONE, node=PHONE, macs=[MACS["phone"]]), row()], (), [])), 1)

    def test_the_traces_are_looked_up_and_never_compared_one_by_one(self):
        """600 rows against 500 traces once took half a second of Home Assistant's loop."""
        kept = [item(row(f"gone{number}", macs=[f"02:00:00:01:{number // 256:02x}:{number % 256:02x}"])) for number in range(500)]
        traces = Traces(SALT, kept)
        with patch.object(removed_devices, "digest", wraps=removed_devices.digest) as digested:
            self.assertEqual(sum(traces.leaves_out(row(f"row{number}", macs=[f"02:00:00:02:00:{number:02x}"])) for number in range(200)), 0)
        self.assertLessEqual(digested.call_count, 400, "each identifier of a row is digested once, whatever the number of traces")
        self.assertTrue(traces.names("gone7"))
        self.assertFalse(traces.names("row7"))
        self.assertFalse(Traces("", ()).names("row7"))

    def test_a_record_typed_by_hand_leaves_no_trace(self):
        self.assertIsNone(trace(SALT, [row(NAS, node=NAS, macs=[])], (), 1.0))
        kept = item(row(NAS, node=NAS, device="device"), row("report"), keys={"probe"})
        self.assertEqual(len(kept["keys"]), 3, "its device, its report and its probe; never its former record")

    def test_a_stored_trace_is_read_field_by_field(self):
        self.assertEqual(decode_trace({**item(), "later": 1}), item())
        for damaged in (None, [], {}, {**item(), "keys": "device"}, {**item(), "macs": [1]}, {**item(), "at": "now"},
                        {**item(), "at": True}, {**item(), "at": float("nan")}, {**item(), "at": 10**400}):
            self.assertIsNone(decode_trace(damaged))


class InventoryTests(TestCase):
    """The rows of real inventory readings, with a registry device that has a tracker."""

    def setUp(self):
        self.tracker = Obj(entity_id="device_tracker.phone", unique_id="phone", platform="tplink_router", disabled_by=None,
                           device_id="phone", domain="device_tracker", original_device_class=None, device_class=None)
        self.device = Obj(id="phone", name="Old phone", name_by_user=None, disabled_by=None, identifiers=set(),
                          connections={("mac", MACS["phone"])}, manufacturer=None, model=None, configuration_url=None,
                          entry_type=None, config_entries=set())
        self.states = {}
        self.monitor = Obj(removed=[])
        self.addresses = Obj(swept=frozenset())
        self.entry = Obj(entry_id=SALT, data={"nodes": []}, options={}, runtime_data=Obj(inventory_monitor=self.monitor, address_monitor=self.addresses))
        self.hass = Obj(config=Obj(components=set()), states=Obj(get=self.states.get))
        self.enterContext(patch.object(network_inventory.dr, "async_get", return_value=Obj(devices=[self.device], child_devices=[])))
        self.enterContext(patch.object(network_inventory.er, "async_get", return_value=Obj(entities={}, async_get=lambda key: None)))
        self.enterContext(patch.object(network_inventory.er, "async_entries_for_device", return_value=[self.tracker]))

    def test_what_sees_a_device_now(self):
        for state, attributes, expected in (("home", {"source_type": "router"}, ["tplink_router"]),
                                            ("not_home", {"source_type": "router"}, []),
                                            ("unavailable", {"source_type": "router"}, []),
                                            ("home", {"source_type": "gps"}, [])):
            self.states["device_tracker.phone"] = State("device_tracker.phone", state, attributes)
            self.assertEqual(inventory_rows(self.hass, self.entry)["phone"]["seen_now"], expected, (state, attributes))
        neighbour = [(MACS["phone"], "192.0.2.41")]
        self.assertEqual(inventory_rows(self.hass, self.entry, neighbour)["phone"]["seen_now"], [],
                         "a cached neighbour is not a device that answers")
        self.addresses.swept = frozenset({"192.0.2.41"})
        self.assertEqual(inventory_rows(self.hass, self.entry, neighbour)["phone"]["seen_now"], ["arp"],
                         "an address the sweep asked and that is still resolved answers now")

    def test_a_removed_device_stays_out_of_every_view_until_something_sees_it(self):
        self.states["device_tracker.phone"] = State("device_tracker.phone", "not_home", {"source_type": "router"})
        listed = preview(self.hass, self.entry, [(MACS["phone"], "192.0.2.41")])
        self.monitor.removed = [item({**listed["rows"][0], "reports": []})]
        view = preview(self.hass, self.entry, [(MACS["phone"], "192.0.2.41")])
        self.assertEqual((view["rows"], [row["key"] for row in view["set_aside"]]), ([], ["phone"]))
        self.assertNotIn("set_aside", presentation(view), "the rows set aside never leave the backend")
        self.states["device_tracker.phone"] = State("device_tracker.phone", "home", {"source_type": "router"})
        self.assertEqual([row["key"] for row in preview(self.hass, self.entry)["rows"]], ["phone"])

    def test_a_router_tracker_without_a_device_brings_a_removed_device_back(self):
        """Some router integrations publish their clients without a device: they see them all the same."""
        lone = Obj(entity_id="device_tracker.lone", unique_id="lone", platform="tplink_router", device_id=None, disabled_by=None)
        neighbour = [(MACS["tablet"], "192.0.2.42")]
        with patch.object(network_inventory.er, "async_get", return_value=Obj(entities={"lone": lone}, async_get=lambda key: None)):
            self.states["device_tracker.lone"] = State("device_tracker.lone", "not_home", {"source_type": "router", "mac": MACS["tablet"].upper()})
            key = "mac:" + MACS["tablet"]
            self.monitor.removed = [item({**inventory_rows(self.hass, self.entry, neighbour)[key], "reports": []})]
            self.assertNotIn(key, inventory_rows(self.hass, self.entry, neighbour))
            for state, attributes, seen in (("home", {"source_type": "gps", "mac": MACS["tablet"]}, False), ("home", {"source_type": "router"}, False),
                                            ("home", {"source_type": "router", "mac": "nothing"}, False),
                                            ("home", {"source_type": "router", "mac": MACS["tablet"].upper()}, True)):
                self.states["device_tracker.lone"] = State("device_tracker.lone", state, attributes)
                self.assertEqual(key in inventory_rows(self.hass, self.entry, neighbour), seen, attributes)
            self.entry.options = {"disabled_network_sources": ["tplink_router"]}
            self.assertNotIn(key, inventory_rows(self.hass, self.entry, neighbour), "a source turned off sees nothing")

    def test_a_removed_report_is_not_attached_again_by_its_address(self):
        """An administrator had said it is another device than the equipment of the same address, then removed it."""
        self.states["device_tracker.phone"] = State("device_tracker.phone", "not_home", {"source_type": "router"})
        self.entry.data = {"nodes": [{"node_id": NAS, "name": "NAS", "mac_addresses": [MACS["phone"]]}]}
        self.assertEqual(list(inventory_rows(self.hass, self.entry)), [NAS], "a new report of that address is attached")
        self.monitor.removed = [trace(SALT, [row("phone", device="phone", macs=[MACS["phone"]])], (), 100.0, {MACS["phone"]})]
        aside = []
        rows = inventory_rows(self.hass, self.entry, (), aside)
        self.assertEqual((list(rows), [found["key"] for found in aside], rows[NAS]["trackers"]), ([NAS], ["phone"], []))

    def test_a_retained_listener_tracker_brings_nothing_back_until_the_client_is_heard(self):
        """A listener's discovery message stays on the broker long after the client left."""
        heard = [("device_tracker.hnc", MACS["tablet"], False)]
        with patch.object(network_inventory, "_heard_clients", side_effect=lambda *args: heard):
            before = inventory_rows(self.hass, self.entry)["mac:" + MACS["tablet"]]
            self.monitor.removed = [item({**before, "reports": []})]
            self.assertNotIn("mac:" + MACS["tablet"], inventory_rows(self.hass, self.entry))
            heard[0] = ("device_tracker.hnc", MACS["tablet"], True)
            self.assertEqual(inventory_rows(self.hass, self.entry)["mac:" + MACS["tablet"]]["seen_now"], ["wifi_listener"])


class MonitorTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.hass = MagicMock()
        self.hass.async_add_executor_job = AsyncMock(return_value=[])
        self.store = AsyncMock()
        self.store.async_load.return_value = None
        self.store.async_delay_save = MagicMock()
        self.rows = [row("phone", device="phone", name="Old phone", policy="review", sources=["registry"], macs=[MACS["phone"]])]
        self.aside = []
        self.enterContext(patch.object(inventory_monitor, "history_store", return_value=self.store))
        self.enterContext(patch.object(inventory_monitor, "preview", side_effect=lambda *args: {
            "rows": self.rows, "set_aside": self.aside, "arp_available": True}))
        self.enterContext(patch.object(inventory_monitor, "presentation", side_effect=lambda snapshot: snapshot))
        self.enterContext(patch.object(inventory_monitor.dr, "async_get", return_value=Obj(devices=[Obj(id="phone")], child_devices=[])))
        self.trace = item(self.rows[0])

    def monitor(self, **options):
        return InventoryMonitor(self.hass, Obj(entry_id=SALT, options={"discovery_events": True, **options}))

    async def test_a_device_that_comes_back_goes_through_the_discovery_again(self):
        target = self.monitor()
        await target.scan()
        await target.erase({"phone"}, {MACS["phone"]}, [self.trace])
        self.aside[:], self.rows[:] = self.rows[:], []
        await target.scan()
        self.assertEqual(target.removed, [self.trace])
        stored = self.store.async_save.call_args.args[0]
        for told in ("Old phone", "'phone'", MACS["phone"]):
            self.assertNotIn(told, str(stored), "nothing of the device can be read any more")
        self.store.async_load.return_value = stored
        target = self.monitor()
        await target.restore()
        self.assertEqual(target.removed, [self.trace], "kept across a restart")
        self.hass.bus.async_fire.reset_mock()
        self.rows[:], self.aside[:] = [{**self.aside[0], "seen_now": ["tplink_router"]}], []
        await target.scan()
        self.assertEqual(target.removed, [])
        self.assertEqual([call.args[0] for call in self.hass.bus.async_fire.call_args_list], ["ha_network_center_device_discovered"])

    async def test_a_device_still_connected_is_discovered_again_at_the_next_scan(self):
        target = self.monitor()
        await target.scan()
        await target.erase({"phone"}, {MACS["phone"]}, [])
        self.hass.bus.async_fire.reset_mock()
        await target.scan()
        self.assertEqual([call.args[0] for call in self.hass.bus.async_fire.call_args_list], ["ha_network_center_device_discovered"])

    async def test_the_days_and_what_waits_to_be_told_lose_the_device(self):
        target = self.monitor()
        day = {"at": "2026-01-02T10:00:00+00:00", "devices": {"phone": {}, "kept": {}}, "coverage": {"phone": {}},
               "findings": {"a": {"key": "phone"}, "b": {"key": "kept"}}}
        target.days = {"2026-01-02": day}
        target.addresses = {"phone": "192.0.2.41", "kept": "192.0.2.42"}
        event = {"kind": "device_discovered", "id": "1", "key": "phone", "name": "Old phone", "sources": [], "node_id": None}
        both = {"kind": "notification", "id": "2", "phase": "ready", "names": ["Old phone", "Kept"], "devices": [{"key": "phone"}, {"key": "kept"}]}
        alone = {"kind": "notification", "id": "3", "phase": "ready", "names": ["Old phone"], "devices": [{"key": "phone"}]}
        names = {"kind": "notification", "id": "4", "phase": "ready", "names": ["Someone"]}
        target.outputs, target.found = [event, both, alone, names], {"3": [{}]}
        await target.erase({"phone"}, set(), [])
        self.assertEqual(target.days["2026-01-02"], {**day, "devices": {"kept": {}}, "coverage": {}, "findings": {"b": {"key": "kept"}}})
        self.assertEqual(target.addresses, {"kept": "192.0.2.42"})
        self.assertEqual(target.outputs, [{**both, "names": ["Kept"], "devices": [{"key": "kept"}]}, names])
        self.assertEqual(target.found, {})

    async def test_a_removal_before_the_first_scan_keeps_the_silent_baseline(self):
        target = self.monitor()
        await target.erase({"device"}, set(), [item()])
        stored = self.store.async_save.call_args.args[0]
        self.assertIsNone(stored["seen"])
        self.store.async_load.return_value = {**stored, "removed": [*stored["removed"], {"keys": 1}]}
        target = self.monitor()
        with self.assertLogs(inventory_monitor.__name__, "WARNING") as logs:
            await target.restore()
        self.assertEqual((target.removed, target.seen, len(logs.records)), ([item()], None, 1), "a damaged trace is set aside alone")
        await target.scan()
        self.hass.bus.async_fire.assert_not_called()

    async def test_a_store_that_cannot_be_written_does_not_undo_a_removal(self):
        target = self.monitor()
        await target.scan()
        self.store.async_save.side_effect = OSError("synthetic private path")
        with self.assertLogs(inventory_monitor.__name__, "WARNING") as logs:
            await target.erase({"phone"}, {MACS["phone"]}, [self.trace])
        self.assertNotIn("private", logs.output[0])
        self.store.async_save.side_effect = None
        self.aside[:], self.rows[:] = self.rows[:], []
        await target.scan()
        self.assertEqual(self.store.async_save.call_args.args[0]["removed"], [self.trace], "the next pass writes it")

    async def test_an_address_reading_ends_the_traces_that_are_no_longer_needed(self):
        target = self.monitor()
        await target.follow_removed({"rows": [], "set_aside": [], "arp_available": True})
        self.store.async_save.assert_not_called()
        cached, other = row(ip_sources={"192.0.2.5": ["arp"]}), row("other", macs=[])
        target.removed = [item(cached), item(other)]
        await target.follow_removed({"rows": [], "set_aside": [row(), other], "arp_available": False})
        self.store.async_save.assert_not_called()
        await target.follow_removed({"rows": [{**other, "seen_now": ["nmap_tracker"]}], "set_aside": [row()], "arp_available": True})
        self.assertEqual(target.removed, [item()])
        self.store.async_save.assert_awaited_once()


    async def test_what_the_broker_could_not_clear_is_tried_again_at_the_next_readings(self):
        target = self.monitor()
        target.entry.data = {"nodes": [{"node_id": NAS, "mac_addresses": [MACS["nas"]]}]}
        await target.forget_later([MACS["nas"], MACS["phone"]])
        stored = self.store.async_save.call_args.args[0]
        self.assertEqual(stored["to_forget"], [MACS["nas"], MACS["phone"]])
        self.store.async_load.return_value = {**stored, "to_forget": [*stored["to_forget"], 5, "phone"]}
        again = self.monitor()
        again.entry.data = target.entry.data
        await again.restore()
        self.assertEqual(again.to_forget, {MACS["nas"], MACS["phone"]}, "kept across a restart, what is no address set aside")
        reading = {"rows": [], "set_aside": [], "arp_available": True}
        with patch.object(inventory_monitor, "forget_clients", AsyncMock(return_value=False)) as clear:
            await again.follow_removed(reading)
            self.assertEqual(again.to_forget, {MACS["nas"], MACS["phone"]})
            clear.return_value = True
            await again.follow_removed(reading)
            clear.assert_awaited_with(self.hass, {MACS["phone"]})
            await again.follow_removed(reading)
        self.assertEqual(clear.await_count, 2, "nothing is left to clear, and a device added again keeps its listener's messages")
        self.assertNotIn("to_forget", self.store.async_save.call_args.args[0])


class ListenerTests(IsolatedAsyncioTestCase):
    """What the Wi-Fi listeners hold of a removed client on the broker."""
    LISTENER, OTHER = "020000005301", "020000005302"

    def setUp(self):
        def tracker(listener, mac, platform="mqtt"):
            return Obj(platform=platform, unique_id=f"hnc_listener_{listener}_client_{mac.replace(':', '')}", disabled_by=None)
        entries = [tracker(self.LISTENER, MACS["phone"]), tracker(self.LISTENER, MACS["tablet"]), tracker(self.OTHER, MACS["phone"]),
                   tracker("elsewhere", MACS["phone"]), Obj(platform="mqtt", unique_id="shelly-" + MACS["phone"], disabled_by=None)]
        self.enterContext(patch.object(listener_forget.er, "async_get", return_value=Obj(entities=dict(enumerate(entries)))))
        self.hass = MagicMock()
        self.hass.config_entries.async_entries.return_value = [Obj(options={"discovery_prefix": "ha"})]
        self.hass.services.async_call = AsyncMock()

    async def test_each_listener_forgets_the_client_and_its_messages_are_cleared(self):
        self.assertTrue(await listener_forget.forget_clients(self.hass, {MACS["phone"], MACS["nas"]}))
        sent = [call.args[2] for call in self.hass.services.async_call.call_args_list]
        phone = MACS["phone"].replace(":", "")
        for listener in (self.LISTENER, self.OTHER):
            root = f"ha_network_center/listener/{listener}"
            mine = [message for message in sent if listener in message["topic"]]
            # Forgotten last: a client still there is announced again at once, and nothing clears that announcement.
            self.assertEqual([(message["topic"], message["payload"], message["retain"]) for message in mine], [
                (f"ha/device_tracker/hnc_listener_{listener}/client_{phone}/config", "", True),
                (f"{root}/client/{phone}/state", "", True), (f"{root}/client/{phone}/attributes", "", True),
                (f"{root}/forget/set", phone, False)])
        self.assertEqual(len(sent), 8, "nothing else on the broker is touched")

    async def test_a_device_no_listener_announced_writes_nothing(self):
        self.assertTrue(await listener_forget.forget_clients(self.hass, {MACS["nas"]}))
        self.hass.services.async_call.assert_not_called()

    async def test_a_broker_out_of_reach_is_said_and_undoes_nothing(self):
        self.hass.services.async_call.side_effect = RuntimeError("synthetic private text")
        with self.assertLogs(listener_forget.__name__, "WARNING") as logs:
            self.assertFalse(await listener_forget.forget_clients(self.hass, {MACS["phone"]}))
        self.assertNotIn("private", logs.output[0])
        self.assertNotIn(MACS["phone"], logs.output[0])


class IncidentTests(TestCase):
    def test_the_incidents_an_equipment_caused_go_with_it(self):
        with patch("custom_components.ha_network_center.storage.incident_journal.Store"):
            journal = IncidentJournal(MagicMock(), "synthetic")
        nas, phone = UUID(NAS), UUID(PHONE)
        journal.active = {nas: Obj(cause=nas), phone: Obj(cause=phone)}
        journal.resolved = [Obj(cause=nas, resolved_at=50.0), Obj(cause=phone, resolved_at=60.0)]
        journal.forget({nas})
        self.assertEqual([incident.cause for incident in journal.resolved], [phone])
        # The refresh that follows ends the open incident of the record that left: it is told, not kept.
        journal.update({phone: Obj(cause=phone)}, [Obj(cause=nas, resolved_at=100.0)], 100.0)
        self.assertEqual(([incident.cause for incident in journal.resolved], journal.forgotten), ([phone], set()))
        journal.update({}, [Obj(cause=nas, resolved_at=110.0)], 110.0)
        self.assertEqual([incident.cause for incident in journal.resolved], [phone, nas], "a record imported again is followed again")

    def test_two_removals_before_a_refresh_both_take_their_open_incident(self):
        with patch("custom_components.ha_network_center.storage.incident_journal.Store"):
            journal = IncidentJournal(MagicMock(), "synthetic")
        nas, phone = UUID(NAS), UUID(PHONE)
        journal.active = {nas: Obj(cause=nas), phone: Obj(cause=phone)}
        journal.forget({nas})
        journal.forget({phone})
        journal.update({}, [Obj(cause=nas, resolved_at=100.0), Obj(cause=phone, resolved_at=100.0)], 100.0)
        self.assertEqual((journal.resolved, journal.forgotten), ([], set()))


class CommandTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.rows = [self.row(record["node_id"], record["name"], node=record["node_id"], macs=record.get("mac_addresses", []), sources=["topology", "arp"],
                              policy="supervise") for record in records()]
        self.rows.append(self.row("stray", "Stray plug", macs=["02:00:00:00:00:09"], device="stray", ips=["192.0.2.58"]))
        self.enterContext(patch.object(removal, "preview"))
        self.enterContext(patch.object(removal, "presentation", side_effect=lambda *args, **kwargs: {"rows": self.rows}))
        self.enterContext(patch.object(removal, "source_devices", return_value=set()))
        self.enterContext(patch.object(removal.dr, "async_get", return_value=Obj(
            async_get=lambda key: Obj(id=key) if key == "stray" else None)))
        self.enterContext(patch.object(removal.er, "async_get", return_value=Obj()))
        self.backups = {name: Obj(async_load=AsyncMock(return_value=None), async_save=AsyncMock()) for name in ("import_backup", "recovery_store")}
        for name, store in self.backups.items():
            self.enterContext(patch.object(removal, name, return_value=store))
        self.dismissed = self.enterContext(patch.object(removal.persistent_notification, "async_dismiss"))
        self.enterContext(patch.object(removal.er, "async_entries_for_device", return_value=[Obj(platform="mqtt")]))
        self.uses = self.enterContext(patch.object(commands, "uses", AsyncMock(return_value={})))
        self.journal = self.enterContext(patch.object(commands, "record_change"))
        self.monitor = MagicMock(removed=[])
        # The Wi-Fi listeners and the agents, told to erase the device.
        self.listeners = self.monitor.forget_heard = AsyncMock(return_value=True)
        self.monitor.lock, self.monitor.keep_erased, self.monitor.forget_later = inventory_monitor.Lock(), AsyncMock(), AsyncMock()
        self.nodes = [{"node_id": NAS, "own_status": "online"}, {"node_id": TABLET, "detected_link": "wifi"}]
        self.runtime = MagicMock(entry_id="test", snapshot={"nodes": self.nodes}, inventory_monitor=self.monitor, address_findings={
            "stale_ignored": [{"node_id": NAS}, {"node_id": PHONE}], "address_gaps": [{"source": "x", "node_ids": [NAS, ROUTER]}, {"source": "y", "node_ids": [NAS]}]})
        self.runtime.import_lock.locked.return_value = False
        self.runtime.address_monitor.forget = AsyncMock()
        self.entry = Obj(entry_id="test", state=ConfigEntryState.LOADED, runtime_data=self.runtime,
                         data={"nodes": records(), "observer_node_id": NAS},
                         options={"alert_rules": {f"device:{NAS}": {}, f"network:{ROUTER}": {}, f"label:{NAS}": {}},
                                  "agents": {"02005e00aa01": {"functions": ["ping"], "followed": [POINT, NAS]}},
                                  "listener_radios": {"020000005301": BSSID}, "merged_node_aliases": {"former": ROUTER, "older": NAS}, "identity_profiles": {NAS: {}, PHONE: {}},
                                  "inventory_report_reviews": {"stray": {}, "kept": {}}, "discovery_excluded_devices": ["stray"],
                                  "access_points_left": [[ROUTER, "fritz.box"], [POINT, "attic"]]})
        self.hass = MagicMock()
        self.hass.async_add_executor_job = AsyncMock(return_value=[])
        self.hass.config_entries.async_entries.return_value = [self.entry]
        self.hass.config_entries.async_update_entry.side_effect = self.write
        self.target = MagicMock()

    @staticmethod
    def row(key, name, **values):
        return {**row(key), "name": name, "policy": "review", "sources": [], **values}

    def write(self, entry, data, options):
        entry.data, entry.options = data, options

    async def call(self, command, **message):
        self.target.reset_mock()
        await command.__wrapped__.__wrapped__(self.hass, self.target, {"id": 1, "node_ids": [], "keys": [], **message})
        return self.target.send_error.call_args.args[1] if self.target.send_error.called else self.target.send_result.call_args.args[1]

    async def test_the_preview_names_what_goes_and_everything_below(self):
        answer = await self.call(commands.removal_preview, node_ids=[POINT])
        device = answer["devices"][0]
        self.assertEqual((device["name"], device["bssids"], device["alert_rules"], device["seen"]), ("Hall access point", 1, 0, []))
        self.assertEqual([(item["name"], item["depth"], item["wireless"], item["seen"]) for item in answer["branch"]],
                         [("Office switch", 1, False, []), ("NAS", 2, False, ["supervision"]), ("Phone", 1, True, []), ("Tablet", 1, True, [])])
        nas = answer["branch"][1]
        self.assertEqual((nas["alert_rules"], nas["observer"]), (1, True))
        self.assertEqual((answer["parents"], answer["parent"]), ([ROUTER], ROUTER))
        alone = await self.call(commands.removal_preview, node_ids=[NAS])
        self.assertEqual((alone["branch"], alone["parents"]), ([], []))
        self.assertEqual([sorted(call.args[2]) for call in self.uses.await_args_list],
                         [[POINT], sorted([POINT, SWITCH, NAS, PHONE, TABLET]), [NAS]],
                         "what uses the entities is read for the equipment alone, then with its branch")
        self.assertEqual((answer["uses"], answer["branch_uses"], "branch_uses" in alone), ({}, {}, False))
        found = await self.call(commands.removal_preview, keys=["stray"])
        self.assertEqual((found["devices"][0]["mqtt"], found["devices"][0]["device_id"]), (True, "stray"))
        self.hass.config_entries.async_update_entry.assert_not_called()

    async def test_a_request_that_cannot_be_met_writes_nothing(self):
        token = (await self.call(commands.removal_preview, node_ids=[POINT]))["token"]
        stray = (await self.call(commands.removal_preview, keys=["stray"]))["token"]
        refused = [({"token": token}, "invalid_format"),
                   ({"node_ids": [str(UUID(int=99))], "token": token}, "not_found"),
                   ({"keys": [NAS], "token": token}, "not_found"),
                   ({"node_ids": [POINT], "token": token}, "invalid_format"),
                   ({"node_ids": [POINT], "token": "older", "branch": "remove"}, "settings_changed"),
                   ({"node_ids": [POINT], "token": token, "branch": "attach", "parent_id": NAS}, "invalid_placement")]
        for message, code in refused:
            self.assertEqual(await self.call(commands.remove_equipment, **message), code, message)
        self.rows[-1]["seen_now"] = ["wifi_listener"]
        self.assertEqual(await self.call(commands.remove_equipment, keys=["stray"], token=stray), "still_seen")
        self.rows[-1]["seen_now"] = []
        self.runtime.import_lock.locked.return_value = True
        self.assertEqual(await self.call(commands.remove_equipment, keys=["stray"], token=stray), "settings_changed")
        self.entry.state = ConfigEntryState.NOT_LOADED
        self.assertEqual(await self.call(commands.remove_equipment, keys=["stray"], token=stray), "not_loaded")
        self.hass.config_entries.async_update_entry.assert_not_called()
        self.monitor.forget.assert_not_called()
        self.journal.assert_not_called()

    async def test_an_equipment_only_its_own_probe_sees_does_not_come_back(self):
        """A record typed by hand and pinged: once it is gone, nothing names it any more."""
        self.rows[3]["sources"] = ["topology"]
        answer = await self.call(commands.removal_preview, node_ids=[NAS])
        self.assertEqual((answer["devices"][0]["seen"], answer["devices"][0]["returns"]), (["supervision"], False))
        self.assertEqual(await self.call(commands.remove_equipment, node_ids=[NAS], token=answer["token"]), {"removed": 1, "returning": 0})
        self.assertEqual(len(self.monitor.forget.call_args.args[2]), 1, "it is not discovered again by itself")

    async def test_a_router_says_what_leaves_its_network(self):
        self.entry.data["nodes"][0]["dhcp_range"] = ["192.168.50.100", "192.168.50.200"]
        self.entry.data["nodes"][4] |= {"tracker_router_id": ROUTER, "assigned_router_id": ROUTER}
        device = (await self.call(commands.removal_preview, node_ids=[ROUTER]))["devices"][0]
        self.assertEqual((device["network"], device["ranges"], device["alert_rules"]), (1, True, 1))

    async def test_the_equipment_below_is_attached_elsewhere(self):
        token = (await self.call(commands.removal_preview, node_ids=[POINT]))["token"]
        answer = await self.call(commands.remove_equipment, node_ids=[POINT], token=token, branch="attach", parent_id=ROUTER)
        self.assertEqual(answer, {"removed": 1, "returning": 0})
        self.assertEqual([node["node_id"] for node in self.entry.data["nodes"]], [ROUTER, SWITCH, NAS, PHONE, TABLET])
        self.assertEqual({node.get("parent_id") for node in self.entry.data["nodes"][1:]}, {ROUTER, SWITCH})
        self.assertEqual((self.entry.data["observer_node_id"], self.entry.options["identity_profiles"]), (NAS, {NAS: {}, PHONE: {}}))
        told = self.journal.call_args
        self.assertEqual((told.args[2], told.kwargs["count"], told.kwargs["facts"], told.kwargs["after"]),
                         ("equipment_removed", 4, {"branch": "attach"}, "Router"))
        keys, macs, traces = self.monitor.forget.call_args.args
        self.assertEqual((keys, macs, len(traces)), ({POINT}, {MACS["point"]}, 1))
        self.listeners.assert_awaited_once_with({MACS["point"]})
        self.assertEqual(self.entry.options["listener_radios"], {}, "the radio a listener followed went with its access point")
        self.assertEqual(self.entry.options["agents"], {"02005e00aa01": {"functions": ["ping"], "followed": [NAS]}}, "an agent follows it no more")
        # The BSSIDs go with the access point: the Wi-Fi listeners are given none of them any more.
        self.assertEqual(given_bssids(parse_nodes(records()), (5.0,))[0], [BSSID.replace(":", "")])
        self.assertEqual(given_bssids(self.runtime.update_topology.call_args.args[0], (5.0,))[0], [])

    async def test_a_whole_branch_goes_in_one_write(self):
        token = (await self.call(commands.removal_preview, node_ids=[POINT]))["token"]
        answer = await self.call(commands.remove_equipment, node_ids=[POINT], token=token, branch="remove")
        self.assertEqual(answer, {"removed": 5, "returning": 1})
        self.assertEqual(setting_changes(self.runtime.settings_seen, watched(self.entry.options, self.entry.data)), [],
                         "the rules and the observer that go with it are told by the removal alone")
        self.assertEqual([node["node_id"] for node in self.entry.data["nodes"]], [ROUTER])
        self.assertIsNone(self.entry.data["observer_node_id"])
        self.assertEqual(self.entry.options["identity_profiles"], {})
        self.hass.config_entries.async_update_entry.assert_called_once()
        keys, macs, traces = self.monitor.forget.call_args.args
        self.assertEqual((keys, macs), ({POINT, SWITCH, NAS, PHONE, TABLET}, set(MACS.values())), "one that answers is erased like the others")
        self.assertEqual(len(traces), 3, "and leaves no trace: it is discovered again at once")
        self.assertEqual(self.entry.options["alert_rules"], {f"network:{ROUTER}": {}, f"label:{NAS}": {}})
        self.assertEqual(self.entry.options["merged_node_aliases"], {"former": ROUTER})
        self.assertEqual(self.entry.options["access_points_left"], [[ROUTER, "fritz.box"]])
        self.runtime.journal.forget.assert_called_once_with({UUID(key) for key in keys})
        dismissed = {call.args[1] for call in self.dismissed.call_args_list}
        for shown in ("address_test_{}", "connected_test_{}"):
            self.assertIn("ha_network_center_" + shown.format(NAS), dismissed)
        today = dt_util.now().date().isoformat()
        self.assertIn(f"ha_network_center_test_device:{NAS}_{today}", dismissed, "the daily summary of its own rule")
        self.runtime.forget_removed.assert_called_once_with()
        self.runtime.publish_fields.assert_called_once_with(address_findings={"stale_ignored": [], "address_gaps": [{"source": "x", "node_ids": [ROUTER]}]})
        self.assertEqual((self.journal.call_args.kwargs["count"], self.journal.call_args.kwargs["after"]), (4, None))

    async def from_the_device_page(self, *identifiers):
        return await device_removal.remove_from_device_page(
            self.hass, self.entry, Obj(identifiers={("ha_network_center", identifier) for identifier in identifiers}))

    async def test_the_page_of_a_device_removes_the_equipment_it_stands_for(self):
        self.runtime.node_entities.wait = AsyncMock()
        self.assertTrue(await self.from_the_device_page(f"test_{TABLET}"))
        self.assertNotIn(TABLET, [node["node_id"] for node in self.entry.data["nodes"]])
        self.monitor.forget.assert_called_once()
        self.listeners.assert_awaited_once_with({MACS["tablet"]})
        self.runtime.node_entities.wait.assert_awaited_once_with()
        told = self.journal.call_args
        self.assertEqual((told.args[2], told.kwargs["key"], told.kwargs["sources"], told.kwargs["facts"]),
                         ("equipment_removed", TABLET, ["registry"], None), "the Journal says it came from Home Assistant")
        # Its record is gone already: Home Assistant only has its device left to remove.
        self.journal.reset_mock()
        self.assertTrue(await self.from_the_device_page(f"test_{TABLET}"))
        self.journal.assert_not_called()

    async def test_the_page_of_a_device_refuses_what_only_the_panel_can_ask(self):
        """Home Assistant asks for a mere confirmation: what others depend on is removed in the panel."""
        words = {f"component.ha_network_center.exceptions.remove_device_{reason}.message": reason for reason in ("network", "busy", "needed")}
        self.enterContext(patch.object(device_removal, "async_get_translations", AsyncMock(return_value=words)))
        before = self.entry.data

        async def refused(identifier):
            with self.assertLogs(device_removal._LOGGER, "WARNING") as logs, self.assertRaises(HomeAssistantError) as raised:
                await self.from_the_device_page(identifier)
            self.assertFalse([name for name in ("Router", "NAS", "Tablet", TABLET, NAS) if name in f"{raised.exception}{logs.output}"])
            return str(raised.exception)
        # The device of the whole network, an equipment that carries others, the point the network is watched from.
        self.assertEqual([await refused(name) for name in ("test", f"test_{POINT}", f"test_{NAS}")], ["network", "needed", "needed"])
        self.entry.data = {**before, "nodes": [node if node["node_id"] != TABLET else {**node, "parent_id": None, "assigned_router_id": SWITCH}
                                               for node in before["nodes"] if node["node_id"] != NAS]}
        self.assertEqual(await refused(f"test_{SWITCH}"), "needed", "others are on its network")
        self.entry.data = before
        self.runtime.import_lock.locked.return_value = True
        self.assertEqual(await refused(f"test_{TABLET}"), "busy")
        self.assertEqual(self.entry.data, before)
        self.monitor.forget.assert_not_called()
        self.journal.assert_not_called()
        self.entry.state = ConfigEntryState.NOT_LOADED
        self.assertFalse(await self.from_the_device_page(f"test_{TABLET}"), "nothing is removed while the integration is not loaded")

    async def test_a_discovered_device_goes_with_its_decisions(self):
        token = (await self.call(commands.removal_preview, keys=["stray"]))["token"]
        self.assertEqual(await self.call(commands.remove_equipment, keys=["stray"], token=token), {"removed": 1, "returning": 0})
        self.assertEqual((self.entry.options["inventory_report_reviews"], self.entry.options["discovery_excluded_devices"]), ({"kept": {}}, []))
        self.assertEqual(len(self.entry.data["nodes"]), 6)
        self.runtime.update_topology.assert_not_called()
        self.runtime.address_monitor.forget.assert_awaited_once_with([], [["02:00:00:00:00:09"]], {"192.0.2.58"})
        self.assertEqual(self.journal.call_args.kwargs["key"], "stray")

    async def test_a_broker_out_of_reach_is_told_with_the_removal(self):
        self.listeners.return_value = False
        token = (await self.call(commands.removal_preview, keys=["stray"]))["token"]
        self.assertEqual(await self.call(commands.remove_equipment, keys=["stray"], token=token),
                         {"removed": 1, "returning": 0, "broker_failed": True})
        self.monitor.forget_later.assert_awaited_once_with({"02:00:00:00:00:09"})

    async def test_a_radio_declared_by_its_name_alone_does_not_stop_a_removal(self):
        """A network without a BSSID, in either form of the declaration, once made every removal fail."""
        by_name = {"band_ghz": 5, "networks": [{"ssid": "Demo"}, {"ssid": "Guests", "bssid": BSSID}]}
        for declared in ({"wifi_radios": [by_name]}, {"broadcast_ssids": "Demo"}, {"wifi_radios": [{"band_ghz": 5, "networks": []}]}):
            nodes = [{**record, "wifi_radios": None, **declared} if record["node_id"] == POINT else record for record in records()]
            self.entry.data = {"nodes": [{key: value for key, value in record.items() if value is not None} for record in nodes], "observer_node_id": None}
            token = (await self.call(commands.removal_preview, node_ids=[NAS]))["token"]
            self.assertEqual(await self.call(commands.remove_equipment, node_ids=[NAS], token=token), {"removed": 1, "returning": 1}, declared)

    async def test_an_address_an_equipment_that_stays_declares_is_left_alone(self):
        self.rows[-1]["macs"] = [MACS["phone"], "02:00:00:00:00:09"]
        token = (await self.call(commands.removal_preview, keys=["stray"]))["token"]
        await self.call(commands.remove_equipment, keys=["stray"], token=token)
        self.listeners.assert_awaited_once_with({"02:00:00:00:00:09"})
        self.assertEqual(self.monitor.forget.call_args.args[1], {"02:00:00:00:00:09"})
        self.assertEqual(len(self.monitor.forget.call_args.args[2][0]["macs"]), 1)

    async def test_the_recovery_copies_lose_the_device_too(self):
        """Before the last import the device was known under another identifier: its MAC address tells it."""
        async def run(job, *args):
            return job(*args)
        self.hass.async_add_executor_job.side_effect = run
        before = [{**record, "node_id": str(UUID(int=77))} if record["node_id"] == NAS else record for record in records()]
        graph = {"schema_version": 1, "nodes": [*before, {"node_id": str(UUID(int=78)), "name": "Camera", "parent_id": str(UUID(int=77))}],
                 "observer_node_id": str(UUID(int=77))}
        self.backups["import_backup"].async_load.return_value = graph
        self.backups["recovery_store"].async_load.return_value = {"backup_version": 1, "topology": graph, "supervision": {
            "alert_rules": {f"device:{UUID(int=77)}": {}, f"device:{PHONE}": {}}, "wan_connectivity_max_age": 300}}
        with patch.object(removal, "read_neighbors", AsyncMock(return_value=())), patch.object(commands, "read_neighbors", AsyncMock(return_value=())):
            token = (await self.call(commands.removal_preview, node_ids=[NAS]))["token"]
            await self.call(commands.remove_equipment, node_ids=[NAS], token=token)
        saved = self.backups["import_backup"].async_save.await_args.args[0]
        self.assertNotIn(MACS["nas"], str(saved))
        self.assertEqual((saved["nodes"][-1]["parent_id"], saved["observer_node_id"]), (SWITCH, None), "what it carried goes under the record above it")
        full = self.backups["recovery_store"].async_save.await_args.args[0]
        self.assertEqual((full["topology"], full["supervision"]), (saved, {"alert_rules": {f"device:{PHONE}": {}}, "wan_connectivity_max_age": 300,
                                                                          }))
        self.backups["recovery_store"].async_load.side_effect = OSError
        with self.assertLogs(removal._LOGGER, "WARNING") as logs:
            await removal._forget_in_backups(self.hass, "test", [PHONE], ())
        self.assertIn("error=OSError", logs.output[0])
