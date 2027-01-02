"""The summary of a week: what it counts, what it says to look at, what it sends and when."""

import asyncio
import inspect
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

from homeassistant.config_entries import ConfigEntryState

from custom_components.ha_network_center.alerts.alert_messages import Writer
from custom_components.ha_network_center.alerts.alert_settings import AlertSettings
from custom_components.ha_network_center.history import readings, week_report, week_summary
from custom_components.ha_network_center.history.readings import HistoryUnavailable
from custom_components.ha_network_center.history.week_summary import summarize_week
from custom_components.ha_network_center.panel import report_commands

DAY = 86400
START = 1_798_000_000
PARIS = ZoneInfo("Europe/Paris")


def line(kind, family, at, node=None, name="", routine=False, **detail):
    return {"id": f"{kind}{at}", "at": START + at, "family": family, "kind": kind, "node_id": node, "name": name, "detail": detail, "routine": routine}


def week(*entries, report=None, incidents=(), sources=(), waiting=0, advice=(), partial=False):
    days = [{"date": f"2026-12-{19 + place}", "start": START + place * DAY, "end": START + (place + 1) * DAY, "partial": partial and not place,
             "entries": [item for item in entries if place * DAY <= item["at"] - START < (place + 1) * DAY]} for place in range(7)]
    snapshot = {"nodes": [{"node_id": key, "name": key.title()} for key in ("nas", "hall", "attic", "speaker")], "incidents": list(incidents),
                "sources": list(sources)}
    return summarize_week(days, report or {}, snapshot, waiting, advice)


def quality(outages=(), available=100, **more):
    return {"networks": {"wan": {"outages": [(START + first, START + last) for first, last in outages], "available": available, "down": 0, "unknown": 60}}, **more}


def kinds(items):
    return [item["kind"] for item in items]


