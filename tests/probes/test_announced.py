"""What a host says of itself over mDNS and UPnP, read from a DNS-SD cache fed by hand and from descriptions."""

from __future__ import annotations

import importlib
from ipaddress import IPv4Address, ip_address
from itertools import permutations
from typing import Any
from unittest import TestCase
from unittest.mock import patch

import dns.message
import dns.rdata
from zeroconf import DNSAddress, DNSCache, DNSPointer, DNSRecord, DNSService, DNSText

from custom_components.ha_network_center.probes import dns_names
from custom_components.ha_network_center.probes.announced import announced_facts, announced_host, mdns_services, names_a_device, upnp_facts

HOST, ADDRESS = "Demo.local.", "192.0.2.40"


def service(kind: str, name: str, *texts: str, port: int = 5000, host: str = HOST) -> list[DNSRecord]:
    """One service a host announces, with what it says of it."""
    kind += ".local."
    name = f"{name}.{kind}"
    return [DNSAddress(host, 1, 1, 120, ip_address(ADDRESS).packed), DNSService(name, 33, 1, 120, 0, 0, port, host), DNSPointer(kind, 12, 1, 120, name),
            DNSText(name, 16, 1, 120, b"".join(bytes([len(text.encode())]) + text.encode() for text in texts))]


def said(*services: list[DNSRecord]) -> dict[str, Any]:
    """What the device of these services says of itself, heard one service after the other."""
    cache, announced = DNSCache(), {}
    for records in services:
        cache.async_add_records(records)
        addresses, heard = announced_host(cache, records[0].name)
        assert addresses == {ADDRESS}
        announced |= heard
    return announced_facts(announced)


