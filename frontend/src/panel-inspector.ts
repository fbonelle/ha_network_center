// Inspector: the details of the selected equipment or of the Internet access, and links to the other views.

interface LanTopologyView {
  renderDetails: typeof lanTopologyRenderDetails;
  renderInternetDetails: typeof lanTopologyRenderInternetDetails;
  renderViewLinks: typeof lanTopologyRenderViewLinks;
  renderRecordTabs: typeof lanTopologyRenderRecordTabs;
  radioBlock: typeof lanTopologyRadioBlock;
  portsBlock: typeof lanTopologyPortsBlock;
  pathRateBlock: typeof lanTopologyPathRateBlock;
  recordCommands: typeof lanTopologyRecordCommands;
  syncRecordFooter: typeof lanTopologySyncRecordFooter;
  openRecordMenu: typeof lanTopologyOpenRecordMenu;
}

LanTopologyView.prototype.renderDetails = lanTopologyRenderDetails;
LanTopologyView.prototype.renderInternetDetails = lanTopologyRenderInternetDetails;
LanTopologyView.prototype.renderViewLinks = lanTopologyRenderViewLinks;
LanTopologyView.prototype.renderRecordTabs = lanTopologyRenderRecordTabs;
LanTopologyView.prototype.radioBlock = lanTopologyRadioBlock;
LanTopologyView.prototype.portsBlock = lanTopologyPortsBlock;
LanTopologyView.prototype.pathRateBlock = lanTopologyPathRateBlock;
LanTopologyView.prototype.recordCommands = lanTopologyRecordCommands;
LanTopologyView.prototype.syncRecordFooter = lanTopologySyncRecordFooter;
LanTopologyView.prototype.openRecordMenu = lanTopologyOpenRecordMenu;

