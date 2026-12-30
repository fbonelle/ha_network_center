"""Read configured connectivity sources without making network requests."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from typing import TYPE_CHECKING, Any
from uuid import UUID

from homeassistant.const import ATTR_DEVICE_CLASS

from ..connectors import CONNECTORS, connector
from ..const import DOMAIN
from ..model.freshness import observation_issue
from ..model.models import DEFAULT_CONNECTIVITY_MAX_AGE, Observation, Source
from .listeners import LISTENER_SOURCE, is_listener_tracker, listener_listens, tracker_is_current
from .measurements import connectivity
from .registry import follows_position

if TYPE_CHECKING:
    from homeassistant.core import State

    from ..model.models import Node
    from .provider_settings import SourceStates
    from .withdrawn import Withdrawal

# What the presence entity of an integration is by itself: the connectors say it, and MQTT is a protocol, not an integration of a brand.
CONNECTIVITY_PROVIDERS: dict[Any, Source] = {
    "mqtt": Source.MQTT, **{domain: found.presence for domain, found in CONNECTORS.items() if found.presence is not None}}


def is_monitor_status(entry: Any) -> bool:
    """Identify the status sensor of a supervision tool's monitor using registry metadata."""
    monitor = connector(entry.platform).monitor if entry else None
    return bool(monitor and entry.domain == "sensor" and entry.translation_key == monitor.status)


def monitor_host_binding(entry: Any, state_source: Any, mode: Any) -> bool:
    """Whether a record's presence entity is a monitor read as the equipment's host reachability.

    Supervision reads a native status sensor bound without a mode as an application service
    (see ``read_connectivity``): only a monitor explicitly read as host reachability times the
    equipment's link and names its address.
    """
    provider = state_source or CONNECTIVITY_PROVIDERS.get(entry.platform if entry else None)
    return is_monitor_status(entry) and provider == Source.KUMA and mode == "reachability"


def _monitor_answers(entry: Any, state: State) -> bool:
    """Whether a monitor says that its host answered."""
    monitor = connector(entry.platform).monitor
    return monitor is not None and monitor.states.get(state.state) is True


def max_age(node: Node, default: float = DEFAULT_CONNECTIVITY_MAX_AGE) -> float:
    """Age after which a connectivity reading of this equipment no longer counts."""
    return node.connectivity_max_age if node.connectivity_max_age is not None else default


def _scope(provider: Source, service: bool, observer_id: UUID | None, same_tree: bool) -> str | None:
    """What a reading speaks for: a ping, the path from its observer; a monitor, a host or a service; anything else, nothing more."""
    if provider == Source.PING_ENTITY:
        return "missing_observer" if observer_id is None else "declared_path" if same_tree else "no_declared_path"
    if provider == Source.KUMA:
        return "service" if service else "reachability"
    return None


def _read_connectivity_entity(entry: Any, state: State | None, states: SourceStates, provider: Source, now: float, age: float,
                              reported_at: float) -> tuple[str, bool | None, float]:
    """Read a connectivity entity, published on a schedule or on change: the quality, whether the equipment answers, and the moment it holds for.

    An integration that publishes on change writes "on" once, when the device connects:
    while the entity is available its state, whatever its age, is the current one.
    A local one turns the entity unavailable when it loses the device: a current
    absence, except just after a Home Assistant start, while devices reconnect. A cloud
    one also loses its entities with its service or the Internet access: unavailable
    then says nothing about the device.
    """
    push = push_class(states, entry.platform) if provider == Source.CONNECTIVITY_ENTITY and entry is not None else None
    reachable: bool | None
    if push == "local" and _is_connectivity(state) and state is not None and state.state == "unavailable":
        quality, reachable = _pushed_absence(state, now, age, getattr(states, "started_at", 0.0))
    else:
        status, quality = connectivity(state, now, float("inf") if push else age)
        reachable = status == "online" if quality == "observed" else None
    return quality, reachable, now if push and reachable is not None else reported_at


