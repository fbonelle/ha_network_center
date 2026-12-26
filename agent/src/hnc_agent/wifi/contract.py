"""The MQTT contract between a listener and Home Assistant (docs/listener-contract.md).

Every listener, the Docker service or an ESPHome device, publishes the same topics and the
same discovery payloads, so that Network Center reads them the same way. A listener is
named by the MAC address of its listening interface (``<id>``, 12 hexadecimal digits).

Topics under ``ha_network_center/listener/<id>/``:

- ``status``: ``online`` or ``offline`` (retained; ``offline`` is the last will)
- ``info``: the listener's state and description, JSON (retained)
- ``bssids/<n>`` and ``bssids/<n>/set``: the BSSID slots, state and command
- ``follow`` and ``follow/set``: the BSSIDs of the radio to follow, state and command
- ``forget/set``: the clients to forget, command
- ``analysis`` and ``analysis/set``: how busy each channel is, as last analysed, and the command that asks for it
- ``client/<mac>/state`` and ``client/<mac>/attributes``: one client (retained)
- ``radio/<bssid>/state`` and ``radio/<bssid>/attributes``: one declared radio (retained)
- ``radio/<bssid>/measures``: what moves on that radio, read by its measure sensors (retained)
- ``health``: what the listener measures of itself, read by its measure sensors (retained)
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from .. import CONTRACT_VERSION, __version__
from ..core.logs import LEVELS
from ..core.strings import text
from ..links import OFFLINE, ONLINE
from .addresses import FOLLOW, SLOT_PATTERN, SLOTS, compact
from .airtime import Occupancy
from .channels import band_of, channel_of
from .tracker import NEVER, Client, Radio

ROOT = "ha_network_center/listener"
REPOSITORY = "https://github.com/fbonelle/ha_network_center"
HOME, NOT_HOME = "home", "not_home"
# The states of a listener: listening, idle with no declared BSSID, error once the capture stopped.
LISTENING, IDLE, ERROR = "listening", "idle", "error"
STATES = (LISTENING, IDLE, ERROR)
# The unit of what the listener counts in a minute.
RATE_UNIT = "frames/min"
# The entity that chooses the level of the log while the listener runs, as the last part of its identifier.
LOG_LEVEL = "log_level"
# The analysis of the channels: its entity, its states, and the one command it takes.
ANALYSIS = "analysis"
NOT_ANALYSED, ANALYSING, ANALYSED, ANALYSIS_FAILED = "idle", "running", "done", "failed"
ANALYSIS_STATES = (NOT_ANALYSED, ANALYSING, ANALYSED, ANALYSIS_FAILED)
START = "start"


def _iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, UTC).isoformat(timespec="seconds")


def _same(moment: float) -> float:
    """The times of a tracker fed with the wall clock itself are already wall times."""
    return moment


@dataclass(frozen=True, slots=True)
class Contract:
    """Topics and payloads of one listener."""

    listener_id: str
    name: str
    language: str
    model: str
    discovery_prefix: str = "homeassistant"

    @property
    def discovery_filter(self) -> str:
        """The topic filter of every discovery message of this listener, whatever its entity."""
        return f"{self.discovery_prefix}/+/hnc_listener_{self.listener_id}/+/config"

    # Topics ------------------------------------------------------------------------------

    @property
    def base(self) -> str:
        """Where every topic of the listener lies."""
        return f"{ROOT}/{self.listener_id}"

    @property
    def status_topic(self) -> str:
        """Whether the listener is there: ``online`` or ``offline``."""
        return f"{self.base}/status"

    @property
    def info_topic(self) -> str:
        """Its state and what describes it."""
        return f"{self.base}/info"

    def slot_topic(self, n: int) -> str:
        """One of the BSSID lists, as applied."""
        return f"{self.base}/bssids/{n}"

    def slot_command_topic(self, n: int) -> str:
        """The order that replaces it."""
        return f"{self.base}/bssids/{n}/set"

    @property
    def health_topic(self) -> str:
        """What the listener measures of itself."""
        return f"{self.base}/health"

    @property
    def follow_topic(self) -> str:
        """The radio to follow, as applied."""
        return f"{self.base}/{FOLLOW}"

    @property
    def follow_command_topic(self) -> str:
        """The order that chooses it."""
        return f"{self.base}/{FOLLOW}/set"

    @property
    def forget_command_topic(self) -> str:
        """The order to forget clients."""
        return f"{self.base}/forget/set"

    @property
    def analysis_topic(self) -> str:
        """The analysis of the channels: where it stands and what the last one found."""
        return f"{self.base}/{ANALYSIS}"

    @property
    def analysis_command_topic(self) -> str:
        """The order that asks for one."""
        return f"{self.base}/{ANALYSIS}/set"

    @property
    def log_level_topic(self) -> str:
        """The level of the log, as applied."""
        return f"{self.base}/log_level"

    @property
    def log_level_command_topic(self) -> str:
        """The order that chooses it."""
        return f"{self.base}/log_level/set"

    def client_topic(self, mac: str, leaf: str) -> str:
        """One client: ``leaf`` is ``state`` or ``attributes``."""
        return f"{self.base}/client/{compact(mac)}/{leaf}"

    def radio_topic(self, bssid: str, leaf: str) -> str:
        """One declared radio: ``leaf`` is ``state``, ``attributes`` or ``measures``."""
        return f"{self.base}/radio/{compact(bssid)}/{leaf}"

    def config_topic(self, component: str, object_id: str) -> str:
        """The discovery of one entity of the listener."""
        return f"{self.discovery_prefix}/{component}/hnc_listener_{self.listener_id}/{object_id}/config"

    @property
    def birth_topic(self) -> str:
        """Home Assistant announces its start here: the discovery is then sent again."""
        return f"{self.discovery_prefix}/status"

    # Discovery ---------------------------------------------------------------------------

    def _common(self, component: str, object_id: str) -> dict[str, Any]:
        """What every entity of the listener carries.

        ``default_entity_id`` gives the entity an English identifier that depends neither on
        the language nor on the name of the listener; Home Assistant keeps an identifier a
        user changed.
        """
        return {
            "unique_id": f"hnc_listener_{self.listener_id}_{object_id}",
            "default_entity_id": f"{component}.hnc_listener_{self.listener_id}_{object_id}",
            "availability_topic": self.status_topic,
            "payload_available": ONLINE,
            "payload_not_available": OFFLINE,
            "device": {
                "identifiers": [f"hnc_listener_{self.listener_id}"],
                "name": self.name or text(self.language, "device"),
                "manufacturer": "Network Center",
                "model": self.model,
                "sw_version": __version__,
            },
            "origin": {"name": "Network Center listener", "sw_version": __version__, "support_url": REPOSITORY},
        }

    def info_config(self) -> tuple[str, str]:
        """The state of the listener, with what describes it in its attributes."""
        payload = self._common("sensor", "status") | {
            "name": text(self.language, "status"),
            "state_topic": self.info_topic,
            "value_template": "{{ value_json.state }}",
            "device_class": "enum",
            "options": list(STATES),
            "json_attributes_topic": self.info_topic,
            "entity_category": "diagnostic",
            "icon": "mdi:access-point-network",
        }
        return self.config_topic("sensor", "status"), _dump(payload)

    def slot_config(self, n: int) -> tuple[str, str]:
        """One BSSID list, written by Network Center."""
        payload = self._common("text", f"bssids_{n}") | {
            "name": text(self.language, "slot", n=n),
            "command_topic": self.slot_command_topic(n),
            "state_topic": self.slot_topic(n),
            "pattern": SLOT_PATTERN,
            "min": 0,
            "max": 255,
            "mode": "text",
            "entity_category": "config",
            "icon": "mdi:format-list-bulleted",
        }
        return self.config_topic("text", f"bssids_{n}"), _dump(payload)

    def follow_config(self) -> tuple[str, str]:
        """The radio to follow: the BSSIDs one radio broadcasts, in the form of a slot; empty for none."""
        payload = self._common("text", FOLLOW) | {
            "name": text(self.language, "follow"),
            "command_topic": self.follow_command_topic,
            "state_topic": self.follow_topic,
            "pattern": SLOT_PATTERN,
            "min": 0,
            "max": 255,
            "mode": "text",
            "entity_category": "config",
            "icon": "mdi:radio-tower",
        }
        return self.config_topic("text", FOLLOW), _dump(payload)

    def log_level_config(self) -> tuple[str, str]:
        """The level the listener logs at, to change while it runs; a restart returns to the level of its settings."""
        payload = self._common("select", LOG_LEVEL) | {
            "name": text(self.language, "log_level"),
            "command_topic": self.log_level_command_topic,
            "state_topic": self.log_level_topic,
            "options": list(LEVELS),
            "entity_category": "config",
            "icon": "mdi:math-log",
        }
        return self.config_topic("select", LOG_LEVEL), _dump(payload)

    def analysis_config(self) -> tuple[str, str]:
        """Where the analysis of the channels stands; what it found is in the attributes."""
        payload = self._common("sensor", ANALYSIS) | {
            "name": text(self.language, "analysis"),
            "state_topic": self.analysis_topic,
            "value_template": "{{ value_json.state }}",
            "device_class": "enum",
            "options": list(ANALYSIS_STATES),
            "json_attributes_topic": self.analysis_topic,
            "entity_category": "diagnostic",
            "icon": "mdi:chart-bar",
        }
        return self.config_topic("sensor", ANALYSIS), _dump(payload)

    def client_config(self, mac: str) -> tuple[str, str]:
        """One client: at home while it is heard."""
        object_id = f"client_{compact(mac)}"
        payload = self._common("device_tracker", object_id) | {
            "name": text(self.language, "client", mac=mac),
            "state_topic": self.client_topic(mac, "state"),
            "json_attributes_topic": self.client_topic(mac, "attributes"),
            "payload_home": HOME,
            "payload_not_home": NOT_HOME,
            "source_type": "router",
            "icon": "mdi:wifi",
        }
        return self.config_topic("device_tracker", object_id), _dump(payload)

    def radio_config(self, bssid: str) -> tuple[str, str]:
        """One declared radio: the channel it is heard on."""
        object_id = f"radio_{compact(bssid)}"
        payload = self._common("sensor", object_id) | {
            "name": text(self.language, "radio", bssid=bssid),
            "state_topic": self.radio_topic(bssid, "state"),
            "json_attributes_topic": self.radio_topic(bssid, "attributes"),
            "entity_category": "diagnostic",
            "icon": "mdi:access-point",
        }
        return self.config_topic("sensor", object_id), _dump(payload)

    def radio_measure_configs(self, bssid: str, *, load: bool = True, signal: bool = True) -> list[tuple[str, str]]:
        """The measure sensors of a radio, all reading its measures; one that is not current reads unknown.

        ``load``: the two sensors of the load the radio announces about itself, its clients
        and how busy its channel is. ``signal``: the signal the listener receives it with,
        which says how well the listener hears that radio, never how well a client does.
        """
        configs = []
        for leaf, wanted, extra in (
            ("stations", load, {"icon": "mdi:account-multiple"}),
            ("utilization", load, {"unit_of_measurement": "%", "icon": "mdi:chart-donut"}),
            ("signal", signal, {"unit_of_measurement": "dBm", "device_class": "signal_strength"}),
        ):
            if not wanted:
                continue
            object_id = f"radio_{compact(bssid)}_{leaf}"
            payload = self._common("sensor", object_id) | {
                "name": text(self.language, f"radio_{leaf}", bssid=bssid),
                "state_topic": self.radio_topic(bssid, "measures"),
                "value_template": "{{ value_json." + leaf + " }}",
                "state_class": "measurement",
                "suggested_display_precision": 0,
                "entity_category": "diagnostic",
            } | extra
            configs.append((self.config_topic("sensor", object_id), _dump(payload)))
        return configs

    def health_configs(self) -> list[tuple[str, str]]:
        """What the listener measures of itself: the frames it hears and drops a minute, and the clients it hears."""
        configs = []
        for leaf, field, extra in (
            ("frames", "frames_per_minute", {"unit_of_measurement": RATE_UNIT, "icon": "mdi:pulse"}),
            ("dropped", "dropped_per_minute", {"unit_of_measurement": RATE_UNIT, "icon": "mdi:alert-circle-outline"}),
            ("clients", "clients", {"icon": "mdi:account-multiple"}),
        ):
            payload = self._common("sensor", leaf) | {
                "name": text(self.language, leaf),
                "state_topic": self.health_topic,
                "value_template": "{{ value_json." + field + " }}",
                "state_class": "measurement",
                "suggested_display_precision": 0,
                "entity_category": "diagnostic",
            } | extra
            configs.append((self.config_topic("sensor", leaf), _dump(payload)))
        return configs

    def client_removal(self, mac: str) -> list[str]:
        """Topics whose retained message is cleared when a client is forgotten."""
        return [
            self.config_topic("device_tracker", f"client_{compact(mac)}"),
            self.client_topic(mac, "state"),
            self.client_topic(mac, "attributes"),
        ]

    def radio_removal(self, bssid: str) -> list[str]:
        """Topics whose retained message is cleared when a radio is no longer declared."""
        return [
            self.config_topic("sensor", f"radio_{compact(bssid)}"),
            self.config_topic("sensor", f"radio_{compact(bssid)}_stations"),
            self.config_topic("sensor", f"radio_{compact(bssid)}_utilization"),
            self.config_topic("sensor", f"radio_{compact(bssid)}_signal"),
            self.radio_topic(bssid, "state"),
            self.radio_topic(bssid, "attributes"),
            self.radio_topic(bssid, "measures"),
        ]

    def slot_configs(self) -> list[tuple[str, str]]:
        """The BSSID lists."""
        return [self.slot_config(n) for n in range(1, SLOTS + 1)]

    def own_configs(self) -> list[tuple[str, str]]:
        """The discovery of every entity of the listener itself, clients and radios left out."""
        return [self.info_config(), *self.health_configs(), *self.slot_configs(), self.follow_config(),
                self.log_level_config(), self.analysis_config()]


# Payloads ----------------------------------------------------------------------------------


def client_attributes(client: Client, radio: Radio | None, wall: Callable[[float], float] = _same) -> str:
    """What a client's tracker carries: where it was heard, and how.

    ``wall`` gives the wall time of a time the tracker keeps: the tracker counts on the clock
    that measures delays, and what is published is dated by the wall clock.
    """
    seen = wall(client.last_seen)
    return _dump(
        {
            "contract": CONTRACT_VERSION,
            "mac": client.mac,
            "bssid": client.bssid,
            "ssid": radio.ssid if radio else None,
            "band": band_of(client.frequency),
            "frequency": client.frequency,
            "channel": channel_of(client.frequency),
            "listener_rssi": client.rssi,
            "last_seen": _iso(seen),
            "last_seen_ts": round(seen),
            "capabilities": _capabilities(client, wall),
            "links": list(client.links),
        }
    )


def _capabilities(client: Client, wall: Callable[[float], float] = _same) -> dict[str, Any] | None:
    """What a client said it can do when it asked to join, and when that was learnt; null until then."""
    if client.capabilities_at is None:
        return None
    heard = wall(client.capabilities_at)
    return {"standard": client.standard, "bands": list(client.bands), "heard": _iso(heard), "heard_ts": round(heard)}


def radio_state(radio: Radio) -> str:
    """The channel of a radio, the state of its sensor."""
    channel = radio.channel or channel_of(radio.frequency)
    return str(channel) if channel is not None else ""


def radio_attributes(radio: Radio, wall: Callable[[float], float] = _same) -> str:
    """What a declared radio announces in its beacons; ``wall`` as for a client's attributes."""
    beacon = None if radio.last_beacon == NEVER else wall(radio.last_beacon)
    return _dump(
        {
            "contract": CONTRACT_VERSION,
            "bssid": radio.bssid,
            "ssid": radio.ssid,
            "band": band_of(radio.frequency),
            "frequency": radio.frequency,
            "channel": radio.channel or channel_of(radio.frequency),
            "channel_width": radio.channel_width,
            "standard": radio.standard,
            "security": radio.security,
            "roaming": list(radio.roaming) if radio.roaming is not None else None,
            "last_beacon": None if beacon is None else _iso(beacon),
            "last_beacon_ts": None if beacon is None else round(beacon),
        }
    )


