// The last days of an equipment, in its record: how steady it was, its access points, its signal
// and what is worth remembering. The backend reads it from what Home Assistant records
// (`equipment_life`) and leaves out the presence of a device that follows somebody.

interface EquipmentLifeAnswer {
  node_id: string; days: number; start: number; end: number; kept_days?: number;
  presence: "told" | "personal" | "observed";
  availability?: QualityTime & {outages: number; days: LifeDay[]};
  access_points?: {moves: number; shares: {name: string; share: number}[]};
  signal?: {mean: number; low: number; level: SignalLevel; good: number; fair: number;
    days: {at: number; mean: number; low: number; level: SignalLevel}[]};
  lines: JournalEntry[]; more: number;
}
interface LifeDay extends QualityTime {at: number; outages: number}

/**
 * How a day is drawn: down after any outage, unknown when nothing was measured, paused when the
 * equipment did nothing but sleep, or was under maintenance or off on purpose. That a part of the
 * day was not measured is another matter, told beside any of them (`partlyMeasured`).
 */
function lifeDayState(day: LifeDay): "down" | "unknown" | "paused" | "available" {
  return day.down > 0 ? "down" : day.available ? "available" : day.paused ? "paused" : "unknown";
}

/** A period in the reader's words: "30 days". */
function lifePeriod(language: string, days: number) {
  return periodText(language, days, "day");
}

const lifeDbm = (language: string, dbm: number) => dbmText(language, dbm) + " dBm";

/** The share of each access point as whole percents that never claim all the time for one of several. */
function lifeShare(language: string, share: number, alone: boolean) {
  const percent = alone ? 1 : Math.min(.99, Math.max(.01, share));
  return percent.toLocaleString(language, {style: "percent", maximumFractionDigits: 0});
}

/** The two figures of a period: the availability over the measured time, and the outages seen in it; neither claims anything of a time nobody measured. */
function lifeFigures(m: TopologyMessages, language: string, life: EquipmentLifeAnswer): {key: string; value: string; text: string; tone: string}[] {
  const l = m.life, told = life.availability;
  if (!told) return [];
  const share = qualityShare(told), period = lifePeriod(language, life.kept_days ?? life.days);
  const outages = partlyMeasured(told, LEFT_UNSAID) ? fillText(pluralText(pluralForms(l, "outages_measured"), language, told.outages),
    {measured: journalDuration(told.available + told.down, language)}) : fillText(pluralText(pluralForms(l, "outages"), language, told.outages), {period});
  return [
    {key: "online", text: l.online, tone: share === undefined ? "" : told.down ? "warn" : "good",
      value: share === undefined ? "—" : share.toLocaleString(language, {style: "percent", maximumFractionDigits: 2})},
    {key: "outages", value: share === undefined ? "—" : told.outages.toLocaleString(language), tone: share === undefined ? "" : told.outages ? "warn" : "good",
      text: share === undefined ? m.quality.unmeasured : outages},
  ];
}

/** The sentence under the access points: how many times the equipment moved, and whether that is little. */
function lifeMoves(m: TopologyMessages, language: string, moves: number, days: number) {
  if (!moves) return m.life.same;
  const count = fillText(pluralText(pluralForms(m.life, "moves"), language, moves), {count: moves.toLocaleString(language)});
  // Less than one move every three days: such a device does not hesitate between two access points.
  return moves * 3 <= days ? count + " · " + m.life.steady : count;
}

interface LifeHost {
  hass(): TopologyHass | undefined;
}

class EquipmentLife {
  readonly element = document.createElement("section");
  private period = document.createElement("div");
  private status = document.createElement("p");
  private body = document.createElement("div");
  private days = 30;
  private request = 0;
  private node?: TopologyNode;
  private messages?: TopologyMessages;
  private language = "";
  private thresholds?: string;
  private answer?: EquipmentLifeAnswer;

  constructor(private host: LifeHost) {
    this.element.className = "equipment-life";
    this.period.className = "life-period";
    this.status.setAttribute("role", "status");
    this.body.className = "life-body";
    this.element.append(this.period, this.status, this.body);
  }

