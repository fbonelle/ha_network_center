"""Compact topology and incident summaries for Home Assistant."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import callback
from homeassistant.helpers.entity_platform import async_get_current_platform
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.restore_state import RestoreEntity

from .entity import NodeEntity, RuntimeEntity
from .model.models import Status
from .model.summary import SUMMARY_STATES

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback

    from .model.models import Node
    from .runtime.coordinator import Runtime

# Entities only read the shared runtime snapshot; no update request to serialize.
PARALLEL_UPDATES = 0
# After a start, an equipment's status stays at its last known value, marked as pending
# confirmation, until fresh evidence decides it or this delay passes without any.
PENDING_CONFIRMATION_SECONDS = 600


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    """Create the network sensors and let the node registry add per-equipment sensors."""
    add = async_get_current_platform().async_add_entities
    entry.runtime_data.node_entities.register("sensor", NodeStatus, add)
    for role, factory in (("band", RadioBand), ("access_point", ServingAccessPoint)):
        entry.runtime_data.node_entities.register_optional("sensor", role, factory, add)
    entry.runtime_data.node_entities.register_branches(NodeBranch, add)
    async_add_entities([
        TopologySensor(entry.runtime_data, entry.entry_id, "status"),
        TopologySensor(entry.runtime_data, entry.entry_id, "active_incidents"),
        WanStatus(entry.runtime_data, entry.entry_id),
    ])


class TopologySensor(RuntimeEntity, SensorEntity):
    """Local network status or active incident count."""
    _attr_has_entity_name = True
    # The WAN copy follows every rate change; recording it would add a history row each time.
    _unrecorded_attributes = frozenset({"wan"})

    def __init__(self, runtime: Runtime, entry_id: str, role: str) -> None:
        super().__init__(runtime)
        self.role = role
        self._attr_unique_id = f"{entry_id}_{role}"
        self._attr_translation_key = "lan_status" if role == "status" else "active_incidents"
        self.entity_id = (
            "sensor.ha_network_center" if role == "status" else "sensor.ha_network_center_active_incidents"
        )
        if role == "status":
            self._attr_device_class = SensorDeviceClass.ENUM
            self._attr_options = list(SUMMARY_STATES)

    @property
    def native_value(self) -> Any:
        """Return the value published by the last refresh."""
        if self.role == "active_incidents":
            return len(self.runtime.incidents)
        # Entities are added after the first refresh; before it there is no summary yet.
        return self.runtime.lan_summary.status if self.runtime.lan_summary else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the attributes published by the last refresh."""
        if self.role == "status" and self.runtime.lan_summary:
            attributes = self.runtime.lan_summary.payload()
            if self.runtime.wan and any(reason != "not_configured" for reason in self.runtime.wan["quality"].values()):
                attributes["wan"] = self.runtime.wan
            return attributes
        return None


