/** Equipment counted by state in a branch or the whole network, as published by the backend summary. */
// `known`: supervised equipment whose state is decided; `observe_only`: equipment that is only observed.
interface SummaryCounts {
  known: number; supervised: number; online?: number; offline?: number; unreachable?: number;
  sleeping?: number; maintenance?: number; powered_off?: number; unknown?: number; total?: number; observe_only?: number;
}
/** The thresholds in force (Configuration › Thresholds), by name. */
type ThresholdValues = Record<string, number>;
// ── Durations: the one place that writes a time with its unit ───────────────────────────────────
//
// A duration reads in its largest unit and the next one, never more: "5 min", "1 min 30 s", "2 h",
// "1 d 4 h"; under a second, in milliseconds. No view writes a number of seconds, minutes or
// milliseconds by itself: 604,800 seconds says nothing, 7 days does (a test holds it).

type TimeUnit = "millisecond" | "second" | "minute" | "hour" | "day";
type UnitDisplay = "short" | "long";
const durationUnits: readonly [Exclude<TimeUnit, "millisecond">, number][] = [["day", 86400], ["hour", 3600], ["minute", 60], ["second", 1]];

/** A number with a unit of time, in the reader's language. */
function timeAmount(language: string, value: number, unit: TimeUnit, unitDisplay: UnitDisplay, fraction = 0) {
  return value.toLocaleString(language, {style: "unit", unit, unitDisplay, maximumFractionDigits: fraction});
}

/**
 * A duration as people read it.
 *
 * By default, what was observed or measured: two units at most, rounded to the second one, a
 * tenth of a second under ten seconds and milliseconds under one. `exact` is for what somebody
 * set: every unit that is not zero, never rounded, so that 90 s reads "1 min 30 s" and 86,400 s
 * "1 d". `least: "minute"` is for a time that still runs, told to the minute ("0 min" at first).
 */
function durationText(language: string, seconds: number,
  {unitDisplay = "short", exact = false, least = "second"}: {unitDisplay?: UnitDisplay; exact?: boolean; least?: "second" | "minute"} = {}): string {
  let left = Number.isFinite(seconds) ? Math.max(0, seconds) : 0;
  if (least === "minute") {
    left = Math.floor(left / 60) * 60;
    if (!left) return timeAmount(language, 0, "minute", unitDisplay);
  } else if (!exact) {
    if (left < 1) return left ? timeAmount(language, Math.max(1, Math.round(left * 1000)), "millisecond", unitDisplay) : timeAmount(language, 0, "second", unitDisplay);
    if (left < 10 && Math.round(left * 10) % 10) return timeAmount(language, Math.round(left * 10) / 10, "second", unitDisplay, 1);
    left = Math.round(left);
    // Two units at most: the second one is rounded, and takes what stood under it.
    if (left >= 86400) left = Math.round(left / 3600) * 3600;
    else if (left >= 3600) left = Math.round(left / 60) * 60;
  }
  const parts: string[] = [];
  // What was set keeps its milliseconds: a wait of 250 ms is no wait of zero seconds.
  const milliseconds = exact ? Math.round((left % 1) * 1000) : 0;
  left = Math.floor(left + 1e-9);
  for (const [unit, size] of durationUnits) {
    const amount = Math.floor(left / size);
    left -= amount * size;
    if (amount) parts.push(timeAmount(language, amount, unit, unitDisplay));
  }
  if (milliseconds) parts.push(timeAmount(language, milliseconds, "millisecond", unitDisplay));
  return parts.join(" ") || timeAmount(language, 0, "second", unitDisplay);
}

/** A duration as Home Assistant's own field holds it (days, hours, minutes, seconds), in whole seconds. */
function typedDurationSeconds(value: Record<string, unknown>): number {
  const part = (name: string) => Number(value[name]) || 0;
  return Math.round(part("days") * 86400 + part("hours") * 3600 + part("minutes") * 60 + part("seconds") + part("milliseconds") / 1000);
}

/** A number of hours or days in the reader's language, as "7 days" or "36 hours": a period counted in that unit. */
function periodText(language: string, value: number, unit: "hour" | "day", unitDisplay: UnitDisplay = "long") {
  return timeAmount(language, value, unit, unitDisplay);
}

/** The name of a unit of time beside a field typed in it: "min", "days". */
function timeUnitName(language: string, unit: Exclude<TimeUnit, "millisecond">, unitDisplay: UnitDisplay = "short") {
  return timeAmount(language, unitDisplay === "long" ? 2 : 1, unit, unitDisplay).replace(/^[\d\s\u00a0\u202f]+/u, "");
}

/** A value in the unit its field is typed in, for the bounds of that field: "1,440 min". */
function typedAmount(language: string, value: number, unit: Exclude<TimeUnit, "millisecond">) {
  return timeAmount(language, value, unit, "short");
}

/** How long ago a moment was, in the largest unit that fits: "2 minutes ago", "3 hours ago". */
function agoText(language: string, at: number, bare = false) {
  const age = Math.max(0, Date.now() / 1000 - at);
  const [amount, unit]: [number, "second" | "minute" | "hour" | "day"] = age < 60 ? [age, "second"] : age < 3600 ? [age / 60, "minute"]
    : age < 86400 ? [age / 3600, "hour"] : [age / 86400, "day"];
  const whole = Math.floor(amount);
  // Bare, the duration alone ("40 minutes"), for sentences that already say "for" or "since".
  return bare ? timeAmount(language, whole, unit, "long")
    : new Intl.RelativeTimeFormat(language, {numeric: "auto"}).format(-whole, unit);
}
// Snapshot, node and card option types shared by every Network Center element.

