"""Verify descriptive evidence stays local to its source and its node."""

from ipaddress import ip_address
from types import SimpleNamespace as Obj
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from uuid import UUID

from zeroconf import DNSAddress, DNSCache, DNSPointer, DNSService

from custom_components.ha_network_center.probes import announced
from custom_components.ha_network_center.sources import network_info as info
from custom_components.ha_network_center.model.topology import parse_nodes


class DiscoveryDetailsTests(IsolatedAsyncioTestCase):
    async def test_global_unicast_vendors_only(self):
        with patch.object(info.aiooui, "async_load", new_callable=AsyncMock) as load:
            self.assertEqual(await info.vendors(["bad", "ff:ff:ff:ff:ff:ff",
                                                 "00:00:00:00:00:00", "02:00:00:00:00:01"]), [])
            load.assert_not_awaited()
            with patch.object(info.aiooui, "get_vendor", return_value="Test"):
                self.assertEqual(await info.vendors(["00:11:22:00:00:01"]), ["Test"])
            load.assert_awaited_once()

    async def test_a_prefix_that_names_no_maker_gives_no_vendor(self):
        # IEEE keeps the prefixes it cuts into smaller blocks, and a holder may ask not to be named.
        names = {"00:11:22:00:00:01": "IEEE Registration Authority", "00:11:23:00:00:01": "Private", "00:11:24:00:00:01": "Test"}
        with patch.object(info.aiooui, "async_load", new_callable=AsyncMock), patch.object(info.aiooui, "get_vendor", side_effect=names.get):
            self.assertEqual(await info.vendors(list(names)[:2]), [])
            self.assertEqual(await info.vendors(names), ["Test"])

    async def test_the_vendor_file_still_writes_these_names(self):
        # The two names are those of the bundled file: a rename there would show them again.
        await info.aiooui.async_load()
        self.assertEqual(info.aiooui.get_vendor("70:b3:d5:00:00:01"), "IEEE Registration Authority")
        self.assertEqual(await info.vendors(["70:b3:d5:00:00:01"]), [])

    async def test_unique_ip_and_source_failure(self):
        node = Obj(ip=ip_address("192.0.2.1"), mac_addresses=(), device_id=None)
        graph = Obj(nodes={"a": node, "b": node})
        hass = Obj(config=Obj(components={"ssdp", "zeroconf"}))
        with patch.object(info, "ssdp_devices", side_effect=TimeoutError) as read:
            self.assertEqual(await info.network_info(hass, graph, node), {"oui": []})
            read.assert_not_called()
            del graph.nodes["b"]
            with patch.object(info.zeroconf, "async_get_async_zeroconf", side_effect=KeyError):
                with self.assertLogs(info._LOGGER, "DEBUG") as logs:
                    self.assertEqual(await info.network_info(hass, graph, node), {"oui": []})
                self.assertNotIn("192.0.2.1", str(logs.output))
            read.assert_awaited_once()

    async def test_disabled_native_readers_are_not_invoked(self):
        node = Obj(ip=ip_address("192.0.2.1"), mac_addresses=(), device_id=None)
        hass = Obj(config=Obj(components={"ssdp", "zeroconf"}))
        with (patch.object(info, "ssdp_devices") as ssdp, patch.object(info, "vendors") as oui,
              patch.object(info.zeroconf, "async_get_async_zeroconf") as mdns):
            self.assertEqual(await info.network_info(hass, Obj(nodes={"a": node}), node, {"oui", "ssdp", "mdns"}), {})
            for reader in (ssdp, oui, mdns):
                reader.assert_not_called()

    async def test_details_include_mdns_for_configured_ip(self):
        node_id = UUID(int=1)
        graph = parse_nodes([{"node_id": str(node_id), "name": "Printer", "ip": "192.0.2.4"}])
        cache = DNSCache()
        service = "_ipp._tcp.local."
        instance = "printer." + service
        host = "printer.local."
        cache.async_add_records([
            DNSAddress(host, 1, 1, 60, ip_address("192.0.2.4").packed),
            DNSService(instance, 33, 1, 60, 0, 0, 631, host),
            DNSPointer(service, 12, 1, 60, instance),
        ])
        hass = Obj(config=Obj(components={"zeroconf"}))
        shared = Obj(zeroconf=Obj(cache=cache))
        with patch.object(info.zeroconf, "async_get_async_zeroconf", return_value=shared):
            details = await info.network_info(hass, graph, graph.nodes[node_id])
        self.assertEqual(details.get("mdns"), ["_ipp._tcp · 631"])

    def test_mdns_requires_three_fresh_records_for_same_host(self):
        cache = DNSCache()
        ip = ip_address("192.0.2.4")
        service = "_ipp._tcp.local."
        instance = "demo." + service
        address = DNSAddress("demo.local.", 1, 1, 60, ip.packed)
        srv = DNSService(instance, 33, 1, 60, 0, 0, 631, "demo.local.")
        ptr = DNSPointer(service, 12, 1, 60, instance)
        cache.async_add_records([address, srv])
        self.assertEqual(info.mdns_services(cache, ip), [])
        cache.async_add_records([ptr])
        self.assertEqual(info.mdns_services(cache, ip), ["_ipp._tcp · 631"])
        self.assertEqual(info.mdns_services(cache, ip_address("192.0.2.5")), [])
        with patch.object(announced, "monotonic", return_value=address.created / 1000 + 61):
            self.assertEqual(info.mdns_services(cache, ip), [])

    async def test_the_addresses_that_announce_themselves_are_read_from_what_home_assistant_holds(self):
        cache = DNSCache()
        fresh = DNSAddress("demo.local.", 1, 1, 120, ip_address("192.0.2.4").packed)
        cache.async_add_records([fresh, DNSAddress("demo.local.", 28, 1, 120, ip_address("2001:db8::4").packed),
                                 DNSAddress("gone.local.", 1, 1, 60, ip_address("192.0.2.5").packed)])
        hass = Obj(config=Obj(components={"zeroconf", "ssdp"}))
        roots = [Obj(ssdp_headers={"_remote_addr": ("192.0.2.9", 1900)}), Obj(ssdp_headers={})]
        with (patch.object(info.zeroconf, "async_get_async_zeroconf", return_value=Obj(zeroconf=Obj(cache=cache))),
              patch.object(info.ssdp, "async_get_discovery_info_by_st", AsyncMock(return_value=roots)) as read):
            with patch.object(info, "monotonic", return_value=fresh.created / 1000 + 90):
                self.assertEqual(await info.announcing_addresses(hass, ()), {"mdns": {"192.0.2.4"}, "ssdp": {"192.0.2.9"}})
            read.reset_mock()
            self.assertEqual(await info.announcing_addresses(hass, ("mdns", "ssdp")), {}, "a source turned off is not read")
            read.assert_not_awaited()
        with (patch.object(info.zeroconf, "async_get_async_zeroconf", side_effect=KeyError),
              patch.object(info.ssdp, "async_get_discovery_info_by_st", side_effect=TimeoutError)):
            self.assertEqual(await info.announcing_addresses(hass, ()), {}, "what cannot be read is left out")
        self.assertEqual(await info.announcing_addresses(Obj(config=Obj(components=set())), ()), {})

    async def test_ssdp_filters_sender_and_description(self):
        ip = ip_address("192.0.2.9")
        def record(sender, kind):
            return Obj(ssdp_headers={"_remote_addr": (sender, 1900)}, upnp={"deviceType": kind})
        records = [record(str(ip), "urn:schemas-upnp-org:device:MediaServer:2"),
                   record(str(ip), "invalid"), record("192.0.2.10", "urn:test:device:Foreign:1")]
        with patch.object(info.ssdp, "async_get_discovery_info_by_st", return_value=records):
            self.assertEqual(await info.ssdp_devices(None, ip), ["MediaServer", "UPnP"])


