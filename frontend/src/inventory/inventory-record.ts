// The record of one inventory row, opened from a review list. A new device is a triage
// question with three answers; a pending report is the question "is it the same device?"
// with its evidence side by side; an ignored device says what ignoring means, and shows its
// tracking on its way back. The tracking of an equipment the network holds a record of is a tab
// of that record: this window is for what has no record to show.
// Each record keeps one way to commit: the primary action of its footer. The queue is the
// filtered list as it stood when the dialog opened, so a decision that moves a row to
// another category never breaks Previous and Next.

type RecordKind = "triage" | "review" | "configured" | "ignored";
type RecordFate = "add" | "associate" | "ignore";

interface InventoryRecordHost {
  rows(): InventoryRow[];
  /** Reads the inventory again; whether it could be read. */
  read(): Promise<boolean>;
  messages(): TopologyMessages | undefined;
  hass(): TopologyHass | undefined;
  /** Sends one decision; resolves with the error code when it was refused. */
  decide(decision: Record<string, unknown>): Promise<string | undefined>;
  /** Whether a new device is the equipment the inventory proposes; resolves with the refusal code. */
  answerKnown(row: InventoryRow, same: boolean): Promise<string | undefined>;
  /** Takes apart a device an equipment gathers; resolves with the refusal code. */
  separate(row: InventoryRow, part: GatheredDevice): Promise<string | undefined>;
  /** Names the last association, or its end, while it can be undone. */
  undoToken(): string | undefined;
  /** Undoes it; resolves with the refusal code. */
  undoAnswer(token: string): Promise<string | undefined>;
  sourceNames(row: InventoryRow): string[];
  providerName(key: string): string;
  compare(row: InventoryRow): void;
  /** Opens the window that removes the device of a row, or its record. */
  remove(row: InventoryRow): void;
  /** How many records are declared under this equipment. */
  carried(nodeId: string): number;
  /** The published row of a configured equipment, when the topology holds it. */
  node(nodeId: string): TopologyNode | undefined;
  identity(key: string): IdentityBlock | undefined;
  /** Tells the outcome of an answer whose record left with it, over the list the window gave way to. */
  told(text: string, follow?: {label: string; onClick: () => void}): void;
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

class InventoryRecordDialog extends TrackingView {
  private shell?: DialogShell;
  private queue: string[] = [];
  private handled = new Set<string>();
  private category: InventoryCategory = "known";
  // The report whose line opened the record: its question is asked first.
  private asked = "";
  constructor(host: InventoryRecordHost, private parent: () => Node) { super(host); }

  protected get surface() { return this.shell; }
  protected get shown() { return this.isOpen; }
  protected get idleSave() { return true; }
  protected focusTop() { this.shell?.focusTitle(); }
  protected tracks(row: InventoryRow) { return this.kind(row) === "configured"; }

  /** The row an answer was taken back for asks again, in the window when it is still open. */
  protected undone(key: string) {
    const shell = this.isOpen ? this.shell : undefined, r = this.host.messages()!.record;
    this.handled.delete(key);
    if (shell && this.row(key)) { this.show(key); shell.showResult(r.undone); }
    else this.host.told(r.undone);
  }

  get isOpen() { return !!this.shell?.open; }
  get current() { return this.key; }

  open(queue: string[], key: string, category: InventoryCategory, unignore = false, asked = "") {
    const m = this.host.messages();
    if (!m) return;
    this.queue = queue.length ? queue : [key];
    this.handled.clear();
    this.staged.clear();
    this.unignoring.clear();
    // Asked from the list of ignored devices, the record opens on the way back.
    if (unignore) this.unignoring.add(key);
    this.category = category;
    this.asked = asked;
    this.key = key;
    this.separating = "";
    this.refused = undefined;
    this.forgetDetails(true);
    const shell = this.ensureShell(m);
    this.render();
    shell.show(this.parent());
    shell.focusTitle();
    console.debug("[ha_network_center] Opened an inventory record: kind=%s, queue=%d", this.kind(this.row()!), this.queue.length);
  }

  close() { if (this.shell?.open) this.shell.dialog.close(); }

  /** Closes for another record an address names, as its own close button does, then goes on. */
  leave(onward: () => void) {
    if (this.shell?.open) this.shell.requestClose(onward); else onward();
  }

  private ensureShell(m: TopologyMessages) {
    if (!this.shell) {
      this.shell = new DialogShell("inventory-record", m.record.close);
      this.effect = new SettingEffect(this.shell);
      this.shell.onClosed = () => {
        const key = this.key;
        this.staged.clear();
        this.forgetDetails(true);
        this.shell?.clearBanner();
        this.host.closed(key);
      };
      // What waits may be on another record of the queue than the one in view: that one is shown before asking.
      this.shell.draft = {changed: () => this.waiting().length > 0, words: () => this.host.messages()!.record, reveal: () => {
        const waiting = this.waiting();
        if (!waiting.includes(this.key)) this.show(waiting[0]);
      }};
    }
    return this.shell;
  }

