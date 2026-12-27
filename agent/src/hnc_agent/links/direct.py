"""The direct link: the agent waits for Network Center, which calls it with the key both share.

Nothing goes in clear and nobody answers without the key: the connection is TLS 1.3 with a
pre-shared key (RFC 8446), which proves each end to the other in the handshake itself, without
a certificate to make, to renew or to accept. A caller without the key gets no byte of the agent.

- Only addresses the Internet cannot reach are answered: another caller is dropped before the handshake.
- After a handshake that failed, the next one of that caller waits a while, longer each time.
- One session at a time: a second one is refused while the first holds.

A session is one WebSocket. Each text frame is one message, the topic it would have on the
broker on its first line and the payload after it, so that whatever speaks through a link says
the same thing on both. What a broker keeps, Network Center keeps here: it opens the session
with it, in one frame named ``kept``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import socket
import ssl
from collections import Counter
from collections.abc import Callable, Sequence
from typing import cast

from aiohttp import WSCloseCode, WSMsgType, web

from ..core.clock import Clock
from ..core.config import Direct
from ..core.logs import span
from ..probes.networks import is_off_internet
from . import OFFLINE, ONLINE
from .link import Identity, Speaker, matches

_LOGGER = logging.getLogger(__name__)
# The frame that opens a session.
KEPT = "kept"
# The longest frame read: what Network Center kept of an agent and of its Wi-Fi listener, or one order.
LONGEST_FRAME = 4 * 1024 * 1024
# How long a caller has to prove itself, then to say what was kept.
HANDSHAKE, OPENING = 5.0, 10.0
# How often a session is checked to be alive.
HEARTBEAT = 20.0
# How long the next handshake of a caller that failed waits, doubled each time up to the longest.
WAIT_FIRST, WAIT_LONGEST = 1.0, 10.0
# How many callers are kept in mind, and how many may be proving themselves at once, from one address and in all.
CALLERS, GREETED_EACH, GREETED = 64, 3, 8
# How long before a port that is taken is tried again.
PORT_EVERY = 30.0
# How long the last messages of a session may take, and how many orders may wait for their answer.
GOODBYE, WAITING_ORDERS = 2.0, 64


def tls_context(key: bytes) -> ssl.SSLContext:
    """TLS 1.3 with the key and nothing else: no certificate, and no session to take up again."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.num_tickets = 0
    # The name the caller gives itself says nothing: only the key counts.
    context.set_psk_server_callback(lambda _identity: key, "network-center-agent")
    return context


class DirectSession:
    """One session with Network Center: its socket, and what Network Center kept of the last one."""

    def __init__(self, opened: web.WebSocketResponse) -> None:
        self._socket = opened
        self._kept: dict[str, str] = {}
        self.closed = asyncio.Event()

    async def open(self) -> bool:
        """Read what was kept, which Network Center says first; whether it did."""
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(OPENING):
                message = await self._socket.receive()
            if message.type is WSMsgType.TEXT and message.data.startswith(f"{KEPT}\n"):
                try:
                    kept = json.loads(message.data.removeprefix(f"{KEPT}\n"))
                except (ValueError, RecursionError):
                    return False
                if isinstance(kept, dict):
                    self._kept = {topic: payload for topic, payload in kept.items() if isinstance(payload, str) and payload}
                    return True
        return False

    async def read_kept(self, topics: Sequence[str]) -> tuple[list[tuple[str, bytes]], bool]:
        """What Network Center kept under ``topics``: it was all said when the session opened."""
        return [(topic, payload.encode()) for topic, payload in self._kept.items() if matches(topic, topics)], False

    async def say(self, topic: str, payload: str) -> bool:
        """Send one message; whether it left."""
        try:
            await self._socket.send_str(f"{topic}\n{payload}")
        except (OSError, RuntimeError):
            return False
        return True

    async def close(self, code: WSCloseCode) -> None:
        """End the session."""
        await self._socket.close(code=code)


