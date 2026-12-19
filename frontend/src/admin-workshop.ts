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
  plural(one: string, other: string, count: number): string;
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
  /** Opens the radios and networks of an access point, router or gateway. */
  openRadios(nodeId: string): void;
  /** Opens what the address plans contradict, as a window over Administration. */
  openPlanFindings(): void;
  /** Opens the window that says how the given equipment get their address. */
  openAssignment(nodeIds: string[]): void;
  openPlacement(): void;
  openInventory(category: InventoryCategory): void;
  openInconsistencies(): void;
  inventoryCounts(): Promise<{review: number; fresh: number} | undefined>;
  sourcesSummary(): string;
  sourcesNeedAttention(): boolean;
  openSources(): void;
  /** The YAML import and export section, shown under Import and backup. */
  yaml(): HTMLElement;
  /** A local file chosen for import: the YAML section previews it. */
  importFile(text: string): void;
}

/** The bundled native label of a form value (equipment type, presence source). */
function nativeValue(language: string, value: string | undefined) {
  if (!value) return "";
  const catalog = mergeFormCatalogs[new Intl.Locale(topologyLocale(language).language).language];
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

class AdminWorkshop {
  readonly element = document.createElement("div");
  private nav = document.createElement("div");
  private panels = new Map<WorkshopTab, HTMLElement>();
  private buttons = new Map<WorkshopTab, HTMLButtonElement>();
  private tab: WorkshopTab = "todo";
  // The To do lists an administrator unfolded: the equipment lacking an address, the names to give.
  private expandedLists = new Set<string>();
  private selected = new Set<string>();
  private query = "";
  private expandedStale = false;
  private maintenanceScope: "device" | "network" = "device";
  private maintenanceNode = "";
  private maintenanceSeconds = 3600;
  private inventory?: {review: number; fresh: number};
  private inventoryRead = false;
  private dialog?: DialogShell;
  private fileInput = document.createElement("input");
  private searchInput = document.createElement("input");

  constructor(private host: AdminWorkshopHost) {
    this.element.className = "nc-workshop";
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

  /** Equipment that has not answered for the configured number of days, oldest first. */
  private staleFaults(snapshot: Snapshot) {
    const days = snapshot.supervision?.stale_fault_days ?? 3;
    const limit = Date.now() / 1000 - days * 86400;
    const opened = new Map<string, number>();
    for (const incident of snapshot.incidents) {
      if (incident.opened_at) opened.set(incident.cause, Math.min(opened.get(incident.cause) ?? Infinity, incident.opened_at));
    }
    return snapshot.nodes.map(node => ({node, since: Math.min(node.last_answer ?? Infinity, opened.get(node.node_id) ?? Infinity)}))
      .filter(({node, since}) => node.own_status === "offline" && !node.switched_off && !node.maintenance
        && node.setup?.tracking === "supervise" && Number.isFinite(since) && since <= limit)
      .sort((a, b) => a.since - b.since);
  }

  private contradictions(snapshot: Snapshot) {
    return snapshot.nodes.filter(node => (node.wifi_issues ?? []).length > 0).length;
  }

  private todoCount(snapshot: Snapshot) {
    const inventory = this.inventory ? (this.inventory.review + this.inventory.fresh > 0 ? 1 : 0) : 0;
    return (this.staleFaults(snapshot).length ? 1 : 0) + (this.host.waitingNodeIds().length ? 1 : 0)
      + (this.contradictions(snapshot) ? 1 : 0) + inventory + (this.host.sourcesNeedAttention() ? 1 : 0)
      + (snapshot.nodes.some(node => node.address_missing?.length) ? 1 : 0)
      + (snapshot.nodes.some(node => node.suggested_name) || this.anonymous(snapshot).length ? 1 : 0)
      + (snapshot.address_findings?.address_gaps.length ? 1 : 0)
      + (snapshot.address_findings?.stale_ignored.length ? 1 : 0)
      + (snapshot.address_findings?.dead_links?.length ? 1 : 0)
      + (this.backboneChanges(snapshot).length ? 1 : 0)
      + (planPoints(snapshot.address_plans) ? 1 : 0)
      + (this.radiosToComplete(snapshot).length ? 1 : 0);
  }

  /** Equipment still named by its MAC address that no source names, while the reverse DNS probe is off. */
  private anonymous(snapshot: Snapshot) {
    if (snapshot.network_controls?.reverse_dns !== false) return [];
    return snapshot.nodes.filter(node => namedByMac(node.name) && !node.suggested_name);
  }

  private async enableReverseDns() {
    const hass = this.host.hass();
    if (!hass) return;
    try {
      await hass.callWS({type: "ha_network_center/set_network_control", key: "reverse_dns", enabled: true});
      console.info("[ha_network_center] Reverse DNS turned on from Administration");
    } catch (error) {
      console.warn("[ha_network_center] Reverse DNS could not be turned on: code=%s", requestErrorCode(error));
      this.host.showToast(this.host.messages().addresses.reverse_enable_failed);
    }
  }

  /** Backbone equipment whose IP address changed in the last week and that nobody acknowledged. */
  private backboneChanges(snapshot: Snapshot) {
    const byId = new Map(snapshot.nodes.map(node => [node.node_id, node]));
    return (snapshot.address_findings?.backbone_changes ?? []).flatMap(change => {
      const node = byId.get(change.node_id);
      return node ? [{node, change}] : [];
    });
  }

  private async acknowledgeAddressChanges(nodeIds: string[]) {
    const hass = this.host.hass();
    if (!hass) return;
    try {
      await hass.callWS({type: "ha_network_center/acknowledge_address_changes", node_ids: nodeIds});
      console.info("[ha_network_center] Acknowledged backbone address changes: count=%d", nodeIds.length);
    } catch (error) {
      console.warn("[ha_network_center] Acknowledgement of address changes refused: code=%s", requestErrorCode(error));
      this.host.showToast(this.host.messages().addresses.todo_backbone_failed);
    }
  }

  /** Radio equipment whose declaration can be completed: a network the clients report, or a name without its band. */
  private radiosToComplete(snapshot: Snapshot) {
    const proposed = new Set((snapshot.wifi_proposals ?? []).map(item => item.node_id));
    return snapshot.nodes.filter(node => proposed.has(node.node_id)
      || (node.wifi_radios ?? []).some(radio => radio.band_ghz == null && radio.networks.some(network => network.ssid)));
  }

  private card(tone: ShellTone, title: string, text: string, actions: HTMLElement[], extra?: HTMLElement) {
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

  private button(label: string, kind: ShellAction["kind"], onClick: () => void) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "nc-button";
    button.dataset.kind = kind ?? "secondary";
    button.textContent = label;
    button.onclick = onClick;
    return button;
  }

  private renderTodo() {
    const panel = this.panels.get("todo")!;
    const snapshot = this.host.snapshot()!;
    const m = this.host.messages();
    const w = m.workshop;
    const language = this.host.language();
    const cards: HTMLElement[] = [];
    const stale = this.staleFaults(snapshot);
    if (stale.length) {
      const days = snapshot.supervision?.stale_fault_days ?? 3;
      // The sentence gives the oldest date, with the month in full: an abbreviated month
      // would end the sentence on two full stops.
      const date = new Intl.DateTimeFormat(language, {day: "numeric", month: "long", timeZone: this.host.timeZone()})
        .format(new Date(stale[0].since * 1000));
      const list = document.createElement("ul");
      list.className = "nc-todo-list";
      list.hidden = !this.expandedStale;
      for (const {node, since} of stale) {
        const item = document.createElement("li");
        const name = document.createElement("button");
        name.type = "button";
        name.className = "nc-link";
        name.textContent = node.name;
        name.onclick = () => this.host.openNode(node.node_id);
        const when = document.createElement("small");
        when.textContent = new Intl.DateTimeFormat(language, {day: "numeric", month: "short", timeZone: this.host.timeZone()})
          .format(new Date(since * 1000));
        item.append(name, when, this.button(w.switch_off_one, "quiet", () => void this.switchOff([node])));
        list.append(item);
      }
      cards.push(this.card("critical", this.host.plural(w.stale_title_one, w.stale_title_other, days),
        this.host.plural(w.stale_one, w.stale_other, stale.length).replace("{date}", date) + " " + w.stale_hint, [
          this.button(this.expandedStale ? w.hide_list : w.show_list.replace("{count}", stale.length.toLocaleString(language)),
            "secondary", () => { this.expandedStale = !this.expandedStale; this.renderTodo(); }),
          this.button(w.switch_off_all, "quiet", () => this.confirmSwitchOff(stale.map(item => item.node))),
        ], list));
    }
    const waiting = this.host.waitingNodeIds();
    if (waiting.length) {
      cards.push(this.card("warning", w.tabs.attachments,
        unplacedSummary(m.home, language, countUnplaced(snapshot.nodes.map(displayNode))),
        [this.button(w.place, "secondary", () => this.host.openWaitingPlacement(waiting))]));
    }
    const contradictions = this.contradictions(snapshot);
    if (contradictions) {
      cards.push(this.card("warning", w.coherence_title, this.host.plural(w.coherence_one, w.coherence_other, contradictions),
        [this.button(w.coherence_action, "secondary", () => this.host.openInconsistencies())]));
    }
    if (this.inventory) {
      const {review, fresh} = this.inventory;
      const parts = [
        fresh ? this.host.plural(w.fresh_one, w.fresh_other, fresh) : "",
        review ? this.host.plural(w.review_one, w.review_other, review) : "",
      ].filter(Boolean);
      if (parts.length) {
        cards.push(this.card("info", w.inventory_title, parts.join(" · "),
          [this.button(w.inventory_action, "secondary", () => this.host.openInventory(review ? "duplicates" : "new_devices"))]));
      }
    } else if (!this.inventoryRead) {
      // The inventory is read once, when To do is first shown.
      this.inventoryRead = true;
      void this.host.inventoryCounts().then(counts => {
        this.inventory = counts;
        if (counts) this.update();
      });
    }
    // Equipment that answers without a known address, and equipment still named by its MAC
    // address: each line opens the record, where the address is typed or the name taken.
    const a = m.addresses;
    // The thresholds in force give the periods these cards speak of.
    const limits = snapshot.thresholds ?? defaultThresholds;
    const listed = (key: "addresses" | "names" | "gaps" | "backbone" | "dead", nodes: TopologyNode[], note: (node: TopologyNode) => string) => {
      const list = document.createElement("ul");
      list.className = "nc-todo-list";
      list.hidden = !this.expandedLists.has(key);
      for (const node of nodes) {
        const item = document.createElement("li");
        const name = document.createElement("button");
        name.type = "button";
        name.className = "nc-link";
        name.textContent = node.name;
        name.onclick = () => this.host.openNode(node.node_id);
        const detail = document.createElement("small");
        detail.textContent = note(node);
        item.append(name, detail);
        list.append(item);
      }
      const toggle = this.button(this.expandedLists.has(key) ? w.hide_list
        : w.show_list.replace("{count}", nodes.length.toLocaleString(language)), "secondary", () => {
        if (!this.expandedLists.delete(key)) this.expandedLists.add(key);
        this.renderTodo();
      });
      return {list, toggle};
    };
    const lacking = snapshot.nodes.filter(node => node.address_missing?.length);
    if (lacking.length) {
      const {list, toggle} = listed("addresses", lacking, node => [missingAddressLabel(m, node), node.ip ?? macText(node),
        node.mac_off_link ? a.off_link_short : ""].filter(Boolean).join(" · "));
      // A switch that lacks both addresses is most often unmanaged: one action declares
      // them all without an address. An address behind a router says why its MAC is to be typed.
      const switches = lacking.filter(node => node.node_type === "switch" && node.address_missing?.length === 2);
      const routed = lacking.filter(node => node.mac_off_link).length;
      cards.push(this.card("warning", a.todo_address_title,
        [this.host.plural(a.todo_address_one, a.todo_address_other, lacking.length), a.todo_address_hint,
          routed ? this.host.plural(a.todo_off_link_one, a.todo_off_link_other, routed) : ""].filter(Boolean).join(" "),
        [toggle, ...(switches.length ? [this.button(this.host.plural(a.unmanaged_action_one, a.unmanaged_action_other, switches.length),
          "quiet", () => this.confirmUnmanaged(switches))] : [])], list));
    }
    // A source that lists equipment as present without the address it normally gives.
    const gaps = snapshot.address_findings?.address_gaps ?? [];
    if (gaps.length) {
      const byId = new Map(snapshot.nodes.map(node => [node.node_id, node]));
      const silent = gaps.flatMap(gap => gap.node_ids.map(id => byId.get(id)).filter((node): node is TopologyNode => !!node));
      const {list, toggle} = listed("gaps", silent, node => node.ip ?? macText(node));
      const lost = gaps.reduce((count, gap) => count + gap.lost, 0);
      const sources = [...new Set(gaps.map(gap => addressSourceLabel(m, gap.source)))].join(", ");
      cards.push(this.card("warning", a.todo_gap_title,
        [this.host.plural(a.todo_gap_one, a.todo_gap_other, silent.length).replace("{source}", sources)
            // "24 hours" reads better than "1 day" after "more than"; whole days are named from two days on.
            .replace("{period}", limits.address_gap_hours % 24 || limits.address_gap_hours < 48
              ? periodText(language, limits.address_gap_hours, "hour") : periodText(language, limits.address_gap_hours / 24, "day")),
          lost ? this.host.plural(a.todo_gap_lost_one, a.todo_gap_lost_other, lost) : "", a.todo_gap_hint].filter(Boolean).join(" "),
        [toggle, this.button(m.open_sources, "quiet", () => this.host.openSources())], list));
    }
    // Backbone equipment whose address changed: probes and bookmarks may still aim at the old one.
    const moved = this.backboneChanges(snapshot);
    if (moved.length) {
      const changes = new Map(moved.map(({node, change}) => [node.node_id, change]));
      const {list, toggle} = listed("backbone", moved.map(item => item.node), node => {
        const change = changes.get(node.node_id)!;
        return change.before + " → " + change.after + " · " + formatTopologyMoment(language, change.at * 1000, this.host.timeZone());
      });
      cards.push(this.card("warning", a.todo_backbone_title,
        this.host.plural(a.todo_backbone_one, a.todo_backbone_other, moved.length)
          .replace("{period}", periodText(language, limits.backbone_review_days, "day")) + " " + a.todo_backbone_hint,
        [toggle, this.button(a.todo_backbone_ack, "quiet", () => void this.acknowledgeAddressChanges([...changes.keys()]))], list));
    }
    // What the address plans contradict: the findings open over Administration, where each has its action.
    const points = planPoints(snapshot.address_plans);
    if (points) {
      const open = this.button(m.plan.todo_action, "secondary", () => this.host.openPlanFindings());
      open.setAttribute("aria-haspopup", "dialog");
      cards.push(this.card("warning", this.host.plural(m.plan.todo_title_one, m.plan.todo_title_other, points), m.plan.todo_text, [open]));
    }
    // Radio equipment whose declaration the clients' readings can complete.
    const radios = this.radiosToComplete(snapshot);
    if (radios.length) {
      const list = document.createElement("ul");
      list.className = "nc-todo-list";
      const proposals = snapshot.wifi_proposals ?? [];
      for (const node of radios) {
        const item = document.createElement("li");
        const name = document.createElement("button");
        name.type = "button";
        name.className = "nc-link";
        name.textContent = node.name;
        name.onclick = () => this.host.openNode(node.node_id);
        const detail = document.createElement("small");
        const waiting = proposals.filter(proposal => proposal.node_id === node.node_id).length;
        detail.textContent = waiting ? this.host.plural(m.radios.proposals_short_one, m.radios.proposals_short_other, waiting)
          : m.radios.band_missing;
        item.append(name, detail, this.button(m.radios.todo_action, "quiet", () => this.host.openRadios(node.node_id)));
        list.append(item);
      }
      cards.push(this.card("info", m.radios.todo_title, this.host.plural(m.radios.todo_one, m.radios.todo_other, radios.length),
        [], list));
    }
    // Records linked to a Home Assistant device that no longer exists, when no single device replaces it.
    const dead = (snapshot.address_findings?.dead_links ?? []).map(item => snapshot.nodes.find(node => node.node_id === item.node_id))
      .filter((node): node is TopologyNode => !!node);
    if (dead.length) {
      const {list, toggle} = listed("dead", dead, node => node.ip ?? macText(node));
      cards.push(this.card("warning", a.todo_dead_title, this.host.plural(a.todo_dead_one, a.todo_dead_other, dead.length), [toggle], list));
    }
    // Ignored records no source has seen for the time set in the thresholds (thirty days by default).
    const unseen = snapshot.address_findings?.stale_ignored ?? [];
    if (unseen.length) {
      cards.push(this.card("info", a.todo_stale_title, this.host.plural(a.todo_stale_one, a.todo_stale_other, unseen.length)
          .replace("{period}", periodText(language, limits.stale_ignored_days, "day")),
        [this.button(a.todo_stale_action, "secondary", () => this.confirmRemoveIgnored(unseen))]));
    }
    const unnamed = snapshot.nodes.filter(node => node.suggested_name);
    // Equipment no source names: the reverse DNS probe, off by default, can ask the network's name server.
    const anonymous = this.anonymous(snapshot);
    if (unnamed.length || anonymous.length) {
      const {list, toggle} = listed("names", [...unnamed, ...anonymous], node => node.suggested_name
        ? node.suggested_name + (node.suggested_name_source === "reverse_dns" ? " · " + a.reverse_note : "") : node.ip ?? "");
      cards.push(this.card("info", a.todo_names_title, [
        unnamed.length ? this.host.plural(a.todo_names_one, a.todo_names_other, unnamed.length) : "",
        anonymous.length ? this.host.plural(a.todo_anonymous_one, a.todo_anonymous_other, anonymous.length) + " " + a.todo_anonymous_hint : "",
      ].filter(Boolean).join(" "), [toggle, ...(anonymous.length
        ? [this.button(a.todo_anonymous_action, "quiet", () => void this.enableReverseDns())] : [])], list));
    }
    if (this.host.sourcesNeedAttention()) {
      cards.push(this.card("warning", m.discovery.sources, this.host.sourcesSummary(),
        [this.button(m.open_sources, "secondary", () => this.host.openSources())]));
    }
    if (!cards.length) {
      const empty = document.createElement("p");
      empty.className = "nc-workshop-empty";
      empty.textContent = w.todo_empty;
      cards.push(empty);
    }
    const grid = document.createElement("div");
    grid.className = "nc-todo-grid";
    grid.append(...cards);
    panel.replaceChildren(grid);
  }

  /** Declares several faults switched off on purpose, after one confirmation. */
  private confirmSwitchOff(nodes: TopologyNode[]) {
    const m = this.host.messages();
    const w = m.workshop;
    const shell = this.dialogShell();
    shell.setHeader({icon: "mdi:power-plug-off-outline", title: w.switch_title,
      subtitle: this.host.plural(w.switch_subtitle_one, w.switch_subtitle_other, nodes.length)});
    const list = document.createElement("ul");
    list.className = "nc-merge-carried";
    for (const node of nodes) {
      const item = document.createElement("li");
      item.textContent = node.name;
      list.append(item);
    }
    const note = document.createElement("p");
    note.className = "nc-field-help";
    note.textContent = w.switch_text;
    shell.body.replaceChildren(list, note);
    shell.setActions([
      {label: m.placement.close, kind: "secondary", onClick: () => shell.requestClose()},
      {label: this.host.plural(w.switch_action_one, w.switch_action_other, nodes.length), kind: "primary",
        onClick: () => { shell.dialog.close(); void this.switchOff(nodes); }},
    ]);
    shell.show(this.element.getRootNode() as Node);
  }

  /** Declares switches without a network address, after naming them: they are no longer asked for one. */
  private confirmUnmanaged(nodes: TopologyNode[]) {
    const m = this.host.messages(), a = m.addresses;
    const shell = this.dialogShell();
    shell.setHeader({icon: "mdi:switch", title: a.unmanaged_title,
      subtitle: this.host.plural(a.unmanaged_subtitle_one, a.unmanaged_subtitle_other, nodes.length)});
    const list = document.createElement("ul");
    list.className = "nc-merge-carried";
    for (const node of nodes) {
      const item = document.createElement("li");
      item.textContent = node.name;
      list.append(item);
    }
    const note = document.createElement("p");
    note.className = "nc-field-help";
    note.textContent = a.unmanaged_text;
    shell.body.replaceChildren(list, note);
    const apply = async (unmanaged: boolean) => {
      const hass = this.host.hass();
      if (!hass) return false;
      try {
        await hass.callWS({type: "ha_network_center/update_nodes", node_ids: nodes.map(node => node.node_id), unmanaged});
        console.info("[ha_network_center] Declared equipment without a network address: count=%d, unmanaged=%s", nodes.length, unmanaged);
        return true;
      } catch (error) {
        console.warn("[ha_network_center] Declaration without an address refused: code=%s", (error as {code?: string} | null)?.code ?? "failed");
        return false;
      }
    };
    shell.setActions([
      {label: m.placement.close, kind: "secondary", onClick: () => shell.requestClose()},
      {label: this.host.plural(a.unmanaged_action_one, a.unmanaged_action_other, nodes.length), kind: "primary", onClick: () => void (async () => {
        shell.setBusy(true);
        const done = await apply(true);
        shell.setBusy(false);
        if (!done) {
          shell.showBanner("warning", m.record.conflict_title, m.workshop.failed);
          return;
        }
        shell.dialog.close();
        this.host.showToast(this.host.plural(a.unmanaged_done_one, a.unmanaged_done_other, nodes.length),
          {label: m.record.undo, onClick: () => void apply(false)});
      })()},
    ]);
    shell.show(this.element.getRootNode() as Node);
  }

  /**
   * Removes ignored records nobody has seen for thirty days, after a confirmation that names them.
   * A device Home Assistant still lists would come back among the new devices: it is not
   * ticked in advance, and the window says so.
   */
  private confirmRemoveIgnored(stale: {node_id: string; name: string; seen_at?: number | null; listed: boolean}[]) {
    const m = this.host.messages(), a = m.addresses, language = this.host.language();
    const shell = this.dialogShell();
    shell.setHeader({icon: "mdi:broom", title: a.todo_stale_title,
      subtitle: this.host.plural(a.todo_stale_one, a.todo_stale_other, stale.length)
        .replace("{period}", periodText(this.host.language(), (this.host.snapshot()?.thresholds ?? defaultThresholds).stale_ignored_days, "day"))});
    const chosen = new Set(stale.filter(item => !item.listed).map(item => item.node_id));
    const list = document.createElement("ul");
    list.className = "nc-stale-list";
    const actions = () => shell.setActions([
      {label: m.placement.close, kind: "secondary", onClick: () => shell.requestClose()},
      {label: this.host.plural(a.stale_remove_one, a.stale_remove_other, chosen.size), kind: "destructive", disabled: !chosen.size,
        onClick: () => void remove()},
    ]);
    for (const record of stale) {
      const item = document.createElement("li");
      const label = document.createElement("label");
      const tick = document.createElement("input");
      tick.type = "checkbox";
      tick.checked = chosen.has(record.node_id);
      tick.onchange = () => {
        if (tick.checked) chosen.add(record.node_id); else chosen.delete(record.node_id);
        actions();
      };
      const name = document.createElement("span");
      name.textContent = record.name;
      const detail = document.createElement("small");
      detail.textContent = [record.seen_at ? a.stale_seen.replace("{when}", new Intl.DateTimeFormat(language,
        {day: "numeric", month: "short", year: "numeric", timeZone: this.host.timeZone()}).format(new Date(record.seen_at * 1000)))
        : a.stale_never, record.listed ? a.stale_listed : ""].filter(Boolean).join(" · ");
      label.append(tick, name, detail);
      item.append(label);
      list.append(item);
    }
    const note = document.createElement("p");
    note.className = "nc-field-help";
    note.textContent = a.stale_text;
    shell.body.replaceChildren(list, note);
    const remove = async () => {
      const hass = this.host.hass();
      if (!hass) return;
      shell.setBusy(true);
      try {
        await hass.callWS({type: "ha_network_center/remove_ignored", node_ids: [...chosen]});
        console.info("[ha_network_center] Removed stale ignored records: count=%d", chosen.size);
        shell.dialog.close();
        this.host.showToast(this.host.plural(a.stale_done_one, a.stale_done_other, chosen.size));
        this.update();
      } catch (error) {
        const code = (error as {code?: string} | null)?.code;
        console.warn("[ha_network_center] Removal of ignored records refused: code=%s", code ?? "failed");
        shell.showBanner("warning", m.record.conflict_title, code === "in_use" ? m.workshop.in_use : m.workshop.failed);
      } finally { shell.setBusy(false); }
    };
    actions();
    shell.show(this.element.getRootNode() as Node);
  }

  private async switchOff(nodes: TopologyNode[]) {
    const w = this.host.messages().workshop;
    let applied = 0;
    for (const node of nodes) {
      if (!await this.host.setSwitchedOff(node.node_id, true)) break;
      applied++;
    }
    console.info("[ha_network_center] Declared stale faults switched off: count=%d", applied);
    if (!applied) return;
    const done = nodes.slice(0, applied);
    this.host.showToast(this.host.plural(w.switched_one, w.switched_other, applied), {
      label: this.host.messages().record.undo,
      onClick: () => void (async () => { for (const node of done) await this.host.setSwitchedOff(node.node_id, false); })(),
    });
  }

  private dialogShell() {
    return this.dialog ??= new DialogShell("workshop-dialog", this.host.messages().record.close);
  }

  // ── Equipment ──────────────────────────────────────────────────────────────────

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
    return setup?.services ? base + " " + this.host.plural(w.services_one, w.services_other, setup.services) : base;
  }

  private chips(node: TopologyNode) {
    const w = this.host.messages().workshop;
    const language = this.host.language();
    const setup = node.setup;
    const chips: string[] = [];
    if (setup?.critical) chips.push(w.chip_critical);
    if (setup?.absence_alert_minutes) chips.push(w.chip_absence.replace("{minutes}",
      setup.absence_alert_minutes.toLocaleString(language, {style: "unit", unit: "minute", unitDisplay: "short"})));
    if (setup?.intermittent) chips.push(w.chip_intermittent);
    if (setup?.grace_period != null) chips.push(w.chip_grace.replace("{seconds}",
      setup.grace_period.toLocaleString(language, {style: "unit", unit: "second", unitDisplay: "short"})));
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
        return {text: (seenWired(node) ? w.parent_network_wired : w.parent_network).replace("{name}", names.get(node.network_router_id)!),
          warning: !node.access_point_unknown};
      }
      return {text: w.unplaced, warning: true};
    }
    const links: Record<string, string> = m.link_options;
    const link = links[node.link ?? "unknown"] ?? links.unknown;
    const speed = node.link === "wired" && node.speed_mbps
      ? (node.speed_mbps >= 1000 ? (node.speed_mbps / 1000).toLocaleString(language) + " Gbit/s"
        : node.speed_mbps.toLocaleString(language) + " Mbit/s") : "";
    return {text: [names.get(node.parent_id), [link.toLocaleLowerCase(language), speed].filter(Boolean).join(" ")].join(" · "), warning: false};
  }

  private renderEquipment() {
    const panel = this.panels.get("equipment")!;
    const snapshot = this.host.snapshot();
    if (!snapshot || this.tab !== "equipment") return;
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
    count.textContent = this.host.plural(w.selected_one, w.selected_other, this.selected.size);
    // Maintenance covers the selected records it pauses something for: observed equipment
    // alone opens no incident, so the action leaves the bar when no other record is selected.
    const pausable = [...this.selected].filter(id => maintenancePauses(snapshot.nodes, id));
    bar.append(count,
      this.button(w.move, "secondary", () => this.openMove()),
      this.button(w.tracking, "secondary", () => this.openTracking()),
      // How the selected equipment get their address: reserved on the router, set on the equipment, or dynamic.
      this.button(m.plan.assign_action, "secondary", () => this.host.openAssignment([...this.selected])),
      ...(pausable.length ? [this.button(w.maintenance, "secondary", () => this.host.quickMaintenance(pausable))] : []),
      // One selected record can be removed from here: the native removal opens on it.
      ...(this.selected.size === 1 ? [this.button(w.remove_selected, "secondary",
        () => this.host.openOptions("remove_node", w.remove, undefined, {node_id: [...this.selected][0]}))] : []),
      this.button(w.clear, "quiet", () => { this.selected.clear(); this.renderEquipment(); }));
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
      check.setAttribute("aria-label", w.select_row.replace("{name}", node.name));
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
      kind.textContent = [nativeValue(language, node.node_type ?? "device"), node.organization?.area, node.ip ?? macText(node)]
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
      ? w.table_footer.replace("{shown}", shown.length.toLocaleString(language)).replace("{total}", ordered.length.toLocaleString(language))
      : w.empty_search.replace("{query}", this.query.trim());
    const box = document.createElement("div");
    box.className = "nc-table-box";
    box.append(header, table, bar, footer);
    // Keep the search field focused while it filters.
    const typing = this.element.getRootNode() instanceof ShadowRoot
      && (this.element.getRootNode() as ShadowRoot).activeElement === this.searchInput;
    panel.replaceChildren(box);
    if (typing) this.searchInput.focus();
  }

  /** The starting points of a new record, each with the source it comes from. */
  private openAddMenu() {
    const m = this.host.messages();
    const w = m.workshop;
    const shell = this.dialogShell();
    shell.setHeader({icon: "mdi:plus-network-outline", title: w.add_title});
    const list = document.createElement("div");
    list.className = "nc-menu-list";
    const entry = (title: string, hint: string, action: () => void) => {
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
    };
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
    shell.setHeader({icon: "mdi:file-tree-outline", title: this.host.plural(w.move_title_one, w.move_title_other, count)});
    const blocked = this.blockedParents(snapshot, targets);
    const parent = document.createElement("select");
    parent.add(new Option(w.move_root, ""));
    for (const {node, depth} of treeOrder(snapshot.nodes, language)) {
      if (blocked.has(node.node_id)) continue;
      parent.add(new Option(" ".repeat(Math.min(depth, 6)) + node.name, node.node_id));
    }
    // The dialog opens on where the records are: their parent, when they share one.
    const parents = new Set(snapshot.nodes.filter(node => targets.has(node.node_id)).map(node => node.parent_id ?? ""));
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
        {parent_id: parent.value || null, ...(link !== "keep" ? {link} : {})},
        this.host.plural(w.moved_one, w.moved_other, count))},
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
    shell.setHeader({icon: "mdi:eye-check-outline", title: this.host.plural(w.tracking_title_one, w.tracking_title_other, count)});
    // The dialog opens on the current tracking; a mixed selection opens on none, and
    // nothing can be applied before a choice is made.
    const current = new Set((this.host.snapshot()?.nodes ?? []).filter(node => targets.has(node.node_id))
      .map(node => node.setup?.tracking ?? "supervise"));
    let tracking: string = current.size === 1 ? [...current][0] : "";
    const effect = document.createElement("p");
    effect.className = "nc-field-help";
    const effects: Record<string, string> = {supervise: r.supervise_effect, observe: r.observe_effect, ignore: r.ignore_effect};
    effect.textContent = effects[tracking] ?? "";
    const actions = () => shell.setActions([
      {label: m.placement.close, kind: "secondary", onClick: () => shell.requestClose()},
      {label: w.tracking_action, kind: "primary", disabled: !tracking, onClick: () => void this.applyBulk(shell, targets, {tracking},
        this.host.plural(w.tracked_one, w.tracked_other, count))},
    ]);
    const segments = shellSegmented(w.col_tracking, [
      {value: "supervise", label: m.inventory.supervise}, {value: "observe", label: r.observe_short},
      {value: "ignore", label: m.inventory.ignore},
    ], tracking, value => { tracking = value; effect.textContent = effects[value]; actions(); });
    shell.clearBanner();
    shell.body.replaceChildren(segments, effect);
    actions();
    shell.onClosed = undefined;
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
        targets.size, Object.keys(change).join(","));
      shell.dialog.close();
      // A change made from a device record leaves the selection of the table as it is.
      if (targets === this.selected) this.selected.clear();
      this.host.showToast(done);
      this.update();
    } catch (error) {
      const code = (error as {code?: string} | null)?.code;
      console.warn("[ha_network_center] Change to selected equipment refused: code=%s", code ?? "failed");
      shell.showBanner("warning", this.host.messages().record.conflict_title,
        code === "in_use" ? w.in_use : code === "invalid_topology" ? w.invalid_move : w.failed);
    } finally { shell.setBusy(false); }
  }

  // ── Maintenance and switch-offs ────────────────────────────────────────────────

  /** Maintenances set on purpose: the network, or a device (not those it inherits). */
  private activeMaintenance(snapshot: Snapshot) {
    return snapshot.nodes.filter(node => node.maintenance && !node.maintenance_inherited);
  }

  private renderMaintenance() {
    const panel = this.panels.get("maintenance")!;
    const snapshot = this.host.snapshot()!;
    const hass = this.host.hass();
    const m = this.host.messages();
    const w = m.workshop;
    const language = this.host.language();
    const zone = this.host.timeZone();
    const time = (seconds: number) => new Intl.DateTimeFormat(language, {hour: "2-digit", minute: "2-digit", timeZone: zone})
      .format(new Date(seconds * 1000));
    const left = (seconds: number) => {
      const minutes = Math.max(1, Math.round((seconds - Date.now() / 1000) / 60));
      return minutes >= 120 ? Math.round(minutes / 60).toLocaleString(language, {style: "unit", unit: "hour", unitDisplay: "short"})
        : minutes.toLocaleString(language, {style: "unit", unit: "minute", unitDisplay: "short"});
    };
    const below = (id: string) => {
      const children = new Map<string, string[]>();
      for (const node of snapshot.nodes) if (node.parent_id) children.set(node.parent_id, [...children.get(node.parent_id) ?? [], node.node_id]);
      const found: string[] = [];
      const stack = [...children.get(id) ?? []];
      while (stack.length) { const next = stack.pop()!; if (!found.includes(next)) { found.push(next); stack.push(...children.get(next) ?? []); } }
      return found;
    };
    const call = async (message: Record<string, unknown>, done: string) => {
      if (!hass) return;
      try {
        await hass.callWS(message);
        this.host.showToast(done);
      } catch (error) {
        console.warn("[ha_network_center] Maintenance change failed: code=%s", requestErrorCode(error));
        this.host.showToast(m.maintenance_change_failed);
      }
    };
    // In progress: what is paused now, with its end and a way to change it.
    const current = document.createElement("section");
    current.className = "nc-workshop-box";
    const currentTitle = document.createElement("h3");
    currentTitle.textContent = w.in_progress;
    current.append(currentTitle);
    const entry = (chip: string, name: string, line: string, actions: HTMLElement[], tone: ShellTone) => {
      const item = document.createElement("div");
      item.className = "nc-maintenance-item";
      const head = document.createElement("div");
      const badge = document.createElement("span");
      badge.className = "nc-chip";
      badge.dataset.tone = tone;
      badge.textContent = chip;
      const strong = document.createElement("strong");
      strong.textContent = name;
      head.append(badge, strong);
      const detail = document.createElement("small");
      detail.textContent = line;
      const row = document.createElement("div");
      row.className = "nc-todo-actions";
      row.append(...actions);
      item.append(head, detail, row);
      return item;
    };
    const extend = (until: number | null, nodeId?: string) => this.button(w.extend, "secondary", () => {
      const base = Math.max(until ?? Date.now() / 1000, Date.now() / 1000);
      const seconds = Math.min(604800, Math.round(base + 3600 - Date.now() / 1000));
      void call({type: "ha_network_center/set_maintenance", enabled: true, ...(nodeId ? {node_id: nodeId} : {}), duration_seconds: seconds},
        w.extended.replace("{time}", time(Date.now() / 1000 + seconds)));
    });
    if (snapshot.global_maintenance) {
      const until = snapshot.global_maintenance_until;
      current.append(entry(m.maintenance, w.whole, until ? w.until.replace("{time}", time(until)).replace("{left}", left(until)) : w.open_ended, [
        ...(until ? [extend(until)] : []),
        this.button(w.end, "quiet", () => void call({type: "ha_network_center/set_maintenance", enabled: false}, w.ended)),
      ], "info"));
    }
    for (const node of this.activeMaintenance(snapshot)) {
      const covered = below(node.node_id).length;
      const until = node.maintenance_until;
      current.append(entry(m.maintenance, node.name + (covered ? " " + this.host.plural(w.behind_one, w.behind_other, covered) : ""),
        until ? w.until.replace("{time}", time(until)).replace("{left}", left(until)) : w.open_ended, [
          ...(until ? [extend(until, node.node_id)] : []),
          this.button(w.end, "quiet", () => void call({type: "ha_network_center/set_maintenance", enabled: false, node_id: node.node_id}, w.ended)),
        ], "info"));
    }
    for (const node of snapshot.nodes.filter(item => item.switched_off)) {
      const since = node.switched_off_since;
      const date = since ? new Intl.DateTimeFormat(language, {day: "numeric", month: "short", timeZone: zone}).format(new Date(since * 1000)) : "";
      current.append(entry(w.chip_off, node.name, w.off_since.replace("{date}", date), [
        this.button(w.withdraw, "quiet", () => void this.host.setSwitchedOff(node.node_id, false).then(ok => { if (ok) this.host.showToast(w.withdrawn); })),
      ], "neutral"));
    }
    if (current.children.length === 1) {
      const nothing = document.createElement("p");
      nothing.className = "nc-workshop-empty";
      nothing.textContent = w.nothing_paused;
      current.append(nothing);
    }
    // A new maintenance: a device (and what it carries) or the whole network, deliberately.
    const create = document.createElement("section");
    create.className = "nc-workshop-box";
    const createTitle = document.createElement("h3");
    createTitle.textContent = w.new_title;
    const scope = document.createElement("fieldset");
    scope.className = "nc-choices";
    const legend = document.createElement("legend");
    legend.textContent = w.on_what;
    scope.append(legend);
    const select = document.createElement("select");
    select.add(new Option(w.choose_device, ""));
    // Observed equipment with nothing supervised below it has nothing to pause: it is left out.
    for (const {node, depth} of treeOrder(snapshot.nodes, language)) {
      if (maintenancePauses(snapshot.nodes, node.node_id)) select.add(new Option(" ".repeat(Math.min(depth, 6)) + node.name, node.node_id));
    }
    select.value = [...select.options].some(option => option.value === this.maintenanceNode) ? this.maintenanceNode : "";
    const covered = this.maintenanceNode ? below(this.maintenanceNode) : [];
    const names = new Map(snapshot.nodes.map(node => [node.node_id, node.name]));
    const coverage = document.createElement("small");
    coverage.className = "nc-field-help";
    coverage.textContent = !this.maintenanceNode ? "" : covered.length
      ? this.host.plural(w.covers_one, w.covers_other, covered.length).replace("{names}",
        covered.slice(0, 8).map(id => names.get(id)).join(", ") + (covered.length > 8 ? "…" : ""))
      : w.covers_nothing;
    select.onchange = () => { this.maintenanceNode = select.value; this.maintenanceScope = "device"; this.renderMaintenance(); };
    const option = (value: "device" | "network", title: string, hint: string, detail?: HTMLElement[]) => {
      const box = document.createElement("div");
      box.className = "nc-choice";
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.type = "radio";
      input.name = "nc-maintenance-scope";
      input.checked = this.maintenanceScope === value;
      input.onchange = () => { this.maintenanceScope = value; this.renderMaintenance(); };
      const text = document.createElement("span");
      text.className = "nc-choice-text";
      const heading = document.createElement("span");
      heading.textContent = title;
      const line = document.createElement("small");
      line.textContent = hint;
      text.append(heading, ...(hint ? [line] : []));
      label.append(input, text);
      box.append(label);
      if (detail && this.maintenanceScope === value) {
        const extra = document.createElement("div");
        extra.className = "nc-choice-detail";
        extra.append(...detail);
        box.append(extra);
      }
      scope.append(box);
    };
    option("device", w.one_device, "", [select, coverage]);
    option("network", w.whole, w.whole_hint);
    const durations = maintenanceChoices(language, m);
    if (!durations.some(choice => choice.seconds === this.maintenanceSeconds)) this.maintenanceSeconds = 3600;
    const during = document.createElement("div");
    during.className = "nc-field";
    const duringTitle = document.createElement("span");
    duringTitle.className = "nc-subtitle";
    duringTitle.textContent = w.during;
    const chips = document.createElement("div");
    chips.className = "nc-duration-chips";
    chips.setAttribute("role", "radiogroup");
    chips.setAttribute("aria-label", w.during);
    for (const choice of durations) {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "filter-chip";
      chip.setAttribute("role", "radio");
      chip.setAttribute("aria-checked", String(choice.seconds === this.maintenanceSeconds));
      chip.textContent = choice.label;
      chip.onclick = () => { this.maintenanceSeconds = choice.seconds; this.renderMaintenance(); };
      chips.append(chip);
    }
    const ends = document.createElement("small");
    ends.className = "nc-field-help";
    ends.textContent = this.maintenanceSeconds ? w.ends_at.replace("{time}", time(Date.now() / 1000 + this.maintenanceSeconds)) : w.no_end;
    during.append(duringTitle, chips, ends);
    const network = this.maintenanceScope === "network";
    const total = covered.length + 1;
    const start = this.button(network ? w.start_network : this.host.plural(w.start_one, w.start_other, total), "primary", () => {
      const seconds = Math.min(this.maintenanceSeconds, 604800);
      void call({type: "ha_network_center/set_maintenance", enabled: true, ...(network ? {} : {node_id: this.maintenanceNode}),
        ...(seconds ? {duration_seconds: seconds} : {})}, w.started).then(() => console.info(
        "[ha_network_center] Started maintenance from Administration: scope=%s, covered=%d", network ? "network" : "device", network ? 0 : total));
    });
    start.disabled = !network && !this.maintenanceNode;
    const footer = document.createElement("div");
    footer.className = "nc-workshop-footer";
    footer.append(start);
    create.append(createTitle, scope, during, footer);
    const grid = document.createElement("div");
    grid.className = "nc-workshop-columns";
    grid.append(current, create);
    panel.replaceChildren(grid);
  }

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
    if (waiting.length) actions.append(this.button(m.placement.choose_waiting.replace("{count}", waiting.length.toLocaleString(language)),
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
    panel.replaceChildren(transfer, settings);
  }

  private async readFile() {
    const file = this.fileInput.files?.[0];
    this.fileInput.value = "";
    if (!file) return;
    const w = this.host.messages().workshop;
    if (file.size > 524288) { this.host.showToast(w.file_too_large); return; }
    console.debug("[ha_network_center] Read a YAML file for import: bytes=%d", file.size);
    this.host.importFile(await file.text());
  }

  private async downloadSettings() {
    const hass = this.host.hass();
    const m = this.host.messages();
    if (!hass) return;
    try {
      const result = await hass.callWS<{yaml: string}>({type: "ha_network_center/export_topology", settings: true});
      const url = URL.createObjectURL(new Blob([result.yaml], {type: "application/yaml"}));
      const link = document.createElement("a");
      link.href = url;
      link.download = "network-center-settings.yaml";
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      console.debug("[ha_network_center] Started the settings backup download");
    } catch (error) {
      console.warn("[ha_network_center] Settings backup export failed: code=%s", requestErrorCode(error));
      this.host.showToast(m.export_failed);
    }
  }
}

