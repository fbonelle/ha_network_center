"""Read descriptive network evidence when an administrator opens a node."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable, Collection, Iterable
from ipaddress import IPv4Address
from time import monotonic
from typing import TYPE_CHECKING, Any

import aiooui
from homeassistant.components import ssdp, zeroconf
from homeassistant.helpers import device_registry as dr
from zeroconf import DNSAddress, DNSPointer, DNSService

from .provider_settings import device_enabled
from .registry import device_macs

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from ..model.models import Node
    from ..model.topology import Topology


_LOGGER = logging.getLogger(__name__)
_SERVICE = re.compile(r"(_[a-z0-9-]{1,63}\._(?:tcp|udp))\.local\.$", re.I)
_UPNP = re.compile(r"urn:[a-z0-9.-]+:device:([a-z0-9_-]{1,80}):\d+", re.I)


def mdns_services(cache: Any, ip: str) -> Any:
    """Join fresh address, SRV and PTR records in the shared DNS-SD cache."""
    packed_ip = IPv4Address(ip).packed
    now = monotonic() * 1000
    services = set()
    for host in cache.names():
        if not any(isinstance(record, DNSAddress) and record.address == packed_ip
                   and not record.is_expired(now) for record in cache.async_entries_with_name(host)):
            continue
        for record in cache.async_entries_with_server(host):
            if not isinstance(record, DNSService) or record.is_expired(now) or not record.port:
                continue
            match = _SERVICE.search(record.name)
            if not match or not any(isinstance(ptr, DNSPointer) and ptr.alias.lower() == record.name.lower()
                                    and not ptr.is_expired(now)
                                    for ptr in cache.async_entries_with_name(match[0])):
                continue
            services.add(f"{match[1].lower()} · {record.port}")
    return sorted(services)


async def ssdp_identity(hass: HomeAssistant, ip: str) -> list[tuple[str, str]]:
    """Use only root descriptions whose announcement came from the configured IP."""
    infos = await ssdp.async_get_discovery_info_by_st(hass, "upnp:rootdevice")
    facts = set()
    for info in infos:
        sender = info.ssdp_headers.get("_remote_addr")
        if not sender or sender[0] != str(ip):
            continue
        match = _UPNP.fullmatch(str(info.upnp.get("deviceType", "")))
        facts.add(("type", match[1] if match else "UPnP"))
        for field, attr in (("manufacturer", "manufacturer"), ("model", "modelName")):
            value = info.upnp.get(attr)
            if isinstance(value, str) and value.strip():
                facts.add((field, value[:160]))
    return sorted(facts)


async def ssdp_devices(hass: HomeAssistant, ip: str) -> list[str]:
    return [value for field, value in await ssdp_identity(hass, ip) if field == "type"]


async def announcing_addresses(hass: HomeAssistant, disabled: Collection[str]) -> dict[str, set[str]]:
    """The IPv4 addresses heard announcing themselves now, by source, from what Home Assistant already holds.

    ``mdns``: those with a fresh address record in the shared DNS-SD cache; ``ssdp``: the senders
    of the UPnP root descriptions. A source that is turned off or cannot be read is left out.
    """
    found: dict[str, set[str]] = {}
    if "mdns" not in disabled and "zeroconf" in hass.config.components:
        try:
            cache, now = zeroconf.async_get_async_zeroconf(hass).zeroconf.cache, monotonic() * 1000
            found["mdns"] = {str(IPv4Address(record.address)) for host in cache.names() for record in cache.async_entries_with_name(host)
                             if isinstance(record, DNSAddress) and len(record.address) == 4 and not record.is_expired(now)}
        except Exception:
            _LOGGER.debug("mDNS service cache unavailable")
    if "ssdp" not in disabled and "ssdp" in hass.config.components:
        try:
            async with asyncio.timeout(3):
                infos = await ssdp.async_get_discovery_info_by_st(hass, "upnp:rootdevice")
            found["ssdp"] = {str(sender[0]) for info in infos if (sender := info.ssdp_headers.get("_remote_addr"))}
        except Exception:
            _LOGGER.debug("Network detail source unavailable: %s", "ssdp")
    return found


# What the vendor file writes for a prefix that names nobody: IEEE cut it into smaller blocks
# held by several makers, or its holder asked not to be named.
NO_VENDOR = frozenset({"IEEE Registration Authority", "Private"})


async def vendors(macs: Collection[str]) -> list[str]:
    """Look up valid globally assigned unicast MACs in the bundled vendor file; a prefix that names no maker gives none."""
    eligible = [mac for mac in macs if re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", mac, re.I)
                and not int(mac[:2], 16) & 3 and mac != "00:00:00:00:00:00"]
    if not eligible:
        return []
    await aiooui.async_load()
    return sorted({value for mac in eligible if (value := aiooui.get_vendor(mac)) and value not in NO_VENDOR})


async def add_vendors(rows: Iterable[dict[str, Any]], disabled: Collection[str]) -> None:
    """Name the interface vendor of inventory records that report no manufacturer.

    The vendor is a hint read from the MAC prefix (OUI): it is set only when every globally
    assigned address of the record points to one vendor, and never for private addresses.
    """
    if "oui" in disabled:
        return
    for row in rows:
        if any(fact.get("field") == "manufacturer" for fact in row.get("identity", ())):
            continue
        found = await vendors(row.get("macs", ()))
        if len(found) == 1:
            row["vendor"] = found[0][:160]


async def network_info(hass: HomeAssistant, topology: Topology, node: Node, disabled: Collection[str] = ()) -> Any:
    """Keep each source optional and fail independently of supervision and details."""
    device = dr.async_get(hass).async_get(node.device_id) if node.device_id else None
    macs = {dr.format_mac(mac) for mac in node.mac_addresses}
    if device and not device.disabled_by and (not disabled or device_enabled(hass, device, disabled)):
        macs.update(device_macs(device, hass, disabled))
    ip = node.ip if node.ip and sum(item.ip == node.ip for item in topology.nodes.values()) == 1 else None
    return await describe_network_identity(hass, macs, ip, disabled)


async def describe_network_identity(hass: HomeAssistant, macs: Collection[str], ip: Any, disabled: Collection[str], *, detailed: bool = False) -> dict[str, Any]:
    """Read optional identity hints from local caches for one unambiguous address."""
    result = {}
    sources: dict[str, Callable[[], Awaitable[Any]]] = {} if "oui" in disabled else {"oui": lambda: vendors(macs)}
    if ip:
        if "ssdp" not in disabled and "ssdp" in hass.config.components:
            sources["ssdp"] = lambda: ssdp_identity(hass, ip) if detailed else ssdp_devices(hass, ip)
        if "mdns" not in disabled and "zeroconf" in hass.config.components:
            try:
                cache = zeroconf.async_get_async_zeroconf(hass).zeroconf.cache
                result["mdns"] = mdns_services(cache, ip)
            except Exception:
                _LOGGER.debug("mDNS service cache unavailable")
    for source, read in sources.items():
        try:
            async with asyncio.timeout(3):
                result[source] = await read()
        except Exception:
            _LOGGER.debug("Network detail source unavailable: %s", source)
    _LOGGER.debug("Network details read: vendor_hints=%d ssdp_types=%d mdns_services=%d",
                  *(len(result.get(key, ())) for key in ("oui", "ssdp", "mdns")))
    return result
