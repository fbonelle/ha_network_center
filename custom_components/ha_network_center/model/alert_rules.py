"""Resolve absence notification rules without altering equipment records."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import replace
from datetime import datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .models import Node



# The scope of an equipment no rule covers, told as one of the important ones.
DEFAULT_SCOPE = "default"


def effective_rule(node: Node, rules: Mapping[str, Any], organization: Mapping[str, Any], network: Any,
                   default: int | None = None) -> tuple[Node, str | None]:
    """Individual, then label in stable ID order, then area, then router, then ``default``.

    ``default`` is the delay, in minutes, of an important equipment no rule covers. The delay
    of the record itself, zero included, always wins.
    """
    scopes = [f"device:{node.node_id}"] + [f"label:{label}" for label in sorted(organization.get("label_ids", ()))]
    scopes.extend((f"area:{organization.get('area_id')}", f"network:{network}"))
    for scope in scopes:
        if rule := rules.get(scope):
            if node.individual_delay or node.absence_alert_minutes:
                return node, scope
            return replace(node, absence_alert_minutes=rule["minutes"],
                           absence_notify_target=rule.get("target"),
                           absence_notify_recovery=rule.get("recovery", False)), scope
    if default and not node.individual_delay and not node.absence_alert_minutes:
        return replace(node, absence_alert_minutes=default, absence_notify_recovery=True), DEFAULT_SCOPE
    return node, None


RULE_KINDS = ("device", "label", "area", "network")
RULE_FIELDS = ("minutes", "target", "recovery", "connected", "digest", "quiet_start", "quiet_end")


def describe_rules(rules: Mapping[str, Any], names: Mapping[str, str]) -> list[dict[str, Any]]:
    """List stored rules in the order they apply, with the current name of each scope.

    ``names`` maps a scope key such as ``area:kitchen`` to its current display name.
    A scope whose registry record has gone keeps its key as its name, so the rule
    stays visible and editable instead of disappearing from the list.
    """
    described = []
    for scope, rule in rules.items():
        kind = scope.partition(":")[0]
        if kind not in RULE_KINDS:
            continue
        described.append({"scope": scope, "kind": kind, "name": names.get(scope, scope),
                          "known": scope in names, **{key: rule[key] for key in RULE_FIELDS if key in rule}})
    described.sort(key=lambda item: (RULE_KINDS.index(item["kind"]), item["name"].casefold(), item["scope"]))
    return described


def quiet_now(rule: Mapping[str, Any], local_time: datetime) -> bool:
    start, end = rule.get("quiet_start"), rule.get("quiet_end")
    if not start or not end or start == end:
        return False
    current = local_time.strftime("%H:%M")
    return bool(start <= current < end if start < end else current >= start or current < end)


def digest_store(hass: HomeAssistant, entry_id: str) -> Any:
    from homeassistant.helpers.storage import Store
    return Store(hass, 1, f"ha_network_center.{entry_id}.alert_digests", private=True)


class DailyDigests:
    """One bounded local-day counter per opted-in scope; stable notification IDs."""
    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self.store = digest_store(hass, entry_id)
        self.rows: dict[str, Any] = {}

    def restore(self, rows: Any) -> None:
        from datetime import date
        if not isinstance(rows, dict):
            return
        for scope, days in rows.items():
            if not isinstance(days, dict):
                continue
            for day, counters in days.items():
                try:
                    date.fromisoformat(day)
                except (TypeError, ValueError):
                    continue
                if isinstance(counters, dict):
                    values = {k: v for k, v in counters.items() if k in {"minutes", "recovery", "connected"}
                              and type(v) is int and v > 0}
                    if values:
                        self.rows.setdefault(scope, {})[day] = values

    def forget_removed(self, present: Collection[str]) -> None:
        """Drop the counters of the equipment that is no longer in the topology."""
        gone = [scope for scope in self.rows if scope.partition(":")[0] in ("device", "network") and scope.partition(":")[2] not in present]
        for scope in gone:
            del self.rows[scope]
        if gone:
            self.store.async_delay_save(lambda: self.rows, 1)

    def record(self, scope: str, kind: str, day: str) -> None:
        row = self.rows.setdefault(scope, {}).setdefault(day, {})
        row[kind] = row.get(kind, 0) + 1
        self.store.async_delay_save(lambda: self.rows, 1)

    def roll(self, rules: Mapping[str, Any], day: str, local_time: datetime | None = None) -> list[Any]:
        ready = []
        changed = False
        for scope in list(self.rows):
            if not rules.get(scope, {}).get("digest"):
                del self.rows[scope]
                changed = True
                continue
            if local_time and quiet_now(rules[scope], local_time):
                continue
            for stamp in list(self.rows[scope]):
                if stamp < day:
                    ready.append((scope, stamp, self.rows[scope].pop(stamp)))
                    changed = True
            if not self.rows[scope]:
                del self.rows[scope]
        if changed:
            self.store.async_delay_save(lambda: self.rows, 1)
        return ready