def _read_presence(entity_id: str, entry: Any, state: State | None, states: SourceStates, provider: Source, native_monitor: bool,
                   now: float, age: float) -> tuple[str, bool | None, float]:
    """What the presence entity says now, by the kind of its source: the quality, whether the equipment answers, and the moment it holds for.

    That moment is the last report of the entity, or now for a reading that holds now: the
    last will of an MQTT device, and what an integration that publishes on change keeps.
    """
    reported_at = state.last_reported.timestamp() if state is not None else now
    if entry and (entry.disabled_by or entry.platform in getattr(states, "disabled", ())):
        return "disabled", None, reported_at
    if provider == Source.MQTT and not _is_connectivity(state):
        quality, reachable = mqtt_presence(state, now, age, _broker_connected(states), getattr(states, "started_at", 0.0))
        # The broker holds the device's last will: while Home Assistant's client stays
        # connected, "unavailable" is a current fact, not an old reading.
        return quality, reachable, now if reachable is False else reported_at
    if entity_id.startswith("sensor."):
        if native_monitor and provider == Source.KUMA:
            return (*_monitor_connectivity(entry, state, now, age), reported_at)
        return "incompatible_source", None, reported_at
    return _read_connectivity_entity(entry, state, states, provider, now, age, reported_at)


def _last_checkin(node: Node, entry: Any, state: State | None, provider: Source, native_monitor: bool, service: bool,
                  quality: str, reachable: bool | None, observed_at: float) -> float | None:
    """When an intermittent equipment last checked in, as its source dates it; None when the reading tells no check-in.

    The moment its source last proved it there. A reading that holds now (an integration that
    publishes on change keeps "on" for as long as the device is connected) is a check-in of
    now. An MQTT device checks in with each message of the entity bound as its presence,
    whatever that entity is.
    """
    if not (node.sleepy and node.expected_checkin_interval and quality in ("observed", "stale") and state is not None):
        return None
    if (state.state == "on" and state.attributes.get(ATTR_DEVICE_CLASS) == "connectivity"
            or native_monitor and not service and _monitor_answers(entry, state)):
        return observed_at if reachable else state.last_reported.timestamp()
    if provider == Source.MQTT and not _is_connectivity(state) and reachable is not False:
        return state.last_reported.timestamp()
    return None


def read_connectivity(node: Node, states: SourceStates, entities: Any, observer_id: UUID | None, same_tree: bool, now: float,
                      default_max_age: float = DEFAULT_CONNECTIVITY_MAX_AGE) -> tuple[Observation | None, dict[str, Any]]:
    """Return usable evidence and a stable diagnostic for the selected entity."""
    age = max_age(node, default_max_age)
    if not node.state_entity:
        return None, {"quality": "not_configured"}

    entity_id = node.state_entity
    entry = entities.async_get(entity_id)
    provider = node.state_source or CONNECTIVITY_PROVIDERS.get(
        entry.platform if entry else None, Source.CONNECTIVITY_ENTITY,
    )
    native_monitor = is_monitor_status(entry)
    service = provider == Source.KUMA and (node.kuma_mode or ("service" if native_monitor else "reachability")) == "service"
    diagnostic: dict[str, Any] = {"provider": provider.value, "max_age": age}
    if (scope := _scope(provider, service, observer_id, same_tree)) is not None:
        diagnostic["scope"] = scope

    state = states.get(entity_id)
    quality, reachable, observed_at = _read_presence(entity_id, entry, state, states, provider, native_monitor, now, age)
    if (checked_in := _last_checkin(node, entry, state, provider, native_monitor, service, quality, reachable, observed_at)) is not None:
        diagnostic["last_checkin"] = checked_in
    diagnostic["quality"] = "service_down" if service and reachable is False else quality
    if quality == "stale" and state is not None:
        # Since when the source says nothing: it no longer moves until the next report.
        diagnostic["reported_at"] = state.last_reported.timestamp()
    if reachable is None or state is None or (service and not reachable):
        return None, diagnostic

    return Observation(
        entity_id, provider.value, node.node_id, provider, observed_at, observed_at + age,
        reachable, observer_node_id=observer_id if provider == Source.PING_ENTITY else None,
        entity_id=entity_id, service=service,
    ), diagnostic


