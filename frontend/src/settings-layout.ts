// Configuration: five sections in a fixed order, each with its one-line summary in a list on
// the side, and one section shown at a time. A search finds a setting by its words and opens
// its section. Shared settings say that they apply to every user; what belongs to this
// device alone is stated apart. The sections keep their own components: the network
// switches, the supervision thresholds, the alert rules, discovery, the sources and display.

type SettingsSection = "operation" | "supervision" | "thresholds" | "discovery" | "sources" | "display";
/**
 * Show or hide the bar that holds unsaved edits. The bar stays at the bottom of the view:
 * when it appears, the field being edited is moved clear of it.
 */
function showSaveBar(bar: HTMLElement, visible: boolean) {
  const appears = visible && bar.hidden;
  bar.hidden = !visible;
  if (!appears) return;
  const root = bar.getRootNode() as Document | ShadowRoot;
  const row = root.activeElement?.closest<HTMLElement>(".nc-setting-row");
  if (row) requestAnimationFrame(() => row.scrollIntoView({block: "nearest"}));
}

const settingsSections: SettingsSection[] = ["operation", "supervision", "thresholds", "discovery", "sources", "display"];

interface SettingsLayoutHost {
  hass(): TopologyHass | undefined;
  snapshot(): Snapshot | undefined;
  messages(): TopologyMessages;
  language(): string;
  timeZone(): string | undefined;
  /** The summary of each section, as its closed details state it. */
  summary(section: SettingsSection): string;
  attention(section: SettingsSection): boolean;
  /** A section was chosen: what it reads only while in view can be read now. */
  shown(section: SettingsSection): void;
  openIntegration(): void;
  setAppearance(appearance: "integration" | "home_assistant"): Promise<void>;
  showToast(text: string, follow?: {label: string; onClick: () => void}): void;
}

class SettingsLayout {
  readonly element = document.createElement("div");
  private nav = document.createElement("div");
  private search = document.createElement("input");
  private list = document.createElement("div");
  private noMatch = document.createElement("p");
  private content = document.createElement("div");
  private heading = document.createElement("div");
  private panels = new Map<SettingsSection, HTMLElement>();
  private buttons = new Map<SettingsSection, HTMLButtonElement>();
  private device = document.createElement("aside");
  private integration = document.createElement("button");
  private section: SettingsSection = "operation";
  private colours = document.createElement("div");
  private addressAlert = document.createElement("div");
  private addressAlertShown = "";
  private delivery = document.createElement("div");
  private deliveryRead = false;
  private last?: {at: number; purpose: string; outcome: string} | null;
  private testTarget = document.createElement("select");

  constructor(private host: SettingsLayoutHost) {
    this.element.className = "nc-settings";
    this.nav.className = "nc-settings-nav";
    this.search.type = "search";
    this.search.addEventListener("input", () => this.filter());
    this.list.className = "nc-settings-list";
    this.list.setAttribute("role", "tablist");
    this.list.setAttribute("aria-orientation", "vertical");
    this.noMatch.className = "nc-field-help";
    this.noMatch.hidden = true;
    this.content.className = "nc-settings-content";
    this.heading.className = "nc-settings-heading";
    for (const section of settingsSections) {
      const button = document.createElement("button");
      button.type = "button";
      button.setAttribute("role", "tab");
      button.id = "nc-settings-tab-" + section;
      button.dataset.section = section;
      button.onclick = () => this.show(section);
      const panel = document.createElement("div");
      panel.className = "nc-settings-panel";
      panel.dataset.section = section;
      panel.setAttribute("role", "tabpanel");
      panel.setAttribute("aria-labelledby", button.id);
      this.buttons.set(section, button);
      this.panels.set(section, panel);
      this.list.append(button);
    }
    this.list.addEventListener("keydown", event => {
      const step = event.key === "ArrowDown" ? 1 : event.key === "ArrowUp" ? -1 : 0;
      if (!step) return;
      const visible = settingsSections.filter(section => !this.buttons.get(section)!.hidden);
      const next = visible[(visible.indexOf(this.section) + step + visible.length) % visible.length];
      if (!next) return;
      event.preventDefault();
      this.show(next);
      this.buttons.get(next)!.focus();
    });
    this.device.className = "nc-settings-device";
    this.integration.type = "button";
    this.integration.className = "nc-link";
    // The one way out of the panel from Configuration: it carries the mark of a Home Assistant page.
    this.integration.dataset.external = "";
    this.integration.onclick = () => this.host.openIntegration();
    this.colours.className = "nc-settings-block";
    this.addressAlert.className = "nc-address-alert";
    this.delivery.className = "nc-delivery";
    this.nav.append(this.search, this.list, this.noMatch, this.device, this.integration);
    this.content.append(this.heading, ...this.panels.values());
    this.element.append(this.nav, this.content);
  }

