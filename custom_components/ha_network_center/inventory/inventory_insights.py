"""Private daily inventory observations and evidence-based comparisons."""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from datetime import date, datetime, timedelta
from hashlib import sha256
from ipaddress import IPv4Address, IPv4Network
from json import dumps
from typing import Any

from ..model.attachment import named_or_heard
from ..model.declared_radios import bssid
from ..model.finite import is_finite
from ..model.radios import legacy_strings, radios_of

RETENTION = 31


def attachment(node: Mapping[str, Any], nodes: Mapping[Any, Any]) -> tuple[Any, Any]:
    """Distinguish a routed network from the last observed or configured radio hop."""
    parent = nodes.get(node.get("parent_id"), {})
    ap = named_or_heard(node) or node.get("radio_ap")
    if not ap and node.get("link") == "wifi" and parent.get("node_type") == "access_point":
        ap = parent["node_id"]
    router = node.get("network_router_id")
    visited = set()
    while parent and not router and parent["node_id"] not in visited:
        visited.add(parent["node_id"])
        if parent.get("node_type") in {"router", "gateway"}:
            router = parent["node_id"]
        parent = nodes.get(parent.get("parent_id"), {})
    return router, ap


def confirmed_reports(row: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [row, *(r for r in row.get("reports", []) if (r.get("report_review") or {}).get("status") == "confirmed")]


def observation_times(reports: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    times: dict[str, Any] = {}
    for report in reports:
        for source, stamp in report.get("observations", {}).items():
            times[source] = max(times.get(source, 0), stamp)
    return times


def subnet_rules(records: Iterable[Mapping[str, Any]]) -> list[tuple[IPv4Network, str]]:
    return [(IPv4Network(prefix), r["node_id"]) for r in records if r.get("node_type") in {"router", "gateway"}
            for prefix in r.get("lan_subnets", "").split()]


def reported_network(ranges: Iterable[tuple[Any, str]], ips: Collection[str]) -> str | None:
    if len(ips) != 1:
        return None
    try:
        address = IPv4Address(next(iter(ips)))
    except ValueError:
        return None
    matches = {key for subnet, key in ranges if address in subnet}
    return next(iter(matches)) if len(matches) == 1 else None


def capture(rows: Iterable[Mapping[str, Any]], snapshot: Mapping[str, Any], records: Iterable[Mapping[str, Any]], at: str, neighbors: Iterable[Any] | None = (), resolved: Iterable[Any] = (), offline_since: Mapping[Any, float] | None=None) -> dict[str, Any]:
    """Capture only stable identity, scope and evidence needed by reports."""
    nodes = {n["node_id"]: n for n in snapshot.get("nodes", [])}
    networks = {r["node_id"]: {"name": r["name"], "subnets": r.get("lan_subnets", ""), "sources": {}}
                for r in records if r.get("node_type") in {"router", "gateway"}}
    ranges = subnet_rules(records)
    max_age = {r["node_id"]: r.get("network_max_age", 300) for r in records}
    declared = [legacy_strings(radios_of(r)) for r in records]
    ssids = {s for _, names in declared for s in names.splitlines()}
    radios = {bssid(v.partition("@")[0]) for addresses, _ in declared for v in addresses.split()}
    gateway_ips = {r["ip"]: r["node_id"] for r in records if r.get("ip") and r["node_id"] in networks}
    gateway_macs = defaultdict(set)
    for mac, ip in neighbors or ():
        if ip in gateway_ips:
            gateway_macs[gateway_ips[ip]].add(mac)
    observed_at = datetime.fromisoformat(at).timestamp()
    devices = {}
    findings = {}
    claims = defaultdict(list)

    def finding(kind: str, key: str, value: Any, sources: list[str]) -> None:
        token = sha256(dumps([kind, key, value], ensure_ascii=True).encode()).hexdigest()
        findings[token] = {"kind": kind, "key": key, "value": value, "sources": sorted(sources)}

    for row in rows:
        if row["policy"] == "ignore":
            continue
        key = row["key"]
        node = nodes.get(row["node"], {})
        router, ap = attachment(node, nodes)
        trusted = confirmed_reports(row)
        sources = sorted({s for r in trusted for s in [*r["sources"], *r.get("providers", [])]})
        ips = sorted({ip for r in trusted for ip in r.get("ips", [])})
        observations = observation_times(trusted)
        current_sources = sorted(source for source, stamp in observations.items() if 0 <= observed_at - stamp < max_age.get(key, 300))
        router = router or reported_network(ranges, ips)
        if router in networks:
            scope = networks[router]["sources"]
            for source in set(sources).intersection({"dhcp", "arp"}):
                scope.setdefault(source, None)  # cache read, provider sample time unknown
            for source, stamp in observations.items():
                scope[source] = max(scope.get(source) or 0, stamp)
        for ip in ips:
            if row.get("macs") and not row.get("conflict"):
                claims[router, ip].append(key)
        if node.get("observed_ssid") in ssids and (radio := node.get("observed_bssid")) and radio not in radios:
            finding("unknown_radio", key, radio, [v["entity"] for v in node.get("wifi_evidence", {}).values()])
        devices[key] = {"name": row["name"], "sources": sources, "ips": ips,
                        "router": router, "ap": ap, "status": node.get("own_status"),
                        "incident": sorted(i["incident_id"] for i in snapshot.get("incidents", []) if i["cause"] == key),
                        "absent": ((node.get("absence") or {}).get("notified") is not None
                                   or observed_at - (offline_since or {}).get(key, observed_at) >= 86400),
                        "observations": observations, "current_sources": current_sources, "band": node.get("wifi_band_ghz"), "link": node.get("link"),
                        "identity": [f for r in trusted for f in r.get("identity", [])],
                        "gateway_mac": next(iter(gateway_macs[key])) if len(gateway_macs[key]) == 1 else None,
                        "ip_conflict": row.get("ip_conflict", False)}
    for (_, ip), owners in claims.items():
        if len(owners) > 1:
            for key in owners:
                finding("shared_ip", key, ip, devices[key]["sources"])
    for incident in resolved:
        key = str(incident.cause)
        if key in devices:
            devices[key]["incident"].append(str(incident.incident_id))
    return {"at": at, "devices": devices, "coverage": networks, "findings": findings}


def attachment_finding(sample: Mapping[str, Any], change: Any) -> Any:
    key = change["key"]
    field = change["kind"]
    value = sample["devices"][key][field]
    token = sha256(dumps([field, key, value]).encode()).hexdigest()
    sample["findings"][token] = {"kind": field, "key": key, "current_value": value,
                                 "value": change["before"] + " → " + change["after"], "sources": change["sources"]}


def compare(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[dict[str, Any]]:
    changes = []
    left, right = before["devices"], after["devices"]

    def add(kind: str, key: str, old: Any = "", new: Any = "", **facts: Any) -> None:
        item = right.get(key) or left[key]
        changes.append({"kind": kind, "key": key, "name": item["name"], "before": old, "after": new,
                        "sources": item["sources"], **facts})

    for key in sorted(left.keys() | right.keys()):
        if key not in left:
            add("new_device", key)
            continue
        if key not in right:
            add("visibility", key, gone=["inventory"])
            continue
        old, new = left[key], right[key]
        if len(old["ips"]) == len(new["ips"]) == 1 and old["ips"] != new["ips"] and not (old["ip_conflict"] or new["ip_conflict"]):
            add("ip", key, old["ips"][0], new["ips"][0])
        if old.get("gateway_mac") and new.get("gateway_mac") and old["gateway_mac"] != new["gateway_mac"]:
            add("gateway_mac", key, old["gateway_mac"], new["gateway_mac"])
        for field in ("ap", "router"):
            a, b = old[field], new[field]
            if a and b and a != b:
                add(field, key, left.get(a, {}).get("name", a), right.get(b, {}).get("name", b))
        if new["absent"] and not old["absent"]:
            add("absence", key)
        if set(new["incident"]) - set(old["incident"]):
            add("incident", key)
        lost = (set(old["sources"]) - set(new["sources"]) | set(old["observations"]) - set(new["observations"])
                | set(old["current_sources"]) - set(new["current_sources"])) - {"topology"}
        # Every source may still see a device whose place or state is no longer known: the change then says which.
        gone = [field for field in ("ap", "router") if old[field] and not new[field]]
        if old["status"] in {"online", "offline"} and new["status"] in {None, "unknown"}:
            gone.append("status")
        if lost:
            add("visibility", key, ", ".join(sorted(lost)))
        elif gone:
            add("visibility", key, gone=gone)
    for token, issue in after["findings"].items():
        if issue["kind"] not in {"router", "gateway_mac"} and token not in before["findings"]:
            add(issue["kind"], issue["key"], new=issue["value"])
    return changes


def retain(days: Mapping[str, Any], today: str, sample: Mapping[str, Any]) -> dict[str, Any]:
    cutoff = (date.fromisoformat(today) - timedelta(days=RETENTION - 1)).isoformat()
    return {**{d: s for d, s in days.items() if cutoff <= d < today}, today: sample}


def restore_days(raw: Any) -> dict[str, Any]:
    """Discard malformed or incompatible checkpoints independently."""
    days = {}
    for day, sample in raw.items() if isinstance(raw, dict) else ():
        try:
            date.fromisoformat(day)
            if not isinstance(sample["at"], str) or not all(isinstance(sample[k], dict) for k in ("devices", "coverage", "findings")):
                continue
            datetime.fromisoformat(sample["at"])
            coverage, unread = {}, 0
            for key, scope in sample["coverage"].items():
                if not isinstance(scope["sources"], dict) or not isinstance(scope["name"], str):
                    raise ValueError
                # When each source last saw the network: no time for a cache, else a number a comparison can use.
                sources = {source: at for source, at in scope["sources"].items() if at is None or is_finite(at)}
                unread += len(scope["sources"]) - len(sources)
                coverage[key] = {**scope, "sources": sources}
            if unread:
                logging.getLogger(__name__).warning("Discarded unreadable discovery source times: count=%d", unread)
                sample = {**sample, "coverage": coverage}
            findings = {}
            for token, issue in sample["findings"].items():
                if (isinstance(issue, dict) and isinstance(issue.get("key"), str)
                        and issue["key"] in sample["devices"] and isinstance(issue.get("kind"), str)
                        and isinstance(issue.get("value"), str) and isinstance(issue.get("sources"), list)
                        and (issue["kind"] not in {"router", "gateway_mac"} or isinstance(issue.get("current_value"), str))):
                    findings[token] = issue
            if len(findings) != len(sample["findings"]):
                logging.getLogger(__name__).warning("Discarded incomplete discovery findings: count=%d",
                                                    len(sample["findings"]) - len(findings))
                sample = {**sample, "findings": findings}
            compare(sample, sample)
            for device in sample["devices"].values():
                if not all(isinstance(device[k], list) for k in ("sources", "incident", "ips", "identity")) or not isinstance(device["name"], str):
                    raise ValueError
            infra = sample.get("infrastructure")
            if infra is not None:
                clean: dict[str, Any] = {}
                for field in ("host", "observed", "radios"):
                    section = infra.get(field) if isinstance(infra, dict) else None
                    if not isinstance(section, dict):
                        continue
                    if field == "radios":
                        clean[field] = {k: v for k, v in section.items() if isinstance(v, list)
                                        and all(isinstance(item, str) for item in v)}
                    else:
                        clean[field] = {k: v for k, v in section.items() if isinstance(v, str)}
                if clean != infra:
                    logging.getLogger(__name__).warning("Rebuilt malformed discovery infrastructure checkpoint")
                sample = {**sample, "infrastructure": clean}
            days[day] = sample
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return {k: days[k] for k in sorted(days)[-RETENTION:]}


def identify(facts: Iterable[Any]) -> list[dict[str, Any]]:
    """Group direct reports by normalized value; expose competing candidates together."""
    candidates: dict[Any, dict[str, Any]] = {}
    for fact in facts:
        field, value, source = fact["field"], fact["value"].strip(), fact["source"]
        if field not in {"type", "manufacturer", "model"} or not value or source == "topology":
            continue
        key = (field, value.casefold())
        entry = candidates.setdefault(key, {"field": field, "value": value, "sources": set()})
        entry["sources"].add(source)
    return [{**candidates[k], "sources": sorted(candidates[k]["sources"])} for k in sorted(candidates)]


def unique_address(row: Mapping[str, Any], reports: Iterable[Mapping[str, Any]], node: Mapping[str, Any],
                   nodes: Mapping[str, Mapping[str, Any]], rows: Iterable[Mapping[str, Any]]) -> str | None:
    """Return the one IPv4 address of an inventory record, or None when it has several or shares one.

    A shared address cannot select an SSDP or mDNS identity: it could describe another device.
    """
    ips = {ip for report in reports for ip in report["ips"]}
    if node.get("ip"):
        ips.add(node["ip"])
    ip = next(iter(ips)) if len(ips) == 1 and not row["ip_conflict"] else None
    if ip and (any(other.get("ip") == ip for key, other in nodes.items() if key != row["node"])
               or any(ip in report["ips"] for owner in rows if owner["key"] != row["key"]
                      for report in [owner, *owner["reports"]])):
        return None
    return ip


def identity_facts(reports: Iterable[Mapping[str, Any]], info: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Gather the identity claims of the reports, each once, with the advertised services and MAC vendor."""
    facts: list[dict[str, Any]] = []
    for report in reports:
        facts.extend(fact for fact in report["identity"] if fact not in facts)
    for source, values in info.items():
        fields = values if source == "ssdp" else [("vendor" if source == "oui" else "service", value) for value in values]
        facts.extend({"field": field, "value": value, "source": source} for field, value in fields)
    return facts


def updated_profiles(profiles: Mapping[str, Mapping[str, str]], key: str,
                     submitted: Mapping[str, str]) -> tuple[dict[str, Any], dict[str, str]]:
    """Save or clear the descriptive identification of one inventory record.

    Blank fields are dropped; a profile left empty removes the record's entry, so clearing
    every field returns the record to its reported identity.
    """
    profile = {field: value.strip() for field, value in submitted.items() if value.strip()}
    result: dict[str, Any] = dict(profiles)
    if profile:
        result[key] = profile
    else:
        result.pop(key, None)
    return result, profile

