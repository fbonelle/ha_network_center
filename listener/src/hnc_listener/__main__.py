"""Entry point: ``python -m hnc_listener`` runs the listener.

``python -m hnc_listener health`` is the container check, and ``python -m hnc_listener remove``
clears from the broker everything a listener taken out of service retained there.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import sys
import time
from pathlib import Path

import aiomqtt

from .capture import CaptureError
from .config import ConfigError, load
from .radio import RadioError
from .service import Service

_LOGGER = logging.getLogger("hnc_listener")
# The health file is written every ten seconds; older than this, the service is stuck.
_HEALTH_STALE = 60
# Exit codes: the card, the configuration, the capture, the broker (``remove``), and anything unforeseen.
EXIT_CARD, EXIT_CONFIGURATION, EXIT_CAPTURE, EXIT_BROKER, EXIT_UNFORESEEN = 1, 2, 3, 4, 70


def _health() -> int:
    """0 when the service reported itself healthy within the last minute, 1 otherwise."""
    path = Path(os.environ.get("HEALTH_FILE", "/run/hnc-listener/health"))
    try:
        report = json.loads(path.read_text(encoding="ascii"))
    except (OSError, ValueError):
        return 1
    fresh = isinstance(report, dict) and isinstance(report.get("at"), int) and time.time() - report["at"] < _HEALTH_STALE
    return 0 if fresh and report.get("healthy") is True else 1


def _leaves(error: BaseException) -> list[BaseException]:
    """The errors a group holds, or the error itself."""
    if isinstance(error, BaseExceptionGroup):
        return [leaf for inner in error.exceptions for leaf in _leaves(inner)]
    return [error]


def _named(error: BaseException) -> str:
    """An error by its type and the place of the listener it was raised at, never by its text.

    The text of an unforeseen error may quote what the listener read (a part of a topic, a
    value): only its type and a place in the code are allowed in the logs.
    """
    found = []
    for leaf in _leaves(error):
        place, trace = "", leaf.__traceback__
        while trace is not None:
            name = Path(trace.tb_frame.f_code.co_filename)
            if name.parent.name == "hnc_listener":
                place = f" at {name.name}:{trace.tb_lineno}"
            trace = trace.tb_next
        found.append(type(leaf).__name__ + place)
    return ", ".join(sorted(set(found)))


async def _serve() -> int:
    try:
        config = load()
    except ConfigError as err:
        _LOGGER.error("Configuration refused: %s", err)
        return EXIT_CONFIGURATION
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    try:
        await Service(config).run(stop)
    except RadioError:
        return EXIT_CARD
    except CaptureError as err:
        # Its text is the listener's own: what could not be done, and the type of the error.
        _LOGGER.error("The capture could not be opened: %s. It needs the NET_RAW and NET_ADMIN capabilities", err)
        return EXIT_CAPTURE
    except Exception as err:  # noqa: BLE001 - the last line of a listener that stops says why, without quoting what it read
        _LOGGER.error("The listener stopped on an unforeseen error: %s", _named(err))
        return EXIT_UNFORESEEN
    return 0


async def _remove() -> int:
    try:
        config = load()
    except ConfigError as err:
        _LOGGER.error("Configuration refused: %s", err)
        return EXIT_CONFIGURATION
    try:
        await Service(config).withdraw()
    except RadioError as err:
        _LOGGER.error("The listener could not be named: %s", err)
        return EXIT_CARD
    except aiomqtt.MqttError as err:
        _LOGGER.error("The broker could not be reached (%s); nothing was cleared for certain", type(err).__name__)
        return EXIT_BROKER
    return 0


def main() -> int:
    if sys.argv[1:] == ["health"]:
        return _health()
    level = os.environ.get("LOG_LEVEL", "INFO").upper()
    logging.basicConfig(
        level=level if level in ("DEBUG", "INFO", "WARNING", "ERROR") else "INFO",
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if sys.argv[1:] == ["remove"]:
        return asyncio.run(_remove())
    return asyncio.run(_serve())


if __name__ == "__main__":
    sys.exit(main())
