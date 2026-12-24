"""Uptime Kuma: the state of a monitor, the host it asks and its response time."""

from ..model.models import Source
from .base import Connector, Monitor

CONNECTOR = Connector(
    domain="uptime_kuma",
    name="Uptime Kuma",
    presence=Source.KUMA,
    monitor=Monitor(
        status="status",
        # A monitor that waits for its retries, or is under maintenance, says nothing of the host now.
        states={"up": True, "down": False, "pending": "monitor_pending", "maintenance": "monitor_maintenance"},
        kind="type",
        host="hostname",
        response_time="response_time",
        address_kind="ping",
    ),
)
