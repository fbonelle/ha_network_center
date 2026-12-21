"""Run the integration for a long time and through many reloads, and watch its memory and processor use.

Two phases, in a real Home Assistant core (see ``bench_harness.py``):

- **cycles**: the configuration entry is unloaded and loaded again ``--cycles`` times with a
  synthetic topology. After each unload nothing of the integration may remain: no listener
  on the event bus (its own callables or a pending write of one of its stores), no timer,
  no task. The resident
  memory after each cycle is recorded;
- **run**: the entry stays loaded for ``--hours`` with ``--size`` equipment while ten clients
  change state every ``--churn-seconds`` (a deterministic sequence), and supervision runs
  as it does in a household (its own five-second tick, the address readings and the
  automatic discovery left at their defaults). The resident memory and the processor time
  are sampled every minute. After a warm-up (a tenth of the run, at least two minutes) the
  slope of the resident memory is computed by least squares, and tracemalloc compares the
  memory the integration's own files hold at the end of the warm-up and at the end.

It prints one JSON report (``--report FILE`` also writes it) and exits with an error when
something of the integration remains after an unload, or when the slope of the resident
memory exceeds ``--max-slope-mb-per-hour``. A run of several hours belongs to the manual
``soak`` workflow; a short run checks the script itself. Synthetic data only.
"""

from __future__ import annotations

import argparse
import asyncio
import gc
import inspect
import json
import random
import resource
import sys
import tracemalloc
from pathlib import Path, PurePath
from time import monotonic
from typing import Any

from homeassistant.core import HomeAssistant

from bench_harness import DOMAIN, add_entry, load_topology, running_core

SAMPLE_SECONDS = 60
CHURN_CLIENTS = 10
OWN_FILES = f"custom_components/{DOMAIN}/"


def resident_mb() -> float:
    """The resident memory of this process, in MB, as the kernel reports it."""
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) / 1024
    return 0.0


def cpu_seconds() -> float:
    """The processor time this process used, user and system."""
    usage = resource.getrusage(resource.RUSAGE_SELF)
    return usage.ru_utime + usage.ru_stime


def _own(target: Any) -> bool:
    """Whether a listener's callable belongs to the integration (its code, or one of its stores)."""
    target = getattr(getattr(target, "listener_job", None), "target", target)
    owner = getattr(target, "__self__", None)
    if isinstance(getattr(owner, "key", None), str):
        return bool(owner.key.startswith(f"{DOMAIN}."))
    module = inspect.getmodule(getattr(target, "func", target))
    return bool(module and module.__name__.startswith(f"custom_components.{DOMAIN}"))


def _own_coroutine(coroutine: Any) -> bool:
    """Whether a task runs code of the integration: the file its coroutine was compiled from, not its name."""
    code = getattr(coroutine, "cr_code", None) or getattr(coroutine, "gi_code", None)
    return bool(code and OWN_FILES in PurePath(code.co_filename).as_posix())


def leftovers(hass: HomeAssistant) -> dict[str, int]:
    """What the integration left behind after an unload: its listeners, timers and tasks.

    Home Assistant's own listeners (a zone following the synthetic trackers, a registry's
    pending write) are not the integration's. A state listener is often one dispatcher shared
    by every entity: the callbacks it holds for each entity are counted one by one.
    """
    listeners = 0
    for jobs in hass.bus._listeners.values():  # noqa: SLF001 - the bus offers no public listing of callables
        for job, _filter in jobs:
            target = job.target
            dispatched = [value for value in getattr(target, "args", ()) if isinstance(value, dict)]
            if dispatched:
                listeners += sum(_own(getattr(callback, "target", callback))
                                 for table in dispatched for callbacks in table.values()
                                 if isinstance(callbacks, list) for callback in callbacks)
            else:
                listeners += _own(target)
    timers = sum(1 for handle in getattr(hass.loop, "_scheduled", ())
                 if not handle.cancelled() and _own(getattr(handle, "_callback", None)))
    tasks = sum(1 for task in asyncio.all_tasks() if not task.done() and _own_coroutine(task.get_coro()))
    return {**({"listeners": listeners} if listeners else {}), **({"timers": timers} if timers else {}),
            **({"tasks": tasks} if tasks else {})}


def slope_per_hour(samples: list[tuple[float, float]]) -> float:
    """Least-squares slope of (seconds, MB) samples, in MB per hour; 0 with fewer than two."""
    if len(samples) < 2:
        return 0.0
    count = len(samples)
    mean_t = sum(t for t, _ in samples) / count
    mean_v = sum(v for _, v in samples) / count
    spread = sum((t - mean_t) ** 2 for t, _ in samples)
    if not spread:
        return 0.0
    return sum((t - mean_t) * (v - mean_v) for t, v in samples) / spread * 3600


