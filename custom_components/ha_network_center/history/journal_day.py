"""Assemble one Journal day, or the last 24 hours of one equipment, from what is recorded.

Sources, none of them written for the Journal itself: the incident journal, the Recorder
history of the equipment status sensors, of the Internet sensor and of the maintenance
switches, and the network changes event entity. The rules keep one line per fact:

* ``unknown`` and ``unavailable`` are gaps of information, never events: X → unknown → X
  produces nothing, and Home Assistant starts become one system line per day.
* A fault owns the offline transition of its cause and the unreachable transitions below
  it; a return after a long absence becomes a note on the return line, a sent absence
  alert a note on the fault line.
* The day opens with what was already open at its start (faults, maintenance, devices
  switched off on purpose) and ends with a sentence when nothing else happened.
* Routine is grouped and marked: the sleeps of intermittent equipment fit on one line per
  device, and a device that changes state many times fits on one line.
* The failure of an information source and its end make one line, told at the moment it began.
* A client that keeps changing access point or band has one line that holds its changes
  (``gather_roaming``), for a browser that has words for it.

The assembly is a pure function of its inputs, so it is tested without Home Assistant;
``read_day`` reads the Recorder in its executor.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from ..storage.run_log import MECHANISMS

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

GAPS = frozenset({"unknown", "unavailable"})
# Statuses that other lines already tell: maintenance comes from its switches and an
# intentional power off from its declaration.
TOLD_ELSEWHERE = frozenset({"maintenance", "powered_off"})
# A fault owns the transitions of its members from this long before it opened (the grace
# period plus a margin) to this long after it was resolved.
OWNERSHIP_LEAD_SECONDS = 180
OWNERSHIP_TAIL_SECONDS = 300
# A state that changes within this long of a setting of the same equipment follows that setting:
# its intervention line tells it, and it is neither a departure nor a return.
SETTING_WINDOW_SECONDS = 30
# An absence alert is the note of the fault nearest to it, within the longest failure grace an administrator may set.
NEAREST_FAULT_SECONDS = 3600
# A device that changes state this many times in the window fits on one routine line: the
# default of the threshold an administrator may change (Configuration › Thresholds).
FLAPPING_TRANSITIONS = 6
# What a client does by moving around the house, and from how many on one day they fit on one line.
ROAMING_KINDS = frozenset({"ap_changed", "ap_named_changed", "band_changed"})
ROAMING_LINES = 3
# Kinds of the event entity, by Journal family.
EVENT_FAMILIES = {
    "device_discovered": "discovery", "source_discovered": "discovery",
    "review_confirmed": "discovery", "review_rejected": "discovery", "review_cleared": "discovery",
    "ip_changed": "wifi", "identity_updated": "wifi", "announced_name_changed": "wifi", "bssid_learned": "wifi", "access_point_identified": "wifi", "ap_changed": "wifi", "band_changed": "wifi", "medium_changed": "wifi",
    "ap_named_changed": "wifi", "clients_reassigned": "wifi", "clients_reassigned_ended": "wifi",
    "radio_channel_changed": "wifi", "network_security_changed": "wifi", "uplink_lost": "wifi", "uplink_restored": "wifi",
    "recurring_latency": "trends", "recurring_wan": "trends", "recurring_lan": "trends", "recurring_degraded": "trends",
    "infra_gateway": "trends", "infra_gateway_mac": "trends", "infra_dhcp_server": "trends", "infra_new_radio": "wifi",
    "equipment_added": "interventions", "equipment_removed": "interventions", "equipment_moved": "interventions",
    "tracking_changed": "interventions", "equipment_merged": "interventions", "mac_replaced": "interventions", "topology_imported": "interventions",
    "switched_off": "interventions", "switched_off_withdrawn": "interventions", "switched_off_ended": "interventions",
    "setting_applied": "interventions", "alert_rule_removed": "interventions", "entities_withdrawn": "interventions",
    "device_relinked": "interventions", "source_relinked": "interventions", "source_lost": "interventions",
    "absence_alert": "faults", "absence_recovered": "faults", "returned": "availability",
    "settings_changed": "system", "discovery_run": "system", "discovery_failed": "system",
    "interrogation_requested": "system", "source_failed": "system", "source_recovered": "system",
}
FAMILIES = ("faults", "availability", "internet", "interventions", "wifi", "discovery", "trends", "system")


@dataclass
class DayInputs:
    """Everything one day is assembled from, already read."""

    start: float
    end: float
    names: Mapping[str, str]
    supervised: frozenset[str]
    intermittent: frozenset[str]
    status: Mapping[str, list[tuple[float, str]]]
    wan: list[tuple[float, str]] = field(default_factory=list)
    maintenance: Mapping[str, list[tuple[float, str]]] = field(default_factory=dict)
    events: Sequence[tuple[float, str, Mapping[str, Any]]] = field(default_factory=list)
    incidents: Sequence[Mapping[str, Any]] = field(default_factory=list)
    switched_off: Mapping[str, float] = field(default_factory=dict)
    node: str | None = None
    flapping: int = FLAPPING_TRANSITIONS
    # The bursts of the sources, in progress or recently ended (``AttachmentTracker.journal``).
    bursts: Sequence[Mapping[str, Any]] = field(default_factory=list)
    # The moment the day is read: a burst still in progress is counted as of then.
    now: float | None = None
    # The automatic passes of the day, per mechanism (``RunLog.day``): one routine line each.
    runs: Mapping[str, Mapping[str, float]] = field(default_factory=dict)
    # The changes of channel counted per radio on the local days of the period (``RadioChangeTracker.unsettled``),
    # and from how many that did not hold on one day a radio has its line.
    radio_moves: Sequence[Mapping[str, Any]] = field(default_factory=list)
    unsettled: int = FLAPPING_TRANSITIONS


def _known(rows: Iterable[tuple[float, str]], start: float) -> tuple[str | None, list[tuple[float, str]]]:
    """The state at the start and the later changes, gaps and statuses told elsewhere removed."""
    before: str | None = None
    changes: list[tuple[float, str]] = []
    current: str | None = None
    for stamp, state in rows:
        if state in GAPS or state in TOLD_ELSEWHERE:
            continue
        if stamp <= start:
            before = current = state
            continue
        if current is None:
            current = state
            continue
        if state != current:
            changes.append((stamp, state))
            current = state
    return before, changes


def _instant(value: Any, default: float) -> float:
    """A recorded time as seconds: the event entity writes ISO text, older payloads a number."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value).timestamp()
        except ValueError:
            return default
    return default


