"""Options flow steps driven one by one on a synthetic configuration entry."""

import asyncio
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

import probatio as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType

from custom_components.ha_network_center.forms import backup_steps, discovery_steps, equipment_form, flow_base
from custom_components.ha_network_center import config_flow
from custom_components.ha_network_center.inventory import equipment_removal as removal
from custom_components.ha_network_center.inventory import lifecycle
from custom_components.ha_network_center.model.alert_rules import DEFAULT_SCOPE
from custom_components.ha_network_center.model.document import export_yaml
from custom_components.ha_network_center.config_flow import ConfigFlow, TopologyOptions
from custom_components.ha_network_center.const import (
    BACKBONE_IP_ALERT, BACKBONE_IP_ALERT_TARGET, DISCOVERY_NOTIFY_TARGETS, NETWORK_CONTROLS, PROBE_START_HOUR,
    SHOW_SIDEBAR_PANEL, STATUS_ANIMATIONS, SUPERVISION_DEFAULTS, VIRTUAL_NEIGHBORS,
)
from custom_components.ha_network_center.sources.provider_settings import DISABLED_SOURCES
from custom_components.ha_network_center.inventory.source_repairs import READER_LANGUAGE, REPAIR_TARGET

COMPONENT = Path(config_flow.__file__).parent
ROUTER, CLIENT, PRINTER = (str(UUID(int=value)) for value in (1, 2, 3))


def records():
    """A router with two synthetic clients, one of them the observer."""
    return [
        {"node_id": ROUTER, "name": "Synthetic Router", "node_type": "router"},
        {"node_id": CLIENT, "name": "Synthetic Client", "parent_id": ROUTER},
        {"node_id": PRINTER, "name": "Synthetic Printer", "parent_id": CLIENT},
    ]


def options_flow(data=None, options=None, *, components=()):
    """An options flow bound to a synthetic entry, with the configuration manager mocked."""
    entry = SimpleNamespace(entry_id="entry", data={"nodes": records(), "observer_node_id": CLIENT, **(data or {})},
                            options=dict(options or {}), state=ConfigEntryState.LOADED, runtime_data=None)
    hass = MagicMock()
    hass.config.components = set(components)
    hass.config_entries.async_get_known_entry.return_value = entry

    def update(target, *, data=None, options=None):
        if data is not None:
            target.data = data
        if options is not None:
            target.options = options

    hass.config_entries.async_update_entry.side_effect = update
    hass.async_add_executor_job = AsyncMock(side_effect=lambda function, *args: function(*args))
    flow = TopologyOptions()
    flow.hass, flow.handler, flow.flow_id, flow.context = hass, "entry", "flow", {}
    return flow, entry


def run(coroutine):
    return asyncio.run(coroutine)


# The equipment form reads its own translations for the help of the link field: the synthetic
# Home Assistant holds none, so each word reads as its key.
_TRANSLATIONS = patch("custom_components.ha_network_center.forms.flow_base.async_get_translations", AsyncMock(return_value={}))


def setUpModule():
    _TRANSLATIONS.start()


def tearDownModule():
    _TRANSLATIONS.stop()


def words_of(language):
    """The words of a form as a catalog gives them, for the tests that read a sentence."""
    catalog = json.loads((COMPONENT / "translations" / f"{language}.json").read_text(encoding="utf-8"))["selector"]
    return AsyncMock(return_value={f"component.ha_network_center.selector.{name}.options.{key}": text
                                   for name, chosen in catalog.items() for key, text in chosen["options"].items()})


class RuleFormTests(unittest.TestCase):
    """A rule says what it is about, starts with a delay that alerts, and is removed only once it exists."""

    def setUp(self):
        self.enterContext(patch.object(flow_base, "async_get_translations", words_of("en")))
        registry = MagicMock()
        registry.async_list_areas.return_value = [SimpleNamespace(id="office", name="Synthetic Office")]
        registry.async_list_labels.return_value = [SimpleNamespace(label_id="spare", name="Synthetic Spare")]
        self.enterContext(patch("homeassistant.helpers.area_registry.async_get", return_value=registry))
        self.enterContext(patch("homeassistant.helpers.label_registry.async_get", return_value=registry))

    def form(self, scope, **options):
        flow, entry = options_flow(options=options)
        entry.runtime_data = SimpleNamespace(ruled_by=lambda key: {"area:office": 4}.get(key, 1))
        choices = run(flow.async_step_alert_rules())["data_schema"].schema["scope"].config["options"]
        shown = run(flow.async_step_alert_rules({"scope": scope}))
        fields = {str(field): field for field in shown["data_schema"].schema}
        return flow, entry, {choice["value"]: choice["label"] for choice in choices}, shown, fields

    def test_a_rule_to_create_names_its_scope_and_offers_no_removal(self):
        flow, entry, choices, shown, fields = self.form("area:office", outage_alert_minutes=8)
        self.assertEqual(choices, {f"device:{ROUTER}": "Equipment · Synthetic Router", f"network:{ROUTER}": "Network · Synthetic Router",
                                   f"device:{CLIENT}": "Equipment · Synthetic Client", f"device:{PRINTER}": "Equipment · Synthetic Printer",
                                   "area:office": "Area · Synthetic Office", "label:spare": "Label · Synthetic Spare"})
        self.assertEqual(shown["description_placeholders"], {"scope": "Area · Synthetic Office", "covered": "4"})
        self.assertNotIn("remove", fields)
        self.assertEqual(fields["minutes"].description, {"suggested_value": 8}, "a new rule alerts like the common setting, never after zero minute by itself")
        self.assertEqual(shown["data_schema"].schema["minutes"].config["unit_of_measurement"], "min")
        self.assertNotIn("alert_rules", entry.options, "opening a rule writes nothing")
        with self.assertRaises(vol.Invalid, msg="an emptied delay is asked again, not read as zero"):
            shown["data_schema"]({"recovery": False})
        answers = shown["data_schema"]({"minutes": 1440})
        self.assertEqual(run(flow.async_step_edit_alert_rule(answers))["data"]["alert_rules"]["area:office"]["minutes"], 1440)

    def test_a_stored_rule_is_read_back_and_can_be_removed(self):
        rules = {"area:office": {"minutes": 1440, "recovery": True, "connected": False, "digest": False}, "area:gone": {"minutes": 0}}
        flow, _, choices, shown, fields = self.form("area:office", alert_rules=rules)
        self.assertEqual((choices["area:office"], choices["area:gone"]), ("✓ Area · Synthetic Office", "✓ area:gone"))
        self.assertEqual((fields["minutes"].description, fields["recovery"].description), ({"suggested_value": 1440}, {"suggested_value": True}))
        self.assertEqual(list(run(flow.async_step_edit_alert_rule({"minutes": 1440, "remove": True}))["data"]["alert_rules"]), ["area:gone"])

    def test_the_delay_of_an_equipment_says_what_it_follows_while_empty(self):
        """The rule that covers it, the alert of the important equipment, none, and a new record nobody knows yet."""
        cases = {"en": {(5, DEFAULT_SCOPE): "the alert of important equipment (5 min)", (30, "area:office"): "the rule Area · Synthetic Office (30 min)",
                        (0, "area:office"): "the rule Area · Synthetic Office (no alert)", (0, None): "no alert"},
                 "fr": {(5, DEFAULT_SCOPE): "l’alerte des équipements importants (5 min)", (0, None): "aucune alerte"}}
        for language, texts in cases.items():
            for inherited, text in texts.items():
                with self.subTest(language=language, inherited=inherited), patch.object(flow_base, "async_get_translations", words_of(language)), \
                        patch.object(equipment_form, "_unrelated_monitor_sensors", return_value=[]):
                    flow, entry = options_flow()
                    entry.runtime_data = SimpleNamespace(snapshot={"nodes": []}, topology=SimpleNamespace(nodes={UUID(PRINTER): None}),
                                                         inherited_alert=lambda node_id, found=inherited: found, scope_name=lambda scope: "Synthetic Office")
                    form = run(flow.async_step_choose_node({"node_id": PRINTER}))
                    self.assertEqual(form["description_placeholders"]["inherited"], text)
                    self.assertTrue(run(flow.async_step_add_node())["description_placeholders"]["inherited"])


