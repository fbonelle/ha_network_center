"""Changes of address on the backbone: what counts, the alert, the review list and its commands."""
import unittest
from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from custom_components.ha_network_center import addresses
from custom_components.ha_network_center.address_alerts import (
    REVIEW_SECONDS, dependents, is_backbone, pending_reviews, silenced,
)
from custom_components.ha_network_center.addresses import AddressMonitor
from custom_components.ha_network_center.const import BACKBONE_IP_ALERT, BACKBONE_IP_ALERT_TARGET
from custom_components.ha_network_center.network_inventory import NETWORK
from custom_components.ha_network_center.topology import Topology


def published(mock, field):
    """The last value the runtime was asked to publish for one snapshot field (``publish_fields``)."""
    return [call.kwargs[field] for call in mock.call_args_list if field in call.kwargs][-1]

SWITCH, PRINTER, CAMERA, HUB = (str(UUID(int=number)) for number in (1, 2, 3, 4))


def records():
    return {
        SWITCH: {"node_id": SWITCH, "name": "Office switch", "node_type": "switch", "ip": "192.168.1.3"},
        PRINTER: {"node_id": PRINTER, "name": "Printer", "parent_id": SWITCH, "ip": "192.168.1.20"},
        HUB: {"node_id": HUB, "name": "Media box", "parent_id": SWITCH},
        CAMERA: {"node_id": CAMERA, "name": "Camera", "parent_id": HUB},
    }


def row(key, ip, source="dhcp"):
    return {"key": key, "node": key, "policy": "supervise", "macs": [], "reports": [], "ips": [ip],
            "ip_rank": {ip: NETWORK}, "ip_sources": {ip: [source]}, "identity": [], "conflict": False}


class BackboneTests(TestCase):
    def test_a_backbone_equipment_is_a_network_role_or_any_parent(self):
        carried = dependents(records())
        self.assertEqual(carried, {SWITCH: 3, HUB: 1}, "every record below counts, at any depth")
        nodes = records()
        self.assertTrue(is_backbone(nodes[SWITCH], carried))
        self.assertTrue(is_backbone(nodes[HUB], carried), "a parent of other equipment is backbone whatever its role")
        self.assertFalse(is_backbone(nodes[PRINTER], carried))
        self.assertTrue(is_backbone({"node_id": CAMERA, "node_type": "access_point"}, {}))
        looped = {SWITCH: {"node_id": SWITCH, "parent_id": HUB}, HUB: {"node_id": HUB, "parent_id": SWITCH}}
        self.assertEqual(dependents(looped), {SWITCH: 1, HUB: 1}, "a stored loop is counted once and ends")

    def test_maintenance_and_a_paused_supervision_silence_the_alert(self):
        rows = [{"node_id": SWITCH}, {"node_id": PRINTER, "maintenance": True},
                {"node_id": HUB, "maintenance_inherited": True}, {"node_id": CAMERA, "effective_status": "maintenance"}]
        snapshot = {"nodes": rows}
        self.assertEqual([silenced(snapshot, key) for key in (SWITCH, PRINTER, HUB, CAMERA)], [False, True, True, True])
        self.assertTrue(silenced({"nodes": rows, "paused_since": 12.0}, SWITCH))
        self.assertFalse(silenced({}, SWITCH), "an equipment the snapshot does not hold yet is not silenced")

    def test_the_review_list_keeps_a_week_newest_first(self):
        states = {SWITCH: {"backbone_change": {"at": 1000.0, "before": "192.168.1.3", "after": "192.168.1.57"}},
                  HUB: {"backbone_change": {"at": 5000.0, "before": "192.168.1.8", "after": "192.168.1.9"}},
                  PRINTER: {"ip": "192.168.1.20"},
                  "removed": {"backbone_change": {"at": 5000.0, "before": "a", "after": "b"}}}
        found = pending_reviews(states, records(), 6000.0)
        self.assertEqual([item["node_id"] for item in found], [HUB, SWITCH])
        self.assertEqual(found[1], {"node_id": SWITCH, "at": 1000.0, "before": "192.168.1.3", "after": "192.168.1.57"})
        self.assertEqual([item["node_id"] for item in pending_reviews(states, records(), 1000.0 + REVIEW_SECONDS)], [HUB])


class ChangeTests(TestCase):
    def test_a_change_carries_its_flags_only_when_it_has_some(self):
        from custom_components.ha_network_center import event

        with patch.object(event, "async_dispatcher_send") as send:
            event.record_change(MagicMock(), "entry", "ip_changed", key=SWITCH, name="Office switch", sources=["dhcp"],
                                flags=["backbone"])
            event.record_change(MagicMock(), "entry", "ip_changed", key=PRINTER, name="Printer", sources=["dhcp"])
        marked, plain = (call.args[3] for call in send.call_args_list)
        self.assertEqual(marked["flags"], ["backbone"])
        self.assertNotIn("flags", plain)


class MonitorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.entry = Obj(entry_id="test", options={}, data={"nodes": list(records().values())})
        self.hass = MagicMock()
        self.hass.async_add_executor_job = AsyncMock(return_value=[])
        self.hass.config.components = {"network"}
        self.hass.config_entries.async_update_entry.side_effect = lambda entry, data: setattr(entry, "data", data)
        self.runtime = MagicMock()
        self.runtime.inventory_monitor.removed, self.runtime.inventory_monitor.follow_removed = [], AsyncMock()
        self.runtime.import_lock = addresses.Lock()
        self.runtime.radio_fills = []
        self.runtime.alert_address_change.return_value = True
        self.entry.runtime_data = self.runtime
        self.entry.async_create_background_task = lambda hass, coroutine, name: coroutine.close()
        self.enterContext(patch("homeassistant.components.network.async_get_adapters", AsyncMock(return_value=[])))
        self.store = AsyncMock()
        self.store.async_load.return_value = None
        self.store.async_delay_save = MagicMock()
        self.rows = []
        self.now = 1_000_000.0
        self.enterContext(patch.object(addresses, "address_store", return_value=self.store))
        self.enterContext(patch.object(addresses, "preview"))
        self.enterContext(patch.object(addresses, "presentation", side_effect=lambda *a, **k: {"rows": self.rows}))
        self.enterContext(patch.object(addresses, "journal_committed", AsyncMock()))
        self.enterContext(patch.object(addresses, "vendors", AsyncMock(return_value=[])))
        self.enterContext(patch.object(addresses.dr, "async_get", return_value=Obj(async_get=lambda key: None)))
        self.enterContext(patch.object(addresses.dt_util, "utcnow", side_effect=lambda: Obj(
            timestamp=lambda: self.now, isoformat=lambda: "2026-12-12T08:00:00+00:00")))
        self.record = self.enterContext(patch.object(addresses, "record_change"))
        self.enterContext(patch("custom_components.ha_network_center.coordinator.parse_nodes"))

    def findings(self):
        return published(self.runtime.publish_fields, "address_findings")["backbone_changes"]

    async def test_a_backbone_change_is_marked_alerted_and_kept_to_review(self):
        monitor = AddressMonitor(self.hass, self.entry)
        self.rows[:] = [row(SWITCH, "192.168.1.57"), row(PRINTER, "192.168.1.21"), row(HUB, "192.168.1.30")]
        await monitor.run()
        told = {call.kwargs["node"]: call.kwargs for call in self.record.call_args_list}
        self.assertEqual(set(told), {SWITCH, PRINTER}, "a first address is a starting point, on the backbone too")
        self.assertEqual(told[SWITCH]["flags"], ["backbone", "alerted"])
        self.assertNotIn("flags", told[PRINTER], "an end device changes address without a mark")
        self.runtime.alert_address_change.assert_called_once_with(SWITCH, "Office switch", "192.168.1.3", "192.168.1.57", 3, False)
        self.assertEqual(self.findings(), [{"node_id": SWITCH, "at": self.now, "before": "192.168.1.3", "after": "192.168.1.57"}])

        self.assertEqual(await monitor.acknowledge_changes([SWITCH, PRINTER]), 1)
        self.assertEqual(self.findings(), [], "an acknowledged change leaves the review list")
        self.assertNotIn("backbone_change", self.store.async_save.call_args.args[0]["nodes"][SWITCH])
        self.assertEqual(await monitor.acknowledge_changes([SWITCH]), 0)

    async def test_a_dynamic_address_inside_the_dhcp_range_asks_for_a_reservation(self):
        router = {"node_id": CAMERA, "name": "Router", "node_type": "router", "ip": "192.168.1.1", "lan_subnets": "192.168.1.0/24",
                  "dhcp_range": ["192.168.1.100", "192.168.1.199"]}
        self.entry.data = {"nodes": [*(node for node in self.entry.data["nodes"] if node["node_id"] != CAMERA), router]}
        monitor = AddressMonitor(self.hass, self.entry)
        self.rows[:] = [row(SWITCH, "192.168.1.150")]
        await monitor.run()
        self.runtime.alert_address_change.assert_called_once_with(SWITCH, "Office switch", "192.168.1.3", "192.168.1.150", 2, True)
        # An address declared fixed is not asked for a reservation: its change is a finding of the address plan.
        self.runtime.alert_address_change.reset_mock()
        self.entry.data = {"nodes": [{**node, "ip_assignment": "reserved"} if node["node_id"] == SWITCH else node
                                     for node in self.entry.data["nodes"]]}
        self.rows[:] = [row(SWITCH, "192.168.1.151")]
        self.now += 600
        await monitor.run()
        self.assertFalse(self.runtime.alert_address_change.call_args.args[5])

    async def test_an_alert_that_is_off_leaves_the_mark_and_a_week_ends_the_review(self):
        self.runtime.alert_address_change.return_value = False
        monitor = AddressMonitor(self.hass, self.entry)
        self.rows[:] = [row(SWITCH, "192.168.1.57")]
        await monitor.run()
        self.assertEqual(self.record.call_args.kwargs["flags"], ["backbone"])
        self.assertEqual(len(self.findings()), 1)
        self.now += REVIEW_SECONDS
        await monitor.run()
        self.assertEqual(self.findings(), [])
        self.assertNotIn("backbone_change", monitor.nodes[SWITCH])


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    def runtime(self):
        from custom_components.ha_network_center.coordinator import Runtime

        with patch("custom_components.ha_network_center.storage.Store"):
            runtime = Runtime(MagicMock(), Topology([]), "synthetic-entry", None)
        runtime.hass.services.async_call = AsyncMock()
        runtime.hass.async_create_task = MagicMock(side_effect=lambda job, *args: job.close())
        runtime.absence_store = AsyncMock()
        return runtime

    async def test_the_alert_is_off_by_default_and_follows_its_options(self):
        runtime = self.runtime()
        self.assertEqual(runtime.address_alert, {"enabled": False, "target": None})
        self.assertFalse(runtime.alert_address_change(SWITCH, "Office switch", "192.168.1.3", "192.168.1.57", 3))
        self.assertFalse(runtime.pending_absences)
        runtime.apply_supervision_options({BACKBONE_IP_ALERT: True, BACKBONE_IP_ALERT_TARGET: "notify.synthetic"}, refresh=False)
        self.assertEqual(runtime.address_alert, {"enabled": True, "target": "notify.synthetic"})
        runtime.apply_supervision_options({BACKBONE_IP_ALERT: "yes", BACKBONE_IP_ALERT_TARGET: 3}, refresh=False)
        self.assertEqual(runtime.address_alert, {"enabled": False, "target": None}, "a malformed option reads as off")

    async def test_one_notification_per_change_through_the_queue_and_none_under_maintenance(self):
        runtime = self.runtime()
        runtime.apply_supervision_options({BACKBONE_IP_ALERT: True, BACKBONE_IP_ALERT_TARGET: "notify.synthetic"}, refresh=False)
        runtime.snapshot = {"nodes": [{"node_id": SWITCH, "maintenance": True}, {"node_id": HUB}]}
        self.assertFalse(runtime.alert_address_change(SWITCH, "Office switch", "192.168.1.3", "192.168.1.57", 3))
        with self.assertLogs("custom_components.ha_network_center.coordinator", "INFO") as logs:
            self.assertTrue(runtime.alert_address_change(HUB, "Media box", "192.168.1.8", "192.168.1.9", 1))
        self.assertNotIn("192.168", "".join(logs.output))
        self.assertNotIn("Media box", "".join(logs.output))
        intent = next(iter(runtime.pending_absences.values()))
        self.assertEqual((intent["purpose"], intent["target"]), ("address", "notify.synthetic"))
        with patch("custom_components.ha_network_center.alert_delivery.persistent_notification.async_create") as persist, \
                patch("custom_components.ha_network_center.alert_delivery.send_message", AsyncMock(return_value=True)) as send:
            await runtime.flush_absences()
            send.assert_awaited_once_with(runtime.hass, "notify.synthetic",
                "Media box · IP address changed · 192.168.1.8 → 192.168.1.9 · Equipment that depends on it: 1", "address")
            persist.assert_not_called()
            # Without a recipient the alert is a persistent notification, and a leaf says nothing of dependents.
            runtime.apply_supervision_options({BACKBONE_IP_ALERT: True}, refresh=False)
            self.assertTrue(runtime.alert_address_change(HUB, "Media box", "192.168.1.9", "192.168.1.10", 0))
            await runtime.flush_absences()
            persist.assert_called_once_with(runtime.hass, "192.168.1.9 → 192.168.1.10", title="Media box · IP address changed",
                                            notification_id=f"ha_network_center_address_synthetic-entry_{HUB}")
            # A dynamic address inside the declared DHCP range can move again: the alert says how to keep it.
            self.assertTrue(runtime.alert_address_change(HUB, "Media box", "192.168.1.10", "192.168.1.120", 0, True))
            await runtime.flush_absences()
            self.assertEqual(persist.call_args.args[1], "192.168.1.10 → 192.168.1.120 · " + runtime.address_alert_text["reserve"])
            self.assertIn("reserve", runtime.address_alert_text["reserve"].lower())
        self.assertFalse(runtime.pending_absences)

    async def test_a_notification_that_waited_goes_to_the_recipient_in_place_when_it_is_sent(self):
        runtime = self.runtime()
        runtime.apply_supervision_options({BACKBONE_IP_ALERT: True, BACKBONE_IP_ALERT_TARGET: "notify.before",
                                           "alert_rules": {"area:cellar": {"minutes": 5, "target": "notify.rule_before"}}}, refresh=False)
        runtime.snapshot = {"nodes": [{"node_id": HUB}]}
        self.assertTrue(runtime.alert_address_change(HUB, "Media box", "192.168.1.8", "192.168.1.9", 0))
        runtime._deliver_group("area:cellar", "synthetic-id", "Cellar", "connected")
        legacy = {"kind": "group", "target": "notify.legacy", "notification_id": "legacy", "purpose": "group", "title": "t",
                  "message": "m", "at": "2026-12-12T08:00:00+00:00", "phase": "ready"}
        runtime.pending_absences["legacy"] = legacy
        runtime.pending_absences["damaged"] = {**legacy, "origin": ["x"], "notification_id": "damaged"}
        # The recipients change while the notifications wait.
        runtime.apply_supervision_options({BACKBONE_IP_ALERT: True, BACKBONE_IP_ALERT_TARGET: "notify.after",
                                           "alert_rules": {"area:cellar": {"minutes": 5, "target": "notify.rule_after"}}}, refresh=False)
        with patch("custom_components.ha_network_center.alert_delivery.persistent_notification.async_create"), \
                patch("custom_components.ha_network_center.alert_delivery.send_message", AsyncMock(return_value=True)) as send:
            await runtime.flush_absences()
        self.assertEqual([call.args[1] for call in send.await_args_list],
                         ["notify.after", "notify.rule_after", "notify.legacy", "notify.legacy"],
                         "a notification queued before its origin was kept, or with a damaged one, keeps its recipient")
        self.assertFalse(runtime.pending_absences)


