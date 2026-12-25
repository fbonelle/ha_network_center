// The record of one inventory row, opened from a review list. A new device is a triage
// question with three answers; a pending report is the question "is it the same device?"
// with its evidence side by side; a configured device shows its tracking, its entities and its
// reports. That last record is the one window for the tracking of configured equipment: a
// configured row of the inventory and the record of an equipment both open it, over the view
// in use.
// Each record keeps one way to commit: the primary action of its footer. The queue is the
// filtered list as it stood when the dialog opened, so a decision that moves a row to
// another category never breaks Previous and Next.

type RecordKind = "triage" | "review" | "configured" | "ignored";
type RecordFate = "add" | "associate" | "ignore" | "remove";

interface StagedRecord {
  fate: RecordFate;
  policy: Exclude<InventoryPolicy, "review">;
  target: string;
  publish: Set<InventoryRole>;
  /** The answer to "is it this equipment?", nothing until it is given. */
  known?: "same" | "other";
}

interface InventoryRecordHost {
  rows(): InventoryRow[];
  messages(): TopologyMessages | undefined;
  hass(): TopologyHass | undefined;
  /** Sends one decision; resolves with the error code when it was refused. */
  decide(decision: Record<string, unknown>): Promise<string | undefined>;
  /** Whether a new device is the equipment the inventory proposes; resolves with the refusal code. */
  answerKnown(row: InventoryRow, same: boolean): Promise<string | undefined>;
  sourceNames(row: InventoryRow): string[];
  providerName(key: string): string;
  compare(row: InventoryRow): void;
  /** Opens the window that removes the device of a row, or its record. */
  remove(row: InventoryRow): void;
  /** Shows the record of a configured equipment as a window over this one, which stays open under it. */
  openNode(nodeId: string): void;
  /** How many records are declared under this equipment. */
  carried(nodeId: string): number;
  /** The published row of a configured equipment, when the topology holds it. */
  node(nodeId: string): TopologyNode | undefined;
  identity(key: string): HTMLElement | undefined;
  /** Tells the outcome of an answer whose record left with it, over the list the window gave way to. */
  told(text: string): void;
  /** The row's own line in the list, to focus once the dialog closes. */
  closed(key: string): void;
}

/**
 * The switches of the entities a record may publish. The band and the access point belong to
 * equipment that can be on Wi-Fi; one of them already published for other equipment keeps its
 * switch, so that it can be withdrawn.
 */
function recordEntitySwitches(row: InventoryRow, publish: Set<InventoryRole>, m: TopologyMessages,
                              node: TopologyNode | undefined, changed: () => void): HTMLElement[] {
  const r = m.record;
  const effects: Record<InventoryRole, string> = {presence: r.presence_effect, band: r.band_effect, access_point: r.ap_effect};
  const wireless = mayUseWifi(node);
  const rows: HTMLElement[] = [];
  for (const role of ["band", "access_point", "presence"] as const) {
    const existing = role === "presence" && row.trackers.length > 0;
    const idle = role !== "presence" && !wireless;
    if (idle && !row.publish.includes(role)) continue;
    rows.push(shellSwitchRow(m.inventory[role], idle ? r.wifi_entity_idle : effects[role], publish.has(role), value => {
      if (value) publish.add(role); else publish.delete(role);
      changed();
    }, existing ? r.presence_existing : ""));
  }
  return rows;
}

/** A name that is only a MAC address says nothing to the reader. */
function macLike(name: string) {
  return /^([0-9a-f]{2}[-:]){5}[0-9a-f]{2}$/i.test(name.trim());
}

class InventoryRecordDialog {
  private shell?: DialogShell;
  private effect?: SettingEffect;
  private queue: string[] = [];
  private handled = new Set<string>();
  private key = "";
  private category: InventoryCategory = "known";
  private staged = new Map<string, StagedRecord>();
  private unignoring = new Set<string>();
  private warnedClose = false;
  // The report whose line opened the record: its question is asked first.
  private asked = "";
  // Opened from the record of an equipment: the window does not offer to open that record again.
  private fromRecord = false;
  constructor(private host: InventoryRecordHost, private parent: () => Node) {}

  get isOpen() { return !!this.shell?.open; }
  get current() { return this.key; }

  open(queue: string[], key: string, category: InventoryCategory, unignore = false, fromRecord = false, asked = "") {
    const m = this.host.messages();
    if (!m) return;
    this.queue = queue.length ? queue : [key];
    this.handled.clear();
    this.staged.clear();
    this.unignoring.clear();
    // Asked from the list of ignored devices, the record opens on the way back.
    if (unignore) this.unignoring.add(key);
    this.category = category;
    this.fromRecord = fromRecord;
    this.asked = asked;
    this.key = key;
    this.warnedClose = false;
    const shell = this.ensureShell(m);
    this.render();
    shell.show(this.parent());
    shell.focusTitle();
    console.debug("[ha_network_center] Opened an inventory record: kind=%s, queue=%d", this.kind(this.row()!), this.queue.length);
  }