class InteractiveTests(IsolatedAsyncioTestCase):
    def test_conflicting_models_keep_sources(self):
        from custom_components.ha_network_center.inventory.inventory_insights import identify
        facts = [{"field":"model", "value":v, "source":s} for v, s in
                 [("Demo", "ssdp"), ("DEMO", "registry"), ("Other", "tracker")]]
        self.assertEqual(identify(facts), [{"field":"model", "value":"Demo", "sources":["registry","ssdp"]},
                                          {"field":"model", "value":"Other", "sources":["tracker"]}])

    async def test_unavailable_dns_does_not_hide_equipment_result(self):
        import asyncio
        from custom_components.ha_network_center.addresses import on_demand
        node = {"node_id":"d", "ip":"192.0.2.3", "network_router_id":"r"}
        nodes = {"r":{"node_id":"r","ip":"192.0.2.1"}}
        with (patch.object(asyncio.get_running_loop(), "getaddrinfo", side_effect=OSError),
              patch.object(on_demand, "ping", new_callable=AsyncMock, return_value="ok") as probe):
            checks = await on_demand.diagnose(node, nodes, True)
            self.assertEqual([c["result"] for c in checks], ["ok","ok","unavailable","unavailable"])
            self.assertEqual(probe.await_count, 2)
            checks = await on_demand.diagnose(node, nodes, False)
            self.assertTrue(all(c["result"] == "unavailable" for c in checks))
            self.assertEqual(probe.await_count, 2)

    async def test_successful_tls_uses_resolved_address_and_verified_host(self):
        import asyncio
        from unittest.mock import MagicMock
        from custom_components.ha_network_center.addresses import on_demand
        writer = MagicMock()
        writer.wait_closed = AsyncMock()
        with (patch.object(asyncio.get_running_loop(), "getaddrinfo", return_value=[(2, 1, 0, "", ("192.0.2.9",443))]),
              patch.object(asyncio, "open_connection", return_value=(None, writer)) as connect):
            result = await on_demand.diagnose({"node_id":"d"}, {}, False)
        self.assertEqual([row["result"] for row in result], ["unavailable","unavailable","ok","ok"])
        self.assertEqual(connect.await_args.args, ("192.0.2.9", 443))
        self.assertEqual(connect.await_args.kwargs["server_hostname"], on_demand.INTERNET_HOST)
        writer.wait_closed.assert_awaited_once()

    async def test_ping_outcomes(self):
        import asyncio
        from unittest.mock import MagicMock
        from custom_components.ha_network_center.addresses import on_demand
        process = MagicMock()
        with patch.object(asyncio, "create_subprocess_exec", return_value=process) as run:
            self.assertEqual(await on_demand.ping("224.0.0.1"), "unavailable")
            run.assert_not_called()
            for code, expected in [(0,"ok"), (1,"no_reply"), (2,"unavailable")]:
                process.returncode = code
                process.wait = AsyncMock(return_value=code)
                self.assertEqual(await on_demand.ping("192.0.2.1"), expected)

    async def test_distinct_tls_and_dns_failures(self):
        import asyncio
        import ssl
        import socket
        from custom_components.ha_network_center.addresses import on_demand
        loop = asyncio.get_running_loop()
        with patch.object(loop, "getaddrinfo", side_effect=socket.gaierror):
            result = await on_demand.diagnose({}, {}, False)
            self.assertEqual([row["result"] for row in result][-2:], ["dns_failed","unavailable"])
        with patch.object(loop, "getaddrinfo", return_value=[(2,1,0,"",("192.0.2.9",443))]):
            for exc, label in [(ssl.SSLCertVerificationError,"invalid_certificate"),(ConnectionRefusedError,"refused"),(TimeoutError,"timeout")]:
                with patch.object(asyncio, "open_connection", side_effect=exc):
                    self.assertEqual((await on_demand.diagnose({}, {}, False))[-1]["result"], label)


