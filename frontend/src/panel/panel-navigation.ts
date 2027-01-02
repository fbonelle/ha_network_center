// Panel navigation: the address bar view, the tab bar and the pages it opens.

interface LanTopologyView {
  syncPanelAddress: typeof lanTopologySyncPanelAddress;
  settlePlace: typeof lanTopologySettlePlace;
  followPlace: typeof lanTopologyFollowPlace;
  closeWindowForBack: typeof lanTopologyCloseWindowForBack;
  openNativeOptions: typeof lanTopologyOpenNativeOptions;
  openQuality: typeof lanTopologyOpenQuality;
  openJournal: typeof lanTopologyOpenJournal;
  wireEmbeddedView: typeof lanTopologyWireEmbeddedView;
  showRecord: typeof lanTopologyShowRecord;
  showDiscoveryWindow: typeof lanTopologyShowDiscoveryWindow;
  showSourcesWindow: typeof lanTopologyShowSourcesWindow;
  showAgentsWindow: typeof lanTopologyShowAgentsWindow;
  openAgentsSection: typeof lanTopologyOpenAgentsSection;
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
  followSettingsWindow: typeof lanTopologyFollowSettingsWindow;
  sourcesSummary: typeof lanTopologySourcesSummary;
  sourcesNeedAttention: typeof lanTopologySourcesNeedAttention;
  agentsNeedAttention: typeof lanTopologyAgentsNeedAttention;
  showAgentNetwork: typeof lanTopologyShowAgentNetwork;
  missingAccessPoints: typeof lanTopologyMissingAccessPoints;
  settingsSummary: typeof lanTopologySettingsSummary;
}

LanTopologyView.prototype.syncPanelAddress = lanTopologySyncPanelAddress;
LanTopologyView.prototype.settlePlace = lanTopologySettlePlace;
LanTopologyView.prototype.followPlace = lanTopologyFollowPlace;
LanTopologyView.prototype.closeWindowForBack = lanTopologyCloseWindowForBack;
LanTopologyView.prototype.openNativeOptions = lanTopologyOpenNativeOptions;
LanTopologyView.prototype.openQuality = lanTopologyOpenQuality;
LanTopologyView.prototype.openJournal = lanTopologyOpenJournal;
LanTopologyView.prototype.wireEmbeddedView = lanTopologyWireEmbeddedView;
LanTopologyView.prototype.showRecord = lanTopologyShowRecord;
LanTopologyView.prototype.showDiscoveryWindow = lanTopologyShowDiscoveryWindow;
LanTopologyView.prototype.showSourcesWindow = lanTopologyShowSourcesWindow;
LanTopologyView.prototype.showAgentsWindow = lanTopologyShowAgentsWindow;
LanTopologyView.prototype.openAgentsSection = lanTopologyOpenAgentsSection;
LanTopologyView.prototype.showAgentNetwork = lanTopologyShowAgentNetwork;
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
LanTopologyView.prototype.followSettingsWindow = lanTopologyFollowSettingsWindow;
LanTopologyView.prototype.sourcesSummary = lanTopologySourcesSummary;
LanTopologyView.prototype.sourcesNeedAttention = lanTopologySourcesNeedAttention;
LanTopologyView.prototype.agentsNeedAttention = lanTopologyAgentsNeedAttention;
LanTopologyView.prototype.missingAccessPoints = lanTopologyMissingAccessPoints;
LanTopologyView.prototype.settingsSummary = lanTopologySettingsSummary;

// Writes the place in view into the panel address (see ViewNavigation.writeAddress): the view,
// the section of Administration or Configuration and the state of the list of devices. It runs
// before the page changes, so that a step keeps how the page stood when it was left.
function lanTopologySyncPanelAddress(this: LanTopologyView, options: {step?: boolean; keep?: boolean} = {}) {
  if (!this.manage || !this.isConnected) return;
  const section = this.view === "administration" ? this.adminWorkshop.current : this.view === "configuration" ? this.settingsLayout.current : undefined;
  const left = this.navigation.step;
  if (!this.navigation.writeAddress({section, category: section === "equipment" ? categoryOf(this.networkInventory.listed) : undefined}, options)) return;
  this.places.keep(left, this.shadowRoot!);
  this.places.begin(this.navigation.step);
}

