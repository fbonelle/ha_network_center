// Equipment details: selection, the inspector, its evidence read on demand and card tap actions.

interface LanTopologyView {
  clearDetails: typeof lanTopologyClearDetails;
  adoptSelection: typeof lanTopologyAdoptSelection;
  selectNode: typeof lanTopologySelectNode;
  rowSignature: typeof lanTopologyRowSignature;
  readDetails: typeof lanTopologyReadDetails;
  followConfiguration: typeof lanTopologyFollowConfiguration;
  applyCardAction: typeof lanTopologyApplyCardAction;
  bandLabel: typeof lanTopologyBandLabel;
  linkSpeed: typeof lanTopologyLinkSpeed;
  linkMedium: typeof lanTopologyLinkMedium;
  waitingNodeIds: typeof lanTopologyWaitingNodeIds;
  linkLabel: typeof lanTopologyLinkLabel;
  appendBand: typeof lanTopologyAppendBand;
  positionInspector: typeof lanTopologyPositionInspector;
  fitRecord: typeof lanTopologyFitRecord;
  accessLabel: typeof lanTopologyAccessLabel;
  openPlacement: typeof lanTopologyOpenPlacement;
  openWaitingPlacement: typeof lanTopologyOpenWaitingPlacement;
  openAccessPoints: typeof lanTopologyOpenAccessPoints;
  openRadios: typeof lanTopologyOpenRadios;
  networksHost: typeof lanTopologyNetworksHost;
  openNetworks: typeof lanTopologyOpenNetworks;
  openPorts: typeof lanTopologyOpenPorts;
  openRanges: typeof lanTopologyOpenRanges;
  linkQualityFacts: typeof lanTopologyLinkQualityFacts;
  readLinkHistory: typeof lanTopologyReadLinkHistory;
  declareReserved: typeof lanTopologyDeclareReserved;
  removeEquipment: typeof lanTopologyRemoveEquipment;
  acknowledgeFixed: typeof lanTopologyAcknowledgeFixed;
  openPlanFindings: typeof lanTopologyOpenPlanFindings;
}

LanTopologyView.prototype.clearDetails = lanTopologyClearDetails;
LanTopologyView.prototype.adoptSelection = lanTopologyAdoptSelection;
LanTopologyView.prototype.selectNode = lanTopologySelectNode;
LanTopologyView.prototype.rowSignature = lanTopologyRowSignature;
LanTopologyView.prototype.readDetails = lanTopologyReadDetails;
LanTopologyView.prototype.followConfiguration = lanTopologyFollowConfiguration;
LanTopologyView.prototype.applyCardAction = lanTopologyApplyCardAction;
LanTopologyView.prototype.bandLabel = lanTopologyBandLabel;
LanTopologyView.prototype.linkSpeed = lanTopologyLinkSpeed;
LanTopologyView.prototype.linkMedium = lanTopologyLinkMedium;
LanTopologyView.prototype.waitingNodeIds = lanTopologyWaitingNodeIds;
LanTopologyView.prototype.linkLabel = lanTopologyLinkLabel;
LanTopologyView.prototype.appendBand = lanTopologyAppendBand;
LanTopologyView.prototype.positionInspector = lanTopologyPositionInspector;
LanTopologyView.prototype.fitRecord = lanTopologyFitRecord;
LanTopologyView.prototype.accessLabel = lanTopologyAccessLabel;
LanTopologyView.prototype.openPlacement = lanTopologyOpenPlacement;
LanTopologyView.prototype.openWaitingPlacement = lanTopologyOpenWaitingPlacement;
LanTopologyView.prototype.openAccessPoints = lanTopologyOpenAccessPoints;
LanTopologyView.prototype.openRadios = lanTopologyOpenRadios;
LanTopologyView.prototype.networksHost = lanTopologyNetworksHost;
LanTopologyView.prototype.openNetworks = lanTopologyOpenNetworks;
LanTopologyView.prototype.openPorts = lanTopologyOpenPorts;
LanTopologyView.prototype.openRanges = lanTopologyOpenRanges;
LanTopologyView.prototype.linkQualityFacts = lanTopologyLinkQualityFacts;
LanTopologyView.prototype.readLinkHistory = lanTopologyReadLinkHistory;
LanTopologyView.prototype.declareReserved = lanTopologyDeclareReserved;
LanTopologyView.prototype.removeEquipment = lanTopologyRemoveEquipment;
LanTopologyView.prototype.acknowledgeFixed = lanTopologyAcknowledgeFixed;
LanTopologyView.prototype.openPlanFindings = lanTopologyOpenPlanFindings;

