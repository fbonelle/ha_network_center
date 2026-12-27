"""Bind a Journal request to what Home Assistant records for this configuration entry.

The Journal day is assembled by a pure function (journal_day.assemble_day). This module
names the recorded entities it reads (the equipment status sensors, the maintenance
switches, the Internet sensor and the network changes event entity) and turns their
Recorder history and the incident journal into its inputs.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Any
from uuid import UUID

from homeassistant.util import dt as dt_util

from ..const import DOMAIN
from ..model.models import node_identifier
from ..model.thresholds import FLAPPING_TRANSITIONS
from .journal_day import DayInputs

if TYPE_CHECKING:
    from ..runtime.coordinator import Runtime


@dataclass(frozen=True, slots=True)
class JournalEntities:
    """The recorded entities one Journal request reads, keyed by what they describe."""

    status: dict[str, str]
    switches: dict[str, str]
    wan: str | None
    changes: str | None

    def all(self) -> list[str]:
        return [*self.status.values(), *self.switches.values(), *(item for item in (self.wan, self.changes) if item)]


def _local_days(start: float, end: float) -> list[str]:
    """The local days a period touches (YYYY-MM-DD), the oldest first; at most as many as the Journal keeps."""
    first = dt_util.as_local(dt_util.utc_from_timestamp(start)).date()
    # The end is not part of the period: a day that stops at midnight does not touch the next one.
    last = dt_util.as_local(dt_util.utc_from_timestamp(max(start, end - 1))).date()
    return [(first + timedelta(days=offset)).isoformat() for offset in range(min((last - first).days, 40) + 1)]


def journal_entities(registry: Any, entry_id: str, chosen: Iterable[UUID]) -> JournalEntities:
    """Find the entities of the chosen equipment and of the whole network in the entity registry."""
    chosen = list(chosen)

    def entity(domain: str, unique_id: str) -> str | None:
        found: str | None = registry.async_get_entity_id(domain, DOMAIN, unique_id)
        return found

    status = {str(item): found for item in chosen
              if (found := entity("sensor", f"{node_identifier(entry_id, item)}_status"))}
    switches = {str(item): found for item in chosen
                if (found := entity("switch", f"{node_identifier(entry_id, item)}_maintenance"))}
    if network_switch := entity("switch", f"{entry_id}_maintenance"):
        switches["network"] = network_switch
    return JournalEntities(status, switches, entity("sensor", f"{entry_id}_wan"), entity("event", f"{entry_id}_network_changes"))


def journal_inputs(runtime: Runtime, start: float, end: float, history: Mapping[str, Sequence[tuple[Any, ...]]],
                   entities: JournalEntities, node: str | None, now: float | None = None) -> DayInputs:
    """The assembly's inputs: names, tracking, recorded transitions, events and incidents."""
    nodes = runtime.topology.nodes

    def changes_of(entity: str | None) -> list[tuple[float, str]]:
        return [(stamp, state) for stamp, state, *_ in history.get(entity or "", ())]

    incidents = [{"cause": str(item.cause), "affected": [str(member) for member in item.affected],
                  "opened_at": item.opened_at, "resolved_at": item.resolved_at, "severity": item.severity,
                  "resolution": item.resolution}
                 for item in (*runtime.journal.active.values(), *runtime.journal.resolved)]
    return DayInputs(
        start=start, end=end,
        names={str(item): record.name for item, record in nodes.items()},
        supervised=frozenset(str(item) for item, record in nodes.items()
                             if record.importance != "ignored" and not record.inventory_hidden),
        intermittent=frozenset(str(item) for item, record in nodes.items()
                               if record.sleepy or record.expected_checkin_interval is not None),
        status={item: changes_of(entity) for item, entity in entities.status.items()},
        wan=changes_of(entities.wan),
        maintenance={item: changes_of(entity) for item, entity in entities.switches.items()},
        events=list(history.get(entities.changes or "", ())),
        incidents=incidents,
        switched_off={str(item): since for item, since in runtime.switched_off.items()},
        node=node,
        flapping=int(runtime.thresholds[FLAPPING_TRANSITIONS]),
        bursts=runtime.attachments.journal(),
        now=now,
        # The automatic passes of the day, counted per mechanism; one equipment's history has none.
        runs=runtime.run_log.day(dt_util.as_local(dt_util.utc_from_timestamp(start)).date().isoformat()) if node is None else {},
        radio_moves=runtime.radio_changes.unsettled(_local_days(start, end)),
        unsettled=int(runtime.thresholds[FLAPPING_TRANSITIONS]),
    )
