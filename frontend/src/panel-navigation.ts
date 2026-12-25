// Panel navigation: the address bar view, the tab bar and the pages it opens.

interface LanTopologyView {
  syncPanelAddress: typeof lanTopologySyncPanelAddress;
  openNativeOptions: typeof lanTopologyOpenNativeOptions;
  openQuality: typeof lanTopologyOpenQuality;
  openInventory: typeof lanTopologyOpenInventory;
  openJournal: typeof lanTopologyOpenJournal;
  wireEmbeddedView: typeof lanTopologyWireEmbeddedView;
  showRecord: typeof lanTopologyShowRecord;
  showDiscoveryWindow: typeof lanTopologyShowDiscoveryWindow;
  showSourcesWindow: typeof lanTopologyShowSourcesWindow;
  showAlertsWindow: typeof lanTopologyShowAlertsWindow;
  openHomeAssistantNotifications: typeof lanTopologyOpenHomeAssistantNotifications;
  showInconsistenciesWindow: typeof lanTopologyShowInconsistenciesWindow;
  securityFindingRows: typeof lanTopologySecurityFindingRows;
  openConfiguration: typeof lanTopologyOpenConfiguration;
  openAdministration: typeof lanTopologyOpenAdministration;
  markTabOverflow: typeof lanTopologyMarkTabOverflow;
  revealPanelTab: typeof lanTopologyRevealPanelTab;
  labelIncidentsTab: typeof lanTopologyLabelIncidentsTab;
  renderPanel: typeof lanTopologyRenderPanel;
  renderNotices: typeof lanTopologyRenderNotices;
  sourcesSummary: typeof lanTopologySourcesSummary;
  sourcesNeedAttention: typeof lanTopologySourcesNeedAttention;
  settingsSummary: typeof lanTopologySettingsSummary;
}

LanTopologyView.prototype.syncPanelAddress = lanTopologySyncPanelAddress;
LanTopologyView.prototype.openNativeOptions = lanTopologyOpenNativeOptions;
LanTopologyView.prototype.openQuality = lanTopologyOpenQuality;
LanTopologyView.prototype.openInventory = lanTopologyOpenInventory;
LanTopologyView.prototype.openJournal = lanTopologyOpenJournal;
LanTopologyView.prototype.wireEmbeddedView = lanTopologyWireEmbeddedView;
LanTopologyView.prototype.showRecord = lanTopologyShowRecord;
LanTopologyView.prototype.showDiscoveryWindow = lanTopologyShowDiscoveryWindow;
LanTopologyView.prototype.showSourcesWindow = lanTopologyShowSourcesWindow;
LanTopologyView.prototype.showAlertsWindow = lanTopologyShowAlertsWindow;
LanTopologyView.prototype.openHomeAssistantNotifications = lanTopologyOpenHomeAssistantNotifications;
LanTopologyView.prototype.showInconsistenciesWindow = lanTopologyShowInconsistenciesWindow;
LanTopologyView.prototype.securityFindingRows = lanTopologySecurityFindingRows;
LanTopologyView.prototype.openConfiguration = lanTopologyOpenConfiguration;
LanTopologyView.prototype.openAdministration = lanTopologyOpenAdministration;
LanTopologyView.prototype.markTabOverflow = lanTopologyMarkTabOverflow;
LanTopologyView.prototype.revealPanelTab = lanTopologyRevealPanelTab;
LanTopologyView.prototype.labelIncidentsTab = lanTopologyLabelIncidentsTab;
LanTopologyView.prototype.renderPanel = lanTopologyRenderPanel;
LanTopologyView.prototype.renderNotices = lanTopologyRenderNotices;
LanTopologyView.prototype.sourcesSummary = lanTopologySourcesSummary;
LanTopologyView.prototype.sourcesNeedAttention = lanTopologySourcesNeedAttention;
LanTopologyView.prototype.settingsSummary = lanTopologySettingsSummary;

// Writes the open view into the panel address (see ViewNavigation.writeAddress): each change
// of view becomes a browser history step, so Back and Forward move between views.
function lanTopologySyncPanelAddress(this: LanTopologyView) {
  if (this.manage && this.isConnected) this.navigation.writeAddress();
}

function lanTopologyOpenNativeOptions(this: LanTopologyView, target: string, title: string) {
  if (this.current) void this.panelOptions.open(this.current,target,title,this.messages);
}

function lanTopologyOpenQuality(this: LanTopologyView) {
  this.clearDetails();
  this.navigation.go("quality");
  this.render();
  console.debug("[ha_network_center] Opened network quality");
}

