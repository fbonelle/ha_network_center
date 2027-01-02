"""Alerts of the runtime: absence timers, outages of the Internet access, scoped rules, and their delivery.

The runtime evaluates absences on each supervision tick. What an alert has to say is kept as
an ``Outage`` until everybody it concerns knows of it (see ``alert_outages``); a message is
written from the outages when it leaves, one per recipient, with everything there is to tell
at that moment. A recipient out of reach is tried again for a day, while Home Assistant shows
the alert. Nothing is sent during the silent hours: one message follows them.
"""

from __future__ import annotations

import asyncio
import logging
from asyncio import Lock, Task
from collections.abc import Collection, Iterable, Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID, uuid4

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from ..const import VERSION
from ..model.alert_rules import DEFAULT_SCOPE, DailyDigests, effective_rule, quiet_now
from ..model.health import under_maintenance
from ..model.models import Node, Status
from ..model.spans import span
from ..model.topology import Topology
from ..model.uplinks import Uplinks
from ..sources.listener_versions import ListenerVersion
from ..sources.organization import organization
from ..storage.journal import has_started, journal_committed, record_change
from ..storage.stored_records import Notice
from .absence_alerts import Absence, checkpoint, due_alerts
from .alert_messages import Item, Writer, escaped
from .alert_outages import DEFAULT_ORIGIN, GIVE_UP_SECONDS, INTERNET_ORIGIN, LOCAL, Outage, Reach, What
from .alert_settings import AlertSettings, allowed_absence, important_nodes
from .notifications import send_alert
from .version_notice import VersionNotices, version_message

_LOGGER = logging.getLogger(__name__)

# How long the first alert of a message waits for the others: equipment that stop together
# are seen to stop a few readings apart.
GROUP_SECONDS = 30


