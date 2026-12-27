"""First sightings, independent outputs and restart-safe discovery."""
import asyncio
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import ANY, AsyncMock, MagicMock, call, patch

from custom_components.ha_network_center.runtime import inventory_monitor as monitor
from custom_components.ha_network_center.const import AUTO_DISCOVERY, DISCOVERY_EVENTS, DISCOVERY_NOTIFICATIONS
from custom_components.ha_network_center.runtime.inventory_monitor import InventoryMonitor


def _told(record: MagicMock) -> list:
    """The Journal records of the scans, without the line each manual scan writes about itself."""
    return [item for item in record.call_args_list if item.kwargs.get("kind") != "discovery_run"]


def row(key, mac, **values):
    return dict({"key": key, "name": key, "node": None, "device": key, "reports": [],
                 "macs": [mac], "policy": "review", "sources": ["registry"]}, **values)


class MonitorTests(IsolatedAsyncioTestCase):
    async def test_baseline_changes_restart_and_independent_delivery(self):
        hass = MagicMock()
        hass.async_add_executor_job = AsyncMock(return_value=[])
        entry = SimpleNamespace(entry_id="test", options={DISCOVERY_EVENTS: True, DISCOVERY_NOTIFICATIONS: True})
        store = AsyncMock()
        store.async_load.return_value = None
        rows = [row("owner", "first", node="owner", policy="supervise")]
        with patch.object(monitor, "history_store", return_value=store), patch.object(monitor, "preview"), \
                patch.object(monitor, "presentation", return_value={"rows": rows}), \
                patch.object(monitor, "async_get_translations", new=AsyncMock(return_value={})), \
                patch.object(monitor.persistent_notification, "async_create") as notify:
            target = InventoryMonitor(hass, entry)
            await target.restore()
            await target.scan()
            hass.bus.async_fire.assert_not_called()
            notify.assert_not_called()
            rows[0]["reports"].append(row("alias", "first"))
            rows.append(row("new", "second"))
            await asyncio.gather(target.scan(), target.scan())
            self.assertEqual([x.args[0] for x in hass.bus.async_fire.call_args_list],
                             ["ha_network_center_source_discovered", "ha_network_center_device_discovered"])
            notify.assert_called_once()
            store.async_load.return_value = store.async_save.call_args.args[0]
            target = InventoryMonitor(hass, entry)
            await target.restore()
            rows[1] = row("other-id", "second")
            await target.scan()
            self.assertEqual(hass.bus.async_fire.call_count, 2)
            self.assertEqual(notify.call_count, 1)
            entry.options[DISCOVERY_EVENTS] = False
            rows.append(row("third", "third"))
            await target.scan()
            self.assertEqual(hass.bus.async_fire.call_count, 2)
            self.assertEqual(notify.call_count, 2)
            entry.options.update({DISCOVERY_EVENTS: True, DISCOVERY_NOTIFICATIONS: False})
            rows.append(row("fourth", "fourth"))
            await target.scan()
            self.assertEqual(hass.bus.async_fire.call_count, 3)
            self.assertEqual(notify.call_count, 2)

    async def test_scans_that_change_nothing_are_written_within_the_hour_and_at_unload(self):
        hass = MagicMock()
        hass.async_add_executor_job = AsyncMock(return_value=[])
        entry = SimpleNamespace(entry_id="test", options={AUTO_DISCOVERY: True})
        store = AsyncMock()
        store.async_load.return_value = None
        store.async_delay_save = MagicMock()
        rows = [row("owner", "first", node="owner", policy="supervise")]
        with patch.object(monitor, "history_store", return_value=store), patch.object(monitor, "preview"), \
                patch.object(monitor, "presentation", return_value={"rows": rows}):
            target = InventoryMonitor(hass, entry)
            await target.restore()
            await target.scan(automatic=True)
            store.async_save.assert_awaited_once()
            await target.scan(automatic=True)
            await target.scan(automatic=True)
            store.async_save.assert_awaited_once()
            store.async_delay_save.assert_called_once()
            self.assertEqual(store.async_delay_save.call_args.args[0]()["last"], target.last,
                             "the grouped write carries the time of the latest scan")
            await target.scan(automatic=True)
            store.async_save.reset_mock()
            await target.close()
            store.async_save.assert_awaited_once()

    def test_an_identity_nothing_names_is_dated_then_forgotten_and_one_named_again_is_not(self):
        seen = {"key:a", "mac:a", "key:b", "mac:b", "key:c"}
        # A ledger of an earlier version holds no day: what this scan does not name counts from today.
        absent, forgotten = monitor.absences(seen, {"key:a", "mac:a"}, {}, 20_000, 365)
        self.assertEqual((absent, forgotten), ({"key:b": 20_000, "mac:b": 20_000, "key:c": 20_000}, set()))
        # The day it left is kept while it stays away; named again, it is no longer away.
        absent, forgotten = monitor.absences(seen, {"key:a", "mac:a", "key:c"}, absent, 20_100, 365)
        self.assertEqual((absent, forgotten), ({"key:b": 20_000, "mac:b": 20_000}, set()))
        # To the day: 364 days away it is kept, 365 days away it is forgotten.
        self.assertEqual(monitor.absences(seen, {"key:a"}, absent, 20_364, 365)[1], set())
        absent, forgotten = monitor.absences(seen, {"key:a"}, {**absent, "mac:a": 20_300, "key:c": 20_100}, 20_365, 365)
        self.assertEqual((absent, forgotten), ({"mac:a": 20_300, "key:c": 20_100}, {"key:b", "mac:b"}))
        # A day ahead of the clock, a day of an identity the ledger no longer holds and the time set by an administrator.
        self.assertEqual(monitor.absences({"key:b"}, (), {"key:b": 30_000, "key:gone": 1}, 20_000, 365), ({"key:b": 20_000}, set()))
        self.assertEqual(monitor.absences({"key:b"}, (), {"key:b": 19_970}, 20_000, 30), ({}, {"key:b"}))
        self.assertEqual(monitor.named([row("a", "m1", reports=[row("r", "m2")]), row("b", "m3", device=None)]),
                         {"key:a", "mac:m1", "key:r", "key:b", "mac:m3"})

    async def test_a_device_nothing_names_for_the_time_set_is_forgotten_and_discovered_again(self):
        """The ledger of the devices seen once is no longer kept for ever: a passing device leaves it, and comes back as a new one."""
        hass = MagicMock()
        hass.async_add_executor_job = AsyncMock(return_value=[])
        entry = SimpleNamespace(entry_id="test", options={DISCOVERY_EVENTS: True, AUTO_DISCOVERY: True}, runtime_data=None)
        store = AsyncMock()
        store.async_load.return_value = None
        store.async_delay_save = MagicMock()
        owner, passing = row("owner", "first", node="owner", policy="supervise"), row("passing", "second", ips=["192.168.1.9"])
        rows = [owner, passing]
        clock = SimpleNamespace(now=monitor.dt_util.utcnow())
        with patch.object(monitor, "history_store", return_value=store), patch.object(monitor, "preview"), \
                patch.object(monitor, "presentation", side_effect=lambda _snapshot: {"rows": rows}), \
                patch.object(monitor.dt_util, "utcnow", side_effect=lambda: clock.now), \
                patch.object(monitor, "record_change"):
            target = InventoryMonitor(hass, entry)
            await target.restore()
            await target.scan()
            self.assertEqual((target.seen, target.absent, target.addresses), ({"key:owner", "mac:first", "key:passing", "mac:second"}, {}, {"passing": "192.168.1.9"}))
            rows.remove(passing)
            await target.scan()
            day = int(clock.now.timestamp() // 86400)
            self.assertEqual(target.absent, {"key:passing": day, "mac:second": day})
            store.async_save.reset_mock()
            clock.now += monitor.timedelta(days=364)
            with self.assertNoLogs(monitor._LOGGER, "INFO"):
                await target.scan(automatic=True)
            self.assertIn("mac:second", target.seen)
            # A restart in between keeps the day it left, read field by field.
            written = target.current()
            self.assertEqual(written["absent"], {"key:passing": day, "mac:second": day})
            store.async_load.return_value = {**written, "absent": {**written["absent"], "key:owner": "yesterday", "mac:first": True, 5: 3, "key:x": -1}}
            target = InventoryMonitor(hass, entry)
            await target.restore()
            self.assertEqual(target.absent, {"key:passing": day, "mac:second": day})
            clock.now += monitor.timedelta(days=1)
            with self.assertLogs(monitor._LOGGER, "INFO") as logs:
                await target.scan(automatic=True)
            self.assertEqual((target.seen, target.absent, target.addresses), ({"key:owner", "mac:first"}, {}, {}))
            self.assertIn("Forgot identities no source has named for the time set: count=2, days=365", [record.getMessage() for record in logs.records])
            self.assertFalse(any(private in "".join(logs.output) for private in ("passing", "second", "192.168")))
            self.assertEqual(store.async_save.await_args.args[0]["seen"], ["key:owner", "mac:first"], "written at once: the ledger changed")
            hass.bus.async_fire.assert_not_called()
            # Seen again, it goes through the discovery like a device never seen.
            rows.append(passing)
            await target.scan(automatic=True)
            self.assertEqual([call.args[0] for call in hass.bus.async_fire.call_args_list], ["ha_network_center_device_discovered"])
            # The time an administrator set is the one that counts.
            entry.runtime_data = MagicMock(thresholds={**monitor.THRESHOLDS, monitor.FORGET_SEEN_DAYS: 30}, snapshot={"nodes": []}, observer_id=None, offline_since={},
                                           health={}, **{"detailed_nodes.return_value": [], "journal.resolved": ()})
            rows.remove(passing)
            await target.scan(automatic=True)
            clock.now += monitor.timedelta(days=30)
            with patch.object(monitor, "host_network", AsyncMock(return_value={})):
                await target.scan(automatic=True)
            self.assertEqual(target.seen, {"key:owner", "mac:first"})

    async def test_journal_skips_baseline_and_ambiguous_ip_and_survives_reload(self):
        hass = MagicMock()
        hass.async_add_executor_job = AsyncMock(return_value=[])
        entry = SimpleNamespace(entry_id="test", options={})
        store = AsyncMock()
        equipment = row("router", "first", ips=["192.0.2.1"], sources=["dhcp"])
        with patch.object(monitor, "history_store", return_value=store), patch.object(monitor, "preview"), \
                patch.object(monitor, "presentation", return_value={"rows": [equipment]}), \
                patch.object(monitor, "record_change") as record:
            await InventoryMonitor(hass, entry).scan()
            store.async_load.return_value = store.async_save.call_args.args[0]
            target = InventoryMonitor(hass, entry)
            await target.restore()
            equipment["ips"].append("192.0.2.2")
            await target.scan()
            self.assertEqual(_told(record), [])
            equipment["ips"].pop(0)
            await target.scan()
            await target.scan()
            self.assertEqual(_told(record), [call(hass, "test", kind="ip_changed", change_id=ANY, occurred_at=ANY, key="router", name="router",
                                                  node=None, device="router", before="192.0.2.1", after="192.0.2.2", sources=["dhcp"])])
            hass.bus.async_fire.assert_not_called()

    async def test_automatic_scan_requires_opt_in_and_stops_on_unload(self):
        hass = MagicMock()
        entry = SimpleNamespace(entry_id="test", options={})
        with patch.object(monitor, "history_store"), patch.object(monitor, "async_track_time_interval") as timer, \
                patch.object(monitor, "async_at_started") as started:
            target = InventoryMonitor(hass, entry)
            target.configure()
            timer.assert_not_called()
            await target.tick(None)
            hass.async_add_executor_job.assert_not_called()
            entry.options[monitor.AUTO_DISCOVERY] = True
            target.configure()
            target.configure()
            timer.assert_called_once()
            started.assert_called_once()
            await target.close()
            timer.return_value.assert_called_once()
            await target.tick(None)
            hass.async_add_executor_job.assert_not_called()

    async def test_corrupt_radios_and_pending_change_replay(self):
        hass = MagicMock()
        hass.async_add_executor_job = AsyncMock(return_value=[])
        entry = SimpleNamespace(entry_id="test", options={})
        store = AsyncMock()
        from homeassistant.util import dt as dt_util
        day = dt_util.now().date().isoformat()
        pending = {"kind":"device_discovered","change_id":"stable","key":"demo","name":"Demo",
                   "sources":["registry"],"occurred_at":dt_util.utcnow().isoformat()}
        store.async_load.return_value = {"last":day, "count":1, "seen":["key:demo"], "pending":[pending],
            "days":{day:{"at":day, "devices":{}, "findings":{}, "coverage":{},
                         "infrastructure":{"host":{"gateway":"192.0.2.1"},"radios":[]}}}}
        with patch.object(monitor, "history_store", return_value=store), patch.object(monitor, "preview"), \
                patch.object(monitor, "presentation", return_value={"rows":[]}), patch.object(monitor,"record_change") as publish:
            target = InventoryMonitor(hass,entry)
            await target.restore()
            self.assertEqual(target.days[day]["infrastructure"], {"host":{"gateway":"192.0.2.1"}})
            await target.scan()
            await target.scan()
            self.assertEqual(_told(publish), [call(hass, "test", **pending)])
            self.assertEqual(store.async_save.call_args.args[0]["pending"], [])

    async def test_only_incomplete_attachment_findings_discarded_across_two_scans(self):
        hass = MagicMock()
        hass.async_add_executor_job = AsyncMock(return_value=[])
        entry = SimpleNamespace(entry_id="test", options={})
        store = AsyncMock()
        rows = [row("known", "first")]
        now = monitor.dt_util.utcnow().isoformat()
        sample = monitor.capture(rows, {}, [], now, [], (), {})
        sample["findings"] = {kind: {"key":"known","value":"before → after","sources":["arp"],"kind":kind}
                              for kind in ("gateway_mac","router","shared_ip")}
        day = monitor.dt_util.now().date().isoformat()
        store.async_load.return_value = {"last":now,"seen":["key:known"],"count":0,"days":{day:sample}}
        with patch.object(monitor,"history_store",return_value=store), patch.object(monitor,"preview"), \
                patch.object(monitor,"presentation",return_value={"rows":rows}):
            target = InventoryMonitor(hass,entry)
            await target.restore()
            self.assertEqual(list(target.days[day]["findings"]), ["shared_ip"])
            for _ in range(2):
                await target.scan()
                self.assertIn("known", target.days[day]["devices"])
                self.assertEqual(target.count, 0)

    async def test_interruption_after_checkpoint_preserves_each_enabled_output(self):
        for events, notifications in ((True,True),(True,False),(False,True),(False,False)):
            with self.subTest(events=events, notifications=notifications):
                hass = MagicMock()
                hass.async_add_executor_job = AsyncMock(return_value=[])
                store = AsyncMock()
                entry = SimpleNamespace(entry_id="test", options={DISCOVERY_EVENTS:events,DISCOVERY_NOTIFICATIONS:notifications})
                rows = []
                with patch.object(monitor,"history_store",return_value=store), patch.object(monitor,"preview"), \
                        patch.object(monitor,"presentation",return_value={"rows":rows}), \
                        patch.object(monitor,"record_change") as journal, patch.object(monitor,"async_get_translations",return_value={}), \
                        patch.object(monitor.persistent_notification,"async_create") as notify:
                    target = InventoryMonitor(hass,entry)
                    await target.scan()
                    rows.append(row("new","mac"))
                    with patch.object(target,"flush_pending",side_effect=OSError), self.assertRaises(OSError):
                        await target.scan()
                    store.async_load.return_value = store.async_save.call_args.args[0]
                    target = InventoryMonitor(hass,entry)
                    await target.restore()
                    await target.flush_pending()
                    await target.scan()
                    self.assertEqual(len(_told(journal)), 1)
                    self.assertEqual(hass.bus.async_fire.call_count,int(events))
                    self.assertEqual(notify.call_count,int(notifications))
                    if events:
                        self.assertTrue(hass.bus.async_fire.call_args.args[1]["change_id"])
                    self.assertEqual(store.async_save.call_args.args[0]["outputs"], [])

    async def test_uncertain_push_resumes_with_stable_local_notification(self):
        hass = MagicMock()
        hass.services.async_call = AsyncMock(side_effect=OSError)
        entry = SimpleNamespace(entry_id="test", options={DISCOVERY_NOTIFICATIONS:True,monitor.DISCOVERY_NOTIFY_TARGETS:["notify.demo"]})
        store = AsyncMock()
        with patch.object(monitor,"history_store",return_value=store), patch.object(monitor,"async_get_translations",return_value={}), \
                patch.object(monitor.persistent_notification,"async_create") as local:
            target = InventoryMonitor(hass,entry)
            target.seen, target.last = set(), "2026-12-04"
            target.outputs = [{"kind":"notification","id":"stable","phase":"ready","names":["Demo"]}]
            with self.assertRaises(OSError):
                await target.flush_pending()
            store.async_load.return_value = store.async_save.call_args.args[0]
            target = InventoryMonitor(hass,entry)
            await target.restore()
            await target.flush_pending()
            await target.flush_pending()
            hass.services.async_call.assert_awaited_once()
            self.assertEqual(local.call_args.kwargs["notification_id"],"ha_network_center_discovery_test_stable")
            local.assert_called_once()


class DeliveryOutsideScanTests(IsolatedAsyncioTestCase):
    """A discovery notification is sent outside the scan lock and replayed after an interruption."""

    def monitor(self, hass, store):
        entry = SimpleNamespace(entry_id="test", options={DISCOVERY_NOTIFICATIONS: True,
                                                          monitor.DISCOVERY_NOTIFY_TARGETS: ["notify.demo"]})
        target = InventoryMonitor(hass, entry)
        target.seen, target.last = set(), "2026-12-05"
        return target

    async def test_slow_recipient_does_not_hold_scans_or_reports(self):
        hass = MagicMock()
        hass.async_add_executor_job = AsyncMock(return_value=[])
        release = asyncio.Event()

        async def slow_send(*_args, **_kwargs):
            await release.wait()

        hass.services.async_call = slow_send
        store = AsyncMock()
        with patch.object(monitor, "history_store", return_value=store), patch.object(monitor, "preview"), \
                patch.object(monitor, "presentation", return_value={"rows": []}), \
                patch.object(monitor, "async_get_translations", new=AsyncMock(return_value={})), \
                patch.object(monitor.persistent_notification, "async_create") as local:
            target = self.monitor(hass, store)
            target.outputs = [{"kind": "notification", "id": "slow", "phase": "ready", "names": ["Demo"]}]
            delivery = asyncio.create_task(target.flush_pending())
            await asyncio.sleep(0)
            # The scan lock stays free while the recipient is silent.
            await asyncio.wait_for(target.report(), 1)
            self.assertEqual(store.async_save.call_args.args[0]["outputs"][0]["phase"], "sending")
            release.set()
            await delivery
            local.assert_not_called()
        self.assertEqual(target.outputs, [])
        self.assertEqual(store.async_save.call_args.args[0]["outputs"], [])

    async def test_interrupted_send_is_recovered_locally_once(self):
        hass = MagicMock()
        calls = []

        async def interrupted_send(*_args, **_kwargs):
            calls.append(1)
            await asyncio.Event().wait()

        hass.services.async_call = interrupted_send
        store = AsyncMock()
        with patch.object(monitor, "history_store", return_value=store), \
                patch.object(monitor, "async_get_translations", new=AsyncMock(return_value={})), \
                patch.object(monitor.persistent_notification, "async_create") as local:
            target = self.monitor(hass, store)
            target.outputs = [{"kind": "notification", "id": "stable", "phase": "ready", "names": ["Demo"]}]
            delivery = asyncio.create_task(target.flush_pending())
            await asyncio.sleep(0.01)
            # Home Assistant stops while the recipient is being called.
            delivery.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await delivery
            store.async_load.return_value = store.async_save.call_args.args[0]
            restarted = self.monitor(hass, store)
            await restarted.restore()
            await restarted.flush_pending()
            await restarted.flush_pending()
        self.assertEqual(len(calls), 1)
        local.assert_called_once()
        self.assertEqual(local.call_args.kwargs["notification_id"], "ha_network_center_discovery_test_stable")
        self.assertEqual(store.async_save.call_args.args[0]["outputs"], [])
