"""The devices an equipment gathers, and taking one of them apart again.

An equipment holds the MAC addresses of its own interfaces, and those of the devices an
administrator associated with it. This module tells them apart from what the sources say (the
addresses one report or one device of Home Assistant names together are one device), so that one
of them can be taken apart (``known_devices.separated``).

Every answer of the inventory that joins or parts two devices can be undone: ``changes`` says what
it wrote, and ``restored`` gives it back as long as nothing else changed it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ..const import KNOWN_REFUSED, REPORT_REVIEWS
from .discovery import EXCLUDED_DEVICES



def gathered(row: Mapping[str, Any], refused: Sequence[Mapping[str, Any]] = ()) -> list[dict[str, Any]]:
    """The devices that can be taken apart from an equipment, each with its addresses.

    ``row`` is the equipment as the panel lists it, with its reports; ``refused`` the reports an
    administrator already kept apart from it. An equipment whose addresses are all of one device
    gathers nothing. Its own device is named only when what was added to it cannot be told: the
    administrator then says which one leaves.
    """
    addresses = set(row["macs"])
    own = set(row.get("own_macs", ())) & addresses
    named = [own, *(set(part["macs"]) & addresses for part in (*row["reports"], *refused)), *({mac} for mac in addresses)]
    groups: list[set[str]] = []
    for macs in filter(None, named):
        linked = [group for group in groups if group & macs]
        groups = [group for group in groups if group not in linked] + [macs.union(*linked)]
    if len(groups) < 2:
        return []
    found = []
    for group in groups:
        reports = [report for report in row["reports"] if set(report["macs"]) & group]
        apart = [report for report in refused if set(report["macs"]) & group]
        # A report an administrator confirmed; one the address alone attached says nothing of who did.
        by_hand = any(not report["report_review"].get("auto") for report in reports)
        kind = "own" if group & own else "report" if reports or apart else "address"
        main = next(iter(sorted(reports, key=lambda report: bool(report["report_review"].get("auto"))) or apart), None)
        found.append({"kind": kind, "macs": sorted(group), "keys": sorted(report["key"] for report in reports), "by_hand": by_hand,
                      "name": row.get("own_name") if kind == "own" else main["name"] if main else None})
    others = [part for part in found if part["kind"] != "own"]
    if len(others) < len(found) and all(part["by_hand"] for part in others):
        found = others
    return sorted(found, key=lambda part: (part["kind"] == "own", part["macs"]))


def _entries(options: Mapping[str, Any]) -> dict[tuple[str, str], Any]:
    """What an answer about a device may write in the options, entry by entry."""
    return {**{(REPORT_REVIEWS, key): review for key, review in options.get(REPORT_REVIEWS, {}).items()},
            **{(KNOWN_REFUSED, node): list(macs) for node, macs in options.get(KNOWN_REFUSED, {}).items()},
            **{(EXCLUDED_DEVICES, device): True for device in options.get(EXCLUDED_DEVICES, ())}}


def changes(before: tuple[Mapping[str, Any], Mapping[str, Any]], after: tuple[Mapping[str, Any], Mapping[str, Any]]) -> dict[str, Any]:
    """What an answer wrote in a record and in the options: each field with the value written, then the former one."""
    written = [(dict(old), dict(new)) for old, new in ((before[0], after[0]), (_entries(before[1]), _entries(after[1])))]
    fields, entries = ({key: (new.get(key), old.get(key)) for key in {*old, *new} if new.get(key) != old.get(key)} for old, new in written)
    return {"node": before[0]["node_id"], "fields": fields, "entries": entries}


def restored(answer: Mapping[str, Any], record: Mapping[str, Any], options: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """The record and the options before an answer, or None when something changed what it wrote."""
    now = _entries(options)
    if (any(record.get(field) != written for field, (written, _) in answer["fields"].items())
            or any(now.get(entry) != written for entry, (written, _) in answer["entries"].items())):
        return None
    given = {**record, **{field: former for field, (_, former) in answer["fields"].items()}}
    entries = {**now, **{entry: former for entry, (_, former) in answer["entries"].items()}}
    held = {entry: value for entry, value in entries.items() if value is not None}
    changed = {**options, **{name: {key: value for (option, key), value in held.items() if option == name} for name in (REPORT_REVIEWS, KNOWN_REFUSED)},
               EXCLUDED_DEVICES: [key for option, key in held if option == EXCLUDED_DEVICES]}
    # An option that says nothing is not written.
    return ({field: value for field, value in given.items() if value is not None},
            {name: value for name, value in changed.items() if value or name not in (REPORT_REVIEWS, KNOWN_REFUSED, EXCLUDED_DEVICES)})