interface TopologyNode {
  absence?: {started:number; notified:number|null; waiting:boolean; due:number|null};
  node_id: string;
  name: string;
  parent_id: string | null;
  network_router_id?: string | null;
  // The router whose network alone the record is declared on, when it is.
  assigned_router_id?: string;
  wifi_band_ghz?: number | null;
  mapAssociation?: "estimated" | "last_known" | "network";
  // Set by the views when the link they draw is the detected one, not a declaration.
  linkDetected?: boolean;
  reported_medium?: string | null;
  wifi_issues?: string[];
  observed_ssid?: string | null;
  usual_ssid?: string;
  observed_bssid?: string | null;
  radio_ap?: string | null;
  // Where the band comes from: the router's report, the radio of the client's BSSID, a
  // network name its access point broadcasts on a single band, or a Wi-Fi listener's frame.
  wifi_band_source?: "tracker" | "bssid" | "ssid" | "listener" | null;
  // How an estimated access point was found: the client's subnet, a network name that a
  // single access point broadcasts, or a Wi-Fi listener that hears it with one of its BSSIDs.
  estimated_wifi_source?: "subnet" | "ssid" | "listener";
  // The Wi-Fi standard and the declared capacity of the radio the client is on.
  wifi_standard?: WifiStandard;
  wifi_rate_mbps?: number;
  // The place of that radio among its access point's radios of the band, when it declares several.
  wifi_radio_index?: number;
  // What the device said it can do when it asked to join, as a Wi-Fi listener heard it: the
  // newest Wi-Fi generation it announced, the bands it listed, and when that was learnt.
  wifi_capabilities?: {standard?: WifiStandard; bands: number[]; at: number};
  /** A switch: its declared ports, how many are in use, and the port numbers given on it. */
  ports?: {count: number; used: number; plugged: number; speed_mbps?: number; fast?: {count: number; speed_mbps: number};
    uplink_port?: number; assigned?: Record<string, number>};
  /** The port of its parent switch this equipment is plugged into, when declared. */
  parent_port?: number;
  /** The smallest declared capacity between this equipment and the top of its network, with the hops upwards. */
  path_rate?: {mbps: number; limit: string; hops: {node_id: string; mbps?: number}[]};
  // An access point, router or gateway: its radios with the networks each broadcasts, its
  // place in a mesh and how it reaches the wired network.
  wifi_radios?: WifiRadio[];
  /** What the Wi-Fi listeners hear of its declared BSSIDs: band, channel, channel width and standard. */
  heard_radios?: HeardRadio[];
  mesh_role?: "controller" | "agent" | "standalone";
  backhaul?: "wired" | "wireless";
  observed_wifi_parent_id?: string | null;
  estimated_wifi_parent_id?: string | null;
  // Last access point observed for a client that no current reading places, with its time.
  last_wifi_parent_id?: string | null;
  last_wifi_at?: number | null;
  /** What its router names while the frames a Wi-Fi listener hears prove it wrong: the client is shown where it is heard, else last known. */
  named_wifi_parent_id?: string;
  /** Where a Wi-Fi listener hears an equipment declared under another access point. */
  heard_wifi_parent_id?: string;
  // The administrator accepted that no source names this client's access point.
  access_point_unknown?: boolean;
  // The link detected for an equipment that declares none: the link, where it comes from and,
  // for the last known one, its time and band.
  detected_link?: "wired" | "wifi";
  // Since when an access point declared on a cable, and seen on it, goes on by Wi-Fi without it.
  uplink_lost_at?: number;
  detected_link_source?: "router" | "radio" | "last_known";
  detected_link_at?: number;
  detected_band_ghz?: number;
  // The administrator accepts that nobody knows the link; or the link is to specify in To do.
  link_unknown?: boolean;
  link_to_specify?: boolean;
  // Radios of the router's tree that may serve a client waiting for placement, and those its
  // network name sets aside.
  access_point_candidates?: string[];
  /** What its router calls the access point of a client, when no record answers to that name. */
  unknown_access_point?: string;
  /** The names a router gives this access point. */
  reported_ap_names?: string[];
  access_point_excluded?: string[];
  is_root?: boolean;
  // Time of the last host answer, published only while the equipment does not answer.
  last_answer?: number | null;
  link?: string;
  node_type?: string;
  icon?: string | null;
  ip: string | null;
  // The MAC addresses that identify the equipment; the IP address follows what the sources
  // report for them. `ip_source` names the source of the address, `manual` when it was typed.
  mac_addresses?: string[];
  ip_source?: string | null;
  // Declared without an address of its own (an unmanaged switch): never reported as lacking one.
  unmanaged?: boolean;
  // What an equipment that answers still lacks.
  address_missing?: ("mac" | "ip")[];
  // Its address is routed (outside the networks Home Assistant is attached to): no source
  // can read the MAC address behind it, which has to be typed.
  mac_off_link?: boolean;
  // It has no known IP address and sits on the network of this router, which Home Assistant is
  // not attached to: nothing here can read the address, and nobody is asked for it.
  ip_off_link?: string;
  // Manufacturer and model, each with its source: `manual`, or the source that reported it.
  identity?: {manufacturer?: string; manufacturer_source?: string; model?: string; model_source?: string};
  // Host name reported for an equipment that still carries its MAC address as a name.
  /** What Home Assistant holds about the quality of the link: signal, negotiated rates, response time. */
  link_quality?: LinkQuality;
  // Why nothing is known of an equipment whose state is unknown, and since when its source is silent.
  silent?: {cause: "agent" | "stale" | "unavailable" | "disabled" | "starting" | "broker" | "none" | "away" | "other"; provider?: string; since?: number;
    // When a tracker of the network last saw an equipment known through its trackers alone.
    seen_at?: number;
    // The failing source that leaves it without news, when one does.
    source?: string};
  /** How the equipment gets its address when it is not dynamic: reserved by DHCP, or set on the equipment. */
  ip_assignment?: "reserved" | "static";
  // The integration that read the reservation on the router; absent when it is declared.
  ip_assignment_source?: string;
  suggested_name?: string;
  /** The probe that obtained the proposed name, when no source reports it: an identification probe or reverse DNS. */
  suggested_name_source?: ProbeName | "reverse_dns";
  /** The description the device declares over SNMP, shown as read and never parsed into a model. */
  snmp_description?: string;
  family: string | null;
  effective_status: string;
  own_status?: string;
  reason?: string;
  source?: string | null;
  confidence?: string;
  maintenance_inherited?: boolean;
  power_watts?: number | null;
  speed_mbps?: number | null;
  traffic_mbps?: number | null;
  organization?: {area?: string; floor?: string; labels?: string[]; manufacturer?: string; model?: string};
  services?: {entity_id: string; name: string; quality: string}[];
  branch?: { status: string; counts: SummaryCounts } | null;
  last_checkin?: number | null;
  checkin_due?: number | null;
  maintenance: boolean;
  maintenance_until: number | null;
  // Declared switched off on purpose by an administrator, until it answers again.
  switched_off?: boolean;
  switched_off_since?: number | null;
  // How the record is configured, for the Administration equipment table. Fields left at
  // their default are omitted: no services, not critical, no own absence delay or grace period.
  /**
   * Its absence alert: after how many minutes, to whom (nobody: Home Assistant), and what decides
   * it. Absent when nothing alerts for it; zero minutes for an important equipment its own delay
   * or a rule silences.
   */
  alert?: {minutes: number; targets: string[]; reason: "own" | "important" | "rule" | "sleeps"; /** The rule that decides: what it is about, as its stored key and its name. */ rule?: {scope: string; name: string}};
  setup?: {
    tracking: "supervise" | "observe" | "ignore";
    presence: string;
    services?: number;
    critical?: boolean;
    absence_alert_minutes?: number | null;
    intermittent?: boolean;
    grace_period?: number | null;
    area_id?: string | null;
  };
}

type WifiStandard = "wifi4" | "wifi5" | "wifi6" | "wifi6e" | "wifi7";
/** What a network is for, as the radios of an access point may say it; a network itself has more words for it (`WifiUse`). */
type WifiPurpose = "main" | "iot" | "guest";
type WifiUse = WifiPurpose | "secondary" | "custom";
type WifiGoal = "stability" | "mobility" | "throughput" | "compatibility";
/**
 * One Wi-Fi network of the home: a name within the network of one router, with what it is for.
 * `state` is `set` once an administrator settled it; else it is what the radios of its access points
 * say, the older way: `agreed`, `partial` (some say nothing), `conflict`, or `unset`. `differs` is a
 * settled one a radio contradicts, as after an import.
 */
