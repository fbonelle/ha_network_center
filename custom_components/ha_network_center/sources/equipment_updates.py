"""The updates of the equipment, as the `update` entities of Home Assistant tell them.

Home Assistant defines what an update entity says, whatever the integration: the version
installed, the latest one, the one a user skipped, and whether an installation runs. An
equipment has those of its Home Assistant device and of the other devices that carry its MAC
address. Nothing is installed from here, and nothing is guessed: an equipment without such an
entity is told as unknown, with the version its device states when there is one.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from typing import TYPE_CHECKING, Any

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .registry import device_macs, is_own_device, names_its_tool

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant, State

    from ..model.models import Node

_UPDATE = "update"
# A version or a title is one short line, whatever an integration writes there.
_MAX_TEXT = 80


def _text(value: Any) -> str | None:
    return " ".join(value.split())[:_MAX_TEXT] or None if isinstance(value, str) else None


def _reading(entity_id: str, state: State | None) -> dict[str, Any]:
    """What one update entity says: its versions, and whether something is to install."""
    attributes = state.attributes if state is not None else {}
    installed, latest, skipped = (_text(attributes.get(key)) for key in ("installed_version", "latest_version", "skipped_version"))
    running = attributes.get("in_progress")
    if state is None or state.state not in ("on", "off"):
        where = "unknown"
    elif running is not None and running is not False:
        where = "installing"
    elif state.state == "on":
        where = "available"
    else:
        # A version a user skipped in Home Assistant is no longer offered, and is not installed.
        where = "skipped" if skipped is not None and skipped == latest != installed else "current"
    title = _text(attributes.get("title")) or _text(getattr(state, "name", None))
    return {"entity_id": entity_id, "state": where, **({"title": title} if title else {}), **({"installed": installed} if installed else {}),
            **({"latest": latest} if latest else {}), **({"auto": True} if attributes.get("auto_update") is True else {})}


def _devices_of(hass: HomeAssistant, nodes: Collection[Node], reviews: Mapping[str, Any]) -> dict[str, list[Any]]:
    """The Home Assistant devices of each equipment: the one it is linked to, then those that carry its MAC address alone."""
    registry, holders = dr.async_get(hass), defaultdict(set)
    for node in nodes:
        for mac in node.mac_addresses:
            holders[dr.format_mac(mac)].add(str(node.node_id))
    found: dict[str, list[Any]] = {}
    for node in nodes:
        if node.device_id and (device := registry.async_get(node.device_id)) is not None:
            found[str(node.node_id)] = [device]
    linked = {device.id for devices in found.values() for device in devices}
    for device in registry.devices:
        if device.id in linked or device.disabled_by or is_own_device(device):
            continue
        review = reviews.get(device.id)
        answer = review if isinstance(review, Mapping) else {}
        owners = {owner for mac in device_macs(device) for owner in holders.get(mac, ())}
        if answer.get("status") == "confirmed" and isinstance(answer.get("owner"), str):
            owners = {answer["owner"]}
        elif answer.get("status") == "rejected":
            owners.discard(str(answer.get("owner")))
        if len(owners) == 1:
            found.setdefault(owners.pop(), []).append(device)
    return found


def _version(hass: HomeAssistant, devices: Iterable[Any]) -> str | None:
    """The version the first of these devices states; that of a tool that watches the equipment is not its own."""
    for device in devices:
        if not isinstance(device, dr.ChildDeviceEntry) and (version := _text(device.sw_version)) and not names_its_tool(hass, device):
            return version
    return None


def equipment_updates(hass: HomeAssistant, nodes: Collection[Node], reviews: Mapping[str, Any], disabled: Collection[str]) -> list[dict[str, Any]]:
    """The updates of each equipment that has some, else the version it states; one that says neither is left out."""
    entities, owners = er.async_get(hass), _devices_of(hass, nodes, reviews)
    found = []
    for node_id, devices in owners.items():
        members = {entry.entity_id: entry for device in devices for entry in er.async_entries_for_device(entities, device.id)
                   if entry.domain == _UPDATE and entry.platform not in disabled}
        updates = [_reading(entity_id, hass.states.get(entity_id)) for entity_id in sorted(members)]
        if updates:
            found.append({"node_id": node_id, "updates": updates})
        elif version := _version(hass, devices):
            found.append({"node_id": node_id, "updates": [], "version": version})
    return found
