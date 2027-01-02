"""The full backup carries the whole dictionary of the settings, and a dictionary that grows says so.

Three guards stand here. Everything a backup carries goes out and comes back as it was, from one
configuration that holds every option and every field of an equipment. A field, an option or a
choice added without its sample fails. An option, a stored fact or a file the code uses without
saying whether a backup carries it fails too, since these tests read the code itself.
"""

from __future__ import annotations

import ast
import importlib
import re
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import TestCase
from uuid import UUID

import probatio as vol

from custom_components.ha_network_center.agents.messages import LOG_LEVEL
from custom_components.ha_network_center.agents.settings import DECIDED_BOUNDS, AgentSettings
from custom_components.ha_network_center.const import LOST_SOURCES, PROFILE_FIELDS, SUPERVISION_CHANGED_AT, SUPERVISION_ENABLED
from custom_components.ha_network_center.model.document import (
    MAX_NODES, NODE_FIELDS, configuration, export_yaml, parse_import_yaml, prepare_import)
from custom_components.ha_network_center.model.radios import _NETWORK_KEYS, _RADIO_KEYS
from custom_components.ha_network_center.model.wifi_networks import _PROFILE_KEYS
from custom_components.ha_network_center.model.thresholds import DEFAULTS, SPEC
from custom_components.ha_network_center.model.tree_yaml import EXPORT_DEFAULTS
from custom_components.ha_network_center.panel.backup import (
    ALERT_RULE, CARRIED_OPTIONS, LOCAL_OPTIONS, changed_settings, full_backup, left_alone, parse_backup, restored_options)

from .backup_samples import AWKWARD, CLIENT, GATEWAY, OBSERVER, OPTIONS, RECORDS

NOW = 1_000_000.0
ROOT = Path(__file__).resolve().parents[2]
COMPONENT = ROOT / "custom_components/ha_network_center"
HELP = "say in panel/backup.py whether a backup carries it (CARRIED_OPTIONS) or why not (LOCAL_OPTIONS)"

# Options of somebody else the code reads under the same word.
FOREIGN_OPTIONS = {"discovery_prefix": "the MQTT integration", "domain_name_servers": "a DHCP lease"}
# Where the code reads options through a variable: each goes through a list the dictionary holds.
LISTED_READS = {
    ("addresses/probe_runner.py", "PROBE_OPTIONS[probe]"), ("alerts/alert_settings.py", "key"), ("config_flow.py", "key"),
    ("const.py", "key"), ("forms/backup_steps.py", "field"), ("inventory/equipment_removal.py", "name"), ("panel/backup.py", "key"),
    ("panel/equipment_commands.py", "key"), ("panel/settings_commands.py", "key"), ("runtime/option_updates.py", "key"),
    ("runtime/setting_changes.py", "key"), ("sources/network_sources.py", "source.advice.option"), ("sources/wan.py", "key"),
    ("switch.py", "self.key")}
# What the configuration entry holds beside its options, and what a backup makes of it.
ENTRY_DATA = {"nodes": "carried", "observer_node_id": "carried",
              "bound_registry_objects": "identifiers of this Home Assistant", "source_registry_ids": "identifiers of this Home Assistant",
              "lost_sources": "what the records lost in this Home Assistant, kept thirty days to give it back"}
# Every file the integration keeps, and why none of them is part of a backup.
STORES = {
    "absences": "absences being followed", "addresses": "last addresses, names and probe answers read",
    "alert_digests": "days already summarised", "discovery": "devices seen here and their first day",
    "import-backup": "the tree before the last import", "incidents": "faults, open and resolved",
    "maintenance": "maintenance, equipment switched off, last answers and links", "quality_patterns": "last daily assessment",
    "runs": "passes counted per day", "week_report": "the last week summarised",
    "channel_analysis": "how busy the channels were over the last day", "supervision_backup": "the settings before the last restore",
    "agents": "the keys of the agents called directly, which a backup never holds"}


def modules() -> Iterator[tuple[str, ast.Module, dict[str, Any]]]:
    """Every module of the integration: its place, its code and the names it knows."""
    for path in sorted(COMPONENT.rglob("*.py")):
        place = path.relative_to(COMPONENT)
        name = ".".join(("custom_components.ha_network_center", *place.with_suffix("").parts)).removesuffix(".__init__")
        yield str(place), ast.parse(path.read_text(encoding="utf-8")), vars(importlib.import_module(name))


def is_options(value: ast.expr) -> bool:
    """Whether an expression is the options of the configuration entry: ``entry.options``, or a copy named after it."""
    return (isinstance(value, ast.Attribute) and value.attr == "options") or (isinstance(value, ast.Name) and "options" in value.id)


