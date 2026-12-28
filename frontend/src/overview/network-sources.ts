// The information sources: what each one is, the state the backend gives it, and the drawing
// that puts them on the first page, around Network Center.
//
// The groups follow what a source provides, never its name: who is connected, the addresses,
// the names and makers, the Internet access, the measurements, and the devices Home Assistant
// describes. A source that says who is connected and measures the Internet access is in both.
// The five questions Network Center asks by itself (the address sweep, reverse DNS and the
// identification probes) stand among the sources, each with the switch it has in Configuration.

type SourceState = "active" | "partial" | "failing" | "silent" | "off";
type SourceCapability = keyof TopologyMessages["source_capabilities"];

/** One source as the snapshot publishes it. */
interface SourceRow {
  key: string;
  name: string;
  native: boolean;
  provides: SourceCapability[];
  state: SourceState;
  reason?: string;
  // When a failure began, in seconds; how many of its connections fail, when it has several.
  since?: number;
  failing?: number;
  total?: number;
  // How many trackers of a silent source Home Assistant holds turned off.
  count?: number;
}
type SourceContribution = "present" | "address" | "tested" | "services" | "measured" | "described" | "maker" | "announced" | "internet";
/** What each source brings now, read when its detail is open: counts, by source. */
type SourceContributions = Map<string, Partial<Record<SourceContribution, number>>>;

type SourceGroupKey = "presence" | "addresses" | "names" | "internet" | "measures" | "records";
/** One source as the drawing and its detail show it. */
interface SourceItem {
  key: string;
  name: string;
  state: SourceState;
  row?: SourceRow;
  // A question Network Center asks by itself, turned by its own switch.
  control?: NetworkControlKey;
  // An agent, which has no switch here: its functions are turned in Configuration › Agents.
  agent?: AgentRow;
  // Why such a question brings nothing now, or what is wrong with an agent, in words.
  said?: string;
}
interface SourceGroup {
  key: SourceGroupKey;
  icon: string;
  items: SourceItem[];
}

// The groups, three on each side of the drawing, with their icon.
const sourceGroupIcons: [SourceGroupKey, string][] = [
  ["presence", "mdi:wifi"], ["addresses", "mdi:ip-network-outline"], ["names", "mdi:tag-outline"],
  ["internet", "mdi:web"], ["measures", "mdi:lightning-bolt-outline"], ["records", "mdi:home-assistant"],
];
const sourceContributions: SourceContribution[] = ["present", "internet", "address", "tested", "services", "measured", "announced", "maker", "described"];
// What fails comes first, then what says nothing, then what is turned off: never behind the count of the others.
const sourceStateOrder: SourceState[] = ["failing", "partial", "silent", "off", "active"];
/** The selection that opens the detail of the sources in the place of a record: all of them, or one group. */
const allSourcesSelection = "sources";
const sourceSelection = (group?: SourceGroupKey) => group ? allSourcesSelection + ":" + group : allSourcesSelection;
const selectsSources = (selection: string | undefined) =>
  selection === allSourcesSelection || !!selection?.startsWith(allSourcesSelection + ":");
/** Whether a selection is an equipment, rather than the Internet access or the sources. */
const selectsEquipment = (selection: string | undefined): selection is string =>
  !!selection && selection !== "wan" && !selectsSources(selection);

/** What names an agent among the sources, before its identifier. */
const agentSourcePrefix = "agent:";
/** Whether a source belongs to Configuration › Agents: an agent, or the Wi-Fi listeners. */
const isAgentSource = (key: string) => key === "wifi_listener" || key.startsWith(agentSourcePrefix);

const sourceFails = (state: SourceState) => state === "failing" || state === "partial";

/** The groups of a source, by what it provides; Home Assistant's own readings are told by their key. */
function sourceGroupKeys(row: SourceRow): SourceGroupKey[] {
  if (row.native) return [["mdns", "ssdp", "oui"].includes(row.key) ? "names" : "addresses"];
  const says = (...capabilities: string[]) => row.provides.some(capability => capabilities.includes(capability));
  const found: SourceGroupKey[] = [];
  if (says("listener", "tracker", "reachability", "services")) found.push("presence");
  if (says("wan")) found.push("internet");
  if (!found.length && says("power", "traffic")) found.push("measures");
  return found.length ? found : ["records"];
}

