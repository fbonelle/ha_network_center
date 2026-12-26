"""The version each agent and each Wi-Fi listener announces, compared with the one of the integration.

The agent of this repository, and the listener it holds, ship with each release under the number
of the integration. One on an older version lacks what the release brings, and one on a newer version may say
what this integration does not read yet: either way one of the two is to update. Another device
that follows the listener contract, an ESPHome one for instance, numbers its versions its own
way: its version is shown and never compared.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from .listeners import ListenerIndex, listener_state

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

# The model the listener of this repository announces: the only one released with the integration.
PACKAGED_MODEL = "Wi-Fi listener (Docker)"
# The versions an administrator asked not to be told of any more: listener → which way it differs and its version.
LISTENER_VERSIONS_SEEN = "listener_versions_seen"
SEEN_PATTERN = r"^(older|newer):[0-9]{4}(\.[0-9]{1,4}){3}$"
MAX_VERSIONS_SEEN = 32
_VERSION = re.compile(r"[0-9]{4}(?:\.[0-9]{1,4}){3}")
_LONGEST_VERSION = 40


@dataclass(frozen=True)
class ListenerVersion:
    """One listener or one agent, the version it announces and how that version differs from the integration's."""
    listener_id: str
    name: str | None
    version: str
    # ``older`` or ``newer`` than the integration, or None: the same version, or one that is not compared.
    gap: str | None = None
    offline: bool = False
    # Whether an administrator asked not to be told of this difference any more.
    seen: bool = False

    @property
    def token(self) -> str:
        """What names a difference for as long as the listener stays on this version."""
        return f"{self.gap}:{self.version}"


def release(version: Any) -> tuple[int, ...] | None:
    """The four numbers of a released version, or None for a text that is not one."""
    return tuple(map(int, version.split("."))) if isinstance(version, str) and _VERSION.fullmatch(version) else None


def version_gap(version: Any, integration: str) -> str | None:
    """Whether a version is ``older`` or ``newer`` than the integration's, number by number."""
    mine, theirs = release(integration), release(version)
    if mine is None or theirs is None or mine == theirs:
        return None
    return "older" if theirs < mine else "newer"


def seen_versions(stored: Any) -> dict[str, str]:
    """The differences an administrator does not want to hear of, read back one by one from the options."""
    return {key: value for key, value in (stored.items() if isinstance(stored, Mapping) else ())
            if isinstance(key, str) and re.fullmatch(r"[0-9a-f]{12}", key) and isinstance(value, str) and re.fullmatch(SEEN_PATTERN, value)}


def listener_versions(hass: HomeAssistant, index: ListenerIndex, devices: Any, integration: str,
                      seen: Mapping[str, str] | None = None) -> list[ListenerVersion]:
    """The version of each listener that says one, in the order of their identifiers.

    A listener writes it in its state and in its device: the state is read first, and the device
    gives the last one known while the listener is offline.
    """
    found, states = [], index.over(hass.states)
    for listener in sorted(index.listeners.values(), key=lambda item: item.listener_id):
        device = devices.async_get(listener.device_id) if listener.device_id else None
        status = states.get(listener.status) if listener.status else None
        said = status.attributes.get("version") if status is not None else None
        version = said if isinstance(said, str) and said.strip() else getattr(device, "sw_version", None)
        if not isinstance(version, str) or not (version := version.strip()[:_LONGEST_VERSION]):
            continue
        gap = version_gap(version, integration) if getattr(device, "model", None) == PACKAGED_MODEL else None
        item = ListenerVersion(listener.listener_id, (device.name_by_user or device.name) if device else None, version, gap,
                               listener_state(status) == "offline")
        found.append(ListenerVersion(**{**item.__dict__, "seen": gap is not None and (seen or {}).get(item.listener_id) == item.token}))
    return found


def with_agents(listeners: Iterable[ListenerVersion], agents: Iterable[Mapping[str, Any]], integration: str,
                seen: Mapping[str, str] | None = None) -> list[ListenerVersion]:
    """The listeners, and the agents as the panel lists them: one that runs in an agent is told by that agent alone."""
    listed = list(agents)
    held = {agent.get("listener") for agent in listed}
    found = [item for item in listeners if item.listener_id not in held]
    for agent in listed:
        if not (version := agent.get("version")):
            continue
        item = ListenerVersion(agent["id"], agent["name"], version, version_gap(version, integration), not agent["online"])
        found.append(replace(item, seen=item.gap is not None and (seen or {}).get(item.listener_id) == item.token))
    return found


def to_update(versions: Iterable[ListenerVersion]) -> list[dict[str, Any]]:
    """What the panel lists: each listener whose version differs, unless it is offline or was set aside."""
    return [{"id": item.listener_id, "name": item.name, "version": item.version, "gap": item.gap}
            for item in versions if item.gap and not item.offline and not item.seen]
