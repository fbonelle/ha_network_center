"""The last days of an equipment: what is told of it, what is left out, and how it is read."""

import inspect
import unittest
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from homeassistant.util import dt as dt_util

from custom_components.ha_network_center.history import equipment_life
from custom_components.ha_network_center.history.equipment_life import MOST_LINES, access_points, summarize_life
from custom_components.ha_network_center.history.readings import HistoryUnavailable
from custom_components.ha_network_center.model.models import Node
from custom_components.ha_network_center.model.thresholds import DEFAULTS
from custom_components.ha_network_center.panel import report_commands

DAY = 86400
START = 1_798_000_000
END = START + 10 * DAY
NODE = "00000000-0000-4000-8000-000000000001"


def line(kind, family, at, routine=False, **detail):
    return {"id": f"{kind}{at}", "at": START + at, "family": family, "kind": kind, "node_id": NODE, "name": "Sensor", "detail": detail, "routine": routine}


def moved(at, before, after, kind="ap_changed"):
    return line(kind, "wifi", at, before=before, after=after)


def report(*days, outages=(), first=START):
    """A quality report of whole days, each with what its equipment was: available, down and unknown seconds."""
    buckets = [{"start": first + place * DAY, "end": first + (place + 1) * DAY, "networks": {"device": {"available": up, "down": down, "unknown": lost, "degraded": 0,
                "outages": 1 if down else 0}}} for place, (up, down, lost) in enumerate(days)]
    return {"buckets": buckets, "device": {**{key: sum(day[place] for day in days) for place, key in enumerate(("available", "down", "unknown"))}, "outages": list(outages)}}


def life(*lines, presence="told", quality=None, online=((START, END),), current=None, signal=()):
    return summarize_life(START, END, sorted(lines, key=lambda item: -item["at"]), presence, quality, online, current, signal, DEFAULTS)


def shares(found):
    return [(item["name"], round(item["share"], 2)) for item in found["shares"]]


class AccessPointTests(unittest.TestCase):
    def test_the_time_is_shared_between_the_moves(self):
        lines = [moved(9 * DAY, "Hall", "Cellar"), moved(2 * DAY, "Cellar", "Hall")]
        found = access_points(lines, [(START, END)], None, START, END)
        self.assertEqual((found["moves"], shares(found)), (2, [("Hall", .7), ("Cellar", .3)]))

    def test_only_the_time_online_counts(self):
        found = access_points([moved(5 * DAY, "Cellar", "Hall")], [(START, START + DAY), (START + 5 * DAY, START + 8 * DAY)], None, START, END)
        self.assertEqual(shares(found), [("Hall", .75), ("Cellar", .25)])

    def test_a_status_other_than_online_ends_the_time_online(self):
        spans = equipment_life._online([(-5, "offline", {}), (10, "online", {}), (20, "online", {}), (30, "offline", {}), (40, "unknown", {}),
                                        (60, "online", {}), (120, "offline", {})], 0, 100)
        self.assertEqual(spans, [(10, 30), (60, 100)])
        self.assertEqual(equipment_life._online([(-5, "online", {})], 0, 100), [(0, 100)], "online since before the period")
        self.assertEqual(equipment_life._online([], 0, 100), [])

    def test_moves_that_do_not_follow_each_other_leave_the_time_between_them_out(self):
        found = access_points([moved(2 * DAY, "Cellar", "Hall"), moved(6 * DAY, "Attic", "Cellar", "ap_named_changed")], [(START, END)], None, START, END)
        self.assertEqual(shares(found), [("Cellar", 1.0)], "whether it was on Hall or on Attic between the two is not known")

    def test_without_a_move_it_stayed_where_a_source_places_it_now(self):
        self.assertEqual(access_points([], [(START, END)], "Hall", START, END), {"moves": 0, "shares": [{"name": "Hall", "share": 1.0}]})
        self.assertIsNone(access_points([], [(START, END)], None, START, END), "an equipment no source places has none")
        self.assertEqual(access_points([], [], "Hall", START, END), {"moves": 0, "shares": []}, "never online, nothing is shared")

    def test_a_move_the_listeners_prove_wrong_is_none(self):
        """The Journal goes on telling what the router says: the time since then is the one of the access point heard."""
        whole = [(START, END)]
        for name, lines, current, moves, places in (
                ("it never left", [moved(6 * DAY, "Hall", "Router")], "Hall", 0, {"Hall": 1.0}),
                ("it moved elsewhere", [moved(5 * DAY, "Hall", "Router")], "Cellar", 1, {"Hall": 0.5, "Cellar": 0.5}),
                ("after a real move", [moved(2 * DAY, "Cellar", "Hall"), moved(5 * DAY, "Hall", "Router")], "Hall", 1, {"Hall": 0.8, "Cellar": 0.2}),
                ("nobody hears it", [moved(5 * DAY, "Hall", "Router")], None, 1, {"Hall": 1.0}),
                ("the last move is another one", [moved(5 * DAY, "Router", "Hall")], "Cellar", 1, {"Router": 0.5, "Hall": 0.5})):
            with self.subTest(name):
                found = access_points(lines, whole, current, START, END, "Router")
                self.assertEqual(found["moves"], moves)
                self.assertEqual({item["name"]: round(item["share"], 3) for item in found["shares"]}, places)
        names = {"hall": "Hall", "router": "Router"}
        for row, name in (({"observed_wifi_parent_id": "router"}, "Router"), ({"named_wifi_parent_id": "router", "estimated_wifi_parent_id": "hall"}, "Hall"),
                          ({"estimated_wifi_parent_id": "hall"}, None), ({"observed_wifi_parent_id": "hall", "link": "wired"}, None)):
            with self.subTest(row=row):
                self.assertEqual(equipment_life._serving(row, names), name)
        self.assertEqual(shares(access_points([moved(DAY, None, 5)], [(START, END)], None, START, END)), [], "a name that is no text names nothing")