class MenuTests(unittest.TestCase):
    def test_menu_follows_the_configuration(self):
        flow, entry = options_flow(components={"dhcp"})
        with patch.object(TopologyOptions, "_discovered", return_value=[]), \
                patch.object(TopologyOptions, "_trackers", return_value=[]):
            menu = run(flow.async_step_init())
            self.assertEqual(menu["type"], FlowResultType.MENU)
            self.assertEqual(menu["menu_options"][:2], ["equipment", "wan"], "equipment steps are grouped first")
            menu = run(flow.async_step_equipment())
            self.assertIn("dhcp_preview", menu["menu_options"])
            self.assertIn("remove_node", menu["menu_options"])
            self.assertNotIn("discover", menu["menu_options"])
            entry.data = {"nodes": []}
            hass_components = flow.hass.config.components
            hass_components.clear()
            menu = run(flow.async_step_equipment())
        self.assertEqual(menu["menu_options"], ["add_node"], "an empty topology offers only the blank record")

    def test_panel_opens_equipment_steps_directly(self):
        flow, _ = options_flow()
        for step in config_flow.PANEL_STEPS:
            flow.context = {REPAIR_TARGET: step}
            with patch.object(TopologyOptions, f"async_step_{step}", AsyncMock(return_value=step)):
                self.assertEqual(run(flow.async_step_init()), step)

    def test_equipment_form_is_in_sections(self):
        flow, _ = options_flow()
        with patch.object(equipment_form, "_unrelated_monitor_sensors", return_value=[]):
            form = run(flow.async_step_add_node())
        sections = list(form["data_schema"].schema)
        self.assertEqual([str(marker) for marker in sections], list(equipment_form.NODE_SECTIONS),
                         "a new record shows every section, what it serves included")
        opened = [str(marker) for marker, value in form["data_schema"].schema.items() if not value.options["collapsed"]]
        self.assertEqual(opened, list(equipment_form.OPEN_SECTIONS))
        self.assertEqual(equipment_form.flatten_sections({"identity": {"name": "A"}, "served": {"wifi_subnets": "x"}}),
                         {"name": "A", "wifi_subnets": "x"})

    def test_observed_equipment_keeps_its_tracking_through_the_form(self):
        nodes = [{**record, "importance": "ignored"} if record["node_id"] == PRINTER else record for record in records()]
        flow, entry = options_flow(data={"nodes": nodes})
        with patch.object(equipment_form, "_unrelated_monitor_sensors", return_value=[]), \
                patch.object(equipment_form, "record_change"):
            form = run(flow.async_step_choose_node({"node_id": PRINTER}))
            offered = {str(marker) for section in form["data_schema"].schema.values() for marker in section.schema.schema}
            self.assertNotIn("importance", offered, "the form does not offer an importance to an observed equipment")
            saved = run(flow.async_step_node({"identity": {"name": "Renamed Printer", "node_type": "device"},
                                              "position": {"parent_id": CLIENT}}))
        self.assertEqual(saved["type"], FlowResultType.CREATE_ENTRY)
        stored = next(record for record in entry.data["nodes"] if record["node_id"] == PRINTER)
        self.assertEqual((stored["name"], stored["importance"]), ("Renamed Printer", "ignored"))

    def sections_offered(self, record):
        """The sections the form shows for one synthetic record edited in place."""
        nodes = [{**node, **record} if node["node_id"] == PRINTER else node for node in records()]
        flow, entry = options_flow(data={"nodes": nodes})
        with patch.object(equipment_form, "_unrelated_monitor_sensors", return_value=[]), \
                patch.object(equipment_form, "record_change"):
            form = run(flow.async_step_choose_node({"node_id": PRINTER}))
            sections = [str(marker) for marker in form["data_schema"].schema]
            saved = run(flow.async_step_node({"identity": {"name": "Synthetic Printer", "node_type": record.get("node_type", "device")},
                                              "position": {"parent_id": CLIENT, **({"link": record["link"]} if "link" in record else {})}}))
        self.assertEqual(saved["type"], FlowResultType.CREATE_ENTRY)
        return sections, next(node for node in entry.data["nodes"] if node["node_id"] == PRINTER)

    def test_wifi_client_section_leaves_wired_records_and_switches(self):
        self.assertIn("wifi", self.sections_offered({"link": "wifi"})[0])
        self.assertIn("wifi", self.sections_offered({})[0], "an undeclared link may still be Wi-Fi")
        self.assertNotIn("wifi", self.sections_offered({"link": "wired"})[0])
        self.assertNotIn("wifi", self.sections_offered({"node_type": "switch"})[0])
        sections, stored = self.sections_offered({"link": "wired", "usual_ssid": "Synthetic"})
        self.assertIn("wifi", sections, "a wired record that sets a Wi-Fi field keeps the section to clear it")
        self.assertNotIn("usual_ssid", stored, "the section shown and left empty clears its field")
        # An access point broadcasts a Wi-Fi: it is no client of one, unless somebody said so.
        for role in ("access_point", "router", "gateway"):
            self.assertNotIn("wifi", self.sections_offered({"node_type": role})[0])
            self.assertIn("wifi", self.sections_offered({"node_type": role, "ssid_entity": "sensor.synthetic_ssid"})[0])

    def fields_offered(self, record):
        """The fields of the form for one synthetic record, by section, in the order they are read."""
        flow, _ = options_flow(data={"nodes": [{**node, **record} if node["node_id"] == PRINTER else node for node in records()]})
        with patch.object(equipment_form, "_unrelated_monitor_sensors", return_value=[]):
            form = run(flow.async_step_choose_node({"node_id": PRINTER}))
        return {str(name): [str(field) for field in section.schema.schema] for name, section in form["data_schema"].schema.items()}

    def test_radios_are_declared_in_their_window_alone(self):
        """The form asks for nothing the radio window holds, and keeps it, in the older form as in the present one."""
        for declared in ({"broadcast_ssids": "Synthetic", "radio_bssids": "02:00:00:00:00:01@5"}, {"wifi_radios": [{"band_ghz": 5.0, "networks": [{"ssid": "Synthetic"}]}]}):
            with self.subTest(declared=sorted(declared)):
                offered = self.fields_offered({"node_type": "access_point", **declared})
                self.assertFalse({field for fields in offered.values() for field in fields} & {"broadcast_ssids", "radio_bssids", "wifi_radios"})
                stored = self.sections_offered({"node_type": "access_point", **declared})[1]
                self.assertEqual({key: stored.get(key) for key in declared}, declared)

    def test_each_field_stands_in_one_section_in_the_order_it_is_read(self):
        names = [field for fields in equipment_form.NODE_SECTIONS.values() for field in fields]
        self.assertEqual(len(names), len(set(names)))
        for record in ({}, {"node_type": "router"}, {"node_type": "access_point"}, {"node_type": "switch"}):
            for section, fields in self.fields_offered(record).items():
                self.assertEqual(fields, [field for field in equipment_form.NODE_SECTIONS[section] if field in fields])
        self.assertEqual(self.fields_offered({"node_type": "router"})["served"], ["reported_ap_name", "lan_subnets", "wifi_subnets"])
        self.assertEqual(self.fields_offered({"node_type": "access_point"})["served"], ["reported_ap_name", "wifi_subnets"], "a local network is a router's")
        self.assertNotIn("served", self.fields_offered({}))
        self.assertIn("network_max_age", self.fields_offered({})["presence"], "the age of its trackers concerns any equipment")

    def test_alerts_leave_an_observed_record_and_keep_its_stored_delay(self):
        sections, stored = self.sections_offered({"importance": "ignored", "absence_alert_minutes": 30})
        self.assertNotIn("alerts", sections, "absence alerts skip an observed equipment")
        self.assertEqual((stored["importance"], stored["absence_alert_minutes"]), ("ignored", 30))
        self.assertIn("alerts", self.sections_offered({"absence_alert_minutes": 30})[0])

    def edited(self, before, meanwhile, answer, *, shown=None):
        """The outcome of the form of the printer, opened on ``before``, when its record becomes ``meanwhile`` before Save."""
        base = {"node_id": PRINTER, "name": "Synthetic Printer", "parent_id": CLIENT}
        flow, entry = options_flow(data={"nodes": [*records()[:2], {**base, **before}]})
        with patch.object(equipment_form, "_unrelated_monitor_sensors", return_value=[]), patch.object(equipment_form, "record_change") as told:
            run(flow.async_step_choose_node({"node_id": PRINTER}))
            entry.data = {**entry.data, "nodes": [*records()[:2], *([{**base, **meanwhile}] if meanwhile is not None else [])]}
            result = run(flow.async_step_node(answer))
            if shown is not None:
                shown.append((flow, result))
        return result, next((node for node in entry.data["nodes"] if node["node_id"] == PRINTER), None), told

    def test_an_address_read_while_the_form_is_open_loses_no_answer(self):
        """An address reading writes the record while somebody types: what was typed and what was read are both kept."""
        identity, position = {"name": "Renamed Printer", "node_type": "device"}, {"parent_id": CLIENT}
        form = {"identity": identity, "position": {**position, "link": "wired", "speed_mbps": "1000"},
                "addresses": {"ip": "192.0.2.9", "mac_addresses": ["02-00-00-00-00-02", "02:00:00:00:00:01"]}, "presence": {"strict": False}}
        before = {"ip": "192.0.2.9", "mac_addresses": ["02:00:00:00:00:02", "02:00:00:00:00:01"], "link": "wired", "speed_mbps": 1000}
        after = {"ip": "192.0.2.44", "mac_addresses": ["02:00:00:00:00:01", "02:00:00:00:00:02", "02:00:00:00:00:03"], "link": "wired",
                 "speed_mbps": 2500, "hostname": "synthetic", "inventory_entities": ["presence"], "strict": True}
        result, stored, _ = self.edited(before, after, form)
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        self.assertEqual({key: stored.get(key) for key in ("name", *after)}, {"name": "Renamed Printer", **after})
        # What left the record meanwhile leaves the answers that repeat it.
        result, stored, _ = self.edited(before, {}, form)
        self.assertEqual(result["type"], FlowResultType.CREATE_ENTRY)
        self.assertEqual((stored["name"], stored.keys() & {"ip", "mac_addresses", "link", "speed_mbps"}), ("Renamed Printer", set()))
        # The same change made on both sides is one change, whoever made it.
        result, stored, _ = self.edited(before, {**before, "ip": "192.0.2.50"}, {**form, "addresses": {**form["addresses"], "ip": "192.0.2.50"}})
        self.assertEqual((result["type"], stored["ip"]), (FlowResultType.CREATE_ENTRY, "192.0.2.50"))

    def test_an_answer_nobody_can_read_is_refused_by_the_form_when_the_record_changed(self):
        """What is typed is compared before it is checked: nothing typed in any field ends the form with an error of its own."""
        form = {"identity": {"name": "Synthetic Printer", "node_type": "router"}, "position": {"parent_id": CLIENT}, "served": {"lan_subnets": "192.0.2"}}
        before = {"node_type": "router", "lan_subnets": "192.0.2.0/24", "ip": "192.0.2.9"}
        for meanwhile in ({**before, "ip": "192.0.2.44"}, {**before, "lan_subnets": "198.51.100.0/24"}):
            with self.subTest(meanwhile=meanwhile):
                result, stored, _ = self.edited(before, meanwhile, form)
                self.assertIn(result.get("errors", result.get("reason")), ({"lan_subnets": "invalid_subnet", "served": "invalid_subnet"}, "configuration_changed"))
                self.assertEqual(stored["lan_subnets"], meanwhile["lan_subnets"])
        fields = [name for names in equipment_form.NODE_SECTIONS.values() for name in names]
        kept = {"mac_addresses": ["02:00:00:00:00:01"], "speed_mbps": 1000, "label_ids": ["iot"]}
        for field in fields:
            for typed in ("", " ", "?", "@", "02:00:00:00:00:01@x", "-1", 0, -1, 10**40, 1.5, True, False, [], [""], ["?"]):
                if isinstance(typed, list) != (field in ("mac_addresses", "label_ids", "service_entities")):
                    continue
                was = kept.get(field, "former")
                with self.subTest(field=field, typed=typed):
                    # Another field changed: what is typed is kept as it is, for the form to check.
                    self.assertEqual(equipment_form.rebased({field: was, "usual_ssid": "a"} if field != "usual_ssid" else {field: was},
                                                            {field: was, "usual_ssid": "b"} if field != "usual_ssid" else {field: was},
                                                            {field: typed, **({"usual_ssid": "a"} if field != "usual_ssid" else {})}, fields)[field], typed)
                    # The same field changed: both are never written over each other.
                    self.assertIn(equipment_form.rebased({field: was}, {}, {field: typed}, fields), (None, {}, {field: typed}))

    def test_each_refusal_is_told_by_its_field_and_by_its_section(self):
        """Answers refused in several folded sections are all told at once, each where it was typed."""
        base = {"identity": {"name": "Synthetic Printer", "node_type": "device"}, "position": {"parent_id": CLIENT}}
        cases = (
            ({"addresses": {"mac_addresses": ["nothing"]}, "presence": {"router_tracker": "device_tracker.synthetic"}, "measurements": {"power_sensor": "sensor.synthetic_humidity"}},
             {"mac_addresses": "invalid_mac", "tracker_router_id": "router_required", "power_sensor": "incompatible_source"}),
            ({"position": {"parent_id": CLIENT, "link": "wifi", "speed_mbps": "1000"}, "addresses": {"ip": "192.0.2"}},
             {"speed_mbps": "invalid_speed", "ip": "invalid_value"}),
            ({"position": {"parent_id": CLIENT, "is_root": True}}, {"is_root": "root_has_parent"}),
            ({"identity": {"name": "  ", "node_type": "device"}, "alerts": {"absence_alert_minutes": 1.5}}, {"name": "invalid_value", "absence_alert_minutes": "invalid_value"}),
            ({"wifi": {"usual_ssid": "é" * 17}}, {"usual_ssid": "invalid_value"}),
        )
        for answer, expected in cases:
            with self.subTest(expected=expected), patch.object(TopologyOptions, "_valid_source", return_value=False):
                errors = self.edited({}, {}, {**base, **answer})[0]["errors"]
                self.assertEqual({field: error for field, error in errors.items() if field not in equipment_form.NODE_SECTIONS}, expected)
                sections = {name for name, names in equipment_form.NODE_SECTIONS.items() if expected.keys() & set(names)}
                self.assertEqual(errors.keys() & equipment_form.NODE_SECTIONS.keys(), sections, "Home Assistant's own pages show the refusals of a section")

    def test_a_network_a_record_declares_is_told_by_its_field_or_by_its_role(self):
        serving = {"node_type": "router", "lan_subnets": "192.0.2.0/24", "wifi_radios": [{"band_ghz": 5.0, "networks": [{"ssid": "Synthetic"}]}]}
        form = {"identity": {"name": "Synthetic Printer", "node_type": "router"}, "position": {"parent_id": CLIENT}}
        self.assertEqual(self.edited(serving, serving, {**form, "served": {"lan_subnets": "192.0.2.5/24"}})[0]["errors"]["lan_subnets"], "invalid_subnet")
        self.assertEqual(self.edited(serving, serving, {**form, "served": {"lan_subnets": "192.0.2.0/24 198.51.100.0/24"}})[0]["type"], FlowResultType.CREATE_ENTRY)
        for former in (serving, {"node_type": "router", "lan_subnets": "192.0.2.0/24"}, {"node_type": "access_point", "broadcast_ssids": "Synthetic"}):
            with self.subTest(former=sorted(former)):
                answer = {"identity": {"name": "Synthetic Printer", "node_type": "device"}, "position": {"parent_id": CLIENT},
                          "served": {key: value for key, value in former.items() if key == "lan_subnets"}}
                result, stored, _ = self.edited(former, former, answer)
                self.assertEqual((result["errors"]["node_type"], stored["node_type"]), ("role_declares_network", former["node_type"]))

    def test_a_record_cannot_hang_from_its_own_branch(self):
        flow, _ = options_flow()
        with patch.object(equipment_form, "_unrelated_monitor_sensors", return_value=[]):
            form = run(flow.async_step_choose_node({"node_id": CLIENT}))
        position = form["data_schema"].schema["position"].schema.schema
        self.assertEqual([option["value"] for option in position["parent_id"].config["options"]], [ROUTER], "neither itself nor what hangs from it")

    def test_the_help_of_the_link_says_what_is_detected_in_the_reader_s_language(self):
        """A cable, a radio with its band, nothing yet, and nothing ever for what network equipment declares."""
        prefix = "component.ha_network_center.selector.node.options."
        words = {"fr": {"wired": "Filaire", "wifi": "Wi-Fi", "detected_router": "détectée par le routeur", "detected_radio": "détectée par la radio",
                        "detected_none": "rien pour l’instant", "detected_never": "aucune", "detected_last_known": "la dernière connue"},
                 "en": {"wired": "Wired", "wifi": "Wi-Fi", "detected_router": "detected by the router", "detected_radio": "detected by the radio",
                        "detected_none": "nothing yet", "detected_never": "none"}}

        async def translated(_hass, language, category, _integrations):
            self.assertEqual(category, "selector")
            return {prefix + key: text for key, text in words.get(language, words["en"]).items()}

        rows = {"wired": {"detected_link": "wired", "detected_link_source": "router"},
                "wifi": {"detected_link": "wifi", "detected_link_source": "radio", "detected_band_ghz": 2.4}, "nothing": {},
                "away": {"detected_link": "wifi", "detected_link_source": "last_known"},
                "reported": {"reported_medium": "wired"}, "heard": {"reported_medium": "wired", "observed_ssid": "Synthetic", "wifi_band_ghz": 5.0}}
        cases = ((PRINTER, {}, "wired", {"fr": "Filaire, détectée par le routeur", "en": "Wired, detected by the router", "ja": "Wired, detected by the router"}),
                 (PRINTER, {}, "wifi", {"fr": "Wi-Fi · 2,4 GHz, détectée par la radio", "en": "Wi-Fi · 2.4 GHz, detected by the radio",
                                        "ja": "Wi-Fi · 2.4 GHz, detected by the radio"}),
                 (PRINTER, {}, "nothing", {"fr": "rien pour l’instant", "ja": "nothing yet"}),
                 (PRINTER, {}, "away", {"fr": "Wi-Fi, la dernière connue"}),
                 (CLIENT, {}, "nothing", {"fr": "aucune"}),
                 (PRINTER, {"is_root": True, "parent_id": None}, "nothing", {"fr": "aucune"}),
                 (PRINTER, {"node_type": "switch"}, "nothing", {"fr": "aucune", "en": "none"}),
                 # A declared link stops the detection, not what the router and the radios show.
                 (PRINTER, {"link": "wired"}, "reported", {"fr": "Filaire, détectée par le routeur"}),
                 (PRINTER, {"link": "wifi"}, "heard", {"fr": "Wi-Fi · 5 GHz, détectée par la radio"}))
        for node, record, row, expected in cases:
            for language, text in expected.items():
                with self.subTest(node=node, row=row, language=language):
                    flow, entry = options_flow(data={"nodes": [{**item, **record} if item["node_id"] == node else item for item in records()]})
                    flow.hass.config.language = "de"
                    flow.context = {READER_LANGUAGE: language}
                    entry.runtime_data = SimpleNamespace(snapshot={"nodes": [{"node_id": node, **rows[row]}]}, topology=SimpleNamespace(nodes={}))
                    with patch.object(equipment_form, "_unrelated_monitor_sensors", return_value=[]), \
                            patch.object(flow_base, "async_get_translations", translated):
                        form = run(flow.async_step_choose_node({"node_id": node}))
                    self.assertEqual(form["description_placeholders"]["detected"], text)

    def test_a_form_shown_again_keeps_the_fields_it_was_answered_in(self):
        """Another edit may take a section out of the form: refused for one answer, the form still shows the others, and saves them."""
        base = {"identity": {"name": "Synthetic Printer", "node_type": "device"}, "position": {"parent_id": CLIENT}}
        cases = (("wifi", "usual_ssid", "Synthetic", {}, {"link": "wired"}),
                 ("wifi", "usual_ssid", "Synthetic", {}, {"node_type": "switch"}),
                 ("alerts", "absence_alert_minutes", 0, {}, {"importance": "ignored"}),
                 ("alerts", "absence_alert_minutes", 15, {"absence_alert_minutes": 30}, {"absence_alert_minutes": 30, "importance": "ignored"}))
        for section, field, typed, before, meanwhile in cases:
            for last in (typed, None):
                with self.subTest(field=field, meanwhile=meanwhile, last=last):
                    shown = []
                    self.edited(before, meanwhile, {**base, section: {field: typed}, "addresses": {"mac_addresses": ["no address"]}}, shown=shown)
                    flow, form = shown[0]
                    self.assertEqual(form["errors"]["mac_addresses"], "invalid_mac")
                    offered = {str(marker): marker for part in form["data_schema"].schema.values() for marker in part.schema.schema}
                    self.assertEqual(offered[field].description, {"suggested_value": typed})
                    self.assertNotIn("importance", offered if "importance" in meanwhile else ())
                    with patch.object(equipment_form, "_unrelated_monitor_sensors", return_value=[]), patch.object(equipment_form, "record_change"):
                        # The record keeps what the other edit gave it, beside the answer as it was last left.
                        again = {marker: value.description["suggested_value"] for marker, value in offered.items()
                                 if value.description and "suggested_value" in value.description and marker not in (field, "mac_addresses")}
                        saved = run(flow.async_step_node({**again, **({field: last} if last is not None else {})}))
                    self.assertEqual(saved["type"], FlowResultType.CREATE_ENTRY)
                    stored = next(node for node in flow.config_entry.data["nodes"] if node["node_id"] == PRINTER)
                    self.assertEqual(stored.get(field), last)
                    self.assertEqual({key: stored.get(key) for key in meanwhile if key != field}, {key: value for key, value in meanwhile.items() if key != field})

    def test_radios_described_in_their_window_meanwhile_are_kept(self):
        """The radio window replaces the older lists while the form is open: the form keeps what it wrote."""
        form = {"identity": {"name": "Renamed Printer", "node_type": "access_point"}, "position": {"parent_id": CLIENT}}
        described = {"node_type": "access_point", "wifi_radios": [{"band_ghz": 5.0, "networks": [{"ssid": "Synthetic"}]}]}
        for before in ({"node_type": "access_point", "broadcast_ssids": "Synthetic"}, {"node_type": "access_point"}):
            result, stored, _ = self.edited(before, described, form)
            self.assertEqual((result["type"], stored["name"], stored["wifi_radios"], stored.keys() & {"broadcast_ssids", "radio_bssids"}),
                             (FlowResultType.CREATE_ENTRY, "Renamed Printer", described["wifi_radios"], set()))

    def test_a_form_whose_field_somebody_else_changed_ends_without_a_change(self):
        form = {"identity": {"name": "Renamed Printer", "node_type": "device"}, "position": {"parent_id": CLIENT}, "addresses": {"ip": "192.0.2.10"}}
        for meanwhile in ({"ip": "192.0.2.44"}, {"ip": "192.0.2.9", "name": "Renamed elsewhere"}, None):
            with self.subTest(meanwhile=meanwhile):
                result, stored, _ = self.edited({"ip": "192.0.2.9"}, meanwhile, form)
                self.assertEqual(result.get("reason"), "configuration_changed")
                self.assertNotEqual((stored or {}).get("name"), "Renamed Printer")

    def test_a_move_made_meanwhile_is_not_told_twice_and_a_refused_form_shows_what_holds(self):
        form = {"identity": {"name": "Renamed Printer", "node_type": "device"}, "position": {"parent_id": CLIENT}}
        result, stored, told = self.edited({}, {"parent_id": ROUTER}, form)
        self.assertEqual((result["type"], stored["parent_id"], stored["name"]), (FlowResultType.CREATE_ENTRY, ROUTER, "Renamed Printer"))
        told.assert_not_called()
        # Refused for one answer, the form comes back with the others and with the fields the record has now.
        shown = []
        result, stored, _ = self.edited({}, {"link": "wired", "ip": "192.0.2.44"}, {**form, "addresses": {"mac_addresses": ["nothing"]}}, shown=shown)
        self.assertEqual(result["errors"]["mac_addresses"], "invalid_mac")
        sections = {str(marker): section.schema.schema for marker, section in result["data_schema"].schema.items()}
        self.assertNotIn("wifi", sections, "a record cabled meanwhile is offered no Wi-Fi client field")
        suggested = {str(marker): marker.description["suggested_value"] for fields in sections.values() for marker in fields if (marker.description or {}).get("suggested_value") is not None}
        self.assertEqual((suggested["name"], suggested["ip"], suggested["link"], suggested["mac_addresses"]),
                         ("Renamed Printer", "192.0.2.44", "wired", ["nothing"]))

    def test_linking_another_device_warns_once_before_the_adopted_tracker_stops_counting(self):
        nodes = [{**record, "device_id": "first-device", "inventory_tracker": "device_tracker.synthetic_printer"}
                 if record["node_id"] == PRINTER else record for record in records()]
        flow, entry = options_flow(data={"nodes": nodes})
        registry = MagicMock()
        registry.async_get.return_value = SimpleNamespace(device_id="first-device")
        answer = {"identity": {"name": "Synthetic Printer", "node_type": "device", "device_id": "second-device"},
                  "position": {"parent_id": CLIENT}}
        with patch.object(equipment_form, "_unrelated_monitor_sensors", return_value=[]), \
                patch.object(equipment_form, "record_change"), patch.object(flow_base.er, "async_get", return_value=registry), \
                patch.object(TopologyOptions, "_device_error", return_value=None), \
                patch.object(TopologyOptions, "_binding_errors", return_value={}):
            run(flow.async_step_choose_node({"node_id": PRINTER}))
            warned = run(flow.async_step_node(answer))
            self.assertEqual(warned["errors"], {"device_id": "tracker_presence_lost", "identity": "tracker_presence_lost"})
            self.assertEqual(next(r for r in entry.data["nodes"] if r["node_id"] == PRINTER)["device_id"], "first-device")
            saved = run(flow.async_step_node(answer))
        self.assertEqual(saved["type"], FlowResultType.CREATE_ENTRY, "the same answer sent again is applied")
        stored = next(record for record in entry.data["nodes"] if record["node_id"] == PRINTER)
        self.assertEqual((stored["device_id"], stored["inventory_tracker"]), ("second-device", "device_tracker.synthetic_printer"))

    def test_a_declared_router_tracker_keeps_the_presence_and_needs_its_router(self):
        nodes = [{**record, "device_id": "first-device", "inventory_tracker": "device_tracker.synthetic_printer"}
                 if record["node_id"] == PRINTER else record for record in records()]
        flow, _ = options_flow(data={"nodes": nodes})
        flow.original = nodes[2]
        registry = MagicMock()
        registry.async_get.return_value = SimpleNamespace(device_id="first-device")
        with patch.object(flow_base.er, "async_get", return_value=registry):
            self.assertTrue(flow._loses_tracker_presence({"device_id": "second-device"}))
            self.assertFalse(flow._loses_tracker_presence({"device_id": "first-device"}))
            self.assertFalse(flow._loses_tracker_presence(
                {"device_id": "second-device", "router_tracker": "device_tracker.synthetic_printer"}))
            self.assertFalse(flow._loses_tracker_presence(
                {"device_id": "second-device", "state_entity": "binary_sensor.synthetic_printer"}))
        with patch.object(equipment_form, "missing_organization", return_value=False):
            self.assertEqual(flow._binding_errors({"router_tracker": "device_tracker.synthetic_printer"}, {}), {"tracker_router_id": "router_required"})
            self.assertEqual(flow._binding_errors({"router_tracker": "device_tracker.synthetic_printer", "tracker_router_id": ROUTER}, {}), {})

    def test_a_detected_tracker_needs_a_router_of_the_tree(self):
        entry = SimpleNamespace(entity_id="device_tracker.synthetic", config_entry_id="synthetic")
        device = SimpleNamespace(id="synthetic-device", name="Synthetic Phone", name_by_user=None, area_id=None)
        for answer, taken in (({"tracker_router_id": ROUTER}, True), ({"tracker_router_id": ROUTER, "node_id": CLIENT}, True),
                              ({"tracker_router_id": CLIENT}, False), ({"tracker_router_id": str(UUID(int=9))}, False),
                              ({"tracker_router_id": ROUTER, "node_id": ROUTER}, False), ({"tracker_router_id": ROUTER, "node_id": str(UUID(int=9))}, False)):
            flow, _ = options_flow()
            flow.selected_tracker = entry.entity_id
            with self.subTest(answer=answer), patch.object(flow, "_trackers", return_value={entry.entity_id: (entry, device)}), \
                    patch.object(discovery_steps, "tracker_matches", return_value=([], [], [])), \
                    patch.object(discovery_steps, "suggested_sources", return_value={}), \
                    patch.object(TopologyOptions, "async_step_node", AsyncMock(return_value="node")):
                found = run(flow.async_step_tracker_target(answer))
                self.assertEqual(found if taken else found["reason"], "node" if taken else "configuration_changed")
                if taken:
                    self.assertEqual({key: flow.tracker_defaults[key] for key in ("router_tracker", "tracker_router_id", "device_id")},
                                     {"router_tracker": entry.entity_id, "tracker_router_id": ROUTER, "device_id": device.id})

    def test_what_mqtt_publishes_can_be_a_presence_whatever_its_kind(self):
        flow, _ = options_flow()
        flow.hass.states.get.return_value = None
        entries = {name: SimpleNamespace(platform="mqtt") for name in ("sensor.synthetic", "binary_sensor.synthetic", "light.synthetic")}
        registry = SimpleNamespace(async_get=entries.get)
        with patch.object(flow_base.er, "async_get", return_value=registry):
            self.assertEqual([flow._valid_node_connectivity(name, source) for source in (None, "mqtt") for name in entries],
                             [True, True, False, True, True, False])
            self.assertFalse(flow._valid_node_connectivity("sensor.synthetic", "uptime_kuma"), "imposed as a monitor, it is none")
            self.assertFalse(flow._valid_node_connectivity("binary_sensor.elsewhere", "mqtt"), "an entity the registry does not hold is not MQTT's")
            self.assertFalse(flow._valid_node_connectivity("sensor.elsewhere", None))

    def test_a_declared_speed_is_a_whole_number_of_a_cable(self):
        for speed, kept in (("2500", 2500), ("1", 1), ("10000000", 10_000_000), (1000, 1000)):
            proposed = {"link": "wired", "speed_mbps": speed}
            self.assertEqual((equipment_form._whole_numbers(proposed), proposed["speed_mbps"]), ({}, kept), speed)
        for link, speed in (("wired", "0"), ("wired", "10000001"), ("wired", "2.5"), ("wired", "-5"), ("wired", ""), ("wired", "٢٥٠٠"), ("wired", "²"),
                            ("wired", "9" * 5000), ("wifi", "1000"), (None, "1000")):
            self.assertEqual(equipment_form._whole_numbers({"link": link, "speed_mbps": speed}), {"speed_mbps": "invalid_speed"}, speed[:12])

    def test_repair_targets_open_their_step(self):
        flow, _ = options_flow()
        for target, step in (("wan", "wan"), ("observer", "observer"), ("alert_rules", "alert_rules")):
            flow.context = {REPAIR_TARGET: target}
            with patch.object(TopologyOptions, f"async_step_{step}", AsyncMock(return_value=step)):
                self.assertEqual(run(flow.async_step_init()), step)
        flow.context = {REPAIR_TARGET: CLIENT}
        with patch.object(TopologyOptions, "async_step_node", AsyncMock(return_value="node")):
            self.assertEqual(run(flow.async_step_init()), "node")
        self.assertEqual(flow.node_id, CLIENT)


