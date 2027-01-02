"""Network Center integration entry points."""

from __future__ import annotations

import logging
import time
from asyncio import CancelledError
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID

from awesomeversion import AwesomeVersion
from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_CORE_CONFIG_UPDATE, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.const import __version__ as CORE_VERSION
from homeassistant.core import Event, callback
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.start import async_at_started

from .agents.direct_store import direct_store
from .addresses.monitor import AddressMonitor, address_store
from .alerts.absence_alerts import absence_store
from .alerts.delivery_log import remove_deliveries
from .const import ASSET_URL, CATALOG_LANGUAGES, CATALOG_URL, CHARTS_URL, DOMAIN, MIN_CORE, PANEL_PATH, SHOW_SIDEBAR_PANEL, STATUS_ANIMATIONS
from .history.quality_monitor import pattern_store, schedule_quality
from .history.week_report import schedule_week_report, week_store
from .inventory.lifecycle import IDENTITIES, RegistryLifecycle, reconcile, tell
from .inventory.lost_sources import to_review
from .inventory.own_devices import register_network_device
from .inventory.source_repairs import SourceRepairs
from .model.alert_rules import digest_store
from .model.topology import parse_nodes
from .model.tree_yaml import keyed
from .panel import websocket_api
from .panel.branding import async_display_name
from .panel.device_removal import remove_from_device_page
from .runtime.channel_watch import analysis_store
from .runtime.coordinator import Runtime
from .runtime.inventory_monitor import InventoryMonitor, history_store
from .runtime.source_watch import SourceWatch
from .runtime.setting_changes import AGENT_SETTINGS, LISTENER_RADIO, OBSERVER, current_origin, setting_changes, watched
from .sources.listeners import listener_name, told_radio
from .sources.wan import wan_settings
from .sources.withdrawn import withdrawn
from .storage.journal import record_change
from .storage.run_log import run_store
from .storage.storage_check import StorageCheck

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


# Set up from the interface alone: Home Assistant says so when configuration.yaml names it.
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = (Platform.EVENT, Platform.DEVICE_TRACKER, Platform.BINARY_SENSOR, Platform.SENSOR, Platform.SWITCH)

_LOGGER = logging.getLogger(__name__)


