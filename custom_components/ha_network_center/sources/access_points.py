"""The access points a router names for its clients while no record answers to that name.

A router tracker names the access point of a client by a name or by a MAC address (the
``access_point`` of its connector). When no radio equipment declared below that router
answers to it, its clients stay on the router's network with their access point unknown.
Two things follow, both read again at every refresh:

- the integration says itself which MAC address goes by that name, and one declared access
  point carries it: the name is that access point's for certain, and the next address
  reading writes it on the record (``fills``);
- else it is a question for the administrator, with the record that is most probably meant
  and why. Nothing is written without the answer.

Pure functions of the declared topology and of the readings of one refresh.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from ..connectors.base import BY_MAC, Connector
from ..model.access_point_names import name_key, serves_below
from ..model.declared_radios import RADIO_NODES
from ..model.models import Node
from ..model.topology import Topology
from .network_sources import declared_access_points

# The most access points asked about at once: a router names a handful of them, and a tracker
# that writes something else in that attribute must not fill the panel.
MAX_QUESTIONS = 32


@dataclass(frozen=True, slots=True)
class Naming:
    """What the tracker of one client says of its access point, now."""

    node: Node
    router: str
    source: Connector
    # The configuration entry of the integration, which knows its own equipment by name.
    entry_id: str | None
    named: str


@dataclass(slots=True)
class _Unknown:
    """One access point no record answers to, and what its clients say of it."""

    source: Connector
    entry_id: str | None
    named: str
    # The clients that wait for their access point.
    waiting: list[str] = field(default_factory=list)
    # Those an administrator already placed: their parent tells which access point is meant.
    parents: Counter[UUID] = field(default_factory=Counter)
    # The access points a Wi-Fi listener hears its clients with.
    heard: Counter[str] = field(default_factory=Counter)


def unknown_access_points(topology: Topology, namings: Iterable[Naming], devices: Callable[[str], Mapping[str, Sequence[str]]],
                          heard: Mapping[UUID, str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """What is certain (``fills``) and what is to ask (``questions``) of the access points no record answers to.

    ``devices`` gives, for a configuration entry, the names its integration gives each MAC
    address it knows. ``heard`` is the access point a Wi-Fi listener hears each client with.
    """
    unknown: dict[tuple[str, str], _Unknown] = {}
    recognised: set[str] = set()
    for item in namings:
        found = declared_access_points(topology.declared_radios, item.router, item.source, item.named)
        if len(found) == 1:
            recognised.add(found[0])
            continue
        group = unknown.setdefault((item.router, name_key(item.named)), _Unknown(item.source, item.entry_id, item.named))
        if item.node.parent_id is not None:
            group.parents[item.node.parent_id] += 1
        elif not item.node.is_root:
            group.waiting.append(str(item.node.node_id))
        if (radio := heard.get(item.node.node_id)) is not None:
            group.heard[radio] += 1
    fills: list[dict[str, Any]] = []
    questions: list[dict[str, Any]] = []
    for (router, key), group in sorted(unknown.items(), key=lambda item: (-len(item[1].waiting), item[0])):
        if not group.waiting or len(questions) >= MAX_QUESTIONS:
            continue
        by_mac = isinstance(group.source.tracker.access_point, BY_MAC)
        known = devices(group.entry_id) if group.entry_id else {}
        macs: set[str] = {group.named} if by_mac else {mac for mac, names in known.items() if key in map(name_key, names)}
        radios = _radios_below(topology, router)
        question: dict[str, Any] = {
            "router_id": router, "reported": group.named, "by": "mac" if by_mac else "name",
            "integration": group.source.name, "node_ids": sorted(group.waiting), "state": "ask"}
        if by_mac and (names := known.get(group.named)):
            question["label"] = names[0]
        carriers = _carriers(topology, macs)
        certain = [node for node in carriers if node in radios]
        if not by_mac and len(certain) == 1:
            question["state"] = "certain"
            fills.append({"node_id": str(certain[0].node_id), "router_id": router, "name": group.named,
                          "source": group.source.domain, "count": len(group.waiting)})
        elif suggestion := _suggestion(topology, UUID(router), group, question, carriers, radios, recognised):
            question["suggestion"] = suggestion
        questions.append(question)
    return fills, questions


def questions_left(questions: Sequence[dict[str, Any]], left: Collection[tuple[str, str]]) -> list[dict[str, Any]]:
    """The questions as they are published: one an administrator asked not to be asked again says so, and suggests nothing."""
    return [{**{key: value for key, value in question.items() if key != "suggestion"}, "state": "left"}
            if question["state"] == "ask" and (question["router_id"], name_key(question["reported"])) in left else question
            for question in questions]


def _radios_below(topology: Topology, router: str) -> list[Node]:
    """The radio equipment declared below a router, itself included."""
    above = UUID(router)
    return [node for node in topology.nodes.values()
            if node.node_type in RADIO_NODES and above in topology.path(node.node_id, topology.roots[node.node_id])]


def _carriers(topology: Topology, macs: set[str]) -> list[Node]:
    """The records that carry one of these MAC addresses, as their own or as a declared BSSID."""
    if not macs:
        return []
    owners = {owner for mac in macs if (owner := topology.declared_radios.radios.get(mac))}
    return [node for node in topology.nodes.values()
            if str(node.node_id) in owners or not macs.isdisjoint(node.mac_addresses)]


def _suggestion(topology: Topology, router: UUID, group: _Unknown, question: Mapping[str, Any], carriers: Sequence[Node],
                radios: Sequence[Node], recognised: Collection[str]) -> dict[str, Any] | None:
    """The record most probably meant and why, the strongest evidence first; nothing when several stand equal."""
    clients = set(group.waiting)

    def usable(nodes: Iterable[Node]) -> list[Node]:
        return [node for node in nodes if str(node.node_id) not in clients and serves_below(topology, node, router) is not None]

    if len(found := usable(carriers)) == 1:
        return {"node_id": str(found[0].node_id), "reason": "mac"}
    names = {name_key(name) for name in (question["reported"], question.get("label")) if name}
    if len(found := usable(node for node in topology.nodes.values() if name_key(node.name) in names)) == 1:
        return {"node_id": str(found[0].node_id), "reason": "name"}
    below = {str(node.node_id) for node in radios}
    for reason, seen in (("declared", Counter({str(parent): count for parent, count in group.parents.items()})), ("heard", group.heard)):
        # The clients of one access point may be heard near another: only a clear majority tells.
        if seen and (best := seen.most_common(1)[0])[1] * 2 > seen.total() and best[0] in below:
            return {"node_id": best[0], "reason": reason, "count": best[1]}
    if question["by"] == "mac" and len(bare := [node for node in radios if not node.mac_addresses]) == 1:
        return {"node_id": str(bare[0].node_id), "reason": "no_mac"}
    if len(rest := [node for node in radios if str(node.node_id) not in recognised]) == 1:
        return {"node_id": str(rest[0].node_id), "reason": "only"}
    return None
