// Where the hubs of the constellation stand, each with the rings of its devices. The backbone
// runs straight: what carries the most goes on ahead of its parent, and the hubs a parent leaves
// beside it stand on both sides, as near as their rings allow, away from the line of the others.
// The places of the devices on their rings, and the sides of the names, are decided here too.
// Pure functions: the drawing gives the size of each hub and of each name, and draws what they answer.

const constellationLeafRadius = 14;
// Largest ring radius, in layout pixels: with every device name shown, and to clear the name of its hub.
const constellationNamedRing = 220;

/** A box around the middle of a hub, along the backbone (`from`, `to`) and across it, grown by `round` on every side. */
type ConstellationPart = {from: number; to: number; top: number; bottom: number; round: number};
/** A hub as the layout sees it: a disc, its name where that one is wider, and the hubs it carries in the reader's order. */
interface ConstellationDisc { id: string; extent: number; name?: ConstellationPart; children: ConstellationDisc[]; }
/** Where a hub beside the backbone was put: its side, its lane from the backbone and how near to its parent. */
type ConstellationSide = {id: string; side: -1 | 1; lane: number; near: number};
/** What was decided for the hubs of one parent: the one that goes on ahead, then the others in the order they were put. */
type ConstellationChoice = {ahead?: string; beside: ConstellationSide[]};
/** The decisions of a whole drawing, kept so that a client that comes or goes never sends a hub to the other side. */
type ConstellationPlan = {key: string; choices: Map<string,ConstellationChoice>; fill: number};
/** Where a hub stands, with the extent of its rings. */
type ConstellationStand = {id: string; extent: number; along: number; across: number};
type ConstellationPlace = ConstellationStand & {parent?: string; parts: ConstellationPart[]};
type ConstellationRoom = {along: number; across: number};
interface ConstellationDrawing {
  places: Map<string,ConstellationPlace>;
  /** The length and the width of the whole, without a margin. */
  along: number;
  across: number;
  plan: ConstellationPlan;
}

// The room left between two rings along the backbone, and between a ring and the line it stands beside.
const constellationDiscGap = 20;
const constellationLaneGap = 10;
// How near to its parent a hub beside the backbone may stand, as a share of the room their two rings take.
const constellationNear = [0.35, 0.7, 1];
// Beyond this many hubs under one parent, one of these is tried: the drawing stays quick to compute.
const constellationManyHubs = 40;
// How much better another arrangement must be to replace the one the reader has in view.
const constellationPlanGain = 0.85;
/** How far an uplink runs along the backbone before it turns (`out`), and where it has turned (`into`), as shares of its length. */
type ConstellationBend = {out: number; into: number};
// It turns in the middle, else later, or stays along the backbone below the rings beside it, or sooner.
const constellationBends: ConstellationBend[] = [{out:0.5, into:0.5}, {out:0.75, into:0.75}, {out:1, into:0.6}, {out:0.3, into:0.3}];

/** A point of an uplink, between two hubs: it leaves the one and reaches the other along the backbone. */
function constellationWirePoint(from: ConstellationRoom, to: ConstellationRoom, {out, into}: ConstellationBend, part: number): ConstellationRoom {
  const rest = 1 - part, turn = 3 * part * rest * (rest * out + part * into);
  return {along:from.along + (to.along - from.along) * (turn + part ** 3), across:from.across + (to.across - from.across) * (3 * part ** 2 - 2 * part ** 3)};
}

/** How many rings an uplink crosses that are neither of its two ends. */
function constellationCrossings(from: ConstellationStand, to: ConstellationStand, bend: ConstellationBend, others: ConstellationStand[]) {
  const steps = Array.from({length:11}, (_,step) => constellationWirePoint(from,to,bend,(step + 1) / 12));
  let count = 0;
  for (const one of others) {
    if (one.id === from.id || one.id === to.id) continue;
    const reach = (one.extent - 4) ** 2;
    if (steps.some(({along, across}) => (along - one.along) ** 2 + (across - one.across) ** 2 < reach)) count++;
  }
  return count;
}

/** Where an uplink turns so as to cross the fewest rings. */
function constellationBend(from: ConstellationStand, to: ConstellationStand, others: ConstellationStand[]) {
  let best = constellationBends[0], fewest = Infinity;
  for (const bend of constellationBends) {
    const count = constellationCrossings(from,to,bend,others);
    if (count < fewest) { best = bend; fewest = count; }
    if (!count) break;
  }
  return {bend:best, crossed:fewest};
}

