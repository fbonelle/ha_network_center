"""Address following, address sources, the address sweep and the reported hardware identity."""
import unittest
from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from custom_components.ha_network_center import addresses
from custom_components.ha_network_center.addresses import (
    SWEEP_LIMIT, AddressMonitor, followed_addresses, reported_hostname, reported_identity, sweep_targets,
)
from custom_components.ha_network_center.config_flow import _normalized_macs
from custom_components.ha_network_center.discovery import declared_addresses, interface_ip_sensor
from custom_components.ha_network_center.equipment_edits import edited_record
from custom_components.ha_network_center.models import named_by_mac
from custom_components.ha_network_center.network_inventory import (
    DEVICE, LAST_KNOWN, MONITOR, NETWORK, PAGE, preview, private_ipv4,
)

MAC = "02:00:00:00:00:01"
OTHER = "02:00:00:00:00:02"


def row(key, ips=(), rank=NETWORK, sources=("arp",), node=True, **extra):
    """An inventory row as the inventory presents it, with one directness for all its addresses."""
    return {"key": key, "node": key if node else None, "policy": "supervise" if node else "review", "macs": [],
            "reports": [], "ips": list(ips), "ip_rank": {ip: rank for ip in ips},
            "ip_sources": {ip: list(sources) for ip in ips}, "identity": [], "conflict": False, **extra}


class SweepTargetTests(TestCase):
    def adapter(self, name, address, prefix, enabled=True):
        return {"name": name, "enabled": enabled, "ipv4": [{"address": address, "network_prefix": prefix}]}

    def test_only_the_hosts_own_private_networks_are_swept(self):
        targets, state = sweep_targets([self.adapter("eth0", "192.168.50.7", 29),
                                        self.adapter("docker0", "172.17.0.1", 16),
                                        self.adapter("hassio", "172.30.32.1", 23),
                                        self.adapter("wlan0", "10.0.0.2", 30, enabled=False),
                                        self.adapter("eth1", "203.0.113.4", 29)])
        self.assertEqual(state, "ok")
        self.assertEqual(targets, ["192.168.50.1", "192.168.50.2", "192.168.50.3", "192.168.50.4",
                                   "192.168.50.5", "192.168.50.6"],
                         "container, disabled and public networks are left out, and so is the host's own address")

    def test_a_network_beyond_the_limit_is_not_swept(self):
        self.assertEqual(sweep_targets([self.adapter("eth0", "10.0.0.5", 23)])[1], "ok")
        self.assertEqual(len(sweep_targets([self.adapter("eth0", "10.0.0.5", 23)])[0]), SWEEP_LIMIT - 1)
        self.assertEqual(sweep_targets([self.adapter("eth0", "10.0.0.5", 22)]), ([], "too_large"))
        self.assertEqual(sweep_targets([self.adapter("eth0", "10.0.0.5", 24), self.adapter("eth1", "10.0.4.5", 23)]),
                         ([], "too_large"), "the limit covers every network together")

    def test_no_private_network_means_nothing_to_sweep(self):
        self.assertEqual(sweep_targets([]), ([], "no_network"))
        self.assertEqual(sweep_targets([self.adapter("lo", "127.0.0.1", 8), {"name": "eth0", "enabled": True, "ipv4": None},
                                        {"name": "eth2", "enabled": True, "ipv4": [{"address": "bad"}]}]),
                         ([], "no_network"))


class SweepSendTests(unittest.IsolatedAsyncioTestCase):
    async def test_one_empty_datagram_per_address_and_a_refusal_does_not_stop_the_sweep(self):
        sock = MagicMock()
        sock.__enter__.return_value = sock
        sock.sendto.side_effect = [None, OSError(), None]
        with patch.object(addresses.socket, "socket", return_value=sock), patch.object(addresses.asyncio, "sleep", AsyncMock()):
            sent = await addresses.resolve_addresses(["192.0.2.1", "192.0.2.2", "192.0.2.3"])
        self.assertEqual(sent, 2)
        self.assertEqual([call.args for call in sock.sendto.call_args_list],
                         [(b"", (ip, addresses.SWEEP_PORT)) for ip in ("192.0.2.1", "192.0.2.2", "192.0.2.3")])
        sock.setblocking.assert_called_once_with(False)


