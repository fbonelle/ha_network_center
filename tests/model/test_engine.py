"""Synthetic topology and correlated faults."""

from dataclasses import replace
from ipaddress import IPv4Address
import unittest
from uuid import UUID

from custom_components.ha_network_center.model.health import Health, evaluate
from custom_components.ha_network_center.model.incidents import reconcile
from custom_components.ha_network_center.model.models import Node, Observation, Source, Status
from custom_components.ha_network_center.model.summary import summarize
from custom_components.ha_network_center.model.topology import Topology
from custom_components.ha_network_center.model.document import MAX_NODES

ROOT, OBSERVER, SWITCH, CLIENT, PEER = (UUID(int=n) for n in range(1, 6))


def observation(node, reachable, *, provider="ping", observer=OBSERVER, service=False):
    return Observation(str(node), provider, node, Source.PING_ENTITY, 0, 500, reachable,
                       observer, service=service)


class EngineTests(unittest.TestCase):
    def test_wifi_subnets_are_only_an_unambiguous_display_hint(self):
        gateway = Node(ROOT, "Gateway", node_type="router", is_root=True,
                       wifi_subnets="192.0.2.0/24 198.51.100.0/24")
        access_point = Node(SWITCH, "AP", node_type="access_point", parent_id=ROOT,
                            wifi_subnets="203.0.113.0/24")
        client = Node(CLIENT, "Wi-Fi client", link="wifi", ip=IPv4Address("192.0.2.2"))
        wired = Node(PEER, "Wired host", link="wired", ip=client.ip)
        topology = Topology((gateway, access_point, client, wired))
        self.assertEqual(dict(topology.estimated_wifi_parents), {CLIENT: ROOT})
        routed = replace(gateway, wifi_subnets="", lan_subnets="192.0.2.0/24")
        network = Topology((routed, access_point, client))
        self.assertEqual(dict(network.network_routers), {CLIENT: ROOT})
        self.assertFalse(network.estimated_wifi_parents)
        self.assertEqual(network.path(ROOT, CLIENT), ())
        precise = Topology((routed, replace(access_point, wifi_subnets="192.0.2.0/24"), client))
        self.assertEqual(dict(precise.estimated_wifi_parents), {CLIENT: SWITCH})
        self.assertEqual(topology.path(ROOT, CLIENT), ())
        self.assertIsNone(topology.nodes[CLIENT].parent_id)
        ambiguous = replace(access_point, wifi_subnets="192.0.2.0/25")
        self.assertEqual(dict(Topology((gateway, ambiguous, client)).estimated_wifi_parents), {})
        self.assertEqual(dict(Topology((gateway, access_point, replace(client, parent_id=SWITCH))).estimated_wifi_parents), {})
        moved = replace(client, ip=IPv4Address("203.0.113.2"))
        self.assertEqual(dict(Topology((gateway, access_point, moved)).estimated_wifi_parents), {CLIENT: SWITCH})
        with self.assertRaises(ValueError):
            Topology((replace(gateway, wifi_subnets="192.0.2.5/24"),))
        with self.assertRaises(ValueError):
            Topology((replace(wired, wifi_subnets="192.0.2.0/24"),))

    def setUp(self):
        self.topology = Topology((
            Node(ROOT, "Root", is_root=True),
            Node(OBSERVER, "Observer", parent_id=ROOT),
            Node(SWITCH, "Switch", node_type="switch", parent_id=ROOT),
            Node(CLIENT, "Client", parent_id=SWITCH),
            Node(PEER, "Peer", parent_id=ROOT),
        ))

    def test_optional_wifi_absence_keeps_lan_operational(self):
        topology = Topology((Node(ROOT, "Gateway", is_root=True), Node(CLIENT, "Optional Wi-Fi host", link="wifi",
                                                                  sleepy=True, state_source=Source.PING_ENTITY)))
        for reachable, expected in ((True, Status.ONLINE), (False, Status.SLEEPING), (True, Status.ONLINE)):
            states = evaluate(topology, [
                observation(ROOT, True, observer=ROOT), observation(CLIENT, reachable, observer=ROOT),
            ], now=1)
            self.assertEqual(states[CLIENT].own, expected)
            self.assertEqual(summarize(topology, states, {})[0].status, "ok")

    def test_sleepy_checkin_deadline_and_recovery(self):
        topology = Topology((Node(CLIENT, "Periodic sensor", sleepy=True,
                                  expected_checkin_interval=60, checkin_tolerance=10),))
        sleeping = evaluate(topology, [], now=79, checkins={CLIENT: 10})
        self.assertEqual(sleeping[CLIENT].own, Status.SLEEPING)
        overdue = evaluate(topology, [], now=80, previous=sleeping)
        self.assertEqual(overdue[CLIENT].reason, "checkin_overdue")
        recovered = evaluate(topology, [observation(CLIENT, True)], now=81,
                             checkins={CLIENT: 81}, previous=overdue)
        self.assertEqual(recovered[CLIENT].own, Status.ONLINE)
        self.assertEqual(recovered[CLIENT].last_checkin, 81)

    def test_an_intermittent_equipment_that_answers_now_has_checked_in_now(self):
        """The check-in is the newest proof that the equipment was there, never an older one.

        An integration that publishes on change writes "on" once: the state it keeps is
        hours old while the device stays connected, and its reading is a proof of now.
        """
        topology = Topology((Node(CLIENT, "Synthetic display", sleepy=True,
                                  expected_checkin_interval=60, checkin_tolerance=10),))

        def proof(at):
            return Observation(str(CLIENT), "status", CLIENT, Source.CONNECTIVITY_ENTITY, at, at + 500, True)

        # The source dates its state two hours ago; the proof at hand is of this moment.
        answering = evaluate(topology, [proof(7_300)], now=7_300, checkins={CLIENT: 100})
        self.assertEqual((answering[CLIENT].own, answering[CLIENT].reason), (Status.ONLINE, "reachable"))
        self.assertEqual(answering[CLIENT].last_checkin, 7_300)
        # Once it no longer answers, it sleeps from that last proof, then misses its check-in.
        asleep = evaluate(topology, [], now=7_369, checkins={CLIENT: 100}, previous=answering)
        self.assertEqual((asleep[CLIENT].own, asleep[CLIENT].last_checkin), (Status.SLEEPING, 7_300),
                         "an older date from the source never takes the check-in back")
        overdue = evaluate(topology, [], now=7_370, checkins={CLIENT: 100}, previous=asleep)
        self.assertEqual(overdue[CLIENT].reason, "checkin_overdue")
        # An answer the grace of a new failure only keeps is no proof of now.
        failing = Observation(str(CLIENT), "status", CLIENT, Source.CONNECTIVITY_ENTITY, 7_310, 7_810, False)
        kept = evaluate(topology, [failing], now=7_310, previous=answering, grace_period=120)
        self.assertEqual((kept[CLIENT].own, kept[CLIENT].last_checkin), (Status.ONLINE, 7_300))

    def test_a_strict_equipment_checks_in_with_the_imposed_source_alone(self):
        """An answer the decision does not read is no check-in: a strict equipment that misses its own stays overdue."""
        selected = "binary_sensor.synthetic_selected"
        strict = Node(CLIENT, "Synthetic display", sleepy=True, expected_checkin_interval=60,
                      state_entity=selected, strict=True)
        imposed = Observation("imposed", "status", CLIENT, Source.CONNECTIVITY_ENTITY, 0, 500, True, entity_id=selected)
        ping = Observation("ping", "ping", CLIENT, Source.PING_ENTITY, 100, 600, True)
        overdue = evaluate(Topology((strict,)), [imposed], now=100)
        self.assertEqual((overdue[CLIENT].own, overdue[CLIENT].reason), (Status.OFFLINE, "checkin_overdue"))
        ignored = evaluate(Topology((strict,)), [imposed, ping], now=100)
        self.assertEqual((ignored[CLIENT].own, ignored[CLIENT].reason, ignored[CLIENT].last_checkin),
                         (Status.OFFLINE, "checkin_overdue", 0), "a ping it was told to ignore checked it in")
        # The imposed source itself still checks it in, and without strictness the ping counts.
        fresh = replace(imposed, observed_at=100, expires_at=600)
        self.assertEqual(evaluate(Topology((strict,)), [fresh, ping], now=100)[CLIENT].last_checkin, 100)
        loose = evaluate(Topology((replace(strict, strict=False),)), [imposed, ping], now=100)
        self.assertEqual((loose[CLIENT].own, loose[CLIENT].last_checkin), (Status.ONLINE, 100))

    def test_graph_validation(self):
        for nodes in (
            (Node(ROOT, "a", parent_id=CLIENT),),
            (Node(ROOT, "a"), Node(ROOT, "b")),
            (Node(ROOT, "a", parent_id=CLIENT), Node(CLIENT, "b", parent_id=ROOT)),
        ):
            with self.subTest(nodes=nodes), self.assertRaises(ValueError):
                Topology(nodes)
        self.assertEqual(self.topology.path(OBSERVER, CLIENT), (OBSERVER, ROOT, SWITCH, CLIENT))

    def test_grace_expires_without_new_observation_and_recovery_is_immediate(self):
        evidence = [observation(CLIENT, False)]
        initial = evaluate(self.topology, evidence, now=0)
        self.assertEqual(initial[CLIENT].own, Status.UNKNOWN)
        self.assertEqual(initial[CLIENT].pending_since, 0)
        offline = evaluate(self.topology, evidence, now=120, previous=initial)
        self.assertEqual(offline[CLIENT].own, Status.OFFLINE)
        recovered = evaluate(self.topology, [observation(CLIENT, True)], now=121, previous=offline)
        self.assertEqual(recovered[CLIENT].own, Status.ONLINE)
        self.assertIsNone(recovered[CLIENT].pending_since)

    def test_last_evidence_survives_expiry_and_ignores_failures(self):
        seen = evaluate(self.topology, [replace(observation(CLIENT, True), observed_at=40)], now=60)
        self.assertEqual(seen[CLIENT].last_evidence, 40)
        self.assertIsNone(seen[PEER].last_evidence)
        failing = evaluate(self.topology, [replace(observation(CLIENT, False), observed_at=90)], now=600,
                           previous=seen)
        self.assertEqual(failing[CLIENT].last_evidence, 40)
        expired = evaluate(self.topology, [], now=700, previous=failing)
        self.assertEqual(expired[CLIENT].last_evidence, 40)

    def test_outage_grouping_identity_and_unavailable_evidence(self):
        evidence = [observation(SWITCH, False), observation(CLIENT, False),
                    observation(PEER, False, provider="other")]
        states = evaluate(self.topology, evidence, now=0, grace_period=0)
        self.assertEqual(states[CLIENT].effective, Status.UNREACHABLE)
        active, opened = reconcile(self.topology, states, {}, 0)
        self.assertEqual(len(opened), 2)
        self.assertEqual(active[SWITCH].affected, {SWITCH, CLIENT})
        self.assertEqual(reconcile(self.topology, states, active, 1), (active, ()))
        unknown = evaluate(self.topology, evidence, now=2, unavailable_providers={"ping"})
        self.assertEqual(unknown[SWITCH].own, Status.UNKNOWN)
        resumed, changes = reconcile(self.topology, unknown, active, 2)
        self.assertEqual(resumed[SWITCH].incident_id, active[SWITCH].incident_id)
        self.assertEqual(changes, ())

    def test_service_failure_and_stale_observations(self):
        evidence = [observation(CLIENT, False, service=True), observation(CLIENT, True)]
        states = evaluate(self.topology, evidence, now=1)
        self.assertEqual(states[CLIENT].own, Status.ONLINE)
        self.assertEqual(states[SWITCH].source, Source.CHILDREN)
        self.assertEqual(evaluate(self.topology, evidence, now=500)[CLIENT].own, Status.UNKNOWN)

    def test_maintenance_suppresses_affected_incident(self):
        evidence = [observation(CLIENT, False), observation(PEER, False)]
        states = evaluate(self.topology, evidence, now=0, grace_period=0)
        active, _ = reconcile(self.topology, states, {}, 0)
        muted = evaluate(self.topology, evidence, now=1, maintenance={SWITCH}, grace_period=0)
        self.assertEqual(muted[CLIENT].own, Status.OFFLINE)
        remaining, changes = reconcile(self.topology, muted, active, 1)
        self.assertEqual(remaining, {PEER: active[PEER]})
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0].incident_id, active[CLIENT].incident_id)
        self.assertEqual(changes[0].resolution, "suppressed")

    def test_maintenance_exit_restarts_grace_only_for_released_scope(self):
        evidence = [observation(SWITCH, False), observation(CLIENT, False), observation(PEER, False)]
        initial = evaluate(self.topology, evidence, now=0)
        active = evaluate(self.topology, evidence, now=120, previous=initial)
        muted = evaluate(self.topology, evidence, now=130, previous=active, maintenance={SWITCH})
        released = evaluate(self.topology, evidence, now=140, previous=muted)
        for node in (SWITCH, CLIENT):
            self.assertEqual(released[node].reason, "pending")
            self.assertEqual(released[node].pending_since, 140)
        self.assertEqual(released[PEER].own, Status.OFFLINE)
        before_deadline = evaluate(self.topology, evidence, now=259, previous=released)
        confirmed = evaluate(self.topology, evidence, now=260, previous=before_deadline)
        self.assertEqual(before_deadline[CLIENT].own, Status.UNKNOWN)
        self.assertEqual(confirmed[CLIENT].effective, Status.UNREACHABLE)

    def test_a_known_failure_stands_through_a_new_grace(self):
        # An incident cause restored as offline after a restart, then failing again: it stays
        # offline while the grace confirms the new evidence, instead of reading as unknown.
        restored = {CLIENT: Health(own=Status.OFFLINE, effective=Status.OFFLINE, reason="restored")}
        pending = evaluate(self.topology, [observation(CLIENT, False)], now=10, previous=restored)
        self.assertEqual((pending[CLIENT].own, pending[CLIENT].reason), (Status.OFFLINE, "pending"))
        confirmed = evaluate(self.topology, [observation(CLIENT, False)], now=130, previous=pending)
        self.assertEqual((confirmed[CLIENT].own, confirmed[CLIENT].reason), (Status.OFFLINE, "no_response"))

    def test_positive_conflict_preserves_reachable_child(self):
        evidence = [observation(SWITCH, False), observation(CLIENT, True),
                    observation(CLIENT, False, provider="other")]
        states = evaluate(self.topology, evidence, now=0, grace_period=0)
        self.assertEqual(states[CLIENT].effective, Status.ONLINE)
        self.assertEqual(states[CLIENT].reason, "contradictory_observations")

    def test_strict_source_keeps_the_configured_result_when_other_sources_disagree(self):
        selected = "binary_sensor.synthetic_selected"
        target = replace(self.topology.nodes[CLIENT], state_entity=selected, strict=True)
        topology = Topology(target if node.node_id == CLIENT else node for node in self.topology.nodes.values())
        fallback = observation(CLIENT, True, provider="alternate")
        configured = replace(observation(CLIENT, False), entity_id=selected)
        self.assertEqual(evaluate(topology, [fallback], now=0)[CLIENT].own, Status.UNKNOWN)
        self.assertEqual(evaluate(topology, [configured, fallback], now=0, grace_period=0)[CLIENT].own,
                         Status.OFFLINE)

    def test_a_strict_equipment_with_an_imposed_source_ignores_every_other_source(self):
        """The kind of source is imposed, not the entity: what another kind of source says is not read, whatever it says."""
        target = replace(self.topology.nodes[CLIENT], state_source=Source.KUMA, strict=True)
        topology = Topology(target if node.node_id == CLIENT else node for node in self.topology.nodes.values())
        other = observation(CLIENT, True, provider="alternate")
        imposed = replace(observation(CLIENT, False, provider="kuma"), source=Source.KUMA)
        self.assertEqual(evaluate(topology, [other], now=0)[CLIENT].own, Status.UNKNOWN, "another source alone says nothing")
        states = evaluate(topology, [other, imposed], now=0, grace_period=0)
        self.assertEqual((states[CLIENT].own, states[CLIENT].reason), (Status.OFFLINE, evaluate(topology, [imposed], now=0, grace_period=0)[CLIENT].reason),
                         "the imposed source decides alone, without a contradiction")
        # Both an entity and a kind imposed: an observation has to be both.
        both = replace(target, state_entity="binary_sensor.synthetic_selected")
        topology = Topology(both if node.node_id == CLIENT else node for node in self.topology.nodes.values())
        self.assertEqual(evaluate(topology, [imposed], now=0, grace_period=0)[CLIENT].own, Status.UNKNOWN, "the right kind, another entity")
        named = replace(other, entity_id="binary_sensor.synthetic_selected")
        self.assertEqual(evaluate(topology, [named], now=0, grace_period=0)[CLIENT].own, Status.UNKNOWN, "the right entity, another kind")
        self.assertEqual(evaluate(topology, [replace(imposed, entity_id="binary_sensor.synthetic_selected")], now=0, grace_period=0)[CLIENT].own, Status.OFFLINE)
        # Without strictness another source is read: alone it decides, and its answer still counts against the imposed one.
        loose = replace(target, strict=False)
        topology = Topology(loose if node.node_id == CLIENT else node for node in self.topology.nodes.values())
        self.assertEqual(evaluate(topology, [other], now=0)[CLIENT].own, Status.ONLINE)
        states = evaluate(topology, [other, imposed], now=0, grace_period=0)
        self.assertEqual((states[CLIENT].own, states[CLIENT].reason), (Status.ONLINE, "contradictory_observations"))

    def test_late_upstream_failure_closes_the_duplicate_downstream_incident(self):
        client_failure = observation(CLIENT, False)
        initial = evaluate(self.topology, [client_failure], now=0, grace_period=0)
        active, _ = reconcile(self.topology, initial, {}, 0)
        upstream = evaluate(self.topology, [client_failure, observation(SWITCH, False)], now=1, grace_period=0)
        correlated, changes = reconcile(self.topology, upstream, active, 1)
        self.assertEqual(set(correlated), {SWITCH})
        self.assertEqual(correlated[SWITCH].affected, {SWITCH, CLIENT})
        resolved = next(item for item in changes if item.resolved_at is not None)
        self.assertEqual(resolved.incident_id, active[CLIENT].incident_id)
        self.assertEqual(resolved.resolution, "correlated_upstream")
        self.assertEqual(reconcile(self.topology, upstream, correlated, 2), (correlated, ()))

    def test_stale_upstream_evidence_retains_correlation_until_recovery(self):
        upstream = replace(observation(SWITCH, False), expires_at=20)
        client = observation(CLIENT, False)
        initial = evaluate(self.topology, [upstream, client], now=0, grace_period=0)
        active, _ = reconcile(self.topology, initial, {}, 0)
        stale = evaluate(self.topology, [upstream, client], now=21, previous=initial, grace_period=0)
        ongoing, _ = reconcile(self.topology, stale, active, 21)
        self.assertEqual(stale[SWITCH].own, Status.UNKNOWN)
        self.assertEqual(stale[CLIENT].cause, SWITCH)
        self.assertEqual(stale[CLIENT].confidence, "inferred")
        self.assertEqual(set(ongoing), {SWITCH})
        self.assertEqual(ongoing[SWITCH].incident_id, active[SWITCH].incident_id)

        recovered = evaluate(self.topology, [observation(SWITCH, True), client],
                             now=22, previous=stale, grace_period=0)
        remaining, changes = reconcile(self.topology, recovered, ongoing, 22)
        self.assertEqual(set(remaining), {CLIENT})
        self.assertEqual(recovered[CLIENT].effective, Status.OFFLINE)
        self.assertEqual(next(item for item in changes if item.cause == SWITCH).resolution, "reachable")

    def test_maintenance_near_observer_does_not_become_a_remote_outage_cause(self):
        topology = Topology((
            Node(ROOT, "Root", is_root=True),
            Node(SWITCH, "Switch", parent_id=ROOT),
            Node(OBSERVER, "Observer", parent_id=SWITCH),
            Node(CLIENT, "Client", parent_id=ROOT),
        ))
        evidence = [observation(OBSERVER, False), observation(CLIENT, False)]
        state = evaluate(topology, evidence, now=1, grace_period=0, maintenance={SWITCH})
        self.assertTrue(state[OBSERVER].maintenance_inherited)
        self.assertEqual(state[CLIENT].effective, Status.OFFLINE)
        self.assertIsNone(state[CLIENT].cause)

    def test_maximum_size_deep_topology_outage_and_recovery(self):
        ids = tuple(UUID(int=value) for value in range(1, MAX_NODES + 1))
        observer, blocker = ids[:2]
        topology = Topology(Node(node, f"Device {index}", parent_id=ids[index - 1] if index else None,
                                 is_root=index == 0) for index, node in enumerate(ids))
        failures = [observation(node, node == observer, observer=observer) for node in ids]
        health = evaluate(topology, failures, now=0, grace_period=0)
        active, _ = reconcile(topology, health, {}, 0)
        self.assertEqual(set(active), {blocker})
        self.assertEqual(len(active[blocker].affected), MAX_NODES - 1)
        self.assertEqual(health[ids[-1]].cause, blocker)
        lan, branches = summarize(topology, health, active)
        self.assertEqual(lan.counts["total"], MAX_NODES)
        self.assertEqual(branches[blocker].counts["unreachable"], MAX_NODES - 2)

        recovery = [observation(node, True, observer=observer) for node in ids]
        health = evaluate(topology, recovery, now=1, previous=health, grace_period=0)
        active, changes = reconcile(topology, health, active, 1)
        self.assertFalse(active)
        self.assertEqual(changes[0].resolution, "reachable")
        self.assertEqual(summarize(topology, health, active)[0].counts["online"], MAX_NODES)

    def test_repeated_outages_at_maximum_size(self):
        ids = [UUID(int=i + 1) for i in range(MAX_NODES)]
        topology = Topology(Node(node, f"Device {i}", is_root=i == 0,
                                 parent_id=ids[(i - 1) // 2] if i else None)
                            for i, node in enumerate(ids))
        health, active = {}, {}
        for cycle in range(120):
            now = cycle * 5
            available = cycle % 4 >= 2
            readings = [replace(observation(node, available, observer=ids[0]),
                                observed_at=now, expires_at=now + 15) for node in ids]
            health = evaluate(topology, readings, now=now, previous=health, grace_period=0)
            active, changes = reconcile(topology, health, active, now)
            self.assertEqual(len(health), MAX_NODES)
            self.assertEqual(bool(active), not available)
            if cycle % 2:
                self.assertFalse(changes)
            if not available:
                self.assertEqual(len(active[ids[0]].affected), MAX_NODES)


if __name__ == "__main__":
    unittest.main()