class DirectLink:
    """The sessions of one speaker, on the connection the whole agent shares."""

    where = "Network Center"
    encrypted = True

    def __init__(self, server: DirectServer) -> None:
        self._server = server
        self._identity: Identity | None = None
        self._session: DirectSession | None = None
        self._orders: asyncio.Queue[tuple[str, str]] = asyncio.Queue(WAITING_ORDERS)
        self.published = 0

    @property
    def connected(self) -> bool:
        """Whether a session is open."""
        return self._session is not None

    def reachable(self, _grace: float) -> bool:
        """Whether the agent waits for Network Center: whether that one calls is not for the agent to say."""
        return self._server.listening

    def introduce(self, identity: Identity) -> None:
        """Say who opens the sessions: known once the agent has started."""
        self._identity = identity

    def take(self, topic: str, payload: str) -> None:
        """Keep an order for the speaker, in its turn; one too many ends the session."""
        self._orders.put_nowait((topic, payload))

    async def run(self, speaker: Speaker) -> None:
        """One session after the other, for as long as the speaker runs.

        An error of the speaker ends the session and never the agent: Network Center calls again.
        """
        self._server.links.append(self)
        try:
            while True:
                session = await self._server.session()
                try:
                    async with asyncio.TaskGroup() as group:
                        work = group.create_task(self._serve(session, speaker))
                        await session.closed.wait()
                        work.cancel()
                except* Exception as failed:
                    _LOGGER.error("The direct session failed (%s)", ", ".join(sorted({type(err).__name__ for err in failed.exceptions})))
                    await session.close(WSCloseCode.INTERNAL_ERROR)
                    await session.closed.wait()
                finally:
                    self._session = None
                    # An order belongs to the session that brought it.
                    self._orders = asyncio.Queue(WAITING_ORDERS)
        finally:
            self._server.links.remove(self)

    async def _serve(self, session: DirectSession, speaker: Speaker) -> None:
        """One session: what was kept, everything said, then the orders until it ends."""
        if self._identity is None:
            raise RuntimeError("the link has no identity yet")
        status = self._identity.status_topic
        await speaker.prepare(session)
        self._session = session
        try:
            await speaker.announce(first=True)
            await session.say(status, ONLINE)
            orders = speaker.orders()
            speaker.answering()
            while True:
                topic, payload = await self._orders.get()
                if (answer := orders.get(topic)) is not None:
                    await answer(payload)
        except asyncio.CancelledError:
            # The speaker stops while the session goes on: the Wi-Fi listener was turned off.
            if not session.closed.is_set():
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(GOODBYE):
                        await session.say(status, OFFLINE)
            raise

    async def publish(self, topic: str, payload: str) -> bool:
        """Say something Network Center keeps, and whether it left."""
        session = self._session
        if session is None or not await session.say(topic, payload):
            return False
        self.published += 1
        return True


