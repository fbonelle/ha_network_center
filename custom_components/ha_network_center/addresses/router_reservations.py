"""The addresses each router keeps, read from the sensor its integration gives them in.

Which sensor and which words is what the connector of an integration says (``ReservationList``).
The router is the configured one the sensor belongs to: its Home Assistant device, else the only
router behind that integration entry. Nothing is asked of the router: the integration did.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.helpers import entity_registry as er

from ..connectors import CONNECTORS
from ..inventory.discovery import routers_by_entry
from ..model.address_plan import private_ipv4
from ..model.declared_radios import bssid as parse_mac
from ..model.finite import is_finite
from ..model.reservations import MAX_RESERVATIONS, Reservations

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from ..sources.provider_settings import SourceStates


def read_reservations(hass: HomeAssistant, states: SourceStates, records: Collection[Mapping[str, Any]],
                      before: Mapping[str, Reservations]) -> dict[str, Reservations]:
    """The reservations of each configured router whose integration gives them.

    While the integration does not answer, the list it gave last stands (``before``): a router
    does not forget its reservations when it is not read. The list goes with its sensor, with its
    router, and with a source that is turned off.
    """
    entities, routers = er.async_get(hass), None
    found: dict[str, Reservations] = {}
    for source in CONNECTORS.values():
        if (rule := source.reservations) is None or source.domain in states.disabled:
            continue
        for entry in hass.config_entries.async_entries(source.domain):
            for entity in er.async_entries_for_config_entry(entities, entry.entry_id):
                if entity.domain != "sensor" or entity.translation_key != rule.sensor or entity.disabled_by:
                    continue
                routers = routers_by_entry(hass, records) if routers is None else routers
                own = [record["node_id"] for record in records
                       if entity.device_id and record.get("device_id") == entity.device_id and record.get("node_type") in ("router", "gateway")]
                behind = own or sorted(routers.get(entry.entry_id, ()))
                if len(behind) != 1:
                    # Nothing says whose reservations they are.
                    continue
                state = states.get(entity.entity_id)
                kept = rule.read(state.attributes) if state is not None and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN) else None
                if kept is not None and state is not None:
                    found[behind[0]] = Reservations(source.domain, state.last_reported.timestamp(), kept)
                elif (last := before.get(behind[0])) is not None and last.source == source.domain:
                    found[behind[0]] = replace(last, current=False)
    return found


def decode_reservations(raw: Any) -> Reservations | None:
    """One stored list, read back item by item; None when it cannot be one. It is not the current one until it is read again."""
    if not isinstance(raw, Mapping) or not isinstance(raw.get("source"), str) or not is_finite(raw.get("at")) or not isinstance(raw.get("kept"), Mapping):
        return None
    kept = {mac: (item[0], item[1]) for mac, item in raw["kept"].items()
            if isinstance(mac, str) and parse_mac(mac) == mac and isinstance(item, list) and len(item) == 2
            and all(isinstance(part, str) for part in item) and private_ipv4(item[0]) == item[0]}
    return Reservations(raw["source"], float(raw["at"]), dict(list(kept.items())[:MAX_RESERVATIONS]), current=False)
