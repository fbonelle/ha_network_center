"""Time continuous, evidenced host absence independently of LAN health."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite
from typing import TYPE_CHECKING, Any
from uuid import UUID

from homeassistant.components import persistent_notification
from homeassistant.helpers.storage import Store

from .models import Status
from .notifications import send_message

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .models import Node
    from .topology import Topology


_LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class Absence:
    since: float
    minutes: int
    notified_at: float | None = None
    credit: float = 0
    started: float | None = None
    waiting: bool = False

    def elapsed(self, now: float) -> float:
        return self.credit + (0 if self.waiting else max(0, now - self.since))

    def snapshot(self) -> dict[str, Any]:
        return {"started": self.started, "notified": self.notified_at, "waiting": self.waiting,
                "due": None if self.waiting or self.notified_at is not None else self.since + self.minutes * 60 - self.credit}


def absence_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"ha_network_center.{entry_id}.absences", private=True)


def checkpoint(episodes: dict[UUID, Any], now: float) -> dict[str, Any]:
    return {str(key): {"minutes": item.minutes, "elapsed": item.elapsed(now),
                       "started": item.started, "notified": item.notified_at}
            for key, item in episodes.items()}


def restore_episodes(data: Mapping[str, Any], topology: Topology, effective: Any = None) -> dict[UUID, Absence]:
    result: dict[UUID, Absence] = {}
    if not isinstance(data, dict):
        return result
    for key, node in (effective if effective is not None else topology.nodes).items():
        row = data.get(str(key))
        if not isinstance(row, dict) or not node.absence_alert_minutes or row.get("minutes") != node.absence_alert_minutes:
            continue
        times: list[Any] = [row.get("elapsed"), row.get("started")]
        if row.get("notified") is not None:
            times.append(row["notified"])
        if all(type(t) in (int, float) and isfinite(t) and t >= 0 for t in times):
            result[key] = Absence(0, node.absence_alert_minutes, notified_at=row.get("notified"),
                                  credit=row["elapsed"], started=row["started"], waiting=True)
    return result


def due_alerts(episodes: dict[UUID, Absence], topology: Topology, health: Any, now: float, recovered: Any = None, fresh: Any = None, effective: Any = None) -> list[Any]:
    """Advance configured equipment timers even when the published snapshot is unchanged."""
    due = []
    for key in episodes.keys() - topology.nodes.keys():
        del episodes[key]
    for key, node in (effective if effective is not None else topology.nodes).items():
        state = health[key]
        negative = state.reason in {"pending", "no_response", "checkin_overdue"} or (
            state.own == Status.SLEEPING and state.source is not None
        )
        episode = episodes.get(key)
        if (not node.absence_alert_minutes or node.importance == "ignored" or state.maintenance_inherited
                or state.effective in {Status.POWERED_OFF, Status.MAINTENANCE, Status.UNREACHABLE}):
            episodes.pop(key, None)
            continue
        if episode and episode.waiting and fresh is not None and key not in fresh:
            continue
        if not negative:
            if episode and episode.notified_at is not None:
                if state.own != Status.ONLINE:
                    episode.credit = episode.elapsed(now)
                    episode.waiting = True
                    continue
                if recovered is not None:
                    recovered.append((node, episode.elapsed(now)))
            elif episode and episode.waiting and state.own != Status.ONLINE:
                continue
            episodes.pop(key, None)
            continue
        if episode is None:
            episode = episodes[key] = Absence(now, node.absence_alert_minutes, started=now)
            _LOGGER.debug("Started equipment absence timer: minutes=%d", episode.minutes)
        elif episode.minutes != node.absence_alert_minutes:
            # A changed delay keeps the absence already observed: only the moment of the alert moves.
            episode.minutes = node.absence_alert_minutes
            _LOGGER.debug("Equipment absence timer follows its new delay: minutes=%d", episode.minutes)
        if episode.waiting:
            episode.since = now
            episode.waiting = False
        if episode.notified_at is None and episode.elapsed(now) >= episode.minutes * 60:
            episode.notified_at = now
            due.append(node)
    return due


def valid_group_intent(intent: Any) -> bool:
    """Accept a saved alert-rule notification only when every field has the type the queue writes."""
    return (isinstance(intent, dict) and intent.get("kind") == "group"
            and all(isinstance(intent.get(key), str) for key in ("notification_id", "title", "message", "at"))
            and (intent.get("target") is None or isinstance(intent["target"], str))
            and intent.get("phase") in {"ready", "sending"})


async def deliver_alert(hass: HomeAssistant, entry_id: str, node: Node, label: str, recovery_seconds: float | None = None) -> None:
    """Deliver one alert, falling back to Home Assistant when the target is unavailable."""
    notification_id = f"ha_network_center_absence_{entry_id}_{node.node_id}"
    if recovery_seconds is not None:
        persistent_notification.async_dismiss(hass, notification_id)
        if not node.absence_notify_recovery:
            return
        notification_id += "_recovery"
    minutes = node.absence_alert_minutes if recovery_seconds is None else int(recovery_seconds // 60)
    text = f"{label}: {minutes} min"
    target = hass.states.get(node.absence_notify_target) if node.absence_notify_target else None
    if node.absence_notify_target and (target is None or target.state == "unavailable"):
        _LOGGER.warning("Equipment notification recipient unavailable; using persistent notification")
    elif node.absence_notify_target and await send_message(hass, node.absence_notify_target, f"{node.name} · {text}", "absence"):
        return
    persistent_notification.async_create(hass, text, title=node.name,
        notification_id=notification_id)
