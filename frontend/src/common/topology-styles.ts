// Equipment icons, status pills and the stylesheet shared by every card and the panel.

const networkIcons: Record<string, string> = {
  internet: "mdi:web", gateway: "mdi:router-network", router: "mdi:router-wireless",
  switch: "mdi:ethernet", access_point: "mdi:access-point", server: "mdi:server",
  observer: "mdi:lan-connect", device: "mdi:devices",
};

function equipmentIcon(kind = "device", override?: string | null) {
  const icon = document.createElement("ha-icon");
  icon.setAttribute("icon", override || networkIcons[kind] || networkIcons.device);
  icon.setAttribute("aria-hidden", "true");
  return icon;
}

// Decorative constellation drawn behind the card header. It carries no information, so it is
// hidden from assistive technologies and never intercepts pointer events.
function headerIllustration() {
  const namespace = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(namespace, "svg");
  svg.setAttribute("class", "card-illustration");
  svg.setAttribute("viewBox", "0 0 480 96");
  svg.setAttribute("preserveAspectRatio", "xMaxYMid slice");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  const links = document.createElementNS(namespace, "path");
  links.setAttribute("class", "illustration-links");
  links.setAttribute("d", "M196 30 L248 52 L300 26 L352 58 L404 34 L456 54 M248 52 L272 80 M352 58 L368 84 M404 34 L424 12");
  svg.append(links);
  for (const [x, y, r] of [[196,30,3],[248,52,4],[300,26,3],[352,58,4],[404,34,3],[456,54,3.5],[272,80,2.5],[368,84,2.5],[424,12,2.5]]) {
    const node = document.createElementNS(namespace, "circle");
    node.setAttribute("class", "illustration-node");
    node.setAttribute("cx", String(x));
    node.setAttribute("cy", String(y));
    node.setAttribute("r", String(r));
    svg.append(node);
  }
  return svg;
}

// Every status bubble of every view, for one health value: list rows, explorer, overview
// and infrastructure rows, Wi-Fi tiles, constellation and schematic nodes, status pills, the
// access points of the overview, the Internet tile of the header and the end devices of the map,
// whose dot is the bubble itself.
function statusBubbles(health: string) {
  return [
    `.device-row[data-health="${health}"] .device-label::after`,
    `:is(.explorer-row,.infrastructure-table tr,.overview-watch-item,.explorer-rail)[data-health="${health}"] .explorer-icon::after`,
    `.wifi-tile[data-health="${health}"] > .wifi-badge::after`,
    `.constellation-node[data-health="${health}"]:not(.constellation-fold,.constellation-ghost)::after`,
    `.diagram-node[data-state="${health}"] .diagram-dot`,
    `.status-pill[data-health="${health}"]::before`,
    `.overview-point[data-health="${health}"] .overview-point-name::before`,
    `.header-tile[data-health="${health}"] > strong::before`,
    `.graph-stage:not([data-many],[data-searching],[data-lit]) .graph-node[data-health="${health}"]:not([data-hub],[aria-current]) .graph-dot`,
  ];
}

// One rule per motion. Pseudo-elements cannot sit inside :is(), so every bubble
// selector is written out behind the animation switches of the card.
function statusMotionRule(healths: string[], animation: string) {
  const guard = ":host(:not([data-no-animation]):not([data-no-status]))";
  return healths.flatMap(statusBubbles).map(selector => `${guard} ${selector}`).join(",\n    ") + ` {animation:${animation}}`;
}

// One motion per status, so a glance tells them apart: healthy devices breathe
// slowly, a pending check blinks, an absent device sends out a red ring, a device
// cut off upstream pulses its outline, maintenance breathes faster and quiet states
// only fade. All loops divide 12 s and stop with the animation switches and the
// reduced-motion preference.
const statusMotion = `
  @keyframes lt-breathe {50%{opacity:var(--lt-breath,.45)}}
  @keyframes lt-blink {50%{opacity:.2}}
  @keyframes lt-fade {50%{opacity:.6}}
  @keyframes lt-ring {0%,100%{box-shadow:0 0 0 0 color-mix(in srgb,var(--topology-critical) 45%,transparent)}
    50%{box-shadow:0 0 0 3px color-mix(in srgb,var(--topology-critical) 45%,transparent)}}
  @media (prefers-reduced-motion:no-preference) {
    ${statusMotionRule(["online", "ok"], "lt-breathe 6s ease-in-out infinite")}
    ${statusMotionRule(["pending"], "lt-blink 1.2s ease-in-out infinite")}
    ${statusMotionRule(["offline", "down"], "lt-alert 2.4s ease-out infinite")}
    ${statusMotionRule(["unreachable", "degraded"], "lt-ring 3s ease-in-out infinite")}
    ${statusMotionRule(["maintenance"], "lt-breathe 4s ease-in-out infinite")}
    ${statusMotionRule(["sleeping", "powered_off", "away", "unknown"], "lt-fade 12s ease-in-out infinite")}
  }
`;

const statusStyles = `
  .status-pill {--tone:var(--secondary-text-color,GrayText);display:inline-flex;align-items:center;
    gap:6px;padding:3px 9px;border-radius:999px;font-size:var(--nc-font-s);line-height:1.5;font-weight:600;
    color:color-mix(in srgb,var(--tone) 56%,var(--primary-text-color,CanvasText));
    background:color-mix(in srgb,var(--tone) 13%,var(--ha-card-background,var(--card-background-color,Canvas)))}
  .status-pill::before {content:"";width:7px;height:7px;border-radius:50%;flex:none;background:var(--tone)}
  .status-pill:is([data-health="ok"],[data-health="online"]) {--tone:var(--success-color,#34815b)}
  .status-pill:is([data-health="critical"],[data-health="offline"],[data-health="down"],[data-health="unreachable"]) {--tone:var(--error-color,#b94444)}
  .status-pill:is([data-health="degraded"],[data-health="normal"]) {--tone:var(--warning-color,#b17822)}
`;

/** Writes facts separated by points, each of which moves whole to the next line rather than being broken in two. */
function writeParts(target: HTMLElement, text: string) {
  const parts = text.split(" · ");
  target.replaceChildren(...parts.flatMap((part, index) => {
    const piece = document.createElement("span");
    piece.className = "nc-part";
    piece.textContent = part;
    return index ? [document.createTextNode(" · "), piece] : [piece];
  }));
}

/** Writes the name of an equipment. One still named by its MAC address breaks between two pairs, never inside one. */
function writeName(target: HTMLElement, name: string) {
  target.replaceChildren(...(/^(?:[\da-f]{2}:){5}[\da-f]{2}$/i.test(name)
    ? name.split(/(?<=:)/).flatMap((pair, index) => index ? [document.createElement("wbr"), pair] : [pair]) : [name]));
}

function statusPill(state: string, text: string) {
  const pill = document.createElement("span");
  pill.className = "status-pill";
  pill.dataset.health = state;
  pill.textContent = text;
  return pill;
}