  close() { if (this.shell?.open) this.shell.dialog.close(); }

  /**
   * Closes for another record an address names, as its own close button does: unsaved changes
   * keep the window and warn once. A window that stands behind the record of its equipment
   * keeps its changes without a warning nobody could see. Whether the way is free.
   */
  leave() {
    if (!this.shell?.open) return true;
    if (this.shell.dialog.inert && this.dirty()) return false;
    this.shell.requestClose();
    return !this.isOpen;
  }

  /**
   * Steps aside while the record of its equipment stands in the same place: the window stays
   * open, its staged changes kept, but is neither seen nor reached until it comes back.
   */
  stepAside() {
    if (!this.shell?.open) return;
    this.shell.dialog.inert = true;
    this.shell.dialog.classList.add("nc-stepped-aside");
  }
  /** Comes back where the record stood; `close` closes it too, as one window, warning once about unsaved changes. */
  stepBack(close: boolean) {
    const shell = this.shell;
    if (!shell?.open) return;
    shell.dialog.inert = false;
    shell.dialog.classList.remove("nc-stepped-aside");
    if (close) shell.requestClose();
    else shell.body.querySelector<HTMLElement>(".nc-record-open")?.focus({preventScroll: true});
  }

  private ensureShell(m: TopologyMessages) {
    if (!this.shell) {
      this.shell = new DialogShell("inventory-record", m.record.close);
      this.effect = new SettingEffect(this.shell);
      this.shell.onClosed = () => {
        const key = this.key;
        this.staged.clear();
        this.shell?.clearBanner();
        this.host.closed(key);
      };
      // Closing with unsaved changes asks once; a second close abandons them.
      this.shell.beforeClose = () => {
        const messages = this.host.messages();
        if (!messages || !this.dirty() || this.warnedClose) return true;
        this.warnedClose = true;
        this.shell!.showBanner("warning", messages.record.unsaved_title, messages.record.unsaved_text);
        return false;
      };
    }
    return this.shell;
  }

  private row(key = this.key) { return this.host.rows().find(item => item.key === key); }

  private kind(row: InventoryRow): RecordKind {
    if (this.category === "duplicates" && pendingReports(row).length) return "review";
    if (!row.node && row.policy === "review") return "triage";
    if (row.policy === "ignore" && !this.unignoring.has(row.key)) return "ignored";
    return "configured";
  }

  private pendingReports(row: InventoryRow) { return pendingReports(row); }

  private stage(row: InventoryRow): StagedRecord {
    let staged = this.staged.get(row.key);
    if (!staged) {
      // Observe is the default of a new device: it never opens an incident.
      const policy = row.policy === "review" ? "observe" : row.policy;
      staged = {fate: "add", policy: this.unignoring.has(row.key) ? "observe" : policy, target: "", publish: new Set(row.publish)};
      this.staged.set(row.key, staged);
    }
    return staged;
  }

  private dirty() {
    const row = this.row();
    if (!row) return false;
    const staged = this.staged.get(row.key);
    if (!staged || this.kind(row) !== "configured") return false;
    return this.changes(row, staged) > 0;
  }

  private changes(row: InventoryRow, staged: StagedRecord) {
    const original = new Set(row.publish);
    let count = staged.policy !== (row.policy === "review" ? "observe" : row.policy) ? 1 : 0;
    for (const role of ["presence", "band", "access_point"] as const) if (staged.publish.has(role) !== original.has(role)) count++;
    return count;
  }

  private plural(count: number, forms: PluralForms) {
    const language = this.host.hass()?.language;
    return pluralText(forms, language, count)
      .replace("{count}", count.toLocaleString(language));
  }

  /** The keys of the queue that still exist, so a removed row is skipped. */
  private live() {
    const keys = new Set(this.host.rows().map(row => row.key));
    return this.queue.filter(key => keys.has(key));
  }

  private move(offset: number) {
    const live = this.live();
    const target = live[live.indexOf(this.key) + offset];
    if (!target) return;
    this.key = target;
    this.warnedClose = false;
    this.shell?.clearBanner();
    this.render();
    this.shell?.focusTitle();
  }

  /** Called by the list after each refresh, so an open record follows the new data. */
  refresh() { if (this.shell?.open) this.render(); }

