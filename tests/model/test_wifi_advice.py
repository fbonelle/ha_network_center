"""What the radios heard and the signals read suggest changing in the Wi-Fi."""

import asyncio
import inspect
import random
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from homeassistant.config_entries import ConfigEntryState

from custom_components.ha_network_center.const import WIFI_ADVICE_ASIDE
from custom_components.ha_network_center.model.channel_plan import HomeNetwork, heard_radios, possible_spans
from custom_components.ha_network_center.model.channel_usage import Usage
from custom_components.ha_network_center.model.impact import ImpactMap
from custom_components.ha_network_center.model.network_uses import NetworkUses
from custom_components.ha_network_center.runtime.radio_loads import RadioLoads
from custom_components.ha_network_center.model.thresholds import DEFAULTS
from custom_components.ha_network_center.model.wifi_advice import MAX_ASIDE, set_aside, wifi_advice
from custom_components.ha_network_center.model.wifi_modes import COMPATIBILITY, DEFAULT_MODES, PERFORMANCE, WIFI_MODES, modes_in_force, with_mode
from custom_components.ha_network_center.model.wifi_networks import wifi_networks
from custom_components.ha_network_center.panel import insight_commands

LIMITS = dict(DEFAULTS)
COMPATIBLE, FAST = dict.fromkeys(DEFAULT_MODES, COMPATIBILITY), dict.fromkeys(DEFAULT_MODES, PERFORMANCE)


def access_point(key, *radios, parent="router", kind="access_point"):
    """An access point with radios given as (band, channel, width, name, facts)."""
    declared, heard = [], []
    for place, (band, channel, width, name, *facts) in enumerate(radios):
        bssid = f"02:00:5e:{sum(key.encode()) % 256:02x}:00:{place:02x}"
        declared.append({"band_ghz": band, "networks": [{"ssid": name, "bssid": bssid}]})
        if channel:
            heard.append({"bssid": bssid, "band_ghz": band, "channel": channel, "channel_width_mhz": width, **(facts[0] if facts else {})})
    return {"node_id": key, "name": key, "node_type": kind, "parent_id": parent, "link": "wired", "wifi_radios": declared,
            "heard_radios": heard, "effective_status": "online"}


def gateway(*radios):
    return access_point("router", *radios, parent=None, kind="router")


def client(key, parent, dbm, level="weak", band=5, **fields):
    return {"node_id": key, "name": key, "node_type": "device", "link": "wifi", "observed_wifi_parent_id": parent, "wifi_band_ghz": band,
            "effective_status": "online", "link_quality": {"signal_dbm": dbm, "signal_level": level}, **fields}


def published(rows):
    """The networks of these rows, as the snapshot gives them."""
    return [network.payload() for network in wifi_networks(rows)]


def settled(rows):
    """The same home once its administrator said what each network is for in one place: nothing is left on the radios."""
    found = {row["node_id"]: {**row, "wifi_networks": list(row.get("wifi_networks", ()))} for row in rows}
    for network in wifi_networks(rows):
        if network.state in ("agreed", "partial"):
            found[network.router_id]["wifi_networks"].append({"ssid": network.ssid, **network.use()})
            for key in network.points:
                found[key]["wifi_radios"] = [{**radio, "networks": [{name: value for name, value in item.items() if name != "purpose" or item.get("ssid") != network.ssid}
                                                                    for item in radio["networks"]]} for radio in found[key]["wifi_radios"]]
    return list(found.values())


def read(*rows, aside=(), findings=(), home=(), usage=None, loads=None, modes=None, listened=None, **limits):
    """The advice about these rows. It is read twice, with the uses on the radios then on the networks: both say the same, whatever the test."""
    def advice(told):
        return wifi_advice(told, published(told), {**LIMITS, **limits}, aside, findings, [HomeNetwork(*item) for item in home], usage, loads, modes, listened=listened)
    answer = advice(rows)
    if any("purpose" in item for row in rows for radio in row.get("wifi_radios") or () for item in radio["networks"]) and len(rows) < 30:
        assert advice(settled(rows)) == answer, "the advice follows the use, wherever it is written"
    return answer


def told(answer, kind):
    return [item for item in answer["advice"] if item["kind"] == kind]


def names(items):
    return [item["node_id"] for item in items]