class DirectServer:
    """The one port Network Center calls, and the session it holds."""

    def __init__(self, direct: Direct, clock: Clock) -> None:
        self._direct = direct
        self._time = clock
        self.links: list[DirectLink] = []
        self.listening = False
        # The session in progress; it is given to the speakers once it opened as it should.
        self._session: DirectSession | None = None
        self._opened: DirectSession | None = None
        self._opening = asyncio.Event()
        # The callers that failed to prove themselves: how many times in a row, and until when their next handshake waits.
        self._refused: dict[str, tuple[int, float]] = {}
        self._greeted: Counter[str] = Counter()
        # Set each time a caller is done proving itself: the next one may then be taken.
        self._room = asyncio.Event()

    def new_link(self) -> DirectLink:
        """A link for one speaker."""
        return DirectLink(self)

    async def session(self) -> DirectSession:
        """The session in progress, waiting for one to open."""
        while self._opened is None:
            self._opening.clear()
            await self._opening.wait()
        return self._opened

    async def run(self) -> None:
        """Answer Network Center for as long as the agent runs."""
        application = web.Application()
        application.router.add_get("/", self._hold)
        runner = web.AppRunner(application, handle_signals=False, access_log=None, shutdown_timeout=1)
        await runner.setup()
        server = cast("Callable[[], asyncio.Protocol]", runner.server)
        told = False
        try:
            while True:
                try:
                    waiting = self._listen()
                except OSError:
                    if not told:
                        told = True
                        _LOGGER.error("The port of the direct connection is taken by another program; it is tried again every %s", span(PORT_EVERY))
                    await asyncio.sleep(PORT_EVERY)
                    continue
                with waiting:
                    self.listening = True
                    _LOGGER.info("Waiting for Network Center on the port of the direct connection")
                    await self._accept(waiting, server)
        finally:
            self.listening = False
            if self._session is not None:
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(GOODBYE):
                        await self._session.close(WSCloseCode.GOING_AWAY)
            await runner.cleanup()

    def _listen(self) -> socket.socket:
        waiting = socket.create_server(("0.0.0.0", self._direct.port), backlog=16)  # noqa: S104 - a caller from the Internet is dropped
        waiting.setblocking(False)
        return waiting

    async def _accept(self, waiting: socket.socket, server: Callable[[], asyncio.Protocol]) -> None:
        """Take each caller that may be answered through the handshake."""
        loop, context = asyncio.get_running_loop(), tls_context(self._direct.key)
        async with asyncio.TaskGroup() as group:
            while True:
                # While as many callers as may be are proving themselves, the next ones wait where the kernel keeps
                # them. Dropped, a caller with the right key would read the drop as its key being refused.
                while self._greeted.total() >= GREETED:
                    self._room.clear()
                    await self._room.wait()
                try:
                    caller, (address, _port) = await loop.sock_accept(waiting)
                except OSError:
                    # The machine has no room for one more connection: it will.
                    await asyncio.sleep(WAIT_FIRST)
                    continue
                if self._welcome(address):
                    self._greeted[address] += 1
                    group.create_task(self._greet(caller, address, context, server))
                else:
                    caller.close()

    def _welcome(self, address: str) -> bool:
        """Whether a caller is answered: not from the Internet, and a few at a time from one address.

        A caller is only taken while there is room for one more in all (see ``_accept``); one address that
        opens more handshakes at once than it may is the one that is turned away.
        """
        return is_off_internet(address) and self._greeted[address] < GREETED_EACH and self._greeted.total() < GREETED

    async def _greet(self, caller: socket.socket, address: str, context: ssl.SSLContext, server: Callable[[], asyncio.Protocol]) -> None:
        """The handshake with one caller: with the key it goes on, without it its next one waits."""
        loop = asyncio.get_running_loop()
        try:
            if (wait := self._refused.get(address, (0, 0.0))[1] - self._time.now()) > 0:
                await asyncio.sleep(wait)
            await loop.connect_accepted_socket(server, caller, ssl=context, ssl_handshake_timeout=HANDSHAKE)
        except ConnectionError:
            # It left by itself: that proves nothing of its key.
            caller.close()
        except (OSError, TimeoutError):
            caller.close()
            times = self._refused.pop(address, (0, 0.0))[0] + 1
            wait = min(WAIT_FIRST * 2 ** (times - 1), WAIT_LONGEST) if times < 16 else WAIT_LONGEST
            while len(self._refused) >= CALLERS:
                del self._refused[next(iter(self._refused))]
            self._refused[address] = (times, self._time.now() + wait)
            # Told once in a row: a caller that insists fills no log.
            _LOGGER.log(logging.WARNING if times == 1 else logging.DEBUG, "A caller without the right key was refused: times=%d", times)
        else:
            self._refused.pop(address, None)
        finally:
            self._greeted[address] -= 1
            self._greeted += Counter()
            self._room.set()

    async def _hold(self, request: web.Request) -> web.StreamResponse:
        """One session, for as long as it lasts."""
        if self._session is not None:
            raise web.HTTPConflict
        opened = web.WebSocketResponse(heartbeat=HEARTBEAT, max_msg_size=LONGEST_FRAME, compress=False)
        session = self._session = DirectSession(opened)
        try:
            await opened.prepare(request)
            if not await session.open():
                _LOGGER.warning("The session was refused: it did not open as Network Center does")
                await session.close(WSCloseCode.PROTOCOL_ERROR)
                return opened
            self._opened = session
            self._opening.set()
            async for message in opened:
                if message.type is WSMsgType.TEXT:
                    self._deliver(*message.data.partition("\n")[::2])
        except asyncio.QueueFull:
            _LOGGER.warning("The session was ended: more orders came than the agent can answer")
            await session.close(WSCloseCode.POLICY_VIOLATION)
        finally:
            self._session = self._opened = None
            session.closed.set()
            _LOGGER.info("The session with Network Center ended")
        return opened

    def _deliver(self, topic: str, payload: str) -> None:
        for link in self.links:
            link.take(topic, payload)