def radio_measures(radio: Radio) -> str:
    """What moves on a radio, for the measure sensors it has; a measure is null while nothing current is told.

    ``stations`` and ``utilization``: the load the radio announces about itself. ``signal``:
    the signal the listener receives it with, in dBm.
    """
    payload: dict[str, Any] = {"contract": CONTRACT_VERSION}
    if radio.load_announced:
        payload["stations"], payload["utilization"] = radio.load if radio.load is not None else (None, None)
    if radio.signal_announced:
        payload["signal"] = radio.signal
    return _dump(payload)


def health_payload(*, frames_per_minute: int, dropped_per_minute: int, clients: int) -> str:
    """What the listener measures of itself over the last minute, and the clients it hears now."""
    return _dump({"contract": CONTRACT_VERSION, "frames_per_minute": frames_per_minute,
                  "dropped_per_minute": dropped_per_minute, "clients": clients})


def analysis_payload(state: str, *, dwell: float = 0.0, expected: float = 0.0, started: float | None = None,
                     finished: float | None = None, channels: Iterable[Occupancy] = ()) -> str:
    """The analysis of the channels: its state, when it ran, and how busy each channel was.

    ``dwell`` is how long each channel was listened to and ``expected`` how long the whole
    analysis takes, in seconds. Of each channel: ``heard``, the share of the time the frames
    heard took, and ``own``, the part of it that the declared radios and their clients took;
    ``counted``, the share the card counted as busy by itself, null for a card that does not;
    ``announced``, the highest share a radio of that channel announces, null without one; and
    ``networks``, how many networks that are not declared were heard there. Nothing names them.
    """
    return _dump({
        "contract": CONTRACT_VERSION,
        "state": state,
        "started": _iso(started) if started is not None else None,
        "started_ts": round(started) if started is not None else None,
        "finished": _iso(finished) if finished is not None else None,
        "finished_ts": round(finished) if finished is not None else None,
        "dwell_ms": round(dwell * 1000),
        "expected_s": round(expected),
        "channels": [
            {"band": band_of(item.frequency), "channel": channel_of(item.frequency), "frequency": item.frequency, "heard": item.heard,
             "own": item.own, "counted": item.counted, "announced": item.announced, "networks": item.networks}
            for item in channels
        ],
    })


