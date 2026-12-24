# Network source contract

[Development guide](development.md) · [Adding a connector](connectors.md)

Each configured source instance has a stable local identifier. Its adapter translates vendor data into a read-only [Report](../custom_components/ha_network_center/model/network_evidence.py). The contract is independent of Home Assistant, polling, and authentication. The integration reads explicitly selected Home Assistant tracker and BSSID entities. The router integrations own their sessions. What each one writes in its own way is described by its [connector](connectors.md).

## Identity and scope

A report covers one capability for one observer scope, such as an AP, network or port inventory. Subject and peer keys are stable within their source. A client association describes a client interface. A link describes the local interface and can identify its peer. Interface records group interfaces by device. A consumer maps these keys to configured nodes using explicit mappings or verified interface identifiers. IP addresses and shared SSIDs alone cannot identify a physical device. Configured parents take precedence.

## Collection and expiry

Use UTC epoch seconds. Preserve the original observation time when replaying cached data. Use the collection time when the source only reports current observations. Each fact expires independently. A complete snapshot replaces previous facts only for the same source, capability and scope. A partial snapshot updates observed facts and lets missing ones expire. Unsupported and unavailable reports provide no evidence of absence. Consumers must discard older snapshots received out of order. A missing attachment can fall back to network membership; it cannot establish an outage.

## Adapter profiles

| Source | Scope and evidence | Interpretation |
| --- | --- | --- |
| Livebox via Home Assistant | WAN status and, when enabled, wired client observations | The WAN interface of a downstream router can also be seen as a client of the upstream LAN. |
| Archer via its Home Assistant tracker | WAN and LAN interfaces, client inventory, optional mesh reports | A DHCP lease identifies an address assignment. A reservation is configuration. A wired observation from the router cannot establish the client's final hop. |
| FRITZ!Box via its Home Assistant trackers | Client inventory; on a FRITZ! mesh, the medium, the network name and the box or repeater that serves each client, by its name | The box or repeater is looked for among the records declared below the router that reports the client; one no record answers to is [asked once](user-guide.md#an-access-point-the-router-names) for all its clients. The band is not given: it can only be deduced from the network name. Home Assistant creates most of these trackers disabled: enable those of the clients to follow. |
| UniFi Network via its Home Assistant trackers | Client inventory; for a Wi-Fi client, the network name, the band and the MAC address of its access point | The access point is looked for by that address, below the router that reports the client; one no record carries is [asked once](user-guide.md#an-access-point-the-router-names), under the name Home Assistant knows for it. A client on a cable gives none of these: nothing then says how it is connected. |
| Independent AP | Associated client interfaces, optional radio BSSID and band | The AP can independently establish the final wireless hop. |
| Wi-Fi listener through MQTT discovery ([contract](listener-contract.md)) | The clients it hears on the declared BSSIDs (BSSID, band, channel, signal at the listener, and what each said it can do when it joined) and what each declared radio announces (channel, channel width, standard, the protection of its network, the aids to roaming, and, as measure sensors, its load and the signal the listener receives it with), with what the listener measures of itself (frames heard and dropped a minute, clients heard). It reports a client when it joins, moves, leaves or comes back, never on a schedule | Presence of the rank of a network scan, current while the listener is online and listening. A client it hears is placed under the access point of the BSSID as an estimate, below what a router or the client itself names. Its signal is received at the listener and is never link quality. A listener out of range, or one that follows another radio, reads away a client that is still there. |
| UPnP/IGD gateway via Home Assistant | WAN status and data rates received and sent | The rates are traffic through the gateway, not line capacity. Behind another box the WAN status proves the link to that box only; an external address of `0.0.0.0` or a private address shows that the gateway is not at the Internet edge. |

## Addresses

A router integration's `device_tracker` is also an address source. For a client reported as present (`home`) the `ip` attribute is a network reading, the most direct rank of the [address readings](network-discovery.md#address-readings-and-the-address-sweep); for a client no longer reported it is kept as the last known address, a statement. A tracker that reports a client as present without `ip` is noted per source: after a day the administrator is told which source stopped giving the address, and for how many equipment it gave one before. Expose `ip` and the host name as tracker attributes rather than as separate sensors, and omit `ip` rather than publishing a stale or public address: only private IPv4 addresses are read.

## Radios

An access point's bands, standards and network names are declared by the administrator (`wifi.radios`), not collected. An adapter contributes the client side: the BSSID and the network name a client is associated with, and the band when the source measures it. A BSSID reported with its network name lets the declaration complete itself; a band the adapter measures always wins over a band deduced from the network name. Do not derive a Wi-Fi standard or a link rate from a client report.

A Wi-Fi listener contributes the radio side as well: the channel, the channel width and the standard a declared radio announces in its beacons. They are shown with the radio and offered to complete its declaration; nothing is written to the declaration without the administrator. The same beacons say how each network is protected, which aids to roaming the radio offers and, for a radio that announces it, how many clients it serves and how busy its channel is: the record of the equipment shows them, a network without a password or protected differently by its access points is listed among the inconsistencies of the inventory, and a channel or a protection that changes and holds is told in the Journal. A listener is given the declared BSSIDs only and keeps no frame of another radio, so it reports nothing about a network that is not declared.

Advertise support per configured device and firmware. Return unsupported for known missing capabilities and unavailable when support or access cannot be established. Treat a vendor API that silently skips equipment as partial unless completeness can be verified per scope. Keep scope identifiers, radio names, addresses and credentials out of logs. Schedule or subscribe only to configured capabilities; reuse Home Assistant updates when available.

Publish traffic rate, negotiated rate, signal and counters as distinct quantities. Include the unit and direction when known and a sampling period for derived interval rates. A negotiated speed cannot drive traffic animation. Do not convert vendor-specific signal bars to dBm.

Use a stable series key when a subject publishes several facts for one capability (for example RX and TX). Within a scope a report has at most one fact per subject and series. Adapters publish strictly increasing collection timestamps per scope, including partial updates; a duplicate timestamp is an idempotent replay.
