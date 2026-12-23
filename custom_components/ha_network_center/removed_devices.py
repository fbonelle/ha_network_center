"""Why a removed device does not come back at the next reading.

Removing a device erases everything Network Center knows of it. The inventory, however, is
read anew each time from what Home Assistant, the routers, the DHCP cache, the ARP table and
the Wi-Fi listeners say, and some of them name a device long after it left: Home Assistant
keeps its registry entry, a listener or another MQTT device its retained discovery message.
Network Center removes nothing there, so the device would be listed again at once, without
anything having seen it.

All that is kept to prevent it is a trace: keyed digests that recognise the device when a source
names it, and from which neither its name nor its addresses can be read. No view lists it. It
goes as soon as something sees the device on the network again (a router or a scan has it at
home, a listening Wi-Fi listener hears it, it answered the address sweep, or a cache gives an
address it did not give when the device was removed), or once nothing names it any more.

These helpers work on plain data; the discovery monitor keeps the traces in its store.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from hashlib import blake2b
from typing import Any

# The traces kept at most: the oldest leaves first.
MAX_REMOVED = 500
# The sources that give an address without telling whether the device is there now.
CACHES = frozenset({"arp", "dhcp"})


def digest(salt: str, text: str) -> str:
    """What stands for an identifier in a trace: it recognises the same one, and does not give it back."""
    return blake2b(text.encode(), digest_size=16, key=salt.encode()[:64]).hexdigest()


def _digests(salt: str, texts: Iterable[str]) -> set[str]:
    return {digest(salt, text) for text in texts}


def _cached(salt: str, row: Mapping[str, Any]) -> set[str]:
    """The addresses the DHCP cache and the ARP table give for a row, each behind its source."""
    return {f"{source} {digest(salt, ip)}" for ip, sources in row.get("ip_sources", {}).items() for source in sources if source in CACHES}


def seen_by(row: Mapping[str, Any]) -> list[str]:
    """The sources that see an inventory row on the network now, its attached reports included."""
    return sorted({source for part in (row, *row.get("reports", ())) for source in part.get("seen_now", ())})


def identifiers(parts: Iterable[Mapping[str, Any]], keys: Iterable[str]) -> tuple[set[str], set[str]]:
    """The registry and inventory keys of a device, and its MAC addresses.

    ``parts`` are its inventory row and the reports attached to it.
    """
    parts = list(parts)
    names = {*keys, *(part["key"] for part in parts if not part.get("node")), *(part["device"] for part in parts if part.get("device"))}
    return names, {mac for part in parts for mac in part.get("macs", ())}


def trace(salt: str, parts: Iterable[Mapping[str, Any]], keys: Iterable[str], at: float) -> dict[str, Any] | None:
    """The trace of a removed device; None when nothing identifies it, a record typed by hand for instance."""
    parts = list(parts)
    names, macs = identifiers(parts, keys)
    if not names and not macs:
        return None
    return {"keys": sorted(_digests(salt, names)), "macs": sorted(_digests(salt, macs)), "at": at,
            "held": sorted(set().union(*(_cached(salt, part) for part in parts)))}


def _names(salt: str, item: Mapping[str, Any], row: Mapping[str, Any]) -> bool:
    """Whether a row is this removed device: one of its keys, or no other MAC address than its own."""
    keys = _digests(salt, filter(None, (row["key"], row.get("device"))))
    return not keys.isdisjoint(item["keys"]) or (bool(row["macs"]) and _digests(salt, row["macs"]) <= set(item["macs"]))


def _seen_again(salt: str, item: Mapping[str, Any], row: Mapping[str, Any]) -> bool:
    """Whether a row of a removed device shows it on the network again."""
    return bool(row.get("seen_now")) or not _cached(salt, row) <= set(item["held"])


def left_out(salt: str, row: Mapping[str, Any], removed: Collection[Mapping[str, Any]]) -> bool:
    """Whether a row stays out of the inventory: a removed device, without a record, that nothing sees."""
    if row["node"]:
        return False
    mine = [item for item in removed if _names(salt, item, row)]
    return bool(mine) and not any(_seen_again(salt, item, row) for item in mine)


def settle(salt: str, removed: Iterable[Mapping[str, Any]], rows: Collection[Mapping[str, Any]], unread: Collection[str],
           registered: Iterable[str]) -> list[dict[str, Any]]:
    """The traces still needed after a reading.

    ``rows`` are all the rows of the reading, left out or not, and ``registered`` the devices
    Home Assistant still holds. A device seen again, given a record, or that nothing names any
    more leaves no trace. An address that is no longer cached stops counting as held, unless
    its source was not read (``unread``): once it comes back, so does the device.
    """
    listed = _digests(salt, registered)
    kept = []
    for item in removed:
        mine = [row for row in rows if _names(salt, item, row)]
        if any(row["node"] or _seen_again(salt, item, row) for row in mine):
            continue
        current = set().union(*(_cached(salt, row) for row in mine))
        held = [value for value in item["held"] if value in current or value.partition(" ")[0] in unread]
        if mine or held or not listed.isdisjoint(item["keys"]):
            kept.append({**item, "held": held})
    return kept


def decode_trace(raw: Any) -> dict[str, Any] | None:
    """One trace read back from the store, or None when a field cannot be read."""
    if not isinstance(raw, dict):
        return None
    lists = {field: raw.get(field) for field in ("keys", "macs", "held")}
    if not all(isinstance(value, list) and all(isinstance(text, str) for text in value) for value in lists.values()):
        return None
    at = raw.get("at")
    if isinstance(at, bool) or not isinstance(at, (int, float)) or not 0 <= at < 1e12:
        return None
    return {**lists, "at": at}
