"""Whether each source still says something: the ones that fail, and the ones turned on that say nothing.

The catalogue (``provider_settings.source_catalog``) lists the sources and what each can say.
This module reads whether they say it now, from what Home Assistant defines for any integration:
the state of its configuration entries, whether its entities are available, and the type its
manifest declares. Nothing here names an integration, asks a device or keeps a state between
two readings: the watch (``runtime/source_watch.py``) decides how long a failure has to last.

- A source *fails* when Home Assistant cannot start one of its connections, when that
  connection asks to sign in again, when everything it reads is unavailable, or when the
  clients of a router it reads on a schedule stop being read. One connection of several is a
  failure of a part of the source.
- An integration that follows one device and says nothing of the network (a television, a
  printer) never fails here: its entities leave with the device, whose own state says it.
- A source is *silent* when it is turned on and answers, but gives nothing: every tracker of a
  router integration is turned off in Home Assistant, or no equipment uses what it offers.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, NamedTuple

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import LoaderError, async_get_loaded_integration

from .listeners import LISTENER_SOURCE, listener_object
from .provider_settings import NATIVE, configured_entry, entity_capability
from .registry import follows_connection

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

ACTIVE, PARTIAL, FAILING, SILENT, OFF = "active", "partial", "failing", "silent", "off"
# Why a source fails: Home Assistant cannot start it, it asks to sign in again, all it reads is
# unavailable, its clients are no longer read, or its Wi-Fi listener does not listen.
SETUP, SIGN_IN, UNAVAILABLE, STALE, LISTENER = "setup", "sign_in", "unavailable", "stale", "listener"
# Why a source is silent: its trackers are turned off in Home Assistant, no equipment uses it, or
# Home Assistant has not loaded what it reads.
TRACKERS_OFF, UNUSED, NOT_LOADED = "trackers_off", "unused", "not_loaded"
# The one device an integration follows does not answer: said, and no failure.
DEVICE_AWAY = "device_away"

# A router read on a schedule whose clients were all last reported longer ago than this is no
# longer read: long enough for an integration set to read slowly, which would otherwise look broken.
STALE_SECONDS = 1800
# A connection that starts, stops or tries again: what was known of it holds until it is done.
_CHANGING = frozenset({ConfigEntryState.NOT_LOADED, ConfigEntryState.SETUP_IN_PROGRESS, ConfigEntryState.UNLOAD_IN_PROGRESS})
_FAILED = frozenset({ConfigEntryState.SETUP_ERROR, ConfigEntryState.SETUP_RETRY,
                     ConfigEntryState.MIGRATION_ERROR, ConfigEntryState.FAILED_UNLOAD})
# What an integration that follows a single device says: nothing of the network or of another device.
_OF_ONE_DEVICE = frozenset({"device", "mac", "wifi", "reachability", "absent"})
# What a source that only knows devices says: which exist, not whether they are there.
_KNOWS_DEVICES = frozenset({"device", "mac", "tracker"})


@dataclass(frozen=True, slots=True)
class Connection:
    """One configuration entry of an integration, with the entities that tell whether it answers."""

    entry_id: str
    # The entities this integration can use, or all of them when it uses none.
    entities: tuple[str, ...] = ()
    # Among them, the trackers that list the clients of a network.
    trackers: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Contributor:
    """What tells whether one integration answers, read once from the registries."""

    connections: tuple[Connection, ...] = ()
    single_device: bool = False
    # Whether it reads on a schedule: a report that no longer comes is then a failure.
    polls: bool = False
    # The trackers of clients Home Assistant holds turned off.
    trackers_off: int = 0


class Failure(NamedTuple):
    """Why a connection fails, and since when its entities say so (None: they say nothing of it)."""

    reason: str
    since: float | None = None


# The answer for a connection Home Assistant is starting or stopping: neither well nor failing.
UNDECIDED = Failure("undecided")


def _manifest(hass: HomeAssistant, domain: str) -> tuple[str | None, str | None]:
    """The type and the class of reading an integration declares; nothing while it is not loaded."""
    try:
        integration = async_get_loaded_integration(hass, domain)
    except LoaderError:
        return None, None
    return integration.integration_type, integration.iot_class


def contributors(hass: HomeAssistant, rows: Iterable[Mapping[str, Any]]) -> dict[str, Contributor]:
    """What tells whether each integration of the catalogue answers, by domain.

    The registries are read once: the watch keeps the result until one of them changes.
    """
    wanted = {row["key"]: frozenset(row["provides"]) for row in rows if not row["native"] and row["key"] != LISTENER_SOURCE}
    entries: dict[str, list[str]] = {}
    for entry in hass.config_entries.async_entries():
        if entry.domain in wanted and configured_entry(entry):
            entries.setdefault(entry.domain, []).append(entry.entry_id)
    asked: dict[str, tuple[list[str], list[str], list[str]]] = {}
    trackers_off: dict[str, int] = {}
    for entity in er.async_get(hass).entities.values():
        if entity.platform not in wanted or listener_object(entity) is not None:
            continue
        tracker = entity.domain == "device_tracker" and follows_connection(entity, hass.states.get(entity.entity_id))
        if entity.disabled_by:
            trackers_off[entity.platform] = trackers_off.get(entity.platform, 0) + tracker
            continue
        if entity.config_entry_id is None:
            continue
        useful, trackers, others = asked.setdefault(entity.config_entry_id, ([], [], []))
        if tracker:
            trackers.append(entity.entity_id)
        elif entity_capability(entity, entity.platform, "tracker" in wanted[entity.platform]):
            useful.append(entity.entity_id)
        else:
            others.append(entity.entity_id)
    found = {}
    for domain, provides in wanted.items():
        kind, reading = _manifest(hass, domain)
        connections = []
        for entry_id in sorted(entries.get(domain, ())):
            useful, trackers, others = asked.get(entry_id, ([], [], []))
            connections.append(Connection(entry_id, tuple([*trackers, *useful] or others), tuple(trackers)))
        found[domain] = Contributor(tuple(connections), kind == "device" and provides <= _OF_ONE_DEVICE,
                                    bool(reading and reading.endswith("_polling")), trackers_off.get(domain, 0))
    return found


def connection_failure(hass: HomeAssistant, connection: Connection, polls: bool, now: float) -> Failure | None:
    """Why one connection fails now, or None: it answers, or nothing says that it does not.

    ``UNDECIDED`` for one that is starting, stopping or tried again: Home Assistant goes through
    those states at every new attempt, which is neither an answer nor another failure. An entity
    Home Assistant only brought back after a start (``restored``) says nothing of its integration.
    """
    entry = hass.config_entries.async_get_entry(connection.entry_id)
    if entry is None:
        return None
    if entry.state in _CHANGING:
        return UNDECIDED
    if entry.state in _FAILED:
        return Failure(SIGN_IN if _asks_to_sign_in(hass, entry) else SETUP)
    states = [state for entity_id in connection.entities
              if (state := hass.states.get(entity_id)) is not None and not state.attributes.get("restored")]
    if not states:
        return None
    if all(state.state == STATE_UNAVAILABLE for state in states):
        since = max(state.last_changed.timestamp() for state in states)
        return Failure(SIGN_IN if _asks_to_sign_in(hass, entry) else UNAVAILABLE, since)
    if polls and connection.trackers:
        # Some integrations keep their clients as they last read them: the time of the last
        # report then says that the router is no longer read.
        reported = [state.last_reported.timestamp() for entity_id in connection.trackers
                    if (state := hass.states.get(entity_id)) is not None and state.state != STATE_UNAVAILABLE]
        if reported and now - max(reported) > STALE_SECONDS:
            return Failure(STALE, max(reported))
    return None


def _asks_to_sign_in(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Whether Home Assistant is asking the user to sign in again for this connection."""
    return next(iter(entry.async_get_active_flows(hass, {SOURCE_REAUTH})), None) is not None


