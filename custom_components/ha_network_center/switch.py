"""Supervision maintenance controls for the network and individual nodes."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.helpers.entity_platform import async_get_current_platform

from .const import NETWORK_CONTROLS, set_network_control
from .entity import NodeEntity, RuntimeEntity
from .inventory.own_devices import network_device
from .runtime.setting_changes import setting_origin

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from .model.models import Node
    from .runtime.coordinator import Runtime

# Entities only read the shared runtime snapshot; no update request to serialize.
PARALLEL_UPDATES = 0


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    """Create the network maintenance switch and per-equipment maintenance switches."""
    entry.runtime_data.node_entities.register(
        "switch", NodeMaintenance, async_get_current_platform().async_add_entities,
    )
    async_add_entities([MaintenanceSwitch(entry.runtime_data, entry.entry_id),
                        *(NetworkControl(entry, key) for key in NETWORK_CONTROLS)])


class NetworkControl(SwitchEntity):
    """Expose the same persistent option to dashboards and automations."""
    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_should_poll = False

    def __init__(self, entry: ConfigEntry, key: str) -> None:
        self.entry = entry
        self.key = key
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = network_device(entry.entry_id)
        self.entity_id = f"switch.ha_network_center_{key}"

    async def async_added_to_hass(self) -> None:
        async def updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
            self.async_write_ha_state()
        self.async_on_remove(self.entry.add_update_listener(updated))

    @property
    def is_on(self) -> bool:
        return bool(self.entry.options.get(self.key, NETWORK_CONTROLS[self.key]))

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._set(False)

    def _set(self, enabled: bool) -> None:
        # Told in the Journal as changed by a Home Assistant switch (an automation, a dashboard).
        with setting_origin("switch"):
            set_network_control(self.hass, self.entry, self.key, enabled)


class MaintenanceSwitch(RuntimeEntity, SwitchEntity):
    """Maintenance for the whole network: incidents are suppressed while it is on."""
    _attr_has_entity_name = True
    _attr_translation_key = "lan_maintenance"
    _attr_entity_category = EntityCategory.CONFIG
    entity_id = "switch.ha_network_center_maintenance"

    def __init__(self, runtime: Runtime, entry_id: str) -> None:
        super().__init__(runtime)
        self._attr_unique_id = f"{entry_id}_maintenance"

    @property
    def is_on(self) -> bool:
        """Return whether maintenance is active."""
        return self.runtime.global_maintenance

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Start maintenance without an end time."""
        if not self.is_on:
            self.runtime.set_maintenance(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """End maintenance."""
        if self.is_on:
            self.runtime.set_maintenance(False)



class NodeMaintenance(NodeEntity, SwitchEntity):
    """Maintenance for one equipment and the branch below it."""
    _attr_translation_key = "node_maintenance"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, runtime: Runtime, entry_id: str, node: Node) -> None:
        super().__init__(runtime, entry_id, node, "maintenance")

    @property
    def is_on(self) -> bool:
        """Return whether maintenance is active."""
        return self.node_id in self.runtime.maintenance

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Start maintenance without an end time."""
        if self.available and not self.is_on:
            self.runtime.set_maintenance(True, self.node_id)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """End maintenance."""
        if self.available and self.is_on:
            self.runtime.set_maintenance(False, self.node_id)
