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
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import timedelta
from functools import partial
from ipaddress import IPv4Interface, IPv4Network
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import ADDRESS_SWEEP, ADDRESS_SWEEP_MINUTES, SUPERVISION_DEFAULTS, SUPERVISION_RANGES, VIRTUAL_NEIGHBORS
from .event import journal_committed, record_change
from .models import named_by_mac
from .network_info import vendors
from .network_inventory import NETWORK, arp_neighbors, presentation, preview, readable
from .provider_settings import DISABLED_SOURCES
from .transfer import NODE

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


def address_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """The private store of observed addresses and identities of one entry."""
    return Store(hass, 1, f"ha_network_center.{entry_id}.addresses", private=True)


def sweep_targets(adapters: Iterable[Mapping[str, Any]]) -> tuple[list[str], str]:
    """The addresses a sweep resolves, and why there are none when the list is empty.

    Only the private IPv4 networks an enabled adapter of the host is directly attached to
    count; container networks and the host's own addresses are left out.
    """
    networks = set()
    own = set()
    for adapter in adapters:
        if not adapter.get("enabled") or _CONTAINER_ADAPTER.fullmatch(str(adapter.get("name", ""))):
            continue
        for address in adapter.get("ipv4") or ():
            try:
                interface = IPv4Interface(f"{address['address']}/{address['network_prefix']}")
            except (KeyError, ValueError):
                continue
            if any(interface.ip in block for block in _PRIVATE_BLOCKS):
                own.add(interface.ip)
                networks.add(interface.network)
    if not networks:
        return [], "no_network"
    if sum(max(network.num_addresses - 2, 0) for network in networks) > SWEEP_LIMIT:
        return [], "too_large"
    return sorted({str(host) for network in networks for host in network.hosts() if host not in own},
                  key=lambda value: tuple(map(int, value.split(".")))), "ok"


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
        # reported manufacturer and model with their source, and the reported host name.
        self.nodes: dict[str, dict[str, Any]] = {}
        # Journal records saved with the state and replayed until the Recorder holds them.
        self.pending: list[dict[str, Any]] = []
        # What the last sweep covered, published only when it changes.
        self.sweep: dict[str, Any] = {"state": "off", "addresses": 0}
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
                            and item.get("kind") in ("ip_changed", "identity_updated")
                            and all(isinstance(item.get(k), str) for k in ("key", "name", "occurred_at"))
                            and isinstance(item.get("sources"), list)]

    def period(self) -> int:
        low, high = SUPERVISION_RANGES[ADDRESS_SWEEP_MINUTES]
        value = self.entry.options.get(ADDRESS_SWEEP_MINUTES, SUPERVISION_DEFAULTS[ADDRESS_SWEEP_MINUTES])
        valid = isinstance(value, int) and not isinstance(value, bool) and low <= value <= high
        return value if valid else SUPERVISION_DEFAULTS[ADDRESS_SWEEP_MINUTES]

    def configure(self) -> None:
        """Start the schedule, or restart it when its period changed."""
        if self.closed:
            return
        minutes = self.period()
        if not self.entry.options.get(ADDRESS_SWEEP) and self.sweep["state"] != "off":
            self._publish_sweep({"state": "off", "addresses": 0})
        if minutes == self.minutes and self.unsubscribe:
            return
        first = self.unsubscribe is None
        if self.unsubscribe:
            self.unsubscribe()
        self.minutes = minutes
        self.unsubscribe = async_track_time_interval(self.hass, self.tick, timedelta(minutes=minutes))
        if first:
            self.cancel_start = async_at_started(self.hass, self.tick)
        _LOGGER.debug("Address reading scheduled: period_minutes=%d, sweep=%s", minutes,
                      bool(self.entry.options.get(ADDRESS_SWEEP)))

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

    async def _sweep(self) -> None:
        """Resolve the addresses of the host's own networks, when the sweep is on."""
        if not self.entry.options.get(ADDRESS_SWEEP):
            self._publish_sweep({"state": "off", "addresses": 0})
            return
        if "arp" in self.entry.options.get(DISABLED_SOURCES, ()) or "network" not in self.hass.config.components:
            # Without the ARP reader a sweep would have no effect to read.
            self._publish_sweep({"state": "unavailable", "addresses": 0})
            return
        from homeassistant.components import network

        targets, state = sweep_targets(await network.async_get_adapters(self.hass))
        if targets:
            sent = await resolve_addresses(targets)
            _LOGGER.debug("Address sweep finished: addresses=%d, sent=%d", len(targets), sent)
        self._publish_sweep({"state": state, "addresses": len(targets)})

    async def run(self) -> None:
        """One reading: sweep if asked to, read the evidence, write the changes."""
        async with self.lock:
            if self.closed:
                return
            await self._sweep()
            disabled = self.entry.options.get(DISABLED_SOURCES, ())
            neighbors: Sequence[Any] | None = () if "arp" in disabled else await self.hass.async_add_executor_job(partial(
                arp_neighbors, include_virtual=self.entry.options.get(VIRTUAL_NEIGHBORS, False)))
            runtime = getattr(self.entry, "runtime_data", None)
            if self.closed or runtime is None:
                return
            rows = presentation(preview(self.hass, self.entry, neighbors), include_optional=True)["rows"]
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
            if refresh:
                runtime.request_refresh(None)
            if self.failed:
                _LOGGER.info("Address reading recovered")
            self.failed = False
        await self.flush_pending()

    def _apply(self, rows: Sequence[Mapping[str, Any]], makers: Mapping[str, str], now: float, stamp: str) -> bool:
        """Write the followed addresses and MACs, update the observed state and stage the Journal lines.

        Nothing is awaited between reading the records and writing them, so an edit made
        meanwhile is never undone. Returns whether the panel needs a refresh that the write
        did not already cause.
        """
        from .coordinator import parse_nodes

        runtime = self.entry.runtime_data
        records = {record["node_id"]: record for record in self.entry.data.get("nodes", [])}
        wanted = followed_addresses(rows, records)
        nodes = {key: dict(value) for key, value in self.nodes.items() if key in records}
        batch: list[dict[str, Any]] = []
        changed: dict[str, dict[str, Any]] = defaultdict(dict)
        for row in rows:
            key = row.get("node")
            if not isinstance(key, str) or key not in records:
                continue
            record = records[key]
            state = nodes.setdefault(key, {})
            macs = sorted(row["macs"])
            if macs and not row.get("conflict") and set(macs) > set(record.get("mac_addresses", ())):
                changed[key]["mac_addresses"] = macs
            if key in wanted:
                ip, _, sources = wanted[key]
                before = record.get("ip")
                if before != ip:
                    changed[key]["ip"] = ip
                    if before:
                        batch.append({"kind": "ip_changed", "change_id": uuid4().hex, "occurred_at": stamp, "key": key,
                                      "name": record["name"], "node": key, "device": record.get("device_id"),
                                      "before": before, "after": ip, "sources": list(sources)})
                state.update(ip=ip, ip_source=sources[0] if sources else None, ip_at=now)
            identity = reported_identity(self.hass, row, record)
            if "manufacturer" not in identity and key in makers:
                identity["manufacturer"] = {"value": makers[key], "source": "oui"}
            previous = {field: state[field] for field in IDENTITY_FIELDS if isinstance(state.get(field), dict)}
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
        if changed:
            stored = [NODE({**record, **changed[record["node_id"]]}) if record["node_id"] in changed else record
                      for record in self.entry.data.get("nodes", [])]
            topology = parse_nodes(stored)
            self.hass.config_entries.async_update_entry(self.entry, data={**self.entry.data, "nodes": stored})
            runtime.update_topology(topology, runtime.observer_id)
            _LOGGER.info("Followed equipment addresses: records=%d, address_changes=%d", len(changed),
                         sum(item["kind"] == "ip_changed" for item in batch))
        # The time of the last observation moves at every reading; what the panel shows does not.
        def shown(states: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
            return {key: {field: value for field, value in state.items() if field != "ip_at"} for key, state in states.items()}

        differs = shown(self.nodes) != shown(nodes)
        self.nodes = nodes
        self.pending = [*self.pending, *batch]
        if batch:
            _LOGGER.info("Recorded address and identity changes: count=%d", len(batch))
        return differs and not changed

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
