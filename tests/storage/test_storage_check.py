"""A disk that can no longer be written is shown, and told once."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.ha_network_center.storage import storage_check
from custom_components.ha_network_center.storage.storage_check import StorageCheck, write_failure


class WriteTests(TestCase):
    def test_a_directory_that_takes_the_bytes_keeps_nothing_of_them(self):
        with TemporaryDirectory() as directory:
            self.assertIsNone(write_failure(directory))
            self.assertEqual(list(Path(directory).iterdir()), [])
            self.assertEqual(write_failure(str(Path(directory, "absent"))), "FileNotFoundError")
            with patch.object(storage_check.os, "fsync", side_effect=OSError(28, "No space left on device")):
                self.assertEqual(write_failure(directory), "OSError")


class CheckTests(IsolatedAsyncioTestCase):
    async def test_a_failure_is_shown_while_it_lasts_and_logged_once(self):
        hass = MagicMock()
        hass.async_add_executor_job = AsyncMock(return_value=None)
        published = []
        with patch.object(storage_check, "async_track_time_interval") as track, patch.object(storage_check, "ir") as issues:
            check = StorageCheck(hass, "entry", published.append)
            check.start()
            await check.check()
            self.assertEqual(published, [])
            hass.async_add_executor_job.return_value = "OSError"
            with self.assertLogs(storage_check._LOGGER, "INFO") as logs:
                await check.check()
                await check.check()
                hass.async_add_executor_job.return_value = None
                await check.check()
            self.assertEqual([line.split(":")[0] for line in logs.output], ["ERROR", "INFO"])
            self.assertEqual((len(published), published[1]), (2, None))
            issues.async_create_issue.assert_called_once()
            issues.async_delete_issue.assert_called_once()
            check.stop()
            track.return_value.assert_called_once_with()
            hass.async_add_executor_job.return_value = "OSError"
            await check.check()
            self.assertEqual(len(published), 2, "nothing is published once it stopped")