class SummaryTests(unittest.TestCase):
    def test_a_quiet_week_has_nothing_to_say(self):
        found = week(report=quality(metrics={"latency": {"median": 21.4}}))
        self.assertEqual((found["look"], found["changes"], found["faults"]["count"], found["discovered"]), ([], [], 0, 0))
        self.assertEqual((found["internet"], found["latency"], found["unmeasured"]), ({"outages": 0, "seconds": 0, "measured": True}, 21.4, 60))
        self.assertEqual((found["first"], found["last"], found["partial"]), ("2026-12-19", "2026-12-25", False))
        self.assertTrue(week(partial=True)["partial"])

    def test_faults_and_outages_are_counted_once(self):
        found = week(line("fault", "faults", 100, "nas", "Nas", duration=300, severity="critical"), line("fault_resolved", "faults", 90, "hall", "Hall"),
                     report=quality([(0, 70), (DAY - 30, DAY + 30)]))
        self.assertEqual(found["faults"], {"count": 1, "items": [{"node_id": "nas", "name": "Nas", "at": START + 100, "severity": "critical", "duration": 300}]})
        self.assertEqual((found["internet"]["outages"], found["internet"]["seconds"]), (2, 130), "one that spans midnight is one")
        self.assertFalse(week()["internet"]["measured"], "without a sensor nothing is said of the Internet access")

    def test_short_absences_are_gathered_by_equipment(self):
        found = week(line("offline", "availability", 10, "hall", "Hall", duration=240), line("unreachable", "availability", DAY, "hall", "Hall", duration=60),
                     line("offline", "availability", 20, "attic", "Attic", duration=120), line("offline", "availability", 30, "nas", "Nas"),
                     line("sleeping", "availability", 40, "nas", "Nas", duration=10), line("online", "availability", 50, "nas", "Nas"))["absences"]
        self.assertEqual((found["count"], found["seconds"], found["devices"]), (4, 420, 3))
        self.assertEqual([(item["node_id"], item["count"], item["seconds"]) for item in found["items"]], [("hall", 2, 300), ("attic", 1, 120), ("nas", 1, 0)])

    def test_the_devices_of_one_scan_count_each(self):
        found = week(line("devices_discovered", "discovery", 5, count=17), line("device_discovered", "discovery", 9, name="Plug"))
        self.assertEqual(found["discovered"], 18)

    def test_what_changed_reads_by_subject(self):
        channel = {"band_ghz": 2.4}
        found = week(line("equipment_added", "interventions", 1, "nas", "Nas"), line("equipment_removed", "interventions", 2, None, "Old"),
                     line("equipment_removed", "interventions", 3, None, "Older"),
                     line("radio_channel_changed", "wifi", 4, "attic", "Attic", before=1, after=11, **channel),
                     line("radio_channel_changed", "wifi", DAY + 4, "attic", "Attic", before=11, after=6, **channel),
                     line("radio_channel_changed", "wifi", 5, "attic", "Attic", before=36, after=100, band_ghz=5, index=2),
                     line("network_security_changed", "wifi", 6, "hall", "Hall", ssid="Demo", before="wpa2", after="wpa2_wpa3"),
                     line("ip_changed", "wifi", 7, "hall", "Hall", before="192.0.2.1", after="192.0.2.2", flags=["backbone"]),
                     line("ip_changed", "wifi", 8, "speaker", "Speaker", before="192.0.2.3", after="192.0.2.4"),
                     line("infra_dhcp_server", "trends", 9, None, "Home Assistant", before="192.0.2.1", after="192.0.2.9"),
                     line("settings_changed", "system", 10), line("settings_changed", "system", 11))["changes"]
        self.assertEqual(kinds(found), ["equipment", "channel", "channel", "security", "address", "infra_dhcp_server", "addresses", "settings"])
        self.assertEqual(found[0], {"kind": "equipment", "added": 1, "removed": 2})
        self.assertEqual((found[1]["path"], found[1]["dates"]), ([1, 11, 6], ["2026-12-19", "2026-12-20"]))
        self.assertEqual((found[2]["path"], found[2]["index"]), ([36, 100], 2))
        self.assertEqual((found[6]["count"], found[7]["count"]), (1, 2))

    def test_only_what_still_holds_is_to_look_at_the_gravest_first(self):
        advice = [{"kind": "wide", "level": "act", "aside": False}, {"kind": "shared", "level": "info", "aside": False}, {"kind": "between", "level": "act", "aside": True},
                  # The advice shares these devices between its cards, by router and by network to try: the week has one line.
                  {"kind": "weak", "level": "act", "aside": False, "clients": [{"node_id": "attic", "signal_dbm": -82}]},
                  {"kind": "weak", "level": "act", "aside": False, "network": "Demo", "clients": [{"node_id": "speaker", "signal_dbm": -91}]},
                  {"kind": "weak", "level": "act", "aside": True, "clients": [{"node_id": "hall", "signal_dbm": -95}]},
                  {"kind": "weak", "level": "info", "aside": False, "clients": [{"node_id": "nas", "signal_dbm": -74}]}]
        found = week(line("flapping", "availability", 5, "hall", "Hall", routine=True, count=7), line("flapping", "availability", DAY, "hall", "Hall", routine=True, count=8),
                     line("flapping", "availability", 6, "gone", "Gone", routine=True, count=90),
                     report=quality(patterns=[{"kind": "latency", "hour": 12, "dates": ["2026-12-19", "2026-12-22"], "median": 146.6, "baseline": 33.2}]),
                     incidents=[{"cause": "nas", "opened_at": START}, {"cause": "gone", "opened_at": START}],
                     sources=[{"name": "Router", "state": "failing"}, {"name": "Ping", "state": "active"}], waiting=3, advice=advice)["look"]
        self.assertEqual(kinds(found), ["fault_open", "sources", "recurring", "unstable", "weak", "wifi", "waiting"])
        self.assertEqual((found[1]["names"], found[2]["median"], found[2]["baseline"], found[3]["count"]), (["Router"], 147, 33, 15))
        self.assertEqual((found[4]["names"], found[4]["signal_dbm"], found[5]["count"], found[6]["count"]), (["Speaker", "Attic"], -91, 1, 3))

    def test_a_radio_that_does_not_settle_is_to_look_at_once_for_the_week(self):
        def unsettled(at, node, count, channels, **radio):
            return line("radio_channel_unstable", "wifi", at, node, node.title(), count=count, channels=channels, **radio)
        found = week(unsettled(5, "attic", 7, [1, 6], band_ghz=2.4, index=None), unsettled(6, "hall", 20, [100, 116], band_ghz=5, index=2),
                     unsettled(DAY + 5, "hall", 17, [116, 132], band_ghz=5, index=2), unsettled(DAY + 6, "hall", 8, [36, 52], band_ghz=5, index=1),
                     unsettled(9, "gone", 90, [1, 6], band_ghz=2.4), line("flapping", "availability", 5, "nas", "Nas", routine=True, count=7), waiting=1)["look"]
        self.assertEqual(kinds(found), ["unstable", "radio_unstable", "radio_unstable", "radio_unstable", "waiting"], "after the equipment that changes state; one removed is over")
        self.assertEqual(found[1], {"kind": "radio_unstable", "node_id": "hall", "name": "Hall", "band_ghz": 5, "index": 2, "count": 37,
                                    "channels": [100, 116, 132], "dates": ["2026-12-19", "2026-12-20"]})
        self.assertEqual([(row["count"], row.get("index")) for row in found[2:4]], [(8, 1), (7, None)], "each radio of an equipment has its line, the one that changed the most first")
        many = week(unsettled(5, "hall", 30, list(range(1, 9)), band_ghz=2.4), unsettled(DAY, "hall", 9, [9, 10], band_ghz=2.4))["look"][0]
        self.assertEqual((many["count"], many["channels"]), (39, list(range(1, 9))), "the channels named stay bounded")


