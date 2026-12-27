interface AlertRule {
  scope: string; kind: "device" | "label" | "area" | "network"; name: string; known: boolean;
  minutes?: number; target?: string; recovery?: boolean; connected?: boolean; digest?: boolean;
  quiet_start?: string; quiet_end?: string;
}

// The stored alert rules, listed in the order they apply. Adding or editing a rule opens
// the same native options form as the integration settings, in the panel's own dialog.
class AlertRulesList {
  readonly element = document.createElement("section");
  private heading = document.createElement("h3");
  private hint = document.createElement("p");
  private add = document.createElement("button");
  private list = document.createElement("ul");
  private status = document.createElement("p");
  private messages?: TopologyMessages;
  private locale = "en";
  private rules?: AlertRule[];
  // Set when the last reading failed: the rules shown, if any, are those of the reading before.
  private failed = false;
  // Whether the list was in view at its last update.
  private inView = false;
  private generation = 0;
  // Whether common recipients exist: a rule without its own names them, else Home Assistant.
  private commonShown = false;

  constructor(private hass: () => TopologyHass | undefined, private common: () => boolean,
    private edit: (title: string, first: Record<string,unknown> | undefined, saved: () => void) => void) {
    this.element.className = "alert-rules";
    this.hint.className = "alert-rules-hint";
    this.add.type = "button";
    this.add.className = "secondary-action";
    this.add.onclick = () => {
      if (this.messages) this.edit(this.messages.alert_rules.add, undefined, () => void this.load());
    };
    const header = document.createElement("header");
    header.append(this.heading, this.add);
    this.status.setAttribute("role", "status");
    this.element.append(header, this.hint, this.list, this.status);
  }

  update(messages: TopologyMessages, locale: string) {
    const common = this.common();
    const changed = messages !== this.messages || locale !== this.locale || common !== this.commonShown;
    this.commonShown = common;
    this.messages = messages;
    this.locale = locale;
    // A rule is saved in its own window, not with the bar of the section.
    this.heading.replaceChildren(messages.alerts.rules_title, " ", saveModeLabel("rule", messages.settings.save_rule));
    this.hint.textContent = messages.alerts.rules_hint + " " + messages.alert_rules.order;
    this.add.textContent = messages.alert_rules.add;
    // The rules are read once so that a search finds their words, then each time the list comes
    // into view: a rule changes elsewhere too (the native options, a removed equipment, a
    // restore), and a reading that failed is tried again.
    const inView = this.element.getClientRects().length > 0;
    const arrived = inView && !this.inView;
    this.inView = inView;
    if (arrived || (this.rules === undefined && !this.failed)) void this.load();
    else if (changed) this.draw();
  }

  async load() {
    const hass = this.hass();
    if (!hass) return;
    const generation = ++this.generation;
    try {
      const result = await hass.callWS<{rules: AlertRule[]}>({type: "ha_network_center/alert_rules"});
      if (generation !== this.generation) return;
      this.rules = result.rules;
      this.failed = false;
      this.status.textContent = "";
      console.debug("[ha_network_center] Listed alert rules: count=%d", result.rules.length);
    } catch (error) {
      if (generation !== this.generation) return;
      console.warn("[ha_network_center] Alert rules could not be read: code=%s", requestErrorCode(error));
      // The rules read before stay in view: a failure does not say that there is no rule.
      this.failed = true;
      this.status.textContent = this.messages?.alert_rules.failed ?? "";
    }
    this.draw();
  }

  // One line per rule: what triggers it, who receives it and when it stays silent.
  private summary(rule: AlertRule) {
    const m = this.messages!.alert_rules;
    const hass = this.hass();
    const parts: string[] = [];
    if (rule.minutes) {
      const duration = durationText(this.locale, rule.minutes * 60, {exact: true});
      parts.push(fillText(m.absence, {duration}));
    } else parts.push(m.no_absence);
    if (rule.recovery) parts.push(m.recovery);
    if (rule.connected) parts.push(m.connected);
    if (rule.digest) parts.push(m.digest);
    if (rule.quiet_start && rule.quiet_end) parts.push(fillText(m.quiet, {start: clockText(this.locale, rule.quiet_start), end: clockText(this.locale, rule.quiet_end)}));
    parts.push(rule.target ? recipientName(hass, rule.target) : this.commonShown ? this.messages!.alerts.common : m.persistent);
    return parts.join(" · ");
  }

  private draw() {
    const m = this.messages;
    if (!m) return;
    if (!this.rules) {
      // Nothing was ever read: the list says nothing, the status says why.
      this.list.replaceChildren();
      return;
    }
    this.list.replaceChildren();
    if (!this.rules.length) {
      const empty = document.createElement("li");
      empty.className = "alert-rules-empty";
      empty.textContent = m.alert_rules.empty;
      this.list.append(empty);
      return;
    }
    for (const rule of this.rules) {
      const item = document.createElement("li");
      const open = document.createElement("button");
      open.type = "button";
      open.dataset.scope = rule.scope;
      const kind = document.createElement("span");
      kind.className = "alert-rule-kind";
      kind.textContent = m.alert_rules.kinds[rule.kind];
      const name = document.createElement("strong");
      name.textContent = rule.known ? rule.name : m.alert_rules.missing;
      const detail = document.createElement("small");
      detail.textContent = this.summary(rule);
      open.append(kind, name, detail);
      open.onclick = () => this.edit(m.alert_rules.kinds[rule.kind] + " · " + name.textContent, {scope: rule.scope}, () => void this.load());
      item.append(open);
      this.list.append(item);
    }
  }
}
