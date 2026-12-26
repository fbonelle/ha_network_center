// Configuration › Discovery, and the window the inventory opens over its list: the search for
// new devices, who is told of them, the events for automations, then the scope of the search.
// Both places are this component, so they hold the same settings in the same order.
class DiscoverySettings {
  readonly element = document.createElement("div");
  /** The three switches, whose state the panel writes with that of the others. */
  readonly controls = new Map<NetworkControlKey, ReturnType<typeof networkControlRow>>();
  /** A refused switch is told here, where it was turned. */
  readonly controlStatus = document.createElement("p");
  private devicesTitle = document.createElement("h4");
  private scopeTitle = document.createElement("h4");
  private recipientsName = document.createElement("span");
  private recipientsNow = document.createElement("small");
  private choose = document.createElement("button");
  private editor = document.createElement("div");
  private hint = document.createElement("p");
  private choices = document.createElement("div");
  private containers = document.createElement("input");
  private containersName = document.createElement("span");
  private containersNow = document.createElement("small");
  private status = document.createElement("p");
  private signature = "";
  private messages?: TopologyMessages;
  private settings?: Snapshot["discovery_settings"];

  constructor(private hass: () => TopologyHass | undefined,
      turn: (key: NetworkControlKey, input: HTMLInputElement, status: HTMLElement) => void) {
    this.element.className = "discovery-settings";
    const devices = document.createElement("section"), scope = document.createElement("section");
    devices.className = scope.className = "nc-settings-block setting-rows";
    const row = (key: NetworkControlKey) => {
      const control = networkControlRow(key, input => turn(key, input, this.controlStatus));
      this.controls.set(key, control);
      return control.label;
    };
    // The recipients read on their line; the list to choose from opens under it.
    const recipients = document.createElement("div"), text = document.createElement("span");
    recipients.className = "source-setting";
    text.className = "network-switch-text";
    text.append(this.recipientsName, this.recipientsNow);
    this.choose.type = "button";
    this.choose.className = "nc-button";
    this.choose.dataset.kind = "secondary";
    this.choose.onclick = () => this.unfold(this.editor.hidden === true);
    recipients.append(text, this.choose);
    this.editor.className = "recipient-editor";
    this.hint.className = this.status.className = "display-hint";
    this.controlStatus.className = "display-hint control-status";
    this.controlStatus.setAttribute("role", "status");
    this.controlStatus.hidden = true;
    this.status.setAttribute("role", "status");
    this.editor.append(this.hint, this.choices);
    const label = document.createElement("label"), name = document.createElement("span");
    label.className = "display-switch";
    name.className = "network-switch-text";
    name.append(this.containersName, this.containersNow);
    this.containers.type = "checkbox";
    this.containers.setAttribute("role", "switch");
    this.containers.onchange = () => void this.save(this.containers);
    label.append(name, this.containers);
    devices.append(this.devicesTitle, row("automatic_discovery"), row("discovery_notifications"), recipients, this.editor,
      row("discovery_events"), this.controlStatus);
    scope.append(this.scopeTitle, label);
    this.element.append(devices, scope, this.status);
    this.unfold(false);
  }

  /** Shows or hides the choice of the recipients. */
  private unfold(open: boolean) {
    this.editor.hidden = !open;
    this.choose.setAttribute("aria-expanded", String(open));
    this.updateChoices();
  }

  /** The section in a few words: how new devices are looked for, then who is told. */
  summary(messages: TopologyMessages, snapshot: Snapshot | undefined): string {
    const count = snapshot?.discovery_settings?.targets?.length ?? 0, words = messages.config_summary;
    return [snapshot?.network_controls?.automatic_discovery ? messages.settings.summary_discovery_auto : messages.settings.summary_discovery_manual,
      count ? fillText(pluralText(pluralForms(words, "recipients"), this.hass()?.language ?? "en", count),
        {count: count.toLocaleString(this.hass()?.language)}) : words.recipients_none].join(" · ");
  }

  update(messages: TopologyMessages, settings: Snapshot["discovery_settings"]) {
    this.messages = messages;
    this.settings = settings;
    const words = messages.discovery, targets = settings?.targets ?? [];
    this.devicesTitle.textContent = words.new_devices;
    this.scopeTitle.textContent = words.advanced;
    this.recipientsName.textContent = words.targets;
    this.recipientsNow.textContent = targets.length
      ? new Intl.ListFormat(this.hass()?.language, {type: "conjunction"}).format(targets.map(id => this.recipientName(id))) : messages.panel_tasks.destination;
    this.choose.textContent = words.choose;
    this.choose.setAttribute("aria-label", words.choose + " " + words.targets);
    this.choose.disabled = !settings;
    this.hint.textContent = words.targets_scope;
    this.containersName.textContent = words.arp;
    this.containersNow.textContent = settings?.virtual_neighbors ? words.containers_on : words.containers_off;
    this.containers.checked = settings?.virtual_neighbors ?? false;
    this.containers.disabled = !settings || this.containers.dataset.pending === "true";
    this.updateChoices();
  }

  private recipientName(id: string) {
    return String(this.hass()?.states?.[id]?.attributes?.friendly_name ?? id);
  }

  // Chosen recipients appear as removable chips; the other notification entities of
  // Home Assistant are offered in one list, so a long list of services stays compact.
  private updateChoices() {
    if (this.editor.hidden || !this.messages) return;
    const hass = this.hass();
    const selected = this.settings?.targets ?? [];
    const ids = Object.keys(hass?.states ?? {}).filter(id => id.startsWith("notify."));
    const name = (id: string) => this.recipientName(id);
    const order = (a: string, b: string) => name(a).localeCompare(name(b), hass?.language) || a.localeCompare(b);
    const available = ids.filter(id => !selected.includes(id)).sort(order);
    const signature = JSON.stringify([[...selected].sort(order).map(id => [id, name(id)]), available.map(id => [id, name(id)])]);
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
      remove.setAttribute("aria-label", fillText(this.messages.discovery.remove_target, {name: name(id)}));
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
