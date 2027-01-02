// The tracking and the reports of one inventory row: its tracking, the entities it publishes,
// the devices it gathers and the reports attached to it, each with its answer. One drawing for
// two places: the window of the inventory, for a row the network holds no record of (an ignored
// device on its way back), and the tab of an equipment's record. Changes wait behind Save, which
// says what it will do before it is pressed.

interface StagedRecord {
  fate: RecordFate;
  policy: Exclude<InventoryPolicy, "review">;
  target: string;
  publish: Set<InventoryRole>;
  /** What the row held when it was drawn last: what the reader did not change follows the row. */
  read: {policy: InventoryPolicy; publish: InventoryRole[]};
  /** The answer to "is it this equipment?", nothing until it is given. */
  known?: "same" | "other";
}

/** The entities an equipment may publish. */
const recordRoles: readonly InventoryRole[] = ["presence", "band", "access_point"];

abstract class TrackingView {
  protected effect?: SettingEffect;
  protected key = "";
  protected staged = new Map<string, StagedRecord>();
  protected unignoring = new Set<string>();
  // The device about to be taken apart, by its addresses: its line says what that changes and asks.
  protected separating = "";
  constructor(protected host: InventoryRecordHost) {}

  /** Where the row is drawn now, when it is. */
  protected abstract get surface(): ShellSurface | undefined;
  /** Whether that surface is in view: an answer that comes back to a closed one is told elsewhere. */
  protected abstract get shown(): boolean;
  /** Whether Save stands there while nothing waits: a tab offers it once something does. */
  protected abstract get idleSave(): boolean;
  /** Draws the row again, after an answer or a new reading of the inventory. */
  protected abstract render(): void;
  /** Gives the focus to the top of the drawing, once an answer drew it again. */
  protected abstract focusTop(): void;
  /** Whether the row is shown as a tracking, whose changes wait behind Save. */
  protected abstract tracks(row: InventoryRow): boolean;
  /** An answer was taken back: shows the row it concerned again, and says so. */
  protected abstract undone(key: string): void;
  /** The changes that waited were saved; `ignored` when they take the equipment out of the network. */
  protected saved(_row: InventoryRow, _ignored: boolean) {
    this.render();
    this.surface?.showResult(this.host.messages()!.record.saved);
  }

  protected row(key = this.key) { return this.host.rows().find(item => item.key === key); }

  protected stage(row: InventoryRow): StagedRecord {
    let staged = this.staged.get(row.key);
    if (!staged) {
      // Observe is the default of a new device: it never opens an incident.
      const policy = row.policy === "review" ? "observe" : row.policy;
      staged = {fate: "add", policy: this.unignoring.has(row.key) ? "observe" : policy, target: "", publish: new Set(row.publish),
        read: {policy: row.policy, publish: row.publish}};
      this.staged.set(row.key, staged);
    }
    return staged;
  }

  /**
   * The row changed since it was drawn (its tracking set from the list of devices, another window,
   * a reading): what the reader did not touch takes what the row holds now, so that Save never
   * proposes, nor writes, a choice nobody made here.
   */
  protected follow(row: InventoryRow, staged: StagedRecord) {
    const {read} = staged;
    if (staged.policy === read.policy && row.policy !== "review") staged.policy = row.policy;
    for (const role of recordRoles) {
      if (staged.publish.has(role) !== read.publish.includes(role)) continue;
      if (row.publish.includes(role)) staged.publish.add(role); else staged.publish.delete(role);
    }
    staged.read = {policy: row.policy, publish: row.publish};
  }

  /** Whether changes of a row wait behind Save. */
  protected dirty(key = this.key) {
    const row = this.row(key);
    if (!row) return false;
    const staged = this.staged.get(row.key);
    if (!staged || !this.tracks(row)) return false;
    return this.changes(row, staged) > 0;
  }

  protected changes(row: InventoryRow, staged: StagedRecord) {
    const original = new Set(row.publish);
    let count = staged.policy !== (row.policy === "review" ? "observe" : row.policy) ? 1 : 0;
    for (const role of recordRoles) if (staged.publish.has(role) !== original.has(role)) count++;
    return count;
  }