function constellationBounds(places: ConstellationPlace[]) {
  const box = {first:Infinity, last:-Infinity, top:Infinity, bottom:-Infinity};
  for (const {along, across, parts} of places) for (const {from, to, top, bottom, round} of parts) {
    box.first = Math.min(box.first,along + from - round);
    box.last = Math.max(box.last,along + to + round);
    box.top = Math.min(box.top,across + top - round);
    box.bottom = Math.max(box.bottom,across + bottom + round);
  }
  return box;
}

/** A branch moved to a row, `least` from its parent at the nearest, and as far along as the rings and the names of `others` push it. */
function constellationSlide(branch: ConstellationPlace[], others: ConstellationPlace[], least: number, row: number): ConstellationPlace[] {
  let at = least;
  for (let pushed = true; pushed;) {
    pushed = false;
    for (const one of others) for (const item of branch) for (const there of one.parts) for (const part of item.parts) {
      const apart = there.round + part.round + constellationLaneGap, across = item.across + row - one.across;
      const aside = Math.max(there.top - across - part.bottom,across + part.top - there.bottom,0);
      if (aside >= apart) continue;
      const reach = Math.sqrt(apart ** 2 - aside ** 2), along = at + item.along - one.along;
      if (along + part.to > there.from - reach + 0.5 && along + part.from < there.to + reach - 0.5) {
        at = one.along + there.to + reach - part.from - item.along;
        pushed = true;
      }
    }
  }
  return branch.map(item => ({...item, along:item.along + at, across:item.across + row}));
}

/** Lays one tree out around its top. What `kept` decided is followed; the rest is chosen for the room there is, and written in `choices`. */
function constellationTree(top: ConstellationDisc, room: ConstellationRoom, choices: Map<string,ConstellationChoice>, kept?: Map<string,ConstellationChoice>): ConstellationPlace[] {
  const weights = new Map<string,number>();
  const weigh = (hub: ConstellationDisc): number => {
    const weight = hub.children.reduce((sum,child) => sum + weigh(child),1);
    weights.set(hub.id,weight);
    return weight;
  };
  weigh(top);
  /**
   * How large a branch is for its room: 1 fills it. What it takes on one side of its line is there on
   * the other side too, since the line runs in the middle. A ring crossed by an uplink counts like a
   * seventh of the room, and a branch wider than the room for that much more: its sides would be cut.
   */
  const price = (places: ConstellationPlace[], crossed: number) => {
    const box = constellationBounds(places), along = (box.last - box.first) / room.along, across = 2 * Math.max(-box.top,box.bottom) / room.across;
    return Math.max(along,across) + 0.1 * (along + across) + 0.15 * crossed + 2 * Math.max(0,(box.bottom - box.top) / room.across - 1);
  };
  const lay = (hub: ConstellationDisc, parent?: string): ConstellationPlace[] => {
    const rings: ConstellationPart = {from:0, to:0, top:0, bottom:0, round:hub.extent};
    const own: ConstellationPlace = {id:hub.id, parent, extent:hub.extent, parts:hub.name ? [rings,hub.name] : [rings], along:0, across:0};
    if (!hub.children.length) return [own];
    const branches = new Map(hub.children.map(child => [child.id,lay(child,hub.id)]));
    const least = (child: ConstellationDisc) => hub.extent + child.extent + constellationDiscGap;
    const byId = new Map(hub.children.map(child => [child.id,child]));
    type State = {places: ConstellationPlace[]; edges: {side: number; edge: number}[]; roots: ConstellationPlace[]; crossed: number};
    /** The branch joins the others: its uplink against their rings, and its rings against their uplinks. */
    const join = (state: State, branch: ConstellationPlace[], edges = state.edges): State => ({
      places:[...state.places,...branch], edges, roots:[...state.roots,branch[0]],
      crossed:state.crossed + constellationBend(own,branch[0],[...state.places,...branch]).crossed
        + state.roots.reduce((sum,root) => sum + constellationBend(own,root,branch).crossed,0)});
    const beside = (state: State, {id, side, lane, near}: ConstellationSide): State => {
      const branch = branches.get(id)!, box = constellationBounds(branch), reach = side < 0 ? box.bottom : -box.top;
      const edges = state.edges.filter(item => item.side === side).map(item => item.edge).sort((one,other) => one - other);
      const row = (lane ? edges[Math.min(lane,edges.length) - 1] ?? 0 : 0) + reach + constellationLaneGap;
      const placed = constellationSlide(branch,state.places,least(byId.get(id)!) * near,side * row);
      return join(state,placed,[...state.edges,{side, edge:row + (side < 0 ? -box.top : box.bottom)}]);
    };
    const finish = (state: State, ahead?: ConstellationDisc): State => ahead
      ? join(state,constellationSlide(branches.get(ahead.id)!,state.places,least(ahead),0)) : state;
    const cost = (state: State) => price(state.places,state.crossed);
    const start: State = {places:[own], edges:[], roots:[], crossed:0};
    const former = kept?.get(hub.id);
    if (former) {
      choices.set(hub.id,former);
      return finish(former.beside.reduce(beside,start),former.ahead ? byId.get(former.ahead) : undefined).places;
    }
    // What goes on ahead is the branch that carries the most. Hubs that carry none are alike: one of
    // them goes on when that makes a better drawing than all of them beside the line.
    const heaviest = hub.children.reduce((one,other) => weights.get(other.id)! > weights.get(one.id)! ? other : one);
    const tries = heaviest.children.length || hub.children.length === 1 ? [heaviest] : [undefined,heaviest];
    let best: {state: State; cost: number; choice: ConstellationChoice} | undefined;
    for (const ahead of tries) {
      const rest = hub.children.filter(child => child !== ahead).sort((one,other) => weights.get(other.id)! - weights.get(one.id)! || other.extent - one.extent);
      let state = start;
      const choice: ConstellationChoice = {ahead:ahead?.id, beside:[]};
      for (const child of rest) {
        let found: {state: State; cost: number; place: ConstellationSide} | undefined;
        for (const side of [-1,1] as const) {
          const lanes = state.edges.filter(item => item.side === side).length;
          // Beside the line, just beyond the nearest hub of that side, or beyond them all.
          for (const lane of new Set([0,Math.min(1,lanes),lanes])) for (const near of hub.children.length > constellationManyHubs ? [constellationNear[1]] : constellationNear) {
            const place: ConstellationSide = {id:child.id, side, lane, near}, tried = beside(state,place), total = cost(finish(tried,ahead));
            if (!found || total < found.cost - 0.002) found = {state:tried, cost:total, place};
          }
        }
        state = found!.state;
        choice.beside.push(found!.place);
      }
      const whole = finish(state,ahead), total = cost(whole);
      if (!best || total < best.cost - 0.002) best = {state:whole, cost:total, choice};
    }
    choices.set(hub.id,best!.choice);
    return best!.state.places;
  };
  return lay(top);
}

