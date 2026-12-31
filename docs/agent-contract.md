# Agent contract

An agent is a small service placed on a network. It sees that network for Network Center: who is
there, the names devices announce, whether an equipment answers, and what the Wi-Fi carries. This
page describes every message the two exchange. The service of this repository
([agent/](../agent/README.md)) follows it; any program that does is read the same way. The JSON
messages are described by [agent.schema.json](../agent/agent.schema.json), and the tests check the
examples of this page against that schema and against what Network Center reads of them.

Contract version: **1** (the `contract` field of `info`). A later version adds fields and
functions; a field never changes meaning within a version. Each side ignores what it does not
know, so an agent and an integration of different releases work together.

## Identity

An agent is named by the MAC address of the interface that carries the network of its host,
written as 12 lowercase hexadecimal digits (`<id>`). Addresses inside messages are lowercase and
colon-separated (`02:00:5e:00:aa:01`).

## Messages

A message is a topic and a payload. The topics are the same whether the agent speaks
[through a broker](#through-a-broker) or [straight to Network Center](#straight-to-network-center).
They lie under `ha_network_center/agent/<id>/`.

| Topic | Said by | Payload |
| --- | --- | --- |
| `status` | the agent | `online`, or `offline`: its last will, and its last message when it stops. |
| `info` | the agent | Who it is, its networks, and where each function stands (JSON, see [What it says of itself](#what-it-says-of-itself)). |
| `config` | the agent | What it is asked, as it applies it (JSON, see [What it is asked](#what-it-is-asked)). |
| `found/<function>` | the agent | What a function found, whole each time (JSON, see [What it found](#what-it-found)). Empty for a function that is off. |
| `config/set` | Network Center | What the agent is asked from now on: it replaces the whole of `config`. |
| `check/set` | Network Center | The name of a function: look again now whether the host allows it. |
| `forget/set` | Network Center | Devices to erase: a JSON list of 1 to 256 MAC addresses. One that is still there is found again. |

An order that does not follow its form is refused whole, and what holds stays. The agent answers
`config/set` with `config`, always, so that Network Center knows what is applied. An order is at
most 16,384 characters long.

Nothing in these messages asks the agent to change an equipment, and no order names an address
outside the agent's own networks that it would obey: it only asks the private networks its host is
directly attached to.

## What it is asked

<!-- example: config -->
```json
{"functions": ["mdns", "ping", "sweep"], "followed": ["192.168.7.20", "192.168.7.31"], "settings": {"log_level": "DEBUG", "ping_every": 30}}
```

| Field | Meaning |
| --- | --- |
| `functions` | The functions to run. One that is not named is off. |
| `followed` | The private IPv4 addresses whose presence `ping` follows, 64 at most. |
| `settings` | How the agent works (see [Settings](#settings)); left out when nothing is decided. |

An agent runs nothing until it is asked. It takes back what it was asked when it starts, from what
was [kept](#what-is-kept), so that it goes on while Home Assistant is away.

### Settings

An agent names in `info` the settings it knows, each with the value it has of its own (from its
environment, else the usual one). Network Center asks only for those, and only for those somebody
decided: a setting that is not asked takes the agent's own value back. A change applies at once,
without losing what was found; a wait under way ends when the new rhythm says.

| Setting | Value | Usual | What it changes |
| --- | --- | --- | --- |
| `log_level` | `ERROR`, `WARNING`, `INFO` or `DEBUG` | `INFO` | What the agent writes in its own log, never here. |
| `sweep_every` | seconds, 60 to 3,600 | 300 | How often `sweep` asks every address. |
| `ping_every` | seconds, 30 to 120 | 60 | How often `ping` asks each address followed. |
| `ask_every` | seconds, 3,600 to 2,592,000 | 86,400 | How often `mdns`, `upnp` and `names` ask again. |
| `wifi_dwell_ms` | milliseconds, 120 to 5,000 | 1,000 | How long `wifi` stays on each channel of the declared radios. |
| `wifi_away_after` | seconds, 30 to 86,400 | 900 | How long a Wi-Fi client is not heard before it is away. |

A value outside these bounds refuses the whole order. The broker or the key, the port and the Wi-Fi
card are no settings: the agent needs them before it can be asked anything.

## Functions

The rhythms below are the usual ones: [settings](#settings) change them.

| Key | What it does | What it sends |
| --- | --- | --- |
| `sweep` | Who is on the networks, with IP and MAC addresses | One empty UDP packet per address, every 5 minutes, 510 addresses at most |
| `dhcp` | The devices that ask for an address, with the name they give | Nothing |
| `mdns` | The names and services devices announce (Bonjour) | One question a day, sent twice, and one empty UDP packet to a device heard at an address the host does not know, for its MAC address |
| `upnp` | The devices that announce themselves (SSDP), with their maker and model | One question a day, sent twice; the page of each device that announced it, read at its own address only; the same empty packet |
| `names` | What a device answers when asked who it is: NetBIOS, SNMP, reverse DNS | One question of each kind per device and per day, and one empty UDP packet per address, once a day, on networks of 510 addresses at most, to know who is there |
| `ping` | Whether the addresses followed answer | One ping a minute per address, up to three when one is not answered |
| `wifi` | Runs the Wi-Fi listener of [the listener contract](listener-contract.md) | Nothing |

## What it says of itself

<!-- example: info -->
```json
{
  "contract": 1,
  "version": "2026.12.4.11",
  "name": "Office agent",
  "clock": 1767002435,
  "encrypted": true,
  "settings": {"log_level": "INFO", "sweep_every": 300, "ping_every": 60, "ask_every": 86400, "wifi_dwell_ms": 1000, "wifi_away_after": 900},
  "networks": [{
    "interface": "eth0",
    "mac": "02:00:5e:00:aa:01",
    "network": "192.168.7.0/24",
    "address": "192.168.7.9",
    "router": "192.168.7.1",
    "router_mac": "02:00:5e:00:aa:fe"
  }],
  "functions": {
    "dhcp": {"state": "unavailable", "reason": "no_rights", "count": 0},
    "mdns": {"state": "on", "every": 86400, "at": 1767001000, "count": 12},
    "names": {"state": "off", "every": 86400, "count": 0},
    "ping": {"state": "on", "every": 60, "count": 2, "answering": 1, "outside": 1},
    "sweep": {"state": "on", "every": 300, "at": 1767002400, "count": 31},
    "upnp": {"state": "starting", "every": 86400, "count": 0},
    "wifi": {"state": "on", "interface": "wlan0", "listener": "02005e00ff01"}
  }
}
```

| Field | Meaning |
| --- | --- |
| `contract` | The version of this contract. |
| `version` | The version of the agent. Network Center compares it with its own. |
| `name` | The name an administrator gave the agent, else that of its host. |
| `clock` | The time of the agent when it writes this message, in seconds since the epoch. Network Center reads by it the times of an agent whose machine is not on time; it is no news by itself. |
| `encrypted` | Whether what the agent sends is encrypted up to the broker, or up to Network Center. |
| `settings` | The [settings](#settings) the agent knows, each with the value it has of its own. An agent without this field cannot be set. |
| `networks` | The private IPv4 networks the host is directly attached to, 8 at most: `interface`, `network` (CIDR) and `address`, then `mac`, `router` and `router_mac`, null when the agent does not know them. They are read again every fifteen seconds: every function but `wifi` starts again when an address, an interface or a router changes. A network is known by its range and by its router: an agent whose host left one takes back what it found there (its `found/<function>` messages) before it tells the new one, since two networks often use the same addresses. |
| `functions` | Where each function stands. |

A function says its `state` (`off`, `starting`, `on`, or `unavailable` when this host does not
allow it) and, when it is unavailable, its `reason`:

| Reason | Meaning |
| --- | --- |
| `no_network` | The agent sees no private network. |
| `too_large` | The networks together hold more than 510 addresses. |
| `no_rights` | The container lacks a right (`NET_RAW`, or `NET_ADMIN` for the Wi-Fi). |
| `no_card` | No Wi-Fi card is declared. |
| `missing`, `not_wifi` | The interface does not exist, or is no Wi-Fi card. |
| `in_use` | The card carries the network of the agent. |
| `blocked_hard`, `blocked_soft` | The radio is off, by a switch of the machine or by its system. |
| `no_monitor` | The driver of the card has no monitor mode. |
| `refused` | The card or the system refused what the function needs. |
| `failed` | Anything else. A reason Network Center does not know reads as this one. |

An agent says whether a function is possible even while it is off, so that nothing impossible is
offered. It looks again by itself, 30 seconds later then less and less often, up to an hour.

The figures a function gives of itself, each optional: `every`, how often it works, in seconds;
`at`, when it last did (for `mdns` and `upnp`, when it last finished asking: a `count` of 0 then means
that nobody was heard); `count`, the devices it found, or the addresses it follows; `answering`,
those that answer the ping; `outside`, the addresses followed that lie on none of its networks.
`wifi` also gives its `interface` and the identifier of its `listener`.

## What it found

`sweep`, `dhcp`, `mdns`, `upnp`, `names` and `ping` each say every device they know, 512 at most.
A device has at least an address and a time.

<!-- example: found/sweep -->
```json
{"devices": [{"ip": "192.168.7.20", "mac": "02:00:5e:00:aa:20", "at": 1767002400}]}
```

<!-- example: found/dhcp -->
```json
{"devices": [{"ip": "192.168.7.31", "mac": "02:00:5e:00:aa:31", "hostname": "tablet", "vendor": "synthetic-dhcp-1.0", "at": 1767002390}]}
```

<!-- example: found/mdns -->
```json
{"devices": [{"ip": "192.168.7.40", "mac": "02:00:5e:00:aa:40", "name": "Printer", "model": "Synthetic P100", "services": ["_ipp._tcp · 631"], "at": 1767002100}]}
```

<!-- example: found/upnp -->
```json
{"devices": [{"ip": "192.168.7.50", "mac": "02:00:5e:00:aa:50", "type": "MediaRenderer", "name": "Television", "manufacturer": "Synthetic", "model": "TV-1", "at": 1767001800}]}
```

<!-- example: found/names -->
```json
{"devices": [{"ip": "192.168.7.20", "mac": "02:00:5e:00:aa:20", "netbios": "NAS", "dns": "nas", "snmp": "nas", "description": "Synthetic storage 1.0", "at": 1767000000}]}
```

<!-- example: found/ping -->
```json
{"devices": [{"ip": "192.168.7.20", "alive": true, "ms": 1.4, "at": 1767002430}, {"ip": "192.168.7.31", "alive": false, "at": 1767002431}]}
```

| Field | Said by | Meaning |
| --- | --- | --- |
| `ip`, `mac` | all | The addresses of the device. The `mac` is left out while the agent does not know it. |
| `at` | all | When the device was last seen, in seconds since the epoch. For `ping`, when it was asked. |
| `hostname`, `vendor` | `dhcp` | The name and the class the device gives when it asks for an address. |
| `name`, `model`, `manufacturer`, `services` | `mdns` | What the device announces; a service is written `_ipp._tcp · 631`, 24 at most. |
| `type`, `name`, `manufacturer`, `model` | `upnp` | What its description page declares. |
| `netbios`, `dns`, `snmp`, `description`, `manufacturer`, `model` | `names` | The name each question obtained, then what SNMP declares. |
| `alive`, `ms` | `ping` | Whether the address answered, and in how many milliseconds. |

The address a device asks for is not always the one it gets: `dhcp` gives an `ip` only for a
device that takes one, on a network of the agent. Several devices of one `mac` in `sweep` are one
machine with several addresses. An address that did not leave the agent (its own network is down)
is left out of `ping`: that says nothing of the equipment.

An address changes hands, and a device is known by its `mac`: what `mdns` hears at an address is
kept once the host says who holds that address now, so that what a newcomer announces at an address
another device left is told under its own `mac`, with nothing of the former one. What is heard at
an address where nobody answers, while a device is known there by its `mac`, is left aside.

The `model` and the `type` are those of the device itself. Left out: the Wi-Fi button service of an
access point (`WFADevice`), whose maker alone is told, the icon a file server borrows from a Mac, and
the accessories a bridge offers to Apple Home. A device with several UPnP descriptions is told by one
of them, the same whatever the order they are read in: one that gives a model first, then the one of
the router itself, then the first by its address.

Several programs may announce one device over mDNS, each with a model of its own and some under a
host name of their own. All that was announced at its address is read together, in one order (by kind
of service, then by name), so that the device does not change its model or its name each time another
program speaks. The host name that names it best is told: not the one of an Apple Home accessory it
offers, nor a serial number or a UUID, when it has another. A description or an announcement is kept
until the device was asked twice without giving it again.

A text is one line of 160 characters at most, without what cannot be printed. A device is kept for
seven days after it was last seen. The times alone are told again every five minutes at most: a
device that says nothing new is no news.

## What Network Center reads of it

An agent is a program on another machine: nothing it writes is taken as it is. A message is at most
2 MiB. One that cannot be read is set aside whole; a device, a network or a fact that does not
follow this page is left out alone; a time that cannot be one (before the epoch, or more than a day
ahead of Home Assistant's own clock) is none. When the `clock` of an agent that is there differs
from Home Assistant's by a minute or more, its times are read with that difference. Only private addresses are read (RFC 1918).

What an agent finds joins the inventory like any other reading, without an entity per device. A
device an agent finds on a network that is not Home Assistant's is on that network: its addresses
are never confused with the same ones here. Named on several networks, a device is on the one where
it was seen last. `ping` is the host reachability of the equipment chosen
for it. A device of `sweep` is away once two sweeps no longer found it, whatever their rhythm.

## Through a broker

The agent publishes on the MQTT broker Home Assistant uses, with QoS 1. Everything it says is
retained; an empty payload takes back what was said, and nothing stays of a function that is off.
Orders are not retained. `offline` is the last will of the session. A message the broker did not
acknowledge while the session stays open is published again a few seconds later, whether or not
anything else changed meanwhile.

The agent opens the connection. Give it an account limited to its own topics
([the broker account](../agent/README.md#the-broker-account)).

## Straight to Network Center

For an agent on another network, that no broker reaches, or to use none. Network Center opens the
connection and the agent waits for it, on TCP port 28473 unless told otherwise.

**One key, and nothing in clear.** The two share a key of 256 random bits, which Network Center
makes and shows once, written as 43 characters (base64url, without padding). The connection is
TLS 1.3 (RFC 8446) with that key as external pre-shared key and an ephemeral key exchange: each end
proves to the other that it holds the key during the handshake, and there is no certificate to make,
to renew or to accept. A caller without the key gets no byte of the agent. The identity the caller
names says nothing.

**Who is answered.** The agent drops, before the handshake, a caller whose address the Internet can
reach: private networks (RFC 1918), overlay networks (100.64.0.0/10) and the machine itself are
answered. After a handshake that failed, the next one of that address waits one second, then twice
as long each time, up to ten. A few callers prove themselves at a time, three from one address and eight in all: beyond
eight, the next ones wait where the kernel keeps them and are taken as soon as there is room, rather
than dropped, which a caller with the key would read as its key being refused. One session at a
time: while one holds, another caller with the key is answered HTTP 409.

**A session** is one WebSocket on the path `/`. Each text frame is one message: the topic, a line
feed, then the payload. Both ends check that it is alive every 20 seconds.

```text
ha_network_center/agent/02005e00aa01/config/set
{"functions":["sweep"],"followed":[]}
```

1. Network Center speaks first, within ten seconds, with one frame named `kept` (below).
2. The agent says `config`, `info`, and what each function found.
3. The agent says `status` with `online`: Network Center then knows everything.
4. Each side says what is new until the session ends. An order that comes while 64 others wait ends
   the session.

Network Center calls again when a session ends, after one second, then twice as long each time, up
to a minute. A key is refused as soon as the handshake fails; the agent keeps running whatever the
callers do.

**The Wi-Fi listener** of the agent speaks through the same session, with the topics and the
payloads of [its own contract](listener-contract.md), `status` included. Its discovery messages are
not sent, and Home Assistant holds no entity of it: Network Center reads it directly.

### What is kept

A broker keeps the last message of each topic, and gives it back to an agent that starts. In a
direct session Network Center does: the first frame is the word `kept`, a line feed, then a JSON
object of what the agent must take back, each topic with its payload.

<!-- example: kept -->
```json
{
  "ha_network_center/agent/02005e00aa01/config": "{\"functions\":[\"sweep\"],\"followed\":[]}",
  "ha_network_center/listener/02005e00ff01/bssids/1": "02005e000001"
}
```

It holds what the agent was asked, and what its Wi-Fi listener remembers from one session to the
next. Nothing it holds is an order: an agent asked to run nothing takes back nothing.
