// The Wi-Fi listeners whose version differs from the integration's: what the panel says of each,
// and the image to install.

/** One listener on another version, as the snapshot lists it. */
interface ListenerVersion {
  id: string;
  name?: string | null;
  version: string;
  gap: "older" | "newer";
}

/** The image of the listener released with each version of the integration. */
const listenerImage = "ghcr.io/fbonelle/ha-network-center-listener";
/** How to update a listener, in the guide of the reader's language when there is one. */
const listenerUpdateGuide = {
  en: "https://github.com/fbonelle/ha_network_center/blob/main/listener/README.md#update-the-listener",
  fr: "https://github.com/fbonelle/ha_network_center/blob/main/listener/README.fr.md#mettre-à-jour-lécouteur",
};

/** The listeners older than the integration, or newer, in the order of the reader. */
function listenersOff(snapshot: Snapshot, gap: ListenerVersion["gap"], language: string): ListenerVersion[] {
  return (snapshot.listener_versions ?? []).filter(item => item.gap === gap)
    .sort((a, b) => (a.name ?? "").localeCompare(b.name ?? "", language, {numeric: true}));
}

/** One sentence per version: the listeners that are on it, and the version of the integration. */
function listenerVersionText(messages: TopologyMessages, language: string, versions: ListenerVersion[], integration: string): string {
  const words = messages.listeners;
  const byVersion = new Map<string, string[]>();
  for (const item of versions) byVersion.set(item.version, [...byVersion.get(item.version) ?? [], item.name || words.unnamed]);
  return [...byVersion].map(([version, names]) => pluralText(pluralForms(words, "update_text"), language, names.length)
    .replace("{version}", version).replace("{integration}", integration)
    .replace("{names}", () => listText(language, names))).join(" ");
}

/** The version of a listener in the network sources, with what to do when it differs. */
function listenerVersionLine(messages: TopologyMessages, version: string | undefined, gap: ListenerVersion["gap"] | undefined, integration: string): string {
  if (!version) return "";
  const words = messages.listeners;
  return (gap === "older" ? words.version_older : gap === "newer" ? words.version_newer : words.version)
    .replace("{integration}", integration).replace("{version}", () => version);
}

/**
 * Copy a text: the clipboard of the browser, else, on a page it does not trust (Home Assistant
 * over plain http), a selection copied the older way. False when neither is allowed.
 */
async function copyText(text: string, near: HTMLElement): Promise<boolean> {
  try {
    if (navigator.clipboard) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Refused: the older way may still be allowed.
  }
  const area = document.createElement("textarea"), focused = near.getRootNode() as Document | ShadowRoot;
  const before = focused.activeElement;
  area.value = text;
  area.readOnly = true;
  area.className = "nc-copy-source";
  near.append(area);
  area.select();
  const copied = document.execCommand("copy");
  area.remove();
  if (before instanceof HTMLElement) before.focus({preventScroll: true});
  return copied;
}
