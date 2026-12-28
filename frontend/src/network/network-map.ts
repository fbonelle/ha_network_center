// Constellation view of the network. Every equipment with attached devices is a hub; its
// devices constellation it, wired ones on the inner ring and Wi-Fi ones on the outer ring.
// The backbone runs straight from left to right, or from top to bottom on narrow cards, with
// the other hubs on both sides of it (see constellation-layout.ts). Beyond a ring's capacity,
// devices fold into a "+N" bubble; those that need attention always stay visible. Wi-Fi clients seen only on a
// router's network constellation a dashed "access point to confirm" hub. When the host adds
// the Internet node ("wan") above the gateway, it is drawn as the first hub.
type ConstellationMedium = "wired" | "wifi" | "unknown";
// `angles` are the places of a ring, those of its members in their order, then the one of its fold.
type ConstellationRing = {footprint:number; radius: number; medium: ConstellationMedium; members: TopologyNode[]; folded: number; angles: number[]};
type ConstellationHub = {
  id: string; node?: TopologyNode; ghost?: boolean; parent?: string; children: ConstellationHub[];
  rings: ConstellationRing[]; radius: number; extent: number; name?: ConstellationPart; along: number; across: number;
};

const constellationHubRadius = 24;
const constellationRootRadius = 30;
const constellationLeafSpacing = 38;
const constellationRingGap = 34;
const constellationPadding = 24;
// The most room left on both sides of a drawing smaller than its stage, then above and below it.
const constellationSideRoom = {x:100, y:30};
const constellationNarrowWidth = 600;
const constellationZoomSteps = [0.35, 0.5, 0.65, 0.8, 1, 1.25, 1.5, 2];
// Smallest scale the Fit control applies: names stay readable, about 8 px at least.
const constellationFitFloor = 0.7;
// The room at both ends of a name, which does not grow with it (see the styles).
const constellationNamePadding = 12;
// The most names without room beside their device, around one hub, that are written further away.
const constellationFewNames = 3;
/** The height of a stage that has none of its own. */
const unframedStage = () => Math.max(320, Math.min(innerHeight * 0.72, 760));

// The states that ask for nothing: such a device may fold, and shows its name on demand only.
const constellationQuiet = new Set(["online", "sleeping", "away", "maintenance", "powered_off"]);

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
interface DrawingPlaces {
  /** The bar of the drawing, which the page places. */
  bar: DrawingBar;
  /** Takes the path to the selection. */
  path: HTMLElement;
  /** The drawing stands in the panel: it closes its own block, and the panel says what waits for an answer. */
  panel: boolean;
  /** Only the way back from a branch is shown: nothing is selected. */
  wayBackOnly: boolean;
  /** The button of the whole screen, when the view offers it. */
  full?: HTMLButtonElement;
  /** The width of the stage, at its right, under the record of the selection. */
  covered: number;
}

