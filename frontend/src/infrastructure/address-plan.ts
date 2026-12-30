/**
 * The address plan of each network, shown in the Infrastructure tab beside the backbone.
 *
 * The administrator declares the range a router's DHCP server hands out (which may be the
 * whole network), optional static ranges, and how each equipment gets its address; where the
 * integration of a router gives the addresses it keeps, that list says which ones are reserved.
 * The occupancy comes from the address readings. The plan draws one cell per address, counts
 * what is in use, and lists what these contradict. It is read-only for the network: nothing is
 * written to a router.
 */
type AddressKind = "router" | "reserved" | "static" | "dynamic" | "unreserved" | "unknown" | "ignored";
interface AddressPlan {
  node_id: string; network: string; first: string; size: number; grid: boolean;
  dhcp_range: [string, string] | null; static_ranges: [string, string][]; all_dhcp: boolean;
  counts: {occupied: number; free: number} & Partial<Record<AddressKind, number>>;
  addresses: {ip: string; kind: AddressKind; node_id?: string; name?: string}[];
  // Where the integration of the router gives them: the addresses it keeps that nobody uses, and what
  // is said of its list, with the time it was last read once it no longer is.
  kept?: {ip: string; node_id?: string; name?: string}[];
  reservations?: {source: string; count: number; matched: number; at?: number};
  findings: {
    unreserved?: string[]; static_in_dhcp?: string[]; outside?: string[];
    changed?: {node_id: string; at: number; before: string; after: string}[];
    unknown?: {ip: string; name: string; in_static?: boolean}[];
    shared?: {ip: string; node_ids: string[]}[];
    reserved_elsewhere?: {node_id: string; reserved: string}[]; reservation_missing?: string[];
    reservation_unknown?: {ip: string; mac: string; name?: string}[];
  };
}
type PlanCount = "occupied" | "free" | "reserved" | "static" | "dynamic" | "unreserved" | "unknown" | "ignored";
interface AddressPlanHandlers {
  inspect(id: string): void;
  // The name of the integration that reads the reservations of a router.
  source(key: string): string;
  selected?: string;
  // Absent where the reader cannot change the configuration.
  openRanges?(nodeId: string): void;
  declareReserved?(nodeIds: string[]): void;
  acknowledgeFixed?(nodeIds: string[]): void;
}
/** How many addresses one sweep may ask: beyond it, declared ranges bound the sweep. */
const SWEEP_LIMIT = 510;
/** An equipment whose own state says it does not answer: its address is the last one known. */
const planSilent = (node: TopologyNode | undefined) => !!node
  && ["offline", "unreachable", "powered_off", "sleeping"].includes(node.own_status ?? node.effective_status ?? "");
/** The equipment on a network whose router gives its reservations: they are read there, not declared. */
const readAssignments = (plans: AddressPlan[] | null | undefined) => new Set((plans ?? []).filter(plan => plan.reservations)
  .flatMap(plan => plan.addresses.flatMap(item => item.node_id && item.kind !== "router" ? [item.node_id] : [])));
/** What the plans contradict, counted for the To do card: devices nobody knows have their own, and a reservation for nobody asks for nothing. */
const planPoints = (plans: AddressPlan[] | null | undefined) => (plans ?? []).reduce((total, plan) => total
  + (plan.findings.unreserved?.length ?? 0) + (plan.findings.changed?.length ?? 0) + (plan.findings.static_in_dhcp?.length ?? 0)
  + (plan.findings.outside?.length ?? 0) + (plan.findings.shared?.length ?? 0)
  + (plan.findings.reserved_elsewhere?.length ?? 0) + (plan.findings.reservation_missing?.length ?? 0), 0);

const addressNumber = (address: string) => address.split(".").reduce((total, part) => total * 256 + Number(part), 0);
const addressText = (value: number) => [value >>> 24, (value >>> 16) & 255, (value >>> 8) & 255, value & 255].join(".");
const privateAddress = (address: string) => {
  const parts = address.trim().split(".");
  if (parts.length !== 4 || !parts.every(part => /^\d{1,3}$/.test(part) && Number(part) <= 255)) return false;
  const [a, b] = parts.map(Number);
  return a === 10 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168);
};

