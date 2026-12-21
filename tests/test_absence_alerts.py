"""Equipment notification rules use qualified host evidence and independent delays."""
from dataclasses import replace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from homeassistant.exceptions import HomeAssistantError

from custom_components.ha_network_center.absence_alerts import checkpoint, deliver_alert, due_alerts, restore_episodes
from custom_components.ha_network_center.health import evaluate
from custom_components.ha_network_center.models import Node, Observation, Source, Status
from custom_components.ha_network_center.topology import Topology


class AbsenceTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.nas = Node(UUID(int=1), "Server", absence_alert_minutes=5)
        self.mower = Node(UUID(int=2), "Mower", sleepy=True, absence_alert_minutes=1440)
        self.graph = Topology([self.nas, self.mower])
        self.episodes = {}
        self.states = {}

    def tick(self, now, reachable, **options):
        observations = [Observation(str(key), "ping", key, Source.PING_ENTITY, now, now+10,
                                    reachable) for key in self.graph.nodes] if reachable is not None else []
        self.states = evaluate(self.graph, observations, now=now, previous=self.states, **options)
        return due_alerts(self.episodes, self.graph, self.states, now)

    def test_short_and_long_rules_are_independent_and_rearm(self):
        self.assertEqual(self.tick(0, False), [])
        self.assertEqual(self.tick(299, False), [])
        self.assertEqual(self.tick(300, False), [self.nas])
        self.assertEqual(self.tick(86399, False), [])
        self.assertEqual(self.tick(86400, False), [self.mower])
        self.assertEqual(self.states[self.mower.node_id].effective, Status.SLEEPING)
        self.assertEqual(self.tick(86401, False), [])
        self.tick(86402, True)
        self.assertFalse(self.episodes)
        self.tick(86403, False)
        self.assertEqual(self.tick(86703, False), [self.nas])

    def test_unknown_maintenance_ignore_and_removal_cancel_rules(self):
        self.tick(0, False)
        self.assertEqual(self.tick(301, None), [])
        self.assertFalse(self.episodes)
        self.tick(305, False)
        self.assertEqual(self.tick(700, False, global_maintenance=True), [])
        self.assertFalse(self.episodes)
        self.tick(705, False)
        self.graph = Topology([replace(self.nas, importance="ignored")])
        self.assertEqual(self.tick(1006, False), [])
        self.assertFalse(self.episodes)

    def test_disabled_rules_weak_evidence_and_upstream_cause_never_notify(self):
        self.tick(0, False)
        lost = replace(self.states[self.nas.node_id], effective=Status.UNREACHABLE)
        weak = replace(self.states[self.mower.node_id], own=Status.SLEEPING, source=None)
        self.assertEqual(due_alerts(self.episodes, self.graph, {
            self.nas.node_id: lost, self.mower.node_id: weak}, 86410), [])
        self.assertFalse(self.episodes)
        self.graph = Topology([replace(self.nas, absence_alert_minutes=0)])
        self.assertEqual(self.tick(90000, False), [])
        self.assertFalse(self.episodes)

    def test_restart_freezes_observed_time_until_fresh_evidence(self):
        self.tick(10, False)
        self.tick(310, False)
        saved = checkpoint(self.episodes, 311)
        self.episodes = restore_episodes(saved, self.graph)
        self.tick(100000, None)
        self.assertTrue(all(ep.waiting for ep in self.episodes.values()))
        self.assertEqual(self.tick(100010, False), [])
        self.assertEqual(self.tick(100010 + 86400 - 302, False), [])
        self.assertEqual(self.tick(100010 + 86400 - 301, False), [self.mower])
        self.assertEqual(self.tick(200000, False), [])
        self.tick(200001, True)
        self.assertFalse(self.episodes)

    def test_corrupt_checkpoint_and_changed_configuration_are_skipped(self):
        self.assertFalse(restore_episodes([], self.graph))
        self.tick(10, False)
        data = checkpoint(self.episodes, 20)
        data[str(self.nas.node_id)]["elapsed"] = float("nan")
        data[str(self.mower.node_id)]["minutes"] = 5
        self.assertFalse(restore_episodes(data, self.graph))

    async def test_recipient_and_persistent_fallback(self):
        hass = MagicMock()
        hass.services.async_call = AsyncMock()
        recipient = replace(self.nas, absence_notify_target="notify.demo")
        with patch("custom_components.ha_network_center.absence_alerts.persistent_notification.async_create") as create:
            await deliver_alert(hass, "entry", recipient, "Absence alert")
            hass.services.async_call.assert_awaited_once()
            create.assert_not_called()
            hass.services.async_call.side_effect = HomeAssistantError()
            await deliver_alert(hass, "entry", recipient, "Absence alert")
            await deliver_alert(hass, "entry", self.nas, "Absence alert")
            self.assertEqual(create.call_count, 2)
            self.assertEqual(create.call_args.kwargs["notification_id"], f"ha_network_center_absence_entry_{self.nas.node_id}")


