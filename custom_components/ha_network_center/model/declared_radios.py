"""The radios a tree declares, by BSSID and by the name each access point gives itself."""

from __future__ import annotations

import re
from collections import defaultdict
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .models import Node
    from .topology import Topology


RADIO_NODES = {"router", "gateway", "access_point"}
_BSSID = re.compile(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", re.I)


def bssid(value: str) -> str | None:
    """A unicast address in lower case with colons, or nothing for a text that is no such address."""
    address = value.strip().lower().replace("-", ":")
    if _BSSID.fullmatch(address) and address != "00:00:00:00:00:00" and not int(address[:2], 16) & 1:
        return address
    return None


class DeclaredRadios:
    """The radios and access point names of a declared tree; a declaration that contradicts itself is refused."""

    def __init__(self, topology: Topology) -> None:
        self.radios: dict[str | None, str] = {}
        self.bands: dict[str | None, float] = {}
        # The radio equipment below each record, by the names it goes by and by its addresses.
        self.ap_names: defaultdict[tuple[str, str], list[str]] = defaultdict(list)
        self.ap_macs: defaultdict[tuple[str, str], list[str]] = defaultdict(list)
        for node in topology.nodes.values():
            if (node.radio_bssids or node.reported_ap_name) and node.node_type not in RADIO_NODES:
                raise ValueError("Radio settings require a wireless infrastructure node")
            for raw in node.radio_bssids.split():
                mac, separator, band = raw.partition("@")
                address = bssid(mac)
                if separator:
                    if band not in {"2.4", "5", "6"}:
                        raise ValueError("Invalid radio band")
                    self.bands[address] = float(band)
                if not address or address in self.radios:
                    raise ValueError("Invalid or ambiguous radio address")
                self.radios[address] = str(node.node_id)
            if node.node_type in RADIO_NODES:
                # Only resolve vendor AP names inside the configured observer's branch.
                names = {n.strip().casefold() for n in (node.name, node.reported_ap_name) if n.strip()}
                macs = {*node.mac_addresses, *(address for address, owner in self.radios.items() if address and owner == str(node.node_id))}
                ancestor: Node | None = node
                while ancestor:
                    for name in names:
                        self.ap_names[str(ancestor.node_id), name].append(str(node.node_id))
                    for mac in macs:
                        self.ap_macs[str(ancestor.node_id), mac].append(str(node.node_id))
                    ancestor = topology.nodes.get(ancestor.parent_id) if ancestor.parent_id else None
            if bool(node.router_tracker) != bool(node.tracker_router_id):
                raise ValueError("Router tracker and observing router must be configured together")
            if node.tracker_router_id:
                router = topology.nodes.get(node.tracker_router_id)
                if not router or router.node_type not in {"router", "gateway"} or router == node:
                    raise ValueError("Invalid observing router")
