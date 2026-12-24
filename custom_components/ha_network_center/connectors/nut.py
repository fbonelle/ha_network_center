"""Network UPS Tools: the output power of a UPS is the power of the equipment it feeds.

Its battery and its load in percent are not network evidence.
"""

from .base import Connector, Measures

CONNECTOR = Connector(domain="nut", name="Network UPS Tools (NUT)", measures=Measures(equipment={"power": "power"}))
