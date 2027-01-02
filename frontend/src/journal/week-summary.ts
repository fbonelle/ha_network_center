// The Week view of the Journal: the last seven days in a page. What happened is counted, what
// still asks for a look comes first, then what changed, and the switch that sends the same
// summary. The backend assembles it from the Journal days and the quality report.

interface WeekSummary {
  start: number; end: number; first: string; last: string; partial: boolean; unmeasured: number;
  internet: {outages: number; seconds: number; measured: boolean};
  faults: {count: number; items: {node_id: string | null; name: string; at: number; severity?: string | null; duration?: number | null}[]};
  absences: {count: number; seconds: number; devices: number; items: {node_id: string; name: string; count: number; seconds: number}[]};
  discovered: number; latency: number | null;
  look: WeekPoint[]; changes: WeekChange[];
}

/** What still asks for a look at the end of the week. */
type WeekPoint =
  | {kind: "fault_open"; node_id: string; name: string; since: number}
  | {kind: "sources"; names: string[]}
  | {kind: "recurring"; what: "latency" | "wan" | "lan" | "degraded"; hour: number; dates: string[]; median?: number; baseline?: number}
  | {kind: "unstable"; node_id: string; name: string; count: number}
  | {kind: "radio_unstable"; node_id: string; name: string; count: number; band_ghz?: number | null; index?: number; channels: number[]; dates: string[]}
  | {kind: "weak"; clients: string[]; names: string[]; signal_dbm: number}
  | {kind: "wifi" | "waiting"; count: number};

/** What is no longer as it was. */
type WeekChange =
  | {kind: "equipment"; added?: number; removed?: number; moved?: number; merged?: number}
  | {kind: "channel"; node_id: string | null; name: string; dates: string[]; band_ghz?: number | null; index?: number; path: number[]}
  | {kind: "security" | "address" | "infra_gateway" | "infra_gateway_mac" | "infra_dhcp_server"; node_id: string | null; name: string;
     dates: string[]; ssid?: string | null; before?: string | null; after?: string | null}
  | {kind: "addresses"; count: number} | {kind: "settings"; count: number};

/** A line of a list: its words, where an equipment opens its record, and a quieter detail. */
interface WeekLine {parts: (string | {node: string | null; name: string})[]; detail: string}

type WeekLink = (subject: JournalSubject, label: string) => HTMLElement;

/** A counted word without its count, which stands beside it. */
function weekWord(forms: PluralForms, language: string, count: number) {
  return fillText(pluralText(forms, language, count), {count: ""}).trim();
}

/** The sentence of the week: calm or not, then how many things ask for a look. */
function weekHeadline(m: TopologyMessages, language: string, week: WeekSummary) {
  const w = m.week, count = week.look.length;
  return [week.faults.count || week.internet.outages ? w.busy : w.calm,
    count ? fillText(pluralText(pluralForms(w, "to_look"), language, count), {count: count.toLocaleString(language)}) : w.nothing].join(" · ");
}

/** The five figures of the week: a value, its words, and whether it is good or asks for a look. */
function weekFigures(m: TopologyMessages, language: string, week: WeekSummary): {key: string; value: string; text: string; tone: string}[] {
  const w = m.week, {internet, faults, absences} = week;
  const figure = (key: string, count: number, forms: PluralForms, tone = "", ...more: string[]) => ({key, tone, value: count.toLocaleString(language),
    text: [weekWord(forms, language, count), ...more].filter(Boolean).join(" · ")});
  const lasted = (seconds: number) => seconds ? journalDuration(seconds, language) : "";
  const latency = week.look.some(point => point.kind === "recurring" && point.what === "latency");
  return [
    internet.measured ? figure("internet", internet.outages, pluralForms(w, "outages"), internet.outages ? "warn" : "good", lasted(internet.seconds))
      : {key: "internet", value: "—", text: w.unknown, tone: ""},
    figure("faults", faults.count, pluralForms(w, "faults"), faults.count ? "warn" : "good"),
    figure("absences", absences.count, pluralForms(w, "absences"), "", lasted(absences.seconds),
      absences.items.length && absences.devices <= 2 ? listText(language, absences.items.map(item => item.name)) : ""),
    figure("discovered", week.discovered, pluralForms(w, "discovered")),
    ...(week.latency === null ? [] : [{key: "latency", value: measureText(language, week.latency, m.thresholds.units.ms), text: w.latency, tone: latency ? "warn" : ""}]),
  ];
}