  private render() {
    const m = this.host.messages();
    const shell = this.shell;
    if (!m || !shell) return;
    const r = m.record;
    const row = this.row();
    if (!row) {
      this.effect?.clear();
      shell.setHeader({icon: "mdi:help-network-outline", title: r.removed});
      shell.body.replaceChildren();
      shell.setActions([]);
      shell.setNavigation(this.navigation(m));
      return;
    }
    const kind = this.kind(row);
    const identity = (field: string) => (row.identity ?? []).find(fact => fact.field === field)?.value;
    const type = identity("type");
    const maker = identity("manufacturer");
    // A configured equipment the topology holds shows its state, as its record does.
    const node = kind === "configured" && row.node ? this.host.node(row.node) : undefined;
    const state = node && (m.statuses as Record<string, string>)[node.effective_status];
    const chip = state ? {text: state, tone: node.effective_status === "online" ? "positive"
        : node.effective_status === "offline" || node.effective_status === "unreachable" ? "critical" : "neutral"} as ShellChip
      : {triage: {text: r.chip_new, tone: "info"}, review: {text: r.chip_review, tone: "warning"},
        configured: {text: r.chip_configured, tone: "positive"}, ignored: {text: r.chip_ignored, tone: "neutral"}}[kind] as ShellChip;
    shell.setHeader({
      icon: {triage: "mdi:devices", review: "mdi:help-network-outline", configured: "mdi:lan-connect", ignored: "mdi:eye-off-outline"}[kind],
      tone: kind === "review" ? "warning" : "info",
      eyebrow: kind === "configured" && row.node ? m.record_tabs.tracking : undefined,
      title: macLike(row.name) ? r.unidentified : row.name,
      // The addresses first, MAC then IP, then what the equipment probably is.
      subtitle: [(row.macs[0] ?? "").replaceAll("-", ":").toUpperCase(), row.ips[0] ?? "",
        type ? r.probable.replace("{type}", type) : "", maker ?? "",
        // A name an identification probe obtained, proposed and never applied.
        inventoryProbeLine(row, m.panel_tasks.name_line, key => this.host.providerName(key))].filter(Boolean).join(" · "),
      chips: [chip],
    });
    shell.setNavigation(this.navigation(m));
    // Only a configured record stages a tracking whose effect is announced.
    if (kind !== "configured") this.effect?.clear();
    if (kind === "review") this.renderReview(row, m);
    else if (kind === "triage") this.renderTriage(row, m);
    else if (kind === "ignored") this.renderIgnored(row, m);
    else this.renderConfigured(row, m);
  }

  private navigation(m: TopologyMessages): ShellNavigation | undefined {
    const live = this.live();
    if (live.length < 2) return undefined;
    const index = live.indexOf(this.key);
    const language = this.host.hass()?.language;
    return {
      position: m.record.position.replace("{position}", (index + 1).toLocaleString(language))
        .replace("{total}", live.length.toLocaleString(language)),
      detail: this.handled.size ? this.plural(this.handled.size, pluralForms(m.record, "handled")) : "",
      previousLabel: m.record.previous, nextLabel: m.record.next,
      onPrevious: index > 0 ? () => this.move(-1) : undefined,
      onNext: index >= 0 && index < live.length - 1 ? () => this.move(1) : undefined,
    };
  }

  private facts(row: InventoryRow, m: TopologyMessages) {
    const r = m.record;
    const facts: {label: string; value: string; detail?: string; tone?: ShellTone}[] = [];
    // The MAC address identifies the equipment and comes first; a record lacking either says so.
    const a = m.addresses;
    facts.push(row.macs.length
      ? {label: r.fact_mac, value: row.macs.map(mac => mac.replaceAll("-", ":").toUpperCase()).join(", "),
        detail: privateAddresses(row) ? r.private_mac : undefined, tone: "warning"}
      : {label: r.fact_mac, value: a.unknown});
    facts.push({label: r.fact_address, value: row.ips.join(", ") || a.never_seen});
    // Several integrations report this new device: one record, and one answer for all of them.
    const language = this.host.hass()?.language;
    const joined = !row.node && row.reports?.length ? row.reports.length + 1 : 0;
    facts.push({label: r.fact_sources, value: this.host.sourceNames(row).join(", ") || r.none,
      detail: joined ? formatTopologyMessage(pluralText(pluralForms(r, "joined"), language, joined), language ?? "en", {count: joined}) : undefined});
    return shellFacts(facts);
  }

  private details(row: InventoryRow, m: TopologyMessages) {
    const fold = document.createElement("details");
    fold.className = "nc-fold";
    const summary = document.createElement("summary");
    const title = document.createElement("span");
    title.textContent = m.record.details;
    const hint = document.createElement("small");
    hint.textContent = m.record.details_hint;
    summary.append(title, hint);
    const evidence = document.createElement("p");
    evidence.className = "nc-field-help";
    evidence.textContent = [...row.ips, ...row.macs, ...row.trackers,
      ...(row.conflict ? [m.inventory.conflict] : []), ...(row.ip_conflict ? [m.inventory.shared_ip] : [])].join(" · ");
    fold.append(summary, evidence);
    const identity = this.host.identity(row.key);
    if (identity) fold.append(identity);
    return fold;
  }

