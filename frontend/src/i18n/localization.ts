/** The stems of the sentences a group of messages counts: each has a form in `_one` and one in `_other`. */
type PluralStem<T> = {[Key in keyof T & string]: Key extends `${infer Stem}_other` ? `${Stem}_one` extends keyof T ? Stem : never : never}[keyof T & string];
// A catalog has the keys of the English one. A language that counts with more than two forms
// adds the ones it needs beside them, in `_few` and `_many`.
type LocalizedMessages<T> = {
  readonly [Key in keyof T]: T[Key] extends string ? string : LocalizedMessages<T[Key]>;
} & {readonly [Key in `${PluralStem<T>}_${"few" | "many"}`]?: string}
  & (T extends {one: string; other: string} ? {readonly few?: string; readonly many?: string} : unknown);
type TopologyMessages = Omit<LocalizedMessages<typeof topologyMessagesEn>, "hidden_devices"> & {
  readonly hidden_devices: Partial<Record<Intl.LDMLPluralRule, string>> & { readonly other: string };
};

/** One counted sentence in the forms its language has; a form it lacks reads as `other`. */
type PluralForms = Partial<Record<Intl.LDMLPluralRule, string>> & {readonly other: string};

/** The forms of a counted sentence, found by its stem in a group of messages. */
function pluralForms<T extends object>(words: T, stem: PluralStem<T>): PluralForms {
  const found = words as Record<string, string | undefined>;
  return {one: found[stem + "_one"], few: found[stem + "_few"], many: found[stem + "_many"], other: found[stem + "_other"]!};
}

/** The form of a counted sentence for a number, by the rules of the reader's language. */
function pluralText(forms: PluralForms, language: string | undefined, count: number): string {
  return forms[new Intl.PluralRules(language).select(count)] ?? forms.other;
}

// English is the fallback and comes with the bundle. Each other language is a script served
// beside it, loaded when a reader first needs it: a reader downloads one language, not all of them.
const topologyLanguages = new Map<string, TopologyMessages>([["en", topologyMessagesEn]]);
const topologyCatalogLanguages: readonly string[] = ["ca", "cs", "da", "de", "es", "fi", "fr", "hu", "it", "nb", "nl", "pl", "pt-BR", "ro", "sv", "uk"];
// A language without a catalog of its own that reads the one of a close language, rather than English.
const topologyCloseLanguages: Readonly<Record<string, string>> = {pt: "pt-BR", no: "nb", nn: "nb"};
const topologyCatalogLoads = new Map<string, Promise<void>>();
const topologyCatalogFailures = new Set<string>();

/** Called by a language script once loaded: its messages, and the names of the native form in that language. */
function haNetworkCenterCatalog(language: string, messages: TopologyMessages, form?: MergeFormCatalog) {
  topologyLanguages.set(language, messages);
  if (form) mergeFormCatalogs[language] = form;
}

// A language script is loaded on its own: it finds this function on the global object,
// whether the bundle itself was loaded as a script or as a module.
(globalThis as {haNetworkCenterCatalog?: typeof haNetworkCenterCatalog}).haNetworkCenterCatalog = haNetworkCenterCatalog;

/** Draws again once the reader's language has arrived; true while the drawing has to wait for it. */
function topologyCatalogWait(language: string | undefined, draw: () => void): boolean {
  const pending = topologyCatalogPending(language);
  if (pending) void pending.then(draw);
  return !!pending;
}

/** The language of the reader among those delivered, when it has a script of its own. */
function topologyCatalogLanguage(preferredLanguage?: string): string | undefined {
  if (!preferredLanguage) return undefined;
  try {
    const {language, region} = new Intl.Locale(preferredLanguage.replaceAll("_", "-"));
    // The region first (pt-BR), then the language alone, then the close one that serves it.
    return [`${language}-${region}`, language, Object.hasOwn(topologyCloseLanguages, language) ? topologyCloseLanguages[language] : ""]
      .find(code => topologyCatalogLanguages.includes(code));
  } catch (error) {
    if (!(error instanceof RangeError)) throw error;
    return undefined;
  }
}

