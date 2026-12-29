// The overview answers "is my network fine?" at a glance. It shows two blocks:
// - the Wi-Fi access points on one line, each with its client count, and the clients a
//   router places on its network without a known access point: asked for under that line
//   while some answer, said in one quiet line when none does;
// - what needs attention, in groups: the equipment that does not answer, the most serious
//   first; what is to do; then the intended states (sleeping, maintenance, switched off on
//   purpose). A filter keeps one group. In the panel, what is to do is each problem of
//   Administration, followed by the devices to sort (see waiting-work.ts); a card, which has no
//   Administration, names the equipment that lacks an address or a name.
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
  // In the panel, the problems to settle and the devices to sort, which open their windows; a card has none.
  waiting?: WaitingLines;
}

// Statuses that need attention, most urgent first.
// States that need someone's attention; intentional ones (sleep, maintenance, power off)
// are listed apart as normal, and clients without a known access point are information.
const overviewAttention = ["offline", "unreachable"];
const overviewIntended = ["sleeping", "maintenance", "powered_off"];

type OverviewGroup = "all" | "sources" | "down" | "silent" | "todo" | "sorting" | "intended";

/** One group of what needs attention: its filter, its title, how much it holds and its lines. */
interface WatchGroup {
  key: Exclude<OverviewGroup, "all">;
  label: string;
  heading: string;
  size: number;
  lines(): HTMLElement[];
  /** On a phone the group is folded under its title, so that a long one leaves the others in sight. */
  folds?: boolean;
}

