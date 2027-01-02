// Administration, the network workshop: what to do, the devices and what to import, each in its own
// section of one sub-navigation.
// The workshop reads the published snapshot; every write goes through the integration's
// admin commands or its native options flow, never around them.

type WorkshopTab = "todo" | "equipment" | "import";
const workshopTabs: WorkshopTab[] = ["todo", "equipment", "import"];

interface AdminWorkshopHost {
  /** Another section, or the devices to sort: the address follows before the page is drawn, with a step of the history when a command asked. */
  moved(step: boolean): void;
  hass(): TopologyHass | undefined;
  snapshot(): Snapshot | undefined;
  messages(): TopologyMessages;
  language(): string;
  timeZone(): string | undefined;
  plural(forms: PluralForms, count: number): string;
  /** Opens a native options form in the panel, an equipment by its UUID or a panel step; `first` answers its first form, as a choice already made here. */
  openOptions(target: string, title: string, saved?: () => void, first?: Record<string, unknown>): void;
  /** Opens the record of one equipment over the page, on one of its tabs when `tab` names it. */
  openNode(nodeId: string, tab?: RecordTab): void;
  /** The choice of a duration, then the maintenance of these equipment, or of the whole network when none is named. */
  quickMaintenance(nodeIds?: string[]): void;
  setSwitchedOff(nodeId: string, enabled: boolean): Promise<boolean>;
  showToast(text: string, follow?: {label: string; onClick: () => void}): void;
  waitingNodeIds(): string[];
  openWaitingPlacement(ids: string[]): void;
  /** Asks which records are the access points a router names. */
  openAccessPoints(questions: UnknownAccessPoint[]): void;
  /** Opens the radios and networks of an access point, router or gateway. */
  openRadios(nodeId: string): void;
  /** Opens what the address plans contradict, as a window over Administration. */
  openPlanFindings(): void;
  /** Opens the window that says how the given equipment get their address. */
  openAssignment(nodeIds: string[]): void;
  /** Opens the window that removes equipment, with what depends on it. */
  removeEquipment(request: RemovalRequest): void;
  openPlacement(): void;
  /** The list of devices, which the Devices section shows: its states, its tools and its records. */
  devices(): NetworkInventory;
  /** The inventory was read again: what shows its devices to sort outside Administration follows. */
  devicesRead(): void;
  openInconsistencies(): void;
  sourcesSummary(): string;
  sourcesNeedAttention(): boolean;
  openSources(): void;
  agentsSummary(): string;
  agentsNeedAttention(): boolean;
  openAgents(): void;
  /** Asks what a network that an agent stands on is. */
  openAgentNetwork(agent: AgentRow, network: AgentNetwork): void;
  /** The alert settings, over Administration. */
  openAlerts(): void;
  /** Home Assistant's own notification drawer. */
  openNotifications(): void;
  /** The YAML import and export section, shown under Import and backup. */
  yaml(): HTMLElement;
  /** A local file chosen for import: the YAML section previews it. */
  importFile(text: string): void;
}

/** The bundled native label of a form value (equipment type, presence source). */
function nativeValue(language: string, value: string | undefined) {
  if (!value) return "";
  const catalog = mergeFormCatalogs[topologyCatalogLanguage(topologyLocale(language).language) ?? "en"];
  return catalog?.values[value] ?? value;
}

/** The equipment from the root to the clients: each parent before what it carries. */
function treeOrder(nodes: TopologyNode[], language: string) {
  const ids = new Set(nodes.map(node => node.node_id));
  const children = new Map<string, TopologyNode[]>();
  const tops: TopologyNode[] = [];
  for (const node of nodes) {
    if (node.parent_id && ids.has(node.parent_id)) children.set(node.parent_id, [...children.get(node.parent_id) ?? [], node]);
    else tops.push(node);
  }
  const infrastructure = ["gateway", "router", "switch", "access_point"];
  const rank = (node: TopologyNode) => (node.is_root ? 0 : children.has(node.node_id) ? 1
    : infrastructure.includes(node.node_type ?? "") ? 2 : 3);
  const byName = (a: TopologyNode, b: TopologyNode) => rank(a) - rank(b) || a.name.localeCompare(b.name, language, {numeric: true});
  const ordered: {node: TopologyNode; depth: number}[] = [];
  const visit = (node: TopologyNode, depth: number) => {
    ordered.push({node, depth});
    for (const child of (children.get(node.node_id) ?? []).sort(byName)) visit(child, depth + 1);
  };
  for (const node of tops.sort(byName)) visit(node, 0);
  return ordered;
}

/** A part of the configured equipment the list shows alone: what is paused on purpose, or what is to place. */
type EquipmentPart = "paused" | "place";

