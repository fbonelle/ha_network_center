// Administration › Devices: the table of the devices to sort and of the ignored ones, a line per
// device, or per question to answer, under the columns the configured equipment have too.
// Where it has no room for its columns, each device takes a block: its name, its address
// right under it, then what is known of it.

/** One line: the record its name opens, the device it shows, and the question it asks when it waits for an answer. */
interface InventoryEntry {
  item: InventoryRow;
  shown: InventoryRow;
  question?: string;
  /** A new device, which no equipment is proposed for: several made-up addresses of one name are gathered under one line. */
  fresh?: boolean;
}

/** What the lines of a list do, and the words only the inventory knows. */
interface InventoryTableActions {
  open(entry: InventoryEntry): void;
  /** The way back of an ignored device: its record, on that question. */
  restore(entry: InventoryEntry): void;
  remove(entry: InventoryEntry): void;
  sourceNames(row: InventoryRow): string[];
  probeName(key: string): string;
  /** The record opened last: the group that holds it is drawn unfolded. */
  opened: string;
  /** The names whose private addresses are unfolded: ticking a box draws the list again and folds nothing, and a ticked line is never out of sight. */
  unfolded: Set<string>;
  /** The lines ticked for one answer together, when the list has boxes: the new devices alone, by their key. */
  ticks?: {has(key: string): boolean; set(keys: string[], on: boolean): void};
}

/** What names a line apart from the others: a waiting report has its own, under the equipment it concerns. */
function inventoryLineKey(entry: InventoryEntry) {
  return entry.shown.key;
}

/**
 * The lines of what waits for an answer, one per question: each report that
 * may be the same device as a configured one, and each new device that may be one of its interfaces
 * or a device already known. A line per question is what the count of the category counts.
 */
function inventoryEntries(rows: InventoryRow[], all: InventoryRow[], m: TopologyMessages): InventoryEntry[] {
  const words = m.inventory_list;
  const named = (key: string) => all.find(row => row.key === key)?.name ?? "";
  return rows.flatMap(item => [
    ...pendingReports(item).map(report => ({item, shown: report, question: fillText(words.same, {name: item.name})})),
    ...(item.suggested_owner ? [{item, shown: item, question: fillText(words.interface, {name: named(item.suggested_owner)})}]
      : item.known_as ? [{item, shown: item, question: fillText(words.known, {name: named(item.known_as)})}] : []),
  ]);
}

/** The name that gathers the devices that only carry made-up addresses under one line; none for any other device. */
function gatheredName({item}: InventoryEntry) {
  return !item.node && privateAddresses(item) ? item.name.trim().toLocaleLowerCase() : "";
}

/** Devices to sort that hold in one line where only the first ones show, with when the last of them was seen (epoch seconds, 0 when nothing dates it). */
interface SortingLine {
  entries: InventoryEntry[];
  seenAt: number;
}

/**
 * The devices to sort, those seen last first, for a view that shows the first ones only. The
 * new devices of one name that only carry made-up addresses hold in one line, as in the list.
 */
function sortingLines(entries: InventoryEntry[]): SortingLine[] {
  const lines = new Map<string, SortingLine>();
  const seen = ({shown}: InventoryEntry) => Math.max(0, ...[shown, ...(shown.reports ?? [])].map(row => row.located_at ?? 0));
  entries.forEach((entry, index) => {
    const name = entry.fresh ? gatheredName(entry) : "", key = name ? "name:" + name : "line:" + index;
    const line = lines.get(key) ?? {entries: [], seenAt: 0};
    line.entries.push(entry);
    line.seenAt = Math.max(line.seenAt, seen(entry));
    lines.set(key, line);
  });
  for (const line of lines.values()) line.entries.sort((x, y) => seen(y) - seen(x));
  return [...lines.values()].sort((x, y) => y.seenAt - x.seenAt);
}

/** The manufacturer a source reports, or else the vendor of the MAC prefix, with the origin of what no source reports. */
function inventoryMaker(row: InventoryRow, m: TopologyMessages) {
  const reported = (row.identity ?? []).find(fact => fact.field === "manufacturer");
  const origins = m.panel_tasks.manufacturer_origin as Record<string, string>;
  return {name: reported?.value ?? row.vendor ?? "",
    origin: (reported ? origins[reported.source] : row.vendor ? origins.oui : undefined) ?? ""};
}

