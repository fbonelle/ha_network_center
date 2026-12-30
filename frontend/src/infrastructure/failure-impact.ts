// What stops with an equipment, as the backend works it out from the attachments the views
// draw: the devices cut off, those another access point could take, those left without
// Internet, and whether an alert of Home Assistant could still leave home. One equipment
// reads in its record, the whole network in the weak points of the Infrastructure tab.

/** What stands between Home Assistant and the Internet access, and the router a cable would bring it to. */
interface ImpactWay {
  node_id: string;
  path: string[];
  shortcut?: {node_id: string; spares: string[]};
}
/** The answer for one equipment, device by device. */
interface NodeImpact {
  node_id: string;
  cut: string[];
  movable: string[];
  local: string[];
  others: string[];
  silences: boolean;
  home_assistant: ImpactWay | null;
}
/** One equipment others depend on, with how many devices each group holds. */
interface ImpactCarrier {
  node_id: string;
  carries: number;
  cut: number;
  movable: number;
  local: number;
  others: number;
  silences: boolean;
}
interface WeakPoints {
  home_assistant: ImpactWay | null;
  carriers: ImpactCarrier[];
  unplaced: number;
  network_only: number;
}
/** An answer of the backend, kept until what it was worked out from changes. */
interface ImpactReading<Answer> {
  key?: string;
  answer?: Answer;
  failed?: boolean;
}

/** What places an equipment, and what says which access points could take a client: an answer rests on these fields of the rows. */
const attachmentFields = ["node_type", "parent_id", "link", "detected_link", "observed_wifi_parent_id", "estimated_wifi_parent_id",
  "last_wifi_parent_id", "network_router_id", "wifi_band_ghz", "observed_ssid", "usual_ssid", "wifi_capabilities", "wifi_radios"] as const;

// What an answer depends on: a state, a name or a measure that moves asks for nothing again.
function impactSignature(snapshot: Snapshot): string {
  return JSON.stringify([snapshot.observer_node_id, snapshot.nodes.map(node => [node.node_id,
    // Of what a client announced, the bands alone count, not the time it was heard.
    ...attachmentFields.map(field => field === "wifi_capabilities" ? node.wifi_capabilities?.bands : node[field])])]);
}

/** Whether a row changed one of the fields an answer rests on. */
function movesAttachment(fields: Partial<TopologyNode>): boolean {
  return attachmentFields.some(field => field in fields);
}

type ImpactLevel = "silences" | "cut" | "spared";

/** How much the stop of an equipment matters: an alert that cannot leave, devices cut off, or every one taken elsewhere. */
function impactLevel(item: {silences: boolean; cut: number}): ImpactLevel {
  return item.silences ? "silences" : item.cut ? "cut" : "spared";
}

/** The sentence beside an equipment of the weak points: what depends on it, and who would take over. */
function impactNote(m: TopologyMessages, language: string, item: ImpactCarrier, kind: string | undefined): string {
  const words = m.impact;
  const counted = (forms: PluralForms, count: number) => formatTopologyMessage(pluralText(forms, language, count), language, {count});
  const owner = kind === "router" || kind === "gateway";
  return [item.silences ? words.note_holds : "",
    item.local ? counted(pluralForms(words, "note_local"), item.local)
      : item.movable ? counted(pluralForms(words, "note_others"), item.others)
        : item.cut && owner ? words.note_router
          : item.cut && kind === "access_point" ? words.note_alone
            // A switch, or anything else others are plugged into: their cable goes there and nowhere else.
            : item.cut ? words.note_only : ""].filter(Boolean).join(" · ");
}

/** A block that says one thing first: a title with its icon, then what it means. */
function impactAlert(tone: "error" | "neutral", icon: string, title: string, text: string): HTMLElement {
  const box = document.createElement("div"), body = document.createElement("div");
  box.className = "impact-alert";
  box.dataset.tone = tone;
  if (title) {
    const heading = document.createElement("strong");
    heading.textContent = title;
    body.append(heading);
  }
  const line = document.createElement("p");
  line.textContent = text;
  body.append(line);
  box.append(equipmentIcon("device", icon), body);
  return box;
}

/** What Home Assistant depends on to send an alert out of the home, or what is missing to say it. */
function impactWayBlock(m: TopologyMessages, language: string, way: ImpactWay | null, nodes: Map<string, TopologyNode>): HTMLElement | undefined {
  const words = m.impact;
  const name = (id: string) => nodes.get(id)?.name ?? "";
  if (!way) {
    return impactAlert("neutral", "mdi:home-assistant", "", formatTopologyMessage(words.out_unknown, language,
      {sources: m.settings.sections.sources, setting: m.source_settings.observer}));
  }
  if (!way.path.length) {
    const host = nodes.get(way.node_id);
    // On the gateway itself nothing stands in between.
    return host?.is_root || host?.node_type === "gateway" || host?.node_type === "router" ? undefined
      : impactAlert("neutral", "mdi:home-assistant", "", words.out_unplaced);
  }
  const shortcut = way.shortcut;
  return impactAlert("error", "mdi:bell-off-outline",
    formatTopologyMessage(pluralText(pluralForms(words, "out_title"), language, way.path.length), language, {count: way.path.length}),
    [formatTopologyMessage(words.out_text, language, {path: listText(language, way.path.map(name))}),
      shortcut ? formatTopologyMessage(pluralText(pluralForms(words, "out_shortcut"), language, shortcut.spares.length), language,
        {router: name(shortcut.node_id), count: shortcut.spares.length}) : ""].filter(Boolean).join(" "));
}

