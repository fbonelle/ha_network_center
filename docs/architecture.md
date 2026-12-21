# Architecture

See the [user guide](user-guide.md) for what the integration, the Lovelace cards and the sidebar panel do, and the [specification](../SPECIFICATION.md) for the product contract.

## Code structure

The backend separates the supervision engine from Home Assistant. `topology.py`, `health.py`, `incidents.py` and `summary.py` work on plain data and are covered by unit tests. `coordinator.py` holds one runtime per config entry: its state, the refresh, and the snapshot it publishes. Each refresh reads the configured entities, evaluates health and incidents, builds one snapshot and publishes it only when it changed. The runtime class is assembled from mixins, each in its module: the alert queue (absence timers, alert-rule scopes and durable delivery) in `alert_delivery.py`, the Wi-Fi steps of a refresh (declared radios and ports, last known access point, Journal changes) in `wifi_refresh.py`, the row published for each equipment in `node_rows.py`, maintenance, intentional power off and the state kept across restarts in `maintenance_state.py`, the announcement of what a setting would do before it is saved (the same evaluation as a refresh, on a record that is not saved) in `setting_preview.py`, what a refresh reads of each equipment (presence, placement, link) in `source_reading.py`, and how the runtime takes the options of its entry (display, supervision, thresholds, WAN sources) in `option_updates.py`; `refresh_readings.py` holds what one refresh reads and the helpers its steps share. `answer_history.py` dates, once at startup, the last answer of equipment already silent before the integration kept one. Placement and identity helpers live in `placement.py` and `inventory_insights.py`, so that the WebSocket commands only validate, call and answer. The entity platforms, the options flow and the WebSocket commands only read and update that runtime. The options flow is assembled the same way: `config_flow.py` keeps the menus and the settings steps, `equipment_form.py` the equipment form with its sections and checks, `discovery_steps.py` the ways into that form that start from what Home Assistant knows, `backup_steps.py` the exports and the restore, and `flow_base.py` the selectors and checks they share. Address following is split by what it does: `addresses.py` holds the monitor that reads, writes and publishes, `address_readings.py` the ranking of what the sources say (address, identity, host name) and `address_sweep.py` the sweep (its targets, its datagrams, its result). The commands are grouped by what they serve: `websocket_api.py` (topology, records, placement, and the registration of every command), `inventory_commands.py` (Wi-Fi and network sources, record merge, device review and identity), `transfer_commands.py` (YAML export and import, full settings backup), `settings_commands.py` (the Configuration tab), `declaration_commands.py` (radios, switch ports, address ranges), `equipment_commands.py` (ignored records, the backbone address alert, the recorded response time, the preview of a setting) and `report_commands.py` (the quality report, the Journal days and the inventory comparison, read from Recorder).

The frontend is a set of global TypeScript scripts assembled in the order of `frontend/tsconfig.json`. The element class keeps its state in `ha_network_center.ts`; each `panel-*.ts` file attaches the methods of one topic to its prototype:

| Source | Role |
| --- | --- |
| `messages-*.ts`, `localization.ts` | Locale catalogs and plural rules. |
| `diagram-layout.ts`, `network-map.ts`, `graph-gestures.ts` | Schematic and map layout, drawing and gestures. |
| `wifi-inventory.ts`, `tree-navigation.ts`, `network-explorer.ts`, `network-overview.ts`, `network-infrastructure.ts`, `placement.ts` | Wi-Fi review, tree, column explorer, overview, backbone table and client placement. |
| `topology-model.ts`, `topology-feed.ts`, `topology-styles.ts` | Snapshot types, the shared WebSocket feed and the shared stylesheet. |
| `ha_network_center.ts` | The card and sidebar element: its state, constructor and lifecycle. |
| `view-feed.ts`, `view-selection.ts`, `view-navigation.ts` | What each view holds through one object, which alone changes it: its topology subscription (the connection followed, the last revision, the epoch that tells a stale answer, the retries), its selection (the record open, a selection waiting for the first revision, whether an answer still belongs to the record) and its navigation (the view shown, the view each tab opens again, the page address and its history steps). The element reads them and reacts; their unit tests run without a browser. |
| `panel-styles.ts`, `panel-build.ts`, `panel-pages.ts` | The element's style sheet, the construction of its shadow DOM and its tab pages. |
| `panel-feed.ts`, `panel-navigation.ts`, `panel-settings.ts` | What the element forgets on a new connection and draws from a revision, the tab bar and the pages it opens, and the settings it edits. |
| `panel-render.ts`, `panel-overview.ts`, `panel-filters.ts`, `panel-tree.ts`, `panel-wifi-list.ts`, `panel-incidents.ts` | Rendering of each view from the snapshot. |
| `panel-details.ts`, `panel-inspector.ts`, `panel-record-commands.ts`, `panel-declared-blocks.ts` | Selection and inspector: the record of an equipment, its tabs and commands, and its declared blocks (radios, ports, end-to-end rate). |
| `panel-diagram.ts`, `panel-diagram-draw.ts` | The schematic and its drawing. |
| `dialog-shell.ts`, `setting-effect.ts`, `declaration-window.ts` | The shell every dialog shares, the announcement of what a setting will do before it is saved (asked from the equipment form and the tracking window, shown just above the actions), and the common base of the declaration windows (what is typed, the footer, the command and its refusal). |
| `radio-window.ts`, `port-window.ts`, `address-plan.ts` | The declaration windows (radios, switch ports, address ranges and assignment) and the address plan. |
| `admin-workshop.ts`, `admin-todo.ts`, `admin-maintenance.ts`, `admin-styles.ts` | Administration: its sections and equipment table, then To do, Maintenance and switch-offs, and its style sheet, attached to the same class. |
| `yaml-transfer.ts`, `supervision-settings.ts`, `threshold-settings.ts`, `staged-settings.ts`, `discovery-settings.ts`, `settings-layout.ts` | Sections with their own state: YAML transfer, supervision, thresholds and discovery settings, what the staged forms share (the row of a setting, the default reminder with its restore, the save bar), and the layout of the Configuration tab. |
| `panel-define.ts` | Registration of the custom elements and card entries, once every part is attached. |
| `topology-cards.ts` | The card editor and the household summary card. |