/** The state of a device in the list, as a label: to sort, supervised, observed or ignored, or what pauses it on purpose. */
function deviceState(state: "sort" | "supervise" | "observe" | "ignore" | "maintenance" | "off", m: TopologyMessages) {
  const pill = document.createElement("span");
  pill.className = "device-state";
  pill.dataset.state = state;
  pill.textContent = {sort: m.workflow.to_sort, supervise: m.workshop.tracking_supervise, observe: m.workshop.tracking_observe,
    ignore: m.workshop.tracking_ignore, maintenance: m.statuses.maintenance, off: m.workshop.chip_off}[state];
  return pill;
}

/** The titles of the list of devices, the same whatever it lists: the device, its addresses, what it hangs from, its tracking, who sees it. */
function deviceColumns(m: TopologyMessages) {
  return [m.inventory_list.device, m.record.group_addresses, m.workshop.col_parent, m.workshop.col_tracking, m.inventory_list.seen];
}

/**
 * The table of the devices to sort, or of the ignored ones, under the columns of the list of
 * devices; the name of a line opens its record.
 */
function inventoryTable(entries: InventoryEntry[], list: "sort" | "ignored", m: TopologyMessages, number: (count: number) => string,
                        actions: InventoryTableActions) {
  const words = m.inventory_list;
  const asked = list === "sort", ignored = list === "ignored";
  const table = document.createElement("table");
  table.className = "inventory-table";
  // The roles are written down: a table drawn as blocks on a phone is still read as one.
  table.setAttribute("role", "table");
  const role = <T extends HTMLElement>(element: T, value: string) => { element.setAttribute("role", value); return element; };
  const titles = [...deviceColumns(m), ...(ignored ? [""] : [])];
  const header = role(role(table.createTHead(), "rowgroup").insertRow(), "row");
  // A new device can be ticked, for one answer to several; a question about a report cannot.
  const ticks = actions.ticks, tickable = (entry: InventoryEntry) => !!ticks && !entry.item.node;
  const box = (label: string, keys: string[], on: boolean) => {
    const input = document.createElement("input");
    input.type = "checkbox";
    input.checked = on;
    input.setAttribute("aria-label", label);
    input.onchange = () => ticks!.set(keys, input.checked);
    return input;
  };
  if (ticks) {
    const cell = role(document.createElement("td"), "cell"), keys = [...new Set(entries.filter(tickable).map(entry => entry.item.key))];
    cell.className = "inventory-tick";
    if (keys.length) {
      const all = box(m.workshop.select_all, keys, keys.every(key => ticks.has(key)));
      all.indeterminate = !all.checked && keys.some(key => ticks.has(key));
      cell.append(all);
    }
    header.append(cell);
  }
  for (const title of titles) {
    // The commands of a line name themselves: their column has no title to read.
    const cell = title ? role(document.createElement("th"), "columnheader") : role(document.createElement("td"), "cell");
    if (cell instanceof HTMLTableCellElement && title) cell.scope = "col";
    cell.textContent = title;
    header.append(cell);
  }
  const body = role(table.createTBody(), "rowgroup");

  const line = (entry: InventoryEntry, grouped = false) => {
    const {item, shown} = entry;
    const row = role(document.createElement("tr"), "row");
    row.className = "inventory-line";
    if (grouped) row.dataset.grouped = "";
    const cell = (name: string, ...content: (string | Node)[]) => {
      const made = role(row.insertCell(), "cell");
      made.className = "inventory-" + name;
      made.append(...content);
      return made;
    };
    if (ticks) {
      cell("tick", ...(tickable(entry) ? [box(fillText(m.workshop.select_row, {name: shown.name}), [item.key], ticks.has(item.key))] : []));
      row.toggleAttribute("data-selected", tickable(entry) && ticks.has(item.key));
    }
    const quiet = (text: string, name = "") => {
      const note = document.createElement("span");
      note.className = ("inventory-quiet " + name).trim();
      note.textContent = text;
      return note;
    };
    const button = inventoryButton(listedName(shown.name), () => actions.open(entry));
    button.className = "inventory-name";
    button.dataset.item = item.key;
    button.dataset.line = inventoryLineKey(entry);
    const maker = inventoryMaker(shown, m), sources = actions.sourceNames(shown), hidden = privateAddresses(shown);
    // Under the name, what tells the device apart: its maker, with where that comes from.
    const told = maker.name + (maker.name && maker.origin ? " (" + maker.origin + ")" : "");
    // Without its columns, the line says the same under its name: the address first, and that it is made up.
    const folded = document.createElement("span"), address = document.createElement("span");
    folded.className = "inventory-folded";
    address.className = "inventory-address";
    address.textContent = inventoryAddress(shown);
    folded.append(address, quiet([hidden ? m.panel_tasks.private_address : "",
      sources.length ? fillText(words.seen_by, {names: sources.join(", ")}) : ""].filter(Boolean).join(" · ")));
    folded.append(deviceState(ignored ? "ignore" : "sort", m));
    if (entry.question) folded.append(quiet(entry.question, "inventory-question"));
    // What no column holds: a name a probe obtained, and where an ignored device without a record comes from.
    const notes = [told, inventoryProbeLine(shown, m.panel_tasks.name_line, actions.probeName),
      ignored && !item.node ? m.panel_tasks.excluded_line : ""].filter(Boolean);
    cell("device", button, ...notes.map(note => quiet(note, "inventory-note-line")), folded);
    // The first address of each kind, and how many others the device has.
    const more = (values: string[]) => values.length > 1 ? [" ", quiet("+" + number(values.length - 1))] : [];
    const ip = document.createElement("span"), mac = document.createElement("small");
    ip.className = "inventory-ip";
    ip.append(shown.ips[0] ?? "—", ...more(shown.ips));
    mac.className = "inventory-mac";
    mac.append(shown.macs[0] ? macLabel(shown.macs[0]) : "—", ...more(shown.macs), ...(hidden ? [quiet(" · " + words.private)] : []));
    cell("addresses", ip, mac);
    // A device without a record hangs from nothing yet.
    cell("parent", "—");
    cell("tracking", deviceState(ignored ? "ignore" : "sort", m), ...(entry.question ? [quiet(entry.question, "inventory-question")] : []));
    cell("seen", sources.join(" · ") || "—");
    if (ignored) cell("actions", inventoryButton(m.record.unignore, () => actions.restore(entry)), inventoryButton(m.removal.menu, () => actions.remove(entry)));
    // The whole line opens the record, as a shortcut of the mouse: its name is the control the keyboard reaches.
    row.onclick = event => {
      if (event.target instanceof Element && event.target.closest("button,input,.inventory-tick")) return;
      if (getSelection()?.toString()) return;
      actions.open(entry);
    };
    return row;
  };

  // A device that changes its private MAC address shows up once per address: records that only
  // carry private addresses and share a name are gathered under one line, which unfolds them.
  const gathered = (entry: InventoryEntry) => entry.fresh || !asked ? gatheredName(entry) : "";
  const groups = new Map<string, InventoryEntry[]>();
  for (const entry of entries) {
    const name = gathered(entry);
    if (name) groups.set(name, [...groups.get(name) ?? [], entry]);
  }
  for (const entry of entries) {
    const name = gathered(entry), members = groups.get(name) ?? [entry];
    if (members.length < 2) { body.append(line(entry)); continue; }
    if (members[0] !== entry) continue;
    const lines = members.map(member => line(member, true));
    const row = role(document.createElement("tr"), "row"), cell = role(row.insertCell(), "cell");
    row.className = "inventory-private-group";
    cell.colSpan = titles.length + (ticks ? 1 : 0);
    const fold = inventoryButton(entry.item.name + " · " + fillText(m.panel_tasks.private_addresses, {count: number(members.length)}), () => {
      const open = fold.getAttribute("aria-expanded") !== "true";
      if (open) actions.unfolded.add(name);
      else actions.unfolded.delete(name);
      show(open);
    });
    const show = (open: boolean) => {
      fold.setAttribute("aria-expanded", String(open));
      for (const each of lines) each.hidden = !open;
    };
    if (members.some(member => member.item.key === actions.opened || ticks?.has(member.item.key))) actions.unfolded.add(name);
    show(actions.unfolded.has(name));
    cell.append(fold);
    body.append(row, ...lines);
  }
  return table;
}
