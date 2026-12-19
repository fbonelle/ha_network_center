"""What Home Assistant already holds about the quality of one equipment's link.

Three readings, none of them a probe of this integration and none of them stored by it:

- the Wi-Fi signal of a client, in dBm: the one its router reports in the router tracker
  declared on the record, else the single signal sensor of the Home Assistant device linked
  to the record, unless Home Assistant knows that device by a Bluetooth or Zigbee address
  only (it then measures another radio, not a Wi-Fi link);
- the rate its radio negotiated with its access point, in both directions, where the router
  tracker comes from an integration whose unit is known. A negotiated rate is what the radio
  agreed on for its next frames: it is neither a measured traffic nor a declared capacity,
  and it never enters the end-to-end rate;
- the response time of the Uptime Kuma monitor bound to the record as its host reachability.

A value of zero is how routers say "no measurement": it is never published. Readings are
taken at each refresh; only the response time, which Home Assistant records in its own
sensor, has a history to read back.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping
from datetime import datetime, timedelta
from statistics import median
from typing import Any, NamedTuple
from uuid import UUID

from homeassistant.const import ATTR_DEVICE_CLASS, ATTR_UNIT_OF_MEASUREMENT, SIGNAL_STRENGTH_DECIBELS_MILLIWATT
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .freshness import observation_issue
from .measurements import measurement
from .models import Node, Source
from .sources import CONNECTIVITY_PROVIDERS, is_kuma_status
from .thresholds import (
    DEFAULTS, LATENCY_FAILED_MS, LINK_STALE_MINUTES, RESPONSE_FAST_MS, RESPONSE_SLOW_MS, SIGNAL_FAIR_DBM, SIGNAL_GOOD_DBM,
)
from .wifi import tracker_medium

_LOGGER = logging.getLogger(__name__)

# Below this a figure is not a received power, and from zero up it is no measurement at all
# (routers report 0 for a client they did not measure, some report a quality in percent).
SIGNAL_FLOOR_DBM = -120.0
# Router tracker attributes that carry a received power in dBm, first match wins.
SIGNAL_ATTRIBUTES = ("signal", "rssi", "signal_strength")
# Integrations whose negotiated rates are understood: the attribute sent towards the client,
# the one received from it, and the factor that turns their unit into Mbit/s.
NEGOTIATED_RATES: dict[str, tuple[str, str, float]] = {"tplink_router": ("tx_rate", "rx_rate", 0.001)}
# A published reading is kept until the new one moves by this much: signals and rates change
# at every router poll, and a figure nobody reads at that precision must not publish a
# revision of the network each time.
SIGNAL_STEP_DB = 3.0
RATE_STEP = 0.15
RESPONSE_STEP = 0.25
RESPONSE_STEP_MS = 5.0
# The history of a response time: one median per half hour over the last 24 hours.
HISTORY_HOURS = 24
HISTORY_BUCKET_SECONDS = 1800
HISTORY_ROWS = 5000


def signal_level(dbm: float, limits: Mapping[str, float] = DEFAULTS) -> str:
    """How a signal reads: `good` from the good level, `fair` down to the fair one, `weak` below."""
    return "good" if dbm >= limits[SIGNAL_GOOD_DBM] else "fair" if dbm >= limits[SIGNAL_FAIR_DBM] else "weak"


def response_level(ms: float, limits: Mapping[str, float] = DEFAULTS) -> str:
    """How a response time reads: `fast` under the fast level, `fair` up to the slow one, `slow` beyond."""
    return "fast" if ms < limits[RESPONSE_FAST_MS] else "fair" if ms <= limits[RESPONSE_SLOW_MS] else "slow"


def _dbm(value: Any) -> float | None:
    """A received power in dBm, or nothing for a figure that is not one."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    return number if math.isfinite(number) and SIGNAL_FLOOR_DBM <= number < 0 else None


