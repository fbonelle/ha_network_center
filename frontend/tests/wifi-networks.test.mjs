// What each Wi-Fi network is for: its words in every language, the order it is told in, what is
// still to settle, and the networks of the demonstration read as the backend reads them.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle, languages } from "./bundle-source.mjs";

const fixture = readFileSync(new URL("fixture-networks.js", import.meta.url), "utf8");
const {networkUseText, networkOn, networksToSettle, orderedNetworks, networkSaid, networkPoints, wifiUses, wifiGoals, topologyLocale, fixtureNetworks, settleFixtureNetworks} = runInNewContext(
  bundle + "\n" + fixture + "\n({networkUseText, networkOn, networksToSettle, orderedNetworks, networkSaid, networkPoints, wifiUses, wifiGoals, topologyLocale, fixtureNetworks, settleFixtureNetworks})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date});
const plain = value => JSON.parse(JSON.stringify(value ?? null)), spaces = text => text.replace(/\s/g, " ");
const names = {box: "Box", hall: "Hall", attic: "Attic"}, name = id => names[id] ?? "";
const network = (ssid, points, more = {}) => ({router_id: "box", ssid, state: "set", token: "0".repeat(16), ...more,
  access_points: Object.entries(points).map(([node_id, point]) => ({node_id, bands: [2.4, 5], ...point}))});

test("a use reads in the words of the language, or in the reader's own", () => {
  const m = topologyLocale("fr").messages;
  assert.equal(networkUseText(m, {purpose: "secondary"}), "Secondaire");
  assert.equal(networkUseText(m, {purpose: "custom", label: "Caméras"}), "Caméras");
  assert.equal(networkUseText(m, {}), "", "nothing was said of it");
  for (const language of languages) {
    const {wifi_networks: w, radios} = topologyLocale(language).messages;
    assert.deepEqual(plain(wifiUses.map(use => typeof radios.purposes[use])), Array(5).fill("string"), language);
    assert.equal(new Set(wifiUses.map(use => radios.purposes[use])).size, wifiUses.length, language + ": two uses share one word");
    for (const goal of wifiGoals) assert.ok(w.goals[goal] && w.goal_hints[goal], language + " " + goal);
  }
});

test("the order follows what the networks are for, never their clients", () => {
  const networks = [network("Zeta", {}), network("Objects", {}, {purpose: "iot"}), network("Visitors", {}, {purpose: "guest"}), network("Alpha", {}), network("Second", {}, {purpose: "secondary"}), network("Home", {}, {purpose: "main"})];
  assert.deepEqual(plain(orderedNetworks(networks, "en")).map(item => item.ssid), ["Home", "Second", "Objects", "Visitors", "Alpha", "Zeta"]);
  assert.deepEqual(plain(orderedNetworks([...networks].reverse(), "en")).map(item => item.ssid), ["Home", "Second", "Objects", "Visitors", "Alpha", "Zeta"]);
});

test("only what asks for an answer is counted", () => {
  const states = ["set", "unset", "agreed", "partial", "conflict", "differs"].map(state => network(state, {}, {state}));
  assert.equal(networksToSettle(states), 2, "two access points that disagree, and one that still says something else");
  assert.equal(networksToSettle(undefined), 0);
});

test("each access point that disagrees is told with its words, and each broadcaster with its bands", () => {
  const m = topologyLocale("fr").messages;
  const conflict = network("Demo", {hall: {said: ["iot"]}, attic: {said: ["guest", "main"], bands: [5]}, box: {}}, {state: "conflict"});
  assert.equal(spaces(networkSaid(m, "fr", conflict, name)), "Hall : Objets connectés · Attic : Principal et Invités");
  assert.equal(spaces(networkPoints("fr", conflict, name)), "Hall (2,4 / 5 GHz), Attic (5 GHz) et Box (2,4 / 5 GHz)");
  for (const language of languages) assert.ok(!/undefined|\{\w+\}/.test(networkSaid(topologyLocale(language).messages, language, conflict, name) + networkPoints(language, conflict, name)), language);
});

test("the network of an access point is its router's, unless it has one of its own under that name", () => {
  const shared = network("Demo", {box: {}, hall: {}}), own = network("Demo", {attic: {}}, {router_id: "attic", own: true});
  assert.equal(networkOn([shared, own], "hall", "Demo"), shared);
  assert.equal(networkOn([shared, own], "attic", "Demo"), own);
  assert.equal(networkOn([shared, own], "hall", "demo"), undefined, "a name is compared as it is written");
  assert.equal(networkOn(undefined, "hall", "Demo"), undefined);
});

test("the demonstration reads its networks as the backend does", () => {
  const radios = (...networks) => [{band_ghz: 5, networks: networks.map(([ssid, purpose]) => ({ssid, ...(purpose ? {purpose} : {})}))}];
  const nodes = [{node_id: "box", node_type: "gateway", wifi_radios: radios(["Demo", "main"], ["Objects", "iot"])}, {node_id: "hall", node_type: "access_point", parent_id: "box", wifi_radios: radios(["Demo"], ["Objects", "guest"])},
    {node_id: "other", node_type: "router", parent_id: "box", wifi_radios: radios(["Demo", "guest"])}];
  const read = settled => plain(fixtureNetworks(nodes, settled)).map(item => [item.router_id, item.ssid, item.state, item.purpose ?? null, item.access_points.length]);
  assert.deepEqual(read(), [["box", "Demo", "partial", "main", 2], ["box", "Objects", "conflict", null, 2], ["other", "Demo", "agreed", "guest", 1]]);
  const settled = settleFixtureNetworks(nodes, {}, [{router_id: "box", ssid: "Objects", purpose: "iot", apart: ["hall"]}]);
  assert.deepEqual(read(settled).filter(item => item[1] === "Objects"), [["box", "Objects", "set", "iot", 1], ["hall", "Objects", "set", null, 1]]);
});
