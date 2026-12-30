"""The address plan of each network: declared ranges, how each address is assigned, who occupies what.

What is declared here is the administrator's word, never written to a router: the range a
router's DHCP server hands out (which may cover the whole network), optional static ranges,
and for each equipment whether its address is dynamic, reserved (fixed by DHCP on the
router) or set on the equipment itself. Where the integration of the router gives the
addresses it keeps (see ``reservations``), that list says which ones are reserved, not the
declaration. The occupancy comes from the address readings: the address each record follows,
and the devices the inventory sees without a record.

The plan compares them: a supervised equipment whose address may change at any lease, a
fixed address inside the range DHCP hands out, an address in use outside every declared
range, a device nobody knows, an address kept for an equipment that uses another one, a
reservation the router no longer holds, or holds for nobody known. It also bounds the
address sweep: once ranges are declared for a network the sweep asks only those ranges and
the addresses already known outside them.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from ipaddress import IPv4Address, IPv4Network
from types import MappingProxyType
from typing import Any

import probatio as vol

from .reservations import Reservations, assignment

ASSIGNMENTS = ("dynamic", "reserved", "static")
# The records that own a network: its ranges are declared on them.
NETWORK_OWNERS = ("router", "gateway")
MAX_STATIC_RANGES = 8
# A network larger than this is described by its counts and findings, without one cell per address.
GRID_LIMIT = 1024
RANGE_FIELDS = ("dhcp_range", "static_ranges")
_PRIVATE = tuple(IPv4Network(block) for block in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
_SPAN_LIMIT = 65536
# Declared ranges are listed address by address up to this many; beyond, only their count is kept.
SCOPE_LISTED = 2048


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
    return ((int(IPv4Address(dhcp[0])), int(IPv4Address(dhcp[1]))) if dhcp else None,
            [(int(IPv4Address(first)), int(IPv4Address(last))) for first, last in record.get("static_ranges", ())])


def handed_out(records: Iterable[Mapping[str, Any]], address: str, host_networks: Sequence[IPv4Network] = ()) -> bool:
    """Whether an address lies in the DHCP range declared for its network: without a reservation it may be given to another device.

    Only the record that owns a network counts: ranges kept on another router of the same
    network describe nothing.
    """
    try:
        ip = IPv4Address(address)
    except ValueError:
        return False
    for record, network in owners(records, host_networks):
        dhcp, _ = _spans(record)
        if dhcp is not None and ip in network and dhcp[0] <= int(ip) <= dhcp[1]:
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


def owners(records: Iterable[Mapping[str, Any]], host_networks: Sequence[IPv4Network],
           elsewhere: Mapping[str, IPv4Network] = MappingProxyType({})) -> list[tuple[Mapping[str, Any], IPv4Network]]:
    """Each network of the tree with the record that owns it; a network two records could own goes to the first by name.

    ``elsewhere`` gives the routers whose network an agent stands on while Home Assistant does
    not, each with that network: it is theirs, even when a network of here uses the same addresses.
    """
    found: dict[tuple[IPv4Network, str | None], Mapping[str, Any]] = {}
    for record in sorted(records, key=lambda item: (item.get("node_type") != "router", str(item.get("name", "")).casefold(), item["node_id"])):
        if record.get("node_type") not in NETWORK_OWNERS or record.get("inventory_hidden"):
            continue
        own = elsewhere.get(record["node_id"])
        network = own or plan_network(record, host_networks)
        if network is not None and network.prefixlen < 31:
            found.setdefault((network, record["node_id"] if own else None), record)
    return [(record, network) for (network, _), record in sorted(
        found.items(), key=lambda item: (int(item[0][0].network_address), item[0][0].prefixlen, item[0][1] or ""))]


def _on_network(owner: str, elsewhere: Mapping[str, IPv4Network], routers: Mapping[str, str]) -> Callable[[Mapping[str, Any]], bool]:
    """Whether a record, or a device without one (``site``), can stand on the network of ``owner``: its address alone cannot tell two networks of the same addresses."""
    def stands(item: Mapping[str, Any]) -> bool:
        key = item.get("node_id")
        router = str(item["site"]) if "site" in item else key if key in elsewhere else routers.get(str(key)) or item.get("assigned_router_id")
        return router == owner if owner in elsewhere else router not in elsewhere and "site" not in item
    return stands


def sweep_scope(records: Iterable[Mapping[str, Any]], host_networks: Sequence[IPv4Network],
                known: Iterable[str]) -> dict[IPv4Network, list[IPv4Address] | int]:
    """For each host network whose ranges are declared, the addresses a bounded sweep asks: the ranges, and what is already known outside them.

    A network without a declared range is absent: a sweep can only cover it whole. Ranges
    that hold more addresses than any sweep may ask are given as their count alone, so that
    nothing that large is ever listed.
    """
    seen = []
    for address in known:
        try:
            seen.append(IPv4Address(address))
        except ValueError:
            continue
    scope: dict[IPv4Network, list[IPv4Address] | int] = {}
    for record, network in owners(records, host_networks):
        dhcp, static = _spans(record)
        spans = [span for span in ([dhcp] if dhcp else []) + static]
        if not spans or network not in host_networks:
            continue
        low, high = int(network.network_address) + 1, int(network.broadcast_address) - 1
        # Declared ranges never overlap: their sizes add up.
        declared_size = sum(max(min(last, high) - max(first, low) + 1, 0) for first, last in spans)
        if declared_size > SCOPE_LISTED:
            scope[network] = declared_size
            continue
        asked = {value for first, last in spans for value in range(max(first, low), min(last, high) + 1)}
        asked.update(int(address) for address in seen if address in network and low <= int(address) <= high)
        scope[network] = [IPv4Address(value) for value in sorted(asked)]
    return scope


def _covers(span: tuple[int, int], low: int, high: int, own: Any) -> bool:
    """Whether a range holds every host address of a network but, at most, the router's own at one end."""
    try:
        router = int(IPv4Address(own)) if own else None
    except ValueError:
        router = None
    return span[0] <= (low + 1 if router == low else low) and span[1] >= (high - 1 if router == high else high)