def read_agent_ping(node: Node, said: Sequence[Mapping[str, Any]], answered_before: bool, now: float,
                    default_max_age: float = DEFAULT_CONNECTIVITY_MAX_AGE) -> tuple[Observation | None, dict[str, Any] | None]:
    """What the ping of the agents that follow an equipment proves: its host answers, or no longer does.

    It stands for the presence entity of a record that has none. A device that never answered
    a ping is not judged by it (``answered_before``): many are set not to answer. An agent that
    is away says nothing, and one that answers wins over another that gets no answer.
    """
    if node.state_entity or not said:
        return None, None
    age = max_age(node, default_max_age)
    fresh = [item for item in said if item["online"] and "at" in item and now - item["at"] < age]
    if not fresh:
        away = not any(item["online"] for item in said)
        return None, {"provider": "agent", "quality": "agent_offline", "agent": said[0]["agent"]} if away and answered_before else None
    latest = max(fresh, key=lambda item: (item["alive"], item["at"]))
    if not latest["alive"] and not answered_before:
        return None, None
    return Observation(f"agent:{latest['agent']}", "agent_ping", node.node_id, Source.CONNECTIVITY_ENTITY, latest["at"], latest["at"] + age,
                       latest["alive"]), {"provider": "agent", "quality": "observed", "agent": latest["agent"], "max_age": age}


def _pushed_absence(state: State, now: float, max_age: float, started_at: float | None) -> tuple[str, bool | None]:
    """Read an unavailable entity of a local integration that publishes on change.

    After a Home Assistant start (``started_at``, None until it has started) the entity is
    unavailable until the integration reaches its device again: that says nothing until the
    reading age has passed. Unavailable afterwards, the device is gone.
    """
    if state.attributes.get("restored"):
        return "restored", None
    if started_at is None or (state.last_changed.timestamp() < started_at and now - started_at < max_age):
        return "awaiting_announcement", None
    return "observed", False


def push_class(states: Any, platform: str) -> str | None:
    """``local`` or ``cloud`` when the platform publishes on change; readers without the check poll."""
    check = getattr(states, "push_class", None)
    return check(platform) if check is not None else None


def _is_connectivity(state: State | None) -> bool:
    return state is not None and state.domain == "binary_sensor" and state.attributes.get(ATTR_DEVICE_CLASS) == "connectivity"


def _broker_connected(states: Any) -> bool:
    """Whether Home Assistant's MQTT client is connected; readers without the check count as connected."""
    check = getattr(states, "mqtt_connected", None)
    return True if check is None else bool(check())


def mqtt_presence(state: State | None, now: float, max_age: float, connected: bool,
                  started_at: float | None = 0.0) -> tuple[str, bool | None]:
    """Read an MQTT device's own entity as host presence.

    A device that declares a last will turns its entities unavailable when it leaves the
    broker: that is a negative reading as long as Home Assistant's own client is connected.
    A recent message (within the reading age) proves the device is connected. An old
    value without news says nothing, nor does anything while the client is disconnected,
    so a broker outage never reads as every MQTT device going offline.

    After a Home Assistant start (``started_at``, None until it has started) an entity is
    unavailable until its device announces itself again, which a device without a retained
    availability message does only at its next message: that first unavailability says
    nothing until the reading age has passed. One that becomes unavailable afterwards is
    the device's last will, a current absence.
    """
    if state is None:
        return "missing", None
    if not connected:
        return "broker_disconnected", None
    if state.attributes.get("restored"):
        return "restored", None
    if state.state == "unavailable":
        if started_at is None or (state.last_changed.timestamp() < started_at and now - started_at < max_age):
            return "awaiting_announcement", None
        return "observed", False
    age = now - state.last_reported.timestamp()
    if age < 0:
        return "timestamp_ahead", None
    if age >= max_age:
        return "stale", None
    return "observed", True


