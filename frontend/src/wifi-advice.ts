// Wi-Fi advice: what the radios heard and the signals read suggest changing, the room each
// radio takes on its band drawn to scale, and what is fine as it is. The backend works it out
// (`wifi_advice`); nothing is changed on the equipment.

interface AdviceRadio {
  node_id: string;
  /** The place of the radio among those of its band, when its equipment declares several. */
  index?: number;
}
/** Where some radios should go: the channel, its width when it is not 20 MHz, and what is known of it. */
interface ChannelMove {
  radios: AdviceRadio[];
  channel: number;
  width?: number;
  /** No radio of the home is heard there. */
  free?: boolean;
  utilization?: number;
  /** How many networks of others an analysis heard there. */
  neighbours?: number;
  /** An access point listens for radars there before it starts. */
  radar?: boolean;
}
/** A Zigbee or Thread network of the home, on its own channel of 2.4 GHz. */
interface HomeRadioNetwork {
  name: string;
  channel: number;
}
interface AdviceItem {
  token: string;
  kind: "wide" | "between" | "crowded" | "near" | "shared" | "weak" | "loaded" | "idle";
  level: "act" | "info";
  aside: boolean;
  band_ghz?: number;
  radios?: AdviceRadio[];
  others?: AdviceRadio[];
  either?: boolean;
  channel?: number;
  channels?: number[];
  utilization?: [number, number];
  networks?: number;
  split?: {width: number; channels: number[]};
  to?: ChannelMove[];
  home?: HomeRadioNetwork[];
  home_channel?: number;
  quiet?: {channel: number; utilization: number};
  /** The home broadcasts on 5 or 6 GHz, where the devices that can are better off. */
  faster?: boolean;
  clients?: {node_id: string; signal_dbm: number; band_ghz?: number}[];
  network?: string;
}
/** A radio heard, with the frequencies it takes for certain, in MHz, and the network it belongs to. */
interface ChannelRadio extends AdviceRadio {
  band_ghz: number;
  channel: number;
  width: number;
  low: number;
  high: number;
  network: number;
  utilization?: number;
  stations?: number;
}
interface WifiAdvice {
  advice: AdviceItem[];
  radios: ChannelRadio[];
  /** The Zigbee and Thread networks Home Assistant knows the channel of, with the frequencies they take, in MHz. */
  home: (HomeRadioNetwork & {low: number; high: number})[];
  /** What the analyses of the channels found, once a listener made one. */
  channels?: ChannelUsage[];
  rooms?: QuietRoom[];
  wide?: WideVerdict;
  narrow?: NarrowPlace[];
  fine: {good: number; fair: number; protected: boolean; spread: boolean; clear: HomeRadioNetwork[]; together: string[][]};
}

// What the answer depends on. A load moves at every reading: it asks again by steps of ten
// points only, like a signal by five decibels once it is weak. The channels of Zigbee and Thread
// are not in the snapshot: the time of the reading, by steps of ten minutes, follows them.
function adviceSignature(snapshot: Snapshot): string {
  const limits = snapshot.thresholds;
  return JSON.stringify([Math.floor(Date.now() / 600_000), !!snapshot.channel_analysis, snapshot.channel_analysis?.at, limits?.radio_loaded_percent, limits?.signal_fair_dbm, snapshot.wifi_security?.length ?? 0, snapshot.nodes.map(node => {
    const link = node.link_quality;
    return [node.node_id, node.parent_id, node.observed_wifi_parent_id, node.wifi_radios,
      node.heard_radios?.map(item => [item.bssid, item.channel, item.channel_width_mhz, !item.stations,
        item.utilization == null ? null : Math.floor(item.utilization / 10)]),
      link?.signal_level && [link.signal_level, link.signal_stale, node.wifi_band_ghz, node.effective_status === "online",
        link.signal_level === "weak" ? Math.round((link.signal_dbm ?? 0) / 5) : 0]];
  })]);
}

/** How many pieces of advice ask for something: neither set aside nor given for information. */
function adviceToDo(answer: WifiAdvice | undefined): number {
  return (answer?.advice ?? []).filter(item => item.level === "act" && !item.aside).length;
}

interface AdviceWords {
  title: string;
  text: string;
  /** What to do, with the words that lead to it; empty for what is told for information. */
  todo: string;
  lead: string;
  basis: string;
  /** The channel each radio should take, a line each, then what is known of these channels. */
  moves: string[];
  notes: string;
}