class SpanTests(unittest.TestCase):
    def test_a_channel_of_2_4_ghz_at_20_and_at_40_mhz(self):
        self.assertEqual(possible_spans(2.4, 1, 20), ((2402, 2422),))
        self.assertEqual(possible_spans(2.4, 6, 20), ((2427, 2447),))
        self.assertEqual(possible_spans(2.4, 14, 20), ((2474, 2494),))
        self.assertEqual(possible_spans(2.4, 1, 40), ((2402, 2442),), "the second half stands on channel 5")
        self.assertEqual(possible_spans(2.4, 11, 40), ((2432, 2472),), "the second half stands on channel 7")
        self.assertEqual(possible_spans(2.4, 6, 40), ((2427, 2467), (2407, 2447)), "either side is possible")

    def test_a_wide_channel_of_5_ghz_is_a_fixed_block(self):
        self.assertEqual(possible_spans(5, 48, 160), ((5170, 5330),))
        self.assertEqual(possible_spans(5, 100, 160), ((5490, 5650),))
        self.assertEqual(possible_spans(5, 116, 80), ((5570, 5650),))
        self.assertEqual(possible_spans(5, 44, 40), ((5210, 5250),))
        self.assertEqual(possible_spans(5, 157, 80), ((5735, 5815),))

    def test_a_channel_of_6_ghz_and_the_two_places_of_320_mhz(self):
        self.assertEqual(possible_spans(6, 1, 20), ((5945, 5965),))
        self.assertEqual(possible_spans(6, 37, 160), ((6105, 6265),))
        self.assertEqual(possible_spans(6, 5, 320), ((5945, 6265),))
        self.assertEqual(possible_spans(6, 37, 320), ((5945, 6265), (6105, 6425)))

    def test_a_width_or_a_channel_that_does_not_exist_there(self):
        self.assertEqual(possible_spans(5, 132, 160), ((5650, 5670),), "no 160 MHz block stands there")
        self.assertEqual(possible_spans(5, 70, 20), ())


class RadioTests(unittest.TestCase):
    def test_a_radio_is_one_whatever_its_networks_and_needs_a_channel(self):
        row = access_point("hall", (5, 36, 80, "Demo", {"utilization": 20, "stations": 2}), (5, None, None, "Demo-2"))
        row["wifi_radios"][0]["networks"].append({"ssid": "Demo-IoT", "bssid": "02:00:5e:00:01:01"})
        row["heard_radios"].append({"bssid": "02:00:5e:00:01:01", "band_ghz": 5, "channel": 36, "utilization": 25, "stations": 3})
        row["wifi_radios"].append({"networks": [{"ssid": "Demo-3"}]})
        [radio] = heard_radios(ImpactMap.of([gateway(), row], None), NetworkUses())
        self.assertEqual((radio.width, radio.utilization, radio.stations, radio.index), (80, 25, 5, 1))
        self.assertEqual(radio.group, ("router", (("Demo", None), ("Demo-IoT", None))))

    def test_a_bssid_declared_without_a_name_belongs_to_its_equipment(self):
        row = gateway((2.4, 6, 20, "Demo"))
        del row["wifi_radios"][0]["networks"][0]["ssid"]
        self.assertEqual(heard_radios(ImpactMap.of([row], None), NetworkUses())[0].group, ("router", (("router", "router"),)))

    def test_a_radio_without_an_announced_width_takes_20_mhz(self):
        [radio] = heard_radios(ImpactMap.of([gateway((2.4, 6, None, "Demo"))], None), NetworkUses())
        self.assertEqual((radio.width, radio.certain, radio.index), (20, (2427, 2447), None))


class LoadTests(unittest.TestCase):
    """What is left to say of a busy channel once its band is arranged at best."""

    ROW = staticmethod(lambda load=80, *more: gateway((2.4, 1, 20, "Demo", {"utilization": load, "stations": 4}), *more))

    def test_the_traffic_of_the_home_is_told_as_its_own(self):
        busy = {(2.4, channel): Usage(80 if channel == 1 else 10, 70 if channel == 1 else 0, 0, 80) for channel in range(1, 14)}
        [item] = read(self.ROW(), usage=busy)["advice"]
        self.assertEqual((item["kind"], item["level"], item["channel"], item["own"], "faster" in item), ("loaded", "info", 1, True, False))
        [item] = read(self.ROW(80, (5, 36, 80, "Demo", {})), usage=busy)["advice"]
        self.assertEqual((item["level"], item["faster"]), ("act", True), "the devices that can are better on 5 GHz")

    def test_without_an_analysis_whose_traffic_it_is_stays_unknown(self):
        [item] = read(self.ROW())["advice"]
        self.assertEqual((item["unknown"], "own" in item), (True, False))
        calm = {(2.4, channel): Usage(75, 20, 0, 75) for channel in range(1, 14)}
        [item] = read(self.ROW(), usage=calm)["advice"]
        self.assertFalse(item.keys() & {"unknown", "own"}, "every channel is as busy with others: neither its own traffic nor a better place")

    def test_a_busy_mesh_is_told_once(self):
        [item] = read(gateway((5, 36, 80, "Demo", {"utilization": 75})), access_point("hall", (5, 36, 80, "Demo", {"utilization": 82})))["advice"]
        self.assertEqual((item["kind"], names(item["radios"]), item["utilization"]), ("loaded", ["router", "hall"], [75, 82]))

    def test_the_threshold_in_force_decides(self):
        row = gateway((5, 36, 80, "Demo", {"utilization": 60, "stations": 4}))
        self.assertEqual(read(row)["advice"], [])
        self.assertEqual(len(told(read(row, radio_loaded_percent=50), "loaded")), 1)

    def test_the_average_of_the_last_minutes_takes_the_place_of_the_last_reading(self):
        bssid = self.ROW()["heard_radios"][0]["bssid"]
        self.assertEqual(read(self.ROW(95), loads={bssid: 40})["advice"], [])
        self.assertEqual(read(self.ROW(5), loads={bssid: 90})["advice"][0]["utilization"], [90, 90])

    def test_a_network_already_told_where_to_go_is_not_told_busy_too(self):
        rows = [gateway((2.4, 6, 20, "Demo", {"utilization": 85})), access_point("one", (2.4, 6, 20, "One", {"utilization": 85}))]
        answer = read(*rows)
        moving = names(told(answer, "plan")[0]["radios"])
        self.assertEqual(len(moving), 1)
        self.assertNotIn(moving[0], [key for item in told(answer, "loaded") for key in names(item["radios"])])

    def test_a_busy_channel_without_a_client_is_told_for_information(self):
        [item] = read(gateway((2.4, 6, 20, "Demo", {"utilization": 55, "stations": 0})))["advice"]
        self.assertEqual((item["kind"], item["level"], item["utilization"]), ("idle", "info", [55, 55]))
        self.assertEqual(read(gateway((2.4, 6, 20, "Demo", {"utilization": 49, "stations": 0})))["advice"], [])


