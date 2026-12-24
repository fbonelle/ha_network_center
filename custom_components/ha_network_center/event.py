"""Publish network changes as native timestamped Home Assistant entity states."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from homeassistant.components.event import EventEntity
from homeassistant.core import callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect, async_dispatcher_send

from .const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddEntitiesCallback



_LOGGER = logging.getLogger(__name__)
PARALLEL_UPDATES = 0
KINDS = ("recurring_latency", "recurring_wan", "recurring_lan", "recurring_degraded", "infra_gateway", "infra_gateway_mac", "infra_dhcp_server", "infra_new_radio", "device_discovered", "source_discovered", "ip_changed", "identity_updated", "announced_name_changed", "bssid_learned", "ap_changed", "returned",
         "absence_alert", "absence_recovered", "review_confirmed", "review_rejected", "review_cleared",
         # Wi-Fi attachment, held for ten minutes before it counts.
         "band_changed", "medium_changed", "ap_named_changed",
         # What a declared radio announces, as the Wi-Fi listeners hear it, held the same way.
         "radio_channel_changed", "network_security_changed",
         # The same change reported by one router for many of its clients at once, and its end.
         "clients_reassigned", "clients_reassigned_ended",
         # What the integration did by itself after a setting or a registry changed.
         "setting_applied", "alert_rule_removed", "entities_withdrawn", "device_relinked", "source_relinked", "source_lost",
         # Interventions by an administrator, or their end.
         "equipment_added", "equipment_removed", "equipment_moved", "tracking_changed", "equipment_merged", "mac_replaced",
         "topology_imported", "switched_off", "switched_off_withdrawn", "switched_off_ended",
         # The settings an administrator saved, a discovery asked from the panel, a pass that failed.
         "settings_changed", "discovery_run", "discovery_failed", "interrogation_requested")


def record_change(hass: HomeAssistant, entry_id: str, kind: str, *, key: str, name: str, sources: list[str], node: str | None = None, device: Any = None, before: Any = None, after: Any = None, change_id: str | None = None, occurred_at: float | str | None = None,
                  flags: list[str] | None = None, field: str | None = None, count: int | None = None,
                  facts: Mapping[str, Any] | None = None) -> None:
    """Send only to this entry's entity. Discovery bus events are independently optional.

    ``flags`` qualifies a change without changing its kind: ``backbone`` for the address of a
    backbone equipment, ``alerted`` when its alert was sent. ``field`` and ``count`` belong
    to a change one source reports for many clients at once: what changed (band, medium or
    access point) and for how many of them. ``facts`` carries what one kind of change adds
    to those: the identifier of a burst, the counts of its end, the setting behind a state.
    """
    async_dispatcher_send(hass, f"{DOMAIN}.{entry_id}.changes", kind, {
        "change_id": change_id or uuid4().hex, **({"occurred_at": occurred_at} if occurred_at else {}),
        "equipment_key": key, "equipment_name": name, "node_id": node, "device_id": device,
        "sources": sources, "before": before, "after": after, **({"flags": flags} if flags else {}),
        **({"field": field} if field else {}), **({"count": count} if count else {}),
        **({"facts": dict(facts)} if facts else {}),
    })


async def journal_committed(hass: HomeAssistant) -> None:
    """Allow dispatcher callbacks to write event states before the Recorder barrier."""
    if "recorder" in hass.config.components:
        from homeassistant.components.recorder import get_instance
        await asyncio.sleep(0)
        if future := get_instance(hass).async_get_commit_future():
            await future


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([NetworkChange(entry.entry_id)])


class NetworkChange(EventEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "network_changes"
    entity_id = "event.ha_network_center_network_changes"

    def __init__(self, entry_id: str) -> None:
        self.entry_id = entry_id
        self._attr_event_types = list(KINDS)
        self._attr_unique_id = f"{entry_id}_network_changes"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(self.hass, f"{DOMAIN}.{self.entry_id}.changes", self.receive))

    async def async_get_last_event_data(self) -> Any:
        """Do not restore the last change at a start.

        A restored event is written again as a new state at every start, and the Recorder then
        keeps one copy per start. The entity starts unknown instead, which readers ignore;
        the history of past changes is unaffected.
        """
        return None

    @callback
    def receive(self, kind: str, attributes: dict[str, Any]) -> None:
        _LOGGER.debug("Publishing network change: kind=%s, sources=%d", kind, len(attributes["sources"]))
        self._trigger_event(kind, attributes)
        self.async_write_ha_state()
