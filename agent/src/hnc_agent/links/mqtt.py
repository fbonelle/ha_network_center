"""The MQTT link: one session after the other with the broker, and what is published through it.

The link knows how to open a session, to keep it, to come back after it broke and to say that
the agent stops. What is said in a session belongs to its ``Speaker``.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import ssl
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

import aiomqtt

from ..core.clock import Clock
from ..core.config import Broker
from . import OFFLINE, ONLINE

_LOGGER = logging.getLogger(__name__)
RECONNECT_FIRST, RECONNECT_LONGEST = 1.0, 30.0
# How long the last message of a service that stops may take: the stop never waits for a broker.
GOODBYE = 2.0

# What the broker kept arrives right after a subscription: reading it ends after this quiet
# time, and is cut after the longest one whatever still arrives.
KEPT_QUIET, KEPT_LONGEST = 1.0, 10.0

# What an order topic calls with the text it received.
Order = Callable[[str], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class Identity:
    """Who opens the session: its client identifier, the topic that says it is there, and Home Assistant's own for a speaker with entities."""

    identifier: str
    status_topic: str
    birth_topic: str | None = None


async def read_kept(client: aiomqtt.Client, topics: Sequence[str]) -> tuple[list[tuple[str, bytes]], bool]:
    """Read the messages the broker kept under ``topics``, until it falls silent; and whether the reading was cut.

    An empty message is nothing: it clears what was kept.
    """
    for topic in topics:
        await client.subscribe(topic, qos=1)
    loop, found, cut = asyncio.get_running_loop(), list[tuple[str, bytes]](), False
    deadline, messages = loop.time() + KEPT_LONGEST, client.messages
    while True:
        if loop.time() >= deadline:
            cut = True
            break
        try:
            message = await asyncio.wait_for(anext(messages), KEPT_QUIET)
        except TimeoutError:
            break
        if isinstance(message.payload, bytes) and message.payload:
            found.append((str(message.topic), message.payload))
    for topic in topics:
        await client.unsubscribe(topic)
    return found, cut


async def clear(client: aiomqtt.Client, topics: Iterable[str]) -> int:
    """Clear what the broker keeps under each of ``topics``; returns how many there were."""
    cleared = sorted(set(topics))
    for topic in cleared:
        await client.publish(topic, "", qos=1, retain=True)
    return len(cleared)


class Speaker(Protocol):
    """What speaks through a link, and answers the orders it receives."""

    async def prepare(self, client: aiomqtt.Client) -> None:
        """Read what the broker kept, before anything is said in this session."""

    async def announce(self, *, first: bool) -> None:
        """Say everything: at the start of a session (``first``), and when Home Assistant starts."""

    def orders(self) -> Mapping[str, Order]:
        """The topics listened to, each with what answers it."""

    def answering(self) -> None:
        """The session listens to its orders from now on."""


