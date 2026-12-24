"""Check branch and LAN aggregation with a synthetic graph."""

import unittest
from dataclasses import replace
from uuid import UUID

from custom_components.ha_network_center.model.health import Health
from custom_components.ha_network_center.model.incidents import reconcile
from custom_components.ha_network_center.model.models import Node, Status
from custom_components.ha_network_center.model.summary import summarize
from custom_components.ha_network_center.model.topology import Topology

ROOT, BRANCH, LEAF, OTHER, ORPHAN = (UUID(int=i) for i in range(1, 6))


def health(status, *, cause=None, reason="reachable"):
    return Health(own=status, effective=status, confidence="confirmed", cause=cause, reason=reason)


class SummaryTests(unittest.TestCase):
    def setUp(self):
        self.nodes = (
            Node(ROOT, "Root", is_root=True),
            Node(BRANCH, "Switch", parent_id=ROOT),
            Node(LEAF, "Client", parent_id=BRANCH),
            Node(OTHER, "Unrelated", is_root=True),
            Node(ORPHAN, "Unplaced", importance="ignored"),
        )
        self.states = {node.node_id: health(Status.ONLINE) for node in self.nodes}

    def evaluate(self):
        topology = Topology(self.nodes)
        active, _ = reconcile(topology, self.states, {}, 1)
        return summarize(topology, self.states, active)

    def test_normal_leaf_fault_stays_local_but_critical_fault_propagates(self):
        self.states[LEAF] = health(Status.OFFLINE)
        lan, branches = self.evaluate()
        self.assertEqual(lan.status, "ok")
        self.assertEqual(lan.incident_count, 1)
        self.assertEqual(branches[BRANCH].status, "degraded")
        self.assertEqual(branches[BRANCH].primary_cause_id, LEAF)
        self.nodes = tuple(replace(node, importance="critical") if node.node_id == LEAF else node
                           for node in self.nodes)
        lan, branches = self.evaluate()
        self.assertEqual(lan.status, "degraded")
        self.assertEqual(branches[ROOT].status, "degraded")

    def test_down_requires_linked_failure_and_no_success_in_subtree(self):
        self.states[BRANCH] = health(Status.OFFLINE)
        self.states[LEAF] = health(Status.UNREACHABLE, cause=BRANCH)
        lan, branches = self.evaluate()
        self.assertEqual(branches[BRANCH].status, "down")
        self.assertEqual(branches[BRANCH].incident_count, 1)
        self.assertEqual(lan.status, "down")
        self.states[LEAF] = health(Status.ONLINE)
        lan, branches = self.evaluate()
        self.assertEqual(branches[BRANCH].status, "degraded")
        self.assertEqual(lan.status, "degraded")

    def test_coverage_counts_do_not_confuse_ignored_sleeping_or_unknown(self):
        self.states[LEAF] = Health()
        self.states[OTHER] = health(Status.SLEEPING)
        lan, branches = self.evaluate()
        self.assertEqual(lan.status, "degraded")
        self.assertEqual(branches[BRANCH].counts["known"], 1)
        self.assertEqual(lan.counts["known"], 2)
        self.assertEqual(lan.counts["supervised"], 3)
        self.assertEqual(lan.counts["total"], 5)
        self.assertEqual(lan.counts["sleeping"], 1)
        self.assertEqual(lan.counts["observe_only"], 1)
        # The former names said something else than what they counted: they are gone.
        self.assertNotIn("observed", lan.counts)
        self.assertNotIn("ignored", lan.counts)
        self.assertEqual(lan.counts["unknown"], 1)

    def test_maintenance_does_not_hide_another_root_failure(self):
        self.states[ROOT] = health(Status.MAINTENANCE)
        for node_id in (BRANCH, LEAF):
            self.states[node_id] = replace(self.states[node_id], maintenance_inherited=True)
        self.states[OTHER] = health(Status.OFFLINE)
        lan, branches = self.evaluate()
        self.assertEqual(branches[ROOT].status, "maintenance")
        self.assertEqual(lan.status, "degraded")
        self.assertEqual(lan.counts["maintenance"], 3)
        self.states[OTHER] = health(Status.POWERED_OFF)
        lan, _ = self.evaluate()
        self.assertEqual(lan.status, "maintenance")
        self.assertEqual(lan.counts["supervised"], 0)

    def test_absent_evidence_and_unplaced_critical_failure(self):
        self.states = {node.node_id: Health() for node in self.nodes}
        lan, _ = self.evaluate()
        self.assertEqual(lan.status, "unknown")
        self.nodes = tuple(replace(node, importance="critical") if node.node_id == ORPHAN else node
                           for node in self.nodes)
        self.states[ORPHAN] = health(Status.OFFLINE)
        lan, _ = self.evaluate()
        self.assertEqual(lan.status, "degraded")
        self.assertEqual(lan.primary_cause_id, ORPHAN)
