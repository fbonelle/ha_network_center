"""The notification of a new device: its facts, its wording, what the probes add and how it is sent."""
import asyncio
import gc
import json
import string
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.core import State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from custom_components.ha_network_center.alerts import discovery_notice, notifications
from custom_components.ha_network_center.runtime import inventory_monitor as monitor
from custom_components.ha_network_center.const import CATALOG_LANGUAGES, DISCOVERY_NOTIFICATIONS, DISCOVERY_NOTIFY_TARGETS, PROBE_OPTIONS
from custom_components.ha_network_center.alerts.discovery_notice import MOST_DEVICES, Words, compose, decode_facts, device_facts
from custom_components.ha_network_center.sources.listeners import LISTENER_SOURCE, Heard, ListenerIndex
from custom_components.ha_network_center.addresses.probe_runner import ProbeRunner
from custom_components.ha_network_center.sources.provider_settings import DISABLED_SOURCES

TRANSLATIONS = Path(__file__).parents[2] / "custom_components/ha_network_center/translations"
LANGUAGES = ("en", *CATALOG_LANGUAGES)
GLOBAL, PRIVATE = "00:00:5e:00:53:47", "02:00:5e:10:00:61"
ROUTER, HALL = "00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002"


def words(language="en"):
    messages = json.loads((TRANSLATIONS / f"{language}.json").read_text())["exceptions"]
    return Words({f"component.ha_network_center.exceptions.{key}.message": value["message"] for key, value in messages.items()}, language)


def row(name="Smart plug", mac=GLOBAL, **values):
    return {"key": f"mac:{mac}", "name": name, "node": None, "device": None, "macs": [mac], "ips": ["192.0.2.47"], "ip_rank": {},
            "policy": "review", "sources": ["arp"], "identity": [], "reports": [], "trackers": [], **values}


def fact(field, value, source="registry", at=0):
    return {"field": field, "value": value, "source": source, "at": at}


class NameTests(TestCase):
    """The name a device is told by, the most useful one first."""

    def facts(self, item, results=None):
        entry = SimpleNamespace(options={}, data={"nodes": []})
        return device_facts(MagicMock(), entry, item, results or {}, 0.0)

    def test_a_device_without_a_name_takes_the_one_it_announces_then_its_host_name_its_maker_and_its_address(self):
        announced = {"mdns": {"name": "plug-living"}}
        for nameless in (GLOBAL, "192.0.2.47", "android"):
            with self.subTest(name=nameless):
                self.assertEqual({key: self.facts(row(nameless), announced).get(key) for key in ("name", "named_by", "inventory_name")},
                                 {"name": "plug-living", "named_by": "mdns", "inventory_name": None})
        host = fact("hostname", "plug-7", "dhcp")
        self.assertEqual(self.facts(row(GLOBAL, identity=[host]))["name"], "plug-7")
        self.assertEqual(self.facts(row(GLOBAL, vendor="Example Devices"))["name"], "Example Devices")
        self.assertEqual(self.facts(row(GLOBAL))["name"], GLOBAL.upper())

    def test_a_host_name_gives_way_to_the_announced_one_and_a_name_given_in_home_assistant_does_not(self):
        announced = {"netbios": {"name": "Tablet-of-Zoe"}}
        found = self.facts(row("android-7", identity=[fact("hostname", "android-7", "synthetic_router")]), announced)
        self.assertEqual((found["name"], found["named_by"], found["inventory_name"]), ("Tablet-of-Zoe", "netbios", "android-7"))
        found = self.facts(row("Kitchen plug"), announced)
        self.assertEqual((found["name"], "named_by" in found), ("Kitchen plug", False))

    def test_the_maker_and_the_model_come_from_the_most_precise_source(self):
        identity = [fact("manufacturer", "From SNMP", "snmp"), fact("manufacturer", "From the router", "synthetic_router"),
                    fact("manufacturer", "From the registry"), fact("model", "M1", "snmp")]
        self.assertEqual(self.facts(row(identity=identity, vendor="From the prefix"))["manufacturer"], "From the registry")
        self.assertEqual(self.facts(row(identity=identity[:2]))["manufacturer"], "From the router")
        found = self.facts(row(identity=identity[:1] + identity[3:], vendor="From the prefix"))
        self.assertEqual((found["manufacturer"], found["model"]), ("From SNMP", "M1"))
        self.assertEqual(self.facts(row(vendor="From the prefix"))["manufacturer"], "From the prefix")

    def test_a_private_address_says_so_and_two_addresses_name_none(self):
        self.assertTrue(self.facts(row(mac=PRIVATE))["private"])
        self.assertNotIn("private", self.facts(row()))
        self.assertNotIn("private", self.facts(row(macs=[PRIVATE, GLOBAL])))
        self.assertNotIn("ip", self.facts(row(ips=["192.0.2.47", "192.0.2.48"])))

    def test_a_text_from_the_network_is_one_short_printable_line(self):
        found = self.facts(row(GLOBAL), {"mdns": {"name": "a\n\u202eb\x00c" + "d" * 200}})
        self.assertTrue(found["name"].isprintable())
        self.assertLessEqual(len(found["name"]), 80)


