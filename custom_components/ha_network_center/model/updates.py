"""Generate field-level updates between consecutive in-memory revisions."""

from __future__ import annotations

from typing import Any


def snapshot_delta(previous: dict[str, Any], current: dict[str, Any], revision: int) -> dict[str, Any] | None:
    """Return a delta, or None when the receiver needs a fresh baseline.

    A row leaves out the fields it has nothing for (no news, no last answer, no address
    missing...), so a row gains and loses fields as its equipment changes state. A field that
    appears is in ``node_changes`` with its value; a field that goes is named in
    ``node_removed`` (row identifier → fields), present only when a row lost one. The
    receiver needs the whole snapshot only when the configuration or the list of rows changed.
    """
    if previous.get("configuration_revision") != current["configuration_revision"] or not previous:
        return None
    before, after = previous["nodes"], current["nodes"]
    if len(before) != len(after):
        return None
    updates: dict[str, dict[str, Any]] = {}
    removed: dict[str, list[str]] = {}
    for old, new in zip(before, after, strict=True):
        if old["node_id"] != new["node_id"]:
            return None
        if old != new:
            if changed := {key: value for key, value in new.items() if key not in old or value != old[key]}:
                updates[new["node_id"]] = changed
            if gone := sorted(old.keys() - new.keys()):
                removed[new["node_id"]] = gone
    delta = {"base_revision": revision, "revision": revision + 1, "node_changes": updates,
             "changes": {key: value for key, value in current.items() if key != "nodes" and value != previous.get(key)}}
    if removed:
        delta["node_removed"] = removed
    return delta
