"""Changes of address on the backbone: what counts, who is told and what stays to review.

Every replaced address is told in the Journal, whatever the equipment. A backbone equipment
(a gateway, router, switch or access point, or any parent of other equipment) is different:
probes, port forwards and bookmarks aim at its address. Its change is marked in the Journal,
kept to review for a week under Administration, and, when the administrator turned the alert
on, notified once through the queue of the other alerts.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

BACKBONE_ROLES = frozenset({"gateway", "router", "switch", "access_point"})
# A change stays to review this long, unless the administrator acknowledges it sooner.
REVIEW_SECONDS = 7 * 86400


def dependents(records: Mapping[str, Mapping[str, Any]]) -> dict[str, int]:
    """How many records are declared below each parent, at any depth."""
    children: dict[str, list[str]] = {}
    for key, record in records.items():
        parent = record.get("parent_id")
        if isinstance(parent, str) and parent in records and parent != key:
            children.setdefault(parent, []).append(key)
    counts: dict[str, int] = {}
    for start, below in children.items():
        seen = {start}
        stack = list(below)
        while stack:
            key = stack.pop()
            if key in seen:
                continue
            seen.add(key)
            stack.extend(children.get(key, ()))
        counts[start] = len(seen) - 1
    return counts


def is_backbone(record: Mapping[str, Any], carried: Mapping[str, int]) -> bool:
    return record.get("node_type") in BACKBONE_ROLES or bool(carried.get(record["node_id"]))


def silenced(snapshot: Mapping[str, Any], key: str) -> bool:
    """No alert while supervision is paused or the equipment is under maintenance, its own or inherited."""
    if snapshot.get("paused_since"):
        return True
    row = next((item for item in snapshot.get("nodes", ()) if item.get("node_id") == key), None)
    if row is None:
        return False
    return bool(row.get("maintenance") or row.get("maintenance_inherited") or row.get("effective_status") == "maintenance")


def pending_reviews(states: Mapping[str, Mapping[str, Any]], records: Mapping[str, Mapping[str, Any]],
                    now: float, review_seconds: float = REVIEW_SECONDS) -> list[dict[str, Any]]:
    """The backbone address changes still to review (a week by default) that nobody acknowledged, newest first."""
    found = []
    for key, state in states.items():
        change: Any = state.get("backbone_change")
        if key in records and isinstance(change, dict) and now - change.get("at", 0) < review_seconds:
            found.append({"node_id": key, "at": change["at"], "before": change["before"], "after": change["after"]})
    return sorted(found, key=lambda item: (-item["at"], item["node_id"]))