/** Zigbee and Thread networks in words, those of one channel together: "Thread and Zigbee ZHA (channel 20)". */
function homeText(m: TopologyMessages, language: string, home: HomeRadioNetwork[]): string {
  const channels = [...new Set(home.map(item => item.channel))];
  return listText(language, channels.map(channel => listText(language, home.filter(item => item.channel === channel).map(item => item.name))
    + " (" + formatTopologyMessage(m.radios.heard_channel, language, {channel}) + ")"));
}

/** The sentences of one piece of advice, from the names the reader gave to the equipment. */
function adviceWords(m: TopologyMessages, language: string, item: AdviceItem, name: (id: string) => string, limits: Snapshot["thresholds"]): AdviceWords {
  const w = m.wifi_advice;
  const say = (text: string, values: Record<string, string | number>) => formatTopologyMessage(text, language, values);
  // An equipment is named once, and with the place of its radio when it has several of that band.
  const named = (radios: AdviceRadio[] | undefined) => listText(language, [...new Set((radios ?? []).map(radio =>
    name(radio.node_id) + (radio.index && item.band_ghz ? " (" + radioBandName(language, item.band_ghz, radio.index) + ")" : "")))]);
  const band = item.band_ghz ? bandText(language, item.band_ghz) : "", radios = named(item.radios), others = named(item.others);
  const [low, high] = item.utilization ?? [0, 0];
  const load = low === high ? percentText(language, low) : percentText(language, low) + " – " + percentText(language, high);
  const share = item.utilization && limits ? say(high >= limits.radio_loaded_percent ? w.load_over : w.load_under,
    {load, limit: percentText(language, limits.radio_loaded_percent)}) : "";
  // Each radio to move has its line: "Hall → channel 36 · 80 MHz".
  const to = item.to ?? [], moves = to.map(move => named(move.radios) + " → "
    + say(m.radios.heard_channel, {channel: move.channel}) + " · " + (move.width ?? 20).toLocaleString(language) + " MHz");
  const quiet = to.find(move => move.utilization != null);
  // Without an analysis, whether a neighbour is there is not known; with one, how many are.
  const notes = [to.some(move => move.free && move.neighbours == null) ? w.free_note : "",
    ...to.filter(move => move.neighbours).map(move => say(m.channels.neighbours, {channel: move.channel, count: move.neighbours!})), quiet ? say(w.quiet_note, {load: percentText(language, quiet.utilization!)}) : "",
    to.some(move => move.radar) ? w.radar_note : ""].filter(Boolean).join(" ");
  const home = item.home ? homeText(m, language, item.home) : "";
  const told = {moves, notes, basis: ""}, lead = item.level === "act" ? w.do : w.if_slow;
  switch (item.kind) {
    case "wide": return {...told, title: w.wide_title, basis: w.overlap, lead: w.do, todo: say(w.wide_do, {radios}),
      text: [!others ? say(w.wide_alone, {radios}) : say(item.either ? w.wide_either : w.wide_text, {radios, others}),
        home && say(w.also_home, {home})].filter(Boolean).join(" ")};
    case "between": return {...told, title: w.between_title, text: say(w.between_text, {radios, others}), lead: w.do, todo: w.move_do, basis: w.overlap};
    case "crowded": return {...told, title: w.crowded_title, text: [say(w.crowded_text, {radios, others, channel: item.channel ?? ""}), share].filter(Boolean).join(" "),
      lead, todo: w.move_do};
    case "near": return {...told, title: say(w.near_title, {home}), text: say(w.near_text, {channel: item.channel ?? "", radios, home}),
      lead, todo: moves.length ? w.move_do : item.home_channel ? say(w.near_do, {home: listText(language, (item.home ?? []).map(network => network.name)), channel: item.home_channel}) : ""};
    case "shared": return {...told, title: say(w.shared_title, {band}), text: [say(w.shared_text, {radios}), share].filter(Boolean).join(" "), lead,
      todo: moves.length ? w.move_do : item.split
        ? say(w.split_both, {width: item.split.width, first: item.split.channels[0], second: item.split.channels[1]}) : w.split_none};
    case "loaded": return {...told, title: say(w.loaded_title, {band}), text: say(w.loaded_text, {channel: item.channel ?? "", radios, load}), lead: w.do,
      todo: moves.length ? w.move_do : item.quiet ? say(w.loaded_quiet, {channel: item.quiet.channel, load: percentText(language, item.quiet.utilization)})
        : item.channels ? say(w.loaded_try, {channels: new Intl.ListFormat(language, {type: "disjunction"}).format(item.channels.map(String))})
          : item.band_ghz === 2.4 ? [w.loaded_none, ...(item.faster ? [w.loaded_faster] : [])].join(" ") : w.loaded_do};
    case "idle": return {...told, title: say(w.idle_title, {name: radios}), text: say(w.idle_text, {channel: item.channel ?? "", load}), lead: "", todo: ""};
    case "weak": {
      const count = item.clients?.length ?? 0;
      return {...told, title: say(pluralText(pluralForms(w, "weak_title"), language, count), {count}),
        // Only a signal far under the fair level is said to drop.
        text: item.level === "act" && limits ? say(w.weak_text, {limit: dbmText(language, limits.signal_fair_dbm - 10) + " dBm"}) : "",
        lead: w.do, todo: item.network ? say(w.weak_network, {network: item.network}) : w.weak_do};
    }
  }
}

