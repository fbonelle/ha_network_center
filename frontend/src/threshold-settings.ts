// Configuration › Thresholds: from where a reading counts as good, slow, old or unstable.
// The values in force come with the snapshot; their defaults and ranges are read once from
// the integration, which is the only place that defines them. A value that differs from its
// default says so and offers to restore it. Edits are staged until the bar at the bottom
// saves them together, after checking each against its range and the pairs against each other.
interface ThresholdSettingsHost {
  hass(): TopologyHass | undefined;
  // The connection the panel follows; a failure on another connection is not reported.
  connection(): unknown;
  format(message: string, values: Record<string, string | number>): string;
}

interface ThresholdCatalogue {
  values: ThresholdValues;
  catalogue: Record<string, {default: number; min: number; max: number; decimals: number}>;
  ordered: [string, string][];
}

/** The groups of the section, each with its thresholds and the unit each is written in. */
const thresholdGroups: {group: "link" | "wifi" | "quality" | "addresses"; fields: [string, string][]}[] = [
  {group: "link", fields: [["signal_good_dbm", "dbm"], ["signal_fair_dbm", "dbm"], ["link_stale_minutes", "minutes"],
    ["response_fast_ms", "ms"], ["response_slow_ms", "ms"]]},
  {group: "wifi", fields: [["attachment_stable_minutes", "minutes"], ["attachment_daily_lines", "lines"],
    ["burst_min_clients", "clients"], ["burst_window_minutes", "minutes"], ["flapping_transitions", "per_day"]]},
  {group: "quality", fields: [["availability_good_percent", "percent"], ["availability_fair_percent", "percent"],
    ["degraded_minutes", "minutes"], ["latency_failed_ms", "ms"], ["recurring_min_days", "days"],
    ["recurring_latency_factor", "times"], ["recurring_latency_ms", "ms"]]},
  {group: "addresses", fields: [["address_gap_hours", "hours"], ["stale_ignored_days", "days"],
    ["backbone_review_days", "days"], ["last_radio_days", "days"]]},
];

/** The message that explains a refused pair, by its two thresholds. */
const thresholdOrders: Record<string, "signal" | "response" | "latency" | "availability"> = {
  "signal_fair_dbm:signal_good_dbm": "signal", "response_fast_ms:response_slow_ms": "response",
  "response_slow_ms:latency_failed_ms": "latency", "availability_fair_percent:availability_good_percent": "availability",
};

class ThresholdSettings {
  readonly element = document.createElement("details");
  private title = document.createElement("summary");
  private intro = document.createElement("p");
  private fixed = document.createElement("p");
  private fields = document.createElement("div");
  private legends = new Map<string, HTMLElement>();
  private rows = new Map<string, {input: HTMLInputElement; label: HTMLElement; unit: HTMLElement; state: HTMLElement; unitKey: string}>();
  private bar = document.createElement("div");
  private barText = document.createElement("span");
  private discard = document.createElement("button");
  private save = document.createElement("button");
  private status = document.createElement("p");
  private dirty = false;
  private messages?: TopologyMessages;
  private published?: ThresholdValues;
  private language = "en";
  private catalogue?: ThresholdCatalogue;
  private reading = false;

  constructor(private host: ThresholdSettingsHost) {
    this.fields.className = "supervision-fields threshold-fields";
    for (const {group, fields} of thresholdGroups) {
      const set = document.createElement("fieldset"), legend = document.createElement("legend");
      set.dataset.group = group;
      set.append(legend);
      this.legends.set(group, legend);
      for (const [key, unitKey] of fields) {
        const row = document.createElement("div");
        row.className = "nc-setting-row";
        const text = document.createElement("div");
        text.className = "nc-setting-text";
        const label = document.createElement("span");
        label.id = "nc-threshold-" + key;
        text.append(label);
        const control = document.createElement("div");
        control.className = "nc-setting-control";
        const value = document.createElement("div");
        value.className = "nc-setting-value";
        const input = document.createElement("input");
        input.type = "number";
        input.required = true;
        input.inputMode = "decimal";
        input.dataset.threshold = key;
        input.setAttribute("aria-labelledby", label.id);
        input.addEventListener("input", () => this.edited());
        const unit = document.createElement("span");
        unit.className = "nc-setting-unit";
        value.append(input, unit);
        const state = document.createElement("small");
        state.className = "nc-setting-state";
        control.append(value, state);
        row.append(text, control);
        set.append(row);
        this.rows.set(key, {input, label, unit, state, unitKey});
      }
      this.fields.append(set);
    }
    this.discard.type = this.save.type = "button";
    this.discard.className = this.save.className = "nc-button";
    this.discard.dataset.kind = "quiet";
    this.save.dataset.kind = "primary";
    this.discard.onclick = () => { this.dirty = false; this.status.textContent = ""; this.fill(true); };
    this.save.onclick = () => void this.submit();
    this.bar.className = "nc-save-bar";
    this.bar.hidden = true;
    this.bar.append(this.barText, this.discard, this.save);
    this.intro.className = this.fixed.className = this.status.className = "display-hint";
    this.status.setAttribute("role", "status");
    this.element.append(this.title, this.intro, this.fields, this.fixed, this.status, this.bar);
    // The defaults and ranges are read when the section first opens.
    this.element.addEventListener("toggle", () => { if (this.element.open) void this.read(); });
  }

