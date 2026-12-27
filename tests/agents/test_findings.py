"""What the findings of the agents are worth: who is there, who left, and what a device says of itself."""

from __future__ import annotations

from unittest import TestCase
from unittest.mock import MagicMock

from custom_components.ha_network_center.agents.findings import Findings, newest
from custom_components.ha_network_center.agents.hub import AgentHub
from custom_components.ha_network_center.agents.places import Place
from .bench import ALONE, BOX, GARAGE, NOW, OFFICE, PHONE, PRINTER, FakeLink, device, found, introduce

HOST = "02:00:5e:00:aa:01"
# Two sweeps five minutes apart, and the time one takes.
THERE_SECONDS = 660


class FindingsCase(TestCase):
    def setUp(self):
        self.link = FakeLink()
        hass = MagicMock()
        hass.async_create_task.side_effect = lambda work, _name: work.close()
        self.hub = AgentHub(hass, lambda: None, lambda: None, lambda _agent: None, lambda: NOW)

    def read(self, now: float = NOW, **given) -> Findings:
        return Findings(self.hub.agents.values(), now, **given)

    def addresses(self, mac: str) -> list[str]:
        """The addresses the agents give a device, the latest first."""
        return [address.ip for item in self.read().of((mac,)) for address in item.addresses]

    def says(self, agent_id: str = OFFICE, **functions: bytes) -> None:
        for function, payload in functions.items():
            self.hub.take(self.link, agent_id, f"found/{function}", payload)


class Presence(FindingsCase):
    def test_a_device_the_sweep_finds_is_there_and_one_it_no_longer_finds_left(self):
        introduce(self.hub, self.link, on=("sweep",))
        self.says(sweep=found(device(10), device(11, PHONE, NOW - THERE_SECONDS - 1)))
        read = self.read()
        self.assertEqual(read.presence((PRINTER,)), [{"agent": OFFICE, "kind": "scan", "at": NOW, "quality": "observed", "home": True, "current": True}])
        self.assertEqual([(item["quality"], item["home"]) for item in read.presence((PHONE,))], [("observed", False)])
        self.assertEqual(read.presence(("02:00:5e:00:00:99",)), [], "nothing is said of a device nobody found")

    def test_one_missed_sweep_is_no_departure(self):
        introduce(self.hub, self.link, on=("sweep",))
        self.says(sweep=found(device(10, at=NOW - 400)))
        self.assertTrue(self.read().presence((PRINTER,))[0]["home"])

    def test_the_rhythm_of_the_sweep_says_when_a_device_left(self):
        for every, there in ((60, 180), (3_600, 7_260), (1, 180), (10**9, 7_260), ("often", 660)):
            introduce(self.hub, self.link, on=("sweep",), functions={"sweep": {"state": "on", "at": NOW, "every": every}})
            self.says(sweep=found(device(10, at=NOW - there), device(11, PHONE, NOW - there - 1)))
            read = self.read()
            self.assertEqual([read.presence((mac,))[0]["home"] for mac in (PRINTER, PHONE)], [True, False], every)

    def test_without_a_sweep_silence_says_nothing(self):
        introduce(self.hub, self.link, on=("mdns",))
        self.says(mdns=found(device(10, at=NOW - 5000, name="Printer")))
        self.assertEqual(self.read().presence((PRINTER,))[0]["quality"], "stale")
        introduce(self.hub, self.link, on=("sweep",), at=NOW - 5000)
        self.assertEqual(self.read().presence((PRINTER,))[0]["quality"], "stale", "a sweep that stopped long ago does not either")
        # Even for a device that sweep itself no longer found: an old sweep says nothing of now.
        self.says(mdns=found(device(10, at=NOW - 9000, name="Printer")))
        told = self.read().presence((PRINTER,))[0]
        self.assertEqual((told["quality"], "home" in told), ("stale", False))
        # The same sweep, made just now, says that the device left.
        introduce(self.hub, self.link, on=("sweep",), at=NOW - THERE_SECONDS)
        self.assertEqual([(item["quality"], item["home"]) for item in self.read().presence((PRINTER,))], [("observed", False)])
        introduce(self.hub, self.link, on=("sweep",), at=NOW - THERE_SECONDS - 1)
        self.assertEqual(self.read().presence((PRINTER,))[0]["quality"], "stale", "one second older, it is no longer recent")

    def test_an_agent_that_is_away_says_nothing_of_anyone(self):
        introduce(self.hub, self.link, on=("sweep",))
        self.says(sweep=found(device(10)))
        self.hub.take(self.link, OFFICE, "status", b"offline")
        self.assertEqual([(item["quality"], "home" in item) for item in self.read().presence((PRINTER,))], [("agent_offline", False)])

    def test_the_agent_s_own_host_and_its_router_are_there(self):
        introduce(self.hub, self.link)
        read = self.read()
        self.assertEqual({mac: items[0].addresses[0].ip for mac, items in read.by_mac.items()}, {HOST: "192.168.7.5", BOX: "192.168.7.1"})
        self.assertTrue(read.presence((BOX,))[0]["home"])

    def test_two_agents_each_say_what_they_see(self):
        introduce(self.hub, self.link, on=("sweep",))
        introduce(self.hub, self.link, GARAGE, on=("sweep",))
        self.says(sweep=found(device(10)))
        self.says(GARAGE, sweep=found(device(10, at=NOW - 5000)))
        self.assertEqual({item["agent"]: item["home"] for item in self.read().presence((PRINTER,))}, {OFFICE: True, GARAGE: False})

    def test_that_a_device_left_another_network_says_nothing_of_one_that_is_here(self):
        introduce(self.hub, self.link, networks=ALONE, on=("sweep",))
        self.says(sweep=found(device(11, PHONE, NOW - 5000)))
        elsewhere = {"places": lambda _agent, _network: Place(BOX, None, True)}
        self.assertEqual([item["home"] for item in self.read(**elsewhere).presence((PHONE,))], [False])
        self.assertEqual(self.read(**elsewhere, here=(PHONE,)).presence((PHONE,)), [])
        self.assertEqual([item["home"] for item in self.read(here=(PHONE,)).presence((PHONE,))], [False], "the network of here is one and the same")


