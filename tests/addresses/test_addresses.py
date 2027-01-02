"""Address following, address sources, the address sweep and the reported hardware identity."""
import unittest
from datetime import timedelta
from ipaddress import ip_network
from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from custom_components.ha_network_center.addresses import address_readings, monitor as addresses
from custom_components.ha_network_center.addresses.address_readings import (
    followed_addresses, kept_identity, released_addresses, reported_hostname, reported_identity,
)
from custom_components.ha_network_center.addresses.address_sweep import sweep_plan
from custom_components.ha_network_center.addresses.monitor import AddressMonitor
from custom_components.ha_network_center.forms.equipment_form import _normalized_macs
from custom_components.ha_network_center.sources.registry import declared_addresses, interface_ip_sensor
from custom_components.ha_network_center.model.equipment_edits import edited_record
from custom_components.ha_network_center.model.models import meaningful_hostname
from custom_components.ha_network_center.probes import sweep
from custom_components.ha_network_center.probes.names import named_by_mac
from custom_components.ha_network_center.probes.sweep import SWEEP_LIMIT, SWEEP_PORT, resolve_addresses
from custom_components.ha_network_center.model.topology import parse_nodes
from custom_components.ha_network_center.inventory import network_inventory
from custom_components.ha_network_center.inventory.network_inventory import DEVICE, LAST_KNOWN, MONITOR, NETWORK, PAGE, preview
from custom_components.ha_network_center.model.address_plan import private_ipv4


def published(mock, field):
    """The last value the runtime was asked to publish for one snapshot field (``publish_fields``)."""
    return [call.kwargs[field] for call in mock.call_args_list if field in call.kwargs][-1]

def assert_published(mock, field, value):
    """The last value published for that field is this one."""
    assert published(mock, field) == value, (published(mock, field), value)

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

    @staticmethod
    def targets(adapters):
        return sweep_plan(adapters)[:2]

    def test_only_the_hosts_own_private_networks_are_swept(self):
        targets, state, _ = sweep_plan([self.adapter("eth0", "192.168.50.7", 29),
                                        self.adapter("docker0", "172.17.0.1", 16),
                                        self.adapter("hassio", "172.30.32.1", 23),
                                        self.adapter("wlan0", "10.0.0.2", 30, enabled=False),
                                        self.adapter("eth1", "203.0.113.4", 29)])
        self.assertEqual(state, "ok")
        self.assertEqual(targets, ["192.168.50.1", "192.168.50.2", "192.168.50.3", "192.168.50.4",
                                   "192.168.50.5", "192.168.50.6"],
                         "container, disabled and public networks are left out, and so is the host's own address")

    def test_a_network_beyond_the_limit_is_not_swept(self):
        self.assertEqual(self.targets([self.adapter("eth0", "10.0.0.5", 23)])[1], "ok")
        self.assertEqual(len(self.targets([self.adapter("eth0", "10.0.0.5", 23)])[0]), SWEEP_LIMIT - 1)
        self.assertEqual(self.targets([self.adapter("eth0", "10.0.0.5", 22)]), ([], "too_large"))
        self.assertEqual(self.targets([self.adapter("eth0", "10.0.0.5", 24), self.adapter("eth1", "10.0.4.5", 23)]),
                         ([], "too_large"), "the limit covers every network together")

    def test_no_private_network_means_nothing_to_sweep(self):
        self.assertEqual(self.targets([]), ([], "no_network"))
        self.assertEqual(self.targets([self.adapter("lo", "127.0.0.1", 8), {"name": "eth0", "enabled": True, "ipv4": None},
                                        {"name": "eth2", "enabled": True, "ipv4": [{"address": "bad"}]}]),
                         ([], "no_network"))


class SweepSendTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_last_addresses_of_a_large_network_are_asked_too(self):
        # The kernel holds a datagram until its address is resolved: a socket has room for a few hundred of them.
        class Held:
            def __init__(self, *_kind):
                self.room = 200

            def __enter__(self):
                return self

            def __exit__(self, *_raised):
                return None

            def setblocking(self, _blocking):
                return None

            def sendto(self, _nothing, address):
                if not self.room:
                    raise BlockingIOError
                self.room -= 1
                asked.append(address[0])

        asked, targets = [], [str(host) for host in ip_network("192.168.6.0/23").hosts()]
        with patch.object(sweep.socket, "socket", Held), patch.multiple(sweep, BURST_PAUSE=0, SWEEP_SETTLE=0):
            self.assertEqual(await resolve_addresses(targets), len(targets))
        self.assertEqual(asked, targets)

    async def test_one_empty_datagram_per_address_and_a_refusal_does_not_stop_the_sweep(self):
        sock = MagicMock()
        sock.__enter__.return_value = sock
        sock.sendto.side_effect = [None, OSError(), None]
        with patch.object(sweep.socket, "socket", return_value=sock), patch.object(sweep.asyncio, "sleep", AsyncMock()):
            sent = await resolve_addresses(["192.0.2.1", "192.0.2.2", "192.0.2.3"])
        self.assertEqual(sent, 2)
        self.assertEqual([call.args for call in sock.sendto.call_args_list],
                         [(b"", (ip, SWEEP_PORT)) for ip in ("192.0.2.1", "192.0.2.2", "192.0.2.3")])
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
        base = "custom_components.ha_network_center.inventory.network_inventory."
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
        self.record.update(state_entity="sensor.monitor_status", state_source="uptime_kuma", kuma_mode="reachability")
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
        # Supervision reads a native status sensor bound without a mode as an application service.
        self.assertEqual(self.address()[0], [], "nor a monitor bound without a mode")
        self.record["kuma_mode"] = "reachability"
        self.assertEqual(self.address()[0], ["192.168.50.42"])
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
        linked = MagicMock(spec=address_readings.dr.DeviceEntry)
        linked.disabled_by, linked.manufacturer, linked.model, linked.config_entry_id = None, "Example Works", None, None
        registry = Obj(async_get=lambda key: linked if key == "dev" else None)
        item = row("a")
        item["identity"] = [{"field": "model", "value": "Router said", "source": "tplink_router"},
                            {"field": "model", "value": "EX-1", "source": "registry"},
                            {"field": "manufacturer", "value": "Other", "source": "registry"},
                            {"field": "hostname", "value": MAC, "source": "dhcp"},
                            {"field": "hostname", "value": "old-name", "source": "dhcp", "at": 5},
                            {"field": "hostname", "value": "new-name", "source": "tplink_router", "at": 9}]
        with patch.object(address_readings.dr, "async_get", return_value=registry):
            self.assertEqual(reported_identity(Obj(), item, {"device_id": "dev"}),
                             {"manufacturer": {"value": "Example Works", "source": "registry"},
                              "model": {"value": "EX-1", "source": "registry"}})
            self.assertEqual(reported_identity(Obj(), row("b"), {}), {})
            # A supervision tool names itself on the device it watches: the other sources say what it is.
            linked.manufacturer, linked.model = "Demo Watch", "Watched"
            with patch("custom_components.ha_network_center.sources.registry.names_its_tool", return_value=True):
                self.assertEqual(reported_identity(Obj(), item, {"device_id": "dev"}),
                                 {"manufacturer": {"value": "Other", "source": "registry"}, "model": {"value": "EX-1", "source": "registry"}})
        self.assertEqual(reported_hostname(item), "new-name", "a MAC address is not a host name")
        self.assertIsNone(reported_hostname(row("b")))
        self.assertTrue(named_by_mac("00:71:47:A3:5D:9A") and named_by_mac("00-71-47-a3-5d-9a"))
        self.assertFalse(named_by_mac("Synthetic printer"))
        generic = row("c")
        generic["identity"] = [{"field": "hostname", "value": "Linux", "source": "tplink_router", "at": 9},
                               {"field": "hostname", "value": "linux", "source": "dhcp"},
                               {"field": "hostname", "value": "network device", "source": "tplink_router", "at": 8}]
        self.assertIsNone(reported_hostname(generic), "a generic default name says nothing about the device")
        generic["identity"].append({"field": "hostname", "value": "kitchen-speaker", "source": "dhcp", "at": 1})
        self.assertEqual(reported_hostname(generic), "kitchen-speaker", "a meaningful name is still offered")
        self.assertTrue(meaningful_hostname("android-3"), "a suffixed default stays out of scope")
        self.assertFalse(any(meaningful_hostname(name) for name in ("", None, "  ", "ESPRESSIF", "localhost")))