class InventoryVendorTests(IsolatedAsyncioTestCase):
    """An inventory record without a reported manufacturer names its interface vendor."""

    async def test_vendor_only_without_manufacturer_and_when_unambiguous(self):
        rows = [
            {"macs": ["00:11:22:33:44:55"], "identity": []},
            {"macs": ["00:11:22:33:44:56"], "identity": [{"field": "manufacturer", "value": "Reported"}]},
            {"macs": ["00:11:22:33:44:57", "66:77:88:99:aa:bb"], "identity": []},
        ]
        found = {("00:11:22:33:44:55",): ["Synthetic Vendor"],
                 ("00:11:22:33:44:57", "66:77:88:99:aa:bb"): ["One", "Two"]}
        with patch.object(info, "vendors", AsyncMock(side_effect=lambda macs: found.get(tuple(macs), []))):
            await info.add_vendors(rows, ())
        self.assertEqual(rows[0]["vendor"], "Synthetic Vendor")
        self.assertNotIn("vendor", rows[1], "a reported manufacturer wins")
        self.assertNotIn("vendor", rows[2], "two vendors name nothing")

    async def test_the_oui_source_can_be_turned_off(self):
        rows = [{"macs": ["00:11:22:33:44:55"], "identity": []}]
        with patch.object(info, "vendors", AsyncMock(return_value=["Synthetic Vendor"])) as lookup:
            await info.add_vendors(rows, ("oui",))
        lookup.assert_not_awaited()
        self.assertNotIn("vendor", rows[0])
