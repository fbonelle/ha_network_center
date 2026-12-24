"""What in Home Assistant uses the entities of an equipment about to be removed.

Removing an equipment removes its entities, and whatever reads them stops finding them:
automations, scripts, scenes, groups, and the dashboards that show them. Network Center
touches none of these; it names them before the removal, so the choice is made knowingly.

The dashboards written in YAML are not read: the caller learns how many there are.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from typing import TYPE_CHECKING, Any

from homeassistant.helpers import entity_registry as er

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)


def names_of(hass: HomeAssistant, entry: ConfigEntry, nodes: Collection[str]) -> set[str]:
    """What names the equipment elsewhere: the entities published for them, and their own identifiers.

    A card limited to a branch names the equipment by its identifier (``root``).
    """
    return {*nodes, *(entity.entity_id for entity in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
                      if any(node in entity.unique_id for node in nodes))}


# Whatever may name an entity or an equipment in a text, whole: ``sensor.nas`` is not in
# ``sensor.nas_status``. A template also writes an entity ``states.sensor.nas.state``.
_NAME = re.compile(r"(?<![\w.])(?:states\.)?([a-z0-9_]+\.[a-z0-9_]+|[0-9a-f]{8}-[0-9a-f-]{27})(?!\w)")


def mentions(text: str, names: Collection[str]) -> bool:
    """Whether a text names one of these entities or equipment."""
    return any(match[1] in names for match in _NAME.finditer(text))


def _texts(value: Any) -> Iterator[str]:
    """Every text of a configuration, its keys included."""
    if isinstance(value, Mapping):
        for key, child in value.items():
            yield str(key)
            yield from _texts(child)
    elif isinstance(value, (list, tuple, set, frozenset)):
        for child in value:
            yield from _texts(child)
    elif value is not None:
        yield str(value)


def cards_using(document: Any, names: Collection[str]) -> int:
    """How many cards of a dashboard name one of the entities: each mention counts for the nearest card around it."""
    found: set[int] = set()

    def walk(value: Any, card: int) -> None:
        if isinstance(value, Mapping):
            inside = id(value) if isinstance(value.get("type"), str) else card
            for key, child in value.items():
                if isinstance(key, str) and mentions(key, names):
                    found.add(inside)
                walk(child, inside)
        elif isinstance(value, (list, tuple)):
            for child in value:
                walk(child, card)
        elif isinstance(value, str) and mentions(value, names):
            found.add(card)

    walk(document, id(document))
    return len(found)


def _configured(hass: HomeAssistant, domain: str, names: Collection[str]) -> list[str]:
    """The automations or scripts whose configuration names one of the entities, templates included."""
    component = hass.data.get(domain)
    found = []
    for entity in getattr(component, "entities", ()):
        config = getattr(entity, "raw_config", None)
        blueprint = getattr(entity, "raw_blueprint_inputs", None)
        if any(mentions(text, names) for text in _texts([config, blueprint, getattr(entity, "referenced_entities", None)])):
            found.append(entity.entity_id)
    return found


def _holding(hass: HomeAssistant, names: Iterable[str], reader: Callable[[HomeAssistant, str], list[str]]) -> list[str]:
    return sorted({item for name in names if "." in name for item in reader(hass, name)})


async def _dashboards(hass: HomeAssistant, names: Collection[str]) -> tuple[list[dict[str, Any]], int]:
    """The dashboards edited on screen that show the entities, and how many are written in YAML."""
    if "lovelace" not in hass.config.components:
        return [], 0
    from homeassistant.components.lovelace.const import LOVELACE_DATA, MODE_YAML, ConfigNotFound

    if (data := hass.data.get(LOVELACE_DATA)) is None:
        return [], 0
    found, unread = [], 0
    for path, dashboard in list(data.dashboards.items()):
        if dashboard.mode == MODE_YAML:
            unread += 1
            continue
        try:
            document = await dashboard.async_load(False)
        except ConfigNotFound:
            # A dashboard Home Assistant generates by itself: it follows the entities, and holds none of its own.
            continue
        if cards := await hass.async_add_executor_job(cards_using, document, names):
            title = (dashboard.config or {}).get("title")
            found.append({"title": title if isinstance(title, str) else None, "path": path, "cards": cards})
    return found, unread


async def uses(hass: HomeAssistant, entry: ConfigEntry, nodes: Collection[str]) -> dict[str, Any]:
    """What uses the entities of these equipment, by kind, each by its name; an unread kind is left out.

    A part of Home Assistant that cannot be read never prevents a removal: it is logged by its
    error type and named in ``unread``.
    """
    names = names_of(hass, entry, nodes)
    if not names:
        return {}
    from homeassistant.components.group import groups_with_entity
    from homeassistant.components.homeassistant.scene import scenes_with_entity

    readers: dict[str, Callable[[], list[str]]] = {
        "automations": lambda: _configured(hass, "automation", names),
        "scripts": lambda: _configured(hass, "script", names),
        "scenes": lambda: _holding(hass, names, scenes_with_entity),
        "groups": lambda: _holding(hass, names, groups_with_entity),
    }
    found: dict[str, Any] = {}
    unread: list[str] = []
    for kind, read in readers.items():
        try:
            items = read()
        except Exception as err:  # noqa: BLE001 - what cannot be read is said, and prevents nothing
            _LOGGER.warning("Uses of an equipment not read: kind=%s, error=%s", kind, type(err).__name__)
            unread.append(kind)
            continue
        if items:
            found[kind] = sorted(state.name if (state := hass.states.get(item)) else item for item in items)
    try:
        dashboards, yaml = await _dashboards(hass, names)
    except Exception as err:  # noqa: BLE001 - as above
        _LOGGER.warning("Uses of an equipment not read: kind=dashboards, error=%s", type(err).__name__)
        unread.append("dashboards")
    else:
        if dashboards:
            found["dashboards"] = dashboards
        if yaml:
            found["yaml_dashboards"] = yaml
    return {**found, **({"unread": unread} if unread else {})}
