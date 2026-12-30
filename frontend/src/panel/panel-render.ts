// Rendering of the current view from the published snapshot.

interface LanTopologyView {
  render: typeof lanTopologyRender;
  renderFullView: typeof lanTopologyRenderFullView;
  shownNodes: typeof lanTopologyShownNodes;
}

LanTopologyView.prototype.render = lanTopologyRender;
LanTopologyView.prototype.renderFullView = lanTopologyRenderFullView;
LanTopologyView.prototype.shownNodes = lanTopologyShownNodes;

/**
 * The button that takes the view to the whole screen, and back. The drawings of the panel
 * always have it, a card when its `fullscreen` option asks for it. Over a drawing it is an icon
 * beside the zoom; the other views keep it in words above their content.
 */
function lanTopologyRenderFullView(this: LanTopologyView) {
  const button = this.fullView, words = this.messages.card_controls, shown = this.fullScreen.shown;
  const drawing = drawingViews.has(this.view);
  this.toggleAttribute("data-full-drawing", shown && drawing);
  button.hidden = !(this.config.fullscreen || shown || (drawing && this.hasAttribute("data-embedded")));
  const label = shown ? words.fullscreen_exit : words.fullscreen;
  const kind = drawing ? "icon" : "words";
  if (button.dataset.kind !== kind || button.dataset.label !== label) {
    button.dataset.kind = kind;
    button.dataset.label = label;
    if (drawing) {
      const icon = document.createElement("ha-icon");
      icon.setAttribute("icon", shown ? "mdi:fullscreen-exit" : "mdi:fullscreen");
      button.replaceChildren(icon);
      button.setAttribute("aria-label", label);
      button.title = label;
    } else {
      button.textContent = label;
      button.removeAttribute("aria-label");
      button.removeAttribute("title");
    }
  }
  // The bar of a drawing holds the button after the zoom.
  const place = drawing ? null : this.workspace.firstElementChild;
  if (place && button.parentElement !== place) place.prepend(button);
}

/** The equipment the scope of a card keeps (`projected`), and among them those of the branch the view shows (`nodes`). */
function lanTopologyShownNodes(this: LanTopologyView) {
  let projected = displayNodes(this.snapshot?.nodes ?? []);
  const {areas,ha_labels,include_nodes,exclude_nodes} = this.config;
  if (areas?.length || ha_labels?.length || include_nodes?.length || exclude_nodes?.length) {
    const matches = new Set(projected.filter(n => (!areas?.length || areas.includes(n.organization?.area ?? "")) &&
      (!ha_labels?.length || n.organization?.labels?.some(label=>ha_labels.includes(label))) &&
      (!include_nodes?.length || include_nodes.includes(n.node_id)) && !exclude_nodes?.includes(n.node_id)).map(n=>n.node_id));
    const visible = topologyContext(projected,matches);
    projected = projected.filter(n=>visible.has(n.node_id) && !exclude_nodes?.includes(n.node_id));
  }
  const navigable = this.view === "explorer" || this.view === "network_map";
  const nodes = navigable ? projected : branchNodes(projected,this.view==="diagram" ? this.diagramRoot : this.config.root, this.view === "diagram");
  return {projected, nodes};
}

