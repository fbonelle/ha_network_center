// How busy each Wi-Fi channel is: the analysis a Wi-Fi listener makes when it is asked, what it
// allows on 2.4 GHz, and the share of the time each channel is taken. The listener measures and
// the backend draws the conclusions; only percentages and counts come here.

/** One channel over the analyses of the last day: shares of the time in percent, and the networks of others heard there. */
interface ChannelUsage {
  band_ghz: number;
  channel: number;
  busy: number;
  own: number;
  networks: number;
  peak: number;
}
/** Whether 40 MHz may stay on 2.4 GHz: as things stand, once some networks have moved, or not at all. */
interface WideVerdict {
  answer: "now" | "moves" | "no";
  radios: AdviceRadio[];
  /** The channel this is said of: where the network stands, or the end of the band that would suit it best. */
  channel: number;
  neighbours?: number;
  on?: number[];
  to?: ChannelMove[];
  left?: number;
  shared?: number;
  home?: HomeRadioNetwork[];
}
/** Neighbouring channels of 5 or 6 GHz where nearly nothing is heard. */
interface QuietRoom {
  band_ghz: number;
  first: number;
  last: number;
}

/** Where the analysis stands, in a few words for the line of tools: under way, failed, refused, or when the last one was made. */
function analysisState(m: TopologyMessages, language: string, analysis: NonNullable<Snapshot["channel_analysis"]>, refused: boolean,
                       moment: (seconds: number) => string): {text: string; tone: "" | "warning"; role: "" | "status" | "alert"} {
  const w = m.channels;
  if (refused) return {text: w.refused, tone: "warning", role: "alert"};
  if (analysis.ends != null) return {text: formatTopologyMessage(w.running, language,
    {time: new Date(analysis.ends * 1000).toLocaleTimeString(language, momentOptions({timeStyle: "short"}))}), tone: "", role: "status"};
  if (analysis.failed) return {text: w.run_failed, tone: "warning", role: "status"};
  return {text: analysis.at == null ? "" : formatTopologyMessage(w.analysed, language, {when: moment(analysis.at)}), tone: "", role: ""};
}

/** What the analysis is: whether it can be made now, how many rest behind the figures, how long one takes and what is kept of the neighbours. */
function analysisCard(m: TopologyMessages, language: string, analysis: NonNullable<Snapshot["channel_analysis"]>): HTMLElement {
  const w = m.channels;
  return channelCard("analysis", "", w.title, !analysis.ready && analysis.ends == null ? w.not_ready : "", [], [
    analysis.at == null ? w.never : formatTopologyMessage(w.passes, language, {count: analysis.passes ?? 1}) + ".", w.hourly_hint, w.kept_text]);
}

/** The equipment of some radios, each named once. */
function radioOwners(language: string, radios: AdviceRadio[], name: (id: string) => string): string {
  return listText(language, [...new Set(radios.map(radio => name(radio.node_id)))]);
}

/** A network and its channel on a line: "Hall → channel 11 · 20 MHz", or that nothing changes there. */
function placeLine(m: TopologyMessages, language: string, names: string, channel: number, width: number, changes: boolean): string {
  const place = formatTopologyMessage(m.radios.heard_channel, language, {channel}) + " · " + width.toLocaleString(language) + " MHz";
  return changes ? names + " → " + place : names + " · " + place + " · " + m.channels.unchanged;
}

/** Whether 40 MHz may stay on 2.4 GHz, in words: the answer, the channels that would allow it, and what it costs. */
function wideWords(m: TopologyMessages, language: string, verdict: WideVerdict, name: (id: string) => string): {text: string; lines: string[]; notes: string[]} {
  const w = m.channels, say = (text: string, values: Record<string, string | number>) => formatTopologyMessage(text, language, values);
  const radios = radioOwners(language, verdict.radios, name), home = verdict.home?.length ? say(w.home, {home: homeText(m, language, verdict.home)}) : "";
  if (verdict.answer === "now") return {text: say(w.wide_now, {radios}), lines: [], notes: [home].filter(Boolean)};
  if (verdict.answer === "no") return {lines: [], notes: [w.rule],
    text: say(w.wide_no, {radios, channel: verdict.channel, channels: listText(language, (verdict.on ?? []).map(String))})};
  const moves = verdict.to ?? [], stays = !moves.some(move => (move.width ?? 20) === 40);
  return {text: say(w.wide_moves, {radios}),
    lines: [...(stays ? [placeLine(m, language, radios, verdict.channel, 40, false)] : []),
      ...moves.map(move => placeLine(m, language, radioOwners(language, move.radios, name), move.channel, move.width ?? 20, true))],
    notes: [(verdict.shared ?? 0) > 1 ? say(w.share, {channel: verdict.left ?? "", count: verdict.shared!}) : "",
      verdict.neighbours ? say(w.neighbours, {channel: verdict.left ?? "", count: verdict.neighbours}) : "", home].filter(Boolean)};
}

