"""Publish the effective network reachability of each configured node."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.helpers.entity_platform import async_get_current_platform

from .entity import NodeEntity
from .models import Status

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from .coordinator import Runtime
    from .models import Node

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

    @property
    def is_on(self) -> bool | None:
        state = self.runtime.health.get(self.node_id)
        if state is None or state.reason == "pending":
            return None
        if state.effective == Status.ONLINE:
            return True
        if state.effective in (Status.OFFLINE, Status.UNREACHABLE):
            return False
        return None
