"""A known device under a new MAC address, a former address, and what uses the entities of an equipment."""

from __future__ import annotations

from types import SimpleNamespace as Obj
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from homeassistant.config_entries import ConfigEntryState

from custom_components.ha_network_center.inventory import entity_uses, known_devices
from custom_components.ha_network_center.runtime import inventory_monitor
from custom_components.ha_network_center.panel import known_commands
from custom_components.ha_network_center.addresses.monitor import AddressMonitor
from custom_components.ha_network_center.alerts.discovery_notice import Words, compose, device_facts
from custom_components.ha_network_center.inventory.equipment_removal import options_without
from custom_components.ha_network_center.inventory.known_devices import (
    STALE_ADDRESS_SECONDS,
    former_addresses,
    given_up,
    refused_addresses,
    refusing,
    suggest_known,
)
from custom_components.ha_network_center.sources.withdrawn import Withdrawn
from custom_components.ha_network_center.storage.stored_records import decode_address_state

PHONE, TABLET, POINT = (str(UUID(int=number)) for number in range(1, 4))
OLD, NEW, REAL = "02:00:5e:10:00:14", "06:00:5e:10:00:71", "00:00:5e:10:00:21"


def row(key, name, macs, node=None, **values):
    return {"key": key, "name": name, "node": node, "macs": macs, "policy": "supervise" if node else "review", "identity": [], "reports": [],
            "device": None, "ips": [], "seen_now": [], "sources": [], "trackers": [], **values}


def hostname(name):
    return [{"field": "hostname", "value": name, "source": "router"}]


