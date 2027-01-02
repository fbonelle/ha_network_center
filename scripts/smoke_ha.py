"""Exercise config flow, local assets and the actual HA WebSocket server."""

import asyncio
import json
import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta
import os
import runpy
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time
from ipaddress import IPv4Network
from unittest import TestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4
from zipfile import ZipFile

import aiohttp
import probatio

from homeassistant import loader
from homeassistant.auth.const import GROUP_ID_USER
from homeassistant.bootstrap import async_from_config_dict
from homeassistant.components.persistent_notification import SIGNAL_PERSISTENT_NOTIFICATIONS_UPDATED
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.components.frontend import DATA_PANELS, async_panel_exists
from homeassistant.components.repairs import repairs_flow_manager
from homeassistant.const import __version__
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar, floor_registry as fr, label_registry as lr
from homeassistant.helpers import config_validation as cv, device_registry as dr, entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util

DOMAIN = "ha_network_center"
# An automation of Home Assistant that reads this entity of Network Center, in a template: its removal names it.
USED_ENTITY = "binary_sensor.ha_network_center_synthetic_device_connectivity"
NIGHT = {"id": "synthetic", "alias": "Synthetic night", "triggers": [{"trigger": "event", "event_type": "synthetic_night"}],
         "actions": [{"event": "synthetic", "event_data": {"state": "{{ states('" + USED_ENTITY + "') }}"}}]}


# The equipment steps sit in their own submenu of the integration options.
# Fields the equipment form may leave out, depending on the record it edits.
WITHHELD_FIELDS = frozenset({"ssid_entity", "usual_ssid", "bssid_entity", "access_point_unknown",
                             "importance", "absence_alert_minutes", "absence_notify_recovery", "absence_notify_target"})
EQUIPMENT_STEPS = {"add_node", "detect_trackers", "dhcp_preview", "discover", "discovery_exclusions",
                   "choose_node", "observer", "remove_node"}


def menu_path(step):
    """The submenus to open before a step of the integration options."""
    return ("equipment",) if step in EQUIPMENT_STEPS else ()


def form_fields(form):
    """The field markers of a form, those of its sections included."""
    for marker, value in form["data_schema"].schema.items():
        if hasattr(value, "options") and hasattr(getattr(value, "schema", None), "schema"):
            yield from value.schema.schema
        else:
            yield marker


class SectionedOptions:
    """The options flow manager, answering the sectioned equipment form with flat values.

    The smoke journeys write a record as it is stored; the form groups its fields by
    section, so each value goes to the section that holds it. A value no section holds
    is an error of the journey, not something to drop. A delay the record keeps in seconds
    is sent as the form's duration field sends it.
    """

    def __init__(self, manager):
        self.manager = manager

    def __getattr__(self, name):
        return getattr(self.manager, name)

    async def async_configure(self, flow_id, user_input=None):
        progress = self.manager.async_get(flow_id)
        if user_input is not None and progress.get("step_id") == "node":
            form = self.manager._progress[flow_id].cur_step
            sections = {str(marker): {str(field) for field in value.schema.schema}
                        for marker, value in form["data_schema"].schema.items()}
            nested = {name: {} for name in sections}
            for key, value in user_input.items():
                name = next((name for name, fields in sections.items() if key in fields), None)
                # A stored record sent back whole names the Wi-Fi client and alert fields that
                # the form leaves out for a switch, a wired record or an observed one.
                if name is None and key in WITHHELD_FIELDS:
                    continue
                assert name is not None, f"No section holds {key}"
                nested[name][key] = value
            from custom_components.ha_network_center.forms.equipment_form import DURATION_FIELDS
            from custom_components.ha_network_center.forms.flow_base import with_durations
            user_input = {name: with_durations(values, DURATION_FIELDS) for name, values in nested.items()}
        return await self.manager.async_configure(flow_id, user_input)


async def verify_placements(ws, entry, device_id):
    """Exercise the authenticated preview and apply API on a synthetic graph."""
    sequence = 22

    async def request(command, **fields):
        nonlocal sequence
        sequence += 1
        await ws.send_json({"id": sequence, "type": "ha_network_center/" + command, **fields})
        return await ws.receive_json()

    def place(records):
        """Sets the stored records as a fixture: no command replaces the whole tree, an administrator imports a document."""
        from custom_components.ha_network_center.model.topology import parse_nodes
        entry.runtime_data.hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": records})
        entry.runtime_data.update_topology(parse_nodes(records), entry.runtime_data.observer_id)

    original = entry.data["nodes"]
    router = {**original[0], "node_type":"router"}
    target = router["node_id"]
    client = "00000000-0000-0000-0000-000000000035"
    records = [router, {"node_id":client, "name":"Sample client", "ip":"192.0.2.35", "device_id":device_id}]
    place(records)
    # Discover an equipment, associate with an existing node and materialize optional entities.
    unbound = [router, {k: v for k, v in records[1].items() if k != "device_id"}]
    place(unbound)
    inventory = (await request("network_inventory", scan=True))["result"]
    assert inventory["scan_status"]["last"] and inventory["scan_status"]["changes"] == 0
    report = (await request("inventory_report"))["result"]
    assert report["changes"] is None and report["to_at"] and target in report["inventory"]
    identity = (await request("inventory_identity", key=target))["result"]
    assert any(f["value"] == "router" and f["source"] == "topology" for f in identity["facts"])
    assert (await request("inventory_identity", key="gone"))["error"]["code"] == "not_found"
    assert (await request("inventory_report", review={"id": "0"*64, "recognized": True}))["error"]["code"] == "stale"
    change = {"key": device_id, "target": client, "policy": "observe",
              "publish": ["presence", "access_point", "band"], "token": inventory["token"]}
    response = await request("network_inventory", decision=change)
    assert response["success"], response
    runtime = entry.runtime_data
    await runtime.node_entities.wait()
    states = runtime.hass.states
    registry = er.async_get(runtime.hass)
    tracker = registry.async_get_entity_id("device_tracker", DOMAIN, f"{entry.entry_id}_{client}_presence")
    assert tracker and states.get(tracker).state == "unknown"
    for role in ("band", "access_point"):
        assert registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{client}_{role}")
    assert (await request("network_inventory", decision=change))["error"]["code"] == "inventory_changed"
    for policy in ("ignore", "supervise"):
        inventory = (await request("network_inventory"))["result"]
        change = {"key": client, "policy": policy, "publish": [], "token": inventory["token"]}
        response = await request("network_inventory", decision=change)
        assert response["success"], response
        assert next(row for row in response["result"]["rows"] if row["node"] == client)["policy"] == policy
        await runtime.node_entities.wait()
        assert (UUID(client) in runtime.topology.nodes) == (policy == "supervise")
        assert not registry.async_get(tracker)
    query = {"text":"02:00:00:00:00:01 192.0.2.35", "target":target, "mode":"network"}
    first = (await request("place_clients", **query))["result"]
    assert first["rows"][0]["node"] == client
    assert (await request("place_clients", **query, selected=[target], confirmation=first["confirmation"]))["error"]["code"] == "invalid_placement"
    assert (await request("place_clients", **query, selected=[client], confirmation=first["confirmation"]))["success"]
    record = entry.data["nodes"][1]
    assert record["assigned_router_id"] == target and not record.get("parent_id")
    assert entry.runtime_data.get_snapshot()["nodes"][1]["network_router_id"] == target
    assert (await request("place_clients", **query, selected=[client], confirmation=first["confirmation"]))["error"]["code"] == "revision_conflict"
    assert (await request("place_clients", **query))["result"]["rows"][0]["status"] == "unchanged"
    manual = {"node":client, "target":target, "mode":"wifi"}
    second = (await request("place_clients", **manual))["result"]
    assert second["rows"][0]["before_mode"] == "network"
    assert (await request("place_clients", **manual, selected=[client], confirmation=second["confirmation"]))["success"]
    assert entry.data["nodes"][1]["parent_id"] == target and entry.data["nodes"][1]["link"] == "wifi"
    assert (await request("place_clients", node=target, target=client, mode="wired"))["result"]["rows"][0]["status"] == "invalid"
    # Before a setting is saved, the panel is told what it would do, from the evidence at hand; nothing is written.
    runtime.hass.states.async_set("binary_sensor.synthetic_preview", "on", {"device_class": "connectivity"})
    await runtime.hass.async_block_till_done()
    stored, held = entry.data["nodes"], dict(runtime.health)
    assert runtime.health[UUID(client)].own.value == "unknown"
    told = (await request("setting_preview", node_id=client, changes={"state_entity": "binary_sensor.synthetic_preview"}))["result"]
    assert told == {"before": "unknown", "after": "online", "reason": "reachable"}, told
    assert entry.data["nodes"] is stored and runtime.health == held
    assert (await request("setting_preview", node_id=client, changes={"network_max_age": 600}))["result"] == {}
    assert (await request("tracking_preview", node_ids=[client, target], tracking="observe"))["result"] == {"closes": [], "opens": []}
    assert not (await request("tracking_preview", node_ids=[], tracking="observe"))["success"]
    assert (await request("setting_preview", node_id=client, changes={"state_source": "nothing"}))["result"] == {}
    assert (await request("setting_preview", node_id=str(uuid4()), changes={"sleepy": True}))["error"]["code"] == "not_found"
    assert not (await request("setting_preview", node_id=client, changes={"name": "Other"}))["success"]
    place(original)
    # Preview a configured-record merge and exercise the stale confirmation guard.
    shadow = {"node_id": client, "name": "Duplicate fixture", "service_entities": ["sensor.fixture_service"]}
    place([*original, shadow])
    merge = {"keep": target, "remove": client}
    plan = (await request("merge_equipment", **merge))["result"]
    assert plan["ready"] and "sensor.fixture_service" in plan["services"]
    assert not (await request("merge_equipment", **merge, confirmation="stale"))["success"]
    await runtime.node_entities.wait()
    plan = (await request("merge_equipment", **merge))["result"]
    assert (await request("merge_equipment", **merge, confirmation=plan["token"]))["success"]
    assert (await request("network_inventory"))["result"]["aliases"][client] == target
    place(original)
    # Independent provider switches, exercised through the real HA command schema.
    for enabled in (False, True):
        reply = await request("network_sources", change={"key": "arp", "enabled": enabled})
        assert reply["success"], reply
        rows = {r["key"]: r for r in reply["result"]}
        assert rows["arp"]["enabled"] == enabled and rows["oui"]["enabled"]
    assert not (await request("network_sources", change={"key": "bogus", "enabled": False}))["success"]
    # The Administration animation switch is stored in the options and published at once.
    assert (await request("set_display", animations=False))["result"] == {"animations": False, "appearance": "integration"}
    await entry.runtime_data.hass.async_block_till_done()
    assert entry.options["status_animations"] is False
    assert entry.runtime_data.get_snapshot()["display"] == {"animations": False, "appearance": "integration"}
    assert (await request("set_display", animations=True, appearance="home_assistant"))["success"]
    await entry.runtime_data.hass.async_block_till_done()
    assert entry.runtime_data.get_snapshot()["display"] == {"animations": True, "appearance": "home_assistant"}
    assert not (await request("set_display", appearance="neon"))["success"]
    assert (await request("set_display", appearance="integration"))["success"]
    # The panel and the native entities must agree even when supervision is suspended.
    for key, enabled in (("supervision_enabled", False), ("discovery_events", True),
                         ("discovery_events", False), ("supervision_enabled", True)):
        previous = runtime.get_snapshot()["network_controls"]
        assert (await request("set_network_control", key=key, enabled=enabled))["success"]
        await runtime.hass.async_block_till_done()
        assert runtime.get_snapshot()["network_controls"] == {**previous, key: enabled}
        entity_id = registry.async_get_entity_id("switch", DOMAIN, f"{entry.entry_id}_{key}")
        assert states.get(entity_id).state == ("on" if enabled else "off")
    for selected, step in ((target, "node"), ("wan", "wan"), ("observer", "observer"), ("alert_rules", "alert_rules")):
        response = await request("open_equipment_options", target=selected)
        assert response["success"], response
        flow_id = response["result"]
        form = await runtime.hass.config_entries.options.async_configure(flow_id)
        assert form["step_id"] == step
        if selected == "alert_rules":
            form = await runtime.hass.config_entries.options.async_configure(flow_id, {"scope": "device:" + target})
            assert form["step_id"] == "edit_alert_rule"
            # A rule to create says what it is about, proposes a delay that alerts and offers nothing to remove.
            asked = {str(field): field for field in form["data_schema"].schema}
            assert "remove" not in asked and asked["minutes"].description == {"suggested_value": 5}
            assert form["description_placeholders"] == {"scope": "Equipment · " + runtime.topology.nodes[UUID(target)].name, "covered": "1"}, form["description_placeholders"]
            values = {"minutes": 12, "connected": True, "recovery": False, "digest": True}
            form = await runtime.hass.config_entries.options.async_configure(flow_id, {**values, "quiet_start": "22:00:00"})
            assert form["errors"]["base"] == "invalid_rule_hours"
            result = await runtime.hass.config_entries.options.async_configure(flow_id, values)
            assert result["type"] == "create_entry"
            assert entry.options["alert_rules"]["device:" + target]["minutes"] == 12
            await runtime.hass.async_block_till_done()
            runtime.hass.config_entries.async_update_entry(entry, options={key: value for key, value in entry.options.items()
                if key != "alert_rules"})
            await runtime.hass.async_block_till_done()
            continue
        runtime.hass.config_entries.options.async_abort(flow_id)
    assert (await request("set_network_control", key="supervision_enabled", enabled=False))["success"]
    states.async_set("notify.synthetic", "unknown")
    # Configuration › Supervision and alerts: a test send is recorded as the last delivery.
    tested = (await request("test_notification", entity_id="notify.synthetic", message="Synthetic test"))["result"]
    assert tested["delivered"] is True and tested["last"]["outcome"] == "delivered" and tested["last"]["purpose"] == "test"
    assert (await request("delivery_status"))["result"]["last"] == tested["last"]
    assert (await request("test_notification", entity_id="notify.missing", message="Synthetic test"))["error"]["code"] == "not_found"
    # Every recipient in one test: one answer each, apart from the automatic sends.
    both = (await request("test_notification", entity_ids=["notify.missing", "notify.synthetic"], message="Synthetic test"))["result"]["test"]
    assert both["results"] == {"notify.missing": "unavailable", "notify.synthetic": "delivered"}, both
    status = (await request("delivery_status"))["result"]
    assert status["test"] == both and status["last"]["outcome"] == "unavailable" and "automatic" in status
    assert (await request("test_notification", message="Synthetic test"))["error"]["code"] == "not_found"
    assert (await request("set_discovery_setting", setting="recipient", entity_id="notify.synthetic", enabled=True))["success"]
    assert (await request("set_discovery_setting", setting="virtual_neighbors", enabled=True))["success"]
    await runtime.hass.async_block_till_done()
    assert runtime.get_snapshot()["discovery_settings"] == {"targets":["notify.synthetic"], "virtual_neighbors":True}
    assert not (await request("set_discovery_setting", setting="recipient", entity_id="notify.missing", enabled=True))["success"]
    states.async_remove("notify.synthetic")
    assert (await request("set_discovery_setting", setting="recipient", entity_id="notify.synthetic", enabled=False))["success"]
    assert (await request("set_discovery_setting", setting="virtual_neighbors", enabled=False))["success"]
    assert (await request("set_network_control", key="supervision_enabled", enabled=True))["success"]
    # Configuration › Supervision: shared settings stored in the options and published at once.
    settings = {"failure_grace_seconds": 300, "connectivity_max_age_default": 120,
                "incident_retention_days": 90, "incident_history_limit": 1000}
    assert (await request("set_supervision", **settings))["result"] == settings
    await entry.runtime_data.hass.async_block_till_done()
    # A client that predates the to-do delay leaves it at its default.
    assert entry.runtime_data.get_snapshot()["supervision"] == {**settings, "stale_fault_days": 3, "address_sweep_minutes": 5,
                                                                "probe_interval_hours": 24}
    assert (await request("set_supervision", **settings, stale_fault_days=5))["result"] == {**settings, "stale_fault_days": 5}
    await entry.runtime_data.hass.async_block_till_done()
    assert entry.runtime_data.get_snapshot()["supervision"]["stale_fault_days"] == 5
    # The interrogation cycle: an interval and an hour, published at once, and a request by hand that starts a reading.
    assert (await request("set_supervision", **settings, probe_interval_hours=6, probe_start_hour=3))["success"]
    await entry.runtime_data.hass.async_block_till_done()
    cycle = entry.runtime_data.get_snapshot()["probe_cycle"]
    assert (cycle["interval_hours"], cycle["start_hour"], cycle["next"] is not None) == (6, 3, True), cycle
    assert (await request("set_supervision", **settings, probe_interval_hours=24, probe_start_hour=None))["success"]
    await entry.runtime_data.hass.async_block_till_done()
    assert "probe_start_hour" not in entry.options and entry.runtime_data.get_snapshot()["probe_cycle"]["start_hour"] is None
    assert (await request("interrogate_now"))["result"] == {"requested": True}
    await entry.runtime_data.hass.async_block_till_done()
    assert entry.runtime_data.journal.max_resolved == 1000
    # Lowering the retention says first what it would remove from the incident history.
    preview = (await request("retention_preview", incident_retention_days=1, incident_history_limit=50))["result"]
    assert preview == {"removed": entry.runtime_data.journal.would_remove(time(), 1, 50), "kept": len(entry.runtime_data.journal.resolved)}
    # Configuration › Thresholds: read with defaults and ranges, saved all or none, published at once.
    read = (await request("thresholds"))["result"]
    assert read["values"]["signal_good_dbm"] == -60 and read["catalogue"]["signal_good_dbm"]["min"] == -90
    saved = (await request("set_thresholds", values={"signal_good_dbm": -55, "burst_min_clients": 4},
                           previous={"signal_good_dbm": -60, "burst_min_clients": 3}))["result"]
    assert saved["values"]["signal_good_dbm"] == -55
    await entry.runtime_data.hass.async_block_till_done()
    assert entry.options["thresholds"] == {"signal_good_dbm": -55, "burst_min_clients": 4}
    assert entry.runtime_data.get_snapshot()["thresholds"]["burst_min_clients"] == 4
    assert entry.runtime_data.attachments.limits["burst_min_clients"] == 4
    refused = await request("set_thresholds", values={"signal_good_dbm": -75}, previous={"signal_good_dbm": -55})
    assert refused["error"] == {"code": "invalid_thresholds", "message": "order:signal_fair_dbm:signal_good_dbm"}
    stale = await request("set_thresholds", values={"signal_good_dbm": -50}, previous={"signal_good_dbm": -60})
    assert stale["error"]["code"] == "settings_changed"
    assert (await request("set_thresholds", values={"signal_good_dbm": None, "burst_min_clients": None},
                          previous={"signal_good_dbm": -55, "burst_min_clients": 4}))["success"]
    await entry.runtime_data.hass.async_block_till_done()
    assert entry.options["thresholds"] == {} and entry.runtime_data.get_snapshot()["thresholds"]["signal_good_dbm"] == -60
    # A refused Wi-Fi proposal is kept with its record and withdrawn on request.
    some_node = next(iter(entry.runtime_data.topology.nodes))
    assert (await request("refuse_wifi_proposal", node_id=str(some_node), ssid="Synthetic guests", refused=True))["success"]
    await entry.runtime_data.hass.async_block_till_done()
    assert entry.runtime_data.get_snapshot()["wifi_refusals"] == [{"node_id": str(some_node), "ssid": "Synthetic guests"}]
    assert (await request("refuse_wifi_proposal", node_id=str(some_node), ssid="Synthetic guests", refused=False))["success"]
    await entry.runtime_data.hass.async_block_till_done()
    assert entry.runtime_data.get_snapshot()["wifi_refusals"] == []
    await verify_addresses(request, entry, client)


async def verify_alert_settings(request, hass, entry):
    """The common alert settings: what is told without a rule, to whom and when, each saved on its own."""
    runtime = entry.runtime_data
    settings = runtime.get_snapshot()["alert_settings"]
    assert settings["outage"] and settings["internet"] and settings["targets"] == [] and settings["quiet_start"] is None, settings
    assert (await request("set_alerts", targets=["notify.absent_recipient"]))["error"]["code"] == "unknown_recipient"
    assert (await request("set_alerts", quiet=["22:00", "22:00"]))["error"]["code"] == "invalid_format"
    hass.states.async_set("notify.synthetic_phone", "unknown")
    saved = await request("set_alerts", targets=["notify.synthetic_phone"], quiet=["22:00", "07:00"], outage_minutes=7)
    assert saved["result"]["targets"] == ["notify.synthetic_phone"] and saved["result"]["outage_minutes"] == 7, saved
    await hass.async_block_till_done()
    assert runtime.get_snapshot()["alert_settings"]["quiet_end"] == "07:00"
    # One recipient added, another one taken out before the first change was even published: both hold.
    hass.states.async_set("notify.synthetic_mail", "unknown")
    await request("set_alerts", recipient={"entity_id": "notify.synthetic_mail", "chosen": True})
    saved = await request("set_alerts", recipient={"entity_id": "notify.synthetic_phone", "chosen": False})
    assert saved["result"]["targets"] == ["notify.synthetic_mail"], saved
    await hass.async_block_till_done()
    assert runtime.get_snapshot()["alert_settings"]["targets"] == ["notify.synthetic_mail"]
    hass.states.async_remove("notify.synthetic_mail")
    await request("set_alerts", targets=[], quiet=None, outage_minutes=5)
    await hass.async_block_till_done()
    assert not any(key.startswith(("alert_", "outage_")) and key != "alert_rules" for key in entry.options), entry.options
    hass.states.async_remove("notify.synthetic_phone")


async def verify_associations(request, hass, entry):
    """A new device joined to an equipment: undone at once, then joined again and taken apart, both giving everything back."""
    from custom_components.ha_network_center.model.topology import parse_nodes
    registry, entities = dr.async_get(hass), er.async_get(hass)
    before, reviews = [dict(record) for record in entry.data["nodes"]], entry.options.get("inventory_report_reviews")
    own, other = (registry.async_get_or_create(config_entry_id=entry.entry_id, name=name, connections={("mac", mac)})
                  for name, mac in (("tablet-synthetic", "02:00:00:00:02:01"), ("dock-synthetic", "02:00:00:00:02:02")))
    trackers = [entities.async_get_or_create("device_tracker", "nmap_tracker", device.id, device_id=device.id).entity_id for device in (own, other)]
    tablet = {"node_id": "00000000-0000-4000-8000-0000000000ad", "name": "Tablet of Synthetic", "is_root": True, "mac_addresses": ["02:00:00:00:02:01"], "device_id": own.id}
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": [*before, tablet]})
    entry.runtime_data.update_topology(parse_nodes(entry.data["nodes"]), entry.runtime_data.observer_id)

    def record():
        return {key: value for key, value in next(item for item in entry.data["nodes"] if item["node_id"] == tablet["node_id"]).items() if key != "yaml_key"}

    async def listed(**message):
        return (await request("network_inventory", **message))["result"]

    async def join():
        read = await listed()
        return await listed(decision={"key": other.id, "token": read["token"], "policy": "observe", "publish": [], "target": tablet["node_id"]})

    alone, joined = record(), await join()
    assert record()["mac_addresses"] == ["02:00:00:00:02:01", "02:00:00:00:02:02"] and other.id not in {row["key"] for row in joined["rows"]}
    assert (await request("undo_inventory_answer", token=joined["undo"]))["success"] and record() == alone, record()
    assert (await request("undo_inventory_answer", token=joined["undo"]))["error"]["code"] == "not_found"
    joined = await join()
    row = next(row for row in joined["rows"] if row["node"] == tablet["node_id"])
    assert row["gathered"] == [{"kind": "report", "macs": ["02:00:00:00:02:02"], "keys": [other.id], "by_hand": True, "name": "dock-synthetic"}], row
    refused = await request("separate_device", node_id=tablet["node_id"], mac_addresses=["02:00:00:00:02:02"], token="stale")
    assert refused["error"]["code"] == "inventory_changed"
    apart = await request("separate_device", node_id=tablet["node_id"], mac_addresses=["02:00:00:00:02:02"], token=joined["token"])
    assert apart["success"] and record() == alone, record()
    rows = {row["key"]: row for row in (await listed())["rows"]}
    assert rows[other.id]["policy"] == "review" and not rows[other.id]["conflict"] and "gathered" not in rows[tablet["node_id"]]
    # Undone, the two are one again; then nothing of this is left.
    assert (await request("undo_inventory_answer", token=apart["result"]["undo"]))["success"]
    assert record()["mac_addresses"] == ["02:00:00:00:02:01", "02:00:00:00:02:02"]
    # A probable interface only the neighbour table saw, without a Home Assistant device, is attached by its owner's name.
    port, kept = "02:00:00:00:02:03", record()
    with patch("custom_components.ha_network_center.panel.inventory_commands.neighbor_reader", return_value=lambda: [(port, "192.0.2.93")]):
        read = await listed()
        assert next(row for row in read["rows"] if row["key"] == "mac:" + port)["device"] is None, read["rows"]
        attached = await listed(decision={"key": "mac:" + port, "token": read["token"], "owner": tablet["node_id"], "report_action": "attach"})
        assert "mac:" + port not in {row["key"] for row in attached["rows"]}
    assert record() == {**kept, "mac_addresses": [*kept["mac_addresses"], port]}, record()
    assert (await request("undo_inventory_answer", token=attached["undo"]))["success"] and record() == kept, record()
    for device, tracker in zip((own, other), trackers, strict=True):
        entities.async_remove(tracker)
        registry.async_remove_device(device.id)
    options = {key: value for key, value in entry.options.items() if key not in ("inventory_report_reviews", "known_refused")}
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": before}, options={**options, **({"inventory_report_reviews": reviews} if reviews else {})})
    entry.runtime_data.update_topology(parse_nodes(before), entry.runtime_data.observer_id)
    await hass.async_block_till_done()
    print("Associations verified: undone at once, or taken apart later, each giving everything back", flush=True)


