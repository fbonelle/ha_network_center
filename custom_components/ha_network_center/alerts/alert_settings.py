"""The alerts that need no rule: who is told, when, and what is told by default.

The recipients and the silent hours are common to every alert. A rule, or an equipment, that
names its own recipient or its own silent hours keeps them. The backbone and the critical
equipment, and the Internet access, are told without anything being set: without a recipient
the alert is a notification of Home Assistant.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

import probatio as vol

from ..addresses.address_alerts import BACKBONE_ROLES

if TYPE_CHECKING:
    from uuid import UUID

    from ..model.models import Node
    from ..model.topology import Topology

ALERT_TARGETS = "alert_targets"
ALERT_QUIET_START = "alert_quiet_start"
ALERT_QUIET_END = "alert_quiet_end"
OUTAGE_ALERT = "outage_alert"
OUTAGE_ALERT_MINUTES = "outage_alert_minutes"
INTERNET_ALERT = "internet_alert"
INTERNET_ALERT_MINUTES = "internet_alert_minutes"
# An administrator answered that alerts shown in Home Assistant alone are enough.
ALERTS_LOCAL_ACCEPTED = "alerts_local_accepted"
ALERT_SETTINGS = (ALERT_TARGETS, ALERT_QUIET_START, ALERT_QUIET_END, OUTAGE_ALERT, OUTAGE_ALERT_MINUTES,
                  INTERNET_ALERT, INTERNET_ALERT_MINUTES, ALERTS_LOCAL_ACCEPTED)
# What an absent setting means.
ALERT_DEFAULTS: dict[str, Any] = {OUTAGE_ALERT: True, OUTAGE_ALERT_MINUTES: 5, INTERNET_ALERT: True,
                                  INTERNET_ALERT_MINUTES: 2, ALERTS_LOCAL_ACCEPTED: False}

MAX_TARGETS = 10
MINUTES = (1, 1440)
_TARGET = re.compile(r"notify\.[a-z0-9_]+")
_HOUR = re.compile(r"([01]\d|2[0-3]):[0-5]\d")

# What a backup, or a command of the panel, may hold for each setting.
ALERT_SCHEMA: dict[str, Any] = {
    ALERT_TARGETS: vol.All([vol.Match(r"^notify\.[a-z0-9_]+$")], vol.Length(max=MAX_TARGETS), vol.Unique()),
    ALERT_QUIET_START: vol.Match(r"^([01]\d|2[0-3]):[0-5]\d$"),
    ALERT_QUIET_END: vol.Match(r"^([01]\d|2[0-3]):[0-5]\d$"),
    OUTAGE_ALERT: bool,
    OUTAGE_ALERT_MINUTES: vol.All(int, vol.Range(min=MINUTES[0], max=MINUTES[1])),
    INTERNET_ALERT: bool,
    INTERNET_ALERT_MINUTES: vol.All(int, vol.Range(min=MINUTES[0], max=MINUTES[1])),
    ALERTS_LOCAL_ACCEPTED: bool,
}


@dataclass(frozen=True)
class AlertSettings:
    """The common alert settings, as they act."""

    targets: tuple[str, ...] = ()
    quiet_start: str | None = None
    quiet_end: str | None = None
    outage: bool = True
    outage_minutes: int = 5
    internet: bool = True
    internet_minutes: int = 2
    accepted: bool = False

    @classmethod
    def read(cls, options: Mapping[str, Any]) -> AlertSettings:
        """Read the options; a value that cannot be one reads as its default, so an alert is never lost to a damaged option."""
        targets = options.get(ALERT_TARGETS)
        start, end = options.get(ALERT_QUIET_START), options.get(ALERT_QUIET_END)
        quiet = isinstance(start, str) and isinstance(end, str) and _HOUR.fullmatch(start) and _HOUR.fullmatch(end) and start != end
        found = cls(
            targets=tuple(dict.fromkeys(target for target in targets if isinstance(target, str) and _TARGET.fullmatch(target)))[:MAX_TARGETS]
            if isinstance(targets, (list, tuple)) else (),
            outage=options.get(OUTAGE_ALERT) is not False, outage_minutes=_minutes(options, OUTAGE_ALERT_MINUTES),
            internet=options.get(INTERNET_ALERT) is not False, internet_minutes=_minutes(options, INTERNET_ALERT_MINUTES),
            accepted=options.get(ALERTS_LOCAL_ACCEPTED) is True)
        return replace(found, quiet_start=start, quiet_end=end) if quiet else found

    def quiet_hours(self, rule: Mapping[str, Any]) -> Mapping[str, Any]:
        """The silent hours of a rule: its own, else the common ones."""
        if rule.get("quiet_start") and rule.get("quiet_end"):
            return rule
        return {"quiet_start": self.quiet_start, "quiet_end": self.quiet_end}

    def payload(self) -> dict[str, Any]:
        """The settings as the panel reads them."""
        return {"targets": list(self.targets), "quiet_start": self.quiet_start, "quiet_end": self.quiet_end,
                "outage": self.outage, "outage_minutes": self.outage_minutes,
                "internet": self.internet, "internet_minutes": self.internet_minutes, "accepted": self.accepted}


def _minutes(options: Mapping[str, Any], key: str) -> int:
    value = options.get(key)
    if isinstance(value, int) and not isinstance(value, bool) and MINUTES[0] <= value <= MINUTES[1]:
        return value
    default: int = ALERT_DEFAULTS[key]
    return default


def allowed_absence(node: Node) -> bool:
    """Whether the silence of an equipment is normal: declared intermittent, without a check-in it could miss."""
    return node.sleepy and node.expected_checkin_interval is None


def important_nodes(topology: Topology) -> frozenset[UUID]:
    """The equipment whose absence is told without a rule.

    The backbone (gateways, routers, switches, access points, and whatever carries other
    equipment) and the critical equipment. An observed or ignored one never alerts, nor one whose
    silence is normal: only a delay somebody chose tells that one.
    """
    carriers: Collection[UUID] = {node.parent_id for node in topology.nodes.values() if node.parent_id is not None}
    return frozenset(key for key, node in topology.nodes.items() if node.importance != "ignored" and not allowed_absence(node) and (
        node.importance == "critical" or node.node_type in BACKBONE_ROLES or key in carriers))