class AdminWorkshop {
  readonly element = document.createElement("div");
  private nav = document.createElement("div");
  private tabs = document.createElement("div");
  // The devices to sort, counted beside their section: the one command that opens the list on them.
  private sorting = document.createElement("button");
  panels = new Map<WorkshopTab, HTMLElement>();
  private buttons = new Map<WorkshopTab, HTMLButtonElement>();
  private tab: WorkshopTab = "todo";
  private selected = new Set<string>();
  // Which of the configured equipment the table lists: all of them, the paused ones or those to place.
  private listed?: EquipmentPart;
  private readonly bar: SelectionBar;
  private readonly updates: EquipmentUpdates;
  // The finding of To do whose window is open, which follows the network; `card` when the window holds the card of the one about that.
  finding?: {key: TodoKey; shell: DialogShell; card?: {about?: string}};
  private dialog?: DialogShell;
  private trackingEffect?: SettingEffect;
  private fileInput = document.createElement("input");

  constructor(readonly host: AdminWorkshopHost) {
    this.element.className = "nc-workshop";
    this.updates = new EquipmentUpdates(host, () => this.renderEquipment());
    // The list of devices asks the tree of the configured equipment, and their updates, of this workshop.
    this.bar = new SelectionBar(() => host.messages(), () => host.language(), () => this.element.getRootNode() as Node);
    host.devices().configured = {
      count: (term, part) => this.matching(term, part).shown.length + (part === "paused" && !term && host.snapshot()?.global_maintenance ? 1 : 0),
      // Before the first revision there is no equipment to list yet.
      table: (term, part) => this.host.snapshot() ? this.equipmentTable(term, part) : document.createElement("div"),
      updates: term => {
        const named = new Set(this.matching(term).shown.map(({node}) => node.node_id));
        return {waiting: this.updates.waiting(named), view: () => this.updates.draw(named)};
      },
      add: () => this.host.openOptions("add_node", this.host.messages().workshop.add_blank),
      unseen: () => this.unseenIgnored(),
      changed: () => {
        if (this.host.snapshot()) this.drawNavigation(this.host.snapshot()!);
        this.host.devicesRead();
      },
    };
    this.updates.focusDevice = index => this.panels.get("equipment")!
      .querySelectorAll<HTMLElement>('[data-group="unknown"] .update-device')[index]?.focus();
    this.nav.className = "nc-workshop-nav";
    this.tabs.className = "nc-workshop-tabs";
    this.tabs.setAttribute("role", "tablist");
    this.sorting.type = "button";
    this.sorting.className = "nc-workshop-sort";
    this.sorting.onclick = () => this.openSorting();
    this.nav.append(this.tabs, this.sorting);
    for (const tab of workshopTabs) {
      const button = document.createElement("button");
      button.type = "button";
      button.setAttribute("role", "tab");
      button.id = "nc-workshop-tab-" + tab;
      button.dataset.tab = tab;
      button.onclick = () => this.show(tab);
      const panel = document.createElement("section");
      panel.className = "nc-workshop-panel";
      panel.dataset.tab = tab;
      panel.setAttribute("role", "tabpanel");
      panel.setAttribute("aria-labelledby", button.id);
      this.buttons.set(tab, button);
      this.panels.set(tab, panel);
      this.tabs.append(button);
    }
    // Arrow keys move between the sections, as in any tab list, without a step of the history for each.
    this.tabs.addEventListener("keydown", event => {
      const step = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
      if (!step) return;
      const index = (workshopTabs.indexOf(this.tab) + step + workshopTabs.length) % workshopTabs.length;
      event.preventDefault();
      this.show(workshopTabs[index], false);
      this.buttons.get(workshopTabs[index])?.focus();
    });
    // The list of devices stands in its section from the start: its windows open over any tab, from the page it is in.
    this.panels.get("equipment")!.append(host.devices().element);
    this.fileInput.type = "file";
    this.fileInput.accept = ".yaml,.yml,text/yaml,application/yaml,text/plain";
    this.fileInput.hidden = true;
    this.fileInput.addEventListener("change", () => void this.readFile());
    this.element.append(this.nav, ...this.panels.values(), this.fileInput);
  }

  get current() { return this.tab; }

  /** Places the YAML section in Import and backup once the panel has built it. */
  mount() {
    this.panels.get("import")!.append(this.host.yaml());
  }

  /** Opens one section; `step` when it is one the reader comes back from. */
  show(tab: WorkshopTab, step = true) {
    this.tab = tab;
    console.debug("[ha_network_center] Opened an Administration section: section=%s", tab);
    this.host.moved(step);
    this.update();
  }

  /** Chooses the section an address names, when there is one of that name: the next drawing shows it. */
  settle(section: string) {
    this.tab = workshopTabs.find(tab => tab === section) ?? this.tab;
  }

  /** Opens the devices to sort, whatever the list showed: what their count announces. The section itself opens on the state it was left on. */
  private openSorting() {
    this.host.devices().settle("sort", true);
    this.show("equipment");
  }

