// The line of tools of the Wi-Fi view. In the panel it holds everything the tab offers, at the same
// place whatever it shows: the clients, the networks or the advice first, then what goes with each. Beside the
// clients stand those with a weak signal, the search, the display settings and the order; beside the
// advice, where the analysis of the channels stands, its hourly switch and its command. A Lovelace
// card keeps its own filters above its list: the line then holds the weak signals and the order.

interface LanTopologyView {
  arrangeWifi: typeof lanTopologyArrangeWifi;
  wifiAnalysisTools: typeof lanTopologyWifiAnalysisTools;
  wifiSearchIsShort: typeof lanTopologyWifiSearchIsShort;
  holdWifiPlace: typeof lanTopologyHoldWifiPlace;
}

LanTopologyView.prototype.arrangeWifi = lanTopologyArrangeWifi;
LanTopologyView.prototype.wifiAnalysisTools = lanTopologyWifiAnalysisTools;
LanTopologyView.prototype.wifiSearchIsShort = lanTopologyWifiSearchIsShort;
LanTopologyView.prototype.holdWifiPlace = lanTopologyHoldWifiPlace;

/** A button of the line: its icon, and its words. */
function toolButton(key: string, icon = ""): {button: HTMLButtonElement; words: HTMLElement} {
  const button = document.createElement("button"), words = document.createElement("span");
  button.type = "button";
  button.className = "view-tool";
  button.dataset.tool = key;
  if (icon) {
    const image = document.createElement("ha-icon");
    image.setAttribute("icon", icon);
    image.setAttribute("aria-hidden", "true");
    button.append(image);
  }
  button.append(words);
  return {button, words};
}

/** The controls of the line. They are built once: what has the focus keeps it through every revision. */
class WifiBar {
  readonly element = document.createElement("div");
  readonly lead = document.createElement("div");
  readonly rest = document.createElement("div");
  readonly modes = document.createElement("div");
  readonly clients = document.createElement("button");
  readonly networks = document.createElement("button");
  readonly advice = document.createElement("button");
  readonly weak = toolButton("weak");
  readonly order = toolButton("order", "mdi:sort");
  readonly run = toolButton("analyse", "mdi:radar");
  readonly state = document.createElement("span");
  readonly hourly = document.createElement("label");
  readonly hourlyWords = document.createElement("span");
  readonly hourlySwitch = document.createElement("button");
  /** What the three levels of a signal mean: in the display settings of the panel, under the line of a card. */
  readonly legend = document.createElement("p");

  constructor() {
    this.element.className = "view-tools wifi-bar";
    this.lead.className = "view-tools-lead";
    this.rest.className = "view-tools-rest";
    this.modes.className = "view-switch wifi-modes";
    this.modes.setAttribute("role", "group");
    for (const [mode, choice] of [["clients", this.clients], ["networks", this.networks], ["advice", this.advice]] as const) {
      choice.type = "button";
      choice.dataset.wifiMode = mode;
      this.modes.append(choice);
    }
    this.weak.button.classList.add("wifi-weak");
    this.state.className = "analysis-state";
    this.hourly.className = "analysis-hourly";
    this.hourlySwitch.type = "button";
    this.hourlySwitch.className = "nc-switch";
    this.hourlySwitch.dataset.tool = "hourly";
    this.hourlySwitch.setAttribute("role", "switch");
    this.hourly.append(this.hourlyWords, this.hourlySwitch);
    this.legend.className = "wifi-legend";
    this.element.append(this.lead, this.rest);
  }

  /** What each side of the line holds, in this order; an empty side leaves no room behind. */
  hold(lead: readonly HTMLElement[], rest: readonly HTMLElement[]) {
    for (const [place, wanted] of [[this.lead, lead], [this.rest, rest]] as const) {
      keepChildren(place, wanted);
      place.hidden = !wanted.length;
    }
    this.element.hidden = !lead.length && !rest.length;
  }
}

/** Beside the controls of a narrow panel, the search has no room for its whole sentence. */
function lanTopologyWifiSearchIsShort(this: LanTopologyView): boolean {
  return this.view === "wifi" && this.hasAttribute("data-embedded") && getComputedStyle(this.workspace).getPropertyValue("--wide-inspector").trim() !== "1";
}

