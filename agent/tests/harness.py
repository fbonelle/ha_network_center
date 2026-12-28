"""What the tests give the agent in place of a broker, of a Wi-Fi card and of a raw socket.

A run of the service is then the real one, from its start to its stop: only the three things
that need a network or a card are not. ``quicken`` shortens its waits, which count in seconds.
"""

from __future__ import annotations

import base64
import asyncio
import contextlib
import ctypes
import dataclasses
import json
import unittest
from collections.abc import AsyncIterator, Callable, Iterator
from ipaddress import IPv4Interface
from pathlib import Path
from typing import Any
from unittest import mock

import aiomqtt
import jsonschema
from hnc_agent.core.config import Config, load
from hnc_agent import agent
from hnc_agent import service as service_module
from hnc_agent.core import function, host
from hnc_agent.core.clock import Clock
from hnc_agent.core.host import Host, Network
from hnc_agent.links import mqtt
from hnc_agent.links.mqtt import MqttLink
from hnc_agent.service import Service
from hnc_agent.wifi import check, delays, listener
from hnc_agent.wifi.capture import Event
from hnc_agent.wifi.listener import WifiListener
from hnc_agent.wifi.radio import RadioError

LISTENER = "02005e00ff01"
BASE = f"ha_network_center/listener/{LISTENER}"
PREFIX = f"homeassistant/text/hnc_listener_{LISTENER}"


_CONTRACT = json.loads((Path(__file__).resolve().parents[1] / "agent.schema.json").read_text(encoding="utf-8"))["$defs"]


def follows_contract(message: str, payload: Any) -> None:
    """Raise unless what the agent says follows its contract (docs/agent-contract.md), ``message`` being the end of its topic."""
    jsonschema.Draft202012Validator({"$defs": _CONTRACT, "$ref": "#/$defs/" + message.replace("/", "~1")},
                                    format_checker=jsonschema.FormatChecker()).validate(payload)


class Message:
    def __init__(self, topic: str, payload: str | bytes | None) -> None:
        self.topic = topic
        self.payload = payload.encode() if isinstance(payload, str) else payload


class Broker:
    """A broker session: it records what is published and delivers the commands it is given."""

    def __init__(self, fail_first: int = 0) -> None:
        self.published: list[tuple[str, str]] = []
        self.subscribed: list[str] = []
        self.sessions = 0
        self._fail = fail_first
        self._inbox: asyncio.Queue[Message | None] = asyncio.Queue()

    async def __aenter__(self) -> Broker:
        self.sessions += 1
        if self.sessions <= self._fail:
            raise aiomqtt.MqttError("refused")
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None

    async def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
        # Whatever a test makes the agent say, it says it as its contract writes it.
        said = topic.removeprefix(f"{AGENT_BASE}/")
        if payload and said in _CONTRACT:
            told = json.loads(payload)
            if "wifi_dwell_ms" in told.get("settings", {}):
                # The tests stay on a channel for less time than anybody may ask.
                told["settings"]["wifi_dwell_ms"] = max(120, told["settings"]["wifi_dwell_ms"])
            follows_contract(said, told)
        self.published.append((topic, payload))

    async def subscribe(self, topic: str, qos: int = 0) -> None:
        self.subscribed.append(topic)

    async def unsubscribe(self, topic: str) -> None:
        self.subscribed.remove(topic)

    def send(self, topic: str, payload: str | bytes | None) -> None:
        self._inbox.put_nowait(Message(topic, payload))

    def drop(self) -> None:
        """End the session, as a broker that goes away does."""
        self._inbox.put_nowait(None)

    @property
    def messages(self) -> AsyncIterator[Message]:
        async def stream() -> AsyncIterator[Message]:
            while (message := await self._inbox.get()) is not None:
                yield message
            raise aiomqtt.MqttError("connection lost")

        return stream()

    def last(self, topic: str) -> str | None:
        found = [payload for name, payload in self.published if name == topic]
        return found[-1] if found else None


class KeepingBroker(Broker):
    """A broker that keeps what is retained, and hands it over to whoever subscribes, as a real one does."""

    def __init__(self, kept: dict[str, str] | None = None) -> None:
        super().__init__()
        self.kept = dict(kept or {})

    async def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
        await super().publish(topic, payload, qos, retain)
        if retain and payload:
            self.kept[topic] = payload
        elif retain:
            self.kept.pop(topic, None)

    async def subscribe(self, topic: str, qos: int = 0) -> None:
        await super().subscribe(topic, qos)
        for name, payload in sorted(self.kept.items()):
            if mqtt_matches(topic, name):
                self.send(name, payload)


def mqtt_matches(wanted: str, topic: str) -> bool:
    """Whether a topic follows a filter: ``+`` stands for one part, a final ``#`` for all that follows."""
    parts, found = wanted.split("/"), topic.split("/")
    if parts[-1] == "#":
        parts, found = parts[:-1], found[:len(parts) - 1]
    return len(parts) == len(found) and all(part in ("+", item) for part, item in zip(parts, found, strict=True))