  /** Redraws the navigation and the open section from the current snapshot. */
  update() {
    const snapshot = this.host.snapshot();
    this.element.hidden = !snapshot;
    if (!snapshot) return;
    // The count of the devices to sort comes from the inventory, read once per visit. Their list
    // reads it each time it comes into view.
    const devices = this.host.devices();
    devices.localize(this.host.messages());
    if (this.tab === "equipment") devices.open = true;
    else {
      devices.open = false;
      devices.readOnce();
    }
    this.drawNavigation(snapshot);
    if (this.tab === "todo") this.renderTodo();
    else if (this.tab === "equipment") this.renderEquipment();
    else this.renderImport();
    this.drawFinding(snapshot);
  }

  /** The sections, with what each one holds that waits: how much there is to do, how many devices are to sort. */
  private drawNavigation(snapshot: Snapshot) {
    const w = this.host.messages().workshop;
    const number = (count: number) => count.toLocaleString(this.host.language());
    const todo = this.findings(snapshot).length, sorting = this.host.devices().waiting;
    const badges: Partial<Record<WorkshopTab, string>> = {todo: todo ? number(todo) : ""};
    this.sorting.hidden = !sorting;
    writeText(this.sorting, sorting ? fillText(this.host.messages().workflow.to_sort_count, {count: number(sorting)}) : "");
    for (const tab of workshopTabs) {
      const button = this.buttons.get(tab)!;
      const label = document.createElement("span");
      label.textContent = w.tabs[tab];
      button.replaceChildren(label);
      if (badges[tab]) {
        const count = document.createElement("span");
        count.className = "nc-workshop-count";
        count.textContent = badges[tab]!;
        count.toggleAttribute("data-alert", tab === "todo");
        button.append(count);
      }
      const selected = tab === this.tab;
      button.setAttribute("aria-selected", String(selected));
      button.tabIndex = selected ? 0 : -1;
      this.panels.get(tab)!.hidden = !selected;
    }
  }

  // ── To do ──────────────────────────────────────────────────────────────────────

  dialogShell() {
    return this.dialog ??= new DialogShell("workshop-dialog", this.host.messages().record.close);
  }

  // ── Equipment ──────────────────────────────────────────────────────────────────

  /** Home Assistant told something new: the updates in view follow it. */
  followStates() {
    if (this.tab === "equipment") this.updates.follow();
  }

  /** How the presence of an equipment is read, in words. */
  private presenceLabel(node: TopologyNode) {
    const w = this.host.messages().workshop;
    const setup = node.setup;
    const kind = setup?.presence ?? "none";
    const base = kind === "none" ? w.presence_none : kind === "tracker" ? w.presence_tracker
      : kind === "internal_ping" || kind === "ping_entity" ? w.presence_ping
      : kind === "children" ? w.presence_children : kind === "device" ? w.presence_device
      : nativeValue(this.host.language(), kind);
    return setup?.services ? base + " " + this.host.plural(pluralForms(w, "services"), setup.services) : base;
  }

  private chips(node: TopologyNode) {
    const w = this.host.messages().workshop;
    const language = this.host.language();
    const setup = node.setup;
    const chips: string[] = [];
    if (setup?.critical) chips.push(w.chip_critical);
    if (setup?.absence_alert_minutes) chips.push(fillText(w.chip_absence, {minutes: durationText(language, setup.absence_alert_minutes * 60, {exact: true})}));
    if (setup?.intermittent) chips.push(w.chip_intermittent);
    if (setup?.grace_period != null) chips.push(fillText(w.chip_grace, {seconds: durationText(language, setup.grace_period, {exact: true})}));
    return chips;
  }

  /** Where a record hangs: a parentless record that carries others is the Internet access. */
  private parentLabel(node: TopologyNode, names: Map<string, string>, parents: Set<string>) {
    const m = this.host.messages();
    const w = m.workshop;
    const language = this.host.language();
    if (!node.parent_id && (node.is_root || parents.has(node.node_id))) return {text: m.link_options.internet, warning: false};
    if (!node.parent_id || !names.has(node.parent_id)) {
      // No declared parent: the column names where an observation places the record (the
      // access point and the origin of that placement), or the network of its router, as
      // the Wi-Fi tab does. Only a record nothing places reads as not placed.
      const origins = m.wifi_groups;
      const seen: [string | null | undefined, string][] = node.link === "wired" ? [] : [
        [node.observed_wifi_parent_id, origins.origin_observed], [node.estimated_wifi_parent_id, origins.origin_estimated],
        [node.last_wifi_parent_id, origins.origin_last_known]];
      for (const [id, origin] of seen) if (id && names.has(id)) return {text: names.get(id) + " · " + origin, warning: false};
      if (node.network_router_id && names.has(node.network_router_id)) {
        return {text: fillText(seenWired(node) ? w.parent_network_wired : w.parent_network, {name: names.get(node.network_router_id)!}),
          warning: !node.access_point_unknown};
      }
      return {text: w.unplaced, warning: true};
    }
    const links: Record<string, string> = m.link_options;
    const link = links[node.link ?? "unknown"] ?? links.unknown;
    const speed = node.link === "wired" && node.speed_mbps ? rateText(language, node.speed_mbps) : "";
    return {text: [names.get(node.parent_id), [node.link === "wired" ? link.toLocaleLowerCase(language) : link, speed].filter(Boolean).join(" ")].join(" · "), warning: false};
  }