/** How many devices to sort show before the others are asked for. */
const sortingShown = 3;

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
  // The groups unfolded on a phone, and whether every device to sort shows.
  private unfolded = new Set<OverviewGroup>();
  private allSorting = false;
  // Draws the same overview again, for a control of its own.
  private redraw?: () => void;
  private sourceMap = new SourceMap();

  draw(host: HTMLElement, nodes: TopologyNode[], locale: ReturnType<typeof topologyLocale>, handlers: OverviewHandlers) {
    this.redraw = () => this.draw(host, nodes, locale, handlers);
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

    // Attention, in groups.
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
    const explain: Record<"down" | "silent" | "todo" | "intended", (node: TopologyNode) => string> = {
      down: node => [statuses[node.effective_status] ?? m.unknown, address(node), handlers.link(node)].filter(Boolean).join(" · "),
      silent: node => [silentText(m, locale.language, node), address(node)].filter(Boolean).join(" · "),
      todo: node => [missingAddressLabel(m, node),
        node.suggested_name ? formatTopologyMessage(a.todo_name, locale.language, {name: node.suggested_name}) : "",
        address(node)].filter(Boolean).join(" · "),
      intended: node => [node.effective_status === "sleeping" ? home.sleep_allowed : statuses[node.effective_status] ?? m.unknown,
        address(node)].filter(Boolean).join(" · "),
    };
    const waiting = handlers.waiting;
    // The lines of a group of equipment, each opening its record.
    const equipment = (key: keyof typeof explain, label: string, heading: string, members: TopologyNode[]): WatchGroup => ({key, label, heading, size: members.length,
      lines: () => members.map(node => {
        // What is to do is not a fault: its line keeps the equipment's own state.
        const item = this.watchItem(node.node_type ?? "device", node.icon, node.effective_status, node.name, explain[key](node), () => handlers.inspect(node.node_id));
        item.dataset.group = key;
        item.dataset.liveNode = node.node_id;
        if (node.node_id === handlers.selected) item.setAttribute("aria-current", "true");
        return item;
      })});
    // The failing sources come first: each explains the silence of several devices at once.
    const groups: WatchGroup[] = [
      {key: "sources", label: m.source_map.watch_group, heading: m.source_map.watch_group, size: failing.length,
        lines: () => failing.map(({item, group}) => this.sourceLine(m, locale.language, nodes, item, sourceSelection(group), handlers))},
      equipment("down", a.watch_down, a.watch_down, down), equipment("silent", m.silent.group, m.silent.group, silent),
      ...(waiting ? this.waitingGroups(m, locale.language, waiting) : [equipment("todo", a.watch_todo, a.watch_todo, todo)]),
      equipment("intended", a.watch_intended, home.intended, intended)];
    const filled = groups.filter(group => group.size);
    if (this.group !== "all" && !filled.some(({key}) => key === this.group)) this.group = "all";
    // The filter is offered once two groups have something to show.
    if (filled.length > 1) {
      const chips = document.createElement("div");
      chips.className = "filter-chip-group overview-watch-chips";
      chips.setAttribute("role", "group");
      chips.setAttribute("aria-label", a.watch_filter);
      for (const {key, label, size} of [{key: "all" as const, label: a.watch_all, size: 0}, ...filled]) {
        const chip = document.createElement("button");
        chip.type = "button";
        chip.className = "filter-chip";
        // Its count changes with the network: the filter itself is what tells it from one drawing to the next.
        chip.dataset.group = chip.dataset.kept = key;
        chip.textContent = key === "all" ? label : label + " (" + size.toLocaleString(locale.language) + ")";
        chip.setAttribute("aria-pressed", String(this.group === key));
        chip.onclick = () => {
          this.group = key;
          this.redraw?.();
        };
        chips.append(chip);
      }
      watchHead.append(chips);
    }
    const lines = document.createElement("div");
    lines.className = "overview-watch-lines";
    for (const group of filled) {
      if (this.group !== "all" && this.group !== group.key) continue;
      lines.append(this.watchGroup(locale.language, group));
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
    // First the access points no record answers to: one answer places all their clients. The
    // panel says it once, among what is to do.
    for (const [router, questions] of waiting ? [] : unknownAccessPointsByRouter(handlers.unknownAccessPoints)) {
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
      // The panel asks for these clients, and tells what their router lacks, among what is to do.
      if (waiting && counts.waiting) continue;
      const advice = waiting ? undefined : handlers.accessPointDetail.find(item => item.router_id === router);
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

  /** One group: its title with its count, then its lines. On a phone the title of a group that folds is what opens it. */
  private watchGroup(language: string, {key, heading, size, lines, folds}: WatchGroup) {
    const section = document.createElement("div"), title = document.createElement("h4"), name = document.createElement("span");
    section.className = "overview-watch-group";
    section.dataset.group = key;
    name.className = "overview-watch-name";
    name.textContent = heading + " · " + size.toLocaleString(language);
    title.append(name);
    section.append(title);
    const content = document.createElement("div");
    content.className = "overview-watch-content";
    content.append(...lines());
    if (folds) {
      // Its own filter shows it whole: there is nothing left to fold it for.
      const open = this.unfolded.has(key) || this.group === key, fold = document.createElement("button");
      section.dataset.folds = open ? "open" : "closed";
      content.id = "overview-watch-" + key;
      fold.type = "button";
      fold.className = "overview-watch-fold";
      fold.dataset.kept = "watch-fold-" + key;
      fold.textContent = name.textContent;
      fold.setAttribute("aria-expanded", String(open));
      fold.setAttribute("aria-controls", content.id);
      fold.onclick = () => {
        if (open) this.unfolded.delete(key);
        else this.unfolded.add(key);
        if (this.group === key) this.group = "all";
        this.redraw?.();
      };
      title.append(fold);
    }
    section.append(content);
    return section;
  }

  /** What waits for somebody, in the panel: the problems to settle, then the devices to sort, the first ones only until the others are asked for. */
  private waitingGroups(m: TopologyMessages, language: string, waiting: WaitingLines): WatchGroup[] {
    const line = (key: "todo" | "sorting", {key: name, icon, tone, title, text, open}: WaitingLine) => {
      const item = this.watchItem("device", icon, tone === "info" ? "waiting" : "unassigned", title, text, open);
      item.dataset.group = key;
      item.dataset.tone = tone;
      item.dataset.kept = key + "-" + name;
      item.setAttribute("aria-haspopup", "dialog");
      item.querySelector(".overview-watch-action")!.append(shellIcon("mdi:chevron-right"));
      return item;
    };
    const {todo, sorting} = waiting, count = (lines: WaitingLine[]) => lines.reduce((sum, item) => sum + item.devices, 0);
    return [
      {key: "todo", label: m.addresses.watch_todo, heading: m.addresses.watch_todo, size: todo.length, lines: () => todo.map(item => line("todo", item)), folds: true},
      {key: "sorting", label: m.workflow.to_sort, heading: m.waiting_lines.sorting, size: count(sorting), folds: true, lines: () => {
        // One line more than those shown takes the place of the command that would ask for it.
        const whole = this.group === "sorting" || sorting.length <= sortingShown + 1, open = whole || this.allSorting;
        const shown = open ? sorting : sorting.slice(0, sortingShown), items: HTMLElement[] = shown.map(item => line("sorting", item));
        if (!whole) {
          const rest = count(sorting.slice(sortingShown)), more = document.createElement("button");
          more.type = "button";
          more.className = "overview-watch-more";
          more.dataset.kept = "watch-more";
          more.textContent = open ? m.waiting_lines.less
            : fillText(pluralText(pluralForms(m.waiting_lines, "more"), language, rest), {count: rest.toLocaleString(language)});
          more.setAttribute("aria-expanded", String(open));
          more.onclick = () => { this.allSorting = !open; this.redraw?.(); };
          items.push(more);
        }
        return items;
      }},
    ];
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
