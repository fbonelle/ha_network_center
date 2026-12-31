"""Reconcile passive Home Assistant discovery with the configured inventory."""

from __future__ import annotations

import re
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Mapping, Sequence
from functools import partial
from ipaddress import IPv4Address
from itertools import islice
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from ..agents.findings import ADDRESS_SECONDS, AGENT, NEW_SECONDS, Address, Finding, Findings
from ..connectors import connector
from ..const import DOMAIN, REPORT_REVIEWS, VIRTUAL_NEIGHBORS
from ..model.address_plan import private_ipv4
from ..model.declared_radios import bssid as parse_bssid
from ..model.document import MAX_NODES, NODE, fingerprint
from ..model.equipment_edits import edited_record, still_referenced, tracking
from ..model.models import Source, meaningful_hostname
from ..model.radios import radios_of
from ..model.tree_yaml import keyed
from ..probes.names import readable
from ..sources.host_network import isolated
from ..sources.listeners import LISTENER_SOURCE, ListenerIndex, direct_listeners, is_listener_device, is_listener_tracker, listener_object, listener_state
from ..sources.presence import monitor_host_binding
from ..sources.provider_settings import DISABLED_SOURCES, device_enabled
from ..sources.registry import declared_addresses, device_macs, follows_connection, hardware_identity, is_own_device, may_follow_position, names_its_tool
from .discovery import EXCLUDED_DEVICES, registered_trackers, suggested_sources, tracker_router
from .gathered_devices import gathered
from .removed_devices import Traces

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

    from ..model.models import Node


_MAC = re.compile(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}")


_CONTAINER_INTERFACE = re.compile(r"(?:hassio|docker[0-9]+|br-[a-fA-F0-9]{12}|veth[a-fA-F0-9]+)")


def neighbor_reader(hass: HomeAssistant, options: Mapping[str, Any]) -> Callable[[], list[tuple[str, str]] | None]:
    """The reading of the ARP table to run in the executor, as the options and the place of Home Assistant allow it.

    In a container with a network of its own, every neighbour of Home Assistant is another container
    of its machine, on an interface no name tells apart: they are container networks like the others,
    read only when the discovery is asked to include those.
    """
    include = bool(options.get(VIRTUAL_NEIGHBORS, False))
    if isolated(hass) and not include:
        return list
    return partial(arp_neighbors, include_virtual=include)


def arp_neighbors(path: Path = Path("/proc/net/arp"), *, include_virtual: bool = False) -> list[tuple[str, str]] | None:
    """Read completed IPv4 Ethernet mappings visible to this host, without sending packets."""
    rows = set()
    try:
        with path.open(encoding="ascii", errors="replace") as stream:
            for line in islice(stream, 1, 4097):
                fields = line.split()
                if len(fields) != 6:
                    continue
                address, family, flags, mac, _, interface = fields
                if not include_virtual and _CONTAINER_INTERFACE.fullmatch(interface):
                    continue
                mac = mac.lower()
                try:
                    ip = IPv4Address(address)
                    complete = int(family, 16) == 1 and int(flags, 16) & 2
                except ValueError:
                    continue
                if (complete and _MAC.fullmatch(mac) and not int(mac[:2], 16) & 1
                        and mac != "00:00:00:00:00:00" and not ip.is_multicast and not ip.is_unspecified):
                    rows.add((mac, str(ip)))
    except OSError:
        return None
    return sorted(rows)


# How directly an address reading describes the equipment now, the most direct first: a
# reading from the network (a present router client, a DHCP lease, an ARP neighbour), the
# device's own address sensor, the last address a router gave for an absent client, the host
# an Uptime Kuma monitor pings, the device's configuration page.
NETWORK, DEVICE, LAST_KNOWN, MONITOR, PAGE = range(5)


def _note_address(item: dict[str, Any], ip: str, source: str, rank: int = NETWORK) -> None:
    """Add one address reading to a row, with the source that gave it and how direct it is."""
    if ip not in item["ips"]:
        item["ips"].append(ip)
    sources = item["ip_sources"].setdefault(ip, [])
    if source not in sources:
        sources.append(source)
    item["ip_rank"][ip] = min(rank, item["ip_rank"].get(ip, rank))


def _note_seen(item: dict[str, Any], source: str, mac: str | None = None) -> None:
    """Note that a source sees the device of a row on the network now, and under which address when it says so."""
    if source not in item["seen_now"]:
        item["seen_now"].append(source)
    if mac in item["macs"] and mac not in item["macs_now"]:
        item["macs_now"].append(mac)


def handed_out(holder: Collection[str], own: Collection[str], owner: Mapping[str, Any]) -> bool:
    """Whether the device of MAC addresses ``holder`` holding an address means the equipment no longer does.

    A device of other MAC addresses took it from the DHCP server, unless that device is
    probably another interface of the same network equipment, by the rule that proposes an
    owner for a new device (see ``_suggest_interfaces``): its address then still belongs to
    the equipment, which waits for the administrator to attach that interface.
    """
    return bool(holder) and not set(holder) & set(own) and not _interface_of(holder, owner)


def _interface_of(macs: Collection[str], owner: Mapping[str, Any]) -> bool:
    """Whether a device of these MAC addresses is probably another interface of configured network equipment.

    One globally administered address, one or two steps from a MAC address of a configured
    gateway, router, switch or access point, or sharing its last five octets with a BSSID
    that equipment declares.
    """
    if len(macs) != 1 or not owner.get("node"):
        return False
    mac = next(iter(macs))
    if int(mac[:2], 16) & 2:
        return False
    if any(bssid[3:] == mac[3:] for bssid in owner.get("bssids", ())):
        return True
    if not any(fact["field"] == "type" and fact["value"] in INFRASTRUCTURE_TYPES for fact in owner.get("identity", ())):
        return False
    return any(own[:14] == mac[:14] and (int(mac[15:], 16) - int(own[15:], 16)) % 256 in (1, 2, 254, 255)
               for own in owner.get("macs", ()))


def _settle_declared(item: dict[str, Any], held: Mapping[tuple[str | None, str], list[frozenset[str]]]) -> None:
    """Without a reading from the network, keep the most direct statement of the address.

    A statement names an address the equipment had, not one it holds: once a network reading
    gives that address to a device of other MAC addresses (``held``), the statement is set
    aside, so that a remembered address never hides the device that holds it now.
    """
    declared = item.pop("declared")
    if item["ips"] or not declared:
        return
    own = set(item["macs"])
    if own:
        declared = [entry for entry in declared
                    if not any(handed_out(macs, own, item) for macs in held.get(placed_address(item, entry[1]), ()))]
        if not declared:
            return
    best = min(rank for rank, _, _ in declared)
    for rank, ip, source in sorted(declared):
        if rank == best:
            _note_address(item, ip, source, rank)


