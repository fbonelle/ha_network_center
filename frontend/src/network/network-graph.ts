// The network map: every equipment and its link, laid out by itself, that the reader moves and
// zooms with the fingers as on the maps of Home Assistant. An equipment is a button of the page, at
// its place on the screen: it keeps its size, its icon, the theme and the keyboard at every zoom.

/** What the map asks of the view that shows it. */
interface NetworkGraphHandlers {
  inspect(id: string): void;
  /** The medium of the effective link of an equipment. */
  medium(node: TopologyNode): string;
}

/** The equipment that have an icon and keep their name from afar: what carries others, and servers. */
const graphCarrierTypes = new Set(["internet", "gateway", "router", "switch", "access_point", "server", "observer"]);
const graphNearestZoom = 4, graphFarthestZoom = 0.15;
// Half the links of the map longer than this on the screen: every name has its place.
const graphNamesLength = 62;
// The shortest links Fit accepts: beyond, a part of a large network reads better than all of it.
const graphFitLength = 34;
// The height of a line of a name and its longest line, in sizes of its letters, and the room kept around it.
const graphNameLine = 1.3, graphNameLength = 14.6, graphNameGap = 3;
// Beyond this count of links, only those of the backbone are animated.
const graphLivelyLinks = 250;
// How far a pointer moves before it moves something: a finger is less precise than a mouse.
const graphDragStart = {mouse: 4, touch: 9};

/** An equipment on the map: its button, what it was drawn from, and where its name goes. */
interface GraphButton {
  button: HTMLButtonElement;
  key: string;
  hub: boolean;
  /** What a name is worth when two want the same place: the smaller first. */
  rank: number;
  width: number;
  lines: number;
  side: "left" | "right" | "above" | "below" | "";
}
interface GraphBox { left: number; right: number; top: number; bottom: number }

class NetworkGraph {
  /** The equipment whose record is open. */
  selected?: string;
  readonly element = document.createElement("div");
  private readonly stage = document.createElement("div");
  private readonly wires = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  private readonly plane = document.createElement("div");
  private readonly legend = document.createElement("div");
  /** The speeds of the cables drawn, with their colour. */
  private readonly speedKey = document.createElement("ul");
  private readonly layout = new GraphLayout();
  private readonly buttons = new Map<string, GraphButton>();
  /** The letters the names are written in, read from the page: a reader may ask for larger ones. */
  private letters = {size: 12, family: "sans-serif"};
  /** Measures the names without the page having to lay them out. */
  private readonly ruler = document.createElement("canvas").getContext?.("2d");
  /** The link of each equipment to its parent, and the light that runs along it while the link lives. */
  private readonly lines = new Map<string, {line: SVGLineElement; from: string; glow?: SVGLineElement}>();
  /** Where the origin of the layout stands on the screen, and how large the map is drawn. */
  private view = {x: 0, y: 0, zoom: 1};
  private size = {width: 0, height: 0};
  /** The reader moved or zoomed the map: it is no longer fitted by itself. */
  private moved = false;
  private automatic = true;
  private names = true;
  private readonly hidden = new Set<string>();
  private shown: TopologyNode[] = [];
  private brought?: string;
  // The width at the right of the stage under the record of the selection, and how far the map
  // slid to keep the equipment in sight: it slides back once the record closes.
  private covered = 0;
  private slid = 0;
  private searched = "";
  private frame = 0;
  private glide?: {from: {x: number; y: number; zoom: number}; to: {x: number; y: number; zoom: number}; start: number};
  private readonly sizing = new ResizeObserver(() => this.resize());
  private observed = false;
  private redraw: () => void = () => undefined;
  /** Shows the bar again as things stand, once a control of its own changed. */
  private showOwnBar?: () => void;

  constructor() {
    this.element.className = "graph-frame";
    this.stage.className = "graph-stage";
    this.stage.setAttribute("role", "group");
    this.wires.setAttribute("aria-hidden", "true");
    this.plane.className = "graph-plane";
    this.legend.className = "graph-legend";
    this.speedKey.className = "speed-key";
    this.legend.setAttribute("role", "group");
    this.stage.append(this.wires, this.plane);
    this.element.append(this.stage, this.legend);
    this.bindGestures();
  }

  /** The map left the page: nothing runs until it is drawn again. */
  disconnect() {
    cancelAnimationFrame(this.frame);
    this.frame = 0;
    this.sizing.disconnect();
    this.observed = false;
  }

