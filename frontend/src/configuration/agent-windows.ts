// The windows of the agents: which equipment a ping follows, what a new network is, and how
// Network Center reaches an agent that does not call it. Nothing is written before the command
// of a window; a refusal is told inside it.

/** The number of an IPv4 address, or undefined for a text that is none. */
function ipv4Number(address: string | undefined | null): number | undefined {
  const parts = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec(address ?? "")?.slice(1).map(Number);
  return parts && parts.every(part => part <= 255) ? parts.reduce((sum, part) => sum * 256 + part, 0) : undefined;
}

/** Whether an address lies in a network written as "192.168.1.0/24". */
function inNetwork(address: string | undefined | null, network: string): boolean {
  const [base, prefix] = network.split("/"), first = ipv4Number(base), value = ipv4Number(address), size = 2 ** (32 - Number(prefix));
  return first !== undefined && value !== undefined && value >= first && value < first + size;
}

/** The equipment an agent can ping: an address on one of its networks, but those that have it on another network of the same addresses. */
function agentReach(agent: AgentRow, nodes: TopologyNode[], language: string): TopologyNode[] {
  const chosen = new Set(agent.followed ?? []), others = new Set(agent.same_addresses ?? []);
  const weight = (node: TopologyNode) => chosen.has(node.node_id) ? 0 : ["gateway", "router", "switch", "access_point", "server"].includes(node.node_type ?? "") ? 1 : 2;
  return nodes.filter(node => !others.has(node.node_id) && agent.networks.some(network => inNetwork(node.ip, network.network)))
    // What was chosen before comes first, then what carries the network: they are what a ping is for.
    .sort((a, b) => weight(a) - weight(b) || a.name.localeCompare(b.name, language, {numeric: true}) || a.node_id.localeCompare(b.node_id));
}

/** Which equipment the ping of an agent follows. */
class FollowedWindow {
  private readonly window: DeclarationWindow;
  private readonly chosen: Set<string>;

  constructor(private readonly hass: TopologyHass, private readonly messages: TopologyMessages, private readonly language: string,
              private readonly agent: AgentRow, snapshot: Snapshot) {
    const words = messages.agents, reach = agentReach(agent, snapshot.nodes, language);
    this.chosen = new Set(agent.followed ?? []);
    // What was chosen and is no longer on a network of the agent stays in view, so that it can be given up.
    const lost = snapshot.nodes.filter(node => this.chosen.has(node.node_id) && !reach.includes(node));
    this.window = new DeclarationWindow("agent-window", {icon: "mdi:access-point-check", title: fillText(words.follow_title, {name: agent.name})},
      messages, () => [...this.chosen].sort().join(" "));
    const note = document.createElement("p"), list = document.createElement("ul");
    note.className = "nc-field-help";
    note.textContent = words.follow_text;
    list.className = "nc-stale-list";
    for (const node of [...reach, ...lost]) {
      const item = document.createElement("li"), label = document.createElement("label"), tick = document.createElement("input");
      const name = document.createElement("span"), detail = document.createElement("small");
      tick.type = "checkbox";
      tick.checked = this.chosen.has(node.node_id);
      tick.onchange = () => {
        if (tick.checked) this.chosen.add(node.node_id); else this.chosen.delete(node.node_id);
        this.footer();
      };
      writeName(name, node.name);
      detail.textContent = lost.includes(node) ? words.follow_lost : node.ip ?? "";
      label.append(tick, name, detail);
      item.append(label);
      list.append(item);
    }
    const none = document.createElement("p");
    none.textContent = words.follow_none;
    this.window.shell.body.replaceChildren(note, list.childElementCount ? list : none);
    this.footer();
  }

  private footer() {
    const words = this.messages.agents;
    this.window.footer([{label: this.messages.ports.save, kind: "primary", disabled: !this.window.changed(),
      onClick: () => void this.window.send(this.hass, {type: "ha_network_center/set_agent_followed", agent_id: this.agent.id,
        node_ids: [...this.chosen], previous: this.agent.followed ?? []}, "Followed equipment",
      code => code === "settings_changed" ? words.changed : words.failed, () => undefined)}],
    this.chosen.size ? agentCount(this.messages, this.language, "followed", this.chosen.size) : "");
  }

  open(root: Node) {
    this.window.open(root);
  }
}