async def verify_known_device(request, hass, entry):
    """A phone that made up another MAC address: proposed, taken by its equipment, its former address erased."""
    from custom_components.ha_network_center.model.topology import parse_nodes
    registry, entities = dr.async_get(hass), er.async_get(hass)
    before = [dict(record) for record in entry.data["nodes"]]
    devices = {mac: registry.async_get_or_create(config_entry_id=entry.entry_id, name="phone-synthetic", connections={("mac", mac)})
               for mac in ("02:00:00:00:01:01", "02:00:00:00:01:02")}
    old, new = devices.values()
    trackers = {}
    for device in (old, new):
        trackers[device.id] = entities.async_get_or_create("device_tracker", "nmap_tracker", device.id, device_id=device.id)
        hass.states.async_set(trackers[device.id].entity_id, "home" if device is new else "not_home", {"source_type": "router"})
    phone = {"node_id": "00000000-0000-4000-8000-0000000000aa", "name": "Phone of Synthetic", "is_root": True, "mac_addresses": ["02:00:00:00:01:01"],
             "device_id": old.id, "inventory_tracker": trackers[old.id].entity_id, "importance": "ignored"}
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": [*entry.data["nodes"], phone]})
    entry.runtime_data.update_topology(parse_nodes(entry.data["nodes"]), entry.runtime_data.observer_id)
    entry.runtime_data.address_monitor.nodes[phone["node_id"]] = {"hostname": "phone-synthetic", "seen_at": 5.0}
    rows = {row["key"]: row for row in (await request("network_inventory"))["result"]["rows"]}
    assert rows[new.id]["known_as"] == phone["node_id"] and rows[new.id]["known_seen_at"] == 5.0, rows[new.id]
    # What uses the entities of an equipment is named before its removal, templates included.
    assert any(item.entity_id == USED_ENTITY and before[0]["node_id"] in item.unique_id
               for item in er.async_entries_for_config_entry(entities, entry.entry_id))
    preview = (await request("removal_preview", node_ids=[before[0]["node_id"]]))["result"]
    assert preview["uses"].get("automations") == ["Synthetic night"], preview["uses"]
    assert (await request("known_device", key=new.id, node_id=phone["node_id"], same=True))["result"] == {}
    record = next(record for record in entry.data["nodes"] if record["node_id"] == phone["node_id"])
    assert record["mac_addresses"] == ["02:00:00:00:01:02"] and record["device_id"] == new.id, record
    assert record["inventory_tracker"] == trackers[new.id].entity_id
    rows = {row["key"] for row in (await request("network_inventory"))["result"]["rows"]}
    assert old.id not in rows and new.id not in rows, "the former address is not listed as a new device"
    hass.states.async_set(trackers[old.id].entity_id, "home", {"source_type": "router"})
    rows = {row["key"] for row in (await request("network_inventory"))["result"]["rows"]}
    assert old.id in rows, "seen again, it goes through the discovery"
    for device in (old, new):
        hass.states.async_remove(trackers[device.id].entity_id)
        entities.async_remove(trackers[device.id].entity_id)
        registry.async_remove_device(device.id)
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": before})
    entry.runtime_data.update_topology(parse_nodes(before), entry.runtime_data.observer_id)
    await hass.async_block_till_done()


async def verify_cleaned_client(request, hass, entry):
    """A router's integration tidies up a phone that is away: its record keeps everything, is told nothing, and finds it again."""
    from types import MappingProxyType

    from homeassistant.config_entries import ConfigEntry

    from custom_components.ha_network_center.model.topology import parse_nodes
    registry, entities, runtime = dr.async_get(hass), er.async_get(hass), entry.runtime_data
    before = [dict(record) for record in entry.data["nodes"]]
    box = ConfigEntry(data={}, discovery_keys=MappingProxyType({}), domain="asuswrt", entry_id="synthetic_box", minor_version=1, options={}, source="user",
                      subentries_data=None, title="Synthetic box", unique_id=None, version=1)
    hass.config_entries._entries[box.entry_id] = box

    def listed(name, mac, home=True):
        device = registry.async_get_or_create(config_entry_id=box.entry_id, name=name, connections={("mac", mac)})
        tracker = entities.async_get_or_create("device_tracker", "asuswrt", mac, config_entry=box, device_id=device.id, suggested_object_id=name)
        hass.states.async_set(tracker.entity_id, "home" if home else "not_home", {"source_type": "router", "mac": mac})
        return device.id, tracker.entity_id

    def tidied(device, tracker):
        entities.async_remove(tracker)
        hass.states.async_remove(tracker)
        registry.async_remove_device(device)

    async def settled():
        while runtime.registry_lifecycle.pending is not None and not runtime.registry_lifecycle.pending.done():
            await runtime.registry_lifecycle.pending
        await hass.async_block_till_done()
        runtime.refresh()

    router, key = "00000000-0000-4000-8000-0000000000ba", "00000000-0000-4000-8000-0000000000bb"
    device, tracker = listed("phone_away", "02:00:00:00:0b:01", home=False)
    other = listed("laptop_there", "02:00:00:00:0b:02")
    phone = {"node_id": key, "name": "Phone away", "mac_addresses": ["02:00:00:00:0b:01"], "device_id": device, "inventory_tracker": tracker,
             "router_tracker": tracker, "tracker_router_id": router, "importance": "observe_only"}
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": [
        *before, {"node_id": router, "name": "Synthetic box", "node_type": "router", "is_root": True}, phone]})
    runtime.update_topology(parse_nodes(entry.data["nodes"]), runtime.observer_id)
    await settled()

    def record():
        return {field: value for field, value in next(item for item in entry.data["nodes"] if item["node_id"] == key).items() if field != "yaml_key"}

    def told():
        snapshot = runtime.get_snapshot()
        row = next(node for node in snapshot["nodes"] if node["node_id"] == key)
        return row["network_router_id"], row["silent"]["cause"], snapshot["lost_sources"], snapshot["address_findings"].get("dead_links", [])

    kept, said = record(), told()
    assert said == (router, "away", [], []), said
    tidied(device, tracker)
    await settled()
    assert record() == kept and told() == said, (record(), told())
    # It comes back with the identifiers Home Assistant kept for it, and is read again at once.
    assert listed("phone_away", "02:00:00:00:0b:01") == (device, tracker)
    await settled()
    row = next(node for node in runtime.get_snapshot()["nodes"] if node["node_id"] == key)
    assert record() == kept and row["effective_status"] == "online" and "silent" not in row, row
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": before})
    runtime.update_topology(parse_nodes(before), runtime.observer_id)
    for client in ((device, tracker), other):
        tidied(*client)
    del hass.config_entries._entries[box.entry_id]
    await settled()
    print("Clients a router's integration tidied up verified: nothing lost, nothing told, found again", flush=True)


async def verify_router_says(request, hass, entry):
    """What a router's integration says of itself: the addresses it keeps, and the cable its access point lost."""
    from types import MappingProxyType

    from homeassistant.config_entries import ConfigEntry

    from custom_components.ha_network_center.model.topology import parse_nodes
    registry, entities, runtime = dr.async_get(hass), er.async_get(hass), entry.runtime_data
    before = [dict(record) for record in entry.data["nodes"]]
    mesh = ConfigEntry(data={}, discovery_keys=MappingProxyType({}), domain="tplink_router", entry_id="synthetic_mesh", minor_version=1, options={}, source="user",
                       subentries_data=None, title="Synthetic mesh", unique_id=None, version=1)
    hass.config_entries._entries[mesh.entry_id] = mesh
    device = registry.async_get_or_create(config_entry_id=mesh.entry_id, name="Synthetic mesh router", identifiers={("tplink_router", "synthetic")}).id
    sensor = entities.async_get_or_create("sensor", "tplink_router", "synthetic_reservations", config_entry=mesh, device_id=device, translation_key="dhcp_reservations").entity_id
    tracker = entities.async_get_or_create("device_tracker", "tplink_router", "synthetic_hall", config_entry=mesh, suggested_object_id="synthetic_hall").entity_id
    router, hall, nas, lamp = (f"00000000-0000-4000-8000-0000000000d{number}" for number in range(1, 5))
    macs = {nas: "02:00:00:00:0d:03", lamp: "02:00:00:00:0d:04"}
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": [
        *before, {"node_id": router, "name": "Synthetic mesh router", "node_type": "router", "is_root": True, "device_id": device, "ip": "10.77.0.1", "lan_subnets": "10.77.0.0/24"},
        {"node_id": hall, "name": "Synthetic mesh hall", "node_type": "access_point", "parent_id": router, "link": "wired", "speed_mbps": 1000,
         "router_tracker": tracker, "tracker_router_id": router},
        {"node_id": nas, "name": "Synthetic mesh NAS", "parent_id": router, "link": "wired", "ip": "10.77.0.20", "mac_addresses": [macs[nas]]},
        {"node_id": lamp, "name": "Synthetic mesh lamp", "parent_id": router, "link": "wired", "ip": "10.77.0.30", "mac_addresses": [macs[lamp]], "ip_assignment": "reserved"}]})
    runtime.update_topology(parse_nodes(entry.data["nodes"]), runtime.observer_id)

    def plan():
        return next(item for item in runtime.get_snapshot()["address_plans"] if item["node_id"] == router)

    async def read_addresses():
        await runtime.address_monitor.run()
        runtime.refresh()

    def row(key):
        return next(node for node in runtime.get_snapshot()["nodes"] if node["node_id"] == key)
    # Declared, as long as the integration gives no list.
    runtime.refresh()
    assert "reservations" not in plan() and row(lamp)["ip_assignment"] == "reserved" and "ip_assignment" not in row(nas), plan()
    hass.states.async_set(sensor, "2", {"reservations": [
        {"mac": macs[nas].upper().replace(":", "-"), "ip": "10.77.0.20", "hostname": "nas", "enabled": True},
        {"mac": "02-00-00-00-0D-99", "ip": "10.77.0.40", "hostname": "gone", "enabled": True}]})
    await read_addresses()
    found = plan()
    assert found["reservations"] == {"source": "tplink_router", "count": 2, "matched": 1} and found["kept"] == [{"ip": "10.77.0.40", "name": "gone"}], found
    assert found["findings"]["reservation_unknown"] == [{"ip": "10.77.0.40", "mac": "02:00:00:00:0d:99", "name": "gone"}], found
    assert found["findings"]["reservation_missing"] == [lamp] and "ip_assignment" not in row(lamp), found
    assert (row(nas)["ip_assignment"], row(nas)["ip_assignment_source"]) == ("reserved", "tplink_router"), row(nas)
    # The integration no longer answers: the list it gave stands, with its time, over a restart included.
    hass.states.async_set(sensor, "unavailable")
    await read_addresses()
    assert plan()["reservations"].keys() == {"source", "count", "matched", "at"} and row(nas)["ip_assignment"] == "reserved", plan()
    kept = dict(runtime.address_monitor.reservations)
    stored = json.loads(json.dumps(runtime.address_monitor.payload()))["reservations"]
    from custom_components.ha_network_center.addresses.router_reservations import decode_reservations
    assert {key: decode_reservations(raw) for key, raw in stored.items()} == kept, stored

    def seen(how, lived=0.0):
        """The router says how it sees its access point, ``lived`` seconds after the last time."""
        runtime.uplinks.candidate = {key: at - lived for key, at in runtime.uplinks.candidate.items()}
        hass.states.async_set(tracker, "home", {"source_type": "router", "is_main_router": False, "connection_type": how}, force_update=True)
        runtime.refresh()
        return row(hall)
    changes = er.async_get(hass).async_get_entity_id("event", "ha_network_center", f"{entry.entry_id}_network_changes")
    assert "uplink_lost_at" not in seen("wired") and "uplink_lost_at" not in seen("wireless")
    lost = seen("wireless", 601)
    assert "uplink_lost_at" in lost and "path_rate" not in seen("wireless"), lost
    await hass.async_block_till_done()
    told = hass.states.get(changes).attributes
    assert (told["event_type"], told["equipment_name"], told["sources"]) == ("uplink_lost", "Synthetic mesh hall", [tracker]), told
    assert [outage.what for outage in runtime.outages if outage.node == hall] == ["uplink"], runtime.outages
    seen("wired")
    assert "uplink_lost_at" not in seen("wired", 601) and seen("wired")["path_rate"]["mbps"] == 1000, row(hall)
    await hass.async_block_till_done()
    told = hass.states.get(changes).attributes
    assert told["event_type"] == "uplink_restored" and told["facts"]["since"] < dt_util.utcnow().timestamp(), told
    assert not [outage for outage in runtime.outages if outage.node == hall and outage.until is None], runtime.outages
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": before})
    runtime.update_topology(parse_nodes(before), runtime.observer_id)
    for entity_id in (sensor, tracker):
        entities.async_remove(entity_id)
        hass.states.async_remove(entity_id)
    registry.async_remove_device(device)
    del hass.config_entries._entries[mesh.entry_id]
    await runtime.address_monitor.run()
    assert runtime.address_monitor.reservations == {}
    await hass.async_block_till_done()
    await runtime.node_entities.wait()
    print("The addresses a router keeps and the cable its access point lost are read, told and forgotten", flush=True)


async def verify_addresses(request, entry, client):
    """Read the addresses on the real registries, with the sweep off then on, and rename a record."""
    from unittest.mock import AsyncMock, patch

    from custom_components.ha_network_center.addresses import monitor as addresses

    runtime = entry.runtime_data
    hass = runtime.hass
    monitor = runtime.address_monitor
    saved = (await request("set_supervision", failure_grace_seconds=300, connectivity_max_age_default=120,
                           incident_retention_days=90, incident_history_limit=1000, address_sweep_minutes=15))["result"]
    assert saved["address_sweep_minutes"] == 15
    await hass.async_block_till_done()
    assert runtime.get_snapshot()["supervision"]["address_sweep_minutes"] == 15 and monitor.minutes == 15
    assert runtime.get_snapshot()["network_controls"]["address_sweep"] is False
    # The datagrams themselves stay out of this test: only the choice of what to sweep is exercised.
    with patch.object(addresses, "resolve_addresses", AsyncMock(return_value=0)) as sent:
        await monitor.run()
        sent.assert_not_awaited()
        assert runtime.get_snapshot()["address_sweep"] == {"state": "off", "addresses": 0}
        # Turning the sweep on reads the addresses at once, without waiting for the period.
        with patch.object(monitor, "tick", AsyncMock()) as started:
            assert (await request("set_network_control", key="address_sweep", enabled=True))["success"]
            await hass.async_block_till_done(wait_background_tasks=True)
            started.assert_awaited_once()
        await monitor.run()
        swept = runtime.get_snapshot()["address_sweep"]
        assert swept["state"] in ("ok", "no_network", "too_large") and (swept["state"] == "ok") == bool(sent.await_count)
        # A sweep that ran says how many addresses answered and how many unknown devices it found.
        assert swept["state"] != "ok" or (0 <= swept["unknown"] <= swept["answered"] <= swept["addresses"])
        assert (await request("set_network_control", key="address_sweep", enabled=False))["success"]
        await hass.async_block_till_done()
    assert runtime.get_snapshot()["address_sweep"]["state"] == "off"
    # The reverse DNS probe is off until an administrator turns it on. Turned on, it reads the
    # addresses at once; with no anonymous equipment and no private name server it sends nothing.
    from custom_components.ha_network_center.probes import dns_names
    assert runtime.get_snapshot()["network_controls"]["reverse_dns"] is False
    assert runtime.get_snapshot()["reverse_dns"] == {"state": "off"}
    with patch.object(dns_names, "reverse_name", AsyncMock(return_value=(None, False))) as question, \
            patch.object(addresses, "resolve_addresses", AsyncMock(return_value=0)), \
            patch("custom_components.ha_network_center.sources.infrastructure.host_network", AsyncMock(return_value={})):
        with patch.object(monitor, "tick", AsyncMock()) as started:
            assert (await request("set_network_control", key="reverse_dns", enabled=True))["success"]
            await hass.async_block_till_done(wait_background_tasks=True)
            started.assert_awaited_once()
        await monitor.run()
        question.assert_not_awaited()
        assert runtime.get_snapshot()["reverse_dns"] == {"state": "unavailable"}
        assert (await request("set_network_control", key="reverse_dns", enabled=False))["success"]
        await hass.async_block_till_done()
        await monitor.run()
    assert runtime.get_snapshot()["reverse_dns"] == {"state": "off"}
    # The identification probes are off until an administrator turns them on. Turned on, one
    # reads the addresses at once and asks only devices at a private address of the host's own
    # networks: the remaining record has no address, so nothing is sent.
    assert runtime.get_snapshot()["identity_probes"] == {probe: {"state": "off"} for probe in ("mdns", "netbios", "snmp")}
    from custom_components.ha_network_center.addresses import probe_runner
    with patch.object(probe_runner, "mdns_name", AsyncMock(return_value=(None, False))) as question, \
            patch.object(addresses, "resolve_addresses", AsyncMock(return_value=0)):
        with patch.object(monitor, "tick", AsyncMock()) as started:
            assert (await request("set_network_control", key="probe_mdns", enabled=True))["success"]
            await hass.async_block_till_done(wait_background_tasks=True)
            started.assert_awaited_once()
        await monitor.run()
        question.assert_not_awaited()
        assert runtime.get_snapshot()["identity_probes"]["mdns"]["state"] in ("ok", "unavailable")
        assert (await request("set_network_control", key="probe_mdns", enabled=False))["success"]
        await hass.async_block_till_done()
        await monitor.run()
    assert runtime.get_snapshot()["identity_probes"]["mdns"] == {"state": "off"}
    # The remaining record has no address and no source reports one: nothing is invented.
    node_id = entry.data["nodes"][0]["node_id"]
    row = next(node for node in runtime.get_snapshot()["nodes"] if node["node_id"] == node_id)
    assert row["ip"] is None and "ip_source" not in row and "mac_addresses" not in row
    name = entry.data["nodes"][0]["name"]
    assert (await request("update_nodes", node_ids=[node_id], name="Renamed equipment"))["success"]
    assert entry.data["nodes"][0]["name"] == "Renamed equipment"
    assert (await request("update_nodes", node_ids=[node_id, client], name="Both"))["error"]["code"] == "invalid_format"
    assert (await request("update_nodes", node_ids=[node_id], name=name))["success"]
    # An unmanaged switch is declared without an address, and the declaration is withdrawn the same way.
    assert (await request("update_nodes", node_ids=[node_id], unmanaged=True))["success"]
    assert entry.data["nodes"][0]["unmanaged"] is True
    assert (await request("update_nodes", node_ids=[node_id], unmanaged=False))["success"]
    # Radios are declared on a radio equipment only, against the radios the window was opened with.
    declared = [{"band_ghz": 5, "standard": "wifi6", "max_rate_mbps": 2402,
                 "networks": [{"ssid": "Synthetic", "bssid": "02:00:00:00:77:05", "purpose": "main"}]}]
    assert (await request("set_wifi_radios", node_id=client, radios=declared, previous=[]))["error"]["code"] == "not_found"
    kind = entry.data["nodes"][0].get("node_type")
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": [
        {**entry.data["nodes"][0], "node_type": "access_point"}, *entry.data["nodes"][1:]]})
    await hass.async_block_till_done()
    assert (await request("set_wifi_radios", node_id=node_id, radios=declared, previous=declared))["error"]["code"] == "settings_changed"
    refused = [{"band_ghz": 6, "standard": "wifi5", "networks": []}]
    assert (await request("set_wifi_radios", node_id=node_id, radios=refused, previous=[]))["error"]["code"] == "invalid_radios"
    assert (await request("set_wifi_radios", node_id=node_id, radios=declared, previous=[], mesh_role="standalone"))["success"]
    await hass.async_block_till_done()
    row = next(node for node in entry.runtime_data.get_snapshot()["nodes"] if node["node_id"] == node_id)
    assert row["wifi_radios"] == declared and row["mesh_role"] == "standalone", row
    # What a network is for is said once: it leaves the radios, reaches the snapshot, comes back from an export, and an undo gives the radios their word again.
    network = next(item for item in entry.runtime_data.get_snapshot()["wifi_networks"] if item["ssid"] == "Synthetic")
    assert network["state"] == "agreed" and network["purpose"] == "main", network
    said = {"router_id": network["router_id"], "ssid": "Synthetic", "token": network["token"], "purpose": "secondary", "goal": "stability"}
    assert (await request("set_wifi_networks", networks=[{**said, "token": "0" * 16}]))["error"]["code"] == "settings_changed"
    settled = (await request("set_wifi_networks", networks=[said]))["result"]
    await hass.async_block_till_done()
    assert [(item["state"], item["purpose"], item["goal"]) for item in settled["networks"] if item["ssid"] == "Synthetic"] == [("set", "secondary", "stability")]
    assert entry.runtime_data.get_snapshot()["wifi_networks"] == settled["networks"]
    exported = (await request("export_topology"))["result"]["yaml"]
    assert "purpose: secondary" in exported and "purpose: main" not in exported
    again = (await request("import_topology", yaml=exported, mode="merge"))["result"]["diff"]
    assert (again["added"], again["updated"], again["removed"]) == (0, 0, 0), again
    assert (await request("undo_wifi_networks", token=settled["undo"]))["success"]
    assert (await request("undo_wifi_networks", token=settled["undo"]))["error"]["code"] == "not_found"
    await hass.async_block_till_done()
    row = next(node for node in entry.runtime_data.get_snapshot()["nodes"] if node["node_id"] == node_id)
    assert row["wifi_radios"] == declared, row
    assert (await request("set_wifi_radios", node_id=node_id, radios=[], previous=row["wifi_radios"], mesh_role=None))["success"]
    await hass.async_block_till_done()
    # Ports are declared on a switch only, against the declaration the window was opened with.
    nothing = {"ports": None, "assignments": {}}
    assert (await request("set_switch_ports", node_id=node_id, ports={"count": 8}, previous=nothing))["error"]["code"] == "not_found"
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": [
        {**entry.data["nodes"][0], "node_type": "switch"}, *entry.data["nodes"][1:]]})
    await hass.async_block_till_done()
    eight = {"count": 8, "speed_mbps": 1000, "fast": {"count": 2, "speed_mbps": 10000}}
    assert (await request("set_switch_ports", node_id=node_id, ports=eight, previous={"ports": eight, "assignments": {}}
                          ))["error"]["code"] == "settings_changed"
    assert (await request("set_switch_ports", node_id=node_id, ports={"count": 8, "fast": {"count": 9, "speed_mbps": 10000}},
                          previous=nothing))["error"]["code"] == "invalid_ports"
    assert (await request("set_switch_ports", node_id=node_id, ports=eight, previous=nothing))["result"]["ports"] == eight
    await hass.async_block_till_done()
    row = next(node for node in entry.runtime_data.get_snapshot()["nodes"] if node["node_id"] == node_id)
    assert row["ports"]["count"] == 8 and row["ports"]["fast"] == {"count": 2, "speed_mbps": 10000}, row
    assert row["ports"]["used"] == row["ports"]["plugged"] <= 8
    assert (await request("set_switch_ports", node_id=node_id, ports=None, previous={"ports": eight, "assignments": {}}))["success"]
    await hass.async_block_till_done()
    restored = {key: value for key, value in entry.data["nodes"][0].items() if key != "node_type"}
    assert "wifi_radios" not in restored and "mesh_role" not in restored and "port_count" not in restored
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": [
        {**restored, **({"node_type": kind} if kind else {})}, *entry.data["nodes"][1:]]})
    await hass.async_block_till_done()
    # Address ranges are declared on a router or a gateway only, against the ranges the window was opened with.
    no_range = {"dhcp_range": None, "static_ranges": []}
    pool = ["192.168.50.100", "192.168.50.199"]
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": [
        {**entry.data["nodes"][0], "node_type": "switch"}, *entry.data["nodes"][1:]]})
    await hass.async_block_till_done()
    assert (await request("set_address_ranges", node_id=node_id, dhcp_range=pool, static_ranges=[], previous=no_range
                          ))["error"]["code"] == "not_found"
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": [
        {**entry.data["nodes"][0], "node_type": "router", "ip": "192.168.50.1", "lan_subnets": "192.168.50.0/24"},
        *entry.data["nodes"][1:]]})
    await hass.async_block_till_done()
    assert (await request("set_address_ranges", node_id=node_id, dhcp_range=pool, static_ranges=[],
                          previous={"dhcp_range": pool, "static_ranges": []}))["error"]["code"] == "settings_changed"
    assert (await request("set_address_ranges", node_id=node_id, dhcp_range=pool, static_ranges=[["192.168.50.150", "192.168.50.160"]],
                          previous=no_range))["error"]["code"] == "invalid_ranges"
    assert (await request("set_address_ranges", node_id=node_id, dhcp_range=["192.0.2.10", "192.0.2.20"], static_ranges=[],
                          previous=no_range))["error"]["code"] == "invalid_ranges"
    assert (await request("set_address_ranges", node_id=node_id, dhcp_range=pool, static_ranges=[["192.168.50.2", "192.168.50.49"]],
                          previous=no_range))["success"]
    await hass.async_block_till_done()
    plan = next(item for item in entry.runtime_data.get_snapshot()["address_plans"] if item["node_id"] == node_id)
    assert plan["network"] == "192.168.50.0/24" and plan["size"] == 254 and plan["grid"] and not plan["all_dhcp"], plan
    assert plan["dhcp_range"] == pool and plan["static_ranges"] == [["192.168.50.2", "192.168.50.49"]]
    assert {"ip": "192.168.50.1", "kind": "router", "node_id": node_id} in plan["addresses"]
    # How an equipment gets its address is one word on its record; dynamic is the absence of the word.
    assert (await request("update_nodes", node_ids=[node_id], ip_assignment="reserved"))["success"]
    await hass.async_block_till_done()
    assert entry.data["nodes"][0]["ip_assignment"] == "reserved"
    row = next(node for node in entry.runtime_data.get_snapshot()["nodes"] if node["node_id"] == node_id)
    assert row["ip_assignment"] == "reserved", row
    assert (await request("update_nodes", node_ids=[node_id], ip_assignment="dynamic"))["success"]
    await hass.async_block_till_done()
    assert "ip_assignment" not in entry.data["nodes"][0]
    assert (await request("set_address_ranges", node_id=node_id, dhcp_range=None, static_ranges=[],
                          previous={"dhcp_range": pool, "static_ranges": [["192.168.50.2", "192.168.50.49"]]}))["success"]
    await hass.async_block_till_done()
    assert "dhcp_range" not in entry.data["nodes"][0] and "static_ranges" not in entry.data["nodes"][0]
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": [
        {**restored, **({"node_type": kind} if kind else {})}, *entry.data["nodes"][1:]]})
    await hass.async_block_till_done()
    # A record without a recorded response time has no link history, and publishes no link quality.
    assert (await request("link_history", node_id=node_id))["error"]["code"] == "not_found"
    assert "link_quality" not in next(node for node in entry.runtime_data.get_snapshot()["nodes"] if node["node_id"] == node_id)
    # Only an ignored record nothing refers to is removed by the cleanup of ignored records.
    assert (await request("remove_ignored", node_ids=[node_id]))["error"]["code"] == "invalid_format"
    # A removal is refused when the preview no longer describes it, and a device nobody lists is not found.
    preview = (await request("removal_preview", node_ids=[node_id]))["result"]
    assert preview["devices"][0]["node_id"] == node_id and preview["token"], preview
    below = {"branch": "remove"} if preview["branch"] else {}
    assert (await request("remove_equipment", node_ids=[node_id], token="older", **below))["error"]["code"] == "settings_changed"
    assert (await request("remove_equipment", keys=["absent"], token=preview["token"]))["error"]["code"] == "not_found"
    # A device the inventory found is removed from Network Center alone: Home Assistant keeps it, no reading
    # lists it again while nothing sees it, and a router that sees it brings it back as a new device.
    stray = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, name="Synthetic stray",
                                                   connections={(dr.CONNECTION_NETWORK_MAC, "02:00:00:00:00:77")})

    async def listed():
        return stray.id in {row["key"] for row in (await request("network_inventory", scan=True))["result"]["rows"]}
    assert await listed()
    preview = (await request("removal_preview", keys=[stray.id]))["result"]
    assert preview["devices"][0]["seen"] == [] and preview["devices"][0]["device_id"] == stray.id, preview
    assert (await request("remove_equipment", keys=[stray.id], token=preview["token"]))["result"] == {"removed": 1, "returning": 0}
    await hass.async_block_till_done()
    assert not await listed() and dr.async_get(hass).async_get(stray.id) is not None
    kept = str(runtime.inventory_monitor.current())
    assert "Synthetic stray" not in kept.partition("'pending'")[0] and stray.id not in kept.partition("'pending'")[0] and "02:00:00:00:00:77" not in kept
    tracker = er.async_get(hass).async_get_or_create("device_tracker", "nmap_tracker", "synthetic_stray", device_id=stray.id)
    hass.states.async_set(tracker.entity_id, "home", {"source_type": "router"})
    assert await listed() and runtime.inventory_monitor.removed == []
    preview = (await request("removal_preview", keys=[stray.id]))["result"]
    assert preview["devices"][0]["seen"] == ["nmap_tracker"], preview
    assert (await request("remove_equipment", keys=[stray.id], token=preview["token"]))["error"]["code"] == "still_seen"
    hass.states.async_remove(tracker.entity_id)
    er.async_get(hass).async_remove(tracker.entity_id)
    dr.async_get(hass).async_remove_device(stray.id)
    # The backbone address alert is off until an administrator turns it on, and each part is saved on its own.
    assert runtime.get_snapshot()["address_alert"] == {"enabled": False, "target": None}
    assert runtime.get_snapshot()["address_findings"]["backbone_changes"] == []
    assert (await request("set_address_alert", enabled=True))["success"]
    assert (await request("set_address_alert", target="notify.absent_recipient"))["error"]["code"] == "unknown_recipient"
    await hass.async_block_till_done()
    assert runtime.get_snapshot()["address_alert"] == {"enabled": True, "target": None}
    assert runtime.alert_address_change(node_id, "Synthetic", "192.0.2.3", "192.0.2.57", 0)
    await hass.async_block_till_done()
    await hass.async_block_till_done(wait_background_tasks=True)
    # Without a recipient the alert is a Home Assistant persistent notification, through the queue of the other alerts.
    from homeassistant.components import persistent_notification
    posted = persistent_notification._async_get_or_create_notifications(hass)
    alert = posted[f"ha_network_center_address_{entry.entry_id}_{node_id}"]
    assert alert["message"] == "192.0.2.3 → 192.0.2.57" and alert["title"].startswith("Synthetic · ")
    assert not runtime.pending_notices
    assert (await request("set_address_alert", enabled=False))["success"]
    await verify_alert_settings(request, hass, entry)
    await verify_listener_versions(request, hass, entry)
    await verify_source_health(request, hass, entry)
    await verify_insights(request, hass, entry)
    await verify_channel_analysis(request, hass, entry)
    await verify_agents(request, hass, entry)
    await verify_direct_agent(request, hass, entry)
    await verify_known_device(request, hass, entry)
    await verify_associations(request, hass, entry)
    await verify_joined_reports(request, hass, entry)
    await verify_cleaned_client(request, hass, entry)
    await verify_router_says(request, hass, entry)
    await verify_connected_through(hass, entry)
    await verify_contradicted_router(hass, entry)
    await verify_device_pages(hass, entry)
    await hass.async_block_till_done()
    assert not runtime.alert_address_change(node_id, "Synthetic", "192.0.2.3", "192.0.2.57", 0)
    # Acknowledging a change that is not listed changes nothing.
    assert (await request("acknowledge_address_changes", node_ids=[node_id]))["result"] == {"acknowledged": 0}

