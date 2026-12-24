"""Publish network changes as native timestamped Home Assistant entity states."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from homeassistant.components.event import EventEntity
from homeassistant.core import callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import DOMAIN
from .inventory.own_devices import network_device
from .storage.journal import KINDS

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback


_LOGGER = logging.getLogger(__name__)
PARALLEL_UPDATES = 0


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([NetworkChange(entry.entry_id)])


class NetworkChange(EventEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "network_changes"
    entity_id = "event.ha_network_center_network_changes"

    def __init__(self, entry_id: str) -> None:
        self.entry_id = entry_id
        self._attr_event_types = list(KINDS)
        self._attr_unique_id = f"{entry_id}_network_changes"
        self._attr_device_info = network_device(entry_id)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(self.hass, f"{DOMAIN}.{self.entry_id}.changes", self.receive))

    async def async_get_last_event_data(self) -> Any:
        """Do not restore the last change at a start.

        A restored event is written again as a new state at every start, and the Recorder then
        keeps one copy per start. The entity starts unknown instead, which readers ignore;
        the history of past changes is unaffected.
        """
        return None

    @callback
    def receive(self, kind: str, attributes: dict[str, Any]) -> None:
        _LOGGER.debug("Publishing network change: kind=%s, sources=%d", kind, len(attributes["sources"]))
        self._trigger_event(kind, attributes)
        self.async_write_ha_state()