class SuggestionTests(TestCase):
    def suggested(self, new, known, states=None, online=(), refused=None):
        rows = [new, *known]
        suggest_known(rows, states or {}, online, refused or {})
        return new.get("known_as"), new.get("known_seen_at")

    def phone(self, **values):
        return row(PHONE, "Phone of Lea", [OLD], PHONE, identity=hostname("phone-lea"), **values)

    def test_the_same_name_under_a_made_up_address_is_proposed(self):
        self.assertEqual(self.suggested(row("new", "phone-lea", [NEW]), [self.phone()], {PHONE: {"seen_at": 5.0}}), (PHONE, 5.0))
        self.assertEqual(self.suggested(row("new", NEW, [NEW], identity=hostname("PHONE OF LEA")), [self.phone()]), (PHONE, None),
                         "the name the administrator gave counts too, whatever its case")
        self.assertEqual(self.suggested(row("new", NEW, [NEW], probe_name={"value": "phone-lea", "source": "mdns"}), [self.phone()])[0], PHONE)
        renamed = row(PHONE, "Lea", [OLD], PHONE)
        self.assertEqual(self.suggested(row("new", "phone-lea", [NEW]), [renamed], {PHONE: {"hostname": "phone-lea"}})[0], PHONE,
                         "the host name read before the former address went away")

    def test_nothing_is_proposed_without_a_reason(self):
        def refused(new, known, **values):
            self.assertEqual(self.suggested(new, known, **values), (None, None))
        refused(row("new", "phone-lea", [REAL]), [self.phone()])
        refused(row("new", "phone-lea", []), [self.phone()])
        refused(row("new", "other", [NEW]), [self.phone()])
        refused(row("new", "android", [NEW]), [row(PHONE, "android", [OLD], PHONE)])
        refused(row("new", "phone-lea", [NEW]), [self.phone(seen_now=["router"])])
        refused(row("new", "phone-lea", [NEW]), [self.phone(reports=[row("r", "r", [OLD], seen_now=["router"])])])
        refused(row("new", "phone-lea", [NEW]), [self.phone()], online={PHONE})
        refused(row("new", "phone-lea", [NEW]), [self.phone()], refused={PHONE: [NEW]})
        refused(row("new", "phone-lea", [NEW]), [self.phone(), row(TABLET, "phone-lea", [REAL], TABLET)])
        refused(row("new", "phone-lea", [NEW], suggested_owner=POINT), [self.phone()])
        refused(row("new", "phone-lea", [NEW], policy="ignore"), [self.phone()])
        refused(row("new", "phone-lea", [NEW]), [{**self.phone(), "policy": "ignore"}])
        refused(row("new", "phone-lea", [NEW]), [{**self.phone(), "identity": [*hostname("phone-lea"), {"field": "type", "value": "access_point"}]}])

    def test_which_address_goes(self):
        self.assertEqual(given_up({"mac_addresses": [OLD, REAL]}, [NEW]), {OLD}, "a wired address stays")
        self.assertEqual(given_up({"mac_addresses": [REAL]}, [NEW]), {REAL}, "a phone that starts making its address up")
        self.assertEqual(given_up({"mac_addresses": [REAL, "00:00:5e:10:00:22"]}, [NEW]), set())
        self.assertEqual(given_up({}, [NEW]), set())

    def test_the_answers_are_bounded_read_back_and_leave_with_the_equipment(self):
        options = refusing({"known_refused": {PHONE: [NEW, OLD]}}, PHONE, [NEW])
        self.assertEqual(options["known_refused"], {PHONE: [OLD, NEW]})
        for number in range(80):
            options = refusing(options, PHONE, [f"06:00:5e:10:01:{number:02x}"])
        self.assertEqual(len(options["known_refused"][PHONE]), known_devices.MAX_KNOWN_REFUSED)
        self.assertEqual(options_without(options, {PHONE}, [])["known_refused"], {})
        self.assertEqual(refused_addresses({"known_refused": {PHONE: [NEW, 3], TABLET: "x", 4: []}}), {PHONE: [NEW]})
        self.assertEqual(refused_addresses({"known_refused": "damaged"}), {})

    def test_a_former_address_is_told_after_thirty_days_while_another_is_seen(self):
        now = 10_000_000.0
        old = now - STALE_ADDRESS_SECONDS
        self.assertEqual(former_addresses([OLD, REAL], {OLD: old, REAL: now}, now), [{"mac": OLD, "seen_at": old}])
        self.assertEqual(former_addresses([OLD, REAL], {OLD: old + 1, REAL: now}, now), [])
        self.assertEqual(former_addresses([OLD, REAL], {OLD: old, REAL: old}, now), [], "an equipment away for a month has no former address")
        self.assertEqual(former_addresses([OLD], {OLD: old}, now), [])
        self.assertEqual(former_addresses([OLD, REAL], {}, now), [])

    def test_the_times_of_the_addresses_are_read_back(self):
        state, rejected = decode_address_state({"ip": "192.0.2.9", "mac_seen": {OLD: 5.0}, "left_out": [REAL]})
        self.assertEqual((state["mac_seen"], state["left_out"], rejected), ({OLD: 5.0}, [REAL], 0))
        for damaged in ({OLD: "yesterday"}, [OLD], {OLD: float("nan")}):
            state, rejected = decode_address_state({"ip": "192.0.2.9", "mac_seen": damaged})
            self.assertEqual((state, rejected), ({"ip": "192.0.2.9"}, 1))