/** A question Network Center asks by itself, with what keeps it from asking, when something does. */
function askingSource(m: TopologyMessages, snapshot: Snapshot, control: NetworkControlKey): SourceItem | undefined {
  const on = snapshot.network_controls?.[control];
  if (on === undefined) return undefined;
  const a = m.addresses;
  const sweep = snapshot.address_sweep?.state;
  const probe = control.startsWith("probe_") ? snapshot.identity_probes?.[control.slice(6) as ProbeName] : undefined;
  const said = !on ? undefined
    : control === "address_sweep" ? ({too_large: a.sweep_too_large, no_network: a.sweep_no_network, unavailable: a.sweep_unavailable, isolated: a.sweep_isolated} as Record<string, string>)[sweep ?? ""]
    : control === "reverse_dns" ? (snapshot.reverse_dns?.state === "unavailable" ? a.reverse_unavailable : undefined)
    : probe?.state === "unavailable" ? (probe.reason === "library" ? a.probe_unavailable_library : a.probe_unavailable) : undefined;
  return {key: control, name: m.network_controls[control], state: !on ? "off" : said ? "silent" : "active", control, said};
}

/** Every source in its groups, what needs a look first; nothing before the backend has read them once. */
function sourceGroups(m: TopologyMessages, hass: TopologyHass | undefined, snapshot: Snapshot | undefined): SourceGroup[] {
  if (!snapshot?.sources) return [];
  const members = new Map<SourceGroupKey, SourceItem[]>(sourceGroupIcons.map(([key]) => [key, []]));
  for (const row of snapshot.sources) {
    const item: SourceItem = {key: row.key, row, state: row.state, name: networkSourceName(m, hass, row)};
    for (const key of sourceGroupKeys(row)) members.get(key)!.push(item);
  }
  const asked: [SourceGroupKey, NetworkControlKey][] = [["addresses", "address_sweep"], ["names", "reverse_dns"],
    ["names", "probe_mdns"], ["names", "probe_netbios"], ["names", "probe_snmp"]];
  for (const [key, control] of asked) {
    const item = askingSource(m, snapshot, control);
    if (item) members.get(key)!.push(item);
  }
  // Each agent stands among those that say who is connected, by its own name.
  for (const agent of snapshot.agents ?? []) members.get("presence")!.push({key: agentSourcePrefix + agent.id, name: agent.name, agent,
    state: agent.online ? "active" : "failing", ...(agent.online ? {} : {said: agentAwayText(m, hass?.language ?? "en", agent)})});
  const order = (x: SourceItem, y: SourceItem) => sourceStateOrder.indexOf(x.state) - sourceStateOrder.indexOf(y.state)
    || x.name.localeCompare(y.name, hass?.language);
  return sourceGroupIcons.map(([key, icon]) => ({key, icon, items: members.get(key)!.sort(order)})).filter(group => group.items.length);
}

/** How many sources are in each state, a source of two groups being counted once. */
function sourceCounts(groups: SourceGroup[]): {active: number; failing: number; silent: number; off: number; total: number} {
  const items = [...new Map(groups.flatMap(group => group.items).map(item => [item.key, item])).values()];
  const count = (test: (state: SourceState) => boolean) => items.filter(item => test(item.state)).length;
  return {active: count(state => state === "active"), failing: count(sourceFails), silent: count(state => state === "silent"),
    off: count(state => state === "off"), total: items.length};
}

/** The sources that fail, each once with the first group it stands in, in the order of the drawing. */
function failingSources(groups: SourceGroup[]): {item: SourceItem; group: SourceGroupKey}[] {
  const found = new Map<string, {item: SourceItem; group: SourceGroupKey}>();
  for (const {key, items} of groups) for (const item of items) if (sourceFails(item.state) && !found.has(item.key)) found.set(item.key, {item, group: key});
  return [...found.values()];
}

/** The equipment a failing source leaves without news. */
const sourceVictims = (nodes: TopologyNode[], key: string) => nodes.filter(node => node.silent?.source === key);

