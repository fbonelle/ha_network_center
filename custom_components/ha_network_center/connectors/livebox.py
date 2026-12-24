"""Orange Livebox: the repeater that serves each client, as the device it is connected through."""

from .base import ByDevice, Connector, Tracker

CONNECTOR = Connector(
    domain="livebox",
    name="Orange Livebox",
    # The link ("ethernet", "wifi" or "guestwifi") and the band are written in the common words. The integration
    # reads the topology of the box every few minutes and writes the repeater of each client in
    # Home Assistant's own field; without one, it writes the box, which says nothing. Its
    # ``interface_name`` is left aside: the port or the radio of the box a client comes through is
    # also the one of the repeater behind it.
    tracker=Tracker(access_point=ByDevice()),
)