class AnnouncedTests(TestCase):
    def test_the_model_a_device_writes(self) -> None:
        for services, model in (
            ([service("_ipp._tcp", "Printer", "ty=Demo printer")], "Demo printer"),
            ([service("_googlecast._tcp", "Speaker", "md=Demo speaker")], "Demo speaker"),
            # One accessory of Apple Home is the device itself, several are what a bridge offers: they erase what was read before.
            ([service("_hap._tcp", "Lamp", "md=Demo lamp", "ci=5")], "Demo lamp"),
            ([service("_hap._tcp", "Lamp", "md=Demo lamp"), service("_hap._tcp", "Again", "md=Demo lamp")], "Demo lamp"),
            ([service("_hap._tcp", "Lamp", "md=Demo lamp"), service("_hap._tcp", "Plug", "md=Demo plug")], ""),
            ([service("_hap._tcp", "Lamp", "md=Demo lamp"), service("_hap._tcp", "Plug", "md=Demo plug"), service("_ipp._tcp", "Printer", "ty=Demo printer")], "Demo printer"),
            # Those Home Assistant offers are the ones of the house.
            ([service("_hap._tcp", "Lamp", "md=Demo lamp"), service("_home-assistant._tcp", "Home", "version=2026.12.3")], ""),
            ([service("_hap._tcp", "Bridge", "md=HASS Bridge 4F")], ""),
            # A Mac also says which system it runs; a file server that borrows its icon does not.
            ([service("_device-info._tcp", "Mac", "model=Mac14,2", "osxvers=23")], "Mac14,2"),
            ([service("_device-info._tcp", "Files", "model=MacPro7,1@ECOLOR=226,226,224", port=9)], ""),
            ([service("_device-info._tcp", "Files", "model=Xserve", port=9)], ""),
            ([service("_device-info._tcp", "Files", "model=Demo NAS", port=9)], "Demo NAS"),
            ([service("_smb._tcp", "Files")], ""),
            # What names no device leaves the word to another service that does.
            ([service("_hap._tcp", "Bridge", "md=HASS Bridge 4F"), service("_ipp._tcp", "Printer", "ty=Demo printer")], "Demo printer"),
            ([service("_airplay._tcp", "Files", "model=MacPro7,1@ECOLOR=226,226,224"), service("_raop._tcp", "Player", "model=Demo player")], "Demo player"),
        ):
            with self.subTest([record.name for records in services for record in records]):
                self.assertEqual(said(*services).get("model"), model)

    def test_the_order_services_are_heard_in_changes_nothing(self) -> None:
        cast = service("_googlecast._tcp", "Living room", "md=Living room TV")
        for heard, facts in (
            # Two programs of one device that each give a model.
            ([cast, service("_demotv._tcp", "Living room", "md=Vision 55", "mf=Acme"), service("_http._tcp", "Page")],
             {"name": "Demo", "model": "Vision 55", "manufacturer": "Acme", "services": ["_demotv._tcp · 5000", "_googlecast._tcp · 5000", "_http._tcp · 5000"]}),
            ([service("_ipp._tcp", "B", "ty=Second"), service("_ipp._tcp", "a", "ty=First", port=631)],
             {"name": "Demo", "model": "First", "services": ["_ipp._tcp · 5000", "_ipp._tcp · 631"]}),
            # Each announces the device under a host name of its own: the one that names it is neither an accessory nor an identifier.
            ([service("_ipp._tcp", "Printer", "ty=Demo 3000"), service("_scanner._tcp", "Scanner", "ty=Demo scanner", host="2CCF67E6C33E0000.local."),
              service("_hap._tcp", "Bridge", "md=HASS Bridge 4F", host="Bridge-4F.local.")],
             {"name": "Demo", "model": "Demo 3000", "services": ["_hap._tcp · 5000", "_ipp._tcp · 5000", "_scanner._tcp · 5000"]}),
            # Two bridges are two accessories, whatever the host names.
            ([service("_hap._tcp", "One", "md=Demo lamp", host="One.local."), service("_hap._tcp", "Two", "md=Demo plug", host="Two.local.")],
             {"name": "One", "model": "", "services": ["_hap._tcp · 5000"]}),
            # An identifier is better than nothing.
            ([service("_meshcop._udp", "Router", host="2CCF67E6C33E0000.local.")], {"name": "2CCF67E6C33E0000", "model": "", "services": ["_meshcop._udp · 5000"]}),
        ):
            for order in permutations(heard):
                with self.subTest([records[1].name for records in order]):
                    self.assertEqual(said(*order), facts)

    def test_a_device_renamed_takes_its_new_name(self) -> None:
        # Its service moved to the new name: the former one offers nothing any more.
        self.assertEqual(said(service("_ipp._tcp", "Printer", host="Attic.local."), service("_ipp._tcp", "Printer", host="Office.local."))["name"], "Office")

    def test_a_text_just_replaced_is_read_no_more(self) -> None:
        former, latest = service("_ipp._tcp", "Printer", "ty=Former"), service("_ipp._tcp", "Printer", "ty=Latest")
        former[-1].created -= 5000
        for order in ((former, latest), (latest, former)):
            cache = DNSCache()
            for records in order:
                cache.async_add_records(records)
            self.assertEqual(announced_facts(announced_host(cache, HOST)[1])["model"], "Latest")

    def test_a_service_nobody_offers_any_more_says_nothing(self) -> None:
        # Its type still points to the service of another host: that one is offered, the former one is not.
        withdrawn = [record for record in service("_ipp._tcp", "Former", "ty=Demo 1000", host="Former.local.") if not isinstance(record, DNSPointer)]
        cache = DNSCache()
        cache.async_add_records([*withdrawn, *service("_ipp._tcp", "Printer", "ty=Demo 3000")])
        self.assertEqual(announced_facts(announced_host(cache, "Former.local.")[1])["model"], "")
        self.assertEqual(announced_facts(announced_host(cache, HOST)[1])["model"], "Demo 3000")

    def test_a_host_nobody_announces_says_nothing(self) -> None:
        cache = DNSCache()
        self.assertEqual(announced_host(cache, HOST)[0], set())
        self.assertEqual((announced_facts({}), mdns_services(cache, IPv4Address(ADDRESS))), ({"model": ""}, []))
        cache.async_add_records(service("_ipp._tcp", "Printer", "ty=Demo 3000"))
        self.assertEqual(mdns_services(cache, IPv4Address(ADDRESS)), ["_ipp._tcp · 5000"])

    def test_the_wi_fi_button_of_an_access_point_gives_its_maker_alone(self) -> None:
        wps = {"deviceType": "urn:schemas-wifialliance-org:device:WFADevice:1", "manufacturer": "Demo maker", "modelName": "Wi-Fi Protected Setup Router",
               "friendlyName": "Demo WPS"}
        self.assertEqual(upnp_facts(wps), {"manufacturer": "Demo maker"})
        box = {**wps, "deviceType": "urn:schemas-upnp-org:device:InternetGatewayDevice:1", "modelName": "Box 7", "friendlyName": "Demo box"}
        self.assertEqual(upnp_facts(box), {"type": "InternetGatewayDevice", "manufacturer": "Demo maker", "model": "Box 7", "name": "Demo box"})

    def test_what_names_no_device_is_known_whoever_read_it(self) -> None:
        for field, value, named in (("model", "Wi-Fi Protected Setup Router", False), ("model", "WiFi Protected Setup AP", False), ("model", "MacPro7,1@ECOLOR=226,226,224", False),
                                    ("model", "HASS Bridge SC", False), ("model", "Mac14,2", True), ("model", "Demo Bridge", True), ("type", "WFADevice", False),
                                    ("type", "InternetGatewayDevice", True), ("manufacturer", "WFADevice", True)):
            self.assertIs(names_a_device(field, value), named, value)

    def test_an_answer_is_read_without_importing_anything(self) -> None:
        # dnspython otherwise loads each type of record at its first use, from the disk, while the event loop waits.
        importlib.reload(dns_names)
        packed = {12: "laptop.lan.", 33: "0 0 80 nas.lan.", 47: "laptop.lan. A PTR"}
        with patch.object(dns.rdata, "import_module", side_effect=AssertionError("a module was imported while an answer was read")):
            for kind, value in packed.items():
                self.assertEqual(dns.rdata.from_text(1, kind, value).rdtype, kind)
            self.assertEqual(type(dns.rdata.get_rdata_class(1, 65280)), type)
