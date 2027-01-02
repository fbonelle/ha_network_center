"""What comes from outside is refused or set aside at the edge, and what stands beside it is kept.

Three edges are tried here with what no caller should send, beyond the cases each module
tests for itself:

- the WebSocket commands, every one of them: a message that lacks a required field, carries
  one of the wrong type, or adds a field the command does not know, is refused by its schema
  before the command runs;
- the YAML import command: a document that cannot be read, lacks a required field, carries a
  value of the wrong type or a field nobody knows is refused whole with its reason and its
  place, nothing is written, and the same document without the fault is accepted;
- the reading of the sources: whatever state and attributes the entities of other
  integrations publish, a refresh reads them without failing, and an equipment whose own
  source is sound is still read.
"""

from __future__ import annotations

import asyncio
import copy
import importlib
import inspect
import math
import pkgutil
import re
import random
import unittest
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CoreState, State
import probatio as vol
import yaml

from custom_components.ha_network_center import panel
from custom_components.ha_network_center.connectors import CONNECTORS
from custom_components.ha_network_center.panel import transfer_commands, websocket_api
from custom_components.ha_network_center.sources.link_quality import tracker_reading
from custom_components.ha_network_center.runtime.coordinator import Runtime
from custom_components.ha_network_center.model.topology import parse_nodes
from custom_components.ha_network_center.sources.provider_settings import SourceStates
from custom_components.ha_network_center.model.document import export_yaml

# Every module of the panel, read from the package itself: a module added later is tried without being listed here.
COMMAND_MODULES = tuple(importlib.import_module(f"{panel.__name__}.{found.name}") for found in pkgutil.iter_modules(panel.__path__))
NODE = str(UUID(int=1))
OTHER = str(UUID(int=2))

# Values a field of a command may take: the first one a schema accepts makes the valid message
# every other check starts from.
CANDIDATES = (
    NODE, "synthetic", "wifi", "wired", "supervise", "merge", "confirm", "automatic_discovery", "integration",
    "2026-12-22", "0123456789abcdef", "0" * 32, "0" * 64, "name", "02:00:00:00:00:21", "notify.synthetic", "192.168.50.10",
    1, 7, 0, 1.5, True, False, None, [], [NODE], ["192.168.50.10", "192.168.50.20"], [[NODE, "wifi"]], {}, {NODE: None},
    {NODE: {"parent_id": None, "link": None}}, {"count": 8}, {"key": "synthetic", "owner": NODE, "token": "t", "report_action": "confirm"},
    100, 300, "recipient", "0123456789ab", ["0123456789ab"], {"tracking": "observe"}, {"dhcp_range": None, "static_ranges": []}, {"ports": None},
    {"ports": None, "assignments": {}}, {"ports": None, "uplink": None}, "skip", ["02:00:00:00:00:21"], 2.4, "performance",
    [{"router_id": NODE, "ssid": "Synthetic", "token": "0123456789abcdef", "purpose": None}],
)
# Values of a type no field of a command takes.
WRONG = (object(), {1, 2}, b"bytes", lambda: None)
# The fields that hold a secret. Home Assistant writes in its log the value a schema refuses, and hides there a
# password or a token, not these: their schema takes whatever is sent, and their command refuses it by itself.
SECRETS = {("ha_network_center/connect_agent", "key")}


def commands():
    """Every WebSocket command of the integration, by its type, with the schema Home Assistant checks."""
    found = {}
    for module in COMMAND_MODULES:
        for value in vars(module).values():
            schema = getattr(value, "_ws_schema", None)
            if callable(value) and isinstance(getattr(value, "_ws_command", None), str) and isinstance(schema, vol.Schema):
                found[value._ws_command] = schema
    return found


def required(schema):
    return [str(key) for key in schema.schema if isinstance(key, vol.Required) and str(key) not in ("id", "type")]


def refused(schema, message):
    try:
        schema(message)
    except vol.Invalid:
        return True
    return False


def valid_message(command, schema):
    """A message the schema accepts, built one required field at a time from ``CANDIDATES``."""
    message = {"id": 1, "type": command}
    for key in required(schema):
        for candidate in CANDIDATES:
            trial = {**message, key: candidate}
            try:
                schema(trial)
            except vol.MultipleInvalid as err:
                if any(error.path and str(error.path[0]) == key for error in err.errors):
                    continue
            except vol.Invalid as err:
                if err.path and str(err.path[0]) == key:
                    continue
            message = trial
            break
        else:
            return None
    return None if refused(schema, message) else message


