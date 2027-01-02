// Configuration: seven sections in a fixed order, each with its one-line summary in a list on
// the side, and one section shown at a time. A search finds a setting by its words and opens
// its section. Shared settings say that they apply to every user; what belongs to this
// device alone is stated apart. Each section gathers what concerns its subject, whatever way
// it is saved, and keeps its own components.

type SettingsSection = "supervision" | "discovery" | "sources" | "agents" | "alerts" | "thresholds" | "display";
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

const settingsSections: SettingsSection[] = ["supervision", "discovery", "sources", "agents", "alerts", "thresholds", "display"];
/** The sections whose every setting applies at once: said once beside their title. */
const immediateSections: SettingsSection[] = ["discovery", "sources", "agents"];

interface SettingsLayoutHost {
  /** Another section: the address follows before the page is drawn, with a step of the history when a command asked. */
  moved(step: boolean): void;
  hass(): TopologyHass | undefined;
  snapshot(): Snapshot | undefined;
  messages(): TopologyMessages;
  language(): string;
  timeZone(): string | undefined;
  /** The summary of each section, as its closed details state it. */
  summary(section: SettingsSection): string;
  attention(section: SettingsSection): boolean;
  /** Draws the alert settings: a search finds their words before the section was opened. */
  drawAlerts(): void;
  /** A section was chosen: what it reads only while in view can be read now. */
  shown(section: SettingsSection): void;
  openIntegration(): void;
  /** Saves the colours; answers whether they were saved, and tells a refusal itself. */
  setAppearance(appearance: "integration" | "home_assistant"): Promise<boolean>;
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
  private section: SettingsSection = "supervision";
  private colours = document.createElement("div");
  /** The choice of colours in force when it was last drawn, and the language it was written in. */
  private coloursShown = "";