class NetworkMap {
  private editing = false;
  private hub: string | null = null;
  private scope = "";
  private expanded = new Set<string>();
  // On which side of the backbone each hub stands, kept from one drawing to the next.
  private plan?: ConstellationPlan & {vertical: boolean};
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
       places: DrawingPlaces, attachWaiting?: (ids: string[]) => void) {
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
      const seen = new Set<string>();
      for (let node = byId.get(id); node && !seen.has(node.node_id); node = byId.get(node.parent_id ?? "")) {
        if (node.node_id === this.hub) return true;
        seen.add(node.node_id);
      }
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
    const attention = (node: TopologyNode) => !constellationQuiet.has(constellationState(node));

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
    // With every name shown, rings are spaced by these footprints, so that no caption lands on a
    // hub or on another caption. Without them a caption takes no room of its own: that of a device
    // that needs attention goes to a free side of it once everything has its place.
    const footprints = new Map<string,number>(), vertical = width < constellationNarrowWidth;
    const captioned = nodes.filter(node => config.show_leaf_names || children.has(node.node_id) || attention(node));
    const focus = this.hub ? byId.get(this.hub) : undefined;
    const parent = focus ? byId.get(focus.parent_id ?? "") : undefined;
    const upstreamName = parent ? m.nav_parent + " · " + parent.name : "";
    // The size of each caption: the devices of a hub keep clear of its name, below its icon, and so
    // do the other hubs.
    const captionBoxes = new Map<string,ConstellationSize>();
    if (captioned.length) {
      const probe = document.createElement("div");
      probe.style.cssText = "position:absolute;visibility:hidden;pointer-events:none";
      probe.style.setProperty("--constellation-scale",String(constellationFitFloor));
      // Each caption hangs from a node like the one it is drawn with, so that the same styles size it.
      const hang = (span: HTMLElement, kind: "hub" | "upstream" | "attention" | "leaf") => {
        const node = document.createElement("div");
        node.className = "constellation-node constellation-" + (kind === "attention" ? "leaf" : kind);
        if (kind === "attention") node.dataset.caption = "below";
        node.append(span);
        probe.append(node);
        return span;
      };
      const measured = captioned.map(node => hang(caption(node,!children.has(node.node_id)),
        children.has(node.node_id) ? "hub" : attention(node) ? "attention" : "leaf"));
      const plain = (text: string, kind: "hub" | "upstream") => {
        const span = document.createElement("span");
        span.className = "constellation-label";
        span.textContent = text;
        return hang(span,kind);
      };
      const ghostLabel = plain(o.unconfirmed,"hub"), upstreamLabel = plain(upstreamName,"upstream");
      host.append(probe);
      measured.forEach((span,i) => {
        captionBoxes.set(captioned[i].node_id,{width:span.offsetWidth,height:span.offsetHeight});
        if (!config.show_leaf_names) return;
        // The caption is centred horizontally below its icon. Bound both with
        // a circle so adjacent slots, rings and separate hubs can share the rule.
        const bottom = (children.has(captioned[i].node_id) ? constellationRootRadius : constellationLeafRadius) + 3 + span.offsetHeight;
        footprints.set(captioned[i].node_id,Math.ceil(Math.hypot(span.offsetWidth / 2,bottom)) + 4);
      });
      captionBoxes.set("?",{width:ghostLabel.offsetWidth,height:ghostLabel.offsetHeight});
      if (parent) captionBoxes.set(parent.node_id,{width:upstreamLabel.offsetWidth,height:upstreamLabel.offsetHeight});
      probe.remove();
    }
    /** The name of a hub, below its icon, around its middle. */
    const hubName = (id: string, radius: number) => {
      const size = captionBoxes.get(id.startsWith("?") ? "?" : id);
      return size && constellationNameBox(0,0,radius,size,"below");
    };
    /** The room a hub takes: its rings, and its name where that one is wider. */
    const hubRoom = (extent: number, name?: ConstellationBox): {extent: number; name?: ConstellationPart} => {
      if (!name || Math.hypot(name.right,name.bottom) <= extent) return {extent};
      const {left, top, right, bottom} = name;
      return {extent, name:vertical ? {from:top, to:bottom, top:left, bottom:right, round:0} : {from:left, to:right, top, bottom, round:0}};
    };
    const ring = (members: TopologyNode[], radius: number, medium: ConstellationMedium, key: string): ConstellationRing => {
      const sorted = [...members].sort(order), troubled = sorted.filter(attention).length;
      // What stays in view once the others are folded: the devices that need attention, then the
      // first of the others. Each keeps its place in the order, so that a failure moves none.
      const first = (keep: number) => { let left = keep - troubled; return sorted.filter(node => attention(node) || left-- > 0); };
      const capacity = (r: number) => Math.max(6, Math.floor(2 * Math.PI * r / constellationLeafSpacing));
      let shown = sorted, folded = 0;
      const limit = config.max_neighbors ? Math.min(capacity(radius), config.max_neighbors) : capacity(radius);
      if (!this.expanded.has(key) && sorted.length > limit) {
        const keep = Math.max(limit - 1, troubled);
        if (keep < sorted.length) { shown = first(keep); folded = sorted.length - keep; }
      }
      let slots = shown.length + (folded ? 1 : 0);
      if (!config.show_leaf_names) return {radius:Math.max(radius, slots * constellationLeafSpacing / (2 * Math.PI)), medium, members:shown, folded, footprint:0, angles:[]};
      const footprint = shown.reduce((max,node) => Math.max(max,footprints.get(node.node_id) ?? 0),0);
      let spacingRadius = slots > 1 ? footprint / Math.sin(Math.PI / slots) : 0;
      // With every name shown, a ring would grow until its captions stop touching.
      // Cap its size instead and fold the healthy devices that no longer fit.
      const largest = Math.max(radius + footprint, constellationNamedRing);
      if (footprint && !this.expanded.has(key) && spacingRadius > largest) {
        const fit = Math.max(2, Math.floor(Math.PI / Math.asin(Math.min(1, footprint / largest))));
        const keep = Math.max(fit - 1, troubled);
        if (keep < shown.length) {
          shown = first(keep);
          folded = sorted.length - keep;
          slots = shown.length + 1;
          spacingRadius = Math.min(spacingRadius, footprint / Math.sin(Math.PI / slots));
        }
      }
      return {radius:Math.max(radius + footprint, spacingRadius, slots * constellationLeafSpacing / (2 * Math.PI)), medium, members:shown, folded, footprint, angles:[]};
    };
    const build = (node: TopologyNode | undefined, id: string, depth: number, ghost = false, members?: TopologyNode[]): ConstellationHub => {
      const attached = members ?? [...children.get(id) ?? []];
      const hubs = attached.filter(child => children.has(child.node_id)).sort(order);
      const leaves = attached.filter(child => !children.has(child.node_id));
      const waiting = ghost ? [] : leaves.filter(unconfirmed);
      const ringLeaves = leaves.filter(leaf => !waiting.includes(leaf));
      const radius = depth === 0 && !ghost ? constellationRootRadius : constellationHubRadius;
      const rings: ConstellationRing[] = [], name = hubName(id,radius);
      let reach = Math.max(radius,footprints.get(id) ?? 0);
      for (const medium of ["wired","wifi","unknown"] as const) {
        const members = ringLeaves.filter(leaf => (leaf.link === "wired" || leaf.link === "wifi" ? leaf.link : "unknown") === medium);
        if (!members.length) continue;
        const next = ring(members,reach + constellationRingGap,medium,id + ":" + medium);
        const slots = next.members.length + (next.folded ? 1 : 0);
        // The hub's own name sits below it, and its devices keep clear of it. With every name shown,
        // alternate rings start half a step apart so their devices interleave.
        Object.assign(next,constellationRingPlaces(slots,next.radius,vertical,name,config.show_leaf_names ? rings.length % 2 * Math.PI / slots : undefined));
        rings.push(next);
        reach = next.radius + next.footprint;
      }
      const hub: ConstellationHub = {id, node, ghost, children:[], rings, radius,
        ...hubRoom(reach + (rings.length ? constellationLeafRadius + 6 : 22),name), along:0, across:0};
      hub.children = hubs.map(child => ({...build(child, child.node_id, depth + 1), parent:id}));
      if (waiting.length) hub.children.push({...build(undefined, "?" + id, depth + 1, true, waiting), parent:id});
      return hub;
    };
    const tops = focus ? [focus] : [...children.get(null) ?? []].sort(order);
    // Lay the hubs out (see constellation-layout.ts), in the shape of the stage.
    let forest = tops.map(node => build(node, node.node_id, parent ? 1 : 0));
    if (parent) {
      forest[0].parent = parent.node_id;
      forest = [{id:parent.node_id, node:parent, children:forest, rings:[], radius:constellationHubRadius,
        ...hubRoom(64,hubName(parent.node_id,constellationHubRadius)), along:0, across:0}];
    }
    const all: ConstellationHub[] = [];
    const walk = (hub: ConstellationHub) => { all.push(hub); hub.children.forEach(walk); };
    forest.forEach(walk);
    const {width: wide, height: high} = this.stage;
    // The room of the stage at the smallest scale of Fit, without the margin of the drawing.
    const roomFor = (size: number) => Math.max(1, size / constellationFitFloor - constellationPadding * 2);
    const across = roomFor(vertical ? wide || width : high || unframedStage());
    // On a narrow stage the drawing goes on downwards: its length is worth less than its width.
    const along = vertical ? across * 3 : roomFor(wide || width);
    const drawing = layoutConstellation(forest,{along, across},this.plan?.vertical === vertical ? this.plan : undefined);
    // A drawing made before its stage is known decides nothing for the ones that follow.
    this.plan = wide ? {...drawing.plan, vertical} : undefined;
    for (const hub of all) {
      const at = drawing.places.get(hub.id)!;
      hub.along = at.along + constellationPadding;
      hub.across = at.across + constellationPadding;
    }
    let lengthAlong = drawing.along + constellationPadding * 2;
    let lengthAcross = drawing.across + constellationPadding * 2;
    // The room left on the stage parts the hubs, evenly, while the rings, the icons and the names
    // keep their size. A part of it stays around the drawing, where the name of a device has room,
    // and the most it adds between the hubs is one and a half times the length of the drawing.
    if (wide) {
      const [x, y] = vertical ? [lengthAcross,lengthAlong] : [lengthAlong,lengthAcross];
      const scale = Math.max(constellationFitFloor, Math.min(1.25, wide / x, vertical || !high ? Infinity : high / y));
      const part = (axis: "along" | "across", length: number, room: number, around: number) => {
        const left = room / scale - length, free = Math.min(left - 2 * Math.min(left / 4, around), length * 1.5);
        if (left < 4) return length;
        const places = all.map(hub => hub[axis]), first = Math.min(...places), last = Math.max(...places);
        for (const hub of all) hub[axis] += (left - free) / 2 + (last > first ? free * (hub[axis] - first) / (last - first) : free / 2);
        return length + left;
      };
      lengthAlong = part("along",lengthAlong,vertical ? high : wide,vertical ? constellationSideRoom.y : constellationSideRoom.x);
      lengthAcross = part("across",lengthAcross,vertical ? wide : high,vertical ? constellationSideRoom.x : constellationSideRoom.y);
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
    const speedText = (node: TopologyNode) => {
      return config.show_link_speed === false || node.link !== "wired" || !node.speed_mbps ? "" : rateText(locale.language, node.speed_mbps);
    };

    // What is written on the drawing, each in turn where it is free: the names of the hubs, below
    // them, the speeds, by the uplinks, then the names of the devices that need attention.
    const hubs = all.map(hub => ({...point(hub), r:hub.radius}));
    const taken: ConstellationTaken = {discs:[...hubs], boxes:[]};
    for (const hub of all) {
      const centre = point(hub), name = hubName(hub.id,hub.radius);
      if (name) taken.boxes.push({left:centre.x + name.left, top:centre.y + name.top, right:centre.x + name.right, bottom:centre.y + name.bottom});
      for (const {radius, angles} of hub.rings) for (const angle of angles)
        taken.discs.push({x:centre.x + radius * Math.cos(angle), y:centre.y + radius * Math.sin(angle), r:constellationLeafRadius});
    }
    const byHub = new Map(all.map(hub => [hub.id,hub]));
    const bends = new Map<string,ConstellationBend>(), speeds = new Map<string,{x: number; y: number}>();
    // The course of the uplinks, as points: what is written keeps off them where it can.
    const lines = all.flatMap(to => {
      const from = byHub.get(to.parent ?? "");
      if (!from) return [];
      const {bend} = constellationBend(from,to,all);
      bends.set(to.id,bend);
      return Array.from({length:46}, (_,step) => {
        const spot = constellationWirePoint(from,to,bend,(step + 1) / 47);
        return {to:to.id, spot, x:vertical ? spot.across : spot.along, y:vertical ? spot.along : spot.across, r:2};
      });
    });
    for (const to of all) {
      const from = byHub.get(to.parent ?? ""), speed = from && to.node ? speedText(to.node) : "";
      if (!from || !speed) continue;
      // The figure stands above or below its line, or beside it where the line is steep, as near as it
      // can to the middle of the stretch between the rings of its two ends: off the other lines and
      // outside every ring, else between two devices, else clear of the hubs and of their names at least.
      const middle = (from.along + from.extent + to.along - to.extent) / 2, half = speed.length * 3 + 3;
      const points = lines.filter(point => point.to === to.id), xs = points.map(({x}) => x), ys = points.map(({y}) => y), reach = 2 * half + 20;
      const region = {left:Math.min(...xs) - reach, top:Math.min(...ys) - reach, right:Math.max(...xs) + reach, bottom:Math.max(...ys) + reach};
      const near = constellationAround(taken,region), others = constellationAround({discs:lines.filter(point => point.to !== to.id), boxes:[]},region);
      const figures = points.slice(1).flatMap(({spot, x, y},index) => {
        const steep = Math.abs(y - points[index].y) > Math.abs(x - points[index].x);
        const places = steep ? [[x + half + 6,y + 4],[x - half - 6,y + 4]] : [[x,y - 6],[x,y + 14]];
        return places.map(([x, y]) => ({spot, x, y, box:{left:x - half, top:y - 10, right:x + half, bottom:y + 3}}));
      }).sort((one,other) => Math.abs(one.spot.along - middle) - Math.abs(other.spot.along - middle));
      type Figure = typeof figures[number];
      const free = ({box}: Figure) => constellationBoxFree(box,near), off = (one: Figure) => free(one) && constellationBoxFree(one.box,others);
      const outside = ({spot}: Figure) => all.every(hub => Math.hypot(spot.along - hub.along,spot.across - hub.across) > hub.extent);
      const best = figures.find(one => outside(one) && off(one)) ?? figures.find(off) ?? figures.find(free)
        ?? figures.find(({box}) => constellationBoxFree(box,{discs:hubs, boxes:near.boxes})) ?? figures[0];
      speeds.set(to.id,{x:best.x, y:best.y});
      taken.boxes.push(best.box);
    }
    // The name of a device that needs attention stands on a free side of it; one shut in by the rings
    // is written outside them, at the end of a thin line. Nothing else moves. When many devices of a
    // hub are in trouble, the names without room wait for the pointer: the colours say it.
    const sides = new Map<string,{side: ConstellationNameSide; shift: number}>(), callouts = new Map<string,{x: number; y: number}>();
    // A name has its largest size at the smallest scale of Fit: one without room then is tried at the
    // size it has at the scale of this drawing.
    const fitted = wide ? Math.max(constellationFitFloor, Math.min(1, wide / W, vertical || !high ? 1 : high / H)) : constellationFitFloor;
    const nameSizes = (node: TopologyNode): ConstellationSize[] => {
      const {width, height} = captionBoxes.get(node.node_id)!;
      return [{width, height}, {width:constellationNamePadding + (width - constellationNamePadding) * constellationFitFloor / fitted, height}];
    };
    const bounds = {left:2, top:2, right:W - 2, bottom:H - 2};
    if (!config.show_leaf_names) for (const hub of all) {
      const centre = point(hub);
      const named = hub.rings.flatMap(({radius, angles, members}) => members.map((node,slot) => ({node, angle:angles[slot],
        at:{x:centre.x + radius * Math.cos(angles[slot]), y:centre.y + radius * Math.sin(angles[slot])}}))).filter(({node}) => attention(node));
      if (!named.length) continue;
      // The names around a hub stand among what is near it.
      const reach = hub.extent + constellationNameReach + Math.max(...named.map(({node}) => captionBoxes.get(node.node_id)!.width));
      const region = {left:centre.x - reach, top:centre.y - reach, right:centre.x + reach, bottom:centre.y + reach};
      const near = constellationAround(taken,region);
      const offLines = {discs:[...near.discs,...constellationAround({discs:lines, boxes:[]},region).discs], boxes:near.boxes};
      const write = (box: ConstellationBox) => { taken.boxes.push(box); near.boxes.push(box); };
      const beside = ({node, angle, at}: typeof named[number], room: ConstellationTaken) => {
        const name = firstOf(nameSizes(node), size => constellationNameSide(at,constellationLeafRadius,size,{x:Math.cos(angle), y:Math.sin(angle)},room,bounds));
        if (name) { sides.set(node.node_id,name); write(name.box); }
        return !!name;
      };
      const outside = ({node, angle, at}: typeof named[number]) => {
        const box = firstOf(nameSizes(node), size => constellationNameOutside(centre,hub.extent,size,angle,offLines,bounds));
        if (box) { callouts.set(node.node_id,{x:(box.left + box.right) / 2 - at.x, y:(box.top + box.bottom) / 2 - at.y}); write(box); }
        return !!box;
      };
      const shut = named.filter(one => !beside(one,offLines)), few = shut.length <= constellationFewNames;
      for (const one of shut) if (!few || !outside(one)) beside(one,near);
    }

    const within = (place?: HTMLElement) => {
      const active = (place?.getRootNode() as ShadowRoot | undefined)?.activeElement;
      return active instanceof HTMLElement && place!.contains(active) ? active.dataset.mapKey : undefined;
    };
    const focusKey = within(host) ?? within(places.path) ?? (this.reshaping || this.moved ? this.focused : undefined);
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
    // The layout of the constellation: back to the automatic one once a hub was moved, and, where the
    // attachments can be changed, dragging devices between hubs (apart from the window of the record).
    const layout: DrawingControl[] = [];
    if (this.moves.size) layout.push({key:"tidy", icon:"mdi:family-tree", label:m.graph.physics, run:() => {
      this.moves.clear();
      console.debug("[ha_network_center] Constellation laid out again");
      redraw();
    }});
    if (config.editable) layout.push({key:"edit", icon:"mdi:cursor-move", label:this.editing ? o.done : o.edit_layout, pressed:this.editing,
      run:() => { this.editing = !this.editing; redraw(); }});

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
    // The line of an uplink, drawn again while a hub is moved: it leaves one hub and reaches the
    // other along the backbone, and turns where it crosses the fewest rings.
    const course = (from: {x:number; y:number}, to: {x:number; y:number}, {out, into}: ConstellationBend) => {
      const x = (part: number) => from.x + (to.x - from.x) * part, y = (part: number) => from.y + (to.y - from.y) * part;
      return `M ${from.x} ${from.y} C ${vertical ? `${from.x} ${y(out)} ${to.x} ${y(into)}` : `${x(out)} ${from.y} ${x(into)} ${to.y}`} ${to.x} ${to.y}`;
    };
    // What moves with each hub, and the uplinks that follow it.
    const carried = new Map<string,(HTMLElement | SVGElement)[]>(all.map(hub => [hub.id,[]]));
    const uplinks: {from:ConstellationHub; to:ConstellationHub; bend:ConstellationBend; parts:SVGElement[]}[] = [];
    // Uplinks between hubs, drawn first so that every node sits above them.
    for (const hub of all) {
      if (!hub.parent) continue;
      const above = all.find(other => other.id === hub.parent)!, bend = bends.get(hub.id)!;
      const d = course(point(above),point(hub),bend), drawn = svg.childElementCount;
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
        const speed = speeds.get(hub.id);
        if (speed) shape("text",{x:speed.x, y:speed.y, "text-anchor":"middle"},"constellation-speed").textContent = speedText(hub.node);
      }
      uplinks.push({from:above, to:hub, bend, parts:[...svg.children].slice(drawn) as SVGElement[]});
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
      const written = sides.get(node.node_id);
      if (written) {
        element.dataset.caption = written.side;
        if (written.shift) element.style.setProperty("--caption-x",written.shift + "px");
      }
      const callout = callouts.get(node.node_id);
      if (callout) {
        element.dataset.caption = "outside";
        element.style.setProperty("--caption-x",callout.x + "px");
        element.style.setProperty("--caption-y",callout.y + "px");
      }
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
        label(up,upstreamName);
        place2(up,centre.x,centre.y);
      } else if (hub.node) place2(button(hub.node,true),centre.x,centre.y);
      for (const item of hub.rings) {
        const at = (slot: number) => ({x:centre.x + item.radius * Math.cos(item.angles[slot]), y:centre.y + item.radius * Math.sin(item.angles[slot])});
        item.members.forEach((node,slot) => {
          const p = at(slot), callout = callouts.get(node.node_id);
          if (callout) carried.get(hub.id)!.push(shape("line",{x1:p.x, y1:p.y, x2:p.x + callout.x, y2:p.y + callout.y},"constellation-callout"));
          place2(button(node,false,hub.ghost ? hub.parent : undefined),p.x,p.y);
        });
        const key = hub.id + ":" + item.medium;
        if (item.folded || this.expanded.has(key)) {
          const p = at(item.folded ? item.angles.length - 1 : 0);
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
      }
      const parts = [...plane.children].slice(drawn) as HTMLElement[];
      carried.get(hub.id)!.push(...parts);
      if (parts[0]?.classList.contains("constellation-hub")) parts[0].dataset.hub = hub.id;
    }
    // Moving a hub: its rings and devices go with it, and the uplinks follow.
    const carry = (id: string, dx: number, dy: number) => {
      for (const part of carried.get(id) ?? []) part.style.translate = `${dx}px ${dy}px`;
      for (const {from,to,bend,parts} of uplinks) {
        if (from.id !== id && to.id !== id) continue;
        const shifted = (hub: ConstellationHub) => { const at = point(hub); return hub.id === id ? {x:at.x + dx, y:at.y + dy} : at; };
        const d = course(shifted(from),shifted(to),bend);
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

    const parts: HTMLElement[] = [];
    // The path to the selection stands in its record in the panel, beside the bar of the drawing in a
    // card. Without a selection, the panel only shows it as the way back from a branch.
    places.path.replaceChildren(...(trail.childElementCount && (!places.wayBackOnly || this.hub) ? [trail] : []));
    // Wi-Fi clients known only on their router's network: a banner says how many can be placed
    // and how many are absent, as the overview does; the grouped editor opens with the clients
    // that answer, and only when there is at least one. The panel says it for its three drawings
    // (renderDrawingNotice): the banner is for a card.
    const waiting = nodes.filter(isWaitingPlacement);
    const summary = places.panel ? "" : unplacedSummary(m.home, locale.language, countUnplaced(nodes));
    if (summary && config.editable && attachWaiting) {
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
    // While the drawing goes beyond its stage (Fit stopped at its floor of 70 %, a drawing that goes on
    // down a narrow one, or a zoom), one line says so: the rest is reached by dragging, and the edges of the frame fade where the
    // drawing goes on. The line follows the size of the drawing, not the scroll, so it does not
    // move the stage while the reader pans or zooms within a partial view.
    const partial = document.createElement("p");
    partial.className = "constellation-partial";
    partial.textContent = places.panel ? o.partial_short : o.partial;
    partial.title = places.panel ? o.partial : "";
    partial.hidden = !this.partial;
    if (!places.panel) parts.push(partial);
    const frame = document.createElement("div");
    frame.className = "constellation-frame";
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
      for (const [speed, mbps] of wireSpeeds(all.flatMap(hub => hub.parent && hub.node ? [hub.node] : []))) {
        entry(rateText(locale.language,mbps),"line speed");
        (legend.lastElementChild!.firstElementChild as HTMLElement).dataset.speed = speed;
      }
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
    if (places.panel) {
      // The legend closes the stage, in the same block, and says beside it that the view is partial.
      const foot = document.createElement("div"), legend = parts.at(-1)!;
      foot.className = "constellation-foot";
      if (legend !== frame) foot.append(parts.pop()!);
      foot.append(partial);
      parts.push(foot);
    }
    host.replaceChildren(...parts);
    // A path longer than its row scrolls sideways; it opens on its last step, the selection.
    trail.scrollLeft = trail.scrollWidth;

    // Fit the constellation to the space available, or apply the chosen zoom.
    // In the panel and in a card whose rows are set, the stage has a height of its own to fit to.
    const owner = (host.getRootNode() as ShadowRoot).host;
    const embedded = Boolean(owner?.hasAttribute("data-sized") || owner?.hasAttribute("data-embedded"));
    const unframed = () => {
      const room = unframedStage(), smallest = H * constellationFitFloor;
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
    const zoomSteps = constellationZoomSteps;
    // The bar follows the zoom: its middle control shows when the constellation is fitted, and says when
    // fitting leaves a part of the drawing out.
    const showBar = (scale: number, cut: boolean) => places.bar.show(m, layout, {
      out: () => zoomTo([...zoomSteps].reverse().find(step => step < current() - 0.01) ?? zoomSteps[0]),
      in: () => zoomTo(zoomSteps.find(step => step > current() + 0.01) ?? zoomSteps.at(-1)!),
      fit: () => zoomTo(null), fitted: this.zoom === null, note: cut ? o.partial_short : undefined,
      atLeast: scale <= zoomSteps[0] + 0.01, atMost: scale >= zoomSteps.at(-1)! - 0.01,
    }, places.full);
    const apply = () => {
      const scale = this.zoom ?? fitScale();
      // Fit leaves a part out once it stops at its floor, and on a narrow stage, where the drawing goes
      // on downwards. A drawing that fills its stage to the pixel is whole.
      const cut = this.zoom === null && (W * scale > view.clientWidth + 1 || H * scale > stageHeight() + 1);
      const scrolls = this.zoom !== null || vertical || cut;
      view.style.maxHeight = scrolls && !embedded ? unframed() + "px" : "";
      view.toggleAttribute("data-zoomed",scrolls);
      plane.style.transform = `scale(${scale})`;
      // Names keep their size on the screen however small the drawing gets (see the styles).
      plane.style.setProperty("--constellation-scale",String(scale));
      chart.style.width = W * scale + "px";
      chart.style.height = H * scale + "px";
      showBar(scale,cut);
      requestAnimationFrame(showEdges);
      return scale;
    };
    const zoomTo = (next: number | null, settled = true) => {
      this.zoom = next;
      const scale = apply();
      this.seen.scale = scale;
      if (settled) console.debug("[ha_network_center] Constellation zoom: fitted=%s, scale=%s", next === null, scale.toFixed(2));
    };
    const current = () => this.zoom ?? fitScale();
    // The pointer stays over the same point while zooming; scrolling stops at the
    // constellation's edges, so the network never leaves the frame.
    // No double-click shortcut: it is awkward on touch screens, and the Fit button always shows.
    bindGraphGestures(view,plane,current,zoomTo,zoomSteps[0],zoomSteps.at(-1)!);
    const scale = apply();
    // Room added before the first hub moves the whole drawing: the view follows it.
    const added = {along:(margin.along - this.margin.along) * scale, across:(margin.across - this.margin.across) * scale};
    this.margin = margin;
    if (previousView) {
      scroll[0] += vertical ? added.across : added.along;
      scroll[1] += vertical ? added.along : added.across;
    }
    openStageRoom(view,chart,places.covered);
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
    if (target && places.covered) {
      // The record stands over the drawing: it slides just enough for the equipment to stay in sight.
      this.heading = slideIntoSight(view,target,places.covered,still);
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
      try { this.draw(host,nodes,width,scope,config,badge,locale,inspect,move,redraw,places,attachWaiting); }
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
      // What had the focus may have left the drawing: it then goes to the control that shows it whole.
      (host.querySelector<HTMLElement>(key) ?? places.path.querySelector<HTMLElement>(key) ?? places.bar.control("fit"))?.focus({preventScroll:true});
    }
  }
}
