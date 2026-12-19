"""Collect selected HA entity observations and publish an in-memory snapshot."""

from __future__ import annotations

import logging
import traceback
from asyncio import Future, Handle, Lock, Task
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from datetime import timedelta
from pathlib import PurePath
from typing import TYPE_CHECKING, Any
from uuid import UUID

from homeassistant.components import persistent_notification
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import floor_registry as fr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import label_registry as lr
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util
from sqlalchemy.exc import SQLAlchemyError

from .absence_alerts import Absence, absence_store, restore_episodes, valid_group_intent
from .address_alerts import silenced
from .address_plan import address_plans
from .alert_delivery import AlertQueue
from .alert_rules import DailyDigests
from .answer_history import recorded_last_answers
from .attachment import serving_router
from .attachment_changes import AttachmentTracker
from .const import (
    APPEARANCE,
    APPEARANCES,
    BACKBONE_IP_ALERT,
    BACKBONE_IP_ALERT_TARGET,
    CONNECTIVITY_DEFAULT_AGE,
    DISCOVERY_NOTIFY_TARGETS,
    DOMAIN,
    FAILURE_GRACE,
    INCIDENT_LIMIT,
    INCIDENT_RETENTION,
    LOST_SOURCES,
    NETWORK_CONTROLS,
    REFUSED_PROPOSALS,
    SCHEMA_VERSION,
    SOURCE_FIELDS,
    STALE_FAULT_DAYS,
    STATUS_ANIMATIONS,
    SUPERVISION_CHANGED_AT,
    SUPERVISION_DEFAULTS,
    SUPERVISION_ENABLED,
    SUPERVISION_RANGES,
    VIRTUAL_NEIGHBORS,
)
from .equipment_edits import tracking
from .event import record_change
from .health import Health, evaluate
from .incidents import reconcile
from .link_quality import LinkSources, link_sources, published_links, read_link_from
from .maintenance_state import MaintenanceState
from .measurements import measurement
from .models import Node, Source, Status
from .network_sources import NetworkSources, client_band
from .node_entities import NodeEntities
from .node_rows import NodeRows
from .provider_settings import DISABLED_SOURCES, SourceStates
from .radios import legacy_strings, radio_objects, radios_of
from .refresh_readings import RefreshReadings, published_power
from .source_repairs import SourceRepairs
from .sources import inventory_observation, read_connectivity, silence
from .storage import IncidentJournal, maintenance_store
from .summary import summarize
from .thresholds import DEFAULTS as THRESHOLD_DEFAULTS
from .thresholds import LATENCY_FAILED_MS, THRESHOLDS
from .thresholds import resolve as resolve_thresholds
from .topology import Topology
from .updates import snapshot_delta
from .wan import WAN_FIELDS, WAN_LINE, read_wan, wan_entities, wan_settings
from .wifi import wifi_report
from .wifi_refresh import WifiRefresh

if TYPE_CHECKING:
    from homeassistant.core import State

    from .inventory_monitor import InventoryMonitor
    from .summary import Summary

# The fields of a record that change how its presence is read or whether its absence counts.
# Changing one re-evaluates the equipment at once from the evidence at hand (see
# ``Runtime.update_topology``); every other field leaves its state, its grace, its incident
# and its absence alert as they are.
PRESENCE_FIELDS = ("state_source", "state_entity", "connectivity_max_age", "network_max_age", "kuma_mode", "strict",
                   "sleepy", "expected_checkin_interval", "checkin_tolerance", "router_tracker", "inventory_tracker",
                   "device_id", "inventory_hidden")

_LOGGER = logging.getLogger(__name__)


def parse_nodes(records: Iterable[Mapping[str, Any]]) -> Topology:
    """Validate stored node records and build the topology they describe."""
    nodes = []
    for raw in records:
        data = dict(raw)
        data["individual_delay"] = "absence_alert_minutes" in raw
        data["node_id"] = UUID(data["node_id"])
        if data.get("assigned_router_id"):
            data["assigned_router_id"] = UUID(data["assigned_router_id"])
        if data.get("tracker_router_id"):
            data["tracker_router_id"] = UUID(data["tracker_router_id"])
        if data.get("parent_id"):
            data["parent_id"] = UUID(data["parent_id"])
        if data.get("state_source"):
            data["state_source"] = Source(data["state_source"])
        data["label_ids"] = tuple(data.get("label_ids", ()))
        data["service_entities"] = tuple(data.get("service_entities", ()))
        data["inventory_entities"] = tuple(data.get("inventory_entities", ()))
        data["mac_addresses"] = tuple(data.get("mac_addresses", ()))
        if data.get("dhcp_range"):
            data["dhcp_range"] = tuple(data["dhcp_range"])
        data["static_ranges"] = tuple(tuple(span) for span in data.get("static_ranges", ()))
        radios = radios_of(raw)
        if "wifi_radios" in raw:
            # The flat lists the Wi-Fi evidence reads are derived from the declared radios.
            data["radio_bssids"], data["broadcast_ssids"] = legacy_strings(radios)
        data["wifi_radios"] = radio_objects(radios)
        if not data.get("inventory_hidden"):
            nodes.append(Node(**data))
    return Topology(nodes)


def power_switch_quality(state: State | None) -> str:
    """Classify a power switch reading; only an observed "off" may neutralize a node."""
    if state is None:
        return "missing"
    if state.attributes.get("restored"):
        return "restored"
    if state.state in (STATE_ON, STATE_OFF):
        return "observed"
    if state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return "unavailable"
    return "invalid_value"


