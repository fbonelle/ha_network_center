// The detail of the information sources, in the place of a record: one group or all of them,
// what each source brings or why it says nothing, its switch, and the equipment it leaves
// without news. It opens over the view in use, like the record of an equipment. Configuration
// draws the same lines, in the blocks of Network sources and in Agents.

interface LanTopologyView {
  renderSourceDetails: typeof lanTopologyRenderSourceDetails;
  sourceDetailRow: typeof lanTopologySourceDetailRow;
  agentSourceRow: typeof lanTopologyAgentSourceRow;
  sourceVictimList: typeof lanTopologySourceVictimList;
  readSourceContributions: typeof lanTopologyReadSourceContributions;
  turnSource: typeof lanTopologyTurnSource;
  sourceOfSilence: typeof lanTopologySourceOfSilence;
  sourceNeedsLook: typeof lanTopologySourceNeedsLook;
}

LanTopologyView.prototype.renderSourceDetails = lanTopologyRenderSourceDetails;
LanTopologyView.prototype.sourceDetailRow = lanTopologySourceDetailRow;
LanTopologyView.prototype.agentSourceRow = lanTopologyAgentSourceRow;
LanTopologyView.prototype.sourceVictimList = lanTopologySourceVictimList;
LanTopologyView.prototype.readSourceContributions = lanTopologyReadSourceContributions;
LanTopologyView.prototype.turnSource = lanTopologyTurnSource;
LanTopologyView.prototype.sourceOfSilence = lanTopologySourceOfSilence;
LanTopologyView.prototype.sourceNeedsLook = lanTopologySourceNeedsLook;

function lanTopologyRenderSourceDetails(this: LanTopologyView) {
  const m = this.messages, words = m.source_map, language = this.locale.language;
  const all = sourceGroups(m, this.current, this.snapshot);
  const groups = this.selection === allSourcesSelection ? all : all.filter(group => sourceSelection(group.key) === this.selection);
  this.renderRecordTabs(undefined);
  this.detailRegion.hidden = false;
  this.detailRegion.removeAttribute("data-empty");
  this.positionInspector();
  const victims = new Map(groups.flatMap(group => group.items).filter(item => sourceFails(item.state))
    .map(item => [item.key, sourceVictims(this.snapshot?.nodes ?? [], item.key)]));
  // Written again when what it says changes, the age of a failure included, and never because time went by alone.
  const key = JSON.stringify(["sources", this.selection, language, this.sources.refused, [...(this.sources.brings ?? [])],
    groups.map(group => group.items.map(item => [item.key, item.name, item.state, sourceTrouble(m, language, item), item.row?.provides])),
    [...victims.values()].map(nodes => nodes.map(node => [node.node_id, node.name]))]);
  if (key === this.record.renderKey) return;
  this.record.renderKey = key;
  const only = groups.length === 1 && this.selection !== allSourcesSelection ? groups[0] : undefined;
  this.moveButton.hidden = true;
  this.detailTitle.textContent = only ? words.groups[only.key] : words.title;
  this.detailClose.title = m.close_details;
  this.detailClose.setAttribute("aria-label", m.close_details);
  this.detailIdentity.replaceChildren(equipmentIcon("device", only?.icon ?? "mdi:lan-connect"));
  this.detailBadges.replaceChildren();
  this.diagnosticFold.hidden = true;
  this.detailActions.querySelector("a")?.remove();
  // Written again, the command in use keeps the focus, and the list its place.
  const held = (this.shadowRoot?.activeElement as HTMLElement | null)?.dataset.source, place = this.detailContent.scrollTop;
  const page = document.createElement("div");
  page.className = "source-details";
  if (this.sources.refused) {
    const refused = document.createElement("p");
    refused.className = "source-refused";
    refused.setAttribute("role", "alert");
    refused.textContent = m.setting_save_failed;
    page.append(refused);
  }
  for (const group of groups) {
    const section = document.createElement("section"), hint = document.createElement("p");
    if (!only) {
      const heading = document.createElement("h4");
      heading.append(equipmentIcon("device", group.icon), words.groups[group.key]);
      section.append(heading);
    }
    hint.className = "source-hint";
    hint.textContent = words.hints[group.key];
    const list = document.createElement("ul");
    list.append(...group.items.map(item => this.sourceDetailRow(item, victims.get(item.key) ?? [])));
    section.append(hint, list);
    page.append(section);
  }
  this.detailContent.replaceChildren(page);
  this.detailContent.scrollTop = place;
  if (held) page.querySelector<HTMLElement>(`[data-source="${CSS.escape(held)}"]`)?.focus({preventScroll: true});
}

