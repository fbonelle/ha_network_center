type InventoryPolicy = "review" | "supervise" | "observe" | "ignore";
type InventoryRole = "presence" | "access_point" | "band";
interface InventoryRow {
  key: string; name: string; policy: InventoryPolicy; node: string | null; device: string | null;
  report_review?: {owner:string; status:"confirmed" | "rejected"};
  reports?: InventoryRow[]; providers?: string[]; mac_group?: string;
  sources: string[]; ip_conflict?: boolean; ips: string[]; macs: string[]; trackers: string[]; conflict: boolean; publish: InventoryRole[];
  // Reported identity facts (manufacturer, model, type) with the source of each.
  identity?: {field: string; value: string; source: string}[];
  // Vendor of the MAC prefix, given only when the record reports no manufacturer.
  vendor?: string;
}
interface NetworkInventoryResult {aliases?:Record<string,string>;rows: InventoryRow[]; token: string; scan_status?: {last:string|null; next:string|null; changes:number; error:boolean}}

type InventoryCategory = "duplicates"|"certain"|"new_devices"|"known"|"ignored";

// A certain match: the report shares a MAC with its proposed owner and no other equipment claims it.
function certainMatch(owner: InventoryRow, report: InventoryRow): boolean {
  return !report.mac_group && report.macs.some(mac => owner.macs.includes(mac));
}