class Runtime(AlertQueue, WifiRefresh, NodeRows, MaintenanceState):
    """Supervision state of one config entry: readings, health, incidents and the published snapshot."""
    def __init__(
        self, hass: HomeAssistant, topology: Topology, entry_id: str, observer_id: UUID | None
    ) -> None:
        self.inventory_monitor: InventoryMonitor
        self.hass = hass
        self.entry_id = entry_id
        # Display preference published with each snapshot for the panel and the cards.
        self.animations = True
        self.appearance = "integration"
        self.paused_since: float | None = None
        self.resumed_at = 0.0
        self.topology = topology
        self.observer_id = observer_id
        self.health: dict[UUID, Any] = {}
        # Equipment whose way of reading presence an administrator just changed, with the
        # fields changed and the state held before: read again at the next refresh.
        self.reassess: dict[UUID, tuple[tuple[str, ...], str]] = {}
        # The equipment whose state the last refresh changed because of such a setting: their
        # transition is no departure, no return and no alert.
        self.setting_changes: frozenset[UUID] = frozenset()
        self.journal = IncidentJournal(hass, entry_id)
        # Supervision settings shared by every equipment (Configuration › Supervision).
        self.source_states = SourceStates(hass, set())
        self.discovery_settings = {"targets": [], "virtual_neighbors": False}
        self.network_controls = dict(NETWORK_CONTROLS)
        self.supervision = dict(SUPERVISION_DEFAULTS)
        # Networks proposed for an access point that an administrator refused: (node, name, BSSID or None).
        self.refused_proposals: frozenset[tuple[str, str, str | None]] = frozenset()
        # The source entities records lost when Home Assistant deleted them, still to review (record identifier → fields).
        self.lost_sources: dict[str, tuple[str, ...]] = {}
        # Thresholds an administrator may change (Configuration › Thresholds), as resolved from the options.
        self.thresholds: dict[str, float] = dict(THRESHOLD_DEFAULTS)
        self.diagnostic_lock = Lock()
        self.quality_reads: dict[tuple[int, tuple[tuple[str, str], ...]], Future[dict[str, Any]]] = {}
        # Recent quality reports and Journal views of the present, with when they were read.
        self.quality_cache: dict[tuple[int, tuple[tuple[str, str], ...]], tuple[float, dict[str, Any]]] = {}
        self.journal_recent: dict[tuple[str, str | None], tuple[float, dict[str, Any]]] = {}
        # Journal days being read, shared by identical requests, and past days already
        # assembled (they no longer change), newest last.
        self.journal_reads: dict[tuple[str, str | None], Future[Any]] = {}
        self.attachments = AttachmentTracker()
        # The topology whose removed devices the tracker has already forgotten.
        self._attachments_topology: Any = None
        self.journal_days: dict[tuple[str, str | None], dict[str, Any]] = {}
        self.import_lock = Lock()
        self.incidents: dict[UUID, Any] = {}
        self.lan_summary: Summary | None = None
        self.wan_settings: dict[str, Any] = {}
        self.wan: dict[str, Any] | None = None
        self.node_power: dict[UUID, Any] = {}
        # The link readings as published, each kept until the reading moves enough to be told again.
        self.link_quality: dict[UUID, dict[str, Any]] = {}
        self.branches: dict[UUID, Any] = {}
        self.revision = 0
        self.configuration_revision = 0
        self.inventory_values: dict[UUID, dict[str, str | bool | None]] = {}
        # Per-equipment evidence (Wi-Fi readings and source quality, with their timestamps), kept
        # out of the published snapshot: their times change on every reading and only an open
        # record needs them, so get_node serves them on demand.
        self.node_evidence: dict[str, dict[str, Any]] = {}
        self.digests = DailyDigests(hass, entry_id)
        self.alert_rules: dict[str, Any] = {}
        self.rule_scopes: dict[UUID, str] = {}
        self.absences: dict[UUID, Absence] = {}
        self.absence_label = "Absence alert"
        self.recovery_label = "Back online"
        self.absence_store = absence_store(hass, entry_id)
        self.absence_boot = dt_util.utcnow().timestamp()
        self.absence_last_tick = self.absence_boot
        self.absence_saved_at = 0.0
        self.absence_signature: dict[UUID, dict[str, Any]] = {}
        self.alert_delivery_lock = Lock()
        self.pending_absences: dict[str, dict[str, Any]] = {}
        self.delivery_task: Task[None] | None = None
        self.alerts_ready = False
        self.offline_since: dict[str, float] = {}
        self.snapshot: dict[str, Any] = {}
        self.last_delta: dict[str, Any] | None = None
        self.pending_refresh: Handle | None = None
        self.listeners: set[Callable[..., None]] = set()
        # Exception class and code location of the last failed refresh, None once healthy.
        self.refresh_failure: tuple[str, str] | None = None
        # Callbacks ending WebSocket subscriptions when this runtime is unloaded.
        self.subscription_closers: set[Callable[[], None]] = set()
        self.maintenance: dict[UUID, float | None] = {}
        # Equipment an administrator declared switched off on purpose, with the time of
        # that decision. It reads as powered off until fresh evidence shows it answering.
        self.switched_off: dict[UUID, float] = {}
        # Time of the last host answer per equipment, shown on its incident as its last sign of life.
        self.last_answer: dict[UUID, float] = {}
        # Last access point observed for each Wi-Fi client, with the time it was last seen
        # there: a client that sleeps or is switched off keeps it until a new observation.
        self.last_radio: dict[UUID, tuple[str, float]] = {}
        # Status summary of the last "Published topology revision" line, repeated only on change.
        self._logged_summary: tuple[Any, ...] | None = None
        self._candidate_memo: dict[tuple[str, str | None], dict[str, list[str]]] = {}
        # The entities each record's link is read from, kept until a registry or the topology changes.
        self._link_sources: dict[UUID, LinkSources] = {}
        # Area, floor, labels and hardware of each equipment, read from the registries once and
        # kept until a registry or the topology changes (see start and update_topology).
        self._organizations: dict[UUID, dict[str, Any]] = {}
        # When each client's last access point was last scheduled for saving.
        self._last_radio_saved: dict[UUID, float] = {}
        # Time of the last YAML export, shown in Administration so a backup is not forgotten.
        self.last_export: float | None = None
        self.maintenance_store = maintenance_store(hass, entry_id)
        self.global_maintenance = False
        self.global_maintenance_until: float | None = None
        self.unsubscribe: list[Callable[[], None]] = []
        self.ssid_history: dict[Any, Any] = {}
        self.observation_summary: tuple[Any, ...] | None = None
        # Placement decisions of the last refresh, traced when their counts change.
        self.placement_summary: tuple[int, int] | None = None
        self._wired_without_candidate = 0
        self._deduced_wifi: set[UUID] = set()
        self._wifi_links: dict[UUID, dict[str, Any]] = {}
        self._port_facts: tuple[Any, dict[UUID, dict[str, Any]], dict[UUID, list[str]]] = (None, {}, {})
        self._ports: dict[UUID, dict[str, Any]] = {}
        self._path_rates: dict[UUID, dict[str, Any]] = {}
        # BSSIDs the clients report that complete a declared radio without ambiguity: the
        # address reading writes them into the records.
        self.radio_fills: list[dict[str, Any]] = []
        self.node_entities = NodeEntities(self, entry_id)
        self.source_repairs = SourceRepairs(hass, entry_id)
        # Set by the integration setup: follows the addresses and the hardware identity.
        self.address_monitor: Any = None
        # Manufacturer, model and type an administrator typed, per inventory key: they win over reported ones.
        self.identity_profiles: Mapping[str, Mapping[str, str]] = {}
        # What the address sweep covered last, shown in Configuration.
        self.address_sweep: dict[str, Any] = {"state": "off", "addresses": 0}
        self.reverse_dns: dict[str, Any] = {"state": "off"}
        self._plan_cache: tuple[Any, list[dict[str, Any]], Any] = (None, [], None)
        self._radio_trees: tuple[Any, dict[str | None, list[Node]]] = (None, {})
        # What the declared radios answer for the values the clients share, kept for one topology.
        self._deductions: tuple[Any, dict[tuple[Any, ...], Any]] = (None, {})
        self._path_cache: tuple[Any, Any, dict[UUID, dict[str, Any]]] = (None, None, {})
        # Sources that list equipment without its address, and ignored records no longer seen.
        self.address_findings: dict[str, list[dict[str, Any]]] = {"address_gaps": [], "stale_ignored": [],
                                                                  "backbone_changes": []}
        # Alert on a backbone address change: the switch and its recipient, and the words of the notification.
        self.address_alert: dict[str, Any] = {"enabled": False, "target": None}
        self.address_alert_text = {"changed": "IP address changed", "dependents": "Equipment that depends on it: {count}",
                                   "reserve": "The address is in the DHCP range: reserve one on the router so that it stops changing"}

    async def restore(self) -> None:
        """Restore the incident journal and maintenance windows saved before the last restart."""
        labels = await async_get_translations(self.hass, self.hass.config.language, "options", [DOMAIN])
        self.absence_label = labels.get(f"component.{DOMAIN}.options.step.node.data.absence_alert_minutes", "Absence alert")
        events = await async_get_translations(self.hass, self.hass.config.language, "entity", [DOMAIN])
        self.recovery_label = events.get(
            f"component.{DOMAIN}.entity.event.network_changes.state_attributes.event_type.state.absence_recovered",
            "Back online after absence alert")
        messages = await async_get_translations(self.hass, self.hass.config.language, "exceptions", [DOMAIN])
        self.address_alert_text = {
            "changed": events.get(f"component.{DOMAIN}.entity.event.network_changes.state_attributes.event_type.state.ip_changed",
                                  self.address_alert_text["changed"]),
            "dependents": messages.get(f"component.{DOMAIN}.exceptions.address_alert_dependents.message",
                                       self.address_alert_text["dependents"]),
            "reserve": messages.get(f"component.{DOMAIN}.exceptions.address_alert_reserve.message",
                                    self.address_alert_text["reserve"]),
        }
        self.rule_text = {key: labels.get(f"component.{DOMAIN}.options.step.edit_alert_rule.data.{key}", key)
                          for key in ("connected", "recovery", "minutes", "digest")}
        self.digests.restore(await self.digests.store.async_load())
        saved = await self.absence_store.async_load()
        if isinstance(saved, dict) and isinstance(saved.get("pending"), dict):
            for token, intent in saved["pending"].items():
                if valid_group_intent(intent) or (
                        isinstance(intent, dict) and isinstance(intent.get("node"), str)
                        and intent["node"] in {str(key) for key in self.topology.nodes}
                        and isinstance(intent.get("minutes"), int) and isinstance(intent.get("at"), str)
                        and isinstance(intent.get("source"), str) and intent.get("phase") in {"ready", "sending"}
                        and (intent.get("elapsed") is None or isinstance(intent["elapsed"], (float, int)))):
                    self.pending_absences[token] = intent
        if self.paused_since is None:
            self.absences = restore_episodes(saved or {}, self.topology, self._alert_nodes())
        if saved:
            _LOGGER.debug("Restored equipment absence timers: count=%d", len(self.absences))
        await self.inventory_monitor.restore()
        if self.address_monitor:
            await self.address_monitor.restore()
        await self.journal.load(dt_util.utcnow().timestamp())
        self.incidents = self.journal.active
        # The cause of an incident still open across the restart was not answering: it stays
        # offline while the failure grace confirms the new evidence, rather than unknown.
        for incident in self.incidents.values():
            if incident.cause in self.topology.nodes and incident.cause not in self.health:
                self.health[incident.cause] = Health(own=Status.OFFLINE, effective=Status.OFFLINE, reason="restored")
        if (data := await self.maintenance_store.async_load()) is not None:
            self.restore_maintenance(data)

        _LOGGER.debug(
            "Restored runtime data: active_incidents=%d, history=%d, maintained_nodes=%d, global_maintenance=%s",
            len(self.incidents), len(self.journal.resolved), len(self.maintenance), self.global_maintenance,
        )

    @callback
    def start(self) -> None:
        """Watch every configured source entity and refresh at least every five seconds."""
        if self.paused_since is not None:
            if not self.snapshot or self.configuration_revision != self.snapshot.get("configuration_revision"):
                self._refresh()
            return
        entities = {
            entity_id
            for node in self.topology.nodes.values()
            for entity_id in (node.state_entity, node.inventory_tracker, node.power_switch, node.power_sensor, node.traffic_sensor, node.router_tracker, node.ssid_entity, node.bssid_entity, *node.service_entities)
            if entity_id
        }
        entities.update(wan_entities(self.wan_settings))
        self.forget_organizations()
        # Each registry event carries its own data type: one subscription each.
        self.unsubscribe.extend((
            self.hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, self.forget_organizations),
            self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self.forget_link_sources),
            self.hass.bus.async_listen(ar.EVENT_AREA_REGISTRY_UPDATED, self.forget_organizations),
            self.hass.bus.async_listen(fr.EVENT_FLOOR_REGISTRY_UPDATED, self.forget_organizations),
            self.hass.bus.async_listen(lr.EVENT_LABEL_REGISTRY_UPDATED, self.forget_organizations),
        ))
        if entities:
            self.unsubscribe.append(async_track_state_change_event(
                self.hass, entities, self.request_refresh,
            ))
        self.unsubscribe.append(async_track_time_interval(
            self.hass, self.refresh, timedelta(seconds=5),
        ))
        _LOGGER.debug("Started supervision: watched_entities=%d, poll_seconds=5", len(entities))
        self.refresh()

    async def seed_last_answers(self) -> None:
        """Date the last answer of equipment already silent before the integration kept one.

        It runs once Home Assistant has started, while silent equipment is still within its
        failure grace and reads as unknown: every equipment without a known last answer is
        read, whatever its current state. Recorder dates only a silence (the last answering
        state followed by another one), so an equipment still answering gets nothing.
        """
        entities = {
            node_id: node.state_entity
            for node_id, node in self.topology.nodes.items()
            if node.state_entity and node_id not in self.last_answer
            # An Uptime Kuma status sensor is a service probe unless declared as host reachability.
            and not (node.state_entity.startswith("sensor.") and node.kuma_mode != "reachability")
        }
        try:
            answers = await recorded_last_answers(self.hass, entities)
        except (HomeAssistantError, SQLAlchemyError) as err:
            _LOGGER.debug("Recorded last answers unavailable: error=%s", type(err).__name__)
            return
        seeded = 0
        for node_id, at in answers.items():
            if node_id in self.topology.nodes and node_id not in self.last_answer:
                self.last_answer[node_id] = at
                seeded += 1
        if seeded:
            _LOGGER.debug("Dated last answers from Recorder: equipment=%d", seeded)
            self.maintenance_store.async_delay_save(self.maintenance_payload, 300)
            self.refresh()

    @callback
    def request_refresh(self, _event: Any) -> None:
        """Coalesce state changes reported in one event-loop turn."""
        if self.pending_refresh is None:
            self.pending_refresh = self.hass.loop.call_soon(self.refresh)

    @callback
    def cancel_pending_refresh(self) -> None:
        """Cancel a coalesced refresh that has not run yet."""
        if self.pending_refresh is not None:
            self.pending_refresh.cancel()
            self.pending_refresh = None

    @callback
    def close_subscriptions(self) -> None:
        """End every WebSocket subscription bound to this runtime before it is discarded."""
        closers = tuple(self.subscription_closers)
        for close in closers:
            close()
        self.subscription_closers.clear()
        if closers:
            _LOGGER.debug("Closed topology subscriptions on unload: count=%d", len(closers))

    @callback
    def stop(self) -> None:
        """Stop watching source entities and cancel any pending refresh."""
        self.cancel_pending_refresh()
        for remove in self.unsubscribe:
            remove()
        self.unsubscribe.clear()
        _LOGGER.debug("Stopped supervision subscriptions")

    @callback
    def refresh(self, _event: Any = None) -> None:
        """Recalculate supervision; an unexpected reading must not stop later refreshes."""
        self.cancel_pending_refresh()
        if self.paused_since is not None:
            return
        try:
            self._refresh()
        except Exception as err:  # noqa: BLE001 - any failure is reported, then retried by the next refresh
            frame = traceback.extract_tb(err.__traceback__)[-1]
            # Only the exception class and code position are reported: messages can quote entity data.
            failure = (type(err).__name__, f"{PurePath(frame.filename).name}:{frame.lineno}")
            if failure != self.refresh_failure:
                self.refresh_failure = failure
                # Error type and code location only, never the message: it can quote entity data.
                _LOGGER.error("Supervision refresh failed: error=%s, location=%s; keeping the last snapshot", *failure)
                ir.async_create_issue(
                    self.hass, DOMAIN, self.refresh_issue_id, is_fixable=False,
                    severity=ir.IssueSeverity.ERROR, translation_key="supervision_refresh_failed",
                    translation_placeholders={"error": failure[0], "location": failure[1]},
                )
            return
        if self.refresh_failure is not None:
            self.refresh_failure = None
            ir.async_delete_issue(self.hass, DOMAIN, self.refresh_issue_id)
            _LOGGER.info("Supervision refresh recovered")

    @property
    def refresh_issue_id(self) -> str:
        """Return the Repairs issue identifier for refresh failures of this entry."""
        return f"supervision_refresh_failed_{self.entry_id}"

    @callback
    def clear_refresh_issue(self) -> None:
        """Remove the refresh repair when the runtime is unloaded."""
        self.refresh_failure = None
        ir.async_delete_issue(self.hass, DOMAIN, self.refresh_issue_id)

    def _refresh(self) -> None:
        """Read every source, evaluate health and incidents, then publish a snapshot if it changed."""
        now = dt_util.utcnow().timestamp()
        self.expire_maintenance(now)
        if self.paused_since is None:
            self.source_repairs.refresh(self.topology, self.wan_settings, now)
        trace = _LOGGER.isEnabledFor(logging.DEBUG)
        entities = er.async_get(self.hass)
        # Candidate access points depend on the topology alone: computed once per router and
        # network name per refresh, shared by the deductions and the published records.
        self._candidate_memo = {}
        readings = self._read_sources(entities, now, trace)
        self._trace_sources(readings)
        self._track_attachments(readings, now)
        self.node_power = published_power(self.node_power, readings.node_power)
        self.link_quality = published_links(self.link_quality, readings.link_quality, now, self.thresholds)
        self.health = evaluate(
            self.topology, readings.observations, now=now,
            previous=self.health,
            checkins={key: values["connectivity"]["last_checkin"] for key, values in readings.node_sources.items()
                      if (values["connectivity"].get("last_checkin") or 0) > self.resumed_at},
            maintenance=self.maintenance.keys(), powered_off=readings.powered_off,
            global_maintenance=self.global_maintenance, grace_period=self.supervision[FAILURE_GRACE],
            settled=self.reassess.keys(),
        )
        self._apply_settings(now)
        self._publish_refresh(readings, entities, now, trace)

    def _apply_settings(self, now: float) -> None:
        """Tell the states a changed setting gave, as a setting and never as an event of the network.

        An equipment whose presence is read differently was just evaluated from the evidence at
        hand. When its state differs from the one it held, the Journal gets one intervention
        line; the absence alert it had ends without a return, and its transition is neither a
        departure nor a reconnection (see ``setting_changes``).
        """
        changed = set()
        for node_id, (fields, before) in self.reassess.items():
            node, state = self.topology.nodes.get(node_id), self.health.get(node_id)
            if node is None or state is None or state.own.value == before:
                continue
            changed.add(node_id)
            episode = self.absences.pop(node_id, None)
            if episode is not None and episode.notified_at is not None:
                persistent_notification.async_dismiss(self.hass, f"ha_network_center_absence_{self.entry_id}_{node_id}")
            self.offline_since.pop(str(node_id), None)
            _LOGGER.info("Equipment state follows a setting: fields=%s, before=%s, after=%s",
                         ",".join(fields), before, state.own.value)
            record_change(self.hass, self.entry_id, "setting_applied", key=str(node_id), name=node.name, sources=[],
                          node=str(node_id), device=node.device_id, before=before, after=state.own.value,
                          facts={"setting": list(fields)})
        self.reassess = {}
        self.setting_changes = frozenset(changed)

    def _read_sources(self, entities: Any, now: float, trace: bool) -> RefreshReadings:
        """Read the WAN, Wi-Fi and every equipment's sources for one refresh."""
        readings = RefreshReadings(
            network_routers={key: str(value) for key, value in self.topology.network_routers.items()},
            estimated_wifi={key: str(value) for key, value in self.topology.estimated_wifi_parents.items()},
            wifi=wifi_report(self.topology, self.source_states, now, self.ssid_history, registry=entities),
            sources=Counter() if trace else None,
            devices=dr.async_get(self.hass),
        )
        for key, info in readings.wifi.items():
            if router := info.get("ssid_router"):
                readings.network_routers.setdefault(key, router)
        self._read_wan(now)
        observer_root = self.topology.roots.get(self.observer_id) if self.observer_id else None
        for node in self.topology.nodes.values():
            self._place_node(node, readings, entities, now)
            self._read_node(node, readings, entities, now, observer_root)
        self._deduce_from_networks(readings)
        self._read_ports(readings)
        self._remember_radios(readings, now)
        return readings

    def _place_node(self, node: Node, readings: RefreshReadings, entities: Any, now: float) -> None:
        """Attach one equipment to its observed network and radio, within the declared trees."""
        if node.router_tracker or node.bssid_entity:
            readings.wifi_bands[node.node_id] = self.topology.network_sources.band(node, self.source_states, now)
        if not (node.parent_id or node.is_root) and (node.router_tracker or node.bssid_entity):
            network, radio = self.topology.network_sources.attachment(node, self.source_states, entities, now)
            # A client its tracker no longer reports stays on the network of the router declared
            # for that tracker: it is absent, not unattached, and is placed when it comes back.
            if not network and node.router_tracker and node.tracker_router_id:
                network = str(node.tracker_router_id)
                readings.kept_on_router += 1
            if self.topology.children[node.node_id] or node.node_type in {"gateway", "router", "access_point", "switch"}:
                # Infrastructure can itself be an observation target. Only attach it to a declared rooted tree.
                if network and not self.topology.nodes[self.topology.roots[UUID(network)]].is_root:
                    network = None
                if radio and not self.topology.nodes[self.topology.roots[UUID(radio)]].is_root:
                    radio = None
            if network:
                readings.network_routers[node.node_id] = network
                readings.estimated_wifi.pop(node.node_id, None)
            if (not radio and not node.bssid_entity and readings.wifi[node.node_id]["radio_ap"]
                    and not self.topology.children[node.node_id]
                    and node.node_type not in {"router", "gateway", "switch", "access_point"}):
                radio = readings.wifi[node.node_id]["radio_ap"]
            if radio and node.link in {"wifi", "unknown"}:
                readings.observed_wifi[node.node_id] = radio
        if node.assigned_router_id:
            readings.network_routers[node.node_id] = str(node.assigned_router_id)
            for associations in (readings.estimated_wifi, readings.observed_wifi):
                if (ap := associations.get(node.node_id)) and serving_router(self.topology, UUID(ap)) != node.assigned_router_id:
                    associations.pop(node.node_id)

    def _read_node(self, node: Node, readings: RefreshReadings, entities: Any, now: float, observer_root: UUID | None) -> None:
        """Read one equipment's connectivity, presence, power and traffic sources."""
        sources = readings.sources
        observation, connectivity_diagnostic = read_connectivity(
            node, self.source_states, entities, self.observer_id,
            observer_root == self.topology.roots[node.node_id], now,
            self.supervision[CONNECTIVITY_DEFAULT_AGE],
        )
        if (observation is not None and observation.reachable and not observation.service
                and observation.observed_at > self.last_answer.get(node.node_id, 0)):
            self.last_answer[node.node_id] = observation.observed_at
            # Written at most every five minutes, and on shutdown by the store itself.
            self.maintenance_store.async_delay_save(self.maintenance_payload, 300)
        diagnostics: dict[str, Any] = {"connectivity": connectivity_diagnostic}
        tracker_observation = inventory_observation(node, self.source_states, entities, now)
        if tracker_observation:
            readings.observations.append(tracker_observation)
            if (tracker_observation.reachable and node.link != "wired"
                    and not readings.wifi_bands.get(node.node_id, (None,))[0]):
                state = self.source_states.get(tracker_observation.entity_id)
                if band := client_band(state, now, node.network_max_age):
                    readings.wifi_bands[node.node_id] = (band, "tracker")
        if node.inventory_entities:
            ap_id = readings.observed_wifi.get(node.node_id) or readings.wifi[node.node_id]["radio_ap"]
            ap = self.topology.nodes.get(UUID(ap_id)) if ap_id else None
            present = bool(ap or (tracker_observation and tracker_observation.reachable) or (
                observation and observation.reachable and not observation.service
            ))
            readings.inventory_values[node.node_id] = {
                "band": readings.wifi_bands.get(node.node_id, (None, None))[0],
                "access_point": ap.name if ap else None,
                # Absent once a source says so: the router that reports the client away, or its own
                # host reachability. Without either, nothing is known.
                "presence": True if present else False if (
                    (tracker_observation is not None and tracker_observation.reachable is False)
                    or (observation is not None and observation.reachable is False and not observation.service)) else None,
            }
        readings.node_sources[node.node_id] = diagnostics
        if observation is not None:
            readings.observations.append(observation)
        if sources is not None:
            sources[f"{connectivity_diagnostic.get('provider', 'none')}_{connectivity_diagnostic['quality']}"] += 1
            if scope := connectivity_diagnostic.get("scope"):
                sources[f"scope_{scope}"] += 1
        if self.still_switched_off(node.node_id, observation):
            readings.powered_off.add(node.node_id)
        if node.power_switch:
            power = self.source_states.get(node.power_switch)
            switch_quality = power_switch_quality(power)
            if (power is not None and switch_quality == "observed" and power.state == STATE_OFF
                    and power.last_reported.timestamp() >= self.resumed_at):
                readings.powered_off.add(node.node_id)
            diagnostics["power_switch"] = switch_quality
            if sources is not None:
                sources[f"power_switch_{switch_quality}"] += 1
        if node.power_sensor:
            watts, quality = measurement(self.source_states.get(node.power_sensor), "power", now, 300)
            diagnostics["power"] = quality
            if watts is not None:
                readings.node_power[node.node_id] = watts
            if sources is not None:
                sources[f"power_{quality}"] += 1
        if node.traffic_sensor:
            if node.parent_id is None:
                diagnostics["traffic"] = "no_parent"
            else:
                rate, quality = measurement(self.source_states.get(node.traffic_sensor), "traffic", now, 300)
                diagnostics["traffic"] = quality
                if rate is not None:
                    readings.node_traffic[node.node_id] = rate
            if sources is not None:
                sources[f"traffic_{diagnostics['traffic']}"] += 1
        self._read_link(node, readings, entities, now)

    def _read_link(self, node: Node, readings: RefreshReadings, entities: Any, now: float) -> None:
        """Read what Home Assistant holds about the equipment's link: signal, negotiated rates, response time."""
        if not (node.router_tracker or node.device_id or node.state_entity):
            return
        if (sources := self._link_sources.get(node.node_id)) is None:
            sources = self._link_sources[node.node_id] = link_sources(node, entities, readings.devices)
        if not (node.router_tracker or sources.signal_sensors or sources.response_entity):
            # Nothing can hold a reading of this link: most wired equipment stop here.
            return
        if not (link := read_link_from(node, self.source_states, sources, now, self.thresholds)):
            return
        readings.link_quality[node.node_id] = link
        if readings.sources is not None:
            readings.sources["link_signal"] += "signal_dbm" in link
            readings.sources["link_rate"] += "rate_down_mbps" in link or "rate_up_mbps" in link
            readings.sources["link_response"] += "response_ms" in link

    def _trace_sources(self, readings: RefreshReadings) -> None:
        """Log the observation source counts when they differ from the previous refresh."""
        if readings.sources is None:
            return
        band_counts = dict(Counter(band for band, _ in readings.wifi_bands.values() if band is not None))
        observation_summary = (dict(readings.sources), len(readings.powered_off), band_counts)
        if observation_summary != self.observation_summary:
            self.observation_summary = observation_summary
            _LOGGER.debug("Observation sources changed: counts=%s, power_off_signals=%d, client_bands_ghz=%s",
                          *observation_summary)

    def _trace_placement(self, readings: RefreshReadings) -> None:
        """Log how many clients two placement decisions concern, when the counts change.

        The decisions: a client its tracker no longer reports stays on the network of the
        router declared for that tracker, and a client without a declared link that the
        router sees on a cable is offered no access point.
        """
        placement_summary = (readings.kept_on_router, self._wired_without_candidate)
        if placement_summary != self.placement_summary:
            self.placement_summary = placement_summary
            _LOGGER.debug("Placement decisions changed: absent_clients_kept_on_router_network=%d, "
                          "wired_clients_without_access_point_candidate=%d", *placement_summary)

    def _publish_refresh(self, readings: RefreshReadings, entities: Any, now: float, trace: bool) -> None:
        """Reconcile incidents, build the snapshot and publish it when it changed."""
        observations, network_routers, wifi = readings.observations, readings.network_routers, readings.wifi
        node_sources, inventory_values = readings.node_sources, readings.inventory_values
        old_ids = {item.incident_id for item in self.incidents.values()}
        changes: Iterable[Any] = ()
        if self.paused_since is None:
            if self.alerts_ready:
                self._advance_absences(now, observations, network_routers)
            self.incidents, changes = reconcile(self.topology, self.health, self.incidents, now, self.setting_changes)
            self.journal.update(self.incidents, changes, now)
        previous_lan = self.lan_summary.status if self.lan_summary else None
        self.lan_summary, self.branches = summarize(
            self.topology, self.health, self.incidents, global_maintenance=self.global_maintenance,
        )
        if previous_lan != self.lan_summary.status:
            _LOGGER.info("LAN summary changed: previous=%s, current=%s, known=%d, supervised=%d",
                         previous_lan, self.lan_summary.status, self.lan_summary.counts["known"],
                         self.lan_summary.counts["supervised"])
        self._announce_incidents(changes, old_ids)
        self._wired_without_candidate = 0
        self._deduced_wifi, self._wifi_links = readings.deduced_wifi, readings.wifi_links
        self._ports, self._path_rates = readings.ports, readings.path_rates
        self.radio_fills = readings.radio_fills
        payload: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "configuration_revision": self.configuration_revision,
            "lan": self.lan_summary.payload(),
            "wan": self.wan,
            "display": {"animations": self.animations, "appearance": self.appearance},
            "last_export": self.last_export,
            "discovery_settings": self.discovery_settings,
            "address_alert": self.address_alert,
            "network_controls": self.network_controls,
            "address_sweep": self.address_sweep,
            "reverse_dns": self.reverse_dns,
            "address_plans": self._address_plans(),
            "address_findings": self.address_findings,
            "access_point_detail_missing": self.topology.network_sources.missing_ap_detail(
                self.topology, self.source_states, entities, self._entry_options),
            # Networks the clients report that an access point does not declare yet.
            "wifi_proposals": [{key: value for key, value in item.items() if key != "entity"}
                               for item in readings.radio_proposals
                               if (item["node_id"], item["ssid"], item.get("bssid")) not in self.refused_proposals],
            # The proposals an administrator refused: they are no longer made, and can be offered again.
            "wifi_refusals": [{"node_id": node_id, "ssid": ssid, **({"bssid": bssid} if bssid else {})}
                              for node_id, ssid, bssid in sorted(self.refused_proposals, key=lambda item: (item[0], item[1], item[2] or ""))],
            "lost_sources": self._lost_sources(),
            "supervision": dict(self.supervision),
            "thresholds": dict(self.thresholds),
            "paused_since": self.paused_since,
            "global_maintenance": self.global_maintenance,
            "global_maintenance_until": self.global_maintenance_until,
            "observer_node_id": str(self.observer_id) if self.observer_id else None,
            "nodes": [
                self._node_payload(node, entities, now, wifi, readings.wifi_bands, readings.observed_wifi,
                                   network_routers, readings.estimated_wifi, readings.node_traffic, readings.last_wifi)
                for node in self.topology.nodes.values()
            ],
            "incidents": [
                {
                    "incident_id": str(item.incident_id), "cause": str(item.cause),
                    "severity": item.severity, "opened_at": item.opened_at,
                    "affected": sorted(str(node_id) for node_id in item.affected),
                }
                for item in self.incidents.values()
            ],
        }
        self._trace_placement(readings)
        self.inventory_values = inventory_values
        previous_evidence, self.node_evidence = self.node_evidence, {
            str(node.node_id): {"wifi_evidence": wifi[node.node_id]["wifi_evidence"],
                                "wifi_diagnostics": wifi[node.node_id]["wifi_diagnostics"],
                                "source_diagnostics": node_sources[node.node_id],
                                # When the signal was measured: it changes at every report, so only an open record reads it.
                                **({"signal_at": at} if (at := readings.link_quality.get(node.node_id, {}).get("signal_at")) else {})}
            for node in self.topology.nodes.values()}
        for item in payload["nodes"]:
            if values := inventory_values.get(UUID(item["node_id"])):
                item["inventory_readings"] = values
            if item["effective_status"] == "unknown":
                # No news: what is missing, so that the panel says it instead of a bare "unknown".
                item["silent"] = silence(node_sources.get(UUID(item["node_id"]), {}).get("connectivity", {}))
        if payload == self.snapshot:
            return
        if trace:
            self._trace_wifi_review(wifi, previous_evidence)
        if self.paused_since is None:
            self._record_transitions(payload, now)
        self._publish(payload, trace)

    def _read_wan(self, now: float) -> None:
        """Read the Internet access and log status changes once, not on every refresh."""
        previous_wan = self.wan
        self.wan = read_wan(self.source_states, self.wan_settings, now, self.thresholds[LATENCY_FAILED_MS])
        if self.source_states.disabled:
            registry = er.async_get(self.hass)
            self.wan["line_entities"] = [key for key in self.wan["line_entities"]
                                         if not (entity := registry.async_get(key)) or entity.platform not in self.source_states.disabled]
        if previous_wan is None or previous_wan["status"] != self.wan["status"]:
            _LOGGER.info("WAN status changed: previous=%s, current=%s",
                         previous_wan["status"] if previous_wan else None, self.wan["status"])
        if previous_wan is None or previous_wan["quality"] != self.wan["quality"]:
            _LOGGER.debug("WAN source quality changed: %s", self.wan["quality"])

    def _announce_incidents(self, changes: Iterable[Any], old_ids: set[UUID]) -> None:
        """Log and fire one Home Assistant event per opened, updated or resolved incident."""
        for incident in changes:
            event = (
                "resolved" if incident.resolution else
                "updated" if incident.incident_id in old_ids else "opened"
            )
            _LOGGER.info(
                "Incident %s: severity=%s, confidence=%s, affected=%d, resolution=%s",
                event, incident.severity, incident.confidence, len(incident.affected),
                incident.resolution or "none",
            )
            self.hass.bus.async_fire(f"ha_network_center_incident_{event}", {
                "incident_id": str(incident.incident_id), "cause": str(incident.cause),
                "confidence": incident.confidence, "severity": incident.severity,
                "resolution": incident.resolution,
            })

    @callback
    def publish_address_sweep(self, status: dict[str, Any]) -> None:
        """Publish what the address sweep covers when it changes."""
        self.address_sweep = status
        if self.snapshot and self.snapshot.get("address_sweep") != status:
            self._publish({**self.snapshot, "address_sweep": status}, False)

    def _address_plans(self) -> list[dict[str, Any]] | None:
        """The address plan of each network, computed again when the records or the address readings changed.

        None until the first address reading: nothing is known of the networks before it.
        """
        monitor = self.address_monitor
        if monitor is None or not monitor.readings:
            return None
        records = monitor.entry.data.get("nodes", [])
        key = (id(records), monitor.readings, monitor.networks)
        if self._plan_cache[0] != key:
            changes = {node: state["fixed_change"] for node, state in monitor.nodes.items()
                       if isinstance(state.get("fixed_change"), dict)}
            plans = address_plans(records, monitor.networks, monitor.unknown, changes,
                                  {record["node_id"]: tracking(record) for record in records})
            # The records are kept with the key: a list of the same identity is the same list.
            self._plan_cache = (key, plans, records)
            _LOGGER.debug("Address plans computed: networks=%d, occupied=%d", len(plans),
                          sum(plan["counts"]["occupied"] for plan in plans))
        return self._plan_cache[1]

    @callback
    def publish_reverse_dns(self, status: dict[str, Any]) -> None:
        """Publish what the reverse DNS probe does when it changes."""
        self.reverse_dns = status
        if self.snapshot and self.snapshot.get("reverse_dns") != status:
            self._publish({**self.snapshot, "reverse_dns": status}, False)

    @callback
    def _lost_sources(self) -> list[dict[str, Any]]:
        """The records that lost a source entity Home Assistant deleted and still name none in its place."""
        found = []
        for key, fields in sorted(self.lost_sources.items()):
            try:
                node = self.topology.nodes.get(UUID(key))
            except ValueError:
                continue
            if node is not None and (still := [field for field in fields if not getattr(node, field, None)]):
                found.append({"node_id": key, "fields": still})
        return found

    def publish_address_findings(self, findings: dict[str, list[dict[str, Any]]]) -> None:
        """Publish the sources that stopped giving addresses and the ignored records no longer seen."""
        self.address_findings = findings
        if self.snapshot and self.snapshot.get("address_findings") != findings:
            self._publish({**self.snapshot, "address_findings": findings}, False)

    @callback
    def alert_address_change(self, key: str, name: str, before: str, after: str, carried: int, movable: bool = False) -> bool:
        """Queue the alert of one backbone address change; False when the alert is off or silenced.

        `movable`: the new address is dynamic and lies in a declared DHCP range, so the
        alert adds that a reservation on the router would keep it from changing again.
        """
        if not self.address_alert["enabled"] or silenced(self.snapshot, key):
            return False
        message = f"{before} → {after}"
        if carried:
            message += " · " + self.address_alert_text["dependents"].replace("{count}", str(carried))
        if movable:
            message += " · " + self.address_alert_text["reserve"]
        self.queue_notification(self.address_alert["target"], f"ha_network_center_address_{self.entry_id}_{key}",
                                f"{name} · {self.address_alert_text['changed']}", message, "address", "address")
        _LOGGER.info("Queued a backbone address alert: external=%s", bool(self.address_alert["target"]))
        return True

    @callback
    def forget_link_sources(self, _event: Any = None) -> None:
        """An entity was added, removed or changed: the link entities are looked up again."""
        self._link_sources.clear()

    def _trace_wifi_review(self, wifi: dict[UUID, dict[str, Any]], previous_evidence: dict[str, dict[str, Any]]) -> None:
        """Log Wi-Fi conflict and source-quality counts when they differ from the published snapshot."""
        findings = Counter(issue for item in wifi.values() for issue in item["wifi_issues"])
        quality = Counter(source["quality"] for item in wifi.values()
                          for source in item["wifi_diagnostics"].values())
        previous_nodes = self.snapshot.get("nodes", ())
        previous_findings = Counter(issue for item in previous_nodes for issue in item["wifi_issues"])
        previous_quality = Counter(source["quality"] for item in previous_evidence.values()
                                   for source in item["wifi_diagnostics"].values())
        if (findings, quality) != (previous_findings, previous_quality):
            _LOGGER.debug("Wi-Fi review changed: conflicts=%s, source_quality=%s", dict(findings), dict(quality))

    def _publish(self, payload: dict[str, Any], trace: bool) -> None:
        """Store a changed snapshot with its delta, bump the revision and notify subscribers."""
        self.last_delta = snapshot_delta(self.snapshot, payload, self.revision)
        self.snapshot = payload
        self.revision += 1
        if trace:
            # What changed, then the status summary only when it differs from the last one
            # logged: a new Internet reading every 30 s does not repeat unchanged counts.
            delta = self.last_delta
            changed = sorted(delta["changes"]) if delta is not None else ["full_snapshot"]
            nodes = len(delta["node_changes"]) if delta is not None else len(payload.get("nodes", ()))
            summary = (dict(Counter(state.effective.value for state in self.health.values())),
                       dict(Counter(state.reason for state in self.health.values())),
                       dict(Counter(branch.status for branch in self.branches.values())), len(self.incidents))
            if summary != self._logged_summary:
                self._logged_summary = summary
                _LOGGER.debug("Published topology revision %d: changed=%s, nodes_changed=%d, statuses=%s, reasons=%s, "
                              "branches=%s, active_incidents=%d, listeners=%d",
                              self.revision, changed, nodes, *summary, len(self.listeners))
            else:
                _LOGGER.debug("Published topology revision %d: changed=%s, nodes_changed=%d",
                              self.revision, changed, nodes)
        for notify in tuple(self.listeners):
            notify()

    @callback
    def apply_display_options(self, options: Mapping[str, Any]) -> None:
        """Publish changed display preferences (animations, colours) to every open panel and card."""
        animations = bool(options.get(STATUS_ANIMATIONS, True))
        chosen = options.get(APPEARANCE)
        appearance = chosen if isinstance(chosen, str) and chosen in APPEARANCES else "integration"
        if (animations, appearance) == (self.animations, self.appearance):
            return
        self.animations = animations
        self.appearance = appearance
        _LOGGER.info("Display preference updated: animations=%s, appearance=%s", animations, appearance)
        self.refresh()

    @callback
    def forget_assembled_days(self, _event: Any = None) -> None:
        """Drop the Journal days and quality reports kept assembled, so that they are read again.

        They depend on the thresholds and on Home Assistant's time zone: a day cut at another
        midnight, or counted with another threshold, is no longer the day to show.
        """
        self.quality_cache.clear()
        self.journal_recent.clear()
        self.journal_days.clear()

    @callback
    def apply_supervision_options(self, options: Mapping[str, Any], *, refresh: bool = True) -> None:
        """Apply the supervision settings shared by every equipment.

        A missing or out-of-range value falls back to its default, so a damaged option
        never stops supervision.
        """
        self.alert_rules = options.get("alert_rules", {})
        limits = resolve_thresholds(options.get(THRESHOLDS))
        if limits != self.thresholds:
            # A threshold applies from the next reading. It changes how readings are told, never
            # what happened: the reports and Journal days already assembled are read again.
            self.thresholds = limits
            self.attachments.limits = limits
            self.forget_assembled_days()
            _LOGGER.info("Thresholds applied: changed=%d", sum(limits[key] != THRESHOLD_DEFAULTS[key] for key in limits))
            if refresh:
                self.request_refresh(None)
        refused = frozenset((item[0], item[1], item[2]) for item in options.get(REFUSED_PROPOSALS, ())
                            if isinstance(item, list) and len(item) == 3 and isinstance(item[0], str) and isinstance(item[1], str)
                            and (item[2] is None or isinstance(item[2], str)))
        # The sources to review: those a record lost that nobody acknowledged yet.
        lost = {key: tuple(field for field in SOURCE_FIELDS if field in memory)
                for key, memory in options.get(LOST_SOURCES, {}).items()
                if isinstance(key, str) and isinstance(memory, Mapping) and not memory.get("seen")}
        # What the snapshot publishes from the options: a changed value is published at the next refresh.
        for name, value in (("refused_proposals", refused), ("lost_sources", lost),
                            ("identity_profiles", options.get("identity_profiles", {}))):
            if value != getattr(self, name):
                setattr(self, name, value)
                if refresh:
                    self.request_refresh(None)
        disabled = set(options.get(DISABLED_SOURCES, ()))
        if self.source_states.disabled != disabled:
            self.source_states.disabled = disabled
            self.source_repairs.disabled_sources = disabled
            self.source_repairs.associations_checked_at = None
            self.ssid_history.clear()
            self.topology.network_sources = NetworkSources(self.topology)
            if refresh:
                self.request_refresh(None)
        self.network_controls = {key: options.get(key, default) for key, default in NETWORK_CONTROLS.items()}
        self.discovery_settings = {"targets": list(options.get(DISCOVERY_NOTIFY_TARGETS, [])),
                                   "virtual_neighbors": options.get(VIRTUAL_NEIGHBORS, False)}
        target = options.get(BACKBONE_IP_ALERT_TARGET)
        self.address_alert = {"enabled": options.get(BACKBONE_IP_ALERT) is True,
                              "target": target if isinstance(target, str) else None}
        panel_settings = {"discovery_settings": self.discovery_settings, "network_controls": self.network_controls,
                          "address_alert": self.address_alert}
        enabled = self.network_controls[SUPERVISION_ENABLED]
        if enabled and not refresh:
            self.resumed_at = options.get(SUPERVISION_CHANGED_AT, 0)
        toggled = enabled != (self.paused_since is None)
        if toggled:
            now = options.get(SUPERVISION_CHANGED_AT) or dt_util.utcnow().timestamp()
            had_absences = bool(self.absences)
            self.absences.clear()
            if refresh and had_absences:
                self.absence_store.async_delay_save(self.absence_payload, 1)
            self.offline_since.clear()
            self.paused_since = None if enabled else now
            if enabled:
                # The equipment keep the state they held: they are read again at once from what
                # Home Assistant holds now, and a state that changed during the pause is told then.
                self.resumed_at = now
            if refresh:
                self.stop()
                if not enabled and self.snapshot:
                    self._publish({**self.snapshot, "paused_since": now, **panel_settings}, False)
                self.start()
            _LOGGER.info("Network supervision changed: enabled=%s", enabled)
        if refresh and self.snapshot and any(self.snapshot.get(k) != v for k, v in panel_settings.items()):
            self._publish({**self.snapshot, **panel_settings}, False)
        settings = {}
        for key, default in SUPERVISION_DEFAULTS.items():
            low, high = SUPERVISION_RANGES[key]
            value = options.get(key, default)
            settings[key] = value if isinstance(value, int) and not isinstance(value, bool) and low <= value <= high else default
        if settings == self.supervision:
            return
        self.supervision = settings
        self.journal.retention_seconds = settings[INCIDENT_RETENTION] * 86400
        self.journal.max_resolved = settings[INCIDENT_LIMIT]
        _LOGGER.info("Supervision settings applied: grace_seconds=%d, connectivity_max_age=%d, "
                     "retention_days=%d, history_limit=%d, stale_fault_days=%d", settings[FAILURE_GRACE],
                     settings[CONNECTIVITY_DEFAULT_AGE], settings[INCIDENT_RETENTION], settings[INCIDENT_LIMIT],
                     settings[STALE_FAULT_DAYS])
        if refresh:
            self.refresh()

    def apply_wan_options(self, options: Mapping[str, Any]) -> None:
        """Apply changed Internet access settings and restart the source watchers."""
        settings = wan_settings(options)
        if settings == self.wan_settings:
            return
        self.wan_settings = settings
        _LOGGER.info("WAN configuration updated: source_count=%d, line_entities=%d",
                     sum(bool(settings.get(field)) for field in WAN_FIELDS.values()), len(settings.get(WAN_LINE) or ()))
        self.stop()
        self.start()

    @callback
    def update_topology(self, topology: Topology, observer_id: UUID | None  =  None) -> None:
        """Switch to a new topology: a setting never invents an event.

        A record edited without changing how its presence is read (its name, its parent,
        its link, its ports, its radios, its importance, its delays) keeps its state, its
        grace, its incident and its absence alert. A record whose presence is read
        differently (``PRESENCE_FIELDS``) keeps its state too, and is evaluated at once from
        the evidence at hand at the next refresh, without grace and without waiting as
        unknown. Another observer changes who sees a failure, not what is known: nothing is
        forgotten.
        """
        _LOGGER.info("Topology configuration changed: previous_nodes=%d, nodes=%d, observer_changed=%s",
                     len(self.topology.nodes), len(topology.nodes), observer_id != self.observer_id)
        _LOGGER.debug("Configured application monitors: count=%d",
                      sum(len(node.service_entities) for node in topology.nodes.values()))
        self.stop()
        for key, node in topology.nodes.items():
            previous = self.topology.nodes.get(key)
            earlier = self.health.get(key)
            if previous is None or earlier is None:
                continue
            fields = tuple(name for name in PRESENCE_FIELDS if getattr(previous, name) != getattr(node, name))
            # Observing instead of supervising, or the reverse, changes whether an absence counts.
            if (previous.importance == "ignored") != (node.importance == "ignored"):
                fields = (*fields, "tracking")
            if fields:
                # The new reading is judged on its own evidence, not on a failure window of the old one.
                self.health[key] = replace(earlier, pending_since=None, failure_key=())
                self.reassess[key] = (fields, self.reassess.get(key, (None, earlier.own.value))[1])
        self.ssid_history = {key: value for key, value in self.ssid_history.items() if key in topology.nodes}
        self.topology = topology
        self._candidate_memo = {}
        self._link_sources = {}
        self.configuration_revision += 1
        self.observer_id = observer_id
        self.health = {key: value for key, value in self.health.items() if key in topology.nodes}
        self.reassess = {key: value for key, value in self.reassess.items() if key in topology.nodes}
        self.start()
        self.node_entities.request_sync()

    @callback
    def detailed_nodes(self) -> list[dict[str, Any]]:
        """Return the published equipment rows together with their evidence, for server-side readers."""
        return [{**row, **self.node_evidence.get(row["node_id"], {})} for row in self.snapshot.get("nodes", ())]

    def get_snapshot(self) -> dict[str, Any]:
        """Return the published snapshot with its revision."""
        entity = er.async_get(self.hass).async_get_entity_id("event", DOMAIN, f"{self.entry_id}_network_changes")
        return {**self.snapshot, "revision": self.revision, "change_entity_id": entity}