/** One source: its name and its switch, what it says of itself, then what it brings. */
function lanTopologySourceDetailRow(this: LanTopologyView, item: SourceItem, victims: TopologyNode[]): HTMLElement {
  if (item.agent) return this.agentSourceRow(item, victims);
  const m = this.messages, words = m.source_map, language = this.locale.language;
  const row = document.createElement("li"), label = document.createElement("label"), name = document.createElement("strong");
  row.dataset.state = item.state === "partial" ? "failing" : item.state;
  row.dataset.key = item.key;
  label.className = "display-switch";
  name.textContent = item.name;
  const input = document.createElement("input");
  input.type = "checkbox";
  input.setAttribute("role", "switch");
  input.setAttribute("aria-label", m.panel_tasks.use_source + " · " + item.name);
  input.checked = item.state !== "off";
  input.dataset.source = item.key;
  // One switch is saved at a time: disabled meanwhile, it would lose the focus.
  input.onchange = () => {
    if (this.sources.turning) input.checked = !input.checked;
    else void this.turnSource(item, input.checked);
  };
  label.append(sourceMark(item.state), name, input);
  row.append(label);
  // What it says of itself, with the way to its integration at the end of the line.
  const said = document.createElement("div");
  said.className = "source-said";
  const say = (text: string, trouble = false) => {
    if (!text) return;
    const line = document.createElement("small");
    line.textContent = text;
    line.toggleAttribute("data-trouble", trouble);
    said.append(line);
  };
  // The hint of a question that is off says enough beside its switch.
  if (!item.control || item.said) say(sourceTrouble(m, language, item), item.state !== "off" && item.state !== "active");
  // A router that lists its clients without naming the access points that serve them says which option to turn on.
  const unnamed = item.state === "off" ? undefined : this.missingAccessPoints(item.key);
  if (unnamed) say(unnamed, true);
  // A source that fails or is off brings nothing now; the others say what they give. A question
  // Network Center asks says what it obtained once it is on, and what it would do otherwise.
  if (item.control) { if (!item.said) say(this.askedText(item.control) || m.network_control_hints[item.control]); }
  else if (item.state === "active" || item.state === "silent" && !item.row?.reason) say(sourceBrings(m, language, item, this.sources.brings));
  // Every integration opens from its line, whatever its state: its settings are in Home Assistant
  // alone, which also starts it again, signs in or turns its trackers on. What Network Center reads
  // by itself has no page there, and the listeners have their own section.
  if (item.row && !item.row.native && item.key !== "wifi_listener") {
    const link = document.createElement("a");
    link.href = "/config/integrations/integration/" + encodeURIComponent(item.key);
    link.dataset.external = "";
    link.title = m.opens_in_home_assistant;
    link.textContent = words.integration;
    // The same words stand on every line: read alone, the link names its integration.
    link.setAttribute("aria-label", words.integration + " · " + item.name);
    link.dataset.source = item.key + ":integration";
    said.append(link);
  }
  if (said.children.length) row.append(said);
  row.append(...this.sourceVictimList(item, victims));
  return row;
}

/**
 * One agent: whether it is there, what it sees, and the way to its functions, which are turned in
 * Configuration alone. There, the line of the Wi-Fi listeners reads the same way: one section holds their switch.
 */
function lanTopologyAgentSourceRow(this: LanTopologyView, item: SourceItem, victims: TopologyNode[], agents = () => this.showAgentsWindow()): HTMLElement {
  const m = this.messages, language = this.locale.language, agent = item.agent, row = document.createElement("li"), head = document.createElement("div"), name = document.createElement("strong");
  const text = document.createElement("small"), open = document.createElement("button");
  row.dataset.state = item.state;
  row.dataset.key = item.key;
  head.className = "source-agent";
  name.textContent = item.name;
  head.append(sourceMark(item.state), name);
  const trouble = item.said ?? (agent ? "" : sourceTrouble(m, language, item));
  text.textContent = trouble || (agent ? [m.agents.online, agentCount(m, language, "devices", agent.devices)].join(" · ")
    : sourceBrings(m, language, item, this.sources.brings));
  text.toggleAttribute("data-trouble", !!trouble && item.state !== "off");
  open.type = "button";
  open.className = "agent-command";
  open.textContent = m.open_agents;
  open.dataset.source = item.key;
  open.onclick = agents;
  row.append(head, text, ...this.sourceVictimList(item, victims), open);
  return row;
}

