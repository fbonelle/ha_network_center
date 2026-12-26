// Panel settings: display, network controls, sources, supervision, maintenance and intentional power off.

interface LanTopologyView {
  applyMotion: typeof lanTopologyApplyMotion;
  contrastOnAccent: typeof lanTopologyContrastOnAccent;
  setAppearance: typeof lanTopologySetAppearance;
  setAnimations: typeof lanTopologySetAnimations;
  filterSourceControls: typeof lanTopologyFilterSourceControls;
  loadSourceControls: typeof lanTopologyLoadSourceControls;
  setListenerRadio: typeof lanTopologySetListenerRadio;
  renderNetworkControls: typeof lanTopologyRenderNetworkControls;
  renderSourceSettings: typeof lanTopologyRenderSourceSettings;
  readSourceCounts: typeof lanTopologyReadSourceCounts;
  setNetworkControl: typeof lanTopologySetNetworkControl;
  interrogateNow: typeof lanTopologyInterrogateNow;
  nearMoment: typeof lanTopologyNearMoment;
  renderInterrogation: typeof lanTopologyRenderInterrogation;
  renderSupervisionSettings: typeof lanTopologyRenderSupervisionSettings;
  renderDisplaySettings: typeof lanTopologyRenderDisplaySettings;
  setSwitchedOff: typeof lanTopologySetSwitchedOff;
  askAccessPointAgain: typeof lanTopologyAskAccessPointAgain;
  takeReportedName: typeof lanTopologyTakeReportedName;
  renderMaintenance: typeof lanTopologyRenderMaintenance;
}

LanTopologyView.prototype.applyMotion = lanTopologyApplyMotion;
LanTopologyView.prototype.contrastOnAccent = lanTopologyContrastOnAccent;
LanTopologyView.prototype.setAppearance = lanTopologySetAppearance;
LanTopologyView.prototype.setAnimations = lanTopologySetAnimations;
LanTopologyView.prototype.filterSourceControls = lanTopologyFilterSourceControls;
LanTopologyView.prototype.loadSourceControls = lanTopologyLoadSourceControls;
LanTopologyView.prototype.setListenerRadio = lanTopologySetListenerRadio;
LanTopologyView.prototype.renderNetworkControls = lanTopologyRenderNetworkControls;
LanTopologyView.prototype.renderSourceSettings = lanTopologyRenderSourceSettings;
LanTopologyView.prototype.readSourceCounts = lanTopologyReadSourceCounts;
LanTopologyView.prototype.setNetworkControl = lanTopologySetNetworkControl;
LanTopologyView.prototype.interrogateNow = lanTopologyInterrogateNow;
LanTopologyView.prototype.nearMoment = lanTopologyNearMoment;
LanTopologyView.prototype.renderInterrogation = lanTopologyRenderInterrogation;
LanTopologyView.prototype.renderSupervisionSettings = lanTopologyRenderSupervisionSettings;
LanTopologyView.prototype.renderDisplaySettings = lanTopologyRenderDisplaySettings;
LanTopologyView.prototype.setSwitchedOff = lanTopologySetSwitchedOff;
LanTopologyView.prototype.askAccessPointAgain = lanTopologyAskAccessPointAgain;
LanTopologyView.prototype.takeReportedName = lanTopologyTakeReportedName;
LanTopologyView.prototype.renderMaintenance = lanTopologyRenderMaintenance;

// Status bubbles move unless this card turns animations off or Administration
// turned them off for the whole integration.
function lanTopologyApplyMotion(this: LanTopologyView) {
  this.toggleAttribute("data-no-animation",
    this.config?.animations === false || this.snapshot?.display?.animations === false);
  // Colours: the integration's own, or the Home Assistant theme's; a card colour wins over both.
  const appearance = this.snapshot?.display?.appearance === "home_assistant" ? "home_assistant" : "integration";
  if (this.getAttribute("data-appearance") !== appearance || !this.style.getPropertyValue("--nc-on-accent")) {
    this.setAttribute("data-appearance", appearance);
    requestAnimationFrame(() => this.contrastOnAccent());
  }
}

/**
 * Text on the accent colour: dark on a light accent, white on a dark one, so a filled button
 * stays readable whatever colour the theme or the card chose (WCAG relative luminance).
 */
