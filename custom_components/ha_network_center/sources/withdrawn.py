"""The trackers an integration took out while their devices are away, and gives back when they return.

Some integrations tidy up after a while: a phone that made up another MAC address, or one that is
simply away, loses its tracker and its device in Home Assistant, by an automatic cleanup or by a
button. Nothing is lost: the integration still runs, and lists the client again when it comes back.
Home Assistant says so itself, for any integration: it keeps what it deleted with the configuration
entry it belonged to, and forgets that entry only once the integration itself is removed.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, NamedTuple

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from ..connectors import connector

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

# The trackers a record declares or adopts: those of a client its router lists.
TRACKER_FIELDS = ("router_tracker", "inventory_tracker")


class Withdrawal(NamedTuple):
    """A tracker that was taken out: its configuration entry, its integration, and its identifiers in the registry."""

    entry_id: str
    platform: str
    identity: str
    unique_id: str

    def follows(self, macs: Iterable[str]) -> bool:
        """Whether it followed one of these addresses: its unique identifier is all that is left to say so."""
        return _names(self.unique_id, macs)


def _names(unique_id: str, macs: Iterable[str]) -> bool:
    """Whether the unique identifier of a tracker holds one of these MAC addresses.

    It holds that of its client, which is the whole of it for the trackers Home Assistant defines itself.
    """
    written = re.sub("[:.-]", "", unique_id).casefold()
    return any(mac.replace(":", "") in written for mac in macs)


@dataclass(frozen=True, slots=True)
class Withdrawn:
    """What the records still name and their integration took out meanwhile."""

    trackers: Mapping[str, Withdrawal] = field(default_factory=dict)
    # The devices that went with the tracker their record adopted with them.
    devices: Collection[str] = frozenset()


def withdrawn(hass: HomeAssistant, records: Iterable[Mapping[str, Any]], identities: Mapping[str, str]) -> Withdrawn:
    """The trackers of the records, and their devices, that an integration still set up took out.

    ``identities`` gives the registry identifier of each entity the records read, which tells a
    deleted one whatever its name, and whether its last state is still there: Home Assistant
    deletes the entity first. Without that identifier, a name that has a state is an entity that
    exists, registered or not. A tracker that scans the network lists no client of its own: taken
    out, somebody chose so. One whose integration lists the same address under another tracker was
    replaced, not taken out: the record follows its replacement.
    """
    entities, devices = er.async_get(hass), dr.async_get(hass)
    named = [(record, key, name) for record in records for key in TRACKER_FIELDS
             if (name := record.get(key)) and entities.async_get(name) is None
             and (entities.entities.get_entry(known) is None if (known := identities.get(name)) else hass.states.get(name) is None)]
    if not named:
        return Withdrawn()
    kept: dict[str, Withdrawal] = {}
    for gone in entities.deleted_entities.values():
        if gone.entity_id.startswith("device_tracker.") and (entry_id := getattr(gone, "config_entry_id", None)) \
                and hass.config_entries.async_get_entry(entry_id) is not None and not connector(gone.platform).tracker.scan:
            kept[gone.id] = taken = Withdrawal(entry_id, gone.platform, gone.id, gone.unique_id)
            kept.setdefault(gone.entity_id, taken)
    trackers: dict[str, Withdrawal] = {}
    linked = set()
    for record, key, name in named:
        if (found := kept.get(identities.get(name, name))) is None:
            continue
        followed = [mac for mac in record.get("mac_addresses", ()) if found.follows((mac,))]
        if followed and any(entity.domain == "device_tracker" and not entity.disabled_by and _names(str(entity.unique_id), followed)
                            for entity in er.async_entries_for_config_entry(entities, found.entry_id)):
            continue
        trackers[name] = found
        if key == "inventory_tracker" and (device := record.get("device_id")) and devices.async_get(device) is None:
            linked.add(device)
    return Withdrawn(trackers, frozenset(linked))
