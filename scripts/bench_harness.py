"""Shared harness of the performance scripts: a real Home Assistant core and synthetic topologies.

The refresh profile (``profile_refresh.py``), the load bench (``load_bench.py``) and the soak
run (``soak.py``) start Home Assistant in a temporary directory, like the smoke test, load
the integration from the working copy and feed it synthetic equipment. Synthetic data only:
documentation addresses (192.0.2.0/24) and locally administered MAC addresses.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, closing
import socket
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import UUID

from homeassistant import loader
from homeassistant.bootstrap import async_from_config_dict
from homeassistant.core import HomeAssistant

DOMAIN = "ha_network_center"


def topology(size: int) -> list[dict[str, object]]:
    """Synthetic records: infrastructure first, then alternately wired and Wi-Fi clients."""
    def uid(n: int) -> str:
        return str(UUID(int=n + 1))

    records: list[dict[str, object]] = [
        {"node_id": uid(0), "name": "Gateway", "node_type": "gateway", "is_root": True,
         "state_entity": "binary_sensor.gw", "ip": "192.0.2.1"},
        {"node_id": uid(1), "name": "Router", "node_type": "router", "parent_id": uid(0), "link": "wired",
         "state_entity": "binary_sensor.router", "broadcast_ssids": "Home\nHome-IoT"},
    ]
    for n, ssid in ((2, "Home"), (3, "Home"), (4, "Home-IoT")):
        records.append({"node_id": uid(n), "name": f"AP {n}", "node_type": "access_point", "parent_id": uid(1),
                        "link": "wired", "state_entity": f"binary_sensor.ap{n}", "broadcast_ssids": ssid,
                        "radio_bssids": f"02:00:00:00:10:0{n}"})
    for n in (5, 6):
        records.append({"node_id": uid(n), "name": f"Switch {n}", "node_type": "switch", "parent_id": uid(1),
                        "link": "wired", "state_entity": f"binary_sensor.sw{n}"})
    for n in range(7, size):
        if n % 2:
            records.append({"node_id": uid(n), "name": f"Wired {n}", "parent_id": uid(5 + n % 2), "link": "wired",
                            "state_entity": f"binary_sensor.c{n}"})
        else:
            records.append({"node_id": uid(n), "name": f"Wireless {n}", "link": "wifi",
                            "router_tracker": f"device_tracker.c{n}", "state_entity": f"binary_sensor.c{n}",
                            "tracker_router_id": uid(1)})
    return records


def set_states(hass: HomeAssistant, records: list[dict[str, object]]) -> None:
    """Every equipment answers; Wi-Fi clients are reported by the router on one of its networks."""
    for record in records:
        hass.states.async_set(str(record["state_entity"]), "on", {"device_class": "connectivity"})
        if tracker := record.get("router_tracker"):
            n = int(str(tracker).removeprefix("device_tracker.c"))
            hass.states.async_set(str(tracker), "home", {
                "source_type": "router", "connection": "wifi", "ssid": "Home" if n % 3 else "Home-IoT",
                "ip": f"192.0.2.{n % 250}", "mac": f"02:00:00:00:{n // 256:02x}:{n % 256:02x}"})


@asynccontextmanager
async def running_core() -> AsyncIterator[HomeAssistant]:
    """A started Home Assistant core in a temporary configuration directory, stopped on exit."""
    with TemporaryDirectory() as config:
        Path(config, "custom_components").symlink_to(Path.cwd() / "custom_components", target_is_directory=True)
        # Home Assistant finds the custom integrations through this package, which names the folder of
        # the first core of the process: a second one has to look in its own.
        sys.modules.pop("custom_components", None)
        hass = HomeAssistant(config)
        loader.async_setup(hass)
        # A free port of its own: two runs on one machine (a soak and a bench) never collide.
        with closing(socket.socket()) as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        await async_from_config_dict({"http": {"server_host": "127.0.0.1", "server_port": port}}, hass)
        await hass.async_start()
        try:
            yield hass
        finally:
            await hass.async_stop()


async def add_entry(hass: HomeAssistant) -> Any:
    """Create the integration's configuration entry through its own flow and return it, loaded."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    return result["result"]


async def load_topology(hass: HomeAssistant, entry: Any, size: int) -> list[dict[str, object]]:
    """Give the loaded entry a synthetic topology of ``size`` equipment, every one answering."""
    from custom_components.ha_network_center.model.topology import parse_nodes

    records = topology(size)
    set_states(hass, records)
    hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": records})
    entry.runtime_data.update_topology(parse_nodes(records), None)
    await hass.async_block_till_done()
    entry.runtime_data._refresh()
    return records