class ReadingTests(IsolatedAsyncioTestCase):
    """What an address reading keeps of the MAC addresses of an equipment."""

    def note(self, state, now, macs, own, **values):
        return AddressMonitor._note_macs(state, row(PHONE, "Phone", macs, PHONE, macs_now=values.pop("seen", []), **values),
                                         {"mac_addresses": own}, now)

    def test_the_time_each_address_was_last_seen(self):
        state = {}
        self.assertEqual(self.note(state, 100.0, [OLD], [OLD]), [])
        self.assertEqual(state["mac_seen"], {OLD: 100.0}, "the first reading is a starting point")
        self.assertEqual(self.note(state, 200.0, [OLD, REAL], [OLD], seen=[REAL]), [REAL, OLD])
        self.assertEqual(state["mac_seen"], {OLD: 100.0, REAL: 200.0})
        self.note(state, 300.0, [OLD, REAL], [OLD, REAL], reports=[row("r", "r", [OLD], macs_now=[OLD])])
        self.assertEqual(state["mac_seen"], {OLD: 300.0, REAL: 200.0}, "an attached report sees its own address")
        self.assertEqual(self.note({}, 1.0, [OLD, REAL], [OLD], conflict=True), [], "a shared address completes nothing")

    async def test_an_address_taken_out_comes_back_only_once_seen(self):
        monitor = Obj(nodes={PHONE: {"mac_seen": {OLD: 1.0, REAL: 9.0}}}, _save_erased=AsyncMock())
        await AddressMonitor.leave_out(monitor, PHONE, {OLD})
        monitor._save_erased.assert_awaited_once_with()
        state = monitor.nodes[PHONE]
        self.assertEqual((state["left_out"], state["mac_seen"]), ([OLD], {REAL: 9.0}))
        self.assertEqual(self.note(state, 10.0, [OLD, REAL], [REAL]), [], "Home Assistant still names it: it stays out")
        self.assertEqual(self.note(state, 20.0, [OLD, REAL], [REAL], seen=[OLD]), [REAL, OLD])
        self.assertNotIn("left_out", state)


class NoticeTests(TestCase):
    def test_the_notification_names_the_known_device_in_place_of_the_private_address(self):
        entry = Obj(data={"nodes": [{"node_id": PHONE, "name": "Phone of Lea"}]}, options={}, runtime_data=None)
        facts = device_facts(MagicMock(), entry, row("new", "phone-lea", [NEW], known_as=PHONE), {}, 100.0)
        self.assertEqual((facts["known"], facts["private"]), ("Phone of Lea", True))
        catalog = {f"component.ha_network_center.exceptions.new_device_{key}.message": text for key, text in (
            ("title", "New: {name}"), ("known", "probably {name}"), ("private", "private"), ("seen", "seen {time}"), ("open", "Open"))}
        lines = compose([facts], Words(catalog, "en")).lines
        self.assertEqual(lines[0], "Probably Phone of Lea")
        self.assertNotIn("Private", lines)


class CommandTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.rows = [row(PHONE, "Phone of Lea", [OLD], PHONE, identity=hostname("phone-lea")),
                     row("new", "phone-lea", [NEW], device="new", ips=["192.0.2.61"], conflict=False, ip_conflict=False)]
        self.registry = {"old": Obj(id="old", connections={("mac", OLD)}), "app": Obj(id="app", connections=set()),
                         "new": Obj(id="new", connections={("mac", NEW)})}
        self.entities = {"device_tracker.old": Obj(device_id="old", platform="router"), "sensor.app": Obj(device_id="app", platform="mobile_app")}
        for module in (known_devices.dr, ):
            self.enterContext(patch.object(module, "async_get", return_value=Obj(async_get=self.registry.get)))
        self.enterContext(patch.object(known_devices.er, "async_get", return_value=Obj(async_get=self.entities.get)))
        self.enterContext(patch.object(known_devices, "device_macs", side_effect=lambda device, hass=None: {mac for _, mac in device.connections}))
        self.enterContext(patch.object(known_devices, "fill_from_evidence", side_effect=lambda hass, entry, item, record: record.update(
            device_id=item["device"], inventory_tracker="device_tracker.new", mac_addresses=item["macs"])))
        self.enterContext(patch.object(known_commands, "preview"))
        self.enterContext(patch.object(known_commands, "presentation", side_effect=lambda *args, **kwargs: {"rows": self.rows}))
        self.enterContext(patch.object(known_commands, "read_neighbors", AsyncMock(return_value=[])))
        self.left = {"old": row("old", "phone-lea", [OLD], device="old")}
        self.enterContext(patch.object(known_devices, "inventory_rows", side_effect=lambda *args: self.left))
        self.journal = self.enterContext(patch.object(known_commands, "record_change"))
        self.runtime = MagicMock(health={})
        self.runtime.import_lock.locked.return_value = False
        self.runtime.source_states.withdrawn = Withdrawn()
        self.runtime.address_monitor.nodes = {PHONE: {"seen_at": 5.0}}
        self.runtime.address_monitor.forget = AsyncMock()
        self.runtime.address_monitor.leave_out = AsyncMock()
        self.runtime.inventory_monitor.erase = AsyncMock()
        self.runtime.inventory_monitor.forget_later = AsyncMock()
        # The Wi-Fi listeners and the agents, told to erase the address.
        self.listeners = self.runtime.inventory_monitor.forget_heard = AsyncMock(return_value=True)
        self.record = {"node_id": PHONE, "name": "Phone of Lea", "is_root": True, "mac_addresses": [OLD], "device_id": "old", "ip": "192.0.2.60",
                       "inventory_tracker": "device_tracker.old", "router_tracker": "device_tracker.old", "tracker_router_id": POINT}
        self.entry = Obj(entry_id="test", state=ConfigEntryState.LOADED, runtime_data=self.runtime, options={},
                         data={"nodes": [self.record, {"node_id": POINT, "name": "Point", "node_type": "router", "parent_id": PHONE}]})
        self.hass = MagicMock()
        self.hass.config_entries.async_entries.return_value = [self.entry]
        self.hass.config_entries.async_update_entry.side_effect = self.write
        self.target = MagicMock()

    def write(self, entry, data=None, options=None):
        entry.data, entry.options = data or entry.data, options if options is not None else entry.options

    async def call(self, command, **message):
        self.target.reset_mock()
        for listed in self.rows:
            listed.pop("known_as", None)
        await command.__wrapped__.__wrapped__(self.hass, self.target, {"id": 1, **message})
        return self.target.send_error.call_args.args[1] if self.target.send_error.called else self.target.send_result.call_args.args[1]

    async def test_the_equipment_takes_the_new_address_and_leaves_the_former_one(self):
        self.assertEqual(await self.call(known_commands.known_device, key="new", node_id=PHONE, same=True), {})
        record = self.entry.data["nodes"][0]
        self.assertEqual((record["mac_addresses"], record["device_id"], record["inventory_tracker"], record["ip"]),
                         ([NEW], "new", "device_tracker.new", "192.0.2.61"))
        self.assertNotIn("tracker_router_id", record, "the router of the former tracker goes with it")
        keys, macs, traces = self.runtime.inventory_monitor.erase.await_args.args
        self.assertEqual((keys, macs, len(traces)), ({"old"}, {OLD}, 1), "the former address stays out until something sees it")
        self.runtime.address_monitor.forget.assert_awaited_once_with((), [[OLD]])
        self.runtime.address_monitor.leave_out.assert_awaited_once_with(PHONE, {OLD})
        self.listeners.assert_awaited_once_with({OLD})
        told = self.journal.call_args
        self.assertEqual((told.args[2], told.kwargs["before"], told.kwargs["after"]), ("mac_replaced", OLD, NEW))

    async def test_a_former_address_seen_again_meanwhile_leaves_no_trace_and_a_silent_broker_is_tried_later(self):
        self.left["old"]["seen_now"] = ["router"]
        self.listeners.return_value = False
        await self.call(known_commands.known_device, key="new", node_id=PHONE, same=True)
        self.assertEqual(self.runtime.inventory_monitor.erase.await_args.args[2], [])
        self.runtime.inventory_monitor.forget_later.assert_awaited_once_with({OLD})

    async def test_an_equipment_linked_to_its_own_application_keeps_it(self):
        self.record |= {"device_id": "app", "inventory_tracker": "sensor.app"}
        await self.call(known_commands.known_device, key="new", node_id=PHONE, same=True)
        record = self.entry.data["nodes"][0]
        self.assertEqual((record["device_id"], record["inventory_tracker"], record["mac_addresses"]), ("app", "sensor.app", [NEW]))
        self.assertEqual(self.entry.options["inventory_report_reviews"], {"new": {"owner": PHONE, "status": "confirmed"}})

    async def test_another_device_is_not_asked_about_again(self):
        self.assertEqual(await self.call(known_commands.known_device, key="new", node_id=PHONE, same=False), {})
        self.assertEqual((self.entry.options, self.entry.data["nodes"][0]), ({"known_refused": {PHONE: [NEW]}}, self.record))
        self.assertEqual(await self.call(known_commands.known_device, key="new", node_id=PHONE, same=True), "inventory_changed")
        self.journal.assert_not_called()

    async def test_a_question_that_no_longer_holds_writes_nothing(self):
        self.rows[0]["seen_now"] = ["router"]
        self.assertEqual(await self.call(known_commands.known_device, key="new", node_id=PHONE, same=True), "inventory_changed")
        self.rows[0]["seen_now"] = []
        self.runtime.import_lock.locked.return_value = True
        self.assertEqual(await self.call(known_commands.known_device, key="new", node_id=PHONE, same=True), "inventory_changed")
        self.entry.state = ConfigEntryState.NOT_LOADED
        self.assertEqual(await self.call(known_commands.known_device, key="new", node_id=PHONE, same=True), "not_loaded")
        self.hass.config_entries.async_update_entry.assert_not_called()

    async def test_a_former_address_is_taken_out(self):
        self.record["mac_addresses"] = [OLD, REAL]
        self.assertEqual(await self.call(known_commands.drop_address, node_id=PHONE, mac=OLD), {})
        record = self.entry.data["nodes"][0]
        self.assertEqual((record["mac_addresses"], "device_id" in record, "router_tracker" in record), ([REAL], False, False))
        self.runtime.address_monitor.leave_out.assert_awaited_once_with(PHONE, {OLD})
        self.assertEqual(await self.call(known_commands.drop_address, node_id=PHONE, mac=OLD), "not_found")
        self.assertEqual(await self.call(known_commands.drop_address, node_id=PHONE, mac=REAL), "in_use", "nothing would identify it any more")
        self.entry.state = ConfigEntryState.NOT_LOADED
        self.assertEqual(await self.call(known_commands.drop_address, node_id=PHONE, mac=REAL), "not_loaded")