def network_addresses(item: Mapping[str, Any]) -> list[str]:
    """The addresses of a row that a network reading gave: only those can conflict with another row."""
    ranks = item.get("ip_rank", {})
    return [ip for ip in item["ips"] if ranks.get(ip, NETWORK) == NETWORK]


def placed_address(item: Mapping[str, Any], ip: str) -> tuple[str | None, str]:
    """An address with the network it belongs to: two networks can use the same addresses (``agents/places.py``)."""
    return item.get("ip_sites", {}).get(ip), ip


def _monitored_hosts(hass: HomeAssistant, record: Mapping[str, Any], entities: Any, disabled: Collection[str]) -> list[tuple[str, str]]:
    """The address the host monitor bound to this record asks, when it is a literal one, with its integration.

    Only a monitor read as the equipment's host reachability names its address, by the rule
    supervision applies: a binding without a mode is read as an application service.
    """
    if not (entity_id := record.get("state_entity")):
        return []
    entry = entities.async_get(entity_id)
    if (not monitor_host_binding(entry, record.get("state_source"), record.get("kuma_mode")) or entry.platform in disabled
            or not entry.device_id or (monitor := connector(entry.platform).monitor) is None):
        return []
    sensors = {e.translation_key: hass.states.get(e.entity_id)
               for e in er.async_entries_for_device(entities, entry.device_id) if e.platform == entry.platform}
    kind, host = sensors.get(monitor.kind), sensors.get(monitor.host)
    if kind is None or kind.state != monitor.address_kind or host is None:
        return []
    return [(ip, entry.platform)] if (ip := private_ipv4(host.state)) else []


def _note_neighbour(item: dict[str, Any], mac: str, answered: bool) -> None:
    """Note an address the host's neighbour table holds: its device spoke lately, and now when it ``answered`` the sweep.

    A lease alone says nothing of now.
    """
    if answered:
        _note_seen(item, "arp")
    if mac not in item["macs_now"]:
        item["macs_now"].append(mac)


def _tracked_address(state: Any, dev: Any) -> str | None:
    """The MAC address a tracker sees: the one it publishes, else the only one of its device."""
    value = state.attributes.get("mac")
    if isinstance(value, str) and (mac := parse_bssid(value)):
        return mac
    own = device_macs(dev)
    return next(iter(own)) if len(own) == 1 else None


def _enrich_from_device(hass: HomeAssistant, item: dict[str, Any], dev: Any, members: list[Any], trackers: list[str]) -> None:
    """Add a registry device's identity facts, tracker reports and providers to its row."""
    if not item["node"] and getattr(dev, "name_by_user", None):
        item["named"] = True
    if names_its_tool(hass, dev):
        # Kept to correct the identity an earlier version read from the tool.
        item["tools"] = sorted({*item.get("tools", ()), readable(dev.manufacturer).strip()})
    for field, stated in hardware_identity(hass, dev).items():
        fact = {"field": field, "value": readable(stated), "source": "registry", "report": dev.name or dev.id}
        if fact not in item["identity"]:
            item["identity"].append(fact)
    cameras = [e for e in members if e.domain == "camera" and not getattr(e, "disabled_by", None)]
    for camera in cameras[:1]:
        item["identity"].append({"field": "type", "value": "camera", "source": camera.platform, "report": dev.name or dev.id})
    for tracker in trackers:
        state = hass.states.get(tracker)
        entity = next((e for e in members if e.entity_id == tracker), None)
        if entity and state and state.state not in {"unknown", "unavailable"} and not state.attributes.get("restored") and getattr(state, "last_reported", None):
            # Router integrations name the client's host under either spelling.
            for field, attribute in (("manufacturer", "manufacturer"), ("model", "model"),
                                     ("hostname", "hostname"), ("hostname", "host_name")):
                value = state.attributes.get(attribute)
                if isinstance(value, str) and value.strip():
                    item["identity"].append({"field":field, "value":readable(value)[:160], "source":entity.platform,
                                             "report":tracker, "at":state.last_reported.timestamp()})
            if state.attributes.get("source_type") == "router" and (ip := private_ipv4(state.attributes.get("ip"))):
                if state.state == "home":
                    _note_address(item, ip, entity.platform)
                else:
                    item["declared"].append((LAST_KNOWN, ip, entity.platform))
            elif state.attributes.get("source_type") == "router" and state.state == "home" and entity.platform not in item["address_gaps"]:
                # The router lists the client as present without the address it normally gives.
                item["address_gaps"].append(entity.platform)
            item["observations"][entity.platform] = max(item["observations"].get(entity.platform, 0), state.last_reported.timestamp())
            if state.state == "home" or state.attributes.get("source_type") == "gps":
                # A tracker that places the device has seen it, with or without an address: at home for a
                # router or a radio, anywhere for a GPS. One that says "away" has only failed to see it.
                item["located_at"] = max(item.get("located_at", 0.0), state.last_reported.timestamp())
            if state.state == "home" and state.attributes.get("source_type") != "gps":
                # A position says nothing of the network: a phone switched off for good keeps its last one.
                _note_seen(item, entity.platform, _tracked_address(state, dev))
    if not isinstance(dev, dr.ChildDeviceEntry):
        for ip, source in declared_addresses(hass, dev, members):
            item["declared"].append((DEVICE if source == "device" else PAGE, ip, source))
    item["providers"] = sorted(set(item["providers"]) | {e.platform for e in members if e.platform != DOMAIN})
    # A child device has no entry type of its own: reading it would be a deprecated use.
    if not item["node"] and not isinstance(dev, dr.ChildDeviceEntry) and getattr(dev, "entry_type", None) == "service" and any(
        identifier and identifier[0] == "homekit" for identifier in getattr(dev, "identifiers", ())
    ):
        item["optional_kind"] = "homekit"


