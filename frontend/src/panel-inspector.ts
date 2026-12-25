// Inspector: the details of the selected equipment or of the Internet access, and links to the other views.

interface LanTopologyView {
  renderDetails: typeof lanTopologyRenderDetails;
  renderInternetDetails: typeof lanTopologyRenderInternetDetails;
  renderViewLinks: typeof lanTopologyRenderViewLinks;
  recordReadingFacts: typeof lanTopologyRecordReadingFacts;
  recordAddressFacts: typeof lanTopologyRecordAddressFacts;
  recordFormerAddress: typeof lanTopologyRecordFormerAddress;
  recordLocationFacts: typeof lanTopologyRecordLocationFacts;
  recordHardwareFacts: typeof lanTopologyRecordHardwareFacts;
  recordStateFacts: typeof lanTopologyRecordStateFacts;
  recordAlertFact: typeof lanTopologyRecordAlertFact;
  recordLinkFact: typeof lanTopologyRecordLinkFact;
  recordTrackerFacts: typeof lanTopologyRecordTrackerFacts;
  recordTechnicalFacts: typeof lanTopologyRecordTechnicalFacts;
  recordTrackingSummary: typeof lanTopologyRecordTrackingSummary;
  recordWifiIssues: typeof lanTopologyRecordWifiIssues;
}

LanTopologyView.prototype.renderDetails = lanTopologyRenderDetails;
LanTopologyView.prototype.renderInternetDetails = lanTopologyRenderInternetDetails;
LanTopologyView.prototype.renderViewLinks = lanTopologyRenderViewLinks;
LanTopologyView.prototype.recordReadingFacts = lanTopologyRecordReadingFacts;
LanTopologyView.prototype.recordAddressFacts = lanTopologyRecordAddressFacts;
LanTopologyView.prototype.recordFormerAddress = lanTopologyRecordFormerAddress;
LanTopologyView.prototype.recordLocationFacts = lanTopologyRecordLocationFacts;
LanTopologyView.prototype.recordHardwareFacts = lanTopologyRecordHardwareFacts;
LanTopologyView.prototype.recordStateFacts = lanTopologyRecordStateFacts;
LanTopologyView.prototype.recordAlertFact = lanTopologyRecordAlertFact;
LanTopologyView.prototype.recordLinkFact = lanTopologyRecordLinkFact;
LanTopologyView.prototype.recordTrackerFacts = lanTopologyRecordTrackerFacts;
LanTopologyView.prototype.recordTechnicalFacts = lanTopologyRecordTechnicalFacts;
LanTopologyView.prototype.recordTrackingSummary = lanTopologyRecordTrackingSummary;
LanTopologyView.prototype.recordWifiIssues = lanTopologyRecordWifiIssues;

