"""The Wi-Fi listeners that speak through the direct connection of their agent, without a broker.

On a broker the messages of a listener make entities of Home Assistant, which ``listeners.py``
reads. Here the same messages come straight from the agent: this module keeps, for each one, the
state Home Assistant would have given that entity, under an identifier no entity can have. What
reads a listener then reads both the same way, and no entity is created.
"""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable, Iterable, Mapping
from typing import TYPE_CHECKING, Any, Protocol

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import State
from homeassistant.util import dt as dt_util

if TYPE_CHECKING:
    from datetime import datetime

# The domain of the identifiers used here: no integration has it, so none names an entity.
DOMAIN = "wifi_listener"
# The longest state Home Assistant holds, and how many clients and radios one listener is read with.
LONGEST_STATE, OBJECTS_LIMIT = 255, 2048
_PART = re.compile(r"(client|radio)/([0-9a-f]{12})/(state|attributes|measures)")
_SLOT = re.compile(r"bssids/([1-4])")
_RADIO_MEASURES = ("stations", "utilization", "signal")
_HEALTH = {"frames": "frames_per_minute", "dropped": "dropped_per_minute", "clients": "clients"}


class States(Protocol):
    """What reads the state of an entity by its identifier."""

    def get(self, entity_id: str) -> State | None:
        """The state of an entity, or None for one that does not exist."""


def _object(payload: str) -> dict[str, Any] | None:
    """A message as an object, or None when it is none."""
    try:
        read = json.loads(payload)
    except (ValueError, RecursionError):
        return None
    return read if isinstance(read, dict) else None


class DirectListener:
    """One listener, as its messages describe it."""

    def __init__(self, listener_id: str, connected: Callable[[], bool], send: Callable[[str, str], Awaitable[None]]) -> None:
        self.listener_id = listener_id
        self._connected = connected
        self._send = send
        self._there = False
        # The state of each thing the listener tells, by the object an entity of it would have.
        self._states: dict[str, State] = {}
        self._away: dict[str, State] = {}

    @property
    def available(self) -> bool:
        """Whether the listener is there: its agent is connected, and its listening is turned on."""
        return self._there and self._connected()

    def entity_id(self, name: str) -> str:
        """The identifier of one thing the listener tells."""
        return f"{DOMAIN}.{self.listener_id}_{name}"

    def objects(self) -> dict[str, str]:
        """What the listener tells, by object, each with its identifier."""
        return {name: self.entity_id(name) for name in self._states}

    def get(self, entity_id: str) -> State | None:
        """The state of one thing the listener tells, unavailable while the listener is away."""
        name = entity_id.removeprefix(f"{DOMAIN}.{self.listener_id}_")
        if (state := self._states.get(name)) is None:
            return None
        if self.available:
            return state
        if name not in self._away:
            self._away[name] = State(entity_id, STATE_UNAVAILABLE)
        return self._away[name]

    def presence(self, macs: Iterable[str], now: float, max_age: float) -> dict[str, Any] | None:
        """Whether the listener hears one of these addresses, as the tracker of a client on a broker is read (``read_trackers``).

        A client it says is there is, for as long as it listens, whatever the age of what it said;
        one it said left is read by that age. While it does not listen it says nothing.
        """
        said = [state for mac in macs if (state := self._states.get("client_" + mac.replace(":", ""))) is not None and state.state in ("home", "not_home")]
        if not said:
            return None
        status = self._states.get("status")
        latest = max(said, key=lambda state: (state.state == "home", state.last_reported))
        at = latest.last_reported.timestamp()
        if not self.available:
            return {"at": at, "quality": "agent_offline"}
        if status is None or status.state != "listening":
            return {"at": at, "quality": "listener_idle"}
        if latest.state == "home":
            return {"at": at, "quality": "observed", "home": True, "current": True}
        return {"at": at, "quality": "observed", "home": False} if now - at < max_age else {"at": at, "quality": "stale", "gone": True}

    async def tell(self, topic: str, payload: str) -> None:
        """Send one order of the listener contract; raises when it could not leave."""
        await self._send(topic, payload)

    def take(self, what: str, payload: str) -> None:
        """Read one message, named by the end of its topic; one that cannot be read is set aside alone."""
        if what == "status":
            self._there = payload == "online"
            self._away.clear()
        elif what == "info":
            self._described("status", payload)
        elif what == "analysis":
            self._described("analysis", payload)
        elif what == "health":
            told = _object(payload) or {}
            for name, field in _HEALTH.items():
                self._write(name, _number(told.get(field)))
        elif what == "follow":
            # An empty list is said by an empty message, here as in a slot.
            self._write("follow", payload)
        elif slot := _SLOT.fullmatch(what):
            self._write(f"bssids_{slot[1]}", payload)
        elif part := _PART.fullmatch(what):
            self._part(part[1], part[2], part[3], payload)

    def clients(self) -> set[str]:
        """The MAC addresses of the clients it tells of."""
        found = (name.removeprefix("client_") for name in self._states if name.startswith("client_"))
        return {":".join(compact[start:start + 2] for start in range(0, 12, 2)) for compact in found}

    def forget(self, macs: Iterable[str]) -> None:
        """Erase the clients that were removed from Network Center."""
        for mac in macs:
            self._drop("client_" + mac.replace(":", ""))

    def _described(self, name: str, payload: str) -> None:
        """A state with all that describes it in one object."""
        if (told := _object(payload)) is not None and isinstance(told.get("state"), str):
            self._write(name, told["state"], told)

    def _part(self, kind: str, address: str, leaf: str, payload: str) -> None:
        """One message about a client or a radio; an empty one takes back what was said of it."""
        name = f"{kind}_{address}"
        if leaf == "measures" and kind == "radio":
            told = _object(payload) or {}
            for measure in _RADIO_MEASURES:
                if measure in told:
                    self._write(f"{name}_{measure}", _number(told[measure]))
                else:
                    self._drop(f"{name}_{measure}")
        elif not payload:
            self._drop(name)
        elif leaf == "state":
            held = self._states.get(name)
            self._write(name, payload, dict(held.attributes) if held is not None else {})
        elif leaf == "attributes" and (described := _object(payload)) is not None:
            held = self._states.get(name)
            self._write(name, held.state if held is not None else STATE_UNKNOWN, described)

    def _write(self, name: str, state: str, attributes: Mapping[str, Any] | None = None) -> None:
        held = self._states.get(name)
        if len(state) > LONGEST_STATE or (held is None and len(self._states) >= OBJECTS_LIMIT):
            return
        now = dt_util.utcnow()
        changed: datetime = held.last_changed if held is not None and held.state == state else now
        self._states[name] = State(self.entity_id(name), state, attributes or {}, last_changed=changed, last_reported=now, last_updated=now)

    def _drop(self, name: str) -> None:
        self._states.pop(name, None)
        self._away.pop(name, None)


def _number(value: Any) -> str:
    """A measure as a sensor writes it: unknown while the listener tells none."""
    return str(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else STATE_UNKNOWN


class Over:
    """The states of Home Assistant, and over them those of the listeners reached directly."""

    def __init__(self, states: States, direct: Mapping[str, DirectListener]) -> None:
        self._states = states
        self._direct = direct

    def get(self, entity_id: str) -> State | None:
        """The state of an entity, or of what a listener tells directly."""
        if entity_id.startswith(f"{DOMAIN}."):
            listener = self._direct.get(entity_id.removeprefix(f"{DOMAIN}.").partition("_")[0])
            return listener.get(entity_id) if listener is not None else None
        return self._states.get(entity_id)