class SettingsTests(unittest.TestCase):
    def test_sidebar_and_supervision(self):
        flow, entry = options_flow(options={"kept": True})
        form = run(flow.async_step_sidebar())
        self.assertEqual(form["step_id"], "sidebar")
        saved = run(flow.async_step_sidebar({SHOW_SIDEBAR_PANEL: False, STATUS_ANIMATIONS: True}))
        self.assertEqual(saved["data"], {"kept": True, SHOW_SIDEBAR_PANEL: False, STATUS_ANIMATIONS: True})
        form = run(flow.async_step_supervision())
        self.assertEqual(set(form["data_schema"].schema),
                         {*SUPERVISION_DEFAULTS, PROBE_START_HOUR, BACKBONE_IP_ALERT, BACKBONE_IP_ALERT_TARGET})
        values = {key: float(value) for key, value in SUPERVISION_DEFAULTS.items()}
        saved = run(flow.async_step_supervision({**values, BACKBONE_IP_ALERT: True, BACKBONE_IP_ALERT_TARGET: "notify.synthetic"}))
        self.assertTrue(all(type(saved["data"][key]) is int for key in SUPERVISION_DEFAULTS))
        self.assertEqual((saved["data"][BACKBONE_IP_ALERT], saved["data"][BACKBONE_IP_ALERT_TARGET]), (True, "notify.synthetic"))
        # An emptied recipient is removed: the alert is then a persistent notification.
        entry.options = saved["data"]
        saved = run(flow.async_step_supervision({**values, BACKBONE_IP_ALERT: True}))
        self.assertNotIn(BACKBONE_IP_ALERT_TARGET, saved["data"])
        self.assertTrue(saved["data"]["kept"])
        # The hour the interrogation cycle opens at is kept as a whole hour, and removed once emptied.
        entry.options = run(flow.async_step_supervision({**values, PROBE_START_HOUR: 3.0}))["data"]
        self.assertEqual(entry.options[PROBE_START_HOUR], 3)
        self.assertNotIn(PROBE_START_HOUR, run(flow.async_step_supervision(values))["data"])

    def test_inventory_settings_keep_unlisted_values(self):
        flow, _ = options_flow(options={DISCOVERY_NOTIFY_TARGETS: ["notify.synthetic"]})
        words = {"component.ha_network_center.selector.source.options.wifi_listener": "Écouteurs Wi-Fi"}
        catalog = [{"key": "arp", "name": "ARP"}, {"key": "wifi_listener", "name": "Wi-Fi listeners"}]
        with patch.object(config_flow, "source_catalog", return_value=catalog), \
                patch.object(flow_base, "async_get_translations", new=AsyncMock(return_value=words)):
            form = run(flow.async_step_inventory_settings())
        self.assertEqual(form["step_id"], "inventory_settings")
        # A source of this integration is named in the language of Home Assistant; the others keep their name.
        sources = next(field for key, field in form["data_schema"].schema.items() if key == DISABLED_SOURCES)
        self.assertEqual(sources.config["options"], [{"value": "arp", "label": "ARP"},
                                                     {"value": "wifi_listener", "label": "Écouteurs Wi-Fi"}])
        values = {**NETWORK_CONTROLS, VIRTUAL_NEIGHBORS: True}
        saved = run(flow.async_step_inventory_settings(values))
        self.assertEqual(saved["data"][DISCOVERY_NOTIFY_TARGETS], [], "an emptied recipient list is saved empty")
        self.assertTrue(saved["data"][VIRTUAL_NEIGHBORS])


