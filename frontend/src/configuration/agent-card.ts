// Configuration › Agents: one card per agent.
//
// An agent is one Docker service that sees the network it stands on. Its card says who it is
// and whether it is there, how it reaches Network Center when that needs a word, then each of
// its functions with its switch. A function the host cannot offer says why, in the warning
// tone, and offers to look again; an agent that is away says what that changes.

type AgentFunction = "sweep" | "dhcp" | "mdns" | "upnp" | "names" | "ping" | "wifi";
type AgentReason = keyof TopologyMessages["agents"]["reasons"];

/** One private network an agent stands on. */
interface AgentNetwork {
  network: string;
  address: string;
  router?: string;
  router_mac?: string;
  /** The record whose network it is, when Network Center knows one. */
  router_id?: string;
  /** Whether it is another network than the one Home Assistant is on, and whether nobody said yet which one. */
  elsewhere?: boolean;
  unknown?: boolean;
  /** How many devices the agent sees there. */
  devices?: number;
}

/** Where one function of an agent stands: what is asked of it, what it does, and its figures. */
interface AgentFunctionState {
  on: boolean;
  state: "off" | "starting" | "on" | "unavailable";
  reason?: AgentReason;
  /** How often it works, in seconds; how many devices it found, or how many addresses it follows and how many answer. */
  every?: number;
  /** When it last asked, in epoch seconds. */
  at?: number;
  count?: number;
  answering?: number;
}

/** One agent as the snapshot publishes it. */
interface AgentRow {
  id: string;
  name: string;
  /** The name it has of its own, when it was given another one. */
  own_name?: string;
  /** What can be set in it: the value in force, and the one it has of its own. An agent of an earlier version has none. */
  settings?: Partial<Record<AgentSetting, {value: string | number; own: string | number}>>;
  mode: "mqtt" | "direct";
  online: boolean;
  /** Whether its connection is encrypted. */
  encrypted: boolean;
  /** Why a direct connection does not hold. */
  trouble?: "unreachable" | "refused" | "busy";
  address?: string;
  gone_at?: number;
  version?: string;
  devices: number;
  networks: AgentNetwork[];
  functions: Partial<Record<AgentFunction, AgentFunctionState>>;
  /** The Wi-Fi listener that runs in it, and its card. */
  listener?: string;
  interface?: string;
  /** The equipment its ping follows. */
  followed?: string[];
  /** The equipment that has an address of its networks while it stands on another one: its ping cannot follow them. */
  same_addresses?: string[];
  /** The port of a direct connection. */
  port?: number;
}

/** The functions, in the order the card shows them. */
const agentFunctions: AgentFunction[] = ["sweep", "dhcp", "mdns", "upnp", "names", "ping", "wifi"];

/** How to install an agent, in the guide of the reader's language when there is one. */
const agentInstallGuide = {
  en: "https://github.com/fbonelle/ha_network_center/blob/main/agent/README.md",
  fr: "https://github.com/fbonelle/ha_network_center/blob/main/agent/README.fr.md",
};

/** A count in the words of the agents. */
function agentCount(m: TopologyMessages, language: string, key: "online_count" | "to_check" | "every" | "devices" | "announced" | "followed" | "unanswered"
    | "names_on" | "offline_effect" | "new_text" | "new_sees" | "new_note", count: number, values: Record<string, string> = {}): string {
  return fillText(pluralText(pluralForms(m.agents, key), language, count), {count: count.toLocaleString(language), ...values});
}

/** Whether the password of an agent crosses from one network to another without encryption. */
const agentExposed = (agent: AgentRow) =>
  agent.mode === "mqtt" && agent.online && !agent.encrypted && agent.networks.length > 0 && agent.networks.every(network => network.elsewhere);

/** What an agent needs a look for, the gravest first; empty for one that is fine. */
function agentTrouble(m: TopologyMessages, agent: AgentRow): string {
  if (agent.trouble === "refused") return m.agents.refused;
  if (!agent.online) return m.agents.offline;
  const impossible = agentFunctions.find(key => agent.functions[key]?.on && agent.functions[key]?.state === "unavailable");
  if (impossible) return m.agents.functions[impossible];
  return agentExposed(agent) ? m.agents.by_mqtt : "";
}

/** Whose network an agent stands on, that network, then the version of the agent. */
function agentPlace(m: TopologyMessages, agent: AgentRow, nameOf: (id: string) => string | undefined): string {
  const network = agent.networks[0], router = network?.router_id && nameOf(network.router_id);
  return [router ? fillText(m.agents.network_of, {name: router}) : "", ...agent.networks.map(item => item.network), network ? "" : agent.address,
    agent.version ? fillText(m.agents.version, {version: agent.version}) : ""].filter(Boolean).join(" · ");
}

