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

    Three passes over the tree. From the top down, what each equipment says of itself, so
    that a declared maintenance or switch-off reaches what hangs from it. From the bottom up,
    a switch or an access point without evidence of its own that answers through a child.
    From the top down again, the equipment upstream that explains a failure.

    ``settled`` names the equipment whose way of reading presence an administrator just
    changed: the evidence at hand decides their state at once, without the grace that
    confirms a new failure in time and without waiting as unknown.
    """
    old = previous or {}
    evidence = _usable_evidence(topology, observations, now, unavailable_providers)
    states = _own_states(
        topology, evidence, old, now=now, maintenance=maintenance, powered_off=powered_off, checkins=checkins or {},
        global_maintenance=global_maintenance, grace_period=grace_period, settled=settled,
    )
    _answer_through_children(topology, states)
    _attribute_causes(topology, states, old)
    return states


def _usable_evidence(
    topology: Topology, observations: Iterable[Observation], now: float, unavailable_providers: Set[str]
) -> dict[UUID, list[Observation]]:
    """The observations a decision may read, by equipment.

    Those of an equipment of the tree, from a provider that answers, current, that say
    something, and of a service only its answers: a failed application is no host outage.
    """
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
    return evidence


def _own_states(
    topology: Topology,
    evidence: Mapping[UUID, list[Observation]],
    old: Mapping[UUID, Health],
    *,
    now: float,
    maintenance: Set[UUID],
    powered_off: Set[UUID],
    checkins: Mapping[UUID, float],
    global_maintenance: bool,
    grace_period: int,
    settled: Set[UUID],
) -> dict[UUID, Health]:
    """What each equipment says of itself, from the top of the tree down.

    Its evidence decides first, then the check-in an intermittent equipment owes, then a
    declared maintenance or switch-off, which what hangs from the equipment inherits.
    """
    # Read for every equipment at every refresh: an empty set is not asked about each of them.
    paused, switched_off, reread = bool(maintenance), bool(powered_off), bool(settled)
    states: dict[UUID, Health] = {}
    inherited: dict[UUID | None, bool] = {}
    for node_id in topology.order:
        node = topology.nodes[node_id]
        neutralized = global_maintenance or inherited.get(node.parent_id, False)
        known_before = old.get(node_id, _NO_HEALTH)
        in_maintenance = paused and node_id in maintenance
        off = switched_off and node_id in powered_off
        earlier = known_before
        if _was_paused(known_before) and not (neutralized or in_maintenance or off):
            earlier = _after_maintenance(known_before)
        seen_now = evidence.get(node_id, _NO_EVIDENCE)
        state = _direct(node, seen_now, earlier, now, grace_period, reread and node_id in settled)
        interval = node.expected_checkin_interval
        if node.sleepy and interval:
            state = _checked_in(node, interval, state, seen_now, earlier, checkins.get(node_id), now)
        if in_maintenance or off:
            state = _declared(state, in_maintenance)
        inherited[node_id] = neutralized or state.own in {Status.MAINTENANCE, Status.POWERED_OFF}
        states[node_id] = replace(
            state, maintenance_inherited=neutralized, last_evidence=_last_evidence(seen_now, known_before.last_evidence)
        )
    return states


def _was_paused(earlier: Health) -> bool:
    """Whether the equipment was under maintenance at the refresh before, its own or one above it."""
    return earlier.own == Status.MAINTENANCE or earlier.maintenance_inherited


def _after_maintenance(earlier: Health) -> Health:
    """What is known of an equipment that leaves maintenance.

    Leaving maintenance restarts the grace: a failure seen under maintenance is not carried
    over as known, so the equipment waits as unknown until it is confirmed.
    """
    return replace(earlier, pending_since=None, failure_key=(),
                   own=Status.UNKNOWN if earlier.own == Status.OFFLINE else earlier.own)


def _checked_in(
    node: Node, interval: int, state: Health, seen_now: list[Observation], earlier: Health, dated: float | None, now: float
) -> Health:
    """The state of an intermittent equipment that owes a check-in every ``interval`` seconds.

    The last check-in is the newest proof that the equipment was there: what its presence
    source dates, what was known, and the proof this evaluation rests on. An equipment that
    answers now has checked in now, whatever the age of the state its source keeps: an
    integration that publishes on change writes "on" once, and that state holds for as long
    as the device stays connected. For a strict equipment that proof comes from the source or
    the entity imposed alone: an answer the decision does not read is no check-in either.
    Past the interval and its tolerance the equipment is offline; before that, one that does
    not answer sleeps.
    """
    answers = state.own == Status.ONLINE and state.pending_since is None
    proofs = [item.observed_at for item in _answers(node, seen_now, _candidates(node, seen_now))] if answers else []
    last = max((moment for moment in (dated, earlier.last_checkin, *proofs) if moment is not None), default=None)
    if last is None:
        return state
    if now >= last + interval + node.checkin_tolerance:
        state = Health(own=Status.OFFLINE, reason="checkin_overdue", confidence="inferred")
    elif state.own != Status.ONLINE:
        state = Health(own=Status.SLEEPING, reason="absence_allowed")
    return replace(state, last_checkin=last)


def _declared(state: Health, in_maintenance: bool) -> Health:
    """A declared maintenance, else a declared switch-off, replaces the own status and keeps what the evidence says."""
    if in_maintenance:
        return replace(state, own=Status.MAINTENANCE, reason="explicit_maintenance", read=state.own)
    reason = "power_conflict" if state.own == Status.ONLINE else "intentional_power_off"
    return replace(state, own=Status.POWERED_OFF, reason=reason, read=state.own)


def _last_evidence(seen_now: list[Observation], known: float | None) -> float | None:
    """The newest answer of an equipment, kept once it has expired."""
    seen = [item.observed_at for item in seen_now if item.reachable]
    return max([*seen, *([known] if known is not None else [])], default=None)


# The equipment whose children prove that it answers, when it has no evidence of its own.
ANSWERS_THROUGH_CHILDREN = frozenset({"switch", "access_point"})


def _answer_through_children(topology: Topology, states: dict[UUID, Health]) -> None:
    """A switch or an access point without evidence of its own answers when a child does, from the bottom of the tree up.

    A strict equipment takes that proof only when its children are the source imposed on it.
    """
    for node_id in reversed(topology.order):
        state = states[node_id]
        node = topology.nodes[node_id]
        if (
            state.own == Status.UNKNOWN
            and (not node.strict or node.state_source == Source.CHILDREN)
            and node.node_type in ANSWERS_THROUGH_CHILDREN
            and any(states[child].own == Status.ONLINE for child in topology.children[node_id])
        ):
            states[node_id] = replace(
                state, own=Status.ONLINE, confidence="inferred",
                source=Source.CHILDREN, reason="reachable_child",
            )


def _attribute_causes(topology: Topology, states: dict[UUID, Health], old: Mapping[UUID, Health]) -> None:
    """The effective status of each equipment, from the top of the tree down.

    An equipment that does not answer is unreachable, not offline, when an equipment upstream
    explains it; every other one keeps its own status.
    """
    for node_id in topology.order:
        state = states[node_id]
        cause = None
        confidence = state.confidence
        if state.own in {Status.OFFLINE, Status.UNKNOWN} and state.failed_observers:
            cause, confidence = _upstream_cause(topology, states, node_id, state, old.get(node_id))
        states[node_id] = replace(
            state,
            effective=Status.UNREACHABLE if cause is not None else state.own,
            confidence=confidence,
            cause=cause,
        )


def _upstream_cause(
    topology: Topology, states: Mapping[UUID, Health], node_id: UUID, state: Health, previous_state: Health | None
) -> tuple[UUID | None, str]:
    """The equipment upstream that explains a failure, and the confidence of the state with it.

    Each observer that fails names what blocks its way to the equipment: the first equipment
    offline on that way, else the cause known before while it is kept. The failure has a
    cause when every observer names the same one; a cause that is only kept is inferred.
    """
    retained = _retained_cause(states, state, previous_state)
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
        return cause, "inferred" if cause == retained else state.confidence
    return None, state.confidence


def _retained_cause(states: Mapping[UUID, Health], state: Health, previous_state: Health | None) -> UUID | None:
    """The cause known before, kept while that equipment waits as unknown and the same failure lasts."""
    if previous_state is None:
        return None
    previous_cause = previous_state.cause
    if (
        previous_cause is not None
        and previous_cause in states
        and states[previous_cause].own == Status.UNKNOWN
        and not states[previous_cause].maintenance_inherited
        and set(state.failure_key).intersection(previous_state.failure_key)
    ):
        return previous_cause
    return None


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
    """What the evidence of an equipment says of it, before any check-in or declaration.

    The observation of the most direct source, the newest, decides. An answer the decision
    may rest on makes the equipment online, unless the best observation is a tracker that
    says absent; a tracker alone that says absent is weak evidence and proves nothing; an
    intermittent equipment without an expected check-in sleeps; any other absence is a
    failure, confirmed once it has lasted its grace.
    """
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
        return _answering(best, successes, candidates)
    if best.source == Source.DEVICE:
        return Health(source=best.source, reason="weak_negative_evidence")
    if node.sleepy and node.expected_checkin_interval is None:
        return Health(own=Status.SLEEPING, source=best.source, reason="absence_allowed")
    return _failing(node, candidates, best, old, now, 0 if settled else node.grace_period if node.grace_period is not None else grace)


def _answering(best: Observation, successes: list[Observation], candidates: list[Observation]) -> Health:
    """An equipment that answers: by its best observation, else by the most direct answer, with what contradicts it."""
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


def _failing(node: Node, candidates: list[Observation], best: Observation, old: Health, now: float, interval: int) -> Health:
    """An equipment that does not answer: pending while its grace lasts, offline once ``interval`` seconds have passed.

    The failure is known by who reports it: while one of them already reported it, the grace
    goes on from the moment it began, else it starts now.
    """
    key = tuple(sorted({
        f"{item.provider_id}:{item.source}:{item.entity_id or ''}:{item.observer_node_id}"
        for item in candidates if not item.reachable
    }))
    start = old.pending_since if set(key).intersection(old.failure_key) else None
    start = now if start is None else start
    if now - start < interval:
        # A known answer or a known failure stands while the grace confirms the new
        # evidence; only an equipment without a known state waits as unknown.
        retained = old.own if old.own in (Status.ONLINE, Status.OFFLINE) else Status.UNKNOWN
        return Health(
            own=retained, source=best.source, pending_since=start,
            reason="pending", failure_key=key,
        )
    # Where the failure is seen from, when every observation says it: what the search for an upstream cause starts from.
    observers = tuple(sorted({
        item.observer_node_id for item in candidates if item.observer_node_id is not None
    })) if all(item.observer_node_id is not None for item in candidates) else ()
    return Health(
        own=Status.OFFLINE, confidence="confirmed", source=best.source,
        pending_since=start, reason="no_response", failed_observers=observers, failure_key=key,
    )
