"""Reconcile stable incident identities against qualified faults."""

from collections import defaultdict
from collections.abc import Mapping, Set
from dataclasses import dataclass, replace
from uuid import UUID, uuid4

from .health import NEUTRAL, Health
from .models import Status
from .topology import Topology


@dataclass(frozen=True, slots=True)
class Incident:
    incident_id: UUID
    cause: UUID
    affected: frozenset[UUID]
    opened_at: float
    updated_at: float
    confidence: str
    severity: str
    resolution: str | None = None
    resolved_at: float | None = None


def reconcile(
    topology: Topology,
    states: Mapping[UUID, Health],
    active: Mapping[UUID, Incident],
    now: float,
    settings: Set[UUID] = frozenset(),
) -> tuple[dict[UUID, Incident], tuple[Incident, ...]]:
    """Return the new active index and records to append or publish.

    ``settings`` names the equipment whose state just changed because an administrator
    changed how it is read or tracked: an incident that ends for that reason is resolved as
    ``setting_changed``, never as a return of the equipment.
    """
    affected: dict[UUID, set[UUID]] = defaultdict(set)
    for node_id, state in states.items():
        if state.maintenance_inherited or topology.nodes[node_id].importance == "ignored":
            continue
        if state.effective in {Status.OFFLINE, Status.UNREACHABLE}:
            affected[state.cause or node_id].add(node_id)

    result = {}
    changed = []
    for cause, nodes in affected.items():
        members = frozenset(nodes)
        confidence = states[cause].confidence
        severity = "critical" if any(
            topology.nodes[node_id].importance == "critical" for node_id in members
        ) else "normal"
        incident = active.get(cause)
        if incident is None:
            incident = Incident(uuid4(), cause, members, now, now, confidence, severity)
            changed.append(incident)
        elif (incident.affected, incident.confidence, incident.severity) != (
            members, confidence, severity
        ):
            incident = replace(
                incident, affected=members, confidence=confidence, severity=severity,
                updated_at=now,
            )
            changed.append(incident)
        result[cause] = incident

    for cause, incident in active.items():
        if cause in result:
            continue
        current = states.get(cause)
        if current is None:
            reason = "configuration_removed"
        elif topology.nodes[cause].importance == "ignored":
            # Observed from now on: its absence opens no incident, so the one it had ends.
            reason = "setting_changed"
        elif cause in settings and (current.own in NEUTRAL or (current.own == Status.ONLINE and current.reason != "pending")):
            reason = "setting_changed"
        elif current.maintenance_inherited or current.own in NEUTRAL:
            reason = "suppressed"
        elif current.cause in result and cause in result[current.cause].affected:
            reason = "correlated_upstream"
        elif current.own == Status.ONLINE and current.reason != "pending":
            reason = "reachable"
        else:
            result[cause] = incident
            continue
        changed.append(replace(incident, resolution=reason, resolved_at=now, updated_at=now))
    return result, tuple(changed)
