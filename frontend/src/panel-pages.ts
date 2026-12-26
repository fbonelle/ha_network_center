// Panel pages reached from the tab bar: administration, configuration, journal, quality and inventory.

interface LanTopologyView {
  buildPanelPages: typeof lanTopologyBuildPanelPages;
}

LanTopologyView.prototype.buildPanelPages = lanTopologyBuildPanelPages;

function lanTopologyBuildPanelPages(this: LanTopologyView, root: ShadowRoot) : void {
  if (this.manage) {
    this.editEquipment.before(this.deviceMaintenance);
    this.detailExtras.append(this.deviceSwitchedOff);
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
    this.optionsLink.dataset.external = "";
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
    // Supervision opens on whether the network is watched, and from where; its delays follow.
    this.watching.className = "nc-settings-block setting-rows";
    const supervising = networkControlRow("supervision_enabled", input => void this.setNetworkControl("supervision_enabled", input));
    this.networkControls.set("supervision_enabled", supervising);
    this.controlStatus.className = "display-hint";
    this.controlStatus.setAttribute("role","status");
    this.controlStatus.hidden = true;
    this.watching.append(supervising.label, this.observerSetting.row, this.controlStatus);
    // Configuration in seven sections.
    this.configuration.append(this.settingsLayout.element);
    this.settingsLayout.mount({
      supervision: [this.watching, this.supervisionSettings.element],
      discovery: [this.discoverySettings.element],
      sources: [this.sourceSettings.element],
      agents: [this.agentSettings.element],
      alerts: [this.alertSettings.element],
      thresholds: [this.thresholdSettings.element],
      display: [this.displaySection],
    });
    root.append(this.administration, this.configuration, this.changesArea, this.qualityPage, this.inventoryPage);
  }
}
