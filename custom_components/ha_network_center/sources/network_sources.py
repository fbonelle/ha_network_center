"""Translate selected router trackers and client BSSID sensors into scoped evidence."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from ..connectors import PLAIN, connector
from ..connectors.base import WIFI, ByMac, Connector
from ..model.declared_radios import MAX_AP_NAME, DeclaredRadios, ap_name, bssid
from ..model.freshness import identifier_issue, observation_issue
from ..model.network_evidence import Association, Capability, Client, Coverage, Evidence, EvidenceStore, Report

if TYPE_CHECKING:
    from homeassistant.core import State

    from ..model.models import Node
    from ..model.topology import Topology
    from .provider_settings import SourceStates


def state_bssid(state: State, entity: str) -> str | None:
    value = state.attributes.get("bssid")
    if value is None and entity.startswith("sensor."):
        value = state.state
    return bssid(value) if isinstance(value, str) else None


def tracker_connector(registry: Any, entity: str | None) -> Connector:
    """The connector of the integration that publishes an entity."""
    entry = registry.async_get(entity) if registry is not None and entity else None
    return connector(entry.platform if entry else None)


def client_band(state: State | None, now: float, max_age: float, source: Connector = PLAIN) -> float | None:
    """Read a current client radio band. A generic MLO flag does not identify a band."""
    if observation_issue(state, now, max_age) or state is None or state.state != "home":
        return None
    return source.tracker.read_band(state.attributes)


def named_access_point(source: Connector, attributes: Mapping[str, Any]) -> str | None:
    """The access point the tracker of a Wi-Fi client names: its name as it is written, or its MAC address."""
    rule = source.tracker.access_point
    if rule is None or not isinstance(value := attributes.get(rule.attribute), str) or source.tracker.read_medium(attributes) != WIFI:
        return None
    if isinstance(rule, ByMac):
        return bssid(value)
    name = value.strip()
    return name if 0 < len(name) <= MAX_AP_NAME and len(name.splitlines()) == 1 else None


def declared_access_points(declared: DeclaredRadios, router: str, source: Connector, named: str) -> list[str]:
    """The declared access points, below this router, that answer to what a tracker names."""
    if isinstance(source.tracker.access_point, ByMac):
        return declared.ap_macs.get((router, named), [])
    return declared.ap_names.get((router, ap_name(named)), [])


def serving_access_point(declared: DeclaredRadios, router: str, source: Connector, attributes: Mapping[str, Any]) -> str | None:
    """The declared access point, below this router, that the tracker of a Wi-Fi client names, when one alone matches."""
    if (named := named_access_point(source, attributes)) is None:
        return None
    found = declared_access_points(declared, router, source, named)
    return found[0] if len(found) == 1 else None


class NetworkSources:
    """What the trackers and BSSID sensors of one declared tree say of its clients, with the time each reading holds."""

    def __init__(self, topology: Topology) -> None:
        self.declared = topology.declared_radios
        self.store = EvidenceStore()
        self.seen: dict[tuple[str, str, Capability], tuple[Any, ...]] = {}

    def _read(self, node: Node, entity: str, state: State | None, capability: Capability, value: Any, now: float, *,
              partial: bool = False, stable: bool = False) -> tuple[Evidence, ...]:
        """Report one source reading into the evidence store and return its active facts.

        A ``stable`` reading is a network identifier (a client's BSSID sensor): it stays
        valid while its entity is available, so an old value is reported again on each
        refresh with a validity counted from now.
        """
        scope = str(node.node_id)
        key = (scope, entity, capability)
        timestamp = state.last_reported.timestamp() if state else None
        issue = (identifier_issue if stable else observation_issue)(state, now, node.network_max_age)
        coverage = Coverage.UNAVAILABLE if issue else Coverage.PARTIAL if partial else Coverage.COMPLETE
        held = stable and timestamp is not None and now - timestamp >= node.network_max_age
        marker = (timestamp, coverage, value, now if held else None)
        if self.seen.get(key) != marker:
            self.seen[key] = marker
            facts: tuple[Evidence, ...] = ()
            if not issue and value is not None and timestamp is not None:
                expiry = (now if held else timestamp) + node.network_max_age
                facts = (Evidence(scope, timestamp, expiry, value),)
            self.store.apply(Report(entity, scope, capability, coverage, now, facts))
        return self.store.active(entity, scope, capability, now)

    def band(self, node: Node, states: SourceStates, now: float, registry: Any = None) -> tuple[float | None, str | None]:
        """Prefer the measured band, then a configured band for the client's current BSSID."""
        if node.link == "wired":
            return None, None
        if node.router_tracker:
            measured = client_band(states.get(node.router_tracker), now, node.network_max_age,
                                   tracker_connector(registry, node.router_tracker))
            if measured is not None:
                return measured, "tracker"
        if node.bssid_entity:
            state = states.get(node.bssid_entity)
            if state is not None and not identifier_issue(state, now, node.network_max_age):
                mapped = self.declared.bands.get(state_bssid(state, node.bssid_entity))
                if mapped is not None:
                    return mapped, "bssid"
        return None, None

    @staticmethod
    def missing_ap_detail(topology: Topology, states: SourceStates, registry: Any,
                          entry_options: Callable[[str | None], Mapping[str, Any]] = lambda _entry_id: {}
                          ) -> list[dict[str, Any]]:
        """Routers whose Wi-Fi clients all lack an access point their integration can give, with the likely cause.

        Some integrations only report the serving access point once an option is on (the
        ``advice`` of their connector). With the option off the panel names it; with the
        option on, the collection has stopped and the integration needs reloading.
        ``entry_options`` returns a config entry's options.
        """
        seen: defaultdict[str, int] = defaultdict(int)
        named: defaultdict[str, int] = defaultdict(int)
        enabled: defaultdict[str, bool] = defaultdict(bool)
        advised: dict[str, Connector] = {}
        for node in topology.nodes.values():
            if not node.router_tracker or not node.tracker_router_id:
                continue
            state = states.get(node.router_tracker)
            entry = registry.async_get(node.router_tracker)
            source = connector(entry.platform if entry else None)
            if (state is None or state.state != "home" or source.advice is None or source.tracker.access_point is None
                    or source.tracker.read_medium(state.attributes) != WIFI):
                continue
            router = str(node.tracker_router_id)
            seen[router] += 1
            advised[router] = source
            if state.attributes.get(source.tracker.access_point.attribute):
                named[router] += 1
            options = entry_options(getattr(entry, "config_entry_id", None)) or {}
            enabled[router] |= bool(options.get(source.advice.option))
        return [{"router_id": router, "cause": "collection_stopped" if enabled[router] else "option_off",
                 "domain": advised[router].domain, "integration": advised[router].name, "option": dict(advice.labels)}
                for router in sorted(seen) if not named[router] and (advice := advised[router].advice) is not None]

    def attachment(self, node: Node, states: SourceStates, registry: Any, now: float) -> tuple[str | None, str | None]:
        network = radio = tracker_radio = None
        if node.router_tracker:
            entity = node.router_tracker
            state = states.get(entity)
            router = str(node.tracker_router_id)
            present = state is not None and state.state == "home"
            clients = self._read(node, entity, state, Capability.CLIENTS,
                                 Client(router, "seen") if present else None, now)
            if clients and isinstance(clients[0].value, Client):
                network = clients[0].value.network
            ap, incomplete = None, False
            if present and state is not None:
                source = tracker_connector(registry, entity)
                if owner := serving_access_point(self.declared, router, source, state.attributes):
                    ap = Association(owner)
                incomplete = source.tracker.incomplete(state.attributes)
            associations = self._read(node, entity, state, Capability.ASSOCIATIONS, ap, now, partial=incomplete)
            if associations and isinstance(associations[0].value, Association):
                tracker_radio = associations[0].value.access_point
        if node.bssid_entity:
            entity = node.bssid_entity
            state = states.get(entity)
            address = state_bssid(state, entity) if state else None
            parent = self.declared.radios.get(address)
            associations = self._read(node, entity, state, Capability.ASSOCIATIONS,
                                      Association(parent, address) if parent else None, now, stable=True)
            if associations and isinstance(associations[0].value, Association):
                radio = associations[0].value.access_point
        if radio and tracker_radio and radio != tracker_radio:
            return network, None
        return network, radio or tracker_radio
