// The automatic layout of the network map (graph-layout.ts): the same network takes the same
// shape, every equipment has room, and what the reader placed stays there.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";

const quiet = {debug() {}, info() {}, warn() {}, error() {}};
const {GraphLayout} = runInNewContext(bundle + "\n({GraphLayout})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date, Math, console: quiet, document: {createElement: () => ({})}});

/** A router, its switches or access points, and the devices each of them carries. */
const network = (hubs, each) => [{id: "router", parent: null, hub: true},
  ...Array.from({length: hubs}, (_, hub) => [{id: "hub" + hub, parent: "router", hub: true},
    ...Array.from({length: each}, (_, device) => ({id: `d${hub}-${device}`, parent: "hub" + hub, hub: false}))]).flat()];
const settled = (members) => { const layout = new GraphLayout(); layout.take(members); layout.run(2000); return layout; };
const places = (layout) => [...layout.points.values()].map(({id, x, y}) => [id, Math.round(x * 100) / 100, Math.round(y * 100) / 100]);
const between = (layout, one, other) => { const a = layout.points.get(one), b = layout.points.get(other); return Math.hypot(a.x - b.x, a.y - b.y); };

test("the same network always takes the same shape, and everything has room", () => {
  const members = network(5, 9), layout = settled(members);
  assert.deepEqual(places(layout), places(settled(members)));
  assert.equal(layout.moving, false, "the layout comes to rest");
  const ids = [...layout.points.keys()];
  for (const [index, one] of ids.entries()) for (const other of ids.slice(index + 1))
    assert.ok(between(layout, one, other) > 24, `${one} covers ${other}`);
  for (const {id, parent} of members) if (parent) assert.ok(between(layout, id, parent) < 420, `${id} is far from ${parent}`);
});

test("trees without a link to each other, one equipment and none at all are laid out too", () => {
  const apart = settled([...network(1, 3), {id: "alone", parent: null, hub: false}, {id: "lost", parent: "unknown", hub: false}]);
  assert.ok(places(apart).flat().filter(value => typeof value === "number").every(Number.isFinite));
  assert.ok(between(apart, "alone", "lost") > 24);
  assert.deepEqual(places(settled([{id: "one", parent: null, hub: true}])), [["one", 0, 0]]);
  assert.equal(settled([]).points.size, 0);
});

test("two equipment at the same place part", () => {
  const layout = settled(network(1, 2));
  const [one, other] = [layout.points.get("d0-0"), layout.points.get("d0-1")];
  Object.assign(other, {x: one.x, y: one.y, fromX: one.x, fromY: one.y});
  layout.warm();
  layout.run(500);
  assert.ok(between(layout, "d0-0", "d0-1") > 24);
});

test("what the reader placed stays, the rest makes room, and nothing turns any more", () => {
  const layout = settled(network(3, 6)), held = layout.points.get("d1-2");
  Object.assign(held, {x: 500, y: -300, fromX: 500, fromY: -300, held: true});
  layout.warm();
  layout.run(500);
  layout.turn(400, 900);
  assert.deepEqual([held.x, held.y], [500, -300]);
  layout.release();
  layout.warm(0.6);
  layout.run(2000);
  assert.ok(between(layout, "d1-2", "hub1") < 420, "let go, it comes back beside its access point");
});

test("a device that arrives starts beside what it hangs from, and the others hardly move", () => {
  const members = network(3, 6), layout = settled(members), before = new Map(places(layout).map(([id, x, y]) => [id, [x, y]]));
  assert.equal(layout.take(members), false, "the same network is not laid out again");
  assert.equal(layout.take([...members, {id: "new", parent: "hub2", hub: false}]), true);
  assert.ok(between(layout, "new", "hub2") <= 61);
  layout.run(500);
  for (const [id, x, y] of places(layout)) if (before.has(id)) assert.ok(Math.hypot(x - before.get(id)[0], y - before.get(id)[1]) < 90, `${id} jumped`);
  layout.take(members.filter(({id}) => id !== "hub0" && !id.startsWith("d0")));
  assert.ok(!layout.points.has("hub0") && layout.points.has("hub1"), "what leaves the network leaves the map");
});

test("the network turns to fill the stage, by a whole turn of everything", () => {
  const chain = Array.from({length: 7}, (_, index) => ({id: "n" + index, parent: index ? "n" + (index - 1) : null, hub: true}));
  const layout = settled(chain), extent = () => { const at = [...layout.points.values()];
    return [Math.max(...at.map(p => p.x)) - Math.min(...at.map(p => p.x)), Math.max(...at.map(p => p.y)) - Math.min(...at.map(p => p.y))]; };
  const length = between(layout, "n0", "n6");
  layout.turn(390, 780);
  assert.ok(extent()[1] > extent()[0] * 1.5, "upright on a phone: " + extent());
  layout.turn(780, 390);
  assert.ok(extent()[0] > extent()[1] * 1.5, "lying down once it is turned: " + extent());
  assert.ok(Math.abs(between(layout, "n0", "n6") - length) < 0.01);
});

test("a very large network opens without holding the page", () => {
  const members = network(60, 16), layout = new GraphLayout(), start = performance.now();
  layout.take(members);
  assert.equal(layout.points.size, members.length);
  assert.ok(layout.moving, "the rest of the layout is done under the eyes of the reader");
  assert.ok(performance.now() - start < 1500, `${Math.round(performance.now() - start)} ms before the first drawing`);
  console.log(`Layout of ${members.length} equipment: ${Math.round(performance.now() - start)} ms before the first drawing`);
});
