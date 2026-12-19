"""Reconcile active source bindings with Home Assistant's durable registry identities."""

from __future__ import annotations

import logging
from asyncio import Task
from collections.abc import Callable, Collection, Mapping
from typing import TYPE_CHECKING, Any

from homeassistant.core import Event, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr

from .const import DOMAIN, MERGED_NODES, REFUSED_PROPOSALS, REPORT_REVIEWS
from .discovery import EXCLUDED_DEVICES
from .event import record_change
from .network_inventory import adopt_router_tracker
from .wan import WAN_FIELDS, WAN_LINE

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


_LOGGER = logging.getLogger(__name__)
ENTITY_FIELDS = ("absence_notify_target", "state_entity", "power_sensor", "power_switch", "traffic_sensor",
                 "router_tracker", "inventory_tracker", "ssid_entity", "bssid_entity")
IDENTITIES = "source_registry_ids"


def _follow_fields(record: dict[str, Any], fields: Collection[str], entity: Callable[[str], str | None]) -> None:
    """Point each entity field at the entity's current ID, or drop it with what depended on it."""
    for field in fields:
        if old := record.get(field):
            if new := entity(old):
                record[field] = new
            else:
                record.pop(field)
                if field == "router_tracker":
                    record.pop("tracker_router_id", None)
                if field == "state_entity":
                    record.pop("state_source", None)
                    record.pop("kuma_mode", None)


def replacement_device(registry: dr.DeviceRegistry, record: Mapping[str, Any], linked: Collection[str | None]) -> dr.DeviceEntry | None:
    """The device that replaces one Home Assistant no longer holds: the only one with a MAC address of the record.

    A device removed and created anew gets another identifier. It is the same equipment when
    it alone carries one of the record's MAC addresses and no record is linked to it; with
    none or several candidates nothing is guessed.
    """
    macs = set(record.get("mac_addresses", ()))
    owners = [device for device in registry.devices
              if device.id not in linked and not device.disabled_by
              and not any(domain == DOMAIN for domain, _ in device.identifiers)
              and any(kind == dr.CONNECTION_NETWORK_MAC and dr.format_mac(value) in macs for kind, value in device.connections)]
    return owners[0] if macs and len(owners) == 1 else None


