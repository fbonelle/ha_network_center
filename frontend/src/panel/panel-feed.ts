// Topology feed of the view: what it forgets on a new connection, what it draws from a revision
// (the subscription itself is the view's ViewFeed), and resolved incident pages.

interface LanTopologyView {
  connect: typeof lanTopologyConnect;
  forgetConnection: typeof lanTopologyForgetConnection;
  receiveRevision: typeof lanTopologyReceiveRevision;
  openAddressedEquipment: typeof lanTopologyOpenAddressedEquipment;
  renderUpdate: typeof lanTopologyRenderUpdate;
  flashChange: typeof lanTopologyFlashChange;
  loadIncidentHistory: typeof lanTopologyLoadIncidentHistory;
}

LanTopologyView.prototype.connect = lanTopologyConnect;
LanTopologyView.prototype.forgetConnection = lanTopologyForgetConnection;
LanTopologyView.prototype.receiveRevision = lanTopologyReceiveRevision;
LanTopologyView.prototype.openAddressedEquipment = lanTopologyOpenAddressedEquipment;
LanTopologyView.prototype.renderUpdate = lanTopologyRenderUpdate;
LanTopologyView.prototype.flashChange = lanTopologyFlashChange;
LanTopologyView.prototype.loadIncidentHistory = lanTopologyLoadIncidentHistory;

// Follows the connection Home Assistant gives the view; the feed decides whether it is a new
// one and calls the handlers below.
function lanTopologyConnect(this: LanTopologyView) {
  if (this.isConnected) this.feed.follow(this.current);
}

// A new connection: what the view read through the previous one is forgotten.
function lanTopologyForgetConnection(this: LanTopologyView) {
  this.networkChanges.reset();
  this.networkInventory.reset();
  this.wifiInventory.reset();
  this.sources.readFor = this.sources.listeners = undefined;
  this.clearDetails();
  this.incidentPaging.offset = 0;
  this.incidentPaging.history = undefined;
  this.incidentPaging.loading = this.incidentPaging.error = false;
  this.yamlTransfer.reset();
  if (this.view === "incidents" && this.incidentPaging.state === "resolved") void this.loadIncidentHistory();
  this.render();
}

// A revision from the feed: what the view draws again, and, for the panel's first revision,
// the record its address names.
function lanTopologyReceiveRevision(this: LanTopologyView, snapshot: Snapshot, previous: Snapshot | undefined, delta?: SnapshotDelta) {
  const configurationChanged = snapshot.configuration_revision !== previous?.configuration_revision;
  this.applyMotion();
  this.inconsistencyList?.();
  if (!previous && this.manage) this.openAddressedEquipment(snapshot);
  const adopted = this.selectionState.takePending();
  const selected = this.selection ?? adopted;
  if (selected && (configurationChanged || adopted) && (selected === "wan" || snapshot.nodes.some((node) => node.node_id === selected))) {
    if (adopted) void this.selectNode(selected, false, true);
    else this.followConfiguration(selected);
  } else if (delta && previous) {
    this.renderUpdate(previous, delta);
    // A problem can start or end without any equipment changing: the overview is told of it here.
    if (this.manage && this.view === "overview") this.waitingWork.follow();
  } else {
    this.render();
  }
}

// The record the panel's address names, over the view it names, or the new devices of the
// inventory: read with the first revision, then each time Home Assistant brings the open panel
// to such an address. A device added since opens the record of its equipment, and one the
// inventory no longer holds is told.
function lanTopologyOpenAddressedEquipment(this: LanTopologyView, snapshot: Snapshot) {
  const named = new URLSearchParams(location.search), key = named.get("equipment");
  // An address that names the list of devices opens that section of Administration, on the devices to sort when it says so.
  if (this.navigation.takeDevices() && this.view === "administration") {
    this.adminWorkshop.show("equipment");
    if (named.get("category") === "new_devices") this.networkInventory.showList("sort");
  }
  if (!key) return;
  const configured = snapshot.nodes.some(n => n.node_id === key);
  if (this.view === "administration" || !configured) {
    this.networkInventory.localize(this.messages);
    void this.networkInventory.openEquipment(key).then(found => {
      if (found === false) this.showToast(this.messages.panel_tasks.device_gone);
    });
  }
  if (this.view === "topology" && configured) {
    this.render();
    this.embeddedCards.get("topology")?.adoptSelection(key);
  }
}

/** What the first page says besides the equipment: the information sources, and what a router leaves out about its access points. */
const overviewFields = ["sources", "network_controls", "address_sweep", "reverse_dns", "identity_probes", "agents", "access_point_detail_missing"];
/** What the header says: the health of the network, its open incidents, a pause and the Internet access. */
const headerFields = ["lan", "wan", "incidents", "paused_since"];

/**
 * Draws what a partial revision changed. The backend tells the fields that changed and nothing else,
 * the whole snapshot being for a new connection or another configuration: what the view shows
 * afterwards is what it would show drawn as a whole (the ``partial`` check of the Chrome bench
 * compares the two, field by field, on every screen).
 */
