// Schematic: drawing, zoom, trail, legend and detached equipment.

interface LanTopologyView {
  internetGateway: typeof lanTopologyInternetGateway;
  withInternet: typeof lanTopologyWithInternet;
  showDiagramScale: typeof lanTopologyShowDiagramScale;
  setZoom: typeof lanTopologySetZoom;
  renderDetached: typeof lanTopologyRenderDetached;
  renderDiagramTrail: typeof lanTopologyRenderDiagramTrail;
  renderDiagramLegend: typeof lanTopologyRenderDiagramLegend;
}

LanTopologyView.prototype.internetGateway = lanTopologyInternetGateway;
LanTopologyView.prototype.withInternet = lanTopologyWithInternet;
LanTopologyView.prototype.showDiagramScale = lanTopologyShowDiagramScale;
LanTopologyView.prototype.setZoom = lanTopologySetZoom;
LanTopologyView.prototype.renderDetached = lanTopologyRenderDetached;
LanTopologyView.prototype.renderDiagramTrail = lanTopologyRenderDiagramTrail;
LanTopologyView.prototype.renderDiagramLegend = lanTopologyRenderDiagramLegend;

// The Internet node sits upstream of a top-level gateway: the one chosen in the card, or
// else the only top-level gateway when the integration reads an Internet connection.
function lanTopologyInternetGateway(this: LanTopologyView, nodes: TopologyNode[], root?: string) {
  const top = (node: TopologyNode) => !node.parent_id || node.node_id === root;
  if (this.config.wan_gateway)
    return nodes.some(node => node.node_id === this.config.wan_gateway && top(node)) ? this.config.wan_gateway : undefined;
  const wan = this.snapshot?.wan;
  if (!wan || wan.status === "not_configured") return undefined;
  const gateways = nodes.filter(node => top(node) && node.node_type === "gateway");
  return gateways.length === 1 ? gateways[0].node_id : undefined;
}

// Adds the selectable Internet node ("wan") above its gateway, for the Schematic and the Constellation.
function lanTopologyWithInternet(this: LanTopologyView, nodes: TopologyNode[], root?: string) {
  const gateway = this.internetGateway(nodes, root);
  if (!gateway) return nodes;
  const internet: TopologyNode = {node_id:"wan", name:this.messages.internet, node_type:"internet",
    parent_id:null, is_root:true, ip:null, family:null, effective_status:this.snapshot?.wan?.status ?? "unknown",
    maintenance:false, maintenance_until:null};
  // What reaches the gateway from the Internet is no declared Ethernet link: it carries no speed.
  return [internet, ...nodes.map(node => node.node_id === gateway ? {...node, parent_id:"wan", link:"wired", speed_mbps:null} : node)];
}

function lanTopologyShowDiagramScale(this: LanTopologyView, scale: number) {
  // Shows the drawn scale next to the zoom controls and stops the steps at the zoom limits.
  this.diagramScale.textContent = scale.toLocaleString(this.locale.language, { style: "percent", maximumFractionDigits: 0 });
  // The row layout of a phone keeps its own width fit, so its zoom stays relative to it.
  const step = (by: number) => this.setZoom((this.diagramRows ? this.zoom : this.diagramScaleNow) + by);
  this.drawingBar.show(this.messages, this.diagramLayoutControls, {
    out: () => step(-0.25), in: () => step(0.25), atLeast: scale <= 0.1, atMost: scale >= 2, fitted: this.diagramFit,
    fit: () => {
      this.diagramFocusKey = "";
      this.diagramFit = true;
      // The row layout scales by its zoom alone: fitting it means its natural size again.
      this.zoom = 1;
      console.debug("[ha_network_center] Diagram fitted to its stage");
      this.render();
    },
  }, this.fullView.hidden ? undefined : this.fullView);
}

function lanTopologySetZoom(this: LanTopologyView, scale: number, settled = true) {
  // Zooming leaves the fitted view; it may go below the fitted scale down to a tenth.
  this.diagramFit = false;
  this.zoom = Math.min(2, Math.max(0.1, scale));
  if (settled) console.debug("[ha_network_center] Diagram zoom changed", this.zoom);
  this.render();
}

function lanTopologyRenderDetached(this: LanTopologyView, nodes: TopologyNode[], filtered: boolean, statuses: Record<string, string>) {
  this.detached.hidden = nodes.length === 0;
  const key = JSON.stringify([this.locale.language, filtered, nodes.map(node =>
    [node.node_id, node.name, node.family, node.link, node.speed_mbps, this.config.show_link_speed, node.wifi_issues, node.observed_wifi_parent_id, node.wifi_band_ghz, node.effective_status, node.icon, node.node_type])]);
  if (key === this.detachedKey) return;
  this.detachedKey = key;
  this.detached.ontoggle = () => {
    if (!filtered) this.detachedOpen = this.detached.open;
  };
  this.detached.open = filtered || this.detachedOpen;
  const summary = document.createElement("summary");
  summary.textContent = `${this.messages.detached_wifi} (${nodes.length.toLocaleString(this.locale.language)})`;
  const groups = new Map<string, TopologyNode[]>();
  for (const node of nodes) {
    const family = node.family || this.messages.unknown;
    const group = groups.get(family) ?? [];
    group.push(node);
    groups.set(family, group);
  }
  const fragment = document.createDocumentFragment();
  fragment.append(summary);
  const compare = this.alphabetical();
  for (const [family, group] of [...groups].sort(([a],[b]) => compare(a,b))) {
    const heading = document.createElement("strong");
    heading.textContent = family;
    const row = document.createElement("div");
    row.className = "detached-group";
    for (const node of group.sort((a,b) => compare(a.name,b.name) || a.node_id.localeCompare(b.node_id))) {
      const button = document.createElement("button");
      button.type = "button";
      const status = statusPill(node.effective_status, statuses[node.effective_status] ?? this.messages.unknown);
      button.dataset.liveNode = node.node_id;
      button.dataset.kept = "device:" + node.node_id;
      button.append(node.name);
      this.appendBand(button, node);
      button.append(status);
      button.addEventListener("click", () => void this.selectNode(node.node_id));
      button.prepend(equipmentIcon(node.node_type, node.icon));
      row.append(button);
    }
    fragment.append(heading, row);
  }
  replaceShown(this.detached, [...fragment.childNodes]);
}