def is_entry_data(value: ast.expr) -> bool:
    """Whether an expression is the data of the configuration entry."""
    return (isinstance(value, ast.Attribute) and value.attr == "data"
            and ast.unparse(value.value).rpartition(".")[2] in ("entry", "config_entry"))


def keys_of(tree: ast.Module, holds: Any) -> Iterator[ast.expr]:
    """The keys a module reads or writes in the mappings ``holds`` recognises."""
    for item in ast.walk(tree):
        if (isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute) and item.func.attr in ("get", "pop", "setdefault")
                and holds(item.func.value) and item.args):
            yield item.args[0]
        elif isinstance(item, ast.Subscript) and holds(item.value):
            yield item.slice
        elif isinstance(item, ast.Compare) and len(item.ops) == 1 and isinstance(item.ops[0], (ast.In, ast.NotIn)) and holds(item.comparators[0]):
            yield item.left
        elif isinstance(item, ast.Dict) and any(key is None and holds(value) for key, value in zip(item.keys, item.values, strict=True)):
            yield from (key for key in item.keys if key is not None)


def used_keys(holds: Any) -> tuple[dict[str, set[str]], set[tuple[str, str]]]:
    """Every key the code uses by name with its modules, and those it reads through a variable."""
    named: dict[str, set[str]] = {}
    listed = set()
    for place, tree, names in modules():
        for key in keys_of(tree, holds):
            value = key.value if isinstance(key, ast.Constant) else names.get(key.id) if isinstance(key, ast.Name) else None
            if isinstance(value, str):
                named.setdefault(value, set()).add(place)
            else:
                listed.add((place, ast.unparse(key)))
    return named, listed


def choices(check: Any) -> tuple[Any, ...]:
    """The words a check accepts, when it accepts a list of them."""
    if isinstance(check, vol.In):
        return tuple(check.container)
    if isinstance(check, vol.All):
        return next((found for item in check.validators if (found := choices(item))), ())
    return choices(check[0]) if isinstance(check, list) and check else ()