  private async send(decision: Record<string, unknown> | (() => Promise<string | undefined>), success: () => void) {
    const m = this.host.messages();
    const shell = this.shell;
    if (!m || !shell) return;
    shell.clearBanner();
    shell.setBusy(true);
    const code = await (typeof decision === "function" ? decision() : this.host.decide(decision));
    shell.setBusy(false);
    if (code === undefined) { success(); return; }
    const r = m.record;
    console.info("[ha_network_center] Inventory decision refused: code=%s", code);
    if (code === "inventory_changed") shell.showBanner("warning", r.conflict_title, r.conflict_text);
    else if (code === "inventory_in_use") shell.showBanner("warning", r.in_use_title, r.in_use_text);
    else if (code === "existing_tracker") shell.showBanner("warning", r.conflict_title, r.existing_tracker_text);
    else if (code === "invalid_association") shell.showBanner("warning", r.conflict_title, r.invalid_association_text);
    else shell.showBanner("critical", r.failed_title, r.failed_text, {label: r.retry, onClick: () => void this.send(decision, success)});
    this.render();
  }

  /** After a triage or review decision the next record of the queue opens. */
  private advance(key: string, said: string, undo?: {label: string; onClick: () => void}) {
    const next = this.following(key);
    if (!next && !this.live().includes(key)) {
      // The queue is over and the record left the inventory with its answer: there is nothing left to
      // show here, and the outcome is told over the list.
      this.shell?.dialog.close();
      this.host.told(said);
      return;
    }
    if (next) this.show(next);
    else this.render();
    this.shell?.showResult(said, undo);
  }

  /** The next record of the queue nobody answered yet, once this one is answered or left. */
  private following(key: string) {
    this.handled.add(key);
    // A record that left with its answer is no longer among the live ones: its place in the queue remains.
    const live = new Set(this.live());
    return this.queue.slice(this.queue.indexOf(key) + 1).find(candidate => live.has(candidate) && !this.handled.has(candidate));
  }

  private show(key: string) {
    this.key = key;
    this.render();
    this.shell?.focusTitle();
  }

  /** A question left for later: the next record of the queue, which has one. */
  private later(key: string) {
    const next = this.following(key);
    if (next) this.show(next);
  }

  /** The device of a record was removed from its own window: the next record of the queue takes its place, or the dialog closes. */
  gone(key: string) {
    if (!this.shell?.open || key !== this.key) return;
    this.staged.delete(key);
    const next = this.following(key);
    // The window of the removal has told the outcome already.
    if (next) this.show(next);
    else this.shell.dialog.close();
  }

  /**
   * A new device that carries the name of a known equipment no longer seen, under an address it
   * made up: is it that equipment? Nothing is chosen in advance. "Another device" brings the usual
   * questions about a new device, and this one is not asked again for the two.
   */
  private renderKnown(row: InventoryRow, known: InventoryRow, m: TopologyMessages) {
    const k = m.known, shell = this.shell!, staged = this.stage(row);
    const language = this.host.hass()?.language ?? "en";
    const about = document.createElement("div");
    about.className = "nc-effect";
    const title = document.createElement("strong"), text = document.createElement("p");
    title.textContent = k.title;
    text.textContent = [k.text.replace("{name}", known.name),
      row.known_seen_at ? k.last_seen.replace("{when}", formatTopologyMoment(language, row.known_seen_at * 1000)) : "", k.why].filter(Boolean).join(" ");
    about.append(title, text);
    const choices = document.createElement("fieldset");
    choices.className = "nc-choices";
    const legend = document.createElement("legend");
    legend.textContent = k.question.replace("{name}", known.name);
    choices.append(legend);
    for (const [answer, name, hint] of [["same", k.same, k.same_hint], ["other", k.other, k.other_hint]] as const) {
      const box = document.createElement("div"), label = document.createElement("label"), input = document.createElement("input");
      box.className = "nc-choice";
      input.type = "radio";
      input.name = "known-" + row.key.replace(/[^\w-]/g, "");
      input.dataset.known = answer;
      input.checked = staged.known === answer;
      input.onchange = () => { staged.known = answer; this.render(); shell.body.querySelector<HTMLElement>(`[data-known="${answer}"]`)?.focus(); };
      const words = document.createElement("span"), heading = document.createElement("span"), line = document.createElement("small");
      words.className = "nc-choice-text";
      heading.textContent = name;
      line.textContent = hint;
      words.append(heading, line);
      label.append(input, words);
      box.append(label);
      choices.append(box);
    }
    shell.clearBanner();
    shell.body.replaceChildren(this.facts(row, m), about, choices, this.details(row, m));
    const last = !this.live().slice(this.live().indexOf(row.key) + 1).some(key => !this.handled.has(key));
    shell.setActions([
      // Later: the question stays in the review queue.
      {label: k.later, kind: "secondary", onClick: () => { staged.known = undefined; if (last) shell.requestClose(); else this.later(row.key); }},
      {label: m.record.save, kind: "primary", disabled: !staged.known, onClick: () => void this.send(
        () => this.host.answerKnown(row, staged.known === "same"), () => {
          if (staged.known === "other") { staged.known = undefined; this.render(); shell.focusTitle(); return; }
          this.staged.delete(row.key);
          this.advance(row.key, k.done.replace("{name}", known.name));
        })},
    ], staged.known ? "" : k.nothing_chosen);
  }

