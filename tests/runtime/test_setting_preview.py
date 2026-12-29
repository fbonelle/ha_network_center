"""The panel says what a setting will do before it is saved: the same evaluation as a refresh, on a record that is not saved."""

from __future__ import annotations

import unittest

import probatio as vol
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import UUID

from homeassistant.config_entries import ConfigEntryState

from custom_components.ha_network_center.panel import equipment_commands as commands
from custom_components.ha_network_center.runtime import setting_preview
from custom_components.ha_network_center.const import FAILURE_GRACE
from custom_components.ha_network_center.model.topology import parse_nodes
from custom_components.ha_network_center.model.equipment_edits import with_setting
from custom_components.ha_network_center.model.health import Health
from custom_components.ha_network_center.model.incidents import Incident
from custom_components.ha_network_center.model.models import Observation, Source, Status
from custom_components.ha_network_center.runtime.setting_preview import SettingPreview

ROOT, DEVICE = (str(UUID(int=n)) for n in (1, 2))
OLD, NEW = "binary_sensor.screen_ping", "binary_sensor.screen_status"


def records(**device):
    return [{"node_id": ROOT, "name": "Synthetic router", "node_type": "router", "is_root": True},
            {"node_id": DEVICE, "name": "Synthetic screen", "parent_id": ROOT, "state_entity": OLD, **device}]


def reading(reachable, entity=OLD):
    return Observation(entity, "ping", UUID(DEVICE), Source.PING_ENTITY, 1000.0, 1500.0, reachable, entity_id=entity)


class Probe(SettingPreview):
    """The part of the runtime the preview reads."""

    def __init__(self, own=Status.OFFLINE, incident=True, **device):
        self.hass = MagicMock()
        self.topology = parse_nodes(records(**device))
        self.health = {UUID(ROOT): Health(own=Status.ONLINE, effective=Status.ONLINE, reason="reachable"),
                       UUID(DEVICE): Health(own=own, effective=own, reason="no_response" if own == Status.OFFLINE else "reachable")}
        self.incidents = {UUID(DEVICE): Incident(UUID(int=99), UUID(DEVICE), frozenset({UUID(DEVICE)}), 0, 0, "confirmed", "normal")} if incident else {}
        self._evidence, self._held = ([reading(own == Status.ONLINE)], set(), {}), None
        self.maintenance, self.switched_off = {}, {}
        self.global_maintenance, self.paused_since, self.resumed_at, self.observer_id = False, None, 0.0, None
        self.supervision = {FAILURE_GRACE: 120}
        self.source_states = SimpleNamespace(started_at=0.0, push_class={"esphome": "local", "tuya": "cloud"}.get, get=lambda _entity: None)
        self.agent_watch = SimpleNamespace(presence=lambda _node: [])

    def attached_trackers(self, node):
        """No attached report: the trackers the record declares are the only ones."""
        return ()

    def preview(self, read=None, platform="ping", **device):
        """Preview the record with these fields, the new source giving ``read`` (an observation or none)."""
        registry = MagicMock()
        registry.async_get.side_effect = lambda entity: SimpleNamespace(platform=platform, disabled_by=None) if entity else None
        diagnostic = device.pop("diagnostic", {"quality": "observed"})
        trackers = device.pop("trackers", (None, []))
        self.read_reachability = MagicMock(return_value=(read, diagnostic))
        with (patch.object(setting_preview, "read_trackers", return_value=trackers),
              patch.object(setting_preview.er, "async_get", return_value=registry),
              patch.object(setting_preview.dt_util, "utcnow", return_value=SimpleNamespace(timestamp=lambda: 1100.0))):
            hidden = device.pop("hidden", False)
            return self.preview_setting(parse_nodes(records(**device)[: 1 if hidden else 2]), UUID(DEVICE))


