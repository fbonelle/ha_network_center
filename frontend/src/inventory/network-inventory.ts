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
  private category: InventoryCategory|undefined;
  // The network inconsistencies are a category too: their review then takes the place of the list.
  private inconsistent = false;
  // So is the comparison of two days: it keeps the days chosen while it is in view.
  private comparison?: HTMLDetailsElement;
  private query = "";
  private filtersExpanded = false;
  // The category whose list was drawn last: drawn again, that list keeps its place.
  private drawnCategory?: InventoryCategory;
  private lastError = "";
  private includeOptional = false;
  // A record opened from a review list opens in a dialog above that list, a bottom
  // sheet on a phone, so the list keeps its filter, its position and its focus.
  private record: InventoryRecordDialog;
  private visible: string[] = [];
  private messages?: TopologyMessages;
  constructor(private hass: () => TopologyHass | undefined, private openSettings: () => void,
              private inconsistencies: () => {count:number; element?:HTMLElement; show:(visible:boolean) => void} = () => ({count:0, show:() => {}}),
              private openNode: (nodeId: string) => void = () => {},
              private node: (nodeId: string) => TopologyNode | undefined = () => undefined,
              private carried: (nodeId: string) => number = () => 0,
              private removal: (request: RemovalRequest) => void = () => {},
              private told: (text: string, follow?: {label: string; onClick: () => void}) => void = () => {}) {
    this.element.className = "wifi-inventory";
    this.element.setAttribute("role","region");
    this.body.className = "inventory-body";
    this.status.setAttribute("role","status");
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
    // A record opened from elsewhere (the Journal, an address) opens alone, in the category it
    // belongs to. Over another tab the list of the Inventory tab keeps its category and its
    // selection: the reader finds the inventory as it was left.
    const category = !row.node && row.policy === "review" ? "new_devices" : row.policy === "ignore" ? "ignored" : "known";
    if (this.element.getClientRects().length) {
      this.category = category;
      this.comparison = undefined;
      this.selected = row.key;
      this.open = true;
      this.draw();
      this.element.scrollIntoView({block:"nearest"});
    }
    this.record.open([row.key], row.key, category);
    if (compare) this.compare(row);
    return true;
  }
  // Windows stand on the page, not in the Inventory tab, which is hidden while another tab
  // shows: the same window opens over the inventory list and over a view of the network.
  private dialogHost(): Node {
    const root = this.element.getRootNode();
    return root instanceof ShadowRoot ? root : root instanceof Document ? root.body : this.element;
  }
  private recordReturn?: () => void;
  /**
   * Opens the tracking and reports of a configured equipment over the view in use, from the
   * record of that equipment. The inventory is read again first, so the window shows what a
   * decision would be checked against; false when the equipment's row cannot be read.
   * `returned` runs when the window closes.
   */
  async openTracking(nodeId: string, returned: () => void) {
    // A read that fails leaves the previous one in place: the window does not open on it.
    if (!await this.load()) return false;
    const row = this.rowOf(nodeId);
    if (!row) return false;
    console.debug("[ha_network_center] Opened the tracking window from an equipment record");
    this.recordReturn = returned;
    this.record.open([row.key], row.key, "known", false, true);
    return true;
  }
  /**
   * Opens the records of a category one after the other, over the page in view: the review of
   * the inventory asked from another tab. The inventory is read again first; false when the
   * category is empty or the inventory cannot be read. `returned` runs when the window closes.
   */
  async openQueue(category: InventoryCategory, returned: () => void) {
    const data = await this.load();
    if (!data) return false;
    const rows = category === "duplicates" ? data.rows.filter(awaitsReview)
      : category === "new_devices" ? data.rows.filter(newDevice)
      : category === "ignored" ? data.rows.filter(item => item.policy === "ignore")
      : data.rows.filter(item => item.policy !== "ignore" && (item.node || item.policy !== "review"));
    if (!rows.length) return false;
    console.debug("[ha_network_center] Opened an inventory queue over another page: records=%d", rows.length);
    this.recordReturn = returned;
    this.record.open(rows.map(row => row.key), rows[0].key, category);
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
    return [...item.sources.map(s => (this.messages && inventorySourceLabel(this.messages, s)) ?? this.providerName(s)),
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
  // Administration › To do opens the category its card counts.
  showCategory(category: InventoryCategory) {
    this.closeDialog();
    this.leaveInconsistencies(false);
    this.comparison = undefined;
    this.category = category;
    this.query = "";
    this.open = true;
    if (this.data) this.draw();
  }
  /** Shows the network inconsistencies in place of the list, as their category does. */
  showInconsistencies() {
    this.closeDialog();
    this.inconsistent = true;
    this.comparison = undefined;
    this.open = true;
    if (this.data) this.draw();
    this.inconsistencies().show(true);
  }
  /** Shows what changed between two days in place of the list, as its category does. */
  private showComparison() {
    const hass = this.hass();
    if (!hass || !this.messages || this.comparison) return;
    this.closeDialog();
    this.leaveInconsistencies(false);
    this.comparison = inventoryReport(hass, this.messages, key => void this.openEquipment(key).then(found => {
      if (!found) this.status.textContent = this.messages?.panel_tasks.removed ?? "";
    }));
    this.comparison.open = true;
    this.draw();
  }
  /** Leaves the inconsistencies for the list of a category; `redraw` when the list must come back at once. */
  leaveInconsistencies(redraw = true) {
    if (!this.inconsistent) return;
    this.inconsistent = false;
    this.inconsistencies().show(false);
    if (redraw && this.data) this.draw();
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
    this.inconsistent = false;
    this.comparison = undefined;
    this.category = undefined;
    this.query = "";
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
    this.comparison = undefined;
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
      if (!this.data && !this.category) {
        this.category = result.rows.some(awaitsReview) ? "duplicates" : result.rows.some(newDevice) ? "new_devices" : "known";
      }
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
  /** What a category shows in the place of the list: it scrolls as the list does, under what stands above it. */
  private instead(content: HTMLElement) {
    const place = document.createElement("div");
    place.className = "inventory-instead";
    place.append(content);
    return place;
  }
  /** What scrolls the list: the list itself, or the whole page where it has no height of its own (a phone). */
  private scroller(list: HTMLElement) {
    return getComputedStyle(list).overflowY === "auto" ? list : this.element.parentElement ?? list;
  }
  private draw() {
    const labels = this.messages;
    if (!labels) return;
    const m = labels.inventory;
    const before = this.body.querySelector<HTMLElement>(".inventory-results"), strip = this.body.querySelector<HTMLElement>(".inventory-groups");
    const place = before && this.drawnCategory === this.category ? this.scroller(before).scrollTop : undefined;
    this.drawnCategory = this.category;
    this.body.replaceChildren();
    // What stands above the list stays in view: the categories, one line of tools, then the last
    // discovery. The list takes the rest of the page and is all that scrolls.
    const main = document.createElement("div"), top = document.createElement("div"), tools = document.createElement("div");
    main.className = "inventory-main";
    top.className = "inventory-top";
    tools.className = "inventory-toolbar";
    main.append(top);
    this.body.append(main);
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
    tools.append(discovery);
    const scanLine = document.createElement("p");
    scanLine.className = "inventory-scan-status";
    scanLine.textContent = this.scanSentence(labels);
    top.append(tools,scanLine);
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
    if (!this.data?.rows.length) {
      // Without a list the filters stay: they may be what brings records back.
      tools.prepend(filters);
      if (this.data) main.append(document.createTextNode(m.empty));
      return;
    }
    const actions = document.createElement("div");
    actions.className = "inventory-groups view-switch";
    actions.setAttribute("role","group");
    actions.setAttribute("aria-label",m.title);
    const categories: Record<InventoryCategory, InventoryRow[]> = {
      duplicates:this.data.rows.filter(awaitsReview),
      new_devices:this.data.rows.filter(newDevice),
      known:this.data.rows.filter(item=>item.policy !== "ignore" && (item.node || item.policy !== "review")),
      ignored:this.data.rows.filter(item=>item.policy === "ignore")
    };
    const names: Record<InventoryCategory, string> = {duplicates:labels.workflow.to_review,
      new_devices:labels.workflow.new_short, known:labels.workflow.configured, ignored:labels.workflow.ignored};
    const number = (count:number) => count.toLocaleString(this.hass()?.language);
    for (const key of ["duplicates","new_devices","known","ignored"] as const) {
      const count = key === "duplicates" ? categories.duplicates.reduce((n,item)=>n + reviewCount(item),0) : categories[key].length;
      const button = inventoryButton(names[key] + " · " + number(count),()=>{
        this.closeDialog();
        this.leaveInconsistencies(false);
        this.comparison = undefined;
        this.category = key;
        this.query = "";
        this.draw();
      });
      button.setAttribute("aria-pressed",String(!this.inconsistent && !this.comparison && this.category === key));
      actions.append(button);
    }
    // The network inconsistencies are a category of their own, and so is the comparison of two
    // days: what they show takes the place of the list.
    const inconsistencies = this.inconsistencies();
    const conflicts = inventoryButton(labels.workflow.inconsistencies + " · " + number(inconsistencies.count),()=>this.showInconsistencies());
    conflicts.setAttribute("aria-pressed",String(this.inconsistent));
    const compared = inventoryButton(labels.workflow.comparison,()=>this.showComparison());
    compared.setAttribute("aria-pressed",String(!!this.comparison));
    actions.append(conflicts,compared);
    top.prepend(actions);
    // Where the categories slide on one line, the one in view is brought whole into it.
    const chosen = actions.querySelector<HTMLElement>('[aria-pressed="true"]');
    actions.scrollLeft = strip?.scrollLeft ?? 0;
    if (chosen) {
      const start = chosen.offsetLeft - actions.offsetLeft, end = start + chosen.offsetWidth;
      if (start < actions.scrollLeft || end > actions.scrollLeft + actions.clientWidth) actions.scrollLeft = (start + end - actions.clientWidth) / 2;
    }
    const category = this.category;
    if (this.comparison) main.append(this.instead(this.comparison));
    else if (this.inconsistent) {
      if (inconsistencies.element) main.append(this.instead(inconsistencies.element));
    } else if (category) {
      const search = document.createElement("input"), list = document.createElement("div");
      search.type = "search";
      search.placeholder = labels.panel_tasks.filter_inventory;
      search.setAttribute("aria-label",search.placeholder);
      search.value = this.query;
      const data = this.data;
      const open = (entry: InventoryEntry, reconsider = false) => {
        console.debug("[ha_network_center] Opened an inventory record from", category);
        this.selected = entry.item.key;
        this.line = inventoryLineKey(entry);
        this.record.open(this.visible.slice(), entry.item.key, category, reconsider, false, this.line);
      };
      const populate = () => {
        this.query = search.value;
        const term = this.query.trim().toLocaleLowerCase();
        const found = (row: InventoryRow) => [row.name,...row.macs,...row.ips,...this.sourceNames(row),...(row.providers ?? [])]
          .some(value=>value.toLocaleLowerCase().includes(term));
        // A question answers to the name of the equipment it concerns too, a configured row to those of its reports.
        const entries = inventoryEntries(categories[category], category, data.rows, labels).filter(({item,shown}) =>
          found(shown) || found(item) || (category !== "duplicates" && (item.reports ?? []).some(found)));
        this.visible = [...new Set(entries.map(entry=>entry.item.key))];
        if (entries.length) {
          list.replaceChildren(inventoryTable(entries, category, labels, number, {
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
          list.replaceChildren(labels.panel_tasks.no_results+" · "+this.query+" ",inventoryButton(labels.panel_tasks.clear,()=>{
            search.value="";populate();search.focus();
          }));
        } else list.textContent=category==="duplicates"?labels.panel_tasks.none_pending:labels.workflow.empty;
      };
      list.className = "inventory-results";
      search.oninput = populate;
      populate();
      // The search and its filters start the line of tools, above the records they act on.
      tools.prepend(search,filters);
      main.append(list);
      if (category === "ignored" && categories.ignored.length) {
        // One list of ignored devices: those excluded from discovery in earlier versions are in it.
        const note = document.createElement("p");
        note.className = "inventory-note";
        note.textContent = [labels.panel_tasks.ignored_note,
          categories.ignored.some(item => !item.node) ? labels.panel_tasks.excluded_note : ""].filter(Boolean).join(" ");
        scanLine.after(note);
      }
      if (place !== undefined) this.scroller(list).scrollTop = place;
    }
    this.record.refresh();
  }
}