function lanTopologyContrastOnAccent(this: LanTopologyView) {
  const probe = document.createElement("span");
  probe.style.cssText = "position:absolute;visibility:hidden;color:var(--topology-accent)";
  this.shadowRoot?.append(probe);
  const [r, g, b] = (getComputedStyle(probe).color.match(/[\d.]+/g) ?? ["0", "0", "0"]).slice(0, 3).map(Number);
  probe.remove();
  const channel = (value: number) => { const c = value / 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; };
  const luminance = 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
  // Black wins when it reaches a higher contrast than white against the accent.
  this.style.setProperty("--nc-on-accent", (luminance + 0.05) / 0.05 > 1.05 / (luminance + 0.05) ? "rgb(0 0 0 / 87%)" : "#fff");
}

async function lanTopologySetAppearance(this: LanTopologyView, appearance: "integration" | "home_assistant") {
  const hass = this.current;
  if (!hass) return;
  try {
    await hass.callWS({type: "ha_network_center/set_display", appearance});
    console.debug("[ha_network_center] Colours confirmed: appearance=%s", appearance);
  } catch (error) {
    if (hass.connection === this.feed.connection) {
      console.warn("[ha_network_center] Colours change failed: code=%s", requestErrorCode(error));
      this.showToast(this.messages.display_change_failed);
    }
  }
}

async function lanTopologySetAnimations(this: LanTopologyView, enabled: boolean) {
  const hass = this.current;
  if (!hass) return;
  this.displayError.textContent = "";
  try {
    await hass.callWS({type: "ha_network_center/set_display", animations: enabled});
    console.debug("[ha_network_center] Display preference confirmed", enabled);
  } catch (error) {
    if (hass.connection === this.feed.connection) {
      console.warn("[ha_network_center] Display preference change failed: code=%s", requestErrorCode(error));
      this.displayToggle.checked = !enabled;
      this.displayError.textContent = this.messages.display_change_failed;
    }
  }
}

function lanTopologyFilterSourceControls(this: LanTopologyView) {
  const term = this.sourceSearch.value.trim().toLocaleLowerCase();
  const matches = (element: Element | null) => !!element?.textContent?.toLocaleLowerCase().includes(term);
  for (const group of this.sourceControlsBody.querySelectorAll("fieldset")) {
    for (const label of group.querySelectorAll("label")) {
      // The listeners of a source are searched with it, and shown or hidden with it.
      const listeners = label.nextElementSibling?.matches(".source-listeners") ? label.nextElementSibling as HTMLElement : null;
      label.hidden = !(matches(label) || matches(listeners));
      if (listeners) listeners.hidden = label.hidden;
    }
    group.hidden = !group.querySelector("label:not([hidden])");
  }
  for (const block of this.sourceControlsBody.querySelectorAll<HTMLElement>(".source-absent")) block.hidden = !matches(block);
  this.sourceEmpty.replaceChildren();
  if (term && !this.sourceControlsBody.querySelector("label:not([hidden]), .source-absent:not([hidden])")) {
    this.sourceEmpty.append(this.messages.panel_tasks.no_results+" · "+this.sourceSearch.value+" ",
      inventoryButton(this.messages.panel_tasks.clear,()=>{this.sourceSearch.value="";this.filterSourceControls();this.sourceSearch.focus();}));
  }
}

