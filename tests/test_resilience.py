"""Startup and journal recovery regressions."""
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError

from custom_components import ha_network_center
from custom_components.ha_network_center.storage import IncidentJournal


class StartupTests(unittest.IsolatedAsyncioTestCase):
    async def test_failed_setup_releases_supervision_and_allows_next_setup(self):
        hass, entry = MagicMock(), MagicMock()
        entry.data, entry.options = {}, {"show_sidebar_panel": False}
        hass.config_entries.async_forward_entry_setups = AsyncMock(side_effect=[RuntimeError(), None])
        hass.config_entries.async_unload_platforms = AsyncMock(return_value=True)
        with patch.object(ha_network_center, "Runtime") as factory:
            runtime = factory.return_value
            runtime.restore = AsyncMock()
            runtime.node_entities.wait = AsyncMock()
            with self.assertRaises(RuntimeError):
                await ha_network_center.async_setup_entry(hass, entry)
            runtime.stop.assert_called_once()
            hass.config_entries.async_unload_platforms.assert_awaited_once()
            entry.async_on_unload.assert_called_with(runtime.stop)
            self.assertTrue(await ha_network_center.async_setup_entry(hass, entry))

    async def test_transient_storage_failure_requests_retry(self):
        entry = MagicMock()
        entry.options, entry.data = {}, {}
        with patch.object(ha_network_center, "Runtime") as factory:
            runtime = factory.return_value
            runtime.restore = AsyncMock(side_effect=OSError())
            with self.assertRaises(ConfigEntryNotReady):
                await ha_network_center.async_setup_entry(MagicMock(), entry)
            runtime.start.assert_not_called()


class JournalTests(unittest.IsolatedAsyncioTestCase):
    async def test_mixed_history_is_salvaged_only_after_verified_backup(self):
        ident = str(UUID(int=1))
        record = dict(incident_id=ident, cause=ident, affected=[ident], opened_at=1,
                      updated_at=2, confidence="confirmed", severity="normal",
                      resolution="reachable", resolved_at=2)
        original = {"active": [], "resolved": [{}, record, {**record, "resolved_at": "invalid"}]}
        with patch("custom_components.ha_network_center.storage.Store", side_effect=[AsyncMock(), AsyncMock()]):
            journal = IncidentJournal(None, "synthetic")
        journal.store.async_load.return_value = original
        journal.recovery_store.async_load.return_value = None
        with self.assertRaises(HomeAssistantError):
            await journal.load(3)
        journal.store.async_save.assert_not_called()
        self.assertEqual(journal.resolved, [])
        journal.recovery_store.async_load.return_value = original
        await journal.load(3)
        journal.recovery_store.async_save.assert_awaited_with(original)
        journal.store.async_save.assert_awaited_once_with({"active": [], "resolved": [record]})
