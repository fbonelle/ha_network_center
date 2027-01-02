# Dashboard cards

Cards use `custom:network-center-…-card`. The hierarchical list, explorer, constellation and map use the suffixes `tree`, `explorer`, `constellation` and `map`.

**English** · [Français](fr/cartes.md)

The eleven network cards require administrator access. With its default settings, Household summary reads the LAN and WAN sensors available to the signed-in account. Selecting a branch with `root` requires access to the administrator feed of the network.

**[Copy YAML for any of the twelve cards](#card-yaml)** · [Option reference](#options-and-defaults)

The card picker offers two overviews: **Overview** (`custom:network-center-overview-card`), with the views in tabs, and **Overview without tabs** (`custom:network-center-home-card`), the summary alone, which the sidebar also uses.

Under **Edit dashboard → Add card**, search for Network Center. Each card comes with a one-line description, a live preview and a link to this guide. Pick a card, adjust its settings and select **Save**. The editor keeps scope and display in view and folds the header, animation and interaction settings into sections; each setting carries a help line. A setting of the wrong type, a choice outside its values (a `status`, `severity` or `labels` the cards do not know) or a navigation without a path, or to a page outside Home Assistant, shows Home Assistant's own configuration error card, on Household summary as on the other cards. A setting a card does not use is left aside, never refused for that, so a configuration copied from another card stays valid; keys the cards do not know, such as `card_mod` or `grid_options`, are kept as they are.

Each Wi-Fi client shows its reported radio band in a small badge on the schematic, in the device list and on Wi-Fi tiles. The badge updates when the source reports a band change. A Wi-Fi client without a measured band reads **Unknown band**. The status dot shows device health independently.

<a id="overview"></a>

## Overview

[Français](fr/cartes.md#vue-densemble)

Switch between six views in one card: **Overview**, **Infrastructure**, **List**, **Schematic**, **Wi-Fi** and **Incidents**. The card opens on **Overview**: first, when something does, what needs attention, in four groups: the equipment that does not answer, the most serious first; the equipment without news, each line saying what is missing; what is to do on an equipment (an address it lacks, a name it could take); then the intended states (asleep, in maintenance, switched off on purpose), which do not bring this block by themselves. A filter keeps one group, and every line gives the IP address of the equipment, or its MAC address when no IP is known. Below stand the Wi-Fi access points in one frame per router, each with its clients by band. Selecting a device shows its record on the right, in the card as in the sidebar panel: the view does not change. In a narrow card the record opens as a sheet. The backbone has its own view, [Infrastructure](#infrastructure).

The Overview card carries the full header: **Network**, the network health with how many supervised devices respond, then the Internet state and access type and, when configured, the download, upload and latency measurements. `show_network_status: false` hides this information; `compact` keeps only the Internet state. The other cards open with their title alone, so a dashboard does not repeat the same status on every card: `show_network_status: true` brings the status back and `illustration: true` the tinted, illustrated header. Every card follows the border and shadow your theme gives its cards.

| Card | Visual editor |
| --- | --- |
| ![Overview](screenshots/card-en.jpg) | ![Overview · editor](screenshots/editor-overview-en.jpg) |

<a id="infrastructure"></a>

## Infrastructure

[Français](fr/cartes.md#infrastructure)

The backbone of the network as one table: gateways, routers, switches, access points and any equipment others hang from, indented under their parent. Each row gives the **MAC address**, the **IP address**, the uplink (parent, medium and declared speed) and what the equipment carries. The search finds any equipment, end devices included, by name, MAC or IP address. An equipment that answers without a known address says so in orange, and a filter keeps those rows; an unmanaged switch reads **no address**. Selecting a row shows its record beside the table, starting with the MAC address, then the IP address and its source. In a narrow card the addresses fold under the name and the record opens as a sheet.

![Infrastructure](screenshots/panel-infrastructure-en.png)

<a id="list"></a>

## Device list

[Français](fr/cartes.md#list)

In the tree, a client with an identified router and an unknown Wi-Fi access point appears under that router in a labelled group. Its details show the router separately from the physical parent. Select a row to bring its details into view. Closing the details returns to that row.

Find equipment in its physical branch.

| Card | Visual editor |
| --- | --- |
| ![Device list](screenshots/list-en.jpg) | ![Device list · editor](screenshots/editor-list-en.jpg) |

The list keeps the current path visible while scrolling. Select an ancestor to return to its row without collapsing its children.

<a id="network-explorer"></a>

## Network explorer

Follow a branch from upstream to downstream in side-by-side columns. Each column lists the devices attached to one piece of equipment; its header shows that equipment, its uplink and how many devices it serves directly and in total. Selecting a row opens its details: a branch also opens its column, a client stays highlighted in its own. The name at the top of a column selects that equipment. Up to three levels stay open as columns; the levels above fold into narrow rails showing the equipment’s icon and name, and selecting a rail reopens its level. The path above the columns selects any ancestor and the columns move back to it. Narrow cards show one column and one rail. Each row has one information line with the link medium and declared speed; a state other than online is written on the right. Navigation follows the card’s animation setting and the system’s reduced-motion preference. Clients with an identified router but no identified access point are grouped under **No identified access point**. A status dot on each icon gives the device state; the status label appears only for abnormal states unless `status_labels` is set to `all_devices`. Closing details returns to the same row and scroll position. Branches come first, with natural alphabetical sorting within each group. Each row starts with the IP address of its equipment, or its MAC address when no IP is known.

![Network explorer](screenshots/explorer-en.png)

<a id="network-map"></a>

## Network constellation

See the whole network at a glance. Each piece of equipment with attached devices is a hub; its devices surround it, wired ones on the inner ring and Wi-Fi ones on the dashed outer ring. The main line of your network runs straight from left to right, or from top to bottom on narrow cards; the other hubs stand on both sides of it, and the wires between them carry the declared Ethernet speed. Measured traffic runs along a wire, faster as the rate rises. Each icon carries a status dot: responding, being checked during the grace period, absent, unreachable because of an upstream failure (hollow ring), allowed sleep, maintenance, powered off or unknown (hollow grey). Device names appear on hover, focus or selection, and by themselves for a device that needs attention: absent, unreachable, without news or being checked. That name stands on a free side of the device, or outside its ring at the end of a thin line, so a failure moves nothing on the drawing; when a whole hub is in trouble, the names without room wait for you to point at the device. A device that sleeps, is away or off, or is under maintenance keeps its name for hover. Set `show_leaf_names` to show them all. Other devices beyond a ring's capacity fold into a **+N** bubble; select it to unfold the ring. Devices that need attention never fold. Wi-Fi clients seen only on a router's network surround a dashed **Access point to confirm** hub. The **Internet** hub sits above the gateway and opens the Internet details; it appears under the same rule as in the schematic (see `wan_gateway`). Select a device to read its details, including its last sign of life; the constellation brings it into view and the path above it lists its ancestors. A card limited to a branch with `root` shows the equipment upstream as a bubble: selecting it, or an ancestor in the path, selects that device and widens the constellation to include it. When the bubble leaves the viewport, its name docks at the edge. **−**, **Fit** and **+** stand above the drawing, on the line of the path; **Fit** is highlighted while the whole constellation is shown; a zoomed or narrow constellation scrolls, up to its edges. When the drawing goes beyond its frame, because **Fit** cannot show everything on a phone or because you zoomed in, a line above it says **Partial view** and the edges of the frame fade, with an arrow, where the drawing goes on; drag to see the rest. Each device answers a touch slightly around its dot, and the names of the hubs and of the device you select stay readable whatever the zoom. The legend lists the link types and the states currently shown. Links with an unknown medium use a dotted ring. Client captions include the Wi-Fi band or declared Ethernet speed according to the badge settings.

In Constellation and Schematic, hold **Ctrl** (or **⌘** on Mac) and turn the mouse wheel to zoom around the pointer. Drag the background with the left mouse button, or use the middle button to pan an enlarged graph. The ordinary wheel moves the graph. These graphs have no scrollbar: where one goes on beyond its frame, the edge fades with an arrow. On a touch screen, spread or bring together two fingers to zoom, and move the drawing with one finger. Turn the phone round and the drawing follows.

Set `editable: true` in the card editor to enable **Edit layout** in the constellation, then drag a device onto its destination hub or select it by touch or keyboard. The placement window opens on that device with the hub proposed: check where the device stands today and the answer, then save. [Placement and client lists](user-guide.md#client-placement)

Two groups stand too close? Hold a hub (an access point, a switch, a router) with your finger, then slide: it moves with its whole ring, and its links follow. With the mouse, drag the hub; from the keyboard, use **Shift** and the arrows. Only the drawing changes, never an attachment. **Automatic layout**, which appears beside the path once something has moved, puts everything back.

![Network constellation](screenshots/network-map-en.png)

<a id="network-graph"></a>

## Network map

Move freely over the whole network, as on Home Assistant's own maps. Every device is a dot around what carries it, laid out by itself so that the drawing fills the screen, upright or lying down; the network equipment, the servers and the Internet access have their icon. A solid line is a cable, in a stronger colour and thicker for a faster link when its speed is declared, a dashed one is Wi-Fi, a dotted one an attachment that is estimated or unknown. The colour tells the kind of device while it is there, red one that does not answer, grey one that is away, asleep or switched off, a hollow dot one without news.

- **With the fingers:** spread or bring together two fingers to zoom, slide one to move the map, slide a device to place it where you want; it stays there and the others make room. Two quick taps beside the devices zoom in.
- **With the mouse:** drag the map or a device. The wheel zooms in the sidebar and on the whole screen; on a dashboard, hold **Ctrl** (or **⌘** on Mac).
- **From the keyboard:** the arrows go from one device to the nearest one that way, **+** and **−** zoom, **0** shows everything.
- **Touch a device** to open its record.

From afar the map names what carries other devices and what does not answer; the other names appear when you come closer, with the room, as long as they cover nothing. The buttons turn the automatic layout off or on again (which also releases the devices you placed), zoom, fit the network and give the whole screen. The legend counts each group: select one to hide it, again to show it; it also names the speeds of your cables. With the animations on, a light runs along the cables that answer and the Wi-Fi links drift. The search lights the devices it finds and leaves the others in place. What you move is kept while the page is open and changes nothing else.

![Network map](screenshots/network-graph-en.png)

<a id="diagram"></a>

## Network schematic

[Français](fr/cartes.md#diagram)

Trace a link or an outage.

Devices that respond carry only their status dot; other states are written under the name, or every state with `status_labels: all_devices`. Wires show the medium (solid for Ethernet, dashed for Wi-Fi), so the link badge appears only when `show_link_speed` adds the declared speed. **−**, **Fit** and **+** stay above the drawing at the top right; the schematic opens fitted to the view and the legend under the drawing lists the links and states shown. When the integration reads an Internet connection and the network has a single top-level gateway, **Internet** appears above it even without `wan_gateway`.

Switches have a fold button beside their icon. The number on a folded switch counts all hidden descendants. Searching temporarily reveals the matching path. Wi-Fi clients without a declared access point are grouped by family below the schematic. Assign their physical parent to see them on the schematic.


| Card | Visual editor |
| --- | --- |
| ![Schematic](screenshots/diagram-card-en.jpg) | ![Schematic · editor](screenshots/editor-en.jpg) |

| Compact schematic | Mobile in dark theme |
| --- | --- |
| ![Compact](screenshots/compact-en.jpg) | <img src="screenshots/card-en-dark.jpg" alt="Mobile" width="240"> |

<a id="wifi"></a>

## Wi-Fi

Access point headings stay visible while scrolling their clients, and name the newest Wi-Fi standard and the bands of the access point once [its radios are declared](user-guide.md#radios-and-wi-fi-networks-of-an-access-point). Router-only evidence is marked as an unknown access point. A client placed from the network name it reports says so in the origin of its group.

[Français](fr/cartes.md#wi-fi)

Find clients by access point.

| Card | Visual editor |
| --- | --- |
| ![Wi-Fi](screenshots/wifi-en.jpg) | ![Wi-Fi · editor](screenshots/editor-wifi-en.jpg) |

<a id="incidents"></a>

## Incidents

[Français](fr/cartes.md#incidents)

Read the cause, severity and impact.

| Card | Visual editor |
| --- | --- |
| ![Incidents](screenshots/incidents-en.jpg) | ![Incidents · editor](screenshots/editor-incidents-en.jpg) |

<a id="summary"></a>

## Household summary

[Français](fr/cartes.md#synthèse-du-foyer)

Check LAN and Internet with a household account. A tap on a row opens the Home Assistant details of its entity. Two native **Tile** cards on the same sensors give the same reading with Home Assistant's own actions; keep this card when you want to follow one branch of the network.

| Card | Visual editor |
| --- | --- |
| ![Household summary](screenshots/summary-en.jpg) | ![Household summary · editor](screenshots/editor-summary-en.jpg) |

## Options and defaults

[Français](fr/cartes.md#options-et-valeurs-par-défaut)

The editor shows device names and stores the UUIDs of the equipment. Status and severity set the initial filters. Leave the starting node empty to use the full network. In the editor of a drawing card, the areas, labels and devices left out fold under **Advanced filters**, whose title counts those in use; a setting that depends on another (the network status and the illustration on the header, the link animations on the animations) is greyed out with the reason while the other is off. If the form cannot load, the editor says so in its place, with **Try again** and a link to this guide.

| Option | Cards | Default | Values and behavior |
| --- | --- | --- | --- |
| `type` | All twelve | Required | Exact Lovelace identifier shown in each example below. |
| `show_header` | All eleven network cards | `true` | Show the entire card header. When hidden, its network status strip is hidden too. |
| `root` | Overview, Infrastructure, Device list, Network schematic, Network map, Wi-Fi, Conflicts, Incidents | — | Display this branch. Incidents include causes or affected devices within it; the counts of the card are theirs. |
| `root` | Network explorer, Network constellation | — | Start at this device. The explorer opens its column with the path to its ancestors; the constellation shows its branch with its upstream device as a bubble that widens the view. |
| `root` | Household summary | — | Show the selected branch status (or device status for a leaf) alongside household Internet status. When that status cannot be read, the row says why under the name: **This account may not read the network**, **Network Center does not answer; trying again**, or **Equipment not found in the network**. |
| `show_wifi_band` | Network explorer | `true` | Display the observed Wi-Fi band. |
| `show_link_speed` | Network explorer | `true` | Display the declared Ethernet speed. |
| `family` | Overview, Device list, Network schematic, Network constellation, Network map, Wi-Fi | `—` | Exact family name. Ancestors remain visible in Device list and Network schematic. |
| `status` | Overview, Device list, Network schematic, Network constellation, Network map, Wi-Fi | `—` | online, offline, unreachable, powered_off, sleeping, maintenance, away, unknown |
| `severity` | Overview, Incidents | `—` | normal, critical |
| `labels` | Overview, Network schematic | `name` | name, ip, hidden |
| `wan_gateway` | Overview, Network schematic, Constellation, Network map | `—` | Root gateway UUID for the Internet node. Without it, the only top-level gateway is used when an Internet connection is configured in the integration. |
| `show_network_status` | All eleven network cards | `true` on Overview, `false` elsewhere | Show LAN and Internet status at the top right of the header, with available download, upload and latency readings below. Narrow cards wrap the block under the title when needed. Requires a visible header. Compact mode shows Internet status only. Disable when stacking cards below a summary. |
| `compact` | Overview, Network schematic | `false` | Hide schematic controls and healthy state labels. |
| `animations` | All eleven network cards | `true` | Animate health and measured traffic; honors reduced motion. |
| `illustration` | All eleven network cards | `true` on Overview, `false` elsewhere | Illustrated, tinted header; false selects the classic header without illustration. |
| `accent_color` | All eleven network cards | Theme `network-center-accent`, else teal | Home Assistant colour name (for example `indigo`) or CSS colour for the header band, selected tab and buttons. |
| `status_labels` | All network cards except Incidents and Conflicts | `attention_only` | `attention_only` shows a status word only when a device needs attention; `all_devices` shows it for every device. |
| `lan_entity` | Household summary | `sensor.ha_network_center` | LAN status sensor. |
| `wan_entity` | Household summary | `sensor.ha_network_center_wan` | Internet availability sensor. |

### Network constellation, Network map, Network explorer and Schematic settings

On Constellation and Schematic, open **View settings and filters** to find search, filters and schematic controls. Each option below is available in the visual editor and in YAML. The starting node is optional. When you navigate up, the named parent takes the focus. Placement follows the available card width, including when the dashboard puts a card in a narrow desktop column.

| Option | Default | Behavior |
| --- | --- | --- |
| `title`, `density` | Name of the view, `auto` | Override the title or use `compact` spacing. A single-view card is named after its view (**Network schematic**, **Wi-Fi**…); the Overview card after the network. |
| `areas`, `ha_labels` | All | Lists of Home Assistant area or label names. Matches require one choice from each configured list. |
| `include_nodes`, `exclude_nodes` | All, none | Lists of equipment UUIDs. Ancestors provide context. Explicit exclusions take precedence. |
| `sort_by` | `name` | Choose `status` to show offline clients first within their equipment group. On the Wi-Fi card, `signal` opens each access point on its weakest signals; its editor offers **Name** and **Weakest signal** under **Sort within groups**. |
| `max_neighbors` | Ring capacity for Constellation, all for Explorer | 1–100. In the constellation, the most devices a ring shows before healthy ones fold into **+N**. In the explorer, the children shown per column before **Show all**. |
| `show_legend`, `show_leaf_names` | `true`, `false` | Show the legend of links and states (Constellation, and Map, where it also hides and shows each group). Show every device name instead of only hubs and devices that need attention (Constellation only: the map shows the names that have room). |
| `orientation` | `auto` | Schematic only. Choose `vertical` or `horizontal` to override adaptive placement. |
| `fullscreen`, `remember_navigation` | `false`, `true` | Offer the whole screen. Over a drawing it is an icon beside the zoom. On an iPhone, which gives fullscreen to videos only, the card covers the page instead; leave it with the same button. Keep the branch and position when returning from details. |
| `tap_action` | unset | What a tap on a device does: unset, `details` or `none` opens the card's own details; `more-info` opens the Home Assistant dialog of the device's effective-status entity; `navigate` with `navigation_path` follows that path (`navigation_replace: true` replaces the page in the history), and a path made of a hash only (`"#network"`) keeps the dashboard so a pop-up engine such as Bubble Card opens its pop-up. `nothing` does nothing: the tap opens neither the card's details nor a more-info nor a page, and the card takes no selection, while `share_selection` still tells the other cards of the page. A `navigation_path` stays inside Home Assistant: a dashboard path (`/lovelace/0`, with a query if you need one) or a hash; another site (`https://…`, `//host`) or another scheme is refused, with `navigation_path` named in the error. The editor offers four choices: **Open its details in the card**, **Open Home Assistant's more-info**, **Go to a page**, with the page and the history, and **Do nothing**; a page outside Home Assistant typed there is not saved, and a notice under the form says why. A `none` written by an earlier editor still opens the details, as dashboards made with it expect: write `nothing` to switch the tap off. Not offered on the incidents card. |
| `share_selection` | `false` | Shares the device selected by hand with the other Network Center cards of the page that also share their selection. A card placed in a pop-up then shows the device chosen elsewhere. |
| `show_badges`, `show_wifi_band`, `show_link_speed` | Badges and band on. Speed on everywhere except the Schematic | Show connectivity badges, observed Wi-Fi band and configured Ethernet speed. |
| `editable` | `false` | Constellation only. Offer attachment changes to an authorized administrator. Moving a hub on the drawing needs no option. |
| `animations`, `animate_navigation`, `animate_status`, `animate_traffic` | `true` | Master switch and individual controls for branch transitions, the status pulses and measured traffic. Each status pulses at its own rhythm, and in the Schematic, the Constellation and the Map a living wired link carries a glow that runs faster on a faster link; **Configuration → Display** in the sidebar turns status animations off everywhere. Reduced motion stops all three. An idle link stays still. |

### Colours and theme

Cards and the sidebar panel follow the active Home Assistant theme. They use a single accent colour, teal by default, for the header band, the selected tab and the action buttons. Green, amber and red remain reserved for status. To choose another accent, set `network-center-accent` in your theme, for example `network-center-accent: "#3f51b5"`, or choose **Home Assistant theme** under **Configuration → Display → Colours** to use the theme's primary colour; a card's `accent_color` wins over both, and the text on the accent turns dark or white, whichever reads better. A device shows a status word only when it needs attention: offline, unreachable, asleep, powered off or under maintenance.

Each card draws itself in a native Home Assistant card (`ha-card`). A theme that restyles cards, a translucent or glass theme for example, therefore applies to these cards as to the others, and so do Material You Utilities and the card rules a theme sets through [card-mod](https://github.com/thomasloven/lovelace-card-mod). The blocks inside a card take the radius of the card, and its scrollbars leave their track transparent, so a translucent card stays translucent. To style one card yourself, add `card_mod` to its YAML:

```yaml
type: custom:network-center-diagram-card
card_mod:
  style: |
    ha-card {
      --ha-card-border-radius: 24px;
    }
```

The sidebar panel is a page, not a card: it follows the theme's colours and keeps its own layout.

<a id="yaml-examples"></a>
<a id="card-yaml"></a>

## YAML for each card

[Français](fr/cartes.md#card-yaml)

In **Edit dashboard → Add card → Manual**, paste one block and save. To try the defaults, copy just the first line of any block. The remaining lines illustrate optional settings. Card YAML belongs in the dashboard editor. Configure equipment, physical links and monitoring sources in the integration.

<a id="yaml-overview"></a>

### Overview · YAML

Keep the classic header and show IP addresses when switching to the schematic.

```yaml
type: custom:network-center-overview-card
illustration: false
labels: ip
```

<a id="yaml-home"></a>

### Overview without tabs · YAML

The network summary alone, what to watch when something asks for it, then the access points, on a dashboard of its own; its header names the network status.

```yaml
type: custom:network-center-home-card
show_network_status: true
```

<a id="yaml-infrastructure"></a>

### Infrastructure · YAML

Show the backbone of one branch, with its record beside the table.

```yaml
type: custom:network-center-infrastructure-card
root: 00000000-0000-4000-8000-000000000001
```

<a id="yaml-network-explorer"></a>

### Network explorer · YAML

Choose a starting device in the visual editor to open a particular branch. The optional `root` is its equipment UUID. Its ancestors remain reachable. Without this field the card opens the single root or offers a choice of roots. Both display switches default to true. Ethernet speeds come from the declared link and Wi-Fi bands from radio observations.

```yaml
type: custom:network-center-explorer-card
density: compact
max_neighbors: 8
show_link_speed: true
show_wifi_band: true
```

<a id="yaml-network-map"></a>

### Network constellation · YAML

In a **Sections** view, open **Layout** to change the width and height. Device list, Network schematic, Network constellation, Network map and Wi-Fi start at 12 columns × 8 rows; the Overview cards start at 12 columns and ask for no rows. Incidents and Conflicts start at 6 × 5, and Household summary at 6 × 3. The minimum width is three columns. Masonry uses a height estimate. Stacks, grid cards and Panel views use the width supplied by their container.

An Overview card without a set number of rows grows with its content and scrolls with the page, in a Sections view too. Lists keep their own scrolling and drawings are dragged, under a fixed header: in a Sections view the card fills the height of its rows, whether you typed them or kept the starting ones, and `rows: auto` lets it grow with its content instead. A Network constellation card whose height is fixed that way gives the drawing the height left under its header, fits it there and, when limited to one device, opens centred on that device with its ring of clients; a card too short for a drawing scrolls as a whole.

```yaml
type: custom:network-center-constellation-card
show_legend: true
show_leaf_names: false
animate_traffic: true
editable: false
grid_options:
  columns: 12
  rows: 8
```

<a id="yaml-network-graph"></a>

### Network map · YAML

The map limits itself to a branch with `root`, and to some rooms, labels or devices with the same filters as the other drawings. Its rings, badges and density options do not exist: it lays itself out.

```yaml
type: custom:network-center-map-card
fullscreen: true
show_legend: true
grid_options:
  columns: 12
  rows: 8
```

<a id="yaml-list"></a>

### Device list · YAML

Select a branch in the visual editor to obtain its equipment UUID. Replace the example below. The initial filter shows offline equipment.

```yaml
type: custom:network-center-tree-card
root: "00000000-0000-0000-0000-000000000001"
status: offline
```

<a id="yaml-diagram"></a>

### Network schematic · YAML

Use a compact schematic with names. To add an Internet marker, select an unparented gateway in the editor under WAN gateway.

Below 500 px of schematic width, the initial view shows network infrastructure and connecting branches. At default zoom, the folded schematic fits the card width, including its badges. The tree reads as indented rows, folded or not, with the device name and connection badge side by side; it fits the card width and scrolls down rather than shrinking. Select **+N** on a branch to show its attached devices and **−** to fold them again. At default zoom, names are at least 14 px and badges are at least 12 px. Each branch keeps its state during live updates. Search and filters reveal matching devices inside folded branches.

On narrow cards, the schematic keeps a top-to-bottom layout when it fits. For a broad tree, it places siblings on separate rows when this reduces horizontal scrolling. Zoom and scrolling remain available.

On a wide card, a left-to-right schematic taller than the card folds the end devices of each parent into groups that name their count and the devices that do not answer; a group unfolds its devices beside it, and **Expand all** unfolds every group.

```yaml
type: custom:network-center-diagram-card
orientation: auto
fullscreen: true
compact: true
labels: name
```

<a id="yaml-wifi"></a>

### Wi-Fi · YAML

Show one device family. Replace Cameras with the exact family name used in your network, or omit the line to include every family.

```yaml
type: custom:network-center-wifi-card
family: Cameras
```

A client whose signal Home Assistant holds shows its level and its figure in dBm on its tile, and the card then offers to sort each access point by the weakest signal and to keep the clients with a weak signal: see [Link quality](user-guide.md#link-quality). A signal that was not measured again for 15 minutes is marked as old on its tile, and the levels follow the [thresholds](user-guide.md#thresholds) of Configuration. Add `sort_by: signal` (**Sort within groups → Weakest signal** in the visual editor) to open the card in that order:

```yaml
type: custom:network-center-wifi-card
sort_by: signal
```

<a id="yaml-incidents"></a>

### Incidents · YAML

Open with critical severity selected. Hide the network status strip when the card sits below a household summary.

```yaml
type: custom:network-center-incidents-card
severity: critical
show_network_status: false
```

<a id="yaml-conflicts"></a>

### Network inconsistencies · YAML

Review discrepancies under a native dashboard heading. Selecting a row opens the evidence.

```yaml
type: custom:network-center-conflicts-card
show_header: false
```

<a id="yaml-summary"></a>

### Household summary · YAML

Choose the two sensors accessible to the dashboard account. Replace these defaults if Home Assistant assigned different entity IDs.

```yaml
type: custom:network-center-summary-card
lan_entity: sensor.ha_network_center
wan_entity: sensor.ha_network_center_wan
```

### Compose a dashboard with Home Assistant sections

Add three independent **Tile** cards to a section. Select the LAN status, Internet status and active incident count sensors. Each tile has Home Assistant's native editor, actions and visibility settings. You can also use an individual device or branch status sensor.

In a second section, add a native heading and a Schematic card. Enable **Compact schematic** and disable **Show card header** to use a single heading. Place the Incidents card below the count tile and set its visibility to an active incident count above zero. The sidebar remains a separate workspace for network exploration and administration.

[Complete dashboard YAML example](examples/network-sections.yaml). On an existing dashboard, add only the cards you want. Adjust entity IDs if renamed. Tiles use the signed-in account's sensor access. The schematic and detailed incidents require an administrator account.

![Device inspector on desktop](screenshots/tree-detail-en.jpg)

## Follow an incident

[Français](fr/cartes.md#suivre-un-incident)

Select the NAS to see its physical path and details. Open Incidents to inspect the cause and affected device count. In both cards and the sidebar, the inventory, Wi-Fi clients and incidents scroll independently of their header and filters. Details open on the right in a wide workspace or in a dialog in a narrow card. The schematic keeps its own pan and zoom controls.



## Network inconsistencies and Wi-Fi sources

[Français](fr/cartes.md#incohérences-et-sources-wi-fi)

The `custom:network-center-conflicts-card` lists discrepancies for review. Open a row to inspect its current and usual SSID, BSSID, configured link and physical parent. When a [Wi-Fi listener](user-guide.md#wi-fi-listeners) hears your radios, the card starts with the findings about the protection of your networks (a network without a password, a network its access points protect differently), each with **Seen**.

In the sidebar, open **Configuration → Network sources → Who is connected → Home Assistant Wi-Fi entities**. Filter by SSID or BSSID, select disabled entries and enable the selection. The inventory includes tracker attributes, the latest value and timestamp, and configured assignments. Refresh after the first observation arrives. If a sensor is absent, enable reporting on its source device.

The list also holds a client seen on a network, or on a band, that its access point does not declare: complete the access point's radios, or check where the client is attached.

In device options, select an SSID sensor and optionally set a usual SSID. On routers and access points, declare the radios and their networks in the record's **Radios and Wi-Fi networks** window, or select the radio's SSID sensor. A shared SSID can identify a common router. Identifying the access point requires additional evidence.

Declared Ethernet speeds appear on equipment badges in the list, explorer and map; the Schematic hides them by default. Set `show_link_speed` to force either behaviour. The Wi-Fi card lists wireless clients and has no speed to show: its editor does not offer the setting. Equipment details also show the declared speed when configured.

### Details in a pop-up

With Bubble Card, give the card that lists devices `tap_action: {action: navigate, navigation_path: "#network"}` and `share_selection: true`, then place a Network Center card with `share_selection: true` inside a Bubble Card pop-up whose hash is `#network`. A tap opens the pop-up on the selected device. The pop-up and its layout belong to Bubble Card; Network Center provides only the action and the shared selection.

```yaml
type: custom:network-center-tree-card
tap_action:
  action: navigate
  navigation_path: "#network"
share_selection: true
```