  /** Shows the days of an equipment: read once, when its tab is first shown or its period changes. */
  show(node: TopologyNode, messages: TopologyMessages, limits?: ThresholdValues) {
    // The levels of a signal follow the thresholds in force: what was read with others is read again.
    const thresholds = JSON.stringify(limits ?? null), moved = this.thresholds !== undefined && this.thresholds !== thresholds;
    this.thresholds = thresholds;
    const language = this.host.hass()?.language ?? "en", former = this.node;
    this.node = node;
    if (this.messages !== messages || this.language !== language) {
      this.messages = messages;
      this.language = language;
      // One line: what is chosen on the left, the two periods on the right, small. The tab above
      // names no period, so nothing on the screen says "30 days" twice.
      const name = qualityElement("span", "", messages.life.period);
      // The group carries the same words as its accessible name: read once, not twice.
      name.setAttribute("aria-hidden", "true");
      const choice = shellSegmented(messages.life.period, [7, 30].map(days => ({value: String(days), label: lifePeriod(language, days)})), String(this.days), value => {
        this.days = Number(value);
        void this.load();
      });
      this.period.replaceChildren(name, choice);
      if (this.answer && former?.node_id === node.node_id) this.draw();
    }
    if (former?.node_id !== node.node_id) {
      this.answer = undefined;
      this.body.replaceChildren();
      void this.load();
    } else if (moved) void this.load();
    else if (former !== node && this.answer) this.drawNow();
  }

  /** The record closed or shows another equipment: what is still awaited is no longer wanted. */
  reset() {
    this.request++;
    this.node = this.answer = undefined;
    this.body.replaceChildren();
    this.status.textContent = "";
  }

  private async load() {
    const hass = this.host.hass(), m = this.messages, node = this.node, request = ++this.request;
    if (!hass || !m || !node) return;
    // The period in view stays until the next one is read.
    this.status.textContent = this.answer ? "" : m.loading;
    this.element.setAttribute("aria-busy", "true");
    try {
      const answer = await hass.callWS<EquipmentLifeAnswer>({type: "ha_network_center/equipment_life", node_id: node.node_id, days: this.days});
      await learnIntegrationNames(hass, m, journalOrigins(hass, answer.lines));
      if (request !== this.request) return;
      this.answer = answer;
      this.status.textContent = "";
      console.debug("[ha_network_center] Equipment period read: days=%d, lines=%d", answer.days, answer.lines.length);
      this.draw();
    } catch (error) {
      if (request !== this.request) return;
      this.answer = undefined;
      this.body.replaceChildren();
      this.status.textContent = m.diagnosis.unavailable;
      console.warn("[ha_network_center] Equipment period unavailable: code=%s", requestErrorCode(error));
    } finally {
      if (request === this.request) this.element.removeAttribute("aria-busy");
    }
  }

  private zone() {
    const hass = this.host.hass();
    return profileTimeZone(hass);
  }

  private card(name: string, title: string) {
    const card = qualityElement("section", "life-card");
    card.dataset.life = name;
    card.append(qualityElement("h4", "", title));
    return card;
  }

  /** One cell per day under its dates; the drawing is told in words by its label and the title of each cell. */
  private strip(label: string, days: {at: number; state: string; text: string; partial?: boolean}[]) {
    const strip = qualityElement("div", "life-strip"), axis = qualityElement("div", "life-axis");
    const date = new Intl.DateTimeFormat(this.language, {day: "numeric", month: "short", timeZone: this.zone()});
    strip.setAttribute("role", "img");
    strip.setAttribute("aria-label", label);
    for (const {at, state, text, partial} of days) {
      const cell = qualityElement("i");
      cell.dataset.state = state;
      cell.toggleAttribute("data-partial", !!partial);
      cell.title = date.format(at * 1000) + " · " + text;
      strip.append(cell);
    }
    // The first day, the one in the middle when there is room between the two, then the last.
    const last = days.length - 1, marks = days.length > 6 ? [0, Math.round(last / 2), last] : [0, last];
    axis.append(...[...new Set(marks)].map(place => qualityElement("span", "", date.format(days[place].at * 1000))));
    return [strip, axis];
  }

  private draw() {
    const m = this.messages, life = this.answer, hass = this.host.hass();
    if (!m || !life || !hass) return;
    const l = m.life, language = this.language, blocks: HTMLElement[] = [];
    if (life.presence !== "told") blocks.push(qualityElement("p", "life-note", l[life.presence]));
    const figures = lifeFigures(m, language, life);
    if (figures.length) {
      const row = qualityElement("div", "life-figures");
      for (const {key, value, text, tone} of figures) {
        const figure = qualityElement("div", "life-figure");
        figure.dataset.figure = key;
        if (tone) figure.dataset.tone = tone;
        figure.append(qualityElement("strong", "", value), qualityElement("span", "", text));
        row.append(figure);
      }
      blocks.push(row);
    }
    if (life.availability?.days.length) blocks.push(this.drawDays(m, life.availability));
    if (life.access_points?.shares.length) blocks.push(this.drawPlaces(m, life.access_points, life.kept_days ?? life.days));
    if (life.signal) blocks.push(this.drawSignal(m, life.signal));
    blocks.push(this.drawLines(m, hass, life));
    if (life.kept_days) blocks.push(qualityElement("p", "life-note", fillText(l.kept, {period: lifePeriod(language, life.kept_days)})));
    this.body.replaceChildren(...blocks);
    this.drawNow();
  }

