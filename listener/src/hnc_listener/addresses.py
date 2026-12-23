"""MAC addresses and the lists of BSSIDs Network Center hands to the listener.

Network Center fills up to ``SLOTS`` text entities, each with at most ``PER_SLOT`` BSSIDs
written as 12 lowercase hexadecimal digits separated by one space. That form fits the 255
characters Home Assistant allows for an entity state (19 x 12 + 18 = 246). One more text
entity, in the same form, holds the BSSIDs of the radio to follow, empty when the listener
shares its time between the declared radios. Inside the listener every address is a
lowercase, colon-separated string such as ``02:00:5e:00:00:01``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

# Number of "BSSIDs to listen to" text entities, and the BSSIDs one of them holds.
SLOTS = 4
PER_SLOT = 19

# The "radio to follow" text entity holds the BSSIDs of one radio, in the form of a slot.
FOLLOW = "follow"

# The pattern declared in MQTT discovery: Home Assistant refuses a value that does not match.
SLOT_PATTERN = r"^$|^[0-9a-f]{12}( [0-9a-f]{12}){0,18}$"
_SLOT = re.compile(SLOT_PATTERN)
_COLON_MAC = re.compile(r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$")
# The address no station has.
NULL = "00:00:00:00:00:00"


def compact(mac: str) -> str:
    """``02:00:5e:00:00:01`` as ``02005e000001``, the form used in slots and identifiers."""
    return mac.replace(":", "").lower()


def colon(hex12: str) -> str:
    """``02005e000001`` as ``02:00:5e:00:00:01``."""
    return ":".join(hex12[i:i + 2] for i in range(0, 12, 2))


def normalize(mac: str | None) -> str | None:
    """A MAC address in lowercase colon form, or None when the value is not one."""
    if not mac:
        return None
    value = mac.strip().lower().replace("-", ":")
    return value if _COLON_MAC.match(value) else None


def is_unicast(mac: str) -> bool:
    """Whether the address names one station: its group bit (first octet, bit 0) is clear."""
    return not int(mac[0:2], 16) & 1


def parse_slot(value: str) -> frozenset[str] | None:
    """The BSSIDs one slot holds, or None when the value does not follow the slot form.

    A BSSID names one radio: a list that holds a group address (the broadcast address is
    one) or the null address is refused whole. Declared, such an address would let through
    the frames of stations that have nothing to do with the declared access points.
    """
    text = value.strip().lower()
    if not _SLOT.fullmatch(text):
        return None
    found = frozenset(colon(item) for item in text.split())
    if any(not is_unicast(mac) or mac == NULL for mac in found):
        return None
    return found


def slot_values(bssids: Iterable[str]) -> list[str]:
    """``bssids`` spread over the slots in sorted order, as Network Center writes them.

    Raises ValueError when they do not fit in the slots.
    """
    ordered = sorted({compact(mac) for mac in bssids})
    if len(ordered) > SLOTS * PER_SLOT:
        raise ValueError(f"at most {SLOTS * PER_SLOT} BSSIDs fit in the slots")
    return [" ".join(ordered[i * PER_SLOT:(i + 1) * PER_SLOT]) for i in range(SLOTS)]
