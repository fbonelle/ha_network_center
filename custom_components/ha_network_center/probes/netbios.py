"""The name a machine registered for its file sharing, asked by one NetBIOS node status request (pysmb)."""

from __future__ import annotations

import asyncio
import logging

from nmb.NetBIOS import NetBIOS

from . import asking
from .names import usable_name

_LOGGER = logging.getLogger(__name__)
NETBIOS_PORT = 137


def _query(service: NetBIOS, address: str) -> list[str] | None:
    """Send the request and wait for its answer, in a thread of its own: the library waits without the event loop."""
    # Only the machine asked is listened to.
    service.sock.connect((address, NETBIOS_PORT))
    return service.queryIPForName(address, NETBIOS_PORT, asking.TIMEOUT_SECONDS)


async def netbios_name(address: str) -> tuple[str | None, bool]:
    """Ask a machine the name it registered for its file sharing. Returns the usable name and whether it answered."""
    service = NetBIOS(broadcast=False)
    try:
        # A machine that goes on answering beside the question would hold the library: the wait has its own end.
        names = await asyncio.wait_for(asyncio.to_thread(_query, service, address), 2 * asking.TIMEOUT_SECONDS)
    except Exception as err:  # noqa: BLE001 - the library raises plain exceptions for an answer it cannot read
        _LOGGER.debug("NetBIOS question failed: error=%s", type(err).__name__)
        return None, False
    finally:
        service.close()
    if names is None:
        return None, False
    return next((name for item in names if (name := usable_name(item.rstrip("\x00 "), address))), None), True
