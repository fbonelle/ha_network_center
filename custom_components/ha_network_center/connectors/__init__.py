"""One file for each integration that departs from what Home Assistant defines, and how to find it.

An integration that follows the conventions needs no file. To add one, see ``docs/connectors.md``.
"""

from __future__ import annotations

from . import (
    fritz,
    glances,
    livebox,
    nmap_tracker,
    nut,
    ping,
    speedtestdotnet,
    thread,
    tplink_router,
    unifi,
    upnp,
    uptime_kuma,
    zha,
    zigbee2mqtt,
)
from .base import Connector

# One line per connector: the list is explicit because reading the folder would block Home Assistant.
CONNECTORS: dict[str, Connector] = {module.CONNECTOR.domain: module.CONNECTOR for module in (
    fritz, glances, livebox, nmap_tracker, nut, ping, speedtestdotnet, thread, tplink_router, unifi, upnp, uptime_kuma, zha, zigbee2mqtt,
)}
# An integration without a file: everything about it is read by the common words.
PLAIN = Connector(domain="", name="")


def connector(domain: str | None) -> Connector:
    """The connector of an integration, or the common reading when it has none."""
    return CONNECTORS.get(domain or "", PLAIN)