def broadcasting(key, *radios, parent="router", kind="access_point"):
    """An access point whose radios give (band, name, what it is for), one network each; None for a band or a use nobody declared."""
    return {"node_id": key, "name": key, "node_type": kind, "parent_id": parent, "link": "wired", "effective_status": "online", "wifi_radios": [
        {"band_ghz": band, "networks": [{"ssid": name, **({"purpose": purpose} if purpose else {})}]} for band, name, purpose in radios]}


def home(*radios, **fields):
    return broadcasting("router", *radios, parent=None, kind="router", **fields)


class WeakTests(unittest.TestCase):
    """What a weak client is told: a network to try when what is declared makes it certain, else to come closer."""

    HOME = ((5, "Demo", "main"), (2.4, "Demo-Objects", "iot"), (2.4, "Demo-Reach", "main"))

    def proposed(self, radios, *more, key="phone", **fields):
        """The network proposed to one weak client of the router."""
        found = read(home(*radios), *more, client(key, fields.pop("parent", "router"), -75, **{"observed_ssid": "Demo", **fields}))["advice"]
        [item] = [item for item in found if item["kind"] == "weak"]
        return item.get("network")

    def test_a_weak_client_is_offered_the_2_4_ghz_network_of_the_same_use(self):
        rows = [home(*self.HOME), client("speaker", "router", -91, observed_ssid="Demo"), client("console", "router", -84, usual_ssid="Demo")]
        [item] = read(*rows)["advice"]
        self.assertEqual((item["kind"], item["level"], item["network"], item["router_id"]), ("weak", "act", "Demo-Reach", "router"))
        self.assertEqual([(one["node_id"], one["signal_dbm"]) for one in item["clients"]], [("speaker", -91), ("console", -84)])
        # An object of a network for objects has its own.
        self.assertEqual(self.proposed([(5, "Things", "iot"), *self.HOME], observed_ssid="Things"), "Demo-Objects")

    def test_the_names_decide_nothing(self):
        for reach, objects in (("Z-Reach", "A-Objects"), ("0-Reach", "A-Objects"), ("A-Reach", "Z-Objects")):
            self.assertEqual(self.proposed([(5, "Demo", "main"), (2.4, objects, "iot"), (2.4, reach, "main")]), reach)
            self.assertIsNone(self.proposed([(5, "Demo", "main"), (2.4, objects, "iot")]), "a phone is never sent among the objects")
        for one, two in (("A", "B"), ("B", "A")):
            self.assertIsNone(self.proposed([(5, "Demo", "main"), (2.4, one, "main"), (2.4, two, "main")]), "two networks that would do equally leave the choice to the reader")

    def test_a_doubt_leaves_the_advice_about_the_distance(self):
        """Nothing is proposed from a use nobody declared, a contradiction, a router that is not the client's, or a place nobody is sure of."""
        cases = {
            "the use of its own network is not declared": ([(5, "Demo", None), (2.4, "Demo-Reach", "main")], {}),
            "the use of the other one is not declared": ([(5, "Demo", "main"), (2.4, "Demo-Reach", None)], {}),
            "no use is declared at all": ([(5, "Demo", None), (2.4, "Demo-Reach", None)], {}),
            "two uses are declared for its own network": ([(5, "Demo", "main"), (6, "Demo", "iot"), (2.4, "Demo-Reach", "main")], {}),
            "a guest network is no main one": ([(5, "Demo", "main"), (2.4, "Demo-Guests", "guest")], {}),
            "the same name on both bands": ([(5, "Demo", "main"), (2.4, "Demo", "main"), (2.4, "Demo-Reach", "main")], {}),
            "the same name on a radio without a band": ([(5, "Demo", "main"), (None, "Demo", "main"), (2.4, "Demo-Reach", "main")], {}),
            "the other one is on both bands": ([(5, "Demo", "main"), (5, "Demo-Reach", "main"), (2.4, "Demo-Reach", "main")], {}),
            "the network the client is on is not known": (self.HOME, {"observed_ssid": None}),
            "the network the client is on is not declared": (self.HOME, {"observed_ssid": "Neighbour"}),
            "the client is on 2.4 GHz already": (self.HOME, {"band": 2.4}),
            "the client does not know 2.4 GHz": (self.HOME, {"wifi_capabilities": {"bands": [5, 6]}}),
            "the band is not known": (self.HOME, {"band": None}),
            "only its router is known": (self.HOME, {"parent": None, "network_router_id": "router"}),
            "only the last access point is known": (self.HOME, {"parent": None, "last_wifi_parent_id": "router"}),
            "it is heard elsewhere": (self.HOME, {"heard_wifi_parent_id": "hall"}),
            "it is declared under another access point": (self.HOME, {"parent_id": "hall"}),
        }
        # Another access point of the same router: it says nothing of what the router declares differently.
        hall = broadcasting("hall", (5, "Demo-Hall", "main"))
        for reason, (radios, fields) in cases.items():
            with self.subTest(reason):
                self.assertIsNone(self.proposed(radios, hall, **fields))
        self.assertEqual(self.proposed(self.HOME, hall, wifi_capabilities={"bands": [2.4, 5]}), "Demo-Reach", "the same client, with nothing in doubt")
        # A use declared on another access point of the same router is the use of that network everywhere it is broadcast.
        hall = broadcasting("hall", (5, "Demo", "main"), (2.4, "Demo-Reach", "main"))
        self.assertEqual(self.proposed([(5, "Demo", None), (2.4, "Demo-Reach", None)], hall), "Demo-Reach")
        # What its own access point does not broadcast is out of its reach, and the network of another router is another one.
        self.assertIsNone(self.proposed([(5, "Demo", "main"), (2.4, "Demo-Reach", "main")], broadcasting("attic", (5, "Demo", "main")), parent="attic"))

    def network_of(self, **uses):
        """The network proposed when the home settled what its networks are for: 5 GHz ``Demo``, then the 2.4 GHz ones."""
        rows = home(*((5 if name == "Demo" else 2.4, name, None) for name in uses))
        return told(read({**rows, "wifi_networks": [{"ssid": name, **use} for name, use in uses.items()]}, client("phone", "router", -75, observed_ssid="Demo")), "weak")[0].get("network")

    def test_secondary_and_custom_networks_are_only_offered_to_their_own(self):
        secondary, main = {"purpose": "secondary"}, {"purpose": "main"}
        cameras, garden, silent = ({"purpose": "custom", "label": "Cameras"}, {"purpose": "custom", "label": "Garden"}, {"purpose": "custom"})
        for mine, other, expected in ((secondary, secondary, "Reach"), (main, secondary, None), (secondary, main, None), (cameras, cameras, "Reach"), (cameras, garden, None),
                                      (cameras, silent, None), (silent, silent, None), ({}, {}, None), (cameras, secondary, None)):
            self.assertEqual(self.network_of(Demo=mine, Reach=other), expected, (mine, other))
        self.assertEqual(self.network_of(Demo=main, Objects={"purpose": "iot"}, Lab=secondary, Reach=main), "Reach")

    def test_a_device_that_moves_about_is_not_sent_under_another_name(self):
        for goal, expected in ((None, "Reach"), ("stability", "Reach"), ("mobility", None)):
            self.assertEqual(self.network_of(Demo={"purpose": "main", **({"goal": goal} if goal else {})}, Reach={"purpose": "main"}), expected, goal)

    def test_one_name_under_two_routers_makes_two_networks_and_two_answers(self):
        other = broadcasting("annex", (5, "Demo", "main"), (2.4, "Demo-Reach", "main"), parent=None, kind="router")
        rows = [home(*self.HOME), other, client("phone", "router", -75, observed_ssid="Demo"), client("tablet", "annex", -76, observed_ssid="Demo")]
        found = told(read(*rows), "weak")
        self.assertEqual(sorted((item["router_id"], item["network"], *names(item["clients"])) for item in found),
                         [("annex", "Demo-Reach", "tablet"), ("router", "Demo-Reach", "phone")])
        self.assertEqual([item["aside"] for item in told(read(*rows, aside=[item["token"] for item in found[0]["clients"]]), "weak")].count(True), 1)
        # The use declared under one router says nothing of the same name under the other.
        rows[1] = broadcasting("annex", (5, "Demo", None), (2.4, "Demo-Reach", "main"), parent=None, kind="router")
        self.assertEqual(sorted(("network" in item, *names(item["clients"])) for item in told(read(*rows), "weak")), [(False, "tablet"), (True, "phone")])

    def test_a_severe_and_a_mild_signal_are_told_and_set_aside_apart(self):
        rows = lambda phone=-75, speaker=-90: [home(*self.HOME), client("phone", "router", phone, observed_ssid="Demo"), client("speaker", "router", speaker, observed_ssid="Demo")]  # noqa: E731
        severe, mild = told(read(*rows()), "weak")
        self.assertEqual([(item["level"], item["network"], names(item["clients"])) for item in (severe, mild)], [("act", "Demo-Reach", ["speaker"]), ("info", "Demo-Reach", ["phone"])])
        self.assertNotEqual(severe["token"], mild["token"])
        stored = set_aside(read(*rows()), [], severe["token"], True)
        self.assertEqual([(item["aside"], names(item["clients"])) for item in told(read(*rows(), aside=stored), "weak")], [(True, ["speaker"]), (False, ["phone"])])
        # What was set aside holds while the signal is no worse, and a mild case set aside comes back once it is severe.
        self.assertEqual([(item["level"], item["aside"]) for item in told(read(*rows(speaker=-79), aside=stored), "weak")], [("info", True), ("info", False)])
        stored = set_aside(read(*rows()), stored, mild["clients"][0]["token"], True)
        self.assertEqual([(item["level"], item["aside"], names(item["clients"])) for item in told(read(*rows(phone=-88), aside=stored), "weak")],
                         [("act", True, ["speaker"]), ("act", False, ["phone"])])

    def test_one_device_is_set_aside_without_the_others_and_taken_back(self):
        rows = [home(*self.HOME), *(client(key, "router", dbm, observed_ssid="Demo") for key, dbm in (("phone", -72), ("console", -74), ("tablet", -76)))]
        [card] = told(read(*rows), "weak")
        console = next(item for item in card["clients"] if item["node_id"] == "console")
        stored = set_aside(read(*rows), ["f" * 16], console["token"], True)
        left, put = sorted(told(read(*rows, aside=stored), "weak"), key=lambda item: item["aside"])
        self.assertEqual((stored[0], names(left["clients"]), left["aside"], names(put["clients"]), put["aside"]), ("f" * 16, ["tablet", "phone"], False, ["console"], True))
        # The card stands for each of its devices, for a page of an earlier version as for this one.
        everyone = set_aside(read(*rows, aside=stored), stored, left["token"], True)
        self.assertEqual([(item["aside"], len(item["clients"])) for item in told(read(*rows, aside=everyone), "weak")], [(True, 3)])
        [whole] = told(read(*rows, aside=everyone), "weak")
        self.assertEqual(set_aside(read(*rows, aside=everyone), everyone, whole["token"], False), ["f" * 16])
        # Set aside while it was severe, it is taken back whole once it is mild.
        rows[1]["link_quality"]["signal_dbm"] = -95
        [grave] = [item for item in told(read(*rows), "weak") if item["level"] == "act"]
        stored = set_aside(read(*rows), [], grave["token"], True)
        rows[1]["link_quality"]["signal_dbm"] = -72
        again = read(*rows, aside=stored)
        [hidden] = [item for item in told(again, "weak") if item["aside"]]
        self.assertEqual((names(hidden["clients"]), set_aside(again, stored, hidden["token"], False)), (["phone"], []))

    def test_another_network_to_try_is_another_advice(self):
        rows = [home(*self.HOME), client("phone", "router", -75, observed_ssid="Demo")]
        stored = set_aside(read(*rows), [], told(read(*rows), "weak")[0]["token"], True)
        rows[0] = home((5, "Demo", "main"), (2.4, "Demo-Objects", "iot"))
        [item] = told(read(*rows, aside=stored), "weak")
        self.assertEqual(("network" in item, item["aside"]), (False, False), "the use of a network changed: what is proposed changed, and is told again")

    def test_an_old_signal_an_absent_client_and_a_fair_one_say_nothing(self):
        stale = client("one", "router", -90)
        stale["link_quality"]["signal_stale"] = True
        answer = read(gateway(), stale, client("two", "router", -90, effective_status="offline"), client("three", "router", -65, "fair"),
                      client("four", "router", -50, "good"))
        self.assertEqual((answer["advice"], answer["fine"]["good"], answer["fine"]["fair"]), ([], 1, 1))

    def test_whatever_is_declared_a_network_is_proposed_by_what_it_is_for(self):
        """Random homes: what is proposed is a 2.4 GHz network of the same declared use, of the same access point, and the order of nothing matters."""
        chance = random.Random(190)
        proposed = 0
        for _ in range(3000):
            radios = [(chance.choice((2.4, 5, 6, None)), chance.choice("ABCD"), chance.choice((None, "main", "main", "iot", "guest"))) for _ in range(chance.randint(1, 7))]
            fields = {"observed_ssid": chance.choice("ABCD"), "band": chance.choice((2.4, 5, 5, 6)), **({"wifi_capabilities": {"bands": chance.sample([2.4, 5, 6], 2)}} if chance.random() < .3 else {})}
            network = self.proposed(radios, **fields)
            shuffled = chance.sample(radios, len(radios))
            self.assertEqual(self.proposed(shuffled, **fields), network)
            renamed = {name: str(place) for place, name in enumerate(chance.sample("ABCD", 4))}
            self.assertEqual(self.proposed([(band, renamed[name], purpose) for band, name, purpose in radios], **{**fields, "observed_ssid": renamed[fields["observed_ssid"]]}),
                             renamed.get(network or ""))
            if network is None:
                continue
            proposed += 1
            uses = {purpose for _, name, purpose in radios if name == network and purpose}
            own = {purpose for _, name, purpose in radios if name == fields["observed_ssid"] and purpose}
            self.assertEqual((len(own), uses), (1, own))
            self.assertEqual({band for band, name, _ in radios if name == network}, {2.4})
            self.assertFalse({band for band, name, _ in radios if name == fields["observed_ssid"]} & {2.4, None})
        self.assertGreater(proposed, 20)


