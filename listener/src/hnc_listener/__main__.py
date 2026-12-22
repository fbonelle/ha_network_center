"""Entry point: ``python -m hnc_listener``, and ``python -m hnc_listener health`` for the container check."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import sys
import time
from pathlib import Path

from .config import ConfigError, load
from .radio import RadioError
from .service import Service

# The health file is written every ten seconds; older than this, the service is stuck.
_HEALTH_STALE = 60


def _health() -> int:
    """0 when the service reported itself healthy within the last minute, 1 otherwise."""
    path = Path(os.environ.get("HEALTH_FILE", "/run/hnc-listener/health"))
    try:
        report = json.loads(path.read_text(encoding="ascii"))
    except (OSError, ValueError):
        return 1
    fresh = isinstance(report, dict) and isinstance(report.get("at"), int) and time.time() - report["at"] < _HEALTH_STALE
    return 0 if fresh and report.get("healthy") is True else 1


async def _serve() -> int:
    try:
        config = load()
    except ConfigError as err:
        logging.getLogger("hnc_listener").error("Configuration refused: %s", err)
        return 2
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    try:
        await Service(config).run(stop)
    except RadioError:
        return 1
    return 0


def main() -> int:
    if sys.argv[1:] == ["health"]:
        return _health()
    level = os.environ.get("LOG_LEVEL", "INFO").upper()
    logging.basicConfig(
        level=level if level in ("DEBUG", "INFO", "WARNING", "ERROR") else "INFO",
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    return asyncio.run(_serve())


if __name__ == "__main__":
    sys.exit(main())