  /** The records of the queue that hold something not saved: a tracking, or an identity. */
  private waiting() {
    return this.host.rows().filter(row => this.dirty(row.key) || this.typing(row.key)).map(row => row.key);
  }

  /**
   * An answer about a device to sort may take its record away, and an identity typed for it and not
   * saved with it: the reader says first what becomes of it. A tracking is the answer itself.
   */
  protected send(decision: Record<string, unknown> | (() => Promise<string | undefined>), success: () => void) {
    const row = this.row(), shell = this.shell;
    if (!row || !shell || this.tracks(row) || !this.typing(row.key)) return super.send(decision, success);
    shell.ask(this.host.messages()!.record, () => {
      this.forget(row.key);
      this.render();
      void super.send(decision, success);
    });
    return Promise.resolve();
  }

  private kind(row: InventoryRow): RecordKind {
    if (this.category === "duplicates" && pendingReports(row).length) return "review";
    if (!row.node && row.policy === "review") return "triage";
    if (row.policy === "ignore" && !this.unignoring.has(row.key)) return "ignored";
    return "configured";
  }

  private pendingReports(row: InventoryRow) { return pendingReports(row); }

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
    this.refused = undefined;
    this.shell?.clearBanner();
    this.render();
    this.shell?.focusTitle();
  }

  /** Called by the list after each refresh, so an open record follows the new data. */
  refresh() { if (this.shell?.open) this.render(); }

