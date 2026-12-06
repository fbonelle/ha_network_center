# Network Center specification

This document describes the product contract for the code on this branch. Read it before changing discovery, identity, supervision, storage, the API, or the user interface. The linked field tables and schemas are part of the specification. A passing test on a development branch establishes behavior for that commit. The installed version and the published release have separate lifecycles.

## Product identity and boundaries

| Item | Contract |
| --- | --- |
| Current HA domain and component directory | `ha_network_center`, [custom_components/ha_network_center](custom_components/ha_network_center) |
| Sidebar path and Lovelace prefix | `ha_network_center` and `custom:network-center-`. The optional sidebar and independent cards share the same integration and local frontend asset. |
| Configuration scope | One local configuration entry, one declared topology, optional observer. The administrator chooses equipment, bindings, monitoring policies and placement. Home Assistant Core stays unmodified. |
| Product name | Technical identifier `ha_network_center`. English display name **Network Center**. French display name **Centre réseau**. |

The primary workflows are to find a device, decide how to track it, identify its network and attachment, assess a fault from an observer's perspective, and trace the affected branch. Router integrations own their authenticated sessions. Network Center consumes configured observations; discovering an endpoint confers no authority to configure it.

## Topology, identities and portable configuration

1. A node has a stable UUID, a portable YAML key and an editable display name. HA device IDs and entity IDs refer to external registry objects. Preserve UUIDs and keys across renames, moves and exports. Keep configured identity, observed interface identity, logical router and physical parent as separate fields.
2. Tree YAML uses `schema_version: 1`. The top-level `nodes` mapping uses keys of 1–120 lowercase ASCII letters, digits or hyphens, beginning with a letter or digit. Each entry requires a name. An observer refers to a key. Supported roles are `gateway`, `router`, `switch`, `access_point`, `server`, `device` and `observer`.
3. The **child** owns its uplink. Ethernet with an omitted speed is valid. An explicit `speed_mbps` is a positive integer of at most 10,000,000 and requires an Ethernet uplink. Do not equate this declared capacity to measured traffic. Support Wi-Fi, mesh and unknown media without inventing a speed.
4. Supported optional mappings include the HA device, area, labels, icon, family, source entities, router and radio identities. Multiple Uptime Kuma service sensors can belong to one physical device. Retain the host's reachability source separately from the service probes.
5. Import preview validates the document, UUIDs, references and cycles. A refusal returns `invalid_topology` with a stable reason (`yaml`, `too_large`, `too_many_nodes`, `duplicate`, `unknown_field`, `reference`, `cycle` or `invalid_value`), optionally followed by `:` and its location in the document; the panel explains it in the reader's language. Maximum input size is 512 KiB and maximum tree size is 1,000 nodes. The preview names each record the document adds, changes or removes (at most 200, with the fields a change touches; the counts stay complete), and the panel asks for confirmation before a replacement that removes records. Merge replaces each supplied node definition and retains omitted nodes. In a merge, an omitted observer keeps the current value; an explicit null clears it. Replace uses the whole supplied tree. Revalidate on apply when the configuration changed after preview.
6. Tree export and the full settings backup have different scopes. Use the actual backup schema for supported settings. Discovery first-sighting history is local operational state. A portable YAML example must contain synthetic identities.

**Field-level contracts:** [tree YAML, defaults, units and examples](docs/tree-yaml.md), [editor JSON Schema](docs/tree.schema.json), [import validators](custom_components/ha_network_center/transfer.py), [round-trip tests](tests/test_tree_yaml.py).

## Sources, freshness and attachment

| Evidence | Permitted interpretation | Limit |
| --- | --- | --- |
| Configured Ping or connectivity entity | Host reachability within its freshness window | A connectivity-only registry device does not qualify automatically for inventory. An administrator may bind it manually. |
| Uptime Kuma | Scope each monitor as host reachability or application service. Retain independent service results. | A failed application does not establish a host outage. |
| DHCP cache or ARP neighbour | Recent address assignment or resolved interface observed in the available network namespace | A lease, reservation or cached neighbour does not prove current presence or a physical uplink. Internal container interfaces are filtered by default. |
| Router client tracker | Client identity, network membership and available attachment or band evidence | The router which reports a client can be several switches away. Reporting the client does not make the router its immediate physical parent. A device declared on Wi-Fi that the router reports as wired is flagged for review, confirmed or not, unless it sits under an access point outside the mesh (one without a reported access point name), whose clients the router always sees as wired. |
| BSSID, SSID, radio band and subnet | A known BSSID can identify a radio. Associate configured SSIDs, subnets and tracker evidence at the confidence each supports. An SSID or BSSID read from a sensor stays valid while its entity is available, whatever its age, because push integrations publish it only on change; a router tracker keeps the reading age. The last access point observed for a client is kept for thirty days (local operational state) and published as `last_wifi_parent_id` and `last_wifi_at` while no current reading places it, unless the router places the client on another network. | A shared SSID alone identifies neither an AP nor a band. A subnet may identify the serving network while the AP is unknown. A missing BSSID alone is insufficient to establish a contradiction. |
| mDNS, SSDP, OUI | Enrich the device detail with advertised services, device types or a manufacturer hint | Scope services to the observed host. Do not create a physical device for each advertised service. Suppress OUI attribution for locally administered MACs. |
| WAN sources | Independently selected connectivity, download, upload and latency; preserve units and freshness | An unavailable performance reading does not establish loss of Internet. |
| MQTT device | An entity of the device bound as its presence: a message within the reading age is host reachability, an entity made unavailable by its last will is a current absence while Home Assistant's MQTT client is connected. After a Home Assistant start, an entity unavailable since before the start waits for its device to announce itself (`awaiting_announcement`) until the reading age has passed. An interface address the device publishes in a sensor named as a MAC address (not a bare “MAC”, which can name a Bluetooth device it reads) joins its registry addresses for inventory matching. | An old value without news says nothing; while the MQTT client is disconnected every MQTT presence reading is set aside (`broker_disconnected`), never read as devices leaving. Zigbee2MQTT devices are radio nodes behind their bridge and contribute no address. The MQTT source switch turns all of this off. |
| Host or UPS supervision (Glances, NUT) | A bound interface rate as the traffic of an equipment's link; a bound UPS output real power (W) as the power of the equipment it feeds | Processor load, disk, battery and UPS state are not network evidence; a UPS on battery is not an outage, and a load in percent is never converted to a power. |

