"""What a record takes when an administrator, or its MAC address, says which access point a router names.

Pure functions of the records and of the declared topology: the caller validates the
resulting graph and writes the configuration entry.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any
from uuid import UUID

from ..const import ACCESS_POINTS_LEFT
from .declared_radios import RADIO_NODES, ap_name, reported_names
from .models import Node
from .topology import Topology

# The names one record keeps at most, the oldest leaving first.
MAX_NAMES = 8


def name_key(name: str) -> str:
    """The name, or the MAC address, of an access point as two readings of it are compared."""
    return ap_name(name)


def left_access_points(options: Mapping[str, Any]) -> list[list[str]]:
    """The access points an administrator does not know, ``[router, name or MAC address]`` each, read one by one."""
    stored = options.get(ACCESS_POINTS_LEFT)
    return [item for item in stored if isinstance(item, list) and len(item) == 2 and all(isinstance(value, str) for value in item)
            ] if isinstance(stored, list) else []


def serves_below(topology: Topology, node: Node, router: UUID) -> dict[str, str] | None:
    """What a record must change to serve clients below a router, or None when it cannot be that access point.

    Radio equipment declared below the router changes nothing. A record left as a plain
    device becomes an access point, and one that hangs from nothing is attached under the
    router. A record placed under another router, another router, a switch or a server is none.
    """
    changes = {}
    if node.node_type not in RADIO_NODES:
        if node.node_type != "device":
            return None
        changes["node_type"] = "access_point"
    if router not in topology.path(node.node_id, topology.roots[node.node_id]):
        if node.parent_id is not None or node.is_root or node.node_type not in ("access_point", "device"):
            return None
        changes["parent_id"] = str(router)
    return changes


def tree_records(topology: Topology, router: str, records: Collection[str]) -> list[str]:
    """The records declared below a router, itself included, among ``records``."""
    above = UUID(router)
    return [str(node.node_id) for node in topology.nodes.values() if str(node.node_id) in records and above in topology.nodes
            and above in topology.path(node.node_id, topology.roots[node.node_id])]


def with_name(records: Mapping[str, Mapping[str, Any]], scope: Collection[str], node: str | None, name: str) -> dict[str, dict[str, Any]]:
    """The records changed so that ``node`` alone holds a name its router gives, among those of ``scope``.

    Without ``node`` the name is taken from whoever holds it. Each answer gives the field to
    write, None withdrawing it.
    """
    changed: dict[str, dict[str, Any]] = {}
    for key in scope:
        names = reported_names(records[key].get("reported_ap_name"))
        kept = [held for held in names if name_key(held) != name_key(name)]
        if key == node:
            kept = names if len(kept) != len(names) else [*names, name.strip()][-MAX_NAMES:]
        if kept != names:
            changed[key] = {"reported_ap_name": "\n".join(kept) or None}
    return changed
