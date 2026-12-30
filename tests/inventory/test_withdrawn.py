"""Trackers an integration takes out while their devices are away, on Home Assistant's own registries."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

from homeassistant import config_entries, core, loader
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import category_registry as cr
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import floor_registry as fr
from homeassistant.helpers import frame
from homeassistant.helpers import label_registry as lr

from custom_components.ha_network_center.const import DOMAIN, LOST_SOURCES
from custom_components.ha_network_center.inventory.lifecycle import IDENTITIES, RegistryLifecycle, reconcile
from custom_components.ha_network_center.inventory.known_devices import without_addresses
from custom_components.ha_network_center.inventory.lost_sources import to_review
from custom_components.ha_network_center.model.topology import parse_nodes
from custom_components.ha_network_center.sources.presence import read_trackers, silence, tracker_silence
from custom_components.ha_network_center.sources.provider_settings import SourceStates
from custom_components.ha_network_center.sources.withdrawn import Withdrawal, Withdrawn, withdrawn

ROUTER, PHONE = str(UUID(int=1)), str(UUID(int=2))
MAC, OTHER_MAC = "02:00:00:00:00:01", "02:00:00:00:00:02"
TRACKER = "device_tracker.phone"


def entry_of(domain: str, **data) -> config_entries.ConfigEntry:
    return config_entries.ConfigEntry(domain=domain, title="Demo", data=data, options={}, version=1, minor_version=1, source="user",
                                      unique_id=None, discovery_keys={}, subentries_data=())


class WithdrawnTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.hass = hass = core.HomeAssistant(folder.name)
        frame.async_setup(hass)
        loader.async_setup(hass)
        hass.config_entries = config_entries.ConfigEntries(hass, {})
        await hass.config_entries.async_initialize()
        dr.async_setup(hass)
        await asyncio.gather(*(registry.async_load(hass, load_empty=True) for registry in (fr, lr, cr, ar, dr, er)))
        self.addAsyncCleanup(hass.async_stop, force=True)
        self.devices, self.entities = dr.async_get(hass), er.async_get(hass)
        self.box = entry_of("demo_box")
        self.entry = entry_of(DOMAIN)
        for entry in (self.box, self.entry):
            hass.config_entries._entries[entry.entry_id] = entry
        device = self.listed("phone", MAC)
        self.listed("laptop", OTHER_MAC)
        self.nodes([{"node_id": ROUTER, "name": "Demo router", "node_type": "router", "is_root": True},
                    {"node_id": PHONE, "name": "Demo phone", "mac_addresses": [MAC], "device_id": device, "inventory_tracker": TRACKER,
                     "router_tracker": TRACKER, "tracker_router_id": ROUTER}])
        self.reconciled()

    def nodes(self, nodes):
        object.__setattr__(self.entry, "data", {**self.entry.data, "nodes": nodes})

    def listed(self, name, mac, home=True, entry=None):
        """The router's integration lists a client: its device, its tracker and what it says now."""
        entry = entry or self.box
        device = self.devices.async_get_or_create(config_entry_id=entry.entry_id, connections={("mac", mac)}, name=name)
        self.entities.async_get_or_create("device_tracker", entry.domain, mac, config_entry=entry, device_id=device.id, suggested_object_id=name)
        self.hass.states.async_set(f"device_tracker.{name}", "home" if home else "not_home", {"source_type": "router", "mac": mac})
        return device.id

    def cleaned(self, name="phone", between=None):
        """The integration tidies up: the client's entity goes, then its state (``between`` runs before it), then its device."""
        tracker = f"device_tracker.{name}"
        device = self.entities.async_get(tracker).device_id
        self.entities.async_remove(tracker)
        if between:
            between()
        self.hass.states.async_remove(tracker)
        self.devices.async_remove_device(device)

    def reconciled(self):
        """One reconciliation, as a start or a change of the registries makes it; what the Journal is told."""
        notes: list[dict] = []
        data, _options = reconcile(self.hass, self.entry, notes)
        object.__setattr__(self.entry, "data", data)
        return notes

    def record(self):
        return next(record for record in self.entry.data["nodes"] if record["node_id"] == PHONE)

    def out(self) -> Withdrawn:
        return withdrawn(self.hass, self.entry.data["nodes"], self.entry.data[IDENTITIES])

    def presence(self, disabled=()):
        """What the trackers of the phone say, and why it is without news."""
        states = SourceStates(self.hass, set(disabled))
        states.withdrawn = self.out()
        node = parse_nodes(self.entry.data["nodes"]).nodes[UUID(PHONE)]
        observation, listed = read_trackers(node, states, self.entities, datetime.now(UTC).timestamp())
        return observation, listed, silence(tracker_silence(listed) or {})

    def test_a_client_taken_out_while_it_is_away_loses_nothing_and_comes_back_by_itself(self):
        before = self.record()
        self.assertEqual(self.out(), Withdrawn(), "nothing is taken out while the tracker is there")
        self.assertTrue(self.presence()[0].reachable)
        self.cleaned()
        for _pass in range(2):
            self.assertEqual(self.reconciled(), [], "the Journal is told of no loss")
            self.assertEqual(self.record(), before, "the record keeps its tracker, its router and its device")
        self.assertEqual((to_review(self.entry.data), self.entry.data.get(LOST_SOURCES, {})), ({}, {}), "nothing is to review")
        self.assertEqual(set(self.out().trackers), {TRACKER})
        self.assertEqual(self.out().devices, {before["device_id"]})
        observation, listed, silent = self.presence()
        self.assertIsNone(observation)
        self.assertEqual(listed, [{"entity_id": TRACKER, "integration": "demo_box", "kind": "router", "quality": "unlisted", "gone": True}])
        self.assertEqual(silent, {"cause": "away", "provider": "tracker"}, "it left: its router lists the others, no longer it")
        # It comes back: Home Assistant gives the device and the entity their identifiers back.
        self.listed("phone", MAC)
        self.assertEqual((self.reconciled(), self.record(), self.out()), ([], before, Withdrawn()))
        self.assertTrue(self.presence()[0].reachable)

    def test_the_registries_are_read_while_the_last_state_is_still_there(self):
        """Home Assistant tells the deletion before the entity takes its state away, and the reconciliation starts at once."""
        before, notes = self.record(), []
        self.cleaned(between=lambda: notes.extend(self.reconciled()))
        self.assertEqual((notes, self.reconciled(), self.record()), ([], [], before))

    def test_it_comes_back_under_another_name(self):
        self.cleaned()
        self.reconciled()
        self.listed("other_phone", "02:00:00:00:00:03")
        self.entities.async_update_entity("device_tracker.other_phone", new_entity_id=TRACKER)
        self.listed("phone", MAC)
        name = self.entities.async_get_entity_id("device_tracker", "demo_box", MAC)
        self.assertNotEqual(name, TRACKER, "another client took its name meanwhile")
        self.assertEqual(self.reconciled(), [])
        self.assertEqual((self.record()["router_tracker"], self.record()["inventory_tracker"]), (name, name), "followed by its identity, not by its name")

    def test_one_replaced_for_the_same_address_is_followed_and_another_client_is_not(self):
        """An integration that names its clients anew creates the new tracker, then deletes the former one."""
        phone = self.record()["device_id"]
        self.entities.async_get_or_create("device_tracker", "demo_box", "client-" + MAC.replace(":", "-").upper(), config_entry=self.box,
                                          device_id=phone, suggested_object_id="phone")
        self.hass.states.async_set("device_tracker.phone_2", "home", {"source_type": "router", "mac": MAC})
        self.entities.async_remove(TRACKER)
        self.hass.states.async_remove(TRACKER)
        self.assertEqual(self.out(), Withdrawn(), "its integration lists the same address under another tracker")
        self.assertEqual([(note["kind"], note["facts"]["fields"]) for note in self.reconciled()], [("source_relinked", ["inventory_tracker", "router_tracker"])])
        self.assertEqual((self.record()["router_tracker"], self.record()["tracker_router_id"]), ("device_tracker.phone_2", ROUTER))
        self.assertTrue(self.presence()[0].reachable)

    def test_another_client_of_the_same_name_is_no_replacement(self):
        self.listed("phone_2", "02:00:00:00:00:05")
        before = self.record()
        self.cleaned()
        self.assertEqual((self.reconciled(), self.record()), ([], before), "the phone of somebody else is not followed")

    def test_an_integration_that_is_not_there_says_nothing(self):
        self.cleaned()
        self.reconciled()
        self.hass.states.async_set("device_tracker.laptop", "unavailable")
        self.assertEqual(self.presence()[2]["cause"], "unavailable", "its router does not answer")
        self.assertEqual(self.presence(disabled=["demo_box"])[2]["cause"], "disabled")

    def test_what_is_lost_for_good_is_still_told(self):
        # The integration was removed since: nobody will give the tracker back.
        self.cleaned()
        self.reconciled()
        self.hass.config_entries._entries.pop(self.box.entry_id)
        self.assertEqual(self.out(), Withdrawn())
        self.assertEqual([(note["kind"], note["facts"]["fields"]) for note in self.reconciled()], [("source_lost", ["inventory_tracker", "router_tracker"])])
        self.assertNotIn("router_tracker", self.record())
        self.assertEqual(to_review(self.entry.data), {PHONE: ("router_tracker", "inventory_tracker")})

    def test_a_sensor_or_a_scan_somebody_took_out_is_a_loss(self):
        scan = entry_of("nmap_tracker")
        self.hass.config_entries._entries[scan.entry_id] = scan
        self.listed("scanned", "02:00:00:00:00:04", entry=scan)
        self.entities.async_get_or_create("binary_sensor", "demo_box", "status", config_entry=self.box, suggested_object_id="status")
        self.hass.states.async_set("binary_sensor.status", "on")
        record = {**self.record(), "inventory_tracker": "device_tracker.scanned", "state_entity": "binary_sensor.status"}
        self.nodes([self.entry.data["nodes"][0], record])
        self.reconciled()
        self.cleaned("scanned")
        self.entities.async_remove("binary_sensor.status")
        self.hass.states.async_remove("binary_sensor.status")
        self.assertEqual([note["facts"]["fields"] for note in self.reconciled() if note["kind"] == "source_lost"], [["inventory_tracker", "state_entity"]])
        self.assertEqual(self.record()["router_tracker"], TRACKER)

    def test_a_device_removed_without_its_tracker_is_followed_as_before(self):
        # The tracker the record declares belongs to another integration than its device, which somebody removed.
        maker = entry_of("demo_maker")
        self.hass.config_entries._entries[maker.entry_id] = maker
        device = self.devices.async_get_or_create(config_entry_id=maker.entry_id, connections={("mac", MAC)}, name="Demo phone").id
        self.nodes([self.entry.data["nodes"][0], {key: value for key, value in {**self.record(), "device_id": device}.items() if key != "inventory_tracker"}])
        self.reconciled()
        self.devices.async_remove_device(device)
        self.assertEqual(self.out(), Withdrawn())
        self.assertEqual([note["kind"] for note in self.reconciled()], ["device_relinked"], "to the only other device with its address")

    def test_it_leaves_with_the_address_the_equipment_gives_up(self):
        """A phone that made up another address: nobody gives back the tracker of the former one."""
        self.nodes([self.entry.data["nodes"][0], {**self.record(), "mac_addresses": [MAC, "02:00:00:00:00:05"]}])
        self.reconciled()
        self.cleaned()
        self.reconciled()
        states = SourceStates(self.hass, set())
        states.withdrawn = self.out()
        self.entry.runtime_data = SimpleNamespace(source_states=states)
        left = without_addresses(self.hass, self.entry, self.record(), {MAC})
        self.assertEqual({key for key in ("device_id", "inventory_tracker", "router_tracker", "tracker_router_id") if key in left}, set())
        self.assertEqual(without_addresses(self.hass, self.entry, self.record(), {"02:00:00:00:00:05"}),
                         {**self.record(), "mac_addresses": [MAC]}, "the one of another address stays")
        for unique_id in (MAC, MAC.upper().replace(":", "-"), "01ABC_demo_box_02-00-00-00-00-01", "demo_020000000001_tracker"):
            taken = Withdrawal("entry", "demo_box", "id", unique_id)
            self.assertEqual((taken.follows([OTHER_MAC, MAC]), taken.follows([OTHER_MAC])), (True, False), unique_id)

    async def test_the_readings_know_it_as_soon_as_the_registries_change(self):
        runtime = SimpleNamespace(import_lock=asyncio.Lock(), node_entities=SimpleNamespace(given={}, describe=MagicMock(), wait=AsyncMock()),
                                  topology=None, source_states=SourceStates(self.hass, set()))
        self.entry.runtime_data = runtime
        lifecycle = RegistryLifecycle(self.hass, self.entry)
        self.cleaned()
        await lifecycle.apply()
        self.assertEqual(set(runtime.source_states.withdrawn.trackers), {TRACKER})
        self.listed("phone", MAC)
        await lifecycle.apply()
        self.assertEqual(runtime.source_states.withdrawn, Withdrawn())


if __name__ == "__main__":
    unittest.main()
