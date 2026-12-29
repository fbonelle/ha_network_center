"""Private host-network evidence and repeated local time windows."""
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState

from custom_components.ha_network_center.sources import infrastructure as infra
from custom_components.ha_network_center.model.recurrence import recurring
from custom_components.ha_network_center.model.thresholds import DEFAULTS as THRESHOLDS


class InfrastructureTests(IsolatedAsyncioTestCase):
    async def test_host_reads_actual_dhcp_identifier_and_gateway(self):
        bus = MagicMock()
        async def reply(msg):
            value = {"PrimaryConnection":"/active","Ip4Config":"/ip","Dhcp4Config":"/dhcp",
                     "Gateway":"192.0.2.1","Options":{"dhcp_server_identifier":SimpleNamespace(value="192.0.2.9")}}[msg.body[1]]
            return SimpleNamespace(message_type=infra.MessageType.METHOD_RETURN, body=[SimpleNamespace(value=value)])
        bus.call = reply
        with patch.object(infra, "MessageBus") as create:
            create.return_value.connect = AsyncMock(return_value=bus)
            self.assertEqual(await infra.host_network(), {"gateway":"192.0.2.1","dhcp_server":"192.0.2.9"})
            bus.disconnect.assert_called_once()
            create.side_effect = FileNotFoundError
            self.assertEqual(await infra.host_network(), {})

    async def test_an_address_that_names_no_machine_is_no_gateway_nor_dhcp_server(self):
        for gateway, server, found in (("0.0.0.0", "224.0.0.1", {}), ("224.0.0.1", "192.0.2.9", {"dhcp_server": "192.0.2.9"}),
                                       ("192.0.2.1", "0.0.0.0", {"gateway": "192.0.2.1"}), ("", None, {})):
            bus, answers = MagicMock(), {"PrimaryConnection": "/active", "Ip4Config": "/ip", "Dhcp4Config": "/dhcp", "Gateway": gateway,
                                         "Options": {"dhcp_server_identifier": SimpleNamespace(value=server)}}
            bus.call = AsyncMock(side_effect=lambda msg, answers=answers: SimpleNamespace(
                message_type=infra.MessageType.METHOD_RETURN, body=[SimpleNamespace(value=answers[msg.body[1]])]))
            with self.subTest(gateway=gateway, server=server), patch.object(infra, "MessageBus") as create:
                create.return_value.connect = AsyncMock(return_value=bus)
                self.assertEqual(await infra.host_network(), found)

    def test_baseline_gaps_and_simultaneous_radio_reports(self):
        cfg = [{"broadcast_ssids":"Office"}]
        observed = {"observed_ssid":"Office","observed_bssid":"radio1","link":"wifi",
                    "wifi_evidence":{"bssid":{"entity":"sensor.radio"},"ssid":{"entity":"sensor.ssid"}}}
        host = {"gateway":"192.0.2.1","dhcp_server":"192.0.2.9"}
        state, baseline = infra.infrastructure_sample(host,[observed],cfg,{})
        self.assertFalse(baseline)
        gap, changes = infra.infrastructure_sample({},[],cfg,state)
        self.assertFalse(changes)
        new = {**observed,"observed_bssid":"radio2"}
        clients = [new,new,{**new,"observed_ssid":"Other"}, {**new,"observed_bssid":"wired","link":"wired"}]
        state, changes = infra.infrastructure_sample({"gateway":"192.0.2.2","dhcp_server":"192.0.2.10"},clients,cfg,gap)
        self.assertEqual([x[0] for x in changes], ["gateway","dhcp_server","new_radio"])
        self.assertEqual(state["radios"], {"Office":["radio1","radio2"]})
        self.assertFalse(infra.infrastructure_sample(state["host"],clients,cfg,state)[1])

    def test_three_distinct_days_and_supported_medians(self):
        origin = datetime(2026, 12, 1, tzinfo=UTC)
        def stamp(day, hour, minute):
            return (origin+timedelta(days=day,hours=hour,minutes=minute)).timestamp()
        values = [(stamp(day,hour,m),value) for day in range(3) for hour,value in [(4,10),(20,80)] for m in range(3)]
        outages = [[stamp(day,20,0),stamp(day,20,2)] for day in range(3)]
        result = recurring(values,{"wan":{"outages":outages}},UTC)
        self.assertEqual([(r["kind"],r["hour"],r["count"]) for r in result], [("latency",20,9),("wan",20,3)])
        self.assertFalse(recurring(values[:-2],{"wan":{"outages":outages[:1]*4}},UTC))
        # The thresholds in force decide what is a pattern: more days asked, or a larger gap, and it is none.
        self.assertFalse(recurring(values,{"wan":{"outages":outages}},UTC,min_days=4))
        self.assertEqual([r["kind"] for r in recurring(values,{"wan":{"outages":outages}},UTC,factor=9)], ["wan"])
        self.assertEqual([r["kind"] for r in recurring(values,{"wan":{"outages":outages}},UTC,extra_ms=71)], ["wan"])
        self.assertEqual([r["kind"] for r in recurring(values,{"wan":{"outages":outages[:2]}},UTC,min_days=2)], ["latency","wan"])

    async def test_daily_schedule_respects_controls_and_survives_restart(self):
        from homeassistant.config_entries import ConfigEntryState
        from custom_components.ha_network_center.history import quality_monitor as monitor
        hass = MagicMock(state=CoreState.running)
        hass.async_run_hass_job.side_effect = lambda job, *args: job.target(*args)
        hass.config.components = {"recorder"}
        runtime = SimpleNamespace(wan_settings={"wan_latency_entity":"sensor.latency"},source_states={"sensor.latency":SimpleNamespace(attributes={"unit_of_measurement":"ms"})},
                                  snapshot={"nodes":[{"node_id":"observer","name":"Observer"}]},observer_id="observer",
                                  thresholds=dict(THRESHOLDS))
        entry = SimpleNamespace(state=ConfigEntryState.LOADED,options={},runtime_data=runtime,entry_id="demo")
        store = AsyncMock()
        data = {}
        store.async_load.side_effect=lambda: dict(data)
        store.async_save.side_effect=data.update
        period = {"kind":"latency","hour":16,"dates":["2026-12-01","2026-12-02","2026-12-03"]}
        recorder = MagicMock()
        recorder.async_add_executor_job = AsyncMock(return_value={"patterns":[period]})
        with (patch.object(monitor,"async_track_time_change") as schedule, patch.object(monitor,"async_call_later") as later, patch.object(monitor,"pattern_store",return_value=store),
              patch.object(monitor,"get_instance",return_value=recorder), patch.object(monitor.er,"async_get") as registry,
              patch.object(monitor,"journal_committed",new_callable=AsyncMock), patch.object(monitor,"record_change") as publish):
            registry.return_value.async_get_entity_id.side_effect=lambda _,domain,uid:"sensor."+uid
            cancel = monitor.schedule_quality(hass,entry)
            startup = later.call_args.args[2]
            assess = schedule.call_args.args[1]
            now = datetime(2026,12,4,8,5,tzinfo=UTC)
            entry.options[monitor.SUPERVISION_ENABLED] = False
            await assess(now)
            store.async_load.assert_not_called()
            entry.options.clear()
            await startup(now)
            await assess(now)
            await assess(now+timedelta(days=1))
            self.assertEqual(publish.call_count,1)
            self.assertEqual(publish.call_args.args[2],"recurring_latency")
            self.assertEqual(publish.call_args.kwargs["sources"],["sensor.latency"])
            recorder.async_add_executor_job.side_effect = OSError
            with self.assertLogs(monitor._LOGGER,"WARNING"):
                await assess(now+timedelta(days=2))
            self.assertEqual(later.call_args.args[1], 900)
            recorder.async_add_executor_job.side_effect = None
            await later.call_args.args[2](now+timedelta(days=2,minutes=15))
            self.assertEqual(data["day"], "2026-12-06")
            # A pattern that only a changed threshold reveals is taken as it is: no Journal entry for it.
            other = {"kind":"wan","hour":20,"dates":["2026-12-04","2026-12-05","2026-12-06"]}
            recorder.async_add_executor_job.return_value = {"patterns":[period, other]}
            runtime.thresholds["recurring_min_days"] = 2
            await assess(now+timedelta(days=3))
            self.assertEqual((publish.call_count, data["keys"], data["limits"][1]), (1, ["latency/16", "wan/20"], 2))
            # With the thresholds unchanged, a new pattern is told as before.
            third = {"kind":"lan","hour":8,"dates":["2026-12-05","2026-12-06","2026-12-07"]}
            recorder.async_add_executor_job.return_value = {"patterns":[period, other, third]}
            await assess(now+timedelta(days=4))
            self.assertEqual((publish.call_count, publish.call_args.args[2]), (2, "recurring_lan"))
            cancel()

    async def test_the_look_back_of_a_start_waits_for_home_assistant_to_have_started(self):
        """What it writes waits for Recorder, which waits for the start."""
        from custom_components.ha_network_center.history import quality_monitor as monitor
        hass = MagicMock(state=CoreState.not_running)
        hass.async_run_hass_job.side_effect = lambda job, *args: job.target(*args)
        with (patch.object(monitor,"async_track_time_change"), patch.object(monitor,"async_call_later") as later, patch.object(monitor,"pattern_store")):
            cancel = monitor.schedule_quality(hass, SimpleNamespace(entry_id="demo"))
            later.assert_not_called()
            event, started = hass.bus.async_listen_once.call_args.args
            self.assertEqual(event, EVENT_HOMEASSISTANT_STARTED)
            started(None)
            self.assertEqual(later.call_args.args[1], 30)
            cancel()
            later.return_value.assert_called_once_with()
            # An unload before the start ends the wait.
            monitor.schedule_quality(hass, SimpleNamespace(entry_id="demo"))()
            hass.bus.async_listen_once.return_value.assert_called_once_with()
            later.assert_called_once()

    async def test_a_damaged_line_kept_for_the_journal_is_set_aside_and_the_one_behind_it_leaves(self):
        """The file of the patterns is read like the others: one line that cannot be written holds neither the next one nor the search."""
        from homeassistant.config_entries import ConfigEntryState
        from custom_components.ha_network_center.history import quality_monitor as monitor
        now = datetime(2026,12,4,10,0,tzinfo=UTC)
        hass = MagicMock(state=CoreState.running)
        hass.async_run_hass_job.side_effect = lambda job, *args: job.target(*args)
        hass.config.components = {"recorder"}
        runtime = SimpleNamespace(wan_settings={},source_states={},snapshot={},observer_id=None,thresholds=dict(THRESHOLDS))
        entry = SimpleNamespace(state=ConfigEntryState.LOADED,options={},runtime_data=runtime,entry_id="demo")
        sound = {"kind":"recurring_wan","facts":{"change_id":"c2","occurred_at":now.isoformat(),"key":"demo","node":None,"name":"Home Assistant",
                                                    "sources":["sensor.demo_wan"],"after":"08:00–12:00 · 2026-12-03"}}
        data = {"day":"2026-12-03","keys":["wan/8"],"limits":[THRESHOLDS[key] for key in monitor.PATTERN_THRESHOLDS],
                "pending":[{"kind":"recurring_latency"},"private text",{"kind":"recurring_wan","facts":{"name":"Private name"}},sound]}
        store = AsyncMock()
        store.async_load.side_effect=lambda: dict(data)
        store.async_save.side_effect=data.update
        recorder = MagicMock()
        recorder.async_add_executor_job = AsyncMock(return_value={"patterns":[{"kind":"wan","hour":8,"dates":["2026-12-03"]}]})
        with (patch.object(monitor,"async_track_time_change"), patch.object(monitor,"async_call_later") as later,
              patch.object(monitor,"pattern_store",return_value=store), patch.object(monitor,"get_instance",return_value=recorder),
              patch.object(monitor.er,"async_get") as registry, patch.object(monitor,"journal_committed",new_callable=AsyncMock),
              patch.object(monitor,"record_change") as publish):
            registry.return_value.async_get_entity_id.side_effect=lambda domain, platform, uid:"sensor."+uid
            cancel = monitor.schedule_quality(hass,entry)
            with self.assertLogs(monitor._LOGGER,"WARNING") as logs:
                await later.call_args.args[2](now)
            cancel()
        self.assertEqual([(call.args[2], call.kwargs["change_id"]) for call in publish.call_args_list], [("recurring_wan","c2")])
        self.assertEqual((data["pending"], data["day"], data["keys"]), ([], "2026-12-04", ["wan/8"]), "and the search of the day is made")
        self.assertEqual([record.getMessage() for record in logs.records], ["Recurring patterns set aside: reason=unreadable, count=3"])
        self.assertNotIn("rivate", "".join(logs.output))

    async def test_two_degradations_resume_only_unacknowledged_event_after_restart(self):
        from homeassistant.config_entries import ConfigEntryState
        from custom_components.ha_network_center.history import quality_monitor as monitor
        now = datetime(2026,12,4,10,0,tzinfo=UTC)
        hass = MagicMock(state=CoreState.running)
        hass.async_run_hass_job.side_effect = lambda job, *args: job.target(*args)
        hass.config.components = {"recorder"}
        runtime = SimpleNamespace(wan_settings={"wan_latency_entity":"sensor.ping"},source_states={"sensor.ping":SimpleNamespace(attributes={"unit_of_measurement":"ms"})},
                                  snapshot={},observer_id=None, thresholds=dict(THRESHOLDS))
        entry = SimpleNamespace(state=ConfigEntryState.LOADED,options={},runtime_data=runtime,entry_id="demo")
        store, data, delivered = AsyncMock(), {}, []
        store.async_load.side_effect=lambda: dict(data)
        store.async_save.side_effect=data.update
        recorder = MagicMock()
        recorder.async_add_executor_job = AsyncMock(return_value={"patterns":[
            {"kind":kind,"dates":["2026-12-03"],"hour":8} for kind in ("wan","latency")]})
        def interrupted(_, entry_id, kind, **facts):
            if delivered:
                raise OSError
            delivered.append((kind,facts))
        with (patch.object(monitor,"async_track_time_change"), patch.object(monitor,"async_call_later") as later,
              patch.object(monitor,"pattern_store",return_value=store), patch.object(monitor,"get_instance",return_value=recorder),
              patch.object(monitor.er,"async_get") as registry, patch.object(monitor,"journal_committed",new_callable=AsyncMock),
              patch.object(monitor,"record_change",side_effect=interrupted) as publish):
            registry.return_value.async_get_entity_id.side_effect=lambda domain, platform, uid:"sensor."+uid
            cancel = monitor.schedule_quality(hass,entry)
            with self.assertLogs(monitor._LOGGER,"WARNING"):
                await later.call_args.args[2](now)
            cancel()
            pending_id = data["pending"][0]["facts"]["change_id"]
            publish.side_effect=lambda _,entry_id,kind,**facts:delivered.append((kind,facts))
            monitor.schedule_quality(hass,entry)
            await later.call_args.args[2](now + timedelta(hours=18))
            self.assertEqual([kind for kind,_ in delivered], ["recurring_latency","recurring_wan"])
            self.assertEqual([facts["sources"] for _,facts in delivered],[["sensor.ping"],["sensor.demo_wan"]])
            self.assertEqual(delivered[-1][1]["change_id"], pending_id)
            self.assertFalse(data["pending"])
            recorder.async_add_executor_job.assert_awaited_once()
