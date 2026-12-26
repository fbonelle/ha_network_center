// Schematic drawing: layout, wires, Wi-Fi client blocks and equipment nodes, fitted to the stage.

interface LanTopologyView {
  renderDiagram: typeof lanTopologyRenderDiagram;
}

LanTopologyView.prototype.renderDiagram = lanTopologyRenderDiagram;

function lanTopologyRenderDiagram(this: LanTopologyView, statuses: Record<string, string>, nodes: TopologyNode[], query: string, matching: ReadonlySet<string> | null) {
  const snapshot = this.snapshot;
  if (!snapshot) return;
  this.diagramViewport.setAttribute("aria-label", this.messages.scrollable_network_diagram);
  this.diagramLabels.setAttribute("aria-label", this.messages.diagram_labels);
  this.diagramLabels.options[0].textContent = this.messages.names;
  this.diagramLabels.options[1].textContent = this.messages.ip_addresses;
  this.diagramLabels.options[2].textContent = this.messages.hide_labels;

  const observer = snapshot.observer_node_id;
  const path = observer && this.selection && this.showObserverPath &&
    nodes.some((node) => node.node_id === this.selection)
    ? observerPath(snapshot.nodes, observer, this.selection) : undefined;
  if (matching && path && !this.config.root && !this.config.family) {
    const visible = new Set([...nodes.map((node) => node.node_id), ...path]);
    const byId = new Map(nodes.map(node => [node.node_id, node]));
    nodes = snapshot.nodes.filter(node => visible.has(node.node_id)).map(node => byId.get(node.node_id) ?? node);
  }
  this.diagramPath.textContent = this.messages.observer_path;
  this.diagramPath.disabled = !observer;
  this.diagramPath.setAttribute("aria-pressed", String(this.showObserverPath));
  this.diagramPathStatus.textContent = path === null
    ? this.messages.no_declared_physical_path : "";
  nodes = this.withInternet(nodes, this.diagramRoot);
  const parentIds = new Set(snapshot.nodes.map(node => node.parent_id));
  const detached = nodes.filter(node => node.link === "wifi" && !node.parent_id && !node.is_root
    && node.node_id !== this.config.root && !diagramInfrastructure.has(node.node_type ?? "") && !parentIds.has(node.node_id));
  this.renderDetached(detached, !!matching, statuses);
  const detachedIds = new Set(detached.map(node => node.node_id));
  nodes = nodes.filter(node => !detachedIds.has(node.node_id));
  this.diagramViewport.hidden = nodes.length === 0;
  this.renderDiagramTrail(snapshot, new Set(nodes.map(node => node.node_id)));
  this.diagramTools.hidden ||= nodes.length === 0;
  if (!nodes.length) this.diagramTools.style.display = "none";
  const available = this.diagramViewport.clientWidth;
  const mobileBranches = !matching && available > 0 && available < 500;
  const branches = mobileBranches ? mobileDiagramBranches(nodes, this.mobileDiagramExpanded)
    : diagramBranches(nodes, matching ? new Set() : this.diagramCollapsed);
  nodes = nodes.filter(node => branches.visible.has(node.node_id));
  const upstream = this.diagramUpstream;
  if (upstream && !nodes.some(n=>n.node_id===upstream.node_id) && nodes.some(n=>n.parent_id===upstream.node_id))
    nodes = [upstream,...nodes];
  const wide = this.config.orientation === "horizontal" || (this.config.orientation !== "vertical" && available >= (this.manage ? 740 : 500));
  const families = topologyChildren(nodes);
  const compareNodes = topologyOrder(families,this.locale.language,this.config.sort_by);
  for (const siblings of families.values()) siblings.sort(compareNodes);
  nodes = [...(families.get(null) ?? [])];
  for (const node of nodes) nodes.push(...(families.get(node.node_id) ?? []));
  // The height of the stage comes from the layout, never from the drawing itself: the
  // viewport's maximum on a card, or its stretched height in the panel or a sized card.
  const stageHeight = () => {
    const ceiling = parseFloat(getComputedStyle(this.diagramViewport).maxHeight);
    return Number.isFinite(ceiling) ? ceiling : this.diagramViewport.clientHeight;
  };
  const drawnDevices = nodes;
  let base = layoutTopology(nodes, wide);
  // A left-to-right drawing taller than its stage folds the end devices of each parent into
  // groups: the infrastructure then shows whole, and each group says how many devices it
  // holds and how many do not answer. A group unfolds on demand, for a search or a filter,
  // and around the selection.
  const stage = wide && !mobileBranches ? stageHeight() : 0;
  const grouped = stage > 0
    && base.height * Math.max(diagramMinimumScale, Math.min(1, available / Math.max(1, base.width))) > stage;
  const groupInfo = new Map<string, {group: DiagramGroup; members: TopologyNode[]; silent: number; label: string}>();
  let grouping: {slots: ReadonlyMap<string, number>; packed: ReadonlySet<string>} | undefined;
  if (grouped) {
    const groups = diagramEndGroups(nodes);
    const m = this.messages;
    const unfolded = (group: DiagramGroup) => !!matching || this.diagramUnfoldAll || this.diagramUnfolded.has(group.id)
      || (!!this.selection && group.members.includes(this.selection));
    const silent = (node: TopologyNode) => node.effective_status === "offline" || node.effective_status === "unreachable";
    const result = diagramWithGroups(nodes, groups, unfolded, (group, members) => {
      const forms = group.medium === "wifi" ? pluralForms(m.home, "wifi_clients")
        : pluralForms(m, group.medium === "wired" ? "group_wired" : "group_devices");
      const label = this.plural(forms, members.length);
      const down = members.filter(silent).length;
      groupInfo.set(group.id, {group, members, silent: down, label});
      // The handle stands in the tree as a device would: its wire lives while one member answers.
      const handle: TopologyNode = {node_id: group.id, name: label, node_type: "group", parent_id: group.parent,
        link: group.medium === "mixed" ? "unknown" : group.medium, ip: null, family: null, maintenance: false, maintenance_until: null,
        effective_status: members.some(member => member.effective_status === "online") ? "online" : members[0].effective_status,
        speed_mbps: Math.max(0, ...members.map(member => member.speed_mbps ?? 0)) || undefined};
      return handle;
    // The devices that do not answer come first in an unfolded group.
    }, members => [...members.filter(silent), ...members.filter(member => !silent(member))]);
    nodes = result.nodes;
    grouping = {slots: result.slots, packed: result.packed};
    base = layoutTopology(nodes, wide, 120, 145, grouping);
  }
  // The schematic of the panel takes the shape of its stage, as the other drawings do.
  const spread = stage > 0 && this.hasAttribute("data-embedded") ? diagramSpread(base, {width: available, height: stage}) : undefined;
  if (spread && spread.scale > 1) base = layoutTopology(nodes, wide, 120, spread.row, grouping, spread.column);
  const foldable = [...groupInfo.keys()];
  // On a phone the end devices of a parent are folded under it instead: the same control unfolds them all.
  const carriers = mobileBranches ? [...branches.descendants.keys()] : [];
  const allUnfolded = mobileBranches ? carriers.length > 0 && carriers.every(id => this.mobileDiagramExpanded.has(id))
    : foldable.length > 0 && foldable.every(id => grouping!.packed.has(id));
  this.diagramLayoutControls = [{key: "fold-all", icon: allUnfolded ? "mdi:unfold-less-horizontal" : "mdi:unfold-more-horizontal",
    label: allUnfolded ? this.messages.collapse_all_groups : this.messages.expand_all_groups,
    // A drawing that shows everything has nothing to unfold: its control keeps its place.
    disabled: !(mobileBranches ? carriers : foldable).length || !!matching,
    run: () => {
      if (mobileBranches) {
        this.mobileDiagramExpanded.clear();
        if (!allUnfolded) for (const id of carriers) this.mobileDiagramExpanded.add(id);
      } else {
        this.diagramUnfoldAll = !allUnfolded;
        this.diagramUnfolded.clear();
      }
      console.debug("[ha_network_center] Diagram groups all unfolded: %s, groups=%d", !allUnfolded, (mobileBranches ? carriers : foldable).length);
      this.render();
    }}];
  // The percentage and the step limits follow the scale actually drawn; positionFrame
  // refreshes them once the fitted scale is known.
  this.showDiagramScale(this.diagramFit ? this.diagramScaleNow : this.zoom);
  const columns = base.width / 120;
  let compactWidth = !wide && !this.manage && columns && available
    ? Math.min(120, Math.max(86, Math.floor(available / columns))) : 120;
  let horizontal = wide;
  let layout = compactWidth < 120 ? layoutTopology(nodes, false, compactWidth) : base;
  if (!wide && this.config.orientation !== "vertical" && available > 0 && layout.width > available) {
    const across = layoutTopology(nodes, true, 120, 112);
    if (across.width < layout.width) {
      horizontal = true;
      compactWidth = 98;
      layout = across;
    }
  }
  const folded = mobileBranches && !Array.from(branches.descendants.keys()).some(id => this.mobileDiagramExpanded.has(id));
  // On a phone the schematic reads as connected rows, folded or not: each device keeps a full-width
  // line with its name at its natural size instead of a narrow column of small labels.
  const rows = mobileBranches && (!this.config.orientation || this.config.orientation==="auto");
  if (rows) layout = layoutMobileRows(nodes, available);
  const {positions, width, height, clusters} = layout;
  // Packed Wi-Fi clients are one-line chips almost as wide as a depth step.
  const chipWidth = Math.max(0, layout.row - 16);
  this.diagramSurface.style.setProperty("--diagram-chip-width", `${chipWidth}px`);
  this.diagramSurface.style.setProperty("--diagram-node-width", `${compactWidth - 12}px`);
  const orientation = rows ? "rows" : horizontal ? "horizontal" : "vertical";
  if (this.diagramSurface.dataset.orientation !== orientation) {
    this.diagramSurface.dataset.orientation = orientation;
    console.debug("[ha_network_center] Diagram orientation", orientation);
  }
  this.diagramSurface.style.width = `${width}px`;
  this.diagramSurface.style.height = `${height}px`;

  const queryChanged = query !== this.diagramQuery;
  this.diagramQuery = query;
  const labels = this.diagramLabels.value;
  const key = JSON.stringify([this.locale.language, query, this.statusFilter.value, this.linkFilter.value,
    grouped, [...grouping?.packed ?? []], [...groupInfo.values()].map(info => [info.silent, info.members.length]),
    this.selection, upstream?.node_id, snapshot.observer_node_id, this.showObserverPath, labels, mobileBranches, orientation, rows ? available : 0, compactWidth, Math.round(spread?.row ?? 0), Math.round(spread?.column ?? 0), [...branches.descendants], nodes.map((node) => [
    node.node_id, node.parent_id, node.network_router_id, node.observed_wifi_parent_id, node.wifi_band_ghz, node.estimated_wifi_parent_id, node.estimated_wifi_source, node.last_wifi_parent_id, node.name, node.link, node.speed_mbps, this.config.show_link_speed, node.wifi_issues, node.effective_status, node.ip, node.family, node.is_root, node.node_type, node.icon, (node.traffic_mbps ?? 0) > 0,
  ])]);
  const anchor = this.selection ?? nodes.find(node => node.is_root)?.node_id ?? nodes[0]?.node_id;
  const positionFrame = (): number => {
    const fit = folded && this.diagramContentWidth > available ? available / this.diagramContentWidth : 1;
    // Fitted: the whole drawing in the stage, enlarged beyond its natural size only where the
    // panel gives its schematic the room.
    // Fitting never shrinks the labels below a readable size: a drawing still larger
    // than the stage at that floor scrolls instead.
    const widthFit = available / Math.max(1, this.diagramContentWidth);
    const whole = Math.max(diagramMinimumScale, Math.min(spread?.scale ?? 1, widthFit));
    const scale = rows ? fit * this.zoom : this.diagramFit ? whole : this.zoom;
    this.diagramScaleNow = scale;
    this.diagramRows = rows;
    this.showDiagramScale(rows ? this.zoom : scale);
    this.diagramSurface.style.transform = `scale(${scale})`;
    this.diagramFrame.style.width = `${this.diagramContentWidth * scale}px`;
    this.diagramFrame.style.height = `${height * scale}px`;
    // The margin left above the drawing, read once the drawing has its size: a smaller one is centred by it.
    const reserved = parseFloat(getComputedStyle(this.diagramFrame).marginTop) || 0;
    const room = Math.max(0, stageHeight() - reserved);
    const covered = this.stageCover();
    openStageRoom(this.diagramViewport, this.diagramFrame, covered);
    requestAnimationFrame(() => this.diagramEdges?.());
    const focusKey = JSON.stringify([rows ? "rows" : anchor, available, horizontal, scale]);
    const fitsWhole = this.diagramContentWidth * scale <= available + 1 && height * scale <= room + 1;
    const selected = covered && this.selection
      ? this.diagramSurface.querySelector<HTMLElement>(`[data-diagram-node="${CSS.escape(this.selection)}"]`) : null;
    if (covered) {
      // The record stands over the drawing: it slides just enough for the equipment to stay in sight.
      const still = matchMedia("(prefers-reduced-motion: reduce)").matches || this.hasAttribute("data-no-animation");
      if (selected && focusKey !== this.diagramFocusKey) slideIntoSight(this.diagramViewport, selected, covered, still);
    } else if (this.diagramFit && !rows && fitsWhole) {
      // The whole drawing is in view: nothing to scroll to.
      this.diagramViewport.scrollTo(0, 0);
    } else if (available && focusKey !== this.diagramFocusKey) {
      // A zoomed drawing, or one still too large at the readable floor, opens on its anchor.
      const point = positions.get(anchor);
      // A left-to-right drawing grows both ways from its root: without a selection it
      // opens centred vertically, so the top and bottom branches lose the same amount,
      // as far as the root chain stays in view with room below it (96 px).
      const viewport = this.diagramViewport;
      const centred = (viewport.scrollHeight - viewport.clientHeight) / 2;
      // Drawing coordinates start below any margin kept above the drawing: scroll
      // positions add it, or a device just under the top edge would be taken as whole.
      const rootRow = point ? (point.y + 21) * scale + reserved : 0;
      let top = horizontal && !this.selection ? Math.min(Math.max(centred, rootRow - viewport.clientHeight + 96), Math.max(0, rootRow - 96))
        : rootRow - (this.selection ? viewport.clientHeight / 2 : 78);
      const left = point ? point.x * scale - (horizontal && !this.selection ? 72 : available / 2) : 0;
      // Without a selection, a left-to-right drawing opens where the most devices are whole
      // in view (an icon is 42 px tall, its name below it: 96 px a device), with the root chain
      // still visible, rather than on the long buses between branches; a tie keeps the centred
      // position. No device is then cut by the top edge.
      if (horizontal && !this.selection && point) {
        const edge = (y: number) => y * scale + reserved;
        // Infrastructure and other drawn devices count; the chips of packed Wi-Fi clients do not,
        // or a group of clients would outweigh the branch above it.
        const chips = new Set([...clusters.values()].flat());
        const devices = [...positions].filter(([id, item]) => !chips.has(id) && item.x * scale >= left
          && (item.x + 64) * scale <= left + viewport.clientWidth).map(([, item]) => item);
        const whole = (from: number) => devices.filter(item => edge(item.y - 4) >= from && edge(item.y + 84) <= from + viewport.clientHeight).length;
        const rootVisible = (from: number) => rootRow >= from + 48 && rootRow <= from + viewport.clientHeight - 48;
        const cut = (from: number) => devices.some(item => edge(item.y - 4) < from && edge(item.y + 84) > from);
        let best = top, most = rootVisible(top) && !cut(top) ? whole(top) : -1;
        // Candidate tops: just above each device, or just below it, so that a device would
        // otherwise be cut by the top edge either shows whole or leaves the view.
        for (const from of devices.flatMap(item => [Math.max(0, edge(item.y - 12)), edge(item.y + 88)])) {
          if (!rootVisible(from) || cut(from)) continue;
          const count = whole(from);
          if (count > most || (count === most && Math.abs(from - top) < Math.abs(best - top))) [best, most] = [from, count];
        }
        top = best;
      }
      if (point) viewport.scrollTo(left, top);
    }
    this.diagramFocusKey = focusKey;
    return scale;
  };
  this.diagramReposition = positionFrame;
  if (key === this.diagramKey) {
    positionFrame();
    return;
  }
  this.diagramKey = key;
  const focused = (this.shadowRoot?.activeElement as HTMLElement | null)?.dataset.diagramNode;
  let restoreFocus: HTMLButtonElement | undefined;
  const fragment = document.createDocumentFragment();
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("aria-hidden", "true");
  svg.classList.add("diagram-wires");
  fragment.append(svg);
  const groups = new Map<string, TopologyNode[]>();
  for (const node of nodes) {
    if (!node.parent_id || !positions.has(node.parent_id)) continue;
    const group = groups.get(node.parent_id) ?? [];
    group.push(node);
    groups.set(node.parent_id, group);
  }
  // Work in depth/breadth coordinates so the same routed joints fit both orientations.
  const xy = (depth: number, breadth: number) => horizontal ? `${depth} ${breadth}` : `${breadth} ${depth}`;
  // A stretch of wire may serve several devices: it keeps the fastest declared Ethernet
  // speed and the liveliest state among the wired devices it leads to.
  type WireState = {medium: string; highlighted: boolean; active: boolean; wired: boolean; speed: number; health: string};
  const include = (state: WireState, node: TopologyNode): WireState => {
    const medium = node.mapAssociation === "network" ? "unknown" : node.link ?? "unknown";
    const wired = medium === "wired";
    return {medium: !state.medium || state.medium === medium ? medium : "mixed",
      highlighted: state.highlighted || !!path?.has(node.node_id),
      active: state.active || (node.traffic_mbps ?? 0) > 0,
      wired: state.wired || wired,
      speed: wired ? Math.max(state.speed, node.speed_mbps ?? 0) : state.speed,
      health: wired ? livelierWireHealth(state.health, wireHealth(node)) : state.health};
  };
  const empty: WireState = {medium:"", highlighted:false, active:false, wired:false, speed:0, health:""};
  const wire = (d: string, state: WireState) => {
    const edge = document.createElementNS("http://www.w3.org/2000/svg", "path");
    edge.setAttribute("d", d);
    edge.setAttribute("class", "diagram-edge");
    edge.setAttribute("data-medium", state.medium);
    if (state.highlighted) edge.classList.add("path-active");
    if (state.active) edge.setAttribute("data-traffic", "active");
    svg.append(edge);
    if (!state.wired) return;
    edge.dataset.wireHealth = state.health;
    edge.dataset.speed = wireSpeedClass(state.speed);
    // A living wired link carries a glow from parent to child; measured traffic has its
    // own animation and replaces it.
    if (!wireIsAlive(state.health) || state.active) return;
    const glow = document.createElementNS("http://www.w3.org/2000/svg", "path");
    glow.setAttribute("d", d);
    glow.setAttribute("class", "wire-glow");
    glow.dataset.wireHealth = state.health;
    glow.dataset.speed = edge.dataset.speed;
    svg.append(glow);
  };
  // Packed Wi-Fi clients sit in one framed block reached by a single wire.
  const clusterFrames = new Map<string, {left: number; top: number; right: number; bottom: number; members: TopologyNode[]}>();
  for (const [parentId, memberIds] of clusters) {
    const members = nodes.filter(node => memberIds.includes(node.node_id) && positions.has(node.node_id));
    if (!members.length) continue;
    const points = members.map(node => positions.get(node.node_id)!);
    // Chips are centred on their wire row (y + 21) and are 32 px tall.
    const frame = {
      left: Math.min(...points.map(p => p.x)) - chipWidth / 2 - 8,
      right: Math.max(...points.map(p => p.x)) + chipWidth / 2 + 8,
      top: Math.min(...points.map(p => p.y)) - 3,
      bottom: Math.max(...points.map(p => p.y)) + 45,
      members,
    };
    clusterFrames.set(parentId, frame);
    const box = document.createElementNS(svg.namespaceURI!, "rect");
    box.setAttribute("class", "diagram-cluster");
    box.setAttribute("x", String(frame.left));
    box.setAttribute("y", String(frame.top));
    box.setAttribute("width", String(frame.right - frame.left));
    box.setAttribute("height", String(frame.bottom - frame.top));
    box.setAttribute("rx", "16");
    box.setAttribute("data-medium", members.reduce(include, empty).medium);
    svg.append(box);
  }
  const chips = new Set([...clusterFrames.values()].flatMap(frame => frame.members.map(node => node.node_id)));
  for (const [id, groupChildren] of groups) {
    const parent = positions.get(id)!;
    const frame = clusterFrames.get(id);
    const packed = new Set(frame?.members.map(node => node.node_id));
    const children = groupChildren.filter(node => !packed.has(node.node_id));
    if (rows) {
      for (const child of children) {
        const end = positions.get(child.node_id)!;
        const rail = parent.x + 5;
        const y = end.y + 25;
        // The same rounded junction as the wide drawing, as far as the indentation allows.
        const radius = Math.max(4, Math.min(12, (end.x + 14 - rail) / 2, (y - parent.y - 39) / 2));
        wire(`M ${rail} ${parent.y + 39} V ${y - radius} Q ${rail} ${y} ${rail + radius} ${y} H ${end.x + 14}`, include(empty, child));
      }
      continue;
    }
    // Each target is a child, or the frame of packed clients entered at its first row.
    const targets = children.map(node => {
      const point = positions.get(node.node_id)!;
      return {nodes:[node], to: horizontal ? point.x - 21 : point.y, end: horizontal ? point.y + 21 : point.x};
    });
    if (frame) {
      const first = positions.get(frame.members[0].node_id)!;
      targets.push({nodes:frame.members, to: frame.left, end: first.y + 21});
    }
    if (!targets.length) continue;
    const from = horizontal ? parent.x + 21 : parent.y + 42;
    const center = horizontal ? parent.y + 21 : parent.x;
    const nearest = Math.min(...targets.map(target => target.to));
    const mid = horizontal ? (from + nearest) / 2 : nearest - 16;
    const radius = Math.min(14, (nearest - mid) / 2, ...targets.filter(t => t.end !== center).map(t => Math.abs(t.end-center)/2));
    const state = (target: typeof targets[number], initial: WireState) => target.nodes.reduce(include, initial);
    wire(`M ${xy(from, center)} L ${xy(mid-radius, center)}`, targets.reduce((current, target) => state(target, current), empty));
    for (const direction of [-1, 1]) {
      const ordered = targets.filter(target => Math.sign(target.end-center) === direction)
        .sort((a, b) => direction*(a.end-b.end));
      if (!ordered.length) continue;
      const near = center + direction*radius;
      let combined = empty;
      for (let i = ordered.length - 1; i >= 0; i--) {
        combined = state(ordered[i], combined);
        const start = i ? ordered[i-1].end-direction*radius : near;
        const end = ordered[i].end-direction*radius;
        if (start !== end) wire(`M ${xy(mid, start)} L ${xy(mid, end)}`, combined);
      }
      wire(`M ${xy(mid-radius, center)} Q ${xy(mid, center)} ${xy(mid, near)}`, combined);
    }
    for (const target of targets) {
      const dir = Math.sign(target.end-center);
      const start = dir ? `M ${xy(mid, target.end-dir*radius)} Q ${xy(mid, target.end)} ${xy(mid+radius, target.end)}`
        : `M ${xy(mid-radius, center)}`;
      wire(`${start} L ${xy(target.to, target.end)}`, state(target, empty));
    }
  }
  let firstMatch: DiagramPosition | undefined;
  if (rows) nodes.sort((a,b) => positions.get(a.node_id)!.y - positions.get(b.node_id)!.y);
  for (const node of nodes) {
    const point = positions.get(node.node_id);
    if (!point) continue;
    const info = groupInfo.get(node.node_id);
    if (info) {
      // The handle of a group of end devices: its count, how many do not answer, and
      // whether it is unfolded. It starts where the wire of a device would end.
      const open = grouping!.packed.has(node.node_id);
      const handle = document.createElement("button");
      handle.type = "button";
      handle.className = "diagram-node diagram-group";
      handle.dataset.diagramNode = node.node_id;
      handle.dataset.medium = info.group.medium;
      handle.toggleAttribute("data-attention", info.silent > 0);
      handle.style.left = `${point.x - 21}px`;
      handle.style.top = `${point.y + 1}px`;
      handle.setAttribute("aria-expanded", String(open));
      const parentName = drawnDevices.find(item => item.node_id === info.group.parent)?.name ?? "";
      const silentText = info.silent ? this.plural(pluralForms(this.messages, "group_offline"), info.silent) : "";
      handle.setAttribute("aria-label", [this.format(open ? this.messages.group_collapse : this.messages.group_expand,
        {group: info.label, name: parentName}), silentText].filter(Boolean).join(" · "));
      handle.title = [info.label, silentText].filter(Boolean).join(" · ");
      const count = document.createElement("strong");
      // Unfolded, the packed devices stand beside the handle: it keeps the count alone.
      count.textContent = open ? info.members.length.toLocaleString(this.locale.language) : info.label;
      handle.append(equipmentIcon("device", info.group.medium === "wifi" ? "mdi:wifi" : "mdi:ethernet-cable"), count);
      if (info.silent && !open) {
        const down = document.createElement("small");
        down.textContent = silentText;
        handle.append(down);
      }
      const turn = equipmentIcon("device", open ? "mdi:minus" : "mdi:chevron-right");
      turn.classList.add("diagram-group-turn");
      handle.append(turn);
      handle.onclick = () => {
        const before = handle.getBoundingClientRect();
        if (open) {
          // Folding one group after "unfold all" keeps the others unfolded.
          if (this.diagramUnfoldAll) for (const id of foldable) this.diagramUnfolded.add(id);
          this.diagramUnfoldAll = false;
          this.diagramUnfolded.delete(node.node_id);
          // A group unfolded around the selection folds once the selection leaves it.
          if (this.selection && info.group.members.includes(this.selection)) this.clearDetails();
        } else this.diagramUnfolded.add(node.node_id);
        console.debug("[ha_network_center] Diagram group unfolded: %s, devices=%d", !open, info.members.length);
        this.render();
        const next = this.diagramSurface.querySelector<HTMLButtonElement>(`[data-diagram-node="${CSS.escape(node.node_id)}"]`);
        if (next) {
          // The handle stays under the pointer while the drawing grows or shrinks around it.
          const after = next.getBoundingClientRect();
          this.diagramViewport.scrollBy(after.left - before.left, after.top - before.top);
          next.focus({preventScroll: true});
        }
      };
      if (node.node_id === focused) restoreFocus = handle;
      fragment.append(handle);
      continue;
    }
    const button = document.createElement("button");
    button.type = "button";
    button.className = chips.has(node.node_id) ? "diagram-node diagram-chip" : "diagram-node";
    button.dataset.liveNode = button.dataset.diagramNode = node.node_id;
    button.dataset.name = node.name;
    // A chip shortens long names: the pointer tooltip shows the whole name.
    if (chips.has(node.node_id)) button.title = node.name;
    button.classList.toggle("filter-context", matching !== null && !matching.has(node.node_id));
    button.dataset.state = node.effective_status;
    if (this.selection && nodes.find(n=>n.node_id===this.selection)?.parent_id === node.node_id) button.classList.add("parent-highlight");
    button.dataset.kind = node.node_type ?? "device";
    button.style.left = `${point.x}px`;
    button.style.top = `${point.y}px`;
    button.setAttribute("aria-pressed", String(this.selection === node.node_id));
    const title = document.createElement("strong");
    const marker = document.createElement("span");
    marker.className = "diagram-kind";
    marker.setAttribute("aria-hidden", "true");
    const icon = equipmentIcon(node.node_type, node.icon);
    const dot = document.createElement("span");
    dot.className = "diagram-dot";
    marker.append(icon, dot);
    const bandDescription = this.appendBand(marker, node);
    title.textContent = labels === "ip" ? node.ip ?? node.name : node.name;
    const status = document.createElement("small");
    const statusLabels: Record<string, string> = node.node_id === "wan" ? this.messages.wan_status : statuses;
    const statusWord = statusLabels[node.effective_status] ?? this.messages.unknown;
    // Online is the norm: its word is shown only when every status label is asked for.
    const quiet = node.effective_status === "online" && node.node_id !== "wan" && !this.hasAttribute("data-all-status-labels");
    status.textContent = quiet ? "" : statusWord;
    let annotation = "";
    if (node.node_id === "wan") annotation = this.accessLabel(snapshot.wan?.access) ?? "";
    else if (snapshot.observer_node_id === node.node_id) annotation = this.messages.observer;
    else if (node.link !== "wired" && node.observed_wifi_parent_id) annotation = this.messages.wifi_observed;
    else if (node.mapAssociation === "estimated") {
      annotation = estimatedLabel(this.messages, node);
      button.title = annotation;
    }
    else if (node.mapAssociation === "last_known") annotation = this.messages.wifi_last_known;
    else if (node.mapAssociation === "network") annotation = node.link === "wired" ? this.messages.link_options.wired : this.messages.network_only;
    else if (!node.parent_id && node.is_root === false) annotation = this.messages.unattached;
    button.dataset.bandDescription = bandDescription;
    button.dataset.statusSuffix = annotation ? " · " + annotation : "";
    if (annotation) status.textContent = status.textContent ? `${status.textContent} · ${annotation}` : annotation;
    button.setAttribute("aria-label", [node.name, statusWord, annotation, bandDescription].filter(Boolean).join(" · "));
    if (labels === "hidden") {
      button.classList.add("labels-hidden");
      button.append(marker);
    } else {
      button.append(marker, title);
      if (status.textContent) button.append(status);
    }
    if (query && matching?.has(node.node_id)) {
      button.classList.add("search-match");
      firstMatch ??= point;
    }
    if (rows) {
      const badge = marker.querySelector(".radio-band");
      if (badge) button.append(badge);
      button.classList.toggle("has-branch", branches.descendants.has(node.node_id));
    }
    if (node.node_id === upstream?.node_id) {
      button.classList.add("diagram-parent","parent-highlight");
      title.textContent = this.messages.nav_parent + " · " + node.name;
      button.setAttribute("aria-label",title.textContent);
      // Like any device, the upstream bubble selects its device; being outside the
      // drawn branch, selecting it widens the diagram to include it.
      button.onclick = () => {
        this.diagramRoot = node.node_id;
        this.diagramBranch = undefined;
        this.mobileDiagramExpanded.add(node.node_id);
        this.diagramCollapsed.delete(node.node_id);
        this.diagramFocusKey = "";
        console.debug("[ha_network_center] Diagram widened upstream");
        void this.selectNode(node.node_id);
      };
    } else button.addEventListener("click", () => void this.selectNode(node.node_id));
    if (node.node_id === focused) restoreFocus = button;
    fragment.append(button);
    const count = branches.descendants.get(node.node_id) ?? 0;
    if (count && !matching && (mobileBranches || node.node_type === "switch")) {
      const toggle = document.createElement("button");
      const closed = mobileBranches ? !this.mobileDiagramExpanded.has(node.node_id) : this.diagramCollapsed.has(node.node_id);
      toggle.className = "diagram-toggle";
      toggle.type = "button";
      toggle.dataset.branch = node.node_id;
      if (rows) toggle.style.right = "4px";
      else toggle.style.left = `${point.x + 24}px`;
      toggle.style.top = `${point.y + (rows ? 6 : 18)}px`;
      toggle.textContent = closed ? `+${count.toLocaleString(this.locale.language)}` : "−";
      toggle.setAttribute("aria-expanded", String(!closed));
      toggle.setAttribute("aria-label", this.format(closed ? this.messages.expand_device : this.messages.collapse_device,
        {name: node.name}) + ` (${count.toLocaleString(this.locale.language)})`);
      toggle.onclick = () => {
        const before = toggle.getBoundingClientRect();
        this.diagramBranch = closed ? node.node_id : node.parent_id ?? undefined;
        if (mobileBranches) {
          if (closed) this.mobileDiagramExpanded.add(node.node_id);
          else this.mobileDiagramExpanded.delete(node.node_id);
        } else if (closed) this.diagramCollapsed.delete(node.node_id);
        else this.diagramCollapsed.add(node.node_id);
        console.debug("[ha_network_center] Diagram branch expanded", closed);
        this.render();
        this.diagramSurface.querySelector(`[data-diagram-node="${CSS.escape(node.node_id)}"]`)?.classList.add("nav-enter");
        const next = this.diagramSurface.querySelector<HTMLButtonElement>(`[data-branch="${CSS.escape(node.node_id)}"]`);
        if (next && mobileBranches) {
          const after = next.getBoundingClientRect();
          this.diagramViewport.scrollBy(after.left - before.left, after.top - before.top);
        }
        next?.focus({preventScroll:true});
      };
      fragment.append(toggle);
    }
  }
  this.diagramSurface.replaceChildren(fragment);
  // The legend covers every drawn device, those of folded groups included.
  this.renderDiagramLegend(drawnDevices);
  // Badges can extend beyond the last column, depending on language and theme.
  // The frame of a packed block extends 8 px beyond its last chips.
  this.diagramContentWidth = this.diagramSurface.scrollWidth + (rows ? 0 : clusterFrames.size ? 12 : 4);
  const scale = positionFrame();
  if (restoreFocus) restoreFocus.focus({ preventScroll: true });
  if (queryChanged && firstMatch) {
    this.diagramViewport.scrollTo(
      firstMatch.x * scale - this.diagramViewport.clientWidth / 2,
      firstMatch.y * scale - 16,
    );
  }
}
