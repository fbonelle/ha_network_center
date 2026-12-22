// Administration › To do: one card per finding with its action, and the windows those actions open.

interface AdminWorkshop {
  staleFaults: typeof adminWorkshopStaleFaults;
  contradictions: typeof adminWorkshopContradictions;
  todoCount: typeof adminWorkshopTodoCount;
  anonymous: typeof adminWorkshopAnonymous;
  enableReverseDns: typeof adminWorkshopEnableReverseDns;
  enableNameProbes: typeof adminWorkshopEnableNameProbes;
  backboneChanges: typeof adminWorkshopBackboneChanges;
  acknowledgeAddressChanges: typeof adminWorkshopAcknowledgeAddressChanges;
  lostSources: typeof adminWorkshopLostSources;
  acknowledgeLostSources: typeof adminWorkshopAcknowledgeLostSources;
  radiosToComplete: typeof adminWorkshopRadiosToComplete;
  renderTodo: typeof adminWorkshopRenderTodo;
  confirmSwitchOff: typeof adminWorkshopConfirmSwitchOff;
  confirmUnmanaged: typeof adminWorkshopConfirmUnmanaged;
  confirmRemoveIgnored: typeof adminWorkshopConfirmRemoveIgnored;
  switchOff: typeof adminWorkshopSwitchOff;
}

AdminWorkshop.prototype.staleFaults = adminWorkshopStaleFaults;
AdminWorkshop.prototype.contradictions = adminWorkshopContradictions;
AdminWorkshop.prototype.todoCount = adminWorkshopTodoCount;
AdminWorkshop.prototype.anonymous = adminWorkshopAnonymous;
AdminWorkshop.prototype.enableReverseDns = adminWorkshopEnableReverseDns;
AdminWorkshop.prototype.enableNameProbes = adminWorkshopEnableNameProbes;
AdminWorkshop.prototype.backboneChanges = adminWorkshopBackboneChanges;
AdminWorkshop.prototype.acknowledgeAddressChanges = adminWorkshopAcknowledgeAddressChanges;
AdminWorkshop.prototype.lostSources = adminWorkshopLostSources;
AdminWorkshop.prototype.acknowledgeLostSources = adminWorkshopAcknowledgeLostSources;
AdminWorkshop.prototype.radiosToComplete = adminWorkshopRadiosToComplete;
AdminWorkshop.prototype.renderTodo = adminWorkshopRenderTodo;
AdminWorkshop.prototype.confirmSwitchOff = adminWorkshopConfirmSwitchOff;
AdminWorkshop.prototype.confirmUnmanaged = adminWorkshopConfirmUnmanaged;
AdminWorkshop.prototype.confirmRemoveIgnored = adminWorkshopConfirmRemoveIgnored;
AdminWorkshop.prototype.switchOff = adminWorkshopSwitchOff;

/** Equipment that has not answered for the configured number of days, oldest first. */
function adminWorkshopStaleFaults(this: AdminWorkshop, snapshot: Snapshot) {
  const days = snapshot.supervision?.stale_fault_days ?? 3;
  const limit = Date.now() / 1000 - days * 86400;
  const opened = new Map<string, number>();
  for (const incident of snapshot.incidents) {
    if (incident.opened_at) opened.set(incident.cause, Math.min(opened.get(incident.cause) ?? Infinity, incident.opened_at));
  }
  return snapshot.nodes.map(node => ({node, since: Math.min(node.last_answer ?? Infinity, opened.get(node.node_id) ?? Infinity)}))
    .filter(({node, since}) => node.own_status === "offline" && !node.switched_off && !node.maintenance
      && node.setup?.tracking === "supervise" && Number.isFinite(since) && since <= limit)
    .sort((a, b) => a.since - b.since);
}

function adminWorkshopContradictions(this: AdminWorkshop, snapshot: Snapshot) {
  return snapshot.nodes.filter(node => (node.wifi_issues ?? []).length > 0).length;
}

