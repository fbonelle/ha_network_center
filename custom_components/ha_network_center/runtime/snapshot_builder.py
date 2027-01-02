"""Construction of the published snapshot from what one supervision refresh decided.

The refresh reads the sources, evaluates health and reconciles incidents, then hands the
result to this module, which only arranges it: no Home Assistant call, no write and no
event. It changes nothing it receives (``SnapshotInputs`` cannot be reassigned, and the
values it holds are read only), so the same inputs always build the same snapshot, and a
test can build one without a running Home Assistant. The equipment rows themselves are
built by ``NodeRows`` and handed in; ``annotate_row`` completes each row, built for this
snapshot alone, before the refresh decides whether the row already published says the same
(``keep_unchanged``).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from ..const import VERSION
from ..model.topology import Topology
from ..sources.presence import silence


@dataclass(frozen=True, slots=True)
class SnapshotInputs:
    """Everything a snapshot holds besides its equipment rows, as the refresh decided it."""

    schema_version: int
    configuration_revision: int
    lan: dict[str, Any]
    wan: dict[str, Any] | None
    animations: bool
    appearance: str
    last_export: float | None
    discovery_settings: dict[str, Any]
    address_alert: dict[str, Any]
    alert_settings: dict[str, Any]
    alerts_unreached: list[dict[str, Any]]
    storage_failed_at: float | None
    network_controls: dict[str, Any]
    address_sweep: dict[str, Any]
    reverse_dns: dict[str, Any]
    identity_probes: dict[str, dict[str, Any]]
    probe_cycle: dict[str, Any] | None
    address_plans: list[dict[str, Any]] | None
    address_findings: dict[str, list[dict[str, Any]]]
    access_point_detail_missing: Any
    access_point_doubts: list[dict[str, Any]]
    unknown_access_points: list[dict[str, Any]]
    listener_attention: Any
    agents: list[dict[str, Any]]
    listener_versions: list[dict[str, Any]]
    channel_analysis: dict[str, Any] | None
    wifi_modes: Mapping[str, str]
    sources: list[dict[str, Any]] | None
    wifi_networks: list[dict[str, Any]]
    radio_proposals: list[dict[str, Any]]
    refused_proposals: frozenset[tuple[str, str, str | None]]
    wifi_security: list[dict[str, Any]]
    lost_sources: list[dict[str, Any]]
    supervision: Mapping[str, Any]
    thresholds: Mapping[str, float]
    paused_since: float | None
    global_maintenance: bool
    global_maintenance_until: float | None
    observer_id: UUID | None
    incidents: Iterable[Any]


def lost_source_rows(lost: Mapping[str, tuple[str, ...]], topology: Topology) -> list[dict[str, Any]]:
    """The records that lost an entity they read, for which they still name none in its place.

    A record reads several services: those it lost stay to review whatever the others it reads.
    """
    found = []
    for key, fields in sorted(lost.items()):
        try:
            node = topology.nodes.get(UUID(key))
        except ValueError:
            continue
        if node is not None and (still := [field for field in fields if field == "service_entities" or not getattr(node, field, None)]):
            found.append({"node_id": key, "fields": still})
    return found


def build_snapshot(inputs: SnapshotInputs, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The snapshot of one refresh, its top-level fields in the order the panel has always received them."""
    refused = inputs.refused_proposals
    return {
        "schema_version": inputs.schema_version,
        "configuration_revision": inputs.configuration_revision,
        "lan": inputs.lan,
        "wan": inputs.wan,
        "display": {"animations": inputs.animations, "appearance": inputs.appearance},
        "last_export": inputs.last_export,
        "discovery_settings": inputs.discovery_settings,
        "address_alert": inputs.address_alert,
        "alert_settings": inputs.alert_settings,
        "alerts_unreached": inputs.alerts_unreached,
        "storage_failed_at": inputs.storage_failed_at,
        # A panel left open since before an update compares it with its own.
        "version": VERSION,
        "network_controls": inputs.network_controls,
        "address_sweep": inputs.address_sweep,
        "reverse_dns": inputs.reverse_dns,
        "identity_probes": inputs.identity_probes,
        "probe_cycle": inputs.probe_cycle,
        "address_plans": inputs.address_plans,
        "address_findings": inputs.address_findings,
        "access_point_detail_missing": inputs.access_point_detail_missing,
        # The access points a router names for clients the Wi-Fi listeners prove elsewhere.
        "access_point_doubts": inputs.access_point_doubts,
        # The access points a router names for its clients and that no record answers to.
        "unknown_access_points": inputs.unknown_access_points,
        "listener_attention": inputs.listener_attention,
        # Each agent with its networks and where its functions stand.
        "agents": inputs.agents,
        "listener_versions": inputs.listener_versions,
        "channel_analysis": inputs.channel_analysis,
        # What each Wi-Fi band is for: the advice about its channels follows it.
        "wifi_modes": inputs.wifi_modes,
        # Each source with its state: active, silent, failing in part or whole, or turned off.
        "sources": inputs.sources,
        # Each Wi-Fi network of the home with what it is for, and what its access points still say of it.
        "wifi_networks": inputs.wifi_networks,
        # Networks the clients report that an access point does not declare yet.
        "wifi_proposals": [{key: value for key, value in item.items() if key != "entity"}
                           for item in inputs.radio_proposals
                           if (item["node_id"], item["ssid"], item.get("bssid")) not in refused],
        # The proposals an administrator refused: they are no longer made, and can be offered again.
        "wifi_refusals": [{"node_id": node_id, "ssid": ssid, **({"bssid": bssid} if bssid else {})}
                          for node_id, ssid, bssid in sorted(refused, key=lambda item: (item[0], item[1], item[2] or ""))],
        # What the protection of the declared networks, as the Wi-Fi listeners hear it, leaves to review.
        "wifi_security": inputs.wifi_security,
        "lost_sources": inputs.lost_sources,
        "supervision": dict(inputs.supervision),
        "thresholds": dict(inputs.thresholds),
        "paused_since": inputs.paused_since,
        "global_maintenance": inputs.global_maintenance,
        "global_maintenance_until": inputs.global_maintenance_until,
        "observer_node_id": str(inputs.observer_id) if inputs.observer_id else None,
        "nodes": rows,
        "incidents": [
            {
                "incident_id": str(item.incident_id), "cause": str(item.cause),
                "severity": item.severity, "opened_at": item.opened_at,
                "affected": sorted(str(node_id) for node_id in item.affected),
            }
            for item in inputs.incidents
        ],
    }