  private renderTriage(row: InventoryRow, m: TopologyMessages) {
    const known = row.known_as ? this.host.rows().find(other => other.key === row.known_as) : undefined;
    if (known) { this.renderKnown(row, known, m); return; }
    const r = m.record;
    const shell = this.shell!;
    const staged = this.stage(row);
    // Any equipment of the tree can take the device; an address several records claim is settled on them first.
    const collator = new Intl.Collator(this.host.hass()?.language, {numeric: true});
    const candidates = row.conflict ? [] : this.host.rows().filter(other => other.node && other.policy !== "ignore"
      && other.key !== row.key && other.key !== row.report_review?.owner).sort((x, y) => collator.compare(x.name, y.name));
    // An address next to one of a configured router, switch or access point: probably
    // another interface of it, offered as one press.
    const near = row.suggested_owner ? this.host.rows().find(other => other.key === row.suggested_owner) : undefined;
    if (near) {
      shell.showBanner("info", r.interface_title.replace("{name}", near.name), r.interface_text,
        {label: r.interface_action, onClick: () => void this.send(
          {report_action: "attach", key: row.key, owner: near.key}, () => this.advance(row.key,
            r.associated.replace("{name}", macLike(row.name) ? r.unidentified : row.name).replace("{target}", near.name)))});
    } else shell.clearBanner();
    const choices = document.createElement("fieldset");
    choices.className = "nc-choices";
    const legend = document.createElement("legend");
    legend.textContent = r.question_new;
    choices.append(legend);
    const name = "fate-" + row.key.replace(/[^\w-]/g, "");
    const choice = (fate: RecordFate, title: string, hint: string, detail?: HTMLElement, unavailable = false) => {
      const box = document.createElement("div");
      box.className = "nc-choice";
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.type = "radio";
      input.name = name;
      input.checked = staged.fate === fate;
      input.disabled = unavailable;
      input.onchange = () => { staged.fate = fate; this.render(); };
      const text = document.createElement("span");
      text.className = "nc-choice-text";
      const heading = document.createElement("span");
      heading.textContent = title;
      const line = document.createElement("small");
      line.textContent = hint;
      text.append(heading, line);
      label.append(input, text);
      box.append(label);
      if (detail && staged.fate === fate) box.append(detail);
      choices.append(box);
    };
    // Adding: the tracking choice and the entities to publish.
    const addDetail = document.createElement("div");
    addDetail.className = "nc-choice-detail";
    const tracking = document.createElement("div");
    tracking.className = "nc-field";
    const trackingLabel = document.createElement("span");
    trackingLabel.className = "nc-subtitle";
    trackingLabel.textContent = r.tracking;
    tracking.append(trackingLabel, shellSegmented(r.tracking, [
      {value: "supervise", label: m.inventory.supervise, effect: r.supervise_effect},
      {value: "observe", label: r.observe_short, effect: r.observe_effect},
    ], staged.policy === "supervise" ? "supervise" : "observe", value => { staged.policy = value as StagedRecord["policy"]; }));
    addDetail.append(tracking, this.entities(row, staged, m));
    choice("add", r.fate_add, r.fate_add_hint, addDetail);
    // Associating: the configured equipment this device belongs to.
    const associateDetail = document.createElement("div");
    associateDetail.className = "nc-choice-detail";
    const select = document.createElement("select");
    select.add(new Option(r.choose, ""));
    // Two devices often share a name: the address tells them apart.
    for (const other of candidates) select.add(new Option([other.name, inventoryAddress(other)].filter(Boolean).join(" · "), other.key));
    select.value = staged.target;
    select.onchange = () => { staged.target = select.value; this.render(); };
    associateDetail.append(shellField(r.associate_with, select));
    choice("associate", r.fate_associate, candidates.length ? r.fate_associate_hint
      : row.conflict ? r.invalid_association_text : r.fate_associate_none,
      associateDetail, !candidates.length);
    choice("ignore", r.fate_ignore, r.fate_ignore_hint);
    // A device something sees now would come back at once: only ignoring it keeps it out.
    const seen = [row, ...row.reports ?? []].some(part => part.seen_now?.length);
    if (seen && staged.fate === "remove") staged.fate = "add";
    if (!seen) choice("remove", m.removal.fate, m.removal.fate_hint);
    shell.body.replaceChildren(this.facts(row, m), choices, this.details(row, m));
    const last = !this.live().slice(this.live().indexOf(row.key) + 1).some(key => !this.handled.has(key));
    const label = staged.fate === "add" ? (last ? r.add : r.add_next)
      : staged.fate === "associate" ? (last ? r.associate : r.associate_next) : (last ? r.ignore : r.ignore_next);
    const target = candidates.find(other => other.key === staged.target);
    // Its own window says what the removal changes; the record stays open under it.
    if (staged.fate === "remove") {
      shell.setActions([{label: m.removal.menu, kind: "danger", onClick: () => this.host.remove(row)}]);
      return;
    }
    shell.setActions([{
      label, kind: "primary", trailingIcon: last ? undefined : "mdi:chevron-right",
      disabled: staged.fate === "associate" && !target,
      onClick: () => {
        const decision: Record<string, unknown> = {key: row.key, publish: [...staged.publish]};
        if (staged.fate === "ignore") decision.policy = "ignore";
        else if (staged.fate === "associate" && target) {
          // The device joins the equipment, which keeps its own tracking.
          decision.target = target.key;
          decision.policy = target.policy === "review" ? "observe" : target.policy;
          decision.publish = [];
        } else decision.policy = staged.policy;
        const display = macLike(row.name) ? r.unidentified : row.name;
        void this.send(decision, () => {
          const text = staged.fate === "ignore" ? r.ignored_done.replace("{name}", display)
            : staged.fate === "associate" ? r.associated.replace("{name}", display).replace("{target}", target!.name)
            : r.added.replace("{name}", display);
          console.info("[ha_network_center] Triaged an inventory device: fate=%s", staged.fate);
          this.staged.delete(row.key);
          this.advance(row.key, text);
        });
      },
    }]);
  }