async def async_setup(hass: HomeAssistant, config: dict[str, Any]) -> bool:
    if AwesomeVersion(CORE_VERSION) < AwesomeVersion(MIN_CORE):
        _LOGGER.error("Network Center requires Home Assistant Core %s or newer (running %s)", MIN_CORE, CORE_VERSION)
        return False
    assets = Path(__file__).parent / "frontend"
    await hass.http.async_register_static_paths([
        StaticPathConfig(ASSET_URL, str(assets / "ha_network_center.js"), True),
        StaticPathConfig(CHARTS_URL, str(assets / "quality-charts.js"), True),
        *(StaticPathConfig(CATALOG_URL.format(language=language), str(assets / f"catalog-{language}.js"), True)
          for language in CATALOG_LANGUAGES),
    ])
    websocket_api.register(hass)
    _LOGGER.debug("Registered frontend assets and WebSocket commands for Core %s", CORE_VERSION)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    try:
        # What the registries changed while the integration was not loaded is told once the Journal listens.
        reconciled: list[dict[str, Any]] = []
        data, options = reconcile(hass, entry, reconciled)
        records = keyed(data.get("nodes", []))
        if records != data.get("nodes", []):
            data = {**data, "nodes": records}
            _LOGGER.info("Assigned stable YAML keys to the stored tree")
        topology = parse_nodes(records)
        if data != entry.data or options != entry.options:
            hass.config_entries.async_update_entry(entry, data=data, options=options)
        raw_observer_id = entry.data.get("observer_node_id")
        observer_id = UUID(raw_observer_id) if raw_observer_id else None
        if observer_id is not None and observer_id not in topology.nodes:
            raise ValueError("Unknown observer")
    except (KeyError, TypeError, ValueError) as err:
        # The error type only: the stored configuration can name devices and entities.
        _LOGGER.error("Cannot load Network Center: invalid stored configuration (%s)", type(err).__name__)
        raise ConfigEntryError(translation_domain=DOMAIN, translation_key="invalid_stored_configuration") from None
    entry.runtime_data = Runtime(hass, topology, entry.entry_id, observer_id)
    entry.runtime_data.source_states.withdrawn = withdrawn(hass, records, entry.data.get(IDENTITIES, {}))
    entry.runtime_data.wan_settings = wan_settings(entry.options)
    entry.runtime_data.animations = entry.options.get(STATUS_ANIMATIONS, True)
    # Before restoring the journal, so its history is pruned with the configured retention.
    entry.runtime_data.apply_supervision_options(entry.options, refresh=False)
    entry.runtime_data.apply_lost_sources(to_review(entry.data), refresh=False)
    entry.runtime_data.settings_seen = watched(entry.options, entry.data)
    monitor = InventoryMonitor(hass, entry)
    entry.runtime_data.inventory_monitor = monitor
    addresses = AddressMonitor(hass, entry)
    entry.runtime_data.address_monitor = addresses
    try:
        await entry.runtime_data.restore()
    except (OSError, HomeAssistantError) as err:
        _LOGGER.warning("Storage unavailable during startup: %s", type(err).__name__)
        raise ConfigEntryNotReady("Local storage is unavailable") from None
    entry.async_on_unload(entry.runtime_data.stop)
    entry.runtime_data.start()
    try:
        # Before the entities that belong to it; its name follows the language of Home Assistant.
        register_network_device(hass, entry.entry_id, await async_display_name(hass))
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        entry.runtime_data.alerts_ready = True
        tell(hass, entry.entry_id, reconciled)
        entry.runtime_data.refresh()
        entry.runtime_data.node_entities.request_sync()
        await entry.runtime_data.node_entities.wait()
        entry.async_on_unload(entry.runtime_data.node_entities.follow_rows())
        await _async_sync_sidebar_panel(hass, entry.options.get(SHOW_SIDEBAR_PANEL, True))
    except (Exception, CancelledError):
        entry.runtime_data.stop()
        entry.runtime_data.deliveries.close()
        _LOGGER.warning("Rolling back incomplete platform setup")
        await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
        raise
    entry.runtime_data.registry_lifecycle = RegistryLifecycle(hass, entry)
    entry.runtime_data.registry_lifecycle.start()
    async def save_absences(_event: Any) -> None:
        await entry.runtime_data.digests.store.async_save(entry.runtime_data.digests.rows)
        await entry.runtime_data.absence_store.async_save(entry.runtime_data.absence_payload())

    entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, save_absences))

    async def language_changed() -> None:
        # What is written in the language of Home Assistant: the alerts and notices, the device of the
        # network and the title of the sidebar. The panel and the cards follow each reader's own language.
        await entry.runtime_data.load_texts()
        name = await async_display_name(hass)
        register_network_device(hass, entry.entry_id, name)
        await _async_sync_sidebar_panel(hass, entry.options.get(SHOW_SIDEBAR_PANEL, True), renamed=True)

    @callback
    def core_configuration_changed(event: Event[Any]) -> None:
        # Journal days and quality buckets are cut at local midnight: another time zone, other days.
        if "time_zone" in event.data:
            _LOGGER.info("Home Assistant time zone changed: assembled Journal days and quality reports dropped")
            entry.runtime_data.forget_assembled_days()
        if "language" in event.data:
            _LOGGER.info("Home Assistant language changed: alert texts, network device and sidebar title read again")
            entry.async_create_background_task(hass, language_changed(), "Read the texts again in the new language")

    entry.async_on_unload(hass.bus.async_listen(EVENT_CORE_CONFIG_UPDATE, core_configuration_changed))
    entry.async_on_unload(monitor.stop)
    disk = StorageCheck(hass, entry.entry_id, lambda failed_at: entry.runtime_data.publish_fields(storage_failed_at=failed_at))
    disk.start()
    entry.async_on_unload(disk.stop)
    entry.async_create_background_task(hass, disk.check(), "Ask the disk whether it can be written")
    # What each source says now, in the panel and in the Journal, whether supervision runs or is paused.
    sources = SourceWatch(hass, entry, entry.runtime_data)
    entry.runtime_data.source_watch = sources
    entry.async_on_unload(sources.stop)
    sources.start()
    async def resume_delivery(_now: Any) -> None:
        await monitor.flush_pending()
        entry.runtime_data.schedule_delivery()

    entry.async_on_unload(async_at_started(hass, resume_delivery))

    async def date_silent_equipment(_now: Any) -> None:
        # From now on an MQTT entity that turns unavailable reports its device's last will.
        if entry.runtime_data.source_states.started_at is None:
            entry.runtime_data.source_states.started_at = time.time()
            sources.check()
        entry.runtime_data.read_again()
        await entry.runtime_data.seed_last_answers()

    # Once Home Assistant has started, Recorder can date the last answer of equipment that
    # was already silent before the integration kept one, and MQTT presence starts counting.
    entry.async_on_unload(async_at_started(hass, date_silent_equipment))
    monitor.configure()
    entry.async_on_unload(addresses.stop)
    addresses.configure()
    entry.async_on_unload(schedule_quality(hass, entry))
    entry.async_on_unload(schedule_week_report(hass, entry))
    entry.async_on_unload(entry.runtime_data.channel_watch.schedule(entry))
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    # The agents answer whether supervision runs or is paused.
    await entry.runtime_data.agent_watch.start(entry.options)
    frontend.add_extra_js_url(hass, ASSET_URL)
    _LOGGER.info("Network Center loaded: nodes=%d, observer_configured=%s", len(topology.nodes), observer_id is not None)
    return True


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    if entry.state is ConfigEntryState.LOADED:
        _tell_settings(hass, entry)
        entry.runtime_data.registry_lifecycle.schedule()
        entry.runtime_data.inventory_monitor.configure()
        entry.runtime_data.address_monitor.configure()
        entry.runtime_data.apply_wan_options(entry.options)
        entry.runtime_data.apply_display_options(entry.options)
        entry.runtime_data.apply_supervision_options(entry.options)
        entry.runtime_data.apply_lost_sources(to_review(entry.data))
        entry.runtime_data.source_watch.configure()
        await entry.runtime_data.agent_watch.apply(entry.options)
        await _async_sync_sidebar_panel(hass, entry.options.get(SHOW_SIDEBAR_PANEL, True))


