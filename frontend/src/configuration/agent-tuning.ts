// The settings of an agent: its name, its log, how often it works and how it listens to the Wi-Fi.
//
// Two windows show them, opened from the card of the agent: one for the agent, one for its Wi-Fi
// listening. Each choice is saved at once. A setting that is not decided here is the one the
// agent has of its own, from its compose file; choosing it again gives it back to the agent.

/** What can be set in an agent, by the name its contract gives it. */
type AgentSetting = "log_level" | "sweep_every" | "ping_every" | "wifi_dwell_ms" | "wifi_away_after";
type AgentLogLevel = keyof TopologyMessages["agents"]["log_levels"];

/** What each list offers, seconds and milliseconds as the contract writes them. */
const agentSettingChoices: Record<AgentSetting, (string | number)[]> = {
  log_level: ["ERROR", "WARNING", "INFO", "DEBUG"],
  sweep_every: [60, 120, 300, 900, 1800, 3600],
  ping_every: [30, 60, 120],
  wifi_dwell_ms: [250, 500, 1000, 2000, 5000],
  wifi_away_after: [300, 600, 900, 1800, 3600],
};
/** The longest name an agent may be given, as the backend takes it. */
const agentNameLimit = 64;

/** A value as its list says it: a level in words, a duration as it was set ("5 minutes", "250 milliseconds"). */
function agentSettingText(m: TopologyMessages, language: string, key: AgentSetting, value: string | number): string {
  if (key === "log_level") return m.agents.log_levels[value as AgentLogLevel] ?? String(value);
  return durationText(language, key === "wifi_dwell_ms" ? Number(value) / 1000 : Number(value), {unitDisplay: "long", exact: true});
}

/** A setting on its line: what it is, what it changes, then its field. */
function agentSettingRow(title: string, hint: string, field: HTMLElement): HTMLElement {
  const row = document.createElement(field.matches("select,input") ? "label" : "div"), text = document.createElement("span");
  const name = document.createElement("b"), small = document.createElement("small");
  row.className = "agent-setting";
  name.textContent = title;
  small.textContent = hint;
  text.append(name, small);
  row.append(text, field);
  return row;
}

/** What a window of an agent needs of the section that opens it. */
interface AgentWindowHost {
  hass(): TopologyHass | undefined;
  snapshot(): Snapshot | undefined;
  messages(): TopologyMessages;
  language(): string;
}

/** A window that sets one agent. It follows the agent as it is published, and a field being used is never written over. */
abstract class AgentTuningWindow {
  readonly shell: DialogShell;
  private readonly lists = new Map<AgentSetting, HTMLSelectElement>();
  // The rows an answer gave, until a snapshot tells them.
  private answered?: {before: Snapshot | undefined; rows: AgentRow[]};

  constructor(protected readonly host: AgentWindowHost, readonly agent: string, icon: string, title: string, closed: () => void) {
    const m = host.messages();
    this.shell = new DialogShell("agent-window", m.record.close);
    this.shell.setHeader({icon, title, subtitle: this.row()?.name});
    this.shell.setSaveMode("now", m.settings.save_now);
    this.shell.onClosed = () => {
      this.shell.dialog.remove();
      closed();
    };
  }

  /** The agent as it is now; undefined once it is no longer there. */
  protected row(): AgentRow | undefined {
    const snapshot = this.host.snapshot(), answer = this.answered;
    return (answer && answer.before === snapshot ? answer.rows : snapshot?.agents ?? []).find(agent => agent.id === this.agent);
  }

  /** Writes the window again from what holds. */
  abstract update(): void;

  open(root: Node) {
    this.update();
    this.shell.show(root);
    this.shell.focusTitle();
  }