def _registry_owner(device_id: str, macs: set[str], trackers: list[str], key: str | None, refs: set[str],
                    excluded: Collection[str], owners: Mapping[str, set[str]], rows: Mapping[str, dict[str, Any]],
                    registry_mac_counts: Counter[str], apart: Collection[str]) -> tuple[str | None, bool]:
    """Return the configured row a registry device belongs to, and whether it is only a source of it.

    A device ``apart`` is never joined by its address alone: an administrator reviewed it as a
    report, or removed it.
    """
    # A configured router tracker or Ping probe identifies a source device.
    # Shared tracker hubs cannot identify a single physical client.
    companion = (not key and device_id not in excluded and len(refs) == 1 and len(trackers) <= 1)
    if companion:
        key = next(iter(refs))
    matches = set().union(*(owners[m] for m in macs))
    if not key and not refs and device_id not in excluded and len(matches) == 1 and all(registry_mac_counts[m] == 1 for m in macs):
        candidate = rows[next(iter(matches))]
        if candidate["node"] and not candidate["device"] and device_id not in apart:
            key = candidate["key"]
    return key, companion


def source_devices(record: Mapping[str, Any], entities: Any, disabled: Collection[str]) -> set[str]:
    """Registry devices whose router tracker or Ping probe identifies this configured equipment."""
    devices = set()
    for field in ("router_tracker", "inventory_tracker", "state_entity"):
        if not (entity_id := record.get(field)):
            continue
        entity = entities.async_get(entity_id)
        if entity and entity.platform not in disabled and entity.device_id and (field != "state_entity" or connector(entity.platform).presence is Source.PING_ENTITY):
            devices.add(entity.device_id)
    return devices


def _inventoried(hass: HomeAssistant, dev: Any, disabled: Collection[str]) -> bool:
    """Whether a registry device belongs in the inventory: enabled, from an enabled source, not ours.

    A Wi-Fi listener hears clients and is not one: its trackers are read by their MAC instead.
    """
    if dev.disabled_by or (disabled and not device_enabled(hass, dev, disabled)) or is_listener_device(dev):
        return False
    return isinstance(dev, dr.ChildDeviceEntry) or not is_own_device(dev)


def _address_observations(hass: HomeAssistant, disabled: Collection[str],
                          neighbors: Sequence[Any] | None) -> list[tuple[str, str, str | None, str]]:
    """MAC and IPv4 pairs from Core's DHCP cache and the ARP table, each with its source."""
    found: list[tuple[str, str, str | None, str]] = []
    if "dhcp" not in disabled and "dhcp" in hass.config.components:
        from homeassistant.components.dhcp import async_discovered_service_info
        found.extend((dr.format_mac(info.macaddress), info.ip, info.hostname, "dhcp")
                     for info in async_discovered_service_info(hass) if re.fullmatch(r"[a-fA-F0-9]{12}", info.macaddress))
    found.extend((mac, ip, None, "arp") for mac, ip in (() if "arp" in disabled else neighbors or ()))
    return found


def _heard_clients(hass: HomeAssistant, index: ListenerIndex) -> list[tuple[str | None, str, bool]]:
    """Each Wi-Fi listener's client tracker with the client's MAC address, and whether it is heard now.

    A listener reached through the direct connection of its agent has no tracker to name.

    The address is the one the tracker publishes. A client is heard now while its tracker
    says home and its listener listens: a listener publishes on change, so the age of the
    tracker says nothing of it.
    """
    found, states = [], index.over(hass.states)
    for listener in index.listeners.values():
        listening = listener_state(states.get(listener.status) if listener.status else None) == "listening"
        for tracker in listener.clients:
            state = states.get(tracker)
            value = state.attributes.get("mac") if state is not None else None
            if state is not None and isinstance(value, str) and (mac := parse_bssid(value)):
                found.append((None if listener.listener_id in index.direct else tracker, mac, listening and state.state == "home"))
    return found


def _join_heard_clients(hass: HomeAssistant, index: ListenerIndex, disabled: Collection[str], rows: Mapping[str, dict[str, Any]],
                        owners: Mapping[str, set[str]], new_row: Callable[[str], Any]) -> None:
    """Join each client a Wi-Fi listener hears to the row of its MAC address, or make one to review.

    A device the router does not list, heard talking to a declared access point, is new to
    review; a known one gains the listener as a source and its tracker, read as a scan.
    A client heard now has been seen now, whenever its tracker last reported. Nothing is
    read while the listeners' source is turned off.
    """
    if LISTENER_SOURCE in disabled:
        return
    for tracker, mac, heard_now in _heard_clients(hass, index):
        if not owners[mac]:
            new_row(mac)
        for key in owners[mac]:
            item = rows[key]
            if LISTENER_SOURCE not in item["sources"]:
                item["sources"].append(LISTENER_SOURCE)
            if tracker is not None and tracker not in item["trackers"]:
                item["trackers"] = sorted({*item["trackers"], tracker})
            if heard_now:
                item["located_at"] = max(float(item.get("located_at") or 0.0), time.time())
                _note_seen(item, LISTENER_SOURCE, mac)


def _join_agent_findings(watch: Any, rows: Mapping[str, dict[str, Any]], owners: Mapping[str, set[str]],
                         new_row: Callable[[str, str], Any]) -> None:
    """Join what the agents found to the row of each MAC address, or make a row to review for a device nobody knows.

    An address an agent gave lately reads like any reading of the network; an older one is the
    last address known. A device an agent has not seen for a day makes no new row: the agent
    remembers it, and it is not there to be sorted. An address of another network than Home
    Assistant's is compared there only, and counts for a device that has none here. ``watch``
    holds the agents, when there are some.
    """
    if watch is None:
        return
    found: Findings = watch.findings()
    apart: list[tuple[dict[str, Any], Finding, Address]] = []
    for mac, findings in found.by_mac.items():
        for finding in findings:
            if not owners[mac]:
                if found.now - finding.at > NEW_SECONDS:
                    continue
                new_row(mac, finding.hostname or next((said["name"] for said in finding.names.values() if said.get("name")), None)
                        or next((address.ip for address in finding.addresses), mac))
            for key in owners[mac]:
                item = rows[key]
                if AGENT not in item["sources"]:
                    item["sources"].append(AGENT)
                if finding.agent_id not in item["agents"]:
                    item["agents"].append(finding.agent_id)
                for address in finding.addresses:
                    if address.place.site is not None:
                        apart.append((item, finding, address))
                    elif finding.online and found.now - address.at <= ADDRESS_SECONDS:
                        _note_address(item, address.ip, AGENT)
                    else:
                        item["declared"].append((LAST_KNOWN, address.ip, AGENT))
                facts = [*finding.facts, *([{"field": "hostname", "value": finding.hostname, "source": "dhcp", "at": finding.at}] if finding.hostname else [])]
                item["identity"].extend(fact for fact in facts if fact not in item["identity"])
                item["observations"][AGENT] = max(item["observations"].get(AGENT, 0), finding.at)
                if finding.home and finding.online:
                    item["located_at"] = max(float(item.get("located_at") or 0.0), finding.at)
                    _note_seen(item, AGENT, mac)
    placed: set[int] = set()
    # A device that went from one network to another is where it was seen last, even at the same address.
    for item, finding, address in sorted(apart, key=lambda met: -met[2].at):
        if address.ip in item["ip_sites"] or any(ip not in item["ip_sites"] for ip in network_addresses(item)):
            continue
        item["ip_sites"][address.ip] = address.place.site
        if id(item) not in placed and address.place.router_id:
            item["network_router"] = address.place.router_id
        placed.add(id(item))
        if finding.online and found.now - address.at <= ADDRESS_SECONDS:
            _note_address(item, address.ip, AGENT)
        else:
            item["declared"].append((LAST_KNOWN, address.ip, AGENT))