/** What a function does or finds now, or why it cannot. */
function agentFunctionText(m: TopologyMessages, language: string, agent: AgentRow, key: AgentFunction, listener?: ListenerRow): string {
  const words = m.agents, state = agent.functions[key];
  if (!state) return "";
  if (state.state === "unavailable") return agentReasonText(m, state.reason, agent.interface)
    + (state.on && state.reason !== "failed" ? " " + words.rest : "");
  const devices = state.count ? agentCount(m, language, "devices", state.count) : "";
  const working = state.on && state.state === "on";
  const what = key === "sweep" ? [agentCount(m, language, "every", Math.max(1, Math.round((state.every ?? 300) / 60))), working ? devices : ""]
    // It asked, and nobody was heard: these two answer to a port of the machine, which a firewall may hold.
    : (key === "mdns" || key === "upnp") && working && state.at && !state.count ? [words.unheard]
    : key === "mdns" && working && state.count ? [agentCount(m, language, "announced", state.count)]
    : key === "upnp" && working && devices ? [fillText(words.upnp_on, {devices})]
    : key === "names" && working && state.count ? [agentCount(m, language, "names_on", state.count)]
    : key === "ping" && working && state.count ? agentPingText(m, language, state)
    : key === "wifi" && working && listener ? agentListenerText(m, language, listener)
    : [words.hints[key]];
  // What was asked and is not done yet comes last: the sentence that says what the function is stays in place.
  const pending = state.on && state.state === "starting" ? words.starting : state.on !== (state.state !== "off") ? words.waiting : "";
  return [...what, pending].filter(Boolean).join(" · ");
}

/** Why a function is impossible, the card being named when it is about one. */
function agentReasonText(m: TopologyMessages, reason: AgentReason | undefined, card = ""): string {
  return fillText(m.agents.reasons[reason ?? "failed"], {card: card || "Wi-Fi"});
}

/** The equipment a ping follows, and whether each one answers. */
function agentPingText(m: TopologyMessages, language: string, state: AgentFunctionState): string[] {
  const count = state.count ?? 0, silent = Math.max(0, count - (state.answering ?? count));
  return [agentCount(m, language, "followed", count), silent ? agentCount(m, language, "unanswered", silent) : m.agents.all_answer];
}

/** What the Wi-Fi card of an agent hears, or what is wrong with it. */
function agentListenerText(m: TopologyMessages, language: string, listener: ListenerRow): string[] {
  if (listenerNeedsAttention(listener)) return [sentenceStart(m.listeners.states[listener.follow_state === "silent" ? "silent" : listener.state], language)];
  return [listenerFacts(m, language, listener)];
}

/** What the absence of an agent changes, and since when it is away. */
function agentAwayText(m: TopologyMessages, language: string, agent: AgentRow): string {
  const words = m.agents;
  return [agent.gone_at ? fillText(words.offline_since, {time: formatTopologyMoment(language, agent.gone_at * 1000)}) : words.offline + ".",
    agent.devices ? agentCount(m, language, "offline_effect", agent.devices) : "", words.offline_kept].filter(Boolean).join(" ");
}

/** What the commands of a card do; the section holds them. */
interface AgentCardHandlers {
  nameOf(id: string): string | undefined;
  turn(agent: AgentRow, key: AgentFunction, on: boolean): void;
  check(agent: AgentRow, key: AgentFunction): void;
  /** Opens the settings of the agent, and those of its Wi-Fi listening. */
  controls(agent: AgentRow): void;
  settings(agent: AgentRow): void;
  choose(agent: AgentRow): void;
  remove(agent: AgentRow): void;
  /** Gives a direct connection another key, or replaces MQTT by a direct connection. */
  connect(agent: AgentRow): void;
}

/** The card of one agent, with the listener that runs in it. */
function agentCard(m: TopologyMessages, language: string, agent: AgentRow, listener: ListenerRow | undefined, handlers: AgentCardHandlers): HTMLElement {
  const words = m.agents, card = document.createElement("section");
  card.className = "agent-card";
  card.dataset.agent = agent.id;
  card.toggleAttribute("data-attention", !!agentTrouble(m, agent) || !!agent.functions.wifi?.on && !!listener && listenerNeedsAttention(listener));
  card.append(agentHead(m, agent, handlers));
  const link = agentLinkLine(m, agent);
  if (link) card.append(link);
  if (link) link.append(agentCommand(agent.mode === "direct" ? words.change_key : words.go_direct, agent.id + ":connect", () => handlers.connect(agent)));
  if (agent.trouble === "refused") {
    // Its line says why: another key brings it back, and it may be one that is given up.
    card.append(agentCommand(words.remove, agent.id + ":remove", () => handlers.remove(agent)));
    return card;
  }
  if (!agent.online) {
    const away = document.createElement("p");
    away.className = "agent-away";
    away.textContent = agentAwayText(m, language, agent);
    card.append(away, agentCommand(words.remove, agent.id + ":remove", () => handlers.remove(agent)));
    return card;
  }
  const list = document.createElement("ul");
  list.className = "agent-functions";
  for (const key of agentFunctions) if (agent.functions[key]) list.append(agentFunctionRow(m, language, agent, key, listener, handlers));
  card.append(list);
  return card;
}