  private drawDays(m: TopologyMessages, told: NonNullable<EquipmentLifeAnswer["availability"]>) {
    const l = m.life, q = m.quality, language = this.language, card = this.card("days", l.days);
    const lasted = (seconds: number) => journalDuration(seconds, language);
    const days = told.days.map(day => {
      const state = lifeDayState(day), partial = partlyMeasured(day);
      const outages = fillText(pluralText(pluralForms(q, "bucket_outages"), language, day.outages), {count: day.outages.toLocaleString(language)});
      return {at: day.at, state, partial, text: [state === "down" ? (day.outages ? outages + " · " : "") + m.statuses.offline + " " + lasted(day.down)
        : state === "unknown" ? q.unmeasured : state === "available" ? q.state_available : "", day.paused ? q.paused + " " + lasted(day.paused) : "",
      partial ? q.unmeasured + " " + lasted(unmeasuredTime(day)) : ""].filter(Boolean).join(" · ")};
    });
    const figures = lifeFigures(m, language, this.answer!).map(({value, text}) => value + " " + text).join(" · ");
    card.append(...this.strip(l.days + " · " + figures, days));
    if (days.some(day => day.partial || day.state === "unknown"))
      card.append(qualityElement("p", "life-note", fillText(l.unmeasured, {duration: lasted(unmeasuredTime(told))})));
    if (told.paused) card.append(qualityElement("p", "life-note", q.paused + " · " + lasted(told.paused)));
    return card;
  }

  private drawPlaces(m: TopologyMessages, places: NonNullable<EquipmentLifeAnswer["access_points"]>, days: number) {
    const card = this.card("places", m.life.places), bar = qualityElement("div", "life-shares"), names = qualityElement("ul", "life-names");
    bar.setAttribute("aria-hidden", "true");
    places.shares.forEach(({name, share}, place) => {
      const part = qualityElement("i"), item = qualityElement("li"), mark = qualityElement("i");
      part.style.flexGrow = String(share);
      // Past the fourth, the access points share the last colour: their names tell them apart.
      part.dataset.place = mark.dataset.place = String(Math.min(place, 3));
      mark.setAttribute("aria-hidden", "true");
      item.append(mark, qualityElement("span", "", name + " · " + lifeShare(this.language, share, places.shares.length === 1)));
      bar.append(part);
      names.append(item);
    });
    card.append(bar, names, qualityElement("p", "life-note", lifeMoves(m, this.language, places.moves, days)));
    return card;
  }

  private drawSignal(m: TopologyMessages, signal: NonNullable<EquipmentLifeAnswer["signal"]>) {
    const card = this.card("signal", m.link.signal), language = this.language;
    const text = (mean: number, low: number) => fillText(m.life.signal, {mean: lifeDbm(language, mean), low: lifeDbm(language, low)});
    const summary = text(signal.mean, signal.low) + " (" + m.link.levels[signal.level] + ")";
    if (signal.days.length > 1) card.append(...this.strip(summary, signal.days.map(day =>
      ({at: day.at, state: day.level, text: m.link.levels[day.level] + " · " + text(day.mean, day.low)}))));
    card.append(qualityElement("p", "life-note", summary));
    return card;
  }

  private drawLines(m: TopologyMessages, hass: TopologyHass, life: EquipmentLifeAnswer) {
    const card = this.card("lines", m.life.remember), list = qualityElement("ul", "life-lines"), wording = new JournalWording(m, hass, this.zone());
    const date = new Intl.DateTimeFormat(this.language, {day: "numeric", month: "short", timeZone: this.zone()});
    for (const entry of life.lines) {
      const item = qualityElement("li"), text = qualityElement("span"), detail = wording.details(entry, life.end);
      item.dataset.kind = entry.kind;
      text.append(wording.action(entry));
      if (detail) text.append(qualityElement("small", "", detail));
      item.append(qualityElement("time", "", date.format(entry.at * 1000)), text);
      list.append(item);
    }
    if (life.more) list.append(qualityElement("li", "life-more", fillText(pluralText(pluralForms(m.life, "more"), this.language, life.more),
      {count: life.more.toLocaleString(this.language)})));
    card.append(list, qualityElement("p", "life-note life-nothing", m.life.nothing));
    return card;
  }

  /** What the published row says now stands first among what to remember: a weak signal. */
  private drawNow() {
    const m = this.messages, list = this.body.querySelector(".life-lines"), link = this.node?.link_quality;
    if (!m || !list) return;
    list.querySelector("[data-now]")?.remove();
    if (link?.signal_level === "weak" && link.signal_dbm != null && !link.signal_stale) {
      const item = qualityElement("li");
      item.dataset.now = "";
      item.append(qualityElement("time", "", m.life.now), qualityElement("span", "", fillText(m.life.weak, {value: lifeDbm(this.language, link.signal_dbm)})));
      list.prepend(item);
    }
    this.body.querySelector<HTMLElement>(".life-nothing")!.hidden = !!list.childElementCount;
  }
}

