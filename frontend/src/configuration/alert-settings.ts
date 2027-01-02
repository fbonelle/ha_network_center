// Configuration › Notifications: who is told and when, everything that is notified (what stops
// answering, the Internet access, a backbone address, a new device, the summary of the week), then
// the rules of the other equipment. Everything but the rules is saved as it changes. The same
// section opens as a window over Administration, the inventory or a record, so a click never leaves a tab.

interface AlertValues {
  targets: string[]; quiet_start: string | null; quiet_end: string | null; outage: boolean; outage_minutes: number;
  internet: boolean; internet_minutes: number; accepted: boolean;
  /** The summary sent every week: whether, on which day (Monday is 0) and at which hour. */
  week: boolean; week_day: number; week_hour: number;
  /** The equipment told without a rule: the backbone and the critical ones. */
  important: string[];
}

interface AlertSettingsHost {
  hass(): TopologyHass | undefined;
  snapshot(): Snapshot | undefined;
  messages(): TopologyMessages;
  language(): string;
  timeZone(): string | undefined;
  openNode(nodeId: string): void;
  showToast(text: string): void;
}

/** How one send ended: accepted by the service, refused, without an answer, or its recipient not there. */
type SendOutcome = "delivered" | "failed" | "timeout" | "unavailable";
/** The last automatic send and the last test, each on its own: a test never stands for an alert. */
interface LastSends {
  automatic: {at: number; purpose: string; outcome: SendOutcome} | null;
  test: {at: number; results: Record<string, SendOutcome>} | null;
}

/** The name of a notification entity as Home Assistant shows it. */
function recipientName(hass: TopologyHass | undefined, id: string) {
  return String(hass?.states?.[id]?.attributes?.friendly_name ?? id);
}

/** The recipients of an alert in the reader's words: their names, or Home Assistant without any. */
function recipientNames(hass: TopologyHass | undefined, language: string, targets: string[]) {
  return targets.length ? listText(language, targets.map(id => recipientName(hass, id))) : "Home Assistant";
}

/** Whether the alerts turned on reach nobody outside Home Assistant while nobody said that is enough. */
function alertsStayLocal(snapshot: Snapshot) {
  const alerts = snapshot.alert_settings;
  return !!alerts && !alerts.targets.length && !alerts.accepted && (alerts.outage || alerts.internet);
}

/** Whether a sensor tells the state of the Internet access. */
function internetWatched(snapshot: Snapshot | undefined) {
  return !!snapshot?.wan && snapshot.wan.status !== "not_configured";
}

class AlertSettingsSection {
  readonly element = document.createElement("div");
  private who = document.createElement("section");
  private what = document.createElement("section");
  private shown = "";
  private sends?: LastSends;
  /** Whether the last sends could not be read: the section says so and offers to try again. */
  private unread = false;
  /** An answer older than the last request, or than the last test, is given up. */
  private reading = 0;
  private testing = false;
  private listed = false;
  /** Whether the recipients of the notification of new devices are being chosen. */
  private picking = false;

  constructor(private host: AlertSettingsHost, private rules: AlertRulesList) {
    this.element.className = "nc-alerts";
    this.who.className = this.what.className = "nc-settings-block";
    this.element.append(this.who, this.what, this.rules.element);
    // An alert may have left, or a rule changed elsewhere, since the section was last in view.
    onArrival(this.element, () => {
      void this.readSends();
      void this.rules.load();
    });
  }

  /** The line of the section in the list of sections: who is told, and the silent hours. */
  summary() {
    const m = this.host.messages(), alerts = this.host.snapshot()?.alert_settings;
    if (!alerts) return "";
    const quiet = alerts.quiet_start && alerts.quiet_end
      ? fillText(m.alert_rules.quiet, {start: clockText(this.host.language(), alerts.quiet_start),
        end: clockText(this.host.language(), alerts.quiet_end)}) : "";
    return [alerts.targets.length ? recipientNames(this.host.hass(), this.host.language(), alerts.targets) : m.alerts.summary_none,
      quiet].filter(Boolean).join(" · ");
  }

