# Adding a connector

[Development guide](development.md) · [Network source contract](network-sources.md) · [Supported integrations](../README.md#supported-integrations)

This guide explains how to make Network Center understand a new source of network evidence: an
Internet box or modem, a router or access point, a supervision tool, an Internet performance
test, or a discovery source. Read [SPECIFICATION.md](../SPECIFICATION.md), "Sources, freshness
and attachment", first: it states what each kind of evidence may and may not prove.

## What a connector is here

Network Center never talks to network equipment and never stores credentials. Another Home
Assistant integration owns the session with the box, the router or the supervision server;
Network Center reads the entities and registry records that integration creates. The only
traffic Network Center sends itself is one ICMP probe to a configured host during an on-demand
check, the DNS and TLS check documented in the specification and, each only when an
administrator turns it on: the address sweep (one empty datagram to each address of the private
networks Home Assistant is directly attached to, so that the host resolves it), reverse DNS
(one question to the private name server the network gave the host) and the identification
probes (one mDNS, NetBIOS or read-only SNMP question to a known device). A Wi-Fi listener is
not a connector in this sense: it is a separate device that only listens and follows its own
[contract](listener-contract.md).

Support for a source is therefore one of three things, from the cheapest to the most involved:

| Level | When it is enough | What changes in the repository |
| --- | --- | --- |
| A. Nothing to write | The integration follows the conventions below | README catalogues (English and French) only |
| B. One connector file | It writes something under another name, or in words of its own | One file in `connectors/`, one line in the list, one example in the tests, the catalogues |
| C. Native reader | The evidence exists only on the Home Assistant host (system D-Bus, ARP table, DHCP cache) | A read-only reader that produces reports, a source switch, tests, documentation |

Start at level A and stop as soon as the evidence reads correctly. Never add a level C reader for
something another integration could expose.

## Level A: check the roles

Each role below is bound by the administrator in the configuration, so any integration whose
entities match it works without code. Freshness is judged on `last_reported`. A restored,
`unknown` or `unavailable` state is the absence of evidence, never proof of absence.

| Role | Where it is bound | What the entity must provide |
| --- | --- | --- |
| Internet connectivity | Network sources → Internet access (WAN) | A `binary_sensor` with device class `connectivity`, `on` or `off`. Allowed age 300 s by default. An optional `link_type` attribute names the access type (for example `ftth`). |
| Download and upload | Same form | A `sensor` with a data-rate unit; it is converted to Mbit/s. Allowed age 7,200 s by default. The panel names them Traffic ↓ and Traffic ↑: bind the traffic through the gateway, or the result of the last speed test, and never a cumulative counter of bytes. |
| Latency | Same form | A `sensor` with a duration unit; it is converted to ms. The quality report treats a reading of 5,000 ms or more as a failed measurement, which is what a speed test that times out reports. |
| Line measurements | Same form, up to 16 entities | Any entity; it is shown as published, for example the received optical power. |
| Host reachability | Equipment editor → presence source | A `binary_sensor` with device class `connectivity` (`on` or `off`), or a Ping entity, or an Uptime Kuma monitor used as reachability, or an entity of an MQTT device (recent message: connected; unavailable through its last will: disconnected). |
| Application service | Equipment editor → service monitors | An Uptime Kuma status sensor (`enum`: `up`, `down`, `pending`, `maintenance`). A failed service never makes the host offline. |
| Client presence | Equipment editor → router tracker | A `device_tracker` that follows a connection (`source_type: router`), `home` when present. Home Assistant defines its `ip`, `mac` and `host_name` attributes. |
| Link, band and network name of a client | Read from the same tracker | The attributes most integrations use: `connection` or `connection_type` (`wired`, `ethernet`, `lan`, `wifi`, `wireless`, `wlan`…), `band` or `frequency_band` (`2.4G`, `5 GHz`, `6g`…), `ssid`. |
| Signal of a client | Read from the same tracker | `signal`, `rssi` or `signal_strength`, in dBm. |
| Serving radio | Equipment editor → BSSID entity | A text sensor whose state is the unicast BSSID of the serving radio, mapped to a configured access point radio. It may publish only when the radio changes: its value holds while the entity is available. |
| Interface address | Read from an MQTT device's sensors | A sensor named as the device's own MAC address (“MAC address”, “WiFi MAC”), whose state is a unicast MAC. A bare “MAC” is not read: bridges publish the addresses of the radio devices they read. |
| Power and traffic | Equipment editor → measurements | A power `sensor` (W) or a data-rate `sensor`; a switch that powers the device. |

Device registry entries that carry MAC connections feed the inventory automatically.

Prefer the entities the integration enables by default; variants it disables, such as rates
without counter rollover handling, are for diagnosis.

If every role you need fits, add the integration to the right table of the
[README catalogue](../README.md#supported-integrations) and of its
[French version](fr/README.md), grouped by use case and in alphabetical order. Describe what Network Center actually
consumes, what it tells the user and the setup link, as the existing rows do.

## Level B: write the connector

A connector is one file that says where an integration departs from the conventions, and nothing
else: a field left out means "like the others". It holds no logic, reads no state (but for the
channel of a [home radio](#a-home-radio)) and imports
only [`connectors/base.py`](../custom_components/ha_network_center/connectors/base.py), which
defines every field. The code that reads trackers, monitors and measurements asks it, and names
no integration itself.

```python
"""FRITZ!Box Tools: the box or the repeater that serves each client, by its name in the FRITZ! mesh."""

from .base import ByName, Connector, Tracker

CONNECTOR = Connector(
    domain="fritz",
    name="FRITZ!Box Tools",
    # The medium ("LAN" or "WLAN") and the network name are written in the common words.
    tracker=Tracker(access_point=ByName("connected_to")),
)
```

`domain` and `name` are those of the integration in Home Assistant. The other fields:

| Field | What it says | Example |
| --- | --- | --- |
| `tracker.link` | The attribute that says how a client is connected, and what its own words mean (`WIRED`, `WIFI` or a band in GHz) | `Words("connection", {"host": WIFI, "iot": WIFI})` for TP-Link Router |
| `tracker.band` | The attribute that says the band, and its own words | `Words("radio", {"ng": 2.4, "na": 5, "6e": 6})` for UniFi Network |
| `tracker.network` | The attribute that names the Wi-Fi network, when it is not `ssid` | `"essid"` |
| `tracker.access_point` | What designates the access point of a client: an attribute that gives its name or its MAC address, or the device Home Assistant says the client is connected through (see [the contract](#the-contract-of-an-access-point)) | `ByName("connected_to")`, `ByMac("ap_mac")`, `ByDevice()` for Orange Livebox |
| `tracker.partial_without` | The attribute whose absence marks an incomplete report of a Wi-Fi client: what was said before is kept | `"ap_name"` |
| `tracker.infrastructure` | How a tracker says that it follows a router or an access point, not a client: by an attribute of its own, or by lacking those every client has | `Infrastructure("is_main_router")`, `Infrastructure(client_marks=frozenset({"oui", "name"}))` |
| `tracker.rates` | The negotiated rates of a client, and what turns them into Mbit/s | `Rates(down="tx_rate", up="rx_rate", to_mbps=0.001)` |
| `tracker.scan` | It scans the network from the Home Assistant host instead of reading the client list of a router | Nmap Tracker |
| `presence` | What its presence entity is, when a record says it by a word of its own | Ping, Uptime Kuma |
| `monitor` | How to read the monitors of a supervision tool: the translation keys of their sensors and the meaning of their states | Uptime Kuma |
| `measures` | The device classes of the sensors that describe the Internet access, or that measure one equipment | UPnP/IGD, Glances, Network UPS Tools |
| `radio` | Another 2.4 GHz radio of the home, Zigbee or Thread, and how to read the channels of its networks (see [A home radio](#a-home-radio)) | Zigbee Home Automation, Thread, Zigbee2MQTT |
| `reservations` | Where the integration lists the addresses the router keeps for given devices (see [The reservations of a router](#the-reservations-of-a-router)) | `ReservationList("dhcp_reservations", "reservations", name="hostname")` for TP-Link Router |
| `advice` | The option of the integration to turn on when none of its Wi-Fi clients names its access point, with its label by language | TP-Link Router |

An access point found by its name is looked for among the **Access point name reported by the
router** of the records, then among their own names; one found by its MAC address, or by the one of
the device a client is connected through, among the addresses and the declared BSSIDs of the
records. Both are looked for below the router that reports the client only.

What a connector says of an attribute is read first, and what that attribute leaves out is read
in the common ones. A bare number says nothing of a connection (`"5"` may be a count or a port),
and what stands for the absence of a network (`unknown`, `off`, `<unknown ssid>`) names none.

### The contract of an access point

Naming the access point that serves each client takes two facts from an integration:

1. **What designates it**: in the tracker of the client, a name (`ByName`) or a MAC address
   (`ByMac`); or, for an integration that keeps it current, Home Assistant's own field **Connected
   via** on the device of the client (`ByDevice`). This is the one line of the connector.
2. **Which MAC address goes by that name.** Nothing to write: Home Assistant defines where every
   integration says it, and Network Center reads it there
   ([`names_by_mac`](../custom_components/ha_network_center/sources/registry.py)): the name and
   the network connections of the devices it registers, and the `host_name` and `mac` of its
   trackers, enabled ones only.

An integration that gives both never makes the administrator answer anything: the record that
carries the address is recognised whatever its own name is, and the clients place themselves.
One that gives the name alone works too, once: the administrator is asked which record it is
(**Administration → To do → Access point to identify**), one question for all its clients, and the
record keeps the name beside its own. A router may give an access point several names, as TP-Link
Router does for clients that left: the record keeps each of them. The panel shows what the router
writes and the name of its record; no screen, no text and no other module knows a brand.

`ByDevice` is no default, on purpose. Most integrations write in **Connected via** the router that
lists the client, once and for all: ASUSRouter names its access point there for every device of
the network, whichever one serves it. Use it only after reading in the source of the integration
that the field is written again when a client moves. The router itself, the device at the top of
the chain, designates nothing: an integration names it too while it knows no better.

A medium is never declared from a tracker. A router says "wired" of every client that comes
through one of its ports, the Wi-Fi clients of an access point outside its mesh included: it stays
a reading, which a radio that hears the client corrects.

`knows` in [`tests/connectors/examples.py`](../tests/connectors/examples.py) holds how an
integration tells the second fact, and a check of `test_connectors.py` holds the contract.

### The reservations of a router

Some integrations give the addresses their router keeps for given devices, in an attribute of a
sensor. `ReservationList(sensor, attribute, mac, ip, name, enabled)` says where: the translation key
of that sensor, the attribute that holds the list, and the keys of one item (`mac`, `ip`, `name` and
`enabled` unless said otherwise). The address plan then compares that list with the equipment, and
nothing has to be declared. The sensor is found by its translation key among the entities of the
integration, never by its name; the router is the configured one of the same Home Assistant device,
else the only router behind that integration entry. An item is read alone: one that is turned off, or
without a MAC address or a private IPv4 address, is left out. `RESERVATIONS` in
[`tests/connectors/examples.py`](../tests/connectors/examples.py) holds one invented list for each
connector that has one.

An integration that gives its reservations another way (a service, an entity each) needs a field of
its own in `base.py`, that answers the same list.

### A home radio

Zigbee and Thread share 2.4 GHz with the Wi-Fi, so the Wi-Fi advice counts with their channels. No
entity gives them. A connector says how to read them with `HomeRadio(label, read_channels, follows,
through)`: the name the panel shows, a coroutine that answers from what Home Assistant already
holds, whether its devices follow a change of channel by themselves, and the integration that has to run when it is not the
connector's own (`mqtt` for Zigbee2MQTT). The coroutine gives one `HomeReading` per network:

| Field | What it says |
| --- | --- |
| `channel` | The channel of the network, 11 to 26; none for a network that is there and whose channel cannot be read now: the caller then goes by the last one read. A network that is not there any more is left out |
| `name` | Which one it is, when its integration runs several |
| `shared_radio` | Its radio runs the other protocol too, as Home Assistant says it: both then change channel together. Two networks on one channel prove nothing of the kind |
| `allowed` | The channels the network itself allows, when something says it; left out when nothing does, which never makes a channel eligible |
| `silent` | Its bridge, its border router or what stands before it does not answer now: nobody is asked to change its channel |

Three rules hold:

- it asks nothing of the radio and writes nothing;
- it keeps these fields and nothing else: the settings of these networks hold their keys;
- it may raise while its integration is not ready. The caller logs the type of the error and goes
  on without that network; what was read serves for ten minutes.

An integration it imports is imported inside the coroutine and named in `after_dependencies` in the
manifest: Home Assistant then installs its libraries for everyone and starts it before Network
Center. That suits a light one, like Thread. For a heavy one, look for what it offers the others: ZHA
has a platform that answers its channel and whether its radio is shared, and nothing else, loaded from the integration that runs, so a
home without Zigbee installs nothing and waits for nothing.

[`tests/connectors/test_home_radios.py`](../tests/connectors/test_home_radios.py) holds the checks.

### Steps

1. Read the source of the integration, at the version people install, and note the attributes it
   really writes: a documentation page is not enough. Check a real tracker in **Developer tools →
   States** when you can.
2. Compare with level A. What already fits is left out of the file. If nothing remains, stop: the
   integration needs no connector.
3. Create `connectors/<domain>.py` from the example above, and add the module to the list in
   [`connectors/__init__.py`](../custom_components/ha_network_center/connectors/__init__.py). The
   list is written by hand because reading the folder would block Home Assistant.
4. If it reads trackers, add its row to
   [`tests/connectors/examples.py`](../tests/connectors/examples.py): the attributes of an
   invented client on Wi-Fi and of one on a cable, what the first one means and, when the
   connector says so, an incomplete report, the tracker of an equipment and how the
   integration knows its access points. The checks of
   `test_connectors.py` then run on it as on the others: the client read whole, one on a cable
   without a band or an access point, an absent, an unavailable and an old report that say
   nothing, the access point looked for below its router only, the source turned off.
5. Add the integration to both README catalogues; a test holds that every connector is in them.

A connector has no translation: its name and the label of its option come from the integration
itself. When the format cannot say what an integration does, extend `base.py` with a field that
another integration could use, and its test in `FormatTests`; never test a domain elsewhere in the
code, which `CatalogueTests` refuses.

### Rules for the reading

- Report what the source observed, nothing more. A router that reports a client is not its
  immediate parent; a shared SSID identifies neither an access point nor a band; a lease or a
  cached neighbour does not prove presence.
- A word nobody knows says nothing: it is never guessed.
- Keep the configured topology authoritative; observed, estimated and declared attachments stay
  distinct.
- Keep units: the rates of a connector are turned into Mbit/s, other measurements are converted
  with Home Assistant's converters, and signal bars never become dBm.
- A negotiated link speed or a line capacity is not traffic.
- Never start a speed test or any action on the equipment.
- Logs carry allowlisted counts and classifications only: no device names, entity or registry
  identifiers, IP or MAC addresses, credentials or raw exceptions. Use parameterised logging at
  the levels given in [AGENTS.md](../AGENTS.md).

Then run the checks of the [development guide](development.md#development-checks).

## Level C: native reader

A native reader is justified only for data that Home Assistant Core already has locally and no
integration exposes, as with NetworkManager, the ARP table and the DHCP cache. It reads; it
never configures. It produces reports as defined in the
[network source contract](network-sources.md) and `model/network_evidence.py`: one capability for one
scope, collection timestamps that only increase, complete or partial coverage, and facts that
expire on their own. Add its key to `NATIVE` in `sources/provider_settings.py` so the administrator can
turn it off, and document it under "Native discovery" in both README catalogues.

## By kind of source

### Internet box or modem

Usually level A or B. Bind connectivity, throughput, latency and line entities. If the box
publishes its access type or line state in an attribute, read it in `sources/wan.py`. A box that is also
the router usually provides client trackers too: treat that part as a router. The box's WAN
interface can appear as a client of an upstream network; it does not make the box a client.
An unavailable performance reading never means the Internet is down.

Find which device sits at the Internet edge before binding its connectivity. A router behind
another box reports its own WAN as connected as soon as it reaches that box: its WAN status
proves that link only. An external address of `0.0.0.0` or a private address is the sign. Bind
the Internet connectivity to the edge device and, if useful, the router's traffic rates.

Worked example: the [UPnP/IGD](https://www.home-assistant.io/integrations/upnp/) support was
added by following this guide. Its rates already worked at level A; its
connector only says, with `measures=Measures(internet=…)`, that its WAN status is Internet evidence
rather than the reachability of a device.

### Router, access point or mesh

Level A when its trackers use the common words, level B when they name the access point of a client:
most integrations do it under a name of their own. The access point is found by name or by MAC
address, never by IP. When the integration needs an option to report it, give the option in `advice`:
the panel then says which one to turn on, as for TP-Link EasyMesh. Add a row to the adapter profiles of the [network source contract](network-sources.md).

### Supervision tool

Usually level A or B. Decide per monitor whether it proves host reachability or the health of
one application, and keep the second from ever opening an outage of the host. Several service
monitors may belong to one device. Map pending and maintenance states to "no evidence".

Most of what a host or UPS supervisor publishes (processor load, disk space, battery charge,
runtime) says nothing about the network: leave it out. Keep the readings that fit a role of
level A, and list the device classes that do in `measures`, so that **Network
sources** names the integration and says what it can measure before anything is bound.

A supervisor that registers a device for each host gives its own name as the manufacturer. Nothing is to be added for
it: a manufacturer that is the name of an integration whose manifest declares a `service` is not taken for a maker.

Worked example: [Glances](https://www.home-assistant.io/integrations/glances/) and
[Network UPS Tools](https://www.home-assistant.io/integrations/nut/) were walked through this
guide. Level A already fitted: a Glances interface rate (`data_rate`, Mbit/s) is the traffic of
a server's link, and a UPS output real power (`power`, W) the power of the equipment it feeds.
Glances lists every interface, container bridges and virtual pairs included, and an unused one
reads 0: bind the physical interface that faces the parent. A UPS that only reports its load in
percent has no power to bind; its percentage is never converted with a nominal rating. Their
connectors only list these device classes in `measures`. Neither proves reachability: a UPS on battery or a host's load is not
an outage.

### Internet performance test

Level A when the sensors carry standard units. Bind them as download, upload and latency. Network
Center reads the last result; it never triggers a test.

### Discovery source

Registry devices with MAC connections and the trackers that follow a connection already feed the
inventory. A connector is needed only when a tracker can follow the router or an access point itself
(`tracker.infrastructure`), or when the integration scans the network (`tracker.scan`).
Advertised services and device types enrich a device; they never create one.

## Checklist for the change

- [ ] Level chosen and justified in the pull request, with the version of the integration read.
- [ ] Level B: one file in `connectors/`, its line in the list and its row in
      `tests/connectors/examples.py`, with synthetic values.
- [ ] English and French README catalogues updated in the same change, with setup links.
- [ ] Adapter profile row in the [network source contract](network-sources.md) for a router,
      access point or box.
- [ ] Specification updated when the change alters what a kind of evidence may prove.
- [ ] Logs checked for redaction on the new path.
