// The Week view of the Journal: its sentence, its figures and the words of each line, in every language.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle, languages } from "./bundle-source.mjs";

const panel = runInNewContext(bundle + "\n({weekHeadline, weekFigures, weekPointLine, weekChangeLine, topologyLocale})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date});
const {weekHeadline, weekFigures, weekPointLine, weekChangeLine, topologyLocale} = panel;
const plain = value => JSON.parse(JSON.stringify(value)), spaces = text => text.replace(/[\u00a0\u202f]/g, " ");
const words = language => topologyLocale(language).messages;
const quiet = {start: 0, end: 604800, first: "2026-12-19", last: "2026-12-25", partial: false, unmeasured: 0, internet: {outages: 0, seconds: 0, measured: true},
  faults: {count: 0, items: []}, absences: {count: 0, seconds: 0, devices: 0, items: []}, discovered: 0, latency: null, look: [], changes: []};
const text = line => spaces(line.parts.map(part => typeof part === "string" ? part : part.name).join(""));
const point = (item, language = "fr") => { const line = plain(weekPointLine(words(language), language, "Europe/Paris", item)); return [text(line), spaces(line.detail)]; };
const change = (item, language = "fr") => { const line = plain(weekChangeLine(words(language), language, item)); return [text(line), spaces(line.detail)]; };

test("a calm week says so, and how many things ask for a look", () => {
  assert.equal(weekHeadline(words("fr"), "fr", quiet), "Une semaine calme · rien à regarder");
  assert.equal(weekHeadline(words("fr"), "fr", {...quiet, look: [{kind: "waiting", count: 1}]}), "Une semaine calme · 1 point à regarder");
  assert.equal(weekHeadline(words("en"), "en", {...quiet, internet: {outages: 1, seconds: 60, measured: true}, look: [1, 2]}), "An eventful week · 2 things to look at");
});

test("the figures agree with their count and name what they rest on", () => {
  const read = (week, language = "fr") => plain(weekFigures(words(language), language, {...quiet, ...week})).map(item => [item.key, spaces(item.value), spaces(item.text), item.tone].join("|"));
  assert.deepEqual(read({}), ["internet|0|coupure Internet|good", "faults|0|panne|good", "absences|0|courte absence|", "discovered|0|appareil découvert|"]);
  const absences = {count: 3, seconds: 360, devices: 2, items: [{name: "Hall"}, {name: "Cave"}]};
  assert.deepEqual(read({internet: {outages: 2, seconds: 370, measured: true}, faults: {count: 1, items: []}, absences, discovered: 18, latency: 33}),
    ["internet|2|coupures Internet · 6 min 10 s|warn", "faults|1|panne|warn", "absences|3|courtes absences · 6 min · Hall et Cave|", "discovered|18|appareils découverts|", "latency|33 ms|de latence médiane|"]);
  assert.equal(read({internet: {outages: 0, seconds: 0, measured: false}})[0], "internet|—|accès Internet non mesuré|");
  assert.equal(read({absences: {...absences, devices: 5}})[2], "absences|3|courtes absences · 6 min|");
  const looked = {latency: 33, look: [{kind: "recurring", what: "latency", hour: 12, dates: []}]};
  assert.ok(read(looked).at(-1).endsWith("|warn"));
  // Languages that count differently: 2 and 5 do not read alike.
  assert.ok(read({faults: {count: 2, items: []}}, "pl")[1].startsWith("faults|2|awarie|"));
  assert.ok(read({faults: {count: 5, items: []}}, "pl")[1].startsWith("faults|5|awarii|"));
});

test("what asks for a look, line by line", () => {
  assert.deepEqual(point({kind: "recurring", what: "latency", hour: 20, dates: ["2026-12-19", "2026-12-22"], median: 147, baseline: 33}),
    ["Latence élevée de 20:00 à 00:00", "147 ms, contre 33 ms · 19 déc., 22 déc."]);
  assert.deepEqual(point({kind: "recurring", what: "degraded", hour: 0, dates: []}), ["Réseau local perturbé de 00:00 à 04:00", ""]);
  assert.deepEqual(point({kind: "sources", names: ["Ping", "Passerelle"]}), ["Ne répondent plus : Ping et Passerelle", ""]);
  assert.deepEqual(point({kind: "unstable", node_id: "a", name: "Hall", count: 9}), ["Hall · change souvent d’état", "9 fois"]);
  const radio = {kind: "radio_unstable", node_id: "a", name: "Hall", count: 37, band_ghz: 5, channels: [100, 116], dates: ["2026-12-19", "2026-12-22"]};
  assert.deepEqual(point({...radio, index: 2}), ["Hall · La radio 5 GHz – 2 a changé de canal 37 fois sans se fixer (canaux 100 et 116)", "19 déc., 22 déc."]);
  assert.equal(point({...radio, channels: []})[0], "Hall · La radio 5 GHz a changé de canal 37 fois sans se fixer");
  assert.deepEqual(point({kind: "weak", clients: ["a", "b"], names: ["Enceinte", "Prise"], signal_dbm: -91}), ["Signal Wi-Fi faible : Enceinte, Prise", "−91 dBm"]);
  assert.deepEqual(point({kind: "wifi", count: 2}), ["Conseils Wi-Fi à lire : 2", "Wi-Fi › Conseils"]);
  assert.deepEqual(point({kind: "waiting", count: 3}), ["Nouveaux appareils à trier : 3", "Administration › Appareils"]);
  assert.equal(point({kind: "fault_open", node_id: "a", name: "Hall", since: 1798000000})[0], "Hall · Ne répond plus");
});

test("what changed, line by line", () => {
  const subject = {node_id: "a", name: "Hall", dates: ["2026-12-23", "2026-12-24"]};
  assert.deepEqual(change({kind: "equipment", added: 3, removed: 12}), ["Équipements · ajoutés : 3 · supprimés : 12", ""]);
  assert.deepEqual(change({kind: "channel", ...subject, band_ghz: 2.4, path: [1, 11, 6]}), ["Hall · 2,4 GHz · canal 1 → 11 → 6", "23 déc., 24 déc."]);
  assert.equal(change({kind: "channel", ...subject, band_ghz: 5, index: 2, path: [100]})[0], "Hall · 5 GHz – 2 · canal 100");
  assert.equal(change({kind: "security", ...subject, ssid: "Demo", before: "wpa2", after: "wpa2_wpa3"})[0], "Hall · Le réseau Demo est passé de WPA2 à WPA2 et WPA3");
  assert.equal(change({kind: "address", ...subject, before: "192.0.2.1", after: null})[0], "Hall · Adresse IP modifiée · 192.0.2.1 → —");
  assert.equal(change({kind: "infra_dhcp_server", ...subject, node_id: null, name: "Home Assistant", before: "192.0.2.1", after: "192.0.2.9"})[0],
    "Home Assistant · Changement de serveur DHCP · 192.0.2.1 → 192.0.2.9");
  assert.deepEqual([change({kind: "addresses", count: 2})[0], change({kind: "settings", count: 4})[0]], ["Autres adresses changées : 2", "Réglages enregistrés : 4"]);
});

test("every language says every line without a hole", () => {
  const points = [{kind: "fault_open", node_id: "a", name: "Hall", since: 1798000000}, {kind: "sources", names: ["Ping"]},
    ...["latency", "wan", "lan", "degraded"].map(what => ({kind: "recurring", what, hour: 12, dates: ["2026-12-19"], median: 147, baseline: 33})),
    ...[1, 2, 5].map(count => ({kind: "unstable", node_id: "a", name: "Hall", count})),
    ...[1, 2, 5, 21].map(count => ({kind: "radio_unstable", node_id: "a", name: "Hall", count, band_ghz: 2.4, channels: [1, 6, 11], dates: ["2026-12-19"]})), {kind: "weak", clients: ["a"], names: ["Hall"], signal_dbm: -91},
    {kind: "wifi", count: 1}, {kind: "waiting", count: 1}];
  const subject = {node_id: "a", name: "Hall", dates: ["2026-12-23"]};
  const changes = [{kind: "equipment", added: 1, removed: 2, moved: 3, merged: 4}, {kind: "channel", ...subject, band_ghz: 5, path: [36, 100]},
    {kind: "security", ...subject, ssid: "Demo", before: "open", after: "wpa2+wpa3"}, ...["address", "infra_gateway", "infra_gateway_mac", "infra_dhcp_server"].map(kind => ({kind, ...subject, before: "a", after: "b"})),
    {kind: "addresses", count: 1}, {kind: "settings", count: 1}];
  for (const language of languages) {
    for (const line of [...points.map(item => point(item, language)), ...changes.map(item => change(item, language))])
      assert.ok(line[0] && !/[{}]|undefined|null/.test(line.join(" ")), language + ": " + line.join(" | "));
    for (const count of [0, 1, 2, 5, 21]) {
      const figures = plain(weekFigures(words(language), language, {...quiet, internet: {outages: count, seconds: 60, measured: true}, faults: {count, items: []},
        absences: {count, seconds: 0, devices: 0, items: []}, discovered: count, latency: 20}));
      for (const figure of figures) assert.ok(figure.text && !/[{}\d]/.test(figure.text.replace(/·.*/, "")), language + ": " + figure.text);
      assert.ok(!/[{}]/.test(weekHeadline(words(language), language, {...quiet, look: Array(count).fill({})})), language);
    }
  }
});
