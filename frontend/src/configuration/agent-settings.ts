// Configuration › Agents: what sees the network from another machine on behalf of Network Center.
//
// One card per agent (`agent-card.ts`), with its functions and their switches, each saved at once.
// The settings of an agent and those of its Wi-Fi listening each have a window, opened from its
// card (`agent-tuning.ts`). The listeners that run
// in no agent (an ESPHome device, for instance) keep a block of their own, under the switch that
// reads them all. Without an agent nor a listener, the section says that it is optional.

/** How often the listeners are read again while they are in view, in milliseconds: no snapshot tells their figures. */
const listenersReadEvery = 15_000;

interface AgentSettingsHost extends AgentWindowHost {
  /** The listeners as they were read last; undefined before the first reading. */
  listeners(): ListenerRow[] | undefined;
  /** One line of a source, drawn as in the detail of the first page. */
  row(item: SourceItem, victims: TopologyNode[]): HTMLElement;
  /** Reads the listeners again; false when they could not be read. */
  read(): Promise<boolean>;
}

class AgentSettings {
  readonly element = document.createElement("div");
  readonly status = document.createElement("p");
  private intro = document.createElement("p");
  private cards = document.createElement("div");
  private switches = document.createElement("ul");
  private blocks = document.createElement("div");
  private add = document.createElement("button");
  private drawn = "";
  // The window that sets one agent, or its Wi-Fi listening, while it is open.
  private window?: AgentTuningWindow;
  private reading?: number;
  // The switch being saved: another one waits, and it keeps what was asked until the answer.
  private saving?: string;

  constructor(private host: AgentSettingsHost) {
    this.element.className = "agent-settings";
    this.status.className = "display-hint";
    this.status.setAttribute("role", "status");
    this.intro.className = "display-hint";
    this.cards.className = "agent-cards";
    this.switches.className = "source-rows";
    this.blocks.className = "source-listeners";
    this.add.type = "button";
    this.add.className = "agent-command agent-add";
    this.add.onclick = () => this.showLink();
    this.element.append(this.intro, this.status, this.cards, this.add, this.switches, this.blocks);
  }

  private agents(): AgentRow[] {
    return this.host.snapshot()?.agents ?? [];
  }

  /** The source the listeners are read through, once one is installed. */
  private source(): SourceItem | undefined {
    return sourceGroups(this.host.messages(), this.host.hass(), this.host.snapshot())
      .flatMap(group => group.items).find(item => item.key === "wifi_listener");
  }

  /** What needs a look, each by its name: an agent with what is wrong with it, a listener with its state. */
  troubles(): string[] {
    const m = this.host.messages(), snapshot = this.host.snapshot();
    const found = this.agents().flatMap(agent => { const what = agentTrouble(m, agent); return what ? [{id: agent.id, text: agent.name + " · " + what}] : []; });
    // The listener of an agent is told by the name of its agent, once.
    const listeners = (snapshot?.listener_attention ?? []).flatMap(item => {
      const agent = this.agents().find(one => !!item.id && one.listener === item.id);
      return agent && found.some(one => one.id === agent.id) ? []
        : [fillText(m.listeners.summary, {name: agent?.name || item.name || m.listeners.unnamed, state: m.listeners.states[item.state]})];
    });
    return [...found.map(item => item.text), ...listeners];
  }

  /** The section in a few words: how many need a look first, else how many are there. */
  summary(): string {
    const m = this.host.messages(), language = this.host.language(), troubled = this.troubles().length, source = this.source();
    if (troubled) return agentCount(m, language, "to_check", troubled);
    if (this.agents().length) return agentCount(m, language, "online_count", this.agents().length);
    if (!this.host.snapshot()?.sources) return "";
    return !source ? m.agents.none_title : source.state === "off" ? m.source_map.turned_off : sentenceStart(m.listeners.states.listening, language);
  }

