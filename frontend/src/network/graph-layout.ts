// The automatic layout of the network map: every link is a spring, every equipment pushes the
// others away, and a light pull keeps the whole together. It knows nothing of the page, so it is
// tested alone; the same network always takes the same shape, since nothing in it is random.

interface GraphPoint {
  id: string;
  x: number;
  y: number;
  /** Where the point stood at the previous step: the difference is its speed. */
  fromX: number;
  fromY: number;
  /** How hard it pushes the others away: what carries equipment pushes more. */
  push: number;
  /** Held where it is by the reader, or by the finger that moves it. */
  held: boolean;
}

/** One equipment to lay out, and the one it hangs from. */
interface GraphMember { id: string; parent: string | null; hub: boolean }

const graphHubPush = 700, graphDevicePush = 300;
const graphLinkLength = 120;
const graphPull = 0.05;
// The heat of a layout that starts, of one that something disturbed, and the one it stops at.
const graphHeat = 0.6, graphWarmth = 0.25, graphCold = 0.01, graphCooling = 0.985;
// Pairs of equipment compared before the first drawing: a small network opens laid out, a very
// large one finishes under the eyes of the reader instead of holding the page.
const graphOpeningPairs = 4_000_000;

class GraphLayout {
  readonly points = new Map<string, GraphPoint>();
  private links: [GraphPoint, GraphPoint][] = [];
  private heat = 0;
  /** How hard each axis pulls back: a wide stage lets the network lie down, a tall one stand up. */
  private pull = {x: graphPull, y: graphPull};
  /** The shape of the tree laid out now: only another one is laid out again. */
  private shape = "";

  /** Whether equipment still moves by itself. */
  get moving() { return this.heat > graphCold; }

  /** Take the equipment to lay out: known ones keep their place, new ones start beside what they hang from. */
  take(members: GraphMember[]) {
    const shape = JSON.stringify(members.map(({id, parent, hub}) => [id, parent, hub]));
    if (shape === this.shape) return false;
    this.shape = shape;
    const present = new Map(members.map(member => [member.id, member]));
    for (const id of [...this.points.keys()]) if (!present.has(id)) this.points.delete(id);
    const first = !this.points.size;
    if (first) this.star(members, present);
    else members.forEach((member, index) => {
      if (this.points.has(member.id)) return;
      const beside = this.points.get(member.parent ?? "");
      this.put(member.id, (beside?.x ?? 0) + Math.cos(index) * graphLinkLength / 2, (beside?.y ?? 0) + Math.sin(index) * graphLinkLength / 2);
    });
    for (const member of members) this.points.get(member.id)!.push = member.hub ? graphHubPush : graphDevicePush;
    this.links = members.flatMap(member => {
      const parent = this.points.get(member.parent ?? "");
      return parent ? [[parent, this.points.get(member.id)!] as [GraphPoint, GraphPoint]] : [];
    });
    this.heat = first ? graphHeat : Math.max(this.heat, graphWarmth);
    if (first) this.run(Math.min(400, Math.max(20, Math.floor(graphOpeningPairs / (members.length ** 2 + 1)))));
    return true;
  }

  private put(id: string, x: number, y: number) {
    this.points.set(id, {id, x, y, fromX: x, fromY: y, push: graphDevicePush, held: false});
  }

  /** The first places: each tree is a star around the equipment that divides it best. */
  private star(members: GraphMember[], present: Map<string, GraphMember>) {
    const near = new Map<string, string[]>(members.map(member => [member.id, []]));
    for (const {id, parent} of members) if (parent !== null && present.has(parent)) {
      near.get(parent)!.push(id);
      near.get(id)!.push(parent);
    }
    const placed = new Set<string>();
    let trees = 0;
    for (const {id: start} of members) {
      if (placed.has(start)) continue;
      // The tree from any of its equipment, then the weight of each branch from its ends.
      const tree = [start], from = new Map<string, string | null>([[start, null]]);
      for (const id of tree) for (const next of near.get(id)!) if (!from.has(next)) { from.set(next, id); tree.push(next); }
      const weight = new Map<string, number>();
      for (const id of [...tree].reverse())
        weight.set(id, 1 + near.get(id)!.reduce((sum, next) => sum + (from.get(next) === id ? weight.get(next)! : 0), 0));
      const heaviest = (id: string) => Math.max(tree.length - weight.get(id)!, ...near.get(id)!.filter(next => from.get(next) === id).map(next => weight.get(next)!));
      const centre = tree.reduce((best, id) => heaviest(id) < heaviest(best) ? id : best, start);
      const turn = trees * 2.4, away = trees ? 260 + trees * 14 : 0;
      this.put(centre, Math.cos(turn) * away, Math.sin(turn) * away);
      placed.add(centre);
      // Each branch takes the angle its weight asks for.
      const size = (id: string, above: string): number => from.get(id) === above ? weight.get(id)! : tree.length - weight.get(above)!;
      const open: {id: string; above: string | null; start: number; span: number}[] = [{id: centre, above: null, start: 0, span: Math.PI * 2}];
      for (const {id, above, start: begin, span} of open) {
        const next = near.get(id)!.filter(other => other !== above), here = this.points.get(id)!;
        const total = next.reduce((sum, other) => sum + size(other, id), 0);
        let angle = begin;
        for (const other of next) {
          const part = span * size(other, id) / total, middle = angle + part / 2;
          this.put(other, here.x + Math.cos(middle) * graphLinkLength, here.y + Math.sin(middle) * graphLinkLength);
          placed.add(other);
          const fan = Math.max(part, Math.min(Math.PI, next.length === 1 ? Math.PI : part * 2));
          open.push({id: other, above: id, start: middle - fan / 2, span: fan});
          angle += part;
        }
      }
      trees++;
    }
  }