/** Chooses the section, and the state of the list of devices, an address names; `whole` shows every device of that state. An address without a section opens the one in view last. */
function lanTopologySettlePlace(this: LanTopologyView, place: PanelPlace, whole: boolean) {
  if (!place.section) return;
  if (place.view === "configuration") this.settingsLayout.settle(place.section);
  if (place.view !== "administration") return;
  this.adminWorkshop.settle(place.section);
  if (place.section === "equipment") this.networkInventory.settle(listOf(place.category), whole);
}

/** Opens the place the address names now: its view, the section and the list, then the page as it was left there. */
function lanTopologyFollowPlace(this: LanTopologyView, place: PanelPlace, whole: boolean) {
  const page = this.shadowRoot!, {view} = place;
  this.places.keep(this.navigation.step, page);
  if (this.navigation.follow()) this.places.begin(this.navigation.step);
  this.settlePlace(place, whole);
  if (view === "administration") this.openAdministration();
  else if (view === "quality") this.openQuality();
  else if (view === "journal") this.openJournal();
  else if (view === "configuration") {
    this.openConfiguration();
    this.settingsLayout.show(this.settingsLayout.current);
  } else this.openPanelView?.(view);
  this.syncPanelAddress();
  this.places.restore(this.navigation.step, page);
  console.debug("[ha_network_center] Followed the panel address: view=%s", view);
}

/**
 * Back, or Forward, while a window is open closes that window, as Escape does, after its question
 * when something waits in it, and the page behind stays where it is. Returns whether a window was there.
 */
function lanTopologyCloseWindowForBack(this: LanTopologyView): boolean {
  const windows = shownElements(this.shadowRoot!).filter((element): element is HTMLDialogElement => element instanceof HTMLDialogElement && element.open);
  if (!windows.length || !this.navigation.stay()) return false;
  // Of several windows, the one in front holds the focus.
  let front = windows[windows.length - 1], at: Node | null = focusedElement();
  while (at && !windows.includes(at as HTMLDialogElement)) at = at.parentNode ?? (at as Partial<ShadowRoot>).host ?? null;
  if (at) front = at as HTMLDialogElement;
  if (front.dispatchEvent(new Event("cancel", {cancelable: true}))) front.close();
  console.debug("[ha_network_center] Back closes the window in view");
  return true;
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

function lanTopologyOpenAdministration(this: LanTopologyView) {
  this.navigation.go("administration");
  this.render();
  console.debug("[ha_network_center] Opened administration");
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
    notices.push(notice("warning", a.disk_title, fillText(a.disk_text, {when: this.nearMoment(failed)})));
  }
  if (older) {
    const element = notice("info", a.update_title, fillText(a.update_text, {old: own, new: version}));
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

/** The settings a window shows over the tab in view follow the network as those of Configuration do. */
function lanTopologyFollowSettingsWindow(this: LanTopologyView) {
  if (!this.settingsWindow?.open) return;
  this.renderNetworkControls();
  this.alertSettings.update();
}

function lanTopologyRenderPanel(this: LanTopologyView) {
  this.syncPanelAddress();
  this.renderNotices();
  this.followSettingsWindow();
  // The notice waits for Home Assistant's language, known once the panel has its state.
  if (this.current && this.navigation.takeNotice()) {
    this.showToast(this.messages.unknown_view);
  }
  // The header keeps the same content and height on every tab.
  const active = this.view === "journal" ? this.journalButton : this.view === "configuration" ? this.configButton :
    this.view === "quality" ? this.qualityButton :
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
      card.viewSettings.open = false;
      card.clearDetails();
      card.positionInspector();
    }
  }
  // The bar changes the height left to the views: update it only once the scroll
  // positions of the views being hidden are saved.
  this.viewSwitch.hidden = this.subviewBar.hidden = !activeGroup;
  this.subviewPath.hidden = this.view !== "explorer";
  this.journalButton.textContent = this.messages.changes.tab;
  this.journalButton.setAttribute("aria-pressed", String(this.view === "journal"));
  this.qualityButton.textContent = this.messages.tabs.quality;
  this.qualityButton.setAttribute("aria-pressed", String(this.view === "quality"));
  this.changesArea.hidden = this.view !== "journal" || !this.snapshot;
  this.networkChanges.update(this.messages, !this.changesArea.hidden);
  if (embedded && this.current) {
    this.adminButton.textContent = this.messages.administration;
    this.configButton.textContent = this.messages.configuration;
    this.configButton.setAttribute("aria-pressed", "false");
    this.configuration.hidden = true;
    this.workspace.hidden = true;
    this.administration.hidden = this.qualityPage.hidden = true;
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
      this.shadowRoot!.append(card);
      card.adoptSelection(carried);
    } else if (card.hidden) {
      card.hidden = false;
      card.render();
      (embedded.view === "diagram" ? card.diagramViewport : card.list).scrollTop = card.embeddedScroll;
      card.adoptSelection(carried);
    }
    // The devices to sort are read again at the next visit of Administration, and as long as the overview shows them.
    this.networkInventory.leave();
    if (embedded.view === "overview") this.waitingWork.follow();
    else this.waitingWork.stop();
    return;
  }
  this.waitingWork.stop();
  const admin = this.view === "administration";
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
  this.deviceMaintenance.textContent = this.messages.maintenance + "…";
  this.deviceMaintenance.disabled = this.busy;
  this.workspace.hidden = (admin || quality || settings || this.view === "journal") && !!this.snapshot;
  this.administration.hidden = !admin || !this.snapshot;
  if (!admin) this.networkInventory.leave();
  this.qualityPage.hidden = !quality || !this.snapshot;
  if (quality && this.snapshot) {
    // A device chosen in the report opens in the explorer of the Network tab.
    // The equipment compared in the report opens its record over the report.
    this.networkQuality.update(this.locale, this.snapshot.nodes, id => { this.showRecord(id); }, this.snapshot.thresholds);
    if (!this.networkQuality.element.open) this.networkQuality.element.open = true;
  }
  if (settings) this.settingsLayout.update();
  this.readSources(settings && (this.settingsLayout.current === "sources" || this.settingsLayout.current === "agents"));
  this.renderMaintenance();
  this.networkInventory.localize(this.messages);
  this.wifiInventory.localize(this.messages);
}

