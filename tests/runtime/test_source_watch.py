"""The watch over the sources, on Home Assistant's own registries and configuration entries."""

from __future__ import annotations

import asyncio
import random
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from homeassistant import config_entries, core, loader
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
from custom_components.ha_network_center.runtime import source_watch
from custom_components.ha_network_center.runtime.coordinator import Runtime
from custom_components.ha_network_center.runtime.source_watch import HOLD_SECONDS, SourceWatch, restore_failures
from custom_components.ha_network_center.sources.provider_settings import DISABLED_SOURCES, SourceStates
from custom_components.ha_network_center.sources.source_health import STALE_SECONDS
from custom_components.ha_network_center.sources.withdrawn import Withdrawal, Withdrawn

NAS, LAMP = str(UUID(int=1)), str(UUID(int=2))
START = 1_800_000_000.0
LISTENER = "02005e30ff01"


class SourceWatchTests(unittest.IsolatedAsyncioTestCase):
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
        self.now = START
        self.entry = self.connection(DOMAIN, nodes=[{"node_id": NAS, "name": "Demo NAS", "is_root": True}])
        self.runtime = SimpleNamespace(
            sources=None, source_failures={}, failing_connections={}, snapshot={"nodes": []}, topology=parse_nodes(self.entry.data["nodes"]),
            source_states=SourceStates(hass, set()), save_kept=MagicMock(), request_refresh=MagicMock(),
            agent_watch=SimpleNamespace(quiet_listeners=frozenset, direct_listeners=tuple))
        self.runtime.source_states.started_at = 0.0
        self.runtime.publish_fields = lambda **fields: self.runtime.__dict__.update(fields)
        self.entry.runtime_data = self.runtime
        self.watch = SourceWatch(hass, self.entry, self.runtime)
        self.lines = []
        told = patch.object(source_watch, "record_change", side_effect=lambda _hass, _entry, kind, **facts: self.lines.append((kind, facts)))
        told.start()
        self.addCleanup(told.stop)

    def connection(self, domain, state=ConfigEntryState.LOADED, source="user", kind="hub", reading="local_polling", **data):
        """One configuration entry of an integration, with what its manifest declares."""
        entry = config_entries.ConfigEntry(domain=domain, title="Demo", data=data, options={}, version=1, minor_version=1,
                                           source=source, unique_id=None, discovery_keys={}, subentries_data=())
        self.hass.config_entries._entries[entry.entry_id] = entry
        self.hass.data[loader.DATA_INTEGRATIONS][domain] = loader.Integration(
            self.hass, f"custom_components.{domain}", Path(__file__).parent,
            {"domain": domain, "name": domain, "integration_type": kind, **({"iot_class": reading} if reading else {})})
        self.move(entry, state)
        return entry

    def move(self, entry, state):
        entry._async_set_state(self.hass, state, None)

    def entity(self, entry, name, value="on", *, domain="binary_sensor", disabled=None, device=None, age=0.0, **registry):
        """An entity of a connection, with the state it wrote ``age`` seconds ago; no state for None."""
        attributes = registry.pop("attributes", {})
        item = self.entities.async_get_or_create(domain, entry.domain, name, config_entry=entry, suggested_object_id=name,
                                                 disabled_by=disabled, device_id=device, **registry)
        self.write(item.entity_id, value, age, **attributes)
        return item.entity_id

    def write(self, entity_id, value, age=0.0, **attributes):
        if value is not None:
            self.hass.states.async_set(entity_id, value, attributes, timestamp=self.now - age)

    def tracker(self, entry, name, value="home", **options):
        return self.entity(entry, name, value, domain="device_tracker", capabilities={"tracking_type": "connection"}, **options)

    def read(self, after=0.0, fresh=True):
        """Read the sources ``after`` seconds later; ``fresh`` reads the registries again."""
        self.now += after
        if fresh:
            self.watch._catalog = None
        self.watch._check(self.now)
        return {row["key"]: {name: value for name, value in row.items() if name not in ("key", "name", "native", "provides")}
                for row in self.runtime.sources}

    def told(self):
        found, self.lines = [(kind, facts["sources"], dict(facts["facts"])) for kind, facts in self.lines], []
        return found

    async def test_an_integration_that_no_longer_starts_stays_listed_and_is_told_once_it_lasts(self):
        router = self.connection("demo_router")
        self.tracker(router, "phone")
        self.assertEqual(self.read()["demo_router"], {"state": "active"})
        self.move(router, ConfigEntryState.SETUP_RETRY)
        self.assertEqual(self.read()["demo_router"], {"state": "active"}, "a short stop is nobody's business")
        since = self.now
        # Home Assistant tries again and again: each attempt is neither an answer nor another failure.
        self.move(router, ConfigEntryState.SETUP_IN_PROGRESS)
        self.read(HOLD_SECONDS / 2)
        self.move(router, ConfigEntryState.SETUP_RETRY)
        self.assertEqual((self.read(HOLD_SECONDS / 2 - 1)["demo_router"], self.told()), ({"state": "active"}, []))
        self.assertEqual(self.read(1)["demo_router"], {"state": "failing", "reason": "setup", "since": since})
        self.assertEqual(self.told(), [("source_failed", ["demo_router"], {"reason": "setup", "since": since})])
        self.runtime.request_refresh.assert_called_once_with(None)
        self.move(router, ConfigEntryState.SETUP_IN_PROGRESS)
        self.assertEqual(self.read(60)["demo_router"]["state"], "failing", "an attempt in progress does not say that it answers")
        self.assertEqual(self.told(), [])
        self.move(router, ConfigEntryState.LOADED)
        self.assertEqual(self.read(60)["demo_router"], {"state": "active"}, "the end counts at once")
        self.assertEqual(self.told(), [("source_recovered", ["demo_router"], {"since": since})])
        self.assertEqual((self.runtime.source_failures, self.runtime.failing_connections), ({}, {}))

    async def test_a_connection_whose_entities_are_all_unavailable_fails(self):
        router = self.connection("demo_router")
        phone, laptop = self.tracker(router, "phone"), self.tracker(router, "laptop")
        # A tracker Home Assistant brought back after a start says nothing of the router.
        self.tracker(router, "former", "unavailable", attributes={"restored": True})
        self.write(phone, "unavailable")
        self.read()
        self.assertEqual(self.read(HOLD_SECONDS)["demo_router"], {"state": "active"}, "one client that left is no failure of the router")
        self.write(laptop, "unavailable")
        since = self.now
        self.assertEqual(self.read(HOLD_SECONDS)["demo_router"], {"state": "failing", "reason": "unavailable", "since": since},
                         "the failure is dated by the entities, not by the moment it is read")
        self.write(phone, "not_home")
        self.assertEqual(self.read()["demo_router"], {"state": "active"})

    async def test_only_what_the_source_can_say_tells_whether_it_answers(self):
        router = self.connection("demo_router")
        phone = self.tracker(router, "phone", "unavailable")
        self.entity(router, "restart", "unknown", domain="button")
        self.read()
        self.assertEqual(self.read(HOLD_SECONDS)["demo_router"]["state"], "failing", "a button that stays available reads no client")
        self.entities.async_update_entity(phone, disabled_by=er.RegistryEntryDisabler.USER)
        self.assertNotEqual(self.read()["demo_router"]["state"], "failing")

    async def test_one_connection_of_several_is_a_failure_of_a_part(self):
        first, second = self.connection("demo_gateway"), self.connection("demo_gateway")
        for index, entry in enumerate((first, second)):
            self.entity(entry, f"wan_{index}", original_device_class="connectivity")
            self.tracker(entry, f"client_{index}")
        self.move(second, ConfigEntryState.SETUP_ERROR)
        self.read()
        row = self.read(HOLD_SECONDS)["demo_gateway"]
        self.assertEqual((row["state"], row["failing"], row["total"]), ("partial", 1, 2))
        self.assertEqual(self.runtime.failing_connections, {second.entry_id: "demo_gateway"})
        self.assertEqual(self.told(), [("source_failed", ["demo_gateway"], {"reason": "setup", "failing": 1, "total": 2, "since": row["since"]})])
        self.move(first, ConfigEntryState.SETUP_ERROR)
        row = self.read(60)["demo_gateway"]
        self.assertEqual((row["state"], row["failing"], row["total"], self.told()), ("failing", 2, 2, []), "told once for one episode")

    async def test_the_device_of_an_integration_that_follows_one_is_away_and_never_fails(self):
        screen = self.connection("demo_television", kind="device", reading="local_push")
        device = self.devices.async_get_or_create(config_entry_id=screen.entry_id, connections={("mac", "02:00:5e:10:00:21")})
        self.entity(screen, "screen", "unavailable", domain="media_player", device=device.id)
        self.read()
        self.assertEqual(self.read(HOLD_SECONDS * 3)["demo_television"], {"state": "active", "reason": "device_away"})
        self.move(screen, ConfigEntryState.SETUP_RETRY)
        self.assertEqual((self.read(HOLD_SECONDS)["demo_television"]["state"], self.told()), ("active", []))
        # One device too, but it says something of the network: its silence is one of the source.
        gateway = self.connection("demo_upnp", kind="device")
        self.tracker(gateway, "client", "unavailable")
        self.read()
        self.assertEqual(self.read(HOLD_SECONDS)["demo_upnp"]["state"], "failing")

    async def test_a_source_that_says_nothing_is_silent_and_says_why(self):
        scan = self.connection("demo_scan")
        for index in range(3):
            device = self.devices.async_get_or_create(config_entry_id=scan.entry_id, connections={("mac", f"02:00:5e:10:00:0{index}")})
            self.tracker(scan, f"client_{index}", None, disabled=er.RegistryEntryDisabler.INTEGRATION, device=device.id)
        self.assertEqual(self.read()["demo_scan"], {"state": "silent", "reason": "trackers_off", "count": 3})
        client = next(entity.entity_id for entity in self.entities.entities.values() if entity.platform == "demo_scan")
        self.entities.async_update_entity(client, disabled_by=None)
        self.assertEqual(self.read()["demo_scan"], {"state": "active"}, "one tracker turned on is enough")
        # What nothing uses is offered, and gives nothing: a Wi-Fi name nobody reads.
        phone = self.connection("demo_phone", kind="device")
        self.entity(phone, "ssid", "Demo", domain="sensor", translation_key="ssid", original_name="SSID")
        if "demo_phone" in (rows := self.read()):
            self.assertEqual(rows["demo_phone"], {"state": "silent", "reason": "unused"})
        # A router whose trackers are off but that measures the Internet access still says something.
        gateway = self.connection("upnp")
        self.tracker(gateway, "off", None, disabled=er.RegistryEntryDisabler.INTEGRATION)
        wan = self.entity(gateway, "wan", original_device_class="connectivity")
        self.hass.config_entries._entries[self.entry.entry_id] = self.entry
        object.__setattr__(self.entry, "options", {"wan_connectivity_entity": wan})
        self.assertEqual(self.read()["upnp"], {"state": "active"})

    async def test_clients_that_are_no_longer_read_fail_for_a_reading_on_a_schedule_only(self):
        polled, pushed = self.connection("demo_polled"), self.connection("demo_pushed", reading="local_push")
        self.tracker(polled, "phone")
        self.tracker(pushed, "tablet")
        since = self.now
        self.read()
        self.assertEqual(self.read(STALE_SECONDS)["demo_polled"], {"state": "active"})
        rows = self.read(1)
        self.assertEqual(rows["demo_polled"], {"state": "failing", "reason": "stale", "since": since})
        self.assertEqual(rows["demo_pushed"], {"state": "active"}, "an integration that writes on change may stay quiet")

    async def test_a_connection_that_asks_to_sign_in_says_so(self):
        router = self.connection("demo_router", ConfigEntryState.SETUP_ERROR)
        self.tracker(router, "phone", None)
        with patch.object(config_entries.ConfigEntry, "async_get_active_flows", return_value=iter([{"flow_id": "x"}])):
            self.read()
        with patch.object(config_entries.ConfigEntry, "async_get_active_flows", side_effect=lambda *_: iter([{"flow_id": "x"}])):
            self.assertEqual(self.read(HOLD_SECONDS)["demo_router"]["reason"], "sign_in")

    async def test_a_source_turned_off_or_removed_did_not_come_back(self):
        router = self.connection("demo_router", ConfigEntryState.SETUP_RETRY)
        self.tracker(router, "phone", None)
        self.read()
        self.read(HOLD_SECONDS)
        self.told()
        object.__setattr__(self.entry, "options", {DISABLED_SOURCES: ["demo_router"]})
        self.assertEqual((self.read()["demo_router"], self.told()), ({"state": "off"}, []))
        self.assertEqual(self.runtime.source_failures, {}, "turned on again, it is judged anew")
        object.__setattr__(self.entry, "options", {})
        self.read()
        self.read(HOLD_SECONDS)
        self.told()
        self.entities.async_clear_config_entry(router.entry_id)
        del self.hass.config_entries._entries[router.entry_id]
        self.assertNotIn("demo_router", self.read())
        self.assertEqual((self.told(), self.runtime.source_failures), ([], {}))

    async def test_an_ignored_discovery_and_a_connection_turned_off_are_not_connections(self):
        router = self.connection("demo_router")
        self.tracker(router, "phone")
        self.connection("demo_router", ConfigEntryState.NOT_LOADED, source="ignore")
        stopped = self.connection("demo_router", ConfigEntryState.NOT_LOADED)
        object.__setattr__(stopped, "disabled_by", config_entries.ConfigEntryDisabler.USER)
        self.read()
        self.assertEqual(self.read(HOLD_SECONDS)["demo_router"], {"state": "active"})
        self.assertEqual(len(self.watch._catalog[1]["demo_router"].connections), 1)

    async def test_nothing_fails_before_home_assistant_has_started_and_a_restart_tells_nothing_again(self):
        router = self.connection("demo_router", ConfigEntryState.SETUP_RETRY)
        self.tracker(router, "phone", None)
        self.runtime.source_states.started_at = None
        self.runtime.source_failures = {"demo_router": START - 5000}
        self.assertEqual((self.read(HOLD_SECONDS)["demo_router"], self.told()), ({"state": "active"}, []))
        self.assertEqual(self.runtime.source_failures, {"demo_router": START - 5000}, "what was told holds through the start")
        self.runtime.source_states.started_at = self.now
        self.move(router, ConfigEntryState.SETUP_IN_PROGRESS)
        self.assertEqual(self.read()["demo_router"], {"state": "failing", "reason": "setup", "since": START - 5000})
        self.move(router, ConfigEntryState.SETUP_RETRY)
        self.assertEqual(self.read()["demo_router"]["since"], START - 5000)
        self.assertEqual(self.told(), [], "the failure was told before the restart")

    async def test_the_failures_told_are_read_back_one_by_one(self):
        self.assertEqual(restore_failures(None, START), ({}, 0))
        self.assertEqual(restore_failures(["demo"], START), ({}, 1))
        self.assertEqual(restore_failures({"ok": 5, "late": START + 1, "text": "x", "": 5, "nan": float("nan"), "flag": True, "huge": 10**400}, START),
                         ({"ok": 5.0}, 6))

    async def test_the_wifi_listeners_are_one_source_whose_connections_are_the_listeners(self):
        self.assertNotIn("wifi_listener", self.read(), "a listener is optional: without one there is nothing to speak of")
        broker = self.connection("mqtt", kind="service", reading="local_push")
        first = self.entities.async_get_or_create("sensor", "mqtt", f"hnc_listener_{LISTENER}_status", config_entry=broker).entity_id
        self.write(first, "listening")
        self.assertEqual(self.read()["wifi_listener"], {"state": "active"})
        second = self.entities.async_get_or_create("sensor", "mqtt", "hnc_listener_02005e30ff02_status", config_entry=broker).entity_id
        self.write(second, "unavailable")
        self.read()
        row = self.read(HOLD_SECONDS)["wifi_listener"]
        self.assertEqual((row["state"], row["reason"], row["failing"], row["total"]), ("partial", "listener", 1, 2))
        self.assertEqual(self.runtime.failing_connections, {"02005e30ff02": "wifi_listener"})
        # An agent says itself that its listening is off, or that it is away: its listener is no failure.
        self.runtime.agent_watch.quiet_listeners = lambda: {"02005e30ff02"}
        self.assertEqual(self.read()["wifi_listener"], {"state": "active"})
        self.assertEqual(self.runtime.failing_connections, {})
        self.runtime.agent_watch.quiet_listeners = lambda: {"02005e30ff02", LISTENER}
        self.assertNotIn("wifi_listener", self.read(), "none is left to listen")
        self.runtime.agent_watch.quiet_listeners = frozenset

    async def test_an_equipment_without_news_names_the_source_at_fault(self):
        router, monitor = self.connection("demo_router"), self.connection("demo_monitor")
        phone, probe = self.tracker(router, "phone"), self.entity(monitor, "probe")
        node = parse_nodes([{"node_id": NAS, "name": "Demo NAS", "is_root": True, "state_entity": probe},
                            {"node_id": LAMP, "name": "Demo lamp", "parent_id": NAS}]).nodes
        nas, lamp = node[UUID(NAS)], node[UUID(LAMP)]
        taken = Withdrawal(router.entry_id, "demo_router", "id", "02:00:5e:10:00:32")
        runtime = SimpleNamespace(failing_connections={router.entry_id: "demo_router"},
                                  source_states=SimpleNamespace(withdrawn=Withdrawn({"device_tracker.taken_out": taken})))
        read = {nas.node_id: {}, lamp.node_id: {"trackers": [{"entity_id": phone, "quality": "stale"}]}}

        def at_fault(item, cause):
            return Runtime._source_at_fault(runtime, item, {"cause": cause}, read, self.entities)

        self.assertEqual(at_fault(lamp, "stale"), "demo_router")
        self.assertIsNone(at_fault(lamp, "away"), "an equipment that left is not missing because of a source")
        self.assertIsNone(at_fault(nas, "unavailable"), "its own source answers")
        runtime.failing_connections = {monitor.entry_id: "demo_monitor"}
        self.assertEqual((at_fault(nas, "unavailable"), at_fault(lamp, "stale")), ("demo_monitor", None))
        read[lamp.node_id]["trackers"][0]["quality"] = "disabled"
        runtime.failing_connections = {router.entry_id: "demo_router"}
        self.assertIsNone(at_fault(lamp, "unavailable"), "a tracker turned off was not read")
        read[lamp.node_id]["trackers"] = [{"entity_id": "device_tracker.taken_out", "quality": "unavailable"}]
        self.assertEqual(at_fault(lamp, "unavailable"), "demo_router", "taken out while the device was away, by a router that no longer answers")

    async def test_what_each_source_brings_is_counted(self):
        router, monitor = self.connection("demo_router"), self.connection("demo_monitor")
        self.tracker(router, "phone")
        self.tracker(router, "tablet", "not_home")
        device = self.devices.async_get_or_create(config_entry_id=router.entry_id, connections={("mac", "02:00:5e:10:00:31")})
        probe, service, power = (self.entity(monitor, name) for name in ("probe", "service", "power"))
        self.runtime.topology = parse_nodes([{"node_id": NAS, "name": "Demo NAS", "is_root": True, "state_entity": probe,
                                              "service_entities": [service], "power_sensor": power, "device_id": device.id},
                                             {"node_id": LAMP, "name": "Demo lamp", "parent_id": NAS, "device_id": "gone",
                                              "ip": "192.0.2.20"}])
        self.runtime.snapshot = {"nodes": [{"ip_source": "demo_router", "identity": {"manufacturer_source": "oui"}}, {"ip_source": None}]}
        self.read()
        # Two of its sensors measure the Internet access; one nobody registered counts for no source.
        self.hass.config_entries.async_update_entry(self.entry, options={
            **self.entry.options, "wan_latency_entity": self.entity(monitor, "latency"), "wan_line_entities": [self.entity(monitor, "line"), "sensor.typed_by_hand"]})
        heard = {"mdns": {"192.0.2.20", "192.0.2.99"}, "ssdp": {"192.0.2.98"}}
        with patch.object(source_watch, "announcing_addresses", AsyncMock(return_value=heard)):
            brought = await self.watch.contributions()
        self.assertEqual(brought, {
            "demo_router": {"present": 1, "address": 1, "described": 1}, "oui": {"maker": 1},
            "demo_monitor": {"tested": 1, "services": 1, "measured": 1, "internet": 2}, "mdns": {"announced": 1}},
            "a device that announces itself counts once it is an equipment")

    async def test_the_watch_follows_the_registries_and_the_integrations_and_ends_with_the_entry(self):
        # A registry that saves itself waits for the last write of Home Assistant: that is not the watch's.
        def listeners():
            return {event: count for event, count in self.hass.bus.async_listeners().items() if event != "homeassistant_final_write"}

        before = listeners()
        self.watch.start()
        self.assertIsNotNone(self.runtime.sources)
        router = self.connection("demo_router")
        self.assertIsNotNone(self.watch._soon, "an integration that starts is read once it has settled")
        waiting = self.watch._soon
        self.move(router, ConfigEntryState.SETUP_RETRY)
        self.assertIs(self.watch._soon, waiting, "several changes make one reading")
        self.watch._settled(datetime.now(UTC))
        self.watch.check()
        self.assertIsNotNone(self.watch._catalog)
        self.tracker(router, "phone", None)
        await self.hass.async_block_till_done()
        self.assertIsNone(self.watch._catalog, "a registry that changed is read again")
        self.move(router, ConfigEntryState.LOADED)
        self.watch.stop()
        self.assertEqual((listeners(), self.watch._soon, self.watch._unsubscribe), (before, None, []))

    async def test_a_reading_that_fails_is_logged_once_by_its_type(self):
        self.read()
        with (patch.object(source_watch, "source_catalog", side_effect=ValueError("Demo NAS")),
              self.assertLogs("custom_components.ha_network_center.runtime.refresh_effects", "WARNING") as logs):
            for _ in range(3):
                self.watch._catalog = None
                self.watch.check()
        self.assertEqual(len(logs.output), 1)
        self.assertNotIn("Demo NAS", logs.output[0])
        self.watch.check()
        self.assertEqual(self.watch.effects.failing, {})

    async def test_whatever_the_entities_say_the_sources_are_read(self):
        chance = random.Random(20261225)
        entries = [self.connection(f"demo_{index}", kind=chance.choice(["hub", "device", "service"]),
                                   reading=chance.choice(["local_push", "local_polling", None])) for index in range(6)]
        names = []
        for index in range(40):
            entry = chance.choice(entries)
            names.append(self.entity(entry, f"thing_{index}", domain=chance.choice(["sensor", "binary_sensor", "device_tracker", "button"]),
                                     disabled=chance.choice([None, None, er.RegistryEntryDisabler.USER]),
                                     original_device_class=chance.choice([None, "connectivity", "duration"])))
        for _ in range(120):
            for name in chance.sample(names, 8):
                self.write(name, chance.choice(["home", "not_home", "unavailable", "unknown", "", "9" * 40]), chance.uniform(0, 4000),
                           **chance.choice([{}, {"restored": True}, {"source_type": 7}, {"source_type": "router"}]))
            self.move(chance.choice(entries), chance.choice(list(ConfigEntryState)))
            for key, row in self.read(chance.uniform(1, 900)).items():
                self.assertIn(row["state"], {"active", "partial", "failing", "silent", "off"}, key)
                if row["state"] in ("partial", "failing"):
                    self.assertLessEqual(row["since"], self.now)
                    self.assertLessEqual(row.get("failing", 1), row.get("total", 1))
