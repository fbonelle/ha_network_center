"""The watch over the sources: which ones fail for good, since when, and what each one brings.

Once a minute, and soon after an integration starts, stops or asks to sign in, the watch reads
whether each source still answers (``sources/source_health.py``) and publishes the result with
the snapshot. The registries, which are long to read, are read again only when one of them
changed. It runs whether supervision runs or is paused, like the discovery: the sources feed both.

A failure counts once it has lasted ``HOLD_SECONDS``: integrations lose their router or their
service for a minute now and then, and come back by themselves. The end of one counts at once.
The Journal tells a failure and its end; what was told is kept across restarts, so that a
failure is not told again by a start. Nothing is sent to anybody.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable, Mapping
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.util import dt as dt_util

from ..model.finite import is_finite
from ..sources.listeners import LISTENER_SOURCE, listener_object
from ..sources.network_info import announcing_addresses
from ..sources.provider_settings import DISABLED_SOURCES, device_entry_ids, listener_source, source_catalog
from ..sources.wan import wan_entities, wan_settings
from ..sources.source_health import (
    ACTIVE,
    DEVICE_AWAY,
    FAILING,
    OFF,
    PARTIAL,
    SETUP,
    SILENT,
    TRACKERS_OFF,
    UNDECIDED,
    Contributor,
    Failure,
    contributors,
    failing_connections,
    silence_of,
)
from ..storage.journal import record_change
from .refresh_effects import EffectGuard

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
INTERVAL = timedelta(minutes=1)
# An integration that starts changes state several times, and several start together.
SETTLE_SECONDS = 5
# How long a source has to fail before it is told, in the panel and in the Journal.
HOLD_SECONDS = 600


def restore_failures(stored: Any, now: float) -> tuple[dict[str, float], int]:
    """The failures told before a restart, source by source, and how many entries were set aside."""
    kept = {key: float(since) for key, since in (stored.items() if isinstance(stored, dict) else ())
            if isinstance(key, str) and key and is_finite(since) and 0 <= since <= now}
    size = len(stored) if isinstance(stored, dict) else int(stored is not None)
    return kept, size - len(kept)


class SourceWatch:
    """Reads the health of the sources and publishes it; one per configuration entry."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, runtime: Any) -> None:
        self.hass = hass
        self.entry = entry
        self.runtime = runtime
        self.effects = EffectGuard()
        # The catalogue and what tells whether each integration answers, until a registry changes.
        self._catalog: tuple[list[dict[str, Any]], dict[str, Contributor]] | None = None
        # Why each connection fails and since when it was first seen failing (source, connection).
        self._failing: dict[tuple[str, str], Failure] = {}
        self._unsubscribe: list[Callable[[], None]] = []
        self._soon: Callable[[], None] | None = None

    @callback
    def start(self) -> None:
        """Watch the registries, the integrations and the clock, and read the sources once."""
        self._unsubscribe = [
            self.hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, self._forget),
            self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._forget),
            async_dispatcher_connect(self.hass, SIGNAL_CONFIG_ENTRY_CHANGED, self._integration_changed),
            async_track_time_interval(self.hass, self.check, INTERVAL),
        ]
        self.check()

    @callback
    def stop(self) -> None:
        """End every subscription and the reading that waits."""
        for remove in self._unsubscribe:
            remove()
        self._unsubscribe = []
        if self._soon is not None:
            self._soon()
            self._soon = None

    @callback
    def configure(self) -> None:
        """Follow the options and the records: a source turned off, an entity bound to an equipment."""
        self._catalog = None
        self.check()

    @callback
    def _forget(self, _event: Any) -> None:
        self._catalog = None

    @callback
    def _integration_changed(self, _change: Any, entry: ConfigEntry) -> None:
        """An integration started, stopped or was removed: read the sources once it has settled."""
        self._catalog = None
        if entry.entry_id != self.entry.entry_id and self._soon is None:
            self._soon = async_call_later(self.hass, SETTLE_SECONDS, self._settled)

    @callback
    def _settled(self, _now: Any) -> None:
        self._soon = None
        self.check()

    @callback
    def check(self, _now: Any = None) -> None:
        """Read the sources and publish them; a reading that fails is logged once and tried again."""
        self.effects.run("source_watch", self._check, dt_util.utcnow().timestamp())

    def _check(self, now: float) -> None:
        if self._catalog is None:
            found = source_catalog(self.hass, self.entry)
            self._catalog = found, contributors(self.hass, found)
        catalog, known = self._catalog
        # Until Home Assistant has started, an integration that does not answer may only be starting.
        started = self.runtime.source_states.started_at is not None
        rows: list[dict[str, Any]] = []
        at_fault: dict[str, str] = {}
        failing: dict[tuple[str, str], Failure] = {}
        for held in catalog:
            row = listener_source(self.hass, self.entry) if held["key"] == LISTENER_SOURCE else held
            if row["key"] == LISTENER_SOURCE:
                if row["enabled"]:
                    # An agent says itself that it is away, or why it does not listen.
                    quiet = self.runtime.agent_watch.quiet_listeners()
                    row["listeners"] = [item for item in row["listeners"] if item["id"] not in quiet]
                if not row["listeners"]:
                    # A listener is optional: without one there is no source to speak of.
                    continue
            health, failures, lasting = self._health(row, known.get(row["key"]), now, started)
            failing.update({(row["key"], connection): failure for connection, failure in failures.items()})
            at_fault.update(dict.fromkeys(lasting, row["key"]))
            rows.append({"key": row["key"], "name": row["name"], "native": row["native"], "provides": row["provides"], **health})
        self._failing = failing
        self._tell(rows, now, started)
        changed = at_fault != self.runtime.failing_connections
        self.runtime.failing_connections = at_fault
        self.runtime.publish_fields(sources=rows)
        if changed:
            # The equipment left without news by a source says so at once, and no longer once it answers.
            self.runtime.request_refresh(None)

    def _health(self, row: Mapping[str, Any], contributor: Contributor | None, now: float,
                started: bool) -> tuple[dict[str, Any], dict[str, Failure], tuple[str, ...]]:
        """The state of one source as it is published, its connections that fail, and those that fail for good."""
        key = row["key"]
        if not row["enabled"]:
            return {"state": OFF}, {}, ()
        found, total = failing_connections(self.hass, row, contributor, now) if started else ({}, 0)
        if found and contributor is not None and contributor.single_device:
            # The device it follows is away: its own state says it, and nothing of the network is lost.
            away = len(found) == total and UNDECIDED not in found.values()
            return {"state": ACTIVE, **({"reason": DEVICE_AWAY} if away else {})}, {}, ()
        told = self.runtime.source_failures.get(key)
        failures: dict[str, Failure] = {}
        for connection, failure in found.items():
            held = self._failing.get((key, connection))
            if failure is UNDECIDED:
                # What was known holds: a new attempt is no answer. After a restart, what was told is known.
                if held is None and told is None:
                    continue
                failures[connection] = held or Failure(SETUP, told)
                continue
            first = failure.since if failure.since is not None else now
            failures[connection] = Failure(failure.reason, min(first, held.since) if held and held.since is not None else first)
        lasting = {connection: failure for connection, failure in failures.items()
                   if told is not None or now - (failure.since or now) >= HOLD_SECONDS}
        if lasting:
            whole = len(lasting) == total
            since = min(failure.since or now for failure in lasting.values())
            return {"state": FAILING if whole else PARTIAL,
                    "reason": Counter(failure.reason for failure in lasting.values()).most_common(1)[0][0],
                    "since": since if told is None else min(told, since),
                    **({} if whole and total == 1 else {"failing": len(lasting), "total": total})}, failures, tuple(lasting)
        if reason := silence_of(row, contributor):
            return {"state": SILENT, "reason": reason,
                    **({"count": contributor.trackers_off} if reason == TRACKERS_OFF and contributor else {})}, failures, ()
        return {"state": ACTIVE}, failures, ()

    def _tell(self, rows: list[dict[str, Any]], now: float, started: bool) -> None:
        """Tell the Journal the sources that fail for good and those that answer again, once each."""
        if not started:
            return
        told = self.runtime.source_failures
        failing = {row["key"]: row for row in rows if row["state"] in (FAILING, PARTIAL)}
        listed = {row["key"]: row for row in rows if row["state"] != OFF}
        kept = dict(told)
        for key, row in failing.items():
            if key not in told:
                kept[key] = row["since"]
                _LOGGER.warning("Network source fails: source=%s, reason=%s, connections=%d/%d",
                                key, row["reason"], row.get("failing", 1), row.get("total", 1))
                self._line("source_failed", row, {name: row[name] for name in ("reason", "failing", "total", "since") if name in row}, now)
        for key, since in told.items():
            if key in failing:
                continue
            del kept[key]
            if key in listed:
                # A source turned off, or removed from Home Assistant, did not come back.
                _LOGGER.info("Network source answers again: source=%s", key)
                self._line("source_recovered", listed[key], {"since": since}, now)
        if kept != told:
            self.runtime.source_failures = kept
            self.runtime.save_kept(1)

    def _line(self, kind: str, row: Mapping[str, Any], facts: Mapping[str, Any], now: float) -> None:
        record_change(self.hass, self.entry.entry_id, kind, key=f"source:{row['key']}", name=row["name"],
                      sources=[row["key"]], occurred_at=now, facts=facts)

    async def contributions(self) -> dict[str, dict[str, int]]:
        """What each source brings now, by source: counts of equipment or of devices, never of zero.

        ``present``: the devices its trackers say are there; ``address``, ``maker``: the equipment
        whose address or manufacturer comes from it; ``tested``, ``services``, ``measured``: the
        equipment it says answers, the services it watches, the equipment it measures;
        ``described``: the equipment linked to one of its devices; ``internet``: the readings of the
        Internet access chosen among its sensors; ``announced``: the equipment
        heard announcing itself on the local network. Read when the detail of a source is open, never published: these counts move all the time.
        """
        found: dict[str, Counter[str]] = {}
        entities, devices = er.async_get(self.hass), dr.async_get(self.hass)

        def add(key: str | None, what: str, count: int = 1) -> None:
            if key and count:
                found.setdefault(key, Counter())[what] += count

        def platform(entity_id: str | None) -> str | None:
            entry = entities.async_get(entity_id) if entity_id else None
            if entry is None:
                return None
            return LISTENER_SOURCE if listener_object(entry) is not None else entry.platform

        for key, contributor in (self._catalog[1] if self._catalog else {}).items():
            add(key, "present", sum(1 for connection in contributor.connections for tracker in connection.trackers
                                    if (state := self.hass.states.get(tracker)) is not None and state.state == "home"))
        for row in self.runtime.snapshot.get("nodes", ()):
            add(row.get("ip_source"), "address")
            add((row.get("identity") or {}).get("manufacturer_source"), "maker")
        domains = {item.entry_id: item.domain for item in self.hass.config_entries.async_entries()}
        for node in self.runtime.topology.nodes.values():
            add(platform(node.state_entity), "tested")
            for service in node.service_entities:
                add(platform(service), "services")
            for source in {platform(node.power_sensor), platform(node.power_switch), platform(node.traffic_sensor)}:
                add(source, "measured")
            if node.device_id and (device := devices.async_get(node.device_id)) is not None:
                for domain in {domains.get(entry_id) for entry_id in device_entry_ids(device)}:
                    add(domain, "described")
        for entity_id in wan_entities(wan_settings(self.entry.options)):
            add(platform(entity_id), "internet")
        for key, addresses in (await announcing_addresses(self.hass, self.entry.options.get(DISABLED_SOURCES, ()))).items():
            add(key, "announced", sum(node.ip is not None and str(node.ip) in addresses for node in self.runtime.topology.nodes.values()))
        return {key: dict(counts) for key, counts in found.items()}