/** The addresses nobody uses and nobody keeps: the plan counts those its router keeps among the free ones. */
const freeAddresses = (plan: AddressPlan) => Math.max(plan.counts.free - (plan.kept?.length ?? 0), 0);
/** The addresses of a plan in order: those in use, and those its router keeps while nobody uses them. */
const planCells = (plan: AddressPlan): {ip: string; kind: AddressKind | "kept"; node_id?: string; name?: string}[] =>
  [...plan.addresses, ...(plan.kept ?? []).map(item => ({...item, kind: "kept" as const}))].sort((x, y) => addressNumber(x.ip) - addressNumber(y.ip));

/** The words and small builders the plan and its findings share. */
function planTools(nodes: TopologyNode[], locale: ReturnType<typeof topologyLocale>, handlers: AddressPlanHandlers) {
  const words = locale.messages.plan, language = locale.language;
  const format = (text: string, values: Record<string, string | number>) => formatTopologyMessage(text, language, values);
  const plural = (forms: PluralForms, count: number) => format(pluralText(forms, language, count), {count});
  const byId = new Map(nodes.map(node => [node.node_id, node]));
  const button = (label: string, kind: string, onClick: () => void) => {
    const control = document.createElement("button");
    control.type = "button";
    control.className = "nc-button";
    control.dataset.kind = kind;
    control.textContent = label;
    control.onclick = onClick;
    return control;
  };
  const link = (id: string) => {
    const name = document.createElement("button");
    name.type = "button";
    name.className = "nc-link";
    name.textContent = byId.get(id)?.name ?? id;
    name.onclick = () => handlers.inspect(id);
    return name;
  };
  const equipment = (id: string, detail: string) => {
    const item = document.createElement("li");
    const note = document.createElement("small");
    note.textContent = detail;
    item.append(link(id), note);
    return item;
  };
  return {words, language, format, plural, byId, button, link, equipment};
}

/** What the declarations of one plan contradict, as cards; nothing when they contradict nothing. */
function planFindingCards(plan: AddressPlan, nodes: TopologyNode[], locale: ReturnType<typeof topologyLocale>, handlers: AddressPlanHandlers) {
  const {words, language, format, plural, byId, button, link, equipment} = planTools(nodes, locale, handlers);
  const finding = (tone: string, title: string, text: string, items: HTMLElement[], action?: HTMLElement) => {
    const card = document.createElement("section");
    card.className = "plan-finding";
    card.dataset.tone = tone;
    const head = document.createElement("h4");
    const count = document.createElement("span");
    count.className = "plan-count";
    count.textContent = items.length.toLocaleString(language);
    head.append(count, title);
    const body = document.createElement("p");
    body.textContent = text;
    const list = document.createElement("ul");
    list.append(...items);
    card.append(head, body, list);
    if (action) card.append(action);
    return card;
  };
  const found = plan.findings;
  const ipOf = (id: string) => byId.get(id)?.ip ?? "";
  const findings = document.createElement("div");
  findings.className = "plan-findings";
  if (found.reserved_elsewhere?.length) {
    findings.append(finding("warning", words.f_elsewhere_title, words.f_elsewhere_text, found.reserved_elsewhere.map(item =>
      equipment(item.node_id, format(words.f_elsewhere_line, {ip: ipOf(item.node_id), reserved: item.reserved})))));
  }
  if (found.reservation_missing?.length) {
    findings.append(finding("warning", words.f_missing_title, words.f_missing_text, found.reservation_missing.map(id => equipment(id, ipOf(id)))));
  }
  if (found.unreserved?.length) {
    // Where the reservations are read, reserving on the router is all there is to do.
    findings.append(finding("warning", words.f_unreserved_title, plan.reservations ? words.f_unreserved_read : words.f_unreserved_text,
      found.unreserved.map(id => equipment(id, ipOf(id))),
      handlers.declareReserved && !plan.reservations ? button(plural(pluralForms(words, "f_unreserved_action"), found.unreserved.length),
        "secondary", () => handlers.declareReserved!(found.unreserved!)) : undefined));
  }
  if (found.changed?.length) {
    findings.append(finding("warning", words.f_changed_title, words.f_changed_text,
      found.changed.map(change => equipment(change.node_id, change.before + " → " + change.after)),
      handlers.acknowledgeFixed ? button(words.f_changed_ack, "quiet", () => handlers.acknowledgeFixed!(found.changed!.map(change => change.node_id))) : undefined));
  }
  if (found.shared?.length) {
    findings.append(finding("warning", words.f_shared_title, words.f_shared_text, found.shared.map(clash => {
      const item = document.createElement("li");
      const holders = document.createElement("span");
      holders.className = "plan-holders";
      holders.append(...clash.node_ids.map(link));
      const note = document.createElement("small");
      note.textContent = clash.ip;
      item.append(holders, note);
      return item;
    })));
  }
  if (found.static_in_dhcp?.length) {
    findings.append(finding("warning", words.f_static_title, words.f_static_text, found.static_in_dhcp.map(id => equipment(id, ipOf(id)))));
  }
  if (found.outside?.length) {
    findings.append(finding("warning", words.f_outside_title, words.f_outside_text, found.outside.map(id => equipment(id, ipOf(id)))));
  }
  // A device without a record: its address, and what is known of it.
  const stranger = (ip: string, detail: string) => {
    const item = document.createElement("li"), address = document.createElement("span"), note = document.createElement("small");
    address.textContent = ip;
    note.textContent = detail;
    item.append(address, note);
    return item;
  };
  if (found.reservation_unknown?.length) {
    findings.append(finding("plain", words.f_orphan_title, words.f_orphan_text,
      found.reservation_unknown.map(item => stranger(item.ip, [item.name, item.mac.toUpperCase()].filter(Boolean).join(" · ")))));
  }
  if (found.unknown?.length) {
    findings.append(finding("plain", words.f_unknown_title, words.f_unknown_text, found.unknown.map(device =>
      stranger(device.ip, [device.name || words.unknown_name, device.in_static ? words.in_static : ""].filter(Boolean).join(" · ")))));
  }
  return findings.childElementCount ? findings : undefined;
}

