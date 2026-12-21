"""Recognize first sightings across inventory scans and Home Assistant restarts."""

from __future__ import annotations

import logging
from asyncio import Lock
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from datetime import date, timedelta
from functools import partial
from time import monotonic
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from homeassistant.components import persistent_notification
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util

from .const import AUTO_DISCOVERY, DISCOVERY_EVENTS, DISCOVERY_NOTIFICATIONS, DISCOVERY_NOTIFY_TARGETS, DOMAIN, VIRTUAL_NEIGHBORS
from .event import KINDS, journal_committed, record_change
from .infrastructure import host_network, infrastructure_sample
from .inventory_insights import attachment_finding, capture, compare, restore_days, retain
from .network_inventory import arp_neighbors, presentation, preview
from .notifications import send_message
from .provider_settings import DISABLED_SOURCES
from .run_log import failure_line
from .store_writes import GroupedWrites
from .stored_records import decode_list, decode_pending_change

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


_LOGGER = logging.getLogger(__name__)
INTERVAL = timedelta(minutes=5)


def history_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"ha_network_center.{entry_id}.discovery", private=True)


def sightings(rows: Iterable[Mapping[str, Any]], known: Collection[str]) -> tuple[set[str], list[tuple[str, Mapping[str, Any], str | None]]]:
    """Deduplicate by known identity or hardware address; never by name or address lease."""
    seen = set(known)
    changes: list[tuple[str, Mapping[str, Any], str | None]] = []
    # Record configured equipment first, including its registry reports.
    for row in sorted(rows, key=lambda item: not item["node"]):
        keys = {"key:" + row["key"], *("mac:" + m for m in row["macs"])}
        if row["device"]:
            keys.add("key:" + row["device"])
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


def valid_output(item: dict[str, Any]) -> bool:
    if not isinstance(item, dict) or not isinstance(item.get("id"), str):
        return False
    if item.get("kind") == "notification":
        return (item.get("phase") in {"ready", "sending"} and isinstance(item.get("names"), list)
                and all(isinstance(name, str) for name in item["names"]))
    if item.get("kind") not in {"source_discovered", "device_discovered"}:
        return False
    return (all(isinstance(item.get(k), str) for k in ("key", "name"))
            and isinstance(item.get("sources"), list) and all(isinstance(source, str) for source in item["sources"])
            and (item.get("node_id") is None or isinstance(item["node_id"], str)))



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
    for key, network in sample["coverage"].items():
        prior = previous["coverage"].get(key, {}).get("sources", {})
        lost = {k: v for k, v in prior.items() if k not in network["sources"] and v is not None}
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


