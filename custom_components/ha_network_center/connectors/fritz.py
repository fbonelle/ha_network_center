"""FRITZ!Box Tools: the box or the repeater that serves each client, by its name in the FRITZ! mesh."""

from .base import ByName, Connector, Tracker

CONNECTOR = Connector(
    domain="fritz",
    name="FRITZ!Box Tools",
    # The medium ("LAN" or "WLAN") and the network name are written in the common words.
    tracker=Tracker(access_point=ByName("connected_to")),
)
