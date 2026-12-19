// Inspector: the details of the selected equipment or of the Internet access, and links to the other views.

interface LanTopologyView {
  renderDetails: typeof lanTopologyRenderDetails;
  renderInternetDetails: typeof lanTopologyRenderInternetDetails;
  renderViewLinks: typeof lanTopologyRenderViewLinks;
}

LanTopologyView.prototype.renderDetails = lanTopologyRenderDetails;
LanTopologyView.prototype.renderInternetDetails = lanTopologyRenderInternetDetails;
LanTopologyView.prototype.renderViewLinks = lanTopologyRenderViewLinks;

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
  this.detailIdentity.replaceChildren(equipmentIcon(node.node_type, node.icon));
  this.detailBadges.replaceChildren(statusPill(node.effective_status, statuses[node.effective_status] ?? this.messages.unknown));
  if (node.link && node.link !== "unknown" || node.wifi_band_ghz) this.appendBand(this.detailBadges, node);
  this.detailBadges.append(topologyRole(downstream,this.locale));
  const facts = recordFacts();
  recordReadingFacts(this, node, facts, statuses);
  const editable = this.manage || this.hasAttribute("data-embedded") || !!this.config.editable;
  recordAddressFacts(this, node, facts, editable);
  recordLocationFacts(this, node, facts, parent, router, ap);
  recordHardwareFacts(this, node, facts);
  recordStateFacts(this, node, facts, activeIncidents ?? 0);
  const services = recordTechnicalFacts(this, node, facts);
  for (const section of Array.from(facts.element.children)) if (!section.querySelector("dt")) section.remove();
  this.detailContent.replaceChildren(facts.element);
  // An access point, router or gateway says what it broadcasts, and opens the window that declares it.
  if (["access_point", "router", "gateway"].includes(node.node_type ?? "")) this.detailContent.append(this.radioBlock(node, editable));
  // A switch shows its declared ports; any equipment, the smallest declared capacity on its path.
  if (node.node_type === "switch") this.detailContent.append(this.portsBlock(node, editable));
  if (node.path_rate) this.detailContent.append(this.pathRateBlock(node));
  const tracking = recordTrackingSummary(this, node, trackingFacts);
  if (tracking) this.detailContent.append(tracking);
  this.diagnosticRows.replaceChildren(...Array.from(facts.technical.children));
  this.diagnosticFold.hidden = !this.diagnosticRows.childElementCount;
  if (services.childElementCount) this.detailContent.append(services);
  this.equipmentDiagnostic.element.append(this.diagnosticFold);
  this.detailContent.append(this.equipmentDiagnostic.element);
  this.detailActions.querySelector("a")?.remove();
  recordWifiIssues(this, node);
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

/** The facts of a record while they are written: titled groups, then the technical rows Diagnostics shows. */
interface RecordFacts {
  element: HTMLElement;
  technical: HTMLElement;
  /** Starts a group under its title; a group left empty is not shown. */
  group(title: string): void;
  /** Sends the following rows to the technical list. */
  technicalRows(): void;
  /** A value keeps its row to itself; where it comes from, or when it was read, stands on a quieter second line. */
  add(label: string, value: string | number | null | undefined, note?: string): void;
  /** The list being written, and the value last written in it. */
  rows(): HTMLElement;
  last(): HTMLElement | null;
}

function recordFacts(): RecordFacts {
  const element = document.createElement("div");
  element.className = "inspector-facts";
  const technical = document.createElement("dl");
  let rows: HTMLElement = technical;
  return {
    element, technical,
    group: title => {
      const section = document.createElement("section");
      section.className = "fact-group";
      const heading = document.createElement("h4");
      heading.textContent = title;
      rows = document.createElement("dl");
      section.append(heading, rows);
      element.append(section);
    },
    technicalRows: () => { rows = technical; },
    add: (label, value, note = "") => {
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
    },
    rows: () => rows,
    last: () => rows.lastElementChild as HTMLElement | null,
  };
}