def _tell_settings(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Tell in the Journal the settings this update changed, on one line, with where the change came from."""
    runtime = entry.runtime_data
    now = watched(entry.options, entry.data)
    changes = setting_changes(runtime.settings_seen, now)
    runtime.settings_seen = now
    if changes:
        # The observer is told by its name, as the panel names it; a removed record has none left.
        names = {record.get("node_id"): record.get("name") for record in entry.data.get("nodes", [])}
        for change in changes:
            if change["key"] == OBSERVER:
                change["before"], change["after"] = names.get(change["before"]), names.get(change["after"])
            elif change["key"].startswith(LISTENER_RADIO):
                # The radio a listener follows is told as the panel names it: its equipment, its band
                # and its place among the radios of that band, with the name of the listener.
                change["before"], change["after"] = (told_radio(runtime.topology, change[moment]) for moment in ("before", "after"))
                # One that speaks through its agent has no device: the agent gives it its name.
                listener = change["key"].removeprefix(LISTENER_RADIO)
                if name := listener_name(dr.async_get(hass), listener) or runtime.agent_watch.listener_name(listener):
                    change["subject"] = name
            elif change["key"].startswith(AGENT_SETTINGS):
                agent = runtime.agent_watch.hub.agents.get(change["key"].split(".")[1])
                if agent is not None and agent.info is not None:
                    change["subject"] = runtime.agent_watch.name(agent)
        origin = current_origin()
        record_change(hass, entry.entry_id, "settings_changed", key=entry.entry_id, name="", sources=[origin],
                      count=len(changes), facts={"settings": changes})
        _LOGGER.info("Settings saved: count=%d, origin=%s", len(changes), origin)


async def _async_sync_sidebar_panel(hass: HomeAssistant, enabled: bool, renamed: bool = False) -> None:
    """Register the panel, in the sidebar or out of it.

    The panel always exists while the integration is loaded: the integration's card in
    Settings → Devices & services opens it, and so does its address. The option only decides
    whether the sidebar lists it; a panel without a sidebar title is not listed. ``renamed``
    registers a listed panel again under its title in the language Home Assistant now has.
    """
    panel = hass.data.get(frontend.DATA_PANELS, {}).get(PANEL_PATH)
    if panel is not None and (panel.sidebar_title is not None) == enabled and not (renamed and enabled):
        return
    if panel is not None:
        frontend.async_remove_panel(hass, PANEL_PATH)
    await panel_custom.async_register_panel(
        hass, PANEL_PATH, "ha-network-center-panel", sidebar_title=await async_display_name(hass) if enabled else None,
        sidebar_icon="mdi:lan" if enabled else None, module_url=ASSET_URL, require_admin=True,
        config_panel_domain=DOMAIN,
    )
    _LOGGER.info("Network Center sidebar panel registered: enabled=%s, renamed=%s", enabled, renamed)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    runtime = entry.runtime_data
    await runtime.node_entities.wait()
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        _LOGGER.warning("Network Center could not unload all entity platforms")
        return False
    await runtime.agent_watch.close()
    await runtime.inventory_monitor.close()
    if runtime.address_monitor:
        await runtime.address_monitor.close()
    runtime.stop()
    # The alert being sent finishes (each send is bounded to 10 s); the queue behind it is
    # saved below and sent at the next start, so an unload never waits for a long backlog.
    runtime.delivery_closing = True
    if runtime.delivery_task:
        await runtime.delivery_task
    runtime.deliveries.close()
    runtime.hide_outages()
    runtime.close_subscriptions()
    runtime.clear_refresh_issue()
    runtime.source_repairs.clear()
    writes = [("digest", runtime.digests.store, runtime.digests.rows),
              ("absence", runtime.absence_store, runtime.absence_payload()),
              ("maintenance", runtime.maintenance_store, runtime.maintenance_payload()),
              *([("channel_analysis", runtime.channel_watch.store, runtime.channel_watch.payload())] if runtime.channel_watch.waiting else [])]
    # A journal emptied a moment ago is written too: what it held would come back at the next start.
    # One that could not be loaded holds nothing and waits for nothing: the store keeps what it has.
    if runtime.journal.active or runtime.journal.resolved or runtime.journal.pending:
        writes.append(("incidents", runtime.journal.store, runtime.journal.payload()))
    if runtime.deliveries.pending:
        writes.append(("delivery", runtime.deliveries.store, runtime.deliveries.payload()))
    if runtime.run_log.pending:
        # Written now rather than a minute later by a runtime that no longer exists: a reload
        # in between would otherwise see its counters overwritten by the former ones.
        writes.append(("runs", runtime.run_log.store, runtime.run_log.payload()))
    try:
        for scope, store, payload in writes:
            try:
                await store.async_save(payload)
            except (OSError, HomeAssistantError) as err:
                # The error type only: a storage error message can quote file paths.
                _LOGGER.error("Could not save final checkpoint on unload: store=%s error=%s",
                              scope, type(err).__name__)
    finally:
        frontend.async_remove_panel(hass, PANEL_PATH, warn_if_unknown=False)
        frontend.remove_extra_js_url(hass, ASSET_URL)
    _LOGGER.info("Network Center unloaded")
    return True


async def async_remove_config_entry_device(hass: HomeAssistant, entry: ConfigEntry, device: dr.DeviceEntry) -> bool:
    """The removal Home Assistant offers on the page of a device: the one of the panel, for one equipment alone."""
    return await remove_from_device_page(hass, entry, device)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    from .storage.incident_journal import IncidentJournal, import_backup, maintenance_store, recovery_store

    journal = IncidentJournal(hass, entry.entry_id)
    await pattern_store(hass, entry.entry_id).async_remove()
    await week_store(hass, entry.entry_id).async_remove()
    await analysis_store(hass, entry.entry_id).async_remove()
    await direct_store(hass, entry.entry_id).async_remove()
    await digest_store(hass, entry.entry_id).async_remove()
    await absence_store(hass, entry.entry_id).async_remove()
    await history_store(hass, entry.entry_id).async_remove()
    await address_store(hass, entry.entry_id).async_remove()
    await run_store(hass, entry.entry_id).async_remove()
    await journal.store.async_remove()
    await journal.recovery_store.async_remove()
    await import_backup(hass, entry.entry_id).async_remove()
    await recovery_store(hass, entry.entry_id).async_remove()
    await maintenance_store(hass, entry.entry_id).async_remove()
    await remove_deliveries(hass)
    SourceRepairs(hass, entry.entry_id).clear()
    _LOGGER.info("Network Center local data removed with the integration")