def _rate(value: Any, factor: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    rate = float(value) * factor
    return round(rate, 1) if math.isfinite(rate) and 0 < rate <= 100_000 else None


# The addresses of radios that are not the network: a device known by these alone is not a Wi-Fi client.
_OTHER_RADIOS = frozenset({dr.CONNECTION_BLUETOOTH, dr.CONNECTION_ZIGBEE})


def tracker_reading(state: State | None, platform: str | None, now: float, max_age: float) -> dict[str, Any]:
    """What a router tracker says of the radio link of a client it reports as present.

    A client the router sees on a cable has no radio link: nothing is read for it.
    """
    if state is None or state.state != "home":
        return {}
    attributes = state.attributes
    if platform not in NEGOTIATED_RATES and not any(attribute in attributes for attribute in SIGNAL_ATTRIBUTES):
        # A tracker that publishes neither a signal nor a rate: nothing to read, whatever its age.
        return {}
    if observation_issue(state, now, max_age) or tracker_medium(state) == "wired":
        return {}
    reading: dict[str, Any] = {}
    for attribute in SIGNAL_ATTRIBUTES:
        if (dbm := _dbm(state.attributes.get(attribute))) is not None:
            reading.update(signal_dbm=dbm, signal_source="router", signal_at=state.last_reported.timestamp())
            break
    if platform in NEGOTIATED_RATES:
        down, up, factor = NEGOTIATED_RATES[platform]
        if (rate := _rate(state.attributes.get(down), factor)) is not None:
            reading["rate_down_mbps"] = rate
        if (rate := _rate(state.attributes.get(up), factor)) is not None:
            reading["rate_up_mbps"] = rate
    return reading


def signal_sensors(entities: Any, devices: Any, device_id: str | None) -> tuple[str, ...] | None:
    """The sensors of the linked Home Assistant device that may hold its own Wi-Fi signal.

    A device Home Assistant knows by a Bluetooth or Zigbee address only also publishes a
    signal in dBm, which says nothing of a Wi-Fi link: it has none (None). A child device
    (a part of another device, such as one channel of a hub) has no network link of its own
    and no connections to read: it has none either. These come from the registries alone,
    so the coordinator keeps them until a registry changes.
    """
    if not device_id or devices is None:
        return None
    device = devices.async_get(device_id)
    if device is None or isinstance(device, dr.ChildDeviceEntry):
        return None
    kinds = {kind for kind, _ in device.connections}
    if kinds & _OTHER_RADIOS and dr.CONNECTION_NETWORK_MAC not in kinds:
        return None
    return tuple(entry.entity_id for entry in er.async_entries_for_device(entities, device_id)
                 if entry.domain == "sensor" and entry.platform != DOMAIN)


def sensor_signal(states: Any, sensors: tuple[str, ...] | None, now: float) -> tuple[float, float] | None:
    """The signal of the single sensor among ``sensors`` that holds one in dBm, with the time it was measured.

    A device with several signal sensors may be reading other devices (a Bluetooth proxy):
    nothing tells which one is its own link, so none is taken. An available sensor keeps its
    last measurement whatever its age: the reader is told how old it is rather than shown nothing.
    """
    found: list[tuple[float, float]] = []
    for entity_id in sensors or ():
        state = states.get(entity_id)
        if (state is None or state.attributes.get(ATTR_DEVICE_CLASS) != "signal_strength"
                or state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) != SIGNAL_STRENGTH_DECIBELS_MILLIWATT):
            continue
        if observation_issue(state, now, math.inf) or (dbm := _dbm(state.state)) is None:
            # A signal sensor that says nothing now still makes the device's own one ambiguous.
            found.append((math.nan, 0.0))
            continue
        found.append((dbm, state.last_reported.timestamp()))
    return found[0] if len(found) == 1 and not math.isnan(found[0][0]) else None


def device_signal(states: Any, entities: Any, devices: Any, device_id: str | None, now: float) -> tuple[float, float] | None:
    """The Wi-Fi signal the linked Home Assistant device measures itself, when exactly one of its sensors is one."""
    return sensor_signal(states, signal_sensors(entities, devices, device_id), now)


