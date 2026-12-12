"""The address plan of each network: declared ranges, how each address is assigned, who occupies what.

Everything declared here is the administrator's word, never read from a router and never
written to one: the range a router's DHCP server hands out (which may cover the whole
network), optional static ranges, and for each equipment whether its address is dynamic,
reserved (fixed by DHCP on the router) or set on the equipment itself. The occupancy comes
from the address readings: the address each record follows, and the devices the inventory
sees without a record.

The plan compares the two: a supervised equipment whose address may change at any lease, a
fixed address inside the range DHCP hands out, an address in use outside every declared
range, a device nobody knows. It also bounds the address sweep: once ranges are declared
for a network the sweep asks only those ranges and the addresses already known outside them.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from ipaddress import IPv4Address, IPv4Network
from typing import Any

import probatio as vol

ASSIGNMENTS = ("dynamic", "reserved", "static")
# The records that own a network: its ranges are declared on them.
NETWORK_OWNERS = ("router", "gateway")
MAX_STATIC_RANGES = 8
# A network larger than this is described by its counts and findings, without one cell per address.
GRID_LIMIT = 1024
RANGE_FIELDS = ("dhcp_range", "static_ranges")
_PRIVATE = tuple(IPv4Network(block) for block in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
_SPAN_LIMIT = 65536


def _range(value: Any) -> tuple[int, int]:
    """One declared range as two integers, or `vol.Invalid` when it cannot be one."""
    if not isinstance(value, (list, tuple)) or len(value) != 2 or not all(isinstance(end, str) for end in value):
        raise vol.Invalid("A range is a first and a last address")
    try:
        first, last = (IPv4Address(end) for end in value)
    except ValueError as err:
        raise vol.Invalid("A range is made of IPv4 addresses") from err
    if first > last or int(last) - int(first) >= _SPAN_LIMIT:
        raise vol.Invalid("A range goes from a first address to a later one")
    if not any(first in block and last in block for block in _PRIVATE):
        raise vol.Invalid("A range stays inside one private network")
    return int(first), int(last)


def validated_ranges(record: dict[str, Any]) -> dict[str, Any]:
    """Refuse a record whose declared ranges cannot be read; the addresses are stored in their canonical form."""
    if "ip_assignment" in record and record["ip_assignment"] not in ASSIGNMENTS:
        raise vol.Invalid("Unknown address assignment", path=["ip_assignment"])
    if not any(field in record for field in RANGE_FIELDS):
        return record
    if record.get("node_type") not in NETWORK_OWNERS:
        raise vol.Invalid("Ranges are declared on a router or a gateway", path=["dhcp_range"])
    spans: list[tuple[int, int]] = []
    if "dhcp_range" in record:
        try:
            spans.append(_range(record["dhcp_range"]))
        except vol.Invalid as err:
            raise vol.Invalid(str(err), path=["dhcp_range"]) from err
        record["dhcp_range"] = [str(IPv4Address(end)) for end in spans[0]]
    if "static_ranges" in record:
        declared = record["static_ranges"]
        if not isinstance(declared, (list, tuple)) or len(declared) > MAX_STATIC_RANGES:
            raise vol.Invalid("Too many static ranges", path=["static_ranges"])
        try:
            static = [_range(item) for item in declared]
        except vol.Invalid as err:
            raise vol.Invalid(str(err), path=["static_ranges"]) from err
        record["static_ranges"] = [[str(IPv4Address(end)) for end in span] for span in static]
        spans.extend(static)
    ordered = sorted(spans)
    if any(later[0] <= earlier[1] for earlier, later in zip(ordered, ordered[1:], strict=False)):
        raise vol.Invalid("Ranges overlap", path=["static_ranges"])
    return record


def without_ranges(record: dict[str, Any]) -> dict[str, Any]:
    """A record that owns no network declares no range."""
    if record.get("node_type") not in NETWORK_OWNERS:
        for field in RANGE_FIELDS:
            record.pop(field, None)
    return record


def declared(record: Mapping[str, Any]) -> dict[str, Any]:
    """What one router declares, as the range window reads and sends it."""
    return {"dhcp_range": list(record["dhcp_range"]) if record.get("dhcp_range") else None,
            "static_ranges": [list(span) for span in record.get("static_ranges", ())]}


def _spans(record: Mapping[str, Any]) -> tuple[tuple[int, int] | None, list[tuple[int, int]]]:
    dhcp = record.get("dhcp_range")
    return (tuple(int(IPv4Address(end)) for end in dhcp) if dhcp else None,  # type: ignore[return-value]
            [(int(IPv4Address(first)), int(IPv4Address(last))) for first, last in record.get("static_ranges", ())])


def handed_out(records: Iterable[Mapping[str, Any]], address: str) -> bool:
    """Whether an address lies in a declared DHCP range: without a reservation it may be given to another device."""
    try:
        value = int(IPv4Address(address))
    except ValueError:
        return False
    for record in records:
        dhcp, _ = _spans(record) if record.get("node_type") in NETWORK_OWNERS else (None, [])
        if dhcp is not None and dhcp[0] <= value <= dhcp[1]:
            return True
    return False


def plan_network(record: Mapping[str, Any], host_networks: Sequence[IPv4Network]) -> IPv4Network | None:
    """The network a router or gateway owns: the LAN it declares, else the host's network that holds its address."""
    address = record.get("ip")
    try:
        ip = IPv4Address(address) if address else None
    except ValueError:
        ip = None
    declared_lans = []
    for token in str(record.get("lan_subnets") or "").split():
        try:
            declared_lans.append(IPv4Network(token, strict=False))
        except ValueError:
            continue
    for network in declared_lans:
        if ip is None or ip in network:
            return network
    if ip is not None:
        for network in host_networks:
            if ip in network:
                return network
    return None