class AlertRuleTests(unittest.TestCase):
    def registries(self):
        areas = SimpleNamespace(async_list_areas=lambda: [SimpleNamespace(id="kitchen", name="Kitchen")])
        labels = SimpleNamespace(async_list_labels=lambda: [SimpleNamespace(label_id="iot", name="IoT")])
        return (patch("homeassistant.helpers.area_registry.async_get", return_value=areas),
                patch("homeassistant.helpers.label_registry.async_get", return_value=labels))

    def test_scopes_and_rule_edits(self):
        flow, entry = options_flow(options={"alert_rules": {"area:kitchen": {"minutes": 5}}})
        area, label = self.registries()
        with area, label:
            form = run(flow.async_step_alert_rules())
            choices = form["data_schema"].schema["scope"].config["options"]
            values = [choice["value"] for choice in choices]
            self.assertIn("network:" + ROUTER, values)
            self.assertIn("label:iot", values)
            self.assertTrue(next(c for c in choices if c["value"] == "area:kitchen")["label"].startswith("✓ "))
            edit = run(flow.async_step_alert_rules({"scope": "area:kitchen"}))
        self.assertEqual(edit["step_id"], "edit_alert_rule")
        rejected = run(flow.async_step_edit_alert_rule({"minutes": 3, "quiet_start": "22:00:00"}))
        self.assertEqual(rejected["errors"], {"base": "invalid_rule_hours"})
        saved = run(flow.async_step_edit_alert_rule({"minutes": 3.0, "quiet_start": "22:00:00", "quiet_end": "07:00:00",
                                                     "remove": False}))
        self.assertEqual(saved["data"]["alert_rules"]["area:kitchen"], {"minutes": 3, "quiet_start": "22:00",
                                                                       "quiet_end": "07:00"})
        entry.options = saved["data"]
        flow.prior_rule = saved["data"]["alert_rules"]["area:kitchen"]
        removed = run(flow.async_step_edit_alert_rule({"minutes": 0, "remove": True}))
        self.assertEqual(removed["data"]["alert_rules"], {})

    def test_concurrent_rule_change_aborts(self):
        flow, entry = options_flow(options={"alert_rules": {}})
        flow.rule_key, flow.prior_rule = "area:kitchen", None
        entry.options = {"alert_rules": {"area:kitchen": {"minutes": 9}}}
        self.assertEqual(run(flow.async_step_edit_alert_rule({"minutes": 1}))["reason"], "configuration_changed")


