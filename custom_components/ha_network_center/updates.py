"""Generate field-level updates between consecutive in-memory revisions."""

from __future__ import annotations

from typing import Any


def snapshot_delta(previous: dict[str, Any], current: dict[str, Any], revision: int) -> dict[str, Any] | None:
    """Return a delta, or None when the receiver needs a fresh baseline."""
    if previous.get("configuration_revision") != current["configuration_revision"] or not previous:
        return None
    before, after = previous["nodes"], current["nodes"]
    if len(before) != len(after):
        return None
    updates = {}
    for old, new in zip(before, after, strict=True):
        if old["node_id"] != new["node_id"] or old.keys() != new.keys():
            return None
        if old != new:
            updates[new["node_id"]] = {key: value for key, value in new.items() if value != old[key]}
    return {"base_revision": revision, "revision": revision + 1, "node_changes": updates,
            "changes": {key: value for key, value in current.items() if key != "nodes" and value != previous[key]}}