class AlertQueue:
    """Alerts of one runtime; mixed into the runtime class."""

    hass: HomeAssistant
    entry_id: str
    topology: Topology
    health: dict[UUID, Any]
    snapshot: dict[str, Any]
    node_evidence: dict[str, dict[str, Any]]
    setting_changes: frozenset[UUID]
    offline_since: dict[str, float]
    paused_since: float | None
    global_maintenance: bool
    wan: dict[str, Any] | None
    lan_summary: Any
    alert_rules: dict[str, Any]
    alerts: AlertSettings
    address_alert: dict[str, Any]
    rule_scopes: dict[UUID, str]
    rule_text: dict[str, str]
    alert_writer: Writer
    # The versions of the Wi-Fi listeners at the last refresh, what was told of them and the words to tell it.
    listener_versions: list[ListenerVersion]
    version_notices: VersionNotices
    version_text: dict[str, str]
    digests: DailyDigests
    # The access points on a cable, and since when each has gone on without it.
    uplinks: Uplinks
    absences: dict[UUID, Absence]
    absence_store: Any
    absence_boot: float
    absence_last_tick: float
    absence_saved_at: float
    absence_signature: dict[UUID, dict[str, Any]]
    alert_delivery_lock: Lock
    # What there is to tell, and the notifications of the rules and of the address alert, already written.
    outages: list[Outage]
    pending_notices: dict[str, Notice]
    # The recipients out of reach, and the start of the Internet outage being observed.
    reaches: dict[str, Reach]
    internet_since: float | None
    # What Home Assistant shows of the outages now, so that it is written only when it changes.
    alert_shown: tuple[str, str] | None
    # The equipment named by the last notification of what came back.
    alert_returned: set[str]
    delivery_task: Task[None] | None
    alerts_ready: bool
    # Set at unload: the alert being sent finishes, the others stay queued for the next start.
    delivery_closing: bool = False
    # Whether the alert store could not be written: said once, and the alerts leave all the same.
    alert_store_failed: bool = False
    # The equipment an alert covers, by its delay in minutes, and the key they were computed for.
    covered: dict[UUID, tuple[int, str | None]]
    _alert_cache: tuple[tuple[Any, ...], Mapping[UUID, Node]] | None = None

    # The common settings as the panel reads them, and the recipients that did not get their alerts.
    alert_settings: dict[str, Any]
    alerts_unreached: list[dict[str, Any]]
    _settings_key: tuple[Any, ...] | None = None
    _important: frozenset[UUID] = frozenset()

    if TYPE_CHECKING:
        # Defined by the runtime class this is mixed into.
        def publish_fields(self, **fields: Any) -> None: ...

    def absence_payload(self) -> dict[str, Any]:
        return {**checkpoint(self.absences, self.absence_last_tick), "outages": [outage.stored() for outage in self.outages],
                "notices": {token: dict(notice) for token, notice in self.pending_notices.items()},
                "recipients": {target: reach.stored() for target, reach in self.reaches.items()}, "internet_since": self.internet_since,
                "versions": dict(self.version_notices.told)}

    # Which equipment alerts, after how long, and whom -------------------------------------

    def _alert_nodes(self, networks: Mapping[UUID, str] | None = None) -> Mapping[UUID, Node]:
        """The equipment with the delay that applies to each: its own, a rule's, or the one of the important ones."""
        default = self.alerts.outage_minutes if self.alerts.outage else None
        if not self.alert_rules:
            # Without a rule nothing but the tree and the settings decides: computed once for both.
            computed = (self.topology, self.alerts)
            if self._alert_cache is None or self._alert_cache[0] != computed:
                self.rule_scopes = {}
                nodes = dict(self.topology.nodes)
                for node_id in important_nodes(self.topology) if default else ():
                    nodes[node_id], scope = effective_rule(nodes[node_id], {}, {}, None, default)
                    if scope:
                        self.rule_scopes[node_id] = scope
                self._alert_cache = (computed, nodes)
                self._cover(nodes)
            return self._alert_cache[1]
        self._alert_cache = None
        self.rule_scopes = {}
        important = important_nodes(self.topology) if default else frozenset()
        effective = {}
        for key, node in self.topology.nodes.items():
            effective[key], scope = self._ruled(node, self.alert_rules, networks, default if key in important else None)
            if scope:
                self.rule_scopes[key] = scope
        self._cover(effective)
        return effective

    def _ruled(self, node: Node, rules: Mapping[str, Any], networks: Mapping[UUID, str] | None, default: int | None) -> tuple[Node, str | None]:
        """An equipment with the delay that applies to it, and where that delay comes from."""
        network = (networks or self.topology.network_routers).get(node.node_id) or node.assigned_router_id or next(
            (parent for parent in self.topology.path(node.node_id, self.topology.roots[node.node_id])
             if self.topology.nodes[parent].node_type in {"gateway", "router"}), None)
        return effective_rule(node, rules, organization(self.hass, node, self.entry_id), network, default)

    def inherited_alert(self, node_id: UUID) -> tuple[int, str | None]:
        """What tells the absence of an equipment that sets no delay of its own: the delay, zero for none, and the rule or the default it comes from."""
        node = replace(self.topology.nodes[node_id], individual_delay=False, absence_alert_minutes=0)
        default = self.alerts.outage_minutes if self.alerts.outage and node_id in important_nodes(self.topology) else None
        ruled, scope = self._ruled(node, self.alert_rules, None, default)
        return ruled.absence_alert_minutes, scope

    def ruled_by(self, scope: str) -> int:
        """How many supervised equipment a rule decides for, or would once it exists: those with a delay of their own follow none."""
        rules = {**self.alert_rules, scope: self.alert_rules.get(scope) or {"minutes": 0}}
        return sum(1 for node in self.topology.nodes.values()
                   if node.importance != "ignored" and not node.individual_delay and not node.absence_alert_minutes
                   and self._ruled(node, rules, None, None)[1] == scope)

    def _cover(self, effective: Mapping[UUID, Node]) -> None:
        self.covered = {key: (node.absence_alert_minutes, self._origin(key)) for key, node in effective.items()
                        if node.absence_alert_minutes and node.importance != "ignored"}

    def _origin(self, node_id: UUID) -> str | None:
        """Where the recipients of an equipment come from: a rule, the default, or None for its own delay."""
        node = self.topology.nodes[node_id]
        return None if node.individual_delay or node.absence_alert_minutes else self.rule_scopes.get(node_id)

    def read_alert_settings(self) -> dict[str, Any]:
        """The common settings for the panel, with the equipment they tell of by default."""
        if self._settings_key != (key := (self.topology, self.alerts)):
            self._settings_key = key
            self._important = important_nodes(self.topology)
            self.alert_settings = {**self.alerts.payload(), "important": sorted(map(str, self._important))}
        return self.alert_settings

    def alert_payload(self, node: Node) -> dict[str, Any]:
        """The alert of an equipment as its row says it, or nothing: after how long, whom, and why."""
        if (found := self.covered.get(node.node_id)) is None:
            if allowed_absence(node) and node.importance != "ignored":
                return {"alert": {"minutes": 0, "targets": [], "reason": "sleeps"}}
            # An important equipment nothing tells about says what silences it: its own delay of zero, or a rule without one.
            self.read_alert_settings()
            if not (self.alerts.outage and node.node_id in self._important):
                return {}
            return {"alert": {"minutes": 0, "targets": [], **({"reason": "own"} if node.individual_delay else self._rule_reason(node.node_id))}}
        minutes, origin = found
        targets = [target for target in self.recipients(origin, node) if target != LOCAL]
        reason = {"reason": "own"} if origin is None else {"reason": "important"} if origin == DEFAULT_SCOPE else self._rule_reason(node.node_id)
        return {"alert": {"minutes": minutes, "targets": targets, **reason}}

    def _rule_reason(self, node_id: UUID) -> dict[str, Any]:
        """A rule decides, and which one: what it is about, under its present name."""
        scope = self.rule_scopes.get(node_id)
        return {"reason": "rule", **({"rule": {"scope": scope, "name": self.scope_name(scope)}} if scope else {})}

    def recipients(self, origin: str | None, node: Node | None = None) -> tuple[str, ...]:
        """Who is told, as set now: the recipient of the rule or of the record, else the common ones, else Home Assistant."""
        if origin == "address":
            own = self.address_alert.get("target")
        elif origin is None:
            own = node.absence_notify_target if node is not None else None
        else:
            own = self.alert_rules.get(origin, {}).get("target")
        return (own,) if own else self.alerts.targets or (LOCAL,)

    def _quiet(self, origin: str | None) -> bool:
        """Whether the silent hours of an alert hold it back now: those of its rule, else the common ones."""
        rule = self.alert_rules.get(origin, {}) if origin else {}
        return quiet_now(self.alerts.quiet_hours(rule), dt_util.now())

    # What happened -----------------------------------------------------------------------

    def _advance_absences(self, now: float, observations: list[Any], networks: Mapping[UUID, str] | None = None) -> None:
        recovered: list[tuple[Node, float]] = []
        fresh = {obs.node_id for obs in observations if self.absence_boot <= obs.observed_at <= now < obs.expires_at
                 and obs.node_id in self.health
                 and self.health[obs.node_id].source == obs.source
                 and obs.reachable == (self.health[obs.node_id].own == "online")}
        fresh.update(key for key, state in self.health.items() if state.reason == "checkin_overdue"
                     and (state.last_checkin or 0) >= self.absence_boot)
        self.absence_last_tick = now
        local_time = dt_util.now()
        day = local_time.date().isoformat()
        quiet = {scope: {**rule, **self.alerts.quiet_hours(rule)} for scope, rule in self.alert_rules.items()}
        for scope, stamp, counts in self.digests.roll(quiet, day, local_time):
            self._deliver_group(scope, f"ha_network_center_{self.entry_id}_{scope}_{stamp}",
                self.rule_text["digest"] + " · " + self.scope_name(scope),
                stamp + " · " + " · ".join(f"{self.rule_text[key]}: {count}" for key, count in counts.items()))
        effective = self._alert_nodes(networks)
        alerts = due_alerts(self.absences, self.topology, self.health, now, recovered, fresh, effective)
        for node in alerts:
            self._absence_started(node, now)
        for node, started in recovered:
            self._absence_ended(node, started, now)
        self._drop_orphans()
        self._advance_uplinks(now, effective)
        self._advance_internet(now)
        signature = {key: episode.snapshot() for key, episode in self.absences.items()}
        # The time an absence has lasted is saved each minute, for a restart, while it still counts towards its alert.
        # Once the alert has left, or while the absence waits for evidence, nothing of it moves: the store is left alone.
        counting = any(item["due"] is not None for item in signature.values())
        if signature != self.absence_signature or (counting and now - self.absence_saved_at >= 60):
            self.absence_signature = signature
            self.absence_saved_at = now
            self.absence_store.async_delay_save(self.absence_payload, 1)
        self.schedule_delivery(now)

    def _open(self, node_id: str | None, what: What = "absence") -> Outage | None:
        return next((outage for outage in self.outages if outage.node == node_id and outage.what == what and outage.until is None), None)

    def _absence_started(self, node: Node, now: float) -> None:
        episode, origin = self.absences[node.node_id], self._origin(node.node_id)
        outage = Outage(str(node.node_id), origin, episode.started if episode.started is not None else now, now,
                        self.health[node.node_id].source or "supervision", recovery=node.absence_notify_recovery)
        outage.line("absence_alert")
        self._news(outage)
        self._count(origin, "minutes")
        _LOGGER.info("Equipment absence transition: kind=absence_alert, delay=%s", span(node.absence_alert_minutes * 60))

    def _absence_ended(self, node: Node, started: float, now: float) -> None:
        origin = self._origin(node.node_id)
        outage = self._open(str(node.node_id))
        if outage is None:
            # Told by a version that kept no trace of whom: those it would have told are.
            outage = Outage(str(node.node_id), origin, started, now, told=set(self.recipients(origin, node)))
            self.outages.append(outage)
        outage.recovery = node.absence_notify_recovery
        outage.source = self.health[node.node_id].source or "supervision"
        outage.end(now)
        outage.line("absence_recovered")
        self._sooner(now)
        self._count(origin, "recovery")
        _LOGGER.info("Equipment absence transition: kind=absence_recovered, delay=%s", span(node.absence_alert_minutes * 60))

    def _count(self, origin: str | None, kind: str) -> None:
        if origin and self.alert_rules.get(origin, {}).get("digest"):
            self.digests.record(origin, kind, dt_util.now().date().isoformat())

    def _news(self, outage: Outage) -> None:
        self.outages.append(outage)
        self._sooner(outage.at)

    def _sooner(self, now: float) -> None:
        """Something new to tell: a recipient out of reach is tried again without waiting for its hour."""
        for reach in self.reaches.values():
            reach.next = min(reach.next, now + GROUP_SECONDS)

    def _drop_orphans(self) -> None:
        """An absence that ended without a return is told nobody: maintenance, a setting, an equipment removed or no longer covered."""
        self.outages = [outage for outage in self.outages if outage.until is not None or outage.node is None or outage.what != "absence"
                        or (UUID(outage.node) in self.absences and self.absences[UUID(outage.node)].notified_at is not None)]

    def _advance_uplinks(self, now: float, effective: Mapping[UUID, Node]) -> None:
        """Tell of the access points that go on by Wi-Fi without their cable, like an important equipment that no longer answers.

        The same equipment is told, to the same recipients. One under maintenance, switched off on
        purpose, no longer covered or no longer declared on a cable is told nobody, nor its return.
        The return is told where that of an absence would be (``effective``).
        """
        def followed(node_id: UUID) -> bool:
            state = self.health[node_id]
            return node_id in self.covered and not under_maintenance(state) and state.effective != Status.POWERED_OFF

        lost = self.uplinks.lost()
        for outage in [item for item in self.outages if item.what == "uplink" and item.node and item.until is None]:
            node_id = UUID(outage.node)
            if node_id not in self.uplinks.known or not followed(node_id):
                self.outages.remove(outage)
            elif node_id not in lost:
                outage.recovery = effective[node_id].absence_notify_recovery
                outage.end(now)
                # The time it was found is not kept over a restart: a stop in between leaves the one of now.
                outage.until = self.uplinks.found.get(node_id, now)
                self._sooner(now)
        for node_id, since in lost.items():
            if followed(node_id) and self._open(str(node_id), "uplink") is None:
                self._news(Outage(str(node_id), self._origin(node_id), since, now, "router",
                                  what="uplink", recovery=effective[node_id].absence_notify_recovery))
                _LOGGER.info("Lost cable of an access point to tell")
        self.uplinks.found.clear()

    @callback
    def drop_open_outages(self) -> None:
        """Supervision is suspended: what was going on is no longer followed, and Home Assistant stops showing it."""
        self.outages = [outage for outage in self.outages if outage.until is not None]
        self.internet_since = None
        self._show_open(())

    @callback
    def hide_outages(self) -> None:
        """Unloaded: nobody follows what is down any more, so Home Assistant stops showing it. The next start shows what still is."""
        self._show_open(())

    def forget_outages(self, present: Collection[str]) -> None:
        """Drop what there was to tell of the equipment that left the topology."""
        self.outages = [outage for outage in self.outages if outage.node is None or outage.node in present]
        self._show_open(self._shown_open())
        if not self.alert_returned <= set(present):
            self.alert_returned = set()
            persistent_notification.async_dismiss(self.hass, f"ha_network_center_returns_{self.entry_id}")
        self.absence_store.async_delay_save(self.absence_payload, 1)

    def _internet_down(self) -> bool:
        return bool(self.wan) and self.wan is not None and self.wan.get("status") == "offline"

    def _advance_internet(self, now: float) -> None:
        """Follow the Internet access: an outage that lasts, then its end. An unknown state proves neither."""
        status = self.wan.get("status") if self.wan else None
        outage = self._open(None)
        if not self.alerts.internet or self.global_maintenance or status == "not_configured":
            self.internet_since = None
            if outage is not None:
                self.outages.remove(outage)
        elif status == "offline":
            if self.internet_since is None:
                self.internet_since = now
            if outage is None and now - self.internet_since >= self.alerts.internet_minutes * 60:
                self._news(Outage(None, INTERNET_ORIGIN, self.internet_since, now, "wan"))
                _LOGGER.info("Internet outage to tell: delay=%s", span(self.alerts.internet_minutes * 60))
        elif status == "online":
            self.internet_since = None
            if outage is not None:
                outage.end(now)
                _LOGGER.info("Internet outage over: lasted=%s", span(now - outage.since))
        if status == "online" and any(item.unsure for item in self.outages):
            # Nothing said whether what was sent without the Internet access arrived: it is told
            # again, as things stand now, with the end of the outage.
            for item in self.outages:
                item.doubt()
            self._sooner(now)

    # Delivery ----------------------------------------------------------------------------

    def _items(self, target: str) -> list[tuple[Outage, Item]]:
        """What a recipient is to be told now, silent hours excepted."""
        found = []
        for outage in self.outages:
            node = self.topology.nodes.get(UUID(outage.node)) if outage.node else None
            if outage.node and node is None or target not in self._told_to(outage, node):
                continue
            if (kind := outage.to_tell(target)) is None:
                continue
            if self._quiet(outage.origin):
                outage.held = True
                continue
            found.append((outage, self._item(outage, node, kind)))
        return found

    def _told_to(self, outage: Outage, node: Node | None) -> tuple[str, ...]:
        """The recipients of an outage, Home Assistant among them while one of them is out of reach."""
        recipients = self.recipients(outage.origin, node)
        return (*recipients, LOCAL) if outage.failed and LOCAL not in recipients else recipients

    def _item(self, outage: Outage, node: Node | None, kind: Any) -> Item:
        if node is None:
            return Item(kind, None, outage.since, outage.until)
        if outage.what == "uplink":
            return Item(kind, node.name, outage.since, outage.until, what="uplink")
        parent = self.topology.nodes.get(node.parent_id) if node.parent_id else None
        return Item(kind, node.name, outage.since, outage.until, parent.name if parent else None, self._behind(node.node_id) if kind == "down" else 0)

    def _behind(self, node_id: UUID) -> int:
        """How many equipment lie under one, at any depth."""
        below, count = [node_id], 0
        while below:
            children = self.topology.children.get(below.pop(), ())
            count += len(children)
            below.extend(children)
        return count

    def _due(self, target: str, items: Iterable[tuple[Outage, Item]], now: float) -> bool:
        """Whether a recipient is written to now: once the first alert waited for the others, or at its next attempt."""
        if (reach := self.reaches.get(target)) is not None:
            return now >= reach.next
        return any(outage.held or now >= outage.at + GROUP_SECONDS for outage, _ in items)

    def _targets(self) -> set[str]:
        return {target for outage in self.outages for target in self._told_to(
            outage, self.topology.nodes.get(UUID(outage.node)) if outage.node else None) if target != LOCAL}

    def _work(self, now: float) -> bool:
        """Whether there is anything to do: a line to write, a message to send, something to show or to settle."""
        if self.pending_notices and any(self._notice_due(notice, now) or self._notice_to_show(notice) for notice in self.pending_notices.values()):
            return True
        if not self.outages:
            return self.alert_shown is not None
        if any(outage.lines or outage.settled(self._recipients_of(outage), now) for outage in self.outages) or self._items(LOCAL):
            return True
        if self._shown_text(self._shown_open(), now) != self.alert_shown:
            return True
        return any(items and self._due(target, items, now) for target in self._targets() for items in (self._items(target),))

    def _recipients_of(self, outage: Outage) -> tuple[str, ...]:
        return self._told_to(outage, self.topology.nodes.get(UUID(outage.node)) if outage.node else None)

    def schedule_delivery(self, now: float | None = None) -> None:
        """Deliver what is due, one delivery at a time; what a start finds waits for Home Assistant to have started."""
        if self.delivery_closing or not has_started(self.hass) or self.delivery_task is not None and not self.delivery_task.done():
            return
        if self._work(now if now is not None else dt_util.utcnow().timestamp()):
            self.delivery_task = self.hass.async_create_task(self.flush_alerts())

    async def flush_alerts(self) -> None:
        """Write the Journal lines, then tell each recipient what it does not know yet, one durable step at a time."""
        async with self.alert_delivery_lock:
            await self._write_lines()
            now = dt_util.utcnow().timestamp()
            for target in sorted(self._targets()):
                if self.delivery_closing:
                    return
                items = self._items(target)
                if items and self._due(target, items, now):
                    await self._write_to(target, items, now)
            for token in list(self.pending_notices):
                if self.delivery_closing:
                    return
                if (notice := self.pending_notices.get(token)) is None:
                    continue
                if self._notice_due(notice, now):
                    await self._send_notice(token, notice, now)
                elif self._notice_to_show(notice):
                    self._show_notice(notice)
            self._show(now)
            self._settle(now)
            await self._save_alerts()

    async def _write_lines(self) -> None:
        """Write the Journal lines, each kept until Recorder has it: a stop in between writes it again, under the same identifier."""
        waiting = [(outage, token, kind) for outage in self.outages for token, kind in outage.lines.items()]
        if not waiting:
            return
        await self._save_alerts()
        for outage, token, kind in waiting:
            node = self.topology.nodes.get(UUID(outage.node)) if outage.node else None
            if node is not None:
                moment = dt_util.utc_from_timestamp(outage.until if kind == "absence_recovered" and outage.until is not None else outage.at)
                record_change(self.hass, self.entry_id, kind, key=str(node.node_id), name=node.name, node=str(node.node_id),
                              device=node.device_id, sources=[outage.source], change_id=token, occurred_at=moment.isoformat())
        await journal_committed(self.hass)
        for outage, token, _ in waiting:
            outage.lines.pop(token, None)

    async def _write_to(self, target: str, items: list[tuple[Outage, Item]], now: float) -> None:
        """Send one recipient one message with everything it is to be told."""
        outages = [outage for outage, _ in items]
        title, text = self.alert_writer.compose([item for _, item in items], now, lan=self._lan_works(),
                                                late=any(target in outage.failed for outage in outages), held=any(outage.held for outage in outages))
        for outage in outages:
            outage.sending.add(target)
        await self._save_alerts()
        sent = await self._send(target, title, text, "absence")
        for outage in outages:
            outage.sending.discard(target)
            if sent:
                outage.tell(target, not self._internet_down())
            else:
                outage.failed.add(target)
        self._reached(target, sent, now)

    async def _send(self, target: str, title: str, text: str, purpose: str) -> bool:
        """Send one message; whatever a notify platform raises is a failure of that recipient, told by its type only."""
        try:
            return await send_alert(self.hass, target, title, text, purpose)
        except asyncio.CancelledError:
            raise
        except Exception as err:  # noqa: BLE001 - its text can quote a recipient, and the others are still to be told
            _LOGGER.warning("Alert not delivered after an unexpected failure: error=%s", type(err).__name__)
            return False

    def _reached(self, target: str, sent: bool, now: float) -> None:
        if sent:
            if self.reaches.pop(target, None) is not None:
                _LOGGER.info("A recipient of the alerts is within reach again")
            return
        if target not in self.reaches:
            self.reaches[target] = Reach(now)
        self.reaches[target].failed_at(now)

    def _lan_works(self) -> bool:
        return self.lan_summary is not None and self.lan_summary.status == "ok"

    def _shown_open(self) -> list[tuple[Outage, Item]]:
        """The outages in progress Home Assistant shows: those nobody else is told of, or could not be."""
        shown = []
        for outage in self.outages:
            node = self.topology.nodes.get(UUID(outage.node)) if outage.node else None
            if (outage.until is None and (node is not None or outage.node is None) and outage.shown(self.recipients(outage.origin, node))
                    and (LOCAL in outage.told or not self._quiet(outage.origin))):
                shown.append((outage, self._item(outage, node, "down")))
        return shown

    def _shown_text(self, shown: Collection[tuple[Outage, Item]], now: float) -> tuple[str, str] | None:
        return self.alert_writer.compose([item for _, item in shown], now, lan=self._lan_works()) if shown else None

    def _show_open(self, shown: Collection[tuple[Outage, Item]], now: float | None = None) -> None:
        """Keep one notification of Home Assistant with everything that is down, and take it away with the last of it."""
        text = self._shown_text(shown, now if now is not None else dt_util.utcnow().timestamp())
        if text == self.alert_shown:
            return
        self.alert_shown = text
        notification_id = f"ha_network_center_outages_{self.entry_id}"
        if text is None:
            persistent_notification.async_dismiss(self.hass, notification_id)
        else:
            persistent_notification.async_create(self.hass, escaped(text[1]), title=text[0], notification_id=notification_id)

    def _show(self, now: float) -> None:
        """Show in Home Assistant what is down, then what came back since."""
        shown = self._shown_open()
        for outage, _ in shown:
            outage.tell(LOCAL, True)
        self._show_open(shown, now)
        back = [(outage, item) for outage, item in self._items(LOCAL) if outage.until is not None]
        if back:
            title, text = self.alert_writer.compose([item for _, item in back], now, held=any(outage.held for outage, _ in back))
            persistent_notification.async_create(self.hass, escaped(text), title=title, notification_id=f"ha_network_center_returns_{self.entry_id}")
            self.alert_returned = {outage.node for outage, _ in back if outage.node}
            for outage, _ in back:
                outage.tell(LOCAL, True)

    def _settle(self, now: float) -> None:
        """Forget what everybody knows, and give up after a day what somebody could not be told."""
        for outage in self.outages:
            if outage.until is None and now - outage.at >= GIVE_UP_SECONDS:
                for target in self._recipients_of(outage):
                    outage.told.add(target)
        self.outages = [outage for outage in self.outages if not outage.settled(self._recipients_of(outage), now)]
        waiting = self._targets() | {target for notice in self.pending_notices.values() for target in self._notice_targets(notice)}
        for target in [target for target in self.reaches if target not in waiting]:
            del self.reaches[target]
        self.publish_unreached()

    def publish_unreached(self) -> None:
        """Tell the panel which recipients did not get their alerts, since when, and how many alerts."""
        unreached = []
        for target, reach in sorted(self.reaches.items()):
            missed = sum(target in outage.failed for outage in self.outages) + sum(target in notice["failed"] for notice in self.pending_notices.values())
            if missed:
                unreached.append({"target": target, "since": reach.since, "count": missed})
        if unreached != self.alerts_unreached:
            self.publish_fields(alerts_unreached=unreached)

    async def _save_alerts(self) -> None:
        """Save what is left to tell. An alert leaves all the same when the store cannot be written: it is said once."""
        try:
            await self.absence_store.async_save(self.absence_payload())
        except (OSError, HomeAssistantError) as err:
            if not self.alert_store_failed:
                _LOGGER.warning("Alerts are sent without being saved first: error=%s", type(err).__name__)
            self.alert_store_failed = True
        else:
            self.alert_store_failed = False

    # Notifications already written: the rules' summaries and reconnections, the address alert -----------

    def _deliver_group(self, scope: str, notification_id: str, title: str, message: str) -> None:
        """Queue an alert-rule notification with the absence alerts, so that it survives a restart."""
        self.queue_notification(notification_id, title, message, origin=scope)

    def queue_notification(self, notification_id: str, title: str, message: str, purpose: Literal["group", "address", "version", "week"] = "group", origin: str = DEFAULT_ORIGIN) -> None:
        """Queue one notification.

        ``purpose`` names its flow in the delivery record; ``origin`` names where its recipients
        are set (an alert rule's scope, or ``address`` for the backbone address alert), so that
        they are read again when the notification is sent.
        """
        self.pending_notices[uuid4().hex] = {
            "notification_id": notification_id, "purpose": purpose, "title": title,
            "message": message, "at": dt_util.utcnow().timestamp(), "origin": origin, "told": [], "failed": [], "sending": [], "shown": False}
        # Written even when nothing leaves now: what queued it, a summary or a version told, will not queue it again.
        self.absence_store.async_delay_save(self.absence_payload, 1)
        self.schedule_delivery()

    def tell_listener_versions(self, now: float) -> None:
        """Say once that a listener or the integration is to update, and take back what no longer holds."""
        told = dict(self.version_notices.told)
        due, ended = self.version_notices.advance(self.listener_versions, VERSION, now)
        for gap in (*due, *ended):
            # One notification per way of differing: the former one goes, sent or still waiting.
            name = f"ha_network_center_{self.entry_id}_versions_{gap}"
            for token in [token for token, notice in self.pending_notices.items() if notice["notification_id"] == name]:
                del self.pending_notices[token]
            persistent_notification.async_dismiss(self.hass, name)
            if gap in due:
                self.queue_notification(name, *version_message(self.version_text, gap, due[gap], VERSION), purpose="version")
                _LOGGER.info("Listener version difference told: gap=%s, listeners=%d", gap, len(due[gap]))
        if told != self.version_notices.told:
            self.absence_store.async_delay_save(self.absence_payload, 1)

    def _notice_targets(self, notice: Notice) -> list[str]:
        return [target for target in self.recipients(notice["origin"]) if target not in notice["told"]]

    def _notice_due(self, notice: Notice, now: float) -> bool:
        if now - notice["at"] >= GIVE_UP_SECONDS or not (targets := self._notice_targets(notice)):
            return True
        if self._quiet(notice["origin"]):
            # The silent hours hold a written notification like the message of an outage.
            return False
        if self._internet_down():
            return LOCAL in targets or not notice["shown"]
        return any(target == LOCAL or target not in self.reaches or now >= self.reaches[target].next for target in targets)

    def _notice_to_show(self, notice: Notice) -> bool:
        """Whether Home Assistant is to show a notification that cannot leave yet: a recipient of it is known to be out of
        reach until its next attempt, and the silent hours do not hold it."""
        return not notice["shown"] and not self._quiet(notice["origin"]) and any(target in self.reaches for target in self._notice_targets(notice))

    async def _send_notice(self, token: str, notice: Notice, now: float) -> None:
        """Tell each recipient that does not have it; Home Assistant shows it as soon as one is out of reach.

        Without the Internet access nothing would say whether it arrived: it waits for it.
        """
        if notice["failed"]:
            self._show_notice(notice)
        for target in self._notice_targets(notice) if now - notice["at"] < GIVE_UP_SECONDS else ():
            if target == LOCAL or self._internet_down():
                self._show_notice(notice)
                if target == LOCAL:
                    notice["told"].append(target)
                continue
            if (reach := self.reaches.get(target)) is not None and now < reach.next:
                continue
            notice["sending"] = [target]
            await self._save_alerts()
            sent = await self._send(target, notice["title"], notice["message"], notice["purpose"])
            notice["sending"] = []
            self._reached(target, sent, now)
            if sent:
                notice["told"].append(target)
                notice["failed"] = [other for other in notice["failed"] if other != target]
            elif target not in notice["failed"]:
                notice["failed"].append(target)
                self._show_notice(notice)
        if now - notice["at"] >= GIVE_UP_SECONDS or not self._notice_targets(notice):
            self.pending_notices.pop(token, None)

    def _show_notice(self, notice: Notice) -> None:
        if not notice["shown"]:
            notice["shown"] = True
            # Home Assistant renders Markdown: the name of an equipment, of a room or of a label writes none, and each line stays one.
            persistent_notification.async_create(self.hass, escaped(notice["message"]), title=notice["title"], notification_id=notice["notification_id"])

    def scope_name(self, scope: str) -> str:
        from homeassistant.helpers import area_registry as ar
        from homeassistant.helpers import label_registry as lr
        kind, _, key = scope.partition(":")
        if not key:
            return kind
        if kind in {"device", "network"}:
            node = self.topology.nodes.get(UUID(key))
            return node.name if node else kind
        item = ar.async_get(self.hass).async_get_area(key) if kind == "area" else lr.async_get(self.hass).async_get_label(key)
        return item.name if item else kind

    def _record_transitions(self, payload: dict[str, Any], now: float) -> None:
        previous = {row["node_id"]: row for row in self.snapshot.get("nodes", ())}
        offline = {}
        for row in payload["nodes"]:
            key = row["node_id"]
            node = self.topology.nodes[UUID(key)]
            old = previous.get(key, {})
            if node.importance == "ignored":
                continue
            identity = {"key": key, "name": node.name, "node": key, "device": node.device_id}
            scope = self.rule_scopes.get(node.node_id)
            rule = self.alert_rules.get(scope, {}) if scope else {}
            # A state a changed setting gave is neither a reconnection nor a return.
            by_setting = node.node_id in self.setting_changes
            if (scope and rule.get("connected") and self.alerts_ready and row["own_status"] == "online" and not by_setting
                    and old.get("own_status") in {"offline", "sleeping"} and (old.get("source") or old.get("reason") == "checkin_overdue")
                    and row.get("source") and not old.get("maintenance_inherited")
                    and not row.get("maintenance_inherited") and not self.snapshot.get("paused_since")):
                if rule.get("digest"):
                    self.digests.record(scope, "connected", dt_util.now().date().isoformat())
                if not self._quiet(scope):
                    self._deliver_group(scope, f"ha_network_center_connected_{self.entry_id}_{key}", node.name,
                                        self.rule_text["connected"] + " · " + self.scope_name(scope))
            if row["own_status"] == "offline":
                offline[key] = self.offline_since.get(key, now)
            elif (row["own_status"] == "online" and key in self.offline_since and now - self.offline_since[key] >= 86400
                  and not by_setting):
                record_change(self.hass, self.entry_id, "returned", **identity, sources=[row["source"] or "supervision"],
                              before="offline", after="online")
            ap, prior = row.get("radio_ap"), old.get("radio_ap")
            evidence = self.node_evidence.get(key, {}).get("wifi_evidence", {}).get("bssid")
            if (ap and prior and ap != prior and evidence and old.get("observed_bssid") != row.get("observed_bssid")
                    and not self.snapshot.get("paused_since") and row["link"] != "wired"):
                record_change(self.hass, self.entry_id, "ap_changed", **identity, sources=[evidence["entity"]],
                              before=previous.get(prior, {}).get("name", prior), after=self.topology.nodes[UUID(ap)].name)
        self.offline_since = offline
