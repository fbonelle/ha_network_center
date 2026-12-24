"""The Wi-Fi radios of an access point, router or gateway, and the networks each one broadcasts.

A radio carries the band, the Wi-Fi standard and the declared capacity; a network name
(SSID) is broadcast by one or several radios, each pair having its own BSSID. A record
stores them as `wifi_radios`. The two older fields, a list of names (`broadcast_ssids`)
and a list of BSSIDs with an optional band (`radio_bssids`), are still read: they describe
the same radios without saying which name leaves which radio, so the names whose band is
unknown hang from one radio without a band.

Everything here is a pure function of the records: no Home Assistant state is read.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import probatio as vol

BANDS = (2.4, 5, 6)
# The bands each Wi-Fi generation exists on. Wi-Fi 6E names the 6 GHz radios of a Wi-Fi 6
# equipment, whose 2.4 and 5 GHz radios are plain Wi-Fi 6.
STANDARD_BANDS: Mapping[str, tuple[float, ...]] = {
    "wifi4": (2.4, 5), "wifi5": (5,), "wifi6": (2.4, 5), "wifi6e": (6,), "wifi7": (2.4, 5, 6)}
STANDARDS = tuple(STANDARD_BANDS)
# The widest channel a band allows; 320 MHz also needs Wi-Fi 7.
BAND_WIDTHS: Mapping[float, tuple[int, ...]] = {2.4: (20, 40), 5: (20, 40, 80, 160), 6: (20, 40, 80, 160, 320)}
# The channel numbers that exist on each band: 1 to 14 on 2.4 GHz, 32 to 177 on 5 GHz and
# 1 to 233 on 6 GHz. A channel heard outside them is no channel of that band.
BAND_CHANNELS: Mapping[float, range] = {2.4: range(1, 15), 5: range(32, 178), 6: range(1, 234)}
PURPOSES = ("main", "iot", "guest")
MESH_ROLES = ("controller", "agent", "standalone")
BACKHAULS = ("wired", "wireless")
MAX_RADIOS = 8
MAX_NETWORKS = 16
MAX_RATE_MBPS = 10_000_000
_BSSID = re.compile(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}")
_RADIO_KEYS = frozenset({"band_ghz", "standard", "max_rate_mbps", "channel_width_mhz", "networks"})
_NETWORK_KEYS = frozenset({"ssid", "bssid", "purpose"})


@dataclass(frozen=True, slots=True)
class RadioNetwork:
    """One network name on one radio, with the BSSID that pair answers with when it is known."""
    ssid: str | None = None
    bssid: str | None = None
    purpose: str | None = None


@dataclass(frozen=True, slots=True)
class Radio:
    """One radio of an equipment. A radio without a band holds the names whose band is not known yet."""
    band_ghz: float | None = None
    standard: str | None = None
    max_rate_mbps: int | None = None
    channel_width_mhz: int | None = None
    networks: tuple[RadioNetwork, ...] = ()


def band_value(value: Any) -> float | int:
    """A band as it is stored and written: 2.4, 5 or 6, the whole numbers without a decimal part."""
    if type(value) not in (int, float) or value not in BANDS:
        raise vol.Invalid("Invalid radio band")
    return 2.4 if value == 2.4 else int(value)


def unicast_bssid(value: Any) -> str:
    """A BSSID in lower case with colons; group and null addresses are refused."""
    address = value.strip().lower().replace("-", ":") if isinstance(value, str) else ""
    if not _BSSID.fullmatch(address) or address == "00:00:00:00:00:00" or int(address[:2], 16) & 1:
        raise vol.Invalid("Invalid radio BSSID")
    return address


def network_name(value: Any) -> str:
    """A network name of 1 to 32 octets without control characters."""
    if (not isinstance(value, str) or not value or len(value.encode("utf-8")) > 32
            or any(ord(char) < 32 or ord(char) == 127 for char in value)):
        raise vol.Invalid("Invalid network name")
    return value


def _network(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict) or set(raw) - _NETWORK_KEYS or not ({"ssid", "bssid"} & set(raw)):
        raise vol.Invalid("Invalid radio network")
    network: dict[str, Any] = {}
    if "ssid" in raw:
        network["ssid"] = network_name(raw["ssid"])
    if "bssid" in raw:
        network["bssid"] = unicast_bssid(raw["bssid"])
    if "purpose" in raw:
        if raw["purpose"] not in PURPOSES or "ssid" not in network:
            raise vol.Invalid("Invalid network purpose")
        network["purpose"] = raw["purpose"]
    return network


def _radio(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict) or set(raw) - _RADIO_KEYS:
        raise vol.Invalid("Invalid radio")
    radio: dict[str, Any] = {}
    band = band_value(raw["band_ghz"]) if "band_ghz" in raw else None
    if band is not None:
        radio["band_ghz"] = band
    elif {"standard", "max_rate_mbps", "channel_width_mhz"} & set(raw):
        # A standard, a capacity or a channel width describe a radio whose band is known.
        raise vol.Invalid("A radio without a band only lists network names")
    if "standard" in raw:
        if raw["standard"] not in STANDARDS or band not in STANDARD_BANDS[raw["standard"]]:
            raise vol.Invalid("The Wi-Fi standard does not exist on this band")
        radio["standard"] = raw["standard"]
    if "max_rate_mbps" in raw:
        rate = raw["max_rate_mbps"]
        if type(rate) is not int or not 1 <= rate <= MAX_RATE_MBPS:
            raise vol.Invalid("Expected a positive integer in Mbit/s")
        radio["max_rate_mbps"] = rate
    if "channel_width_mhz" in raw:
        width = raw["channel_width_mhz"]
        if (type(width) is not int or band is None or width not in BAND_WIDTHS[band]
                or (width == 320 and raw.get("standard", "wifi7") != "wifi7")):
            raise vol.Invalid("The channel width does not exist on this band")
        radio["channel_width_mhz"] = width
    networks = raw.get("networks", [])
    if not isinstance(networks, list) or len(networks) > MAX_NETWORKS:
        raise vol.Invalid("Too many networks on one radio")
    radio["networks"] = [_network(item) for item in networks]
    names = [network["ssid"] for network in radio["networks"] if "ssid" in network]
    if len(names) != len(set(names)):
        raise vol.Invalid("A network name appears twice on one radio")
    return radio


def validated_radios(value: Any) -> list[dict[str, Any]]:
    """Check and normalise the radios of one equipment.

    At most eight radios, sixteen networks each; one radio at most may lack a band; a BSSID
    appears once in the equipment. Uniqueness across the topology is checked with the graph.
    """
    if not isinstance(value, list) or len(value) > MAX_RADIOS:
        raise vol.Invalid("Too many radios")
    radios = [_radio(item) for item in value]
    if sum("band_ghz" not in radio for radio in radios) > 1:
        raise vol.Invalid("Only one radio may lack a band")
    addresses = [network["bssid"] for radio in radios for network in radio["networks"] if "bssid" in network]
    if len(addresses) != len(set(addresses)):
        raise vol.Invalid("A BSSID appears twice")
    return radios


def radios_of(record: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The radios of a record, read from `wifi_radios` or from the two older fields.

    The older fields give BSSIDs with an optional band, and names without any: the BSSIDs
    are grouped by band, and the names (with the BSSIDs that have no band) hang from one
    radio without a band.
    """
    if "wifi_radios" in record:
        return [{**radio, "networks": [dict(network) for network in radio.get("networks", ())]}
                for radio in record["wifi_radios"]]
    by_band: dict[float | int | None, list[dict[str, Any]]] = {}
    for token in str(record.get("radio_bssids", "")).split():
        address, _, band = token.partition("@")
        by_band.setdefault(band_value(float(band)) if band else None, []).append(
            {"bssid": address.strip().lower().replace("-", ":")})
    names = [name for name in str(record.get("broadcast_ssids", "")).splitlines() if name]
    if names:
        by_band.setdefault(None, []).extend({"ssid": name} for name in dict.fromkeys(names))
    known = sorted((band for band in by_band if band is not None), key=float)
    return [*({"band_ghz": band, "networks": by_band[band]} for band in known),
            *([{"networks": by_band[None]}] if None in by_band else [])]