  update() {
    const hass = this.host.hass(), snapshot = this.host.snapshot(), alerts = snapshot?.alert_settings;
    if (!hass || !alerts) return;
    this.rules.update(this.host.messages(), this.host.language());
    // Drawn again only when what it shows changed: a refresh never closes an open list nor takes a field from the reader.
    const shown = JSON.stringify([alerts, snapshot.address_alert, internetWatched(snapshot), this.recipients(), this.sends, this.unread, this.testing, this.listed, this.host.language(),
      snapshot.network_controls?.discovery_notifications, snapshot.discovery_settings?.targets, this.picking]);
    if (shown === this.shown) return;
    const root = this.element.getRootNode() as Document | ShadowRoot;
    const focused = root.activeElement as HTMLElement | null;
    const kept = focused && this.element.contains(focused) ? focused.dataset.control : undefined;
    this.shown = shown;
    this.drawWho(alerts);
    this.drawWhat(alerts);
    // The control just used keeps the focus through the redraw its own answer causes; a recipient
    // that was just taken out leaves it to the next one, else to the list that adds one, and that
    // list to a recipient once it has nobody left to offer.
    if (kept) [kept, kept.replace(/-remove$/, ""), kept + "-remove"].map(name => this.element.querySelector<HTMLElement>(`[data-control="${name}"]:not([hidden])`))
      .find(control => control)?.focus({preventScroll: true});
  }

  private redraw() {
    this.shown = "";
    this.update();
  }

  private async readSends() {
    const hass = this.host.hass();
    if (!hass) return;
    const reading = ++this.reading;
    let sends: LastSends | undefined;
    try {
      sends = await hass.callWS<LastSends>({type: "ha_network_center/delivery_status"});
    } catch (error) {
      console.warn("[ha_network_center] The last sends could not be read: code=%s", requestErrorCode(error));
    }
    if (reading !== this.reading) return;
    this.unread = !sends;
    this.sends = sends ?? this.sends;
    this.update();
  }

  private recipients() {
    const hass = this.host.hass();
    return Object.keys(hass?.states ?? {}).filter(id => id.startsWith("notify."))
      .map(id => [id, recipientName(hass, id)] as const)
      .sort((a, b) => a[1].localeCompare(b[1], this.host.language()) || a[0].localeCompare(b[0]));
  }

  /** Saves what changed; a refusal is told and the section shows the values in force again. */
  async save(change: Partial<{recipient: {entity_id: string; chosen: boolean}; quiet: string[] | null; outage: boolean; outage_minutes: number;
    internet: boolean; internet_minutes: number; week: boolean; week_day: number; week_hour: number}>, command = "set_alerts") {
    const hass = this.host.hass();
    if (!hass) return;
    try {
      await hass.callWS({type: "ha_network_center/" + command, ...change});
      console.debug("[ha_network_center] Alert settings saved: fields=%s", Object.keys(change).join(","));
    } catch (error) {
      console.warn("[ha_network_center] Alert settings refused: code=%s", requestErrorCode(error));
      this.host.showToast(this.host.messages().settings.alert_address_failed);
      this.redraw();
    }
  }

  private title(text: string) {
    const title = document.createElement("h4");
    title.append(text, " ", saveModeLabel("now", this.host.messages().settings.save_now));
    return title;
  }

  /** A line of a card: what it is and what it does on the left, its controls on the right. */
  private row(title: string, hint: string, ...controls: HTMLElement[]) {
    const row = document.createElement("div");
    row.className = "nc-alert-row";
    const text = document.createElement("span");
    text.className = "nc-switch-text";
    const name = document.createElement("span");
    name.textContent = title;
    const line = document.createElement("small");
    line.textContent = hint;
    text.append(name, line);
    const side = document.createElement("span");
    side.className = "nc-alert-controls";
    side.append(...controls);
    row.append(text, side);
    return {row, text};
  }

