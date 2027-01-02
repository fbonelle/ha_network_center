/**
 * The window that removes equipment, opened over the view in use from the record of an
 * equipment, the selection of the equipment table, a new or an ignored device of the inventory,
 * and the ignored records nobody sees any more.
 *
 * It first reads what depends on the devices: what goes with them, every device declared
 * below at each level with what becomes of it, and which of them are connected now and would
 * come back at once. Nothing is chosen in advance: a removal that carries other devices waits
 * for the answer that says what becomes of them. The write is one request, all or nothing; a
 * network that changed meanwhile is read again in the window. Everything Network Center knows
 * and manages of the devices goes; Home Assistant, the router and other integrations are not
 * touched, and the window says so.
 */
interface RemovedItem {
  name: string; seen: string[]; returns: boolean; node_id?: string; key?: string; device_id?: string; mqtt?: boolean;
  wireless?: boolean; observer?: boolean; alert_rules?: number; bssids?: number; network?: number; ranges?: boolean; wifi_networks?: number;
}
/** What uses the entities of the equipment in Home Assistant, by kind; Network Center does not touch it. */
interface RemovalUses {
  automations?: string[]; scripts?: string[]; scenes?: string[]; groups?: string[];
  dashboards?: {title: string | null; path: string | null; cards: number}[];
  /** Dashboards written in YAML, which are not read, and the kinds that could not be read. */
  yaml_dashboards?: number; unread?: string[];
}
interface RemovalPreview {
  uses?: RemovalUses; branch_uses?: RemovalUses;
  devices: RemovedItem[]; branch: (RemovedItem & {depth: number})[]; parents: string[]; parent: string | null; token: string;
}
interface RemovalRequest {
  /** The configured records to remove, and the devices the inventory only found. */
  nodeIds?: string[]; keys?: string[];
  /** What the header says until the network is read: a name and a line of context. */
  name?: string; detail?: string;
  /** With several records, each can be left out; the line under each name. */
  choice?: Map<string, string>;
  /** Runs once the removal is written, or once the device is ignored instead. */
  removed?: () => void;
  /**
   * Ignores the device instead, when that answer makes sense. Resolves with the refusal code, or with
   * "partial" when some of several were saved and the one that answered has told it.
   */
  ignore?: () => Promise<string | undefined>;
}
type RemovalAnswer = "attach" | "remove";

class RemovalWindow {
  private readonly shell: DialogShell;
  private readonly words: TopologyMessages["removal"];
  private readonly m: TopologyMessages;
  private readonly chosen: Set<string>;
  private preview?: RemovalPreview;
  private answer?: RemovalAnswer;
  // Where the devices below go: a record, or nowhere (empty); not said yet until the network is read.
  private parent?: string;
  private generation = 0;

  constructor(private readonly hass: TopologyHass, private readonly nodes: () => TopologyNode[],
              private readonly locale: ReturnType<typeof topologyLocale>, private readonly request: RemovalRequest,
              private readonly done: (text: string) => void) {
    this.m = locale.messages;
    this.words = this.m.removal;
    this.chosen = new Set(request.nodeIds ?? []);
    this.shell = new DialogShell("workshop-dialog nc-removal-window", this.m.record.close);
    // Built for one opening, the window leaves the page once closed.
    this.shell.onClosed = () => this.shell.dialog.remove();
  }

  open(root: Node) {
    this.head();
    this.wait();
    this.shell.show(root);
    this.shell.focusTitle();
    void this.read();
  }

  private plural(forms: PluralForms, count: number) {
    return formatTopologyMessage(pluralText(forms, this.locale.language, count), this.locale.language, {count});
  }
  private fill(text: string, values: Record<string, string>) {
    return formatTopologyMessage(text, this.locale.language, values);
  }
  private size() { return this.chosen.size + (this.request.keys?.length ?? 0); }
  private title() {
    const count = this.size();
    const name = this.preview?.devices[0]?.name ?? this.request.name;
    return count === 1 && name ? this.fill(this.words.title, {name: listedName(name)}) : this.plural(pluralForms(this.words, "title_many"), count);
  }
  /** The footer: Cancel, then the commands. `note` names what the removal waits for. */
  private actions(commands: ShellAction[], note = "") {
    this.shell.setActions([{label: this.words.cancel, kind: "quiet", onClick: () => this.shell.requestClose()}, ...commands], note);
  }
  private head() {
    this.shell.setHeader({icon: "mdi:trash-can-outline", tone: "critical", title: this.title(),
      subtitle: this.size() === 1 ? this.request.detail : undefined});
  }
  private wait() {
    this.shell.body.replaceChildren(this.text(this.m.loading, "nc-field-help"));
    this.actions([]);
  }