  update(messages: TopologyMessages, current: ThresholdValues | undefined, language: string) {
    this.messages = messages;
    this.published = current;
    this.language = language;
    this.element.hidden = !current;
    const words = messages.thresholds;
    summarize(this.title, words.title, this.summary());
    this.intro.textContent = words.intro;
    this.fixed.textContent = words.fixed;
    this.discard.textContent = messages.record.discard;
    this.save.textContent = messages.record.save;
    const labels: Record<string, string> = words.fields, units: Record<string, string> = words.units;
    for (const [group, legend] of this.legends) legend.textContent = (words.groups as Record<string, string>)[group];
    for (const [key, {label, unit, unitKey}] of this.rows) {
      label.textContent = labels[key] ?? key;
      unit.textContent = units[unitKey] ?? "";
    }
    if (this.element.open) void this.read();
    // A field being edited keeps its value until it is saved or the edit is abandoned.
    this.fill(!this.dirty);
  }

  /** What the closed section says: how many of the thresholds in force differ from their default, once known. */
  summary(current = this.published) {
    const words = this.messages?.thresholds;
    if (!words) return "";
    const catalogue = this.catalogue?.catalogue;
    if (!catalogue || !current) return words.summary;
    const changed = Object.keys(catalogue).filter(key => current[key] !== undefined && current[key] !== catalogue[key].default).length;
    if (!changed) return words.summary;
    return (new Intl.PluralRules(this.language).select(changed) === "one" ? words.changed_one : words.changed_other)
      .replace("{count}", changed.toLocaleString(this.language));
  }

  private async read() {
    const hass = this.host.hass();
    if (this.catalogue || this.reading || !hass) return;
    this.reading = true;
    try {
      this.catalogue = await hass.callWS<ThresholdCatalogue>({type: "ha_network_center/thresholds"});
      for (const [key, {input}] of this.rows) {
        const spec = this.catalogue.catalogue[key];
        if (!spec) continue;
        input.min = String(spec.min);
        input.max = String(spec.max);
        input.step = spec.decimals ? "0.1" : "1";
      }
      if (this.messages) summarize(this.title, this.messages.thresholds.title, this.summary());
      this.refreshStates();
    } catch (error) {
      if (hass.connection === this.host.connection()) {
        console.warn("[ha_network_center] Thresholds could not be read: code=%s", requestErrorCode(error));
        if (this.messages) this.status.textContent = this.messages.thresholds.unavailable;
      }
    } finally {
      this.reading = false;
    }
  }

  private value(key: string) {
    const raw = this.rows.get(key)!.input.value.trim().replace(",", ".");
    return raw ? Number(raw) : NaN;
  }

  private shown(key: string, value: number) {
    return value.toLocaleString(this.language, {maximumFractionDigits: 1}).replace("-", "−")
      + " " + ((this.messages?.thresholds.units as Record<string, string> | undefined)?.[this.rows.get(key)!.unitKey] ?? "");
  }

  private fill(reset: boolean) {
    const current = this.published;
    if (!current) return;
    if (reset) for (const [key, {input}] of this.rows) if (current[key] !== undefined) input.value = String(current[key]);
    this.refreshStates();
  }

  private edited() {
    this.dirty = true;
    this.status.textContent = "";
    this.refreshStates();
  }

