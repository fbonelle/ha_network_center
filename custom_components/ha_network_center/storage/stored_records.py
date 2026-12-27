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
from typing import Any, Literal, NotRequired, TypedDict, cast

from homeassistant.util import dt as dt_util

from ..model.finite import is_finite

# How far a notification waiting in the queue went: ready to send, or being sent when it stopped.
# A tuple: a damaged value may be a list or a mapping, which a set refuses to look up.
PHASES = ("ready", "sending")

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


class Notice(TypedDict):
    """A notification of an alert rule, or of the backbone address alert, waiting to be sent."""

    notification_id: str
    purpose: Literal["group", "address", "version", "week"]
    title: str
    message: str
    at: float
    # Where its recipients are set: a rule's scope, ``address``, or ``default``.
    origin: str
    # The recipients that have it, those that could not be reached, and those being written to.
    told: list[str]
    failed: list[str]
    sending: list[str]
    # Whether Home Assistant shows it.
    shown: bool


def _text(value: Any) -> bool:
    return isinstance(value, str)


def _optional_text(value: Any) -> bool:
    return value is None or isinstance(value, str)


def _count(value: Any) -> bool:
    """A whole number, never a boolean (which Python counts as one)."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _number(value: Any) -> bool:
    return is_finite(value)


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


def decode_notice(raw: Any) -> Notice | None:
    """A stored notification waiting to be sent, or None when it cannot be sent as it is.

    One being sent when Home Assistant stopped may have arrived: its recipient counts as told,
    and Home Assistant shows it.
    """
    if not (isinstance(raw, Mapping) and all(_text(raw.get(key)) for key in ("notification_id", "title", "message", "origin"))
            and raw.get("purpose") in ("group", "address", "version", "week") and _number(raw.get("at")) and isinstance(raw.get("shown", False), bool)
            and all(isinstance(raw.get(key, []), list) and all(map(_text, raw.get(key, []))) for key in ("told", "failed", "sending"))):
        return None
    sending = list(raw.get("sending", []))
    return {"notification_id": raw["notification_id"], "purpose": raw["purpose"], "title": raw["title"], "message": raw["message"],
            "at": float(raw["at"]), "origin": raw["origin"], "told": [*raw.get("told", []), *sending],
            "failed": [*raw.get("failed", []), *sending], "sending": [], "shown": raw.get("shown", False)}


def decode_former_alert(raw: Any, node_ids: Collection[str]) -> dict[str, Any] | None:
    """An alert a version before 2026.12.3.13 had queued, or None when a field cannot be read.

    An absence alert names an equipment still in the topology; a notification of a rule
    carries its own text (``kind`` is then ``group``).
    """
    if not (isinstance(raw, Mapping) and raw.get("phase") in PHASES and _text(raw.get("at"))
            and _optional_text(raw.get("target")) and _optional_text(raw.get("origin"))):
        return None
    if raw.get("kind") == "group":
        return dict(raw) if all(_text(raw.get(key)) for key in ("notification_id", "title", "message")) and raw.get("purpose", "group") in ("group", "address") else None
    sound = (_text(raw.get("node")) and raw["node"] in node_ids and _count(raw.get("minutes")) and _text(raw.get("source"))
             and (raw.get("elapsed") is None or _number(raw["elapsed"])) and all(isinstance(raw.get(key, False), bool) for key in ("recovery", "quiet")))
    return {"elapsed": None, **raw} if sound else None


def former_notice(raw: Mapping[str, Any]) -> Notice:
    """A notification a version before 2026.12.3.13 had queued, as it is kept now."""
    moment = dt_util.parse_datetime(raw["at"])
    sending = [raw["target"]] if raw["phase"] == "sending" and raw.get("target") else []
    return {"notification_id": raw["notification_id"], "purpose": raw.get("purpose", "group"), "title": raw["title"], "message": raw["message"],
            "at": moment.timestamp() if moment is not None else dt_util.utcnow().timestamp(), "origin": raw.get("origin") or "default",
            "told": sending, "failed": sending[:], "sending": [], "shown": False}


def _labelled(value: Any) -> bool:
    """A value with the source that gave it: an identity field or the name a probe proposes."""
    return isinstance(value, Mapping) and _text(value.get("value")) and _text(value.get("source"))


def _address_change(value: Any) -> bool:
    """A replaced address kept to review: when, and both addresses."""
    return isinstance(value, Mapping) and _number(value.get("at")) and _text(value.get("before")) and _text(value.get("after"))


def _address_gap(value: Any) -> bool:
    """A source that lists the equipment without its address, and since when."""
    return isinstance(value, Mapping) and _text(value.get("source")) and _number(value.get("since"))


def _identity_pending(value: Any) -> bool:
    """An identity that waits to have held before the Journal tells it: the one last told, the new one, since when, and who gave it."""
    return (isinstance(value, Mapping) and _text(value.get("before")) and _text(value.get("value")) and _number(value.get("since"))
            and _texts(value.get("sources")))


def _told_day(value: Any) -> bool:
    """How many identity and name lines an equipment told on one day."""
    return isinstance(value, Mapping) and all(_count(value.get(key)) and _number(value[key]) for key in ("day", "count"))


# The facts the address readings keep per equipment, each with the type its writer gives it.
def _address_times(value: Any) -> bool:
    """When each MAC address of an equipment was last seen."""
    return isinstance(value, Mapping) and all(isinstance(mac, str) and _number(at) for mac, at in value.items())


_ADDRESS_FIELDS: dict[str, Callable[[Any], bool]] = {
    "ip": _text, "ip_source": _optional_text, "ip_at": _number, "gave": _texts,
    "known_since": _number, "seen_at": _number, "gap": _address_gap, "trackers": _texts,
    "hostname": _text, "reverse_name": _text, "reverse_at": _number, "snmp_description": _text,
    "probe_name": _labelled, "manufacturer": _labelled, "model": _labelled,
    "mac_seen": _address_times, "left_out": _texts,
    "backbone_change": _address_change, "fixed_change": _address_change,
    "identity_pending": _identity_pending, "told_day": _told_day,
}


# The fields this version reads of each fact that is a mapping; the others read a value and its source.
_MAPPING_FIELDS = {"backbone_change": ("at", "before", "after"), "fixed_change": ("at", "before", "after"), "gap": ("source", "since"),
                   "identity_pending": ("before", "value", "since", "sources"), "told_day": ("day", "count")}


def decode_address_state(raw: Any) -> tuple[dict[str, Any] | None, int]:
    """What the address readings kept for one equipment, and how many of its facts were set aside.

    Each fact stands on its own: one of the wrong type, or a date that is not a finite number,
    is set aside alone and the equipment keeps the others, so a damaged review or gap never
    takes its address or its identity with it. A fact this version does not know is left out
    without being counted. A state that is not a mapping is set aside whole, as one.
    """
    if not isinstance(raw, Mapping):
        return None, 1
    state: dict[str, Any] = {}
    rejected = 0
    for key, valid in _ADDRESS_FIELDS.items():
        if key not in raw:
            continue
        value = raw[key]
        if not valid(value):
            rejected += 1
        elif key == "mac_seen":
            state[key] = dict(value)
        elif isinstance(value, Mapping):
            # Only the fields this version reads, copied so that nothing is shared with the stored document.
            fields = _MAPPING_FIELDS.get(key, ("value", "source"))
            state[key] = {field: list(value[field]) if isinstance(value[field], list) else value[field] for field in fields}
        else:
            state[key] = list(value) if isinstance(value, list) else value
    return state, rejected


# The Journal lines the daily search for recurring patterns writes.
PATTERN_KINDS = ("recurring_latency", "recurring_wan", "recurring_lan", "recurring_degraded")


def _pattern_line(raw: Any) -> dict[str, Any] | None:
    """One Journal line of a recurring pattern as its store keeps it: its kind, then what the Journal is told."""
    if not isinstance(raw, Mapping) or not isinstance(facts := raw.get("facts"), Mapping):
        return None
    line = decode_pending_change({**facts, "kind": raw.get("kind")}, PATTERN_KINDS)
    return None if line is None else {"kind": line["kind"], "facts": {key: value for key, value in line.items() if key != "kind"}}


def decode_patterns(raw: Any) -> tuple[dict[str, Any], int]:
    """What the daily search for recurring patterns kept, and how many of its parts were set aside.

    The day of the last search, the patterns it found (``keys``), the thresholds it was made
    with (``limits``) and the Journal lines still to write (``pending``). A line that cannot
    be written as it is is set aside alone: the ones behind it still leave. A day that cannot
    be read is none, so the search is made again. Patterns or thresholds that cannot be read
    leave nothing to compare the next search with: they come back as no pattern under no
    threshold, which makes that search take what it finds as it is, without a Journal line,
    rather than tell every pattern as a new one.
    """
    if not isinstance(raw, Mapping):
        return {}, 0 if raw is None else 1
    kept: dict[str, Any] = {}
    rejected = 0
    if "day" in raw:
        if isinstance(raw["day"], str):
            kept["day"] = raw["day"]
        else:
            rejected += 1
    keys, limits = raw.get("keys"), raw.get("limits")
    sound = ("keys" not in raw or _texts(keys)) and ("limits" not in raw or isinstance(limits, list) and all(is_finite(item) for item in limits))
    if not sound:
        rejected += 1
        kept.update(keys=[], limits=[])
    else:
        kept.update({name: list(raw[name]) for name in ("keys", "limits") if name in raw})
    kept["pending"], set_aside = decode_list(raw.get("pending"), _pattern_line)
    return kept, rejected + set_aside


def decode_list[T](raw: Any, decode: Callable[[Any], T | None]) -> tuple[list[T], int]:
    """The records of a stored list that can be read, and how many were set aside."""
    if not isinstance(raw, list):
        return [], 0 if raw is None else 1
    kept = [record for item in raw if (record := decode(item)) is not None]
    return kept, len(raw) - len(kept)