/** The networks that an agent stands on and nobody declared, each once, with the agent that tells it first. */
function newAgentNetworks(snapshot: Snapshot): {agent: AgentRow; network: AgentNetwork}[] {
  const found = new Map<string, {agent: AgentRow; network: AgentNetwork}>();
  for (const agent of snapshot.agents ?? []) for (const network of agent.networks) {
    const key = network.router_mac ?? agent.id + network.network;
    if (network.unknown && !found.has(key)) found.set(key, {agent, network});
  }
  return [...found.values()];
}

/** One choice of a window: what it is, then what it does, as a radio button. */
function agentChoice(name: string, value: string, title: string, hint: string, checked: boolean, choose: () => void): HTMLLabelElement {
  const label = document.createElement("label"), radio = document.createElement("input"), text = document.createElement("span"), small = document.createElement("small");
  radio.type = "radio";
  radio.name = name;
  radio.value = value;
  radio.checked = checked;
  radio.onchange = choose;
  text.textContent = title;
  small.textContent = hint;
  label.append(radio, text, small);
  return label;
}

type NetworkAnswer = "router" | "known" | "place" | "skip";

/** What a network that an agent stands on and nobody declared is. Nothing is chosen in advance. */
class NewNetworkWindow {
  private readonly window: DeclarationWindow;
  private readonly routers: TopologyNode[];
  private readonly list = document.createElement("select");
  private answer?: NetworkAnswer;

  constructor(private readonly hass: TopologyHass, private readonly messages: TopologyMessages, language: string,
              private readonly agent: AgentRow, private readonly network: AgentNetwork, snapshot: Snapshot, private readonly saved: (added?: {node_id: string; name: string}) => void) {
    const words = messages.agents;
    this.routers = snapshot.nodes.filter(node => node.node_type === "router" || node.node_type === "gateway")
      .sort((a, b) => a.name.localeCompare(b.name, language, {numeric: true}));
    this.window = new DeclarationWindow("agent-window", {icon: "mdi:lan-connect", title: words.new_question,
      eyebrow: agent.name + " · " + network.network}, messages, () => [this.answer ?? "", this.list.value].join(" "));
    const seen = document.createElement("div"), count = document.createElement("small"), router = document.createElement("span"), note = document.createElement("p");
    seen.className = "agent-window-facts";
    count.textContent = agentCount(messages, language, "new_sees", network.devices ?? 0);
    router.textContent = network.router ? fillText(words.new_address, {address: [network.router, network.router_mac?.toUpperCase()].filter(Boolean).join(" · ")}) : "";
    seen.append(count, ...(network.router ? [router] : []));
    const choices = document.createElement("fieldset");
    choices.className = "nc-assign-choices";
    choices.setAttribute("aria-label", words.new_question);
    const pick = (value: NetworkAnswer) => () => {
      this.answer = value;
      this.list.hidden = value !== "known";
      this.footer();
    };
    const known = agentChoice("agent-network", "known", words.new_known, this.routers.length ? listText(language, this.routers.slice(0, 3).map(node => node.name)) : words.new_known_hint, false, pick("known"));
    this.list.hidden = true;
    this.list.className = "agent-window-list";
    this.list.setAttribute("aria-label", words.new_known);
    this.list.append(new Option("", ""), ...this.routers.map(node => new Option(node.name, node.node_id)));
    this.list.onchange = () => this.footer();
    choices.append(agentChoice("agent-network", "router", words.new_here, words.new_here_hint, false, pick("router")),
      ...(this.routers.length ? [known, this.list] : []),
      agentChoice("agent-network", "place", words.new_place, words.new_place_hint, false, pick("place")),
      agentChoice("agent-network", "skip", words.new_skip, words.new_skip_hint, false, pick("skip")));
    note.className = "nc-field-help";
    note.textContent = agentCount(messages, language, "new_note", network.devices ?? 0);
    this.window.shell.body.replaceChildren(seen, choices, ...(network.devices ? [note] : []));
    this.footer();
  }

  private footer() {
    const words = this.messages.agents, ready = !!this.answer && (this.answer !== "known" || !!this.list.value);
    this.window.shell.setActions([{label: words.new_later, kind: "secondary", onClick: () => this.window.shell.requestClose()},
      {label: this.messages.ports.save, kind: "primary", disabled: !ready, onClick: () => void this.save()}]);
  }

