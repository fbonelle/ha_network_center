// Wi-Fi advice: what the radios heard and the signals read suggest changing, the room each
// radio takes on its band drawn to scale, and what is fine as it is. Each band has its part, with
// what the reader expects of it: every device on the market, or the most speed. The backend works
// it out (`wifi_advice`); nothing is changed on the equipment.

interface AdviceRadio {
  node_id: string;
  /** The place of the radio among those of its band, when its equipment declares several. */
  index?: number;
}
/** What a band is for: every device connects and stays connected, or the recent ones go as fast as they can. */
type WifiMode = "compatibility" | "performance";
/** A channel and its width, in MHz. */
interface ChannelStand {
  channel: number;
  width: number;
  /** The first and last channels of the block a wide one of 5 or 6 GHz takes, whichever of them names it. */
  block?: [number, number];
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
  /** The main network of its band. */
  main?: boolean;
  /** Every name these radios broadcast, with what it is for: all of them change channel together. */
  networks?: {ssid: string; purpose?: WifiNetworkUse["purpose"]; label?: string}[];
  /** What its own change brings: the networks it no longer meets (`both` when theirs is needed too), by their place in
   * the arrangement, the Zigbee and Thread ones it no longer covers, what the analyses measured before and there, and
   * a channel every device sees at last. */
  gains?: {apart?: {place: number; both?: boolean}[]; home?: HomeRadioNetwork[]; quieter?: [number, number]; seen?: boolean};
  /** What it goes on sharing once every change is made: the networks on its channel, in its block, or astride it, and what it covers. */
  left?: {same?: number[]; block?: number[]; astride?: number[]; home?: HomeRadioNetwork[]};
}
/** A declared radio no listener hears: its channel is not known. */
interface UnheardRadio extends AdviceRadio {
  band_ghz: number;
  /** The declared width. */
  width?: number;
  /** What explains it: no listener hears its band, or it has no BSSID to be recognised by. */
  reason?: "band" | "bssid";
}
/** A Zigbee or Thread network of the home, on its own channel of 2.4 GHz. */
interface HomeRadioNetwork {
  name: string;
  channel: number;
  /** No channel clear of the Wi-Fi and of the other networks of the home was found for it: it stays where it is. */
  none?: boolean;
  /** The channel it allows itself, which its devices have to be checked for first. */
  check?: number;
}
/** A Zigbee or Thread network in the arrangement of 2.4 GHz: the channel it should take, or what the Wi-Fi leaves it. */
interface HomePlace extends HomeRadioNetwork {
  to?: number;
  state?: "clear" | "freed" | "under";
  /** The Wi-Fi certainly stands over it now. */
  covered?: boolean;
  /** Its radio runs another network too: the two change channel together. */
  shared?: boolean;
  /** Its bridge does not answer: the channel is the last one known, and nothing is asked of it. */
  silent?: boolean;
}
interface AdviceItem {
  token: string;
  kind: "plan" | "weak" | "loaded" | "idle" | "unseen";
  level: "act" | "info";
  aside: boolean;
  band_ghz?: number;
  radios?: AdviceRadio[];
  /** What makes the arrangement of a band worth it, for the mode of that band. */
  mode?: WifiMode;
  why?: "wide" | "keep" | "overlap" | "crowded" | "near" | "load" | "shared" | "narrow" | "room" | "radar" | "seen";
  places?: AdvicePlace[];
  home?: HomePlace[];
  /** The width some networks go down to, or up to, and whether no two of them share a place any more. */
  width?: number;
  wider?: number;
  apart?: boolean;
  /** Every network has its own place once the changes are made. */
  each?: boolean;
  /** The main network stands on the channels of 5 GHz no radar can stop, or is asked to go there. */
  no_radar?: boolean;
  off_radar?: boolean;
  /** The channel the main network is asked to leave because some devices do not see it, although no radar can stop it. */
  less_seen?: number;
  /** The names broadcast on 6 GHz alone. */
  networks?: string[];
  channel?: number;
  utilization?: [number, number];
  /** The home broadcasts on 5 or 6 GHz, where the devices that can are better off. */
  faster?: boolean;
  /** Whose traffic keeps a channel busy: mostly that of the home, or unknown without an analysis. */
  own?: boolean;
  unknown?: boolean;
  /** Each device with a weak signal, and what stands for it alone once it is set aside. */
  clients?: {node_id: string; signal_dbm: number; band_ghz?: number; token: string}[];
  network?: string;
  /** The router these devices are on: one name under two routers is two networks. */
  router_id?: string;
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
/** What a band is for, and what is left there once it is arranged. */
interface AdviceBand {
  band_ghz: number;
  mode: WifiMode;
  /** The networks that go on sharing a place. */
  shared?: {radios: AdviceRadio[]; utilization?: [number, number];
    /** Who meets whom: the radios of each network, and the first and last channels they take together. */
    groups?: {networks: AdviceRadio[][]; channels: [number, number]; astride?: boolean}[]};
  /** The radios of the network taken for the main one while nobody said which one it is. */
  main_unsaid?: AdviceRadio[];
  /** The Zigbee and Thread networks that stay under the Wi-Fi. */
  under?: HomeRadioNetwork[];
  /** The main network of a band meant for every device ends on a channel of 5 GHz some of them do not see: one a radar can stop, or this other one. */
  radar?: boolean;
  less_seen?: number;
  /** A network of 2.4 GHz stays at 40 MHz, and how many networks of others an analysis heard on the channels it reaches. */
  wide?: boolean;
  reach?: number;
}
interface WifiAdvice {
  advice: AdviceItem[];
  bands: AdviceBand[];
  radios: ChannelRadio[];
  /** The Zigbee and Thread networks Home Assistant knows the channel of, with the frequencies they take, in MHz. */
  home: (HomeRadioNetwork & {low: number; high: number})[];
  /** What the analyses of the channels found, once a listener made one. */
  channels?: ChannelUsage[];
  rooms?: QuietRoom[];
  /** The declared radios no listener hears, which no advice counts. */
  unheard?: UnheardRadio[];
  fine: {good: number; fair: number; protected: boolean; clear: HomeRadioNetwork[]; together: string[][]};
}

// What the answer depends on. The loads are averages over ten minutes and the channels of Zigbee
// and Thread are not in the snapshot: the time of the reading, by steps of ten minutes, follows
// both. A signal asks again by steps of five decibels once it is weak, and when it becomes one
// that drops. Which network a device may be tried on depends on the one it is on, on where it is
// attached and on the bands it knows; what each network is for comes with the radios.
function adviceSignature(snapshot: Snapshot): string {
  const limits = snapshot.thresholds;
  return JSON.stringify([Math.floor(Date.now() / 600_000), !!snapshot.channel_analysis, snapshot.channel_analysis?.at, snapshot.wifi_modes, limits?.radio_loaded_percent, limits?.signal_fair_dbm, snapshot.wifi_security?.length ?? 0, snapshot.wifi_networks?.map(network => network.token), snapshot.nodes.map(node => {
    const link = node.link_quality;
    return [node.node_id, node.parent_id, node.observed_wifi_parent_id, node.wifi_radios,
      node.heard_radios?.map(item => [item.bssid, item.channel, item.channel_width_mhz, !item.stations, item.utilization == null]),
      link?.signal_level && [link.signal_level, link.signal_stale, node.wifi_band_ghz, node.effective_status === "online",
        ...link.signal_level === "weak" ? [Math.round((link.signal_dbm ?? 0) / 5), (link.signal_dbm ?? 0) <= (limits?.signal_fair_dbm ?? 0) - 10,
          node.observed_ssid || node.usual_ssid, node.estimated_wifi_parent_id, node.heard_wifi_parent_id, node.network_router_id, node.wifi_capabilities?.bands] : []]];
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
  /** The names its radios broadcast, with what they are for. */
  networks?: string;
  /** What its change brings, then what it goes on sharing. */
  gains?: string[];
  left?: string[];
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

/** Radios in words: an equipment is named once, and with the place of its radio when it has several of that band. */
function radioNames(language: string, radios: AdviceRadio[] | undefined, band: number | undefined, name: (id: string) => string): string {
  return listText(language, [...new Set((radios ?? []).map(radio => name(radio.node_id) + (radio.index && band ? " (" + radioBandName(language, band, radio.index) + ")" : "")))]);
}

/** What the change of one network brings, then what it goes on sharing: worked out from the channels, except what is said to be measured. */
function placeReasons(m: TopologyMessages, language: string, item: AdviceItem, place: AdvicePlace, named: (radios: AdviceRadio[] | undefined) => string): {gains: string[]; left: string[]} {
  const w = m.wifi_advice, say = (text: string, values: Record<string, string | number>) => formatTopologyMessage(text, language, values);
  const places = item.places ?? [], gains = place.gains ?? {}, left = place.left ?? {};
  const others = (found: number[] | undefined) => named((found ?? []).flatMap(index => places[index]?.radios ?? []));
  const apart = (both: boolean) => (gains.apart ?? []).filter(other => !!other.both === both).map(other => other.place);
  const told = (text: string, found: number[] | undefined) => found?.length ? say(text, {names: others(found)}) : "";
  const brings = [told(w.gain_apart, apart(false)), told(w.gain_apart_both, apart(true)), gains.home?.length ? say(w.gain_home, {home: homeText(m, language, gains.home)}) : "",
    gains.quieter ? say(w.gain_quieter, {from: percentText(language, gains.quieter[0]), to: percentText(language, gains.quieter[1])}) : "", gains.seen ? w.gain_seen : ""].filter(Boolean);
  // A width given up for the devices alone: nothing of the home was in its way.
  if (!brings.length && item.mode === "compatibility" && place.to && place.to.width < place.from.width) brings.push(say(w.gain_width, {width: place.to.width}));
  return {gains: brings, left: [told(w.left_same, left.same), told(w.left_block, left.block), told(w.left_astride, left.astride),
    left.home?.length ? say(w.left_home, {home: homeText(m, language, left.home)}) : ""].filter(Boolean)};
}

/** The sentences of one piece of advice, from the names the reader gave to the equipment. */
function adviceWords(m: TopologyMessages, language: string, item: AdviceItem, name: (id: string) => string, limits: Snapshot["thresholds"]): AdviceWords {
  const w = m.wifi_advice;
  const say = (text: string, values: Record<string, string | number>) => formatTopologyMessage(text, language, values);
  const named = (radios: AdviceRadio[] | undefined) => radioNames(language, radios, item.band_ghz, name);
  const band = item.band_ghz ? bandText(language, item.band_ghz) : "", radios = named(item.radios);
  const [low, high] = item.utilization ?? [0, 0];
  const load = low === high ? percentText(language, low) : percentText(language, low) + " – " + percentText(language, high);
  const told = {plan: [], notes: "", lead: "", todo: ""};
  switch (item.kind) {
    case "plan": return planWords(m, language, item, named, load, limits);
    case "loaded": return {...told, title: say(w.loaded_title, {band}),
      text: [say(w.loaded_text, {channel: item.channel ?? "", radios, load}), item.own ? w.loaded_own : item.unknown ? w.loaded_unknown : sentenceStart(w.loaded_none, language)].join(" "),
      todo: item.faster ? w.loaded_faster : ""};
    case "unseen": {
      const count = item.networks?.length ?? 0;
      return {...told, title: w.unseen_title, lead: w.do, todo: w.unseen_do,
        text: say(pluralText(pluralForms(w, "unseen_text"), language, count), {networks: listText(language, item.networks ?? [])})};
    }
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

/** A channel and its width, with the block a wide one of 5 or 6 GHz takes: "channel 6 · 20 MHz", "channel 48 · 160 MHz (channels 36 to 64)". */
function standText(m: TopologyMessages, language: string, stand: ChannelStand): string {
  return formatTopologyMessage(m.radios.heard_channel, language, {channel: stand.channel}) + " · " + stand.width.toLocaleString(language) + " MHz"
    + (stand.block ? " (" + formatTopologyMessage(m.wifi_advice.block, language, {first: stand.block[0], last: stand.block[1]}) + ")" : "");
}

/** What is said of the Zigbee and Thread networks no channel was found for. */
function homeNotes(m: TopologyMessages, language: string, home: HomeRadioNetwork[]): string[] {
  const w = m.wifi_advice, stuck = home.filter(network => network.none), last = stuck.filter(network => network.check);
  const say = (text: string, networks: HomeRadioNetwork[]) => networks.length ? formatTopologyMessage(text, language, {home: homeText(m, language, networks)}) : "";
  return [say(w.home_no_channel, stuck), say(w.home_check_last, last)].filter(Boolean);
}

/** The arrangement of a band: why it is worth it, a line per network, what changes first, then Zigbee and Thread. */
function planWords(m: TopologyMessages, language: string, item: AdviceItem, named: (radios: AdviceRadio[] | undefined) => string, load: string,
                   limits: Snapshot["thresholds"]): AdviceWords {
  const w = m.wifi_advice, say = (text: string, values: Record<string, string | number>) => formatTopologyMessage(text, language, values);
  const places = item.places ?? [], home = item.home ?? [], compatible = item.mode === "compatibility";
  const moving = places.filter(place => place.to), leaving = home.filter(network => network.to), wider = moving.filter(place => place.to!.width > place.from.width);
  const from = Math.max(0, ...moving.filter(place => place.to!.width < place.from.width).map(place => place.from.width));
  const covered = home.filter(network => network.covered && network.state !== "under"), width = item.width ?? 0;
  const parted = width && item.apart ? say(w.why_apart, {from, width}) : "";
  // On 5 and 6 GHz sharing costs nothing until the channel is busy: the threshold in force says where that starts.
  const share = item.why === "shared" && item.utilization && limits ? say(item.utilization[1] >= limits.radio_loaded_percent ? w.load_over : w.load_under,
    {load, limit: percentText(language, limits.radio_loaded_percent)}) : "";
  const spread: [string, string] = [w.plan_spread, w.why_shared], lessSeen = item.less_seen ? say(w.why_less_seen, {channel: item.less_seen}) : "";
  const [title, why] = !moving.length ? [say(w.near_title, {home: homeText(m, language, leaving)}), say(w.why_near, {home: homeText(m, language, leaving)})]
    : ({
      wide: compatible ? [item.each ? w.plan_all_each : w.plan_all, w.why_all] : [say(w.plan_width, {width}), w.why_wide],
      keep: moving.some(place => place.main) ? [w.plan_keep_moved, w.why_keep_moved] : [w.plan_keep, w.why_keep],
      overlap: [w.plan_spread, w.why_overlap],
      crowded: [w.plan_spread, w.why_crowded],
      // A network that only gives up a half stays on its channel: nothing is spread.
      near: [width && moving.every(place => place.to!.channel === place.from.channel) ? say(w.plan_width, {width}) : w.plan_spread, say(w.why_near, {home: homeText(m, language, covered)})],
      load: [w.plan_spread, w.why_load],
      shared: width ? [say(w.plan_width, {width}), parted || w.why_shared] : spread,
      narrow: [say(item.each ? w.plan_narrow_each : w.plan_narrow, {width}), [say(w.why_narrow, {width}), parted].filter(Boolean).join(" ")],
      room: [say(wider.some(place => place.main) ? w.plan_room_main : w.plan_room, {width: item.wider ?? 0}), w.why_room],
      radar: [w.plan_radar, w.why_radar],
      seen: [w.plan_seen, lessSeen],
    } as Record<NonNullable<AdviceItem["why"]>, [string, string]>)[item.why ?? "shared"];
  const channel = (value: number) => say(m.radios.heard_channel, {channel: value});
  const sameRadio = home.filter(network => network.shared);
  const states = {clear: w.home_clear, freed: w.home_freed, under: w.home_under};
  // The channels of a network that only changes its width are the ones it is on: their neighbours are no news.
  const heard = new Map(moving.filter(place => place.neighbours && place.to!.channel !== place.from.channel).map(place => [place.to!.channel, place.neighbours!]));
  const slows = item.level === "info" && ["overlap", "crowded", "near", "load", "shared"].includes(item.why ?? "");
  return {title, text: [why, share, slows ? w.only_slow : ""].filter(Boolean).join(" "), lead: "", todo: "",
    plan: [...moving, ...places.filter(place => !place.to)].map((place): PlanLine => ({name: named(place.radios), from: standText(m, language, place.from),
      to: place.to ? standText(m, language, place.to) : "", state: "", good: false,
      networks: listText(language, (place.networks ?? []).map(network => network.ssid + (network.purpose ? " (" + networkUseText(m, network) + ")" : ""))),
      ...placeReasons(m, language, item, place, named)}))
      .concat(home.map((network): PlanLine => ({name: network.name, from: channel(network.channel), to: network.to ? channel(network.to) : "",
        state: network.silent ? w.home_silent : network.state ? states[network.state] : "", good: !network.silent && (network.state === "clear" || network.state === "freed")}))),
    notes: [...[...heard].map(([place, count]) => say(m.channels.neighbours, {channel: place, count})),
      places.some(place => place.gains?.apart || place.gains?.home) ? w.modeled : "",
      // Without an analysis, whether a neighbour is there is not known.
      moving.some(place => place.neighbours == null) ? w.no_analysis : "",
      item.why === "keep" ? w.note_40 : "", item.wider ? say(w.note_wider, {width: Math.max(...wider.map(place => place.from.width))}) : "",
      item.no_radar ? w.note_no_radar : item.off_radar && item.why !== "radar" ? w.why_radar : item.why !== "seen" ? lessSeen : "", moving.some(place => place.radar) ? w.radar_note : "",
      leaving.length ? w.pair_again : compatible && home.some(network => network.state === "freed") && !home.some(network => network.state === "under") ? w.note_home_stays : "",
      sameRadio.length ? say(w.home_same_radio, {home: homeText(m, language, sameRadio)}) : "", ...homeNotes(m, language, home)].filter(Boolean).join(" ")};
}

/** What is said of a band beside its advice: who shares a place with whom (an arrangement says it line by line: `planned`), what stays under the Wi-Fi, and what 40 MHz depends on. */
function bandNotes(m: TopologyMessages, language: string, band: AdviceBand, name: (id: string) => string, planned = false): string[] {
  const w = m.wifi_advice, say = (text: string, values: Record<string, string | number>) => formatTopologyMessage(text, language, values);
  const busy = band.shared?.utilization?.[1];
  return [
    ...planned ? [] : (band.shared?.groups ?? []).map(({networks, channels: [first, last], astride}) => {
      const names = radioNames(language, networks.flat(), band.band_ghz, name);
      return astride ? say(w.group_astride, {names}) : first === last ? say(w.group_channel, {names, channel: first}) : say(w.group_block, {names, first, last});
    }),
    // Half of a wide channel is half of its top speed, and nothing measures what sharing costs: a low load proves no gain either way. At 20 MHz there is nothing to halve.
    !band.shared ? "" : band.mode === "performance" && band.band_ghz !== 2.4 && busy != null && busy < 50 ? say(w.share_better, {load: percentText(language, busy)}) : w.stuck,
    band.under?.length ? say(w.under_stays, {home: homeText(m, language, band.under)}) : "",
    band.under?.length && band.mode === "compatibility" ? w.under_hint : "",
    ...homeNotes(m, language, band.under ?? []),
    band.main_unsaid?.length ? say(w.main_unsaid, {name: [...new Set(band.main_unsaid.map(radio => name(radio.node_id)))].slice(0, 1)[0] ?? ""}) : "",
    band.radar ? w.why_radar : band.less_seen ? say(w.why_less_seen, {channel: band.less_seen}) : "",
    // Heard or not, a neighbour within its reach may take 40 MHz away: an analysis that heard none leaves nothing to say.
    band.reach ? say(w.reach, {count: band.reach}) : band.wide && band.reach == null ? w.reach_unknown : "",
  ].filter(Boolean);
}

/** The declared radios of a band nobody hears, with why when something declared explains it: their channel is not known, and nothing is advised about them. */
function unheardNotes(m: TopologyMessages, language: string, unheard: UnheardRadio[], name: (id: string) => string): string[] {
  const w = m.wifi_advice;
  return ([["band", w.unheard_band], [undefined, w.unheard], ["bssid", w.unheard_bssid]] as const).flatMap(([reason, text]) => {
    const radios = unheard.filter(radio => radio.reason === reason);
    if (!radios.length) return [];
    const names = radios.map(radio => radioNames(language, [radio], radio.band_ghz, name)
      + (radio.width ? " (" + formatTopologyMessage(w.declared_width, language, {width: radio.width}) + ")" : ""));
    return [formatTopologyMessage(text, language, {names: listText(language, names), band: bandText(language, radios[0].band_ghz)})];
  });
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
  /** `follow` names what the focus goes to once it is saved: the card's token changes with the devices it holds. */
  setAside(token: string, aside: boolean, follow: string): void;
  setMode(band: number, mode: WifiMode): void;
  /** Whether an answer is being saved, and whether the last one was refused. */
  saving: boolean;
  refused: boolean;
}

/** The advice band by band, then what concerns no band in particular and what is fine, in the place of the list of clients. */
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
  if (handlers.refused) {
    const refused = document.createElement("p");
    refused.className = "source-refused";
    refused.setAttribute("role", "alert");
    refused.textContent = m.setting_save_failed;
    page.append(refused);
  }
  // Devices of two routers make two cards, which then say whose they are.
  const routers = new Set(answer.advice.flatMap(item => item.router_id ?? []));
  const card = (item: AdviceItem) => {
    const box = document.createElement("article"), title = document.createElement("h4"), told = adviceWords(m, language, item, name, limits);
    if (item.router_id && routers.size > 1) told.title += " · " + name(item.router_id);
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
        // One of several devices is set aside without the others; a single one with the card's own command.
        if (item.clients.length > 1) {
          const put = document.createElement("button");
          put.type = "button";
          put.className = "advice-device-aside";
          put.dataset.adviceToken = client.token;
          put.dataset.kept = "token:" + client.token;
          put.textContent = item.aside ? "↺" : "×";
          put.title = item.aside ? w.take_back : w.aside;
          put.setAttribute("aria-label", put.title + " · " + name(client.node_id));
          put.setAttribute("aria-disabled", String(handlers.saving));
          put.onclick = () => { if (!handlers.saving) handlers.setAside(client.token, !item.aside, client.token); };
          line.append(put);
        }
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
    if (item.clients) answerButton.dataset.adviceDevices = item.clients.map(client => client.token).join(" ");
    answerButton.dataset.kept = "token:" + item.token;
    answerButton.textContent = item.aside ? w.take_back : w.aside;
    // The same words stand under each piece of advice: its title tells them apart.
    answerButton.setAttribute("aria-label", answerButton.textContent + " · " + told.title);
    answerButton.setAttribute("aria-disabled", String(handlers.saving));
    answerButton.onclick = () => { if (!handlers.saving) handlers.setAside(item.token, !item.aside, item.clients?.[0].token ?? item.token); };
    foot.append(answerButton);
    box.append(foot);
    return box;
  };
  // What is set aside waits in a fold where it was told.
  const cards = (items: AdviceItem[], fold: string) => {
    const box = document.createElement("div"), aside = items.filter(item => item.aside);
    box.className = "advice-cards";
    box.append(...items.filter(item => !item.aside).map(card));
    if (aside.length) {
      const list = document.createElement("details"), label = document.createElement("summary");
      list.className = "advice-aside";
      list.dataset.fold = label.dataset.kept = "aside:" + fold;
      label.textContent = w.aside_title + " (" + aside.length.toLocaleString(language) + ")";
      list.append(label, ...aside.map(card));
      box.append(list);
    }
    return box;
  };
  const bands = [2.4, 5, 6].filter(band => [...answer.radios, ...answer.channels ?? [], ...answer.unheard ?? []].some(item => item.band_ghz === band));
  for (const band of bands) {
    const told = answer.bands.find(item => item.band_ghz === band), items = answer.advice.filter(item => item.band_ghz === band);
    const section = document.createElement("section"), left = cards(items, String(band));
    section.className = "advice-band";
    section.dataset.adviceBand = String(band);
    const unheard = unheardNotes(m, language, (answer.unheard ?? []).filter(radio => radio.band_ghz === band), name);
    section.append(bandHead(m, language, band, told?.mode, handlers), left,
      ...[...answer.radios, ...answer.channels ?? []].some(item => item.band_ghz === band) ? [channelChart(m, language, answer, band, name, handlers)] : []);
    if (told) {
      const planned = items.some(item => item.kind === "plan" && !item.aside), notes = bandNotes(m, language, told, name, planned);
      // Without an arrangement to propose, the band is said to be well arranged for what it is for.
      if (!items.some(item => item.kind === "plan")) left.prepend(channelCard("settled", "fine", w.nothing, "", notes.length ? notes : [w.well_placed]));
      else if (notes.length) left.querySelector('[data-advice="plan"] .advice-foot')?.before(noteLine(notes));
    }
    if (unheard.length) left.append(channelCard("unheard", "info", w.unheard_title, "", unheard));
    for (const room of answer.rooms ?? []) if (room.band_ghz === band) left.append(roomCard(m, language, room));
    page.append(section);
  }
  const columns = document.createElement("div"), side = document.createElement("div"), others = cards(answer.advice.filter(item => !bands.includes(item.band_ghz ?? 0)), "");
  columns.className = "advice-columns";
  side.className = "advice-side";
  if (!bands.length) {
    const none = document.createElement("p");
    none.className = "advice-none";
    none.textContent = w.no_radio;
    others.prepend(none);
  }
  const fine = [answer.fine.good || answer.fine.fair ? formatTopologyMessage(w.fine_signal, language, {good: answer.fine.good, fair: answer.fine.fair}) : "",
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
  columns.append(...[others, side].filter(part => part.childElementCount));
  page.append(...(columns.childElementCount ? [columns] : []), intro);
  return page;
}

/** What a band is for: its name, the choice between its two modes, and what the chosen one gives. A band without a radio heard has none to choose. */
function bandHead(m: TopologyMessages, language: string, band: number, mode: WifiMode | undefined, handlers: AdviceHandlers): HTMLElement {
  const w = m.wifi_advice, head = document.createElement("div"), title = document.createElement("h3"), aim = document.createElement("p");
  head.className = "advice-band-head";
  title.textContent = bandText(language, band);
  head.append(title);
  if (!mode) return head;
  const choice = shellSegmented(formatTopologyMessage(w.mode_label, language, {band: bandText(language, band)}),
    [{value: "compatibility", label: w.compatibility}, {value: "performance", label: w.performance}], mode, value => { if (value !== mode) handlers.setMode(band, value as WifiMode); });
  for (const button of choice.querySelectorAll<HTMLElement>("button")) {
    button.dataset.kept = "mode:" + band + ":" + button.dataset.value;
    button.setAttribute("aria-disabled", String(handlers.saving));
  }
  aim.textContent = mode === "compatibility" ? w.compatibility_aim : w.performance_aim;
  head.append(choice, aim);
  return head;
}

/** The arrangement of a band as a table: each network, where it stands and where it goes, or that nothing changes there. */
function planTable(m: TopologyMessages, lines: PlanLine[]): HTMLTableElement {
  const table = document.createElement("table"), body = document.createElement("tbody");
  table.className = "advice-plan";
  for (const {name, from, to, state, good, networks, gains, left} of lines) {
    const row = document.createElement("tr"), head = document.createElement("th"), place = document.createElement("td");
    head.scope = "row";
    head.textContent = name;
    if (networks) {
      const carried = document.createElement("small");
      carried.textContent = networks;
      head.append(carried);
    }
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
    if (gains?.length || left?.length) {
      // Under the line it is about: the first ones are brought by the change, the others hold once all is changed.
      const more = document.createElement("tr"), cell = document.createElement("td"), list = document.createElement("ul");
      more.className = "advice-reasons";
      cell.colSpan = 2;
      for (const [kind, texts] of [["gain", gains ?? []], ["left", left ?? []]] as const) for (const text of texts) {
        const line = document.createElement("li");
        line.dataset.reason = kind;
        line.textContent = text;
        list.append(line);
      }
      cell.append(list);
      more.append(cell);
      body.append(more);
    }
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
  if (bars.some(bar => bar.utilization != null)) {
    const period = document.createElement("p");
    period.className = "advice-notes";
    period.textContent = m.wifi_advice.load_period;
    box.append(period);
  }
  return box;
}
