"""Follow the address and hardware identity of each configured equipment.

The MAC address identifies an equipment; its IPv4 address is whatever the sources report
for that MAC, and the record follows it. Every few minutes this module reads the same
evidence as the inventory (router clients, DHCP leases, ARP neighbours, the address a
device states about itself), writes the address that changed into the record and keeps the
time it was last observed. It also keeps the most precise manufacturer and model a source
reports, and the host name seen for an equipment still named by its MAC address.

The optional address sweep makes equipment that no source reports resolvable: it sends one
empty datagram to each address of the host's own private IPv4 networks, which makes the
host's network stack resolve that address (ARP). The answers are then read from the same
ARP table as before. Nothing is sent outside those networks, and no port is opened.
"""

from __future__ import annotations

import asyncio
import logging
import re
import socket
from asyncio import Lock
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from datetime import timedelta
from functools import partial
from ipaddress import IPv4Interface, IPv4Network
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import probatio as vol
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .address_alerts import dependents, is_backbone, pending_reviews
from .address_plan import handed_out, sweep_scope
from .const import ADDRESS_SWEEP, ADDRESS_SWEEP_MINUTES, REVERSE_DNS, SUPERVISION_DEFAULTS, SUPERVISION_RANGES, VIRTUAL_NEIGHBORS
from .event import journal_committed, record_change
from .thresholds import ADDRESS_GAP_HOURS, BACKBONE_REVIEW_DAYS, STALE_IGNORED_DAYS, THRESHOLDS
from .thresholds import resolve as resolve_thresholds
from .equipment_edits import tracking
from .models import named_by_mac
from .network_info import vendors
from .network_inventory import NETWORK, arp_neighbors, presentation, preview, readable
from .provider_settings import DISABLED_SOURCES
from .reverse_dns import RETRY_SECONDS, is_private, private_resolver, reverse_names
from .transfer import NODE
from .wifi_networks import completed_radios

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


_LOGGER = logging.getLogger(__name__)
# Addresses resolved by one sweep at most: beyond a /23 the host's neighbour table could
# overflow, so a larger network is left to the passive sources.
SWEEP_LIMIT = 510
# The discard service: the datagram only has to leave the host for the address to be resolved.
SWEEP_PORT = 9
# The private address blocks of RFC 1918: a sweep never leaves them.
_PRIVATE_BLOCKS = tuple(IPv4Network(block) for block in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
_CONTAINER_ADAPTER = re.compile(r"(?:lo|hassio|docker[0-9]+|br-[a-fA-F0-9]{12}|veth[a-fA-F0-9]+)")
IDENTITY_FIELDS = ("manufacturer", "model")
# The fields of the observed state that move at every reading without changing what the panel shows.
_READING_TIMES = frozenset({"ip_at", "seen_at"})
JOURNAL_KINDS = ("ip_changed", "identity_updated", "bssid_learned", "entities_withdrawn")
# The optional entities that only a Wi-Fi client can fill.
WIFI_ENTITIES = ("band", "access_point")


def identity_precision(source: Any) -> int:
    """How precisely a source names a manufacturer or a model: the registry, then a report, then a MAC prefix."""
    return 0 if source == "registry" else 2 if source == "oui" else 1


def kept_identity(identity: Mapping[str, dict[str, str]], previous: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, str]]:
    """What a reading may replace of the identity read before.

    A source that stops reporting takes nothing back: the last identity a more precise source
    gave is kept, and a vaguer one never replaces it.
    """
    return {field: value for field, value in identity.items() if field not in previous
            or identity_precision(value["source"]) <= identity_precision(previous[field].get("source"))}


def address_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """The private store of observed addresses and identities of one entry."""
    return Store(hass, 1, f"ha_network_center.{entry_id}.addresses", private=True)


def host_interfaces(adapters: Iterable[Mapping[str, Any]]) -> list[IPv4Interface]:
    """The IPv4 addresses of the host's enabled adapters, container networks left out."""
    interfaces = []
    for adapter in adapters:
        if not adapter.get("enabled") or _CONTAINER_ADAPTER.fullmatch(str(adapter.get("name", ""))):
            continue
        for address in adapter.get("ipv4") or ():
            try:
                interfaces.append(IPv4Interface(f"{address['address']}/{address['network_prefix']}"))
            except (KeyError, ValueError):
                continue
    return interfaces