interface WifiNetworkUse {
  router_id: string;
  ssid: string;
  token: string;
  state: "set" | "differs" | "agreed" | "partial" | "conflict" | "unset";
  purpose?: WifiUse;
  label?: string;
  goal?: WifiGoal;
  /** It is another network than the one its router has under that name: `router_id` is then its access point. */
  own?: boolean;
  access_points: {node_id: string; bands: number[]; no_band?: boolean; said?: WifiPurpose[]; silent?: boolean}[];
}
interface WifiNetwork { ssid?: string; bssid?: string; purpose?: WifiPurpose }
/** One radio: a radio without a band holds the names whose band is not declared yet. */
interface WifiRadio {
  band_ghz?: number;
  standard?: WifiStandard;
  max_rate_mbps?: number;
  channel_width_mhz?: number;
  networks: WifiNetwork[];
}
/** What a Wi-Fi listener hears of one declared BSSID, in the values the radio declarations accept. */
// How a network is protected, from none to the newest, as a Wi-Fi listener reads it in the beacons.
type WifiSecurity = "open" | "owe" | "wep" | "wpa" | "wpa_wpa2" | "wpa2" | "wpa2_wpa3" | "wpa3" | "enterprise";
const wifiSecurities: WifiSecurity[] = ["open", "owe", "wep", "wpa", "wpa_wpa2", "wpa2", "wpa2_wpa3", "wpa3", "enterprise"];
// What a Wi-Fi listener hears of one declared BSSID: what its radio is, how its network is
// protected, the aids to roaming (802.11k, v, r) and the load the radio announces about itself.
interface HeardRadio {
  bssid: string; band_ghz: number; channel?: number; channel_width_mhz?: number; standard?: WifiStandard;
  security?: WifiSecurity; roaming?: string[]; stations?: number; utilization?: number; loaded?: boolean;
}
// What the protection of the declared networks leaves to review: a network without a
// password, or one its access points do not protect the same way.
interface SecurityFinding {
  kind: "open" | "mismatch"; ssid: string; token: string; seen: boolean;
  node_ids?: string[]; protections?: {security: WifiSecurity; node_ids: string[]}[];
}
/** A router whose integration names no access point of its Wi-Fi clients, and the option of that integration to look at. */
interface AccessPointAdvice {
  router_id: string;
  cause: "option_off" | "collection_stopped";
  domain: string;
  integration: string;
  /** The name of the option as the integration shows it, by language; English serves the others. */
  option: {en: string} & Record<string, string>;
}

/** An access point a router keeps naming for clients the Wi-Fi listeners prove elsewhere, with its integration when it is known. */
interface AccessPointDoubt {router_id: string; access_point_id: string; clients: number; domain?: string; issues_url?: string}

/** An access point a router names for its clients and that no record answers to. */
interface UnknownAccessPoint {
  router_id: string;
  /** The name, or the MAC address (`by`), as the router gives it. */
  reported: string;
  by: "name" | "mac";
  /** The name of the integration that reports it. */
  integration: string;
  /** The name Home Assistant knows for that MAC address. */
  label?: string;
  /** The clients linked to it that wait for their access point. */
  node_ids: string[];
  /** To ask; known for certain and written at the next address reading; or left by an administrator who does not know. */
  state: "ask" | "certain" | "left";
  /** The record most probably meant, and why. */
  suggestion?: {node_id: string; reason: "mac" | "name" | "declared" | "heard" | "no_mac" | "only"; count?: number};
}

interface WifiProposal { node_id: string; ssid: string; bssid: string; band_ghz?: number; client_id?: string; ambiguous: boolean }

interface NodeDetails {
  // When the Wi-Fi signal was measured; read again while the record stays open.
  signal_at?: number;
  // Evidence read when a record opens: Wi-Fi readings and source quality, with their times.
  wifi_evidence?: Record<string,{entity:string;at:number;value:string}>;
  wifi_diagnostics?: Record<string, {entity:string; quality:string; value?:string; at?:number; access_point?:string; band?:number}>;
  source_diagnostics?: {
    connectivity: { provider?: string; quality: string; scope?: string; max_age?: number };
    // Every tracker read for the equipment's presence; the one that decides is marked.
    /** Each tracker read, or an agent that looks for the equipment around it: it has no entity. */
    trackers?: {entity_id?: string; /** The integration of a tracker it took out while the equipment is away. */ integration?: string; agent?: string; kind: "router" | "scan" | "gps"; quality: string; at?: number; home?: boolean;
      /** A Wi-Fi listener's tracker that holds now, whatever the age of its report. */
      current?: boolean; decides?: boolean}[];
    power?: string;
    traffic?: string;
    power_switch?: string;
  };
  hop_times?:Record<string,number>;
  diagnostic_sources?:Record<string,{at:number;poll:boolean}>;
  alert_scope?:string|null;
  absence_alert_minutes?:number;
  status_entity?: string | null;
  network_info?: { oui?: string[]; ssdp?: string[]; mdns?: string[] };
  source_device_id: string | null;
  // When the address the record carries was last observed; null for a typed address.
  ip_at?: number | null;
  /** The MAC addresses of the equipment nothing has seen for a month while another one was. */
  former_macs?: {mac: string; seen_at: number}[];
  // The names the device announces to the identification probes (mDNS, NetBIOS, SNMP), each with
  // when it was last asked and, while it has not announced the same name again, the former one.
  announced_names?: {source: ProbeName; name: string; at: number; previous?: string; changed_at?: number}[];
  state_entity?: string | null;
  power_sensor?: string | null;
  traffic_sensor?: string | null;
  power_switch?: string | null;
  source?: string | null;
  last_evidence?: number | null;
}

interface TopologyIncident {
  incident_id: string;
  cause: string;
  severity: string;
  affected?: string[];
  opened_at?: number;
  resolved_at?: number | null;
  resolution?: string | null;
}

