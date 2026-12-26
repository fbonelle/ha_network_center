// Constellation view of the network. Every equipment with attached devices is a hub; its
// devices constellation it, wired ones on the inner ring and Wi-Fi ones on the outer ring.
// Hubs follow the physical tree from left to right, or from top to bottom on
// narrow cards. Healthy devices beyond a ring's capacity fold into a "+N" bubble;
// devices that need attention always stay visible. Wi-Fi clients seen only on a
// router's network constellation a dashed "access point to confirm" hub. When the host adds
// the Internet node ("wan") above the gateway, it is drawn as the first hub.
type ConstellationMedium = "wired" | "wifi" | "unknown";
// A ring's slots start at the top and turn clockwise; `turn` rotates them, in radians.
type ConstellationRing = {footprint:number; radius: number; medium: ConstellationMedium; members: TopologyNode[]; folded: number; turn?: number};
type ConstellationHub = {
  id: string; node?: TopologyNode; ghost?: boolean; parent?: string; children: ConstellationHub[];
  rings: ConstellationRing[]; radius: number; extent: number; depth: number; along: number; across: number;
};

const constellationHubRadius = 24;
const constellationRootRadius = 30;
const constellationLeafRadius = 14;
const constellationLeafSpacing = 38;
const constellationRingGap = 34;
const constellationHubGap = 40;
const constellationPadding = 24;
const constellationNarrowWidth = 600;
// Largest ring radius, in layout pixels, when every device name is shown.
const constellationCaptionRingCap = 220;
const constellationZoomSteps = [0.35, 0.5, 0.65, 0.8, 1, 1.25, 1.5, 2];
// Smallest scale the Fit control applies: names stay readable, about 8 px at least.
const constellationFitFloor = 0.7;

// Health shown by the constellation, with a distinct "pending" state while a failure is
// still inside its grace period.
function constellationState(node: TopologyNode) {
  const status = node.effective_status ?? "unknown";
  return node.reason === "pending" && (status === "online" || status === "unknown") ? "pending" : status;
}

function constellationFlowDuration(node: TopologyNode) {
  const rate = Math.max(node.traffic_mbps ?? 0, 0.1);
  return Math.min(3, Math.max(0.6, 3 - Math.log10(rate) * 0.6)).toFixed(2) + "s";
}

/**
 * Where a drawing puts what goes with it when the page keeps a place for it outside the stage:
 * its controls, what asks for an answer, and the path to the selection.
 */
interface DrawingPlaces { tools: HTMLElement; notice: HTMLElement; path?: HTMLElement }

class NetworkMap {
  private editing = false;
  private hub: string | null = null;
  private scope = "";
  private expanded = new Set<string>();
  // How far the reader moved each hub, with its rings, from the place the layout gives it.
  private readonly moves = new Map<string,{along:number; across:number}>();
  // The room added before the first hub for those moved that way, as last drawn.
  private margin = {along:0, across:0};
  // The stage the drawing takes the shape of, as measured last (no height where it has none of its own).
  private stage = {width:0, height:0};
  // A drawing made again at once because its stage was not the one it had been laid out for.
  private reshaping = false;
  // The control that had the focus before the last drawing, which gives it back.
  private focused?: string;
  // Its place in the page changed since: the next drawing gives the focus back all the same.
  private moved = false;
  // A hub is under the finger: nothing is drawn again until it is let go.
  private carrying = false;
  private zoom: number | null = null;
  // The card's selection: highlighted, and brought into view when it changes.
  selected?: string;
  private centred?: string;
  // The view still shows its opening: the reader has not moved it yet.
  private opening = false;
  // The last drawing went on beyond its stage: the next one starts by saying so, since the words
  // that say it take room from the stage, and a drawing that first left them out would be made
  // again for the stage they leave, without end.
  private partial = false;
  // Where the drawing is sliding to: a drawing made again meanwhile goes on from there.
  private heading?: {left: number; top: number};
  // The size and the scroll of the frame, and the scale of the drawing, as the reader last saw
  // them: a frame that changes size moves its scroll by itself before anything is drawn again.
  private seen = {width:0, height:0, left:0, top:0, scale:1};
  private sizing?: ResizeObserver;
  private drawnWidth = 0;
  private parentVisibility?: IntersectionObserver;

  /** The equipment nearest to the middle of what the reader last saw of a drawing, and how far from that middle it stood. */
  private inTheMiddle(view: HTMLElement) {
    const {width, height, left, top, scale} = this.seen;
    const x = (left + width / 2) / scale, y = (top + height / 2) / scale;
    const away = (node: HTMLElement) => Math.hypot(parseFloat(node.style.left) - x, parseFloat(node.style.top) - y);
    const nearest = [...view.querySelectorAll<HTMLElement>(".constellation-node[data-map-key]")]
      .reduce<HTMLElement | undefined>((best, node) => !best || away(node) < away(best) ? node : best, undefined);
    return nearest && {key:nearest.dataset.mapKey!, x:(parseFloat(nearest.style.left) - x) * scale, y:(parseFloat(nearest.style.top) - y) * scale};
  }

  /** The controls of the constellation are about to change place: the one that has the focus keeps it. */
  keepFocus(key: string) {
    this.focused = key;
    this.moved = true;
  }

  disconnect() {
    this.carrying = false;
    this.parentVisibility?.disconnect();
    this.sizing?.disconnect();
    this.sizing = undefined;
  }

  static refreshTraffic(host: HTMLElement, node: TopologyNode) {
    const id = CSS.escape(node.node_id);
    const active = (node.traffic_mbps ?? 0) > 0;
    host.querySelector(`.constellation-leaf[data-map-key="${id}"]`)?.toggleAttribute("data-active-link",active);
    const wire = host.querySelector(`[data-link-node="${id}"]`);
    wire?.classList.toggle("active-link",active);
    const flow = wire?.nextElementSibling;
    if (flow instanceof SVGElement && flow.classList.contains("constellation-flow"))
      flow.style.animationDuration = constellationFlowDuration(node);
  }