function adminWorkshopTodoCount(this: AdminWorkshop, snapshot: Snapshot) {
  const inventory = this.inventory ? (this.inventory.review + this.inventory.fresh > 0 ? 1 : 0) : 0;
  return (this.staleFaults(snapshot).length ? 1 : 0) + (this.host.waitingNodeIds().length ? 1 : 0)
    + (this.contradictions(snapshot) ? 1 : 0) + (!this.host.waitingNodeIds().length && snapshot.nodes.some(node => node.link_to_specify) ? 1 : 0) + inventory + (this.host.sourcesNeedAttention() ? 1 : 0)
    + (snapshot.nodes.some(node => node.address_missing?.length) ? 1 : 0)
    + (snapshot.nodes.some(node => node.suggested_name) || this.anonymous(snapshot).length ? 1 : 0)
    + (snapshot.address_findings?.address_gaps.length ? 1 : 0)
    + (snapshot.address_findings?.stale_ignored.length ? 1 : 0)
    + (snapshot.address_findings?.dead_links?.length ? 1 : 0)
    + (this.lostSources(snapshot).length ? 1 : 0)
    + (this.backboneChanges(snapshot).length ? 1 : 0)
    + (planPoints(snapshot.address_plans) ? 1 : 0)
    + (this.radiosToComplete(snapshot).length ? 1 : 0);
}

/** Which ways of asking for a name are off: the mDNS and NetBIOS probes, and reverse DNS. */
function nameProbesOff(snapshot: Snapshot) {
  const controls = snapshot.network_controls;
  return {probes: controls?.probe_mdns === false || controls?.probe_netbios === false, reverse: controls?.reverse_dns === false};
}

/** Equipment still named by its MAC address that no source names, while a way of asking for its name is off. */
function adminWorkshopAnonymous(this: AdminWorkshop, snapshot: Snapshot) {
  const off = nameProbesOff(snapshot);
  if (!off.probes && !off.reverse) return [];
  return snapshot.nodes.filter(node => namedByMac(node.name) && !node.suggested_name);
}

async function adminWorkshopEnableNameProbes(this: AdminWorkshop) {
  const hass = this.host.hass();
  if (!hass) return;
  try {
    for (const key of ["probe_mdns", "probe_netbios"]) {
      await hass.callWS({type: "ha_network_center/set_network_control", key, enabled: true});
    }
    console.info("[ha_network_center] mDNS and NetBIOS probes turned on from Administration");
  } catch (error) {
    console.warn("[ha_network_center] Name probes could not be turned on: code=%s", requestErrorCode(error));
    this.host.showToast(this.host.messages().addresses.probes_enable_failed);
  }
}

async function adminWorkshopEnableReverseDns(this: AdminWorkshop) {
  const hass = this.host.hass();
  if (!hass) return;
  try {
    await hass.callWS({type: "ha_network_center/set_network_control", key: "reverse_dns", enabled: true});
    console.info("[ha_network_center] Reverse DNS turned on from Administration");
  } catch (error) {
    console.warn("[ha_network_center] Reverse DNS could not be turned on: code=%s", requestErrorCode(error));
    this.host.showToast(this.host.messages().addresses.reverse_enable_failed);
  }
}

/** Backbone equipment whose IP address changed in the last week and that nobody acknowledged. */
function adminWorkshopBackboneChanges(this: AdminWorkshop, snapshot: Snapshot) {
  const byId = new Map(snapshot.nodes.map(node => [node.node_id, node]));
  return (snapshot.address_findings?.backbone_changes ?? []).flatMap(change => {
    const node = byId.get(change.node_id);
    return node ? [{node, change}] : [];
  });
}

async function adminWorkshopAcknowledgeAddressChanges(this: AdminWorkshop, nodeIds: string[]) {
  const hass = this.host.hass();
  if (!hass) return;
  try {
    await hass.callWS({type: "ha_network_center/acknowledge_address_changes", node_ids: nodeIds});
    console.info("[ha_network_center] Acknowledged backbone address changes: count=%d", nodeIds.length);
  } catch (error) {
    console.warn("[ha_network_center] Acknowledgement of address changes refused: code=%s", requestErrorCode(error));
    this.host.showToast(this.host.messages().addresses.todo_backbone_failed);
  }
}