interface Snapshot {
  revision: number;
  configuration_revision?: number;
  observer_node_id?: string | null;
  lan?: { status: string; counts: SummaryCounts };
  wan?: {
    status: string;
    quality: Record<string, string>;
    metrics: Record<string, { value: number; unit: string }>;
    // Access technology published with the connectivity state, such as "xgs-pon".
    access?: string | null;
    // Entities describing the access line, formatted by Home Assistant itself.
    line_entities?: string[];
  };
  global_maintenance: boolean;
  global_maintenance_until: number | null;
  // Integration-wide display preferences set in Administration.
  display?: {animations?: boolean; appearance?: "integration" | "home_assistant"};
  // Time of the last YAML export, in seconds since the epoch, or null when none was made.
  last_export?: number | null;
  // Supervision settings shared by every equipment (Configuration › Supervision).
  discovery_settings?: {targets: string[]; virtual_neighbors: boolean};
  /** The common alert settings, and the equipment told without a rule. */
  alert_settings?: AlertValues;
  /** The recipients that have not received alerts, since when and how many: they are shown in Home Assistant. */
  alerts_unreached?: {target: string; since: number; count: number}[];
  /** Since when Home Assistant cannot write to its disk, in seconds since the epoch; null while it can. */
  storage_failed_at?: number | null;
  /** The version of the integration that serves this snapshot. */
  version?: string;
  /** Alert on a backbone address change: its switch and its recipient (none: a persistent notification). */
  address_alert?: {enabled: boolean; target: string | null};
  network_controls?: Record<NetworkControlKey,boolean>;
  // What the address sweep covers: its state and how many addresses one sweep resolves.
  // `answered` counts the addresses that answered, `unknown` the devices among them that
  // the inventory neither configures nor ignores.
  address_sweep?: {state: "off" | "ok" | "too_large" | "no_network" | "unavailable" | "isolated"; addresses: number;
    answered?: number; unknown?: number; limited?: boolean};
  /** The address plan of each network: declared ranges, occupancy and what the declarations contradict. */
  // Null until the first address reading: nothing is known of the networks before it.
  address_plans?: AddressPlan[] | null;
  /** What the reverse DNS probe does: the names it proposes and the counts of its last questions. */
  reverse_dns?: {state: "off" | "ok" | "unavailable"; proposed?: number; unnamed?: number; asked?: number; named?: number; at?: number};
  /** What each identification probe does, and the counts of its last questions. */
  identity_probes?: Record<ProbeName, {state: "off" | "ok" | "unavailable"; reason?: "networks" | "library"; asked?: number; answered?: number;
    at?: number}>;
  // The interrogation cycle of the probes and reverse DNS: its interval, the local hour it opens at,
  // when the next one opens (null without a fixed hour) and an interrogation asked by hand still running.
  probe_cycle?: {interval_hours: number; start_hour: number | null; next: number | null; requested: boolean} | null;
  // Sources that list equipment as present without its address for a day, and ignored
  // records no source has seen for thirty days (`listed`: Home Assistant still has the device).
  address_findings?: {
    address_gaps: {source: string; node_ids: string[]; lost: number}[];
    stale_ignored: {node_id: string; name: string; seen_at?: number | null; listed: boolean}[];
    /** Backbone equipment whose IP address changed in the last week, until acknowledged. */
    backbone_changes?: {node_id: string; at: number; before: string; after: string}[];
    /** Records linked to a Home Assistant device that no longer exists, when no single device replaces it. */
    dead_links?: {node_id: string}[];
  };
  /** Records that lost a source entity Home Assistant deleted, while nothing replaces it and nobody acknowledged it. */
  lost_sources?: {node_id: string; fields: string[]}[];
  // Networks the clients report that an access point does not declare yet.
  /** The Wi-Fi networks of the home, each with what it is for. */
  wifi_networks?: WifiNetworkUse[];
  wifi_proposals?: WifiProposal[];
  // The proposals an administrator refused, which can be offered again.
  wifi_refusals?: {node_id: string; ssid: string; bssid?: string}[];
  wifi_security?: SecurityFinding[];
  // The thresholds in force (Configuration › Thresholds).
  /** The thresholds in force, all of them: the backend alone knows their defaults. */
  thresholds: ThresholdValues;
  access_point_detail_missing?: AccessPointAdvice[];
  access_point_doubts?: AccessPointDoubt[];
  unknown_access_points?: UnknownAccessPoint[];
  /** The agents, by name: where each stands, and its functions. */
  agents?: AgentRow[];
  /** The Wi-Fi listeners that need attention: offline, capture stopped, or no longer hearing the radio they follow. */
  listener_attention?: {id?: string; name?: string | null; state: "offline" | "error" | "silent"}[];
  /** The listeners on another version than the integration, those set aside left out. */
  listener_versions?: ListenerVersion[];
  /**
   * The analysis of the Wi-Fi channels, null without a listener that can make one: whether it runs
   * every hour and can be asked now, when the one under way ends, and when the last one was made.
   */
  /** What each Wi-Fi band is for, by its name ("2.4", "5" and "6"). */
  wifi_modes?: Record<string, WifiMode>;
  channel_analysis?: {hourly: boolean; ready: boolean; ends?: number; failed?: boolean; at?: number; passes?: number} | null;
  /** Every information source with its state; null until the backend has read them once. */
  sources?: SourceRow[] | null;
  change_entity_id?: string | null;
  paused_since?: number | null;
  supervision?: Record<SupervisionSetting, number>;
  nodes: TopologyNode[];
  incidents: TopologyIncident[];
}

interface ImportPreview {
  confirmation: string;
  cleared_fields?: Record<string,string[]>;
  diff: { added: number; removed: number; updated: number; observer_changed: boolean;
    /** Each record the document adds, changes or removes, with the fields a change touches. */
    changes?: {kind: "added" | "updated" | "removed"; name: string; fields?: string[]}[] };
}

interface TopologyHass {
  config?: {time_zone?:string; components?:string[]; country?:string|null};
  /** Home Assistant sets `external` inside its companion app, whose web view cannot print. */
  auth?: {external?: unknown};
  locale?: {time_zone?:string; time_format?:string};
  callWS<T>(message: object): Promise<T>;
  callApi?<T>(method: string, path: string, data?: object): Promise<T>;
  localize?(key: string): string;
  language: string;
  states?: Record<string, {state: string; last_updated?:string; attributes?: Record<string, unknown>}>;
  /** What Home Assistant shows of each registered entity: the integration that publishes it. */
  entities?: Record<string, {platform?: string}>;
  formatEntityState?(entity: {state: string; attributes?: Record<string, unknown>}): string;
  connection: {
    subscribeMessage<T>(receive: (snapshot: T) => void, message: object): Promise<() => void>;
  };
}

type TopologyView = "overview" | "infrastructure" | "explorer" | "network_map" | "network_graph" | "conflicts" | "topology" | "incidents" | "diagram" | "wifi";

function topologyViewLabel(view: TopologyView, messages: TopologyMessages): string {
  return messages[view === "topology" ? "list" : view];
}

/** Whether a name is only a MAC address: an equipment added before any source named it. */
function namedByMac(name: string): boolean {
  return /^([0-9a-f]{2}[-:]){5}[0-9a-f]{2}$/i.test(name.trim());
}

/** A MAC address as it is written everywhere in the panel: upper case, with colons. */
function macLabel(mac: string): string {
  return mac.replaceAll("-", ":").toUpperCase();
}

/** The MAC addresses of an equipment as they are written on a label: comma separated. */
function macText(node: {mac_addresses?: string[]}): string {
  return (node.mac_addresses ?? []).map(macLabel).join(", ");
}

/** The name of a device as it is listed: one that is only a MAC address is written like any other. */
function listedName(name: string): string {
  return name && namedByMac(name) ? macLabel(name.trim()) : name;
}

/** The IP address of an equipment, else its MAC address, else "no address" for one declared without an address. */
function equipmentAddress(messages: TopologyMessages, node: TopologyNode): string {
  return node.ip ?? (macText(node) || (node.unmanaged ? messages.addresses.no_address : ""));
}

