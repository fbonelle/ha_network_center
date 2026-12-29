"""Journal day assembly: one line per fact, from synthetic recorded history."""

import unittest
from zoneinfo import ZoneInfo

from custom_components.ha_network_center.history.journal_day import ROAMING_LINES, DayInputs, assemble_day, day_bounds, gather_roaming

START, END = 1_000_000.0, 1_086_400.0
NAS, SWITCH, CAMERA, SCREEN, PLUG = "nas", "switch", "camera", "screen", "plug"
NAMES = {NAS: "NAS", SWITCH: "Switch", CAMERA: "Camera", SCREEN: "Wall screen", PLUG: "Plug"}


def day(**values):
    base = {"start": START, "end": END, "names": NAMES, "supervised": frozenset(NAMES), "intermittent": frozenset({SCREEN}),
            "status": {}}
    return assemble_day(DayInputs(**{**base, **values}))


def kinds(result):
    return [(item["kind"], item["node_id"]) for item in result["entries"]]


class GapTests(unittest.TestCase):
    def test_starts_are_gaps_and_one_system_line(self):
        # Two starts: each passes through unknown and comes back to the same state.
        status = {NAS: [(START - 50, "online"), (START + 100, "unknown"), (START + 105, "online"),
                        (START + 900, "unknown"), (START + 1020, "online")]}
        events = [(START + 100, "unknown", {}), (START + 900, "unknown", {})]
        result = day(status=status, events=events, wan=[(START - 10, "online")])
        self.assertEqual(kinds(result), [("ha_started", None)])
        self.assertEqual(result["entries"][0]["detail"]["count"], 2)
        self.assertEqual(result["quiet"], {"online_all_day": 1, "asleep": 0, "supervised": 5, "internet": "available"},
                         "a day without anything else says what stayed fine")

    def test_departure_and_return_make_one_line_with_its_duration(self):
        status = {NAS: [(START - 50, "online"), (START + 100, "offline"), (START + 400, "unknown"), (START + 700, "online")]}
        result = day(status=status)
        self.assertEqual(kinds(result), [("offline", NAS)])
        self.assertEqual(result["entries"][0]["detail"], {"until": START + 700, "duration": 600})
        self.assertIsNone(result["quiet"])


class FaultTests(unittest.TestCase):
    def test_a_fault_owns_its_transitions_and_the_ones_below_it(self):
        status = {SWITCH: [(START - 5, "online"), (START + 1000, "offline"), (START + 4000, "online")],
                  CAMERA: [(START - 5, "online"), (START + 1010, "unreachable"), (START + 4005, "online")]}
        incident = {"cause": SWITCH, "affected": [CAMERA], "opened_at": START + 1100, "resolved_at": START + 4000,
                    "severity": "normal", "resolution": "reachable"}
        events = [(START + 2000, "2026-01-01T00:00:00", {"event_type": "absence_alert", "node_id": SWITCH, "change_id": "a1",
                                                         "equipment_key": SWITCH, "equipment_name": "Switch"})]
        result = day(status=status, incidents=[incident], events=events)
        self.assertEqual(kinds(result), [("fault", SWITCH)])
        detail = result["entries"][0]["detail"]
        self.assertEqual((detail["duration"], detail["affected"], detail["absence_alert"]), (2900, ["Camera"], START + 2000))

    def test_an_absence_alert_is_the_note_of_the_fault_of_its_moment(self):
        def fault(opened, resolved):
            return {"cause": SWITCH, "affected": [], "opened_at": opened, "resolved_at": resolved, "severity": "normal", "resolution": "reachable"}

        def alert(at, change):
            return (at, f"2026-01-01T00:00:00 {change}", {"event_type": "absence_alert", "node_id": SWITCH, "change_id": change,
                                                "equipment_key": SWITCH, "equipment_name": "Switch", "occurred_at": at})

        incidents = [fault(START + 1000, START + 2000), fault(START + 30000, START + 40000), fault(START - 5000, START + 500)]
        # The second fault of the day is told its own alert, not the first one's; one sent during the grace
        # of a failure belongs to the fault that opens just after; one of a fault that began before the day too.
        result = day(incidents=incidents, events=[alert(START + 31000, "a"), alert(START + 940, "b"), alert(START + 100, "c")])
        noted = {(item["kind"], item["at"]): item["detail"].get("absence_alert") for item in result["entries"]}
        self.assertEqual(noted, {("fault", START + 30000): START + 31000, ("fault", START + 1000): START + 940,
                                 ("fault_resolved", START + 500): START + 100})
        # An alert far from any fault of its equipment stays a line of its own, and so does one of another equipment.
        result = day(incidents=incidents[:1], events=[alert(START + 20000, "d")])
        self.assertEqual(kinds(result), [("absence_alert", SWITCH), ("fault", SWITCH)])
        self.assertNotIn("absence_alert", result["entries"][1]["detail"])

    def test_a_degraded_access_and_an_outage_never_count_the_same_minutes(self):
        wan = [(START - 1, "online"), (START + 100, "degraded"), (START + 400, "offline"), (START + 1000, "degraded"), (START + 1300, "online"),
               (START + 5000, "offline")]
        lines = sorted(day(wan=wan)["entries"], key=lambda item: item["at"])
        self.assertEqual([(item["kind"], item["at"] - START, item["detail"].get("duration")) for item in lines],
                         [("internet_degraded", 100, 300), ("internet_down", 400, 600), ("internet_degraded", 1000, 300),
                          ("internet_down", 5000, None)])
        self.assertEqual(sum(item["detail"].get("duration") or 0 for item in lines), 1200, "the minutes of the three first lines, once each")

    def test_faults_and_maintenance_open_at_midnight_are_the_context(self):
        incident = {"cause": NAS, "affected": [], "opened_at": START - 7200, "resolved_at": None, "severity": "critical"}
        result = day(incidents=[incident], maintenance={"network": [(START - 60, "on")]}, switched_off={PLUG: START - 3600})
        self.assertEqual([(item["kind"], item["node_id"]) for item in result["context"]],
                         [("fault", NAS), ("maintenance", None), ("switched_off", PLUG)])

    def test_a_fault_resolved_during_the_day_says_since_when(self):
        incident = {"cause": NAS, "affected": [], "opened_at": START - 7200, "resolved_at": START + 600, "severity": "normal"}
        result = day(incidents=[incident])
        self.assertEqual(kinds(result), [("fault_resolved", NAS)])
        self.assertEqual(result["entries"][0]["detail"]["duration"], 7800)


