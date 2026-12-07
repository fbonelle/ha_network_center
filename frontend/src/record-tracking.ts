// The "Tracking and reports" tab of an equipment record: how the equipment is tracked, the
// entities it publishes and the reports attached to it. It reads and writes the equipment's
// inventory row, so a choice made here and one made in the inventory are the same choice.
// Tracking and entities are staged until Save; a report is answered at once, with Undo.

interface RecordTrackingHost {
  messages(): TopologyMessages | undefined;
  language(): string;
  /** The inventory row of a configured equipment, once the inventory was read. */
  row(nodeId: string): InventoryRow | undefined;
  /** Reads the inventory when it was not read yet; false when it could not be read. */
  read(): Promise<boolean>;
  /** Sends one decision; resolves with the error code when it was refused. */
  decide(decision: Record<string, unknown>): Promise<string | undefined>;
  providerName(key: string): string;
  node(nodeId: string): TopologyNode | undefined;
  /** How many records are declared under this equipment. */
  carried(nodeId: string): number;
  /** Opens the comparison that merges this equipment with another configured record. */
  merge(row: InventoryRow): void;
}

class RecordTracking {
  readonly element = document.createElement("section");
  private nodeId = "";
  private staged?: {policy: Exclude<InventoryPolicy, "review">; publish: Set<InventoryRole>};
  private reading = 0;
  private failed = false;
  private notice?: {text: string; tone: "result" | "warning"; undo?: () => void};
  private busy = false;
  // Leaving the record with staged choices is held once, with a warning; the second time abandons them.
  private warnedLeave = false;
  // What the tab was last drawn from: the same equipment and row are not drawn again.
  private drawn = "";

  constructor(private host: RecordTrackingHost) {
    this.element.className = "record-tracking";
  }

  /** Shows the tab for this equipment; staged choices belong to one equipment and leave with it. */
  show(nodeId: string) {
    if (nodeId !== this.nodeId) {
      this.nodeId = nodeId;
      this.staged = undefined;
      this.notice = undefined;
      this.failed = false;
      this.warnedLeave = false;
      this.drawn = "";
    }
    // The record asks for the tab at each of its renderings: an unchanged row keeps what is
    // on screen, with its focus and its staged choices.
    const row = this.host.row(nodeId);
    const signature = JSON.stringify([nodeId, this.host.language(), row ?? this.failed, this.host.carried(nodeId)]);
    if (signature === this.drawn && this.element.childElementCount) return;
    this.drawn = signature;
    this.render();
    if (!row && !this.failed) void this.read(nodeId);
  }

  /**
   * Whether leaving this equipment's record must wait: true the first time staged choices
   * would be lost, with a warning in the bar of the tab; the same gesture again abandons them.
   */
  hold(nodeId: string) {
    const m = this.host.messages();
    const row = nodeId === this.nodeId ? this.host.row(nodeId) : undefined;
    if (!m || !row || !this.changes(row)) return false;
    if (this.warnedLeave) {
      // The warning was given: leaving goes through, and the choices leave with the record.
      this.staged = undefined;
      this.warnedLeave = false;
      this.drawn = "";
      console.debug("[ha_network_center] Abandoned the staged tracking choices of a record");
      return false;
    }
    this.warnedLeave = true;
    this.notice = undefined;
    this.footer(row, m);
    console.debug("[ha_network_center] Held the record for its staged tracking choices");
    return true;
  }

  private async read(nodeId: string) {
    const reading = ++this.reading;
    const read = await this.host.read();
    if (reading !== this.reading || nodeId !== this.nodeId) return;
    this.failed = !read || !this.host.row(nodeId);
    this.drawn = "";
    this.show(nodeId);
  }

  private stage(row: InventoryRow) {
    this.staged ??= {policy: row.policy === "review" ? "observe" : row.policy, publish: new Set(row.publish)};
    return this.staged;
  }

