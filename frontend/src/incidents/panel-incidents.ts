// Incidents view: active incidents with their cause, and the resolved history page by page.

interface LanTopologyView {
  renderIncidentList: typeof lanTopologyRenderIncidentList;
}

LanTopologyView.prototype.renderIncidentList = lanTopologyRenderIncidentList;

function lanTopologyRenderIncidentList(this: LanTopologyView, snapshot: Snapshot, nodes: TopologyNode[]): void {
  const resolved = this.incidentPaging.state === "resolved";
  // The open incidents keep their count on the state filter, whatever the severity chosen.
  const scope = this.config.root ? new Set(nodes.map(node => node.node_id)) : null;
  const openCount = snapshot.incidents.filter(incident => !scope || scope.has(incident.cause) ||
    incident.affected?.some(id => scope.has(id))).length;
  const activeLabel = document.createElement("span");
  activeLabel.textContent = this.messages.active;
  const activeCount = document.createElement("small");
  activeCount.textContent = openCount.toLocaleString(this.locale.language);
  this.activeIncidents.replaceChildren(activeLabel, activeCount);
  this.resolvedIncidents.textContent = this.messages.resolved;
  this.activeIncidents.setAttribute("aria-pressed", String(!resolved));
  this.resolvedIncidents.setAttribute("aria-pressed", String(resolved));
  this.incidentSeverity.setAttribute("aria-label", this.messages.filter_incident_severity);
  this.incidentSeverity.options[0].text = this.messages.all_incident_severities;
  this.incidentSeverity.options[1].text = this.messages.normal_severity;
  this.incidentSeverity.options[2].text = this.messages.critical;
  this.incidentPrevious.textContent = this.messages.previous;
  this.incidentNext.textContent = this.messages.next;
  this.incidentRefresh.textContent = this.messages.refresh;
  // Paging only shows when the resolved history spans more than one page.
  this.incidentRefresh.hidden = !resolved;
  this.incidentPrevious.hidden = this.incidentNext.hidden = !resolved ||
    (this.incidentPaging.history?.total ?? 0) <= LanTopologyView.incidentPageSize;
  this.renderSeverityChips(resolved);
  this.incidentPrevious.disabled = this.incidentPaging.loading || this.incidentPaging.offset === 0;
  this.incidentNext.disabled = this.incidentPaging.loading || this.incidentPaging.error ||
    this.incidentPaging.offset + LanTopologyView.incidentPageSize >= (this.incidentPaging.history?.total ?? 0);
  this.incidentRefresh.disabled = this.incidentPaging.loading;
  if (resolved && (this.incidentPaging.loading || this.incidentPaging.error)) {
    this.list.textContent = this.incidentPaging.loading
      ? this.messages.loading_resolved_incidents
      : this.messages.could_not_load_resolved_incidents;
    return;
  }

  const list = document.createElement("ul");
  const names = new Map(snapshot.nodes.map((node) => [node.node_id, node.name]));
  const filter = this.incidentSeverity.value;
  const scopedIds = this.config.root ? new Set(nodes.map(node=>node.node_id)) : null;
  const incidents = resolved ? this.incidentPaging.history?.incidents ?? []
    : snapshot.incidents.filter((incident) => (!filter || incident.severity === filter) && (!scopedIds || scopedIds.has(incident.cause) || incident.affected?.some(id=>scopedIds.has(id))));
  const resolutions: Record<string, string> = this.messages.resolutions;
  const moment = (seconds: number) => formatTopologyMoment(this.locale.language, seconds * 1000);
  let offersActions = false;
  for (const incident of incidents) {
    const item = document.createElement("li");
    const severity = incident.severity === "critical"
      ? this.messages.critical
      : this.messages.normal_severity;
    const name = names.get(incident.cause);
    const causeNode = incident.cause ? snapshot.nodes.find(node => node.node_id === incident.cause) : undefined;
    // An open incident whose cause does not answer says so in its title.
    const silent = !resolved && causeNode?.effective_status === "offline";
    // The cause opens its record beside the incidents: a click never leaves the view.
    const openCause = () => void this.selectNode(incident.cause);
    if (name) {
      const cause = document.createElement("button");
      cause.type = "button";
      cause.textContent = silent ? this.format(this.messages.incident_text.not_answering, {name}) : name;
      cause.dataset.cause = incident.cause;
      // What it says follows the state of the cause: drawn again, it is known by its incident.
      cause.dataset.kept = "incident:" + incident.incident_id;
      cause.addEventListener("click", openCause);
      item.append(cause);
    } else {
      item.textContent = this.messages.unknown_cause;
    }
    item.className = "incident-row";
    item.append(statusPill(incident.severity, severity));
    const timeline = [];
    // What happened to the cause and for how long, before the counts and dates.
    if (!resolved && causeNode) {
      const state = (this.messages.statuses as Record<string, string>)[causeNode.effective_status] ?? this.messages.unknown;
      timeline.push([silent ? "" : state, this.linkLabel(causeNode)].filter(Boolean).join(" · "));
    }
    if (!resolved && typeof incident.opened_at === "number" && Number.isFinite(incident.opened_at)) {
      timeline.push(this.format(this.messages.incident_for, {duration: this.elapsed(Date.now() / 1000 - incident.opened_at)}));
    }
    // Its last sign of life, and whether the equipment it hangs from still answers.
    if (silent && typeof causeNode?.last_answer === "number" && Number.isFinite(causeNode.last_answer)) {
      timeline.push(this.format(this.messages.incident_text.last_answer, {date: moment(causeNode.last_answer)}));
    }
    if (silent && causeNode) {
      const upstreamId = displayNode(causeNode).parent_id;
      const upstream = upstreamId ? snapshot.nodes.find(node => node.node_id === upstreamId) : undefined;
      if (upstream?.effective_status === "online") timeline.push(this.format(this.messages.incident_text.upstream_ok, {name: upstream.name}));
    }
    if (incident.affected) {
      if (incident.affected.length > 1 || incident.affected[0] !== incident.cause)
        timeline.push(this.messages.affected_devices + " · " + incident.affected.length.toLocaleString(this.locale.language));
    }
    if (typeof incident.opened_at === "number" && Number.isFinite(incident.opened_at)) {
      timeline.push(this.format(this.messages.incident_opened_at, { date: moment(incident.opened_at) }));
    }
    if (resolved && typeof incident.resolved_at === "number" && Number.isFinite(incident.resolved_at)) {
      timeline.push(this.format(this.messages.incident_resolved_at, { date: moment(incident.resolved_at) }));
    }
    if (resolved && incident.resolution && resolutions[incident.resolution]) {
      timeline.push(resolutions[incident.resolution]);
    }
    if (timeline.length) {
      const detail = document.createElement("span");
      detail.className = "incident-meta";
      detail.textContent = timeline.join(" · ");
      item.append(detail);
    }
    // In the panel an open incident offers maintenance of its cause.
    if (!resolved && incident.cause && causeNode && (this.manage || this.hasAttribute("data-embedded"))) {
      const hold = document.createElement("button");
      hold.type = "button";
      hold.className = "secondary-action incident-action";
      // The ellipsis says that a choice of duration follows.
      hold.textContent = this.messages.maintenance + "…";
      hold.onclick = () => this.quickMaintenance(incident.cause!);
      item.append(hold);
      // A device switched off on purpose leaves the incidents until it answers again.
      const off = document.createElement("button");
      off.type = "button";
      off.className = "secondary-action incident-action";
      off.textContent = this.messages.mark_switched_off;
      off.disabled = this.busy;
      off.onclick = () => void this.quickSwitchedOff(incident.cause!);
      item.append(off);
      const record = document.createElement("button");
      record.type = "button";
      record.className = "secondary-action incident-action";
      record.textContent = this.messages.incident_text.open_record;
      record.onclick = openCause;
      item.append(record);
      offersActions = true;
    }
    list.append(item);
  }
  if (list.childElementCount) {
    const drawn: HTMLElement[] = [list];
    // One sentence tells the two actions apart, under the incidents that offer them.
    if (offersActions) {
      const hint = document.createElement("p");
      hint.className = "incident-actions-hint";
      hint.textContent = this.messages.incident_text.actions_hint;
      drawn.push(hint);
    }
    replaceShown(this.list, drawn);
  }
  else if (filter) this.list.textContent = this.messages.no_matching_incidents;
  else if (resolved) this.list.textContent = this.messages.no_resolved_incidents;
  else this.list.textContent = this.messages.no_active_incidents;
  if (this.switchedOffError) {
    const error = document.createElement("p");
    error.className = "maintenance-error";
    error.setAttribute("role", "alert");
    error.textContent = this.switchedOffError;
    this.list.prepend(error);
  }
  return;
}