class FakeCard:
    def __init__(self, refuse: frozenset[int] = frozenset(), broken: bool = False, widest: int = 160) -> None:
        self.tuned: list[int] = []
        # Every tuning as it was asked (frequency, width, centre), and the widest channel the card accepts.
        self.asked: list[tuple[int, int, int | None]] = []
        self._widest = widest
        self.monitor: list[str] = []
        self._refuse, self._broken = refuse, broken

    interface = "wl0"

    def exists(self) -> bool:
        return True

    def is_wifi(self) -> bool:
        return True

    def blocked(self) -> str | None:
        return None

    async def knows_monitor(self) -> bool | None:
        return True

    def mac(self) -> str:
        return "02:00:5e:00:ff:01"

    async def frequencies(self) -> tuple[int, ...]:
        if self._broken:
            raise RadioError("the card lists no frequency")
        return (2412, 5240)

    async def enter_monitor(self) -> None:
        self.monitor.append("enter")

    async def leave_monitor(self) -> None:
        self.monitor.append("leave")

    async def tune(self, frequency: int, width: int = 20, centre: int | None = None) -> None:
        self.asked.append((frequency, width, centre))
        if frequency in self._refuse or width > self._widest:
            raise RadioError("refused")
        self.tuned.append(frequency)


class FakeCapture:
    """Stands for the raw socket: the test delivers the frames itself."""

    last: FakeCapture | None = None

    def __init__(self, interface: str, deliver: Callable[[list[Event]], None]) -> None:
        self._deliver, self.running, self.opened, self.closed = deliver, False, False, False
        self.openings = 0
        self.frames = 0
        # Frames the kernel dropped, as the capture reports them; how many times it was opened.
        self.lost = 0
        self.opens = 0
        self.declared: frozenset[str] = frozenset()
        type(self).last = self

    def deliver(self, *events: Event) -> None:
        """What one reading of the card says."""
        self._deliver(list(events))

    def open(self, declared: frozenset[str]) -> None:
        self.declared, self.running, self.opened = declared, True, True
        self.openings += 1
        self.opens += 1

    def dropped(self) -> int:
        return self.lost

    def set_declared(self, declared: frozenset[str]) -> None:
        self.declared = declared

    def close(self) -> None:
        self.running, self.closed = False, True


def in_session(broker: Broker) -> bool:
    """Whether the service has restored its last run and now listens to its commands."""
    return f"{BASE}/bssids/1/set" in broker.subscribed


async def until(condition: Callable[[], Any], what: str) -> None:
    for _ in range(400):
        if condition():
            return
        await asyncio.sleep(0.005)
    raise AssertionError("never happened: " + what)


# The host of a run in a test: one private network, whose router is known.
HOST = Host("eth0", "02:00:5e:00:aa:01",
            (Network("eth0", "02:00:5e:00:aa:01", IPv4Interface("192.168.1.5/24"), "192.168.1.1", "02:00:5e:00:bb:01"),), frozenset({"eth0"}))
# The key of the direct connection in the tests, and as its file holds it.
DIRECT_KEY = bytes(range(32))
WRITTEN_KEY = base64.urlsafe_b64encode(DIRECT_KEY).decode().rstrip("=")
AGENT = "02005e00aa01"
AGENT_BASE = f"ha_network_center/agent/{AGENT}"

# The waits of a run in a test, in seconds. The longest reading of what the broker kept is a bound a
# test never waits for, since a silent broker ends the reading: short, it would cut that reading, and
# lose what the test had kept, whenever the machine stops for a moment.
QUICK = {"TICK": 0.01, "HEALTH_EVERY": 0.01, "KEPT_QUIET": 0.01, "KEPT_LONGEST": 5.0, "RECONNECT_FIRST": 0.01, "RECONNECT_LONGEST": 0.02,
         "GATHER": 0.001, "SPACED": 0.001, "AGAIN_FIRST": 0.02, "AGAIN_LONGEST": 0.04}
# Where the waits are written.
_CLOCKS = (delays, mqtt, service_module, agent, function)


def shorten(**waits: float) -> list[Any]:
    """The patches that give ``waits`` their values, wherever each one is written."""
    return [mock.patch.object(module, name, value) for name, value in waits.items() for module in _CLOCKS if hasattr(module, name)]


@contextlib.contextmanager
def shortened(**waits: float) -> Iterator[None]:
    """Give ``waits`` their values for a part of a test."""
    with contextlib.ExitStack() as stack:
        for patch in shorten(**waits):
            stack.enter_context(patch)
        yield


def quicken(case: unittest.TestCase, **waits: float) -> None:
    """Shorten every wait of the service for one test, and give it a host, its rights, and no raw socket."""
    for patch in (*shorten(**QUICK | waits), mock.patch.object(listener, "Capture", FakeCapture), mock.patch.object(host, "_read", lambda: HOST),
                  mock.patch.object(check, "holds", lambda wanted: True)):
        patch.start()
        case.addCleanup(patch.stop)


def connect(case: unittest.TestCase, broker: Broker, own: Broker | None = None) -> Broker:
    """Give the Wi-Fi listener ``broker`` for its sessions, and the agent another one, returned."""
    own = own or Broker()

    def opened(link: MqttLink) -> Broker:
        return broker if link.identity.identifier.startswith("hnc_listener_") else own

    patch = mock.patch.object(MqttLink, "open", opened)
    patch.start()
    case.addCleanup(patch.stop)
    return own