  /** Writes the cards and the listeners that run in no agent; what has the focus keeps it. */
  update() {
    const m = this.host.messages(), language = this.host.language(), agents = this.agents();
    const listeners = this.host.listeners(), source = this.source();
    const own = new Set(agents.map(agent => agent.listener).filter(Boolean));
    const alone = (listeners ?? []).filter(listener => !listener.id || !own.has(listener.id));
    this.intro.textContent = m.agents.intro;
    this.add.textContent = m.agents.add;
    // The switch that reads every listener stands where it means something: for the listeners that
    // run in no agent, and to turn the source on again.
    const line = source && (alone.length || source.state === "off") ? this.host.row(source, []) : undefined;
    const cards = agents.map(agent => agentCard(m, language, agent, listeners?.find(listener => !!listener.id && listener.id === agent.listener), this.commands()));
    if (!agents.length && !alone.length && listeners) cards.push(this.absent(m));
    const blocks = alone.map(listener => this.listenerBlock(listener));
    const chosen = blocks.map(block => block.querySelector("select")?.value ?? "");
    const checked = [...cards].flatMap(card => [...card.querySelectorAll<HTMLInputElement>("input")].map(input => String(input.checked)));
    const drawn = [m.agents.intro, line?.outerHTML ?? "", ...cards.map(card => card.outerHTML), ...checked, ...blocks.map(block => block.outerHTML), ...chosen].join("\n");
    const input = line?.querySelector("input"), former = this.switches.querySelector("input");
    this.window?.update();
    this.keepReading();
    if (drawn === this.drawn) {
      // A refused switch goes back to the state in force.
      if (input && former) former.checked = input.checked;
      return;
    }
    this.drawn = drawn;
    const held = (this.element.getRootNode() as ShadowRoot | Document).activeElement as HTMLElement | null;
    const kept = held && this.element.contains(held) ? held.dataset : undefined;
    this.cards.replaceChildren(...cards);
    this.switches.replaceChildren(...(line ? [line] : []));
    this.blocks.replaceChildren(...blocks);
    if (kept?.agentKey) this.element.querySelector<HTMLElement>(`[data-agent-key="${CSS.escape(kept.agentKey)}"]`)?.focus({preventScroll: true});
    else if (kept?.source) this.element.querySelector<HTMLElement>(`[data-source="${CSS.escape(kept.source)}"]`)?.focus({preventScroll: true});
    else if (kept?.listener) this.list(kept.listener)?.focus({preventScroll: true});
  }

  /** What is shown while nothing is installed: that it is optional, what an agent is for, and how to install one. */
  private absent(m: TopologyMessages): HTMLElement {
    const block = document.createElement("section"), title = document.createElement("h4"), text = document.createElement("p"), link = document.createElement("a");
    block.className = "agent-card agent-none";
    title.textContent = m.agents.none_title;
    text.textContent = m.agents.none_text;
    link.href = agentGuide(this.host.language());
    link.target = "_blank";
    link.rel = "noreferrer";
    link.dataset.external = "";
    link.textContent = m.agents.install;
    block.append(title, text, link);
    return block;
  }

  /** Reads the listeners again now and then while they are in view, but never under a list that is being used. */
  private keepReading() {
    const root = this.element.getRootNode() as ShadowRoot | Document;
    const watched = () => (!!this.window?.shell.dialog.open || this.element.getClientRects().length > 0)
      && (!!this.host.listeners()?.length || this.agents().some(agent => agent.functions.wifi?.on));
    if (this.reading !== undefined || !watched()) return;
    this.reading = window.setTimeout(() => {
      this.reading = undefined;
      if (!watched()) return;
      if (document.hidden || this.blocks.contains(root.activeElement)) this.keepReading();
      else void this.host.read();
    }, listenersReadEvery);
  }

  /** The declared radios a listener may follow. */
  private radios(listener: ListenerRow): FollowableRadio[] {
    return followableRadios(this.host.messages(), this.host.language(), this.host.snapshot()?.nodes ?? [], listener.bands ?? []);
  }

  /** One listener's block, with the radio it follows and what it hears. */
  private listenerBlock(listener: ListenerRow): HTMLElement {
    const source = this.source();
    return listenerBlock(this.host.messages(), this.host.language(), listener, this.radios(listener),
      source && source.state !== "off" ? (bssid, list) => void this.follow(listener, bssid, list) : undefined, this.host.snapshot()?.version);
  }

  // What the commands of a card do ---------------------------------------------------------------

  private commands(): AgentCardHandlers {
    // A card stays as it is while nothing it shows changed: a window opens on the agent as it is now.
    const now = (agent: AgentRow) => this.agents().find(one => one.id === agent.id) ?? agent;
    return {
      nameOf: id => this.host.snapshot()?.nodes.find(node => node.node_id === id)?.name,
      turn: (agent, key, on) => void this.ask(agent.id + ":" + key,
        {type: "ha_network_center/set_agent_function", agent_id: agent.id, function: key, on}, "Agent function"),
      check: (agent, key) => void this.ask(agent.id + ":" + key + ":check",
        {type: "ha_network_center/check_agent_function", agent_id: agent.id, function: key}, "Agent check"),
      controls: agent => this.show(new AgentControlsWindow(this.host, agent.id, () => { this.window = undefined; })),
      settings: agent => this.showListener(now(agent)),
      choose: agent => this.showFollowed(now(agent)),
      remove: agent => this.showRemoval(now(agent)),
      connect: agent => this.showLink(now(agent)),
    };
  }