class CommandSchemaTests(unittest.TestCase):
    """Every command refuses, before it runs, a message it could not read."""

    @classmethod
    def setUpClass(cls):
        cls.commands = commands()
        cls.valid = {command: valid_message(command, schema) for command, schema in cls.commands.items()}

    def test_every_command_of_the_namespace_is_tried(self):
        self.assertGreaterEqual(len(self.commands), 60, sorted(self.commands))
        # Every command a module of the panel names is one of them, or takes nothing but its type, which Home Assistant
        # checks by itself (it then refuses any other field): none is registered beside the schemas tried here.
        written = {name for module in COMMAND_MODULES for name in re.findall(r'"(ha_network_center/[a-z_]+)"', inspect.getsource(module))}
        bare = {value._ws_command for module in COMMAND_MODULES for value in vars(module).values()
                if callable(value) and isinstance(getattr(value, "_ws_command", None), str) and value._ws_schema is False}
        self.assertEqual((written - set(self.commands) - bare, bare & set(self.commands)), (set(), set()))
        self.assertGreaterEqual(len(bare), 5)
        self.assertTrue(all(command.startswith("ha_network_center/") for command in self.commands))
        self.assertEqual(sorted(command for command, message in self.valid.items() if message is None), [],
                         "a valid message could be built for every command")

    def test_home_assistant_is_given_every_command(self):
        # A command written and tried on its own answers nobody as long as the panel module does not register it.
        written = set(self.commands) | {value._ws_command for module in COMMAND_MODULES for value in vars(module).values()
                                        if callable(value) and isinstance(getattr(value, "_ws_command", None), str)}
        with patch.object(websocket_api.websocket_api, "async_register_command") as registered:
            websocket_api.register(MagicMock())
        given = [call.args[1]._ws_command for call in registered.call_args_list]
        self.assertEqual((written - set(given), len(given)), (set(), len(set(given))))

    def test_a_field_the_command_does_not_know_is_refused(self):
        for command, message in self.valid.items():
            with self.subTest(command=command):
                self.assertTrue(refused(self.commands[command], {**message, "unknown_optional_field": 1}))

    def test_a_missing_required_field_is_refused(self):
        tried = 0
        for command, message in self.valid.items():
            for key in required(self.commands[command]):
                with self.subTest(command=command, field=key):
                    self.assertTrue(refused(self.commands[command], {name: value for name, value in message.items() if name != key}))
                    tried += 1
            with self.subTest(command=command, field="id"):
                self.assertTrue(refused(self.commands[command], {name: value for name, value in message.items() if name != "id"}))
        self.assertGreaterEqual(tried, 40, "the commands that take a required field")

    def test_a_field_of_the_wrong_type_is_refused(self):
        tried = 0
        for command, message in self.valid.items():
            schema = self.commands[command]
            fields = [str(key) for key in schema.schema if str(key) not in ("id", "type")]
            for key in fields:
                for wrong in WRONG:
                    with self.subTest(command=command, field=key, wrong=type(wrong).__name__):
                        self.assertEqual(refused(schema, {**message, key: wrong}), (command, key) not in SECRETS)
                        tried += 1
            with self.subTest(command=command, field="type"):
                self.assertTrue(refused(schema, {**message, "type": "ha_network_center/another_command"}))
        self.assertGreaterEqual(tried, 300, "every field of every command, required or optional")

    def test_a_secret_is_never_refused_by_a_schema_which_would_have_it_logged(self):
        for command, key in SECRETS:
            schema = self.commands[command]
            self.assertIn(key, required(schema))
            for value in (*WRONG, *CANDIDATES, "x" * 100_000):
                with self.subTest(command=command, field=key, value=repr(value)[:20]):
                    self.assertFalse(refused(schema, {**self.valid[command], key: value}))
        # Nothing else is named like a secret without being listed here.
        named = {(command, str(key)) for command, schema in self.commands.items() for key in schema.schema
                 if any(word in str(key) for word in ("password", "secret", "psk", "credential"))}
        self.assertEqual(named - SECRETS, set())

    def test_the_valid_message_stays_valid_beside_them(self):
        for command, message in self.valid.items():
            with self.subTest(command=command):
                self.assertFalse(refused(self.commands[command], dict(message)))