def owners(records: Iterable[Mapping[str, Any]], host_networks: Sequence[IPv4Network]) -> list[tuple[Mapping[str, Any], IPv4Network]]:
    """Each network of the tree with the record that owns it; a network two records could own goes to the first by name."""
    found: dict[IPv4Network, Mapping[str, Any]] = {}
    for record in sorted(records, key=lambda item: (item.get("node_type") != "router", str(item.get("name", "")).casefold(), item["node_id"])):
        if record.get("node_type") not in NETWORK_OWNERS or record.get("inventory_hidden"):
            continue
        network = plan_network(record, host_networks)
        if network is not None and network.prefixlen < 31:
            found.setdefault(network, record)
    return [(record, network) for network, record in sorted(found.items(), key=lambda item: (int(item[0].network_address), item[0].prefixlen))]


def sweep_scope(records: Iterable[Mapping[str, Any]], host_networks: Sequence[IPv4Network],
                known: Iterable[str]) -> dict[IPv4Network, list[IPv4Address]]:
    """For each host network whose ranges are declared, the addresses a sweep asks: the ranges, and what is already known outside them.

    A network without a declared range is absent: the sweep covers it whole, as before.
    """
    seen = []
    for address in known:
        try:
            seen.append(IPv4Address(address))
        except ValueError:
            continue
    scope: dict[IPv4Network, list[IPv4Address]] = {}
    for record, network in owners(records, host_networks):
        dhcp, static = _spans(record)
        spans = [span for span in ([dhcp] if dhcp else []) + static]
        if not spans or network not in host_networks:
            continue
        low, high = int(network.network_address) + 1, int(network.broadcast_address) - 1
        asked = {value for first, last in spans for value in range(max(first, low), min(last, high) + 1)}
        asked.update(int(address) for address in seen if address in network and low <= int(address) <= high)
        scope[network] = [IPv4Address(value) for value in sorted(asked)]
    return scope


