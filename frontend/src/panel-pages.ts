// Panel pages reached from the tab bar: administration, configuration, journal, quality and inventory.

interface LanTopologyView {
  buildPanelPages: typeof lanTopologyBuildPanelPages;
}

LanTopologyView.prototype.buildPanelPages = lanTopologyBuildPanelPages;

function lanTopologyBuildPanelPages(this: LanTopologyView, root: ShadowRoot) : void {
  if (this.manage) {
    this.detailActions.append(this.deviceMaintenance, this.deviceSwitchedOff);
    this.administration.className = "administration";
    this.displayToggle.type = "checkbox";
    this.displayToggle.addEventListener("change", () => void this.setAnimations(this.displayToggle.checked));
    const displaySwitch = document.createElement("label");
    displaySwitch.className = "display-switch";
    displaySwitch.append(this.displayToggle, this.displayLabel);
    this.displayError.setAttribute("role", "alert");
    this.displaySection.append(this.displayTitle, displaySwitch, this.displayError);
    // Administration acts on the network; Configuration holds the lasting settings.
    this.changesArea.className = "view-content changes-area";
    this.changesArea.append(this.networkChanges.element);
    // Inventory holds the device review and the network inconsistencies; Administration the actions.
    this.inventoryPage.className = "administration inventory-page";
    this.inventoryPage.hidden = true;
    this.inventoryPage.append(this.networkInventory.element, this.conflictSection);
    this.qualityPage.className = "administration quality-page";
    this.qualityPage.hidden = true;
    this.qualityPage.append(this.networkQuality.element);
    // Administration is the workshop: its sections hold the actions on the network.
    this.administration.append(this.adminWorkshop.element);
    this.adminWorkshop.mount();
    this.optionsLink.type = "button";
    this.optionsLink.className = "options-link";
    this.optionsLink.onclick = () => {
      // Home Assistant's own navigation: the integration page holds "Configure".
      history.pushState(null, "", "/config/integrations/integration/ha_network_center");
      window.dispatchEvent(new CustomEvent("location-changed", {detail: {replace: false}}));
      console.debug("[ha_network_center] Opened the integration options");
    };
    this.optionsHint.className = "display-hint";
    this.optionsSection.append(this.optionsTitle, this.optionsHint, this.optionsLink);
    this.configuration.className = "administration configuration";
    this.configuration.hidden = true;
    const switches = document.createElement("div");
    switches.className="network-switches";
    for (const key of Object.keys(this.messages.network_controls) as NetworkControlKey[]) {
      const label = document.createElement("label");
      label.className = "display-switch";
      const input = document.createElement("input");
      input.type = "checkbox";
      input.setAttribute("role", "switch");
      input.dataset.control = key;
      input.onchange = () => void this.setNetworkControl(key, input);
      // One switch per line: its name and what it does on the left, the switch on the right.
      const text = document.createElement("span");
      text.className = "network-switch-text";
      const caption = document.createElement("span");
      const hint = document.createElement("small");
      text.append(caption, hint);
      this.networkControls.set(key, {input, caption, hint});
      label.append(text, input);
      switches.append(label);
    }
    this.wanSettingsButton.onclick = () => this.openNativeOptions("wan",this.messages.discovery.wan);
    this.observerButton.onclick = () => this.openNativeOptions("observer",this.messages.observer);
    this.sourcesSection.append(this.sourcesTitle,this.wanSettingsButton,this.observerButton,this.wifiInventory.element);
    this.operation.className = "operation";
    this.controlStatus.setAttribute("role","status");
    this.controlStatus.hidden = true;
    this.operation.append(this.operationTitle,switches,this.controlStatus);
    this.sourceControls.dataset.providers = "";
    this.sourceSearch.type = "search";
    this.sourceSearch.oninput = () => this.filterSourceControls();
    this.sourceFeedback.setAttribute("role","status");
    this.sourceControls.append(this.sourceControlsTitle,this.sourceHint,this.sourceSearch,this.sourceFeedback,this.sourceEmpty,this.sourceControlsBody);
    this.sourceControls.ontoggle = () => { if (this.sourceControls.open) void this.loadSourceControls(); };
    this.sourcesSection.prepend(this.sourceControls);
    this.sourcesSection.prepend(this.sourcesTitle);
    // Configuration in five sections; the alert rules follow the supervision thresholds.
    this.configuration.append(this.settingsLayout.element);
    this.settingsLayout.mount({
      operation: [this.operation],
      supervision: [this.supervisionSettings.element, this.alertRules.element],
      discovery: [this.discoverySettings.element],
      sources: [this.sourcesSection],
      display: [this.displaySection],
    });
    root.append(this.operationShortcut,this.journalReturn);
    root.append(this.administration, this.configuration, this.changesArea, this.qualityPage, this.inventoryPage);
  }
}