interface WeakPointHandlers {
  /** Opens the record of an equipment on what stops with it. */
  inspect(id: string): void;
  selected?: string;
}

/** The weak points of the network: the way out of Home Assistant, then every equipment others depend on. */
function drawWeakPoints(page: HTMLElement, reading: ImpactReading<WeakPoints>, nodes: TopologyNode[],
                        locale: ReturnType<typeof topologyLocale>, handlers: WeakPointHandlers) {
  const m = locale.messages, language = locale.language, words = m.impact;
  const byId = new Map(nodes.map(node => [node.node_id, node]));
  const intro = document.createElement("p");
  intro.className = "plan-intro";
  intro.textContent = words.intro;
  page.append(intro);
  if (!reading.answer) {
    page.setAttribute("aria-busy", String(!reading.failed));
    if (reading.failed) {
      const failed = document.createElement("p");
      failed.className = "overview-empty";
      failed.setAttribute("role", "status");
      failed.textContent = words.failed;
      page.append(failed);
    }
    return;
  }
  const {home_assistant: way, carriers, unplaced, network_only: networkOnly} = reading.answer;
  const block = impactWayBlock(m, language, way, byId);
  if (block) page.append(block);
  const shown = carriers.filter(item => byId.has(item.node_id));
  if (!shown.length) {
    const empty = document.createElement("p");
    empty.className = "overview-empty";
    empty.textContent = words.empty;
    page.append(empty);
  } else {
    const table = document.createElement("table"), header = table.createTHead().insertRow(), body = table.createTBody();
    table.className = "infrastructure-table impact-table";
    for (const label of [m.addresses.equipment, m.addresses.carries, words.cut, words.movable, ""]) {
      const cell = document.createElement(label ? "th" : "td");
      if (cell instanceof HTMLTableCellElement && label) cell.scope = "col";
      cell.textContent = label;
      header.append(cell);
    }
    for (const item of shown) body.append(weakPointRow(m, language, item, byId.get(item.node_id)!, handlers));
    const scroller = document.createElement("div");
    scroller.className = "infrastructure-rows";
    scroller.append(table);
    page.append(scroller);
  }
  // What the counts leave out is said rather than guessed.
  const left = ([["unplaced", unplaced], ["network_only", networkOnly]] as const).filter(([, count]) => count)
    .map(([key, count]) => formatTopologyMessage(pluralText(pluralForms(words, key), language, count), language, {count}));
  if (left.length) {
    const note = document.createElement("p");
    note.className = "plan-note impact-left";
    note.textContent = left.join(" ");
    page.append(note);
  }
}

function weakPointRow(m: TopologyMessages, language: string, item: ImpactCarrier, node: TopologyNode, handlers: WeakPointHandlers) {
  const words = m.impact, row = document.createElement("tr"), note = impactNote(m, language, item, node.node_type);
  row.dataset.liveNode = node.node_id;
  row.dataset.health = node.effective_status;
  row.dataset.kind = node.node_type ?? "device";
  row.dataset.impact = impactLevel(item);
  if (node.node_id === handlers.selected) row.setAttribute("aria-current", "true");
  const figures: [string, number][] = [[m.addresses.carries, item.carries], [words.cut, item.cut], [words.movable, item.movable]];
  const told = figures.map(([label, count]) => label + " " + count.toLocaleString(language));
  const first = document.createElement("div"), open = document.createElement("button"), icon = document.createElement("span");
  first.className = "infrastructure-first";
  open.type = "button";
  open.className = "infrastructure-name";
  icon.className = "explorer-icon";
  icon.append(equipmentIcon(node.node_type ?? "device", node.icon));
  const text = document.createElement("span"), name = document.createElement("span"), folded = document.createElement("span");
  text.className = "explorer-text";
  name.className = "explorer-name";
  writeName(name, node.name);
  // On a narrow view the columns fold under the name: the counts, each kept whole, then what they mean.
  folded.className = "infrastructure-folded impact-folded";
  writeParts(folded, told.join(" · "));
  const meaning = document.createElement("span");
  meaning.className = "infrastructure-folded impact-folded";
  meaning.textContent = note;
  text.append(name, folded, meaning);
  open.append(icon, text);
  open.setAttribute("aria-label", [node.name, ...told, note].filter(Boolean).join(" · "));
  open.onclick = () => handlers.inspect(node.node_id);
  first.append(open);
  row.insertCell().append(first);
  for (const [, count] of figures) {
    const cell = row.insertCell();
    cell.className = "impact-count";
    cell.textContent = count.toLocaleString(language);
  }
  row.cells[2].toggleAttribute("data-tone", item.cut > 0);
  const last = row.insertCell(), mark = document.createElement("i");
  last.className = "impact-note";
  mark.className = "impact-mark";
  mark.setAttribute("aria-hidden", "true");
  last.append(mark, note);
  // A press anywhere on the row opens the record too.
  row.onclick = event => { if (!(event.target as Element).closest("button")) handlers.inspect(node.node_id); };
  return row;
}

