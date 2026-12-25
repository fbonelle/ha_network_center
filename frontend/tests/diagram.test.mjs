import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";
const layout = runInNewContext(bundle + "\nlayoutTopology;", {
  HTMLElement: class {},
  customElements: { get() {}, define() {} },
});

test("places parents above their children and separates neighboring subtrees", () => {
  const nodes = [
    { node_id: "root", parent_id: null },
    { node_id: "left", parent_id: "root" },
    { node_id: "right", parent_id: "root" },
    { node_id: "deep", parent_id: "left" },
    { node_id: "detached", parent_id: null },
  ];
  const { positions, width, height } = layout(nodes);
  assert.equal(positions.size, nodes.length);
  assert.ok(positions.get("root").y < positions.get("left").y);
  assert.ok(positions.get("deep").x < positions.get("right").x);
  assert.ok(positions.get("right").x < positions.get("detached").x);
  assert.equal(positions.get("left").x, positions.get("deep").x);
  assert.equal(positions.get("root").x, (positions.get("left").x + positions.get("right").x) / 2);
  assert.ok(width > positions.get("detached").x);
  assert.ok(height > positions.get("deep").y);
  const changed = layout(nodes.map((node) => ({ ...node, effective_status: "offline" })));
  assert.deepEqual([...changed.positions], [...positions]);
});

test("positions a deep synthetic network without recursion", () => {
  const nodes = Array.from({ length: 1000 }, (_, i) => ({
    node_id: String(i), parent_id: i === 0 ? null : String(i - 1),
  }));
  const { positions, height } = layout(nodes);
  assert.equal(positions.size, nodes.length);
  assert.ok(positions.get("999").y < height);
  assert.equal(positions.get("999").x, positions.get("0").x);
});

test("highlights the declared edges through the closest common ancestor", () => {
  const path = runInNewContext(bundle + "\nobserverPath;", {
    HTMLElement: class {},
    customElements: { get() {}, define() {} },
  });
  const nodes = [
    { node_id: "root", parent_id: null },
    { node_id: "observer", parent_id: "root" },
    { node_id: "switch", parent_id: "root" },
    { node_id: "target", parent_id: "switch" },
    { node_id: "detached", parent_id: null },
  ];
  assert.deepEqual([...path(nodes, "observer", "target")], ["observer", "target", "switch"]);
  assert.deepEqual([...path(nodes, "observer", "observer")], []);
  assert.equal(path(nodes, "observer", "detached"), null);
});


test("wide cards place the same physical hierarchy left to right", () => {
  const nodes = [
    { node_id: "root", parent_id: null },
    { node_id: "wired", parent_id: "root" },
    { node_id: "wifi", parent_id: "root" },
  ];
  const { positions, width, height } = layout(nodes, true);
  assert.ok(positions.get("root").x < positions.get("wired").x);
  assert.equal(positions.get("wired").x, positions.get("wifi").x);
  assert.ok(positions.get("wired").y < positions.get("root").y);
  assert.ok(positions.get("root").y < positions.get("wifi").y);
  assert.ok(positions.get("wifi").x < width);
  assert.ok(positions.get("wifi").y < height);
});

test("packs many leaf siblings into a grid in the horizontal layout", () => {
  const nodes = [
    { node_id: "router", parent_id: null },
    { node_id: "switch", parent_id: "router" },
    { node_id: "server", parent_id: "switch" },
    ...Array.from({ length: 12 }, (_, i) => ({ node_id: `client-${i}`, parent_id: "router" })),
  ];
  const { positions, clusters } = layout(nodes, true);
  assert.deepEqual([...clusters.get("router")], Array.from({ length: 12 }, (_, i) => `client-${i}`));
  const columns = new Set(clusters.get("router").map((id) => positions.get(id).x));
  assert.equal(columns.size, 2);
  const rows = new Set(clusters.get("router").map((id) => positions.get(id).y));
  assert.equal(rows.size, 6);
  // The packed block stays below the branch that keeps its own subtree.
  assert.ok(Math.min(...clusters.get("router").map((id) => positions.get(id).y)) > positions.get("server").y);
  assert.equal(layout(nodes, false).clusters.size, 0);
});

test("wired links take their thickness and glow rhythm from the speed and their colour from the far end", () => {
  const wires = runInNewContext(bundle + "\n({wireSpeedClass, wireHealth, livelierWireHealth, wireIsAlive});", {
    HTMLElement: class {},
    customElements: { get() {}, define() {} },
  });
  assert.deepEqual([undefined, 100, 1000, 2500, 5000, 10000].map(wires.wireSpeedClass),
    ["unknown", "100m", "1g", "2g5", "5g", "10g"]);
  assert.equal(wires.wireHealth({ effective_status: "online", reason: "pending" }), "pending");
  // A shared trunk stays alive while one branch is down; only the failing leg turns red.
  assert.equal(["offline", "online", "unreachable"].reduce(wires.livelierWireHealth, ""), "online");
  assert.equal(["unreachable", "offline"].reduce(wires.livelierWireHealth, ""), "offline");
  assert.ok(wires.wireIsAlive("pending") && !wires.wireIsAlive("maintenance"));
});

const grouping = runInNewContext(bundle + "\n({layoutTopology, diagramEndGroups, diagramWithGroups})", {
  HTMLElement: class {},
  customElements: { get() {}, define() {} },
});

// Values built in the bundle's own context are compared by content.
const plain = value => JSON.parse(JSON.stringify(value));

