"""What a link is to those who speak through it, whether it goes through a broker or straight to Network Center.

A ``Speaker`` (the agent, and the Wi-Fi listener that runs in it) says what it knows and
answers orders; a ``Link`` opens sessions for it, one after the other, and brings back what
was kept of the last one. A message is a topic and a payload: the same ones on every link.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

# What an order calls with the text it received.
Order = Callable[[str], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class Identity:
    """Who opens the session: its client identifier, the topic that says it is there, and Home Assistant's own for a speaker with entities."""

    identifier: str
    status_topic: str
    birth_topic: str | None = None


class Session(Protocol):
    """What was kept while nobody spoke, as a session finds it."""

    async def read_kept(self, topics: Sequence[str]) -> tuple[list[tuple[str, bytes]], bool]:
        """The messages kept under ``topics``, and whether the reading was cut."""


class Speaker(Protocol):
    """What speaks through a link, and answers the orders it receives."""

    async def prepare(self, session: Session) -> None:
        """Read what was kept, before anything is said in this session."""

    async def announce(self, *, first: bool) -> None:
        """Say everything: at the start of a session (``first``), and when Home Assistant starts."""

    def orders(self) -> Mapping[str, Order]:
        """The topics listened to, each with what answers it."""

    def answering(self) -> None:
        """The session listens to its orders from now on."""


class Link(Protocol):
    """The sessions of one speaker, one after the other."""

    # The word the logs tell the other end by.
    where: str
    # The messages the other end received, counted for the log.
    published: int

    @property
    def encrypted(self) -> bool:
        """Whether what goes through the link is encrypted."""

    @property
    def connected(self) -> bool:
        """Whether a session is open."""

    def reachable(self, grace: float) -> bool:
        """Whether the link does its part, or has failed to for less than ``grace`` seconds."""

    def introduce(self, identity: Identity) -> None:
        """Say who opens the sessions: known once the speaker has started."""

    async def run(self, speaker: Speaker) -> None:
        """One session after the other, for as long as the speaker runs."""

    async def publish(self, topic: str, payload: str) -> bool:
        """Say something that stays said, and whether it was received; an empty payload takes back what was said."""


def matches(topic: str, wanted: Iterable[str]) -> bool:
    """Whether a topic is one of those ``wanted``, where ``+`` stands for one level and a last ``#`` for all that follow."""
    levels = topic.split("/")
    for one in wanted:
        asked = one.split("/")
        if asked[-1] == "#":
            asked.pop()
            if len(levels) < len(asked):
                continue
            compared = levels[:len(asked)]
        elif len(asked) == len(levels):
            compared = levels
        else:
            continue
        if all(want in ("+", level) for want, level in zip(asked, compared, strict=True)):
            return True
    return False
