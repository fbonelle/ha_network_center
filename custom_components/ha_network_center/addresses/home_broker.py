"""The MQTT broker an agent is told to call: the one Home Assistant uses, at an address another machine can reach.

Home Assistant often knows its broker by a name or an address that means something on its own
machine alone: an app of Home Assistant, another container, or the machine itself. An agent on
another machine reaches such a broker at the address of that machine. What is proposed stays
the administrator's to change, and nothing is proposed when the broker cannot be placed.
"""

from __future__ import annotations

import asyncio
import logging
import socket
from collections.abc import Iterable, Mapping, Sequence
from ipaddress import IPv4Address, IPv4Interface, IPv4Network, ip_address
from typing import TYPE_CHECKING, Any

from homeassistant.helpers import issue_registry as ir

from ..probes.networks import is_container_interface
from .address_sweep import host_interfaces

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
# How long the name of the broker may take to resolve.
RESOLVE_SECONDS = 2.0
# What Home Assistant lists in Repairs when it runs in a container without the network of its machine.
ISOLATED = "docker_host_network"
_NO_BROKER = {"host": None, "port": None, "tls": False}


def container_networks(adapters: Iterable[Mapping[str, Any]]) -> list[IPv4Network]:
    """The networks between the containers of this machine, which no other machine reaches."""
    found = []
    for adapter in adapters:
        if not is_container_interface(str(adapter.get("name", ""))):
            continue
        for address in adapter.get("ipv4") or ():
            try:
                found.append(IPv4Interface(f"{address['address']}/{address['network_prefix']}").network)
            except (KeyError, ValueError):
                continue
    return found


def seen_from_elsewhere(host: str, resolved: str | None, own: str | None, containers: Sequence[IPv4Network]) -> str | None:
    """Where another machine finds the broker, None when nothing certain can be said.

    ``resolved`` is the IPv4 address Home Assistant's own machine gives that name, and ``own`` the
    address of that machine on the network of the home.
    """
    try:
        written = ip_address(host)
    except ValueError:
        written = None
    if written is not None and (written.is_loopback or written.is_unspecified):
        # Whatever its version: on another machine, that address is the other machine.
        return own
    if written is not None and written.version == 6 and written.is_link_local:
        # It holds on one link, through a card of this machine alone.
        return None
    if resolved is None:
        # Without an address, a name of a single word may be known here alone.
        return host if written is not None or "." in host else None
    address = IPv4Address(resolved)
    if address.is_loopback or any(address in network for network in containers):
        return own
    return host if written is not None or "." in host else resolved


async def _resolved(hass: HomeAssistant, host: str) -> str | None:
    """The IPv4 address this machine gives the broker, as Home Assistant's own client asks it."""
    try:
        async with asyncio.timeout(RESOLVE_SECONDS):
            found = await hass.loop.getaddrinfo(host, None, family=socket.AF_INET, type=socket.SOCK_STREAM)
    except (OSError, TimeoutError, UnicodeError):
        return None
    return str(found[0][4][0]) if found else None


async def home_broker(hass: HomeAssistant) -> dict[str, Any]:
    """The broker of Home Assistant: its host for another machine, its port, and whether that port is encrypted."""
    if not (entries := hass.config_entries.async_loaded_entries("mqtt")):
        return dict(_NO_BROKER)
    # Loaded, so that its library is there.
    from homeassistant.components import mqtt, network

    data = entries[0].data
    if not (host := str(data.get(mqtt.CONF_BROKER) or "").strip()):
        return dict(_NO_BROKER)
    adapters = await network.async_get_adapters(hass)
    interfaces, containers, own = host_interfaces(adapters), container_networks(adapters), None
    if ir.async_get(hass).async_get_issue("network", ISOLATED):
        # In a container with a network of its own, Home Assistant knows neither the address of its machine nor one of the home.
        containers.extend(interface.network for interface in interfaces)
    elif interfaces:
        source = await network.async_get_source_ip(hass)
        own = source if any(source == str(interface.ip) for interface in interfaces) else str(interfaces[0].ip)
    seen = seen_from_elsewhere(host, await _resolved(hass, host), own, containers)
    _LOGGER.debug("Broker of Home Assistant read for a new agent: found=%s, as_given=%s", seen is not None, seen == host)
    if data.get(mqtt.CONF_TRANSPORT) == "websockets":
        # An agent speaks MQTT over TCP: the port of WebSockets, and what protects it, say nothing of the one it needs.
        return {**_NO_BROKER, "host": seen}
    return {"host": seen, "port": data.get("port"), "tls": bool(data.get(mqtt.CONF_CERTIFICATE))}
