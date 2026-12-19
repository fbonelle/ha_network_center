# Network Center

[![Home Assistant Core 2026.12.2](https://img.shields.io/badge/Home_Assistant_Core-2026.12.2-1687ad)](hacs.json) [![Release](https://img.shields.io/github/v/release/fbonelle/ha_network_center?label=Release&color=176b77)](https://github.com/fbonelle/ha_network_center/releases/latest) [![Tests](https://github.com/fbonelle/ha_network_center/actions/workflows/ci.yml/badge.svg)](https://github.com/fbonelle/ha_network_center/actions/workflows/ci.yml) [![Validate](https://github.com/fbonelle/ha_network_center/actions/workflows/validate.yml/badge.svg)](https://github.com/fbonelle/ha_network_center/actions/workflows/validate.yml) [![License: GPL v3](https://img.shields.io/badge/License-GPLv3-34566b)](LICENSE)

<p align="center"><img src="docs/assets/ha_network_center.svg" alt="Network Center" width="120"></p>

**English** · [Français](docs/fr/README.md)

**See how your home network fits together in Home Assistant.** Trace the path to a device, see which access point serves it when the radio is known, and find the devices affected by an outage.

Choose the devices and entities you want to monitor. Explore them in the optional sidebar panel or assemble your own dashboard with **ten independent Lovelace cards**.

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
| Assemble my own dashboard | [Nine cards, visual settings and YAML](docs/cards.md) |
| Understand a branch outage | [Supervision, incidents and maintenance](docs/user-guide.md) |
| Read recorded LAN and Internet quality | [Network quality and alert rules](docs/user-guide.md#network-quality-and-alert-rules) |

## Features

- **Physical topology.** Declare wired, Wi-Fi and mesh links. Associate Home Assistant devices and choose the sources for each node. [Tree YAML reference and tested examples](docs/tree-yaml.md)
- **Nine Lovelace cards.** Place the list, diagram, Wi-Fi and incidents on your dashboard independently, or combine them in a tabbed card. Inspect devices and trace their path from the observer.
- **Inventory.** Bring together the Home Assistant registry, the DHCP cache and the local ARP table, review each match, and compare one day with another. Choose which discovery methods and installed integrations supply data in **Configuration → Network sources**. [Inventory guide](docs/network-inventory.md)
- **Monitoring.** Track reachability, power and link activity. Choose how long each device can be offline before Home Assistant notifies you. Select independent WAN connectivity, throughput and latency sources.
- **Incidents and Journal.** Correlate qualified upstream failures with affected branches, browse resolved incidents and read each day's network changes.
- **Equipment diagnostics.** Inspect the upstream path, individual services and the last 24 hours of the equipment. Test equipment, gateway, DNS and TLS on demand from Home Assistant Core. [Equipment diagnostics](docs/user-guide.md#equipment-diagnostics-and-history)
- **Maintenance and backups.** Pause supervision for a branch or the whole network. Preview YAML changes before applying them and export a backup.

Administrators can [review and apply client placements](docs/user-guide.md#client-placement) individually or paste a client list from a router or access point.

<a id="card-catalogue"></a>

## Which card should I choose?

| Preview | Card and guide | Use | YAML type | Access |
| --- | --- | --- | --- | --- |
| <a href="docs/screenshots/card-en.jpg"><img src="docs/screenshots/card-en.jpg" alt="Overview" width="145"></a> | [Overview](docs/cards.md#overview) | Network health, access points and what needs attention, with five more views in tabs. | [`custom:network-center-overview-card`](docs/cards.md#yaml-overview) | Admin |
| <a href="docs/screenshots/panel-infrastructure-en.png"><img src="docs/screenshots/panel-infrastructure-en.png" alt="Infrastructure" width="145"></a> | [Infrastructure](docs/cards.md#infrastructure) | Read the backbone with its MAC and IP addresses. | [`custom:network-center-infrastructure-card`](docs/cards.md#yaml-infrastructure) | Admin |
| <a href="docs/screenshots/list-en.jpg"><img src="docs/screenshots/list-en.jpg" alt="Device tree" width="145"></a> | [Device tree](docs/cards.md#list) | Find equipment in its physical branch. | [`custom:network-center-tree-card`](docs/cards.md#yaml-list) | Admin |
| <a href="docs/screenshots/diagram-card-en.jpg"><img src="docs/screenshots/diagram-card-en.jpg" alt="Diagram" width="145"></a> | [Diagram](docs/cards.md#diagram) | Trace a link or an outage. | [`custom:network-center-diagram-card`](docs/cards.md#yaml-diagram) | Admin |
| <a href="docs/screenshots/network-map-en.png"><img src="docs/screenshots/network-map-en.png" alt="Network constellation" width="145"></a> | [Network constellation](docs/cards.md#network-map) | See the whole network, each device around its hub. | [`custom:network-center-constellation-card`](docs/cards.md#yaml-network-map) | Admin |
| <a href="docs/screenshots/explorer-en.png"><img src="docs/screenshots/explorer-en.png" alt="Network explorer" width="145"></a> | [Network explorer](docs/cards.md#network-explorer) | Follow one branch from router to client. | [`custom:network-center-explorer-card`](docs/cards.md#yaml-network-explorer) | Admin |
| <a href="docs/screenshots/wifi-en.jpg"><img src="docs/screenshots/wifi-en.jpg" alt="Wi-Fi" width="145"></a> | [Wi-Fi](docs/cards.md#wifi) | Find clients by access point. | [`custom:network-center-wifi-card`](docs/cards.md#yaml-wifi) | Admin |
| <a href="docs/screenshots/incidents-en.jpg"><img src="docs/screenshots/incidents-en.jpg" alt="Incidents" width="145"></a> | [Incidents](docs/cards.md#incidents) | Read the cause, severity and impact. | [`custom:network-center-incidents-card`](docs/cards.md#yaml-incidents) | Admin |
| <a href="docs/screenshots/conflicts-en.jpg"><img src="docs/screenshots/conflicts-en.jpg" alt="Network inconsistencies" width="145"></a> | [Network inconsistencies](docs/cards.md#network-inconsistencies-and-wi-fi-sources) | Compare configured and observed network evidence. | [`custom:network-center-conflicts-card`](docs/cards.md#yaml-conflicts) | Admin |
| <a href="docs/screenshots/summary-en.jpg"><img src="docs/screenshots/summary-en.jpg" alt="Household summary" width="145"></a> | [Household summary](docs/cards.md#summary) | Check LAN and Internet with a household account. | [`custom:network-center-summary-card`](docs/cards.md#yaml-summary) | Household |

The nine topology views require administrator access. With its default settings, Household summary reads the LAN and WAN sensors available to the signed-in account. Selecting a branch with `root` requires access to the administrator topology feed. [YAML for all nine cards](docs/cards.md#card-yaml) · [Options and defaults](docs/cards.md#options-and-defaults)

## Sidebar panel

The sidebar panel is enabled by default. To hide it, open **Settings → Devices & services → Network Center → Configure → Sidebar panel** and turn off **Show Network Center in the sidebar**. The change applies without a restart. Lovelace cards and monitoring remain available, and the integration’s card in **Settings → Devices & services** still opens the panel.

Open **Network Center** in the sidebar using an administrator account. Use the diagram to trace the observer path, or open the maintenance and YAML controls to manage the topology. [Sidebar guide](docs/user-guide.md#use-the-sidebar-panel)

**Journal**, immediately after **Incidents**, opens the daily network change history. **Inventory** holds the device review and the network inconsistencies. **Administration** groups client placement, maintenance, equipment management, YAML import/export and network sources. **Configuration** groups display, supervision, discovery and notifications, network sources and access to native integration options.

## Prerequisites

- **Home Assistant Core 2026.12.2** or later. Each release is tested on the Core version named by its first three numbers.
- An administrator account.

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

### Integration

In **Settings → Devices & services → Network Center → Configure**, add the network devices and set their physical parents. Select the node that represents Home Assistant as the **observer**. For each monitored device, choose its connectivity source and any power or parent-link traffic sensor. Use **Configure Internet (WAN)** to set independent Internet sources. [Integration configuration guide](docs/user-guide.md#configure-the-network)

### Your first topology

1. Add a router as the physical root and an access point as its wired child. Add one Wi-Fi client under that access point if the association is known.
2. Add the device running Home Assistant at its actual position and select it as the observer. For the Wi-Fi client, choose an existing Ping connectivity sensor or Uptime Kuma status entity.
3. Edit a dashboard, add **Network Center Diagram** and select the client. Check its path, its status and the selected source in its details.

## Supported integrations

All monitoring sources below are optional. You can also select compatible entities already available in Home Assistant.

To add support for another box, router, supervision tool or test, see [Adding a connector](docs/connectors.md).

### Native discovery

The optional **NetworkManager** reader reports the host’s active IPv4 gateway and DHCP server identifier via read-only system D-Bus. Configure its use in **Configuration → Network sources**. [Recurring degradation and infrastructure changes](docs/user-guide.md#recurring-degradation-and-infrastructure-changes)

The inventory brings together topology records, the HA registry, the DHCP cache and the local ARP table. A unique MAC can link observations across sources: the MAC address identifies an equipment and its IP address follows what the sources report for it. [How addresses are read](docs/user-guide.md#addresses-mac-ip-and-the-address-sweep). You decide which equipment to supervise, observe or ignore. [Walkthrough and limits](docs/network-inventory.md).

| Source | Contribution | Setup |
| --- | --- | --- |
| Local ARP table | Resolved IPv4 neighbours visible to Core, including unnamed devices | Read automatically when available on Linux |
| Address sweep | The IP address of equipment no source reports: Home Assistant resolves every address of its own private networks (ARP), then reads the table above | Off by default. **Configuration → Operation → Address sweep** |
| Signal sensor of your devices | The Wi-Fi signal a device measures itself, in dBm (the **WiFi Signal** sensor of an ESPHome device, the RSSI sensor of many Wi-Fi devices) | Read from the Home Assistant device linked to the equipment when its router gives no signal, and only when the device has a single such sensor |
| Address sensors of your devices | The IPv4 address a device states in one of its sensors (an **IP address** sensor of an MQTT or ESPHome device, for example), and the address of its configuration page | Read from the Home Assistant device linked to the equipment, while no network source gives an address |
| [Nmap Tracker](https://www.home-assistant.io/integrations/nmap_tracker/) | Existing HA network trackers for the ranges you configured | [![Add Nmap Tracker](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=nmap_tracker) |

[Home Assistant DHCP Discovery](https://www.home-assistant.io/integrations/dhcp/) supplies optional, on-demand suggestions for linking existing nodes to registry devices. Review and confirm each match under **Configure → Review DHCP associations**. [Matching rules](docs/network-discovery.md).

Open a device in the topology and expand its technical details. **mDNS / DNS-SD** shows service types and ports announced for its configured IP (for example, printing on `_ipp._tcp`). **SSDP / UPnP** shows advertised device types, such as a media server. Both use Home Assistant discovery when enabled and require a unique configured IP. **Network interface vendor (OUI)** uses the local aiooui database for globally assigned MAC addresses. These hints describe the interface and services. Reachability, Wi-Fi band and access point use their own sources.

### Routers and network clients

| Integration | What Network Center uses | What it tells you | Set up |
| --- | --- | --- | --- |
| [Orange Livebox](https://github.com/cyr-ius/hass-livebox-component) | Tracked clients, WAN connectivity and the access type from its `link_type` attribute. Optional line measurements such as the received fibre power. Enable wired tracking when needed. | Is the client present? Is the WAN reachable? Fibre or DSL, and how is the line? | [![Install Orange Livebox through HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=cyr-ius&repository=hass-livebox-component&category=integration) · [![Add Orange Livebox in Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=livebox) |
| [TP-Link Router](https://github.com/AlexandrErohin/home-assistant-tplink-router) | Install via HACS and enable device trackers. Depending on firmware, they report client presence, IPv4 address, host name, radio band and access point name; on an EasyMesh network, the access point name needs the integration's “Collect ap_name/signal of EasyMesh clients” option. Where the router gives them, the signal of a Wi-Fi client (dBm) and the rate its radio negotiated are read from the same trackers for the link quality of the equipment. | Which clients does the router see? Which band or access point does it report? | [![Add TP-Link Router in Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=tplink_router) |

### Wi-Fi association and radio band

| Integration | What Network Center uses | What it tells you | Set up |
| --- | --- | --- | --- |
| Home Assistant Companion App | BSSID of the access point currently serving the phone. | Which known radio is the phone using? | [Enable the BSSID sensor](https://companion.home-assistant.io/docs/core/sensors/) |
| [ESPHome WiFi Info](https://esphome.io/components/text_sensor/wifi_info/) | Select the device’s connected BSSID text sensor in the equipment settings. | Which configured AP radio serves this ESPHome device? | [Configure WiFi Info](https://esphome.io/components/text_sensor/wifi_info/) |

A compatible router tracker, such as one from [ASUSWRT](https://www.home-assistant.io/integrations/asuswrt/), can supply network presence. For an ASUS or Tenda access point, a client BSSID matched to a configured radio identifies the access point and its band when mapped. A BSSID or SSID sensor keeps its value while its entity is available, since ESPHome and MQTT publish it only when it changes; a client that sleeps keeps its last known access point, shown with its time.

### Device and service availability

| Integration | What Network Center uses | What it tells you | Set up |
| --- | --- | --- | --- |
| [Ping (ICMP)](https://www.home-assistant.io/integrations/ping/) | Connectivity binary sensor for host reachability. | Does this host answer ICMP? | [![Add Ping in Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=ping) |
| [Uptime Kuma](https://www.home-assistant.io/integrations/uptime_kuma/) | Status sensor from a monitor on an [existing Uptime Kuma server](https://github.com/louislam/uptime-kuma). The address a ping monitor bound to an equipment pings completes its IP address when no network source gives one. The response time sensor of a monitor bound as the host reachability of an equipment is read for its link quality. | Which service on this device is down? | [![Add Uptime Kuma in Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=uptime_kuma) |
| [ESPHome](https://www.home-assistant.io/integrations/esphome/) and the other integrations that publish on change | The connectivity binary sensor of a device (the **Status** sensor of an ESPHome device, for example), chosen as its presence source in the equipment settings. Its state counts while the entity is available, however old it is. For a local integration, the entity turned unavailable means the device is absent; after a Home Assistant start, the device first has its maximum age to announce itself. The unavailable entity of a cloud integration says nothing about the device. | Is this device connected to its integration? | [![Add ESPHome in Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=esphome) |
| [MQTT](https://www.home-assistant.io/integrations/mqtt/) | An entity of an MQTT device (a Wi-Fi signal sensor, for example) chosen as its presence source: a recent message means connected, an entity made unavailable by its last will means disconnected. The interface address the device publishes in a “MAC address” sensor links it to its router tracker in the inventory, and the one in its “IP address” sensor gives its IP address when the router does not. Zigbee2MQTT devices stay behind their bridge. | Is this MQTT device still connected? Which router client is it? | [![Add MQTT in Home Assistant](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=mqtt) |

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

## Screenshots

[![Synthetic network inventory](docs/screenshots/inventory-en.png)](docs/network-inventory.md)

The screenshots and animations show Network Center on Home Assistant Core 2026.12.1 with synthetic equipment. Select an image to open it at full size.

| Overview and physical branches | Narrow layout in dark theme |
| --- | --- |
| <a href="docs/screenshots/card-en.jpg"><img src="docs/screenshots/card-en.jpg" alt="Overview card with infrastructure, devices to watch and access points" width="470"></a> | <a href="docs/screenshots/card-en-dark.jpg"><img src="docs/screenshots/card-en-dark.jpg" alt="Vertical diagram on a narrow card in dark theme" width="235"></a> |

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

The cards, visual editors, panel and integration follow your Home Assistant profile language. The frontend uses the base language for regional variants (such as fr-CA → fr) and falls back to English.

| Language | Code |
| --- | --- |
| English | `en` |
| Français | `fr` |
| Deutsch | `de` |
| Español | `es` |
| Italiano | `it` |
| Català | `ca` |
| Nederlands | `nl` |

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