const workshopStyles = `
  /* Administration: a row of section tabs, then one section at a time. */
  .nc-workshop {display:grid;gap:16px;container-type:inline-size}
  .nc-workshop-nav {display:flex;gap:6px;overflow-x:auto;scrollbar-width:none;padding-block:2px}
  .nc-workshop-nav button {flex:none;display:inline-flex;align-items:center;gap:8px;min-height:40px;padding:0 16px;border:0;border-radius:12px;
    font:inherit;font-size:var(--nc-font-m);color:var(--secondary-text-color);background:transparent;cursor:pointer}
  .nc-workshop-nav button[aria-selected=true] {font-weight:500;color:var(--primary-text-color);
    background:color-mix(in srgb,var(--topology-accent) 16%,transparent)}
  .nc-workshop-nav button:focus-visible {outline:2px solid var(--primary-color);outline-offset:1px}
  .nc-workshop-count {min-width:20px;padding:0 6px;border-radius:10px;font-size:var(--nc-font-s);font-variant-numeric:tabular-nums;
    text-align:center;color:var(--secondary-text-color);background:color-mix(in srgb,var(--primary-text-color) 8%,transparent)}
  .nc-workshop-count[data-alert] {color:var(--primary-text-color);background:color-mix(in srgb,var(--topology-warning,#f0a020) 30%,transparent)}
  .nc-workshop-panel {margin:0;padding:0;border:0;border-radius:0;min-width:0}
  .nc-workshop-panel[hidden] {display:none}
  .nc-workshop-empty {margin:0;padding:16px;color:var(--secondary-text-color)}
  .nc-workshop-box {display:grid;gap:12px;align-content:start;margin:0;padding:20px;border-radius:20px;min-width:0;
    background:var(--card-background-color,Canvas);border:1px solid var(--divider-color)}
  .nc-workshop-box h3,.nc-todo-card h3,.nc-table-header h3 {margin:0;font-size:var(--nc-font-l);font-weight:500}
  .nc-workshop-box p {margin:0}
  .nc-workshop-columns {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,22rem),1fr));gap:16px;align-items:start}
  .nc-workshop-footer {display:flex;justify-content:flex-end}
  .nc-link {padding:0;border:0;background:transparent;font:inherit;font-weight:500;text-align:start;color:var(--lt-accent-ink,var(--topology-accent));
    cursor:pointer;overflow-wrap:anywhere;min-block-size:24px}
  .nc-link:hover {text-decoration:underline}
  .nc-link:focus-visible {outline:2px solid var(--primary-color);outline-offset:2px;border-radius:4px}
  /* To do: one card per finding, its tone in the title colour only. */
  .nc-todo-grid {display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,16rem),1fr));gap:12px}
  .nc-todo-card {display:flex;flex-direction:column;gap:10px;padding:16px;border-radius:16px;min-width:0;
    background:var(--card-background-color,Canvas);border:1px solid var(--divider-color)}
  .nc-todo-card h3 {font-size:var(--nc-font-s);font-weight:500}
  .nc-todo-card[data-tone=critical] h3 {color:var(--topology-critical)}
  .nc-todo-card[data-tone=warning] h3 {color:var(--warning-color,#b26b00)}
  .nc-todo-card[data-tone=info] h3 {color:var(--lt-accent-ink,var(--topology-accent))}
  .nc-todo-card p {margin:0;flex:1;font-size:var(--nc-font-m);line-height:20px}
  .nc-todo-actions {display:flex;flex-wrap:wrap;align-items:center;gap:8px}
  .nc-todo-list {margin:0;padding:0;list-style:none;display:grid;gap:4px;max-height:16rem;overflow:auto}
  .nc-todo-list[hidden] {display:none}
  .nc-todo-list li {display:flex;flex-wrap:wrap;align-items:center;gap:4px 10px}
  .nc-todo-list li small {color:var(--secondary-text-color);font-size:var(--nc-font-s)}
  .nc-todo-list li .nc-button {margin-inline-start:auto}
  /* Equipment: a table on a wide screen, two lines per record on a phone. */
  .nc-table-box {display:grid;border-radius:20px;overflow:clip;background:var(--card-background-color,Canvas);
    border:1px solid var(--divider-color)}
  .nc-table-header {display:flex;flex-wrap:wrap;align-items:center;gap:12px;padding:16px 20px}
  .nc-table-header h3 {flex:1 1 12rem}
  .nc-table-header input[type=search] {flex:1 1 16rem;box-sizing:border-box;min-height:44px;padding:0 12px;border:1px solid var(--divider-color);
    border-radius:12px;font:inherit;color:inherit;background:transparent}
  /* The selection bar stands under the rows and stays at the bottom of the view while the
     table scrolls: it takes no row away above the table and stays in reach deep in the list. */
  .nc-selection-bar {display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:10px 20px;position:sticky;bottom:0;z-index:1;
    background:color-mix(in srgb,var(--topology-accent) 12%,var(--card-background-color,Canvas));
    border-block:1px solid var(--divider-color);box-shadow:0 -4px 12px -8px rgb(0 0 0 / .45)}
  .nc-selection-bar[hidden] {display:none}
  .nc-selection-bar > span {flex:1 1 8rem;font-weight:500}
  .nc-table {display:grid}
  .nc-row {display:grid;grid-template-columns:44px minmax(10rem,1.3fr) minmax(9rem,1.2fr) minmax(6rem,.6fr) minmax(8rem,1fr) minmax(7rem,1fr);
    align-items:center;gap:8px;min-height:56px;padding:6px 20px 6px 8px;border-top:1px solid var(--divider-color);font-size:var(--nc-font-m)}
  .nc-row[data-selected] {background:color-mix(in srgb,var(--topology-accent) 8%,transparent)}
  .nc-row-head {min-height:40px;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .nc-row > div:first-child {display:flex;justify-content:center}
  .nc-row input[type=checkbox] {width:20px;height:20px;margin:0;accent-color:var(--topology-accent)}
  /* Touch: check boxes and radio buttons keep a target of at least 24 px. */
  @media (pointer:coarse),(max-width:600px) {
    input:is([type=checkbox]:not([role=switch]),[type=radio]) {min-width:24px;min-height:24px}
  }
  .nc-cell-name {display:grid;gap:2px;min-width:0;padding-inline-start:calc(var(--depth,0) * 12px)}
  .nc-cell-name small,.nc-row-head {overflow-wrap:anywhere}
  .nc-cell-name small {font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .nc-cell-parent[data-warning] {color:var(--warning-color,#b26b00)}
  .nc-row > div {min-width:0;overflow-wrap:anywhere}
  .nc-row-chips {display:flex;flex-wrap:wrap;gap:4px}
  .nc-row-chips .nc-chip {font-size:var(--nc-font-s)}
  .nc-table-footer {margin:0;padding:12px 20px;border-top:1px solid var(--divider-color);font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  @container (max-width:760px) {
    .nc-row-head {display:none}
    .nc-row {grid-template-columns:36px minmax(0,1fr) auto;grid-template-areas:"check name tracking" ". parent parent" ". presence settings";
      gap:2px 8px;padding:10px 14px 10px 4px}
    .nc-row > div:nth-child(1) {grid-area:check;align-self:start;padding-top:2px}
    .nc-row > .nc-cell-name {grid-area:name;padding-inline-start:0}
    .nc-row > .nc-cell-parent {grid-area:parent;font-size:var(--nc-font-s)}
    .nc-row > .nc-cell-tracking {grid-area:tracking;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
    .nc-row > .nc-cell-presence {grid-area:presence;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
    .nc-row > .nc-cell-settings {grid-area:settings;justify-self:end}
    .nc-table-header {padding:14px}
  }
  /* Maintenance and switch-offs. */
  .nc-maintenance-item {display:grid;gap:6px;padding-block:12px;border-top:1px solid var(--divider-color)}
  .nc-maintenance-item > div:first-child {display:flex;flex-wrap:wrap;align-items:center;gap:8px}
  .nc-maintenance-item small {color:var(--secondary-text-color);font-size:var(--nc-font-s)}
  .nc-duration-chips {display:flex;flex-wrap:wrap;gap:6px}
  .nc-duration-chips .filter-chip {min-height:36px;font-size:var(--nc-font-m)}
  .filter-chip[aria-checked="true"] {border-color:transparent;font-weight:500;color:var(--nc-on-accent,#fff);background:var(--topology-accent)}
  .nc-menu-rich {display:grid;gap:2px;padding-block:10px}
  .nc-menu-rich small {font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .nc-menu-more {display:flex;flex-wrap:wrap;gap:4px 8px}
`;
