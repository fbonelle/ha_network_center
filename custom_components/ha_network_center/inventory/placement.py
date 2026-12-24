"""Prepare client placements: read pasted client lists and build the edited records.

Two administrator actions share this module:

* A pasted client list (a router export, a DHCP lease table, a copied web page) is
  read line by line. Each line is matched to at most one declared node through the
  MAC and IPv4 addresses it contains, and the preview reports why a line was or was
  not matched.
* A chosen node is attached to a destination, either physically (wired or Wi-Fi
  under a hub) or logically (member of a router's network without a known link).

Nothing here touches Home Assistant: the WebSocket command supplies the declared
records and the MAC addresses known for them, then validates the resulting graph.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from ipaddress import IPv4Address
from typing import TYPE_CHECKING, Any
from uuid import UUID

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from ..model.topology import Topology

# Node types that can carry other devices. A switch carries only wired devices.
HUBS = frozenset({"router", "gateway", "access_point", "switch"})
# Node types that define a network an endpoint can belong to without a known link.
NETWORK_OWNERS = frozenset({"router", "gateway"})
PLACEMENT_MODES = frozenset({"wired", "wifi", "network"})

# A line is cut into words at every character that cannot belong to an address.
# Letters, digits and the "_" stay inside a word so that an address glued to other
# text ("host02:00:…", "192.0.2.1abc") never yields a partial match.
_WORD_BREAK = re.compile(r"[^0-9A-Za-z_:.\-]+")
# Punctuation that may close a sentence or a field right after an address.
_TRAILING = ".:-"
_HEX = frozenset("0123456789abcdef")


def _hex_groups(word: str, separator: str, count: int, width: int) -> list[str] | None:
    """Split a word into hexadecimal groups of one width, or return None."""
    groups = word.split(separator)
    if len(groups) != count or any(len(group) != width or not set(group) <= _HEX for group in groups):
        return None
    return groups


def mac_address(word: str) -> str | None:
    """Return a word as a lowercase colon-separated MAC address, or None.

    Accepted spellings are the three used by network equipment: six pairs separated
    by colons or by hyphens (one separator throughout), and three groups of four
    separated by dots (Cisco style).
    """
    word = word.lower()
    for separator, count, width in ((":", 6, 2), ("-", 6, 2), (".", 3, 4)):
        if (groups := _hex_groups(word, separator, count, width)) is not None:
            digits = "".join(groups)
            return ":".join(digits[index:index + 2] for index in range(0, 12, 2))
    return None


def ipv4_address(word: str) -> str | None:
    """Return a word as a canonical IPv4 address, or None.

    Only four dotted decimal fields are considered, so version strings with more
    or fewer fields are ignored; out-of-range values and leading zeros are rejected
    by the standard library.
    """
    if word.count(".") != 3 or not word.replace(".", "").isdigit():
        return None
    try:
        return str(IPv4Address(word))
    except ValueError:
        return None


def line_addresses(line: str) -> tuple[set[str], set[str]]:
    """Return the MAC and IPv4 addresses written on one line."""
    macs: set[str] = set()
    ips: set[str] = set()
    for raw in _WORD_BREAK.split(line):
        word = raw.rstrip(_TRAILING)
        if not word:
            continue
        if mac := mac_address(word):
            macs.add(mac)
        elif ip := ipv4_address(word):
            ips.add(ip)
    return macs, ips


def address_index(nodes: Iterable[Mapping[str, Any]], macs: Mapping[str, Iterable[str]]) -> dict[str, set[str]]:
    """Map each known MAC and IPv4 address to the nodes that declare it.

    MAC addresses come from the devices linked in Home Assistant; IPv4 addresses
    from the declared records. A shared address keeps every owner so that a line
    naming it is reported as ambiguous instead of being guessed.
    """
    index: dict[str, set[str]] = {}
    for node in nodes:
        key = node["node_id"]
        known = {mac for value in macs.get(key, ()) if (mac := mac_address(value))}
        if node.get("ip") and (ip := ipv4_address(str(node["ip"]))):
            known.add(ip)
        for address in known:
            index.setdefault(address, set()).add(key)
    return index


def match_clients(text: str, nodes: Iterable[Mapping[str, Any]],
                  macs: Mapping[str, Iterable[str]]) -> list[dict[str, Any]]:
    """Match every non-empty line of a pasted client list to at most one node.

    Each row reports its line number, the strongest evidence found on it ("MAC",
    "IP" or "—"), the matched node when there is one, and a status:

    * ``matched``: every address on the line points to the same single node;
    * ``duplicate``: as above, for a node already matched on an earlier line;
    * ``ambiguous``: the addresses point to several nodes, or one of them is
      unknown while another is known, so the line cannot be trusted;
    * ``unknown``: no address on the line belongs to a declared node.

    Lines are independent: a line never borrows evidence from its neighbours.
    """
    index = address_index(nodes, macs)
    rows: list[dict[str, Any]] = []
    matched: set[str] = set()
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        line_macs, line_ips = line_addresses(line)
        owners = [index.get(address, set()) for address in line_macs | line_ips]
        candidates = set().union(*owners)
        node = None
        if not candidates:
            status = "unknown"
        elif len(candidates) == 1 and all(found == candidates for found in owners):
            node = next(iter(candidates))
            status = "duplicate" if node in matched else "matched"
            matched.add(node)
        else:
            status = "ambiguous"
        evidence = "MAC" if line_macs else "IP" if line_ips else "—"
        rows.append({"line": number, "evidence": evidence, "status": status, "node": node})
    return rows


def proposed_record(record: Mapping[str, Any], target: Mapping[str, Any], mode: str) -> dict[str, Any]:
    """Return a copy of a node record placed under or within a destination.

    ``wired`` and ``wifi`` declare a physical link to a hub and drop any network
    membership; ``network`` declares membership of a router's network and drops the
    physical parent, because the link is not known. A declared Ethernet speed only
    survives when the node stays wired to the same parent. Raises ValueError when
    the placement cannot be valid: the node is the destination or a root, the mode
    is unknown, or the destination cannot carry this kind of placement.
    """
    if mode not in PLACEMENT_MODES:
        raise ValueError("Unknown placement mode")
    if record["node_id"] == target["node_id"] or record.get("is_root"):
        raise ValueError("Invalid placement")
    destination_type = target.get("node_type")
    result = dict(record)
    keeps_speed = mode == "wired" and record.get("parent_id") == target["node_id"]
    if not keeps_speed:
        result.pop("speed_mbps", None)
        # Attached elsewhere or by another medium, the record is no longer on its former port.
        result.pop("parent_port", None)
    if mode == "network":
        # Infrastructure is never a mere network member: it must keep a physical link.
        if destination_type not in NETWORK_OWNERS or record.get("node_type") in HUBS:
            raise ValueError("Invalid network membership")
        result.pop("parent_id", None)
        result["assigned_router_id"] = target["node_id"]
        return result
    # A switch has no radio: it can only carry wired devices.
    if destination_type not in HUBS or (mode == "wifi" and destination_type == "switch"):
        raise ValueError("Invalid physical parent")
    result.pop("assigned_router_id", None)
    result.pop("access_point_unknown", None)
    result.update(parent_id=target["node_id"], link=mode, link_confirmed=True)
    return result


def placement_candidates(rows: list[dict[str, Any]], records: Mapping[str, dict[str, Any]], target: dict[str, Any],
                         mode: str, graph: Topology) -> dict[str, dict[str, Any]]:
    """Mark each matched row valid, unchanged or invalid, and return the records it would change.

    A destination below the client would make a cycle; infrastructure, which has clients of its
    own, cannot become a mere member of a router's network.
    """
    candidates: dict[str, dict[str, Any]] = {}
    destination = UUID(target["node_id"])
    ancestors = set(graph.path(destination, graph.roots[destination]))
    for row in rows:
        if row["status"] != "matched":
            continue
        key = row["node"]
        record = records.get(key)
        try:
            if not record or UUID(key) in ancestors:
                raise ValueError("Cycle")
            if mode == "network" and graph.children[UUID(key)]:
                raise ValueError("Infrastructure cannot use endpoint network membership")
            updated = proposed_record(record, target, mode)
        except ValueError:
            row["status"] = "invalid"
            continue
        row["before"] = record.get("parent_id") or record.get("assigned_router_id")
        # The parent, the declared link and the router network the window shows, which it sends back
        # as `previous` with the write.
        link = record.get("link")
        row["seen"] = {"parent_id": record.get("parent_id") or None, "link": None if link in (None, "", "unknown") else link,
                       "router_id": record.get("assigned_router_id") or None}
        row["before_mode"] = record.get("link", "unknown") if record.get("parent_id") else "network" if record.get("assigned_router_id") else "unknown"
        if updated == record:
            row["status"] = "unchanged"
        else:
            candidates[key] = updated
    return candidates


def placement_rows(hass: HomeAssistant, request: Mapping[str, Any], records: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The clients a placement request names: one configured record, or the lines of a pasted list.

    A pasted line matches a record by an address it declares or by the MAC addresses of its
    Home Assistant device; the caller refuses a list of more than 1000 lines beforehand.
    """
    if "node" in request:
        return [{"node": request["node"], "line": 1, "status": "matched", "evidence": "—"}]
    from homeassistant.helpers import device_registry as dr

    from ..sources.registry import device_macs

    registry = dr.async_get(hass)
    macs = {key: device_macs(device, hass) for key, r in records.items() if r.get("device_id")
            and (device := registry.async_get(r["device_id"]))}
    return match_clients(request["text"], records.values(), macs)