  /** The list of one setting; undefined for one the agent does not have. */
  protected list(agent: AgentRow, key: AgentSetting, title: string): HTMLSelectElement | undefined {
    const state = agent.settings?.[key], m = this.host.messages(), language = this.host.language();
    if (!state) return undefined;
    let list = this.lists.get(key);
    if (!list) {
      list = document.createElement("select");
      list.dataset.setting = key;
      this.lists.set(key, list);
      // The agent's own value is given back to it: it then follows what its compose file says.
      list.onchange = () => {
        const own = this.row()?.settings?.[key]?.own;
        if (own !== undefined) void this.send({values: {[key]: this.choice(list!.value, own)}}, list!);
      };
    }
    // A value set outside these choices is shown among them.
    const choices = agentSettingChoices[key], values = [...new Set([...choices, state.own, state.value])];
    if (key !== "log_level") values.sort((a, b) => Number(a) - Number(b));
    const options = values.map(value => {
      const text = agentSettingText(m, language, key, value);
      return new Option(value === state.own ? fillText(m.source_list.default_value, {value: text}) : text, String(value));
    });
    const written = (items: ArrayLike<HTMLOptionElement>) => JSON.stringify([...Array.from(items, item => [item.value, item.text])]);
    if (written(list.options) !== written(options)) list.replaceChildren(...options);
    if (!list.disabled) list.value = String(state.value);
    list.setAttribute("aria-label", title);
    return list;
  }

  private choice(value: string, own: string | number): string | number | null {
    return value === String(own) ? null : typeof own === "number" ? Number(value) : value;
  }

  /** Saves one change. The field keeps the focus; a refusal is told above, and the window shows what holds. */
  protected async send(change: {name: string | null} | {values: Partial<Record<AgentSetting, string | number | null>>}, field: HTMLSelectElement | HTMLInputElement) {
    const hass = this.host.hass(), m = this.host.messages(), root = field.getRootNode() as ShadowRoot | Document;
    if (!hass || field.disabled) return;
    const held = root.activeElement === field, before = this.host.snapshot();
    this.shell.clearBanner();
    field.disabled = true;
    try {
      const {agents} = await hass.callWS<{agents: AgentRow[]}>({type: "ha_network_center/set_agent_settings", agent_id: this.agent, ...change});
      this.answered = {before, rows: agents};
      console.info("[ha_network_center] Agent settings saved");
    } catch (error) {
      const code = requestErrorCode(error);
      console.warn("[ha_network_center] Agent settings refused: code=%s", code);
      this.shell.showBanner("warning", m.record.conflict_title, code === "not_found" ? m.agents.changed : m.agents.failed);
    } finally {
      field.disabled = false;
      this.update();
      if (held && this.shell.dialog.open && (root.activeElement ?? this.shell.dialog) === this.shell.dialog) field.focus({preventScroll: true});
    }
  }
}

/** The settings of the agent itself: its name, its log, how often each function starts again. */
class AgentControlsWindow extends AgentTuningWindow {
  private readonly name = document.createElement("input");
  private readonly loud = document.createElement("p");
  private readonly cycle = document.createElement("span");
  private drawn = "";

  constructor(host: AgentWindowHost, agent: string, closed: () => void) {
    super(host, agent, "mdi:tune-variant", host.messages().agents.controls_title, closed);
    this.name.type = "text";
    this.name.maxLength = agentNameLimit;
    this.name.autocomplete = "off";
    this.name.spellcheck = false;
    this.name.onchange = () => {
      const agent = this.row(), typed = this.name.value.trim();
      if (agent && typed !== agent.name) void this.send({name: typed && typed !== agent.own_name ? typed : null}, this.name);
    };
    this.loud.className = "agent-loud-note";
    this.cycle.className = "agent-setting-fixed";
  }

