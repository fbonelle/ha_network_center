// The overview answers "is my network fine?" at a glance. It shows two blocks:
// - the Wi-Fi access points on one line, each with its client count, and the clients a
//   router places on its network without a known access point: asked for under that line
//   while some answer, said in one quiet line when none does;
// - what needs attention, in groups: the equipment that does not answer, the most serious
//   first; what is to do on an equipment (an address or a name it lacks); then the intended
//   states (sleeping, maintenance, switched off on purpose). A filter keeps one group.
// Each line names the equipment's IP address, or its MAC address when no IP is known.
// The backbone has its own view (see network-infrastructure.ts).
// In the panel, the information sources come first on a wide view, drawn around Network Center
// (see network-sources.ts): a failing one is also a line of what needs attention, which stands
// for the equipment it leaves without news.
// Selecting a device hands it to the host, which shows its record beside the blocks; the
// selected device is marked wherever it shows.

interface OverviewHandlers {
  // Opens a device's record beside the overview.
  inspect(id: string): void;
  // Opens the access point question for these clients, over the overview.
  place(ids: string[]): void;
  // Link label of an equipment's uplink (medium and speed).
  link(node: TopologyNode): string;
  // Routers whose integration does not report each client's access point, and why.
  accessPointDetail: AccessPointAdvice[];
  // The access points a router names and no record answers to, and what asks which records they are.
  unknownAccessPoints: UnknownAccessPoint[];
  identify(questions: UnknownAccessPoint[]): void;
  // Opens a Home Assistant integration page.
  openIntegration(domain: string): void;
  // The information sources in their groups; empty in a card, or before they were read.
  sources: SourceGroup[];
  // The device whose record the host shows, marked in the blocks.
  selected?: string;
}

// Statuses that need attention, most urgent first.
// States that need someone's attention; intentional ones (sleep, maintenance, power off)
// are listed apart as normal, and clients without a known access point are information.
const overviewAttention = ["offline", "unreachable"];
const overviewIntended = ["sleeping", "maintenance", "powered_off"];

type OverviewGroup = "all" | "sources" | "down" | "silent" | "todo" | "intended";

/** What an equipment without news lacks: since when its source is silent, or why it says nothing. */
function silentText(m: TopologyMessages, language: string, node: TopologyNode) {
  const words = m.silent, silent = node.silent;
  const labels: Record<string, string> = m.source_labels;
  const source = silent?.provider ? labels[silent.provider] ?? silent.provider : "";
  const cause = silent?.cause ?? "other";
  if (cause === "stale" && silent?.since == null) return words.other;
  const text = formatTopologyMessage(words[cause], language, {source, age: silent?.since == null ? "" : agoText(language, silent.since, true)});
  // Without a named source the sentence ends before the part that names it.
  return source || !words[cause].includes("{source}") ? text : text.slice(0, text.lastIndexOf(" · "));
}

/**
 * The name of the option to turn on, in the reader's language when the integration has it. An update
 * serves this page before Home Assistant restarts: the former backend, still running, gives no name.
 */
function adviceOption(advice: AccessPointAdvice, language: string): string {
  const names = (advice as Partial<AccessPointAdvice>).option;
  return names?.[language] ?? names?.en ?? advice.integration ?? "";
}

class NetworkOverview {
  private group: OverviewGroup = "all";
  private sourceMap = new SourceMap();