function loadTopologyCatalog(language: string): Promise<void> {
  let load = topologyCatalogLoads.get(language);
  if (!load) {
    load = new Promise<void>(resolve => {
      // Served beside the bundle: next to its script tag, or at the versioned address of the integration.
      const bundle = [...document.querySelectorAll<HTMLScriptElement>("script[src]")]
        .find(element => /\/ha_network_center\.js(\?|$)/.test(element.src));
      const script = document.createElement("script");
      script.src = bundle ? new URL("catalog-" + language + ".js", bundle.src).href
        : "/ha_network_center/" + LanTopologyView.integrationVersion + "/catalog-" + language + ".js";
      script.onload = () => resolve();
      script.onerror = () => {
        // English serves until the page is loaded again.
        topologyCatalogFailures.add(language);
        console.warn("[ha_network_center] A language could not be loaded; English is shown: language=%s", language);
        resolve();
      };
      document.head.append(script);
    });
    topologyCatalogLoads.set(language, load);
  }
  return load;
}

/**
 * A promise while the catalog of the reader's language is on its way; nothing once it is
 * there, when English serves the language, or when the catalog could not be loaded. A view
 * waits for it before its first rendering, so that it never shows English on the way.
 */
function topologyCatalogPending(preferredLanguage?: string): Promise<void> | undefined {
  const language = topologyCatalogLanguage(preferredLanguage);
  if (!language || topologyLanguages.has(language) || topologyCatalogFailures.has(language) || typeof document === "undefined") return undefined;
  return loadTopologyCatalog(language);
}

function topologyLocale(preferredLanguage?: string): { language: string; messages: TopologyMessages } {
  if (preferredLanguage) {
    try {
      const locale = new Intl.Locale(preferredLanguage.replaceAll("_", "-"));
      const messages = topologyLanguages.get(topologyCatalogLanguage(preferredLanguage) ?? locale.language);
      if (messages) return { language: locale.toString(), messages };
      // Asked before its script arrived (the card picker names the cards): English now, the language next time.
      void topologyCatalogPending(preferredLanguage);
    } catch (error) {
      if (!(error instanceof RangeError)) throw error;
    }
  }
  return { language: "en", messages: topologyMessagesEn };
}

/**
 * The codes a refused request may carry, as the integration's commands and Home Assistant's
 * WebSocket API send them. They are operational facts a console line or a decision may name;
 * any other code, or none, reads as `failed`, so that nothing a server chose to say reaches a log.
 */
const KNOWN_ERROR_CODES = new Set([
  // The integration's commands.
  "backup_failed", "busy", "existing_tracker", "in_use", "invalid_address", "invalid_association", "invalid_format", "invalid_placement",
  "invalid_ports", "invalid_radio", "invalid_radios", "invalid_ranges", "invalid_setting", "invalid_thresholds", "invalid_topology",
  "inventory_changed", "inventory_in_use", "not_found", "not_loaded", "other_agent", "refused", "revision_conflict", "settings_changed",
  "settings_unavailable", "stale", "still_seen", "too_many", "unavailable", "unknown_node", "unknown_recipient",
  "unknown_source", "unreachable",
  // Home Assistant's WebSocket API.
  "home_assistant_error", "id_reuse", "not_allowed", "not_supported", "service_validation_error", "timeout",
  "unauthorized", "unknown_command", "unknown_error",
]);

/** The code of a refused request, for decisions and console lines: a known code, else `failed`. */
function requestErrorCode(error: unknown): string {
  const code = typeof error === "object" && error !== null && "code" in error ? (error as {code?: unknown}).code : undefined;
  return typeof code === "string" && KNOWN_ERROR_CODES.has(code) ? code : "failed";
}

/** The classes of errors the language and the browser raise, which a console line may name. */
const KNOWN_ERROR_CLASSES = new Set(["Error", "AggregateError", "EvalError", "RangeError", "ReferenceError", "SyntaxError",
  "TypeError", "URIError", "AbortError", "DataCloneError", "HierarchyRequestError", "InvalidStateError", "NetworkError",
  "NotFoundError", "NotSupportedError", "QuotaExceededError", "SecurityError", "TimeoutError"]);

