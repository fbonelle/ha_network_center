// Wi-Fi view: clients grouped by access point, or by router network while the access point is unknown.

interface LanTopologyView {
  renderWifiList: typeof lanTopologyRenderWifiList;
}

LanTopologyView.prototype.renderWifiList = lanTopologyRenderWifiList;

function lanTopologyRenderWifiList(this: LanTopologyView, snapshot: Snapshot, statuses: Record<string, string>, nodes: TopologyNode[], matching: Set<string> | null): void {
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
  this.list.replaceChildren();
  const compare = this.alphabetical();
  const stationName = (id: string) => parents.get(id)?.name ?? this.messages.unknown_access_point;
  for (const {station,hint,hints,members} of [...stations.values()].sort((a,b) =>
    compare(stationName(a.station),stationName(b.station)) || compare(a.hint,b.hint) || a.station.localeCompare(b.station))) {
    // One title per group: the access point and its clients, or, for clients only known
    // on a router's network, that network with its access point still to identify.
    const heading = document.createElement("h3");
    heading.className = "wifi-station-heading";
    const plural = new Intl.PluralRules(this.locale.language).select(members.length) === "one";
    const clients = this.format(plural ? this.messages.home.wifi_clients_one : this.messages.home.wifi_clients_other,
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
      : value === this.messages.wifi_last_known ? groups.origin_last_known : groups.origin_declared;
    explanation.textContent = hints.size > 1
      ? this.format(groups.mixed, {origins: [...hints].map(([value, count]) =>
        origin(value) + " (" + count.toLocaleString(this.locale.language) + ")").join(", ")})
      : hint === this.messages.wifi_observed ? groups.observed
      : hint === this.messages.wifi_estimated_by_ip ? groups.estimated
      : hint === this.messages.radios.deduced_ap ? this.messages.radios.group_deduced
      : hint === this.messages.wifi_last_known ? groups.last_known
      : hint === this.messages.network_only ? groups.network
      : station ? groups.declared : groups.unknown;
    // Only the clients that answer are offered for placement: absent ones wait for evidence,
    // and those whose unknown access point was accepted are not asked about again.
    const present = members.filter(isWaitingPlacement);
    if (unplaced && present.length) {
      const attach = document.createElement("button");
      attach.type = "button";
      attach.className = "secondary-action";
      attach.textContent = this.format(groups.attach, {count: present.length});
      attach.onclick = () => this.openWaitingPlacement(present.map(node => node.node_id));
      explanation.append(" ", attach);
    }
    const tiles = document.createElement("ul");
    tiles.className = "wifi-tiles";
    for (const node of members.sort((a,b) => compare(a.name,b.name) || a.node_id.localeCompare(b.node_id))) {
      const item = document.createElement("li");
      const tile = document.createElement("button");
      tile.type = "button";
      tile.className = "wifi-tile";
      tile.dataset.liveNode = node.node_id;
      tile.dataset.health = node.effective_status;
      tile.setAttribute("aria-pressed", String(this.selection === node.node_id));
      tile.dataset.kind = node.node_type ?? "device";
      // Fixed two-line tile: a round badge, the name with its radio band, then one
      // status line. The status pill stays in the DOM for live updates; the style
      // sheet only shows it when the device needs attention.
      const dot = document.createElement("span");
      dot.className = "wifi-badge";
      dot.setAttribute("aria-hidden", "true");
      dot.append(equipmentIcon(node.node_type, node.icon));
      const title = document.createElement("strong");
      const name = document.createElement("span");
      name.className = "wifi-name";
      name.textContent = node.name;
      title.append(name);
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
    this.list.append(heading, explanation, tiles);
  }
  if (!stations.size) this.list.textContent = this.messages.no_wi_fi_devices_to_display;
  return;
}
