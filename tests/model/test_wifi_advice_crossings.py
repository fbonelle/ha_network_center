"""What the Wi-Fi advice tells is true, whatever is crossed: the band, what it is for, the channels, the widths, the loads, the analysis, Zigbee and Thread.

Nothing here follows how an arrangement is found. Each reason given, each word that goes with it
and what is said to be left are checked again from the channels and the figures alone.
"""

import random
import unittest
from collections import Counter
from itertools import combinations

from custom_components.ha_network_center.model.channel_plan import HomeNetwork, overlap, possible_spans
from custom_components.ha_network_center.model.channel_usage import Usage
from custom_components.ha_network_center.model.wifi_advice_former import told_before, told_without_modes
from custom_components.ha_network_center.model.wifi_modes import MODES

from .test_wifi_advice import COMPATIBLE, access_point, read

CHANNELS = {2.4: range(1, 14), 5: (*range(36, 65, 4), *range(100, 145, 4), *range(149, 166, 4)), 6: range(1, 94, 4)}
STANDS = {2.4: [(channel, width) for channel in (1, 3, 6, 9, 11, 13) for width in (20, 40)],
          5: [(channel, width) for channel in (36, 48, 52, 100, 116, 132, 149) for width in (20, 80, 160)],
          6: [(channel, width) for channel in (1, 37, 69) for width in (80, 160, 320)]}
# What an analysis found: channels as (time taken, part of the home, networks of others), and what every other channel reads.
ANALYSES = {2.4: [None, ((3, 0, 0), {}), ((3, 0, 0), {4: (50, 0, 3), 5: (45, 0, 1)}), ((70, 5, 2), {}), ((3, 0, 0), {1: (90, 80, 0), 6: (60, 5, 4)})],
            5: [None, ((3, 0, 0), {}), ((3, 0, 0), {52: (40, 0, 2), 56: (40, 0, 0)}), ((60, 2, 1), {}), ((3, 0, 0), dict.fromkeys((36, 40, 44, 48), (70, 0, 3))), ((3, 0, 0), {100: (60, 55, 0)})],
            6: [None, ((3, 0, 0), {}), ((50, 0, 2), {})]}