  /** Places each section's components; called once the panel has built them. */
  mount(parts: Record<SettingsSection, HTMLElement[]>) {
    for (const section of settingsSections) this.panels.get(section)!.append(...parts[section]);
    this.panels.get("supervision")!.append(this.addressAlert, this.delivery);
    this.panels.get("display")!.prepend(this.colours);
  }

  get current() { return this.section; }
  /** Whether the layout was in view at its last update. */
  private inView = false;

  show(section: SettingsSection) {
    this.section = section;
    console.debug("[ha_network_center] Opened a Configuration section: section=%s", section);
    this.update();
    this.reveal();
    // Its own details stay open: the section is the whole content.
    for (const details of this.panels.get(section)!.querySelectorAll<HTMLDetailsElement>(":scope > details")) details.open = true;
    this.host.shown(section);
  }

  /**
   * Bring the open section into view in the list of sections. On a phone the list is one
   * strip that scrolls sideways: only the strip moves, never the page.
   */
  reveal() {
    const button = this.buttons.get(this.section)!;
    requestAnimationFrame(() => {
      if (this.list.scrollWidth <= this.list.clientWidth) return;
      const offset = button.getBoundingClientRect().left - this.list.getBoundingClientRect().left + this.list.scrollLeft;
      this.list.scrollTo({left: Math.max(0, offset - (this.list.clientWidth - button.offsetWidth) / 2)});
    });
  }

  update() {
    // The strip of sections starts again at its first one each time the tab comes back into view.
    const inView = this.element.getClientRects().length > 0;
    if (inView && !this.inView) this.reveal();
    this.inView = inView;
    const m = this.host.messages();
    const s = m.settings;
    const snapshot = this.host.snapshot();
    this.search.placeholder = s.search;
    this.search.setAttribute("aria-label", s.search);
    this.noMatch.textContent = s.no_match;
    for (const section of settingsSections) {
      const button = this.buttons.get(section)!;
      const name = document.createElement("span");
      name.textContent = s.sections[section];
      const line = document.createElement("small");
      line.textContent = this.host.summary(section);
      line.toggleAttribute("data-attention", this.host.attention(section));
      button.replaceChildren(name, line);
      const selected = section === this.section;
      button.setAttribute("aria-selected", String(selected));
      button.tabIndex = selected ? 0 : -1;
      this.panels.get(section)!.hidden = !selected;
    }
    const title = document.createElement("h3");
    title.textContent = s.sections[this.section];
    const scope = document.createElement("small");
    // The thresholds are set here only: the integration options do not repeat them.
    scope.textContent = this.section === "thresholds" ? m.thresholds.scope : s.scope;
    this.heading.replaceChildren(title, scope);
    this.integration.textContent = s.integration;
    this.integration.title = this.host.messages().opens_in_home_assistant;
    this.renderDevice();
    if (snapshot) this.renderColours(snapshot);
    if (this.section === "supervision") {
      this.renderAddressAlert();
      this.renderDelivery();
    }
  }

  /** Keeps the sections whose words contain the search; opens the first when the current one goes. */
  private filter() {
    const term = this.search.value.trim().toLocaleLowerCase(this.host.language());
    const matches = settingsSections.filter(section => !term || [this.buttons.get(section)!.textContent ?? "",
      this.panels.get(section)!.textContent ?? ""].some(text => text.toLocaleLowerCase(this.host.language()).includes(term)));
    for (const section of settingsSections) this.buttons.get(section)!.hidden = !matches.includes(section);
    this.noMatch.hidden = matches.length > 0;
    if (matches.length && !matches.includes(this.section)) this.show(matches[0]);
  }

  /** What belongs to this device alone, apart from the settings shared by every user. */
  private renderDevice() {
    const s = this.host.messages().settings;
    const title = document.createElement("strong");
    title.textContent = s.device_title;
    const text = document.createElement("p");
    const reduced = typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;
    text.textContent = s.device_text + " " + (reduced ? s.device_motion_on : s.device_motion_off);
    this.device.replaceChildren(title, text);
  }

