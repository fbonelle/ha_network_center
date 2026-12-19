"""A burst of identical attachment changes from one router is told once, as the router's event."""

from __future__ import annotations

from collections import defaultdict
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch
from uuid import UUID

from custom_components.ha_network_center.attachment_changes import BURST_MIN, STABLE_SECONDS, AttachmentTracker
from custom_components.ha_network_center.coordinator import RefreshReadings, Runtime
from custom_components.ha_network_center.models import Node
from custom_components.ha_network_center.topology import Topology

ROUTER = Node(UUID(int=1), "Synthetic router", node_type="router", is_root=True)
UPSTAIRS = Node(UUID(int=2), "Upstairs", node_type="access_point", parent_id=ROUTER.node_id, link="wired")
CLIENTS = [Node(UUID(int=10 + index), f"Client {index}", link="wifi", router_tracker=f"device_tracker.client_{index}", tracker_router_id=UUID(int=1))
           for index in range(BURST_MIN + 1)]
LONE = Node(UUID(int=30), "Lone client", link="wifi", router_tracker="device_tracker.lone", tracker_router_id=UUID(int=1))


def runtime():
    return SimpleNamespace(topology=Topology((ROUTER, UPSTAIRS, *CLIENTS, LONE)), paused_since=None, hass=MagicMock(),
                           entry_id="entry", attachments=AttachmentTracker(), maintenance_store=MagicMock(),
                           maintenance_payload=dict)


def readings(where):
    """Every client on the access point ``where`` names, on the synthetic router's network."""
    return RefreshReadings(network_routers={node.node_id: str(ROUTER.node_id) for node in (*CLIENTS, LONE)},
                           estimated_wifi={}, wifi=defaultdict(dict), sources=None,
                           observed_wifi={node.node_id: str(where[node].node_id) for node in (*CLIENTS, LONE)})


class AttachmentBurstTests(TestCase):
    def test_a_router_naming_itself_for_many_clients_at_once_is_one_event(self):
        coordinator = runtime()
        upstairs = {node: UPSTAIRS for node in (*CLIENTS, LONE)}
        on_router = {**{node: ROUTER for node in CLIENTS}, LONE: UPSTAIRS}
        with patch("custom_components.ha_network_center.coordinator.record_change") as record:
            Runtime._track_attachments(coordinator, readings(upstairs), 0)
            Runtime._track_attachments(coordinator, readings(on_router), 100)
            Runtime._track_attachments(coordinator, readings(on_router), 100 + STABLE_SECONDS)
            self.assertEqual(record.call_count, 1)
            kind = record.call_args.args[2]
            details = record.call_args.kwargs
            self.assertEqual((kind, details["key"], details["name"], details["count"], details["after"], details["field"]),
                             ("clients_reassigned", str(ROUTER.node_id), ROUTER.name, len(CLIENTS), ROUTER.name, "access_point"))
            self.assertEqual(details["sources"], [], "the router is the subject: its clients' trackers are not listed")
            coordinator.maintenance_store.async_delay_save.assert_called()
            # The router names the real access point again: no client moved, nothing is told.
            for now in (2_000, 2_000 + STABLE_SECONDS):
                Runtime._track_attachments(coordinator, readings(upstairs), now)
            self.assertEqual(record.call_count, 1)
            # A single client that really moves is still told on its own.
            moved = {**upstairs, LONE: ROUTER}
            for now in (4_000, 4_000 + STABLE_SECONDS):
                Runtime._track_attachments(coordinator, readings(moved), now)
            self.assertEqual(record.call_args.args[2], "ap_named_changed")
            self.assertEqual((record.call_args.kwargs["before"], record.call_args.kwargs["after"]), (UPSTAIRS.name, ROUTER.name))

    def test_a_paused_supervision_tells_nothing(self):
        coordinator = runtime()
        coordinator.paused_since = 1.0
        with patch("custom_components.ha_network_center.coordinator.record_change") as record:
            Runtime._track_attachments(coordinator, readings({node: UPSTAIRS for node in (*CLIENTS, LONE)}), 0)
        record.assert_not_called()
