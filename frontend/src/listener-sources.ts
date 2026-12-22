// What Configuration → Network sources says of the Wi-Fi listeners.
//
// A listener is optional and there may be several. Each has its own block under the source
// switch: its name, its state, what it hears, and, when something is wrong with it, what
// to do, in the warning tone. Without any listener the source is neither a switch nor an
// unavailable integration: one quiet block says that none is installed and that it is optional.

/** One listener as the `network_sources` command describes it. */
interface ListenerRow {
  id?: string;
  name?: string | null;
  state: "listening" | "idle" | "error" | "offline";
  /** The bands it hears, while it is online. */
  bands?: number[];
  /** The declared radios it listens to, and the clients it hears, while it is online. */
  radios?: number;
  clients?: number;
  /** Since when it is offline. */
  since?: string;
}

/** Whether a listener needs the administrator: it is offline, or its capture stopped. */
function listenerNeedsAttention(listener: ListenerRow): boolean {
  return listener.state === "offline" || listener.state === "error";
}

/** What a listener hears: its bands, the radios it listens to and the clients it hears. */
function listenerFacts(messages: TopologyMessages, language: string, listener: ListenerRow): string {
  const words = messages.listeners;
  const count = (one: string, other: string, value: number) =>
    (new Intl.PluralRules(language).select(value) === "one" ? one : other).replace("{count}", value.toLocaleString(language));
  const bands = [...(listener.bands ?? [])].sort((a, b) => a - b).map(band => band.toLocaleString(language) + " GHz");
  return [bands.length ? words.hears.replace("{bands}", new Intl.ListFormat(language, {type: "conjunction"}).format(bands)) : "",
    listener.radios != null ? count(words.radios_one, words.radios_other, listener.radios) : "",
    listener.clients != null ? count(words.clients_one, words.clients_other, listener.clients) : ""].filter(Boolean).join(" · ");
}

/** What is wrong with a listener and what it means, or nothing for one that is fine. */
function listenerHint(messages: TopologyMessages, language: string, listener: ListenerRow): string {
  const words = messages.listeners;
  if (listener.state === "error") return words.error_hint;
  if (listener.state !== "offline") return "";
  const since = listener.since ? Date.parse(listener.since) : NaN;
  return Number.isFinite(since) ? words.offline_since.replace("{time}", formatTopologyMoment(language, since)) : words.offline_hint;
}

/** One listener's block: its name and state, then what it hears or what is wrong. */
function listenerBlock(messages: TopologyMessages, language: string, listener: ListenerRow): HTMLElement {
  const block = document.createElement("div"), head = document.createElement("div");
  const name = document.createElement("strong"), state = document.createElement("span");
  block.className = "source-listener";
  head.className = "source-listener-head";
  name.textContent = listener.name || messages.listeners.unnamed;
  state.className = "source-listener-state";
  state.textContent = messages.listeners.states[listener.state];
  head.append(name, state);
  block.append(head);
  if (listenerNeedsAttention(listener)) block.dataset.attention = "";
  for (const text of [listenerFacts(messages, language, listener), listenerHint(messages, language, listener)]) {
    if (!text) continue;
    const line = document.createElement("small");
    line.textContent = text;
    block.append(line);
  }
  return block;
}

/** How many listeners of a source need attention, in words, or nothing when none does. */
function listenersToCheck(messages: TopologyMessages, language: string, listeners: ListenerRow[]): string {
  const count = listeners.filter(listenerNeedsAttention).length;
  if (!count) return "";
  const words = messages.listeners;
  return (new Intl.PluralRules(language).select(count) === "one" ? words.to_check_one : words.to_check_other)
    .replace("{count}", count.toLocaleString(language));
}

/** The block shown in place of the source while no listener is installed. */
function absentListeners(messages: TopologyMessages): HTMLElement {
  const block = document.createElement("div"), name = document.createElement("strong");
  const title = document.createElement("span"), text = document.createElement("small");
  block.className = "source-absent";
  name.textContent = messages.listeners.name;
  title.textContent = messages.listeners.none_title;
  text.textContent = messages.listeners.none_text;
  block.append(name, title, text);
  return block;
}
