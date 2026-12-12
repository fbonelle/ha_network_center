/**
 * The address plan of each network, shown in the Infrastructure tab beside the backbone.
 *
 * The administrator declares the range a router's DHCP server hands out (which may be the
 * whole network), optional static ranges, and how each equipment gets its address. The
 * occupancy comes from the address readings. The plan draws one cell per address, counts
 * what is in use, and lists what the declarations contradict. It is read-only for the
 * network: nothing is read from a router or written to one.
 */
type AddressKind = "router" | "reserved" | "static" | "dynamic" | "unreserved" | "unknown" | "ignored";
interface AddressPlan {
  node_id: string; network: string; first: string; size: number; grid: boolean;
  dhcp_range: [string, string] | null; static_ranges: [string, string][]; all_dhcp: boolean;
  counts: {occupied: number; free: number} & Partial<Record<AddressKind, number>>;
  addresses: {ip: string; kind: AddressKind; node_id?: string; name?: string}[];
  findings: {
    unreserved?: string[]; static_in_dhcp?: string[]; outside?: string[];
    changed?: {node_id: string; at: number; before: string; after: string}[];
    unknown?: {ip: string; name: string; in_static?: boolean}[];
  };
}
type PlanCount = "occupied" | "free" | "reserved" | "static" | "dynamic" | "unreserved" | "unknown" | "ignored";
interface AddressPlanHandlers {
  inspect(id: string): void;
  selected?: string;
  // Absent where the reader cannot change the configuration.
  openRanges?(nodeId: string): void;
  declareReserved?(nodeIds: string[]): void;
  acknowledgeFixed?(nodeIds: string[]): void;
}

const addressNumber = (address: string) => address.split(".").reduce((total, part) => total * 256 + Number(part), 0);
const addressText = (value: number) => [value >>> 24, (value >>> 16) & 255, (value >>> 8) & 255, value & 255].join(".");
const privateAddress = (address: string) => {
  const parts = address.trim().split(".");
  if (parts.length !== 4 || !parts.every(part => /^\d{1,3}$/.test(part) && Number(part) <= 255)) return false;
  const [a, b] = parts.map(Number);
  return a === 10 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168);
};

