"""Alert queue of the runtime: absence timers, scoped alert rules and their durable delivery.

The runtime evaluates absences on each supervision tick and queues the notifications that are
due. This module holds that part: which alert rule applies to each equipment, the open absence
episodes, and the queue that delivers notifications one durable step at a time, with a local
notification when an external one may have been interrupted.
"""

from __future__ import annotations

import logging
from asyncio import Lock, Task
from collections.abc import Mapping
from dataclasses import replace
from typing import Any, cast
from uuid import UUID, uuid4

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .absence_alerts import Absence, checkpoint, deliver_alert, due_alerts
from .alert_rules import DailyDigests, effective_rule, quiet_now
from .event import journal_committed, record_change
from .models import Node
from .notifications import send_message
from .organization import organization
from .stored_records import AbsenceIntent, GroupIntent, QueuedAlert
from .topology import Topology


_LOGGER = logging.getLogger(__name__)

# Unexpected delivery failures after which an alert is given up rather than retried forever.
MAX_ALERT_FAILURES = 5


class AlertQueue:
    """Absence and alert-rule notifications of one runtime; mixed into the runtime class."""

    hass: HomeAssistant
    entry_id: str
    topology: Topology
    health: dict[UUID, Any]
    snapshot: dict[str, Any]
    node_evidence: dict[str, dict[str, Any]]
    setting_changes: frozenset[UUID]
    offline_since: dict[str, float]
    alert_rules: dict[str, Any]
    address_alert: dict[str, Any]
    rule_scopes: dict[UUID, str]
    rule_text: dict[str, str]
    digests: DailyDigests
    absences: dict[UUID, Absence]
    absence_label: str
    recovery_label: str
    absence_store: Any
    absence_boot: float
    absence_last_tick: float
    absence_saved_at: float
    absence_signature: dict[UUID, dict[str, Any]]
    alert_delivery_lock: Lock
    pending_absences: dict[str, QueuedAlert]
    delivery_task: Task[None] | None
    alerts_ready: bool
    # Set at unload: the alert being sent finishes, the others stay queued for the next start.
    delivery_closing: bool = False

    def absence_payload(self) -> dict[str, Any]:
        return {**checkpoint(self.absences, self.absence_last_tick), "pending": {k: dict(v) for k,v in self.pending_absences.items()}}

    def _alert_nodes(self, networks: Mapping[UUID, str] | None=None) -> Mapping[UUID, Node]:
        self.rule_scopes = {}
        if not self.alert_rules:
            return self.topology.nodes
        effective = {}
        for key, node in self.topology.nodes.items():
            organization_data = organization(self.hass, node, self.entry_id)
            network = (networks or self.topology.network_routers).get(key)
            if not network:
                network = node.assigned_router_id or next((parent for parent in self.topology.path(key, self.topology.roots[key])
                    if self.topology.nodes[parent].node_type in {"gateway", "router"}), None)
            effective[key], scope = effective_rule(node, self.alert_rules, organization_data, network)
            if scope:
                self.rule_scopes[key] = scope
        return effective

    def _advance_absences(self, now: float, observations: list[Any], networks: Mapping[UUID, str] | None=None) -> None:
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
        for scope, stamp, counts in self.digests.roll(self.alert_rules, day, local_time):
            self._deliver_group(scope, f"ha_network_center_{self.entry_id}_{scope}_{stamp}",
                self.rule_text["digest"] + " · " + self.scope_name(scope),
                stamp + " · " + " · ".join(f"{self.rule_text[key]}: {count}" for key, count in counts.items()))
        alerts = due_alerts(self.absences, self.topology, self.health, now, recovered, fresh, self._alert_nodes(networks))
        signature = {key: episode.snapshot() for key, episode in self.absences.items()}
        if signature != self.absence_signature or (signature and now - self.absence_saved_at >= 60):
            self.absence_signature = signature
            self.absence_saved_at = now
            self.absence_store.async_delay_save(self.absence_payload, 1)
        for node in alerts:
            self._absence_change(node, None)
        for node, elapsed in recovered:
            self._absence_change(node, elapsed)
        self.schedule_delivery()

    def _absence_change(self, node: Node, elapsed: float | None) -> None:
        key = str(node.node_id)
        kind = "absence_alert" if elapsed is None else "absence_recovered"
        state = self.health[node.node_id]
        _LOGGER.info("Equipment absence transition: kind=%s, delay_minutes=%d", kind, node.absence_alert_minutes)
        scope = self.rule_scopes.get(node.node_id)
        rule = self.alert_rules.get(scope, {}) if scope else {}
        if scope and rule.get("digest"):
            self.digests.record(scope, "minutes" if elapsed is None else "recovery", dt_util.now().date().isoformat())
        if node.individual_delay:
            rule = {}
        # Where the recipient comes from: a rule, or the record itself. It is read again when the
        # alert is sent, so an alert that waited goes to the recipient in place then.
        own = self.topology.nodes[node.node_id]
        origin = scope if scope and not (own.individual_delay or own.absence_alert_minutes) else None
        self.pending_absences[uuid4().hex] = {
            "origin": origin,
            "node": key, "elapsed": elapsed, "at": dt_util.utcnow().isoformat(),
            "source": state.source or "supervision", "minutes": node.absence_alert_minutes,
            "target": node.absence_notify_target, "recovery": node.absence_notify_recovery,
            "quiet": quiet_now(rule, dt_util.now()), "phase": "ready",
        }

    def schedule_delivery(self) -> None:
        if self.delivery_closing:
            return
        if self.pending_absences and (self.delivery_task is None or self.delivery_task.done()):
            self.delivery_task = self.hass.async_create_task(self.flush_absences())

    async def flush_absences(self) -> None:
        """Deliver the saved absence and alert-rule notifications in order, one durable step at a time."""
        async with self.alert_delivery_lock:
            token = None
            try:
                while self.pending_absences and not self.delivery_closing:
                    token, intent = next(iter(self.pending_absences.items()))
                    await self.absence_store.async_save(self.absence_payload())
                    if intent.get("kind") == "group":
                        await self.deliver_group_intent(cast(GroupIntent, intent))
                    elif node := self.topology.nodes.get(UUID(cast(AbsenceIntent, intent)["node"])):
                        await self.deliver_intent(token, cast(AbsenceIntent, intent), node)
                    del self.pending_absences[token]
                    try:
                        await self.absence_store.async_save(self.absence_payload())
                    except (OSError, HomeAssistantError):
                        self.pending_absences[token] = intent
                        raise
            except (OSError, HomeAssistantError) as err:
                _LOGGER.warning("Deferred alert delivery until retry: error=%s", type(err).__name__)
            except Exception as err:  # noqa: BLE001 - a notify platform failure keeps the intent for the next retry; its text can quote recipients
                _LOGGER.warning("Deferred alert delivery after an unexpected failure: error=%s", type(err).__name__)
                if token is not None:
                    self.set_aside(token)
                    # The new count of failures, or the alert given up, is kept at once: a stop of
                    # Home Assistant before the next save would otherwise bring the old one back.
                    try:
                        await self.absence_store.async_save(self.absence_payload())
                    except (OSError, HomeAssistantError) as save_err:
                        _LOGGER.warning("Alert queue not saved after a failure: error=%s", type(save_err).__name__)

    def set_aside(self, token: str) -> None:
        """Move an alert that failed unexpectedly behind the others, and give it up after repeated failures.

        A malformed or permanently failing intent would otherwise stay first in the queue and hold
        back every alert behind it.
        """
        if (intent := self.pending_absences.pop(token, None)) is None:
            return
        failures = int(intent.get("failures", 0)) + 1
        if failures >= MAX_ALERT_FAILURES:
            _LOGGER.warning("Gave up an alert after repeated unexpected failures: kind=%s, failures=%d",
                            intent.get("kind", "absence"), failures)
            return
        intent["failures"] = failures
        self.pending_absences[token] = intent

    async def deliver_intent(self, token: str, intent: AbsenceIntent, node: Node) -> None:
        elapsed = intent["elapsed"]
        kind = "absence_alert" if elapsed is None else "absence_recovered"
        record_change(self.hass, self.entry_id, kind, key=intent["node"], name=node.name, node=intent["node"],
                      device=node.device_id, sources=[intent["source"]], change_id=token, occurred_at=intent["at"])
        await journal_committed(self.hass)
        if intent["quiet"]:
            if elapsed is not None:
                persistent_notification.async_dismiss(self.hass, f"ha_network_center_absence_{self.entry_id}_{node.node_id}")
            return
        target = self._recipient(intent, node)
        if target and intent["phase"] == "sending":
            # The external recipient may already have received the message. Recover locally.
            target = None
        elif target:
            intent["phase"] = "sending"
            await self.absence_store.async_save(self.absence_payload())
        effective = replace(node, absence_notify_target=target, absence_alert_minutes=intent["minutes"],
                            absence_notify_recovery=intent.get("recovery", False))
        await deliver_alert(self.hass, self.entry_id, effective, self.absence_label if elapsed is None else self.recovery_label, elapsed)

    def _recipient(self, intent: Mapping[str, Any], node: Node | None = None) -> str | None:
        """The recipient of a queued notification as it is set now.

        A notification can wait in the queue (an unavailable recipient, a restart): the
        recipient changed meanwhile is the one that gets it. An intent queued before the
        origin of its recipient was kept, or already being sent, keeps the recipient it has.
        """
        if intent.get("phase") != "ready" or "origin" not in intent:
            return intent.get("target")
        origin = intent["origin"]
        if origin == "address":
            return self.address_alert.get("target")
        if origin is None:
            return node.absence_notify_target if node is not None else intent.get("target")
        if not isinstance(origin, str):
            return intent.get("target")
        return self.alert_rules.get(origin, {}).get("target")

    def scope_name(self, scope: str) -> str:
        from homeassistant.helpers import area_registry as ar
        from homeassistant.helpers import label_registry as lr
        kind, key = scope.split(":", 1)
        if kind in {"device", "network"}:
            node = self.topology.nodes.get(UUID(key))
            return node.name if node else kind
        item = ar.async_get(self.hass).async_get_area(key) if kind == "area" else lr.async_get(self.hass).async_get_label(key)
        return item.name if item else kind

    def _deliver_group(self, scope: str, notification_id: str, title: str, message: str) -> None:
        """Queue an alert-rule notification with the absence alerts, so that it survives a restart."""
        self.queue_notification(self.alert_rules[scope].get("target"), notification_id, title, message, origin=scope)

    def queue_notification(self, target: str | None, notification_id: str, title: str, message: str,
                           purpose: str = "group", origin: str | None = None) -> None:
        """Queue one notification behind the alerts already waiting.

        ``purpose`` names its flow in the delivery record; ``origin`` names where its recipient
        is set (an alert rule's scope, or ``address`` for the backbone address alert), so that
        it is read again when the notification is sent.
        """
        intent: GroupIntent = {
            "kind": "group", "target": target, "notification_id": notification_id,
            "purpose": "address" if purpose == "address" else "group",
            "title": title, "message": message, "at": dt_util.utcnow().isoformat(), "phase": "ready",
        }
        if origin:
            intent["origin"] = origin
        self.pending_absences[uuid4().hex] = intent
        self.schedule_delivery()

    async def deliver_group_intent(self, intent: GroupIntent) -> None:
        """Send one queued alert-rule notification, or post it locally when the recipient is unavailable or uncertain."""
        target = self._recipient(intent)
        if target and intent["phase"] == "sending":
            # The recipient may already have received it before the interruption: recover locally.
            target = None
        elif target:
            intent["phase"] = "sending"
            await self.absence_store.async_save(self.absence_payload())
        purpose = "address" if intent.get("purpose") == "address" else "group"
        if target and await send_message(self.hass, target, f"{intent['title']} · {intent['message']}", purpose):
            return
        persistent_notification.async_create(self.hass, intent["message"], title=intent["title"],
                                             notification_id=intent["notification_id"])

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
            rule = self.alert_rules.get(scope, {}) if scope else {} if scope else {}
            # A state a changed setting gave is neither a reconnection nor a return.
            by_setting = node.node_id in self.setting_changes
            if (scope and rule.get("connected") and self.alerts_ready and row["own_status"] == "online" and not by_setting
                    and old.get("own_status") in {"offline", "sleeping"} and (old.get("source") or old.get("reason") == "checkin_overdue")
                    and row.get("source") and not old.get("maintenance_inherited")
                    and not row.get("maintenance_inherited") and not self.snapshot.get("paused_since")):
                if rule.get("digest"):
                    self.digests.record(scope, "connected", dt_util.now().date().isoformat())
                if not quiet_now(rule, dt_util.now()):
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
