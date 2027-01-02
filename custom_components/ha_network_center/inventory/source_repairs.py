"""Report missing and ambiguous registry associations through Repairs."""

from __future__ import annotations

import logging
import re
from collections import Counter, defaultdict
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir

from ..const import DOMAIN
from ..sources.registry import device_macs
from ..sources.wan import wan_entities
from .discovery import source_candidates

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from ..model.models import Node
    from ..model.topology import Topology
    from ..sources.withdrawn import Withdrawn


_LOGGER = logging.getLogger(__name__)
SOURCE_GRACE_SECONDS = 30
ASSOCIATION_CHECK_SECONDS = 30
REPAIR_TARGET = "ha_network_center_repair_target"
# The language of the reader who opened the flow from the panel, kept in the context of the flow.
READER_LANGUAGE = "ha_network_center_reader_language"
_SAFE_REFERENCE = re.compile(r"[A-Za-z0-9_.-]{1,128}")


def source_issue_id(entry_id: str) -> str:
    return f"missing_sources_{entry_id}"


class SourceRepairs:
    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self.hass = hass
        self.disabled_sources: set[str] = set()
        self.entry_id = entry_id
        self.issue_id = source_issue_id(entry_id)
        self.association_issue_id = f"source_association_conflicts_{entry_id}"
        self.missing_since: dict[tuple[str, str], float] = {}
        self.reported: frozenset[tuple[str, str]] = frozenset()
        self.association_topology: Topology | None = None
        self.associations_checked_at: float | None = None
        self.reported_associations: tuple[frozenset[str], ...] | None = None

    def refresh(self, topology: Topology, wan_settings: Mapping[str, Any], now: float, taken_out: Withdrawn) -> None:
        """Distinguish missing references from registered sources that are unavailable.

        A tracker its integration took out while the client is away, and the device that went
        with it, are no missing source (``taken_out``).
        """
        entities = er.async_get(self.hass)
        devices = dr.async_get(self.hass)
        if (self.association_topology is not topology or self.associations_checked_at is None
                or now - self.associations_checked_at >= ASSOCIATION_CHECK_SECONDS):
            self._check_associations(topology, devices)
            self.association_topology = topology
            self.associations_checked_at = now
        references = {
            entity_id for node in topology.nodes.values()
            for entity_id in (node.state_entity, node.power_sensor, node.power_switch, node.traffic_sensor, node.router_tracker, node.ssid_entity, node.bssid_entity, *node.service_entities)
            if entity_id
        }
        references.update(wan_entities(wan_settings))
        missing = {
            ("entity", entity_id) for entity_id in references
            if self.hass.states.get(entity_id) is None and entities.async_get(entity_id) is None and entity_id not in taken_out.trackers
        }
        missing.update(("device", node.device_id) for node in topology.nodes.values()
                       if node.device_id and devices.async_get(node.device_id) is None and node.device_id not in taken_out.devices)
        self.missing_since = {item: self.missing_since.get(item, now) for item in missing}
        matured = frozenset(item for item, since in self.missing_since.items()
                            if now - since >= SOURCE_GRACE_SECONDS)
        if matured == self.reported:
            return
        if not matured:
            ir.async_delete_issue(self.hass, DOMAIN, self.issue_id)
            self.reported = frozenset()
            _LOGGER.info("Missing supervision sources repair resolved")
            return

        preview = ", ".join(
            f"`{reference}`" for _, reference in sorted(matured)[:10]
            if _SAFE_REFERENCE.fullmatch(reference)
        )
        ir.async_create_issue(
            self.hass, DOMAIN, self.issue_id, severity=ir.IssueSeverity.WARNING,
            config_entry_id=self.entry_id, data={"entry_id": self.entry_id},
            is_fixable=True, translation_key="missing_sources",
            translation_placeholders={"count": str(len(matured)), "references": preview},
        )
        self.reported = matured
        _LOGGER.warning("Missing supervision sources repair updated: references=%d", len(matured))

    def _check_associations(self, topology: Topology, devices: Any) -> None:
        nodes = topology.nodes.values()
        device_counts = Counter(node.device_id for node in nodes if node.device_id)
        mac_devices = defaultdict(set)
        for device_id in device_counts:
            if (device := devices.async_get(device_id)) is not None:
                for mac in device_macs(device, self.hass):
                    mac_devices[mac].add(device_id)
        duplicate_devices = {device_id for device_id, count in device_counts.items() if count > 1}
        duplicate_devices.update(device_id for ids in mac_devices.values() if len(ids) > 1 for device_id in ids)

        connectivity_counts = Counter(node.state_entity for node in nodes if node.state_entity)
        shared_sources = {entity_id for entity_id, count in connectivity_counts.items() if count > 1}
        unset_devices = {node.device_id for node in nodes if node.device_id and not node.state_entity}
        ambiguous_devices = set()
        for device_id in unset_devices:
            device = devices.async_get(device_id)
            if device is not None and not device.disabled_by:
                if len(source_candidates(self.hass, device_id, self.disabled_sources)["state_entity"]) > 1:
                    ambiguous_devices.add(device_id)
        groups = tuple(map(frozenset, (duplicate_devices, shared_sources, ambiguous_devices)))
        if groups == self.reported_associations:
            return
        self.reported_associations = groups
        if not any(groups):
            if ir.async_get(self.hass).async_get_issue(DOMAIN, self.association_issue_id) is not None:
                ir.async_delete_issue(self.hass, DOMAIN, self.association_issue_id)
                _LOGGER.info("Source association conflicts repair resolved")
            return

        references = sorted(ref for ref in duplicate_devices | shared_sources | ambiguous_devices
                            if _SAFE_REFERENCE.fullmatch(ref))
        preview = ", ".join(f"`{ref}`" for ref in references[:10])
        ir.async_create_issue(
            self.hass, DOMAIN, self.association_issue_id, severity=ir.IssueSeverity.WARNING,
            config_entry_id=self.entry_id, data={"entry_id": self.entry_id},
            is_fixable=True, translation_key="source_association_conflicts",
            translation_placeholders={
                "duplicate_devices": str(len(duplicate_devices)),
                "shared_sources": str(len(shared_sources)),
                "ambiguous_devices": str(len(ambiguous_devices)),
                "references": preview,
            },
        )
        _LOGGER.warning("Source association conflicts: duplicate_devices=%d, shared_sources=%d, ambiguous_devices=%d",
                        len(duplicate_devices), len(shared_sources), len(ambiguous_devices))

    def targets(self, issue_id: str, topology: Topology, wan_settings: Mapping[str, Any]) -> tuple[list[Node], bool]:
        """Return the affected nodes and whether WAN settings are affected."""
        nodes = topology.nodes.values()
        if issue_id == self.issue_id:
            missing = self.reported
            return [
                node for node in nodes if ("device", node.device_id) in missing or any(
                    ("entity", entity_id) in missing for entity_id in
                    (node.state_entity, node.power_sensor, node.power_switch, node.traffic_sensor, node.router_tracker, node.ssid_entity, node.bssid_entity, *node.service_entities)
                )
            ], any(("entity", entity_id) in missing for entity_id in wan_entities(wan_settings))
        if issue_id == self.association_issue_id and self.reported_associations:
            duplicate, shared, ambiguous = self.reported_associations
            return [
                node for node in nodes if node.device_id in duplicate or node.state_entity in shared
                or (node.device_id in ambiguous and not node.state_entity)
            ], False
        return [], False

    def clear(self) -> None:
        issues = ir.async_get(self.hass)
        for issue_id in (self.issue_id, self.association_issue_id):
            if issues.async_get_issue(DOMAIN, issue_id) is not None:
                ir.async_delete_issue(self.hass, DOMAIN, issue_id)
        self.reported = frozenset()
        self.reported_associations = None
        self.associations_checked_at = None