class Band:
    """One band of an answer: its networks where they stand and where they would, and what was heard on its channels."""

    def __init__(self, answer, usage, row):
        self.band, self.mode, self.row, self.usage = row["band_ghz"], row["mode"], row, usage
        self.plans = [item for item in answer["advice"] if item["kind"] == "plan" and item["band_ghz"] == self.band]
        self.plan = self.plans[0] if self.plans else None
        self.places = self.plan["places"] if self.plan else self.heard(answer)
        self.now = [place["from"] for place in self.places]
        self.then = [place.get("to") or place["from"] for place in self.places]
        self.before, self.after = self.met(self.now), self.met(self.then)

    def heard(self, answer):
        """The networks of a band nothing is proposed for, one per channel each uses."""
        found = {}
        for radio in answer["radios"]:
            if radio["band_ghz"] == self.band:
                stand = found.setdefault((radio["network"], radio["channel"]), {"channel": radio["channel"], "width": 0})
                stand["width"] = max(stand["width"], radio["width"])
        return [{"from": stand} for stand in found.values()]

    def rooms(self, stand):
        return possible_spans(self.band, stand["channel"], stand["width"])

    def met(self, stands):
        """The networks that share some frequencies whatever the side a wide one takes, and whether on two channels."""
        return {pair: stands[pair[0]]["channel"] != stands[pair[1]]["channel"] for pair in combinations(range(len(stands)), 2)
                if all(overlap(mine, theirs) for mine in self.rooms(stands[pair[0]]) for theirs in self.rooms(stands[pair[1]]))}

    def channels(self, stand):
        base = {2.4: 2407, 5: 5000, 6: 5950}[self.band]
        return [stand["channel"]] if self.band == 2.4 else [step for low, high in self.rooms(stand) for step in range((low + 10 - base) // 5, (high - 10 - base) // 5 + 1, 4)]

    def others(self, channel):
        heard = self.usage.get((self.band, channel))
        return max(0, heard.busy - heard.own) if heard else 0

    def second_half(self, stand):
        """What the others take on the second half of a 40 MHz channel, on the side where they take the least."""
        sides = [4 if high > 2417 + 5 * stand["channel"] else -4 for low, high in self.rooms(stand) if high - low > 20]
        return min((max(self.others(stand["channel"] + side + step) for step in range(-3, 4)) for side in sides), default=0)

    def covered(self, stands, channel):
        """Whether the Wi-Fi certainly stands over a Zigbee or Thread channel, and whether it may."""
        span = HomeNetwork("", channel).span
        return (any(all(overlap(room, span) for room in self.rooms(stand)) for stand in stands), any(overlap(room, span) for stand in stands for room in self.rooms(stand)))


class CrossingTests(unittest.TestCase):
    """Every sentence rests on a fact."""

    def networks(self, chance, bands, size):
        rows = []
        for index in range(size):
            radios = [(band, *chance.choice(STANDS[band]), chance.choice(("Mesh", f"S{index}")), {"stations": chance.randint(0, 9), "standard": chance.choice(("wifi5", "wifi6", "wifi7")),
                       **({"utilization": chance.randint(0, 99)} if chance.random() < .7 else {})}) for band in bands if index == 0 or chance.random() < .8]
            row = access_point(f"n{index}", *radios, parent="n0" if index else None, kind="access_point" if index else "router")
            if purpose := chance.choice((None, None, None, "main", "iot", "guest")):
                for radio in row["wifi_radios"]:
                    radio["networks"][0]["purpose"] = purpose
            rows.append(row)
        # Some of them settled by the administrator, with a goal: it only changes what is offered to them.
        rows[0]["wifi_networks"] = [{"ssid": name, "purpose": chance.choice(("main", "secondary", "iot", "guest")), **({"goal": goal} if goal else {})}
                                    for name in ("Mesh", *(f"S{index}" for index in range(size))) if chance.random() < .4
                                    for goal in [chance.choice((None, "stability", "mobility", "throughput", "compatibility"))]]
        return rows

    def usage(self, chance, bands):
        found = {}
        for band in bands:
            if analysis := chance.choice(ANALYSES[band]):
                usual, more = analysis
                found |= {(band, channel): Usage(*more.get(channel, usual), more.get(channel, usual)[0] + 4) for channel in CHANNELS[band]}
        # A card may not listen everywhere: some channels are left without a figure.
        return found if chance.random() < .7 else {key: heard for key, heard in found.items() if chance.random() < .6}

    def test_what_is_told_is_true_whatever_is_crossed(self):
        chance, reasons = random.Random(31122026), Counter()
        for case in range(2000):
            bands = ((2.4,), (5,), (6,), (2.4, 5, 6))[case % 4]
            usage = self.usage(chance, bands)
            modes = {band: chance.choice(MODES) for band in COMPATIBLE}
            answer = read(*self.networks(chance, bands, chance.randint(1, 4 if case % 4 < 3 else 8)), usage=usage, modes=modes,
                          home=[(f"H{channel}", channel) for channel in chance.sample(range(11, 27), chance.randint(0, 3))])
            for row in answer["bands"]:
                band = Band(answer, usage, row)
                with self.subTest(case=case, band=band.band, mode=band.mode, told=band.plan and band.plan["why"]):
                    self.assertLessEqual(len(band.plans), 1, "one arrangement for a band")
                    self.what_is_left(band)
                    if band.plan:
                        reasons[band.mode, band.plan["why"]] += 1
                        self.what_changes(band)
                        self.what_the_mode_promises(band)
                        self.the_reason(band)
                        self.zigbee_and_thread(band)
            former = told_without_modes(answer)
            self.assertEqual(len(told_before(former)["advice"]), len(former["advice"]), f"case {case}: a page of 2026.12.3.17 has a card for each")
        # Every reason was met, for each of the modes that can give it: none of them goes unchecked.
        self.assertEqual(set(reasons), {("performance", why) for why in ("keep", "wide", "overlap", "crowded", "near", "load", "shared", "room")}
                         | {("compatibility", why) for why in ("wide", "overlap", "crowded", "near", "load", "shared", "narrow", "radar", "seen")})

    def test_no_zigbee_or_thread_network_is_ever_sent_onto_another_one(self):
        chance, met = random.Random(2012027), Counter()
        for case in range(1500):
            mode = chance.choice(MODES)
            # Up to sixteen networks, some on one channel; the last two may be run by one radio.
            places = [chance.choice(range(11, 27)) for _ in range(chance.randint(1, 16))]
            shared = chance.random() < .4 and len(places) > 2
            if shared:
                places[-1] = places[-2]
            home = [(f"H{index}", channel, chance.random() < .5, shared and index >= len(places) - 2,
                     frozenset(chance.sample(range(11, 27), chance.choice((16, chance.randint(1, 16))))) if chance.random() < .3 else None) for index, channel in enumerate(places)]
            answer = read(*self.networks(chance, (2.4,), chance.randint(1, 4)), usage=self.usage(chance, (2.4,)), modes=dict.fromkeys(COMPATIBLE, mode), home=home)
            [row] = answer["bands"]
            band, known = Band(answer, {}, row), {item[0]: item for item in home}
            told = {item["name"]: item for item in (band.plan or {}).get("home", ())}
            final = {name: told.get(name, {}).get("to", item[1]) for name, item in known.items()}
            with self.subTest(case=case, mode=mode, home=home):
                for name, item in told.items():
                    if "to" not in item:
                        continue
                    met["moved"] += 1
                    self.assertEqual(mode, "performance", "nobody moves where every device has to stay connected")
                    others = [other for other, channel in final.items() if other != name and channel == item["to"]]
                    self.assertTrue(not others or (known[name][3] and all(known[other][3] for other in others)), "only the other network of its radio stands there")
                    self.assertFalse(band.covered(band.then, item["to"])[1], "out of the Wi-Fi wherever it stands")
                    self.assertTrue(item["to"] != 26 and (known[name][4] is None or item["to"] in known[name][4]))
                if shared:
                    self.assertEqual(len({final[item[0]] for item in home[-2:]}), 1, "one radio is on one channel")
                for item in row.get("under", ()):
                    if not item.get("none"):
                        self.assertEqual(mode, "compatibility")
                        continue
                    met["stuck"] += 1
                    partners = [other for other in home if other[3]] if known[item["name"]][3] else [known[item["name"]]]
                    left = [channel for channel in range(11, 26) if not band.covered(band.then, channel)[1] and channel not in {at for other, at in final.items() if known[other] not in partners}
                            and all(other[4] is None or channel in other[4] for other in partners)]
                    self.assertEqual(left, [], "a channel was left for it")
                    if "check" in item:
                        met["check"] += 1
                        self.assertTrue(known[item["name"]][2] and 26 in known[item["name"]][4] and 26 not in final.values())
        self.assertGreater(min(met[name] for name in ("moved", "stuck", "check")), 5, met)

    def what_changes(self, band):
        plan = band.plan
        self.assertTrue(any("to" in place for place in band.places) or any("to" in home for home in plan.get("home", ())), "an arrangement changes something")
        self.assertFalse([place for place in band.places if place.get("to") == place["from"]])
        self.assertEqual(sum("main" in place for place in band.places), 1)
        if plan.get("each"):
            self.assertFalse(band.after, "each has its own place")
            self.assertGreater(len(band.places), 1)
        if plan.get("apart"):
            self.assertTrue(band.before and not band.after)
        self.assertEqual("wider" in plan, any(then["width"] > now["width"] for now, then in zip(band.now, band.then, strict=True)))
        narrower = {then["width"] for now, then in zip(band.now, band.then, strict=True) if then["width"] < now["width"]}
        self.assertEqual(plan.get("width"), narrower.pop() if len(narrower) == 1 else None, "one width is told when they share it")

    def what_the_mode_promises(self, band):
        main = next(place for place in band.places if "main" in place)
        seen = set(band.channels(main.get("to") or main["from"])) <= {36, 40, 44, 48} and band.band == 5
        if band.mode == "compatibility":
            self.assertNotIn("wider", band.plan)
            limit = {2.4: 20, 5: 80}.get(band.band, 320)
            self.assertLessEqual(max(stand["width"] for stand in band.then), limit)
            self.assertFalse([home for home in band.plan.get("home", ()) if "to" in home], "Zigbee and Thread stay where they are")
        if "no_radar" in band.plan:
            self.assertTrue(seen and "to" not in main, "the main network stands well")
        if "off_radar" in band.plan:
            self.assertTrue(seen and "to" in main, "the main network goes where no radar stops it")
        if "less_seen" in band.plan:
            self.assertTrue(seen and band.plan["less_seen"] == main["from"]["channel"] > 144, "the main network goes where every device sees it")
        if band.mode == "compatibility" and band.band == 5:
            self.assertEqual(seen, "radar" not in band.row and "less_seen" not in band.row, "a main network some devices do not see is never left unsaid")

    def the_reason(self, band):
        plan, why = band.plan, band.plan["why"]
        moving = [(place["from"], place["to"], index) for index, place in enumerate(band.places) if "to" in place]
        parted = {pair: astride for pair, astride in band.before.items() if pair not in band.after or (band.band == 2.4 and astride and not band.after[pair])}
        main = next(index for index, place in enumerate(band.places) if "main" in place)
        quieter = max((max(map(band.others, band.channels(now))) - max(map(band.others, band.channels(then))) for now, then, _ in moving), default=0)
        checks = {
            "overlap": lambda: any(parted.values()), "crowded": lambda: not all(parted.values()), "shared": lambda: bool(parted),
            "load": lambda: quieter >= 20, "narrow": lambda: plan["width"] == 80 and band.mode == "compatibility",
            "radar": lambda: "off_radar" in plan, "seen": lambda: "less_seen" in plan,
            "near": lambda: any(home.get("covered") and home.get("state") != "under" for home in plan["home"]) or not moving,
            "keep": lambda: (band.now[main]["width"], band.then[main]["width"]) == (40, 40) and not any(astride and main in pair for pair, astride in band.after.items()),
            "wide": lambda: plan["width"] == 20 and (band.mode == "compatibility" or any(
                then["width"] < now["width"] and (max(band.others(now["channel"]), band.second_half(now)) >= 15 or any(index in pair for pair in band.before)) for now, then, index in moving)),
            "room": lambda: all(band.usage[band.band, channel].busy < 15 for now, then, _ in moving if then["width"] > now["width"] for channel in set(band.channels(then)) - set(band.channels(now)))}
        self.assertTrue(checks[why](), plan)
        if why in ("room", "radar", "seen"):
            self.assertEqual(plan["level"], "info", "nothing presses")

    def zigbee_and_thread(self, band):
        for home in band.plan.get("home", ()):
            (now, _), (certain, possible) = band.covered(band.now, home["channel"]), band.covered(band.then, home["channel"])
            self.assertEqual("covered" in home, now)
            if "to" in home:
                self.assertTrue(certain and not band.covered(band.then, home["to"])[1], "asked to move only when it stays covered, and out of the Wi-Fi")
            else:
                self.assertEqual(home.get("state") == "under", certain)
                self.assertEqual("state" in home, certain or not possible, "nothing is said while a second half may stand there")

    def what_is_left(self, band):
        self.assertEqual("shared" in band.row, bool(band.after))
        self.assertEqual("wide" in band.row, band.band == 2.4 and any(stand["width"] == 40 for stand in band.then))
        self.assertTrue("reach" not in band.row or "wide" in band.row)
        elsewhere = [bool(set(band.channels(stand)) - {36, 40, 44, 48}) for stand in band.then]
        self.assertTrue(band.row.keys().isdisjoint(("radar", "less_seen")) or (band.mode == "compatibility" and band.band == 5 and any(elsewhere)))
        if band.mode == "compatibility" and band.band == 5 and all(elsewhere):
            self.assertTrue("radar" in band.row or band.row["less_seen"] > 144, "whichever the main network is, some devices do not see it")
        for home in band.row.get("under", ()):
            self.assertTrue(band.covered(band.then, home["channel"])[0])