  private entities(row: InventoryRow, staged: StagedRecord, m: TopologyMessages) {
    const r = m.record;
    const list = document.createElement("div");
    const title = document.createElement("span");
    title.className = "nc-subtitle";
    title.textContent = r.entities;
    list.append(title);
    list.append(...recordEntitySwitches(row, staged.publish, m, row.node ? this.host.node(row.node) : undefined,
      () => this.updateFooter()));
    return list;
  }

  private renderReview(row: InventoryRow, m: TopologyMessages) {
    const r = m.record;
    const shell = this.shell!;
    const waiting = this.pendingReports(row), report = waiting.find(item => item.key === this.asked) ?? waiting[0];
    if (!report) { this.renderConfigured(row, m); return; }
    const title = document.createElement("h3");
    title.className = "nc-section-title";
    title.textContent = r.review_question;
    const evidence = document.createElement("div");
    evidence.className = "nc-evidence";
    const sides = document.createElement("div");
    sides.className = "nc-evidence-sides";
    const side = (caption: string, name: string, line: string) => {
      const box = document.createElement("div");
      const small = document.createElement("small");
      small.textContent = caption;
      const strong = document.createElement("strong");
      strong.textContent = name;
      const detail = document.createElement("small");
      detail.textContent = line;
      box.append(small, strong, detail);
      return box;
    };
    const providers = (report.providers ?? []).map(key => this.host.providerName(key));
    sides.append(side(r.review_configured, row.name, this.host.sourceNames(row).join(", ")),
      side(r.review_reported.replace("{source}", providers.join(", ") || this.host.sourceNames(report).join(", ")),
        report.name, this.host.sourceNames({...report, providers: []}).join(", ")));
    evidence.append(sides);
    const fact = (match: boolean, text: string, value: string) => {
      const line = document.createElement("div");
      line.className = "nc-evidence-row";
      line.dataset.match = String(match);
      const label = document.createElement("span");
      label.textContent = text;
      const detail = document.createElement("span");
      detail.textContent = value;
      line.append(shellIcon(match ? "mdi:check" : "mdi:circle-outline"), label, detail);
      return line;
    };
    const macs = report.macs.filter(mac => row.macs.includes(mac));
    const ips = report.ips.filter(ip => row.ips.includes(ip));
    if (macs.length) evidence.append(fact(true, r.same_mac, macs.map(mac => mac.replaceAll("-", ":").toUpperCase()).join(", ")));
    if (ips.length) evidence.append(fact(true, r.same_ip, ips.join(", ")));
    // One sentence that is true as written: a tick never stands before a question answered "no".
    evidence.append(report.mac_group ? fact(false, r.other_claim, "") : fact(true, r.no_other_claim, ""));
    const consequences = document.createElement("div");
    consequences.className = "nc-consequences";
    const consequence = (word: string, text: string) => {
      const p = document.createElement("p");
      p.style.margin = "0";
      // The answer leads in bold; the punctuation around it follows the reader's language.
      const [before, after] = r.consequence.replace("{effect}", text).split("{answer}");
      const strong = document.createElement("strong");
      strong.textContent = word;
      p.append(before, strong, after ?? "");
      return p;
    };
    consequences.append(consequence(r.yes, r.yes_effect), consequence(r.no, r.no_effect));
    const others = this.pendingReports(row).length - 1;
    const parts: HTMLElement[] = [title, evidence, consequences];
    if (others > 0) {
      const more = document.createElement("p");
      more.className = "nc-field-help";
      more.textContent = this.plural(others, pluralForms(r, "more_reports"));
      parts.push(more);
    }
    parts.push(this.details(row, m));
    shell.body.replaceChildren(...parts);
    const answer = (action: "confirm" | "reject") => {
      void this.send({report_action: action, key: report.key, owner: row.key}, () => {
        console.info("[ha_network_center] Answered an inventory report: action=%s", action);
        const text = (action === "confirm" ? r.confirmed_done : r.rejected_done).replace("{name}", row.name);
        const undo = () => void this.send({report_action: "clear", key: report.key, owner: row.key}, () => {
          this.handled.delete(row.key);
          this.key = row.key;
          this.render();
        });
        // Another report of the same owner keeps the record open on it.
        if (this.pendingReports(this.row(row.key) ?? row).length) {
          this.render();
          this.shell?.showResult(text, {label: r.undo, onClick: undo});
        } else this.advance(row.key, text, {label: r.undo, onClick: undo});
      });
    };
    shell.setActions([
      {label: r.answer_distinct, kind: "secondary", onClick: () => answer("reject")},
      {label: r.answer_same, kind: "primary", onClick: () => answer("confirm")},
    ]);
  }

