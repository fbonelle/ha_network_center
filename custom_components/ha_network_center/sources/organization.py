"""Read native organization metadata without modifying the source device."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import floor_registry as fr
from homeassistant.helpers import label_registry as lr

from ..const import DOMAIN
from ..model.models import node_identifier
from .registry import hardware_identity

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from ..model.models import Node


def missing_organization(hass: HomeAssistant, record: Mapping[str, Any]) -> list[str]:
    """Find configured references that do not exist on this instance."""
    missing = []
    if (area := record.get("area_id")) and not ar.async_get(hass).async_get_area(area):
        missing.append(area)
    return missing + [key for key in record.get("label_ids", []) if not lr.async_get(hass).async_get_label(key)]


def linked_room(hass: HomeAssistant, device: dr.AnyDeviceEntry | None) -> str | None:
    """The room of a device; a part of another device without a room of its own is in the room of the whole."""
    return dr.async_get_effective_area_id(hass, device) if device else None


def organization(hass: HomeAssistant, node: Node, entry_id: str) -> dict[str, Any]:
    devices = dr.async_get(hass)
    linked = devices.async_get(node.device_id) if node.device_id else None
    own = devices.async_get_device_by_identifier((DOMAIN, node_identifier(entry_id, node.node_id)), entry_id)
    area_id = node.area_id or linked_room(hass, linked) or (own and own.area_id)
    area = ar.async_get(hass).async_get_area(area_id) if area_id else None
    floor = fr.async_get(hass).async_get_floor(area.floor_id) if area and area.floor_id else None
    hardware = hardware_identity(hass, linked) if isinstance(linked, dr.DeviceEntry) else {}
    labels = set(node.label_ids)
    for device in (linked, own):
        if device:
            labels.update(device.labels)
    return {
        "area_id": area_id, "label_ids": sorted(labels),
        "area": area.name if area else None,
        "floor": floor.name if floor else None,
        "labels": sorted(label.name for key in labels if (label := lr.async_get(hass).async_get_label(key))),
        "manufacturer": hardware.get("manufacturer"),
        "model": hardware.get("model"),
    }
