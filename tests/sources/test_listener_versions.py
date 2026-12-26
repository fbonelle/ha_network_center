"""The version a Wi-Fi listener announces: read, compared, set aside, and shown with its source."""

from __future__ import annotations

import random
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

import probatio as vol

from custom_components.ha_network_center.const import VERSION
from custom_components.ha_network_center.sources import provider_settings
from custom_components.ha_network_center.sources.listener_versions import (
    LISTENER_VERSIONS_SEEN, MAX_VERSIONS_SEEN, PACKAGED_MODEL, listener_versions, release, seen_versions, to_update, version_gap,
    with_agents)
from custom_components.ha_network_center.sources.listeners import ListenerIndex

from .test_listeners import LISTENER, SECOND, entry, registry, status

HERE = "2026.12.3.16"
OLD, NEW = "2026.12.3.9", "2026.12.3.17"


def devices(**changes):
    """The registry device of each listener; ``None`` leaves one out."""
    found = {"first": {"name": "Office listener", "model": PACKAGED_MODEL, "sw_version": OLD, "name_by_user": None},
             "second": {"name": "Hall listener", "model": PACKAGED_MODEL, "sw_version": HERE, "name_by_user": None}}
    for key, fields in changes.items():
        found[key] = {**found[key], **fields}
    return SimpleNamespace(async_get=lambda key: SimpleNamespace(**found[key]) if key in found else None)


def index():
    found = ListenerIndex.read(registry(entry("sensor.first_status", "status"), entry("sensor.second_status", "status", listener=SECOND)))
    found.listeners[LISTENER].device_id, found.listeners[SECOND].device_id = "first", "second"
    return found


def read(first=OLD, second=HERE, *, seen=None, state="listening", integration=HERE, **changed):
    states = {"sensor.first_status": status("sensor.first_status", state, **({"version": first} if first is not None else {})),
              "sensor.second_status": status("sensor.second_status", **({"version": second} if second is not None else {}))}
    return listener_versions(SimpleNamespace(states=states), index(), devices(**changed), integration, seen)