  draw(host: HTMLElement, nodes: TopologyNode[], found: ReadonlySet<string> | null, search: string, config: CardOptions,
       locale: ReturnType<typeof topologyLocale>, handlers: NetworkGraphHandlers, places: DrawingPlaces, covered = places.covered) {
    const m = locale.messages;
    this.redraw = () => this.draw(host, nodes, found, search, config, locale, handlers, places, this.covered);
    if (this.element.parentElement !== host || host.childNodes.length !== 1) host.replaceChildren(this.element);
    this.stage.setAttribute("aria-label", m.network_graph);
    const children = topologyChildren(nodes);
    const carries = (node: TopologyNode) => children.has(node.node_id);
    this.renderLegend(nodes, m, locale.language, handlers, config.show_legend !== false);
    // What is hidden leaves the map with its links; what still carries something shown stays.
    const kept = new Set<string>();
    const keep = (node: TopologyNode): boolean => {
      const below = (children.get(node.node_id) ?? []).map(keep).some(Boolean);
      const group = this.group(node, handlers, carries(node));
      const stays = below || group === undefined || !this.hidden.has(group);
      if (stays) kept.add(node.node_id);
      return stays;
    };
    for (const top of children.get(null) ?? []) keep(top);
    const order = topologyOrder(children, locale.language, config.sort_by);
    this.shown = [];
    const walk = (node: TopologyNode) => {
      if (!kept.has(node.node_id)) return;
      this.shown.push(node);
      [...children.get(node.node_id) ?? []].sort(order).forEach(walk);
    };
    [...children.get(null) ?? []].sort(order).forEach(walk);

    const {fontSize, fontFamily} = getComputedStyle(this.stage);
    this.letters = {size: parseFloat(fontSize) || 12, family: fontFamily};
    const hub = (node: TopologyNode) => carries(node) || graphCarrierTypes.has(node.node_type ?? "device");
    this.layout.fill(this.stage.clientWidth, this.stage.clientHeight);
    const changed = this.layout.take(this.shown.map(node => ({id: node.node_id, hub: hub(node),
      parent: node.parent_id && kept.has(node.parent_id) ? node.parent_id : null})));
    if (changed && !this.automatic) this.layout.rest();
    if (changed && !this.moved) this.layout.turn(this.size.width, this.size.height);
    this.drawButtons(m, hub, found, handlers);
    this.drawLines(handlers, found);
    this.stage.toggleAttribute("data-searching", !!found);
    this.stage.toggleAttribute("data-names", this.names);
    this.showBar(m, places);
    if (!this.observed) {
      this.observed = true;
      this.sizing.observe(this.stage);
    }
    this.resize();
    this.cover(covered);
    // A search shows what it found, and a selection made elsewhere the equipment it names.
    if (found && search !== this.searched) this.bring([...found]);
    this.searched = found ? search : "";
    if (this.selected !== this.brought) {
      this.brought = this.selected;
      if (this.selected) this.bring([this.selected]);
    }
    this.wake();
  }

  /** What the legend can hide an equipment with: its link while it is there, else its state. */
  private group(node: TopologyNode, handlers: NetworkGraphHandlers, carries: boolean): string | undefined {
    if (node.node_id === "wan") return undefined;
    const status = node.effective_status ?? "unknown";
    if (status !== "online") return "state:" + status;
    return carries || graphCarrierTypes.has(node.node_type ?? "device") ? undefined : "link:" + handlers.medium(node);
  }

  private renderLegend(nodes: TopologyNode[], m: TopologyMessages, language: string, handlers: NetworkGraphHandlers, wanted: boolean) {
    const carriers = new Set(nodes.map(node => node.parent_id));
    const counts = new Map<string, number>();
    for (const node of nodes) {
      const group = this.group(node, handlers, carriers.has(node.node_id));
      if (group) counts.set(group, (counts.get(group) ?? 0) + 1);
    }
    const groups = [...["wired", "wifi", "mesh", "unknown"].map(link => ["link:" + link, m.link_options[link as "wired"]]),
      ...["offline", "unreachable", "unknown", "sleeping", "maintenance", "powered_off", "away"].map(status => ["state:" + status, m.statuses[status as "offline"]])]
      .filter(([group]) => counts.has(group));
    const speeds = wireSpeeds(nodes);
    this.legend.hidden = !wanted || !(groups.length || speeds.length);
    this.legend.setAttribute("aria-label", m.graph.show);
    const known = new Map([...this.legend.querySelectorAll<HTMLButtonElement>("button")].map(button => [button.dataset.group!, button]));
    groups.forEach(([group, label], index) => {
      let button = known.get(group);
      known.delete(group);
      if (!button) {
        button = document.createElement("button");
        button.type = "button";
        button.dataset.group = group;
        const swatch = document.createElement("i");
        const [kind, value] = group.split(":");
        swatch.className = "graph-swatch";
        swatch.dataset.health = kind === "state" ? value : "online";
        swatch.dataset.link = kind === "link" ? value : "";
        button.append(swatch, document.createElement("span"));
        button.onclick = () => {
          if (!this.hidden.delete(group)) this.hidden.add(group);
          console.debug("[ha_network_center] Network map legend: group=%s, shown=%s", group, !this.hidden.has(group));
          this.redraw();
        };
      }
      button.setAttribute("aria-pressed", String(!this.hidden.has(group)));
      const text = label + " · " + counts.get(group)!.toLocaleString(language);
      if (button.lastElementChild!.textContent !== text) button.lastElementChild!.textContent = text;
      if (this.legend.children[index] !== button) this.legend.insertBefore(button, this.legend.children[index] ?? null);
    });
    for (const button of known.values()) button.remove();
    this.speedKey.replaceChildren(...speeds.map(([speed, mbps]) => {
      const item = document.createElement("li"), sample = document.createElement("span");
      sample.className = "constellation-sample line speed";
      sample.dataset.speed = speed;
      item.append(sample, rateText(language, mbps));
      return item;
    }));
    if (this.legend.lastElementChild !== this.speedKey) this.legend.append(this.speedKey);
  }

