# Network Center

[![Home Assistant Core 2026.12.4](https://img.shields.io/badge/Home_Assistant_Core-2026.12.4-1687ad)](hacs.json) [![Release](https://img.shields.io/github/v/release/fbonelle/ha_network_center?label=Release&color=176b77)](https://github.com/fbonelle/ha_network_center/releases/latest) [![Tests](https://github.com/fbonelle/ha_network_center/actions/workflows/ci.yml/badge.svg)](https://github.com/fbonelle/ha_network_center/actions/workflows/ci.yml) [![Validate](https://github.com/fbonelle/ha_network_center/actions/workflows/validate.yml/badge.svg)](https://github.com/fbonelle/ha_network_center/actions/workflows/validate.yml) [![License: GPL v3](https://img.shields.io/badge/License-GPLv3-34566b)](LICENSE)

<p align="center"><img src="docs/assets/ha_network_center.svg" alt="Network Center" width="120"></p>

**English** · [Français](docs/fr/README.md)

**See how your home network fits together in Home Assistant.** Trace the path to a device, see which access point serves it when the radio is known, and find the devices affected by an outage.

Declare your equipment and its links, then choose the entities that tell whether each one answers. Network Center follows addresses, Wi-Fi attachments, incidents and quality from there, in a sidebar panel or on your own dashboard with **twelve independent Lovelace cards**. It reads what Home Assistant already holds and changes nothing on your network equipment.

[![Open the Network Center repository in the Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=fbonelle&repository=ha_network_center&category=integration)

[Install](#installation) · [Choose a card](#card-catalogue) · [User guide](docs/user-guide.md) · [Gallery](#screenshots)

| Trace a device’s network path | Inspect a device in its branch |
| --- | --- |
| <a href="docs/screenshots/diagram-card-en.jpg"><img src="docs/screenshots/diagram-card-en.jpg" alt="Trace a device’s network path" width="410"></a> | <a href="docs/screenshots/tree-detail-en.jpg"><img src="docs/screenshots/tree-detail-en.jpg" alt="Inspect a device in its branch" width="410"></a> |

| I want to… | Start here |
| --- | --- |
| Find a device even if it has no HA record | [Inventory and DHCP/ARP discovery](docs/network-inventory.md) |
| See when equipment, addresses or Wi-Fi attachments changed | [Network changes](docs/network-inventory.md#network-changes) |
| Control discovery, events, notifications and supervision | [Network controls](docs/network-inventory.md#discovery-and-supervision-controls) |
| Describe physical wiring, APs and link speeds | [Tree YAML and tested examples](docs/tree-yaml.md) |
| Declare what an access point broadcasts or the ports of a switch | [Radios and Wi-Fi networks](docs/user-guide.md#radios-and-wi-fi-networks-of-an-access-point) · [Switch ports](docs/user-guide.md#ports-of-a-switch-and-end-to-end-rate) |
| Know which addresses are taken, reserved or free | [Address plan](docs/user-guide.md#address-plan) |
| Know what stops if a switch or an access point fails | [What stops with an equipment](docs/user-guide.md#what-stops-with-an-equipment) |
| Move through the whole network with my fingers | [The five views](docs/user-guide.md#network-tab-the-five-views) |
| Print my network, for the day of a failure | [The network on paper](docs/user-guide.md#network-file) |
| Know which equipment waits for an update | [Equipment updates](docs/user-guide.md#equipment-updates) |
| Remove a device for good | [Remove equipment](docs/user-guide.md#remove-equipment) |
| Assemble my own dashboard | [Twelve cards, visual settings and YAML](docs/cards.md) |
| Understand a branch outage | [Supervision, incidents and maintenance](docs/user-guide.md) |
| Be told when an important device or the Internet access goes down | [Notifications](docs/user-guide.md#notifications) |
| See a second network, or what my router does not tell | [Agents](docs/user-guide.md#agents) |
| Know which access point serves a client the router cannot place, and how my Wi-Fi networks are protected | [Wi-Fi listeners](docs/user-guide.md#wi-fi-listeners) |
| Improve my Wi-Fi: channels, widths, weak devices | [Wi-Fi advice](docs/user-guide.md#wi-fi-advice) |
| Judge a Wi-Fi link or a slow host | [Link quality](docs/user-guide.md#link-quality) |
| Read recorded LAN and Internet quality | [Network quality](docs/user-guide.md#network-quality) |
| Sum up the week, and receive it on my phone | [The week in a page](docs/user-guide.md#the-week-in-a-page) |
| Tell whether an equipment was steady this month | [The last 30 days of an equipment](docs/user-guide.md#the-last-30-days-of-an-equipment) |

## Features

**Describe your network**

- **Physical network tree.** Declare gateways, routers, switches, access points, servers and end devices, each with its parent, its wired, Wi-Fi or mesh link and, for a cable, its speed. A link you leave undeclared is detected from what the router and the radio readings say, and kept while the device is away. Link each record to its Home Assistant device and choose the entities that say whether it answers. [Tree YAML reference and tested examples](docs/tree-yaml.md)
- **Access points and switches.** Declare what an access point broadcasts (radios, bands, Wi-Fi standards, network names and BSSIDs, place in the mesh) and the ports of a switch. The record of an equipment then gives its **end-to-end rate**: the smallest capacity declared on its path. [Radios and Wi-Fi networks](docs/user-guide.md#radios-and-wi-fi-networks-of-an-access-point) · [Switch ports and end-to-end rate](docs/user-guide.md#ports-of-a-switch-and-end-to-end-rate)
- **Import, export and backup.** Preview a YAML tree before merging it or replacing yours, export it, and download or restore the full settings backup.
- **Equipment updates.** In one place, which equipment has a newer version, by what Home Assistant's own update entities say. Nothing is installed from here. [Equipment updates](docs/user-guide.md#equipment-updates)
- **The network on paper.** Print a file, or share it as a PDF from a phone: in what order to restart, what is plugged where, the Wi-Fi networks and the addresses, never a password. [The network on paper](docs/user-guide.md#network-file)

**Find and identify devices**

- **Inventory.** Bring together the Home Assistant registry, router trackers, the DHCP cache and the local ARP table. Review new devices one after the other, attach secondary reports to their equipment, merge duplicates, and choose for each record whether to supervise, observe or ignore it. A phone that changed its MAC address is recognised, and you confirm it. Compare one day with another and export the result as CSV. [Inventory guide](docs/network-inventory.md)
- **Removal.** Remove a device and Network Center forgets all it knew of it. The window first says what goes, what hangs from it and which automations and dashboards use it. [Remove equipment](docs/user-guide.md#remove-equipment)
- **Discovery.** Scan on demand or every five minutes, with optional Home Assistant events, and a notification that says what a new device is: its maker, its Wi-Fi, its addresses. Choose which discovery methods and installed integrations supply data in **Configuration → Network sources**.
- **Addresses.** The MAC address identifies an equipment and its IP address follows what the sources report. Optional probes, all off by default, complete the picture: the **address sweep** finds devices no source reports, **reverse DNS** proposes a name for equipment still named by its MAC address, and the **identification probes** ask the devices themselves for their name (mDNS, NetBIOS) and their manufacturer and model (SNMP, read only). Manufacturer and model are filled from the most precise source. [How addresses are read](docs/user-guide.md#addresses-mac-ip-and-the-address-sweep)
- **Address plan.** Declare the DHCP and static ranges of each network. The reservations are read on the router when its integration gives them, declared otherwise. See the addresses in use and the free ones on a grid, and what contradicts your declarations: supervised equipment without a reservation, a fixed address that changed, an address two records hold. [Address plan](docs/user-guide.md#address-plan)
- **Impact of a failure.** See what stops with each equipment: the devices cut off, those another access point could take, those left without Internet, and what could keep Home Assistant from warning you. [What stops with an equipment](docs/user-guide.md#what-stops-with-an-equipment)

**Follow Wi-Fi**

- **Clients by access point and band**, each fact with its origin: measured, named by the router, deduced from the network name, or last known. The devices that answer while nothing says where they are attached (a Wi-Fi client without its access point, a client on a cable without knowing where, a device whose link nobody knows) are placed in one window that asks each its own question, or by pasting the client list of a router or an access point. An access point your router names and nobody knows is asked about once, for all its devices. [Client placement](docs/user-guide.md#client-placement)
- **Agents (optional).** A small Docker service on another machine (a PC, a NAS, a Raspberry Pi) sees the devices around it, on your network or on a second one, whatever the router: who is there, who arrives, the names devices announce, whether an equipment answers. Each function is turned on from Network Center, and a second home that uses the same addresses is never confused with yours. It speaks through your MQTT broker, or on a direct encrypted connection. [Agents](docs/user-guide.md#agents) · [Install an agent](agent/README.md)
- **Wi-Fi listening (optional).** An agent with a spare Wi-Fi card that only listens says which access point serves the clients your router cannot place, on 2.4, 5 and 6 GHz. From the beacons it hears, the record of an access point shows how each network is protected, how loaded each radio is and which roaming aids it offers; a network left open, or one its access points protect differently, is listed among the inconsistencies, and a radio that changes channel is told in the Journal. The record of a device says which Wi-Fi generation and which bands it supports. [Wi-Fi listeners](docs/user-guide.md#wi-fi-listeners) · [What the card needs](agent/README.md#wi-fi-listening)
- **Wi-Fi advice.** See each band drawn to scale from what the Wi-Fi listeners hear, and what to change: channels that are too wide, networks in the same place, devices with a weak signal. A listener can also analyse the channels when you ask for it: how busy each one is, neighbours included, and whether 40 MHz can stay on 2.4 GHz. [Wi-Fi advice](docs/user-guide.md#wi-fi-advice)
- **Link quality.** The Wi-Fi signal with its level, the rate the radio negotiated, and the response time of the host probe with its last 24 hours. [Link quality](docs/user-guide.md#link-quality)

**Supervise**

- **States that say why.** Online, offline, unreachable behind a failed parent, sleeping, under maintenance, switched off on purpose or without news, seen from the observer you choose. A device known through its trackers is present or away according to the most direct of them: the router's client list, then a network scan, then a position. Reachability, power and link traffic come from the entities you select; Internet connectivity, rates and latency have their own sources.
- **Incidents.** A qualified failure opens one incident for its cause and the branch behind it, with a severity. Browse active and resolved incidents, declare a device switched off on purpose, or pause a device, a branch or the whole network for maintenance.
- **Alerts.** The backbone, the critical devices and the Internet access alert you with nothing to set: choose your phone, and silent hours if you like. What goes down together makes one message, and a phone out of reach is written to again. Rules by device, label, area or network decide for the others, and add reconnection notices and a daily summary. [Notifications](docs/user-guide.md#notifications)
- **No surprise from a setting.** Before you save a change in how an equipment is read or tracked, the panel says what it will do: the state the equipment will take and what becomes of its incident.
- **Thresholds.** What counts as a good signal, a slow response, an unstable device or a degraded period is yours to set in **Configuration → Thresholds**. [Thresholds](docs/user-guide.md#thresholds)

**Look back**

- **Journal.** One page per day: faults, availability, Internet, interventions, Wi-Fi and address changes, discoveries, trends, and what was done to the settings and by the discovery mechanisms. A button sums up the week, which you can also receive on your phone. [The week in a page](docs/user-guide.md#the-week-in-a-page)
- **The last 30 days of an equipment.** Its share of the time online, its outages day by day, its access points and its signal, in its record. [The last 30 days of an equipment](docs/user-guide.md#the-last-30-days-of-an-equipment)
- **Network quality.** Availability of the local network and of the Internet access over 1, 7 or 30 days, outages, median latency, mean traffic and degradations that recur at the same hours, read from what Home Assistant records. A report never starts a speed test.
- **Equipment diagnostics.** The upstream path, each service and the last 24 hours of an equipment; on demand, a test of the equipment, the gateway, DNS and TLS from Home Assistant Core. [Equipment diagnostics](docs/user-guide.md#equipment-diagnostics-and-history)

**Use it your way**

- **Five views of the network.** A list, an explorer, a schematic, a constellation and a map laid out by itself. The drawings take the whole width or the whole screen; on a phone, two fingers zoom them and one moves them. [The five views](docs/user-guide.md#network-tab-the-five-views)
- **A sidebar panel and twelve Lovelace cards**, in seventeen languages, with the Home Assistant theme or the integration's own colours, usable on a phone. [Card catalogue](#card-catalogue)
- **Administration → To do** gathers what needs you, one card per problem, whose window settles it: equipment silent for days, devices to place, missing addresses, declarations the network contradicts.
- **Home Assistant entities and events** for your automations and dashboards. [What Network Center adds to Home Assistant](#what-network-center-adds-to-home-assistant)

<a id="card-catalogue"></a>

## Which card should I choose?

| Preview | Card and guide | Use | YAML type | Access |
| --- | --- | --- | --- | --- |
| <a href="docs/screenshots/card-en.jpg"><img src="docs/screenshots/card-en.jpg" alt="Overview" width="145"></a> | [Overview](docs/cards.md#overview) | Network health, access points and what needs attention, with five more views in tabs. | [`custom:network-center-overview-card`](docs/cards.md#yaml-overview) | Admin |
| <a href="docs/screenshots/home-en.jpg"><img src="docs/screenshots/home-en.jpg" alt="Overview without tabs" width="145"></a> | [Overview without tabs](docs/cards.md#overview) | The network summary alone: access points and what needs attention. | [`custom:network-center-home-card`](docs/cards.md#yaml-home) | Admin |
| <a href="docs/screenshots/panel-infrastructure-en.png"><img src="docs/screenshots/panel-infrastructure-en.png" alt="Infrastructure" width="145"></a> | [Infrastructure](docs/cards.md#infrastructure) | Read the backbone with its MAC and IP addresses. | [`custom:network-center-infrastructure-card`](docs/cards.md#yaml-infrastructure) | Admin |
| <a href="docs/screenshots/list-en.jpg"><img src="docs/screenshots/list-en.jpg" alt="Device list" width="145"></a> | [Device list](docs/cards.md#list) | Find equipment in its physical branch. | [`custom:network-center-tree-card`](docs/cards.md#yaml-list) | Admin |
| <a href="docs/screenshots/diagram-card-en.jpg"><img src="docs/screenshots/diagram-card-en.jpg" alt="Schematic" width="145"></a> | [Schematic](docs/cards.md#diagram) | Trace a link or an outage. | [`custom:network-center-diagram-card`](docs/cards.md#yaml-diagram) | Admin |
| <a href="docs/screenshots/network-map-en.png"><img src="docs/screenshots/network-map-en.png" alt="Network constellation" width="145"></a> | [Network constellation](docs/cards.md#network-map) | See the whole network, each device around its hub. | [`custom:network-center-constellation-card`](docs/cards.md#yaml-network-map) | Admin |
| <a href="docs/screenshots/network-graph-en.png"><img src="docs/screenshots/network-graph-en.png" alt="Network map" width="145"></a> | [Network map](docs/cards.md#network-graph) | Move and zoom the whole network with the fingers. | [`custom:network-center-map-card`](docs/cards.md#yaml-network-graph) | Admin |
| <a href="docs/screenshots/explorer-en.png"><img src="docs/screenshots/explorer-en.png" alt="Network explorer" width="145"></a> | [Network explorer](docs/cards.md#network-explorer) | Follow one branch from router to client. | [`custom:network-center-explorer-card`](docs/cards.md#yaml-network-explorer) | Admin |
| <a href="docs/screenshots/wifi-en.jpg"><img src="docs/screenshots/wifi-en.jpg" alt="Wi-Fi" width="145"></a> | [Wi-Fi](docs/cards.md#wifi) | Find clients by access point. | [`custom:network-center-wifi-card`](docs/cards.md#yaml-wifi) | Admin |
| <a href="docs/screenshots/incidents-en.jpg"><img src="docs/screenshots/incidents-en.jpg" alt="Incidents" width="145"></a> | [Incidents](docs/cards.md#incidents) | Read the cause, severity and impact. | [`custom:network-center-incidents-card`](docs/cards.md#yaml-incidents) | Admin |
| <a href="docs/screenshots/conflicts-en.jpg"><img src="docs/screenshots/conflicts-en.jpg" alt="Network inconsistencies" width="145"></a> | [Network inconsistencies](docs/cards.md#network-inconsistencies-and-wi-fi-sources) | Compare configured and observed network evidence. | [`custom:network-center-conflicts-card`](docs/cards.md#yaml-conflicts) | Admin |
| <a href="docs/screenshots/summary-en.jpg"><img src="docs/screenshots/summary-en.jpg" alt="Household summary" width="145"></a> | [Household summary](docs/cards.md#summary) | Check LAN and Internet with a household account. | [`custom:network-center-summary-card`](docs/cards.md#yaml-summary) | Household |

The eleven network cards require administrator access. With its default settings, Household summary reads the LAN and WAN sensors available to the signed-in account. Selecting a branch with `root` requires access to the administrator feed of the network. [YAML for each card](docs/cards.md#card-yaml) · [Options and defaults](docs/cards.md#options-and-defaults)

## Sidebar panel

The sidebar panel is enabled by default. To take it out of the sidebar, open **Settings → Devices & services → Network Center → Configure → Display** and turn off **Show Network Center in the sidebar**. The change applies without a restart. Lovelace cards and monitoring remain available, and the integration’s card in **Settings → Devices & services** still opens the panel.

Open **Network Center** with an administrator account. The panel has nine tabs. A click inside a tab never leaves that tab: an equipment opens its record beside the view or in a window over it. [Sidebar guide](docs/user-guide.md#use-the-sidebar-panel)

| Tab | What you find there |
| --- | --- |
| **Overview** | Network health, then what needs attention, when something does (equipment that does not answer, equipment without news, what is to do, the devices to sort), the information sources and whether each one answers, and the access points with their client counts. |
| **Infrastructure** | The backbone as a table (gateways, routers, switches, access points) with addresses, uplinks and what each equipment carries, the address plan of each network, and the weak points: what stops with each equipment. |
| **Network** | The whole network in five views: List, Explorer, Schematic, Constellation and Map. |
| **Wi-Fi** | Clients by access point and band, with their signal, and the advice on channels and signals. |
| **Quality** | Availability, outages, latency and traffic over 1, 7 or 30 days. |
| **Incidents** | Active and resolved faults with their cause, severity and impact. |
| **Journal** | What happened on the network, day by day, the week in a page, and what changed between two days. |
| **Administration** | **To do**, **Devices** (one list of every device: to sort, one by one or several at once, configured, ignored, with discovery, what is paused, the updates and the devices to place) and **Import and backup**. |
| **Configuration** | **Supervision**, **Discovery**, **Network sources**, **Agents**, **Notifications**, **Thresholds** and **Display**. These settings apply to every user. |

## Architecture

Only two things are required: Home Assistant and Network Center. Everything else adds to what it sees, and can be added or left out at any time.

<a href="docs/assets/architecture-en.svg"><img src="docs/assets/architecture-en.svg" alt="Architecture of Network Center: Home Assistant and Network Center are required, the panel, the cards and the history are included, and the router integration, the monitoring, the questions to the network, the MQTT broker, the agents and the Wi-Fi listeners are optional" width="880"></a>

| Part | Do you need it? | What it brings |
| --- | --- | --- |
| **Home Assistant and Network Center** | Required | The tree of your network, the inventory, supervision, the panel and the cards. |
| **What Home Assistant already knows, and Recorder** | Included | The devices, the addresses it sees, and the history the Journal and the quality report read. |
| **The integration of your router** | Optional, recommended | Who is connected and, when it says so, the access point and the band of each client. |
| **Monitoring** (Ping, Uptime Kuma or any connectivity sensor) | Optional, recommended to be told of failures | Whether each device answers. |
| **Measurements** (Internet speed and latency, traffic, power) | Optional | The Internet access, the quality report and the figures of a device. |
| **Questions to the network** (address sweep, reverse DNS, mDNS, NetBIOS, SNMP) | Optional, off at first | The devices no source reports, and the name, maker and model devices give themselves. |
| **An agent**, a Docker image for a Linux machine, x86 or ARM (64-bit) | Optional | Another network, or what your router does not say. It speaks through your MQTT broker or on an encrypted direct connection. |
| **Wi-Fi listening**, by an agent with a spare Wi-Fi card that supports monitor mode, or another device that follows [the same contract](docs/listener-contract.md) | Optional | Which access point really serves each client, and how busy the channels are. |
| **An MQTT broker** | Optional | Only for the agents and the listeners that go through it. |
| **The Home Assistant app** on your phone | Optional | The notifications on your phone. Without it, Home Assistant shows them. |

[Supported integrations](#supported-integrations) · [Agents](docs/user-guide.md#agents) · [Wi-Fi listeners](docs/user-guide.md#wi-fi-listeners)

## Prerequisites

- **Home Assistant Core 2026.12.4** or later. Each release is tested on the Core version named by its first three numbers.
- An administrator account.
- The **Recorder** integration, part of Home Assistant's default configuration: the Journal, the quality report and the 24-hour histories are read from what it records.

## Installation

### Marketplace

1. [Open the Network Center repository in the Marketplace](https://my.home-assistant.io/redirect/marketplace_repository/?owner=fbonelle&repository=ha_network_center&category=integration), or add `https://github.com/fbonelle/ha_network_center` as a custom repository of type **Integration**.
2. Download **Network Center**, then restart Home Assistant.
3. [Add Network Center](https://my.home-assistant.io/redirect/config_flow_start/?domain=ha_network_center). The integration registers its card resource itself and shows the sidebar panel by default.

Updating the files of an already loaded integration takes effect after a Core restart. [Marketplace restart rules](https://contributors.home-assistant.io/marketplace/guides/integrations/#restarts)

### Manual installation

1. Download `ha_network_center-<version>.zip` and its SHA-256 checksum from the [latest GitHub release](https://github.com/fbonelle/ha_network_center/releases/latest).
2. [Verify the ZIP checksum](docs/user-guide.md#install-the-integration), then copy `custom_components/ha_network_center` into the Home Assistant configuration directory.
3. Restart Home Assistant and [add Network Center](https://my.home-assistant.io/redirect/config_flow_start/?domain=ha_network_center).

## Configuration

### Where the settings are

| To… | Open |
| --- | --- |
| Add, edit, attach or remove equipment, and choose its tracking | The panel, **Administration → Devices**. The devices discovery found wait under **To sort**; **Add a record…** opens a blank record. |
| Choose the observer | The panel, **Configuration → Supervision** |
| Choose the Internet (WAN) sources, turn a source on or off | The panel, **Configuration → Network sources** |
| Set the delays, the alert rules, the thresholds, discovery and the optional probes | The panel, **Configuration** |
| Use Home Assistant's own forms instead | **Settings → Devices & services → Network Center → Configure**: Equipment, Configure Internet (WAN), Supervision, Alert rules, Network inventory, Display, Save and restore |

The **observer** is the record that stands for Home Assistant: states are evaluated from where it sits. For each supervised device, choose its presence source (a Ping or other connectivity sensor, an Uptime Kuma monitor, an entity of an MQTT device or its router tracker) and, optionally, a power sensor and a traffic sensor for its link. [Integration configuration guide](docs/user-guide.md#configure-the-network)

### Your first network tree

1. In **Administration → Devices**, add your router as the root, then an access point as its wired child. Add one Wi-Fi client under that access point if you know it serves that client.
2. Add the device that runs Home Assistant where it really sits and select it as the observer in **Configuration → Supervision**. For the Wi-Fi client, choose an existing Ping connectivity sensor or Uptime Kuma status entity as its presence source.
3. Open the **Network** tab, or add the **Network Center · Network schematic** card to a dashboard, and select the client. Check its path, its status and the source named in its record.
4. Open **Administration → Devices → To sort** to review the devices Home Assistant already knows, then **Administration → To do** for what remains.

## Supported integrations

All monitoring sources below are optional. You can also select compatible entities already available in Home Assistant.

To add support for another box, router, supervision tool or test, see [Adding a connector](docs/connectors.md).

### Native discovery

The optional **NetworkManager** reader reports the host’s active IPv4 gateway and DHCP server identifier via read-only system D-Bus. Configure its use in **Configuration → Network sources**. [Recurring degradation and infrastructure changes](docs/user-guide.md#recurring-degradation-and-infrastructure-changes)

The inventory brings together the records of the tree, the HA registry, the DHCP cache and the local ARP table. A unique MAC can link observations across sources: the MAC address identifies an equipment and its IP address follows what the sources report for it. [How addresses are read](docs/user-guide.md#addresses-mac-ip-and-the-address-sweep). You decide which equipment to supervise, observe or ignore. [Walkthrough and limits](docs/network-inventory.md).

| Source | Contribution | Setup |
| --- | --- | --- |
| Address sensors of your devices | The IPv4 address a device states in one of its sensors (an **IP address** sensor of an MQTT or ESPHome device, for example), and the address of its configuration page | Read from the Home Assistant device linked to the equipment, while no network source gives an address |
| Address sweep | The IP address of equipment no source reports: Home Assistant resolves every address of its own private networks (ARP), then reads the table above | Off by default. **Configuration → Network sources → Addresses → Address sweep** |
| [Agent of Network Center](agent/README.md) | The devices of the network its machine is on, this one or another: their IP and MAC addresses, their arrival, the names, makers, models and services they announce, and the answer to a ping | Optional, one Docker container. Its functions are turned on under **Configuration → Agents** |
| Home Assistant DHCP cache | The MAC address, IP address and host name of the leases Home Assistant's DHCP discovery observed | Read automatically when [DHCP Discovery](https://www.home-assistant.io/integrations/dhcp/) is loaded |
| Local ARP table | Resolved IPv4 neighbours visible to Core, including unnamed devices | Read automatically when available on Linux |
| mDNS and NetBIOS names | The name a device gives itself on the local network (mDNS) or publishes in NetBIOS for its file sharing (computers, NAS): one question to every known device, at most once per interrogation cycle. The names a device announces are shown on its record; a name is proposed, never applied | Off by default. **Configuration → Network sources → Names and makers → Names by mDNS** and **Names by NetBIOS** |
| [Nmap Tracker](https://www.home-assistant.io/integrations/nmap_tracker/) | Existing HA network trackers for the ranges you configured; a tracker attached to an equipment also counts for its presence, after the router tracker | [![Add Nmap Tracker](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=nmap_tracker) |
| Reverse DNS | A name for equipment still named by its MAC address: one reverse question per equipment, at most once per interrogation cycle (one day by default), to the private name server your network gave Home Assistant. The name is proposed, never applied | Off by default. **Configuration → Network sources → Names and makers → Names by reverse DNS** |
| Signal sensor of your devices | The Wi-Fi signal a device measures itself, in dBm (the **WiFi Signal** sensor of an ESPHome device, the RSSI sensor of many Wi-Fi devices) | Read from the Home Assistant device linked to the equipment when its router gives no signal, and only when the device has a single such sensor |
| SNMP identification | The name, manufacturer and model a device declares over SNMP: one read-only GET (version 2c, community `public`), at most once per interrogation cycle. The manufacturer and model fill the record above the MAC prefix only; the name is proposed | Off by default. **Configuration → Network sources → Names and makers → Identification by SNMP** |

[Home Assistant DHCP Discovery](https://www.home-assistant.io/integrations/dhcp/) supplies optional, on-demand suggestions for linking existing nodes to registry devices. Review and confirm each match under **Configure → Equipment → Review DHCP associations**. [Matching rules](docs/network-discovery.md).

Open the record of a device, then **Diagnostics → Technical details**. **mDNS / DNS-SD** shows service types and ports announced for its configured IP (for example, printing on `_ipp._tcp`). **SSDP / UPnP** shows advertised device types, such as a media server. Both use Home Assistant discovery when enabled and require a unique configured IP. **Network interface vendor (OUI)** uses the local aiooui database for globally assigned MAC addresses. These hints describe the interface and services. Reachability, Wi-Fi band and access point use their own sources.

### Routers and network clients

| Integration | What Network Center uses | What it tells you | Set up |
| --- | --- | --- | --- |
| [ASUSWRT](https://www.home-assistant.io/integrations/asuswrt/) and [ASUSRouter](https://github.com/Vaskivskyi/ha-asusrouter) | Their router device trackers: presence, the IPv4 address (`ip`) and the host name (`host_name`). They say nothing of the wired or Wi-Fi connection, the band, the access point or the signal; ASUSRouter gives those in the sensors of the clients it monitors, which Network Center does not read as router evidence, and since 1.1 in optional attributes of its trackers (off by default), of which the connection, the band and the signal are read. The access point of a client comes from a BSSID sensor of that client or from the placement question. | Which clients does the router see, and at which address? | Enable the integration's device trackers: ASUSRouter creates them disabled since 1.0 |
| [FRITZ!Box Tools](https://www.home-assistant.io/integrations/fritz/) | Its device trackers: presence, the IPv4 address and the host name; on a FRITZ! mesh, the wired or Wi-Fi connection (`connection_type`), the network name (`ssid`) and the box or repeater that serves the client (`connected_to`), found by its name, or asked once when no record has it. Home Assistant creates most of these trackers disabled: enable those of your clients. | Which clients does the box see, and which repeater serves each one? | [![Add FRITZ!Box Tools in Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=fritz) |
| [Orange Livebox](https://github.com/cyr-ius/hass-livebox-component) | Tracked clients, the repeater that serves each Wi-Fi client, WAN connectivity and the access type from its `link_type` attribute. Optional line measurements such as the received fibre power. Enable wired tracking when needed. | Is the client present, and on which repeater? Is the WAN reachable? Fibre or DSL, and how is the line? | [![Install Orange Livebox through HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=cyr-ius&repository=hass-livebox-component&category=integration) · [![Add Orange Livebox in Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=livebox) |
| [TP-Link Router](https://github.com/AlexandrErohin/home-assistant-tplink-router) | Install via HACS and enable device trackers. Depending on firmware, they report client presence, IPv4 address, host name, radio band and access point name; on an EasyMesh network, the access point name needs the integration's “Collect ap_name/signal of EasyMesh clients” option. Where the router gives them, the signal of a Wi-Fi client (dBm) and the rate its radio negotiated are read from the same trackers for the link quality of the equipment. The sensor that lists the DHCP reservations feeds the [address plan](docs/user-guide.md#address-plan), and the trackers of the EasyMesh access points say when one [goes on without its cable](docs/user-guide.md#an-access-point-that-lost-its-cable). | Which clients does the router see? Which band or access point does it report? Which addresses does it keep? | [![Add TP-Link Router in Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=tplink_router) |
| [UniFi Network](https://www.home-assistant.io/integrations/unifi/) | Its client device trackers: presence, the IPv4 address (`ip`) and the host name; for a Wi-Fi client, the network name (`essid`), the band (`radio`) and the access point that serves it (`ap_mac`), found by its MAC address, or asked once when no record carries it. | Which clients does the controller see, at which address, and on which access point? | Enable the integration's device trackers |
| Other router integrations | Their router device trackers, read the same way whatever the integration: presence and, when the tracker publishes them under these attribute names, the IP address (`ip`), the host name (`host_name` or `hostname`), the wired or Wi-Fi connection (`connection` or `connection_type`), the band (`band` or `frequency_band`), the Wi-Fi network name (`ssid`) and the signal (`signal`, `rssi` or `signal_strength`). An integration that writes any of it another way, or that names the access point of a client, needs a [connector](docs/connectors.md). | Which clients does the router see, and what does it say about each? | Enable the integration's device trackers |

Each source can be turned off for Network Center alone in **Configuration → Network sources**: the integration that provides it keeps running.

### Wi-Fi association and radio band

| Integration | What Network Center uses | What it tells you | Set up |
| --- | --- | --- | --- |
| [ESPHome WiFi Info](https://esphome.io/components/text_sensor/wifi_info/) | Select the device’s connected BSSID text sensor in the equipment settings. | Which configured AP radio serves this ESPHome device? | [Configure WiFi Info](https://esphome.io/components/text_sensor/wifi_info/) |
| Home Assistant Companion App | BSSID of the access point currently serving the phone. | Which known radio is the phone using? | [Enable the BSSID sensor](https://companion.home-assistant.io/docs/core/sensors/) |
| [Network Center Wi-Fi listener](agent/README.md#wi-fi-listening) | What the Wi-Fi listening of an agent says, with no other setting: for each client heard, the declared BSSID it exchanges frames with, the band, and what the client said it can do when it joined (Wi-Fi generation, bands); for each declared radio heard, its channel, channel width and standard, how its network is protected, the aids to roaming and the load it announces (clients, channel occupancy); when you ask for it, how busy each channel is, neighbours included. Network Center writes the BSSIDs it listens to and, when you choose one, the radio it follows. | Which access point serves a client the router sees as wired or names no access point for? | [Install an agent](agent/README.md) |
| [Thread](https://www.home-assistant.io/integrations/thread/) | The channel of the network Home Assistant prefers, the one its Matter devices use over Thread; its keys are never read. | Does my Wi-Fi cover the channel of my Matter devices? | [![Add Thread to Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start?domain=thread) |
| [Zigbee Home Automation](https://www.home-assistant.io/integrations/zha/) | The channel of the Zigbee network it runs; its keys are never read. | Does my Wi-Fi cover my Zigbee devices? | [![Add ZHA to Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start?domain=zha) |
| [Zigbee2MQTT](https://www.zigbee2mqtt.io/guide/usage/integrations/home_assistant.html) | The channel in the message it keeps about itself on the MQTT broker (`<base topic>/bridge/info`), read once at most every ten minutes, for the Wi-Fi advice and the summary of the week; nothing else of it is kept. | Does my Wi-Fi cover my Zigbee devices? | [Configure its Home Assistant integration](https://www.zigbee2mqtt.io/guide/usage/integrations/home_assistant.html) |

A compatible router tracker, such as one from [ASUSWRT](https://www.home-assistant.io/integrations/asuswrt/), can supply network presence. For an ASUS or Tenda access point, a client BSSID matched to a configured radio identifies the access point and its band when mapped. A BSSID or SSID sensor keeps its value while its entity is available, since ESPHome and MQTT publish it only when it changes; a client that sleeps keeps its last known access point, shown with its time.

### Device and service availability

| Integration | What Network Center uses | What it tells you | Set up |
| --- | --- | --- | --- |
| [ESPHome](https://www.home-assistant.io/integrations/esphome/) and the other integrations that publish on change | The connectivity binary sensor of a device (the **Status** sensor of an ESPHome device, for example), chosen as its presence source in the equipment settings. Its state counts while the entity is available, however old it is. For a local integration, the entity turned unavailable means the device is absent; after a Home Assistant start, the device first has its maximum age to announce itself. The unavailable entity of a cloud integration says nothing about the device. | Is this device connected to its integration? | [![Add ESPHome in Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=esphome) |
| [MQTT](https://www.home-assistant.io/integrations/mqtt/) | An entity of an MQTT device (a Wi-Fi signal sensor, for example) chosen as its presence source: a recent message means connected, an entity made unavailable by its last will means disconnected. The interface address the device publishes in a “MAC address” sensor links it to its router tracker in the inventory, and the one in its “IP address” sensor gives its IP address when the router does not. Zigbee2MQTT devices stay behind their bridge. | Is this MQTT device still connected? Which router client is it? | [![Add MQTT in Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=mqtt) |
| [Ping (ICMP)](https://www.home-assistant.io/integrations/ping/) | Connectivity binary sensor for host reachability. | Does this host answer ICMP? | [![Add Ping in Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=ping) |
| [Uptime Kuma](https://www.home-assistant.io/integrations/uptime_kuma/) | Status sensor from a monitor on an [existing Uptime Kuma server](https://github.com/louislam/uptime-kuma). The address a ping monitor bound to an equipment pings completes its IP address when no network source gives one. The response time sensor of a monitor bound as the host reachability of an equipment is read for its link quality. | Which service on this device is down? | [![Add Uptime Kuma in Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=uptime_kuma) |

### Equipment measurements

| Integration | What Network Center uses | What it tells you | Set up |
| --- | --- | --- | --- |
| [Glances](https://www.home-assistant.io/integrations/glances/) | A host's network interface rate (RX or TX), bound as the traffic of that equipment's link. Choose the physical interface that faces its parent, not a container bridge or a virtual interface. | How much traffic crosses this server's link? | [![Add Glances in Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=glances) |
| [Network UPS Tools (NUT)](https://www.home-assistant.io/integrations/nut/) | The UPS output real power in W, when the UPS reports it, bound as the power of the equipment it feeds. Its load in percent, battery and runtime are not network evidence. | How much power does this equipment draw? | [![Add NUT in Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=nut) |

### Internet performance

| Integration | What Network Center uses | What it tells you | Set up |
| --- | --- | --- | --- |
| [Speedtest.net](https://www.home-assistant.io/integrations/speedtestdotnet/) | Download, upload and latency sensors for the WAN summary. | What throughput and latency did the last test measure? | [![Add Speedtest.net in Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=speedtestdotnet) |
| [UPnP/IGD](https://www.home-assistant.io/integrations/upnp/) | The gateway's WAN status binary sensor and its received and sent data rates. | Is the gateway's Internet side up, and how much traffic crosses it? Behind another box, its WAN status only proves the link to that box. | [![Add UPnP/IGD in Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=upnp) |

A router may see the Ethernet uplink of an access point. For a client behind it, verify the last hop before assigning Ethernet.

## What Network Center adds to Home Assistant

Each configured equipment is a Home Assistant device, linked to the devices your other integrations have for the same hardware; what concerns the whole network has a device of its own, **Network Center**. Home Assistant's Recorder keeps the history of their entities. [The devices in Home Assistant](docs/user-guide.md#the-devices-in-home-assistant)

| Entity | For | What it says |
| --- | --- | --- |
| **Connectivity** (binary sensor) | Each equipment | Whether the equipment answers. |
| **Status** (sensor) | Each equipment | Its effective status: online, offline, unreachable, sleeping, maintenance, powered off or unknown. |
| **Branch** (sensor) | An equipment with children, while its branch supervises something | The health of everything below it. |
| **Maintenance** (switch) | Each supervised equipment | Pauses its supervision. |
| **Network presence** (device tracker), **Wi-Fi band**, **Observed access point** (sensors) | Optional, chosen per equipment in the **Tracking and reports** tab of its record | Presence on the network, and for a Wi-Fi client its band and its access point. |
| **Local network**, **Active incidents**, **Internet access** (sensors) | The network | The health of the local network with its counts, the open incidents and the Internet access. |
| **Maintenance**, **Network supervision**, **Automatic discovery**, **Discovery events**, **New device notifications**, **Address sweep**, **Names by reverse DNS**, **Names by mDNS**, **Names by NetBIOS**, **Identification by SNMP** (switches) | The network | Maintenance of the whole network and the nine controls of **Configuration** (supervision, discovery and the questions among the network sources). |
| **Network changes** (event) | The network | Each change of the Journal: a new device, an address, an access point, an intervention. |

For automations, the integration also fires `ha_network_center_incident_opened`, `ha_network_center_incident_updated` and `ha_network_center_incident_resolved` on the Home Assistant event bus and, when **Discovery events** is on, `ha_network_center_device_discovered` and `ha_network_center_source_discovered`. [States and entities](docs/user-guide.md#interpret-states-and-entities) · [Optional entities](docs/network-inventory.md#home-assistant-entities)

## What it does on your network

Network Center is local and read-only.

- It **reads** existing Home Assistant entities, registries and caches and, for the Wi-Fi advice, the channel of your Zigbee and Thread networks (for Zigbee2MQTT, in the message it keeps on your MQTT broker). It never changes the settings of a router, a switch or an access point, and it writes to no entity of another integration.
- The **address sweep** (off by default) stays inside the private IPv4 networks Home Assistant is directly attached to, covers at most 510 addresses and sends one empty datagram per address so that the host resolves it.
- **Reverse DNS** (off by default) asks only the private name server your network gave the Home Assistant host, about private addresses already observed. A public name server is never asked.
- The **identification probes** (each off by default) are the only questions sent to the devices themselves: an mDNS name question, a NetBIOS name question and a read-only SNMP GET (version 2c, community `public`). Each asks only a private address a network reading gives now (a router's client list, a lease, a neighbour) on the networks Home Assistant is directly attached to, never an ignored device, at most once per interrogation cycle per device whatever its address (one day by default, one hour at the shortest, set in Configuration, plus a request by hand), and 50 devices per reading. Nothing is ever written to a device.
- An **agent**, if you install one, asks only the private networks its own machine is attached to, with functions that are all off until you turn them on: one empty packet per address (510 at most), one question a day per device for the names, one ping a minute per equipment you follow, unless you change these rhythms. It never contacts the Internet, looks for no open port and changes no device. Network Center reaches it through your MQTT broker, or calls it on an encrypted connection that answers one key only.
- **Wi-Fi listening** only listens: it transmits nothing and keeps only the frames of the BSSIDs you declared. When you ask for a channel analysis it also measures the others, and gives a percentage and a number of networks per channel, never a name or an address. Network Center sends those BSSIDs, and the radio you ask a listener to follow, to the listener's own command topics. When you remove a device, it also has the listener and the agents forget it and clears the messages they kept about it. It writes nowhere else outside itself.
- The **on-demand diagnostic** of an equipment, started by an administrator, pings that equipment and the gateway, then resolves `www.home-assistant.io` and checks a TLS connection to it. This is the only contact outside your network, and nothing about your network is sent.
- Cards, charts and translations are served by Home Assistant itself: no resource is loaded from the Internet.
- Logs carry counts and classifications, never device names, addresses or identifiers. [Security policy](SECURITY.md)

## Screenshots

[![Synthetic network inventory](docs/screenshots/inventory-en.png)](docs/network-inventory.md)

Every screenshot shows synthetic equipment. Select an image to open it at full size.

| The panel: what needs attention | The backbone, with its addresses |
| --- | --- |
| <a href="docs/screenshots/panel-overview-en.png"><img src="docs/screenshots/panel-overview-en.png" alt="Overview tab of the panel with what needs attention, the information sources and the access points" width="410"></a> | <a href="docs/screenshots/panel-infrastructure-en.png"><img src="docs/screenshots/panel-infrastructure-en.png" alt="Infrastructure tab with the backbone as a table" width="410"></a> |

| Address plan of a network | Radios and Wi-Fi networks of an access point |
| --- | --- |
| <a href="docs/screenshots/address-plan-en.png"><img src="docs/screenshots/address-plan-en.png" alt="Address plan with its ranges, its grid and its findings" width="410"></a> | <a href="docs/screenshots/wifi-radios-en.png"><img src="docs/screenshots/wifi-radios-en.png" alt="Radios and Wi-Fi networks declared on an access point" width="410"></a> |

| Network quality over a period | Link quality of an equipment |
| --- | --- |
| <a href="docs/screenshots/network-quality-en.png"><img src="docs/screenshots/network-quality-en.png" alt="Network quality report with availability, latency and traffic" width="410"></a> | <a href="docs/screenshots/link-quality-en.png"><img src="docs/screenshots/link-quality-en.png" alt="Wi-Fi signal, negotiated rate and response time of an equipment" width="410"></a> |

| What the radios announce | Wi-Fi listeners among the network sources |
| --- | --- |
| <a href="docs/screenshots/wifi-announcements-en.png"><img src="docs/screenshots/wifi-announcements-en.png" alt="Protection, load and roaming aid of the radios of a router" width="410"></a> | <a href="docs/screenshots/providers-en.png"><img src="docs/screenshots/providers-en.png" alt="Wi-Fi listeners with their reception and the radio they follow" width="410"></a> |

| The Journal of a day | What a setting will do, before saving |
| --- | --- |
| <a href="docs/screenshots/changes-en.png"><img src="docs/screenshots/changes-en.png" alt="Journal of the network changes of a day" width="410"></a> | <a href="docs/screenshots/setting-effect-en.png"><img src="docs/screenshots/setting-effect-en.png" alt="Announcement of what a tracking change will do" width="410"></a> |

| The Overview card | Narrow layout in dark theme |
| --- | --- |
| <a href="docs/screenshots/card-en.jpg"><img src="docs/screenshots/card-en.jpg" alt="Overview card with what needs attention and the access points" width="470"></a> | <a href="docs/screenshots/card-en-dark.jpg"><img src="docs/screenshots/card-en-dark.jpg" alt="Vertical schematic on a narrow card in dark theme" width="235"></a> |

| Wi-Fi groups | Filtered device list |
| --- | --- |
| [![Wi-Fi devices grouped by access point](docs/screenshots/wifi-en.jpg)](docs/screenshots/wifi-en.jpg) | [![Offline Wi-Fi devices with their parent branch visible](docs/screenshots/filters-en.jpg)](docs/screenshots/filters-en.jpg) |

| Active incidents | Source diagnostics |
| --- | --- |
| [![Active incident, severity and impact](docs/screenshots/incidents-en.jpg)](docs/screenshots/incidents-en.jpg) | [![Independent HTTPS and DNS service status](docs/screenshots/sources-en.jpg)](docs/screenshots/sources-en.jpg) |

| Sort and enable Wi-Fi sources | Review network inconsistencies |
| --- | --- |
| <a href="docs/screenshots/wifi-sources-en.jpg"><img src="docs/screenshots/wifi-sources-en.jpg" alt="Sort and enable Wi-Fi sources" width="410"></a> | <a href="docs/screenshots/conflicts-en.jpg"><img src="docs/screenshots/conflicts-en.jpg" alt="Review network inconsistencies" width="410"></a> |

| Configure a card in the visual editor | Assemble a network dashboard |
| --- | --- |
| <a href="docs/screenshots/editor-en.jpg"><img src="docs/screenshots/editor-en.jpg" alt="Configure a card in the visual editor" width="410"></a> | <a href="docs/screenshots/dashboard-en.jpg"><img src="docs/screenshots/dashboard-en.jpg" alt="Assemble a network dashboard" width="410"></a> |


## Translations

The cards, visual editors, panel and integration follow your Home Assistant profile language. The cards and the panel use the base language for a regional variant (such as fr-CA → fr), the Brazilian texts for European Portuguese and the Bokmål ones for Nynorsk, and fall back to English. No native speaker has reviewed Brazilian Portuguese, Czech, Danish, Finnish, Hungarian, Norwegian, Polish, Romanian, Swedish and Ukrainian yet: corrections are welcome.

| Language | Code |
| --- | --- |
| Català | `ca` |
| Čeština | `cs` |
| Dansk | `da` |
| Deutsch | `de` |
| English | `en` |
| Español | `es` |
| Français | `fr` |
| Italiano | `it` |
| Magyar | `hu` |
| Nederlands | `nl` |
| Norsk bokmål | `nb` |
| Polski | `pl` |
| Português (Brasil) | `pt-BR` |
| Română | `ro` |
| Suomi | `fi` |
| Svenska | `sv` |
| Українська | `uk` |

GitHub guides are available in [English](docs/user-guide.md) and [Français](docs/fr/user-guide.md). Contributions for additional languages are welcome. [Add a translation](docs/development.md#add-a-language).

## Versions

A version number is the Home Assistant Core version the release was tested on, followed by a revision: `2026.12.0.1` is the first revision tested on Core 2026.12.0. See the [GitHub releases](https://github.com/fbonelle/ha_network_center/releases) for the changes in each version.

## License

Network Center is free software under the [GNU General Public License v3.0](LICENSE): you may use,
study, modify and redistribute it, and any version you distribute stays under the same licence
with its source. The bundled Apache ECharts and ZRender keep their Apache License 2.0 and BSD
3-Clause notices, and tslib its 0BSD notice, at the top of the chart module.

## Development and support

- [Product specification and acceptance criteria](SPECIFICATION.md)
- [Development checks and release qualification](docs/development.md) · [Architecture](docs/architecture.md)
- [Troubleshooting and debug logs](docs/user-guide.md#troubleshooting) · [Report an issue](https://github.com/fbonelle/ha_network_center/issues) · [Security reporting](SECURITY.md)