/** The records that lost a source entity Home Assistant deleted, with the fields that read it. */
function adminWorkshopLostSources(this: AdminWorkshop, snapshot: Snapshot) {
  const byId = new Map(snapshot.nodes.map(node => [node.node_id, node]));
  return (snapshot.lost_sources ?? []).flatMap(item => {
    const node = byId.get(item.node_id);
    return node ? [{node, fields: item.fields}] : [];
  });
}

async function adminWorkshopAcknowledgeLostSources(this: AdminWorkshop, nodeIds: string[]) {
  const hass = this.host.hass();
  if (!hass) return;
  try {
    await hass.callWS({type: "ha_network_center/acknowledge_lost_sources", node_ids: nodeIds});
    console.info("[ha_network_center] Acknowledged lost sources: count=%d", nodeIds.length);
  } catch (error) {
    console.warn("[ha_network_center] Acknowledgement of lost sources refused: code=%s", requestErrorCode(error));
    this.host.showToast(this.host.messages().addresses.todo_backbone_failed);
  }
}

/** Whether an equipment declares a network name whose band is not given yet. */
function radiosLackBand(node: {wifi_radios?: WifiRadio[]}): boolean {
  return (node.wifi_radios ?? []).some(radio => radio.band_ghz == null && radio.networks.some(network => network.ssid));
}

/**
 * Radio equipment whose declaration can be completed: a network the clients report, a name
 * without its band, or a standard or a channel width a Wi-Fi listener hears of a radio that
 * does not specify it.
 */
function adminWorkshopRadiosToComplete(this: AdminWorkshop, snapshot: Snapshot) {
  const proposed = new Set((snapshot.wifi_proposals ?? []).map(item => item.node_id));
  return snapshot.nodes.filter(node => proposed.has(node.node_id) || radiosLackBand(node) || radiosHeardToFill(node));
}

