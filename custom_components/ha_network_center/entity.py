"""Shared entity update lifecycle.

Entities follow the runtime's refreshes; their subscriptions are counted in the runtime's
"Published topology revision" line (listeners) rather than logged one by one.
"""

from __future__ import annotations

from time import monotonic
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.event import async_call_later
from homeassistant.util import slugify

from .const import DOMAIN
from .node_entities import node_identifier

if TYPE_CHECKING:
    from .coordinator import Runtime
    from .models import Node

# The shortest time between two writes that only change unrecorded attributes (a traffic
# rate, a power reading): they follow every measurement, and each write is a state row.
VOLATILE_WRITE_SECONDS = 60.0


class RuntimeEntity(Entity):
    """Entity written only when its published state, availability or attributes change.

    A change limited to attributes kept out of Recorder is written at most once a minute:
    the last value is still written when the minute ends, so it never stays stale.
    """
    _attr_should_poll = False
    _written_at = 0.0
    _deferred: CALLBACK_TYPE | None = None

    def __init__(self, runtime: Runtime) -> None:
        self.runtime = runtime

    async def async_added_to_hass(self) -> None:
        """Follow runtime refreshes until the entity is removed."""
        self._published_state = self._entity_state()
        self.runtime.listeners.add(self._updated)
        self.async_on_remove(self._unsubscribe)

    @callback
    def _unsubscribe(self) -> None:
        self.runtime.listeners.discard(self._updated)
        if self._deferred is not None:
            self._deferred()
            self._deferred = None

    def _entity_state(self) -> tuple[Any, ...]:
        return self.available, self.state, self.extra_state_attributes

    def _recorded(self, state: tuple[Any, ...]) -> tuple[Any, ...]:
        """The part of a published state that Recorder keeps."""
        available, value, attributes = state
        volatile = self._unrecorded_attributes
        if not volatile or not attributes:
            return state
        return available, value, {key: item for key, item in attributes.items() if key not in volatile}

    @callback
    def _updated(self) -> None:
        state = self._entity_state()
        if state == self._published_state:
            return
        wait = VOLATILE_WRITE_SECONDS - (monotonic() - self._written_at)
        if wait > 0 and self._recorded(state) == self._recorded(self._published_state):
            if self._deferred is None:
                self._deferred = async_call_later(self.hass, wait, self._write_deferred)
            return
        self._write(state)

    @callback
    def _write_deferred(self, _now: Any = None) -> None:
        self._deferred = None
        state = self._entity_state()
        if state != self._published_state:
            self._write(state)

    def _write(self, state: tuple[Any, ...]) -> None:
        if self._deferred is not None:
            self._deferred()
            self._deferred = None
        self._published_state = state
        self._written_at = monotonic()
        self.async_write_ha_state()


class NodeEntity(RuntimeEntity):
    """Entity attached to one equipment, updated only when the snapshot delta concerns it."""
    _attr_has_entity_name = True

    def __init__(self, runtime: Runtime, entry_id: str, node: Node, role: str) -> None:
        super().__init__(runtime)
        self.node_id = node.node_id
        identifier = node_identifier(entry_id, node.node_id)
        self._attr_unique_id = f"{identifier}_{role}"
        platform = {"presence": "device_tracker", "connectivity": "binary_sensor",
                    "maintenance": "switch"}.get(role, "sensor")
        self.entity_id = f"{platform}.{slugify(f'ha_network_center_{node.name}_{role}')}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, identifier)})

    @callback
    def _updated(self) -> None:
        delta = self.runtime.last_delta
        if delta is None or str(self.node_id) in delta["node_changes"]:
            super()._updated()

    @property
    def available(self) -> bool:
        """Return whether the equipment has a health evaluation."""
        return self.node_id in self.runtime.health
