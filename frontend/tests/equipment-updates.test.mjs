// The updates of the equipment: which group each one goes to, and what makes the answer out of date.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";

const {updateGroups, updateSignature, EquipmentUpdates} = runInNewContext(bundle + "\n({updateGroups, updateSignature, EquipmentUpdates})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date});
const node = name => ({node_id: name.toLowerCase(), name});
const update = (state, fields = {}) => ({entity_id: "update.demo_" + state, state, ...fields});
const read = (answers, ...names) => {
  const groups = updateGroups(answers, names.map(node), "en");
  return {ready: groups.ready.map(item => [item.node.name, item.update.state, item.several].join("|")),
    current: groups.current.map(item => [item.node.name, item.skipped ?? ""].join("|")),
    unknown: groups.unknown.map(item => [item.node.name, item.version ?? ""].join("|"))};
};
const same = (value, expected) => assert.deepEqual(JSON.parse(JSON.stringify(value)), expected);

test("each equipment goes to one group, and each update to install has its line", () => {
  same(read([{node_id: "camera", updates: [update("available")]}, {node_id: "nas", updates: [update("installing"), update("available"), update("current")]},
    {node_id: "bridge", updates: [update("current"), update("unknown")]}, {node_id: "plug", updates: [update("skipped", {latest: "2.1"})]}],
  "Plug", "NAS", "Camera", "Bridge"),
  {ready: ["Camera|available|false", "NAS|installing|true", "NAS|available|true"], current: ["Bridge|", "Plug|2.1"], unknown: []});
});

test("what Home Assistant does not say is not known, a known version coming first", () => {
  same(read([{node_id: "router", updates: [], version: "1.2"}, {node_id: "tv", updates: [update("unknown", {installed: "7"})]}, {node_id: "scale", updates: [update("unknown")]},
    {node_id: "gone", updates: [update("available")]}], "Watch", "TV", "Scale", "Router"),
  {ready: [], current: [], unknown: ["Router|1.2", "TV|7", "Scale|", "Watch|"]});
});

test("names read in their natural order", () => {
  same(read([], "Plug 10", "Plug 2").unknown, ["Plug 2|", "Plug 10|"]);
});

test("a download that goes on asks for nothing again, its end does", () => {
  const states = (state, attributes) => updateSignature({"update.demo": {state, attributes}}, ["update.demo"]);
  const running = states("on", {installed_version: "1", latest_version: "2", in_progress: true, update_percentage: 12});
  assert.equal(running, states("on", {installed_version: "1", latest_version: "2", in_progress: 40, update_percentage: 40, last_changed: "x"}));
  assert.notEqual(running, states("on", {installed_version: "1", latest_version: "2", in_progress: false}));
  assert.notEqual(running, states("off", {installed_version: "2", latest_version: "2", in_progress: true}));
  assert.equal(updateSignature(undefined, ["update.demo"]), updateSignature({}, ["update.demo"]));
});

test("a change is asked about once, however many states follow it before the answer", async () => {
  const waiting = [], states = {"update.demo": {state: "on", attributes: {installed_version: "1", latest_version: "2"}}};
  const every = new Set(["nas"]);
  const hass = {states, callWS: () => new Promise(answer => waiting.push(answer))};
  const updates = new EquipmentUpdates({hass: () => hass, snapshot: () => ({nodes: [{node_id: "nas", mac_addresses: []}]})}, () => {});
  const answer = async state => {
    waiting.at(-1)({equipment: [{node_id: "nas", updates: [{entity_id: "update.demo", state}]}]});
    await new Promise(done => setTimeout(done));
  };
  updates.read();
  await answer("available");
  assert.equal(updates.waiting(every), 1);
  assert.equal(updates.waiting(new Set(["phone"])), 0, "those of the equipment searched only");
  states["update.demo"] = {state: "on", attributes: {installed_version: "1", latest_version: "2", in_progress: true}};
  for (let step = 0; step < 10; step++) updates.follow();
  assert.equal(waiting.length, 2);
  // Something else again before the answer is asked about too: the former question no longer holds.
  states["update.demo"] = {state: "off", attributes: {installed_version: "2", latest_version: "2"}};
  for (let step = 0; step < 10; step++) updates.follow();
  assert.equal(waiting.length, 3);
  await answer("current");
  assert.equal(updates.waiting(every), 0);
  updates.follow();
  assert.equal(waiting.length, 3);
});