function lanTopologyRenderDetails(this: LanTopologyView, statuses: Record<string, string>) {
  // The footer names the command in one word; its full name is its accessible name.
  this.editEquipment.textContent = this.messages.record.edit_short;
  this.editEquipment.setAttribute("aria-label", this.messages.discovery.edit);
  this.editEquipment.title = this.messages.discovery.edit;
  this.moreButton.textContent = "⋯ " + this.messages.record.more;
  this.moreButton.setAttribute("aria-label", this.messages.record.more_title);
  this.editEquipment.hidden = !selectsEquipment(this.selection) || !(this.manage || this.hasAttribute("data-embedded") || this.config?.editable);
  if (this.selection === "wan" && this.snapshot) {
    this.renderInternetDetails();
    this.syncRecordFooter();
    return;
  }
  if (selectsSources(this.selection) && this.snapshot) {
    this.renderSourceDetails();
    this.syncRecordFooter();
    return;
  }
  const node = this.snapshot?.nodes.find((item) => item.node_id === this.selection);
  this.renderViewLinks(node);
  // In the panel, the explorer keeps the details column even when nothing is selected, so opening
  // details never resizes it; a drawing keeps the whole width, the record opening over it. The
  // overview and the infrastructure keep the place of the record beside their blocks, in the
  // panel and in a card, on a wide view.
  const reserved = !node && (this.view === "overview" || this.view === "infrastructure"
    || (this.hasAttribute("data-embedded") && this.view === "explorer" && !this.fullScreen.shown));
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
  // What stops with this equipment is asked for once its tab is in view.
  const impact = this.record.tab === "impact" ? this.readImpact<NodeImpact>(node.node_id) : undefined;
  // What the inventory holds for this equipment, once it was read: the record names it beside its tracking.
  const trackingFacts = this.trackingWindow?.facts(node.node_id);
  const key = JSON.stringify([this.locale.language, this.record.tab === "life", downstream, node, parent?.name, router?.name, ap?.name, activeIncidents, this.record.details, this.record.error,
    impact, impact?.answer && this.snapshot?.nodes.map(item => item.name),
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
  if (node.link && node.link !== "unknown" || node.wifi_band_ghz || node.detected_link) this.appendBand(this.detailBadges, node);
  this.detailBadges.append(topologyRole(downstream,this.locale));
  const facts = recordFacts();
  this.recordReadingFacts(node, facts, statuses);
  const editable = this.manage || this.hasAttribute("data-embedded") || !!this.config.editable;
  this.recordAddressFacts(node, facts, editable);
  this.recordLocationFacts(node, facts, parent, router, ap);
  this.recordHardwareFacts(node, facts);
  this.recordStateFacts(node, facts, activeIncidents ?? 0);
  const services = this.recordTechnicalFacts(node, facts);
  for (const section of Array.from(facts.element.children)) if (!section.querySelector("dt")) section.remove();
  // The last days stay in the record while it is written again, and so does the focus in them.
  const focused = this.shadowRoot!.activeElement as HTMLElement | null, held = this.equipmentLife.element.contains(focused) ? focused : null;
  this.detailContent.replaceChildren(facts.element);
  if (impact) this.detailContent.append(this.impactBlock(node, impact));
  // An access point, router or gateway says what it broadcasts, and opens the window that declares it.
  if (["access_point", "router", "gateway"].includes(node.node_type ?? "")) this.detailContent.append(this.radioBlock(node, editable));
  // A switch shows its declared ports; any equipment, the smallest declared capacity on its path.
  if (node.node_type === "switch") this.detailContent.append(this.portsBlock(node, editable));
  if (node.path_rate) this.detailContent.append(this.pathRateBlock(node));
  const tracking = this.recordTrackingSummary(node, trackingFacts);
  if (tracking) this.detailContent.append(tracking);
  this.diagnosticRows.replaceChildren(...Array.from(facts.technical.children));
  this.diagnosticLabel.textContent = this.messages.diagnosis.technical;
  this.diagnosticFold.hidden = !this.diagnosticRows.childElementCount;
  if (services.childElementCount) this.detailContent.append(services);
  this.equipmentDiagnostic.element.append(this.diagnosticFold);
  this.detailContent.append(this.equipmentDiagnostic.element);
  if (this.record.tab === "life") {
    this.detailContent.append(this.equipmentLife.element);
    this.equipmentLife.show(node, this.messages);
    held?.focus({preventScroll: true});
  }
  this.detailActions.querySelector("a")?.remove();
  this.recordWifiIssues(node);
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
/**
 * The radio of its access point that serves a client: the one its place names, else the only
 * radio of its band, with the channel a Wi-Fi listener hears it on. Nothing is told when the
 * access point declares several radios of the band and no reading names the client's.
 */
function lanTopologyClientRadio(nodes: TopologyNode[], node: TopologyNode): {channel?: number} {
  const point = nodes.find(item => item.node_id === (node.observed_wifi_parent_id ?? node.estimated_wifi_parent_id ?? node.parent_id));
  const same = (point?.wifi_radios ?? []).filter(radio => radio.band_ghz != null && radio.band_ghz === node.wifi_band_ghz);
  const radio = node.wifi_radio_index ? same[node.wifi_radio_index - 1] : same.length === 1 ? same[0] : undefined;
  return {channel: radio ? radioHeardChannel(radio, point?.heard_radios) : undefined};
}

function lanTopologyRecordReadingFacts(this: LanTopologyView, node: TopologyNode, facts: RecordFacts, statuses: Record<string, string>) {
  const reasons: Record<string, string> = this.messages.reasons;
  if (node.own_status !== node.effective_status) facts.add(this.messages.own_status, node.own_status ? statuses[node.own_status] ?? node.own_status : null);
  facts.add(this.messages.reason, node.reason ? reasons[node.reason] ?? node.reason : null);
  // Known through its trackers alone and not there now: when one of them last saw it.
  if (node.silent?.seen_at) facts.add(this.messages.silent.seen_last, formatTopologyMoment(this.locale.language, node.silent.seen_at * 1000));
  facts.add(this.messages.confidence, node.confidence
    ? ({ confirmed: this.messages.confirmed, inferred: this.messages.inferred,
         unknown: this.messages.unknown }[node.confidence] ?? node.confidence) : null);
  if (node.wifi_band_ghz != null || node.link === "wifi" || node.observed_wifi_parent_id) {
    // The radio that serves the client is named as its access point names it ("5 GHz – 2"),
    // with the channel a Wi-Fi listener hears that radio on.
    const radio = lanTopologyClientRadio(this.snapshot?.nodes ?? [], node);
    const band = node.wifi_band_ghz == null ? this.messages.unknown
      : [radioBandName(this.locale.language, node.wifi_band_ghz, node.wifi_radio_index),
        radio.channel == null ? "" : this.format(this.messages.radios.heard_channel, {channel: radio.channel.toLocaleString(this.locale.language)})]
        .filter(Boolean).join(", ");
    // A band read from the client's BSSID, or deduced from a network name on a single band, says so.
    facts.add(this.messages.wifi_band, node.wifi_band_source === "bssid" ? band + " · BSSID"
      : node.wifi_band_source === "ssid" ? band + " · " + this.messages.radios.band_deduced
      : node.wifi_band_source === "listener" ? band + " · " + this.messages.radios.band_listener : band);
  }
  // The radio of its access point gives the Wi-Fi standard and the declared capacity of the link.
  if (node.wifi_standard || node.wifi_rate_mbps) {
    facts.add(this.messages.radios.link, [node.wifi_standard ? this.messages.radios.standards[node.wifi_standard] : "",
      node.wifi_rate_mbps ? rateText(this.locale.language, node.wifi_rate_mbps) : "",
      node.wifi_radio_index && node.wifi_band_ghz != null ? this.format(this.messages.radios.link_declared_radio,
        {radio: radioBandName(this.locale.language, node.wifi_band_ghz, node.wifi_radio_index)}) : this.messages.radios.link_declared]
      .filter(Boolean).join(" · "));
  }
  if (node.reported_medium) facts.add(this.messages.links.seen_by_router, this.messages.link_options[node.reported_medium as keyof typeof this.messages.link_options]);
  facts.add("SSID", node.observed_ssid);
  facts.add(this.messages.usual_ssid, node.usual_ssid || null);
  facts.add("BSSID", node.observed_bssid);
  const sourceQuality: Record<string, string> = this.messages.source_quality;
  for (const [kind, reading] of Object.entries(this.record.details?.wifi_diagnostics ?? {})) {
    const accessPoint = this.snapshot?.nodes.find(item => item.node_id === reading.access_point);
    const band = reading.band == null ? "" : reading.band.toLocaleString(this.locale.language) + " GHz";
    const timestamp = reading.at == null ? "" : formatTopologyMoment(this.locale.language, reading.at * 1000);
    facts.add(kind.toUpperCase(), [sourceQuality[reading.quality], reading.entity, reading.value, accessPoint?.name, band, timestamp]
      .filter(Boolean).join(" · "));
  }
  if (node.wifi_issues?.length) {
    facts.add(this.messages.links.declared_label, this.messages.link_options[node.link as keyof typeof this.messages.link_options] ?? this.messages.unknown);
    for (const [kind, observation] of Object.entries(this.record.details?.wifi_evidence ?? {})) {
      // The link the router reports is named in the reader's words; SSID and BSSID are their own names.
      const links: Record<string, string> = this.messages.link_options;
      facts.add(kind === "link" ? this.messages.links.seen_by_router : kind.toUpperCase(),
        [kind === "link" ? links[observation.value] ?? observation.value : observation.value, observation.entity,
          formatTopologyMoment(this.locale.language, observation.at*1000)].join(" · "));
    }
  }
}

/** A former MAC address: since when nothing has seen it, and the action that takes it out of the record. */
function lanTopologyRecordFormerAddress(this: LanTopologyView, node: TopologyNode, item: {mac: string; seen_at: number}, facts: RecordFacts, editable: boolean) {
  const k = this.messages.known, days = Math.floor((Date.now() / 1000 - item.seen_at) / 86400);
  facts.add(k.former, item.mac.toUpperCase(), k.former_note.replace("{period}", periodText(this.locale.language, days, "day")));
  const note = facts.last()?.querySelector(".fact-note");
  if (!editable || !note) return;
  const drop = document.createElement("button");
  drop.type = "button";
  drop.className = "nc-link";
  drop.textContent = k.former_drop;
  drop.setAttribute("aria-label", k.former_drop + " · " + item.mac.toUpperCase());
  drop.onclick = async () => {
    const hass = this.current;
    if (!hass) return;
    drop.disabled = true;
    try {
      await hass.callWS({type: "ha_network_center/drop_address", node_id: node.node_id, mac: item.mac});
      console.info("[ha_network_center] Former address taken out of an equipment");
      this.showToast(k.former_done);
      void this.refreshDetails(node.node_id);
    } catch (error) {
      console.warn("[ha_network_center] Former address not taken out: code=%s", requestErrorCode(error));
      drop.disabled = false;
      this.showToast(k.former_failed);
    }
  };
  note.append(" · ", drop);
}

/** Addresses: the MAC address identifies the equipment, its IP address follows it. */
function lanTopologyRecordAddressFacts(this: LanTopologyView, node: TopologyNode, facts: RecordFacts, editable: boolean) {
  facts.group(this.messages.record.group_addresses);
  const a = this.messages.addresses;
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
    enter.onclick = () => this.editEquipment.click();
    value.append(" ", enter);
  };
  // An address nothing has seen for a month while another one was is told apart, with the way to take it out.
  const former = this.record.details?.former_macs ?? [];
  const current = former.length ? {...node, mac_addresses: (node.mac_addresses ?? []).filter(mac => !former.some(item => item.mac === mac))} : node;
  facts.add(a.mac, macText(current) || (node.unmanaged ? a.none_expected : a.unknown));
  flag(lacks.has("mac"));
  for (const item of former) this.recordFormerAddress(node, item, facts, editable);
  // Behind a router no source can read the MAC address: the record says why it has to be typed.
  if (lacks.has("mac") && node.mac_off_link) {
    const why = document.createElement("small");
    why.className = "inspector-note";
    why.textContent = a.mac_off_link;
    facts.last()?.append(why);
  }
  // An equipment that does not answer keeps its last address, with the time it was last observed.
  const seenAt = this.record.details?.ip_at;
  const origin = !node.ip ? "" : node.ip_source === "manual" ? a.sources.manual
    : node.ip_source ? this.format(a.source, {source: addressSourceLabel(this.messages, node.ip_source)}) : "";
  const lastKnown = node.ip && node.effective_status !== "online" && seenAt
    ? this.format(a.last_known, {when: formatTopologyMoment(this.locale.language, seenAt * 1000)}) : "";
  // On the network of a router Home Assistant is not attached to, nothing here can read the address: the record says so.
  const unread = !node.ip && !!node.ip_off_link;
  const away = unread ? this.snapshot?.nodes.find(item => item.node_id === node.ip_off_link)?.name : undefined;
  facts.add(this.messages.ip_address, node.ip ?? (node.unmanaged ? a.none_expected : unread ? a.ip_off_link : lacks.has("ip") ? a.unknown : a.never_seen),
    node.ip ? [lastKnown, origin, node.ip_assignment ? this.messages.plan["assignment_" + node.ip_assignment as "assignment_reserved"] : ""]
      .filter(Boolean).join(" · ") : away ? this.format(a.ip_off_link_note, {name: away}) : "");
  flag(lacks.has("ip"));
  if (node.suggested_name) {
    facts.add(a.hostname, node.suggested_name, suggestedNameNote(this.messages, node.suggested_name_source));
    if (editable) {
      const rename = document.createElement("button");
      rename.type = "button";
      rename.className = "secondary-action";
      rename.textContent = this.format(a.rename, {name: node.suggested_name});
      rename.disabled = this.busy;
      rename.onclick = () => void this.takeReportedName(node.node_id, node.suggested_name!);
      facts.last()?.append(" ", rename);
    }
  }
  // The names the device announces to the identification probes, each with its probe and when it
  // was asked; a name that changed keeps the former one beside it, in the warning tone, until the
  // device announces the same name again.
  const sources: Record<string, string> = this.messages.source_labels;
  for (const [index, item] of (this.record.details?.announced_names ?? []).entries()) {
    const source = sources[item.source] ?? item.source;
    const changed = item.previous !== undefined && item.changed_at !== undefined;
    facts.add(index ? "" : a.announced, item.name, changed
      ? this.format(a.announced_changed, {source, when: this.nearMoment(item.changed_at!),
        previous: item.previous!})
      : this.format(a.announced_asked, {source, when: this.nearMoment(item.at)}));
    if (changed) facts.last()?.toggleAttribute("data-contradicted", true);
  }
}

/** Location: the parent, the path, the room, the router and the access point, with the placement questions. */
function lanTopologyRecordLocationFacts(this: LanTopologyView, node: TopologyNode, facts: RecordFacts,
  parent: TopologyNode | undefined, router: TopologyNode | undefined, ap: TopologyNode | undefined) {
  const org = node.organization;
  facts.group(this.messages.record.group_location);
  facts.add(this.messages.physical_parent, parent?.name);
  // Outside the views of the Network tab nothing shows where the equipment stands: the
  // record names the path from the root down to its parent.
  if (this.recordWindow || !panelViewGroup(this.view)) {
    const byId = new Map((this.snapshot?.nodes ?? []).map(item => [item.node_id, item]));
    const chain: string[] = [], seen = new Set<string>();
    for (let above = parent; above && !seen.has(above.node_id); above = above.parent_id ? byId.get(above.parent_id) : undefined) {
      seen.add(above.node_id);
      chain.unshift(above.name);
    }
    if (chain.length > 1) facts.add(this.messages.diagnosis.path, chain.join(" › "));
  }
  facts.add(this.messages.room, org?.area);
  facts.add(this.messages.floor_name, org?.floor);
  facts.add(this.messages.ha_labels, org?.labels?.join(", ") || null);
  if (!node.access_point_unknown || node.parent_id) facts.add(this.messages.network_router, router?.name);
  if (ap) facts.add(node.observed_wifi_parent_id ? this.messages.wifi_observed : estimatedLabel(this.messages, node), ap.name);
  // The last access point observed, with its time, while nothing current places the client.
  const lastAp = !ap && node.link !== "wired" ? this.snapshot?.nodes.find(item => item.node_id === node.last_wifi_parent_id) : undefined;
  if (lastAp) facts.add(this.messages.wifi_last_known, lastAp.name,
    node.last_wifi_at == null ? "" : formatTopologyMoment(this.locale.language, node.last_wifi_at * 1000));
  // A command of the record under the value it belongs to.
  const offer = (label: string, act: () => void) => {
    if (!this.manage && !this.config.editable) return;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "secondary-action";
    button.textContent = label;
    button.disabled = this.busy;
    button.onclick = act;
    facts.last()?.append(" ", button);
  };
  // Its router names the access point, and no record answers to that name: one answer places
  // this client and all the others linked to it.
  const named = node.unknown_access_point && this.snapshot?.unknown_access_points?.find(item => item.node_ids.includes(node.node_id));
  if (named) {
    facts.add(this.messages.waiting_placement.access_point_label, node.unknown_access_point!, this.messages.unknown_ap.record_note);
    if (named.state !== "certain") offer(this.messages.unknown_ap.action, () => this.openAccessPoints([named]));
  }
  // The names its router gives an access point, beside its own.
  if (node.reported_ap_names?.length) {
    facts.add(this.messages.unknown_ap.reported_label, node.reported_ap_names.join(", "));
    offer(this.messages.unknown_ap.correct, () => {
      const now = this.snapshot?.nodes.find(item => item.node_id === node.node_id);
      if (now) this.openAccessPoints(accessPointCorrections(this.snapshot!, now));
    });
  }
  // A Wi-Fi client its router places on its network without naming the access point: the
  // record says so and offers the same question as the clients to place.
  if (!ap && !lastAp && !parent && router && node.link === "wifi" && !node.access_point_unknown && !named) {
    const waiting = this.messages.waiting_placement;
    facts.add(waiting.access_point_label, waiting.not_reported_by_router);
    offer(waiting.choose, () => this.openWaitingPlacement([node.node_id]));
  }
  // A client without a declared link that the router sees on a cable: the record says so and
  // asks where it is plugged in, never for an access point.
  if (!parent && router && seenWired(node) && !node.access_point_unknown) {
    const waiting = this.messages.waiting_placement;
    facts.add(waiting.wired_label, waiting.wired_seen);
    offer(waiting.choose_wired, () => this.openWaitingPlacement([node.node_id]));
  }
  // An accepted unknown access point stays reversible from the record.
  if (node.access_point_unknown && !node.parent_id) {
    const waiting = this.messages.waiting_placement;
    facts.add(this.messages.network_router, [router?.name, waiting.not_reported].filter(Boolean).join(" · "));
    offer(waiting.ask_again, () => void this.askAccessPointAgain(node.node_id));
  }

  this.recordLinkFact(node, facts);
  facts.add(this.messages.declared_speed, this.linkSpeed(node));
  if (node.parent_port != null) facts.add(this.messages.ports.parent_port, this.format(this.messages.ports.port, {number: node.parent_port}));
}

/**
 * The link of the equipment and where it comes from: declared (flagged when its router
 * contradicts it), detected by the router or by a radio, the last one known with its time,
 * or unknown, with the way to say it when no source has told it for long.
 */
function lanTopologyRecordLinkFact(this: LanTopologyView, node: TopologyNode, facts: RecordFacts) {
  // The root without an uplink is the Internet access, not an equipment with a link to tell.
  if (node.is_root && !node.parent_id) return;
  const l = this.messages.links, language = this.locale.language;
  const declared = node.link && node.link !== "unknown" ? node.link : undefined;
  const medium = declared ?? node.detected_link;
  const lastBand = node.detected_link_source === "last_known" && node.detected_band_ghz != null
    ? node.detected_band_ghz.toLocaleString(language) + " GHz" : "";
  const value = medium === "wifi" ? ["Wi-Fi", this.bandLabel(node) || lastBand].filter(Boolean).join(" · ")
    : medium ? this.messages.link_options[medium as keyof typeof this.messages.link_options] ?? medium : l.unknown;
  const contradicted = node.wifi_issues?.includes("medium_difference") ? l.contradicted_wifi
    : node.wifi_issues?.includes("reported_wired") ? l.contradicted_wired : "";
  const note = declared ? contradicted || l.declared
    : node.detected_link_source === "router" ? l.detected_router
    : node.detected_link_source === "radio" ? l.detected_radio
    : node.detected_link_source === "last_known" && node.detected_link_at != null
      ? this.format(l.last_known, {age: agoText(language, node.detected_link_at)})
    : node.link_unknown ? l.unknown_accepted : l.to_specify;
  facts.add(l.label, value, note);
  if (contradicted) facts.last()?.setAttribute("data-contradicted", "");
  // Nothing tells the link of an equipment that answers: the record asks for it, as To do does.
  if (!medium && !node.link_unknown && node.own_status === "online" && (this.manage || this.config.editable)) {
    const specify = document.createElement("button");
    specify.type = "button";
    specify.className = "secondary-action";
    specify.textContent = l.specify;
    specify.disabled = this.busy;
    specify.setAttribute("aria-haspopup", "dialog");
    specify.onclick = () => this.openWaitingPlacement([node.node_id]);
    facts.last()?.append(" ", specify);
  }
}

/**
 * The presence of an equipment read from its trackers: the one that decides, with when it
 * reported, then each other tracker with what it says. Shown when a tracker was read.
 */
function lanTopologyRecordTrackerFacts(this: LanTopologyView, facts: RecordFacts) {
  const trackers = this.record.details?.source_diagnostics?.trackers;
  if (!trackers?.length) return;
  const t = this.messages.trackers, language = this.locale.language;
  const name = (id: string) => {
    const friendly = this.current?.states?.[id]?.attributes?.friendly_name;
    return typeof friendly === "string" ? friendly : id;
  };
  const decides = trackers.find(item => item.decides);
  // A listener says once that a client joined: its report holds while it listens, and its age is how long.
  const when = (item: {at?: number; current?: boolean; quality: string}) => item.at == null ? ""
    : item.current ? this.format(t.held, {age: agoText(language, item.at, true)})
    : item.quality === "stale" ? this.format(t.since, {age: agoText(language, item.at, true)}) : agoText(language, item.at);
  if (decides?.at != null) facts.add(t.presence, decides.home ? t.home : t.away,
    this.format(t.decided_by, {source: t.kinds[decides.kind], age: when(decides)}));
  const qualities: Record<string, string> = t.qualities;
  for (const item of trackers) {
    if (item.decides) continue;
    const said = item.home === undefined ? qualities[item.quality] ?? this.messages.unknown : item.home ? t.home : t.away;
    facts.add(t.kind_labels[item.kind], said, [name(item.entity_id), when(item)].filter(Boolean).join(" · "));
  }
}

/** Hardware: manufacturer and model with the way they were filled, the power, then the quality of the link. */
function lanTopologyRecordHardwareFacts(this: LanTopologyView, node: TopologyNode, facts: RecordFacts) {
  const a = this.messages.addresses, org = node.organization;
  facts.group(this.messages.record.group_hardware);
  // Manufacturer and model: what an administrator typed, else what the most precise source reports.
  const identity = node.identity;
  const hardware = [identity?.manufacturer ?? org?.manufacturer, identity?.model ?? org?.model].filter(Boolean).join(" · ");
  const origins = [...new Set([identity?.manufacturer_source, identity?.model_source].filter((value): value is string => !!value))];
  const reported = origins.filter(value => value !== "manual");
  const filled = !origins.length ? "" : !reported.length ? a.hardware_manual
    : this.format(a.hardware_auto, {source: reported.map(value => addressSourceLabel(this.messages, value)).join(", ")});
  facts.add(this.messages.hardware_model, hardware || null, filled);
  // What the device declares of itself over SNMP: shown as read, never parsed into a model.
  if (node.snmp_description) facts.add(a.snmp_description, node.snmp_description, a.snmp_description_note);
  // What the device said it can do on Wi-Fi when it asked to join, as a listener heard it.
  const wifi = deviceWifiText(this.messages, this.locale.language, node.wifi_capabilities);
  if (wifi) facts.add(this.messages.radios.device_wifi, wifi,
    this.format(this.messages.radios.device_wifi_note, {ago: agoText(this.locale.language, node.wifi_capabilities?.at ?? 0)}));
  facts.add(this.messages.power, node.power_watts == null ? null : `${node.power_watts.toLocaleString(this.locale.language)} W`);
  this.linkQualityFacts(node, facts.group, facts.add, facts.rows);
}

/** State: the measured rate, the coverage of the branch, the incidents, the source in use and the last evidence. */
function lanTopologyRecordStateFacts(this: LanTopologyView, node: TopologyNode, facts: RecordFacts, activeIncidents: number) {
  facts.group(this.messages.record.group_state);
  facts.add(this.messages.measured_link_rate,
    node.traffic_mbps == null ? null : `${node.traffic_mbps.toLocaleString(this.locale.language)} Mbit/s`);
  if (node.maintenance_inherited) facts.add(this.messages.maintenance, this.messages.inherited);
  // A branch that supervises nothing has no coverage to give.
  if (node.branch?.counts.supervised) facts.add(this.messages.branch_coverage,
    `${node.branch.counts.known}/${node.branch.counts.supervised}`);
  if (activeIncidents) facts.add(this.messages.active_incidents, activeIncidents);
  this.recordAlertFact(node, facts);
  this.recordTrackerFacts(facts);
  const source = node.source ?? this.record.details?.source;
  const sourceLabels: Record<string, string> = this.messages.source_labels;
  facts.add(this.messages.active_source, source ? sourceLabels[source] ?? source : null);
  // Age of the newest positive observation, in the largest unit that fits.
  const evidence = this.record.details?.last_evidence;
  if (evidence != null) {
    const age = Math.max(0, Date.now() / 1000 - evidence);
    const [amount, unit]: [number, Intl.RelativeTimeFormatUnit] = age < 60 ? [age, "second"] : age < 3600 ? [age / 60, "minute"]
      : age < 86400 ? [age / 3600, "hour"] : [age / 86400, "day"];
    facts.add(this.messages.last_evidence, new Intl.RelativeTimeFormat(this.locale.language, {numeric:"auto"}).format(-Math.floor(amount), unit));
  }
}

/** Whether the absence of this equipment is told: after how long, to whom and why, with the way to change it. */
function lanTopologyRecordAlertFact(this: LanTopologyView, node: TopologyNode, facts: RecordFacts) {
  const settings = this.snapshot?.alert_settings;
  if (!settings || !node.setup) return;
  const a = this.messages.alerts, language = this.locale.language, alert = node.alert;
  if (node.setup.tracking !== "supervise") {
    facts.add(a.record_label, a.record_none, a.none_observed);
    return;
  }
  const told = !!alert?.minutes;
  const reason = told ? {own: a.reason_own, important: a.reason_important, rule: a.reason_rule, sleeps: ""}[alert.reason]
    : alert ? {own: a.none_own, important: a.none_hint, rule: a.none_rule, sleeps: a.none_sleeps}[alert.reason]
    : settings.important.includes(node.node_id) ? a.none_off : a.none_hint;
  facts.add(a.record_label, told ? a.record_after
    .replace("{duration}", alert.minutes.toLocaleString(language, {style: "unit", unit: "minute", unitDisplay: "short"}))
    .replace("{names}", recipientNames(this.current, language, alert.targets)) : a.record_none, reason);
  const open = this.alertWindow, note = facts.last()?.querySelector(".fact-note");
  if (!open || !note) return;
  // Nothing alerts for an ordinary equipment: a rule of its own is offered; else what decides opens.
  const adds = !alert && !settings.important.includes(node.node_id);
  const change = document.createElement("button");
  change.type = "button";
  change.className = "nc-link";
  change.setAttribute("aria-haspopup", "dialog");
  change.setAttribute("aria-label", (adds ? a.record_add : a.record_edit) + " " + a.record_label);
  change.textContent = adds ? a.record_add : a.record_edit;
  change.onclick = () => open(node.node_id, adds ? "rule" : alert?.reason === "own" ? "own" : "settings");
  note.append(" · ", change);
}

/** The technical rows of Diagnostics; returns the service monitors of the equipment, shown under its record. */
function lanTopologyRecordTechnicalFacts(this: LanTopologyView, node: TopologyNode, facts: RecordFacts) {
  const sourceLabels: Record<string, string> = this.messages.source_labels;
  facts.technicalRows();
  facts.add(this.messages.oui_vendor, this.record.details?.network_info?.oui?.join(", "));
  facts.add("SSDP / UPnP", this.record.details?.network_info?.ssdp?.join(", "));
  facts.add("mDNS / DNS-SD", this.record.details?.network_info?.mdns?.join(", "));
  facts.add(this.messages.connectivity_source, this.record.details?.state_entity);
  const qualities: Record<string, string> = this.messages.source_quality;
  const scopes: Record<string, string> = this.messages.source_scope;
  if (node.last_checkin != null && node.checkin_due != null) {
    facts.add(this.messages.last_checkin, formatTopologyMoment(this.locale.language, node.last_checkin * 1000));
    facts.add(this.messages.checkin_due, formatTopologyMoment(this.locale.language, node.checkin_due * 1000));
    if (node.reason === "checkin_overdue") facts.add(this.messages.reasons.checkin_overdue,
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
  facts.technicalRows();
  const diagnostics = this.record.details?.source_diagnostics;
  if (diagnostics) {
    const connectivity = diagnostics.connectivity;
    // Known through its trackers alone, the equipment has no connectivity measurement to name:
    // Diagnostics shows its trackers instead.
    if (connectivity.quality !== "not_configured" || !diagnostics.trackers?.length) facts.add(this.messages.connectivity_measurement, [
      connectivity.provider && sourceLabels[connectivity.provider],
      qualities[connectivity.quality],
      connectivity.scope && scopes[connectivity.scope],
    ].filter(Boolean).join(" · "));
    if (connectivity.max_age) facts.add(this.messages.connectivity_max_age,
      connectivity.max_age.toLocaleString(this.locale.language, { style: "unit", unit: "second" }));
  }
  for (const [label, entity, quality] of [
    [this.messages.power_sensor, this.record.details?.power_sensor, diagnostics?.power],
    [this.messages.traffic_rate_sensor, this.record.details?.traffic_sensor, diagnostics?.traffic],
    [this.messages.observed_switch, this.record.details?.power_switch, diagnostics?.power_switch],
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
function lanTopologyRecordTrackingSummary(this: LanTopologyView, node: TopologyNode, trackingFacts: {entities?: number; reports?: number} | undefined) {
  const trackingWindow = this.trackingWindow;
  if (!trackingWindow) return undefined;
  const language = this.locale.language, r = this.messages.record, w = this.messages.workshop;
  const counted = (count: number, forms: PluralForms) =>
    formatTopologyMessage(pluralText(forms, language, count), language, {count});
  const block = document.createElement("div");
  block.className = "record-tracking-summary";
  const name = document.createElement("span");
  name.className = "record-tracking-name";
  name.textContent = this.messages.record_tabs.tracking;
  const state = document.createElement("strong");
  state.textContent = {supervise: w.tracking_supervise, observe: w.tracking_observe, ignore: w.tracking_ignore}[node.setup?.tracking ?? "supervise"];
  const line = document.createElement("p");
  line.append(state, [
    trackingFacts?.entities ? counted(trackingFacts.entities, pluralForms(r, "entities_optional")) : "",
    trackingFacts?.reports ? counted(trackingFacts.reports, pluralForms(r, "reports_attached")) : "",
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
  return block;
}

/** The Wi-Fi declarations the router contradicts, each with its usual remedy, above the facts. */
function lanTopologyRecordWifiIssues(this: LanTopologyView, node: TopologyNode) {
  if (!node.wifi_issues?.length) return;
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
    ["network_graph", this.messages.view_on_map],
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
