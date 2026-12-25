// Wi-Fi advice: the sentences of each kind in every language, the lines of a band and its scale,
// and what makes the answer of the backend out of date.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle, languages } from "./bundle-source.mjs";

const panel = runInNewContext(bundle + "\n({adviceWords, adviceToDo, adviceSignature, channelBars, channelScale, topologyLocale})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date});
const {adviceWords, adviceToDo, adviceSignature, channelBars, channelScale, topologyLocale} = panel;
const plain = value => JSON.parse(JSON.stringify(value));
const spaces = text => text.replace(/[\u00a0\u202f]/g, " ");
const names = {box: "Livebox", router: "Routeur", hall: "Hall", speaker: "Enceinte"}, limits = {radio_loaded_percent: 70, signal_fair_dbm: -70};
const say = (item, language = "fr") => plain(adviceWords(topologyLocale(language).messages, language, {level: "act", aside: false, ...item}, id => names[id], limits));

test("a wide channel names its radios, those it covers, and promises nothing", () => {
  const told = say({kind: "wide", band_ghz: 2.4, radios: [{node_id: "router"}, {node_id: "hall"}], others: [{node_id: "box"}]});
  assert.equal(told.text, "Canal de 40 MHz sur Routeur et Hall. Il prend la place de deux canaux et recouvre en partie celui d’à côté, pris par Livebox.");
  assert.equal(told.todo, "passer le 2,4 GHz en 20 MHz sur Routeur et Hall. Rien à changer sur vos appareils.");
  assert.equal(told.basis, "Le chevauchement est certain ; la gêne réelle n’est pas mesurée.");
  assert.match(say({kind: "wide", either: true, band_ghz: 2.4, radios: [{node_id: "router"}], others: [{node_id: "box"}]}).text, /au moins une/);
});

test("two networks in one place: what each one could take, now or only if it slows down", () => {
  const item = {kind: "shared", level: "info", band_ghz: 5, radios: [{node_id: "box"}, {node_id: "router", index: 2}], utilization: [18, 27]};
  const both = say({...item, split: {width: 80, channels: [100, 116]}});
  assert.equal(spaces(both.text), "Livebox et Routeur (5 GHz – 2) utilisent les mêmes fréquences et parlent chacun leur tour. Canal occupé 18 % – 27 % du temps, sous le seuil de 70 %.");
  assert.deepEqual([both.lead, both.todo], ["Si ça ralentit :", "passer les deux réseaux en 80 MHz, l’un sur le canal 100, l’autre sur le canal 116."]);
  assert.equal(say({...item, split: {width: 80, channels: [36], moving: [{node_id: "router"}]}}).todo, "passer Routeur en 80 MHz sur le canal 36.");
  const busy = say({...item, level: "act", utilization: [82, 82]});
  assert.equal(busy.lead, "À faire :");
  assert.match(spaces(busy.text), /occupé 82 % du temps, au-dessus du seuil/);
  assert.match(busy.todo, /répartir/);
});

test("a weak signal is said to drop only far under the fair level, and names a network only when it has its own", () => {
  const clients = [{node_id: "speaker", signal_dbm: -91, band_ghz: 5}];
  const told = say({kind: "weak", clients, network: "Demo-2G"});
  assert.deepEqual([told.title, told.text], ["1 appareil capte mal", "Sous −80 dBm, des coupures sont probables."]);
  assert.match(told.todo, /réseau Demo-2G, en 2,4 GHz/);
  assert.deepEqual([say({kind: "weak", level: "info", clients}).text, /réseau/.test(say({kind: "weak", clients}).todo)], ["", false]);
});

test("every kind reads whole in every language", () => {
  const radios = [{node_id: "router"}], others = [{node_id: "box"}];
  const kinds = [{kind: "wide", band_ghz: 2.4, radios, others}, {kind: "wide", either: true, band_ghz: 2.4, radios, others}, {kind: "between", band_ghz: 2.4, radios, others, channels: [1, 6, 11]},
    {kind: "shared", band_ghz: 5, radios, utilization: [1, 9]}, {kind: "loaded", band_ghz: 2.4, radios, channel: 1, utilization: [80, 80], quiet: {channel: 11, utilization: 20}},
    {kind: "loaded", band_ghz: 5, radios, channel: 36, utilization: [80, 80]}, {kind: "idle", band_ghz: 2.4, radios, channel: 6, utilization: [55, 55]},
    ...[1, 3, 5].map(count => ({kind: "weak", clients: Array(count).fill({node_id: "speaker", signal_dbm: -90}), network: "Demo"}))];
  for (const language of languages) for (const item of kinds) {
    const told = say(item, language), text = Object.values(told).join(" ");
    assert.ok(told.title && !/[{}]|undefined/.test(text), language + " " + item.kind + ": " + text);
  }
});

test("only what asks for something is counted", () => {
  assert.equal(adviceToDo({advice: [{level: "act", aside: false}, {level: "act", aside: true}, {level: "info", aside: false}]}), 1);
  assert.equal(adviceToDo(undefined), 0);
});

test("the radios of one network on one channel make one line, marked while some advice is about it", () => {
  const radio = (node_id, network, channel, low, high, more = {}) => ({node_id, band_ghz: 2.4, channel, width: high - low, low, high, network, ...more});
  const answer = {radios: [radio("box", 0, 6, 2427, 2447), radio("router", 1, 1, 2402, 2442, {utilization: 30}), radio("hall", 1, 1, 2402, 2442, {utilization: 35})],
    advice: [{kind: "wide", band_ghz: 2.4, aside: false, radios: [{node_id: "router"}]}]};
  const bars = plain(channelBars(answer, 2.4, id => names[id]));
  assert.deepEqual(bars.map(bar => [bar.name, bar.utilization ?? null, bar.told]), [["Routeur + 1", 35, true], ["Livebox", null, false]]);
  answer.advice[0].aside = true;
  assert.equal(channelBars(answer, 2.4, id => names[id]).some(bar => bar.told), false);
  assert.equal(channelBars(answer, 5, id => names[id]).length, 0);
});

test("a band is drawn from its first to its last frequency, further when a radio stands above", () => {
  assert.deepEqual(plain(channelScale(2.4, [])), {low: 2400, high: 2484, ticks: [1, 3, 5, 7, 9, 11, 13].map(channel => [channel, 2407 + 5 * channel])});
  assert.equal(channelScale(5, []).high, 5735);
  assert.deepEqual(plain(channelScale(5, [{high: 5815}])).ticks.at(-1), [144, 5720]);
  assert.deepEqual(plain(channelScale(5, [{high: 5895}])).ticks.at(-1), [165, 5825]);
  assert.ok(channelScale(6, [{high: 7105}]).high > 7105);
});

test("a load asks again by steps, a state never", () => {
  const signature = (heard = {}, link = {}) => adviceSignature({thresholds: limits, nodes: [{node_id: "a", heard_radios: [{bssid: "b", channel: 1, utilization: 41, stations: 2, ...heard}],
    link_quality: {signal_level: "weak", signal_dbm: -81, ...link}, effective_status: "online"}]});
  assert.equal(signature({utilization: 47, stations: 3}, {signal_dbm: -80}), signature());
  assert.notEqual(signature({utilization: 52}), signature());
  assert.notEqual(signature({channel: 6}), signature());
  assert.notEqual(signature({stations: 0}), signature());
  assert.notEqual(signature({}, {signal_level: "fair"}), signature());
});
