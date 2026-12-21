# Wi-Fi listener MQTT contract

A Wi-Fi listener hears, without transmitting, the frames exchanged with the access points
Network Center declares, and publishes what it hears to Home Assistant through standard
MQTT discovery. Two listeners follow this contract: the Docker service of this repository
([listener/](../listener/README.md)) and an ESPHome device. Network Center reads both the same
way. The payloads of the attributes are described by
[contract.schema.json](../listener/contract.schema.json).

Contract version: **1** (the `contract` field of every attributes payload). A later version
adds fields; a field never changes meaning within a version.

## Identity

A listener is named by the MAC address of its listening interface, written as 12 lowercase
hexadecimal digits (`<id>`). Its Home Assistant device has the identifier
`hnc_listener_<id>`, the manufacturer `Network Center` and the model
`Wi-Fi listener (Docker)` or `Wi-Fi listener (ESPHome)`. Addresses inside payloads are
lowercase and colon-separated (`02:00:5e:00:00:01`); inside topics and identifiers they are
written as 12 hexadecimal digits.

## Topics

Every topic lies under `ha_network_center/listener/<id>/`. Every message is published with
QoS 1 and retained, except the commands.

| Topic | Payload |
| --- | --- |
| `status` | `online`, or `offline` (the last will). Every entity of the listener uses it as availability. |
| `info` | The listener's state and description (JSON, see below). |
| `bssids/<n>` | Slot `n` (1–4): the BSSIDs it holds, as the listener applies them. |
| `bssids/<n>/set` | Command: a new value for slot `n`. Not retained. |
| `client/<mac>/state` | `home` or `not_home`. |
| `client/<mac>/attributes` | Where and when the client was heard (JSON). |
| `radio/<bssid>/state` | The radio's primary channel number. |
| `radio/<bssid>/attributes` | What the radio announces in its beacons (JSON). |

A listener also subscribes to `homeassistant/status`: when Home Assistant publishes `online`
it sends its discovery again.

## Entities

Discovery topics follow `homeassistant/<component>/hnc_listener_<id>/<object_id>/config`;
unique identifiers are `hnc_listener_<id>_<object_id>`.

| Entity | Object id | Notes |
| --- | --- | --- |
| `text` ×4, configuration | `bssids_1` … `bssids_4` | Pattern `^$\|^[0-9a-f]{12}( [0-9a-f]{12}){0,18}$`, at most 255 characters. |
| `sensor`, diagnostic | `status` | State `listening`, `idle` (no BSSID declared) or `error` (capture stopped); attributes from `info`. |
| `device_tracker` per client | `client_<mac>` | `source_type: router`; attributes from `client/<mac>/attributes`. |
| `sensor` per declared radio heard, diagnostic | `radio_<bssid>` | State: the channel; attributes from `radio/<bssid>/attributes`. |

Entity names follow the listener's language (English, French, Spanish, Italian, German,
Catalan or Dutch).

## BSSID slots

Network Center tells the listener which BSSIDs to keep through the four slots: each holds at
most 19 BSSIDs of 12 lowercase hexadecimal digits separated by one space, 76 in all. Network
Center writes them sorted, filling slot 1 first, with `text.set_value`. The listener checks a
value against the pattern, ignores one that does not follow it, applies the union of the four
slots and publishes each slot back on its state topic. After a restart it takes the slots back
from their retained state. A value sent while the listener is disconnected is lost: Network
Center compares the published slots with what it declares and writes them again.

The listener keeps only the frames whose first, second or third address is a declared BSSID;
the kernel drops every other frame before the listener reads it.

## Clients

A client is a unicast address exchanging data frames with a declared BSSID, or the
management frames of a joined client with it (association, authentication, action). Probe
requests (a device that knows the network, possibly passing by), deauthentication and
disassociation make no client present; frames between two declared radios and four-address
frames (mesh backhaul) are not clients.
It is `home` from its first frame, `not_home` once it has not been heard for five minutes
(`AWAY_AFTER_SECONDS`), and its entity is removed, with every retained message of the client
cleared, once it has not been heard for seven days (`FORGET_AFTER_DAYS`).

Attributes (`client/<mac>/attributes`):

| Field | Meaning |
| --- | --- |
| `contract` | Contract version. |
| `mac` | The client's address. |
| `bssid` | The declared BSSID it last exchanged frames with. |
| `ssid` | The network name that BSSID announces, null until a beacon was heard. |
| `band` | `2.4` or `5`. |
| `frequency`, `channel` | Where the last frame was heard (MHz, channel number). |
| `listener_rssi` | The signal of the client's last frame **at the listener**, in dBm, or null. It says how well the listener hears the client, never the quality of the client's link. |
| `last_seen`, `last_seen_ts` | When the client was last heard (ISO 8601 UTC, Unix seconds). |
| `frames` | Frames heard since the client was first heard. |

Attributes are published at once when the BSSID, network name or frequency changes, and
otherwise at most once every five minutes while the client is heard. A client never takes a band from a
6 GHz radio: neither listener hears 6 GHz.

## Radios

A declared BSSID whose beacon or probe response was heard becomes a radio entity; a BSSID no
longer declared has its entity removed.

| Field | Meaning |
| --- | --- |
| `contract`, `bssid`, `ssid` | Contract version, BSSID, announced network name (null for a hidden network never named). |
| `band`, `frequency`, `channel` | Where the beacon was heard; the channel announced by the access point. |
| `channel_width` | 20, 40, 80, 160 or 320 MHz, from the operation elements. |
| `standard` | `wifi4`, `wifi5`, `wifi6` or `wifi7`: the newest operation element announced. |
| `last_beacon`, `last_beacon_ts` | Last beacon heard (ISO 8601 UTC, Unix seconds). |

## Listener state (`info`)

| Field | Meaning |
| --- | --- |
| `contract`, `version` | Contract version, listener version. |
| `state` | `listening`, `idle` or `error`. |
| `interface` | The listening interface. |
| `bands` | Bands of the frequencies listened to now. |
| `declared` | Number of declared BSSIDs. |
| `frequencies` | Frequencies (MHz) listened to now, in turn. |
| `clients` | Clients currently `home`. |
| `dropped` | Frames dropped because the listener could not keep up. |

## What Network Center does with it

Network Center reads the listener through Home Assistant only and needs no setting: it knows a
listener by its device (manufacturer and model above) and each entity by its unique identifier.
It fills the slots with the BSSIDs it declares while its supervision runs, writing a slot only
when its published value differs, and empties every slot while its **Wi-Fi listeners** source is
turned off. A client tracker that is `home` with a declared BSSID places that client under the
access point of the BSSID, as an estimate below what a router or the client's own BSSID names,
and counts as presence evidence of the rank of a network scan; the client joins the inventory by
its `mac`. A radio's `channel_width` and `standard` are offered in the radio window, never
written without the administrator. `listener_rssi` is never read as link quality. See the
[specification](../SPECIFICATION.md#sources-freshness-and-attachment).

## Listening plan

One card hears one channel at a time. While a declared BSSID has not been found, or its
beacons stopped where it was, the listener goes through every usable 2.4 and 5 GHz frequency;
otherwise it stays on the frequencies of the declared radios, 250 ms each (`DWELL_MS`). A
BSSID a sweep did not find is looked for again after 30 minutes, and every frequency is swept
every six hours. The listener transmits nothing: monitor mode only receives.
