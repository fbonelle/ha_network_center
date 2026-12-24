"""Nmap Tracker: a scan of the network from the Home Assistant host, not the client list of a router."""

from .base import Connector, Tracker

CONNECTOR = Connector(domain="nmap_tracker", name="Nmap Tracker", tracker=Tracker(scan=True))
