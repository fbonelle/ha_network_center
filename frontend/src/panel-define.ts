// Custom elements and Lovelace card entries, defined once every part of the panel is attached.
// internal: defined for the sidebar panel only, not offered in the card picker
// (the tabbed card already opens on the overview).
const topologyElements: ReadonlyArray<{ type: string; view?: TopologyView; panel?: true; internal?: true }> = [
  { type: "network-center-overview-card" },
  { type: "network-center-home-card", view:"overview", internal: true },
  { type: "network-center-explorer-card", view:"explorer" },
  { type: "network-center-constellation-card", view:"network_map" },
  { type: "network-center-tree-card", view: "topology" },
  { type: "network-center-diagram-card", view: "diagram" },
  { type: "network-center-wifi-card", view: "wifi" },
  { type: "network-center-incidents-card", view: "incidents" },
  { type: "network-center-conflicts-card", view:"conflicts" },
  { type: "ha-network-center-panel", panel: true },
];

const cardGuideUrl = "https://github.com/fbonelle/ha_network_center/blob/main/docs/cards.md";

for (const { type, view, panel, internal } of topologyElements) {
  if (!customElements.get(type)) {
    customElements.define(type, class extends LanTopologyView {
      constructor() { super(panel === true, view); }
      static getConfigElement() { return document.createElement("ha-network-center-editor"); }
      static getStubConfig() { return {}; }
    });
  }
  if (panel || internal || typeof window === "undefined") continue;
  const registry = window as Window & { customCards?: Array<{ type: string; name: string; description?: string;
    preview?: boolean; documentationURL?: string }> };
  const cards = registry.customCards ??= [];
  if (!cards.some((card) => card.type === type)) {
    cards.push({
      type,
      get name() {
        const { messages } = topologyLocale(document.documentElement.lang || navigator.language);
        return `${messages.ha_network_center} · ${view ? topologyViewLabel(view, messages) : messages.overview}`;
      },
      get description() {
        const { messages } = topologyLocale(document.documentElement.lang || navigator.language);
        return (messages.card_descriptions as Record<string, string>)[view ?? "overview"];
      },
      preview: true,
      documentationURL: cardGuideUrl,
    });
  }
}