function lanTopologyClearDetails(this: LanTopologyView) {
  this.equipmentDiagnostic.reset();
  this.equipmentLife.reset();
  this.diagnosticFold.open = false;
  this.selectionState.clear();
  this.record.details = this.record.row = undefined;
  this.record.error = false;
  // A record opens on its overview.
  this.record.tab = "overview";
  this.record.linkHistory = this.record.linkHistoryKey = undefined;
  this.impact.record = {};
  this.impact.expanded = undefined;
  window.clearTimeout(this.record.ageTimer);
}

// Carry a selection made in another panel view into this one.
function lanTopologyAdoptSelection(this: LanTopologyView, nodeId?: string) {
  if (!nodeId) return;
  const adoption = this.selectionState.adopt(nodeId, !!this.snapshot);
  if (adoption === "none") return;
  console.debug("[ha_network_center] Selection carried between panel views");
  if (adoption === "select") void this.selectNode(nodeId, false, true);
}

async function lanTopologySelectNode(this: LanTopologyView, nodeId: string, focus = true, reveal = focus) {
  const hass = this.current;
  if (!hass) return;
  if (focus && !this.manage && !this.hasAttribute("data-embedded") && this.config.tap_action?.action === "nothing") {
    // A card whose taps do nothing opens no details and takes no selection; it still tells
    // the other cards of the page when it shares its selection.
    this.applyCardAction(nodeId);
    return;
  }
  this.clearDetails();
  this.selectionState.choose(nodeId);
  if (reveal && this.view === "diagram" && nodeId !== "wan") this.diagramBranch = nodeId;
  this.render();
  if (focus) {
    this.detailContent.scrollTop = this.detailRegion.scrollTop = 0;
    this.detailTitle.focus({preventScroll:true});
    console.debug("[ha_network_center] Device details opened from current view");
    if (!this.manage && !this.hasAttribute("data-embedded")) this.applyCardAction(nodeId);
  }
  if (selectsSources(nodeId)) {
    // What each source brings is counted while its detail is open, never published. A refusal belongs to the detail it was told in.
    this.sources.refused = false;
    this.readSourceContributions().then(() => { if (this.selection === nodeId) this.render(); })
      .catch((error: unknown) => console.debug("[ha_network_center] Source contributions unavailable: code=%s", requestErrorCode(error)));
    return;
  }
  if (nodeId !== "wan") await this.readDetails(nodeId, true);
}

/**
 * Follows a change of the configuration while a record is open: the record stays as it is, on its
 * tab, with what the reader does in it. Its details are read again; what the other tabs had read
 * is forgotten, so that they read it again when they come back.
 */
function lanTopologyFollowConfiguration(this: LanTopologyView, nodeId: string) {
  const tab = this.record.tab;
  if (tab !== "diagnostic" && tab !== "history") this.equipmentDiagnostic.reset();
  if (tab !== "life") this.equipmentLife.reset();
  // Asked before the drawing, which would otherwise ask for the details of a row that changed too.
  if (nodeId !== "wan") void this.readDetails(nodeId, true);
  this.render();
}

// What the open record depends on in its published row: power and traffic change every few
// seconds and do not change its evidence, so they do not make it read its details again.
function lanTopologyRowSignature(this: LanTopologyView, nodeId: string) {
  const row = this.snapshot?.nodes.find(item => item.node_id === nodeId);
  if (!row) return "null";
  const {power_watts: _power, traffic_mbps: _traffic, ...stable} = row;
  // The names a device announces are served with the details, not in its row: when a probe has
  // asked again (the time of its last questions moves), the open record reads them again.
  const asked = Object.values(this.snapshot?.identity_probes ?? {}).map(probe => probe?.at ?? "").join(",");
  return JSON.stringify(stable) + "|" + asked;
}