def _join_registry_report(item: dict[str, Any], dev: Any, macs: set[str], companion: bool) -> dict[str, Any]:
    """Attach a registry device to the record it belongs to; a companion report keeps the record's device."""
    if "registry" not in item["sources"]:
        item["sources"].append("registry")
    if not companion:
        item["device"], item["own_name"] = dev.id, dev.name_by_user or dev.name
    item["macs"] = sorted(set(item["macs"]) | macs)
    item["own_macs"] = sorted({*item.get("own_macs", ()), *macs})
    return item


def inventory_rows(hass: HomeAssistant, entry: ConfigEntry, neighbors: Sequence[Any] | None = (),
                   aside: list[dict[str, Any]] | None = None) -> dict[str, dict[str, Any]]:
    """Match only registry identities or unique MACs. Never join two IPs or names.

    The devices an administrator removed stay out until something sees them again; ``aside``
    receives their rows.
    """
    runtime = getattr(entry, "runtime_data", None)
    stored = getattr(getattr(runtime, "inventory_monitor", None), "removed", ())
    removed = Traces(entry.entry_id if stored else "", stored)
    # The addresses the last sweep asked: the host's neighbour table then tells who answers now.
    swept: Collection[str] = getattr(getattr(runtime, "address_monitor", None), "swept", frozenset())
    records = entry.data.get("nodes", [])
    disabled = set(entry.options.get(DISABLED_SOURCES, ()))
    rows = {}
    owners = defaultdict(set)
    by_device = {}
    source_nodes = defaultdict(set)
    devices = dr.async_get(hass)
    entities = er.async_get(hass)
    excluded = set(entry.options.get(EXCLUDED_DEVICES, ()))

    def row(key: str, name: str, policy: str, source: str, node: Node | None = None, device: Any = None, macs: Collection[str] = ()) -> dict[str, Any]:
        item = dict(key=key, name=readable(name), policy=policy, sources=[source], node=node,
                    device=device, macs=sorted(macs), ips=[], ip_sources={}, ip_rank={}, ip_sites={}, declared=[], trackers=[], conflict=False, agents=[],
                    publish=[], providers=[], identity=[], observations={}, address_gaps=[], seen_now=[], macs_now=[])
        rows[key] = item
        for mac in macs:
            owners[mac].add(key)
        return item

    for r in records:
        key = r["node_id"]
        device = r.get("device_id")
        if device:
            by_device[device] = key
        for device_id in source_devices(r, entities, disabled):
            source_nodes[device_id].add(key)
        item = row(key, r["name"], tracking(r), "topology", key, device, r.get("mac_addresses", ()))
        _describe_record(item, r)
        item["declared"].extend((MONITOR, host, source) for host, source in _monitored_hosts(hass, r, entities, disabled))

    registry_mac_counts = Counter(m for dev in devices.devices if not dev.disabled_by for m in device_macs(dev, hass, disabled))
    apart = {*entry.options.get(REPORT_REVIEWS, {}), *(dev.id for dev in devices.devices if removed.names(dev.id))}
    for dev in [*devices.devices, *devices.child_devices]:
        if not _inventoried(hass, dev, disabled):
            continue
        macs = device_macs(dev, hass, disabled)
        members = [e for e in er.async_entries_for_device(entities, dev.id, include_disabled_entities=True) if e.platform not in disabled]
        trackers = registered_trackers(members)
        if not (macs or trackers or dev.id in by_device or dev.id in source_nodes):
            continue
        key, companion = _registry_owner(dev.id, macs, trackers, by_device.get(dev.id), source_nodes.get(dev.id, set()),
                                         excluded, owners, rows, registry_mac_counts, apart)
        if key:
            item = _join_registry_report(rows[key], dev, macs, companion)
            for mac in macs:
                owners[mac].add(key)
        else:
            item = row(dev.id, dev.name_by_user or dev.name or dev.id,
                       "ignore" if dev.id in excluded else "review", "registry", device=dev.id, macs=macs)
        _enrich_from_device(hass, item, dev, members, trackers)
        item["trackers"] = sorted(set(item["trackers"]) | set(trackers))

    def observe(mac: str, ip: str, name: str | None, source: str) -> None:
        if not owners[mac]:
            row("mac:" + mac, name or ip, "review", source, macs=[mac])
        for key in owners[mac]:
            item = rows[key]
            if name:
                fact = {"field": "hostname", "value": name, "source": source}
                if fact not in item["identity"]:
                    item["identity"].append(fact)
            if source not in item["sources"]:
                item["sources"].append(source)
            _note_address(item, ip, source)
            if source == "arp":
                _note_neighbour(item, mac, ip in swept)

    for mac, ip, name, source in _address_observations(hass, disabled, neighbors):
        observe(mac, ip, name, source)
    _join_heard_clients(hass, ListenerIndex.read(entities, direct_listeners(runtime)), disabled, rows, owners,
                        lambda mac: row("mac:" + mac, mac, "review", LISTENER_SOURCE, macs=[mac]))
    _join_agent_findings(getattr(runtime, "agent_watch", None), rows, owners,
                         lambda mac, name: row("mac:" + mac, name, "review", AGENT, macs=[mac]))
    _see_lone_trackers(hass, entities, disabled, rows, owners)
    if removed.removed:
        _leave_out(rows, owners, removed, aside)
    _mark_conflicts(hass, rows, owners)
    _gather_reports(rows, owners, entry.options.get(REPORT_REVIEWS, {}))
    return rows


