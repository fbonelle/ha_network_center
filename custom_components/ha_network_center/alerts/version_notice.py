"""When to say that an agent, or a Wi-Fi listener, and the integration are not on the same version.

The two are updated one after the other, by hand: a difference is told only once it has lasted
an hour, so that an update under way rings nobody. It is told once for each pair of versions, in
one message for all the agents it concerns, and what is still waiting to be sent is given up as
soon as the difference ends.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from ..sources.listener_versions import ListenerVersion
from .alert_messages import plain

SETTLE_SECONDS = 3600
GAPS = ("older", "newer")
# The words of the message, in English until those of Home Assistant's language are read.
VERSION_WORDS = {
    "older_one": "Agent to update", "older_other": "Agents to update", "newer": "Network Center to update",
    "line": "{name} is on {version}, Network Center on {integration}.", "unnamed": "Agent"}


class VersionNotices:
    """Follows the differences of version and says which ones are to tell now."""

    def __init__(self) -> None:
        # Agent or listener → the difference observed and since when; it starts again after a restart.
        self.since: dict[str, tuple[str, float]] = {}
        # Agent or listener → the pair of versions already told, kept across restarts.
        self.told: dict[str, str] = {}

    def restore(self, stored: Any) -> None:
        """Take back what was told; what cannot be read is told again at worst."""
        self.told = {key: value for key, value in (stored.items() if isinstance(stored, Mapping) else ())
                     if isinstance(key, str) and isinstance(value, str)}

    def advance(self, versions: Iterable[ListenerVersion], integration: str, now: float) -> tuple[dict[str, list[ListenerVersion]], list[str]]:
        """The agents and listeners to tell of, by the way their version differs, and the differences that ended.

        An offline one is neither told nor ended: it may be the one being updated.
        """
        differing = [item for item in versions if item.gap and not item.seen]
        pairs = {item.listener_id: f"{item.token}:{integration}" for item in differing}
        self.since = {item.listener_id: held if (held := self.since.get(item.listener_id)) and held[0] == pairs[item.listener_id]
                      else (pairs[item.listener_id], now) for item in differing if not item.offline}
        before = {pair.partition(":")[0] for pair in self.told.values()}
        self.told = {key: pair for key, pair in self.told.items() if pairs.get(key) == pair}
        due: dict[str, list[ListenerVersion]] = {}
        for gap in GAPS:
            concerned = [item for item in differing if item.gap == gap and not item.offline]
            if any(self.told.get(item.listener_id) != pairs[item.listener_id]
                   and now - self.since[item.listener_id][1] >= SETTLE_SECONDS for item in concerned):
                due[gap] = concerned
                self.told.update({item.listener_id: pairs[item.listener_id] for item in concerned})
        return due, sorted(before - {str(item.gap) for item in differing})


def version_message(words: Mapping[str, str], gap: str, versions: Sequence[ListenerVersion], integration: str) -> tuple[str, str]:
    """The title and the text of one message, a line per agent."""
    title = words["newer"] if gap == "newer" else words["older_one" if len(versions) == 1 else "older_other"]
    return title, "\n".join(words["line"].replace("{version}", item.version).replace("{integration}", integration)
                            .replace("{name}", plain(item.name or "") or words["unnamed"]) for item in versions)