class RoutineTests(unittest.TestCase):
    def test_sleeps_of_intermittent_equipment_and_flapping_are_grouped(self):
        sleeps = [(START + 100 * index, "sleeping" if index % 2 else "online") for index in range(1, 9)]
        flaps = [(START + 50 * index, "offline" if index % 2 else "online") for index in range(1, 9)]
        result = day(status={SCREEN: [(START - 1, "online"), *sleeps], PLUG: [(START - 1, "online"), *flaps]})
        lines = {item["kind"]: item for item in result["entries"]}
        self.assertTrue(lines["sleeps"]["routine"] and lines["flapping"]["routine"])
        self.assertEqual((lines["sleeps"]["detail"]["count"], lines["flapping"]["detail"]["count"]), (4, 8))
        self.assertEqual(result["counts"]["routine"], 2)
        self.assertEqual(result["counts"]["availability"], 0, "routine lines are counted apart")


    def test_a_quiet_day_counts_the_equipment_that_slept_apart(self):
        # One slept all day, one slept twice, one was online, one is without news, one changed state again and again.
        status = {NAS: [(START - 5, "online")], CAMERA: [(START - 5, "sleeping")],
                  SCREEN: [(START - 5, "online"), (START + 100, "sleeping"), (START + 200, "online"), (START + 300, "sleeping")],
                  SWITCH: [(START - 5, "unknown")],
                  PLUG: [(START - 5, "sleeping"), *((START + 100 + step * 100, "online" if step % 2 == 0 else "sleeping") for step in range(8))]}
        quiet = day(status=status)["quiet"]
        self.assertEqual((quiet["online_all_day"], quiet["asleep"], quiet["supervised"]), (1, 2, 5))
        self.assertEqual(day(status=status, supervised=frozenset({NAS}))["quiet"]["asleep"], 0, "an observed equipment is not counted")


def moved(stamp, kind, node, **values):
    """One recorded move of a client: another access point, another band."""
    return (stamp, f"at-{stamp}", {"event_type": kind, "equipment_key": node, "equipment_name": NAMES[node], "node_id": node, **values})


