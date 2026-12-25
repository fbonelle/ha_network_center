# Native discovery

## Discovery paths

The [network inventory](network-inventory.md) reconciles the HA registry, DHCP cache and readable Linux ARP entries. The separate DHCP association wizard below only suggests registry links for configured nodes. mDNS, SSDP and OUI are read as descriptive evidence when opening device details. Network scanning belongs to the Home Assistant sources an administrator chose, with three exceptions described below, each off by default: the [address sweep](#address-readings-and-the-address-sweep), reverse DNS and the identification probes (mDNS, NetBIOS, SNMP). A [Wi-Fi listener](listener-contract.md), where one is installed, only listens: it is a source read through Home Assistant, not a probe.

## Address readings and the address sweep

Implementation: [monitor.py](../custom_components/ha_network_center/addresses/monitor.py); tests: [test_addresses.py](../tests/addresses/test_addresses.py). The product contract is **Address following** in the [specification](../SPECIFICATION.md#discovery-events-notifications-and-supervision).

An address reading runs at Home Assistant start, every `address_sweep_minutes` (default 5), and at once when the sweep is turned on or that period changes. For each configured, non-ignored record it ranks what the inventory sources say and keeps the single address of the most direct rank:

| Rank | Reading | Source |
| --- | --- | --- |
| Network | A client a router reports as present, with its `ip` | The router integration's `device_tracker` attributes |
| Network | A DHCP lease | Home Assistant Core's DHCP cache |
| Network | A resolved neighbour | The IPv4 neighbour table (ARP) of the Core process |
| Statement | The IPv4 address sensor of the linked Home Assistant device | The device's own entities (MQTT, ESPHome and others) |
| Statement | The last address a router gave for a client it no longer reports | The router integration's `device_tracker` attributes |
| Statement | The literal host of an Uptime Kuma `ping` monitor bound to the record | The Uptime Kuma integration |
| Statement | The literal address of the device's configuration page | The device registry |

A statement is used only while no network reading gives an address, is limited to private addresses and never raises an IP conflict.

The sweep adds nothing to this list: it makes the neighbour table more complete. With `address_sweep` on, the reading first sends one empty UDP datagram to the discard port (9) of every address of the private IPv4 networks (RFC 1918) an enabled adapter of the host is directly attached to, in small bursts, so that the host resolves each address. Container networks and the host's own addresses are left out, networks that together hold more than 510 addresses are not swept, and nothing is sent outside those networks. The snapshot field `address_sweep` then gives the addresses asked, how many the neighbour table holds afterwards (`answered`) and how many inventory records among them are neither configured nor ignored (`unknown`). Networks that fit in the limit are asked whole, whatever ranges are declared. Beyond it, a network whose router declares address ranges (`network.dhcp_range`, `network.static_ranges`) is asked those ranges and the addresses already known outside them instead of every address, and the limit of 510 applies to what is asked.

Two limits follow from reading the host's own table. A MAC address can only be read for an address on a network the host is attached to: an equipment behind a router keeps `mac_off_link` until its MAC address is typed. And an address the host cannot resolve (another VLAN, a client-isolated network) is never found by the sweep, whatever the period: an equipment on the network of a router the host is not attached to carries `ip_off_link` instead of lacking an address, until a source gives it or it is typed.

The same reading publishes `address_findings`: sources that have listed equipment as present without its address for more than a day, ignored records no source has seen for 30 days, records linked to a Home Assistant device that no longer exists, and backbone equipment whose address changed (the delays are thresholds an administrator may change). It removes nothing; removal is an administrator's command.

With `reverse_dns` on, the reading ends with the reverse DNS probe ([reverse_dns.py](../custom_components/ha_network_center/addresses/reverse_dns.py), [test_reverse_dns.py](../tests/addresses/test_reverse_dns.py)): one PTR question over UDP for each record still named by its MAC address that no source names, at a private address already observed, to the private name server NetworkManager reports for the host (a DHCP name server, else the gateway, on a directly attached network). The packet is built and read by the integration itself, without a resolver library and without the system resolver, so a question can never be forwarded to a public server by the host. Limits: once per interrogation cycle per record (see below), 50 questions per reading, 2 s per question, and three unanswered questions in a row end the reading's questions. The name obtained is kept as local state and only proposed.

With `probe_mdns`, `probe_netbios` or `probe_snmp` on, the reading first asks the devices themselves ([identity_probes.py](../custom_components/ha_network_center/addresses/identity_probes.py) for the packets, [probe_runner.py](../custom_components/ha_network_center/addresses/probe_runner.py) for the targets, limits and results, [datagram.py](../custom_components/ha_network_center/addresses/datagram.py) for the one question and answer shared with reverse DNS, [test_identity_probes.py](../tests/addresses/test_identity_probes.py)). Unloading the integration interrupts the questions in flight and releases the SNMP engine, which is also released as soon as the SNMP probe is turned off. The mDNS and NetBIOS packets are built and read by the integration itself: a reverse PTR question to the device's address on port 5353 from an ephemeral port, which RFC 6762 §6.7 answers directly to the asker, and a NetBIOS node status request (RFC 1002) to port 137, whose unique workstation (0x00), else file server (0x20), name is kept. SNMP uses [pysnmp](https://pypi.org/project/pysnmp/) 7.1 (from the version Home Assistant's own SNMP integration pins, below the next major version), for one GET (v2c, community `public`, no retry) of `sysDescr`, `sysName`, `entPhysicalMfgName.1` and `entPhysicalModelName.1`; its engine is built outside the event loop. Targets: every device known, named or not, at a private address already observed on the host's networks: configured records that are not ignored, at the address the reading follows for them when a network reading gives it now, and inventory devices that are neither configured nor ignored. Limits: once per interrogation cycle per device and probe, whatever its address, 50 devices per probe and reading, four questions at a time, 2 s per question. Results are kept per device in the private address store and forgotten 30 days after the device was last seen; a device that does not answer keeps what it announced, and a name announced differently keeps the former one until the same name comes back, told once in the Journal for a configured record. The counts of each probe's last questions, with their time, and a request by hand are kept in the same store.

The interrogation cycle ([probe_schedule.py](../custom_components/ha_network_center/model/probe_schedule.py), [test_probe_schedule.py](../tests/model/test_probe_schedule.py)) decides when a device is asked again, by the probes and by reverse DNS: `probe_interval_hours` (1–720, 24 by default) and `probe_start_hour` (0–23, or absent). Without an hour, a device is due once its interval has passed since its last question; with an hour, cycles open at that hour, in calendar days for whole days (daylight saving does not move them) and every N hours from that hour within the day otherwise; a device asked before the cycle opened is due. `interrogate_now` makes every device due once, even one asked in the cycle; the request is kept in the store and ends once a reading finds nothing left to ask.

## Declared radios

Implementation: [radios.py](../custom_components/ha_network_center/model/radios.py) (model and validation) and [wifi_networks.py](../custom_components/ha_network_center/sources/wifi_networks.py) (deductions, pure functions of the topology and of one refresh); tests: [test_radios.py](../tests/model/test_radios.py).

`wifi.radios` is configuration, not discovery: nothing probes an access point for its radios. What the declaration says of the clients (access point from a name one access point declares, band from a name on one band, standard and capacity from the radio) is computed at each refresh and never stored on the client. The reverse direction is deliberately narrow: a BSSID is written without the administrator only when a client reports it for a name the access point already declares, one equipment alone can own it and one radio alone can take it; everything else is a proposal shown in the radio window. An equipment can own a BSSID when a router names it as the client's access point, or when the BSSID differs from one of its own addresses by the first octet and at most eight steps of the last one, which is how vendors derive BSSIDs from a base address.

## DHCP review

In the integration options, **Equipment → Review DHCP associations** appears when Home Assistant's DHCP integration is loaded. The form reads its existing cache on demand. Each choice identifies an existing, unbound topology node by configured IP and a registry device by the observed MAC. A cached IP can have been reassigned. Verify both devices before submitting. One submission binds one device, rechecking the cache, registry, exclusions and current topology. No discovery observation is a reachability measurement or proof of Wi-Fi attachment.

A shared address, multiple registry owners of a MAC, or multiple eligible nodes for one registry device prevents confirmation. Unmatched MACs, disabled devices and previously associated devices are skipped. Existing bindings, routing, names and monitoring sources are preserved. There is no background DHCP listener or lease renewal.

## Device details

Open the record of a device, then **Diagnostics → Technical details**. **mDNS / DNS-SD** shows service types and ports announced for its configured IP (for example, printing on `_ipp._tcp`). **SSDP / UPnP** shows advertised device types, such as a media server. Both use Home Assistant discovery when enabled and require a unique configured IP. **Network interface vendor (OUI)** uses the local aiooui database for globally assigned MAC addresses. These hints describe the interface and services. Reachability, Wi-Fi band and access point use their own sources.

Opening details reads the shared Zeroconf cache and requests root-device descriptions through Core’s SSDP API. Core may retrieve a description by HTTP. These descriptive readings start no scanner and store no announcements. Reopening details refreshes the results.

## Test

`scripts/study_native_discovery.py` boots Home Assistant Core with SSDP and Zeroconf on an internal Docker network, where a synthetic advertiser announces a device, withdraws it and announces it again. CI runs it on the pinned Core image:

```sh
network=$(docker network create --internal lan-discovery-lab)
scripts/in_image.sh --network "$network" --tmpfs /lab/config --env PYTHONPATH=/repo \
  --entrypoint python "$(jq -er .core .github/qualification-images.json)" scripts/study_native_discovery.py
docker network rm "$network"
```
