"""Plan a user-directed merge between two configured topology records."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..agents.settings import AGENTS, with_followed
from ..const import IDENTITY_PROFILES, MERGED_NODES, REPORT_REVIEWS
from ..model.document import NODE, configuration, fingerprint, prepare_import
from ..model.radios import radios_of
from ..model.tree_yaml import REFERENCES

_RADIO_FIELDS = ("wifi_radios", "radio_bssids", "broadcast_ssids")
# Lists that are one declaration rather than a set of items: the address ranges, the Wi-Fi networks.
# Two equal declarations merge as one, two different ones are a choice; their items are never joined.
_DECLARATIONS = ("dhcp_range", "static_ranges", "wifi_networks")


def _joinable(*values: Any) -> bool:
    """Whether lists can be joined item by item: every item is hashable, as names and addresses are."""
    try:
        for value in values:
            for item in value:
                hash(item)
    except TypeError:
        return False
    return True


def _merged_fields(primary: Mapping[str, Any], secondary: Mapping[str, Any],
                   choices: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, list[Any]]]:
    """Combine two records: lists of names and addresses join, missing fields carry over, differing values need a choice."""
    result = dict(primary)
    conflicts: dict[str, list[Any]] = {}
    # The radios are one declaration whatever form holds them: the survivor keeps its own,
    # takes the other record's when it has none, and two different declarations are one choice.
    kept, incoming = radios_of(primary), radios_of(secondary)
    if incoming and kept != incoming:
        if kept:
            conflicts["wifi_radios"] = [kept, incoming]
        if not kept or choices.get("wifi_radios") == "secondary":
            for key in _RADIO_FIELDS:
                result.pop(key, None)
            result["wifi_radios"] = incoming
    for key, value in secondary.items():
        if key in ("node_id", "yaml_key", "name", *_RADIO_FIELDS):
            continue
        if key not in primary:
            result[key] = value
        elif (key not in _DECLARATIONS and isinstance(value, list) and isinstance(primary[key], list)
              and _joinable(primary[key], value)):
            result[key] = list(dict.fromkeys([*primary[key], *value]))
        elif primary[key] != value:
            conflicts[key] = [primary[key], value]
            if choices.get(key) == "secondary":
                result[key] = value
    return result, conflicts


def _merged_rules(current: Mapping[str, Any], keep: str, remove: str, choices: Mapping[str, Any],
                  conflicts: dict[str, list[Any]]) -> tuple[dict[str, Any], list[str]]:
    """Move the removed record's equipment and network alert rules to the survivor.

    A rule that differs from the survivor's own is a conflict to decide; the survivor's rule
    stays unless the choice is the secondary one.
    """
    rules = dict(current)
    transferred = []
    for scope in ("device", "network"):
        retired, survivor = f"{scope}:{remove}", f"{scope}:{keep}"
        if retired not in rules:
            continue
        incoming = rules.pop(retired)
        field = f"{scope}_alert_rule"
        transferred.append(scope)
        if survivor in rules and rules[survivor] != incoming:
            conflicts[field] = [rules[survivor], incoming]
            if choices.get(field) != "secondary":
                continue
        rules[survivor] = incoming
    return rules, transferred


def _redirected(records: Mapping[str, Mapping[str, Any]], result: Mapping[str, Any], secondary: Mapping[str, Any],
                keep: str, remove: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Every record but the removed one, with references to it pointing to the survivor.

    The survivor itself takes the removed record's parent when it had none of its own to
    lose to the merge; the other records that hung from the removed one are listed as moved.
    """
    updated = []
    moved: list[str] = []
    for key, raw in records.items():
        if key == remove:
            continue
        record = dict(result if key == keep else raw)
        for ref in REFERENCES:
            if record.get(ref) != remove:
                continue
            if key != keep:
                record[ref] = keep
                if key not in moved:
                    moved.append(key)
            elif ref == "parent_id" and secondary.get(ref) not in (keep, remove, None):
                record[ref] = secondary[ref]
            else:
                record.pop(ref)
        updated.append(record)
    return updated, moved


def merge_plan(data: Mapping[str, Any], options: Mapping[str, Any], keep: str, remove: str,
               choices: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Preserve the survivor identity and require a decision on differing scalar settings."""
    records = {record["node_id"]: record for record in data.get("nodes", ())}
    if keep == remove or keep not in records or remove not in records:
        raise ValueError("invalid_association")
    primary, secondary = records[keep], records[remove]
    result, conflicts = _merged_fields(primary, secondary, choices)
    rules, transferred = _merged_rules(options.get("alert_rules", {}), keep, remove, choices, conflicts)
    if choices.keys() - conflicts.keys():
        raise ValueError("invalid_association")
    if result.get("inventory_hidden"):
        raise ValueError("invalid_association")
    updated, moved = _redirected(records, result, secondary, keep, remove)
    observer = data.get("observer_node_id")
    doc = {"schema_version": 1, "nodes": updated, "observer_node_id": keep if observer == remove else observer}
    state = configuration(data)
    updated_options = dict(options)
    if transferred:
        updated_options["alert_rules"] = rules
    aliases = {k: keep if v == remove else v for k, v in options.get(MERGED_NODES, {}).items()}
    aliases[remove] = keep
    updated_options[MERGED_NODES] = aliases
    if AGENTS in options:
        # An agent that followed the removed record follows the survivor.
        updated_options[AGENTS] = with_followed(options, lambda node_id: keep if node_id == remove else node_id)
    profiles = dict(options.get(IDENTITY_PROFILES, {}))
    if retired := profiles.pop(remove, None):
        # The manufacturer and the model typed on the removed record fill what the survivor does not name.
        profiles[keep] = {**retired, **profiles.get(keep, {})}
        updated_options[IDENTITY_PROFILES] = profiles
    reviews = {k: {**v, "owner": keep if v["owner"] == remove else v["owner"]}
               for k, v in options.get(REPORT_REVIEWS, {}).items()}
    for record in (primary, secondary):
        device = record.get("device_id")
        if device and device != result.get("device_id"):
            reviews[device] = {"owner": keep, "status": "confirmed"}
    updated_options[REPORT_REVIEWS] = reviews
    # The confirmation holds for the two records as they were shown and for what hangs from what: what
    # another equipment keeps of itself, its IP address first, decides nothing here and is kept as it is.
    links = {key: record if key in (keep, remove) else {ref: record.get(ref) for ref in REFERENCES} for key, record in records.items()}
    token = fingerprint([links, observer], [options.get(REPORT_REVIEWS), options.get(MERGED_NODES), keep, remove, choices, options.get("alert_rules")], "merge_nodes")
    preview = {"token": token, "conflicts": conflicts, "moved": [records[k]["name"] for k in moved],
               "rule_scopes": transferred, "services": result.get("service_entities", []), "ready": conflicts.keys() == choices.keys()}
    if preview["ready"]:
        NODE(result)
        doc, _, _, _ = prepare_import(state, doc, "replace")
    return preview, doc, updated_options
