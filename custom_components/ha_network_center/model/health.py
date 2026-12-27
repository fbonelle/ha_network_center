"""Evaluate direct evidence, passive positives and declared-path outages."""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Set
from dataclasses import dataclass, replace
from uuid import UUID

from .models import Node, Observation, Source, Status
from .topology import Topology

PRIORITY = {source: index for index, source in enumerate(Source)}
NEUTRAL = {Status.POWERED_OFF, Status.MAINTENANCE, Status.SLEEPING}


@dataclass(frozen=True, slots=True)
class Health:
    own: Status = Status.UNKNOWN
    effective: Status = Status.UNKNOWN
    confidence: str = "unknown"
    source: Source | None = None
    pending_since: float | None = None
    reason: str = "insufficient_evidence"
    cause: UUID | None = None
    maintenance_inherited: bool = False
    failed_observers: tuple[UUID, ...] = ()
    failure_key: tuple[str, ...] = ()
    last_checkin: float | None = None
    # Newest positive observation, kept after it expires; read on demand by the details view.
    last_evidence: float | None = None
    # What the evidence itself says under a declared maintenance or switch-off, which replace
    # the own status: the connectivity entity keeps publishing what is really read.
    read: Status | None = None


# What stands for an equipment never evaluated, and for one without evidence at this refresh.
_NO_HEALTH = Health()
_NO_EVIDENCE: list[Observation] = []


def evaluate(
    topology: Topology,
    observations: Iterable[Observation],
    *,
    now: float,
    previous: Mapping[UUID, Health] | None = None,
    unavailable_providers: Set[str] = frozenset(),
    maintenance: Set[UUID] = frozenset(),
    powered_off: Set[UUID] = frozenset(),
    checkins: Mapping[UUID, float] | None = None,
    global_maintenance: bool = False,
    grace_period: int = 120,
    settled: Set[UUID] = frozenset(),
) -> dict[UUID, Health]:
    """Reevaluate at observation changes and at evidence or grace deadlines.

    ``settled`` names the equipment whose way of reading presence an administrator just
    changed: the evidence at hand decides their state at once, without the grace that
    confirms a new failure in time and without waiting as unknown.
    """
    old = previous or {}
    # Read for every equipment at every refresh: an empty set is not asked about each of them.
    paused, switched_off, reread = bool(maintenance), bool(powered_off), bool(settled)
    evidence: dict[UUID, list[Observation]] = defaultdict(list)
    for item in observations:
        if (
            item.node_id in topology.nodes
            and item.provider_id not in unavailable_providers
            and item.observed_at <= now < item.expires_at
            and item.reachable is not None
            and (not item.service or item.reachable)
        ):
            evidence[item.node_id].append(item)

    states = {}
    inherited: dict[UUID | None, bool] = {}
    for node_id in topology.order:
        node = topology.nodes[node_id]
        neutralized = global_maintenance or inherited.get(node.parent_id, False)
        known_before = old.get(node_id, _NO_HEALTH)
        earlier = known_before
        in_maintenance = paused and node_id in maintenance
        off = switched_off and node_id in powered_off
        if (
            (earlier.own == Status.MAINTENANCE or earlier.maintenance_inherited)
            and not (neutralized or in_maintenance or off)
        ):
            # Leaving maintenance restarts the grace: a failure seen under maintenance is not
            # carried over as known, so the equipment waits as unknown until it is confirmed.
            earlier = replace(earlier, pending_since=None, failure_key=(),
                              own=Status.UNKNOWN if earlier.own == Status.OFFLINE else earlier.own)
        seen_now = evidence.get(node_id, _NO_EVIDENCE)
        state = _direct(node, seen_now, earlier, now, grace_period, reread and node_id in settled)
        if node.sleepy and node.expected_checkin_interval:
            # The last check-in is the newest proof that the equipment was there: what its
            # presence source dates, what was known, and the proof this evaluation rests on.
            # An equipment that answers now has checked in now, whatever the age of the
            # state its source keeps: an integration that publishes on change writes "on"
            # once, and that state holds for as long as the device stays connected.
            # For a strict equipment that proof comes from the source or the entity imposed alone:
            # an answer the decision does not read is no check-in either.
            answers = state.own == Status.ONLINE and state.pending_since is None
            proofs = [item.observed_at for item in _answers(node, seen_now, _candidates(node, seen_now))] if answers else []
            dated = (checkins or {}).get(node_id)
            last = max((moment for moment in (dated, earlier.last_checkin, *proofs) if moment is not None), default=None)
            if last is not None:
                deadline = last + node.expected_checkin_interval + node.checkin_tolerance
                if now >= deadline:
                    state = Health(own=Status.OFFLINE, reason="checkin_overdue", confidence="inferred")
                elif state.own != Status.ONLINE:
                    state = Health(own=Status.SLEEPING, reason="absence_allowed")
                state = replace(state, last_checkin=last)
        if in_maintenance:
            state = replace(state, own=Status.MAINTENANCE, reason="explicit_maintenance", read=state.own)
        elif off:
            reason = "power_conflict" if state.own == Status.ONLINE else "intentional_power_off"
            state = replace(state, own=Status.POWERED_OFF, reason=reason, read=state.own)
        inherited[node_id] = neutralized or state.own in {Status.MAINTENANCE, Status.POWERED_OFF}
        seen = [item.observed_at for item in seen_now if item.reachable]
        known = known_before.last_evidence
        last_evidence = max([*seen, *([known] if known is not None else [])], default=None)
        states[node_id] = replace(state, maintenance_inherited=neutralized, last_evidence=last_evidence)

    for node_id in reversed(topology.order):
        state = states[node_id]
        node = topology.nodes[node_id]
        if (
            state.own == Status.UNKNOWN
            and (not node.strict or node.state_source == Source.CHILDREN)
            and node.node_type in {"switch", "access_point"}
            and any(states[child].own == Status.ONLINE for child in topology.children[node_id])
        ):
            states[node_id] = replace(
                state, own=Status.ONLINE, confidence="inferred",
                source=Source.CHILDREN, reason="reachable_child",
            )

    for node_id in topology.order:
        state = states[node_id]
        cause = None
        confidence = state.confidence
        if state.own in {Status.OFFLINE, Status.UNKNOWN} and state.failed_observers:
            previous_state = old.get(node_id)
            previous_cause = previous_state.cause if previous_state else None
            retained = (
                previous_cause if previous_state is not None and previous_cause in states
                and states[previous_cause].own == Status.UNKNOWN
                and not states[previous_cause].maintenance_inherited
                and set(state.failure_key).intersection(previous_state.failure_key)
                else None
            )
            blockers = []
            for observer in state.failed_observers:
                path = topology.path(observer, node_id) if observer in topology.nodes else ()
                blocker = next(
                    (step for step in path[:-1]
                     if states[step].own == Status.OFFLINE and not states[step].maintenance_inherited),
                    None,
                )
                blockers.append(blocker or (retained if retained in path[:-1] else None))
            if blockers[0] is not None and len(set(blockers)) == 1:
                cause = blockers[0]
                if cause == retained:
                    confidence = "inferred"
        states[node_id] = replace(
            state,
            effective=Status.UNREACHABLE if cause is not None else state.own,
            confidence=confidence,
            cause=cause,
        )
    return states