/**
 * Lays the constellation out in the room of its stage: `along` the backbone and `across` it, in the
 * units of the drawing. `former` is the plan of the drawing in view, followed for the same hubs as
 * long as it fits, or as no other is clearly better: the hubs then stay on their sides.
 */
function layoutConstellation(forest: ConstellationDisc[], room: ConstellationRoom, former?: ConstellationPlan): ConstellationDrawing {
  const structure: string[] = [];
  const walk = (hub: ConstellationDisc, parent: string) => { structure.push(parent + ">" + hub.id); hub.children.forEach(child => walk(child,hub.id)); };
  forest.forEach(hub => walk(hub,""));
  const key = structure.sort().join("\n");
  const draw = (kept?: Map<string,ConstellationChoice>) => {
    const choices = new Map<string,ConstellationChoice>(), places = new Map<string,ConstellationPlace>();
    const trees = forest.map(tree => { const items = constellationTree(tree,room,choices,kept); return {items, box:constellationBounds(items)}; });
    // The trees without a link to each other stand under the first one, side by side while its length allows.
    const longest = Math.max(...trees.map(({box}) => box.last - box.first));
    let along = 0, across = 0, high = 0, length = 0;
    trees.forEach(({items, box},index) => {
      const long = box.last - box.first, tall = box.bottom - box.top;
      if (index && (index === 1 || along + long > longest)) { across += high + constellationDiscGap * 2; along = high = 0; }
      for (const item of items) places.set(item.id,{...item, along:item.along - box.first + along, across:item.across - box.top + across});
      length = Math.max(length,along + long);
      along += long + constellationDiscGap;
      high = Math.max(high,tall);
    });
    const size = {along:length, across:across + high};
    return {places, ...size, plan:{key, choices, fill:Math.max(size.along / room.along,size.across / room.across)}};
  };
  if (former?.key !== key) return draw();
  // The hubs in view stay on their sides while the drawing holds in its room, or, for one that never
  // did, while it is hardly larger than when it was chosen.
  const same = draw(former.choices), {fill} = same.plan;
  if (fill <= 1) return same;
  if (former.fill > 1 && fill * constellationPlanGain <= former.fill) { same.plan.fill = former.fill; return same; }
  const other = draw();
  return other.plan.fill <= 1 || other.plan.fill < fill * constellationPlanGain ? other : same;
}

