"""Resolve equipment icons from local Home Assistant metadata."""

from __future__ import annotations

import re

from homeassistant.helpers import entity_registry as er

from .models import Node

ICON_PATTERN = re.compile(r"[a-z][a-z0-9_-]{0,31}:[a-z0-9][a-z0-9_-]{0,95}\Z")
DOMAIN_ICONS = {
    "camera": "mdi:cctv", "climate": "mdi:thermostat", "light": "mdi:lightbulb",
    "lock": "mdi:lock", "vacuum": "mdi:robot-vacuum",
}
MEDIA_ICONS = {"tv": "mdi:television", "speaker": "mdi:speaker", "receiver": "mdi:audio-video"}


def equipment_icon(node: Node, registry: er.EntityRegistry) -> str | None:
    """Prefer an explicit override, then an unambiguous icon from the linked device."""
    if node.icon:
        return node.icon
    if node.state_entity and (entry := registry.async_get(node.state_entity)) and entry.icon:
        return entry.icon
    if not node.device_id or node.node_type != "device":
        return None
    candidates = set()
    for entry in er.async_entries_for_device(registry, node.device_id):
        if entry.entity_category is not None:
            continue
        kind = entry.device_class or entry.original_device_class
        icon = MEDIA_ICONS.get(kind or "") if entry.domain == "media_player" else DOMAIN_ICONS.get(entry.domain)
        if icon:
            candidates.add(entry.icon or entry.original_icon or icon)
    return next(iter(candidates)) if len(candidates) == 1 else None
