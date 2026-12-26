// Panel construction: filters, navigation, schematic, inspector, header and workspace.
// Each step adds its part of the shadow DOM in the order the constructor calls them.

interface LanTopologyView {
  buildFilters: typeof lanTopologyBuildFilters;
  buildNavigation: typeof lanTopologyBuildNavigation;
  buildDiagram: typeof lanTopologyBuildDiagram;
  buildInspector: typeof lanTopologyBuildInspector;
  buildHeader: typeof lanTopologyBuildHeader;
  buildWorkspace: typeof lanTopologyBuildWorkspace;
}

LanTopologyView.prototype.buildFilters = lanTopologyBuildFilters;
LanTopologyView.prototype.buildNavigation = lanTopologyBuildNavigation;
LanTopologyView.prototype.buildDiagram = lanTopologyBuildDiagram;
LanTopologyView.prototype.buildInspector = lanTopologyBuildInspector;
LanTopologyView.prototype.buildHeader = lanTopologyBuildHeader;
LanTopologyView.prototype.buildWorkspace = lanTopologyBuildWorkspace;

function lanTopologyBuildFilters(this: LanTopologyView) : void {
  this.search.type = "search";
  this.search.addEventListener("input", () => this.render());
  this.deviceControls.className = "device-controls";
  for (const [control, values] of [
    [this.statusFilter, ["online", "offline", "unreachable", "powered_off", "sleeping", "maintenance", "away", "unknown"]],
    [this.linkFilter, ["wired", "wifi", "mesh", "unknown"]],
  ] as const) {
    control.add(new Option("", ""));
    for (const value of values) control.add(new Option("", value));
    control.addEventListener("change", () => {
      console.debug("[ha_network_center] Updated device filters", this.statusFilter.value, this.linkFilter.value);
      this.render();
    });
  }
  this.statusFilter.className = this.linkFilter.className = "filter-source";
  this.filterChips.className = "filter-chips";
  this.deviceControls.append(this.search, this.statusFilter, this.linkFilter, this.filterChips);
  this.list.setAttribute("aria-live", "polite");
}

