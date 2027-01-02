"""Zigbee2MQTT: the channel of its Zigbee network, which no entity gives.

Zigbee2MQTT keeps a message about itself on the MQTT broker (``<base topic>/bridge/info``,
retained). Home Assistant's own MQTT client reads it once, and only the channel is kept. The
broker keeps that message while the bridge is away: its connection sensor says whether it is there. The base
topic is the one its bridge writes at the end of the unique identifiers of its entities.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Sequence
from typing import TYPE_CHECKING

from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.util.json import json_loads_object

from .base import Connector, HomeRadio, HomeReading

if TYPE_CHECKING:
    from homeassistant.components.mqtt import ReceiveMessage
    from homeassistant.core import HomeAssistant

# How long the broker has to give a message it keeps, in seconds: Home Assistant groups its subscriptions for a moment.
WAIT_SECONDS = 3
# The sensor of the version of a bridge, which every version of Zigbee2MQTT announces.
_BRIDGE = re.compile(r"bridge_0x[0-9a-f]{16}_version_(?P<base>[^+#\x00]{1,200})")
# The sensor of its connection, which the broker itself turns off when the bridge goes away.
_CONNECTION = re.compile(r"bridge_0x[0-9a-f]{16}_connection_state_(?P<base>[^+#\x00]{1,200})")
MOST_BRIDGES = 4


def base_topics(hass: HomeAssistant) -> list[str]:
    """The base topic of each Zigbee2MQTT Home Assistant knows, from the identifiers its bridges gave their entities."""
    return sorted({found["base"] for entity in er.async_get(hass).entities.values() if entity.platform == "mqtt"
                   and (found := _BRIDGE.fullmatch(entity.unique_id))})[:MOST_BRIDGES]


def _is_away(hass: HomeAssistant, base: str) -> bool:
    """Whether the connection sensor of a bridge says that it is gone; one turned off or not there says nothing."""
    sensor = next((entry for entry in er.async_get(hass).entities.values() if entry.platform == "mqtt"
                   and (found := _CONNECTION.fullmatch(entry.unique_id)) and found["base"] == base), None)
    state = hass.states.get(sensor.entity_id) if sensor is not None else None
    return state is not None and state.state == "off"


async def _retained(hass: HomeAssistant, topic: str) -> int | None:
    """The channel in the message kept under a topic, or nothing when none comes in time."""
    from homeassistant.components.mqtt import async_subscribe

    answer: asyncio.Future[int | None] = hass.loop.create_future()

    @callback
    def received(message: ReceiveMessage) -> None:
        if not answer.done():
            try:
                network = json_loads_object(message.payload).get("network")
            except ValueError:
                network = None
            channel = network.get("channel") if isinstance(network, dict) else None
            answer.set_result(channel if isinstance(channel, int) else None)

    stop = await async_subscribe(hass, topic, received)
    try:
        async with asyncio.timeout(WAIT_SECONDS):
            return await answer
    except TimeoutError:
        return None
    finally:
        stop()


async def read_channels(hass: HomeAssistant) -> Sequence[HomeReading]:
    """The channel each Zigbee2MQTT says it uses, unknown while Home Assistant is not connected to the broker.

    Several are told apart by their base topic, which their administrator chose: each has a radio of its own.
    """
    from homeassistant.components.mqtt import is_connected

    bases = base_topics(hass)
    connected = bool(bases) and is_connected(hass)
    channels = await asyncio.gather(*(_retained(hass, f"{base}/bridge/info") for base in bases)) if connected else [None] * len(bases)
    return [HomeReading(channel, name=base if len(bases) > 1 else "", silent=not connected or _is_away(hass, base))
            for base, channel in zip(bases, channels, strict=True)]


CONNECTOR = Connector(domain="zigbee2mqtt", name="Zigbee2MQTT", radio=HomeRadio("Zigbee2MQTT", read_channels, through="mqtt"))
