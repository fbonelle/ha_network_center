"""The changes the Journal keeps: their kinds, how one is told and the barrier that says they are written.

Any part of the integration tells a change here; the event entity (``event.py``) publishes it and Home
Assistant's Recorder keeps it."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from homeassistant.core import CoreState, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send

from ..const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


KINDS = ("recurring_latency", "recurring_wan", "recurring_lan", "recurring_degraded", "infra_gateway", "infra_gateway_mac", "infra_dhcp_server", "infra_new_radio", "device_discovered", "source_discovered", "ip_changed", "identity_updated", "announced_name_changed", "bssid_learned", "access_point_identified", "ap_changed", "returned",
         "absence_alert", "absence_recovered", "review_confirmed", "review_rejected", "review_cleared",
         # Wi-Fi attachment, held for ten minutes before it counts.
         "band_changed", "medium_changed", "ap_named_changed",
         # What a declared radio announces, as the Wi-Fi listeners hear it, held the same way.
         "radio_channel_changed", "network_security_changed",
         # An access point that goes on by Wi-Fi without its cable, and its cable found again.
         "uplink_lost", "uplink_restored",
         # The same change reported by one router for many of its clients at once, and its end.
         "clients_reassigned", "clients_reassigned_ended",
         # What the integration did by itself after a setting or a registry changed.
         "setting_applied", "alert_rule_removed", "entities_withdrawn", "device_relinked", "source_relinked", "source_lost",
         # Interventions by an administrator, or their end.
         "equipment_added", "equipment_removed", "equipment_moved", "tracking_changed", "equipment_merged", "mac_replaced",
         "topology_imported", "switched_off", "switched_off_withdrawn", "switched_off_ended",
         # The settings an administrator saved, a discovery asked from the panel, a pass that failed.
         "settings_changed", "discovery_run", "discovery_failed", "interrogation_requested",
         # A source that no longer answers for good, and that answers again.
         "source_failed", "source_recovered")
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


@callback
def has_started(hass: HomeAssistant) -> bool:
    """Whether Home Assistant has started: Recorder writes nothing before, and Home Assistant waits for the tasks under way.

    A task that waits for Recorder during a start waits for the start itself, which waits for that
    task: nothing moves until Home Assistant gives up, five minutes later. What has a line to write
    or a message to send therefore begins once Home Assistant has started.
    """
    return hass.state not in (CoreState.not_running, CoreState.starting)


async def journal_committed(hass: HomeAssistant) -> None:
    """Allow dispatcher callbacks to write event states before the Recorder barrier; never during a start (see ``has_started``)."""
    if "recorder" in hass.config.components:
        from homeassistant.components.recorder import get_instance
        await asyncio.sleep(0)
        if future := get_instance(hass).async_get_commit_future():
            await future