class GraphTests(unittest.TestCase):
    def test_observer_choice(self):
        flow, entry = options_flow()
        self.assertEqual(run(flow.async_step_observer())["step_id"], "observer")
        saved = run(flow.async_step_observer({"observer_node_id": ROUTER}))
        self.assertEqual(saved["type"], FlowResultType.CREATE_ENTRY)
        self.assertEqual(entry.data["observer_node_id"], ROUTER)
        failed = run(flow.async_step_observer({"observer_node_id": str(UUID(int=99))}))
        self.assertEqual(failed["errors"], {"base": "invalid_topology"})

    def test_choose_node_follows_the_current_records(self):
        flow, _ = options_flow()
        self.assertEqual(len(run(flow.async_step_choose_node())["data_schema"].schema["node_id"].config["options"]), 3)
        self.assertEqual(run(flow.async_step_choose_node({"node_id": str(UUID(int=99))}))["reason"],
                         "configuration_changed")

    def test_removal_moves_children_and_clears_the_observer(self):
        flow, entry = options_flow()
        form = run(flow.async_step_remove_node({"node_id": CLIENT}))
        self.assertEqual(form["step_id"], "confirm_remove")
        self.assertEqual(form["description_placeholders"]["children"], "Synthetic Printer")
        parents = [item["value"] for item in form["data_schema"].schema[next(iter(form["data_schema"].schema))].config["options"]]
        self.assertEqual(parents, [ROUTER], "the removed node and its branch are not offered as parents")
        entry.options = {"identity_profiles": {CLIENT: {"model": "Synthetic"}, PRINTER: {}}}
        with patch.object(removal, "presentation", return_value={"rows": []}), patch.object(removal, "preview"), \
                patch.object(removal.er, "async_get"), patch.object(config_flow, "read_neighbors", AsyncMock(return_value=[])):
            saved = run(flow.async_step_confirm_remove({"parent_id": ROUTER}))
        self.assertEqual(saved["type"], FlowResultType.CREATE_ENTRY)
        remaining = {record["node_id"]: record for record in entry.data["nodes"]}
        self.assertNotIn(CLIENT, remaining)
        self.assertEqual(saved["data"], {"identity_profiles": {PRINTER: {}}}, "what was decided about it goes with it")
        self.assertEqual(remaining[PRINTER]["parent_id"], ROUTER)
        self.assertIsNone(entry.data["observer_node_id"])

    def test_a_setting_saved_while_the_broker_is_told_is_kept(self):
        """The records and the options go in one write, before anything is awaited."""
        flow, entry = options_flow()
        entry.options = {"alert_rules": {f"device:{PRINTER}": {}}, "failure_grace_seconds": 60}
        run(flow.async_step_remove_node({"node_id": PRINTER}))

        async def meanwhile(*_args):
            self.assertEqual(entry.options["alert_rules"], {}, "already written")
            entry.options = {**entry.options, "failure_grace_seconds": 777}

        entry.runtime_data = MagicMock()
        entry.runtime_data.import_lock.locked.return_value = False
        with patch.object(removal, "presentation", return_value={"rows": []}), patch.object(removal, "preview"), \
                patch.object(removal.er, "async_get"), patch.object(config_flow, "read_neighbors", AsyncMock(return_value=[])), \
                patch.object(config_flow, "erase_departed", side_effect=meanwhile):
            saved = run(flow.async_step_confirm_remove({}))
        self.assertEqual(saved["data"], {"alert_rules": {}, "failure_grace_seconds": 777})

    def test_removal_aborts_after_a_concurrent_change(self):
        flow, entry = options_flow()
        run(flow.async_step_remove_node({"node_id": PRINTER}))
        entry.data = {**entry.data, "nodes": records()[:2]}
        self.assertEqual(run(flow.async_step_confirm_remove({}))["reason"], "configuration_changed")