def sweep_plan(adapters: Iterable[Mapping[str, Any]],
               scope: Mapping[IPv4Network, Sequence[Any] | int] | None = None) -> tuple[list[str], str, bool]:
    """The addresses a sweep resolves, why there are none when the list is empty, and whether declared ranges bound it.

    Only the private IPv4 networks an enabled adapter of the host is directly attached to
    count; container networks and the host's own addresses are left out. While those
    networks together hold no more addresses than the limit, every address is asked: a
    device nobody knows is then found wherever it sits. Beyond the limit, a network whose
    address ranges are declared (`scope`) is asked only those ranges and the addresses
    already known outside them, and the limit applies to what is asked; without declared
    ranges the networks are too large to sweep.
    """
    private = [interface for interface in host_interfaces(adapters)
               if any(interface.ip in block for block in _PRIVATE_BLOCKS)]
    own = {interface.ip for interface in private}
    networks = {interface.network for interface in private}
    if not networks:
        return [], "no_network", False
    limited = scope or {}
    whole = sum(max(network.num_addresses - 2, 0) for network in networks)
    bounded = whole > SWEEP_LIMIT and any(network in limited for network in networks)
    if bounded:
        asked = sum((found if isinstance(found := limited[network], int) else len(found)) if network in limited
                    else max(network.num_addresses - 2, 0) for network in networks)
    else:
        asked = whole
    if asked > SWEEP_LIMIT:
        return [], "too_large", False
    hosts: set[Any] = set()
    for network in networks:
        listed = limited.get(network) if bounded else None
        # A count alone is more than any sweep may ask: it was refused above.
        candidates = network.hosts() if listed is None else () if isinstance(listed, int) else listed
        hosts.update(host for host in candidates if host not in own and host in network)
    return sorted((str(host) for host in hosts), key=lambda value: tuple(map(int, value.split(".")))), "ok", bounded


def sweep_targets(adapters: Iterable[Mapping[str, Any]],
                  scope: Mapping[IPv4Network, Sequence[Any] | int] | None = None) -> tuple[list[str], str]:
    """The addresses a sweep resolves, and why there are none when the list is empty."""
    targets, state, _ = sweep_plan(adapters, scope)
    return targets, state


async def resolve_addresses(targets: Sequence[str]) -> int:
    """Make the host resolve each address: one empty datagram, sent in small bursts.

    Returns how many datagrams the network stack accepted. The answers are not read here:
    they land in the host's ARP table, which the inventory already reads.
    """
    sent = 0
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setblocking(False)
        for index, target in enumerate(targets):
            try:
                sock.sendto(b"", (target, SWEEP_PORT))
                sent += 1
            except OSError:
                # A full queue or an unreachable network: the next sweep tries again.
                pass
            if index % 32 == 31:
                await asyncio.sleep(0.05)
    # Leave the neighbours time to answer before the table is read.
    await asyncio.sleep(1.5)
    return sent


def _readings(row: Mapping[str, Any]) -> dict[str, tuple[int, list[str]]]:
    """Every address read for an equipment and its confirmed reports: how direct, and from which sources."""
    found: dict[str, tuple[int, list[str]]] = {}
    for source in (row, *row.get("reports", ())):
        for ip in source["ips"]:
            rank = source.get("ip_rank", {}).get(ip, NETWORK)
            names = source.get("ip_sources", {}).get(ip, [])
            if ip in found:
                rank = min(rank, found[ip][0])
                names = list(dict.fromkeys([*found[ip][1], *names]))
            found[ip] = (rank, list(names))
    return found


def _preferred(readings: Mapping[str, tuple[int, list[str]]], current: str | None) -> str | None:
    """The address the most direct sources agree on, or None while they name several."""
    if not readings:
        return None
    best = min(rank for rank, _ in readings.values())
    ips = [ip for ip, (rank, _) in readings.items() if rank == best]
    if len(ips) == 1:
        return ips[0]
    if current in ips:
        return current
    # Several interfaces answer: a router's client list names the one it routes to.
    routed = [ip for ip in ips if any(source not in ("dhcp", "arp") for source in readings[ip][1])]
    return routed[0] if len(routed) == 1 else None


def followed_addresses(rows: Iterable[Mapping[str, Any]], records: Mapping[str, Mapping[str, Any]]
                       ) -> dict[str, tuple[str, int, list[str]]]:
    """The address each configured equipment should carry now, with its directness and sources.

    An address two equipment claim goes to the one whose reading is the most direct; when
    the readings are equally direct nobody takes it.
    """
    wanted: dict[str, tuple[str, int, list[str]]] = {}
    for row in rows:
        key = row.get("node")
        if not key or key not in records or row["policy"] == "ignore":
            continue
        readings = _readings(row)
        if ip := _preferred(readings, records[key].get("ip")):
            wanted[key] = (ip, *readings[ip])
    claims = defaultdict(list)
    for key, (ip, rank, _) in wanted.items():
        claims[ip].append((rank, key))
    for claimants in claims.values():
        if len(claimants) > 1:
            best = min(rank for rank, _ in claimants)
            winners = [key for rank, key in claimants if rank == best]
            for _, key in claimants:
                if len(winners) != 1 or key != winners[0]:
                    del wanted[key]
    return wanted