def _kind(record: Mapping[str, Any], owner: str, tracking: str, listed: Reservations | None) -> str:
    if record["node_id"] == owner:
        return "router"
    if (word := assignment(record, listed)) in ("reserved", "static"):
        return word
    return "unreserved" if tracking == "supervise" else "dynamic"


def in_another_network(records: Sequence[Mapping[str, Any]], host_networks: Sequence[IPv4Network],
                       record: Mapping[str, Any], elsewhere: Mapping[str, IPv4Network] = MappingProxyType({})) -> bool:
    """Whether the record's address lies in a network another router or gateway owns.

    Two routers can sit on one network (a mesh node set up as a router, a second gateway):
    the plan is drawn for its owner, and ranges declared on the other would describe nothing.
    A router whose network an agent stands on owns that network.
    """
    value = _address(record.get("ip"))
    return record.get("node_id") not in elsewhere and value is not None and any(
        owner["node_id"] != record.get("node_id") and owner["node_id"] not in elsewhere and IPv4Address(value) in network
        for owner, network in owners(records, host_networks, elsewhere))


def _inside(value: int, span: tuple[int, int] | None) -> bool:
    return span is not None and span[0] <= value <= span[1]


def _address(value: Any) -> int | None:
    try:
        return int(IPv4Address(value or ""))
    except ValueError:
        return None