class WanTests(unittest.TestCase):
    def test_sources_are_checked_before_saving(self):
        from homeassistant.core import State
        flow, _ = options_flow(options={"wan_connectivity_entity": "binary_sensor.old", "kept": 1})
        states = {"binary_sensor.synthetic_wan": State("binary_sensor.synthetic_wan", "on", {"device_class": "connectivity"}),
                  "sensor.synthetic_latency": State("sensor.synthetic_latency", "12", {"unit_of_measurement": "ms"}),
                  "sensor.synthetic_rate": State("sensor.synthetic_rate", "3", {"unit_of_measurement": "kg"})}
        flow.hass.states.get = states.get
        registry = SimpleNamespace(async_get=lambda entity_id: None)
        with patch.object(flow_base.er, "async_get", return_value=registry):
            self.assertEqual(run(flow.async_step_wan())["step_id"], "wan")
            refused = run(flow.async_step_wan({"wan_download_entity": "sensor.synthetic_rate",
                                               "wan_connectivity_entity": "light.kitchen"}))
            self.assertEqual(refused["errors"], {"wan_download_entity": "incompatible_source",
                                                 "wan_connectivity_entity": "incompatible_source"})
            saved = run(flow.async_step_wan({"wan_connectivity_entity": "binary_sensor.synthetic_wan",
                                             "wan_latency_entity": "sensor.synthetic_latency"}))
        self.assertEqual(saved["data"], {"kept": 1, "wan_connectivity_entity": "binary_sensor.synthetic_wan",
                                         "wan_latency_entity": "sensor.synthetic_latency"})