  /** Colours: the integration's own (default) or the Home Assistant theme; applies at once. */
  private renderColours(snapshot: Snapshot) {
    const m = this.host.messages();
    const s = m.settings;
    const appearance = snapshot.display?.appearance === "home_assistant" ? "home_assistant" : "integration";
    const title = document.createElement("span");
    title.className = "nc-subtitle";
    title.append(s.colours, " ", saveModeLabel("now", s.save_now));
    const choice = shellSegmented(s.colours, [
      {value: "integration", label: s.colours_integration, effect: s.colours_integration_hint},
      {value: "home_assistant", label: s.colours_theme, effect: s.colours_theme_hint},
    ], appearance, value => {
      const previous = appearance;
      void this.host.setAppearance(value as "integration" | "home_assistant").then(() => this.host.showToast(s.colours_saved, {
        label: m.record.undo, onClick: () => void this.host.setAppearance(previous),
      }));
    });
    const note = document.createElement("small");
    note.className = "nc-field-help";
    note.textContent = s.colours_card;
    this.colours.replaceChildren(title, choice, note);
  }

  /** The alert on a backbone address change: its switch, off by default, and its recipient. */
  private renderAddressAlert() {
    const hass = this.host.hass();
    const s = this.host.messages().settings;
    const alert = this.host.snapshot()?.address_alert ?? {enabled: false, target: null};
    if (!hass) return;
    const recipients = Object.keys(hass.states ?? {}).filter(id => id.startsWith("notify.")).sort();
    if (alert.target && !recipients.includes(alert.target)) recipients.unshift(alert.target);
    // Redrawn only when what it shows changed, so an open recipient list is never closed by a refresh.
    const shown = JSON.stringify([alert, recipients, this.host.language()]);
    if (shown === this.addressAlertShown) return;
    this.addressAlertShown = shown;
    const save = async (change: {enabled?: boolean; target?: string | null}) => {
      try {
        await hass.callWS({type: "ha_network_center/set_address_alert", ...change});
        console.info("[ha_network_center] Backbone address alert saved: fields=%s", Object.keys(change).join(","));
      } catch (error) {
        console.warn("[ha_network_center] Backbone address alert refused: code=%s", requestErrorCode(error));
        this.host.showToast(s.alert_address_failed);
        this.addressAlertShown = "";
        this.renderAddressAlert();
      }
    };
    const title = document.createElement("h4");
    // Its switch and its recipient are saved as they change, unlike the delays above.
    title.append(s.alert_address_title, " ", saveModeLabel("now", s.save_now));
    const toggle = shellSwitchRow(s.alert_address_switch, s.alert_address_effect, alert.enabled, enabled => void save({enabled}));
    // The recipient stays editable while the alert is off, like the discovery recipients.
    const select = document.createElement("select");
    select.append(new Option(s.alert_address_persistent, ""), ...recipients.map(id =>
      new Option(String(hass.states?.[id]?.attributes?.friendly_name ?? id), id)));
    select.value = alert.target ?? "";
    select.onchange = () => void save({target: select.value || null});
    const label = document.createElement("label");
    label.className = "nc-address-alert-recipient";
    const name = document.createElement("span");
    name.textContent = s.alert_address_recipient;
    label.append(name, select);
    const note = document.createElement("small");
    note.className = "nc-field-help";
    note.textContent = s.alert_address_note;
    this.addressAlert.replaceChildren(title, toggle, label, note);
  }