def reported_identity(hass: HomeAssistant, row: Mapping[str, Any], record: Mapping[str, Any]) -> dict[str, dict[str, str]]:
    """The manufacturer and model the most precise source gives, each with its source.

    The Home Assistant device linked to the record comes first, then the other registry
    reports of the equipment, then what a router or another integration says about it.
    """
    found: dict[str, dict[str, str]] = {}
    linked = dr.async_get(hass).async_get(record["device_id"]) if record.get("device_id") else None
    if isinstance(linked, dr.DeviceEntry) and not linked.disabled_by:
        for field in IDENTITY_FIELDS:
            if isinstance(value := getattr(linked, field, None), str) and value.strip():
                found[field] = {"value": readable(value.strip())[:160], "source": "registry"}
    facts = [fact for source in (row, *row.get("reports", ())) for fact in source.get("identity", ())]
    for fact in sorted(facts, key=lambda fact: fact["source"] != "registry"):
        if fact["field"] in IDENTITY_FIELDS and fact["field"] not in found:
            found[fact["field"]] = {"value": str(fact["value"])[:160], "source": fact["source"]}
    return found


def sweep_status(state: str, targets: Sequence[str], neighbors: Iterable[Any] | None,
                 rows: Iterable[Mapping[str, Any]], limited: bool = False) -> dict[str, Any]:
    """What one sweep covered: the addresses asked, those that answered, and the unknown devices among them.

    An address answered when the host's neighbour table holds it after the sweep. A device is
    unknown when its inventory record is neither configured nor ignored.
    """
    if state != "ok":
        return {"state": state, "addresses": 0}
    asked = set(targets)
    answered = {ip for _, ip in neighbors or () if ip in asked}
    unknown = sum(1 for row in rows if not row.get("node") and row["policy"] != "ignore" and answered & set(row["ips"]))
    # `limited`: declared address ranges bound what was asked.
    return {"state": "ok", "addresses": len(asked), "answered": len(answered), "unknown": unknown,
            **({"limited": True} if limited else {})}


def unknown_devices(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, str]]:
    """The devices the inventory sees at an address without a record of their own, configured or ignored.

    Only an address a network reading gives counts (a router's client list, a lease, a
    neighbour): what a device once stated about itself places nobody on the network now.
    """
    found = []
    for row in rows:
        if row.get("node") or row.get("policy") == "ignore":
            continue
        ranks = row.get("ip_rank", {})
        for address in row.get("ips", ()):
            if ranks.get(address, NETWORK) == NETWORK:
                found.append({"ip": str(address), "name": str(row.get("name") or "")})
    return sorted(found, key=lambda item: item["ip"])


def reported_hostname(row: Mapping[str, Any]) -> str | None:
    """The most recent host name a source reports for this equipment."""
    names = [fact for source in (row, *row.get("reports", ())) for fact in source.get("identity", ())
             if fact["field"] == "hostname" and not named_by_mac(str(fact["value"]))]
    if not names:
        return None
    return str(max(names, key=lambda fact: fact.get("at", 0))["value"]).strip()[:120] or None