async def verify_listener_versions(request, hass, entry):
    """A listener behind the integration, then ahead of it: listed, told once after an hour, set aside, and over once updated."""
    from homeassistant.components import persistent_notification

    from custom_components.ha_network_center.alerts.version_notice import SETTLE_SECONDS
    from custom_components.ha_network_center.const import VERSION
    registry, entities, runtime = dr.async_get(hass), er.async_get(hass), entry.runtime_data
    listener, posted = "a1b2c3d4e5f7", persistent_notification._async_get_or_create_notifications(hass)
    device = registry.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("mqtt", f"hnc_listener_{listener}")}, name="Synthetic *listener*",
                                          manufacturer="Network Center", model="Wi-Fi listener (Docker)", sw_version="2026.1.0.0")
    status = entities.async_get_or_create("sensor", "mqtt", f"hnc_listener_{listener}_status", device_id=device.id,
                                          suggested_object_id=f"hnc_listener_{listener}_status").entity_id

    async def read(version, age=0):
        hass.states.async_set(status, "listening", {"version": version})
        runtime.listener_cache = type(runtime.listener_cache)(runtime.agent_watch.direct_listeners)
        # The hour the difference has to last is lived at once.
        for key, (pair, since) in runtime.version_notices.since.items():
            runtime.version_notices.since[key] = (pair, since - age)
        runtime.refresh()
        await hass.async_block_till_done()
        await hass.async_block_till_done(wait_background_tasks=True)
        return runtime.get_snapshot()["listener_versions"]

    behind = [{"id": listener, "name": "Synthetic *listener*", "version": "2026.1.0.0", "gap": "older"}]
    assert await read("2026.1.0.0") == behind, runtime.get_snapshot()["listener_versions"]
    name = f"ha_network_center_{entry.entry_id}_versions_"
    assert name + "older" not in posted
    assert await read("2026.1.0.0", SETTLE_SECONDS) == behind
    shown = posted[name + "older"]
    assert shown["title"] == "Agent to update" and shown["message"] == (
        "Synthetic \\*listener\\* is on 2026.1.0.0, Network Center on " + VERSION + "."), shown
    rows = (await request("network_sources"))["result"]
    (row,) = [item for source in rows if source["key"] == "wifi_listener" for item in source["listeners"] if item["id"] == listener]
    assert (row["version"], row["version_gap"]) == ("2026.1.0.0", "older"), row
    assert (await request("acknowledge_listener_versions", listener_ids=["a1b2c3d4e5f8"]))["error"]["code"] == "not_found"
    assert (await request("acknowledge_listener_versions", listener_ids=[listener]))["success"]
    await hass.async_block_till_done()
    assert await read("2026.1.0.0") == [] and name + "older" not in posted and entry.options["listener_versions_seen"] == {listener: "older:2026.1.0.0"}
    # Ahead of the integration it is told again, the other way, until both are on the same version.
    assert [item["gap"] for item in await read("2999.1.0.0")] == ["newer"]
    await read("2999.1.0.0", SETTLE_SECONDS)
    assert posted[name + "newer"]["title"] == "Network Center to update"
    assert await read(VERSION) == [] and name + "newer" not in posted
    entities.async_remove(status)
    registry.async_remove_device(device.id)
    hass.states.async_remove(status)
    hass.config_entries.async_update_entry(entry, options={key: value for key, value in entry.options.items() if key != "listener_versions_seen"})
    runtime.listener_cache = type(runtime.listener_cache)(runtime.agent_watch.direct_listeners)
    await hass.async_block_till_done()
    print("Listener versions verified: behind, told once, set aside, ahead, then the same")


async def verify_insights(request, hass, entry):
    """What the panel concludes from the published network: the commands answer on the exact Core, and refuse an unknown equipment."""
    rows = entry.runtime_data.get_snapshot()["nodes"]
    weak = (await request("failure_impact"))["result"]
    assert set(weak) == {"home_assistant", "carriers", "unplaced", "network_only"} and len(weak["carriers"]) <= len(rows), weak
    one = (await request("failure_impact", node_id=rows[0]["node_id"]))["result"]
    assert one["node_id"] == rows[0]["node_id"] and isinstance(one["cut"], list), one
    unknown = await request("failure_impact", node_id="00000000-0000-4000-8000-0000000000ff")
    assert unknown["error"]["code"] == "not_found", unknown
    print("Failure impact verified: one equipment, the whole network and an unknown one", flush=True)
    asked = {"arranged": True, "modes": True}
    advice = (await request("wifi_advice", **asked))["result"]
    assert set(advice) == {"advice", "home", "radios", "bands", "unheard", "fine"}, advice
    refused = await request("set_aside_wifi_advice", token="0" * 16, aside=True, **asked)
    assert refused["error"]["code"] == "not_found", refused
    assert (await request("set_aside_wifi_advice", token="0" * 16, aside=False, **asked))["result"] == advice
    # A page of an earlier version asks without the modes, or without the arrangements.
    for known in ({"arranged": True}, {}):
        assert set((await request("wifi_advice", **known))["result"]) == set(advice)
    print("Wi-Fi advice verified: read, refused for advice nobody gives, taken back", flush=True)
    # What a band is for: kept only when it differs from the default, published at once, a pause of supervision included.
    usual, modes = {"2.4": "compatibility", "5": "performance", "6": "performance"}, lambda: entry.runtime_data.get_snapshot()["wifi_modes"]
    assert modes() == usual and "wifi_modes" not in entry.options, modes()
    for control in (False, True):
        assert (await request("set_network_control", key="supervision_enabled", enabled=control))["success"]
        for band, mode in ((2.4, "performance"), (5, "compatibility")):
            assert (await request("set_wifi_mode", band_ghz=band, mode=mode))["success"]
            await hass.async_block_till_done()
        assert modes() == {**usual, "2.4": "performance", "5": "compatibility"} and entry.options["wifi_modes"] == {"2.4": "performance", "5": "compatibility"}, entry.options
        for band, mode in ((2.4, "compatibility"), (5, "performance")):
            assert (await request("set_wifi_mode", band_ghz=band, mode=mode))["success"]
            await hass.async_block_till_done()
        assert modes() == usual and "wifi_modes" not in entry.options, entry.options
    assert (await request("set_wifi_mode", band_ghz=60, mode="performance"))["error"]["code"] == "invalid_format"
    print("Wi-Fi modes verified: chosen, published while supervision is paused too, back to the default, and a band nobody knows refused", flush=True)
    week = (await request("week_summary"))["result"]
    assert {"internet", "faults", "absences", "look", "changes"} <= set(week) and week["end"] > week["start"], week
    turned = (await request("set_alerts", week=True, week_day=0, week_hour=7))["result"]
    assert (turned["week"], turned["week_day"], turned["week_hour"]) == (True, 0, 7), turned
    assert not (await request("set_alerts", week=False, week_day=6, week_hour=18))["result"]["week"]
    # The day it read is kept half a minute for the Journal, whose own lines are checked next.
    entry.runtime_data.journal_recent.clear()
    print("Week summary verified: read from Recorder, its schedule saved", flush=True)
    # The first equipment whose status Recorder keeps: its days and what is told of them.
    life = (await request("equipment_life", node_id=rows[0]["node_id"], days=30))["result"]
    assert life["presence"] == "told" and life["availability"]["days"] and life["end"] > life["start"], life
    unknown = await request("equipment_life", node_id="00000000-0000-4000-8000-0000000000ff", days=7)
    assert unknown["error"]["code"] == "unknown_node", unknown
    print("Last days of an equipment verified: read from Recorder and its statistics", flush=True)


async def verify_channel_analysis(request, hass, entry):
    """A listener asked for an analysis on its contract topic: running, then found in the advice, and asked every hour once turned on."""
    entities, runtime, listener = er.async_get(hass), entry.runtime_data, "a1b2c3d4e5f8"
    assert (await request("analyze_channels"))["error"]["code"] == "not_found"
    status, analysis = (entities.async_get_or_create("sensor", "mqtt", f"hnc_listener_{listener}_{leaf}", suggested_object_id=f"hnc_listener_{listener}_{leaf}").entity_id
                        for leaf in ("status", "analysis"))
    said = []

    async def publish(call):
        said.append(dict(call.data))

    former = hass.services.async_services().get("mqtt", {}).get("publish")
    assert former is None, "the smoke test has no broker"
    hass.services.async_register("mqtt", "publish", publish)

    async def read(state, **found):
        hass.states.async_set(status, "listening", {})
        hass.states.async_set(analysis, state, found)
        runtime.listener_cache = type(runtime.listener_cache)(runtime.agent_watch.direct_listeners)
        runtime.refresh()
        await hass.async_block_till_done()
        return runtime.get_snapshot()["channel_analysis"]

    try:
        assert await read("idle") == {"hourly": False, "ready": True}, runtime.get_snapshot()["channel_analysis"]
        assert (await request("analyze_channels"))["success"]
        assert said == [{"topic": f"ha_network_center/listener/{listener}/analysis/set", "payload": "start", "qos": 1, "retain": False}], said
        now = int(dt_util.utcnow().timestamp())
        assert (await read("running", started_ts=now, expected_s=114))["ends"] == now + 114
        channel = {"band": "2.4", "channel": 6, "frequency": 2437, "heard": 21, "own": 8, "counted": None, "announced": 55, "networks": 5}
        done = await read("done", started_ts=now - 114, finished_ts=now, channels=[channel])
        assert done == {"hourly": False, "ready": True, "at": now, "passes": 1}, done
        advice = (await request("wifi_advice", arranged=True, modes=True))["result"]
        assert advice["channels"] == [{"band_ghz": 2.4, "channel": 6, "busy": 55, "own": 8, "networks": 5, "peak": 55}], advice
        assert (await request("analyze_channels", hourly=True))["success"]
        await hass.async_block_till_done()
        assert runtime.get_snapshot()["channel_analysis"]["hourly"] and entry.options["channel_analysis_hourly"] is True
        assert (await request("analyze_channels", hourly=False))["success"]
        await hass.async_block_till_done()
        assert "channel_analysis_hourly" not in entry.options and not runtime.get_snapshot()["channel_analysis"]["hourly"]
    finally:
        hass.services.async_remove("mqtt", "publish")
        for entity_id in (status, analysis):
            entities.async_remove(entity_id)
            hass.states.async_remove(entity_id)
        runtime.listener_cache = type(runtime.listener_cache)(runtime.agent_watch.direct_listeners)
        runtime.refresh()
        await hass.async_block_till_done()
    assert runtime.get_snapshot()["channel_analysis"] is None
    print("Channel analysis verified: asked on its topic, running, found, every hour, and gone with its listener", flush=True)


async def verify_agents(request, hass, entry):
    """An agent on the contract's topics: listed, asked a function, its devices found in the inventory, then removed whole.

    Real Core and an ``mqtt.publish`` service that stands for the broker: what the agent says is
    given to the hub as the subscription gives it.
    """
    from homeassistant.components.mqtt.services import MQTT_PUBLISH_SCHEMA

    from custom_components.ha_network_center.agents.mqtt_link import MqttLink
    from custom_components.ha_network_center.const import VERSION

    runtime, agent, mac = entry.runtime_data, "02005e00aa01", "02:00:5e:00:00:77"
    hub, topic, now = runtime.agent_watch.hub, f"ha_network_center/agent/{agent}/", dt_util.utcnow().timestamp()
    assert runtime.get_snapshot()["agents"] == [] and [link.mode for link in hub.links] == ["mqtt"]
    said = []

    async def publish(call):
        MQTT_PUBLISH_SCHEMA(dict(call.data))
        said.append((call.data["topic"].removeprefix(topic), call.data["payload"], call.data["retain"]))

    class Broker(MqttLink):
        """The link of the integration, on a broker that is always there."""

        connected = True

    link = Broker(hass, hub)

    def tell(what, payload):
        hub.take(link, agent, what, (payload if isinstance(payload, str) else json.dumps(payload)).encode())

    def info(sweep):
        return {"contract": 1, "version": VERSION, "name": "Synthetic garage", "encrypted": False, "networks": [
            {"interface": "eth0", "network": "192.168.7.0/24", "address": "192.168.7.5"}],
            "functions": {"sweep": {"state": sweep, "every": 300, "at": now, "count": 1}, "wifi": {"state": "unavailable", "reason": "no_card"}}}

    hass.services.async_register("mqtt", "publish", publish)
    try:
        tell("status", "online")
        tell("info", info("off"))
        tell("config", {"functions": [], "followed": []})
        await hass.async_block_till_done()
        (row,) = runtime.get_snapshot()["agents"]
        assert row["functions"]["wifi"] == {"on": False, "state": "unavailable", "reason": "no_card"} and row["online"], row
        assert said == [], "an agent nobody set is asked nothing"
        assert (await request("set_agent_function", agent_id=agent, function="ping", on=True))["error"]["code"] == "not_found"
        answer = await request("set_agent_function", agent_id=agent, function="sweep", on=True)
        await hass.async_block_till_done()
        assert answer["result"]["agents"][0]["functions"]["sweep"]["on"] and entry.options["agents"] == {agent: {"functions": ["sweep"]}}, answer
        assert said == [("config/set", '{"functions":["sweep"],"followed":[]}', False)], said
        tell("config", said[0][1])
        tell("info", info("on"))
        tell("found/sweep", {"devices": [{"ip": "192.168.7.77", "mac": mac, "at": now}]})
        listed = (await request("network_inventory"))["result"]["rows"]
        (found,) = [item for item in listed if mac in item["macs"]]
        assert (found["policy"], found["sources"], found["ips"]) == ("review", ["agent"], ["192.168.7.77"]), found
        assert (await request("check_agent_function", agent_id=agent, function="wifi"))["success"] and said[-1] == ("check/set", "wifi", False)
        assert (await request("remove_agent", agent_id=agent))["error"]["code"] == "in_use"
        # Updated, it says what can be set of it: a name and a rhythm are taken at once, then given back.
        assert (await request("set_agent_settings", agent_id=agent, values={"sweep_every": 900}))["error"]["code"] == "not_found"
        tell("info", {**info("on"), "settings": {"log_level": "INFO", "sweep_every": 300, "ask_every": 86400}})
        (row,) = (await request("set_agent_settings", agent_id=agent, name="Synthetic attic", values={"sweep_every": 900}))["result"]["agents"]
        await hass.async_block_till_done()
        assert (row["name"], row["own_name"], row["settings"]["sweep_every"]) == ("Synthetic attic", "Synthetic garage", {"value": 900, "own": 300}), row
        assert said[-1] == ("config/set", '{"functions":["sweep"],"followed":[],"settings":{"ask_every":86400,"sweep_every":900}}', False), said[-1]
        assert (await request("set_agent_settings", agent_id=agent, name=None, values={"sweep_every": None}))["success"]
        assert entry.options["agents"] == {agent: {"functions": ["sweep"]}}, entry.options["agents"]
        # The networks of the host, whatever the machine this runs on: a container may have none.
        monitor, adapter = runtime.address_monitor, {"name": "eth0", "enabled": True, "ipv4": [{"address": "192.0.2.5", "network_prefix": 24}], "ipv6": []}
        with (patch("homeassistant.components.network.async_get_adapters", AsyncMock(return_value=[adapter])),
              patch.object(monitor, "networks", (IPv4Network("192.0.2.0/24"),))):
            await verify_agent_network(request, hass, entry, agent, tell, info("on"))
        tell("status", "offline")
        assert not runtime.get_snapshot()["agents"][0]["online"]
        assert (await request("remove_agent", agent_id=agent))["success"]
        cleared = [(what, retain) for what, payload, retain in said if payload == ""]
        assert cleared[-1] == ("status", True) and ("found/sweep", True) in cleared, cleared
        tell("status", "")
        await hass.async_block_till_done()
        assert runtime.get_snapshot()["agents"] == [] and "agents" not in entry.options
        assert not [item for item in (await request("network_inventory"))["result"]["rows"] if mac in item["macs"]]
    finally:
        hass.services.async_remove("mqtt", "publish")
        hub.agents.clear()
    print("Agents verified: listed, asked, set, their devices in the inventory, and nothing left once removed", flush=True)


async def verify_agent_network(request, hass, entry, agent, tell, said):
    """The network of an agent behind a router nobody declared: asked once, declared, its devices on it, then followed by ping."""
    from custom_components.ha_network_center.model.topology import parse_nodes
    runtime, before, box, camera = entry.runtime_data, dict(entry.data), "02:00:5e:00:bb:07", "02:00:5e:00:00:78"
    said["networks"] = [{"interface": "eth0", "network": "10.77.7.0/24", "address": "10.77.7.5", "router": "10.77.7.1", "router_mac": box}]
    said["functions"]["ping"] = {"state": "on", "every": 30}
    tell("info", said)
    now = dt_util.utcnow().timestamp()
    tell("found/sweep", {"devices": [{"ip": "10.77.7.20", "mac": camera, "at": now}]})
    await hass.async_block_till_done()

    def network():
        return runtime.get_snapshot()["agents"][0]["networks"][0]

    assert network()["unknown"] and network()["elsewhere"], network()
    ask = {"agent_id": agent, "network": "10.77.7.0/24", "answer": "router", "name": "Synthetic annex"}
    answer = await request("answer_agent_network", **ask)
    await hass.async_block_till_done()
    router = answer["result"]["node_id"]
    assert network().get("router_id") == router and "unknown" not in network(), network()
    assert (await request("answer_agent_network", **ask))["error"]["code"] == "not_found"
    listed = (await request("network_inventory"))["result"]
    row = next(item for item in listed["rows"] if camera in item["macs"])
    listed = await request("network_inventory", decision={"key": row["key"], "token": listed["token"], "policy": "supervise", "publish": []})
    assert listed["success"], listed
    await hass.async_block_till_done()
    node = next(item for item in runtime.get_snapshot()["nodes"] if camera in item.get("mac_addresses", ()))
    assert (node["network_router_id"], node["ip"], node["own_status"]) == (router, "10.77.7.20", "online"), node
    plan = next(item for item in runtime.get_snapshot()["address_plans"] if item["node_id"] == router)
    assert (plan["network"], [item["ip"] for item in plan["addresses"]]) == ("10.77.7.0/24", ["10.77.7.1", "10.77.7.20"]), plan
    follow = {"agent_id": agent, "node_ids": [node["node_id"]], "previous": []}
    assert (await request("set_agent_followed", **follow))["success"]
    assert (await request("set_agent_followed", **follow))["error"]["code"] == "settings_changed"
    assert (await request("set_agent_function", agent_id=agent, function="ping", on=True))["success"]
    hass.config_entries.async_update_entry(entry, data=before)
    runtime.update_topology(parse_nodes(before["nodes"]), runtime.observer_id)
    await hass.async_block_till_done()
    print("Agent network verified: asked, declared, its devices and its addresses apart, and followed by ping", flush=True)


