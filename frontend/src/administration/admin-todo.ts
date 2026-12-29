// Administration › To do: one card per problem, with the window that settles it. The cards say what is
// wrong and on what; the window lists each equipment with what to do about it, opens its record
// over itself and follows the network while it is open. What is no problem (the devices to sort, the
// ignored records nobody sees, the updates) is counted by the list of devices instead.

/** What a card of To do is about: its window, when it has one, is found again by this key. */
type TodoKey = "unreached" | "local" | "stale" | "versions" | "access_points" | "place" | "coherence" | "addresses" | "gaps" | "backbone"
  | "plan" | "radios" | "dead" | "lost" | "names" | "internet" | "doubt" | "sources" | "networks" | "agents";

/** One problem: on the equipment or on the installation, what it is and what settles it. */
interface TodoFinding {
  key: TodoKey;
  /** What tells it from another problem of its kind, whatever both say: a recipient, a router, a network. None for a kind told once. */
  about?: string;
  group: "equipment" | "installation";
  tone: ShellTone;
  title: string;
  text: string;
  /** The commands of the card, the first one being the way to settle it. */
  actions: TodoAction[];
  /** What the card shows besides its text: the image to install. */
  extra?: () => HTMLElement;
}
interface TodoAction {label: string; run?: (card: HTMLElement) => void; quiet?: boolean; dialog?: boolean; href?: string; external?: boolean; title?: string}

/** The window of a finding: what it says, each equipment with its detail and its command, and what applies to all of them. */
interface TodoWindow {
  icon: string;
  title: string;
  text: string;
  lines: {node: TopologyNode; detail: string; action?: {label: string; run: () => void}}[];
  actions: ShellAction[];
}

interface AdminWorkshop {
  staleFaults: typeof adminWorkshopStaleFaults;
  contradictions: typeof adminWorkshopContradictions;
  findings: typeof adminWorkshopFindings;
  findingWindow: typeof adminWorkshopFindingWindow;
  openFinding: typeof adminWorkshopOpenFinding;
  settleFinding: typeof adminWorkshopSettleFinding;
  drawFinding: typeof adminWorkshopDrawFinding;
  nameDevice: typeof adminWorkshopNameDevice;
  unseenIgnored: typeof adminWorkshopUnseenIgnored;
  anonymous: typeof adminWorkshopAnonymous;
  enableReverseDns: typeof adminWorkshopEnableReverseDns;
  enableNameProbes: typeof adminWorkshopEnableNameProbes;
  backboneChanges: typeof adminWorkshopBackboneChanges;
  acknowledgeAddressChanges: typeof adminWorkshopAcknowledgeAddressChanges;
  lostSources: typeof adminWorkshopLostSources;
  acknowledgeLostSources: typeof adminWorkshopAcknowledgeLostSources;
  radiosToComplete: typeof adminWorkshopRadiosToComplete;
  acceptLocalAlerts: typeof adminWorkshopAcceptLocalAlerts;
  versionFindings: typeof adminWorkshopVersionFindings;
  setVersionsAside: typeof adminWorkshopSetVersionsAside;
  renderTodo: typeof adminWorkshopRenderTodo;
  confirmUnmanaged: typeof adminWorkshopConfirmUnmanaged;
  switchOff: typeof adminWorkshopSwitchOff;
}

AdminWorkshop.prototype.staleFaults = adminWorkshopStaleFaults;
AdminWorkshop.prototype.contradictions = adminWorkshopContradictions;
AdminWorkshop.prototype.findings = adminWorkshopFindings;
AdminWorkshop.prototype.findingWindow = adminWorkshopFindingWindow;
AdminWorkshop.prototype.openFinding = adminWorkshopOpenFinding;
AdminWorkshop.prototype.settleFinding = adminWorkshopSettleFinding;
AdminWorkshop.prototype.drawFinding = adminWorkshopDrawFinding;
AdminWorkshop.prototype.nameDevice = adminWorkshopNameDevice;
AdminWorkshop.prototype.unseenIgnored = adminWorkshopUnseenIgnored;
AdminWorkshop.prototype.anonymous = adminWorkshopAnonymous;
AdminWorkshop.prototype.enableReverseDns = adminWorkshopEnableReverseDns;
AdminWorkshop.prototype.enableNameProbes = adminWorkshopEnableNameProbes;
AdminWorkshop.prototype.backboneChanges = adminWorkshopBackboneChanges;
AdminWorkshop.prototype.acknowledgeAddressChanges = adminWorkshopAcknowledgeAddressChanges;
AdminWorkshop.prototype.lostSources = adminWorkshopLostSources;
AdminWorkshop.prototype.acknowledgeLostSources = adminWorkshopAcknowledgeLostSources;
AdminWorkshop.prototype.radiosToComplete = adminWorkshopRadiosToComplete;
AdminWorkshop.prototype.acceptLocalAlerts = adminWorkshopAcceptLocalAlerts;
AdminWorkshop.prototype.versionFindings = adminWorkshopVersionFindings;
AdminWorkshop.prototype.setVersionsAside = adminWorkshopSetVersionsAside;
AdminWorkshop.prototype.renderTodo = adminWorkshopRenderTodo;
AdminWorkshop.prototype.confirmUnmanaged = adminWorkshopConfirmUnmanaged;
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

