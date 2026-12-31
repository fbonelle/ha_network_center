"""The Journal's System family: settings saved, discovery asked by hand, failed passes and the day's automatic passes."""

import asyncio
import unittest
from types import SimpleNamespace
from uuid import UUID
from unittest.mock import AsyncMock, MagicMock, patch

import custom_components.ha_network_center as integration
from custom_components.ha_network_center.runtime import inventory_monitor as monitor
from custom_components.ha_network_center.storage import run_log
from custom_components.ha_network_center.const import ADDRESS_SWEEP, AUTO_DISCOVERY, FAILURE_GRACE, SUPERVISION_CHANGED_AT
from custom_components.ha_network_center.runtime.inventory_monitor import InventoryMonitor
from custom_components.ha_network_center.history.journal_day import DayInputs, assemble_day
from custom_components.ha_network_center.storage.run_log import RunLog
from custom_components.ha_network_center.runtime.setting_changes import current_origin, setting_changes, setting_origin, watched
from custom_components.ha_network_center.panel.websocket_api import _from_panel

START, END = 1_000_000.0, 1_086_400.0


def day(**values):
    base = {"start": START, "end": END, "names": {}, "supervised": frozenset(), "intermittent": frozenset(), "status": {}}
    return assemble_day(DayInputs(**{**base, **values}))


class SettingChangeTests(unittest.TestCase):
    def test_a_default_written_for_the_first_time_is_no_change(self):
        before = watched({}, {})
        after = watched({FAILURE_GRACE: 120, ADDRESS_SWEEP: False, "discovery_notify_targets": [], "thresholds": {},
                         SUPERVISION_CHANGED_AT: 5}, {"nodes": [{"node_id": "x"}], "lost_sources": {"a": {}}})
        self.assertEqual(setting_changes(before, after), [],
                         "defaults, empty values, operational state and the topology are no setting change")

    def test_each_changed_setting_has_its_value_before_and_after(self):
        before = watched({"thresholds": {"signal_good_dbm": -62}}, {"observer_node_id": None})
        after = watched({ADDRESS_SWEEP: True, FAILURE_GRACE: 60, "thresholds": {"signal_fair_dbm": -72},
                         "alert_rules": [{"scope": "network"}], "wan_line_entities": [f"sensor.line_{n}" for n in range(10)]},
                        {"observer_node_id": "node-1"})
        changes = {item["key"]: (item["before"], item["after"]) for item in setting_changes(before, after)}
        self.assertEqual(changes, {
            ADDRESS_SWEEP: (False, True), FAILURE_GRACE: (120, 60), "alert_rules": (None, {"count": 1}),
            "wan_line_entities": (None, [*sorted(f"sensor.line_{n}" for n in range(10))[:8], "+2"]),
            "thresholds.signal_good_dbm": (-62, None), "thresholds.signal_fair_dbm": (None, -72),
            "observer_node_id": (None, "node-1")})

    def test_the_origin_follows_the_save_into_the_tasks_it_creates(self):
        self.assertEqual(current_origin(), "options")

        async def save() -> str:
            async def listener() -> str:
                return current_origin()
            return await asyncio.get_running_loop().create_task(listener())

        async def scenario():
            seen = []

            def handler(_hass, _connection, _msg):
                seen.append(asyncio.get_running_loop().create_task(save()))
            handler._ws_schema = "schema"
            wrapped = _from_panel(handler)
            self.assertEqual(wrapped._ws_schema, "schema", "Home Assistant reads the schema of the wrapped command")
            wrapped(None, None, {})
            return await seen[0]

        self.assertEqual(asyncio.run(scenario()), "panel")
        with setting_origin("switch"):
            self.assertEqual(current_origin(), "switch")
        self.assertEqual(current_origin(), "options")