  /** Sends one command about an agent; a refusal is told above the cards, which show what holds. */
  private async ask(key: string, message: {type: string; agent_id: string; function: AgentFunction; on?: boolean}, what: string) {
    const hass = this.host.hass();
    if (!hass || this.saving) {
      this.drawn = "";
      this.update();
      return;
    }
    this.saving = key;
    this.status.textContent = "";
    try {
      await hass.callWS(message);
      console.info("[ha_network_center] %s sent", what);
    } catch (error) {
      console.warn("[ha_network_center] " + what + " refused: code=%s", requestErrorCode(error));
      this.status.textContent = this.host.messages().agents.failed;
    } finally {
      this.saving = undefined;
      // The switch on screen holds what was asked: it is written again from what holds.
      this.drawn = "";
      this.update();
    }
  }

  private show(window: AgentTuningWindow) {
    this.window = window;
    window.open(this.element.getRootNode());
  }

  /** The settings of the listener that runs in an agent, over the section. */
  private showListener(agent: AgentRow) {
    this.show(new AgentListenerWindow(this.host, agent.id,
      () => this.host.listeners()?.find(item => !!item.id && item.id === agent.listener),
      listener => listenerBlock(this.host.messages(), this.host.language(), listener, this.radios(listener), undefined, this.host.snapshot()?.version),
      listener => this.radios(listener), (listener, bssid, list) => void this.follow(listener, bssid, list), () => { this.window = undefined; }));
  }

  /** The equipment the ping of an agent follows, chosen in a window. */
  private showFollowed(agent: AgentRow) {
    const hass = this.host.hass(), snapshot = this.host.snapshot();
    if (hass && snapshot) new FollowedWindow(hass, this.host.messages(), this.host.language(), agent, snapshot).open(this.element.getRootNode());
  }

  /** How Network Center reaches an agent: one to add, or the one whose connection changes. */
  private showLink(agent?: AgentRow) {
    const hass = this.host.hass();
    if (hass) new AgentLinkWindow(hass, this.host.messages(), this.host.language(), agent, () => this.update()).open(this.element.getRootNode());
  }

  /** Whether to remove an agent that is gone, and what goes with it. */
  private showRemoval(agent: AgentRow) {
    const hass = this.host.hass(), m = this.host.messages(), words = m.agents;
    if (!hass) return;
    const window = new DeclarationWindow("agent-window", {icon: "mdi:lan-disconnect", title: fillText(words.remove_title, {name: agent.name})}, m);
    const text = document.createElement("p");
    // Its one command is not named Save: how it saves goes without saying.
    window.shell.setSaveMode("staged", "");
    text.textContent = agent.mode === "direct" ? words.remove_direct : words.remove_text;
    window.shell.body.replaceChildren(text);
    window.footer([{label: words.remove_action, kind: "destructive", onClick: () => void window.send(hass,
      {type: "ha_network_center/remove_agent", agent_id: agent.id}, "Agent removal", () => words.failed, () => this.element.querySelector<HTMLElement>("button")?.focus())}]);
    window.open(this.element.getRootNode());
  }

  // The listeners -----------------------------------------------------------------------------------

  private list(listener: string) {
    const place = `select[data-listener="${CSS.escape(listener)}"]`;
    return this.window?.shell.body.querySelector<HTMLSelectElement>(place) ?? this.element.querySelector<HTMLSelectElement>(place);
  }

  /** The listeners could not be read: the section says so and offers to try again. */
  unread() {
    const words = this.host.messages().panel_tasks;
    this.status.replaceChildren(words.unavailable_sources + " ", inventoryButton(words.retry, () => {
      this.status.replaceChildren();
      void this.host.read();
    }));
  }

  /**
   * Saves the radio a listener follows (null: none), then reads the listeners again. The list
   * keeps the focus; a refusal is told above, and the list shows what holds.
   */
  private async follow(listener: ListenerRow, bssid: string | null, list: HTMLSelectElement) {
    const hass = this.host.hass(), words = this.host.messages().listeners, shell = this.window?.shell;
    if (!hass || !listener.id) return;
    this.status.replaceChildren();
    shell?.clearBanner();
    let refusal = "";
    list.disabled = true;
    try {
      await hass.callWS({type: "ha_network_center/set_listener_radio", listener_id: listener.id, bssid, previous: listener.follow ?? null});
      console.info("[ha_network_center] Radio to follow saved: followed=%s", bssid !== null);
    } catch (error) {
      const code = requestErrorCode(error);
      console.warn("[ha_network_center] Radio to follow refused: code=%s", code);
      refusal = code === "settings_changed" ? words.follow_changed : code === "invalid_radio" ? words.follow_invalid : words.follow_failed;
    }
    // The list on screen holds what was chosen: it is always written again, from what holds.
    this.drawn = "";
    if (this.window instanceof AgentListenerWindow) this.window.forget();
    const read = await this.host.read();
    if (refusal && read) {
      if (this.window) this.window.shell.showBanner("warning", this.host.messages().record.conflict_title, refusal);
      else this.status.textContent = refusal;
    }
    const focused = this.list(listener.id);
    if (focused) focused.disabled = false;
    focused?.focus({preventScroll: true});
  }
}