def _entry(at: float, family: str, kind: str, node: str | None, name: str, **detail: Any) -> dict[str, Any]:
    return {"id": f"{kind}:{node or '-'}:{int(at * 1000)}", "at": at, "family": family, "kind": kind,
            "node_id": node, "name": name, "detail": {k: v for k, v in detail.items() if v is not None},
            "routine": False}


def _incidents(inputs: DayInputs) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[tuple[set[str], float, float]]]:
    """Fault lines, faults open at the start, and the windows in which faults own transitions."""
    entries: list[dict[str, Any]] = []
    context: list[dict[str, Any]] = []
    owned: list[tuple[set[str], float, float]] = []
    for incident in inputs.incidents:
        cause = str(incident["cause"])
        members = {cause, *(str(item) for item in incident.get("affected", ()))}
        opened, resolved = float(incident["opened_at"]), incident.get("resolved_at")
        if opened >= inputs.end or (resolved is not None and resolved <= inputs.start):
            continue
        owned.append((members, opened - OWNERSHIP_LEAD_SECONDS, (resolved or inputs.end) + OWNERSHIP_TAIL_SECONDS))
        below = sorted(inputs.names.get(item, "") for item in members - {cause} if item in inputs.names)
        name = inputs.names.get(cause, "")
        if opened < inputs.start:
            if resolved is None:
                context.append({"kind": "fault", "node_id": cause, "name": name, "since": opened,
                                "severity": incident.get("severity"), "affected": below})
            else:
                entries.append(_entry(float(resolved), "faults", "fault_resolved", cause, name, since=opened,
                                      duration=float(resolved) - opened, resolution=incident.get("resolution")))
            continue
        entries.append(_entry(opened, "faults", "fault", cause, name, severity=incident.get("severity"),
                              until=resolved, duration=(float(resolved) - opened) if resolved else None,
                              resolution=incident.get("resolution"), affected=below or None))
    return entries, context, owned


def _owned(owned: list[tuple[set[str], float, float]], node: str, stamp: float) -> bool:
    return any(node in members and first <= stamp <= last for members, first, last in owned)


