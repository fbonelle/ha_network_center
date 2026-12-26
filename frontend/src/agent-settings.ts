// Configuration › Agents: what listens or asks from another machine on behalf of Network Center.
// Today these are the Wi-Fi listeners: the switch that reads them all, then one block per
// listener with its state, what it hears and the radio it follows. Without any, one quiet block
// says that none is installed and that it is optional.

interface AgentSettingsHost {
  hass(): TopologyHass | undefined;
  snapshot(): Snapshot | undefined;
  messages(): TopologyMessages;
  language(): string;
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
  private switches = document.createElement("ul");
  private blocks = document.createElement("div");
  private drawn = "";

  constructor(private host: AgentSettingsHost) {
    this.element.className = "agent-settings";
    this.status.className = "display-hint";
    this.status.setAttribute("role", "status");
    this.switches.className = "source-rows";
    this.blocks.className = "source-listeners";
    this.element.append(this.status, this.switches, this.blocks);
  }

  /** The source the listeners are read through, once one is installed. */
  private source(): SourceItem | undefined {
    return sourceGroups(this.host.messages(), this.host.hass(), this.host.snapshot())
      .flatMap(group => group.items).find(item => item.key === "wifi_listener");
  }

  /** The section in a few words: what is wrong with a listener first, else whether they are read. */
  summary(): string {
    const m = this.host.messages(), troubled = this.host.snapshot()?.listener_attention ?? [], source = this.source();
    if (troubled.length) return troubled.map(item => fillText(m.listeners.summary,
      {name: item.name || m.listeners.unnamed, state: m.listeners.states[item.state]})).join(" ; ");
    if (!this.host.snapshot()?.sources) return "";
    return !source ? m.listeners.none_title : source.state === "off" ? m.source_map.turned_off : sentenceStart(m.listeners.states.listening, this.host.language());
  }

  /** Writes the switch and the blocks; what has the focus keeps it. */
  update() {
    const m = this.host.messages(), language = this.host.language(), snapshot = this.host.snapshot();
    const source = this.source(), listeners = this.host.listeners();
    const line = source && this.host.row(source, []);
    const blocks = !listeners ? [] : !listeners.length ? [absentListeners(m)] : listeners.map(listener => listenerBlock(m, language, listener,
      followableRadios(m, language, snapshot?.nodes ?? [], listener.bands ?? []),
      source && source.state !== "off" ? (bssid, list) => void this.follow(listener, bssid, list) : undefined, snapshot?.version));
    const input = line?.querySelector("input"), former = this.switches.querySelector("input");
    const chosen = blocks.map(block => block.querySelector("select")?.value ?? "");
    const drawn = [line?.outerHTML ?? "", ...blocks.map(block => block.outerHTML), ...chosen].join("\n");
    if (drawn === this.drawn) {
      // A refused switch goes back to the state in force.
      if (input && former) former.checked = input.checked;
      return;
    }
    this.drawn = drawn;
    const held = (this.element.getRootNode() as ShadowRoot | Document).activeElement as HTMLElement | null;
    const kept = held && this.element.contains(held) ? held.dataset : undefined;
    this.switches.replaceChildren(...(line ? [line] : []));
    this.blocks.replaceChildren(...blocks);
    if (kept?.source) this.element.querySelector<HTMLElement>(`[data-source="${CSS.escape(kept.source)}"]`)?.focus({preventScroll: true});
    else if (kept?.listener) this.list(kept.listener)?.focus({preventScroll: true});
  }

  private list(listener: string) {
    return this.element.querySelector<HTMLSelectElement>(`select[data-listener="${CSS.escape(listener)}"]`);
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
    const hass = this.host.hass(), words = this.host.messages().listeners;
    if (!hass || !listener.id) return;
    this.status.replaceChildren();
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
    const read = await this.host.read();
    if (refusal && read) this.status.textContent = refusal;
    const focused = this.list(listener.id);
    if (focused) focused.disabled = false;
    focused?.focus({preventScroll: true});
  }
}