/**
 * Reads the details of the open record, keeping the current ones on screen until the answer. Each
 * reading is numbered: an older answer that arrives after a newer one is dropped. The advertised
 * services and the MAC vendor (`networkInfo`) change rarely: they are read with the record and
 * after a change of the configuration, and kept otherwise.
 */
async function lanTopologyReadDetails(this: LanTopologyView, nodeId: string, networkInfo = false) {
  const hass = this.current;
  if (!hass) return;
  this.record.row = this.rowSignature(nodeId);
  const reading = ++this.record.reading;
  const request = this.selectionState.ticket, generation = this.feed.epoch;
  const awaited = () => this.selectionState.isCurrent(request, nodeId) && generation === this.feed.epoch && reading === this.record.reading;
  try {
    const response = await hass.callWS<{ node: NodeDetails }>({
      type: "ha_network_center/get_node", ...(networkInfo ? {include_network_info: true} : {}), node_id: nodeId, schema_version: 1,
    });
    if (!awaited()) return;
    this.record.details = networkInfo ? response.node : {...response.node, network_info: this.record.details?.network_info};
    this.record.error = false;
    console.debug("[ha_network_center] Loaded node details");
  } catch (error) {
    if (!awaited()) return;
    if (this.record.details) {
      // What was read stays in view. An empty signature never matches a row: its next update reads it again.
      this.record.row = "";
      console.debug("[ha_network_center] Node details refresh failed: code=%s", requestErrorCode(error));
      return;
    }
    this.record.error = true;
    console.warn("[ha_network_center] Node details request failed: code=%s", requestErrorCode(error));
  }
  this.render();
}

// A device chosen by hand in a card: tell the other cards of the page, then run the
// card's tap action. Selections received from another card never come back here.
function lanTopologyApplyCardAction(this: LanTopologyView, nodeId: string) {
  if (this.config.share_selection) {
    window.dispatchEvent(new CustomEvent(sharedSelectionEvent, {detail: {node_id: nodeId, source: this}}));
  }
  const action = this.config.tap_action;
  // No action, "details", or "none" (stored by earlier editors) keep the card's own details;
  // "nothing" opened none, and runs nothing either.
  if (!action || action.action === "details" || action.action === "none" || action.action === "nothing" || !selectsEquipment(nodeId)) return;
  if (action.action === "more-info") {
    // The device's effective-status entity, read from its details.
    void this.current?.callWS<{node: NodeDetails}>({type: "ha_network_center/get_node", node_id: nodeId, schema_version: 1})
      .then(response => {
        const entityId = response.node.status_entity;
        if (entityId) this.dispatchEvent(new CustomEvent("hass-more-info", {detail: {entityId}, bubbles: true, composed: true}));
      })
      .catch(() => console.debug("[ha_network_center] Card tap action without a status entity"));
    return;
  }
  // A path made only of a hash keeps the current dashboard, so Bubble Card opens its pop-up.
  // A path that leaves Home Assistant is refused when the card is configured; one that still
  // reaches here goes nowhere, and tells nobody that the page changed.
  const target = action.navigation_path?.trim() ? navigationTarget(action.navigation_path) : undefined;
  if (target === undefined) {
    console.debug("[ha_network_center] Card tap action without a page it can go to");
    return;
  }
  // As Home Assistant's own navigate action: `navigation_replace` replaces the page in the history.
  const replace = action.navigation_replace === true;
  try {
    if (replace) history.replaceState(null, "", target);
    else history.pushState(null, "", target);
  } catch (error) {
    // The browser refused the address: the page stays, and no change of page is announced.
    console.debug("[ha_network_center] Card tap action refused by the browser: error=%s", errorClass(error));
    return;
  }
  window.dispatchEvent(new CustomEvent("location-changed", {detail: {replace}}));
  console.debug("[ha_network_center] Card tap action navigated");
}

function lanTopologyBandLabel(this: LanTopologyView, node: TopologyNode) {
  return node.wifi_band_ghz == null ? "" : node.wifi_band_ghz.toLocaleString(this.locale.language) + " GHz";
}

function lanTopologyLinkSpeed(this: LanTopologyView, node: TopologyNode) {
  if (node.link !== "wired" || !node.speed_mbps) return null;
  return rateText(this.locale.language, node.speed_mbps);
}

