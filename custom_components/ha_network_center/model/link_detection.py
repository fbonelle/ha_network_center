"""The link of an equipment as its sources show it, when no link is declared.

A link an administrator declares always wins. Without one, the link is detected at each
refresh from the most direct evidence: a radio reading (a band, a network name, a BSSID or an
access point that serves the client) means Wi-Fi, whatever the router reports, because a
router sees the clients of an access point outside its mesh as wired; otherwise the medium
the router reports for a present client. The last detected link is kept while the equipment
is away, as long as its last access point is (``last_radio_days``), and published as such.
An equipment that answers while no source has ever told its link is asked about once that
has lasted ``link_unknown_days``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

# The links an administrator declares; anything else leaves the link to the sources.
DECLARED_LINKS = frozenset({"wired", "wifi", "mesh"})
# The roles whose link is part of the backbone an administrator declares: never detected or asked.
INFRASTRUCTURE_ROLES = frozenset({"gateway", "router", "switch", "access_point"})


def current_link(info: Mapping[str, Any], band: Any, access_point: str | None) -> tuple[str, str] | None:
    """The link the readings of this refresh show, with where it comes from (``radio`` or ``router``)."""
    if band is not None or access_point or info.get("observed_bssid") or info.get("observed_ssid"):
        return "wifi", "radio"
    if (medium := info.get("reported_medium")) in ("wired", "wifi"):
        return medium, "router"
    return None


def detected_payload(found: tuple[str, str, float | None, float | None] | None) -> dict[str, Any]:
    """The fields a record publishes for a detected link: the link, its origin and, once remembered, its time and band."""
    if found is None:
        return {}
    link, source, at, band = found
    return {"detected_link": link, "detected_link_source": source, **({"detected_link_at": at} if at is not None else {}),
            **({"detected_band_ghz": band} if band is not None else {})}
