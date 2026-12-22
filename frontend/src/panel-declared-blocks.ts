// Declared blocks of a record: the radios and Wi-Fi networks, the ports of a switch and the end-to-end rate.

interface LanTopologyView {
  radioBlock: typeof lanTopologyRadioBlock;
  portsBlock: typeof lanTopologyPortsBlock;
  pathRateBlock: typeof lanTopologyPathRateBlock;
}

LanTopologyView.prototype.radioBlock = lanTopologyRadioBlock;
LanTopologyView.prototype.portsBlock = lanTopologyPortsBlock;
LanTopologyView.prototype.pathRateBlock = lanTopologyPathRateBlock;

/**
 * What a radio equipment broadcasts: one column per radio with its name (its band, and its
 * place when two radios share a band), its standard, its declared capacity and the channel a
 * Wi-Fi listener hears it on, one row per network name. A cell names the end of the BSSID that
 * pair answers with, or says that the name is not broadcast on that radio.
 */
function lanTopologyRadioBlock(this: LanTopologyView, node: TopologyNode, editable: boolean): HTMLElement {
  const words = this.messages.radios, language = this.locale.language;
  const block = document.createElement("div");
  block.className = "record-radios";
  const head = document.createElement("div");
  head.className = "record-radios-head";
  const title = document.createElement("strong");
  title.textContent = this.messages.wifi;
  head.append(title);
  const role = [node.mesh_role ? words.mesh_roles[node.mesh_role] : "", node.backhaul ? words.backhauls[node.backhaul] : ""]
    .filter(Boolean).join(" · ");
  if (role) {
    const chip = document.createElement("span");
    chip.className = "record-radios-role";
    chip.textContent = role;
    head.append(chip);
  }
  block.append(head);
  const radios = node.wifi_radios ?? [];
  const names = [...new Set(radios.flatMap(radio => radio.networks.map(network => network.ssid ?? "")))];
  if (!radios.length) {
    const none = document.createElement("p");
    none.className = "record-radios-none";
    none.textContent = words.undeclared;
    block.append(none);
  } else {
    const table = document.createElement("table");
    // Whether something the radios announce is shown, and whether a load is: the notes say where it comes from.
    let announced = false, loads = false;
    const header = table.createTHead().insertRow();
    const corner = document.createElement("th");
    corner.scope = "col";
    corner.textContent = words.network;
    header.append(corner);
    for (const radio of radios) {
      const cell = document.createElement("th");
      cell.scope = "col";
      const band = document.createElement("strong");
      band.textContent = radio.band_ghz == null ? words.band_unknown
        : radioBandName(language, radio.band_ghz, radioPlace(radios, radio, item => item.band_ghz));
      cell.append(band);
      const channel = radioHeardChannel(radio, node.heard_radios);
      for (const text of radio.band_ghz == null ? [] : [radio.standard ? words.standards[radio.standard] : "",
        radio.max_rate_mbps ? rateText(language, radio.max_rate_mbps) : words.rate_unknown,
        channel == null ? "" : this.format(words.heard_channel, {channel: channel.toLocaleString(language)})].filter(Boolean)) {
        const line = document.createElement("small");
        line.textContent = text;
        cell.append(line);
      }
      // The load the radio announces about itself: its clients, then how busy its channel is.
      const load = radio.band_ghz == null ? undefined : radioHeardLoad(radio, node.heard_radios);
      if (load) {
        const line = document.createElement("small");
        const parts = [load.stations == null ? "" : this.plural(words.load_clients_one, words.load_clients_other, load.stations),
          load.utilization == null ? "" : this.format(words.load_busy, {percent: percentText(language, load.utilization)})].filter(Boolean);
        line.textContent = load.loaded ? this.format(words.loaded, {load: parts.join(" · ")}) : parts.join(" · ");
        line.className = "record-radios-load";
        if (load.loaded) line.dataset.tone = "warning";
        cell.append(line);
        announced = true;
        loads = true;
      }
      header.append(cell);
    }
    const body = table.createTBody();
    for (const name of names) {
      const row = body.insertRow();
      const label = document.createElement("th");
      label.scope = "row";
      const purpose = radios.flatMap(radio => radio.networks).find(network => (network.ssid ?? "") === name)?.purpose;
      label.textContent = name || words.network_unnamed;
      if (purpose) {
        const kind = document.createElement("small");
        kind.textContent = words.purposes[purpose];
        label.append(kind);
      }
      // How the network is protected, as a listener reads it; a network without a password stands out.
      const protections = networkHeardSecurity(radios, name, node.heard_radios);
      if (protections.length) {
        const kind = document.createElement("small");
        kind.className = "record-radios-security";
        kind.textContent = protections.map(security => words.securities[security]).join(" / ");
        if (protections.includes("open")) kind.dataset.tone = "warning";
        label.append(kind);
        announced = true;
      }
      row.append(label);
      for (const radio of radios) {
        const cell = row.insertCell();
        const found = radio.networks.filter(network => (network.ssid ?? "") === name);
        if (!found.length) {
          cell.textContent = words.not_broadcast;
          cell.dataset.empty = "";
          continue;
        }
        // The end of each BSSID tells the radios apart at a glance; the whole address is in the title.
        cell.textContent = found.map(network => network.bssid ? "…" + network.bssid.slice(-5).toUpperCase() : words.bssid_unread).join(", ");
        cell.title = found.map(network => network.bssid?.toUpperCase() ?? words.bssid_unread).join(", ");
      }
    }
    block.append(table);
    const aids = heardRoaming(node.heard_radios);
    if (aids) {
      const roaming = document.createElement("p");
      roaming.className = "record-radios-roaming";
      const name = document.createElement("strong");
      name.textContent = words.roaming;
      const value = document.createElement("span");
      value.textContent = aids.length
        ? this.format(words.roaming_announced, {aids: listText(language, aids.map(aid => "802.11" + aid))}) : words.roaming_none;
      roaming.append(name, value);
      if (aids.length) roaming.append(Object.assign(document.createElement("small"), {textContent: words.roaming_hint}));
      block.append(roaming);
      announced = true;
    }
    if (announced) {
      const note = document.createElement("p");
      note.className = "record-radios-note";
      const limit = this.snapshot?.thresholds?.radio_loaded_percent;
      note.textContent = [words.heard_note, loads && limit != null
        ? this.format(words.loaded_note, {percent: percentText(language, limit)}) : ""].filter(Boolean).join(" ");
      block.append(note);
    }
  }
  const waiting = (this.snapshot?.wifi_proposals ?? []).filter(item => item.node_id === node.node_id).length;
  if (waiting) {
    const proposed = document.createElement("p");
    proposed.className = "record-radios-proposed";
    proposed.textContent = this.plural(words.proposals_one, words.proposals_other, waiting);
    block.append(proposed);
  }
  if (editable) {
    const edit = document.createElement("button");
    edit.type = "button";
    edit.className = "secondary-action";
    edit.setAttribute("aria-haspopup", "dialog");
    edit.textContent = words.edit;
    edit.disabled = this.busy;
    edit.onclick = () => this.openRadios(node.node_id);
    block.append(edit);
  }
  return block;
}