/** What is read of the equipment now, for Diagnostics: its own state, its reason and its Wi-Fi readings. */
function recordReadingFacts(view: LanTopologyView, node: TopologyNode, facts: RecordFacts, statuses: Record<string, string>) {
  const reasons: Record<string, string> = view.messages.reasons;
  if (node.own_status !== node.effective_status) facts.add(view.messages.own_status, node.own_status ? statuses[node.own_status] ?? node.own_status : null);
  facts.add(view.messages.reason, node.reason ? reasons[node.reason] ?? node.reason : null);
  facts.add(view.messages.confidence, node.confidence
    ? ({ confirmed: view.messages.confirmed, inferred: view.messages.inferred,
         unknown: view.messages.unknown }[node.confidence] ?? node.confidence) : null);
  if (node.wifi_band_ghz != null || node.link === "wifi" || node.observed_wifi_parent_id) {
    const band = view.bandLabel(node) || view.messages.unknown;
    // A band read from the client's BSSID, or deduced from a network name on a single band, says so.
    facts.add(view.messages.wifi_band, node.wifi_band_source === "bssid" ? band + " · BSSID"
      : node.wifi_band_source === "ssid" ? band + " · " + view.messages.radios.band_deduced : band);
  }
  // The radio of its access point gives the Wi-Fi standard and the declared capacity of the link.
  if (node.wifi_standard || node.wifi_rate_mbps) {
    facts.add(view.messages.radios.link, [node.wifi_standard ? view.messages.radios.standards[node.wifi_standard] : "",
      node.wifi_rate_mbps ? rateText(view.locale.language, node.wifi_rate_mbps) : "", view.messages.radios.link_declared]
      .filter(Boolean).join(" · "));
  }
  if (node.reported_medium) facts.add(view.messages.filter_device_link, view.messages.link_options[node.reported_medium as keyof typeof view.messages.link_options]);
  facts.add("SSID", node.observed_ssid);
  facts.add(view.messages.usual_ssid, node.usual_ssid || null);
  facts.add("BSSID", node.observed_bssid);
  const sourceQuality: Record<string, string> = view.messages.source_quality;
  for (const [kind, reading] of Object.entries(view.record.details?.wifi_diagnostics ?? {})) {
    const accessPoint = view.snapshot?.nodes.find(item => item.node_id === reading.access_point);
    const band = reading.band == null ? "" : reading.band.toLocaleString(view.locale.language) + " GHz";
    const timestamp = reading.at == null ? "" : formatTopologyMoment(view.locale.language, reading.at * 1000);
    facts.add(kind.toUpperCase(), [sourceQuality[reading.quality], reading.entity, reading.value, accessPoint?.name, band, timestamp]
      .filter(Boolean).join(" · "));
  }
  if (node.wifi_issues?.length) {
    facts.add(view.messages.filter_device_link, view.messages.link_options[node.link as keyof typeof view.messages.link_options] ?? view.messages.unknown);
    for (const [kind, observation] of Object.entries(view.record.details?.wifi_evidence ?? {})) {
      facts.add(kind === "link" ? view.messages.filter_device_link : kind.toUpperCase(),
        [observation.value, observation.entity,formatTopologyMoment(view.locale.language, observation.at*1000)].join(" · "));
    }
  }
}

/** Addresses: the MAC address identifies the equipment, its IP address follows it. */
function recordAddressFacts(view: LanTopologyView, node: TopologyNode, facts: RecordFacts, editable: boolean) {
  facts.group(view.messages.record.group_addresses);
  const a = view.messages.addresses;
  const lacks = new Set(node.address_missing ?? []);
  const flag = (missing: boolean) => {
    if (!missing) return;
    const value = facts.last() as HTMLElement;
    value.dataset.missing = "";
    value.title = a.missing_hint;
    if (!editable) return;
    const enter = document.createElement("button");
    enter.type = "button";
    enter.className = "secondary-action";
    enter.textContent = a.enter;
    enter.onclick = () => view.editEquipment.click();
    value.append(" ", enter);
  };
  facts.add(a.mac, macText(node) || (node.unmanaged ? a.none_expected : a.unknown));
  flag(lacks.has("mac"));
  // Behind a router no source can read the MAC address: the record says why it has to be typed.
  if (lacks.has("mac") && node.mac_off_link) {
    const why = document.createElement("small");
    why.className = "inspector-note";
    why.textContent = a.mac_off_link;
    facts.last()?.append(why);
  }
  // An equipment that does not answer keeps its last address, with the time it was last observed.
  const seenAt = view.record.details?.ip_at;
  const origin = !node.ip ? "" : node.ip_source === "manual" ? a.sources.manual
    : node.ip_source ? view.format(a.source, {source: addressSourceLabel(view.messages, node.ip_source)}) : "";
  const lastKnown = node.ip && node.effective_status !== "online" && seenAt
    ? view.format(a.last_known, {when: formatTopologyMoment(view.locale.language, seenAt * 1000)}) : "";
  facts.add(view.messages.ip_address, node.ip ?? (node.unmanaged ? a.none_expected : lacks.has("ip") ? a.unknown : a.never_seen),
    node.ip ? [lastKnown, origin, node.ip_assignment ? view.messages.plan["assignment_" + node.ip_assignment as "assignment_reserved"] : ""]
      .filter(Boolean).join(" · ") : "");
  flag(lacks.has("ip"));
  if (node.suggested_name) {
    facts.add(a.hostname, node.suggested_name, node.suggested_name_source === "reverse_dns" ? a.reverse_note : "");
    if (editable) {
      const rename = document.createElement("button");
      rename.type = "button";
      rename.className = "secondary-action";
      rename.textContent = view.format(a.rename, {name: node.suggested_name});
      rename.disabled = view.busy;
      rename.onclick = () => void view.takeReportedName(node.node_id, node.suggested_name!);
      facts.last()?.append(" ", rename);
    }
  }
}