  /** Reads what the removal would change; an answer already given is kept while it still makes sense. */
  private async read() {
    const generation = ++this.generation;
    if (!this.size()) { this.preview = undefined; this.draw(); return; }
    try {
      const preview = await this.hass.callWS<RemovalPreview>({type: "ha_network_center/removal_preview",
        node_ids: [...this.chosen], keys: this.request.keys ?? []});
      await learnIntegrationNames(this.hass, this.m, preview.devices.flatMap(device => device.seen));
      if (generation !== this.generation || !this.shell.open) return;
      this.preview = preview;
      if (!preview.branch.length) this.answer = undefined;
      if (this.parent === undefined || (this.parent && !preview.parents.includes(this.parent))) this.parent = preview.parent ?? "";
      console.debug("[ha_network_center] Read what a removal changes: devices=%d, below=%d", preview.devices.length, preview.branch.length);
      this.draw();
    } catch (error) {
      if (generation !== this.generation) return;
      const code = requestErrorCode(error);
      console.warn("[ha_network_center] Preview of a removal refused: code=%s", code);
      this.shell.body.replaceChildren();
      this.shell.showBanner("warning", this.m.record.conflict_title, code === "not_found" ? this.words.gone_already : this.words.failed);
      this.actions([]);
    }
  }

  private text(content: string, className = "") {
    const line = document.createElement("p");
    if (className) line.className = className;
    line.textContent = content;
    return line;
  }
  private section(title: string, ...parts: HTMLElement[]) {
    const block = document.createElement("div");
    block.className = "nc-removal-part";
    const heading = document.createElement("h3");
    heading.className = "nc-subtitle";
    heading.textContent = title;
    block.append(heading, ...parts);
    return block;
  }
  private name(id: string) { return listedName(this.nodes().find(node => node.node_id === id)?.name ?? id); }
  /** The address that tells two devices of one name apart: the IP address, else the MAC address, unless the name is that one. */
  private address(item: RemovedItem) {
    const node = this.nodes().find(row => row.node_id === item.node_id);
    return node ? inventoryAddress({name: node.name, ips: node.ip ? [node.ip] : [], macs: (node.mac_addresses ?? []).map(mac => mac.toUpperCase())}) : "";
  }
  private status(item: RemovedItem) {
    const node = this.nodes().find(row => row.node_id === item.node_id);
    if (node) return (this.m.statuses as Record<string, string>)[node.effective_status] ?? this.m.unknown;
    return item.seen.length ? this.words.connected : this.words.absent;
  }

  /** Every device that goes with the answer given. */
  private leaving(preview: RemovalPreview): RemovedItem[] {
    return [...preview.devices, ...(this.answer === "remove" ? preview.branch : [])];
  }

  private draw() {
    this.head();
    const preview = this.preview;
    const parts: HTMLElement[] = [];
    if (this.request.choice) parts.push(this.choices());
    if (preview) {
      const leaving = this.leaving(preview), found = !preview.devices.some(item => item.node_id);
      if (!this.request.choice && preview.devices.length > 1) parts.push(this.selection(preview));
      if (!this.refused()) {
        const goes = found ? this.text(this.words.found_goes) : this.section(this.words.goes_title, this.goes(leaving));
        // On a phone the question comes first: what goes depends on its answer.
        goes.toggleAttribute("data-waiting", !!preview.branch.length && !this.answer);
        parts.push(goes);
      }
      if (preview.branch.length) parts.push(this.below(preview), this.question(preview));
      const uses = this.answer === "remove" ? preview.branch_uses ?? preview.uses : preview.uses;
      const elsewhere = this.refused() ? undefined : this.used(uses ?? {}, leaving.length);
      if (elsewhere) parts.push(elsewhere);
      const back = leaving.filter(item => item.returns);
      if (back.length) parts.push(this.connected(back, leaving.length));
      // A device that comes back goes through the discovery again.
      else if (!this.refused()) parts.push(this.text(leaving.length > 1 ? this.words.back_many : this.words.back, "nc-field-help"));
      if (!this.refused()) parts.push(this.elsewhere(preview.devices));
    }
    this.shell.body.replaceChildren(...parts);
    this.footer();
  }

  /** Draws again after an answer: the control just used keeps the focus and its place on the screen. */
  private redraw(control: string) {
    const body = this.shell.body, find = () => body.querySelector<HTMLElement>(control);
    const top = find()?.getBoundingClientRect().top;
    this.draw();
    const drawn = find();
    if (!drawn) return;
    if (top !== undefined) body.scrollTop += drawn.getBoundingClientRect().top - top;
    drawn.focus({preventScroll: true});
  }