function adminWorkshopRenderTodo(this: AdminWorkshop) {
  const panel = this.panels.get("todo")!;
  const snapshot = this.host.snapshot()!;
  const m = this.host.messages();
  const w = m.workshop;
  const language = this.host.language();
  const cards: HTMLElement[] = [];
  const stale = this.staleFaults(snapshot);
  if (stale.length) {
    const days = snapshot.supervision?.stale_fault_days ?? 3;
    // The sentence gives the oldest date, with the month in full: an abbreviated month
    // would end the sentence on two full stops.
    const date = new Intl.DateTimeFormat(language, {day: "numeric", month: "long", timeZone: this.host.timeZone()})
      .format(new Date(stale[0].since * 1000));
    const list = document.createElement("ul");
    list.className = "nc-todo-list";
    list.hidden = !this.expandedStale;
    for (const {node, since} of stale) {
      const item = document.createElement("li");
      const name = document.createElement("button");
      name.type = "button";
      name.className = "nc-link";
      name.textContent = node.name;
      name.onclick = () => this.host.openNode(node.node_id);
      const when = document.createElement("small");
      when.textContent = new Intl.DateTimeFormat(language, {day: "numeric", month: "short", timeZone: this.host.timeZone()})
        .format(new Date(since * 1000));
      item.append(name, when, this.button(w.switch_off_one, "quiet", () => void this.switchOff([node])));
      list.append(item);
    }
    cards.push(this.card("critical", this.host.plural(w.stale_title_one, w.stale_title_other, days),
      this.host.plural(w.stale_one, w.stale_other, stale.length).replace("{date}", date) + " " + w.stale_hint, [
        this.button(this.expandedStale ? w.hide_list : w.show_list.replace("{count}", stale.length.toLocaleString(language)),
          "secondary", () => { this.expandedStale = !this.expandedStale; this.renderTodo(); }),
        this.button(w.switch_off_all, "quiet", () => this.confirmSwitchOff(stale.map(item => item.node))),
      ], list));
  }
  // The devices that answer while nothing says where they are attached, on one card: the Wi-Fi
  // clients without a known access point, the clients seen on a cable without knowing where, and
  // the equipment whose link no source has told for the time set in the thresholds. One window
  // asks each the question that fits it.
  const waiting = this.host.waitingNodeIds();
  const unlinked = snapshot.nodes.filter(node => node.link_to_specify && !waiting.includes(node.node_id))
    .sort((a, b) => a.name.localeCompare(b.name, language, {numeric: true}));
  if (waiting.length || unlinked.length) {
    const w2 = m.waiting_placement;
    const byId = new Map(snapshot.nodes.map(node => [node.node_id, displayNode(node)]));
    const wired = waiting.filter(id => { const node = byId.get(id); return !!node && seenWired(node); }).length;
    const days = (snapshot.thresholds?.link_unknown_days ?? 3).toLocaleString(language, {style: "unit", unit: "day", unitDisplay: "long"});
    const parts = [
      waiting.length - wired ? this.host.plural(w2.todo_ap_one, w2.todo_ap_other, waiting.length - wired) : "",
      wired ? this.host.plural(w2.todo_wired_one, w2.todo_wired_other, wired) : "",
      unlinked.length ? this.host.plural(w2.todo_link_one, w2.todo_link_other, unlinked.length).replace("{days}", days) : "",
    ].filter(Boolean);
    // An absent client is never asked: counted apart, so the card says why it is not in the window.
    const counts = countUnplaced(snapshot.nodes.map(displayNode));
    const absent = counts.offline + counts.resting;
    const total = waiting.length + unlinked.length;
    cards.push(this.card("warning", w2.todo_title.replace("{count}", total.toLocaleString(language)),
      w2.todo_lead.replace("{parts}", parts.join(", "))
        + (absent ? " " + w2.todo_absent.replace("{count}", absent.toLocaleString(language)) : ""),
      [this.button(w2.todo_place, "secondary", () => this.host.openWaitingPlacement([...waiting, ...unlinked.map(node => node.node_id)]))]));
  }
  const contradictions = this.contradictions(snapshot);
  if (contradictions) {
    cards.push(this.card("warning", w.coherence_title, this.host.plural(w.coherence_one, w.coherence_other, contradictions),
      [this.button(w.coherence_action, "secondary", () => this.host.openInconsistencies())]));
  }
  if (this.inventory) {
    const {review, fresh} = this.inventory;
    const parts = [
      fresh ? this.host.plural(w.fresh_one, w.fresh_other, fresh) : "",
      review ? this.host.plural(w.review_one, w.review_other, review) : "",
    ].filter(Boolean);
    if (parts.length) {
      cards.push(this.card("info", w.inventory_title, parts.join(" · "),
        [this.button(w.inventory_action, "secondary", () => this.host.openInventory(review ? "duplicates" : "new_devices"))]));
    }
  } else if (!this.inventoryRead) {
    // The inventory is read once, when To do is first shown.
    this.inventoryRead = true;
    void this.host.inventoryCounts().then(counts => {
      this.inventory = counts;
      if (counts) this.update();
    });
  }
  // Equipment that answers without a known address, and equipment still named by its MAC
  // address: each line opens the record, where the address is typed or the name taken.
  const a = m.addresses;
  // The thresholds in force give the periods these cards speak of.
  const limits = snapshot.thresholds;
  const listed = (key: "addresses" | "names" | "gaps" | "backbone" | "dead" | "lost", nodes: TopologyNode[], note: (node: TopologyNode) => string) => {
    const list = document.createElement("ul");
    list.className = "nc-todo-list";
    list.hidden = !this.expandedLists.has(key);
    for (const node of nodes) {
      const item = document.createElement("li");
      const name = document.createElement("button");
      name.type = "button";
      name.className = "nc-link";
      name.textContent = node.name;
      name.onclick = () => this.host.openNode(node.node_id);
      const detail = document.createElement("small");
      detail.textContent = note(node);
      item.append(name, detail);
      list.append(item);
    }
    const toggle = this.button(this.expandedLists.has(key) ? w.hide_list
      : w.show_list.replace("{count}", nodes.length.toLocaleString(language)), "secondary", () => {
      if (!this.expandedLists.delete(key)) this.expandedLists.add(key);
      this.renderTodo();
    });
    return {list, toggle};
  };
  const lacking = snapshot.nodes.filter(node => node.address_missing?.length);
  if (lacking.length) {
    const {list, toggle} = listed("addresses", lacking, node => [missingAddressLabel(m, node), node.ip ?? macText(node),
      node.mac_off_link ? a.off_link_short : ""].filter(Boolean).join(" · "));
    // A switch that lacks both addresses is most often unmanaged: one action declares
    // them all without an address. An address behind a router says why its MAC is to be typed.
    const switches = lacking.filter(node => node.node_type === "switch" && node.address_missing?.length === 2);
    const routed = lacking.filter(node => node.mac_off_link).length;
    cards.push(this.card("warning", a.todo_address_title,
      [this.host.plural(a.todo_address_one, a.todo_address_other, lacking.length), a.todo_address_hint,
        routed ? this.host.plural(a.todo_off_link_one, a.todo_off_link_other, routed) : ""].filter(Boolean).join(" "),
      [toggle, ...(switches.length ? [this.button(this.host.plural(a.unmanaged_action_one, a.unmanaged_action_other, switches.length),
        "quiet", () => this.confirmUnmanaged(switches))] : [])], list));
  }
  // A source that lists equipment as present without the address it normally gives.
  const gaps = snapshot.address_findings?.address_gaps ?? [];
  if (gaps.length) {
    const byId = new Map(snapshot.nodes.map(node => [node.node_id, node]));
    const silent = gaps.flatMap(gap => gap.node_ids.map(id => byId.get(id)).filter((node): node is TopologyNode => !!node));
    const {list, toggle} = listed("gaps", silent, node => node.ip ?? macText(node));
    const lost = gaps.reduce((count, gap) => count + gap.lost, 0);
    const sources = [...new Set(gaps.map(gap => addressSourceLabel(m, gap.source)))].join(", ");
    cards.push(this.card("warning", a.todo_gap_title,
      [this.host.plural(a.todo_gap_one, a.todo_gap_other, silent.length).replace("{source}", sources)
          // "24 hours" reads better than "1 day" after "more than"; whole days are named from two days on.
          .replace("{period}", limits.address_gap_hours % 24 || limits.address_gap_hours < 48
            ? periodText(language, limits.address_gap_hours, "hour") : periodText(language, limits.address_gap_hours / 24, "day")),
        lost ? this.host.plural(a.todo_gap_lost_one, a.todo_gap_lost_other, lost) : "", a.todo_gap_hint].filter(Boolean).join(" "),
      [toggle, this.button(m.open_sources, "quiet", () => this.host.openSources())], list));
  }
  // Backbone equipment whose address changed: probes and bookmarks may still aim at the old one.
  const moved = this.backboneChanges(snapshot);
  if (moved.length) {
    const changes = new Map(moved.map(({node, change}) => [node.node_id, change]));
    const {list, toggle} = listed("backbone", moved.map(item => item.node), node => {
      const change = changes.get(node.node_id)!;
      return change.before + " → " + change.after + " · " + formatTopologyMoment(language, change.at * 1000, this.host.timeZone());
    });
    cards.push(this.card("warning", a.todo_backbone_title,
      this.host.plural(a.todo_backbone_one, a.todo_backbone_other, moved.length)
        .replace("{period}", periodText(language, limits.backbone_review_days, "day")) + " " + a.todo_backbone_hint,
      [toggle, this.button(a.todo_backbone_ack, "quiet", () => void this.acknowledgeAddressChanges([...changes.keys()]))], list));
  }
  // What the address plans contradict: the findings open over Administration, where each has its action.
  const points = planPoints(snapshot.address_plans);
  if (points) {
    const open = this.button(m.plan.todo_action, "secondary", () => this.host.openPlanFindings());
    open.setAttribute("aria-haspopup", "dialog");
    cards.push(this.card("warning", this.host.plural(m.plan.todo_title_one, m.plan.todo_title_other, points), m.plan.todo_text, [open]));
  }
  // Radio equipment whose declaration the clients' readings can complete.
  const radios = this.radiosToComplete(snapshot);
  if (radios.length) {
    const list = document.createElement("ul");
    list.className = "nc-todo-list";
    const proposals = snapshot.wifi_proposals ?? [];
    for (const node of radios) {
      const item = document.createElement("li");
      const name = document.createElement("button");
      name.type = "button";
      name.className = "nc-link";
      name.textContent = node.name;
      name.onclick = () => this.host.openNode(node.node_id);
      const detail = document.createElement("small");
      const waiting = proposals.filter(proposal => proposal.node_id === node.node_id).length;
      detail.textContent = waiting ? this.host.plural(m.radios.proposals_short_one, m.radios.proposals_short_other, waiting)
        : radiosLackBand(node) ? m.radios.band_missing : m.radios.heard_todo;
      item.append(name, detail, this.button(m.radios.todo_action, "quiet", () => this.host.openRadios(node.node_id)));
      list.append(item);
    }
    cards.push(this.card("info", m.radios.todo_title, this.host.plural(m.radios.todo_one, m.radios.todo_other, radios.length),
      [], list));
  }
  // Records linked to a Home Assistant device that no longer exists, when no single device replaces it.
  const dead = (snapshot.address_findings?.dead_links ?? []).map(item => snapshot.nodes.find(node => node.node_id === item.node_id))
    .filter((node): node is TopologyNode => !!node);
  if (dead.length) {
    const {list, toggle} = listed("dead", dead, node => node.ip ?? macText(node));
    cards.push(this.card("warning", a.todo_dead_title, this.host.plural(a.todo_dead_one, a.todo_dead_other, dead.length), [toggle], list));
  }
  // Records that read an entity Home Assistant deleted, while no entity certainly replaces it.
  const lost = this.lostSources(snapshot);
  if (lost.length) {
    const fields = new Map(lost.map(({node, fields}) => [node.node_id, fields]));
    const {list, toggle} = listed("lost", lost.map(item => item.node),
      node => sourceFieldNames(language, fields.get(node.node_id) ?? []).join(", "));
    cards.push(this.card("warning", a.todo_lost_title, this.host.plural(a.todo_lost_one, a.todo_lost_other, lost.length),
      [toggle, this.button(a.todo_backbone_ack, "quiet", () => void this.acknowledgeLostSources([...fields.keys()]))], list));
  }
  // Ignored records no source has seen for the time set in the thresholds (thirty days by default).
  const unseen = snapshot.address_findings?.stale_ignored ?? [];
  if (unseen.length) {
    cards.push(this.card("info", a.todo_stale_title, this.host.plural(a.todo_stale_one, a.todo_stale_other, unseen.length)
        .replace("{period}", periodText(language, limits.stale_ignored_days, "day")),
      [this.button(a.todo_stale_action, "secondary", () => this.confirmRemoveIgnored(unseen))]));
  }
  const unnamed = snapshot.nodes.filter(node => node.suggested_name);
  // Equipment no source names: the reverse DNS probe, off by default, can ask the network's name server.
  const anonymous = this.anonymous(snapshot);
  const namesOff = nameProbesOff(snapshot);
  if (unnamed.length || anonymous.length) {
    const {list, toggle} = listed("names", [...unnamed, ...anonymous], node => node.suggested_name
      ? node.suggested_name + (node.suggested_name_source ? " · " + suggestedNameNote(m, node.suggested_name_source) : "")
      : node.ip ?? "");
    cards.push(this.card("info", a.todo_names_title, [
      unnamed.length ? this.host.plural(a.todo_names_one, a.todo_names_other, unnamed.length) : "",
      anonymous.length ? this.host.plural(a.todo_anonymous_one, a.todo_anonymous_other, anonymous.length) : "",
      anonymous.length && namesOff.probes ? a.todo_anonymous_probes_hint : "",
      anonymous.length && namesOff.reverse ? a.todo_anonymous_hint : "",
    ].filter(Boolean).join(" "), [toggle,
      ...(anonymous.length && namesOff.probes
        ? [this.button(a.todo_anonymous_probes_action, "quiet", () => void this.enableNameProbes())] : []),
      ...(anonymous.length && namesOff.reverse
        ? [this.button(a.todo_anonymous_action, "quiet", () => void this.enableReverseDns())] : [])], list));
  }
  if (this.host.sourcesNeedAttention()) {
    cards.push(this.card("warning", m.discovery.sources, this.host.sourcesSummary(),
      [this.button(m.open_sources, "secondary", () => this.host.openSources())]));
  }
  if (!cards.length) {
    const empty = document.createElement("p");
    empty.className = "nc-workshop-empty";
    empty.textContent = w.todo_empty;
    cards.push(empty);
  }
  const grid = document.createElement("div");
  grid.className = "nc-todo-grid";
  grid.append(...cards);
  panel.replaceChildren(grid);
}

