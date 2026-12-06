import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const bundle = readFileSync(new URL(
  "../../custom_components/ha_network_center/frontend/ha_network_center.js", import.meta.url,
), "utf8");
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
