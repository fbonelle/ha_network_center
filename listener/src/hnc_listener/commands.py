"""What the container runs: the listener itself, or the removal of what it retained on the broker."""

from __future__ import annotations

import asyncio
import logging
import os
import signal
from pathlib import Path

import aiomqtt

from . import logs
from .capture import CaptureError
from .config import ConfigError, load
from .radio import RadioError
from .service import Service

_LOGGER = logging.getLogger("hnc_listener")
# Exit codes: the card, the configuration, the capture, the broker (``remove``), and anything unforeseen.
EXIT_CARD, EXIT_CONFIGURATION, EXIT_CAPTURE, EXIT_BROKER, EXIT_UNFORESEEN = 1, 2, 3, 4, 70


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


def run(arguments: list[str]) -> int:
    """Run the listener, or clear what it retained when ``arguments`` ask for ``remove``."""
    # The level of the start; the "Log level" entity of the listener changes it while it runs.
    logs.configure(logs.level_of(os.environ.get("LOG_LEVEL")))
    if arguments == ["remove"]:
        return asyncio.run(_remove())
    return asyncio.run(_serve())