async def verify_direct_agent(request, hass, entry):
    """An agent called with its key over a real TLS 1.3 handshake: added, asked, shown after a reload, and its key gone once removed."""
    import socket
    import ssl

    from aiohttp import web
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    from custom_components.ha_network_center.agents.direct_link import read_key
    from custom_components.ha_network_center.const import VERSION

    from custom_components.ha_network_center.model.topology import parse_nodes

    agent, card, told, opened = "02005e00aa03", "02005e00ab03", [], []
    listener, phone, radio = f"ha_network_center/listener/{card}", "02:00:5e:00:ac:03", "02:00:5e:00:ad:03"
    key = (await request("new_agent_key"))["result"]["key"]
    assert (await request("agent_broker"))["result"] == {"host": None, "port": None, "tls": False}, "no broker here, none to propose"
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version, context.num_tickets = ssl.TLSVersion.TLSv1_3, 0
    context.set_psk_server_callback(lambda _identity: read_key(key), "agent")

    async def hold(http):
        opened.append(session := web.WebSocketResponse())
        await session.prepare(http)
        assert (await session.receive_str()).startswith("kept\n{")
        for what, payload in (("config", '{"functions":[],"followed":[]}'), ("info", json.dumps({
                "contract": 1, "version": VERSION, "name": "Synthetic annex", "encrypted": True, "networks": [],
                "functions": {"mdns": {"state": "off"}, "wifi": {"state": "on", "listener": card}}})), ("status", "online")):
            await session.send_str(f"ha_network_center/agent/{agent}/{what}\n{payload}")
        said = json.dumps({"mac": phone, "bssid": radio, "band": "5", "last_seen_ts": time()})
        for what, payload in (("info", '{"state":"listening","supported_bands":["2.4","5"]}'), *((f"bssids/{n}", "") for n in range(1, 5)), ("follow", ""),
                              (f"client/{phone.replace(':', '')}/state", "home"), (f"client/{phone.replace(':', '')}/attributes", said), ("status", "online")):
            await session.send_str(f"{listener}/{what}\n{payload}")
        async for message in session:
            told.append(message.data)
        return session

    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    application = web.Application()
    application.router.add_get("/", hold)
    runner = web.AppRunner(application, shutdown_timeout=0.1)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", port, ssl_context=context).start()

    def row():
        return next((item for item in entry.runtime_data.get_snapshot()["agents"] if item["id"] == agent), {})

    async def until(met):
        async with asyncio.timeout(15):
            while not met():
                await asyncio.sleep(0.05)

    where = {"address": "127.0.0.1", "port": port}
    with patch("homeassistant.components.zeroconf.async_get_async_zeroconf", MagicMock()):
        # Home Assistant opens a multicast socket with its HTTP client: a container without a network refuses it.
        async_get_clientsession(hass)
    try:
        assert (await request("connect_agent", address="8.8.8.8", port=port, key=key))["error"]["code"] == "invalid_address"
        assert (await request("connect_agent", **where, key=(await request("new_agent_key"))["result"]["key"]))["error"]["code"] == "refused"
        assert (await request("connect_agent", **where, key=key))["success"]
        await until(lambda: row().get("online"))
        assert {field: row()[field] for field in ("mode", "encrypted", "address", "port")} == {"mode": "direct", "encrypted": True, **where}, row()
        assert (await request("set_agent_function", agent_id=agent, function="mdns", on=True))["success"]
        asked = f'ha_network_center/agent/{agent}/config/set\n{{"functions":["mdns"],"followed":[]}}'
        await until(lambda: asked in told)
        # Its Wi-Fi listener is read through the same connection, and makes no entity.
        before = [dict(record) for record in entry.data["nodes"]]
        nodes = [*before, {"node_id": "00000000-0000-4000-8000-0000000000d1", "name": "Synthetic direct access point", "node_type": "access_point", "is_root": True,
                           "wifi_radios": [{"band_ghz": 5, "networks": [{"ssid": "Demo-Direct", "bssid": radio}]}]},
                 {"node_id": "00000000-0000-4000-8000-0000000000d2", "name": "Synthetic direct phone", "node_type": "device", "mac_addresses": [phone]}]
        hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": nodes})
        entry.runtime_data.update_topology(parse_nodes(nodes), entry.runtime_data.observer_id)
        await hass.async_block_till_done()
        heard = next(row for row in entry.runtime_data.get_snapshot()["nodes"] if row["name"] == "Synthetic direct phone")
        assert (heard["estimated_wifi_source"], heard["wifi_band_ghz"]) == ("listener", 5.0) and heard["own_status"] == "online", heard
        slot = f"{listener}/bssids/1/set\n"
        await until(lambda: any(text.startswith(slot) and radio.replace(":", "") in text for text in told))
        assert not [item for item in er.async_get(hass).entities.values() if card in item.unique_id], "no entity is made of a listener reached directly"
        hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": before})
        entry.runtime_data.update_topology(parse_nodes(before), entry.runtime_data.observer_id)
        await hass.async_block_till_done()
        assert key not in json.dumps([entry.runtime_data.get_snapshot(), dict(entry.options), dict(entry.data)], default=str), "the key is nowhere else than in its file"
        assert await hass.config_entries.async_reload(entry.entry_id)
        await until(lambda: row().get("online"))
        assert len(opened) == 2 and opened[0].closed
    finally:
        await runner.cleanup()
    await until(lambda: row().get("trouble") == "unreachable")
    assert (await request("remove_agent", agent_id=agent))["success"] and not row() and "agents" not in entry.options
    assert key not in json.dumps(await entry.runtime_data.agent_watch._store.async_load())
    print("Direct agent verified: its key alone opens, it is kept over a reload, its Wi-Fi listener is read without an entity, and nothing is left once removed", flush=True)


async def verify_source_health(request, hass, entry):
    """An integration Home Assistant no longer starts: still listed, told once it lasts with the equipment it silences, and over once it answers."""
    from types import MappingProxyType

    from homeassistant.config_entries import ConfigEntry, ConfigEntryState

    from custom_components.ha_network_center.model.topology import parse_nodes
    from custom_components.ha_network_center.runtime.source_watch import HOLD_SECONDS
    runtime, registry, entities, domain = entry.runtime_data, dr.async_get(hass), er.async_get(hass), "synthetic_watcher"
    before, options = [dict(record) for record in entry.data["nodes"]], dict(entry.options)
    printer = "00000000-0000-4000-8000-0000000000e1"
    other = ConfigEntry(data={}, discovery_keys=MappingProxyType({}), domain=domain, entry_id="synthetic_watcher", minor_version=1,
                        options={}, source="user", subentries_data=None, title="Synthetic watcher", unique_id=None, version=1,
                        state=ConfigEntryState.LOADED)
    hass.config_entries._entries[other.entry_id] = other
    device = registry.async_get_or_create(config_entry_id=other.entry_id, identifiers={(domain, "printer")}, name="Synthetic printer",
                                          connections={("mac", "02:00:00:00:05:01")})
    probe = entities.async_get_or_create("binary_sensor", domain, "printer", config_entry=other, device_id=device.id,
                                         original_device_class="connectivity", suggested_object_id="synthetic_printer_answers").entity_id
    hass.states.async_set(probe, "on", {"device_class": "connectivity"})
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": [
        *before, {"node_id": printer, "name": "Synthetic printer", "mac_addresses": ["02:00:00:00:05:01"], "state_entity": probe}]})
    runtime.update_topology(parse_nodes(entry.data["nodes"]), runtime.observer_id)
    await hass.async_block_till_done()

    async def read(age=0):
        # The ten minutes a failure has to last are lived at once.
        for key, failure in runtime.source_watch._failing.items():
            runtime.source_watch._failing[key] = failure._replace(since=failure.since - age)
        runtime.source_watch.configure()
        await hass.async_block_till_done()
        runtime.refresh()
        snapshot = runtime.get_snapshot()
        (row,) = [source for source in snapshot["sources"] if source["key"] == domain]
        (node,) = [node for node in snapshot["nodes"] if node["node_id"] == printer]
        return row, node

    # The updates of an equipment are those of the devices that carry its address, by Home Assistant's own update entity.
    from homeassistant.components.update import UpdateEntity
    firmware = UpdateEntity()
    firmware.hass, firmware._attr_installed_version, firmware._attr_latest_version = hass, "1.0", "1.1"
    update = entities.async_get_or_create("update", domain, "printer", config_entry=other, device_id=device.id, suggested_object_id="synthetic_printer_firmware").entity_id
    hass.states.async_set(update, firmware.state, firmware.state_attributes)
    (found,) = [item for item in (await request("equipment_updates"))["result"]["equipment"] if item["node_id"] == printer]
    (told,) = found["updates"]
    assert (told["entity_id"], told["state"], told["installed"], told["latest"]) == (update, "available", "1.0", "1.1"), found
    entities.async_remove(update)
    hass.states.async_remove(update)
    print("Equipment updates verified: an update entity of Home Assistant, read for the equipment that carries its address", flush=True)
    row, node = await read()
    assert (row["state"], node["effective_status"]) == ("active", "online"), (row, node)
    (listed,) = [source for source in (await request("network_sources"))["result"] if source["key"] == domain]
    assert listed["health"] == {"state": "active"} and listed["brings"] == {"tested": 1}, listed
    # Home Assistant tries again and again: nothing is told before it has lasted, then the equipment names its source.
    other._async_set_state(hass, ConfigEntryState.SETUP_RETRY, "refused")
    hass.states.async_set(probe, "unavailable", {"device_class": "connectivity"})
    row, node = await read()
    assert row["state"] == "active" and "source" not in node.get("silent", {}), (row, node)
    row, node = await read(HOLD_SECONDS)
    assert (row["state"], row["reason"]) == ("failing", "setup") and node["silent"]["source"] == domain, (row, node)
    (listed,) = [source for source in (await request("network_sources"))["result"] if source["key"] == domain]
    assert listed["health"] == {name: row[name] for name in ("state", "reason", "since")} and list(runtime.source_failures) == [domain], listed
    # An attempt under way is no answer; the integration that starts again is one.
    other._async_set_state(hass, ConfigEntryState.SETUP_IN_PROGRESS, None)
    assert (await read())[0]["state"] == "failing"
    other._async_set_state(hass, ConfigEntryState.LOADED, None)
    hass.states.async_set(probe, "on", {"device_class": "connectivity"})
    row, node = await read()
    assert row["state"] == "active" and "silent" not in node and runtime.source_failures == {}, (row, node)
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": before}, options=options)
    runtime.update_topology(parse_nodes(before), runtime.observer_id)
    entities.async_clear_config_entry(other.entry_id)
    registry.async_clear_config_entry(other.entry_id)
    hass.config_entries._entries.pop(other.entry_id)
    hass.states.async_remove(probe)
    runtime.source_watch.configure()
    await hass.async_block_till_done()
    await runtime.node_entities.wait()
    print("Source health verified: an integration that no longer starts, the equipment it silences, and its return")


async def verify_joined_reports(request, hass, entry):
    """Several integrations report one new phone: one line and one answer; a supervision tool is no manufacturer."""
    from types import MappingProxyType

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.loader import async_get_integration

    from custom_components.ha_network_center.model.topology import parse_nodes
    from custom_components.ha_network_center.model.models import node_identifier
    from custom_components.ha_network_center.sources.registry import names_its_tool
    registry = dr.async_get(hass)
    before, options = [dict(record) for record in entry.data["nodes"]], dict(entry.options)
    mac, others = "02:00:00:00:02:01", []
    for domain in ("ping", "glances"):
        await async_get_integration(hass, domain)
        others.append(ConfigEntry(data={}, discovery_keys=MappingProxyType({}), domain=domain, entry_id=f"synthetic_{domain}", minor_version=1,
                                  options={}, source="user", subentries_data=None, title=domain, unique_id=None, version=1))
        hass.config_entries._entries[others[-1].entry_id] = others[-1]
    phone = registry.async_get_or_create(config_entry_id=entry.entry_id, name="phone-of-synthetic", manufacturer="Example Works", connections={("mac", mac)})
    watched = [registry.async_get_or_create(config_entry_id=item.entry_id, name=f"Synthetic {name}", manufacturer=name, connections={("mac", mac)})
               for item, name in zip(others, ("Ping", "Glances"), strict=True)]
    assert len({device.id for device in (phone, *watched)}) == 3, "this Core keeps one device per integration"
    assert [names_its_tool(hass, device) for device in (phone, *watched)] == [False, True, True]

    async def listed():
        return {row["key"]: row for row in (await request("network_inventory"))["result"]["rows"] if mac in row["macs"]}
    rows = await listed()
    assert len(rows) == 1, rows
    row, = rows.values()
    assert len(row["reports"]) == 2 and not row["conflict"], row
    assert {fact["value"] for fact in row["identity"] if fact["field"] == "manufacturer"} == {"Example Works"}, row["identity"]
    # It joins an equipment that already has another address: every report follows, and nothing is left to answer.
    target = {"node_id": "00000000-0000-4000-8000-0000000000ab", "name": "Phone of Synthetic", "is_root": True,
              "mac_addresses": ["02:00:00:00:02:02"], "inventory_entities": ["presence"], "importance": "ignored"}
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": [*entry.data["nodes"], target]})
    entry.runtime_data.update_topology(parse_nodes(entry.data["nodes"]), entry.runtime_data.observer_id)
    token = (await request("network_inventory"))["result"]["token"]
    answer = await request("network_inventory", decision={"key": row["key"], "token": token, "policy": "observe", "publish": [], "target": target["node_id"]})
    assert answer["success"], answer
    record = next(record for record in entry.data["nodes"] if record["node_id"] == target["node_id"])
    assert record["mac_addresses"] == ["02:00:00:00:02:01", "02:00:00:00:02:02"] and record["inventory_entities"] == ["presence"], record
    joined, = (await listed()).values()
    assert joined["node"] == target["node_id"] and len(joined["reports"]) == 2, joined
    # The device of the record declares its addresses: Home Assistant lists it with those the other
    # integrations have for the same hardware, by the rule of its own command, and no reading counts it as a report.
    registry.async_remove_device(phone.id)
    entry.runtime_data.update_topology(parse_nodes(entry.data["nodes"]), entry.runtime_data.observer_id)
    await entry.runtime_data.node_entities.wait()
    identifier = (DOMAIN, node_identifier(entry.entry_id, UUID(target["node_id"])))
    own = registry.async_get_device_by_identifier(identifier, entry.entry_id)
    assert own.connections == {("mac", value) for value in record["mac_addresses"]}, own.connections
    linked = registry.async_get_devices(identifiers=own.identifiers, connections=own.connections)
    assert {device.id for device in linked} == {own.id, *(device.id for device in watched)}, linked
    rows = (await request("network_inventory"))["result"]["rows"]
    assert own.id not in str(rows), "the integration read its own device as a source"
    for device in watched:
        registry.async_remove_device(device.id)
    for item in others:
        del hass.config_entries._entries[item.entry_id]
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": before}, options=options)
    entry.runtime_data.update_topology(parse_nodes(before), entry.runtime_data.observer_id)
    # What Home Assistant keeps of the device of a removed record holds no address.
    await entry.runtime_data.node_entities.wait()
    assert registry.async_get(own.id) is None
    assert not any(value in str(device.connections) for device in registry._deleted_devices.values() for value in record["mac_addresses"]
                   if identifier in device.identifiers)


async def verify_maintenance_undone(hass, entry, ws, switch):
    """A maintenance given over another one, then undone, leaves the first one as it was, its end and its switch included."""
    runtime, node = entry.runtime_data, entry.data["nodes"][0]["node_id"]
    numbers = iter(range(1401, 1500))

    async def ask(command, **values):
        number = next(numbers)
        await ws.send_json({"id": number, "type": f"ha_network_center/{command}", **values})
        while (answer := await ws.receive_json())["id"] != number:
            continue
        await hass.async_block_till_done()
        return answer

    def held():
        return {key: runtime.get_snapshot()["nodes"][0][key] for key in ("maintenance", "maintenance_until")}

    assert (await ask("set_maintenance", enabled=True, node_id=node, duration_seconds=7200))["success"]
    first, since = held(), hass.states.get(switch).last_changed
    assert first["maintenance"] and hass.states.get(switch).state == "on"
    second = (await ask("set_maintenance", enabled=True, node_ids=[node]))["result"]
    assert second["nodes"][0]["maintenance_until"] is None and held() != first
    assert (await ask("undo_maintenance", token=second["undo"]))["result"] == {}
    assert held() == first and hass.states.get(switch).last_changed == since, (held(), first)
    assert (await ask("undo_maintenance", token=second["undo"]))["error"]["code"] == "not_found"
    # Somebody else ended it meanwhile, by its switch: nothing is written over that.
    late = (await ask("set_maintenance", enabled=True, node_ids=[node], duration_seconds=3600))["result"]["undo"]
    await hass.services.async_call("switch", "turn_off", {"entity_id": switch}, blocking=True)
    assert (await ask("undo_maintenance", token=late))["error"]["code"] == "settings_changed" and not held()["maintenance"]
    # The whole network, then nothing at all, as it stood.
    whole = (await ask("set_maintenance", enabled=True, duration_seconds=900))["result"]
    assert whole["global_maintenance"] and (await ask("undo_maintenance", token=whole["undo"]))["success"]
    assert not runtime.get_snapshot()["global_maintenance"] and runtime.global_maintenance_until is None
    kept = json.loads(json.dumps(runtime.maintenance_payload()))
    assert kept["nodes"] == {} and kept["global_enabled"] is False
    print("Maintenance undone: the former one and its end come back, a change made meanwhile is never written over")


async def verify_maintenance_written(hass, runtime):
    """A maintenance reaches the disk at once, although every reading after it asks for a later write."""
    def stored():
        return json.loads(Path(runtime.maintenance_store.path).read_text(encoding="utf-8"))["data"]["global_enabled"]
    for enabled in (True, False):
        runtime.set_maintenance(enabled)
        for _ in range(4):
            runtime.save_kept(3600)
            await asyncio.sleep(0.4)
        await hass.async_block_till_done()
        assert await hass.async_add_executor_job(stored) is enabled


async def verify_connected_through(hass, entry):
    """A client its box lists takes that tracker, and the repeater Home Assistant says it is connected through."""
    from types import MappingProxyType

    from homeassistant.config_entries import ConfigEntry, ConfigEntryState

    from custom_components.ha_network_center.model.topology import parse_nodes
    runtime, registry, entities = entry.runtime_data, dr.async_get(hass), er.async_get(hass)
    await verify_maintenance_written(hass, runtime)
    before, options = [dict(record) for record in entry.data["nodes"]], dict(entry.options)
    box, repeater, tablet = (f"00000000-0000-4000-8000-0000000000d{number}" for number in range(1, 4))
    other = ConfigEntry(data={}, discovery_keys=MappingProxyType({}), domain="livebox", entry_id="synthetic_livebox", minor_version=1,
                        options={}, source="user", subentries_data=None, title="Synthetic box", unique_id=None, version=1,
                        state=ConfigEntryState.LOADED)
    hass.config_entries._entries[other.entry_id] = other
    top = registry.async_get_or_create(config_entry_id=other.entry_id, identifiers={("livebox", "box")}, name="Synthetic box")
    point = registry.async_get_or_create(config_entry_id=other.entry_id, identifiers={("livebox", "repeater")}, name="Synthetic repeater",
                                         connections={("mac", "02:00:00:00:04:02")}, via_device_id=top.id)
    client = registry.async_get_or_create(config_entry_id=other.entry_id, identifiers={("livebox", "tablet")}, name="Synthetic tablet",
                                          connections={("mac", "02:00:00:00:04:03")}, via_device_id=top.id)
    tracker = entities.async_get_or_create("device_tracker", "livebox", "tablet", config_entry=other, device_id=client.id,
                                           suggested_object_id="synthetic_tablet").entity_id

    def listed():
        hass.states.async_set(tracker, "home", {"source_type": "router", "connection": "wifi", "frequency_band": "2.4GHz",
                                                "mac": "02:00:00:00:04:03"}, force_update=True)
    listed()
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": [
        *before, {"node_id": box, "name": "Synthetic box", "node_type": "gateway", "is_root": True, "device_id": top.id},
        {"node_id": repeater, "name": "Synthetic hall", "node_type": "access_point", "parent_id": box, "mac_addresses": ["02:00:00:00:04:02"]},
        {"node_id": tablet, "name": "Synthetic tablet", "mac_addresses": ["02:00:00:00:04:03"]}]})
    runtime.update_topology(parse_nodes(entry.data["nodes"]), runtime.observer_id)
    await hass.async_block_till_done()
    await runtime.address_monitor.run()
    await hass.async_block_till_done()
    record = next(record for record in entry.data["nodes"] if record["node_id"] == tablet)
    assert (record.get("router_tracker"), record.get("tracker_router_id"), record.get("link")) == (tracker, box, None), record

    def row():
        listed()
        runtime.refresh()
        return next(node for node in runtime.snapshot["nodes"] if node["node_id"] == tablet)
    # The box names itself while it does not know: nothing is concluded. Then it names the repeater, and is silent again.
    found = row()
    assert (found["observed_wifi_parent_id"], found["network_router_id"], found["last_wifi_parent_id"]) == (None, box, None), found
    registry.async_update_device(client.id, via_device_id=point.id)
    found = row()
    assert (found["observed_wifi_parent_id"], found["detected_link"], found["wifi_band_ghz"]) == (repeater, "wifi", 2.4), found
    registry.async_update_device(client.id, via_device_id=top.id)
    found = row()
    assert (found["observed_wifi_parent_id"], found["last_wifi_parent_id"]) == (None, repeater), found
    # After a start, a box that names the clients it sees only gives an absent one a restored tracker: the
    # client is away while the box names another one, and without news once it names nobody.
    neighbour = entities.async_get_or_create("device_tracker", "livebox", "neighbour", config_entry=other, device_id=top.id,
                                             suggested_object_id="synthetic_neighbour").entity_id
    seen = hass.states.get(tracker).last_reported.timestamp()
    for said, cause in (("home", "away"), ("unavailable", "unavailable")):
        hass.states.async_set(neighbour, said, {"source_type": "router"} if said == "home" else {}, force_update=True)
        hass.states.async_set(tracker, "unavailable", {"restored": True}, force_update=True)
        runtime.refresh()
        found = next(node for node in runtime.snapshot["nodes"] if node["node_id"] == tablet)
        assert (found["effective_status"], found["silent"]["cause"]) == ("unknown", cause), found["silent"]
        assert abs(found["silent"]["seen_at"] - seen) < 5, (found["silent"], seen)
    hass.states.async_remove(neighbour)
    await verify_heard_last(hass, runtime, entry, other, row, (box, repeater, tablet), tracker)
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": before}, options=options)
    runtime.update_topology(parse_nodes(before), runtime.observer_id)
    entities.async_clear_config_entry(other.entry_id)
    registry.async_clear_config_entry(other.entry_id)
    hass.config_entries._entries.pop(other.entry_id)
    hass.states.async_remove(tracker)
    await hass.async_block_till_done()
    await runtime.node_entities.wait()


async def verify_heard_last(hass, runtime, entry, other, row, nodes, tracker):
    """A client of an access point outside the mesh: "wired" for its router, on Wi-Fi for a listener, even once it is silent."""
    from custom_components.ha_network_center.model.topology import parse_nodes
    entities, (box, _repeater, tablet) = er.async_get(hass), nodes
    prefix, bssid, mac = "hnc_listener_02005e000001_", "02:00:00:00:04:22", "02:00:00:00:04:03"
    status, heard = (entities.async_get_or_create(domain, "mqtt", prefix + leaf, config_entry=other, suggested_object_id=f"synthetic_{leaf}").entity_id
                     for domain, leaf in (("sensor", "status"), ("device_tracker", "client_020000000403")))
    point = {"node_id": "00000000-0000-4000-8000-0000000000d4", "name": "Synthetic garage", "node_type": "access_point", "parent_id": box,
             "mac_addresses": ["02:00:00:00:04:21"], "wifi_radios": [{"band_ghz": 2.4, "networks": [{"ssid": "Synthetic-Garage", "bssid": bssid}]}]}
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": [*entry.data["nodes"], point]})
    runtime.update_topology(parse_nodes(entry.data["nodes"]), runtime.observer_id)
    runtime.listener_cache = type(runtime.listener_cache)(runtime.agent_watch.direct_listeners)
    hass.states.async_set(status, "listening", {"supported_bands": ["2.4", "5"]})
    seen = time() - 60

    def reading(state, **attributes):
        hass.states.async_set(heard, state, {"source_type": "router", "mac": mac, "bssid": bssid, "band": "2.4", "last_seen_ts": seen, **attributes})
        row()
        # The router lists it on one of its ports, as it does every client of that access point.
        hass.states.async_set(tracker, "home", {"source_type": "router", "connection": "ethernet", "frequency_band": "Wired", "mac": mac}, force_update=True)
        runtime.refresh()
        return next(node for node in runtime.snapshot["nodes"] if node["node_id"] == tablet)
    found = reading("home")
    assert (found["estimated_wifi_parent_id"], found["estimated_wifi_source"], found["reported_medium"], found["detected_link_source"]) == (
        point["node_id"], "listener", "wifi", "radio"), found
    found = reading("not_home")
    assert (found["estimated_wifi_parent_id"], found["last_wifi_parent_id"], round(found["last_wifi_at"])) == (None, point["node_id"], round(seen)), found
    assert (found["detected_link"], found["detected_link_source"], found["reported_medium"]) == ("wifi", "last_known", "wifi"), found
    for entity_id in (status, heard):
        entities.async_remove(entity_id)
        hass.states.async_remove(entity_id)
    runtime.listener_cache = type(runtime.listener_cache)(runtime.agent_watch.direct_listeners)


async def verify_contradicted_router(hass, entry):
    """A router that names itself for every client, a listener that hears them elsewhere, and the integration once it reads again."""
    from custom_components.ha_network_center.model.topology import parse_nodes
    from custom_components.ha_network_center.runtime.named_access_points import DOUBT_SECONDS, REPORTED_SECONDS
    runtime, entities = entry.runtime_data, er.async_get(hass)
    before, options = [dict(record) for record in entry.data["nodes"]], dict(entry.options)
    router, hall, *phones = (f"00000000-0000-4000-8000-0000000000e{number}" for number in range(1, 6))
    bssid, prefix = "02:00:00:00:05:22", "hnc_listener_02005e000002_"
    trackers = [entities.async_get_or_create("device_tracker", "tplink_router", f"synthetic_{key}", suggested_object_id=f"synthetic_routed_{number}").entity_id
                for number, key in enumerate(phones)]
    macs = [f"02:00:00:00:05:0{number}" for number in range(len(phones))]
    status = entities.async_get_or_create("sensor", "mqtt", prefix + "status", suggested_object_id="synthetic_second_status").entity_id
    heard = [entities.async_get_or_create("device_tracker", "mqtt", f"{prefix}client_{mac.replace(':', '')}",
                                          suggested_object_id=f"synthetic_heard_{number}").entity_id for number, mac in enumerate(macs)]
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": [
        *before, {"node_id": router, "name": "Synthetic mesh", "node_type": "router", "is_root": True, "reported_ap_name": "Mesh"},
        {"node_id": hall, "name": "Synthetic mesh hall", "node_type": "access_point", "parent_id": router, "link": "wired", "reported_ap_name": "Hall",
         "wifi_radios": [{"band_ghz": 5, "networks": [{"ssid": "Synthetic-Mesh", "bssid": bssid}]}]},
        *({"node_id": key, "name": f"Synthetic phone {number}", "link": "wifi", "mac_addresses": [macs[number]], "router_tracker": trackers[number],
           "tracker_router_id": router} for number, key in enumerate(phones))]})
    runtime.update_topology(parse_nodes(entry.data["nodes"]), runtime.observer_id)
    runtime.listener_cache = type(runtime.listener_cache)(runtime.agent_watch.direct_listeners)
    hass.states.async_set(status, "listening", {"supported_bands": ["2.4", "5"]})
    weighed = runtime.named_access_points
    # The router and the listener have agreed on that BSSID before.
    weighed.agreed = {bssid: hall}

    def rows(named, lived=0.0):
        """The clients once the router was read, ``lived`` seconds after what was followed until now."""
        for claim in weighed.claims.values():
            claim.since -= lived
            claim.elsewhere_since -= lived
        weighed._suspected.update({key: since - lived for key, since in weighed._suspected.items()})
        for number, tracker in enumerate(trackers):
            hass.states.async_set(heard[number], "home", {"source_type": "router", "mac": macs[number], "bssid": bssid, "band": "5",
                                                          "last_seen_ts": time() - 1}, force_update=True)
            hass.states.async_set(tracker, "home", {"source_type": "router", "connection": "wifi", "band": "2.4G", "ap_name": named}, force_update=True)
        runtime.refresh()
        return [next(node for node in runtime.snapshot["nodes"] if node["node_id"] == key) for key in phones]
    assert {row["observed_wifi_parent_id"] for row in rows("Mesh")} == {router}
    # The listener began to listen before what its frames prove.
    began = hass.states.get(status)
    hass.states._states[status] = type(began)(status, began.state, began.attributes, last_changed=dt_util.utcnow() - timedelta(hours=1))
    assert {row["observed_wifi_parent_id"] for row in rows("Mesh", 60)} == {router} and runtime.snapshot["access_point_doubts"] == []
    found = rows("Mesh", DOUBT_SECONDS)
    assert {(row["observed_wifi_parent_id"], row["estimated_wifi_parent_id"], row["estimated_wifi_source"], row["wifi_band_ghz"]) for row in found} == {
        (None, hall, "listener", 5.0)}, found
    # The network is told to look at it once it has lasted.
    assert runtime.snapshot["access_point_doubts"] == [] and weighed.doubted.keys() == {(router, router)}
    weighed._began[router, router] -= REPORTED_SECONDS
    rows("Mesh")
    (doubt,) = runtime.snapshot["access_point_doubts"]
    # The page of the issues is the one Home Assistant gives: its own for an integration that says nothing of one.
    issues = doubt.pop("issues_url")
    assert doubt == {"router_id": router, "access_point_id": router, "clients": 3, "domain": "tplink_router"}
    assert issues.startswith("https://github.com/home-assistant/core/issues") and issues.endswith("tplink_router%22")
    # Its integration was reloaded: it is believed at once.
    found = rows("Hall")
    assert {(row["observed_wifi_parent_id"], row["estimated_wifi_parent_id"]) for row in found} == {(hall, None)}, found
    assert runtime.snapshot["access_point_doubts"] == []
    for entity_id in (status, *heard, *trackers):
        entities.async_remove(entity_id)
        hass.states.async_remove(entity_id)
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": before}, options=options)
    runtime.update_topology(parse_nodes(before), runtime.observer_id)
    runtime.listener_cache = type(runtime.listener_cache)(runtime.agent_watch.direct_listeners)
    await hass.async_block_till_done()
    await runtime.node_entities.wait()
    print("A router that names itself for every client is overruled by a listener, and believed once its integration reads again")


