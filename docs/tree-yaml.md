# Topology tree YAML

[Français](fr/arbre-yaml.md) · [Editor schema](tree.schema.json) · [Lovelace card YAML](cards.md)

Use **Administration → Import and backup → YAML import and export** to configure equipment and its physical links. Start with the [minimal tree](examples/tree/minimal.yaml), [wired backbone and access point](examples/tree/ethernet.yaml), or [monitored server](examples/tree/monitored.yaml). Each example is validated and imported in CI. Replace example entity IDs with your own.

## Identity and wiring

Set `schema_version: 1`. The required `nodes` mapping uses stable keys such as `office-switch` (1–120 lowercase ASCII letters, digits and hyphens, beginning with a letter or digit). Each node requires a display `name`. An optional top-level `observer` selects a node by key. Exports include each node's UUID as `id`. Keep the key and ID when moving or renaming equipment. New nodes can omit the ID. Exports list parents before descendants, with branches first and names sorted within each level.

The child owns its `uplink`. In the following fragment the access point uses the switch as its physical parent and the router as its tracker source. Both keys must resolve.

```yaml
access-point:
  name: Access point
  role: access_point
  uplink: {parent: office-switch, type: ethernet, speed_mbps: 2500}
  sources:
    router_tracker: {entity_id: device_tracker.example_ap, router: gateway}
```

Omit `speed_mbps` for plain Ethernet. Values are positive whole Mbit/s up to 10,000,000, allowed only with `type: ethernet`. In the equipment editor, select Ethernet and optionally select or enter a speed. Clear the speed when changing to Wi-Fi. Device details display declared speed separately from the measured traffic sensor. Enable `show_link_speed: true` in a card to show the speed in its badges. Badges use compact labels by default.

## Field reference

All fields below are optional except `name`. Missing source or identity fields select no manual override. Entity references are Home Assistant entity IDs. Times are in seconds.

