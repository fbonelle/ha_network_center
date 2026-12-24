"""Start two separate Core processes against the same synthetic configuration."""
import asyncio
from datetime import UTC, datetime, timedelta
from functools import partial
from unittest.mock import Mock
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import UUID
from zipfile import ZipFile

from homeassistant import loader
from homeassistant.components.persistent_notification import websocket_get_notifications
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.history import get_significant_states
from homeassistant.helpers import entity_registry as er
from homeassistant.bootstrap import async_from_config_dict
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect


# The files the versions before 2026.12.3.14 kept at the root of the integration under the name of a folder.
FORMER_FILES = ("addresses.py", "sources.py", "storage.py")


def leave_former_files(config):
    """An update copied over a former version leaves its files behind: the folders must win over them."""
    for name in FORMER_FILES:
        former = Path(config, "custom_components", "ha_network_center", name)
        assert former.with_suffix("").is_dir(), f"no folder takes the place of {name}"
        former.write_text('raise RuntimeError("a file of a former version was loaded")\n')


async def boot(config, phase):
    hass = HomeAssistant(config)
    loader.async_setup(hass)
    await async_from_config_dict({"frontend": {}, "recorder": {"commit_interval": 0}, "history": {}, "http": {"server_port": 18123}}, hass)
    await hass.async_start()
    from custom_components.ha_network_center.alerts import alert_delivery
    # Outages that come together are told together after half a minute: here each is checked right after it.
    alert_delivery.GROUP_SECONDS = 0
    node_id = UUID(int=1)
    source = "binary_sensor.synthetic_boot"
    mower = UUID(int=2)
    mower_source = "binary_sensor.synthetic_mower"
    changes = []
    @callback
    def changed(kind, attrs):
        if kind.startswith("absence_"):
            changes.append((kind, attrs["node_id"]))
            assert attrs["sources"] and attrs["equipment_name"]

    def advance(rt, key, seconds):
        # Accelerate the observation clock, keeping HA setup, storage and delivery real.
        rt.absences[key].since -= seconds
        rt.refresh()

    try:
        if phase == "prepare":
            form = await hass.config_entries.flow.async_init("ha_network_center", context={"source": "user"})
            result = await hass.config_entries.flow.async_configure(form["flow_id"], {})
            entry = result["result"]
            hass.config_entries.async_update_entry(entry, data={"nodes": [{
                "node_id": str(node_id), "name": "Synthetic NAS", "is_root": True,
                "absence_alert_minutes": 5, "absence_notify_recovery": True,
                "state_entity": source, "state_source": "entity", "grace_period": 0,
            }, {"node_id": str(mower), "name": "Synthetic mower", "sleepy": True,
                "absence_alert_minutes": 1440, "state_entity": mower_source, "state_source": "entity"}]})
            await hass.config_entries.async_reload(entry.entry_id)
            async_dispatcher_connect(hass, f"ha_network_center.{entry.entry_id}.changes", changed)
            hass.states.async_set(mower_source, "off", {"device_class": "connectivity"})
            hass.states.async_set(source, "off", {"device_class": "connectivity"})
            await hass.async_block_till_done()
            rt = entry.runtime_data
            assert rt.absences[node_id].snapshot()["due"] and rt.absences[mower].snapshot()["due"]
            advance(rt, node_id, 300)
            advance(rt, mower, 23 * 3600)
            await hass.async_block_till_done()
            assert changes == [("absence_alert", str(node_id))]
            incident = rt.incidents[node_id]
            Path(config, "incident-id").write_text(str(incident.incident_id))
        else:
            entry, = hass.config_entries.async_entries("ha_network_center")
            assert entry.state.value == "loaded"
            rt = entry.runtime_data
            assert hass.states.get(source) is None
            assert rt.health[node_id].own == "unknown"
            assert str(rt.incidents[node_id].incident_id) == Path(config, "incident-id").read_text()
            async_dispatcher_connect(hass, f"ha_network_center.{entry.entry_id}.changes", changed)
            assert rt.absences[node_id].notified_at and rt.absences[mower].waiting
            assert 23 * 3600 <= rt.absences[mower].credit < 23 * 3600 + 60
            hass.states.async_set(source, "off", {"device_class": "connectivity"})
            hass.states.async_set(mower_source, "off", {"device_class": "connectivity"})
            await hass.async_block_till_done()
            assert not changes and not rt.absences[mower].waiting
            advance(rt, mower, 3600)
            rt.refresh()
            await hass.async_block_till_done()
            assert changes == [("absence_alert", str(mower))]
            hass.states.async_set(mower_source, "on", {"device_class": "connectivity"})
            hass.states.async_set(source, "on", {"device_class": "connectivity"})
            await hass.async_block_till_done()
            assert rt.health[node_id].own == "online" and not rt.incidents
            assert sorted(changes[1:]) == [("absence_recovered", str(node_id)), ("absence_recovered", str(mower))]
            assert not rt.absences
            connection = Mock()
            websocket_get_notifications(hass, connection, {"id": 1})
            records = {record["notification_id"]: record for record in connection.send_message.call_args.args[0]["result"]}
            # Nothing is down any more, and only the equipment whose return is to be told is named as back.
            assert f"ha_network_center_outages_{entry.entry_id}" not in records, records
            back = records[f"ha_network_center_returns_{entry.entry_id}"]
            assert "Synthetic NAS" in back["title"] + back["message"] and "mower" not in back["title"] + back["message"], back
            recorder = get_instance(hass)
            await recorder.async_block_till_done()
            entity = er.async_get(hass).async_get_entity_id("event", "ha_network_center", f"{entry.entry_id}_network_changes")
            history = await recorder.async_add_executor_job(partial(
                get_significant_states, hass, datetime.now(UTC) - timedelta(days=1), entity_ids=[entity],
                significant_changes_only=False, include_start_time_state=False))
            for key in (node_id, mower):
                # Recorder may rewrite the same event timestamp while restoring its entity.
                events = {state.state: state.attributes for state in history[entity]
                          if state.state not in ("unknown", "unavailable") and state.attributes.get("node_id") == str(key)}.values()
                assert [attrs["event_type"] for attrs in events] == ["absence_alert", "absence_recovered"], events
                assert all(attrs["sources"] and attrs["equipment_key"] == str(key) for attrs in events)
            assert rt.journal.resolved[-1].resolution == "reachable"
    finally:
        await hass.async_stop(force=True)


if __name__ == "__main__":
    if len(sys.argv) == 3:
        asyncio.run(boot(sys.argv[1], sys.argv[2]))
    else:
        with TemporaryDirectory() as config:
            with ZipFile(sys.argv[1]) as package:
                package.extractall(config)
            for phase in ("prepare", "recover"):
                subprocess.run([sys.executable, __file__, config, phase], check=True, timeout=120)
                leave_former_files(config)
        print("Cold boot preserved the open incident and recovered when the source appeared")
