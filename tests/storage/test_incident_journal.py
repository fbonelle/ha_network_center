"""The incident journal through Home Assistant's own store: what an unload leaves on the disk."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

from homeassistant.exceptions import HomeAssistantError

from custom_components import ha_network_center as integration
from custom_components.ha_network_center.model.incidents import Incident
from custom_components.ha_network_center.storage.incident_journal import IncidentJournal

from .real_store import RealStoreTestCase

NAS, CAMERA = UUID(int=1), UUID(int=2)
NOW, KEY = 1_800_000_000.0, "ha_network_center.entry.incidents"


def resolved(cause: UUID, at: float = NOW) -> Incident:
    return Incident(uuid4(), cause, frozenset({cause}), at - 60, at, "confirmed", "normal", "reachable", at)


class UnloadTests(RealStoreTestCase):
    async def journal(self, now: float = NOW) -> IncidentJournal:
        journal = IncidentJournal(self.hass, "entry")
        await journal.load(now)
        return journal

    async def unload(self, journal: IncidentJournal) -> None:
        """The unload of the integration, around this journal alone."""
        quiet = MagicMock(async_save=AsyncMock())
        runtime = MagicMock(
            journal=journal, node_entities=AsyncMock(), agent_watch=AsyncMock(), inventory_monitor=AsyncMock(), address_monitor=None,
            delivery_task=None, digests=SimpleNamespace(store=quiet, rows=[]), absence_store=quiet, maintenance_store=quiet,
            channel_watch=MagicMock(waiting=False), run_log=MagicMock(pending=False), deliveries=MagicMock(pending=False))
        with patch.object(integration, "frontend"), patch.object(self.hass, "config_entries", create=True) as entries:
            entries.async_unload_platforms = AsyncMock(return_value=True)
            self.assertTrue(await integration.async_unload_entry(self.hass, MagicMock(runtime_data=runtime)))

    def causes(self) -> list[str] | None:
        data = self.stored(KEY)
        return None if data is None else [record["cause"] for record in data["resolved"]]

    async def with_one_record(self, *incidents: Incident) -> IncidentJournal:
        journal = await self.journal()
        journal.update({}, list(incidents or (resolved(NAS),)), NOW)
        await self.advance(6)
        self.assertEqual(self.causes(), [str(incident.cause) for incident in incidents] or [str(NAS)])
        return journal

    async def test_the_last_record_forgotten_stays_forgotten_over_a_reload_before_the_delayed_write(self):
        journal = await self.with_one_record()
        journal.forget({NAS})
        await self.advance(1)
        await self.unload(journal)
        self.assertEqual(self.causes(), [], "written by the unload, although nothing is left")
        following = await self.journal()
        self.assertEqual(following.resolved, [])
        following.update({}, [resolved(CAMERA)], NOW + 2)
        await self.advance(6)
        self.assertEqual(self.causes(), [str(CAMERA)], "the former journal writes nothing over the new one")
        await self.unload(following)
        self.assertEqual([incident.cause for incident in (await self.journal()).resolved], [CAMERA])

    async def test_the_last_record_that_expires_stays_out_too(self):
        journal = await self.with_one_record()
        journal.retention_seconds = 60
        journal.update({}, [], NOW + 120)
        await self.advance(1)
        await self.unload(journal)
        self.assertEqual(self.causes(), [])
        await self.advance(10)
        self.assertEqual(self.causes(), [])

    async def test_a_journal_that_keeps_other_records_is_written_with_them(self):
        journal = await self.with_one_record(resolved(NAS), resolved(CAMERA))
        journal.forget({NAS})
        await self.advance(1)
        await self.unload(journal)
        self.assertEqual(self.causes(), [str(CAMERA)])
        following = await self.journal()
        following.update({}, [resolved(NAS, NOW + 2)], NOW + 2)
        await self.advance(6)
        self.assertEqual(self.causes(), [str(CAMERA), str(NAS)])

    async def test_a_record_that_expired_before_a_start_leaves_the_disk(self):
        await self.unload(await self.with_one_record())
        late = await self.journal(NOW + 31 * 86400)
        self.assertEqual(late.resolved, [])
        await self.unload(late)
        self.assertEqual(self.causes(), [], "a longer retention set later would otherwise bring it back")

    async def test_a_load_that_fails_leaves_what_is_stored_alone(self):
        await self.unload(await self.with_one_record())
        journal = IncidentJournal(self.hass, "entry")
        with patch.object(journal.store, "async_load", side_effect=HomeAssistantError("synthetic")), self.assertRaises(HomeAssistantError):
            await journal.load(NOW)
        await self.unload(journal)
        await self.advance(10)
        self.assertEqual(self.causes(), [str(NAS)])

    async def test_a_journal_without_any_change_writes_nothing(self):
        journal = await self.journal()
        await self.unload(journal)
        self.assertIsNone(self.causes(), "no file for a journal that never held anything")