def info_payload(
    state: str,
    *,
    interface: str,
    declared: int,
    frequencies: list[int],
    usable: Iterable[int],
    widths: Iterable[int] = (),
    dropped: int,
    follow: str = "off",
    follow_since: float | None = None,
) -> str:
    """The listener's state (``listening``, ``idle`` with no declared BSSID, ``error``) and description.

    ``supported_bands`` are the bands of the frequencies the card can listen on (``usable``):
    Network Center sends a listener only the BSSIDs of the radios it declares on those bands.
    ``follow`` says what the listener does with the radio it was told to follow: ``off``
    without one, ``tuned`` while it stays on that radio, ``searching`` while the radio is
    silent and looked for on every frequency; ``follow_since`` is when that began. ``widths``
    gives, for each of ``frequencies`` in the same order, the width in MHz of the channel the
    card listens on there: 20, or the width the radios on that frequency announce when the
    card accepts it.
    """
    return _dump(
        {
            "contract": CONTRACT_VERSION,
            "state": state,
            "version": __version__,
            "interface": interface,
            "bands": sorted({b for b in (band_of(f) for f in frequencies) if b}),
            "supported_bands": sorted({b for b in (band_of(f) for f in usable) if b}),
            "declared": declared,
            "frequencies": frequencies,
            "widths": list(widths),
            "dropped": dropped,
            "follow": follow,
            "follow_since": _iso(follow_since) if follow_since is not None and follow != "off" else None,
            "follow_since_ts": round(follow_since) if follow_since is not None and follow != "off" else None,
        }
    )


def _dump(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