/** Declares several faults switched off on purpose, after one confirmation. */
/** The names a confirmation applies to, one per line. */
function adminWorkshopNameList(nodes: {name: string}[]) {
  const list = document.createElement("ul");
  list.className = "nc-merge-carried";
  for (const node of nodes) {
    const item = document.createElement("li");
    item.textContent = node.name;
    list.append(item);
  }
  return list;
}

/**
 * A confirmation that names what it applies to: a header, the list, one line of help, then
 * Close and the action. The returned function draws the actions again, for a confirmation
 * whose action follows a choice made in the list.
 */
function adminWorkshopConfirmList(workshop: AdminWorkshop, header: {icon: string; title: string; subtitle: string},
  list: HTMLElement, help: string, action: () => ShellAction) {
  const shell = workshop.dialogShell();
  shell.setHeader(header);
  const note = document.createElement("p");
  note.className = "nc-field-help";
  note.textContent = help;
  shell.body.replaceChildren(list, note);
  const actions = () => shell.setActions([
    {label: workshop.host.messages().placement.close, kind: "secondary", onClick: () => shell.requestClose()}, action(),
  ]);
  actions();
  shell.show(workshop.element.getRootNode() as Node);
  return actions;
}

function adminWorkshopConfirmSwitchOff(this: AdminWorkshop, nodes: TopologyNode[]) {
  const w = this.host.messages().workshop;
  const shell = this.dialogShell();
  adminWorkshopConfirmList(this, {icon: "mdi:power-plug-off-outline", title: w.switch_title,
    subtitle: this.host.plural(w.switch_subtitle_one, w.switch_subtitle_other, nodes.length)},
  adminWorkshopNameList(nodes), w.switch_text, () => ({
    label: this.host.plural(w.switch_action_one, w.switch_action_other, nodes.length), kind: "primary",
    onClick: () => { shell.dialog.close(); void this.switchOff(nodes); },
  }));
}

