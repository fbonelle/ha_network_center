// Topology feed: subscription to snapshots and deltas, incremental updates and resolved incident pages.

interface LanTopologyView {
  connect: typeof lanTopologyConnect;
  renderUpdate: typeof lanTopologyRenderUpdate;
  flashChange: typeof lanTopologyFlashChange;
  loadIncidentHistory: typeof lanTopologyLoadIncidentHistory;
}

LanTopologyView.prototype.connect = lanTopologyConnect;
LanTopologyView.prototype.renderUpdate = lanTopologyRenderUpdate;
LanTopologyView.prototype.flashChange = lanTopologyFlashChange;
LanTopologyView.prototype.loadIncidentHistory = lanTopologyLoadIncidentHistory;

function lanTopologyConnect(this: LanTopologyView) {
  const connection = this.current?.connection;
  if (!this.isConnected || !connection || connection === this.connection) return;
  window.clearTimeout(this.retryTimer);
  this.unsubscribe?.();
  this.unsubscribe = undefined;
  this.connection = connection;
  this.snapshot = undefined;
  this.networkChanges.reset();
  this.networkInventory.reset();
  this.wifiInventory.reset();
  this.clearDetails();
  this.incidentPaging.offset = 0;
  this.incidentPaging.history = undefined;
  this.incidentPaging.loading = this.incidentPaging.error = false;
  this.yamlTransfer.reset();
  this.failed = false;
  const generation = ++this.generation;
  console.debug("[ha_network_center] Connecting to topology updates", this.fixedView ?? (this.manage ? "panel" : "overview"));
  if (this.view === "incidents" && this.incidentPaging.state === "resolved") void this.loadIncidentHistory();
  this.render();
  void subscribeTopology(this.current!, (snapshot, delta) => {
    if (generation !== this.generation) return;
    if (this.snapshot?.revision !== snapshot.revision) {
      console.debug("[ha_network_center] Received topology revision", snapshot.revision,
        "nodes", snapshot.nodes.length, "incidents", snapshot.incidents.length);
    }
    const previous = this.snapshot;
    const configurationChanged = snapshot.configuration_revision !== this.snapshot?.configuration_revision;
    this.retryDelay = 1000;
    this.snapshot = snapshot;
    if ((this.view === "configuration" || this.settingsWindow?.open) && (previous?.network_controls !== snapshot.network_controls || previous?.discovery_settings !== snapshot.discovery_settings)) this.renderNetworkControls();
    this.failed = false;
    this.applyMotion();
    if (!previous && this.manage) {
      const key = new URLSearchParams(location.search).get("equipment");
      // An address that names a record of the inventory opens it over the view the address names.
      if (key && (this.view === "administration" || !snapshot.nodes.some(n => n.node_id === key))) {
        this.networkInventory.localize(this.messages);
        void this.networkInventory.openEquipment(key);
      }
      if (key && this.view === "topology" && snapshot.nodes.some(n => n.node_id === key)) {
        this.render();
        this.embeddedCards.get("topology")?.adoptSelection(key);
      }
    }
    const adopted = this.pendingSelection;
    this.pendingSelection = undefined;
    const selected = this.selection ?? adopted;
    if (selected && (configurationChanged || adopted) && (selected === "wan" || snapshot.nodes.some((node) => node.node_id === selected))) {
      void this.selectNode(selected, false, !!adopted);
    } else if (delta && previous) {
      this.renderUpdate(previous, delta);
    } else {
      this.render();
    }
  }).then((unsubscribe) => {
    if (generation !== this.generation) unsubscribe();
    else this.unsubscribe = unsubscribe;
  }).catch((error) => {
    if (generation !== this.generation) return;
    if (error?.code !== "unauthorized") {
      const delay = this.retryDelay;
      this.retryDelay = Math.min(30000, delay * 2);
      this.retryTimer = window.setTimeout(() => {
        if (generation !== this.generation || !this.isConnected) return;
        this.connection = undefined;
        this.connect();
      }, delay);
      console.debug("[ha_network_center] Subscription retry scheduled", delay);
    }
    console.warn("[ha_network_center] Could not subscribe to topology updates");
    this.failed = true;
    this.render();
  });
}