/** The ports of a switch: those in use, deduced from what is declared under it, and the way to declare them. */
function lanTopologyPortsBlock(this: LanTopologyView, node: TopologyNode, editable: boolean): HTMLElement {
  const words = this.messages.ports, language = this.locale.language, ports = node.ports;
  const block = document.createElement("div");
  block.className = "record-ports";
  const head = document.createElement("div");
  head.className = "record-radios-head";
  const title = document.createElement("strong");
  title.textContent = words.title;
  head.append(title);
  const chip = (text: string, tone = "") => {
    const item = document.createElement("span");
    item.className = "record-radios-role";
    if (tone) item.dataset.tone = tone;
    item.textContent = text;
    head.append(item);
  };
  block.append(head);
  if (!ports) {
    const none = document.createElement("p");
    none.className = "record-radios-none";
    none.textContent = words.undeclared;
    block.append(none);
  } else {
    const free = ports.count - ports.used;
    if (ports.plugged > ports.count) chip(this.format(words.overflow, {plugged: ports.plugged, count: ports.count}), "warning");
    else {
      chip(this.format(new Intl.PluralRules(language).select(ports.used) === "one" ? words.used_one : words.used_other,
        {used: ports.used, count: ports.count}));
      if (free) chip(this.plural(words.free_one, words.free_other, free));
    }
    const speeds = [ports.speed_mbps ? rateText(language, ports.speed_mbps) : "",
      ports.fast ? ports.fast.count.toLocaleString(language) + " × " + rateText(language, ports.fast.speed_mbps) : ""].filter(Boolean);
    if (speeds.length) chip(speeds.join(" · "));
    const cell = (label: string, name: string, speed: string, kind: "uplink" | "used" | "free") => {
      const item = document.createElement("li");
      item.dataset.kind = kind;
      const port = document.createElement("small");
      port.textContent = label;
      item.append(port);
      if (name) {
        const who = document.createElement("span");
        who.textContent = name;
        item.append(who);
      }
      if (speed) {
        const rate = document.createElement("small");
        rate.textContent = speed;
        item.append(rate);
      }
      return item;
    };
    const snapshot = this.snapshot!;
    const parent = node.parent_id && takesPort(node) ? snapshot.nodes.find(item => item.node_id === node.parent_id) : undefined;
    const assigned = ports.assigned ?? {};
    // Numbered ports first, in order; then those in use whose number was not given; then the free ones.
    const numbered: [number, HTMLElement][] = [];
    const loose: HTMLElement[] = [];
    const speedOf = (item: TopologyNode) => item.link === "wired" && item.speed_mbps ? rateText(language, item.speed_mbps) : "";
    if (parent) {
      const label = (ports.uplink_port ? this.format(words.port, {number: ports.uplink_port}) : words.unnumbered) + " · " + words.uplink;
      const item = cell(label, parent.name, speedOf(node), "uplink");
      if (ports.uplink_port) numbered.push([ports.uplink_port, item]); else loose.push(item);
    }
    for (const child of switchPlugged(snapshot, node.node_id, language)) {
      const number = assigned[child.node_id];
      const item = cell(number ? this.format(words.port, {number}) : words.unnumbered, child.name, speedOf(child), "used");
      if (number) numbered.push([number, item]); else loose.push(item);
    }
    numbered.sort((a, b) => a[0] - b[0]);
    const grid = document.createElement("ul");
    grid.className = "record-ports-grid";
    grid.append(...numbered.map(([, item]) => item), ...loose);
    if (free > 0) {
      const taken = new Set(numbered.map(([number]) => number));
      // Free ports carry their number only when every port in use has one; a large switch counts them on one cell.
      if (!loose.length && ports.count <= 24) {
        for (let number = 1; number <= ports.count; number++) {
          if (!taken.has(number)) numbered.push([number, cell(this.format(words.port, {number}), words.free, "", "free")]);
        }
        numbered.sort((a, b) => a[0] - b[0]);
        grid.replaceChildren(...numbered.map(([, item]) => item));
      } else grid.append(cell(this.plural(words.free_one, words.free_other, free), "", "", "free"));
    }
    block.append(grid);
  }
  const note = document.createElement("p");
  note.className = "record-radios-none";
  note.textContent = words.note;
  block.append(note);
  if (editable) {
    const declare = document.createElement("button");
    declare.type = "button";
    declare.className = "secondary-action";
    declare.setAttribute("aria-haspopup", "dialog");
    declare.textContent = words.declare;
    declare.disabled = this.busy;
    declare.onclick = () => this.openPorts(node.node_id);
    block.append(declare);
  }
  return block;
}

