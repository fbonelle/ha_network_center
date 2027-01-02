"""Persist incident identity and a bounded resolved history."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any
from uuid import UUID

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store

from ..model.finite import is_finite
from ..model.incidents import Incident

if TYPE_CHECKING:
    from collections.abc import Collection

    from homeassistant.core import HomeAssistant


_LOGGER = logging.getLogger(__name__)

# Defaults of Configuration › Supervision; the runtime applies the configured values.
RETENTION_SECONDS = 30 * 86400
MAX_RESOLVED = 500


def encode(incident: Incident) -> dict[str, Any]:
    """Serialize an incident for the journal store."""
    return {
        "incident_id": str(incident.incident_id),
        "cause": str(incident.cause),
        "affected": sorted(str(node_id) for node_id in incident.affected),
        "opened_at": incident.opened_at,
        "updated_at": incident.updated_at,
        "confidence": incident.confidence,
        "severity": incident.severity,
        "resolution": incident.resolution,
        "resolved_at": incident.resolved_at,
    }


def decode(record: dict[str, Any]) -> Incident:
    """Rebuild an incident from a stored record, rejecting malformed values."""
    if not isinstance(record, dict) or not isinstance(record["affected"], list):
        raise ValueError("Invalid incident structure")
    for value in (record["opened_at"], record["updated_at"], record["resolved_at"]):
        if value is None:
            continue
        if not is_finite(value):
            raise ValueError("Invalid incident timestamp")
    if record["opened_at"] is None or record["updated_at"] is None:
        raise ValueError("Missing incident timestamp")
    for field in ("severity", "confidence"):
        if not isinstance(record[field], str):
            raise ValueError("Invalid incident classification")
    if record["resolution"] is not None and not isinstance(record["resolution"], str):
        raise ValueError("Invalid resolution")
    return Incident(
        UUID(record["incident_id"]),
        UUID(record["cause"]),
        frozenset(UUID(node_id) for node_id in record["affected"]),
        record["opened_at"],
        record["updated_at"],
        record["confidence"],
        record["severity"],
        record["resolution"],
        record["resolved_at"],
    )


class IncidentJournal:
    """Active incidents and resolved history, persisted with a short save delay."""
    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self.store: Store[dict[str, Any]] = Store(hass, 1, f"ha_network_center.{entry_id}.incidents")
        self.recovery_store: Store[dict[str, Any]] = Store(
            hass, 1, f"ha_network_center.{entry_id}.incidents.recovery", private=True)
        self.active: dict[UUID, Incident] = {}
        self.resolved: list[Incident] = []
        # The causes removed while their incident was open: it ends at the next refresh, and is not kept.
        self.forgotten: set[UUID] = set()
        # A change the store does not hold yet, the end of the last incident included: the
        # unload writes it, whether anything is left or not.
        self.pending = False
        self.retention_seconds = RETENTION_SECONDS
        self.max_resolved = MAX_RESOLVED

    async def load(self, now: float) -> None:
        """Load the journal, dropping records that cannot be decoded."""
        data = await self.store.async_load()
        if data is None:
            return
        active = {}
        resolved = []
        rejected = 0
        for key in ("active", "resolved"):
            records = data.get(key) if isinstance(data, dict) else None
            if not isinstance(records, list):
                rejected += 1
                continue
            for record in records:
                try:
                    incident = decode(record)
                    if (key == "resolved") != (incident.resolved_at is not None):
                        raise ValueError("Inconsistent resolution timestamp")
                except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
                    rejected += 1
                    continue
                if key == "active":
                    active[incident.cause] = incident
                else:
                    resolved.append(incident)
        if rejected:
            await self.recovery_store.async_save(data)
            if await self.recovery_store.async_load() != data:
                raise HomeAssistantError("Could not preserve damaged incident journal")
            _LOGGER.warning("Preserved damaged journal locally: rejected_records_or_sections=%d", rejected)
        self.active = active
        self.resolved = resolved
        self.prune(now)
        # An incident that expired meanwhile also leaves the store, at the next write.
        self.pending = len(self.resolved) != len(resolved)
        if rejected:
            self.pending = False
            await self.store.async_save(self.payload())

    def would_remove(self, now: float, retention_days: int, max_resolved: int) -> int:
        """How many resolved incidents a retention and a size limit would take out of the history."""
        kept = [incident for incident in self.resolved
                if incident.resolved_at is not None and incident.resolved_at > now - retention_days * 86400][-max_resolved:]
        return len(self.resolved) - len(kept)

    def forget(self, causes: Collection[UUID]) -> None:
        """Erase the incidents a removed equipment caused; the ones still open are erased once the next refresh ends them."""
        self.forgotten |= {cause for cause in causes if cause in self.active}
        self.resolved = [incident for incident in self.resolved if incident.cause not in causes]
        self._save_soon()

    def prune(self, now: float) -> None:
        """Keep resolved incidents within the retention period and size limit."""
        self.resolved = [
            incident for incident in self.resolved
            if incident.resolved_at is not None
            and incident.resolved_at > now - self.retention_seconds
        ][-self.max_resolved:]

    def update(self, active: dict[UUID, Any], changes: Any, now: float) -> None:
        """Record the active incidents and newly resolved ones, then schedule a save."""
        self.active = active
        before = len(self.resolved)
        self.resolved.extend(
            incident for incident in changes if incident.resolved_at is not None and incident.cause not in self.forgotten
        )
        self.forgotten &= active.keys()
        self.prune(now)
        if changes or len(self.resolved) != before:
            _LOGGER.debug("Scheduled incident journal save: active=%d, history=%d, transitions=%d",
                          len(active), len(self.resolved), len(changes))
            self._save_soon()

    def _save_soon(self) -> None:
        """Ask for one write of every change of the next seconds."""
        self.pending = True
        self.store.async_delay_save(self._written, 5)

    def _written(self) -> dict[str, Any]:
        self.pending = False
        return self.payload()

    def payload(self) -> dict[str, Any]:
        """Return the data written to the store."""
        return {
            "active": [encode(incident) for incident in self.active.values()],
            "resolved": [encode(incident) for incident in self.resolved],
        }


def maintenance_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """Return the private store holding the maintenance windows of one entry."""
    return Store(hass, 1, f"ha_network_center.{entry_id}.maintenance", private=True)


def import_backup(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"ha_network_center.{entry_id}.import-backup", private=True)


def recovery_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"ha_network_center.{entry_id}.supervision_backup", private=True)