def _monitor_connectivity(entry: Any, state: State | None, now: float, max_age: float) -> tuple[str, bool | None]:
    """What the status sensor of a monitor says, in the words its connector gives."""
    if (issue := observation_issue(state, now, max_age)) or state is None:
        return issue or "missing", None
    if state.attributes.get(ATTR_DEVICE_CLASS) != "enum" or (monitor := connector(entry.platform).monitor) is None:
        return "incompatible_source", None
    said = monitor.states.get(state.state, "invalid_value")
    return ("observed", said) if isinstance(said, bool) else (said, None)


def read_services(node: Node, states: SourceStates, entities: Any, now: float,
                  default_max_age: float = DEFAULT_CONNECTIVITY_MAX_AGE) -> list[dict[str, Any]]:
    """Read each configured application monitor independently of host health."""
    services = []
    for entity_id in node.service_entities:
        entry = entities.async_get(entity_id)
        state = states.get(entity_id)
        if entry is None and state is None:
            quality = "missing"
        elif not is_monitor_status(entry):
            quality = "incompatible_source"
        elif entry.disabled_by or entry.platform in getattr(states, "disabled", ()):
            quality = "disabled"
        else:
            quality, reachable = _monitor_connectivity(entry, state, now, max_age(node, default_max_age))
            if reachable is not None:
                quality = "online" if reachable else "service_down"
        services.append({"entity_id": entity_id, "name": state.name if state else entity_id, "quality": quality})
    return services


# Why nothing is known of an equipment, from the quality of its presence source.
SILENT_CAUSES = {"stale": "stale", "unavailable": "unavailable", "missing": "unavailable", "restored": "unavailable",
                 "disabled": "disabled", "awaiting_announcement": "starting", "broker_disconnected": "broker",
                 "not_configured": "none", "away": "away", "agent_offline": "agent"}


def silence(diagnostic: Mapping[str, Any]) -> dict[str, Any]:
    """What an equipment without a known state lacks: the cause, its source, and since when a stale source is silent.

    An equipment known through its trackers alone also says when one last saw it (``seen_at``).
    """
    cause = SILENT_CAUSES.get(str(diagnostic.get("quality")), "other")
    found: dict[str, Any] = {"cause": cause}
    if diagnostic.get("provider") and cause != "none":
        found["provider"] = diagnostic["provider"]
    if cause == "agent" and diagnostic.get("agent"):
        # The agent by the name the panel gives it among the sources: its own failure explains the silence.
        found["source"] = f"agent:{diagnostic['agent']}"
    if cause == "stale" and diagnostic.get("reported_at") is not None:
        found["since"] = diagnostic["reported_at"]
    if diagnostic.get("seen_at") is not None:
        found["seen_at"] = diagnostic["seen_at"]
    return found


# When the trackers of an equipment disagree, the most direct one decides: the router that
# serves the client, then a scan of the network, then a position (a phone's GPS).
TRACKER_RANK = {"router": 0, "scan": 1, "gps": 2}
# The kinds that list the clients they see: two routers, or two scans, each see their own part of
# the network, so one that does not see the equipment says nothing against one that sees it. Two
# positions are statements about one place, where the most recent is right.
LISTING_KINDS = frozenset({"router", "scan"})


