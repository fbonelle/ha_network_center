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
  quiet: {online_all_day: number; asleep?: number; supervised: number; internet: "available" | "unknown" | "not_available"} | null;
  malformed: number; partial: boolean; retention_start: number;
}
/** What a subject link opens: a configured record, or an inventory key for a record that never was one. */
interface JournalSubject {node_id?: string | null; key?: string; name: string}
/** What the Journal tab shows: one day, the last seven, or what changed between two days. */
type JournalMode = "day" | "week" | "compare";

/** The lines of a change an administrator made, marked apart from the observations. */
const journalActionKinds = new Set(["equipment_added", "equipment_removed", "equipment_moved", "tracking_changed", "equipment_merged", "mac_replaced",
  "topology_imported", "switched_off", "switched_off_withdrawn", "maintenance", "settings_changed", "discovery_run",
  "interrogation_requested", "review_confirmed", "review_rejected", "review_cleared"]);

/** The Configuration section each setting belongs to: a save of one section is named after it. */
const journalSettingGroups: Record<string, "supervision" | "alerts" | "discovery" | "sources" | "agents" | "display"> = {
  supervision_enabled: "supervision", automatic_discovery: "discovery", discovery_events: "discovery", discovery_notifications: "alerts",
  address_sweep: "sources", reverse_dns: "sources", probe_mdns: "sources", probe_netbios: "sources", probe_snmp: "sources",
  failure_grace_seconds: "supervision", connectivity_max_age_default: "supervision", incident_retention_days: "supervision",
  incident_history_limit: "supervision", stale_fault_days: "supervision", address_sweep_minutes: "sources",
  probe_interval_hours: "sources", probe_start_hour: "sources", alert_rules: "alerts",
  alert_targets: "alerts", alert_quiet_start: "alerts", alert_quiet_end: "alerts", outage_alert: "alerts",
  outage_alert_minutes: "alerts", internet_alert: "alerts", internet_alert_minutes: "alerts",
  week_report: "alerts", week_report_day: "alerts", week_report_hour: "alerts",
  backbone_ip_alert: "alerts", backbone_ip_alert_target: "alerts", discovery_notify_targets: "alerts",
  inventory_virtual_neighbors: "discovery", disabled_network_sources: "sources", channel_analysis_hourly: "agents", wan_connectivity_entity: "sources",
  wan_download_entity: "sources", wan_upload_entity: "sources", wan_latency_entity: "sources", wan_connectivity_max_age: "sources",
  wan_metrics_max_age: "sources", wan_line_entities: "sources", observer_node_id: "supervision", show_sidebar_panel: "display",
  status_animations: "display", appearance: "display"};
/** Settings kept in seconds, and in days, written as durations. */
const journalSecondSettings = ["failure_grace_seconds", "connectivity_max_age_default", "wan_connectivity_max_age", "wan_metrics_max_age"];
const journalDaySettings = ["incident_retention_days", "stale_fault_days"];
/** One setting a save changed, as the backend tells it (`settings_changed`). */
interface JournalSettingChange {key: string; before: unknown; after: unknown; subject?: string}
/** The radio a Wi-Fi listener follows is told listener by listener: this prefix, then the listener. */
const journalListenerRadio = "listener_radio.";
/** What each Wi-Fi band is for is told band by band: this prefix, then the band. */
const journalWifiMode = "wifi_modes.";
// What one agent is asked: this, the agent, then a function, "followed", "name" or a setting. A line written by
// 2026.12.3.18 lists the functions of an agent together instead, and how many equipment it follows.
const journalAgentSettings = "agent.", journalAgentFunctions = "agent_functions.", journalAgentFollowed = "agent_followed.";

/** Journal families, in the order of their summary tiles. */
const journalFamilies = ["faults", "availability", "internet", "interventions", "wifi", "discovery", "trends", "system"] as const;

/** A duration in its two largest units, in the reader's language: "2 h 5 min", "3 d 4 h", "40 s" (see ``durationText``). */
function journalDuration(seconds: number, language: string) {
  return durationText(language, seconds);
}

/** Calendar dates written by the backend as YYYY-MM-DD, shown as day and month in the reader's language. */
function localDates(text: string, language: string) {
  return text.replace(/\b(\d{4})-(\d{2})-(\d{2})\b/g, (_, year, month, day) =>
    new Date(Number(year), Number(month) - 1, Number(day), 12).toLocaleDateString(language, {day: "numeric", month: "numeric"}));
}

/** What the lines of a day name as a source: the integrations among them are named before the lines are written. */
function journalOrigins(hass: TopologyHass, entries: JournalEntry[]): string[] {
  const texts = (value: unknown) => Array.isArray(value) ? value.map(raw => evidenceKey(hass, String(raw))) : [];
  return entries.flatMap(({detail}) => [...texts(detail.sources),
    ...(Array.isArray(detail.settings) ? detail.settings as {key?: string; before?: unknown; after?: unknown}[] : [])
      .filter(setting => setting.key === "disabled_network_sources").flatMap(setting => [...texts(setting.before), ...texts(setting.after)])]);
}

