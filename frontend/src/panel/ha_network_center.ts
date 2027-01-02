// The Network Center card and sidebar panel element, and their registration.

/** Window event that carries a device selection between cards sharing their selection. */
const sharedSelectionEvent = "ha-network-center-selection";

/** Smallest scale the fitted schematic uses, so device names stay legible. */
// Fitting never shrinks a drawing to fit its height: it fits the width and scrolls down, so node
// names keep their natural size. Only a drawing wider than its stage shrinks, down to this floor.
const diagramMinimumScale = 0.7;

// The element's state and lifecycle live here. Its other methods are written by topic in the
// panel-*.ts files and attached to this prototype, so the members are shared within the bundle
// rather than private; panel-define.ts registers the elements once every part is attached.
class LanTopologyView extends HTMLElement {
  static readonly integrationVersion = "2026.12.4.11";
  current?: TopologyHass;
  locale = topologyLocale();
  // The subscription to the topology: the connection followed, the last revision and the
  // retries after a failure. The view draws what it receives (panel-feed.ts).
  readonly feed = new ViewFeed({
    reset: () => this.forgetConnection(),
    revision: (snapshot, previous, delta) => this.receiveRevision(snapshot, previous, delta),
    failure: () => this.render(),
  }, {label: () => this.fixedView ?? (this.manage ? "panel" : "overview")});
  /** The last revision of the topology, read by every part of the view. */
  get snapshot(): Snapshot | undefined { return this.feed.snapshot; }
  collapsedNetworkGroups = new Set<string>();
  collapsedBranches = new Set<string>();
  // The equipment whose record is open, changed only through its ViewSelection.
  readonly selectionState = new ViewSelection();
  /** The equipment whose record is open (`wan` for the Internet access), if any. */
  get selection(): string | undefined { return this.selectionState.id; }
  // The open record: its details and the readings that produced them.
  record: RecordState = {error: false, reading: 0, renderKey: "", tab: "overview"};
  // The detail of the information sources: what each one brings, whether a switch is being saved, and whether the last one was refused.
  // `readFor` is what the sources were read for: nothing while no section shows them.
  sources: {brings?: SourceContributions; listeners?: ListenerRow[]; readFor?: string; turning: boolean; refused: boolean} = {turning: false, refused: false};
  // What stops with an equipment: the answer for the open record, the one for the whole network, and the group shown in full.
  impact: {record: ImpactReading<NodeImpact>; network: ImpactReading<WeakPoints>; expanded?: string} = {record: {}, network: {}};
  // The Wi-Fi tab of the panel shows the clients or the advice; the choice stays while the panel is open.
  wifiMode: "clients" | "networks" | "advice" = "clients";
  advice: {key?: string; reading?: object; answer?: WifiAdvice; failed?: boolean; saving: boolean; refused: boolean; asking: boolean; askRefused: boolean}
    = {saving: false, refused: false, asking: false, askRefused: false};
  // The tabs of the record, between its header and its body.
  recordTabs = document.createElement("div");
  // The record of an equipment shown as a window over a page of the panel that has no details
  // column: this view draws no list, and its record is a dialog. `recordClosed` runs once when
  // that window closes: the command that opened it takes the focus back, wherever the page
  // behind was drawn again meanwhile.
  recordWindow = false;
  recordClosed?: () => void;
  // In the panel, the view that shows a record as a window, created when first asked.
  recordHost?: LanTopologyView;
  /** Opens what decides the alert of an equipment: its own form, the alert settings, or a new rule for it alone. */
  alertWindow?: (nodeId: string, what: "own" | "common" | "rule") => void;
  /**
   * Set by the panel on its embedded views: the tracking and the reports of a configured
   * equipment, a tab of its record. `facts` says what the inventory holds for it, once it was read.
   */
  tracking?: {tab: TrackingTab; show(nodeId: string): void; facts(nodeId: string): {entities: number; reports: number} | undefined};
  /** Set by the panel on its embedded overview: the problems to settle and the devices to sort. */
  waitingLines?: () => WaitingLines;
  detailDialog = document.createElement("dialog");
  detailIdentity = document.createElement("div");
  detailBadges = document.createElement("div");
  detailActions = document.createElement("footer");
  // The record's footer is one row: More, then the two commands always in view. The commands
  // behind More wait in a hidden holder; the menu lists those that are offered.
  detailExtras = document.createElement("div");
  moreButton = document.createElement("button");
  recordMenu?: DialogShell;
  equipmentDiagnostic = new EquipmentDiagnostic(()=>this.current, ()=>this.snapshot);
  // The last 7 or 30 days of the equipment in view, read when their tab is shown.
  equipmentLife = new EquipmentLife({hass: () => this.current});
  diagnosticFold = document.createElement("details");
  diagnosticLabel = document.createElement("summary");
  diagnosticRows = document.createElement("dl");
  detailRegion = document.createElement("section");
  detailTitle = document.createElement("h3");
  detailContent = document.createElement("div");
  detailClose = document.createElement("button");
  cardHeader = document.createElement("header");
  // The native ha-card a Lovelace card draws itself in; absent in the panel and its embedded views.
  cardSurface?: HTMLElement;
  cardSignal = document.createElement("span");
  overview = document.createElement("p");
  headerSummary = document.createElement("p");
  homeButton = document.createElement("button");
  networkQuality = new NetworkQuality(()=>this.current);
  networkOverview = new NetworkOverview();
  networkInfrastructure = new NetworkInfrastructure();
  infrastructureButton = document.createElement("button");
  // Set by the sidebar panel on its embedded views: opens another panel view,
  // carrying the device to select there.
  navigateTo?: (view: TopologyView, nodeId?: string, placement?: string) => void;
  // In the panel, the details offer the same device in the other graph views.
  openPanelView?: (view: TopologyView) => void;
  wifiButton = document.createElement("button");
  list = document.createElement("div");
  search = document.createElement("input");
  deviceControls = document.createElement("div");
  statusFilter = document.createElement("select");
  linkFilter = document.createElement("select");
  // The selects hold the filter state (and the card's saved option); chips are how it is shown and changed.
  filterChips = document.createElement("div");
  filterChipsKey = "";
  // Placement filter: "unassigned" keeps the Wi-Fi clients whose access point is unknown.
  placementFilter = "";
  // The Wi-Fi view: its clients by name or by weakest signal, all of them or the weak ones only.
  wifiSort: "name" | "signal" = "name";
  wifiWeakOnly = false;
  topologyButton = document.createElement("button");
  incidentsButton = document.createElement("button");
  incidentControls = document.createElement("div");
  activeIncidents = document.createElement("button");
  resolvedIncidents = document.createElement("button");
  incidentSeverity = document.createElement("select");
  // Severity chips shown in place of the select, like the device filters of the other views.
  incidentChips = document.createElement("div");
  // Active and resolved incidents form the "State" criterion, apart from the severity chips.
  incidentStates = document.createElement("div");
  incidentStateCaption = document.createElement("span");
  incidentPrevious = document.createElement("button");
  incidentNext = document.createElement("button");
  incidentRefresh = document.createElement("button");
  // Which incidents the view shows, and the page of resolved history it holds.
  incidentPaging: IncidentPaging = {state: "active", request: 0, offset: 0, loading: false, error: false};
  static readonly incidentPageSize = 25;