  /** Under the alert rules: test a recipient and read the outcome of the last send. */
  private renderDelivery() {
    const hass = this.host.hass();
    const m = this.host.messages();
    const s = m.settings;
    if (!hass) return;
    if (!this.deliveryRead) {
      this.deliveryRead = true;
      void hass.callWS<{last: SettingsLayout["last"]}>({type: "ha_network_center/delivery_status"})
        .then(result => { this.last = result.last; this.renderDelivery(); })
        .catch(() => console.debug("[ha_network_center] Delivery status unavailable"));
    }
    const recipients = Object.keys(hass.states ?? {}).filter(id => id.startsWith("notify.")).sort();
    const selected = this.testTarget.value;
    this.testTarget.replaceChildren(new Option(s.test_choose, ""), ...recipients.map(id =>
      new Option(String(hass.states?.[id]?.attributes?.friendly_name ?? id), id)));
    this.testTarget.value = recipients.includes(selected) ? selected : "";
    this.testTarget.setAttribute("aria-label", s.test_choose);
    const send = document.createElement("button");
    send.type = "button";
    send.className = "nc-button";
    send.dataset.kind = "secondary";
    send.textContent = s.test_send;
    send.disabled = !this.testTarget.value;
    this.testTarget.onchange = () => { send.disabled = !this.testTarget.value; };
    send.onclick = async () => {
      send.disabled = true;
      try {
        const result = await hass.callWS<{delivered: boolean; last: SettingsLayout["last"]}>({
          type: "ha_network_center/test_notification", entity_id: this.testTarget.value, message: s.test_message});
        this.last = result.last;
        console.info("[ha_network_center] Test notification answered: delivered=%s", result.delivered);
        this.host.showToast(result.delivered ? s.test_delivered : s.test_failed);
      } catch (error) {
        console.warn("[ha_network_center] Test notification request failed: code=%s", requestErrorCode(error));
        this.host.showToast(s.test_failed);
      } finally {
        send.disabled = false;
        this.renderDelivery();
      }
    };
    const row = document.createElement("div");
    row.className = "nc-todo-actions";
    row.append(this.testTarget, send);
    const last = document.createElement("small");
    last.className = "nc-field-help";
    const record = this.last;
    if (record) {
      const when = new Intl.DateTimeFormat(this.host.language(), timeOptions({dateStyle: "medium", timeStyle: "short",
        timeZone: this.host.timeZone()})).format(new Date(record.at * 1000));
      const outcomes: Record<string, string> = {delivered: s.outcome_delivered, failed: s.outcome_failed, timeout: s.outcome_timeout};
      last.textContent = s.last_delivery.replace("{outcome}", outcomes[record.outcome] ?? record.outcome).replace("{when}", when);
    } else last.textContent = s.no_delivery;
    const fallback = document.createElement("small");
    fallback.className = "nc-field-help";
    fallback.textContent = s.fallback;
    const title = document.createElement("h4");
    title.textContent = s.test_title;
    this.delivery.replaceChildren(title, row, last, fallback);
  }
}