def _kind(record: Mapping[str, Any], owner: str, tracking: str) -> str:
    if record["node_id"] == owner:
        return "router"
    assignment = record.get("ip_assignment", "dynamic")
    if assignment in ("reserved", "static"):
        return str(assignment)
    return "unreserved" if tracking == "supervise" else "dynamic"


def address_plans(records: Sequence[Mapping[str, Any]], host_networks: Sequence[IPv4Network],
                  unknown: Sequence[Mapping[str, Any]], changes: Mapping[str, Mapping[str, Any]],
                  tracking: Mapping[str, str]) -> list[dict[str, Any]]:
    """The plan of each network: its ranges, who occupies which address, and what the declarations contradict.

    `unknown` lists the devices the inventory sees without a record (`ip`, `name`),
    `changes` the fixed addresses that changed (per record: `at`, `before`, `after`) and
    `tracking` how each record is tracked. An ignored record occupies its address without
    being asked for anything.
    """
    plans = []
    for owner, network in owners(records, host_networks):
        dhcp, static = _spans(owner)
        low, high = int(network.network_address) + 1, int(network.broadcast_address) - 1
        ranged = dhcp is not None or bool(static)

        def inside(value: int, span: tuple[int, int] | None) -> bool:
            return span is not None and span[0] <= value <= span[1]

        addresses: list[dict[str, Any]] = []
        findings: dict[str, list[Any]] = {"unreserved": [], "changed": [], "static_in_dhcp": [], "outside": [], "unknown": []}
        taken: set[int] = set()
        for record in records:
            try:
                value = int(IPv4Address(record.get("ip") or ""))
            except ValueError:
                continue
            if not low - 1 <= value <= high + 1 or IPv4Address(value) not in network or value in taken:
                continue
            taken.add(value)
            key = record["node_id"]
            state = tracking.get(key, "supervise")
            kind = "ignored" if state == "ignore" else _kind(record, owner["node_id"], state)
            addresses.append({"ip": str(IPv4Address(value)), "kind": kind, "node_id": key})
            if kind == "unreserved":
                findings["unreserved"].append(key)
            if kind == "static" and inside(value, dhcp):
                findings["static_in_dhcp"].append(key)
            if ranged and kind not in ("router", "ignored") and not inside(value, dhcp) and not any(inside(value, span) for span in static):
                findings["outside"].append(key)
            change = changes.get(key)
            if kind in ("reserved", "static") and change:
                findings["changed"].append({"node_id": key, "at": change["at"], "before": change["before"], "after": change["after"]})
        for device in unknown:
            try:
                value = int(IPv4Address(device.get("ip") or ""))
            except ValueError:
                continue
            if IPv4Address(value) not in network or value in taken:
                continue
            taken.add(value)
            entry = {"ip": str(IPv4Address(value)), "kind": "unknown", "name": str(device.get("name") or "")[:120]}
            addresses.append(entry)
            findings["unknown"].append({"ip": entry["ip"], "name": entry["name"],
                                        **({"in_static": True} if any(inside(value, span) for span in static) else {})})
        addresses.sort(key=lambda item: int(IPv4Address(item["ip"])))
        kinds = [item["kind"] for item in addresses]
        size = max(high - low + 1, 0)
        plans.append({
            "node_id": owner["node_id"], "network": str(network), "first": str(IPv4Address(low)), "size": size,
            "grid": size <= GRID_LIMIT,
            **declared(owner),
            # The whole network is handed out by DHCP: every address but the router's own lies in the DHCP range.
            "all_dhcp": dhcp is not None and not static and all(inside(value, dhcp) for value in range(low, high + 1)
                                                               if str(IPv4Address(value)) != owner.get("ip")),
            "counts": {"occupied": len(addresses), "free": max(size - len(addresses), 0),
                       **{kind: kinds.count(kind) for kind in ("reserved", "static", "dynamic", "unreserved", "unknown", "ignored")
                          if kind in kinds}},
            "addresses": addresses,
            "findings": {name: found for name, found in findings.items() if found},
        })
    return plans
