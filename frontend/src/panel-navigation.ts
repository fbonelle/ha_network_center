// Panel navigation: the address bar view, the tab bar and the pages it opens.

interface LanTopologyView {
  addressView: typeof lanTopologyAddressView;
  syncPanelAddress: typeof lanTopologySyncPanelAddress;
  openNativeOptions: typeof lanTopologyOpenNativeOptions;
  openQuality: typeof lanTopologyOpenQuality;
  openInventory: typeof lanTopologyOpenInventory;
  openJournal: typeof lanTopologyOpenJournal;
  openConfiguration: typeof lanTopologyOpenConfiguration;
  openAdministration: typeof lanTopologyOpenAdministration;
  markTabOverflow: typeof lanTopologyMarkTabOverflow;
  revealPanelTab: typeof lanTopologyRevealPanelTab;
  labelIncidentsTab: typeof lanTopologyLabelIncidentsTab;
  renderPanel: typeof lanTopologyRenderPanel;
  sourcesSummary: typeof lanTopologySourcesSummary;
  sourcesNeedAttention: typeof lanTopologySourcesNeedAttention;
  settingsSummary: typeof lanTopologySettingsSummary;
}

LanTopologyView.prototype.addressView = lanTopologyAddressView;
LanTopologyView.prototype.syncPanelAddress = lanTopologySyncPanelAddress;
LanTopologyView.prototype.openNativeOptions = lanTopologyOpenNativeOptions;
LanTopologyView.prototype.openQuality = lanTopologyOpenQuality;
LanTopologyView.prototype.openInventory = lanTopologyOpenInventory;
LanTopologyView.prototype.openJournal = lanTopologyOpenJournal;
LanTopologyView.prototype.openConfiguration = lanTopologyOpenConfiguration;
LanTopologyView.prototype.openAdministration = lanTopologyOpenAdministration;
LanTopologyView.prototype.markTabOverflow = lanTopologyMarkTabOverflow;
LanTopologyView.prototype.revealPanelTab = lanTopologyRevealPanelTab;
LanTopologyView.prototype.labelIncidentsTab = lanTopologyLabelIncidentsTab;
LanTopologyView.prototype.renderPanel = lanTopologyRenderPanel;
LanTopologyView.prototype.sourcesSummary = lanTopologySourcesSummary;
LanTopologyView.prototype.sourcesNeedAttention = lanTopologySourcesNeedAttention;
LanTopologyView.prototype.settingsSummary = lanTopologySettingsSummary;

// The view named by the panel address, when it is one the panel can open.
function lanTopologyAddressView(this: LanTopologyView) : TopologyView | PanelPage | undefined {
  const view = new URLSearchParams(location.search).get("view");
  return isPanelPage(view) || this.navigationCards.some(card => card.view === view)
    ? view as TopologyView | PanelPage : undefined;
}

// Writes the open view into the panel address: each change of view becomes a browser
// history step, so Back and Forward move between views instead of leaving the panel.
function lanTopologySyncPanelAddress(this: LanTopologyView) {
  if (!this.manage || !this.isConnected || this.view === this.panelAddressView) return;
  const url = new URL(location.href);
  // A bookmark or a link naming a view the panel does not have opens the default view,
  // and says so rather than changing the page silently.
  const named = url.searchParams.get("view");
  if (this.panelAddressView === undefined && named && named !== this.view && !this.addressView()) {
    console.warn("[ha_network_center] Unknown panel view in the address: default view opened");
    this.addressNoticePending = true;
  }
  url.searchParams.set("view", this.view);
  if (this.panelAddressView !== undefined) url.searchParams.delete("equipment");
  if (this.panelAddressView === undefined) history.replaceState(history.state, "", url);
  else history.pushState(history.state, "", url);
  this.panelAddressView = this.view;
}

function lanTopologyOpenNativeOptions(this: LanTopologyView, target: string, title: string) {
  if (this.current) void this.panelOptions.open(this.current,target,title,this.messages);
}

function lanTopologyOpenQuality(this: LanTopologyView) {
  this.clearDetails();
  this.view = "quality";
  this.render();
  console.debug("[ha_network_center] Opened network quality");
}

function lanTopologyOpenInventory(this: LanTopologyView) {
  this.clearDetails();
  this.view = "inventory";
  this.render();
  console.debug("[ha_network_center] Opened network inventory");
}

function lanTopologyOpenJournal(this: LanTopologyView) {
  this.clearDetails();
  this.view = "journal";
  this.render();
  console.debug("[ha_network_center] Opened network journal");
}

