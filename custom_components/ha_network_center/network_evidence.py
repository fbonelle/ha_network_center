"""Vendor-neutral, read-only network observations scoped to one source and capability."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import StrEnum
from ipaddress import IPv4Interface, IPv6Interface
from math import isfinite
from typing import Any, ClassVar, Literal, Protocol

_LOGGER = logging.getLogger(__name__)


class Capability(StrEnum):
    INTERFACES = "interfaces"
    WAN = "wan"
    CLIENTS = "clients"
    ASSOCIATIONS = "associations"
    LINKS = "links"
    METRICS = "metrics"


class Coverage(StrEnum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    UNAVAILABLE = "unavailable"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True, slots=True)
class Interface:
    capability: ClassVar = Capability.INTERFACES
    device: str
    role: Literal["lan", "wan", "other"]
    addresses: tuple[IPv4Interface | IPv6Interface, ...]
    mac: str | None = None


@dataclass(frozen=True, slots=True)
class Wan:
    capability: ClassVar = Capability.WAN
    connected: bool


@dataclass(frozen=True, slots=True)
class Client:
    capability: ClassVar = Capability.CLIENTS
    network: str
    evidence: Literal["seen", "lease", "reservation"]


@dataclass(frozen=True, slots=True)
class Association:
    capability: ClassVar = Capability.ASSOCIATIONS
    access_point: str
    bssid: str | None = None
    band_ghz: float | None = None
    ssid: str | None = None


@dataclass(frozen=True, slots=True)
class Link:
    capability: ClassVar = Capability.LINKS
    medium: Literal["ethernet", "wifi", "unknown"]
    up: bool | None = None
    peer_interface: str | None = None


@dataclass(frozen=True, slots=True)
class Metric:
    capability: ClassVar = Capability.METRICS
    quantity: Literal["traffic_rate", "phy_rate", "counter", "signal"]
    value: float
    unit: str
    direction: Literal["rx", "tx"] | None = None
    period_seconds: float | None = None


@dataclass(frozen=True, slots=True)
class Evidence:
    subject: str
    observed_at: float
    expires_at: float
    value: Interface | Wan | Client | Association | Link | Metric
    series: str = "default"

    def __post_init__(self) -> None:
        if not self.subject or not all(map(isfinite, (self.observed_at, self.expires_at))):
            raise ValueError("Missing subject or invalid observation time")
        if self.expires_at <= self.observed_at:
            raise ValueError("Observation must have a positive lifetime")


@dataclass(frozen=True, slots=True)
class Report:
    source: str
    scope: str
    capability: Capability
    coverage: Coverage
    collected_at: float
    facts: tuple[Evidence, ...] = ()

    def __post_init__(self) -> None:
        if not self.source or not self.scope or not isfinite(self.collected_at):
            raise ValueError("Invalid report origin or collection time")
        if self.coverage in (Coverage.UNAVAILABLE, Coverage.UNSUPPORTED) and self.facts:
            raise ValueError("Failed or unsupported collection cannot publish facts")
        if any(f.value.capability != self.capability or f.observed_at > self.collected_at
               for f in self.facts):
            raise ValueError("Observation outside capability or collection time")
        if len({(f.subject, f.series) for f in self.facts}) != len(self.facts):
            raise ValueError("Duplicate subject and series in report")


class NetworkSource(Protocol):
    """A scoped reader; push adapters can submit the same Report on updates."""

    async def collect(self, capability: Capability, scope: str) -> Report: ...


class EvidenceStore:
    """Keep the newest report per scope and expire individual observations."""

    def __init__(self) -> None:
        self._timestamps: dict[Any, Any] = {}
        self._facts: dict[Any, Any] = {}
        self._coverage: dict[Any, Any] = {}

    def apply(self, report: Report) -> bool:
        key = (report.source, report.scope, report.capability)
        previous = self._timestamps.get(key)
        if previous is not None and report.collected_at <= previous:
            return False
        current = {} if report.coverage == Coverage.COMPLETE else self._facts.get(key, {}).copy()
        for fact in report.facts:
            identity = (fact.subject, fact.series)
            prior = self._facts.get(key, {}).get(identity)
            current[identity] = prior if prior and prior.observed_at > fact.observed_at else fact
        old_keys = self._facts.get(key, {}).keys()
        self._facts[key] = {k: v for k, v in current.items() if v.expires_at > report.collected_at}
        if self._coverage.get(key) != report.coverage or set(self._facts[key]) != old_keys:
            _LOGGER.debug("Network report: capability=%s coverage=%s facts=%d",
                          report.capability.value, report.coverage.value, len(self._facts[key]))
        self._coverage[key] = report.coverage
        self._timestamps[key] = report.collected_at
        return True

    def active(self, source: str, scope: str, capability: Capability, now: float) -> tuple[Evidence, ...]:
        facts = self._facts.get((source, scope, capability), {})
        return tuple(f for f in facts.values() if f.observed_at <= now < f.expires_at)