  draw(host: HTMLElement, nodes: TopologyNode[], locale: ReturnType<typeof topologyLocale>, handlers: OverviewHandlers) {
    const m = locale.messages;
    const home = m.home, a = m.addresses;
    const count = (forms: PluralForms, value: number) =>
      formatTopologyMessage(pluralText(forms, locale.language, value), locale.language, {count: value});
    const statuses: Record<string, string> = m.statuses;
    const children = topologyChildren(nodes);
    const order = topologyOrder(children, locale.language, "name");
    // The address a line names: the IP, else the MAC address.
    const address = (node: TopologyNode) => node.ip ?? macText(node);

    const page = document.createElement("div");
    page.className = "overview";

    // Attention, in three groups.
    const watch = document.createElement("section");
    watch.className = "overview-block overview-watch";
    const watchHead = document.createElement("div");
    watchHead.className = "overview-head";
    const watchTitle = document.createElement("h3");
    watchTitle.textContent = home.watch;
    watchHead.append(watchTitle);
    watch.append(watchHead);
    // An equipment that is only observed and has no known state asks for nothing: its
    // absence opens no incident, so it stays out of what needs attention.
    const weight = (node: TopologyNode) => (node.setup?.critical ? 0 : 2) + (isInfrastructure(node, children) ? 0 : 1);
    const down = nodes.filter(node => overviewAttention.includes(node.effective_status))
      .sort((x, y) => weight(x) - weight(y)
        || overviewAttention.indexOf(x.effective_status) - overviewAttention.indexOf(y.effective_status) || order(x, y));
    // Without news: nothing says whether the equipment answers. Each line says what is missing.
    // Those a failing source leaves so are told by the line of that source, once for all of them.
    const failing = failingSources(handlers.sources);
    const explained = new Set(failing.map(({item}) => item.key));
    const silent = nodes.filter(node => node.effective_status === "unknown" && node.setup?.tracking !== "observe"
      && !(node.silent?.source && explained.has(node.silent.source)))
      .sort((x, y) => weight(x) - weight(y) || order(x, y));
    // To do on an equipment: an address it lacks while it answers, a name a source now gives.
    const todo = nodes.filter(node => node.address_missing?.length || node.suggested_name).sort(order);
    const intended = nodes.filter(node => overviewIntended.includes(node.effective_status)).sort(order);
    const groups: [OverviewGroup, string, string, TopologyNode[]][] = [
      ["down", a.watch_down, a.watch_down, down], ["silent", m.silent.group, m.silent.group, silent],
      ["todo", a.watch_todo, a.watch_todo, todo],
      ["intended", a.watch_intended, home.intended, intended]];
    // The failing sources come first: each explains the silence of several devices at once.
    const filled: [OverviewGroup, string, string, number, TopologyNode[]][] = [
      ["sources", m.source_map.watch_group, m.source_map.watch_group, failing.length, []] as [OverviewGroup, string, string, number, TopologyNode[]],
      ...groups.map(([key, label, heading, members]) => [key, label, heading, members.length, members] as [OverviewGroup, string, string, number, TopologyNode[]])]
      .filter(([, , , size]) => size);
    if (this.group !== "all" && !filled.some(([key]) => key === this.group)) this.group = "all";
    // The filter is offered once two groups have something to show.
    if (filled.length > 1) {
      const chips = document.createElement("div");
      chips.className = "filter-chip-group overview-watch-chips";
      chips.setAttribute("role", "group");
      chips.setAttribute("aria-label", a.watch_filter);
      for (const [key, label, , size] of [["all", a.watch_all, "", 0, []] as typeof filled[number], ...filled]) {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "filter-chip";
        // Its count changes with the network: the filter itself is what tells it from one drawing to the next.
        chip.dataset.group = chip.dataset.kept = key;
        chip.textContent = key === "all" ? label : label + " (" + size.toLocaleString(locale.language) + ")";
        chip.setAttribute("aria-pressed", String(this.group === key));
        chip.onclick = () => {
          this.group = key;
          this.draw(host, nodes, locale, handlers);
        };
        chips.append(chip);
      }
      watchHead.append(chips);
    }
    const lines = document.createElement("div");
    lines.className = "overview-watch-lines";
    const explain: Record<Exclude<OverviewGroup, "all" | "sources">, (node: TopologyNode) => string> = {
      down: node => [statuses[node.effective_status] ?? m.unknown, address(node), handlers.link(node)].filter(Boolean).join(" · "),
      silent: node => [silentText(m, locale.language, node), address(node)].filter(Boolean).join(" · "),
      todo: node => [missingAddressLabel(m, node),
        node.suggested_name ? formatTopologyMessage(a.todo_name, locale.language, {name: node.suggested_name}) : "",
        address(node)].filter(Boolean).join(" · "),
      intended: node => [node.effective_status === "sleeping" ? home.sleep_allowed : statuses[node.effective_status] ?? m.unknown,
        address(node)].filter(Boolean).join(" · "),
    };
    for (const [key, , heading, size, members] of filled) {
      if (this.group !== "all" && this.group !== key) continue;
      const section = document.createElement("div");
      section.className = "overview-watch-group";
      section.dataset.group = key;
      const title = document.createElement("h4");
      title.textContent = heading + " · " + size.toLocaleString(locale.language);
      section.append(title);
      if (key === "sources") section.append(...failing.map(({item, group}) => this.sourceLine(m, locale.language, nodes, item, sourceSelection(group), handlers)));
      for (const node of members) {
        // What is to do is not a fault: its line keeps the equipment's own state.
        const item = this.watchItem(node.node_type ?? "device", node.icon, node.effective_status, node.name,
          explain[key as keyof typeof explain](node), () => handlers.inspect(node.node_id));
        item.dataset.group = key;
        item.dataset.liveNode = node.node_id;
        if (node.node_id === handlers.selected) item.setAttribute("aria-current", "true");
        section.append(item);
      }
      lines.append(section);
    }
    if (!filled.length) {
      const calm = document.createElement("p");
      calm.className = "overview-empty";
      calm.textContent = home.nothing_to_watch;
      lines.append(calm);
    }
    watch.append(lines);

    // Access points, on one line. The clients known only as members of a router's network
    // follow: they are the ones that may need placing.
    const points = document.createElement("section");
    points.className = "overview-block overview-access-points";
    const pointsTitle = document.createElement("h3");
    pointsTitle.textContent = home.access_points;
    points.append(pointsTitle);
    const names = new Map(nodes.map(node => [node.node_id, node.name]));
    // Per router network: the clients that answer and can be placed, and the absent ones,
    // counted as everywhere else (offline apart from intended states).
    const unplacedByRouter = new Map<string, TopologyNode[]>();
    for (const node of nodes.filter(item => isUnassigned(item) && !item.unknown_access_point)) {
      const router = node.network_router_id ?? "";
      unplacedByRouter.set(router, [...unplacedByRouter.get(router) ?? [], node]);
    }
    // Clients that answer are asked for in a strip under the access points, with the action
    // that places them. When none answers there is nothing to do: one quiet line says so,
    // with the absent ones.
    const asked: HTMLElement[] = [], quiet: HTMLElement[] = [];
    // First the access points no record answers to: one answer places all their clients.
    for (const [router, questions] of unknownAccessPointsByRouter(handlers.unknownAccessPoints)) {
      const group = document.createElement("div"), text = document.createElement("div"), actions = document.createElement("div");
      group.className = "overview-unplaced";
      group.setAttribute("role", "group");
      text.className = "overview-unplaced-text";
      const title = document.createElement("strong"), explained = document.createElement("small");
      title.textContent = pluralText(pluralForms(m.unknown_ap, "todo_title"), locale.language, questions.length);
      explained.textContent = unknownAccessPointText(m, locale.language, names.get(router) ?? m.unknown, questions);
      group.setAttribute("aria-label", title.textContent + " · " + explained.textContent);
      text.append(title, explained);
      const identify = document.createElement("button");
      identify.type = "button";
      identify.className = "overview-unplaced-action";
      identify.dataset.primary = "";
      identify.textContent = m.unknown_ap.action;
      identify.onclick = () => handlers.identify(questions);
      actions.className = "overview-unplaced-actions";
      actions.append(identify);
      group.append(text, actions);
      asked.push(group);
    }
    for (const [router, members] of unplacedByRouter) {
      const counts = countUnplaced(members);
      const absent = counts.offline + counts.resting;
      const breakdown = absentUnplacedParts(home, locale.language, counts);
      const routerName = names.get(router) ?? m.unknown;
      const group = document.createElement("div");
      group.className = "overview-unplaced";
      group.setAttribute("role", "group");
      group.setAttribute("aria-label", [formatTopologyMessage(home.network_tile, locale.language, {router: routerName}),
        unplacedSummary(home, locale.language, counts)].join(" · "));
      const text = document.createElement("div");
      text.className = "overview-unplaced-text";
      if (counts.waiting) {
        const title = document.createElement("strong");
        title.textContent = count(pluralForms(home, "unplaced_title"), counts.waiting);
        const network = document.createElement("span");
        network.className = "overview-unplaced-network";
        network.textContent = " · " + formatTopologyMessage(home.unplaced_network, locale.language, {router: routerName});
        const head = document.createElement("span");
        head.append(title, network);
        const explained = document.createElement("small");
        explained.textContent = [pluralText(pluralForms(home, "unplaced_explained"), locale.language, counts.waiting),
          absent ? formatTopologyMessage(pluralText(pluralForms(home, "unplaced_others_absent"), locale.language, absent),
            locale.language, {count: absent, absent: breakdown}) : ""].filter(Boolean).join(" ");
        text.append(head, explained);
      } else {
        group.classList.add("overview-unplaced-quiet");
        const line = document.createElement("small");
        line.textContent = [formatTopologyMessage(home.unplaced_quiet_none, locale.language, {router: routerName}),
          absent ? formatTopologyMessage(pluralText(pluralForms(home, "unplaced_quiet_absent"), locale.language, absent),
            locale.language, {count: absent, absent: breakdown}) : ""].filter(Boolean).join(" ");
        text.append(line);
      }
      group.append(text);
      const actions = document.createElement("div");
      actions.className = "overview-unplaced-actions";
      if (counts.waiting) {
        const place = document.createElement("button");
        place.type = "button";
        place.className = "overview-unplaced-action";
        place.dataset.primary = "";
        place.textContent = home.place_clients;
        place.onclick = () => handlers.place(members.filter(isWaitingPlacement).map(node => node.node_id));
        actions.append(place);
      }
      // The router integration may not say which access point serves each client: name the
      // option that makes it say so. With the option on, the collection has stopped.
      const advice = handlers.accessPointDetail.find(item => item.router_id === router);
      if (advice) {
        const named = {integration: advice.integration, option: adviceOption(advice, locale.language)};
        const hint = document.createElement("p");
        hint.className = "overview-unplaced-hint";
        hint.textContent = formatTopologyMessage(advice.cause === "collection_stopped" ? home.mesh_collection_stopped : home.mesh_detail_hint, locale.language, named);
        text.append(hint);
        const integration = document.createElement("button");
        integration.type = "button";
        integration.className = "overview-unplaced-action";
        integration.textContent = formatTopologyMessage(home.open_router_integration, locale.language, named);
        integration.dataset.external = "";
        integration.title = m.opens_in_home_assistant;
        integration.onclick = () => handlers.openIntegration(advice.domain);
        actions.append(integration);
      }
      if (actions.childElementCount) group.append(actions);
      (counts.waiting ? asked : quiet).push(group);
    }
    points.append(...asked);
    // A gateway or a router that declares its radios serves Wi-Fi like an access point: it is
    // named even while no client is known on it.
    const radios = nodes
      .map(node => ({node, clients: (children.get(node.node_id) ?? []).filter(child => child.link === "wifi" && !isUnassigned(child))}))
      .filter(({node, clients}) => node.node_type === "access_point" || clients.length > 0 || !!node.wifi_radios?.length
        || (node.node_type === "router" && nodes.some(other => other.observed_wifi_parent_id === node.node_id)))
      .sort((x, y) => y.clients.length - x.clients.length || order(x.node, y.node));
    // One line: each access point with its client count; its bands are read with its name.
    const line = document.createElement("div");
    line.className = "overview-points";
    line.setAttribute("role", "list");
    for (const {node, clients} of radios) {
      const point = document.createElement("button");
      point.type = "button";
      point.className = "overview-point";
      point.dataset.health = node.effective_status;
      point.dataset.liveNode = node.node_id;
      point.toggleAttribute("data-idle", !clients.length);
      if (node.node_id === handlers.selected) point.setAttribute("aria-current", "true");
      point.onclick = () => handlers.inspect(node.node_id);
      const name = document.createElement("span");
      name.className = "overview-point-name";
      name.textContent = node.name;
      const total = document.createElement("span");
      total.className = "overview-point-count";
      total.textContent = clients.length.toLocaleString(locale.language);
      // Bands as measured; a client whose band no source reports reads as such.
      const bands = new Map<string, number>();
      for (const client of clients) {
        const band = client.wifi_band_ghz == null ? m.band_unknown : client.wifi_band_ghz.toLocaleString(locale.language) + " GHz";
        bands.set(band, (bands.get(band) ?? 0) + 1);
      }
      const detail = [...bands].map(([band, value]) => band + " · " + value.toLocaleString(locale.language)).join(", ");
      point.title = detail;
      point.setAttribute("aria-label", [node.name, statuses[node.effective_status] ?? m.unknown,
        count(pluralForms(home, "wifi_clients"), clients.length), detail].filter(Boolean).join(" · "));
      point.append(name, total);
      // The list item holds the button: a button given the role of an item is no longer told as a button.
      const item = document.createElement("span");
      item.setAttribute("role", "listitem");
      item.append(point);
      line.append(item);
    }
    if (radios.length) points.insertBefore(line, points.children[1] ?? null);
    if (!radios.length && !asked.length && !quiet.length) {
      const none = document.createElement("p");
      none.className = "overview-empty";
      none.textContent = home.no_access_points;
      points.append(none);
    }
    points.append(...quiet);
    // The access points, then what needs attention. On a narrow view what needs attention
    // comes first (see the styles), then the access points, and the sources hold in one line.
    if (handlers.sources.length) page.append(this.sourceMap.draw(m, locale.language, handlers.sources, handlers.selected, handlers.inspect));
    page.append(points, watch);
    replaceInPlace(host, page, ".overview-watch-lines");
  }

  /** A source that fails: why, how many devices it leaves without news, and its detail, which names them. */
  private sourceLine(m: TopologyMessages, language: string, nodes: TopologyNode[], source: SourceItem, selection: string, handlers: OverviewHandlers) {
    const words = m.source_map, count = sourceVictims(nodes, source.key).length;
    const counted = (key: "affected" | "watch_action") => formatTopologyMessage(pluralText(pluralForms(words, key), language, count), language, {count});
    const item = this.watchItem("device", "mdi:alert", "unassigned", formatTopologyMessage(words.watch_title, language, {name: source.name}),
      [sourceTrouble(m, language, source), count ? counted("affected") : ""].filter(Boolean).join(" "), () => handlers.inspect(selection));
    item.dataset.group = "sources";
    item.dataset.liveNode = selection;
    if (count) item.querySelector(".overview-watch-action")!.textContent = counted("watch_action");
    if (handlers.selected === selection) item.setAttribute("aria-current", "true");
    return item;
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
    writeName(name, title);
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