class WanStatus(RuntimeEntity, SensorEntity):
    """Internet access status with its source quality and line measurements."""
    _attr_has_entity_name = True
    _attr_translation_key = "wan_status"
    _attr_device_class = SensorDeviceClass.ENUM
    entity_id = "sensor.ha_network_center_wan"
    # Rates and latency already have their own sensors and history; keep them out of this one.
    _unrecorded_attributes = frozenset({"metrics"})

    def __init__(self, runtime: Runtime, entry_id: str) -> None:
        super().__init__(runtime)
        # Each entity owns its list of options rather than sharing one class-level list.
        self._attr_options = ["not_configured", "online", "offline", "unknown"]
        self._attr_unique_id = f"{entry_id}_wan"

    @property
    def native_value(self) -> Any:
        """Return the value published by the last refresh."""
        return self.runtime.wan["status"] if self.runtime.wan else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the attributes published by the last refresh."""
        wan = self.runtime.wan
        return {key: wan[key] for key in ("quality", "metrics")} if wan else None


class NodeStatus(NodeEntity, SensorEntity, RestoreEntity):
    """Effective status of one equipment.

    A start no longer passes every equipment through ``unknown``: until fresh evidence
    decides its status, the sensor keeps the status it had before the start, with the
    attribute ``pending_confirmation``. The recorded history then shows no false change
    at each start, and automations see no transition that did not happen.
    """
    _attr_translation_key = "node_status"
    _attr_device_class = SensorDeviceClass.ENUM
    # Power is recorded by its source sensor; copying it here would record every variation twice.
    _unrecorded_attributes = frozenset({"power_watts"})

    def __init__(self, runtime: Runtime, entry_id: str, node: Node) -> None:
        super().__init__(runtime, entry_id, node, "status")
        self._attr_options = [status.value for status in Status]
        self._pending: str | None = None

    async def async_added_to_hass(self) -> None:
        last = await self.async_get_last_state()
        if last is not None and last.state in (self._attr_options or ()) and last.state != Status.UNKNOWN.value:
            self._pending = last.state
            self.async_on_remove(async_call_later(self.hass, PENDING_CONFIRMATION_SECONDS, self._expire))
        await super().async_added_to_hass()

    @callback
    def _expire(self, _now: Any) -> None:
        """No evidence came after the start: the status becomes unknown, as it is."""
        if self._pending is not None:
            self._pending = None
            self._updated()

    def _decided(self) -> str | None:
        """The status computed from evidence, ending the pending period once it is known."""
        state = self.runtime.health.get(self.node_id)
        value = state.effective.value if state is not None else None
        if value is not None and value != Status.UNKNOWN.value:
            self._pending = None
        return value

    @property
    def native_value(self) -> Any:
        """Return the value published by the last refresh, or the last known one while it is pending."""
        value = self._decided()
        return self._pending if self._pending is not None else value

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the attributes published by the last refresh."""
        state = self.runtime.health.get(self.node_id)
        if state is None:
            return None
        self._decided()
        return {
            "own_status": state.own.value,
            "source": state.source.value if state.source else None,
            "confidence": state.confidence,
            "reason": state.reason,
            "maintenance_inherited": state.maintenance_inherited,
            "power_watts": self.runtime.node_power.get(self.node_id),
            "pending_confirmation": self._pending is not None,
        }



class NodeBranch(NodeEntity, SensorEntity):
    """Status of the branch below one equipment that has children."""
    _attr_translation_key = "node_branch"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.ENUM

    def __init__(self, runtime: Runtime, entry_id: str, node: Node) -> None:
        super().__init__(runtime, entry_id, node, "branch")
        self._attr_options = list(SUMMARY_STATES)

    @property
    def available(self) -> bool:
        """Return whether the last refresh produced a value for this entity."""
        return self.node_id in self.runtime.branches

    @property
    def native_value(self) -> Any:
        """Return the value published by the last refresh."""
        branch = self.runtime.branches.get(self.node_id)
        return branch.status if branch else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the attributes published by the last refresh."""
        branch = self.runtime.branches.get(self.node_id)
        return branch.payload() if branch else None


class RadioBand(NodeEntity, SensorEntity):
    """Radio band reported by a fresh source."""
    _attr_translation_key = "band"
    _attr_native_unit_of_measurement = "GHz"

    def __init__(self, runtime: Runtime, entry_id: str, node: Node) -> None:
        super().__init__(runtime, entry_id, node, "band")

    @property
    def native_value(self) -> Any:
        return self.runtime.inventory_values.get(self.node_id, {}).get("band")


class ServingAccessPoint(NodeEntity, SensorEntity):
    """The observed access point; estimates are never presented as measurements."""
    _attr_translation_key = "access_point"

    def __init__(self, runtime: Runtime, entry_id: str, node: Node) -> None:
        super().__init__(runtime, entry_id, node, "access_point")

    @property
    def native_value(self) -> Any:
        return self.runtime.inventory_values.get(self.node_id, {}).get("access_point")
