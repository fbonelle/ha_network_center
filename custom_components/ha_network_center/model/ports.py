"""Declared ports of a switch, and the declared capacity of the path to an equipment.

An unmanaged switch says nothing about its ports, so everything here is a declaration: how
many ports the switch has and their speed, which port an equipment is plugged into (the
child owns that number, like the rest of its uplink) and which port the switch uses towards
its own parent. The ports in use are deduced from the records declared under the switch.

The capacity of a path is the smallest declared capacity between an equipment and the top of
its network: the declared speed of each cable and the declared rate of the radio a Wi-Fi
client is served by. It is never a measurement, and a link without a declared capacity is
left out and counted.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from typing import TYPE_CHECKING, Any
from uuid import UUID

import probatio as vol

if TYPE_CHECKING:
    from .models import Node
    from .topology import Topology

MAX_PORTS = 256
MAX_SPEED_MBPS = 10_000_000
# What a switch declares about itself; `parent_port` is declared by the equipment plugged in.
SWITCH_PORT_FIELDS = ("port_count", "port_speed_mbps", "fast_port_count", "fast_port_speed_mbps", "uplink_port")
_WIRELESS = frozenset({"wifi", "mesh"})


def _whole(value: Any, low: int, high: int) -> bool:
    return type(value) is int and low <= value <= high


def validated_ports(record: dict[str, Any]) -> dict[str, Any]:
    """Refuse a record whose own port declaration cannot be read; other records are not looked at."""
    count: int = record.get("port_count", 0)
    if "port_count" in record and not _whole(count, 1, MAX_PORTS):
        raise vol.Invalid("Invalid port count", path=["port_count"])
    for field in ("port_speed_mbps", "fast_port_speed_mbps"):
        if field in record and not _whole(record[field], 1, MAX_SPEED_MBPS):
            raise vol.Invalid("Expected a positive integer in Mbit/s", path=[field])
    if any(field in record for field in SWITCH_PORT_FIELDS[1:]) and "port_count" not in record:
        raise vol.Invalid("Port details need a port count", path=["port_count"])
    if ("fast_port_count" in record) != ("fast_port_speed_mbps" in record):
        raise vol.Invalid("Faster ports need a count and a speed", path=["fast_port_count"])
    if "fast_port_count" in record:
        if not _whole(record["fast_port_count"], 1, count):
            raise vol.Invalid("Invalid count of faster ports", path=["fast_port_count"])
        if "port_speed_mbps" in record and record["fast_port_speed_mbps"] <= record["port_speed_mbps"]:
            raise vol.Invalid("Faster ports must be faster", path=["fast_port_speed_mbps"])
    if "uplink_port" in record and not _whole(record["uplink_port"], 1, count):
        raise vol.Invalid("Invalid uplink port", path=["uplink_port"])
    if "parent_port" in record and not _whole(record["parent_port"], 1, MAX_PORTS):
        raise vol.Invalid("Invalid port number", path=["parent_port"])
    return record


def port_errors(records: Iterable[Mapping[str, Any]]) -> list[tuple[str, str]]:
    """What a whole document gets wrong about ports, as (node_id, field) pairs.

    A declaration made in the port window or written in a YAML tree is checked against the
    other records: ports belong to a switch, a port number exists on the parent switch and is
    used once. Records saved before a later edit are read leniently instead (see `port_facts`).
    """
    by_id = {record["node_id"]: record for record in records}
    errors: list[tuple[str, str]] = []
    taken: dict[tuple[str, int], str] = {}
    for key, record in by_id.items():
        if any(field in record for field in SWITCH_PORT_FIELDS) and record.get("node_type") != "switch":
            errors.append((key, "port_count"))
        if "uplink_port" in record:
            if not record.get("parent_id"):
                errors.append((key, "uplink_port"))
            else:
                taken[(key, record["uplink_port"])] = key
    for key, record in by_id.items():
        if "parent_port" not in record:
            continue
        parent = by_id.get(record.get("parent_id") or "")
        port = record["parent_port"]
        if (parent is None or parent.get("node_type") != "switch" or record.get("link") in _WIRELESS
                or port > parent.get("port_count", 0) or (parent["node_id"], port) in taken):
            errors.append((key, "parent_port"))
            continue
        taken[(parent["node_id"], port)] = key
    return errors


def declared(records: Mapping[str, Mapping[str, Any]], switch: str) -> dict[str, Any]:
    """What one switch declares, as the port window reads and sends it: its ports and who is on which."""
    record = records[switch]
    ports = None
    if "port_count" in record:
        ports = {"count": record["port_count"],
                 **({"speed_mbps": record["port_speed_mbps"]} if "port_speed_mbps" in record else {}),
                 **({"fast": {"count": record["fast_port_count"], "speed_mbps": record["fast_port_speed_mbps"]}}
                    if "fast_port_count" in record else {}),
                 **({"uplink_port": record["uplink_port"]} if "uplink_port" in record else {})}
    return {"ports": ports, "assignments": {key: child["parent_port"] for key, child in sorted(records.items())
                                            if child.get("parent_id") == switch and "parent_port" in child}}


def applied(records: Mapping[str, Mapping[str, Any]], switch: str, ports: Mapping[str, Any] | None,
            assignments: Mapping[str, int | None]) -> dict[str, dict[str, Any]]:
    """The records a declaration changes: the switch, and the plugged records whose port it names or clears.

    Without ports the switch declares nothing any more, and no record keeps a port on it.
    A port given for a record that is not declared under the switch raises `ValueError`.
    """
    changed: dict[str, dict[str, Any]] = {}
    record = {key: value for key, value in records[switch].items() if key not in SWITCH_PORT_FIELDS}
    if ports is not None:
        record["port_count"] = ports["count"]
        if ports.get("speed_mbps") is not None:
            record["port_speed_mbps"] = ports["speed_mbps"]
        if ports.get("fast"):
            record["fast_port_count"], record["fast_port_speed_mbps"] = ports["fast"]["count"], ports["fast"]["speed_mbps"]
        if ports.get("uplink_port") is not None:
            record["uplink_port"] = ports["uplink_port"]
    changed[switch] = record
    children = {key for key, child in records.items() if child.get("parent_id") == switch}
    if set(assignments) - children:
        raise ValueError("A port names a record that is not declared under the switch")
    for key in children:
        child = dict(records[key])
        port = None if ports is None else assignments.get(key, child.get("parent_port"))
        if port is None:
            child.pop("parent_port", None)
        else:
            child["parent_port"] = port
        if child != records[key]:
            changed[key] = child
    return changed


def without_switch_ports(record: dict[str, Any]) -> dict[str, Any]:
    """A record that is not a switch declares no ports of its own."""
    if record.get("node_type") != "switch":
        for field in SWITCH_PORT_FIELDS:
            record.pop(field, None)
    return record


def _plugged(topology: Topology, switch: UUID) -> list[Node]:
    """The records declared under a switch that take one of its ports: every one that is not on Wi-Fi."""
    return [topology.nodes[child] for child in topology.children[switch] if topology.nodes[child].link not in _WIRELESS]


def _fastest(node: Node) -> int | None:
    speeds = [speed for speed in (node.port_speed_mbps, node.fast_port_speed_mbps) if speed]
    return max(speeds) if speeds else None


def port_facts(topology: Topology) -> tuple[dict[UUID, dict[str, Any]], dict[UUID, list[str]]]:
    """The ports of each switch that declares them, and what the declarations contradict.

    Ports: the declared count and speeds, how many are in use, the port of the uplink and of
    each plugged record that names one. Issues, per record: `ports_overflow` on a switch
    with more plugged records than ports, `port_speed_exceeded` on a record whose declared
    cable speed is above every port of its switch, `port_unknown` on a record whose port does
    not exist on its parent, `port_shared` on a record whose port another one already uses.
    """
    ports: dict[UUID, dict[str, Any]] = {}
    issues: dict[UUID, list[str]] = {}
    for key, node in topology.nodes.items():
        parent = topology.nodes.get(node.parent_id) if node.parent_id else None
        if node.parent_port is not None and (parent is None or parent.node_type != "switch" or not parent.port_count
                                             or node.parent_port > parent.port_count or node.link in _WIRELESS):
            issues.setdefault(key, []).append("port_unknown")
        if node.node_type != "switch" or not node.port_count:
            continue
        plugged = _plugged(topology, key)
        uplink = node.parent_id is not None and node.link not in _WIRELESS
        used = len(plugged) + (1 if uplink else 0)
        if used > node.port_count:
            issues.setdefault(key, []).append("ports_overflow")
        fastest = _fastest(node)
        seen: dict[int, UUID] = {node.uplink_port: key} if uplink and node.uplink_port else {}
        assigned: dict[str, int] = {}
        for child in sorted(plugged, key=lambda item: (item.name.casefold(), str(item.node_id))):
            if fastest and child.speed_mbps and child.speed_mbps > fastest:
                issues.setdefault(child.node_id, []).append("port_speed_exceeded")
            port = child.parent_port
            if port is None or port > node.port_count:
                continue
            if port in seen:
                issues.setdefault(child.node_id, []).append("port_shared")
                continue
            seen[port] = child.node_id
            assigned[str(child.node_id)] = port
        ports[key] = {
            "count": node.port_count, "used": min(used, node.port_count), "plugged": used,
            **({"speed_mbps": node.port_speed_mbps} if node.port_speed_mbps else {}),
            **({"fast": {"count": node.fast_port_count, "speed_mbps": node.fast_port_speed_mbps}}
               if node.fast_port_count else {}),
            **({"uplink_port": node.uplink_port} if node.uplink_port else {}),
            **({"assigned": assigned} if assigned else {}),
        }
    return ports, issues


def path_rates(topology: Topology, wifi_parents: Mapping[UUID, str], radio_rates: Mapping[UUID, int],
               cableless: Collection[UUID] = ()) -> dict[UUID, dict[str, Any]]:
    """The smallest declared capacity between each equipment and the top of its network.

    A hop is the link of one record towards what carries it: its declared parent, else the
    access point a reading or a deduction places it under (`wifi_parents`). Its capacity is
    the declared speed of a cable, or the declared rate of the radio that serves a Wi-Fi
    client (`radio_rates`); the cable of an access point that goes on without it (`cableless`)
    says nothing. The result names the hops from the equipment upwards, the
    smallest capacity and the record whose link holds it; an equipment whose path declares
    no capacity at all gets none.
    """
    def hop(node: Node) -> tuple[UUID | None, int | None]:
        if node.parent_id is not None:
            capacity = radio_rates.get(node.node_id) if node.link != "wired" else None if node.node_id in cableless else node.speed_mbps
            return node.parent_id, capacity
        if node.node_id in wifi_parents:
            try:
                return UUID(wifi_parents[node.node_id]), radio_rates.get(node.node_id)
            except ValueError:
                return None, None
        return None, None

    rates: dict[UUID, dict[str, Any]] = {}
    for key, start in topology.nodes.items():
        hops: list[dict[str, Any]] = []
        seen = {key}
        node = start
        while True:
            above, capacity = hop(node)
            if above is None or above in seen or above not in topology.nodes:
                break
            hops.append({"node_id": str(node.node_id), **({"mbps": capacity} if capacity else {})})
            seen.add(above)
            node = topology.nodes[above]
        declared = [item for item in hops if "mbps" in item]
        if not declared:
            continue
        limit = min(declared, key=lambda item: item["mbps"])
        rates[key] = {"mbps": limit["mbps"], "limit": limit["node_id"], "hops": hops}
    return rates