/** The name of an address or identity source: a known one in words, any other as the router that reports it. */
/** Where a proposed name comes from, when a probe obtained it rather than a source. */
function suggestedNameNote(messages: TopologyMessages, source: TopologyNode["suggested_name_source"]): string {
  const a = messages.addresses;
  return source === "reverse_dns" ? a.reverse_note : source ? a.probe_notes[source] : "";
}

/** What a presence was read from, by its name: a tracker by its entity, an agent by the name it was given. */
function presenceSourceName(messages: TopologyMessages, hass: TopologyHass | undefined, snapshot: Snapshot | undefined,
    item: {entity_id?: string; integration?: string; agent?: string}): string {
  if (!item.entity_id) return snapshot?.agents?.find(agent => agent.id === item.agent)?.name ?? sentenceStart(messages.addresses.sources.agent, hass?.language ?? "en");
  const friendly = hass?.states?.[item.entity_id]?.attributes?.friendly_name;
  // An entity its integration took out while the equipment is away has no name left: its integration has one.
  return typeof friendly === "string" ? friendly : item.integration ? providerTitle(hass, item.integration) : item.entity_id;
}

function addressSourceLabel(messages: TopologyMessages, source: string | null | undefined): string {
  const names: Record<string, string> = messages.addresses.sources;
  return source ? names[source] ?? names.router : "";
}

/**
 * A text as the searches compare it: without case nor accents, and with one spelling of Wi-Fi, so
 * that "reseau" finds "Réseau" and "wifi" finds "Wi-Fi". Both the words typed and what they are
 * looked for in go through it; an address reads the same but for its case. It serves the searches
 * alone: what identifies something is compared as it is written.
 */
function searchable(text: string): string {
  return text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().replace(/\bwi[-\u2010\u2011 ](?=f|$)/g, "wi");
}

const focusableControls = "button, a[href], input, select, textarea, summary, [tabindex]";

/** What tells a control from the others of its page, from one drawing to the next: its own key, else its kind and its name. */
function controlKey(control: Element): string {
  const kept = (control as HTMLElement).dataset?.kept;
  if (kept) return "kept:" + kept;
  const name = control.getAttribute("aria-label") ?? control.getAttribute("name") ?? control.getAttribute("title")
    ?? (control instanceof HTMLInputElement || control instanceof HTMLSelectElement || control instanceof HTMLTextAreaElement ? control.id : control.textContent ?? "");
  return [control.tagName, control.getAttribute("type") ?? "", control.getAttribute("role") ?? "", name.trim().replace(/\s+/g, " ").slice(0, 80)].join("|");
}

/** Writes a text only when it is another one: writing the same words again makes the browser lay out the page around them. */
function writeText(element: Element, text: string) {
  if (element.textContent !== text) element.textContent = text;
}

/**
 * Shows a new drawing of what `host` holds without taking the control in use from under the reader.
 *
 * A page is drawn again at each revision of the network. The new drawing takes the place of the one
 * shown, and the focus goes to the control that stands for the one that had it: the same key, kind
 * and name, at the same place among those like it. When that control left with what it acted on (a
 * card that is done), the focus goes to the control that now stands at its place, so that the
 * keyboard never starts again from the top of the page.
 */
function replaceShown(host: HTMLElement, drawn: readonly Node[]) {
  const root = host.getRootNode();
  const active = root instanceof ShadowRoot || root instanceof Document ? root.activeElement : null;
  let key: string | undefined, place = 0, position = 0;
  if (active && active !== host && host.contains(active)) {
    const controls = [...host.querySelectorAll(focusableControls)];
    key = controlKey(active);
    place = controls.filter(control => controlKey(control) === key).indexOf(active);
    position = controls.indexOf(active);
  }
  // What both drawings hold stays where it is, with the text being typed in it and its focus.
  for (const former of [...host.childNodes]) if (!drawn.includes(former)) former.remove();
  let next = host.firstChild;
  for (const node of drawn) {
    if (node === next) next = next.nextSibling;
    else host.insertBefore(node, next);
  }
  // A control the new drawing holds too (a search field) is its own view's to focus again: only one that left is stood in for.
  if (key !== undefined && !(active && host.contains(active))) {
    const controls = [...host.querySelectorAll<HTMLElement>(focusableControls)].filter(control => !(control as HTMLButtonElement).disabled && control.tabIndex >= 0);
    const alike = controls.filter(control => controlKey(control) === key);
    // Nothing stands for it any more: the control now at its place, of those in sight, else the nearest one before.
    const shown = (control: HTMLElement) => control.getClientRects().length > 0;
    (alike[place] ?? alike[alike.length - 1] ?? controls.slice(position).find(shown) ?? controls.slice(0, position).reverse().find(shown))?.focus({preventScroll: true});
  }
}

/** Runs each time an element comes into view, however it had left it: another tab, another section, a window that closed, a scroll. */
function onArrival(element: HTMLElement, arrived: () => void) {
  new IntersectionObserver(entries => { if (entries.at(-1)!.isIntersecting) arrived(); }).observe(element);
}

/**
 * One zone of the infrastructure scrolls beside the record: its list, under its title. Where the
 * view leaves that list less than its least height, or has no such list, the column scrolls as a
 * whole instead, and no list scrolls inside it.
 */
function fitColumn(column: HTMLElement) {
  const place = column.scrollTop;
  column.removeAttribute("data-short");
  if (column.scrollHeight > column.clientHeight + 1) column.setAttribute("data-short", "");
  if (column.scrollTop !== place) column.scrollTop = place;
}

/**
 * Draws a page again without moving the reader: the list that scrolls inside it keeps its place, and
 * the control in use the focus. `top` is that place, read before the new page takes a field from the
 * one in view, which leaves that list more room and moves it.
 */
function replaceInPlace(host: HTMLElement, page: HTMLElement, list: string, top: number) {
  replaceShown(host, [page]);
  fitColumn(host);
  const drawn = page.querySelector(list);
  if (drawn && top) drawn.scrollTop = top;
}

/** What an equipment that answers lacks, in words; empty when it lacks nothing. */
function missingAddressLabel(messages: TopologyMessages, node: {address_missing?: string[]}): string {
  const missing = node.address_missing ?? [];
  const a = messages.addresses;
  return missing.length > 1 ? a.missing_both : missing[0] === "mac" ? a.missing_mac : missing[0] === "ip" ? a.missing_ip : "";
}

/** A band as it is read: "2,4 GHz". */
function bandText(language: string, band: number): string {
  return band.toLocaleString(language) + " GHz";
}

/**
 * A radio as every view names it: its band and, when its equipment declares several radios of
 * that band, its place among them ("5 GHz – 2"). The only radio of its band is named by its band.
 */
function radioBandName(language: string, band: number, place?: number): string {
  return bandText(language, band) + (place ? " – " + place.toLocaleString(language) : "");
}

