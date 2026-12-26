"""The identification probes: which there are, what they propose, and how long what they obtained is kept.

Each asks an equipment itself for its name and its hardware identity (``probes/`` says what
each one sends). Each is off unless an administrator turns it on, and each only:

- asks a private IPv4 address (RFC 1918) already observed, on a network the Home Assistant
  host is directly attached to, for a configured or inventory device that is not ignored;
- asks it once per interrogation cycle at most, answered or not, and asks at most 50 devices
  per reading, four at a time, waiting 2 s for each answer;
- reads and never writes.

A name obtained is only proposed. A manufacturer or a model fills the record's identity at
the lowest rank, above the vendor of the MAC prefix only.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

PROBES = ("mdns", "netbios", "snmp")
# A probe result is forgotten once the device has not been seen for this long.
FORGET_SECONDS = 30 * 86400


def proposed_name(results: Mapping[str, Mapping[str, Any]]) -> tuple[str, str] | None:
    """The name the probes propose and the probe that gave it: mDNS, then NetBIOS, then SNMP."""
    for probe in PROBES:
        if isinstance(result := results.get(probe), Mapping) and isinstance(name := result.get("name"), str) and name:
            return name, probe
    return None