  readonly navigationCards = [
    {view:"overview", type:"network-center-home-card"},
    {view:"infrastructure", type:"network-center-infrastructure-card"},
    {view:"topology", type:"network-center-tree-card"},
    {view:"diagram", type:"network-center-diagram-card"},
    {view:"explorer", type:"network-center-explorer-card"},
    {view:"network_map", type:"network-center-constellation-card"},
    {view:"network_graph", type:"network-center-map-card"},
    {view:"wifi", type:"network-center-wifi-card"},
    {view:"incidents", type:"network-center-incidents-card"},
  ] as const;
  readonly navigationButtons = new Map<TopologyView, HTMLButtonElement>();
  readonly viewSwitch = document.createElement("div");
  // Sub-view bar of the panel: the view switch, the explorer path and the
  // attachment action of the device selected in the active view.
  readonly subviewBar = document.createElement("div");
  /** What concerns the whole panel, above every tab: a disk that takes nothing any more, a page older than the integration. */
  readonly notices = document.createElement("div");
  noticesShown = "";
  readonly subviewPath = document.createElement("div");
  readonly subviewTools = document.createElement("div");
  // Set by the panel on its embedded explorer so the path joins the sub-view bar.
  explorerPathHost?: HTMLElement;
  // A drawing of the panel puts what goes with it here on a wide screen (panel-drawing.ts): the
  // panel shows it at the end of the line of the views. The path to the selection then stands in its record.
  readonly drawingTools = document.createElement("div");
  readonly drawingNotice = document.createElement("button");
  readonly drawingBar = new DrawingBar();
  readonly wifiBar = new WifiBar();
  /** The way back from a branch, or the path to the selection above the drawing of a card. */
  readonly drawingPath = document.createElement("div");
  /** Above the drawing of a card, and of the panel on the whole screen: the path and the bar. */
  readonly drawingRow = document.createElement("div");
  readonly recordPath = document.createElement("div");
  drawingPlace?: DrawingPlace;
  /** Shows or hides the names of the map, among its display settings in the panel. */
  readonly graphNames = document.createElement("input");
  readonly graphNamesLabel = document.createElement("span");
  readonly viewModeButtons = new Map<TopologyView, HTMLButtonElement>();
  readonly embeddedCards = new Map<TopologyView, LanTopologyView>();
  embeddedScroll = 0;
  diagramButton = document.createElement("button");
  // The view shown, the view each tab opens again and the panel address: changed only
  // through this ViewNavigation.
  readonly navigation: ViewNavigation;
  /** How each step of the history left the page, for Back and Forward. */
  readonly places = new PlaceMemory();
  /** The view shown. */
  get view(): ShownView { return this.navigation.view; }
  workspace = document.createElement("div");
  changesArea = document.createElement("section");
  panelOptions = new PanelOptions();
  // The alert rules, listed in Configuration; each opens the native rule form.
  alertRules = new AlertRulesList(() => this.current, () => !!this.snapshot?.alert_settings?.targets.length, (title, first, saved) => {
    if (this.current) void this.panelOptions.open(this.current, "alert_rules", title, this.messages, first, saved);
  });
  // Who is told and when, what is told without a rule, then the rules.
  alertSettings = new AlertSettingsSection({
    hass: () => this.current, snapshot: () => this.snapshot, messages: () => this.messages, language: () => this.locale.language,
    timeZone: () => profileTimeZone(this.current),
    openNode: nodeId => { this.showRecord(nodeId); }, showToast: text => this.showToast(text),
  }, this.alertRules);
  // The settings that open a native form: the Internet sensors, set with the sources of the
  // Internet access, and the point the network is watched from, set with the supervision.
  internetSetting = sourceSettingRow(() => this.openNativeOptions("wan", this.messages.source_settings.internet));
  observerSetting = sourceSettingRow(() => this.openNativeOptions("observer", this.messages.source_settings.observer));
  editEquipment = document.createElement("button");
  networkChanges = new NetworkChanges(() => this.current, () => this.snapshot?.change_entity_id, id=>!!id && !!this.snapshot?.nodes.some(node=>node.node_id===id), async subject => {
    // An equipment named by the Journal opens over the Journal: its record when the topology
    // holds it, else its inventory record.
    if (subject.node_id && this.snapshot?.nodes.some(n => n.node_id === subject.node_id)) return this.showRecord(subject.node_id);
    if (!subject.key) return false;
    this.networkInventory.localize(this.messages);
    return await this.networkInventory.openEquipment(subject.key) ?? false;
  }, () => this.snapshot?.alert_settings, change => this.alertSettings.save(change));
  // The notification of new devices is set with the others: from Discovery, its line opens that section.
  discoverySettings = new DiscoverySettings(() => this.current, (key, input, status) => void this.setNetworkControl(key, input, status),
    () => this.settingsLayout.open("alerts"));
  // The discovery settings shown as a window: a second set of the same controls.
  discoveryWindowSettings?: DiscoverySettings;
  // The settings window in view, if any: its controls follow the published settings.
  settingsWindow?: DialogShell;
  networkInventory = new NetworkInventory(() => this.current, () => this.showDiscoveryWindow(),
    (nodeId, tab) => this.showRecord(nodeId, tab), nodeId => this.snapshot?.nodes.find(node => node.node_id === nodeId),
  nodeId => (this.snapshot?.nodes ?? []).filter(node => node.parent_id === nodeId).length,
  request => this.removeEquipment(request), (text, follow) => this.showToast(text, follow),
  id => this.snapshot?.agents?.find(agent => agent.id === id)?.name);
  wifiInventory = new WifiInventory(() => this.current, (forms, count) => this.plural(forms, count));
  administration = document.createElement("div");
  // Configuration tab of the panel: the settings, apart from the actions of Administration.
  configuration = document.createElement("div");
  // Configuration › Supervision, first block: whether the network is watched, and from where.
  watching = document.createElement("section");
  controlStatus = document.createElement("p");
  // The line that asks every known device once more (see renderInterrogation).
  interrogation = interrogateRow(() => void this.interrogateNow());
  // Configuration › Network sources and Agents: their lines are those of the detail of the first page.
  sourceSettings = new SourceSettings({
    hass: () => this.current, snapshot: () => this.snapshot, messages: () => this.messages, language: () => this.locale.language,
    row: (item, victims) => isAgentSource(item.key) ? this.agentSourceRow(item, victims, () => this.openAgentsSection()) : this.sourceDetailRow(item, victims),
    needsLook: item => this.sourceNeedsLook(item),
  }, {presence: [this.wifiInventory.element], names: [this.interrogation.row], internet: [this.internetSetting.row]});
  agentSettings = new AgentSettings({
    hass: () => this.current, snapshot: () => this.snapshot, messages: () => this.messages, language: () => this.locale.language,
    listeners: () => this.sources.listeners, row: (item, victims) => this.sourceDetailRow(item, victims), read: () => this.refreshSources(),
  });
  lastPanelTab?: HTMLElement;
  journalButton = document.createElement("button");
  // Panel tabs of the network quality report and of the device inventory.
  qualityButton = document.createElement("button");
  qualityPage = document.createElement("div");
  configButton = document.createElement("button");
  // The switches of Configuration › Supervision; those of Discovery stand in its own component.
  networkControls = new Map<NetworkControlKey, {input: HTMLInputElement; caption: HTMLSpanElement; hint: HTMLElement}>();
  // Set once someone edits a field: published values then no longer overwrite the form.
  optionsSection = document.createElement("details");
  optionsTitle = document.createElement("summary");
  optionsHint = document.createElement("p");
  optionsLink = document.createElement("button");
  // Configuration › Display: the integration-wide animation switch.
  displaySection = document.createElement("details");
  displayTitle = document.createElement("summary");
  displayToggle = document.createElement("input");
  displayLabel = document.createElement("span");
  displayError = document.createElement("p");
  adminButton = document.createElement("button");
  deviceMaintenance = document.createElement("button");
  // Withdraws a declared intentional power off from the device detail.
  deviceSwitchedOff = document.createElement("button");
  switchedOffError = "";
  /** The block of the overview the record in view was opened from: closing it gives the focus back there. */
  openedIn?: OverviewBlock;
  diagramContentWidth = 0;
  diagramHostWidth = 0;
  moveButton = document.createElement("button");
  /** Set by the panel on its embedded views: the attachment dialog it shares with the equipment table. */
  attachSelection?: (nodeId: string) => void;
  explorer = new NetworkExplorer();
  networkMap = new NetworkMap();
  networkGraph = new NetworkGraph();
  sizing?: ResizeObserver;
  zoom = 1;
  // The schematic opens fitted to its stage; + and − then zoom from the fitted scale.
  diagramFit = true;
  diagramScaleNow = 1;
  diagramRows = false;
  // Re-applies the current scale when the stage changes size (path shown, panel resized).
  diagramReposition?: () => number;
  // Showing the schematic again (opening its view or tab) fits it afresh: a zoom chosen
  // earlier only lasts while the drawing stays on screen.
  diagramShown = false;
  diagramResize = new ResizeObserver(() => {
    const shown = !this.diagramViewport.hidden && this.diagramViewport.clientWidth > 0;
    if (shown && !this.diagramShown) {
      this.diagramFit = true;
      this.diagramFocusKey = "";
      console.debug("[ha_network_center] Schematic shown: fitted to its stage");
    }
    this.diagramShown = shown;
    if (this.diagramFit && shown) this.diagramReposition?.();
    // The columns and the rows of the panel's schematic spread over its stage: drawn again for another one.
    if (shown && this.hasAttribute("data-embedded") && !this.hidden) this.render();
    else this.diagramEdges?.();
  });
  /** Shows on which sides the schematic goes on beyond its stage. */
  diagramEdges?: () => boolean;
  diagramLegend = document.createElement("ul");
  diagramLegendKey = "";
  diagramViewport = document.createElement("div");
  diagramTrail = document.createElement("div");
  diagramFrame = document.createElement("div");
  diagramSurface = document.createElement("div");
  diagramRoot?: string;
  diagramBranch?: string;
  viewSettings = document.createElement("details");
  viewSettingsLabel = document.createElement("summary");
  fullView = document.createElement("button");
  /** Takes the view to the whole screen and back (the button above). */
  readonly fullScreen = new FullView(this, () => this.followFullView());
  diagramUpstream?: TopologyNode;
  diagramTools = document.createElement("div");
  diagramStage = document.createElement("div");
  diagramScale = document.createElement("output");
  diagramLabels = document.createElement("select");
  diagramPath = document.createElement("button");
  diagramPathStatus = document.createElement("span");
  showObserverPath = true;
  diagramQuery = "";
  detached = document.createElement("details");
  detachedKey = "";
  detachedOpen = false;
  mobileDiagramExpanded = new Set<string>();
  diagramCollapsed = new Set<string>();
  // Groups of end devices the reader unfolded in a drawing too tall for its stage.
  diagramUnfolded = new Set<string>();
  diagramUnfoldAll = false;
  /** What the bar holds for the schematic: folding or unfolding all its groups. */
  diagramLayoutControls: DrawingControl[] = [];
  diagramFocusKey = "";
  diagramKey = "";
  busy = false;
  // The window of the inconsistencies, while it is open: drawn again when the network says something else of them.
  inconsistencyList?: () => void;
  // The finding about the protection of a network just reviewed: its button keeps the focus through the redraw.
  findingFocus?: string;
  supervisionSettings = new SupervisionSettings({
    hass: () => this.current, connection: () => this.feed.connection, format: (message, values) => this.format(message, values),
  });
  thresholdSettings = new ThresholdSettings({
    hass: () => this.current, connection: () => this.feed.connection, format: (message, values) => this.format(message, values),
  });
  // Configuration: supervision, discovery, network sources, agents, alerts, thresholds, display.
  settingsLayout = new SettingsLayout({
    moved: step => this.syncPanelAddress({step}),
    hass: () => this.current, snapshot: () => this.snapshot, messages: () => this.messages,
    language: () => this.locale.language,
    timeZone: () => profileTimeZone(this.current),
    summary: section => this.settingsSummary(section),
    attention: section => section === "sources" ? this.sourcesNeedAttention() : section === "agents" && this.agentsNeedAttention(),
    shown: section => {
      this.readSources(section === "sources" || section === "agents");
      if (section === "sources") this.sourceSettings.unfoldTroubled();
    },
    drawAlerts: () => this.alertSettings.update(),
    openIntegration: () => this.optionsLink.click(),
    setAppearance: appearance => this.setAppearance(appearance),
    showToast: (text, follow) => this.showToast(text, follow),
  });
  // Administration: to do, equipment, maintenance and switch-offs, attachments, import and backup.
  adminWorkshop = new AdminWorkshop({
    moved: step => this.syncPanelAddress({step}),
    hass: () => this.current, snapshot: () => this.snapshot, messages: () => this.messages,
    language: () => this.locale.language,
    timeZone: () => profileTimeZone(this.current),
    plural: (forms, count) => this.plural(forms, count),
    openOptions: (target, title, saved, first) => { if (this.current) void this.panelOptions.open(this.current, target, title, this.messages, first, saved); },
    // From its line in the list of devices: the record, or its tracking and its reports; the line takes the focus back.
    openNode: (nodeId, tab) => { this.showRecord(nodeId, tab, tab !== undefined || this.adminWorkshop.listsDevice(nodeId)
      ? () => this.adminWorkshop.focusDevice(nodeId, tab === "tracking") : undefined); },
    quickMaintenance: ids => this.quickMaintenance(ids),
    setSwitchedOff: async (nodeId, enabled) => { await this.setSwitchedOff(nodeId, enabled); return !this.switchedOffError; },
    showToast: (text, follow) => this.showToast(text, follow),
    waitingNodeIds: () => this.waitingNodeIds(),
    openWaitingPlacement: ids => this.openWaitingPlacement(ids),
    openAccessPoints: questions => this.openAccessPoints(questions),
    openRadios: nodeId => this.openRadios(nodeId),
    openPlanFindings: () => this.openPlanFindings(),
    openAssignment: ids => this.declareReserved(ids),
    removeEquipment: request => this.removeEquipment(request),
    openPlacement: () => this.openPlacement(),
    devices: () => this.networkInventory,
    devicesRead: () => this.waitingWork.refresh(),
    openInconsistencies: () => this.showInconsistenciesWindow(),
    sourcesSummary: () => this.sourcesSummary(),
    sourcesNeedAttention: () => this.sourcesNeedAttention(),
    openSources: () => this.showSourcesWindow(),
    agentsSummary: () => this.agentSettings.troubles().join(" ; "),
    agentsNeedAttention: () => this.agentsNeedAttention(),
    openAgents: () => this.showAgentsWindow(),
    openAgentNetwork: (agent, network) => this.showAgentNetwork(agent, network),
    openAlerts: () => this.showAlertsWindow(),
    openNotifications: () => this.openHomeAssistantNotifications(),
    yaml: () => this.yamlTransfer.element,
    importFile: text => this.yamlTransfer.loadText(text),
  });
  // What the overview shows of Administration: its problems and its devices to sort.
  waitingWork = new WaitingWork({
    snapshot: () => this.snapshot, messages: () => this.messages, hass: () => this.current, language: () => this.locale.language,
    timeZone: () => profileTimeZone(this.current), workshop: () => this.adminWorkshop, devices: () => this.networkInventory,
    draw: () => {
      const overview = this.embeddedCards.get("overview");
      if (overview && !overview.hidden) overview.render();
    },
  });
  yamlTransfer = new YamlTransfer({
    hass: () => this.current, connection: () => this.feed.connection, busy: () => this.busy,
    setBusy: busy => { this.busy = busy; }, render: () => this.render(),
    format: (message, values) => this.format(message, values),
  });

