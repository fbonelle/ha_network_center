// Record commands: the tabs of a record, the commands of its footer and the menu behind More.

interface LanTopologyView {
  recordCommands: typeof lanTopologyRecordCommands;
  syncRecordFooter: typeof lanTopologySyncRecordFooter;
  openRecordMenu: typeof lanTopologyOpenRecordMenu;
  renderRecordTabs: typeof lanTopologyRenderRecordTabs;
  leaveRecord: typeof lanTopologyLeaveRecord;
}

LanTopologyView.prototype.recordCommands = lanTopologyRecordCommands;
LanTopologyView.prototype.syncRecordFooter = lanTopologySyncRecordFooter;
LanTopologyView.prototype.openRecordMenu = lanTopologyOpenRecordMenu;
LanTopologyView.prototype.renderRecordTabs = lanTopologyRenderRecordTabs;
LanTopologyView.prototype.leaveRecord = lanTopologyLeaveRecord;

// The commands the record keeps behind More, in the order the menu lists them: those of the
// hidden holder that are offered, then what the state of the equipment allows.
function lanTopologyRecordCommands(this: LanTopologyView): {label: string; run?: () => void; href?: string; danger?: boolean}[] {
  const node = selectsEquipment(this.selection) ? this.snapshot?.nodes.find(item => item.node_id === this.selection) : undefined;
  const commands: {label: string; run?: () => void; href?: string; danger?: boolean}[] = [];
  if (!node) return commands;
  const offered = (button: HTMLButtonElement) => button.parentElement === this.detailExtras && !button.hidden;
  // In a record too narrow for its row, Maintenance waits behind More with the others.
  if (this.detailActions.hasAttribute("data-narrow") && this.deviceMaintenance.parentElement === this.detailActions && !this.deviceMaintenance.hidden) {
    commands.push({label: this.deviceMaintenance.textContent ?? "", run: () => this.deviceMaintenance.click()});
  }
  // Attaching elsewhere ends the line of the views in the list and the explorer: the record of a
  // narrow panel stands over that line, and the command then waits behind More as well.
  const covered = this.detailRegion.parentElement === this.detailDialog && !!this.moveButton.parentElement && !this.moveButton.hidden;
  if (offered(this.moveButton) || covered) commands.push({label: this.moveButton.textContent ?? "", run: () => this.moveButton.click()});
  // Switched off on purpose: declared while the equipment does not answer, withdrawn afterwards.
  if (offered(this.deviceSwitchedOff)) commands.push({label: this.deviceSwitchedOff.textContent ?? "", run: () => this.deviceSwitchedOff.click()});
  else if ((this.manage || this.hasAttribute("data-embedded")) && !node.switched_off && (node.own_status ?? node.effective_status) === "offline"
    && (node.setup?.tracking ?? "supervise") === "supervise") {
    commands.push({label: this.messages.mark_switched_off, run: () => void this.quickSwitchedOff(node.node_id)});
  }
  // How the equipment gets its address, for an equipment that has one of its own.
  if ((this.manage || this.hasAttribute("data-embedded")) && !node.unmanaged) {
    commands.push({label: this.messages.plan.assign_menu, run: () => this.declareReserved([node.node_id])});
  }
  // The same equipment in the other views of the Network tab, offered between those views only: from
  // another tab, or from a record shown as a window, such a command would leave the tab in view.
  const navigate = !this.recordWindow && panelViewGroup(this.view) ? this.navigateTo : undefined;
  if (navigate) {
    const views: [TopologyView, string][] = [["explorer", this.messages.view_in_explorer], ["diagram", this.messages.view_on_diagram],
      ["network_map", this.messages.view_in_constellation], ["network_graph", this.messages.view_on_map]];
    for (const [view, label] of views) if (view !== this.view) commands.push({label, run: () => {
      console.debug("[ha_network_center] Opened the selection in another view", view);
      navigate(view, node.node_id);
    }});
  }
  const device = this.detailExtras.querySelector("a");
  if (device) commands.push({label: device.textContent ?? "", href: device.getAttribute("href") ?? ""});
  // Last and apart from the others: what cannot be undone.
  if (this.manage || this.hasAttribute("data-embedded")) {
    commands.push({label: this.messages.removal.menu, danger: true, run: () => this.removeEquipment({nodeIds: [node.node_id]})});
  }
  return commands;
}

// One row, whatever the record offers: More when a command waits behind it, and the footer
// itself only while it has a command to show.
function lanTopologySyncRecordFooter(this: LanTopologyView) {
  // The Internet access, the sources and an empty record have nothing to pause or to declare.
  if (!selectsEquipment(this.selection)) this.deviceMaintenance.hidden = this.deviceSwitchedOff.hidden = true;
  const row = this.detailActions, buttons = [this.moreButton, this.deviceMaintenance, this.editEquipment];
  row.removeAttribute("data-narrow");
  this.moreButton.hidden = !this.recordCommands().length;
  row.hidden = !buttons.some(button => button.parentElement === row && !button.hidden);
  // A command cut short means the row is too narrow for its three commands: Maintenance
  // then joins the menu, and More and Edit keep their whole names.
  if (buttons.some(button => button.parentElement === row && !button.hidden && button.scrollWidth > button.clientWidth + 1)) {
    row.setAttribute("data-narrow", "");
    this.moreButton.hidden = !this.recordCommands().length;
  }
}