function lanTopologyRenderDetails(this: LanTopologyView, statuses: Record<string, string>) {
  // The footer names the command in one word; its full name is its accessible name.
  this.editEquipment.textContent = this.messages.record.edit_short;
  this.editEquipment.setAttribute("aria-label", this.messages.discovery.edit);
  this.editEquipment.title = this.messages.discovery.edit;
  this.moreButton.textContent = "⋯ " + this.messages.record.more;
  this.moreButton.setAttribute("aria-label", this.messages.record.more_title);
  this.editEquipment.hidden = !this.selection || this.selection === "wan" || !(this.manage || this.hasAttribute("data-embedded") || this.config?.editable);
  if (this.selection === "wan" && this.snapshot) {
    this.renderInternetDetails();
    this.syncRecordFooter();
    return;
  }
  const node = this.snapshot?.nodes.find((item) => item.node_id === this.selection);
  this.renderViewLinks(node);
  // In the panel, the explorer and the constellation keep the details column even when nothing
  // is selected, so opening details never resizes them; the schematic gives that width
  // to the drawing until a device is chosen. The overview and the infrastructure keep the
  // place of the record beside their blocks, in the panel and in a card, on a wide view.
  const reserved = !node && (this.view === "overview" || this.view === "infrastructure"
    || (this.hasAttribute("data-embedded") && ["explorer","network_map"].includes(this.view)));
  this.detailRegion.hidden = !node && !reserved;
  this.detailRegion.toggleAttribute("data-empty", reserved);
  this.positionInspector();
  if (!node) {
    this.renderRecordTabs(undefined);
    if (this.selection) this.clearDetails();
    // The hint follows the language: Home Assistant may report it after the first draw.
    if (reserved && this.record.renderKey !== "empty:" + this.locale.language) {
      const hint = document.createElement("p");
      hint.className = "inspector-empty";
      hint.textContent = this.messages.select_device_hint;
      this.detailContent.replaceChildren(hint);
      this.detailTitle.textContent = "";
      this.detailBadges.replaceChildren();
      this.detailIdentity.replaceChildren();
      this.diagnosticFold.hidden = true;
      this.moveButton.hidden = true;
      this.detailActions.querySelector("a")?.remove();
    }
    this.record.renderKey = reserved ? "empty:" + this.locale.language : "";
    this.syncRecordFooter();
    return;
  }
  // The ellipsis says that a choice of duration follows.
  this.deviceMaintenance.textContent = this.messages.maintenance + "…";
  // Maintenance is offered where it pauses something: not on observed equipment alone.
  this.deviceMaintenance.hidden = !maintenancePauses(this.snapshot?.nodes ?? [], node.node_id);
  this.deviceSwitchedOff.textContent = this.messages.withdraw_switched_off;
  this.deviceSwitchedOff.hidden = !node.switched_off;
  this.deviceSwitchedOff.disabled = this.busy;
  this.moveButton.hidden = !!node.is_root || (!this.manage && !this.hasAttribute("data-embedded") && !this.config.editable);
  this.moveButton.textContent = this.messages.placement.edit;
  this.detailTitle.textContent = node.name;
  this.detailClose.title = this.messages.close_details;
  this.detailClose.setAttribute("aria-label", this.messages.close_details);
  const parent = this.snapshot?.nodes.find((item) => item.node_id === node.parent_id);
  const router = this.snapshot?.nodes.find(item => item.node_id === node.network_router_id);
  const ap = this.snapshot?.nodes.find(item => item.node_id === (node.observed_wifi_parent_id ?? node.estimated_wifi_parent_id));
  const activeIncidents = this.snapshot?.incidents.filter((incident) =>
    incident.cause === node.node_id || incident.affected?.includes(node.node_id)).length;
  const downstream = this.snapshot?.nodes.filter(item =>
    (item.parent_id ?? item.observed_wifi_parent_id ?? item.estimated_wifi_parent_id ?? item.network_router_id) === node.node_id).length ?? 0;
  // Evidence is served with the details, not in the snapshot: when the equipment's published
  // row changes while its record is open, its evidence is read again.
  if (this.record.details && this.record.row !== undefined && this.record.row !== this.rowSignature(node.node_id)) {
    void this.refreshDetails(node.node_id);
  }
  this.equipmentDiagnostic.update(node,this.record.details,this.snapshot!,this.messages);
  this.renderRecordTabs(node);
  // What the inventory holds for this equipment, once it was read: the record names it beside its tracking.
  const trackingFacts = this.trackingWindow?.facts(node.node_id);
  const key = JSON.stringify([this.locale.language, downstream, node, parent?.name, router?.name, ap?.name, activeIncidents, this.record.details, this.record.error,
    trackingFacts, this.record.trackingUnreadable, this.record.linkHistory?.samples, this.record.linkHistory?.end,
    (this.snapshot?.wifi_proposals ?? []).filter(item => item.node_id === node.node_id).length,
    // The age of a signal is written in minutes, and the levels follow the thresholds in force.
    node.link_quality?.signal_dbm != null ? Math.floor(Date.now() / 60_000) : 0, this.snapshot?.thresholds]);
  if (key === this.record.renderKey) {
    this.syncRecordFooter();
    return;
  }
  this.record.renderKey = key;
  const reasons: Record<string, string> = this.messages.reasons;
  this.detailIdentity.replaceChildren(equipmentIcon(node.node_type, node.icon));
  this.detailBadges.replaceChildren(statusPill(node.effective_status, statuses[node.effective_status] ?? this.messages.unknown));
  if (node.link && node.link !== "unknown" || node.wifi_band_ghz) this.appendBand(this.detailBadges, node);
  this.detailBadges.append(topologyRole(downstream,this.locale));
  // The facts read in groups, each under its title; a group left empty is not shown.
  const facts = document.createElement("div");
  facts.className = "inspector-facts";
  const technical = document.createElement("dl");
  let rows = technical;
  const group = (title: string) => {
    const section = document.createElement("section");
    section.className = "fact-group";
    const heading = document.createElement("h4");
    heading.textContent = title;
    rows = document.createElement("dl");
    section.append(heading, rows);
    facts.append(section);
  };
  // A value keeps its row to itself; where it comes from, or when it was read, stands on a
  // quieter second line.
  const add = (label: string, value: string | number | null | undefined, note = "") => {
    if (value === null || value === undefined) return;
    const term = document.createElement("dt");
    const description = document.createElement("dd");
    term.textContent = label;
    description.textContent = String(value);
    if (note) {
      const origin = document.createElement("small");
      origin.className = "fact-note";
      origin.textContent = note;
      description.append(origin);
    }
    rows.append(term, description);
  };
  if (node.own_status !== node.effective_status) add(this.messages.own_status, node.own_status ? statuses[node.own_status] ?? node.own_status : null);
  add(this.messages.reason, node.reason ? reasons[node.reason] ?? node.reason : null);
  add(this.messages.confidence, node.confidence
    ? ({ confirmed: this.messages.confirmed, inferred: this.messages.inferred,
         unknown: this.messages.unknown }[node.confidence] ?? node.confidence) : null);
  const org = node.organization;
  if (node.wifi_band_ghz != null || node.link === "wifi" || node.observed_wifi_parent_id) {
    const band = this.bandLabel(node) || this.messages.unknown;
    // A band read from the client's BSSID, or deduced from a network name on a single band, says so.
    add(this.messages.wifi_band, node.wifi_band_source === "bssid" ? band + " · BSSID"
      : node.wifi_band_source === "ssid" ? band + " · " + this.messages.radios.band_deduced : band);
  }
  // The radio of its access point gives the Wi-Fi standard and the declared capacity of the link.
  if (node.wifi_standard || node.wifi_rate_mbps) {
    add(this.messages.radios.link, [node.wifi_standard ? this.messages.radios.standards[node.wifi_standard] : "",
      node.wifi_rate_mbps ? rateText(this.locale.language, node.wifi_rate_mbps) : "", this.messages.radios.link_declared]
      .filter(Boolean).join(" · "));
  }
  if (node.reported_medium) add(this.messages.filter_device_link, this.messages.link_options[node.reported_medium as keyof typeof this.messages.link_options]);
  add("SSID", node.observed_ssid);
  add(this.messages.usual_ssid, node.usual_ssid || null);
  add("BSSID", node.observed_bssid);
  const sourceQuality: Record<string, string> = this.messages.source_quality;
  for (const [kind, reading] of Object.entries(this.record.details?.wifi_diagnostics ?? {})) {
    const accessPoint = this.snapshot?.nodes.find(item => item.node_id === reading.access_point);
    const band = reading.band == null ? "" : reading.band.toLocaleString(this.locale.language) + " GHz";
    const timestamp = reading.at == null ? "" : formatTopologyMoment(this.locale.language, reading.at * 1000);
    add(kind.toUpperCase(), [sourceQuality[reading.quality], reading.entity, reading.value, accessPoint?.name, band, timestamp]
      .filter(Boolean).join(" · "));
  }
  if (node.wifi_issues?.length) {
    add(this.messages.filter_device_link, this.messages.link_options[node.link as keyof typeof this.messages.link_options] ?? this.messages.unknown);
    for (const [kind, observation] of Object.entries(this.record.details?.wifi_evidence ?? {})) {
      add(kind === "link" ? this.messages.filter_device_link : kind.toUpperCase(),
        [observation.value, observation.entity,formatTopologyMoment(this.locale.language, observation.at*1000)].join(" · "));
    }
  }
  // The addresses come first: the MAC address identifies the equipment, its IP address follows it.
  group(this.messages.record.group_addresses);
  const a = this.messages.addresses;
  const lacks = new Set(node.address_missing ?? []);
  const editable = this.manage || this.hasAttribute("data-embedded") || !!this.config.editable;
  const flag = (missing: boolean) => {
    if (!missing) return;
    const value = rows.lastElementChild as HTMLElement;
    value.dataset.missing = "";
    value.title = a.missing_hint;
    if (!editable) return;
    const enter = document.createElement("button");
    enter.type = "button";
    enter.className = "secondary-action";
    enter.textContent = a.enter;
    enter.onclick = () => this.editEquipment.click();
    value.append(" ", enter);
  };
  add(a.mac, macText(node) || (node.unmanaged ? a.none_expected : a.unknown));
  flag(lacks.has("mac"));
  // Behind a router no source can read the MAC address: the record says why it has to be typed.
  if (lacks.has("mac") && node.mac_off_link) {
    const why = document.createElement("small");
    why.className = "inspector-note";
    why.textContent = a.mac_off_link;
    rows.lastElementChild?.append(why);
  }
  // An equipment that does not answer keeps its last address, with the time it was last observed.
  const seenAt = this.record.details?.ip_at;
  const origin = !node.ip ? "" : node.ip_source === "manual" ? a.sources.manual
    : node.ip_source ? this.format(a.source, {source: addressSourceLabel(this.messages, node.ip_source)}) : "";
  const lastKnown = node.ip && node.effective_status !== "online" && seenAt
    ? this.format(a.last_known, {when: formatTopologyMoment(this.locale.language, seenAt * 1000)}) : "";
  add(this.messages.ip_address, node.ip ?? (node.unmanaged ? a.none_expected : lacks.has("ip") ? a.unknown : a.never_seen),
    node.ip ? [lastKnown, origin, node.ip_assignment ? this.messages.plan["assignment_" + node.ip_assignment as "assignment_reserved"] : ""]
      .filter(Boolean).join(" · ") : "");
  flag(lacks.has("ip"));
  if (node.suggested_name) {
    add(a.hostname, node.suggested_name, node.suggested_name_source === "reverse_dns" ? a.reverse_note : "");
    if (editable) {
      const rename = document.createElement("button");
      rename.type = "button";
      rename.className = "secondary-action";
      rename.textContent = this.format(a.rename, {name: node.suggested_name});
      rename.disabled = this.busy;
      rename.onclick = () => void this.takeReportedName(node.node_id, node.suggested_name!);
      rows.lastElementChild?.append(" ", rename);
    }
  }
  group(this.messages.record.group_location);
  add(this.messages.physical_parent, parent?.name);
  // Outside the views of the Network tab nothing shows where the equipment stands: the
  // record names the path from the root down to its parent.
  if (this.recordWindow || !panelViewGroup(this.view)) {
    const byId = new Map((this.snapshot?.nodes ?? []).map(item => [item.node_id, item]));
    const chain: string[] = [], seen = new Set<string>();
    for (let above = parent; above && !seen.has(above.node_id); above = above.parent_id ? byId.get(above.parent_id) : undefined) {
      seen.add(above.node_id);
      chain.unshift(above.name);
    }
    if (chain.length > 1) add(this.messages.diagnosis.path, chain.join(" › "));
  }
  add(this.messages.room, org?.area);
  add(this.messages.floor_name, org?.floor);
  add(this.messages.ha_labels, org?.labels?.join(", ") || null);
  if (!node.access_point_unknown || node.parent_id) add(this.messages.network_router, router?.name);
  if (ap) add(node.observed_wifi_parent_id ? this.messages.wifi_observed : estimatedLabel(this.messages, node), ap.name);
  // The last access point observed, with its time, while nothing current places the client.
  const lastAp = !ap && node.link !== "wired" ? this.snapshot?.nodes.find(item => item.node_id === node.last_wifi_parent_id) : undefined;
  if (lastAp) add(this.messages.wifi_last_known, lastAp.name,
    node.last_wifi_at == null ? "" : formatTopologyMoment(this.locale.language, node.last_wifi_at * 1000));
  // A Wi-Fi client its router places on its network without naming the access point: the
  // record says so and offers the same question as the clients to place.
  if (!ap && !lastAp && !parent && router && node.link === "wifi" && !node.access_point_unknown) {
    const waiting = this.messages.waiting_placement;
    add(waiting.access_point_label, waiting.not_reported_by_router);
    if (this.manage || this.config.editable) {
      const choose = document.createElement("button");
      choose.type = "button";
      choose.className = "secondary-action";
      choose.textContent = waiting.choose;
      choose.disabled = this.busy;
      choose.onclick = () => this.openWaitingPlacement([node.node_id]);
      rows.lastElementChild?.append(" ", choose);
    }
  }
  // A client without a declared link that the router sees on a cable: the record says so and
  // asks where it is plugged in, never for an access point.
  if (!parent && router && seenWired(node) && !node.access_point_unknown) {
    const waiting = this.messages.waiting_placement;
    add(waiting.wired_label, waiting.wired_seen);
    if (this.manage || this.config.editable) {
      const choose = document.createElement("button");
      choose.type = "button";
      choose.className = "secondary-action";
      choose.textContent = waiting.choose_wired;
      choose.disabled = this.busy;
      choose.onclick = () => this.openWaitingPlacement([node.node_id]);
      rows.lastElementChild?.append(" ", choose);
    }
  }
  // An accepted unknown access point stays reversible from the record.
  if (node.access_point_unknown && !node.parent_id) {
    const waiting = this.messages.waiting_placement;
    add(this.messages.network_router, [router?.name, waiting.not_reported].filter(Boolean).join(" · "));
    if (this.manage || this.config.editable) {
      const again = document.createElement("button");
      again.type = "button";
      again.className = "secondary-action";
      again.textContent = waiting.ask_again;
      again.disabled = this.busy;
      again.onclick = () => void this.askAccessPointAgain(node.node_id);
      rows.lastElementChild?.append(" ", again);
    }
  }

  add(this.messages.declared_speed, this.linkSpeed(node));
  if (node.parent_port != null) add(this.messages.ports.parent_port, this.format(this.messages.ports.port, {number: node.parent_port}));
  group(this.messages.record.group_hardware);
  // Manufacturer and model: what an administrator typed, else what the most precise source reports.
  const identity = node.identity;
  const hardware = [identity?.manufacturer ?? org?.manufacturer, identity?.model ?? org?.model].filter(Boolean).join(" · ");
  const origins = [...new Set([identity?.manufacturer_source, identity?.model_source].filter((value): value is string => !!value))];
  const reported = origins.filter(value => value !== "manual");
  const filled = !origins.length ? "" : !reported.length ? a.hardware_manual
    : this.format(a.hardware_auto, {source: reported.map(value => addressSourceLabel(this.messages, value)).join(", ")});
  add(this.messages.hardware_model, hardware || null, filled);
  add(this.messages.power, node.power_watts == null ? null : `${node.power_watts.toLocaleString(this.locale.language)} W`);
  this.linkQualityFacts(node, group, add, () => rows);
  group(this.messages.record.group_state);
  add(this.messages.measured_link_rate,
    node.traffic_mbps == null ? null : `${node.traffic_mbps.toLocaleString(this.locale.language)} Mbit/s`);
  if (node.maintenance_inherited) add(this.messages.maintenance, this.messages.inherited);
  // A branch that supervises nothing has no coverage to give.
  if (node.branch?.counts.supervised) add(this.messages.branch_coverage,
    `${node.branch.counts.known}/${node.branch.counts.supervised}`);
  if (activeIncidents) add(this.messages.active_incidents, activeIncidents);
  const source = node.source ?? this.record.details?.source;
  const sourceLabels: Record<string, string> = this.messages.source_labels;
  add(this.messages.active_source, source ? sourceLabels[source] ?? source : null);
  // Age of the newest positive observation, in the largest unit that fits.
  const evidence = this.record.details?.last_evidence;
  if (evidence != null) {
    const age = Math.max(0, Date.now() / 1000 - evidence);
    const [amount, unit]: [number, Intl.RelativeTimeFormatUnit] = age < 60 ? [age, "second"] : age < 3600 ? [age / 60, "minute"]
      : age < 86400 ? [age / 3600, "hour"] : [age / 86400, "day"];
    add(this.messages.last_evidence, new Intl.RelativeTimeFormat(this.locale.language, {numeric:"auto"}).format(-Math.floor(amount), unit));
  }
  rows = technical;
  add(this.messages.oui_vendor, this.record.details?.network_info?.oui?.join(", "));
  add("SSDP / UPnP", this.record.details?.network_info?.ssdp?.join(", "));
  add("mDNS / DNS-SD", this.record.details?.network_info?.mdns?.join(", "));
  add(this.messages.connectivity_source, this.record.details?.state_entity);
  const qualities: Record<string, string> = this.messages.source_quality;
  const scopes: Record<string, string> = this.messages.source_scope;
  if (node.last_checkin != null && node.checkin_due != null) {
    add(this.messages.last_checkin, formatTopologyMoment(this.locale.language, node.last_checkin * 1000));
    add(this.messages.checkin_due, formatTopologyMoment(this.locale.language, node.checkin_due * 1000));
    if (node.reason === "checkin_overdue") add(this.messages.reasons.checkin_overdue,
      Math.max(0, Math.floor(Date.now()/1000-node.checkin_due)).toLocaleString(this.locale.language, {style:"unit",unit:"second"}));
  }
  const services = document.createElement("div");
  services.className = "inspector-services";
  if (node.services?.length) {
    const heading = document.createElement("h4");
    heading.textContent = this.messages.service_monitors;
    services.append(heading);
  }
  for (const service of node.services ?? []) {
    const status = service.quality === "online" ? this.messages.wan_status.online : qualities[service.quality];
    const serviceRow = document.createElement("div");
    serviceRow.textContent = service.name;
    serviceRow.append(statusPill(service.quality === "service_down" ? "offline" : service.quality, status ?? this.messages.unknown));
    services.append(serviceRow);
  }
  rows = technical;
  const diagnostics = this.record.details?.source_diagnostics;
  if (diagnostics) {
    const connectivity = diagnostics.connectivity;
    add(this.messages.connectivity_measurement, [
      connectivity.provider && sourceLabels[connectivity.provider],
      qualities[connectivity.quality],
      connectivity.scope && scopes[connectivity.scope],
    ].filter(Boolean).join(" · "));
    if (connectivity.max_age) add(this.messages.connectivity_max_age,
      connectivity.max_age.toLocaleString(this.locale.language, { style: "unit", unit: "second" }));
  }
  for (const [label, entity, quality] of [
    [this.messages.power_sensor, this.record.details?.power_sensor, diagnostics?.power],
    [this.messages.traffic_rate_sensor, this.record.details?.traffic_sensor, diagnostics?.traffic],
    [this.messages.observed_switch, this.record.details?.power_switch, diagnostics?.power_switch],
  ] as const) {
    const description = [entity, quality && qualities[quality]].filter(Boolean).join(" · ");
    if (description) add(label, description);
  }
  for (const section of Array.from(facts.children)) if (!section.querySelector("dt")) section.remove();
  this.detailContent.replaceChildren(facts);
  // An access point, router or gateway says what it broadcasts, and opens the window that declares it.
  if (["access_point", "router", "gateway"].includes(node.node_type ?? "")) this.detailContent.append(this.radioBlock(node, editable));
  // A switch shows its declared ports; any equipment, the smallest declared capacity on its path.
  if (node.node_type === "switch") this.detailContent.append(this.portsBlock(node, editable));
  if (node.path_rate) this.detailContent.append(this.pathRateBlock(node));
  // In the panel the record says how the equipment is tracked and opens the window that
  // changes it: the one a configured row of the inventory opens, over the view in use.
  const trackingWindow = this.trackingWindow;
  if (trackingWindow) {
    const language = this.locale.language, r = this.messages.record, w = this.messages.workshop;
    const counted = (count: number, one: string, other: string) =>
      formatTopologyMessage(new Intl.PluralRules(language).select(count) === "one" ? one : other, language, {count});
    const block = document.createElement("div");
    block.className = "record-tracking-summary";
    const name = document.createElement("span");
    name.className = "record-tracking-name";
    name.textContent = this.messages.record_tabs.tracking;
    const state = document.createElement("strong");
    state.textContent = {supervise: w.tracking_supervise, observe: w.tracking_observe, ignore: w.tracking_ignore}[node.setup?.tracking ?? "supervise"];
    const line = document.createElement("p");
    line.append(state, [
      trackingFacts?.entities ? counted(trackingFacts.entities, r.entities_optional_one, r.entities_optional_other) : "",
      trackingFacts?.reports ? counted(trackingFacts.reports, r.reports_attached_one, r.reports_attached_other) : "",
    ].filter(Boolean).map(text => " · " + text).join(""));
    const open = document.createElement("button");
    open.type = "button";
    open.className = "secondary-action record-tracking-open";
    open.setAttribute("aria-haspopup", "dialog");
    open.textContent = this.messages.record_tabs.tracking + "…";
    open.onclick = async () => {
      const nodeId = node.node_id;
      open.disabled = true;
      const opened = await trackingWindow.open(nodeId);
      open.disabled = false;
      if (this.selection !== nodeId) return;
      // The inventory was read for the window: the record shows what it holds, or says that
      // it cannot be read, in which case the button reads it again.
      this.record.trackingUnreadable = !opened;
      if (!opened) console.warn("[ha_network_center] Tracking window unavailable: inventory not read");
      this.render();
    };
    // Asked from the tracking window, the record names its tracking without the way back
    // to that window, which stays open under it.
    block.append(name, line, ...(this.recordFromTracking ? [] : [open]));
    if (this.record.trackingUnreadable) {
      const unreadable = document.createElement("p");
      unreadable.className = "record-tracking-unreadable";
      unreadable.setAttribute("role", "status");
      unreadable.textContent = r.unreadable_text;
      block.append(unreadable);
    }
    this.detailContent.append(block);
  }
  this.diagnosticRows.replaceChildren(...Array.from(technical.children));
  this.diagnosticFold.hidden = !this.diagnosticRows.childElementCount;
  if (services.childElementCount) this.detailContent.append(services);
  this.equipmentDiagnostic.element.append(this.diagnosticFold);
  this.detailContent.append(this.equipmentDiagnostic.element);
  this.detailActions.querySelector("a")?.remove();
  if (node.wifi_issues?.length) {
    const issueLabels: Record<string,string> = this.messages.wifi_issue;
    const issues = document.createElement("ul");
    const issueHints: Record<string,string> = this.messages.wifi_issue_hints;
    for (const key of node.wifi_issues) {
      const li = document.createElement("li");
      li.textContent = issueLabels[key] ?? key;
      // What to do about it, when the issue has a usual remedy.
      if (issueHints[key]) {
        const hint = document.createElement("small");
        hint.className = "issue-hint";
        hint.textContent = issueHints[key];
        li.append(hint);
      }
      issues.append(li);
    }
    const settings = document.createElement("a");
    settings.href = "/config/integrations/integration/ha_network_center";
    settings.textContent = this.messages.integration_options;
    settings.className = "issue-settings";
    settings.dataset.external = "";
    settings.title = this.messages.opens_in_home_assistant;
    this.detailContent.prepend(issues,settings);
  }
  if (!this.record.details) {
    const message = document.createElement("p");
    message.setAttribute("role", "status");
    message.textContent = this.record.error
      ? this.messages.monitoring_sources_unavailable
      : this.messages.loading_monitoring_sources;
    this.detailContent.append(message);
  }
  if (this.record.details?.source_device_id && /^[a-z0-9_-]+$/i.test(this.record.details.source_device_id)) {
    const link = document.createElement("a");
    link.href = `/config/devices/device/${encodeURIComponent(this.record.details.source_device_id)}`;
    link.textContent = this.messages.open_original_device;
    // This link leaves Network Center for a page of Home Assistant, and says so.
    link.dataset.external = "";
    link.title = this.messages.opens_in_home_assistant;
    this.detailExtras.prepend(link);
  }
  this.syncRecordFooter();
}

