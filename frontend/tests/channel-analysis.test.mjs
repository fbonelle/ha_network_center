// The analysis of the Wi-Fi channels: the answer about 40 MHz in words, the channel each network
// should take, and what of the snapshot makes the former answer out of date.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle, languages } from "./bundle-source.mjs";

const {wideWords, analysisState, adviceSignature, topologyLocale} = runInNewContext(
  bundle + "\n({wideWords, analysisState, adviceSignature, topologyLocale})", {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date});
const plain = value => JSON.parse(JSON.stringify(value)), spaces = text => text.replace(/[\u00a0\u202f]/g, " ");
const names = {box: "Passerelle", router: "Routeur", hall: "Hall"}, name = id => names[id];
const main = [{node_id: "router"}, {node_id: "hall"}];
const say = (verdict, language = "fr") => {
  const told = plain(wideWords(topologyLocale(language).messages, language, verdict, name));
  return {text: spaces(told.text), lines: told.lines.map(spaces), notes: told.notes.map(spaces)};
};

test("40 MHz stays when nothing else is heard on its channels", () => {
  assert.deepEqual(say({answer: "now", radios: main, channel: 1}),
    {text: "Oui, sur Routeur et Hall : aucun autre réseau n’est entendu sur les canaux que le 40 MHz recouvre.", lines: [], notes: []});
  assert.deepEqual(say({answer: "now", radios: main, channel: 1, home: [{name: "Zigbee", channel: 15}]}).notes, ["Ces canaux recouvrent Zigbee (canal 15)."]);
});

test("a neighbour in the way is told with its channels and the rule of the standard", () => {
  const told = say({answer: "no", radios: main, channel: 11, neighbours: 3, on: [4, 6]});
  assert.equal(told.text, "Non, sur Routeur et Hall : même au meilleur endroit, le canal 11, du Wi-Fi voisin se trouve sur les canaux que le 40 MHz recouvre (4 et 6).");
  assert.deepEqual([told.lines, told.notes], [[], ["La norme Wi-Fi demande le 20 MHz dès qu’un autre réseau se trouve sur ces canaux."]]);
});

test("the channels that would allow it, and what they cost", () => {
  const told = say({answer: "moves", radios: main, channel: 1, left: 11, shared: 2, neighbours: 2, to: [{radios: [{node_id: "box"}], channel: 11, width: 20}]});
  assert.deepEqual(told.lines, ["Routeur et Hall · canal 1 · 40 MHz · inchangé", "Passerelle → canal 11 · 20 MHz"]);
  assert.deepEqual(told.notes, ["En échange, vos réseaux se partageraient le canal 11 (2).", "Réseaux voisins entendus sur le canal 11 : 2."]);
  // A wide network that has to move itself is told among the moves, and a channel that is not shared costs nothing.
  const moved = say({answer: "moves", radios: main, channel: 11, left: 1, shared: 1, to: [{radios: main, channel: 11, width: 40}]});
  assert.deepEqual([moved.lines, moved.notes], [["Routeur et Hall → canal 11 · 40 MHz"], []]);
});

test("the line of tools says where the analysis stands, a refusal first", () => {
  const {messages} = topologyLocale("fr"), moment = seconds => "aujourd’hui à " + seconds;
  const state = (analysis, refused = false) => plain(analysisState(messages, "fr", {hourly: false, ready: true, ...analysis}, refused, moment));
  assert.deepEqual(state({at: 100}), {text: "Canaux analysés aujourd’hui à 100", tone: "", role: ""});
  assert.deepEqual(state({}), {text: "", tone: "", role: ""});
  assert.deepEqual([state({ends: 900, at: 100}).role, /^En cours/.test(state({ends: 900, at: 100}).text)], ["status", true]);
  assert.deepEqual([state({failed: true, at: 100}).tone, state({failed: true, at: 100}).text], ["warning", "La dernière analyse n’a pas abouti."]);
  assert.deepEqual([state({ends: 900}, true).role, state({ends: 900}, true).text], ["alert", "L’analyse n’a pas pu être lancée."]);
});

test("every answer has its words in every language", () => {
  const verdict = {radios: main, channel: 1, left: 11, shared: 3, neighbours: 4, on: [3, 6], home: [{name: "Zigbee", channel: 15}], to: [{radios: [{node_id: "box"}], channel: 11, width: 20}]};
  for (const language of languages) for (const answer of ["now", "moves", "no"]) {
    const told = say({...verdict, answer}, language), whole = [told.text, ...told.lines, ...told.notes].join(" ");
    assert.ok(told.text.includes("Routeur") && !/[{}]|undefined/.test(whole), language + " " + answer + ": " + whole);
    assert.ok(answer !== "no" || /3.*6/.test(told.text), language + ": " + told.text);
  }
});

test("an analysis that ends asks the advice again, one that starts does not", () => {
  const snapshot = channel_analysis => ({nodes: [], channel_analysis});
  const of = value => adviceSignature(snapshot(value));
  assert.equal(of({hourly: false, ready: true, at: 100, passes: 1}), of({hourly: true, ready: false, at: 100, ends: 900, passes: 1}));
  assert.notEqual(of({hourly: false, ready: true, at: 100, passes: 1}), of({hourly: false, ready: true, at: 200, passes: 2}));
  assert.notEqual(of({hourly: false, ready: true}), of(null));
});
