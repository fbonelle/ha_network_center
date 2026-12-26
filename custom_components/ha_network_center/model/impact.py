"""What stops with an equipment: the devices cut off, those another access point could take, those left without Internet.

Everything is read from the published rows of the snapshot, so the answer speaks of the attachments
the views draw: the declared parent, else the access point observed, estimated or last known, else
the router whose network the device is on. Nothing is measured and nothing is asked of the network.

When an equipment stops, each device below it falls in one group:

- ``local``: a router or a gateway of its own stands between it and the equipment (that router
  included). It keeps its local network and loses what lies above: the Internet access.
- ``movable``: a Wi-Fi client whose network another access point of the same router broadcasts on a
  band the client uses, and that access point goes on. Whether the signal reaches is not known.
- ``cut``: every other one.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

type Row = Mapping[str, Any]

NETWORK_OWNERS = frozenset({"gateway", "router"})
RADIO_NODES = frozenset({"gateway", "router", "access_point"})
# What a device can be plugged past: a switch or an access point adds nothing to its network but a way through.
_PASSED_THROUGH = frozenset({"switch", "access_point"})


def names_of_radio(radio: Mapping[str, Any]) -> list[str]:
    """The network names a published radio broadcasts, in their order; a BSSID without a name has none."""
    return [name for network in radio.get("networks") or () if (name := network.get("ssid"))]


@dataclass(frozen=True)
class Placement:
    """Where the views draw an equipment: its parent, whether only the network is known, and its link."""

    parent: str | None
    network_only: bool
    wireless: bool


def placement(row: Row) -> Placement:
    """The attachment the views show, by the same order of evidence (`displayNode` in the frontend)."""
    wired = row.get("link") == "wired"
    observed = None if wired else row.get("observed_wifi_parent_id")
    reading = observed or (None if wired else row.get("estimated_wifi_parent_id") or row.get("last_wifi_parent_id"))
    parent = row.get("parent_id") or reading or row.get("network_router_id")
    declared = row.get("link") not in (None, "unknown")
    if wired:
        wireless = False
    elif observed or (row.get("wifi_band_ghz") is not None and not declared):
        wireless = True
    else:
        wireless = (row.get("link") if declared else row.get("detected_link")) == "wifi"
    return Placement(parent, not row.get("parent_id") and not reading and bool(parent), wireless)


@dataclass(frozen=True)
class Impact:
    """What the stop of one equipment changes, by identifiers in the order of the tree."""

    cut: tuple[str, ...] = ()
    movable: tuple[str, ...] = ()
    local: tuple[str, ...] = ()
    # The access points that could take the clients of ``movable``.
    others: tuple[str, ...] = ()
    # Home Assistant loses the Internet access, or stops with it: no notification leaves.
    silences: bool = False

    @property
    def carries(self) -> int:
        return len(self.cut) + len(self.movable) + len(self.local)


@dataclass
class ImpactMap:
    """The attachments of one snapshot, read once and asked about any of its equipment."""

    rows: Mapping[str, Row]
    observer: str | None = None
    places: dict[str, Placement] = field(default_factory=dict)
    children: dict[str, list[str]] = field(default_factory=dict)
    # Network name -> (access point, band or None) for each declared radio that broadcasts it.
    broadcasts: dict[str, list[tuple[str, float | None]]] = field(default_factory=dict)

    @classmethod
    def of(cls, rows: Iterable[Row], observer: str | None) -> ImpactMap:
        """Read the rows of a snapshot; an observer that is no longer among them is none."""
        known = {row["node_id"]: row for row in rows}
        found = cls(known, observer if observer in known else None)
        for key, row in known.items():
            place = placement(row)
            if place.parent not in known or place.parent == key:
                place = Placement(None, False, place.wireless)
            found.places[key] = place
            if place.parent is not None:
                found.children.setdefault(place.parent, []).append(key)
            if row.get("node_type") in RADIO_NODES:
                for radio in row.get("wifi_radios") or ():
                    # A BSSID declared without a network name says nothing of a network.
                    for name in names_of_radio(radio):
                        found.broadcasts.setdefault(name, []).append((key, radio.get("band_ghz")))
        return found

    def above(self, key: str) -> list[str]:
        """The equipment between one and the top of its network, the nearest first."""
        chain: list[str] = []
        seen = {key}
        parent = self.places[key].parent
        while parent is not None and parent not in seen:
            seen.add(parent)
            chain.append(parent)
            parent = self.places[parent].parent
        return chain

    def owner(self, key: str) -> str | None:
        """The router or gateway whose network an access point extends: itself when it is one."""
        return next((item for item in (key, *self.above(key)) if self.rows[item].get("node_type") in NETWORK_OWNERS), None)

    def _below(self, key: str) -> list[tuple[str, bool]]:
        """Each device below an equipment, with whether a router of its own keeps its local network going."""
        found: list[tuple[str, bool]] = []
        seen = {key}
        waiting = [(child, False) for child in self.children.get(key, ())]
        while waiting:
            item, kept = waiting.pop(0)
            if item in seen:
                continue
            seen.add(item)
            kept = kept or self.rows[item].get("node_type") in NETWORK_OWNERS
            found.append((item, kept))
            waiting.extend((child, kept) for child in self.children.get(item, ()))
        return found

    def _names(self, key: str) -> tuple[set[str], set[float]]:
        """The network names a client needs one of, each to be found elsewhere, and the bands it uses.

        The name read now, else the usual one. Without either, every name its access point
        broadcasts on those bands: the client uses one of them, so each has to be broadcast
        elsewhere too.
        """
        row = self.rows[key]
        bands = {band for band in [row.get("wifi_band_ghz"), *(row.get("wifi_capabilities") or {}).get("bands", ())] if band}
        if name := row.get("observed_ssid") or row.get("usual_ssid"):
            return {name}, bands
        parent = self.places[key].parent
        radios = self.rows[parent].get("wifi_radios") or () if parent else ()
        used = [radio for radio in radios if not bands or radio.get("band_ghz") in (None, *bands)]
        return {name for radio in used for name in names_of_radio(radio)}, bands

    def _taken_by(self, key: str, stopped: set[str]) -> list[str]:
        """The access points that go on and could serve a client of one that stops, none when a doubt remains."""
        place = self.places[key]
        if (not place.wireless or place.parent is None or self.rows[key].get("node_type") in RADIO_NODES
                or self.children.get(key) or self.rows[place.parent].get("node_type") not in RADIO_NODES):
            return []
        if (network := self.owner(place.parent)) is None:
            # Without a router above, nothing says that another access point extends the same network.
            return []
        names, bands = self._names(key)
        found: list[str] = []
        for name in names:
            able = [item for item, band in self.broadcasts.get(name, ())
                    if item not in stopped and (not bands or band is None or band in bands) and self.owner(item) == network]
            if not able:
                return []
            found.extend(able)
        return list(dict.fromkeys(found))

    def of_stop(self, key: str) -> Impact:
        """What happens when one equipment stops."""
        below = self._below(key)
        stopped = {key, *(item for item, kept in below if not kept)}
        cut: list[str] = []
        movable: list[str] = []
        local: list[str] = []
        others: dict[str, None] = {}
        for item, kept in below:
            if kept:
                local.append(item)
            elif takers := self._taken_by(item, stopped):
                movable.append(item)
                others.update(dict.fromkeys(takers))
            else:
                cut.append(item)
        silences = self.observer is not None and (key == self.observer or key in self.above(self.observer))
        return Impact(tuple(cut), tuple(movable), tuple(local), tuple(others), silences)

    def shortcut(self) -> tuple[str, tuple[str, ...]] | None:
        """The router Home Assistant could be plugged into, and the equipment it would no longer depend on.

        Only switches and access points are passed through; a server that hosts Home Assistant is not.
        """
        if self.observer is None:
            return None
        spared: list[str] = []
        for item in self.above(self.observer):
            kind = self.rows[item].get("node_type")
            if kind in NETWORK_OWNERS:
                return (item, tuple(spared)) if spared else None
            if kind not in _PASSED_THROUGH:
                return None
            spared.append(item)
        return None


def _home_assistant(found: ImpactMap) -> dict[str, Any] | None:
    """What stands between Home Assistant and the Internet access, the nearest first."""
    if found.observer is None:
        return None
    shortcut = found.shortcut()
    return {"node_id": found.observer, "path": found.above(found.observer),
            **({"shortcut": {"node_id": shortcut[0], "spares": list(shortcut[1])}} if shortcut else {})}


def weak_points(rows: Iterable[Row], observer: str | None) -> dict[str, Any]:
    """Every equipment others depend on, with how many devices each group holds when it stops.

    Those Home Assistant reaches the Internet through come first, then those that carry the most.

    ``unplaced`` counts the devices attached to nothing (a gateway is the top of its network), and
    ``network_only`` the Wi-Fi clients whose access point is unknown: they count for their router
    alone, since nothing says which access point or switch they come through.
    """
    found = ImpactMap.of(rows, observer)
    carriers: list[dict[str, Any]] = []
    for key in found.children:
        impact = found.of_stop(key)
        carriers.append({"node_id": key, "carries": impact.carries, "cut": len(impact.cut), "movable": len(impact.movable),
                         "local": len(impact.local), "others": len(impact.others), "silences": impact.silences})
    carriers.sort(key=lambda item: (not item["silences"], -item["carries"],
                                 str(found.rows[item["node_id"]].get("name", "")).casefold()))
    return {
        "home_assistant": _home_assistant(found), "carriers": carriers,
        "unplaced": sum(place.parent is None and not found.children.get(key) and not found.rows[key].get("is_root")
                        and found.rows[key].get("node_type") not in NETWORK_OWNERS for key, place in found.places.items()),
        "network_only": sum(place.network_only and place.wireless for place in found.places.values()),
    }


def node_impact(rows: Iterable[Row], observer: str | None, node_id: str) -> dict[str, Any] | None:
    """What stops with one equipment, device by device; None for an equipment the rows do not hold."""
    found = ImpactMap.of(rows, observer)
    if node_id not in found.rows:
        return None
    impact = found.of_stop(node_id)
    return {"node_id": node_id, "cut": list(impact.cut), "movable": list(impact.movable), "local": list(impact.local),
            "others": list(impact.others), "silences": impact.silences, "home_assistant": _home_assistant(found)}