A provider report identifies source instance, capability, scope, subject and observation time. For a complete report replace facts only within its scope. For a partial report update observed facts and let omitted facts expire. Ignore older reports, make duplicate deliveries idempotent and preserve original observation times on replay. Keep a configured parent authoritative. Use separate representations for observed attachment, estimated attachment, known router with unknown AP, and unplaced equipment. See the [provider contract](docs/network-sources.md), [native discovery paths](docs/network-discovery.md), [supported integrations by theme](README.md#supported-integrations) and [Wi-Fi regression tests](tests/test_wifi.py).

## Inventory and association decisions

The administrative inventory reconciles active topology records, eligible HA registry devices and trackers, Core's DHCP cache and the local IPv4 ARP table. Read completed unicast Ethernet mappings. The ARP reader inspects at most 4,096 input rows. The alternate view can reveal normally hidden HomeKit bridges and GPS-only trackers. Selecting that view does not enable discovery notifications for those records.

| Situation or action | Required result |
| --- | --- |
| One configured equipment owns all the reported MACs and the match is unique | Show the secondary registry report once under **Also reported by**, with its sources. Keep registry records intact. |
| Shared MAC with ambiguous owners | Show individually selectable candidates grouped by shared MAC. Preserve the ambiguity. Names and IP addresses alone never resolve it. |
| Confirm a proposed report | Store `{owner, status: confirmed}` against the report identity in the configuration entry options. Keep one equipment row; show the confirmation and the option to reject. |
| Reject a proposed or confirmed report | Store `{owner, status: rejected}`, select the separate candidate and offer a deliberate next action. Rejection alone creates zero equipment records. Clearing the rejection restores the suggested match when evidence still supports it. |
| Supervise / observe / ignore | Supervise includes the configured device in health evaluation. Observe retains readings while excluding its own absence from incident generation. Ignore retains the decision outside the active tree. Protect nodes still used as structural references. |
| Stale preview or invalid owner | Reject the write. Never silently apply a decision to a different owner. A successful report review changes inventory options without rewriting equipment identity. |
| HA rename or deletion | Follow registry renames by stable identity. Reconcile confirmed deletions and remove orphaned review references. An unavailable or disabled entity alone is insufficient to prove deletion. |

The admin WebSocket command is `ha_network_center/network_inventory`. A read may specify `include_optional`. A manual discovery sets `scan: true`. Review writes contain `decision: {key, owner, token, report_action}`, where the action is `confirm`, `reject` or `clear`. Equipment policy writes use the alternative decision schema with `key`, `token`, `policy`, `publish` and an optional `target`. See [wire validation](custom_components/ha_network_center/websocket_api.py), [inventory implementation](custom_components/ha_network_center/network_inventory.py) and [decision tests](tests/test_network_inventory.py).

## Discovery, events, notifications and supervision

All four controls are independent HA configuration switches backed by entry options. The panel exposes all four switches under Configuration → Network operation. Supervision holds thresholds and retention. Discovery and notifications holds notification recipients and the container ARP filter. Recipients are editable while notifications are disabled. The inventory shortcut opens these settings without scanning. A toggle applies immediately through the admin-only `set_network_control` command, updates one option and leaves pending numeric edits intact. Snapshots carry `network_controls` and propagate external changes even while supervision is paused. The inventory options flow edits the same settings. In automations, select the registered switch. Its unique ID is the configuration entry ID, an underscore and the option key. A user can rename the HA entity ID.

| Option key | Default | Observable behavior |
| --- | --- | --- |
| `automatic_discovery` | `false` | When enabled, run at HA startup or activation and every five minutes. Run while the panel is closed and while supervision is suspended. Disable to cancel scheduling. Manual **Run discovery** remains available. |
| `discovery_events` | `false` | Enable HA bus events for new devices and newly attached reports detected by a scan. Has no effect on existing incident events or notifications. |
| `discovery_notifications` | `false` | For each scan reporting new devices, send one notification containing the count and names. New source reports alone produce no notification. The event switch may be off. |
| `supervision_enabled` | `true` | While off, stop periodic supervision and state-change subscriptions, retain active incidents, show the pause time and keep inventory available. On resume restart the watchers and accept connectivity evidence reported after the resume boundary. External integrations continue running. |

**Discovery lifecycle.** Opening inventory reads available evidence. A manual or scheduled scan updates the first-sighting history. The first such scan seeds a silent baseline. Subsequent scans serialize updates, process configured rows first and persist seen registry identities and normalized MACs before emitting changes. A new IP or the return of a known identity generates no new-device event. A report rejected from its owner stays reviewable; rejection itself is not a discovery. Persist the ledger per config entry across restarts and remove it when removing the entry. A scan does not automatically create a topology node, tracker or sensor.

**Event payload.** `ha_network_center_device_discovered` identifies an eligible new candidate; `ha_network_center_source_discovered` identifies a previously unseen secondary report under configured equipment. Both carry `entry_id`, `key`, `name`, `sources` and `node_id`. The latter is the owning topology UUID for a secondary report and null for a new candidate. Recipients with identifiers in event payloads are local HA consumers. Do not copy these payloads to logs.

**Delivery and result.** `discovery_notify_targets` is an optional list of `notify.*` entities. With targets, use HA's `notify.send_message`; with no targets, use a persistent HA notification. A handled HA service error, or a notify call that does not answer within 10 seconds, falls back to the persistent notification; the same bound applies to absence and alert-rule notifications. Journal records and enabled outputs are checkpointed with newly seen identities before delivery. Delivery runs outside the scan lock, one record at a time, and a record leaves the store only once delivered, so a slow recipient never holds other scans, reports or an unload. Bus events carry a stable change_id for downstream deduplication if execution stops between dispatch and acknowledgment. After an uncertain external delivery, recovery posts one local notification with a stable ID. Disabled outputs are skipped at delivery. The inventory result includes `scan_status` with `last` and `next` in ISO datetime form or null, `changes` as a count and `error` as an automatic scan failure flag.

**History ownership.** HA Recorder owns state history for recorded native and integration entities, subject to the user's retention and exclusions. Existing device trackers and connectivity sensors take precedence where available. Optional inventory entities expose network presence, band and AP. A template sensor per device is unnecessary. The local seen-identity ledger prevents duplicate discovery; the incident journal restores incident identity; neither is a second Recorder. An HA bus event alone is not a device state-history entity.

Implementation and proof: [discovery lifecycle](custom_components/ha_network_center/inventory_monitor.py), [native switches](custom_components/ha_network_center/switch.py), [independence and restart tests](tests/test_inventory_monitor.py), [native HA integration test](scripts/smoke_ha.py).

## Health, incidents and maintenance

- Compute health in the backend. Coalesce source entity changes and check expiry and grace deadlines every five seconds when supervision is running. Publish a new revision only for a changed snapshot. A power reading is published again only when it moves by 1 W or 5 % of the published value, whichever is larger. Per-equipment evidence (`wifi_evidence`, `wifi_diagnostics` and `source_diagnostics`, whose reading times change on every report) stays out of the snapshot; `get_node` returns it with the record's details, and an open record reads it again when its published row changes. An observation identifies source, node, time, expiry and scope; expired or unsupported readings do not prove absence.
- At a Home Assistant start each equipment's effective-status sensor shows its last recorded status, with the attribute `pending_confirmation`, until supervision decides it or for ten minutes at most; a restored `unknown` is not kept.
- Keep own state, effective state, cause, reason and confidence distinct. Supported statuses are `online`, `offline`, `unreachable`, `powered_off`, `sleeping`, `maintenance` and `unknown`. Represent observer reachability, upstream causes, intentionally powered-off equipment, maintenance inheritance and intermittent devices explicitly.
- Global defaults are failure grace **120 s** (0–3,600), default connectivity freshness **300 s** (10–604,800), resolved incident retention **30 days** (1–365), resolved history limit **500** (50–5,000), persistent fault listed to do after **3 days** (1–30). Honor supported per-equipment overrides.
- Group affected equipment by qualified cause. Preserve incident UUID while updating impact, severity or confidence. Exclude maintained and ignored equipment from incident creation. A critical affected member makes the incident critical. Preserve active incidents across cold boot while evidence is missing: their cause reads offline until fresh evidence decides it. A failure already established stays offline through the grace of a new failure; maintenance ending restarts the grace from an unknown state.
- Emit `ha_network_center_incident_opened`, `ha_network_center_incident_updated` and `ha_network_center_incident_resolved` with `incident_id`, `cause`, `confidence`, `severity` and `resolution`. An unchanged poll must be quiet. Maintenance is an explicit node, branch or whole-network policy with optional expiry. Global suspension controls the evaluator itself.

See [health evaluator](custom_components/ha_network_center/health.py), [incident transitions](custom_components/ha_network_center/incidents.py), [engine tests](tests/test_engine.py) and [storage and startup tests](tests/test_resilience.py).

### Evidence boundaries and worked examples

| Synthetic input | Expected outcome |
| --- | --- |
| A reading was observed at time 100 and expires at 160 | Eligible at 100 and 159. At 160 it has expired. A future observation is ineligible until its observation time. |
| A single qualified negative provider first fails at time 100; grace is 120 s; the same provider keeps reporting fresh negatives | Pending before 220. With continued fresh negative evidence at 220 it can become offline. An isolated expired reading cannot carry a failure through the grace window. |
| A server answers its selected host probe but its HTTPS application monitor fails | Show the server's reachable state and the independent service failure. Retain the list of application sensors. |
| An AP has an Ethernet uplink to a switch and reports a 6 GHz wireless client | Draw a wired AP uplink and a wireless client link. The AP's upstream medium must not overwrite the client's downstream medium. |
| Two APs advertise the same SSID, only the serving network is known | Place the client within the known network while preserving uncertainty about the AP. A known fresh BSSID can refine the assignment. |
| A scan observes a known device at a different IP | Refresh available evidence. Emit zero new-device events and zero new-device notifications. |
| One new device appears in a scan with events off and notifications on | Emit zero discovery bus events. Send one notification for that scan. Repeating the scan or restarting with the same ledger produces no repeat. |
| An administrator suspends supervision and leaves automatic discovery on | The inventory still scans on schedule. Supervision watchers stop; active incidents retain their identities. Restoring supervision reattaches the watchers. |

WAN configuration keys are `wan_connectivity_entity`, `wan_download_entity`, `wan_upload_entity`, `wan_latency_entity` and optional `wan_line_entities` (up to 16). Default ages are 300 s for WAN connectivity and 7,200 s for performance readings. A latency reading above 10,000 ms is a failed measurement (`failed_measurement`): it carries no value, and the header and the Internet details say that the measurement failed. The public configuration flow accepts freshness limits from 1 to 604,800 s. See [WAN source validation and normalization](custom_components/ha_network_center/wan.py) and [boundary tests](tests/test_wan.py).

## Frontend, panel and accessibility

The public card type is the literal concatenation of `custom:network-center-`, the suffix below, and `-card`. Maintain the visual editor and tested YAML for each type. Detailed per-card options, supported combinations and defaults are in [the Lovelace contract](docs/cards.md#options-and-defaults).

| Suffix | Purpose and access |
| --- | --- |
| `overview` | Network summary and tabbed views, administrator |
| `tree` | Hierarchical equipment list and independent detail, administrator |
| `diagram` | Schematic of links, statuses and parent navigation, administrator |
| `constellation` | Network constellation with hubs, clients, parent and overflow groups, administrator |
| `explorer` | Navigate one branch and its ancestors, administrator |
| `wifi` | Wi-Fi clients, attachment evidence and bands, administrator |
| `incidents` | Active and resolved faults, severity and affected branches, administrator |
| `conflicts` | Conflicting configured and observed evidence, administrator |
| `summary` | Household LAN/WAN status from entities accessible to that account |

- Root selection is optional. Editors show names and store UUIDs. In Constellation and Explorer it is a starting point for navigation; in scoped views it filters the branch. Keep transit nodes, leaf nodes and parent direction distinguishable. Show infrastructure before clients, then use locale-aware names within groups. Put unresolved placement after known infrastructure.
- The sidebar has nine tabs in this order: Overview, Network, Wi-Fi, Quality, Incidents, Journal, Inventory, Administration, Configuration. Network switches between the List, Explorer, Schematic and Constellation views and reopens the view used last; `?view=topology`, `?view=explorer`, `?view=diagram` and `?view=network_map` open that view inside it; an address naming a view the panel does not have opens the default view and says so. Quality (`?view=quality`) holds the network quality report. Inventory (`?view=inventory`) holds the device review and the network inconsistencies, shown only once their category is chosen. Administration is the network workshop, with five sections in this order, each named with its count in a tab list: To do, Equipment, Maintenance and switch-offs, Attachments, Import and backup. To do gathers one card per finding with its action: equipment that has not answered for `stale_fault_days` days (supervision setting, 1–30, default 3) with the offer to declare it switched off on purpose, clients to place, Wi-Fi declarations the router contradicts, devices waiting in the inventory and network sources that need attention. Equipment lists every configured record from the root to the clients (parent and link, tracking, presence source, own settings, from the node field `setup`); a name opens its native editor, a selection moves the records under another parent, changes their tracking (one `update_nodes` write, refused whole as `in_use` or `invalid_topology`) or starts their maintenance, and Add offers a blank record, a Home Assistant device, a router tracker, a DHCP lease or the inventory, with the observer, removal and discovery exclusions. Maintenance and switch-offs lists what is paused with its end, Extend by one hour and End now, and the devices switched off on purpose since their declaration with the way to withdraw it; a new maintenance chooses one device (and states what it covers below it) or the whole network deliberately, a duration, and names its action with the count of devices covered. Attachments offers the clients waiting for an access point, a pasted list and the network sources notice. The clients waiting for an access point open one question per client that answers, starting from what is known (the band the router sees, the network name it reports, the radios that name sets aside, from the snapshot fields `access_point_candidates` and `access_point_excluded`): one of the router's radios that may serve it, another radio, or “I don't know, stop asking”, nothing chosen in advance, with one choice that answers every client at once when several wait; each placement is applied with a preview of its own, and the last answer sets the node field `access_point_unknown` (`update_nodes`), which leaves the client on its router's network out of the clients to place until the record asks again or a placement under an access point clears it. The pasted list stays in Attachments only. Import and backup holds the YAML import (from a file or pasted) and export, and the full settings backup, downloaded or restored through the native form. The header keeps the same content on every tab and, at phone width, shrinks to the status, one short line of counts and the Internet access; a tab bar wider than its space fades on the side where more tabs wait. The header counts online equipment out of all supervised equipment, intended states included, names the offline ones separately and counts sleeping, maintained and powered-off equipment as intended states; equipment whose state is known but offline is never counted as answering. The header names the WAN rates Traffic ↓ and Traffic ↑, the traffic at the last reading rather than the line capacity. The root equipment without a declared uplink reads as the Internet access, not as an unknown link. An incident lists its affected equipment only when they go beyond its cause. An open incident whose cause is offline reads as not answering, gives the cause's last host answer when known (node field `last_answer`, published only while the equipment does not answer and kept across restarts; for equipment already silent when the integration started keeping it, read once at startup from the Recorder history of its host reachability entity, within the Recorder retention whatever the number of restarts since, never from a service probe), names the equipment above it when that one answers, and offers to open the record; one sentence under the list tells maintenance and intentional power off apart. Incident severities read Minor and Critical; the open incidents filter carries their count, drawn like the severity chips, and an incident's maintenance action ends with an ellipsis because a choice of duration follows; the Incidents tab count is orange while all open incidents are minor and red once one is critical. Overview puts the access points under the Infrastructure block and To watch beside them, both columns filling; on a narrow screen To watch comes between them. Overview lists only equipment that does not answer under To watch and shows intended states (sleeping, maintenance, powered off) apart. Its access points start with one tile per router network whose clients have no known access point, counting the answering clients to place and the absent ones apart, offline ones apart from sleeping, maintained or switched-off ones, with an action to place the answering ones; with none to place the tile says so in words rather than showing a zero. Administration, the Wi-Fi group and the constellation banner count and offer the same clients, and Administration and the constellation say it in the same sentence: the clients to place or that none is to place, then the absent ones; the constellation offers placement only while one answers; when that router's TP-Link clients report no serving access point, the tile names the EasyMesh client collection option and opens the router integration, or, when that option is already on, says that the collection stopped and that the integration needs reloading; the snapshot field `access_point_detail_missing` lists each such router with its cause. Access points with known clients follow with their bands, a missing band reading as unknown, and access points without a known client close the block on one line. A client line that shows a state other than online gives its address's room to that state and the band. A Wi-Fi client its router places on its network without naming the access point says so in its record (Access point: not reported by the router) and offers Choose the access point, which opens the same question. An open incident offers to mark its cause as switched off on purpose: the integration then counts it as powered off until fresh host reachability observed after that decision, and the device detail can withdraw the declaration. Its Infrastructure block lists gateways, routers, switches, access points and any parent of other equipment, counts the Wi-Fi clients and wired end devices on each row (a router's Wi-Fi clients without a known access point apart), and finds end devices through its search; the panel keeps the quality report in its own tab only. A record opened from an inventory review list opens in a modal dialog (a bottom sheet at phone width) above the list, with Previous and Next buttons over the filtered list; closing it returns focus to the record's row. Every dialog shares one shell: a header with the subject, a scrolling body, results and refusals shown inside the dialog, and a footer whose primary action is last. A new device asks one question with three answers (add it, with Observe by default; associate it with a configured device; ignore it), and its decision opens the next unhandled record of the queue; a pending report asks whether it is the same device, with its evidence side by side and Undo after the answer; a configured record stages its tracking and entities until Save, and closing with unsaved changes warns once. Merging two records makes each difference an explicit choice with no default and lists what is carried over without a choice. Maintenance from an incident or a record offers its durations in a menu (15 min, 1 h, 4 h, until the next 8:00, no limit) and states how many devices below it are covered; it and intentional power off apply at once and offer Undo for ten seconds. Each Wi-Fi group has one title, the access point or the router network with its access point still to identify, followed by the origin of its attachment; an access point appears once, and when its clients are attached by different evidence the origin line names each with its count, and a group whose access point is unknown opens the same questions for its clients that answer; a client placed by its last known access point names that origin. The schematic gives the whole width to the drawing until a device is selected, while the explorer and the constellation keep the details column; the schematic fits its stage again each time it is shown; fitting matches the drawing to its width and lets it scroll down, so node names keep their natural size; only a drawing wider than its stage shrinks, down to 0.7; below 500 px the schematic reads as connected indented rows, folded or not; a left-to-right drawing taller than its stage opens, when nothing is selected, where the most devices are whole in view with the root chain still visible (centred on a tie), and never with a device cut by its top edge. Fitting the constellation never shrinks it below 0.7; a larger constellation scrolls in its stage. In the constellation no caption covers a hub or another device: with device names hidden, the devices that need attention, which keep their caption, take the lower slots of their ring, and a hub's first ring stays clear of the hub's name. On a phone the overview follows the page scroll instead of scrolling inside it. Filters are grouped by criterion, each group with its own All, and groups combine. Certain inventory matches (a shared MAC with a single possible owner) stay out of the review queue on their own line, which lists them and confirms them together after a second press; each confirmation uses the token of the previous answer and the run stops at the first refusal.
- Cards accept `tap_action` (`none`, `more-info` of the effective-status entity, or `navigate`, where a hash-only path keeps the dashboard for a pop-up engine) and `share_selection`, which carries a device selected by hand between the cards of the page that share their selection. A received selection is never broadcast again.
- In the sidebar reuse the corresponding card implementation wherever available. Keep administration, maintenance, YAML and integration configuration accessible through their dedicated sections. Turning off the sidebar must preserve cards and supervision.
- A long list scrolls independently of its header and detail. Opening and closing the last client's detail must preserve branch, expanded groups and scroll position when navigation memory is enabled. Parent navigation must allow returning to the previously viewed child. Respect HA section sizing, classic layouts and narrow desktop columns as well as mobile screens.
- At desktop width and at **360 and 390 CSS pixels**, check long translated names, the last badge, wired badges with optional speed, Wi-Fi bands, filter panels, and Constellation with an expanded `+N`. Use distinguishable wired/wireless strokes, aligned endpoints and a visible parent. Zoom around the pointer and preserve the branch. The page must remain usable with keyboard, touch and reduced motion.
- Use one type scale taken from Home Assistant (12, 14, 16 and 20 px) for the interface text; every control keeps a target of at least 24 × 24 px at phone width; drawing nodes keep the sizes their layout is computed with. Filter chips wrap rather than scroll out of sight on a phone, and no view scrolls sideways at 360 px.
- Use current HA theme colors, local assets, status text as well as color, and configurable animations. Green status indicators may pulse without simulated traffic. Measured link activity and declared speed have distinct meanings. Respect global, card-level and system motion settings. Preserve the existing visual language; the source layout and third-party components with their licences are listed in [the architecture page](docs/architecture.md).

## API, privacy, localization and operations

- Configuration entry owns runtime, registries, stores, timers and event subscriptions. Set up, unload, reload and remove these resources through HA lifecycle APIs. Surface recoverable startup failures so HA can retry. Reconcile removals by durable registry identity; protect unresolved evidence from premature cleanup.
- The admin WebSocket namespace is `ha_network_center/`. Commands cover topology reads/subscriptions, node details, incidents, candidates, replacement, YAML preview/apply/export, maintenance, intentional power off, display, supervision, placement, Wi-Fi sources, network inventory and Journal days. Use the [registered commands and voluptuous schemas](custom_components/ha_network_center/websocket_api.py) for exact arguments and authorization. Cards share a feed; apply deltas only against their base revision and recover from a mismatch using a full snapshot.
- Localize HA-native strings and frontend strings in **en, fr, es, it, de, ca and nl**. Use English fallback, locale formatting and plural handling. Maintain GitHub-readable English and French user guides, direct installation links, supported-source catalogues by theme, card YAML and synthetic screenshots.
- Use DEBUG for diagnostic decisions, INFO for applied operations, WARNING for actionable degradation and ERROR for failure. Log allowlisted counts, classifications and error types. Private identifiers, addresses, tokens, credentials, raw exceptions, router exports and production screenshots stay outside the repository and logs. See [security policy](SECURITY.md) and [contributor instructions](AGENTS.md).

## Acceptance and release evidence

| Change | Minimum reproducible evidence |
| --- | --- |
| Discovery and controls | Empty store with existing devices produces zero events/notifications. Concurrent scans of one newcomer produce one change. Restart with the saved ledger produces zero repeats. Exercise events-only and notifications-only. Exercise discovery during suspension, reload while suspended and resume. |
| Identity and topology | Test two reports for one configured equipment, ambiguous shared MAC, stale review token, reversible rejection, independent device creation, wired speed missing/present and invalid cyclic import. |
| Health and recovery | Test freshness boundaries, device versus service outage, intermittent devices, correlated upstream loss, maintenance expiry, restored incident identity and failed setup cleanup. Bound the median supervision refresh of a synthetic 300-node topology to 60 ms. |
| UI changes | Build the tracked frontend, run native locale checks, browser interactions and visual regression fixtures. Inspect intentional visual changes before changing a reference. Use synthetic data for committed screenshots. |
| Release | Match the four-part integration version across the manifest, backend and bundle; every archive entry carries a date derived from that version, later for each release, so an update never reuses a stale compiled module. The frontend bundle is minified and the package carries a gzip copy of each script, identical once decompressed, which Home Assistant serves to browsers that accept it. Each release also carries `ha_network_center.zip`, the same entries at the archive root, which `hacs.json` names (`zip_release`, `filename`) so that the Marketplace installs exactly the qualified files. The first three parts match minimum and exact tested HA Core. Start the fourth part at 0 or 1 for a new Core version; then increment within that series. Run tests and the type check on the digest-pinned exact Core, compare stable Core, test the packaged cold boot, run dependency/security/license checks, generate SBOMs and verify artifact checksums. Require at least **90% combined backend statement/branch coverage** and **65% frontend function coverage**. |

Use [the development and release procedure](docs/development.md), [CI](.github/workflows/ci.yml) and [release qualification](.github/workflows/release.yml). Track qualification, merge to main, GitHub publication and deployment separately. Production deployment and production inventory decisions are separate user actions.

## Document maintenance

When changing a contract, update its section above, the detailed field reference, English and French user guidance, and the relevant regression test in the same change. Explicitly document any discrepancy between implementation and required behavior.


## Network changes

Each configuration entry publishes one native HA event entity with unique ID
`{entry_id}_network_changes`. Recorder owns its history and retention. The integration
stores only discovery identities and the last unambiguous IP for comparison. An event
state is its timestamp. Attributes include `event_type`, `equipment_key`, the name at
observation time, source list, optional topology node and HA device IDs and optional
before/after values. Resolve links by identity even when a device is renamed. A Home
Assistant start does not restore the last change: the entity starts `unknown`, so the
Recorder keeps one copy of each change.

| Event | Trigger and evidence |
| --- | --- |
| device_discovered / source_discovered | A manual or automatic scan finds a previously unseen eligible device or secondary report after the silent initial scan. Includes inventory sources and registry providers. |
| ip_changed | Two distinct single-address DHCP/ARP observations for the same inventory key. Skip ignored, ambiguous or conflicting observations. |
| ap_changed | Consecutive readings map distinct BSSIDs to different APs on a wireless client. Record the reporting entity and the two AP names. |
| returned | Own connectivity becomes online after at least 24 continuous observed offline hours. A restart, paused supervision or unknown state interrupts the interval. |
| review_confirmed / review_rejected / review_cleared | A successful manual secondary-report decision changes the stored decision. Unchanged decisions produce no event. |
| band_changed / medium_changed / ap_named_changed | A client's band, the wired or Wi-Fi connection its router reports, or the access point its router names (when no BSSID is read) takes a new value that holds for ten minutes. The first value seen is a starting point, a missing reading says nothing, and each device tells at most twelve such changes a day. Infrastructure and paused supervision tell none. |
| equipment_added / equipment_removed / equipment_moved / tracking_changed / equipment_merged / topology_imported | An administrator adds, removes, moves or merges a record, changes its tracking (supervise, observe, ignore) or imports a YAML tree, from the panel or the native options. A move names both parents; an import names its mode and counts. |
| switched_off / switched_off_withdrawn / switched_off_ended | An administrator declares equipment switched off on purpose or withdraws the declaration, or fresh host reachability ends it. |

The dedicated Journal tab immediately follows Incidents and opens directly at `?view=journal`. It reads one calendar day in the configured Home Assistant time zone at a time through the admin-only `journal_day` command (`date` as YYYY-MM-DD; with `node_id` and no date, the last 24 hours of one equipment). The backend assembles the day from what Home Assistant already records (the incident journal, the Recorder history of the equipment status sensors, the Internet sensor, the maintenance switches and the network changes entity) into one line per fact, newest first, each with its family: Faults, Availability, Internet, Interventions, Wi-Fi and addresses, Discovery, Trends and System. `unknown` and `unavailable` are gaps, never events; Home Assistant starts become one System line per day. A fault owns the offline transition of its cause and the transitions of the equipment behind it, an absence alert becomes a note on the fault line and a return after a day offline a note on the return line; the same day's departure and return make one line with its duration. The day opens with what was already open at midnight (faults, maintenance, equipment switched off on purpose). Routine is grouped and hidden until asked: the sleeps of intermittent equipment fit on one line per device, as does equipment that changes state six times or more. Summary tiles count each family and filter the list; a search covers the shown lines, and a choice of equipment, among those the day names, keeps only their lines. A day with no fault, availability or Internet line says how many supervised devices stayed online all day and whether the Internet access stayed available. A past day is assembled once and kept (up to 40 days); a view of the present asked again within 30 s is answered from its copy; identical requests share one Recorder read. The answer says when the day starts before the Recorder retention (`partial`, `retention_start`) and counts recorded changes it could not read (`malformed`). Recurring patterns name the Internet access or the local network as their subject, show calendar dates in the reader's language and name their sources as Home Assistant names them; a new access point radio names its network and its BSSID. Day boundaries follow daylight saving transitions. Keep an explicitly selected date fixed when refreshing. Today follows midnight while visible. Keep navigation controls mounted for keyboard focus, show the day in full (without the weekday on a phone), expose a text Today button at all supported widths, readable even while disabled, and signal new observations without moving the reader. Restore the selected event when returning from its record. Distinguish an unreadable journal, an empty day and incomplete entries. Restored duplicate timestamps appear once.
Read-only equipment links open topology details or the inventory. Missing current records
retain their recorded details. Discovery notifications and optional automation events
operate independently. Historical changes before installation cannot be reconstructed.

**Panel equipment and network source settings.** Edit equipment opens the selected node by UUID. The native equipment form groups its fields in sections (identity and position open; presence, services, measurements, alerts, Wi-Fi client and Wi-Fi radios folded), and shows the radios only for access points, routers and gateways, for a new record, or when the record already sets one. The native options menu groups the equipment steps in one Equipment submenu; the panel opens these steps directly (`add_node`, `discover`, `detect_trackers`, `dhcp_preview`, `discovery_exclusions`, `restore_settings`), and a source with nothing to offer answers `settings_unavailable`. `export_topology` with `settings: true` returns the full settings backup. Network sources groups the native WAN and observer forms with Wi-Fi sources. The panel starts the existing admin-only options flow and renders its schema; validation, persistence and change-conflict handling belong to the same flow as native configuration. Closing an unfinished form cancels it.

## Inventory identity and source controls

Only an administrator can preview or confirm a configured-record merge. The surviving UUID and portable key remain stable. Preview lists conflicting scalars, service monitors, redirected connections and outgoing integration-owned entities. Applying a merge verifies the fingerprint of both records, graph, reviews, aliases, choices and outgoing registry entities. Remap observer, parent, assigned-router and tracker-router references and reject invalid graphs before persisting. Preserve external HA device records and native Recorder history. Historical inventory links can resolve former UUIDs through local aliases.

Store disabled network evidence sources per config entry. Missing options enable existing behavior. Source switches control this component’s consumers of native observations and registered integration platforms. They never disable the underlying HA config entry or edit its entities. The native options and sidebar edit the same values. Manual and periodic inventory scans share the source policy.

The duplicate review badge counts pending owner/report decisions. Shared MAC conflicts alone do not contribute. The source catalogue describes network evidence and distinguishes registry inventory contributors from merely available sources. Generic durations and power measurements qualify only through explicit bindings.

In Administration, opening a suggested match is read-only. Show the common address, reporting sources and comparison before the review actions. Returning restores the filtered inventory list and keyboard focus. Keep device management separate from identity review. Configuration lists five sections in a fixed order, each with its one-line summary, and shows one at a time with the note that it applies to every user: Operation, Supervision and alerts, Discovery, Network sources and Display; a search keeps the sections whose words match and opens the first. Operation says that its switches apply at once, one switch per line, its short name and effect on the left. Supervision and alerts takes each duration as a number and a unit, shown in its most readable unit; a value that differs from its default says so and offers to restore it; edits wait behind one bar that counts them, with Discard and Save, and are checked against their ranges before saving. The alert rules follow, then a recipient test (`test_notification`, a `notify.*` entity and a message of at most 200 characters, sent with the same 10 s bound) and the outcome of the last external send (`delivery_status`: time, flow and outcome, kept across restarts in private storage, never a recipient or a message). Display holds the colours, the integration's own (`appearance: integration`, the default) or the Home Assistant theme's primary colour (`home_assistant`), set with `set_display` and published in the snapshot `display`; a card colour wins over both, and text on the accent is dark or white, whichever contrasts more. A block states what belongs to this device alone: nothing is stored in the browser, and the device's reduced motion setting also stops the animations. A link opens the integration options. YAML import and export gives the date of the last export (snapshot field `last_export`, local operational state kept across restarts) or says that none was made. The inventory shows its categories with their counts (To review, New, Configured, Ignored and Inconsistencies, the last one opening the network inconsistencies), then the list filters and the list, each record on two lines (name and address, the address left out when the record is named by that MAC address, then proposal, manufacturer and sources; without a reported manufacturer, the vendor of a single MAC prefix, published as the row's `vendor`); a record whose MAC addresses are all locally administered says it has a private address, and new records of one name that only carry private addresses share one line that lists them, then discovery with a sentence giving the last and next scan and the change count, then the day comparison; a record dialog shows the proposals before the technical sections. Journal moments read like the panel's other dates: the day and month with the time, the year only when it is not the current one. An empty Journal day names the last earlier day with changes within a month and opens it. The Journal exposes day navigation, refresh and links to equipment. Check these flows at 360 px, 390 px and desktop width.