  protected plural(count: number, forms: PluralForms) {
    const language = this.host.hass()?.language;
    return fillText(pluralText(forms, language, count),
      {count: count.toLocaleString(language)});
  }

  // The details of the record in view, unfolded or not, and of each other one an identity is being typed in.
  private kept = new Map<string, {m: TopologyMessages; fold: HTMLDetailsElement; evidence: HTMLElement; identity?: IdentityBlock}>();

  /** The details of a record. Drawn again, the same record keeps them as they are, but for the addresses it has now. */
  protected details(row: InventoryRow, m: TopologyMessages) {
    let kept = this.kept.get(row.key);
    if (!kept || (kept.m !== m && !this.typing(row.key))) {
      this.kept.delete(row.key);
      this.forgetDetails();
      kept = {m, ...this.detailsOf(row, m)};
      this.kept.set(row.key, kept);
    }
    kept.evidence.textContent = [...row.ips, ...row.macs.map(macLabel), ...row.trackers,
      ...(row.conflict ? [m.inventory.conflict] : []), ...(row.ip_conflict ? [m.inventory.shared_ip] : [])].join(" · ");
    return kept.fold;
  }

  /** Whether an identity typed for a record waits to be saved. */
  protected typing(key = this.key) { return !!this.kept.get(key)?.identity?.waiting(); }

  /** Another record, or the same one opened anew, starts from what is saved, unless an identity typed in it still waits; `all` keeps none. */
  protected forgetDetails(all = false) {
    for (const key of [...this.kept.keys()]) if (all || !this.typing(key)) this.kept.delete(key);
  }

  /** What was not saved of a record is given up: its tracking, and the identity typed for it. */
  protected forget(key: string) {
    this.staged.delete(key);
    this.unignoring.delete(key);
    this.kept.delete(key);
  }

  private detailsOf(row: InventoryRow, m: TopologyMessages) {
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
    fold.append(summary, evidence);
    const identity = this.host.identity(row.key);
    if (identity) fold.append(identity.element);
    return {fold, evidence, identity};
  }

  /** Why the last answer was refused. A window whose question draws its own banner says it again at each drawing, until the next answer or another record. */
  protected refused?: ShellBanner;

  private refuse(shell: ShellSurface, said: ShellBanner) {
    this.refused = said;
    shell.showBanner(said.tone, said.title, said.text, ...(said.action ? [said.action] : []));
    this.render();
  }

  protected async send(decision: Record<string, unknown> | (() => Promise<string | undefined>), success: () => void) {
    const m = this.host.messages();
    const shell = this.surface;
    if (!m || !shell) return;
    this.refused = undefined;
    shell.clearBanner();
    shell.setBusy(true);
    const code = await (typeof decision === "function" ? decision() : this.host.decide(decision));
    shell.setBusy(false);
    if (code === undefined) { success(); return; }
    const r = m.record;
    console.info("[ha_network_center] Inventory decision refused: code=%s", code);
    this.refuse(shell, code === "inventory_changed" ? {tone: "warning", title: r.conflict_title, text: r.conflict_text}
      : code === "inventory_in_use" ? {tone: "warning", title: r.in_use_title, text: r.in_use_text}
      : code === "existing_tracker" ? {tone: "warning", title: r.conflict_title, text: r.existing_tracker_text}
      : code === "invalid_association" ? {tone: "warning", title: r.conflict_title, text: r.invalid_association_text}
      : {tone: "critical", title: r.failed_title, text: r.failed_text, action: {label: r.retry, onClick: () => void this.send(decision, success)}});
  }

  /** The way back from the association just made, or from its end: the record of `key` then asks again. */
  protected undoing(key: string) {
    const token = this.host.undoToken(), m = this.host.messages();
    return token && m ? {label: m.record.undo, onClick: () => void this.takeBack(token, key)} : undefined;
  }

  private async takeBack(token: string, key: string) {
    const surface = this.shown ? this.surface : undefined, r = this.host.messages()!.record;
    this.refused = undefined;
    surface?.clearBanner();
    surface?.setBusy(true);
    const code = await this.host.undoAnswer(token);
    surface?.setBusy(false);
    if (code !== undefined) {
      if (!surface) { this.host.told(r.not_undone); return; }
      const changed = code === "settings_changed" || code === "not_found";
      this.refuse(surface, {tone: "warning", title: changed ? r.not_undone : r.failed_title, text: changed ? "" : r.failed_text});
      return;
    }
    this.undone(key);
  }