  /** Whether the list of the configured devices shows the line of this equipment now. */
  listsDevice(nodeId: string) {
    return !!this.panels.get("equipment")!.querySelector('.nc-row[data-node="' + CSS.escape(nodeId) + '"]')?.getClientRects().length;
  }

  /**
   * Gives the focus back to the line of an equipment once its record closes: its name, or the
   * cell that says who sees it when that cell opened the record (`seen`).
   */
  focusDevice(nodeId: string, seen: boolean) {
    this.update();
    const row = this.panels.get("equipment")!.querySelector<HTMLElement>('.nc-row[data-node="' + CSS.escape(nodeId) + '"]');
    (row?.querySelector<HTMLElement>(seen ? ".nc-seen-by" : ".nc-cell-name .nc-link") ?? row?.querySelector<HTMLElement>(".nc-cell-name .nc-link"))
      ?.focus({preventScroll: true});
  }

  private renderEquipment() {
    if (!this.host.snapshot() || this.tab !== "equipment") return;
    this.updates.read();
    // The section is the list of devices, drawn again at each revision and at each tick of a box,
    // the control in use keeping the focus.
    this.host.devices().redraw();
  }

  /** The equipment nothing says where it is attached, and what waits for the answer to its link. */
  toPlace(snapshot: Snapshot) {
    return new Set([...this.host.waitingNodeIds(), ...snapshot.nodes.filter(node => node.link_to_specify).map(node => node.node_id)]);
  }

  /** The configured equipment the words name, from the root to the clients, with all of them for the footer; `part` keeps the paused ones or those to place. */
  private matching(term: string, part?: EquipmentPart) {
    const snapshot = this.host.snapshot(), language = this.host.language(), devices = this.host.devices();
    const waiting = snapshot && part === "place" ? this.toPlace(snapshot) : undefined;
    const every = treeOrder(snapshot?.nodes ?? [], language);
    // Apart from what it hangs from, an equipment stands at the edge of the list.
    const ordered = part ? every.filter(({node}) => part === "paused" ? equipmentPause(node) : waiting?.has(node.node_id)).map(({node}) => ({node, depth: 0})) : every;
    // A search looks where the columns show: the name, the room, the addresses, the role, and who sees the equipment.
    const shown = term ? ordered.filter(({node}) => [node.name, node.organization?.area, node.ip, macText(node), nativeValue(language, node.node_type),
      ...(devices.seenBy(node.node_id)?.names ?? [])].some(value => value && searchable(value).includes(term))) : ordered;
    return {ordered, shown};
  }