/** Calendar dates in the reader's words: "19 Dec, 22 Dec". */
function weekDates(language: string, dates: string[]) {
  const format = new Intl.DateTimeFormat(language, {day: "numeric", month: "short", timeZone: "UTC"});
  return dates.map(day => {
    const stamp = Date.parse(day + "T12:00:00Z");
    return Number.isFinite(stamp) ? format.format(stamp) : day;
  }).join(", ");
}

/** The words of what asks for a look. */
function weekPointLine(m: TopologyMessages, language: string, zone: string, point: WeekPoint): WeekLine {
  const w = m.week, number = (value: number) => value.toLocaleString(language);
  if (point.kind === "fault_open")
    return {parts: [{node: point.node_id, name: point.name}, " · " + (m.journal.lines as Record<string, string>).fault],
      detail: fillText(m.journal.details.since, {when: new Date(point.since * 1000).toLocaleString(language,
        momentOptions({timeZone: zone, day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"}))})};
  if (point.kind === "sources") return {parts: [fillText(w.sources, {names: listText(language, point.names)})], detail: ""};
  if (point.kind === "recurring") {
    const clock = (hour: number) => clockText(language, String(hour % 24).padStart(2, "0") + ":00");
    const text = point.what === "latency" ? w.high_latency : point.what === "wan" ? w.wan : w.lan;
    const facts = point.median !== undefined && point.baseline !== undefined
      ? fillText(w.against, {median: number(point.median), baseline: number(point.baseline)}) : "";
    return {parts: [fillText(text, {start: clock(point.hour), end: clock(point.hour + 4)})],
      detail: [facts, weekDates(language, point.dates)].filter(Boolean).join(" · ")};
  }
  if (point.kind === "unstable")
    return {parts: [{node: point.node_id, name: point.name}, " · " + w.unstable],
      detail: fillText(pluralText(pluralForms(w, "times"), language, point.count), {count: number(point.count)})};
  if (point.kind === "radio_unstable")
    return {parts: [{node: point.node_id, name: point.name}, " · " + unsettledRadioText(m, language, point)], detail: weekDates(language, point.dates)};
  if (point.kind === "weak") {
    const [before, after] = w.weak.split("{names}");
    return {parts: [before, ...point.clients.flatMap((node, place) => [...(place ? [", "] : []), {node, name: point.names[place] ?? ""}]), after],
      detail: dbmText(language, point.signal_dbm!) + " dBm"};
  }
  // The tab that answers is named, never opened: a click inside the Journal stays in it.
  return point.kind === "wifi" ? {parts: [fillText(w.wifi, {count: number(point.count)})], detail: m.wifi + " › " + m.wifi_advice.mode}
    : {parts: [fillText(w.waiting, {count: number(point.count)})], detail: m.administration + " › " + m.workshop.tabs.equipment};
}

/** The words of what changed. */
function weekChangeLine(m: TopologyMessages, language: string, change: WeekChange): WeekLine {
  const w = m.week, number = (value: number) => value.toLocaleString(language);
  if (change.kind === "equipment") {
    const counts = (["added", "removed", "moved", "merged"] as const).filter(key => change[key])
      .map(key => fillText(w[key], {count: number(change[key]!)}));
    return {parts: [w.equipment + " · " + counts.join(" · ")], detail: ""};
  }
  if (change.kind === "addresses" || change.kind === "settings") return {parts: [fillText(w[change.kind], {count: number(change.count)})], detail: ""};
  const subject = {node: change.node_id, name: change.name}, detail = weekDates(language, change.dates);
  if (change.kind === "channel") {
    const band = change.band_ghz ? radioBandName(language, change.band_ghz, change.index) + " · " : "";
    return {parts: [subject, " · " + band + fillText(w.channel, {path: change.path.map(number).join(" → ")})], detail};
  }
  if (change.kind === "security") {
    const ways = m.radios.securities as Record<string, string>;
    const protection = (raw?: string | null) => raw ? raw.split("+").map(way => ways[way] ?? way).join(" / ") : "—";
    return {parts: [subject, " · " + fillText(m.journal.lines.network_security, {ssid: change.ssid ?? "",
      before: protection(change.before), after: protection(change.after)})], detail};
  }
  const kind = (m.changes.kinds as Record<string, string>)[change.kind === "address" ? "ip_changed" : change.kind];
  return {parts: [subject, " · " + kind + " · " + (change.before || "—") + " → " + (change.after || "—")], detail};
}

/**
 * The line that turns the summary sent every week on, with its day and its hour, each saved as
 * it changes. The Journal shows it under the summary and Configuration among the alerts.
 */
function weekReportRow(title: string, hint: string, m: TopologyMessages, language: string, alerts: AlertValues,
  save: (change: {week?: boolean; week_day?: number; week_hour?: number}) => void) {
  const list = (label: string, control: string, chosen: number, options: string[]) => {
    const select = document.createElement("select");
    select.dataset.control = control;
    select.disabled = !alerts.week;
    select.setAttribute("aria-label", title + " · " + label);
    options.forEach((text, value) => select.add(new Option(text, String(value))));
    select.value = String(chosen);
    return select;
  };
  // Monday first, as the backend counts the days; 1 January 2024 was one.
  const weekday = new Intl.DateTimeFormat(language, {weekday: "long", timeZone: "UTC"});
  const day = list(m.week.send_day, "week-day", alerts.week_day, Array.from({length: 7}, (_, place) => weekday.format(Date.UTC(2024, 0, 1 + place, 12))));
  const hour = list(m.week.send_hour, "week-hour", alerts.week_hour, Array.from({length: 24}, (_, value) => clockText(language, String(value).padStart(2, "0") + ":00")));
  day.onchange = () => save({week_day: Number(day.value)});
  hour.onchange = () => save({week_hour: Number(hour.value)});
  const row = shellSwitchRow(title, hint, alerts.week, week => save({week}));
  const toggle = row.querySelector<HTMLElement>(".nc-switch")!, controls = document.createElement("span");
  toggle.dataset.control = "week";
  controls.className = "nc-alert-controls";
  controls.append(day, hour);
  toggle.before(controls);
  return row;
}

interface WeekHost {
  hass(): TopologyHass | undefined;
  zone(): string;
  alerts(): AlertValues | undefined;
  /** Saves alert settings; a refusal is told by the panel, which then shows the values in force. */
  save(change: {week?: boolean; week_day?: number; week_hour?: number}): Promise<void>;
  link: WeekLink;
}

class WeekSummaryView {
  readonly element = document.createElement("section");
  private body = document.createElement("div");
  private status = document.createElement("p");
  private send = document.createElement("section");
  private request = 0;
  private messages?: TopologyMessages;
  private sent = "";

  constructor(private host: WeekHost) {
    this.element.className = "week-summary";
    this.body.className = "week-body";
    this.status.setAttribute("role", "status");
    this.send.className = "week-card week-send";
    this.element.append(this.status, this.body, this.send);
  }

  /** Reads the week again; the one in view stays until the answer. */
  async load(messages: TopologyMessages) {
    const hass = this.host.hass(), generation = ++this.request;
    if (!hass) return;
    if (this.messages !== messages) this.body.replaceChildren();
    this.messages = messages;
    this.sent = "";
    this.drawSend();
    this.status.textContent = this.body.childElementCount ? "" : messages.loading;
    try {
      const week = await hass.callWS<WeekSummary>({type: "ha_network_center/week_summary", radios: true});
      if (generation !== this.request) return;
      console.debug("[ha_network_center] Week summary read: to_look_at=%d, changes=%d", week.look.length, week.changes.length);
      this.status.textContent = "";
      this.draw(week, hass.language);
    } catch (error) {
      if (generation !== this.request) return;
      console.warn("[ha_network_center] Week summary unavailable: code=%s", requestErrorCode(error));
      this.body.replaceChildren();
      this.status.textContent = messages.journal.unavailable;
    }
  }

  /** An answer still awaited is no longer wanted. */
  cancel() {
    this.request++;
  }

  /** The settings of the summary sent follow what is published; the control in use keeps the focus. */
  drawSend() {
    const m = this.messages, alerts = this.host.alerts(), hass = this.host.hass();
    this.send.hidden = !alerts;
    if (!m || !alerts || !hass) return;
    const names = recipientNames(hass, hass.language, alerts.targets);
    const shown = JSON.stringify([alerts.week, alerts.week_day, alerts.week_hour, names]);
    if (shown === this.sent) return;
    this.sent = shown;
    const root = this.element.getRootNode() as Document | ShadowRoot, focused = root.activeElement as HTMLElement | null;
    const kept = focused && this.send.contains(focused) ? focused.dataset.control : undefined;
    const row = weekReportRow(m.week.send, fillText(m.week.send_hint, {names}), m, hass.language, alerts, change => {
      // Drawn again whatever the answer: a refusal shows the values in force.
      void this.host.save(change).finally(() => { this.sent = ""; this.drawSend(); });
    });
    row.querySelector(".nc-switch-text > span")!.append(" ", saveModeLabel("now", m.settings.save_now));
    this.send.replaceChildren(row);
    if (kept) this.send.querySelector<HTMLElement>(`[data-control="${kept}"]`)?.focus({preventScroll: true});
  }

  private card(title: string, name: string, lines: WeekLine[], none = "") {
    const card = qualityElement("section", "week-card");
    card.dataset.week = name;
    card.append(qualityElement("h4", "", title));
    if (!lines.length) {
      card.append(qualityElement("p", "week-none", none));
      return card;
    }
    const list = qualityElement("ul", "week-lines");
    for (const {parts, detail} of lines) {
      const item = qualityElement("li"), text = qualityElement("span");
      for (const part of parts) {
        if (typeof part === "string") text.append(part);
        else if (part.node) text.append(this.host.link({node_id: part.node, key: part.node, name: part.name}, part.name));
        else text.append(qualityElement("strong", "", part.name));
      }
      item.append(text);
      if (detail) item.append(qualityElement("small", "", detail));
      list.append(item);
    }
    card.append(list);
    return card;
  }

  private draw(week: WeekSummary, language: string) {
    const m = this.messages!, w = m.week, zone = this.host.zone();
    const head = qualityElement("section", "week-card week-head"), calm = !week.faults.count && !week.internet.outages;
    head.dataset.tone = calm ? "good" : "warn";
    const range = new Intl.DateTimeFormat(language, {day: "numeric", month: "long", timeZone: "UTC"})
      .formatRange(Date.parse(week.first + "T12:00:00Z"), Date.parse(week.last + "T12:00:00Z"));
    head.append(qualityElement("h4", "", weekHeadline(m, language, week)), qualityElement("p", "", calm && week.internet.measured ? range + " · " + w.calm_text : range));
    if (week.partial) head.append(qualityElement("p", "week-notice", w.partial));
    // Under an hour, a restart of Home Assistant leaves nothing worth a sentence.
    if (week.unmeasured >= 3600) head.append(qualityElement("p", "week-notice", fillText(w.unmeasured, {duration: journalDuration(week.unmeasured, language)})));
    const figures = qualityElement("div", "week-figures");
    for (const {key, value, text, tone} of weekFigures(m, language, week)) {
      const figure = qualityElement("div", "week-figure");
      figure.dataset.figure = key;
      if (tone) figure.dataset.tone = tone;
      figure.append(qualityElement("strong", "", value), qualityElement("span", "", text));
      figures.append(figure);
    }
    const lists = qualityElement("div", "week-lists");
    const look = this.card(w.look_title, "look", week.look.map(point => weekPointLine(m, language, zone, point)), w.look_none);
    if (week.look.length) look.dataset.tone = "warn";
    lists.append(look, this.card(w.changes_title, "changes", week.changes.map(change => weekChangeLine(m, language, change)), w.changes_none));
    if (week.faults.items.length) {
      const left = week.faults.count - week.faults.items.length;
      const faults = week.faults.items.map(item => ({parts: [{node: item.node_id, name: item.name}],
        detail: [new Date(item.at * 1000).toLocaleString(language, timeOptions({timeZone: zone, weekday: "short", day: "numeric", hour: "2-digit", minute: "2-digit"})),
          item.duration ? journalDuration(item.duration, language) : w.ongoing].join(" · ")}));
      lists.append(this.card(w.faults_title + (left > 0 ? " · +" + left.toLocaleString(language) : ""), "faults", faults));
    }
    this.body.replaceChildren(head, figures, lists);
  }
}

const weekStyles = `
  /* The Week view of the Journal: a sentence, five figures, two lists, then the switch that sends it. */
  .network-changes > .week-summary {display:grid;grid-template-columns:minmax(0,1fr);gap:12px;margin:12px 0;padding:0;border:0;background:none;box-shadow:none}
  .week-summary > [role=status]:empty {display:none}
  .week-summary p {margin:0}
  .week-body {display:grid;grid-template-columns:minmax(0,1fr);gap:12px;min-width:0}
  .week-body:empty {display:none}
  .week-summary .week-card {display:grid;grid-template-columns:minmax(0,1fr);align-content:start;gap:6px;min-width:0;margin:0;padding:12px 16px;
    border:1px solid var(--divider-color);border-radius:16px;background:var(--card-background-color);box-shadow:none}
  .week-summary h4 {margin:0;font-size:var(--nc-font-l);font-weight:500;overflow-wrap:break-word}
  .week-head p,.week-none {color:var(--secondary-text-color);font-size:var(--nc-font-m)}
  .week-summary :is(.week-card,.week-figure)[data-tone=good] {border-inline-start:3px solid var(--success-color,#43a047)}
  .week-summary :is(.week-card,.week-figure)[data-tone=warn] {border-inline-start:3px solid var(--warning-color,#b17822)}
  .week-head .week-notice {color:var(--primary-text-color)}
  .week-figures {display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px}
  .week-figure {display:grid;align-content:start;gap:2px;min-width:0;padding:10px 14px;border:1px solid var(--divider-color);border-radius:12px;
    background:var(--card-background-color)}
  .week-figure strong {font-size:var(--nc-font-xl);line-height:1.2;font-weight:500}
  .week-figure span {color:var(--secondary-text-color);font-size:var(--nc-font-s);overflow-wrap:break-word}
  .week-lists {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr));gap:12px}
  .week-lines {list-style:none;margin:0;padding:0;border:0}
  .week-lines li {font-size:var(--nc-font-m);display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:2px 16px;padding:8px 0;border-top:1px solid var(--divider-color)}
  .week-lines li > span {flex:1 1 14rem;min-width:0;overflow-wrap:break-word}
  .week-lines li > small {flex:0 1 auto;min-width:0}
  .week-summary .nc-switch-row {flex-wrap:wrap;gap:8px 16px;padding:0;border:0}
  .week-summary .nc-switch-row > .nc-switch-text {flex:1 1 16rem;min-width:0}
  .week-summary select {box-sizing:border-box;width:auto;min-height:40px;min-width:0;max-width:100%;padding:0 10px;margin:0;
    border:1px solid var(--divider-color);border-radius:10px;font:inherit;color:inherit;background:transparent}
  :is(.week-summary,.nc-alerts) select:disabled {opacity:1;color:var(--secondary-text-color);border-style:dashed}
  .network-changes .view-switch {margin:0}
  /* The views, the title and the refresh share the first row; the day navigation takes the next one. The views come first,
     as in the other tabs: neither a longer title, a command that leaves nor a scrollbar moves them when another one is chosen. */
  .network-changes > header.network-changes-head {grid-template-columns:auto minmax(0,1fr) auto;gap:8px 16px}
  .network-changes-head > .change-controls {grid-column:1/-1}
  /* The week has no day to choose, no filter and no line of its own: the header keeps its title and its switch. */
  .network-changes[data-mode=week] > :not(header,.week-summary) {display:none!important}
  .network-changes[data-mode=week] > header > .change-controls {display:none}
  /* The comparison of two days has its own days and its own reading: the header keeps its title and its switch. */
  .network-changes[data-mode=compare] > :not(header,.journal-comparison) {display:none!important}
  .network-changes[data-mode=compare] > header > .change-controls {display:none}
  /* It reads nothing again either; the place of that command is kept, so that the line stays as high. */
  .network-changes[data-mode=compare] > header > button {visibility:hidden}
  .journal-comparison > * {margin-block:0}
  .journal-comparison > .inventory-report > summary {display:none}
  .journal-comparison > [role=status]:empty {display:none}
  @container (max-width:599px) {
    .network-changes > header > .view-switch {order:0;grid-column:1/-1;margin-block:6px 0}
    .network-changes:is([data-mode=week],[data-mode=compare]) > header > .view-switch {grid-column:1}
    .network-changes:is([data-mode=week],[data-mode=compare]) > header > button {order:0;margin-block:0}
    .network-changes > .week-summary {order:1;margin-block:8px}
    .week-figures {grid-template-columns:repeat(2,minmax(0,1fr))}
  }
`;
