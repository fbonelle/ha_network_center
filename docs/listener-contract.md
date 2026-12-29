# Wi-Fi listener MQTT contract

A Wi-Fi listener hears, without transmitting, the frames exchanged with the access points
Network Center declares, and publishes what it hears to Home Assistant through standard
MQTT discovery. The Docker service of this repository ([agent/](../agent/README.md))
follows this contract. The contract is not tied to it: any device that follows it, an ESPHome
device for instance, is read by Network Center the same way; this repository holds no such
firmware. The payloads of the attributes are described by
[contract.schema.json](../agent/contract.schema.json).

The listener of this repository runs in an [agent](agent-contract.md), which may speak
[straight to Network Center](agent-contract.md#straight-to-network-center) instead of through a
broker. Its topics and payloads are then the same, without the discovery messages and the
entities they make: Network Center reads the listener directly.

Contract version: **1** (the `contract` field of every attributes payload). A later version
adds fields; a field never changes meaning within a version.

## Identity

A listener is named by the MAC address of its listening interface, written as 12 lowercase
hexadecimal digits (`<id>`). Its Home Assistant device has the identifier
`hnc_listener_<id>`, the manufacturer `Network Center` and the model
`Wi-Fi listener (…)`, the kind of listener between the brackets (`Wi-Fi listener (Docker)`
for the service of this repository). Addresses inside payloads are
lowercase and colon-separated (`02:00:5e:00:00:01`); inside topics and identifiers they are
written as 12 hexadecimal digits.

## Topics

Every topic lies under `ha_network_center/listener/<id>/`. Every message is published with
QoS 1 and retained, except the commands.

| Topic | Payload |
| --- | --- |
| `status` | `online`, or `offline`: the last will of a session that broke, and the listener's own last message when it stops, since a broker publishes no last will for a session closed cleanly. Every entity of the listener uses it as availability. |
| `info` | The listener's state and description (JSON, see below). |
| `health` | What the listener measures of itself (JSON): its measure sensors read it. |
| `bssids/<n>` | Slot `n` (1–4): the BSSIDs it holds, as the listener applies them. |
| `bssids/<n>/set` | Command: a new value for slot `n`. Not retained. |
| `follow` | The BSSIDs of the radio to follow, as the listener applies them; empty for none. |
| `follow/set` | Command: a new radio to follow. Not retained. |
| `log_level` | The level the listener logs at: `DEBUG`, `INFO`, `WARNING` or `ERROR`. |
| `log_level/set` | Command: another level, until the listener restarts. Not retained. |
| `analysis` | Where the analysis of the channels stands, and what it found (JSON, see [Analysis of the channels](#analysis-of-the-channels)). |
| `analysis/set` | Command: `start` asks for an analysis. Not retained. |
| `forget/set` | Command: clients to forget, written like a slot (19 MAC addresses at most). Not retained. |
| `client/<mac>/state` | `home` or `not_home`. |
| `client/<mac>/attributes` | Where and when the client was heard (JSON). |
| `radio/<bssid>/state` | The radio's primary channel number. |
| `radio/<bssid>/attributes` | What the radio announces in its beacons (JSON). |
| `radio/<bssid>/measures` | What moves on that radio (JSON): its measure sensors read it. |

A listener also subscribes to `homeassistant/status`: when Home Assistant publishes `online`
it sends its discovery again.

## Entities

Discovery topics follow `homeassistant/<component>/hnc_listener_<id>/<object_id>/config`;
unique identifiers are `hnc_listener_<id>_<object_id>`. Every entity also names its default
entity identifier, `<component>.hnc_listener_<id>_<object_id>` (`default_entity_id`), so that
identifiers are in English and the same whatever the language and the name of the listener;
Home Assistant keeps an identifier a user changed.

| Entity | Object id | Notes |
| --- | --- | --- |
| `text` ×4, configuration | `bssids_1` … `bssids_4` | Pattern `^$\|^[0-9a-f]{12}( [0-9a-f]{12}){0,18}$`, at most 255 characters. |
| `text`, configuration, optional | `follow` | The radio to follow: the BSSIDs one radio broadcasts, in the form of a slot; empty for none. |
| `select`, configuration, optional | `log_level` | The level of the listener's log (`DEBUG`, `INFO`, `WARNING`, `ERROR`), chosen in Home Assistant. See [Log](#log). |
| `sensor`, diagnostic, optional | `analysis` | Where the analysis of the channels stands (`idle`, `running`, `done`, `failed`, the options of an `enum` sensor); attributes from `analysis`. |
| `sensor`, diagnostic | `status` | State `listening`, `idle` (no BSSID declared) or `error` (the capture stopped, or the card accepts none of the frequencies to listen on), declared as the options of an `enum` sensor; attributes from `info`. |
| `device_tracker` per client | `client_<mac>` | `source_type: router`; attributes from `client/<mac>/attributes`. |
| `sensor` per declared radio heard, diagnostic | `radio_<bssid>` | State: the channel; attributes from `radio/<bssid>/attributes`. |
| `sensor` ×2 per radio that announces its load, diagnostic | `radio_<bssid>_stations`, `radio_<bssid>_utilization` | The clients the radio announces, and how busy its channel is in percent: measurements (`state_class: measurement`), read from `radio/<bssid>/measures`. |
| `sensor` per radio heard with a signal, diagnostic | `radio_<bssid>_signal` | The signal the listener receives that radio with, in dBm (`device_class: signal_strength`, a measurement), read from `radio/<bssid>/measures`. |
| `sensor` ×3, diagnostic | `frames`, `dropped`, `clients` | The frames the listener hears and drops a minute (`frames/min`), and the clients it hears now: measurements, read from `health`. |

What a listener measures is published as sensors of its own, with a unit and a state class, so
that Home Assistant can graph it and keep its statistics; what describes a radio (its network
name, width, standard, protection, aids to roaming) stays in the attributes of its sensor.

Entity names follow the listener's language, one of those Network Center speaks (the Docker
service lists them under `AGENT_LANGUAGE` in its [README](../agent/README.md)).

## BSSID slots

Network Center tells the listener which BSSIDs to keep through the four slots: each holds at
most 19 BSSIDs of 12 lowercase hexadecimal digits separated by one space, 76 in all. Network
Center writes them sorted, filling slot 1 first. It publishes each value itself on the
command topic of the slot (`bssids/<n>/set`, QoS 1, not retained), which it derives from the
listener's identifier: it never writes through the `text` entity, whose discovery message
names its own command topic, so that nothing a discovery message says can send a write
elsewhere. The entity shows what the listener applied. The listener checks a
value against the pattern, ignores one that does not follow it or that names an address no
radio can have (a group address, the broadcast address included, or the null address), applies
the union of the four slots and publishes each slot back on its state topic. A list its
capture refuses is not applied: the slot keeps its former value, which the listener publishes
back. After a restart it takes the slots back from their retained state; slots its capture
then refuses are emptied, until Network Center writes them again. A value sent while the listener is disconnected is lost: Network
Center compares the published slots with what it declares and writes them again.

The listener keeps only the frames whose first, second or third address is a declared BSSID;
the kernel drops every other frame before the listener reads it. One frame of another BSSID
is read: the beacon, or probe response, of a radio that hosts a declared BSSID without a
beacon of its own (Multiple BSSID, see **Radios**). Such a BSSID differs from the one that
beacons by the last octet of its address only, so the beacons and probe responses of a BSSID
that shares its first five octets with a declared one reach the listener; it keeps of them
what they say of the declared BSSIDs they host, and nothing of the BSSID that sent them, of
its other networks or of its clients, which is neither published nor logged.

## Radio to follow

A listener may offer the `follow` entity. It holds the BSSIDs one radio broadcasts, in the form
of a slot; empty, the listener shares its time between the declared radios as the listening
plan says. With a value, the listener follows the BSSIDs of it that are declared (the frames
of the others are not kept): it stays on the frequency where it last heard one of them, so it
hears every client of that radio all the time, and leaves the other radios aside, except those
that share the channel, whose frames it keeps as before. When none of those BSSIDs has been
heard for 30 seconds (the radio changed channel, or stopped), it goes through every usable
frequency, pass after pass, until it hears one again, and stays there. `info` says what it
does (`follow`: `off`, `tuned` or `searching`, with the time that began). The listener checks
a value against the pattern, ignores one that does not follow it, publishes the value back on
`follow`, and takes it back from its retained state after a restart.

Network Center writes the radio to follow like a slot, on `follow/set`, with the BSSIDs of the declared radio an
administrator chose for that listener, and empties it while its **Wi-Fi listeners** source is
off. A listener without the entity is never told a radio to follow.

## Analysis of the channels

A listener may offer the `analysis` entity: it can then say how busy every channel is, the
networks of others included. It never does so by itself. When `start` is published on
`analysis/set` it goes once through every usable channel of its bands, 20 MHz wide, 3 seconds
on each (less when there are many: about two and a half minutes at most, never under a second
on each), then goes back to its plan. A command received meanwhile is that same analysis.
While it lasts it still follows the clients it hears, on one channel at a time.

The time a channel is taken is measured three ways, each of which can only miss a part:

- `heard`: what the frames received took. Each lasts what the TXTIME formulas of IEEE 802.11
  give for its length and its rate, and its Duration field reserves the channel for the answer
  (network allocation vector); times that overlap count once. Frames the card does not decode
  are missing;
- `counted`: what the card counted as busy by itself (`iw dev <interface> survey dump`: the
  busy time over the active time), which also holds what is no Wi-Fi. `null` for a card that
  does not count while it listens, as Intel's do not;
- `announced`: the highest channel utilization a radio of that channel announces (BSS Load
  element). `null` when none does.

| Field | Meaning |
| --- | --- |
| `state` | `idle` (none since the start), `running`, `done` or `failed` (the card or the capture did not allow it, or the capture stopped on the way). |
| `started`, `started_ts`, `finished`, `finished_ts` | When it began and ended, as text and in seconds since the epoch. |
| `dwell_ms`, `expected_s` | The time on each channel, and what the whole analysis takes. |
| `channels` | One item per channel listened to: `band`, `channel`, `frequency`, `heard`, `own` (the part of `heard` the declared radios and their clients took), `counted` and `announced`, in percent, and `networks`, how many networks that are not declared announced themselves on that channel. |

**What is read of the others, and what is kept.** Outside an analysis the kernel hands over
the frames of the declared BSSIDs only. While one runs it also hands over the beacons and probe
responses of the other networks, and the headers alone of every other frame: it cuts them after
their addresses, so their content, encrypted or not, never reaches the listener. The addresses
serve to tell two networks apart and are forgotten with the analysis. What leaves the listener
is a share of the time and a number of networks per channel: no name, no address, no exchange. A
listener that cannot go back to the declared BSSIDs alone closes its capture and opens it again.

Network Center publishes `start` (QoS 1, not retained) when an administrator asks for an
analysis, or every hour once an administrator turned that on, never while the **Wi-Fi
listeners** source is off or supervision is paused.

## Clients

A client is a unicast address exchanging data frames with a declared BSSID, or one a declared
BSSID has just accepted (an association or reassociation response whose status is success).
Nothing else makes a client present: not a request to join, which the access point may refuse
(a wrong password, a device passing by that knows the network name), not an authentication or
action frame, a probe request, a deauthentication or a disassociation; frames between two
declared radios and four-address frames (mesh backhaul) are not clients. What a station says
it can do in its request to join is kept for one minute, for the client it becomes once it is
accepted or exchanges data.

A listener keeps at most 512 clients and announces at most 30 new ones a minute: frames can
carry any sender address, and each client is three retained messages and an entity in Home
Assistant. Beyond the first bound the client away for the longest leaves (its entity is
removed) to make room, and a new client is refused while every client kept is `home`; a
client refused is announced by a later frame, once there is room. The listener counts the
refusals in its log, never the addresses.

A client never heard is told once a second frame of its own is heard within the hour, its
request to join included. A frame received with a weak signal can come through damaged
without the card saying so, and it then names an address close to a client's that is
nobody's: heard once only, it is never told. The listener remembers at most 256 addresses
heard once, the oldest leaving first.

It is `home` from that frame, `not_home` once it has not been heard for fifteen minutes
(`AWAY_AFTER_SECONDS`: a card that hops between channels hears each a fraction of the time, and
many devices talk every few minutes only), and its entity is removed, with every retained message of the client
cleared, once it has not been heard for seven days (`FORGET_AFTER_DAYS`). A client an
administrator removes from Network Center leaves at once: on `forget/set`, the listener erases
its place, what it said it can do and its link addresses, then clears its retained messages,
whether this run had heard it or not, and announces it again only if it hears it again. A list
that does not follow the slot form is refused whole. Network Center clears the same messages
itself first, so that a listener that is switched off leaves nothing behind, and sends the
command last: a client still there is announced again within milliseconds, and nothing clears
that announcement. A removal the broker
did not receive (no session at that moment, or a publication it lost) is kept and sent by the
next session, unless the client was heard again meanwhile; the same holds for a radio. The
messages of one change are published whole before those of the next: a client heard again
while its removal is on its way is announced after it, never cleared by it, and a removal
that waited behind the return of its client withdraws nothing. A state or attributes the
broker did not acknowledge while the session holds are published again, whole, at the next
tick, until it does.

The delays (away, forgotten, a measure no longer heard) are counted on a clock that only
moves forward; the times published are those of the host's clock when they are published. A
host that sets its time, forward or backward, therefore forgets no client and keeps none for
longer.

Attributes (`client/<mac>/attributes`):

| Field | Meaning |
| --- | --- |
| `contract` | Contract version. |
| `mac` | The client's address. |
| `bssid` | The declared BSSID it last exchanged frames with. |
| `ssid` | The network name that BSSID announces, null until a beacon was heard. |
| `band` | `2.4`, `5` or `6`. |
| `frequency`, `channel` | Where its radio is (MHz, channel number): the channel that BSSID announces, and the frequency the frame was received on until a beacon was heard. A frame received one or two channels beside its own changes nothing. |
| `listener_rssi` | The signal of the last frame the client itself sent, **at the listener**, in dBm, or null (a client known only by what its access point sent it). It says how well the listener hears the client, never the quality of the client's link. |
| `last_seen`, `last_seen_ts` | When the client was last heard, as of this publication (ISO 8601 UTC, Unix seconds). Published again when the client goes `not_home`: with `bssid`, it is then the last known access point of the client. |
| `capabilities` | What the client said it can do when it asked to join (its association or reassociation request), or null until one was heard: `standard`, the newest Wi-Fi generation whose capabilities it announced (`wifi4` to `wifi7`, `wifi6e` once it says it works on 6 GHz; null when it announced none), `bands`, those of the operating classes it listed (`2.4`, `5`, `6`; empty when it listed none), and `heard`, `heard_ts`, when that was learnt. A client announces on a band only what exists there, so the listener keeps the best of what it said and publishes it again only when it grows, never because the client joined again saying the same. |
| `links` | For a multi-link (Wi-Fi 7) client, the addresses it sends from, one per link, when they differ from `mac`; an empty list otherwise. A listener that leaves the field out knows none. |

Attributes are published when the BSSID, network name or frequency changes, and when the client
leaves or comes back; never on a schedule. A client that stays where it is publishes nothing:
each publication would be a state write in Home Assistant's Recorder, and the tracker's state
already says that the client is heard. So `last_seen` and `listener_rssi` date from the last
publication: when the client joined, moved or came back while it is `home`, and when it was
last heard once it is `not_home`. A reader that needs to know whether a `home` client is
current reads the listener's state (`listening`, and available), not the age of the tracker.

After a restart the listener takes back, from the messages the broker retained, the clients it
left: one it left `home` stays `home` as from the restart and has the away delay to be heard
again; one it left `not_home` keeps the time it was last heard. A time it reads back
(`last_seen_ts`, `heard_ts`, `last_beacon_ts`) is taken only when it can be one: a finite
number after the epoch and not after the restart. A client without such a `last_seen_ts`
is not taken back, what a client said it can do is left undated (and not told) without a
readable `heard_ts`, and a radio without a readable `last_beacon_ts` has not been heard yet,
so that no retained value can keep the listener from starting: a message it cannot read
(a topic that is not one of this contract, a payload that is not text, attributes that are
not an object or nested beyond what can be parsed) is set aside alone and counted in its
log. A client or a radio the broker kept and the listener does not take back is withdrawn
from the broker, its entity with it: left there, a client would read as `home` for good,
since nothing would ever tell it away. Every other value it reads
back is taken only within what this contract allows (a signal from −128 to 0 dBm, a load of
0 to 65,535 clients and 0 to 100 %, a channel width and a standard it names, a network name
of at most 32 characters, an access point that is an address, a frequency of one of the
three bands, a channel that exists on that band): one outside is set aside alone, and a
client whose access point or frequency cannot be read is not taken back. A radio comes back
with the channel it announced, wherever its last beacon was received. Once the slots and the radio
to follow are taken back, the channel plan starts at once.

A Wi-Fi 7 client that joins on several links (multi-link operation) sends from one address
per link, while the network knows it, in its router's list and its leases, by the address of
the device as a whole (its MLD address). Its request to join names that address (the Basic
Multi-Link element): a listener that hears the request publishes the client under it, as
`mac`, with the link addresses in `links`, and reads a frame on any of those links as a frame
of that client. A client met under a link address before its request was heard is removed
when the request names its own address. A later request to join from that link address that names
no device ends the link: the address is a client of its own again, and the device no longer lists
it. A listener cannot tell who sent a request, so the latest one decides, and a link learnt from a
request somebody forged does not outlive the next genuine one. A listener that did not hear the request (the client
joined before the listener started, or on a channel it was not on) knows the link address
only, until the client joins again. Such a client talks on several links at once, each with
its own BSSID: its `bssid` and `frequency` are those of the link it was placed with, kept
while that link has been heard within 30 seconds, so that it is not published as moving at
each frame; a frame on any of its links is the client being there.

## Radios

A declared BSSID whose beacon or probe response was heard becomes a radio entity; a BSSID no
longer declared has its entity removed.

| Field | Meaning |
| --- | --- |
| `contract`, `bssid`, `ssid` | Contract version, BSSID, announced network name (null for a hidden network never named, and for a name longer than the 32 bytes the standard allows). |
| `band`, `frequency`, `channel` | Where the radio is: the channel announced by the access point when that number exists on the band the beacon was heard on, and otherwise the channel of the frequency it was heard on; `frequency` is the frequency of that channel, so a beacon received one or two channels beside its own (as happens on 2.4 GHz) publishes nothing new. |
| `channel_width` | 20, 40, 80, 160 or 320 MHz, from the operation elements. |
| `standard` | `wifi4`, `wifi5`, `wifi6`, `wifi6e` or `wifi7`: the newest operation element announced. The HE generation is `wifi6` on 2.4 and 5 GHz and `wifi6e` on 6 GHz. |
| `security` | How the network is protected, from the capability field, the RSN element and the vendor element of the first WPA: `open`, `owe` (encrypted without a password), `wep`, `wpa`, `wpa_wpa2`, `wpa2`, `wpa2_wpa3`, `wpa3` or `enterprise` (a sign-in per user, 802.1X). Null until it is read, and when the elements cannot be read. |
| `roaming` | The aids to roaming the radio announces, among `k` (neighbour reports, 802.11k: the radio measurement capability with its element), `v` (BSS transition management, 802.11v: bit 19 of the extended capabilities) and `r` (fast transition, 802.11r: a mobility domain element), in that order; empty when it announces none, null until a beacon was heard. |
| `last_beacon`, `last_beacon_ts` | Last beacon heard (ISO 8601 UTC, Unix seconds), null for a radio taken back after a restart and not heard since. Between two listeners that hear one radio, Network Center takes the facts of the one that heard it last by this time (by the time of its report for a listener that does not write it): a listener that comes back publishes again what it last knew, which is no new observation. |

A radio may announce several networks with one beacon (Multiple BSSID, usual on 6 GHz and
with Wi-Fi 7): one BSSID beacons, and the others are profiles inside that beacon (element 71).
A declared BSSID that is one of those hosted networks is a radio like any other. Its address
is the address of the BSSID that beacons with its last `n` bits moved on by the index of its
profile, `n` being the Max BSSID Indicator of the element (1 to 8). Its `frequency`,
`channel`, `channel_width`, `standard` and signal are those of the beacon; its `ssid` is its
own, never the beacon's; its `security` and `roaming` come from its own capability field and
from the elements of its profile, an element the profile does not carry being the beacon's
unless the profile lists it as not inherited; its `utilization` is the beacon's, since the
channel is the same, and its `stations` only what its own profile says, the count of the
beacon being that of another network: without a count of its own its load is published with
`stations` null, which reads unknown, beside its `utilization`. A profile that goes on in the next element is read
whole. A profile without its capability or its index, an index of zero or beyond the
indicator, and an indicator outside 1 to 8 name no network.

A listener that hears 6 GHz names `6` in its `supported_bands` and reports `band` `6` for what
it hears there. The Docker service hears the bands of the frequencies its card lists as usable
when it starts (`iw phy <phy> info`, a frequency the regulatory domain disables being left
out): 2.4 and 5 GHz on most cards, 6 GHz too on a card that may listen there. A 6 GHz radio
carries neither the DSSS nor the HT element: its `channel` is the primary channel and its
`channel_width` the width that the 6 GHz Operation Information of its HE Operation element
announces (the EHT Operation element for 320 MHz), and channels are numbered from 5950 MHz
(channel 1 at 5955 MHz). The 6 GHz part of the Docker service is covered by tests on
synthetic frames and has not been run on a 6 GHz card yet.

### Measures of a radio

What moves on a radio is published in `radio/<bssid>/measures`, which its measure sensors
read. The message names the measures the radio has a sensor for: the load for a radio that
announces it (the BSS Load element of its beacons), the signal for a listener whose card
reports one.

| Field | Meaning |
| --- | --- |
| `contract` | Contract version. |
| `stations` | The clients the radio says are associated with that BSSID. |
| `utilization` | The share of time the radio finds its channel busy, in percent (0–100). |
| `signal` | The signal the listener receives the radio with, in dBm, smoothed over its beacons. It says how well the listener hears that radio, never how well a client does. |

The measures are published when the clients change, the occupancy moves by 5 points or the
signal by 3 dB, at most once a minute for each measure, never on a schedule. Once a measure
has not been heard for five minutes (the radio is no longer heard, or no longer announces its
load), it is published as null and its sensor reads unknown: a measure that is not current
is never shown. A radio that announces no load has no load sensor, and a card that reports
no signal no signal sensor.

## Health of the listener (`health`)

Read by the three measure sensors of the listener. The listener measures itself once a
minute and publishes when something moved: the clients it hears, frames dropped where there
were none (or none where there were), or a rate that moved by a fifth of what was last
published and by 20 frames a minute at least. A steady listener publishes nothing: each
publication is a state write in Home Assistant's Recorder. It publishes once at the start of
every session.

| Field | Meaning |
| --- | --- |
| `contract` | Contract version. |
| `frames_per_minute` | Frames of the declared BSSIDs the listener heard over the last minute. |
| `dropped_per_minute` | Frames lost over the last minute because the listener could not keep up: those the kernel dropped before the listener read them (the socket buffer was full) and those the listener's own queue refused. |
| `clients` | Clients currently `home`. |

## Listener state (`info`)

| Field | Meaning |
| --- | --- |
| `contract`, `version` | Contract version, listener version. Network Center shows it, and compares it with its own only for the model `Wi-Fi listener (Docker)`, released with it under the same number (four numbers separated by dots). Another listener numbers its versions its own way. |
| `state` | `listening`, `idle` (no BSSID declared) or `error`: the capture stopped and is being opened again (see below), or the card accepts none of the frequencies to listen on. |
| `interface` | The listening interface. |
| `bands` | Bands of the frequencies listened to now. |
| `supported_bands` | Bands the listener can listen on (`2.4`, `5`, `6`), whatever it listens to now: those of the frequencies its card and regulatory domain allow. A listener that leaves the field out, or names no band, is read as `2.4` and `5`. Network Center sends a listener the 6 GHz radios only when it names `6`. |
| `declared` | Number of declared BSSIDs. |
| `frequencies` | Frequencies (MHz) listened to now, in turn. |
| `widths` | For each of `frequencies`, in the same order, the width in MHz of the channel the card listens on there: 20, or the width the radios on that frequency announce (40, 80 or 160) when the card accepts it. A listener that leaves the field out listens on 20 MHz. |
| `dropped` | Frames lost since the listener started because it could not keep up, in the kernel and in its own queue. |
| `follow` | What the listener does with the radio to follow: `off` without one (or with none of its BSSIDs declared), `tuned` while it stays on that radio, `searching` while the radio is silent and looked for on every frequency. |
| `follow_since`, `follow_since_ts` | Since when `follow` holds that value (ISO 8601 UTC, Unix seconds); null while `off`. |

## What recovers by itself

A capture that stops (the interface went down for a moment, the card was unplugged and came
back) is opened again by the listener itself: it puts the card back in monitor mode and opens
the capture with the declared BSSIDs, after 10 seconds, then twice as long after each failure,
up to 5 minutes. Meanwhile its state is `error` and its container unhealthy; once it reads
again the state returns to `listening`. A frequency the card refuses is left out for an hour,
and tried again at once after a capture was opened again;
when every frequency to listen on is refused, the listener hears nothing and says so (`error`,
unhealthy) until one is accepted again. A broker that cannot be reached is tried again after
one second, then twice as long each time up to 30 seconds; after a session that worked, the
next attempt is made after one second again. An error nobody foresaw in a session ends that
session, never the listener: it is logged by its type and the broker is joined again.

## Removing a listener

A listener that is stopped for good leaves its retained messages on the broker and its
entities in Home Assistant, where Network Center keeps listing it as offline. The listener
clears what it retained with `python -m hnc_agent remove`, run once it is stopped, with
its settings: every topic under `ha_network_center/listener/<id>/` that holds a message, and
the discovery of its entities, clients and radios included. It also reads its own discovery
topics (`homeassistant/+/hnc_listener_<id>/+/config`) where the broker lets it, and clears
every message found there: an entity whose announcement was interrupted after its discovery
has no other message. Its MQTT device then leaves Home
Assistant, and Network Center no longer lists it. The command reads the address of the card
and the broker; it does not touch the card.

## What Network Center does with it

Network Center reads the listener through Home Assistant only and needs no setting: it knows a
listener by its device (manufacturer and model above) and each entity by its unique identifier.
A listener is optional, and there may be several: each is read on its own, and none is expected.
It fills each listener's slots with the BSSIDs it declares on the bands that listener supports
(`supported_bands`), and those whose band it does not declare, while its supervision runs,
writing a slot only when its published value differs, and empties every slot while its
**Wi-Fi listeners** source is turned off, supervision paused or not, writing again until the
listener publishes the empty value (during a pause: at once, when a slot takes a value again,
and after 10 s then twice as long each time, up to 5 minutes). It fills the `follow` entity of a listener the same
way, with the BSSIDs of the radio chosen for it in **Configuration → Agents**, and
lists a listener among those to check once it has searched that radio for two minutes. A client tracker that is `home` with a declared BSSID
places that client under the access point of the BSSID, as an estimate below what a router or
the client's own BSSID names, and counts as presence evidence of the rank of a network scan; the
client joins the inventory by its `mac`. What a router names gives way to what is heard once the
frames prove it wrong: `last_seen_ts` later than what the router says, for several clients at
once, or a client still `home` elsewhere past the away delay. A listener whose away delay is
longer than 15 minutes therefore has to run in an agent, which says that delay
([settings](agent-contract.md#settings)). Since a listener publishes a client on change only,
such a tracker counts whatever its age while the listener's status is available and
`listening`; a listener that is offline, idle or in error says nothing through the trackers it
left, present or away. Between two listeners that hear one client, the most recent report decides;
between two that hear one radio, the one that heard it last (`last_beacon_ts`).
Network Center reads these attributes as it would any text: a time (`last_seen_ts`,
`heard_ts`, `last_beacon_ts`, `follow_since_ts`) only when it is a finite number after the epoch and no later
than a day after Home Assistant's own clock, a channel only when it exists on the band of the
frame, and nothing from a value of another type.
A radio's `channel_width` and `standard` are offered in the radio window, never written without
the administrator, and the BSSID a client is heard with tells which radio of its access point
serves it. A radio's `security`, `roaming` and load are shown on the record of its equipment;
a network broadcast without a password, or protected differently by its access points, is
listed among the inconsistencies to review, and a channel or a protection that changes
and holds is told in the Journal. Under **Configuration → Agents**, each listener
says how well it hears the declared radios it is given (the levels of a Wi-Fi signal, from
the signal of each radio), which ones weakly, and the frames it hears and drops a minute.
It reads the analysis of the channels field by field too: a share that is no whole percentage, or a channel that does not exist on its band, is left out alone, and the highest of the three shares tells how busy a channel was.
What a client said it can do (`capabilities`) is shown on its record, as a fact of the device, read whether the client is heard now or not. Neither `listener_rssi` nor the signal of a radio is ever read as link quality. See the
[specification](../SPECIFICATION.md#sources-freshness-and-attachment).

## Listening plan

One card hears one channel at a time. While a declared BSSID has not been found, or its
beacons stopped where it was, the listener goes through every usable 2.4 and 5 GHz frequency;
otherwise it stays on the frequencies of the declared radios, one second each (`DWELL_MS`). A
sweep stays 250 ms at most on each frequency: it only looks for beacons. A BSSID a sweep did not find is looked for again after one minute, then twice as long after each sweep that misses it again, up to 30 minutes; every frequency keeps its whole time in a sweep, whatever is found meanwhile; and every frequency is swept
every six hours. With a radio to follow (see above) the listener stays on that radio instead,
and searches it once it falls silent. A 2.4 GHz beacon is also received one or two channels
away from its own: the listener goes by the channel the beacon announces. The listener
transmits nothing: monitor mode only receives.

A radio about to change channel (radar on its channel, a better one chosen) says where it
goes in its beacons until it does (Channel Switch Announcement, elements 37 and 60). The
listener also listens on the frequency a declared radio announces, for two minutes after the
last announcement, beside the frequency the radio is on: it hears the radio again as soon as
it has moved, instead of finding out by its silence. The announcement publishes nothing, and
it can only add a frequency to listen on: the one the radio is on stays in the plan until the
radio is heard elsewhere, so a forged announcement makes the listener leave nothing.

A radio sends most of its data frames as wide as its channel, and a card tuned on 20 MHz does
not decode those: the clients of a wide radio would be heard through their narrow frames only.
On the frequency of a declared radio the Docker service therefore tunes its card on the
channel that radio announces (40, 80 or 160 MHz; a 320 MHz radio is listened to on 160 MHz),
whose 20 MHz primary channel stays where beacons are heard. A width the card refuses on a
frequency is not asked there again, and the next narrower one is used, down to 20 MHz. A
sweep, and the 2.4 GHz band, use 20 MHz. `widths` in `info` says what is listened to. A card
of an older Wi-Fi generation than a radio does not decode the frames that radio sends in the
newer format, whatever the width: such clients are heard through the frames it can decode.

## Log

A listener keeps a log for the person who runs it. Whatever its level, a line carries no
address, no BSSID, no network name, no host or user name and no topic: counts, states, bands,
channels and error types only. A radio is named by its place in the slots (`1.3` is the third
BSSID of slot 1, in the order its `text` entity shows them), a client by a number that only
means something for the run in progress. The libraries a listener uses stay at `WARNING`
whatever its level: an MQTT library that logs each message writes its topic, and the topics
carry the addresses.

| Level | What it says |
| --- | --- |
| `ERROR` | The listener cannot do its work: the card, the capture, no usable frequency, the broker. |
| `WARNING` | It works, degraded: what is degraded, and what happens next. |
| `INFO` | Its life: the start, the card, the broker session, the lists received, each sweep, a radio found or on another channel, the radio it follows, each recovery, the stop, and a summary line at a steady interval. |
| `DEBUG` | Its decisions and their counts: each pass over the frequencies, why a sweep is due, the kernel filter, what happens to each client. |

A listener that offers it announces a `select` entity, `log_level`, whose command
(`log_level/set`, one of the four levels) changes the level while it runs. The level of its
settings applies again at the next start, when the listener publishes it on `log_level`: a
level raised for a diagnosis does not outlive it. Home Assistant writes that command when a
person chooses a level; Network Center neither reads nor writes this entity.

## What is never published

A beacon can announce anything and a card can write anything, so a listener publishes only
what this contract can name: a frame heard on a frequency outside the three bands says
nothing, a signal above 0 dBm is published as null, a network name longer than 32 bytes is
left out, and a channel that does not exist on the band heard is replaced by the channel of
the frequency. These bounds keep a malformed frame from breaking a reader; they prove nothing
about who sent it. Anyone within radio range can send a beacon that carries a declared BSSID,
and what such a beacon announces (a channel of the band, a protection, a load) is read like
any other: a listener reports what is on the air, and identifies no sender.