function lanTopologyBuildNavigation(this: LanTopologyView) : HTMLElement {
  const nav = document.createElement("nav");
  // A tab bar wider than its space fades on the side where more tabs wait.
  nav.addEventListener("scroll", () => this.markTabOverflow(nav), {passive: true});
  this.topologyButton.type = "button";
  this.incidentsButton.type = "button";
  this.topologyButton.addEventListener("click", () => {
    this.navigation.go("topology");
    this.render();
  });
  this.incidentsButton.addEventListener("click", () => {
    this.navigation.go("incidents");
    if (this.incidentPaging.state === "resolved") void this.loadIncidentHistory();
    else this.render();
  });
  for (const value of ["", "normal", "critical"]) this.incidentSeverity.add(new Option("", value));
  const updateIncidentFilters = () => {
    this.incidentPaging.offset = 0;
    if (this.incidentPaging.state === "resolved") void this.loadIncidentHistory();
    else {
      this.incidentPaging.request++;
      this.render();
    }
  };
  for (const [state, button] of [["active", this.activeIncidents], ["resolved", this.resolvedIncidents]] as const) {
    button.type = "button";
    // Drawn like the severity chips beside them, so one control style serves the filters.
    button.className = "filter-chip";
    button.dataset.incidentState = state;
    button.addEventListener("click", () => {
      if (this.incidentPaging.state === state) return;
      this.incidentPaging.state = state;
      updateIncidentFilters();
    });
  }
  this.incidentSeverity.addEventListener("change", updateIncidentFilters);
  this.incidentPrevious.type = this.incidentNext.type = this.incidentRefresh.type = "button";
  this.incidentPrevious.addEventListener("click", () => {
    this.incidentPaging.offset = Math.max(0, this.incidentPaging.offset - LanTopologyView.incidentPageSize);
    void this.loadIncidentHistory();
  });
  this.incidentNext.addEventListener("click", () => {
    this.incidentPaging.offset += LanTopologyView.incidentPageSize;
    void this.loadIncidentHistory();
  });
  this.incidentRefresh.addEventListener("click", () => {
    this.incidentPaging.offset = 0;
    void this.loadIncidentHistory();
  });
  this.incidentControls.className = "incident-controls";
  this.incidentSeverity.className = "filter-source";
  this.incidentChips.className = "filter-chip-group incident-chips";
  this.incidentChips.setAttribute("role", "group");
  this.incidentStates.className = "filter-chip-group";
  this.incidentStates.setAttribute("role", "group");
  this.incidentStateCaption.className = "filter-group-label";
  this.incidentStateCaption.setAttribute("aria-hidden", "true");
  this.incidentStates.append(this.incidentStateCaption, this.activeIncidents, this.resolvedIncidents);
  this.incidentControls.append(this.incidentStates, this.incidentSeverity, this.incidentChips,
    this.incidentPrevious, this.incidentNext, this.incidentRefresh);
  this.diagramButton.type = "button";
  this.diagramButton.addEventListener("click", () => {
    this.navigation.go("diagram");
    this.render();
  });
  if (this.manage) {

    const openView = (view: TopologyView) => {
      if (this.view === view) return;
      this.clearDetails();
      this.navigation.go(view);
      this.render();
      console.debug("[ha_network_center] Opened panel navigation card", view);
    };
    this.openPanelView = openView;
    for (const {view} of this.navigationCards) {
      // Secondary views of a group are reached through the view switch, not the tab bar.
      if (view === "conflicts" || view === "explorer" || view === "network_map" || view === "network_graph" || view === "diagram") continue;
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.view = view;
      button.onclick = () => openView(this.navigation.tabTarget(view));
      this.navigationButtons.set(view,button);
      nav.append(button);
    }
    this.viewSwitch.className = "view-switch";
    this.viewSwitch.setAttribute("role", "group");
    this.viewSwitch.hidden = true;
    this.subviewBar.className = "subview-bar";
    this.subviewBar.hidden = true;
    this.subviewPath.className = "subview-path";
    this.subviewTools.className = "subview-tools";
    this.subviewBar.append(this.viewSwitch, this.subviewPath, this.subviewTools);
    for (const members of Object.values(panelViewGroups)) {
      for (const [view] of members) {
        const button = document.createElement("button");
        button.type = "button";
        button.dataset.viewMode = view;
        button.onclick = () => openView(view);
        this.viewModeButtons.set(view, button);
        this.viewSwitch.append(button);
      }
    }
  }
  else nav.append(this.homeButton, this.infrastructureButton, this.topologyButton, this.diagramButton, this.wifiButton, this.incidentsButton);
  this.homeButton.type = "button";
  this.homeButton.addEventListener("click", () => {
    this.navigation.go("overview");
    this.render();
  });
  this.infrastructureButton.type = "button";
  this.infrastructureButton.addEventListener("click", () => {
    this.navigation.go("infrastructure");
    this.render();
  });
  this.wifiButton.type = "button";
  this.wifiButton.addEventListener("click", () => {
    this.navigation.go("wifi");
    this.render();
  });

  if (this.manage) {
    this.conflictSection.className = "inventory-conflicts";
    this.conflictSection.append(this.conflictSummary);
    // The inconsistencies show only once their category is chosen, so that Inventory names them
    // once, among its categories, and not again as a closed section under the list.
    this.conflictSection.hidden = true;
    this.conflictSection.ontoggle = () => {
      this.conflictSection.hidden = !this.conflictSection.open;
      // Folded by hand, the review gives its place back to the list.
      if (!this.conflictSection.open) this.networkInventory.leaveInconsistencies();
      if (this.view !== "inventory" && this.view !== "conflicts") return;
      console.debug("[ha_network_center] Network inconsistencies disclosure", this.conflictSection.open);
      this.render();
    };
    this.adminButton.type = "button";
    this.adminButton.dataset.view = "administration";
    this.adminButton.onclick = () => this.openAdministration();
    this.configButton.type = "button";
    this.configButton.dataset.view = "configuration";
    this.configButton.onclick = () => this.openConfiguration();
    this.journalButton.type = "button";
    this.journalButton.dataset.view = "journal";
    this.journalButton.onclick = () => this.openJournal();
    this.qualityButton.type = this.inventoryTab.type = "button";
    this.qualityButton.dataset.view = "quality";
    this.qualityButton.onclick = () => this.openQuality();
    this.inventoryTab.dataset.view = "inventory";
    this.inventoryTab.onclick = () => this.openInventory();
    // Tab order: overview, infrastructure, network, Wi-Fi, quality, incidents, journal, inventory, administration, configuration.
    nav.insertBefore(this.qualityButton, this.navigationButtons.get("incidents") ?? null);
    nav.append(this.journalButton, this.inventoryTab, this.adminButton, this.configButton);
    this.deviceMaintenance.type = "button";
    this.deviceMaintenance.onclick = () => { if (selectsEquipment(this.selection)) this.quickMaintenance(this.selection); };
    this.deviceSwitchedOff.type = "button";
    this.deviceSwitchedOff.hidden = true;
    this.deviceSwitchedOff.onclick = () => { if (this.selection) void this.setSwitchedOff(this.selection, false); };
  }
  return nav;
}