class CommandTests(unittest.IsolatedAsyncioTestCase):
    def setup(self, options=None):
        from homeassistant.config_entries import ConfigEntryState

        monitor = Obj(acknowledge_changes=AsyncMock(return_value=1))
        self.entry = Obj(state=ConfigEntryState.LOADED, runtime_data=Obj(address_monitor=monitor), entry_id="entry",
                         options=options or {}, data={"nodes": []})
        self.hass = MagicMock()
        self.hass.config_entries.async_entries.return_value = [self.entry]
        self.hass.config_entries.async_update_entry.side_effect = lambda entry, options: setattr(entry, "options", options)
        self.hass.states.get.side_effect = lambda entity_id: object() if entity_id == "notify.synthetic" else None
        target = MagicMock()
        target.user.is_admin = True
        return target

    async def test_the_setting_is_saved_one_part_at_a_time(self):
        from custom_components.ha_network_center import equipment_commands as commands

        target = self.setup({"address_sweep": True})
        commands.set_address_alert.__wrapped__(self.hass, target, {"id": 1, "enabled": True})
        self.assertEqual(self.entry.options, {"address_sweep": True, BACKBONE_IP_ALERT: True})
        commands.set_address_alert.__wrapped__(self.hass, target, {"id": 2, "target": "notify.synthetic"})
        self.assertEqual(self.entry.options[BACKBONE_IP_ALERT_TARGET], "notify.synthetic")
        self.assertTrue(self.entry.options[BACKBONE_IP_ALERT], "choosing a recipient leaves the switch as it is")
        commands.set_address_alert.__wrapped__(self.hass, target, {"id": 3, "target": "notify.absent"})
        target.send_error.assert_called_once_with(3, "unknown_recipient", "Unknown notification recipient")
        self.assertEqual(self.entry.options[BACKBONE_IP_ALERT_TARGET], "notify.synthetic")
        writes = self.hass.config_entries.async_update_entry.call_count
        commands.set_address_alert.__wrapped__(self.hass, target, {"id": 4, "enabled": True})
        self.assertEqual(self.hass.config_entries.async_update_entry.call_count, writes, "an unchanged setting writes nothing")
        commands.set_address_alert.__wrapped__(self.hass, target, {"id": 5, "target": None})
        self.assertNotIn(BACKBONE_IP_ALERT_TARGET, self.entry.options)

    async def test_an_acknowledgement_reaches_the_address_monitor(self):
        from custom_components.ha_network_center import equipment_commands as commands

        target = self.setup()
        await commands.acknowledge_address_changes.__wrapped__.__wrapped__(self.hass, target, {"id": 1, "node_ids": [SWITCH]})
        self.entry.runtime_data.address_monitor.acknowledge_changes.assert_awaited_once_with([SWITCH])
        target.send_result.assert_called_once_with(1, {"acknowledged": 1})
