"""Wi-Fi inventory and evidence from explicitly selected Home Assistant sources."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from typing import TYPE_CHECKING, Any

from ..connectors import PLAIN, connector
from ..connectors.base import Connector
from ..model.declared_radios import NO_NETWORK, RADIO_NODES, bssid, ssid
from ..model.freshness import identifier_issue, observation_issue
from .listeners import listener_object
from .network_sources import state_bssid, tracker_connector

if TYPE_CHECKING:
    from uuid import UUID

    from homeassistant.core import State

    from ..model.models import Node
    from ..model.topology import Topology
    from .provider_settings import SourceStates


def identity_value(state: State | None, entity: str, key: str, attribute: str | None = None) -> str | None:
    """The network identifier an entity gives, in ``attribute`` when its integration names it another way."""
    if state is None:
        return None
    if key == "bssid":
        return state_bssid(state, entity)
    value = state.attributes.get(attribute or key)
    if value is None and entity.startswith("sensor."):
        value = state.state
    return ssid(value)


def source_value(states: SourceStates, entity: str | None, key: str, now: float, age: float, attribute: str | None = None) -> str | None:
    state = states.get(entity) if entity else None
    if identifier_issue(state, now, age) or state is None or entity is None:
        return None
    if entity.startswith("device_tracker.") and state.state != "home":
        return None
    return identity_value(state, entity, key, attribute)


def _identity_diagnostics(topology: Topology, node: Any, states: SourceStates, now: float, registry: Any) -> dict[str, Any]:
    """Describe the configured SSID and BSSID entities of one equipment: quality, value, radio."""
    diagnostics = {}
    for key, entity in (("ssid", node.ssid_entity), ("bssid", node.bssid_entity)):
        if not entity:
            continue
        reading = states.get(entity)
        entry = registry.async_get(entity) if registry is not None else None
        quality = "disabled" if entry and entry.disabled_by else identifier_issue(reading, now, node.network_max_age)
        value = identity_value(reading, entity, key) if quality in (None, "stale") else None
        diagnostic: dict[str, Any] = {"entity": entity, "quality": quality or ("observed" if value else "invalid_value")}
        if value and reading is not None:
            diagnostic.update(value=value, at=reading.last_reported.timestamp())
            if key == "bssid" and (radio_parent := topology.declared_radios.radios.get(value)):
                diagnostic["access_point"] = radio_parent
                diagnostic["band"] = topology.declared_radios.bands.get(value)
        diagnostics[key] = diagnostic
    return diagnostics


def tracker_medium(state: Any, source: Connector = PLAIN) -> str | None:
    """The wired or Wi-Fi connection a router tracker reports for a present client, in the words of its integration."""
    return source.tracker.read_medium(state.attributes) if state is not None and state.state == "home" else None


def _reported_medium(states: SourceStates, node: Node, now: float, source: Connector) -> str | None:
    """The wired or wireless connection a fresh router tracker reports for a present client."""
    tracker = states.get(node.router_tracker) if node.router_tracker else None
    if not tracker or tracker.state != "home" or observation_issue(tracker, now, node.network_max_age):
        return None
    return tracker_medium(tracker, source)


def _link_issues(topology: Topology, node: Node, reported_medium: str | None, radio: str | None,
                 ap: str | None) -> list[str]:
    """Contradictions between the declared link and what the router and radios report."""
    issues = []
    if not node.link_confirmed and reported_medium == "wifi" and node.link == "wired" and not radio:
        issues.append("medium_difference")
    # A router sees the clients of an access point outside its mesh through that access
    # point's cable: under such a parent a wired report is expected. Anywhere else a
    # wireless declaration contradicted by the router is worth checking, confirmed or not.
    parent = topology.nodes.get(node.parent_id) if node.parent_id else None
    bridged = parent is not None and parent.node_type == "access_point" and not parent.reported_ap_name
    if node.link == "wifi" and reported_medium == "wired" and not radio and not bridged:
        issues.append("reported_wired")
    if node.link == "wired" and radio:
        issues.append("wired_wifi")
    if ap and node.parent_id and str(node.parent_id) != ap:
        issues.append("ap_conflict")
    return issues


def _serving_router(topology: Topology, node: Node) -> str | None:
    """The router or gateway above a radio, or None when the radio hangs from neither."""
    router = node
    while router.node_type not in {"router", "gateway"} and router.parent_id:
        router = topology.nodes[router.parent_id]
    return str(router.node_id) if router.node_type in {"router", "gateway"} else None


def wifi_report(topology: Topology, states: SourceStates, now: float, ssid_history: dict[Any, Any] | None = None, *,
                registry: Any = None, followed: Mapping[UUID, Node] | None = None) -> dict[UUID, dict[str, Any]]:
    """Collect radio evidence once per refresh. Shared SSIDs only identify common routers.

    ``followed`` holds the equipment read through another tracker of its router than the declared one.
    """
    report: dict[UUID, dict[str, Any]] = {}
    networks: defaultdict[str, set[str | None]] = defaultdict(set)
    followed = followed or {}
    for declared in topology.nodes.values():
        node = followed.get(declared.node_id, declared)
        source = tracker_connector(registry, node.router_tracker)
        ssid_origin = node.ssid_entity
        radio_origin = node.bssid_entity
        observed = source_value(states, node.ssid_entity, "ssid", now, node.network_max_age)
        if not observed and node.router_tracker:
            ssid_origin = node.router_tracker
            observed = source_value(states, node.router_tracker, "ssid", now, node.network_max_age, source.tracker.network)
        radio = source_value(states, node.bssid_entity, "bssid", now, node.network_max_age)
        if not radio:
            radio_origin = node.router_tracker
            radio = source_value(states, node.router_tracker, "bssid", now, node.network_max_age)
        ap = topology.declared_radios.radios.get(radio)
        reported_medium = _reported_medium(states, node, now, source)
        issues = _link_issues(topology, node, reported_medium, radio, ap)
        named_by = states.get(ssid_origin) if ssid_origin else None
        mismatch = observed and node.usual_ssid and observed != node.usual_ssid
        if mismatch and named_by:
            since = named_by.last_changed.timestamp()
            if ssid_history is not None:
                signature = (ssid_origin, observed, node.usual_ssid)
                previous = ssid_history.get(node.node_id)
                since = previous[1] if previous and previous[0] == signature else now
                ssid_history[node.node_id] = (signature, since)
            if now - since >= 300:
                issues.append("ssid_difference")
        elif ssid_history is not None:
            ssid_history.pop(node.node_id, None)
        diagnostics = _identity_diagnostics(topology, node, states, now, registry)
        evidence: dict[str, dict[str, Any]] = {}
        for key, entity, value in (("ssid", ssid_origin, observed), ("bssid", radio_origin, radio),
                                   ("link", node.router_tracker, reported_medium)):
            if entity and value and (source_state := states.get(entity)) is not None:
                evidence[key] = {"entity": entity, "at": source_state.last_reported.timestamp(), "value": value}
        report[node.node_id] = dict(wifi_evidence=evidence, observed_ssid=observed, usual_ssid=node.usual_ssid,
                                    observed_bssid=radio, radio_ap=ap, reported_medium=reported_medium, wifi_issues=issues,
                                    wifi_diagnostics=diagnostics)
        if node.node_type in RADIO_NODES:
            owner = _serving_router(topology, node)
            for name in {*node.broadcast_ssids.splitlines(), observed}:
                if name:
                    networks[name].add(owner)
    for node in topology.nodes.values():
        item = report[node.node_id]
        owners = networks[item["observed_ssid"] or item["usual_ssid"]]
        if (len(owners) == 1 and None not in owners and node.link != "wired" and not node.parent_id
                and not node.is_root and node.node_type not in RADIO_NODES and not topology.children[node.node_id]):
            item["ssid_router"] = next(iter(owners))
    return report


def identity_sensor(entry: Any, state: State | None, kind: str) -> bool:
    """Identify a network identifier by its field name, excluding measured quantities."""
    if entry.domain != "sensor":
        return False
    attrs = state.attributes if state else {}
    if any(attrs.get(key) or getattr(entry, key, None) for key in ("unit_of_measurement", "state_class")):
        return False
    if (attrs.get("device_class") or getattr(entry, "device_class", None)
            or getattr(entry, "original_device_class", None)) not in {None, "enum"}:
        return False
    for field in (entry.translation_key, entry.original_name, entry.entity_id.split(".", 1)[1], entry.unique_id):
        tokens = re.findall(r"[^\W_]+", (field or "").casefold())
        if tokens and tokens[-1].isdigit():
            tokens.pop()
        if tokens and tokens[-1] in {"connected", "connecte", "connecté", "current", "actuel"}:
            tokens.pop()
        if tokens and tokens[-1] == kind:
            return True
    return False


def _identifier_attributes(entry: Any) -> tuple[tuple[str, str], ...]:
    """The attribute that holds each network identifier: a tracker may name the network another way."""
    network = connector(entry.platform).tracker.network if entry is not None and entry.domain == "device_tracker" else "ssid"
    return ("ssid", network), ("bssid", "bssid")


def inventory(registry: Any, states: SourceStates, nodes: Iterable[Node], disabled: Collection[str] = ()) -> list[dict[str, Any]]:
    """Include disabled entries and observed attributes; identify candidates without guessing from values."""
    mappings = defaultdict(list)
    radios: dict[str | None, str] = {}
    for node in nodes:
        for configured in node.radio_bssids.split():
            address = bssid(configured.partition("@")[0])
            if address:
                radios[address] = node.name
        if node.router_tracker:
            for kind, attribute in _identifier_attributes(registry.async_get(node.router_tracker)):
                if (tracker := states.get(node.router_tracker)) and attribute in tracker.attributes:
                    mappings[node.router_tracker, kind].append(node.name)
        for entity, kind in ((node.ssid_entity, "ssid"), (node.bssid_entity, "bssid")):
            if entity:
                mappings[entity, kind].append(node.name)
    rows = []
    for entry in registry.entities.values():
        # What a Wi-Fi listener publishes is read as such, never chosen as the sensor of an equipment.
        if entry.platform in disabled or entry.domain not in {"sensor", "device_tracker"} or listener_object(entry) is not None:
            continue
        state = states.get(entry.entity_id)
        for kind, attribute in _identifier_attributes(entry):
            attr = state is not None and attribute in state.attributes
            mapped = mappings.get((entry.entity_id, kind), [])
            if not (identity_sensor(entry, state, kind) or mapped or entry.domain == "device_tracker" and attr):
                continue
            raw = state.attributes[attribute] if attr and state is not None else state.state if state and entry.domain == "sensor" else None
            value = ssid(raw) if kind == "ssid" else bssid(raw) if isinstance(raw, str) else None
            if state and (state.attributes.get("restored") or state.state in {"unknown","unavailable"}
                          or entry.domain == "device_tracker" and state.state != "home"):
                value = None
            elif value is None and not mapped and raw is not None and str(raw).strip().casefold() not in NO_NETWORK:
                # A real reading contradicts the inferred field type. Disabled or absent readings remain discoverable.
                continue
            rows.append(dict(radio=radios.get(value) if kind == "bssid" else None, name=(state.attributes.get("friendly_name") if state else None) or entry.original_name,
                             entity=entry.entity_id, kind=kind, source=entry.platform, mapped=mapped,
                             disabled=entry.disabled_by, value=value, attribute=attr,
                             updated=state.last_reported.timestamp() if state else None))
    return sorted(rows, key=lambda row: (row["entity"], row["kind"]))
