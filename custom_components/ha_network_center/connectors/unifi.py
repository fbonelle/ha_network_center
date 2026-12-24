"""UniFi Network: the access point of a client by its MAC address, and the band by the name of the radio."""

from .base import ByMac, Connector, Infrastructure, Tracker, Words

CONNECTOR = Connector(
    domain="unifi",
    name="UniFi Network",
    # A client on a cable gives none of these attributes: nothing says how it is connected.
    tracker=Tracker(
        network="essid",
        band=Words("radio", {"ng": 2.4, "na": 5, "6e": 6}),
        access_point=ByMac("ap_mac"),
        # The controller describes its clients, present or not, and says nothing of its own equipment.
        infrastructure=Infrastructure(client_marks=frozenset({"oui", "name"})),
    ),
)