/** Location: the parent, the path, the room, the router and the access point, with the placement questions. */
function recordLocationFacts(view: LanTopologyView, node: TopologyNode, facts: RecordFacts,
  parent: TopologyNode | undefined, router: TopologyNode | undefined, ap: TopologyNode | undefined) {
  const org = node.organization;
  facts.group(view.messages.record.group_location);
  facts.add(view.messages.physical_parent, parent?.name);
  // Outside the views of the Network tab nothing shows where the equipment stands: the
  // record names the path from the root down to its parent.
  if (view.recordWindow || !panelViewGroup(view.view)) {
    const byId = new Map((view.snapshot?.nodes ?? []).map(item => [item.node_id, item]));
    const chain: string[] = [], seen = new Set<string>();
    for (let above = parent; above && !seen.has(above.node_id); above = above.parent_id ? byId.get(above.parent_id) : undefined) {
      seen.add(above.node_id);
      chain.unshift(above.name);
    }
    if (chain.length > 1) facts.add(view.messages.diagnosis.path, chain.join(" › "));
  }
  facts.add(view.messages.room, org?.area);
  facts.add(view.messages.floor_name, org?.floor);
  facts.add(view.messages.ha_labels, org?.labels?.join(", ") || null);
  if (!node.access_point_unknown || node.parent_id) facts.add(view.messages.network_router, router?.name);
  if (ap) facts.add(node.observed_wifi_parent_id ? view.messages.wifi_observed : estimatedLabel(view.messages, node), ap.name);
  // The last access point observed, with its time, while nothing current places the client.
  const lastAp = !ap && node.link !== "wired" ? view.snapshot?.nodes.find(item => item.node_id === node.last_wifi_parent_id) : undefined;
  if (lastAp) facts.add(view.messages.wifi_last_known, lastAp.name,
    node.last_wifi_at == null ? "" : formatTopologyMoment(view.locale.language, node.last_wifi_at * 1000));
  // A Wi-Fi client its router places on its network without naming the access point: the
  // record says so and offers the same question as the clients to place.
  if (!ap && !lastAp && !parent && router && node.link === "wifi" && !node.access_point_unknown) {
    const waiting = view.messages.waiting_placement;
    facts.add(waiting.access_point_label, waiting.not_reported_by_router);
    if (view.manage || view.config.editable) {
      const choose = document.createElement("button");
      choose.type = "button";
      choose.className = "secondary-action";
      choose.textContent = waiting.choose;
      choose.disabled = view.busy;
      choose.onclick = () => view.openWaitingPlacement([node.node_id]);
      facts.last()?.append(" ", choose);
    }
  }
  // A client without a declared link that the router sees on a cable: the record says so and
  // asks where it is plugged in, never for an access point.
  if (!parent && router && seenWired(node) && !node.access_point_unknown) {
    const waiting = view.messages.waiting_placement;
    facts.add(waiting.wired_label, waiting.wired_seen);
    if (view.manage || view.config.editable) {
      const choose = document.createElement("button");
      choose.type = "button";
      choose.className = "secondary-action";
      choose.textContent = waiting.choose_wired;
      choose.disabled = view.busy;
      choose.onclick = () => view.openWaitingPlacement([node.node_id]);
      facts.last()?.append(" ", choose);
    }
  }
  // An accepted unknown access point stays reversible from the record.
  if (node.access_point_unknown && !node.parent_id) {
    const waiting = view.messages.waiting_placement;
    facts.add(view.messages.network_router, [router?.name, waiting.not_reported].filter(Boolean).join(" · "));
    if (view.manage || view.config.editable) {
      const again = document.createElement("button");
      again.type = "button";
      again.className = "secondary-action";
      again.textContent = waiting.ask_again;
      again.disabled = view.busy;
      again.onclick = () => void view.askAccessPointAgain(node.node_id);
      facts.last()?.append(" ", again);
    }
  }

  facts.add(view.messages.declared_speed, view.linkSpeed(node));
  if (node.parent_port != null) facts.add(view.messages.ports.parent_port, view.format(view.messages.ports.port, {number: node.parent_port}));
}

