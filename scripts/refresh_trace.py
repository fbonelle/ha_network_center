"""Record what supervision publishes through a fixed sequence of events, to compare two versions of the code.

A change that reorganises how the supervision refresh is built and delivered must publish
exactly what the former code published. This script drives a real Home Assistant core (see
``bench_harness.py``) on a synthetic topology through a fixed scenario on a controlled clock:
quiet polls, a client that stops answering through its failure grace, a switch that takes
its branch down, maintenance, a presence setting that changes, a pause and a resume of
supervision, recoveries. Nothing runs on its own: the five-second tick, the watched states
and the address readings are held, and each step refreshes once.

For every step it records the snapshot, the delta published with it (or that none was),
the incident events fired on the bus and the network changes sent to the Journal, with
the identifiers drawn at random replaced: an incident by its cause and its opening time. ``--write FILE``
keeps the trace; ``--compare FILE`` compares a new trace with a kept one and names the
first step and field that differ. Synthetic data only.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch
from uuid import UUID

from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.util import dt as dt_util

from bench_harness import DOMAIN, add_entry, running_core, topology

START = datetime(2026, 12, 21, 9, 0, tzinfo=UTC)
SIZES = (41, 300)


class Clock:
    """The time the integration reads, moved by the scenario only."""

    def __init__(self) -> None:
        self.now = START

    def utcnow(self) -> datetime:
        return self.now

    def local(self, time_zone: Any = None) -> datetime:
        return self.now.astimezone(time_zone or dt_util.get_default_time_zone())

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class Recorder:
    """What one step published, with random identifiers replaced by their order of appearance."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self.changes: list[dict[str, Any]] = []
        self.names: dict[str, str] = {}

    def rename(self, value: Any) -> Any:
        """Replace incident identifiers and change identifiers, wherever they appear."""
        if isinstance(value, dict):
            return {key: ("<change>" if key == "change_id" else self.rename(item)) for key, item in value.items()}
        if isinstance(value, list):
            return [self.rename(item) for item in value]
        if isinstance(value, str) and len(value) == 36 and value.count("-") == 4 and value not in self.known:
            return self.names.setdefault(value, f"<id {len(self.names) + 1}>")
        return value

    known: set[str] = set()


async def trace(size: int) -> list[dict[str, Any]]:
    """Run the scenario on ``size`` equipment and return its steps."""
    clock, recorder = Clock(), Recorder()
    records = topology(size)
    recorder.known = {str(record["node_id"]) for record in records}
    steps: list[dict[str, Any]] = []
    async with running_core() as hass:
        # Home Assistant starts on the real clock; the scenario runs on its own. The address
        # readings start as soon as Home Assistant has started, which it has: the first one is
        # not asked for, since it would end before or after the scenario began as the machine goes,
        # and the address plan would be published in one trace and not in the next.
        with patch("custom_components.ha_network_center.addresses.monitor.async_at_started", return_value=lambda: None):
            entry = await add_entry(hass)
        with patch.object(dt_util, "utcnow", clock.utcnow), patch.object(dt_util, "now", clock.local), \
                patch("custom_components.ha_network_center.runtime.coordinator.async_track_time_interval",
                      return_value=lambda: None):
            runtime = entry.runtime_data
            if runtime.address_monitor is not None:
                await runtime.address_monitor.close()
            await runtime.inventory_monitor.close()
            # Watched states do not refresh on their own: each step refreshes once.
            runtime.request_refresh = lambda _event: None
            async_dispatcher_connect(hass, f"{DOMAIN}.{entry.entry_id}.changes",
                                     lambda kind, data: recorder.changes.append({"kind": kind, **data}))
            hass.bus.async_listen("*", lambda event: recorder.events.append({"type": event.event_type, **event.data})
                                  if event.event_type.startswith(f"{DOMAIN}_incident_") else None)

            # Every source reports again at each step, as polled integrations do: a reading only
            # grows old when the scenario says so.
            current: dict[str, tuple[str, dict[str, Any]]] = {}

            def state(entity_id: str, value: str, attributes: dict[str, Any] | None = None) -> None:
                current[entity_id] = (value, attributes or {"device_class": "connectivity"})
                hass.states.async_set(entity_id, value, current[entity_id][1], timestamp=clock.now.timestamp())

            for record in records:
                state(str(record["state_entity"]), "on")
                if tracker := record.get("router_tracker"):
                    n = int(str(tracker).removeprefix("device_tracker.c"))
                    state(str(tracker), "home", {"source_type": "router", "connection": "wifi",
                                                 "ssid": "Home" if n % 3 else "Home-IoT", "ip": f"192.0.2.{n % 250}",
                                                 "mac": f"02:00:00:00:{n // 256:02x}:{n % 256:02x}"})
            from custom_components.ha_network_center.model.topology import parse_nodes

            hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": records})
            runtime.update_topology(parse_nodes(records), None)
            await hass.async_block_till_done()

            async def step(name: str, action: Callable[[], Any] | None = None, seconds: float = 5) -> None:
                clock.advance(seconds)
                for entity_id, (value, attributes) in current.items():
                    hass.states.async_set(entity_id, value, attributes, timestamp=clock.now.timestamp())
                revision = runtime.revision
                if action is not None:
                    result = action()
                    if asyncio.iscoroutine(result):
                        await result
                runtime.refresh()
                await hass.async_block_till_done()
                published = runtime.revision != revision
                # An incident is named by its cause and its opening, not by its random identifier,
                # and incidents are listed in that order: their order in memory follows the identifiers.
                for item in runtime.incidents.values():
                    recorder.names.setdefault(str(item.incident_id), f"<incident {item.cause} {item.opened_at}>")
                snapshot = recorder.rename(runtime.snapshot)
                snapshot["incidents"] = sorted(snapshot.get("incidents", ()), key=lambda item: item["incident_id"])
                delta = recorder.rename(runtime.last_delta) if published else None
                if delta and "incidents" in delta.get("changes", {}):
                    delta["changes"]["incidents"] = sorted(delta["changes"]["incidents"], key=lambda item: item["incident_id"])
                steps.append({"step": name, "published": published, "snapshot": snapshot, "delta": delta,
                              "events": sorted(recorder.rename(recorder.events), key=lambda item: json.dumps(item, sort_keys=True)),
                              "changes": recorder.rename(recorder.changes)})
                recorder.events, recorder.changes = [], []

            def uid(n: int) -> UUID:
                return UUID(int=n + 1)

            def options(**changes: Any) -> Callable[[], None]:
                return lambda: runtime.apply_supervision_options({**entry.options, **changes})

            client, other, switch = 11, 13, 5
            await step("baseline")
            for n in range(3):
                await step(f"quiet poll {n + 1}")
            await step("client stops answering", lambda: state(f"binary_sensor.c{client}", "off"))
            await step("client within its grace", seconds=60)
            await step("client past its grace", seconds=65)
            await step("switch takes its branch down", lambda: state(f"binary_sensor.sw{switch}", "off"))
            await step("switch past its grace", seconds=125)
            await step("maintenance on the other switch", lambda: runtime.set_maintenance(True, uid(6), duration=3600))
            await step("maintenance ends", lambda: runtime.set_maintenance(False, uid(6)))
            await step("wifi client changes network", lambda: state(
                f"device_tracker.c{other + 1}", "home",
                {"source_type": "router", "connection": "wifi", "ssid": "Home-IoT", "ip": "192.0.2.14",
                 "mac": "02:00:00:00:00:0e"}))
            await step("wifi change held", seconds=660)

            def presence_setting() -> None:
                changed = [{**record, "state_entity": "binary_sensor.spare"} if record["node_id"] == str(uid(other))
                           else record for record in records]
                state("binary_sensor.spare", "off")
                hass.config_entries.async_update_entry(entry, data={**entry.data, "nodes": changed})
                runtime.update_topology(parse_nodes(changed), None)
            await step("presence setting changes", presence_setting)
            await step("supervision paused", options(supervision_enabled=False))
            await step("change during the pause", lambda: state(f"binary_sensor.c{client}", "on"))
            await step("supervision resumed", options(supervision_enabled=True))
            await step("switch answers again", lambda: state(f"binary_sensor.sw{switch}", "on"))
            await step("quiet poll after recovery")
    return steps


