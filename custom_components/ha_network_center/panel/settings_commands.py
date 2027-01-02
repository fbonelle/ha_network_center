"""Panel commands of the Configuration tab: the operation switches, the discovery, display and
supervision settings, the thresholds, the notification test and the alert rules.

All are for administrators. They are registered with the other commands of the
`ha_network_center/` namespace.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, cast

import probatio as vol
from homeassistant.components import websocket_api
from homeassistant.core import callback
from homeassistant.util import dt as dt_util

from ..alerts.alert_settings import MAX_TARGETS
from ..alerts.delivery_log import DELIVERED, as_send
from ..alerts.notifications import send_test
from ..const import (
    APPEARANCE,
    APPEARANCES,
    DISCOVERY_NOTIFY_TARGETS,
    INCIDENT_LIMIT,
    INCIDENT_RETENTION,
    NETWORK_CONTROLS,
    PROBE_START_HOUR,
    STATUS_ANIMATIONS,
    SUPERVISION_RANGES,
    VIRTUAL_NEIGHBORS,
    set_network_control,
)
from ..model.command_payloads import SetThresholds
from ..model.thresholds import ORDERED, SPEC, THRESHOLDS
from ..model.thresholds import catalogue as threshold_catalogue
from ..model.thresholds import resolve as resolve_thresholds
from ..model.thresholds import updated as updated_thresholds
from .websocket_api import _entry

if TYPE_CHECKING:
    from homeassistant.components.websocket_api import ActiveConnection
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

NOTIFY_ENTITY = r"^notify\.[a-z0-9_]+$"


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_network_control",
    vol.Required("key"): vol.In(NETWORK_CONTROLS),
    vol.Required("enabled"): bool,
})
@websocket_api.require_admin
@callback
def update_network_control(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Apply one panel switch through the same option used by HA automations."""
    if entry := _entry(hass, connection, msg):
        set_network_control(hass, entry, msg["key"], msg["enabled"])
        _LOGGER.debug("Network control confirmed: control=%s, enabled=%s", msg["key"], msg["enabled"])
        connection.send_result(msg["id"], msg["enabled"])


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_discovery_setting",
    vol.Required("setting"): vol.In(("recipient", "virtual_neighbors")),
    vol.Required("enabled"): bool,
    vol.Optional("entity_id"): vol.Match(r"^notify\.[a-z0-9_]+$"),
})
@websocket_api.require_admin
@callback
def set_discovery_setting(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Patch one preference without overwriting concurrent recipient selections."""
    if not (entry := _entry(hass, connection, msg)):
        return
    recipient = msg.get("entity_id")
    enabled = msg["enabled"]
    if (msg["setting"] == "recipient") != bool(recipient):
        connection.send_error(msg["id"], "invalid_setting", "Invalid discovery setting")
        return
    if recipient:
        targets = list(entry.options.get(DISCOVERY_NOTIFY_TARGETS, []))
        if enabled and recipient not in targets and not hass.states.get(recipient):
            connection.send_error(msg["id"], "unknown_recipient", "Unknown notification recipient")
            return
        value = list(dict.fromkeys([*targets, recipient])) if enabled else [t for t in targets if t != recipient]
        key = DISCOVERY_NOTIFY_TARGETS
    else:
        key, value = VIRTUAL_NEIGHBORS, enabled
    if entry.options.get(key, [] if recipient else False) != value:
        hass.config_entries.async_update_entry(entry, options={**entry.options, key: value})
        _LOGGER.info("Updated discovery setting: setting=%s, enabled=%s", msg["setting"], enabled)
    connection.send_result(msg["id"])


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_display",
    vol.Optional("animations"): bool,
    vol.Optional("appearance"): vol.In(APPEARANCES),
})
@websocket_api.require_admin
@callback
def set_display(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Store the integration-wide display preferences set in Configuration › Display."""
    if not (entry := _entry(hass, connection, msg)):
        return
    changes = {key: msg[name] for key, name in ((STATUS_ANIMATIONS, "animations"), (APPEARANCE, "appearance")) if name in msg}
    current = {STATUS_ANIMATIONS: entry.options.get(STATUS_ANIMATIONS, True),
               APPEARANCE: entry.options.get(APPEARANCE, "integration")}
    if any(current[key] != value for key, value in changes.items()):
        # The options listener publishes the change to every open panel and card.
        hass.config_entries.async_update_entry(entry, options={**entry.options, **changes})
        _LOGGER.info("Display preference saved: fields=%s", ",".join(sorted(changes)))
    result = {**current, **changes}
    connection.send_result(msg["id"], {"animations": result[STATUS_ANIMATIONS], "appearance": result[APPEARANCE]})


# Each setting is optional: a form sends its own and leaves the others unchanged.
_SUPERVISION_FIELDS: dict[Any, Any] = {
    vol.Optional(key): vol.All(int, vol.Range(min=low, max=high)) for key, (low, high) in SUPERVISION_RANGES.items()}


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_supervision",
    **_SUPERVISION_FIELDS,
    # The local hour the interrogation cycle opens at, or null for none.
    vol.Optional(PROBE_START_HOUR): vol.Any(None, vol.All(int, vol.Range(min=0, max=23))),
})
@websocket_api.require_admin
@callback
def set_supervision(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Store the supervision settings shared by every equipment (Configuration › Supervision)."""
    if not (entry := _entry(hass, connection, msg)):
        return
    settings = {key: msg[key] for key in (*SUPERVISION_RANGES, PROBE_START_HOUR) if key in msg}
    if any(entry.options.get(key) != value for key, value in settings.items()):
        # The options listener applies them and refreshes every open panel and card; an hour
        # cleared is removed, so that the stored options say "no fixed hour" by its absence.
        options = {**entry.options, **settings}
        if options.get(PROBE_START_HOUR) is None:
            options.pop(PROBE_START_HOUR, None)
        hass.config_entries.async_update_entry(entry, options=options)
        _LOGGER.info("Supervision settings saved from the panel")
    connection.send_result(msg["id"], settings)


@websocket_api.websocket_command({vol.Required("type"): "ha_network_center/interrogate_now"})
@websocket_api.require_admin
@callback
def interrogate_now(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Ask every known device once more with the probes and reverse DNS turned on, even one asked in this cycle.

    An action of the administrator, outside the cycle: the next reading starts at once and
    the following ones go on until every device found was asked.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    monitor = entry.runtime_data.address_monitor
    if monitor is None:
        connection.send_error(msg["id"], "unavailable", "Address readings are not running")
        return
    monitor.interrogate_now()
    connection.send_result(msg["id"], {"requested": True})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/retention_preview",
    vol.Required(INCIDENT_RETENTION): vol.All(int, vol.Range(min=SUPERVISION_RANGES[INCIDENT_RETENTION][0],
                                                              max=SUPERVISION_RANGES[INCIDENT_RETENTION][1])),
    vol.Required(INCIDENT_LIMIT): vol.All(int, vol.Range(min=SUPERVISION_RANGES[INCIDENT_LIMIT][0],
                                                          max=SUPERVISION_RANGES[INCIDENT_LIMIT][1])),
})
@websocket_api.require_admin
@callback
def retention_preview(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Say how many resolved incidents a retention and a history limit would remove, before they are saved.

    Lowering either cuts the history at once and for good: the panel asks for confirmation
    with this count. Nothing is changed by this command.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    journal = entry.runtime_data.journal
    connection.send_result(msg["id"], {
        "removed": journal.would_remove(dt_util.utcnow().timestamp(), msg[INCIDENT_RETENTION], msg[INCIDENT_LIMIT]),
        "kept": len(journal.resolved)})


@websocket_api.websocket_command({vol.Required("type"): "ha_network_center/thresholds"})
@websocket_api.require_admin
@callback
def read_thresholds(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Return the thresholds in force with the default and the range of each (Configuration › Thresholds)."""
    if not (entry := _entry(hass, connection, msg)):
        return
    connection.send_result(msg["id"], {"values": resolve_thresholds(entry.options.get(THRESHOLDS)),
                                       "catalogue": threshold_catalogue(), "ordered": [list(pair) for pair in ORDERED]})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/set_thresholds",
    # A number sets a threshold, null restores its default; thresholds left out keep their value.
    vol.Required("values"): {vol.In(SPEC): vol.Any(None, vol.All(vol.Coerce(float), vol.Range(min=-1_000_000, max=1_000_000)))},
    # The values the form was opened with, for the thresholds it changes.
    vol.Required("previous"): {vol.In(SPEC): vol.Coerce(float)},
})
@websocket_api.require_admin
@callback
def set_thresholds(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Store changed thresholds, all of them or none.

    Refused as ``settings_changed`` when a threshold no longer holds the value the form was
    opened with, and as ``invalid_thresholds`` with the reason (``range:<key>`` or
    ``order:<lower>:<higher>``) when the values are out of range or contradict each other.
    A threshold applies from the next reading and writes nothing to the Journal.
    """
    # What the schema above accepted, read through its type.
    request = cast(SetThresholds, msg)
    if not (entry := _entry(hass, connection, msg)):
        return
    current = resolve_thresholds(entry.options.get(THRESHOLDS))
    if any(current[key] != value for key, value in request["previous"].items()):
        connection.send_error(request["id"], "settings_changed", "Thresholds changed since the form was opened")
        return
    values = {key: None if value is None else (int(value) if SPEC[key].decimals == 0 and value == int(value) else value)
              for key, value in request["values"].items()}
    stored, reason = updated_thresholds(entry.options.get(THRESHOLDS), values)
    if stored is None:
        _LOGGER.warning("Thresholds refused: reason=%s", reason)
        connection.send_error(request["id"], "invalid_thresholds", reason or "invalid")
        return
    if stored != entry.options.get(THRESHOLDS, {}):
        # The options listener applies them and refreshes every open panel and card.
        hass.config_entries.async_update_entry(entry, options={**entry.options, THRESHOLDS: stored})
        _LOGGER.info("Thresholds saved from the panel: changed=%d", len(stored))
    connection.send_result(request["id"], {"values": resolve_thresholds(stored)})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/delivery_status",
})
@websocket_api.require_admin
@callback
def delivery_status(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """The last automatic send and the last test, shown under the alert rules, each on its own.

    ``last`` is the more recent of the two as one record, as a browser that runs the bundle of an earlier version reads it.
    """
    if not (entry := _entry(hass, connection, msg)):
        return
    log = entry.runtime_data.deliveries
    connection.send_result(msg["id"], {"last": log.latest(), "automatic": log.last, "test": log.test})


@websocket_api.websocket_command({
    vol.Required("type"): "ha_network_center/test_notification",
    # ``entity_id`` names a single recipient, as a browser that runs the bundle of an earlier version does.
    vol.Exclusive("entity_id", "recipients"): vol.Match(NOTIFY_ENTITY),
    vol.Exclusive("entity_ids", "recipients"): vol.All([vol.Match(NOTIFY_ENTITY)], vol.Length(min=1, max=MAX_TARGETS), vol.Unique()),
    vol.Required("message"): vol.All(str, vol.Length(min=1, max=200)),
})
@websocket_api.require_admin
@websocket_api.async_response
async def test_notification(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """Send one test message to notify entities, each with the same bound as every alert, as one test."""
    if not _entry(hass, connection, msg):
        return
    if "entity_ids" in msg:
        connection.send_result(msg["id"], {"test": await send_test(hass, msg["entity_ids"], msg["message"])})
        return
    target = msg.get("entity_id")
    if target is None or hass.states.get(target) is None:
        connection.send_error(msg["id"], "not_found", "Unknown notification entity")
        return
    last = as_send(await send_test(hass, [target], msg["message"]))
    connection.send_result(msg["id"], {"delivered": last["outcome"] == DELIVERED, "last": last})


@websocket_api.websocket_command({vol.Required("type"): "ha_network_center/alert_rules"})
@websocket_api.require_admin
@callback
def list_alert_rules(hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]) -> None:
    """List the stored alert rules in the order they apply, with current scope names."""
    from homeassistant.helpers import area_registry as ar
    from homeassistant.helpers import label_registry as lr

    from ..model.alert_rules import describe_rules

    if not (entry := _entry(hass, connection, msg)):
        return
    names = {}
    for node in entry.data.get("nodes", ()):
        names["device:" + node["node_id"]] = node["name"]
        names["network:" + node["node_id"]] = node["name"]
    for area in ar.async_get(hass).async_list_areas():
        names["area:" + area.id] = area.name
    for label in lr.async_get(hass).async_list_labels():
        names["label:" + label.label_id] = label.name
    rules = describe_rules(entry.options.get("alert_rules", {}), names)
    _LOGGER.debug("Listed alert rules: count=%d", len(rules))
    connection.send_result(msg["id"], {"rules": rules})