/**
 * A radio that kept changing channel without holding one, in the words of the Journal and of the
 * week: how many times it changed, and the channels it went through.
 */
function unsettledRadioText(m: TopologyMessages, language: string, radio: {count?: unknown; band_ghz?: unknown; index?: unknown; channels?: unknown}) {
  const lines = m.journal.lines, count = typeof radio.count === "number" ? radio.count : 0;
  // In the order a reader looks for them, whatever the one the radio took them in.
  const channels = (Array.isArray(radio.channels) ? radio.channels : []).filter((raw): raw is number => typeof raw === "number")
    .sort((a, b) => a - b).map(raw => raw.toLocaleString(language));
  const text = fillText(pluralText(pluralForms(lines, "radio_unsettled"), language, count), {count: count.toLocaleString(language),
    radio: typeof radio.band_ghz === "number" ? radioBandName(language, radio.band_ghz, typeof radio.index === "number" ? radio.index : undefined) : ""});
  return channels.length ? text + " (" + fillText(lines.radio_unsettled_channels, {channels: listText(language, channels)}) + ")" : text;
}

/** MAC addresses recorded one after the other, written as everywhere else; any other text as it is. */
function recordedAddresses(raw: unknown) {
  return String(raw).split(", ").map(listedName).join(", ");
}

