// The analysis of the Wi-Fi channels: where it stands in words, and what of the snapshot makes the
// former answer out of date.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";

const {analysisState, adviceSignature, topologyLocale} = runInNewContext(
  bundle + "\n({analysisState, adviceSignature, topologyLocale})", {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date});
const plain = value => JSON.parse(JSON.stringify(value));

test("the line of tools says where the analysis stands, a refusal first", () => {
  const {messages} = topologyLocale("fr"), moment = seconds => "aujourd’hui à " + seconds;
  const state = (analysis, refused = false) => plain(analysisState(messages, "fr", {hourly: false, ready: true, ...analysis}, refused, moment));
  assert.deepEqual(state({at: 100}), {text: "Canaux analysés aujourd’hui à 100", tone: "", role: ""});
  assert.deepEqual(state({}), {text: "", tone: "", role: ""});
  assert.deepEqual([state({ends: 900, at: 100}).role, /^En cours/.test(state({ends: 900, at: 100}).text)], ["status", true]);
  assert.deepEqual([state({failed: true, at: 100}).tone, state({failed: true, at: 100}).text], ["warning", "La dernière analyse n’a pas abouti."]);
  assert.deepEqual([state({ends: 900}, true).role, state({ends: 900}, true).text], ["alert", "L’analyse n’a pas pu être lancée."]);
});

test("an analysis that ends asks the advice again, one that starts does not", () => {
  const snapshot = channel_analysis => ({nodes: [], channel_analysis});
  const of = value => adviceSignature(snapshot(value));
  assert.equal(of({hourly: false, ready: true, at: 100, passes: 1}), of({hourly: true, ready: false, at: 100, ends: 900, passes: 1}));
  assert.notEqual(of({hourly: false, ready: true, at: 100, passes: 1}), of({hourly: false, ready: true, at: 200, passes: 2}));
  assert.notEqual(of({hourly: false, ready: true}), of(null));
});