  /** A device the inventory only found and something sees now: removed, it would come back at once. */
  private refused() {
    return !!this.preview?.devices.some(item => item.key && item.seen.length);
  }

  /** The records offered for removal, each ticked and free to be left out. */
  private choices() {
    const list = document.createElement("ul");
    list.className = "nc-stale-list";
    for (const [id, detail] of this.request.choice!) {
      const item = document.createElement("li"), label = document.createElement("label"), tick = document.createElement("input");
      tick.type = "checkbox";
      tick.checked = this.chosen.has(id);
      tick.dataset.id = id;
      tick.onchange = () => {
        if (tick.checked) this.chosen.add(id); else this.chosen.delete(id);
        // The impact is read again for what is left; until then nothing can be sent.
        this.preview = undefined;
        this.head();
        this.footer();
        void this.read().then(() => this.shell.body.querySelector<HTMLElement>('[data-id="' + CSS.escape(id) + '"]')?.focus({preventScroll: true}));
      };
      const name = document.createElement("span"), line = document.createElement("small");
      name.textContent = this.name(id);
      line.textContent = detail;
      label.append(tick, name, line);
      item.append(label);
      list.append(item);
    }
    return list;
  }

  /** The devices chosen together, one line each. */
  private selection(preview: RemovalPreview) {
    return this.lines(preview.devices.map(item => ({item, depth: 1, detail: [this.address(item), this.status(item)].filter(Boolean).join(" · ")})));
  }

  private lines(rows: {item: RemovedItem; depth: number; detail: string}[]) {
    const list = document.createElement("ul");
    list.className = "nc-removal-list";
    // A list longer than its box scrolls with the keyboard too.
    list.tabIndex = 0;
    for (const {item, depth, detail} of rows) {
      const line = document.createElement("li");
      line.style.setProperty("--depth", String(Math.min(depth - 1, 5)));
      const dot = document.createElement("i");
      dot.className = "nc-removal-dot";
      dot.setAttribute("aria-hidden", "true");
      dot.dataset.status = this.nodes().find(node => node.node_id === item.node_id)?.effective_status ?? (item.seen.length ? "online" : "unknown");
      const text = document.createElement("span"), name = document.createElement("span"), small = document.createElement("small");
      name.textContent = listedName(item.name);
      small.textContent = detail;
      text.append(name, small);
      line.append(dot, text);
      if (item.returns && this.leaving(this.preview!).includes(item)) {
        const tag = document.createElement("span");
        tag.className = "nc-chip";
        tag.textContent = this.words.returns;
        line.append(tag);
      }
      list.append(line);
    }
    return list;
  }

  /** What disappears with the records: counts, never a value. */
  private goes(leaving: RemovedItem[]) {
    const w = this.words, sum = (field: "alert_rules" | "bssids" | "network" | "wifi_networks") => leaving.reduce((total, item) => total + (item[field] ?? 0), 0);
    const list = document.createElement("ul");
    list.className = "nc-removal-goes";
    const records = leaving.filter(item => item.node_id).length;
    const texts = [
      this.plural(pluralForms(w, "records"), records),
      ...(sum("alert_rules") ? [this.plural(pluralForms(w, "rules"), sum("alert_rules"))] : []),
      ...(sum("bssids") ? [this.plural(pluralForms(w, "bssids"), sum("bssids"))] : []),
      ...(leaving.some(item => item.ranges) ? [w.ranges] : []),
      ...(sum("wifi_networks") ? [this.plural(pluralForms(w, "wifi_uses"), sum("wifi_networks"))] : []),
      ...(sum("network") ? [this.plural(pluralForms(w, "network"), sum("network"))] : []),
      ...(leaving.some(item => item.observer) ? [w.observer] : []),
    ];
    for (const text of texts) {
      const item = document.createElement("li");
      item.textContent = text;
      list.append(item);
    }
    return list;
  }

