// What the panel announces before a setting is saved: every sentence of the block, from
// the answers the integration gives.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";

// An element that keeps what is appended to it, enough to read a block as text.
const element = () => {
  const parts = [];
  return {
    className: "", dataset: {},
    set textContent(value) { parts.length = 0; parts.push(String(value)); },
    get textContent() { return parts.map(part => typeof part === "string" ? part : part.textContent).join(""); },
    append(...items) { parts.push(...items); },
    get children() { return parts.filter(part => typeof part !== "string"); },
  };
};
const {settingEffectBlocks, trackingEffectBlocks, topologyLocale} = runInNewContext(
  bundle + "\n({settingEffectBlocks,trackingEffectBlocks,topologyLocale})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date, document: {createElement: element}});
const m = topologyLocale("fr").messages;
const hass = {language: "fr", localize: key => key === "component.demo_cloud.title" ? "Demo Cloud" : ""};
// Each block as its tone, its title and its lines; the blocks come from another realm and
// durations carry non-breaking spaces, so they are read as plain values with plain spaces.
const read = blocks => JSON.parse(JSON.stringify(blocks.map(block =>
  [block.dataset.tone, ...block.children.map(line => line.textContent.replace(/[\u00a0\u202f]/g, " "))])));
const told = (preview, context = {}) => read(settingEffectBlocks(preview, {name: "Sonde", ...context}, m, hass));

test("a state that changes is told with its reason, and the incident it ends or opens", () => {
  assert.deepEqual(told({before: "offline", after: "online", reason: "reachable", incident: "closes"}, {sourceChanged: true}), [["info",
    "À l’enregistrement", "Sonde passera de Hors ligne à En ligne : la nouvelle source répond en ce moment.",
    "L’incident ouvert sera clos comme « suite à un réglage », sans notification de retour. Le Journal le notera."]]);
  assert.deepEqual(told({before: "online", after: "offline", reason: "no_response", incident: "opens"}), [["warning",
    "À l’enregistrement", "Sonde passera de En ligne à Hors ligne : sa source le dit absent.",
    "Un incident s’ouvrira aussitôt, sans délai de grâce. Le Journal le notera."]]);
  // A reason the panel has no words for leaves the sentence without one.
  assert.equal(told({before: "offline", after: "online", reason: "contradictory_observations"})[0][2], "Sonde passera de Hors ligne à En ligne.");
});

test("an equipment that goes to sleep says when it last checked in, when that is known", () => {
  assert.equal(told({before: "offline", after: "sleeping", reason: "absence_allowed", checkin_age: 720})[0][2],
    "Sonde passera de Hors ligne à En veille : son dernier retour date de 12 min, dans l’intervalle attendu.");
  assert.equal(told({before: "offline", after: "sleeping", reason: "absence_allowed"})[0][2],
    "Sonde passera de Hors ligne à En veille : son absence est attendue.");
});

test("an equipment without news says why, as the overview does", () => {
  const silent = (cause, more = {}) => told({before: "online", after: "unknown", reason: "insufficient_evidence", silent: cause, ...more},
    {sourceChanged: true})[0];
  assert.deepEqual(silent("unavailable").slice(0, 3), ["warning", "À l’enregistrement",
    "Sonde passera de En ligne à Sans nouvelles : source indisponible dans Home Assistant."]);
  assert.equal(silent("stale", {silent_age: 5400})[2], "Sonde passera de En ligne à Sans nouvelles : aucune mesure depuis 1 h 30 min.");
  assert.equal(silent("none")[2], "Sonde passera de En ligne à Sans nouvelles : aucune source de présence.");
  assert.equal(silent("away")[2], "Sonde passera de En ligne à Sans nouvelles : absent selon son tracker de présence.");
  // A stale source without its time, or a cause the overview has no words for, keeps the engine's reason.
  assert.equal(silent("stale")[2], "Sonde passera de En ligne à Sans nouvelles : la nouvelle source n’a encore rien publié.");
  assert.equal(silent("other")[2], "Sonde passera de En ligne à Sans nouvelles : la nouvelle source n’a encore rien publié.");
});

test("when only the incident changes the block says so, and what becomes of the state", () => {
  assert.deepEqual(told({before: "offline", after: "offline", incident: "closes"}, {tracking: "observe"}), [["info", "À l’enregistrement",
    "L’incident ouvert sur Sonde sera clos comme « suite à un réglage ».",
    "Son absence n’ouvrira plus d’incident et n’enverra plus d’alerte. Son état reste Hors ligne."]]);
  assert.deepEqual(told({before: "offline", after: "offline", incident: "opens"}, {tracking: "supervise"}), [["warning", "À l’enregistrement",
    "Un incident s’ouvrira aussitôt sur Sonde.", "Son état reste Hors ligne."]]);
  // An ignored record takes its incident with it, closed as removed from the configuration.
  assert.deepEqual(told({before: "offline", after: null, incident: "closes"}, {tracking: "ignore"}), [["info", "À l’enregistrement",
    "L’incident ouvert sur Sonde sera clos : la fiche est retirée de la configuration.",
    "La fiche quitte le réseau supervisé : son état ne sera plus lu."]]);
});

test("a source that publishes on change is named, whatever the state, and nothing else is announced without a change", () => {
  assert.deepEqual(told({}), []);
  assert.deepEqual(told({before: "online", after: "online"}), []);
  const local = told({push: "local", integration: "esphome"});
  assert.equal(local.length, 1);
  assert.deepEqual(local[0].slice(0, 2), ["warning", "Source qui ne publie qu’à ses changements"]);
  assert.match(local[0][2], /^Cette entité \(esphome\) n’écrit que lorsqu’elle change\..*ne s’y applique pas\.$/);
  const cloud = told({before: "offline", after: "online", reason: "reachable", push: "cloud", integration: "demo_cloud"});
  assert.equal(cloud.length, 2);
  assert.match(cloud[1][2], /\(Demo Cloud\).*Si le service Demo Cloud ou l’accès Internet tombe.*ne dit rien de l’appareil\.$/);
});

test("a tracking applied to a selection counts the incidents and names up to three equipment", () => {
  const names = {a: "Imprimante", b: "Caméra", c: "NAS", d: "Sonde 10", e: "Sonde 2"};
  const blocks = (preview, tracking, selected = 4) => read(trackingEffectBlocks(preview, tracking, selected, id => names[id], m, "fr"));
  assert.deepEqual(blocks({closes: ["a", "b"], opens: []}, "observe"), [["info", "À l’application",
    "2 incidents ouverts seront clos comme « suite à un réglage » : Caméra, Imprimante.",
    "L’absence de ces 4 équipements n’ouvrira plus d’incident et n’enverra plus d’alerte. Leur état ne change pas."]]);
  assert.equal(blocks({closes: ["a", "b", "c", "d", "e"]}, "observe", 5)[0][2],
    "5 incidents ouverts seront clos comme « suite à un réglage » : Caméra, Imprimante, NAS et 2 autres.");
  assert.equal(blocks({closes: ["a", "b", "c", "d"]}, "observe")[0][2],
    "4 incidents ouverts seront clos comme « suite à un réglage » : Caméra, Imprimante, NAS et 1 autre.");
  assert.deepEqual(blocks({closes: ["a"]}, "observe", 1), [["info", "À l’application",
    "1 incident ouvert sera clos comme « suite à un réglage » : Imprimante.",
    "L’absence de cet équipement n’ouvrira plus d’incident et n’enverra plus d’alerte. Son état ne change pas."]]);
  assert.deepEqual(blocks({closes: ["a", "b"]}, "ignore"), [["info", "À l’application",
    "2 incidents ouverts seront clos : ces fiches sont retirées de la configuration.",
    "Ces 4 fiches quittent le réseau supervisé : leur état ne sera plus lu."]]);
  assert.deepEqual(blocks({opens: ["e"], closes: []}, "supervise"), [["warning", "À l’application",
    "Un incident s’ouvrira aussitôt pour 1 équipement qui ne répond pas : Sonde 2."]]);
  // Without an incident to open or close the window stays as it is.
  assert.deepEqual(blocks({closes: [], opens: []}, "observe"), []);
});