/** The place of a radio among the radios of its band, counted from 1; none for the only one of its band or without a band. */
function radioPlace<R>(radios: R[], radio: R, band: (item: R) => number | undefined): number | undefined {
  const same = radios.filter(item => band(item) === band(radio));
  return band(radio) != null && same.length > 1 ? same.indexOf(radio) + 1 : undefined;
}

/** The channel a Wi-Fi listener hears one of a radio's BSSIDs on, when one does. */
function radioHeardChannel(radio: WifiRadio, heard: HeardRadio[] | undefined): number | undefined {
  return heard?.find(item => item.channel != null && radio.networks.some(network => network.bssid === item.bssid))?.channel;
}

/**
 * The load a radio announces about itself, as a listener hears it: the clients of its networks
 * together, how busy its channel is (the same for all of them) and whether that counts as loaded.
 */
function radioHeardLoad(radio: WifiRadio, heard: HeardRadio[] | undefined): {stations?: number; utilization?: number; loaded: boolean} | undefined {
  const found = (heard ?? []).filter(item => radio.networks.some(network => network.bssid === item.bssid)
    && (item.stations != null || item.utilization != null));
  if (!found.length) return undefined;
  const counted = found.filter(item => item.stations != null), busy = found.filter(item => item.utilization != null);
  return {
    ...(counted.length ? {stations: counted.reduce((sum, item) => sum + (item.stations ?? 0), 0)} : {}),
    ...(busy.length ? {utilization: Math.max(...busy.map(item => item.utilization ?? 0))} : {}),
    loaded: found.some(item => item.loaded === true),
  };
}

/** The protections a listener hears for one network name of an equipment, from none to the newest. */
function networkHeardSecurity(radios: WifiRadio[], name: string, heard: HeardRadio[] | undefined): WifiSecurity[] {
  const addresses = new Set(radios.flatMap(radio => radio.networks).filter(network => (network.ssid ?? "") === name && network.bssid)
    .map(network => network.bssid));
  const found = new Set((heard ?? []).filter(item => item.security && addresses.has(item.bssid)).map(item => item.security as WifiSecurity));
  return wifiSecurities.filter(security => found.has(security));
}

/** The aids to roaming the radios of an equipment announce, in order (k, v, r); none when no listener heard them say. */
function heardRoaming(heard: HeardRadio[] | undefined): string[] | undefined {
  const told = (heard ?? []).filter(item => Array.isArray(item.roaming));
  return told.length ? ["k", "v", "r"].filter(aid => told.some(item => (item.roaming ?? []).includes(aid))) : undefined;
}

/**
 * The inconsistencies to review, as Administration counts them: what the declarations contradict,
 * on each equipment, and the findings about the protection of the networks that nobody marked as seen.
 */
function inconsistencyCount(snapshot: {nodes?: {wifi_issues?: string[]}[]; wifi_security?: SecurityFinding[]} | undefined): number {
  return (snapshot?.nodes ?? []).reduce((count, node) => count + (node.wifi_issues?.length ?? 0), 0)
    + (snapshot?.wifi_security ?? []).filter(finding => !finding.seen).length;
}

/** Several things read as a list in the reader's language: "Hall, Cellar and Attic". */
function listText(language: string, items: string[]): string {
  return new Intl.ListFormat(language, {style: "long", type: "conjunction"}).format(items);
}

/** The names of several devices on one line: four at most, else the first three and how many others. */
function firstNames(names: string[], language: string): string {
  return listText(language, names.length > 4 ? [...names.slice(0, 3), "+" + (names.length - 3).toLocaleString(language)] : names);
}

/** A share out of a hundred as the reader's language writes it: "41 %", "41%". */
function percentText(language: string, percent: number): string {
  return (percent / 100).toLocaleString(language, {style: "percent", maximumFractionDigits: 0});
}

/**
 * What a device said it can do, in words: its Wi-Fi generation, then its bands, "2,4 GHz only"
 * for a device that listed one band; nothing for a device that said neither.
 */
function deviceWifiText(messages: TopologyMessages, language: string, said: {standard?: WifiStandard; bands: number[]} | undefined): string {
  if (!said) return "";
  const bands = [...said.bands].sort((a, b) => a - b);
  const listed = bands.length === 1 ? fillText(messages.radios.only_band, {band: bandText(language, bands[0])})
    : bands.length ? bands.map(band => band.toLocaleString(language)).join(" / ") + " GHz" : "";
  return [said.standard ? messages.radios.standards[said.standard] : "", listed].filter(Boolean).join(" · ");
}

/** A measured figure, no more precise than it is worth reading: one decimal at most, "138,7", two under 1 so that "0,04" is not read as nothing. */
function measureText(language: string, value: number, unit = ""): string {
  return value.toLocaleString(language, {maximumFractionDigits: Math.abs(value) < 1 ? 2 : 1}) + (unit && " " + unit);
}

/** A capacity or a negotiated rate in the unit that reads best: "574 Mbit/s", "2,4 Gbit/s". */
function rateText(language: string, mbps: number): string {
  return mbps >= 1000 ? (mbps / 1000).toLocaleString(language, {maximumFractionDigits: 2}) + " Gbit/s"
    : measureText(language, mbps, "Mbit/s");
}

/** The newest Wi-Fi standard among the radios of an equipment, and its bands in order: "Wi-Fi 6E · 2,4 / 5 / 6 GHz". */
function radioSummary(messages: TopologyMessages, language: string, node: {wifi_radios?: WifiRadio[]}): string {
  const radios = node.wifi_radios ?? [];
  const order: WifiStandard[] = ["wifi4", "wifi5", "wifi6", "wifi6e", "wifi7"];
  const best = radios.map(radio => radio.standard).filter((value): value is WifiStandard => !!value)
    .sort((a, b) => order.indexOf(b) - order.indexOf(a))[0];
  const bands = [...new Set(radios.map(radio => radio.band_ghz).filter((value): value is number => value != null))]
    .sort((a, b) => a - b);
  return [best ? messages.radios.standards[best] : "",
    bands.length ? bands.map(band => band.toLocaleString(language)).join(" / ") + " GHz" : ""].filter(Boolean).join(" · ");
}

/** The label of an estimated access point: found from the client's subnet, its network name or a Wi-Fi listener. */
/** The access point a source names for a client now; the one it is heard with, else last known, while its router is proved wrong. */
function namedOrHeard(node: TopologyNode): string | null | undefined {
  return node.observed_wifi_parent_id || (node.named_wifi_parent_id ? node.estimated_wifi_parent_id || node.last_wifi_parent_id : undefined);
}

/** What to do about a contradiction, where the Wi-Fi listener hears the equipment included. */
function issueHint(messages: TopologyMessages, node: TopologyNode, issue: string, nodes: readonly TopologyNode[]): string | undefined {
  const heard = issue === "ap_conflict" && nodes.find(item => item.node_id === node.heard_wifi_parent_id);
  if (heard) return fillText(messages.router_ap.declared, {access_point: heard.name});
  return (messages.wifi_issue_hints as Record<string, string>)[issue];
}