  protected entities(row: InventoryRow, staged: StagedRecord, m: TopologyMessages) {
    const r = m.record;
    const list = document.createElement("div");
    const title = document.createElement("span");
    title.className = "nc-subtitle";
    title.textContent = r.entities;
    // What a switch does, and that turning it off hides nothing here.
    const hint = document.createElement("p");
    hint.className = "nc-field-help";
    hint.textContent = r.entities_hint;
    list.append(title, hint);
    list.append(...recordEntitySwitches(row, staged.publish, m, row.node ? this.host.node(row.node) : undefined,
      () => this.updateFooter()));
    return list;
  }

  /** The devices an equipment gathers, each with the way to take it apart. */
  protected gathered(row: InventoryRow, gathered: GatheredDevice[], m: TopologyMessages) {
    const r = m.record;
    const list = document.createElement("div");
    const heading = document.createElement("span");
    heading.className = "nc-section-title";
    heading.textContent = r.gathered;
    list.append(heading);
    for (const part of gathered) {
      const id = part.macs.join(), addresses = part.macs.map(macLabel).join(", ");
      const named = part.name && !macLike(part.name) ? part.name : addresses;
      if (this.separating === id) { list.append(this.separation(row, part, named, addresses, m)); continue; }
      const line = document.createElement("div");
      line.className = "nc-report-row";
      const text = document.createElement("span"), name = document.createElement("span"), detail = document.createElement("small");
      const providers = [...new Set((row.reports ?? []).filter(report => part.keys.includes(report.key)).flatMap(report => report.providers ?? []))];
      name.textContent = [named, ...providers.map(key => this.host.providerName(key))].join(" · ");
      detail.textContent = [part.by_hand ? r.gathered_by_you : part.kind === "own" ? r.gathered_own : part.kind === "address" ? r.gathered_address : "",
        named === addresses ? "" : addresses].filter(Boolean).join(" · ");
      text.append(name, detail);
      const button = document.createElement("button");
      button.type = "button";
      button.className = "nc-button";
      button.dataset.kind = "quiet";
      button.dataset.separate = id;
      button.textContent = r.separate;
      button.setAttribute("aria-label", r.separate + " " + named);
      button.onclick = () => {
        this.separating = id;
        this.render();
        this.surface?.body.querySelector<HTMLElement>(".nc-separation button")?.focus();
      };
      line.append(text, button);
      list.append(line);
    }
    return list;
  }