class JournalWording {
  constructor(private m: TopologyMessages, private hass: TopologyHass, private zone: string | undefined) {}
  time(seconds: number) {
    return new Date(seconds * 1000).toLocaleTimeString(this.hass.language, timeOptions({timeZone: this.zone, hour: "2-digit", minute: "2-digit"}));
  }
  // The panel's way to write a moment (formatTopologyMoment), in the Home Assistant time zone:
  // the day and month with the time, the year only when it is not the current one.
  moment(seconds: number) {
    const at = new Date(seconds * 1000);
    const year = (date: Date) => date.toLocaleDateString("en", {timeZone: this.zone, year: "numeric"});
    const options: Intl.DateTimeFormatOptions = year(at) === year(new Date())
      ? {timeZone: this.zone, day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"}
      : {timeZone: this.zone, dateStyle: "medium", timeStyle: "short"};
    return at.toLocaleString(this.hass.language, timeOptions(options));
  }
  private format(text: string, values: Record<string, string | number>) {
    return formatTopologyMessage(text, this.hass.language, values);
  }
  private plural(forms: PluralForms, count: number) {
    return this.format(pluralText(forms, this.hass.language, count), {count});
  }
  /** A text whose words agree with one of its numbers (`by`), which need not be its `{count}`. */
  private agreed(forms: PluralForms, by: number, values: Record<string, string | number>) {
    return this.format(pluralText(forms, this.hass.language, by), values);
  }
  /** The subject of a line: an equipment, or the Internet access, the whole network or Home Assistant. */
  subject(entry: JournalEntry): {label: string; link?: JournalSubject} {
    const j = this.m.journal;
    if (["recurring_latency", "recurring_wan", "internet_down", "internet_degraded", "internet_back"].includes(entry.kind)) return {label: j.internet};
    if (["recurring_lan", "recurring_degraded"].includes(entry.kind)) return {label: this.m.local_network};
    if (entry.kind === "ha_started") return {label: j.home_assistant};
    // An information source is no equipment: its name opens nothing.
    if (entry.kind === "source_failed" || entry.kind === "source_recovered") {
      const key = Array.isArray(entry.detail.sources) ? String(entry.detail.sources[0] ?? "") : "";
      return {label: formatTopologyMessage(this.m.source_map.watch_title, this.hass.language, {name: networkSourceName(this.m, this.hass, {key, name: entry.name})})};
    }
    // The System lines of the settings and of the discovery mechanisms have no equipment for subject.
    if (entry.kind === "settings_changed") return {label: Number(entry.detail.count ?? 0) > 1 ? j.system.settings_saved : j.system.setting_changed};
    if (entry.kind === "discovery_run") return {label: j.system.manual_run};
    if (entry.kind === "interrogation_requested") return {label: j.system.manual_interrogation};
    if (entry.kind === "discovery_failed") {
      const mechanism = entry.detail.mechanism === "addresses" ? "addresses" : entry.detail.automatic ? "discovery_auto" : "discovery";
      return {label: j.system.failed[mechanism]};
    }
    if (entry.kind === "runs") return {label: (j.system.mechanisms as Record<string, string>)[String(entry.detail.mechanism)] ?? String(entry.detail.mechanism)};
    if (entry.kind === "topology_imported") return {label: j.whole_network};
    // The devices one scan discovered together: the scan is the subject, each device follows as a link.
    if (entry.kind === "devices_discovered") return {label: j.discovery_scan};
    // The identities one reading updated together: the reading is the subject, each equipment follows as a link.
    if (entry.kind === "identities_updated" || entry.kind === "announced_names_changed") return {label: j.identity_reading};
    // A rule removed with its record: the record is gone, and has no name left to show.
    if (entry.kind === "alert_rule_removed" && !entry.name) return {label: j.removed_equipment};
    if (!entry.node_id && ["maintenance", "maintenance_ended"].includes(entry.kind)) return {label: j.whole_network};
    const key = typeof entry.detail.key === "string" ? entry.detail.key : undefined;
    return {label: listedName(entry.name), link: {node_id: entry.node_id, key: key ?? entry.node_id ?? undefined, name: entry.name}};
  }
  /** What happened, with its before and after values when they help. */
  action(entry: JournalEntry) {
    const lines = this.m.journal.lines as Record<string, string>;
    const count = Number(entry.detail.count ?? 0);
    const before = entry.detail.before, after = entry.detail.after;
    if (entry.kind === "sleeps") return this.plural(pluralForms(this.m.journal.lines, "sleeps"), count);
    if (entry.kind === "devices_discovered") return this.plural(pluralForms(this.m.journal.lines, "devices_discovered"), count);
    if (entry.kind === "announced_names_changed")
      return this.plural(pluralForms(this.m.journal.lines, "announced_names_changed"), count);
    if (entry.kind === "identities_updated") {
      // A reading whose every change came from SNMP says so: the probe is the one source to check.
      const snmp = Array.isArray(entry.detail.sources) && entry.detail.sources.length > 0 && entry.detail.sources.every(source => source === "snmp");
      return snmp ? this.plural(pluralForms(this.m.journal.lines, "identities_snmp"), count)
        : this.plural(pluralForms(this.m.journal.lines, "identities_updated"), count);
    }
    // A fault that is over is told as past; one that did not end by an answer says what ended it.
    if (entry.kind === "fault" && typeof entry.detail.duration === "number") return lines.unanswered;
    if (entry.kind === "fault_resolved" && entry.detail.resolution === "setting_changed") return lines.fault_closed_setting;
    if (entry.kind === "fault_resolved" && this.closing(entry)) return lines.fault_closed + " · " + this.closing(entry);
    // A phone that follows its owner through the house: one line that holds its moves.
    if (entry.kind === "roams") return this.plural(pluralForms(this.m.journal.lines, "roams"), count);
    if (entry.kind === "alert_rule_removed" && entry.detail.scope === "network") return lines.alert_rule_removed_network;
    // An equipment that took a new address, or only gave up a former one.
    if (entry.kind === "mac_replaced") return after
      ? this.m.known.journal_taken + " · " + [before, after].filter(Boolean).map(recordedAddresses).join(" → ")
      : this.m.known.journal_dropped + " · " + recordedAddresses(before ?? "");
    // The access point a router names: a record took that name or address, by itself or by an answer, or gave it up.
    if (entry.kind === "access_point_identified") {
      const words = this.m.unknown_ap, name = listedName(String(after ?? before ?? ""));
      const told = this.format(!after ? words.journal_given_up : entry.detail.by === "mac" ? words.journal_learned : words.journal_taken, {name});
      return after && count ? told + " · " + formatTopologyMessage(pluralText(pluralForms(words, "journal_clients"), this.hass.language, count),
        this.hass.language, {count}) : told;
    }
    if (entry.kind === "setting_applied") {
      const statuses = this.m.statuses as Record<string, string>;
      const state = (raw: unknown) => statuses[String(raw)] ?? String(raw ?? "—");
      return lines.setting_applied + " · " + state(before) + " → " + state(after);
    }
    if (entry.kind === "entities_withdrawn" && Array.isArray(entry.detail.entities)) {
      const names = entry.detail.entities.map(role => (this.m.inventory as Record<string, string>)[String(role)] ?? String(role));
      return this.agreed(pluralForms(this.m.journal.lines, "entities_withdrawn"), names.length, {names: listText(this.hass.language, names)});
    }
    if ((entry.kind === "source_relinked" || entry.kind === "source_lost") && Array.isArray(entry.detail.fields)) {
      return lines[entry.kind] + " · " + sourceFieldNames(this.hass.language, entry.detail.fields).join(", ");
    }
    if (entry.kind === "source_failed") {
      const failing = Number(entry.detail.failing ?? 0), total = Number(entry.detail.total ?? 0), over = typeof entry.detail.duration === "number";
      return failing && failing < total
        ? this.agreed(pluralForms(this.m.source_map, over ? "journal_partial_past" : "journal_partial"), failing, {count: failing, total})
        : over ? lines.unanswered : lines.fault;
    }
    if (entry.kind === "source_recovered") return lines.fault_resolved;
    if (entry.kind === "ha_started") return this.plural(pluralForms(this.m.journal.lines, "ha_started"), count);
    const system = this.m.journal.system;
    if (entry.kind === "settings_changed") {
      const changes = this.settingChanges(entry);
      if (changes.length === 1) return this.settingChange(changes[0]);
      // A save of one Configuration section is named after it; a save across sections counts its settings.
      const groups = new Set(changes.map(change => change.key.startsWith("thresholds.") ? "thresholds"
        : [journalListenerRadio, journalAgentSettings, journalAgentFunctions, journalAgentFollowed].some(start => change.key.startsWith(start)) ? "agents" : journalSettingGroups[change.key] ?? "other"));
      const group = groups.size === 1 ? (this.m.settings.sections as Record<string, string>)[[...groups][0]] : undefined;
      return group ?? this.plural(pluralForms(system, "settings"), changes.length);
    }
    if (entry.kind === "discovery_run") {
      const found = Number(entry.detail.found ?? 0);
      return this.plural(pluralForms(system, "read"), count) + ", " + this.plural(pluralForms(system, "new"), found);
    }
    if (entry.kind === "discovery_failed") return (system.stages as Record<string, string>)[String(entry.detail.stage)] ?? system.stages.other;
    if (entry.kind === "interrogation_requested") {
      // What asked: the probes turned on, then reverse DNS, by the names Configuration gives them.
      const probes = Array.isArray(entry.detail.probes) ? entry.detail.probes.map(String) : [];
      return probes.map(probe => probe === "reverse_dns" ? system.mechanisms.reverse_dns
        : (this.m.source_labels as Record<string, string>)[probe] ?? probe).join(", ");
    }
    if (entry.kind === "runs") {
      const counts = (entry.detail.counts ?? {}) as Record<string, number>, runs = Number(counts.runs ?? 0), failed = Number(counts.failed ?? 0);
      // The probes and reverse DNS count only the readings in which they asked something.
      const asked = entry.detail.mechanism === "probes" || entry.detail.mechanism === "reverse_dns";
      const parts = runs ? [asked ? this.plural(pluralForms(system, "asked"), runs) : this.plural(pluralForms(system, "runs"), runs)] : [];
      if (failed) parts.push(this.plural(pluralForms(system, "failures"), failed));
      return parts.join(", ");
    }
    // What a declared radio announces, as the Wi-Fi listeners hear it: another channel, or another
    // protection of a network. The equipment that changed with the subject are named after it.
    if (entry.kind === "radio_channel_changed" || entry.kind === "network_security_changed") {
      const language = this.hass.language, detail = entry.detail;
      const others = Array.isArray(detail.others) ? detail.others.map(String) : [];
      const band = typeof detail.band_ghz === "number" ? detail.band_ghz : undefined;
      const channel = (raw: unknown) => typeof raw === "number" ? raw.toLocaleString(language) : "—";
      const securities = this.m.radios.securities as Record<string, string>;
      const protection = (raw: unknown) => typeof raw === "string" && raw ? raw.split("+").map(way => securities[way] ?? way).join(" / ") : "—";
      const text = entry.kind === "radio_channel_changed"
        ? this.format(others.length ? lines.radio_channel_other : lines.radio_channel_one, {
          radio: band == null ? "" : radioBandName(language, band, typeof detail.index === "number" ? detail.index : undefined),
          band: band == null ? "" : bandText(language, band), before: channel(before), after: channel(after)})
        : this.format(lines.network_security, {ssid: String(detail.ssid ?? ""), before: protection(before), after: protection(after)});
      return others.length ? text + " (" + this.format(lines.also_on, {names: listText(language, others)}) + ")" : text;
    }
    // An access point that goes on by Wi-Fi, then the end of it with how long it lasted.
    if (entry.kind === "uplink_lost") return this.m.uplink.journal_lost;
    if (entry.kind === "uplink_restored") return this.format(this.m.uplink.journal_restored,
      {duration: journalDuration(entry.at - Number(entry.detail.since ?? entry.at), this.hass.language)});
    // A radio that kept changing channel without holding one: one line for its day, with how many times
    // it changed and the channels it went through.
    if (entry.kind === "radio_channel_unstable") return unsettledRadioText(this.m, this.hass.language, entry.detail);
    // A new radio of a known network: the network is its subject, the radio its new value.
    if (entry.kind === "infra_new_radio") return this.format(lines.infra_new_radio, {ssid: String(before ?? "")}) + (after ? " · " + listedName(String(after)) : "");
    // An import counts what it changed ("+3 ~8 -1", as it is recorded): what it left alone is not told.
    if (entry.kind === "topology_imported") {
      const counted = /^\+(\d+) ~(\d+) -(\d+)$/.exec(String(after ?? "")), week = this.m.week;
      const told = ([week.added, lines.import_updated, week.removed] as const)
        .flatMap((text, index) => Number(counted?.[index + 1] ?? 0) ? [this.format(text, {count: Number(counted![index + 1])})] : []);
      return [lines.topology_imported, told.join(", ")].filter(Boolean).join(" · ");
    }
    // A router reported many clients at once on the same value: the count, then that value.
    if (entry.kind === "clients_reassigned") return this.burst(count, String(entry.detail.field ?? ""), after);
    // Whether the router names it or its address tells it, an access point is one: the source says who tells.
    const label = lines[entry.kind] !== undefined ? this.format(lines[entry.kind], {count})
      : (this.m.changes.kinds as Record<string, string>)[entry.kind === "ap_named_changed" ? "ap_changed" : entry.kind] ?? entry.kind;
    const value = (raw: unknown) => {
      if (raw === undefined || raw === null || raw === "") return "—";
      if (entry.kind === "band_changed" && typeof raw === "number") return raw.toLocaleString(this.hass.language) + " GHz";
      if (entry.kind === "medium_changed") return (this.m.link_options as Record<string, string>)[String(raw)] ?? String(raw);
      if (entry.kind === "tracking_changed") return (this.m.inventory as Record<string, string>)[String(raw)] ?? String(raw);
      return listedName(String(raw));
    };
    // The end of a burst names the value its clients are no longer reported on.
    if (entry.kind === "clients_reassigned_ended") return label + " " + this.reported(String(entry.detail.field ?? ""), after);
    // A BSSID learned for a declared network: the network, as it is written, and its new address.
    if (entry.kind === "bssid_learned" && after) return label + " · " + String(after).replace(/(?:[0-9a-f]{2}:){5}[0-9a-f]{2}$/i, macLabel);
    if (["ip_changed", "identity_updated", "announced_name_changed", "ap_changed", "band_changed", "medium_changed", "ap_named_changed", "equipment_moved", "tracking_changed"].includes(entry.kind)
        || entry.kind.startsWith("infra_")) {
      if (before !== undefined || after !== undefined) return label + " · " + value(before) + " → " + value(after);
    }
    if (typeof after === "string" && (entry.kind.startsWith("review_") || entry.kind.startsWith("recurring_") || entry.kind === "source_discovered"))
      return label + " · " + listedName(localDates(after, this.hass.language));
    // A removal says what became of the devices declared below it.
    if (entry.kind === "equipment_removed" && count && entry.detail.branch) {
      const words = this.m.removal, form = entry.detail.branch === "remove" ? "log_removed" : after ? "log_attached" : "log_loose";
      return label + " · " + formatTopologyMessage(pluralText(pluralForms(words, form), this.hass.language, count), this.hass.language,
        {count, name: String(after ?? "")});
    }
    if (entry.kind === "equipment_merged" && typeof before === "string" && before) return label + " · " + listedName(before);
    return label;
  }
  /** What ended a fault when nothing answered again: a maintenance, a failure upstream, a removal; empty otherwise. */
  private closing(entry: JournalEntry) {
    const reason = String(entry.detail.resolution ?? "");
    return ["", "reachable", "setting_changed"].includes(reason) ? "" : (this.m.resolutions as Record<string, string>)[reason] ?? "";
  }
  /** The clients a router reports at once on one value. */
  private burst(count: number, field: string, value: unknown) {
    return this.plural(pluralForms(this.m.journal.lines, "clients_reassigned"), count) + " " + this.reported(field, value);
  }
  /** The settings one save changed, in the order the backend lists them. */
  private settingChanges(entry: JournalEntry): JournalSettingChange[] {
    return Array.isArray(entry.detail.settings)
      ? (entry.detail.settings as JournalSettingChange[]).filter(change => change && typeof change.key === "string") : [];
  }
  /**
   * What joined a list and what left it. A list recorded in part (it counts the items it leaves
   * out) or whose items are the same cannot be told that way: nothing is answered.
   */
  private listChange(change: JournalSettingChange): {added: string[]; removed: string[]} | undefined {
    const items = (raw: unknown) => raw === null || raw === undefined ? [] : Array.isArray(raw) ? raw.map(String) : undefined;
    const before = items(change.before), after = items(change.after);
    if (!before || !after || !(before.length + after.length) || [...before, ...after].some(item => /^\+\d+$/.test(item))) return undefined;
    const named = (list: string[], other: string[]) => list.filter(item => !other.includes(item)).map(item => this.settingItem(change.key, item));
    const added = named(after, before), removed = named(before, after);
    return added.length || removed.length ? {added, removed} : undefined;
  }
  /** One changed setting: its name as Configuration shows it, then its value before and after, or what a list gained and lost. */
  private settingChange(change: JournalSettingChange) {
    const list = this.listChange(change), words = this.m.journal.system;
    // The sources turned off are kept as a list: each reads as the switch it is in Configuration.
    if (list && change.key === "disabled_network_sources") {
      const turned = (names: string[], before: string, after: string) => names.map(name =>
        this.format(words.change, {name: this.format(this.m.source_map.watch_title, {name}), before, after}));
      return [...turned(list.added, words.on, words.off), ...turned(list.removed, words.off, words.on)].join(" · ");
    }
    const system = this.m.journal.system, threshold = change.key.startsWith("thresholds.") ? change.key.slice(11) : "";
    // The radio a listener follows is named with its listener.
    const name = threshold ? (this.m.thresholds.fields as Record<string, string>)[threshold] ?? threshold
      : change.key.startsWith(journalWifiMode) ? this.format(system.names.wifi_mode, {band: bandText(this.hass.language, Number(change.key.slice(journalWifiMode.length)))})
      : change.key.startsWith(journalListenerRadio) ? [system.names.listener_radio, change.subject].filter(Boolean).join(" · ")
      // What an agent is asked is named with that agent.
      : change.key.startsWith(journalAgentSettings) ? [this.agentSettingName(change.key), change.subject].filter(Boolean).join(" · ")
      : change.key.startsWith(journalAgentFunctions) ? [system.names.agent_functions, change.subject].filter(Boolean).join(" · ")
      : change.key.startsWith(journalAgentFollowed) ? [system.names.agent_followed, change.subject].filter(Boolean).join(" · ")
      : ({...this.m.network_controls, ...this.m.supervision_fields, ...system.names} as Record<string, string>)[change.key] ?? change.key;
    if (list) return [name, ...([[system.list_added, list.added], [system.list_removed, list.removed]] as const)
      .flatMap(([text, items]) => items.length ? [this.format(text, {items: items.join(", ")})] : [])].join(" · ");
    return this.format(system.change, {name, before: this.settingValue(change.key, change.before), after: this.settingValue(change.key, change.after)});
  }
  /** What is set in an agent, as its card and its windows name it. */
  private agentSettingName(key: string) {
    const words = this.m.agents, kind = key.slice(key.lastIndexOf(".") + 1);
    return ({...words.functions, followed: this.m.journal.system.names.agent_followed, name: words.name_label, log_level: words.log_label, sweep_every: words.functions.sweep,
      ping_every: words.ping_label, wifi_dwell_ms: words.dwell_label, wifi_away_after: words.away_label} as Record<string, string>)[kind] ?? kind;
  }
  /** A setting's value in the reader's words: on or off, a duration, a threshold with its unit, entity names. */
  private settingValue(key: string, raw: unknown): string {
    const system = this.m.journal.system, language = this.hass.language;
    if (key.startsWith(journalListenerRadio)) {
      // A radio as the list names it; without one the listener shares its time between them all.
      const radio = raw && typeof raw === "object" ? raw as {name?: unknown; band_ghz?: unknown; index?: unknown} : undefined;
      return radio && typeof radio.band_ghz === "number"
        ? radioName(language, String(radio.name ?? ""), radio.band_ghz, typeof radio.index === "number" ? radio.index : undefined)
        : this.m.listeners.follow_auto_value;
    }
    // A threshold back to its default is no longer stored, nor what an agent takes back as its own; any other absent value is none.
    if (raw === null || raw === undefined || raw === "") return key.startsWith("thresholds.") || key.startsWith(journalAgentSettings) ? system.default : system.none;
    if (key.startsWith(journalAgentSettings) && typeof raw !== "boolean") {
      const kind = key.slice(key.lastIndexOf(".") + 1);
      return kind in agentSettingChoices ? agentSettingText(this.m, language, kind as AgentSetting, raw as string | number)
        : typeof raw === "number" ? raw.toLocaleString(language) : String(raw);
    }
    if (typeof raw === "boolean") return raw ? system.on : system.off;
    if (Array.isArray(raw)) return raw.length ? raw.map(item => this.settingItem(key, String(item))).join(", ") : system.none;
    if (typeof raw === "object") return this.plural(pluralForms(system, "rules"), Number((raw as {count?: unknown}).count ?? 0));
    if (typeof raw === "number") {
      if (key.startsWith("thresholds.")) {
        const unit = thresholdGroups.flatMap(group => group.fields).find(([field]) => field === key.slice(11))?.[1];
        const text = (this.m.thresholds.units as Record<string, string>)[unit ?? ""];
        return (unit === "dbm" ? dbmText(language, raw) : raw.toLocaleString(language)) + (text ? " " + text : "");
      }
      if (journalSecondSettings.includes(key)) return this.exactDuration(raw);
      if (key === "address_sweep_minutes" || key === "outage_alert_minutes" || key === "internet_alert_minutes") return this.exactDuration(raw * 60);
      if (key === "probe_interval_hours") return this.exactDuration(raw * 3600);
      // The day of the weekly summary, Monday being 0: 1 January 2024 was one.
      if (key === "week_report_day") return new Date(Date.UTC(2024, 0, 1 + raw, 12)).toLocaleDateString(language, {weekday: "long", timeZone: "UTC"});
      // The hour a cycle opens at, or a summary leaves at, in the reader's notation.
      if (key === "probe_start_hour" || key === "week_report_hour") return new Date(2026, 0, 1, raw).toLocaleTimeString(language, timeOptions({hour: "2-digit", minute: "2-digit"}));
      if (journalDaySettings.includes(key)) return periodText(language, raw, "day");
      return raw.toLocaleString(language);
    }
    if (key.startsWith(journalWifiMode)) return raw === "compatibility" || raw === "performance" ? this.m.wifi_advice[raw] : String(raw);
    if (key === "appearance") return (system.appearances as Record<string, string>)[String(raw)] ?? String(raw);
    return this.settingItem(key, String(raw));
  }
  /** A duration typed in a setting, written exactly: 90 s reads "1 min 30 s", never rounded. */
  private exactDuration(seconds: number) {
    return durationText(this.hass.language, seconds, {exact: true});
  }
  /** One item of a setting: an entity by its name, a network source by its label, a count of the items left out. */
  private settingItem(key: string, item: string) {
    if (/^\+\d+$/.test(item)) return item;
    if (key === "disabled_network_sources") return originLabel(this.m, this.hass, item);
    if (key.startsWith(journalAgentFunctions)) return (this.m.agents.functions as Record<string, string>)[item] ?? item;
    return (this.hass.states?.[item]?.attributes?.friendly_name as string | undefined) ?? item;
  }
  /** The mark of a change an administrator made: its short word, or what it means. */
  actionTag(long = false) {
    return long ? this.m.journal.action_tag_label : this.m.journal.action_tag;
  }
  /** The time column of a line: the day for the counters of the automatic passes, else the time. */
  timeLabel(entry: JournalEntry) {
    return entry.kind === "runs" ? this.m.journal.system.day : this.time(entry.at);
  }
  /** The value a router reports for many clients at once: a band, a medium or an access point. */
  private reported(field: string, value: unknown) {
    // Where a router reports a group of clients: on a band, as a kind of link, or under an access point.
    const j = this.m.journal;
    if (field === "medium" && (value === "wired" || value === "wifi")) return value === "wired" ? j.burst_wired : j.burst_wifi;
    const named = field === "band" && typeof value === "number" ? value.toLocaleString(this.hass.language) + " GHz"
      : field === "medium" ? (this.m.link_options as Record<string, string>)[String(value)] ?? String(value ?? "—")
      : String(value ?? "—");
    return this.format(field === "access_point" ? j.burst_under : j.burst_on, {value: named});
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
  /** What unfolds the changes a line holds, for the equipment it names. */
  unfold(entry: JournalEntry) {
    return {text: this.m.source_map.open, label: this.m.source_map.open + " · " + listedName(entry.name)};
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
      const remaining = Number(detail.remaining ?? 0), now = dayEnd * 1000 > Date.now();
      parts.push(this.agreed(pluralForms(d, now ? "burst_open" : "burst_open_past"),
        remaining, {remaining, count: total}));
    }
    if (entry.kind === "clients_reassigned_ended") {
      const returned = Number(detail.returned ?? 0), moved = Number(detail.moved ?? 0);
      if (typeof detail.started === "number") parts.push(this.format(d.burst_lasted, {duration: journalDuration(entry.at - detail.started, this.hass.language)}));
      parts.push(this.plural(pluralForms(d, "burst_clients"), total));
      if (returned) parts.push(this.format(d.burst_returned, {count: returned}));
      if (moved) parts.push(this.format(detail.field === "access_point" ? d.burst_moved_ap : d.burst_moved, {count: moved}));
      // Clients the router no longer reports, or removed since, left without a line.
      if (total - returned - moved > 0) parts.push(this.plural(pluralForms(d, "burst_gone"), total - returned - moved));
    }
    const system = this.m.journal.system;
    if (entry.kind === "settings_changed") {
      // A save of several settings lists each of them; one setting is already said in full.
      const changes = this.settingChanges(entry);
      if (changes.length > 1) parts.push(...changes.map(change => this.settingChange(change)));
      const origin = Array.isArray(detail.sources) ? String(detail.sources[0] ?? "") : "";
      const said = (system.origins as Record<string, string>)[origin];
      if (said) parts.push(said);
    }
    if (entry.kind === "discovery_failed" && detail.automatic) parts.push(detail.mechanism === "addresses" ? system.retry_addresses : system.retry);
    if (entry.kind === "runs") parts.push(...this.runDetails(entry));
    if (entry.kind === "setting_applied" && Array.isArray(detail.setting)) {
      const names = this.settingNames(detail.setting);
      if (names.length) parts.push(this.format(d.setting, {names: names.join(", ")}));
    }
    if (detail.after_setting) parts.push(d.after_setting);
    if (entry.kind === "fault" && detail.resolution === "setting_changed") parts.push(d.closed_by_setting);
    if (entry.kind === "fault" && this.closing(entry)) parts.push(this.closing(entry));
    // What answers again says how long it did not; anything else, how long it lasted or that it still does.
    const lasted = typeof detail.duration === "number" ? detail.duration
      : entry.kind === "source_recovered" && typeof detail.since === "number" ? entry.at - detail.since : undefined;
    const back = entry.kind === "source_recovered" || (entry.kind === "fault_resolved" && !this.closing(entry) && detail.resolution !== "setting_changed");
    if (lasted !== undefined) parts.push(this.format(back ? d.after : d.for, {duration: journalDuration(lasted, this.hass.language)}));
    else if (["fault", "offline", "unreachable", "sleeping", "maintenance", "internet_down", "internet_degraded"].includes(entry.kind)
             && dayEnd * 1000 > Date.now()) parts.push(d.ongoing);
    if (typeof detail.since === "number" && entry.kind !== "uplink_restored") parts.push(this.format(d.since, {when: this.moment(detail.since)}));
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
    if (Array.isArray(detail.sources) && detail.sources.length && !["settings_changed", "source_failed", "source_recovered"].includes(entry.kind)) {
      // What an administrator did says from where, as a saved setting does; what was observed names who says it.
      const only = detail.sources.length === 1 ? String(detail.sources[0]) : "";
      const said = (system.origins as Record<string, string>)[only === "manual" ? "panel" : only];
      const names = [...new Set(detail.sources.map(source => evidenceLabel(this.m, this.hass, String(source))))];
      parts.push(said ?? this.agreed(pluralForms(d, "by"), names.length, {sources: names.join(", ")}));
    }
    return parts.join(" · ");
  }
  /** What the automatic passes of one mechanism found over the day. */
  private runDetails(entry: JournalEntry) {
    const system = this.m.journal.system, counts = (entry.detail.counts ?? {}) as Record<string, number>, parts: string[] = [];
    const n = (name: string) => Number(counts[name] ?? 0);
    if (entry.detail.mechanism === "discovery") {
      parts.push(n("new") ? this.plural(pluralForms(system, "found"), n("new")) : system.found_none);
      parts.push(this.format(system.last_run, {time: this.time(entry.at)}));
    }
    if (entry.detail.mechanism === "addresses") {
      if (counts.sweep_addresses !== undefined) parts.push(this.format(system.sweep, {addresses: n("sweep_addresses"), answered: n("sweep_answered")}));
      if (n("replaced")) parts.push(this.plural(pluralForms(system, "replaced"), n("replaced")));
    }
    if (entry.detail.mechanism === "probes") {
      for (const [probe, label] of [["mdns", "mDNS"], ["netbios", "NetBIOS"], ["snmp", "SNMP"]] as const) {
        if (counts[probe + "_asked"] !== undefined) parts.push(this.format(system.probe, {probe: label,
          questions: this.plural(pluralForms(system, "questions"), n(probe + "_asked")), answers: this.plural(pluralForms(system, "answers"), n(probe + "_answered"))}));
      }
    }
    if (entry.detail.mechanism === "reverse_dns" && n("asked")) {
      parts.push(this.plural(pluralForms(system, "questions"), n("asked")) + ", " + this.plural(pluralForms(system, "names_got"), n("named")));
    }
    return parts;
  }
  /** A line already open when the period starts. */
  context(item: JournalContextItem) {
    const j = this.m.journal;
    const subject = item.kind === "maintenance" && !item.node_id ? j.whole_network : listedName(item.name);
    if (item.kind === "clients_reassigned") {
      const remaining = item.remaining ?? 0, count = item.count ?? 0;
      return {subject, text: [this.burst(count, item.field ?? "", item.after), this.format(j.details.since, {when: this.moment(item.since ?? 0)}),
        this.agreed(pluralForms(j.details, "burst_open"), remaining, {remaining, count})].join(" · ")};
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
  time.textContent = wording.timeLabel(entry);
  li.append(time);
  const {label, link} = wording.subject(entry);
  const subject = link ? subjectLink(link, label) : (() => {
    const strong = document.createElement("strong");
    strong.textContent = label;
    return strong;
  })();
  // What an administrator did, apart from what was observed: the mark follows the subject on its line.
  if (journalActionKinds.has(entry.kind) || (entry.kind === "access_point_identified" && entry.detail.by !== "mac")) {
    const tag = document.createElement("span");
    tag.className = "journal-action-tag";
    tag.textContent = wording.actionTag();
    tag.title = wording.actionTag(true);
    const line = document.createElement("span");
    line.className = "journal-subject-line";
    line.append(...(subject ? [subject, " "] : []), tag);
    li.append(line);
    li.dataset.action = "true";
  } else if (subject) li.append(subject);
  const action = document.createElement("span");
  action.textContent = wording.action(entry);
  li.append(action);
  // The devices of one scan, or the equipment one reading identified, each a link to its own record.
  if (["devices_discovered", "identities_updated", "announced_names_changed"].includes(entry.kind) && Array.isArray(entry.detail.items)) {
    const names = document.createElement("span");
    names.className = "journal-items";
    (entry.detail.items as {key?: string; name?: string; node_id?: string | null; before?: string; after?: string}[]).forEach((item, index) => {
      if (index) names.append(", ");
      const name = listedName(String(item.name ?? ""));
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
  // The changes the line holds, the latest first, folded until asked.
  if (Array.isArray(entry.detail.changes)) {
    const more = document.createElement("details"), summary = document.createElement("summary"), list = document.createElement("ul");
    const {text, label} = wording.unfold(entry);
    more.className = "journal-more";
    summary.textContent = text;
    summary.setAttribute("aria-label", label);
    list.append(...(entry.detail.changes as JournalEntry[]).map(change => {
      const row = document.createElement("li"), at = document.createElement("time"), what = document.createElement("span");
      at.dateTime = new Date(change.at * 1000).toISOString();
      at.textContent = wording.time(change.at);
      what.textContent = wording.action(change);
      row.append(at, what);
      return row;
    }));
    more.append(summary, list);
    li.append(more);
  }
  return li;
}