// The names. Those of the hubs hang below them; the name of a device in trouble takes the side
// that is free, so that a failure moves nothing on the drawing.
type ConstellationBox = {left: number; top: number; right: number; bottom: number};
type ConstellationSize = {width: number; height: number};
/** What stands on the drawing: the icons, as discs, and the names and figures, as boxes. */
interface ConstellationTaken { discs: {x: number; y: number; r: number}[]; boxes: ConstellationBox[]; }
const constellationNameSides = ["below", "above", "right", "left"] as const;
type ConstellationNameSide = typeof constellationNameSides[number];
// How far outside the rings of its hub a name may be written.
const constellationNameReach = 60;
// The room between an icon and its name, and the least a name keeps from any other icon.
const constellationNameGap = 3;
const constellationNameClearance = 2;

/** The box of the name of an icon of radius `r` standing at `x`, `y`. */
function constellationNameBox(x: number, y: number, r: number, {width, height}: ConstellationSize, side: ConstellationNameSide): ConstellationBox {
  const off = r + constellationNameGap;
  const left = side === "right" ? x + off : side === "left" ? x - off - width : x - width / 2;
  const top = side === "below" ? y + off : side === "above" ? y - off - height : y - height / 2;
  return {left, top, right:left + width, bottom:top + height};
}

/** Whether an icon keeps clear of a box. Asked for every icon of a drawing at each try of a name: no square root here. */
function constellationApart({left, top, right, bottom}: ConstellationBox, {x, y, r}: ConstellationTaken["discs"][number], room: number): boolean {
  const aside = Math.max(left - x,x - right,0), over = Math.max(top - y,y - bottom,0);
  return aside * aside + over * over >= (r + room) * (r + room);
}

/** What stands in a part of the drawing: a large network is searched around one hub at a time. */
const constellationAround = ({discs, boxes}: ConstellationTaken, {left, top, right, bottom}: ConstellationBox): ConstellationTaken => ({
  discs:discs.filter(({x, y, r}) => x + r > left && x - r < right && y + r > top && y - r < bottom),
  boxes:boxes.filter(box => box.right > left && box.left < right && box.bottom > top && box.top < bottom)});

/** Whether nothing stands under a box. */
function constellationBoxFree(one: ConstellationBox, taken: ConstellationTaken): boolean {
  const {left, top, right, bottom} = one;
  return taken.discs.every(disc => constellationApart(one,disc,constellationNameClearance))
    && taken.boxes.every(box => right <= box.left || box.right <= left || bottom <= box.top || box.bottom <= top);
}

/** The first answer among those tried in turn. */
function firstOf<Try, Answer>(tries: Try[], answer: (one: Try) => Answer | undefined): Answer | undefined {
  for (const one of tries) { const found = answer(one); if (found) return found; }
  return undefined;
}

const constellationInside = (box: ConstellationBox, bounds: ConstellationBox) =>
  box.left >= bounds.left && box.right <= bounds.right && box.top >= bounds.top && box.bottom <= bounds.bottom;

/**
 * The free side of an icon for its name, the one that points away from its hub first; none when each
 * side would cover something. At the edge of the drawing, a name above or below its icon moves by
 * `shift` along it rather than being cut.
 */
function constellationNameSide(at: {x: number; y: number}, r: number, size: ConstellationSize, away: {x: number; y: number}, taken: ConstellationTaken, bounds: ConstellationBox) {
  const lean = {below:away.y, above:-away.y, right:away.x, left:-away.x};
  for (const side of [...constellationNameSides].sort((one,other) => lean[other] - lean[one])) {
    const box = constellationNameBox(at.x,at.y,r,size,side), most = side === "below" || side === "above" ? Math.max(0,size.width / 2 - r) : 0;
    const shift = Math.max(-most,Math.min(most,Math.max(bounds.left - box.left,0) + Math.min(bounds.right - box.right,0)));
    const moved = {...box, left:box.left + shift, right:box.right + shift};
    if (constellationInside(moved,bounds) && constellationBoxFree(moved,taken)) return {side, shift, box:moved};
  }
  return undefined;
}

