// Administration, the network workshop: what to do, what is configured, what is paused,
// what to attach and what to import, each in its own section of one sub-navigation.
// The workshop reads the published snapshot; every write goes through the integration's
// admin commands or its native options flow, never around them.

type WorkshopTab = "todo" | "equipment" | "maintenance" | "attachments" | "import";
const workshopTabs: WorkshopTab[] = ["todo", "equipment", "maintenance", "attachments", "import"];

interface AdminWorkshopHost {
  hass(): TopologyHass | undefined;
  snapshot(): Snapshot | undefined;
  messages(): TopologyMessages;
  language(): string;
  timeZone(): string | undefined;
  plural(forms: PluralForms, count: number): string;
  /** Opens a native options form in the panel: an equipment UUID or a panel step. */
  /** Opens a native step; `first` answers its first form, as a choice already made here. */
  openOptions(target: string, title: string, saved?: () => void, first?: Record<string, unknown>): void;
  /** Opens one equipment in the Network tab. */
  openNode(nodeId: string): void;
  quickMaintenance(nodeIds: string[]): void;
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
  openInventory(category: InventoryCategory): void;
  openInconsistencies(): void;
  inventoryCounts(): Promise<{review: number; fresh: number} | undefined>;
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

/** A command of the selection, as the bar shows it and as the menu of a phone lists it with what it does. */
interface SelectionCommand {label: string; hint: string; danger?: boolean; run: () => void}

class AdminWorkshop {
  private selectionMenu?: DialogShell;
  readonly element = document.createElement("div");
  private nav = document.createElement("div");
  panels = new Map<WorkshopTab, HTMLElement>();
  private buttons = new Map<WorkshopTab, HTMLButtonElement>();
  private tab: WorkshopTab = "todo";
  // The To do lists an administrator unfolded: the equipment lacking an address, the names to give.
  expandedLists = new Set<string>();
  private selected = new Set<string>();
  private query = "";
  private equipmentMode: "list" | "updates" = "list";
  private readonly updates: EquipmentUpdates;
  expandedStale = false;
  maintenanceScope: "device" | "network" = "device";
  maintenanceNode = "";
  maintenanceSeconds = 3600;
  inventory?: {review: number; fresh: number};
  inventoryRead = false;
  private dialog?: DialogShell;
  private trackingEffect?: SettingEffect;
  private fileInput = document.createElement("input");
  private searchInput = document.createElement("input");

  constructor(readonly host: AdminWorkshopHost) {
    this.element.className = "nc-workshop";
    this.updates = new EquipmentUpdates(host, () => this.renderEquipment());
    this.updates.focusDevice = index => this.panels.get("equipment")!
      .querySelectorAll<HTMLElement>('[data-group="unknown"] .update-device')[index]?.focus();
    this.nav.className = "nc-workshop-nav";
    this.nav.setAttribute("role", "tablist");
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
      this.nav.append(button);
    }
    // Arrow keys move between the sections, as in any tab list.
    this.nav.addEventListener("keydown", event => {
      const step = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
      if (!step) return;
      const index = (workshopTabs.indexOf(this.tab) + step + workshopTabs.length) % workshopTabs.length;
      event.preventDefault();
      this.show(workshopTabs[index]);
      this.buttons.get(workshopTabs[index])?.focus();
    });
    this.searchInput.type = "search";
    this.searchInput.addEventListener("input", () => {
      this.query = this.searchInput.value;
      this.renderEquipment();
    });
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

  /** Opens one section; a device given to Maintenance is chosen there. */
  show(tab: WorkshopTab, nodeId?: string) {
    this.tab = tab;
    if (tab === "maintenance" && nodeId) {
      this.maintenanceScope = "device";
      this.maintenanceNode = nodeId;
    }
    console.debug("[ha_network_center] Opened an Administration section: section=%s", tab);
    this.update();
  }

