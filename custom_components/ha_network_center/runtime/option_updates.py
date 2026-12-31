"""How the runtime takes the options of its configuration entry: display, supervision, thresholds and WAN sources.

Mixed into the runtime class. A changed option applies at once and never invents an event.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from homeassistant.core import callback
from homeassistant.util import dt as dt_util

from ..alerts.alert_outages import Outage
from ..alerts.alert_settings import AlertSettings
from ..const import (
    APPEARANCE,
    APPEARANCES,
    BACKBONE_IP_ALERT,
    BACKBONE_IP_ALERT_TARGET,
    CHANNEL_ANALYSIS_HOURLY,
    CONNECTIVITY_DEFAULT_AGE,
    DISCOVERY_NOTIFY_TARGETS,
    FAILURE_GRACE,
    INCIDENT_LIMIT,
    INCIDENT_RETENTION,
    NETWORK_CONTROLS,
    REFUSED_PROPOSALS,
    STALE_FAULT_DAYS,
    STATUS_ANIMATIONS,
    SUPERVISION_CHANGED_AT,
    SUPERVISION_DEFAULTS,
    SUPERVISION_ENABLED,
    SUPERVISION_RANGES,
    VIRTUAL_NEIGHBORS,
    WIFI_SECURITY_SEEN,
)
from ..model.access_point_names import left_access_points
from ..model.thresholds import DEFAULTS as THRESHOLD_DEFAULTS
from ..model.thresholds import THRESHOLDS
from ..model.thresholds import resolve as resolve_thresholds
from ..model.wifi_modes import WIFI_MODES, modes_in_force
from ..sources.listener_versions import LISTENER_VERSIONS_SEEN, seen_versions
from ..sources.listeners import LISTENER_RADIOS, chosen_radios
from ..sources.network_sources import NetworkSources
from ..sources.provider_settings import DISABLED_SOURCES
from ..sources.wan import WAN_FIELDS, WAN_LINE, wan_settings
from .radio_changes import seen_tokens
from ..model.spans import span

if TYPE_CHECKING:
    from uuid import UUID

    from ..alerts.absence_alerts import Absence
    from ..inventory.source_repairs import SourceRepairs
    from ..model.topology import Topology
    from ..sources.provider_settings import SourceStates
    from ..storage.incident_journal import IncidentJournal
    from .attachment_changes import AttachmentTracker
    from ..model.refresh_readings import DecidedPass
    from .channel_watch import ChannelWatch

_LOGGER = logging.getLogger(__name__)



class OptionUpdates:
    """The options the runtime follows. Mixed into the runtime class."""

    absence_store: Any
    absences: dict[UUID, Absence]
    alerts: AlertSettings
    outages: list[Outage]
    animations: bool
    appearance: str
    attachments: AttachmentTracker
    channel_watch: ChannelWatch
    security_seen: frozenset[str]
    versions_seen: dict[str, str]
    journal: IncidentJournal
    journal_days: dict[tuple[str, str | None], dict[str, Any]]
    journal_recent: dict[tuple[str, str | None], tuple[float, dict[str, Any]]]
    listener_radios: dict[str, str]
    lost_sources: dict[str, tuple[str, ...]]
    network_sources: NetworkSources
    offline_since: dict[str, float]
    paused_since: float | None
    quality_cache: dict[tuple[int, float | None, tuple[tuple[str, str], ...]], tuple[float, dict[str, Any]]]
    assembled_generation: int
    resumed_at: float
    snapshot: dict[str, Any]
    source_repairs: SourceRepairs
    source_states: SourceStates
    ssid_history: dict[Any, Any]
    supervision: dict[str, int]
    thresholds: dict[str, float]
    topology: Topology
    wan_settings: dict[str, Any]
    _held: DecidedPass | None

    if TYPE_CHECKING:
        # Defined by the runtime class this is mixed into, and by its other parts.
        def publish_fields(self, **fields: Any) -> None: ...
        def absence_payload(self) -> dict[str, Any]: ...
        def read_alert_settings(self) -> dict[str, Any]: ...
        def drop_open_outages(self) -> None: ...
        def sync_listener_clearing(self) -> None: ...
        def refresh(self, _event: Any = None) -> None: ...
        def request_refresh(self, _event: Any) -> None: ...
        def start(self) -> None: ...
        def stop(self) -> None: ...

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
        # A read still running was started with the former settings: it may still answer the
        # request that started it, but no later request joins it and its result is not kept.
        self.assembled_generation += 1

    def _apply_disabled_sources(self, options: Mapping[str, Any], refresh: bool) -> None:
        """Follow the network source switches."""
        disabled = set(options.get(DISABLED_SOURCES, ()))
        if self.source_states.disabled != disabled:
            self.source_states.disabled = disabled
            self.source_repairs.disabled_sources = disabled
            self.source_repairs.associations_checked_at = None
            self.ssid_history.clear()
            self.network_sources = NetworkSources(self.topology)
            # During a pause too, what the sources say is read again: one turned off says nothing any more.
            self._held = None
            if refresh:
                self.request_refresh(None)

    def _apply_alerts(self, options: Mapping[str, Any], refresh: bool) -> None:
        """Follow the common alert settings: the rows say which equipment alerts, and whom."""
        alerts = AlertSettings.read(options)
        if alerts != self.alerts:
            self.alerts = alerts
            if refresh:
                self.request_refresh(None)

    def _suspend_alerts(self) -> bool:
        """Supervision is suspended: the absences in progress are no longer followed. Whether there were any."""
        followed = bool(self.absences or self.outages)
        self.absences.clear()
        self.drop_open_outages()
        return followed

    @callback
    def apply_lost_sources(self, lost: dict[str, tuple[str, ...]], *, refresh: bool = True) -> None:
        """The sources records lost and that are still to review: the next refresh publishes them."""
        if lost != self.lost_sources:
            self.lost_sources = lost
            if refresh:
                self.request_refresh(None)

    @callback
    def apply_supervision_options(self, options: Mapping[str, Any], *, refresh: bool = True) -> None:
        """Apply the supervision settings shared by every equipment.

        A missing or out-of-range value falls back to its default, so a damaged option
        never stops supervision.
        """
        self.alert_rules = options.get("alert_rules", {})
        self._apply_alerts(options, refresh)
        limits = resolve_thresholds(options.get(THRESHOLDS))
        if limits != self.thresholds:
            # A threshold applies from the next reading. It changes how readings are told, never
            # what happened: the reports and Journal days already assembled are read again.
            self.thresholds = limits
            self.attachments.limits = limits
            # During a pause too, the levels shown are those of the thresholds shown beside them.
            self._held = None
            self.forget_assembled_days()
            _LOGGER.info("Thresholds applied: changed=%d", sum(limits[key] != THRESHOLD_DEFAULTS[key] for key in limits))
            if refresh:
                self.request_refresh(None)
        refused = frozenset((item[0], item[1], item[2]) for item in options.get(REFUSED_PROPOSALS, ())
                            if isinstance(item, list) and len(item) == 3 and isinstance(item[0], str) and isinstance(item[1], str)
                            and (item[2] is None or isinstance(item[2], str)))
        # What the snapshot publishes from the options: a changed value is published at the next refresh.
        for name, value in (("refused_proposals", refused),
                            ("access_points_left", frozenset(map(tuple, left_access_points(options)))),
                            ("security_seen", seen_tokens(options.get(WIFI_SECURITY_SEEN))),
                            ("versions_seen", seen_versions(options.get(LISTENER_VERSIONS_SEEN))),
                            ("identity_profiles", options.get("identity_profiles", {}))):
            if value != getattr(self, name):
                setattr(self, name, value)
                if refresh:
                    self.request_refresh(None)
        # The radio each listener follows is written to the listener at the next refresh.
        radios = chosen_radios(options.get(LISTENER_RADIOS))
        if radios != self.listener_radios:
            self.listener_radios = radios
            if refresh:
                self.request_refresh(None)
        self._apply_disabled_sources(options, refresh)
        self.channel_watch.hourly = options.get(CHANNEL_ANALYSIS_HOURLY) is True
        self.wifi_modes = modes_in_force(options.get(WIFI_MODES))
        self.network_controls = {key: options.get(key, default) for key, default in NETWORK_CONTROLS.items()}
        self.discovery_settings = {"targets": list(options.get(DISCOVERY_NOTIFY_TARGETS, [])),
                                   "virtual_neighbors": options.get(VIRTUAL_NEIGHBORS, False)}
        target = options.get(BACKBONE_IP_ALERT_TARGET)
        self.address_alert = {"enabled": options.get(BACKBONE_IP_ALERT) is True,
                              "target": target if isinstance(target, str) else None}
        panel_settings = {"discovery_settings": self.discovery_settings, "network_controls": self.network_controls,
                          "address_alert": self.address_alert, "alert_settings": self.read_alert_settings(),
                          "wifi_modes": self.wifi_modes}
        enabled = self.network_controls[SUPERVISION_ENABLED]
        if enabled and not refresh:
            self.resumed_at = options.get(SUPERVISION_CHANGED_AT, 0)
        toggled = enabled != (self.paused_since is None)
        if toggled:
            now = options.get(SUPERVISION_CHANGED_AT) or dt_util.utcnow().timestamp()
            if self._suspend_alerts() and refresh:
                self.absence_store.async_delay_save(self.absence_payload, 1)
            self.offline_since.clear()
            self.paused_since = None if enabled else now
            if enabled:
                # The equipment keep the state they held: they are read again at once from what
                # Home Assistant holds now, and a state that changed during the pause is told then.
                self.resumed_at = now
            if refresh:
                self.stop()
                if not enabled:
                    self.publish_fields(paused_since=now, **panel_settings)
                self.start()
            _LOGGER.info("Network supervision changed: enabled=%s", enabled)
        if refresh:
            # A refresh empties the listeners while supervision runs. None writes to them during a pause,
            # and a listener must keep nothing to listen to once its source is off: the watch
            # empties it then, and ends as soon as the pause or the source being off does.
            self.sync_listener_clearing()
        if refresh:
            self.publish_fields(**panel_settings, channel_analysis=self.channel_watch.published(dt_util.utcnow().timestamp()))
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
        _LOGGER.info("Supervision settings applied: grace=%s, connectivity_max_age=%s, "
                     "retention_days=%d, history_limit=%d, stale_fault_days=%d", span(settings[FAILURE_GRACE]),
                     span(settings[CONNECTIVITY_DEFAULT_AGE]), settings[INCIDENT_RETENTION], settings[INCIDENT_LIMIT],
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