class PlaceTests(TestCase):
    """Where a new device is: what its router names, and what a Wi-Fi listener hears."""

    def facts(self, attributes=None, heard=None, state="home", options=None, reported=None, doubted=(), **values):
        now = 1000.0
        hass = MagicMock()
        states = {}
        if attributes is not None:
            at = dt_util.utc_from_timestamp(now if reported is None else reported)
            states["device_tracker.new"] = State("device_tracker.new", state, {"source_type": "router", **attributes},
                                                 last_reported=at, last_updated=at, last_changed=at)
        if heard:
            states["device_tracker.heard"] = State("device_tracker.heard", "home", {"ssid": "Demo-IoT"})
        hass.states.get = states.get
        sources = SimpleNamespace(radios={"02:00:5e:00:00:01": HALL}, ap_macs={},
                                  ap_names={(ROUTER, "hall"): [HALL], (ROUTER, "twice"): [HALL, ROUTER]})
        topology = SimpleNamespace(declared_radios=sources, nodes={ROUTER: SimpleNamespace(name="Demo router"), HALL: SimpleNamespace(name="Hall access point")})
        entry = SimpleNamespace(options=options or {}, data={"nodes": [{"node_id": HALL, "name": "Hall access point"}]},
                                runtime_data=SimpleNamespace(topology=topology, named_access_points=SimpleNamespace(doubted={(ROUTER, key): 0.0 for key in doubted})))
        clients = {GLOBAL: Heard("device_tracker.heard", "02:00:5e:00:00:01", 2.4, now)} if heard else {}
        registry = SimpleNamespace(async_get=lambda _entity: SimpleNamespace(platform="tplink_router"))
        with patch.object(discovery_notice.er, "async_get", return_value=registry), patch.object(discovery_notice, "is_listener_tracker", return_value=False), \
                patch.object(discovery_notice, "tracker_router", return_value=ROUTER), patch.object(discovery_notice.ListenerIndex, "read", return_value=ListenerIndex()), \
                patch.object(discovery_notice, "heard_clients", return_value=clients):
            found = device_facts(hass, entry, row(trackers=["device_tracker.new"], **values), {}, now)
        return {key: found[key] for key in ("link", "band", "access_point", "network", "router", "interface_of") if key in found}

    def test_the_router_names_the_link_the_band_and_the_access_point(self):
        self.assertEqual(self.facts({"connection": "host", "band": "5G", "ap_name": "Hall", "ssid": "Demo-Home"}),
                         {"link": "wifi", "band": "5", "access_point": "Hall access point", "network": "Demo-Home", "router": "Demo router"})
        self.assertEqual(self.facts({"connection": "wired", "ap_name": "Hall"}), {"router": "Demo router"},
                         "a router says it of the Wi-Fi clients of an access point outside its mesh too: no cable is told")
        self.assertEqual(self.facts({"connection": "host", "ap_name": "Attic"})["access_point"], "Attic", "an access point nobody declared")
        self.assertEqual(self.facts({"connection": "host", "ap_name": "Twice"})["access_point"], "Twice", "two of that name: none is guessed")
        self.assertEqual(self.facts({}), {"router": "Demo router"})

    def test_a_router_that_does_not_see_the_device_or_spoke_long_ago_places_nothing(self):
        self.assertEqual(self.facts({"connection": "host"}, state="not_home"), {})
        self.assertEqual(self.facts({"connection": "host"}, reported=100.0), {})
        self.assertEqual(self.facts(), {})

    def test_what_a_listener_hears_completes_the_router_and_corrects_a_cable(self):
        heard = {"link": "wifi", "band": "2.4", "access_point": "Hall access point", "network": "Demo-IoT"}
        self.assertEqual(self.facts(heard=True), heard)
        self.assertEqual(self.facts({"connection": "wired"}, heard=True), heard, "the router sees that access point's clients on a cable")
        self.assertEqual(self.facts({"connection": "host", "band": "5G"}, heard=True), {**heard, "band": "5", "router": "Demo router"})
        self.assertEqual(self.facts(heard=True, options={DISABLED_SOURCES: [LISTENER_SOURCE]}), {}, "its source is turned off")

    def test_an_access_point_its_router_names_for_everybody_is_not_told_of_a_newcomer(self):
        named = {"connection": "host", "band": "5G", "ap_name": "Hall"}
        self.assertEqual(self.facts(named, doubted=[ROUTER])["access_point"], "Hall access point", "another one is doubted")
        self.assertEqual(self.facts(named, doubted=[HALL]), {"link": "wifi", "band": "5", "router": "Demo router"})
        self.assertEqual(self.facts({"connection": "host"}, heard=True, doubted=[ROUTER])["access_point"], "Hall access point", "what is heard is told")

    def test_a_probable_interface_of_a_configured_equipment_is_named(self):
        self.assertEqual(self.facts(suggested_owner=HALL), {"interface_of": "Hall access point"})


