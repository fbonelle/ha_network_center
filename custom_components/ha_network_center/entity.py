"""Shared entity update lifecycle.

Entities follow the runtime's refreshes; their subscriptions are counted in the runtime's
"Published topology revision" line (listeners) rather than logged one by one.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.util import slugify

from .const import DOMAIN
from .inventory.own_devices import network_device
from .model.models import node_identifier

if TYPE_CHECKING:
    from .model.models import Node
    from .runtime.coordinator import Runtime


class RuntimeEntity(Entity):
    """Entity written only when what Recorder keeps of it changes.

    Attributes kept out of Recorder (a traffic rate, a power reading, a reading time) follow
    every measurement, and each write is a state row whatever it carries. A change limited to
    them is not written: they are published with the next change of state, of availability
    or of a recorded attribute, and carry the values of that moment. The panel reads the
    live values from its own feed, and the source entities keep their own history.
    """
    _attr_should_poll = False

    def __init__(self, runtime: Runtime) -> None:
        self.runtime = runtime
        # What concerns the whole network has one device; an equipment names its own (``NodeEntity``).
        self._attr_device_info = network_device(runtime.entry_id)

    async def async_added_to_hass(self) -> None:
        """Follow runtime refreshes until the entity is removed."""
        self._published_state = self._entity_state()
        self.runtime.listeners.add(self._updated)
        self.async_on_remove(self._unsubscribe)

    @callback
    def _unsubscribe(self) -> None:
        self.runtime.listeners.discard(self._updated)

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
        if self._recorded(state) == self._recorded(self._published_state):
            return
        self._published_state = state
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
        # A row concerned by a delta gained, changed or lost fields: the last two are in
        # different parts of the delta (see ``snapshot_delta``).
        key = str(self.node_id)
        if delta is None or key in delta["node_changes"] or key in delta.get("node_removed", {}):
            super()._updated()

    @property
    def available(self) -> bool:
        """Return whether the equipment has a health evaluation."""
        return self.node_id in self.runtime.health