class FollowTests(TestCase):
    def test_the_most_direct_reading_wins_and_a_typed_address_is_replaced(self):
        records = {"a": {"ip": "192.168.1.99"}, "b": {}, "c": {"ip": "192.168.1.30"}}
        a = row("a", ["192.168.1.10"], sources=["tplink_router", "arp"])
        a["reports"] = [row("report", ["192.168.1.77"], PAGE, ["configuration_url"], node=False)]
        b = row("b", ["192.168.1.20"], DEVICE, ["device"])
        c = row("c", [])
        wanted = followed_addresses([a, b, c, row("new", ["192.168.1.40"], node=False)], records)
        self.assertEqual(wanted, {"a": ("192.168.1.10", NETWORK, ["tplink_router", "arp"]),
                                  "b": ("192.168.1.20", DEVICE, ["device"])},
                         "an equipment without a reading keeps its address, an unconfigured row is not followed")

    def test_several_interfaces_keep_the_current_address_or_the_routed_one(self):
        both = row("a", ["192.168.1.10", "192.168.1.11"])
        self.assertEqual(followed_addresses([both], {"a": {"ip": "192.168.1.11"}})["a"][0], "192.168.1.11")
        self.assertEqual(followed_addresses([both], {"a": {"ip": "192.168.1.50"}}), {},
                         "two answers of equal weight and none current: the record is left alone")
        both["ip_sources"]["192.168.1.10"] = ["arp", "tplink_router"]
        self.assertEqual(followed_addresses([both], {"a": {}})["a"][0], "192.168.1.10",
                         "the router names the interface it routes to")

    def test_a_contested_address_goes_to_the_most_direct_reading_only(self):
        live = row("a", ["192.168.1.10"])
        stale = row("b", ["192.168.1.10"], LAST_KNOWN, ["tplink_router"])
        self.assertEqual(set(followed_addresses([live, stale], {"a": {}, "b": {}})), {"a"})
        self.assertEqual(followed_addresses([live, row("b", ["192.168.1.10"])], {"a": {}, "b": {}}), {},
                         "two equally direct claims: nobody takes the address")
        ignored = row("c", ["192.168.1.12"])
        ignored["policy"] = "ignore"
        self.assertEqual(followed_addresses([ignored], {"c": {}}), {})