DOCUMENT = {"schema_version": 1, "observer": None, "nodes": {
    "router": {"name": "Synthetic router", "role": "router", "root": True},
    "plug": {"name": "Synthetic plug", "uplink": {"parent": "router", "type": "wifi"}},
}}


def import_setup(nodes=()):
    """A loaded entry, its runtime and an administrator connection, as the import command meets them."""
    runtime = SimpleNamespace(import_lock=asyncio.Lock(), update_topology=MagicMock(), record_export=MagicMock())
    entry = SimpleNamespace(state=ConfigEntryState.LOADED, runtime_data=runtime, entry_id="synthetic",
                            data={"nodes": list(nodes), "observer_node_id": None}, options={})

    async def run(function, *args):
        return function(*args)

    started = []
    hass = SimpleNamespace(config_entries=SimpleNamespace(async_entries=lambda domain: [entry], async_update_entry=MagicMock()),
                           async_add_executor_job=run, started=started,
                           async_create_background_task=lambda work, name=None, eager_start=False: started.append(work))
    connection = MagicMock()
    connection.user.is_admin = True
    return hass, entry, connection


class ImportRemovalTests(unittest.IsolatedAsyncioTestCase):
    """A record an import leaves out is removed for good, except from the copy the import has just made."""

    async def test_a_record_left_out_is_erased_with_what_was_decided_about_it(self):
        kept, gone = "00000000-0000-0000-0000-000000000001", "00000000-0000-0000-0000-000000000002"
        hass, entry, connection = import_setup([{"node_id": kept, "yaml_key": "router", "name": "Router", "node_type": "router"},
                                                {"node_id": gone, "yaml_key": "nas", "name": "NAS", "parent_id": kept}])
        entry.options = {"identity_profiles": {gone: {"model": "Synthetic"}}}
        hass.config_entries.async_update_entry.side_effect = lambda target, data, options: vars(target).update(data=data, options=options)
        text = f"schema_version: 1\nnodes:\n  router:\n    id: {kept}\n    name: Router\n    role: router\n"
        copy = SimpleNamespace(async_save=AsyncMock(), async_load=AsyncMock())
        copy.async_save.side_effect = lambda document: setattr(copy.async_load, "return_value", document)
        erased = object()

        def departing(_hass, target, removed, records, _neighbors):
            self.assertEqual((removed, [record["node_id"] for record in records]), ([gone], [kept]))
            return erased, {**target.options, "identity_profiles": {}}

        with (patch.object(transfer_commands, "_serves", return_value=True), patch.object(transfer_commands, "import_backup", return_value=copy),
              patch.object(transfer_commands, "read_neighbors", AsyncMock(return_value=())), patch.object(transfer_commands, "record_change"),
              patch.object(transfer_commands, "departing", side_effect=departing),
              patch.object(transfer_commands, "erase_departed", AsyncMock(return_value=True)) as erase):
            message = {"id": 1, "yaml": text, "mode": "replace"}
            await _run(transfer_commands.import_topology, hass, connection, message)
            erase.assert_not_awaited()
            confirmation = connection.send_result.call_args.args[1]["confirmation"]
            hass.started.clear()
            await _run(transfer_commands.import_topology, hass, connection, {**message, "confirmation": confirmation})
        self.assertTrue(connection.send_result.call_args.args[1]["applied"])
        self.assertEqual(entry.options, {"identity_profiles": {}})
        erase.assert_awaited_once_with(hass, entry.runtime_data, erased, [gone], backups=False)
        self.assertFalse(entry.runtime_data.import_lock.locked())


    async def test_a_document_that_changes_nothing_writes_nothing(self):
        """Only the writing differs from the stored tree (a default a form stored): the import is told as already applied."""
        node = "00000000-0000-0000-0000-000000000001"
        hass, entry, connection = import_setup([{"node_id": node, "yaml_key": "nas", "name": "NAS", "sleepy": False, "ip": "192.0.2.9"}])
        text = f"schema_version: 1\nnodes:\n  nas:\n    id: {node}\n    name: NAS\n"
        with patch.object(transfer_commands, "_serves", return_value=True), patch.object(transfer_commands, "record_change") as told:
            for ip, cleared in (("192.0.2.9", {}), (None, {"nas": ["network.ip"]})):
                message = {"id": 1, "yaml": text + (f"    network:\n      ip: {ip}\n" if ip else ""), "mode": "replace"}
                hass.started.clear()
                await _run(transfer_commands.import_topology, hass, connection, message)
                previewed = connection.send_result.call_args.args[1]
                self.assertEqual(previewed["cleared_fields"], cleared, "a default that goes is no field cleared")
                if ip:
                    hass.started.clear()
                    await _run(transfer_commands.import_topology, hass, connection, {**message, "confirmation": previewed["confirmation"]})
                    self.assertTrue(connection.send_result.call_args.args[1]["applied"])
            told.assert_not_called()
        hass.config_entries.async_update_entry.assert_not_called()