/**
 * What is to review between what is declared and what is observed: each contradiction on an
 * equipment, and each finding about the protection of the Wi-Fi networks nobody marked as seen.
 */
function adminWorkshopContradictions(this: AdminWorkshop, snapshot: Snapshot) {
  return inconsistencyCount(snapshot);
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

/** The records that lost an entity they read, deleted or named by a restored backup alone, with the fields that read it. */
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

/** Whether Home Assistant holds no entity under the name of a sensor chosen for the Internet access. */
function internetSensorMissing(snapshot: Snapshot): boolean {
  return Object.values(snapshot.wan?.quality ?? {}).includes("missing");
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

/** The listeners to update with the image to install, then the integration when a listener is ahead of it. */
function adminWorkshopVersionFindings(this: AdminWorkshop, snapshot: Snapshot): TodoFinding[] {
  const m = this.host.messages(), words = m.listeners, language = this.host.language(), found: TodoFinding[] = [];
  const integration = snapshot.version ?? "";
  const older = listenersOff(snapshot, "older", language), newer = listenersOff(snapshot, "newer", language);
  if (older.length) {
    const image = listenerImage + ":" + integration;
    found.push({key: "versions", about: "older", group: "installation", tone: "info", title: this.host.plural(pluralForms(words, "update_title"), older.length),
      text: listenerVersionText(m, language, older, integration),
      actions: [
        {label: words.update_copy, run: card => void copyText(image, card.querySelector<HTMLElement>(".nc-todo-image")!)
          .then(copied => this.host.showToast(copied ? words.update_copied : words.update_copy_failed))},
        {label: words.update_how, href: language.toLowerCase().startsWith("fr") ? listenerUpdateGuide.fr : listenerUpdateGuide.en, external: true, quiet: true},
        {label: words.update_ignore, quiet: true, run: () => void this.setVersionsAside(older)},
      ],
      extra: () => {
        const block = document.createElement("div"), caption = document.createElement("span"), code = document.createElement("code");
        block.className = "nc-todo-image";
        caption.textContent = words.update_image;
        code.textContent = image;
        block.append(caption, code);
        return block;
      }});
  }
  if (newer.length) {
    found.push({key: "versions", about: "newer", group: "installation", tone: "info", title: words.integration_title, text: listenerVersionText(m, language, newer, integration),
      actions: [{label: words.integration_action, href: "/config/updates", title: m.opens_in_home_assistant},
        {label: words.update_ignore, quiet: true, run: () => void this.setVersionsAside(newer)}]});
  }
  return found;
}

/** These versions are chosen: they are not told again until a listener changes version. */
async function adminWorkshopSetVersionsAside(this: AdminWorkshop, versions: ListenerVersion[]) {
  const hass = this.host.hass();
  if (!hass) return;
  try {
    await hass.callWS({type: "ha_network_center/acknowledge_listener_versions", listener_ids: versions.map(item => item.id)});
    console.info("[ha_network_center] Listener versions set aside: count=%d", versions.length);
    this.host.showToast(this.host.messages().listeners.update_ignored);
  } catch (error) {
    console.warn("[ha_network_center] Listener versions not set aside: code=%s", requestErrorCode(error));
    this.host.showToast(this.host.messages().addresses.todo_backbone_failed);
  }
}

/** Alerts shown in Home Assistant alone are enough for this administrator: the question is not asked again. */
async function adminWorkshopAcceptLocalAlerts(this: AdminWorkshop) {
  const hass = this.host.hass();
  if (!hass) return;
  try {
    await hass.callWS({type: "ha_network_center/set_alerts", accepted: true});
    console.info("[ha_network_center] Alerts kept in Home Assistant");
  } catch (error) {
    console.warn("[ha_network_center] Alert settings refused: code=%s", requestErrorCode(error));
    this.host.showToast(this.host.messages().settings.alert_address_failed);
  }
}

/**
 * What is to do, one finding per problem, each in its group: the equipment or the installation.
 * The count of the section is their number.
 */
function adminWorkshopFindings(this: AdminWorkshop, snapshot: Snapshot): TodoFinding[] {
  const m = this.host.messages(), w = m.workshop, a = m.addresses, language = this.host.language();
  const found: TodoFinding[] = [];
  // A title says how many, as the states of the list of devices do.
  const counted = (title: string, count: number) => title + " · " + count.toLocaleString(language);
  /** A finding settled in its own window: the card names the equipment, the window lists them. */
  const listed = (key: TodoKey, tone: ShellTone, title: string, nodes: {name: string}[]) => {
    if (nodes.length) found.push({key, group: "equipment", tone, title: counted(title, nodes.length), text: firstNames(nodes.map(node => node.name), language),
      actions: [{label: w.todo_see, dialog: true, run: () => this.openFinding(key)}]});
  };
  for (const missed of snapshot.alerts_unreached ?? []) {
    const name = recipientName(this.host.hass(), missed.target);
    found.push({key: "unreached", about: missed.target, group: "installation", tone: "critical",
      title: fillText(this.host.plural(pluralForms(m.alerts, "todo_unreached_title"), missed.count), {name}),
      text: fillText(m.alerts.todo_unreached, {when: formatTopologyNearMoment(language, missed.since * 1000, a.moment_at, this.host.timeZone())}),
      actions: [{label: m.alerts.todo_unreached_show, run: () => {
        // Home Assistant's list opens beside the page: it would stand behind a window left open.
        if (this.finding?.shell.open) this.finding.shell.requestClose();
        this.host.openNotifications();
      }},
        {label: m.alerts.todo_settings, quiet: true, dialog: true, run: () => this.host.openAlerts()}]});
  }
  if (alertsStayLocal(snapshot)) {
    found.push({key: "local", group: "installation", tone: "warning", title: m.alerts.todo_local_title, text: m.alerts.todo_local,
      actions: [{label: m.alerts.todo_local_choose, dialog: true, run: () => this.host.openAlerts()},
        {label: m.alerts.todo_local_accept, quiet: true, run: () => void this.acceptLocalAlerts()}]});
  }
  listed("stale", "critical", this.host.plural(pluralForms(w, "stale_title"), snapshot.supervision?.stale_fault_days ?? 3),
    this.staleFaults(snapshot).map(({node}) => node));
  // The access points a router names and no record answers to: one answer places all their clients.
  for (const [router, questions] of unknownAccessPointsByRouter(accessPointsToIdentify(snapshot))) {
    found.push({key: "access_points", about: router, group: "equipment", tone: "warning", title: this.host.plural(pluralForms(m.unknown_ap, "todo_title"), questions.length),
      text: unknownAccessPointText(m, language, snapshot.nodes.find(node => node.node_id === router)?.name ?? m.unknown, questions),
      actions: [{label: m.unknown_ap.action, dialog: true, run: () => this.host.openAccessPoints(questions)}]});
  }
  // The devices that answer while nothing says where they are attached, on one card: the Wi-Fi
  // clients without a known access point, the clients seen on a cable without knowing where, and
  // the equipment whose link no source has told for the time set in the thresholds. One window
  // asks each the question that fits it.
  const waiting = this.host.waitingNodeIds();
  const unlinked = snapshot.nodes.filter(node => node.link_to_specify && !waiting.includes(node.node_id))
    .sort((x, y) => x.name.localeCompare(y.name, language, {numeric: true}));
  if (waiting.length || unlinked.length) {
    const words = m.waiting_placement, shown = displayNodes(snapshot.nodes), byId = new Map(shown.map(node => [node.node_id, node]));
    const wired = waiting.filter(id => { const node = byId.get(id); return !!node && seenWired(node); }).length;
    const days = periodText(language, snapshot.thresholds?.link_unknown_days ?? 3, "day");
    const parts = [
      waiting.length - wired ? this.host.plural(pluralForms(words, "todo_ap"), waiting.length - wired) : "",
      wired ? this.host.plural(pluralForms(words, "todo_wired"), wired) : "",
      unlinked.length ? fillText(this.host.plural(pluralForms(words, "todo_link"), unlinked.length), {days}) : "",
    ].filter(Boolean);
    // An absent client is never asked: counted apart, so the card says why it is not in the window.
    const counts = countUnplaced(shown), absent = counts.offline + counts.resting;
    found.push({key: "place", group: "equipment", tone: "info",
      title: fillText(words.todo_title, {count: (waiting.length + unlinked.length).toLocaleString(language)}),
      text: fillText(words.todo_lead, {parts: parts.join(", ")}) + (absent ? " " + fillText(words.todo_absent, {count: absent.toLocaleString(language)}) : ""),
      // The questions, device by device; or a pasted list of addresses, for many devices at once.
      actions: [{label: words.todo_place, dialog: true, run: () => this.host.openWaitingPlacement([...waiting, ...unlinked.map(node => node.node_id)])},
        {label: m.placement.from_list, quiet: true, dialog: true, run: () => this.host.openPlacement()}]});
  }
  const contradictions = this.contradictions(snapshot);
  if (contradictions) {
    found.push({key: "coherence", group: "equipment", tone: "warning", title: counted(w.coherence_title, contradictions),
      text: this.host.plural(pluralForms(w, "coherence"), contradictions),
      actions: [{label: w.coherence_action, dialog: true, run: () => this.host.openInconsistencies()}]});
  }
  listed("addresses", "info", a.todo_address_title, snapshot.nodes.filter(node => node.address_missing?.length));
  // A source that lists equipment as present without the address it normally gives.
  listed("gaps", "warning", a.todo_gap_title, addressGaps(snapshot));
  // Backbone equipment whose address changed: probes and bookmarks may still aim at the old one.
  listed("backbone", "warning", a.todo_backbone_title, this.backboneChanges(snapshot).map(({node}) => node));
  // What the address plans contradict: the findings open over Administration, where each has its action.
  const points = planPoints(snapshot.address_plans);
  if (points) {
    found.push({key: "plan", group: "equipment", tone: "warning", title: this.host.plural(pluralForms(m.plan, "todo_title"), points), text: m.plan.todo_text,
      actions: [{label: m.plan.todo_action, dialog: true, run: () => this.host.openPlanFindings()}]});
  }
  // Radio equipment whose declaration the readings can complete.
  listed("radios", "info", m.radios.todo_title, this.radiosToComplete(snapshot));
  // Records linked to a Home Assistant device that no longer exists, when no single device replaces it.
  listed("dead", "warning", a.todo_dead_title, deadLinks(snapshot));
  // Records that read an entity Home Assistant no longer holds, while no entity certainly replaces it.
  listed("lost", "warning", a.todo_lost_title, this.lostSources(snapshot).map(({node}) => node));
  // Equipment still named by its MAC address: a source gives its name, or a way of asking for it is off.
  listed("names", "info", a.todo_names_title, [...snapshot.nodes.filter(node => node.suggested_name), ...this.anonymous(snapshot)]);
  // The Internet access has no record of its own: a sensor chosen for it and not found is told here.
  if (internetSensorMissing(snapshot)) {
    const words = m.source_settings;
    found.push({key: "internet", group: "installation", tone: "warning", title: words.internet, text: words.missing,
      actions: [{label: words.change, dialog: true, run: () => this.host.openOptions("wan", words.internet)}]});
  }
  // A router whose integration keeps naming the wrong access point: only Home Assistant can load it again,
  // and only its developer can mend it. Nothing is sent: the second command opens the page of its issues.
  for (const doubt of snapshot.access_point_doubts ?? []) {
    const name = (id: string) => snapshot.nodes.find(node => node.node_id === id)?.name ?? m.unknown;
    found.push({key: "doubt", about: doubt.router_id + " " + doubt.access_point_id, group: "installation", tone: "warning",
      title: fillText(this.host.plural(pluralForms(m.router_ap, "title"), doubt.clients), {router: name(doubt.router_id)}),
      text: fillText(m.router_ap.text, {access_point: name(doubt.access_point_id)}) + (doubt.issues_url ? " " + m.router_ap.again : ""),
      actions: [
        ...(doubt.domain ? [{label: m.source_map.integration, title: m.opens_in_home_assistant,
          href: "/config/integrations/integration/" + encodeURIComponent(doubt.domain)}] : []),
        ...(doubt.issues_url ? [{label: m.router_ap.report, href: doubt.issues_url, external: true, quiet: true}] : []),
      ]});
  }
  if (this.host.sourcesNeedAttention()) {
    found.push({key: "sources", group: "installation", tone: "warning", title: m.discovery.sources, text: this.host.sourcesSummary(),
      actions: [{label: m.open_sources, dialog: true, run: () => this.host.openSources()}]});
  }
  found.push(...this.versionFindings(snapshot));
  // A network an agent stands on and nobody declared: what it is decides where its devices go.
  for (const {agent, network} of newAgentNetworks(snapshot)) {
    found.push({key: "networks", about: network.router_mac ?? agent.id + " " + network.network, group: "installation", tone: "info", title: m.agents.new_title,
      text: agentCount(m, language, "new_text", network.devices ?? 0, {name: agent.name}),
      actions: [{label: m.agents.new_answer, dialog: true, run: () => this.host.openAgentNetwork(agent, network)}]});
  }
  if (this.host.agentsNeedAttention()) {
    found.push({key: "agents", group: "installation", tone: "warning", title: m.settings.sections.agents, text: this.host.agentsSummary(),
      actions: [{label: m.open_agents, dialog: true, run: () => this.host.openAgents()}]});
  }
  return found;
}

/** The equipment a source lists as present without the address it normally gives. */
function addressGaps(snapshot: Snapshot) {
  const byId = new Map(snapshot.nodes.map(node => [node.node_id, node]));
  return (snapshot.address_findings?.address_gaps ?? []).flatMap(gap => gap.node_ids.map(id => byId.get(id)).filter((node): node is TopologyNode => !!node));
}

/** The records linked to a device Home Assistant no longer holds. */
function deadLinks(snapshot: Snapshot) {
  return (snapshot.address_findings?.dead_links ?? []).map(item => snapshot.nodes.find(node => node.node_id === item.node_id))
    .filter((node): node is TopologyNode => !!node);
}

function adminWorkshopRenderTodo(this: AdminWorkshop) {
  const panel = this.panels.get("todo")!, w = this.host.messages().workshop;
  const findings = this.findings(this.host.snapshot()!), parts: HTMLElement[] = [];
  // The most serious first in each group, then in the order they are found.
  const rank = (finding: TodoFinding) => ["critical", "warning"].indexOf(finding.tone) + 1 || 3;
  for (const group of ["equipment", "installation"] as const) {
    const cards = findings.filter(finding => finding.group === group).sort((x, y) => rank(x) - rank(y));
    if (!cards.length) continue;
    const section = document.createElement("section"), title = document.createElement("h3"), grid = document.createElement("div");
    section.className = "nc-todo-group";
    title.className = "nc-subtitle";
    title.textContent = group === "equipment" ? w.group_equipment : w.group_installation;
    grid.className = "nc-todo-grid";
    grid.append(...cards.map(todoCard));
    section.append(title, grid);
    parts.push(section);
  }
  if (!parts.length) {
    const empty = document.createElement("p");
    empty.className = "nc-workshop-empty";
    // The devices to sort are no card: with nothing else to settle, the sentence names them and their section.
    const waiting = this.host.devices().waiting, language = this.host.language();
    empty.textContent = waiting ? fillText(pluralText(pluralForms(w, "todo_sorting"), language, waiting),
      {count: waiting.toLocaleString(language), section: w.tabs.equipment}) : w.todo_empty;
    parts.push(empty);
  }
  // Drawn again at each revision: the action in use keeps the focus.
  replaceShown(panel, parts);
}

/** One card: what is wrong and on what, then the way to settle it. */
function todoCard(finding: TodoFinding) {
  const card = document.createElement("article"), said = document.createElement("div"), title = document.createElement("h4"), text = document.createElement("p"),
    actions = document.createElement("div");
  card.className = "nc-todo-card";
  card.dataset.tone = finding.tone;
  card.dataset.finding = finding.key;
  title.textContent = finding.title;
  text.textContent = finding.text;
  said.append(title, text, ...(finding.extra ? [finding.extra()] : []));
  actions.className = "nc-todo-actions";
  actions.append(...finding.actions.map(action => {
    if (action.href) {
      const link = document.createElement("a");
      link.className = "nc-button";
      link.dataset.kind = action.quiet ? "quiet" : "secondary";
      link.dataset.external = "";
      link.href = action.href;
      link.textContent = action.label;
      if (action.title) link.title = action.title;
      if (action.external) { link.target = "_blank"; link.rel = "noopener noreferrer"; }
      return link;
    }
    const button = actionButton(action.label, action.quiet ? "quiet" : "secondary", () => action.run?.(card));
    if (action.dialog) button.setAttribute("aria-haspopup", "dialog");
    return button;
  }));
  card.append(said, actions);
  return card;
}

/**
 * Settles a finding from its line in another view, over that view. When every command of its card
 * opens a window, the line opens the first one; else the card itself is shown in a window, with
 * all its commands, or with none when only its text can help. The finding is looked for as the
 * network is now, by what it is about: two new networks can say the very same thing.
 */
function adminWorkshopSettleFinding(this: AdminWorkshop, key: TodoKey, about?: string) {
  const snapshot = this.host.snapshot();
  const finding = snapshot && this.findings(snapshot).find(item => item.key === key && item.about === about);
  if (!finding) return;
  if (finding.actions.length && finding.actions.every(action => action.dialog && action.run)) finding.actions[0].run!(this.element);
  else this.openFinding(key, {about});
}

/** Opens the window of a finding: it follows the network for as long as it is open. `card` shows in it the card of the finding about that. */
function adminWorkshopOpenFinding(this: AdminWorkshop, key: TodoKey, card?: {about?: string}) {
  const snapshot = this.host.snapshot();
  if (!snapshot) return;
  const shell = this.finding?.shell ?? new DialogShell("todo-window", this.host.messages().record.close);
  this.finding = {key, shell, card};
  shell.clearBanner();
  shell.clearResult();
  console.debug("[ha_network_center] Opened a finding of To do: finding=%s", key);
  this.drawFinding(snapshot, true);
  shell.show(this.element.getRootNode() as Node);
}

/** Draws the open window again from this revision: what no longer holds leaves it, and the control in use keeps the focus. */
function adminWorkshopDrawFinding(this: AdminWorkshop, snapshot: Snapshot, opening = false) {
  const finding = this.finding;
  if (!finding || !opening && !finding.shell.open) return;
  const m = this.host.messages(), shell = finding.shell, close: ShellAction = {label: m.placement.close, kind: "secondary", onClick: () => shell.requestClose()};
  if (finding.card) {
    const {about} = finding.card, cards = this.findings(snapshot).filter(item => item.key === finding.key && item.about === about).map(todoCard), settled = document.createElement("p");
    settled.className = "nc-field-help";
    settled.textContent = m.workshop.todo_empty;
    shell.setHeader({icon: "mdi:clipboard-check-outline", title: m.workshop.tabs.todo});
    replaceShown(shell.body, cards.length ? cards : [settled]);
    shell.setActions([close]);
    return;
  }
  const view = this.findingWindow(finding.key, snapshot);
  const text = document.createElement("p"), list = document.createElement("ul");
  text.className = "nc-field-help";
  text.textContent = view.lines.length ? view.text : m.workshop.todo_empty;
  list.className = "nc-todo-list";
  for (const {node, detail, action} of view.lines) {
    const line = document.createElement("li"), said = document.createElement("span"), name = document.createElement("button"), note = document.createElement("small");
    name.type = "button";
    name.className = "nc-link";
    name.textContent = node.name;
    name.onclick = () => this.host.openNode(node.node_id);
    note.textContent = detail;
    said.append(name, note);
    line.append(said);
    if (action) {
      const button = actionButton(action.label, "secondary", action.run);
      // Several lines offer the same command: each says whom it concerns.
      button.setAttribute("aria-label", action.label + " · " + node.name);
      line.append(button);
    }
    list.append(line);
  }
  shell.setHeader({icon: view.icon, title: view.title});
  replaceShown(shell.body, [text, list]);
  shell.setActions([close, ...(view.lines.length ? view.actions : [])]);
}

/** What the window of a finding says: each equipment with what is known of it and its own command, then what applies to all. */
function adminWorkshopFindingWindow(this: AdminWorkshop, key: TodoKey, snapshot: Snapshot): TodoWindow {
  const m = this.host.messages(), w = m.workshop, a = m.addresses, language = this.host.language(), limits = snapshot.thresholds;
  const edit = (node: TopologyNode, label = m.record.edit_short) => ({label, run: () => this.host.openOptions(node.node_id, node.name)});
  const address = (node: TopologyNode) => node.ip ?? macText(node);
  switch (key) {
    case "stale": {
      const stale = this.staleFaults(snapshot), date = new Intl.DateTimeFormat(language, {day: "numeric", month: "long", timeZone: this.host.timeZone()});
      return {icon: "mdi:power-plug-off-outline", title: this.host.plural(pluralForms(w, "stale_title"), snapshot.supervision?.stale_fault_days ?? 3),
        text: w.stale_hint + " " + w.switch_text,
        lines: stale.map(({node, since}) => ({node, detail: date.format(new Date(since * 1000)), action: {label: w.switch_off_one, run: () => void this.switchOff([node])}})),
        actions: stale.length > 1 ? [{label: this.host.plural(pluralForms(w, "switch_action"), stale.length), kind: "primary",
          onClick: () => void this.switchOff(stale.map(({node}) => node))}] : []};
    }
    case "addresses": {
      const lacking = snapshot.nodes.filter(node => node.address_missing?.length);
      // A switch that lacks both addresses is most often unmanaged: one action declares
      // them all without an address. An address behind a router says why its MAC is to be typed.
      const switches = lacking.filter(node => node.node_type === "switch" && node.address_missing?.length === 2);
      const routed = lacking.filter(node => node.mac_off_link).length;
      // The advice follows the sweep: turned on already, what it did not find is to be typed.
      const swept = (snapshot.address_sweep?.state ?? "off") !== "off", onlyIp = lacking.every(node => node.address_missing?.join() === "ip");
      return {icon: "mdi:ip-network-outline", title: a.todo_address_title,
        text: [this.host.plural(pluralForms(a, onlyIp ? "todo_ip" : "todo_address"), lacking.length), swept ? a.todo_address_swept : a.todo_address_hint,
          routed ? this.host.plural(pluralForms(a, "todo_off_link"), routed) : ""].filter(Boolean).join(" "),
        lines: lacking.map(node => ({node, detail: [missingAddressLabel(m, node), address(node), node.mac_off_link ? a.off_link_short : ""].filter(Boolean).join(" · "),
          action: edit(node, a.enter)})),
        actions: switches.length ? [{label: this.host.plural(pluralForms(a, "unmanaged_action"), switches.length), kind: "secondary", onClick: () => this.confirmUnmanaged(switches)}] : []};
    }
    case "gaps": {
      const gaps = snapshot.address_findings?.address_gaps ?? [], silent = addressGaps(snapshot), lost = gaps.reduce((count, gap) => count + gap.lost, 0);
      return {icon: "mdi:ip-network-outline", title: a.todo_gap_title,
        text: [fillText(this.host.plural(pluralForms(a, "todo_gap"), silent.length), {source: [...new Set(gaps.map(gap => addressSourceLabel(m, gap.source)))].join(", "),
          // "24 hours" reads better than "1 day" after "more than"; whole days are named from two days on.
          period: limits.address_gap_hours % 24 || limits.address_gap_hours < 48
            ? periodText(language, limits.address_gap_hours, "hour") : periodText(language, limits.address_gap_hours / 24, "day")}),
        lost ? this.host.plural(pluralForms(a, "todo_gap_lost"), lost) : "", a.todo_gap_hint].filter(Boolean).join(" "),
        lines: silent.map(node => ({node, detail: address(node)})),
        actions: [{label: m.open_sources, kind: "secondary", onClick: () => this.host.openSources()}]};
    }
    case "backbone": {
      const moved = this.backboneChanges(snapshot);
      return {icon: "mdi:swap-horizontal", title: a.todo_backbone_title,
        text: fillText(this.host.plural(pluralForms(a, "todo_backbone"), moved.length), {period: periodText(language, limits.backbone_review_days, "day")}) + " " + a.todo_backbone_hint,
        lines: moved.map(({node, change}) => ({node, detail: change.before + " → " + change.after + " · " + formatTopologyMoment(language, change.at * 1000, this.host.timeZone())})),
        actions: [{label: a.todo_backbone_ack, kind: "primary", onClick: () => void this.acknowledgeAddressChanges(moved.map(({node}) => node.node_id))}]};
    }
    case "radios": {
      const radios = this.radiosToComplete(snapshot), proposals = snapshot.wifi_proposals ?? [];
      return {icon: "mdi:access-point", title: m.radios.todo_title, text: this.host.plural(pluralForms(m.radios, "todo"), radios.length),
        lines: radios.map(node => {
          const count = proposals.filter(proposal => proposal.node_id === node.node_id).length;
          return {node, detail: count ? this.host.plural(pluralForms(m.radios, "proposals_short"), count) : radiosLackBand(node) ? m.radios.band_missing : m.radios.heard_todo,
            action: {label: m.radios.todo_action, run: () => this.host.openRadios(node.node_id)}};
        }), actions: []};
    }
    case "dead": {
      const dead = deadLinks(snapshot);
      return {icon: "mdi:link-variant-off", title: a.todo_dead_title, text: this.host.plural(pluralForms(a, "todo_dead"), dead.length),
        lines: dead.map(node => ({node, detail: address(node), action: edit(node)})), actions: []};
    }
    case "lost": {
      const lost = this.lostSources(snapshot);
      return {icon: "mdi:link-variant-off", title: a.todo_lost_title, text: this.host.plural(pluralForms(a, "todo_lost"), lost.length),
        lines: lost.map(({node, fields}) => ({node, detail: sourceFieldNames(language, fields).join(", "), action: edit(node)})),
        actions: [{label: a.todo_backbone_ack, kind: "primary", onClick: () => void this.acknowledgeLostSources(lost.map(({node}) => node.node_id))}]};
    }
    default: {
      // The names: those a source or a probe gives, each taken by its line, then the equipment nobody names.
      const named = snapshot.nodes.filter(node => node.suggested_name), anonymous = this.anonymous(snapshot), off = nameProbesOff(snapshot);
      return {icon: "mdi:rename-outline", title: a.todo_names_title, text: [
        named.length ? this.host.plural(pluralForms(a, "todo_names"), named.length) : "",
        anonymous.length ? this.host.plural(pluralForms(a, "todo_anonymous"), anonymous.length) : "",
        anonymous.length && off.probes ? a.todo_anonymous_probes_hint : "",
        anonymous.length && off.reverse ? a.todo_anonymous_hint : "",
      ].filter(Boolean).join(" "),
      lines: [...named.map(node => ({node, detail: node.suggested_name_source ? suggestedNameNote(m, node.suggested_name_source) : address(node),
        action: {label: fillText(a.rename, {name: node.suggested_name!}), run: () => void this.nameDevice(node)}})),
      ...anonymous.map(node => ({node, detail: node.ip ?? ""}))],
      actions: anonymous.length ? [
        ...(off.reverse ? [{label: a.todo_anonymous_action, kind: "secondary" as const, onClick: () => void this.enableReverseDns()}] : []),
        ...(off.probes ? [{label: a.todo_anonymous_probes_action, kind: "secondary" as const, onClick: () => void this.enableNameProbes()}] : []),
      ] : []};
    }
  }
}

/** Takes the name a source or a probe gives, as its record offers to. */
async function adminWorkshopNameDevice(this: AdminWorkshop, node: TopologyNode) {
  const hass = this.host.hass(), a = this.host.messages().addresses;
  if (!hass || !node.suggested_name) return;
  try {
    await hass.callWS({type: "ha_network_center/update_nodes", node_ids: [node.node_id], name: node.suggested_name});
    console.info("[ha_network_center] Took a reported name from Administration");
  } catch (error) {
    console.warn("[ha_network_center] Reported name refused: code=%s", requestErrorCode(error));
    this.host.showToast(a.rename_failed);
  }
}

/** The ignored records no source has seen for the time set in the thresholds (thirty days by default), for the list of the ignored devices. */
function adminWorkshopUnseenIgnored(this: AdminWorkshop) {
  const snapshot = this.host.snapshot(), unseen = snapshot?.address_findings?.stale_ignored ?? [], a = this.host.messages().addresses;
  if (!snapshot || !unseen.length) return undefined;
  const day = new Intl.DateTimeFormat(this.host.language(), {day: "numeric", month: "short", year: "numeric", timeZone: this.host.timeZone()});
  return {text: fillText(this.host.plural(pluralForms(a, "todo_stale"), unseen.length), {period: periodText(this.host.language(), snapshot.thresholds.stale_ignored_days, "day")}),
    label: a.todo_stale_action,
    // All ticked, each free to be left out.
    open: () => this.host.removeEquipment({nodeIds: unseen.map(record => record.node_id), choice: new Map(unseen.map(record => [record.node_id,
      record.seen_at ? fillText(a.stale_seen, {when: day.format(new Date(record.seen_at * 1000))}) : a.stale_never]))})};
}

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
    subtitle: this.host.plural(pluralForms(a, "unmanaged_subtitle"), nodes.length)},
  adminWorkshopNameList(nodes), a.unmanaged_text, () => ({
    label: this.host.plural(pluralForms(a, "unmanaged_action"), nodes.length), kind: "primary", onClick: () => void (async () => {
      shell.setBusy(true);
      const done = await apply(true);
      shell.setBusy(false);
      if (!done) {
        shell.showBanner("warning", m.record.conflict_title, m.workshop.failed);
        return;
      }
      shell.dialog.close();
      this.host.showToast(this.host.plural(pluralForms(a, "unmanaged_done"), nodes.length),
        {label: m.record.undo, onClick: () => void apply(false)});
    })(),
  }));
}

/** Declares faults switched off on purpose, one after the other; all of them can be taken back at once. */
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
  this.host.showToast(this.host.plural(pluralForms(w, "switched"), applied), {
    label: this.host.messages().record.undo,
    onClick: () => void (async () => { for (const node of done) await this.host.setSwitchedOff(node.node_id, false); })(),
  });
}