class SettingLineTests(unittest.IsolatedAsyncioTestCase):
    async def test_one_line_per_save_with_its_origin_and_nothing_when_nothing_changed(self):
        entry = SimpleNamespace(entry_id="test", options={}, data={},
                                runtime_data=SimpleNamespace(settings_seen=watched({}, {})))
        with patch.object(integration, "record_change") as record:
            entry.options = {ADDRESS_SWEEP: True, FAILURE_GRACE: 30}
            with setting_origin("panel"):
                integration._tell_settings(MagicMock(), entry)
            integration._tell_settings(MagicMock(), entry)
        record.assert_called_once()
        self.assertEqual((record.call_args.args[2], record.call_args.kwargs["sources"], record.call_args.kwargs["count"]),
                         ("settings_changed", ["panel"], 2))
        self.assertEqual([item["key"] for item in record.call_args.kwargs["facts"]["settings"]], [ADDRESS_SWEEP, FAILURE_GRACE])


    async def test_the_radio_a_listener_follows_is_told_listener_by_listener_as_the_panel_names_it(self):
        from custom_components.ha_network_center.model.topology import parse_nodes
        from custom_components.ha_network_center.model.document import NODE

        router = str(UUID(int=1))
        topology = parse_nodes([NODE({"node_id": router, "name": "Router", "node_type": "router", "is_root": True, "wifi_radios": [
            {"band_ghz": 5, "networks": [{"ssid": "home", "bssid": "02:00:00:00:00:0a"}]},
            {"band_ghz": 5, "networks": [{"ssid": "home", "bssid": "02:00:00:00:00:0b"}]}]})])
        before = watched({"listener_radios": {"020000000001": "02:00:00:00:00:0a", "not a listener": "02:00:00:00:00:0a",
                                              "020000000002": "no address"}}, {})
        self.assertEqual({key: value for key, value in before.items() if key.startswith("listener_radio.")},
                         {"listener_radio.020000000001": "02:00:00:00:00:0a"}, "what is no listener or no BSSID is set aside")
        entry = SimpleNamespace(entry_id="test", options={"listener_radios": {"020000000001": "02:00:00:00:00:0b"}}, data={},
                                runtime_data=SimpleNamespace(settings_seen=before, topology=topology))
        devices = MagicMock()
        kept = {("mqtt", "hnc_listener_020000000001"): SimpleNamespace(name_by_user=None, name="Attic listener")}
        devices.async_get_devices = lambda identifiers: [kept[key] for key in identifiers if key in kept]
        with patch.object(integration, "record_change") as record, patch.object(integration.dr, "async_get", return_value=devices):
            integration._tell_settings(MagicMock(), entry)
            entry.options = {}
            integration._tell_settings(MagicMock(), entry)
        first, second = (call.kwargs["facts"]["settings"] for call in record.call_args_list)
        self.assertEqual(first, [{"key": "listener_radio.020000000001", "subject": "Attic listener",
                                  "before": {"name": "Router", "band_ghz": 5, "index": 1},
                                  "after": {"name": "Router", "band_ghz": 5, "index": 2}}])
        self.assertEqual((second[0]["before"], second[0]["after"]), ({"name": "Router", "band_ghz": 5, "index": 2}, None),
                         "a listener that follows no radio any more shares its time again")

    async def test_what_a_wifi_band_is_for_is_told_band_by_band(self):
        before = watched({}, {})
        self.assertEqual({key: value for key, value in before.items() if key.startswith("wifi_modes.")},
                         {"wifi_modes.2.4": "compatibility", "wifi_modes.5": "performance", "wifi_modes.6": "performance"}, "a band nobody set reads as it acts")
        entry = SimpleNamespace(entry_id="test", options={"wifi_modes": {"2.4": "performance", "5": "nothing it knows"}}, data={}, runtime_data=SimpleNamespace(settings_seen=before))
        with patch.object(integration, "record_change") as record:
            integration._tell_settings(MagicMock(), entry)
        self.assertEqual(record.call_args.kwargs["facts"]["settings"], [{"key": "wifi_modes.2.4", "before": "compatibility", "after": "performance"}])

    async def test_the_settings_of_an_agent_are_told_with_its_name(self):
        agent, server = "02005e00aa01", str(UUID(int=2))
        before = watched({"agents": {agent: {"functions": []}, "no agent": {"functions": ["sweep"]}}}, {})
        entry = SimpleNamespace(entry_id="test", options={"agents": {agent: {
            "functions": ["ping", "sweep"], "followed": [server], "name": "Demo garage", "values": {"log_level": "DEBUG", "sweep_every": 900}}}}, data={},
                                runtime_data=SimpleNamespace(settings_seen=before, agent_watch=SimpleNamespace(
                                    name=lambda _agent: "Demo garage", hub=SimpleNamespace(agents={agent: SimpleNamespace(info=SimpleNamespace(name="demo"))}))))
        with patch.object(integration, "record_change") as record:
            integration._tell_settings(MagicMock(), entry)
            entry.runtime_data.agent_watch.hub.agents.clear()
            entry.options = {}
            integration._tell_settings(MagicMock(), entry)
        first, second = (call.kwargs["facts"]["settings"] for call in record.call_args_list)
        self.assertEqual({item["key"].removeprefix(f"agent.{agent}."): (item["subject"], item["before"], item["after"]) for item in first}, {
            "ping": ("Demo garage", False, True), "sweep": ("Demo garage", False, True), "followed": ("Demo garage", 0, 1),
            "log_level": ("Demo garage", None, "DEBUG"), "sweep_every": ("Demo garage", None, 900), "name": ("Demo garage", None, "Demo garage")})
        self.assertEqual({item["key"].rpartition(".")[2]: item["after"] for item in second},
                         {"ping": False, "sweep": False, "followed": 0, "log_level": None, "sweep_every": None, "name": None},
                         "an agent that was removed is asked nothing any more")
        self.assertNotIn("subject", second[0])


