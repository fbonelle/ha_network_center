"""Reconcile active source bindings with Home Assistant's durable registry identities."""

from __future__ import annotations

import asyncio
import logging
import re
from asyncio import Task
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from time import time
from typing import TYPE_CHECKING, Any, Protocol

from homeassistant.core import Event, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr

from ..agents.settings import AGENTS, with_followed
from ..const import (
    ACCESS_POINTS_LEFT,
    ALERT_TARGETS,
    BACKBONE_IP_ALERT_TARGET,
    DISCOVERY_NOTIFY_TARGETS,
    DOMAIN,
    KNOWN_REFUSED,
    LOST_SOURCES,
    MERGED_NODES,
    REFUSED_PROPOSALS,
    REPORT_REVIEWS,
    SOURCE_FIELDS,
)
from ..model.access_point_names import left_access_points
from ..model.topology import parse_nodes
from ..sources.registry import is_own_device
from ..sources.wan import WAN_FIELDS, WAN_LINE
from ..sources.withdrawn import Withdrawn, withdrawn
from ..storage.journal import record_change
from .discovery import EXCLUDED_DEVICES
from .lost_sources import remembered as remembered_losses
from .network_inventory import adopt_router_tracker
from .own_devices import USER_FIELDS, Given, adopt_user_changes

if TYPE_CHECKING:
    from uuid import UUID

    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.util.event_type import EventType


_LOGGER = logging.getLogger(__name__)
# The recipient a record names for its own absence: an entity too, but not one the record reads.
RECIPIENT_FIELD = "absence_notify_target"
# What a lost source took away with it from its record, and comes back with it.
DEPENDENTS = {"state_entity": ("state_source", "kuma_mode"), "router_tracker": ("tracker_router_id",)}
DEPENDENT_FIELDS = tuple(key for keys in DEPENDENTS.values() for key in keys)
IDENTITIES = "source_registry_ids"
# How long the registry changes that follow a reconciliation are gathered before the next one.
SETTLE_SECONDS = 1


class Configured(Protocol):
    """What a reconciliation reads: a configuration entry, or a configuration about to be written in it."""

    @property
    def entry_id(self) -> str: ...
    @property
    def data(self) -> Mapping[str, Any]: ...
    @property
    def options(self) -> Mapping[str, Any]: ...


@dataclass(frozen=True)
class Restored:
    """The configuration of a backup, before it is written in the entry."""

    entry_id: str
    data: Mapping[str, Any]
    options: Mapping[str, Any]


class Missing:
    """What a backup names and this Home Assistant does not hold."""

    def __init__(self) -> None:
        self.entities: set[str] = set()
        # The rooms and the labels.
        self.places: set[str] = set()
        # The names of the equipment linked to a device that is not here.
        self.devices: set[str] = set()


def follow_fields(record: dict[str, Any], fields: Collection[str], entity: Callable[[str], str | None]) -> None:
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
              and not is_own_device(device)
              and any(kind == dr.CONNECTION_NETWORK_MAC and dr.format_mac(value) in macs for kind, value in device.connections)]
    return owners[0] if macs and len(owners) == 1 else None


def replacement_entity(registry: er.EntityRegistry, lost: Mapping[str, Any], device_id: str | None,
                       taken: Collection[str]) -> er.RegistryEntry | None:
    """The entity that replaces one Home Assistant deleted, when one certainly does.

    ``lost`` is what was known of the deleted entity: its ``entity_id``, its registry ``id``
    and its ``platform``. An integration set up again creates its entities anew. Home
    Assistant gives the same registry identifier back to the entity that has the same unique
    identifier: that one is the same entity, whatever its name. Else the entity of the same
    integration under the same name replaces it, or the single one under that name followed
    by a number (created while the old one still held the name) that no record reads yet;
    several of those are told apart by the device the record is linked to. Without a single
    candidate nothing is guessed. Only the name is known of an entity a restored backup reads
    and this Home Assistant never held: the entity that takes that very name is the one.
    """
    if (key := lost.get("id")) and (restored := registry.entities.get_entry(key)) is not None:
        return restored
    name, platform = lost["entity_id"], lost.get("platform")
    same = registry.async_get(name)
    if not platform:
        return same if not key and same is not None and same.platform != DOMAIN and not same.disabled_by else None
    if same is not None and same.platform == platform and not same.disabled_by:
        return same
    domain, _, object_id = name.partition(".")
    numbered = re.compile(re.escape(object_id) + r"_\d+")
    found = [item for item in registry.entities.values()
             if item.platform == platform and item.domain == domain and not item.disabled_by
             and item.entity_id not in taken and numbered.fullmatch(item.entity_id.partition(".")[2])]
    if len(found) > 1 and device_id:
        found = [item for item in found if item.device_id == device_id]
    return found[0] if len(found) == 1 else None