/** Declares switches without a network address, after naming them: they are no longer asked for one. */
function adminWorkshopConfirmUnmanaged(this: AdminWorkshop, nodes: TopologyNode[]) {
  const m = this.host.messages(), a = m.addresses;
  const shell = this.dialogShell();
  const apply = async (unmanaged: boolean) => {
    const hass = this.host.hass();
    if (!hass) return false;
    try {
      await hass.callWS({type: "ha_network_center/update_nodes", node_ids: nodes.map(node => node.node_id), unmanaged});
      console.info("[ha_network_center] Declared equipment without a network address: count=%d, unmanaged=%s", nodes.length, unmanaged);
      return true;
    } catch (error) {
      console.warn("[ha_network_center] Declaration without an address refused: code=%s", requestErrorCode(error));
      return false;
    }
  };
  adminWorkshopConfirmList(this, {icon: "mdi:switch", title: a.unmanaged_title,
    subtitle: this.host.plural(a.unmanaged_subtitle_one, a.unmanaged_subtitle_other, nodes.length)},
  adminWorkshopNameList(nodes), a.unmanaged_text, () => ({
    label: this.host.plural(a.unmanaged_action_one, a.unmanaged_action_other, nodes.length), kind: "primary", onClick: () => void (async () => {
      shell.setBusy(true);
      const done = await apply(true);
      shell.setBusy(false);
      if (!done) {
        shell.showBanner("warning", m.record.conflict_title, m.workshop.failed);
        return;
      }
      shell.dialog.close();
      this.host.showToast(this.host.plural(a.unmanaged_done_one, a.unmanaged_done_other, nodes.length),
        {label: m.record.undo, onClick: () => void apply(false)});
    })(),
  }));
}