/** A free place for a name outside the rings of its hub, on the side of its device, as near as it can be to its direction. */
function constellationNameOutside(centre: {x: number; y: number}, extent: number, {width, height}: ConstellationSize, angle: number, taken: ConstellationTaken, bounds: ConstellationBox) {
  for (const further of [0,constellationNameReach / 2,constellationNameReach]) for (let step = 0; step <= 12; step++) {
    const turned = angle + (step % 2 ? 1 : -1) * Math.ceil(step / 2) * Math.PI / 12, cos = Math.cos(turned), sin = Math.sin(turned);
    const reach = extent + further + Math.abs(cos) * width / 2 + Math.abs(sin) * height / 2, x = centre.x + reach * cos, y = centre.y + reach * sin;
    const box = {left:x - width / 2, top:y - height / 2, right:x + width / 2, bottom:y + height / 2};
    if (constellationInside(box,bounds) && constellationBoxFree(box,taken)) return box;
  }
  return undefined;
}

// How much of a ring its two sides keep free, in layout pixels, for the backbone that crosses it there.
const constellationRingPassage = 18;
// The least from one device of a ring to the next: their touch targets then never overlap.
const constellationRingStep = 36;
// The room a device of a ring keeps from the name of its hub, and how much a ring may grow for its devices to stand off the backbone.
const constellationRingClearance = 4;
const constellationRingGrowth = 16;

/** The angles of the places of a ring, from its top and clockwise: they leave its two sides, or its top and bottom when `vertical`, to the backbone. */
function constellationRingAngles(slots: number, radius: number, turn: number, vertical: boolean): number[] {
  const quarter = vertical ? Math.PI / 2 : 0, free = slots < 5 ? 0 : Math.asin(Math.min(0.6,constellationRingPassage / radius));
  return Array.from({length:slots}, (_,slot) => {
    const angle = -Math.PI / 2 + turn + slot * 2 * Math.PI / slots;
    if (!free) return angle;
    const from = Math.atan2(Math.sin(angle + quarter),Math.cos(angle + quarter));
    return (from < 0 ? -1 : 1) * (free + Math.abs(from) * (Math.PI - 2 * free) / Math.PI) - quarter;
  });
}

/**
 * The places of a ring of devices: the turn that keeps them off the backbone and off the name of
 * their hub, on a ring hardly larger if need be, else on the smallest one that leaves the name clear.
 * A ring whose `turn` is given keeps it, with its places evenly spread.
 */
function constellationRingPlaces(slots: number, smallest: number, vertical: boolean, name?: ConstellationBox, turn?: number) {
  // The devices of a full ring give up two passages: it grows by as much for them to keep their distance.
  const least = turn !== undefined || slots < 5 ? smallest : Math.max(smallest,(slots * constellationRingStep + 4 * constellationRingPassage) / (2 * Math.PI));
  const leaf = constellationLeafRadius, away = (angle: number) => Math.abs(vertical ? Math.cos(angle) : Math.sin(angle));
  const at = (radius: number, angle: number) => ({x:radius * Math.cos(angle), y:radius * Math.sin(angle), r:leaf});
  const clear = (radius: number, angles: number[]) => !name || angles.every(angle => constellationApart(name,at(radius,angle),constellationRingClearance));
  const off = (radius: number, angles: number[]) => angles.every(angle => away(angle) * radius >= leaf + constellationNameClearance);
  const tries = (radius: number) => turn !== undefined ? [constellationRingAngles(slots,Infinity,turn,vertical)]
    : Array.from({length:8}, (_,part) => constellationRingAngles(slots,radius,part * Math.PI / 4 / slots,vertical))
      .map(angles => ({angles, room:Math.round(20 * Math.min(...angles.map(away)))}))
      .sort((one,other) => other.room - one.room).map(({angles}) => angles);
  if (turn === undefined) for (let radius = least; radius <= least + constellationRingGrowth; radius += 2) {
    const angles = tries(radius).find(one => clear(radius,one) && off(radius,one));
    if (angles) return {radius, angles};
  }
  for (let radius = least; radius < Math.max(least,constellationNamedRing) + 2; radius += 2) {
    const angles = tries(radius).find(one => clear(radius,one));
    if (angles) return {radius, angles};
  }
  return {radius:least, angles:tries(least)[0]};
}