class WordingTests(TestCase):
    def setUp(self):
        self.now = dt_util.now().replace(hour=12, minute=5).timestamp()
        self.plug = {"key": f"mac:{GLOBAL}", "name": "plug-living", "named_by": "mdns", "manufacturer": "Example Devices", "model": "Plug S",
                     "link": "wifi", "band": "2.4", "access_point": "Hall access point", "network": "Demo-IoT", "ip": "192.0.2.47",
                     "mac": GLOBAL.upper(), "at": self.now}

    def test_one_device_says_everything_known_one_line_per_subject(self):
        notice = compose([self.plug], words("fr"))
        self.assertEqual(notice.title, "Nouvel appareil\u00a0: plug-living")
        self.assertEqual(notice.lines, (
            "Fabricant\u00a0: Example Devices · Modèle\u00a0: Plug S",
            "Wi-Fi 2,4\u00a0GHz · Hall access point · réseau Demo-IoT",
            f"IP 192.0.2.47 · MAC {GLOBAL.upper()}",
            "Nom annoncé par l’appareil (mDNS)",
            "Vu pour la première fois à 12:05"))
        self.assertEqual((notice.path, notice.action), ("/ha_network_center?view=inventory&equipment=mac%3A00%3A00%3A5e%3A00%3A53%3A47", "Voir la fiche"))

    def test_what_is_not_known_is_left_out(self):
        self.assertEqual(compose([{"name": "Demo"}], words()).lines, ())
        self.assertEqual(compose([{"name": "Demo"}], words()).path, "/ha_network_center?view=inventory")
        lines = compose([{"name": "Demo", "router": "Demo router", "private": True, "interface_of": "Hall",
                          "inventory_name": "android-7"}], words()).lines
        self.assertEqual(lines, ("Seen by Demo router", "In the inventory: android-7", "Probably an interface of Hall",
                                 "Private MAC address: this may be a device you already know"))
        self.assertEqual(compose([{"name": "Demo", "router": "Demo router"}], words()).lines, ("Seen by Demo router",))

    def test_a_notice_delayed_to_another_day_names_that_day(self):
        self.assertRegex(compose([{"name": "Demo", "at": self.now - 86400 * 3}], words()).lines[0], r"^First seen at 12:05 \(\d{4}-\d\d-\d\d\)$")

    def test_several_devices_take_a_line_each_and_the_rest_is_counted(self):
        phone = {"name": "android-7", "private": True, "link": "wifi", "access_point": "Attic", "ip": "192.0.2.61"}
        notice = compose([self.plug, phone, {"name": "Example Devices", "manufacturer": "Example Devices", "mac": GLOBAL.upper()}], words())
        self.assertEqual(notice.title, "3 new devices")
        self.assertEqual(notice.lines, ("• plug-living — Example Devices, Wi-Fi 2.4\u00a0GHz, Hall access point, 192.0.2.47",
                                        "• android-7 — private address, Wi-Fi, Attic, 192.0.2.61", f"• Example Devices — {GLOBAL.upper()}"))
        self.assertEqual((notice.path, notice.action), ("/ha_network_center?view=inventory&category=new_devices", "See the new devices"))
        many = compose([{"name": f"Device {n}"} for n in range(MOST_DEVICES + 4)], words())
        self.assertEqual((len(many.lines), many.lines[-1]), (MOST_DEVICES + 1, "… and 4 more"))

    def test_every_language_has_every_sentence_with_the_same_values(self):
        def fields(text):
            return sorted(name for _, name, _, _ in string.Formatter().parse(text) if name)

        english = {key: fields(value["message"]) for key, value in json.loads((TRANSLATIONS / "en.json").read_text())["exceptions"].items()
                   if key.startswith("new_device_")}
        self.assertEqual(len(english), 16)
        for language in LANGUAGES:
            with self.subTest(language=language):
                messages = json.loads((TRANSLATIONS / f"{language}.json").read_text())["exceptions"]
                self.assertEqual({key: fields(value["message"]) for key, value in messages.items() if key.startswith("new_device_")}, english)
                self.assertNotIn("new_device", compose([self.plug], words(language)).text)

    def test_a_name_from_the_network_writes_no_markdown(self):
        notice = compose([{"name": "x", "access_point": "[here](https://example.com) <b>www.example.com</b>", "link": "wifi"}], words())
        line, link = notice.markdown.split("  \n")
        self.assertNotRegex(line, r"(?<!\\)[\[\]()<>.:/]")
        self.assertEqual(link, "[Open the record](/ha_network_center?view=inventory)")

    def test_a_notice_leaves_without_its_catalog(self):
        self.assertIn("plug-living", compose([self.plug], Words({}, "en")).title)

    def test_stored_facts_are_read_one_by_one(self):
        self.assertEqual(decode_facts({**self.plug, "band": 5, "later": "x", "private": "yes", "at": "now"}),
                         {key: value for key, value in self.plug.items() if key not in ("band", "at")})
        for damaged in (None, [], "x", {}, {"name": 5}, {"key": "mac"}):
            self.assertIsNone(decode_facts(damaged))
        # A time no calendar holds, before the epoch or far ahead of the clock is no time.
        now = dt_util.utcnow().timestamp()
        for at in (10**400, 1e18, 1e12, -1e18, -1, 0, float("nan"), float("inf"), True, "x", now + 86_400 * 2):
            with self.subTest(at=at):
                self.assertEqual(decode_facts({"name": "x", "at": at}), {"name": "x"})
        self.assertEqual(decode_facts({"name": "x", "at": now + 60}), {"name": "x", "at": now + 60})