// The commands the record keeps behind More, in the order the menu lists them: those of the
// hidden holder that are offered, then what the state of the equipment allows.
function lanTopologyRecordCommands(this: LanTopologyView): {label: string; run?: () => void; href?: string}[] {
  const node = this.selection && this.selection !== "wan" ? this.snapshot?.nodes.find(item => item.node_id === this.selection) : undefined;
  const commands: {label: string; run?: () => void; href?: string}[] = [];
  if (!node) return commands;
  const offered = (button: HTMLButtonElement) => button.parentElement === this.detailExtras && !button.hidden;
  // In a record too narrow for its row, Maintenance waits behind More with the others.
  if (this.detailActions.hasAttribute("data-narrow") && this.deviceMaintenance.parentElement === this.detailActions && !this.deviceMaintenance.hidden) {
    commands.push({label: this.deviceMaintenance.textContent ?? "", run: () => this.deviceMaintenance.click()});
  }
  if (offered(this.moveButton)) commands.push({label: this.moveButton.textContent + "…", run: () => this.moveButton.click()});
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
  if (!this.viewLinks.hidden) {
    for (const link of Array.from(this.viewLinks.querySelectorAll("button"))) commands.push({label: link.textContent ?? "", run: () => link.click()});
  }
  const device = this.detailExtras.querySelector("a");
  if (device) commands.push({label: device.textContent ?? "", href: device.getAttribute("href") ?? ""});
  return commands;
}