def _describe_record(item: dict[str, Any], record: Mapping[str, Any]) -> None:
    """Add what a record declares to its row: its role, the BSSIDs it broadcasts, the entities it publishes."""
    if record.get("node_type"):
        item["identity"].append({"field": "type", "value": record["node_type"], "source": "topology"})
    if record.get("node_type") in INTERFACE_OWNER_TYPES:
        # The BSSIDs a radio equipment declares let a radio interface its router reports
        # as a client be recognised, whatever its distance from the equipment's own MAC.
        item["bssids"] = sorted({network["bssid"] for radio in radios_of(record)
                                 for network in radio.get("networks", ()) if network.get("bssid")})
    item["publish"] = list(record.get("inventory_entities", ()))


def _see_lone_trackers(hass: HomeAssistant, entities: Any, disabled: Collection[str], rows: Mapping[str, dict[str, Any]],
                       owners: Mapping[str, set[str]]) -> None:
    """Note what a tracker without a device in Home Assistant sees now, on the rows of its MAC address.

    Several router integrations publish their clients that way when no other integration
    holds a device of that address. Such a tracker makes no row by itself; it says that the
    device of a row another source names is there.
    """
    for entity in (getattr(entities, "entities", None) or {}).values():
        if not entity.entity_id.startswith("device_tracker.") or entity.device_id or entity.platform in disabled or entity.platform == DOMAIN:
            continue
        state = hass.states.get(entity.entity_id)
        if state is None or state.state != "home" or state.attributes.get("source_type") == "gps" or listener_object(entity) is not None:
            continue
        value = state.attributes.get("mac")
        mac = parse_bssid(value) if isinstance(value, str) else None
        for key in owners.get(mac or "", ()):
            _note_seen(rows[key], entity.platform, mac)


def _leave_out(rows: dict[str, dict[str, Any]], owners: Mapping[str, set[str]], removed: Traces, aside: list[dict[str, Any]] | None) -> None:
    """Take the devices an administrator removed out of the rows, until something sees them again."""
    for key in [key for key, item in rows.items() if removed.leaves_out(item)]:
        item = rows.pop(key)
        for mac in item["macs"]:
            owners[mac].discard(key)
        if aside is not None:
            aside.append(item)


def _mark_conflicts(hass: HomeAssistant, rows: Mapping[str, dict[str, Any]], owners: Mapping[str, set[str]]) -> None:
    """Settle each row's addresses, then flag GPS-only trackers, shared IP addresses and MACs claimed by several rows."""
    # The addresses a network reading gives, with the MAC addresses of the device that holds each.
    held: dict[tuple[str | None, str], list[frozenset[str]]] = defaultdict(list)
    for item in rows.values():
        for ip in network_addresses(item):
            held[placed_address(item, ip)].append(frozenset(item["macs"]))
    for item in rows.values():
        _settle_declared(item, held)
    entities = er.async_get(hass)
    ip_counts = Counter(placed_address(item, ip) for item in rows.values() for ip in network_addresses(item))
    for item in rows.values():
        if (not item["node"] and not item["macs"] and not item["ips"] and item["trackers"]
                and all(may_follow_position(entities.async_get(t), hass.states.get(t)) for t in item["trackers"])):
            item["optional_kind"] = "gps"
        item["ips"].sort()
        item["ip_conflict"] = any(ip_counts[placed_address(item, ip)] > 1 for ip in network_addresses(item))
    for keys in owners.values():
        if len(keys) > 1:
            for key in keys:
                rows[key]["conflict"] = True


def _gather_reports(rows: Mapping[str, dict[str, Any]], owners: Mapping[str, set[str]], reviews: Mapping[str, Mapping[str, Any]]) -> None:
    """Tell apart one new device that several integrations report from an address several devices claim.

    A MAC address belongs to one device. New rows linked by the addresses they share are one
    device when one of them carries all of these addresses: that row stands for the device and
    each other one names it in ``same_as``. The device is named after its most telling report.
    A configured or ignored row, a report the administrator took apart, or addresses that no
    single row carries together keep the ambiguity, for the administrator to settle.
    """
    holders: dict[tuple[str | None, str], set[str]] = defaultdict(set)
    for key, row in rows.items():
        for ip in network_addresses(row):
            holders[placed_address(row, ip)].add(key)
    done: set[str] = set()
    for start in sorted(rows):
        if start in done:
            continue
        linked, pending = {start}, [start]
        while pending:
            for mac in rows[pending.pop()]["macs"]:
                pending.extend(owners[mac] - linked)
                linked |= owners[mac]
        done |= linked
        # A record that only the alternate view lists (a HomeKit bridge) is not a report of the device.
        members = [rows[key] for key in sorted(linked) if not rows[key].get("optional_kind")]
        if len(members) < 2 or any(member["node"] or member["policy"] != "review" for member in members):
            continue
        decided = [reviews[member["key"]] for member in members if member["key"] in reviews]
        if any(review["status"] != "confirmed" for review in decided) or len({review["owner"] for review in decided}) > 1:
            continue
        addresses = {mac for member in members for mac in member["macs"]}
        complete = [member for member in members if set(member["macs"]) == addresses]
        if not complete:
            continue
        # The row that stands for the device is chosen on what lasts (never on what a tracker says
        # now), so that its key holds from one reading to the next: a device of Home Assistant
        # first, one that has a tracker before the others, then the best name.
        _, main = min(((not member["device"], not member["trackers"], _telling(member, ())), member) for member in complete)
        facts = [fact for member in members for fact in member["identity"]]
        _, main["name"] = min((_telling(member, facts), member["name"]) for member in members)
        group = {member["key"] for member in members}
        for member in members:
            member["conflict"] = False
            member["ip_conflict"] = any(holders[placed_address(member, ip)] - group for ip in network_addresses(member))
            if member is not main:
                member["same_as"] = main["key"]


def _telling(row: Mapping[str, Any], facts: Collection[Mapping[str, Any]]) -> tuple[int, int, str, str]:
    """How well the name of a report tells its device, the best first; ``facts`` are those of every report.

    A name given by hand comes first, then the host name the device gives, then any other
    name, then its manufacturer's, then a generic default or a name made of its address.
    """
    name = row["name"].strip().casefold()
    bare = re.sub(r"[^0-9a-f]", "", name)
    if row.get("named"):
        rank = 0
    elif not meaningful_hostname(name) or private_ipv4(name) or any(mac.replace(":", "")[6:] in bare for mac in row["macs"]):
        rank = 4
    elif any(fact["field"] == "hostname" and str(fact["value"]).strip().casefold() == name for fact in facts):
        rank = 1
    elif any(fact["field"] == "manufacturer" and str(fact["value"]).strip().casefold().startswith(name) for fact in facts):
        rank = 3
    else:
        rank = 2
    return rank, -len(name), name, row["key"]


