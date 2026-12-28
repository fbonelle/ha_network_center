"""Recognize first sightings across inventory scans and Home Assistant restarts."""

from __future__ import annotations

import logging
from asyncio import FIRST_COMPLETED, Event, Lock, create_task, wait
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from time import monotonic
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from homeassistant.components import persistent_notification
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util

from ..alerts.discovery_notice import Words, compose, decode_facts, device_facts
from ..alerts.notifications import send_notice
from ..const import AUTO_DISCOVERY, DISCOVERY_EVENTS, DISCOVERY_NOTIFICATIONS, DISCOVERY_NOTIFY_TARGETS, DOMAIN
from ..inventory.inventory_insights import RETENTION, attachment_finding, capture, compare, restore_days, retain
from ..inventory.known_devices import annotate_known
from ..inventory.listener_forget import forget_clients
from ..inventory.network_inventory import neighbor_reader, presentation, preview
from ..inventory.removed_devices import MAX_REMOVED, decode_trace, settle
from ..model.declared_radios import bssid
from ..model.thresholds import DEFAULTS as THRESHOLDS
from ..model.thresholds import FORGET_SEEN_DAYS
from ..sources.infrastructure import host_network, infrastructure_sample
from ..sources.network_info import add_vendors
from ..sources.provider_settings import DISABLED_SOURCES
from ..storage.journal import KINDS, has_started, journal_committed, record_change
from ..storage.run_log import failure_line
from ..storage.store_writes import GroupedWrites
from ..storage.stored_records import PHASES, decode_list, decode_pending_change

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

    from ..addresses.monitor import AddressMonitor

_LOGGER = logging.getLogger(__name__)
INTERVAL = timedelta(minutes=5)
# How long a scan that an agent calls for waits: devices that arrive together are found together.
SOON_SECONDS = 5
# How long the notification of a new device waits for what the identification probes obtain from it.
IDENTIFY_SECONDS = 10


def history_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"ha_network_center.{entry_id}.discovery", private=True)


def _identities(row: Mapping[str, Any]) -> set[str]:
    """What a device is known by in the ledger of the discovery: its key, its hardware addresses, its Home Assistant device."""
    keys = {"key:" + row["key"], *("mac:" + m for m in row["macs"])}
    if row["device"]:
        keys.add("key:" + row["device"])
    return keys


def named(rows: Iterable[Mapping[str, Any]]) -> set[str]:
    """Every identity a scan holds: those of its devices and of the reports attached to them."""
    return {key for row in rows for key in (*_identities(row), *("key:" + report["key"] for report in row["reports"]))}


def absences(seen: Collection[str], present: Collection[str], absent: Mapping[str, int], today: int, days: float) -> tuple[dict[str, int], set[str]]:
    """Since which day nothing names each identity of the ledger a scan does not hold, and those to forget.

    The ledger says which devices were seen once, so that one is told as new a single time.
    Nothing else ever took an identity out of it but a removal: every hardware address that
    showed up one day, the made-up ones of passing phones included, stayed for good. An
    identity that no source has named for ``days`` days is forgotten: seen again, it is a
    new device. One the ledger holds without a day, as a ledger of an earlier version does,
    counts from today, and so does a day that lies ahead of the clock.
    """
    since = {key: min(absent.get(key, today), today) for key in seen if key not in present}
    forgotten = {key for key, day in since.items() if today - day >= days}
    return {key: day for key, day in since.items() if key not in forgotten}, forgotten


def sightings(rows: Iterable[Mapping[str, Any]], known: Collection[str]) -> tuple[set[str], list[tuple[str, Mapping[str, Any], str | None]]]:
    """Deduplicate by known identity or hardware address; never by name or address lease."""
    seen = set(known)
    changes: list[tuple[str, Mapping[str, Any], str | None]] = []
    # Record configured equipment first, including its registry reports.
    for row in sorted(rows, key=lambda item: not item["node"]):
        keys = _identities(row)
        if (row["policy"] == "review" and not row.get("conflict") and not row.get("report_review")
                and seen.isdisjoint(keys)):
            changes.append(("device_discovered", row, None))
        for report in row["reports"]:
            key = "key:" + report["key"]
            if row["policy"] != "ignore" and key not in seen and not report.get("report_review"):
                changes.append(("source_discovered", report, row["key"]))
            seen.add(key)
        seen.update(keys)
    return seen, changes


def without_devices(day: Mapping[str, Any], gone: Collection[str]) -> dict[str, Any]:
    """The inventory kept for a day, without the devices removed since."""
    return {**day, "devices": {key: device for key, device in day["devices"].items() if key not in gone},
            "coverage": {key: network for key, network in day["coverage"].items() if key not in gone},
            "findings": {token: issue for token, issue in day["findings"].items() if issue["key"] not in gone}}


def valid_output(item: Any) -> bool:
    """Whether a stored output can be delivered: each field is checked, whatever a damaged file holds in its place."""
    if not isinstance(item, dict) or not isinstance(item.get("id"), str):
        return False
    if item.get("kind") == "notification":
        return (item.get("phase") in PHASES and isinstance(item.get("names"), list)
                and all(isinstance(name, str) for name in item["names"]))
    if item.get("kind") not in ("source_discovered", "device_discovered"):
        return False
    return (all(isinstance(item.get(k), str) for k in ("key", "name"))
            and isinstance(item.get("sources"), list) and all(isinstance(source, str) for source in item["sources"])
            and (item.get("node_id") is None or isinstance(item["node_id"], str)))