Equipment management separates report association from configured-record merging and entity publication. Search covers displayed provider names, addresses and report names. Empty searches and empty queues have distinct messages. All four global controls are visible independently of threshold and recipient settings. An empty recipient selection uses Home Assistant persistent notifications.


### Equipment diagnostics and recorded history

The inspector opens Diagnostics on demand. Its present facts read in three groups: State
(effective status, reason, last evidence, incidents), Path and sources (upstream path,
connectivity source, services) and Alerts. Its history is the last 24 hours of the Journal
for that equipment (`journal_day` with `node_id`): the same lines as the Journal tab, the
equipment's own lines without its name, with the network lines (Internet, network-wide
maintenance, Home Assistant starts) and what was already open 24 hours earlier.
Closing the inspector or changing the selection invalidates pending responses.
No new database, probe, equipment action or discovery decision is involved.


### Per-equipment absence alerts

Configure `supervision.absence_alert_minutes` (0 or absent disables, 1–43200 minutes)
and an optional `supervision.absence_notify_target` (`notify.*`). Evaluate elapsed
time every supervision tick, independently of incident grace, snapshot publication
and discovery notifications. A qualified negative can start the timer during grace
or while intentional intermittent connectivity is represented as sleeping. A
missed configured check-in also qualifies. Missing evidence alone cannot start
a timer. Clear an interval on recovery, loss of evidence, maintenance, suspension,
or removal. A restart saves observed elapsed time and the triggered timestamp. Resume only on fresh evidence, excluding downtime. Ignore observed-only nodes and upstream-attributed failures.
Notify once per observed interval; use the configured notification entity or a
persistent HA notification, including fallback on delivery failure.