class MqttLink:
    """The sessions with one broker, one after the other."""

    def __init__(self, broker: Broker, clock: Clock) -> None:
        self._broker = broker
        self._time = clock
        self._identity: Identity | None = None
        self.client: aiomqtt.Client | None = None
        # Since when no broker is connected (the start counts as such).
        self.down_since: float | None = clock.now()
        # Whether the session in progress reached the point where it listens to its orders.
        self._commanded = False
        # The messages the broker received, counted for the log.
        self.published = 0

    @property
    def encrypted(self) -> bool:
        """Whether what goes through the link is encrypted."""
        return self._broker.tls

    def reachable(self, grace: float) -> bool:
        """Whether the broker is there, or has been away for less than ``grace`` seconds."""
        return self.down_since is None or self._time.now() - self.down_since < grace

    def introduce(self, identity: Identity) -> None:
        """Say who opens the sessions: known once the agent has started."""
        self._identity = identity

    @property
    def identity(self) -> Identity:
        """Who opens the sessions."""
        if self._identity is None:
            raise RuntimeError("the link has no identity yet")
        return self._identity

    def open(self) -> aiomqtt.Client:
        """A session to enter, with the last will that says the agent is gone."""
        identity, broker = self.identity, self._broker
        return aiomqtt.Client(
            broker.host,
            broker.port,
            username=broker.username,
            password=broker.password,
            identifier=identity.identifier,
            will=aiomqtt.Will(identity.status_topic, OFFLINE, qos=1, retain=True),
            tls_context=ssl.create_default_context(cafile=broker.ca_file) if broker.tls else None,
            keepalive=30,
        )

    async def run(self, speaker: Speaker) -> None:
        """One session after the other, for as long as the agent runs.

        A session that ends is tried again after a delay that doubles up to the longest one,
        and returns to the first once a session listened to its orders: a broker that was
        reached is expected back at once. An error that is no MQTT error ends its session like
        any other and never the agent: what it hears and what it knows stay as they are.
        """
        delay = RECONNECT_FIRST
        while True:
            self._commanded = False
            ended, foreseen = "closed", True
            try:
                async with self.open() as client:
                    try:
                        await self._session(client, speaker)
                    except asyncio.CancelledError:
                        await self._say_offline(client)
                        raise
            except aiomqtt.MqttError as err:
                ended = type(err).__name__
            except Exception as err:  # noqa: BLE001 - whatever a session meets ends that session, never the agent
                ended, foreseen = type(err).__name__, False
            finally:
                if self.client is not None:
                    self.down_since = self._time.now()
                self.client = None
            if self._commanded:
                delay = RECONNECT_FIRST
            if foreseen:
                _LOGGER.warning("The MQTT session ended (%s); next attempt in %.0f s", ended, delay)
            else:
                _LOGGER.error("The MQTT session failed (%s); next attempt in %.0f s", ended, delay)
            await asyncio.sleep(delay)
            delay = min(delay * 2, RECONNECT_LONGEST)

    async def _say_offline(self, client: aiomqtt.Client) -> None:
        """Tell the broker that the agent stops, before the session is closed.

        The broker publishes the last will only for a session that broke. A service that stops
        closes its session cleanly, so it says ``offline`` itself: otherwise Home Assistant
        would go on reading it as available, and the clients it left as present.
        """
        with contextlib.suppress(aiomqtt.MqttError, TimeoutError):
            async with asyncio.timeout(GOODBYE):
                await client.publish(self.identity.status_topic, OFFLINE, qos=1, retain=True)

    async def _session(self, client: aiomqtt.Client, speaker: Speaker) -> None:
        """One session: what the broker kept, everything said, then the orders until it ends."""
        identity = self.identity
        await speaker.prepare(client)
        self.client = client
        self.down_since = None
        await speaker.announce(first=True)
        await client.publish(identity.status_topic, ONLINE, qos=1, retain=True)
        orders = speaker.orders()
        for topic in (*orders, *([identity.birth_topic] if identity.birth_topic else [])):
            await client.subscribe(topic, qos=1)
        self._commanded = True
        speaker.answering()
        async for message in client.messages:
            payload = message.payload.decode("utf-8", errors="replace") if isinstance(message.payload, bytes) else str(message.payload or "")
            topic = str(message.topic)
            if topic == identity.birth_topic:
                if payload == ONLINE:
                    _LOGGER.info("Home Assistant started; the discovery is sent again")
                    await speaker.announce(first=False)
                    await client.publish(identity.status_topic, ONLINE, qos=1, retain=True)
            elif (answer := orders.get(topic)) is not None:
                await answer(payload)

    async def publish(self, topic: str, payload: str) -> bool:
        """Publish a retained message, and say whether the broker received it.

        While no broker is connected nothing is sent: the next session publishes it all again.
        """
        client = self.client
        if client is None:
            return False
        try:
            await client.publish(topic, payload, qos=1, retain=True)
        except aiomqtt.MqttError as err:
            _LOGGER.debug("A publication was lost (%s); the next session publishes again", type(err).__name__)
            return False
        self.published += 1
        return True