def legacy_strings(radios: Iterable[Mapping[str, Any]]) -> tuple[str, str]:
    """The BSSID list (`bssid@band`) and the name list the rest of the integration reads."""
    addresses = []
    names: list[str] = []
    for radio in radios:
        band = radio.get("band_ghz")
        for network in radio.get("networks", ()):
            if address := network.get("bssid"):
                addresses.append(f"{address}@{band:g}" if band else address)
            if name := network.get("ssid"):
                names.append(name)
    return " ".join(addresses), "\n".join(dict.fromkeys(names))


def radio_objects(radios: Iterable[Mapping[str, Any]]) -> tuple[Radio, ...]:
    """The radios as immutable values, for the topology."""
    return tuple(Radio(
        band_ghz=float(radio["band_ghz"]) if "band_ghz" in radio else None, standard=radio.get("standard"),
        max_rate_mbps=radio.get("max_rate_mbps"), channel_width_mhz=radio.get("channel_width_mhz"),
        networks=tuple(RadioNetwork(network.get("ssid"), network.get("bssid"), network.get("purpose"))
                       for network in radio.get("networks", ()))) for radio in radios)


def radio_payload(radios: Sequence[Radio]) -> list[dict[str, Any]]:
    """The radios as the panel and the YAML export read them, without the fields left empty."""
    result = []
    for radio in radios:
        item: dict[str, Any] = {}
        if radio.band_ghz is not None:
            item["band_ghz"] = band_value(radio.band_ghz)
        for field in ("standard", "max_rate_mbps", "channel_width_mhz"):
            if (value := getattr(radio, field)) is not None:
                item[field] = value
        item["networks"] = [{field: value for field in ("ssid", "bssid", "purpose")
                             if (value := getattr(network, field)) is not None} for network in radio.networks]
        result.append(item)
    return result