  /**
   * The table of the configured equipment, under the columns of the list of devices: one row per
   * record, selection first, then the bar of what the selected rows can do together. `part` lists
   * the paused ones or those to place alone: another part starts without a selection, so that a
   * command never reaches a line out of sight.
   */
  private equipmentTable(term: string, part?: EquipmentPart) {
    const snapshot = this.host.snapshot()!;
    const m = this.host.messages();
    const w = m.workshop;
    const language = this.host.language();
    const devices = this.host.devices();
    const names = new Map(snapshot.nodes.map(node => [node.node_id, node.name]));
    const parents = new Set(snapshot.nodes.map(node => node.parent_id).filter((id): id is string => !!id));
    if (part !== this.listed) this.selected.clear();
    this.listed = part;
    const {ordered, shown} = this.matching(term, part);
    const listed = new Set(ordered.map(({node}) => node.node_id));
    for (const id of [...this.selected]) if (!listed.has(id)) this.selected.delete(id);
    // Selection bar: what the selected rows can do together. It follows the table in the page.
    const chosen = ordered.map(({node}) => node).filter(node => this.selected.has(node.node_id));
    // A new maintenance is offered for the selected records it pauses something for: observed equipment
    // alone opens no incident, and one already in maintenance is extended or ended instead.
    const pausable = chosen.filter(node => equipmentPause(node) !== "maintenance" && maintenancePauses(snapshot.nodes, node.node_id)).map(node => node.node_id);
    const toPlace = this.toPlace(snapshot), waiting = chosen.filter(node => toPlace.has(node.node_id)).map(node => node.node_id);
    const inView = new Set(shown.map(({node}) => node.node_id));
    const bar = this.bar.draw(chosen.map(node => ({id: node.node_id, name: node.name, address: equipmentAddress(m, node), hidden: !inView.has(node.node_id)})), [
      ...this.pauseCommands(chosen),
      ...(waiting.length ? [{label: m.waiting_placement.todo_place, ids: waiting, run: (ids: string[]) => this.host.openWaitingPlacement(ids)}] : []),
      {label: w.move, hint: m.selection.move, run: ids => this.openMove(new Set(ids), true)},
      {label: w.tracking, hint: m.selection.tracking, run: ids => this.openTracking(new Set(ids))},
      // How the selected equipment get their address: reserved on the router, set on the equipment, or
      // dynamic; and a maintenance. What is paused leaves the room to what ends its pause.
      ...(part !== "paused" ? [{label: m.plan.assign_action, hint: m.selection.address, run: (ids: string[]) => this.host.openAssignment(ids)}] : []),
      ...(part !== "paused" && pausable.length ? [{label: w.maintenance, hint: m.selection.maintenance, ids: pausable, run: (ids: string[]) => this.host.quickMaintenance(ids)}] : []),
      {label: m.removal.menu, hint: m.selection.remove, danger: true, run: ids => this.host.removeEquipment({nodeIds: ids})},
    ], ids => { this.selected = new Set(ids); this.renderEquipment(); });
    // The table: one row per record, selection first; the name opens its record.
    const table = document.createElement("div");
    table.className = "nc-table";
    table.setAttribute("role", "table");
    table.setAttribute("aria-label", w.equipment_title);
    const head = document.createElement("div");
    head.className = "nc-row nc-row-head";
    head.setAttribute("role", "row");
    const all = document.createElement("input");
    all.type = "checkbox";
    all.setAttribute("aria-label", w.select_all);
    all.checked = shown.length > 0 && shown.every(({node}) => this.selected.has(node.node_id));
    all.indeterminate = !all.checked && shown.some(({node}) => this.selected.has(node.node_id));
    all.onchange = () => {
      for (const {node} of shown) if (all.checked) this.selected.add(node.node_id); else this.selected.delete(node.node_id);
      this.renderEquipment();
    };
    const cell = (text: string | HTMLElement, role = "cell", className = "") => {
      const element = document.createElement("div");
      element.setAttribute("role", role);
      if (className) element.className = className;
      element.append(text);
      return element;
    };
    head.append(cell(all, "columnheader"), ...deviceColumns(m).map(title => cell(title, "columnheader")));
    table.append(head);
    for (const {node, depth} of shown) {
      const row = document.createElement("div");
      row.className = "nc-row";
      row.setAttribute("role", "row");
      row.dataset.node = node.node_id;
      row.toggleAttribute("data-selected", this.selected.has(node.node_id));
      const check = document.createElement("input");
      check.type = "checkbox";
      check.checked = this.selected.has(node.node_id);
      check.setAttribute("aria-label", fillText(w.select_row, {name: node.name}));
      check.onchange = () => {
        if (check.checked) this.selected.add(node.node_id); else this.selected.delete(node.node_id);
        this.renderEquipment();
      };
      const name = document.createElement("button");
      name.type = "button";
      name.className = "nc-link";
      name.textContent = node.name;
      // The name opens the record, and so does a press anywhere else on the line: the record edits the equipment.
      name.onclick = () => this.host.openNode(node.node_id);
      row.onclick = event => {
        if (event.target instanceof Element && event.target.closest("button,input,label")) return;
        this.host.openNode(node.node_id);
      };
      const kind = document.createElement("small");
      // Role and room: the addresses have their own column.
      kind.textContent = [nativeValue(language, node.node_type ?? "device"), node.organization?.area].filter(Boolean).join(" · ");
      const device = cell(name, "cell", "nc-cell-name");
      device.style.setProperty("--depth", String(Math.min(depth, 6)));
      device.append(kind);
      const parent = this.parentLabel(node, names, parents);
      const parentCell = cell(parent.text, "cell", "nc-cell-parent");
      parentCell.toggleAttribute("data-warning", parent.warning);
      // The first address of each kind, as the other states of the list write them.
      const macs = node.mac_addresses ?? [];
      const ip = document.createElement("span"), mac = document.createElement("small");
      // An equipment declared without a network address says so, once: it lacks none.
      const bare = node.unmanaged && !node.ip && !macs.length;
      ip.textContent = node.ip ?? (bare ? m.addresses.no_address : w.none);
      mac.textContent = bare ? "" : macs.length ? macLabel(macs[0]) + (macs.length > 1 ? " +" + (macs.length - 1).toLocaleString(language) : "") : w.none;
      const addresses = cell(ip, "cell", "nc-cell-addresses");
      addresses.append(mac);
      // The tracking as a state, then how the presence is read and the settings of its own. What pauses
      // the equipment on purpose stands in its place, with its end.
      const pause = equipmentPause(node);
      const tracking = cell(deviceState(pause ?? (node.setup?.tracking === "observe" ? "observe" : node.setup?.tracking === "ignore" ? "ignore" : "supervise"), m),
        "cell", "nc-cell-tracking");
      const how = document.createElement("small");
      how.textContent = pause ? this.pauseLine(node, snapshot.nodes)
        : [fillText(w.presence_line, {source: this.presenceLabel(node)}), ...this.chips(node)].join(" · ");
      tracking.append(how);
      // Who sees the equipment, once the inventory was read: the way to its tracking and its reports.
      const seen = devices.seenBy(node.node_id);
      const seenCell = cell("", "cell", "nc-cell-seen");
      if (seen) {
        const told = [...seen.names, seen.reports ? this.host.plural(pluralForms(m.record, "reports_attached"), seen.reports) : ""].filter(Boolean).join(" · ");
        const open = document.createElement("button");
        open.type = "button";
        open.className = "nc-link nc-seen-by";
        open.textContent = told || w.none;
        // What the cell opens, then whom it concerns and what it says.
        open.setAttribute("aria-label", [m.record_tabs.tracking, node.name, told].filter(Boolean).join(" · "));
        open.onclick = () => this.host.openNode(node.node_id, "tracking");
        seenCell.append(open);
      } else seenCell.textContent = w.none;
      row.append(cell(check), device, addresses, parentCell, tracking, seenCell);
      table.append(row);
    }
    const footer = document.createElement("p");
    footer.className = "nc-table-footer";
    footer.textContent = !shown.length && term ? fillText(w.empty_search, {query: term})
      : part && !ordered.length ? part === "paused" ? w.nothing_paused : m.workflow.none_to_place
        : fillText(w.table_footer, {shown: shown.length.toLocaleString(language), total: snapshot.nodes.length.toLocaleString(language)});
    // Under the table, what acts on devices named another way than by ticking them: a pasted list of addresses.
    const beyond = document.createElement("div");
    beyond.className = "nc-table-beyond";
    const pasted = actionButton(m.placement.attach_from_list, "quiet", () => this.host.openPlacement());
    pasted.setAttribute("aria-haspopup", "dialog");
    beyond.append(pasted);
    const box = document.createElement("div");
    box.className = "nc-table-box";
    // The maintenance of the whole network, which is no device, stands under the paused ones.
    box.append(...(shown.length ? [table] : []), bar, footer, part === "paused" ? this.networkPause(snapshot) : beyond);
    return box;
  }