async def verify_device_pages(hass, entry):
    """What Home Assistant offers on the page of a device: who made it, its room, its name, its diagnostics, its removal."""
    from homeassistant.components.config.device_registry import _async_remove_device

    from custom_components.ha_network_center.diagnostics import async_get_device_diagnostics
    from custom_components.ha_network_center.model.topology import parse_nodes
    runtime, registry, entities = entry.runtime_data, dr.async_get(hass), er.async_get(hass)
    before, options, observer = [dict(record) for record in entry.data["nodes"]], dict(entry.options), entry.data.get("observer_node_id")
    # What concerns the whole network has a device of its own, under the name of the integration.
    network = registry.async_get_device_by_identifier((DOMAIN, entry.entry_id), entry.entry_id)
    assert network.name == "Network Center" and network.entry_type == dr.DeviceEntryType.SERVICE and network.sw_version, network
    general = {entity.entity_id for entity in er.async_entries_for_device(entities, network.id)}
    assert {"sensor.ha_network_center", "sensor.ha_network_center_wan", "event.ha_network_center_network_changes",
            "switch.ha_network_center_maintenance", "switch.ha_network_center_address_sweep"} <= general, general
    assert not [entity.entity_id for entity in er.async_entries_for_config_entry(entities, entry.entry_id) if entity.device_id is None]
    assert hass.states.get("sensor.ha_network_center").attributes["friendly_name"] == "Network Center Local network"
    carrier, carried = "00000000-0000-4000-8000-0000000000c1", "00000000-0000-4000-8000-0000000000c2"
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": [
        *before, {"node_id": carrier, "name": "Synthetic shelf", "is_root": True, "mac_addresses": ["02:00:00:00:03:01"]},
        {"node_id": carried, "name": "Synthetic lamp", "parent_id": carrier, "mac_addresses": ["02:00:00:00:03:02"]}]},
        options={**options, "identity_profiles": {carried: {"manufacturer": "Example Works", "model": "EX-1"}}})
    runtime.update_topology(parse_nodes(entry.data["nodes"]), runtime.observer_id)
    await hass.async_block_till_done()
    await runtime.node_entities.wait()
    runtime.refresh()

    def page(node):
        return registry.async_get_device_by_identifier((DOMAIN, f"{entry.entry_id}_{node}"), entry.entry_id)
    lamp = page(carried)
    assert (lamp.manufacturer, lamp.model) == ("Example Works", "EX-1"), lamp
    assert lamp.configuration_url == f"homeassistant://ha_network_center?view=topology&equipment={carried}"
    # A name and a room chosen on that page become those of the record.
    room = ar.async_get(hass).async_create("Synthetic attic")
    registry.async_update_device(lamp.id, name_by_user="Synthetic lantern", area_id=room.id)
    await hass.async_block_till_done()
    await runtime.registry_lifecycle.pending
    await runtime.node_entities.wait()
    record = next(record for record in entry.data["nodes"] if record["node_id"] == carried)
    assert (record["name"], record["area_id"]) == ("Synthetic lantern", room.id), record
    lamp = page(carried)
    assert (lamp.name, lamp.name_by_user, lamp.area_id) == ("Synthetic lantern", None, room.id), lamp
    told = await async_get_device_diagnostics(hass, entry, lamp)
    assert told["known"] and not [name for name in ("Synthetic", "02:00", carried, carrier) if name in str(told)], told
    # Home Assistant removes from that page an equipment nothing depends on, and refuses the others with a reason.
    assert entry.supports_remove_device
    for refused in (network, page(carrier)):
        try:
            await _async_remove_device(hass, MagicMock(), {"id": 1, "device_id": refused.id})
        except HomeAssistantError as err:
            assert "Network Center" in str(err) or "integration" in str(err), err
        else:
            raise AssertionError("A device others depend on was removed")
        assert registry.async_get(refused.id) is not None
    answered = MagicMock()
    await _async_remove_device(hass, answered, {"id": 1, "device_id": lamp.id})
    answered.send_message.assert_called_once()
    assert page(carried) is None and carried not in str(entry.data["nodes"]) and carried not in str(entry.options.get("identity_profiles"))
    (trace,) = [kept for kept in registry._deleted_devices.values() if kept.id == lamp.id]
    assert (trace.connections, trace.name_by_user, trace.area_id) == (set(), None, None), trace
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": before, "observer_node_id": observer}, options=options)
    runtime.update_topology(parse_nodes(before), runtime.observer_id)
    await hass.async_block_till_done()
    await runtime.node_entities.wait()


async def verify_native_localization(hass):
    names = {
        "en": "Local network", "fr": "Réseau local", "es": "Red local", "it": "Rete locale",
        "de": "Lokales Netzwerk", "ca": "Xarxa local", "nl": "Lokaal netwerk", "pl": "Sieć lokalna",
        "pt-BR": "Rede local", "hu": "Helyi hálózat", "ro": "Rețea locală", "sv": "Lokalt nätverk",
        "cs": "Místní síť", "da": "Lokalt netværk", "nb": "Lokalt nettverk", "fi": "Lähiverkko",
        "uk": "Локальна мережа",
    }
    from custom_components.ha_network_center.const import CATALOG_LANGUAGES
    assert set(names) == {"en", *CATALOG_LANGUAGES}
    prefix = f"component.{DOMAIN}"
    for language, name in names.items():
        entities = await async_get_translations(hass, language, "entity", [DOMAIN])
        assert entities[f"{prefix}.entity.sensor.lan_status.name"] == name
        for entity_id, key in (
            ("sensor.ha_network_center", "lan_status"),
            ("sensor.ha_network_center_wan", "wan_status"),
        ):
            state = hass.states.get(entity_id)
            assert state.attributes["device_class"] == "enum"
            assert er.async_get(hass).async_get(entity_id).translation_key == key
            assert all(f"{prefix}.entity.sensor.{key}.state.{option}" in entities
                       for option in state.attributes["options"])
        assert entities[f"{prefix}.entity.switch.lan_maintenance.name"]
        assert entities[f"{prefix}.entity.sensor.node_status.state_attributes.reason.state.no_response"]
        options = await async_get_translations(hass, language, "options", [DOMAIN])
        assert options[f"{prefix}.options.step.init.menu_options.wan"]
        assert options[f"{prefix}.options.step.init.menu_options.sidebar"]
        assert options[f"{prefix}.options.step.sidebar.data.show_sidebar_panel"]
        issues = await async_get_translations(hass, language, "issues", [DOMAIN])
        assert "{references}" in issues[f"{prefix}.issues.missing_sources.fix_flow.step.init.description"]
        errors = await async_get_translations(hass, language, "exceptions", [DOMAIN])
        assert errors[f"{prefix}.exceptions.invalid_stored_configuration.message"]
        assert "{count}" in errors[f"{prefix}.exceptions.address_alert_dependents.message"]
        assert options[f"{prefix}.options.step.supervision.data.backbone_ip_alert"]
    print(f"Home Assistant loaded native entity, options, exception and Repairs catalogs for {len(names)} locales")


async def verify_language_change(hass, entry):
    """Another language of Home Assistant is taken without a reload: the alert texts, the device of the network and the sidebar title."""
    from homeassistant.components.frontend import DATA_PANELS
    from custom_components.ha_network_center.const import PANEL_PATH
    runtime, prefix = entry.runtime_data, f"component.{DOMAIN}.exceptions"

    def shown():
        device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, entry.entry_id), entry.entry_id)
        return device.name, hass.data[DATA_PANELS][PANEL_PATH].sidebar_title, runtime.address_alert_text["reserve"], runtime.rule_text["connected"]

    english = shown()
    assert english[:2] == ("Network Center", "Network Center"), english
    await hass.config.async_update(language="fr")
    await hass.async_block_till_done(wait_background_tasks=True)
    french = shown()
    words = await async_get_translations(hass, "fr", "exceptions", [DOMAIN])
    assert french[:2] == ("Centre réseau", "Centre réseau"), french
    assert french[2] == words[f"{prefix}.address_alert_reserve.message"] != english[2], french
    assert french[3] != english[3], french
    assert runtime.alert_writer is not None and entry.runtime_data is runtime and entry.state.value == "loaded"
    await hass.config.async_update(language="en")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert shown() == english, shown()
    print("Home Assistant language changed: the alert texts, the device of the network and the sidebar title followed without a reload")


async def verify_backup_and_removal(hass, entry):
    """Exercise the native settings flows without a sidebar or an external service."""
    import yaml
    manager = SectionedOptions(hass.config_entries.options)

    async def open_step(name, *, backup=False):
        result = await manager.async_init(entry.entry_id)
        for step in (("backup", name) if backup else (*menu_path(name), name)):
            assert step in result["menu_options"], result
            result = await manager.async_configure(result["flow_id"], {"next_step_id": step})
        return result

    async def submit(form, fields):
        return await manager.async_configure(form["flow_id"], fields)

    async def exported(name):
        form = await open_step(name, backup=True)
        assert form["step_id"] == "export_document"
        content = next(iter(form["data_schema"].schema)).default()
        assert (await submit(form, {"yaml": content}))["type"] == FlowResultType.CREATE_ENTRY
        return yaml.safe_load(content)

    async def restore(document):
        form = await open_step("restore_settings", backup=True)
        preview = await submit(form, {"yaml": yaml.safe_dump(document)})
        assert preview["step_id"] == "confirm_restore", preview
        assert (await submit(preview, {}))["type"] == FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()

    initial = await exported("export_settings")
    assert await exported("export_graph") == initial["topology"]
    assert (await open_step("previous_backup", backup=True))["reason"] == "no_backup"
    root, child = [f"00000000-0000-0000-0001-{i:012d}" for i in (1, 2)]
    graph = {**initial["topology"], "observer_node_id": root, "nodes": [
        {"name": "Synthetic root", "node_id": root, "is_root": True},
        {"name": "Synthetic child", "node_id": child, "parent_id": root},
    ]}
    form = await open_step("restore_settings", backup=True)
    form = await submit(form, {"yaml": "broken"})
    assert form["errors"]["base"] == "invalid_topology"
    graph["nodes"][1]["state_entity"] = "binary_sensor.synthetic_unfit"
    hass.states.async_set("binary_sensor.synthetic_unfit", "on", {"device_class": "motion"})
    form = await submit(form, {"yaml": yaml.safe_dump(graph)})
    assert form["errors"]["base"] == "incompatible_source", form
    assert form["description_placeholders"]["missing"] == "binary_sensor.synthetic_unfit", form
    hass.states.async_remove("binary_sensor.synthetic_unfit")
    del graph["nodes"][1]["state_entity"]
    form = await submit(form, {"yaml": yaml.safe_dump(graph)})
    assert form["description_placeholders"]["added"] == "2"
    assert (await submit(form, {}))["type"] == FlowResultType.CREATE_ENTRY
    assert await exported("previous_backup") == initial
    # What the records lost, as a version up to 2026.12.4.4 left it among the options, moves to the data of the entry and leaves with its record.
    lost = {record["node_id"]: {"at": time(), "service_entities": [{"entity_id": "sensor.synthetic_gone", "id": "gone", "platform": "demo"}]}
            for record in entry.data["nodes"]}
    hass.config_entries.async_update_entry(entry, options={**entry.options, "lost_sources": lost})
    await hass.async_block_till_done()
    assert entry.data["lost_sources"] == lost and "lost_sources" not in entry.options, (entry.data.get("lost_sources"), entry.options)
    assert {row["node_id"] for row in entry.runtime_data.get_snapshot()["lost_sources"]} == lost.keys()
    form = await submit(await open_step("remove_node"), {"node_id": root})
    assert "Synthetic child" in form["description_placeholders"]["children"]
    with patch.object(hass.config_entries, "async_update_entry", wraps=hass.config_entries.async_update_entry) as write:
        assert (await submit(form, {}))["type"] == FlowResultType.CREATE_ENTRY
    removal = next(call.kwargs["data"] for call in write.call_args_list if "data" in call.kwargs)
    assert len(removal["nodes"]) == 1 and removal["lost_sources"].keys() == lost.keys() - {root}, "the record and what it had lost leave in one write"
    assert entry.data["observer_node_id"] is None and len(entry.data["nodes"]) == 1
    assert entry.data["nodes"][0].get("parent_id") is None
    # The native supervision form asks once before a lower retention cuts the incident history.
    # The two delays kept in seconds are typed as durations, as Home Assistant's own field sends them.
    answers = {"failure_grace_seconds": {"minutes": 2}, "connectivity_max_age_default": {"minutes": 5}, "incident_retention_days": 1,
               "incident_history_limit": 50, "stale_fault_days": 3, "address_sweep_minutes": 5, "backbone_ip_alert": False}
    with patch.object(entry.runtime_data.journal, "would_remove", return_value=3):
        warned = await submit(await open_step("supervision"), answers)
        assert warned["errors"] == {"base": "retention_removes"} and warned["description_placeholders"]["removed"] == "3", warned
        assert entry.options.get("incident_retention_days") != 1
        assert (await submit(warned, answers))["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options["incident_retention_days"] == 1 and entry.runtime_data.journal.retention_seconds == 86400
    # Raising it again removes nothing: it is saved without a question.
    assert (await submit(await open_step("supervision"), {**answers, "incident_retention_days": 30,
                                                          "incident_history_limit": 500}))["type"] == FlowResultType.CREATE_ENTRY
    from custom_components.ha_network_center.const import SHOW_SIDEBAR_PANEL
    backup = await exported("export_settings")
    backup["supervision"][SHOW_SIDEBAR_PANEL] = False
    # Alert rules and typed identities come back with the rest of the settings.
    rules = {"area:synthetic_area": {"minutes": 15, "recovery": True, "connected": False, "digest": False}}
    profiles = {"mac:02:00:00:00:00:09": {"manufacturer": "Synthetic Co.", "model": "Box 2"}}
    backup["supervision"].update(alert_rules=rules, identity_profiles=profiles, thresholds={"response_slow_ms": 150})
    await restore(backup)
    assert entry.options[SHOW_SIDEBAR_PANEL] is False
    assert entry.options["alert_rules"] == rules and entry.options["identity_profiles"] == profiles, entry.options
    assert entry.options["thresholds"] == {"response_slow_ms": 150} and entry.runtime_data.thresholds["response_slow_ms"] == 150
    assert (await exported("export_settings"))["supervision"] == backup["supervision"]
    # A backup made before they were carried says nothing about them: the current ones stay.
    earlier = {**backup, "supervision": {k: v for k, v in backup["supervision"].items()
                                         if k not in ("alert_rules", "identity_profiles", "thresholds")}}
    await restore(earlier)
    assert entry.options["alert_rules"] == rules and entry.options["identity_profiles"] == profiles, entry.options
    assert entry.options["thresholds"] == {"response_slow_ms": 150}, entry.options
    # A backup that says they are not set removes them.
    backup["supervision"].update(alert_rules=None, identity_profiles=None, thresholds=None)
    await restore(backup)
    assert not {"alert_rules", "identity_profiles", "thresholds"} & entry.options.keys(), entry.options
    assert entry.runtime_data.thresholds["response_slow_ms"] == 100
    await verify_partial_restore(hass, entry, backup, open_step, submit)
    await restore(backup)
    await verify_whole_backup(hass, entry, exported, restore)
    await restore(initial)
    assert await exported("export_settings") == initial


async def verify_partial_restore(hass, entry, backup, open_step, submit):
    """Restore a backup that names what this Home Assistant does not hold, then let one of the entities appear."""
    import copy

    import yaml
    root, child = [f"00000000-0000-0000-0002-{i:012d}" for i in (1, 2)]
    before = {key: value for key, value in entry.options.items()}
    elsewhere = copy.deepcopy(backup)
    elsewhere["topology"] = {"schema_version": 1, "observer_node_id": None, "nodes": [
        {"name": "Synthetic router", "node_id": root, "is_root": True, "node_type": "router"},
        {"name": "Synthetic NAS", "node_id": child, "parent_id": root, "state_entity": "binary_sensor.synthetic_elsewhere",
         "state_source": "entity", "service_entities": ["sensor.synthetic_elsewhere_https"], "router_tracker": "device_tracker.synthetic_elsewhere",
         "tracker_router_id": root, "device_id": "synthetic-device-elsewhere", "area_id": "synthetic_room_elsewhere",
         "label_ids": ["synthetic_label_elsewhere"]}]}
    # A setting this backup does not name, as one made before it appeared, and a sensor that is not here.
    del elsewhere["supervision"]["show_sidebar_panel"]
    elsewhere["supervision"]["wan_latency_entity"] = "sensor.synthetic_latency_elsewhere"
    form = await submit(await open_step("restore_settings", backup=True), {"yaml": yaml.safe_dump(elsewhere)})
    assert form["step_id"] == "confirm_partial_restore", form
    told = form["description_placeholders"]
    assert told["entities"] == ("binary_sensor.synthetic_elsewhere, device_tracker.synthetic_elsewhere, sensor.synthetic_elsewhere_https, "
                                "sensor.synthetic_latency_elsewhere"), told
    assert (told["places"], told["devices"]) == ("synthetic_label_elsewhere, synthetic_room_elsewhere", "Synthetic NAS"), told
    assert (told["added"], told["settings"], told["kept"]) == ("2", "1", "1"), told
    assert entry.options == before and child not in {record["node_id"] for record in entry.data["nodes"]}, "a preview writes nothing"
    assert (await submit(form, {}))["type"] == FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["show_sidebar_panel"] is False and entry.options["wan_latency_entity"] == "sensor.synthetic_latency_elsewhere", entry.options

    def stored():
        return next(record for record in entry.data["nodes"] if record["node_id"] == child)

    assert not {"state_entity", "router_tracker", "area_id"} & stored().keys() and not stored()["label_ids"], stored()
    assert stored()["device_id"] == "synthetic-device-elsewhere"
    runtime = entry.runtime_data
    runtime.refresh()
    lost = {row["node_id"]: set(row["fields"]) for row in runtime.snapshot["lost_sources"]}
    assert lost == {child: {"state_entity", "service_entities", "router_tracker"}}, lost
    assert runtime.snapshot["wan"]["quality"]["latency"] == "missing", runtime.snapshot["wan"]
    # The integration that provides the entity is set up afterwards: the record reads it again by itself.
    found = er.async_get(hass).async_get_or_create("binary_sensor", "demo", "synthetic-elsewhere", suggested_object_id="synthetic_elsewhere",
                                                   original_device_class="connectivity")
    for _ in range(60):
        await hass.async_block_till_done()
        if stored().get("state_entity"):
            break
        await asyncio.sleep(0.05)
    assert (stored()["state_entity"], stored()["state_source"]) == ("binary_sensor.synthetic_elsewhere", "entity"), stored()
    er.async_get(hass).async_remove(found.entity_id)
    await hass.async_block_till_done()
    print("Partial restore verified: what is missing is named, kept apart and given back once it exists")


def watch_stored_settings(hass):
    """Collect every option the integration really stores during the journeys, whatever code writes it."""
    stored, write = set(), hass.config_entries.async_update_entry

    def watched(item, **changes):
        if item.domain == DOMAIN:
            stored.update(changes.get("options") or {})
        return write(item, **changes)

    hass.config_entries.async_update_entry = watched
    return stored


def verify_stored_settings(stored):
    """Every option stored during the journeys is one the full backup carries, or leaves out for a stated reason."""
    from custom_components.ha_network_center.panel.backup import CARRIED_OPTIONS, LOCAL_OPTIONS

    assert stored <= {*CARRIED_OPTIONS, *LOCAL_OPTIONS}, f"stored and unknown to the backup: {stored - {*CARRIED_OPTIONS, *LOCAL_OPTIONS}}"
    print(f"Every stored setting is known to the backup: {len(stored)} seen")


async def verify_whole_backup(hass, entry, exported, restore):
    """Restore a configuration that holds every option and every field of an equipment, then restart on it."""
    import json
    from unittest.mock import AsyncMock, patch

    from homeassistant.helpers import area_registry as ar, label_registry as lr

    from custom_components.ha_network_center.panel.backup import LOCAL_OPTIONS
    # Read by its place: the packaged integration is tested without the repository on the path.
    samples = runpy.run_path(str(Path(__file__).resolve().parents[1] / "tests/panel/backup_samples.py"))
    observer = samples["OBSERVER"]
    devices, entities, before = dr.async_get(hass), er.async_get(hass), await exported("export_settings")
    # What the samples refer to exists here: two devices, a room, a label and each entity.
    ids = {name: devices.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("synthetic", name)}, name=name).id
           for name in ("synthetic_backup_device", "synthetic_backup_report")}
    room, label = ar.async_get(hass).async_create("Synthetic area"), lr.async_get(hass).async_create("Synthetic label")
    assert (room.id, label.label_id) == ("synthetic_area", "synthetic_label")
    text = json.dumps({"nodes": samples["RECORDS"], "options": samples["OPTIONS"]})
    for name, key in ids.items():
        text = text.replace(f'"{name}"', f'"{key}"')
    whole = json.loads(text)
    monitors = ("sensor.synthetic_backup_host", "sensor.synthetic_backup_https", "sensor.synthetic_backup_dns")
    for entity_id in monitors:
        entities.async_get_or_create("sensor", "uptime_kuma", entity_id, suggested_object_id=entity_id.partition(".")[2], translation_key="status")
    others = sorted({word for word in text.split('"') if word.partition(".")[2].startswith("synthetic_backup_")} - set(monitors)) + [
        "notify.synthetic_phone"]
    for entity_id in (*monitors, *others):
        domain = entity_id.partition(".")[0]
        attributes = ({"device_class": "connectivity"} if domain == "binary_sensor" else
                      {"unit_of_measurement": {"power": "W", "latency": "ms"}.get(entity_id.rpartition("_")[2], "Mbit/s"),
                       "device_class": {"power": "power", "latency": "duration"}.get(entity_id.rpartition("_")[2], "data_rate")}
                      if domain == "sensor" and entity_id not in monitors else {})
        hass.states.async_set(entity_id, "1" if attributes and domain == "sensor" else "on", attributes)
    whole_backup = {"backup_version": 1, "supervision": whole["options"], "topology": {
        "schema_version": 1, "observer_node_id": observer, "nodes": whole["nodes"]}}
    # The samples turn the scheduled scans, the sweep and the probes on: nothing is scanned nor sent from here.
    from custom_components.ha_network_center.addresses.monitor import AddressMonitor
    from custom_components.ha_network_center.runtime.inventory_monitor import InventoryMonitor
    with patch.object(AddressMonitor, "tick", AsyncMock()), patch.object(InventoryMonitor, "tick", AsyncMock()):
        await restore(whole_backup)

        def same(place):
            # What is known of this Home Assistant alone is no part of a backup, and stays through a restore.
            found = {key: value for key, value in entry.options.items() if key not in LOCAL_OPTIONS and whole["options"].get(key) != value}
            assert entry.options.keys() >= whole["options"].keys() and not found, (place, found, whole["options"].keys() - entry.options.keys())
            stored = {record["node_id"]: record for record in entry.data["nodes"]}
            wrong = {record["name"]: {key: (value, stored[record["node_id"]].get(key)) for key, value in record.items()
                                      if stored[record["node_id"]].get(key) != value} for record in whole["nodes"]}
            assert not any(wrong.values()) and len(stored) == len(whole["nodes"]), (place, wrong)
            assert entry.data["observer_node_id"] == observer

        same("restored")
        again = await exported("export_settings")
        assert again["supervision"] == whole["options"], again["supervision"]
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        same("after a restart")
        assert await exported("export_settings") == again
        await restore(before)
    for entity_id in (*monitors, *others):
        hass.states.async_remove(entity_id)
    for entity_id in monitors:
        entities.async_remove(entity_id)
    for key in ids.values():
        devices.async_remove_device(key)
    ar.async_get(hass).async_delete(room.id)
    lr.async_get(hass).async_delete(label.label_id)
    await hass.async_block_till_done()
    print(f"Whole backup restored on the exact Core: {len(whole['options'])} options, {len(whole['nodes'])} equipment, "
          f"{len({key for record in whole['nodes'] for key in record})} fields")