const lifeStyles = `
  /* The last days of an equipment, in its record. */
  .equipment-life {display:grid;grid-template-columns:minmax(0,1fr);gap:10px;min-width:0;margin:0;padding:8px 0 0;border:0;background:none}
  .equipment-life p {margin:0}
  .life-period {display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px 12px;min-width:0;color:var(--secondary-text-color);font-size:var(--nc-font-m)}
  .life-period .nc-segmented {display:inline-grid;padding:3px;gap:2px;border-radius:20px}
  .life-period .nc-segmented button {min-height:32px;padding:4px 14px;border-radius:17px;white-space:nowrap}
  .equipment-life > [role=status]:empty {display:none}
  .equipment-life[aria-busy] > .life-body {opacity:.6}
  .life-body {display:grid;grid-template-columns:minmax(0,1fr);gap:10px;min-width:0}
  .life-body:empty {display:none}
  .life-note {color:var(--secondary-text-color);font-size:var(--nc-font-s);line-height:1.45;overflow-wrap:break-word}
  .life-figures {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,8.5rem),1fr));gap:8px}
  .life-figure,.equipment-life .life-card {min-width:0;margin:0;padding:10px 12px;border:1px solid var(--divider-color);border-radius:12px;background:var(--card-background-color)}
  .life-figure {display:grid;align-content:start;gap:2px}
  .life-figure[data-tone=good] {border-inline-start:3px solid var(--success-color,#43a047)}
  .life-figure[data-tone=warn] {border-inline-start:3px solid var(--warning-color,#b17822)}
  .life-figure strong {font-size:var(--nc-font-xl);line-height:1.2;font-weight:500}
  .life-figure span {color:var(--secondary-text-color);font-size:var(--nc-font-s);overflow-wrap:break-word}
  .equipment-life .life-card {display:grid;grid-template-columns:minmax(0,1fr);gap:8px}
  .equipment-life h4 {margin:0;font-size:var(--nc-font-m);font-weight:500}
  .life-strip {display:flex;gap:2px;height:28px}
  .life-strip i {flex:1 1 0;min-width:0;border-radius:3px;background:var(--success-color,#43a047)}
  .life-strip i:is([data-state=down],[data-state=weak]) {background:var(--error-color,#db4437)}
  .life-strip i[data-state=fair] {background:var(--warning-color,#ffa600)}
  /* A day without any measurement has no colour; one partly without is drawn as in the quality report. */
  .life-strip i[data-state=unknown] {background:repeating-linear-gradient(135deg,color-mix(in srgb,var(--secondary-text-color) 45%,transparent) 0 3px,transparent 3px 6px)}
  .life-axis {display:flex;justify-content:space-between;gap:8px;color:var(--secondary-text-color);font-size:var(--nc-font-s)}
  .life-shares {display:flex;gap:2px;height:12px;overflow:hidden;border-radius:6px}
  .life-shares i {flex:1 1 0;min-width:3px}
  .life-shares i,.life-names i {background:var(--topology-accent,var(--primary-color))}
  :is(.life-shares,.life-names) i[data-place="1"] {background:var(--info-color,#2f7fc1)}
  :is(.life-shares,.life-names) i[data-place="2"] {background:var(--warning-color,#b17822)}
  :is(.life-shares,.life-names) i[data-place="3"] {background:var(--secondary-text-color)}
  .equipment-life ul {list-style:none;margin:0;padding:0;border:0}
  .life-names {display:flex;flex-wrap:wrap;gap:2px 16px;font-size:var(--nc-font-s)}
  .life-names li {display:flex;align-items:baseline;gap:6px;min-width:0;overflow-wrap:anywhere}
  .life-names i {flex:none;width:9px;height:9px;border-radius:2px}
  .life-lines li {display:grid;grid-template-columns:minmax(4.5rem,max-content) minmax(0,1fr);gap:2px 12px;padding:7px 0;border-top:1px solid var(--divider-color);font-size:var(--nc-font-m)}
  .life-lines li:first-child {border-top:0}
  .life-lines time {color:var(--secondary-text-color);max-width:7rem;overflow-wrap:break-word}
  .life-lines span {min-width:0;overflow-wrap:break-word}
  .life-lines small {display:block;color:var(--secondary-text-color);font-size:var(--nc-font-s)}
  .life-lines .life-more {display:block;color:var(--secondary-text-color);font-size:var(--nc-font-s)}
`;