/** The plans of the snapshot, drawn into the Infrastructure page under its mode switch; null before the first address reading. */
function drawAddressPlans(page: HTMLElement, plans: AddressPlan[] | null, nodes: TopologyNode[], locale: ReturnType<typeof topologyLocale>,
                          handlers: AddressPlanHandlers) {
  const {words, language, format, plural, byId, button, equipment} = planTools(nodes, locale, handlers);
  // What a count is a count of, in the singular or the plural.
  const count = (kind: PlanCount, value: number) => plural(pluralForms(words, `fig_${kind}`), value);
  const intro = document.createElement("p");
  intro.className = "plan-intro";
  intro.textContent = plans === null ? words.waiting : plans.length ? words.intro : words.none;
  page.append(intro);

  for (const plan of plans ?? []) {
    const owner = byId.get(plan.node_id);
    const card = document.createElement("article");
    card.className = "plan-card";
    card.dataset.planNode = plan.node_id;
    const head = document.createElement("div");
    head.className = "plan-head";
    const title = document.createElement("h4");
    title.textContent = format(words.network_of, {name: owner?.name ?? plan.node_id});
    const network = document.createElement("span");
    network.className = "plan-network";
    network.textContent = plan.network;
    head.append(title, network);
    if (plan.all_dhcp) {
      const chip = document.createElement("span");
      chip.className = "plan-chip";
      chip.textContent = words.all_dhcp;
      head.append(chip);
    }
    const ranged = !!plan.dhcp_range || plan.static_ranges.length > 0;
    if (handlers.openRanges) {
      const edit = button(ranged ? words.edit_ranges : words.declare_ranges, "secondary", () => handlers.openRanges!(plan.node_id));
      edit.setAttribute("aria-haspopup", "dialog");
      head.append(edit);
    }
    card.append(head);

    // The declared ranges, each with what it holds.
    const cells = planCells(plan);
    const kindAt = new Map(cells.map(item => [addressNumber(item.ip), item]));
    const within = (items: {ip: string}[], first: string, last: string) => items.filter(item =>
      addressNumber(item.ip) >= addressNumber(first) && addressNumber(item.ip) <= addressNumber(last)).length;
    const ranges = document.createElement("ul");
    ranges.className = "plan-ranges";
    const range = (label: string, [first, last]: [string, string], kind: string) => {
      const item = document.createElement("li");
      item.dataset.range = kind;
      const name = document.createElement("strong");
      name.textContent = label;
      const span = document.createElement("span");
      const size = addressNumber(last) - addressNumber(first) + 1;
      const used = within(plan.addresses, first, last);
      // In the DHCP range, the addresses the router keeps for one equipment are told apart.
      const reserved = kind === "dhcp" ? within(plan.addresses.filter(entry => entry.kind === "reserved"), first, last) : 0;
      span.textContent = [format(words.span, {first, last}), plural(pluralForms(words, "addresses"), size),
        used.toLocaleString(language) + " " + count("occupied", used),
        ...(reserved ? [plural(pluralForms(words, "of_reserved"), reserved)] : []),
        count("free", size - used - within(plan.kept ?? [], first, last))].join(" · ");
      item.append(name, span);
      ranges.append(item);
    };
    if (plan.dhcp_range) range(words.dhcp_range, plan.dhcp_range, "dhcp");
    for (const span of plan.static_ranges) range(words.static_range, span, "static");
    const spans = [...(plan.dhcp_range ? [plan.dhcp_range] : []), ...plan.static_ranges];
    const beyond = ranged ? plan.addresses.filter(entry => entry.kind !== "router" && !spans.some(([first, last]) =>
      addressNumber(entry.ip) >= addressNumber(first) && addressNumber(entry.ip) <= addressNumber(last))).length : 0;
    if (beyond) {
      // Addresses in use that no declared range covers: the line the ranges leave out.
      const item = document.createElement("li");
      item.dataset.range = "outside";
      const name = document.createElement("strong");
      name.textContent = words.outside_ranges;
      const span = document.createElement("span");
      span.textContent = beyond.toLocaleString(language) + " " + count("occupied", beyond);
      item.append(name, span);
      ranges.append(item);
    }
    const listed = plan.reservations;
    if (listed) {
      // Where the reservations come from: the integration that reads them, and when it last did once it no longer does.
      const item = document.createElement("li"), name = document.createElement("strong"), said = document.createElement("span");
      const source = handlers.source(listed.source);
      item.dataset.range = "reservations";
      name.textContent = words.reservations;
      said.textContent = [format(words.reservations_count, {count: listed.count}),
        listed.at == null ? format(words.reservations_read, {source})
          : format(words.reservations_last, {source, when: formatTopologyNearMoment(language, listed.at * 1000, locale.messages.addresses.moment_at)}),
        ...(listed.count ? [plural(pluralForms(words, "reservations_matched"), listed.matched)] : [])].join(" · ");
      item.append(name, said);
      ranges.append(item);
    }
    if (!ranged) {
      const none = document.createElement("p");
      none.className = "plan-note";
      none.textContent = words.no_ranges;
      card.append(none);
    }
    if (ranges.childElementCount) card.append(ranges);

    // The counts, each with its tone.
    const figures = document.createElement("dl");
    figures.className = "plan-figures";
    const figure = (value: number, kind: PlanCount, tone = "", suffix = "") => {
      const label = count(kind, value) + suffix;
      const item = document.createElement("div");
      if (tone) item.dataset.tone = tone;
      const number = document.createElement("dt");
      number.textContent = value.toLocaleString(language);
      const text = document.createElement("dd");
      text.textContent = label;
      item.append(number, text);
      figures.append(item);
    };
    const counts = plan.counts;
    // An address stays counted for the equipment that held it last: those that do not answer now are told.
    const silent = plan.addresses.filter(entry => entry.node_id && planSilent(byId.get(entry.node_id))).length;
    figure(counts.occupied, "occupied", "", " · " + count("free", freeAddresses(plan))
      + (silent ? " · " + plural(pluralForms(words, "silent"), silent) : ""));
    if (counts.reserved) figure(counts.reserved, "reserved");
    if (counts.static) figure(counts.static, "static");
    if (counts.dynamic) figure(counts.dynamic, "dynamic");
    if (counts.unreserved) figure(counts.unreserved, "unreserved", "warning");
    if (counts.unknown) figure(counts.unknown, "unknown", "notice");
    if (counts.ignored) figure(counts.ignored, "ignored");
    card.append(figures);

    const kindLabels: Record<AddressKind | "kept" | "free", string> = {router: words.kind_router, reserved: words.kind_reserved, kept: words.kind_kept, static: words.kind_static,
      dynamic: words.kind_dynamic, unreserved: words.kind_unreserved, unknown: words.kind_unknown, ignored: words.kind_ignored, free: words.kind_free};
    const nameOf = (item: {node_id?: string; name?: string}) => item.node_id ? byId.get(item.node_id)?.name ?? "" : item.name || words.unknown_name;
    // Whether the equipment that holds an address does not answer. One kept for it says nothing of the sort.
    const quiet = (item: typeof cells[number] | undefined) => item?.kind !== "kept" && planSilent(item?.node_id ? byId.get(item.node_id) : undefined);
    // The addresses in use or kept as a list: the only form of a network too large for a grid,
    // and the form a narrow card shows in place of cells too small to press.
    const list = document.createElement("ul");
    list.className = "plan-list";
    for (const item of cells) {
      const node = item.node_id ? byId.get(item.node_id) : undefined;
      const detail = [item.ip, kindLabels[item.kind], ...(quiet(item) ? [words.cell_silent] : [])].join(" · ");
      const line = node ? equipment(node.node_id, detail) : document.createElement("li");
      if (!node) {
        // A device without a record, or a record the tree no longer shows: a name that opens nothing.
        const name = document.createElement("span");
        name.textContent = nameOf(item) || words.unknown_name;
        const note = document.createElement("small");
        note.textContent = detail;
        line.append(name, note);
      }
      const mark = document.createElement("span");
      mark.className = "plan-cell";
      mark.dataset.kind = item.kind;
      if (quiet(item)) mark.dataset.silent = "";
      line.prepend(mark);
      list.append(line);
    }
    if (plan.grid) {
      // One cell per address: a button for an address a record holds, a plain cell otherwise.
      const grid = document.createElement("div");
      grid.className = "plan-grid";
      grid.setAttribute("role", "group");
      grid.setAttribute("aria-label", words.grid_label);
      const first = addressNumber(plan.first);
      const inRange = (value: number, [low, high]: [string, string]) => value >= addressNumber(low) && value <= addressNumber(high);
      const stops: HTMLButtonElement[] = [];
      for (let offset = 0; offset < plan.size; offset++) {
        const value = first + offset, item = kindAt.get(value);
        const node = item?.node_id ? byId.get(item.node_id) : undefined;
        const cell = document.createElement(node ? "button" : "span");
        cell.className = "plan-cell";
        cell.dataset.kind = item?.kind ?? "free";
        if (quiet(item)) cell.dataset.silent = "";
        if (plan.dhcp_range && inRange(value, plan.dhcp_range)) cell.dataset.range = "dhcp";
        else if (plan.static_ranges.some(span => inRange(value, span))) cell.dataset.range = "static";
        const label = [addressText(value), item ? nameOf(item) : "", kindLabels[item?.kind ?? "free"],
          ...(quiet(item) ? [words.cell_silent] : [])].filter(Boolean).join(" · ");
        cell.title = label;
        if (node) {
          const control = cell as HTMLButtonElement;
          control.type = "button";
          control.setAttribute("aria-label", label);
          if (node.node_id === handlers.selected && item?.kind !== "kept") control.setAttribute("aria-current", "true");
          control.onclick = () => handlers.inspect(node.node_id);
          stops.push(control);
        }
        grid.append(cell);
      }
      // One stop in the tab order for the whole grid: the arrow keys, Home and End move between its equipment.
      const current = stops.find(stop => stop.hasAttribute("aria-current")) ?? stops[0];
      for (const stop of stops) stop.tabIndex = stop === current ? 0 : -1;
      grid.onkeydown = event => {
        const at = stops.indexOf(event.target as HTMLButtonElement);
        const to = at < 0 ? -1 : event.key === "ArrowRight" || event.key === "ArrowDown" ? Math.min(at + 1, stops.length - 1)
          : event.key === "ArrowLeft" || event.key === "ArrowUp" ? Math.max(at - 1, 0)
          : event.key === "Home" ? 0 : event.key === "End" ? stops.length - 1 : -1;
        if (to < 0) return;
        event.preventDefault();
        for (const stop of stops) stop.tabIndex = -1;
        stops[to].tabIndex = 0;
        stops[to].focus();
      };
      list.dataset.narrow = "";
      card.append(grid, list);
    } else {
      const large = document.createElement("p");
      large.className = "plan-note";
      large.textContent = format(words.too_large, {size: plan.size});
      card.append(large, list);
    }
    const legend = document.createElement("ul");
    legend.className = "plan-legend";
    const shown = new Set<string>(cells.map(item => item.kind));
    for (const kind of ["router", "reserved", "kept", "static", "dynamic", "unreserved", "unknown", "ignored", "free"] as const) {
      if (kind !== "free" && !shown.has(kind)) continue;
      const item = document.createElement("li");
      const mark = document.createElement("span");
      mark.className = "plan-cell";
      mark.dataset.kind = kind;
      item.append(mark, kindLabels[kind]);
      legend.append(item);
    }
    if (silent) {
      const item = document.createElement("li");
      const mark = document.createElement("span");
      mark.className = "plan-cell";
      mark.dataset.kind = "dynamic";
      mark.dataset.silent = "";
      item.append(mark, words.legend_silent);
      legend.append(item);
    }
    card.append(legend);

    // What the declarations contradict.
    const findings = planFindingCards(plan, nodes, locale, handlers);
    if (findings) card.append(findings);
    page.append(card);
  }
}

