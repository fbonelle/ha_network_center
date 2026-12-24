"""Publish the effective network reachability of each configured node."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.helpers.entity_platform import async_get_current_platform

from .entity import NodeEntity
from .model.models import Status

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from .model.models import Node
    from .runtime.coordinator import Runtime

# Entities only read the shared runtime snapshot; no update request to serialize.
PARALLEL_UPDATES = 0


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    entry.runtime_data.node_entities.register(
        "binary_sensor", NodeConnectivity, async_get_current_platform().async_add_entities,
    )


class NodeConnectivity(NodeEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_translation_key = "node_connectivity"

    def __init__(self, runtime: Runtime, entry_id: str, node: Node) -> None:
        super().__init__(runtime, entry_id, node, "connectivity")
        # The last value published, kept while a new failure waits for its grace.
        self._held: bool | None = None

    @property
    def is_on(self) -> bool | None:
        """Connected or not, and unknown only when nothing is known.

        An equipment that sleeps or was switched off on purpose is not connected. Under
        maintenance the entity keeps saying what is really read. While a new failure waits
        for its grace the last value stands. Only an equipment without any evidence is unknown.
        """
        state = self.runtime.health.get(self.node_id)
        if state is None:
            return self._held
        value = _connected(state)
        if value is None and state.reason == "pending":
            return self._held
        self._held = value
        return value


def _connected(state: Any) -> bool | None:
    """What a health state says of the connection, or nothing when no evidence decides it."""
    status = state.effective
    if status == Status.MAINTENANCE:
        status = state.read
    elif status == Status.POWERED_OFF:
        # Declared switched off, yet it answers: the answer is what is read.
        status = Status.ONLINE if state.reason == "power_conflict" else Status.POWERED_OFF
    if status == Status.ONLINE:
        return True
    if status in (Status.OFFLINE, Status.UNREACHABLE, Status.SLEEPING, Status.POWERED_OFF):
        return False
    return None
