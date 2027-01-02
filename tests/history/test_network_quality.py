"""Regression cases for calendar gaps, scope precedence and overnight quiet periods."""
from datetime import time
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch
from uuid import UUID

from custom_components.ha_network_center.model.alert_rules import DailyDigests, effective_rule, quiet_now
from custom_components.ha_network_center.model.models import Node
from custom_components.ha_network_center.history.network_quality import summarize_period
from custom_components.ha_network_center.model.thresholds import DEFAULTS, LATENCY_FAILED_MS


class QualityTests(TestCase):
    def test_outages_are_bounded_by_recording_coverage(self):
        rows = [(0, "offline"), (15, "online"), (20, "offline"), (60, "offline"), (70, "unknown")]
        report = summarize_period(rows, [(10, 30), (55, 80)], 10, 100, lan=False)
        self.assertEqual(report["outages"], [[20, 30], [60, 70]])
        self.assertEqual((report["available"], report["down"], report["unknown"]), (5, 20, 65))

    def test_degraded_is_not_an_outage(self):
        report = summarize_period([(1, "ok"), (5, "degraded"), (8, "down")], [(0, 10)], 3, 10, lan=True)
        self.assertEqual((report["available"], report["degraded"], report["down"]), (5, 3, 2))

    def test_scope_and_explicit_disable(self):
        device = Node(UUID(int=1), "Synthetic")
        rules = {"network:r": {"minutes": 10}, "area:a": {"minutes": 20}, "label:l": {"minutes": 30}}
        organization = {"area_id": "a", "label_ids": ["l"]}
        self.assertEqual(effective_rule(device, rules, organization, "r")[0].absence_alert_minutes, 30)
        device = Node(UUID(int=1), "Synthetic", individual_delay=True)
        self.assertEqual(effective_rule(device, rules, organization, "r")[0].absence_alert_minutes, 0)
        self.assertFalse(quiet_now({}, time(1)))
        rule = {"quiet_start": "22:00", "quiet_end": "07:00"}
        self.assertTrue(quiet_now(rule, time(23)))
        self.assertFalse(quiet_now(rule, time(7)))

    def test_daily_digest_rollover_does_not_repeat(self):
        with patch("custom_components.ha_network_center.model.alert_rules.digest_store", return_value=MagicMock()):
            digests = DailyDigests(SimpleNamespace(), "example")
        rules = {"area:a": {"digest": True}}
        digests.record("area:a", "connected", "2026-12-01")
        digests.record("area:a", "connected", "2026-12-01")
        self.assertEqual(digests.roll(rules, "2026-12-02"), [("area:a", "2026-12-01", {"connected": 2})])
        self.assertFalse(digests.roll(rules, "2026-12-02"))

    def test_quality_reads_normalized_samples_and_correlates_equipment(self):
        from datetime import UTC, datetime, timedelta
        from custom_components.ha_network_center.history.network_quality import read_quality
        origin = datetime(2026, 12, 1, tzinfo=UTC)
        def row(seconds, value, **attributes):
            return SimpleNamespace(last_updated=origin + timedelta(seconds=seconds), state=value, attributes=attributes)
        records = {"sensor.lan": [row(0, "ok")], "sensor.wan": [row(0, "online"), row(10, "offline")],
                   "sensor.nas": [row(5, "online", own_status="online")],
                   "sensor.latency": [row(1, "1800", unit_of_measurement="s"), row(2, "0.068", unit_of_measurement="s"),
                                      row(3, "76", unit_of_measurement="ms"), row(6, "21", unit_of_measurement="ms"), row(7, "unknown", unit_of_measurement="s"),
                                      row(8, "nan", unit_of_measurement="ms"), row(9, "5", unit_of_measurement="W")]}
        def read(hass, start, end, ids, **kwargs):
            if "sensor.latency" in ids:
                self.assertFalse(kwargs["include_start_time_state"])
            return {key: records[key] for key in ids}
        with patch("homeassistant.helpers.recorder.session_scope") as session, patch(
            "homeassistant.components.recorder.history.get_significant_states", side_effect=read
        ):
            session.return_value.__enter__.return_value.execute.return_value = [(origin, None, False)]
            quality = read_quality(None, {"lan":"sensor.lan", "wan":"sensor.wan", "device":"sensor.nas",
                                          "latency":"sensor.latency"}, origin, origin + timedelta(seconds=100))
            # A long window exercises recurrence and Recorder run boundaries.
            daily = {name:[r for r in rows] for name,rows in records.items()}
            for day in (1,2,3):
                daily["sensor.wan"].extend([row(day*86400,"online"),row(day*86400+60,"offline"),row(day*86400+180,"online")])
            def daily_read(hass,start,end,ids,**_kwargs):
                return {key:[r for r in daily[key] if start<=r.last_updated<end] for key in ids}
            with patch("homeassistant.components.recorder.history.get_significant_states",side_effect=daily_read):
                week=read_quality(SimpleNamespace(config=SimpleNamespace(time_zone="UTC")),{"wan":"sensor.wan"},origin,origin+timedelta(days=7))
            self.assertEqual(week["patterns"][0]["kind"],"wan")
            self.assertEqual(week["patterns"][0]["count"],4)
        # The 1,800 s reading is a failed measurement: discarded, counted apart.
        self.assertEqual(quality["metrics"]["latency"], {"mean":55, "median":68, "count":3, "unit":"ms", "discarded":1})
        # One bucket here: the period is shorter than an hour. Its figures match the totals.
        self.assertEqual(len(quality["buckets"]), 1)
        self.assertEqual(quality["buckets"][0]["networks"]["wan"]["outages"], 1)
        self.assertEqual(quality["buckets"][0]["metrics"]["latency"], {"value": 68, "count": 3, "discarded": 1})
        self.assertEqual(len(week["buckets"]), 7)
        self.assertEqual([bucket["networks"]["wan"]["outages"] for bucket in week["buckets"]][1:4], [1, 1, 1])
        self.assertEqual(quality["metric_sources"], {"latency": "sensor.latency"})
        self.assertEqual(quality["correlation"][0]["online"], 90)
        # The chosen equipment has its own availability, over the whole period and bucket by bucket.
        self.assertEqual((quality["device"]["available"], quality["device"]["down"], quality["device"]["outages"]), (95, 0, []))
        self.assertEqual(quality["buckets"][0]["networks"]["device"]["available"], 95)
        self.assertNotIn("device", week)
        # A lower threshold counts a slower reading as failed too.
        with patch("homeassistant.helpers.recorder.session_scope") as session, patch(
            "homeassistant.components.recorder.history.get_significant_states", side_effect=read
        ):
            session.return_value.__enter__.return_value.execute.return_value = [(origin, None, False)]
            strict = read_quality(None, {"latency": "sensor.latency"}, origin, origin + timedelta(seconds=100),
                                  limits={**DEFAULTS, LATENCY_FAILED_MS: 70})
        self.assertEqual((strict["metrics"]["latency"]["count"], strict["metrics"]["latency"]["discarded"]), (2, 2))

    def test_an_equipment_that_was_absent_has_its_absences_and_its_own_strip(self):
        from custom_components.ha_network_center.history.network_quality import summarize_buckets, summarize_period
        rows = [(0, "online"), (100, "offline"), (400, "online"), (500, "sleeping"), (700, "online"), (800, "offline")]
        period = summarize_period(rows, [(0, 1000)], 0, 1000, lan=False)
        self.assertEqual((period["available"], period["down"], period["outages"]), (300, 500, [[100, 400], [800, 1000]]))
        self.assertEqual(period["unknown"], 200, "sleeping time is neither available nor an absence: it stays out of the percentage")
        self.assertEqual(period["paused"], 200, "but it is known: no measurement is missing")
        halves = summarize_buckets({"device": rows}, {}, [(0, 1000)], [0, 500, 1000])
        self.assertEqual([(half["networks"]["device"]["down"], half["networks"]["device"]["outages"]) for half in halves],
                         [(300, 1), (200, 1)])
        self.assertEqual([half["networks"]["device"].get("paused") for half in halves], [None, 200])

    def test_time_put_aside_on_purpose_is_told_apart_from_time_nobody_measured(self):
        from custom_components.ha_network_center.history.network_quality import summarize_period
        rows = [(0, "online"), (100, "maintenance"), (200, "powered_off"), (300, "sleeping"), (400, "unknown"), (500, "unavailable"), (600, "online")]
        told = summarize_period(rows, [(0, 150), (250, 1000)], 0, 1000, lan=False)
        self.assertEqual((told["available"], told["down"], told["unknown"], told["paused"]), (500, 0, 500, 150),
                         "what Home Assistant did not record, what was before it stopped included, and a state nobody knows, stay without a measurement")
        self.assertNotIn("paused", summarize_period([(0, "online")], [(0, 1000)], 0, 1000, lan=False), "an older page reads the same figures")

    def test_run_closed_incorrectly_counts_up_to_its_last_recorded_row(self):
        from datetime import UTC, datetime, timedelta
        from custom_components.ha_network_center.history.network_quality import read_quality
        origin = datetime(2026, 12, 1, tzinfo=UTC)
        def row(seconds, value, **attributes):
            return SimpleNamespace(last_updated=origin + timedelta(seconds=seconds), state=value, attributes=attributes)
        records = {"sensor.lan": [row(0, "ok")], "sensor.wan": [row(0, "online")],
                   "sensor.latency": [row(100, "20", unit_of_measurement="ms"), row(400, "22", unit_of_measurement="ms")]}
        from custom_components.ha_network_center.history import network_quality
        calls = []
        def read(hass, start, end, ids, **options):
            calls.append((sorted(ids), end - start, options["significant_changes_only"], options["no_attributes"]))
            return {key: records[key] for key in ids}
        with patch("homeassistant.helpers.recorder.session_scope") as session, patch(
            "homeassistant.components.recorder.history.get_significant_states", side_effect=read,
        ), patch.object(network_quality, "_last_status_rows", return_value={}) as last_rows:
            # Home Assistant stopped without closing its run; the next run starts 1,000 s later.
            session.return_value.__enter__.return_value.execute.return_value = [
                (origin, origin + timedelta(seconds=1000), True)]
            quality = read_quality(None, {"lan": "sensor.lan", "wan": "sensor.wan", "latency": "sensor.latency"},
                                   origin, origin + timedelta(seconds=1000))
            # The statuses are read once for the period, as their changes only; the latency reading by reading.
            self.assertEqual(calls, [(["sensor.lan", "sensor.wan"], timedelta(seconds=1000), True, True),
                                     (["sensor.latency"], timedelta(seconds=1000), False, True)])
            self.assertEqual(last_rows.call_args.args[1:], (["sensor.lan", "sensor.wan"],
                                                            {0: (origin.timestamp(), origin.timestamp() + 1000)}))
            # A status row written without a change is not read: the aggregate dates the run by it.
            last_rows.return_value = {0: origin.timestamp() + 700}
            later = read_quality(None, {"lan": "sensor.lan", "wan": "sensor.wan"}, origin, origin + timedelta(seconds=1000))
        # The last recorded row, at 400 s, ends the observed time; the rest is unknown, not dropped whole.
        self.assertEqual(quality["networks"]["wan"]["available"], 400)
        self.assertEqual(quality["networks"]["wan"]["unknown"], 600)
        self.assertEqual(quality["networks"]["lan"]["available"], 400)
        self.assertEqual((later["networks"]["lan"]["available"], later["networks"]["lan"]["unknown"]), (700, 300))

    def test_rates_over_several_days_come_from_hourly_statistics(self):
        from datetime import UTC, datetime, timedelta
        from custom_components.ha_network_center.history.network_quality import read_quality
        origin = datetime(2026, 12, 1, tzinfo=UTC)
        asked = []
        def states(hass, start, end, ids, **_):
            asked.extend(ids)
            return {key: [SimpleNamespace(last_updated=origin, state="7", attributes={})] if key == "sensor.up" else []
                    for key in ids}
        hours = [{"start": origin.timestamp() + 3600 * n, "mean": value} for n, value in enumerate((4.0, 8.0, None))]
        hass = SimpleNamespace(config=SimpleNamespace(time_zone="UTC"))
        with patch("homeassistant.helpers.recorder.session_scope") as session, patch(
            "homeassistant.components.recorder.history.get_significant_states", side_effect=states,
        ), patch("homeassistant.components.recorder.statistics.statistics_during_period",
                 return_value={"sensor.down": hours}) as statistics:
            session.return_value.__enter__.return_value.execute.return_value = [(origin, None, False)]
            week = read_quality(hass, {"download": "sensor.down", "upload": "sensor.up"}, origin,
                                origin + timedelta(days=7), 7, {"upload": "Mbit/s"})
            day = read_quality(hass, {"download": "sensor.down"}, origin, origin + timedelta(days=1), 1, {})
        self.assertEqual(statistics.call_count, 1, "one day is read from recorded states")
        self.assertNotIn("sensor.down", asked[:7], "the rate with statistics is not read row by row over a week")
        self.assertIn("sensor.up", asked, "a rate without statistics is read from its states")
        self.assertEqual(week["metrics"]["download"], {"mean": 6.0, "count": 2, "unit": "Mbit/s"})
        self.assertEqual(week["metrics"]["upload"]["mean"], 7.0)
        self.assertEqual(week["hourly_metrics"], ["download"])
        self.assertEqual(week["metric_sources"], {"download": "sensor.down", "upload": "sensor.up"})
        self.assertEqual(day["hourly_metrics"], [])

    def test_rules_are_listed_in_the_order_they_apply(self):
        from custom_components.ha_network_center.model.alert_rules import describe_rules
        rules = {"network:r": {"minutes": 30}, "area:b": {"minutes": 0, "digest": True},
                 "label:z": {"minutes": 5, "target": "notify.phone", "unexpected": 1},
                 "device:n": {"minutes": 2, "recovery": True}, "label:a": {"minutes": 1}, "bogus:x": {}}
        names = {"network:r": "Router", "area:b": "Cellar", "label:z": "Cameras", "device:n": "NAS"}
        listed = describe_rules(rules, names)
        self.assertEqual([item["scope"] for item in listed], ["device:n", "label:z", "label:a", "area:b", "network:r"])
        self.assertEqual(listed[1], {"scope": "label:z", "kind": "label", "name": "Cameras", "known": True,
                                     "minutes": 5, "target": "notify.phone"})
        # A label removed from Home Assistant keeps its rule visible under its key.
        self.assertEqual((listed[2]["name"], listed[2]["known"]), ("label:a", False))

    def test_quality_buckets_follow_the_local_calendar(self):
        from datetime import datetime, timedelta
        from zoneinfo import ZoneInfo
        from custom_components.ha_network_center.history.network_quality import bucket_bounds, summarize_buckets
        paris = ZoneInfo("Europe/Paris")
        # The day of the spring change has 23 hours; hourly buckets skip the missing hour.
        start = datetime(2026, 3, 29, 0, 0, tzinfo=paris)
        hours = bucket_bounds(start, datetime(2026, 3, 30, 0, 0, tzinfo=paris), 1, paris)
        self.assertEqual(len(hours) - 1, 23)
        self.assertTrue(all(right > left for left, right in zip(hours, hours[1:], strict=False)))
        # A week that starts mid-day yields a partial first day, then calendar days.
        week_start = datetime(2026, 12, 1, 15, 30, tzinfo=paris)
        days = bucket_bounds(week_start, week_start + timedelta(days=7), 7, paris)
        self.assertEqual(len(days) - 1, 8)
        self.assertEqual(datetime.fromtimestamp(days[1], paris).hour, 0)
        states = {"wan": [(days[0], "online"), (days[1] + 60, "offline"), (days[1] + 120, "online")], "device": []}
        buckets = summarize_buckets(states, {"download": [(days[0] + 1, 100.0), (days[0] + 2, 300.0)]},
                                    [(days[0], days[-1])], days)
        self.assertEqual(buckets[1]["networks"]["wan"]["down"], 60)
        self.assertEqual(buckets[0]["metrics"]["download"], {"value": 200.0, "count": 2})
        self.assertNotIn("download", buckets[1]["metrics"])
        # The chosen equipment has its own strip: a bucket without any of its states is unobserved.
        self.assertEqual(buckets[0]["networks"]["device"]["available"], 0)
        self.assertEqual(buckets[0]["networks"]["device"]["unknown"], days[1] - days[0])
        # A period whose only readings were discarded reports them without a value.
        dropped = summarize_buckets(states, {}, [(days[0], days[-1])], days, {"latency": [days[1] + 5]})
        self.assertEqual(dropped[1]["metrics"]["latency"], {"value": None, "count": 0, "discarded": 1})
        self.assertNotIn("latency", dropped[0]["metrics"])

    def test_daily_digest_respects_quiet_hours_and_removal(self):
        with patch("custom_components.ha_network_center.model.alert_rules.digest_store", return_value=MagicMock()):
            digests = DailyDigests(None, "example")
        rule = {"digest": True, "quiet_start": "22:00", "quiet_end": "07:00"}
        digests.record("area:a", "minutes", "2026-12-01")
        self.assertFalse(digests.roll({"area:a":rule}, "2026-12-02", time(2)))
        self.assertIn("area:a", digests.rows)
        recovery = {"area:a":{"bad-date":{}, "2026-12-01":{"minutes":2,"unexpected":True}},
                    "area:broken":None, "area:b":{"2026-12-02":[]}}
        digests.rows.clear()
        digests.restore(recovery)
        self.assertEqual(digests.rows, {"area:a":{"2026-12-01":{"minutes":2}}})
        self.assertFalse(digests.roll({}, "2026-12-02", time(8)))
        self.assertFalse(digests.rows)


class MeasuredValueTests(TestCase):
    """Measurements are read without attributes; their unit is the one declared now."""

    def test_the_current_unit_converts_a_reading_without_attributes(self):
        from custom_components.ha_network_center.history.network_quality import _measured_value
        bare = SimpleNamespace(state="1.5", attributes={})
        self.assertEqual(_measured_value("latency", bare, "s"), 1500)
        self.assertIsNone(_measured_value("latency", bare, None), "without a unit nothing is assumed")
        self.assertIsNone(_measured_value("latency", SimpleNamespace(state="unavailable", attributes={}), "ms"))
        labelled = SimpleNamespace(state="42", attributes={"unit_of_measurement": "ms"})
        self.assertEqual(_measured_value("latency", labelled, "s"), 42, "a recorded unit still wins")