// The root of the tree is where the network meets the Internet: without a declared
// link of its own, which the integration reports as "unknown", it reads as the Internet
// access, not as a missing link.
function lanTopologyLinkMedium(this: LanTopologyView, node: TopologyNode) {
  if (node.is_root && !node.parent_id && (!node.link || node.link === "unknown")) return "internet";
  if (node.link && node.link !== "unknown") return node.link;
  // Without a declared link, a client its router or a radio sees on Wi-Fi is on Wi-Fi: the
  // filters count it there, as its row and its badge already say.
  return node.reported_medium === "wifi" || node.wifi_band_ghz != null || node.observed_wifi_parent_id ? "wifi"
    : node.detected_link ?? "unknown";
}

// Wi-Fi clients known only by their router's network. The attachment is derived the same
// way as in the overview and the Wi-Fi view, so every count of clients to place agrees.
function lanTopologyWaitingNodeIds(this: LanTopologyView) {
  return displayNodes(this.snapshot?.nodes ?? []).filter(isWaitingPlacement).map(node => node.node_id);
}

// Medium and, for a wired link, its speed: "Filaire · 10 Gbit/s", "5 GHz", "Wi-Fi".
function lanTopologyLinkLabel(this: LanTopologyView, node: TopologyNode) {
  if (node.node_id === "wan") return "";
  if (node.uplink_lost_at) return this.messages.uplink.short;
  const band = this.bandLabel(node);
  const medium = node.link === "wired" ? "wired" : band || node.observed_wifi_parent_id ? "wifi" : this.linkMedium(node);
  if (medium === "wifi") return this.config.show_wifi_band === false ? "Wi-Fi" : band || "Wi-Fi";
  const label = this.messages.link_options[medium as keyof typeof this.messages.link_options] ?? this.messages.unknown;
  const speed = medium === "wired" && (this.config.show_link_speed ?? this.view !== "diagram") ? this.linkSpeed(node) : null;
  return speed ? label + " · " + speed : label;
}

function lanTopologyAppendBand(this: LanTopologyView, target: HTMLElement, node: TopologyNode) {
  if (node.node_id === "wan") return "";
  const band = this.bandLabel(node);
  const badge = document.createElement("span");
  badge.className = "radio-band";
  badge.dataset.band = String(node.wifi_band_ghz ?? "unknown");
  // An access point that goes on without its cable is on Wi-Fi, whatever it is declared on.
  const medium = node.uplink_lost_at ? "wifi" : node.link === "wired" ? "wired" : band || node.observed_wifi_parent_id ? "wifi" : this.linkMedium(node);
  // A wireless link whose band no source reports reads as such in every view, rather than
  // as a bare "Wi-Fi" that looks like an answer; a card hiding bands keeps the medium alone.
  // A client away for now keeps the band last read on its link, which says it is the last one known.
  const lastBand = !band && node.detected_link_source === "last_known" && node.detected_band_ghz != null
    ? this.format(this.messages.links.badge_last_known, {band: node.detected_band_ghz.toLocaleString(this.locale.language) + " GHz"}) : "";
  if (lastBand) badge.dataset.lastKnown = "";
  const wifiLabel = this.config.show_wifi_band === false ? "Wi-Fi" : band || lastBand || this.messages.band_unknown;
  badge.textContent = medium === "wifi" ? wifiLabel : this.messages.link_options[medium as keyof typeof this.messages.link_options] ?? this.messages.unknown;
  // A declared medium the router contradicts reads as a link to check.
  const contradicted = node.wifi_issues?.some(issue => issue === "medium_difference" || issue === "reported_wired");
  if (contradicted) badge.textContent = this.messages.review_link;
  if (node.uplink_lost_at) badge.textContent = this.messages.uplink.short;
  if (medium === "wired" && !node.wifi_issues?.includes("medium_difference")) {
    const speed = this.linkSpeed(node);
    if ((this.config.show_link_speed ?? this.view !== "diagram") && speed) {
      badge.textContent += " · " + speed;
      badge.dataset.speed = "";
    }
    badge.prepend(equipmentIcon("switch","mdi:ethernet-cable"));
  }
  badge.dataset.medium = medium;
  badge.title = badge.textContent;
  badge.setAttribute("aria-label", badge.title);
  target.append(badge);
  return badge.title;
}