def _settings(inputs: DayInputs) -> list[tuple[str, float]]:
    """The equipment whose state a setting changed, with the moment of each."""
    return [(str(attributes.get("node_id")), _instant(attributes.get("occurred_at"), stamp))
            for stamp, _state, attributes in inputs.events if attributes.get("event_type") == "setting_applied"]


def _availability(inputs: DayInputs, owned: list[tuple[set[str], float, float]]) -> tuple[list[dict[str, Any]], dict[str, str | None]]:
    """Status lines per equipment, and the state each one had at the start."""
    entries: list[dict[str, Any]] = []
    at_start: dict[str, str | None] = {}
    settings = _settings(inputs)
    for node, rows in inputs.status.items():
        name = inputs.names.get(node, "")
        before, changes = _known(sorted(rows), inputs.start)
        at_start[node] = before
        # Transitions a fault already tells are left to its line.
        kept: list[tuple[float, str, str | None]] = []
        previous = before
        for stamp, state in changes:
            by_setting = any(item == node and abs(stamp - at) <= SETTING_WINDOW_SECONDS for item, at in settings)
            if not by_setting and not (_owned(owned, node, stamp) and (state in ("offline", "unreachable") or previous in ("offline", "unreachable"))):
                kept.append((stamp, state, previous))
            previous = state
        if not kept:
            continue
        sleeps = [item for item in kept if item[1] == "sleeping"]
        if node in inputs.intermittent and sleeps:
            line = _entry(sleeps[0][0], "availability", "sleeps", node, name, count=len(sleeps), first=sleeps[0][0],
                          last=sleeps[-1][0])
            line["routine"] = True
            entries.append(line)
            kept = [item for item in kept if item[1] != "sleeping" and item[2] != "sleeping"]
        if len(kept) >= inputs.flapping:
            line = _entry(kept[0][0], "availability", "flapping", node, name, count=len(kept), first=kept[0][0],
                          last=kept[-1][0])
            line["routine"] = True
            entries.append(line)
            continue
        # A departure and its return the same day make one line with its duration.
        index = 0
        while index < len(kept):
            stamp, state, previous = kept[index]
            following = kept[index + 1] if index + 1 < len(kept) else None
            if state in ("offline", "unreachable", "sleeping"):
                back = following[0] if following and following[1] == "online" else None
                entries.append(_entry(stamp, "availability", state, node, name, until=back,
                                      duration=(back - stamp) if back else None))
                index += 2 if back else 1
                continue
            if state == "online" and previous in ("offline", "unreachable", "sleeping"):
                entries.append(_entry(stamp, "availability", "online", node, name, after=previous))
            index += 1
    return entries, at_start


def _internet(inputs: DayInputs) -> tuple[list[dict[str, Any]], str | None]:
    before, changes = _known(sorted(inputs.wan), inputs.start)
    entries: list[dict[str, Any]] = []
    previous = before
    for index, (stamp, state) in enumerate(changes):
        if state in ("offline", "degraded"):
            # Each line lasts until the access takes another state: an outage that follows a degraded access ends
            # the degraded line, so that the two never count the same minutes.
            back = changes[index + 1][0] if index + 1 < len(changes) else None
            entries.append(_entry(stamp, "internet", "internet_down" if state == "offline" else "internet_degraded", None, "",
                                  until=back, duration=(back - stamp) if back else None))
        elif state == "online" and previous in ("offline", "degraded") and not entries:
            # Back after a loss that began before the day.
            entries.append(_entry(stamp, "internet", "internet_back", None, ""))
        previous = state
    return entries, before


def _maintenance(inputs: DayInputs) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    entries: list[dict[str, Any]] = []
    context: list[dict[str, Any]] = []
    for node, rows in inputs.maintenance.items():
        name = inputs.names.get(node, "") if node != "network" else ""
        subject = None if node == "network" else node
        before, changes = _known(sorted(rows), inputs.start)
        if before == "on":
            context.append({"kind": "maintenance", "node_id": subject, "name": name})
        for index, (stamp, state) in enumerate(changes):
            if state == "on":
                end = next((when for when, later in changes[index + 1:] if later == "off"), None)
                entries.append(_entry(stamp, "interventions", "maintenance", subject, name, until=end,
                                      duration=(end - stamp) if end else None))
            elif state == "off" and (index == 0 and before == "on"):
                entries.append(_entry(stamp, "interventions", "maintenance_ended", subject, name))
    return entries, context