class PreviewTests(unittest.TestCase):
    def test_a_source_that_answers_brings_the_equipment_back_and_ends_its_incident(self):
        probe = Probe()
        held = (dict(probe.health), dict(probe.incidents), probe._evidence, probe.topology)
        self.assertEqual(probe.preview(reading(True, NEW), state_entity=NEW),
                         {"before": "offline", "after": "online", "reason": "reachable", "incident": "closes"})
        # Nothing the runtime holds is touched: the announcement saves nothing.
        self.assertEqual((probe.health, probe.incidents, probe._evidence, probe.topology), held)

    def test_an_edit_that_does_not_change_how_presence_is_read_announces_nothing(self):
        self.assertEqual(Probe().preview(reading(False), name="Renamed", link="wired", importance="critical"), {})
        # The same source with the same answer: the state stays, there is nothing to tell.
        self.assertEqual(Probe().preview(reading(False), connectivity_max_age=600), {})

    def test_an_absent_equipment_declared_intermittent_goes_to_sleep(self):
        asleep = Probe().preview(reading(False), sleepy=True)
        self.assertEqual(asleep, {"before": "offline", "after": "sleeping", "reason": "absence_allowed", "incident": "closes"})
        # A check-in expected and never seen is a missed one: the equipment stays absent, and nothing is announced.
        self.assertEqual(Probe().preview(reading(False), sleepy=True, expected_checkin_interval=3600), {})

    def test_a_recent_check_in_is_dated_for_an_equipment_that_goes_to_sleep(self):
        asleep = Probe().preview(reading(False), sleepy=True, expected_checkin_interval=3600,
                                 diagnostic={"quality": "observed", "last_checkin": 1000.0})
        self.assertEqual(asleep, {"before": "offline", "after": "sleeping", "reason": "absence_allowed", "checkin_age": 100,
                                  "incident": "closes"})

    def test_only_a_switch_read_since_the_resume_says_off(self):
        def switch(state, at=50.0, **attributes):
            return SimpleNamespace(state=state, attributes=attributes, last_reported=SimpleNamespace(timestamp=lambda: at))
        quality = setting_preview.power_switch_quality
        self.assertEqual([quality(None), quality(switch("off", restored=True)), quality(switch("on")), quality(switch("unavailable")),
                          quality(switch("standby"))], ["missing", "restored", "observed", "unavailable", "invalid_value"])
        says_off = setting_preview.switch_says_off
        self.assertTrue(says_off(switch("off"), 10.0))
        # Read before supervision resumed, restored, on or missing: nothing says the equipment is off.
        self.assertFalse(any((says_off(switch("off"), 60.0), says_off(switch("off", restored=True), 10.0),
                              says_off(switch("on"), 10.0), says_off(None, 10.0))))

    def test_a_source_that_has_published_nothing_leaves_the_equipment_without_news(self):
        silent = Probe(own=Status.ONLINE, incident=False).preview(None, state_entity=NEW)
        self.assertEqual(silent, {"before": "online", "after": "unknown", "reason": "insufficient_evidence", "silent": "other"})
        # Why nothing is known is said as the overview says it: a source that stopped reporting, with since when.
        stale = Probe(own=Status.ONLINE, incident=False).preview(None, state_entity=NEW,
                                                                 diagnostic={"quality": "stale", "reported_at": 500.0})
        self.assertEqual((stale["silent"], stale["silent_age"]), ("stale", 600))
        missing = Probe(own=Status.ONLINE, incident=False).preview(None, state_entity=NEW, diagnostic={"quality": "missing"})
        self.assertEqual((missing["silent"], "silent_age" in missing), ("unavailable", False))

    def test_an_equipment_known_through_its_trackers_is_without_news_when_they_are_stale(self):
        stale = [{"entity_id": "device_tracker.synthetic", "kind": "router", "quality": "stale", "at": 800.0}]
        silent = Probe(own=Status.ONLINE, incident=False).preview(
            None, state_entity=None, router_tracker="device_tracker.synthetic", tracker_router_id=ROOT, trackers=(None, stale))
        self.assertEqual((silent["after"], silent["silent"], silent["silent_age"]), ("unknown", "stale", 300))

    def test_an_equipment_its_tracker_says_absent_is_without_news_for_that_reason(self):
        tracker = "device_tracker.synthetic"
        away = Observation(tracker, "registry_tracker", UUID(DEVICE), Source.DEVICE, 1050.0, 1350.0, False, entity_id=tracker)
        listed = [{"entity_id": tracker, "kind": "router", "quality": "observed", "at": 1050.0, "home": False, "decides": True}]
        silent = Probe(own=Status.ONLINE, incident=False).preview(
            None, state_entity=None, router_tracker=tracker, tracker_router_id=ROOT, diagnostic={"quality": "not_configured"},
            trackers=(away, listed))
        # Weak evidence proves nothing: the equipment is without news because its tracker says it is away.
        self.assertEqual((silent["after"], silent["reason"], silent["silent"]), ("unknown", "weak_negative_evidence", "away"))

    def test_a_source_that_says_absent_opens_an_incident_at_once(self):
        absent = Probe(own=Status.ONLINE, incident=False).preview(reading(False, NEW), state_entity=NEW)
        self.assertEqual(absent, {"before": "online", "after": "offline", "reason": "no_response", "incident": "opens"})

    def test_observing_keeps_the_state_and_ends_the_incident(self):
        self.assertEqual(Probe().preview(reading(False), importance="ignored"),
                         {"before": "offline", "after": "offline", "incident": "closes"})
        # Supervising again an equipment that does not answer opens its incident.
        watched = Probe(incident=False, importance="ignored").preview(reading(False))
        self.assertEqual(watched, {"before": "offline", "after": "offline", "incident": "opens"})

    def test_ignoring_takes_the_record_out_with_its_incident(self):
        self.assertEqual(Probe().preview(hidden=True), {"before": "offline", "after": None, "incident": "closes"})
        # Without an incident the tracking window already says what ignoring means.
        self.assertEqual(Probe(own=Status.ONLINE, incident=False).preview(hidden=True), {})

    def test_a_source_that_publishes_on_change_is_named_even_when_the_state_stays(self):
        local = Probe(own=Status.ONLINE, incident=False).preview(reading(True, NEW), platform="esphome", state_entity=NEW)
        self.assertEqual(local, {"push": "local", "integration": "esphome"})
        cloud = Probe().preview(reading(True, NEW), platform="tuya", state_entity=NEW)
        self.assertEqual(cloud, {"push": "cloud", "integration": "tuya", "before": "offline", "after": "online", "reason": "reachable", "incident": "closes"})
        # A polled source, a source read as Uptime Kuma or MQTT, and the source already in place are not named.
        self.assertEqual(Probe(own=Status.ONLINE, incident=False).preview(reading(True, NEW), state_entity=NEW), {})
        kuma = Probe(own=Status.ONLINE, incident=False).preview(reading(True, NEW), platform="esphome", state_entity=NEW, state_source="uptime_kuma")
        self.assertNotIn("push", kuma)
        self.assertEqual(Probe(own=Status.ONLINE, incident=False).preview(reading(True), platform="esphome", strict=True), {})

    def test_a_paused_supervision_announces_the_state_and_no_incident(self):
        """Saving reads the equipment again during a pause too; no incident opens or ends before it is over."""
        probe = Probe()
        probe.paused_since = 900.0
        # An ignored record keeps its incident until supervision resumes: no closure is promised.
        self.assertEqual(probe.preview(hidden=True), {})
        self.assertEqual(probe.preview(reading(True, NEW), platform="esphome", state_entity=NEW),
                         {"push": "local", "integration": "esphome", "before": "offline", "after": "online", "reason": "reachable"})
        self.assertEqual(probe.preview(reading(False), importance="ignored"), {}, "observed from now on, the state stays")
        absent = Probe(own=Status.ONLINE, incident=False)
        absent.paused_since = 900.0
        self.assertEqual(absent.preview(reading(False, NEW), state_entity=NEW), {"before": "online", "after": "offline", "reason": "no_response"})

    def test_a_declared_switch_off_holds_until_an_answer_after_it(self):
        probe = Probe(own=Status.POWERED_OFF, incident=False)
        probe.switched_off = {UUID(DEVICE): 2000.0}
        # The answer is older than the declaration: the equipment stays switched off on purpose.
        self.assertEqual(probe.preview(reading(True, NEW), state_entity=NEW), {})

    def test_a_tracking_applied_to_a_selection_names_the_incidents_it_ends_or_opens(self):
        other = str(UUID(int=3))
        both = [*records(), {"node_id": other, "name": "Synthetic lamp", "parent_id": ROOT}]

        def probe(incident=True, **device):
            found = Probe(incident=incident, **device)
            found.topology = parse_nodes([*records(**device), both[2]])
            found.health[UUID(other)] = Health(own=Status.ONLINE, effective=Status.ONLINE, reason="reachable")
            return found

        def tree(**device):
            return parse_nodes([*records(**device), both[2]])

        chosen = [UUID(DEVICE), UUID(other)]
        with patch.object(setting_preview.dt_util, "utcnow", return_value=SimpleNamespace(timestamp=lambda: 1100.0)):
            held = probe()
            before = (dict(held.health), dict(held.incidents))
            # Observed from now on: the incident of the one that does not answer ends; the other had none.
            self.assertEqual(held.preview_tracking(tree(importance="ignored"), chosen), {"closes": [DEVICE], "opens": []})
            self.assertEqual((held.health, held.incidents), before, "a preview changes nothing the runtime holds")
            # Supervised again while it does not answer: its incident opens at once.
            watched = probe(incident=False, importance="ignored")
            self.assertEqual(watched.preview_tracking(tree(), chosen), {"closes": [], "opens": [DEVICE]})
            # Ignored: the record leaves the tree with its incident.
            self.assertEqual(probe().preview_tracking(parse_nodes([records()[0], both[2]]), chosen), {"closes": [DEVICE], "opens": []})
            # The tracking already in place, or a paused supervision: nothing to tell.
            self.assertEqual(probe().preview_tracking(tree(), chosen), {"closes": [], "opens": []})
            paused = probe()
            paused.paused_since = 900.0
            self.assertEqual(paused.preview_tracking(tree(importance="ignored"), chosen), {"closes": [], "opens": []})

    def test_an_unknown_equipment_announces_nothing(self):
        probe = Probe()
        self.assertEqual(probe.preview_setting(probe.topology, UUID(int=9)), {})


