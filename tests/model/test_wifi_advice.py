"""What the radios heard and the signals read suggest changing in the Wi-Fi."""

import asyncio
import inspect
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from homeassistant.config_entries import ConfigEntryState

from custom_components.ha_network_center.const import WIFI_ADVICE_ASIDE
from custom_components.ha_network_center.model.channel_plan import HomeNetwork, heard_radios, possible_spans
from custom_components.ha_network_center.model.channel_usage import Usage
from custom_components.ha_network_center.model.impact import ImpactMap
from custom_components.ha_network_center.runtime.radio_loads import RadioLoads
from custom_components.ha_network_center.model.thresholds import DEFAULTS
from custom_components.ha_network_center.model.wifi_advice import MAX_ASIDE, wifi_advice
from custom_components.ha_network_center.model.wifi_modes import COMPATIBILITY, DEFAULT_MODES, PERFORMANCE, WIFI_MODES, modes_in_force, with_mode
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


def read(*rows, aside=(), findings=(), home=(), usage=None, loads=None, modes=None, **limits):
    return wifi_advice(rows, {**LIMITS, **limits}, aside, findings, [HomeNetwork(name, channel) for name, channel in home], usage, loads, modes)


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
        [radio] = heard_radios(ImpactMap.of([gateway(), row], None))
        self.assertEqual((radio.width, radio.utilization, radio.stations, radio.index), (80, 25, 5, 1))
        self.assertEqual(radio.group, ("router", ("Demo", "Demo-IoT")))

    def test_a_bssid_declared_without_a_name_belongs_to_its_equipment(self):
        row = gateway((2.4, 6, 20, "Demo"))
        del row["wifi_radios"][0]["networks"][0]["ssid"]
        self.assertEqual(heard_radios(ImpactMap.of([row], None))[0].group, ("router", ("router",)))

    def test_a_radio_without_an_announced_width_takes_20_mhz(self):
        [radio] = heard_radios(ImpactMap.of([gateway((2.4, 6, None, "Demo"))], None))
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


class WeakTests(unittest.TestCase):
    def test_a_weak_client_of_5_ghz_is_offered_the_2_4_ghz_network_that_has_its_own_name(self):
        rows = [gateway((5, None, None, "Demo"), (2.4, None, None, "Demo-2G")), client("speaker", "router", -91), client("console", "router", -72)]
        [item] = read(*rows)["advice"]
        self.assertEqual((item["kind"], item["level"], item["network"]), ("weak", "act", "Demo-2G"))
        self.assertEqual([(one["node_id"], one["signal_dbm"]) for one in item["clients"]], [("speaker", -91), ("console", -72)])

    def test_one_name_on_both_bands_or_a_guest_network_is_no_choice(self):
        rows = [gateway((5, None, None, "Demo"), (2.4, None, None, "Demo")), client("console", "router", -72)]
        self.assertEqual([(item["level"], "network" in item) for item in read(*rows)["advice"]], [("info", False)])
        rows[0] = gateway((5, None, None, "Demo"), (2.4, None, None, "Demo-Guests"))
        rows[0]["wifi_radios"][1]["networks"][0]["purpose"] = "guest"
        self.assertNotIn("network", read(*rows)["advice"][0])

    def test_an_old_signal_an_absent_client_and_a_fair_one_say_nothing(self):
        stale = client("one", "router", -90)
        stale["link_quality"]["signal_stale"] = True
        answer = read(gateway(), stale, client("two", "router", -90, effective_status="offline"), client("three", "router", -65, "fair"),
                      client("four", "router", -50, "good"))
        self.assertEqual((answer["advice"], answer["fine"]["good"], answer["fine"]["fair"]), ([], 1, 1))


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
        # As 2026.12.4.10 gave them for these very rows.
        former = {"plan": "1056f28b4688e5de", "weak": "2262f453f1a1ac63", "loaded": "c6f8731d0407f68f", "idle": "58df3a4476e9d777"}
        self.assertEqual({item["kind"]: item["token"] for item in read(*rows, home=thread)["advice"]}, former)
        fast = {item["kind"]: item["token"] for item in read(*rows, home=thread, modes=FAST)["advice"]}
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
        self.assertEqual(read(), {"advice": [], "home": [], "radios": [], "bands": [],
                                  "fine": {"good": 0, "fair": 0, "protected": False, "clear": [], "together": []}})


class CommandTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        rows = [gateway((2.4, 1, 40, "Demo")), access_point("hall", (2.4, 6, 20, "One"))]
        self.entry = SimpleNamespace(state=ConfigEntryState.LOADED, options={}, runtime_data=SimpleNamespace(
            home_networks=None, home_networks_lock=asyncio.Lock(), channel_watch=SimpleNamespace(usage=lambda now: {}), radio_loads=RadioLoads(), get_snapshot=lambda: {"nodes": rows, "thresholds": LIMITS, "wifi_security": []}))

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
        self.entry.runtime_data.get_snapshot = lambda: {"nodes": [row], "thresholds": LIMITS}
        self.entry.runtime_data.radio_loads = SimpleNamespace(averages=lambda now: {row["heard_radios"][0]["bssid"]: 30})
        self.assertEqual((await self.ask("wifi_advice")).send_result.call_args.args[1]["advice"], [])

    async def test_no_log_names_an_equipment_or_a_network(self):
        with self.assertLogs(insight_commands._LOGGER, "DEBUG") as logs:
            await self.ask("wifi_advice")
        self.assertFalse(any(word in line for line in logs.output for word in ("router", "hall", "Demo", "One")), logs.output)


if __name__ == "__main__":
    unittest.main()
