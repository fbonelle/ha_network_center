"""What stops with an equipment: devices cut off, those another access point could take, those left without Internet."""

import inspect
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from homeassistant.config_entries import ConfigEntryState

from custom_components.ha_network_center.model.impact import ImpactMap, node_impact, placement, weak_points
from custom_components.ha_network_center.panel import insight_commands


def row(key, kind="device", parent=None, **fields):
    return {"node_id": key, "name": key, "node_type": kind, "parent_id": parent, "link": "wired" if parent else None, **fields}


def client(key, parent, **fields):
    return row(key, link="wifi", observed_wifi_parent_id=parent, **fields)


def radios(*networks):
    """One radio per (band, name) pair."""
    return [{"band_ghz": band, "networks": [{"ssid": name}]} for band, name in networks]


def network():
    """A box, its router, two switches in a row, Home Assistant behind them and three access points."""
    return [
        row("box", "gateway", is_root=True, wifi_radios=radios((2.4, "Demo-Box"))),
        row("router", "router", "box", wifi_radios=radios((2.4, "Demo"), (5, "Demo"))),
        row("office", "switch", "router"),
        row("cellar", "switch", "office"),
        row("assistant", "server", "cellar"),
        row("hall", "access_point", "cellar", wifi_radios=radios((2.4, "Demo"), (5, "Demo"))),
        row("garden", "access_point", "cellar", wifi_radios=radios((2.4, "Demo-IoT"))),
        row("nas", "server", "office"),
        client("phone", "hall", observed_ssid="Demo", wifi_band_ghz=5),
        client("valve", "garden", observed_ssid="Demo-IoT", wifi_band_ghz=2.4),
        client("television", "box", observed_ssid="Demo-Box", wifi_band_ghz=2.4),
    ]


class PlacementTests(unittest.TestCase):
    def test_the_order_of_the_evidence_is_the_one_of_the_views(self):
        self.assertEqual(placement({"parent_id": "a", "observed_wifi_parent_id": "b"}).parent, "a")
        self.assertEqual(placement({"observed_wifi_parent_id": "b", "estimated_wifi_parent_id": "c"}).parent, "b")
        self.assertEqual(placement({"estimated_wifi_parent_id": "c", "last_wifi_parent_id": "d"}).parent, "c")
        self.assertEqual(placement({"last_wifi_parent_id": "d", "network_router_id": "e"}).parent, "d")
        found = placement({"network_router_id": "e", "detected_link": "wifi"})
        self.assertEqual((found.parent, found.network_only, found.wireless), ("e", True, True))

    def test_a_declared_cable_sets_every_radio_reading_aside(self):
        found = placement({"link": "wired", "observed_wifi_parent_id": "b", "network_router_id": "e", "wifi_band_ghz": 5})
        self.assertEqual((found.parent, found.wireless), ("e", False))

    def test_a_band_means_wifi_only_without_a_declared_link(self):
        self.assertTrue(placement({"parent_id": "a", "wifi_band_ghz": 5}).wireless)
        self.assertFalse(placement({"parent_id": "a", "link": "mesh", "wifi_band_ghz": 5}).wireless)
        self.assertFalse(placement({}).wireless)


class ImpactTests(unittest.TestCase):
    def impact(self, key, rows=None, observer="assistant"):
        return node_impact(rows or network(), observer, key)

    def test_a_switch_cuts_what_is_plugged_and_lets_the_clients_of_another_radio_move(self):
        found = self.impact("cellar")
        self.assertEqual(found["cut"], ["assistant", "hall", "garden", "valve"])
        self.assertEqual((found["movable"], found["others"]), (["phone"], ["router"]))
        self.assertTrue(found["silences"])

    def test_a_router_below_keeps_its_local_network_without_the_internet_access(self):
        found = self.impact("box")
        self.assertEqual(found["cut"], ["television"])
        self.assertEqual(set(found["local"]), {row["node_id"] for row in network()} - {"box", "television"})

    def test_the_access_points_of_a_stopped_router_take_nobody(self):
        found = self.impact("router")
        self.assertEqual((found["movable"], found["others"], found["local"]), ([], [], []))
        self.assertEqual(len(found["cut"]), 8)

    def test_an_access_point_that_carries_no_way_to_home_assistant_does_not_silence_it(self):
        found = self.impact("hall")
        self.assertEqual((found["cut"], found["movable"], found["silences"]), ([], ["phone"], False))

    def test_the_only_radio_of_a_network_cuts_its_clients(self):
        self.assertEqual(self.impact("garden")["cut"], ["valve"])

    def test_the_same_name_on_the_network_of_another_router_takes_nobody(self):
        rows = network()
        rows[0]["wifi_radios"] = radios((5, "Demo"))
        rows[1]["wifi_radios"] = []
        self.assertEqual(self.impact("hall", rows)["cut"], ["phone"])

    def test_two_access_points_without_a_known_router_say_nothing_of_one_network(self):
        rows = [{"node_id": key, "node_type": "access_point", "wifi_radios": radios((5, "Demo"))} for key in ("one", "two")]
        phone = {"node_id": "phone", "node_type": "device", "parent_id": "one", "link": "wifi", "observed_ssid": "Demo"}
        found = self.impact("one", [*rows, phone], observer=None)
        self.assertEqual((found["cut"], found["movable"]), (["phone"], []))

    def test_another_radio_counts_only_on_a_band_the_client_uses(self):
        rows = network()
        rows[1]["wifi_radios"] = radios((2.4, "Demo"))
        self.assertEqual(self.impact("hall", rows)["cut"], ["phone"])
        rows[8]["wifi_capabilities"] = {"bands": [2.4, 5]}
        self.assertEqual(self.impact("hall", rows)["movable"], ["phone"])

    def test_a_radio_without_a_band_may_serve_any_client(self):
        rows = network()
        rows[1]["wifi_radios"] = [{"networks": [{"ssid": "Demo"}]}]
        self.assertEqual(self.impact("hall", rows)["movable"], ["phone"])

    def test_a_client_whose_network_is_not_read_moves_when_every_name_of_its_band_is_elsewhere(self):
        rows = network()
        rows[8].pop("observed_ssid")
        self.assertEqual(self.impact("hall", rows)["movable"], ["phone"])
        rows[5]["wifi_radios"] = radios((5, "Demo"), (5, "Demo-Guest"))
        self.assertEqual(self.impact("hall", rows)["cut"], ["phone"], "it may be on the name no other radio broadcasts")
        rows[8]["usual_ssid"] = "Demo"
        self.assertEqual(self.impact("hall", rows)["movable"], ["phone"])

    def test_a_bssid_declared_without_a_name_says_nothing(self):
        rows = network()
        rows[1]["wifi_radios"] = [{"band_ghz": 5, "networks": [{"bssid": "02:00:5e:00:00:01"}]}]
        self.assertEqual(self.impact("hall", rows)["cut"], ["phone"])

    def test_network_equipment_on_a_radio_is_never_said_to_move(self):
        rows = [*network(), row("relay", "access_point", link="wifi", observed_wifi_parent_id="hall", observed_ssid="Demo")]
        self.assertEqual(self.impact("hall", rows)["cut"], ["relay"])

    def test_an_end_device_carries_nothing(self):
        found = self.impact("phone")
        self.assertEqual((found["cut"], found["movable"], found["local"], found["silences"]), ([], [], [], False))
        self.assertTrue(self.impact("assistant")["silences"], "Home Assistant itself")

    def test_an_unknown_equipment_and_an_unknown_observer(self):
        self.assertIsNone(self.impact("nobody"))
        found = self.impact("cellar", observer="gone")
        self.assertEqual((found["silences"], found["home_assistant"]), (False, None))

    def test_readings_that_place_two_equipment_under_each_other_end(self):
        rows = [row("one", "access_point", observed_wifi_parent_id="two"), row("two", "access_point", observed_wifi_parent_id="one")]
        self.assertEqual(node_impact(rows, "one", "two")["cut"], ["one"])