class RecordTests(unittest.TestCase):
    def test_a_setting_replaces_the_fields_it_names_and_removes_the_emptied_ones(self):
        record = {"node_id": DEVICE, "name": "Synthetic screen", "state_entity": OLD, "sleepy": True, "strict": True,
                  "connectivity_max_age": 600, "importance": "critical"}
        saved = with_setting(record, {"state_entity": NEW, "sleepy": False, "connectivity_max_age": None, "kuma_mode": ""})
        self.assertEqual(saved, {"node_id": DEVICE, "name": "Synthetic screen", "state_entity": NEW, "strict": True, "importance": "critical"})
        self.assertEqual(with_setting(record, {"tracking": "observe"})["importance"], "ignored")
        self.assertTrue(with_setting(record, {"tracking": "ignore"})["inventory_hidden"])
        back = with_setting({**record, "importance": "ignored", "inventory_hidden": True}, {"tracking": "supervise"})
        self.assertEqual((back["importance"], "inventory_hidden" in back), ("normal", False))
        self.assertEqual(record["state_entity"], OLD)

    def test_the_command_previews_a_valid_record_and_says_nothing_of_an_invalid_one(self):
        runtime = MagicMock()
        runtime.preview_setting.return_value = {"before": "offline", "after": "online"}
        entry = SimpleNamespace(state=ConfigEntryState.LOADED, runtime_data=runtime, data={"nodes": records()}, options={})
        hass, connection = MagicMock(), MagicMock()
        hass.config_entries.async_entries.return_value = [entry]
        connection.user.is_admin = True
        handler = commands.setting_preview.__wrapped__
        handler(hass, connection, {"id": 1, "node_id": DEVICE, "changes": {"state_entity": NEW, "sleepy": True}})
        connection.send_result.assert_called_once_with(1, {"before": "offline", "after": "online"})
        topology, node_id = runtime.preview_setting.call_args.args
        self.assertEqual((topology.nodes[node_id].state_entity, topology.nodes[node_id].sleepy, node_id), (NEW, True, UUID(DEVICE)))
        self.assertEqual(entry.data["nodes"], records(), "a preview saves nothing")
        # Answers that do not make a valid record yet: the form will say so when it is saved.
        handler(hass, connection, {"id": 2, "node_id": DEVICE, "changes": {"state_source": "nothing"}})
        connection.send_result.assert_called_with(2, {})
        runtime.preview_setting.assert_called_once()
        handler(hass, connection, {"id": 3, "node_id": str(UUID(int=9)), "changes": {"sleepy": True}})
        self.assertEqual(connection.send_error.call_args.args[:2], (3, "not_found"))
        # A selection: the tree is built with the tracking applied to the chosen records only.
        runtime.preview_tracking.return_value = {"closes": [DEVICE], "opens": []}
        bulk = commands.tracking_preview.__wrapped__
        bulk(hass, connection, {"id": 5, "node_ids": [DEVICE], "tracking": "observe"})
        connection.send_result.assert_called_with(5, {"closes": [DEVICE], "opens": []})
        topology, chosen = runtime.preview_tracking.call_args.args
        self.assertEqual((topology.nodes[UUID(DEVICE)].importance, topology.nodes[UUID(ROOT)].importance, chosen),
                         ("ignored", "normal", [UUID(DEVICE)]))
        # Ignoring the router others hang from is refused by the apply: nothing is announced.
        bulk(hass, connection, {"id": 6, "node_ids": [ROOT], "tracking": "ignore"})
        connection.send_result.assert_called_with(6, {"closes": [], "opens": []})
        self.assertEqual(entry.data["nodes"], records())
        for refused in ({"node_ids": [], "tracking": "observe"}, {"node_ids": [DEVICE], "tracking": "sometimes"}):
            with self.subTest(refused=refused), self.assertRaises(vol.Invalid):
                commands.tracking_preview._ws_schema({"id": 7, "type": "ha_network_center/tracking_preview", **refused})
        schema = commands.setting_preview._ws_schema
        self.assertEqual(schema({"id": 4, "type": "ha_network_center/setting_preview", "node_id": DEVICE,
                                 "changes": {"tracking": "observe", "sleepy": True}})["changes"], {"tracking": "observe", "sleepy": True})
        for changes in ({}, {"name": "x"}, {"connectivity_max_age": 604801}, {"state_entity": "x" * 256}, {"tracking": "sometimes"}):
            with self.subTest(changes=changes), self.assertRaises(vol.Invalid):
                schema({"id": 4, "type": "ha_network_center/setting_preview", "node_id": DEVICE, "changes": changes})