  private changes(row: InventoryRow) {
    const staged = this.staged;
    if (!staged) return 0;
    let count = staged.policy !== row.policy ? 1 : 0;
    for (const role of ["presence", "band", "access_point"] as const) if (staged.publish.has(role) !== row.publish.includes(role)) count++;
    return count;
  }

  private async send(decision: Record<string, unknown>, success: () => void) {
    const m = this.host.messages();
    if (!m || this.busy) return;
    const r = m.record;
    this.busy = true;
    this.notice = undefined;
    this.render();
    const code = await this.host.decide(decision);
    this.busy = false;
    if (code === undefined) {
      success();
    } else {
      console.info("[ha_network_center] Tracking tab decision refused: code=%s", code);
      const text = code === "inventory_changed" ? r.conflict_text : code === "inventory_in_use" ? r.in_use_text
        : code === "existing_tracker" ? r.existing_tracker_text : code === "invalid_association" ? r.invalid_association_text
        : r.failed_text;
      this.notice = {text, tone: "warning"};
      // A refusal for a change of the inventory means the row was read again: the choices
      // are staged again from it.
      if (code === "inventory_changed") this.staged = undefined;
    }
    this.render();
  }

  private render() {
    const m = this.host.messages();
    if (!m) return;
    const r = m.record;
    const row = this.host.row(this.nodeId);
    if (!row) {
      // An inventory that cannot be read is said as such, with the way to read it again:
      // nothing was refused, since nothing was sent.
      const waiting = document.createElement("p");
      waiting.setAttribute("role", "status");
      waiting.textContent = this.failed ? r.unreadable_text : m.loading;
      this.element.replaceChildren(waiting);
      if (this.failed) {
        const retry = document.createElement("button");
        retry.type = "button";
        retry.className = "nc-button";
        retry.dataset.kind = "secondary";
        retry.textContent = r.retry;
        retry.onclick = () => {
          this.failed = false;
          this.drawn = "";
          this.show(this.nodeId);
        };
        this.element.append(retry);
      }
      return;
    }
    const staged = this.stage(row);
    const parts: HTMLElement[] = [];
    const heading = (text: string) => {
      const title = document.createElement("h4");
      title.className = "nc-section-title";
      title.textContent = text;
      return title;
    };
    // Tracking: an equipment that carries others cannot be ignored, and the tab says so
    // before the choice is made.
    const carried = this.host.carried(this.nodeId);
    const effects = {supervise: r.supervise_effect, observe: r.observe_effect, ignore: r.ignore_effect};
    const effect = document.createElement("p");
    effect.className = "nc-field-help";
    const describe = () => { effect.textContent = effects[staged.policy] + (carried ? " · " + r.in_use_text : ""); };
    describe();
    parts.push(heading(r.tracking), shellSegmented(r.tracking, [
      {value: "supervise", label: m.inventory.supervise},
      {value: "observe", label: r.observe_short},
      {value: "ignore", label: m.inventory.ignore, unavailable: carried > 0 && row.policy !== "ignore"},
    ], staged.policy, value => {
      staged.policy = value as Exclude<InventoryPolicy, "review">;
      describe();
      this.touched(row, m);
    }), effect);
    // Entities published in Home Assistant.
    const switches = recordEntitySwitches(row, staged.publish, m, this.host.node(this.nodeId), () => this.touched(row, m));
    if (switches.length) parts.push(heading(r.entities), ...switches);
    // Reports attached to this equipment, each with its answer.
    const reports = row.reports ?? [];
    if (reports.length) {
      parts.push(heading(r.reports));
      for (const report of reports) {
        const line = document.createElement("div");
        line.className = "nc-report-row";
        const text = document.createElement("span");
        const name = document.createElement("span");
        name.textContent = [report.name, ...(report.providers ?? []).map(key => this.host.providerName(key))].join(" · ");
        const status = document.createElement("small");
        const confirmed = report.report_review?.status === "confirmed";
        const shared = report.macs.some(mac => row.macs.includes(mac));
        status.textContent = [confirmed ? r.confirmed : r.pending, shared ? r.same_mac_short : ""].filter(Boolean).join(" · ");
        text.append(name, status);
        line.append(text);
        const answer = (label: string, kind: string, action: string) => {
          const button = document.createElement("button");
          button.type = "button";
          button.className = "nc-button";
          button.dataset.kind = kind;
          button.textContent = label;
          button.disabled = this.busy;
          button.onclick = () => void this.send({report_action: action, key: report.key, owner: row.key}, () => {
            this.notice = {tone: "result",
              text: (action === "reject" ? r.rejected_done : r.confirmed_done).replace("{name}", row.name),
              undo: () => void this.send({report_action: "clear", key: report.key, owner: row.key}, () => { this.notice = undefined; })};
          });
          return button;
        };
        if (confirmed) line.append(answer(r.dissociate, "quiet", "reject"));
        else line.append(answer(r.no, "quiet", "reject"), answer(r.answer_same, "secondary", "confirm"));
        parts.push(line);
      }
    }
    const merge = document.createElement("button");
    merge.type = "button";
    merge.className = "nc-button";
    merge.dataset.kind = "secondary";
    merge.textContent = r.compare;
    merge.onclick = () => this.host.merge(row);
    const links = document.createElement("div");
    links.className = "nc-record-links";
    links.append(merge);
    parts.push(links);
    const bar = document.createElement("div");
    bar.className = "record-tracking-bar";
    this.element.replaceChildren(...parts, bar);
    this.footer(row, m);
  }

