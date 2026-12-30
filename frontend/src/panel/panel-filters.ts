// Device and incident filters, grouped by criterion.

interface LanTopologyView {
  normalized: typeof lanTopologyNormalized;
  alphabetical: typeof lanTopologyAlphabetical;
  filterChip: typeof lanTopologyFilterChip;
  filterGroup: typeof lanTopologyFilterGroup;
  renderFilterChips: typeof lanTopologyRenderFilterChips;
  renderSeverityChips: typeof lanTopologyRenderSeverityChips;
}

LanTopologyView.prototype.normalized = lanTopologyNormalized;
LanTopologyView.prototype.alphabetical = lanTopologyAlphabetical;
LanTopologyView.prototype.filterChip = lanTopologyFilterChip;
LanTopologyView.prototype.filterGroup = lanTopologyFilterGroup;
LanTopologyView.prototype.renderFilterChips = lanTopologyRenderFilterChips;
LanTopologyView.prototype.renderSeverityChips = lanTopologyRenderSeverityChips;

function lanTopologyNormalized(this: LanTopologyView, value: string) {
  return value.normalize("NFD").replace(/\p{M}/gu, "").toLocaleLowerCase(this.locale.language);
}

function lanTopologyAlphabetical(this: LanTopologyView) {
  const collator = new Intl.Collator(this.locale.language, {sensitivity:"base", numeric:true});
  return (a: string, b: string) => collator.compare(a,b);
}

function lanTopologyFilterChip(this: LanTopologyView, name: string, count: number | undefined, pressed: boolean, filter: string, action: () => void) {
  const chip = document.createElement("button");
  chip.type = "button";
  chip.className = "filter-chip";
  chip.dataset.filter = filter;
  // Its count moves with the network: drawn again, the chip is known by what it filters.
  chip.dataset.kept = "filter:" + filter;
  chip.setAttribute("aria-pressed", String(pressed));
  const label = document.createElement("span");
  label.textContent = name;
  chip.append(label);
  if (count !== undefined) {
    const total = document.createElement("small");
    total.textContent = count.toLocaleString(this.locale.language);
    chip.append(total);
  }
  chip.onclick = action;
  return chip;
}

// Filters of the List and Wi-Fi views as chips, one labelled group per criterion: each
// group has its own "All" chip, and the groups combine (for example offline and Wi-Fi).
// Pressing the active chip of a group clears that group only.
function lanTopologyFilterGroup(this: LanTopologyView, label: string, all: string, count: number, cleared: boolean, clear: () => void) {
  const group = document.createElement("div");
  group.className = "filter-chip-group";
  group.setAttribute("role", "group");
  group.setAttribute("aria-label", label);
  const caption = document.createElement("span");
  caption.className = "filter-group-label";
  caption.setAttribute("aria-hidden", "true");
  caption.textContent = label;
  group.append(caption, this.filterChip(all, count, cleared, "all", clear));
  return group;
}

function lanTopologyRenderFilterChips(this: LanTopologyView, statuses: Record<string, string>, links: Record<string, string>,
                                      shown: TopologyNode[]) {
  // The chips count the equipment the view shows (its branch and the scope of a card), as the
  // views place it: a client its router alone places counts among those without a known access point.
  const nodes = shown.filter(node => this.view !== "wifi" || node.link === "wifi");
  const key = JSON.stringify([this.locale.language, this.view, this.statusFilter.value, this.linkFilter.value,
    this.placementFilter, nodes.map(node => [node.effective_status, node.link, node.mapAssociation])]);
  if (key === this.filterChipsKey) return;
  this.filterChipsKey = key;
  const labels = this.messages.filter_groups;
  const changed = () => {
    console.debug("[ha_network_center] Updated device filters", this.statusFilter.value, this.linkFilter.value, this.placementFilter);
    this.render();
  };
  const choices = (group: HTMLElement, select: HTMLSelectElement, names: Record<string, string>, value: (node: TopologyNode) => string) => {
    const counts = new Map<string, number>();
    for (const node of nodes) counts.set(value(node), (counts.get(value(node)) ?? 0) + 1);
    for (const option of select.options) {
      const count = counts.get(option.value) ?? 0;
      if (!option.value || (!count && select.value !== option.value)) continue;
      group.append(this.filterChip(names[option.value] ?? option.value, count, select.value === option.value, option.value, () => {
        select.value = select.value === option.value ? "" : option.value;
        select.dispatchEvent(new Event("change"));
      }));
    }
  };
  const status = this.filterGroup(labels.status, this.messages.filter_all, nodes.length, !this.statusFilter.value, () => {
    this.statusFilter.value = "";
    changed();
  });
  choices(status, this.statusFilter, statuses, node => node.effective_status);
  const rendered = [status];
  const waiting = nodes.filter(isUnassigned).length;
  if (this.view === "wifi") {
    // Wi-Fi: the access point criterion keeps the clients whose access point is unknown.
    if (waiting || this.placementFilter) {
      const placement = this.filterGroup(labels.placement, labels.all_access_points, nodes.length, !this.placementFilter, () => {
        this.placementFilter = "";
        changed();
      });
      placement.append(this.filterChip(this.messages.unknown_access_point, waiting, !!this.placementFilter, "unassigned", () => {
        this.placementFilter = this.placementFilter ? "" : "unassigned";
        changed();
      }));
      // Two chips, and a real choice: the clients to place against all the others.
      placement.dataset.choice = "";
      rendered.push(placement);
    }
  } else {
    const link = this.filterGroup(labels.link, labels.all_links, nodes.length, !this.linkFilter.value && !this.placementFilter, () => {
      this.linkFilter.value = this.placementFilter = "";
      changed();
    });
    choices(link, this.linkFilter, links, node => this.linkMedium(node));
    if (waiting || this.placementFilter) link.append(this.filterChip(this.messages.filter_to_attach, waiting, !!this.placementFilter, "unassigned", () => {
      this.placementFilter = this.placementFilter ? "" : "unassigned";
      changed();
    }));
    rendered.push(link);
  }
  // A group with nothing to choose besides "All" is left out.
  replaceShown(this.filterChips, rendered.filter(group => group.querySelectorAll(".filter-chip").length > 2
    || "choice" in group.dataset || group.querySelector(".filter-chip[aria-pressed=true]:not([data-filter=all])")));
}

// Severity chips of the Incidents view, bound to the severity select. Active incidents
// show their count per severity; the resolved history is paged, so it shows none.
function lanTopologyRenderSeverityChips(this: LanTopologyView, resolved: boolean) {
  const active = this.snapshot?.incidents ?? [];
  this.incidentChips.setAttribute("aria-label", this.messages.filter_incident_severity);
  this.incidentStates.setAttribute("aria-label", this.messages.incident_state);
  this.incidentStateCaption.textContent = this.messages.filter_groups.status;
  const caption = document.createElement("span");
  caption.className = "filter-group-label";
  caption.setAttribute("aria-hidden", "true");
  caption.textContent = this.messages.filter_groups.severity;
  const chips = [["", this.messages.filter_all], ["critical", this.messages.critical],
    ["normal", this.messages.normal_severity]].map(([value, name]) => {
    const count = resolved ? undefined : value ? active.filter(incident => incident.severity === value).length : active.length;
    return this.filterChip(name, count, this.incidentSeverity.value === value, value || "all", () => {
      if (this.incidentSeverity.value === value) return;
      this.incidentSeverity.value = value;
      this.incidentSeverity.dispatchEvent(new Event("change"));
    });
  });
  replaceShown(this.incidentChips, [caption, ...chips]);
}