function pendingReports(item:InventoryRow) {
  return (item.reports ?? []).filter(report=>!report.report_review);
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

// A locally administered MAC address (second bit of its first byte set) is one a phone or a
// watch makes up for privacy, and may change; a record whose addresses are all of this kind
// says so.
function privateAddresses(item: {macs: string[]}): boolean {
  return item.macs.length > 0 && item.macs.every(mac => (Number.parseInt(mac.replaceAll("-", ":").slice(0, 2), 16) & 2) === 2);
}

class NetworkInventory {
  readonly element = document.createElement("details");
  private title = document.createElement("summary");
  private body = document.createElement("div");
  private status = document.createElement("p");
  private data?: NetworkInventoryResult;
  private generation = 0;
  private selected = "";
  private category: InventoryCategory|undefined;
  private query = "";
  private filtersExpanded = false;
  private returnScroll = 0;
  private lastError = "";
  private includeOptional = false;
  // A record opened from a review list opens in a dialog above that list, a bottom
  // sheet on a phone, so the list keeps its filter, its position and its focus.
  private record: InventoryRecordDialog;
  private visible: string[] = [];
  private messages?: TopologyMessages;
  constructor(private hass: () => TopologyHass | undefined, private openSettings: () => void,
              private inconsistencies: () => {count:number; open:() => void} = () => ({count:0, open:() => {}})) {
    this.element.className = "wifi-inventory";
    this.status.setAttribute("role","status");
    this.record = new InventoryRecordDialog({
      rows: () => this.data?.rows ?? [],
      messages: () => this.messages,
      hass: this.hass,
      decide: async decision => {
        const result = await this.load({...decision, token: this.data?.token ?? ""});
        return result ? undefined : this.lastError || "failed";
      },
      sourceNames: row => this.sourceNames(row),
      providerName: key => this.providerName(key),
      compare: row => this.compare(row),
      identity: key => { const hass = this.hass(); return hass && this.messages ? inventoryIdentity(hass, this.messages, key) : undefined; },
      closed: key => {
        console.debug("[ha_network_center] Closed an inventory record dialog");
        this.selected = key;
        this.draw();
        this.body.querySelector<HTMLElement>('.inventory-results [data-item="' + CSS.escape(key) + '"]')?.focus({preventScroll:true});
      },
    }, () => this.element);
    this.element.append(this.title, this.body, this.status);
    this.element.ontoggle = () => {
      if (this.element.open) void this.load();
      else this.closeDialog();
    };
  }
  async openEquipment(key:string, compare=false) {
    const find = (data?:NetworkInventoryResult) => {
      const canonical = data?.aliases?.[key] ?? key;
      return data?.rows.find(owner=>[owner,...(owner.reports ?? [])].some(item=>
        [item.key,item.node,item.device].some(id=>id===canonical)));
    };
    const data = await this.load();
    let row = find(data);
    if (data && !row && !this.includeOptional) {
      row = find(await this.load(undefined,false,true));
      if (row) this.includeOptional = true;
      else await this.load();
    }
    if (!row) return false;
    this.closeDialog();
    // A record opened from elsewhere (the Journal, a device record) opens alone, over the
    // configured devices or the category it belongs to.
    this.category = !row.node && row.policy === "review" ? "new_devices" : row.policy === "ignore" ? "ignored" : "known";
    this.selected = row.key;
    this.element.open = true;
    this.draw();
    this.element.scrollIntoView({block:"nearest"});
    this.record.open([row.key], row.key, this.category);
    if (compare) this.compare(row);
    return true;
  }
  private providerName(key:string) {
    return this.hass()?.localize?.("component."+key+".title")
      || ({tplink_router:"TP-Link Router",nmap_tracker:"Nmap Tracker",dlna_dmr:"DLNA Digital Media Renderer"} as Record<string,string>)[key] || key.replaceAll("_"," ");
  }
  private sourceNames(item:InventoryRow) {
    const topology = this.messages?.topology ?? "";
    return [...item.sources.map(s=>s==="arp"?"ARP":s==="dhcp"?"DHCP":s==="registry"?"Home Assistant":topology),
      ...(item.providers ?? []).map(key => this.providerName(key))];
  }
  private compare(row:InventoryRow) {
    const hass = this.hass();
    if (hass && this.messages && this.data) compareInventoryEquipment(this.element,hass,this.messages,row,this.data.rows,this.data.token,()=>void this.load());
  }
  private closeDialog() {
    this.record.close();
  }
  // Administration's equipment management opens the configured equipment here.
  showConfigured() {
    this.showCategory("known");
  }
  // Administration › To do opens the category its card counts.
  showCategory(category: InventoryCategory) {
    this.closeDialog();
    this.category = category;
    this.query = "";
    this.element.open = true;
    if (this.data) this.draw();
  }
  /**
   * What waits in the inventory, for Administration › To do: reports to review, certain
   * matches and new devices. Reads the inventory once when it was not read yet.
   */
  async counts(): Promise<{review: number; certain: number; fresh: number} | undefined> {
    const data = this.data ?? await this.load();
    if (!data) return undefined;
    const pending = data.rows.flatMap(owner => pendingReports(owner).map(report => certainMatch(owner, report)));
    return {review: pending.filter(sure => !sure).length, certain: pending.filter(Boolean).length,
      fresh: data.rows.filter(item => !item.node && item.policy === "review").length};
  }
  reset() {
    this.closeDialog();
    this.category = undefined;
    this.query = "";
    this.generation++;
    this.data = undefined;
    this.selected = "";
    this.element.open = false;
    this.body.replaceChildren();
    this.status.textContent = "";
  }
  localize(m: TopologyMessages) {
    if (m === this.messages) return;
    this.messages = m;
    this.title.textContent = m.inventory.title;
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
      if (generation !== this.generation) return this.superseding(generation);
      if (!this.data && !this.category) {
        this.category = result.rows.some(item=>pendingReports(item).some(report=>!certainMatch(item,report)))
          ? "duplicates" : result.rows.some(item=>!item.node && item.policy === "review") ? "new_devices" : "known";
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
      const code = (error as {code?:string})?.code;
      this.lastError = code ?? "failed";
      // A refused decision is explained inside the open record; the list keeps its status line.
      if (!this.record.isOpen) this.status.textContent = code === "inventory_in_use" ? this.messages!.inventory.in_use : this.messages!.inventory.failed;
    } finally {
      if (generation === this.generation) { this.body.inert = false; this.draw(); }
    }
  }
  // Confirms each certain match in turn, each with the token of the previous answer, and
  // stops at the first refusal so nothing is applied to a record that changed meanwhile.
  private async confirmAll(matches:{report:InventoryRow; owner:InventoryRow}[]) {
    let applied = 0;
    for (const {report, owner} of matches) {
      if (!this.data) break;
      const result = await this.load({report_action:"confirm", key:report.key, owner:owner.key, token:this.data.token});
      if (!result) break;
      applied++;
    }
    console.info("[ha_network_center] Confirmed certain inventory matches: applied=%d, requested=%d", applied, matches.length);
    if (this.messages) this.status.textContent = this.messages.panel_tasks.confirmed_count.replace("{count}", String(applied));
  }
  private review(action:string, report:InventoryRow, owner:InventoryRow) {
    if (this.data) void this.load({report_action:action,key:report.key,owner:owner.key,token:this.data.token});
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
    const plural = new Intl.PluralRules(language).select(scan.changes) === "one";
    return [
      scan.error ? m.scan_error : "",
      scan.last ? m.last_scan.replace("{when}", ago(scan.last)) : m.never_scanned,
      scan.next ? m.next_scan.replace("{when}", ago(scan.next)) : "",
      scan.last ? (scan.changes ? (plural ? m.changes_one : m.changes_other).replace("{count}", scan.changes.toLocaleString(language)) : m.no_changes) : "",
    ].filter(Boolean).join(" · ");
  }
  private draw() {
    const labels = this.messages;
    if (!labels) return;
    const m = labels.inventory;
    this.body.replaceChildren();
    // The review comes first: categories, then the list and the open record. Discovery and
    // the day-to-day comparison follow in their own blocks, below the list.
    const main = document.createElement("div");
    main.className = "inventory-main";
    const discovery = document.createElement("section");
    discovery.className = "inventory-block inventory-discovery";
    const discoveryTitle = document.createElement("h4");
    discoveryTitle.textContent = m.discovery_title;
    const scanLine = document.createElement("p");
    scanLine.className = "inventory-scan-status";
    scanLine.textContent = this.scanSentence(labels);
    const refresh = document.createElement("button");
    refresh.textContent = m.scan;
    refresh.onclick = () => void this.load(undefined, true);
    const settings = document.createElement("button");
    settings.textContent = labels.discovery.configure;
    settings.onclick = this.openSettings;
    const toolbar = document.createElement("div");
    toolbar.className = "inventory-toolbar";
    toolbar.append(refresh, settings);
    discovery.append(discoveryTitle, scanLine, toolbar);
    this.body.append(main, discovery);
    const hass=this.hass();
    if(hass && this.data)this.body.append(inventoryReport(hass,labels,key=>void this.openEquipment(key).then(found=>{
      if(!found)this.status.textContent=labels.panel_tasks.removed;
    })));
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
    filters.append(filterTitle,optionalLabel);
    filters.className = "inventory-filters";
    if (!this.data?.rows.length) {
      // Without a list the filters stay where the records would appear.
      main.append(filters);
      if (this.data) main.append(document.createTextNode(m.empty));
      return;
    }
    const providerName = (key:string) => this.providerName(key);
    const sourceNames = (item:InventoryRow) => this.sourceNames(item);
    const actions = document.createElement("div");
    actions.className = "inventory-groups";
    // Certain matches (the report shares a MAC with its proposed owner and no other equipment
    // claims it) are kept apart from the matches that need a decision.
    const doubtful = (item:InventoryRow) => pendingReports(item).filter(report=>!certainMatch(item,report));
    const sure = (item:InventoryRow) => pendingReports(item).filter(report=>certainMatch(item,report));
    const categories: Record<InventoryCategory, InventoryRow[]> = {
      duplicates:this.data.rows.filter(item=>doubtful(item).length > 0),
      certain:this.data.rows.filter(item=>sure(item).length > 0),
      new_devices:this.data.rows.filter(item=>!item.node && item.policy === "review"),
      known:this.data.rows.filter(item=>item.policy !== "ignore" && (item.node || item.policy !== "review")),
      ignored:this.data.rows.filter(item=>item.policy === "ignore")
    };
    const certain = categories.certain.flatMap(owner => sure(owner).map(report => ({report, owner})));
    // Once every certain match is validated, their list closes and the review queue takes its place.
    if (this.category === "certain" && !certain.length) this.category = "duplicates";
    const names: Record<Exclude<InventoryCategory,"certain">, string> = {duplicates:labels.workflow.to_review,
      new_devices:labels.workflow.new_short, known:labels.workflow.configured, ignored:labels.workflow.ignored};
    const number = (count:number) => count.toLocaleString(this.hass()?.language);
    for (const key of ["duplicates","new_devices","known","ignored"] as const) {
      const count = key === "duplicates" ? categories.duplicates.reduce((n,item)=>n + doubtful(item).length,0) : categories[key].length;
      const button = inventoryButton(names[key] + " · " + number(count),()=>{
        this.closeDialog();
        this.category = key;
        this.query = "";
        this.draw();
      });
      button.setAttribute("aria-pressed",String(this.category === key));
      actions.append(button);
    }
    // The network inconsistencies are a category of their own; they open their review below.
    const inconsistencies = this.inconsistencies();
    const conflicts = inventoryButton(labels.workflow.inconsistencies + " · " + number(inconsistencies.count),()=>inconsistencies.open());
    conflicts.setAttribute("aria-pressed","false");
    actions.append(conflicts);
    main.prepend(actions);
    const category = this.category;
    if (certain.length) {
      const banner = document.createElement("div");
      banner.className = "inventory-bulk";
      const text = document.createElement("p");
      // Plural forms follow the reader's language: one form for a single match, another otherwise.
      const single = new Intl.PluralRules(this.hass()?.language).select(certain.length) === "one";
      text.textContent = (single ? labels.panel_tasks.certain_one : labels.panel_tasks.certain).replace("{count}", number(certain.length));
      const show = inventoryButton(labels.workflow.show_certain,()=>{
        this.closeDialog();
        this.category = "certain";
        this.query = "";
        this.draw();
      });
      show.setAttribute("aria-pressed",String(category === "certain"));
      text.append(" ", show);
      const confirm = document.createElement("button");
      confirm.type = "button";
      confirm.className = "primary-action";
      confirm.textContent = labels.panel_tasks.confirm_all.replace("{count}", number(certain.length));
      let armed = false;
      confirm.onclick = () => {
        if (!armed) {
          armed = true;
          confirm.textContent = (single ? labels.panel_tasks.confirm_all_again_one : labels.panel_tasks.confirm_all_again)
            .replace("{count}", number(certain.length));
          return;
        }
        void this.confirmAll(certain);
      };
      banner.append(text, confirm);
      actions.after(banner);
    }
    if (category) {
      const search = document.createElement("input"), list = document.createElement("div");
      search.type = "search";
      search.placeholder = labels.panel_tasks.filter_inventory;
      search.setAttribute("aria-label",search.placeholder);
      search.value = this.query;
      const populate = () => {
        this.query = search.value;
        list.replaceChildren();
        const term=this.query.trim().toLocaleLowerCase();
        const matches=categories[category].filter(item=>[item,...(item.reports ?? [])].some(report=>
          [report.name,...report.macs,...report.ips,...sourceNames(report),...(report.providers ?? [])]
            .some(value=>value.toLocaleLowerCase().includes(term))));
        this.visible = matches.map(item=>item.key);
        const renderLine = (item: InventoryRow, parent: HTMLElement) => {
          const line = document.createElement("section");
          const open=inventoryButton(item.name,()=>{
            console.debug("[ha_network_center] Opened an inventory record from", category);
            this.returnScroll = list.scrollTop;
            this.selected = item.key;
            this.record.open(this.visible.slice(), item.key, category);
          });
          // Two lines: the name, which opens the record, with its address; then the
          // proposal, the manufacturer and the sources, each named.
          open.className = "inventory-name";
          open.dataset.item = item.key;
          const first = document.createElement("div");
          first.className = "inventory-line";
          const address = document.createElement("small");
          address.className = "inventory-address";
          address.textContent = inventoryAddress(item);
          first.append(open, address);
          line.append(first);
          const info = document.createElement("small");
          info.className = "inventory-facts";
          // Each category proposes only its own matches: certain ones, or those that need a decision.
          const pending = category === "certain" ? sure(item) : category === "duplicates" ? doubtful(item) : pendingReports(item);
          // A reported manufacturer, or else the vendor of the interface's MAC prefix.
          const maker = (item.identity ?? []).find(fact=>fact.field==="manufacturer")?.value ?? item.vendor;
          info.textContent = [
            privateAddresses(item) ? labels.panel_tasks.private_address : "",
            (category==="duplicates" || category==="certain") && pending.length ? labels.panel_tasks.proposal_line.replace("{names}", pending.map(r=>
              r.name + ((r.providers ?? []).length ? " (" + (r.providers ?? []).map(providerName).join(", ") + ")" : "")).join(", ")) : "",
            (category==="known" || category==="ignored") && item.policy!=="review" ? m[item.policy] : "",
            maker ? labels.panel_tasks.manufacturer_line.replace("{name}", maker) : "",
            labels.panel_tasks.sources_line.replace("{names}", sourceNames(item).join(", ")),
          ].filter(Boolean).join(" · ");
          line.append(info);
          parent.append(line);
        };
        // A device that changes its private MAC address shows up once per address: records that
        // only carry private addresses and share a name are gathered on one line, which lists them.
        const groups = new Map<string, InventoryRow[]>();
        for (const item of matches) {
          const name = privateAddresses(item) && !item.node ? item.name.trim().toLocaleLowerCase() : "";
          if (name) groups.set(name, [...groups.get(name) ?? [], item]);
        }
        const drawn = new Set<string>();
        for (const item of matches) {
          const name = privateAddresses(item) && !item.node ? item.name.trim().toLocaleLowerCase() : "";
          const members = name ? groups.get(name)! : [item];
          if (members.length < 2) { renderLine(item, list); continue; }
          if (drawn.has(name)) continue;
          drawn.add(name);
          const group = document.createElement("details");
          group.className = "inventory-private-group";
          group.open = members.some(member => member.key === this.selected);
          const title = document.createElement("summary");
          title.textContent = item.name + " · " + labels.panel_tasks.private_addresses.replace("{count}", number(members.length));
          group.append(title);
          for (const member of members) renderLine(member, group);
          list.append(group);
        }
        if (!matches.length && term) {
          list.append(labels.panel_tasks.no_results+" · "+this.query+" ",inventoryButton(labels.panel_tasks.clear,()=>{
            search.value="";populate();search.focus();
          }));
        } else if (!matches.length) list.textContent=category==="duplicates" || category==="certain"?labels.panel_tasks.none_pending:labels.workflow.empty;
      };
      list.className = "inventory-results";
      search.oninput = populate;
      populate();
      const master = document.createElement("div");
      // The list filters sit with the search, above the records they act on.
      master.append(search,filters,list);
      main.append(master);
      list.scrollTop = this.returnScroll;
    }
    this.record.refresh();
  }
}
