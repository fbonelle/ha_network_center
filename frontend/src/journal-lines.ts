/**
 * Lines of the Journal as the backend assembles them (`ha_network_center/journal_day`), and
 * their wording. The Journal tab and the equipment record share this renderer, so one fact
 * reads the same in both places.
 */
interface JournalEntry {
  id: string; at: number; family: string; kind: string; node_id: string | null; name: string;
  detail: Record<string, unknown>; routine: boolean;
}
interface JournalContextItem {
  kind: "fault" | "maintenance" | "switched_off" | "clients_reassigned"; node_id: string | null; name: string;
  since?: number; severity?: string; affected?: string[];
  // A burst of one router still in progress: what its clients are reported as, and how many remain.
  field?: string; after?: unknown; count?: number; remaining?: number;
}
interface JournalDay {
  start: number; end: number; date?: string | null; context: JournalContextItem[]; entries: JournalEntry[];
  counts: Record<string, number>;
  quiet: {online_all_day: number; supervised: number; internet: "available" | "unknown" | "not_available"} | null;
  malformed: number; partial: boolean; retention_start: number;
}
/** What a subject link opens: a configured record, or an inventory key for a record that never was one. */
interface JournalSubject {node_id?: string | null; key?: string; name: string}

/** Journal families, in the order of their summary tiles. */
const journalFamilies = ["faults", "availability", "internet", "interventions", "wifi", "discovery", "trends", "system"] as const;

/** A duration in its two largest units, in the reader's language: "2 h 5 min", "3 d 4 h", "40 s". */
function journalDuration(seconds: number, language: string) {
  const units: [Intl.NumberFormatOptions["unit"], number][] = [["day", 86400], ["hour", 3600], ["minute", 60], ["second", 1]];
  let left = Math.max(0, Math.round(seconds));
  if (left >= 60) left = Math.round(left / 60) * 60;
  const parts: string[] = [];
  for (const [unit, size] of units) {
    if (parts.length === 2) break;
    const amount = Math.floor(left / size);
    if (!amount && !(unit === "second" && !parts.length)) {
      if (parts.length) break;
      continue;
    }
    parts.push(amount.toLocaleString(language, {style: "unit", unit, unitDisplay: "short"}));
    left -= amount * size;
  }
  return parts.join(" ");
}

/** Calendar dates written by the backend as YYYY-MM-DD, shown as day and month in the reader's language. */
function localDates(text: string, language: string) {
  return text.replace(/\b(\d{4})-(\d{2})-(\d{2})\b/g, (_, year, month, day) =>
    new Date(Number(year), Number(month) - 1, Number(day), 12).toLocaleDateString(language, {day: "numeric", month: "numeric"}));
}