  private renderIgnored(row: InventoryRow, m: TopologyMessages) {
    const r = m.record;
    const shell = this.shell!;
    const text = document.createElement("p");
    text.className = "nc-field-help";
    text.style.fontSize = "var(--nc-font-m)";
    text.textContent = r.ignored_text;
    shell.body.replaceChildren(this.facts(row, m), text, ...this.rejection(row, m), this.details(row, m));
    shell.setActions([{label: m.removal.menu, kind: "danger", onClick: () => this.host.remove(row)},
      {label: r.unignore, kind: "secondary", onClick: () => {
        this.unignoring.add(row.key);
        this.staged.delete(row.key);
        this.render();
      }}]);
  }

  /** A record kept apart from an owner, with the way back. */
  private rejection(row: InventoryRow, m: TopologyMessages) {
    const review = row.report_review;
    if (review?.status !== "rejected") return [];
    const r = m.record;
    const owner = this.host.rows().find(item => item.key === review.owner);
    const box = document.createElement("div");
    box.className = "nc-fold";
    box.style.padding = "14px 16px";
    const title = document.createElement("p");
    title.style.margin = "0";
    title.textContent = r.rejected_from.replace("{name}", owner?.name ?? m.unknown);
    const hint = document.createElement("p");
    hint.className = "nc-field-help";
    hint.style.margin = "4px 0 0";
    hint.textContent = r.rejected_hint;
    const back = document.createElement("button");
    back.type = "button";
    back.className = "nc-button";
    back.dataset.kind = "quiet";
    back.style.paddingInline = "0";
    back.textContent = r.revisit;
    back.onclick = () => void this.send({report_action: "clear", key: row.key, owner: review.owner}, () => this.render());
    box.append(title, hint, back);
    return [box];
  }