  constructor(private host: SettingsLayoutHost) {
    this.element.className = "nc-settings";
    this.nav.className = "nc-settings-nav";
    this.search.type = "search";
    this.search.addEventListener("input", () => this.filter());
    this.list.className = "nc-settings-list";
    this.list.setAttribute("role", "tablist");
    this.list.setAttribute("aria-orientation", "vertical");
    this.noMatch.className = "nc-field-help nc-settings-none";
    this.noMatch.setAttribute("role", "status");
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
      this.show(next, false);
      this.buttons.get(next)!.focus();
    });
    this.device.className = "nc-settings-device";
    this.integration.type = "button";
    this.integration.className = "nc-link";
    // The one way out of the panel from Configuration: it carries the mark of a Home Assistant page.
    this.integration.dataset.external = "";
    this.integration.onclick = () => this.host.openIntegration();
    this.colours.className = "nc-settings-block";
    this.nav.append(this.search, this.list, this.noMatch, this.device, this.integration);
    this.content.append(this.heading, ...this.panels.values());
    this.element.append(this.nav, this.content);
  }

  /** Places each section's components; called once the panel has built them. */
  mount(parts: Record<SettingsSection, HTMLElement[]>) {
    for (const section of settingsSections) this.panels.get(section)!.append(...parts[section]);
    this.panels.get("display")!.prepend(this.colours);
  }

  get current() { return this.section; }
  /** Whether the layout was in view at its last update. */
  private inView = false;

  /** Opens one section; `step` when it is one the reader comes back from. */
  show(section: SettingsSection, step = true) {
    this.section = section;
    console.debug("[ha_network_center] Opened a Configuration section: section=%s", section);
    this.host.moved(step);
    this.update();
    this.reveal();
    this.unfold();
    this.host.shown(section);
  }

  /** Chooses the section an address names, when there is one of that name and no search leaves it out: the next drawing shows it. */
  settle(section: string) {
    const named = settingsSections.find(known => known === section);
    if (!named) return;
    if (this.buttons.get(named)!.hidden) this.clearSearch();
    this.section = named;
  }

  private clearSearch() {
    this.search.value = "";
    this.filter();
  }

  /**
   * Opens a section from a command of another one. A search that left it out is given up, and
   * the focus goes to its place in the list, as when the list itself is used.
   */
  open(section: SettingsSection) {
    if (this.buttons.get(section)!.hidden) this.clearSearch();
    this.show(section);
    this.buttons.get(section)!.focus();
  }

  /** The details of the open section stay open: they are the whole content. */
  private unfold() {
    for (const details of this.panels.get(this.section)!.querySelectorAll<HTMLDetailsElement>(":scope > details")) details.open = true;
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
    if (inView && !this.inView) {
      this.reveal();
      // The first section is in view without having been chosen.
      this.unfold();
    }
    this.inView = inView;
    const m = this.host.messages();
    const s = m.settings;
    this.search.placeholder = s.search;
    this.search.setAttribute("aria-label", s.search);
    this.noMatch.replaceChildren(s.no_match, " ", inventoryButton(m.panel_tasks.clear, () => {
      this.clearSearch();
      this.search.focus();
    }));
    for (const section of settingsSections) {
      const button = this.buttons.get(section)!;
      const name = document.createElement("span");
      name.textContent = s.sections[section];
      button.replaceChildren(name, document.createElement("small"));
      const selected = section === this.section;
      button.setAttribute("aria-selected", String(selected));
      button.tabIndex = selected ? 0 : -1;
      this.panels.get(section)!.hidden = !selected;
    }
    const title = document.createElement("h3");
    title.textContent = s.sections[this.section];
    const scope = document.createElement("small");
    scope.textContent = s.scope;
    this.heading.replaceChildren(title, scope, ...(immediateSections.includes(this.section) ? [saveModeLabel("now", s.save_now)] : []));
    this.integration.textContent = s.integration;
    this.integration.title = this.host.messages().opens_in_home_assistant;
    this.renderDevice();
    this.follow();
  }

  /** What the settings in force say, drawn at every revision; the words around them are written when the tab is drawn. */
  follow() {
    this.summarizeSections();
    const snapshot = this.host.snapshot();
    const colours = JSON.stringify([snapshot?.display?.appearance, this.host.language()]);
    if (snapshot && colours !== this.coloursShown) this.renderColours(snapshot);
    this.coloursShown = colours;
    this.host.drawAlerts();
  }

  /** Writes what each section holds now beside its name. */
  private summarizeSections() {
    for (const [section, button] of this.buttons) {
      const line = button.querySelector("small");
      if (!line) continue;
      writeText(line, this.host.summary(section));
      line.toggleAttribute("data-attention", this.host.attention(section));
    }
  }

  /** Keeps the sections whose words contain the search; opens the first when the current one goes. */
  private filter() {
    const term = searchable(this.search.value.trim());
    const matches = settingsSections.filter(section => !term || [this.buttons.get(section)!.textContent ?? "",
      this.panels.get(section)!.textContent ?? ""].some(text => searchable(text).includes(term)));
    for (const section of settingsSections) this.buttons.get(section)!.hidden = !matches.includes(section);
    // Nothing matches: no setting of the section in view stands there as if it did.
    this.noMatch.hidden = matches.length > 0;
    this.content.hidden = !matches.length;
    if (matches.length && !matches.includes(this.section)) this.show(matches[0], false);
    // What is found in a folded block of the section in view is unfolded.
    if (term) for (const block of this.panels.get(this.section)!.querySelectorAll<HTMLDetailsElement>(".source-block"))
      if (searchable(block.textContent ?? "").includes(term)) block.open = true;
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
      void this.host.setAppearance(value as "integration" | "home_assistant").then(saved => {
        if (saved) {
          this.host.showToast(s.colours_saved, {label: m.record.undo, onClick: () => void this.host.setAppearance(previous)});
          return;
        }
        // Refused: the host said so, and the choice shows the colours in force again.
        const now = this.host.snapshot();
        if (now) this.renderColours(now);
      });
    });
    const note = document.createElement("small");
    note.className = "nc-field-help";
    note.textContent = s.colours_card;
    replaceShown(this.colours, [title, choice, note]);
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
  .nc-settings-list button:focus-visible {outline:2px solid var(--primary-color);outline-offset:-2px}
  .nc-settings-device {display:grid;gap:4px;padding:12px;border:1px dashed var(--divider-color);border-radius:12px;font-size:var(--nc-font-s)}
  .nc-settings-device p {margin:0;color:var(--secondary-text-color)}
  .nc-settings-content {display:grid;gap:16px;min-width:0}
  .nc-settings-content[hidden] {display:none}
  .nc-settings-heading {display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 12px}
  .nc-settings-heading h3 {margin:0;font-size:var(--nc-font-xl,20px);font-weight:500}
  .nc-settings-heading small {color:var(--secondary-text-color);font-size:var(--nc-font-s)}
  /* One column as wide as the page: a section never grows with its widest field. */
  .nc-settings-panel {display:grid;grid-template-columns:minmax(0,1fr);gap:16px;min-width:0}
  .nc-settings-panel[hidden] {display:none}
  .nc-settings-panel > details > summary {display:none}
  .nc-settings-panel > :is(details,section,.alert-rules) {margin:0}
  .nc-settings-block {display:grid;gap:8px;padding:16px 20px;border-radius:20px;border:1px solid var(--divider-color)}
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
    /* On a phone the section stands right under the strip that opens it: what concerns this device,
       and the way to the integration, come after it. */
    .nc-settings-nav {display:contents}
    .nc-settings-content {order:1}
    .nc-settings-nav > .nc-settings-device, .nc-settings-nav > .nc-link {order:2}
    .nc-settings-list {grid-auto-flow:column;grid-auto-columns:max-content;overflow-x:auto;scrollbar-width:none}
    .nc-settings-list button small {display:none}
    .nc-setting-row {grid-template-columns:minmax(0,1fr)}
    .nc-setting-control {justify-items:stretch}
    .nc-setting-state {text-align:start}
  }
`;