class DurationFieldTests(unittest.TestCase):
    """A delay kept in seconds is typed in Home Assistant's own duration field: nobody reads 604,800 seconds as a week."""

    def test_the_field_is_a_duration_for_home_assistant_and_gives_seconds(self):
        import probatio as vol
        from homeassistant.helpers import config_validation as cv
        field = flow_base.seconds_field(1, 604800)
        told = vol.to_field_list(vol.Schema({vol.Optional("connectivity_max_age"): field}), custom_serializer=cv.custom_serializer)
        self.assertEqual(told[0]["selector"], {"duration": {"enable_day": True, "enable_second": True}})
        self.assertEqual(field({"days": 7}), 604800)
        self.assertEqual(field({"days": 0, "hours": 1, "minutes": 2, "seconds": 3}), 3723)
        self.assertEqual(flow_base.seconds_field(0, 86400)({"seconds": 0}), 0, "no delay at all is a delay of its own")
        for refused in ({"days": 8}, {"seconds": 0}, {}, 300, "300", None, {"minutes": "five"}, {"hours": float("nan")}):
            with self.assertRaises(vol.Invalid, msg=repr(refused)):
                field(refused)

    def test_seconds_are_shown_as_the_field_shows_them(self):
        self.assertEqual(flow_base.as_duration(604800), {"days": 7, "hours": 0, "minutes": 0, "seconds": 0})
        self.assertEqual(flow_base.as_duration(3723), {"days": 0, "hours": 1, "minutes": 2, "seconds": 3})
        self.assertEqual(flow_base.as_duration(0), {"days": 0, "hours": 0, "minutes": 0, "seconds": 0})
        for value in (None, True, -1, 1.5, "300", {"minutes": 5}):
            self.assertIsNone(flow_base.as_duration(value), repr(value))
        for seconds in (0, 1, 59, 60, 3599, 86399, 86400, 604800):
            self.assertEqual(flow_base.duration_seconds(flow_base.as_duration(seconds)), seconds)
        shown = flow_base.with_durations({"name": "NAS", "grace_period": 90, "connectivity_max_age": {"minutes": 5}, "ip": 300}, ("grace_period", "connectivity_max_age"))
        self.assertEqual(shown, {"name": "NAS", "grace_period": {"days": 0, "hours": 0, "minutes": 1, "seconds": 30},
                                 "connectivity_max_age": {"minutes": 5}, "ip": 300})

    def test_the_forms_propose_what_is_kept_as_durations(self):
        def proposed(shown):
            found = {}
            for marker, value in shown["data_schema"].schema.items():
                inner = getattr(value, "schema", None)
                for key in ([marker] if inner is None else inner.schema):
                    if isinstance(getattr(key, "description", None), dict) and "suggested_value" in key.description:
                        found[key.schema] = key.description["suggested_value"]
                    elif getattr(key, "default", None) is not None and callable(key.default):
                        found.setdefault(key.schema, key.default())
            return found
        flow, _ = options_flow(options={"wan_connectivity_max_age": 120, "failure_grace_seconds": 90})
        registry = SimpleNamespace(async_get=lambda entity_id: None)
        with patch.object(flow_base.er, "async_get", return_value=registry):
            wan = proposed(run(flow.async_step_wan()))
        self.assertEqual(wan["wan_connectivity_max_age"], {"days": 0, "hours": 0, "minutes": 2, "seconds": 0})
        self.assertEqual(wan["wan_metrics_max_age"], {"days": 0, "hours": 2, "minutes": 0, "seconds": 0}, "the default, when nothing is kept")
        supervision = proposed(run(flow.async_step_supervision()))
        self.assertEqual(supervision["failure_grace_seconds"], {"days": 0, "hours": 0, "minutes": 1, "seconds": 30})
        self.assertEqual(supervision["connectivity_max_age_default"], {"days": 0, "hours": 0, "minutes": 5, "seconds": 0})
        self.assertEqual(supervision["incident_retention_days"], 30, "a count of days stays a number")


