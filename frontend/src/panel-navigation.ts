// Panel navigation: the address bar view, the tab bar and the pages it opens.

interface LanTopologyView {
  addressView: typeof lanTopologyAddressView;
  syncPanelAddress: typeof lanTopologySyncPanelAddress;
  openNativeOptions: typeof lanTopologyOpenNativeOptions;
  openQuality: typeof lanTopologyOpenQuality;
  openInventory: typeof lanTopologyOpenInventory;
  openJournal: typeof lanTopologyOpenJournal;
  wireEmbeddedView: typeof lanTopologyWireEmbeddedView;
  showRecord: typeof lanTopologyShowRecord;
  showDiscoveryWindow: typeof lanTopologyShowDiscoveryWindow;
  showSourcesWindow: typeof lanTopologyShowSourcesWindow;
  showInconsistenciesWindow: typeof lanTopologyShowInconsistenciesWindow;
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
LanTopologyView.prototype.wireEmbeddedView = lanTopologyWireEmbeddedView;
LanTopologyView.prototype.showRecord = lanTopologyShowRecord;
LanTopologyView.prototype.showDiscoveryWindow = lanTopologyShowDiscoveryWindow;
LanTopologyView.prototype.showSourcesWindow = lanTopologyShowSourcesWindow;
LanTopologyView.prototype.showInconsistenciesWindow = lanTopologyShowInconsistenciesWindow;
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
  // A selection is shared by the views of one tab, List, Explorer, Schematic and Constellation:
  // leaving a tab closes its record, and another tab never opens one by itself.
  let carried: string | undefined;
  for (const [view,card] of this.embeddedCards) {
    if (view !== this.view && !card.hidden) {
      if (activeGroup && panelViewGroup(view) === activeGroup) carried = card.selection;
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
      if (embedded.view === "explorer") card.explorerPathHost = this.subviewPath;
      this.wireEmbeddedView(card);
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
  this.optionsLink.title = this.messages.opens_in_home_assistant;
  this.sourceSearch.placeholder = this.messages.panel_tasks.filter_list;
  this.sourceSearch.setAttribute("aria-label",this.messages.panel_tasks.filter_list);
  this.deviceMaintenance.textContent = this.messages.maintenance + "…";
  this.deviceMaintenance.disabled = this.busy;
  this.workspace.hidden = (admin || inventory || quality || settings || this.view === "journal") && !!this.snapshot;
  this.administration.hidden = !admin || !this.snapshot;
  this.inventoryPage.hidden = !inventory || !this.snapshot;
  this.qualityPage.hidden = !quality || !this.snapshot;
  if (inventory && !this.networkInventory.element.open) this.networkInventory.element.open = true;
  if (quality && this.snapshot) {
    // A device chosen in the report opens in the explorer of the Network tab.
    // The equipment compared in the report opens its record over the report.
    this.networkQuality.update(this.locale, this.snapshot.nodes, id => { this.showRecord(id); }, this.snapshot.thresholds);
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
  // The list is drawn before the section: it reads the published values, not the ones the section last showed.
  if (section === "thresholds") return this.thresholdSettings.summary(this.snapshot?.thresholds);
  if (section === "discovery") return state(this.discoverySettings.element);
  if (section === "sources") return this.sourcesSummary();
  const display = this.snapshot?.display;
  return [display?.appearance === "home_assistant" ? s.colours_theme : s.colours_integration,
    display?.animations === false ? this.messages.config_summary.animations_off : this.messages.config_summary.animations_on].join(" · ");
}

// What the panel gives each view it embeds: the actions of a record open the panel's own
// windows, over the view in use.
function lanTopologyWireEmbeddedView(this: LanTopologyView, card: LanTopologyView) {
  card.editEquipment.before(card.deviceMaintenance);
  // Maintenance opens its choice of durations over the card; the toast lands on the panel.
  card.deviceMaintenance.onclick = () => {
    if (card.selection && card.selection !== "wan") this.quickMaintenance(card.selection);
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
        card.shadowRoot?.querySelector<HTMLElement>(".record-tracking-open")?.focus({preventScroll: true}));
    },
  };
  card.setAttribute("data-embedded","");
  // A record of the Network tab can be shown in another of its views: the selection goes with it.
  card.navigateTo = (view, nodeId) => {
    if (nodeId) card.selectionState.carry(nodeId);
    this.openPanelView?.(view);
  };
}

/**
 * Shows the record of an equipment as a window over the page in view: the Quality, Journal,
 * Inventory and Administration tabs have no details column, and a click never leaves a tab.
 * The window is the record of the other views, with its tabs and its actions. `fromTracking`
 * says it was asked from the tracking window, which stays open under it.
 */
function lanTopologyShowRecord(this: LanTopologyView, nodeId: string, fromTracking = false) {
  if (!this.current || !this.snapshot?.nodes.some(node => node.node_id === nodeId)) return false;
  let host = this.recordHost;
  if (!host) {
    host = document.createElement("network-center-tree-card") as LanTopologyView;
    host.recordWindow = true;
    this.wireEmbeddedView(host);
    host.setAttribute("data-record-window", "");
    host.setConfig({show_header:false,editable:true});
    host.hass = this.current;
    this.shadowRoot!.append(host);
    this.recordHost = host;
  }
  host.recordFromTracking = fromTracking;
  host.recordGoingBack = false;
  // From the tracking window: back to it, or closed with it, as one window.
  host.recordClosed = fromTracking ? back => this.networkInventory.stepBack(!back) : undefined;
  const arrow = document.createElement("span");
  arrow.setAttribute("aria-hidden", "true");
  arrow.textContent = "← ";
  host.detailBack.replaceChildren(arrow, this.messages.record_tabs.tracking);
  host.detailBack.hidden = !fromTracking;
  console.debug("[ha_network_center] Record shown as a window over a page");
  host.adoptSelection(nodeId);
  return true;
}

// Settings a tab needs are shown over it, in a window: a click never leaves the tab in view.
// The window is removed when it closes, so each one opens in the language of the moment.
function settingsWindowShell(view: LanTopologyView, title: string, subtitle: string, icon: string, closed?: () => void) {
  const shell = new DialogShell("settings-window", view.messages.record.close);
  shell.setHeader({icon, title, subtitle});
  shell.setActions([{label: view.messages.record.close, kind: "primary", onClick: () => shell.requestClose()}]);
  shell.onClosed = () => {
    closed?.();
    if (view.settingsWindow === shell) view.settingsWindow = undefined;
    shell.dialog.remove();
  };
  view.settingsWindow = shell;
  return shell;
}

/** The discovery settings over the inventory: the discovery switches, the recipients and the scope. */
function lanTopologyShowDiscoveryWindow(this: LanTopologyView) {
  const shell = settingsWindowShell(this, this.messages.discovery.title, "", "mdi:radar", () => {
    this.windowControls = undefined;
    this.discoveryWindowSettings = undefined;
  });
  // Its switches and recipients are saved as they change: the window says so under its title.
  shell.setSaveMode("now", this.messages.settings.save_now);
  const switches = document.createElement("div");
  switches.className = "network-switches";
  this.windowControls = new Map();
  for (const key of ["automatic_discovery", "discovery_notifications", "discovery_events"] as const) {
    const row = networkControlRow(key, input => void this.setNetworkControl(key, input));
    this.windowControls.set(key, row);
    switches.append(row.label);
  }
  this.discoveryWindowSettings = new DiscoverySettings(() => this.current);
  shell.body.replaceChildren(switches, this.discoveryWindowSettings.element);
  this.renderNetworkControls();
  this.discoveryWindowSettings.element.open = true;
  this.discoveryWindowSettings.expand();
  shell.show(this.shadowRoot!);
  shell.focusTitle();
  console.debug("[ha_network_center] Discovery settings shown as a window");
}

/** The network sources over Administration: the section of Configuration, shown here while the window is open. */
function lanTopologyShowSourcesWindow(this: LanTopologyView) {
  const section = this.sourcesSection, home = section.parentNode, after = section.nextSibling, hidden = section.hidden, open = section.open;
  const shell = settingsWindowShell(this, this.messages.discovery.sources, this.sourcesSummary(), "mdi:lan-connect", () => {
    // The section goes back where Configuration shows it, as it was.
    section.hidden = hidden;
    section.open = open;
    home?.insertBefore(section, after);
  });
  section.hidden = false;
  section.open = true;
  shell.setSaveMode("now", this.messages.settings.save_now);
  shell.body.replaceChildren(section);
  this.renderNetworkControls();
  shell.show(this.shadowRoot!);
  shell.focusTitle();
  console.debug("[ha_network_center] Network sources shown as a window");
}

/** The declarations the router contradicts over Administration: each opens its record over this window. */
function lanTopologyShowInconsistenciesWindow(this: LanTopologyView) {
  const m = this.messages, labels: Record<string, string> = m.wifi_issue, hints: Record<string, string> = m.wifi_issue_hints;
  const shell = settingsWindowShell(this, m.workflow.inconsistencies, m.card_descriptions.conflicts, "mdi:alert-circle-outline");
  const list = document.createElement("div");
  list.className = "nc-issue-list";
  for (const node of this.snapshot?.nodes ?? []) {
    for (const issue of node.wifi_issues ?? []) {
      const row = document.createElement("button");
      row.type = "button";
      row.className = "nc-issue-row";
      const name = document.createElement("strong");
      name.textContent = node.name;
      const what = document.createElement("span");
      what.textContent = labels[issue] ?? issue;
      row.append(name, what);
      if (hints[issue]) row.append(Object.assign(document.createElement("small"), {textContent: hints[issue]}));
      row.onclick = () => { this.showRecord(node.node_id); };
      list.append(row);
    }
  }
  if (!list.childElementCount) list.textContent = m.no_conflicts;
  shell.body.replaceChildren(list);
  shell.show(this.shadowRoot!);
  shell.focusTitle();
  console.debug("[ha_network_center] Inconsistencies shown as a window: count=%d", list.childElementCount);
}
