"""Repairs for missing and conflicting sources: grace period, targets and clean-up."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import UUID

from custom_components.ha_network_center.inventory import source_repairs
from custom_components.ha_network_center.model.models import Node
from custom_components.ha_network_center.inventory.source_repairs import SourceRepairs
from custom_components.ha_network_center.model.topology import Topology
from custom_components.ha_network_center.sources.withdrawn import Withdrawal, Withdrawn

PRINTER = UUID(int=1)
CAMERA = UUID(int=2)
NOTHING_OUT = Withdrawn()


def repairs(states=None, entities=None, devices=None):
    """A repairs helper on synthetic registries: unknown entities and devices are absent."""
    hass = MagicMock()
    hass.states.get.side_effect = (states or {}).get
    registry = MagicMock()
    registry.async_get.side_effect = (entities or {}).get
    device_registry = MagicMock()
    device_registry.async_get.side_effect = (devices or {}).get
    patches = [patch.object(source_repairs.er, "async_get", return_value=registry),
               patch.object(source_repairs.dr, "async_get", return_value=device_registry),
               patch.object(source_repairs, "source_candidates", return_value={"state_entity": []})]
    for item in patches:
        item.start()
    return SourceRepairs(hass, "synthetic-entry"), patches


class MissingSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.create = patch.object(source_repairs.ir, "async_create_issue").start()
        self.delete = patch.object(source_repairs.ir, "async_delete_issue").start()
        patch.object(source_repairs.ir, "async_get").start()
        self.addCleanup(patch.stopall)

    def test_a_missing_entity_is_reported_after_the_grace_period_only(self):
        target, _ = repairs()
        topology = Topology([Node(PRINTER, "Printer", state_entity="binary_sensor.synthetic_printer")])
        with self.assertNoLogs(source_repairs._LOGGER, "WARNING"):
            target.refresh(topology, {}, 100, NOTHING_OUT)
        self.create.assert_not_called()
        with self.assertLogs(source_repairs._LOGGER, "WARNING") as logs:
            target.refresh(topology, {}, 100 + source_repairs.SOURCE_GRACE_SECONDS, NOTHING_OUT)
        self.create.assert_called_once()
        self.assertEqual(self.create.call_args.kwargs["translation_placeholders"]["count"], "1")
        self.assertNotIn("synthetic_printer", "".join(logs.output))
        nodes, wan = target.targets(target.issue_id, topology, {})
        self.assertEqual([node.node_id for node in nodes], [PRINTER])
        self.assertFalse(wan)

    def test_a_missing_device_targets_the_equipment_linked_to_it(self):
        target, _ = repairs(devices={"present": SimpleNamespace(id="present", identifiers=set(), connections=set(), disabled_by=None)})
        topology = Topology([Node(PRINTER, "Printer", device_id="gone"), Node(CAMERA, "Camera", device_id="present")])
        for now in (100, 100 + source_repairs.SOURCE_GRACE_SECONDS):
            target.refresh(topology, {}, now, NOTHING_OUT)
        self.assertEqual([node.node_id for node in target.targets(target.issue_id, topology, {})[0]], [PRINTER])

    def test_a_tracker_its_integration_took_out_is_no_missing_source(self):
        target, _ = repairs()
        tracker, client = "device_tracker.synthetic_phone", {"tracker_router_id": CAMERA, "device_id": "phone"}
        topology = Topology([Node(PRINTER, "Phone", router_tracker=tracker, **client), Node(CAMERA, "Router", node_type="router", is_root=True)])
        taken_out = Withdrawn({tracker: Withdrawal("router-entry", "demo", "id", "02:00:00:00:00:01")}, frozenset({"phone"}))
        for now in (100, 100 + source_repairs.SOURCE_GRACE_SECONDS):
            target.refresh(topology, {}, now, taken_out)
        self.create.assert_not_called()
        # Its integration was removed since: both are missing for good.
        for now in (200, 200 + source_repairs.SOURCE_GRACE_SECONDS):
            target.refresh(topology, {}, now, NOTHING_OUT)
        self.assertEqual(self.create.call_args.kwargs["translation_placeholders"]["count"], "2")

    def test_a_source_that_comes_back_resolves_the_repair(self):
        target, _ = repairs()
        topology = Topology([Node(PRINTER, "Printer", state_entity="binary_sensor.synthetic_printer")])
        target.refresh(topology, {}, 100, NOTHING_OUT)
        target.refresh(topology, {}, 200, NOTHING_OUT)
        target.hass.states.get.side_effect = lambda entity_id: SimpleNamespace(state="on")
        target.refresh(topology, {}, 300, NOTHING_OUT)
        self.delete.assert_called_with(target.hass, source_repairs.DOMAIN, target.issue_id)
        self.assertEqual(target.reported, frozenset())

    def test_a_missing_wan_source_targets_the_wan_settings(self):
        target, _ = repairs()
        topology = Topology([])
        settings = {"wan_connectivity_entity": "binary_sensor.synthetic_wan"}
        target.refresh(topology, settings, 100, NOTHING_OUT)
        target.refresh(topology, settings, 200, NOTHING_OUT)
        self.assertEqual(target.targets(target.issue_id, topology, settings), ([], True))

    def test_an_unknown_issue_has_no_target(self):
        target, _ = repairs()
        self.assertEqual(target.targets("other", Topology([]), {}), ([], False))


class AssociationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.create = patch.object(source_repairs.ir, "async_create_issue").start()
        patch.object(source_repairs.ir, "async_delete_issue").start()
        patch.object(source_repairs.ir, "async_get").start()
        self.addCleanup(patch.stopall)

    def test_two_equipment_sharing_one_probe_are_reported(self):
        target, _ = repairs(states={"binary_sensor.synthetic_ping": SimpleNamespace(state="on")})
        topology = Topology([Node(PRINTER, "Printer", state_entity="binary_sensor.synthetic_ping"),
                             Node(CAMERA, "Camera", state_entity="binary_sensor.synthetic_ping")])
        with self.assertLogs(source_repairs._LOGGER, "WARNING"):
            target.refresh(topology, {}, 100, NOTHING_OUT)
        placeholders = self.create.call_args.kwargs["translation_placeholders"]
        self.assertEqual(placeholders["shared_sources"], "1")
        nodes, wan = target.targets(target.association_issue_id, topology, {})
        self.assertEqual({node.node_id for node in nodes}, {PRINTER, CAMERA})
        self.assertFalse(wan)

    def test_clear_forgets_every_report(self):
        target, _ = repairs()
        target.reported = frozenset({("entity", "binary_sensor.synthetic_printer")})
        target.reported_associations = (frozenset(), frozenset({"binary_sensor.synthetic_ping"}), frozenset())
        target.clear()
        self.assertEqual(target.reported, frozenset())
        self.assertIsNone(target.reported_associations)
        self.assertIsNone(target.associations_checked_at)


if __name__ == "__main__":
    unittest.main()