/** What keeps the ranges from being saved: the first problem found, as a message key, or nothing. */
function rangeProblem(ranges: [string, string][], network: string): "err_half" | "err_address" | "err_order" | "err_overlap" | "err_outside" | "" {
  const filled = ranges.filter(([first, last]) => first.trim() || last.trim());
  if (filled.some(([first, last]) => !first.trim() || !last.trim())) return "err_half";
  if (filled.some(span => !span.every(privateAddress))) return "err_address";
  const spans = filled.map(([first, last]) => [addressNumber(first.trim()), addressNumber(last.trim())]).sort((a, b) => a[0] - b[0]);
  if (spans.some(([first, last]) => first > last)) return "err_order";
  if (spans.some((span, index) => index > 0 && span[0] <= spans[index - 1][1])) return "err_overlap";
  const [base, prefix] = network.split("/");
  const low = addressNumber(base), high = low + 2 ** (32 - Number(prefix)) - 1;
  if (spans.some(([first, last]) => first < low || last > high)) return "err_outside";
  return "";
}

/** The window that declares the ranges of one network. Nothing is written before Save. */
function showRangeWindow(root: ShadowRoot, hass: TopologyHass, snapshot: Snapshot, locale: ReturnType<typeof topologyLocale>,
                         nodeId: string, saved?: () => void) {
  const plan = (snapshot.address_plans ?? []).find(item => item.node_id === nodeId);
  const node = snapshot.nodes.find(item => item.node_id === nodeId);
  if (!plan || !node) return;
  const m = locale.messages, words = m.plan, language = locale.language;
  const previous = {dhcp_range: plan.dhcp_range, static_ranges: plan.static_ranges};
  const dhcp: [string, string] = plan.dhcp_range ? [...plan.dhcp_range] : ["", ""];
  const statics: [string, string][] = plan.static_ranges.map(span => [...span] as [string, string]);
  const state = () => JSON.stringify([dhcp, statics]);
  const declaration = new DeclarationWindow("nc-range-window",
    {icon: "mdi:ip-network-outline", title: words.ranges_title, eyebrow: node.name + " · " + plan.network}, m, state);
  const shell = declaration.shell;
  const input = (label: string, span: [string, string], index: 0 | 1) => {
    const line = document.createElement("label");
    line.className = "nc-port-field";
    const caption = document.createElement("span");
    caption.textContent = label;
    const control = document.createElement("input");
    control.type = "text";
    control.inputMode = "decimal";
    control.autocomplete = "off";
    control.value = span[index];
    control.oninput = () => { span[index] = control.value; footer(); };
    line.append(caption, control);
    return line;
  };
  const pair = (span: [string, string]) => {
    const row = document.createElement("div");
    row.className = "nc-range-row";
    row.append(input(words.range_from, span, 0), input(words.range_to, span, 1));
    return row;
  };
  const heading = (text: string) => Object.assign(document.createElement("h3"), {className: "nc-port-heading", textContent: text});
  const help = (text: string) => Object.assign(document.createElement("p"), {className: "nc-field-help", textContent: text});
  const staticList = document.createElement("div");
  staticList.className = "nc-range-list";
  function renderStatics() {
    const rows = statics.map((span, index) => {
      const row = pair(span);
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "nc-icon-button";
      remove.title = words.remove_static;
      remove.setAttribute("aria-label", words.remove_static);
      remove.append(shellIcon("mdi:close"));
      remove.onclick = () => { statics.splice(index, 1); renderStatics(); footer(); };
      row.append(remove);
      return row;
    });
    const add = document.createElement("button");
    add.type = "button";
    add.className = "nc-button";
    add.dataset.kind = "quiet";
    add.textContent = words.add_static;
    add.disabled = statics.length >= 8;
    add.onclick = () => {
      statics.push(["", ""]);
      renderStatics();
      footer();
      staticList.querySelector<HTMLInputElement>(".nc-range-row:last-of-type input")?.focus();
    };
    staticList.replaceChildren(...(rows.length ? rows : [help(words.static_none)]), add);
  }
  // What the sweep will ask once these ranges are saved: said from what is typed, before anything is written.
  const sweep = help("");
  sweep.dataset.rangeSweep = "";
  sweep.setAttribute("aria-live", "polite");
  shell.body.replaceChildren(heading(words.dhcp_range), pair(dhcp), help(words.dhcp_help), heading(words.static_ranges), staticList,
    sweep, help(words.sweep_note));

  function sweepText(problem: string) {
    const size = plan!.size;
    if (size <= SWEEP_LIMIT) return formatTopologyMessage(words.sweep_whole, language, {size});
    const typed = [dhcp, ...statics].filter(span => span[0].trim() && span[1].trim());
    if (problem || !typed.length) return formatTopologyMessage(words.sweep_none, language, {size});
    const count = typed.reduce((total, [first, last]) => total + addressNumber(last.trim()) - addressNumber(first.trim()) + 1, 0);
    return formatTopologyMessage(count > SWEEP_LIMIT ? words.sweep_over : words.sweep_bounded, language, {count});
  }

  function footer() {
    const problem = rangeProblem([dhcp, ...statics], plan!.network);
    sweep.textContent = sweepText(problem);
    declaration.footer([{label: words.save, kind: "primary", disabled: !declaration.changed() || !!problem, onClick: () => void save()}],
      problem ? formatTopologyMessage(words[problem], language, {network: plan!.network}) : "");
  }

  function save() {
    const clean = (span: [string, string]) => [span[0].trim(), span[1].trim()];
    return declaration.send(hass, {type: "ha_network_center/set_address_ranges", node_id: nodeId, previous,
      dhcp_range: dhcp[0].trim() ? clean(dhcp) : null, static_ranges: statics.filter(span => span[0].trim()).map(clean)},
      "Range declaration", code => code === "settings_changed" ? words.changed : words.refused,
      () => {
        console.info("[ha_network_center] Declared the address ranges of a network: dhcp=%s, static_ranges=%d", !!dhcp[0].trim(),
          statics.filter(span => span[0].trim()).length);
        saved?.();
      });
  }

  renderStatics();
  footer();
  declaration.open(root);
}