Expose observation start, due time, waiting state and trigger time in Diagnostics.
Publish absence_alert and absence_recovered once per notified episode through the native
network changes event entity. A confirmed return dismisses the persistent absence alert.
The optional boolean supervision.absence_notify_recovery also sends a return notification
with the observed duration. It defaults to false. An unknown reading after notification
suspends the episode until fresh evidence without repeating the alert.

### Inventory identity, coverage and comparisons

An administrator can open identity evidence for a visible inventory key. Explicit
links and confirmed reports contribute identity hints. Pending matches stay available
for review. Preserve the reported manufacturer, model, declared or advertised type,
hostname, interface vendor and service descriptions with their source. A cache lookup
time is distinct from a tracker report time. A shared IP cannot select an SSDP or
mDNS identity. Keep router membership, serving AP and radio band independent.

Persist the last successful manual or automatic scan per Home Assistant calendar
day, for up to 31 days, in the entry's private discovery store. Compare the selected
days (yesterday and today by default). Return missing history explicitly. Compare
device keys, single unambiguous addresses, observed attachments, prolonged absences,
incidents and lost visibility. Cached addresses do not prove presence. Report
network scope and the last available tracker observation per source. Export the
selected inventory and differences to local UTF-8 CSV with spreadsheet formula
escaping. Display observed unknown BSSIDs on declared SSIDs, potential IP conflicts,
changed routing attachments and changed ARP MACs for configured gateway IPs.
Recognizing a finding is an independent, reversible administrator decision.

