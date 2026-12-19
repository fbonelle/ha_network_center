"""Aggregate the declared physical topology independently of Home Assistant."""

from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from .health import Health
from .incidents import Incident
from .models import Status
from .topology import Topology

_FAILED = {Status.OFFLINE, Status.UNREACHABLE}
_SEVERITY = {"ok": 0, "unknown": 1, "degraded": 2, "down": 3}
SUMMARY_STATES = (*_SEVERITY, "maintenance")


@dataclass(frozen=True, slots=True)
class Summary:
    status: str
    counts: dict[str, int]
    incident_count: int
    primary_cause_id: UUID | None = None

    def payload(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "counts": self.counts,
            "incident_count": self.incident_count,
            "primary_cause_id": str(self.primary_cause_id) if self.primary_cause_id else None,
        }


def _own_counts(importance: str | None, state: Health) -> Counter[str]:
    """One equipment's own contribution: observed only, at rest on purpose, or supervised.

    ``observe_only`` counts the equipment whose tracking is observe: its absence opens no
    incident. ``known`` counts the supervised equipment whose state is decided, online or not.
    """
    counts = Counter(total=1)
    if importance == "ignored":
        counts["observe_only"] = 1
    elif state.own == Status.POWERED_OFF:
        counts["powered_off"] = 1
    elif state.maintenance_inherited or state.own == Status.MAINTENANCE:
        counts["maintenance"] = 1
    elif state.own == Status.SLEEPING:
        counts["sleeping"] = 1
    else:
        counts["supervised"] = 1
        counts[state.effective.value] += 1
        if state.effective != Status.UNKNOWN and state.reason != "pending":
            counts["known"] = 1
    return counts


def _coverage_status(counts: Counter[str]) -> str:
    """A branch without fault: how much of what it supervises has been observed."""
    if counts["supervised"] == 0:
        return "maintenance" if counts["maintenance"] or counts["powered_off"] else "unknown"
    if counts["known"] == 0:
        return "unknown"
    return "degraded" if counts["known"] < counts["supervised"] else "ok"


def summarize(
    topology: Topology,
    health: Mapping[UUID, Health],
    incidents: Mapping[UUID, Incident],
    *,
    global_maintenance: bool = False,
) -> tuple[Summary, dict[UUID, Summary]]:
    """Return independent LAN and branch summaries from the current evidence."""
    totals: dict[UUID, Counter[str]] = {}
    branch_incidents: dict[UUID, set[UUID]] = defaultdict(set)
    incidents_by_id = {item.incident_id: item for item in incidents.values()}
    for incident in incidents.values():
        for node_id in incident.affected:
            if node_id in topology.nodes:
                branch_incidents[node_id].add(incident.incident_id)
    branches = {}
    status_by_node: dict[UUID, str] = {}
    critical_faults = set()
    outage_causes: dict[UUID, set[UUID]] = {}

    def summary(status: str, counts_by_state: Counter[str], ids: set[UUID]) -> Summary:
        first = min(
            (incidents_by_id[identifier] for identifier in ids),
            key=lambda item: (
                item.severity != "critical", item.confidence != "confirmed",
                item.opened_at, item.incident_id,
            ),
            default=None,
        )
        counts = {
            key: counts_by_state[key]
            for key in ("total", "supervised", "known", "online", "offline",
                        "unreachable", "sleeping", "maintenance", "powered_off", "unknown", "observe_only")
        }
        return Summary(status, counts, len(ids), first.cause if first else None)

    for node_id in reversed(topology.order):
        node = topology.nodes[node_id]
        state = health[node_id]
        children = topology.children[node_id]
        counts = _own_counts(node.importance, state)

        own_fault = bool(counts["supervised"]) and state.effective in _FAILED
        direct_fault = any(
            totals[child]["direct_problem"] or status_by_node[child] == "down" for child in children
        )
        critical_fault = (
            (own_fault and node.importance == "critical")
            or any(child in critical_faults for child in children)
        )
        if critical_fault:
            critical_faults.add(node_id)
        contradictory = bool(counts["supervised"]) and state.reason in {
            "contradictory_observations", "power_conflict",
        }
        dependent_causes = set()
        for child in children:
            dependent_causes.update(outage_causes[child])
            counts.update(totals[child])
            branch_incidents[node_id].update(branch_incidents[child])
        counts["direct_problem"] = int(bool(own_fault or contradictory))
        muted = state.maintenance_inherited or state.own in {Status.MAINTENANCE, Status.POWERED_OFF}
        is_isolated = (
            state.effective in _FAILED and not counts["online"]
            and (state.cause or node_id) in dependent_causes
        )
        if state.effective == Status.UNREACHABLE and state.cause is not None and own_fault:
            dependent_causes.add(state.cause)
        outage_causes[node_id] = dependent_causes
        if muted:
            status = "maintenance"
        elif is_isolated:
            status = "down"
        elif own_fault or direct_fault or critical_fault or contradictory:
            status = "degraded"
        else:
            status = _coverage_status(counts)
        totals[node_id] = counts
        status_by_node[node_id] = status
        if children:
            branches[node_id] = summary(status, counts, branch_incidents[node_id])

    roots = [node_id for node_id in topology.order if topology.nodes[node_id].parent_id is None]
    total: Counter[str] = Counter()
    for node_id in roots:
        total.update(totals[node_id])
    candidates = [
        status_by_node[node_id] for node_id in roots
        if topology.nodes[node_id].is_root and status_by_node[node_id] != "maintenance"
    ]
    if critical_faults:
        candidates.append("degraded")
    if any(status == "down" for status in status_by_node.values()):
        candidates.append("down")
    if global_maintenance or (
        not total["supervised"] and total["maintenance"] + total["powered_off"] > 0
    ):
        lan_status = "maintenance"
    else:
        lan_status = max(candidates, key=_SEVERITY.__getitem__, default="unknown")
    return summary(lan_status, total, set(incidents_by_id)), branches
