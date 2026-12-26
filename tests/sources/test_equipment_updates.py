"""The updates of the equipment, on Home Assistant's own registries: whose they are, what they say, and what is not known."""

from __future__ import annotations

import asyncio
import random
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import UUID

from homeassistant import config_entries, core, loader
from homeassistant.components.update import UpdateEntity, UpdateEntityFeature
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import category_registry as cr
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import floor_registry as fr
from homeassistant.helpers import frame
from homeassistant.helpers import label_registry as lr

from custom_components.ha_network_center.const import DOMAIN
from custom_components.ha_network_center.model.topology import parse_nodes
from custom_components.ha_network_center.panel import insight_commands
from custom_components.ha_network_center.sources.equipment_updates import equipment_updates

ROUTER, CAMERA, TWIN = (str(UUID(int=number)) for number in (1, 2, 3))
ROUTER_MAC, CAMERA_MAC, SHARED_MAC = "02:00:5e:00:00:01", "02:00:5e:00:00:02", "02:00:5e:00:00:03"


def entry_of(domain: str) -> config_entries.ConfigEntry:
    return config_entries.ConfigEntry(domain=domain, title=domain, data={}, options={}, version=1, minor_version=1, source="user",
                                      unique_id=None, discovery_keys={}, subentries_data=())


