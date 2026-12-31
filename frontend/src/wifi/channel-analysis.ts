// How busy each Wi-Fi channel is: the analysis a Wi-Fi listener makes when it is asked, and the
// share of the time each channel is taken. The listener measures and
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
  return channelCard("analysis", "", w.title, !analysis.ready && analysis.ends == null ? w.not_ready : "", [
    analysis.at == null ? w.never : formatTopologyMessage(w.passes, language, {count: analysis.passes ?? 1}) + ".", w.hourly_hint, w.kept_text]);
}

/** A card that says one thing, with what is worth knowing beside it. */
function channelCard(kind: string, level: string, title: string, text: string, notes: string[]): HTMLElement {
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
  if (notes.length) box.append(noteLine(notes));
  return box;
}

/** A few sentences worth knowing, under what they are about. */
function noteLine(notes: string[]): HTMLElement {
  const told = document.createElement("p");
  told.className = "advice-notes";
  told.textContent = notes.join(" ");
  return told;
}

/** Where 5 and 6 GHz have room. */
function roomCard(m: TopologyMessages, language: string, room: QuietRoom): HTMLElement {
  const title = formatTopologyMessage(m.channels.room, language, {band: bandText(language, room.band_ghz), first: room.first, last: room.last});
  // Radars are listened for on the channels 52 to 144 of 5 GHz.
  return channelCard("room", "", title, m.channels.room_text, room.band_ghz === 5 && room.last >= 52 && room.first <= 144 ? [m.wifi_advice.radar_note] : []);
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
