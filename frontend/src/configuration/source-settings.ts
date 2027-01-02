// Configuration › Network sources: every source in the groups of the first page, one block per
// group, folded with how many of its sources are active and their names. Open, a block gives one
// line per source (its state, what it brings now, its switch), then the settings that belong to
// it: how often the addresses are read again, how often the devices are asked again and from what
// hour, the sensors of the Internet access, the Wi-Fi entities that are read.
//
// A search and three choices (all, to check, off) keep some lines only, and open their blocks.
// Everything applies at once. The agents and the Wi-Fi listeners have no switch here: their lines lead to their own section.

/** The rhythms set beside the sources they read: their choices, as minutes and as hours. */
type SourceRhythm = "address_sweep_minutes" | "probe_interval_hours";
const rhythmChoices: Record<SourceRhythm, number[]> = {
  address_sweep_minutes: [1, 2, 5, 10, 15, 30, 60, 120, 360, 720, 1440],
  probe_interval_hours: [1, 3, 6, 12, 24, 48, 72, 168, 336, 720],
};
/** The hour a cycle opens at, as the list holds it: empty for none, the default. */
const noFixedHour = "";

type SourceChoice = "all" | "check" | "off";
const sourceChoices: SourceChoice[] = ["all", "check", "off"];
/** The questions of Network Center among the names, after what the devices announce by themselves. */
const isAsked = (item: SourceItem) => !!item.control;

interface SourceSettingsHost {
  hass(): TopologyHass | undefined;
  snapshot(): Snapshot | undefined;
  messages(): TopologyMessages;
  language(): string;
  /** One line of a source, drawn as in the detail of the first page. */
  row(item: SourceItem, victims: TopologyNode[]): HTMLElement;
  /** Whether a source needs a look: it fails, or a router that no longer names the access points. */
  needsLook(item: SourceItem): boolean;
}

/** One block: its title, its share and its names, the lines of its sources, then its settings. */
interface SourceBlock {
  element: HTMLDetailsElement;
  title: HTMLElement;
  names: HTMLElement;
  share: HTMLElement;
  lists: HTMLUListElement[];
  captions: HTMLElement[];
  settings: HTMLElement;
  /** What the lines were written from: written again only when it changes. */
  drawn: string;
}

class SourceSettings {
  readonly element = document.createElement("div");
  /** A refusal, told above the blocks. */
  readonly status = document.createElement("p");
  private search = document.createElement("input");
  private chips = document.createElement("div");
  private nothing = document.createElement("p");
  private blocks = new Map<SourceGroupKey, SourceBlock>();
  private rhythms = new Map<SourceRhythm, ReturnType<SourceSettings["rhythmRow"]>>();
  private hour: ReturnType<SourceSettings["rhythmRow"]>;
  private choice: SourceChoice = "all";
  /** The blocks that were open before a search or a choice opened others. */
  private unfolded?: Set<SourceGroupKey>;

  /** `settings` are the rows built by the panel, each placed at the foot of its block. */
  constructor(private host: SourceSettingsHost, settings: Partial<Record<SourceGroupKey, HTMLElement[]>>) {
    this.element.className = "source-settings";
    this.search.type = "search";
    this.search.className = "source-search";
    this.search.oninput = () => this.filter(true);
    this.chips.className = "filter-chip-group";
    this.chips.setAttribute("role", "group");
    this.status.className = "display-hint";
    this.nothing.className = "display-hint";
    this.status.setAttribute("role", "status");
    this.nothing.setAttribute("role", "status");
    const tools = document.createElement("div");
    tools.className = "source-tools";
    tools.append(this.search, this.chips);
    this.element.append(tools, this.status, this.nothing);
    for (const [key, icon] of sourceGroupIcons) this.element.append(this.block(key, icon).element);
    this.hour = this.rhythmRow("probe_start_hour", value => value === noFixedHour ? null : Number(value));
    for (const key of Object.keys(rhythmChoices) as SourceRhythm[]) this.rhythms.set(key, this.rhythmRow(key, Number));
    this.blocks.get("addresses")!.settings.append(this.rhythms.get("address_sweep_minutes")!.row);
    this.blocks.get("names")!.settings.append(this.rhythms.get("probe_interval_hours")!.row, this.hour.row);
    for (const [key, rows] of Object.entries(settings) as [SourceGroupKey, HTMLElement[]][]) this.blocks.get(key)!.settings.append(...rows);
  }