  constructor(readonly manage = false, readonly fixedView?: TopologyView) {
    super();
    // The panel and the tabbed card open on the overview.
    this.navigation = new ViewNavigation(fixedView ?? "overview", this.navigationCards.map(card => card.view));
    const root = this.attachShadow({ mode: "open" });
    const style = document.createElement("style");
    style.textContent = panelStyleSheet;
    const heading = document.createElement("h2");
    heading.part.add("title");
    this.buildFilters();
    const nav = this.buildNavigation();
    this.buildDiagram();
    this.buildInspector();
    this.buildHeader(root, style, heading, nav);
    this.buildWorkspace(root);
    bindScrollbars(root);
    this.buildPanelPages(root);
  }

  config: CardOptions = {};

  /** A single-view card: its header is a title unless the configuration asks for more. */
  get soberHeader() { return !this.manage && !!this.fixedView && this.fixedView !== "overview"; }

  setConfig(config: CardOptions) {
    if (!this.manage) {
      // Lovelace shows a configuration error card for what a card cannot read.
      const invalid = cardConfigError(config);
      if (invalid) {
        const locale = topologyLocale(document.documentElement.lang || navigator.language);
        throw new Error(cardConfigMessage(locale.messages, invalid));
      }
      const refreshHistory = this.incidentPaging.state === "resolved"
        && (this.config.root !== config.root || this.incidentSeverity.value !== (config.severity ?? ""));
      if (this.config.root !== config.root) { this.diagramRoot = config.root; this.diagramBranch = undefined; }
      this.config = {...config,max_neighbors: Number.isInteger(config.max_neighbors) && config.max_neighbors! > 0 ? Math.min(100,config.max_neighbors!) : undefined};
      // A Wi-Fi card can open on the weakest signals; the reader still changes the order in the view.
      this.wifiSort = config.sort_by === "signal" ? "signal" : "name";
      this.dataset.density = config.density ?? "auto";
      this.toggleAttribute("data-no-badges",config.show_badges===false);
      this.toggleAttribute("data-no-traffic",config.animate_traffic===false);
      this.toggleAttribute("data-no-status",config.animate_status===false);
      this.toggleAttribute("data-no-navigation",config.animate_navigation===false);
      this.applySizing();
      this.cardHeader.hidden = config.show_header === false;
      this.statusFilter.value = config.status ?? "";
      this.incidentSeverity.value = config.severity ?? "";
      // The history is read for the branch and the severity the card has now.
      if (refreshHistory) { this.incidentPaging.offset = 0; void this.loadIncidentHistory(); }
      this.diagramLabels.value = config.labels ?? "name";
      this.toggleAttribute("data-compact", !!config.compact);
      // The overview card carries the illustrated header with the network status. The
      // other cards open with their title alone; `illustration` and
      // `show_network_status` bring the rest back.
      this.cardHeader.classList.toggle("plain", config.illustration === false || (this.soberHeader && config.illustration !== true));
      this.cardHeader.classList.toggle("sober", this.soberHeader && config.illustration !== true && config.show_network_status !== true);
      // A Home Assistant colour name from the ui_color selector maps to its theme
      // variable; any other value is used as a CSS colour.
      const accent = config.accent_color?.trim();
      if (accent) this.style.setProperty("--network-center-accent",
        /^[a-z][a-z-]*$/.test(accent) ? `var(--${accent}-color)` : accent);
      else this.style.removeProperty("--network-center-accent");
      this.style.removeProperty("--nc-on-accent");
      this.toggleAttribute("data-all-status-labels", config.status_labels === "all_devices");
      this.applyMotion();
      this.diagramKey = "";
      this.render();
    }
  }