class SummaryTests(unittest.TestCase):
    def test_the_days_and_the_outages_of_a_supervised_equipment(self):
        found = life(quality=report((DAY, 0, 0), (DAY - 900, 300, 600), outages=[(1, 2)]))["availability"]
        self.assertEqual({key: found[key] for key in ("available", "down", "unknown", "outages")}, {"available": 2 * DAY - 900, "down": 300, "unknown": 600, "outages": 1})
        self.assertEqual([(day["at"], day["down"], day["outages"]) for day in found["days"]], [(START, 0, 0), (START + DAY, 300, 1)])

    def test_what_home_assistant_no_longer_keeps_is_no_day_without_a_measurement(self):
        quality = report((0, 0, DAY), (DAY / 2, 0, DAY / 2), (DAY, 0, 0), first=START - DAY - DAY / 2)
        found = life(quality=quality)["availability"]
        self.assertEqual([(day["at"], day["unknown"]) for day in found["days"]], [(START - DAY / 2, 0), (START + DAY / 2, 0)])
        self.assertEqual(found["unknown"], 0)

    def test_a_personal_device_tells_its_wifi_without_a_day_nor_an_hour(self):
        lines = [moved(DAY, "Hall", "Cellar"), line("offline", "availability", DAY + 5, duration=60), line("fault", "faults", DAY + 6), line("band_changed", "wifi", DAY + 7),
                 line("device_discovered", "discovery", 1), line("equipment_moved", "interventions", 2), line("ip_changed", "wifi", 3),
                 line("switched_off_ended", "interventions", 4), line("setting_applied", "interventions", 5)]
        found = life(*lines, presence="personal", quality=report((DAY, 0, 0)), signal=[(START, -64.0, -71.0), (START + DAY, -66.0, -80.0)])
        self.assertNotIn("availability", found)
        self.assertEqual([item["kind"] for item in found["lines"]], ["equipment_moved"], "an address, a discovery or an answer says when it was there")
        self.assertEqual((found["access_points"]["moves"], shares(found["access_points"])), (1, [("Cellar", .9), ("Hall", .1)]))
        self.assertEqual({key: found["signal"][key] for key in ("mean", "low", "level", "days")}, {"mean": -65, "low": -80, "level": "fair", "days": []})

    def test_the_radios_of_an_observed_access_point_are_told(self):
        """What its radios were heard doing says nothing of anybody: the Journal of the day and this tab agree."""
        radios = [line(kind, "wifi", place) for place, kind in enumerate(("radio_channel_changed", "radio_channel_unstable", "network_security_changed"))]
        others = [line("ip_changed", "wifi", 5), line("offline", "availability", 6), line("identity_updated", "wifi", 7)]
        self.assertEqual({item["kind"] for item in life(*radios, *others, presence="observed")["lines"]}, {item["kind"] for item in radios})
        self.assertEqual(life(*radios, *others, presence="personal")["lines"], [], "a phone that shares its connection still follows somebody")

    def test_the_signal_of_each_day_has_its_level(self):
        found = life(signal=[(START, -55.4, -60.2), (START + DAY, -75.0, -90.0)])["signal"]
        self.assertEqual([(day["mean"], day["low"], day["level"]) for day in found["days"]], [(-55, -60, "good"), (-75, -90, "weak")])
        self.assertEqual((found["good"], found["fair"]), (-60, -70))

    def test_the_lines_leave_out_the_routine_the_network_and_the_roaming(self):
        few = life(moved(1, "A", "B"), line("sleeps", "availability", 2, routine=True), line("internet_down", "internet", 3), line("ha_started", "system", 4),
                   line("offline", "availability", 5))
        self.assertEqual([item["kind"] for item in few["lines"]], ["offline", "ap_changed"])
        many = life(*(moved(place, "A", "B") for place in range(6)), line("band_changed", "wifi", 9), line("offline", "availability", 10))
        self.assertEqual([item["kind"] for item in many["lines"]], ["offline"], "a device that roams is counted, not listed")
        crowd = life(*(line("offline", "availability", place) for place in range(MOST_LINES + 3)))
        self.assertEqual((len(crowd["lines"]), crowd["more"], crowd["lines"][0]["at"]), (MOST_LINES, 3, START + MOST_LINES + 2))


