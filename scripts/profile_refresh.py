"""Time the supervision refresh and the snapshot on synthetic topologies, with a ceiling.

The integration recomputes every equipment's row at each refresh (every five seconds and
at each change of a watched entity). This bench runs a real Home Assistant core in a
temporary directory, like the smoke test, loads the integration from the working copy,
and times ``Runtime._refresh`` on synthetic topologies of 41, 300 and 1,000 equipment
(a gateway, a router, three access points, two switches, then wired and Wi-Fi clients).

It prints one JSON report and exits with an error when the median refresh at 300
equipment exceeds ``--max-ms`` (default 60 ms, several times the reference measure,
to absorb slower CI machines). ``--profile DIR`` also writes a cProfile summary of the
integration's own functions per size. Synthetic data only (see ``bench_harness.py``).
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
from time import perf_counter

from bench_harness import DOMAIN, add_entry, load_topology, running_core

SIZES = (41, 300, 1000)
# The size the ceiling applies to: large enough to show a regression, quick in CI.
CHECKED_SIZE = 300
REFRESHES = 20


async def measure(profile_dir: Path | None) -> dict[int, dict[str, object]]:
    async with running_core() as hass:
        entry = await add_entry(hass)
        runtime = entry.runtime_data
        report: dict[int, dict[str, object]] = {}
        for size in SIZES:
            await load_topology(hass, entry, size)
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