function lanTopologyRenderUpdate(this: LanTopologyView, previous: Snapshot, delta: SnapshotDelta) {
  if (this.hidden) return;
  const snapshot = this.snapshot!;
  const updates = Object.entries(delta.node_changes);
  const searchesMetadata = !!this.search.value.trim();
  // A row that lost a field is drawn again as a whole, as when such a revision came as a full
  // snapshot: what a view draws from a field that is gone is not listed field by field.
  const lostFields = Object.keys(delta.node_removed ?? {}).length > 0;
  const full = lostFields || (this.view === "conflicts" && updates.some(([, fields]) => "wifi_issues" in fields || "name" in fields)) || updates.some(([, fields]) =>
    ["name", "parent_id", "speed_mbps", "wifi_issues", "reported_medium", "observed_wifi_parent_id", "wifi_band_ghz", "wifi_band_source", "estimated_wifi_parent_id", "last_wifi_parent_id", "named_wifi_parent_id", "heard_wifi_parent_id", "access_point_unknown", "unknown_access_point", "reported_ap_names", "access_point_candidates", "network_router_id", "is_root", "link", "node_type", "icon", "ip", "family", "mac_addresses", "ip_source", "address_missing", "identity", "suggested_name", "unmanaged", "ports", "parent_port", "path_rate", "ip_assignment", "ip_assignment_source", "uplink_lost_at", "estimated_wifi_source", "wifi_standard", "wifi_rate_mbps", "wifi_radio_index", "wifi_capabilities", "wifi_radios", "heard_radios", "mesh_role", "backhaul", "mac_off_link", "ip_off_link", "detected_link", "detected_link_source", "detected_link_at", "detected_band_ghz", "link_unknown", "link_to_specify"].some(key => key in fields) ||
    ("organization" in fields && (searchesMetadata || this.config.areas?.length || this.config.ha_labels?.length)) ||
    ("effective_status" in fields && (!!this.statusFilter.value || this.config.sort_by==="status")));
  // A changed health state can promote a folded client and change the legend.
  const constellationHealthChanged = this.view === "network_map" && updates.some(([,fields]) =>
    "effective_status" in fields || "reason" in fields);
  if (constellationHealthChanged) console.debug("[ha_network_center] Updating constellation health and ring membership");
  // A state changes the wire that leads to a device, what the group that folds it says and the legend.
  const diagramHealthChanged = this.view === "diagram" && updates.some(([,fields]) => "effective_status" in fields);
  // The map keeps what it drew and changes only what differs: states, rooms and its legend.
  const mapChanged = this.view === "network_graph" && updates.some(([,fields]) =>
    "effective_status" in fields || "reason" in fields || "organization" in fields);
  const overviewChanged = (this.view === "overview" || this.view === "infrastructure") && updates.some(([,fields]) =>
    "effective_status" in fields || "mapAssociation" in fields || "silent" in fields)
    || (this.view === "overview" && overviewFields.some(key => key in delta.changes));
  // An incident says the state of its cause, its last answer and whether the equipment above it answers.
  const incidentsChanged = this.view === "incidents" && ("incidents" in delta.changes || updates.some(([,fields]) =>
    "effective_status" in fields || "last_answer" in fields));
  if (full || constellationHealthChanged || diagramHealthChanged || mapChanged || overviewChanged || incidentsChanged ||
      (this.view === "conflicts" && "wifi_security" in delta.changes) ||
      ((this.view === "overview" || this.view === "wifi") && "unknown_access_points" in delta.changes) ||
      (this.view === "infrastructure" && ("address_plans" in delta.changes || updates.some(([, fields]) => movesAttachment(fields)))) ||
      (this.view === "wifi" && ("thresholds" in delta.changes || (this.wifiMode === "advice" && ("channel_analysis" in delta.changes || "wifi_modes" in delta.changes)))) ||
      (this.view === "wifi" && updates.some(([, fields]) => "link_quality" in fields || (this.wifiMode === "advice" && "heard_radios" in fields))) ||
      ((this.view === "diagram" || this.view === "network_map" || this.view === "network_graph") && previous.wan?.status !== snapshot.wan?.status)) {
    this.render();
    return;
  }
  if (this.view === "diagram" && updates.some(([,fields]) => "traffic_mbps" in fields)) {
    const rates = new Map(previous.nodes.map(node => [node.node_id, (node.traffic_mbps ?? 0) > 0]));
    if (updates.some(([id, fields]) => "traffic_mbps" in fields && rates.get(id) !== ((fields.traffic_mbps ?? 0) > 0))) {
      this.render();
      return;
    }
  }
  if (headerFields.some(key => key in delta.changes)) this.renderOverview();
  if ("incidents" in delta.changes) this.labelIncidentsTab(this.manage ? this.navigationButtons.get("incidents")! : this.incidentsButton);
  if (this.manage) {
    this.renderNotices();
    this.followSettingsWindow();
  }
  if (this.selection === "wan" && "wan" in delta.changes) this.renderInternetDetails();
  if (isPanelPage(this.view)) this.renderMaintenance();
  if (this.manage) return;
  const statuses: Record<string, string> = this.messages.statuses;
  // A record speaks of its own equipment, of those on its path, of the incidents and of the settings
  // in force. It compares what it would say with what it says, and draws only what differs.
  if (selectsEquipment(this.selection)) this.renderDetails(statuses);
  for (const [id, fields] of updates) {
    if (this.view === "network_map" && "traffic_mbps" in fields) {
      const node = snapshot.nodes.find(item => item.node_id === id);
      if (node) NetworkMap.refreshTraffic(this.list, node);
    }
    if (this.view === "network_graph" && "traffic_mbps" in fields) {
      const node = snapshot.nodes.find(item => item.node_id === id);
      if (node) this.networkGraph.refreshTraffic(node);
    }
    if (this.view === "explorer" && "traffic_mbps" in fields)
      this.list.querySelector(`[data-explorer-node="${CSS.escape(id)}"]`)?.toggleAttribute("data-active-link",(fields.traffic_mbps ?? 0)>0);
    if (!fields.effective_status) continue;
    const escaped = CSS.escape(id);
    const status = fields.effective_status;
    const label = statuses[status] ?? this.messages.unknown;
    if (this.view === "explorer") {
      const row = this.list.querySelector<HTMLElement>(`[data-explorer-node="${escaped}"]`);
      if (row) {
        row.dataset.health = status;
        const flag = row.querySelector<HTMLElement>(".explorer-flag");
        if (flag) {
          // The name read aloud says the state too.
          row.setAttribute("aria-label", (row.getAttribute("aria-label") ?? "").replace(" · " + flag.textContent, " · " + label));
          flag.dataset.health = status;
          flag.textContent = label;
        }
        this.flashChange(row);
      }
    } else if (this.view === "topology") {
      const button = this.list.querySelector<HTMLButtonElement>(`[data-tree-control="node:${escaped}"]`);
      const row = button?.closest<HTMLElement>(".device-row");
      if (button && row) {
        row.dataset.health = status;
        this.flashChange(row);
        // The name as the row was drawn with it: the text of the button holds the name and its address without a space.
        button.setAttribute("aria-label", `${button.dataset.name ?? button.textContent} · ${label}`);
        row.querySelector(".status-pill")?.replaceWith(statusPill(status, label));
      }
    } else if (this.view === "wifi") {
      const pill = this.list.querySelector<HTMLElement>(`[data-live-node="${escaped}"] .status-pill`);
      if (!pill) continue;
      pill.dataset.health = status;
      pill.textContent = label;
      pill.closest("button")!.dataset.health = status;
      this.flashChange(pill.closest("button")!);
    }
  }
  // The chips count the equipment by state: a state that changes alone changes their counts.
  if (updates.some(([, fields]) => "effective_status" in fields)) this.renderFilterChips(statuses, this.messages.link_options, this.shownNodes().nodes);
}