class SourceTests(TestCase):
    """The inventory reads an address from the router, the device itself, a host monitor or its page."""

    def setUp(self):
        self.node = str(UUID(int=1))
        self.record = {"node_id": self.node, "name": "Synthetic heat pump", "device_id": "dev", "mac_addresses": [MAC]}
        self.entry = Obj(data={"nodes": [self.record]}, options={})
        self.states = {}
        self.hass = Obj(config=Obj(components=set()), states=Obj(get=self.states.get))
        self.device = Obj(id="dev", name="Synthetic controller", name_by_user=None, disabled_by=None, identifiers=set(),
                          connections=set(), manufacturer="Example Works", model="EX-1",
                          configuration_url="http://192.168.50.9/")
        self.members = []
        self.registry = Obj(async_get=lambda entity_id: next((m for m in self.members if m.entity_id == entity_id), None))
        base = "custom_components.ha_network_center.network_inventory."
        self.enterContext(patch(base + "dr.async_get", return_value=Obj(child_devices=[], devices=[self.device])))
        self.enterContext(patch(base + "er.async_get", return_value=self.registry))
        self.enterContext(patch(base + "er.async_entries_for_device", side_effect=lambda registry, device, **kw: [
            m for m in self.members if m.device_id == device]))

    def sensor(self, entity_id, value, platform="mqtt", device="dev", key=None, name=None):
        self.members.append(Obj(entity_id=entity_id, domain=entity_id.split(".")[0], platform=platform, device_id=device,
                                translation_key=key, original_name=name, unique_id=entity_id, disabled_by=None))
        self.states[entity_id] = Obj(state=value, attributes={}, last_reported=None)

    def address(self, neighbors=()):
        item = next(r for r in preview(self.hass, self.entry, neighbors)["rows"] if r["node"] == self.node)
        return item["ips"], item["ip_rank"], item["ip_sources"]

    def test_the_configuration_page_is_the_last_resort(self):
        self.assertEqual(self.address(), (["192.168.50.9"], {"192.168.50.9": PAGE}, {"192.168.50.9": ["configuration_url"]}))
        self.device.configuration_url = "https://controller.example.org/"
        self.assertEqual(self.address()[0], [], "a named host is not an address")

    def test_the_devices_own_address_sensor_comes_before_its_page(self):
        self.sensor("sensor.controller_ip_address", "192.168.50.42", name="IP address")
        self.sensor("sensor.controller_wan_ip_address", "192.168.50.1", name="WAN IP address")
        self.sensor("sensor.controller_sensor_mac", MAC, name="Sensor MAC")
        self.assertEqual(self.address(), (["192.168.50.42"], {"192.168.50.42": DEVICE}, {"192.168.50.42": ["device"]}))
        self.states["sensor.controller_ip_address"].state = "unavailable"
        self.assertEqual(self.address()[1], {"192.168.50.9": PAGE}, "an unavailable sensor states nothing")
        self.states["sensor.controller_ip_address"].state = "192.168.50.42"
        self.sensor("sensor.controller_lan_ip", "192.168.50.43", name="LAN IP")
        self.assertEqual(self.address()[1], {"192.168.50.9": PAGE}, "two sensors that disagree state nothing")

    def test_a_network_reading_replaces_what_the_device_states(self):
        self.sensor("sensor.controller_ip_address", "192.168.50.42", name="IP address")
        ips, rank, sources = self.address([(MAC, "192.168.50.60")])
        self.assertEqual((ips, rank, sources), (["192.168.50.60"], {"192.168.50.60": NETWORK}, {"192.168.50.60": ["arp"]}))

    def test_a_host_monitor_gives_the_address_it_pings(self):
        self.device.configuration_url = None
        self.record.update(state_entity="sensor.monitor_status", state_source="uptime_kuma")
        self.sensor("sensor.monitor_status", "up", "uptime_kuma", "kuma", "status")
        self.sensor("sensor.monitor_type", "ping", "uptime_kuma", "kuma", "type")
        self.sensor("sensor.monitor_hostname", "192.168.50.42", "uptime_kuma", "kuma", "hostname")
        self.assertEqual(self.address(), (["192.168.50.42"], {"192.168.50.42": MONITOR}, {"192.168.50.42": ["uptime_kuma"]}))
        self.states["sensor.monitor_type"].state = "http"
        self.assertEqual(self.address()[0], [], "only a host monitor names the equipment's address")
        self.states["sensor.monitor_type"].state = "ping"
        self.record["kuma_mode"] = "service"
        self.assertEqual(self.address()[0], [], "a monitor read as an application service does not either")
        self.record.pop("kuma_mode")
        self.entry.options = {"disabled_network_sources": ["uptime_kuma"]}
        self.assertEqual(self.address()[0], [])

    def test_a_router_gives_the_address_of_a_present_client_and_the_last_one_of_an_absent_client(self):
        self.device.configuration_url = None
        self.record.update(device_id=None, router_tracker="device_tracker.client")
        tracker = Obj(entity_id="device_tracker.client", domain="device_tracker", platform="tplink_router", device_id="dev",
                      translation_key=None, original_name=None, unique_id="t", disabled_by=None)
        self.members.append(tracker)
        reported = Obj(timestamp=lambda: 100.0)
        self.states["device_tracker.client"] = Obj(state="home", last_reported=reported, attributes={
            "source_type": "router", "ip": "192.168.50.42", "host_name": "heatpump-room"})
        ips, rank, sources = self.address()
        self.assertEqual((ips, rank, sources), (["192.168.50.42"], {"192.168.50.42": NETWORK}, {"192.168.50.42": ["tplink_router"]}))
        item = next(r for r in preview(self.hass, self.entry)["rows"] if r["node"] == self.node)
        self.assertEqual(reported_hostname(item), "heatpump-room", "the router's host name is read under either spelling")
        self.states["device_tracker.client"].state = "not_home"
        self.assertEqual(self.address()[1], {"192.168.50.42": LAST_KNOWN})
        self.states["device_tracker.client"].attributes["ip"] = "0.0.0.0"
        self.assertEqual(self.address()[0], [], "an unset address is no address")

    def test_address_helpers(self):
        for value in ("192.168.1.4", " 10.0.0.9 "):
            self.assertEqual(private_ipv4(value), value.strip())
        for value in ("0.0.0.0", "127.0.0.1", "169.254.1.1", "8.8.8.8", "224.0.0.1", "host", None, ""):
            self.assertIsNone(private_ipv4(value), value)
        named = lambda name: Obj(domain="sensor", translation_key=None, original_name=name,  # noqa: E731
                                 entity_id="sensor.x", unique_id="x")
        self.assertTrue(all(interface_ip_sensor(named(n)) for n in ("IP address", "Adresse IP", "WiFi IP", "IPv4 address", "IP")))
        self.assertFalse(any(interface_ip_sensor(named(n)) for n in ("WAN IP address", "Gateway IP", "DNS server IP", "Signal", "Broker IP")))
        self.assertEqual(declared_addresses(self.hass, Obj(configuration_url="http://192.168.50.9:8080"), []),
                         [("192.168.50.9", "configuration_url")])
        self.assertEqual(declared_addresses(self.hass, Obj(configuration_url="http://8.8.8.8/"), []), [])


