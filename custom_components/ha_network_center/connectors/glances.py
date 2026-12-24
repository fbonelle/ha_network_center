"""Glances: the rates of a host's network interfaces are the traffic of that equipment.

Its other readings (load, disk, memory) are not network evidence.
"""

from .base import Connector, Measures

CONNECTOR = Connector(domain="glances", name="Glances", measures=Measures(equipment={"data_rate": "traffic"}))