def _reconciled_options(current: Mapping[str, Any], records: list[dict[str, Any]], entity: Callable[[str], str | None],
                        exists: Callable[[str, str], bool], device_exists: Callable[[str], bool],
                        notes: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Follow renamed WAN entities and drop options that point to removed records or devices.

    An alert rule goes with its record: the rule of a removed equipment, and the network
    rule of an equipment that is no longer a router or a gateway, are removed and noted
    for the Journal (``notes``).
    """
    options = dict(current)
    _follow_fields(options, WAN_FIELDS.values(), entity)
    if WAN_LINE in options:
        # Follow renamed line entities and drop deleted ones, keeping the chosen order.
        options[WAN_LINE] = list(dict.fromkeys(value for old in options[WAN_LINE] if (value := entity(old))))
    if EXCLUDED_DEVICES in options:
        options[EXCLUDED_DEVICES] = [key for key in options[EXCLUDED_DEVICES] if exists("device", key)]
    node_ids = {key for record in records if (key := record.get("node_id"))}
    if MERGED_NODES in options:
        options[MERGED_NODES] = {key: owner for key, owner in options[MERGED_NODES].items()
                                 if key not in node_ids and owner in node_ids}
    if REPORT_REVIEWS in options:
        options[REPORT_REVIEWS] = {key: review for key, review in options[REPORT_REVIEWS].items()
                                   if review["owner"] in node_ids and device_exists(key)}
    if REFUSED_PROPOSALS in options:
        options[REFUSED_PROPOSALS] = [item for item in options[REFUSED_PROPOSALS]
                                      if isinstance(item, list) and item and item[0] in node_ids]
    if isinstance(rules := options.get("alert_rules"), dict):
        names = {record["node_id"]: record.get("name", "") for record in records if record.get("node_id")}
        routers = {record["node_id"] for record in records if record.get("node_type") in ("gateway", "router")}
        kept = {}
        for scope, rule in rules.items():
            kind, _, key = scope.partition(":")
            if (kind == "device" and key not in node_ids) or (kind == "network" and key not in routers):
                if notes is not None:
                    notes.append({"kind": "alert_rule_removed", "key": key, "name": names.get(key, ""),
                                  "node": key if key in node_ids else None, "facts": {"scope": kind}})
                continue
            kept[scope] = rule
        options["alert_rules"] = kept
    return options


def reconcile(hass: HomeAssistant, entry: ConfigEntry,
              notes: list[dict[str, Any]] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Resolve renames by identity and drop confirmed deletions, never based on sensor state.

    ``notes`` receives what the Journal tells of it: a record linked again to its device,
    an alert rule removed with its record.
    """
    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    linked = {source.get("device_id") for source in entry.data.get("nodes", [])}
    known = entry.data.get(IDENTITIES, {})
    identities: dict[str, str] = {}
    changes: dict[str, str | None] = {}
    deleted = None

    def entity(name: str) -> str | None:
        nonlocal deleted
        if name in changes:
            return changes[name]
        current = registry.async_get(name)
        previous_id = known.get(name)
        if previous_id:
            current = registry.entities.get_entry(previous_id)
        if current:
            replacement = current.entity_id
            identities[replacement] = current.id
        elif previous_id:
            replacement = None
        else:
            if deleted is None:
                deleted = {item.entity_id for item in registry.deleted_entities.values()}
            # A source outside the registry can still supply valid HA states.
            replacement = None if name in deleted and hass.states.get(name) is None else name
        changes[name] = replacement
        return replacement

    known_objects = entry.data.get("bound_registry_objects", {})
    objects: dict[str, set[str]] = {}
    # Each kind of registry object looked up by its identifier.
    methods: dict[str, Callable[[str], object | None]] = {
        "device": dr.async_get(hass).async_get, "area": ar.async_get(hass).async_get_area,
        "label": lr.async_get(hass).async_get_label}

    def exists(kind: str, key: str) -> bool:
        if methods[kind](key) is not None:
            objects.setdefault(kind, set()).add(key)
            return True
        return key not in known_objects.get(kind, ())

    records = []
    for source in entry.data.get("nodes", []):
        record = dict(source)
        _follow_fields(record, ENTITY_FIELDS, entity)
        if "service_entities" in record:
            record["service_entities"] = list(dict.fromkeys(value for old in record["service_entities"]
                                                            if (value := entity(old))))
        if (key := record.get("device_id")) and devices.async_get(key) is None and (
                found := replacement_device(devices, record, linked)) is not None:
            # Removed and created anew: the record follows its device instead of losing it.
            record["device_id"] = found.id
            linked.add(found.id)
            if notes is not None:
                notes.append({"kind": "device_relinked", "key": record["node_id"], "name": record.get("name", ""),
                              "node": record["node_id"], "device": found.id})
        for field, kind in (("device_id", "device"), ("area_id", "area")):
            if (key := record.get(field)) and not exists(kind, key):
                record.pop(field)
        if "label_ids" in record:
            record["label_ids"] = [key for key in record["label_ids"] if exists("label", key)]
        records.append(record)
    adopted = sum(adopt_router_tracker(hass, records, record) for record in records)
    if adopted:
        _LOGGER.info("Declared adopted router trackers: records=%d", adopted)
    options = _reconciled_options(entry.options, records, entity, exists, lambda key: methods["device"](key) is not None, notes)
    data = dict(entry.data)
    if records != entry.data.get("nodes", []):
        data["nodes"] = records
    if objects or "bound_registry_objects" in data:
        data["bound_registry_objects"] = {kind: sorted(keys) for kind, keys in objects.items()}
    if identities or IDENTITIES in data:
        data[IDENTITIES] = identities
    return data, options


class RegistryLifecycle:
    """Subscribe only while loaded; serialize reconciliation with topology imports."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.pending: Task[None] | None = None

    @callback
    def start(self) -> None:
        for topic in (er.EVENT_ENTITY_REGISTRY_UPDATED, dr.EVENT_DEVICE_REGISTRY_UPDATED,
                      ar.EVENT_AREA_REGISTRY_UPDATED, lr.EVENT_LABEL_REGISTRY_UPDATED):
            self.entry.async_on_unload(self.hass.bus.async_listen(topic, self.changed))
        self.entry.async_on_unload(self.stop)

    @callback
    def stop(self) -> None:
        if self.pending:
            self.pending.cancel()

    @callback
    def changed(self, event: Event[Any]) -> None:
        data = event.data
        if event.event_type == er.EVENT_ENTITY_REGISTRY_UPDATED:
            if data["action"] == "update" and "old_entity_id" not in data:
                return
        elif event.event_type == dr.EVENT_DEVICE_REGISTRY_UPDATED and data["action"] == "create":
            # A device created anew may be the one a record lost: only then is there something to link.
            devices = dr.async_get(self.hass)
            if not any((key := record.get("device_id")) and devices.async_get(key) is None
                       for record in self.entry.data.get("nodes", [])):
                return
        elif data["action"] != "remove":
            return
        self.schedule()

    @callback
    def schedule(self) -> None:
        if self.pending is None or self.pending.done():
            self.pending = self.entry.async_create_background_task(self.hass, self.apply(), "Reconcile topology registry bindings")

    async def apply(self) -> None:
        from .coordinator import parse_nodes

        runtime = self.entry.runtime_data
        async with runtime.import_lock:
            notes: list[dict[str, Any]] = []
            data, options = reconcile(self.hass, self.entry, notes)
            previous = self.entry.data.get("nodes", [])
            if data == self.entry.data and options == self.entry.options:
                return
            topology = parse_nodes(data["nodes"]) if previous != data.get("nodes", []) else None
            self.hass.config_entries.async_update_entry(self.entry, data=data, options=options)
            if topology is not None:
                runtime.update_topology(topology, runtime.observer_id)
            runtime.apply_wan_options(options)
            for note in notes:
                record_change(self.hass, self.entry.entry_id, note["kind"], key=note["key"], name=note["name"], sources=[],
                              node=note.get("node"), device=note.get("device"), facts=note.get("facts"))
            _LOGGER.info("Reconciled source registry bindings: graph_changed=%s, registered_sources=%d, relinked=%d, "
                         "rules_removed=%d", topology is not None, len(data.get(IDENTITIES, {})),
                         sum(note["kind"] == "device_relinked" for note in notes),
                         sum(note["kind"] == "alert_rule_removed" for note in notes))