class RunLogTests(unittest.IsolatedAsyncioTestCase):
    async def test_passes_add_up_per_day_and_unreadable_days_are_set_aside(self):
        store = MagicMock()
        store.async_load = AsyncMock(return_value={"days": {
            "2026-12-19": {"discovery": {"runs": 3, "last": 5.0, "bad": "x"}, "unknown": {"runs": 1}},
            "not a date": {}, "2026-12-18": "bad", "2020-01-01": {"addresses": {"runs": 1}}}})
        with patch.object(run_log, "run_store", return_value=store):
            log = RunLog(MagicMock(), "test")
        with patch.object(run_log.dt_util, "now", return_value=run_log.dt_util.parse_datetime("2026-12-20T12:00:00+00:00")):
            await log.restore()
        self.assertEqual(log.days, {"2026-12-19": {"discovery": {"runs": 3, "last": 5.0}}},
                         "a day or a counter that cannot be read, and a day older than 40 days, are set aside")
        at = run_log.dt_util.parse_datetime("2026-12-19T10:00:00+00:00").timestamp()
        with patch.object(run_log.dt_util, "DEFAULT_TIME_ZONE", run_log.dt_util.UTC):
            log.add("discovery", at, {"runs": 1, "new": 2})
            log.add("addresses", at, {"runs": 1}, {"sweep_addresses": 254})
            log.add("addresses", at + 60, {"runs": 1}, {"sweep_addresses": 200})
        self.assertEqual(log.day("2026-12-19"), {"discovery": {"runs": 4, "last": at, "new": 2},
                                                 "addresses": {"runs": 2, "sweep_addresses": 200, "last": at + 60}})
        store.async_delay_save.assert_called_once_with(log.payload, 3600)
        self.assertEqual(log.day("2026-12-01"), {})
        self.assertTrue(log.pending, "counters wait for their grouped write: one an hour, never pushed back by the passes that follow")
        # Home Assistant makes the write: it reads the counters as they are then, those of every pass since included.
        self.assertEqual(log.payload(), {"days": log.days})
        self.assertFalse(log.pending, "once written, nothing waits")
        with patch.object(run_log.dt_util, "DEFAULT_TIME_ZONE", run_log.dt_util.UTC):
            log.add("discovery", at + 3700, {"runs": 1})
            log.add("addresses", at + 3760, {"runs": 1})
        self.assertEqual(store.async_delay_save.call_count, 2, "the next pass asks for the next write, once")