def silence_of(row: Mapping[str, Any], contributor: Contributor | None) -> str | None:
    """Why a source that is turned on and does not fail says nothing, or None when it does say something."""
    if row["native"]:
        return NOT_LOADED if row["state"] == "unavailable" else None
    if row["key"] == LISTENER_SOURCE:
        return None
    if contributor is not None and any(connection.trackers for connection in contributor.connections):
        # The clients a router lists are followed whether an equipment is linked to them or not.
        return None
    provides = frozenset(row["provides"])
    if contributor is not None and contributor.trackers_off and "tracker" in provides and provides <= _KNOWS_DEVICES:
        return TRACKERS_OFF
    return UNUSED if row["state"] == "available" else None


def failing_connections(hass: HomeAssistant, row: Mapping[str, Any], contributor: Contributor | None,
                        now: float) -> tuple[dict[str, Failure], int]:
    """The connections of a source that fail now or are undecided, by identifier, and how many it has.

    The connections of the Wi-Fi listeners are the listeners themselves: one that is offline or
    whose capture stopped fails. Home Assistant's own sources have none.
    """
    if row["key"] == LISTENER_SOURCE:
        listeners = row.get("listeners", ())
        return {item["id"]: Failure(LISTENER) for item in listeners
                if item["state"] in ("offline", "error")}, len(listeners)
    if row["key"] in NATIVE or contributor is None:
        return {}, 0
    return {connection.entry_id: failure for connection in contributor.connections
            if (failure := connection_failure(hass, connection, contributor.polls, now)) is not None}, len(contributor.connections)