  // The overview is a stack of blocks: it names no rows, so that a sections view lets it
  // grow with its content. Lists and drawings ask for a height and scroll inside it.
  getGridOptions(): {columns: number; rows?: number; min_columns: number; min_rows: number} {
    const compact = this.fixedView === "conflicts" || this.fixedView === "incidents";
    if (!this.fixedView || this.fixedView === "overview") return {columns:12, min_columns:3, min_rows:4};
    return {columns:compact ? 6 : 12, rows:compact ? 5 : 8, min_columns:3, min_rows:compact ? 3 : 4};
  }

  // Lovelace names the layout that holds the card. A sections view ("grid") fixes the
  // height of a card from its rows: those of its configuration, or else the ones the card
  // asks for above. The card then has a height to fill, whether or not its rows were typed.
  private cardLayout?: string;
  get layout() { return this.cardLayout; }
  set layout(value: string | undefined) {
    if (value === this.cardLayout) return;
    this.cardLayout = value;
    if (this.manage) return;
    const sized = this.hasAttribute("data-sized");
    this.applySizing();
    if (sized !== this.hasAttribute("data-sized") && this.isConnected) {
      console.debug("[ha_network_center] Card height follows its layout: sized=%s", !sized);
      this.diagramKey = "";
      this.render();
    }
  }

