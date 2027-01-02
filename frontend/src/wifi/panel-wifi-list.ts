// Wi-Fi view: clients grouped by access point, or by router network while the access point is unknown.

interface LanTopologyView {
  renderWifiList: typeof lanTopologyRenderWifiList;
  readWifiAdvice: typeof lanTopologyReadWifiAdvice;
  answerAdvice: typeof lanTopologyAnswerAdvice;
  askAnalysis: typeof lanTopologyAskAnalysis;
}

LanTopologyView.prototype.renderWifiList = lanTopologyRenderWifiList;
LanTopologyView.prototype.readWifiAdvice = lanTopologyReadWifiAdvice;
LanTopologyView.prototype.answerAdvice = lanTopologyAnswerAdvice;
LanTopologyView.prototype.askAnalysis = lanTopologyAskAnalysis;

/** Asks for the advice when what it is worked out from changed; the former answer stays until the new one. */
function lanTopologyReadWifiAdvice(this: LanTopologyView) {
  const hass = this.current;
  // Setting one aside answers with the advice too: nothing is read until it has.
  if (!hass || !this.snapshot || this.advice.saving) return;
  const key = this.feed.epoch + "|" + adviceSignature(this.snapshot);
  if (this.advice.key === key) return;
  const reading = this.advice.reading = {};
  this.advice.key = key;
  this.advice.failed = false;
  hass.callWS<WifiAdvice>({type: "ha_network_center/wifi_advice", arranged: true, modes: true}).then(answer => {
    if (this.advice.reading !== reading) return;
    this.advice.reading = undefined;
    this.advice.answer = answer;
    if (this.view === "wifi") this.render();
  }).catch((error: unknown) => {
    console.debug("[ha_network_center] Wi-Fi advice unavailable: code=%s", requestErrorCode(error));
    if (this.advice.reading !== reading) return;
    this.advice.reading = undefined;
    this.advice.failed = true;
    this.advice.answer = undefined;
    if (this.view === "wifi") this.render();
  });
}

/** Saves an answer about the advice (one set aside or taken back, what a band is for), one at a time; the focus stays on it, or goes to what follows it. */
async function lanTopologyAnswerAdvice(this: LanTopologyView, answer: {type: string} & Record<string, unknown>, control: string) {
  const hass = this.current;
  if (!hass || this.advice.saving) return;
  this.advice.saving = true;
  this.advice.refused = false;
  // A reading still under way does not know this answer: it is given up, and made again once this one is saved.
  if (this.advice.reading) this.advice.key = this.advice.reading = undefined;
  try {
    this.advice.answer = await hass.callWS<WifiAdvice>(answer);
  } catch (error) {
    console.warn("[ha_network_center] An answer about the Wi-Fi advice was not saved: code=%s", requestErrorCode(error));
    this.advice.refused = true;
    // What was told no longer stands: it is asked again at once.
    this.advice.key = undefined;
  }
  this.advice.saving = false;
  this.render();
  const button = this.list.querySelector<HTMLElement>(control), fold = button?.closest<HTMLDetailsElement>(".advice-aside");
  // Inside the folded list its command is out of reach: the focus goes to the list itself.
  (fold && !fold.open ? fold.querySelector("summary") : button)?.focus();
}

/** Asks the Wi-Fi listeners to analyse the channels, now or every hour; where they stand comes with the snapshot. */
async function lanTopologyAskAnalysis(this: LanTopologyView, hourly?: boolean) {
  const hass = this.current;
  if (!hass || this.advice.asking) return;
  const told = this.advice.askRefused;
  this.advice.asking = true;
  this.advice.askRefused = false;
  // The switch shows the answer it was given until the snapshot follows: it is drawn again for a refusal only.
  if (hourly === undefined || told) this.render();
  try {
    await hass.callWS({type: "ha_network_center/analyze_channels", ...(hourly === undefined ? {} : {hourly})});
  } catch (error) {
    console.warn("[ha_network_center] Channel analysis could not be asked: code=%s", requestErrorCode(error));
    this.advice.askRefused = true;
  }
  this.advice.asking = false;
  if (hourly === undefined || this.advice.askRefused) this.render();
}