/** Hardware: manufacturer and model with the way they were filled, the power, then the quality of the link. */
function recordHardwareFacts(view: LanTopologyView, node: TopologyNode, facts: RecordFacts) {
  const a = view.messages.addresses, org = node.organization;
  facts.group(view.messages.record.group_hardware);
  // Manufacturer and model: what an administrator typed, else what the most precise source reports.
  const identity = node.identity;
  const hardware = [identity?.manufacturer ?? org?.manufacturer, identity?.model ?? org?.model].filter(Boolean).join(" · ");
  const origins = [...new Set([identity?.manufacturer_source, identity?.model_source].filter((value): value is string => !!value))];
  const reported = origins.filter(value => value !== "manual");
  const filled = !origins.length ? "" : !reported.length ? a.hardware_manual
    : view.format(a.hardware_auto, {source: reported.map(value => addressSourceLabel(view.messages, value)).join(", ")});
  facts.add(view.messages.hardware_model, hardware || null, filled);
  facts.add(view.messages.power, node.power_watts == null ? null : `${node.power_watts.toLocaleString(view.locale.language)} W`);
  view.linkQualityFacts(node, facts.group, facts.add, facts.rows);
}

/** State: the measured rate, the coverage of the branch, the incidents, the source in use and the last evidence. */
function recordStateFacts(view: LanTopologyView, node: TopologyNode, facts: RecordFacts, activeIncidents: number) {
  facts.group(view.messages.record.group_state);
  facts.add(view.messages.measured_link_rate,
    node.traffic_mbps == null ? null : `${node.traffic_mbps.toLocaleString(view.locale.language)} Mbit/s`);
  if (node.maintenance_inherited) facts.add(view.messages.maintenance, view.messages.inherited);
  // A branch that supervises nothing has no coverage to give.
  if (node.branch?.counts.supervised) facts.add(view.messages.branch_coverage,
    `${node.branch.counts.known}/${node.branch.counts.supervised}`);
  if (activeIncidents) facts.add(view.messages.active_incidents, activeIncidents);
  const source = node.source ?? view.record.details?.source;
  const sourceLabels: Record<string, string> = view.messages.source_labels;
  facts.add(view.messages.active_source, source ? sourceLabels[source] ?? source : null);
  // Age of the newest positive observation, in the largest unit that fits.
  const evidence = view.record.details?.last_evidence;
  if (evidence != null) {
    const age = Math.max(0, Date.now() / 1000 - evidence);
    const [amount, unit]: [number, Intl.RelativeTimeFormatUnit] = age < 60 ? [age, "second"] : age < 3600 ? [age / 60, "minute"]
      : age < 86400 ? [age / 3600, "hour"] : [age / 86400, "day"];
    facts.add(view.messages.last_evidence, new Intl.RelativeTimeFormat(view.locale.language, {numeric:"auto"}).format(-Math.floor(amount), unit));
  }
}

