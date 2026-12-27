"""What devices announce of themselves without being asked: over mDNS (Bonjour) and over UPnP.

Both are read from what was heard: the DNS-SD cache of zeroconf, and the root description a
UPnP device names in its announcements. Nothing here sends anything.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from ipaddress import IPv4Address
from time import monotonic
from typing import Any

from zeroconf import DNSAddress, DNSPointer, DNSService, DNSText, ServiceInfo

_SERVICE = re.compile(r"(_[a-z0-9-]{1,63}\._(?:tcp|udp))\.local\.$", re.I)
_UPNP_TYPE = re.compile(r"urn:[a-z0-9.-]+:device:([a-z0-9_-]{1,80}):\d+", re.I)
# Where the services that say it write the model and the maker of a device, in their TXT record.
_MODEL_KEYS, _MAKER_KEYS = ("model", "md", "am", "ty", "usb_MDL"), ("manufacturer", "mf", "usb_MFG")
# Apple Home accessories, Home Assistant itself, and what a Mac or a file server says of the machine.
_HOMEKIT, _HOME_ASSISTANT, _MACHINE = "_hap._tcp", "_home-assistant._tcp", "_device-info._tcp"
# The computers of Apple, by the start of their models: such a machine also gives the version of its system.
_MAC_NAMES = ("Mac", "iMac", "RackMac", "Xserve", "PowerMac", "TimeCapsule", "AirPort")
# The Wi-Fi button service (WPS) an access point announces as a device of its own.
_WPS = "WFADevice"
# What is written as a model and names no device: that service, the icon a file server asks a Mac to draw, a bridge
# from Home Assistant to Apple Home.
_NO_MODEL = re.compile(r"Wi-?Fi Protected Setup\b.*|.*@ECOLOR=.*|HASS Bridge\b.*", re.I | re.S)
# A host name that is a serial number, an address or a UUID: it names the device for a program, and says nothing to a reader.
_IDENTIFIER = re.compile(r"(?=.*\d)[0-9a-f-]{12,}", re.I)


@dataclass(frozen=True, slots=True)
class Announcement:
    """What a host announces: one of its services with what it says of the device, or its name alone, without a kind."""

    host: str
    kind: str
    port: int
    texts: Mapping[str, str]


def names_a_device(field: str, value: str) -> bool:
    """Whether what was announced as the model or the type of a device says something of it."""
    return not (field == "model" and _NO_MODEL.fullmatch(value) or field == "type" and value == _WPS)


def _services_of(cache: Any, host: str, now: float) -> Iterable[DNSService]:
    """The services a host announces now: each needs its port and the pointer of its type."""
    for record in cache.async_entries_with_server(host):
        if not isinstance(record, DNSService) or record.is_expired(now) or not record.port:
            continue
        match = _SERVICE.search(record.name)
        if match and any(isinstance(pointer, DNSPointer) and pointer.alias.lower() == record.name.lower() and not pointer.is_expired(now)
                         for pointer in cache.async_entries_with_name(match[0])):
            yield record


def _addresses(cache: Any, host: str, now: float) -> set[str]:
    """The IPv4 addresses a host announces now."""
    return {str(IPv4Address(record.address)) for record in cache.async_entries_with_name(host)
            if isinstance(record, DNSAddress) and len(record.address) == 4 and not record.is_expired(now)}


def mdns_services(cache: Any, ip: IPv4Address) -> list[str]:
    """The services announced at an address, as ``_type._tcp · port``."""
    now, found = monotonic() * 1000, set[str]()
    for host in cache.names():
        if str(ip) in _addresses(cache, host, now):
            found.update(_written(record) for record in _services_of(cache, host, now))
    return sorted(found)


def _written(record: DNSService) -> str:
    match = _SERVICE.search(record.name)
    assert match is not None
    return f"{match[1].lower()} · {record.port}"


def announced_host(cache: Any, host: str) -> tuple[set[str], dict[str, Announcement]]:
    """What a host announces now: its IPv4 addresses, then its name and each of its services, by what names them."""
    now = monotonic() * 1000
    said = {host.lower(): Announcement(_label(host), "", 0, {})}
    for record in _services_of(cache, host, now):
        # Every service has a text, an empty one at least (RFC 6763, §6): without it the service was not wholly heard.
        if texts := [text for text in cache.async_entries_with_name(record.name) if isinstance(text, DNSText) and not text.is_expired(now)]:
            # One that was just replaced stays in the cache for a second: the latest is read.
            latest = max(texts, key=lambda text: text.created)
            said[record.name.lower()] = Announcement(_label(host), _kind(record.name), record.port, _texts(record.name, latest))
    return _addresses(cache, host, now), said


def _texts(name: str, record: DNSText) -> dict[str, str]:
    """What a service writes of the model and of the maker of its device."""
    said = _properties(name, record)
    if _kind(name) == _MACHINE and "osxvers" not in said and said.get("model", "").startswith(_MAC_NAMES):
        # No Mac says so: a file server chose the icon it is shown with.
        del said["model"]
    return {key: said[key] for key in (*_MODEL_KEYS, *_MAKER_KEYS) if said.get(key)}


def announced_facts(announced: Mapping[str, Announcement]) -> dict[str, Any]:
    """What a device says of itself: its name, its services, its model, empty when none names it, and its maker when it gives one.

    Several programs of one device announce it, each in its own words and some under a host name of their own. They are
    read in one order, the one of the kinds of service then of their names: the same announcements always say the same
    thing, whichever was heard last.

    The accessories a bridge offers to Apple Home have each a model of their own: several of them, or those of Home
    Assistant, say nothing of the device.
    """
    services = [item for _name, item in sorted(announced.items(), key=lambda entry: (entry[1].kind, entry[0])) if item.kind]
    texts = [(key, value) for item in services for key, value in item.texts.items() if (item.kind, key) != (_HOMEKIT, "md")]
    accessories = {item.texts["md"] for item in services if item.kind == _HOMEKIT and "md" in item.texts}
    if len(accessories) == 1 and all(item.kind != _HOME_ASSISTANT for item in services):
        texts.extend(("md", accessory) for accessory in accessories)
    facts = {
        "name": _own_name(announced.values()),
        "services": sorted({f"{item.kind} · {item.port}" for item in services}),
        "model": next((value for wanted in _MODEL_KEYS for key, value in texts if key == wanted and names_a_device("model", value)), ""),
        "manufacturer": next((value for wanted in _MAKER_KEYS for key, value in texts if key == wanted), None),
    }
    return {key: value for key, value in facts.items() if value or key == "model"}


def _own_name(announced: Iterable[Announcement]) -> str | None:
    """The host name that names the device best.

    When it has several, neither the one of an Apple Home accessory it offers, nor an identifier, nor one that offers nothing any more.
    """
    offers: dict[str, set[str]] = {}
    for item in announced:
        offers.setdefault(item.host, set()).update({item.kind} - {""})
    return min(offers, key=lambda host: (offers[host] == {_HOMEKIT}, bool(_IDENTIFIER.fullmatch(host)), not offers[host], host.lower(), host), default=None)


def _label(host: str) -> str:
    """A host name without the domain of mDNS."""
    return host.removesuffix(".").removesuffix(".local")


def _kind(name: str) -> str:
    """The type of a service, from its name."""
    match = _SERVICE.search(name)
    return match[1].lower() if match else ""


def _properties(name: str, record: DNSText) -> dict[str, str]:
    """The texts of a TXT record, by key."""
    match = _SERVICE.search(name)
    info = ServiceInfo(match[0] if match else name, name, properties=record.text)
    return {key: value.strip() for key, value in info.decoded_properties.items() if value}


def upnp_facts(description: Mapping[str, Any]) -> dict[str, str]:
    """What the root description of a UPnP device says of it: its kind, its maker, its model and its name.

    The Wi-Fi button service of an access point describes itself: its maker alone is the one of the device.
    """
    match = _UPNP_TYPE.fullmatch(str(description.get("deviceType", "")))
    kind = match[1] if match else "UPnP"
    fields = (("manufacturer", "manufacturer"), ("model", "modelName"), ("name", "friendlyName"))
    facts = {"type": kind} if kind != _WPS else {}
    for field, tag in fields if kind != _WPS else fields[:1]:
        value = description.get(tag)
        if isinstance(value, str) and value.strip():
            facts[field] = value.strip()[:160]
    return facts
