// Wi-Fi advice: what the radios heard and the signals read suggest changing, the room each
// radio takes on its band drawn to scale, and what is fine as it is. The backend works it out
// (`wifi_advice`); nothing is changed on the equipment.

interface AdviceRadio {
  node_id: string;
  /** The place of the radio among those of its band, when its equipment declares several. */
  index?: number;
}
/** Where some radios should go for 40 MHz to stay: the channel, and its width when it is not 20 MHz. */
interface ChannelMove {
  radios: AdviceRadio[];
  channel: number;
  width?: number;
}
/** A channel and its width, in MHz. */
interface ChannelStand {
  channel: number;
  width: number;
}
/** A network in the arrangement of a band: where it stands, and where it should when that is elsewhere. */
interface AdvicePlace {
  radios: AdviceRadio[];
  from: ChannelStand;
  to?: ChannelStand;
  /** How many networks of others an analysis heard where it should go. */
  neighbours?: number;
  /** An access point listens for radars there before it starts. */
  radar?: boolean;
}
/** A Zigbee or Thread network of the home, on its own channel of 2.4 GHz. */
interface HomeRadioNetwork {
  name: string;
  channel: number;
}
/** A Zigbee or Thread network in the arrangement of 2.4 GHz: the channel it should take, or what the Wi-Fi leaves it. */
interface HomePlace extends HomeRadioNetwork {
  to?: number;
  state?: "clear" | "freed" | "under";
}
interface AdviceItem {
  token: string;
  kind: "plan" | "weak" | "loaded" | "idle";
  level: "act" | "info";
  aside: boolean;
  band_ghz?: number;
  radios?: AdviceRadio[];
  /** What makes the arrangement of a band worth it. */
  why?: "wide" | "overlap" | "crowded" | "near" | "load" | "shared";
  places?: AdvicePlace[];
  home?: HomePlace[];
  /** The width some networks go down to, and whether no two of them share a place any more. */
  width?: number;
  apart?: boolean;
  channel?: number;
  utilization?: [number, number];
  /** The home broadcasts on 5 or 6 GHz, where the devices that can are better off. */
  faster?: boolean;
  /** Whose traffic keeps a channel busy: mostly that of the home, or unknown without an analysis. */
  own?: boolean;
  unknown?: boolean;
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
  fine: {good: number; fair: number; protected: boolean; spread: boolean; clear: HomeRadioNetwork[]; together: string[][]};
}

// What the answer depends on. The loads are averages over ten minutes and the channels of Zigbee
// and Thread are not in the snapshot: the time of the reading, by steps of ten minutes, follows
// both. A signal asks again by steps of five decibels once it is weak.
function adviceSignature(snapshot: Snapshot): string {
  const limits = snapshot.thresholds;
  return JSON.stringify([Math.floor(Date.now() / 600_000), !!snapshot.channel_analysis, snapshot.channel_analysis?.at, limits?.radio_loaded_percent, limits?.signal_fair_dbm, snapshot.wifi_security?.length ?? 0, snapshot.nodes.map(node => {
    const link = node.link_quality;
    return [node.node_id, node.parent_id, node.observed_wifi_parent_id, node.wifi_radios,
      node.heard_radios?.map(item => [item.bssid, item.channel, item.channel_width_mhz, !item.stations, item.utilization == null]),
      link?.signal_level && [link.signal_level, link.signal_stale, node.wifi_band_ghz, node.effective_status === "online",
        link.signal_level === "weak" ? Math.round((link.signal_dbm ?? 0) / 5) : 0]];
  })]);
}

/** How many pieces of advice ask for something: neither set aside nor given for information. */
function adviceToDo(answer: WifiAdvice | undefined): number {
  return (answer?.advice ?? []).filter(item => item.level === "act" && !item.aside).length;
}