def _gathered(row: dict[str, Any]) -> None:
    """Complete the row of a new device with what each of its reports says: one device, all its sources."""
    parts = [row, *row["reports"]]

    def together(field: str) -> list[Any]:
        found: list[Any] = []
        for part in parts:
            found.extend(value for value in part.get(field, ()) if value not in found)
        return found
    for field in ("sources", "identity", "address_gaps", "seen_now", "macs_now", "agents"):
        row[field] = together(field)
    for field in ("providers", "trackers", "ips"):
        row[field] = sorted(together(field))
    row["ip_sources"] = {ip: list(dict.fromkeys(source for part in parts for source in part.get("ip_sources", {}).get(ip, ())))
                         for ip in row["ips"]}
    row["ip_sites"] = {ip: site for part in parts for ip, site in part.get("ip_sites", {}).items()}
    if router := next((part["network_router"] for part in parts if part.get("network_router")), None):
        row["network_router"] = router
    row["ip_rank"] = {ip: min(part["ip_rank"][ip] for part in parts if ip in part.get("ip_rank", {}))
                      for ip in row["ips"] if any(ip in part.get("ip_rank", {}) for part in parts)}
    row["observations"] = {source: max(part["observations"][source] for part in parts if source in part.get("observations", {}))
                           for source in {source for part in parts for source in part.get("observations", {})}}
    if located := [part["located_at"] for part in parts if part.get("located_at")]:
        row["located_at"] = max(located)


# What moves by itself on a network at work and that no answer rests on: who sees a device, when, the
# IP address it has now (the record takes the one of the moment) and what it says of itself. An answer
# is never refused because of it; an address two devices claim is told apart (``ip_conflict``).
MOVING_FIELDS = frozenset({"observations", "identity", "sources", "agents", "ips", "ip_sources", "ip_rank", "address_gaps", "located_at", "seen_now", "macs_now"})


def settled(row: Mapping[str, Any]) -> dict[str, Any]:
    """The row, and the reports it gathers, without what moves by itself: what an answer about the device rests on."""
    return {field: [settled(report) for report in value] if field == "reports" else value
            for field, value in row.items() if field not in MOVING_FIELDS}


def preview(hass: HomeAssistant, entry: ConfigEntry, neighbors: Sequence[Any] | None = ()) -> dict[str, Any]:
    aside: list[dict[str, Any]] = []
    rows = inventory_rows(hass, entry, neighbors, aside)
    records = entry.data.get("nodes", [])
    reviews = entry.options.get(REPORT_REVIEWS, {})
    for key, review in reviews.items():
        if key in rows and review["owner"] in rows and not rows[key]["node"]:
            rows[key]["report_review"] = review
    # A report confirmed for an equipment brings along the other reports of the same device.
    devices: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows.values():
        if main := row.get("same_as"):
            devices[main].append(row)
    for main, reports in devices.items():
        device = [rows[main], *reports]
        if decided := next((report["report_review"] for report in device if report.get("report_review")), None):
            for report in device:
                report.setdefault("report_review", {**decided, "auto": True})
    return {"rows": sorted(rows.values(), key=lambda r: (r["name"].casefold(), r["key"])),
            "arp_available": neighbors is not None,
            # The rows of the removed devices, for the monitor alone: no view shows them.
            "set_aside": aside,
            "token": fingerprint(records, {k: settled(row) for k, row in rows.items()}, entry.options.get(EXCLUDED_DEVICES, []))}


def presentation(snapshot: Mapping[str, Any], include_optional: bool = False) -> dict[str, Any]:
    """Project registry reports onto equipment without changing the saved identities."""
    visible: list[dict[str, Any]] = [dict(r, reports=[]) for r in snapshot["rows"]
               if include_optional or not r.get("optional_kind")]
    configured = defaultdict(set)
    by_key = {r["key"]: r for r in visible}
    for r in visible:
        if r["node"]:
            for mac in r["macs"]:
                configured[mac].add(r["key"])
    rows = []
    for r in visible:
        review = r.get("report_review")
        if review and review["owner"] in by_key and by_key[review["owner"]]["node"]:
            if review["status"] == "confirmed":
                by_key[review["owner"]]["reports"].append(r)
            else:
                rows.append(r)
            continue
        if r.get("same_as") in by_key:
            # Another report of a new device: its row holds them all, and one answer is for all.
            r["report_review"] = {"owner": r["same_as"], "status": "confirmed", "auto": True}
            by_key[r["same_as"]]["reports"].append(r)
            continue
        owners = set().union(*(configured[m] for m in r["macs"]))
        if r["policy"] == "review" and not r.get("optional_kind") and len(owners) == 1:
            owner = by_key[next(iter(owners))]
            if set(r["macs"]).issubset(owner["macs"]):
                # Same address and a single possible owner: accepted without a stored
                # decision. A rejection is stored and takes the report out again.
                r["report_review"] = {"owner": owner["key"], "status": "confirmed", "auto": True}
                owner["reports"].append(r)
                continue
        rows.append(r)
    for r in rows:
        if r["reports"] and not r["node"]:
            _gathered(r)
    mac_counts = Counter(m for r in rows for m in r["macs"])
    ip_counts = Counter(place for r in rows for place in {placed_address(source, ip) for source in [r, *r["reports"]] for ip in network_addresses(source)})
    for r in rows:
        r["shared_macs"] = [m for m in r["macs"] if mac_counts[m] > 1]
        r["conflict"] = bool(r["shared_macs"])
        r["ip_conflict"] = any(ip_counts[placed_address(source, ip)] > 1 for source in [r, *r["reports"]] for ip in network_addresses(source))
    refused: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if (review := r.get("report_review")) and review["status"] == "rejected":
            refused[review["owner"]].append(r)
    for r in rows:
        if r["node"] and (found := gathered(r, refused[r["key"]])):
            r["gathered"] = found
    _group_shared(rows)
    _suggest_interfaces(rows)
    return {**{key: value for key, value in snapshot.items() if key != "set_aside"}, "rows": rows}