def _tracker_kind(entry: Any, state: State | None) -> str | None:
    """``router``, ``scan`` or ``gps``; None for a tracker that says nothing of the network (Bluetooth).

    A Wi-Fi listener's tracker ranks as a scan: it hears a client only while the client
    transmits, so a device asleep reads away from it while its router still lists it.
    """
    if connector(entry.platform).tracker.scan or is_listener_tracker(entry):
        return "scan"
    if follows_position(entry, state) or entry.platform == "mobile_app":
        return "gps"
    source_type = state.attributes.get("source_type") if state is not None else None
    return "router" if source_type in ("router", None) else None


def read_trackers(node: Node, states: SourceStates, entities: Any, now: float, attached: Collection[str] = (),
                  agents: Collection[dict[str, Any]] = ()) -> tuple[Observation | None, list[dict[str, Any]]]:
    """Read presence from every tracker attached to the record, as weak evidence.

    The tracker adopted with the record's device counts while it still belongs to that
    device. For a record without a presence entity of its own, the declared router tracker
    and the trackers of its attached reports (``attached``, as the last address reading
    found them) count too, and so does what each agent says of its addresses (``agents``, read as
    a scan of the network: see ``agents/findings.py``). A tracker read within the record's reading age counts; a stale,
    unavailable or disabled one counts neither way. A Wi-Fi listener's tracker that says
    home counts whatever its age while its listener listens (``current``): the listener
    publishes on change only. Among those that count the most direct kind
    decides (``TRACKER_RANK``), even when it says absent. Between two routers or two scans,
    one that sees the equipment decides over one that does not (``LISTING_KINDS``), then the
    most recent; between two positions, the most recent. A tracker its integration took out
    while the equipment is away (``SourceStates.withdrawn``) reads as one its router no longer
    lists. Returns the decision and each tracker read, the one that decides marked.
    """
    withdrawn: Mapping[str, Withdrawal] = getattr(getattr(states, "withdrawn", None), "trackers", {})
    candidates: dict[str, str | None] = {}
    if node.inventory_tracker and node.device_id:
        candidates[node.inventory_tracker] = node.device_id
    if not node.state_entity:
        for tracker in (node.router_tracker, *attached):
            if tracker:
                # Declared or attached, the tracker counts whichever device it belongs to.
                candidates[tracker] = None
    listed: list[dict[str, Any]] = []
    for tracker, device_id in candidates.items():
        entry = entities.async_get(tracker)
        if entry is None and (taken := withdrawn.get(tracker)):
            listed.append({"entity_id": tracker, "integration": taken.platform, "kind": "router", **_taken_out(taken, states, now, node.network_max_age)})
            continue
        if not entry or entry.platform == DOMAIN or (device_id is not None and entry.device_id != device_id):
            continue
        state = states.get(tracker)
        if (kind := _tracker_kind(entry, state)) is None:
            continue
        item: dict[str, Any] = {"entity_id": tracker, "kind": kind}
        disabled = getattr(states, "disabled", ())
        if entry.disabled_by or entry.platform in disabled or (LISTENER_SOURCE in disabled and is_listener_tracker(entry)):
            item["quality"] = "disabled"
        elif (is_listener_tracker(entry) and state is not None and state.state not in ("unknown", "unavailable")
              and not listener_listens(entry, states, entities)):
            # Its listener is idle or its capture stopped: what the tracker still says, present or
            # away, was not heard now, and counts neither way.
            item["quality"] = "listener_idle"
        elif tracker_is_current(entry, state, states, entities):
            # A listener says so once, when the client joins: it holds while the listener listens.
            item["quality"], item["current"] = "observed", True
        else:
            item["quality"] = observation_issue(state, now, node.network_max_age) or "observed"
            if (item["quality"] == "restored" and kind == "router"
                    and lists_clients(states, entry.config_entry_id, now, node.network_max_age)):
                # Some routers name only the clients they see: after a Home Assistant start, an absent one
                # has no tracker any more although the router answers and lists the others.
                item["quality"], item["gone"] = "unlisted", True
            elif item["quality"] == "stale" and is_listener_tracker(entry) and state is not None and state.state == "not_home":
                # Its listener listens, and told once that the client left.
                item["gone"] = True
        if state is not None and item["quality"] not in ("missing", "disabled"):
            item["at"] = state.last_reported.timestamp()
        if item["quality"] == "observed" and state is not None:
            item["home"] = state.state == "home"
        listed.append(item)
    if not node.state_entity:
        listed.extend(agents)
    counted = [item for item in listed if "home" in item]
    if not counted:
        return None, listed

    def moment(item: Mapping[str, Any]) -> float:
        """When the tracker's statement holds: now for one that is current, else its last report."""
        return now if item.get("current") else item["at"]

    def order(item: Mapping[str, Any]) -> tuple[int, bool, float]:
        """The most direct kind, then a tracker that sees the equipment, then the most recent."""
        return TRACKER_RANK[item["kind"]], item["kind"] in LISTING_KINDS and not item["home"], -moment(item)

    chosen = min(counted, key=order)
    chosen["decides"] = True
    seen = moment(chosen)
    return Observation(chosen.get("entity_id") or f"agent:{chosen['agent']}", "registry_tracker", node.node_id, Source.DEVICE,
                       seen, seen + node.network_max_age, chosen["home"], entity_id=chosen.get("entity_id")), listed


