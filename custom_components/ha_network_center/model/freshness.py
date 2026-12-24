"""Check freshness of selected Home Assistant state observations."""

from __future__ import annotations

from homeassistant.core import State


def observation_issue(state: State | None, now: float, max_age: float) -> str | None:
    if state is None:
        return "missing"
    if state.attributes.get("restored"):
        return "restored"
    if state.state in ("unknown", "unavailable"):
        return "unavailable"
    age = now - state.last_reported.timestamp()
    if age < 0:
        return "timestamp_ahead"
    if age >= max_age:
        return "stale"
    return None


def identifier_issue(state: State | None, now: float, max_age: float) -> str | None:
    """Freshness of a network identifier (SSID, BSSID) read from a sensor.

    Push integrations such as MQTT or ESPHome publish such a value when it changes, not
    on a schedule: an old value still describes the connection as long as the entity is
    available, because the device turns its entities unavailable when it disconnects.
    Router trackers and other readings keep the ordinary age limit.
    """
    issue = observation_issue(state, now, max_age)
    if issue == "stale" and state is not None and state.domain == "sensor":
        return None
    return issue