  /** These records and everything below them: none of these can become their parent. */
  blockedParents(nodes: TopologyNode[], targets: ReadonlySet<string>) {
    const blocked = new Set(targets);
    let grew = true;
    while (grew) {
      grew = false;
      for (const node of nodes) {
        if (node.parent_id && blocked.has(node.parent_id) && !blocked.has(node.node_id)) { blocked.add(node.node_id); grew = true; }
      }
    }
    return blocked;
  }

  /** Opens the attachment dialog for these records, from the device record: the selection of the table is left as it is. */
  attach(ids: string[]) {
    this.openMove(new Set(ids));
  }

  /** Opens the attachment dialog for these records; `ticked` when they are those of the table, which the move then unticks. */
  private openMove(targets: ReadonlySet<string>, ticked = false) {
    const snapshot = this.host.snapshot();
    if (!snapshot || !targets.size) return;
    const m = this.host.messages();
    const w = m.workshop;
    const language = this.host.language();
    const shell = this.dialogShell();
    const count = targets.size;
    shell.setHeader({icon: "mdi:file-tree-outline", title: this.host.plural(pluralForms(w, "move_title"), count)});
    const blocked = this.blockedParents(snapshot.nodes, targets);
    const parent = document.createElement("select");
    parent.add(new Option(w.move_root, ""));
    for (const {node, depth} of treeOrder(snapshot.nodes, language)) {
      if (blocked.has(node.node_id)) continue;
      parent.add(new Option(" ".repeat(Math.min(depth, 6)) + node.name, node.node_id));
    }
    // The dialog opens on where the records are: their parent, when they share one.
    const parents = new Set(snapshot.nodes.filter(node => targets.has(node.node_id)).map(node => node.parent_id ?? ""));
    // Where each record is attached as the dialog opens: the move is refused if another window changed it since.
    const previous = Object.fromEntries(snapshot.nodes.filter(node => targets.has(node.node_id))
      .map(node => [node.node_id, attachmentSeen(node)]));
    if (parents.size === 1) parent.value = [...parents][0];
    let link = "keep";
    const links: Record<string, string> = m.link_options;
    const types = new Map(snapshot.nodes.map(node => [node.node_id, node.node_type]));
    const linkChoice = document.createElement("div");
    const hint = document.createElement("p");
    hint.className = "nc-field-help";
    // A switch has no radio: under one, the Wi-Fi link is not offered, and the dialog says so.
    const drawLinks = () => {
      const wiredOnly = types.get(parent.value) === "switch";
      if (wiredOnly && link === "wifi") link = "wired";
      linkChoice.replaceChildren(shellSegmented(w.move_link, [
        {value: "keep", label: w.keep_link}, {value: "wired", label: links.wired},
        {value: "wifi", label: links.wifi, unavailable: wiredOnly},
      ], link, value => { link = value; }));
      hint.textContent = wiredOnly ? w.move_hint + " " + w.move_wired_only : w.move_hint;
    };
    parent.onchange = drawLinks;
    drawLinks();
    shell.clearBanner();
    shell.body.replaceChildren(shellField(w.move_parent, parent), shellField(w.move_link, linkChoice), hint);
    shell.setActions([
      {label: m.placement.close, kind: "secondary", onClick: () => shell.requestClose()},
      {label: w.move_action, kind: "primary", onClick: () => void this.applyBulk(shell, targets,
        {parent_id: parent.value || null, ...(link !== "keep" ? {link} : {}), previous},
        this.host.plural(pluralForms(w, "moved"), count), ticked)},
    ]);
    shell.onClosed = undefined;
    shell.show(this.element.getRootNode() as Node);
  }