  private button(label: string, onClick: () => void, control: string) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "nc-button";
    button.dataset.kind = "secondary";
    button.dataset.control = control;
    button.textContent = label;
    button.onclick = onClick;
    return button;
  }

  /**
   * The recipients chosen, as removable chips, and the list of the other notification entities of
   * Home Assistant: ``change`` is told which one is added or taken out. ``control`` names the list,
   * so that it keeps the focus through the redraw its own answer causes.
   */
  private picker(chosen: string[], control: string, change: (id: string, added: boolean) => void): [HTMLElement, HTMLSelectElement] {
    const m = this.host.messages();
    const chips = document.createElement("span");
    chips.className = "recipient-chips";
    for (const id of chosen) {
      const chip = document.createElement("span");
      chip.className = "recipient-chip";
      chip.title = id;
      const remove = document.createElement("button");
      remove.type = "button";
      remove.textContent = "×";
      remove.dataset.control = control + "-remove";
      const name = recipientName(this.host.hass(), id);
      remove.setAttribute("aria-label", fillText(m.discovery.remove_target, {name}));
      remove.onclick = () => change(id, false);
      chip.append(name, remove);
      chips.append(chip);
    }
    const add = document.createElement("select");
    add.dataset.control = control;
    add.setAttribute("aria-label", m.discovery.add_target);
    add.add(new Option(m.discovery.add_target, ""));
    for (const [id, name] of this.recipients()) if (!chosen.includes(id)) add.add(new Option(name === id ? id : name + " · " + id, id));
    add.hidden = add.options.length === 1;
    add.onchange = () => { if (add.value) change(add.value, true); };
    return [chips, add];
  }

  private drawWho(alerts: AlertValues) {
    const a = this.host.messages().alerts;
    // One recipient at a time, on the list in force: a second change made before the first shows never undoes it.
    const [chosen, add] = this.picker(alerts.targets, "add", (id, added) => void this.save({recipient: {entity_id: id, chosen: added}}));
    const recipients = this.row(a.recipients, a.recipients_hint, chosen, add).row;
    recipients.classList.add("nc-alert-recipients");

    this.who.replaceChildren(this.title(a.who_title), recipients, this.quietRow(alerts), this.deliveryRow(alerts));
    if (add.hidden && !alerts.targets.length) {
      // No notification entity exists: the list would be empty without saying why.
      const none = document.createElement("small");
      none.className = "nc-field-help";
      none.textContent = a.no_entity;
      recipients.after(none);
    }
  }

  /**
   * The silent hours: two lists of half hours, in the reader's 12 or 24 hours, saved together once
   * both are chosen. No start, or no end, means no silent hours. An hour a rule form or a backup
   * wrote between two half hours stays in the list.
   */
  private quietRow(alerts: AlertValues) {
    const a = this.host.messages().alerts, language = this.host.language();
    const hours = Array.from({length: 48}, (_, half) => String(half >> 1).padStart(2, "0") + (half % 2 ? ":30" : ":00"));
    const list = (value: string | null, label: string, control: string) => {
      const select = document.createElement("select");
      select.dataset.control = control;
      select.setAttribute("aria-label", a.quiet + " · " + label);
      select.add(new Option(a.quiet_none, ""));
      for (const hour of [...new Set([...hours, ...(value ? [value] : [])])].sort()) select.add(new Option(clockText(language, hour), hour));
      select.value = value ?? "";
      return select;
    };
    const start = list(alerts.quiet_start, a.quiet_from, "quiet-start"), end = list(alerts.quiet_end, a.quiet_to, "quiet-end");
    const change = () => {
      if (!start.value || !end.value) {
        if (alerts.quiet_start) void this.save({quiet: null});
        return;
      }
      if (start.value === end.value) {
        this.host.showToast(a.quiet_same);
        return;
      }
      void this.save({quiet: [start.value, end.value]});
    };
    start.onchange = end.onchange = change;
    const separator = document.createElement("span");
    separator.className = "nc-alert-word";
    separator.textContent = a.quiet_to;
    return this.row(a.quiet, a.quiet_hint, start, separator, end).row;
  }

  /** The last automatic send, the last test with what each recipient answered, and a test of every recipient chosen. */
  private deliveryRow(alerts: AlertValues) {
    const m = this.host.messages(), s = m.settings;
    const row = document.createElement("div");
    row.className = "nc-alert-row";
    const said = document.createElement("div");
    said.className = "nc-field-help nc-last-sends";
    const line = (text: string) => {
      const item = document.createElement("span");
      item.textContent = text;
      said.append(item);
    };
    if (this.unread) {
      line(m.alerts.unread);
      const again = inventoryButton(m.panel_tasks.retry, () => void this.readSends());
      again.dataset.control = "sends";
      said.append(again);
    }
    if (this.sends) {
      const {automatic, test} = this.sends;
      line(automatic ? fillText(s.last_delivery, {outcome: this.outcome(automatic.outcome), when: this.when(automatic.at)}) : s.no_delivery);
      if (test) {
        line(this.testText(test));
        const answers = document.createElement("ul");
        const names = Object.entries(test.results).map(([id, outcome]) => [recipientName(this.host.hass(), id), outcome] as const);
        for (const [name, outcome] of names.sort((a, b) => a[0].localeCompare(b[0], this.host.language()))) {
          const answer = document.createElement("li");
          answer.textContent = name + " · " + this.outcome(outcome);
          answers.append(answer);
        }
        said.append(answers);
        line(m.alerts.test_meaning);
      }
    }
    row.append(said);
    if (alerts.targets.length) {
      const send = this.button(s.test_send, () => void this.test(alerts.targets), "test");
      // Busy rather than disabled: the command keeps the focus while the recipients answer.
      if (this.testing) send.setAttribute("aria-disabled", "true");
      row.append(send);
    }
    return row;
  }

  private outcome(outcome: SendOutcome) {
    const m = this.host.messages(), s = m.settings;
    return {delivered: s.outcome_delivered, failed: s.outcome_failed, timeout: s.outcome_timeout, unavailable: m.alerts.outcome_unavailable}[outcome]
      ?? s.outcome_failed;
  }

  private when(at: number) {
    return formatTopologyNearMoment(this.host.language(), at * 1000, this.host.messages().addresses.moment_at, this.host.timeZone());
  }

  /** One test in one sentence: how many of its recipients accepted it, whoever answered first. */
  private testText(test: NonNullable<LastSends["test"]>) {
    const a = this.host.messages().alerts, answers = Object.values(test.results), language = this.host.language();
    const accepted = answers.filter(outcome => outcome === "delivered").length;
    return fillText(accepted === answers.length ? a.test_all : accepted ? a.test_some : a.test_none,
      {when: this.when(test.at), accepted: accepted.toLocaleString(language), count: answers.length.toLocaleString(language)});
  }

  /** Writes to every recipient as one test. What the backend did not answer is said as such, never as sent nor as shown elsewhere. */
  private async test(targets: string[]) {
    const hass = this.host.hass();
    if (!hass || this.testing) return;
    this.testing = true;
    this.update();
    let said = this.host.messages().alerts.test_unanswered;
    try {
      const {test} = await hass.callWS<{test: NonNullable<LastSends["test"]>}>({
        type: "ha_network_center/test_notification", entity_ids: targets, message: this.host.messages().settings.test_message});
      if (this.sends) this.sends = {...this.sends, test};
      said = this.testText(test);
      console.info("[ha_network_center] Test notification answered: recipients=%d", targets.length);
    } catch (error) {
      console.warn("[ha_network_center] Test notification request failed: code=%s", requestErrorCode(error));
    }
    this.testing = false;
    this.host.showToast(said);
    this.update();
    // Both are read again, and an answer asked before this test is given up: an unanswered request may have reached the recipients.
    await this.readSends();
  }

  private drawWhat(alerts: AlertValues) {
    const m = this.host.messages(), a = m.alerts, language = this.host.language();
    const count = alerts.important.length;
    const outage = this.alertRow(a.outage, count ? fillText(pluralText(pluralForms(a, "outage_hint"), language, count),
      {count: count.toLocaleString(language)}) : a.outage_none, "outage", alerts.outage, alerts.outage_minutes);
    this.what.replaceChildren(this.title(a.what_title), outage.row);
    if (count) this.listImportant(alerts.important, outage.text);
    // Without a sensor of the Internet access the switch is on and nothing can come of it: the line says so.
    this.what.append(this.alertRow(a.internet, internetWatched(this.host.snapshot()) ? a.internet_hint
      : fillText(a.internet_none, {section: m.settings.sections.sources}), "internet", alerts.internet, alerts.internet_minutes).row);
    this.what.append(this.addressRow(), ...this.discoveryRows());
    // The same setting as under the summary itself, in the Journal.
    this.what.append(weekReportRow(m.journal.system.names.week_report, fillText(m.week.send_hint, {names: recipientNames(this.host.hass(), language, alerts.targets)}),
      m, language, alerts, change => void this.save(change)));
    // What is notified whatever is set here, so that nothing sent comes as a surprise.
    const also = document.createElement("div"), text = document.createElement("span");
    also.className = "nc-alert-row";
    text.className = "nc-field-help";
    text.textContent = a.also;
    also.append(text);
    this.what.append(also);
  }

  /**
   * A new device found by a discovery. Its switch is the one Home Assistant shows among the
   * controls of the integration; its recipients are its own, which the common ones do not
   * replace: the list that chooses them opens under the line.
   */
  private discoveryRows(): HTMLElement[] {
    const m = this.host.messages(), a = m.alerts, snapshot = this.host.snapshot();
    const targets = snapshot?.discovery_settings?.targets ?? [];
    const row = shellSwitchRow(a.discovery, fillText(a.discovery_hint, {what: m.network_control_hints.discovery_notifications,
      names: recipientNames(this.host.hass(), this.host.language(), targets)}), snapshot?.network_controls?.discovery_notifications === true,
      enabled => void this.save({key: "discovery_notifications", enabled} as Record<string, unknown>, "set_network_control"));
    const toggle = row.querySelector<HTMLElement>(".nc-switch")!;
    toggle.dataset.control = "discovery";
    const pick = this.button(a.discovery_recipients, () => { this.picking = !this.picking; this.update(); }, "discovery-recipients");
    pick.setAttribute("aria-expanded", String(this.picking));
    const side = document.createElement("span");
    side.className = "nc-alert-controls";
    side.append(pick);
    toggle.before(side);
    if (!this.picking) return [row];
    const editor = document.createElement("div"), hint = document.createElement("p");
    editor.className = "recipient-editor";
    hint.className = "display-hint";
    hint.textContent = a.discovery_recipients_hint;
    editor.append(hint, ...this.picker(targets, "discovery-add", (id, added) =>
      void this.save({setting: "recipient", entity_id: id, enabled: added} as Record<string, unknown>, "set_discovery_setting")));
    return [row, editor];
  }

  /** The names behind the count of important equipment, each opening its record. */
  private listImportant(ids: string[], text: HTMLElement) {
    const m = this.host.messages(), language = this.host.language();
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "nc-link";
    toggle.dataset.control = "important";
    toggle.setAttribute("aria-expanded", String(this.listed));
    toggle.textContent = this.listed ? m.workshop.hide_list
      : fillText(pluralText(pluralForms(m.workshop, "show_list"), language, ids.length), {count: ids.length.toLocaleString(language)});
    toggle.onclick = () => { this.listed = !this.listed; this.update(); };
    text.append(toggle);
    if (!this.listed) return;
    const names = new Map((this.host.snapshot()?.nodes ?? []).map(node => [node.node_id, node.name]));
    const list = document.createElement("ul");
    list.className = "nc-todo-list";
    for (const id of ids.filter(id => names.has(id)).sort((x, y) => names.get(x)!.localeCompare(names.get(y)!, language, {numeric: true}))) {
      const item = document.createElement("li"), open = document.createElement("button");
      open.type = "button";
      open.className = "nc-link";
      open.textContent = names.get(id)!;
      open.onclick = () => this.host.openNode(id);
      item.append(open);
      list.append(item);
    }
    this.what.append(list);
  }

  /** An alert that needs no rule: its delay in minutes and its switch, each saved as it changes. */
  private alertRow(title: string, hint: string, key: "outage" | "internet", enabled: boolean, minutes: number) {
    const m = this.host.messages(), a = m.alerts, language = this.host.language();
    const delay = document.createElement("label");
    delay.className = "nc-alert-delay";
    const before = document.createElement("span");
    before.className = "nc-alert-word";
    before.textContent = a.after;
    const input = document.createElement("input");
    input.type = "number";
    input.min = "1";
    input.max = "1440";
    input.step = "1";
    input.value = String(minutes);
    input.disabled = !enabled;
    input.dataset.control = key + "-minutes";
    input.setAttribute("aria-label", title + " · " + a.after);
    const unit = document.createElement("span");
    unit.className = "nc-alert-word";
    unit.textContent = timeUnitName(language, "minute");
    delay.append(before, input, unit);
    input.onchange = () => {
      const value = Number(input.value);
      if (!input.value.trim() || !Number.isInteger(value) || value < 1 || value > 1440) {
        const range = (amount: number) => typedAmount(language, amount, "minute");
        this.host.showToast(fillText(m.settings.invalid, {low: range(1), high: range(1440)}));
        input.value = String(minutes);
        return;
      }
      if (value !== minutes) void this.save({[key + "_minutes"]: value});
    };
    const row = shellSwitchRow(title, hint, enabled, value => void this.save({[key]: value}));
    const toggle = row.querySelector<HTMLElement>(".nc-switch")!;
    toggle.dataset.control = key;
    toggle.before(delay);
    return {row, text: row.querySelector<HTMLElement>(".nc-switch-text")!};
  }

  /** The alert on a backbone address change; a recipient of its own, set before, stays until it is given up. */
  private addressRow() {
    const m = this.host.messages(), a = m.alerts;
    const alert = this.host.snapshot()?.address_alert ?? {enabled: false, target: null};
    const own = alert.target ? " " + fillText(a.address_own, {name: recipientName(this.host.hass(), alert.target)}) : "";
    const row = shellSwitchRow(a.address, a.address_hint + own, alert.enabled,
      enabled => void this.save({enabled} as Record<string, unknown>, "set_address_alert"));
    row.querySelector<HTMLElement>(".nc-switch")!.dataset.control = "address";
    if (alert.target) {
      const common = document.createElement("button");
      common.type = "button";
      common.className = "nc-link";
      common.dataset.control = "address-common";
      common.textContent = a.address_common;
      common.onclick = () => void this.save({target: null} as Record<string, unknown>, "set_address_alert");
      row.querySelector(".nc-switch-text")!.append(common);
    }
    return row;
  }
}