  /** Something moved, or was let go: the rest makes room for it. */
  warm(heat = graphWarmth) { this.heat = Math.max(this.heat, heat); }

  /** Stop where it is. */
  rest() {
    this.heat = 0;
    for (const point of this.points.values()) { point.fromX = point.x; point.fromY = point.y; }
  }

  /**
   * Turn the whole so that it fills a stage of these proportions as well as it can: a network
   * drawn lying down stands up on a phone. Nothing turns once the reader has placed something.
   */
  turn(width: number, height: number) {
    const points = [...this.points.values()];
    if (points.length < 2 || !width || !height || points.some(point => point.held)) return;
    let best = {angle: 0, zoom: 0};
    for (let step = 0; step < 24; step++) {
      const angle = step * Math.PI / 24, cos = Math.cos(angle), sin = Math.sin(angle);
      let left = Infinity, right = -Infinity, top = Infinity, bottom = -Infinity;
      for (const {x, y} of points) {
        const across = x * cos - y * sin, down = x * sin + y * cos;
        left = Math.min(left, across); right = Math.max(right, across);
        top = Math.min(top, down); bottom = Math.max(bottom, down);
      }
      const zoom = Math.min(width / (right - left + 1), height / (bottom - top + 1));
      // A small gain is not worth turning what the reader knows.
      if (zoom > best.zoom * 1.03) best = {angle, zoom};
    }
    if (!best.angle) return;
    const cos = Math.cos(best.angle), sin = Math.sin(best.angle);
    for (const point of points) {
      [point.x, point.y] = [point.x * cos - point.y * sin, point.x * sin + point.y * cos];
      [point.fromX, point.fromY] = [point.fromX * cos - point.fromY * sin, point.fromX * sin + point.fromY * cos];
    }
  }

  /** Take the proportions of the stage, and make room for them when they are others. */
  fill(width: number, height: number) {
    if (!width || !height) return;
    const ratio = Math.min(2.6, Math.max(1 / 2.6, width / height)), pull = {x: graphPull / ratio, y: graphPull * ratio};
    if (Math.abs(pull.x - this.pull.x) < graphPull * 0.04) return;
    this.pull = pull;
    if (this.points.size) this.warm(0.4);
  }

  /** Let every equipment the reader placed go again. */
  release() { for (const point of this.points.values()) point.held = false; }

  run(steps: number) { while (steps-- > 0 && this.moving) this.step(); }

  private step() {
    const points = [...this.points.values()], heat = this.heat;
    for (const [one, other] of this.links) {
      const dx = other.x - one.x, dy = other.y - one.y, length = Math.hypot(dx, dy) || 1;
      const pull = (length - graphLinkLength) / length * heat, share = other.push / (one.push + other.push);
      if (!one.held) { one.x += dx * pull * share; one.y += dy * pull * share; }
      if (!other.held) { other.x -= dx * pull * (1 - share); other.y -= dy * pull * (1 - share); }
    }
    for (const point of points) if (!point.held) { point.x -= point.x * this.pull.x * heat; point.y -= point.y * this.pull.y * heat; }
    for (let i = 0; i < points.length; i++) for (let j = i + 1; j < points.length; j++) {
      const one = points[i], other = points[j];
      let dx = other.x - one.x, dy = other.y - one.y;
      // Two equipment at the same place part along a direction of their own.
      if (!dx && !dy) { dx = Math.cos(i + j); dy = Math.sin(i + j); }
      // The push fades with the distance; close by, it is bounded so that nothing is thrown away.
      const apart = dx * dx + dy * dy, push = (one.push + other.push) / (apart > 100 ? apart : 100);
      // The place at the previous step moves the other way: the push becomes speed.
      if (!one.held) { one.fromX += dx * push; one.fromY += dy * push; }
      if (!other.held) { other.fromX -= dx * push; other.fromY -= dy * push; }
    }
    for (const point of points) {
      if (!point.held) {
        point.x += (point.x - point.fromX) * heat;
        point.y += (point.y - point.fromY) * heat;
      }
      point.fromX = point.x;
      point.fromY = point.y;
    }
    this.heat *= graphCooling;
  }
}