class UpdateTests(unittest.IsolatedAsyncioTestCase):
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
        self.entries = {domain: entry_of(domain) for domain in ("demo_maker", "demo_router", DOMAIN)}
        for entry in self.entries.values():
            hass.config_entries._entries[entry.entry_id] = entry
        self.reviews, self.disabled = {}, set()
        self.records = [{"node_id": ROUTER, "name": "Router", "node_type": "router", "is_root": True, "mac_addresses": [ROUTER_MAC]},
                        {"node_id": CAMERA, "name": "Camera", "parent_id": ROUTER, "mac_addresses": [CAMERA_MAC]}]

    def device(self, name, mac=None, domain="demo_maker", **fields):
        return self.devices.async_get_or_create(config_entry_id=self.entries[domain].entry_id, identifiers={(domain, name)}, name=name,
                                                connections={(dr.CONNECTION_NETWORK_MAC, mac)} if mac else set(), **fields)

    def update(self, device, state="off", name="firmware", domain="demo_maker", kind="update", **attributes):
        entry = self.entities.async_get_or_create(kind, domain, f"{device.id}-{name}", device_id=device.id, suggested_object_id=f"{device.name}_{name}")
        if state is not None:
            self.hass.states.async_set(entry.entity_id, state, attributes)
        return entry.entity_id

    def read(self):
        found = equipment_updates(self.hass, tuple(parse_nodes(self.records).nodes.values()), self.reviews, self.disabled)
        return {item["node_id"]: item for item in found}

    async def test_an_update_is_told_with_its_versions(self):
        camera = self.device("camera", CAMERA_MAC)
        entity = self.update(camera, "on", installed_version="v3.0", latest_version="v3.1", title="Demo firmware", in_progress=False, auto_update=False)
        self.assertEqual(self.read(), {CAMERA: {"node_id": CAMERA, "updates": [
            {"entity_id": entity, "state": "available", "title": "Demo firmware", "installed": "v3.0", "latest": "v3.1"}]}})

    async def test_each_state_home_assistant_defines(self):
        camera = self.device("camera", CAMERA_MAC)
        cases = (("current", "off", {"installed_version": "2", "latest_version": "2"}),
                 ("skipped", "off", {"installed_version": "1", "latest_version": "2", "skipped_version": "2"}),
                 ("current", "off", {"installed_version": "2", "latest_version": "2", "skipped_version": "1"}),
                 ("installing", "on", {"installed_version": "1", "latest_version": "2", "in_progress": True}),
                 ("installing", "on", {"in_progress": 0}), ("installing", "off", {"in_progress": 40}),
                 ("available", "on", {"in_progress": None}), ("unknown", "unknown", {"installed_version": "1"}), ("unknown", "unavailable", {}))
        for expected, state, attributes in cases:
            with self.subTest(expected, state=state, attributes=attributes):
                self.update(camera, state, **attributes)
                self.assertEqual(self.read()[CAMERA]["updates"][0]["state"], expected)
        self.update(camera, "off", auto_update=True)
        self.assertTrue(self.read()[CAMERA]["updates"][0]["auto"])

    async def test_home_assistant_s_own_entity_is_read(self):
        """What the update entity of the exact Core writes: an update, an installation under way, a version skipped, then installed."""
        entity, camera = UpdateEntity(), self.device("camera", CAMERA_MAC)
        entity.hass, entity._attr_installed_version, entity._attr_latest_version = self.hass, "1.0", "1.1"
        entity.async_write_ha_state = lambda: None

        def told():
            self.update(camera, entity.state, **entity.state_attributes)
            return self.read()[CAMERA]["updates"][0]["state"]

        self.assertEqual(told(), "available")
        entity._attr_supported_features, entity._attr_in_progress = UpdateEntityFeature.PROGRESS, True
        self.assertEqual(told(), "installing")
        entity._attr_in_progress = False
        await entity.async_skip()
        self.assertEqual(told(), "skipped")
        entity._attr_latest_version = "1.2"
        self.assertEqual(told(), "available", "a newer version is offered again")
        entity._attr_installed_version = "1.2"
        self.assertEqual(told(), "current")

    async def test_the_devices_of_an_equipment_are_those_that_carry_its_address(self):
        """Its linked device, whatever it carries, and the reports of the other integrations; one taken apart is another's."""
        linked, report = self.device("camera"), self.device("client", CAMERA_MAC, "demo_router")
        self.records[1]["device_id"] = linked.id
        first, second = self.update(linked, "off"), self.update(report, "on", domain="demo_router")
        self.assertEqual([item["entity_id"] for item in self.read()[CAMERA]["updates"]], sorted([first, second]))
        self.reviews[report.id] = {"owner": CAMERA, "status": "rejected"}
        self.assertEqual([item["entity_id"] for item in self.read()[CAMERA]["updates"]], [first])
        self.reviews[report.id] = {"owner": ROUTER, "status": "confirmed"}
        self.assertEqual([item["entity_id"] for item in self.read()[ROUTER]["updates"]], [second])

    async def test_an_address_two_records_carry_gives_neither(self):
        self.records[1]["mac_addresses"].append(SHARED_MAC)
        self.records.append({"node_id": TWIN, "name": "Twin", "parent_id": ROUTER, "mac_addresses": [SHARED_MAC]})
        self.update(self.device("shared", SHARED_MAC), "on")
        self.assertEqual(self.read(), {})

    async def test_what_is_not_an_update_of_the_equipment_is_left_out(self):
        camera = self.device("camera", CAMERA_MAC)
        self.update(camera, "on", name="motion", kind="binary_sensor")
        disabled = self.update(camera, "on")
        self.entities.async_update_entity(disabled, disabled_by=er.RegistryEntryDisabler.USER)
        self.assertEqual(self.read(), {}, "neither another entity nor one turned off")
        self.update(self.device("own", ROUTER_MAC, DOMAIN), "on", domain=DOMAIN)
        self.assertEqual(self.read(), {}, "a device of this integration is no source")
        self.update(self.device("router", ROUTER_MAC, "demo_router"), "on", domain="demo_router")
        self.assertIn(ROUTER, self.read())
        self.disabled = {"demo_router"}
        self.assertEqual(self.read(), {}, "a source turned off is not read")

    async def test_the_version_a_device_states_is_told_without_an_update_entity(self):
        self.device("router", ROUTER_MAC, "demo_router", sw_version=" 1.2.0  Build 7 ")
        self.device("camera", CAMERA_MAC)
        self.assertEqual(self.read(), {ROUTER: {"node_id": ROUTER, "updates": [], "version": "1.2.0 Build 7"}})
        self.update(self.device("router", ROUTER_MAC, "demo_router"), None, domain="demo_router")
        found = self.read()[ROUTER]
        self.assertEqual((found["updates"][0]["state"], "version" in found), ("unknown", False), "an entity Home Assistant has not loaded yet")

    async def test_whatever_an_entity_says_is_read(self):
        chance, camera = random.Random(1226), self.device("camera", CAMERA_MAC)
        odd = [None, True, 0, -1, float("nan"), "", " ", "x" * 500, [], {}, "1.0\n2.0"]
        for _ in range(800):
            self.update(camera, chance.choice(["on", "off", "unknown", "7"]), **{key: chance.choice(odd) for key in (
                "installed_version", "latest_version", "skipped_version", "in_progress", "title", "auto_update")})
            (item,) = self.read()[CAMERA]["updates"]
            self.assertIn(item["state"], ("available", "current", "installing", "skipped", "unknown"))
            for key in ("title", "installed", "latest"):
                self.assertTrue(key not in item or (0 < len(item[key]) <= 80 and "\n" not in item[key]))

    async def test_the_command_answers_with_them_and_logs_no_name(self):
        self.update(self.device("camera", CAMERA_MAC), "on", installed_version="1", latest_version="2")
        entry = SimpleNamespace(state=ConfigEntryState.LOADED, options={}, runtime_data=SimpleNamespace(topology=parse_nodes(self.records)))
        self.hass.config_entries.async_entries = lambda domain: [entry]
        target = MagicMock()
        with self.assertLogs(insight_commands._LOGGER, "DEBUG") as logs:
            insight_commands.equipment_updates.__wrapped__(self.hass, target, {"id": 4})
        self.assertEqual([item["node_id"] for item in target.send_result.call_args.args[1]["equipment"]], [CAMERA])
        self.assertIn("followed=1, available=1, version_only=0", logs.output[0])
        self.assertNotIn("camera", logs.output[0].lower())
