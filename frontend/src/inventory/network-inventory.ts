type InventoryPolicy = "review" | "supervise" | "observe" | "ignore";
type InventoryRole = "presence" | "access_point" | "band";
interface InventoryRow {
  key: string; name: string; policy: InventoryPolicy; node: string | null; device: string | null;
  report_review?: {owner:string; status:"confirmed" | "rejected"; auto?:boolean};
  // A configured router, switch or access point whose address is next to this new device's.
  suggested_owner?: string;
  // The configured equipment a new device probably is, under another made-up address, and when it was last seen.
  known_as?: string;
  known_seen_at?: number;
  reports?: InventoryRow[]; providers?: string[]; mac_group?: string;
  // The devices that can be taken apart from an equipment, when it gathers several.
  gathered?: GatheredDevice[];
  sources: string[]; ip_conflict?: boolean; ips: string[]; macs: string[]; trackers: string[]; conflict: boolean; publish: InventoryRole[];
  // Reported identity facts (manufacturer, model, type) with the source of each.
  identity?: {field: string; value: string; source: string}[];
  // The sources that see the device on the network now.
  seen_now?: string[];
  // Vendor of the MAC prefix, given only when the record reports no manufacturer.
  vendor?: string;
  // A name an identification probe obtained, when no source reports a host name.
  probe_name?: {value: string; source: ProbeName};
}
/** One device an equipment gathers: its addresses, the reports that name it, and whether an administrator joined it. */
interface GatheredDevice {kind: "own" | "report" | "address"; macs: string[]; keys: string[]; by_hand: boolean; name: string | null}
// `undo` names the association a decision made, while it can be undone.
interface NetworkInventoryResult {undo?: string; aliases?:Record<string,string>;rows: InventoryRow[]; token: string; scan_status?: {last:string|null; next:string|null; changes:number; error:boolean}}

type InventoryCategory = "duplicates"|"new_devices"|"known"|"ignored";
/** What the list of devices shows: the devices to sort, the configured equipment, the ignored ones, or the updates of the equipment. */
type DeviceList = "sort" | "known" | "ignored" | "updates";

/** What the list of devices takes from Administration, which draws the tree of the configured equipment. */
interface ConfiguredDevices {
  /** How many configured equipment the words name; all of them without words. */
  count(term: string): number;
  /** The table of the configured equipment the words name, with its selection bar and what stands under it. */
  table(term: string): HTMLElement;
  /** How many updates wait to be installed, and the view that lists them. */
  updates(): {waiting: number; view(): HTMLElement};
  /** Opens a blank record. */
  add(): void;
}

// A report still waiting for an answer. A report that shares its address with a single
// configured equipment is accepted by the backend and never waits.
function pendingReports(item:InventoryRow) {
  return (item.reports ?? []).filter(report=>!report.report_review);
}

// What asks for a decision: an owner with a waiting report, or a new device whose address
// is next to one of a configured equipment and may be another interface of it, or that carries
// the name of one that is no longer seen.
function awaitsReview(item:InventoryRow) {
  return pendingReports(item).length > 0 || Boolean(item.suggested_owner ?? item.known_as);
}

// Decisions one record asks for: one per waiting report, one for a proposed equipment.
function reviewCount(item:InventoryRow) {
  return pendingReports(item).length + (item.suggested_owner ?? item.known_as ? 1 : 0);
}

function newDevice(item:InventoryRow) {
  return !item.node && item.policy === "review" && !item.suggested_owner && !item.known_as;
}

/**
 * The address shown beside a record's name: its first IP address, or else its first MAC
 * address, unless the record is named by that MAC address and would read it twice.
 */
function inventoryAddress(item: {name: string; ips: string[]; macs: string[]}) {
  const bare = (value: string) => value.toLowerCase().replace(/[^0-9a-f]/g, "");
  if (item.ips[0]) return item.ips[0];
  return item.macs[0] && bare(item.macs[0]) !== bare(item.name) ? item.macs[0] : "";
}