def restored_output(item: dict[str, Any]) -> dict[str, Any]:
    """A stored output as it is delivered: the facts of its devices read one by one, or its names alone."""
    if item["kind"] != "notification" or "devices" not in item:
        return item
    devices, unreadable = decode_list(item["devices"], decode_facts)
    if unreadable or len(devices) != len(item["names"]):
        _LOGGER.warning("Facts of new devices set aside: the notification tells their names only")
        return {field: value for field, value in item.items() if field != "devices"}
    return {**item, "devices": devices}


def address_moves(rows: Iterable[Mapping[str, Any]], known: Mapping[str, str]) -> tuple[dict[str, str], list[tuple[Mapping[str, Any], str, str]]]:
    """The last unambiguous IP of each record, and the unconfigured records whose single address changed."""
    addresses = dict(known)
    moves = []
    for row in rows:
        ips = row.get("ips", [])
        if row["policy"] == "ignore" or row.get("conflict") or row.get("ip_conflict") or len(ips) != 1:
            continue
        old = addresses.get(row["key"])
        # A configured equipment's record follows its address: that change is told once, there.
        if old and old != ips[0] and not row["node"]:
            moves.append((row, old, ips[0]))
        addresses[row["key"]] = ips[0]
    return addresses, moves


def carry_over(previous: Mapping[str, Any], sample: dict[str, Any], nodes: Iterable[Mapping[str, Any]]) -> list[tuple[Any, ...]]:
    """Compare a scan with the previous day's: lost tracker sources, attachment findings, gateway MACs.

    Returns the gateway MAC changes to report as infrastructure changes; findings still current
    are kept so that a recognized one stays recognized.
    """
    changes: list[tuple[Any, ...]] = []
    oldest = datetime.fromisoformat(sample["at"]).timestamp() - RETENTION * 86400
    for key, network in sample["coverage"].items():
        prior = previous["coverage"].get(key, {}).get("sources", {})
        # The integration itself is no source, and one silent for as long as the days are kept is no longer a loss.
        lost = {k: v for k, v in prior.items() if k not in network["sources"] and k != DOMAIN and v is not None and v > oldest}
        network["missing"] = sorted(lost)
        network["sources"].update(lost)
    for change in compare(previous, sample):
        if change["kind"] in {"router", "gateway_mac"}:
            attachment_finding(sample, change)
            if change["kind"] == "gateway_mac":
                owner = next((n for n in nodes if n["node_id"] == change["key"]), None)
                changes.append(("gateway_mac", owner, change["before"], change["after"], ["arp"]))
    for token, issue in previous["findings"].items():
        if (issue["kind"] in {"router", "gateway_mac"} and (device := sample["devices"].get(issue["key"]))
                and device[issue["kind"]] == issue["current_value"]):
            sample["findings"][token] = issue
    return changes


def discovery_outputs(changes: Iterable[tuple[str, Mapping[str, Any], str | None]], options: Mapping[str, Any],
                      describe: Callable[[Mapping[str, Any]], dict[str, Any]]) -> list[dict[str, Any]]:
    """The bus events and the notification a scan's discoveries call for, as the switches allow.

    ``describe`` gives the facts of a device its notification tells.
    """
    changes = list(changes)
    outputs: list[dict[str, Any]] = []
    if options.get(DISCOVERY_EVENTS):
        outputs.extend({"kind": kind, "id": uuid4().hex, "key": row["key"], "name": row["name"],
                        "sources": row["sources"], "node_id": owner} for kind, row, owner in changes)
    devices = [row for kind, row, _ in changes if kind == "device_discovered"]
    if devices and options.get(DISCOVERY_NOTIFICATIONS):
        outputs.append({"kind": "notification", "id": uuid4().hex, "phase": "ready",
                        "names": [" ".join(row["name"].splitlines()) for row in devices],
                        "devices": [describe(row) for row in devices]})
    return outputs


def _lasting(data: Mapping[str, Any]) -> dict[str, Any]:
    """What matters in the discovery store: all of it but what each scan moves without changing anything.

    The time of the last scan, its count of changes and the inventory kept for the current
    day are replaced at every scan; the days kept (a new day, a day dropped) still matter.
    Since when nothing names an identity moves as devices come and go: an identity that is
    forgotten for it leaves the ledger, which matters.
    """
    days = data.get("days")
    return {**{key: value for key, value in data.items() if key not in ("last", "count", "days", "absent")},
            "days": sorted(days) if isinstance(days, dict) else []}


def _move_lines(moves: Iterable[tuple[Mapping[str, Any], str, str]]) -> Iterator[dict[str, Any]]:
    """One line per device that is not configured and whose single address changed, with the source that gives the new one."""
    for row, old, new in moves:
        yield {"kind": "ip_changed", "key": row["key"], "name": row["name"], "node": row["node"], "device": row["device"], "before": old, "after": new,
               "sources": list(row.get("ip_sources", {}).get(new) or (source for source in row["sources"] if source in ("arp", "dhcp")))}