function estimatedLabel(messages: TopologyMessages, node: {estimated_wifi_source?: string}): string {
  return node.estimated_wifi_source === "ssid" ? messages.radios.deduced_ap
    : node.estimated_wifi_source === "listener" ? messages.radios.listener_ap : messages.wifi_estimated_by_ip;
}

/** Whether an equipment belongs to the backbone: network equipment, or anything others hang from. */
function isInfrastructure(node: TopologyNode, children: Map<string | null, TopologyNode[]>): boolean {
  return ["gateway", "router", "switch", "access_point"].includes(node.node_type ?? "device")
    || !!children.get(node.node_id)?.length;
}

/* The panel's Network tab shows the same tree five ways: the list, the explorer,
   the schematic, the network constellation and the network map, chosen with one view switch. */
const panelViewGroups = {
  topology: [["topology", "list"], ["explorer", "explorer"], ["diagram", "schematic"], ["network_map", "map"], ["network_graph", "graph"]],
} as const;
type PanelViewGroup = keyof typeof panelViewGroups;

// A Wi-Fi client known only as a member of its router's network: the access point
// it uses is not identified yet, so it is waiting to be attached.
// Wired links of the schematic and the constellation. The thickness and the rhythm of the glow
// that runs along a living link follow its declared Ethernet speed; the colour only
// changes when the device at the far end needs attention.
function wireSpeedClass(mbps?: number | null): string {
  if (!mbps) return "unknown";
  return mbps <= 100 ? "100m" : mbps <= 1000 ? "1g" : mbps <= 2500 ? "2g5" : mbps <= 5000 ? "5g" : "10g";
}

/** The declared speeds of the cables drawn, one per class, the slowest first: what the colours of a drawing stand for. */
function wireSpeeds(nodes: readonly TopologyNode[]) {
  const drawn = new Set(nodes.filter(node => node.parent_id && node.link === "wired" && !node.mapAssociation).map(node => wireSpeedClass(node.speed_mbps)));
  return ([["100m", 100], ["1g", 1000], ["2g5", 2500], ["5g", 5000], ["10g", 10000]] as const).filter(([name]) => drawn.has(name));
}

/**
 * The state a reader sees. An equipment that is only observed and that nothing sees now, its router
 * or a listener saying so, is away or switched off: that is no lack of news, and nothing to look into.
 * A supervised one keeps its own state, and so does one whose source stopped answering.
 */
function readableState(node: TopologyNode): TopologyNode {
  const read = (status?: string) => status === "away" ? "unknown" : status;
  const gone = node.setup?.tracking === "observe" && node.silent?.cause === "away" && read(node.effective_status) === "unknown";
  const shown = (status?: string) => gone && read(status) === "unknown" ? "away" : read(status);
  const effective = shown(node.effective_status) ?? node.effective_status, own = shown(node.own_status);
  return effective === node.effective_status && own === node.own_status ? node : {...node, effective_status: effective, own_status: own};
}

// State a wire shows for the device at its far end, with "pending" while a failure is
// still inside its grace period.
function wireHealth(node: TopologyNode): string {
  const status = node.effective_status ?? "unknown";
  return node.reason === "pending" && (status === "online" || status === "unknown") ? "pending" : status;
}

// A shared stretch of wire serves several devices: it shows the liveliest of them, so a
// trunk stays alive while one branch is down and only the failing leg turns red.
const wireHealthOrder = ["online", "pending", "maintenance", "sleeping", "powered_off", "away", "offline", "unreachable", "unknown"];
function livelierWireHealth(current: string, next: string): string {
  if (!current) return next;
  const rank = (health: string) => { const index = wireHealthOrder.indexOf(health); return index < 0 ? wireHealthOrder.length : index; };
  return rank(next) < rank(current) ? next : current;
}

// A wire carries the glow while the device at its far end responds or is being checked.
function wireIsAlive(health: string): boolean {
  return health === "online" || health === "pending";
}

// Whether Wi-Fi facts (a band, a serving access point) can exist for this equipment: not for a
// switch nor behind a wired link, unless a source sees the equipment on Wi-Fi. An equipment
// the topology does not hold yet may be anything.
function mayUseWifi(node?: TopologyNode): boolean {
  if (!node) return true;
  if (node.reported_medium === "wifi" || node.wifi_band_ghz != null || node.observed_wifi_parent_id) return true;
  return node.node_type !== "switch" && node.link !== "wired";
}

// Whether a maintenance of this equipment pauses anything. The absence of an observed
// equipment opens no incident: its maintenance matters only for supervised equipment
// declared below it.
// The answer is worked out once for a node list: every supervised equipment marks itself and
// what stands above it. A snapshot keeps its node list until a node changes, so the choice
// of a new maintenance, which asks for every equipment, reads one set.
const pausableByNodes = new WeakMap<TopologyNode[], Set<string>>();
function maintenancePauses(nodes: TopologyNode[], nodeId: string): boolean {
  let pausable = pausableByNodes.get(nodes);
  if (!pausable) {
    const byId = new Map(nodes.map(node => [node.node_id, node]));
    pausable = new Set<string>();
    for (const node of nodes) {
      if ((node.setup?.tracking ?? "supervise") !== "supervise") continue;
      // Stopping at an equipment already marked also ends a walk around a declared loop.
      for (let current: TopologyNode | undefined = node; current && !pausable.has(current.node_id);
           current = current.parent_id ? byId.get(current.parent_id) : undefined) pausable.add(current.node_id);
    }
    pausableByNodes.set(nodes, pausable);
  }
  return pausable.has(nodeId);
}

// A Wi-Fi client known only on its router's network, unless the administrator accepted that
// no source names its access point: that one is no longer offered for placement.
function isUnassigned(node: TopologyNode): boolean {
  return (node.link === "wifi" || seenWired(node)) && node.mapAssociation === "network" && !node.access_point_unknown;
}

// A client without a declared link that its router reports on a cable: it is to place under
// a switch or the router, and no access point is asked for it. A client declared on Wi-Fi
// keeps the access point question, since a router sees the clients of an access point
// outside its mesh as wired.
function seenWired(node: TopologyNode): boolean {
  // The views draw a detected link in place of a missing declaration: it is still not declared.
  const undeclared = !node.link || node.link === "unknown" || (node.link === "wired" && node.linkDetected);
  return !!undeclared && node.reported_medium === "wired";
}

// Only a client that answers can be placed with evidence: one that is offline, asleep or unknown
// is counted apart, with its access point unknown, rather than offered for placement. A client
// whose router names an access point no record answers to is not asked about: one question about
// that access point places all its clients.
function isWaitingPlacement(node: TopologyNode): boolean {
  return isUnassigned(node) && !node.unknown_access_point && node.effective_status === "online";
}

// Wi-Fi clients known only on their router's network, counted the same way on every screen:
// those that answer wait for placement; the others are offline, or asleep, in maintenance or
// switched off on purpose, until they answer again. The nodes are the displayed ones.
interface UnplacedCounts { waiting: number; offline: number; resting: number }
const restingStatuses: ReadonlySet<string> = new Set(["sleeping", "maintenance", "powered_off"]);

