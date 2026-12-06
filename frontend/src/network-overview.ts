// The overview answers "is my network fine?" at a glance. It shows three blocks:
// - the infrastructure: gateways, routers, switches, access points and any device that
//   others hang from, indented under its parent, each with its client counts;
//   end devices are reached through the search or the full list;
// - what needs attention: absent devices, sleeping or maintained devices, and
//   Wi-Fi clients whose access point is not identified yet;
// - the Wi-Fi access points: clients still to place per router network first, then
//   each access point with its client count and bands.
// Selecting a device hands it to the host, which opens it where details live.

interface OverviewHandlers {
  // Opens a device's details in the view where it can be inspected.
  inspect(id: string): void;
  // Opens another view of the card or panel.
  open(view: "topology" | "wifi", placement?: "unassigned"): void;
  // Link label shown on the right of an infrastructure row (medium and speed).
  link(node: TopologyNode): string;
  // Routers whose integration does not report each client's access point, and why.
  accessPointDetail: {router_id: string; cause: "option_off" | "collection_stopped"}[];
  // Opens a Home Assistant integration page.
  openIntegration(domain: string): void;
}

// Statuses that need attention, most urgent first.
// States that need someone's attention; intentional ones (sleep, maintenance, power off)
// are listed apart as normal, and clients without a known access point are information.
const overviewAttention = ["offline", "unreachable", "unknown"];
const overviewIntended = ["sleeping", "maintenance", "powered_off"];

class NetworkOverview {
  private query = "";
  private readonly search = document.createElement("input");

  constructor() {
    this.search.type = "search";
    this.search.className = "overview-search";
  }