// The devices named at first in a group of the record; the others wait behind their count.
const IMPACT_NAMES = 9;

interface ImpactRecordHandlers {
  inspect(id: string): void;
  /** Whether a group shows all its devices, and the request to do so. */
  open(group: string): boolean;
  expand(group: string): void;
}

/** What stops with one equipment, in its record. */
function drawNodeImpact(reading: ImpactReading<NodeImpact>, node: TopologyNode, nodes: TopologyNode[],
                        locale: ReturnType<typeof topologyLocale>, handlers: ImpactRecordHandlers): HTMLElement {
  const m = locale.messages, language = locale.language, words = m.impact;
  const byId = new Map(nodes.map(item => [item.node_id, item]));
  const block = document.createElement("div"), heading = document.createElement("h4");
  block.className = "record-impact";
  heading.textContent = words.heading;
  block.append(heading);
  const answer = reading.answer?.node_id === node.node_id ? reading.answer : undefined;
  if (!answer) {
    block.setAttribute("aria-busy", String(!reading.failed));
    if (reading.failed) {
      const failed = document.createElement("p");
      failed.setAttribute("role", "status");
      failed.textContent = words.failed;
      block.append(failed);
    }
    return block;
  }
  const groups = ([["cut", words.cut, answer.cut, ""],
    ["movable", words.movable_title, answer.movable, formatTopologyMessage(words.movable_text, language,
      {names: listText(language, answer.others.map(id => byId.get(id)?.name ?? "").filter(Boolean))})],
    ["local", words.local, answer.local, ""]] as const).filter(([, , ids]) => ids.length);
  const figures = document.createElement("dl");
  figures.className = "plan-figures impact-figures";
  for (const [group, label, ids] of groups) {
    const figure = document.createElement("div"), count = document.createElement("dt"), name = document.createElement("dd");
    figure.dataset.group = group;
    count.textContent = ids.length.toLocaleString(language);
    name.textContent = label;
    figure.append(count, name);
    figures.append(figure);
  }
  if (groups.length) block.append(figures);
  else {
    const nothing = document.createElement("p");
    nothing.textContent = words.nothing;
    block.append(nothing);
  }
  if (answer.silences) {
    const shortcut = answer.home_assistant?.shortcut;
    block.append(impactAlert("error", "mdi:bell-off-outline",
      answer.home_assistant?.node_id === node.node_id ? words.silences_self : words.silences_title,
      [words.silences_text, shortcut?.spares.includes(node.node_id)
        ? formatTopologyMessage(words.shortcut, language, {router: byId.get(shortcut.node_id)?.name ?? ""}) : ""].filter(Boolean).join(" ")));
  }
  for (const [group, label, ids, hint] of groups) {
    const section = document.createElement("div"), title = document.createElement("h5"), list = document.createElement("ul");
    section.className = "impact-group";
    section.dataset.group = group;
    title.textContent = label + " · " + ids.length.toLocaleString(language);
    section.append(title);
    if (hint) {
      const text = document.createElement("p");
      text.textContent = hint;
      section.append(text);
    }
    // The equipment that carries others comes first: a switch that stops explains the devices behind it.
    const known = ids.map(id => byId.get(id)).filter(item => item !== undefined);
    const compare = new Intl.Collator(language, {numeric: true, sensitivity: "base"}).compare;
    const rank = (item: TopologyNode) => diagramInfrastructure.has(item.node_type ?? "") ? 0 : item.node_type === "server" ? 1 : 2;
    known.sort((left, right) => rank(left) - rank(right) || compare(left.name, right.name));
    // One hidden device takes the place of the command that would show it.
    const all = handlers.open(group) || known.length <= IMPACT_NAMES + 1;
    for (const item of all ? known : known.slice(0, IMPACT_NAMES)) {
      const line = document.createElement("li"), open = document.createElement("button");
      open.type = "button";
      open.className = "impact-device";
      open.dataset.impactDevice = item.node_id;
      writeName(open, item.name);
      open.onclick = () => handlers.inspect(item.node_id);
      line.append(open);
      list.append(line);
    }
    if (!all) {
      const line = document.createElement("li"), more = document.createElement("button");
      more.type = "button";
      more.className = "impact-device impact-more";
      more.dataset.impactMore = group;
      more.textContent = "+ " + (known.length - IMPACT_NAMES).toLocaleString(language);
      more.setAttribute("aria-label", m.journal.show_all + " (" + known.length.toLocaleString(language) + ")");
      more.onclick = () => handlers.expand(group);
      line.append(more);
      list.append(line);
    }
    section.append(list);
    block.append(section);
  }
  return block;
}
