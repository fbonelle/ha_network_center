"""Portable tree vocabulary and stable references used by the YAML reader and writer."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Collection, Iterator, Mapping
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

import probatio as vol
from homeassistant.util import slugify

from .equipment_edits import tracking
from .ports import port_errors
from .radios import radios_of, validated_radios

KEY = re.compile(r"^[a-z0-9][a-z0-9-]{0,119}$")
PATHS = {
    "node_id": "id", "name": "name", "node_type": "role", "icon": "icon", "family": "family",
    "is_root": "root", "parent_id": "uplink.parent", "link": "uplink.type",
    "link_confirmed": "uplink.confirmed", "link_unknown": "uplink.type_unknown", "speed_mbps": "uplink.speed_mbps", "parent_port": "uplink.port",
    "port_count": "ports.count", "port_speed_mbps": "ports.speed_mbps", "fast_port_count": "ports.fast.count",
    "fast_port_speed_mbps": "ports.fast.speed_mbps", "uplink_port": "ports.uplink",
    "ip": "network.ip", "hostname": "network.hostname", "assigned_router_id": "network.router",
    "ip_assignment": "network.assignment", "dhcp_range": "network.dhcp_range", "static_ranges": "network.static_ranges",
    "lan_subnets": "network.subnets", "wifi_subnets": "wifi.subnets",
    "usual_ssid": "wifi.usual_ssid", "broadcast_ssids": "wifi.broadcast_ssids",
    "radio_bssids": "wifi.radios", "reported_ap_name": "wifi.reported_ap_name",
    "wifi_networks": "wifi.networks", "mesh_role": "wifi.mesh_role", "backhaul": "wifi.backhaul",
    "access_point_unknown": "wifi.access_point_unknown",
    "inventory_tracker": "sources.inventory_tracker",
    "inventory_hidden": "home_assistant.inventory_hidden", "inventory_entities": "home_assistant.inventory_entities",
    "mac_addresses": "network.mac_addresses", "unmanaged": "network.unmanaged",
    "device_id": "home_assistant.device_id", "area_id": "home_assistant.area_id",
    "label_ids": "home_assistant.label_ids", "router_tracker": "sources.router_tracker.entity_id",
    "tracker_router_id": "sources.router_tracker.router", "ssid_entity": "sources.ssid",
    "bssid_entity": "sources.bssid", "network_max_age": "sources.network_max_age",
    "state_entity": "sources.connectivity.entity_id", "state_source": "sources.connectivity.provider",
    "connectivity_max_age": "sources.connectivity.max_age", "kuma_mode": "sources.connectivity.kuma_mode",
    "service_entities": "sources.services", "power_sensor": "sources.power",
    "power_switch": "sources.power_switch", "traffic_sensor": "sources.traffic",
    **{name: "supervision." + name for name in ("strict", "sleepy", "expected_checkin_interval",
                                               "checkin_tolerance", "importance", "grace_period",
                                               "absence_alert_minutes", "absence_notify_recovery", "absence_notify_target")},
}
FIELDS = {path: field for field, path in PATHS.items()}
# A value equal to what an absent field means is not written: a record saved by a form
# carries these explicitly, and the export stays the same as before the save.
EXPORT_DEFAULTS: dict[str, Any] = {
    "is_root": False, "link_confirmed": False, "unmanaged": False, "access_point_unknown": False, "link_unknown": False,
    "strict": False, "sleepy": False, "absence_notify_recovery": False, "checkin_tolerance": 0,
    "importance": "normal", "node_type": "device", "link": "unknown", "ip_assignment": "dynamic",
}
_UNSET = object()
# How an equipment is tracked, written as one word. It replaces `importance: ignored`
# (observed only) and `inventory_hidden` (ignored) in exports; both are still read.
TRACKING_PATH = "supervision.tracking"
FIELDS[TRACKING_PATH] = "tracking"
REFERENCES = {"assigned_router_id", "tracker_router_id", "parent_id"}
# The radios are written once, as `wifi.radios` with the networks of each radio. A document
# may still give them the older way: `wifi.radios` as a list of BSSIDs and `wifi.broadcast_ssids`.
RADIO_FIELDS = frozenset({"radio_bssids", "broadcast_ssids", "wifi_radios"})


def described_radios(value: Any) -> bool:
    """Whether `wifi.radios` lists radios with their networks, not the older list of BSSIDs."""
    return isinstance(value, list) and any(not isinstance(radio, dict) or "bssid" not in radio for radio in value)


def _described(record: Mapping[str, Any]) -> list[dict[str, Any]] | None:
    """The radios of a record as `wifi.radios` describes them, or None when only the older form can hold them.

    The older lists accepted more than a described radio takes (more BSSIDs on one band, or more
    names and BSSIDs without a band, than its count of networks): such a declaration is written
    as it was stored, which a document still reads, instead of a description the import would refuse.
    """
    radios = radios_of(record)
    if "wifi_radios" not in record:
        try:
            validated_radios(radios)
        except vol.Invalid:
            return None
    return radios


def keyed(records: Collection[Mapping[str, Any]]) -> list[Any]:
    """Allocate missing keys without changing any existing key or UUID."""
    used = [r["yaml_key"] for r in records if "yaml_key" in r]
    if len(used) != len(set(used)):
        raise ValueError("Duplicate tree key")
    taken = set(used)
    result = []
    for r in records:
        if "yaml_key" in r:
            result.append(r)
            continue
        base = slugify(r["name"], separator="-").strip("-")[:105] or "node"
        key = base
        i = 1
        while key in taken:
            i += 1
            key = f"{base}-{i}"
        taken.add(key)
        result.append({**r, "yaml_key": key})
    return result


def flatten(mapping: Mapping[str, Any], prefix: str = "", where: str = "") -> Iterator[tuple[str, Any]]:
    """The fields of one record, by their name in the configuration.

    ``where`` is the place of the record in the document (``nodes.nas.``): a refusal names it,
    so the panel can say which record and which field.
    """
    if not isinstance(mapping, dict):
        raise ValueError(f"{(where + prefix).rstrip('.') or 'node'}: expected a mapping")
    for key, value in mapping.items():
        path = prefix + key
        if path in FIELDS:
            yield FIELDS[path], value
        elif any(p.startswith(path + ".") for p in FIELDS):
            yield from flatten(value, path + ".", where)
        else:
            raise ValueError(f"Unknown field {where}{path}")


def decode_value(field: str, value: Any, refs: Mapping[str, str]) -> Any:
    if field in REFERENCES:
        if value is None and field == "parent_id":
            return None
        if not isinstance(value, str) or value not in refs:
            raise ValueError("Unknown node key")
        return refs[value]
    if field == "link":
        if value not in ("ethernet", "wifi", "mesh", "unknown"):
            raise ValueError("Invalid link type")
        return "wired" if value == "ethernet" else value
    if field in ("broadcast_ssids", "lan_subnets", "wifi_subnets", "radio_bssids"):
        if not isinstance(value, list):
            raise ValueError("Expected a list")
        if field == "radio_bssids":
            items = []
            for radio in value:
                if (not isinstance(radio, dict) or set(radio) - {"bssid", "band_ghz"}
                        or not isinstance(radio.get("bssid"), str)
                        or not re.fullmatch(r"(?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}", radio["bssid"])):
                    raise ValueError("Invalid radio BSSID")
                band = radio.get("band_ghz")
                if "band_ghz" in radio and (type(band) not in (int, float) or band not in (2.4, 5, 6)):
                    raise ValueError("Invalid radio band")
                items.append(radio["bssid"] + (f"@{band:g}" if band else ""))
            return " ".join(items)
        if any(not isinstance(v, str) or not v or len(v.splitlines()) != 1
               or (field != "broadcast_ssids" and any(c.isspace() for c in v)) for v in value):
            raise ValueError("Invalid list item")
        return ("\n" if field == "broadcast_ssids" else " ").join(value)
    return value


def unpack(raw: Any, existing: Any, validate: Callable[[dict[str, Any]], dict[str, Any]]) -> Any:
    if set(raw) - {"nodes", "observer", "schema_version"} or type(raw.get("schema_version")) is not int or raw["schema_version"] != 1:
        raise ValueError("Unsupported tree document")
    nodes = raw["nodes"]
    refs = {r["yaml_key"]: r["node_id"] for r in keyed(existing)}
    reverse = {uid: key for key, uid in refs.items()}
    for key, node in nodes.items():
        if not KEY.fullmatch(key) or not isinstance(node, dict):
            raise ValueError("Invalid tree key or node")
        try:
            uid = str(UUID(node["id"])) if "id" in node else refs.get(key) or str(uuid5(NAMESPACE_URL, "ha_network_center/tree/" + key))
        except (AttributeError, TypeError, ValueError) as err:
            raise ValueError(f"nodes.{key}.id: invalid UUID") from err
        if refs.get(key, uid) != uid or reverse.get(uid, key) != key:
            raise ValueError(f"nodes.{key}.id: key and UUID conflict")
        refs[key] = uid
        reverse[uid] = key
    records = []
    for key, node in nodes.items():
        record = {"yaml_key": key, "node_id": refs[key]}
        for field, value in flatten(node, where=f"nodes.{key}."):
            if field == "tracking":
                if value not in ("supervise", "observe", "ignore"):
                    raise ValueError(f"nodes.{key}.{TRACKING_PATH}: invalid value")
                if value == "ignore":
                    record["inventory_hidden"] = True
                elif value == "observe":
                    record["importance"] = "ignored"
            elif field == "radio_bssids" and described_radios(value):
                try:
                    record["wifi_radios"] = validated_radios(value)
                except vol.Invalid as err:
                    raise ValueError(f"nodes.{key}.wifi.radios: invalid value") from err
            elif field != "node_id":
                try:
                    record[field] = decode_value(field, value, refs)
                except ValueError as err:
                    raise ValueError(f"nodes.{key}.{PATHS[field]}: {err}") from err
        if "wifi_radios" in record and "broadcast_ssids" in record:
            raise ValueError(f"nodes.{key}.wifi.broadcast_ssids: invalid value")
        if "speed_mbps" in record and record.get("link") != "wired":
            raise ValueError(f"nodes.{key}.uplink.speed_mbps requires ethernet")
        try:
            records.append(validate(record))
        except vol.Invalid as err:
            path = getattr(err, "path", [])
            raise ValueError(f"nodes.{key}.{PATHS.get(path[0], 'name') if path else 'name'}: invalid value") from err
    _check_ports(records, reverse)
    observer = raw.get("observer")
    if observer is not None and (not isinstance(observer, str) or observer not in refs):
        raise ValueError("Unknown observer")
    return {"schema_version": 1, "nodes": records, "observer_node_id": refs.get(observer)}


def _check_ports(records: Collection[Mapping[str, Any]], keys: Mapping[str, str]) -> None:
    """A written tree is checked as a whole: ports belong to a switch, and a port number exists on the parent switch and is used once."""
    for node_id, field in port_errors(records):
        raise ValueError(f"nodes.{keys[node_id]}.{PATHS[field]}: invalid value")


def meaning(record: Mapping[str, Any]) -> dict[str, Any]:
    """What a record says: its fields without the values that mean the same as an absent one, and its radios in one form.

    Two records with the same meaning are the same declaration, however each was written: a
    value a form stored although it is the default is no difference with a tree that leaves it out.
    """
    said = {field: value for field, value in record.items()
            if value is not None and value is not False and value not in ("", [], {}) and value != EXPORT_DEFAULTS.get(field, _UNSET)}
    if RADIO_FIELDS & said.keys() and (radios := _described(record)) is not None:
        said = {field: value for field, value in said.items() if field not in RADIO_FIELDS} | ({"wifi_radios": radios} if radios else {})
    return said


def encode_value(field: str, value: Any, keys: Mapping[str, str]) -> Any:
    if field in REFERENCES:
        return keys[value] if value else None
    if field == "link" and value == "wired":
        return "ethernet"
    if field == "radio_bssids":
        result = []
        for token in value.split():
            address, _, band = token.partition("@")
            result.append({"bssid": address, **({"band_ghz": float(band) if "." in band else int(band)} if band else {})})
        return result
    if field == "broadcast_ssids":
        return value.splitlines()
    if field in ("wifi_subnets", "lan_subnets"):
        return value.split()
    return value


def pack(document: Mapping[str, Any]) -> dict[str, Any]:
    records = keyed(document["nodes"])
    keys = {r["node_id"]: r["yaml_key"] for r in records}
    children = defaultdict(list)
    for r in records:
        children[r.get("parent_id")].append(r)
    def ordered(siblings: Any) -> list[Any]:
        return sorted(siblings, key=lambda r: (not (children.get(r["node_id"]) or r.get("is_root") or r.get("node_type") in {"router","gateway","switch","access_point"}), r["name"].casefold(), r["yaml_key"]))
    pending = list(reversed(ordered(children[None])))
    nodes = {}
    while pending:
        record = pending.pop()
        node: dict[str, Any] = {}
        nodes[record["yaml_key"]] = node
        choice = tracking(record)
        radios = _described(record)
        for field, path in PATHS.items():
            if field not in record or (field in RADIO_FIELDS and radios is not None) or (field == "inventory_hidden" and choice == "ignore") or (
                    field == "importance" and choice == "observe") or record[field] == EXPORT_DEFAULTS.get(field, _UNSET):
                continue
            target = node
            *groups, leaf = path.split(".")
            for group in groups:
                target = target.setdefault(group, {})
            target[leaf] = encode_value(field, record[field], keys)
        if radios:
            node.setdefault("wifi", {})["radios"] = radios
        if choice != "supervise":
            node.setdefault("supervision", {})["tracking"] = choice
        pending.extend(reversed(ordered(children[record["node_id"]])))
    if len(nodes) != len(records):
        raise ValueError("Cannot export a disconnected parent reference or cycle")
    return {"schema_version": 1, **({"observer": keys[document["observer_node_id"]]} if document.get("observer_node_id") else {}), "nodes": nodes}