  private renderConfigured(row: InventoryRow, m: TopologyMessages) {
    const r = m.record;
    const shell = this.shell!;
    const staged = this.stage(row);
    const parts: HTMLElement[] = [this.facts(row, m)];
    const tracking = document.createElement("div");
    tracking.className = "nc-field";
    const title = document.createElement("span");
    title.className = "nc-section-title";
    title.textContent = r.tracking;
    const effect = document.createElement("p");
    effect.className = "nc-field-help";
    const effects = {supervise: r.supervise_effect, observe: r.observe_effect, ignore: r.ignore_effect};
    // An equipment that carries others cannot be ignored, and the window says so before the
    // choice is made.
    const carried = row.node ? this.host.carried(row.node) : 0;
    const describe = () => { effect.textContent = effects[staged.policy] + (carried ? " · " + r.in_use_text : ""); };
    describe();
    tracking.append(title, shellSegmented(r.tracking, [
      {value: "supervise", label: m.inventory.supervise},
      {value: "observe", label: r.observe_short},
      {value: "ignore", label: m.inventory.ignore, unavailable: carried > 0 && row.policy !== "ignore"},
    ], staged.policy, value => {
      staged.policy = value as StagedRecord["policy"];
      describe();
      this.updateFooter();
    }), effect);
    parts.push(tracking);
    if (row.node) parts.push(this.entities(row, staged, m));
    const reports = row.reports ?? [];
    if (reports.length) {
      const list = document.createElement("div");
      const heading = document.createElement("span");
      heading.className = "nc-section-title";
      heading.textContent = r.reports;
      list.append(heading);
      for (const report of reports) {
        const line = document.createElement("div");
        line.className = "nc-report-row";
        const text = document.createElement("span");
        const name = document.createElement("span");
        const providers = (report.providers ?? []).map(key => this.host.providerName(key));
        name.textContent = [report.name, ...providers].join(" · ");
        const status = document.createElement("small");
        const confirmed = report.report_review?.status === "confirmed";
        const shared = report.macs.some(mac => row.macs.includes(mac));
        status.textContent = [confirmed ? r.confirmed : r.pending, shared ? r.same_mac_short : ""].filter(Boolean).join(" · ");
        text.append(name, status);
        line.append(text);
        const button = (label: string, kind: ShellAction["kind"], action: string) => {
          const element = document.createElement("button");
          element.type = "button";
          element.className = "nc-button";
          element.dataset.kind = kind;
          element.textContent = label;
          element.onclick = () => void this.send({report_action: action, key: report.key, owner: row.key}, () => {
            this.render();
            this.shell?.showResult(action === "reject" ? r.rejected_done.replace("{name}", row.name)
              : r.confirmed_done.replace("{name}", row.name), {label: r.undo, onClick: () =>
              void this.send({report_action: "clear", key: report.key, owner: row.key}, () => this.render())});
          });
          return element;
        };
        if (confirmed) line.append(button(r.dissociate, "quiet", "reject"));
        else line.append(button(r.no, "quiet", "reject"), button(r.answer_same, "secondary", "confirm"));
        list.append(line);
      }
      parts.push(list);
    }
    parts.push(...this.rejection(row, m));
    if (row.node) {
      const compare = document.createElement("button");
      compare.type = "button";
      compare.className = "nc-button";
      compare.dataset.kind = "secondary";
      compare.style.alignSelf = "flex-start";
      compare.textContent = r.compare;
      compare.onclick = () => this.host.compare(row);
      // The record and the equipment form are one step away, not a search away.
      const open = document.createElement("button");
      open.type = "button";
      open.className = "nc-button";
      open.dataset.kind = "quiet";
      open.classList.add("nc-record-open");
      open.textContent = m.incident_text.open_record;
      const nodeId = row.node;
      open.onclick = () => this.host.openNode(nodeId);
      const links = document.createElement("div");
      links.className = "nc-record-links";
      // Opened from the record itself, the window has no record to send the reader to.
      links.append(compare, ...(this.fromRecord ? [] : [open]));
      parts.push(links);
    }
    parts.push(this.details(row, m));
    shell.body.replaceChildren(...parts);
    this.updateFooter();
  }

  /** The footer of a configured record follows its staged changes. */
  private updateFooter() {
    const m = this.host.messages();
    const row = this.row();
    const shell = this.shell;
    if (!m || !row || !shell) return;
    const kind = this.kind(row);
    if (kind === "triage") return;
    const r = m.record;
    const staged = this.stage(row);
    const count = this.changes(row, staged);
    if (!count) this.warnedClose = false;
    // A tracking that waits behind Save says what it will do to the equipment and its incident.
    const hass = this.host.hass();
    if (hass && row.node && kind === "configured" && staged.policy !== (row.policy === "review" ? "observe" : row.policy)) {
      this.effect?.ask(hass, m, row.node, {tracking: staged.policy}, {name: row.name, tracking: staged.policy});
    } else this.effect?.clear();
    shell.setActions([
      ...(count ? [{label: r.discard, kind: "quiet" as const, onClick: () => {
        this.staged.delete(row.key);
        this.unignoring.delete(row.key);
        this.warnedClose = false;
        shell.clearBanner();
        this.render();
      }}] : []),
      {label: r.save, kind: "primary", disabled: !count, onClick: () => {
        void this.send({key: row.key, policy: staged.policy, publish: [...staged.publish]}, () => {
          console.info("[ha_network_center] Saved an inventory record: changes=%d", count);
          this.staged.delete(row.key);
          this.unignoring.delete(row.key);
          this.warnedClose = false;
          this.render();
          this.shell?.showResult(r.saved);
        });
      }},
    ], count ? this.plural(count, pluralForms(r, "changes")) : "");
  }
}
