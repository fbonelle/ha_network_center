"""Shareable counters and state data with topology identities removed."""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from typing import TYPE_CHECKING, Any

from .const import VERSION

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    runtime = getattr(entry, "runtime_data", None)
    _LOGGER.debug("Generating redacted diagnostics: loaded=%s", runtime is not None)
    if runtime is None:
        return {"version": VERSION, "loaded": False}
    source_counts: defaultdict[str, Counter[str]] = defaultdict(Counter)
    for node in runtime.detailed_nodes():
        connectivity = node["source_diagnostics"]["connectivity"]
        source_counts[connectivity.get("provider", "none")][connectivity["quality"]] += 1
    return {
        "version": VERSION,
        "loaded": True,
        "node_count": len(runtime.topology.nodes),
        "effective_status_counts": dict(Counter(
            state.effective.value for state in runtime.health.values()
        )),
        "confidence_counts": dict(Counter(
            state.confidence for state in runtime.health.values()
        )),
        "connectivity_quality_by_provider": {provider: dict(counts) for provider, counts in source_counts.items()},
        "active_incident_count": len(runtime.incidents),
        "resolved_incident_count": len(runtime.journal.resolved),
        "global_maintenance": runtime.global_maintenance,
        "revision": runtime.revision,
    }
