"""Changes applied to several configured records at once, independent of the WebSocket layer.

The Administration equipment table moves records under another parent or changes their
tracking in one write, the placement dialog stops or resumes asking for the access
point of clients that no source names, and the To do section declares switches without
a network address. These helpers compute the new records; the caller
validates the resulting graph and writes the configuration entry.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from typing import Any

# The fields of a bulk change, as the update_nodes command accepts them.
CHANGE_FIELDS = frozenset({"parent_id", "link", "tracking", "access_point_unknown", "link_unknown", "name", "unmanaged", "ip_assignment"})

# The equipment that serves Wi-Fi clients.
RADIO_HUBS = frozenset({"gateway", "router", "access_point"})


def tracking(record: Mapping[str, Any]) -> str:
    """How a record is tracked: ignored (kept outside the tree), observed only, or supervised."""
    if record.get("inventory_hidden"):
        return "ignore"
    return "observe" if record.get("importance") == "ignored" else "supervise"


def still_referenced(observer: str | None, records: Mapping[str, Mapping[str, Any]], selected: Collection[str]) -> bool:
    """Whether a record about to be ignored is the observer, or a parent or router of another one."""
    moved = set(selected)
    return observer in moved or any(
        record.get(key) in moved for uid, record in records.items() if uid not in moved
        for key in ("parent_id", "tracker_router_id", "assigned_router_id"))


def branch_of(records: Iterable[Mapping[str, Any]], roots: Collection[str]) -> list[tuple[str, int]]:
    """The records declared under some records, at every level, each with its depth under them.

    In the order of the tree: each record comes before what it carries. A root that lies
    under another one is not listed again.
    """
    children: dict[str, list[str]] = {}
    for record in records:
        if parent := record.get("parent_id"):
            children.setdefault(parent, []).append(record["node_id"])
    found: list[tuple[str, int]] = []
    seen = set(roots)
    # A stack rather than a recursion: a tree of a thousand records may be one long chain.
    waiting = [(child, 1) for root in reversed(list(roots)) for child in reversed(children.get(root, []))]
    while waiting:
        node, depth = waiting.pop()
        if node not in seen:
            seen.add(node)
            found.append((node, depth))
            waiting.extend((child, depth + 1) for child in reversed(children.get(node, [])))
    return found


def parent_choices(records: Collection[Mapping[str, Any]], removed: Collection[str]) -> list[str]:
    """The records that can take what the removed ones carry: neither removed nor under one of them."""
    below = {*removed, *(node for node, _ in branch_of(records, removed))}
    return [record["node_id"] for record in records if record["node_id"] not in below and not record.get("inventory_hidden")]


def _router_above(records: Mapping[str, Mapping[str, Any]], node: str | None, gone: Collection[str]) -> str | None:
    """The first router or gateway left above a record."""
    seen = set()
    while node and node in records and node not in seen:
        if node not in gone and records[node].get("node_type") in ("gateway", "router"):
            return node
        seen.add(node)
        node = records[node].get("parent_id")
    return None


def without_records(records: Collection[Mapping[str, Any]], observer: str | None, removed: Collection[str],
                    parent: str | None, wireless: Collection[str] = ()) -> tuple[list[dict[str, Any]], str | None]:
    """The records left once some are removed, and the observer left.

    What the removed ones carried directly goes under ``parent``, or under nothing. A Wi-Fi
    client (``wireless``) never goes under equipment without a radio: it stays on the network of
    the router above and waits for an access point. A record on the network of a removed router
    leaves it, and stops reading the tracker that router reported. Raises ``ValueError`` for a
    parent that cannot take them.
    """
    gone = set(removed)
    if parent is not None and parent not in parent_choices(records, gone):
        raise ValueError("invalid_placement")
    by_id = {record["node_id"]: record for record in records}
    radio = parent is not None and by_id[parent].get("node_type") in RADIO_HUBS
    kept = []
    for record in records:
        if record["node_id"] in gone:
            continue
        left = dict(record)
        if left.get("parent_id") in gone:
            waiting = parent is not None and not radio and left["node_id"] in wireless
            left = edited_record(left, {"parent_id": None if waiting else parent})
            if waiting and (router := _router_above(by_id, parent, gone)):
                left["assigned_router_id"] = router
        if left.get("tracker_router_id") in gone:
            for field in ("tracker_router_id", "router_tracker"):
                left.pop(field, None)
        if left.get("assigned_router_id") in gone:
            left.pop("assigned_router_id")
        kept.append(left)
    return kept, None if observer in gone else observer


def edited_record(record: Mapping[str, Any], change: Mapping[str, Any]) -> dict[str, Any]:
    """Apply one bulk change to a copy of a record, leaving the fields it does not name."""
    result = dict(record)
    if "parent_id" in change:
        if change["parent_id"] != record.get("parent_id"):
            # Attached elsewhere, the record is no longer on its former port.
            result.pop("parent_port", None)
        if change["parent_id"] is None:
            result.pop("parent_id", None)
        else:
            result["parent_id"] = change["parent_id"]
            result.pop("is_root", None)
            # A declared parent replaces a membership of the router's network alone, and
            # answers the question of the access point.
            result.pop("assigned_router_id", None)
            result.pop("access_point_unknown", None)
            result.pop("link_unknown", None)
            if "link" in change:
                result["link_confirmed"] = True
    if "link" in change:
        result["link"] = change["link"]
        # A declared link answers the question of the link.
        if change["link"] != "unknown":
            result.pop("link_unknown", None)
        # A declared speed describes a cable only.
        if change["link"] != "wired":
            result.pop("speed_mbps", None)
        if change["link"] in ("wifi", "mesh"):
            result.pop("parent_port", None)
    if change.get("link_unknown") is True:
        result["link_unknown"] = True
    elif "link_unknown" in change:
        result.pop("link_unknown", None)
    if change.get("access_point_unknown") is True:
        result["access_point_unknown"] = True
    elif "access_point_unknown" in change:
        result.pop("access_point_unknown", None)
    if "name" in change:
        result["name"] = change["name"].strip() or result["name"]
    if change.get("unmanaged") is True:
        result["unmanaged"] = True
    elif "unmanaged" in change:
        result.pop("unmanaged", None)
    if change.get("ip_assignment") == "dynamic":
        # Dynamic is what an absent field means.
        result.pop("ip_assignment", None)
    elif "ip_assignment" in change:
        result["ip_assignment"] = change["ip_assignment"]
    _apply_tracking(result, change.get("tracking"))
    return result


def with_setting(record: Mapping[str, Any], changes: Mapping[str, Any]) -> dict[str, Any]:
    """The record as a form or the tracking window would save it: named fields replaced, emptied ones removed."""
    result = {key: value for key, value in record.items() if key not in changes}
    result.update({key: value for key, value in changes.items() if key != "tracking" and value not in (None, "", False)})
    _apply_tracking(result, changes.get("tracking"))
    return result


def _apply_tracking(record: dict[str, Any], choice: str | None) -> None:
    if choice == "ignore":
        record["inventory_hidden"] = True
    elif choice is not None:
        record.pop("inventory_hidden", None)
        if choice == "observe":
            record["importance"] = "ignored"
        elif record.get("importance") == "ignored":
            record["importance"] = "normal"