class IdentityTests(TestCase):
    def test_the_linked_device_comes_first_then_registry_reports_then_other_sources(self):
        linked = MagicMock(spec=addresses.dr.DeviceEntry)
        linked.disabled_by, linked.manufacturer, linked.model = None, "Example Works", None
        registry = Obj(async_get=lambda key: linked if key == "dev" else None)
        item = row("a")
        item["identity"] = [{"field": "model", "value": "Router said", "source": "tplink_router"},
                            {"field": "model", "value": "EX-1", "source": "registry"},
                            {"field": "manufacturer", "value": "Other", "source": "registry"},
                            {"field": "hostname", "value": MAC, "source": "dhcp"},
                            {"field": "hostname", "value": "old-name", "source": "dhcp", "at": 5},
                            {"field": "hostname", "value": "new-name", "source": "tplink_router", "at": 9}]
        with patch.object(addresses.dr, "async_get", return_value=registry):
            self.assertEqual(reported_identity(Obj(), item, {"device_id": "dev"}),
                             {"manufacturer": {"value": "Example Works", "source": "registry"},
                              "model": {"value": "EX-1", "source": "registry"}})
            self.assertEqual(reported_identity(Obj(), row("b"), {}), {})
        self.assertEqual(reported_hostname(item), "new-name", "a MAC address is not a host name")
        self.assertIsNone(reported_hostname(row("b")))
        self.assertTrue(named_by_mac("00:71:47:A3:5D:9A") and named_by_mac("00-71-47-a3-5d-9a"))
        self.assertFalse(named_by_mac("Synthetic printer"))


class MonitorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.node, self.other = str(UUID(int=1)), str(UUID(int=2))
        self.entry = Obj(entry_id="test", options={}, data={"nodes": [
            {"node_id": self.node, "name": "Synthetic printer", "ip": "192.168.1.5"},
            {"node_id": self.other, "name": "Synthetic camera"}]})
        self.hass = MagicMock()
        self.hass.async_add_executor_job = AsyncMock(return_value=[])
        self.hass.config.components = {"network"}
        self.hass.config_entries.async_update_entry.side_effect = lambda entry, data: setattr(entry, "data", data)
        self.runtime = MagicMock()
        self.runtime.import_lock = addresses.Lock()
        self.entry.runtime_data = self.runtime
        self.store = AsyncMock()
        self.store.async_load.return_value = None
        self.rows = []
        self.enterContext(patch.object(addresses, "address_store", return_value=self.store))
        self.enterContext(patch.object(addresses, "preview"))
        self.enterContext(patch.object(addresses, "presentation", side_effect=lambda *a, **k: {"rows": self.rows}))
        self.enterContext(patch.object(addresses, "journal_committed", AsyncMock()))
        self.enterContext(patch.object(addresses, "vendors", AsyncMock(return_value=["Example Vendor"])))
        self.enterContext(patch.object(addresses.dr, "async_get", return_value=Obj(async_get=lambda key: None)))
        self.record = self.enterContext(patch.object(addresses, "record_change"))

    def stored(self, key):
        return next(r for r in self.entry.data["nodes"] if r["node_id"] == key)

    async def test_the_record_follows_the_address_and_tells_a_change_once(self):
        monitor = AddressMonitor(self.hass, self.entry)
        printer = row(self.node, ["192.168.1.60"], sources=["tplink_router"], macs=[MAC])
        camera = row(self.other, ["192.168.1.61"], DEVICE, ["device"], macs=[OTHER])
        self.rows[:] = [printer, camera]
        with patch("custom_components.ha_network_center.coordinator.parse_nodes") as parse:
            await monitor.run()
        self.assertEqual((self.stored(self.node)["ip"], self.stored(self.node)["mac_addresses"]), ("192.168.1.60", [MAC]))
        self.assertEqual(self.stored(self.other)["ip"], "192.168.1.61")
        self.runtime.update_topology.assert_called_once_with(parse.return_value, self.runtime.observer_id)
        self.record.assert_called_once()
        self.assertEqual({k: self.record.call_args.kwargs[k] for k in ("kind", "before", "after", "sources", "node")},
                         {"kind": "ip_changed", "before": "192.168.1.5", "after": "192.168.1.60",
                          "sources": ["tplink_router"], "node": self.node},
                         "a first address is a starting point; a replaced one is told")
        state = monitor.nodes[self.node]
        self.assertEqual((state["ip"], state["ip_source"], state["manufacturer"]),
                         ("192.168.1.60", "tplink_router", {"value": "Example Vendor", "source": "oui"}))
        self.assertEqual(monitor.pending, [], "a line leaves the store once it is recorded")
        self.runtime.update_topology.reset_mock()
        self.record.reset_mock()
        await monitor.run()
        self.runtime.update_topology.assert_not_called()
        self.record.assert_not_called()

    async def test_a_more_precise_identity_is_told_and_a_host_name_is_kept(self):
        monitor = AddressMonitor(self.hass, self.entry)
        printer = row(self.node, [], macs=[MAC])
        self.rows[:] = [printer]
        with patch("custom_components.ha_network_center.coordinator.parse_nodes"):
            await monitor.run()
        self.record.assert_not_called()
        self.runtime.update_topology.assert_called_once()
        self.runtime.request_refresh.assert_not_called()
        self.runtime.update_topology.reset_mock()
        printer["identity"] = [{"field": "manufacturer", "value": "Example Works", "source": "registry"},
                               {"field": "model", "value": "EX-1", "source": "registry"},
                               {"field": "hostname", "value": "printer-office", "source": "dhcp"}]
        await monitor.run()
        self.assertEqual({k: self.record.call_args.kwargs[k] for k in ("kind", "before", "after", "sources")},
                         {"kind": "identity_updated", "before": "Example Vendor", "after": "Example Works EX-1",
                          "sources": ["registry"]})
        self.assertEqual(monitor.nodes[self.node]["hostname"], "printer-office")
        self.runtime.update_topology.assert_not_called()
        self.runtime.request_refresh.assert_called_once_with(None)

    async def test_an_edit_made_during_the_reading_is_kept_and_a_shared_mac_is_not_written(self):
        monitor = AddressMonitor(self.hass, self.entry)
        printer = row(self.node, ["192.168.1.60"], macs=[MAC])
        shared = row(self.other, [], macs=[MAC], conflict=True)
        self.rows[:] = [printer, shared]

        async def edited_meanwhile(macs):
            self.entry.data = {"nodes": [{**r, "name": "Renamed"} if r["node_id"] == self.node else r
                                         for r in self.entry.data["nodes"]]}
            return []

        with patch.object(addresses, "vendors", side_effect=edited_meanwhile), \
                patch("custom_components.ha_network_center.coordinator.parse_nodes"):
            await monitor.run()
        self.assertEqual((self.stored(self.node)["name"], self.stored(self.node)["ip"]), ("Renamed", "192.168.1.60"))
        self.assertNotIn("mac_addresses", self.stored(self.other))

    async def test_a_reading_waits_while_the_configuration_is_being_changed(self):
        monitor = AddressMonitor(self.hass, self.entry)
        self.rows[:] = [row(self.node, ["192.168.1.60"], macs=[MAC])]
        async with self.runtime.import_lock:
            with self.assertLogs(addresses._LOGGER, "DEBUG") as logs:
                await monitor.run()
        self.assertEqual(self.stored(self.node)["ip"], "192.168.1.5", "nothing is written during an import or a form")
        self.assertTrue(any("postponed" in line for line in logs.output))
        self.assertFalse(self.runtime.import_lock.locked())
        with patch("custom_components.ha_network_center.coordinator.parse_nodes"):
            await monitor.run()
        self.assertEqual(self.stored(self.node)["ip"], "192.168.1.60")

    async def test_the_sweep_runs_only_when_it_is_on_and_reports_what_it_covers(self):
        monitor = AddressMonitor(self.hass, self.entry)
        adapters = AsyncMock(return_value=[{"name": "eth0", "enabled": True,
                                            "ipv4": [{"address": "192.168.1.2", "network_prefix": 30}]}])
        with patch("homeassistant.components.network.async_get_adapters", adapters), \
                patch.object(addresses, "resolve_addresses", AsyncMock(return_value=1)) as send:
            await monitor.run()
            send.assert_not_awaited()
            self.entry.options = {addresses.ADDRESS_SWEEP: True}
            await monitor.run()
            send.assert_awaited_once_with(["192.168.1.1"])
            self.runtime.publish_address_sweep.assert_called_with({"state": "ok", "addresses": 1})
            self.entry.options = {addresses.ADDRESS_SWEEP: True, "disabled_network_sources": ["arp"]}
            await monitor.run()
            self.runtime.publish_address_sweep.assert_called_with({"state": "unavailable", "addresses": 0})
            self.assertEqual(send.await_count, 1, "without the ARP reader a sweep would have nothing to read")
            self.entry.options = {}
            await monitor.run()
            self.runtime.publish_address_sweep.assert_called_with({"state": "off", "addresses": 0})

    async def test_schedule_follows_the_period_and_stops_on_unload(self):
        with patch.object(addresses, "async_track_time_interval") as timer, patch.object(addresses, "async_at_started") as started:
            monitor = AddressMonitor(self.hass, self.entry)
            monitor.configure()
            monitor.configure()
            timer.assert_called_once()
            self.assertEqual(timer.call_args.args[2].total_seconds(), 300)
            started.assert_called_once()
            self.entry.options = {addresses.ADDRESS_SWEEP_MINUTES: 15}
            monitor.configure()
            self.assertEqual(timer.call_args.args[2].total_seconds(), 900)
            self.entry.options = {addresses.ADDRESS_SWEEP_MINUTES: 0}
            self.assertEqual(monitor.period(), 5, "an out-of-range period falls back to the default")
            await monitor.close()
            await monitor.tick()
            self.hass.async_add_executor_job.assert_not_called()

    async def test_pending_lines_survive_a_restart_and_a_failed_reading_is_logged_once(self):
        saved = {"nodes": {self.node: {"ip": "192.168.1.5"}, 7: "bad"},
                 "pending": [{"kind": "ip_changed", "change_id": "c1", "occurred_at": "2026-01-01T00:00:00+00:00",
                              "key": self.node, "name": "Synthetic printer", "sources": ["arp"]}, {"kind": "other"}]}
        self.store.async_load.return_value = saved
        monitor = AddressMonitor(self.hass, self.entry)
        await monitor.restore()
        self.assertEqual((list(monitor.nodes), len(monitor.pending)), ([self.node], 1))
        await monitor.flush_pending()
        self.record.assert_called_once()
        self.assertEqual(monitor.pending, [])
        self.hass.async_add_executor_job.side_effect = OSError()
        with self.assertLogs(addresses._LOGGER, "WARNING") as logs:
            await monitor.tick()
            await monitor.tick()
        self.assertEqual(len(logs.records), 1)