function lanTopologyRenderUpdate(this: LanTopologyView, previous: Snapshot, delta: SnapshotDelta) {
  if (this.hidden) return;
  const snapshot = this.snapshot!;
  const updates = Object.entries(delta.node_changes);
  const searchesMetadata = !!this.search.value.trim();
  // A row that lost a field is drawn again as a whole, as when such a revision came as a full
  // snapshot: what a view draws from a field that is gone is not listed field by field.
  const lostFields = Object.keys(delta.node_removed ?? {}).length > 0;
  const full = lostFields || (this.view === "conflicts" && updates.some(([, fields]) => "wifi_issues" in fields || "name" in fields)) || updates.some(([, fields]) =>
    ["name", "parent_id", "speed_mbps", "wifi_issues", "reported_medium", "observed_wifi_parent_id", "wifi_band_ghz", "wifi_band_source", "estimated_wifi_parent_id", "last_wifi_parent_id", "access_point_unknown", "access_point_candidates", "network_router_id", "is_root", "link", "node_type", "icon", "ip", "family", "mac_addresses", "ip_source", "address_missing", "identity", "suggested_name", "unmanaged", "ports", "parent_port", "path_rate", "ip_assignment", "estimated_wifi_source", "wifi_standard", "wifi_rate_mbps", "wifi_radios", "mesh_role", "backhaul", "mac_off_link", "detected_link", "detected_link_source", "detected_link_at", "detected_band_ghz", "link_unknown", "link_to_specify"].some(key => key in fields) ||
    ("organization" in fields && (searchesMetadata || this.config.areas?.length || this.config.ha_labels?.length)) ||
    ("effective_status" in fields && (!!this.statusFilter.value || this.config.sort_by==="status")));
  // A changed health state can promote a folded client and change the legend.
  const constellationHealthChanged = this.view === "network_map" && updates.some(([,fields]) =>
    "effective_status" in fields || "reason" in fields);
  if (constellationHealthChanged) console.debug("[ha_network_center] Updating constellation health and ring membership");
  const overviewChanged = (this.view === "overview" || this.view === "infrastructure") && updates.some(([,fields]) =>
    "effective_status" in fields || "mapAssociation" in fields);
  if (full || constellationHealthChanged || overviewChanged || (this.view === "incidents" && "incidents" in delta.changes) ||
      (this.view === "infrastructure" && "address_plans" in delta.changes) ||
      (this.view === "wifi" && updates.some(([, fields]) => "link_quality" in fields)) ||
      ((this.view === "diagram" || this.view === "network_map") && previous.wan?.status !== snapshot.wan?.status)) {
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
  if ("lan" in delta.changes || "wan" in delta.changes) this.renderOverview();
  if (this.selection === "wan" && "wan" in delta.changes) this.renderInternetDetails();
  if (isPanelPage(this.view) || (this.manage && this.view === "conflicts")) this.renderMaintenance();
  if (this.manage) return;
  const statuses: Record<string, string> = this.messages.statuses;
  if (this.selection && (Object.hasOwn(delta.node_changes, this.selection) || "incidents" in delta.changes))
    this.renderDetails(statuses);
  for (const [id, fields] of updates) {
    if (this.view === "network_map" && "traffic_mbps" in fields) {
      const node = snapshot.nodes.find(item => item.node_id === id);
      if (node) NetworkMap.refreshTraffic(this.list, node);
    }
    if (this.view === "explorer" && "traffic_mbps" in fields)
      this.list.querySelector(`[data-explorer-node="${CSS.escape(id)}"]`)?.toggleAttribute("data-active-link",(fields.traffic_mbps ?? 0)>0);
    if (!fields.effective_status) continue;
    if (this.view === "diagram") {
      this.diagramKey = "";
      this.detachedKey = "";
    }
    const escaped = CSS.escape(id);
    const status = fields.effective_status;
    const label = statuses[status] ?? this.messages.unknown;
    if (this.view === "explorer") {
      const row = this.list.querySelector<HTMLElement>(`[data-explorer-node="${escaped}"]`);
      if (row) {
        row.dataset.health = status;
        const flag = row.querySelector<HTMLElement>(".explorer-flag");
        if (flag) {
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
        button.setAttribute("aria-label", `${button.textContent} · ${label}`);
        row.querySelector(".status-pill")?.replaceWith(statusPill(status, label));
      }
    } else if (this.view === "wifi" || this.view === "diagram") {
      const container = this.view === "wifi" ? this.list : this.detached;
      const pill = container.querySelector<HTMLElement>(`[data-live-node="${escaped}"] .status-pill`);
      if (pill) {
        pill.dataset.health = status;
        pill.textContent = label;
        pill.closest("button")!.dataset.health = status;
        this.flashChange(pill.closest("button")!);
        continue;
      }
      if (this.view !== "diagram") continue;
      const button = this.diagramSurface.querySelector<HTMLButtonElement>(`[data-live-node="${escaped}"]`);
      if (button) {
        button.dataset.state = button.dataset.health = status;
        const text = label + (button.dataset.statusSuffix ?? "");
        const caption = button.querySelector("small");
        if (caption) caption.textContent = text;
        if (!caption || button.dataset.bandDescription) button.setAttribute("aria-label",
          [button.dataset.name, text, button.dataset.bandDescription].filter(Boolean).join(" · "));
      }
    }
  }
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
  if (!hass || !this.connection) return;
  const generation = this.generation;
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
      ...(this.config.root ? {node_ids:branchNodes((this.snapshot?.nodes ?? []).map(displayNode),this.config.root).map(n=>n.node_id)} : {}),
    });
    if (request !== this.incidentPaging.request || generation !== this.generation) return;
    this.incidentPaging.history = result;
    console.debug("[ha_network_center] Loaded resolved incident page", severity || "all", result.incidents.length, result.total);
  } catch (error) {
    if (request !== this.incidentPaging.request || generation !== this.generation) return;
    this.incidentPaging.error = true;
    console.warn("[ha_network_center] Could not load resolved incident page: code=%s", requestErrorCode(error));
  } finally {
    if (request === this.incidentPaging.request && generation === this.generation) {
      this.incidentPaging.loading = false;
      this.render();
    }
  }
}
