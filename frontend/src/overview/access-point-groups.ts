// The Wi-Fi access points of the first page, under the router each one hangs from.
//
// The groups are read from the tree the views draw, never from the name of an equipment nor from
// an integration: a router or a gateway heads the access points below it, whatever stands between
// them (a switch says nothing here), and an access point plugged behind another one comes under
// it. The order is the one of the names: it does not move with the clients. What the sources do
// not say is not drawn: no band without a reading, no attachment without a parent.
//
// The layout needs no measure. The style sheet spreads a long group over the columns its width
// allows, and shows its first access points only; the two numbers of columns that change what is
// shown are both written on the page, and the width chooses between them.

/** The access points a folded group shows: on a narrow view, then where three columns or more have room. */
const foldedPoints = {narrow: 8, wide: 12} as const;
type PointFold = keyof typeof foldedPoints;
/** How far a line is indented at most: a longer chain of repeaters keeps the room of its names. */
const deepestIndent = 3;

/** One access point, or the router that heads a group. */
interface AccessPointLine {
  node: TopologyNode;
  /** Whether it serves Wi-Fi: a gateway without a radio may head a group and serve nobody. */
  serves: boolean;
  clients: number;
  /** Its clients by band, in GHz; 0 holds those whose band no source reports. */
  bands: Map<number, number>;
  /** The bands whose channel its radios say is loaded. */
  loaded: number[];
  /** How many access points stand between it and the head of its group. */
  depth: number;
}

interface AccessPointGroup {
  /** The router, else what stands at the top; none for the access points nothing says anything about. */
  head?: AccessPointLine;
  /** The router its head is itself behind. */
  behind?: TopologyNode;
  lines: AccessPointLine[];
}

const leadsAccessPoints = (node: TopologyNode) => node.node_type === "gateway" || node.node_type === "router";
const pointIsDown = (node: TopologyNode) => node.effective_status === "offline" || node.effective_status === "unreachable";

/** Every access point in its group, routers first in the order they stand behind each other. */
function accessPointGroups(nodes: TopologyNode[], language: string): AccessPointGroup[] {
  const children = topologyChildren(nodes), byId = new Map(nodes.map(node => [node.node_id, node]));
  const seenServing = new Set(nodes.map(node => node.observed_wifi_parent_id));
  const compare = new Intl.Collator(language, {numeric: true, sensitivity: "base"}).compare;
  const order = (x: AccessPointLine, y: AccessPointLine) => compare(x.node.name, y.node.name) || x.node.node_id.localeCompare(y.node.node_id);
  const read = (node: TopologyNode): AccessPointLine => {
    const clients = (children.get(node.node_id) ?? []).filter(child => child.link === "wifi" && !isUnassigned(child));
    const bands = new Map<number, number>();
    for (const client of clients) bands.set(client.wifi_band_ghz ?? 0, (bands.get(client.wifi_band_ghz ?? 0) ?? 0) + 1);
    const loaded = [...new Set((node.heard_radios ?? []).filter(radio => radio.loaded).map(radio => radio.band_ghz))].sort((x, y) => x - y);
    // A gateway or a router that declares its radios serves Wi-Fi like an access point: it is
    // named even while no client is known on it.
    const serves = node.node_type === "access_point" || clients.length > 0 || !!node.wifi_radios?.length
      || node.node_type === "router" && seenServing.has(node.node_id);
    return {node, serves, clients: clients.length, bands, loaded, depth: 0};
  };
  const lines = new Map(nodes.map(node => [node.node_id, read(node)]));
  const points = [...lines.values()].filter(line => line.serves);
  // What stands above an equipment, the nearest first. The tree holds no loop (see displayNodes);
  // a walk that met one would end all the same.
  const above = (node: TopologyNode) => {
    const found: TopologyNode[] = [], seen = new Set([node.node_id]);
    for (let next = byId.get(node.parent_id ?? ""); next && !seen.has(next.node_id); next = byId.get(next.parent_id ?? "")) {
      seen.add(next.node_id);
      found.push(next);
    }
    return found;
  };
  // Each access point: the head of its group, and the access point it comes under inside it.
  const groups = new Map<string, AccessPointGroup>(), under = new Map<string, AccessPointLine[]>(), alone: AccessPointLine[] = [];
  const group = (head: TopologyNode) => {
    const known = groups.get(head.node_id);
    if (known) return known;
    const made = {head: lines.get(head.node_id)!, behind: leadsAccessPoints(head) ? above(head).find(leadsAccessPoints) : undefined, lines: []};
    groups.set(head.node_id, made);
    return made;
  };
  for (const line of points) {
    if (leadsAccessPoints(line.node)) {
      group(line.node);
      continue;
    }
    const chain = above(line.node), router = chain.findIndex(leadsAccessPoints);
    const head = router < 0 ? chain[chain.length - 1] : chain[router];
    if (!head) {
      alone.push(line);
      continue;
    }
    group(head);
    const parent = chain.slice(0, chain.indexOf(head)).find(node => lines.get(node.node_id)!.serves) ?? head;
    under.set(parent.node_id, [...under.get(parent.node_id) ?? [], line]);
  }
  // An access point nothing stands above heads what hangs from it. One that is alone on the page
  // is shown as it is; among others, nothing says where it is plugged in.
  const lost: AccessPointLine[] = [];
  for (const line of alone) {
    if (groups.has(line.node.node_id) || alone.length === 1 && !groups.size) group(line.node);
    else lost.push(line);
  }
  const followed = new Set<string>();
  const follow = (id: string, depth: number): AccessPointLine[] => {
    if (followed.has(id)) return [];
    followed.add(id);
    return (under.get(id) ?? []).sort(order).flatMap(line => [{...line, depth}, ...follow(line.node.node_id, depth + 1)]);
  };
  for (const [id, found] of groups) found.lines = follow(id, 0);
  // The routers in the order of the tree: one behind another comes after it. The router a head
  // stands behind may have no group of its own: the next one above it counts then.
  const behind = new Map([...groups].map(([id, item]) => [id, above(item.head!.node).find(node => groups.has(node.node_id))?.node_id]));
  const heads = (id: string | undefined): AccessPointGroup[] => [...groups.values()]
    .filter(item => behind.get(item.head!.node.node_id) === id).sort((x, y) => order(x.head!, y.head!))
    .flatMap(item => [item, ...heads(item.head!.node.node_id)]);
  return [...heads(undefined), ...(lost.length ? [{lines: lost.sort(order)}] : [])];
}

