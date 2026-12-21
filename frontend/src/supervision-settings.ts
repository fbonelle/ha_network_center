// Configuration › Supervision and alerts: the settings shared by every equipment. Each
// duration takes a number and a unit; a value that differs from its default says so and
// offers to restore it. Edits are staged until the bar at the bottom saves them together,
// after checking each against its range; a field being edited keeps its value meanwhile.
interface SupervisionSettingsHost {
  hass(): TopologyHass | undefined;
  // The connection the panel follows; a failure on another connection is not reported.
  connection(): unknown;
  format(message: string, values: Record<string, string | number>): string;
}

/** Units offered per setting, in seconds (or days, or a plain count), smallest first. */
const supervisionUnits: Record<SupervisionSetting, {unit: "second" | "minute" | "hour" | "day" | "count"; factor: number}[]> = {
  failure_grace_seconds: [{unit: "second", factor: 1}, {unit: "minute", factor: 60}],
  connectivity_max_age_default: [{unit: "second", factor: 1}, {unit: "minute", factor: 60}, {unit: "hour", factor: 3600},
    {unit: "day", factor: 86400}],
  stale_fault_days: [{unit: "day", factor: 1}],
  address_sweep_minutes: [{unit: "minute", factor: 1}, {unit: "hour", factor: 60}],
  probe_interval_hours: [{unit: "hour", factor: 1}, {unit: "day", factor: 24}],
  incident_retention_days: [{unit: "day", factor: 1}],
  incident_history_limit: [{unit: "count", factor: 1}],
};

/** The integration's defaults, as the backend applies them when a value is missing. */
const supervisionDefaults: Record<SupervisionSetting, number> = {
  failure_grace_seconds: 120, connectivity_max_age_default: 300, stale_fault_days: 3, address_sweep_minutes: 5,
  probe_interval_hours: 24, incident_retention_days: 30, incident_history_limit: 500,
};

/** The hour a cycle opens at, as the form holds it: −1 for none (the default). */
const noFixedHour = -1;

class SupervisionSettings {
  readonly element = document.createElement("details");
  private title = document.createElement("summary");
  private hint = document.createElement("p");
  private detectTitle = document.createElement("legend");
  private probeTitle = document.createElement("legend");
  private retentionTitle = document.createElement("legend");
  // The local hour the interrogation cycle opens at: a choice among the hours of the day, or none.
  private startHour = document.createElement("select");
  private startRow?: {label: HTMLSpanElement; help: HTMLElement; state: HTMLElement};
  private cycle?: Snapshot["probe_cycle"];
  private rows = new Map<SupervisionSetting, {input: HTMLInputElement; unit: HTMLSelectElement; label: HTMLSpanElement;
    help: HTMLElement; state: HTMLElement}>();
  private bar = new StagedBar(() => { this.dirty = false; this.fill(true); }, () => void this.submit());
  private status = this.bar.status;
  private save = this.bar.save;
  private dirty = false;
  private messages?: TopologyMessages;
  private published?: Snapshot["supervision"];
  private language?: string;
  private confirm?: DialogShell;

  constructor(private host: SupervisionSettingsHost) {
    const fields = document.createElement("div");
    const detection = document.createElement("fieldset"), probing = document.createElement("fieldset");
    const retention = document.createElement("fieldset");
    detection.append(this.detectTitle);
    probing.append(this.probeTitle);
    retention.append(this.retentionTitle);
    fields.append(detection, probing, retention);
    fields.className = "supervision-fields";
    for (const key of Object.keys(supervisionRanges) as SupervisionSetting[]) {
      const high = supervisionRanges[key][1];
      const {row, text, label, value, input, state} = stagedRow("nc-setting-" + key, () => this.edited());
      const help = document.createElement("small");
      text.append(help);
      input.min = "0";
      input.max = String(high);
      input.step = "1";
      input.dataset.setting = key;
      const unit = document.createElement("select");
      unit.dataset.unit = key;
      for (const choice of supervisionUnits[key]) unit.add(new Option("", String(choice.factor)));
      unit.hidden = supervisionUnits[key].length === 1;
      unit.addEventListener("change", () => this.edited());
      const fixed = document.createElement("span");
      fixed.className = "nc-setting-unit";
      fixed.hidden = !unit.hidden;
      value.append(unit, fixed);
      // The address readings and the interrogation of the devices share one block, as validated.
      (key.startsWith("incident_") ? retention
        : key === "address_sweep_minutes" || key === "probe_interval_hours" ? probing : detection).append(row);
      this.rows.set(key, {input, unit, label, help, state});
    }
    // The hour the cycle opens at: the same row as the others, with a choice in place of a number.
    const {row, text, label, value, input, state} = stagedRow("nc-setting-probe_start_hour", () => this.edited());
    input.remove();
    const help = document.createElement("small");
    text.append(help);
    this.startHour.dataset.setting = "probe_start_hour";
    this.startHour.setAttribute("aria-labelledby", label.id);
    this.startHour.add(new Option("", String(noFixedHour)));
    for (let hour = 0; hour < 24; hour++) this.startHour.add(new Option("", String(hour)));
    this.startHour.addEventListener("change", () => this.edited());
    value.append(this.startHour);
    probing.append(row);
    this.startRow = {label, help, state};
    this.hint.className = "display-hint";
    this.element.append(this.title, this.hint, fields, this.status, this.bar.element);
  }