/** The class of an error a view raised, for console lines: a known class, else `Error`, never its message. */
function errorClass(error: unknown): string {
  const name = typeof error === "object" && error !== null && "name" in error ? (error as {name?: unknown}).name : undefined;
  return typeof name === "string" && KNOWN_ERROR_CLASSES.has(name) ? name : "Error";
}

/**
 * A sentence with its `{placeholders}` filled in, in one pass: what comes from the network or from
 * a reader (an equipment's name, a Wi-Fi network's name) is written as it is, whatever it holds.
 */
function fillText(message: string, values: Record<string, string>) {
  return message.replace(/\{([a-z_]+)\}/g, (placeholder, key: string) => Object.hasOwn(values, key) ? values[key] ?? placeholder : placeholder);
}

/** The same with numbers, written as the reader's language writes them. */
function formatTopologyMessage(message: string, language: string, values: Record<string, string | number>) {
  return fillText(message, Object.fromEntries(Object.entries(values).map(([key, value]) =>
    [key, typeof value === "number" ? value.toLocaleString(language) : value])));
}

// Whether times read in 12 or 24 hours, as the reader's Home Assistant profile says
// (`locale.time_format`): "12" or "24", "system" for the device's own clock, and "language"
// (undefined here) for the default of the reader's language.
let topologyHour12: boolean | undefined;
// The time zone of the reader's profile: undefined for the device's own (see ``followTopologyTimeZone``).
let topologyTimeZone: string | undefined;

/** Follow the time format of the reader's Home Assistant profile: every time written after reads with it. */
function followTopologyTimeFormat(format: unknown) {
  const next = format === "12" ? true : format === "24" ? false : format === "system" ? deviceHour12() : undefined;
  if (next === topologyHour12) return;
  console.debug("[ha_network_center] Followed the time format of the profile: %s", String(format));
  topologyHour12 = next;
}

/** Whether the device's own clock reads in 12 hours, as Home Assistant reads it for "system". */
function deviceHour12() {
  const cycle = new Intl.DateTimeFormat(undefined, {hour: "numeric"}).resolvedOptions().hourCycle;
  return cycle === "h11" || cycle === "h12";
}

/** Date and time options with the profile's 12 or 24 hours; a format without a time is unchanged by it. */
function timeOptions<T extends Intl.DateTimeFormatOptions>(options: T): T {
  return topologyHour12 === undefined ? options : {...options, hour12: topologyHour12};
}

/** The time zone the reader's Home Assistant profile asks for: the server's, or none for the device's own. */
function profileTimeZone(hass: {locale?: {time_zone?: string}; config?: {time_zone?: string}} | undefined): string | undefined {
  return hass?.locale?.time_zone === "local" ? undefined : hass?.config?.time_zone || undefined;
}

/** Follow the time zone of the reader's Home Assistant profile: every moment written after is told in it. */
function followTopologyTimeZone(hass: Parameters<typeof profileTimeZone>[0]) {
  const next = profileTimeZone(hass);
  if (next === topologyTimeZone) return;
  console.debug("[ha_network_center] Followed the time zone of the profile: server=%s", next !== undefined);
  topologyTimeZone = next;
}

/**
 * The options of a moment (a date with its time, or a time that happened or will): the profile's
 * 12 or 24 hours and, unless the options name a time zone themselves, the profile's time zone. A
 * clock that is no moment (the "22:00" of a setting) is written with `timeOptions` alone.
 */
function momentOptions<T extends Intl.DateTimeFormatOptions>(options: T): T {
  return timeOptions("timeZone" in options || topologyTimeZone === undefined ? options : {...options, timeZone: topologyTimeZone});
}

/**
 * The first moment at which a clock of this time zone (the device's own when none is named) shows
 * "2026-12-29 08:00" or later: a time that a change of offset skips is the moment right after it.
 */
