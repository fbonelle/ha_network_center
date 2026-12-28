// Where the hubs, the devices and the names of the constellation stand (constellation-layout.ts):
// a straight backbone, rings that never overlap, and a drawing a failure does not move.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";

const quiet = {debug() {}, info() {}, warn() {}, error() {}};
const {layoutConstellation, constellationBend, constellationWirePoint, constellationRingPlaces, constellationNameBox, constellationNameSide, constellationNameOutside, constellationApart} = runInNewContext(bundle +
  "\n({layoutConstellation, constellationBend, constellationWirePoint, constellationRingPlaces, constellationNameBox, constellationNameSide, constellationNameOutside, constellationApart})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date, Math, console: quiet, document: {createElement: () => ({})}});

const room = {along: 1900, across: 700};
const hub = (id, extent, ...children) => ({id, extent, children});
/** A hub whose name, below its icon, is wider than its rings; it runs across the backbone on an upright drawing. */
const named = (id, extent, width, upright, ...children) => ({...hub(id, extent, ...children),
  name: upright ? {from: 27, to: 55, top: -width / 2, bottom: width / 2, round: 0} : {from: -width / 2, to: width / 2, top: 27, bottom: 55, round: 0}});
/** A home: the Internet, a box, a router, then three switches in a row, each with an access point or two beside it. */
const home = (size = 70) => [hub("internet", 50, hub("box", 80, hub("repeater", 80), hub("router", 90,
  hub("first", 70, hub("upstairs", 90), hub("cellar", 60),
    hub("second", 70, hub("lounge", size), hub("things", 70), hub("third", 70, hub("cave", 70)))))))];
const at = (drawing, id) => drawing.places.get(id);
const apart = (drawing) => {
  const places = [...drawing.places.values()];
  for (const [index, one] of places.entries()) for (const other of places.slice(index + 1))
    assert.ok(Math.hypot(one.along - other.along, one.across - other.across) >= one.extent + other.extent - 1, `${one.id} overlaps ${other.id}`);
  for (const {id, along, across, extent} of places) assert.ok(along - extent >= -0.01 && across - extent >= -0.01 &&
    along + extent <= drawing.along + 0.01 && across + extent <= drawing.across + 0.01, `${id} leaves the drawing`);
  // The names wider than their rings: over no ring, over no other name, and in the drawing.
  const names = places.flatMap(({id, along, across, parts}) => parts.slice(1).map(({from, to, top, bottom}) => ({id, from: along + from, to: along + to, top: across + top, bottom: across + bottom})));
  for (const name of names) {
    assert.ok(name.from >= -0.01 && name.top >= -0.01 && name.to <= drawing.along + 0.01 && name.bottom <= drawing.across + 0.01, `the name of ${name.id} leaves the drawing`);
    for (const {id, along, across, extent} of places) if (id !== name.id) assert.ok(
      Math.hypot(Math.max(name.from - along, along - name.to, 0), Math.max(name.top - across, across - name.bottom, 0)) >= extent, `the name of ${name.id} covers ${id}`);
    for (const other of names) if (other.id !== name.id) assert.ok(name.to <= other.from || other.to <= name.from || name.bottom <= other.top || other.bottom <= name.top, `the names of ${name.id} and ${other.id} overlap`);
  }
};
const sides = (drawing) => Object.fromEntries([...drawing.places.values()].map(({id, across}) => [id, Math.sign(Math.round(across - at(drawing, "internet").across))]));

test("the backbone runs straight, with the other hubs on both sides of it", () => {
  const drawing = layoutConstellation(home(), room), line = ["internet", "box", "router", "first", "second", "third", "cave"];
  assert.equal(new Set(line.map(id => Math.round(at(drawing, id).across))).size, 1, "what carries the most goes on ahead");
  assert.deepEqual(line.map(id => at(drawing, id).along), line.map(id => at(drawing, id).along).toSorted((one, other) => one - other));
  const beside = ["repeater", "upstairs", "cellar", "lounge", "things"].map(id => sides(drawing)[id]);
  assert.ok(beside.every(Boolean) && beside.includes(1) && beside.includes(-1), "both sides are used: " + beside);
  assert.ok(drawing.along <= room.along && drawing.across <= room.across, `the home holds in its room: ${drawing.along} × ${drawing.across}`);
  apart(drawing);
});

test("networks of every shape: no ring over another, each in the drawing", () => {
  let seed = 7;
  const random = () => (seed = seed * 48271 % 2147483647) / 2147483647;
  for (let network = 0; network < 60; network++) {
    let count = 0;
    const upright = random() < 0.5, grow = (depth) => {
      const id = "h" + count++, extent = 40 + Math.round(random() * 100), width = 60 + Math.round(random() * 190);
      const below = Array.from({length: depth ? Math.floor(random() * 5) : 0}, () => grow(depth - 1));
      return Math.hypot(width / 2, 55) > extent ? named(id, extent, width, upright, ...below) : hub(id, extent, ...below);
    };
    const forest = Array.from({length: 1 + Math.floor(random() * 3)}, () => grow(3));
    const drawing = layoutConstellation(forest, random() < 0.5 ? room : {along: 1500, across: 480});
    assert.equal(drawing.places.size, count);
    apart(drawing);
  }
  // A single hub, a long chain, and many hubs on one.
  apart(layoutConstellation([hub("alone", 60)], room));
  apart(layoutConstellation([Array.from({length: 40}).reduce((below, _, index) => hub("c" + index, 60, ...below ? [below] : []), undefined)], room));
  apart(layoutConstellation([hub("router", 90, ...Array.from({length: 60}, (_, index) => hub("h" + index, 50 + index % 40)))], room));
});

test("an uplink goes round the rings that stand on its way", () => {
  // A router with five access points alike, the case where hubs hide one another the most.
  const drawing = layoutConstellation([hub("internet", 50, hub("router", 90, ...["one", "two", "three", "four", "five"].map(id => hub(id, 100))))], {along: 1700, across: 560});
  const places = [...drawing.places.values()], router = at(drawing, "router");
  for (const id of ["one", "two", "three", "four", "five"]) assert.equal(constellationBend(router, at(drawing, id), places).crossed, 0, id + " is reached through another ring");
  const {bend} = constellationBend(router, at(drawing, "one"), places);
  assert.deepEqual([constellationWirePoint(router, at(drawing, "one"), bend, 0), constellationWirePoint(router, at(drawing, "one"), bend, 1)].map(({along, across}) => [along, across]),
    [router, at(drawing, "one")].map(({along, across}) => [along, across]));
});

test("a client that comes or goes sends no hub to the other side; another hub, or a much smaller room, lays the drawing out again", () => {
  const drawing = layoutConstellation(home(), room);
  for (const size of [60, 80, 100]) assert.deepEqual(sides(layoutConstellation(home(size), room, drawing.plan)), sides(drawing));
  const other = home();
  other[0].children[0].children.push(hub("new", 60));
  assert.ok(layoutConstellation(other, room, drawing.plan).places.has("new"));
  // The plan of a wide stage is given up on a stage where another one is clearly better, and only then.
  const five = [hub("router", 90, ...["one", "two", "three", "four", "five"].map(id => hub(id, 100)))];
  const wide = layoutConstellation(five, {along: 2600, across: 420}), narrow = {along: 600, across: 1400};
  const kept = layoutConstellation(five, narrow, wide.plan), fresh = layoutConstellation(five, narrow);
  assert.equal(kept.plan.fill, fresh.plan.fill);
  assert.ok(fresh.plan.fill < Math.max(wide.along / narrow.along, wide.across / narrow.across));
});

test("a name wider than its rings keeps its room, and costs none along the backbone where it holds between two hubs", () => {
  const chain = (make) => [make("one", make("two", make("three")))];
  const bare = layoutConstellation(chain((id, ...children) => hub(id, 60, ...children)), room);
  const short = layoutConstellation(chain((id, ...children) => named(id, 60, 125, false, ...children)), room);
  assert.equal(short.along, bare.along + 5, "a name that holds beside its neighbours parts nothing: it only passes the two ends");
  const long = layoutConstellation(chain((id, ...children) => named(id, 60, 240, false, ...children)), room);
  assert.equal(at(long, "two").along - at(long, "one").along, 250, "two long names stand side by side");
  for (const drawing of [bare, short, long]) apart(drawing);
});

test("trees without a link to each other stand one under the other", () => {
  const drawing = layoutConstellation([...home(), hub("lost", 60), hub("found", 60)], room);
  apart(drawing);
  assert.ok(at(drawing, "lost").across > at(drawing, "things").across && at(drawing, "found").across === at(drawing, "lost").across);
});

test("the devices of a ring leave the backbone and the name of their hub alone", () => {
  const name = constellationNameBox(0, 0, 24, {width: 120, height: 24}, "below");
  for (const vertical of [false, true]) for (const slots of [1, 2, 3, 5, 6, 9, 16]) {
    const {radius, angles} = constellationRingPlaces(slots, 58, vertical, name);
    assert.equal(angles.length, slots);
    for (const angle of angles) {
      const x = radius * Math.cos(angle), y = radius * Math.sin(angle);
      assert.ok(constellationApart(name, {x, y, r: 14}, 4), `${slots} devices: one covers the name`);
      assert.ok(Math.abs(vertical ? x : y) >= 15.9, `${slots} devices${vertical ? ", upright" : ""}: one stands on the backbone`);
    }
    const around = angles.map(angle => (angle + 4 * Math.PI) % (2 * Math.PI)).toSorted((one, other) => one - other);
    for (const [index, angle] of around.entries()) if (index) assert.ok((angle - around[index - 1]) * radius > 35.9, `${slots} devices: two of them stand too close`);
  }
  // A ring whose turn is given spreads its places evenly.
  const {angles} = constellationRingPlaces(8, 90, false, undefined, Math.PI / 8);
  for (const [index, angle] of angles.entries()) assert.ok(Math.abs(angle - (-Math.PI / 2 + Math.PI / 8 + index * Math.PI / 4)) < 1e-9);
});

test("a name takes the free side of its icon, away from its hub first, and none when each would cover something", () => {
  const size = {width: 100, height: 20}, bounds = {left: 0, top: 0, right: 400, bottom: 400}, place = {x: 200, y: 200};
  const side = (away, taken = {discs: [], boxes: []}, where = place) => constellationNameSide(where, 14, size, away, taken, bounds)?.side;
  assert.deepEqual([{x: 0, y: 1}, {x: 0, y: -1}, {x: 1, y: 0}, {x: -1, y: 0}].map(away => side(away)), ["below", "above", "right", "left"]);
  const below = {x: 200, y: 235, r: 14}, right = {left: 230, top: 190, right: 300, bottom: 210};
  assert.equal(side({x: 0.2, y: 1}, {discs: [below], boxes: []}), "right");
  assert.equal(side({x: 0.2, y: 1}, {discs: [below], boxes: [right]}), "left");
  assert.equal(side({x: 0.2, y: 1}, {discs: [below, {x: 200, y: 165, r: 14}, {x: 150, y: 200, r: 14}], boxes: [right]}), undefined);
  // At the edge of the drawing a name stays inside it: on the other side, or moved along its icon.
  assert.equal(side({x: 1, y: 0.1}, undefined, {x: 380, y: 200}), "below");
  const moved = constellationNameSide({x: 380, y: 200}, 14, size, {x: 0, y: 1}, {discs: [], boxes: []}, bounds);
  assert.deepEqual([moved.side, moved.shift, moved.box.left, moved.box.right], ["below", -30, 300, 400]);
  assert.equal(side({x: 0, y: 1}, undefined, {x: 398, y: 200}), "left", "a name never leaves its icon");
});

test("a name shut in by the rings is written outside them, near the direction of its device", () => {
  const centre = {x: 300, y: 300}, size = {width: 100, height: 20}, bounds = {left: 0, top: 0, right: 600, bottom: 600}, nothing = {discs: [], boxes: []};
  const above = constellationNameOutside(centre, 120, size, -Math.PI / 2, nothing, bounds);
  assert.deepEqual([above.left, Math.round(above.bottom), above.right], [250, 180, 350]);
  // The place above is taken: the nearest direction where it is free, never inside the rings.
  const taken = {discs: [], boxes: [above]}, other = constellationNameOutside(centre, 120, size, -Math.PI / 2, taken, bounds);
  assert.ok(other.right <= above.left || other.left >= above.right || other.bottom <= above.top);
  for (const box of [above, other]) assert.ok(constellationApart(box, {...centre, r: 110}, 0), "a name outside the rings covers them");
  assert.equal(constellationNameOutside(centre, 120, size, 0, nothing, {left: 200, top: 200, right: 400, bottom: 400}), undefined);
});