/**
 * The lines a folded group keeps, in their order: those that need a look, the access points they
 * come under, then the first others. One more than the limit is shown, since the command that
 * would ask for it takes its place.
 */
function foldedLines(lines: AccessPointLine[], fold: PointFold): AccessPointLine[] {
  const limit = foldedPoints[fold];
  if (lines.length <= limit + 1) return lines;
  const kept = new Set<number>();
  lines.forEach((line, index) => {
    if (!pointIsDown(line.node) && !line.loaded.length && !line.node.uplink_lost_at) return;
    kept.add(index);
    for (let depth = line.depth, before = index - 1; depth > 0 && before >= 0; before--) if (lines[before].depth < depth) {
      kept.add(before);
      depth = lines[before].depth;
    }
  });
  for (let index = 0; index < lines.length && kept.size < limit; index++) kept.add(index);
  return lines.filter((_line, index) => kept.has(index));
}

/** How many lines above a line its connector starts: at the line it hangs from, else at the one before it at the same level. */
function connectorSpan(lines: AccessPointLine[], index: number): {span: number; first: boolean} {
  let before = index - 1;
  while (before >= 0 && lines[before].depth > lines[index].depth) before--;
  return {span: index - before, first: before < 0 || lines[before].depth < lines[index].depth};
}

interface AccessPointHandlers {
  inspect(id: string): void;
  /** The link of an equipment to what it hangs from, in words. */
  link(node: TopologyNode): string;
  /** Whether the bands are shown; a card may hide them. */
  bands: boolean;
  selected?: string;
  /** The groups shown whole, and what folds or unfolds one. */
  unfolded: ReadonlySet<string>;
  unfold(key: string, open: boolean): void;
}

/** The block of the access points: its title with the legend of its bars, then one frame per router. */
class AccessPointMap {
  constructor(private readonly locale: ReturnType<typeof topologyLocale>, private readonly handlers: AccessPointHandlers) {}

  /** The title of the block, with how many clients the access points serve and what the colours of the bars mean. */
  heading(title: string, groups: AccessPointGroup[]): HTMLElement {
    const head = document.createElement("div"), name = document.createElement("h3");
    head.className = "point-title";
    name.textContent = title;
    head.append(name);
    const lines = groups.flatMap(group => [...group.head ? [group.head] : [], ...group.lines]);
    if (!lines.some(line => line.serves)) return head;
    const total = document.createElement("small");
    total.textContent = this.clients(lines.reduce((sum, line) => sum + line.clients, 0));
    head.append(total);
    const bands = this.bandsOf(lines);
    if (bands.length) {
      const legend = document.createElement("p");
      legend.className = "point-legend";
      for (const band of bands) {
        const entry = document.createElement("span"), mark = document.createElement("i");
        mark.dataset.band = String(band);
        mark.setAttribute("aria-hidden", "true");
        entry.append(mark, this.band(band));
        legend.append(entry);
      }
      head.append(legend);
    }
    return head;
  }