def _fault_of(entries: Iterable[dict[str, Any]], node: Any, at: float) -> dict[str, Any] | None:
    """The fault line of an equipment an absence alert belongs to: the fault of that moment, not the first of the day.

    An alert may leave a little before its fault opens (the absence is counted during the grace of the
    failure) or be recorded a little after it closed: the nearest fault is taken, within the longest grace.
    """
    best: tuple[float, dict[str, Any]] | None = None
    for item in entries:
        if item["family"] != "faults" or item["node_id"] != node:
            continue
        detail = item["detail"]
        if item["kind"] == "fault_resolved":
            first, last = float(detail.get("since", item["at"])), float(item["at"])
        else:
            first, last = float(item["at"]), float(detail["until"]) if detail.get("until") is not None else float("inf")
        distance = first - at if at < first else at - last if at > last else 0.0
        if distance <= NEAREST_FAULT_SECONDS and (best is None or distance < best[0]):
            best = (distance, item)
    return best[1] if best is not None else None


def _events(inputs: DayInputs, entries: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[float], int]:
    """Recorded changes, each once, the Home Assistant starts seen in the event entity, and the malformed changes."""
    lines: list[dict[str, Any]] = []
    starts: list[float] = []
    malformed = 0
    seen: set[str] = set()
    previous: str | None = None
    for stamp, state, attributes in sorted(inputs.events, key=lambda row: row[0]):
        if stamp <= inputs.start or stamp >= inputs.end:
            previous = state
            continue
        # A start writes the entity again: as unknown, or, in some recorded histories, as a copy of its last change.
        if state in GAPS or state == previous:
            starts.append(stamp)
            previous = state
            continue
        previous = state
        kind = attributes.get("event_type")
        # A timestamped change without its kind or subject cannot be told; the day says it is incomplete.
        if (not isinstance(kind, str) or not kind or not attributes.get("equipment_key")
                or not isinstance(attributes.get("equipment_name"), str)):
            malformed += 1
            continue
        change = str(attributes.get("change_id") or state)
        if kind not in EVENT_FAMILIES or change in seen:
            continue
        seen.add(change)
        node = attributes.get("node_id")
        at = _instant(attributes.get("occurred_at"), stamp)
        if kind == "returned":
            # The long absence (a day or more) becomes a note on the return line, when the day shows one.
            line = next((item for item in entries if item["kind"] == "online" and item["node_id"] == node
                         and abs(item["at"] - at) <= 600), None)
            if line is not None:
                line["detail"]["long_absence"] = True
                continue
        if kind == "setting_applied":
            # A fault this setting opened says so; the intervention line stays, it is what happened.
            for item in entries:
                if item["kind"] == "fault" and item["node_id"] == node and abs(item["at"] - at) <= SETTING_WINDOW_SECONDS:
                    item["detail"]["after_setting"] = True
        if kind == "absence_alert":
            fault = _fault_of(entries, node, at)
            if fault is not None:
                fault["detail"]["absence_alert"] = at
                continue
        lines.append(_entry(at, EVENT_FAMILIES[kind], kind, node, str(attributes.get("equipment_name", "")),
                            key=attributes.get("equipment_key"), before=attributes.get("before"),
                            after=attributes.get("after"), sources=attributes.get("sources") or None,
                            flags=attributes.get("flags") or None, field=attributes.get("field") or None,
                            count=attributes.get("count") or None, **_facts(inputs, kind, attributes.get("facts"))))
    lines = _source_failures(lines, inputs.start)
    # The history of one equipment keeps its own lines: a grouped line names no single equipment.
    return (lines if inputs.node is not None else _grouped_discoveries(lines)), starts, malformed


def _source_failures(lines: list[dict[str, Any]], start: float) -> list[dict[str, Any]]:
    """One line per failure of an information source, at the moment it began, with its duration once it is over.

    A failure is recorded once it has lasted, and its end when the source answers: two records of one
    fact, sometimes seconds apart. The end alone stays a line when the failure was told another day.
    """
    failing: dict[str, dict[str, Any]] = {}
    kept: list[dict[str, Any]] = []
    for line in lines:
        key, detail = str(line["detail"].get("key")), line["detail"]
        if line["kind"] == "source_failed":
            failing[key] = line
            _began(line, detail.pop("since", None), start)
        elif line["kind"] == "source_recovered" and (failed := failing.pop(key, None)) is not None:
            began = detail.get("since")
            # A failure an earlier version recorded does not say when it began: its end does.
            _began(failed, began, start)
            failed["detail"].update(until=line["at"], duration=line["at"] - _instant(began, failed["at"]))
            continue
        kept.append(line)
    return kept


