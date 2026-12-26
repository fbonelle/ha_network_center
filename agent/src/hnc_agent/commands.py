"""What the container runs: the agent itself, or the removal of what it retained on the broker."""

from __future__ import annotations

import asyncio
import logging
import os
import signal
from pathlib import Path

import aiomqtt

from .core import logs
from .core.config import Config, ConfigError, load
from .service import Service

_LOGGER = logging.getLogger("hnc_agent")
# Where the code of the agent is: an error is placed in it, never in a library.
_CODE = Path(__file__).parent
# Exit codes: the configuration, the broker (``remove``), and anything unforeseen. A Wi-Fi card that
# cannot listen is none of them: the agent goes on, and Network Center says what is wrong with it.
EXIT_CONFIGURATION, EXIT_BROKER, EXIT_UNFORESEEN = 2, 4, 70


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
            if name.is_relative_to(_CODE):
                place = f" at {name.relative_to(_CODE)}:{trace.tb_lineno}"
            trace = trace.tb_next
        found.append(type(leaf).__name__ + place)
    return ", ".join(sorted(set(found)))


def _load() -> Config | None:
    """The settings of the container, or None once the log said what is wrong with them."""
    try:
        return load()
    except ConfigError as err:
        _LOGGER.error("Configuration refused: %s", err)
        return None


async def _serve() -> int:
    if (config := _load()) is None:
        return EXIT_CONFIGURATION
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    try:
        await Service(config).run(stop)
    except Exception as err:  # noqa: BLE001 - the last line of an agent that stops says why, without quoting what it read
        _LOGGER.error("The agent stopped on an unforeseen error: %s", _named(err))
        return EXIT_UNFORESEEN
    return 0


async def _remove() -> int:
    if (config := _load()) is None:
        return EXIT_CONFIGURATION
    try:
        await Service(config).withdraw()
    except aiomqtt.MqttError as err:
        _LOGGER.error("The broker could not be reached (%s); nothing was cleared for certain", type(err).__name__)
        return EXIT_BROKER
    return 0


def run(arguments: list[str]) -> int:
    """Run the agent, or clear what it retained when ``arguments`` ask for ``remove``."""
    # The level of the start; the "Log level" entity of the Wi-Fi listener changes it while it runs.
    logs.configure(logs.level_of(os.environ.get("LOG_LEVEL")))
    if arguments == ["remove"]:
        return asyncio.run(_remove())
    return asyncio.run(_serve())