class FasterTests(unittest.TestCase):
    """A busy 2.4 GHz channel sends its devices to 5 GHz only where they have a network to go to."""

    def faster(self, *rows):
        [item] = told(read(*rows), "loaded")
        return item["level"], item.get("faster", False)

    def busy(self, name, purpose=None, *radios):
        row = gateway((2.4, 6, 20, name, {"utilization": 90, "stations": 4}))
        if purpose:
            row["wifi_radios"][0]["networks"][0]["purpose"] = purpose
        row["wifi_radios"] += home(*radios)["wifi_radios"]
        return row

    def test_the_same_name_or_the_same_declared_use_of_the_same_router(self):
        self.assertEqual(self.faster(self.busy("Demo", None, (5, "Demo", None))), ("act", True))
        self.assertEqual(self.faster(self.busy("Demo", "main", (6, "Demo-Fast", "main"))), ("act", True))
        for reason, rows in {
            "another use": [self.busy("Objects", "iot", (5, "Demo", "main"))],
            "a use nobody declared": [self.busy("Demo", None, (5, "Demo-Fast", "main"))],
            "guests": [self.busy("Demo", "main", (5, "Guests", "guest"))],
            "nothing faster": [self.busy("Demo", "main", (2.4, "Demo-2", "main"))],
            "the network of another router": [self.busy("Demo", "main"), broadcasting("annex", (5, "Demo", "main"), parent=None, kind="router")],
        }.items():
            with self.subTest(reason):
                self.assertEqual(self.faster(*rows), ("info", False))