  protected render() {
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
    // The state, as the list names it, then where the device is and who sees it.
    const state: ShellChip = kind === "review" ? {text: r.chip_review, tone: "warning"} : kind === "triage" ? {text: m.workflow.to_sort, tone: "info"}
      : {text: r.chip_ignored, tone: "neutral"};
    const seen = this.host.sourceNames(row);
    shell.setHeader({
      icon: {triage: "mdi:devices", review: "mdi:help-network-outline", configured: "mdi:lan-connect", ignored: "mdi:eye-off-outline"}[kind],
      tone: kind === "review" ? "warning" : "info",
      title: macLike(row.name) ? r.unidentified : row.name,
      // What identifies the device, then what it probably is.
      subtitle: [row.macs.map(macLabel).join(", "),
        type ? fillText(r.probable, {type}) : "", maker ?? "",
        // A name an identification probe obtained, proposed and never applied.
        inventoryProbeLine(row, m.panel_tasks.name_line, key => this.host.providerName(key))].filter(Boolean).join(" · "),
      chips: [state, ...(row.ips.length ? [{text: row.ips.join(", ")}] : []), ...(privateAddresses(row) ? [{text: r.private_mac, tone: "warning" as const}] : []),
        ...(seen.length ? [{text: m.inventory_list.seen + " " + seen.join(" · ")}] : [])],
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
      position: fillText(m.record.position, {position: (index + 1).toLocaleString(language),
        total: live.length.toLocaleString(language)}),
      detail: this.handled.size ? this.plural(this.handled.size, pluralForms(m.record, "handled")) : "",
      previousLabel: m.record.previous, nextLabel: m.record.next,
      onPrevious: index > 0 ? () => this.move(-1) : undefined,
      onNext: index >= 0 && index < live.length - 1 ? () => this.move(1) : undefined,
    };
  }

  /** After a triage or review decision the next record of the queue opens. */
  private advance(key: string, said: string, undo?: {label: string; onClick: () => void}) {
    const next = this.following(key);
    if (!next && !this.live().includes(key)) {
      // The queue is over and the record left the inventory with its answer: there is nothing left to
      // show here, and the outcome is told over the list.
      this.shell?.requestClose();
      this.host.told(said, undo);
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
    this.separating = "";
    this.refused = undefined;
    this.shell?.clearBanner();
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
    this.forget(key);
    const next = this.following(key);
    // The window of the removal has told the outcome already.
    if (next) this.show(next);
    else this.shell.requestClose();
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
    text.textContent = [fillText(k.text, {name: known.name}),
      row.known_seen_at ? fillText(k.last_seen, {when: formatTopologyMoment(language, row.known_seen_at * 1000)}) : "", k.why].filter(Boolean).join(" ");
    about.append(title, text);
    const choices = document.createElement("fieldset");
    choices.className = "nc-choices";
    const legend = document.createElement("legend");
    legend.textContent = fillText(k.question, {name: known.name});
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
    this.banner();
    replaceShown(shell.body, [about, choices, this.details(row, m)]);
    const last = !this.live().slice(this.live().indexOf(row.key) + 1).some(key => !this.handled.has(key));
    shell.setActions([
      this.removing(row, m),
      // Later: the question stays in the review queue.
      {label: k.later, kind: "secondary", onClick: () => { staged.known = undefined; if (last) shell.requestClose(); else this.later(row.key); }},
      {label: m.record.save, kind: "primary", disabled: !staged.known, onClick: () => void this.send(
        () => this.host.answerKnown(row, staged.known === "same"), () => {
          if (staged.known === "other") { staged.known = undefined; this.render(); shell.focusTitle(); return; }
          this.staged.delete(row.key);
          this.advance(row.key, fillText(k.done, {name: known.name}));
        })},
    ], staged.known ? "" : k.nothing_chosen);
  }

  /** The banner of a new device: why its last answer was refused, else what the inventory proposes, whose command stays at hand. */
  private banner(proposal?: ShellBanner) {
    // A question about what is not saved stays until it gets its answer; this banner comes back with the editing.
    if (this.shell!.questioned) return;
    const said = this.refused ?? proposal;
    if (said) this.shell!.showBanner(said.tone, said.title, said.text, ...[said.action ?? proposal?.action].filter(action => !!action));
    else this.shell!.clearBanner();
  }

  /** The removal, in sight under every question about a new device: its own window says what it changes, and offers to ignore one something still sees. */
  private removing(row: InventoryRow, m: TopologyMessages): ShellAction {
    return {label: m.removal.menu, kind: "danger", onClick: () => this.host.remove(row)};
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
    this.banner(near && {tone: "info", title: fillText(r.interface_title, {name: near.name}), text: r.interface_text,
      action: {label: r.interface_action, onClick: () => void this.send(
        {report_action: "attach", key: row.key, owner: near.key}, () => this.advance(row.key,
          fillText(r.associated, {name: macLike(row.name) ? r.unidentified : row.name, target: near.name}), this.undoing(row.key)))}});
    const choices = document.createElement("fieldset");
    choices.className = "nc-choices";
    const legend = document.createElement("legend");
    legend.textContent = r.question_new;
    choices.append(legend);
    // Several integrations report this new device: one record, and one answer for all of them.
    const language = this.host.hass()?.language ?? "en", joined = row.reports?.length ? row.reports.length + 1 : 0;
    if (joined) {
      const together = document.createElement("p");
      together.className = "nc-field-help";
      together.textContent = formatTopologyMessage(pluralText(pluralForms(r, "joined"), language, joined), language, {count: joined});
      choices.append(together);
    }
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
    // An answer or a list chosen draws the question again: the control just used keeps the focus.
    replaceShown(shell.body, [choices, this.details(row, m)]);
    const last = !this.live().slice(this.live().indexOf(row.key) + 1).some(key => !this.handled.has(key));
    const label = staged.fate === "add" ? (last ? r.add : r.add_next)
      : staged.fate === "associate" ? (last ? r.associate : r.associate_next) : (last ? r.ignore : r.ignore_next);
    const target = candidates.find(other => other.key === staged.target);
    // Later: the device stays among those to sort, and the next one opens.
    const later: ShellAction = {label: m.known.later, kind: "secondary", onClick: () => {
      this.staged.delete(row.key);
      if (last) shell.requestClose(); else this.later(row.key);
    }};
    shell.setActions([this.removing(row, m), later, {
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
          const text = staged.fate === "ignore" ? fillText(r.ignored_done, {name: display})
            : staged.fate === "associate" ? fillText(r.associated, {name: display, target: target!.name})
            : fillText(r.added, {name: display});
          console.info("[ha_network_center] Triaged an inventory device: fate=%s", staged.fate);
          this.staged.delete(row.key);
          this.advance(row.key, text, this.undoing(row.key));
        });
      },
    }]);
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
      side(fillText(r.review_reported, {source: providers.join(", ") || this.host.sourceNames(report).join(", ")}),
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
    if (macs.length) evidence.append(fact(true, r.same_mac, macs.map(macLabel).join(", ")));
    if (ips.length) evidence.append(fact(true, r.same_ip, ips.join(", ")));
    // One sentence that is true as written: a tick never stands before a question answered "no".
    evidence.append(report.mac_group ? fact(false, r.other_claim, "") : fact(true, r.no_other_claim, ""));
    const consequences = document.createElement("div");
    consequences.className = "nc-consequences";
    const consequence = (word: string, text: string) => {
      const p = document.createElement("p");
      p.style.margin = "0";
      // The answer leads in bold; the punctuation around it follows the reader's language.
      const [before, after] = fillText(r.consequence, {effect: text}).split("{answer}");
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
    replaceShown(shell.body, parts);
    const answer = (action: "confirm" | "reject") => {
      void this.send({report_action: action, key: report.key, owner: row.key}, () => {
        console.info("[ha_network_center] Answered an inventory report: action=%s", action);
        const text = fillText(action === "confirm" ? r.confirmed_done : r.rejected_done, {name: row.name});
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
    replaceShown(shell.body, [text, ...this.rejection(row, m), this.details(row, m)]);
    shell.setActions([this.removing(row, m),
      {label: r.unignore, kind: "secondary", onClick: () => {
        this.unignoring.add(row.key);
        this.staged.delete(row.key);
        this.render();
      }}]);
  }

}