function lanTopologyBuildDiagram(this: LanTopologyView) : void {
  this.diagramViewport.className = "diagram-viewport";
  this.diagramViewport.tabIndex = 0;
  this.diagramFrame.className = "diagram-frame";
  this.diagramSurface.className = "diagram-surface";
  this.diagramTools.className = "diagram-tools";
  this.diagramLess.type = this.diagramMore.type = this.diagramReset.type = "button";
  this.diagramLess.textContent = "−";
  this.diagramMore.textContent = "+";
  bindGraphGestures(this.diagramViewport,this.diagramSurface,() => this.diagramRows ? this.zoom : this.diagramScaleNow, (scale, settled) => this.setZoom(scale, settled),.1,2);
  // The narrow row layout keeps its own width fit, so its zoom stays relative to it.
  this.diagramLess.addEventListener("click", () => this.setZoom((this.diagramRows ? this.zoom : this.diagramScaleNow) - 0.25));
  this.diagramMore.addEventListener("click", () => this.setZoom((this.diagramRows ? this.zoom : this.diagramScaleNow) + 0.25));
  this.diagramReset.addEventListener("click", () => {
    this.diagramFocusKey = "";
    this.diagramFit = true;
    // The phone row layout scales by its zoom alone: fitting it means its natural size again.
    this.zoom = 1;
    console.debug("[ha_network_center] Diagram fitted to its stage");
    this.render();
  });
  for (const mode of ["name", "ip", "hidden"]) this.diagramLabels.add(new Option("", mode));
  this.diagramLabels.addEventListener("change", () => {
    console.debug("[ha_network_center] Diagram labels changed", this.diagramLabels.value);
    this.render();
  });
  this.diagramPath.type = "button";
  this.diagramPath.addEventListener("click", () => {
    this.showObserverPath = !this.showObserverPath;
    console.debug("[ha_network_center] Observer path display changed", this.showObserverPath);
    this.render();
  });
  this.diagramPathStatus.setAttribute("role", "status");
  // The path to the selection, the folding of the groups and the zoom share one row above
  // the schematic, as in the constellation; the other settings live in the tools.
  this.diagramZoom.className = "diagram-zoom";
  this.diagramZoom.append(this.diagramLess, this.diagramReset, this.diagramMore);
  this.diagramBar.className = "diagram-bar";
  this.diagramFoldAll.type = "button";
  this.diagramFoldAll.className = "diagram-fold-all";
  this.diagramFoldAll.hidden = true;
  this.diagramTools.append(this.diagramScale, this.diagramLabels, this.diagramPath, this.diagramPathStatus);
  this.diagramFrame.append(this.diagramSurface);
  this.diagramViewport.append(this.diagramFrame);
}

