"""A burst of identical attachment changes from one router is the router's event: a start, then an end."""

from __future__ import annotations

from collections import defaultdict
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch
from uuid import UUID

from custom_components.ha_network_center.runtime.attachment_changes import AttachmentTracker
from custom_components.ha_network_center.runtime.coordinator import Runtime
from custom_components.ha_network_center.model.refresh_readings import RefreshReadings
from custom_components.ha_network_center.model.models import Node
from custom_components.ha_network_center.model.thresholds import ATTACHMENT_STABLE_MINUTES, BURST_MIN_CLIENTS, DEFAULTS
from custom_components.ha_network_center.model.topology import Topology

BURST_MIN = DEFAULTS[BURST_MIN_CLIENTS]
STABLE_SECONDS = DEFAULTS[ATTACHMENT_STABLE_MINUTES] * 60

ROUTER = Node(UUID(int=1), "Synthetic router", node_type="router", is_root=True)
UPSTAIRS = Node(UUID(int=2), "Upstairs", node_type="access_point", parent_id=ROUTER.node_id, link="wired")
CLIENTS = [Node(UUID(int=10 + index), f"Client {index}", link="wifi", router_tracker=f"device_tracker.client_{index}", tracker_router_id=UUID(int=1))
           for index in range(BURST_MIN + 1)]
LONE = Node(UUID(int=30), "Lone client", link="wifi", router_tracker="device_tracker.lone", tracker_router_id=UUID(int=1))


def runtime():
    fake = SimpleNamespace(topology=Topology((ROUTER, UPSTAIRS, *CLIENTS, LONE)), paused_since=None, hass=MagicMock(),
                           entry_id="entry", attachments=AttachmentTracker(), maintenance_store=MagicMock(),
                           source_states={}, _attachments_topology=None)
    fake.save_kept = lambda delay: fake.maintenance_store.async_delay_save(dict, delay)
    return fake


def readings(where):
    """Every client on the access point ``where`` names, on the synthetic router's network."""
    return RefreshReadings(network_routers={node.node_id: str(ROUTER.node_id) for node in (*CLIENTS, LONE)},
                           estimated_wifi={}, wifi=defaultdict(dict), sources=None,
                           observed_wifi={node.node_id: str(where[node].node_id) for node in (*CLIENTS, LONE)})