/**
 * Draws the line of tools for the clients in view, for the networks or for the advice, and puts the filters of the view where they belong.
 * `all` are the clients a filter may bring back: the order stays offered for them, so that no filter moves the controls beside it.
 */
function lanTopologyArrangeWifi(this: LanTopologyView, shown: TopologyNode[], all: readonly TopologyNode[] = shown) {
  const bar = this.wifiBar, m = this.messages, words = m.link, language = this.locale.language;
  const panel = this.hasAttribute("data-embedded"), narrow = this.wifiSearchIsShort(), advice = panel && this.wifiMode === "advice";
  // Over the networks and over the advice, what goes with the clients leaves the line.
  const list = !panel || this.wifiMode === "clients";
  const active = (this.list.getRootNode() as ShadowRoot | Document).activeElement as HTMLElement | null, focused = bar.element.contains(active) ? active : null;
  if (panel && !this.viewSettings.childElementCount) {
    // In the panel the filters open as a menu of the line, like those of a drawing.
    const body = document.createElement("div");
    this.viewSettings.className = "view-settings fold-menu";
    body.className = "fold-menu-body";
    body.append(this.deviceControls, bar.legend);
    this.viewSettings.append(this.viewSettingsLabel, body);
    bindFoldAsMenu(this.viewSettings, () => true);
    this.list.parentElement!.prepend(bar.element);
  } else if (!panel && !bar.element.isConnected) this.list.before(bar.element, bar.legend);
  bar.element.toggleAttribute("data-narrow", narrow);

  if (panel) {
    const w = m.wifi_advice, todo = adviceToDo(this.advice.answer), settle = networksToSettle(this.snapshot?.wifi_networks);
    bar.modes.setAttribute("aria-label", m.plan.mode_label);
    bar.clients.textContent = w.mode_clients;
    bar.networks.textContent = m.wifi_networks.mode + (settle ? " (" + settle.toLocaleString(language) + ")" : "");
    bar.advice.textContent = w.mode + (todo ? " (" + todo.toLocaleString(language) + ")" : "");
    for (const [mode, choice] of [["clients", bar.clients], ["networks", bar.networks], ["advice", bar.advice]] as const) {
      choice.setAttribute("aria-pressed", String(this.wifiMode === mode));
      choice.onclick = () => {
        if (this.wifiMode === mode) return;
        this.wifiMode = mode;
        this.advice.refused = false;
        console.debug("[ha_network_center] Wi-Fi view changed: mode=%s", mode);
        this.list.scrollTop = 0;
        this.render();
      };
    }
  }

  const weak = shown.filter(node => node.link_quality?.signal_level === "weak").length;
  const measured = all.some(node => node.link_quality?.signal_dbm != null);
  if (!weak && list) this.wifiWeakOnly = false;
  bar.weak.words.textContent = this.format(pluralText(pluralForms(words, narrow ? "weak_short" : "weak"), language, weak), {count: weak});
  // The short words leave the signal out: they are read aloud whole.
  bar.weak.button.setAttribute("aria-label", this.format(pluralText(pluralForms(words, "weak"), language, weak), {count: weak}));
  bar.weak.button.setAttribute("aria-pressed", String(this.wifiWeakOnly));
  bar.weak.button.onclick = () => {
    this.wifiWeakOnly = !this.wifiWeakOnly;
    this.render();
  };
  // Without a signal to compare, the order is the one the card was given.
  if (!measured && list) this.wifiSort = this.config.sort_by === "signal" ? "signal" : "name";
  const order = this.wifiSort === "signal" ? words.order_signal : words.order_name, sorted = this.format(words.sort_by, {order});
  bar.order.words.textContent = narrow ? sentenceStart(order, language) : sorted;
  bar.order.button.setAttribute("aria-label", sorted);
  bar.order.button.onclick = () => {
    this.wifiSort = this.wifiSort === "signal" ? "name" : "signal";
    this.render();
  };
  const limits = this.snapshot?.thresholds;
  bar.legend.hidden = !measured || !limits || !list;
  if (limits) bar.legend.textContent = this.format(words.legend, {good: dbmText(language, limits.signal_good_dbm), fair: dbmText(language, limits.signal_fair_dbm)});

  if (!list) this.viewSettings.open = false;
  if (panel) this.labelViewSettings(narrow ? "icon" : "menu", [this.statusFilter.value, this.placementFilter].filter(Boolean).length);
  const analysis = advice ? this.snapshot?.channel_analysis : undefined;
  if (analysis) this.wifiAnalysisTools(analysis, narrow);
  const settings = panel ? [this.search, this.viewSettings] : [];
  if (list) bar.hold([...(panel ? [bar.modes] : []), ...(weak ? [bar.weak.button] : [])], [...settings, ...(measured ? [bar.order.button] : [])]);
  else if (!analysis) bar.hold([bar.modes], []);
  else bar.hold([bar.modes, ...(narrow ? [bar.run.button] : [])], [...(bar.state.textContent ? [bar.state] : []), bar.hourly, ...(narrow ? [] : [bar.run.button])]);
  // Moved from one side of the line to the other, a control keeps the focus; one that left gives it to the mode in view.
  if (focused && !focused.matches(":focus")) (focused.isConnected ? focused : !list ? advice ? bar.advice : bar.networks : panel ? bar.clients : bar.order.button).focus({preventScroll: true});
}