class WeakPointsTests(unittest.TestCase):
    def test_the_way_out_of_home_assistant_and_what_a_cable_would_spare(self):
        found = weak_points(network(), "assistant")["home_assistant"]
        self.assertEqual(found, {"node_id": "assistant", "path": ["cellar", "office", "router", "box"],
                                 "shortcut": {"node_id": "router", "spares": ["cellar", "office"]}})

    def test_no_cable_is_proposed_past_a_server_or_when_already_on_the_router(self):
        rows = network()
        rows[4]["parent_id"] = "router"
        self.assertIsNone(ImpactMap.of(rows, "assistant").shortcut())
        rows[4]["parent_id"] = "nas"
        self.assertIsNone(ImpactMap.of(rows, "assistant").shortcut())
        rows[4]["parent_id"] = None
        self.assertEqual(weak_points(rows, "assistant")["home_assistant"], {"node_id": "assistant", "path": []})

    def test_each_carrier_once_those_on_the_way_out_first(self):
        found = weak_points([*network(), row("lost")], "assistant")
        self.assertEqual([item["node_id"] for item in found["carriers"]], ["box", "router", "office", "cellar", "garden", "hall"])
        self.assertEqual(found["carriers"][0], {"node_id": "box", "carries": 10, "cut": 1, "movable": 0, "local": 9,
                                                "others": 0, "silences": True})
        self.assertEqual((found["unplaced"], found["network_only"]), (1, 0))

    def test_a_client_whose_access_point_is_unknown_counts_for_its_router_alone(self):
        rows = [*network(), row("tablet", network_router_id="router", detected_link="wifi")]
        found = weak_points(rows, None)
        self.assertEqual((found["network_only"], found["home_assistant"]), (1, None))
        carried = {item["node_id"]: item["carries"] for item in found["carriers"]}
        self.assertEqual((carried["router"], carried["office"]), (9, 7))

    def test_an_empty_network_has_no_weak_point(self):
        self.assertEqual(weak_points([], None), {"home_assistant": None, "carriers": [], "unplaced": 0, "network_only": 0})


class CommandTests(unittest.TestCase):
    def ask(self, **message):
        runtime = SimpleNamespace(get_snapshot=lambda: {"nodes": network(), "observer_node_id": "assistant"})
        entry = SimpleNamespace(state=ConfigEntryState.LOADED, runtime_data=runtime)
        hass = SimpleNamespace(config_entries=SimpleNamespace(async_entries=lambda domain: [entry]))
        target = MagicMock()
        with self.assertLogs(insight_commands._LOGGER, "DEBUG") as logs:
            insight_commands._LOGGER.debug("probe")
            inspect.unwrap(insight_commands.failure_impact)(hass, target, {"id": 1, **message})
        return target, "\n".join(logs.output)

    def test_the_command_answers_one_equipment_or_the_whole_network_without_naming_it_in_the_log(self):
        target, logs = self.ask(node_id="cellar")
        self.assertEqual(target.send_result.call_args.args[1]["movable"], ["phone"])
        self.assertNotIn("cellar", logs)
        target, logs = self.ask()
        self.assertEqual(len(target.send_result.call_args.args[1]["carriers"]), 6)
        self.assertNotIn("assistant", logs)

    def test_an_equipment_that_left_is_refused(self):
        target, _ = self.ask(node_id="gone")
        self.assertEqual(target.send_error.call_args.args[:2], (1, "not_found"))


if __name__ == "__main__":
    unittest.main()