function countUnplaced(nodes: TopologyNode[]): UnplacedCounts {
  const counts: UnplacedCounts = {waiting: 0, offline: 0, resting: 0};
  for (const node of nodes) {
    if (!isUnassigned(node) || node.unknown_access_point) continue;
    if (isWaitingPlacement(node)) counts.waiting++;
    else if (restingStatuses.has(node.effective_status)) counts.resting++;
    else counts.offline++;
  }
  return counts;
}

// "3 offline, 1 sleeping or in maintenance": the absent unplaced clients by state; empty
// when every unplaced client answers.
function absentUnplacedParts(home: TopologyMessages["home"], language: string, counts: UnplacedCounts): string {
  const parts: string[] = [];
  if (counts.offline) parts.push(formatTopologyMessage(pluralText(pluralForms(home, "unplaced_offline"), language, counts.offline), language, {count: counts.offline}));
  if (counts.resting) parts.push(formatTopologyMessage(pluralText(pluralForms(home, "unplaced_resting"), language, counts.resting), language, {count: counts.resting}));
  return parts.join(", ");
}

// "3 offline, 1 sleeping or in maintenance, access point unknown"; empty when every
// unplaced client answers.
function absentUnplacedText(home: TopologyMessages["home"], language: string, counts: UnplacedCounts): string {
  const parts = absentUnplacedParts(home, language, counts);
  return parts ? formatTopologyMessage(home.absent_unplaced, language, {absent: parts}) : "";
}

// The one sentence about unplaced clients that the overview, Administration and the constellation share:
// how many can be placed, then the absent ones. Empty when the router reports none.
function unplacedSummary(home: TopologyMessages["home"], language: string, counts: UnplacedCounts): string {
  if (!counts.waiting && !counts.offline && !counts.resting) return "";
  const head = counts.waiting
    ? formatTopologyMessage(pluralText(pluralForms(home, "unassigned"), language, counts.waiting),
      language, {count: counts.waiting})
    : home.unplaced_none;
  return [head, absentUnplacedText(home, language, counts)].filter(Boolean).join(" · ");
}

// Supervision settings of Configuration, with the accepted range of each, as the
// integration validates them.
type SupervisionSetting = "failure_grace_seconds" | "connectivity_max_age_default" | "stale_fault_days"
  | "address_sweep_minutes" | "probe_interval_hours" | "incident_retention_days" | "incident_history_limit";
const supervisionRanges: Record<SupervisionSetting, [number, number]> = {
  failure_grace_seconds: [0, 3600],
  connectivity_max_age_default: [10, 604800],
  stale_fault_days: [1, 30],
  address_sweep_minutes: [1, 1440],
  probe_interval_hours: [1, 720],
  incident_retention_days: [1, 365],
  incident_history_limit: [50, 5000],
};

// Pages of the panel that are not views of the network: quality, journal, inventory,
// actions, then settings.
type PanelPage = "quality" | "journal" | "administration" | "configuration";
function isPanelPage(view: string | null | undefined): view is PanelPage {
  return view === "quality" || view === "journal" || view === "administration" || view === "configuration";
}

function panelViewGroup(view: TopologyView | PanelPage): PanelViewGroup | undefined {
  return (Object.keys(panelViewGroups) as PanelViewGroup[])
    .find(group => panelViewGroups[group].some(([member]) => member === view));
}

interface CardOptions {
  title?: string;
  density?: "auto"|"compact";
  orientation?: "auto"|"horizontal"|"vertical";
  max_neighbors?: number;
  // `signal` orders the clients of a Wi-Fi card by their weakest signal; the other views read it as `name`.
  sort_by?: "name"|"status"|"signal";
  areas?: string[];
  ha_labels?: string[];
  include_nodes?: string[];
  exclude_nodes?: string[];
  editable?: boolean;
  show_legend?: boolean;
  show_leaf_names?: boolean;
  fullscreen?: boolean;
  remember_navigation?: boolean;
  show_badges?: boolean;
  animate_navigation?: boolean;
  animate_traffic?: boolean;
  animate_status?: boolean;
  grid_options?: {rows?:number|string};
  type?: string;
  illustration?: boolean;
  accent_color?: string;
  status_labels?: "attention_only"|"all_devices";
  animations?: boolean;
  root?: string;
  family?: string;
  status?: string;
  severity?: string;
  labels?: string;
  compact?: boolean;
  show_wifi_band?: boolean;
  show_link_speed?: boolean;
  show_header?: boolean;
  show_network_status?: boolean;
  wan_gateway?: string;
  /** What a tap on a device does in a card: its details (default, and also for `none`, which
   * earlier editors stored and which existing dashboards rely on; the editor writes `details`),
   * its state entity's more-info dialog, or a navigation such as "#reseau" that opens a pop-up
   * engine. */
  tap_action?: {action: "details"} | {action: "none"} | {action: "nothing"} | {action: "more-info"}
    | {action: "navigate"; navigation_path: string; navigation_replace?: boolean};
  /** Shares the device selected here with the other Network Center cards of the page. */
  share_selection?: boolean;
}

interface SnapshotDelta {
  base_revision: number;
  revision: number;
  node_changes: Record<string, Partial<TopologyNode>>;
  /** Fields a row no longer carries (row identifier → field names), present only when one was removed. */
  node_removed?: Record<string, string[]>;
  changes: Partial<Omit<Snapshot, "nodes" | "revision">>;
}
// Sent once by the integration when it unloads, after which the subscription no longer exists.
interface SubscriptionEnd { unloaded: true }
type SnapshotListener = (snapshot: Snapshot, delta?: SnapshotDelta) => void;
interface SharedFeed {
  listeners: Set<SnapshotListener>;
  // Settles when the first subscription is accepted or refused.
  ready: Promise<void>;
  latest?: Snapshot;
  // Ends the current server subscription; undefined while none is open.
  close?: () => void;
}

type NetworkControlKey = keyof typeof topologyMessagesEn.network_controls;
/** The identification probes, in the order a proposed name is taken from them. */
type ProbeName = "mdns" | "netbios" | "snmp";

// What the panel holds for the open record: its details, a failed reading, the published row
// they were read with (a new row reads them again), the number of the last reading (older
// answers are dropped) and the last drawing key. Which record is open, and whether an answer
// still belongs to it, is the view's ViewSelection.
interface RecordState {
  details?: NodeDetails;
  error: boolean;
  row?: string;
  reading: number;
  renderKey: string;
  // The tab of the record in view.
  tab: RecordTab;
  // The recorded response time of the equipment in view, once read: its sensor and its 24 hours.
  linkHistory?: LinkHistory;
  linkHistoryKey?: string;
  // Reads the time of a fresh signal again while the record stays open.
  ageTimer?: number;
}
type RecordTab = "overview" | "tracking" | "impact" | "diagnostic" | "history" | "life";

// The incidents view: active or resolved incidents, and the page of resolved history held.
interface IncidentPaging {
  state: "active" | "resolved";
  request: number;
  history?: { incidents: TopologyIncident[]; total: number };
  offset: number;
  loading: boolean;
  error: boolean;
}