function lanTopologyPositionInspector(this: LanTopologyView) {
  const narrow = getComputedStyle(this.workspace).getPropertyValue("--wide-inspector").trim() !== "1";
  const modal = !this.hidden && this.isConnected && !!this.selection && !this.detailRegion.hidden && narrow && !this.workspace.hidden;
  if (modal) {
    if (!this.detailDialog.open) {
      this.detailDialog.append(this.detailRegion);
      this.detailDialog.showModal();
    }
  } else if (this.detailDialog.open || this.detailRegion.parentElement === this.detailDialog) {
    this.detailDialog.close();
    this.workspace.append(this.detailRegion);
    // A record that closes by itself, its equipment removed meanwhile, has no command to give the focus back to.
    if (this.recordWindow && this.selection) this.recordClosed = undefined;
  }
}

/**
 * One zone of a record scrolls: what it says, under its header and its tabs and above its commands.
 * Where the window is too short for these and a few lines, the record scrolls as a whole instead,
 * and what it says no longer scrolls inside it.
 */
function lanTopologyFitRecord(this: LanTopologyView) {
  const record = this.detailRegion, scroller = record.parentElement === this.detailDialog ? this.detailDialog : record;
  const place = scroller.scrollTop;
  record.removeAttribute("data-short");
  if (/auto|scroll/.test(getComputedStyle(scroller).overflowY) && scroller.scrollHeight > scroller.clientHeight + 1) record.setAttribute("data-short", "");
  if (scroller.scrollTop !== place) scroller.scrollTop = place;
}

// Readable name of the Internet access technology, or the published value itself.
function lanTopologyAccessLabel(this: LanTopologyView, access?: string | null) {
  if (!access) return null;
  const labels: Record<string, string> = this.messages.access_types;
  return labels[access] ?? access;
}

function lanTopologyOpenPlacement(this: LanTopologyView, id?: string, target?: string) {
  // One window for every attachment: on one device, with the hub it was dropped on proposed,
  // or on a pasted list, read before anything is asked.
  if (this.current && this.snapshot) showWaitingPlacement(this.shadowRoot!, this.current, this.snapshot.nodes, this.locale,
    id ? [id] : [], () => this.snapshot?.nodes ?? [], id ? {suggested: target} : {paste: true});
}

// The devices that answer while nothing says where they are attached, in one window: the
// access point of a Wi-Fi client, the host of a cable, or the link nobody knows.
function lanTopologyOpenWaitingPlacement(this: LanTopologyView, ids: string[]) {
  if (!this.current || !this.snapshot) return;
  showWaitingPlacement(this.shadowRoot!, this.current, this.snapshot.nodes, this.locale, ids, () => this.snapshot?.nodes ?? []);
}

/** Asks which records are the access points a router names, over the view in use. */
function lanTopologyOpenAccessPoints(this: LanTopologyView, questions: AccessPointQuestion[]) {
  if (!this.current) return;
  showAccessPointWindow({root: this.shadowRoot!, hass: this.current, locale: this.locale, snapshot: () => this.snapshot,
    showToast: (text, follow) => this.showToast(text, follow),
    create: known => {
      if (this.current) void this.panelOptions.open(this.current, "add_node", this.messages.workshop.add_blank, this.messages, undefined, undefined, known);
    }}, questions);
}

// The radios of an access point, router or gateway and the networks each broadcasts, in a
// window over the page that asked for it.
/**
 * The Link quality group of a record: the Wi-Fi signal with its level and where it was read,
 * the rates the radio negotiated, and the response time with its last 24 hours. A reading
 * Home Assistant does not hold is left out, and the group with it when none is held.
 */
