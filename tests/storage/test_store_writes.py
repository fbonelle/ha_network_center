"""Writes of a store: what matters at once, the reading times grouped, and nothing lost at an unload."""

import unittest
from unittest.mock import AsyncMock, MagicMock

from custom_components.ha_network_center.runtime.inventory_monitor import _lasting as discovery_lasting
from custom_components.ha_network_center.storage.store_writes import GROUPED_WRITE_SECONDS, GroupedWrites, mark


def lasting(data):
    """A payload whose reading time is ``at``."""
    return {key: value for key, value in data.items() if key != "at"}


class GroupedWritesTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.state = {"name": "printer", "at": 1}
        self.store = MagicMock(async_save=AsyncMock())
        self.writes = GroupedWrites(self.store, lambda: dict(self.state), lasting, "test")

    async def test_what_matters_is_written_at_once_and_reading_times_are_grouped(self):
        await self.writes.save()
        self.store.async_save.assert_awaited_once_with({"name": "printer", "at": 1})
        self.state["at"] = 2
        await self.writes.save()
        self.state["at"] = 3
        await self.writes.save()
        self.assertEqual(self.store.async_save.await_count, 1, "reading times alone wait")
        self.store.async_delay_save.assert_called_once()
        self.assertEqual(self.store.async_delay_save.call_args.args[1], GROUPED_WRITE_SECONDS,
                         "scheduled once, never pushed back by the passes that follow")
        self.assertEqual(self.store.async_delay_save.call_args.args[0](), {"name": "printer", "at": 3},
                         "the grouped write carries the state when it is made")
        self.assertFalse(self.writes.waiting)
        self.state["at"] = 4
        await self.writes.save()
        self.assertEqual(self.store.async_delay_save.call_count, 2, "after a grouped write, the next one is scheduled")

    async def test_a_change_that_matters_replaces_a_grouped_write(self):
        self.writes.loaded(self.state)
        self.state["at"] = 2
        await self.writes.save()
        self.assertTrue(self.writes.waiting)
        self.store.async_save.assert_not_awaited()
        self.state["name"] = "printer-office"
        await self.writes.save()
        self.store.async_save.assert_awaited_once_with({"name": "printer-office", "at": 2})
        self.assertFalse(self.writes.waiting)

    async def test_an_explicit_payload_is_written_as_given(self):
        await self.writes.save({"name": "camera", "at": 5})
        self.store.async_save.assert_awaited_once_with({"name": "camera", "at": 5})
        self.assertEqual(self.writes.written, mark({"name": "camera"}))

    async def test_a_waiting_write_is_made_at_unload_and_nothing_otherwise(self):
        await self.writes.flush()
        self.store.async_save.assert_not_awaited()
        self.writes.loaded(self.state)
        self.state["at"] = 2
        await self.writes.save()
        await self.writes.flush()
        self.store.async_save.assert_awaited_once_with({"name": "printer", "at": 2})
        self.assertFalse(self.writes.waiting)

    async def test_a_failed_write_is_tried_again_at_the_next_pass(self):
        self.store.async_save.side_effect = [OSError("disk"), None]
        with self.assertRaises(OSError):
            await self.writes.save()
        self.assertIsNone(self.writes.written, "nothing counts as written")
        await self.writes.save()
        self.assertEqual(self.store.async_save.await_count, 2)
        self.assertEqual(self.writes.written, mark({"name": "printer"}))


class DiscoveryLastingTests(unittest.TestCase):
    def test_the_time_of_a_scan_and_the_inventory_of_the_day_are_reading_times(self):
        base = {"seen": ["a"], "addresses": {}, "last": "t1", "count": 0, "recognized": [], "pending": [], "outputs": [],
                "days": {"2026-12-20": {"rows": 1}, "2026-12-21": {"rows": 2}}}
        later = {**base, "last": "t2", "count": 3, "days": {"2026-12-20": {"rows": 1}, "2026-12-21": {"rows": 9}}}
        self.assertEqual(mark(discovery_lasting(base)), mark(discovery_lasting(later)))
        self.assertNotEqual(mark(discovery_lasting(base)), mark(discovery_lasting({**later, "days": {**later["days"], "2026-12-22": {}}})),
                            "a new day is written at once")
        self.assertNotEqual(mark(discovery_lasting(base)), mark(discovery_lasting({**base, "seen": ["a", "b"]})),
                            "a new device is written at once")
        self.assertNotEqual(mark(discovery_lasting(base)), mark(discovery_lasting({**base, "outputs": [{"id": "1"}]})),
                            "a notification to send is written at once")