  draw(host: HTMLElement, nodes: TopologyNode[], width: number, scope: string,
       config: CardOptions, badge: (host:HTMLElement,node:TopologyNode)=>string, locale: ReturnType<typeof topologyLocale>,
       inspect: (id: string) => void, move: (id:string,target?:string) => void, redraw: () => void,
       attachWaiting?: (ids: string[]) => void, full?: HTMLButtonElement, places?: DrawingPlaces, covered = 0) {
    if (this.carrying) return;
    this.disconnect();
    const m = locale.messages;
    const o = m.constellation;
    const byId = new Map(nodes.map(node => [node.node_id, node]));
    if (scope !== this.scope || (this.hub && !byId.has(this.hub))) {
      this.hub = config.root && byId.has(config.root) ? config.root : null;
      this.expanded.clear();
      this.moves.clear();
      this.zoom = null;
      this.scope = scope;
    }
    if (!config.editable) this.editing = false;
    const children = topologyChildren(nodes);
    const order = topologyOrder(children,locale.language,config.sort_by);
    // Selecting a device outside the drawn branch widens the constellation to include it.
    const inScope = (id: string) => {
      if (!this.hub) return true;
      for (let node = byId.get(id); node; node = byId.get(node.parent_id ?? "")) if (node.node_id === this.hub) return true;
      return false;
    };
    const choose = (id: string | null, widen?: string | null) => {
      if (widen !== undefined) {
        this.hub = widen;
        this.expanded.clear();
        this.zoom = null;
        console.debug("[ha_network_center] Constellation widened: focused=%s", widen !== null);
      }
      if (id) inspect(id); else redraw();
      if (widen !== undefined) host.querySelector(".constellation")?.classList.add("nav-enter");
    };
    // The Internet node ("wan") reports the connection state, worded like the Internet header.
    const status = (node: TopologyNode) => (node.node_id === "wan"
      ? m.wan_status[node.effective_status as keyof typeof m.wan_status]
      : m.statuses[node.effective_status as keyof typeof m.statuses]) ?? m.unknown;
    const attention = (node: TopologyNode) => constellationState(node) !== "online";

    // Build the hub tree. A device with attached devices is a hub; Wi-Fi clients
    // known only from a router's network gather around a virtual hub.
    const unconfirmed = (node: TopologyNode) => node.mapAssociation === "network" && node.link === "wifi";
    // Measure the same captions that are drawn, including localized speed and band badges, at the
    // largest size they take: a name that keeps 12 px on the screen grows in the plane as Fit
    // shrinks it, and the rings must clear it down to the smallest scale Fit applies.
    const caption = (node: TopologyNode, leaf: boolean) => {
      const span = document.createElement("span");
      span.className = "constellation-label";
      span.textContent = node.name;
      if (leaf && config.show_badges !== false) badge(span,node);
      return span;
    };
    // Every caption drawn around a hub takes room: all of them with the names shown, otherwise
    // those of the devices that need attention, which always show theirs. Rings are spaced by
    // these footprints, so no caption lands on a hub or on another caption.
    const footprints = new Map<string,number>();
    const captioned = nodes.filter(node => config.show_leaf_names || children.has(node.node_id) || attention(node));
    // The box of each hub's name, below its icon, which the devices of its first ring keep clear of.
    const captionBoxes = new Map<string,{width:number; height:number}>();
    if (captioned.length) {
      const probe = document.createElement("div");
      probe.style.cssText = "position:absolute;visibility:hidden;pointer-events:none";
      probe.style.setProperty("--constellation-scale",String(constellationFitFloor));
      // Each caption hangs from a node like the one it is drawn with, so that the same styles size it.
      const hang = (span: HTMLElement, kind: "hub" | "attention" | "leaf") => {
        const node = document.createElement("div");
        node.className = "constellation-node " + (kind === "hub" ? "constellation-hub" : "constellation-leaf");
        node.toggleAttribute("data-attention",kind === "attention");
        node.append(span);
        probe.append(node);
        return span;
      };
      const measured = captioned.map(node => hang(caption(node,!children.has(node.node_id)),
        children.has(node.node_id) ? "hub" : attention(node) ? "attention" : "leaf"));
      const ghostLabel = document.createElement("span");
      ghostLabel.className = "constellation-label";
      ghostLabel.textContent = o.unconfirmed;
      hang(ghostLabel,"hub");
      host.append(probe);
      captionBoxes.set("?",{width:ghostLabel.offsetWidth,height:ghostLabel.offsetHeight});
      measured.forEach((span,i) => {
        if (children.has(captioned[i].node_id)) captionBoxes.set(captioned[i].node_id,{width:span.offsetWidth,height:span.offsetHeight});
      });
      measured.forEach((span,i) => {
        // The caption is centred horizontally below its icon. Bound both with
        // a circle so adjacent slots, rings and separate hubs can share the rule.
        if (children.has(captioned[i].node_id) && !config.show_leaf_names) return;
        const bottom = (children.has(captioned[i].node_id) ? constellationRootRadius : constellationLeafRadius) + 3 + span.offsetHeight;
        footprints.set(captioned[i].node_id,Math.ceil(Math.hypot(span.offsetWidth / 2,bottom)) + 4);
      });
      probe.remove();
    }
    const ring = (members: TopologyNode[], radius: number, medium: ConstellationMedium, key: string): ConstellationRing => {
      const sorted = [...members].sort((a,b) => Number(attention(b)) - Number(attention(a)) || order(a,b));
      const capacity = (r: number) => Math.max(6, Math.floor(2 * Math.PI * r / constellationLeafSpacing));
      let shown = sorted, folded = 0;
      const limit = config.max_neighbors ? Math.min(capacity(radius), config.max_neighbors) : capacity(radius);
      if (!this.expanded.has(key) && sorted.length > limit) {
        const keep = Math.max(limit - 1, sorted.filter(attention).length);
        if (keep < sorted.length) { shown = sorted.slice(0,keep); folded = sorted.length - keep; }
      }
      let slots = shown.length + (folded ? 1 : 0);
      const footprint = shown.reduce((max,node) => Math.max(max,footprints.get(node.node_id) ?? 0),0);
      let spacingRadius = slots > 1 ? footprint / Math.sin(Math.PI / slots) : 0;
      if (!config.show_leaf_names) {
        // Only the devices that need attention show a caption, below their icon. Give them the
        // slots of the lower half of the ring, where the caption points away from the hub, spread
        // evenly; the ring then grows only to keep two captions apart, never to clear the hub.
        const named = shown.filter(node => footprints.has(node.node_id));
        const quiet = shown.filter(node => !footprints.has(node.node_id));
        const count = shown.length;
        // One or two devices: turn the ring so that a single caption hangs from the bottom slot,
        // and two captions from the side slots, both away from the hub.
        const turn = count < 3 && named.length ? (named.length > 1 ? Math.PI / 2 : Math.PI) : 0;
        const lower = [...Array(count).keys()].filter(slot => count < 3 ? slot === 0 || named.length > 1 : Math.sin(-Math.PI / 2 + slot * 2 * Math.PI / count) > 0.01);
        const pool = named.length <= lower.length ? lower : [...Array(count).keys()];
        const targets = new Set(named.map((_,i) => pool[Math.min(pool.length - 1, Math.round((i + 0.5) * pool.length / named.length - 0.5))]));
        const order = [...named];
        shown = [...Array(count).keys()].map(slot => (targets.has(slot) && order.length ? order.shift() : quiet.shift() ?? order.shift()) as TopologyNode);
        const separation = named.length > 1 ? (pool === lower ? Math.PI : 2 * Math.PI) / named.length : 0;
        spacingRadius = count < 3 && named.length > 1 ? footprint + radius - constellationRingGap
          : separation ? footprint / Math.sin(Math.min(Math.PI / 2, separation / 2)) : 0;
        return {radius:Math.max(radius, spacingRadius, slots * constellationLeafSpacing / (2 * Math.PI)), medium, members:shown, folded, footprint, turn};
      }
      // With every name shown, a ring would grow until its captions stop touching.
      // Cap its size instead and fold the healthy devices that no longer fit.
      const largest = Math.max(radius + footprint, constellationCaptionRingCap);
      if (config.show_leaf_names && footprint && !this.expanded.has(key) && spacingRadius > largest) {
        const fit = Math.max(2, Math.floor(Math.PI / Math.asin(Math.min(1, footprint / largest))));
        const keep = Math.max(fit - 1, sorted.filter(attention).length);
        if (keep < shown.length) {
          shown = sorted.slice(0,keep);
          folded = sorted.length - keep;
          slots = shown.length + 1;
          spacingRadius = Math.min(spacingRadius, footprint / Math.sin(Math.PI / slots));
        }
      }
      return {radius:Math.max(radius + footprint, spacingRadius, slots * constellationLeafSpacing / (2 * Math.PI)), medium, members:shown, folded, footprint};
    };
    const build = (node: TopologyNode | undefined, id: string, depth: number, ghost = false, members?: TopologyNode[]): ConstellationHub => {
      const attached = members ?? [...children.get(id) ?? []];
      const hubs = attached.filter(child => children.has(child.node_id)).sort(order);
      const leaves = attached.filter(child => !children.has(child.node_id));
      const waiting = ghost ? [] : leaves.filter(unconfirmed);
      const ringLeaves = leaves.filter(leaf => !waiting.includes(leaf));
      const radius = depth === 0 && !ghost ? constellationRootRadius : constellationHubRadius;
      const rings: ConstellationRing[] = [];
      let reach = Math.max(radius,footprints.get(id) ?? 0);
      for (const medium of ["wired","wifi","unknown"] as const) {
        const members = ringLeaves.filter(leaf => (leaf.link === "wired" || leaf.link === "wifi" ? leaf.link : "unknown") === medium);
        if (!members.length) continue;
        const next = ring(members,reach + constellationRingGap,medium,id + ":" + medium);
        // The hub's own name sits below it: widen its first ring until no device covers that name.
        const box = rings.length ? undefined : captionBoxes.get(ghost ? "?" : id);
        if (box) {
          const slots = next.members.length + (next.folded ? 1 : 0), top = radius + 3, bottom = top + box.height;
          const clear = (r: number) => [...Array(slots).keys()].every(slot => {
            const angle = -Math.PI / 2 + (next.turn ?? 0) + slot * 2 * Math.PI / slots, x = r * Math.cos(angle), y = r * Math.sin(angle);
            return Math.hypot(Math.max(Math.abs(x) - box.width / 2, 0), Math.max(top - y, y - bottom, 0)) > constellationLeafRadius + 4;
          });
          while (!clear(next.radius) && next.radius < constellationCaptionRingCap) next.radius += 2;
        }
        rings.push(next);
        reach = next.radius + next.footprint;
      }
      const hub: ConstellationHub = {id, node, ghost, children:[], rings, radius,
        extent:reach + (rings.length ? constellationLeafRadius + 6 : 22), depth, along:0, across:0};
      hub.children = hubs.map(child => ({...build(child, child.node_id, depth + 1), parent:id}));
      if (waiting.length) hub.children.push({...build(undefined, "?" + id, depth + 1, true, waiting), parent:id});
      return hub;
    };
    const focus = this.hub ? byId.get(this.hub) : undefined;
    const tops = focus ? [focus] : [...children.get(null) ?? []].sort(order);
    const parent = focus ? byId.get(focus.parent_id ?? "") : undefined;
    let forest = tops.map(node => build(node, node.node_id, parent ? 1 : 0));
    if (parent) {
      forest[0].parent = parent.node_id;
      forest = [{id:parent.node_id, node:parent, children:forest, rings:[], radius:constellationHubRadius,
        extent:Math.max(64,footprints.get(parent.node_id) ?? 0), depth:0, along:0, across:0}];
    }
    const all: ConstellationHub[] = [];
    const walk = (hub: ConstellationHub) => { all.push(hub); hub.children.forEach(walk); };
    forest.forEach(walk);

    // Lay hubs out by depth: one band per level along the main axis, subtrees
    // stacked across it. Bands never overlap, so neither do hubs and their rings.
    const deepest = Math.max(...all.map(hub => hub.depth));
    const band = Array.from({length:deepest + 1}, (_,depth) =>
      Math.max(...all.filter(hub => hub.depth === depth).map(hub => hub.extent)));
    const bandStart: number[] = [];
    band.forEach((_,depth) => { bandStart[depth] = depth ? bandStart[depth - 1] + band[depth - 1] * 2 + constellationHubGap : constellationPadding; });
    const shift = (hub: ConstellationHub, delta: number) => { hub.across += delta; hub.children.forEach(child => shift(child, delta)); };
    const place = (hub: ConstellationHub, start: number): number => {
      hub.along = bandStart[hub.depth] + band[hub.depth];
      if (!hub.children.length) { hub.across = start + hub.extent; return start + hub.extent * 2; }
      let cursor = start;
      for (const child of hub.children) cursor = place(child, cursor) + constellationHubGap / 2;
      cursor -= constellationHubGap / 2;
      hub.across = (hub.children[0].across + hub.children.at(-1)!.across) / 2;
      if (hub.across - hub.extent < start) {
        const delta = start + hub.extent - hub.across;
        shift(hub, delta);
        cursor += delta;
      }
      return Math.max(cursor, hub.across + hub.extent);
    };
    let cursor = constellationPadding;
    for (const tree of forest) cursor = place(tree, cursor) + constellationHubGap;
    const vertical = width < constellationNarrowWidth;
    let lengthAlong = bandStart[deepest] + band[deepest] * 2 + constellationPadding;
    let lengthAcross = cursor - constellationHubGap + constellationPadding;
    // The drawing takes the shape of its stage: the room left parts the hubs, evenly, while the
    // rings, the icons and the names keep their size. The most it adds is one and a half times its length.
    if (this.stage.width) {
      const {width: wide, height: high} = this.stage, [across, down] = vertical ? [lengthAcross,lengthAlong] : [lengthAlong,lengthAcross];
      const scale = Math.max(constellationFitFloor, Math.min(1.25, wide / across, vertical || !high ? Infinity : high / down));
      const part = (axis: "along" | "across", length: number, room: number) => {
        const free = Math.min(room / scale - length, length * 1.5);
        if (free < 4) return length;
        const places = all.map(hub => hub[axis]), first = Math.min(...places), last = Math.max(...places);
        for (const hub of all) hub[axis] += last > first ? free * (hub[axis] - first) / (last - first) : free / 2;
        return length + free;
      };
      lengthAlong = part("along",lengthAlong,vertical ? high : wide);
      lengthAcross = part("across",lengthAcross,vertical ? wide : high);
    }
    // The hubs the reader moved, with their rings: the drawing grows where one goes beyond it.
    const margin = {along:0, across:0};
    if (this.moves.size) {
      for (const hub of all) {
        const by = this.moves.get(hub.id);
        if (by) { hub.along += by.along; hub.across += by.across; }
      }
      for (const axis of ["along","across"] as const) {
        margin[axis] = Math.max(0, constellationPadding - Math.min(...all.map(hub => hub[axis] - hub.extent)));
        for (const hub of all) hub[axis] += margin[axis];
      }
      lengthAlong = Math.max(lengthAlong + margin.along, ...all.map(hub => hub.along + hub.extent + constellationPadding));
      lengthAcross = Math.max(lengthAcross + margin.across, ...all.map(hub => hub.across + hub.extent + constellationPadding));
    }
    const W = vertical ? lengthAcross : lengthAlong;
    const H = vertical ? lengthAlong : lengthAcross;
    const point = (hub: ConstellationHub) => vertical ? {x:hub.across, y:hub.along} : {x:hub.along, y:hub.across};

    const within = (place?: HTMLElement) => {
      const active = (place?.getRootNode() as ShadowRoot | undefined)?.activeElement;
      return active instanceof HTMLElement && place!.contains(active) ? active.dataset.mapKey : undefined;
    };
    const focusKey = within(host) ?? within(places?.tools) ?? within(places?.notice) ?? (this.reshaping || this.moved ? this.focused : undefined);
    this.moved = false;
    this.focused = focusKey;
    const previousView = host.querySelector<HTMLElement>(".constellation-view");
    const scroll = this.heading ? [this.heading.left, this.heading.top]
      : previousView ? [previousView.scrollLeft, previousView.scrollTop] : [0,0];
    const sliding = !!this.heading;
    this.heading = undefined;
    // Its equipment moves when the drawing turns round, and when it takes the shape of another stage.
    const turning = vertical !== (this.drawnWidth < constellationNarrowWidth);
    const resized = !sliding && !!previousView?.clientWidth && (previousView.clientWidth !== this.seen.width || previousView.clientHeight !== this.seen.height);
    const middle = previousView && this.seen.width && (turning || resized || this.reshaping) ? this.inTheMiddle(previousView) : undefined;

    const toolbar = document.createElement("div");
    toolbar.className = "constellation-tools";
    const tool = (label: string, key: string, run: () => void, aria?: string) => {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = label;
      button.dataset.mapKey = key;
      if (aria) button.setAttribute("aria-label",aria);
      button.onclick = run;
      return button;
    };
    // The upstream bubble behaves like any device: it selects the parent, and the
    // constellation widens by one level to include it.
    const ascend = () => { if (parent) choose(parent.node_id, parent.node_id); };

    // Path to the selection, shared by every view. A step outside the drawn branch
    // widens the constellation to include it.
    const trail = document.createElement("div");
    trail.className = "selection-path";
    trail.setAttribute("role","navigation");
    trail.setAttribute("aria-label",m.selection_path);
    const lineage: TopologyNode[] = [];
    for (let node = byId.get(this.selected ?? this.hub ?? ""); node && !lineage.includes(node); node = byId.get(node.parent_id ?? "")) lineage.unshift(node);
    const step = (text: string, run: () => void, current: boolean, outside: boolean) => {
      const item = tool(text,"path",run);
      item.classList.add("selection-step");
      item.toggleAttribute("data-outside",outside);
      if (outside) item.setAttribute("aria-label",text + " · " + m.outside_view);
      if (current) item.setAttribute("aria-current","page");
      trail.append(item);
    };
    if (this.hub || (children.get(null)?.length ?? 0) > 1) step(m.local_network,() => choose(null, null),!lineage.length,!!this.hub);
    for (const node of lineage) {
      const outside = !inScope(node.node_id);
      step(node.name,() => choose(node.node_id, outside ? node.node_id : undefined),node.node_id === this.selected,outside);
    }
    if (config.editable) {
      // Dragging devices between hubs: named apart from the attachment dialog of the details.
      const edit = tool(this.editing ? o.done : o.edit_layout,"edit",() => { this.editing = !this.editing; redraw(); });
      edit.setAttribute("aria-pressed",String(this.editing));
      toolbar.append(edit);
    }
    if (this.moves.size) toolbar.append(tool(m.graph.physics,"tidy",() => {
      this.moves.clear();
      console.debug("[ha_network_center] Constellation laid out again");
      redraw();
    }));
    const zoom = document.createElement("div");
    zoom.className = "constellation-zoom";
    zoom.setAttribute("role","group");
    zoom.setAttribute("aria-label",o.zoom);

    const view = document.createElement("div");
    view.className = "constellation-view";
    const chart = document.createElement("div");
    chart.className = "constellation";
    chart.toggleAttribute("data-editing",this.editing);
    chart.toggleAttribute("data-leaf-names",config.show_leaf_names === true);
    const plane = document.createElement("div");
    plane.className = "constellation-plane";
    plane.style.width = W + "px";
    plane.style.height = H + "px";
    const svg = document.createElementNS("http://www.w3.org/2000/svg","svg");
    svg.setAttribute("aria-hidden","true");
    svg.setAttribute("viewBox",`0 0 ${W} ${H}`);
    svg.setAttribute("width",String(W));
    svg.setAttribute("height",String(H));
    plane.append(svg);
    chart.append(plane);
    view.append(chart);

    const shape = (name: string, attributes: Record<string,string | number>, className?: string) => {
      const element = document.createElementNS("http://www.w3.org/2000/svg",name);
      for (const [key,value] of Object.entries(attributes)) element.setAttribute(key,String(value));
      if (className) element.setAttribute("class",className);
      svg.append(element);
      return element;
    };
    const speedText = (node: TopologyNode) => {
      if (config.show_link_speed === false || node.link !== "wired" || !node.speed_mbps) return "";
      const giga = node.speed_mbps >= 1000;
      return (giga ? node.speed_mbps / 1000 : node.speed_mbps).toLocaleString(locale.language) + (giga ? " Gbit/s" : " Mbit/s");
    };

    // The line of an uplink, drawn again while a hub is moved.
    const course = (from: {x:number; y:number}, to: {x:number; y:number}) => {
      const middle = vertical ? `C ${from.x} ${(from.y + to.y) / 2} ${to.x} ${(from.y + to.y) / 2}` : `C ${(from.x + to.x) / 2} ${from.y} ${(from.x + to.x) / 2} ${to.y}`;
      return `M ${from.x} ${from.y} ${middle} ${to.x} ${to.y}`;
    };
    // What moves with each hub, and the uplinks that follow it.
    const carried = new Map<string,(HTMLElement | SVGElement)[]>(all.map(hub => [hub.id,[]]));
    const uplinks: {from:ConstellationHub; to:ConstellationHub; parts:SVGElement[]}[] = [];
    // Uplinks between hubs, drawn first so that every node sits above them.
    for (const hub of all) {
      if (!hub.parent) continue;
      const above = all.find(other => other.id === hub.parent)!, from = point(above), to = point(hub);
      const d = course(from,to), drawn = svg.childElementCount;
      const link = hub.node?.link;
      const kind = hub.ghost ? "ghost" : link === "wifi" ? "wireless" : link === "wired" && !hub.node?.mapAssociation ? "wired" : "estimated";
      const wire = shape("path",{d},"constellation-wire " + kind);
      if (hub.node) {
        wire.dataset.linkNode = hub.node.node_id;
        if ((hub.node.traffic_mbps ?? 0) > 0) wire.classList.add("active-link");
        // Measured traffic runs faster as the rate rises.
        const flow = shape("path",{d},"constellation-flow");
        flow.style.animationDuration = constellationFlowDuration(hub.node);
        if (kind === "wired") {
          // Colour only when the hub needs attention; thickness and glow rhythm follow the speed.
          const health = wireHealth(hub.node), speed = wireSpeedClass(hub.node.speed_mbps);
          wire.dataset.wireHealth = health;
          wire.dataset.speed = speed;
          if (wireIsAlive(health)) {
            const glow = shape("path",{d},"wire-glow");
            glow.dataset.wireHealth = health;
            glow.dataset.speed = speed;
          }
        }
        // The Internet link is not a declared Ethernet link: it carries no speed.
        const speed = hub.parent === "wan" ? "" : speedText(hub.node);
        if (speed) {
          // Centre the speed on the stretch of wire left visible between the two hubs' rings.
          // Top to bottom, the parent's caption sits on the wire just below it: start after it.
          const parentHub = all.find(other => other.id === hub.parent)!;
          const length = Math.hypot(to.x - from.x, to.y - from.y) || 1;
          const start = parentHub.radius + (vertical ? 31 : 6), end = Math.max(start, length - hub.extent);
          const middle = (start + end) / 2 / length;
          const label = shape("text",{x:from.x + (to.x - from.x) * middle, y:from.y + (to.y - from.y) * middle - 6, "text-anchor":"middle"},"constellation-speed");
          label.textContent = speed;
        }
      }
      uplinks.push({from:above, to:hub, parts:[...svg.children].slice(drawn) as SVGElement[]});
    }
    for (const hub of all) {
      const centre = point(hub);
      for (const item of hub.rings) carried.get(hub.id)!.push(shape("circle",{cx:centre.x, cy:centre.y, r:item.radius},
        "constellation-ring " + (item.medium === "wifi" ? "wireless" : item.medium) + (hub.ghost ? " ghost" : "")));
    }

    const unconfirmedNames = new Map<string,string>();
    const place2 = (element: HTMLElement, x: number, y: number) => {
      element.style.left = x + "px";
      element.style.top = y + "px";
      plane.append(element);
    };
    const label = (element: HTMLElement, text: string) => {
      const span = document.createElement("span");
      span.className = "constellation-label";
      span.textContent = text;
      element.append(span);
      return span;
    };
    const button = (node: TopologyNode, hub: boolean, owner?: string) => {
      const element = document.createElement("button");
      element.type = "button";
      element.className = "constellation-node " + (hub ? "constellation-hub" : "constellation-leaf");
      element.dataset.mapKey = element.dataset.liveNode = node.node_id;
      element.dataset.kind = node.node_type ?? "device";
      element.dataset.health = constellationState(node);
      element.toggleAttribute("data-attention",attention(node));
      element.toggleAttribute("data-active-link",!hub && (node.traffic_mbps ?? 0) > 0);
      if (node.node_id === this.selected) element.setAttribute("aria-current","true");
      const icon = document.createElement("span");
      icon.className = "constellation-icon";
      icon.append(equipmentIcon(node.node_type, node.icon));
      element.append(icon);
      const name = caption(node,!hub);
      element.append(name);
      const details = [status(node)];
      if (!hub && config.show_badges !== false) {
        const description = name.querySelector(".radio-band")?.textContent;
        if (description) details.push(description);
      }
      if (node.mapAssociation === "estimated") details.push(estimatedLabel(m, node));
      if (node.mapAssociation === "last_known") details.push(m.wifi_last_known);
      element.setAttribute("aria-label",node.name + " · " + details.join(" · "));
      element.onclick = () => {
        if (this.editing && !node.is_root && !hub) { move(node.node_id); return; }
        choose(node.node_id);
      };
      if (this.editing && !node.is_root) {
        element.draggable = !hub;
        element.ondragstart = event => event.dataTransfer?.setData("application/x-ha-network-center-node", node.node_id);
      }
      if (this.editing && hub && ["router","gateway","access_point","switch"].includes(node.node_type ?? "")) {
        element.ondragover = event => { if (event.dataTransfer?.types.includes("application/x-ha-network-center-node")) event.preventDefault(); };
        element.ondrop = event => {
          event.preventDefault();
          const id = event.dataTransfer?.getData("application/x-ha-network-center-node");
          if (id && byId.has(id) && id !== node.node_id) move(id,node.node_id);
        };
      }
      if (owner) unconfirmedNames.set(node.node_id, owner);
      return element;
    };

    for (const hub of all) {
      const centre = point(hub), drawn = plane.childElementCount;
      if (hub.ghost) {
        const owner = byId.get(hub.parent ?? "");
        const count = hub.rings.reduce((sum,item) => sum + item.members.length + item.folded,0);
        const ghost = document.createElement("span");
        ghost.className = "constellation-node constellation-hub constellation-ghost";
        ghost.setAttribute("role","img");
        ghost.setAttribute("aria-label",formatTopologyMessage(o.unconfirmed_label,locale.language,
          {name:owner?.name ?? m.local_network, count:count.toLocaleString(locale.language)}));
        ghost.title = ghost.getAttribute("aria-label")!;
        const icon = document.createElement("span");
        icon.className = "constellation-icon";
        icon.textContent = "?";
        ghost.append(icon);
        label(ghost,o.unconfirmed);
        place2(ghost,centre.x,centre.y);
      } else if (parent && hub.node === parent) {
        const up = tool(parent.name,"up",ascend,formatTopologyMessage(o.up,locale.language,{name:parent.name}));
        up.className = "constellation-node constellation-upstream";
        up.replaceChildren(equipmentIcon(parent.node_type,parent.icon));
        label(up,m.nav_parent + " · " + parent.name);
        place2(up,centre.x,centre.y);
      } else if (hub.node) place2(button(hub.node,true),centre.x,centre.y);
      hub.rings.forEach((item,index) => {
        const slots = item.members.length + (item.folded ? 1 : 0);
        // Alternate rings start half a step apart so their devices interleave.
        const start = -Math.PI / 2 + (item.turn ?? 0) + (index % 2 ? Math.PI / slots : 0);
        const at = (slot: number) => ({x:centre.x + item.radius * Math.cos(start + slot * 2 * Math.PI / slots),
          y:centre.y + item.radius * Math.sin(start + slot * 2 * Math.PI / slots)});
        item.members.forEach((node,slot) => { const p = at(slot); place2(button(node,false,hub.ghost ? hub.parent : undefined),p.x,p.y); });
        const key = hub.id + ":" + item.medium;
        if (item.folded || this.expanded.has(key)) {
          const p = at(item.folded ? slots - 1 : 0);
          const fold = document.createElement("button");
          fold.type = "button";
          fold.className = "constellation-node constellation-leaf constellation-fold";
          fold.dataset.mapKey = "fold:" + key;
          const owner = hub.node?.name ?? o.unconfirmed;
          if (item.folded) {
            const count = document.createElement("span");
            count.className = "constellation-icon";
            count.textContent = "+" + item.folded.toLocaleString(locale.language);
            fold.append(count);
            fold.setAttribute("aria-label",formatTopologyMessage(o.unfold,locale.language,{count:item.folded.toLocaleString(locale.language),name:owner}));
            fold.onclick = () => { this.expanded.add(key); console.debug("[ha_network_center] Constellation ring unfolded"); redraw(); };
            place2(fold,p.x,p.y);
          } else {
            // A small control in the ring's centre gap folds it back.
            fold.classList.add("constellation-refold");
            fold.textContent = "−";
            fold.setAttribute("aria-label",formatTopologyMessage(o.refold,locale.language,{name:owner}));
            fold.title = fold.getAttribute("aria-label")!;
            fold.onclick = () => { this.expanded.delete(key); redraw(); };
            place2(fold,centre.x + (item.medium === "wifi" ? 1 : item.medium === "wired" ? -1 : 0) * (hub.radius + 10),centre.y - hub.radius - 6);
          }
        }
      });
      const parts = [...plane.children].slice(drawn) as HTMLElement[];
      carried.get(hub.id)!.push(...parts);
      if (parts[0]?.classList.contains("constellation-hub")) parts[0].dataset.hub = hub.id;
    }
    // Moving a hub: its rings and devices go with it, and the uplinks follow.
    const carry = (id: string, dx: number, dy: number) => {
      for (const part of carried.get(id) ?? []) part.style.translate = `${dx}px ${dy}px`;
      for (const {from,to,parts} of uplinks) {
        if (from.id !== id && to.id !== id) continue;
        const shifted = (hub: ConstellationHub) => { const at = point(hub); return hub.id === id ? {x:at.x + dx, y:at.y + dy} : at; };
        const d = course(shifted(from),shifted(to));
        for (const part of parts) if (part instanceof SVGPathElement) part.setAttribute("d",d); else part.style.display = "none";
      }
    };
    bindHubCarrying(view, () => this.zoom ?? this.seen.scale, {
      lift: id => {
        this.carrying = true;
        chart.setAttribute("data-carrying","");
        for (const part of carried.get(id) ?? []) part.setAttribute("data-carried","");
      },
      carry,
      drop: (id,dx,dy) => {
        this.carrying = false;
        if (dx || dy) {
          const before = this.moves.get(id) ?? {along:0, across:0};
          this.moves.set(id,vertical ? {along:before.along + dy, across:before.across + dx} : {along:before.along + dx, across:before.across + dy});
          console.debug("[ha_network_center] Constellation hub moved: moved_hubs=%d", this.moves.size);
        }
        redraw();
      },
    });
    for (const [id,owner] of unconfirmedNames) {
      const element = plane.querySelector<HTMLElement>(`[data-map-key="${CSS.escape(id)}"]`);
      element?.setAttribute("aria-label",element.getAttribute("aria-label") + " · " +
        formatTopologyMessage(o.unconfirmed_member,locale.language,{name:byId.get(owner)?.name ?? m.local_network}));
    }

    const parts: HTMLElement[] = places ? [] : [toolbar];
    const notices: HTMLElement[] = [];
    // The path to the selection stands in its record where the page keeps a place for it there;
    // otherwise it shares the tools row with the zoom: one row above the drawing. Without a
    // selection, it only matters as the way back from a branch.
    if (places?.path) places.path.replaceChildren(...(trail.childElementCount ? [trail] : []));
    else if (places) { if (this.hub) notices.push(trail); }
    else if (trail.childElementCount) toolbar.prepend(trail);
    // Wi-Fi clients known only on their router's network: a banner says how many can be placed
    // and how many are absent, as the overview does; the grouped editor opens with the clients
    // that answer, and only when there is at least one.
    const unplaced = countUnplaced(nodes);
    const waiting = nodes.filter(isWaitingPlacement);
    const summary = unplacedSummary(m.home, locale.language, unplaced);
    if (places) {
      // On the line of the views, only what asks for an answer takes room: one button that counts
      // the clients to place, its whole sentence on hover and for a screen reader.
      if (waiting.length && config.editable && attachWaiting) {
        const attach = tool(formatTopologyMessage(pluralText(pluralForms(o,"to_attach"),locale.language,waiting.length),locale.language,{count:waiting.length}),
          "attach",() => attachWaiting(waiting.map(node => node.node_id)));
        attach.className = "drawing-notice";
        attach.title = summary;
        attach.setAttribute("aria-label",attach.textContent + " · " + summary);
        notices.unshift(attach);
      }
    } else if (summary && config.editable && attachWaiting) {
      const banner = document.createElement("div");
      banner.className = "constellation-banner";
      banner.setAttribute("role", "status");
      const text = document.createElement("span");
      text.textContent = summary;
      banner.append(text);
      if (waiting.length) {
        const attach = document.createElement("button");
        attach.type = "button";
        attach.textContent = o.attach_waiting;
        attach.onclick = () => attachWaiting(waiting.map(node => node.node_id));
        banner.append(attach);
      }
      parts.push(banner);
    }
    if (this.editing) {
      const hint = document.createElement("p");
      hint.className = "constellation-hint";
      hint.textContent = o.edit_hint;
      parts.push(hint);
    }
    // While the drawing goes beyond its stage (Fit stopped at its floor of 70 %, or a zoom), one
    // line says so: the rest is reached by dragging, and the edges of the frame fade where the
    // drawing goes on. The line follows the size of the drawing, not the scroll, so it does not
    // move the stage while the reader pans or zooms within a partial view.
    const partial = document.createElement("p");
    partial.className = "constellation-partial";
    partial.textContent = places ? o.partial_short : o.partial;
    partial.title = places ? o.partial : "";
    partial.hidden = !this.partial;
    if (!places) parts.push(partial);
    const frame = document.createElement("div");
    frame.className = "constellation-frame";
    // The zoom controls stand in the tools row above the drawing: over it, they hid the hub
    // or the device drawn in that corner.
    toolbar.append(zoom);
    frame.append(view);
    // One edge per side, shown while the drawing continues beyond it, so a partial view is
    // never taken for the whole network: the line above says it in words.
    const goesOn = bindStageEdges(frame,view,chart);
    const showEdges = () => {
      // A drawing already replaced has nothing left to say.
      if (view.isConnected) partial.hidden = !(this.partial = goesOn());
    };
    view.addEventListener("scroll",showEdges,{passive:true});
    if (parent) {
      const dock = tool(parent.name,"up-docked",ascend,formatTopologyMessage(o.up,locale.language,{name:parent.name}));
      dock.className = "constellation-docked";
      dock.prepend(equipmentIcon(parent.node_type,parent.icon));
      dock.hidden = true;
      frame.append(dock);
      this.parentVisibility = new IntersectionObserver(entries => { dock.hidden = entries.at(-1)!.isIntersecting; },{root:view});
      this.parentVisibility.observe(plane.querySelector('[data-map-key="up"]')!);
    }
    parts.push(frame);
    if (config.show_legend !== false) {
      const legend = document.createElement("ul");
      legend.className = "constellation-legend";
      legend.setAttribute("aria-label",o.legend);
      const entry = (text: string, className: string, health?: string) => {
        const item = document.createElement("li");
        const sample = document.createElement("span");
        sample.className = "constellation-sample " + className;
        if (health) sample.dataset.health = health;
        item.append(sample,text);
        legend.append(item);
      };
      const drawnKeys = new Set([...plane.children].map(element => (element as HTMLElement).dataset.mapKey));
      const shown = nodes.filter(node => drawnKeys.has(node.node_id));
      if (all.some(hub => hub.rings.some(item => item.medium === "wired"))) entry(o.legend_wired,"line");
      if (all.some(hub => hub.rings.some(item => item.medium === "wifi"))) entry(o.legend_wifi,"line wireless");
      if (all.some(hub => hub.rings.some(item => item.medium === "unknown"))) entry(m.link_options.unknown,"line unknown");
      if (all.some(hub => hub.node?.link === "wired" && !hub.node.mapAssociation && wireIsAlive(wireHealth(hub.node)))) {
        entry(o.legend_wire_rhythm,"line glow");
        legend.lastElementChild?.setAttribute("data-motion","");
      }
      if (config.animate_traffic !== false) entry(o.legend_traffic,"line traffic");
      if (all.some(hub => hub.ghost)) entry(o.unconfirmed,"ghost");
      const states = new Set(shown.map(constellationState));
      for (const [state,text] of Object.entries(o.states)) if (state === "online" || states.has(state)) entry(text,"dot",state);
      parts.push(legend);
    }
    if (places) {
      // The legend closes the stage, in the same block, and says beside it that the view is partial.
      const foot = document.createElement("div"), legend = parts.at(-1)!;
      foot.className = "constellation-foot";
      if (legend !== frame) foot.append(parts.pop()!);
      foot.append(partial);
      parts.push(foot);
      places.tools.replaceChildren(toolbar);
      places.notice.replaceChildren(...notices);
    }
    host.replaceChildren(...parts);
    // A path longer than its row scrolls sideways; it opens on its last step, the selection.
    trail.scrollLeft = trail.scrollWidth;

    // Fit the constellation to the space available, or apply the chosen zoom.
    // In the panel and in a card whose rows are set, the stage has a height of its own to fit to.
    const owner = (host.getRootNode() as ShadowRoot).host;
    const embedded = Boolean(owner?.hasAttribute("data-sized") || owner?.hasAttribute("data-embedded"));
    const unframed = () => {
      const room = Math.max(320, Math.min(innerHeight * 0.72, 760)), smallest = H * constellationFitFloor;
      // A stage without a height of its own gives up to a tenth more rather than leave out the edge of a drawing.
      return !vertical && smallest > room && smallest <= room * 1.1 ? smallest : room;
    };
    const stageHeight = () => {
      // In the panel and in a sized card the stage takes what is left: it is itself the measure.
      return embedded && view.clientHeight > 120 ? view.clientHeight - 4 : unframed();
    };
    const fitScale = () => {
      // The view's own width already leaves room for its scrollbar when it scrolls.
      const available = Math.max(160, (view.clientWidth || host.clientWidth || width) - 2);
      const height = stageHeight();
      // A narrow card scrolls down the tree rather than shrinking it out of reach, and fitting
      // never shrinks names below 70 %: a larger constellation scrolls inside its stage instead.
      return Math.max(constellationFitFloor, Math.min(1.25, available / W, vertical ? Infinity : height / H));
    };
    const apply = () => {
      const floored = this.zoom === null && fitScale() <= constellationFitFloor && (W * constellationFitFloor > view.clientWidth
        || H * constellationFitFloor > stageHeight());
      const scrolls = this.zoom !== null || vertical || floored;
      view.style.maxHeight = scrolls && !embedded ? unframed() + "px" : "";
      view.toggleAttribute("data-zoomed",scrolls);
      const scale = this.zoom ?? fitScale();
      plane.style.transform = `scale(${scale})`;
      // Names keep their size on the screen however small the drawing gets (see the styles).
      plane.style.setProperty("--constellation-scale",String(scale));
      chart.style.width = W * scale + "px";
      chart.style.height = H * scale + "px";
      fit.setAttribute("aria-label",floored ? `${o.fit} · ${o.partial_short}` : o.fit);
      requestAnimationFrame(showEdges);
      return scale;
    };
    const zoomTo = (next: number | null, settled = true) => {
      this.zoom = next;
      const scale = apply();
      this.seen.scale = scale;
      fit.setAttribute("aria-pressed",String(next === null));
      if (settled) console.debug("[ha_network_center] Constellation zoom: fitted=%s, scale=%s", next === null, scale.toFixed(2));
    };
    const current = () => this.zoom ?? fitScale();
    // The pointer stays over the same point while zooming; scrolling stops at the
    // constellation's edges, so the network never leaves the frame.
    // No double-click shortcut: it is awkward on touch screens, and the Fit button always shows.
    bindGraphGestures(view,plane,current,zoomTo,constellationZoomSteps[0],constellationZoomSteps.at(-1)!);
    // « − Ajuster + », as over the schematic: the middle button shows when the constellation is fitted.
    const fit = tool(o.fit,"fit",() => zoomTo(null),o.fit);
    fit.setAttribute("aria-pressed",String(this.zoom === null));
    zoom.append(
      tool("−","zoom-out",() => zoomTo([...constellationZoomSteps].reverse().find(step => step < current() - 0.01) ?? constellationZoomSteps[0]),o.zoom_out),
      fit,
      tool("+","zoom-in",() => zoomTo(constellationZoomSteps.find(step => step > current() + 0.01) ?? constellationZoomSteps.at(-1)!),o.zoom_in));
    if (full) zoom.append(full);
    for (const control of zoom.children) (control as HTMLElement).title ||= control.getAttribute("aria-label") ?? "";
    const scale = apply();
    // Room added before the first hub moves the whole drawing: the view follows it.
    const added = {along:(margin.along - this.margin.along) * scale, across:(margin.across - this.margin.across) * scale};
    this.margin = margin;
    if (previousView) {
      scroll[0] += vertical ? added.across : added.along;
      scroll[1] += vertical ? added.along : added.across;
    }
    openStageRoom(view,chart,covered);
    view.scrollLeft = scroll[0];
    view.scrollTop = scroll[1];
    // Bring a new selection into view, gently, when the constellation is larger than its frame.
    const target = this.selected && this.selected !== this.centred
      ? plane.querySelector<HTMLElement>(`[data-map-key="${CSS.escape(this.selected)}"]`) : null;
    const centred = this.centred;
    this.centred = this.selected;
    // A first drawing larger than its frame, with nothing selected, opens on the root of
    // the network rather than on the empty corner of the plane.
    // A view limited to one equipment opens centred on it, its ring around it.
    // The opening holds through redraws and resizes until the reader moves the view: a card
    // takes its height after its first drawing.
    const open = (scale: number) => {
      const limited = this.hub ? all.find(hub => hub.id === this.hub) : undefined;
      const origin = point(limited ?? forest[0]);
      view.scrollLeft = Math.max(0, origin.x * scale - view.clientWidth / (limited || vertical ? 2 : 4));
      view.scrollTop = Math.max(0, origin.y * scale - view.clientHeight / (limited || !vertical ? 2 : 4));
      this.opening = true;
    };
    if (!target && forest.length && (!previousView || this.opening)) open(scale);
    else this.opening = false;
    // A phone turned round: the drawing lies down or stands up, and what the reader had in the
    // middle of the screen is there again. A drawing that takes the shape of another stage keeps
    // it at the place it had from the middle.
    const held = middle && !target && !this.opening
      ? plane.querySelector<HTMLElement>(`[data-map-key="${CSS.escape(middle.key)}"]`) : null;
    if (held) {
      view.scrollTo(parseFloat(held.style.left) * scale - view.clientWidth / 2 - (turning ? 0 : middle!.x),
        parseFloat(held.style.top) * scale - view.clientHeight / 2 - (turning ? 0 : middle!.y));
    }
    for (const moved of ["wheel", "pointerdown", "touchstart", "keydown"]) {
      view.addEventListener(moved, () => { this.opening = false; }, {passive:true});
    }
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches || !!(host.getRootNode() as ShadowRoot).host?.hasAttribute("data-no-animation");
    if (target && covered) {
      // The record stands over the drawing: it slides just enough for the equipment to stay in sight.
      this.heading = slideIntoSight(view,target,covered,still);
      for (const over of ["scrollend","wheel","pointerdown","touchstart","keydown"]) view.addEventListener(over,() => { this.heading = undefined; },{passive:true});
    } else if (target && (view.scrollWidth > view.clientWidth || view.scrollHeight > view.clientHeight)) {
      const x = parseFloat(target.style.left) * scale, y = parseFloat(target.style.top) * scale;
      view.scrollTo({left:x - view.clientWidth / 2, top:y - view.clientHeight / 2, behavior:still ? "auto" : "smooth"});
    }
    const look = (at: number) => { this.seen = {width:view.clientWidth, height:view.clientHeight, left:view.scrollLeft, top:view.scrollTop, scale:at}; };
    look(scale);
    view.addEventListener("scroll", () => {
      if (view.clientWidth === this.seen.width && view.clientHeight === this.seen.height) look(this.seen.scale);
    }, {passive:true});
    this.drawnWidth = width;
    /** The stage as it is now, when it is not the one the drawing took the shape of. */
    const otherStage = () => {
      const now = {width:view.offsetWidth - 2, height:embedded ? stageHeight() : 0};
      return view.offsetWidth && (Math.abs(now.width - this.stage.width) > 6 || Math.abs(now.height - this.stage.height) > 6) ? now : undefined;
    };
    const stage = this.reshaping ? undefined : otherStage();
    if (stage) {
      this.stage = stage;
      this.centred = centred;
      this.reshaping = true;
      try { this.draw(host,nodes,width,scope,config,badge,locale,inspect,move,redraw,attachWaiting,full,places,covered); }
      finally { this.reshaping = false; }
      return;
    }
    // Drawn again when its stage takes another shape, or when the orientation must change.
    this.sizing = new ResizeObserver(() => {
      const now = frame.clientWidth;
      if (!now) return;
      if ((now < constellationNarrowWidth) !== (this.drawnWidth < constellationNarrowWidth) || otherStage()) {
        redraw();
        return;
      }
      const fitted = this.zoom === null ? apply() : this.zoom;
      look(fitted);
      if (this.zoom !== null) return;
      if (this.opening) open(fitted);
    });
    this.sizing.observe(frame);
    // A framed stage takes its height from the card, not from the drawing: follow it too.
    if (embedded) this.sizing.observe(view);
    if (focusKey) {
      const key = `[data-map-key="${CSS.escape(focusKey)}"]`;
      (host.querySelector<HTMLElement>(key) ?? toolbar.querySelector<HTMLElement>(key)
        ?? places?.notice.querySelector<HTMLElement>(key) ?? toolbar.querySelector("button"))?.focus({preventScroll:true});
    }
  }
}