async def verify_decided_while_paused(hass, entry, http, token):
    """What is decided during a pause shows at once in the panel and in Home Assistant, on what was read when it began."""
    runtime, graph = entry.runtime_data, entry.data["nodes"]
    numbers = iter(range(1, 100))
    node = next(record["node_id"] for record in graph if runtime.topology.nodes[UUID(record["node_id"])].importance not in ("ignored", "observe"))
    switch = er.async_get(hass).async_get_entity_id("switch", DOMAIN, f"{entry.entry_id}_{node}_maintenance")
    assert runtime.paused_since is not None and hass.states.get(switch).state == "off", switch
    opened, told = dict(runtime.incidents), []
    stop = hass.bus.async_listen("*", lambda event: told.append(event.event_type) if event.event_type.startswith("ha_network_center_") else None)
    async with http.ws_connect("http://127.0.0.1:18123/api/websocket") as ws:
        await ws.receive_json()
        await ws.send_json({"type": "auth", "access_token": token})
        assert (await ws.receive_json())["type"] == "auth_ok"

        async def ask(command, **values):
            number = next(numbers)
            await ws.send_json({"id": number, "type": f"ha_network_center/{command}", **values})
            while (answer := await ws.receive_json())["id"] != number:
                published.append(answer)
            await hass.async_block_till_done()
            return answer

        def row():
            return next(item for item in runtime.get_snapshot()["nodes"] if item["node_id"] == node)

        published = []
        assert (await ask("subscribe_topology", removals=True))["success"]
        read, revision = row(), runtime.get_snapshot()["revision"]
        with patch.object(runtime, "_read_sources", side_effect=AssertionError("a source is read during the pause")):
            # From the panel: the answer, the subscription and the Home Assistant switch say it.
            held = (await ask("set_maintenance", enabled=True, node_ids=[node], duration_seconds=3600))["result"]
            assert row()["maintenance"] and row()["effective_status"] == "maintenance" and hass.states.get(switch).state == "on"
            assert held["revision"] > revision and next(item for item in held["nodes"] if item["node_id"] == node)["maintenance"]
            assert (await ask("undo_maintenance", token=held["undo"]))["success"]
            assert row() == read and hass.states.get(switch).state == "off"
            assert any("event" in item for item in published), "the open panel received it"
            # From the switches of Home Assistant, for one device then for the network.
            for entity_id, shown in ((switch, lambda: row()["maintenance"]),
                                     ("switch.ha_network_center_maintenance", lambda: runtime.get_snapshot()["global_maintenance"])):
                for service, state in (("turn_on", "on"), ("turn_off", "off")):
                    await hass.services.async_call("switch", service, {"entity_id": entity_id}, blocking=True)
                    await hass.async_block_till_done()
                    assert hass.states.get(entity_id).state == state and shown() is (state == "on"), (entity_id, state)
            assert (await ask("set_switched_off", node_id=node, enabled=True))["success"]
            assert row()["effective_status"] == "powered_off"
            assert (await ask("set_switched_off", node_id=node, enabled=False))["success"]
            assert row() == read
            # It ends at its hour, although nothing is read.
            assert (await ask("set_maintenance", enabled=True, node_ids=[node], duration_seconds=60))["success"]
            runtime.maintenance[UUID(node)] = time() + 1
            runtime.refresh()
            assert row()["maintenance"]
            for _ in range(40):
                if not row()["maintenance"]:
                    break
                await asyncio.sleep(0.1)
            await hass.async_block_till_done()
            assert row() == read and hass.states.get(switch).state == "off" and runtime._maintenance_end is None
    stop()
    assert runtime.refresh_failure is None and runtime.incidents == opened and not told, (runtime.refresh_failure, told)
    # One that lasts is still shown, and still timed, after a restart during the pause.
    runtime.set_maintenance(True, UUID(node), duration=3600)
    print("Pause: maintenance, its undo, its end and a declared switch-off show at once, from the panel and from Home Assistant")
    return node, switch


async def verify_late_integration(hass, entry):
    """A start during a pause, the integration of one equipment being late: read once it answers, then frozen like the rest."""
    from custom_components.ha_network_center.runtime import late_sources

    record = next(item for item in entry.data["nodes"] if item.get("state_entity") and not item.get("inventory_hidden")
                  and (state := hass.states.get(item["state_entity"])) is not None and state.state == "on")
    source = hass.states.get(record["state_entity"])

    def shown():
        return next(item for item in entry.runtime_data.get_snapshot()["nodes"] if item["node_id"] == record["node_id"])["own_status"]

    assert await hass.config_entries.async_unload(entry.entry_id)
    hass.states.async_remove(source.entity_id)
    with patch.object(late_sources, "SETTLE_SECONDS", 0.2):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        runtime = entry.runtime_data
        assert runtime.paused_since is not None and shown() == "unknown", shown()
        # Its integration comes back without a value first, as most do.
        hass.states.async_set(source.entity_id, "unavailable", source.attributes)
        await asyncio.sleep(0.5)
        assert shown() == "unknown"
        hass.states.async_set(source.entity_id, "on", source.attributes)
        for _ in range(40):
            await asyncio.sleep(0.1)
            if shown() != "unknown":
                break
        assert shown() == "online", shown()
        hass.states.async_set(source.entity_id, "unavailable", source.attributes)
        hass.states.async_set(source.entity_id, "off", source.attributes)
        await asyncio.sleep(0.5)
        assert shown() == "online" and runtime.refresh_failure is None, "what a pause has read is frozen"
    hass.states.async_set(source.entity_id, "on", source.attributes)
    print("Pause: an integration back after the start is read once, then frozen")


async def verify_paused_listeners(hass, entry):
    """During a pause, a listener whose source is turned off is emptied until it confirms it.

    Real Core, a registered slot of a synthetic listener and an ``mqtt.publish`` service that
    stands for the broker, whose first call fails: no radio and no broker are involved. The
    slot is written on the topic the contract derives from the listener's identifier.
    """
    from homeassistant.components.mqtt.services import MQTT_PUBLISH_SCHEMA

    from custom_components.ha_network_center.sources import listeners
    from custom_components.ha_network_center.sources.provider_settings import DISABLED_SOURCES

    runtime = entry.runtime_data
    assert runtime.paused_since is not None and not runtime.listener_clearing.armed
    registry = er.async_get(hass)
    slot = registry.async_get_or_create("text", "mqtt", "hnc_listener_a1b2c3d4e5f6_bssids_1",
                                        suggested_object_id="hnc_listener_a1b2c3d4e5f6_bssids_1").entity_id
    calls = []

    async def publish(call):
        assert call.data["topic"] == "ha_network_center/listener/a1b2c3d4e5f6/bssids/1/set", call.data["topic"]
        assert (call.data["qos"], call.data["retain"]) == (1, False)
        # The message is one this Core's own MQTT service accepts.
        MQTT_PUBLISH_SCHEMA(dict(call.data))
        calls.append(call.data["payload"])
        if len(calls) == 1:
            raise TimeoutError
        # The listener applies the value and publishes its slot back.
        hass.states.async_set(slot, call.data["payload"])

    assert not hass.services.has_service("mqtt", "publish"), "the smoke test stands for the broker itself"
    hass.services.async_register("mqtt", "publish", publish)

    async def emptied(within):
        for _ in range(int(within / 0.1)):
            if hass.states.get(slot).state == "":
                return True
            await asyncio.sleep(0.1)
        return False

    async def set_source(off):
        options = {**entry.options, DISABLED_SOURCES: [listeners.LISTENER_SOURCE] if off else []}
        hass.config_entries.async_update_entry(entry, options=options)
        await hass.async_block_till_done()

    held = "020000000041"
    hass.states.async_set(slot, held)
    before = dict(entry.options)
    try:
        await set_source(True)
        assert runtime.paused_since is not None and runtime.listener_clearing.armed
        assert calls == [""] and hass.states.get(slot).state == held, "the first clear failed: the listener keeps its slot"
        assert await emptied(listeners.CLEAR_RETRY_SECONDS + 5), "the failed clear is tried again during the pause"
        assert calls == ["", ""] and runtime.paused_since is not None
        # A listener that went offline and comes back with its former slot is emptied too.
        hass.states.async_set(slot, "unavailable")
        hass.states.async_set(slot, held)
        assert await emptied(2) and calls == ["", "", ""], (calls, hass.states.get(slot).state)
        # The source turned on again ends the watch: nothing is cleared any more.
        await set_source(False)
        assert not runtime.listener_clearing.armed
        hass.states.async_set(slot, held)
        await hass.async_block_till_done()
        await asyncio.sleep(0.3)
        assert hass.states.get(slot).state == held and len(calls) == 3
        # A reload in that state arms the watch again, and the unload before it left nothing behind.
        await set_source(True)
        assert await emptied(2)
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert not runtime.listener_clearing.armed and entry.runtime_data.listener_clearing.armed
    finally:
        hass.config_entries.async_update_entry(entry, options=before)
        await hass.async_block_till_done()
        hass.services.async_remove("mqtt", "publish")
        registry.async_remove(slot)
        hass.states.async_remove(slot)
        await hass.async_block_till_done()
    assert not entry.runtime_data.listener_clearing.armed


