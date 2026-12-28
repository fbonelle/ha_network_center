interface WifiSource {
  entity: string;
  name?: string | null;
  kind: "ssid" | "bssid";
  source: string;
  radio?: string | null;
  mapped: string[];
  disabled: string | null;
  value: string | null;
  attribute: boolean;
  updated: number | null;
}
interface WifiInventoryResult {rows: WifiSource[]; enabled: string[]; skipped: string[]}

class WifiInventory {
  readonly element = document.createElement("details");
  private title = document.createElement("summary");
  private filter = document.createElement("select");
  private pendingOnly = document.createElement("input");
  private pendingLabel = document.createElement("span");
  private refresh = document.createElement("button");
  private enable = document.createElement("button");
  private allText = document.createElement("span");
  private all = document.createElement("input");
  private status = document.createElement("p");
  private list = document.createElement("div");
  private rows: WifiSource[] = [];
  private busy = false;
  private read = false;
  private sortColumn = 0;
  private ascending = true;
  private messages?: TopologyMessages;
  private selected = new Set<string>();
  constructor(private hass: () => TopologyHass | undefined, private plural: (forms: PluralForms, count: number) => string) {
    this.list.className = "scroll-list";
    this.all.type = "checkbox";
    this.filter.add(new Option("SSID + BSSID",""));
    this.filter.add(new Option("SSID","ssid"));
    this.filter.add(new Option("BSSID","bssid"));
    this.element.className = "wifi-inventory";
    const toolbar = document.createElement("div");
    toolbar.className = "source-toolbar";
    const filterLabel = document.createElement("label");
    this.pendingOnly.type = "checkbox";
    filterLabel.append(this.pendingOnly, this.pendingLabel);
    this.pendingOnly.onchange = () => { this.selected.clear(); this.draw(); };
    toolbar.append(this.filter, filterLabel, this.refresh);
    const actions = document.createElement("div");
    actions.className = "source-toolbar";
    const selectAll = document.createElement("label");
    selectAll.append(this.all, this.allText);
    actions.append(selectAll, this.enable, this.status);
    this.element.append(this.title, toolbar, actions, this.list);
    this.status.setAttribute("role","status");
    this.refresh.onclick = () => void this.load();
    this.enable.onclick = () => void this.load([...this.selected]);
    this.filter.onchange = () => { this.selected.clear(); this.draw(); };
    this.all.onchange = () => {
      this.selected = new Set(this.all.checked ? this.visible().filter(row=>this.eligible(row)).map(row=>row.entity) : []);
      this.draw();
    };
    this.element.ontoggle = () => { if (this.element.open) void this.load(); };
  }
  reset() {
    this.element.open = false;
    this.rows = [];
    this.read = false;
    this.summarize();
    this.selected.clear();
    this.status.textContent = "";
    this.list.replaceChildren();
  }
  localize(m: TopologyMessages) {
    if (this.messages === m) return;
    this.messages = m;
    this.summarize();
    this.filter.setAttribute("aria-label",m.sources);
    this.pendingLabel.textContent = m.to_enable;
    this.refresh.textContent = m.refresh;
    this.enable.textContent = m.enable_selected;
    this.all.setAttribute("aria-label",m.select_all);
    this.all.title = m.select_all;
    this.allText.textContent = m.select_all;
    if (this.element.open) this.draw();
  }
  private eligible(row: WifiSource) { return row.disabled === "integration" || row.disabled === "user"; }
  private visible() { return this.rows.filter(row=>(!this.filter.value || row.kind === this.filter.value) && (!this.pendingOnly.checked || this.eligible(row))); }
  private draw() {
    const locale = topologyLocale(this.hass()?.language);
    const m = locale.messages;
    const rows = this.visible();
    const eligible = rows.filter(row=>this.eligible(row));
    this.all.checked = eligible.length > 0 && eligible.every(row=>this.selected.has(row.entity));
    this.all.disabled = this.busy || !eligible.length;
    this.refresh.disabled = this.busy;
    this.enable.disabled = this.busy || !this.selected.size;
    this.all.indeterminate = this.selected.size > 0 && !this.all.checked;
    const table = document.createElement("table");
    const head = table.createTHead().insertRow();
    const titles = [m.sources, "SSID / BSSID", m.source_status];
    const name = (row: WifiSource) => row.mapped.join(", ") || row.name || row.entity;
    const statusText = (row: WifiSource) => this.eligible(row) ? m.to_enable : row.disabled ? m.source_quality.disabled : m.enabled;
    const key = [(row: WifiSource) => name(row), (row: WifiSource) => row.value ?? "", statusText][this.sortColumn];
    const collator = new Intl.Collator(locale.language, {numeric:true, sensitivity:"base"});
    rows.sort((a,b) => (this.ascending ? 1 : -1) * (collator.compare(key(a),key(b)) ||
      collator.compare(name(a),name(b)) || collator.compare(a.entity,b.entity) || a.kind.localeCompare(b.kind)));
    for (const [index,title] of titles.entries()) {
      const cell = document.createElement("th");
      cell.scope = "col";
      const active = this.sortColumn === index;
      if (active) cell.setAttribute("aria-sort", this.ascending ? "ascending" : "descending");
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = title + (active ? this.ascending ? " ↑" : " ↓" : " ↕");
      button.onclick = () => {
        this.ascending = active ? !this.ascending : true;
        this.sortColumn = index;
        this.draw();
        this.list.querySelectorAll<HTMLButtonElement>("th button")[index]?.focus({preventScroll:true});
      };
      cell.append(button);
      head.append(cell);
    }
    const body = table.createTBody();
    for (const row of rows) {
      const tr = body.insertRow();
      tr.className = "source-row";
      const identity = tr.insertCell();
      const details = document.createElement("details");
      const summary = document.createElement("summary");
      summary.textContent = name(row);
      const tech = document.createElement("small");
      tech.textContent = [row.entity, row.source, row.updated ? formatTopologyMoment(locale.language, row.updated*1000) : ""].filter(Boolean).join(" · ");
      details.append(summary, tech);
      identity.append(details);
      const sourceName = row.name && row.name !== name(row) ? row.name : row.entity;
      if (sourceName !== name(row)) {
        const source = document.createElement("small");
        source.textContent = sourceName;
        identity.append(source);
      }
      const value = tr.insertCell();
      const kind = document.createElement("small");
      kind.textContent = row.kind.toUpperCase();
      value.append(kind, document.createTextNode((row.kind === "bssid" && row.value ? macLabel(row.value) : row.value) ?? m.no_measurement));
      if (row.radio) {
        const radio = document.createElement("small");
        radio.textContent = row.radio;
        value.append(radio);
      }
      const status = tr.insertCell();
      if (this.eligible(row)) {
        const label = document.createElement("label");
        const box = document.createElement("input");
        box.type = "checkbox";
        box.checked = this.selected.has(row.entity);
        box.disabled = this.busy;
        box.setAttribute("aria-label", m.to_enable + " · " + summary.textContent + " · " + row.kind.toUpperCase());
        box.onchange = () => {
          if (box.checked) this.selected.add(row.entity); else this.selected.delete(row.entity);
          this.enable.disabled = !this.selected.size;
          this.all.checked = eligible.every(item=>this.selected.has(item.entity));
          this.all.indeterminate = this.selected.size > 0 && !this.all.checked;
        };
        label.append(box, document.createTextNode(m.to_enable));
        status.append(label);
      } else {
        status.textContent = row.disabled ? m.source_quality.disabled : m.enabled;
      }
    }
    // Drawn as blocks where three columns do not fit, the table is still read as a table.
    table.setAttribute("role", "table");
    for (const part of table.tHead ? [table.tHead, body] : [body]) part.setAttribute("role", "rowgroup");
    for (const row of table.rows) {
      row.setAttribute("role", "row");
      for (const cell of row.cells) cell.setAttribute("role", cell.localName === "th" ? "columnheader" : "cell");
    }
    this.list.replaceChildren(table);
    if (!rows.length && !this.busy) this.list.append(m.no_sources_found);
  }
  /** The title of the closed list, with the entities it holds once they were read. */
  private summarize() {
    const m = this.messages;
    if (!m) return;
    const words = m.source_settings;
    const found = new Set(this.rows.map(row => row.entity)).size;
    summarize(this.title, m.wifi_sources, this.read ? this.plural(pluralForms(words, "wifi"), found) : "");
    this.title.prepend(equipmentIcon("device", "mdi:wifi"));
  }
  async load(enable?: string[]) {
    const hass = this.hass();
    if (!hass || this.busy) return;
    this.busy = true;
    this.draw();
    const m = topologyLocale(hass.language).messages;
    try {
      const result = await hass.callWS<WifiInventoryResult>({type:"ha_network_center/wifi_sources", ...(enable ? {enable} : {})});
      if (this.hass()?.connection !== hass.connection) return;
      this.rows = result.rows;
      this.read = true;
      this.summarize();
      this.selected.clear();
      this.status.textContent = enable ? [m.enabled + " · " + result.enabled.length,
        m.skipped + " · " + result.skipped.length].join(" · ") : [m.enabled+" · "+new Set(result.rows.filter(row=>!row.disabled).map(row=>row.entity)).size, m.to_enable+" · "+new Set(result.rows.filter(row=>this.eligible(row)).map(row=>row.entity)).size].join(" | ");
    } catch {
      this.status.textContent = m.monitoring_sources_unavailable;
      // What could not be read again is no longer counted; a refused activation leaves the count as it was.
      if (!enable) this.read = false;
      this.summarize();
    }
    finally { this.busy = false; this.draw(); }
  }
}