class AddressMonitor:
    """Read the addresses on a schedule, sweep when asked to, and write what changed."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.store = address_store(hass, entry.entry_id)
        self.lock = Lock()
        # Per equipment UUID: the last address observed with its source and time, the
        # reported manufacturer and model with their source, the reported host name, when
        # a source last saw the equipment, and since when a source lists it without its address.
        self.nodes: dict[str, dict[str, Any]] = {}
        # Journal records saved with the state and replayed until the Recorder holds them.
        self.pending: list[dict[str, Any]] = []
        # What the last sweep covered, published only when it changes.
        self.sweep: dict[str, Any] = {"state": "off", "addresses": 0}
        # Whether the sweep was on at the last configuration: turning it on reads at once.
        self.sweep_on: bool | None = None
        # The IPv4 networks the host is directly attached to: an address outside them is
        # routed, and its MAC address cannot be read from here.
        self.networks: tuple[IPv4Network, ...] = ()
        # What the readings find beyond the addresses, published only when it changes.
        self.findings: dict[str, list[dict[str, Any]]] = {"address_gaps": [], "stale_ignored": [], "backbone_changes": [],
                                                         "dead_links": []}
        # What the reverse DNS probe does, the name server it asks and the counts of its last questions.
        self.reverse: dict[str, Any] = {"state": "off"}
        # The devices the last reading saw without a record, and how many readings were made: the address plan reads both.
        self.unknown: list[dict[str, str]] = []
        self.readings = 0
        self.sweep_limited = False
        self.resolver: str | None = None
        self.reverse_counts: tuple[int, int] | None = None
        self.reverse_on: bool | None = None
        self.minutes: int | None = None
        self.unsubscribe: Callable[[], None] | None = None
        self.cancel_start: Callable[[], None] | None = None
        self.closed = False
        self.failed = False

    async def restore(self) -> None:
        data = await self.store.async_load()
        if not isinstance(data, dict):
            return
        nodes = data.get("nodes")
        if isinstance(nodes, dict):
            self.nodes = {key: value for key, value in nodes.items() if isinstance(key, str) and isinstance(value, dict)}
        pending = data.get("pending")
        if isinstance(pending, list):
            self.pending = [item for item in pending if isinstance(item, dict) and isinstance(item.get("change_id"), str)
                            and item.get("kind") in JOURNAL_KINDS
                            and all(isinstance(item.get(k), str) for k in ("key", "name", "occurred_at"))
                            and isinstance(item.get("sources"), list)]

    @property
    def limits(self) -> dict[str, float]:
        """The thresholds in force (Configuration › Thresholds), read at each address reading."""
        return resolve_thresholds(self.entry.options.get(THRESHOLDS))

    def period(self) -> int:
        low, high = SUPERVISION_RANGES[ADDRESS_SWEEP_MINUTES]
        value = self.entry.options.get(ADDRESS_SWEEP_MINUTES, SUPERVISION_DEFAULTS[ADDRESS_SWEEP_MINUTES])
        valid = isinstance(value, int) and not isinstance(value, bool) and low <= value <= high
        return value if valid else SUPERVISION_DEFAULTS[ADDRESS_SWEEP_MINUTES]

    def configure(self) -> None:
        """Start the schedule, or restart it when its period changed.

        Turning the sweep or the reverse DNS probe on, or changing the period, reads the
        addresses at once: the panel then says what they cover without waiting for the next period.
        """
        if self.closed:
            return
        minutes = self.period()
        enabled = bool(self.entry.options.get(ADDRESS_SWEEP))
        asks_names = bool(self.entry.options.get(REVERSE_DNS))
        # Turning either probe on reads the addresses at once.
        turned_on = (enabled and self.sweep_on is False) or (asks_names and self.reverse_on is False)
        self.sweep_on, self.reverse_on = enabled, asks_names
        if not enabled and self.sweep["state"] != "off":
            self._publish_sweep({"state": "off", "addresses": 0})
        first = self.unsubscribe is None
        rescheduled = first or minutes != self.minutes
        if rescheduled:
            if self.unsubscribe:
                self.unsubscribe()
            self.minutes = minutes
            self.unsubscribe = async_track_time_interval(self.hass, self.tick, timedelta(minutes=minutes))
            if first:
                self.cancel_start = async_at_started(self.hass, self.tick)
            _LOGGER.debug("Address reading scheduled: period_minutes=%d, sweep=%s", minutes, enabled)
        if turned_on or (rescheduled and not first):
            _LOGGER.debug("Address reading started at once: probe_turned_on=%s, period_changed=%s",
                          turned_on, rescheduled and not first)
            self.entry.async_create_background_task(self.hass, self.tick(), "ha_network_center address reading")

    def stop(self) -> None:
        self.closed = True
        for cancel in (self.unsubscribe, self.cancel_start):
            if cancel:
                cancel()
        self.unsubscribe = self.cancel_start = None

    async def close(self) -> None:
        self.stop()
        async with self.lock:
            pass

    async def tick(self, _: Any = None) -> None:
        if self.closed:
            return
        try:
            await self.run()
        except Exception as err:  # noqa: BLE001 - the next scheduled reading tries again
            if not self.failed:
                _LOGGER.warning("Address reading failed: error=%s", type(err).__name__)
            self.failed = True

    def _publish_sweep(self, status: dict[str, Any]) -> None:
        if status == self.sweep:
            return
        if status["state"] != self.sweep["state"]:
            level = logging.WARNING if status["state"] in ("too_large", "unavailable") else logging.INFO
            _LOGGER.log(level, "Address sweep changed: state=%s, addresses=%d", status["state"], status["addresses"])
        self.sweep = status
        runtime = getattr(self.entry, "runtime_data", None)
        if runtime is not None:
            runtime.publish_address_sweep(status)

    async def _sweep(self) -> tuple[list[str], str]:
        """Resolve the addresses of the host's own networks, when the sweep is on.

        Returns the addresses asked and the state of the sweep. The host's networks are
        read whether the sweep is on or not.
        """
        adapters = None
        if "network" in self.hass.config.components:
            from homeassistant.components import network

            adapters = await network.async_get_adapters(self.hass)
            self.networks = tuple(sorted({interface.network for interface in host_interfaces(adapters)},
                                         key=lambda item: (int(item.network_address), item.prefixlen)))
        self.sweep_limited = False
        if not self.entry.options.get(ADDRESS_SWEEP):
            return [], "off"
        if "arp" in self.entry.options.get(DISABLED_SOURCES, ()) or adapters is None:
            # Without the ARP reader a sweep would have no effect to read.
            return [], "unavailable"
        records = self.entry.data.get("nodes", [])
        known = [*(record["ip"] for record in records if record.get("ip")), *(device["ip"] for device in self.unknown)]
        targets, state, self.sweep_limited = sweep_plan(adapters, sweep_scope(records, self.networks, known))
        if targets:
            sent = await resolve_addresses(targets)
            _LOGGER.debug("Address sweep finished: addresses=%d, sent=%d", len(targets), sent)
        return targets, state

    async def run(self) -> None:
        """One reading: sweep if asked to, read the evidence, write the changes."""
        async with self.lock:
            if self.closed:
                return
            targets, state = await self._sweep()
            disabled = self.entry.options.get(DISABLED_SOURCES, ())
            neighbors: Sequence[Any] | None = () if "arp" in disabled else await self.hass.async_add_executor_job(partial(
                arp_neighbors, include_virtual=self.entry.options.get(VIRTUAL_NEIGHBORS, False)))
            runtime = getattr(self.entry, "runtime_data", None)
            if self.closed or runtime is None:
                return
            rows = presentation(preview(self.hass, self.entry, neighbors), include_optional=True)["rows"]
            self._publish_sweep(sweep_status(state, targets, neighbors, rows, self.sweep_limited))
            self.unknown = unknown_devices(rows)
            self.readings += 1
            # The vendor of a MAC prefix is read from a file: look it up before the records
            # are touched, so that reading and writing them happen in one step.
            makers: dict[str, str] = {}
            if "oui" not in disabled:
                for row in rows:
                    if row.get("node") and len(found := await vendors(row["macs"])) == 1:
                        makers[row["node"]] = readable(found[0])[:160]
            if self.closed or self.entry.runtime_data is not runtime:
                return
            if runtime.import_lock.locked():
                # An import or a form is changing the records: the next reading follows them.
                _LOGGER.debug("Address reading postponed: the configuration is being changed")
                return
            now = dt_util.utcnow()
            refresh = self._apply(rows, makers, now.timestamp(), now.isoformat())
            await self.store.async_save(self.payload())
            if await self._ask_names(now.timestamp()):
                await self.store.async_save(self.payload())
                refresh = True
            if refresh:
                runtime.request_refresh(None)
            if self.failed:
                _LOGGER.info("Address reading recovered")
            self.failed = False
        await self.flush_pending()

    async def _name_server(self) -> str | None:
        """The private name server the network gave the host: a DHCP name server, else the gateway."""
        if "network_manager" in self.entry.options.get(DISABLED_SOURCES, ()):
            return None
        from .infrastructure import host_network

        host = await host_network(name_servers=True)
        return private_resolver([*host.get("name_servers", ()), host.get("gateway")], self.networks)

    async def _ask_names(self, now: float) -> bool:
        """Ask the network's name server for the name of equipment known only by its MAC address.

        Only while the probe is on, for records still named by their MAC address that no
        source names, at a private address already observed, once a day each. Returns
        whether a proposed name appeared or went away.
        """
        records = {record["node_id"]: record for record in self.entry.data.get("nodes", [])}
        changed = False
        if not self.entry.options.get(REVERSE_DNS):
            for state in self.nodes.values():
                # Turned off, the probe keeps nothing: its names are no longer proposed.
                changed |= state.pop("reverse_name", None) is not None
                state.pop("reverse_at", None)
            self.resolver, self.reverse_counts = None, None
            self._publish_reverse("off")
            return changed
        waiting = []
        for key, state in self.nodes.items():
            record = records.get(key)
            if (record is None or tracking(record) == "ignore" or not named_by_mac(record["name"])
                    or state.get("hostname")):
                # Named by the administrator or by a source: the probe has nothing to add.
                changed |= state.pop("reverse_name", None) is not None
                continue
            address = record.get("ip")
            asked_at = state.get("reverse_at")
            if address and is_private(address) and (asked_at is None or now - asked_at >= RETRY_SECONDS):
                waiting.append((key, address))
        if waiting or self.reverse["state"] == "off":
            # The name server is looked up when there is a question to ask, and once when the probe is turned on.
            self.resolver = await self._name_server()
        if self.resolver is None:
            self._publish_reverse("unavailable")
            return changed
        found, asked = await reverse_names(self.resolver, waiting)
        for key, name in found.items():
            state = self.nodes[key]
            state["reverse_at"] = now
            changed |= name != state.get("reverse_name")
            if name:
                state["reverse_name"] = name
            else:
                state.pop("reverse_name", None)
        if asked:
            self.reverse_counts = (asked, sum(1 for name in found.values() if name))
            _LOGGER.info("Reverse DNS asked: questions=%d, names=%d, waiting=%d", asked, self.reverse_counts[1],
                         len(waiting) - asked)
        self._publish_reverse("ok")
        return changed

    def _publish_reverse(self, state: str) -> None:
        """Publish what the probe does: its state, the names it proposes and the counts of its last questions."""
        status: dict[str, Any] = {"state": state}
        if state == "ok":
            status["proposed"] = sum(1 for node in self.nodes.values() if node.get("reverse_name"))
            if self.reverse_counts:
                status["asked"], status["named"] = self.reverse_counts
        if status == self.reverse:
            return
        self.reverse = status
        runtime = getattr(self.entry, "runtime_data", None)
        if runtime is not None:
            runtime.publish_reverse_dns(status)

    def _apply(self, rows: Sequence[Mapping[str, Any]], makers: Mapping[str, str], now: float, stamp: str) -> bool:
        """Write the followed addresses and MACs, update the observed state and stage the Journal lines.

        Nothing is awaited between reading the records and writing them, so an edit made
        meanwhile is never undone. Returns whether the panel needs a refresh that the write
        did not already cause.
        """
        runtime = self.entry.runtime_data
        records = {record["node_id"]: record for record in self.entry.data.get("nodes", [])}
        wanted = followed_addresses(rows, records)
        nodes = {key: dict(value) for key, value in self.nodes.items() if key in records}
        batch: list[dict[str, Any]] = []
        changed: dict[str, dict[str, Any]] = defaultdict(dict)
        carried = dependents(records)
        for state in nodes.values():
            # A backbone change nobody acknowledged leaves the review list after a week.
            if isinstance(change := state.get("backbone_change"), dict) and now - change.get("at", 0) >= self.limits[BACKBONE_REVIEW_DAYS] * 86400:
                del state["backbone_change"]
        for row in rows:
            key = row.get("node")
            if not isinstance(key, str) or key not in records:
                continue
            record = records[key]
            state = nodes.setdefault(key, {})
            if "fixed_change" in state and record.get("ip_assignment") not in ("reserved", "static"):
                # Declared dynamic again, the address is free to change.
                del state["fixed_change"]
            self._note_presence(state, row, now)
            macs = sorted(row["macs"])
            if macs and not row.get("conflict") and set(macs) > set(record.get("mac_addresses", ())):
                changed[key]["mac_addresses"] = macs
            if key in wanted:
                ip, _, sources = wanted[key]
                before = record.get("ip")
                if before != ip:
                    changed[key]["ip"] = ip
                    if before:
                        batch.append(self._address_change(record, state, before, ip, sources, carried, now, stamp))
                state.update(ip=ip, ip_source=sources[0] if sources else None, ip_at=now)
                state["gave"] = sorted({*state.get("gave", ()), *sources})
            identity = reported_identity(self.hass, row, record)
            if "manufacturer" not in identity and key in makers:
                identity["manufacturer"] = {"value": makers[key], "source": "oui"}
            previous = {field: state[field] for field in IDENTITY_FIELDS if isinstance(state.get(field), dict)}
            identity = kept_identity(identity, previous)
            state.update(identity)
            old = " ".join(previous[field]["value"] for field in IDENTITY_FIELDS if field in previous)
            new = " ".join(state[field]["value"] for field in IDENTITY_FIELDS if isinstance(state.get(field), dict))
            # The first identity read is a starting point; a later, more precise one is told.
            if old and new != old:
                origin = [value["source"] for field, value in identity.items() if value != previous.get(field)]
                batch.append({"kind": "identity_updated", "change_id": uuid4().hex, "occurred_at": stamp, "key": key,
                              "name": record["name"], "node": key, "device": record.get("device_id"),
                              "before": old, "after": new, "sources": list(dict.fromkeys(origin))})
            if hostname := reported_hostname(row):
                state["hostname"] = hostname
        batch.extend(self._withdrawn(records, changed, runtime, stamp))
        learned = self._learned_radios(records, changed, stamp, getattr(runtime, "radio_fills", ()))
        if changed:
            topology, stored = self._written(changed)
            if topology is None and learned:
                # A learned BSSID that the graph refuses is left out; the addresses are still written.
                for key in list(changed):
                    changed[key].pop("wifi_radios", None)
                    if not changed[key]:
                        del changed[key]
                learned = []
                topology, stored = self._written(changed) if changed else (None, [])
            if topology is not None:
                batch.extend(learned)
                self.hass.config_entries.async_update_entry(self.entry, data={**self.entry.data, "nodes": stored})
                runtime.update_topology(topology, runtime.observer_id)
                _LOGGER.info("Followed equipment addresses: records=%d, address_changes=%d, learned_bssids=%d",
                             len(changed), sum(item["kind"] == "ip_changed" for item in batch), len(learned))
            else:
                changed.clear()
        # The time of the last observation moves at every reading; what the panel shows does not.
        def shown(states: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
            return {key: {field: value for field, value in state.items() if field not in _READING_TIMES}
                    for key, state in states.items()}

        differs = shown(self.nodes) != shown(nodes)
        self.nodes = nodes
        self.pending = [*self.pending, *batch]
        if batch:
            _LOGGER.info("Recorded address and identity changes: count=%d", len(batch))
        self._publish_findings(self._findings(records, now))
        return differs and not changed

    def _withdrawn(self, records: Mapping[str, Mapping[str, Any]], changed: dict[str, dict[str, Any]],
                   runtime: Any, stamp: str) -> list[dict[str, Any]]:
        """Withdraw the band and access point entities of equipment that cannot be on Wi-Fi.

        A switch, or an equipment behind a declared wired link, that no source sees or saw on
        Wi-Fi has nothing to measure there: its two entities would stay unknown for good.
        """
        rows = {row["node_id"]: row for row in getattr(runtime, "snapshot", {}).get("nodes", ())}
        lines = []
        for key, record in records.items():
            roles = [role for role in record.get("inventory_entities", ()) if role in WIFI_ENTITIES]
            row = rows.get(key)
            if (not roles or row is None or not (record.get("node_type") == "switch" or record.get("link") == "wired")
                    or row.get("reported_medium") == "wifi" or row.get("wifi_band_ghz") is not None
                    or row.get("observed_wifi_parent_id") or row.get("last_wifi_parent_id")):
                continue
            changed[key]["inventory_entities"] = [role for role in record["inventory_entities"] if role not in roles]
            lines.append({"kind": "entities_withdrawn", "change_id": uuid4().hex, "occurred_at": stamp, "key": key,
                          "name": record["name"], "node": key, "device": record.get("device_id"), "sources": [],
                          "facts": {"entities": roles}})
        if lines:
            _LOGGER.info("Withdrew Wi-Fi entities that had nothing to measure: records=%d", len(lines))
        return lines

    def _address_change(self, record: Mapping[str, Any], state: dict[str, Any], before: str, after: str,
                        sources: Sequence[str], carried: Mapping[str, int], now: float, stamp: str) -> dict[str, Any]:
        """The Journal line of a replaced address; on the backbone it is marked, kept to review and alerted."""
        key = record["node_id"]
        item = {"kind": "ip_changed", "change_id": uuid4().hex, "occurred_at": stamp, "key": key,
                "name": record["name"], "node": key, "device": record.get("device_id"),
                "before": before, "after": after, "sources": list(sources)}
        if is_backbone(record, carried):
            # Probes and bookmarks aim at a backbone address: its change is marked, kept to
            # review, and notified when the administrator asked for it.
            state["backbone_change"] = {"at": now, "before": before, "after": after}
            item["flags"] = ["backbone"]
            alert = getattr(self.entry.runtime_data, "alert_address_change", None)
            # A dynamic address inside a declared DHCP range can move again: the alert says how to fix it.
            movable = record.get("ip_assignment") not in ("reserved", "static") and handed_out(
                self.entry.data.get("nodes", []), after, self.networks)
            if alert and alert(key, record["name"], before, after, carried.get(key, 0), movable):
                item["flags"].append("alerted")
        if record.get("ip_assignment") in ("reserved", "static"):
            # An address declared fixed should not move: the change stays in the address plan
            # until it is acknowledged, or until the address comes back.
            first = state["fixed_change"]["before"] if isinstance(state.get("fixed_change"), dict) else before
            if first == after:
                state.pop("fixed_change", None)
            else:
                state["fixed_change"] = {"at": now, "before": first, "after": after}
        return item

    @staticmethod
    def _note_presence(state: dict[str, Any], row: Mapping[str, Any], now: float) -> None:
        """Keep when a source last saw the equipment, and since when one lists it without its address."""
        state.setdefault("known_since", now)
        gaps = row.get("address_gaps") or ()
        if gaps or any(rank == NETWORK for rank, _ in _readings(row).values()):
            state["seen_at"] = now
        if gaps:
            if not isinstance(state.get("gap"), dict) or state["gap"].get("source") not in gaps:
                state["gap"] = {"source": gaps[0], "since": now}
        else:
            state.pop("gap", None)

    def _learned_radios(self, records: Mapping[str, Mapping[str, Any]], changed: dict[str, dict[str, Any]], stamp: str,
                        fills: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
        """Complete the declared radios with the BSSIDs the clients report without ambiguity."""
        learned = []
        for fill in fills:
            key = fill["node_id"]
            record = records.get(key)
            if record is None:
                continue
            radios = completed_radios({**record, **changed.get(key, {})}, fill["ssid"], fill["bssid"], fill.get("band_ghz"))
            if radios is None:
                continue
            changed[key]["wifi_radios"] = radios
            learned.append({"kind": "bssid_learned", "change_id": uuid4().hex, "occurred_at": stamp, "key": key,
                            "name": record["name"], "node": key, "device": record.get("device_id"), "before": None,
                            "after": f"{fill['ssid']} · {fill['bssid']}",
                            "sources": [fill["entity"]] if fill.get("entity") else []})
        return learned

    def _written(self, changed: Mapping[str, Mapping[str, Any]]) -> tuple[Any, list[dict[str, Any]]]:
        """The records with their changes and the topology they describe, or None when the graph refuses them."""
        from .coordinator import parse_nodes

        stored = []
        try:
            for record in self.entry.data.get("nodes", []):
                change = changed.get(record["node_id"])
                if change is None:
                    stored.append(record)
                    continue
                # Radios described with their networks replace the two older lists.
                kept = {field: value for field, value in record.items()
                        if "wifi_radios" not in change or field not in ("radio_bssids", "broadcast_ssids")}
                stored.append(NODE({**kept, **change}))
            return parse_nodes(stored), stored
        except (ValueError, vol.Invalid):
            _LOGGER.debug("Address reading: the changed records were refused by the graph")
            return None, []

    def _findings(self, records: Mapping[str, Mapping[str, Any]], now: float) -> dict[str, list[dict[str, Any]]]:
        """Sources that list equipment without its address, and ignored records no source sees any more."""
        registry = dr.async_get(self.hass)
        limits = self.limits
        gaps: dict[str, dict[str, Any]] = {}
        stale = []
        for key, state in self.nodes.items():
            record = records.get(key)
            if record is None:
                continue
            ignored = tracking(record) == "ignore"
            gap = state.get("gap")
            if not ignored and isinstance(gap, dict) and now - gap.get("since", now) >= limits[ADDRESS_GAP_HOURS] * 3600:
                item = gaps.setdefault(gap["source"], {"source": gap["source"], "node_ids": [], "lost": 0})
                item["node_ids"].append(key)
                # The same source gave this equipment's address before.
                item["lost"] += gap["source"] in state.get("gave", ())
            last = state.get("seen_at") or state.get("known_since") or now
            if ignored and now - last >= limits[STALE_IGNORED_DAYS] * 86400:
                device = registry.async_get(record["device_id"]) if record.get("device_id") else None
                stale.append({"node_id": key, "name": record["name"], "seen_at": state.get("seen_at"),
                              # Home Assistant still lists the device: once removed here it would come back as new.
                              "listed": device is not None})
        return {"address_gaps": sorted(gaps.values(), key=lambda item: item["source"]),
                "stale_ignored": sorted(stale, key=lambda item: (item["name"].casefold(), item["node_id"])),
                "backbone_changes": pending_reviews(self.nodes, records, now, limits[BACKBONE_REVIEW_DAYS] * 86400),
                # Records linked to a Home Assistant device that no longer exists, when no single device replaces it.
                "dead_links": [{"node_id": key} for key, record in sorted(records.items(), key=lambda item: (
                    item[1]["name"].casefold(), item[0])) if record.get("device_id") and tracking(record) != "ignore"
                               and registry.async_get(record["device_id"]) is None]}

    def _publish_findings(self, findings: dict[str, list[dict[str, Any]]]) -> None:
        if findings == self.findings:
            return
        _LOGGER.debug("Address findings changed: gap_sources=%d, stale_ignored=%d, backbone_changes=%d",
                      len(findings["address_gaps"]), len(findings["stale_ignored"]), len(findings["backbone_changes"]))
        self.findings = findings
        runtime = getattr(self.entry, "runtime_data", None)
        if runtime is not None:
            runtime.publish_address_findings(findings)

    async def acknowledge_changes(self, node_ids: Collection[str]) -> int:
        """Take address changes out of review, at the administrator's word.

        One word covers both places a change is shown: the backbone addresses that changed
        (To do) and the addresses declared reserved or set on the equipment that changed
        all the same (the address plan). An equipment in both is acknowledged once.
        """
        async with self.lock:
            done = []
            for key in node_ids:
                state = self.nodes.get(key)
                if isinstance(state, dict) and (state.pop("backbone_change", None), state.pop("fixed_change", None)) != (None, None):
                    done.append(key)
            if done:
                self.readings += 1
                await self.store.async_save(self.payload())
                records = {record["node_id"]: record for record in self.entry.data.get("nodes", [])}
                self._publish_findings({**self.findings, "backbone_changes": pending_reviews(
                    self.nodes, records, dt_util.utcnow().timestamp(), self.limits[BACKBONE_REVIEW_DAYS] * 86400)})
                if (runtime := getattr(self.entry, "runtime_data", None)) is not None:
                    # The address plan is published with the snapshot.
                    runtime.request_refresh(None)
            return len(done)

    def payload(self) -> dict[str, Any]:
        return {"nodes": self.nodes, "pending": self.pending}

    async def flush_pending(self) -> None:
        """Write the saved Journal lines; a line leaves the store once the Recorder holds it."""
        if not (batch := list(self.pending)) or self.closed:
            return
        for item in batch:
            record_change(self.hass, self.entry.entry_id, **item)
        await journal_committed(self.hass)
        async with self.lock:
            recorded = {item["change_id"] for item in batch}
            self.pending = [item for item in self.pending if item["change_id"] not in recorded]
            await self.store.async_save(self.payload())