/** The equipment a source leaves without news, each opening its record; nothing without one. */
function lanTopologySourceVictimList(this: LanTopologyView, item: SourceItem, victims: TopologyNode[]): HTMLElement[] {
  if (!victims.length) return [];
  const language = this.locale.language, title = document.createElement("small"), list = document.createElement("div");
  title.textContent = this.messages.source_map.affected_title + " · " + victims.length.toLocaleString(language);
  list.className = "source-victims";
  for (const node of [...victims].sort((x, y) => x.name.localeCompare(y.name, language))) {
    const open = document.createElement("button");
    open.type = "button";
    open.textContent = node.name;
    open.dataset.source = item.key + ":" + node.node_id;
    // A page of the panel has no column for a record: it opens over the page.
    open.onclick = () => { if (isPanelPage(this.view)) this.showRecord(node.node_id); else void this.selectNode(node.node_id); };
    list.append(open);
  }
  return [title, list];
}

/** The detail that names an equipment among those a failing source leaves without news, if any. */
function lanTopologySourceOfSilence(this: LanTopologyView, nodeId: string | undefined): string | undefined {
  const key = this.snapshot?.nodes.find(node => node.node_id === nodeId)?.silent?.source;
  const found = key ? failingSources(sourceGroups(this.messages, this.current, this.snapshot)).find(({item}) => item.key === key) : undefined;
  return found && sourceSelection(found.group);
}

/** Whether a source needs a look: it fails, or it is a router that names no access point. */
function lanTopologySourceNeedsLook(this: LanTopologyView, item: SourceItem): boolean {
  return sourceFails(item.state) || item.state !== "off" && !!this.missingAccessPoints(item.key);
}

/** Reads what each source brings and the listeners, each time a detail or a section opens and after a switch was turned. */
async function lanTopologyReadSourceContributions(this: LanTopologyView, change?: {key: string; enabled: boolean}) {
  const hass = this.current;
  if (!hass) return;
  const rows = await hass.callWS<{key: string; native: boolean; brings?: Partial<Record<SourceContribution, number>>; listeners?: ListenerRow[]}[]>({
    type: "ha_network_center/network_sources", ...(change ? {change} : {})});
  // Integrations are named as Home Assistant names them, from their manifests.
  await learnIntegrationNames(hass, this.messages, rows.filter(row => !row.native).map(row => row.key));
  this.sources.listeners = rows.find(row => row.key === "wifi_listener")?.listeners ?? [];
  this.sources.brings = new Map(rows.filter(row => row.brings).map(row => [row.key, row.brings!]));
}

/** Turn a source, or a question Network Center asks by itself, on or off. It applies at once. */
async function lanTopologyTurnSource(this: LanTopologyView, item: SourceItem, enabled: boolean) {
  const hass = this.current;
  if (!hass) return;
  this.sources.turning = true;
  this.sources.refused = false;
  try {
    if (item.control) await hass.callWS({type: "ha_network_center/set_network_control", key: item.control, enabled});
    else await this.readSourceContributions({key: item.key, enabled});
    console.debug("[ha_network_center] Source updated from the overview: enabled=%s", enabled);
  } catch (error) {
    this.sources.refused = true;
    console.warn("[ha_network_center] Source update failed: code=%s", requestErrorCode(error));
  } finally {
    this.sources.turning = false;
    // In Configuration a refusal is told above the list the switch belongs to.
    const refusal = this.sources.refused ? this.messages.setting_save_failed : "";
    (item.key === "wifi_listener" ? this.agentSettings : this.sourceSettings).status.textContent = refusal;
    this.renderNetworkControls();
    // Refused, the switch goes back to the state in force; saved, the next revision brings the new one.
    this.record.renderKey = "";
    if (selectsSources(this.selection)) this.renderSourceDetails();
  }
}
