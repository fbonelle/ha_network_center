// Configuration › Discovery, and the window the inventory opens over its list: the search for
// new devices, the events for automations, then the scope of the search. Both places are this
// component, so they hold the same settings in the same order. Who is told of a new device is
// set with everything else that is notified: one line recalls it here and leads there.
class DiscoverySettings {
  readonly element = document.createElement("div");
  /** The two switches, whose state the panel writes with that of the others. */
  readonly controls = new Map<NetworkControlKey, ReturnType<typeof networkControlRow>>();
  /** A refused switch is told here, where it was turned. */
  readonly controlStatus = document.createElement("p");
  private devicesTitle = document.createElement("h4");
  private scopeTitle = document.createElement("h4");
  private noticeName = document.createElement("span");
  private noticeNow = document.createElement("small");
  private notice = document.createElement("button");
  private containers = document.createElement("input");
  private containersName = document.createElement("span");
  private containersNow = document.createElement("small");
  private status = document.createElement("p");
  private messages?: TopologyMessages;
  private settings?: Snapshot["discovery_settings"];
  private notified?: boolean;

  constructor(private hass: () => TopologyHass | undefined,
      turn: (key: NetworkControlKey, input: HTMLInputElement, status: HTMLElement) => void, openNotifications: () => void) {
    this.element.className = "discovery-settings";
    const devices = document.createElement("section"), scope = document.createElement("section");
    devices.className = scope.className = "nc-settings-block setting-rows";
    const row = (key: NetworkControlKey) => {
      const control = networkControlRow(key, input => turn(key, input, this.controlStatus));
      this.controls.set(key, control);
      return control.label;
    };
    // The notification of new devices: its state on one line, and the way to where it is set.
    const reminder = document.createElement("div"), text = document.createElement("span");
    reminder.className = "source-setting";
    text.className = "network-switch-text";
    text.append(this.noticeName, this.noticeNow);
    this.notice.type = "button";
    this.notice.className = "nc-button";
    this.notice.dataset.kind = "secondary";
    this.notice.dataset.open = "notifications";
    this.notice.onclick = () => openNotifications();
    reminder.append(text, this.notice);
    this.status.className = "display-hint";
    this.controlStatus.className = "display-hint control-status";
    this.controlStatus.setAttribute("role", "status");
    this.controlStatus.hidden = true;
    this.status.setAttribute("role", "status");
    const label = document.createElement("label"), name = document.createElement("span");
    label.className = "display-switch";
    name.className = "network-switch-text";
    name.append(this.containersName, this.containersNow);
    this.containers.type = "checkbox";
    this.containers.setAttribute("role", "switch");
    this.containers.onchange = () => void this.save();
    label.append(name, this.containers);
    devices.append(this.devicesTitle, row("automatic_discovery"), row("discovery_events"), this.controlStatus, reminder);
    scope.append(this.scopeTitle, label);
    this.element.append(devices, scope, this.status);
  }

  /** The section in a few words: how new devices are looked for. */
  summary(messages: TopologyMessages, snapshot: Snapshot | undefined): string {
    return snapshot?.network_controls?.automatic_discovery ? messages.settings.summary_discovery_auto : messages.settings.summary_discovery_manual;
  }

  /** ``notified`` is the switch of the notification of new devices, which the Notifications section holds. */
  update(messages: TopologyMessages, settings: Snapshot["discovery_settings"], notified: boolean | undefined) {
    this.messages = messages;
    this.settings = settings;
    this.notified = notified;
    const words = messages.discovery, hass = this.hass();
    this.devicesTitle.textContent = words.new_devices;
    this.scopeTitle.textContent = words.advanced;
    this.noticeName.textContent = messages.network_controls.discovery_notifications;
    this.noticeNow.textContent = notified === undefined ? "" : notified
      ? fillText(words.notification_on, {names: recipientNames(hass, hass?.language ?? "en", settings?.targets ?? [])}) : words.notification_off;
    this.notice.textContent = fillText(words.notification_open, {section: messages.settings.sections.alerts});
    this.containersName.textContent = words.arp;
    this.containersNow.textContent = settings?.virtual_neighbors ? words.containers_on : words.containers_off;
    this.containers.checked = settings?.virtual_neighbors ?? false;
    this.containers.disabled = !settings || this.containers.dataset.pending === "true";
  }

  /** Saves the scope of the search; a refusal is told under it and the switch shows the state in force again. */
  private async save() {
    const hass = this.hass(), control = this.containers;
    if (!hass) return;
    control.disabled = true;
    control.dataset.pending = "true";
    this.status.textContent = "";
    try {
      await hass.callWS({type:"ha_network_center/set_discovery_setting", setting:"virtual_neighbors", enabled:control.checked});
    } catch (error) {
      console.warn("[ha_network_center] Discovery preference update failed: code=%s", requestErrorCode(error));
      this.status.textContent = this.messages?.setting_save_failed ?? "";
    } finally {
      delete control.dataset.pending;
      control.disabled = false;
      if (this.messages) this.update(this.messages, this.settings, this.notified);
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
