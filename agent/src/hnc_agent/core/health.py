"""The health file: the service writes it, the container check reads it.

The check runs twice a minute in a process of its own: this module imports the few light
modules it needs, and nothing of the service.
"""

from __future__ import annotations

import json
import os
import time

# In the shared memory Docker gives every container: writable even when the image is read-only.
DEFAULT_HEALTH_FILE = "/dev/shm/hnc-agent-health"
# The service writes the file every ten seconds; older than this, it is stuck.
STALE_AFTER = 60


def write(path: str | os.PathLike[str], healthy: bool, at: int) -> None:
    """Say in the file whether the service is healthy, at the time ``at`` of the wall clock."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="ascii") as file:
        json.dump({"healthy": healthy, "at": at}, file)


def check() -> int:
    """0 when the service reported itself healthy within the last minute, 1 otherwise."""
    try:
        with open(os.environ.get("HEALTH_FILE", "").strip() or DEFAULT_HEALTH_FILE, encoding="ascii") as file:
            report = json.load(file)
    except (OSError, ValueError):
        return 1
    fresh = isinstance(report, dict) and isinstance(report.get("at"), int) and time.time() - report["at"] < STALE_AFTER
    return 0 if fresh and report.get("healthy") is True else 1