/** What a source says of itself when it is not simply active: why it fails, says nothing or is off. */
function sourceTrouble(m: TopologyMessages, language: string, item: SourceItem): string {
  const words = m.source_map, row = item.row;
  if (item.state === "off") return words.turned_off;
  if (item.said) return item.said;
  if (!row) return "";
  const age = row.since == null ? "" : agoText(language, row.since, true);
  const counted = (forms: PluralForms, count: number, values = {}) => formatTopologyMessage(pluralText(forms, language, count), language, {count, ...values});
  if (sourceFails(row.state)) {
    if (row.state === "partial") return counted(pluralForms(words, "partial"), row.failing ?? 1, {total: row.total ?? 1, age});
    const text = row.reason === "setup" ? words.setup : row.reason === "sign_in" ? words.sign_in : row.reason === "listener" ? words.listener : words.unavailable;
    return formatTopologyMessage(text, language, {age});
  }
  if (row.state === "silent") return row.reason === "trackers_off" ? counted(pluralForms(words, "trackers_off"), row.count ?? 0)
    : row.reason === "not_loaded" ? words.not_loaded : words.unused;
  return row.reason === "device_away" ? words.device_away : "";
}

/** What a source brings: its counts once they were read, else what it can say, in words. */
function sourceBrings(m: TopologyMessages, language: string, item: SourceItem, brings: SourceContributions | undefined): string {
  if (item.control) return m.network_control_hints[item.control];
  const counts = brings?.get(item.key) ?? {};
  const told = sourceContributions.filter(key => counts[key]).map(key =>
    formatTopologyMessage(pluralText(pluralForms(m.source_map, key), language, counts[key]!), language, {count: counts[key]!}));
  return (told.length ? told : (item.row?.provides ?? []).map(key => m.source_capabilities[key])).join(" · ");
}

/** The mark of a state: a shape as well as a colour. */
function sourceMark(state: SourceState): HTMLElement {
  const mark = document.createElement("i");
  mark.className = "source-mark";
  mark.dataset.state = state === "partial" ? "failing" : state;
  mark.setAttribute("aria-hidden", "true");
  return mark;
}

/** The counts of the sources, each with its mark: a state nobody is in is left out, the active ones apart. */
function sourceLegend(m: TopologyMessages, language: string, groups: SourceGroup[]): HTMLElement {
  const legend = document.createElement("p"), counts = sourceCounts(groups);
  legend.className = "source-legend";
  for (const state of ["active", "failing", "silent", "off"] as const) {
    if (!counts[state] && state !== "active") continue;
    const entry = document.createElement("span");
    entry.append(sourceMark(state), formatTopologyMessage(pluralText(pluralForms(m.source_map, state), language, counts[state]), language, {count: counts[state]}));
    legend.append(entry);
  }
  return legend;
}

/** The drawing of the sources: the six groups around Network Center, each opening its detail. */
class SourceMap {
  private sizing?: ResizeObserver;

  /** One draw makes one drawing: the one before is no longer watched. */
  draw(m: TopologyMessages, language: string, groups: SourceGroup[], selected: string | undefined, open: (selection: string) => void): HTMLElement {
    this.sizing?.disconnect();
    const words = m.source_map;
    const block = document.createElement("section"), head = document.createElement("div"), title = document.createElement("h3");
    block.className = "overview-block overview-sources";
    head.className = "source-head";
    title.textContent = words.title;
    title.id = "overview-sources-title";
    block.setAttribute("aria-labelledby", title.id);
    // Where the drawing has no room, one line says the counts and opens the same detail.
    const details = document.createElement("button");
    details.type = "button";
    details.className = "source-open";
    details.textContent = words.open;
    details.dataset.liveNode = allSourcesSelection;
    details.onclick = () => open(allSourcesSelection);
    head.append(title, sourceLegend(m, language, groups), details);
    const map = document.createElement("div");
    map.className = "source-map";
    const sides: [SourceGroup[], HTMLElement][] = [];
    const half = Math.ceil(groups.length / 2);
    for (const [index, side] of [groups.slice(0, half), groups.slice(half)].entries()) {
      const column = document.createElement("div");
      column.className = "source-side";
      column.dataset.side = index ? "end" : "start";
      column.append(...side.map(group => this.card(m, language, group, selected, open)));
      sides.push([side, column]);
    }
    const hub = document.createElement("div"), ring = document.createElement("span"), name = document.createElement("strong");
    hub.className = "source-hub";
    ring.className = "source-ring";
    ring.append(equipmentIcon("device", "mdi:lan"));
    name.textContent = words.hub;
    hub.append(ring, name);
    hub.setAttribute("aria-hidden", "true");
    map.append(sides[0][1], this.wires(sides[0][0], false), hub, this.wires(sides[1][0], true), sides[1][1]);
    block.append(head, map);
    // The names that have no room are counted, again each time the drawing changes width.
    const fit = () => { for (const row of map.querySelectorAll<HTMLElement>(".source-names")) this.countHidden(row, language); };
    this.sizing = new ResizeObserver(fit);
    this.sizing.observe(map);
    return block;
  }