function lanTopologyLinkQualityFacts(this: LanTopologyView, node: TopologyNode, group: (title: string) => void,
                                     add: (label: string, value: string | null, note?: string) => void, rows: () => HTMLElement) {
  const quality = node.link_quality;
  if (!quality || (quality.signal_dbm == null && quality.rate_down_mbps == null && quality.rate_up_mbps == null && quality.response_ms == null)) return;
  const words = this.messages.link, language = this.locale.language;
  const limits = this.snapshot?.thresholds;
  if (!limits) return;
  group(words.group);
  window.clearTimeout(this.record.ageTimer);
  if (quality.signal_dbm != null && quality.signal_level) {
    // The age comes from the time of the measurement: an old one says that none followed.
    const source = quality.signal_source === "device" ? words.signal_device : words.signal_router;
    const measured = quality.signal_stale ? quality.signal_at : this.record.details?.signal_at;
    const note = measured == null ? source
      : this.format(quality.signal_stale ? words.note_stale : words.note_age, {source, age: agoText(language, measured)});
    add(quality.signal_stale ? words.signal_old : words.signal,
      this.format(words.signal_value, {dbm: dbmText(language, quality.signal_dbm), level: words.levels[quality.signal_level]}), note);
    const value = rows().lastElementChild as HTMLElement;
    value.dataset.signal = quality.signal_level;
    value.toggleAttribute("data-stale", !!quality.signal_stale);
    value.prepend(signalBars(quality.signal_level));
    if (!quality.signal_stale) {
      // A fresh measurement ages while the record stays open: its time is read again every minute.
      const nodeId = node.node_id;
      this.record.ageTimer = window.setTimeout(() => {
        if (this.selection === nodeId && this.isConnected) void this.readDetails(nodeId);
      }, 60_000);
    }
  }
  const negotiated = negotiatedText(language, quality);
  if (negotiated) add(words.rate, negotiated, words.rate_note);
  if (quality.response_ms != null) {
    const ms = measureText(language, quality.response_ms);
    // The level, and under it what the levels mean with the thresholds in force.
    add(words.response, quality.response_level
      ? this.format(words.response_value_level, {ms, level: words.response_levels[quality.response_level]})
      : this.format(words.response_value, {ms}),
      this.format(words.response_legend, {fast: limits.response_fast_ms.toLocaleString(language), slow: limits.response_slow_ms.toLocaleString(language)}));
    const figure = rows().lastElementChild as HTMLElement;
    if (quality.response_level) figure.dataset.response = quality.response_level;
    figure.title = words.response_note;
    const history = this.record.linkHistory;
    if (history && history.entity_id === quality.response_entity) {
      const values = history.points.map(point => point[1]).filter((value): value is number => value != null);
      const chart = values.length < 2 ? null : responseSparkline(history, this.format(words.history_label, {
        min: measureText(language, Math.min(...values)),
        max: measureText(language, Math.max(...values))}));
      if (chart) {
        const figure = document.createElement("span");
        figure.className = "response-history";
        const caption = document.createElement("small");
        caption.textContent = words.history_caption;
        figure.append(chart, caption);
        (rows().lastElementChild as HTMLElement).append(figure);
      }
    }
    void this.readLinkHistory(node.node_id, quality.response_entity ?? "");
  }
}

/** Reads the recorded response time of the equipment in view, once per record and sensor. */
async function lanTopologyReadLinkHistory(this: LanTopologyView, nodeId: string, entity: string) {
  const key = nodeId + "|" + entity;
  if (!this.current || this.record.linkHistoryKey === key) return;
  this.record.linkHistoryKey = key;
  // The curve of another sensor is not the one of this one.
  this.record.linkHistory = undefined;
  const request = this.selectionState.ticket;
  try {
    const history = await this.current.callWS<LinkHistory>({type: "ha_network_center/link_history", node_id: nodeId});
    if (!this.selectionState.isCurrent(request, nodeId)) return;
    this.record.linkHistory = history;
    console.debug("[ha_network_center] Read a response time history: samples=%d", history.samples);
    this.render();
  } catch (error) {
    // Without a readable history the record keeps the current figure alone.
    console.debug("[ha_network_center] Response time history unavailable: code=%s", requestErrorCode(error));
  }
}

/** Opens the window that declares the address ranges of a network, over the view in use. */
function lanTopologyOpenRanges(this: LanTopologyView, nodeId: string) {
  if (!this.current || !this.snapshot) return;
  showRangeWindow(this.shadowRoot!, this.current, this.snapshot, this.locale, nodeId, () => this.showToast(this.messages.plan.saved));
}

/**
 * Opens the window that says how equipment get their address. The plan's finding declares
 * reservations, so that answer is chosen; elsewhere nothing is chosen in advance.
 */