class ImportBoundaryTests(unittest.IsolatedAsyncioTestCase):
    """The YAML import command refuses a document whole, says why and where, and writes nothing."""

    async def preview(self, text, mode="merge"):
        hass, entry, connection = import_setup()
        message = transfer_commands.import_topology._ws_schema({"id": 3, "type": "ha_network_center/import_topology", "yaml": text, "mode": mode})
        with patch.object(transfer_commands, "_serves", return_value=True):
            await _run(transfer_commands.import_topology, hass, connection, message)
        hass.config_entries.async_update_entry.assert_not_called()
        entry.runtime_data.update_topology.assert_not_called()
        return connection

    async def reason(self, text):
        connection = await self.preview(text)
        connection.send_result.assert_not_called()
        (identifier, code, reason), _ = connection.send_error.call_args
        self.assertEqual((identifier, code), (3, "invalid_topology"))
        return reason

    def yaml(self, change):
        document = copy.deepcopy(DOCUMENT)
        change(document)
        return yaml.safe_dump(document, sort_keys=False)

    async def test_a_sound_document_is_previewed(self):
        connection = await self.preview(self.yaml(lambda document: None))
        connection.send_error.assert_not_called()
        (identifier, result), _ = connection.send_result.call_args
        self.assertEqual((identifier, result["diff"]["added"]), (3, 2))
        self.assertRegex(result["confirmation"], r"^[0-9a-f]{64}$")

    async def test_a_document_that_cannot_be_read_is_refused(self):
        self.assertEqual(await self.reason("nodes: [unclosed"), "yaml")
        self.assertTrue((await self.reason("just a sentence")).startswith(("yaml", "invalid_value")))

    async def test_a_missing_required_field_is_refused_with_its_place(self):
        reason = await self.reason(self.yaml(lambda document: document["nodes"]["plug"].pop("name")))
        self.assertEqual(reason, "invalid_value:nodes.plug.name")

    async def test_a_value_of_the_wrong_type_is_refused_with_its_place(self):
        for field, wrong, place in (("name", ["a", "list"], "nodes.plug.name"), ("role", 12, "nodes.plug.role"), ("uplink", "router", "nodes.plug.uplink")):
            with self.subTest(field=field):
                def change(document, field=field, wrong=wrong):
                    document["nodes"]["plug"][field] = wrong
                reason = await self.reason(self.yaml(change))
                self.assertEqual(reason, "invalid_value:" + place)

    async def test_a_field_nobody_knows_is_refused_with_its_place(self):
        def change(document):
            document["nodes"]["plug"]["colour"] = "blue"
        reason = await self.reason(self.yaml(change))
        self.assertEqual(reason, "unknown_field:nodes.plug.colour")

    async def test_a_reference_to_no_record_is_refused(self):
        def change(document):
            document["nodes"]["plug"]["uplink"]["parent"] = "no-such-record"
        self.assertEqual(await self.reason(self.yaml(change)), "reference:nodes.plug.uplink.parent",
                         "a parent that does not exist is a reference, not a field nobody knows")

    def test_the_message_itself_is_checked_before_the_command_runs(self):
        schema = transfer_commands.import_topology._ws_schema
        sound = {"id": 3, "type": "ha_network_center/import_topology", "yaml": "nodes: {}", "mode": "merge"}
        schema(dict(sound))
        for broken in ({**sound, "mode": "overwrite"}, {**sound, "yaml": 12}, {**sound, "confirmation": "short"},
                       {key: value for key, value in sound.items() if key != "yaml"}, {**sound, "force": True}):
            with self.subTest(broken=sorted(broken)), self.assertRaises(vol.Invalid):
                schema(broken)

    async def test_an_export_reads_back_as_the_same_records(self):
        records = [{"node_id": NODE, "yaml_key": "router", "name": "Synthetic router", "node_type": "router"},
                   {"node_id": OTHER, "yaml_key": "plug", "name": "Synthetic plug", "parent_id": NODE, "link": "wifi"}]
        text = export_yaml({"nodes": records, "observer_node_id": None})
        hass, entry, connection = import_setup(records)
        message = transfer_commands.import_topology._ws_schema({"id": 4, "type": "ha_network_center/import_topology", "yaml": text, "mode": "replace"})
        with patch.object(transfer_commands, "_serves", return_value=True):
            await _run(transfer_commands.import_topology, hass, connection, message)
        (_, result), _ = connection.send_result.call_args
        self.assertEqual((result["diff"]["added"], result["diff"]["updated"], result["diff"]["removed"]), (0, 0, 0))