/** What a router that names no access point for its clients is missing, by the integration that reads it; undefined when it names them. */
function lanTopologyMissingAccessPoints(this: LanTopologyView, integration?: string): string | undefined {
  const missing = (this.snapshot?.access_point_detail_missing ?? []).filter(item => !integration || item.domain === integration);
  if (!missing.length) return undefined;
  const names = new Map((this.snapshot?.nodes ?? []).map(node => [node.node_id, node.name]));
  return missing.map(item => this.format(item.cause === "collection_stopped"
    ? this.messages.admin_summary.sources_stopped : this.messages.admin_summary.sources_option_off,
  {router: names.get(item.router_id) ?? this.messages.unknown})).join(this.messages.security_findings.mismatch_separator);
}

/** The sources that fail, the agents and the Wi-Fi listeners left out: their section says more of them. */
const failingNetworkSources = (view: LanTopologyView) =>
  failingSources(sourceGroups(view.messages, view.current, view.snapshot)).map(({item}) => item).filter(item => !isAgentSource(item.key));

// The network sources in one line: a router that does not say which access point serves its
// clients is named with the cause, then each source that fails; otherwise nothing needs doing.
function lanTopologySourcesSummary(this: LanTopologyView): string {
  const missing = this.missingAccessPoints();
  return [...(missing ? [missing] : []), ...failingNetworkSources(this).map(item => item.name + " · " + sourceTrouble(this.messages, this.locale.language, item))]
    .join(this.messages.security_findings.mismatch_separator) || this.messages.admin_summary.sources_ok;
}

function lanTopologySourcesNeedAttention(this: LanTopologyView): boolean {
  return !!this.snapshot?.access_point_detail_missing?.length || failingNetworkSources(this).length > 0;
}

/** Whether an agent, or a Wi-Fi listener that runs in none, needs a look. */
function lanTopologyAgentsNeedAttention(this: LanTopologyView): boolean {
  return this.agentSettings.troubles().length > 0;
}

