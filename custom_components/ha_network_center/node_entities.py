"""Synchronize integration-owned node devices and entity platforms."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from homeassistant.core import callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr

from .const import DOMAIN

if TYPE_CHECKING:
    from uuid import UUID

    from .coordinator import Runtime
    from .topology import Topology


_LOGGER = logging.getLogger(__name__)


def node_identifier(entry_id: str, node_id: UUID) -> str:
    """Return the stable identifier shared by one equipment's device and entities."""
    return f"{entry_id}_{node_id}"


class NodeEntities:
    """Keeps per-equipment devices and entities in step with the configured topology."""
    def __init__(self, runtime: Runtime, entry_id: str) -> None:
        self.runtime = runtime
        self.hass = runtime.hass
        self.entry_id = entry_id
        self.platforms: dict[str, tuple[Callable[..., Any], Callable[..., Any]]] = {}
        self.optional_platforms: dict[str, tuple[str, Callable[..., Any], Callable[..., Any]]] = {}
        self.optional_nodes: dict[str, set[UUID]] = {}
        self.branch_platform: tuple[Callable[..., Any], Callable[..., Any]] | None = None
        self.published_branches: set[UUID] = set()
        self.published: set[UUID] = set()
        # The equipment each platform has entities for.
        self.platform_nodes: dict[str, set[UUID]] = {}
        self.organization_settings: dict[UUID, Any] = {}
        self.pending: Topology | None = None
        self.task: Any = None

    def register(self, domain: str, factory: Callable[..., Any], add: Callable[..., Any]) -> None:
        """Remember how a platform creates and adds entities for one equipment."""
        self.platforms[domain] = (factory, add)

    def register_optional(self, domain: str, role: str, factory: Callable[..., Any], add: Callable[..., Any]) -> None:
        self.optional_platforms[role] = (domain, factory, add)

    def register_branches(self, factory: Callable[..., Any], add: Callable[..., Any]) -> None:
        """Remember how branch sensors are created and added."""
        self.branch_platform = (factory, add)

    @callback
    def request_sync(self) -> None:
        """Schedule a synchronization; requests made while one runs are merged into the next pass."""
        self.pending = self.runtime.topology
        if self.task is None or self.task.done():
            self.task = self.hass.async_create_task(self._run(), "ha_network_center node entity sync")

    async def wait(self) -> None:
        """Wait for the running synchronization to finish."""
        if self.task is not None:
            await self.task

    async def _run(self) -> None:
        while self.pending is not None:
            topology = self.pending
            self.pending = None
            await self._sync(topology)

    async def _sync(self, topology: Topology) -> None:
        registry = dr.async_get(self.hass)
        entities = er.async_get(self.hass)
        wanted = {node_identifier(self.entry_id, node_id) for node_id in topology.nodes}
        prefix = f"{self.entry_id}_"
        obsolete = [
            device for device in dr.async_entries_for_config_entry(registry, self.entry_id)
            if len(device.identifiers) == 1 and any(
                len(identity) == 2 and identity[0] == DOMAIN and identity[1].startswith(prefix) and identity[1] not in wanted
                for identity in device.identifiers
            )
        ]
        removed = 0
        for device in obsolete:
            members = er.async_entries_for_device(entities, device.id, include_disabled_entities=True)
            if any(entity.platform != DOMAIN or entity.config_entry_id != self.entry_id for entity in members):
                _LOGGER.warning("Skipped removal of a topology device with entities owned elsewhere")
                continue
            for entity in members:
                entities.async_remove(entity.entity_id)
            registry.async_remove_device(device.id)
            removed += 1

        devices: dict[UUID | None, str] = {}
        organization_settings: dict[UUID, Any] = {}
        added = topology.nodes.keys() - self.published
        for node_id in topology.order:
            node = topology.nodes[node_id]
            device = registry.async_get_or_create(
                config_entry_id=self.entry_id,
                identifiers={(DOMAIN, node_identifier(self.entry_id, node_id))},
                name=node.name,
                via_device_id=devices.get(node.parent_id),
            )
            previous_area, previous_labels = self.organization_settings.get(node_id, (None, frozenset()))
            area_id = node.area_id if node.area_id and ar.async_get(self.hass).async_get_area(node.area_id) else None
            labels = frozenset(key for key in node.label_ids if lr.async_get(self.hass).async_get_label(key))
            organization_settings[node_id] = (area_id, labels)
            area_changed = area_id != previous_area and (area_id or device.area_id == previous_area)
            labels_changed = labels != previous_labels
            if area_changed and labels_changed:
                registry.async_update_device(device.id, area_id=area_id, labels=(device.labels - previous_labels) | labels)
            elif area_changed:
                registry.async_update_device(device.id, area_id=area_id)
            elif labels_changed:
                registry.async_update_device(device.id, labels=(device.labels - previous_labels) | labels)
            if area_changed or labels_changed:
                _LOGGER.debug("Applied native organization to topology device: area_changed=%s, labels_changed=%s",
                              bool(area_changed), labels_changed)
            devices[node_id] = device.id
        self.organization_settings = organization_settings
        for domain, (factory, add) in self.platforms.items():
            # An equipment that is only observed never opens an incident: it gets no
            # maintenance switch, and loses it when its tracking changes to observation.
            eligible = {node_id for node_id, node in topology.nodes.items()
                      if domain != "switch" or node.importance != "ignored"}
            for node_id in topology.nodes.keys() - eligible:
                unique_id = f"{node_identifier(self.entry_id, node_id)}_maintenance"
                if entity_id := entities.async_get_entity_id("switch", DOMAIN, unique_id):
                    entities.async_remove(entity_id)
            fresh = eligible - (self.platform_nodes.get(domain, set()) & self.published)
            if fresh:
                await add([factory(self.runtime, self.entry_id, topology.nodes[node_id])
                           for node_id in topology.order if node_id in fresh])
            self.platform_nodes[domain] = eligible
        branch_nodes = {node_id for node_id, children in topology.children.items() if children}
        for node_id in topology.nodes.keys() - branch_nodes:
            unique_id = f"{node_identifier(self.entry_id, node_id)}_branch"
            entity_id = entities.async_get_entity_id("sensor", DOMAIN, unique_id)
            if entity_id is not None:
                entities.async_remove(entity_id)
        new_branches = branch_nodes - self.published_branches
        if self.branch_platform is not None and new_branches:
            factory, add = self.branch_platform
            await add([factory(self.runtime, self.entry_id, topology.nodes[node_id])
                       for node_id in topology.order if node_id in new_branches])
        for role, (domain, factory, add) in self.optional_platforms.items():
            desired = {key for key, node in topology.nodes.items() if role in node.inventory_entities}
            previous = self.optional_nodes.get(role, set())
            for key in topology.nodes.keys() - desired:
                unique_id = f"{node_identifier(self.entry_id, key)}_{role}"
                if entity_id := entities.async_get_entity_id(domain, DOMAIN, unique_id):
                    entities.async_remove(entity_id)
            if new := desired - previous:
                await add([factory(self.runtime, self.entry_id, topology.nodes[key]) for key in new])
            self.optional_nodes[role] = desired
        self.published_branches = branch_nodes
        self.published = set(topology.nodes)
        _LOGGER.debug("Synchronized node entities: devices=%d, added=%d, removed=%d, branch_sensors=%d, platforms=%d",
                      len(devices), len(added), removed, len(branch_nodes), len(self.platforms))
