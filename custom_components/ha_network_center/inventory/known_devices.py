"""A device already known that shows itself under another MAC address.

Recent phones and computers make up their MAC address and change it; a computer can change its
network card. The device then looks new. When a new device has a made-up address and the name
of a single configured equipment that nothing sees now, it is probably that equipment: the
inventory and the notification say so and ask. Nothing is decided without the administrator,
since two phones can carry the same name: seen together, they are two devices and nothing is
asked; answered "another device", the question is not asked again for these two.

Confirmed, the equipment keeps its name, its settings and its history, takes the new address and
leaves the former one. An address given up is erased like the one of a removed device: it
comes back through the discovery if something sees it again (see ``removed_devices``).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from ..const import KNOWN_REFUSED, MAX_KNOWN_REFUSED, REPORT_REVIEWS, SOURCE_FIELDS
from ..model.declared_radios import bssid as parse_mac
from ..model.models import meaningful_hostname
from ..sources.registry import device_macs
from ..sources.withdrawn import Withdrawn
from .lifecycle import follow_fields
from .network_inventory import INFRASTRUCTURE_TYPES, fill_from_evidence, inventory_rows
from .removed_devices import identifiers, seen_by, trace

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

# An address is told as a former one once nothing has seen it for this long, while another one was.
STALE_ADDRESS_SECONDS = 30 * 86400


def private(macs: Iterable[str]) -> bool:
    """Whether every address is one a device made up (locally administered), and there is one."""
    macs = list(macs)
    return bool(macs) and all(int(mac[:2], 16) & 2 for mac in macs)


def _names(row: Mapping[str, Any], kept: Iterable[str | None] = ()) -> set[str]:
    """The names that say something of a device: its own, and those its sources and the probes give."""
    parts = (row, *row.get("reports", ()))
    names = [row.get("name"), *kept,
             *(fact.get("value") for part in parts for fact in part.get("identity", ()) if fact.get("field") == "hostname"),
             *(part["probe_name"]["value"] for part in parts if part.get("probe_name"))]
    return {str(name).strip().casefold() for name in names if name and meaningful_hostname(str(name))}


def refused_addresses(options: Mapping[str, Any]) -> dict[str, list[str]]:
    """The addresses answered "another device" for each equipment, read back one by one."""
    stored = options.get(KNOWN_REFUSED)
    if not isinstance(stored, Mapping):
        return {}
    return {node: [mac for mac in macs if isinstance(mac, str)] for node, macs in stored.items()
            if isinstance(node, str) and isinstance(macs, (list, tuple))}


def suggest_known(rows: Iterable[dict[str, Any]], states: Mapping[str, Mapping[str, Any]], online: Collection[str],
                  refused: Mapping[str, Collection[str]]) -> None:
    """Name on each new device the configured equipment it probably is (``known_as``, and ``known_seen_at``).

    ``rows`` are the rows as the panel lists them, ``states`` what the address readings keep of
    each equipment and ``online`` the equipment that answers now.
    """
    rows = list(rows)
    named: dict[str, set[str]] = defaultdict(set)
    known: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not (node := row["node"]) or row["policy"] == "ignore" or not row["macs"] or any(
                fact["field"] == "type" and fact["value"] in INFRASTRUCTURE_TYPES for fact in row.get("identity", ())):
            continue
        known[node] = row
        state = states.get(node, {})
        for name in _names(row, (state.get("hostname"), (state.get("probe_name") or {}).get("value"))):
            named[name].add(node)
    for row in rows:
        if (row["node"] or row["policy"] != "review" or row.get("optional_kind") or row.get("conflict") or row.get("report_review")
                or row.get("suggested_owner") or not private(row["macs"])):
            continue
        found = set().union(*(named.get(name, ()) for name in _names(row)))
        if len(found) != 1:
            continue
        node = found.pop()
        if node in online or seen_by(known[node]) or set(row["macs"]) & set(refused.get(node, ())):
            continue
        row["known_as"] = node
        if seen_at := states.get(node, {}).get("seen_at"):
            row["known_seen_at"] = seen_at


def annotate_known(entry: ConfigEntry, rows: Iterable[dict[str, Any]]) -> None:
    """``suggest_known`` with what the loaded entry knows now."""
    if (runtime := getattr(entry, "runtime_data", None)) is None:
        return
    addresses = getattr(runtime, "address_monitor", None)
    online = {str(node) for node, health in runtime.health.items() if health.own == "online"}
    suggest_known(rows, addresses.nodes if addresses else {}, online, refused_addresses(entry.options))


def former_addresses(record_macs: Collection[str], seen: Mapping[str, float], now: float) -> list[dict[str, Any]]:
    """The addresses of an equipment nothing has seen for thirty days while another of its own was."""
    latest = max((seen[mac] for mac in record_macs if mac in seen), default=0.0)
    return [{"mac": mac, "seen_at": seen[mac]} for mac in sorted(record_macs)
            if mac in seen and now - seen[mac] >= STALE_ADDRESS_SECONDS and latest - seen[mac] >= 86400]


def given_up(record: Mapping[str, Any], new: Collection[str]) -> set[str]:
    """The addresses a new one replaces: the made-up ones, else the only one the equipment has."""
    own = set(record.get("mac_addresses", ())) - set(new)
    return {mac for mac in own if private([mac])} or (own if len(own) == 1 else set())


def without_addresses(hass: HomeAssistant, entry: ConfigEntry, record: Mapping[str, Any], macs: Collection[str]) -> dict[str, Any]:
    """A record without these addresses, nor the Home Assistant device and the entities that were theirs alone.

    A device that Home Assistant knows by another address too, or by none (the companion app
    of a phone), stays the one of the equipment. An entity without a device, as the tracker many
    routers give a client, is theirs when it follows one of them. So is a tracker its integration
    took out, which followed one of them, with the device that went with it.
    """
    registry, entities = dr.async_get(hass), er.async_get(hass)
    taken_out: Withdrawn = entry.runtime_data.source_states.withdrawn
    left = {**record, "mac_addresses": sorted(set(record.get("mac_addresses", ())) - set(macs))}

    def leaves(device_id: str | None) -> bool:
        device = registry.async_get(device_id) if device_id else None
        own = device_macs(device, hass) if device is not None else set()
        return bool(own) and own <= set(macs)

    def kept(entity_id: str) -> str | None:
        if (taken := taken_out.trackers.get(entity_id)) is not None:
            return None if taken.follows(macs) else entity_id
        entity = entities.async_get(entity_id)
        if entity is not None and entity.device_id:
            return None if leaves(entity.device_id) else entity_id
        followed = state.attributes.get("mac") if (state := hass.states.get(entity_id)) is not None else None
        return None if isinstance(followed, str) and parse_mac(followed) in macs else entity_id

    follow_fields(left, SOURCE_FIELDS, kept)
    if leaves(device_id := record.get("device_id")) or (device_id in taken_out.devices and "inventory_tracker" not in left):
        left.pop("device_id", None)
    if services := left.get("service_entities"):
        left["service_entities"] = [service for service in services if kept(service)]
    return left


def taking(hass: HomeAssistant, entry: ConfigEntry, record: Mapping[str, Any], row: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any], set[str]]:
    """The record and the options once the equipment took the address of ``row``, and the addresses it gave up."""
    dropped = given_up(record, row["macs"])
    left = without_addresses(hass, entry, record, dropped)
    options = dict(entry.options)
    if left.get("device_id"):
        if row["device"]:
            # The equipment keeps its own device: the one of the new address becomes a report of it.
            options[REPORT_REVIEWS] = {**options.get(REPORT_REVIEWS, {}), row["key"]: {"owner": record["node_id"], "status": "confirmed"}}
    else:
        fill_from_evidence(hass, entry, row, left)
    left["mac_addresses"] = sorted({*record.get("mac_addresses", ()), *row["macs"]} - dropped)
    if len(row["ips"]) == 1 and not row.get("ip_conflict"):
        left["ip"] = row["ips"][0]
    return left, options, dropped


def refusing(options: Mapping[str, Any], node: str, macs: Collection[str]) -> dict[str, Any]:
    """The options once a device was answered to be another one than this equipment."""
    refused = refused_addresses(options)
    refused[node] = [*(mac for mac in refused.get(node, ()) if mac not in macs), *sorted(macs)][-MAX_KNOWN_REFUSED:]
    return {**options, KNOWN_REFUSED: refused}


def separated(hass: HomeAssistant, entry: ConfigEntry, record: Mapping[str, Any], macs: Collection[str], keys: Collection[str]
              ) -> tuple[dict[str, Any], dict[str, Any]]:
    """The record without a device it gathered, and the options once that device stands alone.

    ``keys`` are the reports that name the device: none is attached to the equipment any more, nor
    said to be apart from it. The inventory does not ask again whether the two are one.
    """
    left = without_addresses(hass, entry, record, macs)
    changed = refusing(entry.options, record["node_id"], macs)
    if reviews := changed.get(REPORT_REVIEWS):
        changed[REPORT_REVIEWS] = {key: review for key, review in reviews.items() if key not in keys}
    return left, changed


def abandoned(hass: HomeAssistant, entry: ConfigEntry, macs: Collection[str], neighbors: Sequence[Any] | None
              ) -> tuple[set[str], list[dict[str, Any]]]:
    """What is left of addresses given up, read once the record no longer holds them.

    Returns the keys of their rows, to forget, and the traces that keep them out while nothing
    sees them. A row something sees now leaves no trace: it is discovered again.
    """
    keys, traces = set(), []
    at = dt_util.utcnow().timestamp()
    for row in inventory_rows(hass, entry, neighbors).values():
        if row["node"] or not row["macs"] or not set(row["macs"]) <= set(macs):
            continue
        names, _ = identifiers((row,), (row["key"],))
        keys |= names
        if not seen_by(row) and (kept := trace(entry.entry_id, (row,), (row["key"],), at)):
            traces.append(kept)
    return keys, traces