/** One line of the drawing of a band: the radios of one network on one channel, or a Zigbee or Thread network. */
interface ChannelBar {
  name: string;
  /** The equipment whose record the line opens; none for Zigbee and Thread, which are no equipment of the tree. */
  nodeId?: string;
  channel: number;
  width: number;
  low: number;
  high: number;
  utilization?: number;
  told: boolean;
}

/** The lines of a band, in the order of the frequencies; a radio some advice is about is marked. */
function channelBars(answer: WifiAdvice, band: number, name: (id: string) => string): ChannelBar[] {
  const told = new Set(answer.advice.filter(item => !item.aside && ["wide", "between", "crowded", "near", "shared", "loaded"].includes(item.kind) && item.band_ghz === band)
    .flatMap(item => (item.radios ?? []).map(radio => radio.node_id + "|" + (radio.index ?? ""))));
  const groups = new Map<string, ChannelRadio[]>();
  for (const radio of answer.radios.filter(item => item.band_ghz === band)) {
    const key = [radio.network, radio.channel, radio.width].join("|");
    groups.set(key, [...(groups.get(key) ?? []), radio]);
  }
  // Zigbee and Thread stand on 2.4 GHz with the Wi-Fi: a narrow line each, once a radio is heard there.
  const covered = new Set(answer.advice.filter(item => !item.aside).flatMap(item => (item.home ?? []).map(network => network.name + "|" + network.channel)));
  const others = band === 2.4 && groups.size ? answer.home.map(({name: label, channel, low, high}): ChannelBar =>
    ({name: label, channel, width: high - low, low, high, told: covered.has(label + "|" + channel)})) : [];
  return [...groups.values()].map((radios): ChannelBar => {
    const busy = radios.map(radio => radio.utilization).filter(value => value != null), first = radios[0];
    return {name: name(first.node_id) + (radios.length > 1 ? " + " + (radios.length - 1) : ""), nodeId: first.node_id,
      channel: first.channel, width: first.width, low: first.low, high: first.high,
      ...(busy.length ? {utilization: Math.max(...busy)} : {}),
      told: radios.some(radio => told.has(radio.node_id + "|" + (radio.index ?? "")))};
  }).concat(others).sort((left, right) => left.low - right.low || right.high - left.high || left.name.localeCompare(right.name));
}

/** The frequencies a band is drawn on, in MHz, and the channels written under it. */
function channelScale(band: number, bars: ChannelBar[]): {low: number; high: number; ticks: [number, number][]} {
  const at = (channel: number) => band === 2.4 ? 2407 + 5 * channel : band === 5 ? 5000 + 5 * channel : 5950 + 5 * channel;
  const [low, high, channels] = band === 2.4 ? [2400, 2484, [1, 3, 5, 7, 9, 11, 13]]
    : band === 5 ? [5165, 5735, [36, 64, 100, 128, 144]] : [5940, 6430, [1, 33, 65, 93]];
  const top = Math.max(high, ...bars.map(bar => bar.high + 5));
  // Radios above the usual end of the band stretch the drawing, which then names their channels too.
  const more = top > high ? band === 5 ? [165] : [129, 161, 193, 225] : [];
  return {low, high: top, ticks: [...channels, ...more].map(channel => [channel, at(channel)] as [number, number]).filter(([, place]) => place < top)};
}

interface AdviceHandlers extends AnalysisHandlers {
  inspect(id: string): void;
  setAside(token: string, aside: boolean): void;
  /** Whether an answer is being saved, and whether the last one was refused. */
  saving: boolean;
  refused: boolean;
}

