"""Read back from Recorder when a silent equipment last answered.

The last host answer is kept by the integration from the moment it sees one. An equipment that
had already stopped answering when that record began has none: this module reads its host
reachability entity's recorded history once, at startup, and returns the moment its last
positive state ended. An equipment known through its trackers alone is dated the same way, by
the last of them that saw it. Recorder stays the owner of the history; nothing is written back to it.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import datetime, timedelta
from time import monotonic
from uuid import UUID

from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)

# States that mean the host answered or was seen: a connectivity binary sensor, an Uptime Kuma
# monitor, or a tracker.
ANSWERING_STATES = frozenset({"on", "up", "home"})
# Recorded state changes read per entity, newest first. Only real changes count (attribute
# updates are skipped), but every Home Assistant restart adds an "unavailable" change and
# the state that follows it: the bound leaves room for weeks of restarts behind an answer.
CHANGES_PER_ENTITY = 500


def last_answer_from_states(states: list[State]) -> float | None:
    """Return when the last answering state ended, from one entity's recorded changes."""
    ordered = sorted(states, key=lambda state: state.last_changed)
    for index in range(len(ordered) - 1, -1, -1):
        if ordered[index].state in ANSWERING_STATES:
            # Still answering at its last record: there is no silence to date.
            if index == len(ordered) - 1:
                return None
            return ordered[index + 1].last_changed.timestamp()
    return None


def _read(hass: HomeAssistant, entities: Mapping[UUID, tuple[str, ...]], start: datetime) -> tuple[dict[UUID, float], int]:
    """Read each entity's recorded state changes in Recorder's executor; one query per entity.

    Returns the dated answers and the number of changes read, for the caller's summary.
    """
    from homeassistant.components.recorder.history import state_changes_during_period  # noqa: PLC0415

    answers: dict[UUID, float] = {}
    rows = 0
    for node_id, entity_id in ((node_id, entity_id) for node_id, read in entities.items() for entity_id in read):
        changes = state_changes_during_period(
            hass, start, entity_id=entity_id, no_attributes=True, descending=True,
            limit=CHANGES_PER_ENTITY, include_start_time_state=False,
        ).get(entity_id.lower(), [])
        rows += len(changes)
        if (answered := last_answer_from_states(list(changes))) is not None:
            answers[node_id] = max(answered, answers.get(node_id, 0))
    return answers, rows


async def recorded_last_answers(hass: HomeAssistant, entities: Mapping[UUID, tuple[str, ...]]) -> dict[UUID, float]:
    """Return the recorded last answer of each equipment, the latest of its entities, or nothing when Recorder is absent."""
    if not entities or "recorder" not in hass.config.components:
        return {}
    from homeassistant.components.recorder import get_instance  # noqa: PLC0415

    instance = get_instance(hass)
    # Everything Recorder still keeps: an answer older than its retention cannot be dated.
    start = dt_util.utcnow() - timedelta(days=instance.keep_days)
    started = monotonic()
    answers, rows = await instance.async_add_executor_job(_read, hass, dict(entities), start)
    _LOGGER.debug("Read last answers from Recorder: requested=%d, found=%d, changes_read=%d, duration_ms=%d",
                  len(entities), len(answers), rows, (monotonic() - started) * 1000)
    return answers