def _group_shared(rows: Sequence[dict[str, Any]]) -> None:
    """Name on each record the addresses that link it to others: a multi-interface device can link several of them."""
    members = defaultdict(list)
    for r in rows:
        for mac in r["shared_macs"]:
            members[mac].append(r)
    while members:
        pending = [next(iter(members))]
        addresses = set()
        group = {}
        while pending:
            mac = pending.pop()
            if mac in addresses:
                continue
            addresses.add(mac)
            for r in members.pop(mac):
                if r["key"] not in group:
                    group[r["key"]] = r
                    pending.extend(r["shared_macs"])
        for r in group.values():
            r["mac_group"] = ", ".join(sorted(addresses))


INFRASTRUCTURE_TYPES = frozenset({"gateway", "router", "switch", "access_point"})
# The roles that broadcast declared radios (`wifi.radios`), whose BSSIDs name their interfaces.
INTERFACE_OWNER_TYPES = frozenset({"gateway", "router", "access_point"})


def _suggest_interfaces(rows: Sequence[dict[str, Any]]) -> None:
    """Propose configured infrastructure as the owner of a new device whose address is one of its interfaces.

    Network equipment numbers its interfaces in sequence: an unknown globally administered
    address one or two steps from a configured router, switch or access point is probably
    another interface of it. A radio is also recognised by the BSSID its equipment declares:
    a BSSID is most often the interface address with the locally administered bit set, or
    with another first octet, so an address that shares its last five octets with a declared
    BSSID belongs to that equipment, however far it lies from the equipment's own MAC.
    The proposal is offered only when a single equipment qualifies.
    """
    near: dict[tuple[str, int], set[str]] = defaultdict(set)
    tails: dict[str, set[str]] = defaultdict(set)
    for r in rows:
        if r["node"] and any(f["field"] == "type" and f["value"] in INFRASTRUCTURE_TYPES for f in r.get("identity", ())):
            for mac in r["macs"]:
                for step in (-2, -1, 1, 2):
                    near[mac[:14], (int(mac[15:], 16) + step) % 256].add(r["key"])
        if r["node"]:
            for bssid in r.get("bssids", ()):
                tails[bssid[3:]].add(r["key"])
    for r in rows:
        if r["node"] or r["policy"] != "review" or len(r["macs"]) != 1 or r.get("report_review") or r.get("conflict"):
            continue
        mac = r["macs"][0]
        owners = near.get((mac[:14], int(mac[15:], 16)), set()) | tails.get(mac[3:], set())
        if int(mac[:2], 16) & 2 == 0 and len(owners) == 1:
            r["suggested_owner"] = next(iter(owners))


def as_association(request: Mapping[str, Any]) -> Mapping[str, Any]:
    """Read a device attached to equipment as the association it is, whichever window asks.

    A probable interface and a device compared with a record are attached by naming their owner.
    A device joins equipment in one way only: the equipment takes its addresses and keeps all it
    has, whether Home Assistant holds a device for the newcomer or an agent, a Wi-Fi listener or
    the neighbour table alone saw it.
    """
    if request.get("report_action") != "attach":
        return request
    if not request["owner"]:
        raise ValueError("invalid_association")
    return {"key": request["key"], "token": request["token"], "target": request["owner"], "policy": "observe", "publish": []}