/** The advice, the bands and what is fine, in the place of the list of clients. */
function drawWifiAdvice(reading: {answer?: WifiAdvice; failed?: boolean}, snapshot: Snapshot, locale: ReturnType<typeof topologyLocale>,
                        handlers: AdviceHandlers): HTMLElement {
  const m = locale.messages, language = locale.language, w = m.wifi_advice, limits = snapshot.thresholds;
  const names = new Map(snapshot.nodes.map(node => [node.node_id, node.name])), name = (id: string) => names.get(id) ?? "";
  const page = document.createElement("div"), intro = document.createElement("p");
  page.className = "wifi-advice";
  intro.className = "wifi-advice-intro";
  intro.textContent = w.intro;
  page.append(intro);
  if (snapshot.channel_analysis) page.append(analysisCard(m, language, snapshot.channel_analysis, handlers));
  const answer = reading.answer;
  if (!answer) {
    page.setAttribute("aria-busy", String(!reading.failed));
    if (reading.failed) {
      const failed = document.createElement("p");
      failed.setAttribute("role", "status");
      failed.textContent = w.failed;
      page.append(failed);
    }
    return page;
  }
  const columns = document.createElement("div"), cards = document.createElement("div"), side = document.createElement("div");
  columns.className = "advice-columns";
  cards.className = "advice-cards";
  side.className = "advice-side";
  if (handlers.refused) {
    const refused = document.createElement("p");
    refused.className = "source-refused";
    refused.setAttribute("role", "alert");
    refused.textContent = m.setting_save_failed;
    cards.append(refused);
  }
  const card = (item: AdviceItem) => {
    const box = document.createElement("article"), title = document.createElement("h4"), told = adviceWords(m, language, item, name, limits);
    // Beside the answer about 40 MHz, the advice against it is the other way: every network at 20 MHz, each on its line.
    if (item === narrowed) Object.assign(told, {title: m.channels.narrow, moves: narrowLines(m, language, answer.narrow!, name)});
    box.className = "advice-card";
    box.dataset.advice = item.kind;
    box.dataset.level = item.aside ? "aside" : item.level;
    title.textContent = told.title;
    box.append(title);
    if (told.text) {
      const text = document.createElement("p");
      text.textContent = told.text;
      box.append(text);
    }
    if (item.clients?.length) {
      const list = document.createElement("ul");
      for (const client of item.clients) {
        const line = document.createElement("li"), open = document.createElement("button"), signal = document.createElement("small");
        open.type = "button";
        open.className = "impact-device";
        open.dataset.adviceDevice = client.node_id;
        open.dataset.kept = "device:" + client.node_id;
        writeName(open, name(client.node_id));
        signal.textContent = [dbmText(language, client.signal_dbm) + " dBm", client.band_ghz ? bandText(language, client.band_ghz) : ""].filter(Boolean).join(" · ");
        open.append(" ", signal);
        open.onclick = () => handlers.inspect(client.node_id);
        line.append(open);
        list.append(line);
      }
      box.append(list);
    }
    if (told.todo) {
      const todo = document.createElement("p"), lead = document.createElement("strong");
      todo.className = "advice-todo";
      lead.textContent = told.lead;
      todo.append(lead, " " + told.todo);
      box.append(todo);
    }
    if (told.moves.length) box.append(moveList(told.moves));
    if (told.notes) {
      const notes = document.createElement("p");
      notes.className = "advice-notes";
      notes.textContent = told.notes;
      box.append(notes);
    }
    const foot = document.createElement("div"), basis = document.createElement("small"), answerButton = document.createElement("button");
    foot.className = "advice-foot";
    basis.textContent = told.basis;
    answerButton.type = "button";
    answerButton.className = "nc-link";
    answerButton.dataset.adviceToken = item.token;
    answerButton.dataset.kept = "token:" + item.token;
    answerButton.textContent = item.aside ? w.take_back : w.aside;
    // The same words stand under each piece of advice: its title tells them apart.
    answerButton.setAttribute("aria-label", answerButton.textContent + " · " + told.title);
    answerButton.setAttribute("aria-disabled", String(handlers.saving));
    answerButton.onclick = () => { if (!handlers.saving) handlers.setAside(item.token, !item.aside); };
    foot.append(basis, answerButton);
    box.append(foot);
    return box;
  };
  const kept = answer.advice.filter(item => !item.aside), aside = answer.advice.filter(item => item.aside);
  const narrowed = answer.wide && answer.wide.answer !== "now" && answer.narrow ? answer.advice.find(item => item.kind === "wide") : undefined;
  if (answer.wide) cards.append(wideCard(m, language, answer.wide, name));
  for (const item of kept) cards.append(card(item));
  for (const room of answer.rooms ?? []) cards.append(roomCard(m, language, room));
  if (!kept.length && !answer.wide) {
    const none = document.createElement("p");
    none.className = "advice-none";
    none.textContent = w.none;
    cards.append(none);
  }
  if (aside.length) {
    const fold = document.createElement("details"), label = document.createElement("summary");
    fold.className = "advice-aside";
    label.textContent = w.aside_title + " (" + aside.length.toLocaleString(language) + ")";
    fold.append(label, ...aside.map(card));
    cards.append(fold);
  }
  const bands = [2.4, 5, 6].filter(band => [...answer.radios, ...answer.channels ?? []].some(item => item.band_ghz === band));
  for (const band of bands) side.append(channelChart(m, language, answer, band, name, handlers));
  if (!bands.length) {
    const none = document.createElement("p");
    none.className = "advice-none";
    none.textContent = w.no_radio;
    side.append(none);
  }
  if (answer.channels?.length) side.append(channelCard("kept", "", m.channels.kept, "", [], [m.channels.kept_text]));
  const fine = [answer.fine.good || answer.fine.fair ? formatTopologyMessage(w.fine_signal, language, {good: answer.fine.good, fair: answer.fine.fair}) : "",
    answer.fine.spread ? w.fine_spread : "",
    answer.fine.clear.length ? formatTopologyMessage(w.fine_clear, language, {home: homeText(m, language, answer.fine.clear)}) : "",
    answer.fine.protected ? w.fine_protected : "",
    ...answer.fine.together.map(ids => formatTopologyMessage(w.fine_together, language, {names: listText(language, ids.map(name))}))].filter(Boolean);
  if (fine.length) {
    const box = document.createElement("article"), title = document.createElement("h4");
    box.className = "advice-card";
    box.dataset.level = "fine";
    title.textContent = w.fine_title;
    box.append(title, ...fine.map(text => {
      const line = document.createElement("p");
      line.textContent = text;
      return line;
    }));
    side.append(box);
  }
  columns.append(cards, side);
  page.append(columns);
  return page;
}

