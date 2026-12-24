"""Small, administrator-initiated checks from Home Assistant Core."""

from __future__ import annotations

import asyncio
import logging
import socket
import ssl
from collections.abc import Mapping
from datetime import UTC, datetime
from ipaddress import IPv4Address
from time import monotonic
from typing import TYPE_CHECKING, Any

from ..inventory.inventory_insights import attachment

if TYPE_CHECKING:
    pass


_LOGGER = logging.getLogger(__name__)
INTERNET_HOST = "www.home-assistant.io"


async def ping(address: str) -> str:
    ip = IPv4Address(address)
    if ip.is_multicast or ip.is_unspecified or str(ip) == "255.255.255.255":
        return "unavailable"
    process = await asyncio.create_subprocess_exec(
        "ping", "-n", "-c", "1", "-W", "2", str(ip),
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    try:
        code = await asyncio.wait_for(process.wait(), 4)
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    return {0: "ok", 1: "no_reply"}.get(code, "unavailable")


async def diagnose(node: Mapping[str, Any], nodes: Mapping[str, Any], ping_enabled: bool) -> list[dict[str, Any]]:
    """Use only the selected node, its configured router and a fixed public endpoint."""
    router_id, _ = attachment(node, nodes)
    router = nodes.get(router_id, {})
    async def measured(check: str, target: str | None, operation: Any) -> dict[str, Any]:
        started = monotonic()
        result = "unavailable"
        if target:
            try:
                async with asyncio.timeout(5):
                    result = await operation(target)
            except TimeoutError:
                result = "timeout"
            except socket.gaierror:
                result = "dns_failed"
            except (OSError, ValueError):
                _LOGGER.debug("Network diagnostic operation unavailable: check=%s", check)
        return {"check": check, "target": target, "result": result,
                "at": datetime.now(UTC).isoformat(),
                "duration_ms": round((monotonic() - started) * 1000)}

    addresses: list[Any] = []
    async def resolve(host: str) -> str:
        answers = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        addresses.extend(dict.fromkeys(answer[4][0] for answer in answers))
        return "ok" if addresses else "no_reply"

    async def connect(host: str) -> str:
        # TLS validates the hostname; use the addresses from the preceding DNS check.
        context = await asyncio.to_thread(ssl.create_default_context)
        failure = "no_reply"
        for address in addresses:
            try:
                _, writer = await asyncio.open_connection(address, 443, ssl=context, server_hostname=host)
            except ssl.SSLCertVerificationError:
                failure = "invalid_certificate"
                continue
            except ConnectionRefusedError:
                if failure != "invalid_certificate":
                    failure = "refused"
                continue
            except TimeoutError:
                if failure == "no_reply":
                    failure = "timeout"
                continue
            except OSError:
                continue
            writer.close()
            await writer.wait_closed()
            return "ok"
        return failure

    checks = list(await asyncio.gather(
        measured("device", node.get("ip") if ping_enabled else None, ping),
        measured("gateway", router.get("ip") if ping_enabled else None, ping),
        measured("dns", INTERNET_HOST, resolve)))
    checks.append(await measured("internet", INTERNET_HOST if addresses else None, connect))
    _LOGGER.debug("Finished on-demand network diagnostics: completed=%d", sum(c["result"] == "ok" for c in checks))
    return checks