### Network quality and scoped notifications

The admin-only `network_quality` command accepts a rolling window of 1, 7 or 30 days
and an optional configured node UUID. Recorder owns the status and measurement history.
Only valid recorded intervals contribute to availability. LAN degraded time counts as
available and is also shown separately, with a note that it is counted as available; the local network carries one name in strips, totals and patterns. Unknown, maintenance and unrecorded periods
stay outside the denominator. The report lists up to ten recent outages per network,
with elapsed time. Selecting equipment correlates its own recorded status against the
Internet outages. Median latency and mean transfer rates use numeric retained samples
in normalized units; the panel names the rates Traffic ↓ and Traffic ↑, like the header, and
says they are means over the period. A report never starts a speed test. The same report asked again within five minutes is answered from the copy the backend and the panel keep; measurements are read without their attributes, in the unit their source declares now; a failed Recorder read answers `unavailable`.
Display the observed and total durations alongside availability. Each metric identifies its configured source entity and the number of valid samples across the selected period.
The report also returns `buckets`: hours over one day, local calendar days over seven and thirty days, cut to the period and following daylight saving changes. Each bucket carries the available, down, degraded and unknown seconds and the outage count per network, computed like the totals, and the median latency or mean rate with its sample count. A latency reading above 10,000 ms is a failed measurement: it is left out of medians, buckets and recurring patterns and counted as `discarded` in the totals and in its bucket; a bucket whose only readings were discarded reports a null value. A period reads as degraded once its degraded time reaches five minutes; less is drawn as available, its seconds still counted. The panel draws one strip per network and a line per measurement on a shared time axis with Apache ECharts, bundled locally as a separate module loaded only by the Quality tab, with a tooltip per period and zoom over seven and thirty days; it names a bucket's figures as a short list under its date when it is selected, says that time without a measurement comes from Home Assistant being stopped or restarting or from an incomplete Recorder record, and shades that period once on each chart. Period buttons remain available to the keyboard and screen readers, and the panel keeps a simple drawing when the module cannot load.

