"""What the notification of a new device says: its facts, read when a scan finds it, and their wording.

The facts come from the inventory row of the device, from the router tracker that lists it, from
the Wi-Fi listener that hears it, from the vendor of its MAC address and from the identification
probes. A fact nobody gives is left out: the notice never names what is missing. The facts are
kept with the notification until it is delivered, so a restart meanwhile loses none of them.

Every text a device or a router gave is data: it is cut to one printable line, and escaped where
the reader renders Markdown.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from ipaddress import AddressValueError, IPv4Address
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from ..addresses.address_readings import reported_hostname
from ..addresses.identity_probes import proposed_name
from ..connectors.base import ByName
from ..const import DOMAIN
from ..inventory.discovery import tracker_router
from ..model.declared_radios import ssid
from ..model.finite import is_finite
from ..model.freshness import observation_issue
from ..model.models import DEFAULT_CONNECTIVITY_MAX_AGE, meaningful_hostname
from ..sources.listeners import LISTENER_SOURCE, ListenerIndex, direct_listeners, heard_clients, is_listener_tracker
from ..sources.network_sources import client_band, serving_access_point, tracker_connector
from ..sources.provider_settings import DISABLED_SOURCES
from ..sources.wifi import tracker_medium
from .alert_messages import band_text

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

# The devices one notification describes; the others of the scan are counted. A push service cuts a longer text.
MOST_DEVICES = 10
_LONGEST_TEXT = 80
# How far ahead of the clock the time of a discovery may lie: the clock of the host can have been set back since.
_CLOCK_TOLERANCE_SECONDS = 86_400.0
# The facts kept with a waiting notification, all texts but the time of the discovery and the private address.
_TEXTS = ("key", "name", "inventory_name", "named_by", "manufacturer", "model", "mac", "ip", "link", "band",
          "access_point", "network", "router", "interface_of", "known")
_PROBE_NAMES = {"mdns": "mDNS", "netbios": "NetBIOS", "snmp": "SNMP"}
_MARKDOWN = re.compile(r"([\\`*_{}\[\]()#+\-.!|<>~&:/@=\"'])")


@dataclass(frozen=True)
class Notice:
    """One notification: its title, its lines, and the page of the panel it opens with the name of that action."""
    title: str
    lines: tuple[str, ...]
    path: str
    action: str

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    @property
    def markdown(self) -> str:
        """The text for a reader that renders Markdown, Home Assistant's own notifications: escaped, then the link."""
        lines = [*(_MARKDOWN.sub(r"\\\1", line) for line in self.lines), f"[{self.action}]({self.path})"]
        return "  \n".join(lines)


def _line(value: Any) -> str:
    """A text from the network as one printable line."""
    text = "".join(char if char.isprintable() else " " for char in str(value or ""))
    return " ".join(text.split())[:_LONGEST_TEXT]


def _is_address(name: str) -> bool:
    try:
        IPv4Address(name)
    except AddressValueError:
        return False
    return True


def _claim(row: Mapping[str, Any], field: str) -> str:
    """The manufacturer or model the most precise source gives: the registry, another source, then SNMP."""
    rank = {"registry": 0, "snmp": 2}
    claims = [fact for fact in row.get("identity", ()) if fact["field"] == field and _line(fact["value"])]
    return _line(min(claims, key=lambda fact: rank.get(fact["source"], 1))["value"]) if claims else ""


def _named(row: Mapping[str, Any], announced: tuple[str, str] | None, facts: Mapping[str, Any]) -> dict[str, Any]:
    """The name a device is told by, and where it comes from when the device announced it itself.

    A name given in Home Assistant, by its integration or by hand, is kept. A name the inventory
    took from a router's client list gives way to the one the device announces, and the notice
    then says the name the inventory lists it under.
    """
    known = _line(row["name"])
    says = meaningful_hostname(known) and not _is_address(known)
    if announced is not None and (not says or known == _line(reported_hostname(row))):
        name = _line(announced[0])
        found = {"name": name, "named_by": announced[1]}
        return {**found, "inventory_name": known} if says and known.casefold() != name.casefold() else found
    if says:
        return {"name": known}
    reported = _line(reported_hostname(row))
    return {"name": reported or facts.get("manufacturer") or facts.get("mac") or known}


def _band_text(band: float | None) -> str:
    return f"{band:g}" if band else ""