def _began(line: dict[str, Any], since: Any, start: float) -> None:
    """Tell a failure at the moment it began; one that began before the day keeps its place in it, and says since when."""
    if not isinstance(since, (int, float)) or isinstance(since, bool) or since > line["at"]:
        return
    if since >= start:
        line["at"] = float(since)
    else:
        line["detail"]["since"] = float(since)


# Changes told one by one that a single reading can make for many equipment at once: such a
# reading becomes one line that counts them and names each, still reachable through its link.
GROUPED_KINDS = {"device_discovered": "devices_discovered", "identity_updated": "identities_updated",
                 "announced_name_changed": "announced_names_changed"}


def _grouped_discoveries(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One line for the devices a single scan discovered together, and one for the identities or announced names a reading changed."""
    batches: dict[tuple[str, float], list[dict[str, Any]]] = {}
    for line in lines:
        if line["kind"] in GROUPED_KINDS:
            batches.setdefault((line["kind"], line["at"]), []).append(line)
    grouped = {batch: found for batch, found in batches.items() if len(found) > 1}
    if not grouped:
        return lines
    kept = [line for line in lines if (line["kind"], line["at"]) not in grouped]
    for (kind, at), found in grouped.items():
        found.sort(key=lambda line: (line["name"].casefold(), line["id"]))
        sources = sorted({source for line in found for source in line["detail"].get("sources", ())})
        items = []
        for line in found:
            item = {"key": line["detail"].get("key"), "name": line["name"], "node_id": line["node_id"]}
            # An identity keeps what it was and what it became, for the tooltip of its name.
            item.update({field: line["detail"][field] for field in ("before", "after") if line["detail"].get(field)})
            items.append(item)
        kept.append(_entry(at, EVENT_FAMILIES[kind], GROUPED_KINDS[kind], None, "", count=len(found),
                           sources=sources or None, items=items))
    return kept


# What each kind of change may add to its line, by name: nothing else of a recorded payload is read.
FACTS = {"clients_reassigned_ended": ("started", "returned", "moved"), "setting_applied": ("setting", "status"),
         "alert_rule_removed": ("scope",), "entities_withdrawn": ("entities",), "device_relinked": ("address",),
         "source_relinked": ("fields",), "source_lost": ("fields",), "settings_changed": ("settings",),
         "discovery_run": ("found",), "discovery_failed": ("mechanism", "stage", "automatic"),
         "interrogation_requested": ("probes",),
         "source_failed": ("reason", "failing", "total", "since"), "source_recovered": ("since",),
         "radio_channel_changed": ("band_ghz", "index", "others"), "network_security_changed": ("ssid", "others"),
         "uplink_restored": ("since",),
         "equipment_removed": ("branch",)}


def _still(inputs: DayInputs, burst: Mapping[str, Any]) -> int:
    """How many clients a burst still holds: counted now when the day shown is the present, else at its end."""
    if inputs.now is not None and inputs.now < inputs.end and burst.get("ended") is None:
        return int(burst.get("remaining", 0))
    return _held(burst, inputs.end)


def _held(burst: Mapping[str, Any], at: float) -> int:
    """How many clients a burst held at a moment: all of them but those that had left by then."""
    return max(int(burst.get("total", 0)) - sum(1 for when in burst.get("left", ()) if when <= at), 0)


def _facts(inputs: DayInputs, kind: str, facts: Any) -> dict[str, Any]:
    """The facts of one change, and for the start of a burst whether it is still in progress."""
    if not isinstance(facts, Mapping):
        return {}
    found = {name: facts[name] for name in FACTS.get(kind, ()) if facts.get(name) is not None}
    if kind == "clients_reassigned":
        burst = next((item for item in inputs.bursts if item.get("id") == facts.get("burst")), None)
        horizon = inputs.end if inputs.now is None else min(inputs.end, inputs.now)
        if burst is not None and (burst.get("ended") is None or burst["ended"] > horizon):
            # Still in progress at the end of the day shown, or now: the line says how many clients remain.
            found.update(open=True, remaining=_still(inputs, burst))
    return found


def _bursts(inputs: DayInputs) -> list[dict[str, Any]]:
    """The bursts already in progress when the day began.

    One that ended during the day gives the clients it held as the day began; one that is still in
    progress, those it holds now, or held at the end of the day.
    """
    horizon = inputs.end if inputs.now is None else min(inputs.end, inputs.now)
    context = []
    for burst in inputs.bursts:
        started, ended = burst.get("started", inputs.end), burst.get("ended")
        if started >= inputs.start or (ended is not None and ended <= inputs.start):
            continue
        remaining = (_still(inputs, burst) if ended is None or ended > horizon
                     else _held(burst, inputs.start))
        context.append({"kind": "clients_reassigned", "node_id": burst.get("source"),
                        "name": inputs.names.get(str(burst.get("source")), ""), "since": started,
                        "field": burst.get("field"), "after": burst.get("after"), "count": burst.get("total"),
                        "remaining": remaining})
    return context


def assemble_day(inputs: DayInputs) -> dict[str, Any]:
    """The Journal of one period: its context, its lines newest first, and its summary."""
    faults, context, owned = _incidents(inputs)
    availability, at_start = _availability(inputs, owned)
    internet, wan_at_start = _internet(inputs)
    maintenance, maintained = _maintenance(inputs)
    entries = [*faults, *availability, *internet, *maintenance]
    events, starts, malformed = _events(inputs, entries)
    entries.extend(events)
    if starts:
        line = _entry(starts[0], "system", "ha_started", None, "", count=len(starts), first=starts[0], last=starts[-1])
        entries.append(line)
    entries.extend(_runs(inputs))
    entries.extend(_unsettled_radios(inputs))
    context.extend(maintained)
    context.extend(_bursts(inputs))
    context.extend({"kind": "switched_off", "node_id": node, "name": inputs.names.get(node, ""), "since": since}
                   for node, since in inputs.switched_off.items() if since < inputs.start)
    if inputs.node is not None:
        def concerns(item: Mapping[str, Any]) -> bool:
            return item.get("node_id") == inputs.node or (item.get("node_id") is None and item.get("kind") in (
                "internet_down", "internet_degraded", "internet_back", "maintenance", "maintenance_ended", "ha_started"))
        members = {item["id"] for item in faults if inputs.node in _fault_members(inputs, item)}
        entries = [item for item in entries if concerns(item) or item["id"] in members]
        context = [item for item in context if item.get("node_id") in (inputs.node, None)]
    entries.sort(key=lambda item: item["at"], reverse=True)
    counts = {family: sum(1 for item in entries if item["family"] == family and not item["routine"]) for family in FAMILIES}
    counts["routine"] = sum(1 for item in entries if item["routine"])
    quiet = None
    if not counts["faults"] and not counts["availability"] and not counts["internet"]:
        steady = sum(1 for node in inputs.supervised if at_start.get(node) == "online"
                     and not any(item["node_id"] == node for item in availability))
        quiet = {"online_all_day": steady, "asleep": _asleep(inputs, at_start, availability), "supervised": len(inputs.supervised),
                 "internet": "available" if wan_at_start == "online" else "unknown" if wan_at_start is None else "not_available"}
    return {"start": inputs.start, "end": inputs.end, "context": context, "entries": entries, "counts": counts, "quiet": quiet,
            "malformed": malformed}


def _asleep(inputs: DayInputs, at_start: Mapping[str, str | None], availability: Iterable[Mapping[str, Any]]) -> int:
    """How many supervised equipment slept for a part of a quiet day or all of it, and did nothing else.

    A day that counts the equipment online all day would otherwise leave them out without a word,
    as if something had happened to them.
    """
    told: dict[str, set[str]] = {}
    for item in availability:
        told.setdefault(str(item["node_id"]), set()).add(item["kind"])
    return sum(1 for node in inputs.supervised
               if told.get(node, set()) <= {"sleeps"} and (at_start.get(node) == "sleeping" or node in told))


def gather_roaming(day: Mapping[str, Any]) -> dict[str, Any]:
    """The same day with one line per client that changed access point or band several times.

    A phone that follows its owner through the house changes both many times a day: told one by one,
    these changes hide everything else. The line holds them, the latest first, at the time of the
    latest. The days kept assembled stay as they are: a week and the last days of an equipment read them.
    """
    moves: dict[str, list[dict[str, Any]]] = {}
    for line in day["entries"]:
        if line["kind"] in ROAMING_KINDS and line["node_id"]:
            moves.setdefault(line["node_id"], []).append(line)
    gathered = {node: found for node, found in moves.items() if len(found) >= ROAMING_LINES}
    if not gathered:
        return dict(day)
    entries: list[dict[str, Any]] = []
    told: set[str] = set()
    for line in day["entries"]:
        node = line["node_id"]
        if line["kind"] not in ROAMING_KINDS or node not in gathered:
            entries.append(line)
        elif node not in told:
            told.add(node)
            found = gathered[node]
            sources = sorted({str(source) for item in found for source in item["detail"].get("sources", ())})
            gathering = _entry(line["at"], "wifi", "roams", node, line["name"], count=len(found), first=found[-1]["at"],
                               last=found[0]["at"], sources=sources or None, changes=found)
            entries.append({**gathering, "id": f"roams:{node}:{int(day['start'])}"})
    folded = sum(len(found) - 1 for found in gathered.values())
    return {**day, "entries": entries, "counts": {**day["counts"], "wifi": day["counts"]["wifi"] - folded}}


def _runs(inputs: DayInputs) -> list[dict[str, Any]]:
    """One routine line per mechanism for the automatic passes of the day, at the time of the last one."""
    lines = []
    for mechanism in MECHANISMS:
        counters = inputs.runs.get(mechanism)
        if not counters or not (counters.get("runs") or counters.get("failed")):
            continue
        last = float(counters.get("last", inputs.start))
        line = _entry(min(max(last, inputs.start), inputs.end), "system", "runs", None, "", mechanism=mechanism,
                      counts={name: int(value) for name, value in counters.items() if name != "last"})
        line["id"] = f"runs:{mechanism}:{int(inputs.start)}"
        line["routine"] = True
        lines.append(line)
    return lines


def _unsettled_radios(inputs: DayInputs) -> list[dict[str, Any]]:
    """One line a day for a radio that kept changing channel without holding one.

    A change of channel is told once the new channel has held; a radio that moves again before that
    would never be told. From ``unsettled`` changes that did not hold on one local day, the day has one
    line for that radio, at the time of its last change: how many times it changed, and the channels
    it went through.
    """
    lines = []
    for moved in inputs.radio_moves:
        node, first, last = str(moved.get("node_id")), float(moved.get("first", inputs.start)), float(moved.get("last", inputs.start))
        if int(moved.get("unheld", 0)) < inputs.unsettled or node not in inputs.names or last < inputs.start or first >= inputs.end:
            continue
        line = _entry(min(max(last, inputs.start), inputs.end), "wifi", "radio_channel_unstable", node, inputs.names[node],
                      count=int(moved.get("count", 0)), band_ghz=moved.get("band_ghz"), index=moved.get("index"),
                      channels=list(moved.get("channels", ())))
        line["id"] = f"radio_channel_unstable:{node}:{moved.get('band_ghz')}:{moved.get('index') or 0}:{int(first)}"
        lines.append(line)
    return lines


def _fault_members(inputs: DayInputs, line: Mapping[str, Any]) -> set[str]:
    for incident in inputs.incidents:
        if str(incident["cause"]) == line["node_id"]:
            return {str(incident["cause"]), *(str(item) for item in incident.get("affected", ()))}
    return set()


def day_bounds(date: str, time_zone: Any) -> tuple[datetime, datetime]:
    """Local midnight to the next local midnight, across daylight saving changes."""
    year, month, day = (int(part) for part in date.split("-"))
    first = datetime(year, month, day, tzinfo=time_zone)
    following = (first.replace(tzinfo=None) + timedelta(days=1)).replace(tzinfo=time_zone)
    return first, following


def read_history(hass: HomeAssistant, entities: list[str], start: datetime, end: datetime, *,
                 changes_only: bool = False) -> dict[str, list[tuple[float, str, dict[str, Any]]]]:
    """Recorded states of the given entities, with the state at the start; run in the Recorder executor.

    ``changes_only`` reads the changes of state alone, without attributes: enough to follow a
    status over a long period, whose sensor is written far more often than it changes.
    """
    from homeassistant.components.recorder.history import get_significant_states  # noqa: PLC0415

    rows = get_significant_states(hass, start, end, entities, include_start_time_state=True, significant_changes_only=changes_only,
                                  no_attributes=changes_only)
    history: dict[str, list[tuple[float, str, dict[str, Any]]]] = {}
    for entity, states in rows.items():
        history[entity] = [(row.last_updated.timestamp(), row.state, dict(row.attributes))
                           for row in states if not isinstance(row, dict)]
    return history
