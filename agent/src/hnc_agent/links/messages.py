"""The messages between an agent and Network Center (docs/agent-contract.md), whatever link carries them.

An agent is named by ``<id>``, 12 hexadecimal digits. It says who it is, where it stands and
what it found; Network Center says which functions work, and how. Through the broker each message has
its topic under ``ha_network_center/agent/<id>/``:

- ``status``: ``online`` or ``offline`` (retained; ``offline`` is the last will)
- ``info``: its version, its networks and where each function stands, JSON (retained)
- ``config`` and ``config/set``: what it is asked, as applied, and the order that replaces it, JSON
- ``found/<function>``: what a function found, whole each time, JSON (retained)
- ``check/set``: the order to look again whether a function is possible
- ``forget/set``: the order to forget devices

What is received is read field by field: an order that does not follow its form is refused
whole, and what holds stays.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from ipaddress import IPv4Address
from typing import Any

from .. import AGENT_CONTRACT_VERSION, __version__
from ..core.host import Network
from ..core.settings import read_settings

ROOT = "ha_network_center/agent"
# The longest order the agent reads, in characters, and how many addresses it may be asked to follow.
LONGEST_ORDER = 16_384
FOLLOWED_LIMIT = 64
_MAC = re.compile(r"[0-9a-f]{2}(:[0-9a-f]{2}){5}")
_KEY = re.compile(r"[a-z_]{1,24}")
FORGOTTEN_LIMIT = 256


@dataclass(frozen=True, slots=True)
class Topics:
    """Where each message of one agent goes on a broker."""

    agent_id: str

    @property
    def base(self) -> str:
        """Where every topic of the agent lies."""
        return f"{ROOT}/{self.agent_id}"

    @property
    def status(self) -> str:
        """Whether the agent is there: ``online`` or ``offline``."""
        return f"{self.base}/status"

    @property
    def info(self) -> str:
        """Who the agent is and where it stands."""
        return f"{self.base}/info"

    @property
    def config(self) -> str:
        """What it is asked, as applied."""
        return f"{self.base}/config"

    @property
    def config_order(self) -> str:
        """The order that replaces it."""
        return f"{self.base}/config/set"

    @property
    def check_order(self) -> str:
        """The order to look again whether a function is possible."""
        return f"{self.base}/check/set"

    @property
    def forget_order(self) -> str:
        """The order to forget devices."""
        return f"{self.base}/forget/set"

    def found(self, function: str) -> str:
        """What one function found."""
        return f"{self.base}/found/{function}"


@dataclass(frozen=True, slots=True)
class Asked:
    """What Network Center asks of an agent."""

    # The functions to run; one that is not named is off.
    functions: frozenset[str] = frozenset()
    # The addresses whose presence is followed.
    followed: tuple[str, ...] = ()
    # The settings asked; the agent has a value of its own for each one that is not.
    settings: Mapping[str, str | int] = field(default_factory=dict)
    # The functions named that this agent does not know, which a later version may.
    unknown: frozenset[str] = field(default=frozenset(), compare=False)

    def message(self) -> str:
        """As both sides write it."""
        return dump({"functions": sorted(self.functions), "followed": list(self.followed),
                     **({"settings": {key: self.settings[key] for key in sorted(self.settings)}} if self.settings else {})})


def read_asked(payload: str, known: Iterable[str], offered: Mapping[str, str | int]) -> Asked | None:
    """What an order asks of an agent that has the functions ``known`` and the settings ``offered``, or None when it does not follow its form."""
    if len(payload) > LONGEST_ORDER:
        return None
    try:
        order = json.loads(payload)
    except (ValueError, RecursionError):
        return None
    if not isinstance(order, dict):
        return None
    functions, followed = order.get("functions", []), order.get("followed", [])
    if not _words(functions, _KEY) or not isinstance(followed, list) or len(followed) > FOLLOWED_LIMIT:
        return None
    try:
        addresses = tuple(str(IPv4Address(item)) for item in followed if isinstance(item, str))
    except ValueError:
        return None
    settings = read_settings(order.get("settings", {}), offered)
    if len(addresses) != len(followed) or settings is None:
        return None
    wanted, here = frozenset(functions), frozenset(known)
    return Asked(wanted & here, tuple(dict.fromkeys(addresses)), settings, wanted - here)


def read_forgotten(payload: str) -> frozenset[str] | None:
    """The MAC addresses of an order to forget, or None when it does not follow its form."""
    if len(payload) > LONGEST_ORDER:
        return None
    try:
        macs = json.loads(payload)
    except (ValueError, RecursionError):
        return None
    if not _words(macs, _MAC) or not 0 < len(macs) <= FORGOTTEN_LIMIT:
        return None
    return frozenset(macs)


def _words(value: Any, form: re.Pattern[str]) -> bool:
    """Whether a value is a list of texts that all follow ``form``."""
    return isinstance(value, list) and all(isinstance(item, str) and form.fullmatch(item) for item in value)


def read_listener(info: bytes) -> set[str]:
    """The Wi-Fi listener an agent named in what it last said of itself, if any."""
    try:
        named = json.loads(info)["functions"]["wifi"]["listener"]
    except (ValueError, RecursionError, KeyError, TypeError):
        return set()
    return {named} if isinstance(named, str) and re.fullmatch(r"[0-9a-f]{12}", named) else set()


def info_message(name: str, encrypted: bool, networks: Iterable[Network], functions: Mapping[str, Mapping[str, object]],
                 settings: Mapping[str, str | int]) -> dict[str, Any]:
    """Who the agent is, the networks it is attached to, where each function stands, and the values it has of its own for its settings."""
    return {
        "contract": AGENT_CONTRACT_VERSION,
        "version": __version__,
        "name": name,
        "encrypted": encrypted,
        "networks": [{
            "interface": network.interface,
            "mac": network.mac,
            "network": str(network.address.network),
            "address": str(network.address.ip),
            "router": network.router,
            "router_mac": network.router_mac,
        } for network in networks],
        "functions": {key: dict(functions[key]) for key in sorted(functions)},
        "settings": dict(settings),
    }


def dump(payload: Any) -> str:
    """A payload as it is sent: compact, the letters of every language as they are."""
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