/** The icon, the name and the place of an agent, its settings, then whether it is there: a shape as well as a colour. */
function agentHead(m: TopologyMessages, agent: AgentRow, handlers: AgentCardHandlers): HTMLElement {
  const head = document.createElement("div"), who = document.createElement("div"), name = document.createElement("h4");
  const place = document.createElement("small"), state = document.createElement("span");
  head.className = "agent-head";
  name.textContent = agent.name;
  place.textContent = agentPlace(m, agent, handlers.nameOf);
  if (agent.online && agent.settings?.log_level?.value === "DEBUG") {
    // A detailed log is left on by oversight: the card says it.
    const loud = document.createElement("span");
    loud.className = "agent-loud";
    loud.textContent = m.agents.log_loud;
    place.append(" · ", loud);
  }
  state.className = "agent-state";
  state.dataset.state = agent.online ? "online" : "away";
  state.textContent = agent.trouble === "refused" ? m.agents.refused : agent.online ? m.agents.online : m.agents.offline;
  who.append(name, place);
  head.append(equipmentIcon("device", agent.online ? "mdi:lan-connect" : "mdi:lan-disconnect"), who,
    // One that is away or refused cannot be told anything.
    ...(agent.online && !agent.trouble ? [agentCommand(m.agents.controls, agent.id + ":controls", () => handlers.controls(agent))] : []), state);
  return head;
}

/** How an agent reaches Network Center, when that needs a word: a direct connection, or a password in clear between two networks. */
function agentLinkLine(m: TopologyMessages, agent: AgentRow): HTMLElement | undefined {
  const words = m.agents.link, exposed = agentExposed(agent);
  if (agent.mode === "mqtt" && !exposed) return undefined;
  const line = document.createElement("p"), text = document.createElement("span");
  line.className = "agent-link";
  line.toggleAttribute("data-attention", exposed || !!agent.trouble);
  text.textContent = exposed ? words.plain : agent.trouble === "refused" ? words.refused
    : agent.trouble === "busy" ? words.busy
    : agent.trouble === "unreachable" ? fillText(words.unreachable, {address: agent.address ?? ""}) : words.direct;
  line.append(equipmentIcon("device", exposed ? "mdi:lock-open-alert-outline" : agent.trouble ? "mdi:shield-alert-outline" : "mdi:lock-outline"), text);
  return line;
}

/** A command of a card, drawn as a link; ``key`` gives it the focus back once the card is drawn again. */
function agentCommand(label: string, key: string, run: () => void): HTMLButtonElement {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "agent-command";
  button.textContent = label;
  button.dataset.agentKey = key;
  button.onclick = run;
  return button;
}

/** One function: its name, what it does or why it cannot, its own command, and its switch. */
function agentFunctionRow(m: TopologyMessages, language: string, agent: AgentRow, key: AgentFunction, listener: ListenerRow | undefined,
    handlers: AgentCardHandlers): HTMLElement {
  const words = m.agents, state = agent.functions[key]!, impossible = state.state === "unavailable";
  const row = document.createElement("li"), label = document.createElement("label"), name = document.createElement("strong");
  const text = document.createElement("small"), input = document.createElement("input");
  row.dataset.function = key;
  label.className = "display-switch";
  name.textContent = words.functions[key];
  text.textContent = agentFunctionText(m, language, agent, key, listener);
  // A listener in trouble is told in the warning tone like a function that cannot run.
  row.toggleAttribute("data-impossible", impossible);
  text.toggleAttribute("data-trouble", impossible || key === "wifi" && state.on && !!listener && listenerNeedsAttention(listener));
  input.type = "checkbox";
  input.setAttribute("role", "switch");
  input.setAttribute("aria-label", words.functions[key] + " · " + agent.name);
  // One that was asked stays on although it cannot run: it starts once the host allows it, and can be
  // given up. One that was not asked is not turned on while it cannot run.
  input.checked = state.on;
  input.disabled = impossible && !state.on;
  input.dataset.agentKey = agent.id + ":" + key;
  input.onchange = () => handlers.turn(agent, key, input.checked);
  label.append(name, input);
  row.append(label, text);
  if (impossible) row.append(agentCommand(words.check, agent.id + ":" + key + ":check", () => handlers.check(agent, key)));
  else if (key === "wifi" && state.on && listener) row.append(agentCommand(words.settings, agent.id + ":wifi:settings", () => handlers.settings(agent)));
  else if (key === "ping" && state.on) row.append(agentCommand(words.choose, agent.id + ":ping:choose", () => handlers.choose(agent)));
  return row;
}
