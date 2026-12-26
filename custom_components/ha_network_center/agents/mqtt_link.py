"""The agents that call Home Assistant's MQTT broker, through Home Assistant's own client.

What an agent found is read from its topics, without an entity for each device: one
subscription under ``ha_network_center/agent/``, and orders published under the topics the
contract gives each agent, derived from its identifier alone.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from homeassistant.core import callback

from .messages import FUNCTIONS, ROOT

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .hub import AgentHub

_LOGGER = logging.getLogger(__name__)
# How long an order may take to leave.
SEND_TIMEOUT_SECONDS = 10.0
# What an agent keeps on the broker, cleared when it is removed; its status last, which tells that it is gone.
_KEPT = (*(f"found/{function}" for function in FUNCTIONS), "config", "info", "status")


class MqttLink:
    """One subscription for every agent on the broker."""

    mode = "mqtt"

    def __init__(self, hass: HomeAssistant, hub: AgentHub) -> None:
        self.hass = hass
        self.hub = hub
        self._unsubscribe: Callable[[], None] | None = None

    @property
    def connected(self) -> bool:
        """Whether Home Assistant's client is connected: what the broker told then still holds."""
        if self._unsubscribe is None or "mqtt" not in self.hass.config.components:
            return False
        from homeassistant.components import mqtt

        try:
            return bool(mqtt.is_connected(self.hass))
        except KeyError:
            return False

    async def look_after(self) -> None:
        """Subscribe once Home Assistant's MQTT integration is there; the integration keeps the subscription after that."""
        if self._unsubscribe is not None or not self.hass.config_entries.async_loaded_entries("mqtt"):
            return
        from homeassistant.components import mqtt

        # As bytes: what an agent writes is decoded where it is read, never by the client, which would log it.
        self._unsubscribe = await mqtt.async_subscribe(self.hass, f"{ROOT}/+/#", self._received, qos=1, encoding=None)
        _LOGGER.debug("Agents are read from the MQTT broker")

    @callback
    def _received(self, message: Any) -> None:
        agent_id, _, what = message.topic.removeprefix(f"{ROOT}/").partition("/")
        if not what.endswith("/set"):
            self.hub.take(self, agent_id, what, bytes(message.payload), live=not message.retain)

    async def send(self, agent_id: str, order: str, payload: str) -> None:
        """Publish one order, not retained: an agent that is away is asked again when it comes back."""
        await self._publish(f"{ROOT}/{agent_id}/{order}/set", payload, retain=False)

    async def clear(self, agent_id: str) -> None:
        """Clear what the broker keeps of an agent."""
        for what in _KEPT:
            await self._publish(f"{ROOT}/{agent_id}/{what}", "", retain=True)

    async def _publish(self, topic: str, payload: str, *, retain: bool) -> None:
        async with asyncio.timeout(SEND_TIMEOUT_SECONDS):
            await self.hass.services.async_call("mqtt", "publish", {"topic": topic, "payload": payload, "qos": 1, "retain": retain}, blocking=True)

    async def close(self) -> None:
        """End the subscription."""
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