def digest(steps: list[dict[str, Any]]) -> str:
    return hashlib.sha256(json.dumps(steps, sort_keys=True).encode()).hexdigest()


def first_difference(old: Any, new: Any, path: str = "") -> str | None:
    """The path of the first field where two traces differ, with both values shortened."""
    if type(old) is not type(new):
        return f"{path}: {str(old)[:120]} != {str(new)[:120]}"
    if isinstance(old, dict):
        for key in sorted(set(old) | set(new)):
            if key not in old or key not in new:
                return f"{path}.{key}: present in {'new' if key in new else 'kept'} trace only"
            if found := first_difference(old[key], new[key], f"{path}.{key}"):
                return found
        return None
    if isinstance(old, list):
        if len(old) != len(new):
            return f"{path}: {len(old)} items != {len(new)} items"
        for index, (left, right) in enumerate(zip(old, new, strict=True)):
            if found := first_difference(left, right, f"{path}[{index}]"):
                return found
        return None
    return None if old == new else f"{path}: {str(old)[:120]} != {str(new)[:120]}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", type=Path, help="keep the trace in this file")
    parser.add_argument("--compare", type=Path, help="compare with a kept trace")
    parser.add_argument("--ignore", action="append", default=[], metavar="FIELD",
                        help="leave a field of every step out of the comparison (delta, for example)")
    options = parser.parse_args()
    traces = {str(size): asyncio.run(trace(size)) for size in SIZES}
    print(json.dumps({size: {"steps": len(steps), "published": sum(item["published"] for item in steps),
                             "incident_events": sum(len(item["events"]) for item in steps),
                             "journal_changes": sum(len(item["changes"]) for item in steps), "digest": digest(steps)}
                      for size, steps in traces.items()}, indent=1))
    if options.write:
        options.write.write_text(json.dumps(traces, sort_keys=True))
    if options.compare:
        kept = json.loads(options.compare.read_text())
        for size, steps in traces.items():
            for step in (*steps, *kept[size]):
                for field in options.ignore:
                    step.pop(field, None)
            if found := first_difference(kept[size], json.loads(json.dumps(steps, sort_keys=True)), size):
                print(f"Traces differ at {found}", file=sys.stderr)
                return 1
        print("Traces are identical")
    return 0


if __name__ == "__main__":
    sys.exit(main())