class VersionTests(TestCase):
    def test_versions_are_compared_number_by_number(self):
        for version, gap in ((OLD, "older"), (NEW, "newer"), (HERE, None), ("2026.12.10.0", "newer"), ("2025.12.3.99", "older"), ("2027.1.0.0", "newer")):
            with self.subTest(version=version):
                self.assertEqual(version_gap(version, HERE), gap)
        self.assertIsNotNone(release(VERSION), "the integration's own version is one that compares")

    def test_a_text_that_is_no_release_is_never_compared(self):
        for version in ("development", "", "2026.12.3", "2026.12.3.16.1", "2026.12.3.x", "2026.12.3.16\n", "v2026.12.3.16", "٢٠٢٦.12.3.1", None, 3, True, ["2026.12.3.1"], {}):
            with self.subTest(version=version):
                self.assertIsNone(version_gap(version, HERE))
        self.assertIsNone(version_gap(OLD, "development"))

    def test_each_listener_says_its_version_and_how_it_differs(self):
        first, second = read()
        self.assertEqual((first.listener_id, first.name, first.version, first.gap, first.token), (LISTENER, "Office listener", OLD, "older", f"older:{OLD}"))
        self.assertEqual((second.version, second.gap), (HERE, None))
        self.assertEqual(to_update([first, second]), [{"id": LISTENER, "name": "Office listener", "version": OLD, "gap": "older"}])
        self.assertEqual(to_update(read(NEW))[0]["gap"], "newer")

    def test_the_device_says_the_last_version_known_of_an_offline_listener_which_is_not_listed(self):
        first, _ = read(None, state="unavailable")
        self.assertEqual((first.version, first.gap, first.offline), (OLD, "older", True))
        self.assertEqual(to_update([first]), [], "it is said offline already, and may be the one being updated")

    def test_the_state_wins_over_the_device_and_a_listener_without_a_version_says_nothing(self):
        states = {"sensor.first_status": status("sensor.first_status", version=NEW)}
        self.assertEqual([item.version for item in listener_versions(SimpleNamespace(states=states), index(), devices(), HERE)], [NEW, HERE])
        without = devices(first={"sw_version": None}, second={"sw_version": " "})
        self.assertEqual(listener_versions(SimpleNamespace(states={}), index(), without, HERE), [])
        self.assertEqual(listener_versions(SimpleNamespace(states={}), index(), SimpleNamespace(async_get=lambda key: None), HERE), [])

    def test_another_device_that_follows_the_contract_numbers_its_versions_its_own_way(self):
        states = {"sensor.first_status": status("sensor.first_status", version="2024.6.1.2")}
        first = listener_versions(SimpleNamespace(states=states), index(), devices(first={"model": "Wi-Fi listener (ESPHome)"}), HERE)[0]
        self.assertEqual((first.version, first.gap), ("2024.6.1.2", None))

    def test_a_difference_set_aside_stays_so_until_the_version_or_the_way_it_differs_changes(self):
        seen = {LISTENER: f"older:{OLD}"}
        self.assertEqual(to_update(read(seen=seen)), [])
        self.assertEqual(to_update(read(seen=seen, integration="2027.1.0.0")), [{"id": SECOND, "name": "Hall listener", "version": HERE, "gap": "older"}],
                         "the one set aside stays set aside when the integration moves on")
        self.assertEqual(len(to_update(read("2026.12.3.10", seen=seen))), 1, "another version is told")
        self.assertEqual(len(to_update(read(NEW, seen={LISTENER: f"older:{NEW}"}))), 1, "so is the other way")

    def test_an_agent_says_its_version_for_the_listener_it_runs(self):
        agents = [{"id": "02005e00aa01", "name": "Office", "version": OLD, "online": True, "listener": LISTENER},
                  {"id": "02005e00aa02", "name": "Annex", "version": NEW, "online": True}, {"id": "02005e00aa03", "name": "Shed", "version": OLD, "online": False},
                  {"id": "02005e00aa04", "name": "Silent", "online": True}, {"id": "02005e00aa05", "name": "Same", "version": HERE, "online": True}]
        found = with_agents(read(second=OLD), agents, HERE, {"02005e00aa02": f"newer:{NEW}"})
        self.assertEqual([(item.name, item.gap, item.offline, item.seen) for item in found], [
            ("Hall listener", "older", False, False), ("Office", "older", False, False), ("Annex", "newer", False, True),
            ("Shed", "older", True, False), ("Same", None, False, False)], "a listener an agent runs is told once, by its agent")
        self.assertEqual([item["name"] for item in to_update(found)], ["Hall listener", "Office"])

    def test_what_was_set_aside_is_read_back_entry_by_entry(self):
        good = {LISTENER: f"older:{OLD}"}
        self.assertEqual(seen_versions({**good, "x": "older:2026.12.3.9", SECOND: "sideways:2026.12.3.9", 3: "older:2026.12.3.9", "020000000003": 5,
                                        "020000000004": "older:2026.12.3.9\n"}), good)
        for damaged in (None, [], "x", 3, [["a", "b"]]):
            self.assertEqual(seen_versions(damaged), {})

    def test_whatever_a_listener_writes_as_its_version_is_read_without_failing(self):
        rng = random.Random(16)
        for _ in range(400):
            value = rng.choice([None, True, 3, 2.5, [], {}, "", " ", "\x00", "9" * 400, "2026." * 50, f"{rng.randint(0, 9999)}.{rng.randint(0, 99999)}.1.1",
                                "".join(chr(rng.randint(1, 0x2fff)) for _ in range(rng.randint(1, 60)))])
            for item in read(value):
                self.assertLessEqual(len(item.version), 40)
                self.assertIn(item.gap, (None, "older", "newer"))

    def test_the_network_sources_show_the_version_of_each_listener(self):
        states = {"sensor.first_status": status("sensor.first_status", version=OLD), "sensor.second_status": status("sensor.second_status", version=VERSION)}
        found = registry(entry("sensor.first_status", "status"), entry("sensor.second_status", "status", listener=SECOND))
        for item, device in zip(found.entities.values(), ("first", "second"), strict=True):
            item.device_id = device
        hass = MagicMock()
        hass.states.get = states.get
        hass.config_entries.async_entries.return_value = []
        hass.config.components = set()
        with patch.object(provider_settings.er, "async_get", return_value=found), patch.object(provider_settings.dr, "async_get") as device_registry:
            device_registry.return_value = SimpleNamespace(async_get=devices().async_get, devices={}, child_devices={})
            rows = provider_settings.source_catalog(hass, SimpleNamespace(options={}, data={}, runtime_data=None))
        first, second = next(row for row in rows if row["key"] == "wifi_listener")["listeners"]
        self.assertEqual((first["version"], first["version_gap"]), (OLD, "older"))
        self.assertEqual((second["version"], "version_gap" in second), (VERSION, False))