def carried(records: list[dict[str, Any]], options: dict[str, Any], observer: str | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Write a full backup of a configuration, read it back and prepare its restore on an empty one."""
    entry = SimpleNamespace(data={"nodes": records, "observer_node_id": observer}, options=options)
    graph, restored = parse_backup(export_yaml(full_backup(entry)))
    return prepare_import(configuration({}), graph, "replace")[0], restored


def by_node(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The records by their identifier, without the values that mean the same as nothing."""
    return {record["node_id"]: {key: value for key, value in record.items() if key not in EXPORT_DEFAULTS or value != EXPORT_DEFAULTS[key]}
            for record in records}


class EverythingComesBackTests(TestCase):
    """What a backup carries comes back as it was."""

    maxDiff = None

    def test_every_option_comes_back(self):
        _, restored = carried(RECORDS, {**OPTIONS, **dict.fromkeys(LOCAL_OPTIONS, "local")})
        self.assertEqual(restored, OPTIONS)
        self.assertEqual(restored_options({}, restored, NOW), {**OPTIONS, SUPERVISION_CHANGED_AT: NOW})

    def test_each_option_comes_back_alone(self):
        for key, value in OPTIONS.items():
            with self.subTest(option=key):
                self.assertEqual(carried(RECORDS, {key: value})[1], {**dict.fromkeys(CARRIED_OPTIONS), key: value})

    def test_every_field_of_an_equipment_comes_back(self):
        graph, _ = carried(RECORDS, {}, OBSERVER)
        self.assertEqual(by_node(graph["nodes"]), by_node(RECORDS))
        self.assertEqual(graph["observer_node_id"], OBSERVER)

    def test_every_choice_of_a_field_comes_back(self):
        root = {"node_id": GATEWAY, "name": "Root", "yaml_key": "root", "is_root": True}
        tried = 0
        for marker, check in NODE_FIELDS.schema.items():
            field = marker.schema
            for choice in choices(check):
                sample = next(record[field] for record in RECORDS if field in record)
                # A place in the mesh and a link to the network belong to an access point.
                role = {"node_type": "access_point"} if field in ("mesh_role", "backhaul") else {}
                record = {"node_id": CLIENT, "name": "One", "yaml_key": "one", **role, field: [choice] if isinstance(sample, list) else choice}
                with self.subTest(field=field, choice=choice):
                    graph, _ = carried([root, record], {})
                    self.assertEqual(by_node(graph["nodes"]), by_node([root, record]))
                tried += 1
        self.assertGreaterEqual(tried, 30, "the choices of the fields were read")

    def test_a_text_comes_back_whatever_it_looks_like(self):
        texts = (AWKWARD, "yes", "null", "~", "1e3", "0x10", "12:30:45", "2026-12-25", "- a", "#a", "a: b", "{a}", "[a]", "&a", "*a", "!a",
                 "%a", "@a", "`a`", "'", '"', "\\", "=", "<<", "|", ">", " a ", "a\nb", "a\r\nb", "a\tb", "\x00", "\x07", "\x1b[0m", "\x7f", "\x85", "a\x85b c",
                 "\u200e", "\u2028", "\ufeff", "é", "☂", "\U0001f600")
        for text in texts:
            with self.subTest(text=ascii(text)):
                # A name says something: blank ones are refused.
                record = {"node_id": GATEWAY, "name": text if text.strip() else f"a{text}", "yaml_key": "root", "is_root": True, "family": text}
                options = {"identity_profiles": {text: {"model": text}}, "refused_wifi_proposals": [[GATEWAY, text, None]]}
                graph, restored = carried([record], options)
                self.assertEqual(graph["nodes"], [record])
                self.assertEqual({key: restored[key] for key in options}, options)


class RestoreTests(TestCase):
    """What a restore does to the settings in place."""

    def test_a_backup_names_every_setting_and_what_it_does_not_name_stays(self):
        self.assertEqual(carried([], {})[1], dict.fromkeys(CARRIED_OPTIONS), "a setting that is not set is written as such")
        here = {**OPTIONS, LOST_SOURCES: {CLIENT: {"at": 1.0}}, SUPERVISION_CHANGED_AT: 5.0}
        # A backup of this version decides of every setting; what is known of this Home Assistant stays.
        self.assertEqual(restored_options(here, carried([], {SUPERVISION_ENABLED: False})[1], NOW),
                         {SUPERVISION_ENABLED: False, LOST_SOURCES: here[LOST_SOURCES], SUPERVISION_CHANGED_AT: 5.0})
        for key in CARRIED_OPTIONS:
            with self.subTest(option=key):
                # A backup made before a setting appeared does not name it: the one in place is kept.
                earlier = {name: value for name, value in carried([], {})[1].items() if name != key}
                self.assertEqual(restored_options(here, earlier, NOW).get(key), here[key])
                self.assertEqual(left_alone(here, earlier), 1)
                self.assertEqual(left_alone({}, earlier), 0, "a setting at its default is nothing to tell")

    def test_supervision_paused_or_resumed_by_a_backup_changes_now(self):
        paused, running = {SUPERVISION_ENABLED: False, SUPERVISION_CHANGED_AT: 5.0}, {SUPERVISION_CHANGED_AT: 5.0}
        self.assertEqual(restored_options(paused, {SUPERVISION_ENABLED: None}, NOW), {SUPERVISION_CHANGED_AT: NOW})
        self.assertEqual(restored_options(running, {SUPERVISION_ENABLED: False}, NOW), {SUPERVISION_ENABLED: False, SUPERVISION_CHANGED_AT: NOW})
        for same in (None, True):
            self.assertEqual(restored_options(running, {SUPERVISION_ENABLED: same}, NOW)[SUPERVISION_CHANGED_AT], 5.0)
        self.assertEqual(restored_options(paused, {}, NOW), paused)

    def test_the_changes_are_counted_as_the_settings_act(self):
        self.assertEqual(changed_settings(OPTIONS, OPTIONS), 0)
        self.assertEqual(changed_settings({}, {"alert_rules": {}, "wan_line_entities": [], "show_sidebar_panel": True, "failure_grace_seconds": 120}), 0,
                         "a default written down, or an empty list, changes nothing")
        self.assertEqual(changed_settings({"show_sidebar_panel": False}, {"alert_rules": {"area:cellar": {"minutes": 5}}}), 2)

    def test_a_backup_of_the_largest_tree_is_read_back(self):
        """What the integration exports it reads back, with a thousand equipment that each declare all they can."""
        richest = max((record for record in RECORDS if record.get("node_type") == "server"), key=len)
        root = next(record for record in RECORDS if record.get("is_root"))
        single = {"yaml_key", "mac_addresses", "ip", "parent_port", "assigned_router_id", "tracker_router_id", "router_tracker"}
        records = [root, *({**{field: value for field, value in richest.items() if field not in single}, "parent_id": root["node_id"],
                            "node_id": str(UUID(int=0x5000 + index)), "yaml_key": f"synthetic-equipment-of-the-largest-tree-{index}",
                            "ip": f"198.51.{100 + index // 250}.{index % 250 + 1}",
                            "mac_addresses": [f"02:00:00:00:{index >> 8:02x}:{index & 255:02x}"]} for index in range(MAX_NODES - 1))]
        content = export_yaml(full_backup(SimpleNamespace(data={"nodes": records, "observer_node_id": None}, options=OPTIONS)))
        self.assertGreater(len(content.encode()), 512 * 1024, "the sample is a large one")
        graph, restored = parse_backup(content)
        self.assertEqual((len(graph["nodes"]), restored), (MAX_NODES, OPTIONS))
        self.assertEqual(len(parse_import_yaml(export_yaml(graph))["nodes"]), MAX_NODES)


class DictionaryTests(TestCase):
    """A dictionary that grows without its backup, or without its sample, fails here."""

    def test_every_option_the_code_uses_is_carried_or_left_out_for_a_reason(self):
        named, listed = used_keys(is_options)
        known = {*CARRIED_OPTIONS, *LOCAL_OPTIONS, *FOREIGN_OPTIONS}
        self.assertEqual({key: sorted(places) for key, places in named.items() if key not in known}, {}, HELP)
        self.assertEqual(listed - LISTED_READS, set(), "an option is read through a variable: " + HELP + ", then add the place here")
        self.assertEqual(LISTED_READS - listed, set(), "these places no longer read an option through a variable")
        self.assertEqual({key for key in (*LOCAL_OPTIONS, *FOREIGN_OPTIONS) if key not in named}, set(), "no code uses these any more")
        self.assertFalse(CARRIED_OPTIONS.keys() & LOCAL_OPTIONS.keys())

    def test_every_carried_option_has_its_sample(self):
        self.assertEqual(set(OPTIONS), set(CARRIED_OPTIONS), "backup_samples.OPTIONS holds one value per option a backup carries")
        rules = OPTIONS["alert_rules"].values()
        self.assertEqual(max(map(set, rules), key=len), {marker.schema for marker in ALERT_RULE})
        self.assertEqual({scope.partition(":")[0] for scope in OPTIONS["alert_rules"]}, {"device", "network", "area", "label"})
        agent = max(OPTIONS["agents"].values(), key=len)
        self.assertEqual((set(agent), set(agent["values"])), (set(AgentSettings.__annotations__), {LOG_LEVEL, *DECIDED_BOUNDS}))
        self.assertEqual({field for profile in OPTIONS["identity_profiles"].values() for field in profile}, set(PROFILE_FIELDS))
        self.assertEqual({review["status"] for review in OPTIONS["inventory_report_reviews"].values()}, {"confirmed", "rejected"})
        self.assertEqual(set(OPTIONS["thresholds"]), set(SPEC))
        self.assertEqual([key for key, value in OPTIONS["thresholds"].items() if value == DEFAULTS[key]], [])

    def test_every_field_of_an_equipment_has_its_sample(self):
        self.assertEqual({field for record in RECORDS for field in record}, {marker.schema for marker in NODE_FIELDS.schema},
                         "backup_samples.RECORDS holds every field of an equipment")
        self.assertEqual({field: record[field] for record in RECORDS for field in record
                          if field in EXPORT_DEFAULTS and record[field] == EXPORT_DEFAULTS[field]}, {}, "a default is not written")
        radios = [radio for record in RECORDS for radio in record.get("wifi_radios", ())]
        self.assertEqual({key for radio in radios for key in radio}, _RADIO_KEYS)
        self.assertEqual({key for radio in radios for network in radio["networks"] for key in network}, _NETWORK_KEYS)
        self.assertEqual({key for record in RECORDS for network in record.get("wifi_networks", ()) for key in network}, _PROFILE_KEYS)

    def test_nothing_else_is_stored_without_a_word(self):
        named, _ = used_keys(is_entry_data)
        self.assertEqual({key: sorted(places) for key, places in named.items() if key not in ENTRY_DATA}, {},
                         "the configuration entry holds something the backup does not know")
        self.assertEqual(set(configuration({"nodes": [], **{key: {} for key, word in ENTRY_DATA.items() if word != "carried"}})),
                         {"schema_version", *(key for key, word in ENTRY_DATA.items() if word == "carried")})
        stores = {name for path in COMPONENT.rglob("*.py")
                  for name in re.findall(r'"ha_network_center\.\{\w+\}\.([\w-]+)"', path.read_text(encoding="utf-8"))}
        self.assertEqual(stores, set(STORES), "a new file: does it hold a decision of the administrator that a backup should carry?")
