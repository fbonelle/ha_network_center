"""What the tests of the agents share: a link that is no network, and messages as an agent writes them."""

from __future__ import annotations

import json
from typing import Any

from custom_components.ha_network_center.agents.hub import AgentHub
from custom_components.ha_network_center.agents.messages import FUNCTIONS, Asked

NOW = 1_798_300_000.0
OFFICE, GARAGE = "02005e00aa01", "02005e00aa02"
PRINTER, PHONE, BOX = "02:00:5e:00:00:10", "02:00:5e:00:00:11", "02:00:5e:00:bb:01"
CARD = "02005e00ff01"
# The network of an agent that knows neither its own MAC address nor its router: it says nothing of them.
ALONE = [{"interface": "eth0", "network": "192.168.7.0/24", "address": "192.168.7.5"}]


class FakeLink:
    """A link the test speaks through; it keeps what is sent."""

    mode = "mqtt"

    def __init__(self) -> None:
        self.connected = True
        self.sent: list[tuple[str, str, str]] = []
        self.cleared: list[str] = []
        self.looked = 0
        self.closed = False
        self.error: Exception | None = None

    async def look_after(self) -> None:
        self.looked += 1
        if self.error:
            raise self.error

    async def send(self, agent_id: str, order: str, payload: str) -> None:
        if self.error:
            raise self.error
        self.sent.append((agent_id, order, payload))

    async def clear(self, agent_id: str) -> None:
        if self.error:
            raise self.error
        self.cleared.append(agent_id)

    async def close(self) -> None:
        self.closed = True


def info(*, on: tuple[str, ...] = (), name: str = "Office", at: float = NOW, **changed: Any) -> bytes:
    """What an agent says of itself."""
    functions: dict[str, Any] = {key: {"state": "on" if key in on else "off"} for key in FUNCTIONS}
    if "sweep" in on:
        functions["sweep"].update(every=300, at=at, count=2)
    functions["wifi"].update(interface="wl0", listener=CARD)
    return json.dumps({"contract": 1, "version": "2026.12.3.18", "name": name, "encrypted": False, "networks": [{
        "interface": "eth0", "mac": "02:00:5e:00:aa:01", "network": "192.0.2.0/24".replace("192.0.2", "192.168.7"), "address": "192.168.7.5",
        "router": "192.168.7.1", "router_mac": BOX}], "functions": functions, **changed}).encode()


def found(*devices: dict[str, Any]) -> bytes:
    """What a function found."""
    return json.dumps({"devices": list(devices)}).encode()


def device(last: int, mac: str | None = PRINTER, at: float = NOW, **facts: Any) -> dict[str, Any]:
    """One device, by the last part of its address."""
    return {"ip": f"192.168.7.{last}", **({"mac": mac} if mac else {}), "at": at, **facts}


def introduce(hub: AgentHub, link: FakeLink, agent_id: str = OFFICE, *, asked: Asked | None = None, **given: Any) -> None:
    """An agent that comes online, and says who it is and what it is asked."""
    hub.take(link, agent_id, "status", b"online")
    hub.take(link, agent_id, "info", info(**given))
    hub.take(link, agent_id, "config", (asked or Asked(frozenset(given.get("on", ())))).message().encode())