  /** Marks the card whose height Lovelace fixes: it fills that height and scrolls inside it. */
  applySizing() {
    const rows = this.config.grid_options?.rows;
    // On the whole screen a card has the height of the screen to fill, whatever its rows.
    this.toggleAttribute("data-sized", (this.fullScreen.shown && !this.hasAttribute("data-embedded")) || typeof rows === "number"
      || (this.cardLayout === "grid" && rows !== "auto" && typeof this.getGridOptions().rows === "number"));
  }

  /** The view took the whole screen or left it: its height is another one, and its button says the way back. */
  followFullView() {
    if (!this.manage && !this.hasAttribute("data-embedded")) this.applySizing();
    this.diagramKey = "";
    this.render();
    this.fullView.focus({preventScroll:true});
  }

  getCardSize() { return Math.ceil((this.offsetHeight || (this.getGridOptions().rows ?? 8) * 64) / 50); }

  get messages() { return this.locale.messages; }

  format(message: string, values: Record<string, string | number>) {
    return formatTopologyMessage(message, this.locale.language, values);
  }

  private catalogHass?: TopologyHass;
  /** True while the reader's language is on its way: the latest hass is applied once it is there. */
  private awaitCatalog(value: TopologyHass) {
    const pending = topologyCatalogPending(value.language);
    if (!pending) return false;
    const waiting = !!this.catalogHass;
    this.catalogHass = value;
    // Before its first hass the view is drawn in English: it stays out of sight until its language is there.
    if (!this.current) this.toggleAttribute("data-language-pending", true);
    if (!waiting) void pending.then(() => {
      const latest = this.catalogHass;
      this.catalogHass = undefined;
      this.removeAttribute("data-language-pending");
      if (latest) this.hass = latest;
    });
    return true;
  }