/**
 * The name an identification probe obtained for a device still known by its MAC address only,
 * with the probe that obtained it; empty otherwise. It is proposed, never applied.
 */
function inventoryProbeLine(item: {name: string; probe_name?: {value: string; source: string}}, template: string,
                            probeName: (key: string) => string) {
  if (!item.probe_name || !macLike(item.name)) return "";
  return fillText(template, {name: item.probe_name.value, source: probeName(item.probe_name.source)});
}

// A locally administered MAC address (second bit of its first byte set) is one a phone or a
// watch makes up for privacy, and may change; a record whose addresses are all of this kind
// says so.
function privateAddresses(item: {macs: string[]}): boolean {
  return item.macs.length > 0 && item.macs.every(mac => (Number.parseInt(mac.replaceAll("-", ":").slice(0, 2), 16) & 2) === 2);
}

class NetworkInventory {
  readonly element = document.createElement("div");
  private opened = false;
  private body = document.createElement("div");
  private status = document.createElement("p");
  private data?: NetworkInventoryResult;
  private generation = 0;
  private selected = "";
  // The line that opened the record in view: several questions can concern one equipment.
  private line = "";
  // What the list shows: the configured equipment until a card, an address or the reader asks for another state.
  private list: DeviceList = "known";
  private query = "";
  // The search field is the same element from one drawing to the next: its text, its caret and its focus stay.
  private search = document.createElement("input");
  private filtersExpanded = false;
  // The state whose list was drawn last: drawn again, that list keeps its place.
  private drawnList?: DeviceList;
  /** What Administration draws of the configured equipment, set once both exist. */
  configured?: ConfiguredDevices;
  private lastError = "";
  private includeOptional = false;
  // A record opened from a review list opens in a dialog above that list, a bottom
  // sheet on a phone, so the list keeps its filter, its position and its focus.
  private record: InventoryRecordDialog;
  private visible: string[] = [];
  private messages?: TopologyMessages;
  constructor(private hass: () => TopologyHass | undefined, private openSettings: () => void,
              private openNode: (nodeId: string) => void = () => {},
              private node: (nodeId: string) => TopologyNode | undefined = () => undefined,
              private carried: (nodeId: string) => number = () => 0,
              private removal: (request: RemovalRequest) => void = () => {},
              private told: (text: string, follow?: {label: string; onClick: () => void}) => void = () => {}) {
    this.element.className = "wifi-inventory";
    this.element.setAttribute("role","region");
    this.body.className = "inventory-body";
    this.status.setAttribute("role","status");
    this.search.type = "search";
    this.search.oninput = () => { this.query = this.search.value; this.draw(); };
    this.record = new InventoryRecordDialog({
      rows: () => this.data?.rows ?? [],
      openNode: nodeId => this.openNode(nodeId),
      node: nodeId => this.node(nodeId),
      carried: nodeId => this.carried(nodeId),
      messages: () => this.messages,
      hass: this.hass,
      decide: decision => this.decide(decision),
      answerKnown: (row, same) => this.answerKnown(row, same),
      separate: (row, part) => this.separate(row, part),
      undoToken: () => this.undoToken,
      undoAnswer: token => this.undoAnswer(token),
      sourceNames: row => this.sourceNames(row),
      providerName: key => this.providerName(key),
      compare: row => this.compare(row),
      remove: row => this.remove(row),
      identity: key => { const hass = this.hass(); return hass && this.messages ? inventoryIdentity(hass, this.messages, key) : undefined; },
      told: (text, follow) => this.told(text, follow),
      closed: key => {
        console.debug("[ha_network_center] Closed an inventory record dialog");
        // Opened from the record of an equipment, the window gives the focus back to that record.
        const returned = this.recordReturn;
        this.recordReturn = undefined;
        if (returned) { returned(); return; }
        this.selected = key;
        this.draw();
        // The line of a record that left with its answer is gone: the focus goes to the category in view.
        const lines = '.inventory-results [data-item="' + CSS.escape(key) + '"]';
        (this.body.querySelector<HTMLElement>(lines + '[data-line="' + CSS.escape(this.line) + '"]') ?? this.body.querySelector<HTMLElement>(lines)
          ?? this.body.querySelector<HTMLElement>('[aria-pressed="true"]'))?.focus({preventScroll:true});
      },
    }, () => this.dialogHost());
    this.element.append(this.body, this.status);
  }
  /** Whether the inventory is in view: it is read each time it comes back into it. */
  get open() { return this.opened; }
  set open(open: boolean) {
    if (open === this.opened) return;
    this.opened = open;
    if (open) void this.load();
    else this.closeDialog();
  }
  /** Whether another record can take the place of the one in view, whose unsaved changes warn once. */
  leaveRecord() { return this.record.leave(); }
  /**
   * Opens the record a key names; false when the inventory holds it no more, undefined when it
   * cannot be read. A device known by its MAC address changes key once it is added: the row
   * that carries that address then stands for it. `added` opens the record of its equipment; an
   * equipment without one in view (an ignored one) opens in the inventory.
   */
  async openEquipment(key:string, compare=false, added?: (nodeId: string) => boolean): Promise<boolean|undefined> {
    const mac = key.startsWith("mac:") ? key.slice(4) : "";
    const find = (data?:NetworkInventoryResult) => {
      const canonical = data?.aliases?.[key] ?? key;
      const items = (owner:InventoryRow) => [owner,...(owner.reports ?? [])];
      const carrying = mac ? data?.rows.filter(owner=>items(owner).some(item=>item.macs.includes(mac))) ?? [] : [];
      return data?.rows.find(owner=>items(owner).some(item=>[item.key,item.node,item.device].some(id=>id===canonical)))
        ?? carrying.find(owner=>owner.node) ?? carrying[0];
    };
    const data = await this.load();
    if (!data) return undefined;
    let row = find(data);
    if (!row && !this.includeOptional) {
      row = find(await this.load(undefined,false,true));
      if (row) this.includeOptional = true;
      else await this.load();
    }
    if (!row) return false;
    this.closeDialog();
    // A report of the equipment keeps its own window, where its question is asked.
    if (added && row.node && row.key !== key && !row.reports?.some(item=>[item.key,item.device].includes(key))
        && added(row.node)) return true;
    // A record opened from elsewhere (the Journal, an address) opens alone, in the state it
    // belongs to. Over another tab the list of devices keeps its state and its selection: the
    // reader finds it as it was left.
    const category = !row.node && row.policy === "review" ? "new_devices" : row.policy === "ignore" ? "ignored" : "known";
    if (this.element.getClientRects().length) {
      this.list = category === "new_devices" ? "sort" : category;
      this.selected = row.key;
      this.open = true;
      this.draw();
      this.element.scrollIntoView({block:"nearest"});
    }
    this.record.open([row.key], row.key, category);
    if (compare) this.compare(row);
    return true;
  }
  // Windows stand on the page, not in the list of devices, which is hidden while another tab
  // shows: the same window opens over the inventory list and over a view of the network.
  private dialogHost(): Node {
    const root = this.element.getRootNode();
    return root instanceof ShadowRoot ? root : root instanceof Document ? root.body : this.element;
  }
  private recordReturn?: () => void;
  /**
   * Opens the tracking and reports of a configured equipment over the view in use. From the
   * record of that equipment the inventory is read again first, so the window shows what a
   * decision would be checked against; from its line in the list of devices (`listed`) the
   * window opens on the inventory the list shows, and offers the way to the record. False when
   * the equipment's row cannot be read. `returned` runs when the window closes.
   */
  async openTracking(nodeId: string, returned: () => void, listed = false) {
    // A read that fails leaves the previous one in place: the window does not open on it.
    if (!(listed && this.data) && !await this.load()) return false;
    const row = this.rowOf(nodeId);
    if (!row) return false;
    console.debug("[ha_network_center] Opened the tracking window: from=%s", listed ? "list" : "record");
    this.recordReturn = returned;
    this.record.open([row.key], row.key, "known", false, !listed);
    return true;
  }
  /** The tracking window steps aside while the record of its equipment stands in its place. */
  stepAside() { this.record.stepAside(); }
  /** The tracking window comes back where the record stood, or closes with it (`close`). */
  stepBack(close: boolean) { this.record.stepBack(close); }
  /** The inventory row of a configured equipment, once the inventory was read. */
  rowOf(nodeId: string) {
    return this.data?.rows.find(row => row.node === nodeId);
  }
  /** Who sees a configured equipment and how many reports are attached to it, once the inventory was read. */
  seenBy(nodeId: string): {names: string[]; reports: number} | undefined {
    const row = this.rowOf(nodeId);
    return row && {names: this.sourceNames(row), reports: (row.reports ?? []).length};
  }
  /** Answers whether a new device is the equipment proposed, then reads the inventory again. */
  private async answerKnown(row: InventoryRow, same: boolean) {
    return row.known_as ? this.ask({type: "ha_network_center/known_device", key: row.key, node_id: row.known_as, same}, "Known device answered") : "failed";
  }
  // Names the last association, or its end, while it can be undone.
  private undoToken?: string;
  /** Sends one decision with the token of the inventory in view; resolves with the refusal code. */
  async decide(decision: Record<string, unknown>) {
    this.undoToken = undefined;
    const result = await this.load({...decision, token: this.data?.token ?? ""});
    this.undoToken = result?.undo;
    return result ? undefined : this.lastError || "failed";
  }
  /** Takes apart a device an equipment gathers, then reads the inventory again. */
  private async separate(row: InventoryRow, part: GatheredDevice) {
    this.undoToken = undefined;
    return this.ask<{undo: string}>({type: "ha_network_center/separate_device", node_id: row.node, mac_addresses: part.macs, token: this.data?.token ?? ""},
      "Device taken apart", answer => { this.undoToken = answer.undo; });
  }
  /** Gives back what an association, or its end, wrote, then reads the inventory again. */
  private undoAnswer(token: string) {
    return this.ask({type: "ha_network_center/undo_inventory_answer", token}, "Inventory answer undone");
  }
  /** Sends one command about a device, then reads the inventory again; resolves with the refusal code. */
  private async ask<T>(command: Record<string, unknown>, what: string, done?: (answer: T) => void) {
    const hass = this.hass();
    if (!hass) return "failed";
    try {
      // Asked first: the arguments of an optional call are not read when there is nothing to call.
      const answer = await hass.callWS<T>(command);
      done?.(answer);
    } catch (error) {
      const code = requestErrorCode(error);
      console.warn("[ha_network_center] Inventory answer refused: what=%s, code=%s", what, code);
      if (code === "inventory_changed") void this.load();
      return code;
    }
    console.info("[ha_network_center] %s", what);
    return await this.load() ? undefined : this.lastError || "failed";
  }
  providerName(key:string) {
    return providerTitle(this.hass(), key);
  }
  private sourceNames(item:InventoryRow) {
    // A source the catalogs do not name is told by the name Home Assistant gives it, like any integration.
    // The tree itself is no source: that an equipment is declared is its state, not somebody who sees it.
    return [...item.sources.filter(s => s !== "topology").map(s => (this.messages && inventorySourceLabel(this.messages, s)) ?? this.providerName(s)),
      ...(item.providers ?? []).map(key => this.providerName(key))];
  }
  private compare(row:InventoryRow) {
    const hass = this.hass();
    if (hass && this.messages && this.data) compareInventoryEquipment(this.dialogHost(),hass,this.messages,row,this.data.rows,this.data.token,()=>void this.load());
  }
  /** Opens the window that removes the equipment or the device of a row, over the list. */
  private remove(row: InventoryRow) {
    const m = this.messages;
    if (!m) return;
    // The record in view gives way to the next one of its queue, or closes.
    const removed = () => this.record.gone(row.key);
    this.removal(row.node ? {nodeIds: [row.node], removed} : {removed, keys: [row.key], name: macLike(row.name) ? m.record.unidentified : row.name,
      detail: [m.removal.found, row.ips[0] ?? row.macs[0]].filter(Boolean).join(" · "),
      // An ignored device is already kept out: there is nothing else to offer it.
      ignore: row.policy === "ignore" ? undefined : () => this.decide({key: row.key, policy: "ignore", publish: []})});
  }
  /** Reads the inventory again after a change made elsewhere, when it is in view or was read. */
  changed() {
    if (this.data) void this.load();
  }
  private closeDialog() {
    this.record.close();
  }
  /** Shows one state of the list, as a card of To do or an address asks, with every device of that state. */
  showList(list: DeviceList) {
    this.closeDialog();
    this.list = list;
    this.query = this.search.value = "";
    this.open = true;
    this.draw();
  }
  /**
   * The network changed, or the selection of the configured equipment: what lists that equipment
   * is drawn again. The devices to sort and the ignored ones come from the inventory, which
   * draws them when it changes: there only the count of the configured equipment follows the
   * network, so that a line being read, or a group just unfolded, stays as it is.
   */
  redraw() {
    const known = this.body.querySelector<HTMLElement>('.inventory-groups [data-list="known"]');
    if ((this.list === "sort" || this.list === "ignored") && known && this.configured && this.messages) {
      const language = this.hass()?.language;
      known.textContent = this.messages.workflow.configured + " · "
        + this.configured.count(this.query.trim().toLocaleLowerCase(language)).toLocaleString(language);
      return;
    }
    this.draw();
  }
  /**
   * What waits in the inventory, for Administration › To do: decisions to take and new
   * devices. Reads the inventory once when it was not read yet.
   */
  async counts(): Promise<{review: number; fresh: number} | undefined> {
    const data = this.data ?? await this.load();
    if (!data) return undefined;
    return {review: data.rows.reduce((count, item) => count + reviewCount(item), 0),
      fresh: data.rows.filter(newDevice).length};
  }
  reset() {
    this.closeDialog();
    this.list = "known";
    this.query = this.search.value = "";
    this.generation++;
    this.data = undefined;
    this.selected = "";
    this.open = false;
    this.body.replaceChildren();
    this.status.textContent = "";
  }
  localize(m: TopologyMessages) {
    if (m === this.messages) return;
    this.messages = m;
    this.element.setAttribute("aria-label",m.inventory.title);
    this.draw();
  }
  // A read superseded by a newer one (opening the section while a device is being
  // located, for instance) resolves with that newer read, so callers never see an
  // empty inventory just because another read started first.
  private latest?: Promise<NetworkInventoryResult | undefined>;
  private latestGeneration = 0;
  private load(decision?: Record<string,unknown>, scan = false, includeOptional = this.includeOptional) {
    // read() takes its generation synchronously, before its first await.
    const read = this.read(decision, scan, includeOptional);
    this.latest = read;
    this.latestGeneration = this.generation;
    return read;
  }
  // The newer read when one superseded this one; nothing after a reset.
  private superseding(generation: number) {
    return this.latestGeneration !== generation ? this.latest : undefined;
  }
  private async read(decision: Record<string,unknown> | undefined, scan: boolean, includeOptional: boolean): Promise<NetworkInventoryResult | undefined> {
    const hass = this.hass();
    if (!hass) return;
    const generation = ++this.generation;
    this.body.inert = true;
    try {
      const result = await hass.callWS<NetworkInventoryResult>({type:"ha_network_center/network_inventory", scan, include_optional:includeOptional, ...(decision ? {decision} : {})});
      if (generation === this.generation) await learnIntegrationNames(hass, this.messages!,
        result.rows.flatMap(row => [row, ...(row.reports ?? [])]).flatMap(row => row.providers ?? []));
      if (generation !== this.generation) return this.superseding(generation);
      this.data = result;
      this.lastError = "";
      this.status.textContent = decision ? this.messages!.supervision_saved : "";
      if (decision?.report_action && decision.report_action !== "clear") {
        this.status.append(" ",inventoryButton(this.messages!.workflow.undo,()=>void this.load({
          report_action:"clear",key:decision.key,owner:decision.owner,token:result.token})));
      }
      return result;
    } catch (error) {
      if (generation !== this.generation) return this.superseding(generation);
      this.lastError = requestErrorCode(error);
      // A refused decision is explained inside the open record; the list keeps its status line.
      if (!this.record.isOpen) this.status.textContent = this.lastError === "inventory_in_use" ? this.messages!.inventory.in_use : this.messages!.inventory.failed;
    } finally {
      if (generation === this.generation) { this.body.inert = false; this.draw(); }
    }
  }
  // "Last discovery 2 min ago · next in 3 min · no change", in the reader's language.
  private scanSentence(labels: TopologyMessages) {
    const m = labels.inventory;
    const scan = this.data?.scan_status;
    if (!scan) return m.never_scanned;
    const language = this.hass()?.language;
    const relative = new Intl.RelativeTimeFormat(language, {numeric: "auto"});
    const ago = (value: string) => {
      const seconds = (new Date(value).getTime() - Date.now()) / 1000;
      const minutes = Math.round(seconds / 60);
      return Math.abs(minutes) < 60 ? relative.format(minutes, "minute")
        : Math.abs(minutes) < 1440 ? relative.format(Math.round(minutes / 60), "hour")
        : relative.format(Math.round(minutes / 1440), "day");
    };
    return [
      scan.error ? m.scan_error : "",
      scan.last ? fillText(m.last_scan, {when: ago(scan.last)}) : m.never_scanned,
      scan.next ? fillText(m.next_scan, {when: ago(scan.next)}) : "",
      scan.last ? (scan.changes ? fillText(pluralText(pluralForms(m, "changes"), language, scan.changes), {count: scan.changes.toLocaleString(language)}) : m.no_changes) : "",
    ].filter(Boolean).join(" · ");
  }
  /** What scrolls the list: the list itself, or the whole page where it has no height of its own (a phone). */
  private scroller(list: HTMLElement) {
    return getComputedStyle(list).overflowY === "auto" ? list : this.element.parentElement ?? list;
  }
  private draw() {
    const labels = this.messages;
    if (!labels) return;
    const m = labels.inventory, language = this.hass()?.language;
    const before = this.body.querySelector<HTMLElement>(".inventory-results"), strip = this.body.querySelector<HTMLElement>(".inventory-groups");
    const place = before && this.drawnList === this.list ? this.scroller(before).scrollTop : undefined;
    const slid = strip?.scrollLeft ?? 0;
    this.drawnList = this.list;
    // Read before the search field moves into the new drawing: moving it drops the focus.
    const root = this.element.getRootNode();
    const typing = root instanceof ShadowRoot && root.activeElement === this.search;
    // What stands above the list stays in view: the states, one line of tools, then the last
    // discovery. The list takes the rest of the page and is all that scrolls.
    const main = document.createElement("div"), top = document.createElement("div"), tools = document.createElement("div");
    main.className = "inventory-main";
    top.className = "inventory-top";
    tools.className = "inventory-toolbar";
    const discovery = document.createElement("div");
    discovery.className = "inventory-discovery";
    discovery.setAttribute("role","group");
    discovery.setAttribute("aria-label",m.discovery_title);
    const refresh = inventoryButton(m.scan, () => void this.load(undefined, true));
    refresh.className = "secondary-action";
    // On a phone the button keeps one line with a shorter label, its full name still read aloud.
    const settings = inventoryButton("", this.openSettings), whole = document.createElement("span"), short = document.createElement("span");
    settings.className = "inventory-tool";
    settings.setAttribute("aria-label",labels.discovery.configure);
    whole.className = "inventory-wide";
    whole.textContent = labels.discovery.configure;
    short.className = "inventory-narrow";
    short.textContent = labels.inventory_list.configure;
    settings.append(whole,short);
    discovery.append(refresh,settings);
    const scanLine = document.createElement("p");
    scanLine.className = "inventory-scan-status";
    scanLine.textContent = this.scanSentence(labels);
    const optional = document.createElement("input");
    optional.type = "checkbox";
    optional.checked = this.includeOptional;
    optional.onchange = () => { this.includeOptional = optional.checked; void this.load(); };
    const filters = document.createElement("details"), filterTitle = document.createElement("summary");
    filters.open = this.filtersExpanded;
    filters.ontoggle = () => { if (filters.isConnected) this.filtersExpanded = filters.open; };
    filterTitle.textContent = labels.panel_tasks.filters;
    const optionalLabel = document.createElement("label");
    optionalLabel.append(optional,m.show_optional);
    const filterBody = document.createElement("div");
    filterBody.className = "fold-menu-body";
    filterBody.append(optionalLabel);
    filters.append(filterTitle,filterBody);
    filters.className = "inventory-filters fold-menu";
    if (this.includeOptional) filters.dataset.used = "";
    bindFoldAsMenu(filters,() => true);
    // The search and its filters start the line of tools, above the devices they act on; a blank record ends it.
    this.search.placeholder = labels.panel_tasks.filter_inventory;
    this.search.setAttribute("aria-label",this.search.placeholder);
    if (this.search.value !== this.query) this.search.value = this.query;
    tools.append(this.search,filters,discovery);
    const configured = this.configured;
    if (configured) {
      const add = inventoryButton(labels.workshop.add, () => configured.add());
      // The one command of the line that adds something: drawn as the main action of a window is.
      add.className = "nc-button inventory-add";
      add.dataset.kind = "primary";
      add.setAttribute("aria-haspopup","dialog");
      tools.append(add);
    }
    // The devices of each state the words searched name: every device without words. One search
    // looks in every state, and each state says how many it found.
    const rows = this.data?.rows ?? [];
    const term = this.query.trim().toLocaleLowerCase(language);
    const found = (row: InventoryRow) => [row.name,...row.macs,...row.ips,...this.sourceNames(row),...(row.providers ?? [])]
      .some(value=>value.toLocaleLowerCase(language).includes(term));
    // A question answers to the name of the equipment it concerns too, any other line to those of its reports.
    const named = (entry: InventoryEntry) => !term || found(entry.item) || (entry.item.reports ?? []).some(found);
    const sorting: InventoryEntry[] = [
      ...inventoryEntries(rows.filter(awaitsReview), rows, labels).filter(entry => !term || found(entry.shown) || found(entry.item)),
      ...rows.filter(newDevice).map(item => ({item, shown: item, question: labels.record.question_new, fresh: true})).filter(named)];
    const ignored: InventoryEntry[] = rows.filter(item => item.policy === "ignore").map(item => ({item, shown: item})).filter(named);
    const updates = configured?.updates();
    const number = (count:number) => count.toLocaleString(language);
    const states = document.createElement("div");
    states.className = "inventory-groups view-switch";
    states.setAttribute("role","group");
    states.setAttribute("aria-label",m.title);
    const state = (list: DeviceList, label: string, count: number | undefined) => {
      const button = inventoryButton(count === undefined ? label : label + " · " + number(count), () => {
        if (this.list === list) return;
        this.closeDialog();
        this.list = list;
        console.debug("[ha_network_center] Devices list changed: state=%s", list);
        this.draw();
      });
      button.dataset.list = list;
      // A state is known by what it lists, whatever it counts: the one just chosen keeps the focus through the drawing.
      button.dataset.kept = "list-" + list;
      button.setAttribute("aria-pressed",String(this.list === list));
      states.append(button);
      return button;
    };
    // The inventory counts what waits and what is ignored once it was read; the configured equipment are known at once.
    state("sort", labels.workflow.to_sort, this.data ? sorting.length : undefined);
    state("known", labels.workflow.configured, configured ? configured.count(term) : undefined);
    state("ignored", labels.workflow.ignored, this.data ? ignored.length : undefined);
    // A shortcut, not a state: the same equipment, by what waits to be installed on them.
    if (updates) state("updates", labels.updates.mode, updates.waiting || undefined).classList.add("inventory-shortcut");
    top.append(states,tools,scanLine);
    main.append(top);
    const list = document.createElement("div");
    list.className = "inventory-results";
    list.dataset.list = this.list;
    const open = (entry: InventoryEntry, reconsider = false) => {
      console.debug("[ha_network_center] Opened an inventory record from", this.list);
      this.selected = entry.item.key;
      this.line = inventoryLineKey(entry);
      // The devices to sort are one queue: a report to compare, then a new device, each with its own question.
      this.record.open(this.visible.slice(), entry.item.key, this.list === "ignored" ? "ignored" : "duplicates", reconsider, false, this.line);
    };
    if (this.list === "known" || this.list === "updates") {
      if (configured) list.append(this.list === "known" ? configured.table(term) : configured.updates().view());
    } else {
      const entries = this.list === "sort" ? sorting : ignored;
      this.visible = [...new Set(entries.map(entry=>entry.item.key))];
      if (entries.length) {
        list.append(inventoryTable(entries, this.list, labels, number, {
          open, opened: this.selected, sourceNames: row => this.sourceNames(row), probeName: key => this.providerName(key),
          // An ignored device comes back from its line: the record opens on that question.
          restore: entry => open(entry, true),
          remove: entry => {
            this.selected = entry.item.key;
            this.line = inventoryLineKey(entry);
            this.remove(entry.item);
          },
        }));
      } else if (term) {
        list.append(labels.panel_tasks.no_results+" · "+this.query+" ",inventoryButton(labels.panel_tasks.clear,()=>{
          this.query = this.search.value = "";
          this.draw();
          this.search.focus();
        }));
      } else if (this.data) list.textContent = this.list === "sort" ? labels.panel_tasks.none_pending : labels.workflow.empty;
      if (this.list === "ignored" && ignored.length) {
        // One list of ignored devices: those excluded from discovery in earlier versions are in it.
        const note = document.createElement("p");
        note.className = "inventory-note";
        note.textContent = [labels.panel_tasks.ignored_note,
          ignored.some(entry => !entry.item.node) ? labels.panel_tasks.excluded_note : ""].filter(Boolean).join(" ");
        top.append(note);
      }
    }
    main.append(list);
    // The control in use keeps the focus through the drawing: a state just chosen, a box just ticked.
    replaceShown(this.body, [main]);
    // Where the states slide on one line, the one in view is brought whole into it.
    const chosen = states.querySelector<HTMLElement>('[aria-pressed="true"]');
    states.scrollLeft = slid;
    if (chosen) {
      const start = chosen.offsetLeft - states.offsetLeft, end = start + chosen.offsetWidth;
      if (start < states.scrollLeft || end > states.scrollLeft + states.clientWidth) states.scrollLeft = (start + end - states.clientWidth) / 2;
    }
    if (place !== undefined) this.scroller(list).scrollTop = place;
    if (typing) this.search.focus({preventScroll:true});
    this.record.refresh();
  }
}