class HandedOutAgainTests(TestCase):
    """An address the DHCP server handed to another device is no longer an equipment's remembered address."""

    def test_a_statement_another_device_holds_on_the_network_is_set_aside(self):
        def declared(macs, *entries):
            return {"macs": list(macs), "ips": [], "ip_rank": {}, "ip_sources": {}, "declared": list(entries)}
        held = {(None, "192.168.1.129"): [frozenset({OTHER})]}
        absent = declared([MAC], (LAST_KNOWN, "192.168.1.129", "tplink_router"), (PAGE, "192.168.1.170", "configuration_url"))
        network_inventory._settle_declared(absent, held)
        self.assertEqual((absent["ips"], absent["ip_rank"]), (["192.168.1.170"], {"192.168.1.170": PAGE}),
                         "the address another device holds is set aside, the next statement stands")
        same = declared([MAC], (LAST_KNOWN, "192.168.1.129", "tplink_router"))
        network_inventory._settle_declared(same, {(None, "192.168.1.129"): [frozenset({MAC, OTHER})]})
        self.assertEqual(same["ips"], ["192.168.1.129"], "a device of the same MAC address is the equipment itself")
        unknown = declared([], (LAST_KNOWN, "192.168.1.129", "tplink_router"))
        network_inventory._settle_declared(unknown, held)
        self.assertEqual(unknown["ips"], ["192.168.1.129"], "without a MAC address nothing tells two devices apart")

    def test_a_followed_address_another_device_holds_is_given_back(self):
        record = row("a", [], macs=[MAC])
        squatter = row("b", ["192.168.1.129"], node=False, macs=[OTHER])
        records = {"a": {"ip": "192.168.1.129", "mac_addresses": [MAC]}}
        self.assertEqual(released_addresses([record, squatter], records), {"a": "192.168.1.129"})
        self.assertEqual(released_addresses([row("a", ["192.168.1.129"], macs=[MAC]), squatter], records), {},
                         "an equipment the network still sees at its address keeps it")
        self.assertEqual(released_addresses([record, row("b", ["192.168.1.129"], LAST_KNOWN, node=False, macs=[OTHER])], records), {},
                         "only a network reading tells that another device holds the address")
        self.assertEqual(released_addresses([record, row("b", ["192.168.1.129"], node=False, macs=[MAC])], records), {},
                         "a report of the same MAC address is the equipment itself")
        self.assertEqual(released_addresses([{**record, "policy": "ignore"}, squatter], records), {})

    def test_another_interface_of_the_same_network_equipment_does_not_take_its_address(self):
        router_mac, interface = "a4:00:00:00:00:10", "a4:00:00:00:00:11"
        router = row("a", [], macs=[router_mac], identity=[{"field": "type", "value": "access_point", "source": "topology"}])
        records = {"a": {"ip": "192.168.1.129", "mac_addresses": [router_mac]}}
        neighbour = row("b", ["192.168.1.129"], node=False, macs=[interface])
        self.assertEqual(released_addresses([router, neighbour], records), {},
                         "an address one step from the equipment's MAC is another interface of it")
        radio = row("c", ["192.168.1.129"], node=False, macs=["a4:00:00:00:00:40"])
        self.assertEqual(released_addresses([{**router, "bssids": ["a6:00:00:00:00:40"]}, radio], records), {},
                         "an address that shares its last five octets with a declared BSSID is a radio of it")
        plug = row("a", [], macs=[router_mac])
        self.assertEqual(released_addresses([plug, neighbour], records), {"a": "192.168.1.129"},
                         "two end devices of neighbouring MAC addresses are two devices")
        private = row("b", ["192.168.1.129"], node=False, macs=["a6:00:00:00:00:11"])
        self.assertEqual(released_addresses([router, private], records), {"a": "192.168.1.129"},
                         "a locally administered address names no interface")
        held = {"192.168.1.129": [frozenset({interface})]}
        item = {"node": "a", "macs": [router_mac], "ips": [], "ip_rank": {}, "ip_sources": {},
                "identity": [{"field": "type", "value": "router", "source": "topology"}],
                "declared": [(LAST_KNOWN, "192.168.1.129", "tplink_router")]}
        network_inventory._settle_declared(item, held)
        self.assertEqual(item["ips"], ["192.168.1.129"], "the inventory keeps the statement too")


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
        self.runtime.inventory_monitor.removed, self.runtime.inventory_monitor.follow_removed = [], AsyncMock()
        self.runtime.import_lock = addresses.Lock()
        self.entry.runtime_data = self.runtime
        self.runtime.radio_fills = []
        self.started = []
        self.entry.async_create_background_task = lambda hass, coroutine, name: (self.started.append(name), coroutine.close())
        self.adapters = self.enterContext(patch("homeassistant.components.network.async_get_adapters",
                                                AsyncMock(return_value=[])))
        # Home Assistant on the network of its machine, unless a test says otherwise.
        self.isolated = self.enterContext(patch.object(addresses, "isolated", return_value=False))
        self.store = AsyncMock()
        self.store.async_load.return_value = None
        self.store.async_delay_save = MagicMock()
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
        with patch("custom_components.ha_network_center.addresses.monitor.parse_nodes") as parse:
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

    async def test_a_client_its_router_lists_takes_that_tracker_and_no_link(self):
        router = str(UUID(int=3))
        self.entry.data["nodes"].append({"node_id": router, "name": "Synthetic box", "node_type": "gateway", "device_id": "box"})
        listed = {"router_tracker": "device_tracker.camera", "tracker_router_id": router}
        monitor = AddressMonitor(self.hass, self.entry)
        camera = row(self.other, [], macs=[OTHER], trackers=["device_tracker.heard"], reports=[{"trackers": ["device_tracker.camera"], "ips": []}])
        self.rows[:] = [row(self.node, [], macs=[MAC]), camera]
        with patch.object(addresses, "routers_by_entry", return_value={"box-entry": {router}}) as routers, \
                patch.object(addresses, "listed_tracker", return_value=listed) as adopt, \
                patch("custom_components.ha_network_center.addresses.monitor.parse_nodes") as parse, self.assertLogs(addresses.__name__, "INFO") as logs:
            await monitor.run()
        routers.assert_called_once()
        self.assertEqual((adopt.call_args.args[2]["node_id"], adopt.call_args.args[3], adopt.call_args.args[4]),
                         (self.other, ["device_tracker.camera", "device_tracker.heard"], {"box-entry": {router}}),
                         "the trackers of its attached reports count, and an equipment without a tracker asks nothing")
        stored = self.stored(self.other)
        self.assertEqual({key: stored.get(key) for key in ("router_tracker", "tracker_router_id", "link")}, {**listed, "link": None})
        self.runtime.update_topology.assert_called_once_with(parse.return_value, self.runtime.observer_id)
        self.record.assert_not_called()
        self.assertTrue(any("router_trackers=1" in line for line in logs.output))
        self.assertNotIn("device_tracker", "".join(logs.output), "the log counts, and names nothing")

    async def test_an_address_handed_to_another_device_is_given_back_without_a_line(self):
        monitor = AddressMonitor(self.hass, self.entry)
        printer = row(self.node, ["192.168.1.60"], sources=["tplink_router"], macs=[MAC])
        self.rows[:] = [printer]
        with patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"):
            await monitor.run()
            self.record.reset_mock()
            # The printer leaves, and the DHCP server hands its address to another device.
            self.rows[:] = [row(self.node, [], macs=[MAC]), row("squatter", ["192.168.1.60"], node=False, macs=[OTHER])]
            await monitor.run()
        self.assertNotIn("ip", self.stored(self.node), "the record lets the address go to the device that holds it")
        self.assertNotIn("ip", monitor.nodes[self.node])
        self.record.assert_not_called()
        self.entry.data["nodes"][0]["ip"] = "192.168.1.170"
        self.rows[:] = [row(self.node, [], macs=[MAC]), row("squatter", ["192.168.1.170"], node=False, macs=[OTHER])]
        with patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"):
            await monitor.run()
        self.assertEqual(self.stored(self.node)["ip"], "192.168.1.170", "a typed address is the administrator's and stays")

    async def test_only_a_reading_of_the_present_observes_an_address(self):
        monitor = AddressMonitor(self.hass, self.entry)
        now = [1000.0]
        clock = self.enterContext(patch.object(addresses.dt_util, "utcnow"))
        clock.side_effect = lambda: Obj(timestamp=lambda: now[0], isoformat=lambda: "2026-01-01T00:00:00+00:00")

        async def reading():
            now[0] += 1000.0
            await monitor.run()
        with patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"):
            self.rows[:] = [row(self.node, ["192.168.1.60"], sources=["tplink_router"], macs=[MAC])]
            await reading()
            observed = monitor.nodes[self.node]["ip_at"]
            self.rows[:] = [row(self.node, ["192.168.1.60"], LAST_KNOWN, ["tplink_router"], macs=[MAC])]
            await reading()
            self.assertEqual(monitor.nodes[self.node]["ip_at"], observed,
                             "a remembered address keeps the time it was last observed")
            self.rows[:] = [row(self.node, ["192.168.1.80"], PAGE, ["configuration_url"], macs=[MAC])]
            await reading()
            self.assertEqual(monitor.nodes[self.node]["ip"], "192.168.1.80")
            self.assertNotIn("ip_at", monitor.nodes[self.node], "an address nothing observed has no time")
            self.rows[:] = [row(self.node, ["192.168.1.80"], DEVICE, ["device"], macs=[MAC])]
            await reading()
            self.assertGreater(monitor.nodes[self.node]["ip_at"], observed, "the device stating its address observes it")

    async def test_a_name_a_device_announces_differently_is_told_once(self):
        monitor = AddressMonitor(self.hass, self.entry)
        self.rows[:] = [row(self.node, ["192.168.1.60"], sources=["tplink_router"], macs=[MAC])]

        async def probed(rows, networks, now):
            monitor.probes.changes = [("mac:" + MAC, "mdns", "printer-old", "printer-new"),
                                      ("mac:" + OTHER, "netbios", "OTHER", "ELSE")]
        monitor.probes.run = probed
        with patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"):
            await monitor.run()
        lines = [call.kwargs for call in self.record.call_args_list if call.kwargs["kind"] == "announced_name_changed"]
        self.assertEqual([(line["node"], line["before"], line["after"], line["sources"]) for line in lines],
                         [(self.node, "printer-old", "printer-new", ["mdns"])],
                         "a configured equipment's new name is told with its probe; another device's is not")

    async def test_a_name_found_by_a_postponed_reading_is_told_by_the_next_one(self):
        monitor = AddressMonitor(self.hass, self.entry)
        self.rows[:] = [row(self.node, ["192.168.1.60"], sources=["tplink_router"], macs=[MAC])]
        found = [("mac:" + MAC, "netbios", "PRINTER-OLD", "PRINTER-NEW")]

        async def probed(rows, networks, now):
            monitor.probes.changes.extend(found)
            found.clear()
        monitor.probes.run = probed
        with patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"):
            async with self.runtime.import_lock:
                await monitor.run()
            self.assertFalse([call for call in self.record.call_args_list if call.kwargs["kind"] == "announced_name_changed"],
                             "a form is open: the reading is postponed")
            await monitor.run()
            await monitor.run()
        lines = [call.kwargs for call in self.record.call_args_list if call.kwargs["kind"] == "announced_name_changed"]
        self.assertEqual([(line["before"], line["after"]) for line in lines], [("PRINTER-OLD", "PRINTER-NEW")],
                         "the next reading tells the change, once")

    async def test_an_interrogation_asked_by_hand_is_published_and_ends_once_nothing_is_left(self):
        monitor = AddressMonitor(self.hass, self.entry)
        monitor.interrogate_now()
        self.assertIsNotNone(monitor.probes.forced_at)
        self.assertEqual(self.started, ["ha_network_center address reading"], "a reading starts at once")
        self.assertTrue(published(self.runtime.publish_fields, "probe_cycle")["requested"])
        self.assertEqual({key: value for key, value in published(self.runtime.publish_fields, "probe_cycle").items() if key != "requested"},
                         {"interval_hours": 24, "start_hour": None, "next": None})
        with patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"):
            await monitor.run()
        self.assertIsNone(monitor.probes.forced_at, "no probe and no reverse DNS question left: the request is over")
        self.assertFalse(published(self.runtime.publish_fields, "probe_cycle")["requested"])
        self.assertEqual(self.store.async_save.call_args.args[0]["probe_status"]["forced_at"], None)

    async def test_a_request_made_during_a_reading_is_answered_by_the_next_one(self):
        monitor = AddressMonitor(self.hass, self.entry)

        async def asked(now):
            # The administrator asks while this reading is putting its questions.
            if monitor.probes.forced_at is None:
                monitor.interrogate_now()
            return False
        with patch.object(monitor, "_ask_names", side_effect=asked), \
                patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"):
            await monitor.run()
            self.assertIsNotNone(monitor.probes.forced_at, "a reading that started before the request does not end it")
            await monitor.run()
        self.assertIsNone(monitor.probes.forced_at, "the next reading, started after it, ends it")

    async def test_a_reading_that_only_moves_reading_times_is_written_within_the_hour(self):
        monitor = AddressMonitor(self.hass, self.entry)
        self.rows[:] = [row(self.node, ["192.168.1.60"], sources=["tplink_router"], macs=[MAC])]
        with patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"):
            await monitor.run()
            self.assertEqual(self.store.async_save.await_count, 2, "a replaced address is written at once with its Journal line, then once the Recorder holds the line")
            self.store.async_save.reset_mock()
            self.store.async_delay_save.reset_mock()
            await monitor.run()
            await monitor.run()
        self.store.async_save.assert_not_awaited()
        self.store.async_delay_save.assert_called_once()
        self.assertEqual(self.store.async_delay_save.call_args.args[1], 3600, "one grouped write, never pushed back")
        written = self.store.async_delay_save.call_args.args[0]()
        self.assertEqual(written["nodes"][self.node]["ip"], "192.168.1.60", "the grouped write carries the state it is made with")
        self.rows[:] = [row(self.node, ["192.168.1.61"], sources=["tplink_router"], macs=[MAC])]
        with patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"):
            await monitor.run()
        self.assertGreaterEqual(self.store.async_save.await_count, 1, "a replaced address and its Journal line are written at once")

    async def test_a_grouped_write_waiting_is_made_at_unload(self):
        monitor = AddressMonitor(self.hass, self.entry)
        self.rows[:] = [row(self.node, ["192.168.1.60"], sources=["tplink_router"], macs=[MAC])]
        with patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"):
            await monitor.run()
            await monitor.run()
        self.store.async_save.reset_mock()
        await monitor.close()
        self.store.async_save.assert_awaited_once()

    async def test_an_identity_that_alternates_is_told_only_once_it_holds_and_within_its_daily_share(self):
        """A source that gives two identities in turn wrote a line at each reading (two Yellow boards did)."""
        self.entry.options = {"thresholds": {"attachment_daily_lines": 2}}
        monitor = AddressMonitor(self.hass, self.entry)
        board = row(self.node, [], macs=[MAC])
        self.rows[:] = [board]
        # The share is a day's: the readings of the first day stay on one day whatever the hour the test runs at.
        start = addresses.dt_util.utcnow().replace(hour=8, minute=0, second=0, microsecond=0)

        async def read(minutes, model):
            board["identity"] = [{"field": "manufacturer", "value": "Example Works", "source": "registry"},
                                 {"field": "model", "value": model, "source": "registry"}]
            with patch.object(addresses.dt_util, "utcnow", return_value=start + timedelta(minutes=minutes)), \
                    patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"):
                await monitor.run()

        await read(0, "Board")
        self.record.reset_mock()
        # Five minutes each: neither holds for the ten minutes a change must hold, and nothing is told.
        for step, model in enumerate(("Board rev 2", "Board", "Board rev 2", "Board", "Board rev 2", "Board"), 1):
            await read(5 * step, model)
        self.record.assert_not_called()
        self.assertNotIn("identity_pending", monitor.nodes[self.node], "back to the identity last told: nothing waits")
        # A change that holds is told once, from the identity the Journal last knew.
        await read(40, "Board rev 2")
        await read(45, "Board rev 2")
        self.record.assert_not_called()
        await read(51, "Board rev 2")
        self.assertEqual([(call.kwargs["before"], call.kwargs["after"]) for call in self.record.call_args_list],
                         [("Example Works Board", "Example Works Board rev 2")])
        # A device tells its share of such lines a day and no more, however long each identity held.
        await read(60, "Board")
        await read(71, "Board")
        await read(80, "Board rev 3")
        await read(91, "Board rev 3")
        self.assertEqual(self.record.call_count, 2)
        self.assertEqual(monitor.nodes[self.node]["model"]["value"], "Board rev 3", "the record follows what is read")
        # The next day has its own share.
        await read(24 * 60 + 100, "Board")
        await read(24 * 60 + 111, "Board")
        self.assertEqual(self.record.call_count, 3)

    async def test_a_request_by_hand_has_its_journal_line(self):
        self.entry.options = {"probe_mdns": True, "reverse_dns": True}
        monitor = AddressMonitor(self.hass, self.entry)
        monitor.interrogate_now()
        self.assertEqual([(line["kind"], line["key"], line["facts"]) for line in monitor.pending],
                         [("interrogation_requested", "test", {"probes": ["mdns", "reverse_dns"]})])

    async def test_a_more_precise_identity_is_told_and_a_host_name_is_kept(self):
        monitor = AddressMonitor(self.hass, self.entry)
        printer = row(self.node, [], macs=[MAC])
        self.rows[:] = [printer]
        with patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"):
            await monitor.run()
        self.record.assert_not_called()
        self.runtime.update_topology.assert_called_once()
        self.runtime.request_refresh.assert_not_called()
        self.runtime.update_topology.reset_mock()
        printer["identity"] = [{"field": "manufacturer", "value": "Example Works", "source": "registry"},
                               {"field": "model", "value": "EX-1", "source": "registry"},
                               {"field": "hostname", "value": "printer-office", "source": "dhcp"}]
        start = addresses.dt_util.utcnow()
        await monitor.run()
        # The record shows the new identity at once; the Journal waits for it to hold.
        self.assertEqual(monitor.nodes[self.node]["model"], {"value": "EX-1", "source": "registry"})
        self.record.assert_not_called()
        self.assertEqual(monitor.nodes[self.node]["hostname"], "printer-office")
        self.runtime.update_topology.assert_not_called()
        self.runtime.request_refresh.assert_called_once_with(None)
        with patch.object(addresses.dt_util, "utcnow", return_value=start + timedelta(minutes=11)):
            await monitor.run()
        told = self.record.call_args.kwargs
        self.assertEqual({k: told[k] for k in ("kind", "before", "after", "sources")},
                         {"kind": "identity_updated", "before": "Example Vendor", "after": "Example Works EX-1",
                          "sources": ["registry"]})
        # Dated from the reading that first gave it, not from the one that tells it.
        self.assertLess(abs((addresses.dt_util.parse_datetime(told["occurred_at"]) - start).total_seconds()), 5)
        self.assertNotIn("identity_pending", monitor.nodes[self.node])
        # A host name the source stops reporting is kept; a generic one kept from an earlier
        # version is dropped at the next reading, so it is no longer offered as a name.
        printer["identity"] = printer["identity"][:2]
        await monitor.run()
        self.assertEqual(monitor.nodes[self.node]["hostname"], "printer-office")
        monitor.nodes[self.node]["hostname"] = "linux"
        await monitor.run()
        self.assertNotIn("hostname", monitor.nodes[self.node])

    async def test_a_source_that_stops_reporting_takes_no_identity_back(self):
        monitor = AddressMonitor(self.hass, self.entry)
        printer = row(self.node, [], macs=[MAC], identity=[{"field": "manufacturer", "value": "Example Works", "source": "registry"},
                                                          {"field": "model", "value": "EX-1", "source": "registry"}])
        self.rows[:] = [printer]
        with patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"):
            await monitor.run()
            # The registry device is gone: only the vendor of the MAC prefix is left, then a router's report.
            printer["identity"] = []
            await monitor.run()
            self.assertEqual(monitor.nodes[self.node]["manufacturer"], {"value": "Example Works", "source": "registry"})
            printer["identity"] = [{"field": "manufacturer", "value": "Example", "source": "tplink_router"}]
            await monitor.run()
        self.assertEqual((monitor.nodes[self.node]["manufacturer"]["value"], monitor.nodes[self.node]["model"]["value"]),
                         ("Example Works", "EX-1"), "the last identity a more precise source gave is kept")
        self.record.assert_not_called()
        self.assertEqual(kept_identity({"model": {"value": "EX-2", "source": "registry"}},
                                                 {"model": {"value": "EX-1", "source": "registry"}}),
                         {"model": {"value": "EX-2", "source": "registry"}}, "an equally precise source still corrects it")

    async def test_the_name_of_a_supervision_tool_gives_way_to_the_vendor_without_a_line(self):
        monitor = AddressMonitor(self.hass, self.entry)
        monitor.nodes[self.node] = {"manufacturer": {"value": "Demo Watch", "source": "registry"}, "model": {"value": "EX-9", "source": "tplink_router"}}
        monitor.nodes[self.other] = {"manufacturer": {"value": "Demo Watch", "source": "registry"}, "model": {"value": "Watched", "source": "registry"}}
        self.rows[:] = [row(self.node, [], macs=[MAC], tools=["Demo Watch"]), row(self.other, [], macs=[OTHER], identity=[
            {"field": "manufacturer", "value": "Example Works", "source": "tplink_router"}])]
        self.rows[1]["reports"] = [{**row("probe", [], macs=[OTHER]), "tools": ["Demo Watch"]}]
        with patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"):
            await monitor.run()
        self.assertEqual((monitor.nodes[self.node]["manufacturer"], monitor.nodes[self.node]["model"]["value"]),
                         ({"value": "Example Vendor", "source": "oui"}, "EX-9"))
        self.assertEqual(monitor.nodes[self.other]["manufacturer"], {"value": "Example Works", "source": "tplink_router"})
        self.assertNotIn("model", monitor.nodes[self.other], "the model the tool stated goes with it")
        self.assertNotIn("identity_updated", [call.kwargs["kind"] for call in self.record.call_args_list],
                         "what replaces the tool is a first identity, not a change")

    async def test_a_model_read_from_an_announcement_that_names_no_device_leaves_without_a_line(self):
        monitor = AddressMonitor(self.hass, self.entry)
        monitor.nodes[self.node] = {"manufacturer": {"value": "Example Works", "source": "ssdp"}, "model": {"value": "Wi-Fi Protected Setup Router", "source": "ssdp"}}
        monitor.nodes[self.other] = {"model": {"value": "HASS Bridge 4F", "source": "mdns"}}
        self.rows[:] = [row(self.node, [], macs=[MAC]), row(self.other, [], macs=[OTHER], identity=[{"field": "model", "value": "EX-1", "source": "mdns"}])]
        with patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"):
            await monitor.run()
            self.assertEqual((monitor.nodes[self.node]["manufacturer"]["value"], monitor.nodes[self.node].get("model")), ("Example Works", None), "its maker stays")
            self.assertEqual(monitor.nodes[self.other]["model"], {"value": "EX-1", "source": "mdns"})
            self.assertNotIn("identity_updated", [call.kwargs["kind"] for call in self.record.call_args_list])
            # What Home Assistant itself says of a device is left alone, whatever its words.
            self.rows[1]["identity"] = [{"field": "model", "value": "HASS Bridge 4F", "source": "registry"}]
            await monitor.run()
        self.assertEqual(monitor.nodes[self.other]["model"], {"value": "HASS Bridge 4F", "source": "registry"})

    async def test_a_manufacturer_read_from_a_prefix_that_names_no_maker_leaves_without_a_line(self):
        monitor = AddressMonitor(self.hass, self.entry)
        kept = {"value": "IEEE Registration Authority", "source": "oui"}
        monitor.nodes[self.node] = {"manufacturer": dict(kept), "model": {"value": "EX-9", "source": "registry"}}
        monitor.nodes[self.other] = {"manufacturer": dict(kept)}
        self.rows[:] = [row(self.node, [], macs=[MAC]), row(self.other, [], macs=[OTHER], identity=[
            {"field": "manufacturer", "value": "Example Works", "source": "tplink_router"}])]
        with patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"), patch(
                "custom_components.ha_network_center.addresses.monitor.vendors", AsyncMock(return_value=[])):
            await monitor.run()
        self.assertNotIn("manufacturer", monitor.nodes[self.node])
        self.assertEqual(monitor.nodes[self.node]["model"]["value"], "EX-9", "what another source said stays")
        self.assertEqual(monitor.nodes[self.other]["manufacturer"], {"value": "Example Works", "source": "tplink_router"})
        self.assertNotIn("identity_updated", [call.kwargs["kind"] for call in self.record.call_args_list])

    async def test_wifi_entities_with_nothing_to_measure_are_withdrawn_and_dead_links_are_listed(self):
        switch, wired, wireless, seen, linked = (str(UUID(int=n)) for n in range(11, 16))
        self.entry.data = {"nodes": [
            {"node_id": switch, "name": "Synthetic switch", "node_type": "switch", "inventory_entities": ["presence", "band", "access_point"]},
            {"node_id": wired, "name": "Synthetic desktop", "link": "wired", "inventory_entities": ["band"]},
            {"node_id": wireless, "name": "Synthetic phone", "link": "wifi", "inventory_entities": ["band", "access_point"]},
            {"node_id": seen, "name": "Synthetic console", "link": "wired", "inventory_entities": ["access_point"]},
            {"node_id": linked, "name": "Synthetic camera", "device_id": "gone"}]}
        self.runtime.snapshot = {"nodes": [{"node_id": switch}, {"node_id": wired}, {"node_id": wireless},
                                           {"node_id": seen, "last_wifi_parent_id": "access-point"}, {"node_id": linked}]}
        monitor = AddressMonitor(self.hass, self.entry)
        self.rows[:] = [row(key, []) for key in (switch, wired, wireless, seen, linked)]
        with patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"):
            await monitor.run()
            await monitor.run()
        self.assertEqual([self.stored(key).get("inventory_entities") for key in (switch, wired, wireless, seen)],
                         [["presence"], [], ["band", "access_point"], ["access_point"]],
                         "a client seen on Wi-Fi keeps its entities, whatever its declared link")
        told = [(call.kwargs["kind"], call.kwargs["name"], call.kwargs["facts"]) for call in self.record.call_args_list]
        self.assertEqual(told, [("entities_withdrawn", "Synthetic switch", {"entities": ["band", "access_point"]}),
                                ("entities_withdrawn", "Synthetic desktop", {"entities": ["band"]})], "told once, not at each reading")
        self.assertEqual(monitor.findings["dead_links"], [{"node_id": linked}])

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
                patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"):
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
        with patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"):
            await monitor.run()
        self.assertEqual(self.stored(self.node)["ip"], "192.168.1.60")

    async def test_the_sweep_runs_only_when_it_is_on_and_reports_what_it_covers(self):
        monitor = AddressMonitor(self.hass, self.entry)
        self.adapters.return_value = [{"name": "eth0", "enabled": True,
                                       "ipv4": [{"address": "192.168.1.2", "network_prefix": 29}]}]
        with patch.object(addresses, "resolve_addresses", AsyncMock(return_value=1)) as send:
            await monitor.run()
            send.assert_not_awaited()
            self.assertEqual([str(network) for network in monitor.networks], ["192.168.1.0/29"],
                             "the host's networks are read whether the sweep is on or not")
            self.entry.options = {addresses.ADDRESS_SWEEP: True}
            # Two addresses answer: a configured equipment and a device the inventory does not know.
            self.hass.async_add_executor_job.return_value = [(MAC, "192.168.1.3"), (OTHER, "192.168.1.4"),
                                                             ("02:00:00:00:00:09", "192.168.9.9")]
            self.rows[:] = [row(self.node, ["192.168.1.3"], macs=[MAC]), row("new", ["192.168.1.4"], node=False),
                            {**row("left", ["192.168.1.5"], node=False), "policy": "ignore"}]
            with patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"):
                await monitor.run()
            send.assert_awaited_once_with(["192.168.1.1", "192.168.1.3", "192.168.1.4", "192.168.1.5", "192.168.1.6"])
            assert_published(self.runtime.publish_fields, "address_sweep",
                             {"state": "ok", "addresses": 5, "answered": 2, "unknown": 1})
            self.rows[:] = []
            self.entry.options = {addresses.ADDRESS_SWEEP: True, "disabled_network_sources": ["arp"]}
            await monitor.run()
            assert_published(self.runtime.publish_fields, "address_sweep", {"state": "unavailable", "addresses": 0})
            self.assertEqual(send.await_count, 1, "without the ARP reader a sweep would have nothing to read")
            self.entry.options = {}
            await monitor.run()
            assert_published(self.runtime.publish_fields, "address_sweep", {"state": "off", "addresses": 0})

    async def test_in_a_container_with_a_network_of_its_own_nothing_is_swept_and_the_networks_stay_unknown(self):
        """Home Assistant is then attached to the network between the containers: its 253 addresses are no device of the home."""
        monitor = AddressMonitor(self.hass, self.entry)
        self.adapters.return_value = [{"name": "eth0", "enabled": True, "ipv4": [{"address": "172.18.0.2", "network_prefix": 24}]}]
        self.entry.options = {addresses.ADDRESS_SWEEP: True, "probe_mdns": True}
        self.isolated.return_value = True
        with patch.object(addresses, "resolve_addresses", AsyncMock(return_value=1)) as send, self.assertLogs(addresses._LOGGER, "WARNING"):
            await monitor.run()
            send.assert_not_awaited()
            self.assertEqual(monitor.networks, (), "no network of the home is known: nothing is compared with those of the containers")
            assert_published(self.runtime.publish_fields, "address_sweep", {"state": "isolated", "addresses": 0})
            assert_published(self.runtime.publish_fields, "identity_probes",
                             {**{probe: {"state": "off"} for probe in ("netbios", "snmp")}, "mdns": {"state": "unavailable", "reason": "networks"}})
            # On the network of its machine again (the container was given the network of the host), the sweep runs.
            self.isolated.return_value = False
            await monitor.run()
            self.assertEqual([str(network) for network in monitor.networks], ["172.18.0.0/24"])
            self.assertEqual(send.await_count, 1)

    async def test_a_source_that_stops_giving_addresses_and_stale_ignored_records_are_found(self):
        self.entry.data = {"nodes": [*self.entry.data["nodes"],
                                     {"node_id": str(UUID(int=3)), "name": "Old phone", "inventory_hidden": True, "device_id": "gone"},
                                     {"node_id": str(UUID(int=4)), "name": "Guest phone", "inventory_hidden": True}]}
        old, guest = str(UUID(int=3)), str(UUID(int=4))
        monitor = AddressMonitor(self.hass, self.entry)
        present = row(self.node, ["192.168.1.60"], sources=["tplink_router"], macs=[MAC])
        silent = {**row(self.node, [], macs=[MAC]), "address_gaps": ["tplink_router"]}
        self.rows[:] = [present, row(self.other, []), {**row(old, []), "policy": "ignore"},
                        {**row(guest, ["192.168.1.90"]), "policy": "ignore"}]
        with patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"):
            await monitor.run()
            self.assertEqual(monitor.findings, {"address_gaps": [], "stale_ignored": [], "backbone_changes": [], "dead_links": []})
            self.rows[0] = silent
            start = addresses.dt_util.utcnow()
            with patch.object(addresses.dt_util, "utcnow", return_value=start + timedelta(hours=1)):
                await monitor.run()
            self.assertEqual(monitor.findings["address_gaps"], [], "a gap of an hour is a partial poll, not a finding")
            with patch.object(addresses.dt_util, "utcnow", return_value=start + timedelta(hours=26)):
                await monitor.run()
            self.assertEqual(monitor.findings["address_gaps"],
                             [{"source": "tplink_router", "node_ids": [self.node], "lost": 1}],
                             "the router lists the client for a day without the address it gave before")
            assert_published(self.runtime.publish_fields, "address_findings", monitor.findings)
            self.rows[0] = present
            self.rows[3] = {**row(guest, []), "policy": "ignore"}
            with patch.object(addresses.dt_util, "utcnow", return_value=start + timedelta(days=32)):
                await monitor.run()
        self.assertEqual(monitor.findings["address_gaps"], [], "the address came back")
        self.assertEqual([(item["node_id"], item["listed"]) for item in monitor.findings["stale_ignored"]],
                         [(guest, False), (old, False)], "ignored records no source has seen for thirty days")
        self.assertEqual(self.stored(self.node)["ip"], "192.168.1.60")

    async def test_the_trackers_of_a_record_and_of_its_attached_reports_are_kept_for_its_presence(self):
        monitor = AddressMonitor(self.hass, self.entry)
        report = {**row("report", [], node=False), "trackers": ["device_tracker.synthetic_nmap"]}
        self.rows[:] = [row(self.node, [], trackers=["device_tracker.synthetic_router"], reports=[report])]
        with patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"):
            await monitor.run()
            self.assertEqual(monitor.nodes[self.node]["trackers"],
                             ["device_tracker.synthetic_nmap", "device_tracker.synthetic_router"])
            self.rows[:] = [row(self.node, [])]
            await monitor.run()
        self.assertNotIn("trackers", monitor.nodes[self.node], "a report taken out takes its tracker with it")

    async def test_an_ignored_record_a_tracker_still_places_is_not_stale(self):
        phone, tag, gone = (str(UUID(int=n)) for n in (3, 4, 5))
        self.entry.data = {"nodes": [*self.entry.data["nodes"],
                                     *({"node_id": key, "name": name, "inventory_hidden": True}
                                       for key, name in ((phone, "Phone"), (tag, "Tag"), (gone, "Gone")))]}
        monitor = AddressMonitor(self.hass, self.entry)
        start = addresses.dt_util.utcnow()
        def at(days):
            return (start + timedelta(days=days)).timestamp()
        def ignored(key, **extra):
            return {**row(key, []), "policy": "ignore", **extra}
        self.rows[:] = [ignored(phone), ignored(tag), ignored(gone, located_at=at(-3))]
        with patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"):
            await monitor.run()
            # The phone's GPS reported yesterday, the tag is placed by a report attached to its record,
            # and nothing has placed the third one since three days before the first reading.
            self.rows[:] = [ignored(phone, located_at=at(31)), ignored(tag, reports=[{**row("report", [], node=False), "located_at": at(40)}]),
                            ignored(gone, located_at=at(-3))]
            with patch.object(addresses.dt_util, "utcnow", return_value=start + timedelta(days=32)):
                await monitor.run()
        self.assertEqual([(item["node_id"], item["seen_at"]) for item in monitor.findings["stale_ignored"]], [(gone, at(-3))],
                         "a tracker that places the equipment has seen it, at the time of its report")
        seen = monitor.nodes
        self.assertEqual((seen[phone]["seen_at"], seen[tag]["seen_at"]), (at(31), at(32)), "a report dated after the reading counts from the reading")

    async def test_a_name_its_address_tells_for_certain_is_written_once_on_its_access_point(self):
        router, ap, other = (str(UUID(int=number)) for number in (7, 8, 9))
        self.entry.data = {"nodes": [*self.entry.data["nodes"], {"node_id": router, "name": "Box", "node_type": "router"},
                                     {"node_id": ap, "name": "Hall", "node_type": "access_point", "parent_id": router},
                                     {"node_id": other, "name": "Attic", "node_type": "access_point", "parent_id": router,
                                      "reported_ap_name": "Repeater"}]}
        self.runtime.topology = parse_nodes(self.entry.data["nodes"])
        self.runtime.ap_fills = [{"node_id": ap, "router_id": router, "name": name, "source": "fritz", "count": 4} for name in ("repeater", "*repeater")]
        self.runtime.ap_fills.append({**self.runtime.ap_fills[0], "node_id": str(UUID(int=99))})
        monitor = AddressMonitor(self.hass, self.entry)
        await monitor.run()
        self.assertEqual(self.stored(ap)["reported_ap_name"], "repeater\n*repeater")
        self.assertNotIn("reported_ap_name", self.stored(other), "a name belongs to one access point")
        self.assertEqual([(call.kwargs["kind"], call.kwargs["node"], call.kwargs["after"], call.kwargs["count"], call.kwargs["facts"])
                          for call in self.record.call_args_list],
                         [("access_point_identified", ap, name, 4, {"by": "mac"}) for name in ("repeater", "*repeater")])
        self.record.reset_mock()
        await monitor.run()
        self.record.assert_not_called()

    async def test_a_bssid_the_clients_report_completes_the_declared_radios(self):
        ap = str(UUID(int=8))
        self.entry.data = {"nodes": [*self.entry.data["nodes"], {
            "node_id": ap, "name": "Synthetic access point", "node_type": "access_point",
            "broadcast_ssids": "home", "radio_bssids": "02:00:00:00:10:01@5"}]}
        self.runtime.radio_fills = [
            {"node_id": ap, "ssid": "home", "bssid": "02:00:00:00:10:02", "band_ghz": 2.4, "entity": "sensor.client_bssid"},
            {"node_id": ap, "ssid": "unknown", "bssid": "02:00:00:00:10:03"},
            {"node_id": str(UUID(int=99)), "ssid": "home", "bssid": "02:00:00:00:10:04"}]
        monitor = AddressMonitor(self.hass, self.entry)
        with patch("custom_components.ha_network_center.addresses.monitor.parse_nodes") as parse:
            await monitor.run()
            record = self.stored(ap)
            self.assertEqual(record["wifi_radios"], [
                {"band_ghz": 5, "networks": [{"bssid": "02:00:00:00:10:01"}]},
                {"band_ghz": 2.4, "networks": [{"ssid": "home", "bssid": "02:00:00:00:10:02"}]},
                {"networks": [{"ssid": "home"}]}])
            self.assertFalse({"radio_bssids", "broadcast_ssids"} & set(record), "the radios replace the older lists")
            self.assertEqual({k: self.record.call_args.kwargs[k] for k in ("kind", "after", "sources", "node")},
                             {"kind": "bssid_learned", "after": "home · 02:00:00:00:10:02",
                              "sources": ["sensor.client_bssid"], "node": ap})
            self.record.reset_mock()
            await monitor.run()
            self.record.assert_not_called()
            # A completion the graph refuses is left out, and nothing is told.
            self.runtime.radio_fills = [{"node_id": ap, "ssid": "home", "bssid": "02:00:00:00:10:05"}]
            parse.side_effect = ValueError("ambiguous radio address")
            await monitor.run()
        self.assertEqual(self.stored(ap), record)
        self.record.assert_not_called()

    async def test_schedule_follows_the_period_and_stops_on_unload(self):
        with patch.object(addresses, "async_track_time_interval") as timer, patch.object(addresses, "async_at_started") as started:
            monitor = AddressMonitor(self.hass, self.entry)
            monitor.configure()
            monitor.configure()
            timer.assert_called_once()
            self.assertEqual(timer.call_args.args[2].total_seconds(), 300)
            started.assert_called_once()
            self.assertEqual(self.started, [], "the first schedule waits for Home Assistant to start")
            self.entry.options = {addresses.ADDRESS_SWEEP_MINUTES: 15}
            monitor.configure()
            self.assertEqual(timer.call_args.args[2].total_seconds(), 900)
            self.assertEqual(len(self.started), 1, "a new period reads at once")
            self.entry.options = {addresses.ADDRESS_SWEEP_MINUTES: 15, addresses.ADDRESS_SWEEP: True}
            monitor.configure()
            monitor.configure()
            self.assertEqual(len(self.started), 2, "turning the sweep on reads at once, and only once")
            self.entry.options = {addresses.ADDRESS_SWEEP_MINUTES: 15}
            monitor.configure()
            self.assertEqual(len(self.started), 2, "turning it off has nothing to read")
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
        self.record.reset_mock()
        self.hass.async_add_executor_job.side_effect = OSError()
        with self.assertLogs(addresses._LOGGER, "WARNING") as logs:
            await monitor.tick()
            await monitor.tick()
        self.assertEqual(len(logs.records), 1)
        self.record.assert_called_once()
        self.assertEqual((self.record.call_args.kwargs["kind"], self.record.call_args.kwargs["facts"]),
                         ("discovery_failed", {"mechanism": "addresses", "stage": "arp", "error": "OSError", "automatic": True}),
                         "a failure episode is told once, with the step it failed at and the error type only")
        failed = [item.args[2] for item in self.runtime.run_log.add.call_args_list if item.args[0] == "addresses"]
        self.assertEqual(failed, [{"failed": 1}] * 2, "every failed reading is counted for the day")

    async def test_damaged_address_facts_are_set_aside_at_a_restart_and_the_store_rewritten(self):
        # A text date in a backbone review and an unreadable gap made every reading fail again (#89).
        saved = {"nodes": {
            self.node: {"ip": "192.168.1.5", "ip_source": "arp", "known_since": 10.0,
                        "backbone_change": {"at": "yesterday", "before": "192.168.1.4", "after": "192.168.1.5"}},
            self.other: {"known_since": 10.0, "gap": {"source": "tplink_router", "since": "long ago"}},
        }}
        self.store.async_load.return_value = saved
        monitor = AddressMonitor(self.hass, self.entry)
        with self.assertLogs(addresses._LOGGER, "WARNING") as logs:
            await monitor.restore()
        self.assertEqual(logs.output, ["WARNING:custom_components.ha_network_center.addresses.monitor:Set aside unreadable address facts: count=2"],
                         "the count alone is logged, never an identifier")
        self.assertEqual(monitor.nodes, {self.node: {"ip": "192.168.1.5", "ip_source": "arp", "known_since": 10.0},
                                         self.other: {"known_since": 10.0}},
                         "each equipment keeps its readable facts")
        self.rows[:] = [row(self.node, ["192.168.1.5"], sources=["arp"], macs=[MAC])]
        with patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"):
            await monitor.run()
            await monitor.run()
        self.assertEqual(monitor.findings["backbone_changes"], [])
        self.store.async_save.assert_awaited()
        written = self.store.async_save.call_args.args[0]["nodes"]
        self.assertNotIn("backbone_change", written[self.node])
        self.assertNotIn("gap", written[self.other], "the store is written again without what was set aside")

    async def test_a_reading_counts_itself_the_sweep_the_probes_and_reverse_dns_for_the_day(self):
        monitor = AddressMonitor(self.hass, self.entry)
        self.rows[:] = [row(self.node, ["192.168.1.60"], sources=["tplink_router"], macs=[MAC])]
        swept = {"state": "ok", "addresses": 254, "answered": 38, "unknown": 0}
        monitor.probes.asked_now = {"mdns": (4, 3)}

        async def probes(*_args):
            return None

        async def names(_now):
            monitor.reverse_now = (5, 3)
            return False

        with patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"), \
                patch.object(addresses, "sweep_status", return_value=swept), \
                patch.object(monitor.probes, "run", side_effect=probes), patch.object(monitor, "_ask_names", side_effect=names):
            await monitor.run()
        counted = {item.args[0]: item.args[2:] for item in self.runtime.run_log.add.call_args_list}
        self.assertEqual(counted["addresses"], ({"runs": 1, "replaced": 1}, {"sweep_addresses": 254, "sweep_answered": 38}))
        self.assertEqual(counted["probes"], ({"runs": 1, "mdns_asked": 4, "mdns_answered": 3},))
        self.assertEqual(counted["reverse_dns"], ({"runs": 1, "asked": 5, "named": 3},))
        self.runtime.run_log.add.reset_mock()
        monitor.probes.asked_now = {}

        async def silent(_now):
            return False

        with patch("custom_components.ha_network_center.addresses.monitor.parse_nodes"), \
                patch.object(monitor.probes, "run", side_effect=probes), patch.object(monitor, "_ask_names", side_effect=silent):
            await monitor.run()
        self.assertEqual([item.args[0] for item in self.runtime.run_log.add.call_args_list], ["addresses"],
                         "a reading in which the probes asked nothing counts only as a reading")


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

    def runtime(self, seen, profiles=None, networks=()):
        from custom_components.ha_network_center.runtime.coordinator import Runtime
        from custom_components.ha_network_center.model.topology import Topology

        with patch("custom_components.ha_network_center.storage.incident_journal.Store"):
            target = Runtime(MagicMock(), Topology([]), "synthetic-entry", None)
        target.apply_supervision_options({"identity_profiles": profiles or {}}, refresh=False)
        target.address_monitor = Obj(nodes=seen, networks=networks)
        return target

    def node(self, **fields):
        from custom_components.ha_network_center.model.models import Node

        return Node(UUID(int=1), fields.pop("name", "Synthetic printer"), **fields)

    def test_a_mac_address_behind_a_router_is_said_to_be_out_of_reach(self):
        from ipaddress import IPv4Network

        target = self.runtime({}, networks=(IPv4Network("192.168.50.0/24"),))
        self.assertEqual(target._address_payload(self.node(ip="192.168.10.1"), True),
                         {"ip_source": "manual", "address_missing": ["mac"], "mac_off_link": True},
                         "the address is routed: no source here can read the MAC address behind it")
        self.assertNotIn("mac_off_link", target._address_payload(self.node(ip="192.168.50.9"), True))
        self.assertEqual(target._address_payload(self.node(ip="192.168.10.1", mac_addresses=(MAC,)), True),
                         {"mac_addresses": [MAC], "ip_source": "manual"})
        self.assertNotIn("mac_off_link", self.runtime({})._address_payload(self.node(ip="192.168.10.1"), True),
                         "without the host's networks nothing is said")

    def test_an_address_on_a_network_home_assistant_does_not_see_is_not_asked_for(self):
        from ipaddress import IPv4Network

        from custom_components.ha_network_center.model.models import Node
        from custom_components.ha_network_center.model.topology import Topology

        box, inner, player, client, host, second = (UUID(int=n) for n in range(1, 7))
        def tree(target, **lans):
            target.topology = Topology([
                Node(box, "Box", node_type="gateway", ip="192.168.60.1", lan_subnets=lans.get("box", ""), is_root=True),
                Node(inner, "Router", node_type="router", ip=lans.get("inner_ip", "192.168.50.1"), parent_id=box),
                Node(second, "Garage router", node_type="router", parent_id=box),
                Node(player, "Player", parent_id=box, link="wired", mac_addresses=(MAC,)),
                Node(client, "Client", parent_id=inner, link="wired", mac_addresses=(MAC,)),
                Node(host, "Home Assistant", parent_id=inner, link="wired")])
            target.observer_id = host
            return target
        def payload(target, node, router=None, online=True):
            return target._address_payload(target.topology.nodes[node], online, router)
        target = tree(self.runtime({}, networks=(IPv4Network("192.168.50.0/24"),)))
        away = {"mac_addresses": [MAC], "ip_off_link": str(box)}
        self.assertEqual(payload(target, player), away, "nothing here can read it: the equipment is not asked for it")
        self.assertEqual(payload(target, player, online=False), away)
        self.assertEqual(payload(target, client), {"mac_addresses": [MAC], "address_missing": ["ip"]})
        self.assertEqual(payload(target, client, str(box)), away, "the router that places it wins over the declared one")
        self.assertEqual(payload(target, inner)["address_missing"], ["mac"])
        self.assertEqual(payload(target, second)["address_missing"], ["mac", "ip"], "a router stands on two networks: nothing is said of it")
        self.assertEqual(payload(tree(target, box="192.168.50.0/25"), player)["address_missing"], ["ip"],
                         "the LAN the router declares is one of the networks of Home Assistant")
        self.assertEqual(payload(tree(target, inner_ip="192.168.60.2"), client)["address_missing"], ["ip"],
                         "the network of the observer's own router is seen, whatever address the router holds")
        self.assertEqual(payload(tree(self.runtime({})), player)["address_missing"], ["ip"], "without the host's networks nothing is said")
        observed = tree(target)
        observed.observer_id = box
        self.assertEqual(payload(observed, player)["address_missing"], ["ip"], "an observer that is itself a router sees its own network")
        observed.observer_id = None
        self.assertEqual(payload(observed, player), away)
        self.assertEqual(target._address_payload(Node(player, "Player", parent_id=box, ip="192.168.60.8", mac_addresses=(MAC,)), True),
                         {"mac_addresses": [MAC], "ip_source": "manual"}, "a typed address shows as any other")

    def test_a_radio_equipment_publishes_its_radios_and_a_client_what_they_say_of_it(self):
        from custom_components.ha_network_center.model.radios import Radio, RadioNetwork
        from custom_components.ha_network_center.model.topology import Topology

        target = self.runtime({})
        radios = (Radio(5, "wifi6", 2402, None, (RadioNetwork("home", MAC, "main"),)),)
        ap = self.node(node_type="access_point", wifi_radios=radios, mesh_role="agent")
        target.topology = Topology([ap])
        self.assertEqual(target._radio_payload(ap, {}), {"mesh_role": "agent", "wifi_radios": [
            {"band_ghz": 5, "standard": "wifi6", "max_rate_mbps": 2402,
             "networks": [{"ssid": "home", "bssid": MAC, "purpose": "main"}]}]})
        client = self.node()
        target._deduced_wifi, target._wifi_links = {client.node_id}, {client.node_id: {"wifi_standard": "wifi6"}}
        self.assertEqual(target._radio_payload(client, {client.node_id: "ap"}),
                         {"estimated_wifi_source": "ssid", "wifi_standard": "wifi6"})
        target._deduced_wifi = set()
        self.assertEqual(target._radio_payload(client, {client.node_id: "ap"})["estimated_wifi_source"], "subnet")
        self.assertEqual(target._radio_payload(self.node(), {}), {"wifi_standard": "wifi6"})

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