// One row, whatever the record offers: More when a command waits behind it, and the footer
// itself only while it has a command to show.
function lanTopologySyncRecordFooter(this: LanTopologyView) {
  // The Internet access and an empty record have nothing to pause or to declare.
  if (!this.selection || this.selection === "wan") this.deviceMaintenance.hidden = this.deviceSwitchedOff.hidden = true;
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

// The record reads in tabs: its overview, its diagnostics and its last 24 hours. The tab list
// stands between the header and the body, which shows the parts of the tab in view.
function lanTopologyRenderRecordTabs(this: LanTopologyView, node: TopologyNode | undefined) {
  if (!node) {
    this.recordTabs.hidden = true;
    delete this.detailContent.dataset.tab;
    // Without tabs the body is no tab panel.
    this.detailContent.removeAttribute("role");
    this.detailContent.removeAttribute("aria-labelledby");
    return;
  }
  const labels = this.messages.record_tabs;
  const tabs: RecordTab[] = ["overview", "diagnostic", "history"];
  if (!tabs.includes(this.record.tab)) this.record.tab = "overview";
  const tab = this.record.tab;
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
      button.textContent = labels[name];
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

// The Internet has no topology record: its details come from the WAN report and
// from the line entities, formatted as Home Assistant formats them.
function lanTopologyRenderInternetDetails(this: LanTopologyView) {
  this.renderRecordTabs(undefined);
  const wan = this.snapshot?.wan ?? {status:"unknown", quality:{}, metrics:{}};
  const states = this.current?.states ?? {};
  const lines = (wan.line_entities ?? []).map(id => [id, states[id]] as const);
  const key = JSON.stringify(["wan", this.locale.language, wan, lines.map(([id,state]) => [id, state?.state, state?.attributes])]);
  this.detailRegion.hidden = false;
  this.detailRegion.removeAttribute("data-empty");
  this.positionInspector();
  if (key === this.record.renderKey) return;
  this.record.renderKey = key;
  const wanStatus: Record<string, string> = this.messages.wan_status;
  const metricLabels: Record<string, string> = this.messages.metric_labels;
  this.moveButton.hidden = true;
  this.detailTitle.textContent = "Internet";
  this.detailClose.title = this.messages.close_details;
  this.detailClose.setAttribute("aria-label", this.messages.close_details);
  this.detailIdentity.replaceChildren(equipmentIcon("internet"));
  this.detailBadges.replaceChildren(statusPill(wan.status, wanStatus[wan.status] ?? this.messages.unknown));
  const facts = document.createElement("dl");
  facts.className = "inspector-facts";
  const add = (label: string, value: string | null | undefined) => {
    if (value == null || value === "") return;
    const term = document.createElement("dt");
    const description = document.createElement("dd");
    term.textContent = label;
    description.textContent = value;
    facts.append(term, description);
  };
  add(this.messages.access_type, this.accessLabel(wan.access));
  for (const [role, label] of Object.entries(metricLabels)) {
    if (!wan.quality[role] || wan.quality[role] === "not_configured") continue;
    const metric = wan.metrics[role];
    add(label, metric ? metric.value.toLocaleString(this.locale.language) + " " + metric.unit
      : wan.quality[role] === "failed_measurement" ? this.messages.failed_measurement : this.messages.no_measurement);
  }
  for (const [id, state] of lines) {
    const name = typeof state?.attributes?.friendly_name === "string" ? state.attributes.friendly_name : id;
    const unit = typeof state?.attributes?.unit_of_measurement === "string" ? " " + state.attributes.unit_of_measurement : "";
    add(name, state ? this.current?.formatEntityState?.(state) ?? state.state + unit : this.messages.unknown);
  }
  this.detailContent.replaceChildren(facts);
  this.diagnosticFold.hidden = true;
  this.detailActions.querySelector("a")?.remove();
  console.debug("[ha_network_center] Internet details rendered: line_entities=%d", lines.length);
}

function lanTopologyRenderViewLinks(this: LanTopologyView, node: TopologyNode | undefined) {
  const targets: [TopologyView, string][] = [
    ["explorer", this.messages.view_in_explorer],
    ["diagram", this.messages.view_on_diagram],
    ["network_map", this.messages.view_in_constellation],
  ];
  // Offered between the views of the Network tab only: from another tab or from a record
  // shown as a window, such a link would leave the tab in view.
  const navigate = !this.recordWindow && panelViewGroup(this.view) ? this.navigateTo : undefined;
  const links = node && navigate ? targets.filter(([view]) => view !== this.view).map(([view, label]) => {
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.viewLink = view;
    button.textContent = label;
    button.onclick = () => {
      console.debug("[ha_network_center] Opened the selection in another view", view);
      navigate(view, node.node_id);
    };
    return button;
  }) : [];
  this.viewLinks.replaceChildren(...links);
  this.viewLinks.hidden = !links.length;
}

/**
 * What a radio equipment broadcasts: one column per radio with its band, standard and
 * declared capacity, one row per network name. A cell names the end of the BSSID that
 * pair answers with, or says that the name is not broadcast on that radio.
 */
function lanTopologyRadioBlock(this: LanTopologyView, node: TopologyNode, editable: boolean): HTMLElement {
  const words = this.messages.radios, language = this.locale.language;
  const block = document.createElement("div");
  block.className = "record-radios";
  const head = document.createElement("div");
  head.className = "record-radios-head";
  const title = document.createElement("strong");
  title.textContent = this.messages.wifi;
  head.append(title);
  const role = [node.mesh_role ? words.mesh_roles[node.mesh_role] : "", node.backhaul ? words.backhauls[node.backhaul] : ""]
    .filter(Boolean).join(" · ");
  if (role) {
    const chip = document.createElement("span");
    chip.className = "record-radios-role";
    chip.textContent = role;
    head.append(chip);
  }
  block.append(head);
  const radios = node.wifi_radios ?? [];
  const names = [...new Set(radios.flatMap(radio => radio.networks.map(network => network.ssid ?? "")))];
  if (!radios.length) {
    const none = document.createElement("p");
    none.className = "record-radios-none";
    none.textContent = words.undeclared;
    block.append(none);
  } else {
    const table = document.createElement("table");
    const header = table.createTHead().insertRow();
    const corner = document.createElement("th");
    corner.scope = "col";
    corner.textContent = words.network;
    header.append(corner);
    for (const radio of radios) {
      const cell = document.createElement("th");
      cell.scope = "col";
      const band = document.createElement("strong");
      band.textContent = radio.band_ghz == null ? words.band_unknown : bandText(language, radio.band_ghz);
      cell.append(band);
      for (const text of radio.band_ghz == null ? [] : [radio.standard ? words.standards[radio.standard] : "",
        radio.max_rate_mbps ? rateText(language, radio.max_rate_mbps) : words.rate_unknown].filter(Boolean)) {
        const line = document.createElement("small");
        line.textContent = text;
        cell.append(line);
      }
      header.append(cell);
    }
    const body = table.createTBody();
    for (const name of names) {
      const row = body.insertRow();
      const label = document.createElement("th");
      label.scope = "row";
      const purpose = radios.flatMap(radio => radio.networks).find(network => (network.ssid ?? "") === name)?.purpose;
      label.textContent = name || words.network_unnamed;
      if (purpose) {
        const kind = document.createElement("small");
        kind.textContent = words.purposes[purpose];
        label.append(kind);
      }
      row.append(label);
      for (const radio of radios) {
        const cell = row.insertCell();
        const found = radio.networks.filter(network => (network.ssid ?? "") === name);
        if (!found.length) {
          cell.textContent = words.not_broadcast;
          cell.dataset.empty = "";
          continue;
        }
        // The end of each BSSID tells the radios apart at a glance; the whole address is in the title.
        cell.textContent = found.map(network => network.bssid ? "…" + network.bssid.slice(-5).toUpperCase() : words.bssid_unread).join(", ");
        cell.title = found.map(network => network.bssid?.toUpperCase() ?? words.bssid_unread).join(", ");
      }
    }
    block.append(table);
  }
  const waiting = (this.snapshot?.wifi_proposals ?? []).filter(item => item.node_id === node.node_id).length;
  if (waiting) {
    const proposed = document.createElement("p");
    proposed.className = "record-radios-proposed";
    proposed.textContent = this.plural(words.proposals_one, words.proposals_other, waiting);
    block.append(proposed);
  }
  if (editable) {
    const edit = document.createElement("button");
    edit.type = "button";
    edit.className = "secondary-action";
    edit.setAttribute("aria-haspopup", "dialog");
    edit.textContent = words.edit;
    edit.disabled = this.busy;
    edit.onclick = () => this.openRadios(node.node_id);
    block.append(edit);
  }
  return block;
}

/** The ports of a switch: those in use, deduced from what is declared under it, and the way to declare them. */
function lanTopologyPortsBlock(this: LanTopologyView, node: TopologyNode, editable: boolean): HTMLElement {
  const words = this.messages.ports, language = this.locale.language, ports = node.ports;
  const block = document.createElement("div");
  block.className = "record-ports";
  const head = document.createElement("div");
  head.className = "record-radios-head";
  const title = document.createElement("strong");
  title.textContent = words.title;
  head.append(title);
  const chip = (text: string, tone = "") => {
    const item = document.createElement("span");
    item.className = "record-radios-role";
    if (tone) item.dataset.tone = tone;
    item.textContent = text;
    head.append(item);
  };
  block.append(head);
  if (!ports) {
    const none = document.createElement("p");
    none.className = "record-radios-none";
    none.textContent = words.undeclared;
    block.append(none);
  } else {
    const free = ports.count - ports.used;
    if (ports.plugged > ports.count) chip(this.format(words.overflow, {plugged: ports.plugged, count: ports.count}), "warning");
    else {
      chip(this.format(new Intl.PluralRules(language).select(ports.used) === "one" ? words.used_one : words.used_other,
        {used: ports.used, count: ports.count}));
      if (free) chip(this.plural(words.free_one, words.free_other, free));
    }
    const speeds = [ports.speed_mbps ? rateText(language, ports.speed_mbps) : "",
      ports.fast ? ports.fast.count.toLocaleString(language) + " × " + rateText(language, ports.fast.speed_mbps) : ""].filter(Boolean);
    if (speeds.length) chip(speeds.join(" · "));
    const cell = (label: string, name: string, speed: string, kind: "uplink" | "used" | "free") => {
      const item = document.createElement("li");
      item.dataset.kind = kind;
      const port = document.createElement("small");
      port.textContent = label;
      item.append(port);
      if (name) {
        const who = document.createElement("span");
        who.textContent = name;
        item.append(who);
      }
      if (speed) {
        const rate = document.createElement("small");
        rate.textContent = speed;
        item.append(rate);
      }
      return item;
    };
    const snapshot = this.snapshot!;
    const parent = node.parent_id && takesPort(node) ? snapshot.nodes.find(item => item.node_id === node.parent_id) : undefined;
    const assigned = ports.assigned ?? {};
    // Numbered ports first, in order; then those in use whose number was not given; then the free ones.
    const numbered: [number, HTMLElement][] = [];
    const loose: HTMLElement[] = [];
    const speedOf = (item: TopologyNode) => item.link === "wired" && item.speed_mbps ? rateText(language, item.speed_mbps) : "";
    if (parent) {
      const label = (ports.uplink_port ? this.format(words.port, {number: ports.uplink_port}) : words.unnumbered) + " · " + words.uplink;
      const item = cell(label, parent.name, speedOf(node), "uplink");
      if (ports.uplink_port) numbered.push([ports.uplink_port, item]); else loose.push(item);
    }
    for (const child of switchPlugged(snapshot, node.node_id, language)) {
      const number = assigned[child.node_id];
      const item = cell(number ? this.format(words.port, {number}) : words.unnumbered, child.name, speedOf(child), "used");
      if (number) numbered.push([number, item]); else loose.push(item);
    }
    numbered.sort((a, b) => a[0] - b[0]);
    const grid = document.createElement("ul");
    grid.className = "record-ports-grid";
    grid.append(...numbered.map(([, item]) => item), ...loose);
    if (free > 0) {
      const taken = new Set(numbered.map(([number]) => number));
      // Free ports carry their number only when every port in use has one; a large switch counts them on one cell.
      if (!loose.length && ports.count <= 24) {
        for (let number = 1; number <= ports.count; number++) {
          if (!taken.has(number)) numbered.push([number, cell(this.format(words.port, {number}), words.free, "", "free")]);
        }
        numbered.sort((a, b) => a[0] - b[0]);
        grid.replaceChildren(...numbered.map(([, item]) => item));
      } else grid.append(cell(this.plural(words.free_one, words.free_other, free), "", "", "free"));
    }
    block.append(grid);
  }
  const note = document.createElement("p");
  note.className = "record-radios-none";
  note.textContent = words.note;
  block.append(note);
  if (editable) {
    const declare = document.createElement("button");
    declare.type = "button";
    declare.className = "secondary-action";
    declare.setAttribute("aria-haspopup", "dialog");
    declare.textContent = words.declare;
    declare.disabled = this.busy;
    declare.onclick = () => this.openPorts(node.node_id);
    block.append(declare);
  }
  return block;
}

/** The smallest declared capacity on the path to an equipment, with each link from the top of the network down. */
function lanTopologyPathRateBlock(this: LanTopologyView, node: TopologyNode): HTMLElement {
  const words = this.messages.ports, language = this.locale.language, rate = node.path_rate!;
  const byId = new Map(this.snapshot!.nodes.map(item => [item.node_id, item]));
  const above = (item: TopologyNode) => byId.get(item.parent_id ?? item.observed_wifi_parent_id ?? item.estimated_wifi_parent_id ?? "");
  const medium = (item: TopologyNode) => item.link === "wired" ? "wired"
    : item.link === "wifi" || item.link === "mesh" || !item.parent_id ? "wifi" : "other";
  const block = document.createElement("div");
  block.className = "record-path-rate";
  const head = document.createElement("div");
  head.className = "record-radios-head";
  const title = document.createElement("strong");
  title.textContent = words.path_title;
  const most = document.createElement("span");
  most.className = "record-radios-role";
  most.dataset.tone = "warning";
  most.textContent = this.format(words.at_most, {rate: rateText(language, rate.mbps)});
  head.append(title, most);
  const list = document.createElement("ol");
  const line = (name: string, link: string, value: string, limit: boolean) => {
    const item = document.createElement("li");
    item.toggleAttribute("data-limit", limit);
    const text = document.createElement("span");
    const who = document.createElement("span");
    who.textContent = name;
    const how = document.createElement("small");
    how.textContent = link;
    text.append(who, how);
    const figure = document.createElement("span");
    figure.textContent = value;
    item.append(text, figure);
    return item;
  };
  // The hops come from the equipment upwards; the path reads from the top of the network down.
  const hops = rate.hops.flatMap(hop => byId.has(hop.node_id) ? [{node: byId.get(hop.node_id)!, mbps: hop.mbps}] : []);
  const top = hops.length ? above(hops[hops.length - 1].node) : undefined;
  if (top?.is_root) list.append(line(top.name, words.hop_internet, "—", false));
  let limited = "";
  for (const hop of [...hops].reverse()) {
    const parent = above(hop.node), kind = medium(hop.node);
    const to = this.format(kind === "wired" ? words.hop_wired : kind === "wifi" ? words.hop_wifi : words.hop_other, {parent: parent?.name ?? "—"});
    const details = kind === "wifi" ? [hop.node.wifi_standard ? this.messages.radios.standards[hop.node.wifi_standard] : "",
      hop.node.wifi_band_ghz ? bandText(language, hop.node.wifi_band_ghz) : "", hop.mbps ? words.radio_rate : ""]
      : [hop.node.parent_port != null ? this.format(words.hop_port, {number: hop.node.parent_port}) : ""];
    const limit = hop.node.node_id === rate.limit;
    if (limit) limited = this.format(kind === "wifi" ? words.limited_wifi : words.limited_wired, {parent: parent?.name ?? "—"});
    list.append(line(hop.node.name, [to, ...details].filter(Boolean).join(" · "), hop.mbps ? rateText(language, hop.mbps) : words.not_declared, limit));
  }
  const undeclared = hops.filter(hop => !hop.mbps).length;
  const note = document.createElement("p");
  note.className = "record-radios-none";
  note.textContent = [limited, undeclared ? this.plural(words.undeclared_one, words.undeclared_other, undeclared) : "", words.path_note]
    .filter(Boolean).join(" ");
  block.append(head, list, note);
  return block;
}