  set hass(value: TopologyHass) {
    if (this.awaitCatalog(value)) return;
    // The 12 or 24 hours of the reader's profile; a change draws the times again.
    followTopologyTimeFormat(value.locale?.time_format);
    followTopologyTimeZone(value);
    const timeFormatChanged = !!this.current && this.current.locale?.time_format !== value.locale?.time_format;
    const previousLocale = this.locale.language;
    if (value.language !== this.current?.language) this.locale = topologyLocale(value.language);
    if (this.current && this.current.connection !== value.connection) {
      for (const card of this.embeddedCards.values()) card.remove();
      this.embeddedCards.clear();
      this.recordHost?.remove();
      this.recordHost = undefined;
    }
    const previousLines = this.snapshot?.wan?.line_entities?.map(id => this.current?.states?.[id]);
    const zoneChanged = this.current?.locale?.time_zone !== value.locale?.time_zone || this.current?.config?.time_zone !== value.config?.time_zone;
    this.current = value;
    if (this.manage) {
      if (zoneChanged && this.changesArea.isConnected && !this.changesArea.hidden) this.networkChanges.update(this.messages,true);
      this.networkChanges.observe();
    }
    for (const card of this.embeddedCards.values()) card.hass = value;
    if (this.recordHost) this.recordHost.hass = value;
    if (this.view === "administration") this.adminWorkshop.followStates();
    // Line measurements are read from Home Assistant directly; refresh open Internet details.
    if (this.selection === "wan" && this.snapshot?.wan?.line_entities?.some((id,i) => value.states?.[id] !== previousLines?.[i]))
      this.renderInternetDetails();
    if ((previousLocale !== this.locale.language || timeFormatChanged) && value.connection === this.feed.connection) {
      console.debug("[ha_network_center] Updated the interface locale", this.locale.language);
      this.render();
    }
    this.connect();
  }

