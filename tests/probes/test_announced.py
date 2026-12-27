"""What a host says of itself over mDNS and UPnP, read from a DNS-SD cache fed by hand and from descriptions."""

from __future__ import annotations

import importlib
from ipaddress import ip_address
from typing import Any
from unittest import TestCase
from unittest.mock import patch

import dns.message
import dns.rdata
from zeroconf import DNSAddress, DNSCache, DNSPointer, DNSRecord, DNSService, DNSText

from custom_components.ha_network_center.probes import dns_names
from custom_components.ha_network_center.probes.announced import announced_host, names_a_device, upnp_facts

HOST, ADDRESS = "Demo.local.", "192.0.2.40"


def service(kind: str, name: str, *texts: str, port: int = 5000) -> list[DNSRecord]:
    """One service a host announces, with what it says of it."""
    kind += ".local."
    name = f"{name}.{kind}"
    return [DNSService(name, 33, 1, 120, 0, 0, port, HOST), DNSPointer(kind, 12, 1, 120, name),
            DNSText(name, 16, 1, 120, b"".join(bytes([len(text.encode())]) + text.encode() for text in texts))]


def said(*services: list[DNSRecord]) -> dict[str, Any]:
    """What the host of these services says of itself."""
    cache = DNSCache()
    cache.async_add_records([DNSAddress(HOST, 1, 1, 120, ip_address(ADDRESS).packed), *(record for records in services for record in records)])
    addresses, facts = announced_host(cache, HOST)
    assert addresses == {ADDRESS}
    return facts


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
            ([service("_device-info._tcp", "Files", "model=MacPro7,1@ECOLOR=226,226,224", port=9)], None),
            ([service("_device-info._tcp", "Files", "model=Xserve", port=9)], None),
            ([service("_device-info._tcp", "Files", "model=Demo NAS", port=9)], "Demo NAS"),
            ([service("_smb._tcp", "Files")], None),
        ):
            with self.subTest([record.name for records in services for record in records]):
                self.assertEqual(said(*services).get("model"), model)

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
