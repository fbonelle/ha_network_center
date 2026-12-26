"""An agent that Network Center calls itself, with the key both share.

For an agent on another network, that no broker reaches. The connection is TLS 1.3 with a
pre-shared key (RFC 8446): each end proves itself in the handshake, nothing goes in clear, and
no certificate has to be made or accepted. One link is one agent. It is called for as long as
it is configured: again after a wait that grows while it does not answer.

A session is one WebSocket. Each text frame is one message: the topic it would have on the
broker on its first line, then the payload. What a broker keeps is kept here, and given back
when a session opens, in one frame named ``kept``: an agent that restarts goes on.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import re
import secrets
import ssl
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import aiohttp
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from ..probes.networks import is_off_internet
from ..sources.direct_listeners import DirectListener
from ..sources.listeners import COMMAND_ROOT, SLOT_SIZE
from .messages import MESSAGE_LIMIT, ROOT, is_agent_id

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .hub import AgentHub

_LOGGER = logging.getLogger(__name__)
# A key as Network Center writes it: 256 random bits.
KEY_BYTES = 32
_KEY = re.compile(r"[A-Za-z0-9_-]{43}")
# How long an agent has to answer a call: it makes a caller that has just failed wait up to ten seconds
# (docs/agent-contract.md). Then how often a session is checked to be alive.
ANSWER_SECONDS, HEARTBEAT_SECONDS = 20.0, 20.0
# How long before an agent that does not answer is called again, doubled each time up to the longest.
WAIT_FIRST, WAIT_LONGEST = 1.0, 60.0
SEND_TIMEOUT_SECONDS = 10.0
# How long an agent that is being added has to say who it is, once called.
VERIFY_SECONDS = 30.0
# How many topics are kept of one agent, and how many characters in all: far more than an agent
# and its listener have to say, and less than an agent takes back when a session opens.
KEPT_LIMIT, KEPT_SIZE = 4096, 524_288
# How many messages wait while an agent is being verified.
WAITING_LIMIT = 256
# Why an agent is not reached: nobody answers there, the key is not its key, or another Home Assistant holds it.
UNREACHABLE, REFUSED, BUSY = "unreachable", "refused", "busy"


def new_key() -> str:
    """A key for one agent."""
    return secrets.token_urlsafe(KEY_BYTES)


def read_key(written: str) -> bytes | None:
    """The bytes of a key, or None when it is none."""
    return base64.urlsafe_b64decode(written + "=") if _KEY.fullmatch(written) else None


@dataclass(frozen=True, slots=True)
class Target:
    """Where an agent is called, and with which key."""

    address: str
    port: int
    # Left out of what the object says of itself: a key is never written anywhere.
    key: str = field(repr=False)

    @property
    def usable(self) -> bool:
        """Whether an agent can be called there: at an address the Internet cannot reach."""
        return is_off_internet(self.address) and 0 < self.port < 65_536 and read_key(self.key) is not None


def tls_context(key: str) -> ssl.SSLContext:
    """TLS 1.3 with the key alone: no authority is loaded, so that no certificate is ever accepted instead of it."""
    secret = read_key(key)
    if secret is None:
        raise ValueError("not a key")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.check_hostname = False
    context.verify_mode = ssl.CERT_REQUIRED
    context.set_psk_client_callback(lambda _hint: ("network-center", secret))
    return context


class DirectLink:
    """The sessions with one agent, one after the other."""

    mode = "direct"

    def __init__(self, hass: HomeAssistant, hub: AgentHub, target: Target, agent_id: str | None, changed: Callable[[], None],
                 listener_told: Callable[[], None] = lambda: None) -> None:
        self.hass = hass
        self.hub = hub
        self.target = target
        # The agent, once it has said its name; before that nothing it says reaches the hub.
        self.agent_id = agent_id
        self.accepted = agent_id is not None
        self.trouble: str | None = None
        # What the agent said and keeps, by topic, as a broker holds it.
        self.kept: dict[str, str] = {}
        self._kept_size = 0
        # The Wi-Fi listener that runs in the agent, once it has said something here.
        self.listener: DirectListener | None = None
        self._changed = changed
        self._listener_told = listener_told
        self._socket: aiohttp.ClientWebSocketResponse | None = None
        self._task: asyncio.Task[None] | None = None
        # Whether it was closed: the look that comes round for every link then leaves it so.
        self._closed = False
        self._waiting: list[tuple[str, str]] = []
        # Set when a call ended, one way or the other, or when the agent has said who it is.
        self._answered = asyncio.Event()
        self._told = False

    # Its life ------------------------------------------------------------------------------------

    @property
    def connected(self) -> bool:
        """Whether a session is open."""
        return self._socket is not None

    async def look_after(self) -> None:
        """Call the agent from now on, once; one that was closed calls nobody."""
        if not self._closed and (self._task is None or self._task.done()):
            self._task = self.hass.async_create_background_task(self._run(), "ha_network_center agent connection")

    async def close(self) -> None:
        """End the session and call no more, unless it is opened again."""
        self._closed = True
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        # Whoever waits for its answer has it: there will be none.
        self._answered.set()

    async def reopen(self) -> None:
        """Call the agent again after a close."""
        self._closed = False
        await self.look_after()

    async def verify(self) -> str | None:
        """Call an agent that is being added: None once it has said who it is, else why it is not reached."""
        await self.look_after()
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(VERIFY_SECONDS):
                await self._answered.wait()
        return None if self.agent_id is not None else self.trouble or UNREACHABLE

    def accept(self) -> None:
        """Take the agent in: what it said while it was verified, then whatever it says."""
        self.accepted = True
        waiting, self._waiting = self._waiting, []
        for topic, payload in waiting:
            self._deliver(topic, payload)

    # One session after the other -------------------------------------------------------------------

    async def _run(self) -> None:
        wait = WAIT_FIRST
        while True:
            before = self.trouble
            try:
                if await self._session():
                    wait = WAIT_FIRST
            except (aiohttp.ClientError, OSError, TimeoutError) as err:
                self.trouble = _reason(err)
                if not self._told:
                    self._told = True
                    _LOGGER.warning("Agent not reached: link=direct, reason=%s, error=%s", self.trouble, type(err).__name__)
            except Exception as err:  # noqa: BLE001 - whatever an agent says, it is called again, and nothing it wrote is logged
                self.trouble = UNREACHABLE
                _LOGGER.error("The session with an agent failed: link=direct, error=%s", type(err).__name__)
            self._answered.set()
            if self.trouble != before:
                self._changed()
            await asyncio.sleep(wait)
            wait = min(wait * 2, WAIT_LONGEST)

    async def _session(self) -> bool:
        """One session, until it ends; whether the agent said something in it."""
        spoke = False
        session = async_get_clientsession(self.hass)
        async with asyncio.timeout(ANSWER_SECONDS) as bound, session.ws_connect(
                f"wss://{self.target.address}:{self.target.port}/", ssl=tls_context(self.target.key), heartbeat=HEARTBEAT_SECONDS,
                timeout=aiohttp.ClientWSTimeout(ws_close=SEND_TIMEOUT_SECONDS), max_msg_size=MESSAGE_LIMIT + 1024) as opened:
            await opened.send_str("kept\n" + json.dumps(
                {topic: payload for topic, payload in self.kept.items() if _worth_giving_back(topic)}, ensure_ascii=False))
            bound.reschedule(None)
            self._socket, self.trouble, self._told = opened, None, False
            try:
                async for message in opened:
                    if message.type is aiohttp.WSMsgType.TEXT:
                        spoke = True
                        self._read(message.data)
            finally:
                self._socket = None
                if self.accepted and self.agent_id is not None:
                    self.hub.take(self, self.agent_id, "status", b"offline")
        return spoke

    @callback
    def _read(self, frame: str) -> None:
        """One message of the agent: kept as a broker keeps it, then read."""
        topic, _, payload = frame.partition("\n")
        self.keep(topic, payload)
        if self.accepted:
            self._deliver(topic, payload)
            return
        if len(self._waiting) < WAITING_LIMIT:
            self._waiting.append((topic, payload))
        agent_id, _, what = topic.removeprefix(f"{ROOT}/").partition("/")
        if self.agent_id is None and what == "info" and topic.startswith(f"{ROOT}/") and is_agent_id(agent_id):
            self.agent_id = agent_id
            self._answered.set()

    def keep(self, topic: str, payload: str) -> None:
        """Keep the last message of a topic, or forget it once it is empty.

        What an agent finds is said anew at each session, and is the bulk of what it says; what
        its listener would announce to a broker is of no use here.
        """
        self._kept_size -= len(topic) + len(former) if (former := self.kept.pop(topic, None)) is not None else 0
        size = len(topic) + len(payload)
        if payload and topic.startswith((f"{ROOT}/", f"{COMMAND_ROOT}/")) and "/found/" not in topic and (
                len(self.kept) < KEPT_LIMIT and self._kept_size + size <= KEPT_SIZE):
            self.kept[topic] = payload
            self._kept_size += size

    def _deliver(self, topic: str, payload: str) -> None:
        own = f"{ROOT}/{self.agent_id}/"
        if topic.startswith(own) and self.agent_id is not None:
            self.hub.take(self, self.agent_id, topic.removeprefix(own), payload.encode())
        elif topic.startswith(f"{COMMAND_ROOT}/"):
            self._hear_listener(*topic.removeprefix(f"{COMMAND_ROOT}/").partition("/")[::2], payload)

    def _hear_listener(self, listener_id: str, what: str, payload: str) -> None:
        """One message of the Wi-Fi listener that runs in the agent, named after its card."""
        if not is_agent_id(listener_id):
            return
        if self.listener is None or self.listener.listener_id != listener_id:
            self.listener = DirectListener(listener_id, lambda: self.connected, self.tell)
        self.listener.take(what, payload)
        if what == "status" or what.startswith(("bssids/", "follow")):
            self._listener_told()

    # What it is told --------------------------------------------------------------------------------

    async def send(self, agent_id: str, order: str, payload: str) -> None:
        """Send one order in the session in progress."""
        if agent_id != self.agent_id:
            raise ConnectionError("no session with this agent")
        await self.tell(f"{ROOT}/{agent_id}/{order}/set", payload)

    async def tell(self, topic: str, payload: str) -> None:
        """Send one message in the session in progress."""
        if self._socket is None:
            raise ConnectionError("no session with this agent")
        async with asyncio.timeout(SEND_TIMEOUT_SECONDS):
            await self._socket.send_str(f"{topic}\n{payload}")

    async def forget(self, macs: Collection[str]) -> bool:
        """Erase clients that were removed from its Wi-Fi listener; whether it was told."""
        if self.listener is None or not (named := sorted(self.listener.clients().intersection(macs))):
            return True
        base = f"{COMMAND_ROOT}/{self.listener.listener_id}"
        self.listener.forget(named)
        for mac in named:
            for leaf in ("state", "attributes"):
                self.keep(f"{base}/client/{mac.replace(':', '')}/{leaf}", "")
        try:
            for start in range(0, len(named), SLOT_SIZE):
                await self.tell(f"{base}/forget/set", " ".join(mac.replace(":", "") for mac in named[start:start + SLOT_SIZE]))
        except (OSError, TimeoutError):
            return False
        return True

    async def clear(self, agent_id: str) -> None:
        """Forget the agent: nothing of it lies anywhere else than here."""
        await self.close()
        self.kept.clear()
        self._kept_size = 0
        self.hub.take(self, agent_id, "status", b"")


def _worth_giving_back(topic: str) -> bool:
    """Whether an agent takes a message back when it restarts: what it says of itself is said anew."""
    return not topic.endswith(("/info", "/status"))


def _reason(err: Exception) -> str:
    """Why a call failed."""
    if isinstance(err, aiohttp.WSServerHandshakeError):
        return BUSY if err.status == 409 else REFUSED
    cause = err.os_error if isinstance(err, aiohttp.ClientConnectorError) else err
    # An agent ends a handshake that fails without a word: somebody listens there, and does not take this key.
    dropped = isinstance(cause, (ssl.SSLError, ConnectionResetError, ConnectionAbortedError, BrokenPipeError, aiohttp.ServerDisconnectedError))
    return REFUSED if dropped else UNREACHABLE