def _discovery_lines(changes: Iterable[tuple[str, Mapping[str, Any], str | None]], rows: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    """One line per new device, and per new report on the equipment it is listed under."""
    for kind, row, owner in changes:
        equipment = next((r for r in rows if r["key"] == owner), row)
        yield {"kind": kind, "key": equipment["key"], "name": equipment["name"], "node": owner or equipment["node"], "device": equipment["device"],
               "sources": list(dict.fromkeys([*row["sources"], *row.get("providers", [])])), "after": row["name"] if owner else None}


@dataclass
class _Scanned:
    """What a scan leaves to keep: the ledger of the devices seen once, the day's inventory, and what there is to tell."""

    seen: set[str]
    addresses: dict[str, str]
    absent: dict[str, int]
    removed: list[dict[str, Any]]
    days: dict[str, Any]
    recognized: set[str]
    # The Journal lines of this scan, and the events and the notification of what it found.
    lines: list[dict[str, Any]]
    outputs: list[dict[str, Any]]
    # The rows of the new devices, which the probes ask before their notification leaves.
    newcomers: list[dict[str, Any]]
    at: str
    count: int


class InventoryMonitor:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.store = history_store(hass, entry.entry_id)
        # What matters is written at once; a scan that only moves its time and the day's inventory is grouped.
        self.writes = GroupedWrites(self.store, self.current, _lasting, "discovery")
        # The lock guards the discovery state and its store; deliveries run outside it, one at a time.
        self.lock = Lock()
        self.delivery_lock = Lock()
        self.outputs: list[dict[str, Any]] = []
        self.pending: list[dict[str, Any]] = []
        self.seen: set[str] | None = None
        # Since which day (days since the epoch) nothing names each identity of the ledger the last scan did not hold.
        self.absent: dict[str, int] = {}
        self.last: str | None = None
        self.count = 0
        self.addresses: dict[str, Any] = {}
        self.days: dict[str, Any] = {}
        self.recognized: set[str] = set()
        # The traces of the removed devices a source still names, until something sees them again.
        self.removed: list[dict[str, Any]] = []
        # The MAC addresses of removed clients whose listener messages the broker could not clear yet.
        self.to_forget: set[str] = set()
        self.next: str | None = None
        self.unsubscribe: Callable[[], None] | None = None
        self.cancel_start: Callable[[], None] | None = None
        self.cancel_soon: Callable[[], None] | None = None
        self.closed = False
        # Set by the unload: a notification waiting for the probes stays queued for the next start.
        self.stopping = Event()
        # The inventory rows of the devices a waiting notification tells, by its identifier: the probes ask them.
        self.found: dict[str, list[dict[str, Any]]] = {}
        self.error = False
        # The step a scan is at, named in the Journal line of a scan that fails.
        self.stage = "inventory"

    async def restore(self) -> None:
        data = await self.store.async_load()
        if data is not None:
            if isinstance(data, dict):
                self.removed, unreadable = decode_list(data.get("removed"), decode_trace)
                if unreadable:
                    _LOGGER.warning("Set aside unreadable traces of removed devices: count=%d", unreadable)
                waiting = data.get("to_forget")
                self.to_forget = {mac for raw in waiting if isinstance(raw, str) and (mac := bssid(raw))} if isinstance(waiting, list) else set()
                if data.get("seen", ()) is None:
                    # Devices were removed before the first scan: the baseline is still to establish.
                    self.writes.loaded(self.current())
                    return
            if not (isinstance(data, dict) and isinstance(data.get("seen"), list)
                    and all(isinstance(k, str) for k in data["seen"]) and isinstance(data.get("last"), str)
                    and isinstance(data.get("count"), int)):
                _LOGGER.warning("Invalid discovery history: next scan will establish a silent baseline")
                return
            # Each Journal line waiting to be written is decoded on its own; a field a later
            # version added is left out and the line kept.
            pending, rejected = decode_list(data.get("pending"), lambda raw: decode_pending_change(raw, KINDS))
            self.pending = [dict(item) for item in pending]
            if rejected:
                _LOGGER.warning("Set aside unreadable discovery Journal lines: count=%d", rejected)
            outputs = data.get("outputs", [])
            if isinstance(outputs, list):
                self.outputs = [restored_output(item) for item in outputs if valid_output(item)]
                if len(self.outputs) != len(outputs):
                    _LOGGER.warning("Discarded malformed discovery delivery records: count=%d", len(outputs) - len(self.outputs))
            self.seen = set(data["seen"])
            kept = data.get("absent")
            # Read field by field: a day that cannot be one is as if nothing had been kept, and counts from the next scan.
            self.absent = {key: day for key, day in kept.items() if isinstance(key, str) and isinstance(day, int)
                           and not isinstance(day, bool) and 0 <= day < 10 ** 6} if isinstance(kept, dict) else {}
            addresses = data.get("addresses")
            if isinstance(addresses, dict):
                self.addresses = {k: v for k, v in addresses.items() if isinstance(k, str) and isinstance(v, str)}
            self.days = restore_days(data.get("days"))
            reviews = data.get("recognized", [])
            self.recognized = {k for k in reviews if isinstance(k, str)} if isinstance(reviews, list) else set()
            self.last = data["last"]
            self.count = data["count"]
            self.writes.loaded(self.current())

    def configure(self) -> None:
        enabled = self.entry.options.get(AUTO_DISCOVERY, False)
        if enabled and not self.unsubscribe:
            self.unsubscribe = async_track_time_interval(self.hass, self.tick, INTERVAL)
            self.cancel_start = async_at_started(self.hass, self.tick)
        elif not enabled and self.unsubscribe:
            self.unschedule()

    def unschedule(self) -> None:
        for cancel in (self.unsubscribe, self.cancel_start, self.cancel_soon):
            if cancel:
                cancel()
        self.unsubscribe = self.cancel_start = self.cancel_soon = self.next = None

    @callback
    def look_soon(self) -> None:
        """Scan in a moment instead of at the next pass: something new is on the network.

        While Home Assistant starts there is nothing to ask for: the scan of the start comes once
        every integration has given its entities back, and finds what is new.
        """
        if self.closed or self.cancel_soon or not self.entry.options.get(AUTO_DISCOVERY) or not has_started(self.hass):
            return

        async def look(now: Any) -> None:
            self.cancel_soon = None
            await self.tick(now)

        self.cancel_soon = async_call_later(self.hass, SOON_SECONDS, look)

    def stop(self) -> None:
        self.closed = True
        self.stopping.set()
        self.unschedule()

    async def close(self) -> None:
        self.stop()
        # Let the delivery in progress (bounded by the notify timeout) and any pending durable
        # write finish before reloading or removing the store. Undelivered records stay saved.
        async with self.delivery_lock:
            pass
        async with self.lock:
            # A grouped write waiting is made now: it must not land after a reload has read the store.
            await self.writes.flush()

    async def tick(self, _: Any) -> None:
        if self.closed or not self.entry.options.get(AUTO_DISCOVERY):
            return
        self.next = (dt_util.utcnow() + INTERVAL).isoformat()
        try:
            await self.scan(automatic=True)
        except Exception as err:  # noqa: BLE001 - retry at the next scheduled scan
            if not self.error:
                _LOGGER.warning("Automatic inventory scan failed: error=%s", type(err).__name__)
            self.error = True

    async def scan(self, *, automatic: bool = False) -> dict[str, Any]:
        """Scan the inventory, then deliver what it found; a failure is told in the Journal (once per episode for the scheduled scans)."""
        return await self._told(automatic, deliver=True)

    async def scan_now(self) -> dict[str, Any]:
        """The scan an administrator asks: the inventory is given as soon as it is saved.

        What the scan found is delivered in the background: neither a device asked before its
        notification nor a slow recipient makes the administrator wait.
        """
        snapshot = await self._told(False, deliver=False)
        if not self.closed:
            self.entry.async_create_background_task(self.hass, self._deliver_found(), "ha_network_center discovery delivery")
        return snapshot

    async def _deliver_found(self) -> None:
        """Deliver what a scan saved; what cannot be delivered now stays saved for the next scan."""
        try:
            await self.flush_pending()
        except Exception as err:  # noqa: BLE001 - nobody waits for this task: its error is told here, by its type
            _LOGGER.warning("Discovery delivery failed: error=%s", type(err).__name__)

    def _stopped(self, automatic: bool) -> bool:
        """Whether the scan in progress no longer has to go on: an unload, or its switch turned off for a scheduled one."""
        return self.closed or (automatic and not self.entry.options.get(AUTO_DISCOVERY))

    async def _told(self, automatic: bool, *, deliver: bool) -> dict[str, Any]:
        """Run one scan, with the Journal line of its failure."""
        self.stage = "inventory"
        try:
            snapshot = await self._scan(automatic=automatic)
            if deliver and not self._stopped(automatic):
                # Outside the scan lock: a slow recipient delays only this caller, never other
                # scans, reports or the unload, and the saved records are replayed after an interruption.
                await self.flush_pending()
            return snapshot
        except Exception as err:
            if automatic:
                runtime = getattr(self.entry, "runtime_data", None)
                if runtime is not None:
                    runtime.run_log.add("discovery", dt_util.utcnow().timestamp(), {"failed": 1})
            if not (automatic and self.error):
                await self.tell_failure(automatic, type(err).__name__)
            raise

    async def tell_failure(self, automatic: bool, error: str) -> None:
        """One Journal line for a scan that failed, with the step it failed at; never the error's text."""
        self.pending = [*self.pending, failure_line(self.entry.entry_id, "discovery", self.stage, error, automatic)]
        try:
            await self.flush_pending()
        except Exception as err:  # noqa: BLE001 - the line waits in memory for the next delivery
            _LOGGER.debug("Discovery failure line not delivered yet: error=%s", type(err).__name__)

    async def _scan(self, *, automatic: bool = False) -> dict[str, Any]:
        """Read the inventory once and keep what it changes; return the reading.

        Under the lock, in this order: the reading (neighbours, then the inventory), the ledger
        of the devices seen once, the inventory kept for the day, the Journal lines and the
        outputs of what is new, then one write of all of it before any of it becomes the state.
        A scan that no longer has to go on stops after the reading, or keeps what it found and
        says nothing more.
        """
        started = monotonic()
        async with self.lock:
            neighbors = await self._neighbors()
            self.stage = "inventory"
            snapshot = preview(self.hass, self.entry, neighbors)
            if self._stopped(automatic):
                return snapshot
            removed = self._still_removed(snapshot)
            rows = presentation(snapshot)["rows"]
            annotate_known(self.entry, rows)
            seen, changes = self._sighted(rows)
            now = dt_util.utcnow()
            addresses, moves = address_moves(rows, self.addresses)
            runtime = getattr(self.entry, "runtime_data", None)
            seen, addresses, absent = self._forget_absent(seen, addresses, rows, now, runtime)
            today = dt_util.as_local(now).date().isoformat()
            disabled = self.entry.options.get(DISABLED_SOURCES, ())
            sample, infra_changes = await self._sample(rows, neighbors, now, runtime, disabled)
            days = retain(self.days, today, sample)
            recognized = self.recognized.intersection(sample["findings"])
            found = sum(kind == "device_discovered" for kind, _, _ in changes)
            lines = self._lines(now, rows, infra_changes, moves, changes, runtime, None if automatic else found)
            newcomers, outputs = await self._new_outputs(changes, now, disabled)
            await self._keep(_Scanned(seen, addresses, absent, removed, days, recognized, lines, outputs, newcomers, now.isoformat(), len(changes)))
            if self.error:
                _LOGGER.info("Automatic inventory scan recovered")
            self.error = False
            if automatic and runtime is not None:
                runtime.run_log.add("discovery", now.timestamp(), {"runs": 1, "new": found})
            if self._stopped(automatic):
                return snapshot
            self._log_scan(rows, len(changes), found, automatic, started)
        return snapshot

    async def _neighbors(self) -> Sequence[Any] | None:
        """The neighbour table of the host, read beside the event loop; nothing while the ARP source is turned off."""
        self.stage = "arp"
        if "arp" in self.entry.options.get(DISABLED_SOURCES, ()):
            return ()
        neighbors: Sequence[Any] | None = await self.hass.async_add_executor_job(neighbor_reader(self.hass, self.entry.options))
        return neighbors

    def _sighted(self, rows: list[dict[str, Any]]) -> tuple[set[str], list[tuple[str, Mapping[str, Any], str | None]]]:
        """The identities known once this scan is counted, and what it holds that is new; the first scan tells nothing."""
        seen, changes = sightings(rows, self.seen or ())
        if self.seen is None:
            _LOGGER.info("Established silent inventory baseline: equipment=%d", len(rows))
            return seen, []
        return seen, changes

    def _forget_absent(self, seen: set[str], addresses: dict[str, str], rows: list[dict[str, Any]], now: datetime,
                       runtime: Any) -> tuple[set[str], dict[str, str], dict[str, int]]:
        """Date the identities this scan does not hold, and take out of the ledger those nothing has named for the time set."""
        limits = getattr(runtime, "thresholds", None) or THRESHOLDS
        absent, forgotten = absences(seen, named(rows), self.absent, int(now.timestamp() // 86400), limits[FORGET_SEEN_DAYS])
        if forgotten:
            # Seen again, each is a new device: it goes through the discovery like one never seen.
            seen -= forgotten
            addresses = {key: ip for key, ip in addresses.items() if "key:" + key not in forgotten}
            _LOGGER.info("Forgot identities no source has named for the time set: count=%d, days=%d", len(forgotten), limits[FORGET_SEEN_DAYS])
        return seen, addresses, absent

    async def _sample(self, rows: list[dict[str, Any]], neighbors: Sequence[Any] | None, now: datetime, runtime: Any,
                      disabled: Collection[str]) -> tuple[dict[str, Any], list[tuple[Any, ...]]]:
        """The inventory of this scan as its day keeps it, and what changed in the infrastructure since the day kept before."""
        sample = capture(rows, {"nodes": runtime.detailed_nodes()} if runtime else {}, getattr(self.entry, "data", {}).get("nodes", []),
                         now.isoformat(), neighbors, runtime.journal.resolved if runtime else (), runtime.offline_since if runtime else {})
        self.stage = "network_manager"
        host = await host_network() if runtime and "network_manager" not in disabled else {}
        self.stage = "inventory"
        if "dhcp" in disabled:
            host.pop("dhcp_server", None)
        previous = self.days[max(self.days)] if self.days else {}
        sample["infrastructure"], changes = infrastructure_sample(host, runtime.detailed_nodes() if runtime else [],
            getattr(self.entry, "data", {}).get("nodes", []), previous.get("infrastructure", {}))
        if previous:
            nodes = runtime.snapshot.get("nodes", []) if runtime else []
            changes.extend(carry_over(previous, sample, nodes))
        return sample, changes

    def _infrastructure_lines(self, changes: list[tuple[Any, ...]], runtime: Any) -> Iterator[dict[str, Any]]:
        """One line per change of the infrastructure, on the equipment that owns it, else on the observer, else on Home Assistant."""
        if not changes:
            return
        _LOGGER.info("Observed network infrastructure changes: count=%d", len(changes))
        observer = str(runtime.observer_id) if runtime and runtime.observer_id else None
        fallback: dict[str, Any] = next((n for n in runtime.snapshot["nodes"] if n["node_id"] == observer), {}) if runtime else {}
        for role, owner, old, new, sources in changes:
            subject = owner or fallback
            key = subject.get("node_id")
            yield {"kind": "infra_" + role, "key": key or self.entry.entry_id, "name": subject.get("name", "Home Assistant"),
                   "node": key, "before": old, "after": new, "sources": sources}

    def _lines(self, now: datetime, rows: list[dict[str, Any]], infra_changes: list[tuple[Any, ...]], moves: list[tuple[Mapping[str, Any], str, str]],
               changes: list[tuple[str, Mapping[str, Any], str | None]], runtime: Any, asked: int | None) -> list[dict[str, Any]]:
        """The Journal lines of a scan, each under an identifier of its own: the infrastructure, the addresses, the discoveries.

        ``asked`` is how many devices a scan an administrator asked for has found: that scan has
        a line of its own, while the scheduled ones (``None``) are counted per day.
        """
        told = [*self._infrastructure_lines(infra_changes, runtime), *_move_lines(moves), *_discovery_lines(changes, rows)]
        if asked is not None:
            told.append({"kind": "discovery_run", "key": self.entry.entry_id, "name": "", "count": len(rows), "facts": {"found": asked},
                         "sources": sorted({source for row in rows for source in row["sources"]})})
        return [{"kind": line.pop("kind"), "change_id": uuid4().hex, "occurred_at": now.isoformat(), **line} for line in told]

    async def _new_outputs(self, changes: list[tuple[str, Mapping[str, Any], str | None]], now: datetime,
                           disabled: Collection[str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """The new devices of a scan, with the maker their notification names, and the events and the notification they call for."""
        newcomers = [dict(row) for kind, row, _ in changes if kind == "device_discovered"]
        if newcomers and self.entry.options.get(DISCOVERY_NOTIFICATIONS):
            await add_vendors(newcomers, disabled)
        vendors = {row["key"]: row for row in newcomers}
        return newcomers, discovery_outputs(changes, self.entry.options, lambda row: self.describe(vendors[row["key"]], now.timestamp()))

    async def _keep(self, scanned: _Scanned) -> None:
        """Write what a scan leaves, then take it as the state: a write that fails leaves the state as it was."""
        outputs = [*self.outputs, *scanned.outputs]
        pending = self.pending + scanned.lines
        payload = self.payload(scanned.seen, scanned.addresses, scanned.at, scanned.count, scanned.days, scanned.recognized)
        self.stage = "store"
        await self.writes.save({**payload, "pending": pending, "outputs": outputs, "removed": scanned.removed, "absent": scanned.absent})
        self.absent = scanned.absent
        self.removed = scanned.removed
        self.outputs = outputs
        self.found.update({item["id"]: scanned.newcomers for item in scanned.outputs if item["kind"] == "notification"})
        self.pending = pending
        self.days, self.recognized = scanned.days, scanned.recognized
        self.addresses = scanned.addresses
        self.seen, self.last, self.count = scanned.seen, scanned.at, scanned.count

    def _log_scan(self, rows: list[dict[str, Any]], changes: int, found: int, automatic: bool, started: float) -> None:
        """Say what a scan found, or how long a scan asked by hand took; a scheduled scan that finds nothing stays quiet."""
        # The reports of new devices listed under the one that stands for them.
        gathered = sum("same_as" in row for row in rows)
        if changes:
            _LOGGER.info("Inventory changes detected: equipment=%d, sources=%d, gathered_reports=%d, duration_ms=%d",
                         found, changes - found, gathered, (monotonic() - started) * 1000)
        elif not automatic:
            # A manual scan is a lifecycle event worth timing; scheduled scans stay quiet.
            _LOGGER.debug("Manual inventory scan completed: rows=%d, gathered_reports=%d, duration_ms=%d",
                          len(rows), gathered, (monotonic() - started) * 1000)

    async def flush_pending(self) -> None:
        """Deliver the journal records and outputs that earlier scans saved, in order.

        A record leaves the store only once it has been delivered, so an interruption at any
        point replays it: a journal record keeps its change ID, a bus event its change_id, and a
        notification whose external send may already have started is posted locally under a
        stable ID instead of being sent twice. The send itself runs outside the scan lock.
        """
        async with self.delivery_lock:
            if batch := list(self.pending):
                for item in batch:
                    record_change(self.hass, self.entry.entry_id, **item)
                await journal_committed(self.hass)
                async with self.lock:
                    recorded = {item["change_id"] for item in batch}
                    self.pending = [item for item in self.pending if item["change_id"] not in recorded]
                    await self.save_delivery()
            while not self.closed:
                async with self.lock:
                    if not self.outputs:
                        return
                    item = self.outputs[0]
                if item["kind"] == "notification" and (rows := self.found.pop(item["id"], None)) is not None:
                    item = await self.identify(item, rows)
                    if self.closed:
                        return
                async with self.lock:
                    self.outputs = [item, *self.outputs[1:]]
                    external = bool(item["kind"] == "notification" and item["phase"] == "ready"
                                    and self.entry.options.get(DISCOVERY_NOTIFICATIONS)
                                    and self.entry.options.get(DISCOVERY_NOTIFY_TARGETS))
                    if external:
                        # Saved before the send: after an interruption the notification is recovered locally.
                        item = {**item, "phase": "sending"}
                        self.outputs = [item, *self.outputs[1:]]
                        await self.save_delivery()
                if item["kind"] == "notification":
                    if self.entry.options.get(DISCOVERY_NOTIFICATIONS):
                        await self.deliver_notification(item, external)
                elif self.entry.options.get(DISCOVERY_EVENTS):
                    self.hass.bus.async_fire(f"ha_network_center_{item['kind']}", {
                        "entry_id": self.entry.entry_id, "change_id": item["id"],
                        **{k: item[k] for k in ("key", "name", "sources", "node_id")}})
                async with self.lock:
                    self.outputs = [output for output in self.outputs if output["id"] != item["id"]]
                    await self.save_delivery()

    async def save_delivery(self) -> None:
        """Save the discovery state with the records still to deliver."""
        await self.writes.save()

    def describe(self, row: Mapping[str, Any], now: float) -> dict[str, Any]:
        """The facts of a new device its notification tells, with what the probes obtained from it so far."""
        addresses = getattr(getattr(self.entry, "runtime_data", None), "address_monitor", None)
        try:
            results: Mapping[str, Any] = {}
            # What SNMP reads joins the claims of the other sources, on a copy: the row stays as it was found.
            detailed = {**row, "identity": list(row.get("identity", ()))}
            if addresses is not None:
                addresses.probes.annotate([detailed])
                results = addresses.probes.results_for(row["macs"])
            return device_facts(self.hass, self.entry, detailed, results, now)
        except Exception as err:  # noqa: BLE001 - a detail that cannot be read never costs the discovery itself
            _LOGGER.warning("Details of a new device unavailable: error=%s", type(err).__name__)
            return {"key": row["key"], "name": " ".join(row["name"].splitlines()), "at": now}

    async def _ask(self, addresses: AddressMonitor, rows: list[dict[str, Any]]) -> None:
        """Ask new devices; a failure is told by its type, whether the notification still waits for it or not."""
        try:
            await addresses.identify_new(rows)
        except Exception as err:  # noqa: BLE001 - what the probes cannot say withholds no notification
            _LOGGER.warning("New device identification failed: error=%s", type(err).__name__)

    def _recognised(self, addresses: AddressMonitor, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """New devices once they were asked: a name just announced can tell that one is an equipment already known."""
        try:
            listed = presentation(preview(self.hass, self.entry, ()))["rows"]
            addresses.probes.annotate(listed)
            annotate_known(self.entry, listed)
        except Exception as err:  # noqa: BLE001 - what cannot be recognised withholds no notification
            _LOGGER.warning("Known devices not compared with a new one: error=%s", type(err).__name__)
            return rows
        known = {row["key"]: row["known_as"] for row in listed if row.get("known_as")}
        return [{**row, "known_as": known.get(row["key"])} for row in rows]

    async def identify(self, item: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
        """Ask new devices with the probes turned on before they are told, and complete their facts.

        The notification waits ``IDENTIFY_SECONDS`` at most and leaves with what is known
        then: the questions still in flight go on, and their answers are kept. An unload ends
        the wait. Nothing that fails here withholds the notification.
        """
        addresses = getattr(getattr(self.entry, "runtime_data", None), "address_monitor", None)
        if addresses is None or not addresses.probes.enabled() or not self.entry.options.get(DISCOVERY_NOTIFICATIONS):
            return item
        asked = self.entry.async_create_background_task(self.hass, self._ask(addresses, rows), "ha_network_center new device identification")
        stopped = create_task(self.stopping.wait())
        try:
            done, _ = await wait({asked, stopped}, timeout=IDENTIFY_SECONDS, return_when=FIRST_COMPLETED)
        finally:
            stopped.cancel()
        if asked not in done:
            _LOGGER.debug("New device identification still running: the notification leaves without it")
        rows = self._recognised(addresses, rows)
        found = item.get("devices") or [{} for _row in rows]
        return {**item, "devices": [self.describe(row, facts.get("at", dt_util.utcnow().timestamp()))
                                    for row, facts in zip(rows, found, strict=True)]}

    async def deliver_notification(self, item: dict[str, Any], external: bool) -> None:
        """Send one discovery notification to its recipients, or post it locally.

        ``external`` is true only when this attempt marked the record as being sent; a record
        restored in that phase may already have reached its recipients, so it is posted locally.
        """
        language = self.hass.config.language
        words = Words(await async_get_translations(self.hass, language, "exceptions", [DOMAIN]), language)
        # A record an earlier version queued holds the names alone; so is one told whose facts no sentence can hold.
        names = [{"name": name} for name in item["names"]]
        try:
            notice = compose(item.get("devices") or names, words)
        except Exception as err:  # noqa: BLE001 - a notification that cannot be written must not hold those behind it
            _LOGGER.warning("New device notification told by its names only: error=%s", type(err).__name__)
            notice = compose(names, words)
        targets = self.entry.options.get(DISCOVERY_NOTIFY_TARGETS, [])
        if external and targets and await send_notice(self.hass, targets, notice.title, notice.text, notice.path, notice.action, "discovery"):
            return
        persistent_notification.async_create(self.hass, notice.markdown, title=notice.title,
            notification_id=f"{DOMAIN}_discovery_{self.entry.entry_id}_{item['id']}")

    def current(self) -> dict[str, Any]:
        """The payload of the discovery state as it stands."""
        return self.payload(self.seen, self.addresses, self.last, self.count, self.days, self.recognized)

    def payload(self, seen: Collection[str] | None, addresses: dict[str, Any], last: str | None, count: int, days: dict[str, Any], recognized: Collection[str]) -> dict[str, Any]:
        return {"seen": None if seen is None else sorted(seen), "absent": self.absent, "removed": self.removed,
                **({"to_forget": sorted(self.to_forget)} if self.to_forget else {}), "addresses": addresses, "last": last, "count": count,
                "days": days, "recognized": sorted(recognized), "pending": self.pending, "outputs": self.outputs}

    def _still_removed(self, snapshot: Mapping[str, Any]) -> list[dict[str, Any]]:
        """The removed devices a reading leaves aside; one it sees again is a new device from then on."""
        if not self.removed:
            return self.removed
        unread = {*self.entry.options.get(DISABLED_SOURCES, ()), *(() if snapshot["arp_available"] else ("arp",))}
        registry = dr.async_get(self.hass)
        kept = settle(self.entry.entry_id, self.removed, [*snapshot["rows"], *snapshot["set_aside"]], unread,
                      (device.id for device in (*registry.devices, *registry.child_devices)))
        if len(kept) < len(self.removed):
            _LOGGER.info("Removed devices seen again or no longer named: count=%d", len(self.removed) - len(kept))
        return kept

    async def follow_removed(self, snapshot: Mapping[str, Any]) -> None:
        """Follow the removed devices in an address reading, whatever the discovery switch."""
        await self._finish_forgetting()
        if not self.removed:
            return
        async with self.lock:
            kept = self._still_removed(snapshot)
            if kept != self.removed and not self.closed:
                self.removed = kept
                await self.writes.save()

    async def forget_later(self, macs: Collection[str]) -> None:
        """Keep the devices a listener or an agent could not be told to erase, for the next readings to try again."""
        async with self.lock:
            self.to_forget.update(macs)
            await self.keep_erased()

    async def forget_heard(self, macs: Collection[str]) -> bool:
        """Have the Wi-Fi listeners and the agents erase removed devices; whether all those that knew them were told."""
        listeners = await forget_clients(self.hass, macs)
        watch = getattr(getattr(self.entry, "runtime_data", None), "agent_watch", None)
        return (await watch.forget(macs) if watch is not None else True) and listeners

    async def _finish_forgetting(self) -> None:
        """Clear from the broker what it was out of reach for when a device was removed.

        A device added again since then is one of the equipment: what its listener says of it stays.
        """
        if not self.to_forget or self.closed:
            return
        declared = {mac for record in self.entry.data.get("nodes", []) for mac in record.get("mac_addresses", ())}
        if not await self.forget_heard(self.to_forget - declared) or self.closed:
            return
        async with self.lock:
            self.to_forget = set()
            await self.keep_erased()

    @callback
    def forget(self, keys: Collection[str], macs: Collection[str], traces: Sequence[dict[str, Any]]) -> None:
        """Erase what the discovery knows of removed devices: first sightings, addresses, days, notifications to send.

        ``keys`` are their inventory and registry keys, records included. ``traces`` keep them
        out while nothing sees them. The caller holds the lock and saves.
        """
        gone = set(keys)
        if self.seen is not None:
            self.seen = self.seen.difference({"key:" + key for key in gone}, {"mac:" + mac for mac in macs})
            self.absent = {key: day for key, day in self.absent.items() if key in self.seen}
        self.addresses = {key: ip for key, ip in self.addresses.items() if key not in gone}
        self.days = {day: without_devices(sample, gone) for day, sample in self.days.items()}
        # An event or a notification still to deliver tells nothing of a device that is gone.
        self.outputs = [output for item in self.outputs if (output := self._without(item, gone)) is not None]
        self.removed = [*self.removed, *traces][-MAX_REMOVED:]

    def _without(self, item: dict[str, Any], gone: Collection[str]) -> dict[str, Any] | None:
        """An output waiting to be delivered without the removed devices, or None when nothing is left of it."""
        if item["kind"] != "notification":
            return None if item["key"] in gone or item.get("node_id") in gone else item
        devices = item.get("devices")
        if devices is None:
            return item
        kept = [(name, device) for name, device in zip(item["names"], devices, strict=True) if device.get("key") not in gone]
        if not kept:
            self.found.pop(item["id"], None)
            return None
        return {**item, "names": [name for name, _ in kept], "devices": [device for _, device in kept]}

    async def erase(self, keys: Collection[str], macs: Collection[str], traces: Sequence[dict[str, Any]]) -> None:
        """Erase removed devices and save it, for a caller that does not hold the lock."""
        async with self.lock:
            self.forget(keys, macs, traces)
            await self.keep_erased()

    async def keep_erased(self) -> None:
        """Save what was erased, under the lock. The removal stands without it: the next pass writes the store again."""
        try:
            await self.writes.save()
        except (OSError, HomeAssistantError) as err:
            _LOGGER.warning("Discovery store not written after a removal: error=%s; tried again at the next scan", type(err).__name__)

    async def report(self, start: str | None = None, end: str | None = None, review: Any = None) -> dict[str, Any]:
        async with self.lock:
            today = dt_util.as_local(dt_util.utcnow()).date()
            start = start or (today - timedelta(days=1)).isoformat()
            end = end or today.isoformat()
            if date.fromisoformat(start) > date.fromisoformat(end):
                raise ValueError("date_range")
            latest = self.days.get(end, {})
            if review:
                key = review["id"]
                if self.closed or end != today.isoformat() or key not in latest.get("findings", {}):
                    raise ValueError("stale")
                recognized = self.recognized | {key} if review["recognized"] else self.recognized - {key}
                await self.writes.save(self.payload(self.seen, self.addresses, self.last, self.count, self.days, recognized))
                self.recognized = recognized
                _LOGGER.info("Inventory finding review updated: recognized=%s", review["recognized"])
            baseline = self.days.get(start)
            return {"days": sorted(self.days), "start": start, "end": end, "from_at": (baseline or {}).get("at"),
                    "to_at": latest.get("at"), "current": end == today.isoformat(),
                    "changes": compare(baseline, latest) if baseline and latest else None,
                    "infrastructure": latest.get("infrastructure", {}), "inventory": latest.get("devices", {}), "coverage": latest.get("coverage", {}),
                    "findings": [{**value, "id": key, "recognized": key in self.recognized}
                                 for key, value in latest.get("findings", {}).items()]}

    def status(self) -> dict[str, Any]:
        return {"last": self.last, "next": self.next, "changes": self.count, "error": self.error}
