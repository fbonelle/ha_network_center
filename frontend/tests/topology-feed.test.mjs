// The state a reader sees (topology-feed.ts, topology-model.ts): an equipment that is only observed
// and that its router or a listener says gone reads as away or switched off, never as without news.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";

const quiet = {debug() {}, info() {}, warn() {}, error() {}};
const {readableState, subscribeTopology} = runInNewContext(bundle + "\n({readableState, subscribeTopology})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date, console: quiet, document: {createElement: () => ({})}});

const gone = {cause: "away", provider: "tracker"};
const row = (fields) => ({node_id: "phone", effective_status: "unknown", own_status: "unknown", setup: {tracking: "observe"}, ...fields});
const states = (node) => [node.effective_status, node.own_status];

test("only an observed equipment that a source says gone reads as away", () => {
  assert.deepEqual(states(readableState(row({silent: gone}))), ["away", "away"]);
  for (const [why, fields] of [
    ["a supervised equipment is without news", {setup: {tracking: "supervise"}, silent: gone}],
    ["a source that stopped answering says nothing", {silent: {cause: "stale", provider: "tracker"}}],
    ["nothing says why", {}]]) assert.deepEqual(states(readableState(row(fields))), ["unknown", "unknown"], why);
  assert.deepEqual(states(readableState(row({effective_status: "online", own_status: "online", silent: gone}))), ["online", "online"]);
  assert.deepEqual(states(readableState(row({effective_status: "maintenance", silent: gone}))), ["maintenance", "unknown"],
    "a state decided otherwise stays, and its own state with it");
  const kept = row({effective_status: "online", own_status: "online"});
  assert.equal(readableState(kept), kept, "a row that reads as published is the same row");
});

test("the views are told the state the reader sees, whichever field changed it", async () => {
  let send;
  const heard = [];
  const connection = {subscribeMessage: async (receive) => { send = receive; return () => undefined; }};
  await subscribeTopology({connection}, (snapshot, delta) => heard.push([snapshot.nodes[0].effective_status, delta?.node_changes.phone]));
  send({revision: 1, nodes: [row({silent: gone})]});
  send({revision: 2, base_revision: 1, changes: {}, node_changes: {phone: {silent: {cause: "unavailable", provider: "tracker"}}}});
  send({revision: 3, base_revision: 2, changes: {}, node_changes: {phone: {silent: gone}}});
  send({revision: 4, base_revision: 3, changes: {}, node_changes: {phone: {ip: "192.0.2.4"}}});
  send({revision: 5, base_revision: 4, changes: {}, node_changes: {phone: {effective_status: "online", own_status: "online"}}, node_removed: {phone: ["silent"]}});
  send({revision: 6, base_revision: 5, changes: {}, node_changes: {phone: {effective_status: "unknown", own_status: "unknown", silent: gone}}});
  assert.deepEqual(heard.map(([state]) => state), ["away", "unknown", "away", "away", "online", "away"]);
  assert.deepEqual(heard.map(([, changes]) => changes?.effective_status), [undefined, "unknown", "away", undefined, "online", "away"]);
});
