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

A connector is therefore one of three things, from the cheapest to the most involved:

| Level | When it is enough | What changes in the repository |
| --- | --- | --- |
| A. Documented binding | The integration's entities already fit a role below | README catalogues (English and French) only |
| B. Recognised integration | Its entities need a specific reading: an attribute, a state vocabulary, a tracker that does not declare `source_type: router` | A few lines in the interpreting module, the source catalogue, tests, catalogues, translations |
| C. Native reader | The evidence exists only on the Home Assistant host (system D-Bus, ARP table, DHCP cache) | A read-only reader that produces reports, a source switch, tests, documentation |

Start at level A and stop as soon as the evidence reads correctly. Never add a level C reader for
something another integration could expose.

## Level A: check the roles

Each role below is bound by the administrator in the configuration, so any integration whose
entities match it works without code. Freshness is judged on `last_reported`. A restored,
`unknown` or `unavailable` state is the absence of evidence, never proof of absence.

| Role | Where it is bound | What the entity must provide |
| --- | --- | --- |
| Internet connectivity | Network sources → Internet connection (WAN) | A `binary_sensor` with device class `connectivity`, `on` or `off`. Allowed age 300 s by default. An optional `link_type` attribute names the access type (for example `ftth`). |
| Download and upload | Same form | A `sensor` with a data-rate unit; it is converted to Mbit/s. Allowed age 7,200 s by default. The panel names them Traffic ↓ and Traffic ↑: bind the traffic through the gateway, or the result of the last speed test, and never a cumulative counter of bytes. |
| Latency | Same form | A `sensor` with a duration unit; it is converted to ms. The quality report treats a reading of 5,000 ms or more as a failed measurement, which is what a speed test that times out reports. |
| Line measurements | Same form, up to 16 entities | Any entity; it is shown as published, for example the received optical power. |
| Host reachability | Equipment editor → presence source | A `binary_sensor` with device class `connectivity` (`on` or `off`), or a Ping entity, or an Uptime Kuma monitor used as reachability, or an entity of an MQTT device (recent message: connected; unavailable through its last will: disconnected). |
| Application service | Equipment editor → service monitors | An Uptime Kuma status sensor (`enum`: `up`, `down`, `pending`, `maintenance`). A failed service never makes the host offline. |
| Client presence | Equipment editor → router tracker | A `device_tracker` with `source_type: router`, `home` when present. |
| Radio band | Read from the same tracker | An attribute `band`, `frequency_band` or `connection_type` such as `2.4G`, `5G`, `6G`; `connection: wired` means no band. |
| Serving radio | Equipment editor → BSSID entity | A text sensor whose state is the unicast BSSID of the serving radio, mapped to a configured access point radio. It may publish only when the radio changes: its value holds while the entity is available. |
| Interface address | Read from an MQTT device's sensors | A sensor named as the device's own MAC address (“MAC address”, “WiFi MAC”), whose state is a unicast MAC. A bare “MAC” is not read: bridges publish the addresses of the radio devices they read. |
| Power and traffic | Equipment editor → measurements | A power `sensor` (W) or a data-rate `sensor`; a switch that powers the device. |

Device registry entries that carry MAC connections feed the inventory automatically.

Prefer the entities the integration enables by default; variants it disables, such as rates
without counter rollover handling, are for diagnosis.