def _network_plan(owner: Mapping[str, Any], network: IPv4Network, records: Sequence[Mapping[str, Any]],
                  unknown: Sequence[Mapping[str, Any]], changes: Mapping[str, Mapping[str, Any]],
                  tracking: Mapping[str, str], listed: Reservations | None, carriers: Mapping[str, str],
                  to_sort: Collection[str]) -> dict[str, Any]:
    """The plan of one network: who holds which address, and what the declarations contradict.

    ``listed`` is what its router says it keeps, ``carriers`` the record of each MAC address of
    the tree, and ``to_sort`` the MAC addresses of the devices the inventory holds without one.
    """
    dhcp, static = _spans(owner)
    low, high = int(network.network_address) + 1, int(network.broadcast_address) - 1
    ranged = dhcp is not None or bool(static)
    findings: dict[str, list[Any]] = {"unreserved": [], "changed": [], "static_in_dhcp": [], "outside": [], "shared": [],
                                      "unknown": [], "reserved_elsewhere": [], "reservation_missing": [], "reservation_unknown": []}
    # The first holder of an address has its cell; the others are named with it.
    taken: dict[int, dict[str, Any]] = {}
    for record in records:
        value = _address(record.get("ip"))
        if value is None or IPv4Address(value) not in network:
            continue
        key = record["node_id"]
        if value in taken:
            taken[value].setdefault("shared", []).append({"node_id": key})
            continue
        state = tracking.get(key, "supervise")
        kind = "ignored" if state == "ignore" else _kind(record, owner["node_id"], state, listed)
        taken[value] = {"ip": str(IPv4Address(value)), "kind": kind, "node_id": key}
        if listed is not None and kind not in ("router", "static", "ignored"):
            kept_for = listed.addresses(record.get("mac_addresses", ()))
            if kind == "reserved" and taken[value]["ip"] not in kept_for:
                findings["reserved_elsewhere"].append({"node_id": key, "reserved": kept_for[0]})
            elif kind != "reserved" and record.get("ip_assignment") == "reserved":
                # Declared reserved while its router does not keep that address: said once, not among those that never had one.
                findings["reservation_missing"].append(key)
        if kind == "unreserved" and key not in findings["reservation_missing"]:
            findings["unreserved"].append(key)
        if kind == "static" and _inside(value, dhcp):
            findings["static_in_dhcp"].append(key)
        if ranged and kind not in ("router", "ignored") and not _inside(value, dhcp) and not any(_inside(value, span) for span in static):
            findings["outside"].append(key)
        change = changes.get(key)
        if kind in ("reserved", "static") and change:
            findings["changed"].append({"node_id": key, "at": change["at"], "before": change["before"], "after": change["after"]})
    for device in unknown:
        value = _address(device.get("ip"))
        if value is None or IPv4Address(value) not in network:
            continue
        name = str(device.get("name") or "")[:120]
        # A device seen at the address of a record is most often that record under another report.
        if value in taken:
            continue
        taken[value] = {"ip": str(IPv4Address(value)), "kind": "unknown", "name": name}
        findings["unknown"].append({"ip": taken[value]["ip"], "name": name,
                                    **({"in_static": True} if any(_inside(value, span) for span in static) else {})})
    # An address two records hold is one to look at: one of them is out of date, or they collide.
    findings["shared"] = [{"ip": entry["ip"], "node_ids": [entry["node_id"], *(other["node_id"] for other in entry["shared"])]}
                          for _, entry in sorted(taken.items()) if entry.get("shared")]
    addresses = [{key: value for key, value in entry.items() if key != "shared"} for _, entry in sorted(taken.items())]
    kinds = [item["kind"] for item in addresses]
    size = max(high - low + 1, 0)
    here = {} if listed is None else {
        mac: item for mac, item in listed.kept.items() if IPv4Address(item[0]) in network and _inside(int(IPv4Address(item[0])), (low, high))}
    # The addresses kept that nobody uses now. The free ones count them, as before there was a list:
    # a page of an earlier version draws them free, and the panel takes them off itself.
    kept: dict[int, dict[str, Any]] = {}
    for mac, (ip, name) in here.items():
        carrier = carriers.get(mac)
        if carrier is None and mac not in to_sort:
            findings["reservation_unknown"].append({"ip": ip, "mac": mac, **({"name": name} if name else {})})
        if (value := int(IPv4Address(ip))) not in taken:
            kept.setdefault(value, {"ip": ip, **({"node_id": carrier} if carrier else {"name": name} if name else {})})
    findings["reservation_unknown"].sort(key=lambda item: int(IPv4Address(item["ip"])))
    return {
        "node_id": owner["node_id"], "network": str(network), "first": str(IPv4Address(low)), "size": size,
        "grid": size <= GRID_LIMIT,
        **declared(owner),
        # The whole network is handed out by DHCP: every address but the router's own lies in the DHCP range.
        "all_dhcp": dhcp is not None and not static and _covers(dhcp, low, high, owner.get("ip")),
        "counts": {"occupied": len(addresses), "free": max(size - len(addresses), 0),
                   **{kind: kinds.count(kind) for kind in ("reserved", "static", "dynamic", "unreserved", "unknown", "ignored")
                      if kind in kinds}},
        "addresses": addresses,
        **({} if listed is None else {
            "kept": [entry for _, entry in sorted(kept.items())],
            # The time of the reading is told once the list is no longer given: it would move at each one until then.
            "reservations": {"source": listed.source, "count": len(here), "matched": sum(mac in carriers for mac in here),
                             **({} if listed.current else {"at": listed.at})}}),
        "findings": {name: found for name, found in findings.items() if found},
    }


