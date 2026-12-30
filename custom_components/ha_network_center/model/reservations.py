"""The addresses a router keeps for given devices, and what its list says of each equipment.

A router whose integration gives that list says itself which addresses are fixed: nothing has to
be declared on its network but an address set on the equipment itself, which no router knows.
Elsewhere the administrator's word stands. The list is only read; it is never written to a router.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

# The reservations of one router that are kept, far beyond what a home router holds.
MAX_RESERVATIONS = 1024


@dataclass(frozen=True, slots=True)
class Reservations:
    """The reservations one router holds, as its integration last gave them."""

    # The integration that reads them, and when it last did.
    source: str
    at: float
    # By the MAC address of the device: the address kept for it, and the name the router gives it.
    kept: Mapping[str, tuple[str, str]]
    # Whether the integration gives the list now; the last one it gave stands meanwhile.
    current: bool = True

    def addresses(self, macs: Iterable[str]) -> list[str]:
        """The addresses kept for an equipment, which can have several interfaces."""
        return [self.kept[mac][0] for mac in macs if mac in self.kept]

    def stored(self) -> dict[str, Any]:
        return {"source": self.source, "at": self.at, "kept": {mac: list(item) for mac, item in self.kept.items()}}


def assignment(record: Mapping[str, Any], listed: Reservations | None) -> str:
    """How an equipment gets its address: as its router says, where its list is read, else as declared.

    An address set on the equipment itself is declared everywhere: a router knows nothing of it.
    An equipment of several interfaces that uses another address than the one kept is on an
    interface the router keeps none for, when it has one: that address can change.
    """
    declared = str(record.get("ip_assignment") or "dynamic")
    if listed is None or declared == "static":
        return declared
    macs = record.get("mac_addresses", ())
    kept = listed.addresses(macs)
    return "reserved" if kept and (record.get("ip") in kept or len(kept) == len(macs)) else "dynamic"
