"""What a device declares of itself over SNMP, asked by one GET (version 2c, community ``public``) that writes nothing (pysnmp).

It reads the name, the description, and the manufacturer and model of the chassis (ENTITY-MIB).
The description is shown as read, and never parsed into a model.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Any

from . import asking
from .names import readable, usable_name

_LOGGER = logging.getLogger(__name__)
SNMP_PORT = 161
# What is read: sysDescr, sysName, then the manufacturer and model of the first physical entity.
SYS_DESCR = "1.3.6.1.2.1.1.1.0"
SYS_NAME = "1.3.6.1.2.1.1.5.0"
ENT_MFG_NAME = "1.3.6.1.2.1.47.1.1.1.1.12.1"
ENT_MODEL_NAME = "1.3.6.1.2.1.47.1.1.1.1.13.1"
SNMP_OIDS = (SYS_DESCR, SYS_NAME, ENT_MFG_NAME, ENT_MODEL_NAME)
_FIELDS = {SYS_DESCR: "description", SYS_NAME: "name", ENT_MFG_NAME: "manufacturer", ENT_MODEL_NAME: "model"}
# A manufacturer or model that says nothing about the device.
_EMPTY_VALUES = frozenset({"", "unknown", "n/a", "na", "none", "null", "not available", "default", "-", "0"})


def _text(value: Any) -> str | None:
    """A text value an agent returned, readable and bounded; None for an empty or placeholder value."""
    from pyasn1.type import univ

    # No such object or instance (a Null), or no value at all: the agent does not hold that variable.
    if not isinstance(value, univ.OctetString) or isinstance(value, univ.Null) or not value.isValue:
        return None
    text = readable(value.asOctets().decode("utf-8", "replace")).replace("\x00", "").strip()
    text = " ".join(text.split())
    return text[:160] if text.casefold() not in _EMPTY_VALUES else None


def snmp_values(binds: Sequence[tuple[Any, Any]]) -> dict[str, str]:
    """What the variables an agent returned say: name, description, manufacturer and model, each when present."""
    found: dict[str, str] = {}
    for oid, value in binds:
        field = _FIELDS.get(str(oid))
        if field and (text := _text(value)):
            found[field] = text
    if "name" in found:
        # A system name is a host name, often qualified: its first label is kept, unless it says nothing.
        if name := usable_name(found["name"], "0.0.0.0"):
            found["name"] = name
        else:
            del found["name"]
    return found


class SnmpReader:
    """The SNMP engine, created once outside the event loop, and the GET of one device."""

    def __init__(self) -> None:
        self.engine: Any = None
        self.api: Any = None

    @staticmethod
    def _create() -> tuple[Any, Any]:
        # Importing the library, building its engine and loading its MIB modules read files from
        # disk: never in the event loop. pysnmp loads the modules lazily at its first request
        # otherwise, so they are loaded here, into the view the engine keeps in its cache, as
        # Home Assistant's own SNMP integration does.
        from pysnmp.hlapi.v3arch import asyncio as api
        from pysnmp.smi import view

        engine = api.SnmpEngine()
        controller = view.MibViewController(engine.message_dispatcher.mib_instrum_controller.get_mib_builder())
        engine.cache["mibViewController"] = controller
        controller.mibBuilder.load_modules()
        return engine, api

    async def ready(self, run_in_executor: Callable[[Callable[[], tuple[Any, Any]]], Any]) -> None:
        """Create the engine outside the event loop, once."""
        if self.engine is None:
            self.engine, self.api = await run_in_executor(self._create)

    async def identity(self, address: str) -> tuple[dict[str, str], bool]:
        """One GET of the identity variables. Returns what the device declares and whether it answered."""
        api = self.api
        try:
            target = await api.UdpTransportTarget.create((address, SNMP_PORT), timeout=asking.TIMEOUT_SECONDS, retries=0)
            error, status, _, binds = await api.get_cmd(
                self.engine, api.CommunityData("public", mpModel=1), target, api.ContextData(),
                *(api.ObjectType(api.ObjectIdentity(oid)) for oid in SNMP_OIDS), lookupMib=False)
        except Exception as err:  # noqa: BLE001 - the library raises its own errors for an unreachable target
            _LOGGER.debug("SNMP question failed: error=%s", type(err).__name__)
            return {}, False
        if error:
            return {}, False
        if status:
            # An agent that refuses the whole request answered all the same: it holds no such variables.
            return {}, True
        return snmp_values([(oid, value) for oid, value in binds]), True

    def close(self) -> None:
        """Close the engine's transports, at unload."""
        if self.engine is not None:
            self.engine.close_dispatcher()
            self.engine = None
