"""Alerts: who is told of what and when, silent hours, recipients out of reach, the Internet access."""

from __future__ import annotations

import json
import random
import re
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace as Obj
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from homeassistant.core import CoreState
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from custom_components.ha_network_center.alerts import alert_delivery, notifications
from custom_components.ha_network_center.alerts.absence_alerts import restore_episodes
from custom_components.ha_network_center.alerts.alert_messages import Item, Writer, escaped, plain
from custom_components.ha_network_center.alerts.alert_outages import (
    GIVE_UP_SECONDS, LOCAL, RETRY_SECONDS, Outage, Reach, decode_outage, decode_reach, from_former,
)
from custom_components.ha_network_center.model.alert_rules import DEFAULT_SCOPE
from custom_components.ha_network_center.alerts.alert_settings import ALERT_SETTINGS, AlertSettings, important_nodes
from custom_components.ha_network_center.alerts.delivery_log import DELIVERIES
from custom_components.ha_network_center.runtime.coordinator import Runtime
from custom_components.ha_network_center.model.health import evaluate
from custom_components.ha_network_center.model.models import Node, Observation, Source
from custom_components.ha_network_center.storage.stored_records import decode_former_alert, decode_notice, former_notice
from custom_components.ha_network_center.model.topology import Topology

ROUTER, SWITCH, NAS, PHONE, POINT = (UUID(int=number) for number in range(1, 6))
NAMES = {ROUTER: "Router", SWITCH: "Office switch", NAS: "NAS", PHONE: "Phone", POINT: "Cellar access point"}
# Noon, so that nothing crosses midnight by accident.
NOON = datetime(2026, 12, 24, 12, 0, tzinfo=UTC).timestamp()
MOBILE, TABLET = "notify.demo_phone", "notify.demo_tablet"


def tree():
    return Topology([
        Node(ROUTER, NAMES[ROUTER], node_type="router", is_root=True),
        Node(SWITCH, NAMES[SWITCH], node_type="switch", parent_id=ROUTER),
        Node(NAS, NAMES[NAS], parent_id=SWITCH, importance="critical"),
        Node(PHONE, NAMES[PHONE], parent_id=SWITCH),
        Node(POINT, NAMES[POINT], node_type="access_point", parent_id=ROUTER),
    ])