class EditTests(TestCase):
    def test_typed_mac_addresses_are_normalized_and_a_bad_one_is_refused(self):
        proposed = {"mac_addresses": ["3C-52-A1-0B-7E-F4", " 3c52.a10b.7ef5 ", ""]}
        self.assertEqual(_normalized_macs(proposed), {})
        self.assertEqual(proposed["mac_addresses"], ["3c:52:a1:0b:7e:f4", "3c:52:a1:0b:7e:f5"])
        for bad in ("3c:52:a1", "01:00:5e:00:00:01", "00:00:00:00:00:00", "printer"):
            self.assertEqual(_normalized_macs({"mac_addresses": [bad]}), {"mac_addresses": "invalid_mac"}, bad)
        emptied = {"mac_addresses": [" "]}
        self.assertEqual((_normalized_macs(emptied), emptied), ({}, {}))

    def test_a_record_takes_a_reported_host_name(self):
        self.assertEqual(edited_record({"name": MAC}, {"name": " printer-office "})["name"], "printer-office")
        self.assertEqual(edited_record({"name": MAC}, {"name": "  "})["name"], MAC)


class PayloadTests(TestCase):
    """What the snapshot says about an equipment's addresses and identity."""

    def runtime(self, seen, profiles=None):
        from custom_components.ha_network_center.coordinator import Runtime
        from custom_components.ha_network_center.topology import Topology

        with patch("custom_components.ha_network_center.storage.Store"):
            target = Runtime(MagicMock(), Topology([]), "synthetic-entry", None)
        target.apply_supervision_options({"identity_profiles": profiles or {}}, refresh=False)
        target.address_monitor = Obj(nodes=seen)
        return target

    def node(self, **fields):
        from custom_components.ha_network_center.models import Node

        return Node(UUID(int=1), fields.pop("name", "Synthetic printer"), **fields)

    def test_an_answering_equipment_names_what_it_lacks_unless_it_has_no_address(self):
        target = self.runtime({})
        self.assertEqual(target._address_payload(self.node(), True), {"address_missing": ["mac", "ip"]})
        self.assertEqual(target._address_payload(self.node(), False), {}, "an absent equipment is not asked for an address")
        self.assertEqual(target._address_payload(self.node(unmanaged=True, node_type="switch"), True), {"unmanaged": True})
        self.assertEqual(target._address_payload(self.node(mac_addresses=(MAC,)), True),
                         {"mac_addresses": [MAC], "address_missing": ["ip"]})

    def test_the_address_names_its_source_and_a_typed_identity_wins(self):
        from ipaddress import IPv4Address

        key = str(UUID(int=1))
        seen = {key: {"ip": "192.168.1.60", "ip_source": "tplink_router", "hostname": "printer-office",
                      "manufacturer": {"value": "Example Vendor", "source": "oui"},
                      "model": {"value": "EX-1", "source": "registry"}}}
        node = self.node(name=MAC, ip=IPv4Address("192.168.1.60"), mac_addresses=(MAC,))
        self.assertEqual(self.runtime(seen)._address_payload(node, True), {
            "mac_addresses": [MAC], "ip_source": "tplink_router", "suggested_name": "printer-office",
            "identity": {"manufacturer": "Example Vendor", "manufacturer_source": "oui",
                         "model": "EX-1", "model_source": "registry"}})
        typed = self.runtime(seen, {key: {"manufacturer": "Typed maker"}})._address_payload(
            self.node(ip=IPv4Address("192.168.1.7"), mac_addresses=(MAC,)), True)
        self.assertEqual(typed["ip_source"], "manual", "an address no source gave was typed")
        self.assertEqual((typed["identity"]["manufacturer"], typed["identity"]["manufacturer_source"]), ("Typed maker", "manual"))
        self.assertNotIn("suggested_name", typed, "a named equipment is not offered another name")