  readonly sizePanel = () => {
    const viewport = window.visualViewport;
    const top = Math.max(0,this.getBoundingClientRect().top - (viewport?.offsetTop ?? 0));
    this.style.setProperty("--panel-height", Math.max(1,Math.floor((viewport?.height ?? innerHeight)-top))+"px");
  };

  /**
   * A Lovelace card draws its surface in Home Assistant's own ha-card, so that themes,
   * card-mod and the other tools that style cards reach it like any native card. The
   * sidebar panel and the views it embeds are not cards: they keep their own surface.
   * The frame inside the card scrolls, so a layer a theme paints on the card stays in place.
   */
  wrapInCard() {
    const root = this.shadowRoot!;
    const surface = document.createElement("ha-card");
    const frame = document.createElement("div");
    frame.className = "card-frame";
    frame.append(...[...root.children].filter(child => child === this.cardHeader || child.localName === "nav" || child === this.workspace));
    surface.append(frame);
    root.querySelector("style")!.after(surface);
    this.cardSurface = surface;
    this.toggleAttribute("data-card", true);
    console.debug("[ha_network_center] Drew the card in a native card surface");
  }

  connectedCallback() {
    if (!this.manage && !this.cardSurface && !this.hasAttribute("data-embedded")) this.wrapInCard();
    if (this.manage) {
      // An address naming a view (a bookmark, a reload, Back after leaving the panel)
      // opens that view instead of the overview.
      const requested = this.navigation.fromAddress();
      if (requested) {
        this.navigation.go(requested.view);
        this.settlePlace(requested, true);
      }
      this.panelPath = location.pathname;
      window.addEventListener("popstate", this.followPanelAddress);
      window.addEventListener("location-changed", this.followPanelNavigation);
      this.sizePanel();
      window.addEventListener("resize",this.sizePanel);
      window.visualViewport?.addEventListener("resize",this.sizePanel);
    }
    if (typeof ResizeObserver !== "undefined") {
      this.sizing = new ResizeObserver(() => {
        if (this.hidden) return;
        if (this.manage) { this.sizePanel(); this.revealPanelTab(); }
        const width = Math.round(this.diagramViewport.parentElement!.getBoundingClientRect().width);
        this.positionInspector();
        // The record's footer keeps one row at any width.
        this.syncRecordFooter();
        this.fitRecord();
        if (this.view === "infrastructure") fitColumn(this.list);
        if (width === this.diagramHostWidth) return;
        this.diagramHostWidth = width;
        this.render();
      });
      this.sizing.observe(this);
      this.sizing.observe(this.diagramViewport.parentElement!);
      // The header, the path, the tabs and the commands of a record leave it more or less room.
      for (const part of this.detailRegion.children) if (part !== this.detailContent) this.sizing.observe(part);
    }
    // The schematic refits when its viewport resizes, only while the element is in the page.
    this.diagramResize.observe(this.diagramViewport);
    window.addEventListener(sharedSelectionEvent, this.followSharedSelection);
    this.connect();
    this.render();
  }