def own_memory(snapshot: tracemalloc.Snapshot) -> tracemalloc.Snapshot:
    """The allocations made by the integration's own files."""
    return snapshot.filter_traces((tracemalloc.Filter(True, f"*{OWN_FILES}*"),))


async def cycles(hass: HomeAssistant, entry: Any, count: int, size: int) -> dict[str, Any]:
    """Unload and load the entry again, and check that nothing of it remains in between."""
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    found: list[dict[str, Any]] = []
    memory = []
    for cycle in range(1, count + 1):
        await hass.config_entries.async_setup(entry.entry_id)
        await load_topology(hass, entry, size)
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        gc.collect()
        if left := leftovers(hass):
            found.append({"cycle": cycle, **left})
        memory.append(round(resident_mb(), 1))
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return {"count": count, "leftovers": found, "rss_mb_first": memory[0] if memory else None,
            "rss_mb_last": memory[-1] if memory else None}


async def run(hass: HomeAssistant, entry: Any, hours: float, size: int, churn: float) -> dict[str, Any]:
    """Keep the entry loaded under a steady trickle of changes and sample its resources."""
    records = await load_topology(hass, entry, size)
    clients = [str(record["state_entity"]) for record in records if not record.get("node_type")]
    states = dict.fromkeys(clients, "on")
    chooser = random.Random(58)
    duration = hours * 3600
    warmup = max(120.0, duration / 10)
    started, cpu_started = monotonic(), cpu_seconds()
    samples: list[tuple[float, float]] = []
    reference: tracemalloc.Snapshot | None = None
    next_sample = 0.0
    while (elapsed := monotonic() - started) < duration:
        for entity_id in chooser.sample(clients, min(CHURN_CLIENTS, len(clients))):
            states[entity_id] = "off" if states[entity_id] == "on" else "on"
            hass.states.async_set(entity_id, states[entity_id], {"device_class": "connectivity"})
        if elapsed >= next_sample:
            gc.collect()
            if elapsed >= warmup:
                if reference is None:
                    reference = own_memory(tracemalloc.take_snapshot())
                samples.append((elapsed, resident_mb()))
            next_sample += SAMPLE_SECONDS
        await asyncio.sleep(churn)
    gc.collect()
    growth = []
    if reference is not None:
        for stat in own_memory(tracemalloc.take_snapshot()).compare_to(reference, "lineno")[:10]:
            if stat.size_diff > 0:
                frame = stat.traceback[0]
                growth.append({"where": f"{Path(frame.filename).name}:{frame.lineno}",
                               "kb": round(stat.size_diff / 1024, 1), "blocks": stat.count_diff})
    total = monotonic() - started
    return {"hours": round(total / 3600, 2), "size": size, "samples": len(samples),
            "rss_mb_start": samples[0][1] if samples else None, "rss_mb_end": samples[-1][1] if samples else None,
            "rss_slope_mb_per_hour": round(slope_per_hour(samples), 3),
            "cpu_seconds_per_hour": round((cpu_seconds() - cpu_started) / total * 3600, 1) if total else 0.0,
            "own_memory_growth": growth}


async def soak(options: argparse.Namespace) -> dict[str, Any]:
    """Both phases, in one Home Assistant core."""
    tracemalloc.start(1)
    async with running_core() as hass:
        entry = await add_entry(hass)
        report = {"cycles": await cycles(hass, entry, options.cycles, options.size)}
        if options.hours > 0:
            report["run"] = await run(hass, entry, options.hours, options.size, options.churn_seconds)
        return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cycles", type=int, default=50, help="unload and load cycles (default 50)")
    parser.add_argument("--hours", type=float, default=0.0, help="duration of the loaded run (default: none)")
    parser.add_argument("--size", type=int, default=300, help="synthetic equipment (default 300)")
    parser.add_argument("--churn-seconds", type=float, default=5.0, help="seconds between two changes (default 5)")
    parser.add_argument("--max-slope-mb-per-hour", type=float, default=8.0,
                        help="largest accepted slope of the resident memory (default 8 MB/h)")
    parser.add_argument("--report", type=Path, help="also write the JSON report to this file")
    options = parser.parse_args()
    report = asyncio.run(soak(options))
    text = json.dumps(report, indent=1)
    print(text)
    if options.report:
        options.report.parent.mkdir(parents=True, exist_ok=True)
        options.report.write_text(text + "\n")
    failures = [f"cycle {item['cycle']} left {item}" for item in report["cycles"]["leftovers"]]
    if (slope := report.get("run", {}).get("rss_slope_mb_per_hour", 0.0)) > options.max_slope_mb_per_hour:
        failures.append(f"resident memory grows by {slope} MB/h, above {options.max_slope_mb_per_hour} MB/h")
    for line in failures:
        print(f"Soak failed: {line}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