async function lanTopologyLoadSourceControls(this: LanTopologyView, change?:{key:string; enabled:boolean}) {
  if (!this.current) return;
  this.sourceFeedback.replaceChildren();
  this.sourceControlsBody.inert = true;
  try {
    const rows = await this.current.callWS<{key:string;name:string;enabled:boolean;native:boolean;provides:(keyof TopologyMessages["source_capabilities"])[];state:"used"|"available"|"unavailable";listeners?:ListenerRow[];health?:Omit<SourceRow, "key"|"name"|"native"|"provides">}[]>({
      type:"ha_network_center/network_sources",...(change ? {change} : {})});
    // Integrations are named as Home Assistant names them, from their manifests; the Wi-Fi
    // listeners are a source of this integration, named in the reader's language.
    await learnIntegrationNames(this.current, this.messages, rows.filter(row => !row.native).map(row => row.key));
    this.sourceControlsBody.replaceChildren();
    // The listeners are a source of their own: without any listener there is nothing to turn on or off.
    const absent = (row: {key: string; listeners?: ListenerRow[]}) => row.key === "wifi_listener" && !row.listeners?.length;
    this.sourceCounts = {enabled: rows.filter(row => row.enabled && row.state !== "unavailable").length,
      unavailable: rows.filter(row => row.state === "unavailable" && !absent(row)).length};
    this.renderSourceSettings();
    for (const category of ["used","native","available","unavailable"] as const) {
      const group = document.createElement("fieldset"), legend = document.createElement("legend");
      legend.textContent = this.messages.workflow[category];
      group.append(legend);
      for (const row of rows.filter(r=>!absent(r) && (r.native ? category==="native" : category===r.state))) {
        const label = document.createElement("label"), input = document.createElement("input");
        label.className = "display-switch";
        input.type = "checkbox"; input.checked = row.enabled;
        input.dataset.source = row.key;
        input.onchange = () => {
          const enabled=input.checked;
          input.checked=row.enabled;
          void this.loadSourceControls({key:row.key,enabled});
        };
        const name = networkSourceName(this.messages, this.current, row);
        input.setAttribute("aria-label",this.messages.panel_tasks.use_source+" · "+name);
        // The group legend already states whether the source is used.
        label.append(input,name);
        const description = document.createElement("small");
        description.textContent = row.provides.map(key=>this.messages.source_capabilities[key]).join(" · ");
        label.append(description);
        // Why a source that is turned on fails or says nothing; the listeners say it themselves, one by one.
        if (row.health && row.enabled && row.key !== "wifi_listener") {
          const trouble = sourceTrouble(this.messages, this.locale.language, {key: row.key, name, state: row.health.state, row: {...row, ...row.health}});
          if (trouble) {
            const said = document.createElement("small");
            said.toggleAttribute("data-attention", sourceFails(row.health.state));
            said.textContent = trouble;
            label.append(said);
          }
        }
        group.append(label);
        // Each listener has its block under the switch; the switch says how many need attention.
        const listeners = row.listeners ?? [];
        if (listeners.length) {
          const check = listenersToCheck(this.messages, this.locale.language, listeners);
          if (check && row.enabled) {
            const attention = document.createElement("small");
            attention.dataset.attention = "";
            attention.textContent = check;
            label.append(attention);
          }
          const blocks = document.createElement("div");
          blocks.className = "source-listeners";
          // A listener may be told the declared radio to follow, among those of the bands it hears.
          const nodes = this.snapshot?.nodes ?? [];
          blocks.append(...listeners.map(listener => listenerBlock(this.messages, this.locale.language, listener,
            followableRadios(this.messages, this.locale.language, nodes, listener.bands ?? []),
            row.enabled ? (bssid, list) => void this.setListenerRadio(listener, bssid, list) : undefined, this.snapshot?.version)));
          group.append(blocks);
        }
      }
      // A group left without a source (the listeners alone, none being installed) is not drawn.
      if (group.querySelector("label")) this.sourceControlsBody.append(group);
    }
    // No listener is installed: the source is optional, and says so outside the groups.
    if (rows.some(absent)) this.sourceControlsBody.append(absentListeners(this.messages));
    this.filterSourceControls();
    if (!rows.length) this.sourceFeedback.textContent = this.messages.panel_tasks.no_sources;
  } catch (error) {
    console.warn("[ha_network_center] Network source request failed: code=%s", requestErrorCode(error));
    // What could not be read again is no longer counted; a refused change leaves the counts as they were.
    if (!change) {
      this.sourceCounts = undefined;
      this.renderSourceSettings();
    }
    this.sourceFeedback.append(change ? this.messages.setting_save_failed : this.messages.panel_tasks.unavailable_sources," ",
      inventoryButton(this.messages.panel_tasks.retry,()=>void this.loadSourceControls(change)));
  }
  finally {
    this.sourceControlsBody.inert = false;
    // The box just answered keeps the focus, saved or refused, unless the reader went elsewhere meanwhile.
    if (change && !this.shadowRoot?.activeElement) {
      this.sourceControlsBody.querySelector<HTMLInputElement>(`input[data-source="${CSS.escape(change.key)}"]`)?.focus({preventScroll: true});
    }
  }
}