class AttachmentBurstTests(TestCase):
    def test_a_cable_report_set_aside_starts_no_change_of_medium(self):
        # The clients of an access point outside the mesh, "wired" for their router since ever: a listener
        # that starts to hear them sets that report aside, and none of them moved.
        coordinator = runtime()
        with patch("custom_components.ha_network_center.runtime.wifi_refresh.record_change") as record:
            for now, medium in ((0, {"reported_medium": "wired"}), (100, {"reported_medium": "wifi", "bridged_wired": True}),
                                (200 + STABLE_SECONDS, {"reported_medium": "wifi", "bridged_wired": True}),
                                (300 + STABLE_SECONDS, {"reported_medium": "wired"}), (400 + 2 * STABLE_SECONDS, {"reported_medium": "wired"})):
                current = readings({node: UPSTAIRS for node in (*CLIENTS, LONE)})
                current.wifi = defaultdict(lambda medium=medium: dict(medium))
                Runtime._track_attachments(coordinator, current, now)
            record.assert_not_called()
            for now in (500 + 2 * STABLE_SECONDS, 600 + 3 * STABLE_SECONDS):
                current = readings({node: UPSTAIRS for node in (*CLIENTS, LONE)})
                current.wifi = defaultdict(lambda: {"reported_medium": "wifi"})
                Runtime._track_attachments(coordinator, current, now)
            self.assertEqual(record.call_args.args[2], "clients_reassigned", "a router that says Wi-Fi itself is a change")

    def test_a_router_naming_itself_for_many_clients_at_once_is_one_event(self):
        coordinator = runtime()
        upstairs = {node: UPSTAIRS for node in (*CLIENTS, LONE)}
        on_router = {**{node: ROUTER for node in CLIENTS}, LONE: UPSTAIRS}
        with patch("custom_components.ha_network_center.runtime.wifi_refresh.record_change") as record:
            Runtime._track_attachments(coordinator, readings(upstairs), 0)
            Runtime._track_attachments(coordinator, readings(on_router), 100)
            Runtime._track_attachments(coordinator, readings(on_router), 100 + STABLE_SECONDS)
            self.assertEqual(record.call_count, 1)
            kind = record.call_args.args[2]
            details = record.call_args.kwargs
            self.assertEqual((kind, details["key"], details["name"], details["count"], details["after"], details["field"]),
                             ("clients_reassigned", str(ROUTER.node_id), ROUTER.name, len(CLIENTS), ROUTER.name, "access_point"))
            self.assertEqual(details["sources"], [], "the router is the subject: its clients' trackers are not listed")
            burst = details["facts"]["burst"]
            self.assertEqual(coordinator.attachments.journal()[0]["remaining"], len(CLIENTS))
            coordinator.maintenance_store.async_delay_save.assert_called()
            # The router names the real access point again: no client moved, no client is told.
            for now in (2_000, 2_000 + STABLE_SECONDS):
                Runtime._track_attachments(coordinator, readings(upstairs), now)
            self.assertEqual(record.call_count, 1)
            # Nobody has been reported on the router for a while: the event ends, once, with its duration.
            Runtime._track_attachments(coordinator, readings(upstairs), 2_000 + 2 * STABLE_SECONDS)
            self.assertEqual(record.call_count, 2)
            kind, details = record.call_args.args[2], record.call_args.kwargs
            self.assertEqual((kind, details["key"], details["count"], details["after"], details["occurred_at"]),
                             ("clients_reassigned_ended", str(ROUTER.node_id), len(CLIENTS), ROUTER.name, 2_000 + STABLE_SECONDS))
            self.assertEqual(details["facts"], {"burst": burst, "started": 100, "returned": len(CLIENTS), "moved": 0})
            Runtime._track_attachments(coordinator, readings(upstairs), 2_000 + 3 * STABLE_SECONDS)
            self.assertEqual(record.call_count, 2)
            # A single client that really moves is still told on its own.
            moved = {**upstairs, LONE: ROUTER}
            for now in (9_000, 9_000 + STABLE_SECONDS):
                Runtime._track_attachments(coordinator, readings(moved), now)
            self.assertEqual(record.call_args.args[2], "ap_named_changed")
            self.assertEqual((record.call_args.kwargs["before"], record.call_args.kwargs["after"]), (UPSTAIRS.name, ROUTER.name))

    def test_what_a_listener_corrects_changes_nothing_of_what_the_router_says(self):
        """The Journal tells the sources: the event of the router lasts as long as the router says so, and no band nobody reported is told."""
        def corrected(where, set_aside):
            current = readings(where)
            for node in (*CLIENTS, LONE):
                current.wifi_bands[node.node_id] = (2.4, "tracker")
            for node in set_aside:
                current.named_wifi[node.node_id] = current.observed_wifi.pop(node.node_id)
                current.named_bands[node.node_id] = current.wifi_bands[node.node_id]
                current.estimated_wifi[node.node_id] = str(UPSTAIRS.node_id)
                current.wifi_bands[node.node_id] = (5.0, "listener")
            return current
        upstairs = {node: UPSTAIRS for node in (*CLIENTS, LONE)}
        on_router = {**{node: ROUTER for node in CLIENTS}, LONE: UPSTAIRS}
        told = []
        for set_aside in ((), CLIENTS):
            coordinator = runtime()
            with patch("custom_components.ha_network_center.runtime.wifi_refresh.record_change") as record:
                Runtime._track_attachments(coordinator, corrected(upstairs, ()), 0)
                Runtime._track_attachments(coordinator, corrected(on_router, ()), 100)
                for step in range(1, 5):
                    Runtime._track_attachments(coordinator, corrected(on_router, set_aside), 100 + step * STABLE_SECONDS)
                self.assertEqual(coordinator.attachments.journal()[0]["remaining"], len(CLIENTS), "still in progress")
                for step in range(5, 9):
                    Runtime._track_attachments(coordinator, corrected(upstairs, ()), 100 + step * STABLE_SECONDS)
            told.append([(call.args[2], call.kwargs["count"], call.kwargs["field"], call.kwargs.get("occurred_at")) for call in record.call_args_list])
        self.assertEqual(told[0], told[1])
        self.assertEqual([kind for kind, *_ in told[1]], ["clients_reassigned", "clients_reassigned_ended"])

    def test_a_client_out_of_a_burst_on_another_access_point_names_the_one_it_was_on(self):
        coordinator = runtime()
        upstairs = {node: UPSTAIRS for node in (*CLIENTS, LONE)}
        on_router = {**{node: ROUTER for node in CLIENTS}, LONE: UPSTAIRS}
        cellar = Node(UUID(int=3), "Cellar", node_type="access_point", parent_id=ROUTER.node_id, link="wired")
        coordinator.topology = Topology((ROUTER, UPSTAIRS, cellar, *CLIENTS, LONE))
        with patch("custom_components.ha_network_center.runtime.wifi_refresh.record_change") as record:
            for now, where in ((0, upstairs), (100, on_router), (100 + STABLE_SECONDS, on_router),
                               (2_000, {**on_router, CLIENTS[0]: cellar}), (2_000 + STABLE_SECONDS, {**on_router, CLIENTS[0]: cellar})):
                Runtime._track_attachments(coordinator, readings(where), now)
            self.assertEqual(record.call_args.args[2], "ap_named_changed")
            self.assertEqual((record.call_args.kwargs["before"], record.call_args.kwargs["after"]), (UPSTAIRS.name, cellar.name))
            self.assertEqual(coordinator.attachments.journal()[0]["remaining"], len(CLIENTS) - 1)

    def test_a_paused_supervision_tells_nothing(self):
        coordinator = runtime()
        coordinator.paused_since = 1.0
        with patch("custom_components.ha_network_center.runtime.wifi_refresh.record_change") as record:
            Runtime._track_attachments(coordinator, readings({node: UPSTAIRS for node in (*CLIENTS, LONE)}), 0)
        record.assert_not_called()

    def test_a_removed_client_is_forgotten_once_for_each_topology(self):
        """The held values are sorted when the topology changes, not at every refresh."""
        coordinator = runtime()
        upstairs = {node: UPSTAIRS for node in (*CLIENTS, LONE)}
        with patch("custom_components.ha_network_center.runtime.wifi_refresh.record_change"):
            Runtime._track_attachments(coordinator, readings(upstairs), 0)
            self.assertIn((LONE.node_id, "access_point"), coordinator.attachments.held)
            with patch.object(coordinator.attachments, "forget", wraps=coordinator.attachments.forget) as forget:
                Runtime._track_attachments(coordinator, readings(upstairs), 5)
                forget.assert_not_called()
                coordinator.topology = Topology((ROUTER, UPSTAIRS, *CLIENTS))
                Runtime._track_attachments(coordinator, readings(upstairs), 10)
                forget.assert_called_once()
        self.assertNotIn((LONE.node_id, "access_point"), coordinator.attachments.held)
