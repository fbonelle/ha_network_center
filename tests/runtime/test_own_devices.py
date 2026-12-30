"""The devices of this integration, on Home Assistant's own registries: what each shows and what its page changes."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import UUID

from homeassistant import config_entries, core, loader
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import category_registry as cr
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import floor_registry as fr
from homeassistant.helpers import frame
from homeassistant.helpers import label_registry as lr

from custom_components.ha_network_center.const import DOMAIN, VERSION
from custom_components.ha_network_center.inventory import own_devices
from custom_components.ha_network_center.inventory.lifecycle import RegistryLifecycle, reconcile
from custom_components.ha_network_center.model.models import node_identifier
from custom_components.ha_network_center.model.topology import parse_nodes
from custom_components.ha_network_center.runtime.node_entities import NodeEntities

ROUTER, PRINTER = str(UUID(int=1)), str(UUID(int=2))


def entry_of(domain: str, title: str, **data) -> config_entries.ConfigEntry:
    return config_entries.ConfigEntry(domain=domain, title=title, data=data, options={}, version=1, minor_version=1, source="user",
                                      unique_id=None, discovery_keys={}, subentries_data=())


class RoomRuleTests(unittest.TestCase):
    """The last change of a room wins, on whichever side it was made."""

    def test_every_case(self):
        given = own_devices.Given
        none = frozenset()
        cases = (
            # room of the record, room of the linked device, room of the device, last pass -> device, record
            ("the first start gives the room of the record", "a", None, None, None, "a", "a"),
            ("the first start gives the room of the linked device", None, "l", None, None, "l", None),
            ("a room set on the page before the start becomes the one of the record", "a", "l", "p", None, "a", "p"),
            ("a room set there on a record without one too", None, "l", "p", None, "p", "p"),
            ("nothing moves", "a", "l", "a", given("a", "a", none), "a", "a"),
            ("the panel names another room", "b", "l", "a", given("a", "a", none), "b", "b"),
            ("the panel takes the room out: the linked device decides", None, "l", "a", given("a", "a", none), "l", None),
            ("the page names another room", "a", "l", "p", given("a", "a", none), "p", "p"),
            ("the page names the room of the linked device: the record follows it", "a", "l", "l", given("a", "a", none), "l", None),
            ("the page takes the room out", "a", None, None, given("a", "a", none), None, None),
            ("the linked device moves", None, "m", "l", given(None, "l", none), "m", None),
            ("the linked device leaves its room", None, None, "l", given(None, "l", none), None, None),
            ("the page takes out a room that was only followed", None, "l", None, given(None, "l", none), "l", None),
            ("both sides changed: the panel wins", "b", None, "p", given("a", "a", none), "b", "b"),
        )
        for said, room, linked, current, last, device, record in cases:
            with self.subTest(said):
                self.assertEqual(own_devices.room_to_give(room, linked, current, last), device)
                self.assertEqual(own_devices.chosen_room(room, linked, current, last), record)


class RegistryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.hass = hass = core.HomeAssistant(folder.name)
        frame.async_setup(hass)
        loader.async_setup(hass)
        hass.config_entries = config_entries.ConfigEntries(hass, {})
        await hass.config_entries.async_initialize()
        dr.async_setup(hass)
        # The registries read before others wait for each other.
        await asyncio.gather(*(registry.async_load(hass, load_empty=True) for registry in (fr, lr, cr, ar, dr, er)))
        self.addAsyncCleanup(hass.async_stop, force=True)
        self.devices, self.entities = dr.async_get(hass), er.async_get(hass)
        self.living, self.office = (ar.async_get(hass).async_create(name).id for name in ("Demo living room", "Demo office"))
        self.label = lr.async_get(hass).async_create("Demo label").label_id
        self.other = entry_of("demo_maker", "Demo maker")
        self.entry = entry_of(DOMAIN, "Network Center", nodes=[
            {"node_id": ROUTER, "name": "Demo router", "node_type": "router", "is_root": True},
            {"node_id": PRINTER, "name": "Demo printer", "parent_id": ROUTER}])
        for entry in (self.other, self.entry):
            hass.config_entries._entries[entry.entry_id] = entry
        self.runtime = SimpleNamespace(hass=hass, listeners=set(), last_delta=None, snapshot={}, observer_id=None, import_lock=asyncio.Lock(),
                                       apply_wan_options=MagicMock(), topology=self.topology(), source_states=SimpleNamespace())
        self.target = self.runtime.node_entities = NodeEntities(self.runtime, self.entry.entry_id)
        self.runtime.update_topology = self.update_topology
        self.entry.runtime_data = self.runtime
        await self.target._sync(self.runtime.topology)

    def topology(self):
        return parse_nodes(self.entry.data["nodes"])

    def update_topology(self, topology, _observer):
        self.runtime.topology = topology
        self.target.request_sync()

    def device(self, node=PRINTER):
        return own_devices.node_device(self.hass, self.entry.entry_id, node)

    def record(self, node=PRINTER):
        return next(record for record in self.entry.data["nodes"] if record["node_id"] == node)

    async def panel(self, **fields):
        """A record changed in the panel."""
        nodes = [{**record, **(fields if record["node_id"] == PRINTER else {})} for record in self.entry.data["nodes"]]
        nodes = [{key: value for key, value in record.items() if value is not None} for record in nodes]
        self.hass.config_entries.async_update_entry(self.entry, data={**self.entry.data, "nodes": nodes})
        self.update_topology(self.topology(), None)
        await self.target.wait()

    def linked(self, **fields):
        return self.devices.async_get_or_create(config_entry_id=self.other.entry_id, identifiers={("demo_maker", "printer")},
                                                name="Demo printer", **fields)

    async def test_a_device_says_what_its_record_says(self):
        """Its maker and model, as the row gives them, and the way to its record; nothing is written twice."""
        self.assertEqual(self.device().configuration_url, f"homeassistant://ha_network_center?view=topology&equipment={PRINTER}")
        self.assertEqual((self.device().manufacturer, self.device().model), (None, None))
        row = {"node_id": PRINTER, "identity": {"manufacturer": "Example Works", "manufacturer_source": "oui", "model": "EX-1", "model_source": "manual"}}
        stop = self.target.follow_rows()
        (published,) = self.runtime.listeners
        self.runtime.snapshot = {"nodes": [row]}
        published()
        self.assertEqual((self.device().manufacturer, self.device().model), ("Example Works", "EX-1"))
        self.assertIsNone(self.device(ROUTER).manufacturer, "an equipment without a row keeps what its device says")
        # Another revision that does not concern the identity reads nothing; one that takes a field out clears it.
        self.runtime.snapshot = {"nodes": [{"node_id": PRINTER, "identity": {"manufacturer": "Example Works"}}]}
        self.runtime.last_delta = {"node_changes": {PRINTER: {"effective_status": "online"}}}
        published()
        self.assertEqual(self.device().model, "EX-1")
        self.runtime.last_delta = {"node_changes": {PRINTER: {"identity": {"manufacturer": "Example Works"}}}}
        published()
        self.assertEqual((self.device().manufacturer, self.device().model), ("Example Works", None))
        self.runtime.snapshot, self.runtime.last_delta = {"nodes": [{"node_id": PRINTER}]}, {"node_changes": {}, "node_removed": {PRINTER: ["identity"]}}
        published()
        self.assertIsNone(self.device().manufacturer)
        before = self.device().modified_at
        self.target.describe(self.runtime.topology)
        self.assertEqual(self.device().modified_at, before, "a pass without a change writes nothing")
        stop()
        self.assertEqual(self.runtime.listeners, set())

    async def test_the_last_change_of_a_room_or_a_name_wins(self):
        lifecycle = RegistryLifecycle(self.hass, self.entry)
        lifecycle.schedule = MagicMock()
        stop = self.hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, lifecycle.changed)
        self.addCleanup(stop)

        async def page(**changes):
            """A change made on the page of the device, then what the reconciliation makes of it."""
            lifecycle.schedule.reset_mock()
            self.devices.async_update_device(self.device().id, **changes)
            await self.hass.async_block_till_done()
            lifecycle.schedule.assert_called_once_with()
            await lifecycle.apply()
            await self.target.wait()
            await self.hass.async_block_till_done()
            lifecycle.schedule.assert_called_once_with()
        await self.panel(area_id=self.living)
        await self.hass.async_block_till_done()
        lifecycle.schedule.assert_not_called()
        self.assertEqual(self.device().area_id, self.living)
        await page(area_id=self.office)
        self.assertEqual((self.device().area_id, self.record()["area_id"]), (self.office, self.office))
        await self.panel(area_id=self.living)
        self.assertEqual((self.device().area_id, self.record()["area_id"]), (self.living, self.living))
        # Moved on its page while another edit of the panel is written: the room chosen there is not undone meanwhile.
        self.devices.async_update_device(self.device().id, area_id=self.office)
        await self.panel(family="printers")
        self.assertEqual(self.device().area_id, self.office)
        await lifecycle.apply()
        await self.target.wait()
        self.assertEqual((self.device().area_id, self.record()["area_id"]), (self.office, self.office))
        await page(area_id=None)
        self.assertEqual((self.device().area_id, self.record().get("area_id")), (None, None))
        # One name on both sides: the record takes the one given on the page, which then follows the record again.
        await page(name_by_user="  Demo copier ")
        self.assertEqual((self.record()["name"], self.device().name, self.device().name_by_user), ("Demo copier", "Demo copier", None))
        await self.panel(name="Demo plotter")
        self.assertEqual((self.device().name, self.device().name_by_user), ("Demo plotter", None))
        await page(name_by_user="Demo plotter")
        self.assertEqual((self.record()["name"], self.device().name_by_user), ("Demo plotter", None), "the same name typed again is no other name")
        await page(name_by_user="x" * 200)
        self.assertEqual((self.record()["name"], self.device().name_by_user), ("x" * 120, None), "a record holds 120 characters")
        # A label of the record taken off on the page leaves the record; one added there stays the user's.
        extra = lr.async_get(self.hass).async_create("Demo extra").label_id
        await self.panel(label_ids=[self.label])
        self.assertEqual(self.device().labels, {self.label})
        await page(labels={extra})
        self.assertEqual((self.device().labels, self.record()["label_ids"]), ({extra}, []))

    async def test_a_device_follows_the_room_of_the_one_its_record_is_linked_to(self):
        linked = self.linked()
        self.devices.async_update_device(linked.id, area_id=self.living)
        await self.panel(device_id=linked.id)
        self.assertEqual((self.device().area_id, "area_id" in self.record()), (self.living, False), "the record keeps naming no room")
        self.devices.async_update_device(linked.id, area_id=self.office)
        self.target.describe(self.runtime.topology)
        self.assertEqual(self.device().area_id, self.office)
        # A part of another device is in the room of the whole.
        part = self.devices.async_get_or_create_child(config_entry_id=self.other.entry_id, identifiers={("demo_maker", "tray")},
                                                      name="Demo tray", parent_device_id=linked.id)
        self.assertEqual(own_devices.room_of_link(self.hass, part.id), self.office)
        self.assertIsNone(own_devices.room_of_link(self.hass, "gone"))

    async def test_a_start_takes_what_was_changed_while_the_integration_was_not_loaded(self):
        await self.panel(area_id=self.living)
        self.devices.async_update_device(self.device().id, area_id=self.office, name_by_user="Demo copier")
        data, _ = reconcile(self.hass, self.entry)
        record = next(record for record in data["nodes"] if record["node_id"] == PRINTER)
        self.assertEqual((record["name"], record["area_id"]), ("Demo copier", self.office))
        # A device without a room at the start receives the one of its record.
        self.devices.async_update_device(self.device().id, area_id=None)
        self.target.given.clear()
        await self.panel()
        self.assertEqual(self.device().area_id, self.living)

    async def test_the_events_of_other_devices_ask_nothing(self):
        lifecycle = RegistryLifecycle(self.hass, self.entry)
        lifecycle.schedule = MagicMock()
        self.addCleanup(self.hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, lifecycle.changed))
        self.devices.async_update_device(self.linked().id, area_id=self.living)
        self.devices.async_update_device(self.device().id, sw_version="1")
        await self.hass.async_block_till_done()
        lifecycle.schedule.assert_not_called()

    async def test_nothing_stays_of_a_removed_device(self):
        """Home Assistant keeps a trace of what is removed: neither the address, nor what a user set."""
        await self.panel(mac_addresses=["02:00:00:00:00:21"], area_id=self.living, label_ids=[self.label])
        device = self.device()
        entity = self.entities.async_get_or_create("sensor", DOMAIN, f"{node_identifier(self.entry.entry_id, PRINTER)}_status",
                                                   config_entry=self.entry, device_id=device.id)
        self.entities.async_update_entity(entity.entity_id, name="Demo nickname", area_id=self.office, labels={self.label}, aliases=["Demo alias"])
        self.devices.async_update_device(device.id, name_by_user="Demo copier")
        self.update_topology(parse_nodes([self.record(ROUTER)]), None)
        await self.target.wait()
        self.assertIsNone(self.device())
        (gone,) = [kept for kept in self.devices._deleted_devices.values() if kept.id == device.id]
        self.assertEqual((gone.connections, gone.name_by_user, gone.area_id, gone.labels), (set(), None, None, set()))
        (trace,) = self.entities.deleted_entities.values()
        self.assertEqual((trace.name, trace.area_id, trace.labels, trace.aliases), (None, None, set(), []))

    async def test_the_whole_network_has_a_device_of_its_own(self):
        own_devices.register_network_device(self.hass, self.entry.entry_id, "Network Center")
        network = self.devices.async_get_device_by_identifier((DOMAIN, self.entry.entry_id), self.entry.entry_id)
        self.assertEqual((network.name, network.entry_type, network.sw_version, network.configuration_url),
                         ("Network Center", dr.DeviceEntryType.SERVICE, VERSION, "homeassistant://ha_network_center"))
        self.assertIsNone(own_devices.device_record(self.entry.entry_id, network))
        self.assertEqual(own_devices.device_record(self.entry.entry_id, self.device()), PRINTER)
        # It stands for no record: a pass that removes the devices without one leaves it.
        await self.target._sync(parse_nodes([]))
        self.assertIsNotNone(self.devices.async_get(network.id))
        self.assertIsNone(self.device())


if __name__ == "__main__":
    unittest.main()