class SetAsideCommandTests(TestCase):
    """An administrator asks not to be told of a difference any more."""

    def setUp(self):
        from homeassistant.config_entries import ConfigEntryState

        from custom_components.ha_network_center.panel import inventory_commands
        self.command = inventory_commands.acknowledge_listener_versions
        self.entry = SimpleNamespace(state=ConfigEntryState.LOADED, options={"kept": True}, data={}, entry_id="entry",
                                     runtime_data=SimpleNamespace(listener_versions=read(OLD, NEW)))
        self.hass, self.connection = MagicMock(), MagicMock()
        self.hass.config_entries.async_entries.return_value = [self.entry]
        self.hass.config_entries.async_update_entry.side_effect = lambda entry, options=None, **_: setattr(entry, "options", options)
        self.connection.user.is_admin = True

    def call(self, *ids):
        self.connection.reset_mock()
        self.hass.config_entries.async_update_entry.reset_mock()
        self.command.__wrapped__(self.hass, self.connection, {"id": 1, "type": "x", "listener_ids": list(ids)})
        error = self.connection.send_error.call_args
        return error.args[1] if error else None

    def test_the_answer_is_kept_with_the_version_it_concerns(self):
        self.assertIsNone(self.call(LISTENER))
        self.assertEqual(self.entry.options, {"kept": True, LISTENER_VERSIONS_SEEN: {LISTENER: f"older:{OLD}"}})
        self.assertIsNone(self.call(LISTENER, SECOND))
        self.assertEqual(self.entry.options[LISTENER_VERSIONS_SEEN], {LISTENER: f"older:{OLD}", SECOND: f"newer:{NEW}"})
        self.assertIsNone(self.call(LISTENER, SECOND))
        self.hass.config_entries.async_update_entry.assert_not_called()

    def test_a_listener_that_differs_from_nothing_is_refused_whole(self):
        for ids in (("020000000009",), (LISTENER, "020000000009")):
            self.assertEqual(self.call(*ids), "not_found")
            self.assertEqual(self.entry.options, {"kept": True})

    def test_the_answers_kept_are_bounded_the_oldest_leaving_first(self):
        former = {f"{number:012x}": f"older:{OLD}" for number in range(MAX_VERSIONS_SEEN)}
        self.entry.options = {LISTENER_VERSIONS_SEEN: former}
        self.assertIsNone(self.call(LISTENER))
        stored = self.entry.options[LISTENER_VERSIONS_SEEN]
        self.assertEqual((len(stored), "000000000000" in stored, LISTENER in stored), (MAX_VERSIONS_SEEN, False, True))

    def test_the_message_is_checked(self):
        schema = self.command._ws_schema
        for wrong in ({"listener_ids": []}, {"listener_ids": ["x"]}, {"listener_ids": [LISTENER, LISTENER]}, {"listener_ids": LISTENER}, {}):
            with self.subTest(wrong=wrong), self.assertRaises(vol.Invalid):
                schema({"id": 1, "type": "ha_network_center/acknowledge_listener_versions", **wrong})