class DayLineTests(unittest.TestCase):
    def test_settings_and_passes_are_system_lines_and_automatic_passes_are_routine(self):
        events = [
            (START + 100, "t1", {"event_type": "settings_changed", "equipment_key": "test", "equipment_name": "", "change_id": "s1",
                                 "sources": ["panel"], "count": 1,
                                 "facts": {"settings": [{"key": "address_sweep", "before": False, "after": True}]}}),
            (START + 200, "t2", {"event_type": "discovery_run", "equipment_key": "test", "equipment_name": "", "change_id": "d1",
                                 "sources": ["arp", "dhcp"], "count": 41, "facts": {"found": 2}}),
            (START + 300, "t3", {"event_type": "discovery_failed", "equipment_key": "test", "equipment_name": "", "change_id": "f1",
                                 "facts": {"mechanism": "addresses", "stage": "arp", "error": "OSError", "automatic": True}}),
            (START + 350, "t4", {"event_type": "interrogation_requested", "equipment_key": "test", "equipment_name": "",
                                 "change_id": "i1", "facts": {"probes": ["mdns", "reverse_dns"]}}),
        ]
        runs = {"discovery": {"runs": 287, "new": 1, "last": START + 400}, "probes": {"mdns_asked": 3, "last": START + 5},
                "reverse_dns": {"runs": 1, "asked": 5, "named": 3, "last": END + 50}}
        result = day(events=events, runs=runs)
        lines = {item["kind"]: item for item in result["entries"]}
        self.assertEqual(lines["settings_changed"]["detail"]["settings"],
                         [{"key": "address_sweep", "before": False, "after": True}])
        self.assertEqual(lines["discovery_run"]["detail"]["found"], 2)
        self.assertEqual((lines["interrogation_requested"]["family"], lines["interrogation_requested"]["detail"]["probes"]),
                         ("system", ["mdns", "reverse_dns"]), "an interrogation asked by hand is a System line")
        self.assertEqual(lines["discovery_failed"]["detail"],
                         {"key": "test", "mechanism": "addresses", "stage": "arp", "automatic": True},
                         "the error type stays out of the line")
        routine = [item for item in result["entries"] if item["kind"] == "runs"]
        self.assertEqual([(item["detail"]["mechanism"], item["at"], item["routine"]) for item in routine],
                         [("reverse_dns", END, True), ("discovery", START + 400, True)],
                         "one routine line per mechanism that ran, at its last pass within the day")
        self.assertEqual(routine[1]["detail"]["counts"], {"runs": 287, "new": 1})
        self.assertEqual((result["counts"]["system"], result["counts"]["routine"]), (4, 2))
        self.assertEqual(len({item["id"] for item in result["entries"]}), len(result["entries"]))
        self.assertEqual(day(events=events, runs=runs, node="nas")["entries"], [],
                         "the history of one equipment holds none of them")


class DiscoveryRunTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.hass = MagicMock()
        self.hass.async_add_executor_job = AsyncMock(return_value=[])
        self.store = AsyncMock()
        self.store.async_load.return_value = None
        self.store.async_delay_save = MagicMock()
        self.runtime = MagicMock()
        self.runtime.snapshot = {"nodes": []}
        self.runtime.detailed_nodes.return_value = []
        self.runtime.journal.resolved = ()
        self.runtime.offline_since = {}
        self.runtime.observer_id = None
        self.entry = SimpleNamespace(entry_id="test", options={AUTO_DISCOVERY: True}, data={"nodes": []}, runtime_data=self.runtime)
        self.rows = [{"key": "a", "name": "Synthetic speaker", "sources": ["dhcp", "arp"], "node": None, "device": None,
                      "policy": "review", "ips": [], "macs": ["02:00:00:00:00:01"], "reports": []}]
        self.enterContext(patch.object(monitor, "history_store", return_value=self.store))
        self.enterContext(patch.object(monitor, "preview"))
        self.enterContext(patch.object(monitor, "presentation", side_effect=lambda *a, **k: {"rows": self.rows}))
        self.enterContext(patch.object(monitor, "host_network", AsyncMock(return_value={})))
        self.enterContext(patch.object(monitor, "journal_committed", AsyncMock()))
        self.record = self.enterContext(patch.object(monitor, "record_change"))

    async def test_a_manual_scan_has_its_line_and_a_scheduled_one_is_counted(self):
        target = InventoryMonitor(self.hass, self.entry)
        await target.restore()
        await target.scan()
        self.assertEqual([(item.kwargs["kind"], item.kwargs["count"], item.kwargs["facts"], item.kwargs["sources"])
                          for item in self.record.call_args_list], [("discovery_run", 1, {"found": 0}, ["arp", "dhcp"])])
        self.runtime.run_log.add.assert_not_called()
        self.record.reset_mock()
        await target.scan(automatic=True)
        self.record.assert_not_called()
        self.assertEqual(self.runtime.run_log.add.call_args.args[0::2], ("discovery", {"runs": 1, "new": 0}))

    async def test_a_failed_scheduled_scan_is_told_once_per_episode(self):
        target = InventoryMonitor(self.hass, self.entry)
        await target.restore()
        self.hass.async_add_executor_job.side_effect = OSError()
        with self.assertLogs(monitor._LOGGER, "WARNING"):
            await target.tick(None)
            await target.tick(None)
        self.assertEqual([(item.kwargs["kind"], item.kwargs["facts"]) for item in self.record.call_args_list],
                         [("discovery_failed", {"mechanism": "discovery", "stage": "arp", "error": "OSError", "automatic": True})])
        self.assertEqual([item.args[2] for item in self.runtime.run_log.add.call_args_list], [{"failed": 1}] * 2)
        self.record.reset_mock()
        with self.assertRaises(OSError):
            await target.scan()
        self.assertEqual(self.record.call_args.kwargs["facts"]["automatic"], False, "a scan asked by hand is always told")