function lanTopologyOpenInventory(this: LanTopologyView) {
  this.clearDetails();
  this.navigation.go("inventory");
  this.render();
  console.debug("[ha_network_center] Opened network inventory");
}

function lanTopologyOpenJournal(this: LanTopologyView) {
  this.clearDetails();
  this.navigation.go("journal");
  this.render();
  console.debug("[ha_network_center] Opened network journal");
}

function lanTopologyOpenConfiguration(this: LanTopologyView) {
  this.clearDetails();
  this.navigation.go("configuration");
  this.render();
  console.debug("[ha_network_center] Opened configuration");
}

function lanTopologyOpenAdministration(this: LanTopologyView, nodeId?: string) {
  if (nodeId) this.conflictSection.open = false;
  this.navigation.go("administration");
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
  const form = pluralText(this.messages.incidents_in_progress, this.locale.language, active);
  button.setAttribute("aria-label", `${this.messages.incidents} · ${this.format(form, {count: active.toLocaleString(this.locale.language)})}`);
}

/**
 * The notices above every tab. A disk Home Assistant cannot write to leaves by itself once it
 * writes again. A page older than the integration waits for the reader: nothing is reloaded
 * during an edit, and the reload comes back to the tab in view, which the address holds.
 */
function lanTopologyRenderNotices(this: LanTopologyView) {
  const failed = this.snapshot?.storage_failed_at, version = this.snapshot?.version, own = LanTopologyView.integrationVersion;
  const older = !!version && version !== own;
  const shown = JSON.stringify([failed ?? 0, older ? version : "", this.locale.language]);
  if (shown === this.noticesShown) return;
  this.noticesShown = shown;
  const a = this.messages.alerts;
  const notice = (tone: "warning" | "info", title: string, text: string) => {
    const element = document.createElement("div");
    element.className = "panel-notice";
    element.dataset.tone = tone;
    element.setAttribute("role", tone === "warning" ? "alert" : "status");
    const words = document.createElement("div"), name = document.createElement("strong"), line = document.createElement("span");
    name.textContent = title;
    line.textContent = text;
    words.append(name, line);
    element.append(words);
    return element;
  };
  const notices: HTMLElement[] = [];
  if (failed) {
    notices.push(notice("warning", a.disk_title, a.disk_text.replace("{when}", this.nearMoment(failed))));
  }
  if (older) {
    const element = notice("info", a.update_title, a.update_text.replace("{old}", own).replace("{new}", version));
    const reload = document.createElement("button");
    reload.type = "button";
    reload.className = "nc-button";
    reload.dataset.kind = "primary";
    reload.textContent = a.update_action;
    reload.onclick = () => {
      console.info("[ha_network_center] Panel reloaded after an update");
      location.reload();
    };
    element.append(reload);
    notices.push(element);
  }
  this.notices.replaceChildren(...notices);
  this.notices.hidden = !notices.length;
}