/**
 * Save the radio a listener follows (null: none), then read the sources again. The list
 * keeps the focus; a refusal is told above the sources, and the list shows what holds.
 */
async function lanTopologySetListenerRadio(this: LanTopologyView, listener: ListenerRow, bssid: string | null, list: HTMLSelectElement) {
  if (!this.current || !listener.id) return;
  const words = this.messages.listeners;
  let refusal = "";
  list.disabled = true;
  try {
    await this.current.callWS({type: "ha_network_center/set_listener_radio", listener_id: listener.id, bssid, previous: listener.follow ?? null});
    console.info("[ha_network_center] Radio to follow saved: followed=%s", bssid !== null);
  } catch (error) {
    const code = requestErrorCode(error);
    console.warn("[ha_network_center] Radio to follow refused: code=%s", code);
    refusal = code === "settings_changed" ? words.follow_changed : code === "invalid_radio" ? words.follow_invalid : words.follow_failed;
  }
  await this.loadSourceControls();
  if (refusal) this.sourceFeedback.prepend(refusal + " ");
  this.sourceControlsBody.querySelector<HTMLSelectElement>(`select[data-listener="${listener.id}"]`)?.focus();
}

// One switch per line: its name and what it does on the left, the switch on the right.
function networkControlRow(key: NetworkControlKey, changed: (input: HTMLInputElement) => void) {
  const label = document.createElement("label");
  label.className = "display-switch";
  const input = document.createElement("input");
  input.type = "checkbox";
  input.setAttribute("role", "switch");
  input.dataset.control = key;
  input.onchange = () => changed(input);
  const text = document.createElement("span");
  text.className = "network-switch-text";
  const caption = document.createElement("span");
  const hint = document.createElement("small");
  text.append(caption, hint);
  label.append(text, input);
  return {label, input, caption, hint};
}

// A setting of the network sources: its icon, its name and what is chosen now on the left, and
// on the right the button that opens its form.
function sourceSettingRow(icon: string, change: () => void) {
  const row = document.createElement("div");
  row.className = "source-setting";
  const text = document.createElement("span");
  text.className = "network-switch-text";
  const caption = document.createElement("span");
  const hint = document.createElement("small");
  text.append(caption, hint);
  const button = document.createElement("button");
  button.type = "button";
  button.className = "nc-button";
  button.dataset.kind = "secondary";
  button.onclick = change;
  row.append(equipmentIcon("device", icon), text, button);
  return {row, button, update(name: string, action: string, state: string) {
    caption.textContent = name;
    hint.textContent = state;
    button.textContent = action;
    // Two rows offer the same action: each button is named with its setting.
    button.setAttribute("aria-label", action + " " + name);
  }};
}

// The line under the probes that asks every known device once more: its name, what it does
// and when the next cycle opens on the left, its button on the right.
function interrogateRow(asked: () => void) {
  const row = document.createElement("div");
  row.className = "display-switch network-interrogate";
  const text = document.createElement("span");
  text.className = "network-switch-text";
  const caption = document.createElement("span");
  const hint = document.createElement("small");
  text.append(caption, hint);
  const button = document.createElement("button");
  button.type = "button";
  button.className = "nc-button";
  button.onclick = asked;
  row.append(text, button);
  return {row, caption, hint, button};
}

/**
 * The settings above the lists of sources: the Internet sensors that are read, and the equipment
 * the network is watched from; then what the closed list of sources holds, once it was read.
 */
function lanTopologyRenderSourceSettings(this: LanTopologyView) {
  const words = this.messages.source_settings, wan = this.snapshot?.wan;
  const chosen = (role: string) => !!wan && (wan.quality[role] ?? "not_configured") !== "not_configured";
  const line = wan?.line_entities?.length ?? 0;
  const read = [...(chosen("connectivity") ? [words.connectivity] : []),
    ...(chosen("download") || chosen("upload") ? [words.rates] : []),
    ...(chosen("latency") ? [words.latency] : []),
    ...(line ? [this.plural(pluralForms(words, "line"), line)] : [])];
  this.internetSetting.update(words.internet, words.change, read.length
    ? this.format(words.sensors, {list: new Intl.ListFormat(this.locale.language, {type: "conjunction"}).format(read)}) : words.sensors_none);
  const observer = this.snapshot?.nodes.find(node => node.node_id === this.snapshot?.observer_node_id);
  this.observerSetting.update(words.observer, words.change, observer ? this.format(words.observer_is, {name: observer.name}) : words.observer_none);
  const counts = this.sourceCounts;
  summarize(this.sourceControlsTitle, this.messages.workflow.source_selection, counts ? [
    this.plural(pluralForms(words, "enabled"), counts.enabled),
    ...(counts.unavailable ? [this.plural(pluralForms(words, "unavailable"), counts.unavailable)] : [])].join(" · ") : "");
  this.sourceControlsTitle.prepend(equipmentIcon("device", "mdi:lan-connect"));
}