  draw(host: HTMLElement, nodes: TopologyNode[], locale: ReturnType<typeof topologyLocale>, handlers: OverviewHandlers) {
    // Read the focus before the field moves into the new page: moving it drops the focus.
    const typing = (host.getRootNode() as ShadowRoot).activeElement === this.search;
    const m = locale.messages;
    const home = m.home;
    const plural = new Intl.PluralRules(locale.language);
    const count = (one: string, other: string, value: number) =>
      formatTopologyMessage(plural.select(value) === "one" ? one : other, locale.language, {count: value});
    const statuses: Record<string, string> = m.statuses;
    const children = topologyChildren(nodes);
    const order = topologyOrder(children, locale.language, "name");
    // Infrastructure is what other devices hang from; end devices stay in the full list.
    const infrastructureKinds = new Set(["gateway", "router", "switch", "access_point"]);
    const endDevice = (node: TopologyNode) => !children.get(node.node_id)?.length && !infrastructureKinds.has(node.node_type ?? "device");

    const page = document.createElement("div");
    page.className = "overview";

    // Infrastructure: depth-first walk of the tree, end devices left out unless searched.
    const infrastructure = document.createElement("section");
    infrastructure.className = "overview-block overview-infrastructure";
    const head = document.createElement("div");
    head.className = "overview-head";
    const title = document.createElement("h3");
    title.textContent = home.infrastructure;
    const all = document.createElement("button");
    all.type = "button";
    all.className = "overview-link";
    all.textContent = home.all_devices;
    all.onclick = () => handlers.open("topology");
    this.search.placeholder = home.search_placeholder;
    this.search.setAttribute("aria-label", home.search);
    head.append(title, all, this.search);
    infrastructure.append(head);
    const matches = (node: TopologyNode) => !this.query ||
      [node.name, node.ip ?? ""].join(" ").toLocaleLowerCase(locale.language).includes(this.query);
    const buildRows = () => {
      const list = document.createElement("div");
      list.className = "overview-rows";
      list.setAttribute("role", "list");
      const walk = (parent: string | null, depth: number, seen: Set<string>) => {
        for (const node of [...children.get(parent) ?? []].sort(order)) {
          if (seen.has(node.node_id)) continue;
          seen.add(node.node_id);
          if (this.query ? matches(node) : !endDevice(node)) list.append(this.row(node, this.query ? 0 : depth, children, locale, handlers, count));
          walk(node.node_id, depth + 1, seen);
        }
      };
      walk(null, 0, new Set());
      if (!list.childElementCount) {
        const empty = document.createElement("p");
        empty.className = "overview-empty";
        empty.textContent = m.no_devices_to_display;
        list.append(empty);
      }
      return list;
    };
    let rows = buildRows();
    // Typing only rebuilds the list: the field stays in place and keeps the focus,
    // so the following keys never reach Home Assistant's keyboard shortcuts.
    this.search.oninput = () => {
      this.query = this.search.value.trim().toLocaleLowerCase(locale.language);
      const fresh = buildRows();
      rows.replaceWith(fresh);
      rows = fresh;
    };
    infrastructure.append(rows);

    // Attention: absent or held devices.
    const watch = document.createElement("section");
    watch.className = "overview-block overview-watch";
    const watchTitle = document.createElement("h3");
    watchTitle.textContent = home.watch;
    watch.append(watchTitle);
    // An equipment that is only observed and has no known state asks for nothing: its
    // absence opens no incident, so it stays out of what needs attention.
    const flagged = nodes.filter(node => overviewAttention.includes(node.effective_status)
        && !(node.setup?.tracking === "observe" && node.effective_status === "unknown"))
      .sort((a, b) => overviewAttention.indexOf(a.effective_status) - overviewAttention.indexOf(b.effective_status)
        || order(a, b));
    for (const node of flagged) {
      const explanation = node.effective_status === "sleeping" ? home.sleep_allowed
        : [statuses[node.effective_status] ?? m.unknown, handlers.link(node)].filter(Boolean).join(" · ");
      watch.append(this.watchItem(node.node_type ?? "device", node.icon, node.effective_status, node.name, explanation,
        () => handlers.inspect(node.node_id)));
    }
    // Intended states: a quiet line of names, each still opening its device.
    const intended = nodes.filter(node => overviewIntended.includes(node.effective_status)).sort(order);
    if (intended.length) {
      const quiet = document.createElement("div");
      quiet.className = "overview-intended";
      const heading = document.createElement("h4");
      heading.textContent = home.intended;
      quiet.append(heading);
      for (const node of intended) {
        const item = document.createElement("button");
        item.type = "button";
        item.className = "overview-intended-item";
        item.textContent = node.name + " · " + (statuses[node.effective_status] ?? m.unknown);
        item.onclick = () => handlers.inspect(node.node_id);
        quiet.append(item);
      }
      watch.append(quiet);
    }
    if (!flagged.length) {
      const calm = document.createElement("p");
      calm.className = "overview-empty";
      calm.textContent = home.nothing_to_watch;
      watch.append(calm);
    }

    // Access points. Clients known only as members of a router's network come first,
    // one tile per router, because they are the ones that need placing; then the access
    // points that serve known clients, the busiest drawn full; access points without a
    // client close the block on a single line.
    const points = document.createElement("section");
    points.className = "overview-block overview-access-points";
    const pointsTitle = document.createElement("h3");
    pointsTitle.textContent = home.access_points;
    points.append(pointsTitle);
    const names = new Map(nodes.map(node => [node.node_id, node.name]));
    // Per router network: the clients that answer and can be placed, and the absent ones,
    // counted as everywhere else (offline apart from intended states).
    const unplacedByRouter = new Map<string, TopologyNode[]>();
    for (const node of nodes.filter(isUnassigned)) {
      const router = node.network_router_id ?? "";
      unplacedByRouter.set(router, [...unplacedByRouter.get(router) ?? [], node]);
    }
    const grid = document.createElement("div");
    grid.className = "overview-tiles";
    for (const [router, members] of unplacedByRouter) {
      const counts = countUnplaced(members);
      const waiting = counts.waiting;
      const tile = document.createElement("div");
      tile.className = "overview-tile overview-unassigned";
      tile.setAttribute("role", "group");
      const network = formatTopologyMessage(home.network_tile, locale.language, {router: names.get(router) ?? m.unknown});
      const name = document.createElement("span");
      name.className = "overview-tile-name";
      name.textContent = network;
      const state = document.createElement("span");
      state.className = "overview-tile-bands";
      state.textContent = home.access_point_unknown;
      // The figure is the number of clients to place; with none to place, the tile says so
      // in words rather than drawing a large zero.
      const total = document.createElement("span");
      total.className = "overview-tile-count";
      if (waiting) {
        const unit = document.createElement("small");
        unit.textContent = plural.select(waiting) === "one" ? home.to_place_one : home.to_place_other;
        total.append(waiting.toLocaleString(locale.language), " ", unit);
      } else {
        total.classList.add("overview-tile-none");
        total.textContent = home.unplaced_none;
      }
      const actions = document.createElement("div");
      actions.className = "overview-tile-actions";
      // The router integration may not say which access point serves each client:
      // name the option that makes it say so, next to placing the clients by hand.
      // With the option off, name it; with the option on, the collection has stopped.
      const cause = handlers.accessPointDetail.find(item => item.router_id === router)?.cause;
      const missing = !!cause;
      const hint = document.createElement("p");
      hint.className = "overview-tile-hint";
      hint.textContent = cause === "collection_stopped" ? home.mesh_collection_stopped : home.mesh_detail_hint;
      if (missing) {
        const integration = document.createElement("button");
        integration.type = "button";
        integration.className = "overview-tile-action";
        integration.textContent = home.open_router_integration;
        integration.onclick = () => handlers.openIntegration("tplink_router");
        actions.append(integration);
      }
      const place = document.createElement("button");
      place.type = "button";
      place.className = "overview-tile-action";
      place.textContent = home.place_clients;
      place.onclick = () => handlers.open("wifi", "unassigned");
      if (waiting) actions.append(place);
      const away = document.createElement("small");
      away.className = "overview-tile-absent";
      away.textContent = absentUnplacedText(home, locale.language, counts);
      tile.setAttribute("aria-label", [network, home.access_point_unknown,
        unplacedSummary(home, locale.language, counts)].join(" · "));
      tile.append(name, state, total);
      if (away.textContent) tile.append(away);
      if (missing) tile.append(hint);
      tile.append(actions);
      grid.append(tile);
    }
    const radios = nodes
      .map(node => ({node, clients: (children.get(node.node_id) ?? []).filter(child => child.link === "wifi" && !isUnassigned(child))}))
      .filter(({node, clients}) => node.node_type === "access_point" || clients.length > 0
        || (node.node_type === "router" && nodes.some(other => other.observed_wifi_parent_id === node.node_id)))
      .sort((a, b) => b.clients.length - a.clients.length || order(a.node, b.node));
    const busiest = Math.max(1, ...radios.map(({clients}) => clients.length));
    for (const {node, clients} of radios.filter(({clients}) => clients.length)) {
      const tile = document.createElement("button");
      tile.type = "button";
      tile.className = "overview-tile";
      tile.dataset.health = node.effective_status;
      tile.dataset.liveNode = node.node_id;
      tile.onclick = () => handlers.inspect(node.node_id);
      const name = document.createElement("span");
      name.className = "overview-tile-name";
      name.textContent = node.name;
      const total = document.createElement("span");
      total.className = "overview-tile-count";
      const unit = document.createElement("small");
      unit.textContent = plural.select(clients.length) === "one" ? home.clients_one : home.clients_other;
      total.append(clients.length.toLocaleString(locale.language), " ", unit);
      const load = document.createElement("span");
      load.className = "overview-load";
      load.style.setProperty("--load", String(clients.length / busiest));
      load.setAttribute("aria-hidden", "true");
      // Bands as measured; a client whose band no source reports reads as such.
      const bands = new Map<string, number>();
      for (const client of clients) {
        const band = client.wifi_band_ghz == null ? m.band_unknown : client.wifi_band_ghz.toLocaleString(locale.language) + " GHz";
        bands.set(band, (bands.get(band) ?? 0) + 1);
      }
      const detail = document.createElement("span");
      detail.className = "overview-tile-bands";
      detail.textContent = [...bands].map(([band, value]) => band + " · " + value.toLocaleString(locale.language)).join("  ");
      tile.setAttribute("aria-label", [node.name, statuses[node.effective_status] ?? m.unknown,
        count(home.wifi_clients_one, home.wifi_clients_other, clients.length), detail.textContent].filter(Boolean).join(" · "));
      tile.append(name, total, load, detail);
      grid.append(tile);
    }
    if (grid.childElementCount) points.append(grid);
    // Access points without a known client: one quiet line of names, each still opening its device.
    const idle = radios.filter(({clients}) => !clients.length).map(({node}) => node);
    if (idle.length) {
      const quiet = document.createElement("div");
      quiet.className = "overview-intended overview-idle";
      const heading = document.createElement("h4");
      heading.textContent = home.idle_access_points;
      quiet.append(heading);
      for (const node of idle) {
        const item = document.createElement("button");
        item.type = "button";
        item.className = "overview-intended-item";
        item.textContent = node.name;
        item.onclick = () => handlers.inspect(node.node_id);
        quiet.append(item);
      }
      points.append(quiet);
    }
    if (!grid.childElementCount && !idle.length) {
      const none = document.createElement("p");
      none.className = "overview-empty";
      none.textContent = home.no_access_points;
      points.append(none);
    }
    // The tree and the access points share the wide column; on a narrow one what needs
    // attention comes between them (see the overview styles).
    const main = document.createElement("div");
    main.className = "overview-main";
    main.append(infrastructure, points);
    page.append(main, watch);

    // A redraw with fresh data keeps the search field focused while someone is typing.
    host.replaceChildren(page);
    if (typing) this.search.focus({preventScroll: true});
  }