class PresenceTests(unittest.TestCase):
    def presence(self, trackers=(), people=(), states=None, siblings=(), registry=None, **fields):
        node = Node(UUID(NODE), "Sensor", **fields)
        states = states or {}
        hass = SimpleNamespace(states=SimpleNamespace(get=states.get, async_all=lambda domain: [SimpleNamespace(attributes=item) for item in people]))
        entities = SimpleNamespace(async_get=(registry or {}).get)
        with patch.object(equipment_life.er, "async_get", return_value=entities), patch.object(equipment_life.er, "async_entries_for_device", return_value=siblings):
            return equipment_life._presence(hass, node, trackers)

    def test_the_hours_of_a_device_that_follows_somebody_are_never_told(self):
        followed = [{"device_trackers": ["device_tracker.phone"]}, {}]
        self.assertEqual(self.presence(["device_tracker.phone"], followed), "personal")
        self.assertEqual(self.presence(router_tracker="device_tracker.phone", people=followed), "personal")
        sibling = SimpleNamespace(entity_id="device_tracker.phone", domain="device_tracker")
        self.assertEqual(self.presence(device_id="phone", siblings=[sibling], people=followed), "personal", "another tracker of its device follows somebody")
        gps = {"device_tracker.car": SimpleNamespace(attributes={"source_type": "gps"})}
        self.assertEqual(self.presence(["device_tracker.car"], states=gps), "personal", "a position is somebody's")
        kept = {"device_tracker.car": SimpleNamespace(capabilities={"tracking_type": "position"})}
        silent = {"device_tracker.car": SimpleNamespace(attributes={"restored": True})}
        self.assertEqual(self.presence(["device_tracker.car"], states=silent, registry=kept), "personal", "also while its integration has not started")

    def test_a_device_whose_agent_is_away_keeps_its_hours(self):
        """MQTT writes every tracker as a position in the registry: a silent client of a Wi-Fi listener follows nobody for all that."""
        written = {"device_tracker.client": SimpleNamespace(platform="mqtt", capabilities={"tracking_type": "position"})}
        for state in ({}, {"device_tracker.client": SimpleNamespace(attributes={"restored": True})},
                      {"device_tracker.client": SimpleNamespace(attributes={"source_type": "router"})}):
            with self.subTest(state=state):
                self.assertEqual(self.presence(["device_tracker.client"], states=state, registry=written), "told")
        gps = {"device_tracker.client": SimpleNamespace(attributes={"source_type": "gps"})}
        self.assertEqual(self.presence(["device_tracker.client"], states=gps, registry=written), "personal", "one that says a position follows somebody")

    def test_the_others_are_told_unless_they_are_only_observed(self):
        self.assertEqual(self.presence(["device_tracker.sensor"], [{"device_trackers": ["device_tracker.phone"]}]), "told")
        self.assertEqual(self.presence(importance="ignored"), "observed")


class ReadTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 25, 20, 0, tzinfo=UTC)
        self.keep = 10
        self.statistics = {"sensor.signal": [{"start": 1.0, "mean": -61.0, "min": -70.0}, {"start": 2.0, "mean": None}, {"start": 3.0, "mean": 0.0}, {"start": 4.0, "mean": -63.0}]}
        node = Node(UUID(NODE), "Sensor")
        rows = [{"node_id": NODE, "name": "Sensor", "observed_wifi_parent_id": "hall"}, {"node_id": "hall", "name": "Hall"}]
        self.runtime = SimpleNamespace(topology=SimpleNamespace(nodes={node.node_id: node}), thresholds=DEFAULTS, attached_trackers=lambda _: (),
                                       get_snapshot=lambda: {"nodes": rows}, journal=SimpleNamespace(active={}, resolved=[]), switched_off={},
                                       attachments=SimpleNamespace(journal=list),
                                       radio_changes=SimpleNamespace(unsettled=lambda days: [{
                                           "node_id": NODE, "band_ghz": 5.0, "index": None, "count": 9, "unheld": 9,
                                           "first": datetime(2026, 12, 24, 9, 0, tzinfo=UTC).timestamp(),
                                           "last": datetime(2026, 12, 24, 18, 0, tzinfo=UTC).timestamp(), "channels": [36, 52]}]
                                           if "2026-12-24" in days else []))
        self.entry = SimpleNamespace(entry_id="entry", runtime_data=self.runtime)
        self.hass = SimpleNamespace(config=SimpleNamespace(components={"recorder"}), states=SimpleNamespace(get=lambda _: None, async_all=lambda _: []))
        self.quality = AsyncMock(return_value=report((DAY, 0, 0)))

    async def read(self, days=30, history=None, sensors=("sensor.signal",), components=("recorder",)):
        self.hass.config.components = set(components)
        async def run(function, *args):
            return function(*args)
        recorder = SimpleNamespace(keep_days=self.keep, async_add_executor_job=run)
        found = equipment_life.JournalEntities({NODE: "sensor.status"}, {}, "sensor.wan", "event.changes")
        self.history = history or MagicMock(side_effect=lambda hass, entities, start, end, changes_only=False: {
            "sensor.status": [(start.timestamp(), "online", {}), (end.timestamp() - DAY, "offline", {}), (end.timestamp() - DAY / 2, "online", {})]} if changes_only else {})
        self.statistics_read = MagicMock(return_value=self.statistics)
        with patch("homeassistant.components.recorder.get_instance", return_value=recorder), patch.object(equipment_life, "read_history", self.history), \
                patch("homeassistant.components.recorder.statistics.statistics_during_period", self.statistics_read), \
                patch.object(equipment_life, "journal_entities", return_value=found), patch.object(equipment_life, "quality_report", self.quality), \
                patch.object(equipment_life, "link_sources", return_value=SimpleNamespace(signal_sensors=sensors)), \
                patch.object(equipment_life.er, "async_get"), patch.object(equipment_life.dr, "async_get"), \
                patch.object(equipment_life.dt_util, "utcnow", return_value=self.now):
            return await equipment_life.read_life(self.hass, self.entry, NODE, days)

    async def test_the_period_stops_where_home_assistant_stops_keeping(self):
        found = await self.read()
        self.assertEqual((found["days"], found["kept_days"], found["end"] - found["start"]), (30, 10, 10 * DAY))
        self.assertEqual(shares(found["access_points"]), [("Hall", 1.0)])
        self.assertEqual([(day["at"], day["mean"], day["low"]) for day in found["signal"]["days"]], [(1.0, -61, -70), (4.0, -63, -63)])
        self.assertEqual([call.kwargs for call in self.history.call_args_list], [{"changes_only": True}, {}])
        self.assertEqual([call.args[1] for call in self.history.call_args_list], [["sensor.status"], ["event.changes"]], "neither the Internet access nor a switch is read")
        first = datetime(2026, 11, 26, tzinfo=UTC)
        self.assertEqual(self.statistics_read.call_args.args[1:3], (first, self.now), "the statistics are kept longer than the states")
        self.quality.assert_awaited_once_with(self.hass, self.entry, 30, NODE, alone=True, since=first)
        # A radio of the equipment that kept changing channel has its line, whatever groups its changes of state.
        self.assertEqual([line["detail"]["count"] for line in found["lines"] if line["kind"] == "radio_channel_unstable"], [9])
        self.keep = 30
        self.assertNotIn("kept_days", await self.read(7))

    async def test_a_period_is_counted_in_calendar_days_today_included(self):
        # Seven days are the seven cells of the record: today and the six days before it, from midnight.
        self.keep = 60
        found = await self.read(7)
        first = datetime(2026, 12, 19, tzinfo=UTC)
        self.assertEqual((found["start"], found["end"]), (first.timestamp(), self.now.timestamp()))
        self.assertEqual(self.history.call_args_list[0].args[2:4], (first, self.now), "the states are read from that midnight")
        self.assertEqual(self.statistics_read.call_args.args[1:3], (first, self.now))
        self.quality.assert_awaited_once_with(self.hass, self.entry, 7, NODE, alone=True, since=first)
        self.assertNotIn("kept_days", found)

    def test_the_midnight_is_the_one_of_home_assistant(self):
        zone = dt_util.get_default_time_zone()
        self.addCleanup(dt_util.set_default_time_zone, zone)
        dt_util.set_default_time_zone(dt_util.get_time_zone("Europe/Paris"))
        start = equipment_life.period_start
        # 21:00 in Paris on the 25th: the 19th at midnight there, which is the 18th at 23:00 UTC.
        self.assertEqual(start(self.now, 7), datetime(2026, 12, 18, 23, 0, tzinfo=UTC))
        self.assertEqual(start(self.now, 30), datetime(2026, 11, 25, 23, 0, tzinfo=UTC))
        # Half past midnight in Paris: the day that has just begun is one of the seven.
        self.assertEqual(start(datetime(2026, 12, 25, 23, 30, tzinfo=UTC), 7), datetime(2026, 12, 19, 23, 0, tzinfo=UTC))
        # The very second of midnight belongs to the new day, the one before to the former.
        self.assertEqual(start(datetime(2026, 12, 25, 23, 0, tzinfo=UTC), 7), datetime(2026, 12, 19, 23, 0, tzinfo=UTC))
        self.assertEqual(start(datetime(2026, 12, 25, 22, 59, 59, tzinfo=UTC), 7), datetime(2026, 12, 18, 23, 0, tzinfo=UTC))
        # Across the change to summer time (29 March 2026), a day of 23 hours is still one day: midnight on the 24th, in winter time.
        self.assertEqual(start(datetime(2026, 3, 30, 10, 0, tzinfo=UTC), 7), datetime(2026, 3, 23, 23, 0, tzinfo=UTC))
        # Across the change to winter time (25 October 2026), midnight on the 21st is still in summer time.
        self.assertEqual(start(datetime(2026, 10, 27, 10, 0, tzinfo=UTC), 7), datetime(2026, 10, 20, 22, 0, tzinfo=UTC))

    async def test_two_signal_sensors_say_nothing_of_the_equipment(self):
        for sensors in ((), None, ("sensor.one", "sensor.two")):
            self.assertNotIn("signal", await self.read(sensors=sensors))
            self.statistics_read.assert_not_called()

    async def test_a_device_whose_presence_is_not_told_asks_for_no_report(self):
        with patch.object(equipment_life, "_presence", return_value="personal"):
            found = await self.read()
        self.quality.assert_not_awaited()
        self.assertEqual((found["presence"], "availability" in found), ("personal", False))

    async def test_a_recorder_that_cannot_be_read_says_so_without_its_text(self):
        with self.assertRaises(HistoryUnavailable):
            await self.read(components=())
        with self.assertLogs("custom_components.ha_network_center.history.equipment_life", "WARNING") as logs, self.assertRaises(HistoryUnavailable):
            await self.read(history=MagicMock(side_effect=RuntimeError("sensor.status in quoted states")))
        self.assertIn("error=RuntimeError", logs.output[0])
        self.assertNotIn("quoted", logs.output[0])

    async def test_the_command_answers_with_the_days_or_why_not(self):
        entry = SimpleNamespace(runtime_data=self.runtime)
        request = inspect.unwrap(report_commands.equipment_life)
        for node, answer, sent, refused in ((NODE, AsyncMock(return_value={"lines": []}), [(7, {"lines": []})], []),
                                            (NODE, AsyncMock(side_effect=HistoryUnavailable("Recorder read failed")), [], [(7, "unavailable")]),
                                            (NODE[:-1] + "9", AsyncMock(), [], [(7, "unknown_node")])):
            connection = MagicMock()
            with patch.object(report_commands, "_entry", return_value=entry), patch.object(report_commands, "read_life", answer):
                await request(self.hass, connection, {"id": 7, "type": "ha_network_center/equipment_life", "node_id": node, "days": 7})
            self.assertEqual([call.args for call in connection.send_result.call_args_list], sent)
            self.assertEqual([call.args[:2] for call in connection.send_error.call_args_list], refused)


if __name__ == "__main__":
    unittest.main()