function lanTopologyBuildInspector(this: LanTopologyView) : void {
  this.list.className = "scroll-list" + (this.view === "explorer" ? " explorer" : "");
  this.detailContent.className = "inspector-body";
  this.detailRegion.className = "inspector";
  this.detailDialog.className = "detail-dialog";
  this.detailDialog.setAttribute("aria-labelledby","lan-node-details");
  this.detailDialog.addEventListener("cancel", event => {
    event.preventDefault();
    this.detailClose.click();
  });
  this.detailTitle.id = "lan-node-details";
  this.detailTitle.tabIndex = -1;
  this.detailRegion.setAttribute("aria-labelledby", this.detailTitle.id);
  this.detailClose.type = "button";
  this.detailClose.addEventListener("click", () => {
    const selected = this.selection;
    this.clearDetails();
    if (this.config.remember_navigation === false) {
      this.explorer = new NetworkExplorer();
      this.networkMap = new NetworkMap();
      this.networkGraph.disconnect();
      this.networkGraph = new NetworkGraph();
      this.diagramRoot = this.config.root;
      this.diagramBranch = undefined;
      this.mobileDiagramExpanded.clear();
      this.diagramCollapsed.clear();
      this.diagramUnfolded.clear();
      this.diagramUnfoldAll = false;
    }
    this.render();
    const incidentFocus = this.fixedView ? (this.incidentPaging.state === "active" ? this.activeIncidents : this.resolvedIncidents) : this.incidentsButton;
    // The first command in sight that opens it: the overview names a source in its drawing and in what
    // needs attention, and a device a failing source leaves without news is named in the detail of that source.
    const named = (id: string | undefined) => {
      const key = CSS.escape(id ?? "");
      return [...this.workspace.querySelectorAll<HTMLButtonElement>(
        `[data-tree-control="node:${key}"], [data-diagram-node="${key}"], [data-live-node="${key}"], [data-cause="${key}"]`)].find(item => item.getClientRects().length);
    };
    const trigger = this.view === "conflicts"
      ? this.list.querySelector<HTMLButtonElement>(`button[data-live-node="${CSS.escape(selected ?? "")}"]`)
      : named(selected) ?? (this.view === "overview" ? named(this.sourceOfSilence(selected)) : undefined);
    const target = trigger ?? (this.manage && this.view === "conflicts" ? this.conflictSummary : this.view === "incidents" ? incidentFocus : this.search);
    target.focus({preventScroll:true});
    if (this.config.remember_navigation === false) this.list.scrollTop = this.diagramViewport.scrollTop = 0;
    else if (this.view === "explorer") this.explorer.restorePosition(this.list);
    // A record that stood in the place of the tracking window gives it back, or closes it too.
    if (this.recordWindow) {
      const closed = this.recordClosed, back = this.recordGoingBack;
      this.recordClosed = undefined;
      this.recordGoingBack = false;
      closed?.(back);
    }
  });
  const header = document.createElement("header");
  header.className = "inspector-heading";
  this.detailIdentity.className = "inspector-icon";
  this.detailBadges.className = "inspector-badges";
  this.detailClose.className = "inspector-close";
  this.detailClose.textContent = "×";
  header.append(this.detailIdentity, this.detailTitle, this.detailClose, this.detailBadges);
  // Shown once a device that can be moved is selected.
  this.moveButton.hidden = true;
  this.moveButton.type = "button";
  // In the panel the record opens the same attachment dialog as the equipment table; a
  // card that allows attachment changes keeps its own placement dialog.
  this.moveButton.onclick = () => {
    if (!selectsEquipment(this.selection)) return;
    if (this.attachSelection) this.attachSelection(this.selection); else this.openPlacement(this.selection);
  };
  this.viewLinks.className = "inspector-views";
  this.editEquipment.onclick = () => {
    if (selectsEquipment(this.selection)) this.openNativeOptions(this.selection,this.detailTitle.textContent || this.messages.discovery.edit);
  };
  this.editEquipment.className = "primary-action";
  this.detailExtras.className = "inspector-extras";
  this.detailExtras.hidden = true;
  this.detailExtras.append(this.viewLinks);
  if (this.manage || this.fixedView === "network_map") this.detailExtras.append(this.moveButton);
  this.moreButton.type = "button";
  this.moreButton.className = "secondary-action inspector-more";
  this.moreButton.setAttribute("aria-haspopup", "dialog");
  this.moreButton.onclick = () => this.openRecordMenu();
  this.deviceMaintenance.className = "secondary-action record-maintenance";
  this.deviceMaintenance.setAttribute("aria-haspopup", "dialog");
  this.detailActions.append(this.detailExtras, this.moreButton, this.editEquipment);
  this.detailActions.className = "inspector-actions";
  this.diagnosticFold.className = "diagnostic-fold";
  this.diagnosticFold.append(this.diagnosticLabel, this.diagnosticRows);
  this.recordTabs.className = "record-tabs";
  this.recordTabs.setAttribute("role", "tablist");
  // Asked from the tracking window, the record stands in its place: the way back to it comes first.
  this.detailBack.type = "button";
  this.detailBack.className = "record-back";
  this.detailBack.hidden = true;
  this.detailBack.addEventListener("click", () => {
    this.recordGoingBack = true;
    this.detailClose.click();
  });
  this.recordPath.className = "record-path";
  this.detailRegion.append(this.detailBack, header, this.recordPath, this.recordTabs, this.detailContent, this.detailActions);
}