/** A line of the arrangement of a band: a network, where it stands, where it goes, and what else is said of it. */
interface PlanLine {
  name: string;
  from: string;
  to: string;
  /** What the Wi-Fi leaves a Zigbee or Thread network; `good` when it is out of its way. */
  state: string;
  good: boolean;
}
interface AdviceWords {
  title: string;
  text: string;
  /** What to do, with the words that lead to it; empty for what is told for information. */
  todo: string;
  lead: string;
  plan: PlanLine[];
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
  const band = item.band_ghz ? bandText(language, item.band_ghz) : "", radios = named(item.radios);
  const [low, high] = item.utilization ?? [0, 0];
  const load = low === high ? percentText(language, low) : percentText(language, low) + " – " + percentText(language, high);
  const told = {plan: [], notes: "", lead: "", todo: ""};
  switch (item.kind) {
    case "plan": return planWords(m, language, item, named, load, limits);
    case "loaded": return {...told, title: say(w.loaded_title, {band}),
      text: [say(w.loaded_text, {channel: item.channel ?? "", radios, load}), item.own ? w.loaded_own : item.unknown ? w.loaded_unknown : sentenceStart(w.loaded_none, language)].join(" "),
      todo: item.faster ? w.loaded_faster : ""};
    case "idle": return {...told, title: say(w.idle_title, {name: radios}), text: say(w.idle_text, {channel: item.channel ?? "", load})};
    case "weak": {
      const count = item.clients?.length ?? 0;
      return {...told, title: say(pluralText(pluralForms(w, "weak_title"), language, count), {count}),
        // Only a signal far under the fair level is said to drop.
        text: item.level === "act" && limits ? say(w.weak_text, {limit: dbmText(language, limits.signal_fair_dbm - 10) + " dBm"}) : "",
        lead: w.do, todo: item.network ? say(pluralText(pluralForms(w, "weak_network"), language, count), {network: item.network}) : pluralText(pluralForms(w, "weak_do"), language, count)};
    }
  }
}

/** A sentence written for the middle of another one, at the start of its own. */
function sentenceStart(text: string, language: string): string {
  return text.charAt(0).toLocaleUpperCase(language) + text.slice(1);
}

/** A channel and its width: "channel 6 · 20 MHz". */
function standText(m: TopologyMessages, language: string, stand: ChannelStand): string {
  return formatTopologyMessage(m.radios.heard_channel, language, {channel: stand.channel}) + " · " + stand.width.toLocaleString(language) + " MHz";
}

