"""The analysis of the Wi-Fi channels a listener makes when it is asked, read through Home Assistant.

A listener that can analyse says so with an entity of its own (``analysis`` in
``docs/listener-contract.md``): its state is where the analysis stands, its attributes what was
found, channel by channel. What another program wrote is read field by field: a channel that
does not exist, or a share that is none, is left out alone.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ..model.radios import BAND_CHANNELS
from .listeners import (
    BANDS,
    CLOCK_TOLERANCE_SECONDS,
    COMMAND_ROOT,
    WRITE_TIMEOUT_SECONDS,
    ListenerIndex,
    listener_state,
    listener_time,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant, State

# One channel of an analysis: its band, its number, the share of the time it was taken, the part
# of it the home took, and the networks of others heard there.
type ChannelShare = tuple[float, int, int, int, int]
# More channels than the three bands hold are no analysis.
MAX_CHANNELS = 120
# How long after its expected end an analysis that says nothing is given up: its listener stopped.
_OVERDUE_SECONDS = 120.0
_LONGEST_SECONDS = 900.0
_START = "start"

__all__ = ["WRITE_TIMEOUT_SECONDS", "Analysis", "ChannelShare", "analysis_command", "read_analysis"]


@dataclass(frozen=True)
class Analysis:
    """Where the analysis of one listener stands."""

    listener_id: str
    # ``idle``, ``running``, ``done`` or ``failed``; and whether the listener can start one now.
    state: str
    ready: bool
    # When one that runs is expected to end; when the last one ended, by the clock of the listener.
    ends: float | None = None
    finished: float | None = None
    channels: tuple[ChannelShare, ...] = ()


def analysis_command(listener_id: str) -> dict[str, Any]:
    """What ``mqtt.publish`` takes to ask a listener for an analysis, on the topic its contract derives from its identifier."""
    return {"topic": f"{COMMAND_ROOT}/{listener_id}/analysis/set", "payload": _START, "qos": 1, "retain": False}


def _percent(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 100 else None


def _channel(value: Any) -> ChannelShare | None:
    """One channel as the listener found it, None when it says nothing usable.

    Each way to measure a channel can only miss a part of what it carries: the share kept is
    the highest of the time the frames heard took, the time the card counted as busy, and the
    occupancy a radio of that channel announces.
    """
    if not isinstance(value, Mapping):
        return None
    band, channel, networks = BANDS.get(str(value.get("band"))), value.get("channel"), value.get("networks")
    if band is None or not isinstance(channel, int) or isinstance(channel, bool) or channel not in BAND_CHANNELS[band]:
        return None
    shares = [found for key in ("heard", "counted", "announced") if (found := _percent(value.get(key))) is not None]
    if not shares:
        return None
    count = networks if isinstance(networks, int) and not isinstance(networks, bool) and 0 <= networks <= 10_000 else 0
    return band, channel, max(shares), min(_percent(value.get("own")) or 0, max(shares)), count


def _read(listener_id: str, state: State, ready: bool, now: float) -> Analysis:
    attributes = state.attributes
    where = state.state if state.state in ("idle", "running", "done", "failed") else "idle"
    finished = listener_time(attributes.get("finished_ts"), now + CLOCK_TOLERANCE_SECONDS)
    if where == "running":
        expected = attributes.get("expected_s")
        lasts = expected if isinstance(expected, (int, float)) and not isinstance(expected, bool) and 0 < expected <= _LONGEST_SECONDS else 0.0
        # Home Assistant's own clock tells when it began. The time the listener wrote is taken only just before
        # (Home Assistant restarted meanwhile): further away, it is a clock that is not on time.
        changed = state.last_changed.timestamp()
        started = listener_time(attributes.get("started_ts"), changed)
        begun = started if started is not None and started >= changed - lasts else changed
        if now > begun + lasts + _OVERDUE_SECONDS:
            return Analysis(listener_id, "failed", ready)
        return Analysis(listener_id, "running", False, ends=begun + lasts)
    if where != "done" or finished is None:
        return Analysis(listener_id, "idle" if where == "done" else where, ready)
    listed = attributes.get("channels")
    found = [item for value in (listed[:MAX_CHANNELS] if isinstance(listed, list) else ()) if (item := _channel(value)) is not None]
    # A channel written twice is read once.
    unique = {(item[0], item[1]): item for item in found}
    return Analysis(listener_id, "done", ready, finished=finished, channels=tuple(unique[key] for key in sorted(unique)))


def read_analysis(hass: HomeAssistant, index: ListenerIndex, now: float) -> list[Analysis]:
    """The analysis of each listener that can make one, in the order of their identifiers; one that is away is not ready and says nothing."""
    found = []
    for listener in sorted(index.listeners.values(), key=lambda item: item.listener_id):
        if not listener.analysis:
            continue
        state, status = hass.states.get(listener.analysis), listener_state(hass.states.get(listener.status) if listener.status else None)
        if state is None or state.state in ("unavailable", "unknown") or status == "offline":
            found.append(Analysis(listener.listener_id, "idle", False))
            continue
        found.append(_read(listener.listener_id, state, status in ("listening", "idle"), now))
    return found