async def _run(handler, hass, connection, message):
    """Run a command as Home Assistant does once its schema accepted the message, to its end."""
    handler(hass, connection, message)
    for work in hass.started:
        await work


ROUTER, SOUND, TRIED = UUID(int=1), UUID(int=2), UUID(int=3)
SOURCES = {"state_entity": "binary_sensor.tried", "router_tracker": "device_tracker.tried", "ssid_entity": "sensor.tried_ssid",
           "bssid_entity": "sensor.tried_bssid", "power_sensor": "sensor.tried_power", "traffic_sensor": "sensor.tried_traffic",
           "power_switch": "switch.tried", "inventory_tracker": "device_tracker.tried_presence"}
NOW = 1_800_000_000.0


def anything(rng, depth=0):
    """A value of any shape an integration could publish in an attribute, or as a state."""
    simple = (None, True, False, 0, -1, 7, 10**30, 10**400, -(10**400), 3.5, float("nan"), float("inf"), "", "home", "not_home", "on", "off",
              "unavailable", "unknown", "wifi", "wired", "5", "2.4", "5 GHz", "02:00:00:00:00:21", "not a mac", "192.168.50.10",
              "999.1.1.1", "Synthetic SSID", "-61", "1e400", "é" * 40, b"bytes")
    choice = rng.random()
    if depth < 2 and choice < 0.12:
        return [anything(rng, depth + 1) for _ in range(rng.randrange(4))]
    if depth < 2 and choice < 0.24:
        return {rng.choice(("ip", "mac", "x", "band")): anything(rng, depth + 1) for _ in range(rng.randrange(3))}
    return rng.choice(simple)


ATTRIBUTES = ("ip", "mac", "host_name", "hostname", "ssid", "essid", "bssid", "ap_mac", "band", "frequency", "connection",
              "connection_type", "is_wired", "wired", "signal", "rssi", "signal_strength", "tx_rate", "rx_rate", "source_type",
              "last_time_reachable", "access_point", "ap_name", "radio", "unit_of_measurement", "device_class", "friendly_name",
              "interface", "link_rate", "packets", "last_seen", "essid_5g", "connected_to", "node", "speed")