def discovery_outputs(changes: Iterable[tuple[str, Mapping[str, Any], str | None]], options: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The bus events and the notification a scan's discoveries call for, as the switches allow."""
    changes = list(changes)
    outputs: list[dict[str, Any]] = []
    if options.get(DISCOVERY_EVENTS):
        outputs.extend({"kind": kind, "id": uuid4().hex, "key": row["key"], "name": row["name"],
                        "sources": row["sources"], "node_id": owner} for kind, row, owner in changes)
    devices = [row for kind, row, _ in changes if kind == "device_discovered"]
    if devices and options.get(DISCOVERY_NOTIFICATIONS):
        outputs.append({"kind": "notification", "id": uuid4().hex, "phase": "ready",
                        "names": [" ".join(row["name"].splitlines()) for row in devices]})
    return outputs

def _lasting(data: Mapping[str, Any]) -> dict[str, Any]:
    """What matters in the discovery store: all of it but what each scan moves without changing anything.

    The time of the last scan, its count of changes and the inventory kept for the current
    day are replaced at every scan; the days kept (a new day, a day dropped) still matter.
    """
    days = data.get("days")
    return {**{key: value for key, value in data.items() if key not in ("last", "count", "days")},
            "days": sorted(days) if isinstance(days, dict) else []}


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
        self.last: str | None = None
        self.count = 0
        self.addresses: dict[str, Any] = {}
        self.days: dict[str, Any] = {}
        self.recognized: set[str] = set()
        self.next: str | None = None
        self.unsubscribe: Callable[[], None] | None = None
        self.cancel_start: Callable[[], None] | None = None
        self.closed = False
        self.error = False
        # The step a scan is at, named in the Journal line of a scan that fails.
        self.stage = "inventory"

    async def restore(self) -> None:
        data = await self.store.async_load()
        if data is not None:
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
                self.outputs = [item for item in outputs if valid_output(item)]
                if len(self.outputs) != len(outputs):
                    _LOGGER.warning("Discarded malformed discovery delivery records: count=%d", len(outputs) - len(self.outputs))
            self.seen = set(data["seen"])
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
        for cancel in (self.unsubscribe, self.cancel_start):
            if cancel:
                cancel()
        self.unsubscribe = self.cancel_start = self.next = None

    def stop(self) -> None:
        self.closed = True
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
        """Scan the inventory; a failure is told in the Journal (once per episode for the scheduled scans)."""
        self.stage = "inventory"
        try:
            return await self._scan(automatic=automatic)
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
        started = monotonic()
        async with self.lock:
            self.stage = "arp"
            neighbors: Sequence[Any] | None = () if "arp" in self.entry.options.get(DISABLED_SOURCES, ()) else await self.hass.async_add_executor_job(partial(
                arp_neighbors, include_virtual=self.entry.options.get(VIRTUAL_NEIGHBORS, False)))
            self.stage = "inventory"
            snapshot = preview(self.hass, self.entry, neighbors)
            if self.closed or (automatic and not self.entry.options.get(AUTO_DISCOVERY)):
                return snapshot
            rows = presentation(snapshot)["rows"]
            seen, changes = sightings(rows, self.seen or ())
            if self.seen is None:
                changes = []
                _LOGGER.info("Established silent inventory baseline: equipment=%d", len(rows))
            now = dt_util.utcnow()
            addresses, moves = address_moves(rows, self.addresses)
            runtime = getattr(self.entry, "runtime_data", None)
            sample = capture(rows, {"nodes": runtime.detailed_nodes()} if runtime else {}, getattr(self.entry, "data", {}).get("nodes", []),
                             now.isoformat(), neighbors, runtime.journal.resolved if runtime else (), runtime.offline_since if runtime else {})
            today = dt_util.as_local(now).date().isoformat()
            disabled = self.entry.options.get(DISABLED_SOURCES, ())
            self.stage = "network_manager"
            host = await host_network() if runtime and "network_manager" not in disabled else {}
            self.stage = "inventory"
            if "dhcp" in disabled:
                host.pop("dhcp_server", None)
            previous = self.days[max(self.days)] if self.days else {}
            sample["infrastructure"], infra_changes = infrastructure_sample(host, runtime.detailed_nodes() if runtime else [],
                getattr(self.entry, "data", {}).get("nodes", []), previous.get("infrastructure", {}))
            if previous:
                nodes = runtime.snapshot.get("nodes", []) if runtime else []
                infra_changes.extend(carry_over(previous, sample, nodes))
            days = retain(self.days, today, sample)
            recognized = self.recognized.intersection(sample["findings"])
            batch = []

            def stage(kind: str, **facts: Any) -> None:
                batch.append({"kind": kind, "change_id": uuid4().hex, "occurred_at": now.isoformat(), **facts})
            if infra_changes:
                _LOGGER.info("Observed network infrastructure changes: count=%d", len(infra_changes))
                observer = str(runtime.observer_id) if runtime and runtime.observer_id else None
                fallback: dict[str, Any] = next((n for n in runtime.snapshot["nodes"] if n["node_id"] == observer), {}) if runtime else {}
                for role, owner, old, new, sources in infra_changes:
                    subject = owner or fallback
                    key = subject.get("node_id")
                    stage("infra_" + role, key=key or self.entry.entry_id,
                                  name=subject.get("name", "Home Assistant"), node=key, before=old, after=new, sources=sources)
            for row, old, new in moves:
                stage("ip_changed", key=row["key"], name=row["name"],
                              node=row["node"], device=row["device"], before=old, after=new,
                              sources=list(row.get("ip_sources", {}).get(new)
                                           or (source for source in row["sources"] if source in ("arp", "dhcp"))))
            for kind, row, owner in changes:
                equipment = next((r for r in rows if r["key"] == owner), row)
                stage(kind, key=equipment["key"], name=equipment["name"],
                              node=owner or equipment["node"], device=equipment["device"],
                              sources=list(dict.fromkeys([*row["sources"], *row.get("providers", [])])),
                              after=row["name"] if owner else None)
            found = sum(kind == "device_discovered" for kind, _, _ in changes)
            if not automatic:
                # A scan asked by an administrator has its own line; the scheduled ones are counted per day.
                stage("discovery_run", key=self.entry.entry_id, name="", count=len(rows), facts={"found": found},
                      sources=sorted({source for row in rows for source in row["sources"]}))
            outputs = [*self.outputs, *discovery_outputs(changes, self.entry.options)]
            pending = self.pending + batch
            payload = self.payload(seen, addresses, now.isoformat(), len(changes), days, recognized)
            self.stage = "store"
            await self.writes.save({**payload, "pending": pending, "outputs": outputs})
            self.outputs = outputs
            self.pending = pending
            self.days, self.recognized = days, recognized
            self.addresses = addresses
            self.seen, self.last, self.count = seen, now.isoformat(), len(changes)
            if self.error:
                _LOGGER.info("Automatic inventory scan recovered")
            self.error = False
            if automatic and runtime is not None:
                runtime.run_log.add("discovery", now.timestamp(), {"runs": 1, "new": found})
            if self.closed or (automatic and not self.entry.options.get(AUTO_DISCOVERY)):
                return snapshot
            if changes:
                _LOGGER.info("Inventory changes detected: equipment=%d, sources=%d, duration_ms=%d",
                             found, len(changes) - found, (monotonic() - started) * 1000)
            elif not automatic:
                # A manual scan is a lifecycle event worth timing; scheduled scans stay quiet.
                _LOGGER.debug("Manual inventory scan completed: rows=%d, duration_ms=%d", len(rows), (monotonic() - started) * 1000)
        # Deliver outside the scan lock: a slow recipient delays only this caller, never other
        # scans, reports or the unload, and the saved records are replayed after an interruption.
        await self.flush_pending()
        return snapshot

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

    async def deliver_notification(self, item: dict[str, Any], external: bool) -> None:
        """Send one discovery notification to its recipients, or post it locally.

        ``external`` is true only when this attempt marked the record as being sent; a record
        restored in that phase may already have reached its recipients, so it is posted locally.
        """
        translations = await async_get_translations(self.hass, self.hass.config.language, "entity", [DOMAIN])
        title = translations.get(f"component.{DOMAIN}.entity.switch.discovery_notifications.name", "Network Center")
        names = item["names"]
        message = f"{title} ({len(names)})"
        targets = self.entry.options.get(DISCOVERY_NOTIFY_TARGETS, [])
        if external and targets and await send_message(self.hass, targets, message + "\n" + "\n".join(names), "discovery"):
            return
        persistent_notification.async_create(self.hass, "\n".join("    " + name for name in names), title=message,
            notification_id=f"{DOMAIN}_discovery_{self.entry.entry_id}_{item['id']}")

    def current(self) -> dict[str, Any]:
        """The payload of the discovery state as it stands."""
        return self.payload(self.seen or (), self.addresses, self.last, self.count, self.days, self.recognized)

    def payload(self, seen: Collection[str], addresses: dict[str, Any], last: str | None, count: int, days: dict[str, Any], recognized: Collection[str]) -> dict[str, Any]:
        return {"seen": sorted(seen), "addresses": addresses, "last": last, "count": count,
                "days": days, "recognized": sorted(recognized), "pending": self.pending, "outputs": self.outputs}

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
                await self.writes.save(self.payload(self.seen or (), self.addresses, self.last, self.count, self.days, recognized))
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