function groupedNetwork() {
  const nodes = [
    { node_id: "router", parent_id: null, node_type: "router" },
    { node_id: "switch", parent_id: "router", node_type: "switch", link: "wired" },
    { node_id: "ap", parent_id: "switch", node_type: "access_point", link: "wired" },
    { node_id: "idle-ap", parent_id: "switch", node_type: "access_point", link: "wired" },
    { node_id: "nas", parent_id: "switch", node_type: "server", link: "wired" },
    { node_id: "printer", parent_id: "switch", node_type: "device", link: "wired", state: "offline" },
    { node_id: "lone", parent_id: "router", node_type: "device", link: "wifi" },
  ];
  for (let index = 1; index <= 8; index++) nodes.push({ node_id: `phone-${index}`, parent_id: "ap", node_type: "device", link: "wifi" });
  return nodes;
}

test("end devices of one parent make groups by the kind of their link, two or more at a time", () => {
  const groups = grouping.diagramEndGroups(groupedNetwork());
  assert.deepEqual(plain(groups.map(group => [group.id, group.medium, group.members.length])),
    [["group:switch:other", "wired", 2], ["group:ap:wifi", "wifi", 8]]);
  // Infrastructure without a child, a parent and a single end device are never grouped.
  const grouped = new Set(groups.flatMap(group => group.members));
  for (const id of ["idle-ap", "lone", "switch", "router"]) assert.ok(!grouped.has(id), id);
  const mixed = grouping.diagramEndGroups([{ node_id: "r", parent_id: null }, { node_id: "a", parent_id: "r", link: "wired" },
    { node_id: "b", parent_id: "r", link: "unknown" }]);
  assert.equal(mixed[0].medium, "mixed", "a link that is not told for all is not called wired");
});

test("a folded group is one handle; unfolded, its members are packed under it in three columns", () => {
  const nodes = groupedNetwork();
  const groups = grouping.diagramEndGroups(nodes);
  const handle = group => ({ node_id: group.id, parent_id: group.parent, link: group.medium });
  const silentFirst = members => [...members.filter(node => node.state === "offline"), ...members.filter(node => node.state !== "offline")];
  const folded = grouping.diagramWithGroups(nodes, groups, () => false, handle, silentFirst);
  assert.equal(folded.nodes.length, nodes.length - 10 + 2, "ten members leave the drawing, two handles enter it");
  assert.ok(!folded.nodes.some(node => node.node_id.startsWith("phone-")));
  // Alone under its access point, a group keeps the room of that access point; beside other children it is a thin row.
  assert.deepEqual(plain([...folded.slots]), [["group:switch:other", 0.52], ["group:ap:wifi", 0.8]]);
  const before = grouping.layoutTopology(nodes, true);
  const compact = grouping.layoutTopology(folded.nodes, true, 120, 145, folded);
  assert.ok(compact.height < before.height, "folding shortens the drawing");
  assert.ok(Math.min(...[...compact.positions.values()].map(point => point.y)) >= 14, "no row starts above the drawing");

  const open = grouping.diagramWithGroups(nodes, groups, group => group.medium === "wired", handle, silentFirst);
  assert.deepEqual(plain([...open.packed]), ["group:switch:other"]);
  const carried = open.nodes.filter(node => node.parent_id === "group:switch:other").map(node => node.node_id);
  assert.deepEqual(plain(carried), ["printer", "nas"], "the device that does not answer comes first");
  const layout = grouping.layoutTopology(open.nodes, true, 120, 145, open);
  assert.deepEqual(plain([...layout.clusters.get("group:switch:other")]), ["printer", "nas"], "two members are packed too, under their handle");
  const all = grouping.diagramWithGroups(nodes, groups, () => true, handle, silentFirst);
  const wide = grouping.layoutTopology(all.nodes, true, 120, 145, all);
  const columns = new Set(wide.clusters.get("group:ap:wifi").map(id => wide.positions.get(id).x));
  assert.equal(columns.size, 3, "eight clients stand in three columns");
});

const spread = runInNewContext(bundle + "\ndiagramSpread;", { HTMLElement: class {}, customElements: { get() {}, define() {} } });

test("a left-to-right drawing spreads over a stage with room to spare, and keeps its steps without it", () => {
  const nodes = [{ node_id: "root", parent_id: null }, ...["a", "b", "c"].map(node_id => ({ node_id, parent_id: "root" }))];
  const own = layout(nodes, true), size = { width: own.width, height: own.height };
  // No room to spare: its own steps, at its natural size.
  assert.deepEqual({ ...spread(size, { width: own.width, height: 2000 }) }, { row: 145, column: 100, scale: 1 });
  assert.deepEqual({ ...spread(size, { width: 2000, height: own.height }) }, { row: 145, column: 100, scale: 1 });
  // Room on both sides: larger by a quarter at most, and at most one and a half times as far apart.
  const large = spread(size, { width: 5000, height: 5000 });
  assert.deepEqual([large.row, large.column, large.scale], [145 * 1.5, 150, 1.25]);
  // Whatever the stage, the drawing it gives holds in it.
  for (const stage of [{ width: 700, height: 420 }, { width: 420, height: 900 }, { width: 1332, height: 553 }]) {
    const { row, column, scale } = spread(size, stage), drawn = layout(nodes, true, 120, row, undefined, column);
    assert.ok(row >= 145 && column >= 100 && scale >= 1, JSON.stringify(stage));
    assert.ok(drawn.width * scale <= stage.width && drawn.height * scale <= stage.height, JSON.stringify([stage, drawn.width * scale, drawn.height * scale]));
  }
});
