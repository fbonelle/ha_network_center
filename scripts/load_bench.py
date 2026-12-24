"""Measure the supervision under load and compare it with the budgets of the machine that runs it.

``profile_refresh.py`` times one quiet refresh. This bench measures what a household sees
when many things happen at once, on synthetic topologies of 300 and 1,000 equipment, in a
real Home Assistant core (see ``bench_harness.py``):

- **steady**: the quiet refresh of every five seconds, its 50th, 95th and 99th percentiles;
- **burst**: 500 equipment (or every client when there are fewer) change state in the same
  turn of the event loop, then 50 more one by one over a second, with 0, 1 and 10
  subscribers that follow the topology as the panel does (incremental feed). It gives the
  number of refreshes the changes were coalesced into, their 95th percentile, how late the
  event loop of Home Assistant ran (a timer every 5 ms measures its delay) and the bytes
  sent to the subscribers per published revision;
- **reconnect**: ten subscribers end their subscription and subscribe again in the same
  turn, as browsers do after a reload of Home Assistant: the time it takes, the bytes sent
  and the delay of the event loop.

The failure grace is set to zero for the bench so that a burst is published at once, with
its incidents and Journal lines, as it would be once the grace has passed.

The report is one JSON document (``--report FILE`` also writes it). ``--budgets FILE``
compares the checked figures with the budgets measured on the same machine. A size above its
budget is an error; a time above its budget is a warning, because a machine that hosts other
services gives times that move with them (``--annotate`` also shows each of those warnings
on the page of a GitHub Actions run). A run says how it ended (``bench_budgets.py``): it only
measured, it compared and every figure is within budget, a time is slower than its budget, a
size exceeds its own, or it could not compare. Without ``--require-budgets`` a missing file only measures, so that a new
machine can be calibrated; with it, as on the runner that promises a comparison, a missing
file is an error. A file that exists and cannot be compared is always an error.
``--summary FILE`` writes the conclusion and each checked figure as Markdown, for the
summary of a workflow job. ``--calibrate N --write FILE`` runs the bench N times and writes
budgets: the highest of the N values plus 50 % for times (and at least 5 ms more, since a
few milliseconds of noise are not a regression), plus 10 % for bytes, which do not vary.
Budgets belong to one machine: compare figures from the same machine only. Synthetic data
only.
"""

from __future__ import annotations

import argparse
import asyncio
import inspect
import json
import platform
import sys
from collections.abc import Callable
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace
from typing import Any

from homeassistant.components.websocket_api import messages
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant
from homeassistant.helpers.json import json_bytes

from bench_budgets import SIZES, SUBSCRIBERS, budgets_from, calibration_summary, judge, summary
from bench_harness import add_entry, load_topology, running_core

STEADY_REFRESHES = {300: 200, 1000: 80}
BURST = 500
SPREAD = 50
SPREAD_SECONDS = 1.0
RECONNECTS = 10
LAG_PERIOD = 0.005


def percentile(values: list[float], share: float) -> float:
    """The value below which ``share`` of the sorted values lie (nearest rank), 0 for no value."""
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round(share * len(ordered) + 0.5) - 1))]


class Subscriber:
    """A WebSocket connection of an administrator that counts the bytes it is sent."""

    def __init__(self) -> None:
        self.user = SimpleNamespace(is_admin=True)
        self.subscriptions: dict[int, Callable[[], None]] = {}
        self.sent = 0

    def send_event(self, msg_id: int, event: Any) -> None:
        # Serialized as Home Assistant serializes an event before writing it to the socket.
        self.sent += len(json_bytes(messages.event_message(msg_id, event)))

    def send_result(self, msg_id: int, result: Any = None) -> None:
        self.sent += len(json_bytes(messages.result_message(msg_id, result)))

    def send_error(self, msg_id: int, code: str, message: str) -> None:
        raise RuntimeError(f"subscription refused: {code}")