/** A card that says one thing, with a list of lines when there is one. */
function channelCard(kind: string, level: string, title: string, text: string, lines: string[], notes: string[]): HTMLElement {
  const box = document.createElement("article"), head = document.createElement("h4");
  box.className = "advice-card";
  box.dataset.channels = kind;
  if (level) box.dataset.level = level;
  head.textContent = title;
  box.append(head);
  if (text) {
    const told = document.createElement("p");
    told.className = "advice-todo";
    told.textContent = text;
    box.append(told);
  }
  if (lines.length) box.append(moveList(lines));
  if (notes.length) {
    const told = document.createElement("p");
    told.className = "advice-notes";
    told.textContent = notes.join(" ");
    box.append(told);
  }
  return box;
}

/** Networks and their channels, a line each. */
function moveList(lines: string[]): HTMLElement {
  const list = document.createElement("ul");
  list.className = "advice-moves";
  for (const text of lines) {
    const line = document.createElement("li");
    line.textContent = text;
    list.append(line);
  }
  return list;
}

/** The answer about 40 MHz when it may stay: a card of what is fine. */
function wideCard(m: TopologyMessages, language: string, verdict: WideVerdict, name: (id: string) => string): HTMLElement {
  const told = wideWords(m, language, verdict, name);
  return channelCard("wide", "fine", m.channels.question, told.text, told.lines, told.notes);
}

/** The answer about 40 MHz when it may not stay, folded under the arrangement that asks for 20 MHz. */
function wideFold(m: TopologyMessages, language: string, verdict: WideVerdict, name: (id: string) => string): HTMLDetailsElement {
  const told = wideWords(m, language, verdict, name), fold = document.createElement("details"), label = document.createElement("summary");
  fold.className = "advice-fold";
  fold.dataset.fold = label.dataset.kept = "wide";
  label.textContent = verdict.answer === "no" ? m.wifi_advice.stay_no : m.wifi_advice.stay_moves;
  fold.append(label, ...[told.text, ...told.notes].map(text => {
    const line = document.createElement("p");
    line.textContent = text;
    return line;
  }));
  if (told.lines.length) fold.children[1].after(moveList(told.lines));
  return fold;
}

/** Where 5 and 6 GHz have room. */
function roomCard(m: TopologyMessages, language: string, room: QuietRoom): HTMLElement {
  const title = formatTopologyMessage(m.channels.room, language, {band: bandText(language, room.band_ghz), first: room.first, last: room.last});
  // Radars are listened for on the channels 52 to 144 of 5 GHz.
  return channelCard("room", "", title, m.channels.room_text, [], room.band_ghz === 5 && room.last >= 52 && room.first <= 144 ? [m.wifi_advice.radar_note] : []);
}

/** The share of the time each channel of a band is taken: its Wi-Fi first, the rest above it, hatched. */
function busyChart(m: TopologyMessages, language: string, channels: ChannelUsage[]): HTMLElement[] {
  const w = m.channels, title = document.createElement("p"), list = document.createElement("ul"), legend = document.createElement("p");
  title.className = "busy-title";
  title.textContent = w.busy;
  list.className = "busy-chart";
  // A channel of three digits needs a wider column.
  list.toggleAttribute("data-long", channels.some(item => item.channel > 99));
  for (const item of channels) {
    const column = document.createElement("li"), told = document.createElement("span"), drawn = document.createElement("span");
    told.className = "busy-told";
    told.textContent = formatTopologyMessage(w.label, language, {channel: item.channel, busy: percentText(language, item.busy), own: percentText(language, item.own), count: item.networks});
    column.title = told.textContent;
    column.dataset.channel = String(item.channel);
    drawn.className = "busy-column";
    drawn.setAttribute("aria-hidden", "true");
    const part = (kind: string, words: string) => {
      const element = document.createElement("span");
      element.dataset.part = kind;
      element.textContent = words;
      drawn.append(element);
      return element;
    };
    part("busy", item.busy.toLocaleString(language));
    const track = part("track", "");
    for (const [kind, size, place] of [["own", item.own, 0], ["rest", item.busy - item.own, item.own]] as const) {
      const bar = document.createElement("i");
      bar.dataset.share = kind;
      bar.style.height = size + "%";
      bar.style.insetBlockEnd = place + "%";
      track.append(bar);
    }
    // The highest reading, when the channel was busier at some time than on average.
    if (item.peak > item.busy) {
      const peak = document.createElement("i");
      peak.dataset.share = "peak";
      peak.style.insetBlockEnd = item.peak + "%";
      track.append(peak);
    }
    part("channel", String(item.channel));
    part("networks", item.networks ? item.networks.toLocaleString(language) : "·");
    column.append(told, drawn);
    list.append(column);
  }
  legend.className = "busy-legend";
  legend.setAttribute("aria-hidden", "true");
  for (const [kind, words] of [["own", w.own], ["rest", w.rest], ...(channels.some(item => item.peak > item.busy) ? [["peak", w.peak]] : []), ["", w.networks]]) {
    const entry = document.createElement("span");
    if (kind) entry.dataset.share = kind;
    entry.textContent = words;
    legend.append(entry);
  }
  return [title, list, legend];
}