def _routed(hass: HomeAssistant, runtime: Any, records: Collection[Any], trackers: Iterable[str], now: float) -> dict[str, str]:
    """Where a router that lists the device now places it: the link, the band, the access point and the network name.

    Only Wi-Fi is told: a router says "wired" of the clients of an access point outside its
    mesh too, and the notice then names the router alone.
    """
    entities, devices = er.async_get(hass), dr.async_get(hass)
    declared = runtime.topology.declared_radios
    names = {str(node_id): node.name for node_id, node in runtime.topology.nodes.items()}
    # An access point its router names for everybody says nothing of a newcomer either.
    doubted = {access_point for _router, access_point in runtime.named_access_points.doubted}
    found: list[dict[str, str]] = []
    for tracker in trackers:
        state, listed = hass.states.get(tracker), entities.async_get(tracker)
        if (is_listener_tracker(listed) or state is None or state.state != "home"
                or state.attributes.get("source_type") != "router" or observation_issue(state, now, DEFAULT_CONNECTIVITY_MAX_AGE)):
            continue
        router = tracker_router(hass, records, tracker)
        place = {"router": names.get(router or "", "")}
        source = tracker_connector(entities, tracker)
        band = client_band(state, now, DEFAULT_CONNECTIVITY_MAX_AGE, source)
        if tracker_medium(state, source) == "wifi":
            place["link"] = "wifi"
            place["band"] = _band_text(band)
            place["network"] = ssid(state.attributes.get(source.tracker.network)) or ""
            if known := serving_access_point(declared, router or "", source, state.attributes, listed, devices):
                place["access_point"] = names.get(known, "") if known not in doubted else ""
            elif isinstance(rule := source.tracker.access_point, ByName):
                # An access point nobody declared is told by the name the router gives it.
                place["access_point"] = _line(state.attributes.get(rule.attribute))
        found.append({field: value for field, value in place.items() if value})
    return max(found, key=len, default={})


def _heard(hass: HomeAssistant, runtime: Any, macs: Iterable[str]) -> dict[str, str]:
    """Where a Wi-Fi listener hears the device now: the access point of its BSSID, the band and the network name."""
    radios = runtime.topology.declared_radios.radios
    index = ListenerIndex.read(er.async_get(hass), direct_listeners(runtime))
    clients = heard_clients(index, hass.states, radios)
    heard = next((clients[mac] for mac in macs if mac in clients), None)
    if heard is None:
        return {}
    state = index.over(hass.states).get(heard.entity_id)
    names = {str(node_id): node.name for node_id, node in runtime.topology.nodes.items()}
    place = {"link": "wifi", "band": _band_text(heard.band_ghz), "access_point": names.get(radios[heard.bssid], ""),
             "network": ssid(state.attributes.get("ssid") if state else None) or ""}
    return {field: value for field, value in place.items() if value}


def device_facts(hass: HomeAssistant, entry: ConfigEntry, row: Mapping[str, Any], results: Mapping[str, Any], now: float) -> dict[str, Any]:
    """What is known of a new device: ``row`` is its inventory row and ``results`` what the probes obtained from it."""
    macs, ips = row.get("macs", ()), row.get("ips", ())
    facts: dict[str, Any] = {
        "key": row["key"], "at": now, "manufacturer": _claim(row, "manufacturer") or _line(row.get("vendor")),
        "model": _claim(row, "model"), "mac": macs[0].upper() if macs else "", "ip": ips[0] if len(ips) == 1 else "",
        # An address a phone or a computer made up: its prefix names no manufacturer, and it changes.
        "private": bool(macs) and all(int(mac[:2], 16) & 2 for mac in macs),
    }
    facts.update(_named(row, proposed_name(results), facts))
    runtime = getattr(entry, "runtime_data", None)
    if runtime is not None:
        place = _routed(hass, runtime, entry.data.get("nodes", ()), row.get("trackers", ()), now)
        heard = {} if LISTENER_SOURCE in entry.options.get(DISABLED_SOURCES, ()) else _heard(hass, runtime, macs)
        # A router that says nothing of a radio gives way to the one heard.
        # What the router names of a Wi-Fi client (its access point, its band) wins over what is heard.
        facts.update(heard if heard and place.get("link") != "wifi" else {**heard, **place})
        owner = next((record["name"] for record in entry.data.get("nodes", ()) if record["node_id"] == row.get("suggested_owner")), "")
        facts["interface_of"] = _line(owner)
    if row.get("known_as"):
        # An equipment already known, most often a phone that changed its made-up address.
        facts["known"] = _line(next((record["name"] for record in entry.data.get("nodes", ()) if record["node_id"] == row["known_as"]), ""))
    return {field: value for field, value in facts.items() if value or field == "at"}


