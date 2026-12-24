"""Ping (ICMP): reachability asked from the Home Assistant host, and trackers that scan rather than list clients."""

from ..model.models import Source
from .base import Connector, Tracker

CONNECTOR = Connector(domain="ping", name="Ping (ICMP)", presence=Source.PING_ENTITY, tracker=Tracker(scan=True))