/** The arrangement of a band: why it is worth it, a line per network, what changes first, then Zigbee and Thread. */
function planWords(m: TopologyMessages, language: string, item: AdviceItem, named: (radios: AdviceRadio[] | undefined) => string, load: string,
                   limits: Snapshot["thresholds"]): AdviceWords {
  const w = m.wifi_advice, say = (text: string, values: Record<string, string | number>) => formatTopologyMessage(text, language, values);
  const band = item.band_ghz ? bandText(language, item.band_ghz) : "", places = item.places ?? [], home = item.home ?? [];
  const moving = places.filter(place => place.to), leaving = home.filter(network => network.to), changes = moving.length + leaving.length > 0;
  const from = Math.max(0, ...moving.filter(place => place.to!.width < place.from.width).map(place => place.from.width));
  const covered = home.filter(network => network.to || network.state === "freed");
  const title = !changes ? say(w.shared_title, {band}) : !moving.length ? say(w.near_title, {home: homeText(m, language, leaving)})
    : item.why === "wide" ? say(w.plan_all, {band, width: 20}) : item.width ? say(w.plan_width, {band, width: item.width}) : say(w.plan_spread, {band});
  const why = item.why === "wide" ? w.why_wide : item.why === "overlap" ? w.why_overlap : item.why === "crowded" ? w.why_crowded
    : item.why === "near" ? say(w.why_near, {home: homeText(m, language, covered)}) : item.why === "load" ? w.why_load
      : item.width && item.apart ? say(w.why_apart, {from, width: item.width}) : w.why_shared;
  // On 5 and 6 GHz sharing costs nothing until the channel is busy: the threshold in force says where that starts.
  const share = item.why === "shared" && item.utilization && limits ? say(item.utilization[1] >= limits.radio_loaded_percent ? w.load_over : w.load_under,
    {load, limit: percentText(language, limits.radio_loaded_percent)}) : "";
  const channel = (value: number) => say(m.radios.heard_channel, {channel: value});
  const states = {clear: w.home_clear, freed: w.home_freed, under: w.home_under};
  const heard = new Map(moving.filter(place => place.neighbours).map(place => [place.to!.channel, place.neighbours!]));
  return {title, text: [why, share, !changes ? w.stuck : item.level === "info" ? w.only_slow : ""].filter(Boolean).join(" "), lead: "", todo: "",
    plan: [...moving, ...places.filter(place => !place.to)].map((place): PlanLine => ({name: named(place.radios), from: standText(m, language, place.from),
      to: place.to ? standText(m, language, place.to) : "", state: "", good: false}))
      .concat(home.map((network): PlanLine => ({name: network.name, from: channel(network.channel), to: network.to ? channel(network.to) : "",
        state: network.state ? states[network.state] : "", good: network.state === "clear" || network.state === "freed"}))),
    notes: [...[...heard].map(([place, count]) => say(m.channels.neighbours, {channel: place, count})),
      // Without an analysis, whether a neighbour is there is not known.
      moving.some(place => place.neighbours == null) ? w.no_analysis : "", moving.some(place => place.radar) ? w.radar_note : "",
      leaving.length ? w.pair_again : ""].filter(Boolean).join(" ")};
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
  const told = new Set(answer.advice.filter(item => !item.aside && (item.kind === "plan" || item.kind === "loaded") && item.band_ghz === band)
    .flatMap(item => (item.radios ?? []).map(radio => radio.node_id + "|" + (radio.index ?? ""))));
  const groups = new Map<string, ChannelRadio[]>();
  for (const radio of answer.radios.filter(item => item.band_ghz === band)) {
    const key = [radio.network, radio.channel, radio.width].join("|");
    groups.set(key, [...(groups.get(key) ?? []), radio]);
  }
  // Zigbee and Thread stand on 2.4 GHz with the Wi-Fi: a narrow line each, once a radio is heard there.
  const covered = new Set(answer.advice.filter(item => !item.aside).flatMap(item => (item.home ?? []).filter(network => network.to || network.state !== "clear")
    .map(network => network.name + "|" + network.channel)));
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

interface AdviceHandlers {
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
  const page = document.createElement("div");
  page.className = "wifi-advice";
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
      todo.append(...(told.lead ? [lead, " "] : []), told.todo);
      box.append(todo);
    }
    if (told.plan.length) box.append(planTable(m, told.plan));
    if (told.notes) {
      const notes = document.createElement("p");
      notes.className = "advice-notes";
      notes.textContent = told.notes;
      box.append(notes);
    }
    const foot = document.createElement("div"), answerButton = document.createElement("button");
    foot.className = "advice-foot";
    answerButton.type = "button";
    answerButton.className = "nc-link";
    answerButton.dataset.adviceToken = item.token;
    answerButton.dataset.kept = "token:" + item.token;
    answerButton.textContent = item.aside ? w.take_back : w.aside;
    // The same words stand under each piece of advice: its title tells them apart.
    answerButton.setAttribute("aria-label", answerButton.textContent + " · " + told.title);
    answerButton.setAttribute("aria-disabled", String(handlers.saving));
    answerButton.onclick = () => { if (!handlers.saving) handlers.setAside(item.token, !item.aside); };
    // Whether 40 MHz could stay is asked of the arrangement that takes it away.
    if (item.kind === "plan" && item.why === "wide" && answer.wide && answer.wide.answer !== "now") foot.append(wideFold(m, language, answer.wide, name));
    foot.append(answerButton);
    box.append(foot);
    return box;
  };
  const kept = answer.advice.filter(item => !item.aside), aside = answer.advice.filter(item => item.aside);
  for (const item of kept) cards.append(card(item));
  if (answer.wide?.answer === "now") cards.append(wideCard(m, language, answer.wide, name));
  for (const room of answer.rooms ?? []) cards.append(roomCard(m, language, room));
  if (!kept.length) {
    const none = document.createElement("p");
    none.className = "advice-none";
    none.textContent = w.none;
    cards.append(none);
  }
  if (aside.length) {
    const fold = document.createElement("details"), label = document.createElement("summary");
    fold.className = "advice-aside";
    fold.dataset.fold = label.dataset.kept = "aside";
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
  if (snapshot.channel_analysis) side.append(analysisCard(m, language, snapshot.channel_analysis));
  const intro = document.createElement("p");
  intro.className = "wifi-advice-intro";
  intro.textContent = w.intro;
  columns.append(cards, side);
  page.append(columns, intro);
  return page;
}

/** The arrangement of a band as a table: each network, where it stands and where it goes, or that nothing changes there. */
function planTable(m: TopologyMessages, lines: PlanLine[]): HTMLTableElement {
  const table = document.createElement("table"), body = document.createElement("tbody");
  table.className = "advice-plan";
  for (const {name, from, to, state, good} of lines) {
    const row = document.createElement("tr"), head = document.createElement("th"), place = document.createElement("td");
    head.scope = "row";
    head.textContent = name;
    const now = document.createElement("span");
    now.textContent = to ? from : from + " · " + m.channels.unchanged + (state ? ", " : "");
    place.append(now);
    if (to) {
      const then = document.createElement("strong");
      then.textContent = to;
      place.append(" → ", then);
    } else if (state) {
      const left = document.createElement("span");
      left.dataset.tone = good ? "good" : "warning";
      left.textContent = state;
      place.append(left);
    }
    row.append(head, place);
    body.append(row);
  }
  table.append(body);
  return table;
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
