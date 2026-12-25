"""Saying that a Wi-Fi listener or the integration is to update: once, after an hour, and no longer than it holds."""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import patch

from custom_components.ha_network_center.alerts import alert_delivery
from custom_components.ha_network_center.alerts.alert_outages import LOCAL
from custom_components.ha_network_center.alerts.version_notice import SETTLE_SECONDS, VERSION_WORDS, VersionNotices, version_message
from custom_components.ha_network_center.sources.listener_versions import ListenerVersion

from .test_alerts import MOBILE, Bench

HERE = "2026.12.3.16"
OFFICE = ListenerVersion("020000000001", "Office listener", "2026.12.3.15", "older")
HALL = ListenerVersion("020000000002", "Hall listener", "2026.12.3.15", "older")
AHEAD = ListenerVersion("020000000003", "Cellar listener", "2026.12.3.17", "newer")
NAME = "ha_network_center_entry_versions_"


def updated(listener):
    return replace(listener, version=HERE, gap=None)


class VersionNoticeTests(Bench):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(alert_delivery, "VERSION", HERE))
        self.options(alert_targets=[MOBILE])

    async def pass_time(self, seconds, *versions, step=600):
        """The listeners read at each refresh while time passes."""
        for _ in range(max(1, int(seconds // step))):
            self.clock += step if seconds else 0
            self.runtime.listener_versions = list(versions)
            self.runtime.tell_listener_versions(self.clock)
            # What waits is looked at again at every refresh.
            self.runtime.schedule_delivery(self.clock)
            await self.deliver()

    async def test_an_older_listener_is_told_once_after_an_hour(self):
        await self.pass_time(0, OFFICE)
        await self.pass_time(SETTLE_SECONDS - 600, OFFICE)
        self.assertEqual(self.sent, [], "an update under way rings nobody")
        await self.pass_time(600, OFFICE)
        self.assertEqual(self.sent, [(MOBILE, "Wi-Fi listener to update", "Office listener is on 2026.12.3.15, Network Center on 2026.12.3.16.")])
        await self.pass_time(86400, OFFICE)
        self.assertEqual(len(self.sent), 1, "said once")

    async def test_the_listener_updated_within_the_hour_is_never_told(self):
        await self.pass_time(1800, OFFICE)
        await self.pass_time(600, replace(OFFICE, offline=True))
        await self.pass_time(7200, updated(OFFICE))
        self.assertEqual((self.sent, self.shown), ([], {}))

    async def test_two_listeners_make_one_message(self):
        await self.pass_time(SETTLE_SECONDS + 600, OFFICE)
        await self.pass_time(SETTLE_SECONDS + 600, OFFICE, HALL)
        self.assertEqual([title for _, title, _ in self.sent], ["Wi-Fi listener to update", "Wi-Fi listeners to update"])
        self.assertEqual(self.sent[-1][2].count("\n"), 1)
        self.sent.clear()
        await self.pass_time(86400, OFFICE, HALL)
        self.assertEqual(self.sent, [])

    async def test_a_newer_listener_says_that_the_integration_is_to_update(self):
        await self.pass_time(0, AHEAD, OFFICE)
        await self.pass_time(SETTLE_SECONDS, AHEAD, OFFICE)
        self.assertEqual([title for _, title, _ in self.sent], ["Wi-Fi listener to update", "Network Center to update"])
        self.assertIn("Cellar listener is on 2026.12.3.17", self.sent[-1][2])

    async def test_an_offline_listener_is_neither_told_nor_ended(self):
        await self.pass_time(86400, replace(OFFICE, offline=True))
        self.assertEqual(self.sent, [])
        await self.pass_time(SETTLE_SECONDS + 600, OFFICE)
        told = dict(self.runtime.version_notices.told)
        await self.pass_time(600, replace(OFFICE, offline=True))
        self.assertEqual((len(self.sent), self.runtime.version_notices.told), (1, told))

    async def test_a_restart_does_not_tell_again(self):
        await self.pass_time(SETTLE_SECONDS + 600, OFFICE)
        saved = self.runtime.absence_payload()
        self.runtime = self.start(saved, alert_targets=[MOBILE])
        await self.pass_time(7200, OFFICE)
        self.assertEqual(len(self.sent), 1)
        for damaged in (None, [], "x", {"a": 1}, {1: "older"}):
            notices = VersionNotices()
            notices.restore(damaged)
            self.assertEqual(notices.told, {})

    async def test_an_integration_updated_again_is_told_again_unless_set_aside(self):
        await self.pass_time(SETTLE_SECONDS + 600, OFFICE)
        with patch.object(alert_delivery, "VERSION", "2027.1.0.0"):
            await self.pass_time(SETTLE_SECONDS + 600, OFFICE)
            self.assertEqual(len(self.sent), 2)
            self.assertIn("2027.1.0.0", self.sent[-1][2])
        with patch.object(alert_delivery, "VERSION", "2027.1.1.0"):
            await self.pass_time(SETTLE_SECONDS + 600, replace(OFFICE, seen=True))
            self.assertEqual(len(self.sent), 2)

    async def test_silent_hours_hold_it_back_and_an_update_meanwhile_gives_it_up(self):
        self.options(alert_targets=[MOBILE], alert_quiet_start="11:00", alert_quiet_end="20:00")
        await self.pass_time(SETTLE_SECONDS + 600, OFFICE)
        self.assertEqual((self.sent, len(self.runtime.pending_notices)), ([], 1))
        await self.pass_time(600, updated(OFFICE))
        self.assertEqual(self.runtime.pending_notices, {})
        await self.pass_time(12 * 3600, updated(OFFICE))
        self.assertEqual(self.sent, [])

    async def test_what_the_silent_hours_held_back_is_sent_when_they_end(self):
        self.options(alert_targets=[MOBILE], alert_quiet_start="11:00", alert_quiet_end="20:00")
        await self.pass_time(7 * 3600, OFFICE)
        self.assertEqual(self.sent, [])
        await self.pass_time(2 * 3600, OFFICE)
        self.assertEqual([title for _, title, _ in self.sent], ["Wi-Fi listener to update"])

    async def test_the_address_of_an_access_point_waits_for_the_end_of_the_silent_hours_too(self):
        self.options(alert_targets=[MOBILE], alert_quiet_start="11:00", alert_quiet_end="13:00", backbone_ip_alert=True)
        self.assertTrue(self.runtime.alert_address_change("x", "Hall", "192.0.2.3", "192.0.2.4", 0))
        await self.deliver()
        self.assertEqual((self.sent, self.shown), ([], {}))
        self.clock += 2 * 3600
        self.runtime.schedule_delivery()
        await self.deliver()
        self.assertEqual([title for _, title, _ in self.sent], ["Hall · IP address changed"])

    async def test_without_a_recipient_home_assistant_shows_it_until_it_no_longer_holds(self):
        self.options()
        self.assertEqual(self.runtime.recipients("default"), (LOCAL,))
        awkward = replace(OFFICE, name="[Office](http://x) *a*\nb")
        await self.pass_time(SETTLE_SECONDS + 600, awkward, HALL)
        title, text = self.shown[NAME + "older"]
        self.assertEqual(title, "Wi-Fi listeners to update")
        self.assertIn("\\[Office\\]", text)
        self.assertEqual(text.count("  \n"), 1, "a line per listener, whatever its name")
        await self.pass_time(600, updated(awkward), HALL)
        self.assertIn(NAME + "older", self.shown, "one of the two is still to update")
        await self.pass_time(600, updated(awkward), updated(HALL))
        self.assertEqual(self.shown, {})

    async def test_the_source_turned_off_ends_everything(self):
        self.options()
        await self.pass_time(SETTLE_SECONDS + 600, OFFICE)
        self.assertIn(NAME + "older", self.shown)
        await self.pass_time(600)
        self.assertEqual((self.shown, self.runtime.version_notices.told, self.runtime.version_notices.since), ({}, {}, {}))

    def test_a_listener_without_a_name_is_still_named(self):
        self.assertEqual(version_message(VERSION_WORDS, "older", [replace(OFFICE, name=None)], HERE)[1],
                         "Wi-Fi listener is on 2026.12.3.15, Network Center on 2026.12.3.16.")