/**
 * Removes ignored records nobody has seen for thirty days, after a confirmation that names them.
 * A device Home Assistant still lists would come back among the new devices: it is not
 * ticked in advance, and the window says so.
 */
function adminWorkshopConfirmRemoveIgnored(this: AdminWorkshop, stale: {node_id: string; name: string; seen_at?: number | null; listed: boolean}[]) {
  const m = this.host.messages(), a = m.addresses, language = this.host.language();
  const shell = this.dialogShell();
  const chosen = new Set(stale.filter(item => !item.listed).map(item => item.node_id));
  const list = document.createElement("ul");
  list.className = "nc-stale-list";
  // Drawn again at each tick: the action counts the ticked records.
  let actions = () => {};
  for (const record of stale) {
    const item = document.createElement("li");
    const label = document.createElement("label");
    const tick = document.createElement("input");
    tick.type = "checkbox";
    tick.checked = chosen.has(record.node_id);
    tick.onchange = () => {
      if (tick.checked) chosen.add(record.node_id); else chosen.delete(record.node_id);
      actions();
    };
    const name = document.createElement("span");
    name.textContent = record.name;
    const detail = document.createElement("small");
    detail.textContent = [record.seen_at ? a.stale_seen.replace("{when}", new Intl.DateTimeFormat(language,
      {day: "numeric", month: "short", year: "numeric", timeZone: this.host.timeZone()}).format(new Date(record.seen_at * 1000)))
      : a.stale_never, record.listed ? a.stale_listed : ""].filter(Boolean).join(" · ");
    label.append(tick, name, detail);
    item.append(label);
    list.append(item);
  }
  const remove = async () => {
    const hass = this.host.hass();
    if (!hass) return;
    shell.setBusy(true);
    try {
      await hass.callWS({type: "ha_network_center/remove_ignored", node_ids: [...chosen]});
      console.info("[ha_network_center] Removed stale ignored records: count=%d", chosen.size);
      shell.dialog.close();
      this.host.showToast(this.host.plural(a.stale_done_one, a.stale_done_other, chosen.size));
      this.update();
    } catch (error) {
      const code = requestErrorCode(error);
      console.warn("[ha_network_center] Removal of ignored records refused: code=%s", code);
      shell.showBanner("warning", m.record.conflict_title, code === "in_use" ? m.workshop.in_use : m.workshop.failed);
    } finally { shell.setBusy(false); }
  };
  actions = adminWorkshopConfirmList(this, {icon: "mdi:broom", title: a.todo_stale_title,
    subtitle: this.host.plural(a.todo_stale_one, a.todo_stale_other, stale.length)
      .replace("{period}", periodText(language, this.host.snapshot()?.thresholds.stale_ignored_days ?? 0, "day"))},
  list, a.stale_text, () => ({
    label: this.host.plural(a.stale_remove_one, a.stale_remove_other, chosen.size), kind: "destructive", disabled: !chosen.size,
    onClick: () => void remove(),
  }));
}

async function adminWorkshopSwitchOff(this: AdminWorkshop, nodes: TopologyNode[]) {
  const w = this.host.messages().workshop;
  let applied = 0;
  for (const node of nodes) {
    if (!await this.host.setSwitchedOff(node.node_id, true)) break;
    applied++;
  }
  console.info("[ha_network_center] Declared stale faults switched off: count=%d", applied);
  if (!applied) return;
  const done = nodes.slice(0, applied);
  this.host.showToast(this.host.plural(w.switched_one, w.switched_other, applied), {
    label: this.host.messages().record.undo,
    onClick: () => void (async () => { for (const node of done) await this.host.setSwitchedOff(node.node_id, false); })(),
  });
}