  private async save() {
    const words = this.messages.agents;
    const adds = this.answer === "router" || this.answer === "place";
    let added: {node_id: string; name: string} | undefined;
    const hass = {...this.hass, callWS: async <T,>(message: object) => {
      const answer = await this.hass.callWS<{node_id: string | null; name?: string}>(message as never);
      // A router that was there already is not added; one that is new has the name the agent read of it, when it read one.
      if (adds && answer.node_id) added = {node_id: answer.node_id, name: answer.name ?? ""};
      return answer as T;
    }} as TopologyHass;
    await this.window.send(hass, {type: "ha_network_center/answer_agent_network", agent_id: this.agent.id, network: this.network.network,
      answer: this.answer, ...(this.answer === "known" ? {node_id: this.list.value} : {}),
      ...(adds ? {name: fillText(words.new_name, {name: this.agent.name})} : {})},
    "Agent network", code => code === "settings_changed" || code === "not_found" ? words.changed : words.failed, () => this.saved(added));
  }

  open(root: Node) {
    this.window.open(root);
  }
}

/** How Network Center reaches an agent: over MQTT it calls by itself, over a direct connection it is given an address and a key. */
class AgentLinkWindow {
  private readonly window: DeclarationWindow;
  private readonly address = document.createElement("input");
  private readonly port = document.createElement("input");
  private readonly shown = document.createElement("output");
  /** What installs an agent that is added; an agent already known has its compose file. */
  private readonly install: AgentInstall | undefined;
  private key = "";
  private mode: "mqtt" | "direct";

  /** ``agent`` is the one whose key or whose link changes; without one, an agent is added. */
  constructor(private readonly hass: TopologyHass, private readonly messages: TopologyMessages, language: string,
              private readonly agent: AgentRow | undefined, private readonly saved: () => void) {
    const words = messages.agents;
    // Without a broker in Home Assistant, only one way works.
    const broker = !!hass.config?.components?.includes("mqtt");
    this.mode = agent || !broker ? "direct" : "mqtt";
    const change = agent?.mode === "direct";
    this.window = new DeclarationWindow("agent-window", {icon: "mdi:lan-connect",
      title: change ? fillText(words.change_title, {name: agent.name}) : agent ? agent.name : words.add_title}, messages,
      () => this.mode === "direct" ? [this.address.value.trim(), this.port.value.trim()].join(":") : "");
    // Its command says that it checks, then adds: it is not named Save.
    this.window.shell.setSaveMode("staged", "");
    this.address.value = agent?.address ?? agent?.networks[0]?.address ?? "";
    this.address.inputMode = "decimal";
    this.address.autocomplete = "off";
    this.address.spellcheck = false;
    this.port.value = String(agent?.port ?? agentPort);
    this.port.inputMode = "numeric";
    for (const field of [this.address, this.port]) field.oninput = () => this.footer();
    const choices = document.createElement("fieldset"), question = document.createElement("legend");
    choices.className = "nc-assign-choices";
    question.textContent = words.add_question;
    const ways = [agentChoice("agent-link", "mqtt", words.by_mqtt, broker ? words.by_mqtt_hint : words.by_mqtt_none, broker, () => this.choose("mqtt")),
      agentChoice("agent-link", "direct", words.by_direct, words.by_direct_hint, !broker, () => this.choose("direct"))];
    choices.append(question, ...(broker ? ways : ways.reverse()));
    if (agent) {
      const form = document.createElement("div");
      form.className = "agent-link-form";
      form.append(this.fields(words.address), this.keyField(words.key_hint, words.key), this.note(change));
      this.window.shell.body.replaceChildren(form);
    } else {
      this.install = new AgentInstall(messages, language, choices, {address: this.fields(words.setup.machine), port: this.port, key: this.keyField(words.setup.key_hint), note: this.note(false)},
        text => this.window.shell.showResult(text));
      this.window.shell.dialog.classList.add("agent-install-window");
      this.window.shell.body.replaceChildren(this.install.element);
      if (broker) void this.proposeBroker(this.install);
    }
    this.choose(this.mode);
  }