// Briefly highlights an element whose status just changed. Restarting the
// animation lets consecutive changes on the same element each show.
function lanTopologyFlashChange(this: LanTopologyView, element: HTMLElement) {
  element.removeAttribute("data-changed");
  void element.offsetWidth;
  element.setAttribute("data-changed", "");
  element.addEventListener("animationend", () => element.removeAttribute("data-changed"), {once: true});
}

async function lanTopologyLoadIncidentHistory(this: LanTopologyView) {
  const hass = this.current;
  if (!hass || !this.feed.connection) return;
  const generation = this.feed.epoch;
  const request = ++this.incidentPaging.request;
  this.incidentPaging.loading = true;
  this.incidentPaging.error = false;
  const severity = this.incidentSeverity.value;
  this.render();
  try {
    const result = await hass.callWS<{ incidents: TopologyIncident[]; total: number }>({
      type: "ha_network_center/get_incidents", state: "resolved",
      offset: this.incidentPaging.offset, limit: LanTopologyView.incidentPageSize,
      ...(severity ? { severity } : {}),
      ...(this.config.root ? {node_ids:branchNodes(displayNodes(this.snapshot?.nodes ?? []),this.config.root).map(n=>n.node_id)} : {}),
    });
    if (request !== this.incidentPaging.request || generation !== this.feed.epoch) return;
    this.incidentPaging.history = result;
    console.debug("[ha_network_center] Loaded resolved incident page", severity || "all", result.incidents.length, result.total);
  } catch (error) {
    if (request !== this.incidentPaging.request || generation !== this.feed.epoch) return;
    this.incidentPaging.error = true;
    console.warn("[ha_network_center] Could not load resolved incident page: code=%s", requestErrorCode(error));
  } finally {
    if (request === this.incidentPaging.request && generation === this.feed.epoch) {
      this.incidentPaging.loading = false;
      this.render();
    }
  }
}