/** A band drawn to scale: one line per network and channel, its name, its channel and the frequencies it takes. */
function channelChart(m: TopologyMessages, language: string, answer: WifiAdvice, band: number, name: (id: string) => string, handlers: AdviceHandlers): HTMLElement {
  const box = document.createElement("article"), title = document.createElement("h4"), list = document.createElement("ul"), axis = document.createElement("div");
  const bars = channelBars(answer, band, name), scale = channelScale(band, bars), place = (value: number) => (value - scale.low) / (scale.high - scale.low) * 100;
  box.className = "advice-card channel-chart";
  box.dataset.band = String(band);
  title.textContent = formatTopologyMessage(m.wifi_advice.chart_title, language, {band: bandText(language, band)});
  box.append(title);
  const analysed = (answer.channels ?? []).filter(item => item.band_ghz === band);
  if (analysed.length) box.append(...busyChart(m, language, analysed));
  if (!bars.length) return box;
  for (const bar of bars) {
    const line = document.createElement("li"), open = document.createElement(bar.nodeId ? "button" : "span"), facts = document.createElement("small");
    const track = document.createElement("div"), room = document.createElement("i");
    open.className = bar.nodeId ? "nc-link channel-name" : "channel-name";
    writeName(open, bar.name);
    if (open instanceof HTMLButtonElement) {
      open.type = "button";
      open.dataset.kept = "bar:" + band + ":" + bar.channel + ":" + bar.nodeId;
      open.onclick = () => handlers.inspect(bar.nodeId!);
    }
    facts.textContent = [formatTopologyMessage(m.radios.heard_channel, language, {channel: bar.channel}), bar.width.toLocaleString(language) + " MHz",
      bar.utilization == null ? "" : percentText(language, bar.utilization)].filter(Boolean).join(" · ");
    track.className = "channel-track";
    track.setAttribute("aria-hidden", "true");
    room.style.insetInlineStart = place(bar.low) + "%";
    room.style.width = place(bar.high) - place(bar.low) + "%";
    room.toggleAttribute("data-told", bar.told);
    room.toggleAttribute("data-home", !bar.nodeId);
    track.append(room);
    line.append(open, facts, track);
    list.append(line);
  }
  axis.className = "channel-axis";
  axis.setAttribute("aria-hidden", "true");
  for (const [channel, frequency] of scale.ticks) {
    const tick = document.createElement("span");
    tick.textContent = String(channel);
    tick.style.insetInlineStart = place(frequency) + "%";
    axis.append(tick);
  }
  box.append(list, axis);
  return box;
}