  private row(node: TopologyNode, depth: number, children: Map<string | null, TopologyNode[]>,
              locale: ReturnType<typeof topologyLocale>, handlers: OverviewHandlers,
              count: (one: string, other: string, value: number) => string) {
    const m = locale.messages;
    const statuses: Record<string, string> = m.statuses;
    const row = document.createElement("button");
    row.type = "button";
    row.className = "overview-row";
    row.setAttribute("role", "listitem");
    row.dataset.liveNode = node.node_id;
    row.dataset.health = node.effective_status;
    row.dataset.kind = node.node_type ?? "device";
    row.style.setProperty("--depth", String(depth));
    const icon = document.createElement("span");
    icon.className = "explorer-icon";
    icon.append(equipmentIcon(node.node_type ?? "device", node.icon));
    const text = document.createElement("span");
    text.className = "explorer-text";
    const name = document.createElement("span");
    name.className = "explorer-name";
    name.textContent = node.name;
    const meta = document.createElement("span");
    meta.className = "overview-meta";
    const attached = children.get(node.node_id) ?? [];
    // A router's Wi-Fi clients whose access point is unknown are counted apart, as on the
    // access point tiles: they are on its network, not necessarily on its own radio.
    const wireless = attached.filter(child => child.link === "wifi" && child.mapAssociation !== "network").length;
    const unknownAp = attached.filter(child => child.link === "wifi" && child.mapAssociation === "network").length;
    // End devices are counted on their parent's row instead of listed one by one.
    const wired = attached.filter(child => child.link !== "wifi" && !children.get(child.node_id)?.length
      && !["gateway", "router", "switch", "access_point"].includes(child.node_type ?? "device")).length;
    meta.textContent = [node.ip, wireless ? count(m.home.wifi_clients_one, m.home.wifi_clients_other, wireless) : "",
      unknownAp ? count(m.home.unknown_ap_clients_one, m.home.unknown_ap_clients_other, unknownAp) : "",
      wired ? count(m.home.wired_clients_one, m.home.wired_clients_other, wired) : ""]
      .filter(Boolean).join(" · ");
    text.append(name, meta);
    row.append(icon, text);
    const status = statuses[node.effective_status] ?? m.unknown;
    // Online is the norm: only other states get a visible word.
    if (node.effective_status !== "online") row.append(statusPill(node.effective_status, status));
    const link = document.createElement("span");
    link.className = "overview-link-label";
    link.textContent = handlers.link(node);
    row.append(link);
    row.setAttribute("aria-label", [node.name, status, meta.textContent, link.textContent].filter(Boolean).join(" · "));
    row.onclick = () => handlers.inspect(node.node_id);
    return row;
  }

  private watchItem(kind: string, icon: string | null | undefined, health: string, title: string, text: string,
                    open: () => void) {
    const item = document.createElement("button");
    item.type = "button";
    item.className = "overview-watch-item";
    item.dataset.health = health;
    item.dataset.kind = kind;
    const badge = document.createElement("span");
    badge.className = "explorer-icon";
    badge.append(equipmentIcon(kind, icon));
    const body = document.createElement("span");
    body.className = "explorer-text";
    const name = document.createElement("span");
    name.className = "explorer-name";
    name.textContent = title;
    const detail = document.createElement("span");
    detail.className = "overview-meta";
    detail.textContent = text;
    body.append(name, detail);
    const action = document.createElement("span");
    action.className = "overview-watch-action";
    action.setAttribute("aria-hidden", "true");
    item.append(badge, body, action);
    item.setAttribute("aria-label", title + " · " + text);
    item.onclick = open;
    return item;
  }
}
