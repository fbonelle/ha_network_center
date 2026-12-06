"""Time the supervision refresh and the snapshot on synthetic topologies, with a ceiling.

The integration recomputes every equipment's row at each refresh (every five seconds and
at each change of a watched entity). This bench runs a real Home Assistant core in a
temporary directory, like the smoke test, loads the integration from the working copy,
and times ``Runtime._refresh`` on synthetic topologies of 41, 300 and 1,000 equipment
(a gateway, a router, three access points, two switches, then wired and Wi-Fi clients).

It prints one JSON report and exits with an error when the median refresh at 300
equipment exceeds ``--max-ms`` (default 60 ms, several times the reference measure,
to absorb slower CI machines). ``--profile DIR`` also writes a cProfile summary of the
integration's own functions per size. Synthetic data only.
"""

from __future__ import annotations

import argparse
import asyncio
import cProfile
import io
import json
import pstats
import sys
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import UUID

from homeassistant import loader
from homeassistant.bootstrap import async_from_config_dict
from homeassistant.core import HomeAssistant

DOMAIN = "ha_network_center"
SIZES = (41, 300, 1000)
# The size the ceiling applies to: large enough to show a regression, quick in CI.
CHECKED_SIZE = 300
REFRESHES = 20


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


async def measure(profile_dir: Path | None) -> dict[int, dict[str, object]]:
    with TemporaryDirectory() as config:
        Path(config, "custom_components").symlink_to(Path.cwd() / "custom_components", target_is_directory=True)
        hass = HomeAssistant(config)
        loader.async_setup(hass)
        await async_from_config_dict({}, hass)
        await hass.async_start()
        try:
            result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
            result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
            entry = result["result"]
            from custom_components.ha_network_center.coordinator import parse_nodes

            runtime = entry.runtime_data
            report: dict[int, dict[str, object]] = {}
            for size in SIZES:
                records = topology(size)
                set_states(hass, records)
                hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": records})
                runtime.update_topology(parse_nodes(records), None)
                await hass.async_block_till_done()
                runtime._refresh()
                durations = []
                for _ in range(REFRESHES):
                    started = perf_counter()
                    runtime._refresh()
                    durations.append((perf_counter() - started) * 1000)
                encoded = json.dumps(runtime.get_snapshot(), separators=(",", ":"))
                report[size] = {"refresh_ms_median": round(median(durations), 2),
                                "refresh_ms_max": round(max(durations), 2),
                                "snapshot_bytes": len(encoded), "bytes_per_node": round(len(encoded) / size)}
                if profile_dir is not None:
                    profile = cProfile.Profile()
                    profile.enable()
                    for _ in range(5):
                        runtime._refresh()
                    profile.disable()
                    text = io.StringIO()
                    pstats.Stats(profile, stream=text).sort_stats("cumulative").print_stats(DOMAIN, 35)
                    (profile_dir / f"refresh-{size}.txt").write_text(text.getvalue())
            return report
        finally:
            await hass.async_stop()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--max-ms", type=float, default=60.0, help=f"ceiling for the median refresh at {CHECKED_SIZE} equipment")
    parser.add_argument("--profile", type=Path, help="directory for per-size cProfile summaries")
    options = parser.parse_args()
    if options.profile is not None:
        options.profile.mkdir(parents=True, exist_ok=True)
    report = asyncio.run(measure(options.profile))
    print(json.dumps(report, indent=1))
    checked = float(str(report[CHECKED_SIZE]["refresh_ms_median"]))
    if checked > options.max_ms:
        print(f"Median refresh at {CHECKED_SIZE} equipment is {checked} ms, above {options.max_ms} ms", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