| Fields | Meaning and values |
| --- | --- |
| `id`, `name`, `role` | UUID, display name (1–120 characters), and role. Roles are `gateway`, `router`, `switch`, `access_point`, `server`, `device` (default) and `observer`. |
| `icon`, `family`, `root` | Icon such as `mdi:nas`, optional grouping text, and root flag (default false). A root has no physical parent. |
| `uplink.parent`, `type`, `confirmed`, `speed_mbps` | Parent key, medium (`ethernet`, `wifi`, `mesh`, `unknown`), manually verified link (default false) and optional declared Ethernet speed. |
| `uplink.type_unknown` | Boolean, default false. Nobody knows how this equipment is linked: Administration stops asking for its link. Declaring a link or another parent clears it. Without a declared type the link is detected from the router and the radios (see the user guide); this field is never needed for that. |
| `uplink.port` | Optional. The port (1–256) of the parent switch this equipment is plugged into. The parent must be a switch that declares at least that many ports, the link must not be a radio link, and a port is used once. |
| `ports.count`, `speed_mbps`, `fast.count`, `fast.speed_mbps`, `uplink` | For a switch only: its number of ports (1–256), their speed in Mbit/s (optional), how many are faster and at what speed (both or neither; the faster speed is above `speed_mbps`), and the port the switch uses towards its own parent. An unmanaged switch reports none of this: it is a declaration, and the ports in use are deduced from the equipment declared under the switch. |
| `network.ip`, `hostname`, `router`, `subnets` | IPv4, host name, logical router key for a client, list of LAN IPv4 CIDRs advertised by a router or gateway. |
| `network.assignment` | How the equipment gets its address: `dynamic` (default, not exported), `reserved` (a reservation on the router's DHCP server) or `static` (set on the equipment). A declaration. Where the integration of the router gives the addresses it keeps, that list says which ones are reserved and only `static` still counts: see [Address plan](user-guide.md#address-plan). |
| `network.dhcp_range`, `static_ranges` | For a router or a gateway only: the pair of addresses its DHCP server hands out, which may cover the whole network, and at most 8 pairs kept for addresses set on the equipment. Each pair is two private IPv4 addresses, the first not above the second; ranges do not overlap. They feed the address plan and bound the address sweep. |
| `wifi.subnets`, `usual_ssid` | List of IPv4 CIDRs for attachment estimates, client's usual SSID (at most 32 UTF-8 bytes; quote a numeric SSID). |
| `wifi.radios` | What a router, gateway or access point broadcasts: at most 8 radios. A radio has a `band_ghz` (2.4, 5 or 6), an optional `standard` (`wifi4`, `wifi5`, `wifi6`, `wifi6e`, `wifi7`; it must exist on the band: Wi-Fi 5 on 5 GHz only, Wi-Fi 6E on 6 GHz only), an optional `max_rate_mbps` (1–10,000,000, a declared capacity, never a measurement), an optional `channel_width_mhz` (20 or 40 on 2.4 GHz; up to 160 on 5 GHz; up to 320 on 6 GHz, 320 needing Wi-Fi 7) and its `networks` (at most 16). A network has an `ssid` (at most 32 UTF-8 bytes, once per radio; quote a numeric one), an optional unicast `bssid`, unique in the tree, and an optional `purpose` (`main`, `iot`, `guest`), the older place of what `wifi.networks` says. One radio at most may omit `band_ghz`: it lists the names and BSSIDs whose band is not known yet, and takes no standard, rate or width. See [the example](#radios-of-an-access-point). |
| `wifi.networks` | What each Wi-Fi network is for, said once on the router or gateway for all the access points below it: at most 128. A network has an `ssid`, an optional `purpose` (`main`, `secondary`, `iot`, `guest`, `custom`), for `custom` alone an optional `label` of your own (40 characters), and an optional `goal` (`stability`, `mobility`, `throughput`, `compatibility`). On an access point, an entry says that the name is another network there. See [the networks](#what-the-networks-are-for). |
| `wifi.mesh_role`, `backhaul` | Place of a router, gateway or access point in a mesh (`controller`, `agent`, `standalone`) and its link to the network (`wired`, `wireless`). |
| `wifi.broadcast_ssids`, `wifi.radios` as BSSIDs | Older form, still read: a list of SSIDs, and radios given as a unicast `bssid` with an optional `band_ghz`. It means the same radios; an export writes the form above, except for an older declaration that form cannot hold (more than 16 entries on one radio), which is written back in this older form. Do not give both forms for one equipment. |
| `wifi.reported_ap_name` | The names a router gives this access point for its clients, when they differ from the equipment name: one per line, at most 480 characters in all. |
| `wifi.access_point_unknown` | Boolean, default false. For a client known only on its router's network: no source names its access point, and the panel stops offering to place it. Placing the client under an access point clears it. |
| `home_assistant.device_id`, `area_id`, `label_ids` | Registry device ID, area ID and list of label IDs. |
| `sources.router_tracker.entity_id`, `router` | Client device tracker and key of the router reporting it. |
| `sources.ssid`, `bssid`, `network_max_age` | SSID and BSSID sensor entities, plus maximum observation age (1–604800, default 300). A router tracker older than that age no longer counts; an SSID or BSSID sensor keeps its value while its entity is available, because push integrations publish it only when it changes. |
| `sources.connectivity.entity_id`, `provider`, `max_age`, `kuma_mode` | Connectivity sensor, provider (`entity`, `ping_entity`, `uptime_kuma`, `mqtt`), age limit (1–604800, default 300) and optional Kuma scope (`reachability` or `service`). |
| `sources.services`, `power`, `power_switch`, `traffic` | List of Kuma status sensors for individual services, power sensor, power switch and measured traffic sensor on the parent link. |
| `supervision.tracking` | How the equipment is tracked: `supervise` (default, omitted), `observe` (readings kept, its absence opens no incident) or `ignore` (record kept outside the active tree). |
| `supervision.importance`, `strict`, `sleepy` | Importance (`normal` by default, `critical`), strict mode and intermittent device flag (both default false). |
| `supervision.absence_alert_minutes`, `supervision.absence_notify_target` | Delay in minutes (1–43200, zero disables the individual alert, omission inherits the applicable rule, then the alert of the important equipment), optional `notify.*` recipient. Defaults to the common recipients (**Configuration → Alerts**), else a notification in Home Assistant. |
| `supervision.absence_notify_recovery` | Boolean, default false. Also notify on confirmed recovery after an alert. |
| `supervision.expected_checkin_interval`, `checkin_tolerance`, `grace_period` | Expected check-in (1–604800), allowed lateness (0–604800) and grace period (0–86400). Omit to use the engine defaults. |

## Radios of an access point

A router, gateway or access point says what it broadcasts: each radio with its band, and each network name with the radios that carry it. Standard, rate, channel width and BSSID are optional; leave out what you do not know rather than guessing it.

```yaml
access-point:
  name: Access point
  role: access_point
  uplink: {parent: office-switch, type: ethernet}
  wifi:
    mesh_role: standalone
    radios:
      - band_ghz: 2.4
        standard: wifi6
        max_rate_mbps: 574
        networks:
          - {ssid: Lab}
          - {ssid: Lab-IoT}
      - band_ghz: 5
        standard: wifi6
        max_rate_mbps: 2402
        channel_width_mhz: 80
        networks:
          - {ssid: Lab, bssid: "02:00:00:00:00:10"}
```

What the clients gain from it, without anything written on them: a client seen on `Lab-IoT` is on 2.4 GHz, since that name is declared on one band; a client seen on a name a single access point declares is placed under that access point; a client that reports the BSSID `02:00:00:00:00:10` is on the Wi-Fi 6 radio at 2,402 Mbit/s. A BSSID left out fills in by itself when a client reports it without ambiguity. The panel edits the same declaration in the **Radios and Wi-Fi networks** window of the equipment's record.

## What the networks are for

A network is one name within the network of one router, whatever the number of access points that broadcast it. What it is for is said once, on that router:

```yaml
router:
  name: Router
  role: router
  wifi:
    networks:
      - {ssid: Lab, purpose: main, goal: mobility}
      - {ssid: Lab-IoT, purpose: iot, goal: stability}
      - {ssid: Lab-Cameras, purpose: custom, label: Cameras}
```

The bands, BSSIDs, standards and widths stay on the radios of each access point. An access point that lists a name under its own `wifi.networks` says that the name is another network there. A `purpose` written on the radios, as earlier versions did, is still read: it holds while nobody says it once, and where access points disagree the panel asks. The panel edits this in the **Networks** view of the **Wi-Fi** tab.

An export leaves out a value equal to its default (`role: device`, `type: unknown`, a boolean left off, normal importance), so a tree saved through a form exports like the same tree written by hand.

## Preview and validate

Merge matches existing nodes by identity and replaces each supplied node's complete definition. Omitted nodes stay in the tree. The preview names real changes only: a default written out, or left out, is none. Review the fields marked for clearing before confirming. Omitting the observer in a merge preserves the current observer; use `observer: null` to clear it. Replace uses the whole supplied tree. If the configuration changes after preview, run the preview again.

The editor schema validates document structure. The import preview also checks references, ID conflicts, cycles and network rules. Download the current export before editing. WAN options and discovery exclusions belong to the full settings backup.

## Inventory fields

[Tested YAML example](examples/tree/inventory.yaml) · [Inventory guide](network-inventory.md)

`network.mac_addresses` stores normalized lowercase interface MACs: they identify the equipment, and `network.ip` follows the address the sources report for them (a typed address is replaced as soon as a source reports one). `network.unmanaged: true` declares an equipment without an address of its own, such as an unmanaged switch: it is never reported as lacking a MAC or IP address. `home_assistant.inventory_entities` opts into `presence`, `band` and `access_point`. Exports write the tracking as `supervision.tracking`. Documents written before 2026.12.0.3 are still read: `supervision.importance: ignored` means `observe`, and `home_assistant.inventory_hidden: true` means `ignore`. `sources.inventory_tracker` identifies an external network tracker belonging to the linked Home Assistant device.
