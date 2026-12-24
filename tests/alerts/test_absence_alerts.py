"""Equipment notification rules use qualified host evidence and independent delays."""
from dataclasses import replace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import MagicMock, patch
from uuid import UUID

from custom_components.ha_network_center.alerts.absence_alerts import checkpoint, due_alerts, restore_episodes
from custom_components.ha_network_center.model.health import evaluate
from custom_components.ha_network_center.model.models import Node, Observation, Source, Status
from custom_components.ha_network_center.model.topology import Topology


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

    def test_a_return_is_told_after_a_failure_upstream_hid_the_absence(self):
        self.tick(0, False)
        self.assertEqual(self.tick(300, False), [self.nas])
        hidden = {key: replace(state, effective=Status.UNREACHABLE) for key, state in self.states.items()}
        self.assertEqual(due_alerts(self.episodes, self.graph, hidden, 400), [])
        self.assertEqual(set(self.episodes), {self.nas.node_id}, "only what was told waits for its return")
        self.assertEqual(due_alerts(self.episodes, self.graph, hidden, 90000), [])
        recovered = []
        self.states = evaluate(self.graph, [Observation("nas", "ping", self.nas.node_id, Source.PING_ENTITY, 90010, 90020, True)], now=90010, previous=self.states)
        due_alerts(self.episodes, self.graph, self.states, 90010, recovered)
        self.assertEqual(recovered, [(self.nas, 0)])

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

class ScopedDeliveryTests(IsolatedAsyncioTestCase):
    async def test_an_unanswered_recipient_is_given_up_after_the_delay(self):
        import asyncio
        from custom_components.ha_network_center.alerts import notifications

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

    def test_router_rule_reaches_a_wired_device_through_its_switch(self):
        from custom_components.ha_network_center.runtime.coordinator import Runtime
        router = Node(UUID(int=1), "Router", node_type="router", is_root=True)
        switch = Node(UUID(int=2), "Switch", parent_id=router.node_id, node_type="switch")
        client = Node(UUID(int=3), "NAS", parent_id=switch.node_id)
        runtime = Runtime(MagicMock(), Topology([router, switch, client]), "test", None)
        scope = "network:" + str(router.node_id)
        runtime.alert_rules = {scope: {"minutes": 10, "target":"notify.test"}}
        with patch("custom_components.ha_network_center.runtime.node_rows.organization", return_value={}):
            nodes = runtime._alert_nodes()
        self.assertEqual(nodes[client.node_id].absence_alert_minutes, 10)
        self.assertIsNone(client.absence_notify_target)
        self.assertEqual(runtime.scope_name(scope), "Router")