function lanTopologyBuildHeader(this: LanTopologyView, root: ShadowRoot, style: HTMLStyleElement, heading: HTMLHeadingElement, nav: HTMLElement) : void {
  this.cardHeader.className = "card-header";
  const title = document.createElement("div");
  title.className = "card-title";
  this.cardSignal.className = "card-signal";
  this.cardSignal.setAttribute("aria-hidden", "true");
  const networkIcon = document.createElement("ha-icon");
  networkIcon.setAttribute("icon", "mdi:lan");
  this.cardSignal.append(networkIcon);
  const titleText = document.createElement("div");
  titleText.className = "card-title-text";
  this.headerSummary.className = "card-summary";
  titleText.append(heading, this.headerSummary);
  title.append(this.cardSignal, titleText);
  this.cardHeader.append(title, headerIllustration(), this.overview);
  root.append(style, this.cardHeader);
  if (!this.fixedView) root.append(nav);
  if (this.manage) {
    this.notices.className = "panel-notices";
    this.notices.hidden = true;
    root.append(this.notices, this.subviewBar);
  }
}

function lanTopologyBuildWorkspace(this: LanTopologyView, root: ShadowRoot) : void {
  const workspace = this.workspace;
  workspace.className = this.manage ? "panel-workspace" : "workspace";
  const content = document.createElement("div");
  content.className = "view-content";
  this.fullView.className = "full-view";
  this.fullView.hidden = true;
  this.fullView.type = "button";
  // The constellation is drawn again around its tools: the key gives the button its focus back.
  this.fullView.dataset.mapKey = "full";
  this.fullView.onclick = () => void this.fullScreen.toggle();
  content.append(this.fullView);
  if (this.fixedView === "network_map" || this.fixedView === "diagram") {
    this.viewSettings.className = "view-settings";
    const settings = document.createElement("div");
    settings.className = "fold-menu-body";
    settings.append(this.deviceControls,this.diagramTools);
    this.viewSettings.append(this.viewSettingsLabel,settings);
    bindFoldAsMenu(this.viewSettings, () => this.drawingOutside);
    content.append(this.viewSettings);
  } else content.append(this.deviceControls,this.diagramTools);
  // The map has its own legend to show and hide: only the search stands above it.
  this.deviceControls.toggleAttribute("data-search-only", this.fixedView === "network_graph");
  // On a wide panel the record opens over a drawing, which keeps the whole width (see the styles).
  workspace.toggleAttribute("data-drawing", drawingViews.has(this.fixedView ?? ""));
  this.drawingTools.className = "drawing-tools";
  this.drawingNotice.className = "drawing-notices";
  this.drawingControls.className = "drawing-controls";
  this.diagramTrail.className = "selection-path";
  this.diagramTrail.setAttribute("role","navigation");
  this.diagramStage.className = "diagram-stage";
  this.diagramLegend.className = "constellation-legend diagram-legend";
  this.diagramBar.append(this.diagramTrail, this.diagramFoldAll, this.diagramZoom);
  this.diagramStage.append(this.diagramBar, this.diagramViewport, this.diagramLegend);
  this.diagramEdges = bindStageEdges(this.diagramStage, this.diagramViewport, this.diagramFrame);
  content.append(this.diagramStage,this.detached,this.incidentControls,this.list);
  workspace.append(content, this.detailRegion);
  root.append(workspace, this.detailDialog, this.panelOptions.dialog);
}