function lanTopologyOpenConfiguration(this: LanTopologyView) {
  this.clearDetails();
  this.view = "configuration";
  this.render();
  console.debug("[ha_network_center] Opened configuration");
}

function lanTopologyOpenAdministration(this: LanTopologyView, nodeId?: string) {
  if (nodeId) this.conflictSection.open = false;
  this.view = "administration";
  // A device given here opens Maintenance and switch-offs with that device chosen.
  if (nodeId && this.snapshot?.nodes.some(node => node.node_id === nodeId)) this.adminWorkshop.show("maintenance", nodeId);
  this.render();
  console.debug("[ha_network_center] Opened administration", nodeId ? "device" : "panel");
}

function lanTopologyMarkTabOverflow(this: LanTopologyView, nav: HTMLElement) {
  nav.toggleAttribute("data-more-start", nav.scrollLeft > 2);
  nav.toggleAttribute("data-more-end", nav.scrollLeft + nav.clientWidth < nav.scrollWidth - 2);
}

function lanTopologyRevealPanelTab(this: LanTopologyView) {
  const button = this.lastPanelTab, nav = button?.parentElement;
  if (nav) this.markTabOverflow(nav);
  if (!button || !nav || nav.scrollWidth <= nav.clientWidth) return;
  const tab = button.getBoundingClientRect(), bar = nav.getBoundingClientRect();
  if (tab.left < bar.left || tab.right > bar.right) nav.scrollLeft += tab.left - bar.left - (bar.width-tab.width)/2;
}

// Tabs name the active incidents: a pulsing red count while any is open.
function lanTopologyLabelIncidentsTab(this: LanTopologyView, button: HTMLButtonElement) {
  const active = this.snapshot?.incidents?.length ?? 0;
  button.replaceChildren(this.messages.incidents);
  button.toggleAttribute("data-alert", active > 0);
  if (!active) {
    button.removeAttribute("aria-label");
    return;
  }
  const badge = document.createElement("span");
  badge.className = "tab-alert";
  // Orange while every open incident is minor, red as soon as one is critical.
  badge.dataset.severity = this.snapshot?.incidents?.some(incident => incident.severity === "critical") ? "critical" : "minor";
  badge.setAttribute("aria-hidden", "true");
  badge.textContent = active.toLocaleString(this.locale.language);
  button.append(badge);
  const forms = this.messages.incidents_in_progress;
  const form = new Intl.PluralRules(this.locale.language).select(active) === "one" ? forms.one : forms.other;
  button.setAttribute("aria-label", `${this.messages.incidents} · ${this.format(form, {count: active.toLocaleString(this.locale.language)})}`);
}

