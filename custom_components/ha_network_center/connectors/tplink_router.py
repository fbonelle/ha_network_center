"""TP-Link Router: the access point of each client, the negotiated rates and the EasyMesh collection, the reserved addresses."""

from .base import WIFI, Advice, ByName, Connector, Infrastructure, Rates, ReservationList, Tracker, Words

CONNECTOR = Connector(
    domain="tplink_router",
    name="TP-Link Router",
    tracker=Tracker(
        # The network a client is on says that it is on Wi-Fi; "wired" and "guest" are common words.
        link=Words("connection", {"host": WIFI, "iot": WIFI}),
        access_point=ByName("ap_name"),
        # Some firmware leaves the access points out of a report during a partial mesh poll.
        partial_without="ap_name",
        # The tracker of the router or of a mesh access point, not of a client.
        infrastructure=Infrastructure("is_main_router"),
        # Kilobits per second.
        rates=Rates(down="tx_rate", up="rx_rate", to_mbps=0.001),
    ),
    advice=Advice(
        option="support_mesh_clients",
        labels={"en": "Collect ap_name/signal of EasyMesh clients", "fr": "Collecter ap_name/signal des clients EasyMesh"},
    ),
    # The DHCP reservations of the router, with the name typed there.
    reservations=ReservationList("dhcp_reservations", "reservations", name="hostname"),
)