def _report_decision(entry: ConfigEntry, current: Mapping[str, Any], item: dict[str, Any],
                     request: Mapping[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Confirm, reject or clear one secondary report, against the inventory just read."""
    action = request["report_action"]
    owner = request["owner"]
    saved = item.get("report_review")
    if saved and saved["owner"] == owner:
        allowed = action in ("clear", "reject", "confirm")
    else:
        view = presentation(current, include_optional=True)
        allowed = action in ("confirm", "reject") and any(
            r["node"] == owner and any(report["key"] == item["key"] for report in r["reports"])
            for r in view["rows"]
        )
    if not allowed or not item["device"] or item["node"]:
        raise ValueError("invalid_association")
    options = dict(entry.options)
    reviews = dict(options.get(REPORT_REVIEWS, {}))
    if action == "clear":
        reviews.pop(item["key"], None)
    else:
        reviews[item["key"]] = {"owner": owner, "status": "confirmed" if action == "confirm" else "rejected"}
    options[REPORT_REVIEWS] = reviews
    return entry.data.get("nodes", []), options


def _check_target(item: Mapping[str, Any], rows: Mapping[str, Mapping[str, Any]], target: str | None) -> None:
    """Refuse an association with another record unless it is one of the equipment in the tree."""
    if target and target != item["node"]:
        other = rows.get(target)
        if not other or not other["node"] or other["policy"] == "ignore" or item["node"]:
            raise ValueError("invalid_association")
    # A shared MAC with several owners is resolved only on the record that already holds the device.
    if item["conflict"] and (target != item["node"] or not item["device"]):
        raise ValueError("invalid_association")


def adopt_router_tracker(hass: HomeAssistant, records: Collection[Mapping[str, Any]], record: dict[str, Any],
                         reported: str | None = None) -> bool:
    """Declare a record's adopted tracker as its router tracker, so the client joins its router's network.

    ``reported`` is the tracker of another report of the same device, used when the record
    adopted none.

    Nothing changes for a record that already declares a router tracker or a place in the
    tree, or when the reporting router cannot be told apart. No link is declared: a router
    says "wired" of every client that comes through one of its ports, those on Wi-Fi under an
    access point outside its mesh included. What it reports stays a reading (see
    ``model/link_detection.py``), which a radio that hears the client corrects.
    """
    tracker = record.get("inventory_tracker") or reported
    if not tracker or record.get("router_tracker") or record.get("parent_id") or record.get("is_root"):
        return False
    router = tracker_router(hass, records, tracker, record.get("node_id"))
    if router is None:
        return False
    record["router_tracker"] = tracker
    record["tracker_router_id"] = router
    return True


def listed_tracker(hass: HomeAssistant, records: Collection[Mapping[str, Any]], record: Mapping[str, Any],
                   trackers: Collection[str], routers: Mapping[str, set[str]]) -> dict[str, str]:
    """The router tracker to declare on a client that has none, from the trackers read for it.

    ``trackers`` are those of the client and of its attached reports, ``routers`` what
    ``routers_by_entry`` read of the records. One is declared when it is the only one a router of
    the topology provides, on the network the record is declared on if it names one. A scan of
    the network, an access point that lists the clients of the whole network and a Wi-Fi
    listener are no router of the topology, and a tracker another record declares is that
    record's.
    """
    if (record.get("router_tracker") or record.get("parent_id") or record.get("is_root")
            or record.get("node_type") in INFRASTRUCTURE_TYPES or tracking(record) == "ignore"):
        return {}
    registry, found = er.async_get(hass), {}
    for tracker in trackers:
        entity = registry.async_get(tracker)
        if entity is None or entity.disabled_by or not follows_connection(entity, hass.states.get(tracker)):
            continue
        if router := tracker_router(hass, records, tracker, record.get("node_id"), routers):
            found[tracker] = router
    if len(found) != 1:
        return {}
    tracker, router = next(iter(found.items()))
    if record.get("assigned_router_id") not in (None, router) or any(
            other.get("router_tracker") == tracker for other in records):
        return {}
    return {"router_tracker": tracker, "tracker_router_id": router}


def fill_from_evidence(hass: HomeAssistant, entry: ConfigEntry, item: Mapping[str, Any], record: dict[str, Any]) -> None:
    """Complete a record from its inventory evidence without overwriting what it already declares."""
    if item["device"]:
        record["device_id"] = item["device"]
        if not record.get("state_entity"):
            for k, v in suggested_sources(hass, item["device"], entry.options.get(DISABLED_SOURCES, ())).items():
                record.setdefault(k, v)
        # A Wi-Fi listener's tracker belongs to the listener, never to the client's device:
        # it is read with the attached reports and is not adopted.
        registry = er.async_get(hass)
        found = {tracker: registry.async_get(tracker) for tracker in item["trackers"]}
        others = [tracker for tracker, entity in found.items() if not is_listener_tracker(entity)]
        # The tracker a record adopts is one of its own device; the single one of another
        # report still tells the router that lists the client.
        reports = {report["device"] for report in item.get("reports", ()) if report["device"]} - {item["device"]}
        own = [tracker for tracker in others if getattr(found[tracker], "device_id", None) not in reports]
        if len(own or others) == 1 and not record.get("inventory_tracker"):
            tracker = (own or others)[0]
            state = hass.states.get(tracker)
            if state and state.attributes.get("source_type") == "router":
                if own:
                    record["inventory_tracker"] = tracker
                adopt_router_tracker(hass, entry.data.get("nodes", ()), record, tracker)
    if item["macs"] and not item["conflict"]:
        record["mac_addresses"] = item["macs"]
    if not item["ip_conflict"] and not record.get("ip") and len(item["ips"]) == 1:
        record["ip"] = item["ips"][0]
    if (router := item.get("network_router")) and router != record.get("node_id") and not any(
            record.get(field) for field in ("parent_id", "assigned_router_id", "router_tracker", "is_root")):
        # An agent found the device on another network than Home Assistant's: the record says on which one.
        record["assigned_router_id"] = router


def decision(hass: HomeAssistant, entry: ConfigEntry, request: Mapping[str, Any], neighbors: Sequence[Any] | None = ()
             ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Build and validate a change against a freshly read inventory."""
    current = preview(hass, entry, neighbors)
    if current["token"] != request["token"]:
        raise ValueError("inventory_changed")
    rows = {r["key"]: r for r in current["rows"]}
    item = rows.get(request["key"])
    if not item:
        raise ValueError("inventory_changed")
    if "report_action" in request:
        return _report_decision(entry, current, item, request)
    if main := item.get("same_as"):
        # One of the reports of a new device: the answer is for the device.
        item = rows[main]
    if reports := [row for row in rows.values() if row.get("same_as") == item["key"]]:
        item = {**item, "reports": reports}
        _gathered(item)
    target = request.get("target") or item["node"]
    if review := item.get("report_review"):
        if review["status"] == "confirmed" or target == review["owner"]:
            raise ValueError("invalid_association")
    records = {r["node_id"]: r for r in entry.data.get("nodes", [])}
    _check_target(item, rows, target)
    policy = request["policy"]
    uid = target or str(uuid4())
    record = dict(records.get(uid, {"node_id": uid, "name": item["name"][:120]}))
    roles = sorted(set(request["publish"]))
    if "presence" in roles and item["trackers"]:
        raise ValueError("existing_tracker")
    if target and target != item["node"]:
        return _associated(hass, entry, item, records, record, roles)
    fill_from_evidence(hass, entry, item, record)
    if policy == "ignore" and still_referenced(entry.data.get("observer_node_id"), records, [uid]):
        raise ValueError("inventory_in_use")
    record = edited_record(record, {"tracking": policy})
    record["inventory_entities"] = roles
    records[uid] = NODE(record)
    if len(records) > MAX_NODES:
        raise ValueError("invalid_topology")
    return keyed(list(records.values())), _settled_options(entry, item)


def _settled_options(entry: ConfigEntry, item: Mapping[str, Any]) -> dict[str, Any]:
    """The options once a device joined the tree: no review of it is left, nor its exclusion of an earlier version."""
    options = dict(entry.options)
    if item["key"] in options.get(REPORT_REVIEWS, {}):
        options[REPORT_REVIEWS] = {k: v for k, v in options[REPORT_REVIEWS].items() if k != item["key"]}
    if item["device"] in options.get(EXCLUDED_DEVICES, ()):
        options[EXCLUDED_DEVICES] = [v for v in options[EXCLUDED_DEVICES] if v != item["device"]]
    return options


def _associated(hass: HomeAssistant, entry: ConfigEntry, item: Mapping[str, Any], records: dict[str, dict[str, Any]],
                record: dict[str, Any], roles: Collection[str]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Join a new device to configured equipment, which takes its MAC addresses and keeps all it has.

    The equipment keeps its tracking, its published entities, its Home Assistant device and its
    sources; it only gains what it lacks, and the entities the request publishes. The device of
    the new row then becomes a report of the equipment, and so do the other reports of the same
    device, by their addresses.
    """
    kept = {**record}
    if not record.get("device_id"):
        fill_from_evidence(hass, entry, item, record)
    record["mac_addresses"] = sorted({*kept.get("mac_addresses", ()), *item["macs"]})
    if roles:
        record["inventory_entities"] = sorted({*kept.get("inventory_entities", ()), *roles})
    options = _settled_options(entry, item)
    if item["device"] and record.get("device_id") != item["device"]:
        options[REPORT_REVIEWS] = {**options.get(REPORT_REVIEWS, {}), item["key"]: {"owner": record["node_id"], "status": "confirmed"}}
    records[record["node_id"]] = NODE(record)
    return keyed(list(records.values())), options
