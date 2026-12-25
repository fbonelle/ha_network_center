// What Configuration → Network sources says of the Wi-Fi listeners.
//
// A listener is optional and there may be several. Each has its own block under the source
// switch: its name, its state, what it hears, and, when something is wrong with it, what
// to do, in the warning tone. Without any listener the source is neither a switch nor an
// unavailable integration: one quiet block says that none is installed and that it is optional.
//
// A listener that can be told so offers the radio to follow: a list of the declared radios
// it can hear, by the name of their equipment, their band and, when a listener hears it,
// their channel. It then stays on that radio; "Automatic" shares its time between them all.

/** One listener as the `network_sources` command describes it. */
interface ListenerRow {
  id?: string;
  name?: string | null;
  state: "listening" | "idle" | "error" | "offline";
  /** The version it announces, and how it differs from the integration's when the two compare. */
  version?: string;
  version_gap?: ListenerVersion["gap"];
  /** The bands it hears, while it is online. */
  bands?: number[];
  /** The declared radios it listens to, and the clients it hears, while it is online. */
  radios?: number;
  clients?: number;
  /**
   * How well it hears the declared radios it is given: how many read good, fair and weak, how
   * many it does not hear, the level of the radio it follows when it hears it, and the radios
   * it hears weakly, the weakest first.
   */
  reception?: {good?: number; fair?: number; weak?: number; silent?: number; followed?: "good" | "fair" | "weak";
    weak_radios?: {name?: string; band_ghz?: number; index?: number}[]};
  /** The frames it hears and drops, a minute. */
  frames_per_minute?: number;
  dropped_per_minute?: number;
  /** Since when it is offline. */
  since?: string;
  /** Whether it can be told a radio to follow, and the BSSID that names the radio chosen for it. */
  can_follow?: boolean;
  follow?: string;
  /** What it does with that radio (silent: searched for too long), and since when. */
  follow_state?: "tuned" | "searching" | "silent";
  follow_since?: string;
}

/** A declared radio a listener may follow: the BSSID that names it, and what the list shows. */
interface FollowableRadio { bssid: string; node: string; label: string }

/** A radio by the name of its equipment, its band and its place among the radios of that band. */
function radioName(language: string, name: string, band: number, index?: number): string {
  return name + " · " + radioBandName(language, band, index);
}

/**
 * The declared radios a listener of these bands may follow, in the order of the equipment:
 * those that declare a band it hears and a BSSID. The first BSSID of a radio names it; two
 * radios of one band on one equipment are told apart by their place, and the channel a
 * listener hears is given when one does.
 */
function followableRadios(messages: TopologyMessages, language: string,
    nodes: {name: string; wifi_radios?: WifiRadio[]; heard_radios?: HeardRadio[]}[], bands: number[]): FollowableRadio[] {
  const found: FollowableRadio[] = [];
  for (const node of nodes) {
    const radios = node.wifi_radios ?? [];
    for (const radio of radios) {
      const band = radio.band_ghz;
      const bssids = radio.networks.map(network => network.bssid).filter((bssid): bssid is string => !!bssid).sort();
      if (band == null || !bands.includes(band) || !bssids.length) continue;
      const name = radioName(language, node.name, band, radioPlace(radios, radio, item => item.band_ghz));
      const channel = radioHeardChannel(radio, node.heard_radios);
      found.push({bssid: bssids[0], node: node.name, label: channel == null ? name
        : messages.listeners.follow_channel.replace("{radio}", name).replace("{channel}", channel.toLocaleString(language))});
    }
  }
  return found;
}

/** Whether a listener needs the administrator: it is offline, its capture stopped, or it no longer hears the radio it follows. */
function listenerNeedsAttention(listener: ListenerRow): boolean {
  return listener.state === "offline" || listener.state === "error" || listener.follow_state === "silent";
}

