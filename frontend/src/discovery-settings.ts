class DiscoverySettings {
  readonly element = document.createElement("details");
  private defaultDestination = document.createElement("p");
  private scope = document.createElement("p");
  readonly status = document.createElement("p");
  private title = document.createElement("summary");
  private targets = document.createElement("fieldset");
  private legend = document.createElement("legend");
  private choices = document.createElement("div");
  private advanced = document.createElement("details");
  private advancedTitle = document.createElement("summary");
  private virtual = document.createElement("input");
  private virtualCaption = document.createElement("span");
  private signature = "";
  private messages?: TopologyMessages;
  private settings?: Snapshot["discovery_settings"];

  constructor(private hass: () => TopologyHass | undefined) {
    this.element.className = "discovery-settings";
    this.scope.className = "display-hint";
    this.targets.append(this.legend, this.scope, this.defaultDestination, this.choices);
    this.virtual.type = "checkbox";
    this.virtual.onchange = () => void this.save(this.virtual);
    const label = document.createElement("label");
    label.className = "display-switch";
    label.append(this.virtual, this.virtualCaption);
    this.advanced.append(this.advancedTitle, label);
    this.status.setAttribute("role","status");
    this.element.append(this.title, this.targets, this.advanced, this.status);
    this.element.ontoggle = () => this.updateChoices();
  }



  /** In a window the recipients and the scope are both in view. */
  expand() {
    this.advanced.open = true;
    this.updateChoices();
  }

  update(messages: TopologyMessages, settings: Snapshot["discovery_settings"]) {
    this.messages = messages;
    this.settings = settings;
    // Closed, each section says what it holds: the recipients, then the scope of the search.
    const count = settings?.targets?.length ?? 0;
    const summary = messages.config_summary;
    summarize(this.title, messages.discovery.title, count ? pluralText(pluralForms(summary, "recipients"), this.hass()?.language ?? "en", count)
      .replace("{count}", count.toLocaleString(this.hass()?.language)) : summary.recipients_none);
    // Saved as they change; the discovery window says it once under its title instead.
    this.legend.replaceChildren(messages.discovery.targets, " ", saveModeLabel("now", messages.settings.save_now));
    this.scope.textContent = messages.discovery.targets_scope;
    this.defaultDestination.textContent=messages.panel_tasks.destination;
    this.defaultDestination.hidden=!!settings?.targets?.length;
    summarize(this.advancedTitle, messages.discovery.advanced, settings?.virtual_neighbors ? summary.containers_on : summary.containers_off);
    this.virtualCaption.textContent = messages.discovery.arp;
    this.virtual.checked = settings?.virtual_neighbors ?? false;
    this.targets.disabled = !settings;
    this.virtual.disabled = !settings || this.virtual.dataset.pending === "true";
    this.updateChoices();
  }

  // Chosen recipients appear as removable chips; the other notification entities of
  // Home Assistant are offered in one list, so a long list of services stays compact.
  private updateChoices() {
    if (!this.element.open || !this.messages) return;
    const hass = this.hass();
    const selected = this.settings?.targets ?? [];
    const ids = Object.keys(hass?.states ?? {}).filter(id=>id.startsWith("notify."));
    const name = (id:string) => String(hass?.states?.[id]?.attributes?.friendly_name ?? id);
    const order = (a:string, b:string) => name(a).localeCompare(name(b),hass?.language) || a.localeCompare(b);
    const available = ids.filter(id=>!selected.includes(id)).sort(order);
    const signature = JSON.stringify([[...selected].sort(order).map(id=>[id,name(id)]), available.map(id=>[id,name(id)]), this.targets.disabled]);
    if (signature === this.signature) return;
    this.signature = signature;
    const chips = document.createElement("div");
    chips.className = "recipient-chips";
    for (const id of [...selected].sort(order)) {
      const chip = document.createElement("span");
      chip.className = "recipient-chip";
      chip.title = id;
      const remove = document.createElement("button");
      remove.type = "button";
      remove.textContent = "×";
      remove.setAttribute("aria-label", this.messages.discovery.remove_target.replace("{name}", name(id)));
      remove.onclick = () => void this.save(remove, id, false);
      chip.append(name(id), remove);
      chips.append(chip);
    }
    const add = document.createElement("select");
    add.setAttribute("aria-label", this.messages.discovery.add_target);
    add.add(new Option(this.messages.discovery.add_target, ""));
    for (const id of available) add.add(new Option(name(id) === id ? id : name(id) + " · " + id, id));
    add.hidden = !available.length;
    add.onchange = () => { if (add.value) void this.save(add, add.value, true); };
    this.choices.replaceChildren(chips, add);
  }

  private async save(control: HTMLInputElement | HTMLButtonElement | HTMLSelectElement, recipient?: string, enabled?: boolean) {
    const hass = this.hass();
    if (!hass) return;
    control.disabled = true;
    control.dataset.pending = "true";
    this.status.textContent = "";
    const checked = enabled ?? (control as HTMLInputElement).checked;
    try {
      await hass.callWS({type:"ha_network_center/set_discovery_setting", enabled:checked,
        ...(recipient ? {setting:"recipient",entity_id:recipient} : {setting:"virtual_neighbors"})});
      if (recipient) console.debug("[ha_network_center] Discovery recipient updated: enabled=%s", checked);
    } catch (error) {
      console.warn("[ha_network_center] Discovery preference update failed: code=%s", requestErrorCode(error));
      this.status.textContent = this.messages?.setting_save_failed ?? "";
    } finally {
      delete control.dataset.pending;
      control.disabled = false;
      if (recipient) this.signature = "";
      if (this.messages) this.update(this.messages,this.settings);
    }
  }
}

// A closed section's title with its current state beside it; attention marks a state that needs doing.
function summarize(summary: HTMLElement, title: string, state: string, attention = false) {
  const name = document.createElement("span");
  name.className = "section-name";
  name.textContent = title;
  const detail = document.createElement("span");
  detail.className = "section-state";
  detail.toggleAttribute("data-attention", attention);
  detail.textContent = state;
  summary.replaceChildren(name, detail);
}