const settingsStyles = `
  /* Configuration: the sections on the side, one section at a time on the right. */
  .nc-settings {display:grid;grid-template-columns:minmax(14rem,18rem) minmax(0,1fr);gap:20px;align-items:start;container-type:inline-size}
  .nc-settings-nav {display:grid;gap:10px;position:sticky;top:0}
  .nc-settings-nav input[type=search] {box-sizing:border-box;width:100%;min-height:44px;padding:0 12px;border:1px solid var(--divider-color);
    border-radius:12px;font:inherit;color:inherit;background:transparent}
  .nc-settings-list {display:grid;gap:4px}
  .nc-settings-list button {display:grid;gap:2px;padding:10px 12px;border:0;border-radius:12px;text-align:start;font:inherit;
    color:var(--primary-text-color);background:transparent;cursor:pointer}
  .nc-settings-list button[hidden] {display:none}
  .nc-settings-list button span {font-size:var(--nc-font-m);font-weight:500}
  .nc-settings-list button small {font-size:var(--nc-font-s);color:var(--secondary-text-color);overflow-wrap:anywhere}
  .nc-settings-list button small[data-attention] {color:color-mix(in srgb,var(--warning-color,#b17822) 70%,var(--primary-text-color,#212121))}
  .nc-settings-list button[aria-selected=true] {background:color-mix(in srgb,var(--topology-accent) 14%,transparent)}
  .nc-settings-list button:focus-visible {outline:2px solid var(--primary-color);outline-offset:1px}
  .nc-settings-device {display:grid;gap:4px;padding:12px;border:1px dashed var(--divider-color);border-radius:12px;font-size:var(--nc-font-s)}
  .nc-settings-device p {margin:0;color:var(--secondary-text-color)}
  .nc-settings-content {display:grid;gap:16px;min-width:0}
  .nc-settings-heading {display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 12px}
  .nc-settings-heading h3 {margin:0;font-size:var(--nc-font-xl,20px);font-weight:500}
  .nc-settings-heading small {color:var(--secondary-text-color);font-size:var(--nc-font-s)}
  /* One column as wide as the page: a section never grows with its widest field. */
  .nc-settings-panel {display:grid;grid-template-columns:minmax(0,1fr);gap:16px;min-width:0}
  .nc-settings-panel[hidden] {display:none}
  .nc-settings-panel > details > summary {display:none}
  .nc-settings-panel > :is(details,section,.alert-rules,.operation) {margin:0}
  .nc-settings-block {display:grid;gap:8px;padding:16px 20px;border-radius:20px;border:1px solid var(--divider-color)}
  .nc-delivery,.nc-address-alert {display:grid;grid-template-columns:minmax(0,1fr);gap:8px;padding:16px 20px;border-radius:20px;border:1px solid var(--divider-color)}
  .nc-delivery h4,.nc-address-alert h4 {margin:0;font-size:var(--nc-font-m);font-weight:500}
  .nc-address-alert .nc-switch-row {padding:0;border-bottom:0}
  .nc-address-alert-recipient {display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;font-size:var(--nc-font-m)}
  .nc-delivery select,.nc-address-alert select {min-height:40px;min-width:0;max-width:100%;padding:0 10px;border:1px solid var(--divider-color);border-radius:10px;font:inherit;
    color:inherit;background:transparent}
  /* A setting: its name and effect on the left, its value and unit on the right. */
  .nc-setting-row {display:grid;grid-template-columns:minmax(0,1fr) minmax(11rem,15rem);gap:8px 16px;align-items:start;padding-block:12px;
    border-top:1px solid var(--divider-color)}
  .supervision-fields fieldset > .nc-setting-row:first-of-type {border-top:0}
  .nc-setting-text {display:grid;gap:2px}
  .nc-setting-text span {font-size:var(--nc-font-m)}
  .nc-setting-text small {font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .nc-setting-control {display:grid;grid-template-columns:minmax(0,1fr);gap:4px;justify-items:end}
  /* The unit goes under the number when the text is too large for one line. */
  .nc-setting-value {display:flex;flex-wrap:wrap;align-items:center;gap:6px;width:100%;box-sizing:border-box;min-height:44px;padding:0 6px 0 12px;
    border:1px solid var(--divider-color);border-radius:12px}
  .nc-setting-value[data-modified] {border-color:color-mix(in srgb,var(--warning-color,#b26b00) 70%,transparent)}
  .nc-settings .nc-setting-value input[type=number] {flex:1;width:auto;min-width:4ch;min-height:24px;margin:0;border:0;padding:0;
    font:inherit;color:inherit;background:transparent;box-shadow:none}
  .supervision-fields fieldset {padding:4px 16px 8px}
  .supervision-fields legend {padding:0 6px;font-weight:500}
  .nc-setting-value input:focus {outline:none}
  .nc-setting-value:focus-within {outline:2px solid var(--primary-color);outline-offset:1px}
  .nc-setting-value select {min-width:0;max-width:100%;border:0;font:inherit;color:var(--secondary-text-color);background:transparent}
  .nc-setting-unit {color:var(--secondary-text-color);padding-inline-end:6px}
  .nc-setting-state {font-size:var(--nc-font-s);color:color-mix(in srgb,var(--warning-color,#b17822) 70%,var(--primary-text-color,#212121));text-align:end}
  .nc-save-bar {position:sticky;bottom:8px;display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-top:8px;padding:10px 12px 10px 16px;
    border-radius:16px;background:var(--card-background-color,Canvas);border:1px solid var(--divider-color);box-shadow:0 6px 20px rgb(0 0 0 / 18%)}
  .nc-save-bar[hidden] {display:none}
  /* A field brought into view stops above the bar, which is two lines high on a phone. */
  .nc-setting-row {scroll-margin-block-end:8.5rem}
  .nc-save-bar > span {flex:1 1 12rem;font-size:var(--nc-font-m)}
  @container (max-width:720px) {
    .nc-settings {grid-template-columns:minmax(0,1fr)}
    .nc-settings-nav {position:static}
    .nc-settings-list {grid-auto-flow:column;grid-auto-columns:max-content;overflow-x:auto;scrollbar-width:none}
    .nc-settings-list button small {display:none}
    .nc-setting-row {grid-template-columns:minmax(0,1fr)}
    .nc-setting-control {justify-items:stretch}
    .nc-setting-state {text-align:start}
  }
`;