/** What a listener hears: its bands, the radios it listens to and the clients it hears. */
function listenerFacts(messages: TopologyMessages, language: string, listener: ListenerRow): string {
  const words = messages.listeners;
  const count = (forms: PluralForms, value: number) => listenerCount(language, forms, value);
  const bands = [...(listener.bands ?? [])].sort((a, b) => a - b).map(band => band.toLocaleString(language) + " GHz");
  return [bands.length ? words.hears.replace("{bands}", new Intl.ListFormat(language, {type: "conjunction"}).format(bands)) : "",
    listener.radios != null ? count(pluralForms(words, "radios"), listener.radios) : "",
    listener.clients != null ? count(pluralForms(words, "clients"), listener.clients) : ""].filter(Boolean).join(" · ");
}

/** A count in words, in the singular or the plural of the reader's language. */
function listenerCount(language: string, forms: PluralForms, value: number): string {
  return pluralText(forms, language, value).replace("{count}", value.toLocaleString(language));
}

/** How well a listener hears the radios it is given: those heard well, fairly and weakly, then those it does not hear. */
function listenerReception(messages: TopologyMessages, language: string, listener: ListenerRow): string {
  const words = messages.listeners, heard = listener.reception;
  if (!heard) return "";
  if (listener.follow_state === "tuned" && heard.followed) {
    // It stays on the radio it follows: the others are out of its hearing on purpose, which
    // reads as a fault when they are counted as not heard.
    const followed = {good: words.followed_good, fair: words.followed_fair, weak: words.followed_weak}[heard.followed];
    const others = heard.silent ?? 0;
    return others ? followed + " " + listenerCount(language, pluralForms(words, "others_unheard"), others) : followed;
  }
  const parts = ([["good", pluralForms(words, "heard_good")], ["fair", pluralForms(words, "heard_fair")],
    ["weak", pluralForms(words, "heard_weak")], ["silent", pluralForms(words, "heard_silent")]] as const)
    .filter(([level]) => (heard[level] ?? 0) > 0).map(([level, forms]) => listenerCount(language, forms, heard[level] ?? 0));
  return parts.length ? words.reception.replace("{parts}", parts.join(", ")) : "";
}

/** The radios a listener hears weakly, by name, and what to do about it; nothing when it hears none weakly. */
function listenerWeakHint(messages: TopologyMessages, language: string, listener: ListenerRow): string {
  const weak = (listener.reception?.weak_radios ?? []).filter(radio => radio.name && typeof radio.band_ghz === "number");
  return weak.length ? messages.listeners.weak_hint.replace("{radios}", new Intl.ListFormat(language, {type: "conjunction"})
    .format(weak.map(radio => radioName(language, radio.name ?? "", radio.band_ghz ?? 0, radio.index)))) : "";
}

/** The frames a listener hears a minute, and those it drops because it cannot keep up. */
function listenerFrames(messages: TopologyMessages, language: string, listener: ListenerRow): string {
  const words = messages.listeners;
  if (listener.frames_per_minute == null) return "";
  const frames = listenerCount(language, pluralForms(words, "frames"), listener.frames_per_minute);
  if (listener.dropped_per_minute == null) return frames;
  return words.frames_line.replace("{frames}", frames).replace("{dropped}", listener.dropped_per_minute > 0
    ? listenerCount(language, pluralForms(words, "dropped"), listener.dropped_per_minute) : words.dropped_none);
}

/**
 * What is wrong with a listener and what it means, or nothing for one that is fine.
 * ``followed`` is the name of the radio it follows, for a listener that no longer hears it.
 */
function listenerHint(messages: TopologyMessages, language: string, listener: ListenerRow, followed = ""): string {
  const words = messages.listeners;
  if (listener.state === "error") return words.error_hint;
  if (listener.follow_state === "silent" && listener.state === "listening") {
    const lost = listener.follow_since ? Date.parse(listener.follow_since) : NaN;
    return (Number.isFinite(lost) ? words.silent_since.replace("{time}", formatTopologyMoment(language, lost)) : words.silent_hint)
      .replace("{radio}", followed || words.follow_label);
  }
  if (listener.state !== "offline") return "";
  const since = listener.since ? Date.parse(listener.since) : NaN;
  return Number.isFinite(since) ? words.offline_since.replace("{time}", formatTopologyMoment(language, since)) : words.offline_hint;
}

