"""Validate a complete declared graph before replacing an active topology."""

import logging
from collections.abc import Iterable, Mapping
from ipaddress import IPv4Address, IPv4Network
from types import MappingProxyType
from typing import Any
from uuid import UUID

from .declared_radios import DeclaredRadios
from .models import Node, Source
from .radios import legacy_strings, radio_objects, radio_payload, radios_of
from .wifi_networks import published_radios, wifi_networks

_LOGGER = logging.getLogger(__name__)
_ACCESS_POINTS = {"router", "gateway", "access_point"}


class Topology:
    def __init__(self, nodes: Iterable[Node]) -> None:
        by_id: dict[UUID, Node] = {}
        children: dict[UUID, list[UUID]] = {}
        for node in nodes:
            if node.node_id in by_id:
                raise ValueError("Duplicate node ID")
            if not node.name.strip() or (node.is_root and node.parent_id is not None):
                raise ValueError("Invalid node declaration")
            if node.speed_mbps is not None and (node.link != "wired" or type(node.speed_mbps) is not int
                                                or not 1 <= node.speed_mbps <= 10000000):
                raise ValueError("uplink.speed_mbps requires Ethernet and a positive integer")
            if type(node.absence_alert_minutes) is not int or not 0 <= node.absence_alert_minutes <= 43200:
                raise ValueError("Invalid absence alert delay")
            if node.grace_period is not None and node.grace_period < 0:
                raise ValueError("Negative grace period")
            if (node.broadcast_ssids or node.wifi_radios or node.wifi_networks or node.mesh_role or node.backhaul) and node.node_type not in _ACCESS_POINTS:
                raise ValueError("Broadcast SSIDs and radios require a router or access point")
            if any(len(name.encode("utf-8")) > 32 for name in [node.usual_ssid, *node.broadcast_ssids.splitlines()]):
                raise ValueError("SSID exceeds 32 octets")
            by_id[node.node_id] = node
            children[node.node_id] = []

        for node in by_id.values():
            if node.parent_id is not None:
                if node.parent_id not in by_id:
                    raise ValueError("Missing parent")
                children[node.parent_id].append(node.node_id)

        for node in by_id.values():
            if node.assigned_router_id is None:
                continue
            router = by_id.get(node.assigned_router_id)
            if (not router or router.node_type not in {"gateway", "router"} or node.is_root
                    or node.node_id == router.node_id or children[node.node_id]
                    or node.node_type in {"gateway", "router", "switch", "access_point"}):
                raise ValueError("Invalid network membership")
        order = [node.node_id for node in by_id.values() if node.parent_id is None]
        for node_id in order:
            order.extend(children[node_id])
        if len(order) != len(by_id):
            raise ValueError("Physical topology contains a cycle")

        self.nodes: Mapping[UUID, Node] = MappingProxyType(by_id)
        self.children: Mapping[UUID, tuple[UUID, ...]] = MappingProxyType(
            {node_id: tuple(ids) for node_id, ids in children.items()}
        )
        self.order = tuple(order)
        self.estimated_wifi_parents = MappingProxyType(self._estimate_wifi_parents("wifi_subnets", _ACCESS_POINTS))
        self.network_routers = MappingProxyType(self._estimate_wifi_parents("lan_subnets", {"gateway", "router"}))
        roots: dict[UUID, UUID] = {}
        for node_id in order:
            parent = by_id[node_id].parent_id
            roots[node_id] = roots[parent] if parent is not None else node_id
        self.roots: Mapping[UUID, UUID] = MappingProxyType(roots)
        self.declared_radios = DeclaredRadios(self)
        # The Wi-Fi networks of the home with what each is for, and the radios of each access point told with it.
        radios = {str(node.node_id): radio_payload(node.wifi_radios) for node in by_id.values() if node.node_type in _ACCESS_POINTS}
        networks = wifi_networks({"node_id": str(node.node_id), "node_type": node.node_type, "parent_id": node.parent_id and str(node.parent_id),
                                  "tracker_router_id": node.tracker_router_id and str(node.tracker_router_id), "wifi_networks": node.wifi_networks,
                                  "wifi_radios": radios.get(str(node.node_id), [])} for node in by_id.values())
        self.wifi_networks = [network.payload() for network in networks]
        self.published_radios: Mapping[str, list[dict[str, Any]]] = published_radios(networks, radios)

    def _estimate_wifi_parents(self, field: str, allowed_types: set[str]) -> dict[UUID, UUID]:
        """Project unambiguous subnet matches without changing the physical graph."""
        rules = {}
        for node in self.nodes.values():
            if networks := getattr(node, field).split():
                if node.node_type not in allowed_types:
                    raise ValueError(f"Invalid node type for {field}")
                rules[node.node_id] = tuple(IPv4Network(value) for value in networks)

        estimates: dict[UUID, UUID] = {}
        if not rules:
            return estimates
        ambiguous = 0
        for node in self.nodes.values():
            if (node.link != "wifi" or node.is_root or node.parent_id is not None
                    or node.node_type in _ACCESS_POINTS or self.children[node.node_id] or not node.ip):
                continue
            address = IPv4Address(node.ip)
            matches = [node_id for node_id, networks in rules.items() if any(address in net for net in networks)]
            if len(matches) == 1:
                estimates[node.node_id] = matches[0]
            elif matches:
                ambiguous += 1
        _LOGGER.debug("Wi-Fi subnet estimates: field=%s, rules=%d, estimated=%d, ambiguous=%d",
                      field, len(rules), len(estimates), ambiguous)
        return estimates

    def path(self, origin: UUID, target: UUID) -> tuple[UUID, ...]:
        """Return the physical path, or an empty tuple across disconnected trees."""
        origin_chain = []
        current: UUID | None = origin
        while current is not None:
            origin_chain.append(current)
            current = self.nodes[current].parent_id
        positions = {node_id: index for index, node_id in enumerate(origin_chain)}
        target_chain: list[UUID] = []
        current = target
        while current is not None:
            if current in positions:
                return tuple(origin_chain[: positions[current] + 1] + target_chain[::-1])
            target_chain.append(current)
            current = self.nodes[current].parent_id
        return ()