  private drawButtons(m: TopologyMessages, hub: (node: TopologyNode) => boolean, found: ReadonlySet<string> | null, handlers: NetworkGraphHandlers) {
    const present = new Set(this.shown.map(node => node.node_id));
    for (const [id, {button}] of this.buttons) if (!present.has(id)) { button.remove(); this.buttons.delete(id); }
    this.shown.forEach((node, index) => {
      const id = node.node_id, carrier = hub(node), health = constellationState(node), medium = handlers.medium(node);
      const status = (id === "wan" ? m.wan_status[node.effective_status as keyof typeof m.wan_status]
        : m.statuses[node.effective_status as keyof typeof m.statuses]) ?? m.unknown;
      const room = node.organization?.area ?? "";
      const link = id === "wan" ? "" : m.link_options[medium as keyof typeof m.link_options] ?? "";
      const key = JSON.stringify([this.letters.size, node.name, room, carrier, health, medium, node.node_type, node.icon, status, link]);
      let held = this.buttons.get(id);
      if (!held) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "graph-node";
        button.dataset.mapKey = button.dataset.liveNode = id;
        button.onclick = () => handlers.inspect(id);
        held = {button, key: "", hub: carrier, rank: 0, width: 0, lines: 1, side: ""};
        this.buttons.set(id, held);
      }
      const {button} = held;
      if (held.key !== key) {
        held.key = key;
        button.dataset.kind = node.node_type ?? "device";
        button.dataset.health = health;
        button.dataset.link = medium;
        button.toggleAttribute("data-hub", carrier);
        held.hub = carrier;
        held.rank = ["offline", "unreachable"].includes(health) ? 1 : carrier ? 2 : 3;
        held.lines = room ? 2 : 1;
        held.width = Math.min(graphNameLength * this.letters.size, Math.max(this.measure(node.name, carrier), room ? this.measure(room, false) : 0));
        const dot = document.createElement("span"), label = document.createElement("span"), name = document.createElement("b");
        dot.className = "graph-dot";
        if (carrier) dot.append(equipmentIcon(node.node_type, node.icon));
        label.className = "graph-label";
        name.textContent = node.name;
        label.append(name);
        if (room) {
          const place = document.createElement("small");
          place.textContent = room;
          label.append(place);
        }
        button.replaceChildren(dot, label);
        button.setAttribute("aria-label", [node.name, status, link, room].filter(Boolean).join(" · "));
      }
      button.toggleAttribute("data-found", !!found?.has(id));
      if (id === this.selected) button.setAttribute("aria-current", "true");
      else button.removeAttribute("aria-current");
      // The keyboard follows the tree; a button already at its place is not moved, and keeps the focus.
      if (this.plane.children[index] !== button) this.plane.insertBefore(button, this.plane.children[index] ?? null);
    });
  }

  private measure(text: string, bold: boolean) {
    if (!this.ruler) return text.length * this.letters.size * 0.6;
    this.ruler.font = `${bold ? 600 : 400} ${this.letters.size}px ${this.letters.family}`;
    return this.ruler.measureText(text).width * 1.03;
  }

  private drawLines(handlers: NetworkGraphHandlers, found: ReadonlySet<string> | null) {
    const linked = new Map(this.shown.filter(node => node.parent_id && this.buttons.has(node.parent_id)).map(node => [node.node_id, node]));
    for (const [id, {line, glow}] of this.lines) if (!linked.has(id)) { line.remove(); glow?.remove(); this.lines.delete(id); }
    // Each moving link is painted again at every frame: a very large map only moves its backbone.
    const many = linked.size > graphLivelyLinks;
    this.stage.toggleAttribute("data-many", many);
    for (const [id, node] of linked) {
      let held = this.lines.get(id);
      if (!held) {
        const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
        line.dataset.linkNode = id;
        this.wires.append(line);
        held = {line, from: node.parent_id!};
        this.lines.set(id, held);
      }
      held.from = node.parent_id!;
      const {line} = held, medium = handlers.medium(node);
      line.setAttribute("class", "graph-wire");
      line.dataset.link = node.mapAssociation ? "estimated" : medium;
      line.dataset.speed = medium === "wired" ? wireSpeedClass(node.speed_mbps) : "";
      line.dataset.wireHealth = constellationState(node);
      line.toggleAttribute("data-found", !!found?.has(id));
      const lives = medium === "wired" && !node.mapAssociation && wireIsAlive(wireHealth(node)) && (!many || this.buttons.get(id)?.hub);
      if (!lives) {
        held.glow?.remove();
        held.glow = undefined;
        continue;
      }
      if (!held.glow) {
        held.glow = document.createElementNS("http://www.w3.org/2000/svg", "line");
        held.glow.setAttribute("class", "wire-glow");
        line.after(held.glow);
      }
      held.glow.dataset.speed = line.dataset.speed;
      held.glow.dataset.wireHealth = wireHealth(node);
      this.refreshTraffic(node);
    }
  }

  /** The light runs faster on a link whose measured traffic is higher. */
  refreshTraffic(node: TopologyNode) {
    const glow = this.lines.get(node.node_id)?.glow, active = (node.traffic_mbps ?? 0) > 0;
    glow?.toggleAttribute("data-active-link", active);
    glow?.style.setProperty("--traffic-period", active ? constellationFlowDuration(node) : "");
  }

  /** Shows or hides the names of the equipment. */
  showNames(names: boolean) {
    this.names = names;
    this.stage.toggleAttribute("data-names", names);
    this.showOwnBar?.();
  }

  /** The bar of the map: its automatic layout and, in a card, its names, which the display settings hold in the panel. */
  private showBar(m: TopologyMessages, places: DrawingPlaces) {
    this.showOwnBar = () => places.bar.show(m, [
      ...(places.panel ? [] : [{key: "names", icon: "mdi:format-letter-case", label: m.graph.names, pressed: this.names, run: () => this.showNames(!this.names)}]),
      {key: "physics", icon: "mdi:family-tree", label: m.graph.physics, pressed: this.automatic, run: () => {
        this.automatic = !this.automatic;
        this.layout.release();
        if (this.automatic) this.layout.warm(graphHeat);
        else this.layout.rest();
        console.debug("[ha_network_center] Network map: automatic layout=%s", this.automatic);
        this.showOwnBar?.();
        this.wake();
      }},
    ], {out: () => this.zoomBy(1 / 1.5), fit: () => this.showAll(), in: () => this.zoomBy(1.5)}, places.full);
    this.showOwnBar();
  }

  private get still() {
    return matchMedia("(prefers-reduced-motion: reduce)").matches
      || !!(this.element.getRootNode() as ShadowRoot).host?.hasAttribute("data-no-animation");
  }

  /** The stage took another size: a phone turned round, the whole screen, a record beside the map. */
  private resize() {
    const width = this.stage.clientWidth, height = this.stage.clientHeight;
    if (!width || !height || (width === this.size.width && height === this.size.height)) return;
    const {width: before, height: tall} = this.size;
    this.size = {width, height};
    if (this.moved && before) {
      // What stood in the middle is still there.
      this.view.x += (width - before) / 2;
      this.view.y += (height - tall) / 2;
    } else {
      // The network turns and takes the shape of its stage, as long as the reader has moved nothing.
      this.layout.turn(width, height);
      if (this.automatic) this.layout.fill(width, height);
      this.fit(false);
    }
    this.wake();
  }

  /** The median length of the links, before any zoom: it says how close the equipment are. */
  private spread() {
    const lengths = [...this.lines].flatMap(([id, {from}]) => {
      const one = this.layout.points.get(from), other = this.layout.points.get(id);
      return one && other ? [Math.hypot(one.x - other.x, one.y - other.y)] : [];
    }).sort((a, b) => a - b);
    return lengths[lengths.length >> 1] ?? graphLinkLength;
  }

  /** The view that shows these equipment, or all of them, whole on the stage. */
  private framing(ids?: string[]) {
    const framed = ids ?? [...this.layout.points.keys()], points = framed.flatMap(id => this.layout.points.get(id) ?? []);
    if (!points.length || !this.size.width) return undefined;
    const xs = points.map(point => point.x), ys = points.map(point => point.y);
    const left = Math.min(...xs), right = Math.max(...xs), top = Math.min(...ys), bottom = Math.max(...ys);
    // Clear of the names on each side. That of a carrier stands under it, centred: it is given its whole width.
    const {width, height} = this.size, side = width > 600 ? 74 : 44, margin = {left: side, right: side, top: 34, bottom: 44};
    const carriers = framed.flatMap(id => {
      const point = this.layout.points.get(id), held = this.buttons.get(id);
      return point && held?.hub ? [{x: point.x, half: held.width / 2 + graphNameGap}] : [];
    });
    let zoom = 1;
    // The room a name takes depends on the zoom, and the zoom on that room: a few rounds settle both.
    for (let round = 0; round < 4; round++) {
      zoom = Math.min(1.25, Math.max(graphFitLength / this.spread(), Math.min(
        Math.max(60, width - margin.left - margin.right) / (right - left || 1), Math.max(60, height - margin.top - margin.bottom) / (bottom - top || 1))));
      margin.left = Math.max(side, ...carriers.map(({x, half}) => half - (x - left) * zoom));
      margin.right = Math.max(side, ...carriers.map(({x, half}) => half - (right - x) * zoom));
    }
    return {zoom, x: (width + margin.left - margin.right) / 2 - (left + right) / 2 * zoom,
      y: (height + margin.top - margin.bottom) / 2 - (top + bottom) / 2 * zoom};
  }

  private fit(gently: boolean) {
    const to = this.framing();
    if (to) this.go({...to, x: to.x + this.slid}, gently);
  }

  /** The whole map again, its selection clear of its own record. */
  private showAll() {
    this.moved = false;
    this.slid = 0;
    this.fit(true);
    if (this.covered && this.selected) this.bring([this.selected]);
    this.wake();
  }

  /** What opens over the right side of the stage: the map slides back once it closes. */
  private cover(width: number) {
    if (width === this.covered) return;
    this.covered = width;
    if (width || !this.slid) return;
    const from = this.glide?.to ?? this.view, back = this.slid;
    this.slid = 0;
    this.go({...from, x: from.x - back}, true);
  }

  private go(to: {x: number; y: number; zoom: number}, gently: boolean) {
    if (gently && !this.still) this.glide = {from: {...this.view}, to, start: performance.now()};
    else {
      this.glide = undefined;
      this.view = to;
    }
  }

  /** Bring equipment in sight when none of them is: just clear of what covers the stage, or on the stage at all. */
  private bring(ids: string[]) {
    const view = this.glide?.to ?? this.view, room = this.size.width - this.covered;
    const places = ids.flatMap(id => {
      const point = this.layout.points.get(id);
      return point ? [{x: point.x * view.zoom + view.x, y: point.y * view.zoom + view.y}] : [];
    }).filter(({x, y}) => x > 20 && y > 20 && x < this.size.width - 20 && y < this.size.height - 20);
    if (places.some(({x}) => x < room - (this.covered ? 60 : 20))) return;
    if (places.length) {
      // On the stage, but under the record: the map slides just enough.
      const by = room - 76 - Math.min(...places.map(({x}) => x));
      this.slid += by;
      this.go({...view, x: view.x + by}, true);
      return;
    }
    const to = this.framing(ids.filter(id => this.layout.points.has(id)));
    if (!to) return;
    this.moved = true;
    this.slid = 0;
    const zoom = Math.min(to.zoom, Math.max(view.zoom, graphNamesLength / this.spread()));
    const middle = {x: (this.size.width / 2 - to.x) / to.zoom, y: (this.size.height / 2 - to.y) / to.zoom};
    this.go({zoom, x: room / 2 - middle.x * zoom, y: this.size.height / 2 - middle.y * zoom}, true);
  }

  /** Zoom around a point of the stage, or its middle: what stands there stays there. */
  private zoomBy(factor: number, x = this.size.width / 2, y = this.size.height / 2, gently = true) {
    const zoom = Math.min(graphNearestZoom, Math.max(graphFarthestZoom, this.view.zoom * factor)), ratio = zoom / this.view.zoom;
    this.moved = true;
    this.slid = 0;
    this.go({zoom, x: x - (x - this.view.x) * ratio, y: y - (y - this.view.y) * ratio}, gently);
    this.wake();
  }

  private wake() { this.frame ||= requestAnimationFrame(now => this.tick(now)); }

  private tick(now: number) {
    this.frame = 0;
    if (!this.element.isConnected || !this.size.width) return;
    let again = false;
    if (this.layout.moving && (this.automatic || this.dragged)) {
      // Without animations the map takes its place at once and is drawn when it is there.
      const steps = Math.max(1, Math.min(this.still ? 400 : 4, Math.floor(1_500_000 / (this.layout.points.size ** 2 + 1))));
      this.layout.run(steps);
      again = this.layout.moving;
      if (!this.moved && !this.dragged) this.fit(false);
      if (again && this.still && !this.dragged) { this.wake(); return; }
    }
    if (this.glide) {
      const part = Math.min(1, (now - this.glide.start) / 260), eased = 1 - (1 - part) ** 3, {from, to} = this.glide;
      const zoom = from.zoom * (to.zoom / from.zoom) ** eased;
      // The place and the zoom move together, so that the path is straight on the map.
      const along = to.zoom === from.zoom ? eased : (zoom - from.zoom) / (to.zoom - from.zoom);
      this.view = {zoom, x: from.x + (to.x - from.x) * along, y: from.y + (to.y - from.y) * along};
      if (part < 1) again = true;
      else this.glide = undefined;
    }
    this.paint();
    if (again) this.wake();
  }

  private paint() {
    const {x, y, zoom} = this.view;
    const on = (point: GraphPoint) => [point.x * zoom + x, point.y * zoom + y];
    for (const [id, {button}] of this.buttons) {
      const point = this.layout.points.get(id);
      if (!point) continue;
      const [left, top] = on(point);
      button.style.transform = `translate(${left.toFixed(1)}px,${top.toFixed(1)}px)`;
    }
    for (const [id, {line, from, glow}] of this.lines) {
      const one = this.layout.points.get(from), other = this.layout.points.get(id);
      if (!one || !other) continue;
      const [x1, y1] = on(one), [x2, y2] = on(other);
      for (const drawn of glow ? [line, glow] : [line]) {
        drawn.setAttribute("x1", x1.toFixed(1));
        drawn.setAttribute("y1", y1.toFixed(1));
        drawn.setAttribute("x2", x2.toFixed(1));
        drawn.setAttribute("y2", y2.toFixed(1));
      }
    }
    // An equipment grows less than the map does: close by it leaves room, from afar it stays readable.
    this.stage.style.setProperty("--graph-size", Math.min(1.5, Math.max(0.62, zoom ** 0.45)).toFixed(2));
    this.stage.toggleAttribute("data-near", zoom * this.spread() > graphNamesLength);
    this.placeNames();
  }

  /**
   * Give each name a side of its equipment where it covers nothing, away from the link that brings
   * it; one that has no room waits for a closer view. What carries others names itself below.
   */
  private placeNames() {
    const {x, y, zoom} = this.view, near = this.stage.hasAttribute("data-near");
    const grown = Number(this.stage.style.getPropertyValue("--graph-size")) || 1;
    const taken: GraphBox[] = [], dots: (GraphBox & {id: string; hub: boolean})[] = [];
    const covers = (one: GraphBox, other: GraphBox) => one.left < other.right && one.right > other.left && one.top < other.bottom && one.bottom > other.top;
    const placed: {id: string; held: GraphButton; left: number; top: number}[] = [];
    for (const [id, held] of this.buttons) {
      const point = this.layout.points.get(id);
      if (!point) continue;
      const left = point.x * zoom + x, top = point.y * zoom + y, radius = (held.hub ? 16 : 9) * grown;
      if (left < -80 || top < -40 || left > this.size.width + 80 || top > this.size.height + 40) continue;
      dots.push({id, hub: held.hub, left: left - radius, right: left + radius, top: top - radius, bottom: top + radius});
      placed.push({id, held, left, top});
    }
    const forced = (id: string, held: GraphButton) => id === this.selected || held.button.hasAttribute("data-found");
    placed.sort((a, b) => Number(forced(b.id, b.held)) - Number(forced(a.id, a.held)) || a.held.rank - b.held.rank);
    for (const {id, held, left, top} of placed) {
      const wanted = forced(id, held) || near || held.rank < 3;
      const height = graphNameLine * this.letters.size * (near || id === this.selected ? held.lines : 1), half = held.width / 2, radius = (held.hub ? 16 : 9) * grown + 4;
      const box = (side: string): GraphBox => side === "left" || side === "right"
        ? {left: side === "left" ? left - radius - held.width : left + radius, right: side === "left" ? left - radius : left + radius + held.width, top: top - height / 2, bottom: top + height / 2}
        : {left: left - half, right: left + half, top: side === "above" ? top - radius - height : top + radius, bottom: side === "above" ? top - radius : top + radius + height};
      const parent = this.layout.points.get(this.lines.get(id)?.from ?? "");
      const across = parent ? left - (parent.x * zoom + x) : 1;
      // The side changes for good reason only: a name does not jump while the map moves a little.
      const outward = Math.abs(across) < 10 && held.side ? held.side : across < 0 ? "left" : "right";
      const sides = held.hub ? ["below", "above", "right", "left"] : outward === "left" ? ["left", "right", "below", "above"] : ["right", "left", "below", "above"];
      let best: {side: string; cost: number; box: GraphBox} | undefined;
      if (wanted) for (const side of sides) {
        const place = box(side);
        const around = {left: place.left - graphNameGap, right: place.right + graphNameGap, top: place.top, bottom: place.bottom};
        let cost = taken.some(other => covers(around, other)) ? 100 : 0;
        // A name the edge of the stage would cut is not readable either.
        if (place.left < 0 || place.right > this.size.width || place.top < 0 || place.bottom > this.size.height) cost += 20;
        for (const dot of dots) if (dot.id !== id && covers(around, dot)) cost += dot.hub ? 20 : held.hub ? 1 : 20;
        if (!best || cost < best.cost) best = {side, cost, box: place};
        if (!cost) break;
      }
      const shown = !!best && (best.cost < 20 || forced(id, held));
      held.button.toggleAttribute("data-named", shown);
      if (!best || !shown) continue;
      taken.push(best.box);
      if (held.side !== best.side) held.button.dataset.side = held.side = best.side as GraphButton["side"];
    }
  }

  // The pointers on the stage: one moves the map or the equipment under it, two zoom.
  private readonly pointers = new Map<number, {x: number; y: number}>();
  private dragged?: GraphPoint;
  private press?: {x: number; y: number; id?: string; started: boolean; kind: "mouse" | "touch"};
  private pinch?: {spread: number; zoom: number; place: {x: number; y: number}};
  private tapped = {at: 0, x: 0, y: 0};
  /** The click that ends a gesture opens nothing. */
  private gesture = false;

  private at(event: {clientX: number; clientY: number}) {
    const box = this.stage.getBoundingClientRect();
    return {x: event.clientX - box.left, y: event.clientY - box.top};
  }

  private startPinch() {
    const [one, other] = [...this.pointers.values()], x = (one.x + other.x) / 2, y = (one.y + other.y) / 2;
    this.endDrag();
    this.press = undefined;
    this.glide = undefined;
    this.gesture = true;
    this.pinch = {spread: Math.max(1, Math.hypot(one.x - other.x, one.y - other.y)), zoom: this.view.zoom,
      place: {x: (x - this.view.x) / this.view.zoom, y: (y - this.view.y) / this.view.zoom}};
  }

  private endDrag() {
    if (!this.dragged) return;
    // An equipment the reader placed stays there; the others make room for it.
    this.dragged.held = this.automatic;
    this.dragged = undefined;
    if (!this.automatic) this.layout.rest();
    this.stage.removeAttribute("data-dragging");
  }

  private bindGestures() {
    const stage = this.stage;
    // What asks for an answer stands on the map of a narrow panel: pressing it moves nothing.
    const tool = (event: Event) => !!(event.target as Element).closest(".drawing-notice");
    stage.addEventListener("pointerdown", event => {
      if (tool(event) || (event.pointerType === "mouse" && event.button !== 0)) return;
      if (event.isPrimary) { this.pointers.clear(); this.pinch = undefined; this.gesture = false; }
      if (this.pointers.size === 2) return;
      const place = this.at(event);
      this.pointers.set(event.pointerId, place);
      if (this.pointers.size === 2) { this.startPinch(); return; }
      this.press = {...place, started: false, kind: event.pointerType === "mouse" ? "mouse" : "touch",
        id: (event.target as Element).closest<HTMLElement>(".graph-node")?.dataset.mapKey};
    });
    stage.addEventListener("pointermove", event => {
      const before = this.pointers.get(event.pointerId);
      if (!before) return;
      // A button let go beyond the window ends the move it had begun.
      if (event.pointerType === "mouse" && !event.buttons) { end(event); return; }
      const now = this.at(event);
      this.pointers.set(event.pointerId, now);
      if (this.pinch) {
        const [one, other] = [...this.pointers.values()];
        if (!other) return;
        const zoom = Math.min(graphNearestZoom, Math.max(graphFarthestZoom, this.pinch.zoom * Math.hypot(one.x - other.x, one.y - other.y) / this.pinch.spread));
        this.moved = true;
        this.slid = 0;
        this.view = {zoom, x: (one.x + other.x) / 2 - this.pinch.place.x * zoom, y: (one.y + other.y) / 2 - this.pinch.place.y * zoom};
        this.wake();
        return;
      }
      const press = this.press;
      if (!press) return;
      if (!press.started) {
        if (Math.hypot(now.x - press.x, now.y - press.y) < graphDragStart[press.kind]) return;
        press.started = this.gesture = true;
        this.glide = undefined;
        stage.setPointerCapture(event.pointerId);
        this.dragged = press.id ? this.layout.points.get(press.id) : undefined;
        stage.toggleAttribute("data-dragging", true);
        before.x = press.x;
        before.y = press.y;
      }
      this.moved = true;
      if (this.dragged) {
        const {x, y, zoom} = this.view;
        this.dragged.held = true;
        this.dragged.x = this.dragged.fromX = (now.x - x) / zoom;
        this.dragged.y = this.dragged.fromY = (now.y - y) / zoom;
        if (this.automatic) this.layout.warm();
      } else {
        this.slid = 0;
        this.view.x += now.x - before.x;
        this.view.y += now.y - before.y;
      }
      this.wake();
    });
    const end = (event: PointerEvent) => {
      if (!this.pointers.delete(event.pointerId)) return;
      if (this.pinch) {
        this.pinch = undefined;
        // The finger that stays goes on moving the map from where it is.
        const [left] = this.pointers.values();
        this.press = left ? {...left, started: true, kind: "touch"} : undefined;
        return;
      }
      const press = this.press;
      this.press = undefined;
      this.endDrag();
      stage.removeAttribute("data-dragging");
      if (event.type !== "pointerup" || !press || press.started || press.id) return;
      // Two quick taps beside the equipment zoom there: the same gesture with one finger.
      if (event.timeStamp - this.tapped.at < 320 && Math.hypot(press.x - this.tapped.x, press.y - this.tapped.y) < 30) {
        this.tapped.at = 0;
        this.zoomBy(1.8, press.x, press.y);
      } else this.tapped = {at: event.timeStamp, x: press.x, y: press.y};
    };
    stage.addEventListener("pointerup", end);
    stage.addEventListener("pointercancel", end);
    stage.addEventListener("click", event => {
      // A click of the keyboard ends no gesture.
      if (!this.gesture || !event.detail || tool(event)) return;
      this.gesture = false;
      event.preventDefault();
      event.stopPropagation();
    }, {capture: true});
    // The page neither scrolls nor zooms under the fingers that move the map.
    stage.addEventListener("touchmove", event => { if (event.cancelable) event.preventDefault(); }, {passive: false});
    stage.addEventListener("wheel", event => {
      if (!event.deltaY) return;
      // On a dashboard the wheel alone scrolls the page, as over every other card.
      const host = (this.element.getRootNode() as ShadowRoot).host;
      if (!(event.ctrlKey || event.metaKey) && !host?.hasAttribute("data-embedded") && !host?.hasAttribute("data-full-drawing")) return;
      event.preventDefault();
      const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? this.size.height : 1, place = this.at(event);
      this.zoomBy(Math.exp(-event.deltaY * unit * (event.ctrlKey ? .006 : .0016)), place.x, place.y, false);
    }, {passive: false});
    stage.addEventListener("keydown", event => this.key(event));
    // The links of the equipment under the pointer, or with the focus of the keyboard, stand out.
    const light = (id?: string) => this.light(id);
    stage.addEventListener("pointerover", event => {
      if (event.pointerType === "mouse" && !this.press) light((event.target as Element).closest<HTMLElement>(".graph-node")?.dataset.mapKey);
    });
    stage.addEventListener("pointerleave", () => light());
    stage.addEventListener("focusin", event => {
      const button = (event.target as Element).closest<HTMLElement>(".graph-node");
      if (!button?.matches(":focus-visible")) return;
      light(button.dataset.mapKey);
      this.bring([button.dataset.mapKey!]);
      this.wake();
    });
    stage.addEventListener("focusout", () => light());
  }

  private light(id?: string) {
    this.stage.toggleAttribute("data-lit", !!id);
    for (const [key, {line, from}] of this.lines) {
      const near = !!id && (key === id || from === id);
      line.toggleAttribute("data-lit", near);
    }
    const near = new Set(id ? [id, ...[...this.lines].flatMap(([key, {from}]) => key === id ? [from] : from === id ? [key] : [])] : []);
    for (const [key, {button}] of this.buttons) button.toggleAttribute("data-lit", near.has(key));
  }

  /** The keyboard: the arrows go to the nearest equipment that way, plus, minus and zero zoom and fit. */
  private key(event: KeyboardEvent) {
    if (event.altKey || event.ctrlKey || event.metaKey || (event.target as Element).closest(".drawing-notice")) return;
    const zoom = {"+": 1.4, "=": 1.4, "-": 1 / 1.4}[event.key];
    const way = {ArrowRight: [1, 0], ArrowLeft: [-1, 0], ArrowDown: [0, 1], ArrowUp: [0, -1]}[event.key];
    if (zoom) this.zoomBy(zoom);
    else if (event.key === "0") this.showAll();
    else if (way) {
      const from = this.layout.points.get((event.target as HTMLElement).dataset.mapKey ?? "");
      if (!from) return;
      let best: {id: string; far: number} | undefined;
      for (const point of this.layout.points.values()) {
        const dx = point.x - from.x, dy = point.y - from.y, along = dx * way[0] + dy * way[1], aside = Math.abs(dx * way[1] + dy * way[0]);
        if (point === from || along <= 0 || aside > along * 1.5) continue;
        if (!best || along + aside * 2 < best.far) best = {id: point.id, far: along + aside * 2};
      }
      if (best) this.buttons.get(best.id)?.button.focus({preventScroll: true});
    } else return;
    event.preventDefault();
  }
}
