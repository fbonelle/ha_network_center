"""The log of the listener: its levels, its form, and what never enters it.

What each level is for:

- ``ERROR``: the listener cannot do its work (the card, the capture, no usable frequency,
  the broker). The line says what stopped.
- ``WARNING``: it works, degraded. The line says what is degraded and what happens next.
- ``INFO``: its life, readable alone: the start, the card, the broker session, the lists it
  receives, each sweep, a radio found or on another channel, the radio it follows, each
  recovery, the stop, and one summary line at a steady interval.
- ``DEBUG``: its decisions and their counts: each pass over the frequencies, why a sweep
  is due, the kernel filter, what happens to each client, what is published.

No level carries an address, a BSSID, a network name, a host name or a topic. A radio is
named by its place in the lists Network Center writes (``1.3`` is the third BSSID of the
first list, as its text entity shows them in Home Assistant), with its band and channel; a
client by a number that only means something for the run in progress.

The level chosen applies to the listener's own loggers. The libraries stay at ``WARNING``
whatever it is: the MQTT library writes the topic of every message at ``DEBUG``, and the
topics carry the addresses the log must not hold.
"""

from __future__ import annotations

import logging

LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
_SPAN_UNITS = (("d", 86400), ("h", 3600), ("m", 60), ("s", 1))
DEFAULT_LEVEL = "INFO"
_LOGGER = logging.getLogger(__name__)
# Every logger of the listener is a child of this one.
ROOT = "hnc_agent"
# The loggers of the libraries the listener uses, held at WARNING by name as well as through
# the root logger: one of them given a level of its own would otherwise escape it.
LIBRARIES = ("mqtt", "aiomqtt", "paho", "pyroute2", "asyncio")
# The loggers of the libraries that ask a network: even what they warn of names a device, so
# only their own failures of a kind nobody foresaw would be written, and none is.
SILENT = ("pyroute2.dhcp", "zeroconf", "async_upnp_client", "NMB", "nmb", "ping3", "dns", "aiohttp", "pysnmp")
# The fact in words, then its counts as key=value: a line reads, and filters.
_FORMAT = "%(asctime)s %(levelname)-7s %(message)s"


def span(seconds: float) -> str:
    """A duration as a log tells it: ``1h11m52s``, ``5m``, ``42s``, ``250ms``.

    A number of seconds says nothing beyond a minute. Nothing is rounded beyond the second,
    and what is under one second is told in milliseconds.
    """
    if seconds <= 0:
        return "0s"
    if seconds < 1:
        return f"{max(1, round(seconds * 1000))}ms"
    left, parts = round(seconds), []
    for unit, size in _SPAN_UNITS:
        amount, left = divmod(left, size)
        if amount:
            parts.append(f"{amount}{unit}")
    return "".join(parts)


def level_of(text: str | None) -> str:
    """The level ``text`` names, whatever its case; the default one for anything else."""
    wanted = (text or "").strip().upper()
    return wanted if wanted in LEVELS else DEFAULT_LEVEL


def configure(level: str) -> str:
    """Set the log up for the process and apply ``level`` to the listener; returns the level applied."""
    logging.basicConfig(level=logging.WARNING, format=_FORMAT)
    logging.getLogger().setLevel(logging.WARNING)
    for name in LIBRARIES:
        logging.getLogger(name).setLevel(logging.WARNING)
    for name in SILENT:
        logging.getLogger(name).setLevel(logging.CRITICAL)
    return set_level(level)


def set_level(level: str) -> str:
    """Apply ``level`` to the listener's own loggers; returns the level applied."""
    applied = level_of(level)
    logging.getLogger(ROOT).setLevel(applied)
    return applied


def change_level(wanted: str, until: str = "") -> None:
    """Apply another level and say so, while the more talkative of the two applies; ``until`` says how long it holds."""
    former = current_level()
    if LEVELS.index(wanted) < LEVELS.index(former):
        set_level(wanted)
    if wanted != former:
        _LOGGER.info("Log level changed: from=%s to=%s%s", former, wanted, until)
    set_level(wanted)


def current_level() -> str:
    """The level the listener logs at now."""
    return logging.getLevelName(logging.getLogger(ROOT).getEffectiveLevel())
