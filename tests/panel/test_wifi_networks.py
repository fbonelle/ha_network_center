"""The answer that says what the Wi-Fi networks are for: what it writes, what it refuses, and what an undo gives back."""

from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import MagicMock, patch
from uuid import UUID

from custom_components.ha_network_center.model.topology import parse_nodes
from custom_components.ha_network_center.panel import declaration_commands, wifi_network_commands
from custom_components.ha_network_center.panel.undo import MAX_UNDO

BOX, HALL, UP, CELLAR, PHONE = (str(UUID(int=number)) for number in range(1, 6))


def radio(*names, band=5):
    return {"band_ghz": band, "networks": [{"ssid": name, **({"purpose": said} if said else {})} for name, said in names]}


class AnswerTests(TestCase):
    def setUp(self):
        self.entry = Obj(entry_id="test", options={}, data={"observer_node_id": None, "nodes": [
            {"node_id": BOX, "name": "Box", "node_type": "router", "is_root": True},
            {"node_id": HALL, "name": "Hall", "node_type": "access_point", "parent_id": BOX, "wifi_radios": [radio(("Demo", "main"), ("Objects", "iot"))]},
            {"node_id": UP, "name": "Upstairs", "node_type": "access_point", "parent_id": BOX, "wifi_radios": [radio(("Demo", "iot"), ("Lab", None))]},
            {"node_id": CELLAR, "name": "Cellar", "node_type": "access_point", "parent_id": BOX, "wifi_radios": [radio(("Demo", None))]},
            {"node_id": PHONE, "name": "Phone", "parent_id": HALL}]})
        self.entry.runtime_data = MagicMock(network_answers={}, topology=parse_nodes(self.entry.data["nodes"]))
        self.entry.runtime_data.update_topology.side_effect = lambda topology, _observer: setattr(self.entry.runtime_data, "topology", topology)
        self.hass, self.target = MagicMock(), MagicMock()
        self.hass.config_entries.async_update_entry.side_effect = lambda entry, **values: vars(entry).update(values)
        for module in (wifi_network_commands, declaration_commands):
            self.enterContext(patch.object(module, "_entry", return_value=self.entry))

    def call(self, command, **message):
        self.target.reset_mock()
        command.__wrapped__(self.hass, self.target, {"id": 1, **message})
        return self.target.send_error.call_args.args[1] if self.target.send_error.called else self.target.send_result.call_args.args[1]

    def networks(self):
        return {(item["router_id"], item["ssid"]): item for item in self.entry.runtime_data.topology.wifi_networks}

    def settle(self, *answers):
        """Each answer: who holds the network, its name, its use, and more."""
        shown = self.networks()
        return self.call(wifi_network_commands.set_wifi_networks, networks=[
            {"router_id": holder, "ssid": name, "token": shown[holder, name]["token"] if (holder, name) in shown else "0" * 16, "purpose": purpose, **more}
            for holder, name, purpose, more in ((*answer, {}) if len(answer) == 3 else answer for answer in answers)])

    def record(self, key):
        return next(record for record in self.entry.data["nodes"] if record["node_id"] == key)

    def said(self):
        return {(key, item["ssid"]): item.get("purpose") for key in (HALL, UP, CELLAR) for one in self.record(key)["wifi_radios"] for item in one["networks"]}

    def test_one_answer_serves_every_access_point_and_leaves_the_other_networks(self):
        before = self.entry.data
        result = self.settle((BOX, "Demo", "secondary", {"goal": "mobility", "label": None}))
        self.assertRegex(result["undo"], r"^[0-9a-f]{32}$")
        self.assertEqual(self.record(BOX)["wifi_networks"], [{"ssid": "Demo", "purpose": "secondary", "goal": "mobility"}])
        self.assertEqual(self.said(), {(HALL, "Demo"): None, (HALL, "Objects"): "iot", (UP, "Demo"): None, (UP, "Lab"): None, (CELLAR, "Demo"): None})
        self.assertEqual({key[1]: (item["state"], item.get("purpose")) for key, item in self.networks().items()}, {"Demo": ("set", "secondary"), "Objects": ("agreed", "iot"), "Lab": ("unset", None)})
        self.assertEqual(self.hass.config_entries.async_update_entry.call_count, 1)
        self.assertEqual(self.call(wifi_network_commands.undo_wifi_networks, token=result["undo"]), {})
        self.assertEqual(self.entry.data, before, "what each access point said comes back, the two that disagreed included")
        self.assertEqual(self.call(wifi_network_commands.undo_wifi_networks, token=result["undo"]), "not_found")

    def test_several_networks_are_one_write_and_the_same_answer_again_changes_nothing(self):
        answers = [(BOX, "Demo", "main"), (BOX, "Objects", "iot"), (BOX, "Lab", "custom", {"label": "Cameras"})]
        self.settle(*answers)
        self.assertEqual(self.record(BOX)["wifi_networks"], [{"ssid": "Demo", "purpose": "main"}, {"ssid": "Objects", "purpose": "iot"}, {"ssid": "Lab", "purpose": "custom", "label": "Cameras"}])
        before = self.entry.data
        self.hass.config_entries.async_update_entry.reset_mock()
        self.settle(*answers)
        self.hass.config_entries.async_update_entry.assert_not_called()
        self.assertEqual((self.entry.data, set(self.said().values())), (before, {None}))

    def test_a_use_left_unspecified_is_a_decision_and_leaves_no_line(self):
        self.settle((BOX, "Demo", None))
        self.assertEqual((self.record(BOX).get("wifi_networks"), self.networks()[BOX, "Demo"]["state"]), (None, "unset"))

    def test_an_access_point_apart_keeps_what_its_radios_said_and_may_come_back(self):
        self.settle((BOX, "Demo", "main", {"apart": [UP, CELLAR]}))
        self.assertEqual((self.record(UP)["wifi_networks"], self.record(CELLAR)["wifi_networks"]), ([{"ssid": "Demo", "purpose": "iot"}], [{"ssid": "Demo"}]))
        shown = self.networks()
        self.assertEqual({key[0]: (item["state"], item.get("purpose"), item.get("own", False)) for key, item in shown.items() if key[1] == "Demo"},
                         {BOX: ("set", "main", False), UP: ("set", "iot", True), CELLAR: ("set", None, True)})
        self.settle((UP, "Demo", "guest"), (CELLAR, "Demo", None, {"join": True}))
        self.assertEqual((self.record(UP)["wifi_networks"], "wifi_networks" in self.record(CELLAR)), ([{"ssid": "Demo", "purpose": "guest"}], False))
        self.assertEqual([one["node_id"] for one in self.networks()[BOX, "Demo"]["access_points"]], [HALL, CELLAR])
        self.settle((UP, "Demo", None))
        self.assertEqual(self.record(UP)["wifi_networks"], [{"ssid": "Demo"}], "without a use it is still another network")

    def test_a_network_nobody_broadcasts_is_forgotten_on_request_only(self):
        self.settle((BOX, "Lab", "secondary"))
        self.record(UP)["wifi_radios"] = [radio(("Demo", "iot"))]
        self.entry.runtime_data.topology = parse_nodes(self.entry.data["nodes"])
        self.assertEqual(self.networks()[BOX, "Lab"]["access_points"], [])
        self.assertEqual(self.settle((BOX, "Demo", None, {"forget": True})), "invalid_format", "it is still broadcast")
        self.settle((BOX, "Lab", None, {"forget": True}))
        self.assertNotIn("wifi_networks", self.record(BOX))

    def test_each_refusal_writes_nothing(self):
        before = self.entry.data
        for answers, code in (
                ([(BOX, "Unknown", "main")], "not_found"), ([(HALL, "Demo", "main")], "not_found"), ([(BOX, "demo", "main")], "not_found"),
                ([(BOX, "Objects", "iot"), (BOX, "Unknown", "main")], "not_found"), ([(BOX, "Demo", "main"), (BOX, "Demo", "iot")], "not_found"),
                ([(BOX, "Demo", "main", {"token": "f" * 16})], "settings_changed"), ([(BOX, "Demo", "main", {"label": "Cameras"})], "invalid_format"),
                ([(BOX, "Demo", "main", {"apart": [PHONE]})], "invalid_format"), ([(BOX, "Demo", "main", {"apart": [HALL, UP, CELLAR]})], "invalid_format"),
                ([(BOX, "Demo", None, {"join": True})], "invalid_format")):
            self.assertEqual(self.settle(*answers), code, answers)
        with patch.object(wifi_network_commands, "parse_nodes", side_effect=ValueError):
            self.assertEqual(self.settle((BOX, "Demo", "main")), "invalid_topology")
        self.assertIs(self.entry.data, before)
        self.hass.config_entries.async_update_entry.assert_not_called()

    def test_an_undo_gives_nothing_back_over_a_later_change(self):
        first = self.settle((BOX, "Demo", "main"))["undo"]
        self.settle((BOX, "Demo", "guest"))
        self.assertEqual(self.call(wifi_network_commands.undo_wifi_networks, token=first), "settings_changed")
        self.assertEqual(self.record(BOX)["wifi_networks"], [{"ssid": "Demo", "purpose": "guest"}])
        for _ in range(MAX_UNDO + 1):
            self.settle((BOX, "Demo", "guest"))
        self.assertEqual((len(self.entry.runtime_data.network_answers), self.call(wifi_network_commands.undo_wifi_networks, token=first)), (MAX_UNDO, "not_found"))

    def test_the_log_counts_and_names_nobody(self):
        with self.assertLogs(wifi_network_commands._LOGGER, "DEBUG") as logs:
            self.settle((BOX, "Demo", "custom", {"label": "Cameras", "apart": [UP]}))
            self.settle((BOX, "Unknown", "main"))
        self.assertFalse([line for line in logs.output for word in ("Demo", "Cameras", "Unknown", BOX, UP) if word in line], logs.output)

    def test_the_radio_window_of_both_versions_goes_on_working(self):
        self.settle((BOX, "Demo", "main"), (BOX, "Lab", "secondary"))
        shown = self.entry.runtime_data.topology.published_radios
        self.assertEqual(shown[UP], [radio(("Demo", "main"), ("Lab", None))], "secondary has no word there")
        write = declaration_commands.set_wifi_radios
        # The window of this version gives the uses back as they were shown; a wider channel is all it changes.
        wider = [{**shown[HALL][0], "channel_width_mhz": 80}]
        self.assertEqual(self.call(write, node_id=HALL, radios=wider, previous=shown[HALL]), {"radios": [{**radio(("Demo", None), ("Objects", "iot")), "channel_width_mhz": 80}]})
        self.assertEqual(self.record(BOX)["wifi_networks"], [{"ssid": "Demo", "purpose": "main"}, {"ssid": "Lab", "purpose": "secondary"}])
        # One of the version before changes the use there: it is the one of the network, on every access point.
        shown = self.entry.runtime_data.topology.published_radios
        self.call(write, node_id=UP, radios=[radio(("Demo", "guest"), ("Lab", None))], previous=shown[UP])
        self.assertEqual(self.record(BOX)["wifi_networks"], [{"ssid": "Demo", "purpose": "guest"}, {"ssid": "Lab", "purpose": "secondary"}])
        self.assertEqual(self.entry.runtime_data.topology.published_radios[CELLAR], [radio(("Demo", "guest"))])
        former = [radio(("Demo", "iot"), ("Lab", None))]
        self.assertEqual(self.call(write, node_id=UP, radios=former, previous=shown[UP]), "settings_changed", "the use changed since that window was opened")
        # A window of this version changes no use: one settled meanwhile, from that very window, does not refuse its radios.
        self.assertEqual(self.call(write, node_id=UP, radios=[{**shown[UP][0], "channel_width_mhz": 40}], previous=shown[UP])["radios"][0]["channel_width_mhz"], 40)
        self.assertEqual(self.record(BOX)["wifi_networks"][0], {"ssid": "Demo", "purpose": "guest"})