function lanTopologyRenderWifiList(this: LanTopologyView, snapshot: Snapshot, statuses: Record<string, string>, nodes: TopologyNode[], matching: Set<string> | null): void {
  // The panel offers the networks and the advice beside the clients; the Lovelace card stays the list.
  if (this.hasAttribute("data-embedded")) {
    this.readWifiAdvice();
    if (this.wifiMode === "networks") {
      this.arrangeWifi([]);
      const active = (this.list.getRootNode() as ShadowRoot).activeElement as HTMLElement | null, held = this.list.contains(active) ? active?.dataset.kept : undefined, top = this.list.scrollTop;
      this.list.replaceChildren(drawWifiNetworks(snapshot, this.locale, networks => this.openNetworks(networks)));
      if (held) this.list.querySelector<HTMLElement>(`[data-kept="${CSS.escape(held)}"]`)?.focus({preventScroll: true});
      this.list.scrollTop = top;
      return;
    }
    if (this.wifiMode === "advice") {
      this.arrangeWifi([]);
      // Drawn again at each revision: the control in use, the open folds and the place in the page stay.
      const top = this.list.scrollTop, open = new Set([...this.list.querySelectorAll<HTMLDetailsElement>("details[data-fold]")].filter(fold => fold.open).map(fold => fold.dataset.fold));
      const active = (this.list.getRootNode() as ShadowRoot).activeElement as HTMLElement | null, held = this.list.contains(active) ? active?.dataset.kept : undefined;
      this.list.replaceChildren(drawWifiAdvice(this.advice, snapshot, this.locale, {
        inspect: id => void this.selectNode(id), setAside: (token, aside, follow) => void this.answerAdvice(
          {type: "ha_network_center/set_aside_wifi_advice", token, aside, arranged: true, modes: true},
          '[data-advice-token="' + follow + '"],[data-advice-devices~="' + follow + '"]'),
        setMode: (band, mode) => void this.answerAdvice({type: "ha_network_center/set_wifi_mode", band_ghz: band, mode}, '[data-advice-band="' + band + '"] .nc-segmented [aria-checked="true"]'),
        saving: this.advice.saving, refused: this.advice.refused}));
      for (const fold of this.list.querySelectorAll<HTMLDetailsElement>("details[data-fold]")) fold.open = open.has(fold.dataset.fold);
      if (held) this.list.querySelector<HTMLElement>(`[data-kept="${CSS.escape(held)}"]`)?.focus({preventScroll: true});
      this.list.scrollTop = top;
      return;
    }
  }
  // One group per access point: clients attached by different evidence share it, and its
  // explanation names each origin. Clients only known on a router's network form their own group.
  const stations = new Map<string, {station:string; hint:string; hints:Map<string, number>; members:TopologyNode[]}>();
  const parents = new Map(snapshot.nodes.map(node => [node.node_id, node]));
  for (const node of nodes) {
    if (!matching?.has(node.node_id)) continue;
    const station = node.parent_id && parents.has(node.parent_id) ? node.parent_id : "";
    const hint = node.mapAssociation === "network" ? this.messages.network_only
      : node.mapAssociation === "estimated" ? estimatedLabel(this.messages, node)
      : node.mapAssociation === "last_known" ? this.messages.wifi_last_known
      : node.observed_wifi_parent_id === station ? this.messages.wifi_observed : "";
    const key = JSON.stringify([station,hint === this.messages.network_only]);
    const group = stations.get(key) ?? {station,hint,hints:new Map<string, number>(),members:[]};
    group.members.push(node);
    group.hints.set(hint, (group.hints.get(hint) ?? 0) + 1);
    stations.set(key,group);
  }
  // Drawn again at each revision: the tile in use keeps the focus.
  const drawn: (Node | string)[] = [];
  const compare = this.alphabetical();
  // The clients in view tell how many have a weak signal; all of them, whether there is a signal to order by.
  const words = this.messages.link;
  this.arrangeWifi([...stations.values()].flatMap(group => group.members), nodes);
  if (this.wifiWeakOnly) {
    for (const [key, group] of stations) {
      group.members = group.members.filter(node => node.link_quality?.signal_level === "weak");
      if (!group.members.length) stations.delete(key);
    }
  }
  // The weakest signal first; a client without a signal comes after those that have one.
  const bySignal = (a: TopologyNode, b: TopologyNode) =>
    (a.link_quality?.signal_dbm ?? Infinity) - (b.link_quality?.signal_dbm ?? Infinity);
  const stationName = (id: string) => parents.get(id)?.name ?? this.messages.unknown_access_point;
  for (const {station,hint,hints,members} of [...stations.values()].sort((a,b) =>
    compare(stationName(a.station),stationName(b.station)) || compare(a.hint,b.hint) || a.station.localeCompare(b.station))) {
    // One title per group: the access point and its clients, or, for clients only known
    // on a router's network, that network with its access point still to identify.
    const heading = document.createElement("h3");
    heading.className = "wifi-station-heading";
    const clients = this.format(pluralText(pluralForms(this.messages.home, "wifi_clients"), this.locale.language, members.length),
      {count: members.length.toLocaleString(this.locale.language)});
    // An access point also names its newest Wi-Fi standard and its bands, once its radios are declared.
    const radios = parents.has(station) ? radioSummary(this.messages, this.locale.language, parents.get(station)!) : "";
    heading.textContent = hint === this.messages.network_only
      ? [this.format(this.messages.home.network_tile, {router: stationName(station)}), this.messages.home.access_point_unknown, clients].join(" · ")
      : [stationName(station), radios, clients].filter(Boolean).join(" · ");
    // Each group says where its attachment comes from; clients whose access point is
    // unknown can be given one from here, with the grouped placement editor.
    const groups = this.messages.wifi_groups;
    const explanation = document.createElement("p");
    explanation.className = "wifi-group-hint";
    const unplaced = !station || hint === this.messages.network_only;
    const origin = (value: string) => value === this.messages.wifi_observed ? groups.origin_observed
      : value === this.messages.wifi_estimated_by_ip ? groups.origin_estimated
      : value === this.messages.radios.deduced_ap ? this.messages.radios.origin_deduced
      : value === this.messages.radios.listener_ap ? this.messages.radios.origin_listener
      : value === this.messages.wifi_last_known ? groups.origin_last_known : groups.origin_declared;
    explanation.textContent = hints.size > 1
      ? this.format(groups.mixed, {origins: [...hints].map(([value, count]) =>
        origin(value) + " (" + count.toLocaleString(this.locale.language) + ")").join(", ")})
      : hint === this.messages.wifi_observed ? groups.observed
      : hint === this.messages.wifi_estimated_by_ip ? groups.estimated
      : hint === this.messages.radios.deduced_ap ? this.messages.radios.group_deduced
      : hint === this.messages.radios.listener_ap ? this.messages.radios.group_listener
      : hint === this.messages.wifi_last_known ? groups.last_known
      : hint === this.messages.network_only ? groups.network
      : station ? groups.declared : groups.unknown;
    // Only the clients that answer are offered for placement: absent ones wait for evidence,
    // and those whose unknown access point was accepted are not asked about again.
    const present = members.filter(isWaitingPlacement);
    const inGroup = new Set(members.map(node => node.node_id));
    const named = unplaced ? accessPointsToIdentify(this.snapshot).filter(item => item.node_ids.some(id => inGroup.has(id))) : [];
    if (unplaced && present.length) {
      const attach = document.createElement("button");
      attach.type = "button";
      attach.className = "secondary-action";
      attach.textContent = this.format(groups.attach, {count: present.length});
      attach.onclick = () => this.openWaitingPlacement(present.map(node => node.node_id));
      explanation.append(" ", attach);
    }
    if (named.length) {
      const identify = document.createElement("button");
      identify.type = "button";
      identify.className = "secondary-action";
      identify.textContent = this.messages.unknown_ap.action;
      identify.onclick = () => this.openAccessPoints(named);
      explanation.append(" ", identify);
    }
    const tiles = document.createElement("ul");
    tiles.className = "wifi-tiles";
    for (const node of members.sort((a,b) => (this.wifiSort === "signal" ? bySignal(a,b) : 0) || compare(a.name,b.name) || a.node_id.localeCompare(b.node_id))) {
      const item = document.createElement("li");
      const tile = document.createElement("button");
      tile.type = "button";
      tile.className = "wifi-tile";
      // Its signal and its state change with the network: the device is what tells its tile from one drawing to the next.
      tile.dataset.kept = "device:" + node.node_id;
      tile.dataset.liveNode = node.node_id;
      tile.dataset.health = node.effective_status;
      tile.setAttribute("aria-pressed", String(this.selection === node.node_id));
      tile.dataset.kind = node.node_type ?? "device";
      // Fixed two-line tile: a round badge, the name with its radio band, then one
      // status line: the address and the band, or the state and the address of a device that is
      // not online, whose band is in its record. The status pill stays in the DOM for live
      // updates; the style sheet only shows it when the device needs attention.
      const dot = document.createElement("span");
      dot.className = "wifi-badge";
      dot.setAttribute("aria-hidden", "true");
      dot.append(equipmentIcon(node.node_type, node.icon));
      const title = document.createElement("strong");
      const name = document.createElement("span");
      name.className = "wifi-name";
      name.textContent = node.name;
      title.append(name);
      // The signal of the client, when one is read: its bars and its figure in dBm. The number of
      // bars and their colour tell the level, whose word stays in the tooltip and in the name read aloud.
      const quality = node.link_quality;
      if (quality?.signal_dbm != null && quality.signal_level) {
        const signal = document.createElement("span");
        signal.className = "wifi-signal";
        signal.dataset.level = quality.signal_level;
        const figure = document.createElement("span");
        figure.className = "wifi-dbm";
        figure.textContent = this.format(words.tile_dbm, {dbm: dbmText(this.locale.language, quality.signal_dbm)});
        signal.append(signalBars(quality.signal_level), figure);
        // An old measurement is marked and says when it was taken.
        signal.toggleAttribute("data-stale", !!quality.signal_stale);
        signal.title = [this.format(words.signal_value, {dbm: dbmText(this.locale.language, quality.signal_dbm), level: words.levels[quality.signal_level]}),
          quality.signal_stale ? words.tile_old + (quality.signal_at ? " · " + agoText(this.locale.language, quality.signal_at) : "") : "",
          negotiatedText(this.locale.language, quality)].filter(Boolean).join(" · ");
        signal.setAttribute("aria-label", this.format(words.tile_signal, {level: words.levels[quality.signal_level], dbm: dbmText(this.locale.language, quality.signal_dbm)}));
        signal.setAttribute("role", "img");
        title.append(signal);
      }
      const line = document.createElement("span");
      line.className = "wifi-line";
      line.append(statusPill(node.effective_status, statuses[node.effective_status] ?? this.messages.unknown));
      // The IP address, or the MAC address when no IP is known.
      if (node.ip || node.mac_addresses?.length) {
        const address = document.createElement("small");
        address.textContent = node.ip ?? macText(node);
        line.append(address);
      }
      this.appendBand(line, node);
      tile.append(dot, title, line);
      tile.addEventListener("click", () => void this.selectNode(node.node_id));
      item.append(tile);
      tiles.append(item);
    }
    drawn.push(heading, explanation, tiles);
  }
  if (!stations.size) drawn.push(this.messages.no_wi_fi_devices_to_display);
  replaceShown(this.list, drawn.map(part => typeof part === "string" ? document.createTextNode(part) : part));
  return;
}