class BackupTests(unittest.TestCase):
    def test_exports_and_missing_backup(self):
        flow, _ = options_flow()
        self.assertEqual(run(flow.async_step_backup())["menu_options"][0], "export_graph")
        form = run(flow.async_step_export_graph())
        field = next(iter(form["data_schema"].schema))
        self.assertIn("Synthetic Router", field.default())
        self.assertEqual(run(flow.async_step_export_document({}))["type"], FlowResultType.CREATE_ENTRY)
        empty = SimpleNamespace(async_load=AsyncMock(return_value=None))
        with patch.object(backup_steps, "recovery_store", return_value=empty), \
                patch.object(backup_steps, "import_backup", return_value=empty):
            self.assertEqual(run(flow.async_step_previous_backup())["reason"], "no_backup")

    def test_a_backup_naming_what_is_not_here_is_restored_and_says_so(self):
        """A missing entity withholds nothing: it is named before the write, kept apart by it, and the settings it ignores stay."""
        backup = {"backup_version": 1, "supervision": {SHOW_SIDEBAR_PANEL: False, "wan_latency_entity": "sensor.elsewhere"},
                  "topology": {"schema_version": 1, "observer_node_id": None, "nodes": [
                      {"node_id": ROUTER, "name": "Synthetic Router", "node_type": "router"},
                      {"node_id": CLIENT, "name": "Synthetic Client", "parent_id": ROUTER, "area_id": "attic",
                       "state_entity": "binary_sensor.elsewhere", "device_id": "elsewhere"},
                      {"node_id": PRINTER, "name": "Synthetic Printer", "parent_id": CLIENT}]}}
        flow, entry = options_flow(options={"thresholds": {"response_slow_ms": 150}})
        flow.hass.states.get.return_value = None
        store = SimpleNamespace(saved=None)
        store.async_save = AsyncMock(side_effect=lambda document: setattr(store, "saved", document))
        store.async_load = AsyncMock(side_effect=lambda: store.saved)
        empty = MagicMock(devices=[], deleted_entities={})
        for name in ("async_get", "async_get_area", "async_get_label", "async_get_device_by_identifier"):
            getattr(empty, name).return_value = None
        empty.entities.get_entry.return_value = None
        empty.entities.values.return_value = []
        entry.runtime_data = SimpleNamespace(import_lock=asyncio.Lock(), node_entities=SimpleNamespace(given={}), update_topology=MagicMock())
        with patch.object(lifecycle.er, "async_get", return_value=empty), patch.object(lifecycle.dr, "async_get", return_value=empty), \
                patch.object(lifecycle.ar, "async_get", return_value=empty), patch.object(lifecycle.lr, "async_get", return_value=empty), \
                patch.object(backup_steps, "recovery_store", return_value=store), patch.object(lifecycle, "record_change") as told:
            asked = run(flow.async_step_restore_settings({"yaml": export_yaml(backup)}))
            self.assertEqual(asked["step_id"], "confirm_partial_restore")
            self.assertEqual({key: asked["description_placeholders"][key] for key in ("entities", "places", "devices", "kept", "settings")},
                             {"entities": "binary_sensor.elsewhere, sensor.elsewhere", "places": "attic", "devices": "Synthetic Client",
                              "kept": "1", "settings": "2"})
            self.assertEqual((entry.data["nodes"], entry.options), (records(), {"thresholds": {"response_slow_ms": 150}}), "nothing is written yet")
            told.assert_not_called()
            done = run(flow.async_step_confirm_partial_restore({}))
        self.assertEqual(done["type"], FlowResultType.CREATE_ENTRY)
        client = next(record for record in entry.data["nodes"] if record["node_id"] == CLIENT)
        self.assertEqual({key: client.get(key) for key in ("state_entity", "area_id", "device_id")},
                         {"state_entity": None, "area_id": None, "device_id": "elsewhere"})
        self.assertEqual(entry.data["lost_sources"][CLIENT]["state_entity"], {"entity_id": "binary_sensor.elsewhere"})
        self.assertEqual((entry.options["thresholds"], entry.options["wan_latency_entity"], entry.options[SHOW_SIDEBAR_PANEL]),
                         ({"response_slow_ms": 150}, "sensor.elsewhere", False))
        self.assertEqual([call.args[2] for call in told.call_args_list], ["source_lost"])
        entry.runtime_data.update_topology.assert_called_once()
        # A configuration changed since the preview is not overwritten.
        entry.options = {**entry.options, SHOW_SIDEBAR_PANEL: True}
        self.assertEqual(run(flow.async_step_confirm_restore({}))["reason"], "configuration_changed")

    def test_a_record_the_backup_does_not_hold_is_erased_with_what_goes_with_it(self):
        flow, entry = options_flow()
        backup = {"backup_version": 1, "supervision": {}, "topology": {"schema_version": 1, "observer_node_id": None, "nodes": records()[:2]}}
        store = SimpleNamespace(saved=None)
        store.async_save = AsyncMock(side_effect=lambda document: setattr(store, "saved", document))
        store.async_load = AsyncMock(side_effect=lambda: store.saved)
        entry.runtime_data = SimpleNamespace(import_lock=asyncio.Lock(), node_entities=SimpleNamespace(given={}), update_topology=MagicMock())
        erased = object()
        with patch.object(lifecycle.er, "async_get"), patch.object(lifecycle.dr, "async_get"), patch.object(lifecycle.ar, "async_get"), \
                patch.object(lifecycle.lr, "async_get"), patch.object(backup_steps, "recovery_store", return_value=store), \
                patch.object(backup_steps, "departing", return_value=(erased, {})) as departing, \
                patch.object(backup_steps, "erase_departed", AsyncMock()) as erase:
            self.assertEqual(run(flow.async_step_restore_settings({"yaml": export_yaml(backup)}))["step_id"], "confirm_restore")
            departing.assert_not_called()
            self.assertEqual(run(flow.async_step_confirm_restore({}))["type"], FlowResultType.CREATE_ENTRY)
        self.assertEqual([record["node_id"] for record in entry.data["nodes"]], [ROUTER, CLIENT])
        self.assertEqual(departing.call_args.args[2], [PRINTER])
        erase.assert_awaited_once_with(flow.hass, entry.runtime_data, erased, [PRINTER], backups=False)

    def test_a_long_list_of_what_is_not_here_is_counted(self):
        self.assertEqual(backup_steps._named({f"sensor.s{index:02d}" for index in range(12)}),
                         ", ".join(f"sensor.s{index:02d}" for index in range(10)) + ", +2")
        self.assertEqual(backup_steps._named(set()), "—")

    def test_unreadable_restore_is_refused(self):
        flow, _ = options_flow()
        form = run(flow.async_step_restore_settings({"yaml": "nodes: [unbalanced"}))
        self.assertEqual(form["errors"], {"base": "invalid_topology"})


class ConfigFlowTests(unittest.TestCase):
    def test_single_entry_with_an_empty_topology(self):
        flow = ConfigFlow()
        flow.hass, flow.handler, flow.flow_id, flow.context = MagicMock(), "ha_network_center", "flow", {"source": "user"}
        flow.async_set_unique_id = AsyncMock()
        flow._abort_if_unique_id_configured = MagicMock()
        self.assertEqual(run(flow.async_step_user())["step_id"], "user")
        with patch.object(config_flow, "async_display_name", AsyncMock(return_value="Network Center")):
            created = run(flow.async_step_user({}))
        self.assertEqual((created["title"], created["data"]), ("Network Center", {"nodes": []}))


if __name__ == "__main__":
    unittest.main()