type AddressAssignment = "dynamic" | "reserved" | "static";

/**
 * The window that says how several equipment get their address, in one write: every
 * equipment is named and can be left out. `preset` is the answer the caller already
 * knows (the plan's finding declares reservations); without one nothing is chosen in advance.
 */
function showAssignmentWindow(root: Node, hass: TopologyHass, nodes: TopologyNode[], locale: ReturnType<typeof topologyLocale>,
                              plans: AddressPlan[] | null | undefined, preset?: AddressAssignment, saved?: (text: string) => void) {
  const m = locale.messages, words = m.plan, language = locale.language;
  // Where the reservations are read on the router, there is one thing left to say here: that an address is set on the equipment.
  const read = readAssignments(plans), listed = nodes.filter(node => read.has(node.node_id)).length, all = listed === nodes.length;
  const plural = (forms: PluralForms, count: number) =>
    formatTopologyMessage(pluralText(forms, language, count), language, {count});
  const chosen = new Set(nodes.map(node => node.node_id));
  let assignment: AddressAssignment | undefined = preset;
  // Nothing is typed here: a choice is applied or not, so closing has nothing to warn about.
  const declaration = new DeclarationWindow("workshop-dialog nc-assign-window", {icon: "mdi:ip-network-outline", title: words.assign_title,
    ...(nodes.length === 1 ? {eyebrow: nodes[0].name + (nodes[0].ip ? " · " + nodes[0].ip : "")} : {})}, m);
  const shell = declaration.shell;
  const note = document.createElement("p");
  note.className = "nc-field-help";
  note.textContent = all ? words.assign_read : listed ? words.assign_text + " " + words.assign_read : words.assign_text;
  // How the address is assigned: one answer for every ticked equipment.
  const choices = document.createElement("fieldset");
  choices.className = "nc-assign-choices";
  const legend = document.createElement("legend");
  legend.textContent = words.assign_choice;
  choices.append(legend);
  for (const value of all ? ["dynamic", "static"] as const : ["reserved", "static", "dynamic"] as const) {
    const label = document.createElement("label");
    const radio = document.createElement("input");
    radio.type = "radio";
    radio.name = "nc-assignment";
    radio.value = value;
    radio.checked = assignment === value;
    radio.onchange = () => { assignment = value; footer(); };
    const text = document.createElement("span");
    const router = all && value === "dynamic";
    text.textContent = router ? words.assign_router : words.assignments[value];
    const hint = document.createElement("small");
    hint.textContent = router ? words.assign_hint_router : words[("assign_hint_" + value) as "assign_hint_reserved"];
    label.append(radio, text, hint);
    choices.append(label);
  }
  const list = document.createElement("ul");
  list.className = "nc-stale-list";
  for (const node of nodes) {
    const item = document.createElement("li");
    const label = document.createElement("label");
    const tick = document.createElement("input");
    tick.type = "checkbox";
    tick.checked = true;
    tick.onchange = () => {
      if (tick.checked) chosen.add(node.node_id); else chosen.delete(node.node_id);
      footer();
    };
    const name = document.createElement("span");
    name.textContent = node.name;
    const detail = document.createElement("small");
    detail.textContent = [node.ip ?? "", node.ip_assignment ? words.assignments[node.ip_assignment] : words.assignments.dynamic].filter(Boolean).join(" · ");
    label.append(tick, name, detail);
    item.append(label);
    list.append(item);
  }
  // One equipment needs no list to tick: the header names it.
  shell.body.replaceChildren(note, choices, ...(nodes.length > 1 ? [list] : []));
  const footer = () => declaration.footer([{label: plural(pluralForms(words, "assign_apply"), chosen.size), kind: "primary",
    disabled: !chosen.size || !assignment, onClick: () => void apply()}], assignment ? "" : words.assign_pick);
  function apply() {
    return declaration.send(hass, {type: "ha_network_center/update_nodes", node_ids: [...chosen], ip_assignment: assignment},
      "Address assignment", () => words.assign_failed,
      () => {
        console.info("[ha_network_center] Declared how addresses are assigned: count=%d, assignment=%s", chosen.size, assignment);
        saved?.(plural(pluralForms(words, "assign_done"), chosen.size));
      });
  }
  footer();
  declaration.open(root);
}