  /** The frames, one per router. */
  draw(groups: AccessPointGroup[]): HTMLElement {
    const block = document.createElement("div"), all = groups.flatMap(group => [...group.head ? [group.head] : [], ...group.lines]);
    block.className = "overview-points";
    // One scale for every bar: the access point with the most clients fills its own.
    const most = Math.max(1, ...all.map(line => line.clients)), banded = this.bandsOf(all).length > 0;
    for (const group of groups) block.append(this.frame(group, groups.length > 1, most, banded));
    return block;
  }

  private frame(group: AccessPointGroup, several: boolean, most: number, banded: boolean): HTMLElement {
    const m = this.locale.messages, {head, lines} = group, key = head?.node.node_id ?? "";
    const frame = document.createElement("div");
    frame.className = "point-group";
    frame.setAttribute("role", "group");
    frame.setAttribute("aria-label", head?.node.name ?? m.unattached);
    if (head) frame.append(this.line(head, most, banded, group, several));
    else {
      const title = document.createElement("p"), name = document.createElement("span");
      title.className = "point-lost";
      name.textContent = m.unattached;
      title.append(shellIcon("mdi:help-circle-outline"), name);
      frame.append(title);
    }
    if (!lines.length) return frame;
    // As many columns as leave three access points or so in each; the width decides how many of them.
    frame.dataset.columns = String(Math.min(4, Math.ceil(lines.length / 3)));
    const open = this.handlers.unfolded.has(key), narrow = open ? lines : foldedLines(lines, "narrow"), wide = open ? lines : foldedLines(lines, "wide");
    const list = document.createElement("div");
    list.className = "point-list";
    list.setAttribute("role", "list");
    if (head) list.dataset.trunk = head.node.effective_status;
    for (const [columns, shown] of [[2, narrow], [3, wide], [4, wide]] as const) list.style.setProperty("--rows-" + columns, String(Math.ceil(shown.length / columns)));
    // What a narrow view shows, a wide one shows too.
    for (const [index, line] of wide.entries()) {
      const among = narrow.indexOf(line), large = connectorSpan(wide, index), small = among < 0 ? undefined : connectorSpan(narrow, among);
      // The list item holds the button: a button given the role of an item is no longer told as a button.
      const item = document.createElement("div");
      item.setAttribute("role", "listitem");
      if (!small) item.dataset.fold = "narrow";
      item.style.setProperty("--depth", String(Math.min(line.depth, deepestIndent)));
      for (const [name, at] of [["narrow", small ?? large], ["wide", large]] as const) {
        item.style.setProperty("--span-" + name, String(at.span));
        // Under the access point it hangs from, a connector starts below its mark; after another
        // one, it goes a little further up, past the bend of that one.
        item.style.setProperty("--start-" + name, at.first && line.depth ? "8px" : "-7px");
      }
      // Under nothing known, no connector is drawn.
      if (!head && !line.depth) item.dataset.loose = "";
      item.dataset.trunk = this.trunk(lines, line, head);
      if (line.node.link !== "wired" && line.node.link !== "unknown" && line.node.link) item.dataset.air = "";
      item.append(this.line(line, most, banded));
      list.append(item);
    }
    frame.append(list);
    const [narrowRest, wideRest] = (["narrow", "wide"] as const).map(fold => lines.length - foldedLines(lines, fold).length);
    if (narrowRest) {
      const more = document.createElement("button");
      more.type = "button";
      more.className = "overview-watch-more";
      more.dataset.kept = "points-" + key;
      // Where the wide view shows them all, the command is the narrow one's alone.
      if (!wideRest) more.dataset.only = "narrow";
      if (open) more.textContent = m.waiting_lines.less;
      else for (const [width, rest] of [["narrow", narrowRest], ["wide", wideRest]] as const) {
        if (!rest) continue;
        const text = document.createElement("span");
        text.dataset.only = width;
        text.textContent = this.counted(pluralForms(m.waiting_lines, "more"), rest);
        more.append(text);
      }
      more.setAttribute("aria-expanded", String(open));
      more.onclick = () => this.handlers.unfold(key, !open);
      frame.append(more);
    }
    return frame;
  }

  /** The state of what a connector comes from: one that hangs from an equipment that does not answer is drawn so. */
  private trunk(lines: AccessPointLine[], line: AccessPointLine, head: AccessPointLine | undefined): string {
    const index = lines.indexOf(line);
    let before = index - 1;
    while (before >= 0 && lines[before].depth >= line.depth) before--;
    return (before < 0 ? head : lines[before])?.node.effective_status ?? "unknown";
  }

