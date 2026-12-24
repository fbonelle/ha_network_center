"""UPnP/IGD: a gateway's WAN status and rates describe the Internet access, not the reachability of a device."""

from .base import Connector, Measures

CONNECTOR = Connector(domain="upnp", name="UPnP/IGD", measures=Measures(internet=frozenset({"connectivity", "data_rate"})))
