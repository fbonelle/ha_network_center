// The parents the views draw (tree-navigation.ts): the declared one, else what a reading says,
// and never two equipment that hang from each other.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";

const {displayNodes, branchNodes, topologyChildren} = runInNewContext(bundle + "\n({displayNodes, branchNodes, topologyChildren})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date, URL,
   console: {debug() {}, info() {}, error() {}, warn() {}}, document: {createElement: () => ({})}});

const parents = nodes => Object.fromEntries(displayNodes(nodes).map(node => [node.node_id, node.parent_id]));

test("an equipment hangs from its declared parent, else from where a reading places it", () => {
  const nodes = [
    {node_id: "gateway", parent_id: null, is_root: true},
    {node_id: "point", parent_id: "gateway", link: "wired"},
    {node_id: "phone", parent_id: null, observed_wifi_parent_id: "point", last_wifi_parent_id: "gateway"},
    {node_id: "tablet", parent_id: null, estimated_wifi_parent_id: "point"},
    {node_id: "radio", parent_id: null, last_wifi_parent_id: "point"},
    {node_id: "desk", parent_id: null, link: "wired", last_wifi_parent_id: "point", network_router_id: "gateway"},
  ];
  assert.deepEqual(parents(nodes), {gateway: null, point: "gateway", phone: "point", tablet: "point", radio: "point", desk: "gateway"});
  assert.equal(displayNodes(nodes)[4].mapAssociation, "last_known");
});

test("a reading that places an equipment under one that hangs from it is left out", () => {
  // A bridge last seen with an access point that was then attached below it, by mistake.
  const nodes = [
    {node_id: "gateway", parent_id: null, is_root: true},
    {node_id: "bridge", parent_id: null, link: "wifi", last_wifi_parent_id: "point"},
    {node_id: "point", parent_id: "bridge", link: "wifi"},
    {node_id: "television", parent_id: "point", link: "wifi"},
  ];
  const shown = displayNodes(nodes);
  assert.deepEqual(Object.fromEntries(shown.map(node => [node.node_id, node.parent_id])),
    {gateway: null, bridge: null, point: "bridge", television: "point"}, "the declared tree stays, the reading goes");
  assert.equal(shown[1].mapAssociation, undefined);
  assert.equal(nodes[1].last_wifi_parent_id, "point", "what the server said is not changed");
  // Every equipment is still reached from the top: none leaves the views.
  const children = topologyChildren(shown);
  assert.deepEqual([...(children.get(null) ?? [])].map(node => node.node_id), ["gateway", "bridge"]);
  assert.deepEqual([...branchNodes(shown, "bridge")].map(node => node.node_id), ["bridge", "point", "television"]);
});

test("two readings that answer each other are both walked without an end to wait for", () => {
  const nodes = [
    {node_id: "a", parent_id: null, estimated_wifi_parent_id: "b"},
    {node_id: "b", parent_id: null, last_wifi_parent_id: "c"},
    {node_id: "c", parent_id: null, observed_wifi_parent_id: "a"},
    {node_id: "d", parent_id: null, last_wifi_parent_id: "a"},
  ];
  const shown = parents(nodes);
  assert.equal(shown.a, null, "the loop is cut at its first reading");
  assert.deepEqual([shown.b, shown.c, shown.d], ["c", "a", "a"], "the others keep theirs, which now reach a top");
  // An equipment that names itself hangs from nothing.
  assert.equal(parents([{node_id: "alone", parent_id: null, last_wifi_parent_id: "alone"}]).alone, null);
});
