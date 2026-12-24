"""Per-equipment devices and entities: merged requests, removals and platform additions."""

from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from custom_components.ha_network_center.runtime import node_entities
from custom_components.ha_network_center.model.models import Node
from custom_components.ha_network_center.runtime.node_entities import NodeEntities
from custom_components.ha_network_center.model.models import node_identifier
from custom_components.ha_network_center.model.topology import Topology

ENTRY = "synthetic-entry"
ROUTER = UUID(int=1)
PHONE = UUID(int=2)


class SyncQueueTests(unittest.IsolatedAsyncioTestCase):
    async def test_requests_during_a_pass_merge_into_one_more_pass(self):
        runtime = SimpleNamespace(hass=MagicMock(), topology=Topology([]))
        runtime.hass.async_create_task.side_effect = lambda coroutine, _name: asyncio.ensure_future(coroutine)
        target = NodeEntities(runtime, ENTRY)
        passes: list[Topology] = []
        release = asyncio.Event()

        async def sync(topology: Topology) -> None:
            passes.append(topology)
            await release.wait()

        target._sync = sync  # type: ignore[method-assign]
        target.request_sync()
        await asyncio.sleep(0)
        newer = Topology([Node(ROUTER, "Router")])
        runtime.topology = newer
        target.request_sync()
        target.request_sync()
        release.set()
        await target.wait()
        self.assertEqual(passes, [passes[0], newer])


