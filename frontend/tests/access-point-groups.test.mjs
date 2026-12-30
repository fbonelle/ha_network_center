import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";

const quiet = {info() {}, debug() {}, warn() {}, error() {}, log() {}};
const {accessPointGroups, foldedLines, connectorSpan, displayNodes, branchNodes, networks} = runInNewContext(bundle
  + readFileSync(new URL("access-point-networks.js", import.meta.url), "utf8")
  + "\n({accessPointGroups,foldedLines,connectorSpan,displayNodes,branchNodes,networks:demoAccessPoints})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date, console: quiet});
const plain = value => JSON.parse(JSON.stringify(value));

const groupsOf = (nodes, language = "en") => accessPointGroups(displayNodes(nodes), language);
/** A page as it reads: each head with its clients, then its lines, one more dash per level. */
const read = groups => plain(groups.map(({head, behind, lines}) => [
  head ? head.node.name + (head.serves ? " " + head.clients : "") + (behind ? " < " + behind.name : "") : "?",
  ...lines.map(line => "-".repeat(line.depth) + line.node.name + " " + line.clients)]));

test("each access point stands under its router, in the order of the names, whatever stands between them", () => {
  assert.deepEqual(read(groupsOf(networks.box)), [["Demo box 14"]]);
  assert.deepEqual(read(groupsOf(networks.home)), [
    ["Operator box 1", "Cellar repeater 0", "Hall repeater 7"],
    ["Own router 9 < Operator box", "2nd floor 9", "Attic 2", "Ground floor 17", "Things 3"]]);
  assert.deepEqual(read(groupsOf(networks.three)), [["Operator box 3"], ["Barn router 8 < Operator box", "Loft repeater 3"], ["Main router 18 < Operator box", "Terrace 2", "Upstairs 9"]]);
});

test("the order does not move with the clients", () => {
  const names = nodes => read(groupsOf(nodes)).flat().map(line => line.replace(/ \d+( <.*)?$/, ""));
  const moved = networks.home.map(node => node.parent_id === "ground" ? {...node, parent_id: "things"} : node);
  assert.deepEqual(names(moved), names(networks.home));
  assert.deepEqual(names([...networks.home].reverse()), names(networks.home));
});

test("an access point behind another one comes under it, at any depth", () => {
  assert.deepEqual(read(groupsOf(networks.mesh)), [["Mesh router 16", "Office 6", "Upstairs 9", "-Garden 4"]]);
  const [chain] = groupsOf(networks.chain);
  assert.deepEqual(plain(chain.lines.map(line => line.depth)), [0, 1, 2, 3, 4, 5, 0, 1, 2, 3, 4]);
});

test("a gateway without Wi-Fi heads its access points and counts no client of its own", () => {
  const [office, ...others] = groupsOf(networks.office);
  assert.equal(others.length, 0);
  assert.deepEqual([office.head.node.name, office.head.serves, office.lines.length], ["Gateway", false, 12]);
  // Nothing hangs from a gateway that serves nobody: it is not drawn.
  assert.deepEqual(read(groupsOf([networks.office[0]])), []);
});

test("what nothing attaches is said apart, and an access point alone is shown as it is", () => {
  assert.deepEqual(read(groupsOf(networks.bare)), [["Router 11", "Bedroom 3", "Lounge 6"], ["?", "Garage 2"]]);
  assert.deepEqual(read(groupsOf(networks.lost)), [["?", "One 4", "Two 1"]]);
  assert.deepEqual(read(groupsOf(networks.alone)), [["Only one 4"]]);
  // A mesh whose main access point was never declared as a router: the others hang from it.
  const mesh = networks.mesh.map(node => node.node_id === "box" ? {...node, node_type: "access_point"} : node);
  assert.deepEqual(read(groupsOf(mesh)), [["Mesh router 16", "Office 6", "Upstairs 9", "-Garden 4"]]);
});

test("a card limited to a branch is headed by what stands at its top", () => {
  assert.deepEqual(read(accessPointGroups(branchNodes(displayNodes(networks.home), "switch"), "en")), [["Office switch", "2nd floor 9", "Attic 2", "Ground floor 17", "Things 3"]]);
  assert.deepEqual(read(accessPointGroups(branchNodes(displayNodes(networks.home), "ground"), "en")), [["Ground floor 17"]]);
});

test("readings that place two access points under each other end, and nobody is lost", () => {
  const nodes = [{node_id: "a", name: "A", node_type: "access_point", effective_status: "online", observed_wifi_parent_id: "b"},
    {node_id: "b", name: "B", node_type: "access_point", effective_status: "online", observed_wifi_parent_id: "a"}];
  assert.deepEqual(read(groupsOf(nodes)).flat().filter(line => line !== "?").map(line => line.replace(/^-*|[ \d]+$/g, "")).sort(), ["A", "B"]);
  // The same, given as it is: a walk up the tree ends all the same.
  assert.ok(accessPointGroups(nodes.map(node => ({...node, parent_id: node.observed_wifi_parent_id})), "en"));
});

test("the clients are told by band, those without one apart, and a loaded channel by its band", () => {
  const [, own] = groupsOf(networks.home);
  assert.deepEqual(plain([...own.lines[2].bands].sort(([x], [y]) => x - y)), [[0, 1], [2.4, 9], [5, 5], [6, 2]]);
  assert.deepEqual(plain(own.head.loaded), [2.4]);
  const twice = networks.home.map(node => node.node_id === "own" ? {...node, heard_radios: [5, 2.4, 5].map(band_ghz => ({band_ghz, loaded: true})).concat({band_ghz: 6})} : node);
  assert.deepEqual(plain(groupsOf(twice)[1].head.loaded), [2.4, 5]);
  // A client its router places on its network alone hangs from no access point yet.
  const waiting = {node_id: "new", name: "New", node_type: "device", link: "wifi", effective_status: "online", network_router_id: "own"};
  assert.equal(groupsOf([...networks.home, waiting])[1].head.clients, 9);
});

test("a long group folds, and never on what needs a look nor on what it comes under", () => {
  const shown = (lines, fold) => plain(foldedLines(lines, fold).map(line => line.node.name));
  const [hotel] = groupsOf(networks.hotel);
  assert.deepEqual(shown(hotel.lines, "narrow"), [...[1, 2, 3, 4, 5, 6, 7].map(room => "Room 10" + room), "Room 307"]);
  assert.equal(shown(hotel.lines, "wide").length, 12);
  assert.ok(shown(hotel.lines, "wide").includes("Room 307"));
  // What a narrow view shows, a wide one shows too.
  for (const nodes of Object.values(networks)) for (const {lines} of groupsOf(nodes)) {
    const wide = new Set(foldedLines(lines, "wide"));
    assert.ok(foldedLines(lines, "narrow").every(line => wide.has(line)));
  }
  // One more than the limit shows: the command that would ask for it takes its place.
  assert.equal(foldedLines(hotel.lines.slice(0, 9), "narrow").length, 9);
  assert.equal(foldedLines(hotel.lines.slice(0, 10), "narrow").length, 8);
  // The tenth relay is down, behind four others that would have folded.
  const [chain] = groupsOf(networks.chain), kept = shown(chain.lines, "narrow");
  assert.equal(kept.length, 8);
  assert.deepEqual(kept.slice(-3), ["Relay 7", "Relay 8", "Relay 9"]);
  // More that need a look than the limit: every one shows.
  const failed = hotel.lines.map(line => ({...line, node: {...line.node, effective_status: "unreachable"}}));
  assert.equal(foldedLines(failed, "narrow").length, 40);
});

test("a connector starts at what the line hangs from, or at the one before it on the same level", () => {
  const [{lines}] = groupsOf(networks.mesh);
  assert.deepEqual(plain(lines.map((_line, index) => connectorSpan(lines, index))), [{span: 1, first: true}, {span: 1, first: false}, {span: 1, first: true}]);
  const [chain] = groupsOf(networks.chain);
  assert.deepEqual(plain(connectorSpan(chain.lines, 6)), {span: 6, first: false});
});
