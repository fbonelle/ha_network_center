// What stops with an equipment: the sentence beside each weak point, its level, and what makes
// the answer of the backend out of date.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle, languages } from "./bundle-source.mjs";

const panel = runInNewContext(bundle + "\n({impactNote, impactLevel, impactSignature, movesAttachment, topologyLocale})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date});
const {impactNote, impactLevel, impactSignature, movesAttachment, topologyLocale} = panel;
const fr = topologyLocale("fr").messages;
const carrier = more => ({node_id: "a", carries: 4, cut: 0, movable: 0, local: 0, others: 0, silences: false, ...more});
const note = (more, kind) => impactNote(fr, "fr", carrier(more), kind).replace(/[\u00a0\u202f]/g, " ");

test("each weak point says what depends on it and who would take over", () => {
  assert.equal(note({local: 21, silences: true}, "gateway"), "Home Assistant en dépend · 21 gardent le réseau local, sans Internet");
  assert.equal(note({local: 1, cut: 3}, "gateway"), "1 garde le réseau local, sans Internet");
  assert.equal(note({cut: 20, silences: true}, "router"), "Home Assistant en dépend · Aucun autre routeur ne prendrait le relais");
  assert.equal(note({cut: 2}, "access_point"), "Aucune autre borne ne prendrait le relais");
  assert.equal(note({cut: 1, movable: 3, others: 1}, "access_point"), "1 autre borne diffuse le même réseau");
  assert.equal(note({movable: 3, others: 2}, "switch"), "2 autres bornes diffusent le même réseau");
  assert.equal(note({cut: 2}, "switch"), "Rien d’autre ne les relie au réseau");
  assert.equal(note({}, "switch"), "", "nothing depends on it");
});

test("an alert that cannot leave outranks the devices cut off", () => {
  assert.equal(impactLevel({silences: true, cut: 0}), "silences");
  assert.equal(impactLevel({silences: false, cut: 1}), "cut");
  assert.equal(impactLevel({silences: false, cut: 0}), "spared");
});

test("only an attachment, a radio or the place of Home Assistant asks for a new answer", () => {
  const node = more => ({node_id: "a", node_type: "device", parent_id: "b", effective_status: "online", ...more});
  const signature = (more, observer = "a") => impactSignature({nodes: [node(more)], observer_node_id: observer});
  assert.equal(signature({effective_status: "offline", name: "Other", traffic_mbps: 3}), signature({}));
  for (const more of [{parent_id: "c"}, {wifi_radios: []}, {observed_ssid: "Demo"}, {wifi_band_ghz: 5}, {node_type: "switch"}])
    assert.notEqual(signature(more), signature({}), JSON.stringify(more));
  assert.notEqual(signature({}, "b"), signature({}));
  assert.equal(movesAttachment({observed_wifi_parent_id: "c"}), true);
  assert.equal(movesAttachment({effective_status: "offline"}), false);
});

test("every language words each note", () => {
  for (const language of languages) {
    const m = topologyLocale(language).messages;
    for (const [more, kind] of [[{local: 2, silences: true}, "gateway"], [{cut: 2}, "router"], [{cut: 2}, "access_point"], [{cut: 2}, "switch"], [{movable: 5, others: 5}, "switch"]])
      assert.ok(impactNote(m, language, carrier(more), kind).length > 5 && !impactNote(m, language, carrier(more), kind).includes("{"), language);
  }
});