  /** A choice was changed: a warning given on the way out is over, and the next attempt warns again. */
  private touched(row: InventoryRow, m: TopologyMessages) {
    this.warnedLeave = false;
    this.footer(row, m);
  }

  /** The bar under the tab: what was just done, or the staged changes with Discard and Save. */
  private footer(row: InventoryRow, m: TopologyMessages) {
    const bar = this.element.querySelector<HTMLElement>(".record-tracking-bar");
    if (!bar) return;
    const r = m.record;
    const count = this.changes(row);
    const button = (label: string, kind: string, action: () => void, disabled = false) => {
      const element = document.createElement("button");
      element.type = "button";
      element.className = "nc-button";
      element.dataset.kind = kind;
      element.textContent = label;
      element.disabled = disabled || this.busy;
      element.onclick = action;
      return element;
    };
    const status = document.createElement("span");
    status.setAttribute("role", "status");
    status.dataset.tone = this.notice?.tone ?? "";
    bar.replaceChildren(status);
    if (!count) this.warnedLeave = false;
    if (count) {
      const changes = formatTopologyMessage(
        new Intl.PluralRules(this.host.language()).select(count) === "one" ? r.changes_one : r.changes_other,
        this.host.language(), {count: count.toLocaleString(this.host.language())});
      // Held on the way out: the bar says why, in place of the count of changes.
      if (this.warnedLeave) status.dataset.tone = "warning";
      status.textContent = this.warnedLeave ? r.unsaved_title + " · " + r.unsaved_leave_text : changes;
      bar.append(button(r.discard, "quiet", () => { this.staged = undefined; this.notice = undefined; this.render(); }),
        button(r.save, "primary", () => {
          const staged = this.stage(row);
          void this.send({key: row.key, policy: staged.policy, publish: [...staged.publish]}, () => {
            console.info("[ha_network_center] Saved the tracking of a record: changes=%d", count);
            this.staged = undefined;
            this.notice = {text: r.saved, tone: "result"};
          });
        }));
    } else if (this.notice) {
      status.textContent = this.notice.text;
      const undo = this.notice.undo;
      if (undo) bar.append(button(r.undo, "quiet", undo));
    }
    bar.hidden = !count && !this.notice;
  }
}
