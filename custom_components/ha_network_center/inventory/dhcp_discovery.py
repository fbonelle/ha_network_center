"""Correlate the existing Core DHCP cache with unbound configured nodes on request."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from homeassistant.helpers import device_registry as dr

from ..sources.provider_settings import device_enabled
from ..sources.registry import device_macs

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


@dataclass(frozen=True)
class DhcpMatch:
    node_id: str
    device_id: str
    ip: str
    mac: str
    label: str


def preview(hass: HomeAssistant, records: Iterable[Mapping[str, Any]], excluded: Collection[str],
            disabled: Collection[str] = ()) -> tuple[dict[str, DhcpMatch], Counter[str]]:
    """Return selectable evidence and counts. An IP alone never identifies a device."""
    from homeassistant.components.dhcp import async_discovered_service_info

    readings = defaultdict(set)
    for info in async_discovered_service_info(hass):
        if re.fullmatch(r"[0-9a-fA-F]{12}", info.macaddress):
            readings[info.ip].add(dr.format_mac(info.macaddress))
    devices = {d.id: d for d in dr.async_get(hass).devices}
    owners = defaultdict(set)
    for device in devices.values():
        for mac in device_macs(device, hass, disabled):
            owners[mac].add(device.id)
    ips = Counter(str(r["ip"]) for r in records if r.get("ip"))
    linked = {r["device_id"] for r in records if r.get("device_id")}
    bound_macs = {mac for key in linked if key in devices for mac in device_macs(devices[key], hass, disabled)}
    matches: dict[str, DhcpMatch] = {}
    counts: Counter[str] = Counter()
    for record in records:
        ip = str(record.get("ip", ""))
        if record.get("device_id") or not readings.get(ip):
            continue
        if ips[ip] != 1 or len(readings[ip]) != 1:
            counts["ambiguous"] += 1
            continue
        mac = next(iter(readings[ip]))
        if len(owners[mac]) != 1:
            counts["ambiguous" if owners[mac] else "unmatched"] += 1
            continue
        device = devices[next(iter(owners[mac]))]
        if device.disabled_by or (disabled and not device_enabled(hass, device, disabled)) or device.id in excluded or device.id in linked or device_macs(device, hass, disabled) & bound_macs:
            counts["unavailable"] += 1
            continue
        node = record["node_id"]
        label = f"{record['name']} → {device.name_by_user or device.name or device.id} ({ip} · {mac})"
        matches[node] = DhcpMatch(node, device.id, ip, mac, label)
    # A multi-interface registry device can appear at several configured addresses.
    duplicates = Counter(match.device_id for match in matches.values())
    for node, match in list(matches.items()):
        if duplicates[match.device_id] > 1:
            del matches[node]
            counts["ambiguous"] += 1
    return matches, counts
