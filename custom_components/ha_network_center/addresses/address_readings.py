"""What the sources say of an equipment: the address its record follows, its hardware identity and its host name.

Every address reading is ranked by how directly it describes the equipment now; the record
takes the address the most direct readings agree on. The manufacturer and model come from
the most precise source, and a vaguer one never replaces them.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any

from homeassistant.helpers import device_registry as dr

from ..agents.findings import AGENT
from ..inventory.network_inventory import NETWORK, handed_out, placed_address
from ..probes.names import readable
from ..model.models import meaningful_hostname
from ..sources.registry import hardware_identity

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

IDENTITY_FIELDS = ("manufacturer", "model")


def held_change(state: dict[str, Any], before: str, after: str, sources: list[str], now: float, stable: float) -> dict[str, Any] | None:
    """The change of identity to tell now, once the new one has held; ``state`` keeps the one that waits.

    A source that alternates between two identities would write a Journal line at each reading. As for the
    Wi-Fi changes, an identity is told once it has held for ``stable`` seconds: ``identity_pending`` keeps the
    identity the Journal last knew (``before``), the new one, since when and who gave it. An identity that comes
    back to the one last told is no change, and another one starts its own wait. Returns the pending change
    that has held, taken out of the state.
    """
    pending = state.get("identity_pending")
    told = pending["before"] if isinstance(pending, dict) else before
    if not told or not after or after == told:
        # A first identity is a starting point, and one that came back was never told to have left.
        state.pop("identity_pending", None)
        return None
    if not isinstance(pending, dict) or pending["value"] != after:
        state["identity_pending"] = {"before": told, "value": after, "since": now, "sources": sources}
        return None
    if now - pending["since"] < stable:
        return None
    del state["identity_pending"]
    return pending


def may_tell(state: dict[str, Any], now: float, limit: float) -> bool:
    """Count one identity or name line told for the equipment today; False once its daily share is spent."""
    day = int(now // 86400)
    told = state.get("told_day")
    count = told["count"] if isinstance(told, dict) and told.get("day") == day else 0
    if count >= limit:
        return False
    state["told_day"] = {"day": day, "count": count + 1}
    return True


def identity_precision(source: Any) -> int:
    """How precisely a source names a manufacturer or a model: the registry, a report, SNMP, then a MAC prefix."""
    return 0 if source == "registry" else 3 if source == "oui" else 2 if source == "snmp" else 1


def kept_identity(identity: Mapping[str, dict[str, str]], previous: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, str]]:
    """What a reading may replace of the identity read before.

    A source that stops reporting takes nothing back: the last identity a more precise source
    gave is kept, and a vaguer one never replaces it.
    """
    return {field: value for field, value in identity.items() if field not in previous
            or identity_precision(value["source"]) <= identity_precision(previous[field].get("source"))}


def address_readings(row: Mapping[str, Any]) -> dict[str, tuple[int, list[str]]]:
    """Every address read for an equipment and its confirmed reports: how direct, and from which sources."""
    found: dict[str, tuple[int, list[str]]] = {}
    for source in (row, *row.get("reports", ())):
        for ip in source["ips"]:
            rank = source.get("ip_rank", {}).get(ip, NETWORK)
            names = source.get("ip_sources", {}).get(ip, [])
            if ip in found:
                rank = min(rank, found[ip][0])
                names = list(dict.fromkeys([*found[ip][1], *names]))
            found[ip] = (rank, list(names))
    return found


def _preferred(readings: Mapping[str, tuple[int, list[str]]], current: str | None) -> str | None:
    """The address the most direct sources agree on, or None while they name several."""
    if not readings:
        return None
    best = min(rank for rank, _ in readings.values())
    ips = [ip for ip, (rank, _) in readings.items() if rank == best]
    if len(ips) == 1:
        return ips[0]
    if current in ips:
        return current
    # Several interfaces answer: a router's client list names the one it routes to.
    routed = [ip for ip in ips if any(source not in ("dhcp", "arp", AGENT) for source in readings[ip][1])]
    return routed[0] if len(routed) == 1 else None


def followed_addresses(rows: Iterable[Mapping[str, Any]], records: Mapping[str, Mapping[str, Any]]
                       ) -> dict[str, tuple[str, int, list[str]]]:
    """The address each configured equipment should carry now, with its directness and sources.

    An address two equipment claim goes to the one whose reading is the most direct; when
    the readings are equally direct nobody takes it.
    """
    wanted: dict[str, tuple[str, int, list[str]]] = {}
    # Two networks can use the same addresses: an address is claimed on its own network only.
    sites: dict[str, str | None] = {}
    for row in rows:
        key = row.get("node")
        if not key or key not in records or row["policy"] == "ignore":
            continue
        readings = address_readings(row)
        if ip := _preferred(readings, records[key].get("ip")):
            wanted[key] = (ip, *readings[ip])
            sites[key] = placed_address(row, ip)[0]
    claims = defaultdict(list)
    for key, (ip, rank, _) in wanted.items():
        claims[sites[key], ip].append((rank, key))
    for claimants in claims.values():
        if len(claimants) > 1:
            best = min(rank for rank, _ in claimants)
            winners = [key for rank, key in claimants if rank == best]
            for _, key in claimants:
                if len(winners) != 1 or key != winners[0]:
                    del wanted[key]
    return wanted


def released_addresses(rows: Iterable[Mapping[str, Any]], records: Mapping[str, Mapping[str, Any]]) -> dict[str, str]:
    """The followed address each configured equipment gives back because another device holds it now.

    An address the equipment no longer reads itself, that a network reading (a router's
    client list, a lease, a neighbour) gives to a device of other MAC addresses, was handed
    out again: the record lets it go instead of hiding that device behind a remembered address.
    A device that is probably another interface of the same network equipment does not count
    (see ``handed_out``).
    """
    rows = list(rows)
    held: dict[tuple[str | None, str], list[frozenset[str]]] = defaultdict(list)
    for row in rows:
        for source in (row, *row.get("reports", ())):
            for ip in source["ips"]:
                if source.get("ip_rank", {}).get(ip, NETWORK) == NETWORK:
                    held[placed_address(source, ip)].append(frozenset(source.get("macs", ())))
    released: dict[str, str] = {}
    for row in rows:
        key = row.get("node")
        if not key or key not in records or row["policy"] == "ignore" or not (ip := records[key].get("ip")):
            continue
        own = {*row["macs"], *records[key].get("mac_addresses", ())}
        if own and ip not in address_readings(row) and any(handed_out(macs, own, row) for macs in held.get(placed_address(row, ip), ())):
            released[key] = ip
    return released


def reported_identity(hass: HomeAssistant, row: Mapping[str, Any], record: Mapping[str, Any]) -> dict[str, dict[str, str]]:
    """The manufacturer and model the most precise source gives, each with its source.

    The Home Assistant device linked to the record comes first, then the other registry
    reports of the equipment, then what a router or another integration says about it.
    """
    found: dict[str, dict[str, str]] = {}
    linked = dr.async_get(hass).async_get(record["device_id"]) if record.get("device_id") else None
    if isinstance(linked, dr.DeviceEntry) and not linked.disabled_by:
        for field, value in hardware_identity(hass, linked).items():
            found[field] = {"value": readable(value.strip())[:160], "source": "registry"}
    facts = [fact for source in (row, *row.get("reports", ())) for fact in source.get("identity", ())]
    for fact in sorted(facts, key=lambda fact: fact["source"] != "registry"):
        if fact["field"] in IDENTITY_FIELDS and fact["field"] not in found:
            found[fact["field"]] = {"value": str(fact["value"])[:160], "source": fact["source"]}
    return found


def reported_hostname(row: Mapping[str, Any]) -> str | None:
    """The most recent host name a source reports for this equipment, unless it says nothing about it."""
    names = [fact for source in (row, *row.get("reports", ())) for fact in source.get("identity", ())
             if fact["field"] == "hostname" and meaningful_hostname(str(fact["value"]))]
    if not names:
        return None
    return str(max(names, key=lambda fact: fact.get("at", 0))["value"]).strip()[:120] or None
