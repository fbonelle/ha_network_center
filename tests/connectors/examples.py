"""One invented client and one invented tracker of equipment per connector that reads trackers.

``wifi`` and ``wired`` are the attributes of a client connected each way, ``reads`` what the
Wi-Fi one means: its band, its network name and the access point it names. ``partial`` is a
report that lacks what a complete one holds, ``equipment`` the tracker of a router or an access
point. ``knows`` is how the integration tells that access point apart by itself, its name with
its MAC address: a ``tracker``, by its attributes, or a ``device`` of the registry, by its name.
An integration that says the access point of a client in Home Assistant's own field ("Connected
via") names none in its attributes: the tests give each client a device connected through one.
A new connector adds its row here, and every check of ``test_connectors.py`` runs on it.
"""

# The addresses a router keeps, for each connector that says where its integration lists them: the
# sensor's translation key, its attributes, and what they mean by MAC address.
RESERVATIONS = {
    "tplink_router": {
        "sensor": "dhcp_reservations",
        "attributes": {"reservations": [
            {"mac": "02-00-5E-10-00-21", "ip": "192.168.1.57", "hostname": "nas", "enabled": True},
            {"mac": "02-00-5E-10-00-22", "ip": "192.168.1.58", "hostname": "printer", "enabled": False},
        ]},
        "means": {"02:00:5e:10:00:21": ("192.168.1.57", "nas")},
    },
}

AP_NAME, AP_MAC = "Hall access point", "02:00:5e:10:00:01"

TRACKERS = {
    "tplink_router": {
        "wifi": {"connection": "host", "band": "5G", "ap_name": AP_NAME, "tx_rate": 866000, "rx_rate": 780000, "signal": -58},
        "wired": {"connection": "wired"},
        "reads": {"band": 5, "network": None, "rates": (866.0, 780.0)},
        "partial": {"connection": "IoT", "band": "2.4G"},
        "equipment": {"is_main_router": False, "connection_type": "wired"},
        "knows": {"tracker": {"is_main_router": False, "mac": AP_MAC, "host_name": AP_NAME}},
    },
    "fritz": {
        "wifi": {"connection_type": "WLAN", "connected_to": AP_NAME, "ssid": "Demo-Home"},
        "wired": {"connection_type": "LAN", "connected_to": AP_NAME, "ssid": ""},
        "reads": {"band": None, "network": "Demo-Home", "rates": (None, None)},
        # A repeater is one of the hosts the box lists.
        "knows": {"tracker": {"mac": AP_MAC, "host_name": AP_NAME}},
    },
    "unifi": {
        "wifi": {"essid": "Demo-Home", "radio": "na", "radio_proto": "ax", "ap_mac": AP_MAC, "is_guest": False,
                 "mac": "02:00:5e:10:00:44", "name": "Tablet", "oui": ""},
        # The controller gives no attribute of a client on a cable that says so.
        "wired": None,
        "reads": {"band": 5, "network": "Demo-Home", "rates": (None, None)},
        "equipment": {"mac": AP_MAC},
        "knows": {"device": AP_NAME},
    },
    "livebox": {
        # The client of a repeater comes through the port of the box the repeater is plugged in.
        "wifi": {"connection": "wifi", "frequency_band": "2.4GHz", "interface_name": "ETH1", "signal_quality": "good", "type": "Computer"},
        "wired": {"connection": "ethernet", "frequency_band": "Wired", "interface_name": "ETH2", "type": "Computer"},
        "reads": {"band": 2.4, "network": None, "rates": (None, None)},
        "knows": {"device": AP_NAME},
    },
}
