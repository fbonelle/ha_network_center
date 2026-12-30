// Panel settings: display, network controls, sources, supervision, maintenance and intentional power off.

interface LanTopologyView {
  applyMotion: typeof lanTopologyApplyMotion;
  contrastOnAccent: typeof lanTopologyContrastOnAccent;
  setAppearance: typeof lanTopologySetAppearance;
  setAnimations: typeof lanTopologySetAnimations;
  readSources: typeof lanTopologyReadSources;
  refreshSources: typeof lanTopologyRefreshSources;
  askedText: typeof lanTopologyAskedText;
  renderNetworkControls: typeof lanTopologyRenderNetworkControls;
  renderSourceSettings: typeof lanTopologyRenderSourceSettings;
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
LanTopologyView.prototype.readSources = lanTopologyReadSources;
LanTopologyView.prototype.refreshSources = lanTopologyRefreshSources;
LanTopologyView.prototype.askedText = lanTopologyAskedText;
LanTopologyView.prototype.renderNetworkControls = lanTopologyRenderNetworkControls;
LanTopologyView.prototype.renderSourceSettings = lanTopologyRenderSourceSettings;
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

/** Saves the colours chosen; answers whether they were saved, a refusal being told here. */
async function lanTopologySetAppearance(this: LanTopologyView, appearance: "integration" | "home_assistant"): Promise<boolean> {
  const hass = this.current;
  if (!hass) return false;
  try {
    await hass.callWS({type: "ha_network_center/set_display", appearance});
    console.debug("[ha_network_center] Colours confirmed: appearance=%s", appearance);
    return true;
  } catch (error) {
    if (hass.connection === this.feed.connection) {
      console.warn("[ha_network_center] Colours change failed: code=%s", requestErrorCode(error));
      this.showToast(this.messages.display_change_failed);
    }
    return false;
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

// A setting that opens a form: its name and what is chosen now on the left, its button on the right.
function sourceSettingRow(change: () => void) {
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
  row.append(text, button);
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
  row.className = "source-setting network-interrogate";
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

/** The two settings that open a form: the Internet sensors that are read, and the equipment the network is watched from. */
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
}

/**
 * Reads what the sources bring and the listeners each time a section that shows them comes into
 * view, and again when a listener needs a look or no longer does.
 */
function lanTopologyReadSources(this: LanTopologyView, shown: boolean) {
  const attention = shown ? JSON.stringify(this.snapshot?.listener_attention ?? []) : undefined;
  if (attention === this.sources.readFor) return;
  this.sources.readFor = attention;
  if (!shown || !this.current) return;
  void this.refreshSources();
  if (this.settingsLayout.current === "sources") void this.wifiInventory.load();
}

/** Reads the sources again and shows them; false when they could not be read, which the Agents section says. */
async function lanTopologyRefreshSources(this: LanTopologyView) {
  let read = true;
  try {
    await this.readSourceContributions();
  } catch (error) {
    read = false;
    console.warn("[ha_network_center] Network source request failed: code=%s", requestErrorCode(error));
    this.agentSettings.unread();
  }
  this.renderNetworkControls();
  return read;
}

/**
 * What a question Network Center asks by itself says once it is on: what the sweep covers and
 * who answered, when reverse DNS or a probe last asked and what it obtained, or why it asks nothing.
 */
function lanTopologyAskedText(this: LanTopologyView, key: NetworkControlKey): string {
  const a = this.messages.addresses;
  if (!this.snapshot?.network_controls?.[key]) return "";
  if (key === "address_sweep") {
    const sweep = this.snapshot.address_sweep;
    const covered = sweep?.state === "ok" ? this.plural(pluralForms(a, "sweep_ok"), sweep.addresses)
      : sweep?.state === "too_large" ? a.sweep_too_large : sweep?.state === "no_network" ? a.sweep_no_network
      : sweep?.state === "unavailable" ? a.sweep_unavailable : sweep?.state === "isolated" ? a.sweep_isolated : "";
    // Once a sweep has run it also says how many addresses answered, and whether a device
    // among them is unknown to the inventory.
    const heard = sweep?.state === "ok" && sweep.answered != null ? [
      this.plural(pluralForms(a, "sweep_answered"), sweep.answered),
      sweep.unknown ? this.plural(pluralForms(a, "sweep_unknown"), sweep.unknown) : a.sweep_unknown_none] : [];
    // Declared address ranges bound what the sweep asks.
    const bounded = sweep?.state === "ok" && sweep.limited ? [this.messages.plan.sweep_limited] : [];
    return covered && [covered, ...bounded, ...heard].join(" · ");
  }
  // The reverse DNS probe says when it last asked and what it obtained, that every equipment
  // already has a name, or why it asks nothing.
  if (key === "reverse_dns") {
    const probe = this.snapshot.reverse_dns;
    return probe?.state === "unavailable" ? a.reverse_unavailable
      : probe?.state !== "ok" ? "" : probe.unnamed === 0 ? a.reverse_all_named
      : probe.asked == null || probe.at == null ? a.reverse_idle
      : this.format(a.reverse_last, {when: this.nearMoment(probe.at),
        asked: this.plural(pluralForms(a, "reverse_names"), probe.asked),
        named: probe.named ? this.plural(pluralForms(a, "reverse_named"), probe.named) : a.reverse_named_none});
  }
  // Each identification probe says when it last asked, how many devices and how many answered,
  // or why it asks nothing; the counts and their time are kept across restarts.
  if (!key.startsWith("probe_")) return "";
  const probe = this.snapshot.identity_probes?.[key.slice(6) as ProbeName];
  return probe?.state === "unavailable" ? (probe.reason === "library" ? a.probe_unavailable_library : a.probe_unavailable)
    : probe?.state !== "ok" ? "" : probe.asked == null || probe.at == null ? a.probe_idle
    : this.format(a.probe_last, {when: this.nearMoment(probe.at),
      asked: this.plural(pluralForms(a, "probe_devices"), probe.asked),
      answered: probe.answered ? this.plural(pluralForms(a, "probe_answered"), probe.answered) : a.probe_answered_none});
}

function lanTopologyRenderNetworkControls(this: LanTopologyView) {
  // Written while Configuration or a window that shows it is in view: a search finds words there too.
  if (this.view !== "configuration" && !this.settingsWindow?.open) return;
  this.renderSourceSettings();
  const notified = this.snapshot?.network_controls?.discovery_notifications;
  this.discoverySettings.update(this.messages, this.snapshot?.discovery_settings, notified);
  this.discoveryWindowSettings?.update(this.messages, this.snapshot?.discovery_settings, notified);
  // The switches of Discovery and those of its window over the inventory show one state.
  for (const [key, {input, caption, hint}] of [...this.networkControls, ...this.discoverySettings.controls, ...(this.discoveryWindowSettings?.controls ?? [])]) {
    const state = this.snapshot?.network_controls?.[key];
    // The switch shows the state; the caption names the control and the hint says what it does.
    caption.textContent = this.messages.network_controls[key];
    hint.textContent = this.messages.network_control_hints[key];
    // Supervision mixes ways of saving: its switch says that it applies at once.
    if (key === "supervision_enabled") hint.append(" ", saveModeLabel("now", this.messages.settings.save_now));
    input.disabled = input.dataset.pending === "true" || state === undefined;
    input.indeterminate = state === undefined;
    input.checked = state === true;
  }
  this.renderInterrogation();
  this.sourceSettings.update();
  this.agentSettings.update();
}
/**
 * A moment the backend gives in seconds, told near today ("today at 03:12") in the time zone
 * Home Assistant shows: the cycle opens at an hour of Home Assistant's own clock.
 */
function lanTopologyNearMoment(this: LanTopologyView, seconds: number) {
  const zone = profileTimeZone(this.current);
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
  // The interval as it was set, written out: "1 day", "6 hours", "1 day 12 hours".
  const interval = cycle ? durationText(this.locale.language, cycle.interval_hours * 3600, {unitDisplay: "long", exact: true}) : "";
  const when = !on ? a.interrogate_off : cycle?.requested ? a.interrogate_requested
    : cycle?.next != null ? this.format(a.interrogate_next, {when: this.nearMoment(cycle.next)})
    : cycle ? this.format(a.interrogate_rolling, {interval}) : "";
  row.hint.textContent = [a.interrogate_hint, when].filter(Boolean).join(" · ");
  row.button.disabled = !on || !!cycle?.requested || row.button.dataset.pending === "true";
}

/** Asks every known device once more, with the probes and reverse DNS turned on, starting a reading at once. */
async function lanTopologyInterrogateNow(this: LanTopologyView) {
  const hass = this.current, row = this.interrogation;
  if (!hass) return;
  row.button.dataset.pending = "true";
  row.button.disabled = true;
  const status = this.sourceSettings.status;
  status.textContent = "";
  try {
    await hass.callWS({type: "ha_network_center/interrogate_now"});
    console.debug("[ha_network_center] Interrogation requested");
  } catch (error) {
    console.warn("[ha_network_center] Interrogation request failed: code=%s", requestErrorCode(error));
    status.textContent = this.messages.addresses.interrogate_failed;
  } finally {
    delete row.button.dataset.pending;
    this.renderInterrogation();
  }
}

/**
 * Turn one switch of Supervision, of Discovery or of its window, which show one state. A refusal is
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
  this.supervisionSettings.update(this.messages, this.snapshot?.supervision, this.locale.language);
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

// The pages of the panel follow the published snapshot: what they show is drawn again with each change.
function lanTopologyRenderMaintenance(this: LanTopologyView) {
  this.renderDisplaySettings();
  if (this.view === "configuration") {
    this.settingsLayout.follow();
    this.readSources(this.settingsLayout.current === "sources" || this.settingsLayout.current === "agents");
  }
  if (this.view === "administration") {
    this.yamlTransfer.update(this.messages, this.snapshot, this.locale.language, profileTimeZone(this.current));
    this.adminWorkshop.update();
  }
  if (this.view === "journal") this.networkChanges.observe();
}