/** Reads what the two lists of sources hold each time their section comes into view: closed, they say their counts. */
function lanTopologyReadSourceCounts(this: LanTopologyView, shown: boolean) {
  if (!shown) this.sourceCountsRead = false;
  if (!shown || this.sourceCountsRead || !this.current) return;
  this.sourceCountsRead = true;
  void this.loadSourceControls();
  void this.wifiInventory.load();
}

function lanTopologyRenderNetworkControls(this: LanTopologyView) {
  // The block's title says that its switches take effect at once; thresholds keep their own Save button.
  summarize(this.operationTitle, this.messages.workflow.operation, this.messages.panel_tasks.immediate);
  this.renderSourceSettings();
  // The list says that its boxes act at once: the two settings above it have a form to save.
  this.sourceHint.replaceChildren(saveModeLabel("now", this.messages.settings.save_now), " ", this.messages.panel_tasks.source_hint);
  this.discoverySettings.update(this.messages, this.snapshot?.discovery_settings);
  this.discoveryWindowSettings?.update(this.messages, this.snapshot?.discovery_settings);
  // The switches of Operation and those of the discovery window show one state.
  for (const [key, {input, caption, hint}] of [...this.networkControls, ...(this.windowControls ?? [])]) {
    const state = this.snapshot?.network_controls?.[key];
    // The switch shows the state; the caption names the control and the hint says what it does.
    caption.textContent = this.messages.network_controls[key];
    hint.textContent = this.messages.network_control_hints[key];
    // The sweep says what it covers, or why it covers nothing, once it has run.
    if (key === "address_sweep" && state) {
      const sweep = this.snapshot?.address_sweep, a = this.messages.addresses;
      const covered = sweep?.state === "ok" ? this.plural(pluralForms(a, "sweep_ok"), sweep.addresses)
        : sweep?.state === "too_large" ? a.sweep_too_large : sweep?.state === "no_network" ? a.sweep_no_network
        : sweep?.state === "unavailable" ? a.sweep_unavailable : "";
      // Once a sweep has run it also says how many addresses answered, and whether a device
      // among them is unknown to the inventory.
      const heard = sweep?.state === "ok" && sweep.answered != null ? [
        this.plural(pluralForms(a, "sweep_answered"), sweep.answered),
        sweep.unknown ? this.plural(pluralForms(a, "sweep_unknown"), sweep.unknown) : a.sweep_unknown_none] : [];
      // Declared address ranges bound what the sweep asks.
      const bounded = sweep?.state === "ok" && sweep.limited ? [this.messages.plan.sweep_limited] : [];
      if (covered) hint.textContent += " · " + [covered, ...bounded, ...heard].join(" · ");
    }
    const moment = (at: number) => this.nearMoment(at);
    // The reverse DNS probe says when it last asked and what it obtained, that every equipment
    // already has a name, or why it asks nothing.
    if (key === "reverse_dns" && state) {
      const probe = this.snapshot?.reverse_dns, a = this.messages.addresses;
      const said = probe?.state === "unavailable" ? a.reverse_unavailable
        : probe?.state !== "ok" ? "" : probe.unnamed === 0 ? a.reverse_all_named
        : probe.asked == null || probe.at == null ? a.reverse_idle
        : this.format(a.reverse_last, {when: moment(probe.at),
          asked: this.plural(pluralForms(a, "reverse_names"), probe.asked),
          named: probe.named ? this.plural(pluralForms(a, "reverse_named"), probe.named) : a.reverse_named_none});
      if (said) hint.textContent += " · " + said;
    }
    // Each identification probe says when it last asked, how many devices and how many answered,
    // or why it asks nothing; the counts and their time are kept across restarts.
    if (key.startsWith("probe_") && state) {
      const probe = this.snapshot?.identity_probes?.[key.slice(6) as ProbeName], a = this.messages.addresses;
      const said = probe?.state === "unavailable" ? (probe.reason === "library" ? a.probe_unavailable_library : a.probe_unavailable)
        : probe?.state !== "ok" ? "" : probe.asked == null || probe.at == null ? a.probe_idle
        : this.format(a.probe_last, {when: moment(probe.at),
          asked: this.plural(pluralForms(a, "probe_devices"), probe.asked),
          answered: probe.answered ? this.plural(pluralForms(a, "probe_answered"), probe.answered) : a.probe_answered_none});
      if (said) hint.textContent += " · " + said;
    }
    input.disabled = input.dataset.pending === "true" || state === undefined;
    input.indeterminate = state === undefined;
    input.checked = state === true;
  }
  this.renderInterrogation();
}

