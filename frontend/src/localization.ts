type LocalizedMessages<T> = {
  readonly [Key in keyof T]: T[Key] extends string ? string : LocalizedMessages<T[Key]>;
};
type TopologyMessages = Omit<LocalizedMessages<typeof topologyMessagesEn>, "hidden_devices"> & {
  readonly hidden_devices: Partial<Record<Intl.LDMLPluralRule, string>> & { readonly other: string };
};

// English is the fallback and comes with the bundle. Each other language is a script served
// beside it, loaded when a reader first needs it: a reader downloads one language, not seven.
const topologyLanguages = new Map<string, TopologyMessages>([["en", topologyMessagesEn]]);
const topologyCatalogLanguages: readonly string[] = ["ca", "de", "es", "fr", "it", "nl"];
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
    const language = new Intl.Locale(preferredLanguage.replaceAll("_", "-")).language;
    return topologyCatalogLanguages.includes(language) ? language : undefined;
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
      const messages = topologyLanguages.get(locale.language);
      if (messages) return { language: locale.toString(), messages };
      // Asked before its script arrived (the card picker names the cards): English now, the language next time.
      void topologyCatalogPending(preferredLanguage);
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