The bundle carries the English messages. Each other language is a script of its own, `custom_components/ha_network_center/frontend/catalog-<language>.js`, which the build writes from `frontend/src/messages-<language>.ts` together with the names of the native form in that language. `localization.ts` loads the script of the reader's language from the integration's own static path the first time a view needs it; a view waits for it before its first drawing, and English serves when the script cannot be loaded. A reader therefore downloads one language instead of seven.

The Quality tab's charts are a separate ES module, `frontend/charts/quality-charts.ts`. The build type-checks it and bundles it with esbuild, together with the parts of [Apache ECharts](https://echarts.apache.org/) it uses, into `custom_components/ha_network_center/frontend/quality-charts.js`. The panel imports that file from the integration's own static path the first time the Quality tab draws, so cards and other tabs never load it. If the module cannot load, the panel keeps its simple HTML and SVG drawing. ECharts and ZRender are redistributed under the Apache License 2.0 and the BSD 3-Clause License, tslib under 0BSD; the bundle starts with their notices.

The passive Wi-Fi listener in `listener/` is a separate program, not part of the integration package: a Python service shipped as its own container image, with its own tests and workflow (`listener.yml`). It speaks to Home Assistant only through MQTT discovery, following [the listener contract](listener-contract.md), which an ESPHome listener follows too. `frames.py` decodes the radiotap and 802.11 headers with the standard library, `capture.py` reads the card behind a kernel filter of the declared BSSIDs, `hopper.py` chooses the channels, `tracker.py` decides what to publish and when, `contract.py` writes the topics and payloads and `service.py` ties them to the MQTT session; the decision modules hold no clock and no connection, so their unit tests run on synthetic frames.

## Data flow

Network Center reads what Home Assistant already knows: the device and entity registries, the states of the entities chosen for each equipment, Core's DHCP discovery cache and, when available, the local ARP table. It does not configure network equipment. The only probes it starts itself are the on-demand checks described in the [user guide](user-guide.md#on-demand-diagnostics-and-assisted-identification), and only towards configured targets.

Configured entities trigger an update when Home Assistant reports a change; changes in the same event-loop turn are combined. A five-second supervision pass checks reading expiry and grace deadlines. A new snapshot revision is published only when the snapshot changes, and open cards receive the difference from the revision they hold.

Recorder keeps the state history of the integration's entities; the Journal, the quality report and equipment diagnostics read it back rather than keeping a second history.

## Third-party components

| Component | Use | Licence |
| --- | --- | --- |
| [Apache ECharts](https://echarts.apache.org/) and ZRender | Charts of the Quality tab, bundled in `quality-charts.js` | Apache License 2.0, BSD 3-Clause |
| tslib | Runtime helpers of the chart bundle | 0BSD |
| [aiooui](https://github.com/Bluetooth-Devices/aiooui) | Network interface vendor from a MAC address prefix, through Home Assistant | MIT |
| [libpcap](https://www.tcpdump.org/), [pyroute2](https://github.com/svinota/pyroute2), [aiomqtt](https://github.com/empicano/aiomqtt) and paho-mqtt | Compilation of the capture filter (loaded with ctypes), interface state and MQTT session of the Wi-Fi listener image (not the integration) | BSD 3-Clause, GPL-2.0-or-later or Apache 2.0 (used under Apache 2.0), BSD 3-Clause, EPL-2.0 or BSD 3-Clause (used under BSD 3-Clause) |
| [Scapy](https://scapy.net/) | Builds the synthetic frames of the listener's tests, in its test image only; the listener decodes frames with its own code and ships without it | GPL-2.0-only |
| [pysnmp](https://github.com/lextudio/pysnmp) and pyasn1 | The read-only GET of the SNMP identification probe, from the version Home Assistant's own SNMP integration pins and below the next major version | BSD 2-Clause |

The chart bundle starts with the notices of the components it contains.