  private card(m: TopologyMessages, language: string, group: SourceGroup, selected: string | undefined, open: (selection: string) => void): HTMLElement {
    const words = m.source_map, card = document.createElement("button");
    card.type = "button";
    card.className = "source-group";
    card.dataset.liveNode = sourceSelection(group.key);
    card.toggleAttribute("data-alert", group.items.some(item => sourceFails(item.state)));
    if (selected === sourceSelection(group.key)) card.setAttribute("aria-current", "true");
    const title = document.createElement("span"), label = document.createElement("span"), share = document.createElement("span");
    title.className = "source-title";
    label.textContent = words.groups[group.key];
    share.className = "source-share";
    const active = group.items.filter(item => item.state === "active").length;
    share.textContent = formatTopologyMessage(words.share, language, {count: active, total: group.items.length});
    title.append(equipmentIcon("device", group.icon), label, share);
    const line = document.createElement("span"), names = document.createElement("span"), more = document.createElement("span");
    line.className = "source-line";
    names.className = "source-names";
    more.className = "source-more";
    for (const item of group.items) {
      const name = document.createElement("span");
      name.dataset.state = item.state === "partial" ? "failing" : item.state;
      name.append(sourceMark(item.state), item.name);
      names.append(name);
    }
    line.append(names, more);
    card.append(title, line);
    // Said whole: what the line has no room for, and what each mark means.
    const troubled = group.items.filter(item => item.state !== "active").map(item => item.name + " – " + sourceTrouble(m, language, item));
    card.setAttribute("aria-label", [label.textContent, formatTopologyMessage(words.share, language, {count: active, total: group.items.length}),
      ...troubled].join(" · "));
    card.onclick = () => open(sourceSelection(group.key));
    return card;
  }

  /** The links of one side: from the middle of each card to the ring, in the colour of what fails or is off. */
  private wires(groups: SourceGroup[], end: boolean): SVGSVGElement {
    const space = "http://www.w3.org/2000/svg", drawing = document.createElementNS(space, "svg");
    drawing.setAttribute("class", "source-wires");
    drawing.setAttribute("viewBox", "0 0 100 100");
    drawing.setAttribute("preserveAspectRatio", "none");
    drawing.setAttribute("aria-hidden", "true");
    for (const [index, group] of groups.entries()) {
      const from = (index + .5) * 100 / groups.length, to = 50 + (index - (groups.length - 1) / 2) * 8;
      const path = document.createElementNS(space, "path");
      path.setAttribute("d", end ? `M 100 ${from} C 50 ${from} 50 ${to} 0 ${to}` : `M 0 ${from} C 50 ${from} 50 ${to} 100 ${to}`);
      // Where the link leaves its card, a dot: a point drawn by its round end keeps its shape at any size.
      const knot = document.createElementNS(space, "path");
      knot.setAttribute("d", `M ${end ? 100 : 0} ${from} h 0`);
      knot.dataset.knot = "";
      path.dataset.state = knot.dataset.state = group.items.some(item => sourceFails(item.state)) ? "failing"
        : group.items.every(item => item.state === "off") ? "off" : "active";
      drawing.append(path, knot);
    }
    return drawing;
  }

  /** The names that wrapped out of the one line shown, counted beside it. The count takes room too: it is read again until it holds. */
  private countHidden(names: HTMLElement, language: string) {
    const items = Array.from(names.children) as HTMLElement[], more = names.nextElementSibling!;
    let told = 0;
    more.textContent = "";
    for (let hidden = 0; ; told = hidden) {
      hidden = items.filter(item => item.offsetTop > items[0].offsetTop).length;
      if (hidden <= told) return;
      more.textContent = "+ " + hidden.toLocaleString(language);
    }
  }
}