  /** "Changed · −60 dBm by default · restore" under a value that differs from its default; the bar counts edits. */
  private refreshStates() {
    const m = this.messages, current = this.published;
    if (!m || !current) return;
    let changes = 0;
    for (const [key, {state, input}] of this.rows) {
      const value = this.value(key);
      if (current[key] !== undefined && value !== current[key]) changes++;
      const fallback = this.catalogue?.catalogue[key]?.default;
      state.replaceChildren();
      input.parentElement!.toggleAttribute("data-modified", fallback !== undefined && value !== fallback);
      if (fallback === undefined || value === fallback || Number.isNaN(value)) continue;
      const restore = document.createElement("button");
      restore.type = "button";
      restore.className = "nc-link";
      restore.textContent = m.settings.restore;
      restore.onclick = () => {
        input.value = String(fallback);
        this.edited();
      };
      state.append(m.settings.modified.replace("{default}", this.shown(key, fallback).trim()) + " ", restore);
    }
    showSaveBar(this.bar, changes > 0);
    this.barText.textContent = (new Intl.PluralRules(this.language).select(changes) === "one" ? m.settings.unsaved_one : m.settings.unsaved_other)
      .replace("{count}", changes.toLocaleString(this.language));
    if (!changes) this.dirty = false;
  }

  /** The first thing that keeps the thresholds from being saved, with the field to correct. */
  private problem(values: ThresholdValues): [string, string] | undefined {
    const m = this.messages!, words = m.thresholds, catalogue = this.catalogue!;
    const labels: Record<string, string> = words.fields;
    for (const key of this.rows.keys()) {
      const spec = catalogue.catalogue[key], value = values[key];
      const whole = spec.decimals === 0;
      if (!Number.isFinite(value) || value < spec.min || value > spec.max || (whole ? !Number.isInteger(value) : Math.round(value * 10) !== value * 10)) {
        return [key, this.host.format(whole ? words.invalid_whole : words.invalid_decimal, {
          name: labels[key] ?? key, low: this.shown(key, spec.min).trim(), high: this.shown(key, spec.max).trim()})];
      }
    }
    for (const [lower, higher] of catalogue.ordered) {
      if (values[lower] >= values[higher]) return [lower, words.order[thresholdOrders[lower + ":" + higher] ?? "signal"]];
    }
    return undefined;
  }

  // Saves the changed thresholds together, after checking them; the integration checks them again.
  private async submit() {
    const hass = this.host.hass(), messages = this.messages, current = this.published;
    if (!hass || !messages || !current) return;
    if (!this.catalogue) await this.read();
    if (!this.catalogue) return;
    const all: ThresholdValues = {};
    for (const key of this.rows.keys()) all[key] = this.value(key);
    const refused = this.problem(all);
    if (refused) {
      this.status.textContent = refused[1];
      this.rows.get(refused[0])!.input.focus();
      return;
    }
    const values: ThresholdValues = {}, previous: ThresholdValues = {};
    for (const key of this.rows.keys()) {
      if (all[key] === current[key]) continue;
      values[key] = all[key];
      previous[key] = current[key];
    }
    this.save.disabled = true;
    try {
      await hass.callWS({type: "ha_network_center/set_thresholds", values, previous});
      this.dirty = false;
      this.status.textContent = messages.thresholds.saved;
      console.debug("[ha_network_center] Thresholds confirmed: changed=%d", Object.keys(values).length);
    } catch (error) {
      if (hass.connection !== this.host.connection()) return;
      const code = requestErrorCode(error);
      console.warn("[ha_network_center] Thresholds change failed: code=%s", code);
      if (code === "settings_changed") {
        // Another administrator changed them meanwhile: the published values are shown again.
        this.dirty = false;
        this.fill(true);
        this.status.textContent = messages.thresholds.stale;
      } else if (code === "invalid_thresholds") {
        // The integration names the pair or the range it refuses.
        const [kind, lower, higher] = String((error as {message?: unknown})?.message ?? "").split(":");
        this.status.textContent = kind === "order" && thresholdOrders[lower + ":" + higher]
          ? messages.thresholds.order[thresholdOrders[lower + ":" + higher]] : messages.thresholds.failed;
      } else this.status.textContent = messages.thresholds.failed;
    } finally {
      this.save.disabled = false;
    }
  }
}