  /** Redraws the navigation and the open section from the current snapshot. */
  update() {
    const snapshot = this.host.snapshot();
    const m = this.host.messages();
    const w = m.workshop;
    this.element.hidden = !snapshot;
    if (!snapshot) return;
    const number = (count: number) => count.toLocaleString(this.host.language());
    const todo = this.todoCount(snapshot);
    const active = this.activeMaintenance(snapshot).length + snapshot.nodes.filter(node => node.switched_off).length;
    const waiting = this.host.waitingNodeIds().length;
    const counts: Record<WorkshopTab, number> = {todo, equipment: snapshot.nodes.length, maintenance: active,
      attachments: waiting, import: 0};
    for (const tab of workshopTabs) {
      const button = this.buttons.get(tab)!;
      const label = document.createElement("span");
      label.textContent = w.tabs[tab];
      button.replaceChildren(label);
      if (counts[tab]) {
        const count = document.createElement("span");
        count.className = "nc-workshop-count";
        count.textContent = number(counts[tab]);
        count.toggleAttribute("data-alert", tab === "todo");
        button.append(count);
      }
      const selected = tab === this.tab;
      button.setAttribute("aria-selected", String(selected));
      button.tabIndex = selected ? 0 : -1;
      this.panels.get(tab)!.hidden = !selected;
    }
    if (this.tab === "todo") this.renderTodo();
    else if (this.tab === "equipment") this.renderEquipment();
    else if (this.tab === "maintenance") this.renderMaintenance();
    else if (this.tab === "attachments") this.renderAttachments();
    else this.renderImport();
  }

  // ── To do ──────────────────────────────────────────────────────────────────────

  card(tone: ShellTone, title: string, text: string, actions: HTMLElement[], extra?: HTMLElement) {
    const card = document.createElement("article");
    card.className = "nc-todo-card";
    card.dataset.tone = tone;
    const heading = document.createElement("h3");
    heading.textContent = title;
    const body = document.createElement("p");
    body.textContent = text;
    const row = document.createElement("div");
    row.className = "nc-todo-actions";
    row.append(...actions);
    card.append(heading, body, ...(extra ? [extra] : []), row);
    return card;
  }

  button(label: string, kind: ShellAction["kind"], onClick: () => void) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "nc-button";
    button.dataset.kind = kind ?? "secondary";
    button.textContent = label;
    button.onclick = onClick;
    return button;
  }

  dialogShell() {
    return this.dialog ??= new DialogShell("workshop-dialog", this.host.messages().record.close);
  }

  // ── Equipment ──────────────────────────────────────────────────────────────────

  /** Home Assistant told something new: the updates in view follow it. */
  followStates() {
    if (this.tab === "equipment") this.updates.follow();
  }

  /** The records or their updates, with how many wait to be installed. */
  private equipmentSwitch(): HTMLElement {
    const m = this.host.messages(), waiting = this.updates.waiting, modes = document.createElement("div");
    modes.className = "view-switch equipment-modes";
    modes.setAttribute("role", "group");
    modes.setAttribute("aria-label", m.plan.mode_label);
    for (const [mode, label] of [["list", m.workshop.tabs.equipment],
      ["updates", m.updates.mode + (waiting ? " (" + waiting.toLocaleString(this.host.language()) + ")" : "")]] as const) {
      const choice = document.createElement("button");
      choice.type = "button";
      choice.dataset.kept = "mode-" + mode;
      choice.textContent = label;
      choice.setAttribute("aria-pressed", String(this.equipmentMode === mode));
      choice.onclick = () => {
        if (this.equipmentMode === mode) return;
        this.equipmentMode = mode;
        console.debug("[ha_network_center] Equipment view changed: mode=%s", mode);
        this.renderEquipment();
      };
      modes.append(choice);
    }
    return modes;
  }