  update(messages: TopologyMessages, current: Snapshot["supervision"] | undefined, language: string,
         cycle?: Snapshot["probe_cycle"]) {
    this.messages = messages;
    this.published = current;
    this.cycle = cycle;
    this.language = language;
    this.element.hidden = !current;
    // Closed, the section states its delays and retention.
    summarize(this.title, messages.supervision_settings, current ? this.host.format(messages.config_summary.supervision, {
      grace: this.describe("failure_grace_seconds", current.failure_grace_seconds),
      age: this.describe("connectivity_max_age_default", current.connectivity_max_age_default),
      days: this.describe("incident_retention_days", current.incident_retention_days)}) : "");
    this.hint.textContent = messages.supervision_hint;
    // The delays and the retention wait for the bar's Save: each block says so.
    this.detectTitle.replaceChildren(messages.panel_tasks.detect, " ", saveModeLabel("staged", messages.settings.save_staged));
    this.retentionTitle.replaceChildren(messages.panel_tasks.retention, " ", saveModeLabel("staged", messages.settings.save_staged));
    this.probeTitle.replaceChildren(messages.panel_tasks.probe, " ", saveModeLabel("staged", messages.settings.save_staged));
    // The hours of the day in the reader's notation, after "no fixed hour".
    this.startHour.options[0].textContent = messages.settings.no_fixed_hour;
    for (let hour = 0; hour < 24; hour++)
      this.startHour.options[hour + 1].textContent = new Date(2026, 0, 1, hour).toLocaleTimeString(language, timeOptions({hour: "2-digit", minute: "2-digit"}));
    if (this.startRow) {
      this.startRow.label.textContent = messages.supervision_fields.probe_start_hour;
      this.startRow.help.textContent = messages.settings.help.probe_start_hour;
    }
    this.bar.label(messages);
    const labels: Record<string, string> = messages.supervision_fields;
    const helps: Record<string, string> = messages.settings.help;
    for (const [key, {label, help, unit}] of this.rows) {
      label.textContent = labels[key] ?? key;
      help.textContent = helps[key] ?? "";
      for (const [index, choice] of supervisionUnits[key].entries()) unit.options[index].textContent = this.unitName(choice.unit);
      unit.setAttribute("aria-label", messages.settings.unit);
    }
    // A field being edited keeps its value until it is saved or the edit is abandoned.
    this.fill(!this.dirty);
  }

  private unitName(unit: string) {
    const m = this.messages!;
    return unit === "count" ? m.settings.unit_count
      : (1).toLocaleString(this.language, {style: "unit", unit, unitDisplay: "short"}).replace(/^[\d\s ]+/u, "");
  }

  /** The value as seconds (or days, or a count): the number times its unit. */
  private value(key: SupervisionSetting) {
    const {input, unit} = this.rows.get(key)!;
    if (!input.value.trim()) return NaN;
    return Number(input.value) * Number(unit.value);
  }

  /** Shows each published value in its most readable unit, then marks those that differ from their default. */
  private fill(reset: boolean) {
    const current = this.published;
    const m = this.messages;
    if (!current || !m) return;
    for (const [key, {input, unit}] of this.rows) {
      if (reset && current[key] !== undefined) {
        const value = current[key];
        const choice = this.readable(key, value);
        unit.value = String(choice.factor);
        input.value = String(value / choice.factor);
        // A single unit is written out in full: "days", "incidents".
        const fixed = input.parentElement!.querySelector<HTMLElement>(".nc-setting-unit")!;
        fixed.textContent = choice.unit === "count" ? this.unitName("count")
          : (2).toLocaleString(this.language, {style: "unit", unit: choice.unit, unitDisplay: "long"}).replace(/^[\d\s ]+/u, "");
      }
    }
    if (reset) this.startHour.value = String(this.cycle?.start_hour ?? noFixedHour);
    this.refreshStates();
  }

  /** The hour chosen, as the form holds it. */
  private hour() {
    return Number(this.startHour.value);
  }

  /** An hour in the reader's notation, or "no fixed hour". */
  private hourText(hour: number) {
    return hour === noFixedHour ? this.messages!.settings.no_fixed_hour
      : new Date(2026, 0, 1, hour).toLocaleTimeString(this.language, timeOptions({hour: "2-digit", minute: "2-digit"}));
  }

