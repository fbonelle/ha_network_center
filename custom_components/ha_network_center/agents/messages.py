"""What an agent says (``docs/agent-contract.md``), read field by field, whatever link carries it.

An agent is a program on another machine: nothing it writes is taken as it is. A message
that cannot be read is set aside whole, a device or a fact that does not follow the contract
is left out alone, every text is one bounded line and every time a real one.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from ipaddress import IPv4Address, IPv4Network
from typing import Any

from ..model.declared_radios import bssid as parse_mac
from ..probes.announced import names_a_device
from ..probes.names import readable
from ..probes.networks import is_private
from ..sources.listeners import CLOCK_TOLERANCE_SECONDS, listener_time

ROOT = "ha_network_center/agent"
# What an agent can do, in the order the panel shows it.
SWEEP, DHCP, MDNS, UPNP, NAMES, PING, WIFI = "sweep", "dhcp", "mdns", "upnp", "names", "ping", "wifi"
FUNCTIONS = (SWEEP, DHCP, MDNS, UPNP, NAMES, PING, WIFI)
STATES = ("off", "starting", "on", "unavailable")
# Why a function is impossible on a host, in the words of the contract; anything else reads as a failure.
REASONS = frozenset({"no_network", "too_large", "no_rights", "no_card", "missing", "not_wifi", "in_use",
                     "blocked_hard", "blocked_soft", "no_monitor", "refused", "failed"})
# What can be set of an agent while it runs, within the bounds of the contract: the level of its log, then
# how often it works, in seconds, but for the time on a Wi-Fi channel, in milliseconds.
LOG_LEVEL, ASK_EVERY = "log_level", "ask_every"
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
SETTING_BOUNDS: Mapping[str, tuple[int, int]] = {
    "sweep_every": (60, 3_600), "ping_every": (30, 120), ASK_EVERY: (3_600, 2_592_000), "wifi_dwell_ms": (120, 5_000), "wifi_away_after": (30, 86_400),
}
# The figures a function gives of itself: how often it works and when it last did, what it found.
FIGURES = ("every", "at", "count", "answering", "outside")
# What each function says of a device, beside its addresses and when it was seen.
FACTS: Mapping[str, tuple[str, ...]] = {
    SWEEP: (), DHCP: ("hostname", "vendor"), MDNS: ("name", "model", "manufacturer"),
    UPNP: ("type", "name", "manufacturer", "model"),
    NAMES: ("netbios", "dns", "snmp", "description", "manufacturer", "model"), PING: (),
}
# The bounds of what is read: a message in bytes, its devices, its networks, a text and a list of services.
MESSAGE_LIMIT, DEVICES_LIMIT, NETWORKS_LIMIT, TEXT_LIMIT, SERVICES_LIMIT = 2_097_152, 512, 8, 160, 24
# From how many seconds the clock of an agent is another one than Home Assistant's.
SKEW_SECONDS = 60.0
_ID = re.compile(r"[0-9a-f]{12}")
_VERSION = re.compile(r"[0-9A-Za-z.+-]{1,40}")
_INTERFACE = re.compile(r"[A-Za-z0-9_.:-]{1,15}")
_SERVICE = re.compile(r"_[a-z0-9-]{1,63}\._(?:tcp|udp) · [0-9]{1,5}")


@dataclass(frozen=True, slots=True)
class AgentNetwork:
    """A private network an agent is attached to."""

    interface: str
    network: IPv4Network
    # The agent's own addresses on it, then those of its router, as far as the agent knows them.
    address: str
    mac: str | None = None
    router: str | None = None
    router_mac: str | None = None


@dataclass(frozen=True, slots=True)
class FunctionState:
    """Where a function of an agent stands, and the figures it gives of itself."""

    state: str
    reason: str | None = None
    figures: Mapping[str, float] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class AgentInfo:
    """What an agent says of itself."""

    name: str
    version: str | None = None
    # Whether its own connection to the broker is encrypted.
    encrypted: bool = False
    networks: tuple[AgentNetwork, ...] = ()
    functions: Mapping[str, FunctionState] = field(default_factory=dict)
    # The Wi-Fi listener that runs in this agent, and the card it listens with.
    listener: str | None = None
    interface: str | None = None
    # The values it has of its own for what can be set of it; empty for one that has nothing to set.
    settings: Mapping[str, str | int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Asked:
    """What an agent is asked: the functions to run, the addresses to follow, and the settings that are not its own."""

    functions: frozenset[str] = frozenset()
    followed: tuple[str, ...] = ()
    settings: Mapping[str, str | int] = field(default_factory=dict)

    def message(self) -> str:
        """As the contract writes it."""
        settings = {"settings": {key: self.settings[key] for key in sorted(self.settings)}} if self.settings else {}
        return json.dumps({"functions": sorted(self.functions), "followed": list(self.followed), **settings}, separators=(",", ":"))


@dataclass(frozen=True, slots=True)
class Device:
    """A device a function of an agent found."""

    at: float
    ip: str | None = None
    mac: str | None = None
    facts: Mapping[str, str] = field(default_factory=dict)
    services: tuple[str, ...] = ()
    # What the ping says: whether the address answered, and in how many milliseconds.
    alive: bool | None = None
    ms: float | None = None


def read_values(raw: Any) -> dict[str, str | int]:
    """The settings of an agent that can be read, each on its own."""
    found: dict[str, str | int] = {}
    if isinstance(raw, Mapping):
        if raw.get(LOG_LEVEL) in LOG_LEVELS:
            found[LOG_LEVEL] = raw[LOG_LEVEL]
        for key, (low, high) in SETTING_BOUNDS.items():
            if type(value := raw.get(key)) is int and low <= value <= high:
                found[key] = value
    return found


def is_agent_id(value: Any) -> bool:
    """Whether a value can name an agent."""
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def _object(payload: bytes) -> dict[str, Any] | None:
    """A message as an object, or None when it is none."""
    if len(payload) > MESSAGE_LIMIT:
        return None
    try:
        read = json.loads(payload)
    except (ValueError, RecursionError):
        return None
    return read if isinstance(read, dict) else None


def _text(value: Any) -> str | None:
    """A text on one bounded line, without what cannot be printed; None when nothing is left."""
    if not isinstance(value, str):
        return None
    kept = " ".join("".join(char if char.isprintable() else " " for char in value[:4 * TEXT_LIMIT]).split())
    return readable(kept[:TEXT_LIMIT]) or None


def _matching(value: Any, form: re.Pattern[str]) -> str | None:
    return value if isinstance(value, str) and form.fullmatch(value) else None


def _private(value: Any) -> str | None:
    """A private IPv4 address, or None."""
    return str(IPv4Address(value)) if isinstance(value, str) and is_private(value) else None


def _mac(value: Any) -> str | None:
    return parse_mac(value) if isinstance(value, str) else None


def _figure(value: Any) -> float | None:
    """A figure an agent gives: a finite number that is not negative and stays within reach."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if 0 <= value < 1e12 else None


