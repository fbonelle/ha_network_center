"""Read the host's active IPv4 configuration without changing its network."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterable, Mapping
from ipaddress import IPv4Address
from typing import Any

from dbus_fast import BusType, Message
from dbus_fast.aio import MessageBus
from dbus_fast.constants import MessageType
from dbus_fast.errors import AuthError, InvalidAddressError

from ..model.radios import legacy_strings, radios_of

_LOGGER = logging.getLogger(__name__)
NM = "org.freedesktop.NetworkManager"


def _lease_name_servers(options: Mapping[str, Any]) -> list[str]:
    """The IPv4 name servers of a DHCP lease, in the order the lease gives them."""
    value = options.get("domain_name_servers")
    servers = []
    for token in str(getattr(value, "value", value) or "").split():
        try:
            servers.append(str(IPv4Address(token)))
        except ValueError:
            continue
    return servers[:8]


async def host_network(name_servers: bool = False) -> dict[str, Any]:
    """Only NetworkManager's documented primary connection and DHCP lease identify the observer's network.

    `gateway` and `dhcp_server` are single addresses. On request, `name_servers` lists the
    name servers of the DHCP lease, which the reverse DNS probe may ask.
    """
    bus = None
    facts: dict[str, Any] = {}
    try:
        async with asyncio.timeout(3):
            bus = await MessageBus(bus_type=BusType.SYSTEM).connect()

            async def get(path: str, interface: str, name: str) -> Any:
                reply = await bus.call(Message(destination=NM, path=path, interface="org.freedesktop.DBus.Properties",
                                               member="Get", signature="ss", body=[interface, name]))
                return reply.body[0].value if reply and reply.message_type == MessageType.METHOD_RETURN else None

            active = await get("/org/freedesktop/NetworkManager", NM, "PrimaryConnection")
            if active and active != "/":
                for role, config, interface, name in (("gateway", "Ip4Config", "IP4Config", "Gateway"),
                                                       ("dhcp_server", "Dhcp4Config", "DHCP4Config", "Options")):
                    path = await get(active, NM + ".Connection.Active", config)
                    if not path or path == "/":
                        continue
                    value = await get(path, NM + "." + interface, name)
                    if isinstance(value, dict):
                        if name_servers and (servers := _lease_name_servers(value)):
                            facts["name_servers"] = servers
                        value = value.get("dhcp_server_identifier")
                        value = getattr(value, "value", value)
                    try:
                        ip = IPv4Address(value)
                    except (ValueError, TypeError):
                        continue
                    if not ip.is_unspecified and not ip.is_multicast:
                        facts[role] = str(ip)
    except (OSError, EOFError, TimeoutError, ValueError, AuthError, InvalidAddressError) as err:
        _LOGGER.debug("NetworkManager observations unavailable: error=%s", type(err).__name__)
    finally:
        if bus is not None:
            bus.disconnect()
    return facts


def infrastructure_sample(current: Mapping[str, Any], nodes: Iterable[Mapping[str, Any]],
                          records: Iterable[Mapping[str, Any]], prior: Mapping[str, Any]
                          ) -> tuple[dict[str, Any], list[tuple[Any, ...]]]:
    """Checkpoint positive observations. Gaps do not generate transitions."""
    last = dict(prior.get("host", {}))
    changes: list[tuple[Any, ...]] = []
    for role, value in current.items():
        if role in last and last[role] != value:
            changes.append((role, None, last[role], value, ["NetworkManager"]))
        last[role] = value
    known_ssids = {s for r in records for s in legacy_strings(radios_of(r))[1].splitlines() if s}
    radios = {s: set(v) for s, v in prior.get("radios", {}).items() if s in known_ssids}
    observed: dict[str, dict[str, Mapping[str, Any]]] = {}
    for node in nodes:
        ssid, radio = node.get("observed_ssid"), node.get("observed_bssid")
        evidence = node.get("wifi_evidence", {})
        if ssid and ssid in known_ssids and radio and node.get("link") != "wired" and evidence.get("bssid") and evidence.get("ssid"):
            observed.setdefault(ssid, {}).setdefault(radio, node)
    for ssid, reports in observed.items():
        if ssid in radios:
            for radio in sorted(reports.keys() - radios[ssid]):
                node = reports[radio]
                changes.append(("new_radio", node, ssid, radio, [node["wifi_evidence"]["bssid"]["entity"]]))
        radios.setdefault(ssid, set()).update(reports)
    return {"host": last, "observed": current, "radios": {k: sorted(v) for k, v in radios.items()}}, changes