// Visual layer shared by every card and the sidebar panel: one accent drawn from the Home Assistant theme
// (teal by default), surfaces raised with light tints instead of borders, round
// tinted icon badges carrying a status dot, and status words shown only when a
// device needs attention. Loaded last, it refines the structural rules above
// without changing any behaviour.
const designStyles = `
  /* Home Assistant draws an icon a moment after it is asked: it has its place before, so that a page
     keeps its heights, and what a reader has in view its place, from one drawing to the next. */
  ha-icon {min-width:var(--mdc-icon-size,24px);min-height:var(--mdc-icon-size,24px)}
  :host {
    /* One type scale, taken from Home Assistant's own sizes: secondary text, body, titles, headline. */
    --nc-font-s:var(--ha-font-size-s,12px);
    --nc-font-m:var(--ha-font-size-m,14px);
    --nc-font-l:var(--ha-font-size-l,16px);
    --nc-font-xl:var(--ha-font-size-xl,20px);
    --topology-accent:var(--network-center-accent,var(--teal-color,#009688));
  }
  /* Home Assistant theme colours: the theme's primary colour becomes the accent. */
  :host([data-appearance="home_assistant"]) {
    --topology-accent:var(--network-center-accent,var(--primary-color,#03a9f4));
  }
  :host {
    --lt-accent-ink:color-mix(in srgb,var(--topology-accent) 58%,var(--primary-text-color,CanvasText));
    --lt-raised:color-mix(in srgb,var(--primary-text-color,CanvasText) 5%,var(--topology-surface));
    --lt-raised-hover:color-mix(in srgb,var(--primary-text-color,CanvasText) 9%,var(--topology-surface));
    --lt-tone-network:var(--info-color,#039be5);
    --lt-tone-server:var(--purple-color,#926bc7);
    --lt-tone-device:var(--secondary-text-color,GrayText);
    --lt-tone-unconfirmed:#d76bc3;
    /* The same tone for words: mixed with the body text, as the warning tone is, so that it
       reads at 4.5:1 or more on the light and the dark themes. */
    --lt-tone-unconfirmed-ink:color-mix(in srgb,var(--lt-tone-unconfirmed) 55%,var(--primary-text-color,#212121));
    --lt-radius:var(--ha-card-border-radius,16px);
    border-radius:var(--lt-radius);
  }
  [data-health="sleeping"],[data-health="powered_off"],[data-health="away"],[data-health="unknown"] {--status-tone:var(--disabled-text-color,#8a8f95)}
  [data-health="maintenance"] {--status-tone:var(--lt-tone-network)}
  :is(.device-row,.wifi-tile,.diagram-node,.explorer-row) {--lt-tone:var(--lt-tone-device)}
  :is(.device-row,.wifi-tile,.diagram-node,.explorer-row):is([data-kind="internet"],[data-kind="gateway"],[data-kind="router"],[data-kind="switch"],[data-kind="access_point"]) {--lt-tone:var(--lt-tone-network)}
  :is(.device-row,.wifi-tile,.diagram-node,.explorer-row):is([data-kind="server"],[data-kind="observer"]) {--lt-tone:var(--lt-tone-server)}

  /* Illustrated header: accent-tinted band, constellation, status-coloured badge. */
  .card-header {position:relative;overflow:hidden;isolation:isolate;min-height:72px;border-bottom:0;
    background:color-mix(in srgb,var(--topology-accent) 20%,var(--topology-surface))}
  .card-illustration {flex:1 1 0;width:0;min-width:0;max-width:480px;height:46px;pointer-events:none}
  @container (max-width:720px) {.card-illustration {display:none}}
  .card-title {min-inline-size:0;overflow-wrap:anywhere}
  @container (min-width:561px) {
    .card-header {flex-wrap:nowrap}
    /* The tiles may wrap but never shrink below one tile: shrinking further let them spill over the title. */
    .card-header > p:not([hidden]) {flex:0 1 auto;min-inline-size:min-content;max-inline-size:48%;align-self:flex-start;margin-inline-start:auto}
  }
  @container (max-width:560px) {
    .card-header > p:not([hidden]) {margin-inline-start:auto;justify-content:flex-end}
    .card-header small {text-align:end}
  }
  .illustration-links {fill:none;stroke:var(--topology-accent);stroke-opacity:.5;stroke-width:1.2}
  .illustration-node {fill:var(--lt-accent-ink);opacity:.85}
  .card-title h2 {font-size:var(--nc-font-l);font-weight:500;letter-spacing:0}
  .card-signal {width:48px;height:48px;background:var(--status-tone,var(--topology-accent));
    color:color-mix(in srgb,#000 78%,var(--status-tone,var(--topology-accent)));
    box-shadow:0 0 0 6px color-mix(in srgb,var(--status-tone,var(--topology-accent)) 24%,transparent)}
  .card-signal::after {display:none}
  .card-signal ha-icon {--mdc-icon-size:24px}
  .card-header .status-pill {color:var(--primary-text-color,CanvasText);
    background:color-mix(in srgb,var(--topology-surface) 58%,transparent)}
  .card-header small {color:color-mix(in srgb,var(--primary-text-color,CanvasText) 72%,transparent)}
  @keyframes lt-twinkle {50%{opacity:.35}}
  .illustration-node:nth-of-type(3n) {animation:lt-twinkle 12s ease-in-out infinite}
  .illustration-node:nth-of-type(3n+1) {animation:lt-twinkle 12s ease-in-out 4s infinite}
  :host([data-no-animation]) .illustration-node {animation:none}
  @media (prefers-reduced-motion:reduce) {.illustration-node {animation:none}}

  /* Text tabs underlined by the accent. */
  nav {gap:0;flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none;border-bottom:1px solid var(--divider-color);margin-bottom:16px}
  nav::-webkit-scrollbar {display:none}
  nav button,nav button[aria-pressed="true"] {flex:none;border:0;border-bottom:2px solid transparent;border-radius:0;
    padding:12px 16px;min-height:44px;background:transparent;color:var(--secondary-text-color);font-weight:500;white-space:nowrap}
  @container(max-width:430px) {nav button,nav button[aria-pressed="true"] {padding-inline:8px}}
  nav button:hover {color:var(--primary-text-color,CanvasText);background:transparent}
  nav button[aria-pressed="true"] {color:var(--primary-text-color,CanvasText);border-bottom-color:var(--topology-accent)}

  /* Controls: pill search, rounded selects and tinted buttons. */
  /* Fields keep a visible outline: on a raised surface the fill alone disappears. */
  input:not([type="checkbox"]):not([type="radio"]),select,textarea {font:inherit;color:inherit;
    background:var(--lt-raised);border:1px solid color-mix(in srgb,var(--primary-text-color,CanvasText) 24%,transparent);border-radius:12px}
  input:not([type="checkbox"]):not([type="radio"]),select {min-height:40px;padding:0 12px}
  /* A long option (an entity name) must not widen its form past a phone screen. */
  select {max-width:100%}
  input[type="search"] {border-radius:20px;padding:0 16px}
  textarea {padding:12px}
  /* A frame around a control keeps clear of what the control holds, and is never cut: a field takes it
     on its own border, a box or a radio button, too small for it, around it. */
  :is(input,select,textarea):focus-visible {outline:2px solid var(--topology-accent);outline-offset:-2px}
  input:where([type="checkbox"],[type="radio"]):focus-visible {outline-offset:1px}
  /* Plain action buttons only: buttons with a class keep their own component styling. */
  button:where(:not([class])) {border:0;border-radius:18px;min-height:36px;padding:8px 14px;font-weight:500;cursor:pointer;
    color:var(--lt-accent-ink);background:color-mix(in srgb,var(--topology-accent) 15%,transparent)}
  button:where(:not([class])):hover {background:color-mix(in srgb,var(--topology-accent) 23%,transparent)}
  button:disabled {opacity:.5;cursor:default}
  button:where(:not([class]))[aria-pressed="true"] {color:color-mix(in srgb,#000 80%,var(--topology-accent));
    background:var(--topology-accent)}
  .search-match {box-shadow:inset 0 0 0 2px var(--topology-accent)}
  [data-incident-state][aria-pressed="true"] {color:color-mix(in srgb,#000 80%,var(--topology-accent));background:var(--topology-accent)}

  /* Topology list: quiet rows, tinted badges, status dot, chevron toggles. */
  .card-tree ul {border-inline-start:1px solid color-mix(in srgb,var(--divider-color) 70%,transparent);margin-inline-start:22px;padding-inline-start:8px}
  .card-tree li {margin:2px 0}
  .device-row {min-height:44px;gap:8px;padding:2px 6px;border:0;border-radius:12px;background:transparent}
  .device-row:hover {background:var(--lt-raised)}
  .device-row:not(:has(> button[data-tree-control^="branch:"])) {padding-inline-start:42px}
  .device-row button.device-label {position:relative;padding:4px;font-weight:500;color:inherit;background:transparent}
  .device-row button.device-label:hover {background:transparent}
  .device-row button.device-label[aria-pressed="true"] {background:transparent;color:var(--lt-accent-ink)}
  .device-label > ha-icon {--mdc-icon-size:18px;display:inline-flex;flex:none;box-sizing:border-box;width:32px;height:32px;padding:7px;color:var(--lt-tone);
    background:color-mix(in srgb,var(--lt-tone) 16%,transparent)}
  .device-label::after {content:"";position:absolute;inset-inline-start:26px;top:calc(50% + 6px);box-sizing:border-box;
    width:10px;height:10px;border-radius:50%;border:2px solid var(--topology-surface);background:var(--status-tone,var(--topology-wire))}
  .device-row:hover .device-label::after {border-color:var(--lt-raised)}
  .device-row > .status-pill[data-health="online"] {display:none}
  .device-row > .radio-band {border:0;background:transparent;padding:0;font-weight:400;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .device-row > small {color:var(--secondary-text-color)}
  .device-row > button[data-tree-control^="branch:"] {display:grid;place-items:center;flex:none;width:28px;height:28px;min-width:28px;min-height:28px;
    padding:0;border-radius:50%;font-size:0;color:var(--secondary-text-color);background:transparent}
  .device-row > button[data-tree-control^="branch:"]:hover {background:var(--lt-raised-hover)}
  .device-row > button[data-tree-control^="branch:"]::before {content:"";width:7px;height:7px;
    border-inline-end:2px solid currentColor;border-block-end:2px solid currentColor;transform:translateY(-2px) rotate(45deg)}
  .device-row > button[data-tree-control^="branch:"][aria-expanded="false"]::before {transform:translateX(-2px) rotate(-45deg)}
  /* A network group is a collapsible row of the tree, with the count of its members. */
  .network-group summary {display:flex;align-items:center;gap:8px;min-height:40px;padding:4px 8px;border-radius:10px;
    font-size:var(--nc-font-m);font-weight:500;color:var(--primary-text-color)}
  .network-group summary small {padding:1px 8px;border-radius:10px;font-weight:500;color:var(--secondary-text-color);background:var(--lt-raised)}
  .network-group summary:hover {background:var(--lt-raised-hover)}
  .device-row button.device-label {display:flex;flex:1 1 auto;min-width:0}
  .device-label-text {flex:1;min-width:0;max-width:none;display:flex;flex-direction:column;gap:1px}
  .device-label-name {overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .device-label-sub {font-size:var(--nc-font-s);font-weight:400;color:var(--secondary-text-color);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .device-row > :is(.radio-band,.status-pill) {flex:none}
  @container (max-width:520px) {
    .card-tree ul {margin-inline-start:13px;padding-inline-start:4px}
    .device-row:not(:has(> button[data-tree-control^="branch:"])) {padding-inline-start:38px}
    .device-row > .radio-band {display:none}
    /* Deep in a branch, a long status goes under the name instead of taking its place,
       and the name stays beside the control that folds its branch. */
    .device-row {flex-wrap:wrap}
    .device-row button.device-label {flex-basis:min(120px,calc(100% - 36px))}
    .device-row > .status-pill {margin-inline-start:auto}
  }

  /* Wi-Fi: fixed-height tiles, one status line, status words only for exceptions. */
  .scroll-list > h3 {font-size:var(--nc-font-m);font-weight:500;margin:16px 4px 10px}
  .scroll-list > h3:first-child {margin-top:4px}
  /* Wide enough for a MAC address and its band, whole, on the second line. */
  .wifi-tiles {grid-template-columns:repeat(auto-fill,minmax(min(270px,100%),1fr));gap:8px}
  .wifi-tiles > li {margin:0}
  .wifi-tile,.wifi-tile[aria-pressed="true"] {display:grid;grid-template-columns:40px minmax(0,1fr);grid-template-rows:auto auto;
    column-gap:12px;row-gap:2px;align-content:center;height:64px;min-height:0;box-sizing:border-box;padding:0 14px;
    border:0;border-radius:14px;color:inherit;background:var(--lt-raised);overflow:hidden;font-weight:400}
  .wifi-tile:hover {background:var(--lt-raised-hover)}
  .wifi-tile[aria-pressed="true"] {box-shadow:inset 0 0 0 2px var(--topology-accent)}
  .wifi-tile:is([data-health="offline"],[data-health="unreachable"]) {background:color-mix(in srgb,var(--topology-critical) 13%,var(--topology-surface))}
  .wifi-tile > .wifi-badge {grid-row:1 / 3;position:relative;width:40px;height:40px;color:var(--lt-tone);
    background:color-mix(in srgb,var(--lt-tone) 16%,transparent)}
  .wifi-tile > .wifi-badge::after {content:"";position:absolute;inset-inline-end:-1px;bottom:-1px;box-sizing:border-box;
    width:11px;height:11px;border-radius:50%;border:2px solid var(--topology-surface);background:var(--status-tone,var(--topology-wire))}
  .wifi-tile strong {display:flex;flex-wrap:nowrap;align-items:center;gap:8px;min-width:0;font-weight:500;font-size:var(--nc-font-m)}
  .wifi-name {min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  /* The address reads whole; a band in many words ("unknown band") gives way beside it. */
  .wifi-line .radio-band {display:block;flex:0 1000 auto;min-width:3ch;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
    border:0;padding:0;background:transparent;font-weight:400;font-size:inherit;color:inherit}
  .wifi-line .radio-band::before,.wifi-line .status-pill:not([data-health="online"]) + small::before {content:"·";margin-inline-end:6px}
  .wifi-line .status-pill[data-health="online"] + .radio-band::before {content:none}
  .wifi-line .radio-band > ha-icon {display:none}
  .wifi-line {display:flex;align-items:center;gap:6px;min-width:0;overflow:hidden;white-space:nowrap;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .wifi-line small {flex:0 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis;font-size:inherit}
  /* A tile that shows its state (offline, asleep…) keeps its address beside it; its band is in the
     record, unless it has no address to show. */
  .wifi-line .status-pill:not([data-health="online"]) ~ small ~ .radio-band {display:none}
  .wifi-line .status-pill {flex:none;padding:0;font-size:inherit;background:transparent}
  .wifi-line .status-pill::before {display:none}
  .wifi-line .status-pill[data-health="online"] {display:none}

  /* Diagram, explorer and map: tinted badges by kind, softer frames and wires. */
  .diagram-viewport {border:0;border-radius:var(--lt-radius)}
  .diagram-node .diagram-kind {color:var(--lt-tone);background:color-mix(in srgb,var(--lt-tone) 16%,var(--topology-surface))}
  .diagram-node .diagram-kind > ha-icon {color:var(--lt-tone)}
  .diagram-wires path {stroke:var(--speed-tone,color-mix(in srgb,var(--secondary-text-color) 55%,transparent))}
  .diagram-wires rect.diagram-cluster {fill:color-mix(in srgb,var(--primary-text-color,CanvasText) 3%,transparent);
    stroke:color-mix(in srgb,var(--secondary-text-color) 40%,transparent);stroke-width:1.2}
  .diagram-wires rect.diagram-cluster:is([data-medium="wifi"],[data-medium="mesh"],[data-medium="mixed"]) {stroke-dasharray:6 5}

  ${statusMotion}
  /* Motion: view transitions, status-change highlight, attention pulse, hover feedback.
     Loops use durations dividing 12 s; every animation respects the card switches
     and the reduced-motion preference. */
  @keyframes lt-view-in {from{opacity:.35;transform:translateY(6px)}}
  @keyframes lt-changed {0%{box-shadow:0 0 0 0 color-mix(in srgb,var(--status-tone,var(--topology-accent)) 55%,transparent)}
    100%{box-shadow:0 0 0 12px transparent}}
  @keyframes lt-alert {0%{box-shadow:0 0 0 0 color-mix(in srgb,var(--topology-critical) 60%,transparent)}
    70%,100%{box-shadow:0 0 0 6px transparent}}
  @keyframes lt-halo {50%{box-shadow:0 0 0 10px color-mix(in srgb,var(--status-tone,var(--topology-accent)) 12%,transparent)}}
  .view-enter {animation:lt-view-in .24s ease-out}
  [data-changed] {animation:lt-changed 1.6s ease-out}
  .card-header:is([data-health="degraded"],[data-health="down"],[data-health="critical"]) .card-signal {animation:lt-halo 3s ease-in-out infinite}
  .device-row,.wifi-tile,.explorer-row,.incident-row,nav button,.administration > details {
    transition:background-color .15s ease,box-shadow .15s ease,transform .15s ease,color .15s ease,border-color .2s ease}
  .wifi-tile:hover {transform:translateY(-1px);box-shadow:0 4px 12px rgba(0,0,0,.18)}
  :host([data-no-navigation]) .view-enter,:host([data-no-animation]) .view-enter {animation:none}
  :host([data-no-status]) [data-changed],:host([data-no-status]) .device-label::after,
  :host([data-no-status]) .wifi-badge::after,:host([data-no-status]) .card-signal,
  :host([data-no-animation]) [data-changed],:host([data-no-animation]) .device-label::after,
  :host([data-no-animation]) .wifi-badge::after,:host([data-no-animation]) .card-signal {animation:none}
  :host([data-no-animation]) .wifi-tile:hover {transform:none}
  @media (prefers-reduced-motion:reduce) {
    .view-enter,[data-changed],.device-label::after,.wifi-badge::after,.card-signal {animation:none}
    .wifi-tile:hover {transform:none}
  }

  /* Classic header (illustration: false) and status labels for every device. */
  .card-header.plain {background:var(--topology-surface);border-bottom:1px solid var(--divider-color)}
  .card-header.plain .card-illustration {display:none}
  :host([data-all-status-labels]) :is(.device-row > .status-pill,.wifi-line .status-pill)[data-health="online"] {display:inline-flex}
  :host([data-all-status-labels]) .wifi-line .status-pill[data-health="online"] + small::before {content:"·";margin-inline-end:6px}
  :host([data-all-status-labels]) .wifi-line .status-pill[data-health="online"] + .radio-band::before {content:"·"}

  /* Explorer: a column browser. One column per level of the selected path, older
     levels folded into rails, the selected row tinted with the accent. */
  .explorer {container-type:inline-size;display:flex;flex-direction:column;gap:10px;padding:4px}
  .explorer-path {position:sticky;top:-4px;z-index:2;display:flex;flex-wrap:wrap;align-items:center;gap:2px 4px;
    padding-block:4px;background:var(--topology-surface)}
  .explorer-path button {position:relative;display:inline-flex;align-items:center;border:0;background:transparent;
    color:var(--secondary-text-color);font:inherit;font-size:var(--nc-font-s);min-height:32px;padding:4px 10px;border-radius:16px;cursor:pointer;max-width:100%}
  /* Narrow cards keep the path on one line, scrolled to its end, instead of wrapping it. */
  @container (max-width:520px) {
    .explorer-path {flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none}
    .explorer-path::-webkit-scrollbar {display:none}
    .explorer-path button {flex:none;max-width:12rem}
  }
  .explorer-path button > span {overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .explorer-path button + button {margin-inline-start:14px}
  .explorer-path button + button::before {content:"›";position:absolute;inset-inline-start:-12px;color:var(--secondary-text-color);pointer-events:none}
  .explorer-path button[aria-current] {font-weight:500;color:var(--lt-accent-ink);background:color-mix(in srgb,var(--topology-accent) 15%,transparent)}
  /* The entry animation slides a column in from the side; clip it so it never adds a scrollbar. */
  .explorer-columns {display:flex;gap:8px;align-items:flex-start;min-width:0;overflow-x:clip}
  .explorer-column {flex:1 1 0;min-width:0;display:flex;flex-direction:column;gap:2px;padding:8px 6px;box-sizing:border-box;
    border-radius:var(--lt-radius);background:var(--lt-raised)}
  .explorer-column-head {display:grid;grid-template-columns:minmax(0,1fr);align-items:center;gap:2px 6px;
    padding:2px 6px 8px;margin-bottom:4px;border-bottom:1px solid color-mix(in srgb,var(--topology-wire) 16%,transparent);outline:none}
  .explorer-column-head > * {min-width:0}
  .explorer-owner {box-sizing:border-box;min-height:24px;margin-inline:-6px;border:0;padding:3px 6px;text-align:start;background:transparent;color:inherit;cursor:pointer}
  .explorer-owner:hover {text-decoration:underline}
  .explorer-column-head :is(strong,.explorer-owner) {font-weight:500;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .explorer-column-head .radio-band {justify-self:start}
  .explorer-group {margin:10px 8px 2px;font-size:var(--nc-font-s);font-weight:500;letter-spacing:.04em;text-transform:uppercase;
    color:color-mix(in srgb,var(--warning-color,#b17822) 70%,var(--primary-text-color,#212121))}
  .explorer-row {display:flex;align-items:center;gap:10px;width:100%;min-height:48px;padding:6px 8px;box-sizing:border-box;border:0;
    border-radius:12px;background:transparent;color:var(--primary-text-color);font:inherit;text-align:start;cursor:pointer}
  .explorer-row:hover {background:var(--lt-raised-hover)}
  .explorer-row[data-on-path] {background:color-mix(in srgb,var(--topology-wire) 10%,transparent)}
  .explorer-row[aria-current] {background:color-mix(in srgb,var(--topology-accent) 18%,transparent);
    box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--topology-accent) 55%,transparent)}
  .explorer-icon {position:relative;flex:none;display:grid;place-items:center;width:32px;height:32px;border-radius:50%;
    color:var(--lt-tone);background:color-mix(in srgb,var(--lt-tone) 16%,transparent);--mdc-icon-size:18px}
  .explorer-icon::after {content:"";position:absolute;right:-1px;bottom:-1px;width:10px;height:10px;border-radius:50%;
    background:var(--status-tone,var(--disabled-text-color,#8a8f95));box-shadow:0 0 0 2px var(--lt-raised)}
  .explorer-text {flex:1;min-width:0;display:flex;flex-direction:column;gap:2px}
  /* Nothing is cut: a long name goes on to a second line, and so does what follows it. */
  .explorer-name {font-weight:500;overflow-wrap:anywhere}
  .explorer-meta {display:flex;flex-wrap:wrap;align-items:center;gap:2px 6px;min-width:0;font-size:var(--nc-font-s);color:var(--secondary-text-color);overflow-wrap:anywhere}
  .explorer-meta > span {min-width:0}
  /* A piece of a line (a speed, a count of clients) goes whole to the next one when it does not fit. */
  .nc-part {display:inline-block;max-width:100%}
  .explorer-flag[data-health="online"] ~ .explorer-address,.explorer-flag:not([data-health="online"]) ~ .explorer-about {display:none}
  .explorer-flag {flex:none}
  .explorer-flag[data-health="online"] {display:none}
  :host([data-all-status-labels]) .explorer-flag[data-health="online"] {display:inline-flex}
  .explorer-rail {flex:none;align-self:stretch;width:64px;min-height:160px;display:flex;flex-direction:column;align-items:center;gap:8px;
    padding:14px 4px;box-sizing:border-box;border:0;border-radius:var(--lt-radius);background:var(--lt-raised);color:var(--primary-text-color);
    font:inherit;cursor:pointer;--lt-tone:var(--lt-tone-device)}
  .explorer-rail:hover {background:var(--lt-raised-hover)}
  .explorer-rail:is([data-kind="internet"],[data-kind="gateway"],[data-kind="router"],[data-kind="switch"],[data-kind="access_point"]) {--lt-tone:var(--lt-tone-network)}
  .explorer-rail:is([data-kind="server"],[data-kind="observer"]) {--lt-tone:var(--lt-tone-server)}
  .explorer-rail-label {writing-mode:vertical-rl;transform:rotate(180deg);max-height:220px;overflow:hidden;text-overflow:ellipsis;
    white-space:nowrap;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .explorer-count {flex:none;display:flex;align-items:center;gap:0;font-size:var(--nc-font-s);color:var(--secondary-text-color);--mdc-icon-size:18px}
  .explorer-row[data-on-path] .explorer-count {color:var(--topology-accent)}

  .explorer-more {margin:6px 8px 2px;align-self:flex-start;border:0;border-radius:16px;padding:6px 12px;font:inherit;font-size:var(--nc-font-s);cursor:pointer;
    color:var(--topology-accent);background:color-mix(in srgb,var(--topology-accent) 12%,transparent)}
  :host([data-density="compact"]) .explorer-row {min-height:38px;padding-block:3px}
  .explorer-row[data-active-link] .explorer-icon {box-shadow:inset 0 -2px var(--topology-accent)}
  @keyframes explorer-in {from{opacity:0;transform:translateX(var(--explorer-slide,32px))}to{opacity:1;transform:none}}
  @media (prefers-reduced-motion:no-preference) {
    .explorer-row {transition:background-color .18s ease}
    .explorer-columns[data-travel="back"] {--explorer-slide:-32px}
    :host(:not([data-no-animation]):not([data-no-navigation])) .explorer-columns[data-travel]:not([data-settled]) .explorer-column {animation:explorer-in .26s cubic-bezier(.2,.8,.2,1)}
    :host(:not([data-no-animation]):not([data-no-traffic])) .explorer-row[data-active-link] .explorer-icon {animation:port-activity 3s ease-in-out infinite}
  }
  :host([data-no-animation]) .explorer-row {transition:none}
  /* Constellation: hubs with their devices on rings, wired inside and Wi-Fi outside. The
     plane keeps layout pixels and is scaled to fit; the view scrolls once zoomed. */
  [data-health="pending"] {--status-tone:var(--warning-color,#f2a93b)}
  .constellation-frame {position:relative;min-width:0;min-height:0}
  .constellation-upstream .constellation-label {opacity:1;max-width:12em}
  .constellation-node.constellation-upstream {width:44px;height:44px;background:var(--lt-raised);border:2px solid var(--topology-accent)}
  .constellation-docked:not([hidden]) {position:absolute;inset:8px auto auto 8px;display:inline-flex;align-items:center;gap:6px;z-index:3;border-radius:24px;background:var(--lt-raised)}
  /* Path to the selection: each step selects its device; a step outside the drawn
     branch is marked, and selecting it widens the view. */
  .selection-path {display:flex;flex-wrap:wrap;align-items:center;gap:2px 4px;padding-block:2px 6px}
  .selection-path .selection-step {position:relative;border:0;background:transparent;color:var(--secondary-text-color);font:inherit;
    font-size:var(--nc-font-s);min-height:32px;padding:4px 10px;border-radius:16px;cursor:pointer;max-width:14rem;overflow:hidden;
    text-overflow:ellipsis;white-space:nowrap}
  .selection-path .selection-step + .selection-step {margin-inline-start:14px;overflow:visible}
  .selection-path .selection-step + .selection-step::before {content:"›";position:absolute;inset-inline-start:-12px;color:var(--secondary-text-color)}
  .selection-path .selection-step[data-outside] {border:1px dashed color-mix(in srgb,var(--topology-wire) 55%,transparent)}
  .selection-path .selection-step[aria-current] {font-weight:500;color:var(--lt-accent-ink);background:color-mix(in srgb,var(--topology-accent) 15%,transparent)}
  .selection-path .selection-step:hover {background:var(--lt-raised-hover)}
  /* Reserved details column: nothing selected yet. */
  .inspector[data-empty] :is(.inspector-heading,.inspector-actions) {display:none}
  .inspector-empty {margin:0;padding:32px 16px;text-align:center;color:var(--secondary-text-color);font-size:var(--nc-font-m);line-height:1.5}
  .list-path:not(:empty) {position:sticky;top:0;z-index:3;display:flex;overflow:auto;align-items:center;background:var(--card-background-color,Canvas)}
  .list-path button {flex:none;background:none;border:none;color:var(--primary-text-color);padding:6px;cursor:pointer}
  .list-path button+button::before {content:"›";margin-inline-end:8px}
  .wifi-station-heading {position:sticky;top:0;z-index:2;background:var(--card-background-color,Canvas);padding-block:.3em}
  .wifi-group-hint {display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px;margin:0 0 8px;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  @container (max-width:500px) {.explorer-path button:nth-last-child(2) {font-weight:600;text-decoration:underline;text-underline-offset:3px}}
  /* Banner of the Wi-Fi clients waiting for their access point, with the grouped editor. */
  .constellation-banner {display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin:2px 0 6px;padding:8px 8px 8px 14px;
    border-radius:12px;font-size:var(--nc-font-s);color:var(--primary-text-color);
    background:color-mix(in srgb,var(--warning-color,#b17822) 12%,var(--topology-surface))}
  .constellation-banner button {min-height:32px;padding:0 14px;border:0;border-radius:16px;font:inherit;font-weight:500;cursor:pointer;
    color:var(--lt-accent-ink);background:color-mix(in srgb,var(--topology-accent) 14%,transparent)}
  .constellation-banner button:hover {background:color-mix(in srgb,var(--topology-accent) 22%,transparent)}
  .constellation-partial {margin:2px 0 6px;padding:6px 12px;border-radius:12px;font-size:var(--nc-font-s);
    background:color-mix(in srgb,var(--topology-accent) 12%,transparent)}
  .constellation-partial[hidden] {display:none}
  /* A drawing has no scrollbar: it is dragged, and the edges of its stage fade where it goes on,
     with an arrow towards it (bindStageEdges in graph-gestures.ts). */
  :is(.constellation-view,.diagram-viewport) {scrollbar-width:none}
  :is(.constellation-view,.diagram-viewport)::-webkit-scrollbar {display:none}
  .stage-edge {position:absolute;z-index:2;display:grid;place-items:center;pointer-events:none;
    color:var(--topology-accent,var(--primary-color));font-size:var(--nc-font-l);line-height:1;--stage-ground:var(--lt-raised)}
  .stage-edge[hidden] {display:none}
  .diagram-stage > .stage-edge {--stage-ground:var(--topology-surface)}
  .stage-edge[data-edge=right] {background:linear-gradient(to right,transparent,var(--stage-ground));border-radius:0 var(--lt-radius) var(--lt-radius) 0}
  .stage-edge[data-edge=left] {background:linear-gradient(to left,transparent,var(--stage-ground));border-radius:var(--lt-radius) 0 0 var(--lt-radius)}
  .stage-edge[data-edge=bottom] {background:linear-gradient(to bottom,transparent,var(--stage-ground));border-radius:0 0 var(--lt-radius) var(--lt-radius)}
  .stage-edge[data-edge=top] {background:linear-gradient(to top,transparent,var(--stage-ground));border-radius:var(--lt-radius) var(--lt-radius) 0 0}
  .stage-edge[data-edge=right]::after {content:"›"}
  .stage-edge[data-edge=left]::after {content:"‹"}
  .stage-edge[data-edge=bottom]::after {content:"⌄"}
  .stage-edge[data-edge=top]::after {content:"⌃"}
  .stage-room {position:absolute;top:0;width:1px;height:1px;pointer-events:none}
  .constellation-hint {margin:2px 0 6px;padding:8px 12px;border-radius:12px;font-size:var(--nc-font-s);
    background:color-mix(in srgb,var(--topology-accent) 12%,transparent)}
  .constellation-view {position:relative;overflow:hidden;border-radius:var(--lt-radius);background:var(--lt-raised)}
  /* One finger scrolls a drawing as the browser does; two fingers zoom it (graph-gestures.ts), not the page. */
  :is(.constellation-view,.diagram-viewport) {touch-action:pan-x pan-y}
  .scroll-list:has(> .constellation-frame) {max-block-size:none;overflow:visible}
  /* In the panel and in a card whose rows are set, the stage takes the height left under
     the header and the constellation is fitted to it, scrolling inside when it is larger. */
  :host(:is([data-embedded],[data-sized])) .scroll-list:has(> .constellation-frame) {display:flex;flex-direction:column;overflow:hidden}
  :host(:is([data-embedded],[data-sized])) .constellation-frame {display:flex;flex-direction:column;min-height:0;flex:1}
  :host(:is([data-embedded],[data-sized])) .constellation-view {flex:1;min-height:0}
  :host(:is([data-embedded],[data-sized])) .constellation-view:not([data-zoomed]) {display:grid;place-items:center}
  /* A card too short for its header and a drawing keeps a usable stage and scrolls as a whole. */
  :host([data-sized]) .constellation-view {flex:1 0 14rem}
  :host([data-sized]) :is(.scroll-list:has(> .constellation-frame),.constellation-frame) {flex:1 0 auto}
  .constellation-view[data-zoomed] {overflow:auto;overscroll-behavior:contain}
  /* Clipped rather than hidden: a hidden overflow still scrolls when the browser brings a device into sight, and the drawing jumped once held. */
  .constellation {position:relative;margin-inline:auto;overflow:hidden;overflow:clip}
  .constellation-plane {position:absolute;inset-block-start:0;inset-inline-start:0;transform-origin:0 0}
  .constellation-plane > svg {position:absolute;inset:0;overflow:visible;pointer-events:none;fill:none}
  .constellation-ring {stroke:color-mix(in srgb,var(--topology-wire) 30%,transparent);stroke-width:1.5}
  .constellation-ring.wireless {stroke:color-mix(in srgb,var(--lt-tone-network) 45%,transparent);stroke-dasharray:3 6}
  .constellation-ring.unknown {stroke-dasharray:1 5;stroke-linecap:round}
  .constellation-sample.line.unknown {border-top-style:dotted}
  .constellation-label .radio-band {display:flex;width:max-content;margin:2px auto}
  .constellation-ring.ghost {stroke:color-mix(in srgb,var(--lt-tone-unconfirmed) 50%,transparent)}
  .constellation-wire {stroke:var(--speed-tone,color-mix(in srgb,var(--topology-wire) 55%,transparent));stroke-width:3;stroke-linecap:round}
  .constellation-wire.wireless {stroke-dasharray:6 6;stroke-width:2}
  .constellation-wire.estimated {stroke-dasharray:1 6;stroke-width:2}
  .constellation-wire.ghost {stroke:var(--lt-tone-unconfirmed);stroke-dasharray:1 6;stroke-width:2}
  .constellation-flow {stroke:var(--topology-accent);stroke-width:3;stroke-linecap:round;stroke-dasharray:2 16;display:none}
  .constellation-wire.active-link + .constellation-flow {display:inline}

  /* The colour of a cable follows its declared speed, in the three drawings: one hue, the further from the
     ground the faster, mixed with the theme so that it reads on a light and on a dark one. An undeclared
     speed keeps the neutral wire, and red, orange and blue stay those of a state. */
  :host {--speed:#8a6ce8}
  [data-speed="100m"] {--speed-tone:color-mix(in srgb,var(--speed) 60%,var(--lt-raised))}
  [data-speed="1g"] {--speed-tone:color-mix(in srgb,var(--speed) 82%,var(--lt-raised))}
  [data-speed="2g5"] {--speed-tone:var(--speed)}
  [data-speed="5g"] {--speed-tone:color-mix(in srgb,var(--speed) 70%,var(--primary-text-color))}
  [data-speed="10g"] {--speed-tone:color-mix(in srgb,var(--speed) 40%,var(--primary-text-color))}
  /* Wired links of the schematic and the constellation. A state that needs attention takes the colour of
     the wire; a wire downstream of a fault fades so the faulty leg stands out. */
  .diagram-wires .diagram-edge[data-wire-health="pending"],.constellation-wire.wired[data-wire-health="pending"] {stroke:var(--warning-color,#b17822)}
  .diagram-wires .diagram-edge:is([data-wire-health="offline"],[data-wire-health="down"]),
  .constellation-wire.wired:is([data-wire-health="offline"],[data-wire-health="down"]) {stroke:var(--error-color,#b94444)}
  .diagram-wires .diagram-edge[data-wire-health="unreachable"],.constellation-wire.wired[data-wire-health="unreachable"] {
    stroke:var(--topology-wire);opacity:.4;stroke-dasharray:2 6}
  .diagram-wires .diagram-edge[data-wire-health="maintenance"],.constellation-wire.wired[data-wire-health="maintenance"] {stroke:var(--info-color,#039be5)}
  .diagram-wires .diagram-edge:is([data-wire-health="sleeping"],[data-wire-health="powered_off"],[data-wire-health="away"]),
  .constellation-wire.wired:is([data-wire-health="sleeping"],[data-wire-health="powered_off"],[data-wire-health="away"]) {opacity:.55;stroke-dasharray:1 5}
  /* Thickness by declared speed, from 100 Mbit/s to 10 Gbit/s; an unknown speed keeps the default. */
  .diagram-wires .diagram-edge[data-speed="100m"] {stroke-width:1.5}
  .diagram-wires .diagram-edge[data-speed="2g5"] {stroke-width:2.5}
  .diagram-wires .diagram-edge[data-speed="5g"] {stroke-width:3}
  .diagram-wires .diagram-edge[data-speed="10g"] {stroke-width:3.5}
  .constellation-wire.wired[data-speed="100m"] {stroke-width:2.5}
  .constellation-wire.wired[data-speed="2g5"] {stroke-width:3.5}
  .constellation-wire.wired[data-speed="5g"] {stroke-width:4}
  .constellation-wire.wired[data-speed="10g"] {stroke-width:4.5}
  /* The glow of a living link runs from the parent to the child, faster on a faster link.
     It is a 14 px light every 60 px, so joined stretches of wire read as one flow. */
  .wire-glow {fill:none;pointer-events:none;stroke:var(--topology-accent);stroke-width:3;stroke-linecap:round;
    stroke-dasharray:14 46;display:none;--wire-period:3.2s}
  .wire-glow[data-speed="100m"] {--wire-period:4s}
  .wire-glow[data-speed="1g"] {--wire-period:2.8s}
  .wire-glow[data-speed="2g5"] {--wire-period:2s}
  .wire-glow[data-speed="5g"] {--wire-period:1.5s}
  .wire-glow[data-speed="10g"] {--wire-period:1.1s;stroke-width:4}
  .wire-glow[data-wire-health="pending"] {stroke:var(--warning-color,#b17822)}
  .constellation-wire.active-link + .constellation-flow + .wire-glow {display:none!important}
  @keyframes lt-wire-run {to{stroke-dashoffset:-60}}
  @media (prefers-reduced-motion:no-preference) {
    :host(:not([data-no-animation]):not([data-no-status])) .wire-glow {display:inline;opacity:.65;
      animation:lt-wire-run var(--wire-period) linear infinite}
    /* While a failure is being checked the glow runs in fits and starts. */
    :host(:not([data-no-animation]):not([data-no-status])) .wire-glow[data-wire-health="pending"] {
      animation:lt-wire-run var(--wire-period) linear infinite,lt-blink 1.2s steps(2,jump-none) infinite}
  }
  .constellation-speed {fill:var(--secondary-text-color);font-size:11px;paint-order:stroke;stroke:var(--lt-raised);stroke-width:4px}
  .constellation-node {--lt-tone:var(--lt-tone-device);position:absolute;z-index:1;display:grid;place-items:center;width:28px;height:28px;
    padding:0;border:0;border-radius:50%;transform:translate(-50%,-50%);color:var(--lt-tone);font:inherit;cursor:pointer;
    background:color-mix(in srgb,var(--lt-tone) 18%,var(--lt-raised));transition:transform .2s ease,box-shadow .2s ease}
  .constellation-node:is([data-kind="internet"],[data-kind="gateway"],[data-kind="router"],[data-kind="switch"],[data-kind="access_point"]) {--lt-tone:var(--lt-tone-network)}
  .constellation-node:is([data-kind="server"],[data-kind="observer"]) {--lt-tone:var(--lt-tone-server)}
  .constellation-hub {z-index:2;width:48px;height:48px;--mdc-icon-size:24px}
  .constellation-leaf {--mdc-icon-size:15px}
  .constellation-icon {display:grid;place-items:center;font-size:.75rem;font-weight:700}
  .constellation-node:not(.constellation-fold,.constellation-ghost)::after {content:"";position:absolute;right:-1px;bottom:-1px;width:10px;height:10px;
    box-sizing:border-box;border-radius:50%;background:var(--status-tone,var(--disabled-text-color,#8a8f95));box-shadow:0 0 0 2px var(--lt-raised)}
  .constellation-hub:not(.constellation-ghost)::after {width:12px;height:12px;right:1px;bottom:1px}
  .constellation-node:is([data-health="unreachable"],[data-health="unknown"])::after {background:var(--lt-raised);border:2px solid var(--status-tone)}
  .constellation-node:is([data-health="powered_off"],[data-health="away"])::after {background:color-mix(in srgb,var(--disabled-text-color,#8a8f95) 55%,var(--lt-raised))}
  .constellation-node:is([data-health="sleeping"],[data-health="away"]) > .constellation-icon {opacity:.55}
  .constellation-label {position:absolute;top:calc(100% + 3px);left:50%;transform:translateX(-50%);max-width:11rem;padding:1px 6px;
    overflow:hidden;text-overflow:ellipsis;white-space:nowrap;border-radius:6px;font-size:var(--nc-font-s);line-height:1.4;
    color:var(--secondary-text-color);background:color-mix(in srgb,var(--lt-raised) 88%,transparent);pointer-events:none;
    opacity:0;transition:opacity .15s ease}
  .constellation-hub > .constellation-label {opacity:1;font-size:12px;font-weight:500;color:var(--primary-text-color)}
  /* The names of the hubs, and of a device selected, hovered, focused or written because it needs attention,
     keep 12 px on the screen when the drawing is shrunk to fit: they grow in the plane as it shrinks. */
  .constellation-hub > .constellation-label,
  .constellation-node:is(:hover,:focus-visible,[aria-current],[data-caption]) > .constellation-label {
    font-size:calc(12px / min(1, var(--constellation-scale, 1)));max-width:calc(11rem / min(1, var(--constellation-scale, 1)))}
  /* A device keeps its drawn size but takes a touch target of 36 px of the plane, at least
     25 px on the screen at the 70 % floor of Fit. */
  .constellation-node:not(.constellation-hub)::before {content:"";position:absolute;inset:-4px;border-radius:50%}
  .constellation-node:is(:hover,:focus-visible,[aria-current],[data-caption]) > .constellation-label,.constellation[data-leaf-names] .constellation-label {opacity:1;z-index:4}
  /* The name of a device that needs attention stands on the side of its icon that is free. */
  .constellation-node:is([data-caption="below"],[data-caption="above"]) > .constellation-label {left:calc(50% + var(--caption-x,0px))}
  .constellation-node[data-caption="above"] > .constellation-label {top:auto;bottom:calc(100% + 3px)}
  .constellation-node:is([data-caption="right"],[data-caption="left"]) > .constellation-label {top:50%;left:calc(100% + 3px);transform:translateY(-50%)}
  .constellation-node[data-caption="left"] > .constellation-label {left:auto;right:calc(100% + 3px)}
  /* One shut in by the rings is written outside them, at the end of a thin line. */
  .constellation-node[data-caption="outside"] > .constellation-label {top:calc(50% + var(--caption-y));left:calc(50% + var(--caption-x));transform:translate(-50%,-50%)}
  .constellation-callout {stroke:var(--secondary-text-color);stroke-width:1;stroke-dasharray:2 3}
  .constellation-node[data-attention] > .constellation-label {color:color-mix(in srgb,var(--status-tone) 70%,var(--primary-text-color))}
  .constellation-node:is(:hover,:focus-visible) {z-index:5;transform:translate(-50%,-50%) scale(1.12)}
  .constellation-node:focus-visible {outline:2px solid var(--topology-accent);outline-offset:3px}
  /* A hub is held, then moved with its rings (graph-gestures.ts): the page selects nothing under the finger. */
  .constellation-node {user-select:none;-webkit-user-select:none;-webkit-touch-callout:none}
  .constellation[data-carrying] {overflow:visible;cursor:grabbing}
  .constellation-node[data-carried] {z-index:6;transition:none}
  .constellation-hub[data-carried] {box-shadow:0 0 0 4px color-mix(in srgb,var(--topology-accent) 45%,transparent)}
  .constellation-node[aria-current] {box-shadow:0 0 0 3px var(--lt-raised),0 0 0 5px var(--topology-accent)}
  .constellation-fold {color:var(--primary-text-color);background:var(--lt-raised-hover)}
  .constellation-refold {width:20px;height:20px;font-size:.8rem;line-height:1}
  .constellation-ghost {cursor:default;color:var(--lt-tone-unconfirmed-ink);background:color-mix(in srgb,var(--lt-tone-unconfirmed) 14%,var(--lt-raised));
    box-shadow:inset 0 0 0 2px color-mix(in srgb,var(--lt-tone-unconfirmed) 70%,transparent)}
  .constellation-ghost > .constellation-icon {font-size:1.1rem}
  .constellation-ghost > .constellation-label {color:var(--lt-tone-unconfirmed-ink)}
  .constellation[data-editing] .constellation-leaf:not(.constellation-fold) {cursor:grab;box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--topology-accent) 70%,transparent)}
  .constellation[data-editing] .constellation-hub:not(.constellation-ghost) {box-shadow:0 0 0 4px color-mix(in srgb,var(--topology-accent) 25%,transparent)}

  /* The network map (network-graph.ts): every equipment is a button at its place on the stage. */
  .scroll-list:has(> .graph-frame) {max-block-size:none;overflow:visible}
  .graph-frame {display:flex;flex-direction:column;gap:8px;min-width:0}
  .graph-stage {position:relative;height:clamp(20rem,64dvh,46rem);font-size:var(--nc-font-s);overflow:hidden;border-radius:var(--lt-radius);background:var(--lt-raised);
    touch-action:none;user-select:none;-webkit-user-select:none;-webkit-touch-callout:none;-webkit-tap-highlight-color:transparent;cursor:grab;contain:strict}
  .graph-stage[data-dragging] {cursor:grabbing}
  :host(:is([data-embedded],[data-sized])) .scroll-list:has(> .graph-frame) {display:flex;flex-direction:column;overflow:hidden}
  :host(:is([data-embedded],[data-sized])) .graph-frame {flex:1;min-height:0}
  :host(:is([data-embedded],[data-sized])) .graph-stage {height:auto;flex:1 0 14rem;min-height:0}
  :host([data-sized]) :is(.scroll-list:has(> .graph-frame),.graph-frame) {flex:1 0 auto}
  .graph-stage > svg {position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
  .graph-plane {position:absolute;inset:0;pointer-events:none}
  .graph-wire {stroke:var(--speed-tone,color-mix(in srgb,var(--topology-wire) 62%,transparent));stroke-width:1.8;stroke-linecap:round}
  .graph-wire:is([data-link="wifi"],[data-link="mesh"]) {stroke:color-mix(in srgb,var(--lt-tone-network) 65%,transparent);stroke-dasharray:3 6}
  .graph-wire:is([data-link="estimated"],[data-link="unknown"]) {stroke-dasharray:1 6}
  .graph-wire[data-speed="2g5"] {stroke-width:2.8}
  .graph-wire[data-speed="5g"] {stroke-width:3.4}
  .graph-wire[data-speed="10g"] {stroke-width:4.2}
  .graph-wire:is([data-wire-health="offline"],[data-wire-health="unreachable"],[data-wire-health="down"]) {stroke:var(--error-color,#b94444)}
  .graph-wire:is([data-wire-health="sleeping"],[data-wire-health="powered_off"],[data-wire-health="away"],[data-wire-health="unknown"]) {opacity:.5}
  .graph-stage[data-lit] .graph-wire:not([data-lit]) {opacity:.18}
  .graph-stage[data-lit] .graph-wire[data-lit] {opacity:1}
  .graph-stage[data-searching] .graph-wire:not([data-found]) {opacity:.12}
  /* The map moves like the schematic: a light runs along the living cables (wire-glow), faster where
     traffic is measured, and the dashes of the Wi-Fi links drift towards their access point. */
  .graph-dot {--lt-breath:.72}
  .graph-stage .wire-glow {stroke-width:2.2}
  .graph-stage .wire-glow:is([data-speed="5g"],[data-speed="10g"]) {stroke-width:3}
  .graph-stage:is([data-lit],[data-searching]) .wire-glow {display:none!important}
  :host(:not([data-no-traffic])) .graph-stage .wire-glow[data-active-link] {--wire-period:var(--traffic-period);opacity:.9!important}
  @keyframes graph-drift {to{stroke-dashoffset:36}}
  @media (prefers-reduced-motion:no-preference) {
    :host(:not([data-no-animation]):not([data-no-traffic])) .graph-stage:not([data-many]) .graph-wire:is([data-link="wifi"],[data-link="mesh"])[data-wire-health="online"] {
      animation:graph-drift 6s linear infinite}
    :host(:not([data-no-animation]):not([data-no-status])) .graph-node[data-hub]:is([data-health="offline"],[data-health="unreachable"]):not([aria-current]) .graph-dot {
      animation:lt-alert 2.4s ease-out infinite}
  }
  /* The colour says what an equipment is while it is there, and its state when it is not. */
  :is(.graph-node,.graph-swatch) {--graph-tone:var(--teal-color,#009688)}
  :is(.graph-node,.graph-swatch):is([data-link="wired"],[data-link="unknown"]) {--graph-tone:var(--blue-grey-color,#607d8b)}
  .graph-node[data-hub] {--graph-tone:var(--indigo-color,#3f51b5)}
  .graph-node:is([data-kind="internet"],[data-kind="gateway"]) {--graph-tone:var(--blue-color,#2196f3)}
  .graph-node[data-kind="access_point"] {--graph-tone:var(--deep-purple-color,#6e41ab)}
  .graph-node:is([data-kind="server"],[data-kind="observer"]) {--graph-tone:var(--blue-grey-color,#607d8b)}
  :is(.graph-node,.graph-swatch):is([data-health="offline"],[data-health="unreachable"],[data-health="down"]) {--graph-tone:var(--error-color,#b94444)}
  :is(.graph-node,.graph-swatch)[data-health="maintenance"] {--graph-tone:var(--lt-tone-network)}
  :is(.graph-node,.graph-swatch):is([data-health="sleeping"],[data-health="powered_off"],[data-health="away"],[data-health="unknown"]) {--graph-tone:var(--disabled-text-color,#8a8f95)}
  /* A target of 36 px around a dot of any size, centred on the place of the equipment. */
  .graph-node {position:absolute;inset-block-start:0;left:0;width:36px;height:36px;margin:-18px 0 0 -18px;padding:0;border:0;border-radius:50%;
    display:grid;place-items:center;background:none;color:var(--primary-text-color);font:inherit;cursor:pointer;pointer-events:auto;touch-action:none}
  .graph-dot {display:grid;place-items:center;box-sizing:border-box;width:calc(18px * var(--graph-size,1));height:calc(18px * var(--graph-size,1));
    border-radius:50%;background:var(--graph-tone);color:#fff}
  .graph-node[data-hub] .graph-dot {width:calc(32px * var(--graph-size,1));height:calc(32px * var(--graph-size,1));--mdc-icon-size:calc(19px * var(--graph-size,1))}
  .graph-node[data-hub] {z-index:2}
  /* Without news, only the outline is certain. */
  .graph-node:is([data-health="unknown"],[data-health="unreachable"]):not([data-hub]) .graph-dot,
  .graph-swatch:is([data-health="unknown"],[data-health="unreachable"]) {background:var(--lt-raised);border:2.5px solid var(--graph-tone)}
  /* A name stands on the side where it covers nothing (placeNames in network-graph.ts); the halo
     parts it from the links that run under it. */
  .graph-label {position:absolute;display:none;width:max-content;max-width:14.6em;font-size:inherit;line-height:1.3;pointer-events:none;
    --graph-reach:calc(9px * var(--graph-size,1) + 4px);left:calc(50% + var(--graph-reach));top:50%;transform:translateY(-50%);text-align:start;
    text-shadow:0 0 3px var(--lt-raised),0 0 3px var(--lt-raised),0 0 4px var(--lt-raised),0 0 6px var(--lt-raised)}
  .graph-node[data-hub] .graph-label {--graph-reach:calc(16px * var(--graph-size,1) + 4px)}
  .graph-node[data-side="left"] .graph-label {left:auto;right:calc(50% + var(--graph-reach));text-align:end}
  .graph-node:is([data-side="below"],[data-side="above"]) .graph-label {left:50%;transform:translateX(-50%);text-align:center}
  .graph-node[data-side="below"] .graph-label {top:calc(50% + var(--graph-reach))}
  .graph-node[data-side="above"] .graph-label {top:auto;bottom:calc(50% + var(--graph-reach))}
  .graph-label :is(b,small) {display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .graph-label b {font-weight:400}
  .graph-label small {display:none;font-size:inherit;color:var(--secondary-text-color)}
  .graph-node[data-hub] .graph-label b {font-weight:600}
  .graph-stage[data-names] .graph-node[data-named] .graph-label,
  .graph-stage .graph-node:is(:hover,:focus-visible,[aria-current],[data-found]) .graph-label {display:block}
  .graph-stage[data-near] .graph-label small,.graph-node[aria-current] .graph-label small {display:block}
  .graph-stage[data-searching] .graph-node:not([data-found],[aria-current],:hover,:focus-visible) .graph-label {display:none}
  .graph-stage[data-searching] .graph-node:not([data-found],[aria-current]) .graph-dot {opacity:.18}
  .graph-stage[data-lit]:not([data-searching]) .graph-node:not([data-lit]) .graph-dot {opacity:.3}
  .graph-node:is(:hover,:focus-visible,[aria-current]) {z-index:4}
  .graph-node:focus-visible {outline:none}
  .graph-node:focus-visible .graph-dot {outline:2px solid var(--topology-accent);outline-offset:3px}
  .graph-node[aria-current] .graph-dot {box-shadow:0 0 0 3px var(--lt-raised),0 0 0 5px var(--topology-accent)}
  .graph-legend {display:flex;flex-wrap:wrap;gap:6px;flex:none}
  .graph-legend[hidden] {display:none}
  /* On a phone the legend is one line that slides, so that the map keeps the height. */
  @media (max-width:600px) {.graph-legend {flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none}
    .graph-legend::-webkit-scrollbar {display:none}
    .graph-legend button {flex:none}}
  .graph-legend button {display:inline-flex;align-items:center;gap:7px;min-height:32px;padding:0 12px;border:1px solid var(--divider-color,#8884);border-radius:16px;
    background:transparent;color:var(--primary-text-color);font:inherit;font-size:var(--nc-font-s);cursor:pointer}
  .graph-legend button:hover {background:var(--lt-raised-hover)}
  .graph-legend button[aria-pressed="false"] {color:var(--secondary-text-color);text-decoration:line-through}
  .graph-legend button[aria-pressed="false"] .graph-swatch {opacity:.35}
  /* What the colours of the cables stand for, after what the legend hides and shows. */
  .speed-key {display:flex;align-items:center;gap:6px 14px;flex-wrap:wrap;margin:0;padding:0 6px 0 12px;border:0;border-inline-start:1px solid var(--divider-color);list-style:none;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .speed-key:first-child {border:0;padding-inline-start:0}
  .speed-key:empty {display:none}
  .speed-key li {display:inline-flex;align-items:center;gap:6px;white-space:nowrap}
  @media (max-width:600px) {.speed-key {flex:none;flex-wrap:nowrap}}
  .graph-swatch {flex:none;box-sizing:border-box;width:11px;height:11px;border-radius:50%;background:var(--graph-tone)}

  .constellation-legend {display:flex;flex-wrap:wrap;gap:6px 16px;margin:8px 0 0;padding:8px 6px 2px;border:0;list-style:none;font-size:var(--nc-font-s);
    color:var(--secondary-text-color)}
  .constellation-legend li {display:inline-flex;align-items:center;gap:6px}
  .constellation-sample {display:inline-block;box-sizing:border-box}
  .constellation-sample.line {width:22px;border-top:2px solid color-mix(in srgb,var(--topology-wire) 55%,transparent)}
  .constellation-sample.line.speed {border-top:3px solid var(--speed-tone)}
  .constellation-sample.line.wireless {border-top:2px dashed var(--lt-tone-network)}
  .constellation-sample.line.traffic {border-top:3px dotted var(--topology-accent)}
  /* Sample of the glow of living wired links: a light running along a neutral wire. */
  .constellation-sample.line.glow {border-top:2px solid color-mix(in srgb,var(--topology-wire) 55%,transparent);
    background:linear-gradient(90deg,transparent 30%,var(--topology-accent) 30% 60%,transparent 60%) 0 -2px/100% 3px no-repeat}
  :host([data-no-animation]) .constellation-legend li[data-motion],:host([data-no-status]) .constellation-legend li[data-motion] {display:none}
  @media (prefers-reduced-motion:reduce) {.constellation-legend li[data-motion] {display:none}}
  .constellation-sample.line.unknown {border-top:2px dotted color-mix(in srgb,var(--topology-wire) 70%,transparent)}
  .diagram-legend {flex:none;margin:0;padding:8px 4px 0}
  .constellation-sample.ghost {width:12px;height:12px;border-radius:50%;border:2px dashed var(--lt-tone-unconfirmed)}
  .constellation-sample.dot {width:9px;height:9px;border-radius:50%;background:var(--status-tone,var(--disabled-text-color,#8a8f95))}
  .constellation-sample.dot:is([data-health="unreachable"],[data-health="unknown"]) {background:transparent;border:2px solid var(--status-tone)}
  .constellation-sample.dot:is([data-health="powered_off"],[data-health="away"]) {background:color-mix(in srgb,var(--disabled-text-color,#8a8f95) 55%,transparent)}
  @keyframes constellation-turn {to{stroke-dashoffset:-90}}
  @keyframes constellation-flow {to{stroke-dashoffset:-36}}
  @keyframes constellation-blink {50%{opacity:.35}}
  @media (prefers-reduced-motion:no-preference) {
    :host(:not([data-no-animation]):not([data-no-traffic])) .constellation-ring.wireless {animation:constellation-turn 18s linear infinite}
    :host(:not([data-no-animation]):not([data-no-traffic])) .constellation-flow {animation:constellation-flow 1.5s linear infinite}
    :host(:not([data-no-animation]):not([data-no-traffic])) .constellation-leaf[data-active-link] {animation:port-activity 3s ease-in-out infinite}
    :host(:not([data-no-animation]):not([data-no-navigation])) .constellation.nav-enter {animation:lt-view-in .25s ease-out}
  }
  :host([data-no-animation]) .constellation-node {transition:none}
  /* Panel view switch: a segmented control under the tabs that share one tree. */
  .view-switch {display:flex;width:max-content;max-width:100%;gap:2px;padding:3px;margin:-4px 0 12px;
    border-radius:20px;background:var(--lt-raised);box-sizing:border-box}
  .view-switch[hidden] {display:none}
  .view-switch button {flex:none;border:0;border-radius:16px;padding:5px 14px;min-height:30px;font:inherit;font-size:var(--nc-font-s);
    background:transparent;color:var(--secondary-text-color);cursor:pointer;transition:background-color .15s ease,color .15s ease}
  .view-switch button:hover {color:var(--primary-text-color,CanvasText)}
  /* On a phone the views keep one line: they stand closer, and slide where a language needs more. */
  @media (max-width:600px) {.view-switch {overflow-x:auto;scrollbar-width:none}
    .view-switch::-webkit-scrollbar {display:none}
    .view-switch button {padding-inline:9px}}
  /* As every choice of a group, the chosen view is told by its colours alone: in the weight of the others, it keeps its width and moves none of them. */
  .view-switch button[aria-pressed="true"] {color:color-mix(in srgb,#000 80%,var(--topology-accent));background:var(--topology-accent)}
  .view-switch button:focus-visible {outline:2px solid var(--primary-color);outline-offset:1px}
  /* Panel sub-view bar: the view switch, then the explorer path, then the action on the selected device. */
  .subview-bar {display:flex;flex-wrap:wrap;align-items:center;gap:6px 12px;margin:-4px 0 12px;min-width:0}
  .subview-bar[hidden] {display:none}
  :host(ha-network-center-panel) > .subview-bar {flex:none}
  .subview-bar > .view-switch {margin:0;flex:none}
  .subview-path {flex:1 1 14rem;min-width:0}
  .subview-path[hidden] {display:none}
  .subview-path .explorer-path {position:static;padding:0;background:transparent;flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none}
  .subview-path .explorer-path::-webkit-scrollbar {display:none}
  .subview-path .explorer-path button {flex:none;max-width:14rem}
  .subview-tools {display:flex;gap:6px;margin-inline-start:auto;min-width:0}
  .subview-tools:not(:has(button:not([hidden]),.drawing-tools[data-shown])) {display:none}
  .subview-tools > button {border:1px solid var(--divider-color);border-radius:16px;padding:5px 14px;min-height:30px;
    font:inherit;font-size:var(--nc-font-s);background:transparent;color:var(--primary-text-color,CanvasText);cursor:pointer}
  .subview-tools > button:hover {background:var(--lt-raised)}
  .subview-tools > button:focus-visible {outline:2px solid var(--primary-color);outline-offset:1px}
  .subview-tools > button[hidden] {display:none}
  /* What goes with a drawing (panel-drawing.ts): in the panel what asks for an answer, the search, the
     display settings, then the bar of the drawing, on the line of the views or, on a narrow panel, on
     a line of its own; just above the drawing in a card and on the whole screen. */
  .subview-tools:has(> .drawing-tools[data-shown]) {flex:1 1 auto}
  .drawing-tools:not([data-shown]) {display:none}
  .drawing-tools[data-shown] {display:flex;flex-wrap:wrap;align-items:center;justify-content:flex-end;gap:6px 8px;flex:1 1 auto;min-width:0}
  .drawing-tools[data-narrow] {position:relative;flex:1 0 100%;flex-wrap:nowrap;gap:6px}
  .subview-tools:has(> .drawing-tools[data-narrow]) {flex:1 0 100%}
  .drawing-tools[data-narrow]:has(> .drawing-path:not(:empty)) {flex-wrap:wrap}
  :is(.drawing-tools[data-shown],.view-tools-rest) > input[type="search"] {flex:1 1 10rem;width:10rem;max-width:18rem;min-width:0;height:36px;min-height:36px;margin:0;padding:0 14px;box-sizing:border-box;border-radius:18px;font-size:var(--nc-font-s)}
  :is(.drawing-tools[data-narrow],.view-tools[data-narrow] > .view-tools-rest) > input[type="search"] {flex:1 1 4rem;max-width:none;height:40px;border-radius:20px}
  .drawing-notice {min-height:36px;padding:0 14px;border:0;border-radius:18px;font:inherit;font-size:var(--nc-font-s);font-weight:500;cursor:pointer;white-space:nowrap;
    color:var(--primary-text-color);background:color-mix(in srgb,var(--warning-color,#b17822) 20%,var(--topology-surface))}
  .drawing-notice[hidden] {display:none}
  .drawing-notice:hover {background:color-mix(in srgb,var(--warning-color,#b17822) 30%,var(--topology-surface))}
  .drawing-notice:focus-visible {outline:2px solid var(--primary-color);outline-offset:1px}
  .drawing-tools > .drawing-notice {margin-inline-end:auto}
  .drawing-tools > .drawing-bar {margin-inline-start:0}
  /* On a narrow panel what asks for an answer stands at the foot of the drawing. */
  :is(.constellation-frame,.graph-stage) > .drawing-notice {position:absolute;z-index:6;inset:auto auto 10px 10px}
  .diagram-stage > .drawing-notice {align-self:flex-start;flex:none;margin:8px 0 0 10px}
  /* The bar: what is particular to the drawing, then one group for the zoom and the whole screen. */
  .drawing-bar {display:flex;align-items:center;gap:8px;flex:none;margin-inline-start:auto}
  .drawing-bar > div {display:flex;align-items:center;gap:2px}
  .drawing-bar > div[hidden] {display:none}
  .drawing-own {gap:6px}
  .drawing-zoom {padding:0 3px;border-radius:18px;background:var(--lt-raised)}
  .drawing-bar button {box-sizing:border-box;width:36px;height:36px;min-width:0;min-height:0;padding:0;display:grid;place-items:center;border:0;border-radius:18px;
    background:transparent;color:var(--primary-text-color);font:inherit;cursor:pointer;--mdc-icon-size:20px}
  .drawing-bar button[hidden] {display:none}
  .drawing-own button {width:40px;background:var(--lt-raised)}
  .drawing-bar button:hover:not(:disabled) {background:var(--lt-raised-hover)}
  .drawing-bar button:disabled {opacity:.4;cursor:default}
  .drawing-bar button:focus-visible {outline:2px solid var(--primary-color);outline-offset:1px}
  /* Pressed, a control carries the accent mixed with the body text, which reads at 4.5:1 or more. */
  .drawing-bar button[aria-pressed="true"] {color:var(--lt-accent-ink)}
  .drawing-own button[aria-pressed="true"] {background:color-mix(in srgb,var(--topology-accent) 18%,transparent)}
  /* Fingers zoom by themselves: on a narrow panel and on a touch screen the two steps leave their room. */
  @media (hover:none) {.drawing-bar :is([data-map-key="zoom-in"],[data-map-key="zoom-out"]) {display:none}}
  .drawing-tools[data-narrow] .drawing-bar {gap:6px}
  .drawing-tools[data-narrow] .drawing-bar :is([data-map-key="zoom-in"],[data-map-key="zoom-out"]) {display:none}
  .drawing-tools[data-narrow] .drawing-zoom {gap:6px;padding:0;background:none}
  .drawing-tools[data-narrow] .drawing-bar button {width:40px;height:40px;border-radius:20px;background:var(--lt-raised)}
  /* Above the drawing of a card, and of the panel on the whole screen: the path to the selection, then the bar. */
  .drawing-row {display:flex;align-items:center;gap:6px;flex:none;margin-bottom:6px}
  .drawing-row[hidden],.drawing-row:not(:has(button:not([hidden]))) {display:none}
  .drawing-path {display:flex;min-width:0}
  .drawing-path:empty {display:none}
  .drawing-row > .drawing-path {flex:1 1 10rem}
  .drawing-tools[data-narrow] > .drawing-path {flex:1 0 100%}
  .drawing-path > .selection-path {flex:1 1 auto;min-width:0;padding-block:0;flex-wrap:nowrap;overflow-x:auto;scrollbar-width:none}
  .drawing-path > .selection-path::-webkit-scrollbar {display:none}
  .drawing-path .selection-step {flex:none}
  .graph-names input {margin:0;width:18px;height:18px;accent-color:var(--topology-accent)}
  .graph-names {display:flex;align-items:center;gap:10px;min-height:36px;font-size:var(--nc-font-s);color:var(--primary-text-color);cursor:pointer}
  /* A fold that opens over the page, as a menu under its button (bindFoldAsMenu): the filters of a drawing, those of the inventory. */
  details.fold-menu {position:relative;flex:none;margin:0;padding:0}
  details.fold-menu > summary {box-sizing:border-box;min-height:36px;padding:0 14px;border-radius:18px;font-size:var(--nc-font-s);color:var(--primary-text-color);background:var(--lt-raised);white-space:nowrap}
  details.fold-menu > summary:hover {background:var(--lt-raised-hover)}
  details.fold-menu > summary:focus-visible {outline:2px solid var(--primary-color);outline-offset:-2px}
  details.fold-menu[data-used] > summary {color:var(--lt-accent-ink);background:color-mix(in srgb,var(--topology-accent) 15%,transparent)}
  .fold-menu > .fold-menu-body {position:absolute;z-index:12;inset-block-start:calc(100% + 6px);inset-inline-end:0;box-sizing:border-box;
    width:max-content;max-width:min(26rem,80vw);max-height:60dvh;overflow:auto;padding:14px;border:1px solid var(--divider-color);border-radius:14px;
    background:var(--topology-surface);box-shadow:0 8px 24px rgb(0 0 0 / .18)}
  .fold-menu > .fold-menu-body > :not([hidden]) {margin:0}
  .fold-menu > .fold-menu-body > :not([hidden]) ~ :not([hidden]) {margin-block-start:12px}
  /* In a menu each group of filters takes a line. */
  .fold-menu .filter-chips {flex-direction:column;gap:10px}
  .fold-menu .filter-chip-group {flex-wrap:wrap}
  .fold-menu .filter-chip-group + .filter-chip-group {padding-inline-start:0;border-inline-start:0}
  /* The display settings of a view show their icon. */
  .view-settings.fold-menu > summary {display:flex;align-items:center;justify-content:center;gap:8px;width:auto;list-style:none;--mdc-icon-size:18px}
  .view-settings.fold-menu > summary::-webkit-details-marker {display:none}
  :is(.drawing-tools,.view-tools-rest) > .view-settings > summary::after {content:none}
  /* On a narrow panel the button is an icon and its menu opens under the whole line. */
  :is(.drawing-tools[data-narrow],.view-tools[data-narrow] > .view-tools-rest) > details.fold-menu {position:static}
  :is(.drawing-tools[data-narrow],.view-tools[data-narrow] > .view-tools-rest) > details.fold-menu > summary {min-width:40px;min-height:40px;padding:0 10px;border-radius:20px;--mdc-icon-size:20px}
  /* The path to the selection of a drawing, in its record. */
  .record-path:empty {display:none}
  .record-path {flex:none;padding:6px 10px 0}
  .record-path > .selection-path {flex-wrap:nowrap;padding-block:0;overflow-x:auto;scrollbar-width:none}
  .record-path > .selection-path::-webkit-scrollbar {display:none}
  .record-path .selection-step {flex:none}
  :host([data-no-animation]) .view-switch button {transition:none}

  /* Incidents and administration: raised cards with chevron disclosures. */
  .incident-row {border:0;border-radius:12px;background:var(--lt-raised);margin-bottom:8px;padding:12px}
  .administration:not([hidden]) {gap:8px;align-content:start}
  .wifi-inventory {container-type:inline-size}
  /* Alert rules: one row per rule, its kind as a tag, then its name and what it does. */
  .alert-rules {margin-block:12px}
  .alert-rules header {display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
  .alert-rules h3 {margin:0;font-size:var(--nc-font-m);font-weight:500}
  .alert-rules-hint {margin:6px 0;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .alert-rules ul {list-style:none;margin:0;padding:0}
  .alert-rules li button {display:grid;grid-template-columns:minmax(6.5rem,auto) minmax(0,1fr);align-items:center;gap:2px 10px;width:100%;min-height:48px;
    margin:0;padding:8px 4px;border:0;border-bottom:1px solid var(--divider-color);border-radius:0;background:transparent;
    color:var(--primary-text-color,CanvasText);font:inherit;text-align:start;cursor:pointer}
  .alert-rules li button:hover {background:color-mix(in srgb,var(--topology-accent) 8%,transparent)}
  .alert-rule-kind {grid-row:span 2;justify-self:start;padding:2px 10px;border-radius:999px;font-size:var(--nc-font-s);
    color:var(--lt-accent-ink,var(--topology-accent));background:color-mix(in srgb,var(--topology-accent) 14%,transparent)}
  .alert-rules li strong {font-weight:500;overflow-wrap:anywhere}
  .alert-rules li small {color:var(--secondary-text-color);overflow-wrap:anywhere}
  /* With larger text the kind of a rule takes its own line, so the name and the effect keep whole words. */
  @container (max-width:18rem) {
    .alert-rules li button {grid-template-columns:minmax(0,1fr)}
    .alert-rule-kind {grid-row:auto}
  }
  .alert-rules-empty {padding:8px 4px;color:var(--secondary-text-color)}
  /* Notification recipients: chosen ones as removable chips, the others in one list. */
  .recipient-chips {display:flex;flex-wrap:wrap;gap:6px;margin-block:6px}
  .recipient-chips:empty {display:none}
  .recipient-chips + select {margin-inline-end:0}
  .recipient-chip {display:inline-flex;align-items:center;gap:4px;padding:2px 2px 2px 12px;border-radius:999px;
    border:1px solid var(--divider-color);background:var(--lt-raised,transparent)}
  .recipient-chip button {min-width:32px;min-height:32px;padding:0;border:0;border-radius:50%;background:transparent;color:inherit;font-size:var(--nc-font-l);cursor:pointer}
  .inventory-report,.inventory-identity {margin-block:.5rem;overflow-wrap:anywhere}
  /* Review: the main answer is filled, the alternative outlined; certain matches in a banner. */
  .primary-action,.secondary-action {min-height:36px;padding:8px 16px;border-radius:18px;font:inherit;font-weight:500;cursor:pointer}
  .primary-action {border:0;color:var(--nc-on-accent,var(--text-primary-color,#fff));background:var(--topology-accent)}
  .secondary-action {color:var(--lt-accent-ink,var(--topology-accent));background:transparent;
    border:1px solid color-mix(in srgb,var(--topology-accent) 55%,transparent)}
  .primary-action:disabled,.secondary-action:disabled {opacity:.5;cursor:default}
  .inventory-name {display:block;width:100%;min-height:32px;padding:2px 0;border:0;background:transparent;text-align:start;
    color:var(--primary-text-color,CanvasText);font:inherit;font-weight:500;cursor:pointer}
  .inventory-name:hover {color:var(--lt-accent-ink,var(--topology-accent))}
  /* The comparison of two days: its days on a line, then each kind of change, folded when it is long. */
  .inventory-report > div {display:grid;grid-template-columns:minmax(0,1fr);gap:12px}
  .inventory-report :is(p,ul,details) {margin:0}
  :is(.report-days,.report-exports) {display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px}
  .report-days small {color:var(--secondary-text-color);font-size:var(--nc-font-s)}
  .inventory-report label {display:inline-flex;flex-wrap:wrap;gap:4px 8px;align-items:center;max-width:100%}
  .inventory-report select {min-width:0;max-width:100%}
  .inventory-report > div > details {padding:4px 16px;border-radius:14px;background:color-mix(in srgb,var(--primary-text-color,CanvasText) 4%,transparent)}
  .inventory-report > div > details[open] {padding-block-end:12px}
  .inventory-report > div > details > summary {min-height:36px;gap:8px;font-weight:500}
  .inventory-report summary small {color:var(--secondary-text-color);font-weight:400;font-variant-numeric:tabular-nums}
  .inventory-report > div > details > :is(p,ul) + :is(p,ul) {margin-block-start:8px}
  .inventory-report ul {display:grid;gap:4px;padding:0;border:0;list-style:none;font-size:var(--nc-font-m)}
  .inventory-report li {display:flex;flex-wrap:wrap;align-items:baseline;gap:0 12px}
  .inventory-report :is(li,p) small {color:var(--secondary-text-color);font-size:var(--nc-font-s)}
  .report-name {min-height:28px;min-width:24px;padding:0;border:0;background:transparent;font:inherit;font-weight:500;text-align:start;
    color:var(--lt-accent-ink,var(--topology-accent));cursor:pointer}
  .report-name:hover {text-decoration:underline}
  /* The Journal starts where the other tabs do. */
  .changes-area.view-content,.changes-area .network-changes {margin:0;padding:0;border:0;box-shadow:none;background:transparent}
  .administration [hidden] {display:none!important}
  .supervision-fields fieldset {min-width:0;margin:0;border:1px solid var(--divider-color);border-radius:12px}
  /* The categories, the search, the filters and the list keep the same distance from one another. */
  .inventory-main {display:grid;grid-template-columns:minmax(0,1fr);gap:12px}
  .inventory-main > :is(input,div,details,p,section) {margin-block:0}
  /* Closed sections of Configuration share one row height: the 56 px summary, nothing more. */
  .network-changes ol {list-style:none;padding:0;margin:0}
  .network-changes ol > li {display:grid;grid-template-columns:minmax(0,1fr) auto;gap:4px 12px;border-top:1px solid var(--divider-color);padding:10px 0;overflow-wrap:anywhere}
  .network-changes ol > li :is(span,small,p) {grid-column:1/-1}
  /* An equipment link is a target of its own: at least 24 px high. */
  .network-changes a {display:inline-block;min-height:24px;line-height:24px;color:var(--lt-accent-ink,var(--primary-color));font-weight:600}
  .network-changes :is(time,small) {color:var(--secondary-text-color);font-size:var(--nc-font-s)}
  .change-controls {display:flex;align-items:center;gap:4px;flex-wrap:wrap}
  .change-controls time {font-weight:600;white-space:nowrap}
  /* Day navigation: 44 px touch targets, outlined so they read as buttons. */
  .change-controls button {min-width:44px;min-height:44px;padding:4px 12px;border:1px solid var(--divider-color)}
  /* Today stays readable when it is the day shown: it is disabled, not hidden. */
  .change-controls button:disabled {opacity:1;color:var(--secondary-text-color);background:transparent}
  .change-controls .date-medium {display:none}
  /* The times share one column, as wide as the longest, each on the line of its subject. */
  .network-changes ol {display:grid;grid-template-columns:auto minmax(0,1fr);column-gap:12px}
  .network-changes ol > li {grid-column:1/-1;grid-template-columns:auto minmax(0,1fr);grid-template-columns:subgrid}
  .network-changes ol > li > time {line-height:24px;font-variant-numeric:tabular-nums}
  /* A subject that opens nothing stands on the same line as one that does. */
  .network-changes ol > li > strong,.journal-subject-line > strong {line-height:24px}
  /* A line filtered out (family, search, folded routine) takes no room, whatever its grid display. */
  .network-changes [hidden] {display:none!important}
  /* The label of an event still in progress keeps the width of its words. */
  .network-changes ol > li > .status-pill {justify-self:start}
  .network-changes ol > li :is(span,small,p) {grid-column:2}
  /* The day at a glance: one tile per family with lines, each a filter of the list below. */
  /* Tiles of one width: a shorter day, without a scrollbar, moves none of them. */
  .journal-summary {display:grid;grid-template-columns:repeat(auto-fill,120px);gap:8px;margin-block:12px}
  .journal-tile {display:flex;flex-direction:column;align-items:flex-start;gap:2px;min-height:56px;padding:8px 12px;
    border:1px solid var(--divider-color);border-radius:12px;background:var(--card-background-color);color:var(--primary-text-color);
    text-align:start;cursor:pointer;font:inherit}
  .journal-tile strong {font-size:var(--nc-font-xl);line-height:1.2}
  @container (max-width:480px) {
    /* On a phone the tiles wrap like filter chips, each as wide as its whole label. */
    .journal-summary {display:flex;flex-wrap:wrap;gap:6px}
    .journal-tile {flex:1 1 auto;min-height:44px;padding:6px 10px;flex-direction:row;align-items:baseline;gap:6px;white-space:nowrap}
    .journal-tile strong {font-size:var(--nc-font-l)}
  }
  .journal-tile span {font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .journal-tile[aria-pressed=true] {border-color:var(--topology-accent,var(--primary-color));box-shadow:inset 0 0 0 1px var(--topology-accent,var(--primary-color))}
  .journal-tile[data-tone=faults] strong {color:color-mix(in srgb,var(--error-color,#b94444) 70%,var(--primary-text-color,#212121))}
  .journal-tile[data-tone=internet] strong {color:color-mix(in srgb,var(--warning-color,#b17822) 70%,var(--primary-text-color,#212121))}
  .journal-search {inline-size:100%;min-height:44px;box-sizing:border-box;margin-block:4px 8px;border:1px solid var(--divider-color);
    background:var(--card-background-color);color:var(--primary-text-color);font:inherit}
  /* The search and the equipment choice share one row, wrapping on a narrow screen. */
  .journal-filters {display:flex;flex-wrap:wrap;gap:0 8px;align-items:center}
  .journal-filters .journal-search {flex:1 1 220px;inline-size:auto}
  .journal-equipment {flex:0 1 240px;min-height:44px;margin-block:4px 8px}
  .network-changes .journal-context {border:0;border-inline-start:3px solid var(--warning-color,#b17822);border-radius:0;
    background:transparent;box-shadow:none;padding:4px 12px;margin-block:8px}
  .journal-context:empty {display:none}
  .journal-context h4 {margin:0 0 4px;font-size:var(--nc-font-m)}
  .journal-context ul {margin:0;padding:0;list-style:none;border:0}
  .journal-context li {display:flex;flex-wrap:wrap;gap:4px 8px;padding-block:4px}
  .journal-quiet:empty,.journal-notices:empty {display:none}
  .journal-quiet {color:var(--secondary-text-color)}
  .journal-notice {margin:8px 0;padding:8px 12px;border-radius:8px;background:color-mix(in srgb,var(--warning-color,#b17822) 12%,transparent)}
  .network-changes li[data-routine=true] {opacity:.8}
  .network-changes li[data-family=faults] > span {font-weight:600}
  /* The changes one line holds, folded under it. */
  .journal-more {grid-column:2;justify-self:start;max-width:100%;margin:0}
  .journal-more > summary {display:inline-flex;padding:0;color:var(--lt-accent-ink,var(--primary-color));font-size:var(--nc-font-s)}
  .journal-more > ul {margin-block:4px}
  .journal-more li {display:grid;grid-template-columns:auto minmax(0,1fr);gap:0 12px;margin:0;padding-block:3px}
  .journal-more time {font-variant-numeric:tabular-nums;line-height:1.6}
  /* A change an administrator made: a quiet mark after its subject. */
  .journal-subject-line {display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px}
  .journal-action-tag {display:inline-flex;align-items:center;min-height:20px;padding:0 7px;border-radius:6px;font-size:var(--nc-font-s);font-weight:500;
    color:var(--primary-text-color);background:color-mix(in srgb,var(--info-color,#039be5) 16%,transparent)}
  /* The filters fold behind their button on a phone only; the line of filters in use too. */
  .journal-filter-toggle,.journal-active {display:none}
  @container (max-width:599px) {
    /* One column: the day on its own line, then the search, the Filters button and the
       refresh on the next one, so the date stays whole at 360 px. */
    .network-changes {display:grid;grid-template-columns:minmax(0,1fr) auto;column-gap:8px}
    .network-changes > *,.network-changes > header > .change-controls {grid-column:1/-1}
    .network-changes.network-changes > header {display:contents}
    .network-changes > header > .change-controls {order:0;min-width:0;position:sticky;top:0;z-index:2;padding-block:6px;
      background:var(--card-background-color,Canvas)}
    .network-changes > .journal-notices {order:1}
    .network-changes > .journal-filters {order:2;grid-column:1;min-width:0}
    .network-changes > header > button {order:3;grid-column:2;align-self:start;margin-block:4px 8px}
    .network-changes > .journal-active {order:4}
    .network-changes > .journal-summary {order:5}
    .network-changes > :is(.journal-context,.journal-quiet,[role=status],ol,.journal-routine) {order:6}
    .network-changes > header h3 {position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
    .journal-filters {flex-wrap:wrap}
    .journal-filters .journal-search {flex:1 1 140px;min-width:0}
    .journal-filter-toggle {display:inline-flex;align-items:center;flex:none;min-height:44px;margin-block:4px 8px;padding:0 14px;border-radius:22px;
      border:1px solid var(--divider-color);background:transparent;color:var(--primary-text-color);font:inherit;cursor:pointer}
    .network-changes[data-filters-open] .journal-filter-toggle {border-color:var(--topology-accent,var(--primary-color))}
    .network-changes:not([data-filters-open]) :is(.journal-summary,.journal-equipment) {display:none}
    .journal-filters .journal-equipment {flex:1 1 100%;order:3}
    .journal-active {display:block;margin:0 0 8px;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
    .journal-show-all {min-height:24px;padding:0;border:0;background:none;color:var(--lt-accent-ink,var(--primary-color));
      font:inherit;font-weight:600;text-decoration:underline;cursor:pointer}
    .network-changes > .journal-summary {margin-block:0 8px}
  }
  .journal-routine {min-height:44px;margin-block:8px;padding:4px 12px;border:1px solid var(--divider-color);border-radius:20px;
    background:transparent;color:var(--primary-text-color);font:inherit;cursor:pointer}
  @container(max-width:480px){
    .changes-area.view-content,.changes-area .network-changes {padding-inline:0}
    .change-controls button {font-size:var(--nc-font-s);padding-inline:5px}
    /* One line on a phone: the date gives way before the buttons, which keep their touch size. */
    .change-controls {flex-wrap:nowrap}
    .change-controls time {min-width:0;overflow:hidden;text-overflow:ellipsis}
    .change-controls .date-long {display:none}
    .change-controls .date-medium {display:inline}
    .change-controls button {flex:none}
  }
  .network-changes header {position:sticky;top:0;z-index:2;background:var(--card-background-color,Canvas);padding-block:6px}
  .network-changes header {display:grid;grid-template-columns:1fr auto;align-items:center}
  .network-changes header h3 {margin:.3rem 0}
  .change-controls {grid-column:1/-1}
    .configuration p:empty,.network-changes [role="status"]:empty{display:none}
  .network-changes [role=status]:empty {display:none}
  .administration > details {margin:0;border:0;border-radius:var(--lt-radius);background:var(--lt-raised);padding:0 16px}
  :is(.administration,.view-content) > details:not([open]) > :not(summary) {display:none}
  .administration > details[open] {padding-bottom:16px}
  .view-content > .view-settings > summary {padding-inline:10px;min-height:40px}
  .administration > details > summary,.view-content > details > summary {list-style:none;display:flex;align-items:center;
    justify-content:space-between;gap:12px;min-height:56px;padding:0;font-weight:500}
  :is(.administration,.view-content) > details > summary::-webkit-details-marker {display:none}
  :is(.administration,.view-content) > details > summary::after {content:"";flex:none;width:8px;height:8px;
    border-inline-end:2px solid var(--secondary-text-color);border-block-end:2px solid var(--secondary-text-color);
    transform:translateY(-2px) rotate(45deg)}
  :is(.administration,.view-content) > details[open] > summary::after {transform:translateY(2px) rotate(-135deg)}
  section {border:1px solid color-mix(in srgb,var(--divider-color) 60%,transparent);border-radius:12px}

  /* Header: health sentence under the title, Internet and its measurements as tiles. */
  .card-title {display:flex;align-items:center;gap:14px}
  .card-title-text {display:flex;flex-direction:column;gap:2px;min-width:0}
  .card-header .card-summary {margin:0;max-width:none;font-size:var(--nc-font-m);color:color-mix(in srgb,var(--primary-text-color,CanvasText) 74%,transparent)}
  .card-header p.card-summary[hidden] {display:none}
  .card-header > p:not(.card-summary) {display:flex;flex-wrap:wrap;gap:8px;justify-content:flex-end;max-width:none}
  .header-tile {display:flex;flex-direction:column;gap:1px;padding:6px 12px;border-radius:12px;text-align:end;
    background:color-mix(in srgb,var(--topology-surface) 62%,transparent);color:var(--primary-text-color,CanvasText)}
  .header-tile > small {font-size:var(--nc-font-s);color:color-mix(in srgb,var(--primary-text-color,CanvasText) 66%,transparent)}
  .header-tile > strong {font-size:var(--nc-font-m);font-weight:500;white-space:nowrap}
  .header-tile > strong small {font-size:var(--nc-font-s);font-weight:400;color:color-mix(in srgb,var(--primary-text-color,CanvasText) 66%,transparent)}
  .header-tile[data-health] {text-align:start}
  .header-tile[data-health] > strong::before {content:"";display:inline-block;width:8px;height:8px;margin-inline-end:6px;border-radius:50%;
    vertical-align:middle;background:var(--tone,var(--disabled-text-color,#8a8f95))}
  .header-tile[data-health="online"] {--tone:var(--success-color,#34815b)}
  .header-tile:is([data-health="offline"],[data-health="down"]) {--tone:var(--error-color,#b94444)}
  .header-tile[data-health="degraded"] {--tone:var(--warning-color,#b17822)}
  .card-header:is([data-health="degraded"]) {--status-tone:var(--warning-color,#b17822)}
  .card-header:is([data-health="down"]) {--status-tone:var(--error-color,#b94444)}
  .card-header:is([data-health="ok"]) {--status-tone:var(--success-color,#34815b)}

  /* Overview, one column: what needs attention first, when something does, then the access points,
     then the information sources, in one line where they have no room for their drawing. A wide view
     puts the sources before the access points, beside the record (see the panel styles). */
  .overview {display:flex;flex-direction:column;gap:16px;align-items:stretch}
  .overview > * {min-width:0}
  .overview-block {margin-block:0;border-radius:var(--lt-radius);background:var(--lt-raised);padding:16px;box-sizing:border-box}
  /* A link that leaves Network Center for a page of Home Assistant says so with a mark. */
  [data-external]::after {content:"";display:inline-block;flex:none;width:1em;height:1em;margin-inline-start:.4em;vertical-align:-.12em;background:currentColor;
    -webkit-mask:url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath d='M14,3V5H17.59L7.76,14.83L9.17,16.24L19,6.41V10H21V3M19,19H5V5H12V3H5C3.89,3 3,3.9 3,5V19A2,2 0 0,0 5,21H19A2,2 0 0,0 21,19V12H19V19Z'/%3E%3C/svg%3E\") center / contain no-repeat;mask:url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath d='M14,3V5H17.59L7.76,14.83L9.17,16.24L19,6.41V10H21V3M19,19H5V5H12V3H5C3.89,3 3,3.9 3,5V19A2,2 0 0,0 5,21H19A2,2 0 0,0 21,19V12H19V19Z'/%3E%3C/svg%3E\") center / contain no-repeat}
  /* Quality report: key figures, what they rest on, then the availability strips and the measurement
     plots on one time axis, with the selected period, the outages and the recurring patterns beside. */
  .quality {container:quality / inline-size;padding:0;background:none}
  .quality > summary {margin-block-end:12px;font-weight:500;cursor:pointer}
  .quality-head {display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;margin-block-end:16px}
  .quality-heading {flex:1 1 200px;min-width:0;display:grid;gap:2px}
  .quality-title {display:none;margin:0;font-size:var(--nc-font-xl);font-weight:500;line-height:1.4}
  .quality-read {font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .quality-tools {display:flex;flex-wrap:wrap;align-items:center;gap:8px;min-width:0;max-width:100%}
  .quality-tools select {min-width:0;max-width:min(16rem,100%);min-height:36px}
  :is(.quality-period,.advice-band-head > .nc-segmented).nc-segmented {display:inline-grid;border-radius:20px;padding:3px;gap:2px}
  :is(.quality-period,.advice-band-head > .nc-segmented).nc-segmented button {min-height:32px;padding:4px 14px;border-radius:17px;white-space:nowrap}
  .quality-output {display:grid;gap:16px;transition:opacity .15s}
  .quality-output[aria-busy=true] {opacity:.6}
  .quality-tiles {display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}
  .quality-tile {display:flex;flex-direction:column;gap:4px;min-width:0;padding:16px;border-radius:var(--lt-radius);background:var(--lt-raised)}
  .quality-tile-name,.quality-tile small {font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .quality-tile small {display:block}
  /* The key figures are the one text size above the interface scale. */
  .quality-figure {margin:0;font-size:28px;line-height:1.25;font-weight:500;font-variant-numeric:tabular-nums}
  .quality-figure small {display:inline;font-size:var(--nc-font-m);font-weight:400}
  /* The figure keeps its tone mixed with the body text, so it reads at 4.5:1 at its narrow size too. */
  .quality-tile[data-tone=ok] .quality-figure > span {color:color-mix(in srgb,var(--success-color,#43a047) 70%,var(--primary-text-color,#212121))}
  .quality-tile[data-tone=warn] .quality-figure > span {color:color-mix(in srgb,var(--warning-color,#ffa600) 70%,var(--primary-text-color,#212121))}
  .quality-tile[data-tone=down] .quality-figure > span {color:color-mix(in srgb,var(--error-color,#db4437) 70%,var(--primary-text-color,#212121))}
  .quality-spark {flex:none;width:100%;height:28px;margin-block-start:auto;padding-block-start:4px;overflow:visible}
  .quality-spark path {fill:none;stroke:var(--info-color,#039be5);stroke-width:1.5}
  .quality-coverage {margin:0;padding:10px 14px;border-radius:12px;background:var(--lt-raised);font-size:var(--nc-font-s);
    line-height:1.5;color:var(--secondary-text-color)}
  .quality-coverage strong {font-weight:500;color:var(--primary-text-color)}
  .quality-layout {display:grid;grid-template-columns:minmax(0,1fr) minmax(260px,320px);gap:16px;align-items:start}
  .quality-main,.quality-side {display:grid;gap:16px;min-width:0}
  .quality-card {display:grid;gap:12px;min-width:0;margin:0;padding:16px;border:0;border-radius:var(--lt-radius);background:var(--lt-raised)}
  .quality-card h3 {margin:0;font-size:var(--nc-font-l);font-weight:500;line-height:1.5}
  .quality-card h3::first-letter {text-transform:uppercase}
  .quality-card > header {display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:2px 12px}
  .quality-selected > header {flex-wrap:nowrap;align-items:start}
  .quality-selected > header > div {display:grid;gap:2px;min-width:0}
  .quality-card small,.quality-empty {margin:0;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .quality-rows {--quality-gutter:104px;display:grid;grid-template-columns:var(--quality-gutter) minmax(0,1fr);align-items:center;row-gap:8px}
  .quality-row-label {padding-inline-end:12px;font-size:var(--nc-font-s);line-height:1.2;color:var(--secondary-text-color);overflow-wrap:anywhere}
  .quality-strip,.quality-axis {grid-column:2;display:grid;grid-template-columns:repeat(var(--buckets),minmax(0,1fr));margin-inline-end:4px}
  .quality-strip {gap:2px}
  .quality-strip button {min-width:0;height:26px;padding:0;border:0;border-radius:4px;cursor:pointer}
  .quality-strip button:focus-visible {outline:2px solid var(--topology-accent,var(--primary-color));outline-offset:2px}
  .quality-strip button[aria-pressed=true] {outline:2px solid var(--primary-text-color,CanvasText);outline-offset:1px}
  :is(.quality-strip button,.quality-legend i)[data-state=available] {background:var(--success-color,#43a047)}
  :is(.quality-strip button,.quality-legend i)[data-state=available][data-brief] {
    background:linear-gradient(to top,var(--warning-color,#ffa600) 25%,var(--success-color,#43a047) 25%)}
  :is(.quality-strip button,.quality-legend i)[data-state=degraded] {background:var(--warning-color,#ffa600)}
  :is(.quality-strip button,.quality-legend i)[data-state=down] {background:var(--error-color,#db4437)}
  /* What an equipment does on purpose is known time, neither available nor down. */
  :is(.quality-strip button,.quality-legend i,.life-strip i)[data-state=paused] {background:color-mix(in srgb,var(--secondary-text-color) 38%,transparent)}
  /* A period partly without a measurement is hatched over its colour, whatever happened in the part that was measured. */
  :is(.quality-strip button,.quality-legend i,.life-strip i)[data-partial] {background-image:repeating-linear-gradient(135deg,transparent 0 4px,
    color-mix(in srgb,var(--card-background-color,Canvas) 65%,transparent) 4px 7px)}
  /* Time without a measurement is hatched: it is neither available nor down. */
  :is(.quality-strip button,.quality-legend i)[data-state=unknown] {background:repeating-linear-gradient(135deg,
    color-mix(in srgb,var(--primary-text-color,CanvasText) 26%,transparent) 0 3px,
    color-mix(in srgb,var(--primary-text-color,CanvasText) 8%,transparent) 3px 6px)}
  .quality-axis {font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .quality-axis span {white-space:nowrap}
  .quality-legend {display:flex;flex-wrap:wrap;gap:4px 16px;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .quality-legend i {display:inline-block;width:12px;height:12px;margin-inline-end:6px;border-radius:3px;vertical-align:-1px}
  .quality-charts {display:grid;gap:6px;min-width:0}
  .quality-caption {font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .quality-charts svg {width:100%;height:64px;overflow:visible}
  .quality-line {fill:none;stroke-width:2;stroke:var(--info-color,#039be5)}
  .quality-line-1 {stroke:var(--accent-color,#ff9800);stroke-dasharray:5 3}
  /* With the ECharts plots, the simple lines leave the page. */
  .quality-echarts {width:100%;min-width:0}
  .quality-charts-enhanced > svg,.quality-charts-enhanced > .quality-caption {display:none}
  /* What each chart shows, in words, under the charts: read without hovering. */
  .quality-summaries {display:flex;flex-direction:column;gap:6px;margin-top:8px}
  .quality-summaries p {margin:0;font-size:var(--nc-font-m,14px);line-height:20px;color:var(--primary-text-color)}
  .quality-steps {flex:none;display:flex;gap:4px}
  .quality-steps button {width:32px;height:32px;padding:0;border:1px solid var(--divider-color);border-radius:50%;font:inherit;font-size:var(--nc-font-l);
    line-height:1;color:inherit;background:none;cursor:pointer}
  .quality-steps button:disabled {opacity:.4;cursor:default}
  .quality-facts {display:grid;grid-template-columns:max-content minmax(0,1fr);gap:6px 12px;margin:0;font-size:var(--nc-font-m)}
  .quality-facts dt {color:var(--secondary-text-color)}
  .quality-facts dd {margin:0}
  .quality-list {display:grid;gap:6px;margin:0;padding:0;border:0;list-style:none}
  .quality-list li {display:grid;gap:2px;min-width:0;margin:0}
  .quality-outage {display:flex;align-items:center;gap:8px;box-sizing:border-box;width:calc(100% + 16px);min-height:32px;margin-inline:-8px;padding:2px 8px;border:0;font:inherit;font-size:var(--nc-font-m);
    color:inherit;text-align:start;background:none}
  button.quality-outage {cursor:pointer;border-radius:8px}
  button.quality-outage:hover {background:var(--lt-raised-hover)}
  .quality-outage-when {flex:1 1 auto;min-width:0}
  .quality-outage strong {font-weight:500;white-space:nowrap}
  .quality-chip {padding:2px 8px;border-radius:10px;font-size:var(--nc-font-s);white-space:nowrap;
    background:color-mix(in srgb,var(--primary-text-color,CanvasText) 10%,transparent)}
  .quality-chip[data-role]::before {content:"";display:inline-block;width:8px;height:8px;margin-inline-end:6px;border-radius:50%;
    background:var(--error-color,#db4437)}
  .quality-pattern-head {display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;font-size:var(--nc-font-m)}
  .quality-pattern-head strong {font-weight:500}
  .quality-sources {display:flex;flex-wrap:wrap;align-items:center;gap:8px;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .quality-source {min-height:28px;padding:4px 12px;border:1px solid var(--divider-color);border-radius:14px;font:inherit;font-size:var(--nc-font-s);
    color:var(--primary-text-color);background:none;cursor:pointer}
  .quality-source span {color:var(--secondary-text-color)}
  :is(.quality-steps button,.quality-source,button.quality-outage):focus-visible {outline:2px solid var(--topology-accent,var(--primary-color));outline-offset:2px}
  /* In one column the selected period follows the strips it is chosen from, and the strips are named above them. */
  @container quality (max-width:880px) {
    .quality-tiles {grid-template-columns:repeat(2,minmax(0,1fr))}
    .quality-layout {grid-template-columns:minmax(0,1fr)}
    .quality-main,.quality-side {display:contents}
    .quality-selected {order:1}
    .quality-main > .quality-card:nth-child(n+2),.quality-side > .quality-card:not(.quality-selected) {order:2}
  }
  @container quality (max-width:560px) {
    .quality-tile,.quality-card {padding:12px}
    .quality-figure {font-size:var(--nc-font-xl)}
    .quality-rows {--quality-gutter:44px}
    .quality-row-label {grid-column:1 / -1;padding:0}
    .quality-row-label:not(:first-child) {margin-block-start:4px}
    .quality-strip {gap:1px}
    .quality-strip button {border-radius:2px}
    .quality-period.nc-segmented {display:grid;flex:1 1 100%}
    .quality-tools select {flex:1 1 auto;min-width:0;max-width:100%}
  }
  .overview-block h3 {margin:0 0 12px;font-size:var(--nc-font-m);font-weight:500}
  .overview-head {display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;margin-bottom:12px}
  .overview-head h3 {margin:0;flex:1}
  .overview-search {flex:0 1 220px;min-width:0;border-radius:20px!important;background:color-mix(in srgb,var(--primary-text-color,CanvasText) 7%,var(--topology-surface))!important}
  .overview-watch-item {--lt-tone:var(--lt-tone-device)}
  .overview-watch-item:is([data-kind="internet"],[data-kind="gateway"],[data-kind="router"],[data-kind="switch"],[data-kind="access_point"]) {--lt-tone:var(--lt-tone-network)}
  .overview-watch-item:is([data-kind="server"],[data-kind="observer"]) {--lt-tone:var(--lt-tone-server)}
  .overview-watch-item:hover {background:var(--lt-raised-hover)}
  .overview-meta {font-size:var(--nc-font-s);color:var(--secondary-text-color);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .overview-watch,.overview-watch-item {display:flex;flex-direction:column;gap:8px}
  .overview-watch-item {flex-direction:row;align-items:center;gap:12px;width:100%;padding:10px 12px;box-sizing:border-box;border:0;
    border-radius:12px;background:color-mix(in srgb,var(--primary-text-color,CanvasText) 4%,var(--topology-surface));
    color:var(--primary-text-color);font:inherit;text-align:start;cursor:pointer}
  .overview-watch-item:is([data-health="offline"],[data-health="unreachable"]) {background:color-mix(in srgb,var(--error-color,#b94444) 12%,var(--topology-surface))}
  .overview-watch-item[data-group="uplink"] {background:color-mix(in srgb,var(--warning-color,#b17822) 14%,var(--topology-surface))}
  .overview-watch-item[data-health="unassigned"] .explorer-icon {--lt-tone:var(--warning-color,#b17822)}
  .overview-watch-item[data-health="unassigned"] .explorer-icon::after {display:none}
  .overview-watch-item :is(.explorer-name,.overview-meta) {white-space:normal}
  .overview-watch-action {flex:none;font-weight:500;color:var(--lt-accent-ink)}
  .overview-watch-action:empty {display:none}
  /* A source that fails: how many devices it silences goes under its text where both have no room on one line. */
  .overview-watch-item[data-group="sources"] {flex-wrap:wrap}
  .overview-watch-item[data-group="sources"] .explorer-text {flex:1 1 12rem}
  .overview-watch-item[data-group="sources"] .overview-watch-action {flex:0 1 auto;margin-inline-start:auto;text-align:end}
  /* Two tiles per row in the side column; long names wrap instead of being cut. */
  .overview-empty {margin:0;color:var(--secondary-text-color)}
  /* The access points (see access-point-groups.ts): a frame per router, and in it a line per access
     point, joined to what it hangs from. The widths are counted in the size of the text, so that a
     larger one takes fewer columns. */
  .overview-access-points {display:flex;flex-direction:column;gap:8px}
  .overview-access-points > :not(.point-title) {margin-block:0}
  .point-title {display:flex;flex-wrap:wrap;align-items:center;gap:4px 16px;margin-bottom:4px;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .point-title h3 {margin:0;color:var(--primary-text-color)}
  .point-title small {font-size:inherit}
  .point-legend {display:flex;flex-wrap:wrap;gap:4px 12px;margin:0;margin-inline-start:auto}
  .point-legend span {display:inline-flex;align-items:center;gap:6px;white-space:nowrap}
  .point-legend i {width:8px;height:8px;border-radius:2px}
  /* One hue, stronger as the band goes up; no hue for the clients whose band no source reports. */
  :is(.point-legend,.point-bar) i {background:color-mix(in srgb,var(--topology-accent) 88%,var(--topology-surface))}
  :is(.point-legend,.point-bar) i[data-band="2.4"] {background:color-mix(in srgb,var(--topology-accent) 46%,var(--topology-surface))}
  :is(.point-legend,.point-bar) i[data-band="6"] {background:color-mix(in srgb,var(--topology-accent) 55%,var(--primary-text-color,CanvasText))}
  :is(.point-legend,.point-bar) i[data-band="0"] {background:color-mix(in srgb,var(--secondary-text-color) 45%,transparent)}
  .overview-points {display:flex;flex-wrap:wrap;gap:8px;font-size:var(--nc-font-m)}
  .point-group {container:points / inline-size;flex:1 1 24em;min-width:min(100%,18em);box-sizing:border-box;padding:6px 8px 8px;border-radius:12px;
    background:color-mix(in srgb,var(--primary-text-color,CanvasText) 6%,var(--topology-surface))}
  /* A long list takes a row of its own, to spread on columns. */
  .point-group:is([data-columns="3"],[data-columns="4"]) {flex-basis:100%}
  .overview-point {position:relative;display:grid;grid-template-columns:minmax(0,1fr) 92px minmax(24px,auto);align-items:center;gap:0 10px;width:100%;min-height:28px;
    box-sizing:border-box;margin:0;padding:0 6px;border:0;border-radius:8px;font:inherit;font-size:var(--nc-font-s);text-align:start;cursor:pointer;color:var(--primary-text-color);background:none}
  .overview-point:hover {background:var(--lt-raised-hover)}
  .overview-point:focus-visible {outline:2px solid var(--topology-accent);outline-offset:-2px}
  .overview-point[data-head] {min-height:32px;font-size:var(--nc-font-m)}
  .point-named {display:flex;align-items:center;gap:8px;min-width:0}
  .point-named > ha-icon {flex:none;--mdc-icon-size:18px;color:var(--topology-accent)}
  /* The room on its left is the halo of its mark, which would be cut with the name. */
  .overview-point-name {flex:none;max-width:100%;box-sizing:border-box;margin-inline-start:-6px;padding-inline-start:6px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .overview-point[data-head] .overview-point-name {max-width:calc(100% - 20px);font-weight:500}
  .overview-point:not([data-head]) .overview-point-name::before {content:"";display:inline-block;width:8px;height:8px;margin-inline-end:8px;border-radius:50%;
    background:var(--status-tone,var(--disabled-text-color,#8a8f95))}
  .overview-point[data-health="online"] {--status-tone:var(--success-color,#34815b)}
  .overview-point:is([data-health="offline"],[data-health="unreachable"]) {--status-tone:var(--error-color,#b94444)}
  .point-named small {flex:0 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .point-named em {flex:none;font-style:normal;font-size:var(--nc-font-s);font-weight:500;white-space:nowrap;color:color-mix(in srgb,var(--warning-color,#b17822) 55%,var(--primary-text-color))}
  .point-named > .point-mark {display:none;--mdc-icon-size:16px;color:color-mix(in srgb,var(--warning-color,#b17822) 55%,var(--primary-text-color))}
  .overview-point-count {font-size:var(--nc-font-m);font-weight:500;text-align:end}
  .overview-point[data-idle] .overview-point-count {font-weight:400;color:var(--secondary-text-color)}
  /* What does not answer says so in the place of its clients. */
  .point-state {grid-column:2 / -1;font-size:var(--nc-font-s);text-align:end;white-space:nowrap;color:var(--secondary-text-color)}
  .overview-point:is([data-health="offline"],[data-health="unreachable"]) .point-state {font-weight:500;color:color-mix(in srgb,var(--error-color,#b94444) 70%,var(--primary-text-color))}
  .point-bar {display:flex;gap:1px;height:8px;border-radius:4px;overflow:hidden;background:color-mix(in srgb,var(--primary-text-color,CanvasText) 9%,transparent)}
  .point-bar i {flex:none}
  .point-lost {display:flex;align-items:center;gap:8px;min-height:32px;margin:0;padding-inline:6px;font-weight:500}
  .point-lost ha-icon {--mdc-icon-size:18px;color:var(--secondary-text-color)}
  /* The lines go down each column in turn. The two numbers of lines a group shows, and what each of
     its connectors comes from, are both on the page: the width chooses. */
  .point-list {position:relative;display:grid;grid-auto-columns:minmax(0,1fr);gap:0 22px;margin-inline-start:6px;overflow:hidden}
  .point-list > [role="listitem"] {--span:var(--span-narrow);--start:var(--start-narrow);position:relative;display:flex;min-width:0;padding-inline-start:calc(22px + var(--depth) * 23px)}
  .point-list > [data-fold="narrow"] {display:none}
  .overview-points [data-only="wide"] {display:none}
  /* From the middle of a line up to the one it comes after; what goes above the list is cut with it. */
  .point-list > [role="listitem"]::before {content:"";position:absolute;inset-inline-start:calc(8px + var(--depth) * 23px);bottom:calc(50% - 1px);width:12px;
    height:calc(var(--span) * 100% - var(--start) + 1px);box-sizing:border-box;border-inline-start:2px solid var(--point-wire);
    border-block-end:2px solid var(--point-wire);border-end-start-radius:7px;pointer-events:none}
  .point-list,.point-list > [data-trunk] {--point-wire:var(--disabled-text-color,#8a8f95)}
  :is(.point-list,.point-list > *)[data-trunk="online"] {--point-wire:var(--success-color,#34815b)}
  :is(.point-list,.point-list > *):is([data-trunk="offline"],[data-trunk="unreachable"]) {--point-wire:var(--error-color,#b94444)}
  .point-list > :has(> :is([data-health="offline"],[data-health="unreachable"]))::before {border-block-end-color:var(--error-color,#b94444)}
  .point-list > [data-air]::before {border-block-end-style:dotted}
  .point-list > [data-loose]::before {content:none}
  .point-group > .overview-watch-more {margin-inline-start:22px}
  /* Little room: the name, the bar and the count; how it is linked stays in what is read aloud and in its record. */
  @container points (max-width:24.6em) {
    .overview-point {grid-template-columns:minmax(0,1fr) 56px minmax(24px,auto)}
    .overview-point:not([data-head]) small:not(.point-state),.point-named em {display:none}
    .point-named > .point-mark {display:inline-flex}
    .point-named[data-loaded] > .overview-point-name {max-width:calc(100% - 24px)}
    .overview-point[data-head] > [data-loaded] > .overview-point-name {max-width:calc(100% - 44px)}
  }
  /* Two columns, then three and four: a line across their top joins them, and the words that would crowd them leave. */
  @container points (min-width:38.4em) {
    .point-group:not([data-columns="1"]) > .point-list {--columns:2;grid-auto-flow:column;grid-template-rows:repeat(var(--rows-2),auto);margin-top:2px;padding-top:5px}
    .point-group:not([data-columns="1"]) > .point-list[data-trunk]::before {content:"";position:absolute;top:0;inset-inline-start:8px;height:2px;
      width:calc((100% + 22px) / var(--columns) * (var(--columns) - 1) + 2px);background:var(--point-wire)}
    .point-group:not([data-columns="1"]) .overview-point:not([data-head]) {grid-template-columns:minmax(0,1fr) 56px minmax(24px,auto)}
    .point-group:not([data-columns="1"]) .overview-point:not([data-head]) :is(small:not(.point-state),em) {display:none}
    .point-group:not([data-columns="1"]) .overview-point:not([data-head]) .point-mark {display:inline-flex}
    .point-group:not([data-columns="1"]) .overview-point:not([data-head]) > [data-loaded] > .overview-point-name {max-width:calc(100% - 24px)}
  }
  @container points (min-width:58.1em) {
    .point-group:is([data-columns="3"],[data-columns="4"]) > .point-list {--columns:3;grid-template-rows:repeat(var(--rows-3),auto)}
    .point-list > [role="listitem"] {--span:var(--span-wide);--start:var(--start-wide)}
    .point-list > [data-fold="narrow"] {display:flex}
    .point-group > .overview-watch-more[data-only="narrow"],.overview-points [data-only="narrow"] {display:none}
    .overview-points [data-only="wide"] {display:inline}
  }
  @container points (min-width:77.9em) {.point-group[data-columns="4"] > .point-list {--columns:4;grid-template-rows:repeat(var(--rows-4),auto)}}
  /* The information sources (see network-sources.ts): the counts alone on a phone, the groups in
     two columns with more room, around Network Center with links where the block is wide. */
  .overview-sources {container:sources / inline-size;order:1}
  .source-head {display:flex;flex-wrap:wrap;align-items:center;gap:8px 16px}
  .source-head h3 {flex:1 1 auto;margin:0}
  .source-legend {display:flex;flex-wrap:wrap;gap:6px 16px;margin:0;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .source-legend span,.source-names > span {display:inline-flex;align-items:center;gap:6px;white-space:nowrap}
  .source-mark {flex:none;box-sizing:border-box;width:9px;height:9px;border-radius:50%;background:var(--success-color,#34815b)}
  .source-mark[data-state="failing"] {border-radius:2px;background:var(--warning-color,#b17822);transform:rotate(45deg)}
  .source-mark[data-state="silent"] {border:1.5px solid var(--info-color,#039be5);background:linear-gradient(90deg,var(--info-color,#039be5) 50%,transparent 50%)}
  .source-mark[data-state="off"] {border:1.5px solid var(--secondary-text-color);background:none}
  .source-open {min-height:32px;padding:4px 12px;border:0;border-radius:16px;font:inherit;font-size:var(--nc-font-m);font-weight:500;cursor:pointer;color:var(--lt-accent-ink);
    background:color-mix(in srgb,var(--topology-accent) 14%,var(--topology-surface))}
  .source-map,.source-wires,.source-hub {display:none}
  .source-side {display:grid;gap:8px;min-width:0}
  .source-group {display:grid;align-content:center;gap:4px;min-width:0;min-height:52px;padding:8px 12px;box-sizing:border-box;border:1px solid transparent;border-radius:12px;font:inherit;text-align:start;cursor:pointer;
    color:var(--primary-text-color);background:color-mix(in srgb,var(--primary-text-color,CanvasText) 6%,var(--topology-surface))}
  .source-group:hover {background:var(--lt-raised-hover)}
  .source-group[data-alert] {border-color:color-mix(in srgb,var(--warning-color,#b17822) 70%,transparent)}
  .source-title {display:flex;align-items:center;gap:8px;min-width:0;font-size:var(--nc-font-m);font-weight:500}
  .source-title ha-icon {flex:none;--mdc-icon-size:18px;color:var(--topology-accent)}
  .source-share {flex:none;margin-inline-start:auto;font-size:var(--nc-font-s);font-weight:400;color:var(--secondary-text-color)}
  .source-line {display:flex;gap:12px;min-width:0;font-size:var(--nc-font-s);line-height:1.5;color:var(--secondary-text-color)}
  .source-names {flex:1 1 0;display:flex;flex-wrap:wrap;gap:0 12px;min-width:0;height:1.5em;overflow:hidden}
  .source-names > span {height:1.5em}
  .source-names > span[data-state="failing"] {font-weight:500;color:color-mix(in srgb,var(--warning-color,#b17822) 55%,var(--primary-text-color))}
  .source-names > span[data-state="silent"] {color:color-mix(in srgb,var(--info-color,#039be5) 45%,var(--primary-text-color))}
  .source-more {flex:none}
  @container sources (min-width:480px) {
    .source-head {margin-bottom:12px}
    .source-open {display:none}
    .source-map {display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
  }
  @container sources (min-width:640px) {
    .source-map {grid-template-columns:minmax(0,1fr) 60px 72px 60px minmax(0,1fr);gap:0}
    .source-wires {display:block;width:calc(100% + 6px);height:100%}
    .source-side + .source-hub,.source-wires + .source-hub {display:grid}
    .source-hub {position:relative;align-content:center;color:var(--primary-text-color)}
    .source-hub + .source-wires {margin-inline-start:-6px}
    .source-ring {display:grid;place-items:center;width:72px;height:72px;box-sizing:border-box;border:2px solid var(--topology-accent);border-radius:50%;
      background:color-mix(in srgb,var(--topology-accent) 26%,var(--topology-surface));position:relative;z-index:1}
    .source-ring ha-icon {--mdc-icon-size:34px}
    .source-hub strong {position:absolute;inset-block-start:calc(50% + 42px);inset-inline-start:50%;transform:translateX(-50%);max-width:150px;font-size:var(--nc-font-m);font-weight:500;text-align:center;white-space:nowrap}
  }
  .source-wires path {fill:none;stroke:var(--success-color,#34815b);stroke-width:2;stroke-linecap:round;vector-effect:non-scaling-stroke}
  .source-wires path[data-knot] {stroke-width:7}
  .source-wires path[data-state="failing"] {stroke:var(--warning-color,#b17822)}
  .source-wires path[data-state="failing"]:not([data-knot]) {stroke-dasharray:5 6}
  .source-wires path[data-state="off"] {stroke:color-mix(in srgb,var(--secondary-text-color) 60%,transparent)}
  /* The detail of the sources, in the place of a record. */
  .source-details {display:grid;gap:20px;padding-block:12px 4px}
  .source-details > section {display:grid;gap:8px;min-width:0;margin:0;padding:0;border:0;background:none}
  .source-details h4 {display:flex;align-items:center;gap:8px;margin:0;font-size:var(--nc-font-m);font-weight:500}
  .source-details h4 ha-icon {--mdc-icon-size:18px;color:var(--topology-accent)}
  .source-details .source-hint,.source-details .source-refused {margin:0;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .source-details .source-refused {color:color-mix(in srgb,var(--error-color,#b94444) 70%,var(--primary-text-color))}
  .source-details ul {display:grid;gap:6px;margin:0;padding:0;border:0;list-style:none}
  .source-details li {display:grid;gap:4px;min-width:0;margin:0;padding:6px 12px 10px;border-radius:10px;overflow-wrap:break-word;
    background:color-mix(in srgb,var(--primary-text-color,CanvasText) 5%,var(--topology-surface))}
  .source-details li .display-switch {padding:0;min-height:32px}
  .source-details li strong {flex:1 1 auto;min-width:0;font-size:var(--nc-font-m);font-weight:500}
  .source-details .source-agent {display:flex;align-items:center;gap:8px;min-height:32px}
  .source-details li small {font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .source-details li[data-state="failing"] small[data-trouble] {color:color-mix(in srgb,var(--warning-color,#b17822) 55%,var(--primary-text-color))}
  .source-details li[data-state="silent"] small[data-trouble] {color:color-mix(in srgb,var(--info-color,#039be5) 40%,var(--primary-text-color))}
  /* What a source says, then the way to its integration: at the end of the line, or under a longer text. */
  .source-said {display:flex;flex-wrap:wrap;align-items:center;gap:2px 16px;min-width:0}
  .source-said > small {flex:0 1 auto;min-width:0}
  .source-said > a {flex:none;margin-inline-start:auto;min-height:24px;line-height:24px;font-size:var(--nc-font-s);color:var(--lt-accent-ink)}
  .source-victims {display:flex;flex-wrap:wrap;gap:6px}
  .source-victims button {min-height:28px;max-width:100%;padding:2px 10px;border:0;border-radius:14px;font:inherit;font-size:var(--nc-font-s);text-align:start;cursor:pointer;
    color:var(--primary-text-color);background:color-mix(in srgb,var(--primary-text-color,CanvasText) 9%,var(--topology-surface))}
  .source-victims button:hover {background:var(--lt-raised-hover)}
  /* What needs attention, in groups; the filter sits beside the title. */
  .overview-watch .overview-head {margin-bottom:4px}
  .overview-watch-chips {flex:0 1 auto}
  /* With every group in it the filter takes a second line, never the title. It stands after the title, where
     neither a shorter page nor its scrollbar moves it when one group is kept. */
  @container (min-width:740px) {.overview-watch .overview-head h3 {flex:none;margin-inline-end:8px}}
  .overview-watch-lines {display:flex;flex-direction:column;gap:14px}
  .overview-watch-group {display:flex;flex-direction:column;gap:6px}
  .overview-watch-group h4 {margin:0;font-size:var(--nc-font-s);font-weight:500;color:var(--secondary-text-color)}
  .overview-watch-item:is([data-group="todo"],[data-group="intended"]) {background:color-mix(in srgb,var(--primary-text-color,CanvasText) 4%,var(--topology-surface))}
  .overview-watch-item[data-group="todo"] {box-shadow:inset 3px 0 0 var(--warning-color,#b17822)}
  /* What waits in the panel: a problem in the tone of its card, a device to sort in none. */
  .overview-watch-item[data-group="sorting"] {background:color-mix(in srgb,var(--primary-text-color,CanvasText) 4%,var(--topology-surface))}
  .overview-watch-item[data-group="todo"][data-tone="info"] {box-shadow:none}
  .overview-watch-item[data-group="todo"][data-tone="critical"] {box-shadow:inset 3px 0 0 var(--error-color,#b94444)}
  .overview-watch-item[data-tone="critical"] .explorer-icon {--lt-tone:var(--error-color,#b94444)}
  .overview-watch-item[data-health="waiting"] .explorer-icon::after {display:none}
  .overview-watch-item[aria-haspopup] .overview-watch-action {display:flex;color:var(--secondary-text-color);--mdc-icon-size:20px}
  /* With text twice as large on a phone, the words of a line take the room of its icons. */
  @container (max-width:14rem) {.overview-watch-item[aria-haspopup] :is(.explorer-icon,.overview-watch-action) {display:none}}
  .overview-watch-content {display:flex;flex-direction:column;gap:6px}
  .overview-watch-more {align-self:flex-start;min-height:36px;padding:0 12px;border:0;border-radius:18px;font:inherit;font-size:var(--nc-font-s);font-weight:500;
    cursor:pointer;color:var(--lt-accent-ink);background:transparent}
  .overview-watch-more:hover {background:var(--lt-raised-hover)}
  /* A group that folds holds in its title, with its count, until it is pressed: at every width, or
     only where the overview is one column (below). */
  .overview-watch-fold {display:none;align-items:center;justify-content:space-between;gap:8px;width:100%;min-height:44px;padding:0 12px;box-sizing:border-box;
    border:0;border-radius:12px;font:inherit;font-size:var(--nc-font-m);font-weight:500;text-align:start;cursor:pointer;color:var(--primary-text-color);
    background:color-mix(in srgb,var(--primary-text-color,CanvasText) 4%,var(--topology-surface))}
  .overview-watch-fold:hover {background:var(--lt-raised-hover)}
  .overview-watch-fold::after {content:"";flex:none;width:8px;height:8px;margin-inline-end:4px;border:solid currentColor;border-width:0 2px 2px 0;transform:rotate(45deg) translate(-2px,-2px)}
  .overview-watch-fold[aria-expanded="true"]::after {transform:rotate(-135deg) translate(-2px,-2px)}
  .overview-watch-group[data-folds-at="always"] .overview-watch-fold {display:flex}
  .overview-watch-group[data-folds-at="always"] .overview-watch-name,.overview-watch-group[data-folds-at="always"][data-folds="closed"] .overview-watch-content {display:none}
  /* Infrastructure: one table, the name column indented under its parent. */
  .infrastructure .overview-head {position:sticky;top:0;z-index:1;margin:-16px -16px 8px;padding:16px 16px 8px;border-radius:var(--lt-radius) var(--lt-radius) 0 0;background:var(--lt-raised)}
  .infrastructure .infrastructure-search {flex:1 1 160px;max-width:260px;margin:0}
  /* Link quality: three bars beside a signal, and the last day of a response time. */
  .signal-bars {flex:none;width:14px;height:12px;fill:currentColor;vertical-align:-1px}
  .signal-bars[data-level="good"] {color:var(--success-color,#2e8b57)}
  .signal-bars[data-level="fair"] {color:var(--warning-color,#b17822)}
  /* The theme's error colour: the integration's own critical tone is a slate in some themes. */
  .signal-bars[data-level="weak"] {color:var(--error-color,#c4553a)}
  .signal-bar-empty {fill:color-mix(in srgb,var(--primary-text-color,CanvasText) 18%,transparent)}
  .inspector-facts dd[data-signal] > .signal-bars {margin-inline-end:6px}
  /* An old measurement: its second line, which says so, takes the warning colour; a slow answer too. */
  .inspector-facts dd[data-stale] > .fact-note {color:color-mix(in srgb,var(--warning-color,#b17822) 70%,var(--primary-text-color,#212121))}
  /* A declared link its router contradicts: the line that says so takes the warning colour. */
  .inspector-facts dd[data-contradicted] > .fact-note {color:color-mix(in srgb,var(--warning-color,#b17822) 70%,var(--primary-text-color,#212121))}
  .inspector-facts dd[data-response="slow"] {color:color-mix(in srgb,var(--warning-color,#b17822) 70%,var(--primary-text-color,#212121))}
  .inspector-facts dd[data-response="slow"] > .fact-note {color:var(--secondary-text-color)}
  /* An old measurement is marked by its dotted underline and its slant, never by a lighter
     text, which would fall under 4.5:1. */
  .wifi-signal[data-stale] {font-style:italic;text-decoration:underline dotted;text-underline-offset:3px}
  /* Text in the warning tone mixes the warning colour with the body text: it stays an orange
     that reads at 4.5:1 on light and dark themes, where the bare warning colour falls near 3:1. */
  .summary-silent {color:color-mix(in srgb,var(--warning-color,#b17822) 70%,var(--primary-text-color,#212121));font-weight:600}
  .response-history {display:flex;align-items:center;gap:8px;margin-top:6px}
  .response-history small {flex:none;white-space:nowrap;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .response-sparkline {width:160px;max-width:100%;height:28px;fill:none;stroke:var(--lt-accent-ink);stroke-width:1.5;stroke-linejoin:round;stroke-linecap:round}
  .response-sparkline path {vector-effect:non-scaling-stroke}
  .wifi-signal {flex:none;display:inline-flex;align-items:center;gap:4px;margin-inline-start:auto;font-size:var(--nc-font-s);font-weight:400;
    color:var(--secondary-text-color);white-space:nowrap}
  /* The line of tools of a view (panel-wifi-tools.ts): what the view shows on one side, what goes with it on
     the other. It stays above what scrolls; on a narrow panel each side takes a line. */
  .view-tools {position:relative;flex:none;display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px 12px;margin:0 0 12px}
  .view-tools[hidden],.view-tools > [hidden] {display:none}
  .view-tools-lead,.view-tools-rest {display:flex;flex-wrap:wrap;align-items:center;gap:8px;min-width:0}
  .view-tools-rest {flex:1 1 auto;justify-content:flex-end}
  .view-tools .view-switch {margin:0}
  .view-tools[data-narrow] > div {flex:1 0 100%}
  .view-tools[data-narrow] > .view-tools-lead {justify-content:space-between;min-height:40px}
  .view-tools[data-narrow] > .view-tools-rest:has(> input) {flex-wrap:nowrap}
  /* The state of the analysis takes two lines rather than push the switch under it. */
  .view-tools[data-narrow] .analysis-state {flex:1 1 9rem}
  .view-tool {display:inline-flex;align-items:center;justify-content:center;gap:6px;box-sizing:border-box;min-height:36px;padding:0 14px;border:0;border-radius:18px;
    font:inherit;font-size:var(--nc-font-s);white-space:nowrap;color:var(--primary-text-color);background:var(--lt-raised);cursor:pointer;--mdc-icon-size:18px}
  .view-tool:hover {background:var(--lt-raised-hover)}
  .view-tool:focus-visible {outline:2px solid var(--primary-color);outline-offset:-2px}
  .view-tool[aria-disabled="true"] {opacity:.5;cursor:default}
  .view-tools[data-narrow] .view-tool {min-height:40px;border-radius:20px}
  .analysis-state {min-width:0;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .analysis-state[data-tone="warning"] {color:color-mix(in srgb,var(--warning-color,#b17822) 70%,var(--primary-text-color,#212121))}
  .analysis-hourly {display:inline-flex;align-items:center;gap:8px;min-height:36px;font-size:var(--nc-font-s);color:var(--primary-text-color);cursor:pointer}
  .wifi-legend {margin:0;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .view-tools + .wifi-legend {margin-block-end:12px}
  .wifi-dbm {font-variant-numeric:tabular-nums}
  .wifi-weak {border:1px solid color-mix(in srgb,var(--error-color,#c4553a) 70%,transparent);background:none}
  .wifi-weak[aria-pressed="true"] {background:color-mix(in srgb,var(--error-color,#c4553a) 16%,transparent)}
  /* Wi-Fi advice: a part per band, what it is for above what to change there and the band to scale, then what is fine. */
  .wifi-advice {container:advice / inline-size;display:block}
  .wifi-advice-intro {margin:12px 0 0;padding:0 8px 8px;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .advice-band {display:grid;gap:12px;margin-block-end:20px;padding:12px;border:1px solid var(--divider-color);border-radius:16px;align-items:start}
  .advice-band-head {display:flex;flex-wrap:wrap;align-items:center;gap:6px 14px;min-width:0}
  .advice-band-head > .nc-segmented button {font-size:var(--nc-font-s)}
  .advice-band-head h3 {margin:0;font-size:var(--nc-font-l);font-weight:500}
  .advice-band-head p {margin:0;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .advice-cards,.advice-side {display:grid;gap:12px;align-content:start;min-width:0}
  .advice-side {margin-block-start:12px}
  /* The Wi-Fi networks and what each is for: a line each, its name and its use, then who broadcasts it. */
  .wifi-networks {display:flex;flex-direction:column;gap:12px;min-width:0}
  .wifi-networks p {margin:0}
  .wifi-networks-gather {display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px 16px;padding:12px 16px;border:1px dashed var(--topology-accent);
    border-radius:12px;background:color-mix(in srgb,var(--topology-accent) 8%,transparent);font-size:var(--nc-font-m);line-height:20px}
  .wifi-networks-gather p {flex:1 1 16rem;min-width:0}
  .wifi-networks-list {display:flex;flex-direction:column;margin:0;padding:0;list-style:none;border:1px solid var(--divider-color);border-radius:12px}
  .wifi-networks-list li {display:grid;grid-template-columns:minmax(0,14rem) minmax(0,1fr) auto;align-items:center;gap:2px 16px;min-width:0;margin:0;padding:10px 14px;font-size:var(--nc-font-m)}
  .wifi-networks-list li + li {border-top:1px solid var(--divider-color)}
  .wifi-networks-list :is(.wifi-network-name,.wifi-network-use,p) {min-width:0;overflow-wrap:anywhere}
  .wifi-network-name {font-weight:500}
  .wifi-network-use[data-empty] {color:var(--secondary-text-color)}
  .wifi-networks-list p {grid-column:1 / 3;font-size:var(--nc-font-s);line-height:18px;color:var(--secondary-text-color)}
  .wifi-networks-list .nc-link {grid-column:3;grid-row:1 / 3;min-height:32px;white-space:nowrap}
  .wifi-networks-list .wifi-network-said {grid-column:1 / -1;color:color-mix(in srgb,var(--warning-color,#b17822) 60%,var(--primary-text-color))}
  @container (max-width:560px) {
    .wifi-networks-list li {grid-template-columns:minmax(0,1fr) auto;gap:2px 12px;padding:10px 12px}
    .wifi-networks-list :is(.wifi-network-name,.wifi-network-use,p) {grid-column:1}
    .wifi-networks-list .nc-link {grid-column:2;grid-row:1 / 4}
  }
  .wifi-networks-note {font-size:var(--nc-font-s);line-height:18px;color:var(--secondary-text-color)}
  .advice-card {display:grid;gap:8px;min-width:0;padding:12px 14px;border:1px solid var(--divider-color);border-radius:12px;font-size:var(--nc-font-m)}
  .advice-card[data-level="act"] {border-color:color-mix(in srgb,var(--warning-color,#b17822) 60%,transparent)}
  .advice-card[data-level="fine"] {border-color:color-mix(in srgb,var(--success-color,#34815b) 55%,transparent)}
  .advice-card h4 {margin:0;font-size:var(--nc-font-m);font-weight:500}
  .advice-card p {margin:0;font-size:var(--nc-font-s);line-height:1.45;color:var(--secondary-text-color)}
  .advice-card .advice-todo {color:var(--primary-text-color)}
  .advice-todo strong {font-weight:500}
  /* The arrangement of a band: a line per network, where it stands and where it goes. */
  .advice-plan {width:100%;border-collapse:collapse;font-size:var(--nc-font-m)}
  .advice-plan :is(th,td) {padding:7px 0;border-top:1px solid var(--divider-color);font-weight:400;vertical-align:baseline;overflow-wrap:break-word}
  .advice-plan th {text-align:start}
  .advice-plan th small {display:block;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  /* What a change brings, then what stays shared, under the line it is about. */
  .advice-plan .advice-reasons td {padding:0 0 8px;border:0;text-align:start}
  .advice-plan .advice-reasons ul {display:grid;gap:3px}
  .advice-plan .advice-reasons li {position:relative;padding-inline-start:18px;font-size:var(--nc-font-s);line-height:1.4}
  .advice-plan .advice-reasons li::before {position:absolute;inset-inline-start:2px;content:"•" / ""}
  .advice-plan .advice-reasons li[data-reason="gain"]::before {content:"✓" / "";color:var(--success-color,#34815b)}
  .advice-plan td {padding-inline-start:12px;text-align:end;color:var(--secondary-text-color)}
  .advice-plan strong {font-weight:500;color:var(--primary-text-color)}
  .advice-plan [data-tone="good"] {color:color-mix(in srgb,var(--success-color,#34815b) 70%,var(--primary-text-color,#212121))}
  .advice-plan [data-tone="warning"] {color:color-mix(in srgb,var(--warning-color,#b17822) 70%,var(--primary-text-color,#212121))}
  @container advice (max-width:480px) {
    .advice-plan tr {display:block;padding:6px 0 7px;border-top:1px solid var(--divider-color)}
    .advice-plan :is(th,td) {display:block;padding:0;border:0;text-align:start}
    .advice-plan td {font-size:var(--nc-font-s)}
    .advice-plan .advice-reasons {padding:0 0 8px;border:0}
    .advice-plan tr:has(+ .advice-reasons) {padding-block-end:3px}
  }
  .advice-card ul {display:flex;flex-wrap:wrap;gap:6px;margin:0;padding:0;border:0;list-style:none}
  .advice-card li {min-width:0;max-width:100%;margin:0;padding:0;border:0;background:none}
  .advice-card .impact-device small {color:var(--secondary-text-color);font-size:inherit}
  .advice-card li:has(> .advice-device-aside) {display:flex;align-items:center;gap:2px}
  .advice-device-aside {flex:none;width:28px;height:28px;padding:0;border:0;border-radius:50%;background:none;color:var(--secondary-text-color);font:inherit;cursor:pointer}
  .advice-device-aside:hover {background:var(--lt-raised-hover);color:var(--primary-text-color)}
  .advice-device-aside:focus-visible {outline:2px solid var(--topology-accent);outline-offset:-2px}
  .advice-foot {display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:4px 12px;font-size:var(--nc-font-s)}
  .advice-foot .nc-link {margin-inline-start:auto;min-height:24px}
  .advice-none {margin:0;color:var(--secondary-text-color)}
  .advice-aside {display:grid;gap:12px}
  .advice-aside summary {min-height:32px;font-size:var(--nc-font-m);cursor:pointer}
  .advice-aside .advice-card {margin-block-start:8px}
  /* A line of a band: its name and its facts, then the room it takes. */
  .channel-chart ul {display:grid;gap:8px}
  .channel-chart li {display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:2px 10px;font-size:var(--nc-font-s)}
  .channel-chart small {font-size:inherit;color:var(--secondary-text-color);font-variant-numeric:tabular-nums}
  .channel-name {display:inline-flex;align-items:center;min-height:24px;text-align:start;font-size:var(--nc-font-s)}
  .channel-track {position:relative;flex:1 0 100%;height:10px;border-radius:5px;background:color-mix(in srgb,var(--primary-text-color,CanvasText) 8%,transparent)}
  .channel-track i {position:absolute;inset-block:0;border-radius:5px;background:var(--success-color,#34815b)}
  /* Zigbee and Thread take a line of the drawing no wider than what can be seen. */
  .channel-track i[data-home] {min-width:4px;border-radius:2px;background:var(--info-color,#2b7cb8)}
  .channel-track i[data-told] {background:repeating-linear-gradient(-45deg,var(--warning-color,#b17822) 0 6px,color-mix(in srgb,var(--warning-color,#b17822) 62%,transparent) 6px 10px)}
  .channel-axis {position:relative;height:1.4em;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .channel-axis span {position:absolute;transform:translateX(-50%)}
  /* A column per channel, as many as fit on a line: the share of the time, the bar, the channel and the networks of others. */
  .advice-card .busy-title {color:var(--primary-text-color)}
  .advice-card .busy-chart {display:grid;grid-template-columns:repeat(auto-fit,minmax(1.5em,1fr));gap:10px 2px;font-size:var(--nc-font-s)}
  .advice-card .busy-chart[data-long] {grid-template-columns:repeat(auto-fit,minmax(2.3em,1fr))}
  .advice-card .busy-chart li {display:block;position:relative;font-variant-numeric:tabular-nums}
  .busy-told {position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
  .busy-column {display:grid;justify-items:center;line-height:1.35;white-space:nowrap}
  .busy-column [data-part="track"] {position:relative;justify-self:stretch;height:84px;overflow:hidden;border-radius:4px;
    background:color-mix(in srgb,var(--primary-text-color,CanvasText) 8%,transparent)}
  .busy-column i {position:absolute;inset-inline:0}
  .busy-column [data-part="busy"],.busy-column [data-part="networks"] {color:var(--secondary-text-color)}
  [data-share="own"] {--share:var(--success-color,#34815b)}
  [data-share="rest"] {--share:repeating-linear-gradient(-45deg,var(--warning-color,#b17822) 0 5px,color-mix(in srgb,var(--warning-color,#b17822) 62%,transparent) 5px 8px)}
  [data-share="peak"] {--share:var(--primary-text-color,CanvasText)}
  .busy-column i {background:var(--share)}
  .busy-column i[data-share="peak"] {height:2px;margin-block-end:-1px;opacity:.7}
  .advice-card .busy-legend {display:flex;flex-wrap:wrap;gap:2px 14px;margin-block-end:4px}
  .busy-legend [data-share]::before {content:"";display:inline-block;width:10px;height:10px;margin-inline-end:6px;border-radius:2px;background:var(--share);vertical-align:-1px}
  .busy-legend [data-share="peak"]::before {height:2px;border-radius:0;vertical-align:.25em}
  @container advice (min-width:760px) {
    .advice-band {grid-template-columns:minmax(0,1fr) minmax(0,1fr)}
    .advice-band-head {grid-column:1/-1}
    .advice-columns {display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:12px;align-items:start}
    .advice-side {margin:0}
  }
  /* Address plan: the same page, one card per network. */
  /* The choices stand after the title, and the band is as high with the search as without it: neither moves when another view is chosen. */
  .infrastructure .overview-head {flex-wrap:wrap;gap:8px 12px;min-height:68px;box-sizing:border-box}
  .infrastructure .overview-head h3 {margin:0}
  .infrastructure .overview-head h3:has(+ .plan-switch) {flex:none}
  .plan-switch {margin:0 auto 0 0}
  .plan-intro,.plan-note {margin:0 0 12px;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .plan-card {display:flex;flex-direction:column;gap:12px;margin-block-end:16px;padding:16px;border:1px solid var(--divider-color);
    border-radius:var(--lt-radius);background:var(--topology-surface);container-type:inline-size}
  .plan-head {display:flex;align-items:center;flex-wrap:wrap;gap:8px 12px}
  .plan-head h4 {margin:0;font-size:var(--nc-font-l,16px);font-weight:500}
  .plan-network {font-variant-numeric:tabular-nums;color:var(--secondary-text-color)}
  .plan-chip {padding:2px 10px;border-radius:999px;font-size:var(--nc-font-s);color:var(--lt-accent-ink);
    background:color-mix(in srgb,var(--topology-accent) 15%,transparent)}
  .plan-head .nc-button {margin-inline-start:auto}
  .plan-ranges,.plan-legend,.plan-list,.plan-finding ul {margin:0;padding:0;border:0;list-style:none}
  .plan-ranges {display:grid;gap:6px}
  .plan-ranges li {display:flex;flex-wrap:wrap;gap:4px 12px;padding:8px 12px;border-radius:10px;font-size:var(--nc-font-s);background:var(--lt-raised)}
  .plan-ranges li[data-range="dhcp"] {background:color-mix(in srgb,var(--topology-accent) 12%,transparent)}
  .plan-ranges strong {font-weight:500}
  .plan-ranges span {color:var(--secondary-text-color);font-variant-numeric:tabular-nums}
  .plan-card {container-type:inline-size}
  .plan-ranges li[data-range="outside"] {background:color-mix(in srgb,var(--warning-color,#b17822) 14%,transparent)}
  .plan-figures {display:grid;grid-template-columns:repeat(auto-fill,minmax(6.5rem,1fr));gap:10px 20px;margin:0}
  /* The first figure carries the free addresses and those that do not answer: it has two columns to say it. */
  .plan-figures div:first-child {grid-column:span 2}
  /* Where one column only fits, with larger text, the first figure takes that column like the others. */
  @container (max-width:14rem) { .plan-figures div:first-child {grid-column:auto} }
  .plan-figures div {display:flex;flex-direction:column}
  .plan-figures dt {font-size:var(--nc-font-xl,20px);font-weight:500;font-variant-numeric:tabular-nums}
  .plan-figures dd {margin:0;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .plan-figures [data-tone="warning"] dt {color:color-mix(in srgb,var(--deep-orange-color,#c4553a) 70%,var(--primary-text-color,#212121))}
  .plan-figures [data-tone="notice"] dt {color:color-mix(in srgb,var(--warning-color,#b17822) 70%,var(--primary-text-color,#212121))}
  .plan-grid {display:grid;grid-template-columns:repeat(auto-fill,minmax(14px,1fr));gap:3px}
  .plan-cell {display:block;box-sizing:border-box;aspect-ratio:1;min-width:0;padding:0;border:1px solid transparent;border-radius:3px;
    background:color-mix(in srgb,var(--primary-text-color,CanvasText) 10%,transparent)}
  button.plan-cell {cursor:pointer;font:inherit}
  button.plan-cell:hover {outline:2px solid var(--primary-text-color,CanvasText);outline-offset:1px}
  button.plan-cell:focus-visible {outline:2px solid var(--primary-color);outline-offset:1px}
  .plan-cell[aria-current="true"] {outline:2px solid var(--primary-text-color,CanvasText);outline-offset:1px}
  .plan-cell[data-range="dhcp"] {border-color:color-mix(in srgb,var(--topology-accent) 35%,transparent)}
  .plan-cell[data-range="static"] {border-color:color-mix(in srgb,var(--primary-text-color,CanvasText) 30%,transparent)}
  .plan-cell[data-kind="router"] {background:var(--grey-color,#8a8f96)}
  .plan-cell[data-kind="reserved"] {background:var(--topology-accent)}
  .plan-cell[data-kind="kept"] {background:color-mix(in srgb,var(--topology-accent) 32%,var(--topology-surface,Canvas))}
  .plan-cell[data-kind="static"] {background:var(--purple-color,#9b7fd1)}
  .plan-cell[data-kind="dynamic"] {background:var(--blue-color,#5b8def)}
  .plan-cell[data-kind="unreserved"] {background:var(--deep-orange-color,#e0795b)}
  .plan-cell[data-kind="unknown"] {background:var(--amber-color,#d9a441)}
  .plan-cell[data-kind="ignored"] {background:repeating-linear-gradient(45deg,var(--grey-color,#8a8f96) 0 2px,transparent 2px 4px)}
  /* An equipment that does not answer keeps its last address: its cell is struck through with the surface colour. */
  .plan-cell[data-silent] {background-image:repeating-linear-gradient(135deg,transparent 0 3px,var(--topology-surface,Canvas) 3px 5px)}
  /* The addresses in use as a list: shown in place of the grid where its cells would be too small to press. */
  .plan-list[data-narrow] {display:none}
  @container (max-width:480px) {
    .plan-grid {display:none}
    .plan-list[data-narrow] {display:grid}
  }
  .plan-legend {display:flex;flex-wrap:wrap;gap:6px 16px;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .plan-legend li {display:flex;align-items:center;gap:6px}
  .plan-legend .plan-cell,.plan-list .plan-cell {width:12px;flex:none;align-self:center}
  .plan-list {display:grid;gap:4px;font-size:var(--nc-font-s)}
  .plan-findings {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,18rem),1fr));gap:12px}
  .plan-finding {display:flex;flex-direction:column;gap:8px;padding:12px 14px;border-radius:12px;border:1px solid var(--divider-color)}
  .plan-finding[data-tone="warning"] {border-color:color-mix(in srgb,var(--warning-color,#b17822) 55%,transparent)}
  .plan-finding h4 {display:flex;align-items:center;gap:8px;margin:0;font-size:var(--nc-font-m);font-weight:500}
  .plan-count {min-width:1.5em;padding:1px 7px;border-radius:999px;text-align:center;font-size:var(--nc-font-s);font-variant-numeric:tabular-nums;
    background:color-mix(in srgb,var(--primary-text-color,CanvasText) 10%,transparent)}
  .plan-finding[data-tone="warning"] .plan-count {background:color-mix(in srgb,var(--warning-color,#b17822) 28%,transparent)}
  .plan-finding p {margin:0;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  /* A name keeps its words whole, and an address its digits: each asks for its own width, and where
     the line is too short for both the detail goes under it. */
  .plan-finding li,.plan-list li {display:flex;flex-wrap:wrap;align-items:baseline;gap:0 12px;min-height:24px;padding:2px 0;
    font-size:var(--nc-font-m)}
  .plan-finding li > :first-child,.plan-list li > .plan-cell + * {flex:1 1 auto;min-width:0}
  .plan-finding li small,.plan-list li small {flex:0 1 auto;color:var(--secondary-text-color);font-variant-numeric:tabular-nums}
  .plan-holders {display:flex;flex-wrap:wrap;gap:2px 12px}
  .plan-finding .nc-button {align-self:flex-start}
  .plan-finding .nc-link,.plan-list .nc-link {text-align:start}
  /* What stops with an equipment: the weak points of the network, and the tab of a record. */
  .impact-alert {--tone:var(--divider-color);display:flex;gap:10px;margin:0 0 12px;padding:12px 14px;border-radius:12px;border:1px solid var(--tone);
    --mdc-icon-size:20px;font-size:var(--nc-font-m)}
  .impact-alert[data-tone="error"] {--tone:color-mix(in srgb,var(--error-color,#b94444) 55%,transparent)}
  .impact-alert[data-tone="error"] > :first-child {color:var(--error-color,#b94444)}
  .impact-alert > :first-child {flex:none}
  .impact-alert > div {min-width:0;display:grid;gap:4px}
  .impact-alert strong {font-weight:500}
  .impact-alert p {margin:0;font-size:var(--nc-font-s);line-height:1.45;color:var(--secondary-text-color)}
  .impact-count {font-variant-numeric:tabular-nums}
  .impact-count[data-tone] {font-weight:500}
  .impact-note {font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  /* The mark tells the three levels apart by its shape as well as by its colour. */
  .impact-mark {display:inline-block;width:9px;height:9px;margin-inline-end:8px;border-radius:50%;box-sizing:border-box;border:2px solid var(--success-color,#34815b)}
  [data-impact="cut"] .impact-mark {border:0;border-radius:2px;background:var(--warning-color,#b17822);transform:rotate(45deg)}
  [data-impact="silences"] .impact-mark {border:0;background:var(--error-color,#b94444)}
  .impact-table thead td {border-bottom:1px solid var(--divider-color)}
  .impact-left {margin-block:12px 0}
  .impact-folded {font-size:var(--nc-font-s);color:var(--secondary-text-color);white-space:normal}
  .record-impact {display:grid;gap:12px;padding-block-start:12px}
  .record-impact :is(h4,h5,p,ul) {margin:0}
  .record-impact :is(h4,h5) {font-size:var(--nc-font-m);font-weight:500}
  .record-impact p {font-size:var(--nc-font-s);line-height:1.45;color:var(--secondary-text-color)}
  .record-impact .impact-alert {margin:0}
  .impact-figures {grid-template-columns:repeat(auto-fit,minmax(min(100%,8rem),1fr))}
  .plan-figures.impact-figures div {grid-column:auto;padding:10px 12px;border-radius:12px;border:1px solid var(--divider-color)}
  .impact-figures [data-group="cut"] {border-color:color-mix(in srgb,var(--error-color,#b94444) 55%,transparent)}
  .impact-figures [data-group="movable"] {border-color:color-mix(in srgb,var(--warning-color,#b17822) 55%,transparent)}
  .impact-group {display:grid;gap:8px}
  .impact-group ul {display:flex;flex-wrap:wrap;gap:6px;margin:0;padding:0;border:0;list-style:none}
  .impact-group li {min-width:0;max-width:100%;margin:0;padding:0;border:0;background:none}
  .impact-device {min-height:28px;max-width:100%;padding:4px 10px;border:1px solid var(--divider-color);border-radius:14px;background:none;color:inherit;
    font:inherit;font-size:var(--nc-font-s);text-align:start;overflow-wrap:anywhere;cursor:pointer}
  .impact-device:hover {background:var(--lt-raised-hover)}
  .impact-device:focus-visible {outline:2px solid var(--topology-accent);outline-offset:1px}
  .infrastructure-chips {margin-block-end:8px}
  .infrastructure-chips[hidden] {display:none}
  .infrastructure-table {width:100%;border-collapse:collapse;font-size:var(--nc-font-m)}
  .infrastructure-table th {padding:6px 8px;text-align:start;font-size:var(--nc-font-s);font-weight:500;color:var(--secondary-text-color);
    border-bottom:1px solid var(--divider-color);white-space:nowrap}
  .infrastructure-table td {padding:4px 8px;vertical-align:middle;border-bottom:1px solid color-mix(in srgb,var(--divider-color) 60%,transparent)}
  .infrastructure-table tbody tr {cursor:pointer;--lt-tone:var(--lt-tone-device)}
  .infrastructure-table tbody tr:is([data-kind="gateway"],[data-kind="router"],[data-kind="switch"],[data-kind="access_point"]) {--lt-tone:var(--lt-tone-network)}
  .infrastructure-table tbody tr:is([data-kind="server"],[data-kind="observer"]) {--lt-tone:var(--lt-tone-server)}
  .infrastructure-table tbody tr:not(.infrastructure-elsewhere):hover {background:var(--lt-raised-hover)}
  .infrastructure-table tbody .infrastructure-elsewhere {cursor:default}
  .infrastructure-table .infrastructure-elsewhere th {padding-block:14px 6px;border-bottom:1px solid var(--divider-color)}
  .infrastructure-table tr[aria-current="true"] {outline:2px solid var(--topology-accent);outline-offset:-2px}
  .infrastructure-first {display:flex;align-items:center;gap:8px;padding-inline-start:calc(min(var(--depth,0),6) * 18px)}
  .infrastructure-name {display:flex;align-items:center;gap:10px;min-width:0;min-height:44px;padding:0;border:0;background:none;color:inherit;font:inherit;text-align:start;cursor:pointer}
  .infrastructure-name .explorer-text {min-width:0}
  .infrastructure-folded {display:none}
  .infrastructure-address {font-variant-numeric:tabular-nums;white-space:nowrap}
  :is(.infrastructure-address,.inspector-facts dd)[data-missing] {color:color-mix(in srgb,var(--warning-color,#b17822) 70%,var(--primary-text-color,#212121));font-weight:500}
  .infrastructure-uplink,.infrastructure-carries {font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .infrastructure-address {font-size:var(--nc-font-s)}
  /* The table adapts to its own width, which is what is left beside the record: the uplink
     goes first, then the addresses fold under the name, then what the equipment carries.
     Nothing scrolls sideways. */
  .infrastructure {container-type:inline-size;container-name:backbone}
  @container backbone (max-width:680px) {
    .infrastructure-table :is(th,td):nth-child(4) {display:none}
  }
  @container backbone (max-width:520px) {
    .infrastructure-table :is(th,td):is(:nth-child(2),:nth-child(3)) {display:none}
    .infrastructure-folded {display:block}
    .infrastructure-carries {text-align:end}
  }
  @container backbone (max-width:380px) {
    .infrastructure-table :is(th,td):nth-child(5) {display:none}
  }
  /* The weak points keep their counts as columns until they fold under the name, with what they mean. */
  @container backbone (min-width:521px) {
    .impact-table :is(th,td):nth-child(4) {display:table-cell}
  }
  @container backbone (max-width:520px) {
    .impact-table :is(th,td):nth-child(n+2) {display:none}
  }
  @container(max-width:479px) {
    .infrastructure .overview-head {margin:-12px -8px 8px;padding:12px 8px 8px}
    /* The search goes beside the title and the choices take the next line, in every view. */
    .infrastructure .overview-head h3:has(+ .plan-switch) {flex:1 1 auto;line-height:44px}
    .infrastructure .infrastructure-search {order:1;flex:1 1 120px;max-width:none}
    .infrastructure .plan-switch {order:2;margin:0;flex:0 1 auto}
    .infrastructure .overview-head:has(.plan-switch)::after {content:"";order:1;flex-basis:100%;height:0;margin-block-end:-8px}
  }
  /* Schematic: links read from the wires, so the
     medium badge only shows when link speeds are asked for. */
  .diagram-stage {position:relative;display:flex;flex-direction:column;min-height:0;flex:1 1 auto}
  .diagram-stage > .diagram-viewport {flex:1 1 auto;min-height:0}
  .diagram-stage:has(> .diagram-viewport[hidden]) {display:none}
  /* A group of end devices: a one-line handle with its count, in the place of a device. */
  .diagram-node.diagram-group {transform:none;width:max-content;min-height:0;height:40px;box-sizing:border-box;display:flex;align-items:center;gap:8px;
    padding:0 8px 0 12px;border:1px solid color-mix(in srgb,var(--topology-wire) 55%,transparent);border-radius:20px;
    background:var(--topology-surface);color:var(--primary-text-color);font:inherit;font-size:var(--nc-font-s);white-space:nowrap;cursor:pointer;
    --mdc-icon-size:16px}
  .diagram-node.diagram-group:is([data-medium="wifi"],[data-medium="mixed"]) {border-style:dashed}
  .diagram-node.diagram-group[data-attention] {border-color:var(--error-color,#db4437)}
  .diagram-node.diagram-group strong {display:inline;width:auto;overflow:visible;font-weight:500;font-size:inherit}
  /* Red text is mixed with the body text, as elsewhere: the theme's red alone falls under 4.5:1. */
  .diagram-node.diagram-group small {color:color-mix(in srgb,var(--error-color,#b94444) 70%,var(--primary-text-color,#212121));font-size:inherit}
  .diagram-node.diagram-group > ha-icon:first-child {color:var(--secondary-text-color)}
  .diagram-node.diagram-group .diagram-group-turn {color:var(--topology-accent)}
  .diagram-node.diagram-group:hover {background:var(--lt-raised-hover)}
  .diagram-kind .radio-band:not([data-speed]) {display:none}
  /* Clients a router places on its network without a known access point: a strip that asks
     for them, with its action, or one quiet line when none answers. */
  .overview-unplaced {display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;margin-block-end:8px;padding:10px 12px;border-radius:12px;
    background:color-mix(in srgb,var(--primary-text-color,CanvasText) 4%,var(--topology-surface))}
  .overview-unplaced-text {flex:1 1 16rem;min-width:0;display:flex;flex-direction:column;gap:2px}
  .overview-unplaced strong {font-weight:500}
  .overview-unplaced :is(small,.overview-unplaced-network) {font-size:var(--nc-font-s);font-weight:400;color:var(--secondary-text-color)}
  .overview-unplaced-quiet {margin-block:8px 0;padding:2px 4px;background:none}
  .overview-unplaced-hint {margin:6px 0 0;padding:8px 10px;border-radius:8px;font-size:var(--nc-font-s);line-height:1.35;
    background:color-mix(in srgb,var(--warning-color,#b17822) 14%,var(--topology-surface))}
  .overview-unplaced-actions {display:flex;flex-wrap:wrap;gap:6px}
  .issue-hint {display:block;margin-block-start:2px;color:var(--secondary-text-color);font-size:var(--nc-font-s)}
  .overview-unplaced-action {min-height:36px;padding:6px 14px;border-radius:18px;border:1px solid var(--lt-accent-ink);background:transparent;
    color:var(--lt-accent-ink);font:inherit;font-size:var(--nc-font-s);font-weight:500;cursor:pointer}
  .overview-unplaced-action[data-primary] {background:var(--topology-accent);border-color:var(--topology-accent);color:var(--nc-on-accent,var(--text-primary-color,#fff))}
  /* The device whose record is shown is marked wherever the overview names it. */
  :is(.overview-watch-item,.overview-point,.source-group)[aria-current="true"] {outline:2px solid var(--topology-accent);outline-offset:-2px}
  /* Inventory: the categories, one line of tools and the last discovery stand above the list. */
  .inventory-top {display:grid;grid-template-columns:minmax(0,1fr);gap:12px}
  .inventory-top > :is(.inventory-toolbar,.inventory-note) {margin:0}
  /* The three states in one switch, then the shortcuts to a part of the same equipment, drawn apart. */
  .inventory-states {display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;min-width:0}
  .inventory-states > .inventory-groups {margin:0;min-width:0;max-width:100%}
  .inventory-shortcuts {display:flex;flex-wrap:wrap;gap:8px}
  .inventory-shortcuts button {min-height:32px;margin:0;padding:4px 14px;border:1px dashed color-mix(in srgb,var(--primary-text-color,CanvasText) 45%,transparent);border-radius:16px;
    background:transparent;color:var(--primary-text-color,CanvasText);font:inherit;font-size:var(--nc-font-s);cursor:pointer}
  .inventory-shortcuts button:hover {background:var(--lt-raised-hover)}
  .inventory-shortcuts button:focus-visible {outline:2px solid var(--primary-color);outline-offset:1px}
  .inventory-shortcuts button[aria-pressed=true] {border-style:solid;border-color:var(--topology-accent);background:color-mix(in srgb,var(--topology-accent) 20%,transparent)}
  .inventory-groups.view-switch {background:color-mix(in srgb,var(--primary-text-color,CanvasText) 7%,transparent)}
  .inventory-groups.view-switch button {font-size:var(--nc-font-m)}
  .inventory-toolbar {display:flex;flex-wrap:wrap;align-items:center;gap:8px}
  .inventory-toolbar > input[type=search] {flex:1 1 12rem;min-width:0;height:40px;min-height:40px;margin:0;padding-inline:16px;border-radius:20px}
  .inventory-discovery {display:flex;flex-wrap:wrap;gap:8px}
  .inventory-toolbar :is(.secondary-action,.inventory-tool,.inventory-add) {margin:0;min-height:40px;border-radius:20px;font-size:var(--nc-font-m);font-weight:400}
  .inventory-toolbar .inventory-tool,:is(.inventory-filters,.inventory-others).fold-menu > summary {padding:8px 16px;border:1px solid var(--divider-color);background:transparent;color:var(--primary-text-color,CanvasText);
    font:inherit;font-size:var(--nc-font-m);cursor:pointer}
  :is(.inventory-filters,.inventory-others).fold-menu > summary {min-height:40px;border-radius:20px}
  .inventory-toolbar .inventory-tool:hover,:is(.inventory-filters,.inventory-others).fold-menu > summary:hover {background:var(--lt-raised-hover)}
  /* On a phone alone: what the line of tools has no room for, behind one button. */
  .inventory-others.fold-menu {display:none}
  .inventory-others.fold-menu > summary {display:grid;place-content:center;min-width:44px;padding:0 12px;list-style:none}
  .inventory-others.fold-menu > summary::-webkit-details-marker {display:none}
  .inventory-others.fold-menu > summary::after {content:none}
  .inventory-others > .fold-menu-body {display:grid;gap:8px;padding:10px}
  .inventory-others > .fold-menu-body > .nc-menu-item {padding-inline:12px}
  .inventory-others > .fold-menu-body > .nc-menu-item ~ .nc-menu-item {margin-block-start:0}
  .inventory-filters.fold-menu[data-used] > summary {border-color:transparent}
  .wifi-inventory > [role=status] {margin:12px 0 0}
  .wifi-inventory > [role=status]:empty {display:none}
  .inventory-scan-status {margin:0;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .inventory-note {margin:.5rem 0 0;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  /* The list: a table whose head stays in view while its lines scroll. */
  .inventory-table {width:100%;border-collapse:collapse;font-size:var(--nc-font-m)}
  .inventory-table thead :is(th,td) {position:sticky;top:0;z-index:1;padding:6px 16px 8px 0;text-align:start;overflow-wrap:normal;font-size:var(--nc-font-s);font-weight:400;
    color:var(--secondary-text-color);background:var(--lt-raised);box-shadow:inset 0 -1px var(--divider-color)}
  .inventory-table tbody td {padding:4px 16px 4px 0;vertical-align:middle;border-bottom:1px solid color-mix(in srgb,var(--divider-color) 60%,transparent);overflow-wrap:break-word}
  /* What tints a line goes past its first and its last word. */
  .inventory-table :is(th,td):first-child {padding-inline-start:8px}
  .inventory-table :is(th,td):last-child {padding-inline-end:8px}
  .inventory-table tbody tr:last-child td {border-bottom:0}
  .inventory-line {cursor:pointer}
  .inventory-line:hover {background:var(--lt-raised-hover)}
  .inventory-table .inventory-name {min-height:36px;min-width:8rem;margin:0;font-size:var(--nc-font-m);overflow-wrap:anywhere}
  .inventory-table .inventory-addresses {font-size:var(--nc-font-s);font-variant-numeric:tabular-nums;white-space:nowrap}
  .inventory-table .inventory-addresses > * {display:block}
  .inventory-table .inventory-mac {color:var(--secondary-text-color)}
  .inventory-table :is(.inventory-parent,.inventory-seen) {font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .inventory-table .inventory-tracking > * {width:fit-content}
  .inventory-table .inventory-tracking > .inventory-question {display:block}
  .inventory-table .inventory-tracking > .inventory-question {margin-block-start:4px}
  /* The box of a line, and the lines ticked. */
  .inventory-table .inventory-tick {width:20px;padding-inline:8px;vertical-align:middle}
  .inventory-tick input {display:block;width:20px;height:20px;margin:0;accent-color:var(--topology-accent);cursor:pointer}
  .inventory-line[data-selected] {background:color-mix(in srgb,var(--topology-accent) 8%,transparent)}
  .inventory-unseen {display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px}
  .inventory-unseen button {min-height:32px;margin:0;padding:4px 12px;border:1px solid var(--divider-color);border-radius:16px;background:transparent;
    color:var(--primary-text-color,CanvasText);font:inherit;font-size:var(--nc-font-s);cursor:pointer}
  .inventory-quiet {font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .inventory-note-line {display:block;padding-block-end:6px}
  .inventory-question {color:color-mix(in srgb,var(--warning-color,#b17822) 55%,var(--primary-text-color,#212121))}
  .inventory-table .inventory-actions {text-align:end}
  .inventory-actions button {margin:2px 0 2px 8px;min-height:32px;padding:4px 12px;border:1px solid var(--divider-color);border-radius:16px;background:transparent;
    color:var(--primary-text-color,CanvasText);font:inherit;font-size:var(--nc-font-s);white-space:nowrap;cursor:pointer}
  .inventory-actions button:hover {background:var(--lt-raised-hover)}
  .inventory-folded {display:none}
  /* Records of one device with changing private addresses, gathered under one line. */
  .inventory-private-group button {display:flex;align-items:center;gap:8px;min-height:36px;margin:0;padding:2px 0;border:0;background:transparent;
    color:var(--primary-text-color,CanvasText);font:inherit;font-size:var(--nc-font-m);font-weight:500;text-align:start;cursor:pointer}
  .inventory-private-group button::before {content:"";flex:none;width:7px;height:7px;margin-inline-end:4px;border-inline-end:2px solid currentColor;border-block-end:2px solid currentColor;transform:rotate(-45deg)}
  .inventory-private-group button[aria-expanded=true]::before {transform:rotate(45deg)}
  .inventory-line[data-grouped] > .inventory-device {padding-inline-start:20px}
  /* The head of a column is never cut in a word, whatever the column holds; with the room for it, it keeps one line. */
  @container (min-width:48rem) {.inventory-table thead :is(th,td) {white-space:nowrap}}
  /* Without the room for its columns, a line stacks: the name, its address, then what is known of the device. */
  @container (max-width:43rem) {
    .inventory-toolbar :is(.inventory-tool,.inventory-add) {display:none}
    .inventory-others.fold-menu {display:block}
    /* The search has its line, the discovery the room its neighbours leave. */
    .inventory-toolbar > input[type=search] {flex-basis:100%}
    .inventory-toolbar {gap:8px 6px}
    .inventory-toolbar > .inventory-discovery {flex:1 1 8rem;min-width:0}
    .inventory-toolbar > .inventory-discovery > .secondary-action {flex:1 1 0;min-width:0;padding:2px 12px;line-height:1.2;white-space:normal}
    .inventory-toolbar > :is(.inventory-filters,.inventory-others).fold-menu > summary {min-width:40px;padding-inline:12px}
    /* A menu opens under the whole line, wherever the line leaves its button, and as wide as a phone allows: with larger text, one long word still holds. */
    .inventory-toolbar {position:relative}
    .inventory-toolbar > :is(.inventory-filters,.inventory-others).fold-menu {position:static}
    .inventory-toolbar > :is(.inventory-filters,.inventory-others) > .fold-menu-body {max-width:calc(100vw - 48px)}
    .inventory-toolbar > .inventory-filters > .fold-menu-body {inset-inline:0 auto}
    .inventory-shortcuts {gap:6px}
    .inventory-shortcuts button {padding-inline:10px}
    .inventory-table,.inventory-table tbody,.inventory-table tr,.inventory-table td {display:block}
    .inventory-table thead,.inventory-line > :not(.inventory-device,.inventory-actions,.inventory-tick) {display:none}
    .inventory-table tr {padding:10px 8px;border-bottom:1px solid var(--divider-color)}
    .inventory-line:has(> .inventory-tick) {display:grid;grid-template-columns:36px minmax(0,1fr);align-items:start}
    .inventory-table tbody tr:last-child {border-bottom:0}
    .inventory-table tbody tr > td {padding:0;border:0}
    .inventory-table tbody tr > .inventory-tick {padding-block-start:4px}
    .inventory-table .inventory-name {min-height:28px}
    .inventory-folded {display:grid;justify-items:start;gap:4px}
    .inventory-address:empty {display:none}
    .inventory-address {font-size:var(--nc-font-s);font-variant-numeric:tabular-nums}
    .inventory-note-line {padding-block-end:2px}
    .inventory-table .inventory-actions {display:flex;flex-wrap:wrap;gap:8px;padding-block-start:8px;text-align:start}
    .inventory-actions button {margin:0}
  }
  /* Administration and Configuration: a closed section says what it holds or whether something needs doing there. */
  summary .section-state {margin-inline-start:8px;font-size:var(--nc-font-s);font-weight:400;color:var(--secondary-text-color)}
  .administration > details > summary .section-name {flex:none}
  .administration > details > summary .section-state {flex:1;min-width:0;margin-inline:16px 12px;font-size:var(--nc-font-s);font-weight:400;
    color:var(--secondary-text-color);text-align:end}
  .administration > details > summary .section-state[data-attention] {color:color-mix(in srgb,var(--warning-color,#b17822) 70%,var(--primary-text-color,CanvasText))}
  /* On a phone the state moves under the section name instead of being squeezed beside it. */
  @container (max-width:560px) {
    .administration > details > summary {flex-wrap:wrap;row-gap:2px}
    .administration > details > summary .section-name {flex:1 1 0;min-width:0}
    .administration > details > summary::after {order:2}
    .administration > details > summary .section-state {order:3;flex:1 0 100%;margin:0;text-align:start}
  }
  /* Configuration: one switch per line, its name and effect on the left. */
  .network-switch-text {display:flex;flex-direction:column;gap:2px;min-width:0}
  .network-switch-text small {color:var(--secondary-text-color);font-size:var(--nc-font-s)}
  .configuration > .alert-rules {margin:0;padding:12px 16px;border-radius:var(--lt-radius);background:var(--lt-raised)}
  /* A tab bar wider than its space fades on the side where more tabs wait. */
  nav[data-more-end] {mask-image:linear-gradient(to right,#000 calc(100% - 48px),transparent)}
  nav[data-more-start] {mask-image:linear-gradient(to left,#000 calc(100% - 48px),transparent)}
  nav[data-more-start][data-more-end] {mask-image:linear-gradient(to right,transparent,#000 48px,#000 calc(100% - 48px),transparent)}
  .card-summary .summary-short {display:none}
  /* On a phone the header stays compact and identical on every tab: status and Internet only. */
  @container (max-width:640px) {
    .card-summary .summary-full {display:none}
    .card-summary .summary-short {display:inline}
    :host(ha-network-center-panel) .card-header {min-height:0;padding-block:8px}
    :host(ha-network-center-panel) .card-header .card-illustration {display:none}
    :host(ha-network-center-panel) .card-header .card-signal {width:28px;height:28px}
    .card-header .header-tile:not(:first-child) {display:none}
  }
  /* Where the overview is one column, what is to do holds in its title too. */
  @container (max-width:739px) {
    .overview-watch-group[data-folds] .overview-watch-fold {display:flex}
    .overview-watch-group[data-folds] .overview-watch-name,.overview-watch-group[data-folds="closed"] .overview-watch-content {display:none}
  }
  @container (max-width:560px) {
    .overview-block {padding:12px 8px}
    .infrastructure-first {padding-inline-start:calc(min(var(--depth,0),4) * 12px)}
  }
`;