def response_sensor(node: Node, entities: Any) -> str | None:
    """The response time sensor of the Uptime Kuma monitor bound as the record's host reachability.

    A monitor read as an application service times that application, not the link.
    """
    if not node.state_entity:
        return None
    entry = entities.async_get(node.state_entity)
    provider = node.state_source or CONNECTIVITY_PROVIDERS.get(entry.platform if entry else None)
    if not is_kuma_status(entry) or provider != Source.KUMA or node.kuma_mode != "reachability" or not entry.device_id:
        return None
    for sibling in er.async_entries_for_device(entities, entry.device_id):
        if sibling.platform == "uptime_kuma" and sibling.domain == "sensor" and sibling.translation_key == "response_time":
            return str(sibling.entity_id)
    return None


class LinkSources(NamedTuple):
    """Where one record's link readings come from, read from the registries.

    The coordinator keeps it until a registry or the topology changes, so that a refresh
    only reads the states.
    """

    tracker_platform: str | None
    tracker_disabled: bool
    signal_sensors: tuple[str, ...] | None
    response_entity: str | None


def link_sources(node: Node, entities: Any, devices: Any = None) -> LinkSources:
    """Find the entities that may tell the quality of one record's link."""
    entry = entities.async_get(node.router_tracker) if node.router_tracker else None
    return LinkSources(entry.platform if entry else None, bool(entry and entry.disabled_by),
                       signal_sensors(entities, devices, node.device_id) if node.link != "wired" else None,
                       response_sensor(node, entities))


def read_link_from(node: Node, states: Any, sources: LinkSources, now: float,
                   limits: Mapping[str, float] = DEFAULTS) -> dict[str, Any]:
    """Everything known now about the link of one equipment, from its link sources; empty when nothing is.

    A signal comes with the time it was measured (``signal_at``). A response time older than
    the age after which a link reading counts as old is not a current figure and is left out.
    """
    reading: dict[str, Any] = {}
    if node.router_tracker and not (sources.tracker_disabled
                                    or sources.tracker_platform in getattr(states, "disabled", ())):
        reading.update(tracker_reading(states.get(node.router_tracker), sources.tracker_platform,
                                       now, node.network_max_age))
    if "signal_dbm" not in reading and sources.signal_sensors:
        if (measured := sensor_signal(states, sources.signal_sensors, now)) is not None:
            reading.update(signal_dbm=measured[0], signal_source="device", signal_at=measured[1])
    if entity_id := sources.response_entity:
        value, _quality = measurement(states.get(entity_id), "latency", now, limits[LINK_STALE_MINUTES] * 60,
                                      limits[LATENCY_FAILED_MS])
        if value is not None:
            reading.update(response_ms=value, response_entity=entity_id)
    return reading


def read_link(node: Node, states: Any, entities: Any, now: float, devices: Any = None,
              limits: Mapping[str, float] = DEFAULTS) -> dict[str, Any]:
    """Everything known now about the link of one equipment; empty when nothing is."""
    return read_link_from(node, states, link_sources(node, entities, devices), now, limits)


def _held(before: Any, current: float, step: float) -> bool:
    return isinstance(before, (int, float)) and abs(current - before) < step