/** The plans of the snapshot, drawn into the Infrastructure page under its mode switch. */
function drawAddressPlans(page: HTMLElement, plans: AddressPlan[], nodes: TopologyNode[], locale: ReturnType<typeof topologyLocale>,
                          handlers: AddressPlanHandlers) {
  const words = locale.messages.plan, language = locale.language;
  const format = (text: string, values: Record<string, string | number>) => formatTopologyMessage(text, language, values);
  const plural = (one: string, other: string, count: number) => format(new Intl.PluralRules(language).select(count) === "one" ? one : other, {count});
  // What a count is a count of, in the singular or the plural.
  const count = (kind: PlanCount, value: number) => plural(words[("fig_" + kind + "_one") as "fig_free_one"], words[("fig_" + kind + "_other") as "fig_free_other"], value);
  const byId = new Map(nodes.map(node => [node.node_id, node]));
  const intro = document.createElement("p");
  intro.className = "plan-intro";
  intro.textContent = plans.length ? words.intro : words.none;
  page.append(intro);

  const button = (label: string, kind: string, onClick: () => void) => {
    const control = document.createElement("button");
    control.type = "button";
    control.className = "nc-button";
    control.dataset.kind = kind;
    control.textContent = label;
    control.onclick = onClick;
    return control;
  };
  const equipment = (id: string, detail: string) => {
    const item = document.createElement("li");
    const node = byId.get(id);
    const name = document.createElement("button");
    name.type = "button";
    name.className = "nc-link";
    name.textContent = node?.name ?? id;
    name.onclick = () => handlers.inspect(id);
    const note = document.createElement("small");
    note.textContent = detail;
    item.append(name, note);
    return item;
  };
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

  for (const plan of plans) {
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
    const kindAt = new Map(plan.addresses.map(item => [addressNumber(item.ip), item]));
    const within = (first: string, last: string) => plan.addresses.filter(item =>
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
      const used = within(first, last);
      span.textContent = [format(words.span, {first, last}), plural(words.addresses_one, words.addresses_other, size),
        used.toLocaleString(language) + " " + count("occupied", used), count("free", size - used)].join(" · ");
      item.append(name, span);
      ranges.append(item);
    };
    if (plan.dhcp_range) range(words.dhcp_range, plan.dhcp_range, "dhcp");
    for (const span of plan.static_ranges) range(words.static_range, span, "static");
    if (ranged) card.append(ranges);
    else {
      const none = document.createElement("p");
      none.className = "plan-note";
      none.textContent = words.no_ranges;
      card.append(none);
    }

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
    figure(counts.occupied, "occupied", "", " · " + count("free", counts.free));
    if (counts.reserved) figure(counts.reserved, "reserved");
    if (counts.static) figure(counts.static, "static");
    if (counts.dynamic) figure(counts.dynamic, "dynamic");
    if (counts.unreserved) figure(counts.unreserved, "unreserved", "warning");
    if (counts.unknown) figure(counts.unknown, "unknown", "notice");
    if (counts.ignored) figure(counts.ignored, "ignored");
    card.append(figures);

    const kindLabels: Record<AddressKind | "free", string> = {router: words.kind_router, reserved: words.kind_reserved, static: words.kind_static,
      dynamic: words.kind_dynamic, unreserved: words.kind_unreserved, unknown: words.kind_unknown, ignored: words.kind_ignored, free: words.kind_free};
    const nameOf = (item: AddressPlan["addresses"][number]) => item.node_id ? byId.get(item.node_id)?.name ?? "" : item.name || words.unknown_name;
    if (plan.grid) {
      // One cell per address: a button for an address a record holds, a plain cell otherwise.
      const grid = document.createElement("div");
      grid.className = "plan-grid";
      grid.setAttribute("role", "group");
      grid.setAttribute("aria-label", words.grid_label);
      const first = addressNumber(plan.first);
      const inRange = (value: number, [low, high]: [string, string]) => value >= addressNumber(low) && value <= addressNumber(high);
      for (let offset = 0; offset < plan.size; offset++) {
        const value = first + offset, item = kindAt.get(value);
        const cell = document.createElement(item?.node_id ? "button" : "span");
        cell.className = "plan-cell";
        cell.dataset.kind = item?.kind ?? "free";
        if (plan.dhcp_range && inRange(value, plan.dhcp_range)) cell.dataset.range = "dhcp";
        else if (plan.static_ranges.some(span => inRange(value, span))) cell.dataset.range = "static";
        const label = [addressText(value), item ? nameOf(item) : "", kindLabels[item?.kind ?? "free"]].filter(Boolean).join(" · ");
        cell.title = label;
        if (item?.node_id) {
          (cell as HTMLButtonElement).type = "button";
          cell.setAttribute("aria-label", label);
          if (item.node_id === handlers.selected) cell.setAttribute("aria-current", "true");
          (cell as HTMLButtonElement).onclick = () => handlers.inspect(item.node_id!);
        }
        grid.append(cell);
      }
      card.append(grid);
    } else {
      const large = document.createElement("p");
      large.className = "plan-note";
      large.textContent = format(words.too_large, {size: plan.size});
      const list = document.createElement("ul");
      list.className = "plan-list";
      for (const item of plan.addresses) {
        list.append(item.node_id ? equipment(item.node_id, item.ip + " · " + kindLabels[item.kind])
          : Object.assign(document.createElement("li"), {textContent: item.ip + " · " + nameOf(item) + " · " + kindLabels[item.kind]}));
      }
      card.append(large, list);
    }
    const legend = document.createElement("ul");
    legend.className = "plan-legend";
    const shown = new Set<string>(plan.addresses.map(item => item.kind));
    for (const kind of ["router", "reserved", "static", "dynamic", "unreserved", "unknown", "ignored", "free"] as const) {
      if (kind !== "free" && !shown.has(kind)) continue;
      const item = document.createElement("li");
      const mark = document.createElement("span");
      mark.className = "plan-cell";
      mark.dataset.kind = kind;
      item.append(mark, kindLabels[kind]);
      legend.append(item);
    }
    card.append(legend);

    // What the declarations contradict.
    const found = plan.findings;
    const ipOf = (id: string) => byId.get(id)?.ip ?? "";
    const findings = document.createElement("div");
    findings.className = "plan-findings";
    if (found.unreserved?.length) {
      findings.append(finding("warning", words.f_unreserved_title, words.f_unreserved_text, found.unreserved.map(id => equipment(id, ipOf(id))),
        handlers.declareReserved ? button(plural(words.f_unreserved_action_one, words.f_unreserved_action_other, found.unreserved.length),
          "secondary", () => handlers.declareReserved!(found.unreserved!)) : undefined));
    }
    if (found.changed?.length) {
      findings.append(finding("warning", words.f_changed_title, words.f_changed_text,
        found.changed.map(change => equipment(change.node_id, change.before + " → " + change.after)),
        handlers.acknowledgeFixed ? button(words.f_changed_ack, "quiet", () => handlers.acknowledgeFixed!(found.changed!.map(change => change.node_id))) : undefined));
    }
    if (found.static_in_dhcp?.length) {
      findings.append(finding("warning", words.f_static_title, words.f_static_text, found.static_in_dhcp.map(id => equipment(id, ipOf(id)))));
    }
    if (found.outside?.length) {
      findings.append(finding("warning", words.f_outside_title, words.f_outside_text, found.outside.map(id => equipment(id, ipOf(id)))));
    }
    if (found.unknown?.length) {
      findings.append(finding("plain", words.f_unknown_title, words.f_unknown_text, found.unknown.map(device => {
        const item = document.createElement("li");
        const address = document.createElement("span");
        address.textContent = device.ip;
        const note = document.createElement("small");
        note.textContent = [device.name || words.unknown_name, device.in_static ? words.in_static : ""].filter(Boolean).join(" · ");
        item.append(address, note);
        return item;
      })));
    }
    if (findings.childElementCount) card.append(findings);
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
  const initial = state();
  const shell = new DialogShell("nc-range-window", m.record.close);
  shell.setHeader({icon: "mdi:ip-network-outline", title: words.ranges_title, eyebrow: node.name + " · " + plan.network});
  let warned = false;
  shell.beforeClose = () => {
    if (state() === initial || warned) return true;
    warned = true;
    shell.showBanner("warning", m.record.unsaved_title, m.record.unsaved_text);
    return false;
  };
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
  shell.body.replaceChildren(heading(words.dhcp_range), pair(dhcp), help(words.dhcp_help), heading(words.static_ranges), staticList,
    help(words.sweep_note), help(words.no_range_note));

  function footer() {
    const problem = rangeProblem([dhcp, ...statics], plan!.network);
    shell.setActions([
      {label: m.placement.close, kind: "secondary", onClick: () => shell.requestClose()},
      {label: words.save, kind: "primary", disabled: state() === initial || !!problem, onClick: () => void save()},
    ], problem ? formatTopologyMessage(words[problem], language, {network: plan!.network}) : "");
  }

  async function save() {
    shell.setBusy(true);
    shell.clearBanner();
    const clean = (span: [string, string]) => [span[0].trim(), span[1].trim()];
    try {
      await hass.callWS({type: "ha_network_center/set_address_ranges", node_id: nodeId, previous,
        dhcp_range: dhcp[0].trim() ? clean(dhcp) : null, static_ranges: statics.filter(span => span[0].trim()).map(clean)});
      console.info("[ha_network_center] Declared the address ranges of a network: dhcp=%s, static_ranges=%d", !!dhcp[0].trim(),
        statics.filter(span => span[0].trim()).length);
      warned = true;
      shell.dialog.close();
      saved?.();
    } catch (error) {
      const code = requestErrorCode(error);
      console.warn("[ha_network_center] Range declaration refused: code=%s", code);
      shell.showBanner("warning", m.record.conflict_title, code === "settings_changed" ? words.changed : words.refused);
    } finally { shell.setBusy(false); }
  }

  renderStatics();
  footer();
  shell.show(root);
  shell.focusTitle();
}

/** The window that declares several addresses as reserved, in one write: every equipment is named and can be left out. */
function showReserveWindow(root: ShadowRoot, hass: TopologyHass, nodes: TopologyNode[], locale: ReturnType<typeof topologyLocale>,
                           saved?: (text: string) => void) {
  const m = locale.messages, words = m.plan, language = locale.language;
  const plural = (one: string, other: string, count: number) =>
    formatTopologyMessage(new Intl.PluralRules(language).select(count) === "one" ? one : other, language, {count});
  const chosen = new Set(nodes.map(node => node.node_id));
  const shell = new DialogShell("workshop-dialog nc-reserve-window", m.record.close);
  shell.setHeader({icon: "mdi:ip-network-outline", title: words.reserve_title});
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
    detail.textContent = node.ip ?? "";
    label.append(tick, name, detail);
    item.append(label);
    list.append(item);
  }
  const note = document.createElement("p");
  note.className = "nc-field-help";
  note.textContent = words.reserve_text;
  shell.body.replaceChildren(note, list);
  const footer = () => shell.setActions([
    {label: m.placement.close, kind: "secondary", onClick: () => shell.requestClose()},
    {label: plural(words.f_unreserved_action_one, words.f_unreserved_action_other, chosen.size).replace(/…$/, ""), kind: "primary",
      disabled: !chosen.size, onClick: () => void apply()},
  ]);
  async function apply() {
    shell.setBusy(true);
    shell.clearBanner();
    try {
      await hass.callWS({type: "ha_network_center/update_nodes", node_ids: [...chosen], ip_assignment: "reserved"});
      console.info("[ha_network_center] Declared reserved addresses: count=%d", chosen.size);
      shell.dialog.close();
      saved?.(plural(words.reserve_done_one, words.reserve_done_other, chosen.size));
    } catch (error) {
      console.warn("[ha_network_center] Reserved addresses refused: code=%s", requestErrorCode(error));
      shell.showBanner("warning", m.record.conflict_title, words.reserve_failed);
    } finally { shell.setBusy(false); }
  }
  footer();
  shell.show(root);
  shell.focusTitle();
}