def _follow_recipients(options: dict[str, Any], recipient: Callable[[str], str]) -> None:
    """Follow the recipients the options name: those of the alerts, of the discovery and of the backbone address alert."""
    def recipients(targets: Any) -> Any:
        if not isinstance(targets, list):
            return targets
        return list(dict.fromkeys(recipient(name) if isinstance(name, str) else name for name in targets))

    if ALERT_TARGETS in options:
        options[ALERT_TARGETS] = recipients(options[ALERT_TARGETS])
    if DISCOVERY_NOTIFY_TARGETS in options:
        options[DISCOVERY_NOTIFY_TARGETS] = recipients(options[DISCOVERY_NOTIFY_TARGETS])
    if isinstance(target := options.get(BACKBONE_IP_ALERT_TARGET), str) and target:
        options[BACKBONE_IP_ALERT_TARGET] = recipient(target)


def _reconciled_options(current: Mapping[str, Any], records: list[dict[str, Any]], entity: Callable[[str], str | None],
                        exists: Callable[[str, str], bool], device_exists: Callable[[str], bool],
                        notes: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Follow renamed WAN entities and recipients, and drop options that point to removed records or devices.

    An alert rule goes with its record: the rule of a removed equipment, and the network
    rule of an equipment that is no longer a router or a gateway, are removed and noted
    for the Journal (``notes``).
    """
    options = dict(current)
    follow_fields(options, WAN_FIELDS.values(), entity)

    def recipient(name: str) -> str:
        # A recipient renamed in Home Assistant is followed like the entity of a record. One that was deleted stays
        # as written: its alerts then say that they did not reach it, which nothing would tell once it was dropped.
        return entity(name) or name

    _follow_recipients(options, recipient)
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
    if isinstance(refused := options.get(KNOWN_REFUSED), dict):
        options[KNOWN_REFUSED] = {key: macs for key, macs in refused.items() if key in node_ids}
    if REFUSED_PROPOSALS in options:
        options[REFUSED_PROPOSALS] = [item for item in options[REFUSED_PROPOSALS]
                                      if isinstance(item, list) and item and item[0] in node_ids]
    if ACCESS_POINTS_LEFT in options:
        options[ACCESS_POINTS_LEFT] = [item for item in left_access_points(options) if item[0] in node_ids]
    if AGENTS in options:
        options[AGENTS] = with_followed(options, lambda node_id: node_id if node_id in node_ids else None)
    # Up to version 2026.12.4.4 what the records lost was kept here: the reconciliation has moved it to the data.
    options.pop(LOST_SOURCES, None)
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
            if isinstance(rule, dict) and isinstance(target := rule.get("target"), str) and target and recipient(target) != target:
                rule = {**rule, "target": recipient(target)}
            kept[scope] = rule
        options["alert_rules"] = kept
    return options


class _Sources:
    """Answer each entity a record names with its current identifier, a certain replacement, or nothing.

    A name nobody holds proves nothing by itself: an entity without a registry entry has no
    state yet while Home Assistant starts. ``restoring`` says that the records come from a
    backup, read once Home Assistant runs: such a name is then one this Home Assistant does
    not hold, and what the record reads there is kept apart until an entity takes that name.
    """

    def __init__(self, hass: HomeAssistant, entry: Configured, restoring: bool = False) -> None:
        self.hass = hass
        self.restoring = restoring
        self.registry = er.async_get(hass)
        self.known: Mapping[str, str] = entry.data.get(IDENTITIES, {})
        # What an integration that still runs took out while its device is away: the record keeps naming it.
        self.withdrawn = withdrawn(hass, entry.data.get("nodes", ()), self.known)
        self.identities: dict[str, str] = {}
        self.changes: dict[str, str | None] = {}
        self.deleted: dict[str, Any] | None = None
        # The entities the records already read: a numbered replacement is never one of them.
        self.taken = {value for source in entry.data.get("nodes", [])
                      for value in (*(source.get(field) for field in SOURCE_FIELDS), *source.get("service_entities", ())) if value}
        # The names answered by the entity that replaced a deleted one, not by a rename.
        self.replaced: set[str] = set()
        # What is known of each deleted entity nothing replaces yet, by its former name.
        self.lost: dict[str, dict[str, Any]] = {}
        # Among them, those a restored backup names and this Home Assistant never held.
        self.unseen: set[str] = set()
        # The records that can still be the router of a tracker.
        self.routers = {source.get("node_id") for source in entry.data.get("nodes", [])
                        if source.get("node_type") in ("gateway", "router")}

    def entity(self, name: str, device_id: str | None = None) -> str | None:
        """The identifier to read from now on; ``device_id`` tells two possible replacements apart."""
        if name in self.changes:
            return self.changes[name]
        current = self.registry.async_get(name)
        previous_id = self.known.get(name)
        if previous_id:
            current = self.registry.entities.get_entry(previous_id)
        replacement: str | None
        if current:
            replacement = current.entity_id
            self.identities[replacement] = current.id
        elif (taken := self.withdrawn.trackers.get(name)) is not None:
            replacement = name
            self.identities[name] = taken.identity
        elif previous_id or self._tombstone(name) is not None or (self.restoring and self.hass.states.get(name) is None):
            # Deleted: the entity that certainly took its place is followed, else the reference goes.
            gone = self._tombstone(name, previous_id)
            lost = {"entity_id": name, **({"id": previous_id} if previous_id else {}),
                    **({"platform": platform} if (platform := getattr(gone, "platform", None)) else {})}
            replacement = self.restore(lost, device_id)
            if replacement is None:
                self.lost[name] = lost
                if lost.keys() == {"entity_id"} and self.restoring:
                    self.unseen.add(name)
        else:
            # A source outside the registry can still supply valid HA states.
            replacement = name
        self.changes[name] = replacement
        return replacement

    def setting(self, name: str) -> str | None:
        """The identifier an option or a recipient holds from now on: one this Home Assistant never held stays as written.

        Nothing keeps it apart to give it back, as the memory of a record does for what it
        reads: only a deletion takes it out.
        """
        return self.entity(name) or (name if name in self.unseen else None)

    def restore(self, lost: Mapping[str, Any], device_id: str | None) -> str | None:
        """Follow the entity that replaces a deleted one, when one certainly does."""
        found = replacement_entity(self.registry, lost, device_id, self.taken)
        if found is None:
            # An entity Home Assistant reads from a file has a state and no registry entry: its name is all there is.
            name: str = lost["entity_id"]
            if lost.get("id") or lost.get("platform") or self.registry.async_get(name) is not None or self.hass.states.get(name) is None:
                return None
            self.replaced.add(name)
            return name
        self.replaced.add(lost["entity_id"])
        self.taken.add(found.entity_id)
        self.identities[found.entity_id] = found.id
        return found.entity_id

    def _tombstone(self, name: str, previous_id: str | None = None) -> Any:
        """What Home Assistant keeps of a deleted entity, when no state under that name contradicts it."""
        if self.deleted is None:
            self.deleted = {}
            for item in self.registry.deleted_entities.values():
                self.deleted.setdefault(item.entity_id, item)
                if key := getattr(item, "id", None):
                    self.deleted[key] = item
        if previous_id:
            return self.deleted.get(previous_id) or self.deleted.get(name)
        return self.deleted.get(name) if self.hass.states.get(name) is None else None

    def follow(self, record: dict[str, Any], memory: dict[str, Any]) -> tuple[list[str], list[str]]:
        """Point the record's entities at their current identifiers.

        ``memory`` is what the record lost earlier and nothing replaced yet: it is tried again
        (an integration set up again recreates its entities later), and receives what the
        record loses now. Returns the source fields answered by a replacement, and those the
        record loses now.
        """
        device_id = record.get("device_id")

        def resolve(name: str) -> str | None:
            return self.entity(name, device_id)

        relinked = self._restore_fields(record, memory, device_id)
        before = {field: record[field] for field in SOURCE_FIELDS if record.get(field)}
        depended = {field: record[field] for field in DEPENDENT_FIELDS if record.get(field)}
        follow_fields(record, SOURCE_FIELDS, resolve)
        follow_fields(record, (RECIPIENT_FIELD,), self.setting)
        relinked += sorted(field for field, old in before.items() if old in self.replaced and field not in relinked)
        lost = sorted(field for field in before if not record.get(field))
        for field in lost:
            # What depended on the entity is remembered with it, to come back with it.
            memory[field] = {**self.lost.get(before[field], {"entity_id": before[field]}),
                             **{key: depended[key] for key in DEPENDENTS.get(field, ()) if key in depended}}
        if "service_entities" in record:
            services = record["service_entities"]
            record["service_entities"] = list(dict.fromkeys(value for old in services if (value := resolve(old))))
            if any(old in self.replaced for old in services) and "service_entities" not in relinked:
                relinked.append("service_entities")
            if gone := [self.lost.get(old, {"entity_id": old}) for old in services if self.changes[old] is None]:
                # A restored backup may name again a service this record had lost before it: once is enough.
                again = {item["entity_id"] for item in gone}
                memory["service_entities"] = [*(item for item in memory.get("service_entities", ()) if item["entity_id"] not in again), *gone]
                lost.append("service_entities")
        return relinked, lost

    def _restore_fields(self, record: dict[str, Any], memory: dict[str, Any], device_id: str | None) -> list[str]:
        """Give back to the record the sources it lost, once the entity that replaces each exists."""
        relinked = []
        for field in [field for field in SOURCE_FIELDS if field in memory]:
            if record.get(field):
                # The administrator named another source since: there is nothing left to give back.
                del memory[field]
            elif field == "router_tracker" and memory[field].get("tracker_router_id") not in self.routers:
                # A tracker says nothing without the router that reports it: it stays to review.
                continue
            elif (found := self.restore(memory[field], device_id)) is not None:
                record[field] = found
                record.update({key: value for key, value in memory.pop(field).items()
                               if key in DEPENDENTS.get(field, ()) and key not in record})
                relinked.append(field)
        services = []
        for lost in memory.get("service_entities", ()):
            if (found := self.restore(lost, device_id)) is None:
                services.append(lost)
            elif found not in record.get("service_entities", ()):
                record["service_entities"] = [*record.get("service_entities", ()), found]
                if "service_entities" not in relinked:
                    relinked.append("service_entities")
        if services:
            memory["service_entities"] = services
        else:
            memory.pop("service_entities", None)
        return relinked


def reconcile(hass: HomeAssistant, entry: Configured, notes: list[dict[str, Any]] | None = None, now: float | None = None,
              given: Mapping[UUID, Given] | None = None, missing: Missing | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Resolve renames by identity and drop confirmed deletions, never based on sensor state.

    A record that loses an entity or its device keeps, apart from itself (``LOST_SOURCES``),
    what it lost: the next reconciliations give it back as soon as the entity or the device
    that replaces it exists, for ``lost_sources.LOST_KEEP_SECONDS``. ``notes`` receives what the Journal
    tells of it: a record linked again to its device, a source entity replaced by the one
    that took its place or lost, an alert rule removed with its record. A client's tracker its
    integration took out while the client is away is no loss (``sources/withdrawn.py``): the
    record keeps it, with its router and its device, and nothing is told.

    A record also takes the name and the room a user chose on the page of its own device.
    ``given`` is what the devices last received from the records, by equipment; nothing is
    known of it at a start.

    ``missing`` is given for a configuration read back from a backup, and receives what it
    names and this Home Assistant does not hold. A record then loses such an entity as it
    loses a deleted one, and gets it back the same way; it keeps its link to a device, which
    is followed by a MAC address or listed to review, and leaves a room or a label nobody has.
    """
    now = time() if now is None else now
    devices = dr.async_get(hass)
    linked = {source.get("device_id") for source in entry.data.get("nodes", [])}
    sources = _Sources(hass, entry, restoring=missing is not None)
    known_objects = entry.data.get("bound_registry_objects", {})
    objects: dict[str, set[str]] = {}
    # Each kind of registry object looked up by its identifier.
    methods: dict[str, Callable[[str], object | None]] = {
        "device": dr.async_get(hass).async_get, "area": ar.async_get(hass).async_get_area,
        "label": lr.async_get(hass).async_get_label}

    def exists(kind: str, key: str) -> bool:
        if methods[kind](key) is not None or (kind == "device" and key in sources.withdrawn.devices):
            objects.setdefault(kind, set()).add(key)
            return True
        if missing is not None and kind != "device":
            missing.places.add(key)
            return False
        return key not in known_objects.get(kind, ())

    records = []
    last_given = {str(node_id): left for node_id, left in (given or {}).items()}
    # What an earlier version keeps in the options is the latest it knew: it wins over what stayed in the data meanwhile.
    remembered = {**remembered_losses(entry.data.get(LOST_SOURCES), now), **remembered_losses(entry.options.get(LOST_SOURCES), now)}
    for source in entry.data.get("nodes", []):
        record = dict(source)
        memory = remembered.get(record.get("node_id", ""), {})
        told = bool(record.get("node_id")) and not record.get("inventory_hidden")
        # The device comes first: it tells apart two entities that could replace a deleted one.
        if (found := _followed_device(devices, record, memory, linked, sources.withdrawn)) is not None:
            record["device_id"] = found
            linked.add(found)
            if notes is not None and told:
                notes.append({"kind": "device_relinked", "key": record["node_id"], "name": record.get("name", ""),
                              "node": record["node_id"], "device": found})
        relinked, lost = sources.follow(record, memory)
        if notes is not None and told:
            notes.extend({"kind": kind, "key": record["node_id"], "name": record.get("name", ""), "node": record["node_id"],
                          "facts": {"fields": fields}}
                         for kind, fields in (("source_relinked", relinked), ("source_lost", lost)) if fields)
        if lost:
            # A new loss is to review again, and is kept from now.
            memory.pop("seen", None)
            memory["at"] = now
        if (key := record.get("device_id")) and not exists("device", key):
            # Known and gone: the link goes, and comes back with the device that replaces it.
            memory.setdefault("at", now)
            memory["device_id"] = record.pop("device_id")
        if (key := record.get("area_id")) and not exists("area", key):
            record.pop("area_id")
        if "label_ids" in record:
            record["label_ids"] = [key for key in record["label_ids"] if exists("label", key)]
        adopt_user_changes(hass, entry.entry_id, record, last_given.get(record.get("node_id", "")))
        if record.get("node_id") and memory.keys() - {"at", "seen"}:
            remembered[record["node_id"]] = memory
        else:
            remembered.pop(record.get("node_id", ""), None)
        if missing is not None and record.get("device_id") and methods["device"](record["device_id"]) is None:
            missing.devices.add(record.get("name", ""))
        records.append(record)
    adopted = sum(adopt_router_tracker(hass, records, record) for record in records)
    if adopted and notes is not None:
        # Nobody is told of a reconciliation that is only previewed.
        _LOGGER.info("Declared adopted router trackers: records=%d", adopted)
    options = _reconciled_options(entry.options, records, sources.setting, exists,
                                  lambda key: methods["device"](key) is not None, notes)
    if missing is not None:
        missing.entities.update(sources.lost)
    data = dict(entry.data)
    if records != entry.data.get("nodes", []):
        data["nodes"] = records
    if objects or "bound_registry_objects" in data:
        data["bound_registry_objects"] = {kind: sorted(keys) for kind, keys in objects.items()}
    if sources.identities or IDENTITIES in data:
        data[IDENTITIES] = sources.identities
    # What a record lost goes with the record.
    node_ids = {record.get("node_id") for record in records}
    kept = {key: memory for key, memory in remembered.items() if key in node_ids}
    if kept or LOST_SOURCES in data:
        data[LOST_SOURCES] = kept
    return data, options


def _followed_device(devices: dr.DeviceRegistry, record: Mapping[str, Any], memory: dict[str, Any],
                     linked: Collection[str | None], taken_out: Withdrawn) -> str | None:
    """The device a record follows when Home Assistant no longer holds the one it was linked to.

    Home Assistant gives its identifier back to a device its integration creates again:
    that one is the same device. Else the record follows the single device that carries one
    of its MAC addresses. A record the administrator linked to another device since forgets
    the one it lost. A device that went with the tracker its integration took out is waited for.
    """
    current = record.get("device_id")
    if current and (devices.async_get(current) is not None or current in taken_out.devices):
        memory.pop("device_id", None)
        return None
    former = current or memory.get("device_id")
    if not former:
        return None
    back = devices.async_get(former) if not current and former not in linked else None
    found = back.id if back is not None and not back.disabled_by else getattr(replacement_device(devices, record, linked), "id", None)
    if found is not None:
        memory.pop("device_id", None)
    return found


def tell(hass: HomeAssistant, entry_id: str, notes: list[dict[str, Any]]) -> None:
    """Write in the Journal what a reconciliation did by itself."""
    for note in notes:
        record_change(hass, entry_id, note["kind"], key=note["key"], name=note["name"], sources=[],
                      node=note.get("node"), device=note.get("device"), facts=note.get("facts"))
    if notes:
        _LOGGER.info("Told registry reconciliation in the Journal: relinked=%d, rules_removed=%d, sources_replaced=%d, "
                     "sources_lost=%d", *(sum(note["kind"] == kind for note in notes) for kind in
                                          ("device_relinked", "alert_rule_removed", "source_relinked", "source_lost")))


class RegistryLifecycle:
    """Subscribe only while loaded; serialize reconciliation with topology imports."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.pending: Task[None] | None = None
        # Something changed since the last reconciliation started.
        self.again = False

    @callback
    def start(self) -> None:
        topics: tuple[EventType[Any], ...] = (er.EVENT_ENTITY_REGISTRY_UPDATED, dr.EVENT_DEVICE_REGISTRY_UPDATED,
                                              ar.EVENT_AREA_REGISTRY_UPDATED, lr.EVENT_LABEL_REGISTRY_UPDATED)
        for topic in topics:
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
        elif event.event_type == dr.EVENT_DEVICE_REGISTRY_UPDATED and data["action"] == "update":
            # Only what a user changed on the page of one of our devices concerns the records.
            if self.entry.runtime_data.node_entities.writing or USER_FIELDS.isdisjoint(data["changes"]) or not self._owned(data["device_id"]):
                return
        elif event.event_type == dr.EVENT_DEVICE_REGISTRY_UPDATED and data["action"] == "create":
            # A device created anew may be the one a record lost: only then is there something to link.
            devices = dr.async_get(self.hass)
            if not self.entry.data.get(LOST_SOURCES) and not any(
                    (key := record.get("device_id")) and devices.async_get(key) is None
                    for record in self.entry.data.get("nodes", [])):
                return
        elif data["action"] != "remove":
            return
        self.schedule()

    def _owned(self, device_id: str) -> bool:
        device = dr.async_get(self.hass).async_get(device_id)
        return device is not None and device.config_entry_id == self.entry.entry_id

    @callback
    def schedule(self) -> None:
        self.again = True
        if self.pending is None or self.pending.done():
            self.pending = self.entry.async_create_background_task(self.hass, self.run(), "Reconcile the registry bindings of the tree")

    async def run(self) -> None:
        """Reconcile at once, then once for everything that changed within the settle time.

        Removing a branch, or an integration, removes its entities one by one, and each is a
        change of the registry: read apart, each would cost a whole reconciliation.
        """
        while self.again:
            self.again = False
            await self.apply()
            await asyncio.sleep(SETTLE_SECONDS)

    async def apply(self) -> None:
        runtime = self.entry.runtime_data
        async with runtime.import_lock:
            notes: list[dict[str, Any]] = []
            data, options = reconcile(self.hass, self.entry, notes, given=runtime.node_entities.given)
            runtime.source_states.withdrawn = withdrawn(self.hass, data.get("nodes", ()), data.get(IDENTITIES, {}))
            previous = self.entry.data.get("nodes", [])
            if data == self.entry.data and options == self.entry.options:
                # A name typed again as it was, or a room the record already follows: the device is put back in step.
                runtime.node_entities.describe(runtime.topology)
                return
            topology = parse_nodes(data["nodes"]) if previous != data.get("nodes", []) else None
            self.hass.config_entries.async_update_entry(self.entry, data=data, options=options)
            if topology is not None:
                runtime.update_topology(topology, runtime.observer_id)
            runtime.apply_wan_options(options)
            tell(self.hass, self.entry.entry_id, notes)
            _LOGGER.info("Reconciled source registry bindings: graph_changed=%s, registered_sources=%d",
                         topology is not None, len(data.get(IDENTITIES, {})))