function lanTopologyRender(this: LanTopologyView) {
  if (this.hidden) return;
  const holdWifi = this.view === "wifi" ? this.holdWifiPlace() : undefined;
  // On a phone the overview follows the page scroll; the other views keep their own list scroll.
  this.list.classList.toggle("overview-list", this.view === "overview");
  // The backbone table keeps its record beside it, like the overview.
  this.list.classList.toggle("infrastructure-list", this.view === "infrastructure");
  // Switching views slides the new content in.
  const page = this.view;
  if (this.renderedView !== undefined && this.renderedView !== page) {
    for (const element of [this.workspace, this.administration, this.configuration, this.qualityPage]) {
      element.classList.remove("view-enter");
      void element.offsetWidth;
      element.classList.add("view-enter");
    }
  }
  this.renderedView = page;
  const title = this.shadowRoot?.querySelector("h2");
  if (title) {
    // A single-view card is named after its view: on a dashboard of several cards the
    // repeated "Network ·" prefix said nothing.
    title.textContent = this.config.title?.trim() || (this.fixedView
      ? topologyViewLabel(this.fixedView, this.messages)
      : this.messages.network_title);
  }
  this.arrangeDrawing();
  // The tabbed card shows other views in the same place: the line of tools leaves with the Wi-Fi one.
  if (this.view !== "wifi") this.wifiBar.element.hidden = this.wifiBar.legend.hidden = true;
  this.renderFullView();
  this.renderOverview();
  if (this.manage) { this.renderPanel(); return; }
  const searchLabel = this.messages.find_a_device;
  // Beside the controls of a drawing on a phone, the field has no room for its whole sentence.
  this.search.placeholder = this.drawingPlace === "row" || this.wifiSearchIsShort() ? this.messages.journal.search_short : searchLabel;
  this.search.setAttribute("aria-label", searchLabel);
  this.deviceControls.hidden = (this.view === "network_graph" && this.drawingPlace !== "above") || this.view === "overview" || this.view === "infrastructure" || this.view === "explorer" || this.view === "conflicts" || this.view === "incidents" || (this.view === "diagram" && !!this.config.compact);
  this.linkFilter.hidden = this.view === "wifi";
  const statuses: Record<string, string> = this.messages.statuses;
  const links: Record<string, string> = this.messages.link_options;
  this.statusFilter.setAttribute("aria-label", this.messages.filter_device_status);
  this.linkFilter.setAttribute("aria-label", this.messages.filter_device_link);
  for (const option of this.statusFilter.options) option.text = statuses[option.value] ?? this.messages.all_device_statuses;
  for (const option of this.linkFilter.options) option.text = links[option.value] ?? this.messages.all_device_links;
  const query = this.normalized(this.search.value.trim());
  this.list.onscroll = null;
  const {projected, nodes} = this.shownNodes();
  // The chips count the equipment the view shows: the branch and the scope of a card, not the whole network.
  this.renderFilterChips(statuses, links, nodes);
  const statusFilter = this.statusFilter.value;
  const linkFilter = this.view === "wifi" ? "wifi" : this.linkFilter.value;
  const placementFilter = this.view === "topology" || this.view === "wifi" ? this.placementFilter : "";
  // On the map a search leaves every equipment at its place and lights those it finds.
  const lit = this.view === "network_graph" ? query : "";
  const named = (node: TopologyNode) => this.normalized([node.name, node.ip, macText(node), node.family, node.organization?.area, node.organization?.floor,
    ...(node.organization?.labels ?? []), node.organization?.manufacturer, node.organization?.model].join(" ")).includes(query);
  const matching = this.view !== "incidents" && ((query && !lit) || statusFilter || linkFilter || placementFilter || this.config.family)
    ? new Set(nodes.filter((node) =>
      (!this.config.family || node.family === this.config.family) &&
      (!placementFilter || isUnassigned(node)) &&
      (!statusFilter || node.effective_status === statusFilter) &&
      (!linkFilter || this.linkMedium(node) === linkFilter) &&
      (!query || !!lit || named(node)),
    ).map((node) => node.node_id)) : null;
  const visible = matching && this.view !== "wifi" ? topologyContext(nodes, matching) : null;
  this.incidentControls.hidden = this.view !== "incidents" || !this.snapshot;
  this.diagramButton.textContent = this.messages.view_modes.schematic;
  this.diagramButton.setAttribute("aria-pressed", String(this.view === "diagram"));
  const showDiagram = this.view === "diagram" && (visible?.size ?? nodes.length) > 0;
  const focus = this.view === "diagram" ? projected.find(n=>n.node_id===(this.diagramBranch ?? this.diagramRoot)) : undefined;
  const upstream = focus && projected.find(n=>n.node_id===focus.parent_id);
  this.diagramUpstream = upstream;
  this.detached.hidden = true;
  this.diagramViewport.hidden = !showDiagram;
  if (!showDiagram) this.diagramTrail.hidden = true;
  const showDiagramTools = showDiagram && !this.config.compact && (this.manage || this.fixedView === "diagram");
  this.diagramTools.hidden = !showDiagramTools;
  this.diagramTools.style.display = showDiagramTools ? "" : "none";
  this.list.hidden = showDiagram;
  this.topologyButton.textContent = this.messages.view_modes.list;
  this.labelIncidentsTab(this.incidentsButton);
  this.wifiButton.textContent = this.messages.wifi;
  this.topologyButton.setAttribute("aria-pressed", String(this.view === "topology"));
  this.homeButton.textContent = this.messages.overview;
  this.homeButton.setAttribute("aria-pressed", String(this.view === "overview"));
  this.infrastructureButton.textContent = this.messages.infrastructure;
  this.infrastructureButton.setAttribute("aria-pressed", String(this.view === "infrastructure"));
  this.incidentsButton.setAttribute("aria-pressed", String(this.view === "incidents"));
  this.wifiButton.setAttribute("aria-pressed", String(this.view === "wifi"));

  // What scrolls around a list of its own keeps its place too: the column of blocks where the
  // view is too short for that list, the whole view in a card without a set height.
  const places = [this.list, this.workspace].map(element => [element, element.scrollTop] as const);
  const keepPlaces = () => { for (const [element, place] of places) if (element.scrollTop !== place) element.scrollTop = place; };
  this.renderDetails(statuses);
  // A record shown as a window is all this view draws.
  if (this.recordWindow) return;

  if (!this.snapshot) {
    this.list.textContent = this.feed.failed
      ? this.messages.topology_unavailable
      : this.messages.loading;
    return;
  }

  if (this.view === "overview") {
    const hold = holdOverviewBlock(this.list.scrollTop ? this.list : this.workspace);
    // A device opens its record here, beside the overview: a click never leaves the view.
    const inspect = (id: string, block?: OverviewBlock) => {
      this.openedIn = block;
      void this.selectNode(id);
    };
    this.networkOverview.draw(this.list, nodes, this.locale, {
      inspect,
      // The clients that answer without a known access point are placed from here.
      place: ids => this.openWaitingPlacement(ids),
      link: node => this.linkLabel(node),
      bands: this.config.show_wifi_band !== false,
      accessPointDetail: this.snapshot.access_point_detail_missing ?? [],
      // The access points a router names and no record answers to: one answer for all their clients.
      unknownAccessPoints: accessPointsToIdentify(this.snapshot),
      identify: questions => this.openAccessPoints(questions),
      selected: this.selection,
      // What waits for somebody belongs to the panel too, which has Administration to settle it.
      waiting: this.waitingLines?.(),
      // The information sources belong to the panel: a card shows the network itself.
      sources: this.hasAttribute("data-embedded") ? sourceGroups(this.messages, this.current, this.snapshot) : [],
      openIntegration: domain => {
        history.pushState(null, "", "/config/integrations/integration/" + domain);
        window.dispatchEvent(new CustomEvent("location-changed", {detail: {replace: false}}));
        console.debug("[ha_network_center] Opened a router integration page");
      },
    });
    // The panel gives the quality report its own tab; the tabbed card keeps it here.
    if (!this.manage && !this.navigateTo) {
      this.networkQuality.update(this.locale,nodes,inspect,this.snapshot?.thresholds);
      this.list.append(this.networkQuality.element);
    }
    keepPlaces();
    hold();
    return;
  }
  if (this.view === "infrastructure") {
    this.networkInfrastructure.draw(this.list, nodes, this.locale, {
      inspect: id => void this.selectNode(id),
      link: node => this.linkLabel(node),
      selected: this.selection,
      // The address plan belongs to the Infrastructure tab of the panel; the Lovelace card stays the backbone table.
      ...(this.hasAttribute("data-embedded") ? {
        plans: this.snapshot?.address_plans ?? null,
        planHandlers: {
          inspect: (id: string) => void this.selectNode(id),
          source: (key: string) => providerTitle(this.current, key),
          openRanges: (id: string) => this.openRanges(id),
          declareReserved: (ids: string[]) => this.declareReserved(ids, "reserved"),
          acknowledgeFixed: (ids: string[]) => void this.acknowledgeFixed(ids),
        },
        weakPoints: () => this.readImpact<WeakPoints>(),
        inspectImpact: (id: string) => this.inspectImpact(id),
      } : {}),
    });
    keepPlaces();
    return;
  }
  if (this.view === "explorer") {
    this.explorer.selected = this.selection;
    this.explorer.pathHost = this.explorerPathHost;
    this.explorer.draw(this.list, nodes, this.config, this.locale,
      node => this.linkLabel(node), id => void this.selectNode(id),
      () => { this.clearDetails(); this.render(); });
    return;
  }
  if (this.view === "network_map") {
    const displayed = this.withInternet(visible ? nodes.filter(node => visible.has(node.node_id)) : nodes);
    this.networkMap.selected = this.selection;
    if (displayed.length) this.networkMap.draw(this.list, displayed, this.list.clientWidth || this.diagramHostWidth,
      JSON.stringify([query,statusFilter,linkFilter,this.config.root,this.config.family]), this.config, (target,node)=>this.appendBand(target,node), this.locale, id => void this.selectNode(id), (id,target) => this.openPlacement(id,target), () => this.render(),
      this.drawingPlaces(), ids => this.openWaitingPlacement(ids));
    else this.leaveDrawingEmpty();
    this.renderDrawingNotice(displayed);
    return;
  }
  if (this.view === "network_graph") {
    const displayed = this.withInternet(visible ? nodes.filter(node => visible.has(node.node_id)) : nodes, this.config.root);
    this.networkGraph.selected = this.selection;
    if (displayed.length) this.networkGraph.draw(this.list, displayed, lit ? new Set(displayed.filter(named).map(node => node.node_id)) : null, lit,
      this.config, this.locale, {inspect: id => void this.selectNode(id), medium: node => this.linkMedium(node)}, this.drawingPlaces());
    else this.leaveDrawingEmpty();
    this.renderDrawingNotice(displayed);
    return;
  }
  if (isPanelPage(this.view)) return;
  if (this.view === "conflicts") {
    this.list.replaceChildren(...this.securityFindingRows(id => void this.selectNode(id)));
    // A finding just reviewed keeps the focus on its button through the redraw.
    if (this.findingFocus) {
      this.list.querySelector<HTMLButtonElement>('[data-review="' + this.findingFocus + '"]')?.focus();
      this.findingFocus = undefined;
    }
    for (const node of nodes) {
      for (const issue of node.wifi_issues ?? []) {
        const button = document.createElement("button");
        button.className = "source-row";
        button.dataset.liveNode = node.node_id;
        const labels: Record<string,string> = this.messages.wifi_issue;
        button.textContent = node.name + " · " + (labels[issue] ?? issue);
        button.onclick = () => void this.selectNode(node.node_id);
        this.list.append(button);
      }
    }
    if (!this.list.childElementCount) this.list.textContent = this.messages.no_conflicts;
    return;
  }

  if (this.view === "diagram") {
    const displayed = visible ? nodes.filter((node) => visible.has(node.node_id)) : nodes;
    if (showDiagram) this.renderDiagram(statuses, displayed, query, matching);
    else {
      this.diagramKey = "";
      this.leaveDrawingEmpty();
    }
    this.renderDrawingNotice(displayed);
    return;
  }

  if (this.view === "incidents") {
    this.renderIncidentList(this.snapshot, nodes);
    return;
  }
  if (this.view === "wifi") {
    this.renderWifiList(this.snapshot, statuses, nodes, matching);
    holdWifi?.();
    return;
  }
  this.renderTreeList(this.snapshot, statuses, query, nodes, matching, visible);
}