def _network(raw: Any) -> AgentNetwork | None:
    """One network an agent names, when it is private and holds the agent's own address."""
    if not isinstance(raw, dict) or not isinstance(raw.get("network"), str):
        return None
    address, interface = _private(raw.get("address")), _matching(raw.get("interface"), _INTERFACE)
    try:
        network = IPv4Network(raw["network"])
    except ValueError:
        return None
    if address is None or interface is None or IPv4Address(address) not in network or network.prefixlen < 8:
        return None
    router = _private(raw.get("router"))
    if router is not None and IPv4Address(router) not in network:
        router = None
    return AgentNetwork(interface, network, address, _mac(raw.get("mac")), router, _mac(raw.get("router_mac")) if router else None)


def _moment(value: Any, now: float, skew: float) -> float | None:
    """A time an agent wrote, on Home Assistant's clock and never ahead of it; ``skew`` is how late the clock of the agent is."""
    at = listener_time(value, now - skew + CLOCK_TOLERANCE_SECONDS)
    return None if at is None else min(at + skew, now)


def read_skew(payload: bytes, now: float) -> float | None:
    """How late the clock of an agent is, in seconds, by the message it just wrote; None when it does not say.

    Under a minute it is the time a message takes: the two clocks are one.
    """
    clock = _figure((_object(payload) or {}).get("clock"))
    if clock is None:
        return None
    return now - clock if abs(now - clock) >= SKEW_SECONDS else 0.0