def decode_facts(value: Any) -> dict[str, Any] | None:
    """The facts of one device as the store holds them, each field alone; None without a name to tell it by."""
    if not isinstance(value, dict):
        return None
    facts: dict[str, Any] = {field: text for field in _TEXTS if isinstance(text := value.get(field), str) and text}
    if value.get("private") is True:
        facts["private"] = True
    # A time a calendar cannot hold, or later than now, is none: the notice then leaves its line out.
    if is_finite(at := value.get("at")) and 0 < at <= dt_util.utcnow().timestamp() + _CLOCK_TOLERANCE_SECONDS:
        facts["at"] = float(at)
    return facts if "name" in facts else None


class Words:
    """The sentences of a notice in the language of Home Assistant, from its translation catalog."""

    def __init__(self, catalog: Mapping[str, str], language: str) -> None:
        self.catalog = catalog
        self.language = language

    def say(self, key: str, **values: Any) -> str:
        template = self.catalog.get(f"component.{DOMAIN}.exceptions.new_device_{key}.message")
        # Without its catalog a notice still leaves with its facts, never withheld for want of words.
        return template.format(**values) if template else " ".join(str(value) for value in values.values())

    def band(self, band: str) -> str:
        return band_text(band, self.language)


def _moment(at: float) -> str:
    """The local time of the discovery, with its day when a restart delayed the notice to another one."""
    moment = dt_util.as_local(dt_util.utc_from_timestamp(at))
    return moment.strftime("%H:%M" if moment.date() == dt_util.now().date() else "%H:%M (%Y-%m-%d)")


def _link(facts: Mapping[str, Any], words: Words) -> list[str]:
    parts = []
    if facts.get("link") == "wifi":
        parts.append("Wi-Fi " + words.band(facts["band"]) if facts.get("band") else "Wi-Fi")
    if facts.get("access_point"):
        parts.append(facts["access_point"])
    elif facts.get("router"):
        parts.append(words.say("router", router=facts["router"]))
    return parts


def _details(facts: Mapping[str, Any], words: Words) -> list[str]:
    """The lines of one device: one per subject, each only with what is known."""
    identity = [words.say(field, **{field: facts[field]}) for field in ("manufacturer", "model") if facts.get(field)]
    link = _link(facts, words)
    if facts.get("network"):
        link.append(words.say("network", network=facts["network"]))
    addresses = [f"{label} {facts[field]}" for label, field in (("IP", "ip"), ("MAC", "mac")) if facts.get(field)]
    lines = [" · ".join(identity), " · ".join(link), " · ".join(addresses)]
    if facts.get("named_by"):
        lines.append(words.say("announced", probe=_PROBE_NAMES.get(facts["named_by"], facts["named_by"])))
    if facts.get("inventory_name"):
        lines.append(words.say("inventory", name=facts["inventory_name"]))
    if facts.get("interface_of"):
        lines.append(words.say("interface", name=facts["interface_of"]))
    if facts.get("known"):
        lines.insert(0, words.say("known", name=facts["known"]))
    elif facts.get("private"):
        lines.append(words.say("private"))
    if "at" in facts:
        lines.append(words.say("seen", time=_moment(facts["at"])))
    return [line[:1].upper() + line[1:] for line in lines if line]


def _summary(facts: Mapping[str, Any], words: Words) -> str:
    """One device in the notice of several."""
    maker = facts.get("manufacturer") or (words.say("private_short") if facts.get("private") else "")
    parts = [maker if maker != facts["name"] else "", *_link(facts, words), facts.get("ip") or facts.get("mac", "")]
    known = ", ".join(part for part in parts if part and part != facts["name"])
    return f"• {facts['name']}{' — ' if known else ''}{known}"


def compose(devices: Sequence[Mapping[str, Any]], words: Words) -> Notice:
    """The notification of the devices one scan found: everything known of a single one, a line for each of several."""
    query = {"view": "inventory"}
    if len(devices) == 1:
        facts = devices[0]
        if facts.get("key"):
            query["equipment"] = facts["key"]
        title, lines, action = words.say("title", name=facts["name"]), _details(facts, words), words.say("open")
    else:
        lines = [_summary(facts, words) for facts in devices[:MOST_DEVICES]]
        if len(devices) > MOST_DEVICES:
            lines.append(words.say("more", count=len(devices) - MOST_DEVICES))
        query["category"] = "new_devices"
        title, action = words.say("titles", count=len(devices)), words.say("open_all")
    return Notice(title, tuple(lines), f"/{DOMAIN}?{urlencode(query)}", action or DOMAIN)