def parse_nodes(records: Iterable[Mapping[str, Any]]) -> Topology:
    """Validate stored node records and build the topology they describe."""
    nodes = []
    for raw in records:
        data = dict(raw)
        data["individual_delay"] = "absence_alert_minutes" in raw
        data["node_id"] = UUID(data["node_id"])
        if data.get("assigned_router_id"):
            data["assigned_router_id"] = UUID(data["assigned_router_id"])
        if data.get("tracker_router_id"):
            data["tracker_router_id"] = UUID(data["tracker_router_id"])
        if data.get("parent_id"):
            data["parent_id"] = UUID(data["parent_id"])
        if data.get("state_source"):
            data["state_source"] = Source(data["state_source"])
        data["label_ids"] = tuple(data.get("label_ids", ()))
        data["service_entities"] = tuple(data.get("service_entities", ()))
        data["inventory_entities"] = tuple(data.get("inventory_entities", ()))
        data["mac_addresses"] = tuple(data.get("mac_addresses", ()))
        if data.get("dhcp_range"):
            data["dhcp_range"] = tuple(data["dhcp_range"])
        data["static_ranges"] = tuple(tuple(span) for span in data.get("static_ranges", ()))
        radios = radios_of(raw)
        if "wifi_radios" in raw:
            # The flat lists the Wi-Fi evidence reads are derived from the declared radios.
            data["radio_bssids"], data["broadcast_ssids"] = legacy_strings(radios)
        data["wifi_radios"] = radio_objects(radios)
        data["wifi_networks"] = tuple(data.get("wifi_networks", ()))
        if not data.get("inventory_hidden"):
            nodes.append(Node(**data))
    return Topology(nodes)