def _function(raw: Any, now: float, skew: float) -> FunctionState | None:
    """Where one function stands."""
    if not isinstance(raw, dict) or raw.get("state") not in STATES:
        return None
    reason = raw.get("reason")
    figures = {key: value for key in FIGURES if (value := _figure(raw.get(key))) is not None}
    if "at" in figures and (at := _moment(figures["at"], now, skew)) is not None:
        figures["at"] = at
    else:
        figures.pop("at", None)
    return FunctionState(raw["state"], (reason if isinstance(reason, str) and reason in REASONS else "failed") if raw["state"] == "unavailable" else None, figures)


def read_info(payload: bytes, now: float, skew: float = 0.0) -> AgentInfo | None:
    """What an agent says of itself, or None when the message cannot be read."""
    raw = _object(payload)
    if raw is None or not isinstance(raw.get("functions"), dict):
        return None
    listed = raw.get("networks")
    networks = [network for item in (listed[:NETWORKS_LIMIT] if isinstance(listed, list) else ()) if (network := _network(item))]
    functions = {key: state for key in FUNCTIONS if (state := _function(raw["functions"].get(key), now, skew))}
    wifi = raw["functions"].get(WIFI)
    wifi = wifi if isinstance(wifi, dict) else {}
    return AgentInfo(_text(raw.get("name")) or "Agent", _matching(raw.get("version"), _VERSION), raw.get("encrypted") is True, tuple(networks), functions,
                     _matching(wifi.get("listener"), _ID), _matching(wifi.get("interface"), _INTERFACE), read_values(raw.get("settings")))


def read_asked(payload: bytes) -> Asked | None:
    """What an agent says it is asked, or None when the message cannot be read."""
    raw = _object(payload)
    if raw is None or not isinstance(raw.get("functions"), list) or not isinstance(raw.get("followed", []), list):
        return None
    return Asked(frozenset(key for key in raw["functions"] if isinstance(key, str) and key in FUNCTIONS),
                 tuple(ip for item in raw.get("followed", []) if (ip := _private(item))), read_values(raw.get("settings")))


def read_found(function: str, payload: bytes, now: float, skew: float = 0.0) -> tuple[Device, ...] | None:
    """What a function found, or None when the message cannot be read; a device that cannot be is left out."""
    raw = _object(payload)
    if raw is None or not isinstance(raw.get("devices"), list):
        return None
    return tuple(found for item in raw["devices"][:DEVICES_LIMIT] if (found := _device(function, item, now, skew)))


def _device(function: str, raw: Any, now: float, skew: float) -> Device | None:
    """One device, which has at least an address and a time."""
    if not isinstance(raw, dict):
        return None
    ip, mac, at = _private(raw.get("ip")), _mac(raw.get("mac")), _moment(raw.get("at"), now, skew)
    if at is None or (ip is None and mac is None):
        return None
    # An agent of an earlier version also tells what names no device.
    facts = {key: value for key in FACTS.get(function, ()) if (value := _text(raw.get(key))) and names_a_device(key, value)}
    listed = raw.get("services") if function == MDNS else None
    services = tuple(item for item in (listed[:SERVICES_LIMIT] if isinstance(listed, list) else ()) if _matching(item, _SERVICE))
    alive = raw["alive"] if function == PING and isinstance(raw.get("alive"), bool) else None
    if function == PING and alive is None:
        return None
    return Device(at, ip, mac, facts, services, alive, _figure(raw.get("ms")) if alive else None)
