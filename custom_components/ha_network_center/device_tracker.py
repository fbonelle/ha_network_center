"""Optional network presence from direct, fresh observations."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.device_tracker import BaseScannerEntity, SourceType
from homeassistant.helpers.entity_platform import async_get_current_platform

from .entity import NodeEntity

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from .model.models import Node
    from .runtime.coordinator import Runtime

PARALLEL_UPDATES = 0


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    entry.runtime_data.node_entities.register_optional(
        "device_tracker", "presence", InventoryPresence, async_get_current_platform().async_add_entities,
    )


class InventoryPresence(NodeEntity, BaseScannerEntity):
    _attr_source_type = SourceType.ROUTER
    _attr_translation_key = "presence"

    def __init__(self, runtime: Runtime, entry_id: str, node: Node) -> None:
        super().__init__(runtime, entry_id, node, "presence")

    @property
    def is_connected(self) -> bool | None:
        # Home, away once a source says the device is absent, and unknown only without any reading.
        presence = self.runtime.inventory_values.get(self.node_id, {}).get("presence")
        return presence if isinstance(presence, bool) else None