  /** What taking a device apart changes, said in place of its line before it is done. */
  protected separation(row: InventoryRow, part: GatheredDevice, named: string, addresses: string, m: TopologyMessages) {
    const r = m.record;
    const box = document.createElement("div");
    box.className = "nc-separation";
    box.setAttribute("role", "group");
    const title = document.createElement("strong");
    title.id = "nc-separation-title";
    title.textContent = fillText(r.separate_question, {name: named});
    box.setAttribute("aria-labelledby", title.id);
    const lines = [fillText(r.separate_effect, {category: m.workflow.to_sort}), fillText(r.separate_gives, {name: row.name, addresses})].map(text => {
      const line = document.createElement("p");
      line.textContent = text;
      return line;
    });
    const actions = document.createElement("div");
    const action = (label: string, kind: ShellAction["kind"], onClick: () => void) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "nc-button";
      button.dataset.kind = kind;
      button.textContent = label;
      button.onclick = onClick;
      actions.append(button);
    };
    action(r.separate_keep, "quiet", () => {
      this.separating = "";
      this.render();
      this.surface?.body.querySelector<HTMLElement>('[data-separate="' + CSS.escape(part.macs.join()) + '"]')?.focus();
    });
    action(r.dissociate, "primary", () => void this.send(() => this.host.separate(row, part), () => {
      this.separating = "";
      this.render();
      this.focusTop();
      this.surface?.showResult(fillText(r.separated, {name: named, target: row.name}), this.undoing(row.key));
    }));
    box.append(title, ...lines, actions);
    return box;
  }

  /** A record kept apart from an owner, with the way back. */
  protected rejection(row: InventoryRow, m: TopologyMessages) {
    const review = row.report_review;
    if (review?.status !== "rejected") return [];
    const r = m.record;
    const owner = this.host.rows().find(item => item.key === review.owner);
    const box = document.createElement("div");
    box.className = "nc-fold";
    box.style.padding = "14px 16px";
    const title = document.createElement("p");
    title.style.margin = "0";
    title.textContent = fillText(r.rejected_from, {name: owner?.name ?? m.unknown});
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

  protected renderConfigured(row: InventoryRow, m: TopologyMessages) {
    const r = m.record;
    const shell = this.surface!;
    const staged = this.stage(row);
    this.follow(row, staged);
    const parts: HTMLElement[] = [];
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
    // Who sees the equipment, then the devices it gathers and the reports attached to it.
    const sources = this.host.sourceNames(row);
    if (sources.length) {
      const seen = document.createElement("div"), heading = document.createElement("span"), names = document.createElement("p");
      seen.className = "nc-seen-sources";
      heading.className = "nc-section-title";
      heading.textContent = m.inventory_list.seen;
      names.textContent = sources.join(" · ");
      seen.append(heading, names);
      parts.push(seen);
    }
    const gathered = row.gathered ?? [], parted = new Set(gathered.flatMap(part => part.keys));
    if (gathered.length) parts.push(this.gathered(row, gathered, m));
    // A report that tells of a device listed above leaves with it.
    const reports = (row.reports ?? []).filter(report => !parted.has(report.key));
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
        name.textContent = [listedName(report.name), ...providers].join(" · ");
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
            this.surface?.showResult(action === "reject" ? fillText(r.rejected_done, {name: row.name})
              : fillText(r.confirmed_done, {name: row.name}), {label: r.undo, onClick: () =>
              void this.send({report_action: formerAnswer(report), key: report.key, owner: row.key}, () => this.render())});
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
      compare.className = "nc-link";
      compare.textContent = r.compare;
      compare.onclick = () => this.host.compare(row);
      const links = document.createElement("div");
      links.className = "nc-record-links";
      links.append(compare);
      parts.push(links);
    }
    parts.push(this.details(row, m));
    // An answer or a new reading draws the tracking again: the control in use keeps the focus.
    replaceShown(shell.body, parts);
    this.updateFooter();
  }

  /** The actions of a tracking follow its staged changes: nothing to save, nothing but a quiet Save. */
  protected updateFooter() {
    const m = this.host.messages();
    const row = this.row();
    const shell = this.surface;
    if (!m || !row || !shell) return;
    if (!this.tracks(row)) return;
    const r = m.record;
    const staged = this.stage(row);
    const count = this.changes(row, staged);
    // A tracking that waits behind Save says what it will do to the equipment and its incident.
    const hass = this.host.hass();
    if (hass && row.node && staged.policy !== (row.policy === "review" ? "observe" : row.policy)) {
      this.effect?.ask(hass, m, row.node, {tracking: staged.policy}, {name: row.name, tracking: staged.policy});
    } else this.effect?.clear();
    if (!count && !this.idleSave) { shell.setActions([]); return; }
    shell.setActions([
      ...(count ? [{label: r.discard, kind: "quiet" as const, onClick: () => {
        this.staged.delete(row.key);
        this.unignoring.delete(row.key);
        shell.clearBanner();
        this.render();
      }}] : []),
      {label: r.save_tracking, kind: "primary", disabled: !count, onClick: () => {
        const save = () => void this.send({key: row.key, policy: staged.policy, publish: [...staged.publish]}, () => {
          console.info("[ha_network_center] Saved an inventory record: changes=%d", count);
          this.staged.delete(row.key);
          this.unignoring.delete(row.key);
          this.saved(row, staged.policy === "ignore" && row.policy !== "ignore");
        });
        // An equipment that is ignored leaves the network, and its record with it: an identity typed there would go too.
        if (staged.policy === "ignore" && this.typing(row.key)) shell.ask(r, () => { this.kept.delete(row.key); save(); }); else save();
      }},
    ], count ? this.plural(count, pluralForms(r, "changes")) : "");
  }
}

