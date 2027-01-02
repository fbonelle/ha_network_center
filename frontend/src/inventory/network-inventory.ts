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
  // The agents that found the device, by their identifiers, when "agent" is among its sources.
  agents?: string[];
  // The devices that can be taken apart from an equipment, when it gathers several.
  gathered?: GatheredDevice[];
  sources: string[]; ip_conflict?: boolean; ips: string[]; macs: string[]; trackers: string[]; conflict: boolean; publish: InventoryRole[];
  // Reported identity facts (manufacturer, model, type) with the source of each.
  identity?: {field: string; value: string; source: string}[];
  // The sources that see the device on the network now.
  seen_now?: string[];
  // When a source last placed the device, in epoch seconds; absent when nothing dates it.
  located_at?: number;
  // Vendor of the MAC prefix, given only when the record reports no manufacturer.
  vendor?: string;
  // A name an identification probe obtained, when no source reports a host name.
  probe_name?: {value: string; source: ProbeName};
}
/** One device an equipment gathers: its addresses, the reports that name it, and whether an administrator joined it. */
interface GatheredDevice {kind: "own" | "report" | "address"; macs: string[]; keys: string[]; by_hand: boolean; name: string | null}
// `undo` names the association a decision made, while it can be undone.
interface NetworkInventoryResult {undo?: string; aliases?:Record<string,string>;rows: InventoryRow[]; token: string; scan_status?: {last:string|null; next:string|null; changes:number; error:boolean}}

/**
 * The row that stands for a device named by any of its identifiers, in the inventory as it is now:
 * its key, the one of a report, a record or a device merged since. A device known by its MAC address
 * alone changes key as soon as Home Assistant or a record knows it: the row that carries that address
 * then stands for it, that of a configured equipment first.
 */
function inventoryOwner(data: NetworkInventoryResult | undefined, key: string): InventoryRow | undefined {
  const mac = key.startsWith("mac:") ? key.slice(4) : "", canonical = data?.aliases?.[key] ?? key;
  const items = (owner: InventoryRow) => [owner, ...(owner.reports ?? [])];
  const carrying = mac ? data?.rows.filter(owner => items(owner).some(item => item.macs.includes(mac))) ?? [] : [];
  return data?.rows.find(owner => items(owner).some(item => [item.key, item.node, item.device].some(id => id === canonical)))
    ?? carrying.find(owner => owner.node) ?? carrying[0];
}

type InventoryCategory = "duplicates"|"new_devices"|"known"|"ignored";
/**
 * What the list of devices shows: one of its three states (the devices to sort, the configured
 * equipment, the ignored ones), or a shortcut to a part of the configured equipment (what is
 * paused on purpose, what is to place) or to their updates.
 */
type DeviceList = "sort" | "known" | "ignored" | "paused" | "place" | "updates";

/** The state of the list an address names: the devices to sort by the name the notifications give them, the configured ones by none. */
const listOf = (category: string | undefined): DeviceList => category === newDevicesCategory ? "sort"
  : (["ignored", "paused", "place", "updates"] as const).find(list => list === category) ?? "known";
const categoryOf = (list: DeviceList) => list === "sort" ? newDevicesCategory : list === "known" ? undefined : list;

/** What the list of devices takes from Administration, which draws the tree of the configured equipment. */
interface ConfiguredDevices {
  /** How many configured equipment the words name, all of them without words; `part` counts the paused ones or those to place. */
  count(term: string, part?: EquipmentPart): number;
  /** The table of the configured equipment the words name, or of a part of them, with its selection bar and what stands under it. */
  table(term: string, part?: EquipmentPart): HTMLElement;
  /** How many updates wait to be installed on the equipment the words name, and the view that lists them. */
  updates(term: string): {waiting: number; view(): HTMLElement};
  /** Opens a blank record. */
  add(): void;
  /** The ignored records no source has seen for long: what to say of them, and the window that removes them. */
  unseen(): {text: string; label: string; open(): void} | undefined;
  /** The inventory was read again: what counts its devices elsewhere follows. */
  changed(): void;
}

// A report still waiting for an answer. A report that shares its address with a single
// configured equipment is accepted by the backend and never waits.
function pendingReports(item:InventoryRow) {
  return (item.reports ?? []).filter(report=>!report.report_review);
}