/** What a listener does about the radio to follow, under its list. */
function followHint(messages: TopologyMessages, listener: ListenerRow): string {
  const words = messages.listeners;
  if (!listener.follow) return words.hint_auto;
  // A listener that no longer hears its radio says so above, in the warning tone.
  if (listener.follow_state === "silent") return "";
  return listener.follow_state === "searching" ? words.hint_searching : words.hint_follow;
}

/**
 * One listener's block: its name and state, what it hears or what is wrong, then, for a
 * listener that can be told one, the radio to follow. ``radios`` are the declared radios it
 * may follow and ``choose`` saves a choice (null: automatic); without them the block only reads.
 */
function listenerBlock(messages: TopologyMessages, language: string, listener: ListenerRow,
    radios: FollowableRadio[] = [], choose?: (bssid: string | null, list: HTMLSelectElement) => void, integration = ""): HTMLElement {
  const words = messages.listeners;
  const block = document.createElement("div"), head = document.createElement("div");
  const name = document.createElement("strong"), state = document.createElement("span");
  block.className = "source-listener";
  head.className = "source-listener-head";
  name.textContent = listener.name || words.unnamed;
  state.className = "source-listener-state";
  const silent = listener.follow_state === "silent" && listener.state === "listening";
  state.textContent = words.states[silent ? "silent" : listener.state];
  head.append(name, state);
  block.append(head);
  if (listenerNeedsAttention(listener)) block.dataset.attention = "";
  const followed = radios.find(radio => radio.bssid === listener.follow);
  const line = (text: string, kind = "") => {
    if (!text) return;
    const small = document.createElement("small");
    if (kind) small.className = "source-listener-" + kind;
    small.textContent = text;
    block.append(small);
  };
  line(listenerVersionLine(messages, listener.version, listener.version_gap, integration), "version" + (listener.version_gap ? " source-listener-behind" : ""));
  line(listenerFacts(messages, language, listener));
  line(listenerHint(messages, language, listener, followed?.label));
  // While it listens: how well it hears each radio, with what to do about the weak ones, then its own load.
  if (listener.state === "listening") {
    line(listenerReception(messages, language, listener), "reception");
    line(listenerWeakHint(messages, language, listener), "advice");
    line(listenerFrames(messages, language, listener), "frames");
  }
  // An offline listener keeps its choice: the radios it can hear are not known until it is back.
  if (!listener.can_follow || !choose || listener.state === "offline") return block;
  const label = document.createElement("label"), caption = document.createElement("span"), list = document.createElement("select");
  label.className = "source-listener-follow";
  caption.textContent = words.follow_label;
  list.dataset.listener = listener.id ?? "";
  list.setAttribute("aria-label", words.follow_label + " · " + name.textContent);
  list.append(new Option(words.follow_auto, ""));
  // The radios stand under their equipment, in the order of the equipment.
  for (const node of [...new Set(radios.map(radio => radio.node))]) {
    const group = document.createElement("optgroup");
    group.label = node;
    group.append(...radios.filter(radio => radio.node === node).map(radio => new Option(radio.label, radio.bssid)));
    list.append(group);
  }
  list.value = followed ? followed.bssid : "";
  list.onchange = () => choose(list.value || null, list);
  label.append(caption, list);
  block.append(label);
  line(followHint(messages, listener), "hint");
  return block;
}

/** How many listeners of a source need attention, in words, or nothing when none does. */
function listenersToCheck(messages: TopologyMessages, language: string, listeners: ListenerRow[]): string {
  const count = listeners.filter(listenerNeedsAttention).length;
  if (!count) return "";
  const words = messages.listeners;
  return pluralText(pluralForms(words, "to_check"), language, count)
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
