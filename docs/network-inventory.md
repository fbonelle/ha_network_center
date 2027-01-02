# Network inventory

[Français](fr/inventaire-reseau.md) · [User guide](user-guide.md) · [Tree YAML](tree-yaml.md)

Open **Network Center → Administration → Devices** with an administrator account: the inventory is the list of devices of that section. Open it to inspect current evidence. Choose **Run discovery** to run manual discovery. Select a device to see its sources, reported addresses and registered trackers before saving a decision.

HomeKit bridge services and registry devices with only GPS trackers are hidden initially. Select **Show HomeKit bridges and GPS-only trackers** to include them. Configured equipment remains visible. When all reported MAC addresses belong to a single configured device, open **Also reported by** on its row to inspect the other names, integrations, addresses and trackers. A new device that several integrations report is listed once, with all its sources, and one answer is for all its reports. Records whose addresses overlap without telling a single device are grouped by shared MAC and remain individually selectable. This view does not change registry records.

The list has three states, each with its count: **To sort**, **Configured** and **Ignored**, and each device is in one of them. It lists devices and nothing else: the network inconsistencies are reviewed from **Administration → To do**, and what changed between two days is the **Comparison** view of the **Journal**. **To sort** holds what waits for your answer: the matches that need a decision, each with its question, then the new devices, which can be ticked and [answered together](user-guide.md#the-list-of-devices). A report that shares a MAC with a single possible equipment asks for nothing: it is accepted on its own and shows under that equipment, where **Dissociate** rejects it and returns it to the list. A new address one or two steps from that of a configured gateway, router, switch or access point, or ending like a BSSID one of its radios declares (same last five octets), waits in **To sort** with a question of its own, as a probable second interface of it: **Attach to it** joins it to that equipment, and adding it as its own device answers that it is not. A privately made-up address proposes nothing.

Under **Also reported by**, confirm a match to retain it on that equipment, or reject it to return the report to the inventory as a separate candidate. Rejection alone creates no equipment. Select **Create** and save a supervision or observation policy to create a separate record. You can undo the rejection before creating the equipment.

![Review a synthetic weather station discovered by DHCP and ARP](screenshots/inventory-en.png)

## Discovery and supervision controls

**Configuration** holds nine independent switches, each with its subject, which apply immediately: **Network supervision** in **Supervision**; **Automatic discovery** and **Discovery events** in **Discovery**; **New device notifications** in **Notifications**; **Address sweep**, **Names by reverse DNS**, **Names by mDNS**, **Names by NetBIOS** and **Identification by SNMP** in **Network sources**. The probes, the address sweep, reverse DNS and the three identification probes, are off by default; the user guide explains [what they do and do not do](user-guide.md#addresses-mac-ip-and-the-address-sweep). Under **Supervision**, edited delays and incident retention wait behind one bar: **Save** applies them at once. In the list of sections, each one sums up its values in force, for example the delay before an incident or the recipients.

The notification of new devices is set with everything else that is sent, in **Configuration → [Notifications](user-guide.md#notifications)**: the line **A new device is discovered** has its switch, and **Recipients…** opens its own recipients under it, which you can prepare even while the notification is off. Chosen recipients appear as chips; remove one with its ×, and add another from **Add a recipient**, which lists the remaining `notify.*` entities. These recipients receive the new-device notifications, which the common recipients of the section do not get. An empty selection uses Home Assistant persistent notifications when notifications are enabled.

**Configuration → Discovery** recalls on one line whether that notification is on and whom it goes to, with **Set in Notifications**, which opens that section. Under **Discovery scope**, **Container networks** includes the devices of the internal container networks in the next searches. From inventory, **Configure discovery…** opens these settings in a window over the inventory, without starting a scan and without leaving the tab; from there, **Set in Notifications** opens the notifications in the place of that window, over the inventory still.

![Configuration → Supervision, with the switch that watches the network](screenshots/network-controls-en.png)
![Discovery, the reminder of the notification and the scope of the search](screenshots/discovery-settings-en.png)

Open **Settings → Devices & services → Network Center → Configure → Network inventory**. This form holds the four settings below. Each of them, like every one of the nine controls of **Configuration**, also has a Home Assistant switch for use in dashboards and automations.

| Setting | Default | Effect |
| --- | --- | --- |
| Automatic discovery | Off | Reads sources on startup and every five minutes, even with the panel closed. Manual discovery remains available. |
| Discovery events | Off | Emits `ha_network_center_device_discovered` for a new candidate and `ha_network_center_source_discovered` for an additional report on configured equipment. Both include `entry_id`, `key`, `name` and `sources`. Source events also identify the owning topology node in `node_id`. |
| New device notifications | Off | Groups newly discovered devices from each scan into one message that says what is known of them: see [New device notifications](#new-device-notifications). Choose notification entities as recipients or leave them empty for a Home Assistant persistent notification. |
| Network supervision | On | Suspends or resumes health evaluation and incident changes. External monitors operate independently. The header shows when supervision was suspended. |

The first scan silently establishes a baseline. Later scans recognize previously seen registry identities and MAC addresses across restarts. An IP change or a known device returning is not a new device. Ambiguous identities remain available for review. The inventory shows the last scan, change count and next scheduled automatic scan. Adding or supervising a device requires an explicit decision.

### New device notifications

One device found by a discovery gives one notification, and several devices found by the same discovery give a single one. It says what your sources know at that moment, in Home Assistant's language; what nobody knows is left out.

```text
New device: prise-salon
Manufacturer: Example
Wi-Fi 2.4 GHz · Hall access point · network Demo-IoT
IP 192.0.2.47 · MAC 00:00:5E:00:53:47
Name announced by the device (mDNS)
First seen at 15:16
```

| Line | Where it comes from |
| --- | --- |
| Name, in the title | The name given in Home Assistant, else the name the device announces to a probe, else its host name, its manufacturer or its MAC address |
| Manufacturer and model | Home Assistant's registry, a router, SNMP, else the vendor of the MAC address prefix |
| Wi-Fi, access point, network | The router that lists the device, completed by the [Wi-Fi listener](user-guide.md#wi-fi-listeners) when you have one. A cable is not told: a router also says “wired” of the Wi-Fi clients of an access point outside its mesh |
| Probably an interface of… | A MAC address next to the one of a router, a switch or an access point you configured |
| Private MAC address | The address was chosen by the device, as phones do: it may be a device you already know |
| Probably …, already known | The device carries the name of one of your equipment, which nothing sees now (see [A phone that changes its MAC address](#a-phone-that-changes-its-mac-address)) |

**The more discovery mechanisms are on, the more it says.** With the mDNS, NetBIOS or SNMP probe on (**Configuration → Network sources → Names and makers**), the new device is asked at once, and the notification waits for its answer for 10 seconds at most. A device that does not answer is told with what is known. No probe is turned on for a notification.

Several devices take one line each, ten at most, followed by the count of the others.

**What leaves your home.** The whole message, the IP and MAC addresses and the name of your Wi-Fi network included, goes to every recipient you choose. An email account, a push service or an ntfy server outside your home receives it too: choose recipients you would let read it. Without a recipient, the message stays in Home Assistant.

**Open the record.** On a phone with the Home Assistant companion app, touching the notification opens the record of the device in the inventory, and so does its **Open the record** button. The Home Assistant notification carries the same link. If you added the device meanwhile, the link opens the record of its equipment; if the inventory no longer holds it, the panel says so. A message about several devices opens the devices to sort. A window with unsaved changes stays open and asks what to do with them: discard them and the link goes on. The other recipients (mail, file, ntfy…) receive the text. The panel is reserved for administrators: on the phone of another user, the page does not open. When two phones carry the same name in Home Assistant, they receive the text without the button.

### Device history in Home Assistant

Use the existing presence tracker or connectivity entity in **History**, or enable the optional network presence tracker when the device has none. Network Center also exposes equipment health. Recorder stores changes according to your inclusion and retention settings. Template sensors are optional for custom summaries. The private discovery store keeps identities already seen and the latest scan summary so purging Recorder cannot generate new-device alerts. It does not duplicate the time series.

## Where devices come from

| Source | What can appear | Limit |
| --- | --- | --- |
| Home Assistant device registry | Enabled devices with a network MAC, a registered device tracker, and devices already linked to the tree | Integration-owned topology devices are excluded to avoid rediscovering themselves. |
| Home Assistant DHCP discovery | A hostname, IPv4 address and MAC from Core's cache, including devices with no HA registry entry | A cached lease can outlive a connection. |
| Router client trackers | The IPv4 address and host name a router integration reports for each client, read from the tracker's attributes | A present client's address is a network reading; the last address of an absent client is kept as its last known one. |
| The device itself | The IPv4 address a device states in one of its Home Assistant sensors, the host an Uptime Kuma ping monitor pings, the address of the device's configuration page | Used only while no network reading gives an address, in that order. Private addresses only. |
| Local IPv4 neighbour table (ARP) | Completed Ethernet mappings visible in the Core process's Linux network namespace, including unnamed hosts | Read without sending packets. With the optional address sweep turned on, Home Assistant first resolves every address of its own private networks, so that the table also holds equipment it never talked to. A container may see only its bridge and gateway. Offline neighbours can remain cached; silent or routed clients may be absent. |
| [Wi-Fi listener](user-guide.md#wi-fi-listeners), when one is installed | A client it hears exchanging frames with a declared BSSID: it joins the device of its MAC address, or arrives in **To sort** | Optional. A listener hears one channel at a time, within its own range, and only the BSSIDs you declared. |
| Saved topology | Equipment you created, associated or ignored | Saved decisions remain available when the original discovery source disappears. Unreviewed suggestions reflect the current sources. |

Nmap Tracker can supply registered trackers for additional networks where you have configured that integration. Network Center reads its existing entities; a tracker attached to configured equipment also counts for its presence (see the user guide). mDNS, SSDP and OUI enrich device details separately. A radio band or serving access point requires Wi-Fi evidence.

A configured router tracker or Ping entity groups its dedicated Home Assistant device under the existing topology node. Shared sources remain separate. Name and IP alone never establish an association. ARP neighbors on Supervisor and Docker container interfaces are hidden by default. To include them, open the integration options and select **Network inventory**.

## Review and apply

1. Choose an equipment entry. Check its MAC, source and any existing tracker. Names and IP addresses alone never merge two records. When multiple devices claim a MAC, resolve the identity in Home Assistant before associating records.
2. For a new device, choose **Add it to the network**, or **It is a device already configured** and the equipment it is. That equipment keeps its identity, its place in the tree and its settings, and takes the addresses of the device: a weather station you already placed under a switch can receive its network source this way.
3. Choose its tracking and any optional entities, then confirm with the button of the window (**Add**, **Associate**, or **Save** for configured equipment). If discovery or the graph changed during editing, the window says so: check the choice again.

| Policy | Effect |
| --- | --- |
| To sort | Candidate only. Opening the list creates no entities or absence alerts. |
| Supervise | Adds the node to supervision. Configure a suitable connectivity source to assess failures; a discovery record alone leaves health unknown. Existing critical importance is retained. |
| Observe only | Keeps the device in the topology and exposes available readings. Its own absence is excluded from incident generation and the supervision denominator. |
| Ignore | Retains a reversible inventory decision. Removes the equipment from the runtime topology and its integration-owned entities. First reassign children, router references or the topology observer if the equipment is in use. |

To change a decision, reopen the same equipment and save the new policy. A MAC shared by two records and two MACs claiming one IP are different situations: a shared IP alone supplies neither identity nor a safe address to copy.

### A phone that changes its MAC address

Recent phones, tablets and computers make up their MAC address and change it from time to time. They then look like new devices. When a new device has a made-up address and the name of a single equipment of yours that nothing sees now, Network Center thinks it is that one: it says so in the notification, and the device, under **To sort**, asks **Is it …?**

![Question about a new device that is probably one already known](screenshots/known-device-en.png)

- **Yes, it is the same device**: its record takes the new MAC address and drops the former one. Its name, its settings and its history stay.
- **No, it is another device**: it stays among the new ones, and the question is not asked again for these two.
- **Later** leaves the question in the list.

Nothing is decided for you: two phones can carry the same name. When both are seen at once, they are two devices and nothing is asked. An equipment is recognised by its name, or by the last host name a source or a probe gave for it; a name that says nothing, such as “android”, is not enough.

When an equipment carries several MAC addresses, its record shows the one nothing has seen for a month as **Former MAC address**, with **Take this address out**. A device that shows it again later is discovered like a new one.

## Home Assistant entities

Reachability, status and maintenance already belong to each active topology node. Select the additional entities individually:

| Selection | Source and behavior |
| --- | --- |
| Network presence | An optional connection-type device tracker. A fresh positive host reachability observation or a client BSSID mapped to a known AP can establish presence. Stale data, a cached ARP/DHCP entry, a failed ping or service-only evidence leave presence unknown. An existing registered tracker is listed and prevents creation of a duplicate. |
| Wi-Fi band | GHz reported by the selected router tracker or mapped from its fresh radio evidence. |
| Observed access point | Name of the AP identified by current radio or router evidence. An estimated parent or an Ethernet uplink alone does not populate this sensor. |

The Wi-Fi band and the observed access point are offered to equipment that can be on Wi-Fi: not to a switch nor behind a declared wired link, unless a source sees the equipment on Wi-Fi. One of them already published for wired equipment keeps its switch, so that you can withdraw it.

For a supervised candidate with only an ARP entry, configure an appropriate host probe under **Settings → Devices & services → Network Center → Configure → Equipment → Edit a device**. A standard Ping connectivity sensor can supply reachability. If the device intentionally sleeps, use observe-only or configure its check-in window. To inspect services separately, use Uptime Kuma service monitors.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| A device is missing | Refresh after it communicates on the LAN. Check DHCP and registered trackers. For another VLAN, use a router or discovery integration that can observe that segment. |
| A tracker is listed but silent | Check the entity in Home Assistant, its enabled state and last report. An existing disabled tracker is still listed to avoid duplicating it. |
| The presence entity is unknown | Check the age and scope of the source. Service availability, an unanswered ping and an ARP entry cannot independently establish whether someone is away. |
| A device cannot be ignored | Review its children, its role as a reporting router and the configured observer. Reassign them before hiding the equipment. |
| An AP or band is unknown | Inspect the client’s BSSID and its age in its record, under **Diagnostics → Technical details**. Declare the radios of the access point in its **Radios and Wi-Fi networks** window. |

Topology YAML and backups include private addresses and registry references. Use synthetic values when sharing an example.

## Complementary sources by equipment

| Need | HA integration | How it fits |
| --- | --- | --- |
| Inventory another subnet | [Nmap Tracker](https://www.home-assistant.io/integrations/nmap_tracker/) | Configure the ranges in HA. Registered network trackers can then appear in the inventory. |
| Observe clients of an ASUS AP | [ASUSWRT](https://www.home-assistant.io/integrations/asuswrt/) or [ASUSRouter](https://github.com/Vaskivskyi/ha-asusrouter) | Reuse their trackers for presence, address and host name. They name neither the access point nor the band: a client BSSID sensor or the placement question gives them. |
| Observe Internet connectivity | [UPnP/IGD](https://www.home-assistant.io/integrations/upnp/) | Select the WAN connectivity binary sensor if provided. Convert cumulative byte counters to rates before using them as speed measurements. |
| Read managed switch ports and speeds | [SNMP](https://www.home-assistant.io/integrations/snmp/) | HA sensors can query OIDs documented by the switch vendor. Automatic LLDP neighbour import and port mapping are possible future extensions. |
| Reuse a network controller | [UniFi Network](https://www.home-assistant.io/integrations/unifi/) or [TP-Link Omada](https://www.home-assistant.io/integrations/tplink_omada/) | The trackers of UniFi Network are read, access point included. Omada is read like any other router, without the access point of a client; it requires a compatible controller and equipment. |

## Network changes

Open **Network Center → Journal**. Each line gives the observation time, equipment link, change and reporting source. An IP or access-point change shows both values; a new access point radio names its network and its BSSID. Select an equipment name to open its topology details or its inventory record. If the inventory holds the device no more, the Journal keeps the name and evidence recorded at the time and marks it **No longer in the inventory**.

Use **Previous day**, **Next day** and **Refresh** to browse the history in the selected Home Assistant time zone (server or local). **Today** returns directly to the current date. **Refresh** keeps the displayed date; new changes can be shown without losing your reading position. Home Assistant **History** and **Recorder** must be enabled and the network changes event entity included in Recorder. Recorder’s retention determines how far back you can go.

The initial discovery scan is silent. Later manual and automatic scans record new equipment, secondary sources and unambiguous IP changes. Supervision records confirmed access-point changes and returns after at least 24 observed hours offline. Restarting or pausing supervision resets that interval. Explicit match decisions are also recorded. You can leave discovery notifications and automation events off and still use this journal. The [Journal section of the user guide](user-guide.md#journal) describes every family of lines, from the faults to what was done to the settings.

![Network changes](screenshots/changes-en.png)

## Resolve duplicate equipment

![A new device several integrations report, associated with a configured one](screenshots/new-device-en.png)

Open **Administration → Devices → To sort**. Compare the configured equipment with the proposed source. The comparison shows the shared MAC and the reporting sources. Expand **Identification and technical details** for the underlying addresses and trackers. Returning to the list restores its filter and position. The record asks **Is it the same device?**: **Yes, the same** attaches the report, **No, two devices** retains a separate candidate, and **Undo** stays available for ten seconds. A new device offers up to four answers: add it (observed by default, with the entities you choose), associate it with a configured device, ignore it, or remove it when nothing sees it; the decision opens the next record of the list. **It is a device already configured** lists every equipment with its address: the one you choose takes the addresses of the new device and keeps its name, its settings and its history; **Undo**, beside the outcome for ten seconds, gives both back as they were. **Merge with another record…** on a configured record makes each difference an explicit choice; use **Choose another record** to return to the search. Opening or leaving a comparison leaves the records untouched. Either review can be reversed independently of the equipment’s supervision policy.

![Taking apart a device associated with an equipment](screenshots/dissociate-en.png)

**Taking a device apart later.** Open the record of the equipment on **Tracking and reports**. **What this equipment gathers** lists each device you associated with it, with its addresses, and **Dissociate…** says first what changes: the device becomes a new device again, under **To sort**, the equipment gives its addresses back with the Home Assistant device and the entities that were that device's alone, and keeps its name, its settings and its history. **Undo** is offered here too. An equipment linked to several addresses in another way (typed by hand, or before this version) lists each of them, its own device included: take apart the one that is not this equipment. One address always stays with it.

To merge two configured topology records, open the record of the equipment you want to keep on **Tracking and reports** and choose **Merge with another record…**. Search for the other record. Review the connections, service monitors and Network Center entities that will be retired. Adjust automations using those entities. Resolve each conflicting setting, then choose **Merge these records**. The original integrations retain their Home Assistant devices.

**Configuration → Network sources** controls which providers Network Center uses. Each switch applies only to Network Center. The same selection is available in Home Assistant integration options under **Network inventory**. Disabling a source preserves configured records and bindings.

![The network sources by group, the names and makers open](screenshots/providers-en.png)

**To sort** counts pending reports, interface proposals and new devices individually; a match accepted on its own is not counted. A shared address with no proposed pair adds nothing to the count. Network sources show what each integration contributes. A network tracker included in the inventory counts as in use before its equipment is linked. Generic power or duration sensors alone do not qualify an integration.

## Identity, coverage and daily comparison

In the list of devices, open a device and expand **Identity and attachment**. The report lists each manufacturer, model, hostname or advertised service alongside its source. A MAC vendor describes the network interface. In the list, a manufacturer read over SNMP or deduced from the MAC prefix names that origin beside it, for example **Manufacturer: Exemplar (SNMP)**. A service can suggest a role. Conflicting descriptions remain visible. Confirmed secondary reports contribute evidence to their owner; pending matches keep their review buttons. The router, access point and Wi-Fi band are independent. A known router can have an unknown access point.

Open **Journal → Comparison**: it opens on **Since yesterday**; choose two saved dates for another period. A device it names opens over the Journal. The changes stand by kind, each with its count: a new device, another IP address, another access point, a source that no longer sees a device. When all its sources still see it, the line says what is no longer known: its access point, its network or its state. Discovery keeps its last successful scan per local calendar day for 31 days. The two displayed timestamps are the actual scan times. On the first day, or when discovery was off, the report identifies missing dates. Run discovery to establish today's baseline or enable automatic discovery for future days.

**Network coverage** lists each configured router, declared LAN ranges, tracker timestamps and address-cache evidence. Missing observations indicate a coverage gap; a source lost for more than 31 days is no longer mentioned. Under **Changes to review**, inspect unexpected BSSIDs on a known SSID, possible shared IPs, changed network routers and changed gateway MACs observed through ARP. Recognizing a change and returning it to review only affect that finding. The two CSV downloads export the selected end-of-day inventory or the differences, including sources. They contain private network data.

![Daily comparison, coverage and review with synthetic observations](screenshots/inventory-report-en.png)
