"""Collect selected HA entity observations and publish an in-memory snapshot."""

from __future__ import annotations

import logging
from asyncio import Future, Handle, Lock, Task
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from ipaddress import IPv4Network
from dataclasses import replace
from datetime import timedelta
from typing import TYPE_CHECKING, Any
from uuid import UUID

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import floor_registry as fr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import label_registry as lr
from homeassistant.helpers.event import async_track_point_in_utc_time, async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util
from sqlalchemy.exc import SQLAlchemyError

from ..addresses.address_alerts import silenced
from ..addresses.identity_probes import PROBES
from ..alerts.absence_alerts import Absence, absence_store, restore_episodes
from ..alerts.alert_delivery import AlertQueue
from ..alerts.alert_messages import WORDS, Writer
from ..alerts.alert_outages import LOCAL, Outage, Reach, decode_outage, decode_reach, from_former
from ..alerts.alert_settings import AlertSettings
from ..alerts.delivery_log import DeliveryLog
from ..alerts.version_notice import VERSION_WORDS, VersionNotices
from ..const import (
    DOMAIN,
    FAILURE_GRACE,
    NETWORK_CONTROLS,
    SCHEMA_VERSION,
    SUPERVISION_DEFAULTS,
    VERSION,
)
from ..inventory.source_repairs import SourceRepairs
from ..model.channel_plan import HomeNetwork
from ..model.address_plan import address_plans, listed_for
from ..model.reservations import Reservations, assignment
from ..model.alert_rules import DailyDigests
from ..model.equipment_edits import tracking
from ..model.finite import is_time
from ..model.health import Health, evaluate, under_maintenance
from ..model.incidents import reconcile
from ..model.models import Node, Status
from ..model.refresh_readings import DecidedPass, RefreshReadings, published_power
from ..model.summary import summarize
from ..model.thresholds import DEFAULTS as THRESHOLD_DEFAULTS
from ..model.thresholds import LATENCY_FAILED_MS
from ..model.topology import Topology
from ..model.uplinks import Uplinks
from ..model.wifi_modes import modes_in_force
from ..sources.link_quality import LinkSources, published_links
from ..sources.direct_listeners import DirectListener
from ..sources.home_radios import Known
from ..sources.listener_versions import ListenerVersion, listener_versions, to_update, with_agents
from ..sources.listeners import (
    LISTENER_SOURCE,
    ListenerCache,
    ListenerClearing,
    ListenerIndex,
    ListenerSlots,
    listener_object,
    listeners_to_check,
)
from ..sources.access_points import questions_left
from ..sources.network_sources import NetworkSources
from ..sources.provider_settings import SourceStates
from ..sources.wan import read_wan, wan_entities
from ..storage.incident_journal import IncidentJournal, maintenance_store
from ..storage.journal import record_change
from ..storage.run_log import RunLog
from ..storage.stored_records import Notice, decode_former_alert, decode_notice, former_notice
from .agent_watch import AgentWatch
from .answer_history import recorded_last_answers
from .attachment_changes import AttachmentTracker
from .channel_watch import ChannelWatch
from .late_sources import LateSources
from .maintenance_state import MaintenanceChange, MaintenanceState
from .named_access_points import NamedAccessPoints
from .node_entities import NodeEntities
from .node_rows import NodeRows
from .option_updates import OptionUpdates
from .radio_changes import RadioChangeTracker, security_findings
from .radio_loads import RadioLoads
from .refresh_effects import EffectGuard, failure_of
from .setting_preview import SettingPreview, presence_changes
from .snapshot_builder import SnapshotInputs, annotate_row, build_snapshot, keep_unchanged, lost_source_rows, node_evidence
from .snapshot_publisher import SnapshotPublisher
from .source_reading import SourceReading
from .wifi_refresh import WifiRefresh

if TYPE_CHECKING:

    from ..model.summary import Summary
    from .inventory_monitor import InventoryMonitor
    from .source_watch import SourceWatch

_LOGGER = logging.getLogger(__name__)


# The top-level snapshot fields other parts of the integration publish between two refreshes,
# each kept on the runtime under the same name (see ``publish_fields``).
PUBLISHED_FIELDS = frozenset({
    "address_sweep", "probe_cycle", "reverse_dns", "identity_probes", "address_findings", "last_export",
    "paused_since", "discovery_settings", "network_controls", "address_alert", "alert_settings", "alerts_unreached",
    "storage_failed_at", "sources", "channel_analysis", "wifi_modes", "agents",
})


