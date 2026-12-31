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

The optional identification probes (mDNS, NetBIOS, SNMP; see ``identity_probes``) ask the
devices themselves for their name and identity, once a day at most each. Their names are
proposed; the manufacturer and model SNMP reads fill the identity at the lowest rank.
"""

from __future__ import annotations

import logging
from asyncio import Lock
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from datetime import timedelta
from ipaddress import IPv4Network
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import probatio as vol
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from ..const import (
    ADDRESS_SWEEP,
    ADDRESS_SWEEP_MINUTES,
    REVERSE_DNS,
    SUPERVISION_DEFAULTS,
    SUPERVISION_RANGES,
)
from ..inventory.discovery import routers_by_entry
from ..inventory.network_inventory import DEVICE, NETWORK, listed_tracker, neighbor_reader, presentation, preview
from ..model.access_point_names import tree_records, with_name
from ..model.address_plan import handed_out, sweep_scope
from ..model.reservations import Reservations, assignment
from ..model.document import NODE
from ..model.equipment_edits import tracking
from ..model.models import meaningful_hostname
from ..model.probe_schedule import due, interval_hours, next_cycle, start_hour
from ..model.thresholds import (
    ADDRESS_GAP_HOURS,
    ATTACHMENT_DAILY_LINES,
    ATTACHMENT_STABLE_MINUTES,
    BACKBONE_REVIEW_DAYS,
    STALE_IGNORED_DAYS,
    THRESHOLDS,
)
from ..model.thresholds import resolve as resolve_thresholds
from ..model.topology import parse_nodes
from ..probes.announced import names_a_device
from ..probes.dns_names import reverse_names
from ..probes.names import named_by_mac, readable
from ..probes.networks import is_private, private_resolver
from ..probes.sweep import resolve_addresses
from ..sources.host_network import isolated
from ..sources.network_info import NO_VENDOR, vendors
from ..sources.provider_settings import DISABLED_SOURCES
from ..sources.wifi_networks import completed_radios
from ..storage.journal import journal_committed, record_change
from ..storage.run_log import failure_line
from ..storage.store_writes import GroupedWrites
from ..storage.stored_records import decode_address_state, decode_list, decode_pending_change
from .address_alerts import dependents, is_backbone, pending_reviews
from .address_readings import (
    IDENTITY_FIELDS,
    address_readings,
    followed_addresses,
    held_change,
    kept_identity,
    may_tell,
    released_addresses,
    reported_hostname,
    reported_identity,
)
from .address_sweep import host_interfaces, sweep_plan, sweep_status, unknown_devices
from .identity_probes import proposed_name
from .probe_runner import Interruptible, ProbeRunner, probe_key
from .router_reservations import decode_reservations, read_reservations
from ..model.spans import span

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


_LOGGER = logging.getLogger(__name__)
# The fields of the observed state that move at every reading without changing what the panel shows.
_READING_TIMES = frozenset({"ip_at", "seen_at", "mac_seen"})
JOURNAL_KINDS = ("ip_changed", "identity_updated", "announced_name_changed", "bssid_learned", "access_point_identified",
                 "entities_withdrawn",
                 "discovery_failed", "interrogation_requested")
# The optional entities that only a Wi-Fi client can fill.
WIFI_ENTITIES = ("band", "access_point")


def _lasting(data: Mapping[str, Any]) -> dict[str, Any]:
    """What matters in the store: all of it but the reading times, which a reading moves without changing anything.

    The time an address was last observed and the time a source last saw the equipment move
    at every reading, and so do the time a device was last seen by the probes and the time the
    reservations of a router were last read.
    """
    nodes = data.get("nodes") or {}
    probes = data.get("probes") or {}
    return {**{key: value for key, value in data.items() if key not in ("nodes", "probes", "reservations")},
            "reservations": {key: {field: value for field, value in kept.items() if field != "at"}
                             for key, kept in (data.get("reservations") or {}).items()},
            "nodes": {key: {field: value for field, value in state.items() if field not in _READING_TIMES}
                      for key, state in nodes.items()},
            "probes": {key: {field: value for field, value in entry.items() if field != "seen"}
                       for key, entry in probes.items()}}


def address_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """The private store of observed addresses and identities of one entry."""
    return Store(hass, 1, f"ha_network_center.{entry_id}.addresses", private=True)



def _declared_fixed(record: Mapping[str, Any], listed: Reservations | None) -> bool:
    """Whether an administrator said that the address of an equipment never changes.

    Where the router gives its reservations (``listed``) only an address set on the equipment is
    declared: the address plan compares the others with that list.
    """
    return record.get("ip_assignment") == "static" or listed is None and record.get("ip_assignment") == "reserved"


def _keep_hostname(state: dict[str, Any], row: Mapping[str, Any]) -> None:
    """Keep the host name a source reports; a source that stops reporting takes nothing back.

    A generic name kept from an earlier reading or version is dropped, so it is no longer offered.
    """
    if hostname := reported_hostname(row):
        state["hostname"] = hostname
    elif not meaningful_hostname(state.get("hostname")):
        state.pop("hostname", None)


def _forget_tool(state: dict[str, Any], row: Mapping[str, Any]) -> bool:
    """Drop the identity an earlier version read from a supervision tool: it named the tool, not the equipment.

    What the other sources say, or the vendor of the MAC prefix, then takes its place as a
    first identity, which the Journal does not tell. Returns whether something was dropped.
    """
    kept = state.get("manufacturer")
    tools = {tool for part in (row, *row.get("reports", ())) for tool in part.get("tools", ())}
    if not isinstance(kept, dict) or kept.get("value") not in tools or kept.get("source") != "registry":
        return False
    for field in IDENTITY_FIELDS:
        if isinstance(state.get(field), dict) and state[field].get("source") == "registry":
            state.pop(field)
    return True


def _forget_registry(state: dict[str, Any]) -> bool:
    """Drop the manufacturer an earlier version read from a MAC prefix that names no maker.

    Like the name of a supervision tool, it leaves without a Journal line. Returns whether it was dropped.
    """
    kept = state.get("manufacturer")
    if not isinstance(kept, dict) or kept.get("source") != "oui" or kept.get("value") not in NO_VENDOR:
        return False
    state.pop("manufacturer")
    return True


def _forget_announced(state: dict[str, Any]) -> bool:
    """Drop the model an earlier version read from an announcement that names no device, without a Journal line."""
    kept = state.get("model")
    if not isinstance(kept, dict) or kept.get("source") not in ("mdns", "ssdp") or names_a_device("model", str(kept.get("value", ""))):
        return False
    state.pop("model")
    return True


class AddressMonitor(Interruptible):
    """Read the addresses on a schedule, sweep when asked to, and write what changed."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.store = address_store(hass, entry.entry_id)
        # What matters is written at once; a reading that only moves reading times is grouped.
        self.writes = GroupedWrites(self.store, self.payload, _lasting, "addresses")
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
        # The MAC address last read at each address of these networks, which tells one network from another of the same addresses.
        self.neighbours: Mapping[str, str] = {}
        # What the readings find beyond the addresses, published only when it changes.
        self.findings: dict[str, list[dict[str, Any]]] = {"address_gaps": [], "stale_ignored": [], "backbone_changes": [],
                                                         "dead_links": []}
        # What the reverse DNS probe does, the name server it asks and the counts of its last questions.
        self.reverse: dict[str, Any] = {"state": "off"}
        # The devices the last reading saw without a record, and how many readings were made: the address plan reads both.
        self.unknown: list[dict[str, str]] = []
        self.readings = 0
        # The addresses each router keeps, for those whose integration lists them, and the MAC addresses
        # the inventory holds without a record: a reservation for one of them is for a device already known.
        self.reservations: dict[str, Reservations] = {}
        self.to_sort: frozenset[str] = frozenset()
        self.sweep_limited = False
        # The addresses the last sweep asked, empty while it is off: the ARP table then tells who answers now.
        self.swept: frozenset[str] = frozenset()
        self.resolver: str | None = None
        # The counts of reverse DNS's last questions and when they were asked, kept across restarts.
        self.reverse_counts: dict[str, float] | None = None
        # The interrogation cycle last published: its interval, its hour, when the next one opens and a pending request.
        self.cycle: dict[str, Any] | None = None
        # The records reverse DNS could name (still named by their MAC address, named by no source),
        # and whether its last reading found one of them to ask.
        self.unnamed = 0
        self.reverse_waiting = False
        self.reverse_on: bool | None = None
        # The identification probes (mDNS, NetBIOS, SNMP), which of them were on at the last configuration.
        self.probes = ProbeRunner(hass, entry, self._publish_probes)
        self.probes_on: frozenset[str] | None = None
        self.minutes: int | None = None
        self.unsubscribe: Callable[[], None] | None = None
        self.cancel_start: Callable[[], None] | None = None
        self.closed = False
        self.failed = False
        # The step a reading is at, named in the Journal line of a reading that fails.
        self.stage = "inventory"
        # What reverse DNS asked in the reading in progress: (questions, names), or None.
        self.reverse_now: tuple[int, int] | None = None

    async def restore(self) -> None:
        data = await self.store.async_load()
        if not isinstance(data, dict):
            return
        self.probes.restore(data.get("probes"), data.get("probe_status"))
        counts = data.get("reverse_counts")
        if isinstance(counts, dict) and all(isinstance(counts.get(field), (int, float)) and not isinstance(counts.get(field), bool)
                                            for field in ("asked", "named", "at")):
            self.reverse_counts = {"asked": int(counts["asked"]), "named": int(counts["named"]), "at": float(counts["at"])}
        nodes = data.get("nodes")
        set_aside = 0
        if isinstance(nodes, dict):
            # Each equipment's facts are decoded one by one: a damaged one is set aside, never read again at each pass.
            for key, raw in nodes.items():
                state, rejected = decode_address_state(raw) if isinstance(key, str) else (None, 1)
                set_aside += rejected
                if state is not None:
                    self.nodes[key] = state
            if set_aside:
                _LOGGER.warning("Set aside unreadable address facts: count=%d", set_aside)
        lists = data.get("reservations")
        self.reservations = {key: kept for key, raw in lists.items() if isinstance(key, str) and (kept := decode_reservations(raw)) is not None} \
            if isinstance(lists, dict) else {}
        pending, rejected = decode_list(data.get("pending"), lambda raw: decode_pending_change(raw, JOURNAL_KINDS))
        self.pending = [dict(item) for item in pending]
        if rejected:
            _LOGGER.warning("Set aside unreadable address Journal lines: count=%d", rejected)
        if not (set_aside or rejected):
            self.writes.loaded(self.payload())
        # Otherwise the store is taken as not written yet: the next reading writes it at once without what was set aside.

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
        probes = frozenset(self.probes.enabled())
        # Turning a probe on reads the addresses at once.
        turned_on = ((enabled and self.sweep_on is False) or (asks_names and self.reverse_on is False)
                     or (self.probes_on is not None and bool(probes - self.probes_on)))
        self.sweep_on, self.reverse_on, self.probes_on = enabled, asks_names, probes
        self._publish_cycle(dt_util.utcnow().timestamp())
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
            _LOGGER.debug("Address reading scheduled: period=%s, sweep=%s", span(minutes * 60), enabled)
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
        """Stop the schedule, cancel the questions in flight and wait for the reading to end."""
        self.stop()
        self.interrupt()
        self.probes.close()
        async with self.lock:
            # A grouped write waiting is made now: it must not land after a reload has read the store.
            await self.writes.flush()

    async def tick(self, _: Any = None) -> None:
        if self.closed:
            return
        self.stage = "inventory"
        try:
            await self.run()
        except Exception as err:  # noqa: BLE001 - the next scheduled reading tries again
            runtime = getattr(self.entry, "runtime_data", None)
            if runtime is not None:
                runtime.run_log.add("addresses", dt_util.utcnow().timestamp(), {"failed": 1})
            if not self.failed:
                _LOGGER.warning("Address reading failed: error=%s", type(err).__name__)
                # One Journal line per failure episode, with the step it failed at; never the error's text.
                self.pending = [*self.pending, failure_line(self.entry.entry_id, "addresses", self.stage,
                                                            type(err).__name__, True)]
                try:
                    await self.flush_pending()
                except Exception as flush_error:  # noqa: BLE001 - the line waits in memory for the next delivery
                    _LOGGER.debug("Address failure line not delivered yet: error=%s", type(flush_error).__name__)
            self.failed = True

    def _publish_sweep(self, status: dict[str, Any]) -> None:
        if status == self.sweep:
            return
        if status["state"] != self.sweep["state"]:
            level = logging.WARNING if status["state"] in ("too_large", "unavailable", "isolated") else logging.INFO
            _LOGGER.log(level, "Address sweep changed: state=%s, addresses=%d", status["state"], status["addresses"])
        self.sweep = status
        runtime = getattr(self.entry, "runtime_data", None)
        if runtime is not None:
            runtime.publish_fields(address_sweep=status)

    async def _sweep(self) -> tuple[list[str], str]:
        """Resolve the addresses of the host's own networks, when the sweep is on.

        Returns the addresses asked and the state of the sweep. The host's networks are
        read whether the sweep is on or not.

        In a container with a network of its own, the networks Home Assistant is attached to are those
        between the containers of its machine: none of them is a network of the home, so the host's
        networks stay unknown (what compares an address with them then says nothing) and no sweep runs.
        """
        adapters = None
        alone = isolated(self.hass)
        if "network" in self.hass.config.components:
            from homeassistant.components import network

            adapters = await network.async_get_adapters(self.hass)
            self.networks = () if alone else tuple(sorted({interface.network for interface in host_interfaces(adapters)},
                                                          key=lambda item: (int(item.network_address), item.prefixlen)))
        self.sweep_limited = False
        self.swept = frozenset()
        if not self.entry.options.get(ADDRESS_SWEEP):
            return [], "off"
        if alone:
            return [], "isolated"
        if "arp" in self.entry.options.get(DISABLED_SOURCES, ()) or adapters is None:
            # Without the ARP reader a sweep would have no effect to read.
            return [], "unavailable"
        records = self.entry.data.get("nodes", [])
        known = [*(record["ip"] for record in records if record.get("ip")), *(device["ip"] for device in self.unknown if "site" not in device)]
        targets, state, self.sweep_limited = sweep_plan(adapters, sweep_scope(records, self.networks, known))
        if targets:
            sent = await resolve_addresses(targets)
            self.swept = frozenset(targets)
            _LOGGER.debug("Address sweep finished: addresses=%d, sent=%d", len(targets), sent)
        return targets, state

    async def run(self) -> None:
        """One reading: sweep if asked to, read the evidence, write the changes."""
        async with self.lock:
            if self.closed:
                return
            # A request made while this reading was already under way is not answered by it:
            # only a reading that started after the request can end it.
            started = dt_util.utcnow().timestamp()
            self.stage = "sweep"
            targets, state = await self._sweep()
            disabled = self.entry.options.get(DISABLED_SOURCES, ())
            self.stage = "arp"
            neighbors: Sequence[Any] | None = () if "arp" in disabled else await self.hass.async_add_executor_job(
                neighbor_reader(self.hass, self.entry.options))
            runtime = getattr(self.entry, "runtime_data", None)
            if self.closed or runtime is None:
                return
            if neighbors is not None:
                self.neighbours = {ip: mac for mac, ip in neighbors}
            self.stage = "inventory"
            inventory = preview(self.hass, self.entry, neighbors)
            await runtime.inventory_monitor.follow_removed(inventory)
            rows = presentation(inventory, include_optional=True)["rows"]
            swept = sweep_status(state, targets, neighbors, rows, self.sweep_limited)
            self._publish_sweep(swept)
            self.unknown = unknown_devices(rows)
            self.to_sort = frozenset(mac for row in rows if not row.get("node") for mac in row["macs"])
            read = read_reservations(self.hass, runtime.source_states, self.entry.data.get("nodes", []), self.reservations)
            kept_changed = {key: (kept.kept, kept.current) for key, kept in read.items()} != {
                key: (kept.kept, kept.current) for key, kept in self.reservations.items()}
            self.reservations = read
            self.readings += 1
            # The vendor of a MAC prefix is read from a file: look it up before the records
            # are touched, so that reading and writing them happen in one step.
            makers: dict[str, str] = {}
            if "oui" not in disabled:
                for row in rows:
                    if row.get("node") and len(found := await vendors(row["macs"])) == 1:
                        makers[row["node"]] = readable(found[0])[:160]
            self.stage = "probes"
            await self.probes.run(rows, self.networks, dt_util.utcnow().timestamp())
            if self.closed or self.entry.runtime_data is not runtime:
                return
            if runtime.import_lock.locked():
                # An import is changing the records: the next reading follows them. A form open meanwhile follows this one (``rebased``).
                _LOGGER.debug("Address reading postponed: the configuration is being changed")
                return
            now = dt_util.utcnow()
            self.stage = "inventory"
            waiting = len(self.pending)
            refresh = self._apply(rows, makers, now.timestamp(), now.isoformat())
            replaced = sum(item["kind"] == "ip_changed" for item in self.pending[waiting:])
            self.stage = "store"
            await self.writes.save()
            self.stage = "names"
            self.reverse_now = None
            asked_names = await self._ask_names(now.timestamp())
            forced = self.probes.forced_at
            if forced is not None and forced < started and not self.probes.waiting and not self.reverse_waiting:
                # Every device an administrator asked to be asked again has been: the cycles take over.
                self.probes.forced_at = None
                _LOGGER.info("Requested interrogation completed")
            # What reverse DNS obtained, its counts and the end of a request are written at once;
            # a reading that changed nothing else leaves the grouped write scheduled above.
            self.stage = "store"
            await self.writes.save()
            refresh = refresh or asked_names or kept_changed
            self._publish_cycle(now.timestamp())
            self._count(runtime, now.timestamp(), swept, replaced)
            if refresh:
                runtime.request_refresh(None)
            if self.failed:
                _LOGGER.info("Address reading recovered")
            self.failed = False
        await self.flush_pending()

    def _count(self, runtime: Any, now: float, swept: Mapping[str, Any], replaced: int) -> None:
        """Add this reading to the day's counters: the reading, the sweep, the probes and reverse DNS that asked."""
        latest = {"sweep_addresses": swept["addresses"], "sweep_answered": swept.get("answered", 0)} if swept["state"] == "ok" else {}
        runtime.run_log.add("addresses", now, {"runs": 1, "replaced": replaced}, latest)
        self._count_probes(runtime, now)
        if self.reverse_now is not None:
            runtime.run_log.add("reverse_dns", now, {"runs": 1, "asked": self.reverse_now[0], "named": self.reverse_now[1]})

    async def identify_new(self, rows: Sequence[Mapping[str, Any]]) -> None:
        """Ask the devices a scan just found with the probes turned on, without waiting for the next reading.

        A reading in progress ends first. What the devices answer is kept like a reading's
        answers, and counted with them.
        """
        async with self.lock:
            if self.closed:
                return
            now = dt_util.utcnow().timestamp()
            await self.probes.ask_new(rows, self.networks, now)
            if self.closed or not self.probes.asked_now:
                return
            if (runtime := getattr(self.entry, "runtime_data", None)) is not None:
                self._count_probes(runtime, now)
            await self.writes.save()

    def _count_probes(self, runtime: Any, now: float) -> None:
        """Add what the probes just asked to the day's counters."""
        if asked := self.probes.asked_now:
            counts: dict[str, float] = {"runs": 1}
            for probe, (devices, answered) in asked.items():
                counts[f"{probe}_asked"], counts[f"{probe}_answered"] = devices, answered
            runtime.run_log.add("probes", now, counts)

    async def _name_server(self) -> str | None:
        """The private name server the network gave the host: a DHCP name server, else the gateway."""
        if "network_manager" in self.entry.options.get(DISABLED_SOURCES, ()):
            return None
        from ..sources.infrastructure import host_network

        host = await host_network(name_servers=True)
        return private_resolver([*host.get("name_servers", ()), host.get("gateway")], self.networks)

    def _elsewhere(self, record: Mapping[str, Any]) -> bool:
        """Whether an equipment stands on another network than Home Assistant's: an address there names another device here."""
        watch = getattr(getattr(self.entry, "runtime_data", None), "agent_watch", None)
        return watch is not None and watch.elsewhere(record.get("mac_addresses", ())) is not None

    async def _ask_names(self, now: float) -> bool:
        """Ask the network's name server for the name of equipment known only by its MAC address.

        Only while the probe is on, for records still named by their MAC address that no
        source names, at a private address already observed, once per interrogation cycle
        each (see ``probe_schedule``). Returns whether a proposed name appeared or went away.
        """
        records = {record["node_id"]: record for record in self.entry.data.get("nodes", [])}
        changed = False
        self.reverse_waiting = False
        if not self.entry.options.get(REVERSE_DNS):
            for state in self.nodes.values():
                # Turned off, the probe keeps nothing: its names are no longer proposed.
                changed |= state.pop("reverse_name", None) is not None
                state.pop("reverse_at", None)
            self.resolver, self.reverse_counts = None, None
            self._publish_reverse("off")
            return changed
        hours, hour = interval_hours(self.entry.options), start_hour(self.entry.options)
        waiting = []
        # The records still named by their MAC address that no source names: none means nothing to ask.
        self.unnamed = 0
        for key, state in self.nodes.items():
            record = records.get(key)
            if (record is None or tracking(record) == "ignore" or not named_by_mac(record["name"])
                    or state.get("hostname")):
                # Named by the administrator or by a source: the probe has nothing to add.
                changed |= state.pop("reverse_name", None) is not None
                continue
            self.unnamed += 1
            address = record.get("ip")
            if address and is_private(address) and not self._elsewhere(record) and due(state.get("reverse_at"), now, hours, hour, self.probes.forced_at):
                waiting.append((key, address))
        self.reverse_waiting = bool(waiting)
        if waiting or self.reverse["state"] == "off":
            # The name server is looked up when there is a question to ask, and once when the probe is turned on.
            self.resolver = await self._name_server()
        if self.resolver is None:
            self._publish_reverse("unavailable")
            return changed
        found, asked = await self.interruptible(reverse_names(self.resolver, waiting), ({}, 0))
        for key, name in found.items():
            state = self.nodes[key]
            state["reverse_at"] = now
            changed |= name != state.get("reverse_name")
            if name:
                state["reverse_name"] = name
            else:
                state.pop("reverse_name", None)
        if asked:
            named = sum(1 for name in found.values() if name)
            self.reverse_now = (asked, named)
            self.reverse_counts = {"asked": asked, "named": named, "at": now}
            _LOGGER.info("Reverse DNS asked: questions=%d, names=%d, waiting=%d", asked, named, len(waiting) - asked)
        self._publish_reverse("ok")
        return changed

    def interrogate_now(self) -> None:
        """Ask every known device once more, with the probes and reverse DNS turned on, starting with a reading at once."""
        if self.closed:
            return
        moment = dt_util.utcnow()
        now = moment.timestamp()
        self.probes.force(now)
        self._publish_cycle(now)
        # The Journal tells the request, with what will ask: the probes turned on, then reverse DNS.
        asking = [*self.probes.enabled(), *(["reverse_dns"] if self.entry.options.get(REVERSE_DNS) else [])]
        self.pending = [*self.pending, {"kind": "interrogation_requested", "change_id": uuid4().hex,
                                        "occurred_at": moment.isoformat(), "key": self.entry.entry_id, "name": "",
                                        "sources": [], "facts": {"probes": asking}}]
        _LOGGER.info("Interrogation of every device requested: asking=%d", len(asking))
        self.entry.async_create_background_task(self.hass, self.tick(), "ha_network_center address reading")

    def _publish_cycle(self, now: float) -> None:
        """Publish the interrogation cycle: its interval, the hour it opens at, the next opening and a pending request."""
        hours, hour = interval_hours(self.entry.options), start_hour(self.entry.options)
        cycle = {"interval_hours": hours, "start_hour": hour, "next": next_cycle(now, hours, hour),
                 "requested": self.probes.forced_at is not None}
        if cycle == self.cycle:
            return
        self.cycle = cycle
        runtime = getattr(self.entry, "runtime_data", None)
        if runtime is not None and hasattr(runtime, "publish_fields"):
            runtime.publish_fields(probe_cycle=cycle)

    def _publish_probes(self, status: dict[str, dict[str, Any]]) -> None:
        runtime = getattr(self.entry, "runtime_data", None)
        if runtime is not None:
            runtime.publish_fields(identity_probes=status)

    def annotate(self, rows: Iterable[dict[str, Any]]) -> None:
        """Add to inventory rows what the identification probes obtained (see ``ProbeRunner.annotate``)."""
        self.probes.annotate(rows)

    def _publish_reverse(self, state: str) -> None:
        """Publish what the probe does: its state, the names it proposes and the counts of its last questions."""
        status: dict[str, Any] = {"state": state}
        if state == "ok":
            status["proposed"] = sum(1 for node in self.nodes.values() if node.get("reverse_name"))
            status["unnamed"] = self.unnamed
            if self.reverse_counts:
                status["asked"], status["named"] = int(self.reverse_counts["asked"]), int(self.reverse_counts["named"])
                status["at"] = self.reverse_counts["at"]
        if status == self.reverse:
            return
        self.reverse = status
        runtime = getattr(self.entry, "runtime_data", None)
        if runtime is not None:
            runtime.publish_fields(reverse_dns=status)

    def _apply(self, rows: Sequence[Mapping[str, Any]], makers: Mapping[str, str], now: float, stamp: str) -> bool:
        """Write the followed addresses and MACs, update the observed state and stage the Journal lines.

        Nothing is awaited between reading the records and writing them, so an edit made
        meanwhile is never undone. Returns whether the panel needs a refresh that the write
        did not already cause.
        """
        runtime = self.entry.runtime_data
        records = {record["node_id"]: record for record in self.entry.data.get("nodes", [])}
        wanted = followed_addresses(rows, records)
        released = released_addresses(rows, records)
        nodes = {key: dict(value) for key, value in self.nodes.items() if key in records}
        batch: list[dict[str, Any]] = []
        changed: dict[str, dict[str, Any]] = defaultdict(dict)
        carried = dependents(records)
        routers = routers_by_entry(self.hass, records.values())
        reservations: dict[str, Reservations] = runtime.listed_reservations(list(records.values())) if self.reservations else {}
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
            if "fixed_change" in state and not _declared_fixed(record, reservations.get(key)):
                # Declared dynamic again, or told by the router itself: nothing is left to compare with a declaration.
                del state["fixed_change"]
            self._note_presence(state, row, now)
            # The trackers of the equipment and of its attached reports: each refresh reads
            # them all to decide its presence (see ``read_trackers``).
            if trackers := sorted({*row.get("trackers", ()), *(tracker for report in row.get("reports", ())
                                                               for tracker in report.get("trackers", ()))}):
                state["trackers"] = trackers
                # The one a router of the topology provides is declared as the client's router
                # tracker: its access point, its link and its signal are then read there too.
                if listed := listed_tracker(self.hass, records.values(), record, trackers, routers):
                    changed[key].update(listed)
            else:
                state.pop("trackers", None)
            if macs := self._note_macs(state, row, record, now):
                changed[key]["mac_addresses"] = macs
            if key in wanted:
                if follow := self._follow(record, state, wanted[key], batch, carried, now, stamp, reservations.get(key)):
                    changed[key]["ip"] = follow
            elif key in released and state.get("ip_source") and state.get("ip") == released[key]:
                # A source gave this address, and another device holds it now: the record lets it
                # go, without a Journal line, and takes its next address as a starting point. A
                # typed address is the administrator's and stays.
                changed[key]["ip"] = None
                for field in ("ip", "ip_source", "ip_at"):
                    state.pop(field, None)
            if line := self._identity(state, row, record, makers.get(key), now):
                batch.append(line)
            batch.extend(self._announced(state, record, row, now, stamp))
        batch.extend(self._withdrawn(records, changed, runtime, stamp))
        learned = [*self._learned_radios(records, changed, stamp, getattr(runtime, "radio_fills", ())),
                   *self._learned_names(records, changed, stamp, getattr(runtime, "ap_fills", ()))]
        if changed:
            topology, stored = self._written(changed)
            if topology is None and learned:
                # What the graph refuses of the learned radios and names is left out; the addresses are still written.
                self._without_learned(changed)
                learned = []
                topology, stored = self._written(changed) if changed else (None, [])
            if topology is not None:
                batch.extend(learned)
                self.hass.config_entries.async_update_entry(self.entry, data={**self.entry.data, "nodes": stored})
                runtime.update_topology(topology, runtime.observer_id)
                _LOGGER.info("Followed equipment addresses: records=%d, router_trackers=%d, address_changes=%d, learned_bssids=%d, learned_names=%d",
                             len(changed), sum("router_tracker" in change for change in changed.values()), *(sum(item["kind"] == kind for item in batch)
                                             for kind in ("ip_changed", "bssid_learned", "access_point_identified")))
            else:
                changed.clear()
        # The time of the last observation moves at every reading; what the panel shows does not.
        def shown(states: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
            return {key: {field: value for field, value in state.items() if field not in _READING_TIMES}
                    for key, state in states.items()}

        differs = shown(self.nodes) != shown(nodes)
        self.nodes = nodes
        self.pending = [*self.pending, *batch]
        # The names announced differently are told now; a reading postponed before this point keeps them for the next one.
        self.probes.changes.clear()
        if batch:
            _LOGGER.info("Recorded address and identity changes: count=%d", len(batch))
        self._publish_findings(self._findings(records, now))
        return differs and not changed

    def _identity(self, state: dict[str, Any], row: Mapping[str, Any], record: Mapping[str, Any], maker: str | None,
                  now: float) -> dict[str, Any] | None:
        """Keep the most precise manufacturer, model and host name of an equipment; return the Journal line of a change.

        The sources come first, then what SNMP reads, then the vendor of the MAC prefix. A
        name the probes obtained is proposed while the record is still named by its MAC address.

        The record shows the identity read now. The Journal tells a change once the new identity has
        held (``attachment_stable_minutes``), dated from the reading that first gave it, and an
        equipment tells at most ``attachment_daily_lines`` identity and name lines a day: a source
        that alternates between two identities no longer writes a line at each reading.
        """
        key = record["node_id"]
        line = None
        corrected = any([_forget_tool(state, row), _forget_registry(state), _forget_announced(state)])
        identity = reported_identity(self.hass, row, record)
        probed = self.probes.results_for(row["macs"])
        # What SNMP reads fills what no source gives, above the vendor of the MAC prefix only.
        snmp: dict[str, Any] = probed["snmp"] if isinstance(probed.get("snmp"), dict) else {}
        for field in IDENTITY_FIELDS:
            if field not in identity and isinstance(snmp.get(field), str):
                identity[field] = {"value": snmp[field], "source": "snmp"}
        # The description the device declares is shown as it is read, and never parsed into a model.
        if isinstance(snmp.get("description"), str):
            state["snmp_description"] = snmp["description"]
        else:
            state.pop("snmp_description", None)
        if "manufacturer" not in identity and maker:
            identity["manufacturer"] = {"value": maker, "source": "oui"}
        previous = {field: state[field] for field in IDENTITY_FIELDS if isinstance(state.get(field), dict)}
        identity = kept_identity(identity, previous)
        state.update(identity)
        old = " ".join(previous[field]["value"] for field in IDENTITY_FIELDS if field in previous)
        new = " ".join(state[field]["value"] for field in IDENTITY_FIELDS if isinstance(state.get(field), dict))
        # The first identity read is a starting point, and so is the one that replaces what an earlier version read
        # wrongly; a later one is told once it has held.
        if corrected:
            state.pop("identity_pending", None)
        else:
            origin = list(dict.fromkeys(value["source"] for field, value in identity.items() if value != previous.get(field)))
            limits = self.limits
            held = held_change(state, old, new, origin, now, limits[ATTACHMENT_STABLE_MINUTES] * 60)
            if held is not None and may_tell(state, now, limits[ATTACHMENT_DAILY_LINES]):
                line = {"kind": "identity_updated", "change_id": uuid4().hex,
                        "occurred_at": dt_util.utc_from_timestamp(held["since"]).isoformat(), "key": key,
                        "name": record["name"], "node": key, "device": record.get("device_id"),
                        "before": held["before"], "after": new, "sources": held["sources"]}
            elif held is not None:
                _LOGGER.debug("Identity change left untold: the daily share of its equipment is spent")
        _keep_hostname(state, row)
        # A name the probes obtained is proposed while the record is still named by its MAC address.
        if not state.get("hostname") and named_by_mac(record["name"]) and (name := proposed_name(probed)):
            state["probe_name"] = {"value": name[0], "source": name[1]}
        else:
            state.pop("probe_name", None)
        return line

    def _announced(self, state: dict[str, Any], record: Mapping[str, Any], row: Mapping[str, Any], now: float,
                   stamp: str) -> list[dict[str, Any]]:
        """The Journal lines of the names a configured equipment announced differently at this reading's questions.

        A device is asked once per interrogation cycle, so a name cannot be watched until it holds: the lines
        share the daily share of the identity lines of their equipment instead.
        """
        found = probe_key(row["macs"])
        key = record["node_id"]
        limit = self.limits[ATTACHMENT_DAILY_LINES]
        return [{"kind": "announced_name_changed", "change_id": uuid4().hex, "occurred_at": stamp, "key": key,
                 "name": record["name"], "node": key, "device": record.get("device_id"),
                 "before": before, "after": after, "sources": [probe]}
                for device, probe, before, after in self.probes.changes
                if found is not None and device == found and may_tell(state, now, limit)]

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

    def _follow(self, record: Mapping[str, Any], state: dict[str, Any], wanted: tuple[str, int, list[str]],
                batch: list[dict[str, Any]], carried: Mapping[str, int], now: float, stamp: str,
                listed: Reservations | None) -> str | None:
        """Take the address the readings agree on, tell a replaced one, and keep when it was last observed.

        Returns the address to write on the record, or None when it already carries it.
        """
        ip, rank, sources = wanted
        before = record.get("ip")
        if before != ip and before:
            batch.append(self._address_change(record, state, before, ip, sources, carried, now, stamp, listed))
        if rank <= DEVICE:
            # A network reading, or the device stating its own address now, observes it.
            state["ip_at"] = now
        elif state.get("ip") != ip:
            # A remembered or configured address is not an observation: the time of the last
            # one is kept while it names the same address, and no time is given otherwise.
            state.pop("ip_at", None)
        state.update(ip=ip, ip_source=sources[0] if sources else None)
        state["gave"] = sorted({*state.get("gave", ()), *sources})
        return ip if before != ip else None

    def _address_change(self, record: Mapping[str, Any], state: dict[str, Any], before: str, after: str,
                        sources: Sequence[str], carried: Mapping[str, int], now: float, stamp: str,
                        listed: Reservations | None) -> dict[str, Any]:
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
            movable = assignment({**record, "ip": after}, listed) == "dynamic" and handed_out(
                self.entry.data.get("nodes", []), after, self.networks)
            if alert and alert(key, record["name"], before, after, carried.get(key, 0), movable):
                item["flags"].append("alerted")
        if _declared_fixed(record, listed):
            # An address declared fixed should not move: the change stays in the address plan
            # until it is acknowledged, or until the address comes back.
            first = state["fixed_change"]["before"] if isinstance(state.get("fixed_change"), dict) else before
            if first == after:
                state.pop("fixed_change", None)
            else:
                state["fixed_change"] = {"at": now, "before": first, "after": after}
        return item

    @staticmethod
    def _note_macs(state: dict[str, Any], row: Mapping[str, Any], record: Mapping[str, Any], now: float) -> list[str]:
        """Keep when each MAC address of an equipment was last seen; return its addresses when the row completes them.

        A former address the administrator took out stays out, unless something sees it again. The
        first reading of an address is a starting point: what was never seen is counted from it.
        """
        seen = {mac for source in (row, *row.get("reports", ())) for mac in source.get("macs_now", ())}
        if left_out := [mac for mac in state.get("left_out", ()) if mac not in seen]:
            state["left_out"] = left_out
        else:
            state.pop("left_out", None)
        own, found = set(record.get("mac_addresses", ())), set(row["macs"]).difference(left_out)
        complete = sorted(found) if not row.get("conflict") and found > own else []
        times = state.get("mac_seen", {})
        state["mac_seen"] = {mac: now if mac in seen else times.get(mac, now) for mac in complete or own}
        return complete

    @staticmethod
    def _note_presence(state: dict[str, Any], row: Mapping[str, Any], now: float) -> None:
        """Keep when a source last saw the equipment, and since when one lists it without its address."""
        state.setdefault("known_since", now)
        gaps = row.get("address_gaps") or ()
        if gaps or any(rank == NETWORK for rank, _ in address_readings(row).values()):
            state["seen_at"] = now
        else:
            # Without an address, a tracker that places the equipment (a GPS, a radio that has it at home)
            # still saw it, at the time of its last report.
            located = max((float(source.get("located_at") or 0) for source in (row, *row.get("reports", ()))), default=0.0)
            if located > float(state.get("seen_at") or 0):
                state["seen_at"] = min(located, now)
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

    @staticmethod
    def _without_learned(changed: dict[str, dict[str, Any]]) -> None:
        """Take out of the changes what the clients and the routers taught, leaving the addresses."""
        for key in list(changed):
            for field in ("wifi_radios", "reported_ap_name"):
                changed[key].pop(field, None)
            if not changed[key]:
                del changed[key]

    def _learned_names(self, records: Mapping[str, Mapping[str, Any]], changed: dict[str, dict[str, Any]], stamp: str,
                       fills: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
        """Write the name a router gives an access point on the record that carries its MAC address.

        The integration says itself which MAC address goes by that name, and one declared
        access point has it. The name leaves any other record that held it below that router.
        """
        learned = []
        topology = self.entry.runtime_data.topology
        for fill in fills:
            key = fill["node_id"]
            if (record := records.get(key)) is None or fill["router_id"] not in records:
                continue
            # What this reading already changes counts: two names may be the same access point's.
            current = {node: {**value, **changed.get(node, {})} for node, value in records.items()}
            given = with_name(current, tree_records(topology, fill["router_id"], current), key, fill["name"])
            if key not in given:
                continue
            for node, change in given.items():
                changed[node].update(change)
            learned.append({"kind": "access_point_identified", "change_id": uuid4().hex, "occurred_at": stamp, "key": key,
                            "name": record["name"], "node": key, "device": record.get("device_id"), "before": None,
                            "after": fill["name"], "sources": [fill["source"]], "count": fill["count"], "facts": {"by": "mac"}})
        return learned

    def _written(self, changed: Mapping[str, Mapping[str, Any]]) -> tuple[Any, list[dict[str, Any]]]:
        """The records with their changes and the topology they describe, or None when the graph refuses them."""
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
                # A field changed to None is withdrawn from the record (an address given back).
                stored.append(NODE({field: value for field, value in {**kept, **change}.items()
                                    if value is not None or field not in change}))
            return parse_nodes(stored), stored
        except (ValueError, vol.Invalid):
            _LOGGER.debug("Address reading: the changed records were refused by the graph")
            return None, []

    def _findings(self, records: Mapping[str, Mapping[str, Any]], now: float) -> dict[str, list[dict[str, Any]]]:
        """Sources that list equipment without its address, and ignored records no source sees any more."""
        registry = dr.async_get(self.hass)
        limits = self.limits
        # A device that went with a tracker its integration took out comes back with it: no dead link.
        states = getattr(getattr(self.entry, "runtime_data", None), "source_states", None)
        waited: Collection[str] = states.withdrawn.devices if states is not None else ()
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
                               and record["device_id"] not in waited and registry.async_get(record["device_id"]) is None]}

    def _publish_findings(self, findings: dict[str, list[dict[str, Any]]]) -> None:
        if findings == self.findings:
            return
        _LOGGER.debug("Address findings changed: gap_sources=%d, stale_ignored=%d, backbone_changes=%d",
                      len(findings["address_gaps"]), len(findings["stale_ignored"]), len(findings["backbone_changes"]))
        self.findings = findings
        runtime = getattr(self.entry, "runtime_data", None)
        if runtime is not None:
            runtime.publish_fields(address_findings=findings)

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
                await self.writes.save()
                records = {record["node_id"]: record for record in self.entry.data.get("nodes", [])}
                self._publish_findings({**self.findings, "backbone_changes": pending_reviews(
                    self.nodes, records, dt_util.utcnow().timestamp(), self.limits[BACKBONE_REVIEW_DAYS] * 86400)})
                if (runtime := getattr(self.entry, "runtime_data", None)) is not None:
                    # The address plan is published with the snapshot.
                    runtime.request_refresh(None)
            return len(done)

    async def leave_out(self, node: str, macs: Collection[str]) -> None:
        """Keep former addresses out of a record: the next readings do not give them back while nothing sees them."""
        state = self.nodes.setdefault(node, {})
        state["left_out"] = sorted({*state.get("left_out", ()), *macs})
        state["mac_seen"] = {known: at for known, at in state.get("mac_seen", {}).items() if known not in macs}
        await self._save_erased()

    async def forget(self, removed: Collection[str], devices: Iterable[Sequence[str]], ips: Collection[str] = ()) -> None:
        """Erase the addresses and names of removed records, and what the probes obtained for each device.

        ``devices`` gives the MAC addresses of each, and ``ips`` the addresses of those without a
        record, which the address plan shows as unknown.

        The reading in progress is not waited for: what it obtains meanwhile goes with the next
        removal, or thirty days after the device was last seen.
        """
        self.unknown = [item for item in self.unknown if item["ip"] not in ips]
        known = [self.nodes.pop(key, None) for key in removed]
        if any([self.probes.forget(macs) for macs in devices] + [state is not None for state in known]):
            await self._save_erased()

    async def _save_erased(self) -> None:
        """Write the store after something was erased, so that a stop does not bring it back."""
        if self.closed:
            return
        try:
            await self.writes.save()
        except (OSError, HomeAssistantError) as err:
            # The removal stands: the next reading writes the store again.
            _LOGGER.warning("Address store not written after a removal: error=%s; tried again at the next reading", type(err).__name__)

    def payload(self) -> dict[str, Any]:
        """What the store keeps: the state per equipment, the Journal lines waiting, the probes and their counts."""
        return {"nodes": self.nodes, "pending": self.pending, "probes": self.probes.results,
                "probe_status": self.probes.stored_status(), "reverse_counts": self.reverse_counts,
                "reservations": {key: kept.stored() for key, kept in self.reservations.items()}}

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
            await self.writes.save()
