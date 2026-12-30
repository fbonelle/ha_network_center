"""What the records lost when Home Assistant deleted an entity they read, or their device, kept to give it back.

It is nothing anybody set: it stands in the entry's data (``LOST_SOURCES``), beside the other
identifiers of this Home Assistant. Among the options it would read as a setting that still
names deleted entities, and tools that check the options of an integration say so.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from typing import Any

from ..const import LOST_SOURCES, SOURCE_FIELDS

SERVICES = "service_entities"
# How long a record may get back what it lost: as long as Home Assistant itself keeps what it deleted.
LOST_KEEP_SECONDS = 30 * 86400


def _entity(value: Any) -> dict[str, Any] | None:
    """What is known of one lost entity, copied; None when it does not even say its name."""
    return dict(value) if isinstance(value, Mapping) and isinstance(value.get("entity_id"), str) else None


def _memory(stored: Mapping[str, Any]) -> dict[str, Any]:
    """What one record lost, read field by field: a damaged field is left out alone.

    Up to version 2026.12.4.8 an administrator who acknowledged a loss left it here, marked as
    seen: it is given up like one acknowledged now.
    """
    memory: dict[str, Any] = {"at": stored["at"]}
    if isinstance(device := stored.get("device_id"), str):
        memory["device_id"] = device
    if stored.get("seen") is True:
        return memory
    memory |= {field: entity for field in SOURCE_FIELDS if (entity := _entity(stored.get(field))) is not None}
    if isinstance(services := stored.get(SERVICES), list) and (named := [entity for item in services if (entity := _entity(item)) is not None]):
        memory[SERVICES] = named
    return memory


def remembered(stored: Any, now: float) -> dict[str, dict[str, Any]]:
    """What the records lost and may still get back: a copy to work on, without what is too old or damaged."""
    if not isinstance(stored, Mapping):
        return {}
    return {key: _memory(memory) for key, memory in stored.items()
            if isinstance(key, str) and isinstance(memory, Mapping) and isinstance(at := memory.get("at"), (int, float))
            and now - at < LOST_KEEP_SECONDS}


def to_review(data: Mapping[str, Any]) -> dict[str, tuple[str, ...]]:
    """The fields each record lost, until an administrator acknowledges them."""
    stored = data.get(LOST_SOURCES)
    return {key: fields for key, memory in (stored.items() if isinstance(stored, Mapping) else ())
            if isinstance(key, str) and isinstance(memory, Mapping) and (fields := tuple(field for field in (*SOURCE_FIELDS, SERVICES) if field in memory))}


def acknowledged(data: Mapping[str, Any], node_ids: Collection[str]) -> dict[str, Any]:
    """The data once these records were reviewed: the entities they lost are given up.

    An administrator who knows of the loss expects nothing back, and a deleted entity named
    here would go on reading as a broken setting for the tools that check configuration
    entries. A lost device stays: nobody was asked about it.
    """
    kept = {key: {field: value for field, value in memory.items() if field in ("at", "device_id")} if key in node_ids else memory
            for key, memory in data.get(LOST_SOURCES, {}).items()}
    return {**data, LOST_SOURCES: {key: memory for key, memory in kept.items() if key not in node_ids or "device_id" in memory}}


def with_tree(data: Mapping[str, Any], records: Sequence[Mapping[str, Any]], observer: str | None) -> dict[str, Any]:
    """The data with another tree: what a record that is no longer there had lost goes with it."""
    changed = {**data, "nodes": records, "observer_node_id": observer}
    if isinstance(stored := data.get(LOST_SOURCES), Mapping):
        kept = {record.get("node_id") for record in records}
        changed[LOST_SOURCES] = {key: memory for key, memory in stored.items() if key in kept}
    return changed
