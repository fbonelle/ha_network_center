"""Translate selected router trackers and client BSSID sensors into scoped evidence."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from .freshness import identifier_issue, observation_issue
from .network_evidence import Association, Capability, Client, Coverage, Evidence, EvidenceStore, Report

if TYPE_CHECKING:
    from homeassistant.core import State

    from .models import Node
    from .provider_settings import SourceStates
    from .topology import Topology

RADIO_NODES = {"router", "gateway", "access_point"}
_BSSID = re.compile(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", re.I)


def bssid(value: str) -> str | None:
    address = value.strip().lower().replace("-", ":")
    if _BSSID.fullmatch(address) and address != "00:00:00:00:00:00" and not int(address[:2], 16) & 1:
        return address
    return None


def state_bssid(state: State, entity: str) -> str | None:
    value = state.attributes.get("bssid")
    if value is None and entity.startswith("sensor."):
        value = state.state
    return bssid(value) if isinstance(value, str) else None


def client_band(state: State | None, now: float, max_age: float) -> float | None:
    """Read a current client radio band. A generic MLO flag does not identify a band."""
    if observation_issue(state, now, max_age) or state is None or state.state != "home":
        return None
    attrs = state.attributes
    medium = str(attrs.get("connection") or attrs.get("connection_type") or "").casefold()
    if medium in {"wired", "ethernet", "wire"}:
        return None
    bands: dict[str, float] = {"2g": 2.4, "2.4g": 2.4, "2.4": 2.4, "5g": 5, "5": 5, "5g-2": 5,
             "6g": 6, "6": 6}
    for key in ("band", "frequency_band", "connection_type"):
        token = str(attrs.get(key, "")).casefold().replace(" ", "").replace("ghz", "g")
        if token in bands:
            return bands[token]
    return None


class NetworkSources:
    def __init__(self, topology: Topology) -> None:
        self.store = EvidenceStore()
        self.radios: dict[str | None, str] = {}
        self.radio_bands: dict[str | None, float] = {}
        self.ap_names: defaultdict[tuple[str, str], list[str]] = defaultdict(list)
        self.seen: dict[tuple[str, str, Capability], tuple[Any, ...]] = {}
        for node in topology.nodes.values():
            if (node.radio_bssids or node.reported_ap_name) and node.node_type not in RADIO_NODES:
                raise ValueError("Radio settings require a wireless infrastructure node")
            for raw in node.radio_bssids.split():
                mac, separator, band = raw.partition("@")
                address = bssid(mac)
                if separator:
                    if band not in {"2.4", "5", "6"}:
                        raise ValueError("Invalid radio band")
                    self.radio_bands[address] = float(band)
                if not address or address in self.radios:
                    raise ValueError("Invalid or ambiguous radio address")
                self.radios[address] = str(node.node_id)
            if node.node_type in RADIO_NODES:
                # Only resolve vendor AP names inside the configured observer's branch.
                names = {n.strip().casefold() for n in (node.name, node.reported_ap_name) if n.strip()}
                ancestor: Node | None = node
                while ancestor:
                    for name in names:
                        self.ap_names[str(ancestor.node_id), name].append(str(node.node_id))
                    ancestor = topology.nodes.get(ancestor.parent_id) if ancestor.parent_id else None
            if bool(node.router_tracker) != bool(node.tracker_router_id):
                raise ValueError("Router tracker and observing router must be configured together")
            if node.tracker_router_id:
                router = topology.nodes.get(node.tracker_router_id)
                if not router or router.node_type not in {"router", "gateway"} or router == node:
                    raise ValueError("Invalid observing router")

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

    def band(self, node: Node, states: SourceStates, now: float) -> tuple[float | None, str | None]:
        """Prefer the measured band, then a configured band for the client's current BSSID."""
        if node.link == "wired":
            return None, None
        if node.router_tracker:
            measured = client_band(states.get(node.router_tracker), now, node.network_max_age)
            if measured is not None:
                return measured, "tracker"
        if node.bssid_entity:
            state = states.get(node.bssid_entity)
            if state is not None and not identifier_issue(state, now, node.network_max_age):
                mapped = self.radio_bands.get(state_bssid(state, node.bssid_entity))
                if mapped is not None:
                    return mapped, "bssid"
        return None, None

    @staticmethod
    def missing_ap_detail(topology: Topology, states: SourceStates, registry: Any,
                          entry_options: Callable[[str | None], Mapping[str, Any]] = lambda _entry_id: {}
                          ) -> list[dict[str, str]]:
        """Routers whose TP-Link wireless clients all lack ``ap_name``, with the likely cause.

        The TP-Link Router integration only reports the serving access point when its
        EasyMesh client collection (``support_mesh_clients``) is enabled. With the option
        off the panel names it; with the option on, the collection has stopped and the
        integration needs reloading. ``entry_options`` returns a config entry's options.
        """
        seen: defaultdict[str, int] = defaultdict(int)
        named: defaultdict[str, int] = defaultdict(int)
        enabled: defaultdict[str, bool] = defaultdict(bool)
        for node in topology.nodes.values():
            if not node.router_tracker or not node.tracker_router_id:
                continue
            state = states.get(node.router_tracker)
            entry = registry.async_get(node.router_tracker)
            if (state is None or state.state != "home" or not entry or entry.platform != "tplink_router"
                    or state.attributes.get("connection") not in ("host", "guest", "IoT")):
                continue
            router = str(node.tracker_router_id)
            seen[router] += 1
            if state.attributes.get("ap_name"):
                named[router] += 1
            options = entry_options(getattr(entry, "config_entry_id", None)) or {}
            enabled[router] |= bool(options.get("support_mesh_clients"))
        return [{"router_id": router, "cause": "collection_stopped" if enabled[router] else "option_off"}
                for router in sorted(seen) if not named[router]]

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
            ap = None
            entry = registry.async_get(entity)
            if (present and state is not None and entry and entry.platform == "tplink_router"
                    and state.attributes.get("connection") in ("host", "guest", "IoT")):
                name = state.attributes.get("ap_name")
                matches = self.ap_names.get((router, name.strip().casefold()), ()) if isinstance(name, str) else ()
                if len(matches) == 1:
                    ap = Association(matches[0])
            # Some firmware silently omits AP detail during a partial mesh poll.
            incomplete = (present and state is not None and entry and entry.platform == "tplink_router"
                          and not state.attributes.get("ap_name")
                          and state.attributes.get("connection") != "wired")
            associations = self._read(node, entity, state, Capability.ASSOCIATIONS, ap, now,
                                      partial=bool(incomplete))
            if associations and isinstance(associations[0].value, Association):
                tracker_radio = associations[0].value.access_point
        if node.bssid_entity:
            entity = node.bssid_entity
            state = states.get(entity)
            address = state_bssid(state, entity) if state else None
            parent = self.radios.get(address)
            associations = self._read(node, entity, state, Capability.ASSOCIATIONS,
                                      Association(parent, address) if parent else None, now, stable=True)
            if associations and isinstance(associations[0].value, Association):
                radio = associations[0].value.access_point
        if radio and tracker_radio and radio != tracker_radio:
            return network, None
        return network, radio or tracker_radio