  private trackingLabel(tracking: string | undefined) {
    const w = this.host.messages().workshop;
    return tracking === "ignore" ? w.tracking_ignore : tracking === "observe" ? w.tracking_observe : w.tracking_supervise;
  }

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
    if (setup?.absence_alert_minutes) chips.push(fillText(w.chip_absence, {minutes: setup.absence_alert_minutes.toLocaleString(language, {style: "unit", unit: "minute", unitDisplay: "short"})}));
    if (setup?.intermittent) chips.push(w.chip_intermittent);
    if (setup?.grace_period != null) chips.push(fillText(w.chip_grace, {seconds: setup.grace_period.toLocaleString(language, {style: "unit", unit: "second", unitDisplay: "short"})}));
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
    const speed = node.link === "wired" && node.speed_mbps
      ? (node.speed_mbps >= 1000 ? (node.speed_mbps / 1000).toLocaleString(language) + " Gbit/s"
        : node.speed_mbps.toLocaleString(language) + " Mbit/s") : "";
    return {text: [names.get(node.parent_id), [node.link === "wired" ? link.toLocaleLowerCase(language) : link, speed].filter(Boolean).join(" ")].join(" · "), warning: false};
  }

  private renderEquipment() {
    const panel = this.panels.get("equipment")!;
    const snapshot = this.host.snapshot();
    if (!snapshot || this.tab !== "equipment") return;
    this.updates.read();
    // A control redrawn under the reader keeps the focus.
    const root = this.element.getRootNode();
    const kept = root instanceof ShadowRoot && panel.contains(root.activeElement) ? (root.activeElement as HTMLElement).dataset.kept : undefined;
    const refocus = () => {
      if (kept) [...panel.querySelectorAll<HTMLElement>("[data-kept]")].find(control => control.dataset.kept === kept)?.focus();
    };
    if (this.equipmentMode === "updates") {
      panel.replaceChildren(this.equipmentSwitch(), this.updates.draw());
      refocus();
      return;
    }
    const m = this.host.messages();
    const w = m.workshop;
    const language = this.host.language();
    const names = new Map(snapshot.nodes.map(node => [node.node_id, node.name]));
    const parents = new Set(snapshot.nodes.map(node => node.parent_id).filter((id): id is string => !!id));
    for (const id of [...this.selected]) if (!names.has(id)) this.selected.delete(id);
    const ordered = treeOrder(snapshot.nodes, language);
    const term = this.query.trim().toLocaleLowerCase(language);
    const shown = term ? ordered.filter(({node}) => [node.name, node.organization?.area, node.ip, macText(node), nativeValue(language, node.node_type)]
      .some(value => value?.toLocaleLowerCase(language).includes(term))) : ordered;
    // Header: title, search and the Add menu.
    const header = document.createElement("div");
    header.className = "nc-table-header";
    const title = document.createElement("h3");
    title.textContent = w.equipment_title;
    this.searchInput.placeholder = w.search;
    this.searchInput.setAttribute("aria-label", w.search);
    const add = this.button(w.add, "primary", () => this.openAddMenu());
    add.setAttribute("aria-haspopup", "dialog");
    header.append(title, this.searchInput, add);
    // Selection bar: what the selected rows can do together. It follows the table in the page.
    const bar = document.createElement("div");
    bar.className = "nc-selection-bar";
    bar.hidden = !this.selected.size;
    const count = document.createElement("span");
    count.textContent = this.host.plural(pluralForms(w, "selected"), this.selected.size);
    // Maintenance covers the selected records it pauses something for: observed equipment
    // alone opens no incident, so the action leaves the bar when no other record is selected.
    const pausable = [...this.selected].filter(id => maintenancePauses(snapshot.nodes, id));
    const commands: SelectionCommand[] = [
      {label: w.move, hint: m.selection.move, run: () => this.openMove()},
      {label: w.tracking, hint: m.selection.tracking, run: () => this.openTracking()},
      // How the selected equipment get their address: reserved on the router, set on the equipment, or dynamic.
      {label: m.plan.assign_action, hint: m.selection.address, run: () => this.host.openAssignment([...this.selected])},
      ...(pausable.length ? [{label: w.maintenance, hint: m.selection.maintenance, run: () => this.host.quickMaintenance(pausable)}] : []),
      {label: m.removal.menu, hint: m.selection.remove, danger: true, run: () => this.host.removeEquipment({nodeIds: [...this.selected]})},
    ];
    const clear = () => { this.selected.clear(); this.renderEquipment(); };
    const wide = document.createElement("span");
    wide.className = "nc-selection-commands";
    wide.append(...commands.map(command => this.button(command.label, command.danger ? "danger" : "secondary", command.run)),
      this.button(w.clear, "quiet", clear));
    // On a phone the bar keeps one line: a cross that clears the selection, its count, and one
    // button that lists the same commands.
    const cross = this.button("✕", "quiet", clear);
    cross.classList.add("nc-selection-clear");
    cross.setAttribute("aria-label", w.clear);
    const actions = this.button(m.selection.actions, "primary", () => this.openSelectionMenu(commands, count.textContent ?? ""));
    actions.classList.add("nc-selection-actions");
    actions.setAttribute("aria-haspopup", "dialog");
    bar.append(cross, count, wide, actions);
    // The table: one row per record, selection first; the name opens the editor.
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
    head.append(cell(all, "columnheader"), cell(w.col_device, "columnheader"), cell(w.col_parent, "columnheader"),
      cell(w.col_tracking, "columnheader"), cell(w.col_presence, "columnheader"), cell(w.col_settings, "columnheader"));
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
      name.onclick = () => this.host.openOptions(node.node_id, node.name);
      const kind = document.createElement("small");
      // Role and room, then the IP address, or the MAC address when no IP is known.
      kind.textContent = [nativeValue(language, node.node_type ?? "device"), node.organization?.area, equipmentAddress(m, node)]
        .filter(Boolean).join(" · ");
      const device = cell(name, "cell", "nc-cell-name");
      device.style.setProperty("--depth", String(Math.min(depth, 6)));
      device.append(kind);
      const parent = this.parentLabel(node, names, parents);
      const parentCell = cell(parent.text, "cell", "nc-cell-parent");
      parentCell.toggleAttribute("data-warning", parent.warning);
      const chips = this.chips(node);
      const settings = document.createElement("span");
      settings.className = "nc-row-chips";
      if (chips.length) for (const text of chips) {
        const chip = document.createElement("span");
        chip.className = "nc-chip";
        chip.textContent = text;
        settings.append(chip);
      } else settings.textContent = w.none;
      row.append(cell(check), device, parentCell, cell(this.trackingLabel(node.setup?.tracking), "cell", "nc-cell-tracking"),
        cell(this.presenceLabel(node), "cell", "nc-cell-presence"), cell(settings, "cell", "nc-cell-settings"));
      table.append(row);
    }
    const footer = document.createElement("p");
    footer.className = "nc-table-footer";
    footer.textContent = shown.length || !term
      ? fillText(w.table_footer, {shown: shown.length.toLocaleString(language), total: ordered.length.toLocaleString(language)})
      : fillText(w.empty_search, {query: this.query.trim()});
    const box = document.createElement("div");
    box.className = "nc-table-box";
    box.append(header, table, bar, footer);
    // Keep the search field focused while it filters.
    const typing = this.element.getRootNode() instanceof ShadowRoot
      && (this.element.getRootNode() as ShadowRoot).activeElement === this.searchInput;
    panel.replaceChildren(this.equipmentSwitch(), box);
    if (typing) this.searchInput.focus();
    else refocus();
  }

  /** The starting points of a new record, each with the source it comes from. */
  /** One line of a menu: what it opens, with a word on what it does; a choice closes the menu and runs. */
  private menuEntry(shell: DialogShell, title: string, hint: string, action: () => void) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "nc-menu-item nc-menu-rich";
    const name = document.createElement("span");
    name.textContent = title;
    const line = document.createElement("small");
    line.textContent = hint;
    button.append(name, line);
    button.onclick = () => { shell.dialog.close(); action(); };
    return button;
  }

  /** What the selection can do, on a phone: the commands the wide bar shows, the removal last and apart. */
  private openSelectionMenu(commands: SelectionCommand[], count: string) {
    const m = this.host.messages(), language = this.host.language();
    const shell = this.selectionMenu ??= new DialogShell("selection-menu", m.record.close);
    const names = (this.host.snapshot()?.nodes ?? []).filter(node => this.selected.has(node.node_id)).map(node => node.name);
    shell.setHeader({icon: "mdi:checkbox-multiple-marked-outline", title: count,
      subtitle: listText(language, names.length > 4 ? [...names.slice(0, 3), "+" + (names.length - 3)] : names)});
    const list = document.createElement("div");
    list.className = "nc-menu-list";
    for (const command of commands) {
      const entry = this.menuEntry(shell, command.label, command.hint, command.run);
      entry.toggleAttribute("data-danger", !!command.danger);
      list.append(entry);
    }
    shell.body.replaceChildren(list);
    shell.setActions([{label: m.placement.close, kind: "secondary", onClick: () => shell.requestClose()}]);
    shell.show(this.element.getRootNode() as Node);
  }

  private openAddMenu() {
    const m = this.host.messages();
    const w = m.workshop;
    const shell = this.dialogShell();
    shell.setHeader({icon: "mdi:plus-network-outline", title: w.add_title});
    const list = document.createElement("div");
    list.className = "nc-menu-list";
    const entry = (title: string, hint: string, action: () => void) => this.menuEntry(shell, title, hint, action);
    const step = (target: string, title: string) => () => this.host.openOptions(target, title);
    list.append(
      // The inventory already gathers Home Assistant devices, router trackers and DHCP
      // leases: a new record starts from what the inventory has seen, or blank.
      entry(w.add_inventory, w.add_inventory_hint, () => this.host.openInventory("new_devices")),
      entry(w.add_blank, w.add_blank_hint, step("add_node", w.add_blank)),
    );
    shell.clearBanner();
    shell.body.replaceChildren(list);
    shell.setActions([{label: m.placement.close, kind: "secondary", onClick: () => shell.requestClose()}]);
    shell.show(this.element.getRootNode() as Node);
  }

  /** These records and everything below them: none of these can become their parent. */
  private blockedParents(snapshot: Snapshot, targets: ReadonlySet<string>) {
    const blocked = new Set(targets);
    let grew = true;
    while (grew) {
      grew = false;
      for (const node of snapshot.nodes) {
        if (node.parent_id && blocked.has(node.parent_id) && !blocked.has(node.node_id)) { blocked.add(node.node_id); grew = true; }
      }
    }
    return blocked;
  }

  /** Opens the attachment dialog for these records, from the device record: the selection of the table is left as it is. */
  attach(ids: string[]) {
    this.openMove(new Set(ids));
  }

  /** Opens the attachment dialog for these records, or for the selection of the table. */
  private openMove(targets: ReadonlySet<string> = this.selected) {
    const snapshot = this.host.snapshot();
    if (!snapshot || !targets.size) return;
    const m = this.host.messages();
    const w = m.workshop;
    const language = this.host.language();
    const shell = this.dialogShell();
    const count = targets.size;
    shell.setHeader({icon: "mdi:file-tree-outline", title: this.host.plural(pluralForms(w, "move_title"), count)});
    const blocked = this.blockedParents(snapshot, targets);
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
        this.host.plural(pluralForms(w, "moved"), count))},
    ]);
    shell.onClosed = undefined;
    shell.show(this.element.getRootNode() as Node);
  }

  private openTracking() {
    const targets: ReadonlySet<string> = this.selected;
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
        this.host.plural(pluralForms(w, "tracked"), count))},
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

  private async applyBulk(shell: DialogShell, targets: ReadonlySet<string>, change: Record<string, unknown>, done: string) {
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
      if (targets === this.selected) this.selected.clear();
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

  // ── Maintenance and switch-offs ────────────────────────────────────────────────

  // ── Attachments ────────────────────────────────────────────────────────────────

  private renderAttachments() {
    const panel = this.panels.get("attachments")!;
    const snapshot = this.host.snapshot()!;
    const m = this.host.messages();
    const language = this.host.language();
    const box = document.createElement("section");
    box.className = "nc-workshop-box";
    const title = document.createElement("h3");
    title.textContent = m.panel_tasks.bulk;
    const text = document.createElement("p");
    text.textContent = unplacedSummary(m.home, language, countUnplaced(snapshot.nodes.map(displayNode))) || m.admin_summary.all_placed;
    const waiting = this.host.waitingNodeIds();
    const actions = document.createElement("div");
    actions.className = "nc-todo-actions";
    if (waiting.length) actions.append(this.button(fillText(m.placement.choose_waiting, {count: waiting.length.toLocaleString(language)}),
      "primary", () => this.host.openWaitingPlacement(waiting)));
    actions.append(this.button(m.placement.paste, "secondary", () => this.host.openPlacement()));
    const hint = document.createElement("p");
    hint.className = "nc-field-help";
    hint.textContent = m.placement.hint;
    box.append(title, text, actions, hint);
    // Whether a router withholds its clients' access points, with the way to its settings.
    const sources = document.createElement("section");
    sources.className = "nc-workshop-box";
    const sourcesTitle = document.createElement("h3");
    sourcesTitle.textContent = m.discovery.sources;
    const sourcesText = document.createElement("p");
    sourcesText.textContent = this.host.sourcesSummary();
    sources.append(sourcesTitle, sourcesText, this.button(m.open_sources, this.host.sourcesNeedAttention() ? "primary" : "secondary",
      () => this.host.openSources()));
    const grid = document.createElement("div");
    grid.className = "nc-workshop-columns";
    grid.append(box, sources);
    panel.replaceChildren(grid);
  }

  // ── Import and backup ──────────────────────────────────────────────────────────

  private renderImport() {
    const panel = this.panels.get("import")!;
    const m = this.host.messages();
    const w = m.workshop;
    const yaml = this.host.yaml();
    if (yaml instanceof HTMLDetailsElement) yaml.open = true;
    const file = this.button(w.file, "secondary", () => this.fileInput.click());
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
    actions.append(this.button(w.settings_download, "secondary", () => void this.downloadSettings()),
      this.button(w.settings_restore, "quiet", () => this.host.openOptions("restore_settings", w.settings_restore)));
    settings.append(settingsTitle, settingsText, actions);
    const transfer = document.createElement("section");
    transfer.className = "nc-workshop-box";
    // The file chooser sits inside the YAML section it feeds, under its title. That section
    // is kept from one rendering to the next: the row of the previous rendering leaves first.
    for (const earlier of yaml.querySelectorAll(".nc-import-file")) earlier.remove();
    const summary = yaml.querySelector("summary");
    if (summary) { summary.after(fileRow); transfer.append(yaml); } else transfer.append(yaml, fileRow);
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
    const app = !!this.host.hass()?.auth?.external, pdf = this.button(pdfRoute(app) === "share" ? w.share : w.download, app ? "secondary" : "quiet", () => void this.networkPdf(pdf));
    pdf.dataset.action = "network-pdf";
    if (!app) {
      const print = this.button(w.print, "secondary", () => {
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
    return networkFileHtml(this.host.messages(), topologyLocale(hass.language).language, {nodes: snapshot.nodes.map(displayNode), observer: snapshot.observer_node_id,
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