function civilMoment(clock: string, timeZone: string | undefined): Date {
  const format = new Intl.DateTimeFormat("sv-SE", {timeZone, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit"});
  const utc = Date.parse(clock.replace(" ", "T") + "Z");
  let low = utc - 86400000, high = utc + 86400000;
  while (high - low > 1) {
    const middle = Math.floor((low + high) / 2);
    if (format.format(middle) < clock) low = middle; else high = middle;
  }
  return new Date(high);
}

/** A time of day the backend writes "22:00", with the reader's 12 or 24 hours. */
function clockText(language: string, clock: string) {
  const [hours, minutes] = clock.split(":").map(Number);
  return new Date(2026, 0, 1, hours, minutes).toLocaleTimeString(language, timeOptions({hour: "2-digit", minute: "2-digit"}));
}

// The formats of the moments written this minute. One costs far more to build than to use, and a
// list can write hundreds of moments; kept for a minute, it follows a device that changes time zone.
const momentFormats = new Map<string, Intl.DateTimeFormat>();
let momentFormatsMinute = 0;

/** The format of a moment in one language with these options, built once a minute at most. */
function momentFormat(language: string, options: Intl.DateTimeFormatOptions): Intl.DateTimeFormat {
  const minute = Math.floor(Date.now() / 60000), key = language + JSON.stringify(options);
  if (minute !== momentFormatsMinute) momentFormats.clear();
  momentFormatsMinute = minute;
  const format = momentFormats.get(key) ?? new Intl.DateTimeFormat(language, options);
  momentFormats.set(key, format);
  return format;
}

// One way to write a moment across the panel: the time alone today, the day and month this
// year, the full date otherwise, always with the time. A time zone, when given, is the one
// the days are told in (the Home Assistant time zone for what the backend dates).
function formatTopologyMoment(language: string, milliseconds: number, timeZone: string | undefined = topologyTimeZone): string {
  const at = new Date(milliseconds), now = new Date();
  const day = (date: Date) => momentFormat("en", {timeZone}).format(date);
  const year = (date: Date) => momentFormat("en", {timeZone, year: "numeric"}).format(date);
  const options: Intl.DateTimeFormatOptions = day(at) === day(now) ? {timeStyle: "short"}
    : year(at) === year(now) ? {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"}
    : {dateStyle: "medium", timeStyle: "short"};
  return momentFormat(language, timeOptions({...options, timeZone})).format(at);
}

// A moment near today told the way people say it: "today at 03:12", "tomorrow at 03:00",
// "yesterday at 21:40" (the words of the reader's language, joined by ``joiner``), else the
// panel's usual moment. The days are told in ``timeZone`` when it is given.
function formatTopologyNearMoment(language: string, milliseconds: number, joiner: string, timeZone: string | undefined = topologyTimeZone): string {
  const dayNumber = (date: Date) => {
    const parts = Object.fromEntries(momentFormat("en", {timeZone, year: "numeric", month: "numeric", day: "numeric"})
      .formatToParts(date).map(part => [part.type, Number(part.value)]));
    return Date.UTC(parts.year, parts.month - 1, parts.day) / 86400000;
  };
  const days = dayNumber(new Date(milliseconds)) - dayNumber(new Date());
  if (Math.abs(days) > 1) return formatTopologyMoment(language, milliseconds, timeZone);
  const day = new Intl.RelativeTimeFormat(language, {numeric: "auto"}).format(days, "day");
  const time = momentFormat(language, timeOptions({timeStyle: "short", timeZone})).format(new Date(milliseconds));
  return fillText(joiner, {day, time});
}

function topologyRole(count:number, locale: ReturnType<typeof topologyLocale>) {
  const text = document.createElement("span");
  text.className = "node-role";
  text.textContent = count ? locale.messages.nav_branch + " · " + count.toLocaleString(locale.language) : locale.messages.nav_leaf;
  return text;
}

/**
 * Name of one of the inventory's own sources, which are no integration: a protocol keeps
 * its name in every language, and the Wi-Fi listeners carry the name the catalogs give them.
 * Nothing for any other key. The inventory list and its day comparison both read it, so a
 * source carries one name wherever it is named.
 */
function inventorySourceLabel(m: TopologyMessages, key: string): string | undefined {
  return key === "arp" ? "ARP" : key === "dhcp" ? "DHCP" : key === "registry" ? "Home Assistant"
    : key === "wifi_listener" ? m.listeners.name : key === "agent" ? m.settings.sections.agents : undefined;
}

/**
 * Name of an evidence source as people know it: a protocol or origin the catalogs
 * name, else the title Home Assistant gives the integration, else the raw key.
 */
function originLabel(m: TopologyMessages, hass: TopologyHass | undefined, key: string) {
  const known = (m.changes.origins as Record<string, string>)[key] ?? inventorySourceLabel(m, key);
  if (known) return known;
  return providerTitle(hass, key);
}

/**
 * What a reading names as its source, as a key the catalogs or Home Assistant can name: a tracker
 * reads as the integration that publishes it, since its own name is that of the device it follows.
 */
function evidenceKey(hass: TopologyHass | undefined, source: string): string {
  if (!source.startsWith("device_tracker.")) return source;
  if (source.startsWith("device_tracker.hnc_listener_")) return "wifi_listener";
  return hass?.entities?.[source]?.platform ?? source;
}

/** The name of what a reading comes from: a known origin or an integration by its name, another entity by the name Home Assistant shows. */
function evidenceLabel(m: TopologyMessages, hass: TopologyHass | undefined, source: string): string {
  const key = evidenceKey(hass, source), friendly = key.includes(".") ? hass?.states?.[key]?.attributes?.friendly_name : undefined;
  return (m.source_labels as Record<string, string>)[key] ?? (typeof friendly === "string" ? friendly : key.includes(".") ? key : originLabel(m, hass, key));
}

// The names integrations give themselves in their manifests, read once per page.
const integrationNames = new Map<string, string>();

/**
 * Reads the names of these integrations before they are drawn. Home Assistant only gives the
 * page the titles it already needed, and a custom integration often has none: its manifest
 * names it. A key the catalogs name, an entity, a name already known or an integration that is
 * not loaded asks nothing; a refusal leaves the key in words.
 */
async function learnIntegrationNames(hass: TopologyHass, m: TopologyMessages, keys: Iterable<string>) {
  const loaded = hass.config?.components;
  const unknown = [...new Set(keys)].filter(key => !key.includes(".") && !integrationNames.has(key) && (loaded?.includes(key) ?? true)
    && !(key in m.changes.origins) && !inventorySourceLabel(m, key));
  if (!unknown.length) return;
  try {
    const manifests = await hass.callWS<{domain: string; name: string}[]>({type: "manifest/list", integrations: unknown});
    for (const manifest of manifests) integrationNames.set(manifest.domain, manifest.name);
  } catch { console.debug("[ha_network_center] Integration names unavailable"); }
}

/** The name of an information source: the Wi-Fi listeners in the reader's language, an integration as Home Assistant names it, else what the backend says. */
function networkSourceName(m: TopologyMessages, hass: TopologyHass | undefined, source: {key: string; name: string; native?: boolean}): string {
  // What Home Assistant hears by itself reads as people name it.
  const heard = source.native ? {mdns: "Bonjour (mDNS)", ssdp: "UPnP", oui: m.source_list.maker}[source.key] : undefined;
  return source.key === "wifi_listener" ? m.listeners.name : heard
    || (!source.native && (integrationNames.get(source.key) || hass?.localize?.("component." + source.key + ".title"))) || source.name;
}

/** The name of an integration: the one Home Assistant gives, else that of its manifest, else the one its makers use, else its key in words. */
function providerTitle(hass: TopologyHass | undefined, key: string) {
  return hass?.localize?.(`component.${key}.title`) || integrationNames.get(key)
    || ({tplink_router: "TP-Link Router", nmap_tracker: "Nmap Tracker", dlna_dmr: "DLNA Digital Media Renderer",
      mdns: "mDNS", netbios: "NetBIOS", snmp: "SNMP"} as Record<string, string>)[key] || key.replaceAll("_", " ");
}
