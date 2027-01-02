"""What the steps of the options flow share: the field selectors, the checks of a bound entity and the write of the tree."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any, cast
from uuid import UUID

import probatio as vol
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector
from homeassistant.helpers.translation import async_get_translations

from ..const import DOMAIN
from ..inventory.lost_sources import with_tree
from ..inventory.source_repairs import READER_LANGUAGE
from ..model.finite import is_finite
from ..model.models import Source
from ..model.topology import parse_nodes
from ..model.tree_yaml import keyed
from ..sources.measurements import MEASUREMENTS
from ..sources.presence import is_monitor_status
from ..sources.wan import MAX_LINE_ENTITIES


def select_field(options: Sequence[Any], *, translate: bool = False) -> selector.SelectSelector:
    config = selector.SelectSelectorConfig(options=options, mode=selector.SelectSelectorMode.DROPDOWN)
    if translate:
        config["translation_key"] = "node"
    return selector.SelectSelector(config)


def entity_field(domain: str, **filters: Any) -> selector.EntitySelector:
    return selector.EntitySelector(selector.EntitySelectorConfig(filter=cast(
        "selector.EntityWithDeviceFilterSelectorConfig", {"domain": domain, **filters})))


def duration_seconds(value: Any) -> int:
    """A duration as Home Assistant's own field gives it (days, hours, minutes, seconds), in whole seconds."""
    if not isinstance(value, Mapping):
        raise ValueError("A duration is typed in days, hours, minutes and seconds")
    total = sum(float(value.get(unit, 0) or 0) * size for unit, size in _DURATION_UNITS)
    if not is_finite(total):
        raise ValueError("A duration is a number")
    return round(total)


_DURATION_UNITS = (("days", 86400), ("hours", 3600), ("minutes", 60), ("seconds", 1))


def as_duration(seconds: Any) -> dict[str, int] | None:
    """A number of seconds as the duration field shows it; None for what is no whole number of seconds."""
    if isinstance(seconds, bool) or not isinstance(seconds, int) or seconds < 0:
        return None
    shown: dict[str, int] = {}
    for unit, size in _DURATION_UNITS:
        shown[unit], seconds = divmod(seconds, size)
    return shown


def with_durations(values: Mapping[str, Any], names: Sequence[str]) -> dict[str, Any]:
    """Values proposed to a form, the durations among them as their field shows them.

    What is kept and what a refused answer holds are seconds; a value that is already a duration, or
    that cannot be one, is proposed as it is.
    """
    return {key: shown if key in names and (shown := as_duration(value)) is not None else value for key, value in values.items()}


def seconds_field(minimum: int, maximum: int) -> Any:
    """A duration kept in seconds, typed in Home Assistant's own duration field.

    Nobody reads 604,800 seconds as a week: the field takes days, hours, minutes and seconds, and what
    is stored stays a number of seconds, as the records and the YAML tree write it.
    """
    return vol.All(selector.DurationSelector(selector.DurationSelectorConfig(enable_day=True)),
                   vol.Coerce(duration_seconds), vol.Range(min=minimum, max=maximum))


class FlowBase(config_entries.OptionsFlow):
    """The helpers every group of steps of the options flow uses."""

    async def _selector_words(self) -> tuple[str, Mapping[str, str]]:
        """The language a form is read in, and the words of its choices in it.

        The panel says which language its reader uses; Home Assistant's own pages do not, and the
        form is then written in the language of Home Assistant.
        """
        language = str(cast("dict[str, Any]", self.context or {}).get(READER_LANGUAGE) or self.hass.config.language)
        return language, await async_get_translations(self.hass, language, "selector", [DOMAIN])

    async def _alert_words(self) -> Callable[[str], str]:
        """The words by which a form names what decides an alert, in the language it is read in."""
        _, words = await self._selector_words()
        return lambda key: words.get(f"component.{DOMAIN}.selector.alert_rule.options.{key}", key)

    def _node_choices(self, exclude: str | None = None) -> list[dict[str, str]]:
        return [
            {"label": node["name"], "value": node["node_id"]}
            for node in self.config_entry.data.get("nodes", [])
            if node["node_id"] != exclude
        ]

    def _invalid_line_entities(self, entity_ids: Sequence[str]) -> list[str]:
        """Return line measurements that are unknown, too many, or produced by Network Center itself."""
        registry = er.async_get(self.hass)
        invalid = []
        for entity_id in entity_ids:
            entry = registry.async_get(entity_id)
            if (entry is not None and entry.platform == DOMAIN) or (entry is None and self.hass.states.get(entity_id) is None):
                invalid.append(entity_id)
        if len(entity_ids) > MAX_LINE_ENTITIES:
            invalid.extend(entity_ids[MAX_LINE_ENTITIES:])
        return invalid

    def _valid_node_connectivity(self, entity_id: str, source: str | None) -> bool:
        entry = er.async_get(self.hass).async_get(entity_id)
        if entry is not None and entry.platform == "mqtt" and source in (None, Source.MQTT):
            return entity_id.partition(".")[0] in ("sensor", "binary_sensor")
        if not entity_id.startswith("sensor."):
            return source != Source.MQTT and self._valid_source(entity_id, "connectivity")
        return is_monitor_status(entry) and source in (None, Source.KUMA)

    def _valid_source(self, entity_id: str, role: str) -> bool:
        domain = {"connectivity": "binary_sensor", "switch": "switch"}.get(role, "sensor")
        if entity_id.partition(".")[0] != domain:
            return False
        entry = er.async_get(self.hass).async_get(entity_id)
        if entry is not None and entry.platform == DOMAIN:
            return False
        state = self.hass.states.get(entity_id)
        if state is None:
            return entry is not None
        if role == "connectivity":
            return state.attributes.get("device_class") == "connectivity"
        if role == "switch":
            return True
        unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        return unit in MEASUREMENTS[role][0].VALID_UNITS or (
            state.state in ("unknown", "unavailable") and unit is None
        )

    def _apply_graph(self, records: list[dict[str, Any]], raw_observer: str | None, options: Mapping[str, Any] | None = None) -> None:
        entry = self.config_entry
        records = keyed(records)
        topology = parse_nodes(records)
        observer = UUID(raw_observer) if raw_observer else None
        if observer is not None and observer not in topology.nodes:
            raise ValueError("Unknown observer")
        runtime = getattr(entry, "runtime_data", None)
        if runtime is not None and (entry.state is not ConfigEntryState.LOADED or runtime.import_lock.locked()):
            raise ValueError("Configuration update already in progress")
        self.hass.config_entries.async_update_entry(entry, data=with_tree(entry.data, records, raw_observer),
                                                    options=entry.options if options is None else options)
        if runtime is not None:
            runtime.update_topology(topology, observer)
