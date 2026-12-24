"""Synchronize integration-owned node devices and entity platforms."""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from homeassistant.core import callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr

from ..const import DOMAIN
from ..model.models import node_identifier
from ..storage.journal import record_change

if TYPE_CHECKING:
    from uuid import UUID

    from ..model.topology import Topology
    from .coordinator import Runtime


_LOGGER = logging.getLogger(__name__)


def supervising_branches(topology: Topology) -> set[UUID]:
    """The equipment whose branch sensor has something to say.

    A branch is an equipment that has children; its sensor summarizes the supervised
    equipment of the branch, the equipment itself included. A branch where everything is
    only observed supervises nothing: its sensor would stay unknown for good, so it is not
    published, and comes back when an equipment of the branch is supervised.
    """
    supervised: set[UUID] = set()
    for node_id in reversed(topology.order):
        if topology.nodes[node_id].importance != "ignored" or any(child in supervised for child in topology.children[node_id]):
            supervised.add(node_id)
    return {node_id for node_id, children in topology.children.items() if children and node_id in supervised}


def device_connections(topology: Topology) -> dict[UUID, set[tuple[str, str]]]:
    """The network connections the device of each equipment declares: the MAC addresses of its record.

    They tell Home Assistant that this device and those of the other integrations are the same
    hardware: it then lists them on each other's page. An address several records carry says
    nothing of which one it is, and is declared by none.
    """
    carried = Counter(mac for node in topology.nodes.values() for mac in {*node.mac_addresses})
    return {node_id: {(dr.CONNECTION_NETWORK_MAC, mac) for mac in node.mac_addresses if carried[mac] == 1}
            for node_id, node in topology.nodes.items()}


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

    async def _sync_branches(self, topology: Topology, entities: er.EntityRegistry) -> set[UUID]:
        """Publish a branch sensor where a branch supervises something, and withdraw the others."""
        branch_nodes = supervising_branches(topology)
        for node_id in topology.nodes.keys() - branch_nodes:
            unique_id = f"{node_identifier(self.entry_id, node_id)}_branch"
            entity_id = entities.async_get_entity_id("sensor", DOMAIN, unique_id)
            if entity_id is None:
                continue
            entities.async_remove(entity_id)
            if topology.children[node_id]:
                # Still a branch, but nothing in it is supervised: its sensor had no value to take.
                record_change(self.hass, self.entry_id, "entities_withdrawn", key=str(node_id),
                              name=topology.nodes[node_id].name, sources=[], node=str(node_id), facts={"entities": ["branch"]})
        new_branches = branch_nodes - self.published_branches
        if self.branch_platform is not None and new_branches:
            factory, add = self.branch_platform
            await add([factory(self.runtime, self.entry_id, topology.nodes[node_id])
                       for node_id in topology.order if node_id in new_branches])
        return branch_nodes

    def _declare_addresses(self, registry: dr.DeviceRegistry, topology: Topology) -> int:
        """Give each device the addresses of its record, and return how many devices changed."""
        wanted = device_connections(topology)
        devices = {node_id: device for node_id in wanted if (device := registry.async_get_device_by_identifier(
            (DOMAIN, node_identifier(self.entry_id, node_id)), self.entry_id)) is not None}
        # An address that left a record is given up first: the record that takes it may come before.
        for node_id, device in devices.items():
            if device.connections - wanted[node_id]:
                devices[node_id] = registry.async_update_device(device.id, new_connections=device.connections & wanted[node_id]) or device
        changed = 0
        for node_id, device in devices.items():
            # Home Assistant refuses an address another device of this entry holds.
            free = {connection for connection in wanted[node_id]
                    if (holder := registry.async_get_device_by_connection(connection, self.entry_id)) is None or holder.id == device.id}
            if device.connections != free:
                registry.async_update_device(device.id, new_connections=free)
                changed += 1
        return changed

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
            if device.connections:
                # Home Assistant keeps a trace of a removed device for a while: it holds no address.
                registry.async_update_device(device.id, new_connections=set())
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
        connected = self._declare_addresses(registry, topology)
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
        branch_nodes = await self._sync_branches(topology, entities)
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
        _LOGGER.debug("Synchronized node entities: devices=%d, added=%d, removed=%d, addresses_declared=%d, branch_sensors=%d, platforms=%d",
                      len(devices), len(added), removed, connected, len(branch_nodes), len(self.platforms))