  /** One access point, or the router that heads a frame: a button that opens its record. */
  private line(line: AccessPointLine, most: number, banded: boolean, group?: AccessPointGroup, several = false): HTMLElement {
    const m = this.locale.messages, language = this.locale.language, {node} = line, statuses: Record<string, string> = m.statuses;
    const button = document.createElement("button"), named = document.createElement("span"), name = document.createElement("span");
    button.type = "button";
    button.className = "overview-point";
    button.dataset.health = node.effective_status;
    button.dataset.liveNode = node.node_id;
    button.toggleAttribute("data-head", !!group);
    button.toggleAttribute("data-idle", !line.clients);
    if (node.node_id === this.handlers.selected) button.setAttribute("aria-current", "true");
    button.onclick = () => this.handlers.inspect(node.node_id);
    named.className = "point-named";
    name.className = "overview-point-name";
    writeName(name, node.name);
    if (group) named.append(equipmentIcon(node.node_type ?? "device", node.icon));
    named.append(name);
    const down = pointIsDown(node), status = statuses[node.effective_status] ?? m.unknown;
    const behind = group?.behind ? formatTopologyMessage(m.home.behind_router, language, {router: group.behind.name}) : "";
    // A link nobody knows says nothing. Where the state is not the usual one, it comes first.
    const link = node.link && node.link !== "unknown" || node.is_root ? this.handlers.link(node) : "";
    // One that goes on without its cable says it in the warning tone, in the place of its link.
    const cableless = node.effective_status === "online" && !!node.uplink_lost_at;
    const said = cableless ? "" : node.effective_status === "online" || down ? behind || link : status;
    if (said && !down) {
      const text = document.createElement("small");
      text.textContent = said;
      named.append(text);
    }
    const busy = line.loaded.map(band => bandText(language, band)), loaded = busy.length ? formatTopologyMessage(m.radios.loaded, language, {load: listText(language, busy)}) : "";
    if (loaded || cableless) {
      const words = document.createElement("em"), mark = shellIcon("mdi:alert-outline");
      words.textContent = cableless ? link : loaded;
      mark.classList.add("point-mark");
      named.dataset.loaded = "";
      named.append(words, mark);
    }
    button.append(named);
    const bands = [...line.bands].sort(([x], [y]) => (x || Infinity) - (y || Infinity)).map(([band, value]) => this.band(band) + " · " + value.toLocaleString(language));
    const total = several && group ? line.clients + group.lines.reduce((sum, item) => sum + item.clients, 0) : 0;
    if (down) {
      // What does not answer says so in the place of its clients, so that its name keeps its room.
      const text = document.createElement("small");
      text.className = "point-state";
      text.textContent = status;
      button.append(text);
    } else if (line.serves) {
      const count = document.createElement("span");
      count.className = "overview-point-count";
      count.textContent = line.clients.toLocaleString(language);
      button.append(this.bar(line, most, banded), count);
    } else if (total) {
      const text = document.createElement("small");
      text.className = "point-state";
      text.textContent = this.clients(total);
      button.append(text);
    }
    const detail = this.handlers.bands ? bands.join(", ") : "";
    // Said whole: what the line has no room for, and what its marks mean.
    button.title = [node.name, behind, link, loaded, detail].filter(Boolean).join(" · ");
    button.setAttribute("aria-label", [node.name, status, behind, link, line.serves ? this.clients(line.clients) : "", detail, loaded].filter(Boolean).join(" · "));
    return button;
  }

  /** The clients of an access point as a bar, one part per band; in one tone when no source reports a band. */
  private bar(line: AccessPointLine, most: number, banded: boolean): HTMLElement {
    const bar = document.createElement("span");
    bar.className = "point-bar";
    bar.setAttribute("aria-hidden", "true");
    const parts: [string, number][] = banded ? [...line.bands].sort(([x], [y]) => (x || Infinity) - (y || Infinity)).map(([band, value]) => [String(band), value]) : [["all", line.clients]];
    for (const [band, value] of parts) {
      if (!value) continue;
      const part = document.createElement("i");
      part.dataset.band = band;
      part.style.width = value / most * 100 + "%";
      bar.append(part);
    }
    return bar;
  }

  /** The bands to tell apart, those no source reports last; none when no source reports any. */
  private bandsOf(lines: AccessPointLine[]): number[] {
    const bands = [...new Set(lines.flatMap(line => [...line.bands.keys()]))];
    return this.handlers.bands && bands.some(Boolean) ? bands.sort((x, y) => (x || Infinity) - (y || Infinity)) : [];
  }

  private band(band: number): string {
    return band ? bandText(this.locale.language, band) : this.locale.messages.band_unknown;
  }

  private counted(forms: PluralForms, count: number): string {
    return formatTopologyMessage(pluralText(forms, this.locale.language, count), this.locale.language, {count});
  }

  private clients(count: number): string {
    return this.counted(pluralForms(this.locale.messages.home, "wifi_clients"), count);
  }
}