  private edited() {
    this.dirty = true;
    this.status.textContent = "";
    this.refreshStates();
  }

  /** "Changed · 2 min by default · restore" under a value that differs from its default; the bar counts edits. */
  private refreshStates() {
    const m = this.messages;
    const current = this.published;
    if (!m || !current) return;
    const settings: StagedSetting[] = [...this.rows].map(([key, {state, input, unit}]): StagedSetting => ({
      input, state, value: this.value(key), published: current[key], fallback: supervisionDefaults[key],
      describe: fallback => this.describe(key, fallback),
      restore: fallback => {
        const choice = this.readable(key, fallback);
        unit.value = String(choice.factor);
        input.value = String(fallback / choice.factor);
      },
    }));
    if (this.startRow && this.cycle) settings.push({
      input: this.startHour, state: this.startRow.state, value: this.hour(), published: this.cycle.start_hour ?? noFixedHour,
      fallback: noFixedHour, describe: hour => this.hourText(hour),
      restore: hour => { this.startHour.value = String(hour); },
    });
    if (!this.bar.refresh(settings, m, this.language, () => this.edited())) this.dirty = false;
  }

  /** The largest unit a value is a whole number of. */
  private readable(key: SupervisionSetting, value: number) {
    return [...supervisionUnits[key]].reverse().find(item => value % item.factor === 0 && value >= item.factor)
      ?? supervisionUnits[key][0];
  }

  /** A value in its most readable unit, as "2 min" or "30 days". */
  private describe(key: SupervisionSetting, value: number) {
    const choice = this.readable(key, value);
    if (choice.unit === "count") return value.toLocaleString(this.language);
    return (value / choice.factor).toLocaleString(this.language, {style: "unit", unit: choice.unit, unitDisplay: "short"});
  }

  /** Asks before shortening the incident history, naming how many resolved incidents would go. */
  private confirmRetention(removed: number) {
    const m = this.messages!, s = m.settings;
    const shell = this.confirm ??= new DialogShell("nc-retention-confirm", m.record.close);
    shell.setHeader({icon: "mdi:history", tone: "critical", title: s.retention_title,
      subtitle: (new Intl.PluralRules(this.language).select(removed) === "one" ? s.retention_text_one : s.retention_text_other)
        .replace("{count}", removed.toLocaleString(this.language))});
    shell.body.replaceChildren();
    shell.setActions([
      {label: s.retention_cancel, kind: "secondary", onClick: () => shell.requestClose()},
      {label: s.retention_action, kind: "destructive", onClick: () => { shell.dialog.close(); void this.submit(true); }},
    ]);
    shell.show(this.element.getRootNode() as Node);
  }

  // Saves the settings at once, after checking each against its range.
  private async submit(confirmed = false) {
    const hass = this.host.hass();
    const messages = this.messages;
    if (!hass || !messages) return;
    const settings: Partial<Record<SupervisionSetting, number>> & {probe_start_hour?: number | null} = {};
    for (const [key, {input}] of this.rows) {
      const value = this.value(key);
      const [low, high] = supervisionRanges[key];
      if (!Number.isInteger(value) || value < low || value > high) {
        this.status.textContent = this.host.format(messages.settings.invalid, {
          low: this.describe(key, low), high: this.describe(key, high)});
        input.focus();
        return;
      }
      settings[key] = value;
    }
    // The hour is sent only when it changed, so that a client that predates it leaves it alone.
    if (this.cycle && this.hour() !== (this.cycle.start_hour ?? noFixedHour))
      settings.probe_start_hour = this.hour() === noFixedHour ? null : this.hour();
    this.save.disabled = true;
    try {
      // A lower retention or limit cuts the incident history at once and for good: the count is
      // read first, and nothing is saved until the administrator confirms it.
      const before = this.published;
      const shorter = !!before && ((settings.incident_retention_days ?? 0) < before.incident_retention_days
        || (settings.incident_history_limit ?? 0) < before.incident_history_limit);
      if (shorter && !confirmed) {
        const {removed} = await hass.callWS<{removed: number}>({type: "ha_network_center/retention_preview",
          incident_retention_days: settings.incident_retention_days, incident_history_limit: settings.incident_history_limit});
        if (removed > 0) {
          this.confirmRetention(removed);
          return;
        }
      }
      await hass.callWS({type: "ha_network_center/set_supervision", ...settings});
      this.dirty = false;
      this.status.textContent = messages.supervision_saved;
      console.debug("[ha_network_center] Supervision settings confirmed");
    } catch (error) {
      if (hass.connection === this.host.connection()) {
        console.warn("[ha_network_center] Supervision settings change failed: code=%s", requestErrorCode(error));
        this.status.textContent = messages.supervision_change_failed;
      }
    } finally {
      this.save.disabled = false;
    }
  }
}