class UsesTests(IsolatedAsyncioTestCase):
    def setUp(self):
        registered = [Obj(entity_id="binary_sensor.nas", unique_id=f"entry_{PHONE}_connectivity"),
                      Obj(entity_id="sensor.other", unique_id=f"entry_{TABLET}_effective_status")]
        self.enterContext(patch.object(entity_uses.er, "async_get"))
        self.enterContext(patch.object(entity_uses.er, "async_entries_for_config_entry", return_value=registered))
        self.entry = Obj(entry_id="entry")

    def test_a_card_is_counted_once_and_a_longer_name_is_another_entity(self):
        names = {"binary_sensor.nas", PHONE}
        views = {"views": [{"cards": [
            {"type": "entities", "entities": ["binary_sensor.nas", {"entity": "binary_sensor.nas"}]},
            {"type": "markdown", "content": "{{ states('binary_sensor.nas') }}"},
            {"type": "tile", "entity": "binary_sensor.nas_status"},
            {"type": "vertical-stack", "cards": [{"type": "custom:network-center-tree-card", "root": PHONE}]},
            {"type": "custom:x", "map": {"binary_sensor.nas": 1}}]}]}
        self.assertEqual(entity_uses.cards_using(views, names), 4)
        self.assertEqual(entity_uses.cards_using({"views": []}, names), 0)

    def test_a_name_is_found_however_a_template_writes_it(self):
        names = {"binary_sensor.nas", PHONE}
        for text in ("binary_sensor.nas", "{{ states.binary_sensor.nas.state }}", "{{ is_state('binary_sensor.nas', 'on') }}",
                     "sensor.a, binary_sensor.nas", "{{ x }}\nbinary_sensor.nas", f"root: {PHONE}"):
            with self.subTest(text=text):
                self.assertTrue(entity_uses.mentions(text, names))
        for text in ("", "binary_sensor.nas_2", "my_binary_sensor.nas", "other.binary_sensor.nas", PHONE[:-1]):
            with self.subTest(text=text):
                self.assertFalse(entity_uses.mentions(text, names))

    async def test_what_uses_an_equipment_is_named_by_kind(self):
        from homeassistant.components.lovelace.const import LOVELACE_DATA, ConfigNotFound
        automation = Obj(entity_id="automation.night", raw_config={"action": [{"entity_id": "binary_sensor.nas"}]}, referenced_entities=set())
        template = Obj(entity_id="automation.template", raw_config={"condition": "{% set on = 'on' %}\nbinary_sensor.nas"}, referenced_entities=set())
        other = Obj(entity_id="automation.other", raw_config={"entity_id": "binary_sensor.nas_2"}, referenced_entities={"sensor.other"})
        script = Obj(entity_id="script.off", raw_config=None, raw_blueprint_inputs={"target": "binary_sensor.nas"}, referenced_entities=set())
        shown = {"views": [{"cards": [{"type": "tile", "entity": "binary_sensor.nas"}]}]}
        dashboards = {None: Obj(mode="storage", config=None, async_load=AsyncMock(return_value=shown)),
                      "house": Obj(mode="storage", config={"title": "House"}, async_load=AsyncMock(return_value={"views": []})),
                      "auto": Obj(mode="storage", config={"title": "Auto"}, async_load=AsyncMock(side_effect=ConfigNotFound)),
                      "written": Obj(mode="yaml", config={"title": "Written"})}
        hass = Obj(data={"automation": Obj(entities=[automation, template, other]), "script": Obj(entities=[script]),
                         LOVELACE_DATA: Obj(dashboards=dashboards)},
                   config=Obj(components={"lovelace"}), states=Obj(get=lambda key: Obj(name="Night") if key == "automation.night" else None),
                   async_add_executor_job=AsyncMock(side_effect=lambda run, *args: run(*args)))
        with patch("homeassistant.components.group.groups_with_entity", side_effect=lambda hass, name: ["group.all"]), \
                patch("homeassistant.components.homeassistant.scene.scenes_with_entity", side_effect=RuntimeError), \
                self.assertLogs(entity_uses._LOGGER, "WARNING") as logs:
            found = await entity_uses.uses(hass, self.entry, [PHONE])
        self.assertEqual(found, {"automations": ["Night", "automation.template"], "scripts": ["script.off"], "groups": ["group.all"],
                                 "dashboards": [{"title": None, "path": None, "cards": 1}], "yaml_dashboards": 1, "unread": ["scenes"]})
        self.assertNotIn("nas", "".join(logs.output))
        self.assertEqual(await entity_uses.uses(hass, self.entry, []), {}, "a device without a record has no entity")


class MonitorTests(IsolatedAsyncioTestCase):
    def test_the_module_reads_the_suggestions_of_the_loaded_entry(self):
        self.assertIs(inventory_monitor.annotate_known, known_devices.annotate_known)
        rows = [row("new", "phone-lea", [NEW]), row(PHONE, "phone-lea", [OLD], PHONE)]
        known_devices.annotate_known(Obj(options={}), rows)
        self.assertNotIn("known_as", rows[0])
        known_devices.annotate_known(Obj(options={}, runtime_data=Obj(address_monitor=None, health={UUID(PHONE): Obj(own="online")})), rows)
        self.assertNotIn("known_as", rows[0])
        known_devices.annotate_known(Obj(options={}, runtime_data=Obj(address_monitor=None, health={UUID(PHONE): Obj(own="offline")})), rows)
        self.assertEqual(rows[0]["known_as"], PHONE)
