"""The effects of a supervision refresh outside the snapshot, each kept from stopping the others.

A refresh reads the sources, decides the health of every equipment and reconciles the
incidents: a failure there keeps the last snapshot and is reported in Repairs (see
``Runtime.refresh``). What follows only tells the world what was decided: the incident
events on the bus, the Journal lines of a setting or of a transition, the absence alerts.
One of them failing must not withhold the snapshot from the panel nor the other effects:
each runs on its own, and its failure is logged once per episode with the name of the
effect, its error type and where it was raised, never its text, which can quote entity data.
"""

from __future__ import annotations

import logging
import traceback
from collections.abc import Callable
from pathlib import PurePath
from typing import ParamSpec

_P = ParamSpec("_P")

_LOGGER = logging.getLogger(__name__)


def failure_of(err: BaseException) -> tuple[str, str]:
    """The error type and the file and line it was raised at: what a log may say of a failure."""
    frames = traceback.extract_tb(err.__traceback__)
    if not frames:
        return type(err).__name__, "unknown"
    frame = frames[-1]
    return type(err).__name__, f"{PurePath(frame.filename).name}:{frame.lineno}"


class EffectGuard:
    """Runs each effect of a refresh on its own and remembers which ones are failing."""

    def __init__(self) -> None:
        # Effect name → error type and location of its failure, while it keeps failing.
        self.failing: dict[str, tuple[str, str]] = {}

    def run(self, name: str, effect: Callable[_P, object], *args: _P.args, **kwargs: _P.kwargs) -> bool:
        """Run one effect; False when it failed, which never reaches the caller as an exception.

        ``name`` is one of a few fixed words (``incident_events``, ``journal_transitions``,
        ``setting_lines``, ``absence_alerts``): it is what the log says of the effect.
        """
        try:
            effect(*args, **kwargs)
        except Exception as err:  # noqa: BLE001 - any failure of one effect is logged and the refresh goes on
            failure = failure_of(err)
            if self.failing.get(name) != failure:
                self.failing[name] = failure
                _LOGGER.warning("Supervision effect failed: effect=%s, error=%s, location=%s; "
                                "the refresh goes on", name, *failure)
            return False
        if self.failing.pop(name, None) is not None:
            _LOGGER.info("Supervision effect recovered: effect=%s", name)
        return True
