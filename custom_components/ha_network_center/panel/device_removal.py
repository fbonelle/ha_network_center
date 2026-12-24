"""The removal Home Assistant offers on the page of a device, and for several devices from its list.

Home Assistant only asks for a confirmation there: it can neither say what goes with an equipment
nor ask what becomes of the ones below it. An equipment others depend on is therefore refused
with a sentence that sends to Network Center, whose window asks. Any other one goes as from the
panel, with everything Network Center keeps of it.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.translation import async_get_translations

from ..const import DOMAIN
from ..inventory.equipment_removal import Removal, read_neighbors
from ..inventory.own_devices import device_record
from .removal_commands import finish_removal, tell_removal, tree_left, write_removal

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.device_registry import DeviceEntry

_LOGGER = logging.getLogger(__name__)


async def remove_from_device_page(hass: HomeAssistant, entry: ConfigEntry, device: DeviceEntry) -> bool:
    """Remove the equipment a device stands for; a refusal is raised with its reason, in the language of Home Assistant."""
    if entry.state is not ConfigEntryState.LOADED:
        return False
    if (node_id := device_record(entry.entry_id, device)) is None:
        raise await _refused(hass, "remove_device_network")
    neighbors = await read_neighbors(hass, entry)
    runtime = entry.runtime_data
    async with runtime.inventory_monitor.lock:
        removal = Removal(hass, entry, [node_id], [], neighbors)
        if not removal.known():
            # The record is gone already, and its device is about to leave.
            return True
        if runtime.import_lock.locked():
            raise await _refused(hass, "remove_device_busy")
        if removal.branch or removal.networks[node_id] or removal.observer == node_id:
            raise await _refused(hass, "remove_device_needed")
        written = await write_removal(hass, entry, removal, [node_id], tree_left(removal, [node_id], None))
    tell_removal(hass, entry, removal, "registry")
    await finish_removal(hass, runtime, removal, [node_id], written)
    # The device leaves with its entities, and without what Home Assistant would keep of it.
    await runtime.node_entities.wait()
    return True


async def _refused(hass: HomeAssistant, reason: str) -> HomeAssistantError:
    """The refusal as Home Assistant shows it. It names no equipment: Home Assistant logs that sentence."""
    _LOGGER.warning("Device removal rejected: reason=%s", reason)
    words = await async_get_translations(hass, hass.config.language, "exceptions", [DOMAIN])
    return HomeAssistantError(words.get(f"component.{DOMAIN}.exceptions.{reason}.message", reason))
