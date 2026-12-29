"""Where a Wi-Fi client hangs in the declared trees: its serving router and its possible radios.

Pure functions of the declared topology, used by the supervision refresh to place clients
and to offer the placement dialog its choices; they read no Home Assistant state.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from uuid import UUID

from .declared_radios import RADIO_NODES
from .models import Node
from .topology import Topology

NETWORK_OWNERS = frozenset({"gateway", "router"})


def serving_router(topology: Topology, radio: UUID) -> UUID | None:
    """The router or gateway on the way from an access point up to its root, if any."""
    path = topology.path(radio, topology.roots[radio])
    return next((hub for hub in path if topology.nodes[hub].node_type in NETWORK_OWNERS), None)


def named_or_heard(row: Mapping[str, Any]) -> str | None:
    """The access point of a client in a published row: the one a source names now.

    When the Wi-Fi listeners prove that its router names the wrong one (``named_wifi_parent_id``),
    it is the one they hear the client with, else the last one it was known under.
    """
    found = row.get("observed_wifi_parent_id")
    if not found and row.get("named_wifi_parent_id"):
        found = row.get("estimated_wifi_parent_id") or row.get("last_wifi_parent_id")
    return str(found) if found else None


def access_point_candidates(topology: Topology, node: Node, router: str | None, wifi: Mapping[str, Any],
                            memo: dict[tuple[str, str | None], dict[str, list[str]]] | None = None) -> dict[str, list[str]]:
    """Access points that may serve a Wi-Fi client known only on its router's network.

    Candidates are the radios of that router's tree; when the client's network name is
    known, the radios that declare other names are set aside and listed apart. The caller
    publishes them only for clients the placement dialog can ask about.

    The answer depends only on the router and the network name, so a ``memo`` shared by
    the clients of one refresh computes it once per pair.
    """
    try:
        router_id = UUID(router) if router else None
    except ValueError:
        return {}
    if router_id is None:
        return {}
    ssid = wifi.get("observed_ssid") or node.usual_ssid
    # A radio is never its own candidate: only clients that are not radios share the memo.
    shared = memo is not None and node.node_type not in RADIO_NODES
    if shared and memo is not None and (known := memo.get((str(router_id), ssid))) is not None:
        return {key: list(values) for key, values in known.items()}
    candidates: list[str] = []
    excluded: list[str] = []
    for radio in topology.nodes.values():
        if (radio.node_type not in RADIO_NODES or radio.node_id == node.node_id
                or router_id not in topology.path(radio.node_id, topology.roots[radio.node_id])):
            continue
        names = {name for name in radio.broadcast_ssids.splitlines() if name}
        (excluded if ssid and names and ssid not in names else candidates).append(str(radio.node_id))
    result = {"access_point_candidates": candidates, "access_point_excluded": excluded}
    if shared and memo is not None:
        memo[(str(router_id), ssid)] = result
    return {key: list(values) for key, values in result.items()}