  private openTracking(targets: ReadonlySet<string>) {
    if (!targets.size) return;
    const m = this.host.messages();
    const w = m.workshop;
    const r = m.record;
    const shell = this.dialogShell();
    const count = targets.size;
    shell.setHeader({icon: "mdi:eye-check-outline", title: this.host.plural(pluralForms(w, "tracking_title"), count)});
    // The dialog opens on the current tracking; a mixed selection opens on none, and
    // nothing can be applied before a choice is made.
    const current = new Set((this.host.snapshot()?.nodes ?? []).filter(node => targets.has(node.node_id))
      .map(node => node.setup?.tracking ?? "supervise"));
    const opened = current.size === 1 ? [...current][0] : "";
    let tracking: string = opened;
    const effect = document.createElement("p");
    effect.className = "nc-field-help";
    const effects: Record<string, string> = {supervise: r.supervise_effect, observe: r.observe_effect, ignore: r.ignore_effect};
    effect.textContent = effects[tracking] ?? "";
    // The tracking about to be applied says which incidents it will open or close.
    const announce = this.trackingEffect ??= new SettingEffect(shell);
    const names = new Map((this.host.snapshot()?.nodes ?? []).map(node => [node.node_id, node.name]));
    const announced = () => {
      const hass = this.host.hass();
      if (!hass || !tracking || tracking === opened) announce.clear();
      else announce.askSelection(hass, m, [...targets].sort(), tracking, id => names.get(id) ?? id);
    };
    announce.clear();
    const actions = () => shell.setActions([
      {label: m.placement.close, kind: "secondary", onClick: () => shell.requestClose()},
      {label: w.tracking_action, kind: "primary", disabled: !tracking, onClick: () => void this.applyBulk(shell, targets, {tracking},
        this.host.plural(pluralForms(w, "tracked"), count), true)},
    ]);
    const segments = shellSegmented(w.col_tracking, [
      {value: "supervise", label: m.inventory.supervise}, {value: "observe", label: r.observe_short},
      {value: "ignore", label: m.inventory.ignore},
    ], tracking, value => { tracking = value; effect.textContent = effects[value]; actions(); announced(); });
    shell.clearBanner();
    shell.body.replaceChildren(segments, effect);
    actions();
    // The shell serves the other windows of the workshop: the announcement leaves with this one.
    shell.onClosed = () => announce.clear();
    shell.show(this.element.getRootNode() as Node);
  }

  private async applyBulk(shell: DialogShell, targets: ReadonlySet<string>, change: Record<string, unknown>, done: string, ticked: boolean) {
    const hass = this.host.hass();
    const w = this.host.messages().workshop;
    if (!hass) return;
    shell.setBusy(true);
    shell.clearBanner();
    try {
      await hass.callWS({type: "ha_network_center/update_nodes", node_ids: [...targets], ...change});
      console.info("[ha_network_center] Applied a change to selected equipment: count=%d, fields=%s",
        targets.size, Object.keys(change).filter(key => key !== "previous").join(","));
      shell.dialog.close();
      // A change made from a device record leaves the selection of the table as it is.
      if (ticked) for (const id of targets) this.selected.delete(id);
      this.host.showToast(done);
      this.update();
    } catch (error) {
      const code = requestErrorCode(error);
      console.warn("[ha_network_center] Change to selected equipment refused: code=%s", code);
      shell.showBanner("warning", this.host.messages().record.conflict_title,
        code === "in_use" ? w.in_use : code === "invalid_topology" ? w.invalid_move
          : code === "settings_changed" ? w.move_changed : DENIED_REFUSALS.has(code) ? w.denied : w.failed);
    } finally { shell.setBusy(false); }
  }

  // ── Import and backup ──────────────────────────────────────────────────────────

