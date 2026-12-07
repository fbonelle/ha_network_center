type LocalizedMessages<T> = {
  readonly [Key in keyof T]: T[Key] extends string ? string : LocalizedMessages<T[Key]>;
};
type TopologyMessages = Omit<LocalizedMessages<typeof topologyMessagesEn>, "hidden_devices"> & {
  readonly hidden_devices: Partial<Record<Intl.LDMLPluralRule, string>> & { readonly other: string };
};

const topologyLanguages: ReadonlyMap<string, TopologyMessages> = new Map<string, TopologyMessages>([
  ["ca", topologyMessagesCa],
  ["de", topologyMessagesDe],
  ["en", topologyMessagesEn],
  ["es", topologyMessagesEs],
  ["fr", topologyMessagesFr],
  ["it", topologyMessagesIt],
  ["nl", topologyMessagesNl],
]);

function topologyLocale(preferredLanguage?: string): { language: string; messages: TopologyMessages } {
  if (preferredLanguage) {
    try {
      const locale = new Intl.Locale(preferredLanguage.replaceAll("_", "-"));
      const messages = topologyLanguages.get(locale.language);
      if (messages) return { language: locale.toString(), messages };
    } catch (error) {
      if (!(error instanceof RangeError)) throw error;
    }
  }
  return { language: "en", messages: topologyMessagesEn };
}

// The code of a refused Home Assistant request, for console warnings: a short word chosen by
// the backend (unavailable, not_found, revision_conflict…), never a message that could quote data.
function requestErrorCode(error: unknown): string {
  const code = typeof error === "object" && error !== null && "code" in error ? (error as {code?: unknown}).code : undefined;
  return typeof code === "string" && /^[a-z_]{1,40}$/.test(code) ? code : "failed";
}

function formatTopologyMessage(message: string, language: string, values: Record<string, string | number>) {
  return message.replace(/\{([a-z_]+)\}/g, (placeholder, key: string) => {
    const value = Object.hasOwn(values, key) ? values[key] : undefined;
    return typeof value === "number" ? value.toLocaleString(language) : value ?? placeholder;
  });
}

// One way to write a moment across the panel: the time alone today, the day and month this
// year, the full date otherwise, always with the time. A time zone, when given, is the one
// the days are told in (the Home Assistant time zone for what the backend dates).
function formatTopologyMoment(language: string, milliseconds: number, timeZone?: string): string {
  const at = new Date(milliseconds), now = new Date();
  const day = (date: Date) => date.toLocaleDateString("en", {timeZone});
  const year = (date: Date) => date.toLocaleDateString("en", {timeZone, year: "numeric"});
  const options: Intl.DateTimeFormatOptions = day(at) === day(now) ? {timeStyle: "short"}
    : year(at) === year(now) ? {day: "numeric", month: "short", hour: "2-digit", minute: "2-digit"}
    : {dateStyle: "medium", timeStyle: "short"};
  return at.toLocaleString(language, {...options, timeZone});
}

function topologyRole(count:number, locale: ReturnType<typeof topologyLocale>) {
  const text = document.createElement("span");
  text.className = "node-role";
  text.textContent = count ? locale.messages.nav_branch + " · " + count.toLocaleString(locale.language) : locale.messages.nav_leaf;
  return text;
}

/**
 * Name of an evidence source as people know it: a protocol or origin the catalogs
 * name, else the title Home Assistant gives the integration, else the raw key.
 */
function originLabel(m: TopologyMessages, hass: TopologyHass | undefined, key: string) {
  const known = (m.changes.origins as Record<string, string>)[key];
  if (known) return known;
  const title = hass?.localize?.(`component.${key}.title`);
  return title || key;
}