function lanTopologyRenderPanel(this: LanTopologyView) {
  this.syncPanelAddress();
  this.renderNotices();
  // The notice waits for Home Assistant's language, known once the panel has its state.
  if (this.current && this.navigation.takeNotice()) {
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
      const active = view === this.view;
      // Where the switch slides, the view it opens is brought into sight, without moving the page.
      if (active && button.getAttribute("aria-pressed") !== "true") requestAnimationFrame(() => {
        const strip = this.viewSwitch;
        if (strip.scrollWidth > strip.clientWidth) strip.scrollLeft = button.offsetLeft - strip.offsetLeft - (strip.clientWidth - button.offsetWidth) / 2;
      });
      button.setAttribute("aria-pressed", String(active));
    }
  }
  // A selection is shared by the views of one tab, List, Explorer, Schematic, Constellation and Map:
  // leaving a tab closes its record, and another tab never opens one by itself.
  let carried: string | undefined;
  for (const [view,card] of this.embeddedCards) {
    if (view !== this.view && !card.hidden) {
      if (activeGroup && panelViewGroup(view) === activeGroup) carried = card.selection;
      card.embeddedScroll = (view === "diagram" ? card.diagramViewport : card.list).scrollTop;
      card.hidden = true;
      if (card.drawingOutside) card.viewSettings.open = false;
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
  this.conflictSummary.textContent = this.messages.conflicts + " (" + inconsistencyCount(this.snapshot) + ")";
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
    const known = this.embeddedCards.get(embedded.view);
    const card = known ?? document.createElement(embedded.type) as LanTopologyView;
    // What goes with a drawing, or the attachment action of the other views, ends the line of the
    // views. It stands there before the view draws, which takes the shape of the stage it leaves;
    // left in place when it is there already: a search being typed keeps its focus.
    const tools = !activeGroup ? undefined : drawingViews.has(embedded.view) ? card.drawingTools : card.moveButton;
    if (this.subviewTools.firstElementChild !== (tools ?? null)) this.subviewTools.replaceChildren(...(tools ? [tools] : []));
    if (!known) {
      if (embedded.view === "explorer") card.explorerPathHost = this.subviewPath;
      // Outside the Network tab no line of views holds the attachment command: it waits behind
      // More, in the record, at every width.
      if (!activeGroup) card.detailExtras.append(card.moveButton);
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
  if (inventory) this.networkInventory.open = true;
  if (quality && this.snapshot) {
    // A device chosen in the report opens in the explorer of the Network tab.
    // The equipment compared in the report opens its record over the report.
    this.networkQuality.update(this.locale, this.snapshot.nodes, id => { this.showRecord(id); }, this.snapshot.thresholds);
    if (!this.networkQuality.element.open) this.networkQuality.element.open = true;
  }
  summarize(this.sourcesTitle, this.messages.discovery.sources, this.sourcesSummary(), this.sourcesNeedAttention());
  if (this.settingsWindow?.open) this.alertSettings.update();
  if (settings) this.settingsLayout.update();
  this.renderSourceSettings();
  this.readSourceCounts(settings && this.settingsLayout.current === "sources");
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
  const missing = this.snapshot?.access_point_detail_missing ?? [], listeners = this.snapshot?.listener_attention ?? [];
  // The listeners say more of themselves than their source does.
  const failing = failingSources(sourceGroups(this.messages, this.current, this.snapshot)).map(({item}) => item).filter(item => item.key !== "wifi_listener");
  if (!missing.length && !listeners.length && !failing.length) return this.messages.admin_summary.sources_ok;
  // What a router no longer gives, then each listener that is offline or whose capture stopped.
  return [...missing.map(item => this.format(item.cause === "collection_stopped"
    ? this.messages.admin_summary.sources_stopped : this.messages.admin_summary.sources_option_off,
  {router: names.get(item.router_id) ?? this.messages.unknown})),
  ...listeners.map(item => this.format(this.messages.listeners.summary,
    {name: item.name || this.messages.listeners.unnamed, state: this.messages.listeners.states[item.state]})),
  ...failing.map(item => item.name + " · " + sourceTrouble(this.messages, this.locale.language, item))].join(" ; ");
}

function lanTopologySourcesNeedAttention(this: LanTopologyView): boolean {
  return !!this.snapshot?.access_point_detail_missing?.length || !!this.snapshot?.listener_attention?.length
    || !!this.snapshot?.sources?.some(source => sourceFails(source.state));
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
  if (section === "alerts") return this.alertSettings.summary();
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
    if (selectsEquipment(card.selection)) this.quickMaintenance(card.selection);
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
  // What decides the alert of an equipment opens over this view: its own form when it has its own
  // delay, a new rule for it alone, else the alert settings.
  card.alertWindow = (nodeId, reason) => {
    const name = this.snapshot?.nodes.find(node => node.node_id === nodeId)?.name ?? "";
    if (reason === "own" && this.current) void this.panelOptions.open(this.current, nodeId, name, this.messages);
    else if (reason === "rule" && this.current) void this.panelOptions.open(this.current, "alert_rules",
      this.messages.alert_rules.add + " · " + name, this.messages, {scope: "device:" + nodeId}, () => void this.alertRules.load());
    else this.showAlertsWindow();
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
  // The window tells its own refusals: Operation, behind it, cannot be seen.
  const status = document.createElement("p");
  status.className = "display-hint";
  status.setAttribute("role", "status");
  status.hidden = true;
  this.windowControls = new Map();
  for (const key of discoveryControlKeys) {
    const row = networkControlRow(key, input => void this.setNetworkControl(key, input, status));
    this.windowControls.set(key, row);
    switches.append(row.label);
  }
  this.discoveryWindowSettings = new DiscoverySettings(() => this.current);
  shell.body.replaceChildren(switches, status, this.discoveryWindowSettings.element);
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
  this.readSourceCounts(true);
  shell.show(this.shadowRoot!);
  shell.focusTitle();
  console.debug("[ha_network_center] Network sources shown as a window");
}

/** The alert settings over the view in use: who is told, when, and what is told without a rule. */
function lanTopologyShowAlertsWindow(this: LanTopologyView) {
  const section = this.alertSettings.element, home = section.parentNode, after = section.nextSibling;
  const shell = settingsWindowShell(this, this.messages.settings.sections.alerts, this.alertSettings.summary(), "mdi:bell-outline",
    () => home?.insertBefore(section, after));
  shell.body.replaceChildren(section);
  this.alertSettings.update();
  shell.show(this.shadowRoot!);
  shell.focusTitle();
  console.debug("[ha_network_center] Alert settings shown as a window");
}

/** Home Assistant's own notification drawer, over the page in view: where an alert nobody received is shown. */
function lanTopologyOpenHomeAssistantNotifications(this: LanTopologyView) {
  this.dispatchEvent(new CustomEvent("hass-show-notifications", {bubbles: true, composed: true}));
}

/**
 * The findings about the protection of the Wi-Fi networks, as the listeners hear it: a network
 * without a password, a network its access points protect differently. Each says what it is,
 * names its equipment (each opens its record through ``open``) and can be marked as seen, or
 * put back to review; a finding seen is drawn quieter and no longer counted.
 */
function lanTopologySecurityFindingRows(this: LanTopologyView, open: (nodeId: string) => void): HTMLElement[] {
  const words = this.messages.security_findings, labels = this.messages.radios.securities, language = this.locale.language;
  const names = new Map((this.snapshot?.nodes ?? []).map(node => [node.node_id, node.name]));
  const named = (ids: string[]) => listText(language, ids.map(id => names.get(id) ?? "").filter(Boolean));
  return (this.snapshot?.wifi_security ?? []).map(finding => {
    const row = document.createElement("div");
    row.className = "nc-finding";
    row.dataset.finding = finding.token;
    if (finding.seen) row.dataset.seen = "";
    const title = document.createElement("strong");
    title.textContent = finding.kind === "open" ? words.open_title : words.mismatch_title;
    const text = document.createElement("p");
    text.textContent = finding.kind === "open"
      ? this.format(words.open_text, {ssid: finding.ssid, nodes: named(finding.node_ids ?? [])})
      : this.format(words.mismatch_text, {ssid: finding.ssid, parts: (finding.protections ?? []).map(part =>
        this.format(words.mismatch_part, {security: labels[part.security] ?? part.security, nodes: named(part.node_ids)})).join(words.mismatch_separator)});
    const hint = document.createElement("small");
    hint.textContent = (finding.kind === "open" ? words.open_hint : words.mismatch_hint) + " " + words.source;
    const actions = document.createElement("div");
    actions.className = "nc-finding-actions";
    // Each equipment concerned opens its record.
    const concerned = finding.kind === "open" ? finding.node_ids ?? [] : (finding.protections ?? []).flatMap(part => part.node_ids);
    for (const id of [...new Set(concerned)].filter(id => names.has(id))) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "link-action";
      button.dataset.node = id;
      button.textContent = names.get(id) ?? "";
      button.onclick = () => open(id);
      actions.append(button);
    }
    const review = document.createElement("button");
    review.type = "button";
    review.className = "secondary-action";
    review.dataset.review = finding.token;
    const draw = (seen: boolean) => {
      review.textContent = seen ? words.reopen : words.seen;
      title.dataset.state = seen ? words.seen_state : "";
      if (seen) row.dataset.seen = "";
      else delete row.dataset.seen;
    };
    draw(finding.seen);
    review.onclick = async () => {
      const seen = row.dataset.seen === undefined;
      review.disabled = true;
      try {
        await this.current?.callWS({type: "ha_network_center/acknowledge_wifi_security", token: finding.token, seen});
        // The next snapshot draws the list again: the row follows its answer meanwhile and keeps the focus.
        this.findingFocus = finding.token;
        draw(seen);
        console.info("[ha_network_center] Wi-Fi protection finding reviewed: seen=%s", seen);
      } catch (error) {
        console.warn("[ha_network_center] Wi-Fi protection finding review refused: code=%s", requestErrorCode(error));
        this.showToast(words.failed);
      } finally {
        review.disabled = false;
        review.focus();
      }
    };
    actions.append(review);
    row.append(title, text, hint, actions);
    return row;
  });
}

/** The declarations the router contradicts over Administration: each opens its record over this window. */
function lanTopologyShowInconsistenciesWindow(this: LanTopologyView) {
  const m = this.messages, labels: Record<string, string> = m.wifi_issue, hints: Record<string, string> = m.wifi_issue_hints;
  const shell = settingsWindowShell(this, m.workflow.inconsistencies, m.card_descriptions.conflicts, "mdi:alert-circle-outline");
  const list = document.createElement("div");
  list.className = "nc-issue-list";
  list.append(...this.securityFindingRows(id => this.showRecord(id)));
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
