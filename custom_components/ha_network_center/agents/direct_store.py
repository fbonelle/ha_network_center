"""The agents Network Center calls itself, kept between two starts: where each one is, its key, and what it last said of itself.

The keys stay in this private file: never in the options, a backup, a diagnostic or a log.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from homeassistant.helpers.storage import Store

from .direct_link import DirectLink, Target
from .messages import ROOT, is_agent_id
from .settings import AGENTS_LIMIT

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
# What an agent said, shown again until it is reached after a start.
_SHOWN = ("info", "config")


def direct_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """Where the direct connections of one entry are kept."""
    return Store(hass, 1, f"ha_network_center.{entry_id}.agents", private=True, atomic_writes=True)


def read_direct(stored: Any) -> tuple[dict[str, tuple[Target, dict[str, str]]], int]:
    """The connections as they were stored, by agent, with what each agent last said, and how many could not be read."""
    listed = stored.get("agents") if isinstance(stored, dict) else None
    found: dict[str, tuple[Target, dict[str, str]]] = {}
    for agent_id, item in listed.items() if isinstance(listed, dict) else ():
        if not is_agent_id(agent_id) or not isinstance(item, dict) or len(found) >= AGENTS_LIMIT:
            continue
        address, port, key, said = (item.get(field) for field in ("address", "port", "key", "said"))
        if not isinstance(address, str) or not isinstance(key, str) or isinstance(port, bool) or not isinstance(port, int):
            continue
        if (target := Target(address, port, key)).usable:
            kept = said if isinstance(said, dict) else {}
            found[agent_id] = target, {f"{ROOT}/{agent_id}/{what}": text for what in _SHOWN if isinstance(text := kept.get(what), str) and text}
    return found, (len(listed) if isinstance(listed, dict) else int(stored is not None)) - len(found)


def direct_payload(links: Iterable[DirectLink]) -> dict[str, Any]:
    """The connections as they are stored."""
    return {"agents": {link.agent_id: {
        "address": link.target.address, "port": link.target.port, "key": link.target.key,
        "said": {what: text for what in _SHOWN if (text := link.kept.get(f"{ROOT}/{link.agent_id}/{what}"))},
    } for link in links if link.agent_id is not None}}
