# Network Center user guide

[Repository home](../README.md) · **English** · [Français](fr/user-guide.md)

Network Center maintains a declared physical network graph in Home Assistant. It reuses selected connectivity and measurement entities, identifies affected branches, and separates local network health from Internet availability. Discovery reads the Home Assistant device registry, the DHCP cache and the local ARP table. Network Center sends nothing on the network by itself, unless you turn on one of its optional probes (the address sweep, reverse DNS and the identification probes, each off by default) or start the on-demand diagnostic of an equipment.

**Contents**

- [Install the integration](#install-the-integration)
- [Discover network equipment](#discover-network-equipment)
- [Configure the network](#configure-the-network)
- [Add the Lovelace card](#add-the-lovelace-card)
- [Use the sidebar panel](#use-the-sidebar-panel)
- [Interpret states and entities](#interpret-states-and-entities)
- [Addresses: MAC, IP and the address sweep](#addresses-mac-ip-and-the-address-sweep)
- [Address plan](#address-plan)
- [What stops with an equipment](#what-stops-with-an-equipment)
- [Router and Wi-Fi observations](#router-and-wi-fi-observations)
- [Radios and Wi-Fi networks of an access point](#radios-and-wi-fi-networks-of-an-access-point)
- [What your Wi-Fi networks are for](#what-your-wi-fi-networks-are-for)
- [Agents](#agents)
- [Wi-Fi listeners](#wi-fi-listeners)
- [Wi-Fi advice](#wi-fi-advice)
- [Link quality](#link-quality)
- [Place network clients](#place-network-clients)
- [Ports of a switch and end-to-end rate](#ports-of-a-switch-and-end-to-end-rate)
- [Maintenance and recovery](#maintenance-and-recovery)
- [Notifications](#notifications)
- [Network quality](#network-quality)
- [Recurring degradation and infrastructure changes](#recurring-degradation-and-infrastructure-changes)
- [Journal](#journal)
- [The week in a page](#the-week-in-a-page)
- [Equipment diagnostics and history](#equipment-diagnostics-and-history)
- [The last 30 days of an equipment](#the-last-30-days-of-an-equipment)
- [On-demand diagnostics and assisted identification](#on-demand-diagnostics-and-assisted-identification)
- [Network discovery in device details](#network-discovery-in-device-details)
- [Source lifecycle](#source-lifecycle)
- [Delivery and recovery](#delivery-and-recovery)
- [Troubleshooting](#troubleshooting)
- [WebSocket API](#websocket-api)

## Install the integration

[Français](fr/user-guide.md#installer-lintégration)

Each release is tested on the Home Assistant Core version named by the first three numbers of its version. Use an administrator account.

**From the Marketplace.** [Open the repository in the Marketplace](https://my.home-assistant.io/redirect/marketplace_repository/?owner=fbonelle&repository=ha_network_center&category=integration), or add `https://github.com/fbonelle/ha_network_center` as a custom repository of type **Integration**. Download **Network Center**, restart Home Assistant, then [add Network Center](https://my.home-assistant.io/redirect/config_flow_start/?domain=ha_network_center).

**By hand.**

1. From the [latest GitHub release](https://github.com/fbonelle/ha_network_center/releases/latest), download the `ha_network_center-<version>.zip` file and its matching `.zip.sha256` file.
2. Verify the integration ZIP against the checksum before extracting it. On Linux, run `sha256sum --check ha_network_center-*.zip.sha256` from the download directory. On macOS, use `shasum -a 256 -c ha_network_center-*.zip.sha256`.
3. Copy `custom_components/ha_network_center` from the integration ZIP into your Home Assistant configuration directory, preserving that path. Back up the configuration before replacing an existing installation.
4. Restart Home Assistant, then [add Network Center in Home Assistant](https://my.home-assistant.io/redirect/config_flow_start/?domain=ha_network_center). You can also find it under **Settings → Devices & services → Add integration**.
5. On the integration entry, select **Configure**. The sidebar and its API require administrator access. The [tree YAML reference](tree-yaml.md) describes a whole network in one file.

The package includes the integration, card and panel. Home Assistant loads the local frontend resource and sidebar when the integration starts. After updating the files, restart Home Assistant and refresh the browser.

Once the integration files are installed and recognized by Core, you can add, reload, remove and add the configuration entry again in **Settings → Devices & services** while Core is running. Removing the entry deletes its saved network tree and history. Export your tree first if you plan to reuse it. Refresh open dashboards to pick up the frontend change. Marketplace requires a restart to update or uninstall the files of an already loaded integration.

The configuration forms, entities, card and sidebar are available in English, French, Spanish, Italian, German, Catalan, Dutch, Polish, Brazilian Portuguese, Hungarian, Romanian, Swedish, Czech, Danish, Norwegian Bokmål, Finnish and Ukrainian. The card and panel format text, numbers and dates using the Home Assistant profile language, with English as the fallback. In the card and the panel, a profile in European Portuguese reads the Brazilian texts, and one in Nynorsk the Bokmål ones; the forms and the entity names stay in English for those two. No native speaker has reviewed the ten languages from Polish to Ukrainian yet: [report or correct a wording](development.md#add-a-language).

## Discover network equipment

In **Network Center → Administration → Devices**, under **To sort**, review ARP, DHCP and registry observations. Link to an existing record and choose a policy before creating entities. The [inventory guide](network-inventory.md) covers policies, required readings and ambiguous devices.

## Configure the network

[Français](fr/user-guide.md#configurer-le-réseau)

| Setting | What it controls |
| --- | --- |
| **Add a device** or **Edit a device** | Name, type, top of the network or parent, wired/Wi-Fi/mesh/unknown link, family, optional MAC and IPv4 addresses and associated Home Assistant device. |
| Connectivity source | Select a connectivity binary sensor, the status sensor from the official Uptime Kuma integration or an entity of an MQTT device. Leave the source type unset for automatic registry detection. Set the maximum connectivity reading age for each device. The default is 300 seconds. |
| Power | Select an optional observed switch and a power sensor. An off switch can qualify an intentional shutdown. The integration reads it without changing its state. |
| Monitoring policy | Choose importance (normal or critical), sleeping behavior, strict source selection and the grace period before a fault qualifies. Observing a device without raising incidents is its tracking, set in the panel, in the **Tracking and reports** tab of the device's record or with **Tracking…** on a selection of the equipment table; an observed device has no maintenance switch. |
| **Select the observer** | Select the node that represents Home Assistant for the measured path and the schematic. |
| **Add a discovered device** | Select an enabled registry device identified by a network MAC address or a registered device tracker. The form proposes connectivity and power entities when each match is unique, and proposes the source type for recognized Ping or Uptime Kuma entities. Review the physical parent and sources before saving. |
| **Review DHCP associations** | When native DHCP is loaded, compare a node’s configured IP and the cached MAC with a registry device. Confirm one binding after checking the identity. Shared IPs and ambiguous MACs cannot be selected. |
| **Manage hidden devices** | Hide or restore discovery candidates. The choice persists and does not remove nodes already in the tree. |
| **Configure Internet (WAN)** | Independently select connectivity, download, upload and latency entities, and set reading validity periods. The view displays compatible rates in Mbit/s and latency in ms. When the connectivity entity publishes a `link_type` attribute, such as the Orange Livebox integration, the access type (for example **Fibre XGS-PON**) appears in the header and the Internet details. **Line measurements** adds optional entities, such as the received fibre power, shown as Home Assistant formats them. |

Use the parent to represent a confirmed physical link. Leave the parent unset for an unplaced node. A Wi-Fi device without a declared parent can still have a status and appear under Unknown access point.

When an answer cannot be saved, the window names each setting concerned with its section, and says why under the setting; press a line to go there. When the same settings were changed elsewhere while you were typing, nothing is saved and your answers stay in view: **Reload and keep my answers** puts them back in the form and shows the value in force of what changed on both sides, **Reload without them** starts again from what is saved.

### Optional Home Assistant integrations

Network Center can reuse existing compatible entities. Choose these integrations only if you need their sensors.

See the [integration catalogue by use case](../README.md#supported-integrations) for capabilities and setup links.

### Connectivity providers

- **Ping** uses the configured observer and declared physical path to correlate failures. The node details indicate when the observer or a path to it is missing.
- **Uptime Kuma status sensor** uses service monitoring by default. An unavailable service appears in the source details without opening a device outage on its own. Select **Host reachability** when the monitor checks the host itself and a down result should count as a connectivity failure. A pending monitor or a monitor in maintenance provides no fresh connectivity evidence.
- **Legacy Uptime Kuma binary sensors** use host reachability by default. Select **Service monitoring** for an application or service check.
- **MQTT** reads one of the device's own entities, preferably one it publishes often such as its Wi-Fi signal: a message within the reading age means connected; an entity made unavailable by the device's last will means disconnected; an old value without news says nothing. After Home Assistant starts, a device whose entity stays unavailable from the start is given the reading age to announce itself (**Waiting for the MQTT device to announce itself**) before it counts as absent. While Home Assistant's MQTT client is disconnected from its broker, the details read **MQTT broker disconnected** and no device is counted offline for it.
- **Integrations that publish on change** (ESPHome, Shelly and the other integrations whose manifest says `local_push` or `cloud_push`) write a connectivity state again only when it changes. Their connectivity entity counts as current while it is available, however old its last state: “connected” holds until the integration says otherwise. For a local integration (`local_push`), the entity becoming unavailable means the device is absent; after a Home Assistant start, a device whose entity stayed unavailable since the start has the maximum age to announce itself before it counts as absent. A cloud integration (`cloud_push`) also loses its entities when its service or the Internet access is down: its unavailable entity says nothing about the device.

- **Device trackers** count for an equipment without a connectivity entity of its own: its router tracker, the tracker adopted with its Home Assistant device, and the trackers of the reports attached to it, such as an Nmap tracker. A tracker that reported within the reading age counts; a stale, unavailable or disabled one counts neither way. When they disagree the most direct one decides: the router's client list, then a network scan (Nmap, Ping, a Wi-Fi listener), then a phone's position (GPS), even when it says absent. Between two routers, or two scans, the one that sees the device decides: a router lists only its own clients, so the device is absent once none of them sees it any more. Between two positions, the most recent decides. The record's State group says which tracker decided, with the age of its report, and what each other tracker says; **Diagnostics** lists them all in one table, under Path and sources, with their part (decides, in reserve, ignored). When every tracker is stale, the equipment reads without news, its tracker named as the silent source. A tracker that says absent is weak evidence: it opens no incident. An equipment you only observe, such as a phone, a laptop or a TV box, then reads **Away or off**, and its record says when it was last seen; one you supervise reads without news, “away according to its presence tracker”. When the router itself stops answering, nothing says whether the equipment is away: it stays without news. Some integrations tidy up after a while and take out the trackers of clients that are away, by themselves or with a button (TP-Link Router and ASUSRouter do): the equipment keeps its place and its settings, reads as no longer in the router's list, and is read again as soon as it comes back. A connectivity entity chosen in the equipment form stays the only presence source, as before.

Node details separately show the configured provider, reading quality and the source used for the effective status. Power and traffic readings also show failures such as an incompatible unit. Support diagnostics group connectivity quality by provider and omit entity and device identifiers.

### Home Assistant mappings

| Mapping | Behavior |
| --- | --- |
| Device | Link the physical device through the native device picker. Its manufacturer and model appear in details when available. When a device's presence comes from the router tracker adopted with it, linking another device is refused once, with the way to keep that presence: choose the tracker under **Presence**, with the router that reports it. |
| Area and floor | Select an **Area** on the equipment, or leave it empty to follow the linked device’s area. The device Network Center creates is in that area too, and [an area chosen on its page](#the-devices-in-home-assistant) becomes the one of the node. The area registry supplies the floor. |
| Labels | Select one or more native **Labels**. Details combine these with labels on the linked device and on the equipment. Explicit area and label selections also apply to the integration-owned device for Home Assistant targeting. |
| Entities | Select host connectivity, service monitors, power, switch state and traffic separately. WAN sources are configured at integration level. A remote monitor can belong to a different HA device or area. |
| Network connections | Declare the physical parent and link medium. Registry relationships can represent integration bridges and do not establish Ethernet or Wi-Fi cabling. |
| Groups, categories and zones | Groups expose aggregate entities, categories organize individual HA tables, and zones model geographic presence. These have no physical-device location mapping in Network Center. |

Search the device views by room, floor, label, manufacturer or model. Renaming a native room, floor or label updates its display on the next refresh. [Home Assistant organization](https://www.home-assistant.io/docs/organizing/).

In the device form, use **Uptime Kuma services** to select the status sensors for individual services, such as HTTPS and DNS. Each monitor has its own name and status in the device details and uses the configured maximum reading age. Host availability and network incidents continue to follow the connectivity source. Clear a service from the selection to stop displaying it.

Use **Device icon** in the same form to choose a Home Assistant icon, for example `mdi:nas`, `mdi:monitor` or `mdi:cellphone`. Clear the override to restore automatic selection. The integration first checks for a customized connectivity entity icon. For a generic device it also checks representative entities on its linked Home Assistant device. When the available metadata is ambiguous, the device type supplies the icon.

The record keeps health and connection in its header. Addresses, location and monitored services appear below. Open its **Diagnostics** tab, then **Technical details**, for the entities read and the quality of their measurements.

![Device details showing HTTPS available and DNS unavailable](screenshots/sources-en.jpg)

## Add the Lovelace card

[Français](fr/user-guide.md#ajouter-la-carte-lovelace)

[Choose a card, see its editor and browse all options](cards.md).

In a dashboard, choose **Edit dashboard → Add card** and search for **Network Center**. For manual configuration, use the YAML type shown below.

| Lovelace card | YAML type |
| --- | --- |
| Network Center · Overview | `custom:network-center-overview-card` |
| Network Center · Overview without tabs | `custom:network-center-home-card` |
| Network Center · Infrastructure | `custom:network-center-infrastructure-card` |
| Network Center · Device list | `custom:network-center-tree-card` |
| Network Center · Network schematic | `custom:network-center-diagram-card` |
| Network Center · Wi-Fi | `custom:network-center-wifi-card` |
| Network Center · Incidents | `custom:network-center-incidents-card` |
| Network Center · Network explorer | `custom:network-center-explorer-card` |
| Network Center · Network constellation | `custom:network-center-constellation-card` |
| Network Center · Network map | `custom:network-center-map-card` |
| Network Center · Network inconsistencies | `custom:network-center-conflicts-card` |
| Network Center · Household summary | `custom:network-center-summary-card` |

Open the card menu on your dashboard, choose **Edit**, then **Save** your changes. Each of the twelve cards has a visual editor. The advanced filters of a drawing card (areas, labels, devices left out) fold under a section that counts the filters in use; a setting that depends on another, such as the illustration on the header or the link animations on the animations, is greyed out with the reason while the other is off; if the form cannot load, the editor says so and offers to try again and the card's guide. List, Wi-Fi and Schematic let you choose a branch, a family and a device status. Schematic also offers labels, an Internet gateway and a compact layout; Constellation offers the Internet gateway too. Overview combines these settings. Incidents filters by severity. In Household summary, choose the two LAN and WAN sensors available to the viewer.

<a href="screenshots/editor-en.jpg"><img src="screenshots/editor-en.jpg" width="340" alt="Visual editor for the Schematic card in Home Assistant"></a>

![Household summary](screenshots/summary-en.jpg)

**Compact schematic with an Internet gateway**

![Compact schematic](screenshots/compact-en.jpg)

In the sidebar, **Administration → Import and backup** downloads the full settings backup and restores one; in the integration options, **Configure → Save and restore** shows the tree YAML or the full backup to copy. The equipment steps of the integration options sit in their own **Equipment** submenu. The full backup holds the tree and every setting of **Configuration**: the alerts with their rules and recipients, the thresholds, the supervision delays, the discovery and its probes, the network sources, the Internet access and the display. It also holds what you decided: the reports you confirmed or rejected, the devices you excluded or told apart, the networks you refused, and the manufacturers and models you typed. A setting the backup does not name, because it did not exist when the backup was made, stays as it is, and the confirmation counts those. The integration's card in **Settings → Devices & services** opens the panel, even when the sidebar does not list it. Keep your copy private. To restore, paste the YAML, review the changes and confirm. Entities, areas, labels or devices this Home Assistant does not have never block a restore: the confirmation names them, everything else is restored, and **Administration → To do** lists the equipment concerned. An entity that comes back under the same name within 30 days is taken again by itself, so you can restore first and set up your integrations afterwards. You can retrieve the backup taken before replacement. Incident history and active maintenance belong to the running instance. **Remove a device** previews its direct children and the observer. Choose a replacement parent or leave the children unattached.

For a sleeping device, set the expected check-in interval and tolerance: like every delay of the forms, they are typed as a duration (days, hours, minutes, seconds), so a day is one day and not 86,400 seconds. Each proof that the device answers is a check-in: a positive host reading, an answer that still holds (an integration that publishes on change keeps its state for as long as the device is connected) or, for an MQTT device, each message of the entity chosen as its presence. Between two check-ins the status shows sleeping. Once the interval and tolerance expire without one, the status shows an overdue check-in. After restart, the calculation depends on the last available reading.

Add the dedicated schematic with the following YAML.

```yaml
type: custom:network-center-diagram-card
```

The **Overview** card keeps all six tabs and opens on **Overview**: the Wi-Fi access points under their router and what needs attention; **Infrastructure**, its second tab, is the backbone as a table. The **List**, **Schematic**, **Wi-Fi** and **Incidents** cards can be placed side by side. Each card keeps its own filters. The Schematic card provides zoom, a label selector and the observer path. Use the sidebar panel for maintenance and YAML transfer.

![Schematic card in its horizontal layout](screenshots/diagram-card-en.jpg)

The card follows the active Home Assistant theme. The schematic uses flat equipment icons and neutral links. The graph runs left to right on a wide card and top to bottom on a narrow card. The lightly tinted header shows LAN status and a separate WAN summary. Set `illustration: false` for the classic header. Set `animations: false` for a still card. System reduced-motion preferences are honored automatically.

Online status dots pulse gently. To show measured activity on a link, select a **Traffic rate sensor for parent link** when editing the child node. The link pulses only while a recent, positive data rate is available. Zero, stale, missing or incompatible measurements leave it still. The node detail shows the measured rate in Mbit/s.

- **Schematic** and **List** show the declared physical graph. Combine a name, IP or family search with a device status and a link type. The chips under the search are grouped by criterion, **Status** then **Link**, and show how many devices each value covers; each group has its own **All**, the groups combine, **To attach** keeps the Wi-Fi clients whose access point is not identified yet, and selecting an active chip again clears it. Each list row shows the IP address under the name, and the devices known only on their router's network gather in a collapsible row with their count. Matches retain their ancestors so you can see where they connect. The list restores its collapsed branches when you clear the search and filters.
- **Wi-Fi** shows tiles grouped by access point and supports search and status filtering. **Unknown access point** keeps the clients whose access point is not identified yet. A client that does not answer, or sleeps, shows its state and band in place of its address.
- **Incidents** shows active issues and resolved history. Use the **All**, **Minor** and **Critical** chips to narrow either view; active incidents show their count per severity. **Resolved** includes opening and resolution times and the closure reason. Browse the history with **Previous** and **Next**, which appear once it spans more than one page, and **Refresh**. Select a known cause, or **Open the record**, to open the node details; in the sidebar panel the record shows beside the incidents. An open incident whose cause does not answer reads “… is not answering”, with its last answer when known and the equipment above it that still answers; one sentence under the list tells **Maintenance** and **Mark as switched off on purpose** apart.
- Select any equipment to see its own and effective status, reason, confidence, parent, available power, branch coverage, incidents and configured sources. A linked device can be opened in Home Assistant.

| The Overview card | Wi-Fi view |
| --- | --- |
| ![Overview card with the access points and what needs attention](screenshots/card-en.jpg) | ![Wi-Fi tiles grouped by access point in the Lovelace card](screenshots/wifi-en.jpg) |

| Filtered list | Active incidents |
| --- | --- |
| ![Device list filtered to offline Wi-Fi with the physical parent branch still visible](screenshots/filters-en.jpg) | ![Active incident showing severity and impact](screenshots/incidents-en.jpg) |

On a narrow card, the schematic switches to a vertical layout. This capture shows it in dark theme.

<a href="screenshots/card-en-dark.jpg"><img src="screenshots/card-en-dark.jpg" alt="Vertical schematic of the network in dark theme" width="280"></a>

## Use the sidebar panel

[Français](fr/user-guide.md#utiliser-le-panneau-latéral)

The sidebar panel is enabled by default. To hide it, open **Settings → Devices & services → Network Center → Configure → Display** and turn off **Show Network Center in the sidebar**. The change applies without a restart. Lovelace cards and monitoring remain available.

Open **Network Center** from the sidebar. It shares the card's views and adds the quality report, the list of devices, maintenance and YAML transfer.

All screenshots show a synthetic demonstration network.

### The header and the tabs

The header is the same on every tab and reads **N of M supervised devices online**, sleeping, maintained and switched-off devices included in M, adds **N offline** when some do not answer and counts sleeping or maintained devices apart; on a phone it keeps the status and the Internet access, and the tab bar fades on the side where more tabs wait. The header shows **Traffic ↓** and **Traffic ↑**: the traffic at the last reading, not the capacity of the line; measured figures keep one decimal. A latency of 5 seconds or more, usually a speed test that timed out, reads **Failed measurement**. On a phone the header keeps one short line of counts, for example “Attention · 36/39 online · 3 offline · 2 sleeping”, and the Internet access. Equipment without news is counted apart, in orange, never among the offline ones; the state formerly named Unknown reads **No news** everywhere.

The panel has nine tabs and opens on the first: **Overview**, **Infrastructure**, **Network**, **Wi-Fi**, **Quality**, **Incidents**, **Journal**, **Administration** and **Configuration**. A click inside a tab never leaves it: you change tab from the tab bar only. A device shows its record beside the list where the tab has a details column (**Overview**, **Infrastructure**, **Network**, **Wi-Fi**, **Incidents**), over the drawing in the schematic, the constellation and the map, and in a window over the page elsewhere; settings and reviews that belong to another tab open in a window too. A link that opens a page of Home Assistant carries an external-link mark. The panel address names the open view (`?view=wifi`, for example) and, in **Administration** and **Configuration**, the open section and the state of the list of devices: a bookmark or a copied link reopens the same thing. The browser's Back and Forward buttons go through the views and the sections you opened, and give you back the place you were reading and the command you used. While a window is open, Back closes it, after asking about what you did not save. An address naming a view the panel does not have opens the default view and says so.

Filters are grouped by criterion (**Status**, **Link**, **Access point**, **Severity**), each with its own **All**, and the groups combine. While the panel stays open, switching views preserves the current branch, zoom and scroll position. On a phone, device details rise from the bottom of the screen with their actions kept in reach.

### Overview and Infrastructure

[Français](fr/user-guide.md#vue-densemble-et-infrastructure)

**Overview** answers one question: does anything need you? If something does, **To watch** is the first block of the page; when nothing does, it is not there. It reads in groups: the equipment that **does not answer**, the most serious first; the **access points without their cable** (see [below](#an-access-point-that-lost-its-cable)); the equipment **without news**, whose state nothing tells, each line saying what is missing (since when its source says nothing, with the name of that source, or that the source is unavailable in Home Assistant, turned off, still waiting for the device, or absent); what is **to do**; the **devices to sort**; then the **intended** states (sleeping, maintenance, switched off on purpose), which ask for nothing: alone, they do not bring the block, and the header counts them. Once two groups have something to show, the filter beside the title keeps one. Every line gives the IP address of the equipment, or its MAC address when no IP is known. Select a line to read its record on the right.

![Overview in the sidebar panel](screenshots/panel-overview-en.png)

**To do** and **Devices to sort** bring to the first page what waits in **Administration**, so that you do not have to go there to know. **To do** has one line per problem, the most serious first. **Devices to sort** holds in one line with its count as soon as there are several: press it to unfold the list, the device seen last first, and again to fold it. Select a device or a problem to settle it: the window opens over the overview, and the next device follows once you have answered. To answer several devices together, or to search, use **Administration → Devices**. A problem another group already tells, such as a source that no longer answers, is not repeated.

On a wide screen the **Information sources** come next, then the **Wi-Fi access points**, and selecting a device shows its record on the right, in a place that is kept while nothing is selected, so nothing moves. The selected device is outlined wherever the overview names it. On a phone **Wi-Fi access points** comes before the sources, and the record rises from the bottom; **To do** holds in its title too, with its count, until you press it.

**Wi-Fi access points** draws one frame per router, with its access points under it in the order of their names. A repeater plugged behind another one comes under that one. Each line says how the access point is linked, and a bar shows its known clients by band. An access point without a known client stays with a count of zero, and so does a router or an Internet box whose radios you declared.

- **One does not answer:** it says so in red, in the place of its clients.
- **One goes on without its cable:** its line reads **Wi-Fi in place of the cable** in orange (see [below](#an-access-point-that-lost-its-cable)).
- **A channel is loaded:** its band is named in orange, or marked with a triangle where there is little room. This comes from a [Wi-Fi listener](#wi-fi-listeners).
- **Many access points:** they spread on columns, then the first ones show and **See the N others** unfolds the list. Those that do not answer, have a loaded channel or go on without their cable always show.
- **Unattached:** nothing says which router these access points hang from. Open one, then **Edit**, to give its parent.

Select a line to open its record beside the page. The clients a router sees on its network while no source names the access point that serves them are not an access point: while some of them answer, **To do** says so, for example “Devices to place · 3”, and its line opens the window that places them (on a dashboard card, a strip under the access points does); when none answers there is nothing to do, and one quiet line under the access points reads “Router network: no client to place. 4 absent clients (3 offline, 1 sleeping or in maintenance) have no known access point for now.” When the TP-Link Router integration does not report the serving access point, the line **Network sources** of **To do** says so; its window tells which option to turn on, or, when that option is already on, that its collection stopped and the integration needs reloading, and opens the integration.

An observed device whose state is unknown is left out of **To watch**.

**Information sources** shows everything Network Center reads, in six groups around it: **Who is connected**, **Addresses**, **Names and makers**, **Internet access**, **Traffic and power** and **Home Assistant devices**. Each source has a mark, by its shape as well as its colour:

| Mark | Meaning |
| --- | --- |
| Green dot | **Active**: it answers. |
| Orange diamond | **No longer answers**, for more than ten minutes. A source of several connections says how many fail. |
| Blue half dot | **Silent**: it is turned on and answers, but gives nothing. For example a scanner whose trackers are all turned off in Home Assistant, or an integration no equipment uses. |
| Hollow ring | **Turned off** in Network Center. |

Select a group to read, on the right, what each of its sources brings or why it says nothing, with its switch, which applies at once. **Open the integration**, at the end of the line of every integration, leads to its page in Home Assistant, where its settings are. On a phone, the block comes last, as its counts alone; **See the details** opens the same page.

When a source no longer answers, **To watch** shows it first, on one line that stands for all the devices it leaves without news; select it to see them. The Journal notes the failure and its end, under **System**. No notification is sent.

![A source that no longer answers, with its detail](screenshots/information-sources-en.png)

#### An access point that lost its cable

An access point of a mesh whose cable is cut, or unplugged, goes on by Wi-Fi. Nothing stops: it answers and its devices stay connected, often more slowly, so the fault can last for weeks unseen. When its router says that it now sees the access point on Wi-Fi, and that has lasted ten minutes, Network Center tells it:

- **To watch** names it, with the time it began, and its line under **Wi-Fi access points** reads **Wi-Fi in place of the cable**;
- its record says it in the place of its link, the drawings show it on a radio link, and the end-to-end rates no longer count on that cable;
- the Journal keeps a line when the cable is lost, and one when it is back, with how long it lasted;
- you are notified as for [an important device that no longer answers](#who-is-told-and-when), and again when the cable is back, unless you chose not to be told of its return.

Three conditions: the access point is declared **wired**, its record has the tracker its router gives it (**Edit → Presence → Client tracker reported by the router**, or the tracker of its Home Assistant device), and that router has seen it on its cable at least once. TP-Link Router says it for the access points of an EasyMesh network. An access point its router always saw on Wi-Fi is a declaration to correct: **Administration → To do** lists it under **Consistency**. If the access point is now meant to work without a cable, declare its link as **Mesh** and the warning goes.

**Infrastructure**, the second tab, is the backbone as one table: gateways, routers, switches and access points, indented under their parent, each with its **MAC address**, its **IP address**, its uplink and what it carries. The search finds any equipment by name, MAC or IP address: the backbone first, then, under **Elsewhere in the network**, the other devices. Select a row to read its record beside the table.

![Infrastructure in the sidebar panel](screenshots/panel-infrastructure-en.png)

### Network tab: the five views

**Network** shows the same tree five ways, chosen with one switch: **List**, **Explorer**, **Schematic**, **Constellation** and **Map**; the tab reopens the view used last, and the older addresses `?view=topology` and `?view=diagram` open the matching view. Each view uses the corresponding Lovelace card under the shared panel header.

The panel fills the available screen height. Its heading and navigation remain visible while the active view scrolls. The list, schematic, explorer, constellation, map, Wi-Fi and Incidents views use their respective Lovelace cards. Inventory holds the device review; Administration provides what is to do (the network inconsistencies and the devices to place among it), the equipment, maintenance and YAML transfer; Configuration manages the display and the network sources. In the two navigation views, **Branch** shows the number of direct connections in view and **End of branch** marks a terminal node. In every view, selecting a device opens its details; the selection follows you between the five views of **Network**, and every other tab keeps its own. On a wide screen, Explorer keeps the details column reserved, so opening details never resizes it. The path to the selection, above the graph or in the record of a drawing, lists its ancestors; a step outside the drawn branch, like the upstream bubble, selects that device and widens the view to include it. Select **Internet** in the schematic or the constellation to read the access type, the WAN measurements and the line measurements.

- Link bends are rounded. Solid edges indicate wired links, dashed edges Wi-Fi or mesh, and dotted edges unknown media. A cable whose speed is declared takes the colour of that speed, stronger and thicker for a faster one; the legend names them. A light runs along the cables that answer, faster on a faster link. Unattached nodes are shown without edges.
- When a device has three or more Wi-Fi clients, or seven or more devices of any kind, the horizontal schematic groups them as one-line chips in a dashed frame, each with its status dot.
- The schematic opens fitted to its width, with names at their natural size; only a drawing wider than the view shrinks, to 70 % at most. On a large network, when the drawing is taller than the view, the end devices of each parent are folded into groups such as “9 Wi-Fi clients” or “5 wired devices · 1 not answering”, so the whole infrastructure shows at once: select a group to unfold its devices beside it, those that do not answer first, or use **Expand all**; a search, a filter or a selection made elsewhere unfolds the groups concerned. The schematic scrolls down when it is still taller than the view. The icons above the drawing zoom out and in and show the whole drawing, at the same place in the three drawings; the one that shows the whole drawing stays highlighted while it is on. Scroll in either direction, or use arrow keys when the schematic has focus. The legend under the drawing lists the link types and the states shown.
- Use the label selector to show names, IP addresses, or markers alone. Searching highlights matches and brings the first result into view.

![Sidebar schematic with the observer path highlighted](screenshots/panel-en.jpg)

Set **LAN subnets routed by this device** on a gateway or router to group unassigned Wi-Fi clients under their network. A dotted connection means the access point is unknown. A declared parent or a unique access-point estimate takes precedence.

To estimate Wi-Fi attachment, edit the router, gateway or access point and enter one or more space-separated IPv4 CIDR networks in **Wi-Fi client subnets**, such as `192.0.2.0/24 198.51.100.0/24`. Set the client link to Wi-Fi and enter its IPv4 address. The Schematic and Wi-Fi views label a unique match as **Wi-Fi estimate from IP**. A manually selected parent takes precedence. A shared or overlapping subnet leaves the client unassigned. An IPv4 address alone gives no indication of roaming within a shared subnet. Estimates only affect the display.

On a wide screen, **Schematic**, **Constellation** and **Map** give the drawing the whole width: the search, **Display** and the zoom stand on the line of the views, at the same place in all three, and the record of the device you select opens over the right side of the drawing, which slides just enough for that device to stay in sight. A drawing has no scrollbar: drag it with the mouse or a finger; where it goes on beyond its frame, the edge fades with an arrow. The schematic fits its frame each time it is shown again; a tall drawing opens where the most devices are in view, with the root chain still visible. On a phone or a tablet, two fingers zoom the schematic and the constellation, and one finger moves them. The last icon of the bar gives any of them the whole screen, and the same icon brings the page back; turn the phone round and the drawing follows. **Map** goes further: it answers the same gestures as Home Assistant's own maps, and every device can be moved ([Network map](cards.md#network-graph)). In the constellation, hold an access point or a switch, then slide, to move it with its ring. In **Constellation**, while some clients answer without a known access point, a button on the line of the views counts them (**3 clients to attach**) and asks about each of them, as described under [Clients without a known access point](#clients-without-a-known-access-point); on a phone the button stands at the foot of the drawing. In **List** and **Explorer** the view switch shares its row with the explorer path and, once a device is selected, **Attach to…**; in the drawings, and on a phone in every view, it waits in the record, behind **More**.

Scrollbars stay out of the way: only the zone under your mouse shows its own, a thin one.

In the explorer each row starts with the IP address of its equipment, or its MAC address when no IP is known.

![Network explorer in the sidebar panel](screenshots/panel-explorer-en.png)

### The record of an equipment

Select a node to open its details. **Observer path** highlights the declared physical route from the observer. A disconnected node shows that no declared path is available. The record reads in titled groups, **Addresses**, **Location**, **Hardware** and **State**; where a value comes from, or when it was read, stands on a second, quieter line. Its footer is one row: **Maintenance…** and **Edit** stay in view (in a narrow column **Maintenance…** moves into **More**), and **More** holds the other commands: attaching the device to another parent, declaring it switched off on purpose or withdrawing that declaration, opening it in the other views of **Network** (**Show in explorer**, **Show on schematic**, **Show in constellation**, **Show on the map**), opening its device in Home Assistant and, last, [removing it](#remove-equipment). Outside the **Network** tab the record gives the **Upstream path** of the device instead of the other views.

Each device has one record, whatever opens it. It reads in tabs: **Overview**, **Tracking and reports**, **Diagnostics**, **Last 24 h** and [**Stability**](#the-last-30-days-of-an-equipment), with [**Impact**](#what-stops-with-an-equipment) for an equipment others are attached to. In a device's details, **Attach to…** opens the same dialog as the table, on the current parent; it stands on the line of the views in the list and the explorer, and behind **More** everywhere else.

**Tracking and reports** holds what you decide about the device:

- **its tracking**: supervise it, only observe it or ignore it;
- **what is published in Home Assistant**: each switch creates an entity, for your automations and your dashboards. The record shows this information in any case, so leave them off if you do not need them elsewhere;
- **who sees it**, with the reports attached to it and the way to [take one apart](network-inventory.md#resolve-duplicate-equipment);
- **Merge with another record…**, which compares it with another device of yours.

A change waits for **Save**, which then stands at the foot of the record with what it will do. You may look at another tab meanwhile; closing the record before saving asks whether you want to **Continue editing** or **Discard the changes**. Every window where you type or choose something does the same, the edit form included.

### Wi-Fi tab

In **Wi-Fi**, each group has one title, the access point or the router network whose access point is still to identify, and says where its attachment comes from (reported by the access point, estimated from the IP address, the last access point known, known only on the router network, or declared in the tree); an access point appears once, and when its clients come from different evidence the line names each with its count; a group whose access point is unknown offers **Choose the access point of these N clients**. A client shows its name and its signal, then its whole address and its band; one that does not answer shows its state instead of its band.

One line stays above the list: **Clients**, **[Networks](#what-your-wi-fi-networks-are-for)** or **[Advice](#wi-fi-advice)**, the number of clients with a weak signal (select it to keep only those), the search, **Display** (the filters by state and by access point, and what the levels of a signal mean) and the order, by name or by signal. When you open a client, it stays where it was on the screen while the list narrows beside its record.

### Quality tab

**Quality** holds the network quality report (availability, outages, latency and traffic over 1, 7 or 30 days, drawn hour by hour or day by day); its **Traffic ↓** and **Traffic ↑** are means over the period.

### Incidents tab

While incidents are open, the **Incidents** tab carries a count, orange while all are minor and red as soon as one is critical; each incident shows what happened to its cause, for how long, and offers **Maintenance…** and **Mark as switched off on purpose**; the **Active** filter carries the count of open incidents. **Open the record** shows the device's record beside the incidents, without leaving the tab. When a device stopped answering before the integration kept its last answer, that answer is read once from Home Assistant's history. A device switched off on purpose leaves the incidents and counts as powered off until it answers again; its details offer **No longer switched off on purpose**.

### Administration tab

**Administration** is the network workshop, in three sections: **To do**, **Devices** and **Import and backup**.

**To do** holds one card per problem, and each card opens the window that settles it, over Administration. Its cards stand in two groups:

- **About your equipment**: devices that have not answered for more than several days (3 by default, set under **Configuration → Supervision**), which the window lets you declare **Switched off on purpose** one by one or all at once; [access points a router names](#an-access-point-the-router-names) and no record answers to; **Devices to place** (Wi-Fi clients without a known access point, clients seen on a cable without knowing where, devices whose link nobody knows); what the network contradicts of your declarations; missing addresses, names to give, access points to complete, the address plan and what Home Assistant no longer holds;
- **About the installation**: recipients that did not get their [alerts](#notifications), alerts that do not leave Home Assistant, a sensor of the Internet access that is missing, a router that [names the wrong access point](#wi-fi-listeners), network sources to check, an [agent or a Wi-Fi listener](#wi-fi-listeners) or Network Center to update, a new network an agent stands on.

![To do, one card per problem](screenshots/to-do-en.png)

**See…** lists the equipment of a card in a window: a name opens its record, and each line has its own command. The window follows the network while it is open, and says so once nothing is left.

![The window of a card](screenshots/to-do-window-en.png)

**Devices** is [the one list of your devices](#the-list-of-devices): those that wait for an answer, those you configured and those you ignore.

Attaching devices has no section of its own: the devices that wait are the **Devices to place** card of **To do**, a selection of the configured devices is attached from its bar, and a pasted list of addresses is taken from that card (**From a list…**) or under the table of the configured devices, all in the same [placement window](#client-placement). **Import and backup** takes a YAML file or a pasted document, exports the network tree and downloads or restores the full settings backup. It also makes [the network file to print](#network-file).

The equipment editor groups its fields in sections, identity and position first, and says under each setting what it does and what happens when it is left empty. It shows a section only where it applies: no Wi-Fi client section for network equipment or a wired link, no alerts for observed equipment, and **Network served** for access points, routers and gateways only. What an equipment **broadcasts** (radios, network names, BSSIDs) is not in this form: it is described in **Edit radios and networks…**, in its record, and only there.

### The list of devices

**Administration → Devices** is one list of every device Network Center knows. Each device is there once, in one of three states, each with its count:

- **To sort**: what waits for your answer, the new devices and the questions about a device that may be one you already have;
- **Configured**: your equipment, from the root to the clients;
- **Ignored**: what you chose to leave out.

Beside them, three dashed shortcuts show a part of your configured devices, each with its count: **Paused**, **[Updates](#equipment-updates)** and **To place**. The list opens on **Configured**, then on the state you left it on; **N to sort**, beside **Devices**, opens the devices to sort directly. The network inconsistencies are reviewed from **Administration → To do**, and what changed between two dates is the **Comparison** view of the **Journal**.

The columns are the same in the three states: the device, its addresses (the IP address over the MAC address), what it is attached to, its tracking and who sees it. The tracking gives the state of the device as a label (**To sort**, **Supervised**, **Observed** or **Ignored**) and, under it, the question a device to sort asks you, for example **The same device as “NAS”?**, or how the presence of a configured one is read. On a phone each device stacks: its name, then the rest under it.

One line of tools stands above the list: the search, **Filters**, **Run discovery**, **Configure discovery…** and **Add a record…**, which opens a blank record. The search looks in the three states at once, and each state says how many devices it found. Under the tools, one sentence says when the last and the next discovery run and how many changes the last one found. On a computer all of this stays in place and the list alone scrolls; on a phone the whole page does, and **Configure discovery…** and **Add a record…** wait behind **⋯**.

![The devices to sort](screenshots/inventory-list-en.png)

**To sort.** Press a line to open its record. Under the name stands the manufacturer; without a reported one, the vendor of the network interface is named, with its origin. A device whose MAC address is private (made up by a phone or a watch, and liable to change) says so, and new devices of one name that only carry private addresses share one line that unfolds them. A new device that several integrations report shows **once**, under the name that says the most, with all its sources: your answer is for all its reports. The record opens in a dialog above the list, a bottom sheet on a phone, with **Previous** and **Next** to go through the devices to sort without closing it; a report that shares a MAC with a single possible equipment is accepted on its own and shows under that equipment, where **Dissociate** rejects it; a new address next to one of a configured router, switch or access point waits there as a probable interface, with **Attach to it**. You can take your time: the network goes on living behind the record, and your answer is refused only when the device itself changed meanwhile. The record then says that nothing was saved and shows what the device is now.

**Several at once.** Tick several new devices, or all of them with the box above the list, and answer once for all: **Add…** with one tracking, **Associate…** with one of your devices, **Ignore** or **Remove…**. A question about a device you may already have is answered on its own. If one device cannot be saved, the others are, and it stays ticked.

**A search keeps what you ticked.** The bar counts the ticked devices the search hides (**3 selected · 2 hidden**) and stays there even when nothing matches. Press that count to see the whole selection, untick a device or **Keep only those shown**. A command that would reach a hidden device names them first and asks: **Only those shown** or **The whole selection**. Nothing is sent until you answer. The configured devices work the same way.

![Three devices to sort answered together](screenshots/device-sorting-en.png)

**Configured.** Every configured device from the root to the clients, with what it hangs from, its tracking, how its presence is read and its own settings; a device without a declared parent names the access point an observation places it under, with the origin of that placement, or the network of its router; a line opens the record of the device, where **Edit** opens its settings, and a selection can be attached to another device with **Attach to…**, given another tracking or put in maintenance at once; **Remove…** [removes the selection](#remove-equipment). The selection bar stays at the bottom of the view while the table scrolls. Under a switch, the move offers no Wi-Fi link. A device added from the devices to sort with its router tracker joins its router's network at once, with that tracker as its presence, and waits among the devices to place.

![The configured devices, one of them ticked](screenshots/administration-en.jpg)

In the last column, **who sees a device** opens the same record on its **Tracking and reports** tab. The record stands over the list: closing it brings you back to the line you came from.

**Paused.** What is paused on purpose: the devices under maintenance, each with its end and what it covers below it, and those you declared switched off. Tick them to **Extend by one hour**, **End now** or **Withdraw the declaration**. The maintenance of the **whole network** is under the list. To pause something, tick it among the configured devices and choose **Maintenance…**; it is offered only where it pauses something: supervised equipment, or equipment that carries supervised equipment.

![What is paused, with its end and its commands](screenshots/paused-devices-en.png)

**To place.** The devices the **Devices to place** card of **To do** counts, in the same table: tick some of them and use **Place…**.

**Ignored.** The one list of ignored devices: it includes the devices left out of discovery in earlier versions, and each line has **Stop ignoring it…** and **Remove…**.

### Equipment updates

![The updates of the equipment: one to install, one being installed, what is up to date and what Home Assistant does not know](screenshots/equipment-updates-en.png)

**Administration → Devices → Updates** gathers the updates of your equipment in one place, or of the devices your search names:

- **what is to install**, with the version installed and the one available; **See in Home Assistant** opens the update, from which you start it;
- **what is up to date**, a version you chose to skip in Home Assistant being named;
- **what Home Assistant does not know**, with the version when it is known.

Network Center reads the update entities of Home Assistant, whatever the integration they come from: many cameras, storage servers, Zigbee gateways and access points have one. It looks at the device linked to the record and at the others that carry the same MAC address. An equipment without such an entity is listed as not known: Network Center does not search the web for a version and guesses nothing. If your integration has an update entity that is turned off, turn it on in Home Assistant to see it here.

Nothing is installed from Network Center, and it sends no notification about updates: Home Assistant already tells them in its own settings.

<a id="network-file"></a>

### The network on paper

![First page of the network file: the order of a restart, what is plugged where, the Wi-Fi networks and the addresses](screenshots/network-file-en.png)

On the day of a failure, Home Assistant may not be there to help. **Administration → Import and backup → A network file to print** puts the essentials on paper:

- **in what order to restart**: what gives the Internet access, the routers, the switches from the top down, the access points, then the equipment Home Assistant runs on;
- **what is plugged where**, with the speeds and the ports you declared;
- **the Wi-Fi networks** you declared, and which equipment broadcasts them. Never a password: Network Center does not know any;
- **the addresses**: how many are reserved, dynamic or free, then every equipment with its room and its addresses, and the address plan.

Everything comes from what you declared: a part nothing is known of is left out. Fill in the parent of each equipment, its room and, in **Configuration → Supervision**, the equipment the network is watched from, and the file says more.

**Print…** opens the print window of your browser. **Download the PDF** keeps a file instead. On an iPhone, in Safari or in the Home Assistant app, the button reads **Share the PDF…** and opens the share sheet, where **Print** is; the Home Assistant app on Android puts the PDF in your downloads. The file is made on your device: it is sent nowhere and Network Center keeps no copy. It names your devices and their addresses: keep it at home.

### Configuration tab

**Configuration** holds the settings shared by every user in seven sections listed on the side with their summary (one strip that scrolls sideways on a phone), and a search that opens the section holding a setting: **Supervision** (whether the network is watched and from where, then durations with their unit, “Changed · 2 min by default · restore” under a value that differs from its default, one bar that saves the edits together), **Discovery** (the search for new devices and its scope), **Network sources** (see [Network sources](#network-sources)), **Agents** (what sees the network from another machine: their functions, how they are reached, and the radio a Wi-Fi listener follows, see [Agents](#agents)), **Notifications** (everything that is sent: who is told, when and of what, see [Notifications](#notifications)), **Thresholds** (what counts as good, slow, old or unstable, see [Thresholds](#thresholds)) and **Display**, whose **Colours** choose between the integration's teal and the Home Assistant theme; a colour set in a card wins over both. A block says what belongs to this device alone, and a link opens the integration options. Beside its title a section says when its settings apply at once; where some wait for **Save**, each block says so.

## Interpret states and entities

[Français](fr/user-guide.md#interpréter-les-états)

- Each configured node has a Home Assistant device with connectivity, status and maintenance entities. A branch sensor appears when a node has a physical child and its branch holds at least one supervised equipment: a branch where everything is only observed has nothing to summarize, so its sensor is withdrawn (the Journal says so) and comes back with supervision. Parent relationships are visible in the device registry, and renaming a node preserves its entity identifiers.
- The LAN summary counts observed and supervised nodes separately. Ignored nodes, sleeping devices, planned power-offs and maintenance are excluded from the supervision denominator. Its `counts` attribute holds `total`, `supervised` (equipment in the supervision denominator) with one count per status, `known` (supervised equipment whose state is decided), `observe_only` (equipment whose tracking is Observe), `sleeping`, `powered_off` and `maintenance`. Since 2026.12.2.3, `known` and `observe_only` replace the former `observed` and `ignored`, whose names said something else than what they counted: update a template or an automation that reads them. A local, non-critical fault can affect its branch while the LAN remains operational.
- The connectivity entity of an equipment is unknown only when nothing is known. A sleeping equipment, or one switched off on purpose, reads disconnected; under maintenance the entity keeps showing what is really read; while a new failure waits for its grace period, the last value stands. The optional presence tracker reads away once the router, or the equipment's own reachability source, says it is away. The band and access point entities of an equipment that cannot be on Wi-Fi (a switch, or a device behind a declared cable, that no source ever saw on Wi-Fi) are withdrawn by themselves, with a line in the Journal.
- **A setting never invents an event.** Renaming an equipment, moving it, changing its link, its importance, its grace period or its absence delay leaves its state, its incident and its absence alert as they are. Changing how its presence is read (its presence entity, its maximum ages, its intermittent connection settings, its trackers, its tracking) reads it again at once from what Home Assistant holds, without passing through an unknown state. If that gives another state, the Journal tells it once as an intervention, “State following a setting”; the incident it ends is closed “following a setting”, and no return notification is sent. Resuming a paused supervision works the same way: every equipment keeps its state and is read again at once.
- **A pause freezes what is read, not what you decide.** While supervision is paused, the devices keep the state they had when it began; they are read once more only if you change what is read (the tree, a source, a threshold, the sensors of the Internet access) or when Home Assistant restarts; an integration that is slow to come back after that restart is read as soon as it answers. A maintenance you start, extend, end or undo, a device you declare switched off and the settings you change show at once, in the panel and on the Home Assistant switches, and a maintenance ends at its hour. No incident opens or closes until you resume.
- **The panel says it before you save.** In the equipment form and in the **Tracking and reports** tab of a record, a block named **On save**, just above the buttons, tells what the change you are about to save will do: the state the equipment will take and why (“Garage camera will go from Offline to Online: the new source answers right now”; for an equipment that would be left without news, why: its source is unavailable in Home Assistant, or has given no measurement for a while), and what becomes of its incident (closed “following a setting”, or opened at once; while supervision is paused, the state alone, since no incident opens or closes until you resume). In **Administration → Devices**, the tracking of a selection says the same before **Apply**: how many open incidents it will close or open, naming up to three equipment. It appears only when saving changes the state or opens or closes an incident, and it is computed by the integration exactly as the save will be, from what Home Assistant holds at that moment. A second block appears as soon as you choose a presence source that publishes on change only (ESPHome, for example): its last value holds while the entity is available, so the maximum age does not apply to it; for a cloud integration, the entity becoming unavailable says nothing about the device. Nothing is blocked and no confirmation is added. The native Home Assistant options show no announcement: the Journal tells the change afterwards.

  ![The Tracking and reports tab announcing what observing a synthetic printer will do](screenshots/setting-effect-en.png)

  ![Tracking of a selection announcing the incident it will close](screenshots/tracking-selection-effect-en.png)

- WAN has its own status sensor. A loss of Internet access does not change the LAN's health. Missing measurements appear as unavailable rather than zero.
- Incidents are correlated from qualified failures. If a later qualified upstream outage explains a downstream incident, the devices move into the upstream incident and the downstream incident closes with the correlation reason. Maintenance suppresses notifications in its scope. A persistent fault goes through its grace period again after maintenance ends.

**Live readings.** The cards update when Home Assistant reports a change from a configured source. Multiple cards share a connection. Source freshness, grace periods and maintenance expiry are also checked every five seconds. The update rate of each physical measurement depends on its source integration.

### The devices in Home Assistant

Each configured equipment has a page under **Settings → Devices & services → Devices**, like any device.

- **Its manufacturer and model** are those of its record, and **Visit** opens that record in Network Center.
- **Linked devices** lists the devices your other integrations have for the same hardware (your router, UPnP, Nmap…), and their pages list this one. Home Assistant links them by the MAC addresses of the record: an equipment without one, such as an unmanaged switch, cannot be linked.
- **Its name and its room are the same on both sides.** Change them on that page or in Network Center: the last change wins. An equipment without a room of its own is in the room of the Home Assistant device it is linked to, and follows it.
- **Remove device** removes the equipment as **Remove…** does in Network Center. Home Assistant only asks you to confirm: when other equipment depends on this one, it is refused with a sentence that sends you to Network Center, whose [removal window](#remove-equipment) asks what becomes of the rest.
- **Download diagnostics** gives what Network Center reads and decides of this equipment, without its name, its addresses or your network names: you can join it to a report.

One more device, **Network Center**, holds what concerns the whole network: the state of the local network, the open incidents, the Internet access, the network changes, the maintenance and the nine switches of **Configuration** (supervision, discovery, the address sweep and the questions asked to the devices).

## Addresses: MAC, IP and the address sweep

[Français](fr/user-guide.md#adresses--mac-ip-et-balayage)

The **MAC address identifies an equipment**; its **IP address follows** whatever the sources report for that MAC. Every record, and every window about one equipment, starts with the MAC address, then the IP address with its source. You never have to keep an IP address up to date: when the router hands out another one, the record takes it and the Journal says so once.

Network Center reads the address, most direct source first, from:

1. the network itself: a client the router reports as present, a DHCP lease Home Assistant saw, the ARP table of the Home Assistant host;
2. the device, when it states its own address in a Home Assistant sensor (many MQTT and ESPHome devices publish an **IP address** sensor);
3. the last address the router gave for a client it no longer reports;
4. the host an **Uptime Kuma** ping monitor bound to the record pings;
5. the address of the device's configuration page.

An address you type in **Edit → Addresses** is used until a source reports one, then replaced. An equipment that does not answer keeps its **last known** address, with the date it was last observed on the network (a router remembering it is not an observation). When the router hands that address to another device, the equipment gives it back and takes its next address when it returns; an address you typed stays.

An equipment that **answers without a known MAC or IP address** says so in orange on its row and in its record, and **Administration → To do** lists it. Two ways to complete it: turn on the address sweep below, or type the address in the record. An **unmanaged switch** has no address of its own: tick **No network address (unmanaged switch)** in its form and it is never asked for one. A device on the network of a box or a router that Home Assistant is not connected to is not asked for its IP address either: nothing here can read it, and its record says so with the name of that network. You can still type it, and it fills in by itself once an integration of that box gives it.

**The address sweep** finds the IP address of equipment that no source reports. It is **off by default**: turn it on in **Configuration → Network sources → Addresses → Address sweep**. At each reading, Home Assistant then resolves every address of its own private networks and reads the answers from the same ARP table as before:

- it stays inside the private IPv4 networks Home Assistant is directly attached to, and never goes beyond them; the networks of containers are left out;
- it sends one empty datagram per address, which makes Home Assistant ask “who has this address?” (ARP). No port is opened and no device is logged into;
- networks that together hold no more than 510 addresses are asked whole, whatever ranges you declared;
- larger networks are not swept, and the switch then says so, unless you declared their address ranges in the [address plan](#address-plan): the sweep then asks those ranges and the addresses already known outside them, and the limit of 510 applies to what is asked;
- it needs the **ARP** source, in **Configuration → Network sources**;
- when Home Assistant runs **in a container without the network of its machine** (Home Assistant then shows a repair about its network), it only sees the network between the containers, not the one of the home: nothing is swept and the switch says so, the questions asked of the devices are unavailable, and the other containers are not listed as devices. Give the container the network of its machine (`network_mode: host`), or install an [agent](#agents) on that machine: it sees the home network.

The period of the readings, 5 minutes by default, is set in **Configuration → Network sources → Addresses → Read the addresses again every**. Turning the sweep on, or changing that period, starts a reading at once. Beside its switch, the sweep then says what it does: the addresses asked at each reading, how many answered, and how many of those belong to a device the inventory does not know yet. The same switch exists as a Home Assistant entity, **Address sweep**, for your automations.

**Administration → To do** follows what the readings leave to you:

- **Missing addresses.** When several switches answer without any address, **Declare N switches without an address** names them and declares them all at once; **Undo** withdraws it. An equipment whose IP address is outside the networks Home Assistant is attached to sits **behind a router**: no reading can give its MAC address, so the card and the record ask you to type it.
- **Addresses a source no longer gives.** A router that lists equipment as present without its IP address for more than a day is named, with the equipment concerned and how many of them it gave an address for before. Check that integration, or reload it.
- **Home Assistant device not found.** When the Home Assistant device a record is linked to no longer exists, the record follows by itself the device that takes its place: the same device once its integration creates it again, else the single device that carries one of its MAC addresses. The Journal says so. This also works when the integration is removed and set up again later: the record keeps for 30 days what it lost and takes it back when it returns. A record linked to a device this Home Assistant never held (after an import, for example) is listed here when no single device can take its place; opening it lets you choose its device again.
- **Source not found in Home Assistant.** When Home Assistant deletes an entity a record reads (its presence source, a power or traffic sensor, a tracker, an SSID or BSSID sensor, a service), the record follows by itself the entity that certainly replaces it: the same entity created again by its integration, or the single one of that integration created under the same name. The Journal tells both cases. When nothing certainly replaces it, the record is listed here with what it lost: open it to choose another source, or select **Got it** to give it up. As long as you have not, the record takes the entity back by itself for 30 days if its integration creates it again; once you have, you choose it again yourself. The equipment of a restored backup whose entity is not here are listed the same way.
- **Internet access (WAN).** Home Assistant does not have one of the sensors chosen for the Internet access. **Change…** opens the form that chooses them.
- **Ignored records no longer seen.** This one is told by the list of devices, under **Ignored**: an ignored record no source has seen for 30 days is offered for removal; a tracker that still locates the device (a GPS, or a Bluetooth tracker that has it at home) counts as a source that sees it, even without an address. **Review and remove…** names each one and [removes](#remove-equipment) only those you leave ticked. Nothing is ever removed automatically.
- **Backbone addresses that changed.** A gateway, router, switch or access point (or any equipment others are attached to) whose IP address changed in the last 7 days is listed with both addresses: probes, port forwards and bookmarks may still aim at the old one. **Got it** takes the card away; the Journal keeps its line, marked **backbone**.

To be told when it happens, turn on **Configuration → Notifications → The IP address of a backbone device changes**. The alert is **off by default** and goes to the common [recipients](#notifications); if you gave it one of its own earlier, the section names it and offers **Use the common recipients**. One notification is sent per change, with both addresses and how many devices depend on that equipment; an equipment under maintenance raises none, and a first address is never a change. The Journal line then also says **alert sent**.

**Manufacturer and model** are filled in automatically from the most precise source: the Home Assistant device linked to the record, then what a router or another integration reports, then what the device declares over SNMP when that probe is on, then the vendor of the MAC prefix. A supervision tool such as Ping or Glances gives its own name to the devices it watches: it is not taken for a manufacturer. Some prefixes are shared by several makers and name none: the record then shows no manufacturer until a source gives it or you type it. When a more precise source appears, the record is updated at once and the Journal says so once the new identity has held for the stable time of the Wi-Fi changes (ten minutes by default), twelve times a day at most for one device: a source that hesitates between two models does not fill the Journal; when one reading updates several equipment, the Journal gives one line that counts and names them. In the inventory, a manufacturer read over SNMP or deduced from the MAC prefix names that origin beside it. A manufacturer or a model you typed in the identification window always wins.

An equipment added before any source named it carries its **MAC address as a name**. When a source later reports its host name, the record shows it and offers **Rename to “…”**; nothing is renamed without you, and **Administration → To do** lists those equipment.

**Names by reverse DNS** helps with the equipment that stay anonymous. It is **off by default**: turn it on in **Configuration → Network sources → Names and makers → Names by reverse DNS**, or from the **Names to give** card of **Administration → To do**. For each equipment still known by its MAC address only, Home Assistant then asks your network's own name server (most often your router) which name it has for that address:

- it asks only the **private name server your network gave Home Assistant** (a name server of its DHCP lease, else its gateway), on a network Home Assistant is directly attached to. A public name server is never asked, and when no private one is known nothing is sent;
- it asks only about a private address a source or the sweep already observed. It discovers no address and questions no device;
- one question per anonymous equipment and per interrogation cycle (one day by default, see below), 50 per reading at most, with a 2-second wait. The question does not ask the server to look further than what it knows itself (no recursion);
- the name is **proposed**, like any reported host name, with the note **obtained by reverse DNS**. Nothing is renamed without you, a host name a source reports always wins, and a name that only rewrites the address is set aside. A generic name that says nothing about the device, such as `linux`, `android` or `network device`, is never proposed, whichever source reports it.

Beside its switch, the probe says when it last asked, how many names it asked for and how many it obtained, or that every equipment already has a name.

**The identification probes** ask the devices themselves. Each is **off by default** and has its own switch in **Configuration → Network sources → Names and makers**, under **What Network Center asks them**:

- **Names by mDNS** asks a device, at its address, the name it gives itself on the local network (`nas-salon.local`, say). The question leaves from another port than the mDNS port, so the device answers Home Assistant alone instead of the whole network;
- **Names by NetBIOS** asks the name a computer or a NAS publishes for its file sharing. A machine that shares nothing gives none, and a workgroup or a domain name is set aside;
- **Identification by SNMP** reads, with one read-only question (version 2c, community `public`), the name, the description, and the manufacturer and model a device declares. Nothing is ever written to the device.

They follow the same limits: only a private address a network reading gives now (a router's client list, a lease, a neighbour) on a network Home Assistant is directly attached to, for a configured equipment or a device of the inventory, never an ignored one; a configured equipment is asked at the address the reading follows for it, never at an address typed by hand; one question per device, per probe and per interrogation cycle, whatever its address, 50 devices per reading at most, four at a time, with a 2-second wait. Every known device is asked, named or not: the record lists under **Announced names** each name the device gives, with its probe and when it was asked. A device that does not answer keeps what it announced before. A name that changes keeps the former one beside it, in orange, until the device announces the same name again: another device may hold the address. The Journal tells it (**Announced name changed**, under Wi-Fi and addresses). The names are **proposed**, only while the equipment still carries its MAC address as a name, with the probe that obtained them (**obtained by mDNS**, **obtained by NetBIOS**, **obtained by SNMP**), in that order, before the reverse DNS name; a host name a source reports always wins, and nothing is renamed without you. The manufacturer and model SNMP reads fill the record with **filled in automatically · SNMP**, above the vendor of the MAC prefix only: any other source wins. The record also shows the **SNMP description** as read; it is never used to guess a model. In the inventory, a device known by its MAC address only shows **Proposed name: … (mDNS)**. The **Names to give** card of **Administration → To do** offers **Turn on mDNS and NetBIOS** while they are off. Beside its switch, each probe says when it last asked, how many devices and how many answered; these figures survive a restart. Turned off, a probe forgets what it obtained.

**When the devices are asked.** In **Configuration → Network sources → Names and makers**, under the questions, **Ask the devices every** sets the interval, from 1 hour to 30 days (1 day by default), and **Starting at** the hour a cycle opens at. Without a fixed hour, each device is asked again once its interval has passed, as the readings find it. With an hour, say 03:00 every day, every device is asked from 03:00; a device absent then, a phone outside the house, is asked as soon as it comes back. An interval in whole days keeps its hour through daylight saving changes; one of more than a day that is not whole days (36 hours, say) counts its hours from a fixed day, so its opening moves by an hour when the clocks change. Both apply at once; an interval that is not in the list can be typed in the integration options. **Ask now** asks every known device once more, even one already asked in the cycle, and says when the next cycle opens; the Journal notes the request under System, marked **Action**.

## Address plan

[Français](fr/user-guide.md#plan-dadressage)

![Address plan in the Infrastructure tab](screenshots/address-plan-en.png)

The **Infrastructure** tab of the panel has three views: **Backbone**, its table, **Address plan** and [**Weak points**](#what-stops-with-an-equipment). The plan shows, for the network of each router, which addresses are in use, by what, and what does not fit what you declared. It is **read-only for your network**: Network Center configures nothing on a router. You declare the ranges; the occupancy comes from the address readings. The **reservations** are read on the router when its integration gives them, as [TP-Link Router](https://github.com/AlexandrErohin/home-assistant-tplink-router) does; for any other router, you declare them.

Each network gives its figures (addresses in use and free, reserved, set on the device, dynamic, supervised without a reservation, unknown devices), then **one cell per address** up to 1,024 addresses, coloured by kind. A cell names its address and its holder; the cell of a configured equipment opens its record beside the plan. A larger network lists its addresses in use instead, and so does a narrow screen, where the cells would be too small to press.

An address stays counted for the equipment that held it last. When that equipment **does not answer**, its cell is struck through, and the figure of the addresses in use says how many are in that case: the address is its last known one, not a proof that it is on the network now. Once another device holds that address on the network, it is that device's, and the absent equipment no longer counts there.

**Declare the ranges** with **Edit the ranges…**:

![Address ranges of the network](screenshots/address-ranges-window-en.png)

- **DHCP range**: the one your router hands out, copied from its settings. It may cover the whole network: a network where everything is in DHCP is a normal case, and the plan then reads “all DHCP”.
- **Static ranges**, optional: the addresses you keep for equipment whose address is set on the device itself.

The ranges do not narrow the [address sweep](#addresses-mac-ip-and-the-address-sweep) on a network that fits in one sweep (510 addresses): every address is still asked, so an unknown device is found wherever it sits. On a larger network, which could not be swept at all, the sweep asks the declared ranges and the addresses already known outside them. The window says which case applies, and how many addresses the ranges you type make.

**When the reservations are read on the router**, there is nothing to declare. A line under the ranges says how many the router keeps, which integration read them and how many match an equipment. An address the router keeps while nobody uses it has a lighter cell, **reserved, not in use**, and no longer counts as free. The list is read with the addresses, every five minutes by default. While the integration does not answer, the last list stands, and the line says when it was read. A reservation you add or free on the router is therefore followed by itself. One thing is left to say here: that an address is **set on the device**, which no router knows. The record says **reserved on the router (read by TP-Link Router)** under its IP address.

**Otherwise, say how an equipment gets its address**: **Dynamic** (the default), **Reserved** (a reservation on the router’s DHCP server, so a fixed address handed out by DHCP) or **Set on the device**. Three places open the same **Address assignment** window: **More → Address assignment…** in a record, **Address…** for the equipment selected in **Administration → Devices**, and the plan’s own finding. The native form has the same field (**Edit → Addresses → IP address assignment**). The record then says so under its IP address.

![Address assignment window](screenshots/address-assignment-window-en.png)

The plan lists what to look at:

- **Reserved at another address.** The equipment does not use the address the router keeps for it. It will take it the next time it connects, or its address is set on the device itself.
- **Reservation missing on the router.** You had declared the address reserved, but the router keeps none for this equipment. Reserve it on the router, or correct the assignment in its record.
- **Supervised without a reserved address.** Their address can change at every lease. Reserve it on the router: that is all when its reservations are read. Otherwise **Declare N reserved addresses…** here: the window names each equipment and declares the ticked ones at once.
- **Fixed address that changed.** An address declared reserved, on a router whose reservations are not read, or set on the device should not move: the reservation is missing on the router, or aims at another MAC address. **Got it** takes the line away, here and in **Administration → To do** when the equipment is part of the backbone.
- **Address held by several records.** One of the records is out of date, or two devices use the same address.
- **Address set on the device inside the DHCP range.** The router can hand that address to another device.
- **Address outside the declared ranges**, once a range is declared.
- **Reservation without equipment**: the router keeps an address for a device Network Center does not know, often one you no longer have. This is for information: free the address on the router if you want it back.
- **Devices unknown to the inventory**: they answer on the network and no record holds them, with their address and the name they report.

**Administration → To do** counts these points on one card, **Address plan: N points to review**, which opens them in a window without leaving Administration.

When the [backbone address alert](#addresses-mac-ip-and-the-address-sweep) fires for an equipment whose new address lies in the DHCP range, its text adds that a reservation on the router would keep the address from changing.

In a YAML tree, a router writes `network.dhcp_range` and `network.static_ranges`, and any equipment `network.assignment`: see the [tree reference](tree-yaml.md#field-reference).

## What stops with an equipment

[Français](fr/user-guide.md#ce-qui-sarrête-avec-un-équipement)

![Weak points of the network in the Infrastructure tab](screenshots/weak-points-en.png)

**Infrastructure → Weak points** answers two questions before a failure does: what can keep Home Assistant from warning you, and which equipment carries the most.

**What can silence Home Assistant.** An alert leaves your home through every equipment between Home Assistant and the Internet access. The block names them in order: if any of them stops, no alert leaves. When Home Assistant sits behind switches or access points, it also says how many a direct cable to the router would remove. Network Center needs to know which equipment Home Assistant runs on: set it in **Configuration → Supervision → Network watched from**.

**What each equipment carries.** The table gives, for each one, how many devices are below it, then what they become if it stops:

- **Cut off**: they lose the network;
- **Could move**: Wi-Fi clients whose network another access point of the same router broadcasts too, on a band they use. Nothing says that its signal reaches them;
- **Keep the local network, without Internet**: they are behind a router of their own, which goes on.

A red disc marks an equipment Home Assistant depends on, an orange diamond one that cuts devices off, a green ring one whose devices could all move.

![What stops with a switch, in its record](screenshots/impact-en.png)

Select an equipment to read the names in the **Impact** tab of its record. Every record has this tab as soon as something is attached to it, in the panel as in the cards.

Everything comes from the attachments you declared or that the sources see: nothing is asked of the network. A client whose access point is unknown counts for its router only, and a device attached to nothing is not counted; the view says how many there are.

## Router and Wi-Fi observations

In the Network Center options, edit an unattached client. Select its Home Assistant **client tracker** and the **router reporting this tracker**. A client that has none takes by itself the tracker of the router that lists it, when there is only one. For Orange Livebox, enable the trackers of your devices, and wired device tracking if needed: the integration also tells which repeater serves each Wi-Fi client, and Network Center places the client under it. For TP-Link Router, enable device tracking. Select the existing Livebox connectivity binary sensor in the WAN options to monitor the operator link. No additional router login is required.

In the device list, expandable branches and groups come first at each level, followed by individual devices. Each set is sorted by name in the Home Assistant profile language. A missing or expired SSID or BSSID reads so in the record, under **Diagnostics → Technical details**. A valid expired BSSID can still show the last known access point and its report time.

In the sidebar, open **Administration → To do → Consistency → Review the inconsistencies…** to review discrepancies: the card is there while something is to review, and says how many. Each line names an equipment, what its declaration contradicts and, where there is one, the usual remedy; select it to open the record of that equipment over the window. A device declared on Wi-Fi that the router sees as wired appears there even when its link is confirmed: it is either cabled or behind an access point outside the mesh, such as a bridge outside EasyMesh, whose clients the router always sees as wired. A device the router listed on Wi-Fi in the last 30 days does not appear there for a moment on a cable: a Wi-Fi interface never comes on a cable, so the router sees it through a cabled access point, typically just after it roamed to a mesh access point. Attach it to that access point, or change its link to Ethernet. The window follows the network while it is open. The standalone Lovelace conflicts card remains available for dashboards.

In **Configuration → Network sources → Who is connected → Home Assistant Wi-Fi entities**, filter by SSID, BSSID or sources available to enable. Select a column heading to sort by equipment, identifier or activation status; select it again to reverse the order. Measured BSSIDs must be unicast radio addresses. SSIDs accept up to 32 UTF-8 bytes, including numeric names. Expand a source name for its entity ID, integration and last report. Throughput and signal measurements are excluded from automatic suggestions. In the equipment settings, select **Physical connection verified** after checking the client link. This keeps the declared medium when a router reports an upstream link. Direct client BSSID conflicts remain visible.

![Wi-Fi source inventory](screenshots/wifi-sources-en.jpg)

For a Wi-Fi client, optionally select a sensor whose state is its current BSSID. On each router or access point, declare its radios and their BSSIDs in [Radios and Wi-Fi networks](#radios-and-wi-fi-networks-of-an-access-point). The trackers of some integrations also name the access point of a Wi-Fi client, looked for within the reporting router’s declared branch: TP-Link Router and FRITZ!Box Tools by its name (the name of the record, or its **Access point name reported by the router**, one name per line), UniFi Network by its MAC address. When no record answers, you are [asked which one it is](#an-access-point-the-router-names). Both observations must agree when available. Set the observation lifetime to suit the source’s reporting interval.

The schematic and Wi-Fi view show observed associations. Router presence alone establishes network membership. A missing report expires, a configured physical parent takes priority, and these observations do not affect incident or device availability calculations.

With a router or gateway already declared, open **Configure → Equipment → Detect router trackers**. Choose an unassigned client tracker. The wizard checks its registry device and MAC addresses, then suggests an equipment of the tree and the reporting router when the available evidence identifies them. You can select an existing node yourself or create one. Review the proposed name and Home Assistant area before saving. A client's access point can change; discovery leaves its physical parent untouched.

The Wi-Fi view, schematic and device details show the client's current 2.4, 5 or 6 GHz band when its tracker reports it. The band of a radio comes from its declaration; a tree still written in the older form may give it as a suffix of the BSSID, for example `02:00:00:00:00:02@2.4`. A client BSSID reading then supplies the band if the tracker does not; an ESPHome or MQTT sensor publishes it only when it changes, so its value holds while its entity is available. Device details mark this lookup with “BSSID”. Plain BSSIDs remain valid. A generic MLO indication, expired observation or unknown band supplies no measured frequency.

If the router reports an AP under a different name, edit that router or access point and enter the exact tracker attribute `ap_name` under **Access point name reported by the router**, including any leading asterisk. The tree keeps its display name. The AP must belong to the reporting router’s declared branch. If two nodes in that branch match, the tracker still supplies network membership without choosing an AP.

## Radios and Wi-Fi networks of an access point

[Français](fr/user-guide.md#radios-et-réseaux-wi-fi-dune-borne)

The record of an access point, router or gateway shows **what it broadcasts**: one column per radio, one row per network name. **Edit radios and networks…** opens the window that declares it. A radio is named by its band; when an equipment has two radios of one band, as tri-band routers do, they are named by their place in the declaration (**5 GHz – 1**, **5 GHz – 2**), the same way in the window, in the record, in a client's record and in the list of the radio a listener follows.

![Radios and Wi-Fi networks of a synthetic access point](screenshots/wifi-radios-en.png)

- **Radios.** Each radio has a band (2.4, 5 or 6 GHz). The standard (Wi-Fi 4 to Wi-Fi 7), the maximum rate and the channel width are optional: what you leave empty reads **not specified**, and nothing is filled with a typical value. The rate is a declared capacity, never a measurement.
- **Broadcast networks.** One row per network name, kept exactly as you type it, spaces included; tick the radios that carry it. The BSSID of a ticked cell is optional. The use of a network is shown there, and [said once for all your access points](#what-your-wi-fi-networks-are-for): **Say what they are for…** opens that window over this one. A named network needs at least one ticked radio: **Save** tells you otherwise and takes you there. To take a network out, use the cross of its row.
- **Place in the Wi-Fi network.** Whether the equipment is the controller of a mesh, one of its agents or a standalone access point, and whether its link to the network is wired or wireless.

Nothing is written before **Save**. A name longer than 32 bytes, a BSSID that is not a valid address or appears twice, and a standard that does not exist on a band are refused, with the reason.

**What the clients gain.** Nothing is written on them; each fact is read again at every refresh and says where it comes from, and a measured value or one you declared on the client always wins:

- a client seen on a network name that **a single access point** declares is placed under that access point, marked *deduced from the network name*. This needs every access point of that router's network to declare its names: one that declares nothing could broadcast any;
- a name declared on **a single band** gives the band of the client;
- the BSSID a client reports gives its radio, hence the **standard and the declared rate** of its link. Without a BSSID, the access point's radio of the client's band gives them; when it has two radios of that band (a router with a low and a high 5 GHz radio), the client takes what both declare alike, and what they declare differently stays unknown.

**What the access points gain.** When a client reports the BSSID of a network its access point already declares, and no other equipment could own that BSSID, the cell fills in by itself and the Journal says so. A network name the access point does not declare, or a BSSID two access points could own, is only **proposed**: **Administration → To do → Access points to complete** opens the window, which shows the proposal dashed until you save. A proposal that is not this access point's network (a neighbour's, for instance) can be **refused**: it is no longer made for that equipment, and the window lists the refused proposals with **Offer again**. A standard and a rate are never guessed.

A client seen on a network, or on a band, that its access point does not declare is listed among the inconsistencies (**Administration → To do → Consistency → Review the inconsistencies…**): either the declaration is incomplete, or the client is not where the tree says.

## What your Wi-Fi networks are for

[Français](fr/user-guide.md#à-quoi-servent-vos-réseaux-wi-fi)

![The Wi-Fi networks of a synthetic home, and the window that says what one of them is for](screenshots/wifi-networks-en.png)

In the panel, the **Wi-Fi** tab has a **Networks** view: one line per network name, with who broadcasts it on which bands, and what it is for. You say it **once**, whatever the number of access points: the same name below one router is one network. **Edit…** opens its window:

- **Use**: **Main**, **Secondary**, **Connected devices**, **Guests**, or **Other use** with a word of your own. Say which one is your **main** network: the advice looks after it first.
- **Goal**, optional: **stability** (never a wider channel, nor one a radar can cut), **moving about the home** (its devices are never sent to another network name), **speed** (a wider channel as soon as there is room) or **compatibility** (never a channel or a width some devices do not know).
- **Another network under the same name?** Tick the access point where that name is a different network, a router of its own for instance: it gets its own line.

This only guides the [advice](#wi-fi-advice): nothing is sent to your access points. The bands, BSSIDs and widths stay with the [radios of each access point](#radios-and-wi-fi-networks-of-an-access-point).

**If you had already said uses access point by access point**, they go on counting. The view offers **Say it once…**, which opens them all in one window: each use is filled in where your access points agree, and waits for your choice where they do not. What you leave without a choice stays as it was. **Export first** keeps a copy of your tree, and **Undo** takes the whole answer back.

## Agents

[Français](fr/user-guide.md#agents)

Home Assistant sees the network it is plugged into, and what your router tells of its clients. An **agent** sees more, or sees elsewhere: it is a small Docker service on another machine (a PC, a NAS, a Raspberry Pi), on your network or on a second one, whatever the router. It is optional, and you can have several. [Its installation page](../agent/README.md) takes a few minutes.

![Two synthetic agents and their functions](screenshots/agents-en.png)

An agent does seven things. All are off when you install it: turn on what you want under **Configuration → Agents**. Each switch applies at once.

| Function | What you get |
| --- | --- |
| **Address sweep** | Who is on the network of the agent, every five minutes unless you change it, with IP and MAC addresses |
| **Arrivals on the network (DHCP)** | A device that joins is seen at once, with the name it gives |
| **Bonjour (mDNS)** | The names, services and models devices announce |
| **UPnP** | Boxes, televisions and loudspeakers, with their maker and model |
| **Device names** | What a device answers when asked who it is: NetBIOS, SNMP and reverse DNS |
| **Ping** | Whether the equipment you choose answers, every minute unless you change it |
| **Wi-Fi listening** | Which access point serves each Wi-Fi client, with a Wi-Fi card kept for it: see [Wi-Fi listeners](#wi-fi-listeners) |

- **What it finds** joins the inventory, like what any other source reports: a device nobody knew arrives in **To sort**, and the agent is named among its sources. No entity is made per device. A device of your network an agent sees is present; one that two sweeps no longer find is away.
- **Its settings.** **Agent settings…**, on its card, holds its name, the level of its log, and how often the sweep and the ping start again. Bonjour, UPnP and the names follow the rhythm of **Names and makers**, under **Network sources**. Each choice applies at once and stays after a restart; the one marked as the default is the agent's own, from its compose file. The detailed log writes a lot: the card says **detailed log** for as long as it is on.

  ![The settings of a synthetic agent: its name, its log, its rhythms](screenshots/agent-settings-en.png)

- **Ping.** **Choose…** lists the equipment the agent can reach. When two networks use the same addresses, each agent is offered the equipment of its own; one chosen before that is no longer there stays in the list, not pinged, until you untick it. The ping counts as the presence of an equipment that has no presence sensor of its own. A device that never answered a ping is not judged by it: many are set not to answer.
- **A function that cannot work** says why under its name, and the rest of the agent works. **Check again** looks at once. One that was asked already stays on, and starts as soon as the machine allows it; turn it off to give it up. **Nothing heard so far**, for Bonjour or UPnP, often means a firewall on the machine of the agent: [what to open](../agent/README.md#the-firewall-of-the-machine).
- **An agent that stops answering** is shown offline, with since when. What it alone was watching reads **no news**, never down: a silent agent says nothing of the devices around it. Its settings are kept for it.
- **Versions.** An agent carries the same version as Network Center. When the two differ, **Administration → To do** names the image to install, with **Copy the image**. If the difference lasts an hour, a notification says so once to the recipients of your [alerts](#notifications), outside the silent hours. **Don’t tell me again** holds until that version changes.
- **Removing one.** Stop its container first, then **Remove this agent…**: its settings, its key and everything it left on the MQTT broker are erased. An agent that still runs comes back by itself.

### How an agent and Network Center talk

**Add an agent…** gives the choice, starting with what works for you: the direct connection when Home Assistant has no MQTT broker. Then it gives what to install, in three steps: the compose file to copy, the secret file to create beside it, and the start.

![Add an agent: the answers on one side, the compose file and the steps on the other](screenshots/agent-install-en.png)

The compose file follows your answers as you type them: the name of the agent, the address and the account of the broker, or the address of the machine. The address of the broker Home Assistant uses is proposed, as another machine reaches it; type it when the field stays empty, or when the agent needs another one. Tick **Also listen to the Wi-Fi** for a machine that has a Wi-Fi card for that alone. The file also gives the agent an identity of its own (`AGENT_ID`), so that it stays the same agent when the network card of its machine changes: keep that line when you install it again, and it finds its settings. **No password and no key is ever in the compose file**: they stand in a file of their own, so that you can keep or share the first one. What the window does not ask is in the [guide of the agent](../agent/README.md#settings).

- **The agent calls, over MQTT.** Advised on your own network, when Home Assistant already uses an MQTT broker. The agent is listed by itself.
- **Network Center calls, direct connection.** Advised for another network, and wherever you have no broker. Give the address of the machine, copy the key into the secret file, start the agent, then **Check and add**: Network Center tries the connection before it keeps anything. The connection is always encrypted, and answers that key only.

An agent says beside its name how it is reached. Over MQTT without encryption between two networks, the card says that its password crosses in clear. **Switch to the direct connection…** and **Change the key…** are on the same card.

**From another place** (a second home, a workshop), reach the agent through a VPN such as WireGuard or Tailscale, and give Network Center the address it has there. **Do not open the port of the agent on your router.** The agent does not answer an address of the Internet anyway.

The key is shown once. Network Center keeps it in a private file of Home Assistant: Home Assistant's own backups hold it, the one made by **Import and backup** does not. Restored on another Home Assistant from that one, an agent connected this way has to be added again.

### A second network

When an agent stands on a network Network Center does not know, **Administration → To do** asks **What is this new network?**, with the address of its router and how many devices the agent sees there.

![The question about a new network](screenshots/agent-network-en.png)

- **A new router**: its record is created, observed, with what the agent knows of it.
- **A router I already have…**: its record takes the address of this network.
- **Another place, linked by the Internet**: it gets its own Internet access in the tree.
- **I don’t know, stop asking**: the agent works all the same, and its devices stay in the inventory.

Nothing else is added without you: the devices wait in the inventory.

Two homes often use the same addresses (`192.168.1.x`). Network Center tells the networks apart by the MAC address of their router: `192.168.1.20` here and `192.168.1.20` there are two devices, with no conflict. The [address plan](#address-plan) gives each network its own. The address sweep, the probes and the pings of Home Assistant itself never ask an address of another network.

## Wi-Fi listeners

[Français](fr/user-guide.md#écouteurs-wi-fi)

A router sees the clients of an access point outside its mesh as wired, and does not say which access point serves them. A **Wi-Fi listener** fills that gap: an [agent](#agents) with a Wi-Fi card kept for it, once its **Wi-Fi listening** is turned on ([what the card needs](../agent/README.md#wi-fi-listening)), hears, without transmitting, the frames exchanged with the BSSIDs you declare under **Radios and Wi-Fi networks**. It publishes them to Home Assistant through MQTT ([the listener contract](listener-contract.md)), or tells Network Center alone on a direct connection: Home Assistant then holds no device nor sensor of it, and everything below reads the same in the panel. Another device that follows the contract, an ESPHome device for instance, is read too. Network Center needs no setting: it recognises a listener by its device, and matches each client it hears by the client's MAC address. A listener is optional, and you can run several: each covers what it hears, and Network Center expects none.

- **Placement.** A client a listener hears with a declared BSSID is placed under that access point, marked *heard by the Wi-Fi listener*, with the band of the frame when no source measures one. A declared parent, the access point the client's own BSSID names, and a router that places the client on another network always win; the listener wins over an estimate from the IP address and over a deduction from the network name.
- **When your router gets the access point wrong.** The router's integration is usually right, and quicker than a listener. It can also name the wrong access point for everybody, for as long as it runs: some name the main router for every client after a start, until they are reloaded. A listener hears where each client really is, so Network Center corrects it:
  - **Three clients or more at once**: the access point heard is shown within a minute or two after a start of Home Assistant, and within twenty minutes otherwise. A client the listener does not hear stays under its last known access point. If it lasts more than ten minutes, **Administration → To do** says so, with **Open the integration**: reload it there. If nothing changes, restart the router. If it comes back, the fault is in that integration: **Report the problem** opens the page where its developer follows them. Look there first whether somebody already described yours; Network Center sends nothing by itself.
  - **One client**: the access point heard is shown once the two have disagreed for 17 minutes, or two minutes more than the time your agent waits before it says a client away.
  - **A device whose parent you declared** stays where you put it. If the listener keeps hearing it elsewhere, it joins the [inconsistencies](#router-and-wi-fi-observations), which name that access point.

  The record of a corrected client says what its router names: *The router says "Main router"*. Your alerts and the presence of your devices do not depend on any of this, and the Journal goes on telling what the router says. A listener is believed on a network of an access point once it and the router have agreed there for those same 17 minutes: a BSSID typed under the wrong access point corrects nobody.
- **Presence.** A listener's tracker counts like a network scan, after the router's client list: a phone asleep transmits nothing and reads away from the listener, after 15 minutes of silence, while its router still lists it. A listener reports a client when it joins, moves, leaves or comes back, not on a schedule, so that Home Assistant's Recorder is not written for a client that stays where it is: a client it says present stays present for as long as that listener is online and listening, whatever the age of its report. The record then says for how long the client has been present, “while its listener listens”, instead of the time of that report. A listener that goes offline silences its own clients only.
- **Inventory.** Each client heard joins the device of its MAC address, with the listener among its sources; a device the router does not list arrives in **To sort**. The listener itself is not a device to sort.
- **Radios.** **Radios and Wi-Fi networks** shows, on each radio a listener hears, its channel, channel width and standard, with **Fill in**, which completes the standard and the width where they are not specified yet and says what it will set (**Fill in: 80 MHz**); nothing is saved before **Save**. The channel a listener hears is shown beside the name of each radio, in the window and in the record. **Administration → To do** lists an access point whose radio can be completed that way. Where an access point has two radios of one band, the BSSID a listener hears a client with tells which one serves it, and the client's record names that radio (**5 GHz – 2**, channel 100).
- **What the radios announce.** The beacons a listener hears also say how each network is protected, which aids to roaming the radio offers and how loaded it is. The record of the router or access point shows them: under each network name, its protection (**WPA2**, **WPA2 and WPA3**, **Open, no password** in the warning colour); under each radio, the load it announces (**6 clients · channel busy 41% of the time**), which reads **Loaded** once the channel is busy 70 % of the time, a threshold you can change under **Configuration → Thresholds**; then one line for the **roaming aid** (802.11k, 802.11v, 802.11r). A radio that announces no load shows none, and a load that is no longer heard is not shown.

  ![Record of a synthetic router: the protection of each network, the load of each radio and the roaming aid](screenshots/wifi-announcements-en.png)

  - **Inconsistencies.** **Administration → To do → Consistency → Review the inconsistencies…** lists first a network broadcast **without a password**, and a network that its access points **do not protect the same way** (a device may then refuse to move from one access point to another), each with the equipment concerned, whose name opens its record. A 6 GHz radio, where only WPA3 exists, is not compared with the others. **Seen** takes a finding out of the count (a guest network left open on purpose); it stays listed, quieter, with **Put back to review**, and counts again if its protection changes. Once nothing is left to review, the card leaves **To do**: a finding seen is then found again on the Lovelace inconsistencies card.
  - **Journal.** A radio that moves to **another channel**, and a network whose **protection changes**, are told under **Wi-Fi and addresses** once the new value has held for the stable time of the Wi-Fi changes (ten minutes by default). The first value heard is a starting point, not a change. The radios of a mesh that change together make one line, which names the router and the other access points. A radio that **keeps changing channel** never holds one for that long: from six changes that did not hold on one day (the threshold **Unstable device from**), the day has one line for that radio, with how many times it changed and the channels it went through.
  - **In Home Assistant.** The clients a radio announces and the occupancy of its channel are two diagnostic sensors of the listener device, with their history and statistics; they are published when they move, at most once a minute.
- **What a device can do.** When a listener hears a device join the network, it reads what the device announces about itself: its Wi-Fi generation and the bands it supports. The record of the device shows it under **Device Wi-Fi** (**Wi-Fi 4 · 2.4 GHz only**), with when the listener heard it. It tells an old 2.4 GHz-only device, which can never use your 5 GHz radios, from one that merely sits on 2.4 GHz today. A device announces on a band only what exists there, so the listener keeps the best of what it heard; nothing is shown until a device was heard joining.
- **BSSIDs to listen to.** Network Center sends each listener, for its four **BSSIDs to listen to** entities (76 BSSIDs at most), the declared BSSIDs that listener can hear, those of the bands it announces (2.4 and 5 GHz when it announces none; the 6 GHz radios when it announces 6 GHz) and those whose band you have not declared, while supervision runs, and only when they differ. It publishes them itself on the listener's MQTT command topics, which its contract fixes, or sends them through the direct connection of its agent, and the entities show what the listener applied: with the radio to follow (below) and [the removal of a device](#remove-equipment), it is the only thing it writes outside itself. The listener keeps only the frames of those BSSIDs. The Docker listener hears 6 GHz when its Wi-Fi card may listen on that band; [its installation page](../agent/README.md) says what the card must show.
- **Radio to follow.** By default a listener shares its time between the channels of your radios, so it hears each client part of the time. Under **Configuration → Agents**, **Settings…** beside **Wi-Fi listening** (or the block of a listener that runs in no agent) holds **Radio to follow**, which lets you choose one declared radio for a listener, by its name (its equipment, its band and, when the equipment has two radios on one band, *5 GHz – 1* or *5 GHz – 2*): the listener then stays on that radio, hears its clients all the time, and follows it when it changes channel. It no longer hears the radios on other channels, which suits a second listener, or a listener placed near one access point. The list offers the radios of the bands that listener hears and that declare a BSSID; **Automatic** gives the default back. The choice applies at once. The same window holds, for an agent, the **time spent on each channel** (shorter, a device that changes access point is seen sooner, and the agent uses more power) and how long a device is not heard before it is **said to have left** (many devices only talk every few minutes: a short delay says that they left while they are there). Its figures are read again while the window is open. A listener that has not heard its radio for two minutes is shown in the warning tone (*no longer hears the radio it follows*) while it looks for it on the other channels.
- **Channel analysis.** When you ask for it in **Wi-Fi → Advice**, a listener measures how busy each channel is, your neighbours included, and Network Center says what that allows. [Channel analysis](#channel-analysis)
- **Versions.** The listener of an agent has the version of that agent (see [Agents](#agents)). A device of another make that follows the listener contract shows its version without being compared.
- **Turning it off.** The **Wi-Fi listening** switch of an agent stops the listener and gives its card back. For the listeners that run in no agent, the **Wi-Fi listeners** switch under the agents turns the source off for Network Center: nothing any listener publishes is read from that moment, presence included, and its BSSID entities are emptied, so the listener keeps nothing; Network Center asks again until the listener confirms it, even while supervision is paused, and a listener that was offline is emptied when it comes back.
- **How well it hears.** The card of an agent, its **Settings…**, or the block of a listener that runs in no agent, gives its state, the bands it hears, how many declared radios it listens to and how many clients it hears. While it listens, it also says how well it hears your radios (**Reception of the radios: 11 heard well, 2 weak**, by the same levels as a Wi-Fi signal), names the ones it hears weakly with the advice to move it closer or to add a second listener, and gives the frames it hears a minute and those it drops because it cannot keep up. A listener that stays on the radio it follows does not listen to the others, and says so: **Followed radio: heard well. The 5 others are not listened to while it follows it.** While it looks for that radio it goes through every channel again, and the usual counts come back. In Home Assistant these are diagnostic sensors of the listener device (the signal of each radio in dBm, frames heard and dropped a minute, clients heard), with their history. A listener that is offline, or whose capture stopped, is shown in the warning tone with what to do, and **Administration → To do** lists the agents among what needs attention. Without an agent nor a listener the section says **No agent installed (optional)**: there is nothing to turn on, and nothing is reported.
- **Who is heard.** A client is a device that exchanges data with one of your declared BSSIDs, or that one of them has just accepted. A device that only tries to join (a wrong password, a neighbour's phone that knows the network name) is not a client: it is neither listed nor placed. A listener keeps at most 512 clients and announces at most 30 new ones a minute, so that frames carrying invented addresses cannot fill Home Assistant with devices.
- **When a listener has a problem.** A listener whose capture stopped (its card went down for a moment, or was unplugged) opens it again by itself, within 10 seconds then less and less often, up to 5 minutes; meanwhile it reads *capture stopped* in the warning tone. One whose card accepts none of the frequencies to listen on says the same, since it hears nothing. The frames it reports as dropped include those its host dropped before it could read them. See [the listener guide](../agent/README.md#installation) for what its container's log and exit code say.
- **Removing a listener.** The listener of an agent leaves with it (**Remove this agent…**). One that runs in no agent and is stopped for good stays listed as offline until what it left on the MQTT broker is cleared; its device then leaves Home Assistant and Network Center.

The signal a listener reads is how well it hears the client, never the quality of the client's link: it is not shown as link quality. A listener hears one channel at a time, within its own range. The Docker listener hears 2.4 and 5 GHz, and 6 GHz when its Wi-Fi card may listen on that band; a listener that hears 6 GHz announces it and is given the 6 GHz radios too.

## Wi-Fi advice

[Français](fr/user-guide.md#conseils-wi-fi)

![Wi-Fi advice, with each band drawn to scale](screenshots/wifi-advice-en.png)

In the panel, the **Wi-Fi** tab shows the **Clients**, the [**Networks**](#what-your-wi-fi-networks-are-for) or the **Advice**. The advice comes from what your [Wi-Fi listeners](#wi-fi-listeners) hear of your access points and from the signal read for each device. Network Center changes nothing on your equipment: you decide, and make the change in the access point.

**Say what each band is for.** Each band has its part, with a choice that applies at once and changes the advice of that band alone:

| | **Compatibility**: every device connects and stays connected, even an old one | **Performance**: recent devices go as fast as they can |
| --- | --- | --- |
| **2.4 GHz** | everything at 20 MHz, a channel each (1, 6 or 11); Zigbee and Thread do not move, your Wi-Fi leaves them the place | your main network keeps 40 MHz when the others can leave it the room, even if one of them has to change channel; Zigbee or Thread may be given another channel, when one is really free |
| **5 GHz** | 80 MHz at most, a place each, and your main network on channels 36 to 48: every device sees them, and no radar can stop your Wi-Fi there | widths are kept, and networks may share a place as long as it is hardly busy; a wider channel is offered to your main network where there is room |
| **6 GHz** | a place each; a name broadcast on 6 GHz only is told, since most devices do not see it | as on 5 GHz |

At first, 2.4 GHz is on **Compatibility**, 5 and 6 GHz on **Performance**. Both are fit for any home: the advice goes by what your access points and your devices are, never by a brand. Your main network is the one you said to be **Main** in [Networks](#what-your-wi-fi-networks-are-for). While none is, the advice takes the one with the most radios, and says so where it matters.

**One plan per band.** Network Center looks at all your networks together and says where each one should stand: a line per network, what changes first (*channel 1 · 40 MHz → channel 1 · 20 MHz*), then what stays. Two pieces of advice therefore never contradict each other. Beside what the band is for, it rests on:

- **networks in one place.** They take turns to talk, which matters once the channel is busy;
- **the others’ traffic**, once the channels were [analysed](#channel-analysis). Yours follows your networks wherever they go: it never counts against a channel;
- **Zigbee and Thread under your Wi-Fi.** They use 2.4 GHz too, and transmit much more weakly: covered by a Wi-Fi channel, their devices may answer late. Each has its line: **already clear**, **will be clear**, **under your Wi-Fi**, or the channel it should take. Changing that one may mean pairing some devices again. The channel is always clear of your Wi-Fi **and** of your other Zigbee and Thread networks; when none is left, the card says so and advises to keep the current one. Channel 26 is never proposed: many devices do not know it. Two networks that one radio runs change together, and the card names them.

Under each line, the plan says what **that** change brings and what stays shared:

- the names the access point broadcasts there, with what each is for: a radio changes channel with all of them;
- with a tick, the networks it no longer meets, and the Zigbee and Thread networks it no longer covers;
- with a dot, what it goes on sharing: a network on the same channel takes its turn, and one astride gets in the way;
- on 5 and 6 GHz, the channels a wide one takes: *channel 48 · 160 MHz (channels 36 to 64)* also holds channel 36.

All of this comes from the channels and the widths. The gain in speed is not measured, and the card says so.

**Connected devices.** A network said to be for **Connected devices** is the first to give up 40 MHz: most of them use 20 MHz only, and Zigbee and Thread get the room. Give it the goal **Speed** if it serves cameras, for instance.

**Channels unknown** names the radios you declared and no listener hears, such as 6 GHz with a listener that does not know that band. Nothing is advised about them.

A change is only told when it is worth the trouble. When there is none, the band says **Channels: nothing to change**, with what is worth knowing: which networks go on sharing which channels, or what 40 MHz depends on. How busy a channel is is judged over ten minutes, so advice does not come and go with a peak.

Two other cards may come with it: **a very busy channel** although your networks are well spread, with whose traffic it is once the channels were analysed (the limit is set in **Configuration → Thresholds**, **Radio loaded from a channel busy**), and **devices with a weak signal**. A device is offered a trial on a 2.4 GHz network, which reaches further, only when that network has **the same use** as its own (see [Networks](#what-your-wi-fi-networks-are-for)), on the access point that serves it. A phone is never sent to a network for objects or for guests, and nothing is proposed while a use is not said, nor to a network whose goal is **moving about the home**: the advice is then to bring the device and an access point closer. Select **×** beside a device to set it aside without the others; it comes back if its signal becomes weak enough to drop.

A listener follows your own access points only: until you [analyse the channels](#channel-analysis), the networks of your neighbours are not counted, and the card says so.

**The channels of Zigbee and Thread are read by themselves**, with nothing to type: from ZHA, from the Thread network Home Assistant prefers (the one of your Matter devices over Thread), and from Zigbee2MQTT. Only the channel is read, with what says where the network may go (one radio for two networks, the channels a Thread network allows), never the keys of these networks. Network Center reads them because they share 2.4 GHz with your Wi-Fi: it does not watch their devices. When a bridge stops answering, its last known channel is kept, your Wi-Fi advice does not change because of it, and the plan asks nothing of that network. Matter over Wi-Fi counts as Wi-Fi, and Bluetooth has no channel to choose.

**To do** cards have an orange edge; the others are for information. **Not now** sets a card aside until its situation changes; it waits in its band, under **Set aside**. What you set aside for one choice comes back for the other.

Each band is drawn to scale: a line says who talks, on which channel, how wide, and what share of the time the channel is busy: the average the access points announced over the last ten minutes, while the columns of the [analysis](#channel-analysis) cover 24 hours. A hatched line is one some advice is about, and the short marks on 2.4 GHz are Zigbee and Thread. An overlap is certain; how much it slows your network is not measured.

Without a listener, only the advice about the signals remains.

### Channel analysis

![Channel analysis: how busy each channel is, and what that allows](screenshots/wifi-channels-en.png)

**Analyse now** asks your [Wi-Fi listener](#wi-fi-listeners) to go once through every channel and to measure how much of the time each one is busy, **neighbours included**. It takes about two minutes, and it follows your devices less well meanwhile. It listens and transmits nothing. **Every hour** (off by default) repeats it, to see the evening as well as the morning: the figures then cover the last 24 hours. Both stand above the advice once a listener that can do it is installed, with the time of the last analysis.

- **The bars** give the share of the time each channel is busy: your Wi-Fi in green, and hatched above it the neighbours and everything else. The light line is the highest reading of the day, and the number under the channel is how many neighbouring networks are heard there.
- **40 MHz on 2.4 GHz.** The Wi-Fi standard (IEEE 802.11) has such a network go back to 20 MHz as soon as another network stands on the channels it covers. With **Performance**, the band says how many neighbouring networks are heard there: an access point that follows the standard then goes back to 20 MHz by itself. When these channels are too busy, the plan asks for 20 MHz.
- **A wider channel on 5 or 6 GHz.** With **Performance**, your main network is offered 160 MHz, or 320 MHz for Wi-Fi 7 on 6 GHz, only where the analysis heard almost nothing beside it.
- **Room on 5 or 6 GHz** names neighbouring channels where almost nothing is heard, and that none of your networks takes.

The plan above then counts the neighbours as well, and says how many networks are heard where each of yours should go.

The measure is a least one: a card does not decode the frames of a newer Wi-Fi generation than its own. The load your access points announce completes it, and so does the counter of the card when it has one.

**What is kept of the neighbours** is a percentage and a number of networks per channel. Never a name, an address or an exchange.

## Link quality

[Français](fr/user-guide.md#qualité-du-lien)

![Link quality in the Wi-Fi tab and in a record](screenshots/link-quality-en.png)

Network Center shows what Home Assistant **already knows** about the link of an equipment. It adds no probe, stores nothing, and raises no incident or alert on a weak signal.

The record of an equipment gains a **Link quality** group when at least one of these is available:

- **Wi-Fi signal**, in dBm, with its level: **good** from −60 dBm, **fair** down to −70 dBm, **weak** below. Its second line says where it was read and how long ago. It is the signal your router reports for the client (the router tracker of the record), else the one the device measures itself when its Home Assistant device has a single signal sensor in dBm (the **WiFi Signal** sensor of an ESPHome device, for example). A device's own sensor keeps its last measurement while it is available: after 15 minutes without a new one the row reads **Wi-Fi signal (old)**, in orange, with “no measurement since”. The signal of a device Home Assistant knows by a Bluetooth or Zigbee address only is another radio and is not read.
- **Negotiated rate**, towards the equipment (↓) and from it (↑): what its radio agreed with the access point for its next frames. It is neither a measured rate nor a capacity, and it does not enter the [end-to-end rate](#ports-of-a-switch-and-end-to-end-rate). It is read from TP-Link Router trackers, whose unit is known.
- **Response time**, from the **Uptime Kuma** monitor bound to the equipment as its **host reachability** (a ping monitor): the current figure with its level (**fast** under 20 ms, **fair** up to 100 ms, **slow** beyond; the second line recalls these limits) and the curve of the last 24 hours, read from the history Home Assistant keeps for that sensor. A monitor used as an application service times the application, so it is not shown here.

The levels and the 15 minutes are [thresholds](#thresholds) you can change. A figure of zero is how a router says “not measured”: it is never shown. A value changes on screen only when it moves enough to matter (3 dB, 15 % of a rate, a quarter of a response time).

In the **Wi-Fi** tab each client shows the bars and the level of its signal, with the figure in dBm; **Display** recalls what the levels mean. **Sort: name** becomes **Sort: signal** when you select it, the weakest first in each access point, and **N with a weak signal** keeps only those clients: a quick way to find the devices that would gain from another access point or another band. The Lovelace Wi-Fi card can open in that order (`sort_by: signal`).

<a id="client-placement"></a>

## Place network clients

Attaching devices has one window, **Place the devices**. It opens on the devices that wait for an answer ([below](#clients-without-a-known-access-point)), on one device (from its record, or dropped on a hub of the constellation, which is then proposed), or on a list you paste.

In **Administration → Devices**, with **Attach devices from a list of addresses…** under the table of the configured devices, or with **From a list…** on the **Devices to place** card of **To do**, paste one client per line, named by its MAC or IP address (up to 1,000 lines and 32,768 characters); a name beside the address is fine, but a line with a name alone is not recognised. The list is read a moment after you stop typing, or at once with **Read the list**. Reading it changes nothing. MAC addresses are matched against linked Home Assistant registry devices and IPv4 addresses against configured addresses; check IP-only matches for reassigned leases. Under the list, one line counts the lines read, recognised and not recognised, and **N lines not recognised** unfolds the lines that name no device, each with why (no matching device, ambiguous addresses, duplicate line).

Each device the list names becomes a card, in the order of the lines, with its address, its line and what is known of it. The card asks the question that fits the device. A Wi-Fi client without a known access point gets the access points that may serve it, **Another access point…**, **On a cable, plugged into…** and **I don't know, stop asking**. Any other device says where it stands today and offers **On Wi-Fi, under…**, **On a cable, plugged into…** or **Router network only** (for a DHCP table, for example). Nothing is chosen in advance, and there is no box to tick: a device you do not answer is simply not saved, and its card says **No answer: nothing changes for this device.** That is not the same as **I don't know, stop asking**, which is an answer and ends the question.

From two devices on, **Same answer for all** takes a kind of link and a destination; **Apply** gives it to the devices that have no answer yet, each staying editable, and never touches a device you already answered. If you correct the list and read it again, the devices it still names keep their answer.

**Save N answers** then saves each device on its own, with a preview of its own. Each device is told under its card: **Saved.** or **Already attached here.**, it is locked; a device no longer offered, because another window changed its attachment meanwhile, or a refused device keeps its answer with why, and saving again sends only those devices, each with a fresh preview. The banner says whether everything, part or nothing was saved, and **Close** always answers. Closing the window brings you back where you were, in the same tab.

Router network only clears the declared physical parent. Compatible Wi-Fi observations may still identify the access point. A Wi-Fi or wired answer sets the physical parent and confirms the link medium. To move a whole selection under one parent, use **Administration → Devices**, whose **Attach** applies one parent and one link to the selection in a single write.

![A pasted list of synthetic clients read in the placement window](screenshots/client-placement-en.png)

### Clients without a known access point

The same window, **Place the devices**, asks where the devices that answer are attached: it opens from **Devices to place** in **Administration → To do**, which counts each kind of question apart and the absent devices, which are not asked, from **Place these clients** (overview), **Choose the access point of these N clients** (Wi-Fi), the constellation and a record's **Specify…**. Its subtitle counts the devices and each kind of question; nothing is chosen in advance, and a device left without an answer waits for the next time: **Save N answers** saves what was answered, and the footer says how many devices are answered. A Wi-Fi client that answers while no source names its access point is asked for that access point. Each question starts from what is known: the band the router sees, the network name the client reports and the access points that network sets aside. It offers the access points of that router that may serve the client, another access point, a cable with where it is plugged in, and **I don't know, stop asking**. When several devices wait, **Same answer for all** takes a kind of link and a destination, and **Apply** gives it to the devices without an answer, each still editable. Each client is placed with a preview of its own. After saving, each device says whether its answer went through: a refused answer stays chosen with why, the banner reads **Partly saved** when some answers went through and others did not, and saving again sends only the answers still pending. When a new attempt saves nothing, the banner reads **This attempt failed** and says how many answers of the window are saved already. If your account may not change the network, or Network Center does not answer, the window says so after a single request and keeps every answer.

**I don't know, stop asking** leaves the client on its router's network, marked “access point not reported”: it no longer counts among the devices to place, and its details offer **Ask again**. A client still waiting reads **Access point: not reported by the router** in its details, with **Choose the access point**. If a source names its access point later, the client is placed by it. Clients that do not answer are not asked about. A client keeps its **last known access point**, shown with its time, while no source gives it any more: a phone switched off, or a device that talks rarely and that a Wi-Fi listener no longer hears.

A client without a declared link that the router sees on a cable is asked a different question: where it is plugged in, offering its router and the switches declared under it, or another router or switch, never a Wi-Fi access point, and attaches it with a wired link; **On Wi-Fi** says that it is on Wi-Fi after all. A client declared on Wi-Fi keeps the access point question, since a router sees the clients of an access point outside its mesh as wired. A client its router no longer reports stays on that router's network, counted with the absent clients, and is offered again when it comes back.

![Synthetic clients without a known access point](screenshots/waiting-placement-en.png)

### An access point the router names

Some routers say which access point serves each device, by a name of their own (`fritz.box`) or by its MAC address. When no record answers to it, one question settles all its devices at once: **Access point to identify**, in **Administration → To do**, in the overview, in the Wi-Fi tab, and in the record of each device linked to it. These devices then leave **Devices to place**.

The window names the access point, the devices linked to it and the record most probably meant, with why: its record has this MAC address or this name, devices linked to it are already declared there, the [Wi-Fi listener](#wi-fi-listeners) hears them on it, or it is the only one left. Nothing is chosen for you:

- **The proposed record**, or **Another access point…**: any access point, router or gateway on that router's network. A plain device can be chosen too, and the window says that its record becomes an access point.
- **An access point without a record yet…** opens a new record where what is known is already filled in.
- **I don't know, stop asking**: its devices stay on the router's network. The record of any of them still offers **Identify…**.

The name of your record does not change: the name given by the router is kept beside it, and shown in the record as **Name given by the router**, with **Correct…**. A record can hold several names. **Undo** takes the answer back just after it, and the Journal keeps it.

**Most often nothing is asked.** When the integration of your router also gives the MAC address of its access points, as TP-Link Router and UniFi Network do, the record that carries that address is recognised by itself. A name learned this way is written in the record at the next address reading, and the Journal says so.

### Detected link

Nobody types the link of a phone or a lamp. A link declared in the equipment form always wins; without one, Network Center detects it at each refresh: a radio reading (a band, a network name, a BSSID, an access point that serves the client) means Wi-Fi, otherwise the router's report says wired or Wi-Fi. A Wi-Fi interface never comes on a cable: when the router reports wired a device it listed on Wi-Fi in the last 30 days (**Last known access point kept for**), it sees it through a cabled access point, typically for a few minutes after the device roams to a mesh access point, so the device stays on Wi-Fi, its record reads the last known band, and the Journal tells no change of medium. The same goes for an address a [Wi-Fi listener](#wi-fi-listeners) heard: the router never says anything but a cable of the clients of an access point outside its mesh. Only that very address counts: a dock or another interface of the same device keeps its cable. Nothing is written to the record. The link last detected is kept, with the band last read, while the device is away, for as long as its last access point (**Last known access point kept for**, 30 days): a lamp that drops off the router for a few seconds stays on the Wi-Fi ring of the constellation, its badge reads “2.4 GHz · known”, and its record reads **Link: Wi-Fi · 2.4 GHz, last known · 3 hours ago**. The record's Location group always says where the link comes from: declared, detected by the router, detected by the radio, last known, or unknown. A declared link that the router contradicts reads in the warning colour with what the router sees.

When a device answers while no source has told its link for **Unknown link asked about after** (three days by default), it joins **Devices to place** in **Administration → To do**, and the placement window asks for its link: **On Wi-Fi** (its access point is asked next if no source gives it), **On a cable** with where it is plugged in (its router and the switches declared under it first), or **I don't know, stop asking**, which the question respects until the device changes parent or its link is declared. A device that is away is never asked about, and neither is one under a switch. In the equipment form, a link left undeclared reads **Following the observations**, and the help of the field names the link detected now and where it comes from.

## Ports of a switch and end-to-end rate

[Français](fr/user-guide.md#ports-dun-switch-et-débit-de-bout-en-bout)

![Ports of a switch in its record](screenshots/switch-ports-en.png)

An unmanaged switch says nothing about its ports, so Network Center lets you **declare** them. Open the record of a switch and choose **Declare the ports…**:

![Declare the ports](screenshots/switch-ports-window-en.png)

- **Number of ports** is the only required value. **Port speed** and the **faster ports** (how many, at what speed) are optional, in whole Mbit/s; nothing is pre-filled with a typical value.
- **Port of each device** is optional: name the port of the uplink and of the devices plugged into the switch when you know them.

The record then shows the **Ports** of the switch. The ports in use are deduced, not typed: the uplink, plus every device declared under the switch by a link that is not a Wi-Fi link. A port whose number you gave shows it; the others read **port not specified**. Moving a device to another parent frees its port number.

The **network inconsistencies** (Administration → To do → Consistency) list what the declarations contradict: more devices than ports, a link declared faster than every port of its switch, a port that does not exist on the parent, a port used twice.

![End-to-end rate of a device](screenshots/path-rate-en.png)

The record of any device also gives its **End-to-end rate**: “at most” the smallest capacity declared between the device and the top of the network. It reads the declared speed of each cable and, for a Wi-Fi client, the declared rate of the radio that serves it (see the radios of an access point). Each link is listed from the top down, the one that limits is marked, and a link without a declared capacity is left out and counted. It is never a measurement: measured traffic stays in **State**, and nothing is shown when no capacity is declared on the path.

In a YAML tree, a switch writes `ports` and a plugged device `uplink.port`: see the [tree reference](tree-yaml.md#field-reference).

## Remove equipment

[Français](fr/user-guide.md#supprimer-un-équipement)

**Remove…** erases everything Network Center knows of a device: its record, its entities, its settings, its alert rules, its addresses, its incidents and its discovery history. It stops there: Home Assistant, your router and other integrations are not touched. You find it:

- in the record of a device, last command of **More**;
- in **Administration → Devices**, for one or several selected devices;
- in the window of a new device, at the foot of it, and on each line under **Ignored** in **Administration → Devices**;
- on the [page of its device](#the-devices-in-home-assistant) in Home Assistant, for an equipment no other depends on.

![Removal window](screenshots/removal-window-en.png)

**Devices below.** When other devices are declared under the one you remove, the window names them all, level by level, and waits for your answer: attach them elsewhere, or remove the whole branch. The list then says what becomes of each. Each line starts with the IP address of the device, or its MAC address, so that two devices of one name are told apart; so does the list of a removal of several devices. A Wi-Fi client that loses its access point is not attached to a switch: it stays on its router's network and waits among the devices to place.

![Removal of a whole branch](screenshots/removal-branch-window-en.png)

**A device connected now** is found again by the discovery as soon as it is removed: the window warns you and names it. To stop seeing it, ignore it. A device you never added and that is connected can only be ignored. A GPS position does not count as connected.

**What uses it elsewhere.** The entities of the equipment leave with it. The window names the automations, scripts, scenes, groups and dashboards that use them, those of the branch included when you remove it. Network Center changes none of them: they will no longer find these entities. Dashboards written in YAML are not read; the window says how many there are.

![Removal of an equipment that automations and a dashboard use](screenshots/removal-uses-en.png)

**If it comes back one day**, it goes through the discovery like a device never seen, with its notification if you turned it on. It takes back neither its former name, nor its place, nor its settings.

**On the MQTT broker**, Network Center erases only what its own Wi-Fi listeners kept of the device, which removes their tracker of it from Home Assistant, even when the listener is switched off. The messages of other integrations stay. If the broker does not answer, the device is removed all the same and a message says that those messages remain. A device the listener hears again is announced again at once, as one never heard. A listener older than 2026.12.3.13 does not know the command that makes it forget a device: it announces a removed device again only once it, or Home Assistant, restarts, whether it hears it or not. Update it.

The Journal keeps its past lines, and says when the device was removed. Settings backups you made earlier still hold it.

Home Assistant may still know a device you removed, and would name it again at each reading. To keep it out, Network Center keeps a digest that gives back neither its name nor its address and that no screen shows. It goes when the device comes back, or when Home Assistant no longer knows it.

## Maintenance and recovery

[Français](fr/user-guide.md#maintenance-transfert-et-retour-arrière)

![Sidebar configuration with the display settings open](screenshots/configuration-en.jpg)

In the schematic and the constellation, a wired link shows its declared Ethernet speed and the state of the device at its far end. Its thickness grows with the speed, from 100 Mbit/s to 10 Gbit/s. While the device responds, a glow runs from the parent to the child, faster on a faster link; while a failure is being checked, the glow turns amber and runs in fits and starts. The colour only changes when something is wrong: red when the device is absent, faded and dotted for the links beyond a fault (only the failing link stays red), blue in maintenance, dotted in allowed sleep or when powered off. A stretch of wire shared by several devices shows the liveliest of them. Measured traffic keeps its own moving dots and replaces the glow on its link.

In **Configuration → Supervision**, **Network watched from** names the observer, the point the network is seen from: normally the device that runs Home Assistant; **Change…** selects another one.

In a panel equipment record, choose **Edit** to open its existing settings directly. **Save** applies the integration’s native validation. **Close** discards your edits. In the **Journal**, select an equipment name to open its record.

Discovery and notification settings are covered in the [inventory guide](network-inventory.md#discovery-and-supervision-controls).

**Configuration → Supervision** holds the settings shared by every equipment, also offered in **Configure → Supervision**:

| Setting | Default | Range | Effect |
| --- | --- | --- | --- |
| Delay before an incident opens | 120 s | 0–3,600 s | How long an equipment may stop responding before it is absent and an incident opens. An equipment's own grace period still wins. |
| Validity of a presence reading | 300 s | 10–604,800 s | Age after which a connectivity reading no longer counts, for equipment without their own value. |
| List a persistent fault to do after | 3 days | 1–30 days | An equipment still silent after this many days appears under **Administration → To do**. |
| Keep resolved incidents | 30 days | 1–365 days | Resolved incidents older than this leave the history. |
| Maximum resolved incidents kept | 500 | 50–5,000 | Size limit of the resolved history. |

Each duration is typed as a number and a unit. Select **Save** to apply the changed values at once; every card and the panel follow immediately. They are part of the full backup. A shorter retention or a smaller history removes resolved incidents at once and for good: before saving, the panel says how many would go and asks you to confirm; the native form asks the same question once.

**Configuration → Display** turns the status animations on or off for every card and the panel: the pulsing status dots (a slow breath when responding, a blink while being checked, an alert pulse when absent, a ring when unreachable, a slow fade when asleep or unknown) and the red incident count. The same switch, **Animate status indicators**, appears in **Configure → Display**. A card's own `animations: false` or `animate_status: false` still stills that card, and the reduced-motion preference of the device stops all motion.

Times read in 12 or 24 hours as your Home Assistant profile says (**Profile → Time format**): the panel, the cards, the Journal and the quality charts all follow it.

The search of **Configuration** finds a setting or a source by its words and opens its section. No search of the panel minds accents, capital letters or the way you spell Wi-Fi. A section, or a block of it, says beside its title how it is saved: **Applies at once** for Discovery, Network sources, Agents, the alerts and the colours; **With the Save button** for the delays, the thresholds and the declaration windows; the alert rules are each saved in their own window.

Select **Maintenance** in a device’s details, or **Maintenance…** on an incident, to choose a duration at once: 15 min, 1 h, 4 h, until the next 8:00 (in the time zone of your Home Assistant profile) or no time limit; the dialog says how many devices below it are covered, and **Undo** stays available for ten seconds: a maintenance the device already had comes back with its own end. In **Administration → Devices**, tick one or several devices and use **Maintenance…**; **Paused** lists what is paused and holds the maintenance of the whole network (see [Paused](#the-list-of-devices)). Maintenance survives a reload and is separate from device power control. The Home Assistant maintenance switches can also enable or disable supervision.

Under **YAML import and export**, download a private backup before making broad changes. Closed, the section gives the date of the last export, or says that none was made. Paste an exported document and choose **Merge** to match nodes by UUID or **Replace** to use the document's node list. Check the preview before applying: it names each record the document adds, changes or removes, with the fields a change touches. A replacement that removes records asks for confirmation and offers **Export first**. A refused document says why (invalid YAML, size, duplicate identifier, unknown field, missing reference, loop or invalid value) and where in the document. A concurrent graph change requires a fresh preview. The integration saves the preceding tree locally: **Download the tree from before the last import**, then import it in Replace mode to roll back. That file is not a backup of your settings, which **Settings backup** below makes. WAN and discovery options live in the integration settings and are outside the tree export.

### Network sources

**Configuration → Network sources** holds everything Network Center reads, in the six groups of the overview: **Who is connected**, **Addresses**, **Names and makers**, **Internet access**, **Traffic and power** and **Home Assistant devices**. A group is folded: it says how many of its sources are active and names them, and opens by itself when one no longer answers. Open, it gives one line per source: its state, what it brings now, or why it no longer answers or gives nothing, its switch, which applies at once, and for an integration the link that opens it in Home Assistant. The agents and the Wi-Fi listeners stand there too, without a switch: **Open the agents…** leads to their section.

The search finds a source by its name or by what it says, and three choices keep every source, those **To check** or those that are **Off**, each with how many the search finds. When the choice hides results, the page says how many and shows them on demand. What belongs to a group stands at its foot:

- **Addresses**: how often the addresses are read again, and the network swept when the sweep is on: every 5 minutes by default, from 1 minute to a day.
- **Names and makers**: what the devices announce by themselves (Bonjour, UPnP, the maker from the MAC address), then what Network Center asks them, how often and from what hour, and **Ask now**.
- **Internet access**: **Internet access (WAN)** says which sensors are read; **Change…** selects the connectivity, throughput, latency and line entities and the allowed age of readings. The connectivity sensor of an integration that publishes on change (a template, MQTT, ESPHome, a cloud service) holds for as long as it is available, whatever its age, as for an equipment: the allowed age applies to sensors read on a schedule.
- **Who is connected**: the Home Assistant Wi-Fi entities, read when you open them.

### Thresholds

[Français](fr/user-guide.md#seuils)

![Configuration, Thresholds section, with one changed value waiting to be saved](screenshots/thresholds-en.png)

Wherever Network Center calls a reading good, slow, old or unstable, the limit is a threshold you can change. **Configuration → Thresholds** lists them in four groups, each with its unit, its allowed range and its default. A value you changed says so, names the default and offers **Restore**; your edits wait behind one bar, **Discard** or **Save**. A threshold applies from the next reading. Changing one creates no incident and no alert; the Journal tells only the save, under **System**. The changed thresholds are part of the full backup. The section is in the panel only.

| Group | Threshold | Default |
| --- | --- | --- |
| Link quality | Wi-Fi signal good from | −60 dBm |
| | Wi-Fi signal weak below | −70 dBm |
| | Signal considered old, and response time left out, after | 15 min |
| | Response time fast under | 20 ms |
| | Response time slow beyond | 100 ms |
| | Radio loaded from a channel busy | 70 % |
| Wi-Fi changes in the Journal | A change is told after staying stable for | 10 min |
| | Lines at most per device and per day | 12 |
| | Group report of a router from | 3 clients |
| | … that change within | 2 min |
| | Unstable device from | 6 changes a day |
| Network quality | Availability in green from | 99 % |
| | Availability in orange from | 95 % |
| | Period counted as degraded from | 5 min |
| | Latency measurement considered failed from | 5,000 ms |
| | Recurring degradation: seen on at least | 3 days |
| | … with a latency multiplied by | 2 |
| | … and higher by at least | 30 ms |
| Addresses | Missing address reported after | 24 h |
| | Ignored record offered for removal after | 30 days |
| | Backbone address change to review for | 7 days |
| | Last known access point kept for | 30 days |
| | Unknown link asked about after | 3 days |
| | Device nothing reports any more forgotten after | 365 days |

Four pairs keep their order, and the section says which one is wrong: a good signal above a weak one, the fast response time under the slow one, the slow response time under the failed latency, the green availability above the orange one. The limits of the probes (the address sweep, reverse DNS and the identification probes) and the technical limits stay fixed. The figures this guide quotes elsewhere are these defaults.

The last delay of the table concerns the devices seen once. Network Center remembers each of them, so that a device is announced as new a single time. Once nothing has named a device for that delay (a year by default: neither Home Assistant, nor a router, nor a cache, nor a Wi-Fi listener), it is forgotten, as the passing phone of a guest is: seen again after that, it is announced as a new device. A device something still lists is never forgotten, however long it stays away.

## Notifications

**Configuration → Notifications** holds everything Network Center sends: who is told, when and of what. Everything but the rules is saved as it changes. The messages are written in the language of Home Assistant (**Settings → System → General**); when you change it, the next message follows, and so do the title of the sidebar and the name of the **Network Center** device, without a restart. A recipient you rename in Home Assistant is followed too.

![Notification settings with synthetic recipients](screenshots/alerts-en.png)

### What is notified

- **An important device no longer answers.** The backbone (routers, switches, access points, and whatever carries other equipment) and the equipment marked critical, after 5 minutes. Its return is told too, with how long it was away. **Show the N** lists them. An observed equipment never alerts: supervise it first. Nor does one declared with an intermittent connection, unless it misses an expected check-in: its silence is normal. An access point that is told this way is also told when it [loses its cable](#an-access-point-that-lost-its-cable), then when the cable is back.
- **The Internet access is down**, after 2 minutes: when it goes down if your phone can still be reached, and always when it comes back, with how long it lasted.
- **The IP address of a backbone equipment changes**, turned off by default (see [Addresses](#addresses-mac-ip-and-the-address-sweep)).
- **A new device is discovered**, turned off by default: one notification per discovery that finds one, with what is known of it (see [New device notifications](network-inventory.md#new-device-notifications)). It has **its own recipients**: **Recipients…** opens them under the line, and the common ones do not get it. Without a recipient of its own it shows in Home Assistant.
- **The summary of the week**, turned off by default (see [The week in a page](#the-week-in-a-page)).

Each has its switch, the first two their delay, from 1 to 1,440 minutes, and the last one its day and its hour. One more thing is notified, with nothing to set: an agent or a Wi-Fi listener that is not on the same version as the integration (see [Agents](#agents)). When a router takes others down with it, you are told of the router, with how many devices are behind it, not of each of them.

### Who is told, and when

Under **Recipients**, choose one or several notification entities of Home Assistant: the app of a phone creates one by itself. **Without a recipient, alerts show in Home Assistant only**, and **Administration → To do** says so until you choose one or select **That suits me**.

During the **silent hours** nothing is sent. At the end, one message says what is still down, and an Internet outage that ended in the night. What came back meanwhile is in the Journal.

Equipment that stops together makes **one message**, sent 30 seconds after the first alert. An absence that is over before you could be told makes one message, not two.

**Send a test** writes to every recipient, then says how many accepted it and what each one answered. “Accepted” means that the service took the message, not that the phone showed it. A test appears nowhere else: if nobody accepts it, Home Assistant does not show it in their place. The last automatic send has a line of its own, which a test never changes.

**When a recipient cannot be reached**, Home Assistant shows the alert at once, and Network Center tries again after 1, 5 and 15 minutes, then every hour, for a day. The message then says that it is late. **Administration → To do** names the recipient, how many alerts it has not received and since when. A message sent to a phone while the Internet access is down may be lost without anyone saying so: it is told again once the access is back.

### For the other equipment

A **rule** covers an equipment, a Home Assistant label or area, or a whole network, and wins over the settings above for the equipment it covers. Rules are listed in the order they apply: equipment, label, area, then network. Each line shows the absence delay, what else is reported, the silent hours and the recipient. Select a rule to change or remove it in its form; **Add a rule** asks first what it covers. A rule sets the absence delay, the return and connection notifications and an optional daily summary, which counts the transitions observed on days with activity. Its recipient and its silent hours are optional: left empty, the common ones apply. A label or area removed from Home Assistant keeps its rule, shown as removed, so it can still be deleted.

**An important equipment covered by a rule that has no absence delay is not told as absent**: the rule decides. Its record says so.

### The delay of one equipment

Open the record of an equipment and select **Edit**. **Absence alert** takes minutes, from 1 minute to 30 days: 5 for a NAS, 1,440 for a mower. It wins over every rule. **0** turns the absence alert of this equipment off, even if it is important. Left empty, the rules apply, then the alert of the important equipment. **Notify when back online** also tells the return. An empty recipient uses the common ones.

The record says, under **State → Alert**, after how long, whom and why this equipment alerts, or why it does not, and offers, each under its own words:

- **Change the delay of this device…**, **Give this device its own delay…** or **Add an alert for this device…**: the form of this equipment, opened on its delay. Nothing else changes. Under the field, the form says what an empty delay follows today.
- **See the common setting…**: the notification settings, shared by every important device, where each change applies at once.
- **See the rule…**: the rule that decides, named in the record (*rule Area · Office*). The form says what the rule is about and for how many equipment it decides. **Change its rule…** opens a rule written for this equipment alone.

A new rule starts with the delay of the important equipment; **0** means no absence alert for what the rule covers.

The delay starts with the first absence observed. A sleeping mower with a working Ping source can trigger an alert while staying neutral in the health of the network. An unknown reading, a return, a maintenance or a pause of supervision interrupts the count. Each continuous absence is told once. **Diagnostics** gives the start of the absence, the time the alert is due and its time. After a restart the time already observed is kept and the count resumes with the next valid reading; the time Home Assistant was stopped is left out. The Journal and the history of the equipment keep the alert and the return.

### When Home Assistant can no longer save

A full or write-protected disk stops Home Assistant from saving without any visible sign. Network Center writes a few bytes every five minutes to find out: a banner above every tab, and an entry in Repairs, then say since when. **Alerts still leave.** What is no longer kept is your settings and the history: free some space, and the banner leaves by itself.

## Network quality

Open the **Quality** tab and select **24 hr**, **7 days** or **30 days**. The header says which period is shown and when the report was read; a period read a moment ago reopens at once. 24 hr are the last 24 hours; 7 and 30 days are days of the calendar, today included, as in **Journal → Week** and in the **Stability** tab of a record.

- **Key figures.** The availability of the Internet access and of the local network over the observed time, with the number of outages, their total duration and, for the local network, the degraded time, which counts as available. A percentage is never rounded up: 100 % means that no outage was recorded. Then the median latency and the mean traffic of the period, each with its number of readings and a small curve. Over 7 and 30 days the traffic rates come from Home Assistant's hourly statistics when their sensor has them, and their count reads as hourly means.
- **What the figures rest on.** When more than a hundredth of the period was not measured, the key figure gives the time it was observed beside its percentage: 100 % over one hour is not 100 % over a day. Without any measurement it is a dash. One sentence under the figures gives the observed time otherwise and, when a single stretch has no measurement, its dates. Time without a measurement comes from Home Assistant being stopped or restarting, or from an incomplete Recorder record; a run of Home Assistant that ended abruptly counts up to its last recorded state. Percentages cover the observed time, and Recorder retention limits the historical range.
- **Availability.** One strip per network, one cell per hour (over 24 hours) or per day: green when the network answered throughout, orange when the local network was degraded for five minutes or more, red when an outage started or lasted in it, hatched grey without a recorded measurement. A cell hatched over its own colour was measured in part only, with or without an outage. A shorter degradation leaves the cell green, with an orange line at its foot; select the cell to read how long it lasted.
- **Measurements.** Under the strips and on the same columns, the median latency and the mean download and upload traffic of each period; the dashed line is the upload. Hover or touch the plots to read a period; over 7 or 30 days, zoom with the wheel or a pinch, or use the slider below them.
- **Selected period.** Select a cell, a column of a plot or an outage to read that period beside the charts: availability, outages, measurements and their counts. It is shaded on the plots. **‹** and **›** move to the previous and the next period; to read what happened that day, open the **Journal** tab on it. The report opens on the most recent period with an outage.
- **Outages.** The ten most recent outages of each network, newest first, with their start and duration. Choose equipment in **Compare with equipment** to read that equipment's own quality: a key figure with its availability over the period, its absences and their total duration (the time it slept, was under maintenance or was switched off on purpose is left out, and given apart), a strip of its own under the two networks, grey for a period spent that way, and what it did during the Internet outages, or, without an outage, that there is nothing to compare; **Diagnostics** then opens that equipment.
- **Recurring degradation** lists the patterns described [below](#recurring-degradation-and-infrastructure-changes).
- **Read aloud.** Under each plot one sentence says what it shows: the median latency with its lowest and highest values and their dates, the number of samples and the longest stretch without a measurement, or the mean traffic down and up. Screen readers announce it with the plot.
- **Sources** names the entity behind each measurement; select one to open it in Home Assistant.

The colours of the availability, the five minutes of a degraded period and the failed latency are [thresholds](#thresholds) you can change. A latency reading of 5 seconds or more is treated as a failed measurement (a speed test that timed out, for instance): it is left out of the median, the plots and the recurring patterns, and counted as discarded. Latency is the median of the retained samples in milliseconds; traffic rates are arithmetic means.

![Network quality report with a synthetic equipment](screenshots/network-quality-en.png)

The Diagnostics of an equipment open the Home Assistant entity of a service when you select it. Polling sources also offer a refresh button.

## Recurring degradation and infrastructure changes

Open the **Quality** tab (in the tabbed card, **Overview → Network quality**) and select **7 days** or **30 days**. A four-hour period must recur on three different local dates. A LAN degradation or LAN/Internet outage must last at least one minute with an observed onset. For latency, at least three samples inside and three outside the period on the same day must support a median increase of both 30 ms and a factor of two. Recorder gaps, sparse sampling and a single spike do not establish recurrence. The report shows the affected dates and sample or episode count. The three dates, the factor and the 30 ms are [thresholds](#thresholds); a pattern that only a changed threshold reveals is shown without a new Journal line.

At 08:05 local time, active supervision checks the previous seven days and adds newly recurring patterns to **Journal**. To see the current IPv4 gateway and DHCP server, open **Journal → Comparison → Host network**. This reads the active host lease. Hosts without accessible NetworkManager show unavailable.

The first inventory scan establishes the baseline. Subsequent manual or scheduled scans journal positive changes, including gateway MAC changes witnessed through ARP. A newly seen BSSID must be reported by a client on a configured SSID. A new BSSID can represent another radio on an existing access point. With automatic discovery off, these observations happen only on manual scans. Network sources can disable NetworkManager, DHCP or ARP independently.

## Journal

In **Journal**, use the date controls to browse a day, return to **Today**, or refresh. The day opens with what was already open at midnight (a fault, a maintenance, a device switched off on purpose), then tiles count its lines by family: **Faults**, **Availability**, **Internet**, **Interventions**, **Wi-Fi and addresses**, **Discovery**, **Trends** and **System**; select a tile to keep its lines, search the day, or choose one of the devices the day names to keep only its lines. Each line gives the time, the subject (a link that opens the equipment's record in a window over the Journal), what happened and its details: how long it lasted, what else it affected, and who reported it. One fact makes one line: a fault tells the devices behind it, a departure and return the same day make one line with the duration (“Did not answer · for 10 min”), so do the failure of a source and its return, and Home Assistant starts make one **System** line. A fault that began on another day ends with a line that says how long it lasted and what ended it: the equipment answers again, or a maintenance, a failure upstream or a setting closed it. A device found by its address alone reads by the name it has today; one the inventory holds no more keeps the recorded name, marked **No longer in the inventory**. Routine (the sleeps of a device that sleeps on purpose, a device that changes state many times) stays folded under **Show N routine lines**. A day without a fault says how many supervised devices stayed online all day, how many slept and whether the Internet access stayed available. A day without changes names the last earlier day that has some, within a month, and opens it. The Journal also tells the changes made by hand (a device added to Network Center or removed from it, moved, merged, its tracking, an import with what it added, changed and removed, a switch-off on purpose) and a client's held Wi-Fi changes (band, connection or access point named by the router, after ten stable minutes) and, where a [Wi-Fi listener](#wi-fi-listeners) hears them, a radio that moves to another channel and a network whose protection changes. From three changes of access point or band in a day, those of one device fit on one line (“Changed access point or band 20 times”), and **See the details** gives them one by one. When one router reports the same change for three clients or more at once, usually because it restarted or changed its own settings, the Journal tells it as one event under the router, with a start, a progress and an end: “The router suddenly reports 21 devices as Wi-Fi” (or “on 5 GHz” for a band, “under Hall access point” for an access point), then the label **In progress** and “8 of 21 still reported that way” while it lasts, then one closing line, “The router no longer reports these devices…”, with its duration and what became of the clients. None of these clients gets a line of its own, and a client that comes back to what it held before is never told, however long it took; one that ends up elsewhere is told from the value it really held before. A client switched off or removed does not hold the end. The devices one discovery scan finds together share one line that counts and names them. A change made by an administrator carries the mark **Action** after its subject. On a phone the day stays on one line, then the search, **Filters** and the refresh: the family tiles and the choice of device fold behind **Filters**, which counts the filters in use, and a line under it names them, counts the lines shown and offers **Show all**. The **System** family also tells each save of settings, on one line that names the setting, or the Configuration section when a save changes several, with each value before and after, or what a list gained and lost, and whether the change came from the panel, the integration options or a Home Assistant switch; a discovery you run by hand, with the devices it read and found; and a pass of discovery or address reading that fails, with the step that failed. The automatic passes (automatic discovery, address reading and its sweep, the identification probes and reverse DNS) make one routine line per mechanism and per day, marked **day**, that counts the passes and sums up what they found. What each client held last, and a group report still in progress, survive a restart of Home Assistant.

## The week in a page

[Français](fr/user-guide.md#la-semaine-en-une-page)

![The last seven days in a page](screenshots/week-en.png)

In **Journal**, the **Week** button sums up the last seven days, today included:

- **One sentence and five figures**: Internet outages, failures, short absences, devices discovered, median latency.
- **To look at**: only what still holds. An equipment that does not answer, a source that fails, a latency that rises at the same hours, an equipment that often changes state, a Wi-Fi radio that keeps changing channel (with how many times, on which channels and which days), a weak signal, advice or new devices that wait for you. What is over is not there.
- **What changed**: equipment added or removed, a radio that changed channel (with every channel it went through), a network protected in another way, a backbone address, settings saved.
- **Failures of the week**, when there were some, with how long each one lasted.

An equipment opens its record over the page. Nothing is measured or recorded for this page: it reads what the Journal and the quality report already know, for as long as Home Assistant keeps its history (ten days by default).

**Receive it every week.** Under the summary, or in **Configuration → Notifications**, turn on **Receive this summary** and choose the day and the hour. It goes to the [recipients of the alerts](#who-is-told-and-when), after their silent hours, or stays in Home Assistant if you chose none. It is off until you turn it on, and **a week with nothing to report sends nothing**: no failure, no Internet outage, nothing to look at.

## Equipment diagnostics and history

Open the **Network** tab, select an equipment and choose the **Diagnostics** tab of its record. It shows its effective state, the reason and last sign of life when available, the declared upstream path with each parent’s current state, related active incidents and individual service results. Read the path from the immediate parent towards the router. A failed service can coexist with a reachable host.

The **Last 24 h** tab reads Home Assistant Recorder when it is first shown. It gives the lines the **Journal** tab would give for this equipment over the last 24 hours, newest first: its own changes of status and network changes, the network lines (Internet, maintenance of the whole network, Home Assistant starts) and what was already open 24 hours earlier. Completed status intervals show their observed duration when both ends are available. An unknown equipment state is a gap in knowledge. Recorder retention, exclusions and disabled entities affect coverage. Close the record and open it again to refresh. This view stores no separate history and runs no network probes.

![Equipment diagnostics and Recorder history](screenshots/equipment-diagnostic-en.png)

## The last 30 days of an equipment

[Français](fr/user-guide.md#les-30-derniers-jours-dun-équipement)

![The last 30 days of a client in its record](screenshots/equipment-life-en.png)

The **Stability** tab of a record tells whether an equipment is steady. Choose the period on its first line, **7 days** or **30 days**. A period is counted in calendar days, today included: seven days are today and the six days before it, so the tab shows seven cells.

- **Two figures**: the share of the measured time it was online, and its outages, with the time they were counted over when a part of the period was not measured.
- **Day by day**: one cell per day, red after an outage, grey when it was asleep, under maintenance or switched off on purpose all day. A hatched day was partly not measured, because Home Assistant was stopped for instance: that time is never counted as an outage, and a red day can be hatched too.
- **Its access points**: where it spent its time, and how many times it moved from one to another.
- **Wi-Fi signal**: its average and its lowest value, day by day, when the equipment has a signal sensor of its own in Home Assistant.
- **Worth remembering**: its outages, its moves, what you changed, with their dates.

**The presence of a person is never told.** For a phone or a watch linked to a person of Home Assistant, or that gives a position, the tab sums up its access points and its signal over the whole period, without a day, an hour, a departure or a return. An equipment that is only observed has none either: supervise it to follow its outages. What the radios of an observed access point do is still told, a change of channel for instance: it says nothing of anybody.

Nothing is recorded for this tab. Home Assistant keeps ten days of history by default: the tab then says so and starts there. To keep more, set `purge_keep_days` in [Recorder](https://www.home-assistant.io/integrations/recorder/#purge_keep_days).

## On-demand diagnostics and assisted identification

Open **Network → equipment → Diagnostics → Run diagnostics** to check from Home Assistant Core. The two local probes send one ICMP echo to the configured equipment and router. The other checks resolve `www.home-assistant.io` and establish TLS on port 443. A device can ignore ICMP while its services remain online. A missing IP or disabled Ping source skips the local check. The checks run only on request. The DNS and TLS checks are the only point where Network Center reaches outside the local network: they contact the public `www.home-assistant.io` server and send it nothing about the network. Every other function stays on the local network.

Open a device of **Administration → Devices**, then **Identity and attachment**, for assisted identification. Choose a reported type, manufacturer or model, or enter your own. The buttons identify the sources. Save your choices, or clear a field and save to remove the override. What you type stays while the network goes on; if somebody else saved another description meanwhile, it is shown and you save again. Changes affect the inventory description only.

## Network discovery in device details

Open the record of a device, then **Diagnostics → Technical details**. **mDNS / DNS-SD** shows service types and ports announced for its configured IP (for example, printing on `_ipp._tcp`). **SSDP / UPnP** shows advertised device types, such as a media server. Both use Home Assistant discovery when enabled and require a unique configured IP. **Network interface vendor (OUI)** uses the local aiooui database for globally assigned MAC addresses. These hints describe the interface and services. Reachability, Wi-Fi band and access point use their own sources.

## Source lifecycle

[Français](fr/user-guide.md#cycle-de-vie-des-sources)

Network Center tracks the Home Assistant registry identity of each selected source. Renaming a registered entity updates its assignments. Deleting it takes it out of every device, monitor list and WAN option that reads it. When one entity certainly replaces it, for example after an integration was removed and set up again, the record reads that one instead and the Journal says so. Otherwise **Administration → To do** lists what the record lost, and Network Center gives it back by itself if the entity returns within 30 days, unless you selected **Got it** meanwhile. A disabled, unavailable or sleeping entity keeps its binding. The integration reconciles stored identities at startup, including changes made while it was unloaded. A manually defined source with no registry identity and no deletion record remains available for review in Repairs. Removing an external device, area or label clears its known associations. The equipment of the tree and the incident history have their own lifecycles. Historical backups retain their contents, and the restore confirmation names what is no longer there.

## Delivery and recovery

The Journal distinguishes simultaneous changes. Merge previews list affected device and network alert rules. Choose which rule to retain if both differ. When a restart leaves a send uncertain, Home Assistant shows the alert too. The daily quality assessment catches up after startup and retries temporary failures.

Discovery saves new observations and enabled alerts together. If Home Assistant restarts during delivery, it resumes pending work. Discovery events include a stable `change_id` for automations that need to ignore repeats. If an external notification may already have arrived, recovery uses a local notification. Daily degradation reports also resume pending Journal entries.

## Troubleshooting

[Français](fr/user-guide.md#diagnostic)

If the backend is temporarily unavailable, an open card retries automatically with a delay of up to 30 seconds. After the integration is reloaded, open cards and the panel subscribe again by themselves. If an unexpected reading stops the supervision refresh, the last state is kept, the integration retries every 5 seconds and **Repairs** shows the error class and code location until a refresh succeeds. Damaged maintenance data is ignored with a warning instead of blocking setup. If the incident journal contains unreadable records, the integration preserves a private local recovery copy before restoring valid records. The warning log gives the number of rejected records or sections.

| Symptom | What to check |
| --- | --- |
| Card type is unavailable | Confirm the integration loaded on the supported Core, then refresh the browser to load its local resource. |
| Network unavailable | Check that the integration is loaded and the account is an administrator. |
| Source is missing | **Settings → System → Repairs** reports missing references after 30 seconds. Select the affected device or **WAN** in the repair to open its settings directly. A present entity that is temporarily unavailable remains a monitoring condition. |
| Source associations need review | **Repairs** reports duplicate device associations, shared connectivity sensors and linked devices with several possible connectivity sources. Select the affected device to open its settings and correct the association. |
| WAN metric is unavailable | Verify the entity's state, unit and validity period in the WAN options. |
| A device does not appear in discovery | Check that its registry entry is enabled and has a network MAC address or a registered device tracker. Check whether it is already linked or hidden from discovery. |

Enable server-side debug logging with the existing Home Assistant logger settings:

```yaml
logger:
  logs:
    custom_components.ha_network_center: debug
```

Use the browser console's verbose level and filter on `[ha_network_center]` for frontend traces. Share only synthetic examples of a network or redacted diagnostics.

## WebSocket API

[Français](fr/user-guide.md#api-websocket)

The `ha_network_center/` administrator commands cover the snapshots of the network and their subscriptions, node details, incident history, the inventory and its decisions, client placement, the declarations (radios, switch ports, address ranges), the thresholds and the other settings, YAML preview, import and export, maintenance, the Journal days and the quality report. The [specification](../SPECIFICATION.md#api-privacy-localization-and-operations) names the modules that hold their schemas. The current snapshot schema version is 1. The sidebar and card use the same endpoint and local resource.