  /** Every device below, at each level, with what the answer does to it. */
  private below(preview: RemovalPreview) {
    const w = this.words, levels = Math.max(...preview.branch.map(item => item.depth));
    const nodes = new Map(this.nodes().map(node => [node.node_id, node]));
    const title = this.plural(pluralForms(w, "below"), preview.branch.length)
      + (levels > 1 ? " · " + this.plural(pluralForms(w, "levels"), levels) : "");
    const target = this.parent ? nodes.get(this.parent) : undefined;
    const radio = !target || ["gateway", "router", "access_point"].includes(target.node_type ?? "");
    const fate = (item: RemovedItem & {depth: number}) => {
      if (this.answer === "remove") return w.line_removed;
      if (item.depth > 1) return this.fill(w.line_stays, {name: this.name(nodes.get(item.node_id!)?.parent_id ?? "")});
      if (this.answer !== "attach") return this.status(item);
      if (!target) return w.line_loose;
      return item.wireless && !radio ? w.line_waits : this.fill(w.line_moves, {name: target.name});
    };
    return this.section(title, this.lines(preview.branch.map(item => ({item, depth: item.depth, detail: [
      this.address(item), item.wireless ? "Wi-Fi" : "", fate(item),
      ...(this.answer === "remove" && item.alert_rules ? [this.plural(pluralForms(w, "rules"), item.alert_rules)] : []),
      ...(this.answer === "remove" && item.observer ? [w.line_observer] : []),
    ].filter(Boolean).join(" · ")}))));
  }

  /** What becomes of the devices below: attached elsewhere, or removed too. Nothing is chosen in advance. */
  private question(preview: RemovalPreview) {
    const w = this.words, count = preview.branch.length;
    const choices = document.createElement("fieldset");
    choices.className = "nc-choices";
    const legend = document.createElement("legend");
    legend.textContent = this.plural(pluralForms(w, "question"), count);
    choices.append(legend);
    const option = (value: RemovalAnswer, title: string, hint: string, detail?: HTMLElement) => {
      const box = document.createElement("div"), label = document.createElement("label"), radio = document.createElement("input");
      box.className = "nc-choice";
      radio.type = "radio";
      radio.name = "nc-removal-answer";
      radio.value = value;
      radio.checked = this.answer === value;
      radio.onchange = () => {
        this.answer = value;
        this.redraw('input[value="' + value + '"]');
      };
      const text = document.createElement("span"), heading = document.createElement("span"), line = document.createElement("small");
      text.className = "nc-choice-text";
      heading.textContent = title;
      line.textContent = hint;
      text.append(heading, line);
      label.append(radio, text);
      box.append(label);
      if (detail && this.answer === value) box.append(detail);
      choices.append(box);
    };
    const select = document.createElement("select");
    const nodes = new Map(this.nodes().map(node => [node.node_id, node.name]));
    const collator = new Intl.Collator(this.locale.language, {numeric: true});
    // The device just above comes first, then the others by name; a device may also be left without a parent.
    const parents = preview.parents.filter(id => nodes.has(id)).sort((a, b) =>
      Number(b === preview.parent) - Number(a === preview.parent) || collator.compare(nodes.get(a)!, nodes.get(b)!));
    for (const id of parents) select.add(new Option(nodes.get(id)! + (id === preview.parent ? " · " + w.above : ""), id));
    select.add(new Option(w.nowhere, ""));
    select.value = this.parent ?? "";
    select.onchange = () => {
      this.parent = select.value;
      this.redraw(".nc-choice select");
    };
    const detail = document.createElement("div");
    detail.className = "nc-choice-detail";
    detail.append(shellField(w.attach_to, select));
    option("attach", w.attach, w.attach_hint, detail);
    option("remove", w.remove_too, this.plural(pluralForms(w, "remove_too_hint"), count));
    return choices;
  }

  /** What uses their entities elsewhere in Home Assistant, named before they go; nothing when nothing does. */
  private used(uses: RemovalUses, total: number) {
    const u = this.m.uses, language = this.locale.language;
    const lines: string[] = [];
    for (const kind of ["automations", "scripts", "scenes", "groups"] as const) {
      const names = uses[kind];
      if (names?.length) lines.push(fillText(u[kind], {names: listText(language, names)}));
    }
    for (const dashboard of uses.dashboards ?? []) lines.push(fillText(u.dashboard, {name: dashboard.title ?? dashboard.path ?? u.default_dashboard,
      cards: this.plural(pluralForms(u, "cards"), dashboard.cards)}));
    const unread = [
      uses.yaml_dashboards ? this.plural(pluralForms(u, "yaml"), uses.yaml_dashboards) : "",
      uses.unread?.length ? u.unread : "",
    ].filter(Boolean).join(" ");
    if (!lines.length) return unread ? this.text(unread, "nc-field-help") : undefined;
    const block = document.createElement("div");
    block.className = "nc-effect nc-removal-uses";
    block.dataset.tone = "warning";
    const title = document.createElement("strong"), list = document.createElement("ul");
    title.textContent = total === 1 ? u.title : u.title_many;
    list.className = "nc-removal-goes";
    for (const line of lines) {
      const item = document.createElement("li");
      item.textContent = line;
      list.append(item);
    }
    block.append(title, list, this.text([u.untouched, unread].filter(Boolean).join(" ")));
    return block;
  }

