"""What the Home Assistant device of each equipment shows, and what a user changes on its page.

Each record has one device. Its page gives the manufacturer and the model the record shows,
the room of the equipment and the way to its record in the panel. A user can also rename that
device there, or move it to another room: the last change wins, on whichever side it was made,
so that Home Assistant and the panel never name two rooms or two names for one equipment.

This module only decides. ``node_entities`` writes the devices, and the reconciliation with the
registries (``lifecycle``) writes the records.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import TYPE_CHECKING, Any, NamedTuple

from homeassistant.helpers import device_registry as dr

from ..const import DOMAIN, PANEL_PATH, VERSION
from ..model.models import MAX_NAME_LENGTH, node_identifier
from ..sources.organization import linked_room

if TYPE_CHECKING:
    from uuid import UUID

    from homeassistant.core import HomeAssistant

# An address of the panel, as the page of a device opens it without leaving Home Assistant.
PANEL_ADDRESS = f"homeassistant://{PANEL_PATH}"
# What a user changes on the page of a device, by the names the device registry gives its fields.
USER_FIELDS = frozenset({"area_id", "labels", "name_by_user"})


class Given(NamedTuple):
    """What the last pass read in a record and left on its device."""

    room: str | None
    area_id: str | None
    labels: frozenset[str]


def record_address(node_id: UUID) -> str:
    """The address that opens the record of an equipment in the panel."""
    return f"{PANEL_ADDRESS}?view=topology&equipment={node_id}"


def network_device(entry_id: str) -> dr.DeviceInfo:
    """The device that holds what concerns the whole network: its states, its settings and its changes."""
    return dr.DeviceInfo(identifiers={(DOMAIN, entry_id)})


def register_network_device(hass: HomeAssistant, entry_id: str, name: str) -> None:
    """Create or update that device, under the name of the integration in the language of Home Assistant."""
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry_id, identifiers={(DOMAIN, entry_id)}, name=name, entry_type=dr.DeviceEntryType.SERVICE,
        sw_version=VERSION, configuration_url=PANEL_ADDRESS)


def device_record(entry_id: str, device: dr.DeviceEntry | dr.ChildDeviceEntry) -> str | None:
    """The record a device of this integration stands for, or None for the device of the whole network."""
    prefix = f"{entry_id}_"
    return next((name.removeprefix(prefix) for domain, name in device.identifiers if domain == DOMAIN and name.startswith(prefix)), None)


def node_device(hass: HomeAssistant, entry_id: str, node_id: UUID | str) -> dr.DeviceEntry | None:
    """The device of a record, when Home Assistant holds it."""
    return dr.async_get(hass).async_get_device_by_identifier((DOMAIN, node_identifier(entry_id, node_id)), entry_id)


def room_of_link(hass: HomeAssistant, device_id: str | None) -> str | None:
    """The room of the device a record is linked to."""
    return linked_room(hass, dr.async_get(hass).async_get(device_id)) if device_id else None


def chosen_elsewhere(room: str | None, current: str | None, given: Given | None) -> bool:
    """Whether the room of a device was changed on its page since the last pass, and its record not yet.

    Taking out the room a device had from the one its record is linked to is no choice: the
    record names no room, and follows that device.
    """
    return given is not None and room == given.room and current != given.area_id and bool(room or current)


def room_to_give(room: str | None, linked: str | None, current: str | None, given: Given | None) -> str | None:
    """The room a device should be in.

    ``room`` is the one of the record, ``linked`` the one of the device it is linked to,
    ``current`` the one the device is in and ``given`` what the last pass left, or None for the
    first pass since the start. The room of the record comes first, then the one of the linked
    device. A room chosen on the page of the device since the last pass is left alone: the
    record takes it (``chosen_room``).
    """
    if given is None:
        return room or current or linked
    return current if chosen_elsewhere(room, current, given) else room or linked


def chosen_room(room: str | None, linked: str | None, current: str | None, given: Given | None) -> str | None:
    """The room a record should name, once the page of its device had its say.

    A room chosen there becomes the one of the record. The room of the linked device is not
    written: the record follows it. Nothing chosen there since a change made in the panel, or a
    device without a room at the start, leaves the record as it is.
    """
    if current == room or (current is None if given is None else not chosen_elsewhere(room, current, given)):
        return room
    return None if current == linked else current


def user_name(device: dr.DeviceEntry) -> str:
    """The name given to a device on its page, as a record can carry it; empty without one."""
    return (device.name_by_user or "").strip()[:MAX_NAME_LENGTH].strip()


def labels_taken_out(labels: Collection[str], device: dr.DeviceEntry, given: Given | None) -> frozenset[str]:
    """The labels of a record taken off its device on the page of the device.

    A label is told apart from one the device never had only when a pass gave it to the device.
    """
    return given.labels.intersection(labels) - device.labels if given else frozenset()


def adopt_user_changes(hass: HomeAssistant, entry_id: str, record: dict[str, Any], given: Given | None) -> None:
    """Write in a record what was changed on the page of its device: its name, its room, a label taken out."""
    if not record.get("node_id") or (device := node_device(hass, entry_id, record["node_id"])) is None:
        return
    if name := user_name(device):
        record["name"] = name
    room = chosen_room(record.get("area_id"), room_of_link(hass, record.get("device_id")), device.area_id, given)
    if room:
        record["area_id"] = room
    else:
        record.pop("area_id", None)
    if taken_out := labels_taken_out(record.get("label_ids", ()), device, given):
        record["label_ids"] = [label for label in record["label_ids"] if label not in taken_out]


def row_identity(row: Mapping[str, Any]) -> dict[str, str | None]:
    """The manufacturer and the model of an equipment, as its published row gives them; nothing before that row exists."""
    if not row:
        return {}
    identity = row.get("identity") or {}
    return {field: identity.get(field) for field in ("manufacturer", "model")}