function lanTopologyRenderPanel(this: LanTopologyView) {
  this.syncPanelAddress();
  // The notice waits for Home Assistant's language, known once the panel has its state.
  if (this.addressNoticePending && this.current) {
    this.addressNoticePending = false;
    this.showToast(this.messages.unknown_view);
  }
  // The header keeps the same content and height on every tab.
  const active = this.view === "journal" ? this.journalButton : this.view === "configuration" ? this.configButton :
    this.view === "quality" ? this.qualityButton : this.view === "inventory" || this.view === "conflicts" ? this.inventoryTab :
    this.view === "administration" ? this.adminButton : this.navigationButtons.get(panelViewGroup(this.view) ?? this.view);
  if (active && this.lastPanelTab !== active) {
    this.lastPanelTab = active;
    requestAnimationFrame(()=>this.revealPanelTab());
  }
  const embedded = this.navigationCards.find(item => item.view === this.view);
  const activeGroup = isPanelPage(this.view) ? undefined : panelViewGroup(this.view);
  for (const [view,button] of this.navigationButtons) {
    if (view === "incidents") this.labelIncidentsTab(button);
    else button.textContent = view === "topology" ? this.messages.network_title : topologyViewLabel(view,this.messages);
    button.setAttribute("aria-pressed", String(view === this.view || (!!activeGroup && view === activeGroup)));
  }
  // The switch only lists the views of the active tab.
  this.viewSwitch.setAttribute("aria-label", this.messages.network_title);
  for (const [group, members] of Object.entries(panelViewGroups) as [PanelViewGroup, typeof panelViewGroups[PanelViewGroup]][]) {
    for (const [view, label] of members) {
      const button = this.viewModeButtons.get(view)!;
      button.hidden = group !== activeGroup;
      button.textContent = this.messages.view_modes[label];
      button.setAttribute("aria-pressed", String(view === this.view));
    }
  }
  let carried: string | undefined;
  for (const [view,card] of this.embeddedCards) {
    if (view !== this.view && !card.hidden) {
      carried = card.selection;
      card.embeddedScroll = (view === "diagram" ? card.diagramViewport : card.list).scrollTop;
      card.hidden = true;
      card.clearDetails();
      card.positionInspector();
    }
  }
  // The bar changes the height left to the views: update it only once the scroll
  // positions of the views being hidden are saved.
  this.viewSwitch.hidden = this.subviewBar.hidden = !activeGroup;
  this.subviewPath.hidden = this.view !== "explorer";
  this.journalReturn.hidden=!(this.networkChanges.hasReturn && (this.view==="inventory" || this.view==="topology"));
  this.journalReturn.textContent="‹ "+this.messages.changes.tab;
  // Settings are reached from the Configuration tab only: no shortcut bar on the overview.
  this.operationShortcut.hidden = true;
  this.operationShortcut.textContent = this.messages.workflow.operation;
  this.journalButton.textContent = this.messages.changes.tab;
  this.journalButton.setAttribute("aria-pressed", String(this.view === "journal"));
  this.qualityButton.textContent = this.messages.tabs.quality;
  this.qualityButton.setAttribute("aria-pressed", String(this.view === "quality"));
  this.inventoryTab.textContent = this.messages.tabs.inventory;
  this.inventoryTab.setAttribute("aria-pressed", String(this.view === "inventory" || this.view === "conflicts"));
  this.changesArea.hidden = this.view !== "journal" || !this.snapshot;
  this.networkChanges.update(this.messages, !this.changesArea.hidden);
  this.conflictSummary.textContent = this.messages.conflicts + " (" + (this.snapshot?.nodes ?? []).reduce((n,node)=>n+(node.wifi_issues?.length ?? 0),0) + ")";
  if (embedded && this.current) {
    this.adminButton.textContent = this.messages.administration;
    this.configButton.textContent = this.messages.configuration;
    this.configButton.setAttribute("aria-pressed", "false");
    this.configuration.hidden = true;
    this.workspace.hidden = true;
    this.administration.hidden = this.qualityPage.hidden = true;
    // The inconsistencies view lives in the Inventory tab.
    this.inventoryPage.hidden = embedded.view !== "conflicts";
    if (this.inventoryPage.hidden) this.conflictSection.open = false;
    this.adminButton.setAttribute("aria-pressed","false");
    this.positionInspector();
    let card = this.embeddedCards.get(embedded.view);
    if (!card) {
      card = document.createElement(embedded.type) as LanTopologyView;
      const child = card;
      card.detailActions.append(card.deviceMaintenance);
      if (embedded.view === "explorer") card.explorerPathHost = this.subviewPath;
      // Maintenance opens its choice of durations over the card; the toast lands on the panel.
      card.deviceMaintenance.onclick = () => {
        if (child.selection && child.selection !== "wan") this.quickMaintenance(child.selection);
      };
      card.attachSelection = nodeId => this.adminWorkshop.attach([nodeId]);
      // The tracking and the reports of an equipment open in the window the inventory uses,
      // over this view; closing it gives the focus back to the record's button.
      card.trackingWindow = {
        facts: nodeId => {
          const row = this.networkInventory.rowOf(nodeId);
          return row && {entities: row.publish.length, reports: (row.reports ?? []).length};
        },
        open: nodeId => {
          // The window speaks the reader's language even when the Inventory tab was never shown.
          this.networkInventory.localize(this.messages);
          return this.networkInventory.openTracking(nodeId, () =>
            child.shadowRoot?.querySelector<HTMLElement>(".record-tracking-open")?.focus({preventScroll: true}));
        },
      };
      card.setAttribute("data-embedded","");
      card.navigateTo = (view, nodeId, placement) => {
        if (nodeId) child.selection = nodeId;
        this.carriedPlacement = placement;
        this.openPanelView?.(view);
      };
      card.setConfig({show_header:false,editable:true});
      card.hass = this.current;
      this.embeddedCards.set(embedded.view,card);
      (embedded.view === "conflicts" ? this.conflictSection : this.shadowRoot!).append(card);
      card.adoptSelection(carried);
    } else if (card.hidden) {
      card.hidden = false;
      card.render();
      (embedded.view === "diagram" ? card.diagramViewport : card.list).scrollTop = card.embeddedScroll;
      card.adoptSelection(carried);
    }
    if (this.carriedPlacement !== undefined) {
      card.placementFilter = this.carriedPlacement;
      this.carriedPlacement = undefined;
      card.render();
    }
    // The attachment action of the visible view sits at the end of the sub-view bar.
    this.subviewTools.replaceChildren(...(activeGroup ? [card.moveButton] : []));
    if (embedded.view !== "conflicts") return;
  }
  const conflictsOpen = this.view === "conflicts";
  const admin = this.view === "administration";
  const inventory = this.view === "inventory" || conflictsOpen;
  const quality = this.view === "quality";
  const settings = this.view === "configuration";
  this.adminButton.textContent = this.messages.administration;
  this.adminButton.setAttribute("aria-pressed", String(admin));
  this.configButton.textContent = this.messages.configuration;
  this.configButton.setAttribute("aria-pressed", String(settings));
  this.configuration.hidden = !settings || !this.snapshot;
  summarize(this.optionsTitle, this.messages.integration_options, this.messages.options_summary);
  this.optionsHint.textContent = this.messages.integration_options_hint;
  this.optionsLink.textContent = this.messages.open_integration_options;
  this.sourceSearch.placeholder = this.messages.panel_tasks.filter_list;
  this.sourceSearch.setAttribute("aria-label",this.messages.panel_tasks.filter_list);
  this.deviceMaintenance.textContent = this.messages.maintenance;
  this.deviceMaintenance.disabled = this.busy;
  this.workspace.hidden = (admin || inventory || quality || settings || this.view === "journal") && !!this.snapshot;
  this.administration.hidden = !admin || !this.snapshot;
  this.inventoryPage.hidden = !inventory || !this.snapshot;
  this.qualityPage.hidden = !quality || !this.snapshot;
  if (inventory && !this.networkInventory.element.open) this.networkInventory.element.open = true;
  if (quality && this.snapshot) {
    // A device chosen in the report opens in the explorer of the Network tab.
    this.networkQuality.update(this.locale, this.snapshot.nodes, id => {
      this.openPanelView?.("explorer");
      this.embeddedCards.get("explorer")?.adoptSelection(id);
    }, day => {
      // A period of the report opens its calendar day in the Journal tab.
      this.networkChanges.showDay(day);
      this.openJournal();
    });
    if (!this.networkQuality.element.open) this.networkQuality.element.open = true;
  }
  summarize(this.sourcesTitle, this.messages.discovery.sources, this.sourcesSummary(), this.sourcesNeedAttention());
  if (settings) this.alertRules.update(this.messages, this.locale.language);
  if (settings) this.settingsLayout.update();
  this.wanSettingsButton.textContent = this.messages.panel_tasks.wan;
  this.observerButton.textContent = this.messages.panel_tasks.observer;
  this.renderMaintenance();
  this.networkInventory.localize(this.messages);
  this.wifiInventory.localize(this.messages);
  this.yamlTransfer.update(this.messages, this.snapshot, this.locale.language,
    this.current?.locale?.time_zone === "local" ? undefined : this.current?.config?.time_zone || undefined);
}