def names_of(radios: Sequence[Radio]) -> set[str]:
    """Every network name an equipment declares."""
    return {network.ssid for radio in radios for network in radio.networks if network.ssid}


def bands_of(radios: Sequence[Radio], ssid: str) -> set[float | None]:
    """The bands a name is declared on; None stands for a band that is not known."""
    return {radio.band_ghz for radio in radios for network in radio.networks if network.ssid == ssid}


def radio_place(radios: Sequence[Radio], bssid: str | None) -> int | None:
    """The place of the radio a BSSID belongs to among the radios of its band, counted from 1.

    None when the BSSID names no radio of a declared band, or when its radio is the only one
    of its band: a single radio is named by its band alone.
    """
    if not bssid:
        return None
    for radio in radios:
        if radio.band_ghz is not None and any(network.bssid == bssid for network in radio.networks):
            same = [item for item in radios if item.band_ghz == radio.band_ghz]
            return next(place for place, item in enumerate(same, 1) if item is radio) if len(same) > 1 else None
    return None


def link_declaration(radios: Sequence[Radio], bssid: str | None = None,
                     band: float | None = None) -> tuple[str | None, int | None]:
    """The Wi-Fi standard and the declared capacity of a client's link, each None when unknown.

    Those of the radio the client's BSSID belongs to. Without a BSSID, what the radios of
    its band declare: an equipment may carry two radios of one band (a router with a low
    and a high 5 GHz radio), and a value they all declare alike is the client's whichever
    serves it; a value they declare differently is not known.
    """
    if bssid:
        for radio in radios:
            if any(network.bssid == bssid for network in radio.networks):
                return radio.standard, radio.max_rate_mbps
    if band is None:
        return None, None
    matches = [radio for radio in radios if radio.band_ghz == band]
    standards = {radio.standard for radio in matches}
    rates = {radio.max_rate_mbps for radio in matches}
    return (standards.pop() if len(standards) == 1 else None), (rates.pop() if len(rates) == 1 else None)