  private block(key: SourceGroupKey, icon: string): SourceBlock {
    const element = document.createElement("details"), summary = document.createElement("summary");
    const title = document.createElement("span"), names = document.createElement("span"), share = document.createElement("span");
    element.className = "source-block";
    element.dataset.group = key;
    title.className = "source-block-title";
    names.className = "source-block-names";
    share.className = "source-block-share";
    summary.append(equipmentIcon("device", icon), title, names, share);
    const settings = document.createElement("div");
    settings.className = "source-block-settings";
    // The names come from what the devices announce, then from what Network Center asks them.
    const lists = Array.from({length: key === "names" ? 2 : 1}, () => document.createElement("ul"));
    const captions = key === "names" ? lists.map(() => document.createElement("p")) : [];
    for (const list of lists) list.className = "source-rows";
    for (const caption of captions) caption.className = "source-caption";
    element.append(summary, ...lists.flatMap((list, index) => captions[index] ? [captions[index], list] : [list]), settings);
    const block = {element, title, names, share, lists, captions, settings, drawn: ""};
    this.blocks.set(key, block);
    return block;
  }

  /** A setting chosen in a list, saved at once: its name and what it does, then the list. */
  private rhythmRow(key: SourceRhythm | "probe_start_hour", read: (value: string) => number | null) {
    const row = document.createElement("div"), text = document.createElement("span");
    const caption = document.createElement("span"), help = document.createElement("small"), list = document.createElement("select");
    row.className = "source-setting";
    text.className = "network-switch-text";
    caption.id = "nc-rhythm-" + key;
    list.dataset.setting = key;
    list.setAttribute("aria-labelledby", caption.id);
    text.append(caption, help);
    row.append(text, list);
    list.onchange = () => void this.save(key, read(list.value), list);
    return {row, caption, help, list};
  }

  /**
   * Writes what changed; the lines keep the focus and the blocks stay as the reader left them.
   * `chosen`: the reader has just chosen which lines to keep, and their blocks open.
   */
  update(chosen = false) {
    const m = this.host.messages(), words = m.source_list, language = this.host.language(), snapshot = this.host.snapshot();
    this.search.placeholder = words.search;
    this.search.setAttribute("aria-label", words.search);
    this.chips.setAttribute("aria-label", m.panel_tasks.filters);
    const groups = this.groups();
    for (const [key] of sourceGroupIcons) this.draw(key, groups.find(group => group.key === key)?.items ?? [], m, language, snapshot);
    this.drawRhythms(m, language, snapshot);
    this.filter(chosen, groups);
  }

  /** The groups of the first page without the agents and the listeners, which the Agents section holds; what fails first, then by name. */
  private groups(): SourceGroup[] {
    const order = (x: SourceItem, y: SourceItem) => Number(sourceFails(y.state)) - Number(sourceFails(x.state))
      || x.name.localeCompare(y.name, this.host.language());
    return sourceGroups(this.host.messages(), this.host.hass(), this.host.snapshot())
      .map(group => ({...group, items: [...group.items].sort(order)}));
  }

  /** The counts of the section, in the words of the first page; nothing before the sources were read. */
  summary(): string {
    const m = this.host.messages(), language = this.host.language(), counts = sourceCounts(this.groups());
    if (!counts.total) return "";
    return (["active", "failing", "silent"] as const).filter(state => counts[state])
      .map(state => formatTopologyMessage(pluralText(pluralForms(m.source_map, state), language, counts[state]), language, {count: counts[state]})).join(" · ");
  }