// The network sources in one line: a router that does not say which access point serves its
// clients is named with the cause, otherwise nothing needs doing.
function lanTopologySourcesSummary(this: LanTopologyView): string {
  const names = new Map((this.snapshot?.nodes ?? []).map(node => [node.node_id, node.name]));
  const missing = this.snapshot?.access_point_detail_missing ?? [];
  if (!missing.length) return this.messages.admin_summary.sources_ok;
  return missing.map(item => this.format(item.cause === "collection_stopped"
    ? this.messages.admin_summary.sources_stopped : this.messages.admin_summary.sources_option_off,
  {router: names.get(item.router_id) ?? this.messages.unknown})).join(" ; ");
}

function lanTopologySourcesNeedAttention(this: LanTopologyView): boolean {
  return !!this.snapshot?.access_point_detail_missing?.length;
}

/** The one-line summary of a Configuration section, as its list shows it. */
function lanTopologySettingsSummary(this: LanTopologyView, section: SettingsSection) {
  const s = this.messages.settings;
  const state = (element: Element) => element.querySelector(".section-state")?.textContent ?? "";
  if (section === "operation") {
    const controls = this.snapshot?.network_controls;
    return [controls?.supervision_enabled === false ? s.summary_paused : s.summary_supervising,
      controls?.automatic_discovery ? s.summary_discovery_auto : s.summary_discovery_manual].join(" · ");
  }
  if (section === "supervision") return state(this.supervisionSettings.element);
  if (section === "discovery") return state(this.discoverySettings.element);
  if (section === "sources") return this.sourcesSummary();
  const display = this.snapshot?.display;
  return [display?.appearance === "home_assistant" ? s.colours_theme : s.colours_integration,
    display?.animations === false ? this.messages.config_summary.animations_off : this.messages.config_summary.animations_on].join(" · ");
}