class Addressed(FindingsCase):
    def setUp(self):
        super().setUp()
        introduce(self.hub, self.link, networks=ALONE, on=("sweep",))

    def test_a_machine_with_two_addresses_has_both_whichever_was_seen_last(self):
        for first, second in ((0, 3), (3, 0)):
            self.says(sweep=found(device(10, at=NOW - first), device(20, at=NOW - second), device(30, at=NOW - THERE_SECONDS - 5)))
            self.assertEqual(set(self.addresses(PRINTER)), {"192.168.7.10", "192.168.7.20"}, "an address it left long ago is none")

    def test_an_address_just_taken_replaces_the_former_one(self):
        self.says(sweep=found(device(10, at=NOW - 200)), dhcp=found(device(20, at=NOW - 5)))
        self.assertEqual(self.addresses(PRINTER), ["192.168.7.20"])

    def test_an_address_of_no_network_of_the_agent_is_none(self):
        self.says(dhcp=found({"ip": "10.1.2.3", "mac": PHONE, "at": NOW}))
        self.assertEqual(self.addresses(PHONE), [])
        self.assertTrue(self.read().presence((PHONE,))[0]["home"], "the device is there all the same")
        self.assertIsNone(self.read().elsewhere((PHONE,)))


class Described(FindingsCase):
    def test_what_each_function_says_is_gathered_by_mac_address(self):
        introduce(self.hub, self.link, on=("sweep",))
        self.says(sweep=found(device(10)), dhcp=found(device(10, hostname="printer-lan", at=NOW - 50)),
                  mdns=found(device(10, None, name="Demo printer", model="P1", manufacturer="Acme", services=["_ipp._tcp · 631"])),
                  upnp=found(device(10, None, type="Printer", manufacturer="Acme Corp")),
                  names=found(device(10, netbios="PRN01", dns="prn.lan", snmp="prn-snmp", description="Demo OS", model="P1-S", at=NOW - 9)))
        (item,) = self.read().by_mac[PRINTER]
        self.assertEqual((item.hostname, [address.ip for address in item.addresses], item.services), ("printer-lan", ["192.168.7.10"], ("_ipp._tcp · 631",)))
        self.assertEqual({(fact["field"], fact["value"], fact["source"]) for fact in item.facts},
                         {("type", "Printer", "ssdp"), ("manufacturer", "Acme Corp", "ssdp"), ("manufacturer", "Acme", "mdns"), ("model", "P1", "mdns")})
        self.assertEqual({probe: said.get("name") for probe, said in item.names.items()}, {"netbios": "PRN01", "reverse_dns": "prn", "snmp": "prn-snmp"},
                         "a name a service writes freely is no host name")
        self.assertEqual((item.names["snmp"]["description"], item.names["snmp"]["model"]), ("Demo OS", "P1-S"))

    def test_an_address_without_a_device_names_nobody(self):
        introduce(self.hub, self.link, networks=ALONE)
        self.says(mdns=found(device(10, None, name="Printer")))
        self.assertEqual(dict(self.read().by_mac), {})

    def test_an_address_another_device_took_is_the_one_of_the_latest(self):
        introduce(self.hub, self.link, networks=ALONE)
        self.says(sweep=found(device(10, PRINTER, NOW - 4000), device(10, PHONE)), mdns=found(device(10, None, name="phone")))
        read = self.read()
        self.assertEqual((read.by_mac[PHONE][0].names["mdns"]["name"], read.by_mac[PRINTER][0].names), ("phone", {}))
        # The latest reading decides, not the last one listed: the same readings the other way round say the same.
        self.says(sweep=found(device(10, PHONE), device(10, PRINTER, NOW - 4000)), mdns=found(device(10, None, name="phone")))
        read = self.read()
        self.assertEqual((read.by_mac[PHONE][0].names["mdns"]["name"], read.by_mac[PRINTER][0].names), ("phone", {}))
        # And across two functions, whichever of them is read first.
        self.says(sweep=found(device(10, PRINTER, NOW - 4000)), dhcp=found(device(10, PHONE)), mdns=found(device(10, None, name="phone")))
        self.assertEqual(self.read().by_mac[PHONE][0].names["mdns"]["name"], "phone")
        self.says(sweep=found(device(10, PHONE)), dhcp=found(device(10, PRINTER, NOW - 4000)), mdns=found(device(10, None, name="phone")))
        self.assertEqual(self.read().by_mac[PHONE][0].names["mdns"]["name"], "phone")

    def test_the_latest_name_of_each_kind_wins(self):
        introduce(self.hub, self.link)
        introduce(self.hub, self.link, GARAGE)
        self.says(names=found(device(10, netbios="OLD", at=NOW - 500)))
        self.says(GARAGE, names=found(device(10, netbios="NEW")))
        self.assertEqual(self.read().announced((PRINTER,)), {"netbios": {"name": "NEW", "at": NOW}})


class Merged(TestCase):
    def test_the_answers_of_the_integration_and_those_of_the_agents_complete_each_other(self):
        own = {"mdns": {"name": "own", "at": 50, "named_at": 40}, "snmp": {"at": 50, "model": "P1"}, "seen": 9}
        merged = newest(own, {"mdns": {"name": "told", "at": 45}, "snmp": {"name": "sw", "at": 45, "model": "P2"}, "netbios": {"name": "PC", "at": 1}})
        self.assertEqual((merged["mdns"]["name"], merged["snmp"], merged["netbios"]["name"], merged["seen"]),
                         ("told", {"name": "sw", "at": 50, "model": "P1"}, "PC", 9))
        self.assertEqual(newest(own, {"mdns": {"name": "told", "at": 30}})["mdns"]["name"], "own")
