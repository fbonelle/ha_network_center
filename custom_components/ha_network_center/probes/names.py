"""Which of the names a device gives say something about it."""

from __future__ import annotations

import re

_MAC_NAME = re.compile(r"(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}", re.I)
_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9_-]{0,61}[A-Za-z0-9])?")
# Host names that say nothing about a device: the defaults operating systems, firmware and
# routers send or show when a device names nothing, and the placeholders of name services.
GENERIC_HOST_NAMES = frozenset({
    "localhost", "unknown", "none", "null", "host", "client", "device", "dhcp",
    "linux", "android", "espressif", "private", "network device",
})


def named_by_mac(name: str) -> bool:
    """Whether a name is a MAC address: an equipment added before any source named it."""
    return bool(_MAC_NAME.fullmatch(name.strip()))


def usable_name(name: str | None, address: str) -> str | None:
    """The host part of a name, unless it says nothing: the address rewritten, a MAC address, a placeholder."""
    if not name:
        return None
    host = name.rstrip(".").split(".", 1)[0]
    if not _LABEL.fullmatch(host) or host.lower() in GENERIC_HOST_NAMES or named_by_mac(host):
        return None
    octets = address.split(".")
    numbers = re.findall(r"\d+", name.rstrip("."))
    # `192-0-2-41`, `ip-192-0-2-41`, `41.2.0.192.in-addr.arpa`, `host41`: the address, or its last part, rewritten.
    for start in range(len(numbers) - 3):
        if numbers[start:start + 4] in (octets, octets[::-1]):
            return None
    if re.fullmatch(r"[A-Za-z]*[-_]?" + re.escape(octets[-1]), host) and host.lower().rstrip("0123456789-_") in GENERIC_HOST_NAMES | {"ip", "pc", ""}:
        return None
    return host


def readable(text: str) -> str:
    """Read again a name that its source decoded as Latin-1 while it was UTF-8.

    A vendor name such as "Example Co.，Ltd" then reads "Example Co.ï¼\\x8cLtd". Only a text
    that is valid UTF-8 once written back as Latin-1 changes: an accented name that was read
    correctly is not, and stays as it is.
    """
    if text.isascii():
        return text
    try:
        return text.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text