  disconnectedCallback() {
    window.removeEventListener(sharedSelectionEvent, this.followSharedSelection);
    this.equipmentDiagnostic.reset();
    this.equipmentLife.reset();
    this.panelOptions.close();
    this.fullScreen.leave();
    window.removeEventListener("popstate", this.followPanelAddress);
    window.removeEventListener("location-changed", this.followPanelNavigation);
    this.navigation.forgetAddress();
    this.places.forget();
    window.removeEventListener("resize",this.sizePanel);
    window.visualViewport?.removeEventListener("resize",this.sizePanel);
    this.sizing?.disconnect();
    this.diagramResize.disconnect();
    this.networkMap.disconnect();
    this.networkGraph.disconnect();
    this.sizing = undefined;
    this.waitingWork.stop();
    this.feed.stop();
  }

  // A closed Administration section still says whether something needs doing there.
  plural(forms: PluralForms, count: number) {
    const form = pluralText(forms, this.locale.language, count);
    return fillText(form, {count: count.toLocaleString(this.locale.language)});
  }

  // Back and Forward: open the view the restored address names, without a new step.
  readonly followPanelAddress = () => {
    const place = this.navigation.addressed();
    if (place && !this.closeWindowForBack()) this.followPlace(place, false);
  };

  // Home Assistant went to an address of the panel while the panel is open (the link of a
  // notification): the view it names, then the record it names. An address of another page
  // says nothing here. Before the first revision, that revision reads the address. A
  // record with unsaved changes asks what becomes of them first, then the address goes on.
  panelPath = "";
  readonly followPanelNavigation = () => {
    if (location.pathname !== this.panelPath) return;
    const place = this.navigation.fromAddress();
    if (!place && !new URLSearchParams(location.search).get("equipment")) return;
    const address = location.href;
    this.networkInventory.leaveRecord(() => {
      const follow = () => {
        // Answered later, an address the reader has left meanwhile is followed no more.
        if (location.href !== address) return;
        if (place) this.followPlace(place, true);
        if (this.snapshot) this.openAddressedEquipment(this.snapshot);
      };
      // The record in view gives way to the one the address names.
      const record = this.recordHost?.selection ? this.recordHost : undefined;
      if (record) record.leaveRecord(() => { record.closeRecord(); follow(); }); else follow();
    });
  };

  readonly followSharedSelection = (event: Event) => {
    const detail = (event as CustomEvent<{node_id?: string; source?: unknown}>).detail;
    if (!this.config.share_selection || detail?.source === this || !detail?.node_id) return;
    this.adoptSelection(detail.node_id);
  };

  renderedView?: string;
}