  /** The devices connected now: they come back at once among the new devices. */
  private connected(back: RemovedItem[], total: number) {
    const w = this.words, block = document.createElement("div");
    block.className = "nc-effect";
    block.dataset.tone = "warning";
    const title = document.createElement("strong");
    title.textContent = total === 1 ? w.connected_title : this.plural(pluralForms(w, "connected_many"), back.length);
    const names = back.slice(0, 5).map(item => listedName(item.name));
    const list = listText(this.locale.language, back.length > 5 ? [...names, "+" + (back.length - 5)] : names);
    const sources = listText(this.locale.language, back[0].seen.map(key => key === "supervision" ? w.own_presence : originLabel(this.m, this.hass, key)));
    block.append(title, this.text(total === 1 ? this.fill(w.connected_text, {sources}) : this.fill(w.connected_many_text, {names: list})));
    return block;
  }

  /** What is not Network Center's is not touched; a single device of Home Assistant has the way to its page. */
  private elsewhere(devices: RemovedItem[]) {
    const w = this.words, one = devices.length === 1 ? devices[0] : undefined;
    // The messages of Network Center's own listeners go with the device; another integration's stay.
    const line = this.text(one?.device_id && one.mqtt ? w.kept_mqtt : w.kept_home, "nc-field-help");
    if (one?.device_id) {
      const link = document.createElement("a");
      link.href = "/config/devices/device/" + encodeURIComponent(one.device_id);
      link.dataset.external = "";
      link.title = this.m.opens_in_home_assistant;
      link.textContent = w.open_device;
      line.append(" ", link);
    }
    return line;
  }

  private footer() {
    const w = this.words, preview = this.preview, waiting = !!preview?.branch.length && !this.answer;
    const refused = this.refused(), count = preview ? this.leaving(preview).length : this.size();
    const connected = !!preview?.devices.some(item => item.returns || (item.key && item.seen.length));
    const actions: ShellAction[] = [];
    if (this.request.ignore && connected && !preview?.branch.length) {
      actions.push({label: refused ? this.m.record.ignore : w.ignore_instead, kind: refused ? "primary" : "secondary",
        onClick: () => void this.ignore()});
    }
    if (!refused) actions.push({label: count > 1 ? this.plural(pluralForms(w, "apply_many"), count) : w.apply, kind: "destructive",
      disabled: !preview || waiting || !count, onClick: () => void this.apply()});
    this.actions(actions, waiting ? w.answer_first : "");
  }

  private async ignore() {
    const shell = this.shell;
    shell.setBusy(true);
    const refused = await this.request.ignore!();
    shell.setBusy(false);
    // Those that were not saved wait behind the window, still ticked.
    if (refused === "partial") { shell.dialog.close(); return; }
    if (refused !== undefined) { shell.showBanner("warning", this.m.record.conflict_title, this.words.failed); return; }
    const count = this.size(), name = listedName(this.preview?.devices[0]?.name ?? "");
    shell.dialog.close();
    this.request.removed?.();
    this.done(count > 1 ? this.plural(pluralForms(this.m.record, "ignored_many"), count) : fillText(this.m.record.ignored_done, {name}));
  }

  private async apply() {
    const preview = this.preview, shell = this.shell, w = this.words;
    if (!preview) return;
    shell.setBusy(true);
    shell.clearBanner();
    try {
      const {removed, broker_failed} = await this.hass.callWS<{removed: number; broker_failed?: boolean}>({type: "ha_network_center/remove_equipment", node_ids: [...this.chosen],
        keys: this.request.keys ?? [], token: preview.token,
        ...(preview.branch.length ? {branch: this.answer, ...(this.answer === "attach" ? {parent_id: this.parent || null} : {})} : {})});
      console.info("[ha_network_center] Removed equipment: count=%d", removed);
      shell.dialog.close();
      this.request.removed?.();
      this.done([this.plural(pluralForms(w, "done"), removed), broker_failed ? w.broker_failed : ""].filter(Boolean).join(" "));
    } catch (error) {
      const code = requestErrorCode(error);
      console.warn("[ha_network_center] Removal refused: code=%s", code);
      const changed = ["settings_changed", "still_seen", "not_found", "invalid_placement"].includes(code);
      // What the window was drawn from no longer holds: it is read again under the reason.
      if (changed) await this.read();
      if (!changed || this.preview !== preview) shell.showBanner("warning", this.m.record.conflict_title,
        code === "still_seen" ? w.came_back : changed ? w.changed : w.failed);
    } finally { shell.setBusy(false); }
  }
}