/** Where the analysis of the channels stands, whether it is made every hour, and the command that makes one now. */
function lanTopologyWifiAnalysisTools(this: LanTopologyView, analysis: NonNullable<Snapshot["channel_analysis"]>, narrow: boolean) {
  const bar = this.wifiBar, w = this.messages.channels, {asking, askRefused} = this.advice;
  const {text, tone, role} = analysisState(this.messages, this.locale.language, analysis, askRefused, seconds => this.nearMoment(seconds));
  bar.state.textContent = text;
  bar.state.dataset.tone = tone;
  if (role) bar.state.setAttribute("role", role); else bar.state.removeAttribute("role");
  bar.hourlyWords.textContent = w.hourly;
  bar.hourly.title = w.hourly_hint;
  bar.hourlySwitch.setAttribute("aria-label", w.hourly);
  bar.hourlySwitch.setAttribute("aria-checked", String(analysis.hourly));
  bar.hourlySwitch.onclick = () => {
    const value = bar.hourlySwitch.getAttribute("aria-checked") !== "true";
    // It shows the answer it was given until the snapshot follows.
    bar.hourlySwitch.setAttribute("aria-checked", String(value));
    void this.askAnalysis(value);
  };
  // An analysis under way, or no listener to make one, leaves the command in place with its reason.
  const waiting = analysis.ends != null || !analysis.ready;
  bar.run.words.textContent = narrow ? w.run_short : w.run;
  bar.run.button.setAttribute("aria-label", w.run);
  bar.run.button.title = !analysis.ready && analysis.ends == null ? w.not_ready : "";
  bar.run.button.setAttribute("aria-disabled", String(waiting || asking));
  bar.run.button.onclick = () => { if (!waiting && !this.advice.asking) void this.askAnalysis(); };
}

/**
 * Holds a client at its height while the list is drawn again: beside its record the list is
 * narrower and its tiles find other places, and so they do once the record closes. Returns what
 * puts the tile back; the tile is the selected one, else the one whose record is closing.
 */
function lanTopologyHoldWifiPlace(this: LanTopologyView): () => void {
  const tile = (id: string | undefined) => id ? this.list.querySelector<HTMLElement>(`.wifi-tile[data-live-node="${CSS.escape(id)}"]`) : null;
  const held = tile(this.selection) ?? this.list.querySelector<HTMLElement>('.wifi-tile[aria-pressed="true"]');
  const id = held?.dataset.liveNode, before = held?.getBoundingClientRect().top;
  const places = [this.list, this.workspace].map(element => [element, element.scrollTop] as const);
  return () => {
    const after = tile(id)?.getBoundingClientRect().top;
    const scroller = scrollerAmong([this.list, this.workspace, this]) ?? this.list;
    if (before !== undefined && after !== undefined) scroller.scrollTop += after - before;
    else for (const [element, place] of places) if (element.scrollTop !== place) element.scrollTop = place;
  };
}