/** The smallest declared capacity on the path to an equipment, with each link from the top of the network down. */
function lanTopologyPathRateBlock(this: LanTopologyView, node: TopologyNode): HTMLElement {
  const words = this.messages.ports, language = this.locale.language, rate = node.path_rate!;
  const byId = new Map(this.snapshot!.nodes.map(item => [item.node_id, item]));
  const above = (item: TopologyNode) => byId.get(item.parent_id ?? item.observed_wifi_parent_id ?? item.estimated_wifi_parent_id ?? "");
  const medium = (item: TopologyNode) => item.link === "wired" ? "wired"
    : item.link === "wifi" || item.link === "mesh" || !item.parent_id ? "wifi" : "other";
  const block = document.createElement("div");
  block.className = "record-path-rate";
  const head = document.createElement("div");
  head.className = "record-radios-head";
  const title = document.createElement("strong");
  title.textContent = words.path_title;
  const most = document.createElement("span");
  most.className = "record-radios-role";
  most.dataset.tone = "warning";
  most.textContent = this.format(words.at_most, {rate: rateText(language, rate.mbps)});
  head.append(title, most);
  const list = document.createElement("ol");
  const line = (name: string, link: string, value: string, limit: boolean) => {
    const item = document.createElement("li");
    item.toggleAttribute("data-limit", limit);
    const text = document.createElement("span");
    const who = document.createElement("span");
    who.textContent = name;
    const how = document.createElement("small");
    how.textContent = link;
    text.append(who, how);
    const figure = document.createElement("span");
    figure.textContent = value;
    item.append(text, figure);
    return item;
  };
  // The hops come from the equipment upwards; the path reads from the top of the network down.
  const hops = rate.hops.flatMap(hop => byId.has(hop.node_id) ? [{node: byId.get(hop.node_id)!, mbps: hop.mbps}] : []);
  const top = hops.length ? above(hops[hops.length - 1].node) : undefined;
  if (top?.is_root) list.append(line(top.name, words.hop_internet, "—", false));
  let limited = "";
  for (const hop of [...hops].reverse()) {
    const parent = above(hop.node), kind = medium(hop.node);
    const to = this.format(kind === "wired" ? words.hop_wired : kind === "wifi" ? words.hop_wifi : words.hop_other, {parent: parent?.name ?? "—"});
    const details = kind === "wifi" ? [hop.node.wifi_standard ? this.messages.radios.standards[hop.node.wifi_standard] : "",
      hop.node.wifi_band_ghz ? bandText(language, hop.node.wifi_band_ghz) : "", hop.mbps ? words.radio_rate : ""]
      : [hop.node.parent_port != null ? this.format(words.hop_port, {number: hop.node.parent_port}) : ""];
    const limit = hop.node.node_id === rate.limit;
    if (limit) limited = this.format(kind === "wifi" ? words.limited_wifi : words.limited_wired, {parent: parent?.name ?? "—"});
    list.append(line(hop.node.name, [to, ...details].filter(Boolean).join(" · "), hop.mbps ? rateText(language, hop.mbps) : words.not_declared, limit));
  }
  const undeclared = hops.filter(hop => !hop.mbps).length;
  const note = document.createElement("p");
  note.className = "record-radios-none";
  note.textContent = [limited, undeclared ? this.plural(words.undeclared_one, words.undeclared_other, undeclared) : "", words.path_note]
    .filter(Boolean).join(" ");
  block.append(head, list, note);
  return block;
}