/** The one-line summary of a Configuration section, as its list shows it. */
function lanTopologySettingsSummary(this: LanTopologyView, section: SettingsSection) {
  const s = this.messages.settings;
  const state = (element: Element) => element.querySelector(".section-state")?.textContent ?? "";
  if (section === "supervision") return [this.snapshot?.network_controls?.supervision_enabled === false ? s.summary_paused : s.summary_supervising,
    state(this.supervisionSettings.element)].filter(Boolean).join(" · ");
  if (section === "discovery") return this.discoverySettings.summary(this.messages, this.snapshot);
  if (section === "sources") return this.sourcesNeedAttention() ? this.sourcesSummary() : this.sourceSettings.summary();
  if (section === "agents") return this.agentSettings.summary();
  if (section === "alerts") return this.alertSettings.summary();
  // The list is drawn before the section: it reads the published values, not the ones the section last showed.
  if (section === "thresholds") return this.thresholdSettings.summary(this.snapshot?.thresholds);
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
  // The tracking and the reports of an equipment are a tab of its record, drawn from the inventory.
  const tab = this.networkInventory.trackingTab();
  card.tracking = {
    tab,
    show: nodeId => {
      // The tab speaks the reader's language even when the list of devices was never shown.
      this.networkInventory.localize(this.messages);
      tab.show(nodeId);
    },
    facts: nodeId => {
      const row = this.networkInventory.rowOf(nodeId);
      return row && {entities: row.publish.length, reports: (row.reports ?? []).length};
    },
  };
  // The alert of an equipment opens over this view: its own delay, in its form, the rule that
  // decides for it, or the settings it shares. Each window says whom it concerns.
  card.alertWindow = (nodeId, what) => {
    const node = this.snapshot?.nodes.find(item => item.node_id === nodeId), rule = node?.alert?.rule, a = this.messages.alerts;
    if (!node || !this.current) return;
    if (what === "own") void this.panelOptions.open(this.current, nodeId, node.name, this.messages, undefined, undefined, {},
      {subtitle: a.window_own, field: "absence_alert_minutes"});
    else if (what === "rule" && rule) void this.panelOptions.open(this.current, "alert_rules", ruleText(this.messages, rule), this.messages,
      {scope: rule.scope}, () => void this.alertRules.load());
    else this.showAlertsWindow(fillText(a.window_common, {name: node.name}));
  };
  card.waitingLines = () => this.waitingWork.lines();
  card.setAttribute("data-embedded","");
  // A record of the Network tab can be shown in another of its views: the selection goes with it.
  card.navigateTo = (view, nodeId) => {
    if (nodeId) card.selectionState.carry(nodeId);
    this.openPanelView?.(view);
  };
}

/**
 * Shows the record of an equipment as a window over the page in view: the Quality, Journal
 * and Administration tabs have no details column, and a click never leaves a tab. The window
 * is the record of the other views, with its tabs and its actions. `tab` opens it on that tab,
 * and `closed` runs once it closes, for the command that opened it to take the focus back.
 */
