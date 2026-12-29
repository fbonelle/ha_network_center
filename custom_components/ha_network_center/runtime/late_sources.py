"""The sources that have given nothing since Home Assistant started, waited for during a pause.

A pause of supervision freezes what is read. A start of Home Assistant leaves nothing to
freeze: an integration can come back minutes after it, once its own device answers, and what
it reads would stay without news until the pause ends. Each of its entities is therefore
waited for until its first value, and so is each agent until it first speaks: the sources are
then read again, a moment later, once for all those that came together.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Collection
from typing import TYPE_CHECKING, Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import callback
from homeassistant.helpers.event import async_call_later, async_track_state_change_event

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant, State

_LOGGER = logging.getLogger(__name__)

# An integration gives its entities back one after the other: they are read together.
SETTLE_SECONDS = 5.0


def _has_value(state: State | None) -> bool:
    return state is not None and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)


def _silent_since_start(state: State | None, started_at: float | None) -> bool:
    """Whether an entity has given nothing since Home Assistant started (``started_at``, None until it has).

    The entity of an integration that is not there is brought back without a value (``restored``).
    One that lost its value afterwards did give something: that is what the pause keeps.
    """
    if state is None or state.attributes.get("restored"):
        return True
    return not _has_value(state) and (started_at is None or state.last_changed.timestamp() < started_at)


class LateSources:
    """Has the sources read again, during a pause, when one that had given nothing speaks at last."""

    def __init__(self, hass: HomeAssistant, read_again: Callable[[], object]) -> None:
        self.hass = hass
        self._read_again = read_again
        # The entities still waited for, and the agents that were there at least once.
        self._silent: set[str] = set()
        self._heard_agents: set[str] = set()
        self._waiting = False
        self._unlisten: Callable[[], None] | None = None
        self._timer: Callable[[], None] | None = None

    @callback
    def wait(self, entities: Collection[str], started_at: float | None) -> None:
        """From now on, wait for the entities that have given nothing: the others were just read."""
        self.stop()
        self._waiting = True
        self._silent = {entity_id for entity_id in entities if _silent_since_start(self.hass.states.get(entity_id), started_at)}
        if self._silent:
            self._unlisten = async_track_state_change_event(self.hass, self._silent, self._changed)
        _LOGGER.debug("Waiting for sources during a pause: entities=%d", len(self._silent))

    @callback
    def stop(self) -> None:
        """Wait for nothing any more, leaving neither subscription nor timer."""
        for remove in (self._unlisten, self._timer):
            if remove is not None:
                remove()
        self._unlisten = self._timer = None
        self._waiting = False

    @callback
    def agents_there(self, online: Collection[str]) -> None:
        """The agents that are there now: one that never was has something to say that nobody read."""
        arrived = set(online) - self._heard_agents
        self._heard_agents |= arrived
        if arrived and self._waiting:
            self._soon()

    @callback
    def _changed(self, event: Any) -> None:
        if (entity_id := event.data["entity_id"]) in self._silent and _has_value(event.data["new_state"]):
            self._silent.discard(entity_id)
            self._soon()

    def _soon(self) -> None:
        if self._timer is None:
            self._timer = async_call_later(self.hass, SETTLE_SECONDS, self._read)

    @callback
    def _read(self, _now: Any) -> None:
        self._timer = None
        _LOGGER.debug("Sources read again during a pause: still_waited_for=%d", len(self._silent))
        self._read_again()