class JournalWording {
  constructor(private m: TopologyMessages, private hass: TopologyHass, private zone: string | undefined) {}
  time(seconds: number) {
    return new Date(seconds * 1000).toLocaleTimeString(this.hass.language, {timeZone: this.zone, hour: "2-digit", minute: "2-digit"});
  }
  // The panel's way to write a moment (formatTopologyMoment), in the Home Assistant time zone:
  // the day and month with the time, the year only when it is not the current one.
  moment(seconds: number) {
    const at = new Date(seconds * 1000);
    const year = (date: Date) => date.toLocaleDateString("en", {timeZone: this.zone, year: "numeric"});
    const options: Intl.DateTimeFormatOptions = year(at) === year(new Date())
      ? {timeZone: this.zone, day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"}
      : {timeZone: this.zone, dateStyle: "medium", timeStyle: "short"};
    return at.toLocaleString(this.hass.language, options);
  }
  private format(text: string, values: Record<string, string | number>) {
    return formatTopologyMessage(text, this.hass.language, values);
  }
  private plural(one: string, other: string, count: number) {
    return this.format(new Intl.PluralRules(this.hass.language).select(count) === "one" ? one : other, {count});
  }
  /** The subject of a line: an equipment, or the Internet access, the whole network or Home Assistant. */
  subject(entry: JournalEntry): {label: string; link?: JournalSubject} {
    const j = this.m.journal;
    if (["recurring_latency", "recurring_wan", "internet_down", "internet_degraded", "internet_back"].includes(entry.kind)) return {label: j.internet};
    if (["recurring_lan", "recurring_degraded"].includes(entry.kind)) return {label: this.m.local_network};
    if (entry.kind === "ha_started") return {label: j.home_assistant};
    if (entry.kind === "topology_imported") return {label: j.whole_network};
    // The devices one scan discovered together: the scan is the subject, each device follows as a link.
    if (entry.kind === "devices_discovered") return {label: j.discovery_scan};
    // The identities one reading updated together: the reading is the subject, each equipment follows as a link.
    if (entry.kind === "identities_updated") return {label: j.identity_reading};
    // A rule removed with its record: the record is gone, and has no name left to show.
    if (entry.kind === "alert_rule_removed" && !entry.name) return {label: j.removed_equipment};
    if (!entry.node_id && ["maintenance", "maintenance_ended"].includes(entry.kind)) return {label: j.whole_network};
    const key = typeof entry.detail.key === "string" ? entry.detail.key : undefined;
    return {label: entry.name, link: {node_id: entry.node_id, key: key ?? entry.node_id ?? undefined, name: entry.name}};
  }
  /** What happened, with its before and after values when they help. */
  action(entry: JournalEntry) {
    const lines = this.m.journal.lines as Record<string, string>;
    const count = Number(entry.detail.count ?? 0);
    const before = entry.detail.before, after = entry.detail.after;
    if (entry.kind === "sleeps") return this.plural(lines.sleeps_one, lines.sleeps_other, count);
    if (entry.kind === "devices_discovered") return this.plural(lines.devices_discovered_one, lines.devices_discovered_other, count);
    if (entry.kind === "identities_updated") {
      // A reading whose every change came from SNMP says so: the probe is the one source to check.
      const snmp = Array.isArray(entry.detail.sources) && entry.detail.sources.length > 0 && entry.detail.sources.every(source => source === "snmp");
      return snmp ? this.plural(lines.identities_snmp_one, lines.identities_snmp_other, count)
        : this.plural(lines.identities_updated_one, lines.identities_updated_other, count);
    }
    // A fault that ended because a setting changed did not end by an answer.
    if (entry.kind === "fault_resolved" && entry.detail.resolution === "setting_changed") return lines.fault_closed_setting;
    if (entry.kind === "alert_rule_removed" && entry.detail.scope === "network") return lines.alert_rule_removed_network;
    if (entry.kind === "setting_applied") {
      const statuses = this.m.statuses as Record<string, string>;
      const state = (raw: unknown) => statuses[String(raw)] ?? String(raw ?? "—");
      return lines.setting_applied + " · " + state(before) + " → " + state(after);
    }
    if (entry.kind === "entities_withdrawn" && Array.isArray(entry.detail.entities)) {
      const names = entry.detail.entities.map(role => (this.m.inventory as Record<string, string>)[String(role)] ?? String(role));
      return lines.entities_withdrawn + " · " + names.join(", ");
    }
    if ((entry.kind === "source_relinked" || entry.kind === "source_lost") && Array.isArray(entry.detail.fields)) {
      return lines[entry.kind] + " · " + sourceFieldNames(this.hass.language, entry.detail.fields).join(", ");
    }
    if (entry.kind === "ha_started") return this.plural(lines.ha_started_one, lines.ha_started_other, count);
    // A new radio of a known network: the network is its subject, the radio its new value.
    if (entry.kind === "infra_new_radio") return this.format(lines.infra_new_radio, {ssid: String(before ?? "")}) + (after ? " · " + String(after) : "");
    const label = lines[entry.kind] !== undefined ? this.format(lines[entry.kind], {count})
      : (this.m.changes.kinds as Record<string, string>)[entry.kind] ?? entry.kind;
    const value = (raw: unknown) => {
      if (raw === undefined || raw === null || raw === "") return "—";
      if (entry.kind === "band_changed" && typeof raw === "number") return raw.toLocaleString(this.hass.language) + " GHz";
      if (entry.kind === "medium_changed") return (this.m.link_options as Record<string, string>)[String(raw)] ?? String(raw);
      if (entry.kind === "tracking_changed") return (this.m.inventory as Record<string, string>)[String(raw)] ?? String(raw);
      return String(raw);
    };
    // A router reported many clients at once on the same value: the count, then that value;
    // the end of that report names the value its clients are no longer reported on.
    if (entry.kind === "clients_reassigned" || entry.kind === "clients_reassigned_ended")
      return label + " " + this.reported(String(entry.detail.field ?? ""), after);
    // A BSSID learned for a declared network: the network and its new address.
    if (entry.kind === "bssid_learned" && after) return label + " · " + String(after);
    if (["ip_changed", "identity_updated", "ap_changed", "band_changed", "medium_changed", "ap_named_changed", "equipment_moved", "tracking_changed"].includes(entry.kind)
        || entry.kind.startsWith("infra_")) {
      if (before !== undefined || after !== undefined) return label + " · " + value(before) + " → " + value(after);
    }
    if (typeof after === "string" && (entry.kind.startsWith("review_") || entry.kind.startsWith("recurring_") || entry.kind === "source_discovered"))
      return label + " · " + localDates(after, this.hass.language);
    if (entry.kind === "equipment_merged" && typeof before === "string" && before) return label + " · " + before;
    return label;
  }
  /** The value a router reports for many clients at once: a band, a medium or an access point. */
  private reported(field: string, value: unknown) {
    return field === "band" && typeof value === "number" ? value.toLocaleString(this.hass.language) + " GHz"
      : field === "medium" ? (this.m.link_options as Record<string, string>)[String(value)] ?? String(value ?? "—")
      : String(value ?? "—");
  }
  /** The settings behind a state, by what they are to the reader, each once. */
  private settingNames(fields: unknown[]) {
    const names = this.m.journal.settings;
    const kinds: Record<string, keyof typeof names> = {
      state_source: "presence_source", state_entity: "presence_source", kuma_mode: "presence_source",
      connectivity_max_age: "max_age", network_max_age: "max_age", sleepy: "intermittent", expected_checkin_interval: "intermittent",
      checkin_tolerance: "intermittent", router_tracker: "linked", inventory_tracker: "linked", device_id: "linked", strict: "strict",
      inventory_hidden: "tracking", tracking: "tracking"};
    return [...new Set(fields.map(field => kinds[String(field)]).filter(Boolean).map(kind => names[kind]))];
  }
  /** The label of a line whose event is still in progress now: a burst that has not ended. */
  inProgress(entry: JournalEntry, dayEnd: number) {
    return entry.kind === "clients_reassigned" && entry.detail.open && dayEnd * 1000 > Date.now() ? this.m.journal.details.burst_now : "";
  }
  /** Duration, scope and evidence of a line, on one quieter line. */
  details(entry: JournalEntry, dayEnd: number) {
    const d = this.m.journal.details, detail = entry.detail, parts: string[] = [];
    if (detail.severity === "critical") parts.push(d.critical);
    const total = Number(detail.count ?? 0);
    if (entry.kind === "clients_reassigned" && detail.open) {
      // Still in progress: how many clients remain, now or at the end of the day shown.
      parts.push(this.format(dayEnd * 1000 > Date.now() ? d.burst_open : d.burst_open_past,
        {remaining: Number(detail.remaining ?? 0), count: total}));
    }
    if (entry.kind === "clients_reassigned_ended") {
      const returned = Number(detail.returned ?? 0), moved = Number(detail.moved ?? 0);
      if (typeof detail.started === "number") parts.push(this.format(d.burst_lasted, {duration: journalDuration(entry.at - detail.started, this.hass.language)}));
      parts.push(this.plural(d.burst_clients_one, d.burst_clients_other, total));
      parts.push(this.format(detail.field === "access_point" ? d.burst_back_ap : d.burst_back, {returned, moved}));
      // Clients the router no longer reports, or removed since, left without a line.
      if (total - returned - moved > 0) parts.push(this.format(d.burst_gone, {count: total - returned - moved}));
    }
    if (entry.kind === "setting_applied" && Array.isArray(detail.setting)) {
      const names = this.settingNames(detail.setting);
      if (names.length) parts.push(this.format(d.setting, {names: names.join(", ")}));
    }
    if (detail.after_setting) parts.push(d.after_setting);
    if (entry.kind === "fault" && detail.resolution === "setting_changed") parts.push(d.closed_by_setting);
    if (typeof detail.duration === "number") parts.push(this.format(d.for, {duration: journalDuration(detail.duration, this.hass.language)}));
    else if (["fault", "offline", "unreachable", "sleeping", "maintenance", "internet_down", "internet_degraded"].includes(entry.kind)
             && dayEnd * 1000 > Date.now()) parts.push(d.ongoing);
    if (typeof detail.since === "number") parts.push(this.format(d.since, {when: this.moment(detail.since)}));
    if (Array.isArray(detail.affected) && detail.affected.length) parts.push(this.format(d.also, {names: detail.affected.join(", ")}));
    if (typeof detail.absence_alert === "number") parts.push(this.format(d.alert_sent, {time: this.time(detail.absence_alert)}));
    if (detail.long_absence) parts.push(d.long_absence);
    // A backbone address change says so, and whether its alert was sent.
    const flags = Array.isArray(detail.flags) ? detail.flags : [];
    if (flags.includes("backbone")) parts.push(d.backbone);
    if (flags.includes("alerted")) parts.push(d.address_alert_sent);
    if (typeof detail.first === "number" && typeof detail.last === "number" && detail.last > detail.first) {
      // A range within one day gives its two times; the last 24 hours of an equipment can
      // cross midnight, and the range then names its days, so that it never reads backwards.
      const day = (seconds: number) => new Date(seconds * 1000).toLocaleDateString("en", {timeZone: this.zone});
      const when = day(detail.first) === day(detail.last) ? (seconds: number) => this.time(seconds) : (seconds: number) => this.moment(seconds);
      parts.push(this.format(d.between, {first: when(detail.first), last: when(detail.last)}));
    }
    if (Array.isArray(detail.sources) && detail.sources.length) {
      const names = detail.sources.map(source => String(source)).map(source =>
        (this.m.source_labels as Record<string, string>)[source] ?? (this.hass.states?.[source]?.attributes?.friendly_name as string | undefined)
        ?? originLabel(this.m, this.hass, source));
      parts.push(this.format(d.by, {sources: names.join(", ")}));
    }
    return parts.join(" · ");
  }
  /** A line already open when the period starts. */
  context(item: JournalContextItem) {
    const j = this.m.journal;
    const subject = item.kind === "maintenance" && !item.node_id ? j.whole_network : item.name;
    if (item.kind === "clients_reassigned") {
      return {subject, text: this.format(j.context_burst, {count: item.count ?? 0, remaining: item.remaining ?? 0,
        value: this.reported(item.field ?? "", item.after), when: this.moment(item.since ?? 0)})};
    }
    const text = item.kind === "fault" ? this.format(j.context_fault, {when: this.moment(item.since ?? 0)})
      : item.kind === "switched_off" ? this.format(j.context_switched_off, {when: this.moment(item.since ?? 0)})
      : j.context_maintenance;
    const extra = item.kind === "fault" && item.affected?.length ? " · " + this.format(j.details.also, {names: item.affected.join(", ")}) : "";
    return {subject, text: text + extra};
  }
}

/**
 * One line of the Journal: its time, its subject (a link when it is an equipment), what
 * happened and its details. `subjectLink` builds the subject; null leaves it out, for the
 * lines of the record that is open.
 */
function journalLine(entry: JournalEntry, wording: JournalWording, dayEnd: number,
                     subjectLink: (subject: JournalSubject, label: string) => HTMLElement | null) {
  const li = document.createElement("li"), time = document.createElement("time");
  li.dataset.family = entry.family;
  li.dataset.kind = entry.kind;
  if (entry.node_id) li.dataset.node = entry.node_id;
  if (entry.routine) li.dataset.routine = "true";
  time.dateTime = new Date(entry.at * 1000).toISOString();
  time.textContent = wording.time(entry.at);
  li.append(time);
  const {label, link} = wording.subject(entry);
  const subject = link ? subjectLink(link, label) : (() => {
    const strong = document.createElement("strong");
    strong.textContent = label;
    return strong;
  })();
  if (subject) li.append(subject);
  const action = document.createElement("span");
  action.textContent = wording.action(entry);
  li.append(action);
  // The devices of one scan, or the equipment one reading identified, each a link to its own record.
  if ((entry.kind === "devices_discovered" || entry.kind === "identities_updated") && Array.isArray(entry.detail.items)) {
    const names = document.createElement("span");
    names.className = "journal-items";
    (entry.detail.items as {key?: string; name?: string; node_id?: string | null; before?: string; after?: string}[]).forEach((item, index) => {
      if (index) names.append(", ");
      const name = String(item.name ?? "");
      const link = subjectLink({node_id: item.node_id, key: item.key ?? item.node_id ?? undefined, name}, name);
      // An updated identity keeps what it was and what it became, read on the name.
      if (link && item.before && item.after) link.title = item.before + " → " + item.after;
      names.append(link ?? name);
    });
    li.append(names);
  }
  // Still in progress: said by a label of its own, before the count that follows.
  const open = wording.inProgress(entry, dayEnd);
  if (open) li.append(statusPill("degraded", open));
  const details = wording.details(entry, dayEnd);
  if (details) {
    const small = document.createElement("small");
    small.textContent = details;
    li.append(small);
  }
  return li;
}