class MessageTests(unittest.TestCase):
    def message(self, **found):
        return week_report.week_message(week_report.WEEK_WORDS, week(**found) if "look" not in found else found, Writer({}).duration)

    def test_a_week_without_anything_sends_nothing(self):
        self.assertIsNone(self.message(report=quality()))
        self.assertIsNone(week_report.week_message(week_report.WEEK_WORDS, week(line("offline", "availability", 10, "hall", "Hall", duration=240)), Writer({}).duration),
                          "short absences alone ring nobody")

    def test_one_line_per_subject(self):
        found = week(line("fault", "faults", 100, "nas", "Nas"), report=quality([(10, 370)], patterns=[
            {"kind": "latency", "hour": 20, "dates": [], "median": 147, "baseline": 33}, {"kind": "wan", "hour": 8, "dates": []}, {"kind": "degraded", "hour": 0, "dates": []}]),
            incidents=[{"cause": "nas", "opened_at": START}], sources=[{"name": f"Source {n}", "state": "failing"} for n in range(7)], waiting=2)
        title, text = week_report.week_message(week_report.WEEK_WORDS, found, Writer({}).duration)
        self.assertEqual(title, "Network Center: your week")
        self.assertEqual(text.split("\n"), ["Failures: 1 · Internet outages: 1 · short absences: 0", "Time without Internet: 6 min", "Not answering: Nas",
            "Sources that no longer answer: Source 0, Source 1, Source 2, Source 3, Source 4 and 2 more", "High latency from 20:00 to 00:00: 147 ms, against 33 ms",
            "Internet outages from 08:00 to 12:00, on several days", "Local network trouble from 00:00 to 04:00, on several days", "New devices to sort: 2"])

    def test_a_radio_is_named_by_its_equipment_and_its_band(self):
        radio = {"kind": "radio_unstable", "node_id": "hall", "count": 9, "channels": [], "dates": []}
        look = [{**radio, "name": "Hall", "band_ghz": 5, "index": 2}, {**radio, "name": "Two\nlines", "band_ghz": 2.4}, {**radio, "name": "Attic", "band_ghz": None}]
        for language, band in (("en", "2.4"), ("fr", "2,4")):
            text = week_report.week_message(week_report.WEEK_WORDS, {**week(), "look": look}, Writer({}).duration, language)[1]
            self.assertEqual(text.split("\n")[1], f"Radios that keep changing channel: Hall (5\u00a0GHz – 2), Two lines ({band}\u00a0GHz), Attic")

    def test_a_name_stays_on_its_line(self):
        found = week(sources=[{"name": "Two\nlines", "state": "failing"}])
        self.assertIn("answer: Two lines", week_report.week_message(week_report.WEEK_WORDS, found, Writer({}).duration)[1])


class MomentTests(unittest.TestCase):
    def test_the_latest_moment_of_the_schedule(self):
        friday = datetime(2026, 12, 25, 20, 0, tzinfo=PARIS)
        self.assertEqual(week_report.last_moment(friday, 6, 18), datetime(2026, 12, 20, 18, tzinfo=PARIS))
        self.assertEqual(week_report.last_moment(friday, 4, 18), datetime(2026, 12, 25, 18, tzinfo=PARIS))
        self.assertEqual(week_report.last_moment(friday, 4, 21), datetime(2026, 12, 18, 21, tzinfo=PARIS))
        self.assertEqual(week_report.last_moment(friday, 4, 20), friday)

    def test_the_hour_stays_local_over_a_change_of_time(self):
        monday = datetime(2026, 10, 26, 9, 0, tzinfo=PARIS)
        self.assertEqual(week_report.last_moment(monday, 5, 18).isoformat(), "2026-10-24T18:00:00+02:00")


class ScheduleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.stored = None
        self.now = datetime(2026, 12, 20, 17, 0, tzinfo=PARIS)

        async def save(data):
            self.stored = data

        async def remove():
            self.stored = None
        self.store = SimpleNamespace(async_load=AsyncMock(side_effect=lambda: self.stored), async_save=AsyncMock(side_effect=save), async_remove=AsyncMock(side_effect=remove))
        self.queue = MagicMock()
        self.entry = SimpleNamespace(entry_id="demo", state=ConfigEntryState.LOADED, options={"week_report": True}, runtime_data=SimpleNamespace(
            alert_writer=Writer({}), queue_notification=self.queue), add_update_listener=MagicMock(return_value=MagicMock()),
            async_create_background_task=lambda hass, work, name: self.tasks.append(asyncio.create_task(work, name=name)))
        # The entry of Home Assistant keeps its background tasks, to cancel them at an unload.
        self.tasks = []
        self.read = AsyncMock(return_value=week(waiting=1))
        self.track, self.started = MagicMock(), MagicMock()
        for target, value in (("week_store", MagicMock(return_value=self.store)), ("read_week", self.read), ("async_track_time_change", self.track),
                              ("async_at_started", self.started), ("async_get_translations", AsyncMock(return_value={}))):
            patcher = patch.object(week_report, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(week_report.dt_util, "now", lambda: self.now)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.stop = week_report.schedule_week_report(SimpleNamespace(config=SimpleNamespace(language="en")), self.entry)

    async def look(self):
        """The hour, then what it left running."""
        self.track.call_args.args[1](None)
        await asyncio.gather(*self.tasks)
        self.tasks.clear()

    async def at(self, *when):
        self.now = datetime(*when, tzinfo=PARIS)
        await self.look()

    async def test_it_leaves_once_at_its_hour(self):
        await self.look()
        self.queue.assert_not_called()
        await self.at(2026, 12, 20, 18, 0, 20)
        self.queue.assert_called_once()
        self.assertEqual((self.queue.call_args.args[1:], self.queue.call_args.kwargs), (("Network Center: your week", "Failures: 0 · Internet outages: 0 · short absences: 0\nNew devices to sort: 1"), {"purpose": "week"}))
        await self.at(2026, 12, 20, 19, 0, 20)
        await self.at(2026, 12, 27, 17, 0, 20)
        self.queue.assert_called_once()
        await self.at(2026, 12, 27, 18, 0, 20)
        self.assertEqual(self.queue.call_count, 2)

    async def test_turning_it_on_after_the_hour_waits_for_the_next_week(self):
        await self.at(2026, 12, 20, 18, 30)
        await self.at(2026, 12, 20, 19, 0, 20)
        self.queue.assert_not_called()

    async def test_another_day_or_hour_does_not_send_a_past_one(self):
        await self.look()
        self.entry.options = {"week_report": True, "week_report_day": 6, "week_report_hour": 8}
        await self.look()
        self.queue.assert_not_called()
        self.assertEqual(self.stored["schedule"], [6, 8])

    async def test_one_missed_while_stopped_leaves_within_a_day(self):
        await self.look()
        await self.at(2026, 12, 21, 9, 0, 20)
        self.queue.assert_called_once()

    async def test_one_missed_for_longer_is_given_up(self):
        await self.look()
        await self.at(2026, 12, 22, 9, 0, 20)
        await self.at(2026, 12, 22, 10, 0, 20)
        self.queue.assert_not_called()
        self.read.assert_not_called()

    async def test_a_quiet_week_sends_nothing_and_is_dealt_with(self):
        await self.look()
        self.read.return_value = week()
        await self.at(2026, 12, 20, 18, 0, 20)
        await self.at(2026, 12, 20, 19, 0, 20)
        self.queue.assert_not_called()
        self.assertEqual(self.read.await_count, 1)

    async def test_a_recorder_that_does_not_answer_is_asked_again_the_next_hour(self):
        await self.look()
        self.read.side_effect = [HistoryUnavailable("Recorder read failed"), week(waiting=1)]
        await self.at(2026, 12, 20, 18, 0, 20)
        self.queue.assert_not_called()
        await self.at(2026, 12, 20, 19, 0, 20)
        self.queue.assert_called_once()

    async def test_a_pause_holds_it_and_a_resume_sends_it(self):
        await self.look()
        self.entry.options = {"week_report": True, "supervision_enabled": False}
        await self.at(2026, 12, 20, 18, 0, 20)
        self.queue.assert_not_called()
        self.entry.options = {"week_report": True}
        await self.at(2026, 12, 20, 20, 0, 20)
        self.queue.assert_called_once()

    async def test_settings_changed_while_the_week_is_read_send_nothing_of_the_former_ones(self):
        await self.look()
        for options in ({}, {"week_report": True, "week_report_day": 0}):
            async def changed_meanwhile(*args, options=options):
                self.entry.options = options
                return week(waiting=1)
            self.entry.options, self.read.side_effect = {"week_report": True}, changed_meanwhile
            await self.at(2026, 12, 20, 18, 0, 20)
        self.assertEqual(self.read.await_count, 2)
        self.queue.assert_not_called()

    async def test_turned_off_it_forgets_and_an_unload_ends_it(self):
        await self.look()
        self.entry.options = {}
        await self.look()
        self.assertIsNone(self.stored)
        self.entry.options = {"week_report": True}
        await self.look()
        # Unloaded while it reads the week: the entry cancels the look, and nothing leaves nor is written.
        kept, self.now = self.stored, datetime(2026, 12, 20, 18, 0, 20, tzinfo=PARIS)

        async def long_read(*args):
            await asyncio.sleep(3600)
        self.read.side_effect = long_read
        self.track.call_args.args[1](None)
        await asyncio.sleep(0)
        self.read.assert_called_once()
        self.stop()
        self.tasks[0].cancel()
        await asyncio.wait(self.tasks)
        self.queue.assert_not_called()
        self.assertEqual(self.stored, kept)
        for end in (self.track, self.started, self.entry.add_update_listener):
            end.return_value.assert_called_once()

    async def test_a_damaged_store_is_a_first_look(self):
        for damaged in ([], {"schedule": [6, 18], "told": "yesterday"}, {"told": 5}, *({"schedule": [6, 18], "told": moment} for moment in (True, 1e100, float("inf"), 10**400, -1))):
            self.stored = damaged
            await self.at(2026, 12, 20, 18, 0, 20)
            self.queue.assert_not_called()


class SettingsTests(unittest.TestCase):
    def test_a_damaged_setting_reads_as_its_default(self):
        self.assertEqual(AlertSettings.read({"week_report": "yes", "week_report_day": 7, "week_report_hour": True}), AlertSettings())
        found = AlertSettings.read({"week_report": True, "week_report_day": 0, "week_report_hour": 0})
        self.assertEqual((found.week, found.week_day, found.week_hour), (True, 0, 0))


class ReadTests(unittest.IsolatedAsyncioTestCase):
    async def test_seven_days_are_read_today_included(self):
        now = datetime(2026, 12, 25, 20, 0, tzinfo=PARIS)
        midnight = lambda date: datetime.fromisoformat(date).replace(tzinfo=PARIS)  # noqa: E731 - one short rule, used once
        view = AsyncMock(side_effect=lambda hass, entry, date: {"date": date, "start": midnight(date).timestamp(), "end": now.timestamp(), "entries": []})
        quality_read = AsyncMock(return_value={})
        entry = SimpleNamespace(options={"disabled_network_sources": ["arp"]}, runtime_data=SimpleNamespace(
            home_networks=None, home_networks_lock=asyncio.Lock(), channel_watch=SimpleNamespace(usage=lambda now: {}), radio_loads=SimpleNamespace(averages=lambda now: {}),
            get_snapshot=lambda: {"nodes": [], "wifi_networks": [], "thresholds": {"radio_loaded_percent": 70, "signal_fair_dbm": -70}}))
        rows = [{"key": "a", "policy": "review", "node": None}, {"key": "b", "policy": "ignore", "node": None}, {"key": "c", "policy": "review", "node": {}}]
        with patch.object(week_summary, "journal_view", view), patch.object(week_summary, "quality_report", quality_read), \
                patch.object(week_summary, "inventory_preview", MagicMock()), patch.object(week_summary, "presentation", return_value={"rows": rows}), \
                patch.object(week_summary.dt_util, "now", return_value=now):
            found = await week_summary.read_week(SimpleNamespace(config=SimpleNamespace(components=set()), async_add_executor_job=AsyncMock(side_effect=lambda job: job())), entry)
        self.assertEqual([call.args[2] for call in view.await_args_list], [(now.date() - timedelta(days=before)).isoformat() for before in range(6, -1, -1)])
        self.assertEqual(found["look"], [{"kind": "waiting", "count": 2}])
        self.assertEqual(quality_read.await_args.kwargs, {"since": datetime(2026, 12, 19, tzinfo=PARIS)}, "measured over the days the summary names, not over seven times 24 hours")

    async def test_the_quality_is_read_from_the_moment_asked_and_kept_apart_from_the_usual_days(self):
        since = datetime(2026, 12, 19, tzinfo=PARIS)
        read, runtime = [], SimpleNamespace(wan_settings={}, quality_cache={}, quality_reads={}, assembled_generation=0, thresholds={}, source_states={})

        def executor(call, hass, sources, start, end, *rest):
            read.append((start, end))
            found = asyncio.get_running_loop().create_future()
            found.set_result({"read": len(read)})
            return found
        hass, entry = SimpleNamespace(config=SimpleNamespace(components={"recorder"})), SimpleNamespace(entry_id="demo", runtime_data=runtime)
        now, zone = datetime(2026, 12, 28, 11, 30, tzinfo=PARIS), readings.dt_util.get_default_time_zone()
        self.addCleanup(readings.dt_util.set_default_time_zone, zone)
        readings.dt_util.set_default_time_zone(PARIS)
        with patch("homeassistant.components.recorder.get_instance", return_value=SimpleNamespace(async_add_executor_job=executor)), patch.object(readings.er, "async_get"), \
                patch.object(readings.dt_util, "utcnow", return_value=now):
            answers = [await readings.quality_report(hass, entry, 7, since=since), await readings.quality_report(hass, entry, 7), await readings.quality_report(hass, entry, 7, since=since),
                       await readings.quality_report(hass, entry, 30), await readings.quality_report(hass, entry, 1), await readings.quality_report(hass, entry, 7)]
        self.assertEqual(answers, [{"read": 1}, {"read": 2}, {"read": 1}, {"read": 3}, {"read": 4}, {"read": 2}])
        # Several days are those of the calendar, today included, as in the summary of the week and the record of an equipment; one day is the last 24 hours.
        self.assertEqual(read, [(since, now), (datetime(2026, 12, 22, tzinfo=PARIS), now), (datetime(2026, 11, 29, tzinfo=PARIS), now), (now - timedelta(days=1), now)])

    async def test_the_command_answers_with_the_week_or_says_that_history_cannot_be_read(self):
        entry, hass = SimpleNamespace(runtime_data=SimpleNamespace()), SimpleNamespace()
        request = inspect.unwrap(report_commands.week_summary)
        for answer, sent, refused in ((AsyncMock(return_value={"look": []}), [(7, {"look": []})], []),
                                      (AsyncMock(side_effect=HistoryUnavailable("Recorder read failed")), [], [(7, "unavailable")])):
            connection = MagicMock()
            with patch.object(report_commands, "_entry", return_value=entry), patch.object(report_commands, "read_week", answer):
                await request(hass, connection, {"id": 7, "type": "ha_network_center/week_summary", "radios": True})
            self.assertEqual([call.args for call in connection.send_result.call_args_list], sent)
            self.assertEqual([call.args[:2] for call in connection.send_error.call_args_list], refused)

    async def test_a_page_of_an_earlier_version_is_not_given_a_line_it_has_no_words_for(self):
        found = {"look": [{"kind": "unstable"}, {"kind": "radio_unstable"}, {"kind": "waiting", "count": 1}], "changes": []}
        request = inspect.unwrap(report_commands.week_summary)
        for radios, expected in ((True, ["unstable", "radio_unstable", "waiting"]), (False, ["unstable", "waiting"])):
            connection = MagicMock()
            with patch.object(report_commands, "_entry", return_value=SimpleNamespace()), patch.object(report_commands, "read_week", AsyncMock(return_value=found)):
                await request(SimpleNamespace(), connection, {"id": 7, "type": "ha_network_center/week_summary", "radios": radios})
            self.assertEqual(kinds(connection.send_result.call_args.args[1]["look"]), expected)
        self.assertEqual(len(found["look"]), 3, "what was read is left as it is")


if __name__ == "__main__":
    unittest.main()