const alertStyles = `
  /* Configuration › Alerts: what each line does on the left, its controls on the right. */
  .nc-alerts {display:grid;grid-template-columns:minmax(0,1fr);gap:16px;min-width:0}
  .nc-alerts h4 {margin:0;font-size:var(--nc-font-l);font-weight:500}
  .nc-alert-row,.nc-alerts .nc-switch-row {display:flex;flex-wrap:wrap;align-items:center;gap:8px 16px;padding:12px 0;border:0;
    border-top:1px solid var(--divider-color)}
  .nc-alert-row > .nc-switch-text,.nc-alerts .nc-switch-row > .nc-switch-text {flex:1 1 16rem;min-width:0}
  .nc-alert-row > .nc-field-help {flex:1 1 16rem;min-width:0}
  .nc-last-sends {display:grid;justify-items:start;gap:4px}
  .nc-last-sends ul {margin:0;padding:0 0 0 1.25em}
  .nc-last-sends li {overflow-wrap:anywhere}
  .nc-alert-row .nc-button[aria-disabled=true] {opacity:.55;cursor:default}
  .nc-alerts > section {margin:0}
  .nc-alerts > .nc-settings-block {grid-template-columns:minmax(0,1fr)}
  /* The rules are a third block of the section, drawn like the two others. */
  .nc-alerts > .alert-rules {margin:0;padding:16px 20px;border:1px solid var(--divider-color);border-radius:20px;background:none}
  .nc-alerts > .alert-rules h3 {font-size:var(--nc-font-l)}
  .nc-alert-controls,.nc-alert-delay {display:flex;flex-wrap:wrap;align-items:center;gap:8px;min-width:0;max-width:100%}
  .nc-alert-word {color:var(--secondary-text-color);font-size:var(--nc-font-s)}
  .nc-alerts :is(select,input[type=number]) {box-sizing:border-box;width:auto;min-height:40px;min-width:0;max-width:100%;padding:0 10px;margin:0;
    border:1px solid var(--divider-color);border-radius:10px;font:inherit;color:inherit;background:transparent}
  /* The recipients stand under their title, however many they are: one more, or one less, moves nothing
     else, and the list that adds one keeps its width whatever the names it holds. */
  .nc-alert-recipients > .nc-alert-controls {flex:1 1 100%}
  .nc-alerts .recipient-chips + select {width:min(100%,20rem)}
  .nc-alerts input[type=number] {width:9ch}
  .nc-alerts input:disabled {opacity:1;color:var(--secondary-text-color);border-style:dashed}
  .nc-alerts .nc-switch-text > .nc-link {justify-self:start;margin-top:2px}
  .nc-alerts .nc-todo-list {margin:0 0 8px}
`;