  private draw(key: SourceGroupKey, items: SourceItem[], m: TopologyMessages, language: string, snapshot: Snapshot | undefined) {
    const block = this.blocks.get(key)!, words = m.source_map;
    const victims = new Map(items.filter(item => sourceFails(item.state)).map(item => [item.key, sourceVictims(snapshot?.nodes ?? [], item.key)]));
    block.title.textContent = words.groups[key];
    const active = items.filter(item => item.state === "active").length;
    block.share.textContent = items.length ? formatTopologyMessage(words.share, language, {count: active, total: items.length}) : "";
    // Folded, a block says first how many of its sources no longer answer, then who they are.
    const failing = items.filter(item => this.host.needsLook(item)).length;
    const minutes = snapshot?.supervision?.address_sweep_minutes;
    block.names.toggleAttribute("data-attention", failing > 0);
    block.names.textContent = [failing ? formatTopologyMessage(pluralText(pluralForms(words, "failing"), language, failing), language, {count: failing}) : "",
      items.map(item => item.name).join(", "),
      key === "addresses" && minutes ? formatTopologyMessage(m.source_list.read_every, language, {interval: durationText(language, minutes * 60, {exact: true})}) : "",
    ].filter(Boolean).join(" · ");
    const lines = block.lists.map((_, index) => block.captions.length ? items.filter(item => isAsked(item) === (index === 1)) : items);
    for (const [index, caption] of block.captions.entries()) {
      caption.textContent = [m.source_list.announced, m.source_list.asked][index];
      caption.hidden = !lines[index].length;
    }
    const rows = lines.map(list => list.map(item => this.host.row(item, victims.get(item.key) ?? [])));
    const drawn = rows.map(list => list.map(row => row.outerHTML).join("")).join("\n");
    // A block without a source still holds a setting: the sensors of the Internet access.
    block.element.dataset.empty = String(!items.length && !block.settings.children.length);
    // The state of a switch is not in its markup: a refused one is put back even when nothing else changed.
    if (drawn === block.drawn) {
      for (const [index, list] of rows.entries()) for (const [place, row] of list.entries()) {
        // The lines that lead to the Agents section have no switch.
        const shown = block.lists[index].children[place].querySelector("input"), wanted = row.querySelector("input");
        if (shown && wanted) shown.checked = wanted.checked;
      }
      return;
    }
    block.drawn = drawn;
    const held = (block.element.getRootNode() as ShadowRoot | Document).activeElement as HTMLElement | null;
    const source = held && block.element.contains(held) ? held.dataset.source : undefined;
    for (const [index, list] of block.lists.entries()) list.replaceChildren(...rows[index]);
    if (source) block.element.querySelector<HTMLElement>(`[data-source="${CSS.escape(source)}"]`)?.focus({preventScroll: true});
  }