/**
 * A moment the backend gives in seconds, told near today ("today at 03:12") in the time zone
 * Home Assistant shows: the cycle opens at an hour of Home Assistant's own clock.
 */
function lanTopologyNearMoment(this: LanTopologyView, seconds: number) {
  const zone = this.current?.locale?.time_zone === "local" ? undefined : this.current?.config?.time_zone || undefined;
  return formatTopologyNearMoment(this.locale.language, seconds * 1000, this.messages.addresses.moment_at, zone);
}

/** The line that asks every device once more: what it does, then the next cycle, a request in progress or why it waits. */
function lanTopologyRenderInterrogation(this: LanTopologyView) {
  const row = this.interrogation, a = this.messages.addresses;
  if (!row) return;
  const controls = this.snapshot?.network_controls;
  const cycle = this.snapshot?.probe_cycle;
  const on = !!controls && (["probe_mdns", "probe_netbios", "probe_snmp", "reverse_dns"] as const).some(key => controls[key]);
  row.caption.textContent = a.interrogate_title;
  row.button.textContent = a.interrogate_action;
  // The interval in whole days when it is one, else in hours, written out: "1 day", "6 hours".
  const [amount, unit] = !cycle ? [0, "hour"] : cycle.interval_hours % 24 === 0 ? [cycle.interval_hours / 24, "day"] : [cycle.interval_hours, "hour"];
  const interval = cycle ? amount.toLocaleString(this.locale.language, {style: "unit", unit, unitDisplay: "long"}) : "";
  const when = !on ? a.interrogate_off : cycle?.requested ? a.interrogate_requested
    : cycle?.next != null ? this.format(a.interrogate_next, {when: this.nearMoment(cycle.next)})
    : cycle ? this.format(a.interrogate_rolling, {interval}) : "";
  row.hint.textContent = [a.interrogate_hint, when].filter(Boolean).join(" · ");
  row.button.disabled = !on || !!cycle?.requested || row.button.dataset.pending === "true";
}

/** Asks every known device once more, with the probes and reverse DNS turned on, starting a reading at once. */
async function lanTopologyInterrogateNow(this: LanTopologyView) {
  const hass = this.current, row = this.interrogation;
  if (!hass || !row) return;
  row.button.dataset.pending = "true";
  row.button.disabled = true;
  const status = this.controlStatus;
  status.hidden = true;
  status.textContent = "";
  try {
    await hass.callWS({type: "ha_network_center/interrogate_now"});
    console.debug("[ha_network_center] Interrogation requested");
  } catch (error) {
    console.warn("[ha_network_center] Interrogation request failed: code=%s", requestErrorCode(error));
    status.hidden = false;
    status.textContent = this.messages.addresses.interrogate_failed;
  } finally {
    delete row.button.dataset.pending;
    this.renderInterrogation();
  }
}

/**
 * Turn one switch of Operation or of the discovery window, which show one state. A refusal is
 * told where the switch was turned (`status`), and the switch keeps the focus it had.
 */
