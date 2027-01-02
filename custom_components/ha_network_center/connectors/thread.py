"""Thread: the channel of the network Home Assistant prefers, the one its Matter devices use over Thread.

The network says by itself which channels it allows. Whether the radio of its border router runs
Zigbee too is told by the integration of that border router, through the platform Home Assistant
has so that two protocols on one radio agree on a channel.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from homeassistant.loader import async_get_integration

from .base import Connector, HomeRadio, HomeReading

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


BORDER_ROUTER = "otbr"
CHANNEL_PLATFORM = "silabs_multiprotocol"
# The place of the channels a network allows among the fields of its dataset (MeshCoP, "Channel Mask").
CHANNEL_MASK = 53


def allowed_channels(mask: bytes) -> frozenset[int] | None:
    """The channels a Channel Mask names: pages of a number, a length and as many bits, the first of which is channel 0; None for one that cannot be read."""
    found: set[int] = set()
    while mask:
        if len(mask) < 2 or len(mask) < 2 + mask[1]:
            return None
        page, bits, mask = mask[0], mask[2:2 + mask[1]], mask[2 + mask[1]:]
        # Page 0 is the one of 2.4 GHz.
        if page == 0:
            found |= {place for place in range(8 * len(bits)) if bits[place // 8] >> (7 - place % 8) & 1}
    return frozenset(found) or None


async def _shares_its_radio(hass: HomeAssistant) -> bool:
    """Whether the border router Home Assistant runs is on a radio that runs Zigbee too."""
    platform = await (await async_get_integration(hass, BORDER_ROUTER)).async_get_platform(CHANNEL_PLATFORM)
    return bool(await platform.async_using_multipan(hass))


async def read_channels(hass: HomeAssistant) -> Sequence[HomeReading]:
    """The channel of the preferred network.

    Home Assistant also keeps the networks a phone or a former border router brought, which may
    no longer exist: they say nothing. A dataset holds the network key too: only its channel and
    the channels it allows are taken. A network another border router runs is on a radio of its own.
    """
    from homeassistant.components.thread.dataset_store import async_get_store

    store = await async_get_store(hass)
    entry = store.async_get(preferred) if (preferred := store.preferred_dataset) else None
    if not entry:
        return []
    mask = entry.dataset.get(CHANNEL_MASK)
    routers = [item for item in hass.config_entries.async_entries(BORDER_ROUTER) if not item.disabled_by] if entry.source == BORDER_ROUTER else []
    runs = bool(routers) and bool(hass.config_entries.async_loaded_entries(BORDER_ROUTER))
    return [HomeReading(entry.channel, shared_radio=runs and await _shares_its_radio(hass), allowed=allowed_channels(mask.data) if mask else None,
                        silent=bool(routers) and not runs)]


CONNECTOR = Connector(domain="thread", name="Thread", radio=HomeRadio("Thread", read_channels, follows=True))
