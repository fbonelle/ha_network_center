"""Maintenance, intentional power off and the other state kept across restarts.

What an administrator paused or declared switched off, with its expiry, and the local
operational state saved beside it. Mixed into the runtime class.
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Iterable, Mapping
from time import monotonic
from typing import TYPE_CHECKING, Any, NamedTuple
from uuid import UUID

from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from ..model.alert_rules import DailyDigests
from ..model.finite import is_finite
from ..model.spans import span
from ..model.thresholds import LAST_RADIO_DAYS
from ..model.topology import Topology
from ..model.uplinks import Uplinks
from ..storage.journal import record_change
from .attachment_changes import AttachmentTracker
from .named_access_points import NamedAccessPoints
from .radio_changes import RadioChangeTracker
from .source_watch import restore_failures

_LOGGER = logging.getLogger(__name__)

#: The longest a maintenance with an end may last, from now: seven days.
MAX_MAINTENANCE_SECONDS = 604_800
#: How maintenances stand, None being the one of the whole network: whether each holds, and when it ends.
type Maintenances = dict[UUID | None, tuple[bool, float | None]]


class MaintenanceChange(NamedTuple):
    """What a change of maintenance wrote, and what stood before it."""

    written: Maintenances
    former: Maintenances


class MaintenanceState:
    """Maintenance, intentional power off and the other state kept across restarts. Mixed into the runtime class."""

    _links_saved_at: float
    _last_radio_saved: dict[UUID, float]
    attachments: AttachmentTracker
    radio_changes: RadioChangeTracker
    uplinks: Uplinks
    source_failures: dict[str, float]
    entry_id: str
    digests: DailyDigests
    global_maintenance: bool
    global_maintenance_until: float | None
    hass: HomeAssistant
    last_answer: dict[UUID, float]
    last_seen: dict[UUID, float]
    last_export: float | None
    last_link: dict[UUID, tuple[str, float, float | None]]
    last_radio: dict[UUID, tuple[str, float]]
    named_access_points: NamedAccessPoints
    radio_seen: dict[UUID, tuple[str, float]]
    link_unknown_since: dict[UUID, float]
    maintenance: dict[UUID, float | None]
    maintenance_store: Any
    # When the write that waits is made; none while nothing waits.
    _write_due: float | None
    snapshot: dict[str, Any]
    switched_off: dict[UUID, float]
    thresholds: dict[str, float]
    topology: Topology

    if TYPE_CHECKING:
        # Defined by the runtime class this is mixed into.
        def publish_fields(self, **fields: Any) -> None: ...
        def forget_outages(self, present: Collection[str]) -> None: ...
        def refresh(self, _event: Any = None) -> None: ...

    def restore_maintenance(self, data: Mapping[str, Any]) -> None:
        """Apply stored maintenance windows, skipping anything a damaged file cannot express.

        A damaged file must never prevent setup: invalid entries are dropped with a warning and
        the cleaned windows are written back on the next maintenance change.
        """
        def valid_until(value: Any) -> bool:
            """Return whether a stored end time is absent or a finite number."""
            return value is None or is_finite(value)

        rejected = 0
        if not isinstance(data, dict):
            data, rejected = {}, 1
        enabled = data.get("global_enabled", False)
        until = data.get("global_until")
        if not isinstance(enabled, bool) or not valid_until(until):
            enabled, until = False, None
            rejected += 1
        nodes = data.get("nodes", {})
        if not isinstance(nodes, dict):
            nodes = {}
            rejected += 1
        maintenance = {}
        for node_id, node_until in nodes.items():
            try:
                key = UUID(node_id)
            except (AttributeError, TypeError, ValueError):
                rejected += 1
                continue
            if not valid_until(node_until):
                rejected += 1
                continue
            maintenance[key] = node_until
        self.global_maintenance = enabled
        self.global_maintenance_until = until if enabled else None
        self.maintenance = maintenance
        declared = data.get("switched_off", {})
        if not isinstance(declared, dict):
            declared = {}
            rejected += 1
        switched_off = {}
        for node_id, since in declared.items():
            try:
                key = UUID(node_id)
            except (AttributeError, TypeError, ValueError):
                rejected += 1
                continue
            if not is_finite(since):
                rejected += 1
                continue
            switched_off[key] = since
        self.switched_off = switched_off
        self.last_answer, self.last_seen = {}, {}
        for kept, name in ((self.last_answer, "last_answer"), (self.last_seen, "last_seen")):
            times = data.get(name, {})
            for node_id, at in (times.items() if isinstance(times, dict) else ()):
                try:
                    key = UUID(node_id)
                except (AttributeError, TypeError, ValueError):
                    rejected += 1
                    continue
                if is_finite(at):
                    kept[key] = at
                else:
                    rejected += 1
        radios = data.get("last_radio", {})
        self.last_radio = {}
        for node_id, value in (radios.items() if isinstance(radios, dict) else ()):
            try:
                key, (ap, at) = UUID(node_id), value
                UUID(ap)
            except (AttributeError, TypeError, ValueError):
                rejected += 1
                continue
            if is_finite(at):
                self.last_radio[key] = (ap, at)
                self._last_radio_saved[key] = at
            else:
                rejected += 1
        rejected += self._restore_links(data)
        rejected += self.named_access_points.restore(data.get("agreed_bssids"))
        exported = data.get("last_export")
        valid_export = exported is None or is_finite(exported)
        self.last_export = exported if valid_export else None
        rejected += not valid_export
        # The Wi-Fi attachment each client held before the restart: a value that comes back
        # afterwards is compared with it rather than taken as a new starting point.
        rejected += self.attachments.restore(data.get("attachments"), {str(node_id): node_id for node_id in self.topology.nodes})
        # The channel and the protection each radio announced before the restart, kept the same way.
        rejected += self.radio_changes.restore(data.get("radio_changes"))
        rejected += self.radio_changes.restore_moves(data.get("radio_moves"))
        rejected += self.uplinks.restore(data.get("uplinks"), {str(node_id): node_id for node_id in self.topology.nodes})
        # The failing sources the Journal was told of: a start does not tell them again.
        self.source_failures, damaged = restore_failures(data.get("source_failures"), dt_util.utcnow().timestamp())
        rejected += damaged
        if rejected:
            _LOGGER.warning("Ignored damaged maintenance data: rejected_entries=%d", rejected)

    def _restore_links(self, data: Mapping[str, Any]) -> int:
        """Restore the last detected links, the last radio readings of the router trackers and since when the
        other links are unknown; returns the entries rejected."""
        rejected = 0
        links = data.get("last_link", {})
        self.last_link = {}
        for node_id, value in (links.items() if isinstance(links, dict) else ()):
            try:
                key, (link, at, *rest) = UUID(node_id), value
            except (AttributeError, TypeError, ValueError):
                rejected += 1
                continue
            band = rest[0] if rest and is_finite(rest[0]) else None
            if link in ("wired", "wifi") and is_finite(at):
                self.last_link[key] = (link, at, band)
            else:
                rejected += 1
        seen = data.get("radio_seen", {})
        self.radio_seen = {}
        for node_id, value in (seen.items() if isinstance(seen, dict) else ()):
            try:
                key, (tracker, at) = UUID(node_id), value
            except (AttributeError, TypeError, ValueError):
                rejected += 1
                continue
            if isinstance(tracker, str) and tracker.startswith("device_tracker.") and is_finite(at):
                self.radio_seen[key] = (tracker, at)
            else:
                rejected += 1
        unknown = data.get("link_unknown_since", {})
        self.link_unknown_since = {}
        for node_id, at in (unknown.items() if isinstance(unknown, dict) else ()):
            try:
                key = UUID(node_id)
            except (AttributeError, TypeError, ValueError):
                rejected += 1
                continue
            if is_finite(at):
                self.link_unknown_since[key] = at
            else:
                rejected += 1
        return rejected

    @callback
    def save_kept(self, delay: float) -> None:
        """Write what is kept here within ``delay`` seconds, together with what already waits.

        Home Assistant's delayed write starts again at each request: the time of an answer, which
        moves at every reading, would put off without end the maintenance an administrator has just
        set. The earliest moment asked holds, and Home Assistant writes what waits when it stops.
        """
        due = monotonic() + delay
        if self._write_due is not None and self._write_due <= due:
            return
        self._write_due = due
        self.maintenance_store.async_delay_save(self._kept_to_write, delay)

    def _kept_to_write(self) -> dict[str, Any]:
        """What the store writes now: the next request is another write."""
        self._write_due = None
        return self.maintenance_payload()

    def maintenance_payload(self) -> dict[str, Any]:
        """Return the maintenance windows in their stored form."""
        return {
            "global_enabled": self.global_maintenance,
            "global_until": self.global_maintenance_until,
            "nodes": {str(node_id): until for node_id, until in self.maintenance.items()},
            "switched_off": {str(node_id): since for node_id, since in self.switched_off.items()},
            "last_answer": {str(node_id): at for node_id, at in self.last_answer.items()},
            "last_seen": {str(node_id): at for node_id, at in self.last_seen.items()},
            "last_radio": {str(node_id): [ap, at] for node_id, (ap, at) in self.last_radio.items()},
            "last_link": {str(node_id): [link, at, band] for node_id, (link, at, band) in self.last_link.items()},
            "radio_seen": {str(node_id): [tracker, at] for node_id, (tracker, at) in self.radio_seen.items()},
            "link_unknown_since": {str(node_id): at for node_id, at in self.link_unknown_since.items()},
            "agreed_bssids": self.named_access_points.export(self.topology.declared_radios.radios),
            "last_export": self.last_export,
            "attachments": self.attachments.export(),
            "radio_changes": self.radio_changes.export(),
            "radio_moves": self.radio_changes.export_moves(),
            "uplinks": self.uplinks.export(),
            "source_failures": dict(self.source_failures),
        }

    @callback
    def expire_maintenance(self, now: float) -> None:
        """End maintenance windows that have expired or whose equipment was removed."""
        active = {
            node_id: until for node_id, until in self.maintenance.items()
            if node_id in self.topology.nodes and (until is None or until > now)
        }
        expired_global = (
            self.global_maintenance_until is not None and self.global_maintenance_until <= now
        )
        self.last_answer = {node_id: at for node_id, at in self.last_answer.items() if node_id in self.topology.nodes}
        self.last_seen = {node_id: at for node_id, at in self.last_seen.items() if node_id in self.topology.nodes}
        self.last_radio = {node_id: (ap, at) for node_id, (ap, at) in self.last_radio.items()
                           if node_id in self.topology.nodes and UUID(ap) in self.topology.nodes
                           and now - at < self.thresholds[LAST_RADIO_DAYS] * 86400}
        self.last_link = {node_id: (link, at, band) for node_id, (link, at, band) in self.last_link.items()
                          if node_id in self.topology.nodes and now - at < self.thresholds[LAST_RADIO_DAYS] * 86400}
        self.radio_seen = {node_id: (tracker, at) for node_id, (tracker, at) in self.radio_seen.items()
                           if node_id in self.topology.nodes and now - at < self.thresholds[LAST_RADIO_DAYS] * 86400}
        self.link_unknown_since = {node_id: at for node_id, at in self.link_unknown_since.items() if node_id in self.topology.nodes}
        declared = {node_id: since for node_id, since in self.switched_off.items() if node_id in self.topology.nodes}
        if declared != self.switched_off:
            _LOGGER.info("Intentional power off removed with its equipment: count=%d", len(self.switched_off) - len(declared))
            self.switched_off = declared
            self.save_kept(1)
        if active != self.maintenance or expired_global:
            _LOGGER.info("Maintenance windows ended or removed: nodes=%d, global_expired=%s",
                         len(self.maintenance) - len(active), expired_global)
            self.maintenance = active
            if expired_global:
                self.global_maintenance = False
                self.global_maintenance_until = None
            self.save_kept(1)

    @callback
    def forget_removed(self) -> None:
        """Drop at once what is kept of the equipment that left the topology, and save it.

        A refresh does it too, but the trackers follow none while supervision is paused.
        """
        self.expire_maintenance(dt_util.utcnow().timestamp())
        self.attachments.forget(self.topology.nodes)
        present = {str(node_id) for node_id in self.topology.nodes}
        self.radio_changes.forget({key for key in (*self.radio_changes.held, *self.radio_changes.candidate) if key[1] in present})
        self.uplinks.keep([node_id for node_id in self.uplinks.known if node_id in self.topology.nodes])
        self.digests.forget_removed(present)
        self.forget_outages(present)
        self.save_kept(1)

    def _maintenances(self, keys: Iterable[UUID | None]) -> Maintenances:
        """How the maintenance of these equipment stands now."""
        return {key: (self.global_maintenance, self.global_maintenance_until) if key is None else
                (key in self.maintenance, self.maintenance.get(key)) for key in keys}

    def _write_maintenances(self, changed: Maintenances) -> None:
        """Put these maintenances as they are told, in one change: one refresh and one write."""
        for key, (held, until) in changed.items():
            if key is None:
                self.global_maintenance, self.global_maintenance_until = held, until
            elif held:
                self.maintenance[key] = until
            else:
                self.maintenance.pop(key, None)
        self.save_kept(1)
        self.refresh()

    @callback
    def set_maintenance(self, enabled: bool, *node_ids: UUID, duration: int | None = None, extend: int | None = None) -> MaintenanceChange:
        """Start, extend or end the maintenance of these equipment, or of the whole network when none is named.

        ``duration`` counts from now; ``extend`` adds to what is left of each maintenance, and one
        without an end keeps none. Returns what was written and what it replaced, for ``undo_maintenance``.
        """
        now = dt_util.utcnow().timestamp()

        def ends(held: bool, end: float | None) -> float | None:
            if extend is None:
                return now + duration if duration is not None else None
            return None if held and end is None else min(max(end or now, now) + extend, now + MAX_MAINTENANCE_SECONDS)

        former = self._maintenances(node_ids or (None,))
        written: Maintenances = {key: (True, ends(*held)) if enabled else (False, None) for key, held in former.items()}
        _LOGGER.info("Maintenance changed: scope=%s, count=%d, enabled=%s, %s=%s", "node" if node_ids else "network", len(node_ids), enabled,
                     "duration" if extend is None else "extended", span((duration if extend is None else extend) if enabled else None))
        self._write_maintenances(written)
        return MaintenanceChange(written, former)

    @callback
    def undo_maintenance(self, change: MaintenanceChange) -> bool:
        """Give each maintenance back as it stood before a change; False, writing nothing, when one changed since.

        So it is when one of the equipment left the tree. One that would have ended meanwhile
        does not start again.
        """
        if self._maintenances(change.written) != change.written or any(key is not None and key not in self.topology.nodes for key in change.written):
            return False
        now = dt_util.utcnow().timestamp()
        _LOGGER.info("Maintenance change undone: scope=%s, count=%d, held before=%d", "network" if None in change.written else "node",
                     len(change.former), sum(held for held, _ in change.former.values()))
        self._write_maintenances({key: (True, until) if held and (until is None or until > now) else (False, None)
                                  for key, (held, until) in change.former.items()})
        return True

    @callback
    def set_switched_off(self, node_id: UUID, enabled: bool) -> None:
        """Declare one equipment switched off on purpose, or withdraw that declaration."""
        declared = node_id in self.switched_off
        if enabled:
            self.switched_off[node_id] = dt_util.utcnow().timestamp()
        else:
            self.switched_off.pop(node_id, None)
        _LOGGER.info("Intentional power off changed: enabled=%s, declared=%d", enabled, len(self.switched_off))
        if enabled != declared and (node := self.topology.nodes.get(node_id)) is not None:
            record_change(self.hass, self.entry_id, "switched_off" if enabled else "switched_off_withdrawn",
                          key=str(node_id), name=node.name, sources=["panel"], node=str(node_id))
        self.save_kept(1)
        self.refresh()

    @callback
    def record_export(self) -> None:
        """Remember a YAML export and show its time at once, even while supervision is paused."""
        self.publish_fields(last_export=dt_util.utcnow().timestamp())
        self.save_kept(1)

    def _entry_options(self, entry_id: str | None) -> Mapping[str, Any]:
        """Options of another integration's config entry, read only to explain missing evidence."""
        entry = self.hass.config_entries.async_get_entry(entry_id) if entry_id else None
        return entry.options if entry else {}

    def still_switched_off(self, node_id: UUID, observation: Any) -> bool:
        """Return whether a declared power off still holds, ending it on a fresh answer.

        Only host reachability observed after the declaration ends it: a service probe or a
        reading older than the decision says nothing about the equipment being back.
        """
        if (since := self.switched_off.get(node_id)) is None:
            return False
        if observation and observation.reachable and not observation.service and observation.observed_at > since:
            self.switched_off.pop(node_id)
            self.save_kept(1)
            _LOGGER.info("Intentional power off ended: equipment answered again")
            if (node := self.topology.nodes.get(node_id)) is not None:
                record_change(self.hass, self.entry_id, "switched_off_ended", key=str(node_id), name=node.name,
                              sources=[], node=str(node_id), occurred_at=observation.observed_at)
            return False
        return True