function lanTopologyDeclareReserved(this: LanTopologyView, nodeIds: string[], preset?: AddressAssignment) {
  if (!this.current || !this.snapshot) return;
  const wanted = new Set(nodeIds);
  showAssignmentWindow(this.shadowRoot!, this.current, this.snapshot.nodes.filter(node => wanted.has(node.node_id)), this.locale,
    this.snapshot.address_plans, preset, text => this.showToast(text));
}

/**
 * Opens the window that removes equipment, over the view in use: what goes with it, what
 * becomes of the devices below, and whether it would come back at once. One equipment that
 * carries nothing can be ignored instead, which keeps it out for good.
 */
function lanTopologyRemoveEquipment(this: LanTopologyView, request: RemovalRequest) {
  const hass = this.current;
  if (!hass) return;
  const ids = request.nodeIds ?? [];
  const node = ids.length === 1 && !request.keys?.length ? this.snapshot?.nodes.find(item => item.node_id === ids[0]) : undefined;
  const statuses = this.messages.statuses as Record<string, string>;
  new RemovalWindow(hass, () => this.snapshot?.nodes ?? [], this.locale, node ? {
    name: node.name, detail: [nativeValue(this.locale.language, node.node_type), node.ip, statuses[node.effective_status]].filter(Boolean).join(" · "),
    ignore: async () => {
      try {
        await hass.callWS({type: "ha_network_center/update_nodes", node_ids: ids, tracking: "ignore"});
        console.info("[ha_network_center] Ignored an equipment instead of removing it");
        return undefined;
      } catch (error) { return requestErrorCode(error); }
    }, ...request,
  } : request, text => {
    this.showToast(text);
    this.networkInventory.changed();
  }).open(this.shadowRoot!);
}

/** Opens what the address plans contradict as a window over the tab in use. */
function lanTopologyOpenPlanFindings(this: LanTopologyView) {
  if (!this.snapshot?.address_plans) return;
  showPlanFindingsWindow(this.shadowRoot!, this.snapshot.address_plans, this.snapshot.nodes, this.locale, {
    inspect: id => { this.showRecord(id); },
    source: key => providerTitle(this.current, key),
    openRanges: id => this.openRanges(id),
    declareReserved: ids => this.declareReserved(ids, "reserved"),
    acknowledgeFixed: ids => void this.acknowledgeFixed(ids),
  });
}

/** Takes fixed addresses that changed out of the address plan: the new address is the one to keep. */
async function lanTopologyAcknowledgeFixed(this: LanTopologyView, nodeIds: string[]) {
  if (!this.current) return;
  try {
    await this.current.callWS({type: "ha_network_center/acknowledge_address_changes", node_ids: nodeIds});
    console.info("[ha_network_center] Acknowledged fixed address changes: count=%d", nodeIds.length);
  } catch (error) {
    console.warn("[ha_network_center] Acknowledgement of fixed addresses refused: code=%s", requestErrorCode(error));
    this.showToast(this.messages.plan.f_changed_failed);
  }
}

/** Opens the window that declares the ports of a switch, over the view in use. */
function lanTopologyOpenPorts(this: LanTopologyView, nodeId: string) {
  if (!this.current || !this.snapshot) return;
  showPortWindow(this.shadowRoot!, this.current, this.snapshot, this.locale, nodeId, text => this.showToast(text));
}

function lanTopologyOpenRadios(this: LanTopologyView, nodeId: string) {
  if (!this.current || !this.snapshot) return;
  showRadioWindow(this.networksHost(), nodeId, () => this.showToast(this.messages.radios.saved));
}

/** What the windows of the Wi-Fi networks need of the view they stand over. */
function lanTopologyNetworksHost(this: LanTopologyView): NetworksWindowHost {
  return {root: this.shadowRoot!, hass: this.current!, locale: this.locale, snapshot: () => this.snapshot, showToast: (text, follow) => this.showToast(text, follow)};
}

/** Says what one or several Wi-Fi networks are for, over the view in use. */
function lanTopologyOpenNetworks(this: LanTopologyView, networks: readonly WifiNetworkUse[]) {
  if (this.current && this.snapshot) showNetworksWindow(this.networksHost(), networks);
}