def published_links(previous: Mapping[UUID, Mapping[str, Any]], current: Mapping[UUID, Mapping[str, Any]],
                    now: float = 0.0, limits: Mapping[str, float] = DEFAULTS) -> dict[UUID, dict[str, Any]]:
    """Keep each published figure until the reading moves enough to be worth telling.

    A signal is told again when it moves by 3 dB or reads at another level, a negotiated rate
    by 15 %, a response time by 25 % or 5 ms, whichever is larger, or when it reads at another
    level. A reading that appears, disappears or changes source is told at once. The time a
    signal was measured changes at every report and stays out of what is published, until
    the measurement is old: it then no longer moves, and is published with ``signal_stale``.
    """
    published: dict[UUID, dict[str, Any]] = {}
    stale_after = limits[LINK_STALE_MINUTES] * 60
    for node_id, reading in current.items():
        before = previous.get(node_id, {})
        kept = dict(reading)
        measured_at = kept.pop("signal_at", None)
        if "signal_dbm" in reading and before.get("signal_source") == reading.get("signal_source"):
            old = before.get("signal_dbm")
            if (isinstance(old, (int, float)) and _held(old, reading["signal_dbm"], SIGNAL_STEP_DB)
                    and signal_level(old, limits) == signal_level(reading["signal_dbm"], limits)):
                kept["signal_dbm"] = old
        for field in ("rate_down_mbps", "rate_up_mbps"):
            old = before.get(field)
            if field in reading and isinstance(old, (int, float)) and _held(old, reading[field], RATE_STEP * old):
                kept[field] = old
        old = before.get("response_ms")
        if ("response_ms" in reading and before.get("response_entity") == reading.get("response_entity")
                and isinstance(old, (int, float)) and _held(old, reading["response_ms"], max(RESPONSE_STEP_MS, RESPONSE_STEP * old))
                and response_level(old, limits) == response_level(reading["response_ms"], limits)):
            kept["response_ms"] = old
        if "signal_dbm" in kept:
            kept["signal_level"] = signal_level(kept["signal_dbm"], limits)
            if isinstance(measured_at, (int, float)) and now - measured_at >= stale_after:
                kept.update(signal_stale=True, signal_at=measured_at)
        if "response_ms" in kept:
            kept["response_level"] = response_level(kept["response_ms"], limits)
        published[node_id] = kept
    return published


def history_buckets(rows: list[tuple[float, float]], start: float, end: float) -> list[list[float | None]]:
    """One median per half hour between two moments, from recorded (time, value) pairs; a silent half hour is empty."""
    count = max(int((end - start) // HISTORY_BUCKET_SECONDS), 1)
    buckets: list[list[float]] = [[] for _ in range(count)]
    for at, value in rows:
        index = int((at - start) // HISTORY_BUCKET_SECONDS)
        if 0 <= index < count:
            buckets[index].append(value)
    return [[start + index * HISTORY_BUCKET_SECONDS, round(median(values), 1) if values else None]
            for index, values in enumerate(buckets)]


def _read_history(hass: HomeAssistant, entity_id: str, start: datetime, end: datetime,
                  ceiling: float) -> list[tuple[float, float]]:
    """Read the recorded values of one response time sensor, in Recorder's executor."""
    from homeassistant.components.recorder.history import state_changes_during_period  # noqa: PLC0415

    # Newest first, so that a sensor with more changes than the bound keeps its latest hours.
    changes = state_changes_during_period(hass, start, end, entity_id=entity_id, no_attributes=True, descending=True,
                                          limit=HISTORY_ROWS, include_start_time_state=False).get(entity_id.lower(), [])
    rows: list[tuple[float, float]] = []
    for state in changes:
        try:
            value = float(state.state)
        except ValueError:
            continue
        # The same ceiling as the live reading: a monitor that timed out reports its wait.
        if math.isfinite(value) and 0 <= value < ceiling:
            rows.append((state.last_changed.timestamp(), value))
    return rows


async def response_history(hass: HomeAssistant, entity_id: str,
                           limits: Mapping[str, float] = DEFAULTS) -> dict[str, Any] | None:
    """The last 24 hours of a response time, as half-hour medians; None when Recorder cannot be read."""
    if "recorder" not in hass.config.components:
        return None
    from homeassistant.components.recorder import get_instance  # noqa: PLC0415

    end = dt_util.utcnow().replace(second=0, microsecond=0)
    start = end - timedelta(hours=HISTORY_HOURS)
    try:
        rows = await get_instance(hass).async_add_executor_job(_read_history, hass, entity_id, start, end,
                                                               limits[LATENCY_FAILED_MS])
    except Exception as err:  # noqa: BLE001 - Recorder raises driver errors of several families
        _LOGGER.warning("Could not read a response time history: error=%s", type(err).__name__)
        return None
    _LOGGER.debug("Read a response time history: samples=%d", len(rows))
    return {"start": start.timestamp(), "end": end.timestamp(), "bucket_seconds": HISTORY_BUCKET_SECONDS,
            "samples": len(rows), "points": history_buckets(rows, start.timestamp(), end.timestamp())}