class Runtime(AlertQueue, WifiRefresh, NodeRows, MaintenanceState, SettingPreview, SourceReading, OptionUpdates):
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
        self.wifi_modes = modes_in_force(None)
        self.paused_since: float | None = None
        self.resumed_at = 0.0
        self.topology = topology
        # What the trackers and sensors of this tree said: another tree starts without readings.
        self.network_sources = NetworkSources(topology)
        self.observer_id = observer_id
        self.health: dict[UUID, Any] = {}
        # Equipment whose way of reading presence an administrator just changed, with the
        # fields changed and the state held before: read again at the next refresh.
        self.reassess: dict[UUID, tuple[tuple[str, ...], str]] = {}
        # The evidence of the last refresh: its observations, the equipment switched off and the check-ins.
        self._evidence: tuple[list[Any], set[UUID], dict[UUID, float]] = ([], set(), {})
        # The equipment whose state the last refresh changed because of such a setting: their
        # transition is no departure, no return and no alert.
        self.setting_changes: frozenset[UUID] = frozenset()
        # Those a setting changed during the pause in progress: what follows from it is told once it ends.
        self._changed_in_pause: frozenset[UUID] = frozenset()
        self.journal = IncidentJournal(hass, entry_id)
        self.deliveries = DeliveryLog(hass)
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
        # Which thresholds and time zone the reports are read with: it moves each time they
        # change, so that a read started before never answers or fills a cache after.
        self.assembled_generation = 0
        # Quality reports being read, shared by identical requests of one generation.
        self.quality_reads: dict[tuple[int, int, float | None, tuple[tuple[str, str], ...]], Future[dict[str, Any]]] = {}
        # Recent quality reports and Journal views of the present, with when they were read.
        self.quality_cache: dict[tuple[int, float | None, tuple[tuple[str, str], ...]], tuple[float, dict[str, Any]]] = {}
        self.journal_recent: dict[tuple[str, str | None], tuple[float, dict[str, Any]]] = {}
        # The Zigbee and Thread networks last read, with the sources turned off then and when.
        self.home_networks: tuple[frozenset[str], float, tuple[HomeNetwork, ...], Known] | None = None
        self.home_networks_lock = Lock()
        # Journal days being read, shared by identical requests, and past days already
        # assembled (they no longer change), newest last.
        self.journal_reads: dict[tuple[int, str, str | None], Future[Any]] = {}
        self.attachments = AttachmentTracker()
        # The channel of each declared radio and the protection of each declared network, as the
        # Wi-Fi listeners last heard them, and the findings an administrator marked as seen.
        self.radio_changes = RadioChangeTracker()
        # The access points on a cable, and since when each has gone on without it.
        self.uplinks = Uplinks()
        # How busy their channels were over the last minutes: what the Wi-Fi advice rests on.
        self.radio_loads = RadioLoads()
        self.security_seen: frozenset[str] = frozenset()
        # The topology whose removed devices the tracker has already forgotten.
        self._attachments_topology: Any = None
        self._radio_changes_topology: Any = None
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
        self.alerts = AlertSettings()
        self.alert_writer = Writer({})
        self.outages: list[Outage] = []
        self.reaches: dict[str, Reach] = {}
        self.internet_since: float | None = None
        self.alert_shown: tuple[str, str] | None = None
        self.alert_returned: set[str] = set()
        self.covered: dict[UUID, tuple[int, str | None]] = {}
        self.absence_store = absence_store(hass, entry_id)
        self.absence_boot = dt_util.utcnow().timestamp()
        self.absence_last_tick = self.absence_boot
        self.absence_saved_at = 0.0
        self.absence_signature: dict[UUID, dict[str, Any]] = {}
        self.alert_delivery_lock = Lock()
        self.pending_notices: dict[str, Notice] = {}
        self.delivery_task: Task[None] | None = None
        self.alerts_ready = False
        self.offline_since: dict[str, float] = {}
        # The published snapshot, its revision, its delta and its subscribers (see ``snapshot_publisher``).
        self.publisher = SnapshotPublisher()
        # The effects of a refresh outside the snapshot, each kept from stopping the others.
        self.effects = EffectGuard()
        self.pending_refresh: Handle | None = None
        # During a pause: what the sources said when it began, and the end of the next maintenance to end.
        self._held: DecidedPass | None = None
        self._maintenance_end: Callable[[], None] | None = None
        self.late_sources = LateSources(hass, self.read_again)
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
        # Time a tracker of the network last saw each equipment known through its trackers alone,
        # and the equipment they see now, whose time is not written yet.
        self.last_seen: dict[UUID, float] = {}
        self._in_sight: set[UUID] = set()
        # Last access point observed for each Wi-Fi client, with the time it was last seen
        # there: a client that sleeps or is switched off keeps it until a new observation.
        self.last_radio: dict[UUID, tuple[str, float]] = {}
        # The clients whose last access point is the one a Wi-Fi listener hears them with.
        self._radio_heard: set[UUID] = set()
        # The last link detected for each equipment without a declared one, with the time it
        # was last seen, and since when nothing has told the link of the others.
        self.last_link: dict[UUID, tuple[str, float, float | None]] = {}
        self.link_unknown_since: dict[UUID, float] = {}
        # When the times of the detected links were last written: once an hour for all of them.
        self._links_saved_at = 0.0
        # The router tracker of each client and the last time a radio reading described it:
        # that tracker's address is a Wi-Fi interface, so a router reporting it on a cable
        # sees it through a bridge (see _set_aside_bridged_wired).
        self.radio_seen: dict[UUID, tuple[str, float]] = {}
        self._radio_seen_saved_at = 0.0
        # Status summary of the last "Published network revision" line, repeated only on change.
        self._logged_summary: tuple[Any, ...] | None = None
        self._candidate_memo: dict[tuple[str, str | None], dict[str, list[str]]] = {}
        # The entities each record's link is read from, kept until a registry or the topology changes.
        self._link_sources: dict[tuple[UUID, str | None], LinkSources] = {}
        # Who is believed when a router and a Wi-Fi listener place one client differently, and
        # the access points a router names for clients that are not there.
        self.named_access_points = NamedAccessPoints()
        self.access_point_doubts: list[dict[str, Any]] = []
        self._doubts_told = self._followed_told = 0
        self._kept_wifi: frozenset[UUID] = frozenset()
        # Area, floor, labels and hardware of each equipment, read from the registries once and
        # kept until a registry or the topology changes (see start and update_topology).
        self._organizations: dict[UUID, dict[str, Any]] = {}
        # When each client's last access point was last scheduled for saving.
        self._last_radio_saved: dict[UUID, float] = {}
        # Time of the last YAML export, shown in Administration so a backup is not forgotten.
        self.last_export: float | None = None
        self.maintenance_store = maintenance_store(hass, entry_id)
        self._write_due: float | None = None
        self.global_maintenance = False
        self.global_maintenance_until: float | None = None
        self.unsubscribe: list[Callable[[], None]] = []
        self.ssid_history: dict[Any, Any] = {}
        self.observation_summary: tuple[Any, ...] | None = None
        # Placement decisions of the last refresh, traced when their counts change.
        self.placement_summary: tuple[int, int] | None = None
        self._wired_without_candidate = 0
        self._deduced_wifi: set[UUID] = set()
        # Clients a Wi-Fi listener places, and what the listeners hear of each declared radio.
        self._listener_wifi: set[UUID] = set()
        self._heard_radios: dict[str, dict[str, Any]] = {}
        # What each client said it can do when it asked to join, as a listener heard it.
        self._wifi_capabilities: dict[UUID, dict[str, Any]] = {}
        # The listeners' entities, and the BSSID slots kept equal to the declared radios.
        self.listener_cache = ListenerCache(self._direct_listeners)
        self.listener_slots = ListenerSlots(hass)
        self.listener_clearing = ListenerClearing(
            hass, self._clear_listeners, self.listener_slots.cancel, lambda: ListenerIndex.read(er.async_get(hass), self._direct_listeners()))
        # The radio an administrator chose for a listener to follow: listener → one BSSID of it.
        self.listener_radios: dict[str, str] = {}
        # The analyses of the Wi-Fi channels the listeners make when they are asked.
        self.channel_watch = ChannelWatch(hass, entry_id, lambda: self.listener_cache.get(er.async_get(hass)))
        self.channel_watch.enabled = lambda: LISTENER_SOURCE not in self.source_states.disabled
        self.channel_watch.paused = lambda: self.paused_since is not None
        # The agents: what each one found, what it is asked, and the rows the panel shows.
        self.agents: list[dict[str, Any]] = []
        # The router whose network each equipment was on at the last refresh.
        self.network_routers: Mapping[UUID, str] = {}
        self.agent_watch = AgentWatch(hass, entry_id, self._agents_said, lambda: self.topology, self._agent_found, self._own_networks,
                                      self.listener_clearing.told, lambda: self.network_routers)
        self._wifi_links: dict[UUID, dict[str, Any]] = {}
        self._port_facts: tuple[Any, dict[UUID, dict[str, Any]], dict[UUID, list[str]]] = (None, {}, {})
        self._ports: dict[UUID, dict[str, Any]] = {}
        # The routers whose network Home Assistant is not attached to, with what they were read for.
        self._unseen: tuple[Any, frozenset[UUID]] = (None, frozenset())
        self._detected_links: dict[UUID, tuple[str, str, float | None, float | None]] = {}
        self._path_rates: dict[UUID, dict[str, Any]] = {}
        # BSSIDs the clients report that complete a declared radio without ambiguity: the
        # address reading writes them into the records.
        self.radio_fills: list[dict[str, Any]] = []
        # The access points the routers name and no record answers to: those the address reading
        # writes for certain, those an administrator does not know, what each client's router
        # names, the last answers while they can be undone, and the counts last traced.
        self.ap_fills: list[dict[str, Any]] = []
        self.access_points_left: frozenset[tuple[str, str]] = frozenset()
        self._unknown_aps: dict[UUID, str] = {}
        self.ap_answers: dict[str, dict[str, Any]] = {}
        # What the last answers about the Wi-Fi networks wrote, for the same.
        self.network_answers: dict[str, dict[str, Any]] = {}
        # What the last associations wrote, and their ends, so that each can be undone (``association_commands``).
        self.inventory_answers: dict[str, dict[str, Any]] = {}
        # What the last changes of a maintenance wrote, each with what it replaced (``undo_maintenance``).
        self.maintenance_answers: dict[str, MaintenanceChange] = {}
        self._ap_questions_told: Counter[str] = Counter()
        self.node_entities = NodeEntities(self, entry_id)
        self.source_repairs = SourceRepairs(hass, entry_id)
        # Set by the integration setup: follows the addresses and the hardware identity.
        self.address_monitor: Any = None
        # The automatic passes of the discovery mechanisms, counted per day for the Journal.
        self.run_log = RunLog(hass, entry_id)
        # The settings as they stood after the last options update: the next one is told against them.
        self.settings_seen: dict[str, Any] = {}
        # Manufacturer, model and type an administrator typed, per inventory key: they win over reported ones.
        self.identity_profiles: Mapping[str, Mapping[str, str]] = {}
        # What the address sweep covered last, shown in Configuration.
        self.address_sweep: dict[str, Any] = {"state": "off", "addresses": 0}
        self.reverse_dns: dict[str, Any] = {"state": "off"}
        # The interrogation cycle of the probes and reverse DNS (see ``probe_schedule``), as the address monitor publishes it.
        self.probe_cycle: dict[str, Any] | None = None
        # What each identification probe (mDNS, NetBIOS, SNMP) does and the counts of its last questions.
        self.identity_probes: dict[str, dict[str, Any]] = {probe: {"state": "off"} for probe in PROBES}
        self._plan_cache: tuple[Any, list[dict[str, Any]], Any] = (None, [], None)
        # How each record gets its address, and the integration that read it, where its router's reservations are read.
        self.assigned: dict[str, tuple[str, str]] = {}
        self._radio_trees: tuple[Any, dict[str | None, list[Node]]] = (None, {})
        # What the declared radios answer for the values the clients share, kept for one topology.
        self._deductions: tuple[Any, dict[tuple[Any, ...], Any]] = (None, {})
        self._path_cache: tuple[Any, Any, dict[UUID, dict[str, Any]]] = (None, None, {})
        # Sources that list equipment without its address, and ignored records no longer seen.
        self.address_findings: dict[str, list[dict[str, Any]]] = {"address_gaps": [], "stale_ignored": [],
                                                                  "backbone_changes": []}
        # Alert on a backbone address change: the switch and its recipient, and the words of the notification.
        self.address_alert: dict[str, Any] = {"enabled": False, "target": None}
        self.alert_settings: dict[str, Any] = {}
        self.alerts_unreached: list[dict[str, Any]] = []
        # Since when Home Assistant can no longer write to its disk, as the last check found it.
        self.storage_failed_at: float | None = None
        # What the watch over the sources read last (None before it ran), the failures the Journal
        # was told of (source → since when), and the connections that fail for good (→ their source).
        self.source_watch: SourceWatch | None = None
        self.sources: list[dict[str, Any]] | None = None
        self.source_failures: dict[str, float] = {}
        self.failing_connections: dict[str, str] = {}
        # The versions of the listeners, the differences told, and those an administrator set aside.
        self.listener_versions: list[ListenerVersion] = []
        self.version_notices = VersionNotices()
        self.version_text = dict(VERSION_WORDS)
        self.versions_seen: dict[str, str] = {}
        self.address_alert_text = {"changed": "IP address changed", "dependents": "Equipment that depends on it: {count}",
                                   "reserve": "The address is in the DHCP range: reserve one on the router so that it stops changing"}

    # The publication state lives in the publisher; these names are how the rest of the
    # integration and its subscribers have always read it.
    @property
    def snapshot(self) -> dict[str, Any]:
        return self.publisher.snapshot

    @snapshot.setter
    def snapshot(self, value: dict[str, Any]) -> None:
        self.publisher.snapshot = value

    @property
    def revision(self) -> int:
        return self.publisher.revision

    @revision.setter
    def revision(self, value: int) -> None:
        self.publisher.revision = value

    @property
    def last_delta(self) -> dict[str, Any] | None:
        return self.publisher.last_delta

    @last_delta.setter
    def last_delta(self, value: dict[str, Any] | None) -> None:
        self.publisher.last_delta = value

    @property
    def listeners(self) -> set[Callable[..., None]]:
        return self.publisher.listeners

    @listeners.setter
    def listeners(self, value: set[Callable[..., None]]) -> None:
        self.publisher.listeners = value

    def _restore_alerts(self, saved: Mapping[str, Any]) -> None:
        """Take back what was left to tell; what cannot be read is set aside alone, the others are told."""
        node_ids = {str(key) for key in self.topology.nodes}
        rejected = 0
        outages, notices, reaches, former = (saved.get(key) for key in ("outages", "notices", "recipients", "pending"))
        for raw in outages if isinstance(outages, list) else ():
            if (outage := decode_outage(raw, node_ids)) is not None:
                self.outages.append(outage)
            else:
                rejected += 1
        for token, raw in notices.items() if isinstance(notices, dict) else ():
            if isinstance(token, str) and (notice := decode_notice(raw)) is not None:
                self.pending_notices[token] = notice
            else:
                rejected += 1
        for target, raw in reaches.items() if isinstance(reaches, dict) else ():
            if isinstance(target, str) and (reach := decode_reach(raw)) is not None:
                self.reaches[target] = reach
        # What a version before 2026.12.3.13 had queued.
        for token, raw in former.items() if isinstance(former, dict) else ():
            if not isinstance(token, str) or (intent := decode_former_alert(raw, node_ids)) is None:
                rejected += 1
            elif intent.get("kind") == "group":
                self.pending_notices[token] = former_notice(intent)
            else:
                self.outages.append(from_former(token, intent))
        self.version_notices.restore(saved.get("versions"))
        since = saved.get("internet_since")
        self.internet_since = float(since) if is_time(since) else None
        rejected += sum(value is not None and not isinstance(value, kind) for value, kind in
                        ((outages, list), (notices, dict), (reaches, dict), (former, dict)))
        if rejected:
            _LOGGER.warning("Set aside unreadable queued alerts: count=%d", rejected)

    async def load_texts(self) -> None:
        """Read the texts the alerts and the notices are written with, in the language of Home Assistant.

        Called at the start and again when that language changes: an alert is written when it
        leaves, so the next one is in the new language without a reload.
        """
        labels = await async_get_translations(self.hass, self.hass.config.language, "options", [DOMAIN])
        events = await async_get_translations(self.hass, self.hass.config.language, "entity", [DOMAIN])
        messages = await async_get_translations(self.hass, self.hass.config.language, "exceptions", [DOMAIN])
        self.alert_writer = Writer({key: text for key in WORDS if (text := messages.get(f"component.{DOMAIN}.exceptions.alert_{key}.message"))})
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
        self.version_text = {key: messages.get(f"component.{DOMAIN}.exceptions.listener_version_{key}.message", text)
                             for key, text in VERSION_WORDS.items()}

    async def restore(self) -> None:
        """Restore the incident journal and maintenance windows saved before the last restart."""
        await self.load_texts()
        await self.deliveries.open()
        self.digests.restore(await self.digests.store.async_load())
        await self.channel_watch.load()
        saved = await self.absence_store.async_load()
        if isinstance(saved, dict):
            self._restore_alerts(saved)
        if self.paused_since is None:
            self.absences = restore_episodes(saved or {}, self.topology, self._alert_nodes())
        if saved:
            _LOGGER.debug("Restored equipment absence timers: count=%d", len(self.absences))
        await self.inventory_monitor.restore()
        await self.run_log.restore()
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
        """Watch every configured source entity and refresh at least every five seconds.

        During a pause nothing is watched: what is read now holds until it ends, or until
        something else is to be read (another tree, other sensors of the Internet access, a
        source turned off or on, one that has given nothing since Home Assistant started) or
        is to be read otherwise (another threshold).
        """
        self._held = None
        entities = {
            entity_id
            for node in self.topology.nodes.values()
            for entity_id in (node.state_entity, node.inventory_tracker, node.power_switch, node.power_sensor, node.traffic_sensor, node.router_tracker, node.ssid_entity, node.bssid_entity, *node.service_entities)
            if entity_id
        }
        entities.update(wan_entities(self.wan_settings))
        if self.paused_since is not None:
            self.refresh()
            # The periodic refresh reads these too while supervision runs.
            entities.update(tracker for node in self.topology.nodes.values() for tracker in self.attached_trackers(node))
            entities.update(listener.status for listener in self.listener_cache.get(er.async_get(self.hass)).listeners.values() if listener.status)
            self.late_sources.wait(entities, self.source_states.started_at)
            self.sync_listener_clearing()
            return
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
        _LOGGER.debug("Started supervision: watched_entities=%d, poll=5s", len(entities))
        self.refresh()

    @callback
    def read_again(self) -> None:
        """During a pause, read the sources again: what a start reads before the other integrations are back says nothing.

        Called once Home Assistant has started, then when a source that had given nothing since
        speaks at last (see ``LateSources``).
        """
        if self.paused_since is not None:
            self._held = None
            self.refresh()

    async def seed_last_answers(self) -> None:
        """Date the last answer, or the last sighting, of equipment already silent before the integration kept one.

        It runs once Home Assistant has started, while silent equipment is still within its
        failure grace and reads as unknown: every equipment without a known last answer is
        read, whatever its current state. Recorder dates only a silence (the last answering
        state followed by another one), so an equipment still answering gets nothing. An
        equipment known through its trackers alone, and away now, is dated by the last of the
        trackers of the network that saw it.
        """
        entities: dict[UUID, tuple[str, ...]] = {
            node_id: (node.state_entity,)
            for node_id, node in self.topology.nodes.items()
            if node.state_entity and node_id not in self.last_answer
            # An Uptime Kuma status sensor is a service probe unless declared as host reachability.
            and not (node.state_entity.startswith("sensor.") and node.kuma_mode != "reachability")
        }
        for key, evidence in self.node_evidence.items():
            read = evidence["source_diagnostics"]
            if "presence" in read and UUID(key) not in self.last_seen and (trackers := tuple(
                    item["entity_id"] for item in read.get("trackers", ()) if item["kind"] != "gps" and item["quality"] != "disabled" and "entity_id" in item)):
                entities[UUID(key)] = trackers
        try:
            answers = await recorded_last_answers(self.hass, entities)
        except (HomeAssistantError, SQLAlchemyError) as err:
            _LOGGER.debug("Recorded last answers unavailable: error=%s", type(err).__name__)
            return
        seeded = 0
        for node_id, at in answers.items():
            if (node := self.topology.nodes.get(node_id)) is None:
                continue
            held = self.last_answer if node.state_entity else self.last_seen
            if node_id not in held:
                held[node_id] = at
                seeded += 1
        if seeded:
            _LOGGER.debug("Dated last answers from Recorder: equipment=%d", seeded)
            self.save_kept(300)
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
            _LOGGER.debug("Closed network subscriptions on unload: count=%d", len(closers))

    @callback
    def stop(self) -> None:
        """Stop watching source entities and cancel any pending refresh."""
        self.cancel_pending_refresh()
        for remove in self.unsubscribe:
            remove()
        self.unsubscribe.clear()
        self.listener_clearing.disarm()
        self.listener_slots.cancel()
        self.late_sources.stop()
        self._forget_maintenance_end()
        _LOGGER.debug("Stopped supervision subscriptions")

    @callback
    def refresh(self, _event: Any = None) -> None:
        """Recalculate supervision; an unexpected reading must not stop later refreshes.

        During a pause the sources are read once (see ``start``); every other refresh then shows
        what was decided meanwhile on that reading (``_decide_again``).
        """
        self.cancel_pending_refresh()
        try:
            self._refresh()
        except Exception as err:  # noqa: BLE001 - any failure is reported, then retried by the next refresh
            # Only the exception class and code position are reported: messages can quote entity data.
            failure = failure_of(err)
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
        finally:
            if self.paused_since is not None:
                # After the pass, which lets go of what ended or left the tree, and even when it failed.
                self._await_maintenance_end()
        if self.refresh_failure is not None:
            self.refresh_failure = None
            ir.async_delete_issue(self.hass, DOMAIN, self.refresh_issue_id)
            _LOGGER.info("Supervision refresh recovered")

    def _await_maintenance_end(self) -> None:
        """During a pause, end a maintenance at its hour: no periodic refresh does it then."""
        self._forget_maintenance_end()
        now = dt_util.utcnow().timestamp()
        if ends := [end for end in (self.global_maintenance_until, *self.maintenance.values()) if end is not None and end > now]:
            self._maintenance_end = async_track_point_in_utc_time(self.hass, self.refresh, dt_util.utc_from_timestamp(min(ends)))

    def _forget_maintenance_end(self) -> None:
        if self._maintenance_end is not None:
            self._maintenance_end()
            self._maintenance_end = None

    @callback
    def sync_listener_clearing(self) -> None:
        """Keep the listeners empty through a pause while their source is off, and only then.

        Turning the listeners' source off leaves them nothing to listen to. While supervision
        runs, each refresh empties their slots and their radio to follow and tries a failed
        write again; during a pause no refresh writes to them, so the watch does it in their place,
        from the moment both hold (the source turned off during a pause, a pause begun with
        the source off, a start in that state) until one of them ends.
        """
        if self.paused_since is not None and LISTENER_SOURCE in self.source_states.disabled:
            self.listener_clearing.arm()
        else:
            self.listener_clearing.disarm()

    def _direct_listeners(self) -> Collection[DirectListener]:
        """The Wi-Fi listeners reached through the direct connection of their agent."""
        return self.agent_watch.direct_listeners()

    def _clear_listeners(self, index: ListenerIndex, again_after: float) -> None:
        """Empty the slots and the radio to follow of the listeners of ``index``."""
        self.effects.run("listener_slots", self.listener_slots.reconcile, index, self.topology, False,
                         dt_util.utcnow().timestamp(), self.listener_radios, again_after)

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
        """One supervision pass, in three steps that each own their part.

        1. Evaluation (``_evaluate``): read every source, decide the health of every equipment
           and reconcile the incidents. A failure here keeps the last snapshot and is reported
           in Repairs by ``refresh``.
        2. Construction (``_build_snapshot``): arrange what was decided into the snapshot, with
           no effect outside the runtime (``snapshot_builder``).
        3. Delivery: tell the world, each effect on its own (``refresh_effects``), then publish
           a snapshot that changed to its subscribers (``snapshot_publisher``). One effect that
           fails never withholds the snapshot nor the other effects.

        During a pause, once the sources were read, the first step only decides the health again
        on that reading and nobody is told of anything: the new snapshot is the one effect.
        """
        now = dt_util.utcnow().timestamp()
        trace = _LOGGER.isEnabledFor(logging.DEBUG)
        entities = er.async_get(self.hass)
        if (held := self._held) is not None:
            readings = self._decide_again(held, now)
        else:
            readings, changes, old_ids = self._evaluate(now, entities, trace)
            self.effects.run("incident_events", self._announce_incidents, changes, old_ids)
            # The listeners receive the declared BSSIDs, or nothing while their source is off.
            self.effects.run("listener_slots", self.listener_slots.reconcile, self.listener_cache.get(entities),
                             self.topology, LISTENER_SOURCE not in self.source_states.disabled, now, self.listener_radios)
            self.effects.run("channel_analysis", self.channel_watch.follow, now)
        payload, previous_evidence = self._build_snapshot(readings, entities, now)
        if held is None:
            self.effects.run("listener_versions", self.tell_listener_versions, now)
        if payload == self.snapshot:
            return
        if trace:
            self._trace_wifi_review(readings.wifi, previous_evidence)
        if self.paused_since is None:
            # Against the snapshot still published: a transition is told from what subscribers saw.
            self.effects.run("journal_transitions", self._record_transitions, payload, now)
        self._publish(payload, trace)

    def _evaluate(self, now: float, entities: Any, trace: bool) -> tuple[RefreshReadings, tuple[Any, ...], set[UUID]]:
        """Read the sources, decide health and reconcile incidents: the runtime's state after this pass.

        Returns the readings the snapshot is built from, the incidents that changed and the
        identifiers of those open before, for their events.
        """
        self.expire_maintenance(now)
        if self.paused_since is None:
            self.source_repairs.refresh(self.topology, self.wan_settings, now, self.source_states.withdrawn)
        # Candidate access points depend on the topology alone: computed once per router and
        # network name per refresh, shared by the deductions and the published records.
        self._candidate_memo = {}
        readings = self._read_sources(entities, now, trace)
        self.network_routers = readings.network_routers
        self._trace_sources(readings)
        self._track_attachments(readings, now)
        self._track_radios(readings, now)
        self._track_uplinks(readings, entities, now)
        self.node_power = published_power(self.node_power, readings.node_power)
        self.link_quality = published_links(self.link_quality, readings.link_quality, now, self.thresholds)
        checkins = {key: values["connectivity"]["last_checkin"] for key, values in readings.node_sources.items()
                    if (values["connectivity"].get("last_checkin") or 0) > self.resumed_at}
        # Kept for the announcement of what a setting would do (``preview_setting``): read, never changed.
        self._evidence = (readings.observations, readings.powered_off, checkins)
        decided = DecidedPass(readings, now, self.health, frozenset(self.reassess), checkins, self.supervision[FAILURE_GRACE])
        self.health = self._decide_health(decided)
        if self.paused_since is not None:
            self._held = replace(decided, waiting=frozenset(
                key for key, state in self.health.items() if state.pending_since is not None and not under_maintenance(state)))
        self._apply_settings()
        old_ids = {item.incident_id for item in self.incidents.values()}
        changes: tuple[Any, ...] = ()
        if self.paused_since is None:
            if self.alerts_ready:
                # The absence episodes advance and their alerts are queued together: protected as
                # one effect, an episode a failure interrupted goes on at the next refresh.
                self.effects.run("absence_alerts", self._advance_absences, now, readings.observations,
                                 readings.network_routers)
            self.incidents, changes = reconcile(self.topology, self.health, self.incidents, now, self.setting_changes)
            self.journal.update(self.incidents, changes, now)
        self._summarize()
        # What the equipment rows read besides the health: kept for them and for get_node.
        self._deduced_wifi, self._wifi_links = readings.deduced_wifi, readings.wifi_links
        self._listener_wifi, self._heard_radios = readings.listener_wifi, readings.heard_radios
        self._wifi_capabilities = readings.wifi_capabilities
        self._ports, self._path_rates = readings.ports, readings.path_rates
        self._detected_links = readings.detected_links
        self._kept_wifi = readings.kept_wifi
        self.radio_fills = readings.radio_fills
        self.ap_fills, self._unknown_aps = readings.ap_fills, readings.unknown_aps
        return readings, changes, old_ids

    def _decide_health(self, decided: DecidedPass) -> dict[UUID, Health]:
        """The health of every equipment by what a pass read, under the maintenance held now."""
        return evaluate(
            self.topology, decided.readings.observations, now=decided.now, previous=decided.before, checkins=decided.checkins,
            maintenance=self.maintenance.keys(), powered_off=decided.readings.powered_off,
            global_maintenance=self.global_maintenance, grace_period=decided.grace, settled=decided.settled,
        )

    def _decide_again(self, held: DecidedPass, now: float) -> RefreshReadings:
        """During a pause, decide the health again on what was read when it began.

        A maintenance started, ended or past its end, a switch-off declared or withdrawn: what
        they concern takes the state it would have had then, and every other equipment keeps
        the one it holds. No source is read, no incident opens or ends.
        """
        self.expire_maintenance(now)
        held.readings.powered_off = held.readings.cut_off | self.switched_off.keys()
        # A failure that only shows since a maintenance ended waits for its grace from the resume; one
        # a maintenance still covers goes on as it was, and so does what is read of it.
        self.health = {key: replace(state, pending_since=None, failure_key=())
                       if state.pending_since is not None and key not in held.waiting and not under_maintenance(state) else state
                       for key, state in self._decide_health(held).items()}
        self._summarize()
        return held.readings

    def _summarize(self) -> None:
        """The state of the network and of each branch, from the health just decided."""
        previous_lan = self.lan_summary.status if self.lan_summary else None
        self.lan_summary, self.branches = summarize(
            self.topology, self.health, self.incidents, global_maintenance=self.global_maintenance,
        )
        if previous_lan != self.lan_summary.status:
            _LOGGER.info("LAN summary changed: previous=%s, current=%s, known=%d, supervised=%d",
                         previous_lan, self.lan_summary.status, self.lan_summary.counts["known"],
                         self.lan_summary.counts["supervised"])

    def _apply_settings(self) -> None:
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
            # Its alert ends with it: nobody is told of a return.
            self.absences.pop(node_id, None)
            self.offline_since.pop(str(node_id), None)
            _LOGGER.info("Equipment state follows a setting: fields=%s, before=%s, after=%s",
                         ",".join(fields), before, state.own.value)
            self.effects.run("setting_lines", self._tell_setting, node, fields, before, state.own.value)
        self.reassess = {}
        # An incident such a setting ended during a pause ends with the pause: not as a return of the equipment.
        self.setting_changes = frozenset(changed) | self._changed_in_pause
        self._changed_in_pause = self.setting_changes if self.paused_since is not None else frozenset()

    def _tell_setting(self, node: Node, fields: tuple[str, ...], before: str, after: str) -> None:
        """The Journal line of a state a setting gave."""
        record_change(self.hass, self.entry_id, "setting_applied", key=str(node.node_id), name=node.name, sources=[],
                      node=str(node.node_id), device=node.device_id, before=before, after=after,
                      facts={"setting": list(fields)})

    def wifi_security(self) -> list[dict[str, Any]]:
        """What the protection of the declared networks leaves to review, as the listeners last heard them."""
        return security_findings(self._radio_nodes(), self._heard_radios, self.security_seen)

    def _build_snapshot(self, readings: RefreshReadings, entities: Any,
                        now: float) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
        """Arrange what this refresh decided into the snapshot, and keep the evidence get_node serves.

        Returns the snapshot and the evidence of the refresh before, which only the trace of
        the Wi-Fi review compares with: nothing keeps it longer than this refresh.
        """
        if self.paused_since is not None or not self.alerts_ready:
            # No supervision tick reads which equipment alerts: the rows say it all the same.
            self._alert_nodes(readings.network_routers)
        wifi, node_sources = readings.wifi, readings.node_sources
        self._wired_without_candidate = 0
        # What did not change since the refresh before keeps the objects already held, row by
        # row: a refresh then leaves behind what changed, not a new set of containers per
        # equipment (``keep_unchanged``). A published row is never completed again: each row is
        # built, completed, then compared, and the published one is kept as it is.
        inventory_values = keep_unchanged(readings.inventory_values, self.inventory_values)
        published = {row["node_id"]: row for row in self.snapshot.get("nodes", ())}
        rows = []
        # Before the rows: each says how its address is assigned, as the reservations read on its router tell.
        plans = self._address_plans(readings.network_routers)
        for node in self.topology.nodes.values():
            row = self._node_payload(node, entities, now, wifi, readings.wifi_bands, readings.observed_wifi,
                                     readings.network_routers, readings.estimated_wifi, readings.node_traffic, readings.last_wifi, readings.services)
            annotate_row(row, inventory_values, node_sources)
            if "silent" in row and self.failing_connections and (at_fault := self._source_at_fault(node, row["silent"], node_sources, entities)):
                row["silent"]["source"] = at_fault
            rows.append(held if (held := published.get(row["node_id"])) == row else row)
        agents = self.agent_watch.rows()
        self.listener_versions = with_agents(listener_versions(
            self.hass, self.listener_cache.get(entities), dr.async_get(self.hass), VERSION, self.versions_seen,
        ) if LISTENER_SOURCE not in self.source_states.disabled else [], agents, VERSION, self.versions_seen)
        payload = build_snapshot(SnapshotInputs(
            schema_version=SCHEMA_VERSION, configuration_revision=self.configuration_revision,
            lan=self.lan_summary.payload() if self.lan_summary else {}, wan=self.wan,
            animations=self.animations, appearance=self.appearance, last_export=self.last_export,
            discovery_settings=self.discovery_settings, address_alert=self.address_alert,
            alert_settings=self.read_alert_settings(), alerts_unreached=self.alerts_unreached, storage_failed_at=self.storage_failed_at,
            network_controls=self.network_controls, address_sweep=self.address_sweep,
            reverse_dns=self.reverse_dns, identity_probes=self.identity_probes, probe_cycle=self.probe_cycle,
            address_plans=plans, address_findings=self.address_findings,
            access_point_detail_missing=self.network_sources.missing_ap_detail(
                self.topology, self.source_states, entities, self._entry_options),
            access_point_doubts=self.access_point_doubts,
            unknown_access_points=questions_left(readings.ap_questions, self.access_points_left),
            listener_attention=listeners_to_check(
                self.hass, self.listener_cache.get(entities), dr.async_get(self.hass),
                LISTENER_SOURCE not in self.source_states.disabled, self.topology, self.listener_radios, now, self.agent_watch.quiet_listeners()),
            agents=agents,
            listener_versions=to_update(self.listener_versions), channel_analysis=self.channel_watch.published(now), wifi_modes=self.wifi_modes, sources=self.sources,
            wifi_networks=self.topology.wifi_networks, radio_proposals=readings.radio_proposals, refused_proposals=self.refused_proposals,
            wifi_security=self.wifi_security(),
            lost_sources=lost_source_rows(self.lost_sources, self.topology),
            supervision=self.supervision, thresholds=self.thresholds, paused_since=self.paused_since,
            global_maintenance=self.global_maintenance, global_maintenance_until=self.global_maintenance_until,
            observer_id=self.observer_id, incidents=self.incidents.values(),
        ), rows)
        self._trace_placement(readings)
        self.inventory_values = inventory_values
        previous_evidence, self.node_evidence = self.node_evidence, node_evidence(
            self.topology.nodes, wifi, node_sources, readings.link_quality, self.node_evidence)
        return payload, previous_evidence

    def _source_at_fault(self, node: Node, silent: Mapping[str, Any], node_sources: Mapping[UUID, Any], entities: Any) -> str | None:
        """The failing source that leaves an equipment without news, when one does.

        Its own presence source, or one of its trackers when it is known through them alone: the
        entity belongs to a connection that no longer answers, or to a Wi-Fi listener that no
        longer listens. An equipment whose trackers say it left, or that names no source, is
        without news for another reason.
        """
        if silent["cause"] not in ("stale", "unavailable", "broker"):
            return None
        read = [node.state_entity] if node.state_entity else [item["entity_id"] for item in node_sources[node.node_id].get("trackers", ())
                                                              if item["quality"] != "disabled" and "entity_id" in item]
        for entity_id in read:
            entry, taken = entities.async_get(entity_id), self.source_states.withdrawn.trackers.get(entity_id)
            connection = entry.config_entry_id if entry is not None else taken.entry_id if taken else None
            listener = listener_object(entry) if entry is not None else None
            if at_fault := self.failing_connections.get(connection or "") or (listener and self.failing_connections.get(listener[0])):
                return at_fault
        return None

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
    def publish_fields(self, **fields: Any) -> None:
        """Keep new values of top-level snapshot fields and publish them at once when they changed.

        Used for what other parts of the integration publish between two refreshes: what the
        address sweep covers, the interrogation cycle, what the probes did, the address findings.
        """
        if unknown := fields.keys() - PUBLISHED_FIELDS:
            # A programming error, not a runtime condition: a field the snapshot does not carry.
            raise ValueError(f"not a published field: {sorted(unknown)}")
        for name, value in fields.items():
            setattr(self, name, value)
        if (payload := self.publisher.changed_fields(fields)) is not None:
            self._publish(payload, False)

    def _agents_said(self, rows: list[dict[str, Any]]) -> None:
        """The agents changed: the panel shows them, and one that was never there is waited for during a pause."""
        self.publish_fields(agents=rows)
        self.late_sources.agents_there([row["id"] for row in rows if row["online"]])

    @callback
    def _agent_found(self) -> None:
        """An agent found a device it did not know: the scheduled discovery looks at once, when it is on."""
        if (monitor := getattr(self, "inventory_monitor", None)) is not None:
            monitor.look_soon()

    def _own_networks(self) -> tuple[Sequence[IPv4Network], Mapping[str, str]]:
        """The networks Home Assistant is on, and the MAC address it last read at each address there."""
        monitor = self.address_monitor
        return (monitor.networks, monitor.neighbours) if monitor is not None else ((), {})

    def listed_reservations(self, records: Sequence[Mapping[str, Any]], routers: Mapping[str, str] | None = None) -> dict[str, Reservations]:
        """The list of its router that says how each record gets its address, for the routers whose integration gives one.

        ``routers`` is the router whose network each record is on, as this refresh read it, else as the last one did.
        """
        monitor = self.address_monitor
        if monitor is None or not monitor.reservations:
            return {}
        elsewhere = self.agent_watch.routers_elsewhere()
        if routers is None:
            routers = {row["node_id"]: row["network_router_id"] for row in self.snapshot.get("nodes", ()) if row.get("network_router_id")}
        return listed_for(records, monitor.networks, monitor.reservations, elsewhere, routers if elsewhere else {})

    def _address_plans(self, network_routers: Mapping[Any, str]) -> list[dict[str, Any]] | None:
        """The address plan of each network, computed again when the records or the address readings changed.

        None until the first address reading: nothing is known of the networks before it. What the
        reservations read on a router say of each record is kept with it (``assigned``), for its row.
        """
        monitor = self.address_monitor
        if monitor is None or not monitor.readings:
            return None
        records = monitor.entry.data.get("nodes", [])
        # The network each record is on tells two networks of the same addresses apart, once an agent stands on another one.
        elsewhere = self.agent_watch.routers_elsewhere()
        routers = {str(node_id): router for node_id, router in network_routers.items() if router} if elsewhere else {}
        key = (id(records), monitor.readings, monitor.networks, tuple(sorted(elsewhere.items())), tuple(sorted(routers.items())))
        if self._plan_cache[0] != key:
            changes = {node: state["fixed_change"] for node, state in monitor.nodes.items()
                       if isinstance(state.get("fixed_change"), dict)}
            plans = address_plans(records, monitor.networks, monitor.unknown, changes,
                                  {record["node_id"]: tracking(record) for record in records}, elsewhere, routers,
                                  monitor.reservations, monitor.to_sort)
            listed = self.listed_reservations(records, routers)
            self.assigned = {record["node_id"]: (assignment(record, kept), kept.source) for record in records
                             if (kept := listed.get(record["node_id"])) is not None}
            # The records are kept with the key: a list of the same identity is the same list.
            self._plan_cache = (key, plans, records)
            _LOGGER.debug("Address plans computed: networks=%d, occupied=%d, reservations_read=%d", len(plans),
                          sum(plan["counts"]["occupied"] for plan in plans), sum(len(kept.kept) for kept in monitor.reservations.values()))
        return self._plan_cache[1]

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
        self.queue_notification(f"ha_network_center_address_{self.entry_id}_{key}",
                                f"{name} · {self.address_alert_text['changed']}", message, "address", "address")
        _LOGGER.info("Queued a backbone address alert: external=%s", self.recipients("address") != (LOCAL,))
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
        """Publish a changed snapshot with its delta under the next revision, then tell its subscribers."""
        self.publisher.store(payload)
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
                _LOGGER.debug("Published network revision %d: changed=%s, nodes_changed=%d, statuses=%s, reasons=%s, "
                              "branches=%s, active_incidents=%d, listeners=%d",
                              self.revision, changed, nodes, *summary, len(self.listeners))
            else:
                _LOGGER.debug("Published network revision %d: changed=%s, nodes_changed=%d",
                              self.revision, changed, nodes)
        self.publisher.notify()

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
        _LOGGER.info("Network tree changed: previous_nodes=%d, nodes=%d, observer_changed=%s",
                     len(self.topology.nodes), len(topology.nodes), observer_id != self.observer_id)
        _LOGGER.debug("Configured application monitors: count=%d",
                      sum(len(node.service_entities) for node in topology.nodes.values()))
        self.stop()
        for key, node in topology.nodes.items():
            previous = self.topology.nodes.get(key)
            earlier = self.health.get(key)
            if previous is None or earlier is None:
                continue
            if fields := presence_changes(previous, node):
                # The new reading is judged on its own evidence, not on a failure window of the old one.
                self.health[key] = replace(earlier, pending_since=None, failure_key=())
                self.reassess[key] = (fields, self.reassess.get(key, (None, earlier.own.value))[1])
        self.ssid_history = {key: value for key, value in self.ssid_history.items() if key in topology.nodes}
        self.topology = topology
        self.network_sources = NetworkSources(topology)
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