class SyncTests(unittest.IsolatedAsyncioTestCase):
    def registries(self, devices=(), members=None):
        device_registry = MagicMock()
        device_registry.async_get_or_create.side_effect = lambda **kwargs: SimpleNamespace(
            id="device-" + next(iter(kwargs["identifiers"]))[1], area_id=None, labels=set())
        entity_registry = MagicMock()
        entity_registry.async_get_entity_id.return_value = None
        patches = [
            patch.object(node_entities.dr, "async_get", return_value=device_registry),
            patch.object(node_entities.er, "async_get", return_value=entity_registry),
            patch.object(node_entities.dr, "async_entries_for_config_entry", return_value=list(devices)),
            patch.object(node_entities.er, "async_entries_for_device", side_effect=lambda _r, device_id, **_k: (members or {}).get(device_id, [])),
            patch.object(node_entities.ar, "async_get"),
            patch.object(node_entities.lr, "async_get"),
        ]
        for item in patches:
            item.start()
        self.addCleanup(patch.stopall)
        return device_registry, entity_registry

    async def test_new_equipment_gets_a_device_and_its_platform_entities(self):
        device_registry, _ = self.registries()
        runtime = SimpleNamespace(hass=MagicMock())
        target = NodeEntities(runtime, ENTRY)
        add = AsyncMock()
        target.register("sensor", lambda _runtime, _entry, node: ("status", node.node_id), add)
        topology = Topology([Node(ROUTER, "Router", node_type="router", is_root=True),
                             Node(PHONE, "Phone", parent_id=ROUTER, link="wifi")])
        await target._sync(topology)
        self.assertEqual(device_registry.async_get_or_create.call_count, 2)
        add.assert_awaited_once_with([("status", ROUTER), ("status", PHONE)])
        self.assertEqual(target.published, {ROUTER, PHONE})
        # A second pass with the same topology adds nothing.
        await target._sync(topology)
        add.assert_awaited_once()

    async def test_observed_equipment_has_no_maintenance_switch(self):
        _, entity_registry = self.registries()
        entity_registry.async_get_entity_id.side_effect = (
            lambda domain, _platform, unique_id: "switch.phone_maintenance" if unique_id.endswith("_maintenance") else None)
        target = NodeEntities(SimpleNamespace(hass=MagicMock()), ENTRY)
        add = AsyncMock()
        target.register("switch", lambda _runtime, _entry, node: ("maintenance", node.node_id), add)
        router = Node(ROUTER, "Router", node_type="router", is_root=True)
        await target._sync(Topology([router, Node(PHONE, "Phone", parent_id=ROUTER, link="wifi", importance="ignored")]))
        add.assert_awaited_once_with([("maintenance", ROUTER)])
        entity_registry.async_remove.assert_called_once_with("switch.phone_maintenance")
        # Supervised again, the equipment gets its switch back.
        await target._sync(Topology([router, Node(PHONE, "Phone", parent_id=ROUTER, link="wifi")]))
        self.assertEqual(add.await_args.args[0], [("maintenance", PHONE)])

    async def test_a_branch_that_supervises_nothing_has_no_branch_sensor(self):
        """The sensor would stay unknown for good: it goes, with one Journal line, and comes back with supervision."""
        _, entity_registry = self.registries()
        registered: set[str] = set()
        entity_registry.async_get_entity_id.side_effect = (
            lambda _domain, _platform, unique_id: "sensor.branch" if unique_id in registered else None)
        entity_registry.async_remove.side_effect = lambda _entity_id: registered.clear()
        target = NodeEntities(SimpleNamespace(hass=MagicMock()), ENTRY)
        add = AsyncMock(side_effect=lambda _entities: registered.add(f"{node_identifier(ENTRY, ROUTER)}_branch"))
        target.register_branches(lambda _runtime, _entry, node: ("branch", node.node_id), add)
        tablet = UUID(int=3)

        def tree(router="normal", phone="normal", tablet_importance="normal"):
            return Topology([Node(ROUTER, "Router", node_type="router", is_root=True, importance=router),
                             Node(PHONE, "Phone", parent_id=ROUTER, link="wifi", importance=phone),
                             Node(tablet, "Tablet", parent_id=PHONE, importance=tablet_importance)])

        with patch.object(node_entities, "record_change") as told:
            await target._sync(tree())
            add.assert_awaited_once_with([("branch", ROUTER), ("branch", PHONE)])
            # An observed branch still carries a supervised equipment, however deep: its sensor stays.
            await target._sync(tree(router="ignored", phone="ignored"))
            entity_registry.async_remove.assert_not_called()
            told.assert_not_called()
            # Everything in the branch is only observed: nothing to summarize.
            await target._sync(tree(router="ignored", phone="ignored", tablet_importance="ignored"))
            entity_registry.async_remove.assert_called_once_with("sensor.branch")
            told.assert_called_once_with(target.hass, ENTRY, "entities_withdrawn", key=str(ROUTER), name="Router", sources=[],
                                         node=str(ROUTER), facts={"entities": ["branch"]})
            self.assertEqual(target.published_branches, set())
            # A second pass has nothing left to withdraw, and writes nothing.
            await target._sync(tree(router="ignored", phone="ignored", tablet_importance="ignored"))
            told.assert_called_once()
            # Supervision comes back: so does the sensor.
            await target._sync(tree(router="ignored", phone="ignored"))
            self.assertEqual(add.await_args.args[0], [("branch", ROUTER), ("branch", PHONE)])
            # An equipment that is no longer a branch loses its sensor without a line: there is no branch left.
            told.reset_mock()
            await target._sync(Topology([Node(ROUTER, "Router", node_type="router", is_root=True)]))
            told.assert_not_called()

    async def test_a_device_of_removed_equipment_is_removed_with_its_entities(self):
        stale = SimpleNamespace(id="stale", identifiers={(node_entities.DOMAIN, node_identifier(ENTRY, PHONE))})
        entity = SimpleNamespace(platform=node_entities.DOMAIN, config_entry_id=ENTRY, entity_id="sensor.synthetic_phone")
        device_registry, entity_registry = self.registries([stale], {"stale": [entity]})
        target = NodeEntities(SimpleNamespace(hass=MagicMock()), ENTRY)
        await target._sync(Topology([Node(ROUTER, "Router", is_root=True)]))
        entity_registry.async_remove.assert_any_call("sensor.synthetic_phone")
        device_registry.async_remove_device.assert_called_once_with("stale")

    async def test_a_device_shared_with_another_integration_is_kept(self):
        stale = SimpleNamespace(id="shared", identifiers={(node_entities.DOMAIN, node_identifier(ENTRY, PHONE))})
        foreign = SimpleNamespace(platform="synthetic_other", config_entry_id="other", entity_id="sensor.synthetic_other")
        device_registry, _ = self.registries([stale], {"shared": [foreign]})
        target = NodeEntities(SimpleNamespace(hass=MagicMock()), ENTRY)
        with self.assertLogs(node_entities._LOGGER, "WARNING") as logs:
            await target._sync(Topology([]))
        device_registry.async_remove_device.assert_not_called()
        self.assertNotIn("synthetic_other", "".join(logs.output))


if __name__ == "__main__":
    unittest.main()