/** The technical rows of Diagnostics; returns the service monitors of the equipment, shown under its record. */
function recordTechnicalFacts(view: LanTopologyView, node: TopologyNode, facts: RecordFacts) {
  const sourceLabels: Record<string, string> = view.messages.source_labels;
  facts.technicalRows();
  facts.add(view.messages.oui_vendor, view.record.details?.network_info?.oui?.join(", "));
  facts.add("SSDP / UPnP", view.record.details?.network_info?.ssdp?.join(", "));
  facts.add("mDNS / DNS-SD", view.record.details?.network_info?.mdns?.join(", "));
  facts.add(view.messages.connectivity_source, view.record.details?.state_entity);
  const qualities: Record<string, string> = view.messages.source_quality;
  const scopes: Record<string, string> = view.messages.source_scope;
  if (node.last_checkin != null && node.checkin_due != null) {
    facts.add(view.messages.last_checkin, formatTopologyMoment(view.locale.language, node.last_checkin * 1000));
    facts.add(view.messages.checkin_due, formatTopologyMoment(view.locale.language, node.checkin_due * 1000));
    if (node.reason === "checkin_overdue") facts.add(view.messages.reasons.checkin_overdue,
      Math.max(0, Math.floor(Date.now()/1000-node.checkin_due)).toLocaleString(view.locale.language, {style:"unit",unit:"second"}));
  }
  const services = document.createElement("div");
  services.className = "inspector-services";
  if (node.services?.length) {
    const heading = document.createElement("h4");
    heading.textContent = view.messages.service_monitors;
    services.append(heading);
  }
  for (const service of node.services ?? []) {
    const status = service.quality === "online" ? view.messages.wan_status.online : qualities[service.quality];
    const serviceRow = document.createElement("div");
    serviceRow.textContent = service.name;
    serviceRow.append(statusPill(service.quality === "service_down" ? "offline" : service.quality, status ?? view.messages.unknown));
    services.append(serviceRow);
  }
  facts.technicalRows();
  const diagnostics = view.record.details?.source_diagnostics;
  if (diagnostics) {
    const connectivity = diagnostics.connectivity;
    facts.add(view.messages.connectivity_measurement, [
      connectivity.provider && sourceLabels[connectivity.provider],
      qualities[connectivity.quality],
      connectivity.scope && scopes[connectivity.scope],
    ].filter(Boolean).join(" · "));
    if (connectivity.max_age) facts.add(view.messages.connectivity_max_age,
      connectivity.max_age.toLocaleString(view.locale.language, { style: "unit", unit: "second" }));
  }
  for (const [label, entity, quality] of [
    [view.messages.power_sensor, view.record.details?.power_sensor, diagnostics?.power],
    [view.messages.traffic_rate_sensor, view.record.details?.traffic_sensor, diagnostics?.traffic],
    [view.messages.observed_switch, view.record.details?.power_switch, diagnostics?.power_switch],
  ] as const) {
    const description = [entity, quality && qualities[quality]].filter(Boolean).join(" · ");
    if (description) facts.add(label, description);
  }
  return services;
}

/**
 * In the panel the record says how the equipment is tracked and opens the window that
 * changes it: the one a configured row of the inventory opens, over the view in use.
 */
function recordTrackingSummary(view: LanTopologyView, node: TopologyNode, trackingFacts: {entities?: number; reports?: number} | undefined) {
  const trackingWindow = view.trackingWindow;
  if (!trackingWindow) return undefined;
  const language = view.locale.language, r = view.messages.record, w = view.messages.workshop;
  const counted = (count: number, one: string, other: string) =>
    formatTopologyMessage(new Intl.PluralRules(language).select(count) === "one" ? one : other, language, {count});
  const block = document.createElement("div");
  block.className = "record-tracking-summary";
  const name = document.createElement("span");
  name.className = "record-tracking-name";
  name.textContent = view.messages.record_tabs.tracking;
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
  open.textContent = view.messages.record_tabs.tracking + "…";
  open.onclick = async () => {
    const nodeId = node.node_id;
    open.disabled = true;
    const opened = await trackingWindow.open(nodeId);
    open.disabled = false;
    if (view.selection !== nodeId) return;
    // The inventory was read for the window: the record shows what it holds, or says that
    // it cannot be read, in which case the button reads it again.
    view.record.trackingUnreadable = !opened;
    if (!opened) console.warn("[ha_network_center] Tracking window unavailable: inventory not read");
    view.render();
  };
  // Asked from the tracking window, the record names its tracking without the way back
  // to that window, which stays open under it.
  block.append(name, line, ...(view.recordFromTracking ? [] : [open]));
  if (view.record.trackingUnreadable) {
    const unreadable = document.createElement("p");
    unreadable.className = "record-tracking-unreadable";
    unreadable.setAttribute("role", "status");
    unreadable.textContent = r.unreadable_text;
    block.append(unreadable);
  }
  return block;
}

/** The Wi-Fi declarations the router contradicts, each with its usual remedy, above the facts. */
function recordWifiIssues(view: LanTopologyView, node: TopologyNode) {
  if (!node.wifi_issues?.length) return;
  const issueLabels: Record<string,string> = view.messages.wifi_issue;
  const issues = document.createElement("ul");
  const issueHints: Record<string,string> = view.messages.wifi_issue_hints;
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
  settings.textContent = view.messages.integration_options;
  settings.className = "issue-settings";
  settings.dataset.external = "";
  settings.title = view.messages.opens_in_home_assistant;
  view.detailContent.prepend(issues,settings);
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
