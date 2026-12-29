"""What an equipment would become if a setting were saved now.

A setting that changes how the presence of an equipment is read applies at once: the
evidence at hand decides the state, an open incident may end, and the Journal tells it.
The panel says so before the administrator saves. The announcement is computed here by
the very evaluation a refresh runs, on a record that is not saved: nothing is written,
nothing is published, and no state the runtime holds is touched.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any
from uuid import UUID

from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import State
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from ..const import FAILURE_GRACE
from ..model.health import Health, evaluate
from ..model.incidents import reconcile
from ..model.models import Node, Observation, Source, Status
from ..sources.presence import CONNECTIVITY_PROVIDERS, push_class, read_trackers, silence, tracker_silence

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from ..model.refresh_readings import DecidedPass
    from ..model.topology import Topology
    from ..sources.provider_settings import SourceStates
    from .agent_watch import AgentWatch

# The fields of a record that decide how its presence is read.
PRESENCE_FIELDS = ("state_source", "state_entity", "connectivity_max_age", "network_max_age", "kuma_mode", "strict",
                   "sleepy", "expected_checkin_interval", "checkin_tolerance", "router_tracker", "inventory_tracker",
                   "device_id", "inventory_hidden")


def presence_changes(previous: Node, node: Node) -> tuple[str, ...]:
    """The settings that change how the presence of an equipment is read, between two versions of its record."""
    fields = tuple(name for name in PRESENCE_FIELDS if getattr(previous, name) != getattr(node, name))
    # Observing instead of supervising, or the reverse, changes whether an absence counts.
    if (previous.importance == "ignored") != (node.importance == "ignored"):
        fields = (*fields, "tracking")
    return fields


def power_switch_quality(state: State | None) -> str:
    """Classify a power switch reading; only an observed "off" may neutralize a node."""
    if state is None:
        return "missing"
    if state.attributes.get("restored"):
        return "restored"
    if state.state in (STATE_ON, STATE_OFF):
        return "observed"
    if state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return "unavailable"
    return "invalid_value"


def switch_says_off(state: State | None, resumed_at: float) -> bool:
    """Whether the switch that powers an equipment reports it off, by a reading made since supervision resumed."""
    return (state is not None and power_switch_quality(state) == "observed" and state.state == STATE_OFF
            and state.last_reported.timestamp() >= resumed_at)


class SettingPreview:
    """Evaluate a record that is not saved, on the evidence at hand. Mixed into the runtime class."""

    _evidence: tuple[list[Any], set[UUID], dict[UUID, float]]
    # What the sources said when the pause in progress began.
    _held: DecidedPass | None
    agent_watch: AgentWatch
    global_maintenance: bool
    hass: HomeAssistant
    health: dict[UUID, Health]
    incidents: dict[UUID, Any]
    maintenance: dict[UUID, Any]
    observer_id: UUID | None
    paused_since: float | None
    resumed_at: float
    source_states: SourceStates
    supervision: dict[str, int]
    switched_off: dict[UUID, float]
    topology: Topology

    if TYPE_CHECKING:
        # Defined by the runtime class this is mixed into.
        def attached_trackers(self, node: Node) -> tuple[str, ...]: ...
        def read_reachability(self, node: Node, entities: Any, same_tree: bool, now: float) -> tuple[Observation | None, dict[str, Any]]: ...

    def preview_setting(self, topology: Topology, node_id: UUID) -> dict[str, Any]:
        """Say what saving ``topology`` would do to one equipment, compared with what is published.

        ``topology`` is the tree as it would be once the record is saved. The answer is empty
        when saving changes nothing worth telling. Else it names the state the equipment
        holds (``before``) and the one it would take (``after``, null when the record leaves
        the tree) with the engine's ``reason`` for it, the age of its last check-in when it
        would read as sleeping (``checkin_age``, in seconds), why it would be without news
        (``silent``, the cause the overview names, with ``silent_age`` in seconds for a source
        that stopped reporting), what becomes of an incident it causes (``incident``:
        ``closes`` or ``opens``; none while supervision is paused, when no incident opens or
        ends), and, when the presence source just chosen publishes on change only, ``push``
        (``local`` or ``cloud``) with the domain of its ``integration``.
        """
        previous, held = self.topology.nodes.get(node_id), self.health.get(node_id)
        if previous is None or held is None:
            return {}
        node = topology.nodes.get(node_id)
        if node is None:
            # Ignored from now on: the record leaves the tree, and the incident it caused with it.
            # Without an incident there is nothing to tell that the tracking window does not say.
            # While supervision is paused incidents are not reconciled: the incident waits for the resume.
            closes = node_id in self.incidents and self.paused_since is None
            return {"before": held.own.value, "after": None, "incident": "closes"} if closes else {}
        result: dict[str, Any] = {}
        if node.state_entity and node.state_entity != previous.state_entity and (push := self._push_class(node)):
            result["push"], result["integration"] = push
        if not presence_changes(previous, node):
            return result
        now = dt_util.utcnow().timestamp()
        states, diagnostic = self._evaluated(topology, node, held, now)
        after, incident = states[node_id], None
        if self.paused_since is None:
            _active, changes = reconcile(topology, states, self.incidents, now,
                                         frozenset({node_id}) if after.own != held.own else frozenset())
            known = {item.incident_id for item in self.incidents.values()}
            mine = [item for item in changes if item.cause == node_id]
            incident = ("closes" if any(item.resolution for item in mine)
                        else "opens" if any(item.incident_id not in known for item in mine) else None)
        if after.own == held.own and incident is None:
            return result
        result.update(before=held.own.value, after=after.own.value)
        if after.own != held.own:
            result["reason"] = after.reason
            if after.own == Status.SLEEPING and after.last_checkin:
                result["checkin_age"] = max(0, int(now - after.last_checkin))
            if after.own == Status.UNKNOWN:
                # Why nothing is known, as the overview says it of an equipment without news.
                found = silence(diagnostic)
                result["silent"] = found["cause"]
                if "since" in found:
                    result["silent_age"] = max(0, int(now - found["since"]))
        if incident:
            result["incident"] = incident
        return result

    def preview_tracking(self, topology: Topology, node_ids: Collection[UUID]) -> dict[str, list[str]]:
        """Say which incidents a tracking applied to several equipment would close or open.

        ``topology`` is the tree once the tracking is applied. A tracking changes whether an
        absence counts, not how a presence is read: the evidence of the last refresh is
        evaluated as it is. The answer lists the equipment whose incident would end
        (``closes``) and those for which one would open (``opens``); it is empty while
        supervision is paused.
        """
        result: dict[str, list[str]] = {"closes": [], "opens": []}
        if self.paused_since is not None:
            return result
        # An ignored record leaves the tree, and the incident it caused with it.
        result["closes"] = [str(key) for key in node_ids if key not in topology.nodes and key in self.incidents]
        changed = {key for key in node_ids if key in topology.nodes and key in self.topology.nodes and key in self.health
                   and presence_changes(self.topology.nodes[key], topology.nodes[key])}
        if not changed:
            return result
        observations, powered_off, checkins = self._evidence
        now = dt_util.utcnow().timestamp()
        states = evaluate(
            topology, observations, now=now,
            previous={**self.health, **{key: replace(self.health[key], pending_since=None, failure_key=()) for key in changed}},
            checkins=checkins, maintenance=self.maintenance.keys(), powered_off=powered_off,
            global_maintenance=self.global_maintenance, grace_period=self.supervision[FAILURE_GRACE], settled=changed,
        )
        _active, changes = reconcile(topology, states, self.incidents, now,
                                     frozenset(key for key in changed if states[key].own != self.health[key].own))
        known = {item.incident_id for item in self.incidents.values()}
        for item in changes:
            if item.cause not in changed:
                continue
            if item.resolution:
                result["closes"].append(str(item.cause))
            elif item.incident_id not in known:
                result["opens"].append(str(item.cause))
        return result

    def _evaluated(self, topology: Topology, node: Node, held: Health, now: float) -> tuple[Mapping[UUID, Health], Mapping[str, Any]]:
        """The states a refresh would give once the record is saved, and what the equipment's presence source says.

        This equipment's presence is read anew, and the last evidence of the others is kept: a
        refresh read it seconds ago. During a pause that evidence is as old as the pause, and
        saving reads every source again: so does this, since a switch can answer through its children.
        """
        observations, powered_off, checkins = self._evidence
        observer_root = topology.roots.get(self.observer_id) if self.observer_id else None
        entities = er.async_get(self.hass)

        def presence(item: Node) -> tuple[Observation | None, dict[str, Any], Observation | None, list[dict[str, Any]]]:
            """What is said now of the presence of one equipment: by its source, then by its trackers."""
            return (*self.read_reachability(item, entities, observer_root == topology.roots[item.node_id], now),
                    *read_trackers(item, self.source_states, entities, now, self.attached_trackers(item), self.agent_watch.presence(item)))

        observation, diagnostic, tracker, trackers = presence(node)
        if not node.state_entity and (silent := tracker_silence(trackers, self.source_states.started_at)):
            # Known through its trackers alone, the equipment is without news because they are.
            diagnostic = silent
        if self._held is not None:
            observations = [item for other in topology.nodes.values() if other is not node for item in presence(other)[::2]]
        read = [item for item in observations if item is not None and item.node_id != node.node_id]
        read += [item for item in (tracker, observation) if item is not None]
        # A declared power off holds until host reachability observed after it; a switch may also say off.
        since = self.switched_off.get(node.node_id)
        answered = bool(observation and observation.reachable and not observation.service
                        and since is not None and observation.observed_at > since)
        off = (since is not None and not answered) or bool(
            node.power_switch and switch_says_off(self.source_states.get(node.power_switch), self.resumed_at))
        checkin = diagnostic.get("last_checkin") or 0
        return evaluate(
            topology, read, now=now,
            # The new reading is judged on its own evidence, not on a failure window of the old one.
            previous={**self.health, node.node_id: replace(held, pending_since=None, failure_key=())},
            checkins={**{key: value for key, value in checkins.items() if key != node.node_id},
                      **({node.node_id: checkin} if checkin > self.resumed_at else {})},
            maintenance=self.maintenance.keys(),
            powered_off=(powered_off - {node.node_id}) | ({node.node_id} if off else set()),
            global_maintenance=self.global_maintenance, grace_period=self.supervision[FAILURE_GRACE],
            settled={node.node_id},
        ), diagnostic

    def _push_class(self, node: Node) -> tuple[str, str] | None:
        """``local`` or ``cloud``, and the integration, when the presence entity of the record publishes on change only."""
        entry = er.async_get(self.hass).async_get(node.state_entity) if node.state_entity else None
        if entry is None:
            return None
        provider = node.state_source or CONNECTIVITY_PROVIDERS.get(entry.platform, Source.CONNECTIVITY_ENTITY)
        kind = push_class(self.source_states, entry.platform) if provider == Source.CONNECTIVITY_ENTITY else None
        return (kind, entry.platform) if kind else None