class ScopedDeliveryTests(IsolatedAsyncioTestCase):
    def group_runtime(self):
        """Build a runtime whose alert queue is saved to a mocked store."""
        from custom_components.ha_network_center.coordinator import Runtime
        with patch("custom_components.ha_network_center.storage.Store"):
            runtime = Runtime(MagicMock(), Topology([]), "synthetic-entry", None)
        runtime.hass.services.async_call = AsyncMock()
        runtime.hass.async_create_task = MagicMock(side_effect=lambda job, *args: job.close())
        runtime.absence_store = AsyncMock()
        runtime.alert_rules = {"area:hall": {"target": "notify.test"}, "label:cams": {}}
        return runtime

    async def test_native_target_and_fallback(self):
        runtime = self.group_runtime()
        with patch("custom_components.ha_network_center.alert_delivery.persistent_notification.async_create") as persist:
            runtime._deliver_group("area:hall", "id", "Area", "Connected")
            await runtime.flush_absences()
            runtime.hass.services.async_call.assert_awaited_once()
            self.assertEqual(runtime.hass.services.async_call.call_args.args[2], {"message": "Area · Connected"})
            persist.assert_not_called()
            runtime.hass.services.async_call.side_effect = HomeAssistantError()
            runtime._deliver_group("area:hall", "id", "Area", "Connected")
            await runtime.flush_absences()
            persist.assert_called_once_with(runtime.hass, "Connected", title="Area", notification_id="id")
            runtime._deliver_group("label:cams", "id2", "Cameras", "Summary")
            await runtime.flush_absences()
            self.assertEqual(persist.call_count, 2)
        self.assertFalse(runtime.pending_absences)

    async def test_queued_notification_survives_a_restart_and_recovers_locally(self):
        from custom_components.ha_network_center.stored_records import decode_queued_alert
        runtime = self.group_runtime()
        runtime._deliver_group("area:hall", "stable", "Area", "Connected")
        saved = runtime.absence_payload()["pending"]
        self.assertTrue(all(decode_queued_alert(intent, ()) == intent for intent in saved.values()))
        self.assertIsNone(decode_queued_alert({**next(iter(saved.values())), "target": 3}, ()))
        # The process stopped while the external recipient was being called: the restart posts it locally once.
        restarted = self.group_runtime()
        restarted.pending_absences = {token: {**intent, "phase": "sending"} for token, intent in saved.items()}
        with patch("custom_components.ha_network_center.alert_delivery.persistent_notification.async_create") as persist:
            await restarted.flush_absences()
        restarted.hass.services.async_call.assert_not_awaited()
        persist.assert_called_once_with(restarted.hass, "Connected", title="Area", notification_id="stable")

    async def test_unexpected_platform_failure_keeps_the_intent_and_logs_its_class_only(self):
        runtime = self.group_runtime()
        runtime.hass.services.async_call.side_effect = ValueError("notify.private_phone rejected")
        runtime._deliver_group("area:hall", "id", "Area", "Connected")
        with self.assertLogs("custom_components.ha_network_center.alert_delivery", "WARNING") as logs:
            await runtime.flush_absences()
        self.assertEqual(len(runtime.pending_absences), 1)
        self.assertIn("error=ValueError", logs.output[0])
        self.assertNotIn("private_phone", "".join(logs.output))

    async def test_unanswered_recipient_falls_back_after_the_delay(self):
        import asyncio
        from custom_components.ha_network_center import notifications

        async def never_answers(*_args, **_kwargs):
            await asyncio.Event().wait()

        hass = MagicMock()
        hass.data = {}
        hass.services.async_call = never_answers
        with patch.object(notifications, "NOTIFY_TIMEOUT_SECONDS", 0.01), patch.object(notifications, "delivery_store") as store, \
                self.assertLogs(notifications._LOGGER, "WARNING") as logs:
            self.assertFalse(await notifications.send_message(hass, "notify.test", "Message", "group"))
        self.assertIn("purpose=group", logs.output[0])
        # The outcome is kept as the last delivery, without recipient or message.
        self.assertEqual({key: value for key, value in hass.data[notifications.DELIVERY_KEY].items() if key != "at"},
                         {"purpose": "group", "outcome": "timeout"})
        store.return_value.async_delay_save.assert_called_once()
        recipient = replace(Node(UUID(int=1), "Server", absence_alert_minutes=5), absence_notify_target="notify.demo")
        hass.states.get.return_value = MagicMock(state="on")
        with patch.object(notifications, "NOTIFY_TIMEOUT_SECONDS", 0.01), self.assertLogs(notifications._LOGGER, "WARNING"), \
                patch("custom_components.ha_network_center.absence_alerts.persistent_notification.async_create") as create:
            await deliver_alert(hass, "entry", recipient, "Absence alert")
        create.assert_called_once()

    def test_router_rule_reaches_a_wired_device_through_its_switch(self):
        from custom_components.ha_network_center.coordinator import Runtime
        router = Node(UUID(int=1), "Router", node_type="router", is_root=True)
        switch = Node(UUID(int=2), "Switch", parent_id=router.node_id, node_type="switch")
        client = Node(UUID(int=3), "NAS", parent_id=switch.node_id)
        runtime = Runtime(MagicMock(), Topology([router, switch, client]), "test", None)
        scope = "network:" + str(router.node_id)
        runtime.alert_rules = {scope: {"minutes": 10, "target":"notify.test"}}
        with patch("custom_components.ha_network_center.node_rows.organization", return_value={}):
            nodes = runtime._alert_nodes()
        self.assertEqual(nodes[client.node_id].absence_alert_minutes, 10)
        self.assertIsNone(client.absence_notify_target)
        self.assertEqual(runtime.scope_name(scope), "Router")