async function lanTopologySetNetworkControl(this: LanTopologyView, key: NetworkControlKey, input: HTMLInputElement,
                                             status: HTMLElement = this.controlStatus) {
  const hass = this.current;
  if (!hass) return;
  const enabled = input.checked;
  const focused = (input.getRootNode() as Document | ShadowRoot).activeElement === input;
  input.dataset.pending = "true";
  input.disabled = true;
  status.hidden = true;
  status.textContent = "";
  try {
    await hass.callWS({type:"ha_network_center/set_network_control", key, enabled});
    console.debug("[ha_network_center] Network control updated", key, enabled);
  } catch (error) {
    console.warn("[ha_network_center] Network control update failed: control=%s, code=%s", key, requestErrorCode(error));
    status.hidden = false;
    status.textContent = this.messages.setting_save_failed;
  } finally {
    delete input.dataset.pending;
    this.renderNetworkControls();
    // Disabled while it was saved, the switch lost the focus: it gets it back once it answers again.
    if (focused && input.isConnected && !input.disabled) input.focus({preventScroll: true});
  }
}

function lanTopologyRenderSupervisionSettings(this: LanTopologyView) {
  this.renderNetworkControls();
  this.supervisionSettings.update(this.messages, this.snapshot?.supervision, this.locale.language, this.snapshot?.probe_cycle);
  this.thresholdSettings.update(this.messages, this.snapshot?.thresholds, this.locale.language);
}

function lanTopologyRenderDisplaySettings(this: LanTopologyView) {
  this.renderSupervisionSettings();
  this.displaySection.hidden = !this.snapshot;
  summarize(this.displayTitle, this.messages.display_settings, this.snapshot?.display?.animations !== false
    ? this.messages.config_summary.animations_on : this.messages.config_summary.animations_off);
  this.displayLabel.textContent = this.messages.status_animations;
  if (this.shadowRoot?.activeElement !== this.displayToggle) {
    this.displayToggle.checked = this.snapshot?.display?.animations !== false;
  }
}

// Declares a device switched off on purpose, or withdraws that declaration. The
// integration keeps it as powered off until fresh evidence shows it answering again.
async function lanTopologySetSwitchedOff(this: LanTopologyView, nodeId: string, enabled: boolean) {
  const hass = this.current;
  if (!hass || this.busy) return;
  this.busy = true;
  this.switchedOffError = "";
  this.render();
  try {
    await hass.callWS({type: "ha_network_center/set_switched_off", node_id: nodeId, enabled});
    console.debug("[ha_network_center] Intentional power off confirmed", enabled);
  } catch (error) {
    if (hass.connection === this.feed.connection) {
      console.warn("[ha_network_center] Intentional power off request failed: enabled=%s, code=%s", enabled, requestErrorCode(error));
      this.switchedOffError = this.messages.switched_off_failed;
    }
  } finally {
    this.busy = false;
    this.render();
  }
}

// Asks again for the access point of a client whose unknown access point was accepted.
async function lanTopologyAskAccessPointAgain(this: LanTopologyView, nodeId: string) {
  const hass = this.current;
  if (!hass || this.busy) return;
  this.busy = true;
  this.render();
  try {
    await hass.callWS({type: "ha_network_center/update_nodes", node_ids: [nodeId], access_point_unknown: false});
    console.info("[ha_network_center] Asked again for an access point: clients=1");
  } catch (error) {
    console.warn("[ha_network_center] Asking again for an access point failed: code=%s", requestErrorCode(error));
  } finally {
    this.busy = false;
    this.render();
  }
}

// An equipment still named by its MAC address takes the host name its sources report.
async function lanTopologyTakeReportedName(this: LanTopologyView, nodeId: string, name: string) {
  const hass = this.current;
  if (!hass || this.busy) return;
  this.busy = true;
  this.render();
  try {
    await hass.callWS({type: "ha_network_center/update_nodes", node_ids: [nodeId], name});
    console.info("[ha_network_center] Equipment took its reported host name");
  } catch (error) {
    console.warn("[ha_network_center] Renaming an equipment failed: code=%s", requestErrorCode(error));
    this.showToast(this.messages.addresses.rename_failed);
  } finally {
    this.busy = false;
    this.render();
  }
}

// Administration follows the published snapshot: its sections redraw with each change.
function lanTopologyRenderMaintenance(this: LanTopologyView) {
  this.renderDisplaySettings();
  if (this.view === "administration") this.adminWorkshop.update();
}