  /** The three choices, each with how many of the sources the search finds it keeps. */
  private drawChips(items: SourceItem[]) {
    const words = this.host.messages().source_list, language = this.host.language();
    const count = {all: items.length, check: items.filter(item => this.host.needsLook(item)).length, off: items.filter(item => item.state === "off").length};
    if (!this.chips.children.length) this.chips.append(...sourceChoices.map(choice => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "filter-chip";
      chip.dataset.choice = choice;
      chip.onclick = () => { this.choice = choice; this.update(true); };
      return chip;
    }));
    for (const chip of this.chips.children as HTMLCollectionOf<HTMLButtonElement>) {
      const choice = chip.dataset.choice as SourceChoice;
      chip.textContent = formatTopologyMessage(words[choice], language, {count: count[choice]});
      chip.setAttribute("aria-pressed", String(choice === this.choice));
    }
  }

  private drawRhythms(m: TopologyMessages, language: string, snapshot: Snapshot | undefined) {
    const published = snapshot?.supervision, words = m.source_list;
    const write = (row: ReturnType<SourceSettings["rhythmRow"]>, name: string, help: string, options: [string, string][], value: string) => {
      row.caption.textContent = name;
      row.help.textContent = help;
      row.list.disabled = !published;
      // The list is written again only when a choice changes; one being saved keeps what was chosen.
      if (JSON.stringify(options) !== row.list.dataset.choices) {
        row.list.replaceChildren(...options.map(([key, label]) => new Option(label, key)));
        row.list.dataset.choices = JSON.stringify(options);
      }
      if (row.list.dataset.pending !== "true") row.list.value = value;
    };
    const standard = (label: string, isDefault: boolean) => isDefault ? fillText(words.default_value, {value: label}) : label;
    for (const [key, row] of this.rhythms) {
      const current = published?.[key] ?? supervisionDefaults[key];
      // A value typed in the integration options stays among the choices.
      const values = [...new Set([...rhythmChoices[key], current])].sort((x, y) => x - y);
      write(row, m.supervision_fields[key], m.settings.help[key],
        values.map(value => [String(value), standard(durationText(language, value * (key === "address_sweep_minutes" ? 60 : 3600), {unitDisplay: "long", exact: true}), value === supervisionDefaults[key])]), String(current));
    }
    const hours = Array.from({length: 24}, (_, hour): [string, string] => [String(hour), new Date(2026, 0, 1, hour).toLocaleTimeString(language,
      timeOptions({hour: "2-digit", minute: "2-digit"}))]);
    write(this.hour, m.supervision_fields.probe_start_hour, m.settings.help.probe_start_hour,
      [[noFixedHour, standard(m.settings.no_fixed_hour, true)], ...hours], String(snapshot?.probe_cycle?.start_hour ?? noFixedHour));
  }

  /** Saves a rhythm at once; refused, the list shows what holds and the section says so. */
  private async save(key: SourceRhythm | "probe_start_hour", value: number | null, list: HTMLSelectElement) {
    const hass = this.host.hass();
    if (!hass) return;
    list.dataset.pending = "true";
    this.status.textContent = "";
    try {
      await hass.callWS({type: "ha_network_center/set_supervision", [key]: value});
      console.debug("[ha_network_center] Reading rhythm confirmed");
    } catch (error) {
      console.warn("[ha_network_center] Reading rhythm refused: code=%s", requestErrorCode(error));
      this.status.textContent = this.host.messages().supervision_change_failed;
    } finally {
      delete list.dataset.pending;
      this.update();
    }
  }

  /** Opens the blocks that hold a source to check: called when the section comes into view. */
  unfoldTroubled() {
    for (const group of this.groups()) if (group.items.some(item => this.host.needsLook(item))) this.blocks.get(group.key)!.element.open = true;
  }

  /**
   * Keeps the lines that answer the search and the choice in use, and opens their blocks when
   * one of the two has just changed. Once both are cleared, the blocks go back to how the reader
   * had left them.
   */
  private filter(chosen: boolean, groups = this.groups()) {
    const m = this.host.messages(), language = this.host.language(), term = searchable(this.search.value.trim());
    const items = new Map(groups.flatMap(group => group.items).map(item => [item.key, item])), found = new Map<string, SourceItem>();
    let left = 0;
    const filtering = !!term || this.choice !== "all";
    if (filtering) this.unfolded ??= new Set([...this.blocks].filter(([, block]) => block.element.open).map(([key]) => key));
    const says = (element: Element) => !term || !!searchable(element.textContent ?? "").includes(term);
    const answers = new Set<string>();
    let shown = false;
    for (const block of this.blocks.values()) {
      const named = !!term && says(block.title);
      for (const row of block.lists.flatMap(list => [...list.children] as HTMLElement[])) {
        const item = items.get(row.dataset.key ?? "");
        const chosen = this.choice === "all" || !!item && (this.choice === "off" ? item.state === "off" : this.host.needsLook(item));
        const answer = named || says(row);
        row.hidden = !(chosen && answer);
        if (answer && item) found.set(item.key, item);
        if (answer && chosen && item) answers.add(item.key);
      }
      for (const row of [...block.settings.children] as HTMLElement[]) {
        const answer = named || says(row);
        row.hidden = this.choice !== "all" || !answer;
        if (answer && row.hidden) left++;
      }
      for (const [index, caption] of block.captions.entries()) caption.hidden = ![...block.lists[index].children].some(row => !(row as HTMLElement).hidden);
      const kept = [...block.lists.flatMap(list => [...list.children]), ...block.settings.children].some(row => !(row as HTMLElement).hidden);
      block.element.hidden = filtering ? !kept : block.element.dataset.empty === "true";
      if (filtering && kept && chosen) block.element.open = true;
      shown ||= !block.element.hidden;
    }
    if (!filtering && this.unfolded) {
      for (const [key, block] of this.blocks) block.element.open = this.unfolded.has(key);
      this.unfolded = undefined;
    }
    this.drawChips([...found.values()]);
    // What the choice leaves out of the results is told, and shown on demand without typing the search again.
    left = term && this.choice !== "all" ? left + found.size - answers.size : 0;
    const said: Node[] = [];
    if (left) {
      said.push(document.createTextNode((shown ? "" : m.panel_tasks.no_results + " · ")
        + formatTopologyMessage(pluralText(pluralForms(m.panel_tasks, "hidden"), language, left), language, {count: left}) + " "),
      inventoryButton(m.journal.show_all, () => {
        this.choice = "all";
        this.update(true);
        this.search.focus();
      }));
    } else if (!shown) {
      said.push(document.createTextNode(m.panel_tasks.no_results + " "), inventoryButton(m.panel_tasks.clear, () => {
        this.search.value = "";
        this.choice = "all";
        this.update(true);
        this.search.focus();
      }));
    }
    replaceShown(this.nothing, said);
  }
}