/**
 * What the address plans contradict, as a window over the tab that asked for it: the same
 * cards as under each plan, with the network they belong to. An action that opens another
 * window closes this one first.
 */
function showPlanFindingsWindow(root: Node, plans: AddressPlan[], nodes: TopologyNode[], locale: ReturnType<typeof topologyLocale>,
                                handlers: AddressPlanHandlers) {
  const m = locale.messages, words = m.plan;
  const shell = new DialogShell("workshop-dialog nc-plan-window", m.record.close);
  shell.setHeader({icon: "mdi:ip-network-outline", title: words.findings_title});
  // Built for one opening, the window leaves the page once closed.
  shell.onClosed = () => shell.dialog.remove();
  const closing = <T extends unknown[]>(action?: (...values: T) => void) => action && ((...values: T) => { shell.dialog.close(); action(...values); });
  const within: AddressPlanHandlers = {
    source: handlers.source, inspect: closing(handlers.inspect)!, openRanges: closing(handlers.openRanges),
    declareReserved: closing(handlers.declareReserved), acknowledgeFixed: closing(handlers.acknowledgeFixed),
  };
  const byId = new Map(nodes.map(node => [node.node_id, node]));
  const sections: HTMLElement[] = [];
  for (const plan of plans) {
    const cards = planFindingCards(plan, nodes, locale, within);
    if (!cards) continue;
    const title = document.createElement("h3");
    title.className = "nc-port-heading";
    title.textContent = formatTopologyMessage(words.network_of, locale.language, {name: byId.get(plan.node_id)?.name ?? plan.node_id}) + " · " + plan.network;
    sections.push(title, cards);
  }
  const note = document.createElement("p");
  note.className = "nc-field-help";
  note.textContent = words.findings_text;
  shell.body.replaceChildren(note, ...sections);
  shell.setActions([{label: m.placement.close, kind: "secondary", onClick: () => shell.requestClose()}]);
  shell.show(root);
  shell.focusTitle();
}