class RetainedBroker:
    """A broker that kept messages from the last run: it serves them to a restore, and records what is published."""

    def __init__(self, retained: list[tuple[str, str]] | None = None) -> None:
        self.published: list[tuple[str, str]] = []
        self.subscribed: list[str] = []
        self._retained = list(retained or [])

    async def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
        assert retain
        self.published.append((topic, payload))

    async def subscribe(self, topic: str, qos: int = 0) -> None:
        self.subscribed.append(topic)

    async def unsubscribe(self, topic: str) -> None:
        self.subscribed.remove(topic)

    @property
    def messages(self) -> AsyncIterator[Message]:
        async def stream() -> AsyncIterator[Message]:
            for topic, payload in self._retained:
                yield Message(topic, payload)
            await asyncio.sleep(3600)

        return stream()

    def last(self, topic: str) -> str | None:
        found = [p for t, p in self.published if t == topic]
        return found[-1] if found else None


class StillCard:
    """A card nobody hears anything on."""

    interface = "wl0"

    def __init__(self) -> None:
        self.tuned: list[int] = []

    def mac(self) -> str:
        return "02:00:5e:00:ff:01"

    async def tune(self, frequency: int, width: int = 20, centre: int | None = None) -> None:
        self.tuned.append(frequency)


class StillCapture:
    """A capture that reads, and hears nothing."""

    running = True
    openings = 1
    frames = 0
    # Frames the kernel dropped, as the capture reports them.
    lost = 0

    def dropped(self) -> int:
        return self.lost

    def __init__(self) -> None:
        self.declared: frozenset[str] = frozenset()

    def set_declared(self, declared: frozenset[str]) -> None:
        self.declared = declared


def settings(**given: str) -> Config:
    """The settings of an agent with a card, whose waits on each channel are short."""
    config = load({"WIFI_INTERFACE": "wl0", "MQTT_HOST": "broker.test", "HEALTH_FILE": "/nonexistent/health", **given})
    assert config.wifi is not None
    return dataclasses.replace(config, wifi=dataclasses.replace(config.wifi, dwell=0.001))


class Running:
    """A listener as the tests reach its parts, whoever runs it."""

    def __init__(self, get: Callable[[], WifiListener | None]) -> None:
        self._get = get

    @property
    def wifi(self) -> WifiListener:
        """The listener itself."""
        found = self._get()
        assert found is not None, "the listener has not started"
        return found

    @property
    def link(self) -> MqttLink:
        """The link of the listener."""
        return self.wifi.link


class RunningAgent(Running):
    """A whole agent at work, and the broker its own messages go to."""

    def __init__(self, service: Service, own: Broker) -> None:
        super().__init__(lambda: service.wifi_function.listener)
        self.service, self.own = service, own


def start(case: unittest.TestCase, broker: Broker, card: Any, config: Config, *, dwell: float | None = None, forget_after: float | None = None,
          **clocks: Callable[[], float]) -> tuple[RunningAgent, asyncio.Event, asyncio.Task[None]]:
    """Run an agent whose Wi-Fi listener speaks to ``broker``; returns it, what stops it, and its task."""
    assert config.wifi is not None
    changed = {name: value for name, value in (("dwell", dwell), ("forget_after", forget_after)) if value is not None}
    found = Service(dataclasses.replace(config, wifi=dataclasses.replace(config.wifi, **changed)), card=card, **clocks)
    # It was asked to listen before this start, and its broker kept that.
    own, stop = connect(case, broker, KeepingBroker({f"{AGENT_BASE}/config": '{"functions":["wifi"]}'})), asyncio.Event()
    return RunningAgent(found, own), stop, asyncio.create_task(found.run(stop))


def at_rest(broker: Any, now: list[float] | None = None, card: Any = None, **given: str) -> tuple[Running, StillCapture]:
    """A listener whose session is open and whose loops do not run: a test calls its parts itself.

    With ``now``, one clock gives the dates and the delays: the test moves both together.
    """
    config = settings(**given)
    assert config.wifi is not None
    clock = Clock() if now is None else Clock(lambda: now[0], lambda: now[0])
    found, capture = WifiListener(config.wifi, MqttLink(config.broker, clock), clock, card or StillCard()), StillCapture()
    found.introduce()
    found.state.frequencies = (2412, 5240)
    found.state.capture = capture  # type: ignore[assignment]
    found.link.client = broker
    return Running(lambda: found), capture


class PcapProgram(ctypes.Structure):
    """A compiled filter, as libpcap takes it (``struct bpf_program``)."""

    _fields_ = [("bf_len", ctypes.c_uint), ("bf_insns", ctypes.c_void_p)]


class PcapHeader(ctypes.Structure):
    """The header libpcap gives each frame (``struct pcap_pkthdr``)."""

    _fields_ = [("seconds", ctypes.c_long), ("microseconds", ctypes.c_long), ("caplen", ctypes.c_uint32), ("len", ctypes.c_uint32)]