  private renderImport() {
    const panel = this.panels.get("import")!;
    const m = this.host.messages();
    const w = m.workshop;
    const yaml = this.host.yaml();
    if (yaml instanceof HTMLDetailsElement) yaml.open = true;
    const file = actionButton(w.file, "secondary", () => this.fileInput.click());
    const fileHint = document.createElement("small");
    fileHint.className = "nc-field-help";
    fileHint.textContent = w.file_hint;
    const fileRow = document.createElement("div");
    fileRow.className = "nc-todo-actions nc-import-file";
    fileRow.append(file, fileHint);
    const settings = document.createElement("section");
    settings.className = "nc-workshop-box";
    const settingsTitle = document.createElement("h3");
    settingsTitle.textContent = w.settings_title;
    const settingsText = document.createElement("p");
    settingsText.textContent = w.settings_text;
    const actions = document.createElement("div");
    actions.className = "nc-todo-actions";
    actions.append(actionButton(w.settings_download, "secondary", () => void this.downloadSettings()),
      actionButton(w.settings_restore, "quiet", () => this.host.openOptions("restore_settings", w.settings_restore)));
    settings.append(settingsTitle, settingsText, actions);
    const transfer = document.createElement("section");
    transfer.className = "nc-workshop-box";
    // The file chooser sits inside the YAML section it feeds, under its title. That section
    // is kept from one rendering to the next: the row of the previous rendering leaves first.
    for (const earlier of yaml.querySelectorAll(".nc-import-file")) earlier.remove();
    const incoming = yaml.querySelector(".yaml-import");
    if (incoming) { incoming.after(fileRow); transfer.append(yaml); } else transfer.append(yaml, fileRow);
    panel.replaceChildren(transfer, settings, this.printBox());
  }

  /** The network on paper: printed by the browser, or as a PDF to share, print from the phone or keep. */
  private printBox() {
    const w = this.host.messages().network_file, box = document.createElement("section");
    box.className = "nc-workshop-box";
    const title = document.createElement("h3"), text = document.createElement("p"), actions = document.createElement("div");
    title.textContent = w.box_title;
    text.textContent = w.box_text;
    actions.className = "nc-todo-actions";
    // The companion app shows the panel in a web view, which cannot print: the PDF is its way.
    const app = !!this.host.hass()?.auth?.external, pdf = actionButton(pdfRoute(app) === "share" ? w.share : w.download, app ? "secondary" : "quiet", () => void this.networkPdf(pdf));
    pdf.dataset.action = "network-pdf";
    if (!app) {
      const print = actionButton(w.print, "secondary", () => {
        const html = this.networkFile();
        if (html) printPage(html, w.box_title);
      });
      print.dataset.action = "print-network";
      actions.append(print);
    }
    actions.append(pdf);
    box.append(title, text, actions);
    return box;
  }

  private networkFile() {
    const snapshot = this.host.snapshot(), hass = this.host.hass();
    if (!snapshot || !hass) return "";
    console.debug("[ha_network_center] Network file made: equipment=%d", snapshot.nodes.length);
    return networkFileHtml(this.host.messages(), topologyLocale(hass.language).language, {nodes: displayNodes(snapshot.nodes), networks: snapshot.wifi_networks, observer: snapshot.observer_node_id,
      plans: snapshot.address_plans, now: new Date(), timeZone: this.host.timeZone()});
  }

  /** Makes the PDF and hands it over; the command answers no other press meanwhile. */
  private async networkPdf(command: HTMLButtonElement) {
    const html = this.networkFile(), hass = this.host.hass(), w = this.host.messages().network_file;
    if (!html || !hass || command.dataset.busy !== undefined) return;
    command.dataset.busy = "";
    try {
      const pdf = await pagePdf(html, paperSheet(hass.config?.country));
      if (await handPdf(pdf, "network-center.pdf", !!hass.auth?.external)) this.host.showToast(w.downloaded);
    } catch (error) {
      console.warn("[ha_network_center] Network file could not be made: error=%s", errorClass(error));
      this.host.showToast(w.failed);
    } finally {
      delete command.dataset.busy;
    }
  }

  private async readFile() {
    const file = this.fileInput.files?.[0];
    this.fileInput.value = "";
    if (!file) return;
    const w = this.host.messages().workshop;
    if (file.size > maximumDocumentBytes) { this.host.showToast(w.file_too_large); return; }
    console.debug("[ha_network_center] Read a YAML file for import: bytes=%d", file.size);
    this.host.importFile(await file.text());
  }

  private async downloadSettings() {
    const hass = this.host.hass();
    const m = this.host.messages();
    if (!hass) return;
    try {
      const result = await hass.callWS<{yaml: string}>({type: "ha_network_center/export_topology", settings: true});
      downloadFile(result.yaml, "application/yaml", "network-center-settings.yaml");
      console.debug("[ha_network_center] Started the settings backup download");
    } catch (error) {
      console.warn("[ha_network_center] Settings backup export failed: code=%s", requestErrorCode(error));
      this.host.showToast(m.export_failed);
    }
  }
}