  /** The broker Home Assistant uses, for the reader not to look for its address. */
  private async proposeBroker(install: AgentInstall) {
    try {
      install.propose(await this.hass.callWS<AgentBroker>({type: "ha_network_center/agent_broker"}));
    } catch (error) {
      // The address is then typed: nothing else waits for it.
      console.warn("[ha_network_center] Broker not read: code=%s", requestErrorCode(error));
    }
  }

  private fields(address: string): HTMLElement {
    const words = this.messages.agents, line = document.createElement("div");
    line.className = "agent-link-address";
    for (const [caption, field] of [[address, this.address], [words.port, this.port]] as const) {
      const label = document.createElement("label"), text = document.createElement("span");
      text.textContent = caption;
      label.append(text, field);
      line.append(label);
    }
    return line;
  }

  /** The key, never written in clear unless it could not be copied; without a title, the step that holds it gives one. */
  private keyField(explained: string, title = ""): HTMLElement {
    const words = this.messages.agents, block = document.createElement("div"), caption = document.createElement("span");
    const line = document.createElement("div"), copy = document.createElement("button"), hint = document.createElement("small");
    block.className = "agent-link-key";
    caption.textContent = title;
    line.className = "agent-link-secret";
    this.shown.textContent = "•••• •••• •••• •••• •••• ••••";
    this.shown.setAttribute("aria-label", words.key);
    copy.type = "button";
    copy.className = "agent-command";
    copy.append(equipmentIcon("device", "mdi:content-copy"), words.copy);
    copy.onclick = async () => {
      if (await copyText(this.key, copy)) this.window.shell.showResult(words.copied);
      else {
        this.shown.textContent = this.key;
        this.shown.dataset.clear = "";
      }
    };
    copy.setAttribute("aria-label", words.copy + " agent_key");
    hint.textContent = explained;
    line.append(this.shown, copy);
    block.append(...(title ? [caption] : []), line, hint);
    return block;
  }

  private note(change: boolean): HTMLElement {
    const words = this.messages.agents, note = document.createElement("p"), text = document.createElement("span");
    note.className = "agent-link-note";
    text.textContent = [change ? words.change_hint : "", words.key_note].filter(Boolean).join(" ");
    note.append(equipmentIcon("device", "mdi:shield-check-outline"), text);
    return note;
  }

  private choose(mode: "mqtt" | "direct") {
    this.mode = mode;
    this.install?.show(mode);
    if (mode === "direct" && !this.key) void this.newKey();
    this.footer();
  }

  /** Network Center makes the key: it is as strong as the connection needs, and never typed. */
  private async newKey() {
    try {
      this.key = (await this.hass.callWS<{key: string}>({type: "ha_network_center/new_agent_key"})).key;
    } catch (error) {
      console.warn("[ha_network_center] Agent key refused: code=%s", requestErrorCode(error));
      this.window.shell.showBanner("warning", this.messages.record.conflict_title, this.messages.agents.refusals.failed);
    }
    this.footer();
  }

  private footer() {
    const words = this.messages.agents;
    if (this.mode === "mqtt") {
      this.window.shell.setActions([{label: this.messages.record.close, kind: "primary", onClick: () => this.window.shell.requestClose()}]);
      return;
    }
    const port = this.port.value.trim();
    const ready = !!this.key && ipv4Number(this.address.value.trim()) !== undefined && isPort(port);
    this.window.shell.setActions([{label: this.messages.removal.cancel, kind: "secondary", onClick: () => this.window.shell.requestClose()},
      {label: this.agent?.mode === "direct" ? words.verify : words.verify_add, kind: "primary", disabled: !ready, onClick: () => void this.save()}]);
  }

  private save() {
    const refusals = this.messages.agents.refusals;
    return this.window.send(this.hass, {type: "ha_network_center/connect_agent", address: this.address.value.trim(), port: Number(this.port.value.trim()),
      key: this.key, ...(this.agent ? {agent_id: this.agent.id} : {})}, "Agent connection",
    code => ({invalid_address: refusals.address, unreachable: refusals.unreachable, refused: refusals.refused, busy: refusals.busy, in_use: refusals.in_use, other_agent: refusals.other_agent} as Record<string, string>)[code]
      ?? refusals.failed, this.saved);
  }

  open(root: Node) {
    this.window.open(root);
  }
}

/** The guide of the agents, in the reader's language when there is one. */
const agentGuide = (language: string) => language.startsWith("fr") ? agentInstallGuide.fr : agentInstallGuide.en;