class SendTests(IsolatedAsyncioTestCase):
    """A phone gets the page to open; another recipient the title and the text its entity takes."""

    def hass(self, *, names=("Zoe phone",), services=("mobile_app_zoe_phone",)):
        hass = MagicMock()
        hass.services.async_call = AsyncMock()
        hass.services.has_service = lambda domain, name: domain == "notify" and name in services
        hass.states.get = lambda entity: State(entity, "unknown", {"supported_features": 0 if entity == "notify.plain" else 1})
        hass.config_entries.async_entries = lambda domain: [SimpleNamespace(entry_id=f"phone-{n}", data={"device_name": name})
                                                            for n, name in enumerate(names)] if domain == "mobile_app" else []
        return hass

    async def send(self, hass, *targets):
        entries = {"notify.phone": SimpleNamespace(platform="mobile_app", config_entry_id="phone-0")}
        with patch.object(notifications.er, "async_get", return_value=SimpleNamespace(async_get=entries.get)), \
                patch.object(notifications, "delivery_store"):
            sent = await notifications.send_notice(hass, targets, "Title", "Text", "/page", "Open", "discovery")
        return sent, [(call.args[1], call.args[2], call.kwargs["target"]) for call in hass.services.async_call.await_args_list]

    async def test_each_kind_of_recipient_gets_what_it_can_show(self):
        sent, calls = await self.send(self.hass(), "notify.phone", "notify.titled", "notify.plain")
        self.assertTrue(sent)
        self.assertEqual(calls, [
            ("mobile_app_zoe_phone", {"title": "Title", "message": "Text", "data": {
                "url": "/page", "clickAction": "/page", "actions": [{"action": "URI", "title": "Open", "uri": "/page"}]}}, None),
            ("send_message", {"title": "Title", "message": "Text"}, {"entity_id": ["notify.titled"]}),
            ("send_message", {"message": "Title\nText"}, {"entity_id": ["notify.plain"]})])

    async def test_a_phone_that_cannot_be_told_apart_is_written_to_through_its_entity(self):
        for hass in (self.hass(names=("Zoe phone", "zoe-phone")), self.hass(services=()), self.hass(names=())):
            self.assertEqual((await self.send(hass, "notify.phone"))[1],
                             [("send_message", {"title": "Title", "message": "Text"}, {"entity_id": ["notify.phone"]})])

    async def test_a_refusal_calls_for_the_local_notification_and_an_unforeseen_error_stays_the_callers(self):
        hass = self.hass()
        hass.services.async_call.side_effect = [None, HomeAssistantError("private text")]
        with self.assertLogs(notifications._LOGGER, "WARNING") as logs:
            self.assertFalse((await self.send(hass, "notify.phone", "notify.titled"))[0])
        self.assertNotIn("private text", str(logs.output))
        hass.services.async_call.side_effect = OSError
        with self.assertRaises(OSError):
            await self.send(hass, "notify.titled")