Configuration stores one alert rule per stable device, label, area or router identifier.
The admin-only `alert_rules` command lists the stored rules in the order they apply, each with its current scope name; a scope missing from Home Assistant keeps its rule and is reported as unknown. Configuration lists them; each opens the native rule form with its scope already chosen, and adding a rule starts the same form. Discovery recipients appear as removable chips beside a list of the other `notify.*` entities, and the section states that absence alerts use their rule's recipient.
Scope precedence is device, label (stable ID order), area, then network. An explicitly
configured individual absence delay, including zero, takes precedence over inherited
absence delivery. Leaving the individual delay unset allows inheritance. Group rules
can notify on observed reconnection, set a notification entity and a local quiet interval,
and summarize recorded transitions at the next supervised local date. Empty days generate
no summary. First observations, unavailable readings and suspended supervision do not
establish a connection transition. The equipment inspector opens native source entities
and offers an update for polling entities.

### On-demand checks and assisted identification

Only an administrator can start a diagnostic for a configured UUID. Run once from HA Core,
independently of periodic supervision. Probe the configured IPv4 equipment and routed
gateway once with ICMP when Ping is enabled. Resolve www.home-assistant.io and verify a TLS
connection on port 443. Show the target, observer, time, duration and outcome per check.
Missing targets and disabled probes are unavailable. Do not write incidents or history.
Serialize runs per entry. Never accept arbitrary network targets from the client.
The DNS and TLS checks are the integration's only contact outside the local network;
document them as such and send nothing about the network to that endpoint.