class RoamingTests(unittest.TestCase):
    def test_a_client_that_keeps_moving_has_one_line_that_holds_its_moves(self):
        events = [moved(START + 100, "band_changed", CAMERA, before=5, after=6, sources=["demo_router"]),
                  moved(START + 200, "ap_named_changed", CAMERA, before="Hall", after="Attic", sources=["demo_router"]),
                  moved(START + 300, "ip_changed", CAMERA, before="192.0.2.4", after="192.0.2.5"),
                  moved(START + 400, "ap_changed", CAMERA, before="Attic", after="Hall", sources=["wifi_listener"]),
                  moved(START + 250, "band_changed", NAS, before=5, after=6), moved(START + 260, "band_changed", NAS, before=6, after=5)]
        told = day(events=events)
        self.assertEqual((len(told["entries"]), told["counts"]["wifi"]), (6, 6), "each move is told to a browser that does not ask")
        before = [dict(line) for line in told["entries"]]
        found = gather_roaming(told)
        self.assertEqual(kinds(found), [("roams", CAMERA), ("ip_changed", CAMERA), ("band_changed", NAS), ("band_changed", NAS)],
                         "two moves stay two lines, and what is no move stays apart")
        line = found["entries"][0]
        detail = line["detail"]
        self.assertEqual((line["at"], line["name"], line["family"], line["routine"]), (START + 400, "Camera", "wifi", False))
        self.assertEqual((detail["count"], detail["first"], detail["last"], detail["sources"]),
                         (ROAMING_LINES, START + 100, START + 400, ["demo_router", "wifi_listener"]))
        self.assertEqual([item["kind"] for item in detail["changes"]], ["ap_changed", "ap_named_changed", "band_changed"], "the latest first")
        self.assertEqual((found["counts"]["wifi"], found["counts"]["routine"]), (4, 0), "the tiles count the lines in view")
        self.assertEqual((told["entries"], told["counts"]["wifi"]), (before, 6), "the day kept assembled is not changed")
        self.assertEqual(line["id"], gather_roaming(told)["entries"][0]["id"])

    def test_a_day_without_a_client_that_keeps_moving_is_the_same(self):
        told = day(events=[moved(START + 100, "band_changed", CAMERA, before=5, after=6)])
        self.assertEqual(gather_roaming(told), told)


class InformationSourceTests(unittest.TestCase):
    @staticmethod
    def said(stamp, kind, key="source:demo", **facts):
        return (stamp, f"at-{stamp}", {"event_type": kind, "equipment_key": key, "equipment_name": "Demo", "facts": facts})

    def test_a_failure_and_its_end_are_one_line_at_the_moment_it_began(self):
        # Told once it had lasted ten minutes, and over ten seconds later.
        failed = self.said(START + 700, "source_failed", reason="setup", since=START + 100)
        back = self.said(START + 710, "source_recovered", since=START + 100)
        line, = day(events=[failed, back])["entries"]
        self.assertEqual((line["kind"], line["at"], line["detail"]["until"], line["detail"]["duration"]),
                         ("source_failed", START + 100, START + 710, 610))
        self.assertNotIn("since", line["detail"])
        # An earlier version did not record when the failure began: its end says so.
        former, = day(events=[self.said(START + 700, "source_failed", reason="setup"), back])["entries"]
        self.assertEqual((former["at"], former["detail"]["duration"]), (START + 100, 610))

    def test_a_failure_that_lasts_two_failures_and_two_sources_stay_apart(self):
        lasting, = day(events=[self.said(START + 700, "source_failed", reason="setup", since=START + 100)])["entries"]
        self.assertEqual((lasting["at"], lasting["detail"].get("duration")), (START + 100, None))
        again = [self.said(START + 700, "source_failed", since=START + 100), self.said(START + 800, "source_recovered", since=START + 100),
                 self.said(START + 2000, "source_failed", since=START + 1400), self.said(START + 900, "source_failed", "source:other", since=START + 300),
                 self.said(START + 3000, "source_recovered", since=START + 1400)]
        lines = [(item["detail"]["key"], item["at"], item["detail"].get("duration")) for item in day(events=again)["entries"]]
        self.assertEqual(lines, [("source:demo", START + 1400, 1600), ("source:other", START + 300, None), ("source:demo", START + 100, 700)])

    def test_a_failure_over_two_days_keeps_its_place_in_each(self):
        # Begun before midnight and told after it: the day tells it where it was told, and since when it lasts.
        crossed, = day(events=[self.said(START + 300, "source_failed", since=START - 300), self.said(START + 900, "source_recovered", since=START - 300)])["entries"]
        self.assertEqual((crossed["at"], crossed["detail"]["since"], crossed["detail"]["duration"]), (START + 300, START - 300, 1200))
        # Told the day before: its end alone is the line of this day.
        ended, = day(events=[self.said(START + 900, "source_recovered", since=START - 9000)])["entries"]
        self.assertEqual((ended["kind"], ended["at"], ended["detail"]["since"]), ("source_recovered", START + 900, START - 9000))
        # A time that cannot be the beginning of this failure is none.
        for since in (START + 5000, "soon", True, None):
            line, = day(events=[self.said(START + 700, "source_failed", since=since)])["entries"]
            self.assertEqual((line["at"], "since" in line["detail"]), (START + 700, False))