def _taken_out(taken: Withdrawal, states: SourceStates, now: float, max_age: float) -> dict[str, Any]:
    """What a tracker its integration took out says: that the equipment left, while that integration lists the others."""
    if taken.platform in getattr(states, "disabled", ()):
        return {"quality": "disabled"}
    if lists_clients(states, taken.entry_id, now, max_age):
        return {"quality": "unlisted", "gone": True}
    return {"quality": "unavailable"}


def lists_clients(states: SourceStates, entry_id: str | None, now: float, max_age: float) -> bool:
    """Whether an integration names now the clients it sees (see ``SourceStates.lists_clients``)."""
    asked = getattr(states, "lists_clients", None)
    return bool(asked and entry_id and asked(entry_id, now, max_age))


def tracker_silence(listed: Collection[Mapping[str, Any]], started_at: float | None = 0.0) -> dict[str, Any] | None:
    """Why the trackers of a record without a presence entity leave it without news, as a connectivity diagnostic.

    A tracker that decides and says away is weak evidence: the record stays without news,
    and the reason is that its tracker reports it absent, not that nothing is configured.
    The same reason holds when no tracker counts and every tracker of the most direct kind
    says that the equipment left (``gone``): its router answers and no longer lists it, or a
    listening Wi-Fi listener heard it leave. One that is silent for another reason leaves the
    question open. ``started_at`` is when Home Assistant finished starting: a report older than
    that is one it brought back, whose time says nothing of the equipment.
    """
    if any(item.get("decides") and item.get("home") is False for item in listed):
        return {"provider": "tracker", "quality": "away"}
    if not listed or any("home" in item for item in listed):
        return None
    asked = [item for item in listed if item["quality"] != "disabled"]
    direct = min((TRACKER_RANK[item["kind"]] for item in asked), default=None)
    if asked and all(item.get("gone") for item in asked if TRACKER_RANK[item["kind"]] == direct):
        return {"provider": "tracker", "quality": "away"}
    qualities = {item["quality"] for item in listed}
    if qualities <= {"agent_offline", "disabled"} and "agent_offline" in qualities:
        # Known through agents alone, and none of them is there to say anything.
        latest = max((item for item in listed if item["quality"] == "agent_offline"), key=lambda item: item["at"])
        return {"provider": "agent", "quality": "agent_offline", "agent": latest["agent"]}
    quality = "stale" if "stale" in qualities else "disabled" if qualities == {"disabled"} else "unavailable"
    found: dict[str, Any] = {"provider": "tracker", "quality": quality}
    if quality == "stale":
        reported = max(item["at"] for item in listed if item["quality"] == "stale")
        if started_at is not None and reported > started_at:
            found["reported_at"] = reported
    return found