  update() {
    const agent = this.row(), m = this.host.messages(), words = m.agents, language = this.host.language();
    if (!agent) return;
    this.shell.setHeader({icon: "mdi:tune-variant", title: words.controls_title, subtitle: agent.name});
    const root = this.name.getRootNode() as ShadowRoot | Document;
    if (!this.name.disabled && root.activeElement !== this.name) this.name.value = agent.name;
    // The name the agent has of its own shows where it would come back.
    this.name.placeholder = agent.own_name ?? agent.name;
    this.name.setAttribute("aria-label", words.name_label);
    const log = this.list(agent, "log_level", words.log_label), sweep = this.list(agent, "sweep_every", words.functions.sweep);
    const ping = this.list(agent, "ping_every", words.ping_label), hours = this.host.snapshot()?.probe_cycle?.interval_hours;
    this.loud.textContent = words.log_note;
    this.cycle.textContent = hours ? durationText(language, hours * 3600, {unitDisplay: "long", exact: true}) : "";
    const loud = agent.settings?.log_level?.value === "DEBUG";
    // Its lines are written once: a list that is open stays open while the agent goes on telling its figures.
    const drawn = JSON.stringify([language, !!log, loud, !!sweep, !!ping, !!hours]);
    if (drawn === this.drawn) return;
    this.drawn = drawn;
    const who = document.createElement("div"), pace = document.createElement("div"), title = document.createElement("h4"), foot = document.createElement("p");
    who.className = pace.className = "agent-settings-group";
    who.append(agentSettingRow(words.name_label, words.name_hint, this.name),
      ...(log ? [agentSettingRow(words.log_label, words.log_hint, log)] : []), ...(loud ? [this.loud] : []));
    title.textContent = words.rhythm;
    pace.append(title, ...(sweep ? [agentSettingRow(words.functions.sweep, words.sweep_hint, sweep)] : []),
      ...(ping ? [agentSettingRow(words.ping_label, words.ping_hint, ping)] : []),
      ...(hours ? [agentSettingRow(words.ask_label, fillText(words.ask_hint, {names: m.source_map.groups.names, sources: m.settings.sections.sources}), this.cycle)] : []));
    foot.className = "nc-field-help";
    foot.textContent = agent.settings ? words.stays : words.older;
    this.shell.body.replaceChildren(who, ...(sweep || ping ? [pace] : []), foot);
  }
}

/** The Wi-Fi listening of an agent: what it hears, then the radio it follows and how it listens. */
class AgentListenerWindow extends AgentTuningWindow {
  private readonly facts = document.createElement("div");
  private readonly group = document.createElement("div");
  private drawn = "";

  /** ``listener`` gives the listener as it was read last, and ``block`` what it hears; ``follow`` saves the radio it follows. */
  constructor(host: AgentWindowHost, agent: string, private readonly listener: () => ListenerRow | undefined,
              private readonly block: (listener: ListenerRow) => HTMLElement,
              private readonly radios: (listener: ListenerRow) => FollowableRadio[],
              private readonly follow: (listener: ListenerRow, bssid: string | null, list: HTMLSelectElement) => void, closed: () => void) {
    super(host, agent, "mdi:access-point", host.messages().agents.functions.wifi, closed);
    this.group.className = "agent-settings-group";
    this.shell.body.append(this.facts, this.group);
  }

  update() {
    const agent = this.row(), listener = this.listener(), m = this.host.messages(), words = m.agents;
    if (!agent) return;
    if (listener) {
      const block = this.block(listener);
      if (this.facts.innerHTML !== block.outerHTML) this.facts.replaceChildren(block);
    }
    const radios = listener ? this.radios(listener) : [];
    const chosen = listener && listener.can_follow && listener.state !== "offline"
      ? followList(m, listener, radios, (bssid, list) => this.follow(listener, bssid, list)) : undefined;
    const hint = listener ? followHint(m, listener) : "";
    const drawn = JSON.stringify([this.host.language(), chosen?.outerHTML, chosen?.value, hint, !!agent.settings?.wifi_dwell_ms, !!agent.settings?.wifi_away_after]);
    const dwell = this.list(agent, "wifi_dwell_ms", words.dwell_label), away = this.list(agent, "wifi_away_after", words.away_label);
    if (drawn === this.drawn) return;
    this.drawn = drawn;
    const held = !!this.group.querySelector("select[data-listener]:focus");
    this.group.replaceChildren(...(chosen ? [agentSettingRow(m.listeners.follow_label, hint, chosen)] : []),
      ...(dwell ? [agentSettingRow(words.dwell_label, words.dwell_hint, dwell)] : []),
      ...(away ? [agentSettingRow(words.away_label, words.away_hint, away)] : []));
    this.group.hidden = !this.group.childElementCount;
    if (held) chosen?.focus({preventScroll: true});
  }

  /** The list of radios is written again from what holds: a refused choice leaves it. */
  forget() {
    this.drawn = "";
  }
}