class Bench(IsolatedAsyncioTestCase):
    """A runtime whose clock, recipients and notifications are the test's."""

    def setUp(self):
        self.clock = NOON
        self.enterContext(patch.object(dt_util, "utcnow", side_effect=lambda: datetime.fromtimestamp(self.clock, UTC)))
        self.enterContext(patch.object(dt_util, "now", side_effect=lambda *_: datetime.fromtimestamp(self.clock, UTC)))
        self.sent: list[tuple[str, str, str]] = []
        self.away: set[str] = set()
        self.shown: dict[str, tuple[str, str]] = {}
        self.lines: list[tuple[str, str]] = []
        # Without an observer nothing says which failure explains the others.
        self.observer: UUID | None = None
        self.enterContext(patch.object(alert_delivery, "send_alert", side_effect=self.send))
        self.enterContext(patch.object(alert_delivery, "journal_committed", AsyncMock()))
        self.enterContext(patch.object(alert_delivery, "record_change", side_effect=lambda hass, entry, kind, **told: self.lines.append((kind, told["name"]))))
        notification = self.enterContext(patch.object(alert_delivery, "persistent_notification"))
        notification.async_create.side_effect = lambda hass, message, title, notification_id: self.shown.update({notification_id: (title, message)})
        notification.async_dismiss.side_effect = lambda hass, notification_id: self.shown.pop(notification_id, None)
        self.runtime = self.start()

    def start(self, saved=None, **options):
        with patch("custom_components.ha_network_center.storage.incident_journal.Store"):
            runtime = Runtime(MagicMock(), tree(), "entry", None)
        self.jobs = []
        runtime.hass.async_create_task = lambda job, *_: self.jobs.append(job) or Obj(done=lambda: True)
        runtime.absence_store = AsyncMock()
        runtime.absence_store.async_delay_save = MagicMock()
        runtime.absence_boot = 0
        runtime.apply_supervision_options(options, refresh=False)
        if saved is not None:
            runtime._restore_alerts(saved)
        runtime.alerts_ready = True
        return runtime

    def options(self, **options):
        self.runtime.apply_supervision_options(options, refresh=False)

    async def send(self, hass, target, title, text, purpose):
        if target in self.away:
            return False
        self.sent.append((target, title, text))
        return True

    async def tick(self, seconds=0, down=(), wan=None, **states):
        """Let time pass, then read everything once: ``down`` does not answer, the rest does."""
        self.clock += seconds
        runtime, now = self.runtime, self.clock
        observations = [Observation(str(key), "ping", key, Source.PING_ENTITY, now, now + 30, key not in down, observer_node_id=self.observer) for key in runtime.topology.nodes]
        runtime.health = evaluate(runtime.topology, observations, now=now, previous=runtime.health, grace_period=0, **states)
        runtime.wan = {"status": wan} if wan else None
        runtime.lan_summary = Obj(status="ok")
        runtime._advance_absences(now, observations)
        await self.deliver()

    async def deliver(self):
        for job in self.jobs:
            await job
        self.jobs.clear()

    async def through(self, seconds, step=10, **state):
        for _ in range(int(seconds // step)):
            await self.tick(step, **state)

    @property
    def open_text(self):
        return self.shown.get("ha_network_center_outages_entry")


class ImportantTests(Bench):
    async def test_the_backbone_and_the_critical_equipment_are_told_without_a_rule(self):
        self.assertEqual(important_nodes(self.runtime.topology), {ROUTER, SWITCH, NAS, POINT})
        self.options(alert_targets=[MOBILE])
        await self.tick(down={NAS, PHONE})
        await self.through(300, down={NAS, PHONE})
        self.assertEqual(self.sent, [], "the others of the same outage are waited for")
        await self.through(40, down={NAS, PHONE})
        self.assertEqual(self.sent, [(MOBILE, "NAS no longer answers", "Since 12:00 · under Office switch")])
        self.assertEqual(self.lines, [("absence_alert", "NAS")])
        self.assertEqual(self.shown, {}, "a phone that was told needs no copy in Home Assistant")
        await self.through(1920)
        self.assertEqual(self.sent[1:], [(MOBILE, "NAS answers again", "Away for 6 min, from 12:00 to 12:05")])
        self.assertEqual((self.lines[1:], self.runtime.outages), ([("absence_recovered", "NAS")], []))

    async def test_the_store_is_written_each_minute_only_while_an_absence_counts_towards_its_alert(self):
        self.options(alert_targets=[MOBILE])
        saves = self.runtime.absence_store.async_delay_save
        await self.tick(down={NAS})
        saves.reset_mock()
        await self.through(240, down={NAS})
        self.assertEqual(saves.call_count, 4, "the time it has lasted is kept for a restart, minute after minute")
        await self.through(120, down={NAS})
        self.assertEqual(len(self.sent), 1, "its alert left")
        saves.reset_mock()
        await self.through(3 * 3600, step=30, down={NAS})
        self.assertEqual(saves.call_count, 0, "nothing of it moves any more: hours of refreshes write nothing")
        write = self.runtime.absence_payload()[str(NAS)]
        self.assertEqual((write["started"], write["notified"]), (NOON, NOON + 300), "and what a restart needs was saved with the alert")
        await self.tick(30)
        self.assertEqual(saves.call_count, 1, "its return is written")

    async def test_an_equipment_whose_silence_is_normal_is_told_only_when_somebody_chose_it(self):
        for fields, told in (({"sleepy": True}, False), ({"sleepy": True, "expected_checkin_interval": 3600}, True), ({}, True)):
            with self.subTest(fields=fields):
                self.runtime.topology = Topology([Node(ROUTER, "Router", node_type="router", is_root=True),
                                                  Node(NAS, "NAS", parent_id=ROUTER, importance="critical", **fields)])
                self.assertEqual(NAS in important_nodes(self.runtime.topology), told)
                self.runtime._alert_nodes()
                self.assertEqual(self.runtime.alert_payload(self.runtime.topology.nodes[NAS])["alert"],
                                 {"minutes": 5 if told else 0, "targets": [], "reason": "important" if told else "sleeps"})
        self.runtime.topology = Topology([Node(ROUTER, "Router", node_type="router", is_root=True),
                                          Node(NAS, "NAS", parent_id=ROUTER, sleepy=True, absence_alert_minutes=1440)])
        self.runtime._alert_nodes()
        self.assertEqual(self.runtime.alert_payload(self.runtime.topology.nodes[NAS])["alert"]["minutes"], 1440)

    async def test_without_a_recipient_home_assistant_shows_what_is_down_and_what_came_back(self):
        await self.tick(down={NAS})
        await self.through(310, down={NAS})
        self.assertEqual((self.sent, self.open_text), ([], ("NAS no longer answers", "Since 12:00 · under Office switch")))
        await self.through(310, down={NAS, POINT})
        self.assertEqual(self.open_text[0], "2 devices no longer answer")
        await self.tick(10, down={POINT})
        self.assertEqual(self.open_text[0], "Cellar access point no longer answers", "one notification follows what is down")
        self.assertEqual(self.shown["ha_network_center_returns_entry"][0], "NAS answers again")
        await self.tick(10)
        self.assertIsNone(self.open_text)
        self.assertEqual(self.runtime.outages, [])

    async def test_what_home_assistant_shows_of_a_return_leaves_with_the_equipment(self):
        """A removed equipment is no longer named anywhere, the notification of its return included; another one's return stays."""
        await self.tick(down={NAS})
        await self.through(310, down={NAS})
        await self.tick(10)
        self.assertEqual(self.shown["ha_network_center_returns_entry"][0], "NAS answers again")
        self.runtime.forget_outages({str(key) for key in NAMES})
        self.assertIn("ha_network_center_returns_entry", self.shown, "everything it names is still there")
        self.runtime.forget_outages({str(key) for key in NAMES if key != PHONE})
        self.assertIn("ha_network_center_returns_entry", self.shown, "another equipment left: it names the NAS alone")
        self.runtime.forget_outages({str(key) for key in NAMES if key != NAS})
        self.assertEqual((self.shown, self.runtime.alert_returned), ({}, set()))

    async def test_equipment_that_stop_together_make_one_message(self):
        self.options(alert_targets=[MOBILE], outage_alert_minutes=1)
        await self.tick(down={NAS})
        await self.through(20, down={NAS, POINT})
        await self.through(90, down={NAS, POINT})
        self.assertEqual([title for _, title, _ in self.sent], ["2 devices no longer answer"])
        self.assertEqual(self.sent[0][2], "Since 12:00 · NAS, Cellar access point")
        await self.through(40)
        self.assertEqual(self.sent[1][1:], ("2 devices answer again", "From 12:00 to 12:02 · NAS, Cellar access point"))

    async def test_an_equipment_behind_a_failed_one_is_counted_and_not_told_apart(self):
        self.observer = ROUTER
        self.options(alert_targets=[MOBILE])
        await self.tick(down={SWITCH, NAS, PHONE})
        await self.through(340, down={SWITCH, NAS, PHONE})
        self.assertEqual(self.sent, [(MOBILE, "Office switch no longer answers", "Since 12:00 · under Router · devices behind it: 2")])

    async def test_a_rule_and_the_delay_of_the_record_win_over_the_default(self):
        cases = [({"outage_alert": False}, {}, set()),
                 ({}, {"individual_delay": True}, {ROUTER, SWITCH, POINT}),
                 ({}, {"absence_alert_minutes": 60}, {ROUTER, SWITCH, POINT, NAS})]
        for options, fields, covered in cases:
            self.runtime.topology = Topology([Node(node.node_id, node.name, parent_id=node.parent_id, is_root=node.is_root, node_type=node.node_type,
                                                   importance=node.importance, **(fields if node.node_id == NAS else {})) for node in tree().nodes.values()])
            self.options(**options)
            self.runtime._alert_nodes()
            self.assertEqual(set(self.runtime.covered), covered, (options, fields))
        self.assertEqual(self.runtime.alert_payload(self.runtime.topology.nodes[NAS]), {"alert": {"minutes": 60, "targets": [], "reason": "own"}})
        self.assertEqual(self.runtime.alert_payload(self.runtime.topology.nodes[ROUTER]), {"alert": {"minutes": 5, "targets": [], "reason": "important"}})
        self.assertEqual(self.runtime.alert_payload(self.runtime.topology.nodes[PHONE]), {})
        self.runtime.topology = tree()
        self.options(alert_targets=[MOBILE], alert_rules={f"device:{NAS}": {"minutes": 0}, f"device:{PHONE}": {"minutes": 20, "target": TABLET}, f"device:{POINT}": {"minutes": 7}})
        with patch.object(alert_delivery, "organization", return_value={}):
            self.runtime._alert_nodes()
        self.assertNotIn(NAS, self.runtime.covered, "a rule that says no alert is a rule")
        rows = {key: self.runtime.alert_payload(self.runtime.topology.nodes[key])["alert"] for key in (PHONE, POINT, SWITCH)}
        # A rule is named, so that the reader knows which one decides before opening anything.
        self.assertEqual(rows, {PHONE: {"minutes": 20, "targets": [TABLET], "reason": "rule", "rule": {"scope": f"device:{PHONE}", "name": "Phone"}},
                                POINT: {"minutes": 7, "targets": [MOBILE], "reason": "rule", "rule": {"scope": f"device:{POINT}", "name": NAMES[POINT]}},
                                SWITCH: {"minutes": 5, "targets": [MOBILE], "reason": "important"}})
        self.assertEqual(self.runtime.rule_scopes[SWITCH], DEFAULT_SCOPE)

    async def test_what_an_equipment_inherits_is_told_apart_from_its_own_delay(self):
        """What an empty delay follows, and how many equipment a rule decides for, in each case."""
        tree_ = tree()
        own = Topology([replace(node, individual_delay=True, absence_alert_minutes=1440) if node.node_id == NAS else node for node in tree_.nodes.values()])
        rooms = {NAS: "office", SWITCH: "office", PHONE: "office"}
        organized = patch.object(alert_delivery, "organization", side_effect=lambda hass, node, entry: {"area_id": rooms.get(node.node_id)})
        with organized:
            self.runtime.topology = own
            self.options()
            self.runtime._alert_nodes()
            self.assertEqual(self.runtime.alert_payload(own.nodes[NAS])["alert"], {"minutes": 1440, "targets": [], "reason": "own"})
            self.assertEqual(self.runtime.inherited_alert(NAS), (5, DEFAULT_SCOPE), "its own delay aside, it is an important equipment")
            self.assertEqual(self.runtime.inherited_alert(PHONE), (0, None))
            self.options(outage_alert=False)
            self.assertEqual(self.runtime.inherited_alert(NAS), (0, None))
            self.options(alert_rules={"area:office": {"minutes": 30}})
            self.assertEqual(self.runtime.inherited_alert(NAS), (30, "area:office"))
            self.assertEqual((self.runtime.ruled_by("area:office"), self.runtime.ruled_by(f"device:{PHONE}"), self.runtime.ruled_by("area:attic")), (2, 1, 0),
                             "an equipment with a delay of its own follows no rule, and a rule not written yet is counted as it would act")
            # A rule that asks for no absence alert silences an important equipment, and says which rule does.
            self.options(alert_rules={"area:office": {"minutes": 0}})
            self.runtime._alert_nodes()
            with patch.object(self.runtime, "scope_name", return_value="Office"):
                self.assertEqual(self.runtime.alert_payload(own.nodes[SWITCH])["alert"],
                                 {"minutes": 0, "targets": [], "reason": "rule", "rule": {"scope": "area:office", "name": "Office"}})
                self.assertEqual(self.runtime.alert_payload(own.nodes[PHONE]), {})
            self.assertEqual(self.runtime.inherited_alert(SWITCH), (0, "area:office"))

    async def test_an_absence_that_ends_without_a_return_tells_nobody(self):
        """A maintenance, a setting, an equipment removed: the alert goes with it."""
        self.options()
        await self.tick(down={NAS})
        await self.through(320, down={NAS})
        self.assertTrue(self.open_text)
        await self.tick(10, down={NAS}, global_maintenance=True)
        self.assertEqual((self.open_text, self.runtime.outages, len(self.lines)), (None, [], 1))
        await self.through(330, down={NAS})
        self.assertTrue(self.open_text)
        self.runtime.topology = Topology([node for node in tree().nodes.values() if node.node_id != NAS])
        self.runtime.forget_removed()
        self.assertEqual((self.open_text, self.runtime.outages), (None, []))
        self.runtime.topology = tree()

    async def test_a_pause_stops_the_alerts_in_progress(self):
        await self.tick(down={NAS})
        await self.through(320, down={NAS})
        self.runtime.publish_fields = MagicMock()
        self.options(supervision_enabled=False)
        self.assertEqual((self.open_text, self.runtime.outages), (None, []))


class SilentHoursTests(Bench):
    def setUp(self):
        super().setUp()
        self.clock = datetime(2026, 12, 23, 21, 40, tzinfo=UTC).timestamp()
        self.options(alert_targets=[MOBILE], alert_quiet_start="22:00", alert_quiet_end="07:00")

    async def test_one_message_follows_them_with_what_is_still_down(self):
        await self.tick(down={SWITCH})
        await self.through(340, down={SWITCH})
        self.assertEqual([title for _, title, _ in self.sent], ["Office switch no longer answers"])
        self.clock = datetime(2026, 12, 24, 2, 13, tzinfo=UTC).timestamp()
        await self.tick(down={SWITCH, POINT})
        await self.through(600, step=60, down={SWITCH, POINT, ROUTER} - {ROUTER})
        self.clock = datetime(2026, 12, 24, 5, 2, tzinfo=UTC).timestamp()
        await self.tick(down={POINT})
        await self.through(3600, step=60, down={POINT})
        self.assertEqual((len(self.sent), self.shown), (1, {}), "nothing at night, in Home Assistant either")
        self.clock = datetime(2026, 12, 24, 7, 0, tzinfo=UTC).timestamp()
        await self.tick(down={POINT})
        self.assertEqual(self.sent[1:], [(MOBILE, "This morning: Cellar access point no longer answers",
                                          "Cellar access point has not answered since 02:13.\nOffice switch has answered again since 05:02.")])
        await self.through(120, down={POINT})
        self.assertEqual(len(self.sent), 2, "said once")

    async def test_what_went_and_came_back_at_night_stays_in_the_journal(self):
        self.clock = datetime(2026, 12, 24, 3, 20, tzinfo=UTC).timestamp()
        await self.tick(down={NAS})
        await self.through(1200, step=60, down={NAS})
        await self.tick(10)
        self.clock = datetime(2026, 12, 24, 7, 1, tzinfo=UTC).timestamp()
        await self.through(120)
        self.assertEqual((self.sent, self.shown, self.runtime.outages), ([], {}, []))
        self.assertEqual([kind for kind, _ in self.lines], ["absence_alert", "absence_recovered"])

    async def test_the_internet_access_is_told_even_when_it_came_back_at_night(self):
        self.clock = datetime(2026, 12, 24, 2, 10, tzinfo=UTC).timestamp()
        await self.tick(wan="offline")
        await self.through(2100, step=60, wan="offline")
        await self.tick(wan="online")
        self.assertEqual(self.sent, [])
        self.clock = datetime(2026, 12, 24, 7, 0, tzinfo=UTC).timestamp()
        await self.tick(wan="online")
        self.assertEqual(self.sent, [(MOBILE, "This morning: Internet is back", "Down for 35 min, from 02:10 to 02:45.")])

    async def test_a_rule_keeps_its_own_silent_hours(self):
        self.options(alert_targets=[MOBILE], alert_quiet_start="22:00", alert_quiet_end="07:00",
                     alert_rules={f"device:{NAS}": {"minutes": 5, "quiet_start": "01:00", "quiet_end": "02:00"}})
        self.clock = datetime(2026, 12, 23, 23, 0, tzinfo=UTC).timestamp()
        with patch.object(alert_delivery, "organization", return_value={}):
            await self.tick(down={NAS, SWITCH})
            await self.tick(301, down={NAS})
            await self.through(60, down={NAS})
        self.assertEqual([title for _, title, _ in self.sent], ["NAS no longer answers"])
        self.assertEqual(AlertSettings.read({"alert_quiet_start": "22:00"}).quiet_start, None, "one hour alone is none")


class ReachTests(Bench):
    def setUp(self):
        super().setUp()
        self.options(alert_targets=[MOBILE, TABLET])

    async def test_an_outage_is_told_to_its_own_recipients_and_to_nobody_else(self):
        """A rule gives the phone a recipient of its own: what the common recipients are told is none of its business."""
        other = "notify.demo_watch"
        self.options(alert_targets=[MOBILE, TABLET], alert_rules={f"device:{PHONE}": {"minutes": 5, "target": other, "recovery": True}})
        with patch.object(alert_delivery, "organization", return_value={}):
            await self.tick(down={NAS, PHONE})
            await self.through(340, down={NAS, PHONE})
        self.assertEqual(sorted((target, title) for target, title, _ in self.sent),
                         [(MOBILE, "NAS no longer answers"), (TABLET, "NAS no longer answers"), (other, "Phone no longer answers")])
        with patch.object(alert_delivery, "organization", return_value={}):
            await self.through(60)
        self.assertEqual(sorted((target, title.split(" ")[0]) for target, title, _ in self.sent[3:]), [(MOBILE, "NAS"), (TABLET, "NAS"), (other, "Phone")],
                         "and each is told the return of what it was told")

    async def test_a_recipient_out_of_reach_is_tried_again_and_home_assistant_shows_the_alert(self):
        self.away = {MOBILE}
        await self.tick(down={NAS})
        await self.through(340, down={NAS})
        self.assertEqual([target for target, _, _ in self.sent], [TABLET], "one out of reach does not hold back the other")
        self.assertEqual(self.open_text, ("NAS no longer answers", "Since 12:00 · under Office switch"))
        self.assertEqual(self.runtime.alerts_unreached, [{"target": MOBILE, "since": self.runtime.reaches[MOBILE].since, "count": 1}])
        await self.through(40, down={NAS})
        self.assertEqual(self.runtime.reaches[MOBILE].failures, 1)
        await self.through(30, down={NAS})
        self.assertEqual(self.runtime.reaches[MOBILE].failures, 2, "tried again after a minute, then after five")
        self.assertEqual(RETRY_SECONDS, (60, 300, 900, 3600), "then after a quarter of an hour, then every hour")
        for failures, wait in ((3, 900), (4, 3600), (9, 3600)):
            reach = Reach(self.clock, failures=failures - 1)
            reach.failed_at(self.clock)
            self.assertEqual((reach.failures, reach.next - self.clock), (failures, wait))
        self.away = set()
        await self.through(310, down={NAS})
        self.assertEqual(self.sent[-1], (MOBILE, "NAS no longer answers", "Since 12:00 · under Office switch · sent late"))
        self.assertEqual((self.open_text, self.runtime.reaches, self.runtime.alerts_unreached), (None, {}, []))
        self.assertEqual(len(self.sent), 2, "whoever knew is not told again")

    async def test_an_absence_over_before_it_could_be_told_makes_one_message(self):
        self.away = {MOBILE}
        await self.tick(down={NAS})
        await self.through(340, down={NAS})
        await self.through(1900)
        self.assertEqual([title for target, title, _ in self.sent], ["NAS no longer answers", "NAS answers again"])
        self.assertEqual(self.shown["ha_network_center_returns_entry"][0], "NAS answers again")
        self.away = set()
        await self.through(3700, step=60)
        self.assertEqual(self.sent[-1], (MOBILE, "NAS was away for 6 min", "From 12:00 to 12:05 · sent late"))
        self.assertEqual(self.runtime.outages, [])

    async def test_an_alert_is_given_up_after_a_day(self):
        self.away = {MOBILE, TABLET}
        await self.tick(down={NAS})
        await self.through(340, down={NAS})
        await self.tick(10)
        attempts = self.runtime.reaches[MOBILE].failures
        self.assertEqual(attempts, 1)
        await self.through(GIVE_UP_SECONDS + 3600, step=600)
        self.assertEqual((self.runtime.outages, self.runtime.reaches), ([], {}))
        self.away = set()
        await self.through(7200, step=600)
        self.assertEqual(self.sent, [])

    async def test_a_restart_keeps_what_is_left_to_tell_and_never_sends_twice(self):
        self.away = {MOBILE}
        await self.tick(down={NAS})
        await self.through(340, down={NAS})
        saved = self.runtime.absence_payload()
        # The process stopped while the phone was being written to: it may have the message.
        for outage in saved["outages"]:
            outage["sending"] = [MOBILE]
        self.sent.clear()
        self.shown.clear()
        self.away = set()
        episodes = self.runtime.absences
        self.runtime = self.start({**saved, "outages": [*saved["outages"], {"node": str(NAS)}, 5]}, alert_targets=[MOBILE, TABLET])
        self.assertEqual(len(self.runtime.outages), 1)
        self.runtime.absences = episodes
        await self.through(60, down={NAS})
        self.assertEqual((self.sent, self.open_text is not None), ([], True), "Home Assistant shows what may not have arrived")

    async def test_a_store_that_cannot_be_written_holds_no_alert_back(self):
        self.runtime.absence_store.async_save.side_effect = OSError
        with self.assertLogs(alert_delivery._LOGGER, "WARNING") as logs:
            await self.tick(down={NAS})
            await self.through(400, down={NAS})
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(len([line for line in logs.output if "without being saved" in line]), 1, "said once, not at every tick")
        self.runtime.absence_store.async_save.side_effect = None
        await self.tick(10)
        self.assertFalse(self.runtime.alert_store_failed)

    async def test_whatever_a_platform_raises_is_told_by_its_type_only(self):
        with (patch.object(alert_delivery, "send_alert", side_effect=ValueError("notify.private_phone rejected")),
              self.assertLogs(alert_delivery._LOGGER, "WARNING") as logs):
            await self.tick(down={NAS})
            await self.through(340, down={NAS})
        self.assertIn("error=ValueError", logs.output[0])
        self.assertNotIn("private_phone", "".join(logs.output))
        self.assertTrue(self.open_text)

    async def test_an_unload_lets_the_message_in_flight_finish_and_keeps_the_rest(self):
        async def closing(*_args):
            self.runtime.delivery_closing = True
            return True

        await self.tick(down={NAS})
        with patch.object(alert_delivery, "send_alert", side_effect=closing) as send:
            await self.through(340, down={NAS})
        self.assertEqual(send.await_count, 1)
        self.assertEqual(len(self.runtime.outages[0].told & {MOBILE, TABLET}), 1)
        self.runtime.schedule_delivery()
        self.assertEqual(self.jobs, [], "nothing new is started once the unload began")

    async def test_what_home_assistant_shows_leaves_at_an_unload_and_comes_back_if_it_still_holds(self):
        self.options(alert_targets=[])
        await self.through(400, down={SWITCH, NAS})
        shown = self.open_text
        self.assertIsNotNone(shown)
        self.runtime.hide_outages()
        self.assertIsNone(self.open_text, "nobody follows it any more")
        saved = json.loads(json.dumps(self.runtime.absence_payload()))
        for down, expected in (((SWITCH, NAS), shown), ((), None)):
            self.runtime = self.start(saved)
            self.runtime.absences = restore_episodes(saved, self.runtime.topology, self.runtime._alert_nodes())
            await self.through(60, down=down)
            self.assertEqual(self.open_text, expected)
            self.runtime.hide_outages()

    async def test_nothing_is_delivered_before_home_assistant_has_started(self):
        """A line waits for Recorder, which waits for the start: written during it, it would hold the whole start."""
        for state in (CoreState.not_running, CoreState.starting):
            self.runtime.hass.state = state
            await self.through(340, down={NAS})
            self.assertEqual((self.lines, self.sent, self.shown), ([], [], {}), state)
        self.assertEqual(len(self.runtime.outages), 1, "what a start finds is kept")
        self.runtime.hass.state = CoreState.running
        self.runtime.schedule_delivery()
        await self.deliver()
        self.assertEqual(self.lines, [("absence_alert", NAMES[NAS])])
        self.assertEqual({target for target, _, _ in self.sent}, {MOBILE, TABLET}, "and told once Home Assistant has started")


class HistoryTests(Bench):
    """Random histories with fixed seeds: whatever happens, nobody is left believing that something is still down."""

    async def history(self, seed):
        chance = random.Random(seed)
        options = {"alert_targets": [MOBILE, TABLET][:chance.choice([1, 2])], "outage_alert_minutes": chance.choice([1, 5]),
                   **({"alert_quiet_start": "13:00", "alert_quiet_end": "14:00"} if chance.random() < .6 else {})}
        self.observer = chance.choice([None, ROUTER])
        self.options(**options)
        down, wan, known = set(), "online", self.runtime.uplinks.known
        for _ in range(40):
            event = chance.random()
            if event < .3:
                down ^= {chance.choice([SWITCH, NAS, POINT])}
            elif event < .4:
                wan = chance.choice(["online", "offline", "unknown"])
            elif event < .5:
                self.away ^= {chance.choice([MOBILE, TABLET])}
            elif event < .6:
                # The integration is reloaded: what Home Assistant shows meanwhile is not lost with a restart.
                self.runtime.hide_outages()
                saved = json.loads(json.dumps(self.runtime.absence_payload()))
                self.runtime = self.start(saved, **options)
                self.runtime.absences = restore_episodes(saved, self.runtime.topology, self.runtime._alert_nodes())
                # A stop can come before the time a cable was found is read: only what is known of each cable is kept.
                self.runtime.uplinks.known = known
            elif event < .75:
                point = chance.choice([POINT, ROUTER])
                known[point] = None if known.get(point) else self.clock - 600
                if known[point] is None and chance.random() < .7:
                    self.runtime.uplinks.found[point] = self.clock - 60
            await self.through(chance.choice([30, 120, 600]), step=30, down=down, wan=wan)
        self.away.clear()
        known.update(dict.fromkeys(known))
        await self.through(3 * 3600, step=60, wan="online")

    async def test_every_beginning_told_is_followed_by_its_end(self):
        name = "|".join(map(re.escape, NAMES.values()))
        told = re.compile(rf"(?P<down>({name})(?= no longer answers| has not answered))|(?P<up>({name})(?= answers again| has answered again| was away))"
                          rf"|(?P<lost>({name})(?= lost its cable| has gone on by Wi-Fi))|(?P<found>({name})(?= is on its cable| has been on its cable| was without its cable))")
        cables = 0
        for seed in range(12):
            with self.subTest(seed=seed):
                self.sent.clear()
                self.shown.clear()
                self.runtime = self.start()
                await self.history(seed)
                self.assertEqual((self.runtime.outages, self.open_text, self.runtime.alerts_unreached), ([], None, []))
                believed = {}
                for target, title, text in self.sent:
                    # Names behind one time they share, under a title that counts them.
                    if (together := re.match(r"(Since|From) .* · (.*)", text)) and re.match(r"(?:.*: )?\d+ devices", title):
                        believed |= {(target, each): together[1] == "Since" for each in together[2].split(", ")}
                    believed |= {(target, match["down"] or match["up"]): bool(match["down"]) for match in told.finditer(f"{title}\n{text}") if match["down"] or match["up"]}
                    believed |= {(target, match["lost"] or match["found"], "cable"): bool(match["lost"]) for match in told.finditer(f"{title}\n{text}") if match["lost"] or match["found"]}
                self.assertTrue(believed)
                cables += sum(len(key) == 3 for key in believed)
                self.assertFalse([key for key, is_down in believed.items() if is_down])
        self.assertGreater(cables, 12, "the lost cables are told in these histories too")


class InternetTests(Bench):
    async def test_an_outage_is_told_during_then_after_with_what_happened_meanwhile(self):
        self.options(alert_targets=[MOBILE])
        await self.tick(wan="online")
        await self.through(110, wan="offline")
        self.assertEqual(self.runtime.outages, [], "shorter than the delay")
        await self.through(60, wan="offline")
        self.assertEqual(self.sent, [(MOBILE, "Internet is down", "Since 12:00. The home network works.")])
        await self.through(600, wan="offline")
        await self.through(400, wan="offline", down={NAS})
        self.assertEqual(self.sent[1][1], "NAS no longer answers")
        self.assertEqual(len(self.sent), 2, "nothing is repeated while the access is down")
        await self.through(60, wan="online", down={NAS})
        self.assertEqual(self.sent[2:], [(MOBILE, "Internet is back", "Down for 20 min, from 12:00 to 12:19.\nMeanwhile:\nNAS has not answered since 12:13.")])
        await self.through(60, wan="online")
        self.assertEqual([title for _, title, _ in self.sent[3:]], ["NAS answers again"])
        self.assertEqual(self.runtime.outages, [])

    async def test_what_was_told_without_the_access_is_followed_by_its_end_even_at_night(self):
        self.options(alert_targets=[MOBILE], alert_quiet_start="12:20", alert_quiet_end="13:00")
        await self.through(200, wan="offline")
        await self.through(400, wan="offline", down={NAS})
        self.assertEqual([title for _, title, _ in self.sent], ["Internet is down", "NAS no longer answers"])
        await self.through(900, wan="offline", down={NAS})
        # Back during the silent hours, with the access: the phone may well know of the beginning.
        await self.through(1200, wan="online")
        self.assertEqual(len(self.sent), 2)
        await self.through(1200, wan="online")
        self.assertEqual(len(self.sent), 3)
        self.assertIn("NAS was away for", self.sent[2][2])
        self.assertEqual(self.runtime.outages, [])

    async def test_a_short_cut_an_unknown_state_and_a_setting_tell_nothing(self):
        self.options(alert_targets=[MOBILE], internet_alert_minutes=5)
        await self.through(200, wan="offline")
        await self.tick(10, wan="unknown")
        self.assertIsNotNone(self.runtime.internet_since, "an unknown state proves neither")
        await self.through(60, wan="online")
        self.assertEqual((self.sent, self.runtime.internet_since), ([], None))
        await self.through(400, wan="offline")
        self.assertEqual(len(self.sent), 1)
        self.options(alert_targets=[MOBILE], internet_alert=False)
        await self.through(60, wan="online")
        self.assertEqual((len(self.sent), self.runtime.outages), (1, []))
        await self.through(1200, step=60, wan="not_configured")
        self.assertEqual(len(self.sent), 1)

    async def test_home_assistant_alone_shows_it_then_its_end(self):
        await self.through(200, wan="offline")
        self.assertEqual(self.open_text[0], "Internet is down")
        await self.tick(10, wan="online")
        self.assertIsNone(self.open_text)
        self.assertEqual(self.shown["ha_network_center_returns_entry"][0], "Internet is back")


class CableTests(Bench):
    """An access point that goes on by Wi-Fi without its cable is told like an important equipment that no longer answers."""

    async def lose(self, node=POINT):
        """What the refresh found: the cable was lost ten minutes before it counts."""
        self.runtime.uplinks.known[node] = self.clock - 600

    async def find(self, node=POINT):
        self.runtime.uplinks.known[node] = None
        self.runtime.uplinks.found[node] = self.clock - 600

    async def test_its_loss_and_its_return_are_told_once_each_to_the_common_recipients(self):
        self.options(alert_targets=[MOBILE])
        await self.tick()
        await self.lose()
        await self.through(1200)
        self.assertEqual(self.sent, [(MOBILE, "Cellar access point lost its cable", "On Wi-Fi since 11:50. It works, often more slowly.")])
        await self.find()
        await self.through(600)
        self.assertEqual(self.sent[1:], [(MOBILE, "Cellar access point is on its cable again", "Without its cable for 20 min, from 11:50 to 12:10")])
        self.assertEqual((self.runtime.outages, self.runtime.uplinks.found, self.lines), ([], {}, []), "the Journal lines are the refresh's own")

    async def test_an_absence_and_a_lost_cable_of_one_access_point_are_two_things(self):
        self.options(alert_targets=[MOBILE])
        await self.lose()
        await self.through(60)
        await self.through(360, down={POINT})
        self.assertEqual([title for _, title, _ in self.sent], ["Cellar access point lost its cable", "Cellar access point no longer answers"])
        await self.through(60)
        self.assertEqual([title for _, title, _ in self.sent][2:], ["Cellar access point answers again"])
        self.assertEqual([outage.what for outage in self.runtime.outages], ["uplink"])

    async def test_home_assistant_shows_it_without_a_recipient_and_a_message_can_hold_both(self):
        await self.lose()
        await self.lose(ROUTER)
        await self.through(60)
        self.assertEqual(self.open_text, ("2 network changes", "Cellar access point has gone on by Wi-Fi without its cable since 11:50.  \n"
                                          "Router has gone on by Wi-Fi without its cable since 11:50."))
        await self.through(400, down={NAS})
        self.assertEqual(self.open_text[0], "NAS no longer answers", "what does not answer comes first")
        await self.find()
        await self.through(60, down={NAS})
        self.assertEqual(self.shown["ha_network_center_returns_entry"][0], "Cellar access point is on its cable again")
        self.assertNotIn("Cellar", self.open_text[1])

    async def test_nobody_is_told_of_one_that_is_not_followed(self):
        self.options(alert_targets=[MOBILE])
        await self.lose()
        await self.through(120, maintenance={POINT})
        self.options(alert_targets=[MOBILE], outage_alert=False)
        await self.through(120)
        self.assertEqual((self.sent, self.runtime.outages), ([], []))
        # Followed again while the cable is still missing: it is told then.
        self.options(alert_targets=[MOBILE])
        await self.through(60)
        self.assertEqual(len(self.sent), 1)
        # Under maintenance meanwhile, then back on its cable: nobody waits for a return.
        await self.through(60, maintenance={POINT})
        await self.find()
        await self.through(60)
        self.assertEqual((len(self.sent), self.runtime.outages), (1, []))

    async def test_its_return_is_told_where_that_of_an_absence_would_be(self):
        for told, expected in ((False, 1), (True, 2)):
            self.sent.clear()
            self.options(alert_targets=[MOBILE], alert_rules={f"device:{POINT}": {"minutes": 5, "recovery": told}})
            await self.lose()
            await self.through(60)
            self.assertEqual(len(self.sent), 1)
            await self.find()
            await self.through(120)
            self.assertEqual((len(self.sent), self.runtime.outages), (expected, []))

    async def test_a_cable_found_as_its_maintenance_begins_ends_without_a_return(self):
        """Both come in the same refresh, as when the alert of the important equipment is turned off then."""
        for ending in ({"maintenance": {POINT}}, {}):
            self.sent.clear()
            self.options(alert_targets=[MOBILE])
            await self.lose()
            await self.through(60)
            self.assertEqual(len(self.sent), 1)
            if not ending:
                self.options(alert_targets=[MOBILE], outage_alert=False)
            await self.find()
            await self.through(120, **ending)
            await self.through(120)
            self.assertEqual((len(self.sent), self.runtime.outages), (1, []))

    async def test_a_cable_that_is_no_longer_declared_ends_without_a_return(self):
        self.options(alert_targets=[MOBILE])
        await self.lose()
        await self.through(60)
        self.runtime.uplinks.keep(())
        await self.through(60)
        self.assertEqual((len(self.sent), self.runtime.outages), (1, []))

    async def test_a_restart_tells_nothing_again(self):
        self.options(alert_targets=[MOBILE])
        await self.lose()
        await self.through(60)
        saved, known = json.loads(json.dumps(self.runtime.absence_payload())), dict(self.runtime.uplinks.known)
        self.runtime = self.start(saved, alert_targets=[MOBILE])
        self.runtime.uplinks.known.update(known)
        await self.through(120)
        self.assertEqual(len(self.sent), 1)
        await self.find()
        await self.through(60)
        self.assertEqual(len(self.sent), 2)

    async def test_a_cable_found_before_anybody_could_be_told_makes_one_message(self):
        self.options(alert_targets=[MOBILE])
        self.away = {MOBILE}
        await self.lose()
        await self.through(60)
        await self.find()
        self.away.clear()
        await self.through(120)
        self.assertEqual([title for _, title, _ in self.sent], ["Cellar access point was without its cable for 1 min"])


class NoticeTests(Bench):
    """The notifications already written: summaries and reconnections of a rule, address alerts."""

    async def test_each_goes_to_its_recipients_and_is_tried_again(self):
        self.options(alert_targets=[MOBILE], alert_rules={"area:hall": {"minutes": 5, "target": TABLET}, "label:cams": {"minutes": 5}})
        self.away = {TABLET}
        self.runtime._deliver_group("area:hall", "hall", "Hall", "Connected")
        self.runtime._deliver_group("label:cams", "cams", "Cameras", "Summary")
        await self.deliver()
        self.assertEqual(self.sent, [(MOBILE, "Cameras", "Summary")])
        self.assertEqual(self.shown, {"hall": ("Hall", "Connected")}, "shown as soon as its recipient is out of reach")
        self.away = set()
        self.clock += RETRY_SECONDS[0] + 1
        self.runtime.schedule_delivery(self.clock)
        await self.deliver()
        self.assertEqual((self.sent[-1], self.runtime.pending_notices), ((TABLET, "Hall", "Connected"), {}))

    async def test_one_that_is_not_due_stays_held_while_another_one_leaves(self):
        """A notification waiting for its next attempt, or for the end of the silent hours, left with whatever was sent meanwhile."""
        self.options(alert_targets=[MOBILE], alert_rules={"area:hall": {"minutes": 5, "target": TABLET}})
        self.away = {TABLET}
        self.runtime._deliver_group("area:hall", "hall", "Hall", "Connected")
        await self.deliver()
        self.assertEqual((self.sent, self.runtime.reaches[TABLET].failures), ([], 1))
        # The tablet is there again, but its next attempt is a minute away: another notification, due now, does not bring it along.
        self.away = set()
        self.clock += 5
        self.runtime.queue_notification("address", "Media box", "192.0.2.8 → 192.0.2.9", "address", "address")
        await self.deliver()
        self.assertEqual(self.sent, [(MOBILE, "Media box", "192.0.2.8 → 192.0.2.9")])
        self.assertEqual([notice["title"] for notice in self.runtime.pending_notices.values()], ["Hall"])
        # Held by the silent hours, one waits the same way while one that is not held leaves.
        with patch.object(self.runtime, "_quiet", side_effect=lambda origin: origin == "address"):
            self.runtime.queue_notification("second", "Printer", "192.0.2.3 → 192.0.2.4", "address", "address")
            self.clock += RETRY_SECONDS[0] + 1
            self.runtime.schedule_delivery(self.clock)
            await self.deliver()
        self.assertEqual(self.sent[1:], [(TABLET, "Hall", "Connected")])
        self.assertEqual([notice["title"] for notice in self.runtime.pending_notices.values()], ["Printer"])

    async def test_a_recipient_reached_at_last_leaves_the_failures_of_its_notification(self):
        self.options(alert_targets=[MOBILE, TABLET])
        self.away = {MOBILE, TABLET}
        self.runtime.queue_notification("week", "Your week", "Text", "week")
        await self.deliver()
        notice = next(iter(self.runtime.pending_notices.values()))
        self.assertEqual((sorted(notice["failed"]), notice["told"], list(self.shown)), ([MOBILE, TABLET], [], ["week"]))
        # One of the two answers again: it has the notification and is no longer one that failed, while the other still is.
        self.away = {TABLET}
        self.clock += RETRY_SECONDS[0] + 1
        self.runtime.schedule_delivery(self.clock)
        await self.deliver()
        self.assertEqual((notice["failed"], notice["told"], self.sent), ([TABLET], [MOBILE], [(MOBILE, "Your week", "Text")]))
        self.away = set()
        self.clock += RETRY_SECONDS[1] + 1
        self.runtime.schedule_delivery(self.clock)
        await self.deliver()
        self.assertEqual((self.sent[-1], self.runtime.pending_notices), ((TABLET, "Your week", "Text"), {}))

    async def test_one_written_while_its_recipient_is_out_of_reach_is_shown_at_once(self):
        """Home Assistant shows meanwhile what a recipient out of reach has not got: also what is written between two attempts."""
        self.options(alert_targets=[MOBILE])
        self.away = {MOBILE}
        self.runtime.queue_notification("first", "First", "Text", "address", "address")
        await self.deliver()
        self.assertEqual(list(self.shown), ["first"])
        self.clock += 5
        self.runtime.queue_notification("second", "Second", "Text", "address", "address")
        await self.deliver()
        self.assertEqual((list(self.shown), self.sent, self.runtime.reaches[MOBILE].failures), (["first", "second"], [], 1),
                         "shown without waiting for the next attempt, and without another one")
        with patch.object(self.runtime, "_quiet", return_value=True):
            self.runtime.queue_notification("third", "Third", "Text", "address", "address")
            self.runtime.schedule_delivery(self.clock)
            await self.deliver()
        self.assertNotIn("third", self.shown, "the silent hours hold it, in Home Assistant too")
        self.away = set()
        self.clock += RETRY_SECONDS[0] + 1
        self.runtime.schedule_delivery(self.clock)
        await self.deliver()
        self.assertEqual(([title for _, title, _ in self.sent], self.runtime.pending_notices), (["First", "Second", "Third"], {}))

    async def test_a_name_writes_no_markdown_in_what_home_assistant_shows(self):
        """The name of a room, of a label or of an equipment is typed by somebody: shown by Home Assistant, it is text and never a link."""
        name = "[Hall](https://example.invalid) **now** <b>_x_</b>"
        self.options(alert_targets=[MOBILE], alert_rules={"area:hall": {"minutes": 5, "target": TABLET}})
        self.away = {TABLET, MOBILE}
        self.runtime._deliver_group("area:hall", "hall", "Printer", f"Connected · {name}")
        self.runtime.queue_notification("address", "Media box", f"192.0.2.8 → 192.0.2.9 · {name}", "address", "address")
        self.runtime.queue_notification("week", "Your week", f"One line\n{name}", "week")
        await self.deliver()
        expected = "\\[Hall\\]\\(https://example.invalid\\) \\*\\*now\\*\\* \\<b\\>\\_x\\_\\</b\\>"
        self.assertEqual(self.shown, {"hall": ("Printer", f"Connected · {expected}"), "address": ("Media box", f"192.0.2.8 → 192.0.2.9 · {expected}"),
                                      "week": ("Your week", f"One line  \n{expected}")})
        # A recipient gets the text as it is: its own application decides how to show it.
        self.away = set()
        self.clock += RETRY_SECONDS[0] + 1
        self.runtime.schedule_delivery(self.clock)
        await self.deliver()
        self.assertIn((TABLET, "Printer", f"Connected · {name}"), self.sent)

    async def test_without_internet_it_waits_and_home_assistant_shows_it(self):
        self.options(alert_targets=[MOBILE])
        self.runtime.wan = {"status": "offline"}
        self.runtime.queue_notification("address", "Media box", "192.0.2.8 → 192.0.2.9", "address", "address")
        await self.deliver()
        self.assertEqual((self.sent, list(self.shown)), ([], ["address"]))
        self.runtime.schedule_delivery(self.clock)
        self.assertEqual(self.jobs, [], "nothing to do until the access is back")
        self.runtime.wan = {"status": "online"}
        self.runtime.schedule_delivery(self.clock)
        await self.deliver()
        self.assertEqual(self.sent, [(MOBILE, "Media box", "192.0.2.8 → 192.0.2.9")])

    async def test_one_held_by_the_silent_hours_is_written_at_once(self):
        self.options(alert_targets=[MOBILE])
        self.runtime.absence_store.async_delay_save.reset_mock()
        with patch.object(self.runtime, "_quiet", return_value=True):
            self.runtime.queue_notification("week", "Your week", "Text", "week")
        self.assertEqual(self.jobs, [], "nothing leaves now")
        write, _delay = self.runtime.absence_store.async_delay_save.call_args.args
        self.assertEqual([notice["title"] for notice in write()["notices"].values()], ["Your week"])

    async def test_it_survives_a_restart_and_is_given_up_after_a_day(self):
        self.options(alert_targets=[MOBILE])
        self.away = {MOBILE}
        self.runtime.queue_notification("id", "Title", "Text")
        await self.deliver()
        saved = self.runtime.absence_payload()
        notice = next(iter(saved["notices"].values()))
        self.assertEqual(decode_notice(notice), notice)
        for broken in ({**notice, "at": "soon"}, {**notice, "purpose": "x"}, {**notice, "told": [3]}, {**notice, "title": None}, [], None):
            self.assertIsNone(decode_notice(broken), broken)
        uncertain = decode_notice({**notice, "failed": [], "sending": [MOBILE]})
        self.assertEqual((uncertain["told"], uncertain["failed"], uncertain["sending"]), ([MOBILE], [MOBILE], []))
        self.shown.clear()
        self.runtime = self.start({"notices": {"a": {**notice, "failed": [], "shown": False, "sending": [MOBILE]}, "b": 5}}, alert_targets=[MOBILE])
        self.away = set()
        self.runtime.schedule_delivery(self.clock)
        await self.deliver()
        self.assertEqual((self.sent, list(self.shown), self.runtime.pending_notices), ([], ["id"], {}), "it may have arrived: shown, not sent twice")
        self.runtime.queue_notification("late", "Title", "Text")
        self.jobs.pop().close()
        self.clock += GIVE_UP_SECONDS
        self.runtime.schedule_delivery(self.clock)
        await self.deliver()
        self.assertEqual((self.sent, self.runtime.pending_notices), ([], {}))


class FormerQueueTests(Bench):
    """What a version before 2026.12.3.13 had queued is still told."""

    async def test_alerts_returns_and_notifications_are_taken_over(self):
        at = "2026-12-24T11:58:00+00:00"
        absence = {"node": str(NAS), "elapsed": None, "at": at, "source": "ping", "minutes": 5, "phase": "ready", "target": MOBILE, "recovery": True, "quiet": False, "origin": None}
        group = {"kind": "group", "notification_id": "g", "title": "Hall", "message": "Connected", "at": at, "phase": "ready", "target": None, "origin": "area:hall"}
        ids = {str(NAS)}
        self.assertEqual(decode_former_alert(absence, ids)["node"], str(NAS))
        for broken in ({**absence, "node": "gone"}, {**absence, "minutes": -1}, {**absence, "quiet": "no"}, {**absence, "phase": "x"}, {**group, "purpose": "x"}, 5, None):
            self.assertIsNone(decode_former_alert(broken, ids), broken)
        outage = from_former("token", decode_former_alert(absence, ids))
        self.assertEqual((outage.lines, outage.until, NOON - outage.since), ({"token": "absence_alert"}, None, 420.0))
        self.assertEqual(from_former("t", {**absence, "phase": "sending"}).told, {MOBILE})
        back = from_former("t", decode_former_alert({**absence, "elapsed": 600.0}, ids))
        self.assertEqual((back.until - back.since, back.told, back.lines), (600.0, {MOBILE}, {"t": "absence_recovered"}))
        self.assertEqual(former_notice({**group, "phase": "sending", "target": MOBILE})["told"], [MOBILE])
        self.runtime = self.start({"pending": {"a": {**absence, "elapsed": 600.0}, "g": group, "x": 1}}, alert_targets=[MOBILE], alert_rules={"area:hall": {"minutes": 0}})
        await self.through(60)
        self.assertEqual({title for _, title, _ in self.sent}, {"NAS answers again", "Hall"})

    async def test_a_return_whose_alert_an_earlier_version_told_is_told(self):
        self.options(alert_targets=[MOBILE])
        await self.tick(down={NAS})
        await self.through(340, down={NAS})
        self.runtime.outages.clear()
        await self.through(60)
        self.assertEqual(self.sent[-1][1], "NAS answers again")


class StoredTests(TestCase):
    def test_an_outage_is_read_field_by_field(self):
        outage = Outage(str(NAS), None, 10.0, 20.0, lines={"a": "absence_alert"}, told={MOBILE}, failed={TABLET}, held=True)
        self.assertEqual(decode_outage(outage.stored(), {str(NAS)}), outage)
        self.assertIsNone(decode_outage(outage.stored(), ()), "an equipment that is gone")
        self.assertIsNotNone(decode_outage(Outage(None, "internet", 1.0, 2.0).stored(), ()))
        for field, value in (("since", "x"), ("at", float("nan")), ("until", 10 ** 400), ("since", 9e11), ("lines", {"a": "x"}), ("told", "x"), ("held", 1), ("origin", 3), ("node", 5)):
            self.assertIsNone(decode_outage({**outage.stored(), field: value}, {str(NAS)}), field)
        cable = Outage(str(NAS), None, 10.0, 20.0, what="uplink")
        self.assertEqual(decode_outage(cable.stored(), {str(NAS)}), cable)
        self.assertEqual(decode_outage({key: value for key, value in cable.stored().items() if key != "what"}, {str(NAS)}).what, "absence", "stored by an earlier version")
        for value in ("x", None, 3, ["uplink"], {}):
            self.assertIsNone(decode_outage({**cable.stored(), "what": value}, {str(NAS)}), value)
        self.assertIsNone(decode_outage({**cable.stored(), "node": None}, {str(NAS)}), "the Internet access has no cable to lose")
        # The source of an outage is kept as written; one stored without it, or with an empty one, is the supervision's.
        told = Outage(str(NAS), None, 10.0, 20.0, "ping")
        self.assertEqual(decode_outage(told.stored(), {str(NAS)}).source, "ping")
        for stored in ({key: value for key, value in told.stored().items() if key != "source"}, {**told.stored(), "source": ""}):
            self.assertEqual(decode_outage(stored, {str(NAS)}).source, "supervision")
        self.assertIsNone(decode_outage({**told.stored(), "source": 3}, {str(NAS)}))
        self.assertEqual(decode_reach(Reach(1.0, 2, 3.0).stored()), Reach(1.0, 2, 3.0))
        for broken in (None, {}, {"since": 1, "next": 2}, {"since": 1, "next": 2, "failures": True}, {"since": "x", "next": 2, "failures": 1}):
            self.assertIsNone(decode_reach(broken), broken)

    def test_the_settings_read_as_their_default_when_damaged(self):
        self.assertEqual(AlertSettings.read({}), AlertSettings())
        self.assertEqual(AlertSettings.read(dict.fromkeys(ALERT_SETTINGS, 10 ** 400)), AlertSettings())
        found = AlertSettings.read({"alert_targets": [MOBILE, MOBILE, "light.x", 3], "alert_quiet_start": "22:00", "alert_quiet_end": "25:00",
                                    "outage_alert": False, "outage_alert_minutes": 1441, "internet_alert_minutes": 9, "alerts_local_accepted": True})
        self.assertEqual(found, AlertSettings(targets=(MOBILE,), outage=False, internet_minutes=9, accepted=True))


class MessageTests(TestCase):
    def setUp(self):
        self.write = Writer({}).compose

    def test_what_a_message_says(self):
        down = Item("down", "NAS", NOON - 600, parent="Switch\nInjected", behind=0)
        self.assertEqual(self.write([down], NOON), ("NAS no longer answers", "Since 11:50 · under Switch Injected"))
        self.assertEqual(self.write([Item("was", "NAS", NOON - 7500, NOON - 60)], NOON), ("NAS was away for 2 h 04 min", "From 09:55 to 11:59"))
        self.assertEqual(self.write([Item("back", "NAS", NOON - 200000, NOON)], NOON)[1], "Away for 2 d 7 h, from 12-22 04:26 to 12:00")
        self.assertEqual(self.write([down, Item("back", "Router", NOON - 900, NOON - 60)], NOON, late=True),
                         ("NAS no longer answers", "NAS has not answered since 11:50.\nRouter has answered again since 11:59.\n(sent late)"))
        self.assertEqual(self.write([Item("was", "A", NOON - 60, NOON), Item("back", "B", NOON - 60, NOON)], NOON)[0], "2 network changes")
        many = [Item("down", f"Device {number}", NOON - number * 60) for number in range(12)]
        self.assertTrue(self.write(many, NOON)[1].endswith("… and 2 more"))
        together = self.write([Item("down", f"Device {number}", NOON) for number in range(12)], NOON)[1]
        self.assertTrue(together.startswith("Since 12:00 · Device 0,") and together.endswith("… and 2 more"))
        self.assertEqual(self.write([Item("down", None, NOON - 60)], NOON, held=True)[0], "Silent hours over: Internet is down")
        self.assertEqual(self.write([Item("down", None, NOON - 60), Item("down", "NAS", NOON)], NOON, held=True)[1].split("\n")[0],
                         "Internet has been down since 11:59.")

    def test_what_a_message_says_of_a_lost_cable(self):
        lost, back = Item("down", "Hall", NOON - 600, what="uplink"), Item("back", "Hall", NOON - 7500, NOON - 60, what="uplink")
        self.assertEqual(self.write([lost], NOON), ("Hall lost its cable", "On Wi-Fi since 11:50. It works, often more slowly."))
        self.assertEqual(self.write([back], NOON), ("Hall is on its cable again", "Without its cable for 2 h 04 min, from 09:55 to 11:59"))
        self.assertEqual(self.write([Item("was", "Hall", NOON - 7500, NOON - 60, what="uplink")], NOON), ("Hall was without its cable for 2 h 04 min", "From 09:55 to 11:59"))
        # Two access points that lose their cable at once: a line each, never "no longer answer".
        self.assertEqual(self.write([lost, Item("down", "Attic", NOON - 600, what="uplink")], NOON),
                         ("2 network changes", "Hall has gone on by Wi-Fi without its cable since 11:50.\nAttic has gone on by Wi-Fi without its cable since 11:50."))
        self.assertEqual(self.write([back, Item("back", "Attic", NOON - 7500, NOON - 60)], NOON)[0], "2 network changes")
        mixed = self.write([lost, Item("down", "NAS", NOON - 600), Item("was", "Attic", NOON - 7500, NOON - 60, what="uplink")], NOON)
        self.assertEqual(mixed[0], "NAS no longer answers")
        self.assertIn("Attic was without its cable for 2 h 04 min, from 09:55 to 11:59.", mixed[1])

    def test_a_name_that_looks_like_a_placeholder_is_written_as_it_is(self):
        """A name was read again after it was written: ``{duration}`` in it took the duration of the absence."""
        away = Item("was", "Rack {duration} {start} {count}", NOON - 7500, NOON - 60)
        self.assertEqual(self.write([away], NOON), ("Rack {duration} {start} {count} was away for 2 h 04 min", "From 09:55 to 11:59"))
        down = Item("down", "{name} {parent}", NOON - 600, parent="{start}", behind=0)
        self.assertEqual(self.write([down], NOON), ("{name} {parent} no longer answers", "Since 11:50 · under {start}"))
        writer = Writer({"minutes": "{minutes} min {unknown}"})
        self.assertEqual(writer.say("minutes", minutes="{minutes}"), "{minutes} min {unknown}", "a value is never read again, and what no value fills stays")

    def test_a_name_is_one_line_and_writes_no_markdown(self):
        self.assertEqual(plain("a\u202e\n" + "b" * 200), "a " + "b" * 78)
        self.assertEqual(escaped("[x](javascript:1)\n**b**"), "\\[x\\]\\(javascript:1\\)  \n\\*\\*b\\*\\*")


class SendTests(IsolatedAsyncioTestCase):
    async def test_an_alert_goes_through_the_entity_and_says_whether_it_left(self):
        hass = MagicMock(data={})
        hass.services.async_call = AsyncMock()
        state = hass.states.get.return_value = Obj(state="unknown", attributes={"supported_features": 1})
        log = hass.data[DELIVERIES] = MagicMock()
        self.assertTrue(await notifications.send_alert(hass, MOBILE, "Title", "Text", "absence"))
        self.assertEqual(hass.services.async_call.await_args.args[:3], ("notify", "send_message", {"title": "Title", "message": "Text"}))
        state.attributes = {}
        await notifications.send_alert(hass, MOBILE, "Title", "Text", "absence")
        self.assertEqual(hass.services.async_call.await_args.args[2], {"message": "Title\nText"})
        with self.assertLogs(notifications._LOGGER, "WARNING"):
            hass.services.async_call.side_effect = HomeAssistantError()
            self.assertFalse(await notifications.send_alert(hass, MOBILE, "Title", "Text", "absence"))
            hass.services.async_call.reset_mock()
            state.state = "unavailable"
            self.assertFalse(await notifications.send_alert(hass, MOBILE, "Title", "Text", "absence"))
            hass.states.get.return_value = None
            self.assertFalse(await notifications.send_alert(hass, MOBILE, "Title", "Text", "absence"))
        hass.services.async_call.assert_not_awaited()
        self.assertEqual([call.args for call in log.note.call_args_list],
                         [("absence", "delivered")] * 2 + [("absence", "failed")] + [("absence", "unavailable")] * 2)


class LocalNameTests(TestCase):
    def test_home_assistant_is_no_notify_entity(self):
        self.assertFalse(LOCAL.startswith("notify."))
