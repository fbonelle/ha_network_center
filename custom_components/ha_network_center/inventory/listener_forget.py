"""Erase a removed client from the Wi-Fi listeners, or a whole listener: Network Center's own part of the MQTT broker.

A listener keeps each client it heard on the broker, as three retained messages: its
discovery, which makes its tracker in Home Assistant, its state and its attributes. Removing
the device from Network Center erases them: the messages are cleared, so that a listener that
is switched off leaves nothing behind, then the listener is told to forget the client, which
it would otherwise announce again at its next connection. The command comes last: a client
that is still there is announced again within milliseconds, and nothing may clear that
announcement. Topics are derived from the listener's identifier and the client's address
alone, and only for a client whose tracker that listener announced; no other message of the
broker is ever touched.

A listener whose agent is removed, or that is called directly from now on, is withdrawn whole.
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from collections.abc import Collection
from typing import TYPE_CHECKING, Any

from homeassistant.helpers import entity_registry as er

from ..sources.listeners import COMMAND_ROOT, SLOT_COUNT, SLOT_SIZE, WRITE_TIMEOUT_SECONDS, listener_object

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
# The prefix of the discovery messages when the MQTT integration names none.
DISCOVERY_PREFIX = "homeassistant"


def announced_clients(entities: Any, macs: Collection[str]) -> dict[str, list[str]]:
    """The clients among ``macs`` each listener announced, by listener, as 12 hexadecimal digits.

    A tracker an administrator disabled is one of them: its messages are on the broker all the same.
    """
    wanted = {"client_" + mac.replace(":", "") for mac in macs}
    found: dict[str, list[str]] = defaultdict(list)
    for entry in entities.entities.values():
        if (known := listener_object(entry)) is not None and known[1] in wanted:
            found[known[0]].append(known[1].removeprefix("client_"))
    return {listener: sorted(clients) for listener, clients in found.items()}


def _messages(listener: str, clients: Collection[str], prefix: str) -> list[dict[str, Any]]:
    """What is published for one listener: the end of each client's messages, then the clients to forget."""
    ordered, base = list(clients), f"{COMMAND_ROOT}/{listener}"
    told = [{"topic": f"{base}/forget/set", "payload": " ".join(ordered[start:start + SLOT_SIZE]), "retain": False}
            for start in range(0, len(ordered), SLOT_SIZE)]
    cleared = [{"topic": topic, "payload": "", "retain": True} for client in ordered for topic in (
        f"{prefix}/device_tracker/hnc_listener_{listener}/client_{client}/config",
        f"{base}/client/{client}/state", f"{base}/client/{client}/attributes")]
    return [{**message, "qos": 1} for message in (*cleared, *told)]


def _kept_by(entities: Any, listener: str, prefix: str) -> list[str]:
    """Every topic a listener keeps a message on, from the entities it announced: the discovery of each, then what each says."""
    base, own = f"{COMMAND_ROOT}/{listener}", f"hnc_listener_{listener}"
    configs, said = [], [f"{base}/{leaf}" for leaf in ("info", "health", "follow", "analysis", "log_level", *(f"bssids/{n}" for n in range(1, SLOT_COUNT + 1)))]
    for entry in entities.entities.values():
        if entry.platform != "mqtt" or not isinstance(entry.unique_id, str) or not entry.unique_id.startswith(f"{own}_"):
            continue
        name = entry.unique_id.removeprefix(f"{own}_")
        configs.append(f"{prefix}/{entry.entity_id.partition('.')[0]}/{own}/{name}/config")
        kind, _, address = name.partition("_")
        if kind == "client" and address:
            said.extend(f"{base}/client/{address}/{leaf}" for leaf in ("state", "attributes"))
        elif kind == "radio" and "_" not in address:
            said.extend(f"{base}/radio/{address}/{leaf}" for leaf in ("state", "attributes", "measures"))
    # Its presence last: until then, whoever reads the broker knows that it is gone.
    return [*configs, *said, f"{base}/status"]


def _discovery_prefix(hass: HomeAssistant) -> str:
    entry = next(iter(hass.config_entries.async_entries("mqtt")), None)
    return str(entry.options.get("discovery_prefix", DISCOVERY_PREFIX)) if entry else DISCOVERY_PREFIX


async def withdraw_listener(hass: HomeAssistant, listener: str) -> bool:
    """Leave nothing on the broker of a listener that no longer speaks through it: Home Assistant then drops its entities.

    For an agent that is removed, or that Network Center calls directly from now on. Whether the
    broker took it all; without an entity of that listener there is nothing to withdraw.
    """
    entities = er.async_get(hass)
    if not any((found := listener_object(entry)) is not None and found[0] == listener for entry in entities.entities.values()):
        return True
    topics = _kept_by(entities, listener, _discovery_prefix(hass))
    try:
        async with asyncio.timeout(WRITE_TIMEOUT_SECONDS):
            for topic in topics:
                await hass.services.async_call("mqtt", "publish", {"topic": topic, "payload": "", "retain": True, "qos": 1}, blocking=True)
    except Exception as err:  # noqa: BLE001 - what stays on the broker does no harm, and the caller says so
        _LOGGER.warning("A Wi-Fi listener was left on the MQTT broker: error=%s", type(err).__name__)
        return False
    _LOGGER.info("A Wi-Fi listener was withdrawn from the MQTT broker: topics=%d", len(topics))
    return True


async def forget_clients(hass: HomeAssistant, macs: Collection[str]) -> bool:
    """Erase removed clients from every listener that announced them; whether the broker took it all."""
    listeners = announced_clients(er.async_get(hass), macs)
    if not listeners:
        return True
    prefix = _discovery_prefix(hass)
    try:
        async with asyncio.timeout(WRITE_TIMEOUT_SECONDS):
            for listener, clients in listeners.items():
                for message in _messages(listener, clients, prefix):
                    await hass.services.async_call("mqtt", "publish", message, blocking=True)
    except Exception as err:  # noqa: BLE001 - a broker out of reach does not undo the removal, and the window says so
        _LOGGER.warning("Removed clients left on the MQTT broker: listeners=%d, error=%s", len(listeners), type(err).__name__)
        return False
    _LOGGER.info("Removed clients erased from the Wi-Fi listeners: listeners=%d, clients=%d",
                 len(listeners), sum(len(clients) for clients in listeners.values()))
    return True
