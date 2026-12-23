"""What a removal of equipment would change, read from the configuration and the inventory as they stand.

One removal serves every place that offers it: the record of an equipment, the selection of the
equipment table, a new or an ignored device of the inventory, the ignored records nobody sees
any more, the native options. It takes configured records and devices the inventory found, and
says what depends on them. Everything Network Center knows and manages of the devices goes; nothing
is removed from Home Assistant, a router or what others keep on the MQTT broker.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Any
from uuid import UUID

from homeassistant.components import persistent_notification
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import LOST_SOURCES, MERGED_NODES, REPORT_REVIEWS, VIRTUAL_NEIGHBORS
from .discovery import EXCLUDED_DEVICES
from .equipment_edits import branch_of, parent_choices, without_records
from .listener_forget import forget_clients
from .listeners import LISTENER_RADIOS, chosen_radios
from .network_inventory import arp_neighbors, presentation, preview, source_devices
from .network_sources import bssid
from .provider_settings import DISABLED_SOURCES
from .radios import radios_of
from .removed_devices import identifiers, seen_by, trace
from .transfer import IDENTITY_PROFILES, configuration, fingerprint

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

# What a source of presence says that is none of the inventory's: the equipment's own supervision.
SUPERVISION = "supervision"


async def read_neighbors(hass: HomeAssistant, entry: ConfigEntry) -> Sequence[Any] | None:
    if "arp" in entry.options.get(DISABLED_SOURCES, ()):
        return ()
    return await hass.async_add_executor_job(partial(
        arp_neighbors, include_virtual=entry.options.get(VIRTUAL_NEIGHBORS, False)))


@dataclass
class Erased:
    """The removed devices as the stores know them: the MAC addresses of each, every key of theirs,
    the traces to keep, the addresses of the devices without a record."""

    devices: list[Sequence[str]]
    keys: set[str]
    traces: list[dict[str, Any]]
    ips: set[str]

    @property
    def macs(self) -> set[str]:
        return {mac for macs in self.devices for mac in macs}


class Removal:
    """What a request would remove, read from the configuration and the inventory as they stand."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, node_ids: Collection[str], keys: Collection[str],
                 neighbors: Sequence[Any] | None) -> None:
        self.hass = hass
        self.entry = entry
        current = configuration(entry.data)
        self.records: dict[str, dict[str, Any]] = {node["node_id"]: node for node in current["nodes"]}
        self.observer: str | None = current.get("observer_node_id")
        self.node_ids = list(node_ids)
        self.keys = list(keys)
        rows = presentation(preview(hass, entry, neighbors), include_optional=True)["rows"]
        self.rows: dict[str, dict[str, Any]] = {row["key"]: row for row in rows}
        # An entry that is not loaded (a removal from the native options) publishes no row.
        runtime = getattr(entry, "runtime_data", None)
        self.nodes = {node["node_id"]: node for node in (runtime.snapshot.get("nodes", []) if runtime else [])}
        self.branch = branch_of(self.records.values(), self.node_ids)
        self.wireless = {node for node, record in self.records.items() if self._on_wifi(node, record)}
        # The records on the network of each router: declared on it, or reported by its tracker.
        self.networks: Counter[str] = Counter()
        for node, record in self.records.items():
            self.networks.update({router for field in ("assigned_router_id", "tracker_router_id")
                                  if (router := record.get(field)) and router != node})

    def known(self) -> bool:
        """Whether every record and every discovered device asked for still exists."""
        return all(node in self.records for node in self.node_ids) and all(
            key in self.rows and not self.rows[key]["node"] for key in self.keys)

    def token(self) -> str:
        """What the window was drawn from: another tree, another branch or other names refuse the removal."""
        shown = [*self.node_ids, *(node for node, _ in self.branch)]
        return fingerprint([[node, self.records[node]["name"], self.records[node].get("parent_id")] for node in shown],
                           [sorted(self.keys), self.observer, self.parents()], "removal")

    def parents(self) -> list[str]:
        return parent_choices(self.records.values(), self.node_ids) if self.branch else []

    def parent(self) -> str | None:
        """The record above the removed ones, when it is one and the same."""
        above = {self.records[node].get("parent_id") for node, depth in self.branch if depth == 1}
        up = {self.records[node].get("parent_id") for node in above if node}
        candidate = next(iter(up)) if len(up) == 1 else None
        return candidate if candidate in self.parents() else None

    def seen(self, key: str) -> list[str]:
        """What sees a record or a discovered device now; empty when nothing does."""
        found = seen_by(self.rows[key]) if key in self.rows else []
        if self.nodes.get(key, {}).get("own_status") == "online" and not found:
            found = [SUPERVISION]
        return found

    def returns(self, key: str) -> bool:
        """Whether a device comes back at once: something sees it now, and a source names it without its record."""
        row = self.rows.get(key, {})
        named = bool(set(row.get("sources", ())) - {"topology"} or row.get("reports") or self._sources(key))
        return named and bool(self.seen(key))

    def _sources(self, key: str) -> set[str]:
        """The registry devices whose tracker or probe identifies a record."""
        if key not in self.records:
            return set()
        return source_devices(self.records[key], er.async_get(self.hass), self.entry.options.get(DISABLED_SOURCES, ()))

    def _on_wifi(self, node: str, record: Mapping[str, Any]) -> bool:
        """Whether a record is on Wi-Fi: declared so, or seen so without a declared link."""
        link = record.get("link")
        return link in ("wifi", "mesh") or (link in (None, "unknown") and self.nodes.get(node, {}).get("detected_link") == "wifi")

    def _device(self, key: str) -> dict[str, Any]:
        """The Home Assistant device that stays once this one is removed, and whether MQTT announced it."""
        device_id = (self.rows.get(key) or {}).get("device")
        device = dr.async_get(self.hass).async_get(device_id) if device_id else None
        if device is None:
            return {}
        platforms = {entity.platform for entity in er.async_entries_for_device(er.async_get(self.hass), device.id, include_disabled_entities=True)}
        return {"device_id": device.id, **({"mqtt": True} if "mqtt" in platforms else {})}

    def described(self, node: str) -> dict[str, Any]:
        """One record: what sees it, what goes with it."""
        record = self.records[node]
        rules = self.entry.options.get("alert_rules", {})
        return {"node_id": node, "name": record["name"], "seen": self.seen(node), "returns": self.returns(node),
                "wireless": node in self.wireless, "observer": node == self.observer,
                "alert_rules": sum(f"{kind}:{node}" in rules for kind in ("device", "network")),
                "bssids": len(declared_bssids_of(record)),
                "network": self.networks[node], "ranges": bool(record.get("dhcp_range") or record.get("static_ranges")),
                **self._device(node)}

    def payload(self) -> dict[str, Any]:
        return {
            "devices": [*(self.described(node) for node in self.node_ids),
                        *({"key": key, "name": self.rows[key]["name"], "seen": self.seen(key),
                          "returns": self.returns(key), **self._device(key)} for key in self.keys)],
            "branch": [{**self.described(node), "depth": depth} for node, depth in self.branch],
            "parents": self.parents(), "parent": self.parent(), "token": self.token()}

    def erased(self, removed: Collection[str], at: float) -> Erased:
        """What identifies the removed devices, to erase it wherever Network Center keeps it.

        A device that does not come back at once leaves a trace that keeps it out while
        nothing sees it; one that something sees now is discovered again like any other.
        """
        found = Erased([], set(), [], set())
        for key in [*removed, *self.keys]:
            found.keys.add(key)
            if (row := self.rows.get(key)) is None:
                found.devices.append(self.records.get(key, {}).get("mac_addresses", []))
                continue
            parts = (row, *row["reports"])
            names, macs = identifiers(parts, self._sources(key))
            found.keys.update(names)
            found.ips.update(row["ips"] if key in self.keys else ())
            found.devices.append(sorted(macs))
            if not self.returns(key) and (kept := trace(self.entry.entry_id, parts, self._sources(key), at)):
                found.traces.append(kept)
        return found

    def without(self, removed: Collection[str], parent: str | None) -> tuple[list[dict[str, Any]], str | None]:
        """The records and the observer left; ``ValueError`` for a parent that cannot take what the removed ones carried."""
        return without_records(self.records.values(), self.observer, removed, parent, self.wireless)

    def options(self, removed: Collection[str], records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        """The options without anything decided or remembered about the removed devices.

        ``records`` are the records left: the radio a listener follows goes with the access
        point that declares it.
        """
        options = dict(self.entry.options)
        gone = {*removed, *self.keys}
        for name in (REPORT_REVIEWS, IDENTITY_PROFILES, LOST_SOURCES):
            if isinstance(kept := options.get(name), Mapping) and gone & set(kept):
                options[name] = {key: value for key, value in kept.items() if key not in gone}
        if isinstance(aliases := options.get(MERGED_NODES), Mapping):
            options[MERGED_NODES] = {former: kept for former, kept in aliases.items() if kept not in gone}
        if isinstance(rules := options.get("alert_rules"), Mapping):
            options["alert_rules"] = {scope: rule for scope, rule in rules.items()
                                      if scope.partition(":")[0] not in ("device", "network") or scope.partition(":")[2] not in gone}
        if gone & set(options.get(EXCLUDED_DEVICES, ())):
            options[EXCLUDED_DEVICES] = [key for key in options[EXCLUDED_DEVICES] if key not in gone]
        if followed := chosen_radios(options.get(LISTENER_RADIOS)):
            declared = {address for record in records for address in declared_bssids_of(record)}
            options[LISTENER_RADIOS] = {listener: address for listener, address in followed.items() if address in declared}
        return options


def declared_bssids_of(record: Mapping[str, Any]) -> list[str]:
    """The BSSIDs a record declares."""
    return [address for radio in radios_of(record) for network in radio.get("networks", ()) if (address := bssid(network.get("bssid")))]


async def erase(hass: HomeAssistant, runtime: Any, erased: Erased, removed: Collection[str]) -> bool:
    """Erase removed devices from what the runtime keeps, once their records are gone.

    The discovery is erased apart, under its own lock. Returns whether the Wi-Fi listeners'
    messages about them could be cleared from the MQTT broker.
    """
    runtime.journal.forget({UUID(node) for node in removed})
    # What Home Assistant still shows of an absence or of an address that changed names an equipment that is gone.
    for node in removed:
        for shown in (f"absence_{runtime.entry_id}_{node}", f"absence_{runtime.entry_id}_{node}_recovery", f"address_{runtime.entry_id}_{node}"):
            persistent_notification.async_dismiss(hass, f"ha_network_center_{shown}")
    await runtime.address_monitor.forget(removed, erased.devices, erased.ips)
    return await forget_clients(hass, erased.macs)