/** The answer that gives a report back as it stood: one confirmed by hand is confirmed again, any other goes without an answer. */
function formerAnswer(report?: Pick<InventoryRow, "report_review">) {
  const review = report?.report_review;
  return review?.status === "confirmed" && !review.auto ? "confirm" : "clear";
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
 * What an answer about these devices rests on: whose each one is, the addresses that identify it and
 * what is asked about it, never what moves by itself (its IP address, who sees it now).
 */
function answeredOn(rows: InventoryRow[] | undefined, keys: unknown[]) {
  const all = (rows ?? []).flatMap(row => [row, ...(row.reports ?? [])]);
  return JSON.stringify(keys.flatMap(key => all.find(row => row.key === key) ?? []).map(row => [row.key, row.node, row.device, row.policy, row.publish, row.macs,
    row.conflict, row.mac_group, row.suggested_owner, row.known_as, row.report_review, (row.reports ?? []).map(report => [report.key, report.report_review])]));
}

/**
 * The address shown beside a record's name: its first IP address, or else its first MAC
 * address, unless the record is named by that MAC address and would read it twice.
 */
function inventoryAddress(item: {name: string; ips: string[]; macs: string[]}) {
  const bare = (value: string) => value.toLowerCase().replace(/[^0-9a-f]/g, "");
  if (item.ips[0]) return item.ips[0];
  return item.macs[0] && bare(item.macs[0]) !== bare(item.name) ? macLabel(item.macs[0]) : "";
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

/** How long the inventory a view outside Administration shows is kept, in milliseconds: the addresses are read again every five minutes by default. */
const inventoryAge = 300000;

/** A state of the list with what it counts: "To sort · 8", its name alone while nothing counts it. */
function countedState(label: string, count: number | undefined, language: string | undefined) {
  return count === undefined ? label : label + " · " + count.toLocaleString(language);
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
  // What a record asks of the inventory, the same for the window and for the tabs of the records.
  private recordHost: InventoryRecordHost;
  // The tracking tabs given to the records of the panel: each follows the inventory as it is read again.
  private tabs: TrackingTab[] = [];
  // The new devices ticked in the devices to sort, by their key, and what they can do together.
  private ticked = new Set<string>();
  private bar: SelectionBar;
  private bulk: BulkSorting;
  private visible: string[] = [];
  private messages?: TopologyMessages;
  constructor(private hass: () => TopologyHass | undefined, private openSettings: () => void,
              private openNode: (nodeId: string, tab?: RecordTab) => boolean = () => false,
              private node: (nodeId: string) => TopologyNode | undefined = () => undefined,
              private carried: (nodeId: string) => number = () => 0,
              private removal: (request: RemovalRequest) => void = () => {},
              private told: (text: string, follow?: {label: string; onClick: () => void}) => void = () => {},
              private agentName: (id: string) => string | undefined = () => undefined) {
    this.element.className = "wifi-inventory";
    this.element.setAttribute("role","region");
    this.body.className = "inventory-body";
    this.status.setAttribute("role","status");
    this.search.type = "search";
    this.search.oninput = () => { this.query = this.search.value; this.draw(); };
    this.recordHost = {
      rows: () => this.data?.rows ?? [],
      read: async () => !!await this.load(),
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
        this.selected = key;
        this.draw();
        // The line of a record that left with its answer is gone: the focus goes to the category in view.
        const lines = '.inventory-results [data-item="' + CSS.escape(key) + '"]';
        (this.body.querySelector<HTMLElement>(lines + '[data-line="' + CSS.escape(this.line) + '"]') ?? this.body.querySelector<HTMLElement>(lines)
          ?? this.body.querySelector<HTMLElement>('[aria-pressed="true"]'))?.focus({preventScroll:true});
      },
    };
    this.record = new InventoryRecordDialog(this.recordHost, () => this.dialogHost());
    this.bar = new SelectionBar(() => this.messages!, () => this.hass()?.language ?? "en", () => this.dialogHost());
    this.bulk = new BulkSorting(this.recordHost, () => this.dialogHost(), key => this.ticked.delete(key));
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
  /** Goes on once the record in view left, its unsaved changes having got their answer. */
  leaveRecord(onward: () => void) { this.record.leave(onward); }
  /**
   * Opens the record a key names; false when the inventory holds it no more, undefined when it
   * cannot be read. A device known by its MAC address changes key once it is added: the row
   * that carries that address then stands for it. An equipment the network holds a record of
   * opens that record, on its tracking and its reports when the key is that of a report; one
   * without a record in view (an ignored one, a device to sort) opens in the inventory.
   */
  async openEquipment(key:string): Promise<boolean|undefined> {
    const data = await this.load();
    if (!data) return undefined;
    let row = inventoryOwner(data,key);
    if (!row && !this.includeOptional) {
      row = inventoryOwner(await this.load(undefined,false,true),key);
      if (row) this.includeOptional = true;
      else await this.load();
    }
    if (!row) return false;
    this.closeDialog();
    // A record opened from elsewhere (the Journal, an address) opens alone, in the state it
    // belongs to. Over another tab the list of devices keeps its state and its selection: the
    // reader finds it as it was left.
    const category = !row.node && row.policy === "review" ? "new_devices" : row.policy === "ignore" ? "ignored" : "known";
    if (this.element.getClientRects().length) {
      this.list = category === "new_devices" ? "sort" : category;
      this.onListed?.(true);
      this.selected = row.key;
      this.open = true;
      this.draw();
      this.element.scrollIntoView({block:"nearest"});
    }
    const reported = row.reports?.some(item=>[item.key,item.device].includes(key));
    if (category === "known" && row.node && this.openNode(row.node, reported ? "tracking" : undefined)) return true;
    this.record.open([row.key], row.key, category);
    return true;
  }
  // Windows stand on the page, not in the list of devices, which is hidden while another tab
  // shows: the same window opens over the inventory list and over a view of the network.
  private dialogHost(): Node {
    const root = this.element.getRootNode();
    return root instanceof ShadowRoot ? root : root instanceof Document ? root.body : this.element;
  }
  /**
   * The tracking and the reports of an equipment as a tab of its record: one tab per record of
   * the panel, each drawn from the inventory read last and following it as it is read again.
   */
  trackingTab() {
    const tab = new TrackingTab(this.recordHost);
    this.tabs.push(tab);
    return tab;
  }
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
    const known = row.known_as;
    return known ? this.onCurrent([row.key, known], () =>
      this.ask({type: "ha_network_center/known_device", key: row.key, node_id: known, same}, "Known device answered")) : "failed";
  }
  // Names the last association, or its end, while it can be undone.
  private undoToken?: string;
  // Why the last decision was refused, whatever was read since.
  private refusal?: string;
  /**
   * Sends one decision with the token of the inventory in view; resolves with the refusal code. A
   * window that keeps the devices it was opened on gives them as `shown`: an inventory read since,
   * over it, may say something else of them.
   */
  async decide(decision: Record<string, unknown>, shown = this.data?.rows) {
    return this.onCurrent([decision.key, decision.owner, decision.target], async () => {
      this.undoToken = undefined;
      this.refusal = undefined;
      const result = await this.load({...decision, token: this.data?.token ?? ""});
      return this.refusal ?? (result ? undefined : this.lastError || "failed");
    }, shown);
  }
  /**
   * Asks something that rests on the inventory in view; resolves with the refusal code. The token
   * covers the whole inventory, which a network at work changes by itself while the reader thinks.
   * Refused for that, the inventory is read again, and the same answer goes once more when nothing
   * changed about the devices it is for (`keys`) since they were `shown`; else the reader decides
   * on what they are now.
   */
  private async onCurrent(keys: unknown[], ask: () => Promise<string | undefined>, shown = this.data?.rows) {
    const before = answeredOn(shown, keys);
    if (answeredOn(this.data?.rows, keys) !== before) return "inventory_changed";
    const code = await ask();
    if (code !== "inventory_changed") return code;
    if (!await this.load()) return this.lastError || "failed";
    const same = answeredOn(this.data?.rows, keys) === before;
    console.debug("[ha_network_center] The inventory changed under an answer and was read again: sent_again=%s", same);
    return same ? ask() : code;
  }
  /** Takes apart a device an equipment gathers, then reads the inventory again. */
  private async separate(row: InventoryRow, part: GatheredDevice) {
    this.undoToken = undefined;
    return this.onCurrent([row.key], () =>
      this.ask<{undo: string}>({type: "ha_network_center/separate_device", node_id: row.node, mac_addresses: part.macs, token: this.data?.token ?? ""},
        "Device taken apart", answer => { this.undoToken = answer.undo; }));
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
    // An agent is told by the name it was given, as everywhere else.
    const agents = (item.agents ?? []).map(id => this.agentName(id)).filter((name): name is string => !!name);
    return [...item.sources.filter(s => s !== "topology").flatMap(s => s === "agent" && agents.length ? agents
      : [(this.messages && inventorySourceLabel(this.messages, s)) ?? this.providerName(s)]),
      ...(item.providers ?? []).map(key => this.providerName(key))];
  }
  private compare(row:InventoryRow) {
    const hass = this.hass();
    if (hass && this.messages && this.data) compareInventoryEquipment(this.dialogHost(),hass,this.messages,row,()=>this.data?.rows ?? [],(decision,shown)=>this.decide(decision,shown),()=>void this.load());
  }
  /** Opens the window that removes the new devices ticked. One something sees now would come back at once: the window then offers to ignore them instead. */
  private removeTicked(rows: InventoryRow[]) {
    this.removal({keys: rows.map(row => row.key), ignore: () => this.bulk.ignore(rows, true)});
  }
  /** Opens the window that removes the equipment or the device of a row, over the list. */
  private remove(row: InventoryRow) {
    const m = this.messages;
    if (!m) return;
    // The record in view gives way to the next one of its queue, or closes.
    const removed = () => this.record.gone(row.key);
    this.removal(row.node ? {nodeIds: [row.node], removed} : {removed, keys: [row.key], name: macLike(row.name) ? m.record.unidentified : row.name,
      detail: [m.removal.found, row.ips[0] ?? (row.macs[0] && macLabel(row.macs[0]))].filter(Boolean).join(" · "),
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
  /** The state of the list in view. */
  get listed() { return this.list; }
  /** The state of the list changed in place, by the reader or for the device an address names (`keep`). */
  onListed?: (keep: boolean) => void;
  // The state was chosen from elsewhere: the next drawing is a whole one.
  private stale = false;
  /**
   * Chooses the state of the list, as an address or the count of the devices to sort asks; the next
   * drawing shows it, with every device of that state when `whole`: a search is then given up.
   */
  settle(list: DeviceList, whole: boolean) {
    if (whole) {
      this.closeDialog();
      this.query = this.search.value = "";
    }
    this.list = list;
    this.stale = true;
  }
  /**
   * The network changed, or the selection of the configured equipment: what lists that equipment
   * is drawn again. The devices to sort and the ignored ones come from the inventory, which
   * draws them when it changes: there only the count of the configured equipment follows the
   * network, so that a line being read, or a group just unfolded, stays as it is.
   */
  redraw() {
    if (this.stale) { this.draw(); return; }
    const {configured, messages} = this;
    const button = (list: DeviceList) => this.body.querySelector<HTMLElement>('.inventory-states [data-list="' + list + '"]');
    if ((this.list === "sort" || this.list === "ignored") && button("known") && configured && messages) {
      const language = this.hass()?.language, term = searchable(this.query.trim());
      const label = (list: DeviceList, name: string, count: number | undefined) => {
        const element = button(list);
        if (element) element.textContent = countedState(name, count, language);
      };
      label("known", messages.workflow.configured, configured.count(term));
      label("paused", messages.workflow.paused, configured.count(term, "paused") || undefined);
      label("place", messages.workflow.to_place, configured.count(term, "place") || undefined);
      return;
    }
    this.draw();
  }
  /** How many devices are to sort: the questions that wait and the new devices, once the inventory was read. */
  get waiting() {
    const rows = this.data?.rows ?? [];
    return rows.reduce((count, item) => count + reviewCount(item) + (newDevice(item) ? 1 : 0), 0);
  }
  /** Reads the inventory once per visit of Administration, for the count of the devices to sort. */
  readOnce() {
    if (!this.asked) void this.load();
  }
  /** The devices to sort, one line per question: the reports that may be a configured equipment, then the new devices. */
  private sortingEntries(labels: TopologyMessages): InventoryEntry[] {
    const rows = this.data?.rows ?? [];
    return [...inventoryEntries(rows.filter(awaitsReview), rows, labels),
      ...rows.filter(newDevice).map(item => ({item, shown: item, question: labels.record.question_new, fresh: true}))];
  }
  /** The devices to sort for the overview, those seen last first; none before the inventory was read. */
  toSort(): SortingLine[] {
    return this.messages ? sortingLines(this.sortingEntries(this.messages)) : [];
  }
  /** Opens one of the devices to sort over the view in use: the others follow it, in the order that view shows them. */
  openSorting(entry: InventoryEntry) {
    const queue = [...new Set(this.toSort().flatMap(line => line.entries.map(each => each.item.key)))];
    console.debug("[ha_network_center] Opened a device to sort over the overview");
    this.record.open(queue, entry.item.key, "duplicates", false, inventoryLineKey(entry));
  }
  // What the last reading knew: when it ended and the configuration it was made with; and how many are under way.
  private readAt = 0;
  private readRevision?: number;
  private revision?: number;
  private reading = 0;
  /**
   * Keeps the inventory up to date for a view outside Administration that shows what waits: it is
   * read when that view comes into sight (`arriving`), once it is five minutes old, and when the
   * configuration changed since. Nothing is asked while a reading or an answer is on its way: an
   * answer gives back the inventory.
   */
  follow(revision: number | undefined, arriving = false) {
    this.revision = revision;
    if (this.reading || !arriving && revision === this.readRevision && this.dueIn > 0) return;
    void this.load();
    // This reading is not the one of a visit of Administration, which makes its own.
    this.asked = false;
  }
  /** In how many milliseconds the inventory is five minutes old, 0 once it is; a clock set back makes it old at once. */
  get dueIn() {
    const age = Date.now() - this.readAt;
    return age >= 0 && age < inventoryAge ? inventoryAge - age : 0;
  }
  /** Administration is left: its next visit reads the inventory again. */
  leave() {
    this.open = false;
    this.asked = false;
  }
  private asked = false;
  private unfolded = new Set<string>();
  reset() {
    this.closeDialog();
    this.query = this.search.value = "";
    this.generation++;
    this.data = undefined;
    this.asked = false;
    this.readAt = 0;
    this.ticked.clear();
    this.unfolded.clear();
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
    this.asked = true;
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
    const generation = ++this.generation, revision = this.revision;
    const former = formerAnswer(this.data?.rows.flatMap(row => [row, ...(row.reports ?? [])]).find(row => row.key === decision?.key && row.report_review));
    this.reading++;
    // The list waits for an answer, a discovery or its first reading. While it is only read again,
    // under the record of an equipment for instance, it stays in use: a decision made meanwhile on what
    // changed since is refused, and the list read again.
    if (decision || scan || !this.data) this.body.inert = true;
    let refused = false;
    try {
      const result = await hass.callWS<NetworkInventoryResult>({type:"ha_network_center/network_inventory", scan, include_optional:includeOptional, ...(decision ? {decision} : {})});
      if (decision) this.undoToken = result.undo;
      if (generation === this.generation) await learnIntegrationNames(hass, this.messages!,
        result.rows.flatMap(row => [row, ...(row.reports ?? [])]).flatMap(row => row.providers ?? []));
      if (generation !== this.generation) return this.superseding(generation);
      this.data = result;
      this.lastError = "";
      this.status.textContent = decision ? this.messages!.supervision_saved : "";
      if (decision?.report_action && decision.report_action !== "clear") {
        // A device that joined an equipment gave it more than an answer: its token gives everything back.
        this.status.append(" ",inventoryButton(this.messages!.workflow.undo,async ()=>{
          const code = await (result.undo ? this.undoAnswer(result.undo) : this.decide({report_action:former,key:decision.key,owner:decision.owner}));
          // Said last: the inventory read again in between clears the line.
          if (code) this.status.textContent = this.messages!.record.not_undone;
        }));
      }
      return result;
    } catch (error) {
      const code = requestErrorCode(error);
      if (decision) { refused = true; this.refusal = code; }
      if (generation !== this.generation) return this.superseding(generation);
      this.lastError = code;
      // A refused decision is explained inside the open record; the list keeps its status line.
      if (!this.record.isOpen) this.status.textContent = this.lastError === "inventory_in_use" ? this.messages!.inventory.in_use : this.messages!.inventory.failed;
    } finally {
      this.reading--;
      if (generation === this.generation) {
        // A refused answer read nothing: what is in view stays as old as it was.
        if (!refused) {
          this.readAt = Date.now();
          // An answer changes the configuration itself: what it gives back already knows it.
          this.readRevision = decision ? this.revision : revision;
        }
        this.body.inert = false;
        this.draw();
        this.configured?.changed();
      }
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
  /** The new devices ticked that still wait for an answer. */
  private tickedRows() {
    return (this.data?.rows ?? []).filter(row => this.ticked.has(row.key) && !row.node && row.policy === "review");
  }
  private draw() {
    const labels = this.messages;
    if (!labels) return;
    this.stale = false;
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
    const settings = inventoryButton(labels.discovery.configure, this.openSettings);
    settings.className = "inventory-tool";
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
      // On a phone the settings of the discovery and the blank record wait behind one button, so
      // that the search and the discovery keep the line.
      const others = document.createElement("details"), othersTitle = document.createElement("summary"), othersBody = document.createElement("div");
      others.className = "inventory-others fold-menu";
      othersTitle.textContent = "⋯";
      othersTitle.setAttribute("aria-label",labels.record.more_title);
      othersBody.className = "fold-menu-body";
      const entry = (label: string, run: () => void) => {
        const button = inventoryButton(label, () => { others.open = false; run(); });
        button.className = "nc-menu-item";
        button.setAttribute("aria-haspopup","dialog");
        return button;
      };
      othersBody.append(entry(labels.discovery.configure, this.openSettings), entry(labels.workshop.add, () => configured.add()));
      others.append(othersTitle,othersBody);
      bindFoldAsMenu(others,() => true);
      tools.append(add,others);
    }
    // The devices of each state the words searched name: every device without words. One search
    // looks in every state, and each state says how many it found.
    const rows = this.data?.rows ?? [];
    const term = searchable(this.query.trim());
    const found = (row: InventoryRow) => [row.name,...row.macs,...row.ips,...this.sourceNames(row),...(row.providers ?? [])]
      .some(value=>searchable(value).includes(term));
    // A question answers to the name of the equipment it concerns too, any other line to those of its reports.
    const named = (entry: InventoryEntry) => !term || found(entry.item) || (entry.item.reports ?? []).some(found);
    const sorting = this.sortingEntries(labels).filter(entry => entry.fresh ? named(entry) : !term || found(entry.shown) || found(entry.item));
    const ignored: InventoryEntry[] = rows.filter(item => item.policy === "ignore").map(item => ({item, shown: item})).filter(named);
    const updates = configured?.updates(term);
    const number = (count:number) => count.toLocaleString(language);
    const line = document.createElement("div"), states = document.createElement("div");
    line.className = "inventory-states";
    states.className = "inventory-groups view-switch";
    states.setAttribute("role","group");
    states.setAttribute("aria-label",m.title);
    const state = (list: DeviceList, label: string, count: number | undefined) => {
      const button = inventoryButton(countedState(label, count, language), () => {
        if (this.list === list) return;
        this.closeDialog();
        this.list = list;
        this.onListed?.(false);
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
    line.append(states);
    // The inventory counts what waits and what is ignored once it was read; the configured equipment are known at once.
    state("sort", labels.workflow.to_sort, this.data ? sorting.length : undefined);
    state("known", labels.workflow.configured, configured ? configured.count(term) : undefined);
    state("ignored", labels.workflow.ignored, this.data ? ignored.length : undefined);
    // Shortcuts, not states: the configured equipment by what is paused on purpose, by what waits
    // to be installed on them, and by what nothing says where it is attached. They keep their place
    // at zero, without a count.
    const shortcuts = document.createElement("div");
    shortcuts.className = "inventory-shortcuts";
    shortcuts.setAttribute("role","group");
    shortcuts.setAttribute("aria-label",labels.workflow.configured);
    if (configured && updates) {
      shortcuts.append(state("paused", labels.workflow.paused, configured.count(term, "paused") || undefined),
        state("updates", labels.updates.mode, updates.waiting || undefined),
        state("place", labels.workflow.to_place, configured.count(term, "place") || undefined));
      line.append(shortcuts);
    }
    top.append(line,tools,scanLine);
    main.append(top);
    const list = document.createElement("div");
    list.className = "inventory-results";
    list.dataset.list = this.list;
    const open = (entry: InventoryEntry, reconsider = false) => {
      console.debug("[ha_network_center] Opened an inventory record from", this.list);
      this.selected = entry.item.key;
      this.line = inventoryLineKey(entry);
      // The devices to sort are one queue: a report to compare, then a new device, each with its own question.
      this.record.open(this.visible.slice(), entry.item.key, this.list === "ignored" ? "ignored" : "duplicates", reconsider, this.line);
    };
    const nothingFound = () => [labels.panel_tasks.no_results+" · "+this.query+" ",inventoryButton(labels.panel_tasks.clear,()=>{
      this.query = this.search.value = "";
      this.draw();
      this.search.focus();
    })];
    if (this.list === "updates" && term && !configured?.count(term)) list.append(...nothingFound());
    else if (this.list !== "sort" && this.list !== "ignored") {
      if (configured) list.append(this.list === "updates" ? updates!.view() : configured.table(term, this.list === "known" ? undefined : this.list));
    } else {
      const entries = this.list === "sort" ? sorting : ignored;
      this.visible = [...new Set(entries.map(entry=>entry.item.key))];
      if (entries.length) {
        list.append(inventoryTable(entries, this.list, labels, number, {
          open, opened: this.selected, unfolded: this.unfolded, sourceNames: row => this.sourceNames(row), probeName: key => this.providerName(key),
          // An ignored device comes back from its line: the record opens on that question.
          restore: entry => open(entry, true),
          remove: entry => {
            this.selected = entry.item.key;
            this.line = inventoryLineKey(entry);
            this.remove(entry.item);
          },
          ...(this.list === "sort" ? {ticks: {has: (key: string) => this.ticked.has(key), set: (keys: string[], on: boolean) => {
            for (const key of keys) if (on) this.ticked.add(key); else this.ticked.delete(key);
            this.draw();
          }}} : {}),
        }));
      } else if (term) {
        list.append(...nothingFound());
      } else if (this.data) {
        const empty = document.createElement("p");
        empty.className = "nc-workshop-empty";
        empty.textContent = this.list === "sort" ? labels.panel_tasks.none_pending : labels.workflow.empty;
        list.append(empty);
      }
      if (this.list === "sort") {
        // One answer for several new devices: a question about a report keeps its own window. The bar stays
        // whatever the search finds: what was ticked before it still waits for its answer.
        const chosen = this.tickedRows(), shown = new Set(this.visible), r = labels.record;
        this.ticked = new Set(chosen.map(row => row.key));
        const rows = (keys: string[]) => this.tickedRows().filter(row => keys.includes(row.key));
        list.append(this.bar.draw(chosen.map(row => ({id: row.key, name: row.name, address: inventoryAddress(row), hidden: !shown.has(row.key)})), [
          {label: r.add + "…", hint: labels.selection.add, run: keys => this.bulk.add(rows(keys))},
          {label: r.associate + "…", hint: labels.selection.associate, run: keys => this.bulk.associate(rows(keys))},
          {label: r.ignore, hint: labels.selection.ignore, run: keys => void this.bulk.ignore(rows(keys))},
          {label: labels.removal.menu, hint: labels.selection.remove, danger: true, run: keys => this.removeTicked(rows(keys))},
        ], keys => { this.ticked = new Set(keys); this.draw(); }));
      }
      if (this.list === "ignored" && ignored.length) {
        // One list of ignored devices: those excluded from discovery in earlier versions are in it.
        const note = document.createElement("p");
        note.className = "inventory-note";
        note.textContent = [labels.panel_tasks.ignored_note,
          ignored.some(entry => !entry.item.node) ? labels.panel_tasks.excluded_note : ""].filter(Boolean).join(" ");
        top.append(note);
        // Those no source has seen for long, with the window that removes them.
        const unseen = configured?.unseen();
        if (unseen) {
          const line = document.createElement("p"), clear = inventoryButton(unseen.label, () => unseen.open());
          line.className = "inventory-note inventory-unseen";
          clear.setAttribute("aria-haspopup","dialog");
          line.append(unseen.text, " ", clear);
          top.append(line);
        }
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
    for (const tab of this.tabs) tab.refresh();
  }
}
