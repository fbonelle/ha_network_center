"""The addresses each router keeps: whose they are, which list stands, and what is kept over a restart."""

from __future__ import annotations

from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import MagicMock, patch
from uuid import UUID

from homeassistant.core import State
from homeassistant.util.dt import utc_from_timestamp

from custom_components.ha_network_center.addresses import monitor, router_reservations
from custom_components.ha_network_center.addresses.router_reservations import decode_reservations, read_reservations
from custom_components.ha_network_center.connectors import CONNECTORS
from custom_components.ha_network_center.model.reservations import Reservations

# The first connector that says where its integration lists them, and one address kept in its words.
DOMAIN, RULE = next((domain, found.reservations) for domain, found in CONNECTORS.items() if found.reservations)
KEPT = {RULE.attribute: [{RULE.mac: "02-00-5E-10-00-21", RULE.ip: "192.168.1.57", RULE.name: "nas"}]}
MEANS = {"02:00:5e:10:00:21": ("192.168.1.57", "nas")}
ROUTER, OTHER, POINT = (str(UUID(int=number)) for number in range(1, 4))
SENSOR = "sensor.synthetic_reservations"


class ReadTests(TestCase):
    def setUp(self):
        self.records = [{"node_id": ROUTER, "node_type": "router", "device_id": "box"}, {"node_id": POINT, "node_type": "access_point", "device_id": "point"}]
        self.sensor = Obj(entity_id=SENSOR, domain="sensor", translation_key=RULE.sensor, disabled_by=None, device_id="box")
        self.states = {SENSOR: State(SENSOR, "1", KEPT, last_reported=utc_from_timestamp(50))}
        self.disabled, self.behind = set(), {"entry": {ROUTER}}
        self.hass = MagicMock()
        self.hass.config_entries.async_entries = lambda domain: [Obj(entry_id="entry")] if domain == DOMAIN else []
        registry = self.enterContext(patch.object(router_reservations, "er"))
        registry.async_entries_for_config_entry.side_effect = lambda _registry, _entry: [
            Obj(entity_id="sensor.other", domain="sensor", translation_key="clients", disabled_by=None, device_id="box"), self.sensor]
        self.enterContext(patch.object(router_reservations, "routers_by_entry", side_effect=lambda _hass, _records: self.behind))

    def read(self, before=None):
        return read_reservations(self.hass, Obj(disabled=self.disabled, get=self.states.get), self.records, before or {})

    def test_the_list_belongs_to_the_router_of_its_sensor(self):
        self.assertEqual(self.read(), {ROUTER: Reservations(DOMAIN, 50.0, MEANS)})
        # Without a record on that device, the only router behind the integration entry.
        self.sensor.device_id = None
        self.assertEqual(set(self.read()), {ROUTER})
        self.behind = {"entry": {ROUTER, OTHER}}
        self.assertEqual(self.read(), {}, "two routers: nothing says whose they are")
        self.sensor.device_id = "box"
        self.assertEqual(set(self.read()), {ROUTER}, "its own device says it")
        self.sensor.device_id, self.behind = "point", {}
        self.assertEqual(self.read(), {}, "an access point keeps no address")

    def test_the_last_list_stands_while_the_integration_does_not_answer(self):
        before = self.read()
        for state in (State(SENSOR, "unavailable"), State(SENSOR, "unknown", KEPT), State(SENSOR, "0"), None):
            self.states[SENSOR] = state
            self.assertEqual(self.read(before), {ROUTER: Reservations(DOMAIN, 50.0, MEANS, current=False)}, state)
            self.assertEqual(self.read(), {})
        self.assertEqual(self.read({ROUTER: Reservations("another", 1.0, MEANS)}), {}, "the list of another integration")

    def test_the_list_goes_with_its_sensor_and_with_its_source(self):
        before = self.read()
        self.disabled = {DOMAIN}
        self.assertEqual(self.read(before), {})
        self.disabled, self.sensor.disabled_by = set(), "user"
        self.assertEqual(self.read(before), {})
        self.sensor.disabled_by, self.records = None, []
        self.behind = {}
        self.assertEqual(self.read(before), {}, "its router is no longer configured")

    def test_an_empty_list_is_a_list(self):
        self.states[SENSOR] = State(SENSOR, "0", {RULE.attribute: []}, last_reported=utc_from_timestamp(60))
        self.assertEqual(self.read(), {ROUTER: Reservations(DOMAIN, 60.0, {})})


class StoredTests(TestCase):
    def test_a_list_is_read_back_item_by_item(self):
        kept = Reservations(DOMAIN, 50.0, MEANS)
        self.assertEqual(decode_reservations(kept.stored()), Reservations(DOMAIN, 50.0, MEANS, current=False), "until it is read again")
        damaged = {**kept.stored(), "kept": {**kept.stored()["kept"], "x": ["192.168.1.9", "a"], "02:00:5e:10:00:31": "x", "02:00:5e:10:00:32": ["8.8.8.8", "a"],
                                             "02:00:5e:10:00:33": ["192.168.1.9", 5], "02-00-5E-10-00-34": ["192.168.1.9", "a"], "02:00:5e:10:00:35": [["192.168.1.9"], "a"]}}
        self.assertEqual(decode_reservations(damaged).kept, MEANS)
        for broken in (None, [], {}, {**kept.stored(), "source": 3}, {**kept.stored(), "at": "x"}, {**kept.stored(), "at": 10 ** 400}, {**kept.stored(), "at": 1e13}, {**kept.stored(), "kept": []}):
            self.assertIsNone(decode_reservations(broken), broken)

    def test_the_time_of_a_reading_alone_writes_nothing(self):
        def lasting(at, kept=MEANS):
            return monitor._lasting({"nodes": {}, "reservations": {ROUTER: Reservations(DOMAIN, at, kept).stored()}})
        self.assertEqual(lasting(1.0), lasting(2.0))
        self.assertNotEqual(lasting(1.0), lasting(1.0, {}))