// Path to the selection, as in the other graph views. A step outside the drawn
// branch widens the diagram to that device before selecting it.
function lanTopologyRenderDiagramTrail(this: LanTopologyView, snapshot: Snapshot, drawn: ReadonlySet<string>) {
  const byId = new Map(displayNodes(snapshot.nodes).map(node => [node.node_id, node]));
  const lineage: TopologyNode[] = [];
  for (let node = byId.get(this.selection ?? ""); node && !lineage.includes(node); node = byId.get(node.parent_id ?? "")) lineage.unshift(node);
  const scoped = !!(this.diagramBranch ?? this.diagramRoot) && (this.diagramBranch ?? this.diagramRoot) !== this.config.root;
  this.diagramTrail.setAttribute("aria-label", this.messages.selection_path);
  const steps: HTMLButtonElement[] = [];
  const step = (text: string, run: () => void, current: boolean, outside: boolean) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "selection-step";
    button.textContent = text;
    button.toggleAttribute("data-outside", outside);
    if (outside) button.setAttribute("aria-label", text + " · " + this.messages.outside_view);
    if (current) button.setAttribute("aria-current", "page");
    button.onclick = run;
    steps.push(button);
  };
  if (scoped) step(this.messages.local_network, () => {
    this.diagramRoot = this.config.root;
    this.diagramBranch = undefined;
    this.diagramFocusKey = "";
    this.clearDetails();
    console.debug("[ha_network_center] Diagram widened to the configured start");
    this.render();
  }, false, true);
  for (const node of lineage) {
    const outside = !drawn.has(node.node_id);
    step(node.name, () => {
      if (outside) {
        this.diagramRoot = node.node_id;
        this.diagramBranch = undefined;
        this.diagramFocusKey = "";
        console.debug("[ha_network_center] Diagram widened from the selection path");
      }
      void this.selectNode(node.node_id);
    }, node.node_id === this.selection, outside);
  }
  replaceShown(this.diagramTrail, steps);
  this.diagramTrail.hidden = this.diagramViewport.hidden || !steps.length;
  keepChildren(this.drawingPlaces().path, this.diagramTrail.hidden ? [] : [this.diagramTrail]);
  // A path longer than its row scrolls sideways; it opens on its last step, the selection.
  this.diagramTrail.scrollLeft = this.diagramTrail.scrollWidth;
}

// Legend under the schematic: the kinds of link drawn, then the states present.
function lanTopologyRenderDiagramLegend(this: LanTopologyView, nodes: TopologyNode[]) {
  const states = new Set(nodes.map(node => node.reason === "pending" && node.effective_status === "online" ? "pending" : node.effective_status));
  const media = new Set(nodes.filter(node => node.parent_id).map(node => node.link === "mesh" ? "wifi" : node.link ?? "unknown"));
  const living = nodes.some(node => node.parent_id && node.link === "wired" && node.mapAssociation !== "network" &&
    wireIsAlive(wireHealth(node)));
  const speeds = wireSpeeds(nodes);
  const key = JSON.stringify([this.locale.language, [...states].sort(), [...media].sort(), living, speeds.map(([name]) => name)]);
  if (key === this.diagramLegendKey) return;
  this.diagramLegendKey = key;
  const o = this.messages.constellation;
  const links: Record<string, string> = this.messages.link_options;
  this.diagramLegend.setAttribute("aria-label", o.legend);
  const entry = (text: string, className: string, health?: string) => {
    const item = document.createElement("li");
    const sample = document.createElement("span");
    sample.className = "constellation-sample " + className;
    if (health) sample.dataset.health = health;
    item.append(sample, text);
    return item;
  };
  const items: HTMLLIElement[] = [];
  if (media.has("wired")) items.push(entry(links.wired, "line"));
  if (media.has("wifi")) items.push(entry(links.wifi, "line wireless"));
  if (media.has("unknown")) items.push(entry(links.unknown, "line unknown"));
  for (const [speed, mbps] of speeds) {
    const item = entry(rateText(this.locale.language, mbps), "line speed");
    (item.firstElementChild as HTMLElement).dataset.speed = speed;
    items.push(item);
  }
  if (living) {
    const rhythm = entry(o.legend_wire_rhythm, "line glow");
    rhythm.dataset.motion = "";
    items.push(rhythm);
  }
  const labels: Record<string, string> = o.states;
  for (const [state, text] of Object.entries(labels)) if (state === "online" || states.has(state)) items.push(entry(text, "dot", state));
  this.diagramLegend.replaceChildren(...items);
}