Inventory identification groups direct type, manufacturer and model claims by value and source.
Show alternatives. An administrator may save or clear a descriptive override per inventory key.
Reject concurrent stale edits. Identification never approves a secondary report or merges devices.

### Recurring degradation and infrastructure changes

Assess rolling periods of 7 or 30 days in local four-hour bins. Require at least three
distinct local dates. For latency require three valid readings inside and outside the
bin on each affected date and a median both twice the other hours and 30 ms higher.
Count separately LAN down, LAN degraded and WAN outages of at least one minute whose
onset is known inside an observed Recorder run. At 08:05 local time, when supervision
and Recorder are active, report newly recurring seven-day patterns through the native
Journal. Persist the date, active pattern keys and pending Journal entries together, acknowledge each entry after Recorder commits it, and replay unfinished entries on startup; remove this store on uninstall.

Read NetworkManager's active IPv4 gateway and DHCP option 54 on request and during
inventory scans. A missing bus, route or lease is an absence of evidence. A scan
checkpoints positive values and observed radios per configured SSID. Only subsequent
changes create events with source and old/new values. New radio observations require
fresh SSID and BSSID from configured client evidence. Suppress duplicate reports across
clients and restarts, and respect disabled sources. Viewing today's comparison is read-only.

## Delivery and recovery

Journal changes carry a unique change ID. Readers retain legacy events by timestamp, subject, kind and evidence. Replaying a durable change reuses its identity. Discovery commits its pending journal records alongside the inventory baseline. Absence notifications persist the delivery intent with the episode. Alert-rule notifications (reconnections and daily summaries) join the same durable queue, with the same local recovery after an interrupted send. After an interrupted external send, recovery uses a local notification with a stable ID. A first inventory baseline remains silent.

A merge previews both equipment and network alert scopes, transfers the secondary scope to the survivor and requires a decision for differing rules. Changes to the rules invalidate the confirmation. The daily Recorder assessment catches up after 08:05 local time and retries transient failures at 15-minute intervals up to three times. Concurrent identical panel reads share the same Recorder job.

Release qualification includes the applicable marketplace validations on the candidate commit. The HACS public repository check applies to public GitHub repositories only.

Merge previews ship localized field names and selector choices in the card bundle for all seven supported languages. Both individual and scoped absence delays display the unit in minutes. The preview also works before the native options form has been opened.
