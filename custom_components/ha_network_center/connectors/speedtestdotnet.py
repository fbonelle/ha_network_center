"""Speedtest.net: its sensors measure the Internet access, not a device."""

from .base import Connector, Measures

CONNECTOR = Connector(domain="speedtestdotnet", name="Speedtest.net", measures=Measures(internet=frozenset({"duration", "data_rate"})))