function lanTopologyShowRecord(this: LanTopologyView, nodeId: string, tab?: RecordTab, closed?: () => void) {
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
  host.recordClosed = closed;
  console.debug("[ha_network_center] Record shown as a window over a page: tab=%s", tab ?? "overview");
  host.adoptSelection(nodeId);
  // A record opens on its overview, unless it was asked for one of its tabs.
  if (tab && host.record.tab !== tab) {
    host.record.tab = tab;
    host.render();
  }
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

/**
 * The discovery settings over the inventory: the search for new devices and its scope. Who is told
 * of a new device is set with the other notifications: that section then takes the place of this
 * window, over the inventory still, so that the click leaves neither the tab nor two windows open.
 */
function lanTopologyShowDiscoveryWindow(this: LanTopologyView) {
  const shell = settingsWindowShell(this, this.messages.settings.sections.discovery, "", "mdi:radar", () => { this.discoveryWindowSettings = undefined; });
  // Everything in it is saved as it changes: the window says so under its title. It tells its own
  // refusals: the section, behind it, cannot be seen.
  shell.setSaveMode("now", this.messages.settings.save_now);
  this.discoveryWindowSettings = new DiscoverySettings(() => this.current, (key, input, status) => void this.setNetworkControl(key, input, status), () => {
    shell.requestClose();
    this.showAlertsWindow();
  });
  shell.body.replaceChildren(this.discoveryWindowSettings.element);
  shell.show(this.shadowRoot!);
  this.renderNetworkControls();
  shell.focusTitle();
  console.debug("[ha_network_center] Discovery settings shown as a window");
}

/** A section of Configuration shown over the view in use while its window is open; it then goes back to its place. */
function showSectionWindow(view: LanTopologyView, section: HTMLElement, title: string, summary: string, icon: string) {
  const home = section.parentNode, after = section.nextSibling;
  const shell = settingsWindowShell(view, title, summary, icon, () => home?.insertBefore(section, after));
  shell.body.replaceChildren(section);
  shell.show(view.shadowRoot!);
  shell.focusTitle();
  return shell;
}

/** The network sources over Administration: what fails is unfolded. */
function lanTopologyShowSourcesWindow(this: LanTopologyView) {
  showSectionWindow(this, this.sourceSettings.element, this.messages.settings.sections.sources, this.sourcesSummary(), "mdi:lan-connect")
    .setSaveMode("now", this.messages.settings.save_now);
  this.renderNetworkControls();
  this.sourceSettings.unfoldTroubled();
  void this.refreshSources();
  console.debug("[ha_network_center] Network sources shown as a window");
}

/** The agents over Administration, where one of them needs a look. */
function lanTopologyShowAgentsWindow(this: LanTopologyView) {
  showSectionWindow(this, this.agentSettings.element, this.messages.settings.sections.agents, this.agentSettings.summary(), "mdi:access-point-network")
    .setSaveMode("now", this.messages.settings.save_now);
  this.renderNetworkControls();
  void this.refreshSources();
  console.debug("[ha_network_center] Agents shown as a window");
}

/** The agents, from their line or the one of the listeners among the sources: their section of Configuration, or their window in the place of the one of the sources. */
function lanTopologyOpenAgentsSection(this: LanTopologyView) {
  const shell = this.settingsWindow;
  if (!shell?.open) { this.settingsLayout.open("agents"); return; }
  shell.requestClose();
  this.showAgentsWindow();
}

/** What a new network that an agent stands on is, asked over Administration. A router just added is still to attach. */
function lanTopologyShowAgentNetwork(this: LanTopologyView, agent: AgentRow, network: AgentNetwork) {
  if (!this.current || !this.snapshot) return;
  new NewNetworkWindow(this.current, this.messages, this.locale.language, agent, network, this.snapshot, added => {
    this.adminWorkshop.update();
    if (added) this.showToast(fillText(this.messages.agents.new_saved, {name: added.name}),
      {label: this.messages.incident_text.open_record, onClick: () => this.showRecord(added.node_id)});
  }).open(this.shadowRoot!);
}

/** The alert settings over the view in use: who is told, when, and what is told without a rule. `whom` says whom they concern, when one equipment led there. */
function lanTopologyShowAlertsWindow(this: LanTopologyView, whom?: string) {
  showSectionWindow(this, this.alertSettings.element, this.messages.settings.sections.alerts, whom ?? this.alertSettings.summary(), "mdi:bell-outline");
  this.alertSettings.update();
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

/**
 * The inconsistencies over Administration: the findings about the protection of the Wi-Fi networks,
 * then what the declarations contradict, each opening its record over this window. The list follows
 * the network while the window is open, and the control in use keeps the focus.
 */
function lanTopologyShowInconsistenciesWindow(this: LanTopologyView) {
  const m = this.messages, labels: Record<string, string> = m.wifi_issue;
  const shell = settingsWindowShell(this, m.workflow.inconsistencies, m.card_descriptions.conflicts, "mdi:alert-circle-outline",
    () => { this.inconsistencyList = undefined; });
  const list = document.createElement("div");
  list.className = "nc-issue-list";
  let listed: string | undefined;
  const draw = () => {
    const issues = (this.snapshot?.nodes ?? []).flatMap(node => (node.wifi_issues ?? []).map(issue => ({node, issue})));
    // Drawn again only when it would say something else: a finding marked as seen has drawn itself meanwhile.
    const says = JSON.stringify([this.snapshot?.wifi_security ?? [], issues.map(({node, issue}) => [node.node_id, node.name, issue, issueHint(m, node, issue, this.snapshot!.nodes)])]);
    if (says === listed) return;
    listed = says;
    const rows: Node[] = this.securityFindingRows(id => this.showRecord(id));
    for (const {node, issue} of issues) {
      const row = document.createElement("button");
      row.type = "button";
      row.className = "nc-issue-row";
      const name = document.createElement("strong");
      name.textContent = node.name;
      const what = document.createElement("span");
      what.textContent = labels[issue] ?? issue;
      row.append(name, what);
      const hint = issueHint(m, node, issue, this.snapshot!.nodes);
      if (hint) row.append(Object.assign(document.createElement("small"), {textContent: hint}));
      row.onclick = () => { this.showRecord(node.node_id); };
      rows.push(row);
    }
    replaceShown(list, rows.length ? rows : [document.createTextNode(m.no_conflicts)]);
  };
  draw();
  this.inconsistencyList = draw;
  shell.body.replaceChildren(list);
  shell.show(this.shadowRoot!);
  shell.focusTitle();
  console.debug("[ha_network_center] Inconsistencies shown as a window: count=%d", list.childElementCount);
}
