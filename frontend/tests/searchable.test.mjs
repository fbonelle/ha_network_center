// What the searches of the panel compare (searchable): one spelling, and no change to an address.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";

const {searchable} = runInNewContext(bundle + "\n({searchable})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date, URL, console, document: {createElement: () => ({})}});
const finds = (typed, text) => searchable(text).includes(searchable(typed));

test("a search minds neither case, accents nor the spelling of Wi-Fi", () => {
  for (const [typed, text] of [["reseau", "Centre réseau"], ["RÉSEAU", "centre reseau"], ["wifi", "Écouteur Wi-Fi"], ["wi-fi", "Ecouteur WiFi"],
    ["Wi Fi", "Wi\u2011Fi listener"], ["wi-", "Borne Wi-Fi"], ["sitovy", "Síťový přepínač"], ["мережевии", "Мережевий центр"]]) assert.ok(finds(typed, text), typed + " in " + text);
  assert.ok(!finds("wifi", "Kiwi filter"), "a word that only ends like it is another word");
});

test("an address reads as it is written, but for its case", () => {
  for (const exact of ["192.0.2.41", "02:00:5e:10:00:0d", "02-00-5e-10-00-0d", "demo_wifi-2", "Demo-IoT", "sensor.demo_1"]) assert.equal(searchable(exact), exact.toLowerCase());
  assert.ok(!finds("192.0.2.4", "192.0.24.1"));
});