/**
 * The tracking and the reports of an equipment, as a tab of its record. The inventory is read
 * again each time the tab comes into view, so that it shows what a decision is checked against;
 * what was read before is shown meanwhile.
 */
class TrackingTab extends TrackingView {
  readonly element = document.createElement("section");
  private readonly shell = new ShellSurface(this.element);
  private node = "";
  // The reading asked when the tab came into view: under way, or failed.
  private reading?: "under way" | "failed";

  constructor(host: InventoryRecordHost) {
    super(host);
    this.element.className = "record-tracking";
    const [banner, body, ...foot] = this.shell.parts, held = document.createElement("div");
    // What was done, what saving will do and Save stay in sight at the foot of the tab.
    held.className = "record-tracking-foot";
    held.append(...foot);
    this.element.append(banner, body, held);
    this.effect = new SettingEffect(this.shell);
    this.shell.draft = {changed: () => this.dirty() || this.typing(), discard: () => { this.forget(this.key); this.render(); }, words: () => this.host.messages()!.record};
  }

  /** Shows the tracking of an equipment; the first time it comes into view, reads the inventory again. */
  show(nodeId: string) {
    if (nodeId !== this.node) {
      // Another equipment: what was said of the former one is said no more. The same one, back in
      // view, keeps the word about its unsaved changes.
      if (this.row()?.node !== nodeId) {
        this.separating = "";
        this.shell.clearBanner();
        this.shell.clearResult();
      }
      this.node = nodeId;
      void this.read();
    }
    this.render();
  }

  /** The tab is no longer in view: it reads the inventory again when it comes back. */
  leave() { this.node = ""; }

  /** The record closed: opened anew, its details start from what is saved. */
  closed() {
    this.leave();
    this.forgetDetails();
  }

  /** Follows a new reading of the inventory, or another language, while the tab is in view. */
  refresh() { if (this.shown) this.render(); }

  /**
   * Goes on once the record may leave; returns whether it went at once. A tracking and an identity
   * not saved are asked about first. Those of another equipment stay with it, for when it is back.
   */
  leaveRecord(onward: () => void) { return this.shell.leave(onward); }

  /** Gives the focus to the question about what is not saved, once the tab is in view. */
  focusQuestion() { this.shell.focusQuestion(); }

  protected get surface() { return this.shell; }
  protected get shown() { return this.element.isConnected; }
  protected get idleSave() { return false; }
  protected tracks() { return true; }
  protected focusTop() { this.shell.body.querySelector<HTMLElement>('[aria-checked="true"]')?.focus({preventScroll: true}); }

  protected undone() {
    this.render();
    this.shell.showResult(this.host.messages()!.record.undone);
  }

  /** An equipment that is ignored leaves the network, and its record with it: the outcome is told over the page. */
  protected saved(row: InventoryRow, ignored: boolean) {
    if (ignored) this.host.told(fillText(this.host.messages()!.record.ignored_done, {name: row.name}));
    else super.saved(row, ignored);
    this.focusTop();
  }

  private async read() {
    const node = this.node;
    if (this.reading === "failed") this.shell.clearBanner();
    this.reading = "under way";
    const read = await this.host.read();
    // The reader went to another equipment or another tab meanwhile, which has its own reading.
    if (node !== this.node) return;
    this.reading = read ? undefined : "failed";
    this.render();
  }

  protected render() {
    const m = this.host.messages();
    if (!m) return;
    const row = this.host.rows().find(item => item.node === this.node), failed = this.reading === "failed";
    if (failed) this.shell.showBanner("warning", m.record.unreadable_text, "", {label: m.record.retry, onClick: () => {
      void this.read();
      this.render();
    }});
    if (row) {
      this.key = row.key;
      this.renderConfigured(row, m);
      return;
    }
    // Nothing read yet, or nothing that can be: the banner says the latter.
    const waiting = document.createElement("p");
    waiting.className = "nc-field-help";
    waiting.setAttribute("role", "status");
    waiting.textContent = this.reading === "under way" ? m.loading : failed ? "" : m.record.removed;
    this.effect?.clear();
    this.shell.body.replaceChildren(waiting);
    this.shell.setActions([]);
  }
}