class LagSampler:
    """How late the event loop wakes a timer that asks to run every few milliseconds.

    The timer is armed before the measured work starts (entering waits until it is), and
    leaving lets the timer that was waiting while the work ran report how late it woke:
    work that blocks the loop is always measured, even when it ends before the next turn.
    """

    def __init__(self) -> None:
        self.delays: list[float] = []
        self._task: asyncio.Task[None] | None = None
        self._armed = asyncio.Event()

    async def _run(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            asked = loop.time()
            self._armed.set()
            await asyncio.sleep(LAG_PERIOD)
            self.delays.append(max(0.0, (loop.time() - asked - LAG_PERIOD) * 1000))

    async def __aenter__(self) -> LagSampler:
        self._task = asyncio.get_running_loop().create_task(self._run())
        await self._armed.wait()
        return self

    async def __aexit__(self, *_exc: object) -> None:
        if self._task is None:
            return
        # The timer armed before the work, or during it, wakes and reports before it is stopped.
        count = len(self.delays)
        while len(self.delays) == count and not self._task.done():
            await asyncio.sleep(LAG_PERIOD)
        self._task.cancel()


class RefreshCounter:
    """Counts and times the refreshes the runtime runs, without changing them."""

    def __init__(self, runtime: Any) -> None:
        self.durations: list[float] = []
        original = runtime._refresh

        def counted() -> None:
            started = perf_counter()
            original()
            self.durations.append((perf_counter() - started) * 1000)
        runtime._refresh = counted


def subscribe(hass: HomeAssistant, subscriber: Subscriber, msg_id: int) -> None:
    """Subscribe like the panel: an incremental feed of the topology, fields removed from a row included."""
    from custom_components.ha_network_center.panel import websocket_api

    inspect.unwrap(websocket_api.subscribe_topology)(
        hass, subscriber, {"id": msg_id, "type": "ha_network_center/subscribe_topology", "incremental": True,
                           "removals": True, "schema_version": websocket_api.SCHEMA_VERSION})


async def settle(hass: HomeAssistant) -> None:
    """Let Home Assistant handle the state changes and the coalesced refresh they asked for."""
    for _ in range(3):
        await hass.async_block_till_done()
        await asyncio.sleep(0)


async def burst(hass: HomeAssistant, runtime: Any, clients: list[str], state: str, subscribers: int) -> dict[str, float]:
    """Change many states at once, then a few one by one, and measure what it costs."""
    followers = [Subscriber() for _ in range(subscribers)]
    for n, follower in enumerate(followers, 1):
        subscribe(hass, follower, n)
    counter = RefreshCounter(runtime)
    sent_before = sum(follower.sent for follower in followers)
    revision = runtime.revision
    async with LagSampler() as lag:
        started = perf_counter()
        for entity_id in clients[:BURST]:
            hass.states.async_set(entity_id, state, {"device_class": "connectivity"})
        await settle(hass)
        burst_ms = (perf_counter() - started) * 1000
        for entity_id in clients[BURST:BURST + SPREAD]:
            hass.states.async_set(entity_id, state, {"device_class": "connectivity"})
            await asyncio.sleep(SPREAD_SECONDS / SPREAD)
        await settle(hass)
    for follower in followers:
        for unsubscribe in follower.subscriptions.values():
            unsubscribe()
    del runtime._refresh
    revisions = runtime.revision - revision
    sent = sum(follower.sent for follower in followers) - sent_before
    return {"refreshes": len(counter.durations), "revisions": revisions, "burst_ms": round(burst_ms, 2),
            "p95_ms": round(percentile(counter.durations, 0.95), 2),
            "lag_p99_ms": round(percentile(lag.delays, 0.99), 2), "lag_max_ms": round(max(lag.delays, default=0), 2),
            "bytes_per_revision": round(sent / revisions) if revisions and followers else 0}


async def reconnect(hass: HomeAssistant, runtime: Any) -> dict[str, float]:
    """Ten subscribers leave and come back in the same turn of the event loop."""
    followers = [Subscriber() for _ in range(RECONNECTS)]
    for n, follower in enumerate(followers, 1):
        subscribe(hass, follower, n)
    await settle(hass)
    before = sum(follower.sent for follower in followers)
    async with LagSampler() as lag:
        await asyncio.sleep(LAG_PERIOD * 4)
        started = perf_counter()
        for n, follower in enumerate(followers, 1):
            follower.subscriptions.pop(n)()
            subscribe(hass, follower, n)
        elapsed = (perf_counter() - started) * 1000
        await asyncio.sleep(LAG_PERIOD * 4)
    for follower in followers:
        for unsubscribe in follower.subscriptions.values():
            unsubscribe()
    return {"ms": round(elapsed, 2), "bytes": sum(follower.sent for follower in followers) - before,
            "lag_max_ms": round(max(lag.delays, default=0), 2)}


async def measure() -> dict[str, Any]:
    """One run of every scenario on every size."""
    from custom_components.ha_network_center.const import FAILURE_GRACE

    report: dict[str, Any] = {}
    async with running_core() as hass:
        entry = await add_entry(hass)
        runtime = entry.runtime_data
        for size in SIZES:
            records = await load_topology(hass, entry, size)
            runtime.supervision[FAILURE_GRACE] = 0
            durations = []
            for _ in range(STEADY_REFRESHES[size]):
                started = perf_counter()
                runtime._refresh()
                durations.append((perf_counter() - started) * 1000)
            figures: dict[str, Any] = {"steady": {
                "p50_ms": round(percentile(durations, 0.5), 2), "p95_ms": round(percentile(durations, 0.95), 2),
                "p99_ms": round(percentile(durations, 0.99), 2)}}
            clients = [str(record["state_entity"]) for record in records if not record.get("node_type")]
            for subscribers in SUBSCRIBERS:
                # Down, then back: every burst changes what is published.
                down = await burst(hass, runtime, clients, "off", subscribers)
                up = await burst(hass, runtime, clients, "on", subscribers)
                figures[f"burst_{subscribers}"] = {key: max(down[key], up[key]) for key in down}
            figures["reconnect"] = await reconnect(hass, runtime)
            report[str(size)] = figures
    return report


def write(path: Path | None, text: str) -> None:
    """Write a report, a summary or budgets to its file, when one was asked for."""
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--budgets", type=Path, help="budgets of this machine, to compare the run with")
    parser.add_argument("--require-budgets", action="store_true",
                        help="fail when the budgets file is missing instead of only measuring")
    parser.add_argument("--report", type=Path, help="also write the JSON report to this file")
    parser.add_argument("--summary", type=Path, help="write how the run ended, as Markdown, to this file")
    parser.add_argument("--annotate", action="store_true",
                        help="show each time above its budget as a warning of the GitHub Actions run")
    parser.add_argument("--calibrate", type=int, metavar="N", help="run N times and derive budgets")
    parser.add_argument("--write", type=Path, help="with --calibrate, where to write the budgets")
    parser.add_argument("--machine", default=platform.node(), help="name recorded with calibrated budgets")
    options = parser.parse_args(argv)
    if options.require_budgets and options.budgets is None:
        parser.error("--require-budgets needs --budgets")
    if options.calibrate is not None:
        if options.calibrate < 1:
            parser.error("--calibrate needs at least one run")
        if options.budgets is not None:
            parser.error("--calibrate writes budgets and compares with none: leave --budgets out")
        reports = [asyncio.run(measure()) for _ in range(options.calibrate)]
        budgets = budgets_from(reports, options.machine, HA_VERSION, platform.python_version())
        text = json.dumps(budgets, indent=1) + "\n"
        write(options.write, text)
        write(options.summary, calibration_summary(budgets))
        print(text)
        return 0
    report = asyncio.run(measure())
    text = json.dumps(report, indent=1)
    print(text)
    write(options.report, text + "\n")
    verdict = judge(report, options.budgets, options.require_budgets)
    write(options.summary, summary(verdict, report, HA_VERSION))
    print(verdict.detail, file=sys.stderr)
    for line in verdict.over:
        print(f"Budget exceeded: {line}", file=sys.stderr)
    for line in verdict.slower:
        print(f"Slower than its budget (warning only): {line}", file=sys.stderr)
    if options.annotate and verdict.slower:
        # A workflow command: GitHub Actions shows it as a warning on the page of the run.
        print(f"::warning title=Load bench slower than its budgets::{'; '.join(verdict.slower)}")
    if verdict.budgets is None and verdict.code == 0 and options.budgets is not None:
        print("Budgets this run would give (calibrate with --calibrate for budgets to commit):", file=sys.stderr)
        print(json.dumps(budgets_from([report], options.machine, HA_VERSION, platform.python_version()), indent=1),
              file=sys.stderr)
    return verdict.code


if __name__ == "__main__":
    sys.exit(main())