def annotate_row(item: dict[str, Any], inventory_values: Mapping[UUID, Any],
                 node_sources: Mapping[UUID, Mapping[str, Any]]) -> None:
    """Add to a row what the inventory read for it, and what is missing for a row without news.

    The row was built for this snapshot only: it is completed in place, before anything keeps it.
    """
    if values := inventory_values.get(UUID(item["node_id"])):
        item["inventory_readings"] = values
    if item["effective_status"] == "unknown":
        # No news: what is missing, so that the panel says it instead of a bare "unknown".
        read = node_sources.get(UUID(item["node_id"]), {})
        item["silent"] = silence(read.get("presence") or read.get("connectivity", {}))


def keep_unchanged[Key, Value](fresh: Mapping[Key, Value], previous: Mapping[Key, Value]) -> dict[Key, Value]:
    """The fresh values, each replaced by the previous object that equals it.

    A refresh computes again what it knows of every equipment, and most of it says what the
    refresh before said. Keeping the object already held lets the fresh copy be freed at
    once: what a refresh leaves behind is then what changed, not one new set of containers
    per equipment, which Python's garbage collector would otherwise age into its oldest
    generation and pay for with a full collection of the whole of Home Assistant's memory,
    every few refreshes on a large tree.
    """
    return {key: held if (held := previous.get(key)) == value else value for key, value in fresh.items()}


def node_evidence(node_ids: Iterable[UUID], wifi: Mapping[UUID, Mapping[str, Any]],
                  node_sources: Mapping[UUID, Any], link_quality: Mapping[UUID, Mapping[str, Any]],
                  previous: Mapping[str, dict[str, Any]] | None = None) -> dict[str, dict[str, Any]]:
    """Per-equipment evidence kept out of the snapshot: its reading times change at every report.

    With ``previous``, the evidence of the refresh before: an equipment whose evidence did not
    change keeps the object already held (``keep_unchanged``).
    """
    fresh = {
        str(node_id): {"wifi_evidence": wifi[node_id]["wifi_evidence"],
                       "wifi_diagnostics": wifi[node_id]["wifi_diagnostics"],
                       "source_diagnostics": node_sources[node_id],
                       # When the signal was measured: it changes at every report, so only an open record reads it.
                       **({"signal_at": at} if (at := link_quality.get(node_id, {}).get("signal_at")) else {})}
        for node_id in node_ids}
    return keep_unchanged(fresh, previous) if previous else fresh