async def main():
    with TemporaryDirectory() as config:
        if package := os.environ.get("HA_NETWORK_CENTER_PACKAGE"):
            with ZipFile(package) as archive:
                archive.extractall(config)
        else:
            Path(config, "custom_components").symlink_to(
                Path.cwd() / "custom_components", target_is_directory=True
            )
        hass = HomeAssistant(config)
        loader.async_setup(hass)
        # Use a dedicated container with no published port.
        await async_from_config_dict({"frontend": {}, "recorder": {"commit_interval": 0}, "history": {}, "http": {"server_port": 18123}, "automation": [NIGHT]}, hass)
        await hass.async_start()
        from custom_components.ha_network_center.alerts import alert_delivery
        from custom_components.ha_network_center.inventory import lifecycle
        # Each registry change and each alert is checked right after it: nothing is gathered here.
        lifecycle.SETTLE_SECONDS = 0
        alert_delivery.GROUP_SECONDS = 0
        try:
            result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
            assert result["type"] == FlowResultType.FORM, result
            result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
            assert result["type"] == FlowResultType.CREATE_ENTRY, result
            entry = result["result"]
            assert entry.state.value == "loaded", entry.state
            stored = watch_stored_settings(hass)
            await verify_native_localization(hass)
            await verify_language_change(hass, entry)
            await verify_backup_and_removal(hass, entry)
            from custom_components.ha_network_center.const import ASSET_URL, CATALOG_LANGUAGES, CATALOG_URL, CHARTS_URL, MIN_CORE, PANEL_PATH, SHOW_SIDEBAR_PANEL
            from custom_components.ha_network_center.model.topology import parse_nodes
            from custom_components.ha_network_center.diagnostics import async_get_config_entry_diagnostics
            from custom_components.ha_network_center.inventory.discovery import candidates as registry_candidates
            from custom_components.ha_network_center.sources.organization import organization

            expected_core = os.environ.get("HA_NETWORK_CENTER_EXPECTED_CORE", MIN_CORE)
            assert __version__ == expected_core, f"Running Core {__version__}, expected {expected_core}"
            if package:
                assert Path(parse_nodes.__code__.co_filename).resolve().is_relative_to(config)
            device = dr.async_get(hass).async_get_or_create(
                config_entry_id=entry.entry_id, name="Synthetic registry device",
                connections={(dr.CONNECTION_NETWORK_MAC, "02:00:00:00:00:01")},
            )

            manager = SectionedOptions(hass.config_entries.options)

            async def open_options(step):
                menu = await manager.async_init(entry.entry_id)
                for group in menu_path(step):
                    menu = await manager.async_configure(menu["flow_id"], {"next_step_id": group})
                assert step in menu["menu_options"], menu
                form = await manager.async_configure(menu["flow_id"], {"next_step_id": step})
                fields = probatio.to_field_list(form["data_schema"], custom_serializer=cv.custom_serializer)
                assert fields
                return form

            # Simulate the cache supplied by loaded Core DHCP without starting a network watcher.
            from homeassistant.components.dhcp.models import DATA_DHCP, DHCPData, DhcpMatchers
            original_data = dict(entry.data)
            test_node = {"node_id": str(UUID(int=430)), "ip":"192.0.2.43", "name":"Cache fixture"}
            hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes":[test_node]})
            dhcp_cache = DHCPData(DhcpMatchers(set(), {}, {}))
            dhcp_cache.address_data["020000000001"] = {"ip":"192.0.2.43", "hostname":"fixture"}
            hass.data[DATA_DHCP] = dhcp_cache
            hass.config.components.add("dhcp")
            try:
                form = await open_options("dhcp_preview")
                assert "device_id" not in entry.data["nodes"][0]
                applied = await manager.async_configure(form["flow_id"], {"node_id":test_node["node_id"]})
                assert applied["type"] == FlowResultType.CREATE_ENTRY, applied
                assert entry.data["nodes"][0] == {**test_node, "device_id":device.id, "yaml_key":"cache-fixture"}
            finally:
                hass.config.components.remove("dhcp")
                hass.data.pop(DATA_DHCP)
                hass.config_entries.async_update_entry(entry, data=original_data)
                entry.runtime_data.update_topology(parse_nodes(original_data["nodes"]), None)

            async def set_sidebar(enabled):
                form = await open_options("sidebar")
                runtime = entry.runtime_data
                result = await manager.async_configure(form["flow_id"], {SHOW_SIDEBAR_PANEL: enabled})
                assert result["type"] == FlowResultType.CREATE_ENTRY, result
                await hass.async_block_till_done()
                assert entry.runtime_data is runtime
                # The panel stays reachable from the integration's card; only the sidebar entry follows the option.
                panel = hass.data[DATA_PANELS][PANEL_PATH]
                assert (panel.sidebar_title is not None) is enabled and panel.config_panel_domain == "ha_network_center", panel.to_response()

            assert async_panel_exists(hass, PANEL_PATH)
            await set_sidebar(False)
            await hass.auth.async_create_user("Smoke test owner")
            admin = await hass.auth.async_get_owner()
            read_only = await hass.auth.async_create_user("Smoke test user", group_ids=[GROUP_ID_USER])
            async with aiohttp.ClientSession() as client:
                async with client.get(f"http://127.0.0.1:18123{ASSET_URL}") as response:
                    assert response.status == 200, response.status
                    bundle = await response.text()
                    for suffix in ("-overview", "-tree", "-explorer", "-constellation", "-diagram", "-wifi", "-incidents", "-conflicts", "-summary"):
                        assert f"network-center{suffix}-card" in bundle
                # The quality charts module is served beside the bundle, with its licence notices.
                async with client.get(f"http://127.0.0.1:18123{CHARTS_URL}") as response:
                    assert response.status == 200, response.status
                    charts = await response.text()
                    assert "drawQualityCharts" in charts and "Apache ECharts" in charts
                # English comes with the bundle; each other language is a script served beside it.
                assert "topologyMessagesFr" not in bundle and "Centre réseau" not in bundle, "the bundle must carry English only"
                for language in CATALOG_LANGUAGES:
                    async with client.get(f"http://127.0.0.1:18123{CATALOG_URL.format(language=language)}") as response:
                        assert response.status == 200, (language, response.status)
                        catalog = await response.text()
                        assert catalog.startswith(f'"use strict";haNetworkCenterCatalog("{language}",'), (language, catalog[:60])

                # Validate inventory, activation scope and retry behavior against the real Core registry.
                wifi_registry = er.async_get(hass)
                candidate = wifi_registry.async_get_or_create("sensor", "mobile_app", "test_bssid",
                    suggested_object_id="test_bssid", disabled_by=er.RegistryEntryDisabler.INTEGRATION)
                for actor, allowed_wifi in ((read_only, False), (admin, True)):
                    wifi_refresh = await hass.auth.async_create_refresh_token(actor, "http://localhost")
                    async with client.ws_connect("http://127.0.0.1:18123/api/websocket") as wifi_ws:
                        await wifi_ws.receive_json()
                        await wifi_ws.send_json({"type":"auth","access_token":hass.auth.async_create_access_token(wifi_refresh)})
                        assert (await wifi_ws.receive_json())["type"] == "auth_ok"
                        for seq in (1, 2):
                            await wifi_ws.send_json({"id":seq,"type":"ha_network_center/wifi_sources",
                                "enable":[candidate.entity_id, "sensor.unrelated"]})
                            response = await wifi_ws.receive_json()
                            assert response["success"] == allowed_wifi
                            if allowed_wifi:
                                assert response["result"]["enabled"] == ([candidate.entity_id] if seq == 1 else [])
                                assert "sensor.unrelated" in response["result"]["skipped"]
                            else:
                                assert wifi_registry.async_get(candidate.entity_id).disabled_by is not None
                wifi_registry.async_remove(candidate.entity_id)

                for user, allowed in ((admin, True), (read_only, False)):
                    refresh = await hass.auth.async_create_refresh_token(user, "http://localhost")
                    token = hass.auth.async_create_access_token(refresh)
                    async with client.ws_connect("http://127.0.0.1:18123/api/websocket") as ws:
                        assert (await ws.receive_json())["type"] == "auth_required"
                        await ws.send_json({"type": "auth", "access_token": token})
                        assert (await ws.receive_json())["type"] == "auth_ok"
                        await ws.send_json({"id": 1, "type": "ha_network_center/get_topology"})
                        snapshot = await ws.receive_json()
                        assert snapshot["success"] == allowed, snapshot
                        if not allowed:
                            for command_id, command in (
                                (2, {"type": "ha_network_center/export_topology"}),
                                (3, {"type": "ha_network_center/import_topology", "mode": "merge", "yaml": ""}),
                                (4, {"type": "ha_network_center/set_maintenance", "enabled": True}),
                                (5, {"type": "ha_network_center/get_node",
                                     "node_id": "00000000-0000-0000-0000-000000000001"}),
                                (6, {"type":"ha_network_center/place_clients","target":"00000000-0000-0000-0000-000000000001","mode":"network","text":"example"}),
                                (7, {"type": "ha_network_center/set_switched_off",
                                     "node_id": "00000000-0000-0000-0000-000000000001", "enabled": True}),
                                (8, {"type": "ha_network_center/setting_preview",
                                     "node_id": "00000000-0000-0000-0000-000000000001", "changes": {"sleepy": True}}),
                                (9, {"type": "ha_network_center/tracking_preview",
                                     "node_ids": ["00000000-0000-0000-0000-000000000001"], "tracking": "observe"}),
                                (10, {"type": "ha_network_center/undo_maintenance", "token": "0" * 32}),
                            ):
                                await ws.send_json({"id": command_id, **command})
                                denied = await ws.receive_json()
                                assert denied["error"]["code"] == "unauthorized", denied
                            continue
                        await ws.send_json({"id": 2, "type": "ha_network_center/subscribe_topology", "incremental": True})
                        assert (await ws.receive_json())["success"]
                        assert (await ws.receive_json())["event"]["nodes"] == []
                        # The first tree is set as a fixture: no command replaces the whole tree.
                        from custom_components.ha_network_center.model.topology import parse_nodes
                        first = [{"node_id": "00000000-0000-0000-0000-000000000001", "name": "Synthetic device", "is_root": True}]
                        hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": first, "observer_node_id": first[0]["node_id"]})
                        entry.runtime_data.update_topology(parse_nodes(first), UUID(first[0]["node_id"]))
                        event = await ws.receive_json()
                        assert event["event"]["nodes"][0]["name"] == "Synthetic device", event
                        assert event["event"]["observer_node_id"] == event["event"]["nodes"][0]["node_id"]
                        initial_revision = event["event"]["revision"]
                        entry.runtime_data.set_maintenance(True)
                        patch = (await ws.receive_json())["event"]
                        assert patch["base_revision"] == initial_revision and patch["changes"]["global_maintenance"]
                        assert "nodes" not in patch and "name" not in next(iter(patch["node_changes"].values()))
                        entry.runtime_data.set_maintenance(False)
                        assert not (await ws.receive_json())["event"]["changes"]["global_maintenance"]
                        await entry.runtime_data.node_entities.wait()
                        entity_registry = er.async_get(hass)
                        registry = dr.async_get(hass)
                        identifier = f"{entry.entry_id}_{entry.data['nodes'][0]['node_id']}"
                        root_device = registry.async_get_device_by_identifier(("ha_network_center", identifier), entry.entry_id)
                        node_entities = {
                            role: entity_registry.async_get_entity_id(domain, "ha_network_center", f"{identifier}_{role}")
                            for domain, role in (("sensor", "status"), ("binary_sensor", "connectivity"),
                                                 ("switch", "maintenance"))
                        }
                        assert all(node_entities.values())
                        assert hass.states.get(node_entities["status"]).state == "unknown"
                        assert hass.states.get(node_entities["connectivity"]).state == "unknown"
                        assert hass.states.get(node_entities["maintenance"]).state == "off"
                        await ws.send_json({
                            "id": 4, "type": "ha_network_center/get_node", "include_network_info": True,
                            "node_id": "00000000-0000-0000-0000-000000000001",
                        })
                        node_result = await ws.receive_json()
                        detail = node_result["result"]["node"]
                        assert detail["effective_status"] == "unknown"
                        # Without a presence source the published row says what is missing.
                        assert entry.runtime_data.snapshot["nodes"][0]["silent"] == {"cause": "none"}
                        assert detail["network_info"]["oui"] == []
                        assert detail["status_entity"] == node_entities["status"]
                        assert detail["own_status"] == "unknown"
                        assert detail["reason"] == "insufficient_evidence"
                        assert detail["state_entity"] is None
                        assert detail["incident_ids"] == []
                        await ws.send_json({"id": 5, "type": "ha_network_center/get_incidents"})
                        assert (await ws.receive_json())["result"]["incidents"] == []
                        await ws.send_json({"id": 6, "type": "ha_network_center/get_candidates"})
                        discovered = (await ws.receive_json())["result"]
                        assert discovered["total"] == 1
                        assert discovered["candidates"][0]["device_id"] == device.id
                        await ws.send_json({"id": 7, "type": "unsubscribe_events", "subscription": 2})
                        assert (await ws.receive_json())["success"]
                        await ws.send_json({"id": 8, "type": "ha_network_center/export_topology"})
                        original = (await ws.receive_json())["result"]["yaml"]
                        update = {
                            "type": "ha_network_center/import_topology", "mode": "replace",
                            "yaml": original.replace("Synthetic device", "Imported device"),
                        }
                        await ws.send_json({"id": 9, **update})
                        preview = (await ws.receive_json())["result"]
                        assert preview["diff"]["updated"] == 1
                        assert preview["diff"]["changes"] == [{"kind": "updated", "name": "Imported device", "fields": ["name"]}]
                        assert entry.data["nodes"][0]["name"] == "Synthetic device"
                        await ws.send_json({"id": 10, **update, "confirmation": "0" * 64})
                        assert (await ws.receive_json())["error"]["code"] == "revision_conflict"
                        await ws.send_json({"id": 11, **update, "confirmation": preview["confirmation"]})
                        assert (await ws.receive_json())["result"]["applied"]
                        assert entry.data["nodes"][0]["name"] == "Imported device"
                        await entry.runtime_data.node_entities.wait()
                        assert registry.async_get(root_device.id).name == "Imported device"
                        assert hass.states.get(node_entities["status"]).state == "unknown"
                        await ws.send_json({"id": 12, "type": "ha_network_center/export_topology", "backup": True})
                        assert (await ws.receive_json())["result"]["yaml"] == original
                        await ws.send_json({"id": 13, **update, "confirmation": preview["confirmation"]})
                        assert (await ws.receive_json())["error"]["code"] == "revision_conflict"
                        await ws.send_json({
                            "id": 14, "type": "ha_network_center/set_maintenance", "enabled": True,
                            "node_id": entry.data["nodes"][0]["node_id"], "duration_seconds": 900,
                        })
                        timed = (await ws.receive_json())["result"]["nodes"][0]
                        assert timed["maintenance"] and timed["maintenance_until"] is not None
                        await ws.send_json({
                            "id": 15, "type": "ha_network_center/set_maintenance", "enabled": False,
                            "node_id": entry.data["nodes"][0]["node_id"],
                        })
                        assert not (await ws.receive_json())["result"]["nodes"][0]["maintenance"]
                        await ws.send_json({
                            "id": 16, "type": "ha_network_center/import_topology", "mode": "merge",
                            "yaml": "private_yaml_sentinel: [",
                        })
                        assert (await ws.receive_json())["error"]["code"] == "invalid_topology"
                        # A keyed tree YAML merge adds a branch; replaying it changes nothing.
                        branch = {
                            "type": "ha_network_center/import_topology", "mode": "merge", "yaml": """
schema_version: 1
nodes:
  synthetic-gateway:
    name: Synthetic imported gateway
    role: gateway
    root: true
  synthetic-switch:
    name: Synthetic imported switch
    role: switch
    uplink: {parent: synthetic-gateway, type: ethernet}
  synthetic-client:
    name: Synthetic imported client
    uplink: {parent: synthetic-switch, type: ethernet, speed_mbps: 1000}
  synthetic-wifi:
    name: Synthetic Wi-Fi client
    uplink: {parent: synthetic-gateway, type: wifi}
""",
                        }
                        await ws.send_json({"id": 17, **branch})
                        preview = (await ws.receive_json())["result"]
                        assert preview["diff"]["added"] == 4
                        assert not preview["diff"]["observer_changed"]
                        assert "legacy" not in preview
                        await ws.send_json({"id": 18, **branch, "confirmation": preview["confirmation"]})
                        assert (await ws.receive_json())["result"]["applied"]
                        imported = {node["name"]: node for node in entry.data["nodes"]}
                        assert imported["Synthetic imported client"]["parent_id"] == imported["Synthetic imported switch"]["node_id"]
                        assert imported["Synthetic Wi-Fi client"]["link"] == "wifi"
                        await ws.send_json({"id": 19, **branch})
                        assert (await ws.receive_json())["result"]["diff"]["added"] == 0
                        await ws.send_json({"id": 20, "type": "ha_network_center/export_topology", "backup": True})
                        rollback = {"type": "ha_network_center/import_topology", "mode": "replace",
                                    "yaml": (await ws.receive_json())["result"]["yaml"]}
                        await ws.send_json({"id": 21, **rollback})
                        recovery = (await ws.receive_json())["result"]
                        assert recovery["diff"]["removed"] == 4
                        await ws.send_json({"id": 22, **rollback, "confirmation": recovery["confirmation"]})
                        assert (await ws.receive_json())["result"]["applied"]
                        assert len(entry.data["nodes"]) == 1
                        await verify_placements(ws, entry, device.id)
                        # Two changes in one event loop turn must survive native Recorder with their own sources.
                        from homeassistant.components.recorder import get_instance
                        from custom_components.ha_network_center.storage.journal import record_change
                        entity = er.async_get(hass).async_get_entity_id("event", DOMAIN, f"{entry.entry_id}_network_changes")
                        node_key = entry.data["nodes"][0]["node_id"]
                        for kind in ("review_confirmed", "review_rejected"):
                            record_change(hass, entry.entry_id, kind, key=node_key, name="Synthetic equipment",
                                          node=node_key, sources=["manual"])
                        await hass.async_block_till_done()
                        await get_instance(hass).async_block_till_done()
                        history_request = {"type": "history/history_during_period", "entity_ids": [entity],
                                           "start_time": (datetime.now(UTC) - timedelta(days=1)).isoformat(),
                                           "include_start_time_state": False, "significant_changes_only": False}
                        await ws.send_json({"id": 899, **history_request})
                        response = await ws.receive_json()
                        entries = [r for r in response["result"][entity] if r.get("a", {}).get("equipment_name") == "Synthetic equipment"]
                        assert [r["a"]["event_type"] for r in entries] == ["review_confirmed", "review_rejected"], entries
                        assert len({r["a"]["change_id"] for r in entries}) == 2
                        assert entries[0]["s"] < entries[1]["s"] and all(r["a"]["sources"] == ["manual"] for r in entries)
                        await ws.send_json({"id": 900, "type": "ha_network_center/network_quality", "days": 1})
                        quality = await ws.receive_json()
                        assert quality["success"], quality
                        for network in quality["result"]["networks"].values():
                            assert abs(network["available"] + network["down"] + network["unknown"] - 86400) < 1
                        # The aggregate that dates a run Home Assistant did not close finds the
                        # last row of the status sensors in a span, and nothing in an empty one.
                        from custom_components.ha_network_center.history.network_quality import _last_status_rows
                        moment = datetime.now(UTC).timestamp()
                        dated = await get_instance(hass).async_add_executor_job(
                            _last_status_rows, hass, ["sensor.ha_network_center", "sensor.ha_network_center_wan"],
                            {0: (moment - 3600, moment + 60), 1: (0.0, 1.0)})
                        assert set(dated) == {0} and moment - 3600 < dated[0] < moment + 60, dated
                        # Journal: today's lines assembled from Recorder, each recorded change once.
                        today = dt_util.now().date().isoformat()
                        await ws.send_json({"id": 950, "type": "ha_network_center/journal_day", "date": today})
                        day = await ws.receive_json()
                        assert day["success"], day
                        lines = [line for line in day["result"]["entries"] if line["name"] == "Synthetic equipment"]
                        assert [line["kind"] for line in lines] == ["review_rejected", "review_confirmed"], lines
                        assert all(line["family"] == "discovery" for line in lines) and day["result"]["malformed"] == 0
                        await ws.send_json({"id": 951, "type": "ha_network_center/journal_day", "node_id": node_key})
                        own = await ws.receive_json()
                        assert own["success"] and {line["kind"] for line in own["result"]["entries"]} >= {"review_confirmed"}, own
                        await ws.send_json({"id": 952, "type": "ha_network_center/journal_day", "date": "2026-02-30"})
                        assert (await ws.receive_json())["error"]["code"] == "invalid_format"
                        # A reload ends open subscriptions explicitly so the browser subscribes again.
                        await ws.send_json({"id": 961, "type": "ha_network_center/subscribe_topology", "incremental": True})
                        assert (await ws.receive_json())["success"]
                        assert "nodes" in (await ws.receive_json())["event"]
                        assert await hass.config_entries.async_reload(entry.entry_id)
                        closed = await ws.receive_json()
                        assert closed["id"] == 961 and closed["event"] == {"unloaded": True}, closed
                        await ws.send_json({"id": 962, "type": "ha_network_center/subscribe_topology", "incremental": True})
                        assert (await ws.receive_json())["success"]
                        assert len((await ws.receive_json())["event"]["nodes"]) == len(entry.data["nodes"])
                        await ws.send_json({"id": 963, "type": "unsubscribe_events", "subscription": 962})
                        while (answer := await ws.receive_json())["id"] == 962:
                            # A revision published before the subscription ended.
                            continue
                        assert answer["success"]
                        assert not entry.runtime_data.subscription_closers
                        await ws.send_json({"id": 964, **history_request})
                        persisted = (await ws.receive_json())["result"][entity]
                        assert all(any(r["s"] == item["s"] and r.get("a") == item["a"] for r in persisted) for item in entries)
                        # Import and backup: the full settings backup, restored through the options flow.
                        await ws.send_json({"id": 965, "type": "ha_network_center/export_topology", "settings": True})
                        settings_backup = (await ws.receive_json())["result"]["yaml"]
                        assert "backup_version: 1" in settings_backup and "supervision:" in settings_backup
                        await verify_maintenance_undone(hass, entry, ws, node_entities["maintenance"])
            maintenance = "switch.ha_network_center_maintenance"
            assert hass.states.get(maintenance).state == "off"
            await hass.services.async_call("switch", "turn_on", {"entity_id": maintenance}, blocking=True)
            assert hass.states.get(maintenance).state == "on"
            assert hass.states.get("sensor.ha_network_center").state == "maintenance"
            await hass.services.async_call("switch", "turn_off", {"entity_id": maintenance}, blocking=True)
            assert hass.states.get(maintenance).state == "off"
            hass.states.async_set("binary_sensor.synthetic", "off", {"device_class": "connectivity"})
            records = [{
                **entry.data["nodes"][0],
                "state_entity": "binary_sensor.synthetic",
                "grace_period": 0,
            }]
            hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": records})
            entry.runtime_data.update_topology(parse_nodes(records), entry.runtime_data.observer_id)
            incident_id = next(iter(entry.runtime_data.incidents.values())).incident_id
            snapshot = entry.runtime_data.get_snapshot()
            assert snapshot["incidents"][0]["affected"] == [records[0]["node_id"]]
            assert snapshot["nodes"][0]["source"] == "entity"
            assert snapshot["configuration_revision"] > 0
            assert hass.states.get(node_entities["status"]).state == "offline"
            assert hass.states.get(node_entities["connectivity"]).state == "off"
            assert await hass.config_entries.async_unload(entry.entry_id)
            assert not async_panel_exists(hass, PANEL_PATH)
            assert getattr(entry, "runtime_data", None) is None
            assert await hass.config_entries.async_setup(entry.entry_id)
            assert entry.options[SHOW_SIDEBAR_PANEL] is False
            assert async_panel_exists(hass, PANEL_PATH) and hass.data[DATA_PANELS][PANEL_PATH].sidebar_title is None
            await set_sidebar(True)
            diagnostics = await async_get_config_entry_diagnostics(hass, entry)
            assert diagnostics["active_incident_count"] == 1
            assert "Synthetic device" not in str(diagnostics)
            assert entry.runtime_data.snapshot["nodes"][0]["name"] == "Imported device"
            assert entry.runtime_data.observer_id is not None
            assert next(iter(entry.runtime_data.incidents.values())).incident_id == incident_id
            runtime = entry.runtime_data
            node_id = next(iter(runtime.topology.nodes))
            await hass.services.async_call(
                "switch", "turn_on", {"entity_id": node_entities["maintenance"]}, blocking=True,
            )
            assert hass.states.get(node_entities["maintenance"]).state == "on"
            # Under maintenance the connectivity entity keeps saying what is read, never "unknown".
            assert hass.states.get(node_entities["connectivity"]).state == "off"
            assert not runtime.incidents
            assert runtime.journal.resolved[-1].resolution == "suppressed"
            refresh = await hass.auth.async_create_refresh_token(admin, "http://localhost")
            async with aiohttp.ClientSession() as client:
                async with client.ws_connect("http://127.0.0.1:18123/api/websocket") as ws:
                    assert (await ws.receive_json())["type"] == "auth_required"
                    await ws.send_json({"type": "auth", "access_token": hass.auth.async_create_access_token(refresh)})
                    assert (await ws.receive_json())["type"] == "auth_ok"
                    await ws.send_json({"id": 1, "type": "ha_network_center/get_incidents", "state": "resolved", "limit": 1})
                    history = (await ws.receive_json())["result"]
                    assert history["total"] == 1
                    assert history["incidents"][0]["incident_id"] == str(incident_id)
                    assert history["incidents"][0]["resolved_at"] >= history["incidents"][0]["opened_at"]
                    severity = history["incidents"][0]["severity"]
                    other_severity = "normal" if severity == "critical" else "critical"
                    await ws.send_json({
                        "id": 2, "type": "ha_network_center/get_incidents", "state": "resolved", "offset": 1,
                    })
                    assert (await ws.receive_json())["result"]["incidents"] == []
                    for command_id, condition, total in ((3, severity, 1), (4, other_severity, 0)):
                        await ws.send_json({
                            "id": command_id, "type": "ha_network_center/get_incidents", "state": "resolved",
                            "severity": condition, "limit": 1,
                        })
                        filtered = (await ws.receive_json())["result"]
                        assert filtered["total"] == len(filtered["incidents"]) == total
                    for command_id, ids, expected in ((5, [], 0), (6, [history["incidents"][0]["cause"]], 1)):
                        await ws.send_json({"id": command_id, "type": "ha_network_center/get_incidents",
                                            "state": "resolved", "node_ids": ids, "limit": 1})
                        assert (await ws.receive_json())["result"]["total"] == expected
            assert await hass.config_entries.async_unload(entry.entry_id)
            assert await hass.config_entries.async_setup(entry.entry_id)
            runtime = entry.runtime_data
            assert runtime.snapshot["nodes"][0]["maintenance"]
            assert not runtime.incidents
            runtime.set_maintenance(True, node_id, duration=1)
            runtime.set_maintenance(True, duration=1)
            deadline = runtime.global_maintenance_until
            await hass.services.async_call("switch", "turn_on", {"entity_id": maintenance}, blocking=True)
            assert runtime.global_maintenance_until == deadline
            resumed = asyncio.Event()

            def on_update():
                if runtime.incidents:
                    resumed.set()

            runtime.listeners.add(on_update)
            try:
                async with asyncio.timeout(8):
                    await resumed.wait()
            finally:
                runtime.listeners.discard(on_update)
            assert not runtime.snapshot["global_maintenance"]
            assert hass.states.get(maintenance).state == "off"
            assert not runtime.snapshot["nodes"][0]["maintenance"]
            assert next(iter(runtime.incidents.values())).incident_id != incident_id
            with TestCase().assertNoLogs("custom_components.ha_network_center.runtime.coordinator", level="DEBUG"):
                runtime.refresh()
                runtime.refresh()
            unchanged = hass.states.get(node_entities["status"]).last_reported
            child_uuid = "00000000-0000-0000-0000-000000000002"
            child = {"node_id": child_uuid, "parent_id": str(node_id), "name": "Synthetic child",
                     "device_id": device.id}
            runtime.update_topology(parse_nodes([*records, child]), runtime.observer_id)
            await runtime.node_entities.wait()
            # Exercise state subscription, evidence projection and manual-parent precedence.
            radio = "02:00:00:00:00:02"
            reported_root = {**records[0], "node_type": "router", "radio_bssids": radio}
            mobile = {**child, "parent_id": None, "bssid_entity": "sensor.test_radio",
                      "tracker_router_id": str(node_id), "router_tracker": "device_tracker.test_client"}
            runtime.update_topology(parse_nodes([reported_root, mobile]), runtime.observer_id)
            hass.states.async_set("device_tracker.test_client", "home")
            hass.states.async_set("sensor.test_radio", radio)
            await hass.async_block_till_done()
            projected = runtime.snapshot["nodes"][1]
            assert projected["network_router_id"] == projected["observed_wifi_parent_id"] == str(node_id)
            assert projected["parent_id"] is None
            runtime.update_topology(parse_nodes([reported_root, {**mobile, "parent_id": str(node_id)}]), runtime.observer_id)
            assert runtime.snapshot["nodes"][1]["observed_wifi_parent_id"] is None
            for band, expected in (("2G", 2.4), ("6G", 6), ("MLO", None)):
                hass.states.async_set("device_tracker.test_client", "home", {"band": band})
                await hass.async_block_till_done()
                assert runtime.snapshot["nodes"][1]["wifi_band_ghz"] == expected
            runtime.update_topology(parse_nodes([*records, child]), runtime.observer_id)
            await runtime.node_entities.wait()
            child_identifier = f"{entry.entry_id}_{child_uuid}"
            child_device = registry.async_get_device_by_identifier(("ha_network_center", child_identifier), entry.entry_id)
            assert child_device.via_device_id == root_device.id
            child_status = entity_registry.async_get_entity_id("sensor", "ha_network_center", f"{child_identifier}_status")
            assert child_status
            branch_id = entity_registry.async_get_entity_id("sensor", "ha_network_center", f"{identifier}_branch")
            assert branch_id
            branch = hass.states.get(branch_id)
            assert branch.state == "degraded"
            assert branch.attributes["counts"]["total"] == 2
            assert branch.attributes["counts"]["known"] == 1
            assert "observed" not in branch.attributes["counts"] and "ignored" not in branch.attributes["counts"]
            assert branch.attributes["primary_cause_id"] == str(node_id)
            assert runtime.snapshot["lan"]["counts"]["unknown"] == 1
            assert runtime.snapshot["nodes"][0]["branch"]["status"] == branch.state
            assert hass.states.get(node_entities["status"]).last_reported == unchanged
            entity_registry.async_update_entity(child_status, disabled_by=er.RegistryEntryDisabler.USER)
            await hass.async_block_till_done()
            runtime.update_topology(parse_nodes([*records, {**child, "name": "Renamed child"}]), runtime.observer_id)
            await runtime.node_entities.wait()
            assert entity_registry.async_get(child_status).disabled_by == er.RegistryEntryDisabler.USER
            assert hass.states.get(child_status) is None
            # A branch where everything is only observed supervises nothing: its sensor goes, the Journal says
            # so once, and the sensor comes back with supervision.
            changes = entity_registry.async_get_entity_id("event", "ha_network_center", f"{entry.entry_id}_network_changes")
            observed = [{**record, "importance": "ignored"} for record in (*records, child)]
            runtime.update_topology(parse_nodes(observed), runtime.observer_id)
            await runtime.node_entities.wait()
            await hass.async_block_till_done()
            assert entity_registry.async_get(branch_id) is None and hass.states.get(branch_id) is None
            withdrawn = hass.states.get(changes).attributes
            assert (withdrawn["event_type"], withdrawn["facts"]) == ("entities_withdrawn", {"entities": ["branch"]}), withdrawn
            told = hass.states.get(changes).state
            runtime.update_topology(parse_nodes([{**record, "name": record["name"] + " "} for record in observed]),
                                    runtime.observer_id)
            await runtime.node_entities.wait()
            await hass.async_block_till_done()
            assert hass.states.get(changes).state == told
            runtime.update_topology(parse_nodes([*records, child]), runtime.observer_id)
            await runtime.node_entities.wait()
            await hass.async_block_till_done()
            assert entity_registry.async_get_entity_id("sensor", "ha_network_center", f"{identifier}_branch") == branch_id
            assert hass.states.get(branch_id).state == "degraded"
            runtime.update_topology(parse_nodes(records), runtime.observer_id)
            await runtime.node_entities.wait()
            await hass.async_block_till_done()
            assert registry.async_get(child_device.id) is None
            assert registry.async_get(device.id) is not None
            assert entity_registry.async_get(child_status) is None
            assert hass.states.get(child_status) is None
            assert entity_registry.async_get(branch_id) is None
            assert hass.states.get(branch_id) is None
            assert hass.states.get("sensor.ha_network_center").attributes["counts"]["total"] == 1
            assert hass.states.get(node_entities["status"]).state == "offline"
            hass.states.async_set("binary_sensor.synthetic", "on", {"device_class": "connectivity"})
            hass.states.async_set("binary_sensor.synthetic_wan", "off", {"device_class": "connectivity"})
            hass.states.async_set("sensor.synthetic_download", "20", {"unit_of_measurement": "MB/s"})
            hass.states.async_set("sensor.synthetic_latency", "0.024", {"unit_of_measurement": "s"})
            hass.states.async_set("sensor.synthetic_power", "0.05", {"unit_of_measurement": "kW"})
            hass.states.async_set("sensor.synthetic_traffic", "8", {"unit_of_measurement": "MB/s"})
            hass.states.async_set("switch.synthetic_power", "on")
            wan_form = await open_options("wan")
            result = await manager.async_configure(wan_form["flow_id"], {
                "wan_connectivity_entity": "binary_sensor.synthetic_wan",
                "wan_download_entity": "sensor.synthetic_latency",
            })
            assert result["errors"]["wan_download_entity"] == "incompatible_source", result
            result = await manager.async_configure(wan_form["flow_id"], {
                "wan_connectivity_entity": "binary_sensor.synthetic_wan",
                "wan_download_entity": "sensor.synthetic_download",
                "wan_latency_entity": "sensor.synthetic_latency",
                "wan_connectivity_max_age": {"minutes": 2},
            })
            assert result["type"] == FlowResultType.CREATE_ENTRY, result
            await hass.async_block_till_done()
            assert runtime is entry.runtime_data
            assert hass.states.get("sensor.ha_network_center").state == "ok"
            wan = hass.states.get("sensor.ha_network_center_wan")
            assert wan.state == "offline"
            assert wan.attributes["metrics"]["download"]["value"] == 160
            assert wan.attributes["metrics"]["latency"]["value"] == 24
            assert not runtime.incidents

            form = await open_options("add_node")
            result = await manager.async_configure(form["flow_id"], {
                "name": "Synthetic configured switch", "node_type": "switch", "parent_id": str(node_id),
                "grace_period": 45,
                "device_id": device.id, "state_entity": "binary_sensor.synthetic",
                "power_switch": "switch.synthetic_power", "power_sensor": "sensor.synthetic_power",
                "traffic_sensor": "sensor.synthetic_traffic",
            })
            assert result["type"] == FlowResultType.CREATE_ENTRY, result
            added = entry.data["nodes"][-1]
            assert added["device_id"] == device.id
            assert added["parent_id"] == str(node_id)
            assert runtime.snapshot["nodes"][-1]["power_watts"] == 50
            assert runtime.snapshot["nodes"][-1]["traffic_mbps"] == 64
            assert runtime.snapshot["nodes"][0]["traffic_mbps"] is None
            revision = runtime.revision
            hass.states.async_set("sensor.synthetic_traffic", "0", {"unit_of_measurement": "MB/s"})
            hass.states.async_set("sensor.synthetic_power", "0.06", {"unit_of_measurement": "kW"})
            hass.states.async_set("sensor.synthetic_latency", "0.032", {"unit_of_measurement": "s"})
            await hass.async_block_till_done()
            assert runtime.revision == revision + 1
            assert runtime.snapshot["nodes"][-1]["power_watts"] == 60
            assert runtime.snapshot["wan"]["metrics"]["latency"]["value"] == 32
            assert runtime.snapshot["nodes"][-1]["traffic_mbps"] == 0
            hass.states.async_set("sensor.synthetic_traffic", "unavailable", {"unit_of_measurement": "MB/s"})
            await hass.async_block_till_done()
            assert runtime.snapshot["nodes"][-1]["traffic_mbps"] is None
            await runtime.node_entities.wait()
            form = await open_options("choose_node")
            result = await manager.async_configure(form["flow_id"], {"node_id": added["node_id"]})
            result = await manager.async_configure(result["flow_id"], {
                **{key: value for key, value in added.items() if key not in ("node_id","yaml_key","speed_mbps")},
                "name": "Synthetic reconfigured switch", "link":"wired", "speed_mbps":"2500",
            })
            assert result["type"] == FlowResultType.CREATE_ENTRY, result
            assert runtime.snapshot["nodes"][-1]["speed_mbps"] == 2500
            assert entry.data["nodes"][-1]["node_id"] == added["node_id"]
            form = await open_options("observer")
            result = await manager.async_configure(form["flow_id"], {"observer_node_id": added["node_id"]})
            assert result["type"] == FlowResultType.CREATE_ENTRY, result
            assert str(runtime.observer_id) == added["node_id"]
            form = await open_options("wan")
            result = await manager.async_configure(form["flow_id"], {})
            assert result["type"] == FlowResultType.CREATE_ENTRY, result
            await hass.async_block_till_done()
            assert hass.states.get("sensor.ha_network_center_wan").state == "not_configured"
            candidate = registry.async_get_or_create(
                config_entry_id=entry.entry_id, name="Synthetic discovery candidate",
                connections={(dr.CONNECTION_NETWORK_MAC, "02:00:00:00:00:02")},
            )
            discovered_connectivity = entity_registry.async_get_or_create(
                "binary_sensor", "template", "synthetic_discovery_connectivity",
                device_id=candidate.id, suggested_object_id="synthetic_discovery_connectivity",
            )
            discovered_power = entity_registry.async_get_or_create(
                "sensor", "template", "synthetic_discovery_power",
                device_id=candidate.id, suggested_object_id="synthetic_discovery_power",
            )
            hass.states.async_set(discovered_connectivity.entity_id, "on", {"device_class": "connectivity"})
            hass.states.async_set(discovered_power.entity_id, "25", {
                "device_class": "power", "unit_of_measurement": "W",
            })
            form = await open_options("discover")
            draft = await manager.async_configure(form["flow_id"], {"device_id": candidate.id})
            suggested = {
                field.schema: (field.description or {}).get("suggested_value")
                for field in form_fields(draft)
            }
            assert suggested["name"] == "Synthetic discovery candidate"
            assert suggested["state_entity"] == discovered_connectivity.entity_id
            assert suggested["power_sensor"] == discovered_power.entity_id

            hide_form = await open_options("discovery_exclusions")
            stale_form = await open_options("discovery_exclusions")
            options_before = dict(entry.options)
            result = await manager.async_configure(hide_form["flow_id"], {
                "discovery_excluded_devices": [candidate.id],
            })
            assert result["type"] == FlowResultType.CREATE_ENTRY, result
            assert all(entry.options[key] == value for key, value in options_before.items())
            result = await manager.async_configure(stale_form["flow_id"], {})
            assert result["reason"] == "configuration_changed", result
            result = await manager.async_configure(draft["flow_id"], {
                "name": "Synthetic adopted device", "node_type": "access_point",
            })
            assert result["reason"] == "configuration_changed", result

            assert await hass.config_entries.async_unload(entry.entry_id)
            assert await hass.config_entries.async_setup(entry.entry_id)
            runtime = entry.runtime_data
            assert entry.options["discovery_excluded_devices"] == [candidate.id]
            hidden_menu = await manager.async_init(entry.entry_id)
            assert "discover" not in hidden_menu["menu_options"], hidden_menu

            refresh = await hass.auth.async_create_refresh_token(admin, "http://localhost")
            async with aiohttp.ClientSession() as client:
                async with client.ws_connect("http://127.0.0.1:18123/api/websocket") as ws:
                    assert (await ws.receive_json())["type"] == "auth_required"
                    await ws.send_json({"type": "auth", "access_token": hass.auth.async_create_access_token(refresh)})
                    assert (await ws.receive_json())["type"] == "auth_ok"
                    await ws.send_json({"id": 1, "type": "ha_network_center/get_candidates"})
                    assert (await ws.receive_json())["result"]["total"] == 0
                    restore_form = await open_options("discovery_exclusions")
                    result = await manager.async_configure(restore_form["flow_id"], {})
                    assert result["type"] == FlowResultType.CREATE_ENTRY, result
                    await ws.send_json({"id": 2, "type": "ha_network_center/get_candidates"})
                    candidates = (await ws.receive_json())["result"]["candidates"]
                    assert [item["device_id"] for item in candidates] == [candidate.id]

            form = await open_options("discover")
            draft = await manager.async_configure(form["flow_id"], {"device_id": candidate.id})
            alternate = entity_registry.async_get_or_create(
                "binary_sensor", "template", "synthetic_discovery_alternate",
                device_id=candidate.id, suggested_object_id="synthetic_discovery_alternate",
            )
            hass.states.async_set(alternate.entity_id, "off", {"device_class": "connectivity"})
            form = await open_options("discover")
            other_draft = await manager.async_configure(form["flow_id"], {"device_id": candidate.id})
            suggested = {
                field.schema: (field.description or {}).get("suggested_value")
                for field in form_fields(other_draft)
            }
            assert suggested["state_entity"] is None
            discovery_input = {
                "name": "Synthetic adopted device", "node_type": "access_point",
                "parent_id": str(node_id), "state_entity": discovered_connectivity.entity_id,
                "power_sensor": discovered_power.entity_id,
            }
            result = await manager.async_configure(draft["flow_id"], discovery_input)
            assert result["type"] == FlowResultType.CREATE_ENTRY, result
            await runtime.node_entities.wait()
            adopted = entry.data["nodes"][-1]
            assert adopted["device_id"] == candidate.id
            assert adopted["parent_id"] == str(node_id)
            assert runtime.snapshot["nodes"][-1]["power_watts"] == 25
            result = await manager.async_configure(other_draft["flow_id"], discovery_input)
            assert result["reason"] == "configuration_changed", result
            menu = await manager.async_init(entry.entry_id)
            assert "discover" not in menu["menu_options"], menu
            duplicate_form = await open_options("add_node")
            result = await manager.async_configure(duplicate_form["flow_id"], {
                "name": "Synthetic duplicate registry association", "device_id": candidate.id,
            })
            assert result["errors"] == {"device_id": "duplicate_device", "identity": "duplicate_device"}, result
            # What the Core refuses before the form reads it names the place of the value: the panel finds the field by it.
            try:
                await manager.async_configure(duplicate_form["flow_id"], {"name": "Synthetic delay", "connectivity_max_age": 604801, "absence_alert_minutes": 43201})
            except InvalidData as refused:
                sentences = refused.schema_errors["base"]
            assert len(sentences) == 2 and all(any(f"'{place}'" in said for said in sentences)
                                               for place in ("presence.connectivity_max_age", "alerts.absence_alert_minutes")), sentences

            ping_device = registry.async_get_or_create(
                config_entry_id=entry.entry_id, name="Synthetic connectivity-only device",
                identifiers={("ping", "synthetic-connectivity-only")},
            )
            ping = entity_registry.async_get_or_create(
                "binary_sensor", "ping", "synthetic_discovery_ping",
                device_id=ping_device.id, original_device_class="connectivity",
            )
            disabled = entity_registry.async_get_or_create(
                "binary_sensor", "template", "synthetic_discovery_disabled",
                device_id=ping_device.id, original_device_class="connectivity",
            )
            entity_registry.async_update_entity(disabled.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
            assert hass.states.get(ping.entity_id) is None
            from custom_components.ha_network_center.inventory.discovery import suggested_sources
            from custom_components.ha_network_center.inventory.network_inventory import preview as inventory_preview
            from custom_components.ha_network_center.sources.withdrawn import Withdrawn
            assert ping_device.id not in {r["device_id"] for r in registry_candidates(hass, runtime.topology)}
            assert ping_device.id not in {r["device"] for r in inventory_preview(hass, entry)["rows"]}
            assert suggested_sources(hass, ping_device.id) == {
                "state_entity": ping.entity_id, "state_source": "ping_entity",
            }

            # A connectivity-only child is still available for manual supervision.
            child_registry_device = registry.async_get_or_create_child(
                config_entry_id=entry.entry_id, identifiers={(DOMAIN, "synthetic-child-device")},
                parent_device_id=ping_device.id, name="Synthetic child device",
            )
            child_connectivity = entity_registry.async_get_or_create(
                "binary_sensor", "ping", "synthetic_child_ping",
                device_id=child_registry_device.id, original_device_class="connectivity",
            )
            assert child_connectivity.device_id == child_registry_device.id
            child_node = replace(runtime.topology.nodes[node_id], device_id=child_registry_device.id)
            with TestCase().assertNoLogs("homeassistant.helpers.frame", level="WARNING"):
                assert child_registry_device.id not in {
                    r["device_id"] for r in registry_candidates(hass, runtime.topology)
                }
                assert suggested_sources(hass, child_registry_device.id)["state_entity"] == child_connectivity.entity_id
                child_organization = organization(hass, child_node, entry.entry_id)
                assert child_organization["manufacturer"] is None and child_organization["model"] is None

            repairs = runtime.source_repairs
            repair_manager = repairs_flow_manager(hass)
            issue_registry = ir.async_get(hass)
            now = time()
            records = [{key: value for key, value in record.items() if key != "state_entity"}
                       for record in entry.data["nodes"][:-1]] + [adopted]
            corrected_topology = parse_nodes(records)
            duplicate = {**adopted, "node_id": "00000000-0000-0000-0000-000000000099"}
            duplicated_topology = parse_nodes([*records, duplicate])
            repairs.refresh(duplicated_topology, {}, now, Withdrawn())
            conflict = issue_registry.async_get_issue(DOMAIN, repairs.association_issue_id)
            counts = {key: value for key, value in conflict.translation_placeholders.items() if key != "references"}
            assert counts == {"duplicate_devices": "1", "shared_sources": "1", "ambiguous_devices": "0"}, counts
            assert discovered_connectivity.entity_id in conflict.translation_placeholders["references"]
            assert candidate.id in conflict.translation_placeholders["references"]
            repairs.refresh(duplicated_topology, {}, now + 31, Withdrawn())
            assert issue_registry.async_get_issue(DOMAIN, repairs.association_issue_id) is conflict
            unconfigured = {key: value for key, value in adopted.items() if key != "state_entity"}
            repairs.refresh(parse_nodes([*records[:-1], unconfigured]), {}, now + 32, Withdrawn())
            assert issue_registry.async_get_issue(DOMAIN, repairs.association_issue_id).translation_placeholders[
                "ambiguous_devices"
            ] == "1"
            repairs.refresh(corrected_topology, {}, now + 33, Withdrawn())
            assert issue_registry.async_get_issue(DOMAIN, repairs.association_issue_id) is None
            repairs.refresh(runtime.topology, runtime.wan_settings, now + 34, Withdrawn())
            repair = await repair_manager.async_init(DOMAIN, context={"issue_id": repairs.association_issue_id})
            handoff = await repair_manager.async_configure(repair["flow_id"], {"target": added["node_id"]})
            kind, flow_id = handoff["next_flow"]
            assert kind == "options_flow" and manager.async_get(flow_id)["step_id"] == "node"
            assert issue_registry.async_get_issue(DOMAIN, repairs.association_issue_id) is not None
            standalone = entity_registry.async_get_or_create(
                "binary_sensor", "ping", "synthetic_standalone_ping", original_device_class="connectivity",
            )
            hass.states.async_set(standalone.entity_id, "on", {"device_class": "connectivity"})
            previous_node = next(record for record in entry.data["nodes"] if record["node_id"] == added["node_id"])
            edited = await manager.async_configure(flow_id, {
                **{key: value for key, value in previous_node.items() if key not in ("node_id","yaml_key","speed_mbps")},
                "state_entity": standalone.entity_id,
            })
            assert edited["type"] == FlowResultType.CREATE_ENTRY
            assert runtime.get_snapshot()["nodes"][1]["source"] == "ping_entity"
            assert issue_registry.async_get_issue(DOMAIN, repairs.association_issue_id) is None

            missing_entity = "binary_sensor.synthetic_repair_missing"
            settings = {"wan_connectivity_entity": missing_entity}
            runtime.apply_wan_options(settings)
            now = time()
            repairs.refresh(runtime.topology, settings, now, Withdrawn())
            repairs.refresh(runtime.topology, settings, now + 29, Withdrawn())
            assert issue_registry.async_get_issue(DOMAIN, repairs.issue_id) is None
            repairs.refresh(runtime.topology, settings, now + 30, Withdrawn())
            issue = issue_registry.async_get_issue(DOMAIN, repairs.issue_id)
            assert issue.translation_key == "missing_sources"
            assert issue.translation_placeholders["count"] == "1"
            assert missing_entity in issue.translation_placeholders["references"]
            repairs.refresh(runtime.topology, settings, now + 31, Withdrawn())
            assert issue_registry.async_get_issue(DOMAIN, repairs.issue_id) is issue
            repair = await repair_manager.async_init(DOMAIN, context={"issue_id": repairs.issue_id})
            handoff = await repair_manager.async_configure(repair["flow_id"], {"target": "wan"})
            kind, flow_id = handoff["next_flow"]
            assert kind == "options_flow" and manager.async_get(flow_id)["step_id"] == "wan"
            assert issue_registry.async_get_issue(DOMAIN, repairs.issue_id) is issue
            hass.states.async_set(missing_entity, "unavailable", {"device_class": "connectivity"})
            repairs.refresh(runtime.topology, settings, now + 32, Withdrawn())
            repairs.refresh(runtime.topology, settings, now + 65, Withdrawn())
            assert issue_registry.async_get_issue(DOMAIN, repairs.issue_id) is None

            kuma = entity_registry.async_get_or_create(
                "sensor", "uptime_kuma", "synthetic_kuma_status",
                translation_key="status", original_device_class="enum",
            )
            services = [
                entity_registry.async_get_or_create("sensor", "uptime_kuma", unique_id,
                    translation_key="status", original_device_class="enum")
                for unique_id in ("synthetic_http", "synthetic_dns")
            ]
            for monitor, state in zip(services, ("up", "down"), strict=True):
                hass.states.async_set(monitor.entity_id, state, {"device_class": "enum"})
            wrong_enum = entity_registry.async_get_or_create(
                "sensor", "uptime_kuma", "synthetic_kuma_type",
                translation_key="type", original_device_class="enum",
            )
            hass.states.async_set(kuma.entity_id, "down", {"device_class": "enum"})
            record = next(node for node in entry.data["nodes"] if node["node_id"] == added["node_id"])
            selected = await open_options("choose_node")
            form = await manager.async_configure(selected["flow_id"], {"node_id": added["node_id"]})
            values = {key: value for key, value in record.items() if key not in ("node_id", "yaml_key", "state_source")}
            with TestCase().assertRaises(InvalidData):
                await manager.async_configure(form["flow_id"], {**values, "state_entity": wrong_enum.entity_id})
            floor = fr.async_get(hass).async_create("Synthetic floor")
            area = ar.async_get(hass).async_create("Synthetic room", floor_id=floor.floor_id)
            label = lr.async_get(hass).async_create("Synthetic label")
            values.update(area_id=area.id, label_ids=[label.label_id])
            values.update(absence_alert_minutes=5, icon="mdi:nas", service_entities=[monitor.entity_id for monitor in services], state_entity=kuma.entity_id, connectivity_max_age=25, grace_period=0)
            saved = await manager.async_configure(form["flow_id"], values)
            assert saved["type"] == FlowResultType.CREATE_ENTRY
            kuma_node_id = next(node_id for node_id in runtime.topology.nodes if str(node_id) == added["node_id"])
            assert runtime.topology.nodes[kuma_node_id].absence_alert_minutes == 5
            latest = runtime.detailed_nodes()[1]
            # Evidence stays out of the published snapshot; server readers and get_node still see it.
            assert not {"source_diagnostics", "wifi_evidence", "wifi_diagnostics"} & runtime.get_snapshot()["nodes"][1].keys()
            assert latest["source_diagnostics"]["connectivity"] == {
                "provider": "uptime_kuma", "quality": "service_down", "scope": "service", "max_age": 25,
            }
            await runtime.node_entities.wait()
            proxy = dr.async_get(hass).async_get_device_by_identifier(
                ("ha_network_center", f"{entry.entry_id}_{kuma_node_id}"), entry.entry_id)
            assert proxy.area_id == area.id and label.label_id in proxy.labels
            assert latest["organization"]["area"] == area.name and latest["organization"]["floor"] == floor.name
            assert label.name in latest["organization"]["labels"]
            assert latest["icon"] == "mdi:nas"
            assert [service["quality"] for service in latest["services"]] == ["online", "service_down"]
            revision = runtime.revision
            hass.states.async_set(services[1].entity_id, "up", {"device_class": "enum"})
            await hass.async_block_till_done()
            assert runtime.revision > revision
            assert [s["quality"] for s in runtime.get_snapshot()["nodes"][1]["services"]] == ["online", "online"]
            assert runtime.health[kuma_node_id].own == "unknown" and kuma_node_id not in runtime.incidents
            selected = await open_options("choose_node")
            form = await manager.async_configure(selected["flow_id"], {"node_id": added["node_id"]})
            saved = await manager.async_configure(form["flow_id"], {**values, "kuma_mode": "reachability"})
            assert saved["type"] == FlowResultType.CREATE_ENTRY
            assert runtime.health[kuma_node_id].own == "offline"
            notifications = []
            @callback
            def capture_absence(_action, records):
                notifications.extend(records.values())
            unsubscribe_alert = async_dispatcher_connect(hass, SIGNAL_PERSISTENT_NOTIFICATIONS_UPDATED, capture_absence)
            runtime.absences[kuma_node_id].since -= 301
            runtime.refresh()
            await hass.async_block_till_done()
            runtime.refresh()
            await hass.async_block_till_done()
            unsubscribe_alert()
            told = {(item["title"], item["message"]) for item in notifications}
            assert len(told) == 1 and next(iter(told))[0].endswith(" no longer answers"), notifications
            hass.states.async_set(kuma.entity_id, "pending", {"device_class": "enum"})
            await hass.async_block_till_done()
            assert runtime.topology.nodes[kuma_node_id].absence_alert_minutes == 5
            latest = runtime.detailed_nodes()[1]
            assert latest["source_diagnostics"]["connectivity"]["quality"] == "monitor_pending"
            diagnostics = await async_get_config_entry_diagnostics(hass, entry)
            assert diagnostics["connectivity_quality_by_provider"]["uptime_kuma"]["monitor_pending"] == 1
            assert kuma.entity_id not in str(diagnostics)
            hass.states.async_set(kuma.entity_id, "unavailable", {"device_class": "enum"})
            await hass.async_block_till_done()
            assert runtime.health[kuma_node_id].own == "unknown"
            assert runtime.detailed_nodes()[1]["source_diagnostics"]["connectivity"]["quality"] == "unavailable"
            hass.states.async_set(kuma.entity_id, "up", {"device_class": "enum"})
            await hass.async_block_till_done()
            assert runtime.health[kuma_node_id].own == "online"
            assert kuma_node_id not in runtime.incidents
            unrelated = lr.async_get(hass).async_create("Unrelated label")
            dr.async_get(hass).async_update_device(proxy.id, labels={label.label_id, unrelated.label_id})
            selected = await open_options("choose_node")
            form = await manager.async_configure(selected["flow_id"], {"node_id": added["node_id"]})
            cleared = {key: value for key, value in values.items() if key not in ("area_id", "label_ids", "service_entities")}
            saved = await manager.async_configure(form["flow_id"], cleared)
            assert saved["type"] == FlowResultType.CREATE_ENTRY
            await runtime.node_entities.wait()
            proxy = dr.async_get(hass).async_get(proxy.id)
            assert proxy.area_id is None and proxy.labels == {unrelated.label_id}
            assert not runtime.get_snapshot()["nodes"][1]["services"]
            graph = [dict(n) for n in entry.data["nodes"]]
            graph[0]["node_type"] = "router"
            hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": graph})
            runtime.update_topology(parse_nodes(graph), runtime.observer_id)
            tracked = registry.async_get_or_create(config_entry_id=entry.entry_id, name="Synthetic tracked client",
                                                  connections={(dr.CONNECTION_NETWORK_MAC, "02:00:00:00:11:01")})
            registry.async_update_device(tracked.id, area_id=area.id)
            # A client offline since before the start: only the registry says that its tracker follows a connection.
            from types import MappingProxyType

            from homeassistant.config_entries import ConfigEntry
            box = ConfigEntry(data={}, discovery_keys=MappingProxyType({}), domain="tplink_router", entry_id="synthetic_router", minor_version=1,
                              options={}, source="user", subentries_data=None, title="Synthetic router", unique_id=None, version=1)
            hass.config_entries._entries[box.entry_id] = box
            tracker = entity_registry.async_get_or_create("device_tracker", "tplink_router", "synthetic_tracker",
                                                          device_id=tracked.id, config_entry=box,
                                                          capabilities={"tracking_type": "connection"})
            start = await open_options("detect_trackers")
            target = await manager.async_configure(start["flow_id"], {"router_tracker": tracker.entity_id})
            draft = await manager.async_configure(target["flow_id"], {"tracker_router_id": graph[0]["node_id"]})
            suggestions = {f.schema: f.description["suggested_value"] for f in form_fields(draft)
                           if f.description and "suggested_value" in f.description}
            assert suggestions["device_id"] == tracked.id and suggestions["area_id"] == area.id
            assert suggestions["router_tracker"] == tracker.entity_id and "parent_id" not in suggestions
            assert len(entry.data["nodes"]) == len(graph)
            saved = await manager.async_configure(draft["flow_id"], suggestions)
            assert saved["type"] == FlowResultType.CREATE_ENTRY, saved
            assert entry.data["nodes"][-1]["router_tracker"] == tracker.entity_id
            menu = await manager.async_init(entry.entry_id)
            assert "detect_trackers" not in menu["menu_options"]
            # Use real registry events to verify active and persisted source lifecycles.
            await hass.async_block_till_done()
            assert entry.data["source_registry_ids"][tracker.entity_id] == tracker.id
            renamed = entity_registry.async_update_entity(tracker.entity_id, new_entity_id="device_tracker.lifecycle")
            await hass.async_block_till_done()
            assert entry.data["nodes"][-1]["router_tracker"] == renamed.entity_id
            entity_registry.async_update_entity(renamed.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
            hass.states.async_set(renamed.entity_id, "unavailable")
            await hass.async_block_till_done()
            assert entry.data["nodes"][-1]["router_tracker"] == renamed.entity_id
            # Its integration is removed: nobody will give the tracker back by itself.
            del hass.config_entries._entries[box.entry_id]
            entity_registry.async_remove(renamed.entity_id)
            await hass.async_block_till_done()
            assert "router_tracker" not in entry.data["nodes"][-1] and "tracker_router_id" not in entry.data["nodes"][-1]
            assert renamed.entity_id not in entry.data["source_registry_ids"]
            assert runtime.topology.nodes[UUID(entry.data["nodes"][-1]["node_id"])].router_tracker is None
            # The record keeps, apart from itself, what it lost: the Journal says so, To do lists it, and the
            # entity its integration creates again (Home Assistant gives it its registry identifier back) is
            # given back to the record with the router that went with it.
            lost_node = entry.data["nodes"][-1]["node_id"]
            changes = entity_registry.async_get_entity_id("event", DOMAIN, f"{entry.entry_id}_network_changes")
            told = hass.states.get(changes).attributes
            assert (told["event_type"], told["node_id"], told["facts"]) == ("source_lost", lost_node, {"fields": ["router_tracker"]}), told
            assert entry.data["lost_sources"][lost_node]["router_tracker"]["id"] == tracker.id and "lost_sources" not in entry.options
            assert runtime.get_snapshot()["lost_sources"] == [{"node_id": lost_node, "fields": ["router_tracker"]}]
            hass.config_entries._entries[box.entry_id] = box
            again = entity_registry.async_get_or_create("device_tracker", "tplink_router", "synthetic_tracker",
                                                        device_id=tracked.id, config_entry=box)
            assert again.id == tracker.id
            await hass.async_block_till_done()
            assert entry.data["nodes"][-1]["router_tracker"] == again.entity_id
            assert entry.data["nodes"][-1]["tracker_router_id"] == graph[0]["node_id"]
            assert entry.data["lost_sources"] == {}
            told = hass.states.get(changes).attributes
            assert (told["event_type"], told["facts"]) == ("source_relinked", {"fields": ["router_tracker"]}), told
            assert runtime.topology.nodes[UUID(lost_node)].router_tracker == again.entity_id
            del hass.config_entries._entries[box.entry_id]
            # Real HA switches share the options flow and survive unloading/reloading.
            from custom_components.ha_network_center.const import NETWORK_CONTROLS
            control_ids = {key: entity_registry.async_get_entity_id("switch", DOMAIN, f"{entry.entry_id}_{key}")
                           for key in NETWORK_CONTROLS}
            for key, default in NETWORK_CONTROLS.items():
                assert hass.states.get(control_ids[key]).state == ("on" if default else "off")
            await hass.services.async_call("switch", "turn_off", {"entity_id": control_ids["supervision_enabled"]}, blocking=True)
            await hass.services.async_call("switch", "turn_on", {"entity_id": control_ids["automatic_discovery"]}, blocking=True)
            await hass.async_block_till_done()
            assert runtime.get_snapshot()["paused_since"] and runtime.inventory_monitor.last
            assert not runtime.unsubscribe and runtime.inventory_monitor.unsubscribe
            paused = runtime.paused_since
            await verify_paused_listeners(hass, entry)
            async with aiohttp.ClientSession() as client:
                maintained, its_switch = await verify_decided_while_paused(hass, entry, client, hass.auth.async_create_access_token(refresh))
            # An update from a version up to 2026.12.4.4: the first start moves what the records lost, and no option names a deleted entity.
            earlier = {lost_node: {"at": time(), "state_entity": {"entity_id": "binary_sensor.synthetic_gone", "id": "gone", "platform": "demo"}}}
            assert await hass.config_entries.async_unload(entry.entry_id)
            hass.config_entries.async_update_entry(entry, options={**entry.options, "lost_sources": earlier},
                                                   data={key: value for key, value in entry.data.items() if key != "lost_sources"})
            assert await hass.config_entries.async_setup(entry.entry_id)
            await hass.async_block_till_done()
            assert entry.data["lost_sources"] == earlier and "synthetic_gone" not in str(dict(entry.options)), entry.options
            assert entry.runtime_data.get_snapshot()["lost_sources"] == [{"node_id": lost_node, "fields": ["state_entity"]}]
            # Acknowledged, a loss is given up: nothing of the entry names the deleted entity any more, whichever version it was told by.
            async with aiohttp.ClientSession() as client:
                async with client.ws_connect("http://127.0.0.1:18123/api/websocket") as ws:
                    assert (await ws.receive_json())["type"] == "auth_required"
                    await ws.send_json({"type": "auth", "access_token": hass.auth.async_create_access_token(refresh)})
                    assert (await ws.receive_json())["type"] == "auth_ok"
                    await ws.send_json({"id": 1, "type": "ha_network_center/acknowledge_lost_sources", "node_ids": [lost_node]})
                    assert (await ws.receive_json())["result"] == {"acknowledged": 1}
            await hass.async_block_till_done()
            assert entry.runtime_data.get_snapshot()["lost_sources"] == [] and "synthetic_gone" not in str(dict(entry.data)), entry.data["lost_sources"]
            assert await hass.config_entries.async_unload(entry.entry_id)
            hass.config_entries.async_update_entry(entry, data={**entry.data, "lost_sources": {lost_node: {**earlier[lost_node], "seen": True}}})
            assert await hass.config_entries.async_setup(entry.entry_id)
            await hass.async_block_till_done()
            assert entry.data["lost_sources"] == {}, entry.data["lost_sources"]
            assert entry.title == "Network Center"
            assert entry.runtime_data.paused_since == paused and entry.runtime_data.inventory_monitor.last
            assert hass.states.get(its_switch).state == "on" and entry.runtime_data._maintenance_end is not None
            entry.runtime_data.set_maintenance(False, UUID(maintained))
            await hass.async_block_till_done()
            assert hass.states.get(its_switch).state == "off" and entry.runtime_data._maintenance_end is None
            await verify_late_integration(hass, entry)
            await hass.services.async_call("switch", "turn_on", {"entity_id": control_ids["supervision_enabled"]}, blocking=True)
            await hass.async_block_till_done()
            assert entry.runtime_data.get_snapshot()["paused_since"] is None
            await verify_damaged_stores(hass, entry)
            await hass.config_entries.async_remove(entry.entry_id)
            await hass.async_block_till_done()
            assert not async_panel_exists(hass, PANEL_PATH)
            assert not hass.config_entries.async_entries("ha_network_center")
            form = await hass.config_entries.flow.async_init("ha_network_center", context={"source": "user"})
            fresh = await hass.config_entries.flow.async_configure(form["flow_id"], {})
            assert fresh["result"].entry_id != entry.entry_id
            assert fresh["result"].title == "Network Center"
            hass.config_entries.async_update_entry(fresh["result"], title="Custom LAN")
            assert await hass.config_entries.async_reload(fresh["result"].entry_id)
            assert fresh["result"].title == "Custom LAN"
            assert async_panel_exists(hass, PANEL_PATH)
            print(f"HA Core {__version__}: config flow, local asset, WebSocket authorization, "
                  "YAML transfer, WAN monitoring, registry discovery and source repairs passed")
            verify_stored_settings(stored)
        finally:
            await hass.async_stop(force=True)


async def verify_damaged_stores(hass, entry):
    """A damaged record of a store is set aside alone and the integration still starts.

    Each store holds fourteen damaged records and a sound one; the log, checked at the end of this
    script, counts the fourteen.
    """
    from custom_components.ha_network_center.alerts.absence_alerts import absence_store
    from custom_components.ha_network_center.runtime.inventory_monitor import history_store

    waiting = {"kind": "notification", "id": "sound", "phase": "ready", "names": ["Synthetic newcomer"]}
    alert = {"kind": "group", "notification_id": "synthetic", "title": "Synthetic", "message": "Synthetic",
             "at": "2026-01-01T00:00:00+00:00", "target": None, "phase": "ready"}
    # The type of each field is wrong in every way JSON allows, a list and a mapping included.
    damaged = ([], ["ready"], {}, {"ready": 1}, 5, True, None)
    stores = {
        "discovery": (history_store, {"seen": [], "last": "2026-01-01T00:00:00+00:00", "count": 0,
                      "outputs": [*({**waiting, "phase": value} for value in damaged), *({**waiting, "kind": value} for value in damaged), waiting]}),
        "alerts": (absence_store, {"pending": {**{f"phase{index}": {**alert, "phase": value} for index, value in enumerate(damaged)},
                                               **{f"kind{index}": {**alert, "kind": value} for index, value in enumerate(damaged)}, "sound": alert}}),
    }
    for name, (open_store, content) in stores.items():
        assert await hass.config_entries.async_unload(entry.entry_id)
        store = open_store(hass, entry.entry_id)
        former = await store.async_load()
        await store.async_save(content)
        assert await hass.config_entries.async_setup(entry.entry_id), f"A damaged {name} store must not prevent the start"
        await hass.async_block_till_done()
        assert await hass.config_entries.async_unload(entry.entry_id)
        await store.async_save(former or {})
        assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


class CoreDeprecations(logging.Handler):
    """Collect Core's reports of deprecated API use attributed to this integration."""

    def __init__(self):
        super().__init__(logging.WARNING)
        self.reports = []

    def emit(self, record):
        if "custom integration 'ha_network_center'" in record.getMessage():
            self.reports.append(record.getMessage())


if __name__ == "__main__":
    # The exact Core reports deprecated registry reads (child device hardware fields,
    # config_entries of single-entry devices); the qualified package must cause none.
    deprecations = CoreDeprecations()
    logging.getLogger("homeassistant.helpers.frame").addHandler(deprecations)
    with TestCase().assertLogs("custom_components.ha_network_center", level="DEBUG") as captured:
        asyncio.run(main())
    assert not deprecations.reports, deprecations.reports
    messages = "\n".join(captured.output)
    assert any(record.levelname == "DEBUG" for record in captured.records)
    assert any(record.levelname == "INFO" for record in captured.records)
    assert any(record.levelname == "WARNING" for record in captured.records)
    for expected in ("Network Center loaded", "Observation sources changed", "Incident opened",
                     "Maintenance windows ended", "Applied YAML import", "YAML import rejected", "Synchronized node entities", "LAN summary changed", "WAN configuration updated",
                     "WAN status changed", "Equipment form applied", "Prepared discovery form", "Discovery exclusions updated", "Missing supervision sources repair updated",
                     "Missing supervision sources repair resolved", "Source association conflicts repair resolved",
                     "Opened settings from source repair: scope=node", "Opened settings from source repair: scope=wan",
                     "Equipment form rejected: reason=duplicate_device",
                     "Discarded malformed discovery delivery records: count=14", "Set aside unreadable queued alerts: count=14"):
        assert expected in messages, expected
    for private in ("Synthetic device", "Imported device", "binary_sensor.synthetic",
                    "02:00:00:00:00:01", "private_yaml_sentinel", "binary_sensor.synthetic_repair_missing", "sensor.synthetic_download", "Synthetic configured switch",
                    "Synthetic discovery candidate", "binary_sensor.synthetic_discovery_connectivity",
                    "Synthetic connectivity-only device", "binary_sensor.ping", "synthetic_discovery_ping",
                    "synthetic_kuma_status", "synthetic_kuma_type",
                    "00000000-0000-0000-0000-000000000001"):
        assert private not in messages, "Private test data appeared in integration logs"
    print("Operational logs verified: debug, info, warning, redaction and quiet steady-state polls")