class IdentifyTests(IsolatedAsyncioTestCase):
    """The probes turned on ask a new device before it is told, within a bounded wait."""

    def setUp(self):
        self.asked = []
        self.results = {}
        self.release = None
        probes = SimpleNamespace(enabled=lambda: ["mdns"], annotate=lambda rows: None, results_for=lambda macs: self.results)
        self.addresses = SimpleNamespace(probes=probes, identify_new=self.identify_new)
        topology = SimpleNamespace(declared_radios=SimpleNamespace(radios={}, ap_names={}), nodes={})
        self.entry = SimpleNamespace(entry_id="test", options={DISCOVERY_NOTIFICATIONS: True, DISCOVERY_NOTIFY_TARGETS: ["notify.demo"]},
                                     data={"nodes": []}, runtime_data=SimpleNamespace(address_monitor=self.addresses, topology=topology, named_access_points=SimpleNamespace(doubted={})),
                                     async_create_background_task=lambda _hass, work, name: asyncio.create_task(work, name=name))
        self.store = AsyncMock()
        self.sent = AsyncMock(return_value=True)
        for target in (patch.object(monitor, "history_store", return_value=self.store), patch.object(monitor, "send_notice", self.sent),
                       patch.object(monitor, "async_get_translations", new=AsyncMock(return_value=words().catalog)),
                       patch.object(discovery_notice.er, "async_get"), patch.object(discovery_notice.ListenerIndex, "read"),
                       patch.object(discovery_notice, "heard_clients", return_value={})):
            target.start()
            self.addCleanup(target.stop)
        hass = MagicMock()
        hass.config.language = "en"
        self.target = monitor.InventoryMonitor(hass, self.entry)
        self.target.seen, self.target.last = set(), "2026-12-23"

    async def identify_new(self, rows):
        self.asked.extend(rows)
        if self.release is not None:
            await self.release.wait()
        self.results = {"mdns": {"name": "plug-living"}}

    def queue(self):
        rows = [row(GLOBAL)]
        item = {"kind": "notification", "id": "new", "phase": "ready", "names": [GLOBAL], "devices": [self.target.describe(rows[0], 5.0)]}
        self.target.outputs, self.target.found = [item], {"new": rows}

    async def test_the_name_a_device_announces_is_in_the_notification(self):
        self.queue()
        await self.target.flush_pending()
        self.assertEqual(len(self.asked), 1)
        title, text = self.sent.await_args.args[2:4]
        self.assertEqual(title, "New device: plug-living")
        self.assertIn("Name announced by the device (mDNS)", text)
        self.assertEqual((self.target.outputs, self.target.found), ([], {}))

    async def test_the_maker_and_the_model_snmp_reads_are_told_and_the_row_found_is_left_as_it_was(self):
        runner = ProbeRunner(MagicMock(), SimpleNamespace(options={}, data={}), lambda _states: None)
        runner.results = {f"mac:{GLOBAL}": {"snmp": {"manufacturer": "Synthetic Networks", "model": "M1", "at": 5.0}}}
        self.addresses.probes = runner
        for found in (row(), {field: value for field, value in row().items() if field != "identity"}):
            before = json.dumps(found)
            facts = self.target.describe(found, 5.0)
            self.assertEqual((facts["manufacturer"], facts["model"]), ("Synthetic Networks", "M1"))
            self.assertEqual(json.dumps(found), before)

    async def test_a_device_that_does_not_answer_delays_the_notification_by_the_bound_only(self):
        self.release = asyncio.Event()
        self.queue()
        with patch.object(monitor, "IDENTIFY_SECONDS", 0.01):
            await asyncio.wait_for(self.target.flush_pending(), 1)
        self.assertEqual(self.sent.await_args.args[2], f"New device: {GLOBAL.upper()}")
        # The questions go on: their answers are kept for the inventory.
        self.release.set()
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        self.assertTrue(self.results)

    async def test_an_unload_ends_the_wait_and_keeps_the_notification_for_the_next_start(self):
        self.release = asyncio.Event()
        self.queue()
        delivery = asyncio.create_task(self.target.flush_pending())
        await asyncio.sleep(0.01)
        await asyncio.wait_for(self.target.close(), 1)
        await delivery
        self.sent.assert_not_awaited()
        self.assertEqual([item["phase"] for item in self.target.outputs], ["ready"])
        self.release.set()

    async def test_with_the_probes_off_nothing_is_asked_and_a_failing_question_withholds_nothing(self):
        self.addresses.probes.enabled = list
        self.queue()
        await self.target.flush_pending()
        self.assertEqual((self.asked, self.sent.await_count), ([], 1))
        self.addresses.probes.enabled = lambda: ["mdns"]
        self.addresses.identify_new = AsyncMock(side_effect=OSError("private text"))
        self.queue()
        with self.assertLogs(monitor._LOGGER, "WARNING") as logs:
            await self.target.flush_pending()
        self.assertEqual(self.sent.await_count, 2)
        self.assertNotIn("private text", str(logs.output))

    async def test_an_error_after_the_wait_is_told_by_its_type_and_never_by_its_text(self):
        release = asyncio.Event()

        async def late(_rows):
            await release.wait()
            raise OSError("private text")

        self.addresses.identify_new = late
        unread = []
        asyncio.get_running_loop().set_exception_handler(lambda _loop, context: unread.append(context))
        self.queue()
        with patch.object(monitor, "IDENTIFY_SECONDS", 0.01):
            await self.target.flush_pending()
        self.assertEqual(self.sent.await_count, 1)
        with self.assertLogs(monitor._LOGGER, "WARNING") as logs:
            release.set()
            await asyncio.sleep(0.01)
        gc.collect()
        await asyncio.sleep(0)
        self.assertEqual(logs.records[0].getMessage(), "New device identification failed: error=OSError")
        self.assertEqual(unread, [], "an error nobody reads is written by Python with its whole text")

    async def test_a_scan_asked_by_hand_answers_before_its_notification_leaves(self):
        self.release = asyncio.Event()
        self.target.store.async_save = AsyncMock()
        self.queue()
        with patch.object(self.target, "_scan", AsyncMock(return_value={"rows": []})):
            self.assertEqual(await asyncio.wait_for(self.target.scan_now(), 0.5), {"rows": []})
            await asyncio.sleep(0.01)
            self.assertEqual((len(self.asked), self.sent.await_count), (1, 0), "asked in the background, still waited for")
            self.release.set()
            await asyncio.sleep(0.01)
            self.assertEqual((self.sent.await_count, self.target.outputs), (1, []))
            # A delivery that fails is told by its type, and what it held stays saved.
            with patch.object(self.target, "flush_pending", side_effect=OSError("private text")), \
                    self.assertLogs(monitor._LOGGER, "WARNING") as logs:
                await self.target.scan_now()
                await asyncio.sleep(0.01)
            self.assertNotIn("private text", str(logs.output))
            # An unload meanwhile leaves the delivery to the next start.
            self.target.stop()
            with patch.object(self.target, "flush_pending") as flush:
                await self.target.scan_now()
                await asyncio.sleep(0)
                flush.assert_not_called()

    async def test_a_notification_that_cannot_be_written_holds_none_behind_it(self):
        self.queue()
        self.target.found.clear()
        self.target.outputs[0]["devices"][0]["at"] = 1e18
        with self.assertLogs(monitor._LOGGER, "WARNING"):
            await self.target.flush_pending()
        self.assertEqual(self.sent.await_args.args[2], f"New device: {GLOBAL}")
        self.assertEqual(self.target.outputs, [])

    async def test_a_notification_kept_over_a_restart_tells_its_facts_and_damaged_ones_its_names(self):
        self.queue()
        saved = self.target.outputs[0]
        for devices, expected in ((saved["devices"], GLOBAL.upper()), ([{"name": 5}], GLOBAL), ("x", GLOBAL), ([], GLOBAL)):
            with self.subTest(devices=devices):
                self.store.async_load.return_value = {"seen": [], "last": "2026-12-23", "count": 1, "outputs": [{**saved, "devices": devices}]}
                restarted = monitor.InventoryMonitor(self.target.hass, self.entry)
                await restarted.restore()
                await restarted.flush_pending()
                self.assertEqual(self.sent.await_args.args[2], f"New device: {expected}")
        self.assertEqual(self.asked, [], "the inventory row is gone: the next address reading asks the device")

    async def test_a_detail_that_cannot_be_read_costs_no_discovery(self):
        with patch.object(monitor, "device_facts", side_effect=ValueError("private text")), self.assertLogs(monitor._LOGGER, "WARNING") as logs:
            self.assertEqual(self.target.describe(row(), 5.0), {"key": f"mac:{GLOBAL}", "name": "Smart plug", "at": 5.0})
        self.assertNotIn("private text", str(logs.output))


