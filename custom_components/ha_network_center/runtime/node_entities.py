"""Synchronize integration-owned node devices and entity platforms."""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from homeassistant.core import callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr

from ..const import DOMAIN
from ..inventory.own_devices import Given, chosen_elsewhere, labels_taken_out, node_device, record_address, room_of_link, room_to_give, row_identity, user_name
from ..model.models import node_identifier
from ..storage.journal import record_change

if TYPE_CHECKING:
    from uuid import UUID

    from ..model.models import Node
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


def _forget_entity(entities: er.EntityRegistry, entity: er.RegistryEntry) -> None:
    """Remove an entity of removed equipment, without what a user set on it: Home Assistant would keep it."""
    entities.async_update_entity(entity.entity_id, name=None, area_id=None, labels=set(), aliases=[])
    entities.async_remove(entity.entity_id)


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
        # What the last pass read in each record and left on its device: what differs since was
        # changed on the page of that device.
        self.given: dict[UUID, Given] = {}
        # True while this class writes the device registry: the events it causes are no choice of a user.
        self.writing = False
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

    @callback
    def follow_rows(self) -> Callable[[], None]:
        """Keep the devices in step with the published rows; returns what ends it."""
        self.runtime.listeners.add(self._published)
        return lambda: self.runtime.listeners.discard(self._published)

    @callback
    def _published(self) -> None:
        """The snapshot moved to its next revision: another identity or room is written on the devices."""
        delta = self.runtime.last_delta
        if delta is None or any({"identity", "organization"}.intersection(fields)
                                for part in (delta["node_changes"], delta.get("node_removed", {})) for fields in part.values()):
            self.describe(self.runtime.topology)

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

    @callback
    def describe(self, topology: Topology) -> None:
        """Write on the page of each device what its record says: its maker and model, its room, its labels, its address in the panel.

        A room or a name changed on that page since the last pass is left alone: the record takes
        it first (``adopt_user_changes``), which brings the next pass.
        """
        registry = dr.async_get(self.hass)
        rows = {row["node_id"]: row for row in self.runtime.snapshot.get("nodes", ())}
        described = 0
        self.writing = True
        try:
            for node_id, node in topology.nodes.items():
                if (device := node_device(self.hass, self.entry_id, node_id)) is None:
                    continue
                wanted = self._description(device, node, rows.get(str(node_id), {}))
                if changes := {field: value for field, value in wanted.items() if getattr(device, field) != value}:
                    registry.async_update_device(device.id, **changes)
                    described += 1
        finally:
            self.writing = False
        self.given = {node_id: given for node_id, given in self.given.items() if node_id in topology.nodes}
        if described:
            _LOGGER.debug("Described the devices of the equipment: changed=%d", described)

    def _description(self, device: dr.DeviceEntry, node: Node, row: Mapping[str, Any]) -> dict[str, Any]:
        """The fields the device of one record should have, and what this pass leaves on it."""
        given = self.given.get(node.node_id)
        room = node.area_id if node.area_id and ar.async_get(self.hass).async_get_area(node.area_id) else None
        area_id = room_to_give(room, room_of_link(self.hass, node.device_id), device.area_id, given)
        labels = frozenset(key for key in node.label_ids if lr.async_get(self.hass).async_get_label(key))
        # A room chosen on the page of the device stays to be told apart until the record takes it.
        waiting = given is not None and chosen_elsewhere(room, device.area_id, given)
        self.given[node.node_id] = Given(room, given.area_id if given and waiting else area_id, labels)
        return {**row_identity(row), "configuration_url": record_address(node.node_id), "area_id": area_id,
                "labels": (device.labels - (given.labels if given else frozenset())) | (labels - labels_taken_out(labels, device, given)),
                # One name on both sides: the record took the one given on the page of the device.
                "name_by_user": None if user_name(device) == node.name else device.name_by_user}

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
                _LOGGER.warning("Skipped removal of an equipment device with entities owned elsewhere")
                continue
            for entity in members:
                _forget_entity(entities, entity)
            # Home Assistant keeps a trace of a removed device, to give it back what a user set on it:
            # equipment that is removed comes back as a new one, so nothing of it stays there.
            registry.async_update_device(device.id, new_connections=set(), name_by_user=None, area_id=None, labels=set())
            registry.async_remove_device(device.id)
            removed += 1

        devices: dict[UUID | None, str] = {}
        added = topology.nodes.keys() - self.published
        for node_id in topology.order:
            node = topology.nodes[node_id]
            devices[node_id] = registry.async_get_or_create(
                config_entry_id=self.entry_id,
                identifiers={(DOMAIN, node_identifier(self.entry_id, node_id))},
                name=node.name,
                via_device_id=devices.get(node.parent_id),
            ).id
        self.describe(topology)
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