If every role you need fits, add the integration to the right table of the
[README catalogue](../README.md#supported-integrations) and of its
[French version](fr/README.md), grouped by use case. Describe what Network Center actually
consumes, what it tells the user and the setup link, as the existing rows do.

## Level B: recognise an integration

Add code only for what the generic reading gets wrong. Each place below has one job.

| File | What to add |
| --- | --- |
| `provider_settings.py` | The domain and its display name in `PROVIDERS`, so that **Network sources** lists it by name and the administrator can turn it off. Once listed there, any of its connectivity binary sensors is read as host reachability; an integration whose sensors describe the Internet access instead (a gateway's WAN status, a speed test) goes in `WAN_PROVIDERS` with the device classes that do, and one whose sensors measure an equipment (an interface rate, a UPS output power) in `MEASUREMENT_PROVIDERS`. Extend `source_catalog` for any other capability the generic detection cannot see, as is done for Uptime Kuma. |
| `wan.py`, `measurements.py` | A box or modem with a specific WAN reading: an access-type attribute, a state vocabulary, a unit. Keep connectivity, performance and line measurements separate. |
| `sources.py` | A supervision tool: map its states to host reachability or to a service result in `read_connectivity` and `read_services`, as `_kuma_connectivity` does. A pending or maintenance state is not an outage. |
| `network_sources.py` | A router or access point: read presence, band and serving access point from its tracker attributes, as is done for `tplink_router`. A report that omits detail during a partial poll must be marked partial. |
| `discovery.py` | A router whose trackers do not declare `source_type: router`: add its platform where trackers are selected for the inventory, and skip trackers that describe the infrastructure itself. |
| `source_repairs.py` | A known misconfiguration of the source that withholds evidence (for example an option to turn on): raise a repair that says what to change. |
| `config_flow.py` | Entity selectors that should offer the new integration's entities, filtered by integration and device class. |
| Translations | Every new user-facing text in every locale (`en`, `fr`, `es`, `it`, `de`, `ca`, `nl`, `pl`, `pt-BR`, `hu`, `ro`, `sv`, `cs`, `da`, `nb`, `fi`, `uk`), native strings under `translations/`, panel strings in the `messages-*.ts` catalogues. |

### Rules for the reading

- Report what the source observed, nothing more. A router that reports a client is not its
  immediate parent; a shared SSID identifies neither an access point nor a band; a lease or a
  cached neighbour does not prove presence.
- Keep the configured topology authoritative; observed, estimated and declared attachments stay
  distinct.
- Keep units: convert to the integration's units (Mbit/s, ms, W) with Home Assistant's
  converters, and never turn signal bars into dBm.
- A negotiated link speed or a line capacity is not traffic.
- Never start a speed test or any action on the equipment.
- Logs carry allowlisted counts and classifications only: no device names, entity or registry
  identifiers, IP or MAC addresses, credentials or raw exceptions. Use parameterised logging at
  the levels given in [AGENTS.md](../AGENTS.md).

### Tests

Add tests with synthetic states and registry entries beside the existing ones:
`test_provider_settings.py` for what the source catalogue says a source provides, `test_wan.py`
for a box or modem, `test_sources.py` for supervision, `test_network_sources.py` and
`test_wifi.py` for routers and access points, `test_tracker_discovery.py` for inventory trackers,
`test_source_repairs.py` for repairs. Cover at least:

- a fresh positive and a fresh negative reading;
- an expired, a restored, an `unknown` and an `unavailable` state, which give no evidence;
- an unexpected value, reported as invalid rather than guessed;
- the source switched off in **Network sources**, which removes its evidence;
- for a router, a partial report that omits detail, and a wired client.

Then run the checks of the [development guide](development.md#development-checks).

## Level C: native reader

A native reader is justified only for data that Home Assistant Core already has locally and no
integration exposes, as with NetworkManager, the ARP table and the DHCP cache. It reads; it
never configures. It produces reports as defined in the
[network source contract](network-sources.md) and `network_evidence.py`: one capability for one
scope, collection timestamps that only increase, complete or partial coverage, and facts that
expire on their own. Add its key to `NATIVE` in `provider_settings.py` so the administrator can
turn it off, and document it under "Native discovery" in both README catalogues.

## By kind of connector

### Internet box or modem

Usually level A or B. Bind connectivity, throughput, latency and line entities. If the box
publishes its access type or line state in an attribute, read it in `wan.py`. A box that is also
the router usually provides client trackers too: treat that part as a router. The box's WAN
interface can appear as a client of an upstream network; it does not make the box a client.
An unavailable performance reading never means the Internet is down.

Find which device sits at the Internet edge before binding its connectivity. A router behind
another box reports its own WAN as connected as soon as it reaches that box: its WAN status
proves that link only. An external address of `0.0.0.0` or a private address is the sign. Bind
the Internet connectivity to the edge device and, if useful, the router's traffic rates.

Worked example: the [UPnP/IGD](https://www.home-assistant.io/integrations/upnp/) support was
added by following this guide. Its rates already worked at level A; level B gave the source
its name in `PROVIDERS` and listed it in `WAN_PROVIDERS`, so that its WAN status is offered as
Internet evidence rather than as the reachability of a device.

### Router, access point or mesh

Usually level B. Read presence, band and serving access point from the tracker. Map the serving
access point to configured access points by name or by radio BSSID, never by IP alone. When the
integration needs an option to report access point detail, add a repair, as for TP-Link EasyMesh.
Add a row to the adapter profiles of the [network source contract](network-sources.md).

### Supervision tool

Usually level A or B. Decide per monitor whether it proves host reachability or the health of
one application, and keep the second from ever opening an outage of the host. Several service
monitors may belong to one device. Map pending and maintenance states to "no evidence".

Most of what a host or UPS supervisor publishes (processor load, disk space, battery charge,
runtime) says nothing about the network: leave it out. Keep the readings that fit a role of
level A, and list the device classes that do in `MEASUREMENT_PROVIDERS`, so that **Network
sources** names the integration and says what it can measure before anything is bound.

A supervisor that registers a device for each host gives its own name as the manufacturer. Nothing is to be added for
it: a manufacturer that is the name of an integration whose manifest declares a `service` is not taken for a maker.

Worked example: [Glances](https://www.home-assistant.io/integrations/glances/) and
[Network UPS Tools](https://www.home-assistant.io/integrations/nut/) were walked through this
guide. Level A already fitted: a Glances interface rate (`data_rate`, Mbit/s) is the traffic of
a server's link, and a UPS output real power (`power`, W) the power of the equipment it feeds.
Glances lists every interface, container bridges and virtual pairs included, and an unused one
reads 0: bind the physical interface that faces the parent. A UPS that only reports its load in
percent has no power to bind; its percentage is never converted with a nominal rating. Level B
named both sources in `PROVIDERS` and listed their measuring device classes in
`MEASUREMENT_PROVIDERS`. Neither proves reachability: a UPS on battery or a host's load is not
an outage.

### Internet performance test

Level A when the sensors carry standard units. Bind them as download, upload and latency. Network
Center reads the last result; it never triggers a test.

### Discovery source

Registry devices with MAC connections and router trackers already feed the inventory. Recognise
a new tracker platform in `discovery.py` when it does not declare `source_type: router`.
Advertised services and device types enrich a device; they never create one.

## Checklist for the change

- [ ] Level chosen and justified in the pull request.
- [ ] Code, if any, in the module listed above, with synthetic tests.
- [ ] `PROVIDERS` entry so the source can be named and switched off; `WAN_PROVIDERS` or
      `MEASUREMENT_PROVIDERS` when its sensors measure the Internet access or one equipment.
- [ ] English and French README catalogues updated in the same change, with setup links.
- [ ] Adapter profile row in the [network source contract](network-sources.md) for a router,
      access point or box.
- [ ] Specification updated when the change alters what a kind of evidence may prove.
- [ ] Translations in every locale for any new text.
- [ ] Logs checked for redaction on the new path.
