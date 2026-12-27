// Administration › Maintenance and switch-offs: what is paused with its end, and the choice of a new maintenance.

interface AdminWorkshop {
  activeMaintenance: typeof adminWorkshopActiveMaintenance;
  renderMaintenance: typeof adminWorkshopRenderMaintenance;
}

AdminWorkshop.prototype.activeMaintenance = adminWorkshopActiveMaintenance;
AdminWorkshop.prototype.renderMaintenance = adminWorkshopRenderMaintenance;

/** Maintenances set on purpose: the network, or a device (not those it inherits). */
function adminWorkshopActiveMaintenance(this: AdminWorkshop, snapshot: Snapshot) {
  return snapshot.nodes.filter(node => node.maintenance && !node.maintenance_inherited);
}

function adminWorkshopRenderMaintenance(this: AdminWorkshop) {
  const panel = this.panels.get("maintenance")!;
  const snapshot = this.host.snapshot()!;
  const hass = this.host.hass();
  const m = this.host.messages();
  const w = m.workshop;
  const language = this.host.language();
  const zone = this.host.timeZone();
  const time = (seconds: number) => new Intl.DateTimeFormat(language, timeOptions({hour: "2-digit", minute: "2-digit", timeZone: zone}))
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
      fillText(w.extended, {time: time(Date.now() / 1000 + seconds)}));
  });
  if (snapshot.global_maintenance) {
    const until = snapshot.global_maintenance_until;
    current.append(entry(m.maintenance, w.whole, until ? fillText(w.until, {time: time(until), left: left(until)}) : w.open_ended, [
      ...(until ? [extend(until)] : []),
      this.button(w.end, "quiet", () => void call({type: "ha_network_center/set_maintenance", enabled: false}, w.ended)),
    ], "info"));
  }
  for (const node of this.activeMaintenance(snapshot)) {
    const covered = below(node.node_id).length;
    const until = node.maintenance_until;
    current.append(entry(m.maintenance, node.name + (covered ? " " + this.host.plural(pluralForms(w, "behind"), covered) : ""),
      until ? fillText(w.until, {time: time(until), left: left(until)}) : w.open_ended, [
        ...(until ? [extend(until, node.node_id)] : []),
        this.button(w.end, "quiet", () => void call({type: "ha_network_center/set_maintenance", enabled: false, node_id: node.node_id}, w.ended)),
      ], "info"));
  }
  for (const node of snapshot.nodes.filter(item => item.switched_off)) {
    const since = node.switched_off_since;
    const date = since ? new Intl.DateTimeFormat(language, {day: "numeric", month: "short", timeZone: zone}).format(new Date(since * 1000)) : "";
    current.append(entry(w.chip_off, node.name, fillText(w.off_since, {date}), [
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
    ? fillText(this.host.plural(pluralForms(w, "covers"), covered.length), {names: covered.slice(0, 8).map(id => names.get(id)).join(", ") + (covered.length > 8 ? "…" : "")})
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
  ends.textContent = this.maintenanceSeconds ? fillText(w.ends_at, {time: time(Date.now() / 1000 + this.maintenanceSeconds)}) : w.no_end;
  during.append(duringTitle, chips, ends);
  const network = this.maintenanceScope === "network";
  const total = covered.length + 1;
  const start = this.button(network ? w.start_network : this.host.plural(pluralForms(w, "start"), total), "primary", () => {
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
  // Drawn again at each revision: a list that is open stays open while the section says the same.
  replaceShown(panel, [grid], true);
}
