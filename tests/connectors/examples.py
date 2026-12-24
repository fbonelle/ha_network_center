"""One invented client and one invented tracker of equipment per connector that reads trackers.

``wifi`` and ``wired`` are the attributes of a client connected each way, ``reads`` what the
Wi-Fi one means: its band, its network name and the access point it names. ``partial`` is a
report that lacks what a complete one holds, ``equipment`` the tracker of a router or an access
point. A new connector adds its row here, and every check of ``test_connectors.py`` runs on it.
"""

AP_NAME, AP_MAC = "Hall access point", "02:00:5e:10:00:01"

TRACKERS = {
    "tplink_router": {
        "wifi": {"connection": "host", "band": "5G", "ap_name": AP_NAME, "tx_rate": 866000, "rx_rate": 780000, "signal": -58},
        "wired": {"connection": "wired"},
        "reads": {"band": 5, "network": None, "rates": (866.0, 780.0)},
        "partial": {"connection": "IoT", "band": "2.4G"},
        "equipment": {"is_main_router": False, "connection_type": "wired"},
    },
    "fritz": {
        "wifi": {"connection_type": "WLAN", "connected_to": AP_NAME, "ssid": "Demo-Home"},
        "wired": {"connection_type": "LAN", "connected_to": AP_NAME, "ssid": ""},
        "reads": {"band": None, "network": "Demo-Home", "rates": (None, None)},
    },
    "unifi": {
        "wifi": {"essid": "Demo-Home", "radio": "na", "radio_proto": "ax", "ap_mac": AP_MAC, "is_guest": False},
        # The controller gives no attribute of a client on a cable that says so.
        "wired": None,
        "reads": {"band": 5, "network": "Demo-Home", "rates": (None, None)},
    },
}
