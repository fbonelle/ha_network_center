"""Thread: the channel of the network Home Assistant prefers, the one its Matter devices use over Thread."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from .base import Connector, HomeRadio

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


async def read_channels(hass: HomeAssistant) -> Sequence[int | None]:
    """The channel of the preferred network.

    Home Assistant also keeps the networks a phone or a former border router brought, which may
    no longer exist: they say nothing. A dataset holds the network key too: only the channel is taken.
    """
    from homeassistant.components.thread.dataset_store import async_get_store

    store = await async_get_store(hass)
    entry = store.async_get(preferred) if (preferred := store.preferred_dataset) else None
    return [entry.channel] if entry else []


CONNECTOR = Connector(domain="thread", name="Thread", radio=HomeRadio("Thread", read_channels))
