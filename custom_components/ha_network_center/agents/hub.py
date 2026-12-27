"""The agents as Network Center knows them now: what each one said, and what it is asked.

The hub holds what the links bring, whatever the link: it reads every message, says when
something changed, and sends an agent what it is asked for as long as the agent does not say
that it applies it. It decides nothing: the options hold the settings (``settings.py``), and
the readings of the network take what they need of the findings (``findings.py``).
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable, Collection, Coroutine, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Protocol

from homeassistant.core import callback
from homeassistant.helpers.event import async_track_time_interval

from .messages import FUNCTIONS, WIFI, AgentInfo, Asked, Device, is_agent_id, read_asked, read_found, read_info, read_skew
from .settings import AGENTS_LIMIT

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
# How often the links are looked after, and an agent that does not apply what it is asked is asked again.
LOOK_EVERY = timedelta(seconds=10)
ASK_AGAIN_SECONDS = 60.0
# How many MAC addresses one order to forget names.
FORGET_LIMIT = 200


class Link(Protocol):
    """A way to reach agents."""

    # The word the panel tells the link by.
    mode: str

    @property
    def connected(self) -> bool:
        """Whether what the link brought still holds: its other end is there."""

    async def look_after(self) -> None:
        """Open what is not open yet."""

    async def send(self, agent_id: str, order: str, payload: str) -> None:
        """Send one order; raises when it could not leave."""

    async def clear(self, agent_id: str) -> None:
        """Leave nothing of an agent on the link."""

    async def close(self) -> None:
        """Leave nothing open."""


@dataclass
class Agent:
    """One agent: what it last said."""

    agent_id: str
    link: Link
    # What it says of itself: there, or gone since a time that is known when it was seen to go.
    there: bool = False
    gone_at: float | None = None
    info: AgentInfo | None = None
    applied: Asked | None = None
    found: dict[str, tuple[Device, ...]] = field(default_factory=dict)
    # What it was last asked, and when.
    asked: tuple[Asked, float] | None = None
    # How late its clock is on Home Assistant's, in seconds, by the last message it wrote while it was listened to.
    skew: float = 0.0
    # Devices removed while it was away: it is told when it is back.
    to_forget: set[str] = field(default_factory=set)

    @property
    def online(self) -> bool:
        """Whether the agent is there, as far as its link can tell now."""
        return self.there and self.link.connected

    def works(self, function: str) -> bool:
        """Whether a function of the agent is at work now."""
        return self.online and self.info is not None and (state := self.info.functions.get(function)) is not None and state.state == "on"


class AgentHub:
    """Every agent of an entry, and the links that reach them."""

    def __init__(self, hass: HomeAssistant, changed: Callable[[], None], arrived: Callable[[], None],
                 wanted: Callable[[Agent], Asked | None], clock: Callable[[], float] = time.time) -> None:
        self.hass = hass
        # Called when something the panel shows changed, and when a device nobody had found appears.
        self._changed = changed
        self._arrived = arrived
        # What the settings ask of an agent; None for one that nobody ever set.
        self._wanted = wanted
        self._clock = clock
        self.agents: dict[str, Agent] = {}
        self.links: list[Link] = []
        # The agents that one link alone speaks for: those called with a key. What another link still says of them is old.
        self.owners: dict[str, Link] = {}
        self._stop: Callable[[], None] | None = None
        # What is under way for the agents, ended with the hub; None before it starts and once it is closed.
        self._tasks: set[asyncio.Task[None]] | None = None
        self._refused = 0
        self._failed: set[str] = set()

    # Its life ----------------------------------------------------------------------------------

    async def start(self, links: Collection[Link]) -> None:
        """Open the links, and look after them from now on."""
        self.links = list(links)
        self._tasks = set()
        self._stop = async_track_time_interval(self.hass, self._look, LOOK_EVERY)
        await self.look_after()

    async def close(self) -> None:
        """Close the links; the agents go on with what they were asked."""
        if self._stop is not None:
            self._stop()
            self._stop = None
        tasks, self._tasks = self._tasks or set(), None
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        links, self.links = self.links, []
        for link in links:
            await link.close()

    async def adopt(self, link: Link, agent_id: str) -> Link | None:
        """Speak with an agent through one link alone from now on; returns the link it was reached by."""
        former = self.owners.get(agent_id) or (agent.link if (agent := self.agents.get(agent_id)) is not None else None)
        self.owners[agent_id] = link
        self.links = [item for item in self.links if item is not former or item.mode != link.mode]
        self.links.append(link)
        return former

    @callback
    def _look(self, _now: datetime) -> None:
        self._soon(self.look_after(), "ha_network_center agents")

    def _soon(self, work: Coroutine[Any, Any, None], name: str) -> None:
        """Do something for the agents beside what is under way, unless the hub is closed."""
        if self._tasks is None:
            work.close()
            return
        task = self.hass.async_create_task(work, name)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def look_after(self) -> None:
        """Open what is not open, and ask again what is not applied."""
        for link in list(self.links):
            try:
                await link.look_after()
            except Exception as err:  # noqa: BLE001 - a link that cannot open is tried again at the next look
                self._tell_failure(link.mode, "open", err)
            else:
                self._failed.discard(f"{link.mode} open")
        await self.enforce()

    # What the agents say -------------------------------------------------------------------------

    @callback
    def take(self, link: Link, agent_id: str, what: str, payload: bytes, *, live: bool = True) -> None:
        """Read one message of an agent; one that is not ``live`` was written some time ago, and kept."""
        if not is_agent_id(agent_id) or self.owners.get(agent_id, link) is not link:
            return
        agent = self.agents.get(agent_id)
        if what == "status":
            self._status(agent, link, agent_id, payload)
            return
        if not payload and agent is None:
            return
        if agent is None and (agent := self._new(link, agent_id)) is None:
            return
        agent.link = link
        now = self._clock()
        if what == "info" and live and (skew := read_skew(payload, now)) is not None and skew != agent.skew:
            if bool(skew) != bool(agent.skew):
                _LOGGER.log(logging.WARNING if skew else logging.INFO, "The clock of an agent %s", "is not on time: its times are read with the difference"
                            if skew else "is on time again")
            agent.skew = skew
        if what == "info" and (info := read_info(payload, now, agent.skew)) is not None:
            changed, agent.info = info != agent.info, info
        elif what == "config" and (applied := read_asked(payload)) is not None:
            changed, agent.applied = applied != agent.applied, applied
        elif what.startswith("found/") and (function := what.removeprefix("found/")) in FUNCTIONS:
            self._found(agent, function, payload, now)
            return
        else:
            if what in ("info", "config") and payload:
                _LOGGER.debug("A message of an agent was set aside: kind=%s", what)
            return
        if changed:
            self._changed()
        self._enforce_soon()

    def _new(self, link: Link, agent_id: str) -> Agent | None:
        """An agent that was never heard, within what a home can hold."""
        if len(self.agents) >= AGENTS_LIMIT:
            if not self._refused:
                _LOGGER.warning("Agents left out: more than %d announce themselves", AGENTS_LIMIT)
            self._refused += 1
            return None
        agent = self.agents[agent_id] = Agent(agent_id, link)
        _LOGGER.info("Agent heard for the first time since the start: agents=%d, link=%s", len(self.agents), link.mode)
        return agent

    def _status(self, agent: Agent | None, link: Link, agent_id: str, payload: bytes) -> None:
        """Whether an agent is there; an empty word is what an agent that was removed leaves."""
        if payload == b"":
            if agent is not None:
                del self.agents[agent_id]
                self._changed()
            return
        if payload not in (b"online", b"offline") or (agent is None and (agent := self._new(link, agent_id)) is None):
            return
        there = payload == b"online"
        if agent.there and not there:
            agent.gone_at = self._clock()
        elif there:
            agent.gone_at = None
        if there != agent.there:
            _LOGGER.info("Agent %s: link=%s", "connected" if there else "gone", link.mode)
            agent.there = there
            # What it was asked while it was away may not have reached it.
            agent.asked = None
        agent.link = link
        self._changed()
        if there:
            # An agent says that it is there last: only now can it be told what it is asked.
            self._enforce_soon()

    def _enforce_soon(self) -> None:
        self._soon(self.enforce(), "ha_network_center agent settings")

    def _found(self, agent: Agent, function: str, payload: bytes, now: float) -> None:
        """What a function found, whole: it replaces what it had found before."""
        devices = read_found(function, payload, now, agent.skew) if payload else ()
        if devices is None:
            _LOGGER.debug("Findings of an agent were set aside: function=%s", function)
            return
        known = {device.mac for found in agent.found.values() for device in found}
        new = any(device.mac is not None and device.mac not in known for device in devices)
        agent.found[function] = devices
        self._changed()
        if new:
            self._arrived()

    # What they are asked ----------------------------------------------------------------------------

    async def enforce(self) -> None:
        """Send each agent that is there what it is asked, while it does not say that it applies it."""
        now = self._clock()
        for agent in list(self.agents.values()):
            if not agent.online or agent.applied is None or agent.info is None:
                continue
            if agent.to_forget:
                await self._forget(agent, agent.to_forget)
            if (wanted := self._wanted(agent)) is None:
                continue
            # What an older agent does not have is not asked of it.
            wanted = Asked(wanted.functions & frozenset(agent.info.functions), wanted.followed,
                           {key: value for key, value in wanted.settings.items() if key in agent.info.settings})
            if wanted == agent.applied or (agent.asked is not None and agent.asked[0] == wanted and now - agent.asked[1] < ASK_AGAIN_SECONDS):
                continue
            agent.asked = (wanted, now)
            if await self._send(agent, "config", wanted.message()):
                _LOGGER.info("Agent asked: functions=%s, followed=%d, settings=%d", ",".join(sorted(wanted.functions)) or "none",
                             len(wanted.followed), len(wanted.settings))
            else:
                agent.asked = None

    async def check(self, agent_id: str, function: str) -> bool:
        """Ask an agent to look again whether a function is possible; whether the order left."""
        agent = self.agents.get(agent_id)
        return agent is not None and agent.online and function in FUNCTIONS and await self._send(agent, "check", function)

    async def forget(self, macs: Collection[str]) -> bool:
        """Have every agent erase removed devices; whether each one that found them was told.

        An agent that is away is told when it is back: until then what it left names them still.
        """
        gone, told = set(macs), True
        for agent in list(self.agents.values()):
            if named := gone & {device.mac for found in agent.found.values() for device in found if device.mac}:
                told = await self._forget(agent, named) and told
        return told

    async def _forget(self, agent: Agent, macs: Collection[str]) -> bool:
        """Have one agent erase devices, now or once it is back; whether it was told now."""
        named = sorted(macs)
        heard = agent.online
        for start in range(0, len(named), FORGET_LIMIT):
            heard = heard and await self._send(agent, "forget", json.dumps(named[start:start + FORGET_LIMIT]))
        if heard:
            agent.to_forget.difference_update(named)
            agent.found = {function: tuple(device for device in found if device.mac not in named) for function, found in agent.found.items()}
        else:
            agent.to_forget.update(named)
        return heard

    async def clear_on(self, link: Link, agent_id: str) -> bool:
        """Leave nothing of an agent on a link it no longer uses."""
        return await self._try(link, "clear", link.clear(agent_id))

    async def remove(self, agent_id: str) -> bool:
        """Leave nothing of an agent on its link; False when it could not be cleared."""
        if (agent := self.agents.get(agent_id)) is None or not await self._try(agent.link, "clear", agent.link.clear(agent_id)):
            return False
        if self.owners.pop(agent_id, None) is not None:
            self.links = [link for link in self.links if link is not agent.link]
        return True

    async def _send(self, agent: Agent, order: str, payload: str) -> bool:
        return await self._try(agent.link, order, agent.link.send(agent.agent_id, order, payload))

    async def _try(self, link: Link, what: str, work: Awaitable[None]) -> bool:
        """Do something through a link; a failure is told once by its type."""
        try:
            await work
        except Exception as err:  # noqa: BLE001 - what an agent is asked is asked again; the caller tells the rest
            self._tell_failure(link.mode, what, err)
            return False
        self._failed.discard(f"{link.mode} {what}")
        return True

    def _tell_failure(self, mode: str, what: str, err: Exception) -> None:
        if f"{mode} {what}" not in self._failed:
            self._failed.add(f"{mode} {what}")
            _LOGGER.warning("Agents could not be reached: link=%s, step=%s, error=%s", mode, what, type(err).__name__)

    # What the rest of Network Center reads -------------------------------------------------------------

    def listeners(self) -> Mapping[str, str]:
        """The agent each Wi-Fi listener runs in, by listener."""
        return {agent.info.listener: agent.agent_id for agent in self.agents.values()
                if agent.info is not None and agent.info.listener is not None and WIFI in agent.info.functions}