def address_plans(records: Sequence[Mapping[str, Any]], host_networks: Sequence[IPv4Network],
                  unknown: Sequence[Mapping[str, Any]], changes: Mapping[str, Mapping[str, Any]],
                  tracking: Mapping[str, str], elsewhere: Mapping[str, IPv4Network] = MappingProxyType({}),
                  routers: Mapping[str, str] = MappingProxyType({}), listed: Mapping[str, Reservations] = MappingProxyType({}),
                  to_sort: Collection[str] = frozenset()) -> list[dict[str, Any]]:
    """The plan of each network: its ranges, who occupies which address, and what the declarations contradict.

    `unknown` lists the devices the inventory sees without a record (`ip`, `name`),
    `changes` the fixed addresses that changed (per record: `at`, `before`, `after`) and
    `tracking` how each record is tracked. An ignored record occupies its address without
    being asked for anything. An address is the last one each record follows: whether its
    equipment answers now is the record's status, which the panel reads beside the plan.
    `elsewhere` is described by ``owners`` and `routers` gives the router whose network each
    record is on: two networks of the same addresses each keep their own devices. `listed`
    gives the reservations of the routers whose integration reads them, and `to_sort` the MAC
    addresses the inventory holds without a record.
    """
    carriers = {mac: record["node_id"] for record in records for mac in record.get("mac_addresses", ())} if listed else {}
    return [_network_plan(owner, network, list(filter(stands, records)), list(filter(stands, unknown)), changes, tracking,
                          listed.get(owner["node_id"]), carriers, to_sort)
            for owner, network, stands in _networks(records, host_networks, elsewhere, routers)]


def _networks(records: Sequence[Mapping[str, Any]], host_networks: Sequence[IPv4Network], elsewhere: Mapping[str, IPv4Network],
              routers: Mapping[str, str]) -> Iterator[tuple[Mapping[str, Any], IPv4Network, Callable[[Mapping[str, Any]], bool]]]:
    """Each network with its owner, and which records can stand on it."""
    found = owners(records, host_networks, elsewhere)
    for owner, network in found:
        shared = any(other is not owner and network.overlaps(theirs) for other, theirs in found)
        yield owner, network, _on_network(owner["node_id"], elsewhere, routers) if shared else lambda _item: True


def listed_for(records: Sequence[Mapping[str, Any]], host_networks: Sequence[IPv4Network], listed: Mapping[str, Reservations],
               elsewhere: Mapping[str, IPv4Network] = MappingProxyType({}),
               routers: Mapping[str, str] = MappingProxyType({})) -> dict[str, Reservations]:
    """The list that says how each record gets its address: the one of the router whose network it is on, when it is read."""
    if not listed:
        return {}
    found: dict[str, Reservations] = {}
    for owner, network, stands in _networks(records, host_networks, elsewhere, routers):
        if (own := listed.get(owner["node_id"])) is None:
            continue
        for record in records:
            value = _address(record.get("ip"))
            if record is not owner and value is not None and IPv4Address(value) in network and stands(record):
                found[record["node_id"]] = own
    return found


def private_ipv4(value: Any) -> str | None:
    """A usable private IPv4 host address, or None: no network, broadcast, loopback or public address."""
    try:
        ip = IPv4Address(str(value).strip())
    except ValueError:
        return None
    usable = ip.is_private and not (ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast)
    return str(ip) if usable else None
