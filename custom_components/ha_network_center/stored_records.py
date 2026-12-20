"""Records the integration keeps in its own stores, decoded field by field when they are read back.

A store is written by this integration, but it is read back after a restart, an upgrade or a
downgrade, and a file can be damaged. Each record is checked against the types the writer
gives it before anything acts on it: a record that misses a required field or carries one of
the wrong type is set aside alone and counted, so the others are still read and the start
never fails. A field a later version added and this one does not know is left out of the
record, which is kept: the record still does what this version knows of it.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
import math
from typing import Any, Literal, NotRequired, TypedDict, cast

# How far a notification waiting in the queue went: ready to send, or being sent when it stopped.
PHASES = frozenset({"ready", "sending"})

class PendingChange(TypedDict):
    """A Journal line waiting to be written, as ``event.record_change`` takes it."""

    kind: str
    change_id: str
    occurred_at: NotRequired[str]
    key: str
    name: str
    sources: list[str]
    node: NotRequired[str | None]
    device: NotRequired[str | None]
    before: NotRequired[Any]
    after: NotRequired[Any]
    flags: NotRequired[list[str]]
    field: NotRequired[str]
    count: NotRequired[int]
    facts: NotRequired[dict[str, Any]]


class AbsenceIntent(TypedDict):
    """An absence alert, or its end, waiting to be told for one equipment."""

    node: str
    elapsed: float | None
    at: str
    source: str
    minutes: int
    phase: Literal["ready", "sending"]
    target: NotRequired[str | None]
    recovery: NotRequired[bool]
    quiet: NotRequired[bool]
    origin: NotRequired[str | None]
    failures: NotRequired[int]


class GroupIntent(TypedDict):
    """A notification of an alert rule, or of the backbone address alert, waiting to be sent."""

    kind: Literal["group"]
    notification_id: str
    title: str
    message: str
    at: str
    phase: Literal["ready", "sending"]
    target: NotRequired[str | None]
    purpose: NotRequired[Literal["group", "address"]]
    origin: NotRequired[str | None]
    failures: NotRequired[int]


QueuedAlert = AbsenceIntent | GroupIntent


def _text(value: Any) -> bool:
    return isinstance(value, str)


def _optional_text(value: Any) -> bool:
    return value is None or isinstance(value, str)


def _count(value: Any) -> bool:
    """A whole number, never a boolean (which Python counts as one)."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _texts(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def decode_pending_change(raw: Any, kinds: Collection[str]) -> PendingChange | None:
    """A stored Journal line, or None when it cannot be written as it is."""
    if not (isinstance(raw, Mapping) and raw.get("kind") in kinds and all(_text(raw.get(key)) for key in ("change_id", "key", "name"))
            and _texts(raw.get("sources"))):
        return None
    checks: dict[str, Callable[[Any], bool]] = {
        "occurred_at": _text, "node": _optional_text, "device": _optional_text, "flags": _texts, "field": _text,
        "count": _count, "facts": lambda value: isinstance(value, Mapping) and all(isinstance(key, str) for key in value),
    }
    if any(key in raw and not valid(raw[key]) for key, valid in checks.items()):
        return None
    record: dict[str, Any] = {key: raw[key] for key in ("kind", "change_id", "key", "name")}
    record["sources"] = list(raw["sources"])
    # Copies, so that the record never shares a list or a mapping with the stored document.
    record.update({key: dict(raw[key]) if key == "facts" else list(raw[key]) if key == "flags" else raw[key]
                   for key in (*checks, "before", "after") if key in raw})
    return cast(PendingChange, record)


def decode_queued_alert(raw: Any, node_ids: Collection[str]) -> QueuedAlert | None:
    """A stored notification of the alert queue, or None when it cannot be sent as it is.

    An absence alert names an equipment still in the topology; a notification of a rule
    carries its own text. Both say how far their sending went and how many times it failed.
    """
    if not (isinstance(raw, Mapping) and raw.get("phase") in PHASES and _text(raw.get("at"))
            and _optional_text(raw.get("target")) and _optional_text(raw.get("origin"))
            and ("failures" not in raw or _count(raw["failures"]))):
        return None
    if raw.get("kind") == "group":
        if not (all(_text(raw.get(key)) for key in ("notification_id", "title", "message"))
                and raw.get("purpose", "group") in ("group", "address")):
            return None
        fields: tuple[str, ...] = ("kind", "notification_id", "title", "message", "purpose")
    elif (_text(raw.get("node")) and raw["node"] in node_ids and _count(raw.get("minutes")) and _text(raw.get("source"))
            and (raw.get("elapsed") is None or _number(raw["elapsed"]))
            and all(isinstance(raw.get(key, False), bool) for key in ("recovery", "quiet"))):
        fields = ("node", "minutes", "source", "recovery", "quiet")
    else:
        return None
    intent: dict[str, Any] = {key: raw[key] for key in (*fields, "at", "phase", "target", "origin", "failures") if key in raw}
    if "node" in fields:
        intent["elapsed"] = raw.get("elapsed")
    return cast(QueuedAlert, intent)


def decode_list[T](raw: Any, decode: Callable[[Any], T | None]) -> tuple[list[T], int]:
    """The records of a stored list that can be read, and how many were set aside."""
    if not isinstance(raw, list):
        return [], 0 if raw is None else 1
    kept = [record for item in raw if (record := decode(item)) is not None]
    return kept, len(raw) - len(kept)