class BurstContextTests(unittest.TestCase):
    def test_a_burst_over_during_the_day_opens_it_with_the_clients_it_held_at_midnight(self):
        burst = {"id": "b", "source": NAS, "started": START - 600, "field": "band", "after": 6, "total": 3,
                 "left": [START - 100, START + 500, START + 600], "ended": START + 600, "remaining": 0}
        held = lambda **values: day(bursts=[{**burst, **values}], now=END + 50)["context"][0]["remaining"]  # noqa: E731
        self.assertEqual(held(), 2, "one had left before midnight, two were still there")
        self.assertEqual(held(ended=END + 20, left=[START + 500, END + 10]), 2, "in progress at the end of the day: what it held then")
        still = day(bursts=[{**burst, "ended": None, "left": [START - 100], "remaining": 1}], now=START + 1000)["context"][0]
        self.assertEqual(still["remaining"], 1, "in progress now: what it holds now")


class SourceTests(unittest.TestCase):
    def test_internet_maintenance_and_recorded_changes(self):
        wan = [(START - 1, "online"), (START + 300, "offline"), (START + 900, "online")]
        maintenance = {SWITCH: [(START - 1, "off"), (START + 1000, "on"), (START + 1600, "off")]}
        events = [
            (START + 50, "2026-01-01T00:00:50", {"event_type": "ip_changed", "node_id": NAS, "change_id": "c1", "equipment_key": NAS,
                                                  "equipment_name": "NAS", "before": "192.0.2.2", "after": "192.0.2.3",
                                                  "flags": ["backbone", "alerted"]}),
            (START + 51, "2026-01-01T00:00:50", {"event_type": "ip_changed", "node_id": NAS, "change_id": "c1"}),
        ]
        burst = day(events=[(START + 60, "2026-01-01T00:01:00", {
            "event_type": "clients_reassigned", "node_id": NAS, "change_id": "c2", "equipment_key": NAS, "equipment_name": "NAS",
            "sources": [], "before": None, "after": "NAS", "field": "access_point", "count": 21})])
        line = next(item for item in burst["entries"] if item["kind"] == "clients_reassigned")
        self.assertEqual((line["family"], line["detail"]), ("wifi", {"key": NAS, "after": "NAS", "field": "access_point", "count": 21}),
                         "a router's burst keeps what changed and for how many clients")
        result = day(wan=wan, maintenance=maintenance, events=events)
        # The restored copy of the change at the next start is a start, not a second change.
        self.assertEqual(kinds(result), [("maintenance", SWITCH), ("internet_down", None), ("ha_started", None),
                                         ("ip_changed", NAS)])
        self.assertEqual(result["entries"][0]["detail"]["duration"], 600)
        self.assertEqual(result["entries"][1]["detail"]["duration"], 600)
        self.assertEqual(result["entries"][3]["detail"]["after"], "192.0.2.3")
        self.assertEqual(result["entries"][3]["detail"]["flags"], ["backbone", "alerted"],
                         "a backbone address change keeps its mark and whether its alert was sent")

    def test_a_return_after_a_long_absence_is_a_note_on_its_line(self):
        status = {NAS: [(START - 90_000, "offline"), (START + 500, "online")]}
        events = [(START + 520, "2026-01-01T00:08:40", {"event_type": "returned", "node_id": NAS, "change_id": "r1",
                                                         "equipment_key": NAS, "equipment_name": "NAS", "before": "offline", "after": "online"})]
        result = day(status=status, events=events)
        self.assertEqual(kinds(result), [("online", NAS)])
        self.assertEqual(result["entries"][0]["detail"], {"after": "offline", "long_absence": True})

    def test_lifecycle_states_are_silent_and_a_malformed_change_is_flagged(self):
        valid = {"event_type": "returned", "equipment_key": "demo", "equipment_name": "Demo", "sources": ["ping"]}
        events = [(START + 10, "unknown", {}), (START + 20, "unavailable", {}),
                  (START + 30, "2026-01-01T00:00:30", valid), (START + 31, "2026-01-01T00:00:31", {})]
        result = day(events=events)
        self.assertEqual(kinds(result), [("returned", None), ("ha_started", None)])
        self.assertEqual(result["malformed"], 1)

    def test_one_millisecond_keeps_distinct_subjects_and_one_replayed_change(self):
        first = {"event_type": "ip_changed", "equipment_key": "a", "equipment_name": "A"}
        second = {**first, "equipment_key": "b", "equipment_name": "B"}
        replayed = {**first, "change_id": "unique"}
        events = [(START + 1, "2026-01-01T00:00:01.001", first), (START + 2, "2026-01-01T00:00:02", second),
                  (START + 3, "2026-01-01T00:00:03", replayed), (START + 4, "2026-01-01T00:00:04", replayed)]
        result = day(events=events)
        self.assertEqual([item["detail"]["key"] for item in result["entries"] if item["kind"] == "ip_changed"], ["a", "b", "a"])

    def test_the_recorded_time_is_read_from_its_iso_text(self):
        # The event entity stores occurred_at as ISO text; a number is accepted too, anything else falls back.
        change = {"event_type": "ip_changed", "equipment_key": NAS, "equipment_name": "NAS", "node_id": NAS}
        events = [(START + 50, "a", {**change, "change_id": "1", "occurred_at": "1970-01-12T13:46:50+00:00"}),
                  (START + 60, "b", {**change, "change_id": "2", "occurred_at": START + 30}),
                  (START + 70, "c", {**change, "change_id": "3", "occurred_at": "not a time"})]
        self.assertEqual([item["at"] for item in day(events=events)["entries"]], [START + 70, START + 30, START + 10])

    def test_a_radio_that_kept_changing_channel_has_one_line_for_its_day(self):
        moved = {"node_id": SWITCH, "band_ghz": 5.0, "index": 2, "count": 37, "unheld": 35, "first": START + 600, "last": START + 7200,
                 "channels": [100, 116, 132]}
        quiet = {**moved, "node_id": NAS, "count": 9, "unheld": 5}
        gone = {**moved, "node_id": "removed"}
        earlier = {**moved, "node_id": CAMERA, "first": START - 9000, "last": START - 60}
        result = day(radio_moves=[moved, quiet, gone, earlier])
        self.assertEqual(kinds(result), [("radio_channel_unstable", SWITCH)])
        line = result["entries"][0]
        self.assertEqual((line["family"], line["at"], line["name"], line["routine"]), ("wifi", START + 7200, "Switch", False))
        self.assertEqual(line["detail"], {"count": 37, "band_ghz": 5.0, "index": 2, "channels": [100, 116, 132]})
        self.assertEqual(result["counts"]["wifi"], 1)
        # The number from which a radio is unsettled is the threshold of an unstable device.
        self.assertEqual(kinds(day(radio_moves=[moved, quiet], unsettled=5)), [("radio_channel_unstable", SWITCH), ("radio_channel_unstable", NAS)])
        # The same radio asked again has the same line: its identifier does not move with its last change.
        later = day(radio_moves=[{**moved, "count": 40, "unheld": 38, "last": START + 9000}])["entries"][0]
        self.assertEqual(later["id"], line["id"])
        # One equipment's history keeps the line of its own radio, whatever groups its changes of state.
        self.assertEqual(kinds(day(radio_moves=[moved, {**quiet, "unheld": 9}], node=SWITCH, flapping=1_000_000)),
                         [("radio_channel_unstable", SWITCH)])

    def test_one_equipment_keeps_its_own_lines_and_the_network_ones(self):
        status = {NAS: [(START - 1, "online"), (START + 100, "offline")], PLUG: [(START - 1, "online"), (START + 200, "offline")]}
        result = day(status=status, wan=[(START - 1, "online"), (START + 300, "offline")], node=NAS)
        self.assertEqual(kinds(result), [("internet_down", None), ("offline", NAS)])

    def test_day_bounds_follow_daylight_saving(self):
        first, following = day_bounds("2026-03-29", ZoneInfo("Europe/Paris"))
        self.assertEqual(following.timestamp() - first.timestamp(), 23 * 3600)
