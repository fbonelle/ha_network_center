"""What one supervision refresh reads, and the small helpers its steps share.

The readings travel from the source reading to the publication of the snapshot; the
helpers decide what is worth publishing again and which fields a row leaves out.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from .health import Health


@dataclass
class RefreshReadings:
    """What one refresh read from the sources, before health is evaluated."""

    network_routers: dict[Any, str]
    estimated_wifi: dict[Any, str]
    wifi: dict[UUID, dict[str, Any]]
    sources: Counter[str] | None
    # The device registry, which says whether a linked device is on the network.
    devices: Any = None
    # The equipment whose entry of ``network_routers`` rests on its address alone (the declared
    # LAN that holds it): an estimate, which a router that reports the client, the network name
    # it is seen on, a declared network or a Wi-Fi listener replaces.
    estimated_networks: set[Any] = field(default_factory=set)
    observations: list[Any] = field(default_factory=list)
    powered_off: set[UUID] = field(default_factory=set)
    # Among them, those whose power switch says off, whatever an administrator declared.
    cut_off: set[UUID] = field(default_factory=set)
    node_power: dict[UUID, float] = field(default_factory=dict)
    node_traffic: dict[UUID, float] = field(default_factory=dict)
    # What is read now about each equipment's link: signal, negotiated rates, response time.
    link_quality: dict[UUID, dict[str, Any]] = field(default_factory=dict)
    node_sources: dict[UUID, dict[str, Any]] = field(default_factory=dict)
    # The application services of each equipment and what they said, apart from its reachability.
    services: dict[UUID, list[dict[str, Any]]] = field(default_factory=dict)
    inventory_values: dict[UUID, dict[str, str | bool | None]] = field(default_factory=dict)
    observed_wifi: dict[UUID, str] = field(default_factory=dict)
    # Last access point observed for clients that no current reading places, with its time.
    last_wifi: dict[UUID, tuple[str, float]] = field(default_factory=dict)
    wifi_bands: dict[UUID, tuple[Any, Any]] = field(default_factory=dict)
    # Clients whose access point is deduced from the network name they are seen on.
    deduced_wifi: set[UUID] = field(default_factory=set)
    # Clients a Wi-Fi listener hears with a declared BSSID, placed under its access point.
    listener_wifi: set[UUID] = field(default_factory=set)
    # The equipment read through another tracker of its router than the declared one: the one of
    # the address it is connected with now (see ``_follow_present_trackers``).
    followed: dict[UUID, Any] = field(default_factory=dict)
    # What a Wi-Fi listener hears of each equipment now: its latest frame, whatever places it.
    heard_frames: dict[UUID, Any] = field(default_factory=dict)
    # Clients placed where a listener hears them although their router names another access point,
    # and those no listener hears, left where they were last known while their router is doubted.
    overruled: frozenset[UUID] = frozenset()
    kept_wifi: frozenset[UUID] = frozenset()
    # What the router of each of them says: its access point and its band. The Journal goes on
    # telling what the routers say.
    named_wifi: dict[UUID, str] = field(default_factory=dict)
    named_bands: dict[UUID, tuple[Any, Any]] = field(default_factory=dict)
    # The declared BSSID a Wi-Fi listener hears each client with, whatever places the client.
    heard_bssids: dict[UUID, str] = field(default_factory=dict)
    # Where a Wi-Fi listener last heard each client it hears no longer: the access point, when, and the band.
    left_radios: dict[UUID, tuple[str, float, float | None]] = field(default_factory=dict)
    # The addresses of each equipment a Wi-Fi listener heard with a declared BSSID, and when: those
    # interfaces are on Wi-Fi, whatever a router says of them.
    radio_macs: dict[UUID, dict[str, float]] = field(default_factory=dict)
    # What a client said it can do when it asked to join, as a Wi-Fi listener heard it.
    wifi_capabilities: dict[UUID, dict[str, Any]] = field(default_factory=dict)
    # What the listeners hear of each declared radio, by BSSID (band, channel, width, standard).
    heard_radios: dict[str, dict[str, Any]] = field(default_factory=dict)
    # The Wi-Fi standard and declared capacity of the radio each client is on.
    wifi_links: dict[UUID, dict[str, Any]] = field(default_factory=dict)
    # What the clients' readings complete or propose on the declared radios.
    radio_fills: list[dict[str, Any]] = field(default_factory=list)
    radio_proposals: list[dict[str, Any]] = field(default_factory=list)
    # The access points a router names that no record answers to: those their MAC address tells for
    # certain, those to ask about, and what each waiting client's router names.
    ap_fills: list[dict[str, Any]] = field(default_factory=list)
    ap_questions: list[dict[str, Any]] = field(default_factory=list)
    unknown_aps: dict[UUID, str] = field(default_factory=dict)
    # The declared ports of each switch, and the smallest declared capacity on the path to each equipment.
    ports: dict[UUID, dict[str, Any]] = field(default_factory=dict)
    path_rates: dict[UUID, dict[str, Any]] = field(default_factory=dict)
    # The link detected for each equipment without a declared one: the link, its origin
    # (radio, router or last_known) and, for a remembered link, the time it was last seen and its band.
    detected_links: dict[UUID, tuple[str, str, float | None, float | None]] = field(default_factory=dict)
    # Clients their tracker no longer reports, kept on the network of the router declared for it.
    kept_on_router: int = 0


@dataclass(frozen=True, slots=True)
class DecidedPass:
    """What the health of one refresh was decided from, so that it can be decided again as it was then.

    Kept during a pause of supervision alone: a maintenance started or ended meanwhile, or a
    switch-off declared or withdrawn, is then shown on what was read when the pause began.
    """

    readings: RefreshReadings
    now: float
    # The state of each equipment before that refresh, and those a setting asked to read again.
    before: Mapping[UUID, Health]
    settled: frozenset[UUID]
    checkins: Mapping[UUID, float]
    grace: int
    # The failures whose grace was under way once it was decided, out of any maintenance.
    waiting: frozenset[UUID] = frozenset()


def published_power(previous: Mapping[UUID, float], current: Mapping[UUID, float]) -> dict[UUID, float]:
    """Keep the published power of each equipment until it moves by 1 W or 5 %, whichever is larger.

    A smart plug reports tenths of a watt: publishing each of them would send a new revision of
    the whole network every few seconds for a figure nobody reads at that precision.
    """
    published: dict[UUID, float] = {}
    for node_id, watts in current.items():
        before = previous.get(node_id)
        keep = before is not None and abs(watts - before) < max(1.0, 0.05 * abs(before))
        published[node_id] = before if keep and before is not None else watts
    return published


def compact(values: Mapping[str, Any]) -> dict[str, Any]:
    """Drop the fields left at their default: None, False, empty lists and no services.

    A zero that is a setting, such as a grace period of 0 s, differs from its default
    (None) and is kept.
    """
    return {key: value for key, value in values.items()
            if value is not None and value is not False and value != [] and not (value == 0 and key == "services")}