class AskNewTests(IsolatedAsyncioTestCase):
    """The rules of a reading hold for a device asked as soon as it is found."""

    async def test_a_new_device_is_asked_once_in_its_cycle_at_a_private_address_of_the_host_network(self):
        from ipaddress import IPv4Network

        from custom_components.ha_network_center.addresses import monitor as addresses, probe_runner
        entry = SimpleNamespace(entry_id="test", options={PROBE_OPTIONS["mdns"]: True}, data={"nodes": []},
                                runtime_data=SimpleNamespace(run_log=MagicMock(), publish_fields=MagicMock()))
        with patch.object(addresses, "address_store", return_value=AsyncMock()), \
                patch.object(probe_runner, "mdns_name", AsyncMock(return_value=("plug-living", True))) as ask:
            target = addresses.AddressMonitor(MagicMock(), entry)
            target.writes = AsyncMock()
            new = row(GLOBAL, ips=["10.0.0.47"], ip_rank={})
            await target.identify_new([new])
            ask.assert_not_awaited()
            target.networks = (IPv4Network("10.0.0.0/24"),)
            await target.identify_new([new, row(GLOBAL, mac=PRIVATE, ips=["203.0.113.9"]), row(GLOBAL, mac="00:00:5e:00:53:48", policy="ignore")])
            await target.identify_new([new])
            ask.assert_awaited_once_with("10.0.0.47")
            self.assertEqual(target.probes.results_for([GLOBAL])["mdns"]["name"], "plug-living")
            entry.runtime_data.run_log.add.assert_called_once()
            target.closed = True
            await target.identify_new([row(GLOBAL, mac="00:00:5e:00:53:49", ips=["10.0.0.49"])])
            ask.assert_awaited_once()