class SourceReadingBoundaryTests(unittest.TestCase):
    """A refresh reads whatever the entities of other integrations hold, and still reads the sound ones."""

    def runtime(self, states):
        hass = MagicMock()
        hass.state = CoreState.running
        hass.config.components = set()
        hass.states.get = states.get
        topology = parse_nodes([
            {"node_id": str(ROUTER), "name": "Synthetic router", "node_type": "router", "is_root": True},
            {"node_id": str(SOUND), "name": "Sound sensor", "parent_id": str(ROUTER), "link": "wired", "state_entity": "binary_sensor.sound"},
            {"node_id": str(TRIED), "name": "Tried client", "mac_addresses": ["02:00:00:00:00:21"],
             "tracker_router_id": str(ROUTER), "service_entities": ["sensor.tried_service"], **SOURCES},
        ])
        with patch("custom_components.ha_network_center.storage.incident_journal.Store"):
            target = Runtime(hass, topology, "synthetic-entry", None)
        target.source_states = SourceStates(hass, set())
        return target

    def state(self, entity_id, value, attributes=None, age=5.0):
        moment = datetime.fromtimestamp(NOW - age, UTC)
        return State(entity_id, value, attributes or {}, last_changed=moment, last_reported=moment, last_updated=moment)

    def read(self, target):
        registry = MagicMock()
        registry.entities = {}
        registry.async_get = lambda entity_id: None
        with patch("custom_components.ha_network_center.runtime.source_reading.dr"), \
                patch("custom_components.ha_network_center.sources.provider_settings.er") as registries:
            registries.async_get.return_value = registry
            return target._read_sources(registry, NOW, False)

    def test_a_sound_source_is_read(self):
        states = {"binary_sensor.sound": self.state("binary_sensor.sound", "on", {"device_class": "connectivity"})}
        readings = self.read(self.runtime(states))
        sound = [observation for observation in readings.observations if observation.node_id == SOUND]
        self.assertEqual([observation.reachable for observation in sound], [True])

    def test_any_state_and_any_attributes_are_read_without_failing(self):
        rng = random.Random(20261222)
        entities = [*SOURCES.values(), "sensor.tried_service"]
        states = {}
        target = self.runtime(states)
        for attempt in range(400):
            states.clear()
            states["binary_sensor.sound"] = self.state("binary_sensor.sound", "on", {"device_class": "connectivity"})
            for entity_id in entities:
                if rng.random() < 0.15:
                    continue
                value = anything(rng)
                attributes = {name: anything(rng) for name in rng.sample(ATTRIBUTES, rng.randrange(len(ATTRIBUTES) // 2))}
                states[entity_id] = self.state(entity_id, value if isinstance(value, str) else str(value)[:200], attributes,
                                               age=rng.choice((0.0, 5.0, 4000.0, 10**7)))
            with self.subTest(attempt=attempt):
                readings = self.read(target)
                sound = [observation for observation in readings.observations if observation.node_id == SOUND]
                self.assertEqual([observation.reachable for observation in sound], [True],
                                 "the equipment whose own source is sound is still read")
                for band, _origin in readings.wifi_bands.values():
                    self.assertIn(band, (None, 2.4, 5.0, 6.0), "a band is one the radios know, whatever was published")

    def test_any_signal_and_any_rate_of_a_tracker_are_read_without_failing(self):
        """The link of a client is read from its tracker after the sources: a signal or a rate of any shape says nothing, and stops nothing."""
        rng = random.Random(20261227)
        platforms = (None, "an_integration_without_a_connector", *CONNECTORS)
        for value in (10**400, -(10**400), 10**30, float("nan"), float("inf"), "1e400", True, [3], {"x": 1}, b"-61"):
            state = self.state("device_tracker.tried", "home", {"signal": value, "rssi": value, "signal_strength": value, "tx_rate": value, "rx_rate": value})
            for platform in platforms:
                self.assertEqual(tracker_reading(state, platform, NOW, 300.0), {}, (platform, repr(value)[:20]))
        told = 0
        for attempt in range(600):
            attributes = {name: anything(rng) for name in rng.sample(ATTRIBUTES, rng.randrange(len(ATTRIBUTES) // 2))}
            attributes[rng.choice(("signal", "rssi", "signal_strength", "tx_rate", "rx_rate"))] = anything(rng)
            state = self.state("device_tracker.tried", "home", attributes)
            for platform in platforms:
                with self.subTest(attempt=attempt, platform=platform):
                    reading = tracker_reading(state, platform, NOW, 300.0)
                    self.assertTrue(all(math.isfinite(reading[key]) for key in ("signal_dbm", "rate_down_mbps", "rate_up_mbps") if key in reading))
                    told += bool(reading)
        self.assertGreater(told, 20, "and what is a signal is still read")
        # A sound reading beside them, so that the bounds above do not hide a reader that reads nothing.
        sound = self.state("device_tracker.tried", "home", {"signal": -61, "tx_rate": 433_000, "rx_rate": 866_000})
        self.assertEqual(tracker_reading(sound, None, NOW, 300.0)["signal_dbm"], -61.0)
        self.assertEqual({key: value for key, value in tracker_reading(sound, "tplink_router", NOW, 300.0).items() if key.startswith("rate")},
                         {"rate_down_mbps": 433.0, "rate_up_mbps": 866.0})


if __name__ == "__main__":
    unittest.main()