// More opens the commands as a short window over the view, like the choice of a maintenance.
function lanTopologyOpenRecordMenu(this: LanTopologyView) {
  const commands = this.recordCommands();
  if (!commands.length) return;
  const m = this.messages;
  const menu = this.recordMenu ??= new DialogShell("record-menu", m.record.close);
  menu.setHeader({icon: "mdi:dots-horizontal", title: this.detailTitle.textContent ?? "", subtitle: m.record.more_title});
  const list = document.createElement("div");
  list.className = "nc-menu-list";
  for (const command of commands) {
    if (command.href) {
      // The one way out of the panel: a page of Home Assistant, marked as such.
      const link = document.createElement("a");
      link.className = "nc-menu-item";
      link.href = command.href;
      link.dataset.external = "";
      link.title = m.opens_in_home_assistant;
      link.textContent = command.label;
      list.append(link);
      continue;
    }
    const item = document.createElement("button");
    item.type = "button";
    item.className = "nc-menu-item";
    item.textContent = command.label;
    item.toggleAttribute("data-danger", !!command.danger);
    item.onclick = () => {
      menu.dialog.close();
      command.run?.();
    };
    list.append(item);
  }
  menu.clearBanner();
  menu.body.replaceChildren(list);
  menu.setActions([{label: m.placement.close, kind: "secondary", onClick: () => menu.dialog.close()}]);
  menu.show(this.shadowRoot!);
}

/** Goes on once the record in view may leave: what waits to be saved in it is asked about first, on the tab that holds it. */
function lanTopologyLeaveRecord(this: LanTopologyView, onward: () => void) {
  const tab = this.tracking?.tab;
  if (!tab) { onward(); return; }
  if (tab.leaveRecord(onward)) return;
  if (this.record.tab !== "tracking") {
    this.record.tab = "tracking";
    this.render();
  }
  tab.focusQuestion();
}

// The record reads in tabs: its overview, its tracking and its reports (in the panel), what stops with it,
// its diagnostics, its last 24 hours and its last days. The tab list stands between the header and the
// body, which shows the parts of the tab in view.
function lanTopologyRenderRecordTabs(this: LanTopologyView, node: TopologyNode | undefined) {
  if (!node) {
    this.tracking?.tab.closed();
    this.recordTabs.hidden = true;
    delete this.detailContent.dataset.tab;
    // Without tabs the body is no tab panel.
    this.detailContent.removeAttribute("role");
    this.detailContent.removeAttribute("aria-labelledby");
    return;
  }
  const labels = this.messages.record_tabs;
  // What stops with an equipment is told of one that others depend on.
  const carries = this.snapshot?.nodes.some(item => item.node_id !== node.node_id && displayNode(item).parent_id === node.node_id);
  const tabs: RecordTab[] = ["overview", ...(this.tracking ? ["tracking" as const] : []), ...(carries ? ["impact" as const] : []), "diagnostic", "history", "life"];
  if (!tabs.includes(this.record.tab)) this.record.tab = "overview";
  const tab = this.record.tab;
  if (tab !== "tracking") this.tracking?.tab.leave();
  const signature = this.locale.language + "|" + tabs.join();
  if (this.recordTabs.dataset.signature !== signature) {
    this.recordTabs.dataset.signature = signature;
    this.recordTabs.setAttribute("aria-label", labels.label);
    // Each tab names the panel it shows, and the panel the tab that labels it.
    this.detailContent.id = "lan-record-panel";
    this.recordTabs.replaceChildren(...tabs.map(name => {
      const button = document.createElement("button");
      button.type = "button";
      button.setAttribute("role", "tab");
      button.id = "lan-record-tab-" + name;
      button.setAttribute("aria-controls", this.detailContent.id);
      button.dataset.tab = name;
      button.textContent = name === "impact" ? this.messages.impact.tab : labels[name];
      button.onclick = () => {
        if (this.record.tab === name) return;
        this.record.tab = name;
        console.debug("[ha_network_center] Record tab shown: tab=%s", name);
        this.render();
      };
      // The arrow keys move along the tabs, Home and End reach the first and the last, as in a tab list.
      button.onkeydown = event => {
        if (!["ArrowRight", "ArrowLeft", "Home", "End"].includes(event.key)) return;
        event.preventDefault();
        const buttons = [...this.recordTabs.querySelectorAll<HTMLButtonElement>("button")];
        const next = event.key === "Home" ? buttons[0] : event.key === "End" ? buttons[buttons.length - 1]
          : buttons[(buttons.indexOf(button) + (event.key === "ArrowRight" ? 1 : buttons.length - 1)) % buttons.length];
        next.focus();
        next.click();
      };
      return button;
    }));
  }
  for (const button of this.recordTabs.querySelectorAll<HTMLButtonElement>("button")) {
    const selected = button.dataset.tab === tab;
    button.setAttribute("aria-selected", String(selected));
    button.tabIndex = selected ? 0 : -1;
  }
  this.recordTabs.hidden = false;
  this.detailContent.dataset.tab = tab;
  this.detailContent.setAttribute("role", "tabpanel");
  this.detailContent.setAttribute("aria-labelledby", "lan-record-tab-" + tab);
  // Diagnostics and the last 24 hours are read when their tab is first shown.
  if ((tab === "diagnostic" || tab === "history") && !this.equipmentDiagnostic.element.open) this.equipmentDiagnostic.element.open = true;
}