def _candidates(node: Node, evidence: list[Observation]) -> list[Observation]:
    """The observations that decide: those of the source and the entity chosen, else, unless the equipment is strict, all of them."""
    preferred = [
        item for item in evidence
        if (node.state_source is None or node.state_source == item.source)
        and (node.state_entity is None or node.state_entity == item.entity_id)
    ]
    return preferred or ([] if node.strict else evidence)


def _answers(node: Node, evidence: list[Observation], candidates: list[Observation]) -> list[Observation]:
    """The answers a decision may rest on: every one, or for a strict equipment those of what is imposed alone."""
    return [item for item in (candidates if node.strict else evidence) if item.reachable]


def _direct(
    node: Node, evidence: list[Observation], old: Health, now: float, grace: int, settled: bool = False
) -> Health:
    candidates = _candidates(node, evidence)
    if not candidates:
        return Health(own=Status.SLEEPING, reason="absence_allowed") if (
            node.sleepy and node.expected_checkin_interval is None
        ) else Health()
    ordered = sorted(candidates, key=lambda item: (
        PRIORITY[item.source], -item.observed_at, item.observation_id
    ))
    best = ordered[0]
    successes = _answers(node, evidence, candidates)
    if successes and (best.reachable or best.source != Source.DEVICE):
        positive = best if best.reachable else min(
            successes, key=lambda item: (PRIORITY[item.source], -item.observed_at)
        )
        conflict = any(not item.reachable for item in candidates)
        return Health(
            own=Status.ONLINE,
            confidence="inferred" if positive.source == Source.DEVICE else "confirmed",
            source=positive.source,
            reason="contradictory_observations" if conflict else "reachable",
        )
    if best.source == Source.DEVICE:
        return Health(source=best.source, reason="weak_negative_evidence")
    if node.sleepy and node.expected_checkin_interval is None:
        return Health(own=Status.SLEEPING, source=best.source, reason="absence_allowed")

    key = tuple(sorted({
        f"{item.provider_id}:{item.source}:{item.entity_id or ''}:{item.observer_node_id}"
        for item in candidates if not item.reachable
    }))
    start = old.pending_since if set(key).intersection(old.failure_key) else None
    start = now if start is None else start
    interval = 0 if settled else node.grace_period if node.grace_period is not None else grace
    observers = tuple(sorted({
        item.observer_node_id for item in candidates if item.observer_node_id is not None
    })) if all(item.observer_node_id is not None for item in candidates) else ()
    if now - start < interval:
        # A known answer or a known failure stands while the grace confirms the new
        # evidence; only an equipment without a known state waits as unknown.
        retained = old.own if old.own in (Status.ONLINE, Status.OFFLINE) else Status.UNKNOWN
        return Health(
            own=retained, source=best.source, pending_since=start,
            reason="pending", failure_key=key,
        )
    return Health(
        own=Status.OFFLINE, confidence="confirmed", source=best.source,
        pending_since=start, reason="no_response", failed_observers=observers, failure_key=key,
    )
