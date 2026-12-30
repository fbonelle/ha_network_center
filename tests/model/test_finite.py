"""A number read back from a store is checked without ever failing on it."""

from __future__ import annotations

from unittest import TestCase

from custom_components.ha_network_center.runtime import attachment_changes
from custom_components.ha_network_center.addresses import probe_runner
from custom_components.ha_network_center.model import probe_schedule
from custom_components.ha_network_center.storage import run_log, incident_journal as storage
from custom_components.ha_network_center.model.finite import is_finite, is_time

HUGE = 10**400


class FiniteTests(TestCase):
    def test_a_number_to_compute_with_is_finite_and_no_boolean(self):
        for value in (0, -3, 7.5, 10**300, 1e308):
            self.assertTrue(is_finite(value), value)
        for value in (HUGE, -HUGE, float("nan"), float("inf"), -float("inf"), True, False, None, "7", [7], {}):
            self.assertFalse(is_finite(value), value)

    def test_a_time_is_one_a_calendar_holds(self):
        for value in (0, 1.5, 1798651944, 2.4e11):
            self.assertTrue(is_time(value), value)
        for value in (-1, 2.6e11, HUGE, float("nan"), True, None, "7"):
            self.assertFalse(is_time(value), value)

    def test_every_store_sets_a_number_too_large_aside_instead_of_failing(self):
        self.assertFalse(attachment_changes._moment(HUGE))
        self.assertFalse(attachment_changes._plain(-HUGE))
        self.assertFalse(probe_runner._timestamp(HUGE))
        self.assertFalse(run_log._number(HUGE))
        self.assertTrue(probe_schedule.due(HUGE, 1000.0, 24, None), "a device whose last question cannot be dated is asked")
        record = {"incident_id": "00000000-0000-0000-0000-000000000001", "cause": "00000000-0000-0000-0000-000000000002",
                  "affected": [], "confidence": "confirmed", "severity": "normal", "opened_at": HUGE, "updated_at": 1.0,
                  "resolution": None, "resolved_at": None}
        with self.assertRaises(ValueError):
            storage.decode(record)
