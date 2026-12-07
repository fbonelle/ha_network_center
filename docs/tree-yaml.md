# Topology tree YAML

[Français](fr/arbre-yaml.md) · [Editor schema](tree.schema.json) · [Lovelace card YAML](cards.md)

Use **Administration → YAML import and export** to configure equipment and its physical links. Start with the [minimal tree](examples/tree/minimal.yaml), [wired backbone and access point](examples/tree/ethernet.yaml), or [monitored server](examples/tree/monitored.yaml). Each example is validated and imported in CI. Replace example entity IDs with your own.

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
| `network.ip`, `hostname`, `router`, `subnets` | IPv4, host name, logical router key for a client, list of LAN IPv4 CIDRs advertised by a router or gateway. |
| `wifi.subnets`, `usual_ssid`, `broadcast_ssids` | List of IPv4 CIDRs for attachment estimates, client's usual SSID, list of SSIDs broadcast by a router or AP. Quote numeric SSIDs. Each SSID is limited to 32 UTF-8 bytes. |
| `wifi.radios`, `reported_ap_name` | List of radio objects with a unicast `bssid` and optional numeric `band_ghz` (2.4, 5 or 6). The AP name can match a name reported by the router. |
| `wifi.access_point_unknown` | Boolean, default false. For a client known only on its router's network: no source names its access point, and the panel stops offering to place it. Placing the client under an access point clears it. |
| `home_assistant.device_id`, `area_id`, `label_ids` | Registry device ID, area ID and list of label IDs. |
| `sources.router_tracker.entity_id`, `router` | Client device tracker and key of the router reporting it. |
| `sources.ssid`, `bssid`, `network_max_age` | SSID and BSSID sensor entities, plus maximum observation age (1–604800, default 300). A router tracker older than that age no longer counts; an SSID or BSSID sensor keeps its value while its entity is available, because push integrations publish it only when it changes. |
| `sources.connectivity.entity_id`, `provider`, `max_age`, `kuma_mode` | Connectivity sensor, provider (`entity`, `ping_entity`, `uptime_kuma`, `mqtt`), age limit (1–604800, default 300) and optional Kuma scope (`reachability` or `service`). |
| `sources.services`, `power`, `power_switch`, `traffic` | List of Kuma status sensors for individual services, power sensor, power switch and measured traffic sensor on the parent link. |
| `supervision.tracking` | How the equipment is tracked: `supervise` (default, omitted), `observe` (readings kept, its absence opens no incident) or `ignore` (record kept outside the active tree). |
| `supervision.importance`, `strict`, `sleepy` | Importance (`normal` by default, `critical`), strict mode and intermittent device flag (both default false). |
| `supervision.absence_alert_minutes`, `supervision.absence_notify_target` | Delay in minutes (1–43200, zero disables the individual alert, omission inherits the applicable rule), optional `notify.*` recipient. Defaults to a persistent HA notification. |
| `supervision.absence_notify_recovery` | Boolean, default false. Also notify on confirmed recovery after an alert. |
| `supervision.expected_checkin_interval`, `checkin_tolerance`, `grace_period` | Expected check-in (1–604800), allowed lateness (0–604800) and grace period (0–86400). Omit to use the engine defaults. |

## Preview and validate

Merge matches existing nodes by identity and replaces each supplied node's complete definition. Omitted nodes stay in the tree. Review the fields marked for clearing before confirming. Omitting the observer in a merge preserves the current observer; use `observer: null` to clear it. Replace uses the whole supplied tree. If the configuration changes after preview, run the preview again.

The editor schema validates document structure. The import preview also checks references, ID conflicts, cycles and network rules. Download the current export before editing. WAN options and discovery exclusions belong to the full settings backup.

## Network inventory (.71)

[Tested YAML example](examples/tree/inventory.yaml) · [Inventory guide](network-inventory.md)

`network.mac_addresses` stores normalized lowercase interface MACs: they identify the equipment, and `network.ip` follows the address the sources report for them (a typed address is replaced as soon as a source reports one). `network.unmanaged: true` declares an equipment without an address of its own, such as an unmanaged switch: it is never reported as lacking a MAC or IP address. `home_assistant.inventory_entities` opts into `presence`, `band` and `access_point`. Exports write the tracking as `supervision.tracking`. Documents written before 2026.12.0.3 are still read: `supervision.importance: ignored` means `observe`, and `home_assistant.inventory_hidden: true` means `ignore`. `sources.inventory_tracker` identifies an external network tracker belonging to the linked Home Assistant device.