class AnswerTests(unittest.TestCase):
    def test_what_is_to_do_comes_first_and_a_token_holds_while_the_advice_does(self):
        def rows(load):
            return [gateway((2.4, 1, 40, "Demo", {"utilization": load, "stations": 0})), access_point("hall", (2.4, 6, 20, "One")),
                    client("console", "router", -72)]
        first, second = read(*rows(55)), read(*rows(60))
        self.assertEqual([(item["kind"], item["level"]) for item in first["advice"]], [("plan", "act"), ("weak", "info")])
        self.assertEqual([item["token"] for item in first["advice"]], [item["token"] for item in second["advice"]], "a load that moves changes nothing")
        token = first["advice"][0]["token"]
        self.assertEqual([item["aside"] for item in read(*rows(55), aside=[token])["advice"]], [True, False])
        moved = rows(55)
        moved[1] = access_point("hall", (2.4, 5, 20, "One"))
        self.assertNotEqual(read(*moved)["advice"][0]["token"], token)

    def test_a_token_is_the_one_the_versions_before_the_modes_gave(self):
        """What was set aside then stays aside, and a page left open over the update sets aside what it shows."""
        rows = [gateway((2.4, 1, 40, "Demo", {"utilization": 30, "stations": 4}), (5, 36, 80, "Demo", {"utilization": 90, "stations": 6}),
                        (6, 37, 160, "Demo", {"utilization": 55, "stations": 0})),
                access_point("hall", (2.4, 3, 20, "Demo-IoT", {"utilization": 20, "stations": 9})), client("phone", "router", -82)]
        thread = [("Demo Thread", 15)]
        # As 2026.12.4.10 gave them for these very rows. A weak signal is no longer among them: what is
        # set aside is now one device, for one gravity and one network to try.
        former = {"plan": "1056f28b4688e5de", "loaded": "c6f8731d0407f68f", "idle": "58df3a4476e9d777"}
        self.assertEqual({item["kind"]: item["token"] for item in read(*rows, home=thread)["advice"] if item["kind"] != "weak"}, former)
        fast = {item["kind"]: item["token"] for item in read(*rows, home=thread, modes=FAST)["advice"] if item["kind"] != "weak"}
        self.assertNotEqual(fast.pop("plan"), former["plan"], "what the band is for makes another advice of its arrangement")
        self.assertEqual(fast, {kind: token for kind, token in former.items() if kind != "plan"}, "and of nothing else")

    def test_the_protection_is_fine_only_when_it_is_heard_and_nothing_is_to_review(self):
        row = gateway((5, 36, 80, "Demo", {"security": "wpa3"}))
        self.assertTrue(read(row)["fine"]["protected"])
        self.assertFalse(read(row, findings=[{"kind": "open"}])["fine"]["protected"])
        self.assertFalse(read(gateway((5, 36, 80, "Demo")))["fine"]["protected"])

    def test_the_radios_give_the_room_they_take_in_every_case(self):
        [radio] = read(gateway((2.4, 6, 40, "Demo", {"utilization": 12, "stations": 0})))["radios"]
        self.assertEqual(radio, {"node_id": "router", "band_ghz": 2.4, "channel": 6, "width": 40, "low": 2427, "high": 2447,
                                 "network": 0, "utilization": 12, "stations": 0})

    def test_nothing_heard_and_nothing_read(self):
        self.assertEqual(read(), {"advice": [], "home": [], "radios": [], "bands": [], "unheard": [],
                                  "fine": {"good": 0, "fair": 0, "protected": False, "clear": [], "together": []}})


class CommandTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        rows = [gateway((2.4, 1, 40, "Demo")), access_point("hall", (2.4, 6, 20, "One"))]
        self.entry = SimpleNamespace(state=ConfigEntryState.LOADED, options={}, runtime_data=SimpleNamespace(
            home_networks=None, home_networks_lock=asyncio.Lock(), listened_bands=lambda: frozenset({2.4, 5}), channel_watch=SimpleNamespace(usage=lambda now: {}), radio_loads=RadioLoads(), get_snapshot=lambda: {"nodes": rows, "wifi_networks": published(rows), "thresholds": LIMITS, "wifi_security": []}))

        def update(entry, options):
            entry.options = options

        async def run(job):
            return job()
        self.hass = SimpleNamespace(config=SimpleNamespace(components=set()), config_entries=SimpleNamespace(async_entries=lambda domain: [self.entry], async_update_entry=MagicMock(side_effect=update)), async_add_executor_job=run)

    async def ask(self, command, **message):
        target = MagicMock()
        await inspect.unwrap(getattr(insight_commands, command))(self.hass, target, {"id": 1, "arranged": True, "modes": True, **message})
        return target

    async def test_advice_is_set_aside_and_taken_back(self):
        token = (await self.ask("wifi_advice")).send_result.call_args.args[1]["advice"][0]["token"]
        answer = (await self.ask("set_aside_wifi_advice", token=token, aside=True)).send_result.call_args.args[1]
        self.assertEqual((answer["advice"][0]["aside"], self.entry.options), (True, {WIFI_ADVICE_ASIDE: [token]}))
        await self.ask("set_aside_wifi_advice", token=token, aside=True)
        self.assertEqual(self.hass.config_entries.async_update_entry.call_count, 1, "the same answer writes nothing")
        answer = (await self.ask("set_aside_wifi_advice", token=token, aside=False)).send_result.call_args.args[1]
        self.assertEqual((answer["advice"][0]["aside"], self.entry.options), (False, {WIFI_ADVICE_ASIDE: []}))

    async def test_advice_nobody_gives_is_refused_and_the_oldest_leaves(self):
        target = await self.ask("set_aside_wifi_advice", token="0" * 16, aside=True)
        self.assertEqual(target.send_error.call_args.args[:2], (1, "not_found"))
        self.hass.config_entries.async_update_entry.assert_not_called()
        kept = [f"{number:016x}" for number in range(MAX_ASIDE)]
        self.entry.options = {WIFI_ADVICE_ASIDE: ["damaged", *kept]}
        token = (await self.ask("wifi_advice")).send_result.call_args.args[1]["advice"][0]["token"]
        await self.ask("set_aside_wifi_advice", token=token, aside=True)
        self.assertEqual(self.entry.options[WIFI_ADVICE_ASIDE], [*kept[1:], token])

    async def test_a_browser_of_an_earlier_version_is_given_the_card_it_knows(self):
        [plan] = (await self.ask("wifi_advice")).send_result.call_args.args[1]["advice"]
        [card] = (await self.ask("wifi_advice", arranged=False, modes=False)).send_result.call_args.args[1]["advice"]
        self.assertEqual((plan["kind"], card["kind"] == "plan", card["token"], card["level"]), ("plan", False, plan["token"], plan["level"]))
        [card] = (await self.ask("set_aside_wifi_advice", token=card["token"], aside=True, arranged=False, modes=False)).send_result.call_args.args[1]["advice"]
        self.assertTrue(card["aside"], "set aside on one page, it is on the other")

    async def test_a_browser_that_knows_no_mode_is_given_the_arrangements_it_has_words_for(self):
        rows = self.entry.runtime_data.get_snapshot()["nodes"]
        for mode, former in ((COMPATIBILITY, "wide"), (PERFORMANCE, "overlap")):
            await self.ask("set_wifi_mode", band_ghz=2.4, mode=mode)
            [plan] = (await self.ask("wifi_advice", modes=False)).send_result.call_args.args[1]["advice"]
            self.assertEqual((plan["kind"], plan["why"]), ("plan", former))
        rows[:] = [gateway((6, 5, 160, "Demo-6"), (5, 100, 160, "Demo"))]
        for band in (5, 6):
            await self.ask("set_wifi_mode", band_ghz=band, mode=COMPATIBILITY)
        self.assertEqual([item["kind"] for item in (await self.ask("wifi_advice")).send_result.call_args.args[1]["advice"]], ["plan", "unseen"])
        self.assertEqual((await self.ask("wifi_advice", modes=False)).send_result.call_args.args[1]["advice"], [])

    async def test_a_browser_that_knows_no_mode_is_still_told_the_networks_that_share_a_place(self):
        """The band says it now; such a page reads it in the advice, as 2026.12.4.10 gave it."""
        rows = self.entry.runtime_data.get_snapshot()["nodes"]
        rows[:] = [gateway((5, 100, 160, "Demo", {"utilization": 27, "stations": 1})), access_point("hall", (5, 100, 160, "Hall", {"utilization": 18, "stations": 1})),
                   access_point("attic", (5, 36, 160, "Attic"))]
        answer = (await self.ask("wifi_advice")).send_result.call_args.args[1]
        self.assertEqual((answer["advice"], names(answer["bands"][0]["shared"]["radios"])), ([], ["router", "hall"]))
        former = (await self.ask("wifi_advice", modes=False)).send_result.call_args.args[1]
        [card] = former["advice"]
        self.assertEqual((card["kind"], card["why"], card["level"], card["utilization"], names(card["radios"]), any("to" in place for place in card["places"])),
                         ("plan", "shared", "info", [18, 27], ["router", "hall"], False))
        [older] = (await self.ask("wifi_advice", arranged=False, modes=False)).send_result.call_args.args[1]["advice"]
        self.assertEqual((older["kind"], names(older["radios"])), ("shared", ["router", "hall"]))
        [aside] = (await self.ask("set_aside_wifi_advice", token=card["token"], aside=True, modes=False)).send_result.call_args.args[1]["advice"]
        self.assertTrue(aside["aside"])
        # With an arrangement to tell it, that band has one card, and two networks of 2.4 GHz well placed are told as fine.
        rows[:] = [gateway((5, 100, 160, "Demo", {"utilization": 90, "stations": 1}), (2.4, 1, 20, "Demo")),
                   access_point("hall", (5, 100, 160, "Hall", {"utilization": 90, "stations": 1}), (2.4, 6, 20, "Hall"))]
        former = (await self.ask("wifi_advice", modes=False)).send_result.call_args.args[1]
        self.assertEqual(([item["kind"] for item in former["advice"] if item["band_ghz"] == 5].count("plan"), former["fine"]["spread"]), (1, True))
        self.assertTrue(any("to" in place for item in former["advice"] if item["kind"] == "plan" for place in item["places"]))

    async def test_a_band_is_given_a_mode_and_only_what_differs_is_kept(self):
        said = (await self.ask("wifi_advice")).send_result.call_args.args[1]
        self.assertEqual([(band["band_ghz"], band["mode"]) for band in said["bands"]], [(2.4, COMPATIBILITY)])
        self.assertEqual(said["advice"][0]["why"], "wide")
        with self.assertLogs(insight_commands._LOGGER, "INFO") as logs:
            answer = (await self.ask("set_wifi_mode", band_ghz=2.4, mode=PERFORMANCE)).send_result.call_args.args[1]
        self.assertEqual([line.split(":", 2)[2] for line in logs.output], ["Wi-Fi mode changed: band=2.4, mode=performance"])
        self.assertEqual((answer["bands"][0]["mode"], answer["advice"][0]["why"], self.entry.options), (PERFORMANCE, "keep", {WIFI_MODES: {"2.4": PERFORMANCE}}))
        self.assertNotEqual(answer["advice"][0]["token"], said["advice"][0]["token"], "set aside in one mode, it is not in the other")
        await self.ask("set_wifi_mode", band_ghz=2.4, mode=PERFORMANCE)
        self.assertEqual(self.hass.config_entries.async_update_entry.call_count, 1, "the same answer writes nothing")
        await self.ask("set_wifi_mode", band_ghz=6, mode=COMPATIBILITY)
        await self.ask("set_wifi_mode", band_ghz=2.4, mode=COMPATIBILITY)
        self.assertEqual(self.entry.options, {WIFI_MODES: {"6": COMPATIBILITY}})
        await self.ask("set_wifi_mode", band_ghz=6, mode=PERFORMANCE)
        self.assertEqual(self.entry.options, {})

    def test_a_stored_mode_that_cannot_be_one_is_set_aside_alone(self):
        for stored in (None, [], "performance", 3, {"5": ["compatibility"], "2.4": 1, "7": PERFORMANCE, 6: COMPATIBILITY}):
            self.assertEqual(modes_in_force(stored), DEFAULT_MODES)
        self.assertEqual(modes_in_force({"2.4": "fast", "5": COMPATIBILITY}), {**DEFAULT_MODES, "5": COMPATIBILITY})
        self.assertEqual(with_mode({"2.4": "fast", "5": COMPATIBILITY}, 6.0, COMPATIBILITY), {"5": COMPATIBILITY, "6": COMPATIBILITY})

    async def test_the_load_of_the_last_minutes_is_what_the_advice_rests_on(self):
        row = gateway((2.4, 1, 20, "Demo", {"utilization": 95, "stations": 4}))
        self.entry.runtime_data.get_snapshot = lambda: {"nodes": [row], "wifi_networks": published([row]), "thresholds": LIMITS}
        self.entry.runtime_data.radio_loads = SimpleNamespace(averages=lambda now: {row["heard_radios"][0]["bssid"]: 30})
        self.assertEqual((await self.ask("wifi_advice")).send_result.call_args.args[1]["advice"], [])

    async def test_no_log_names_an_equipment_or_a_network(self):
        with self.assertLogs(insight_commands._LOGGER, "DEBUG") as logs:
            await self.ask("wifi_advice")
        self.assertFalse(any(word in line for line in logs.output for word in ("router", "hall", "Demo", "One")), logs.output)


if __name__ == "__main__":
    unittest.main()
