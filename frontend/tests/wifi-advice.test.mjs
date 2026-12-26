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
const names = {box: "Passerelle", router: "Routeur", hall: "Hall", speaker: "Enceinte"}, limits = {radio_loaded_percent: 70, signal_fair_dbm: -70};
const say = (item, language = "fr") => plain(adviceWords(topologyLocale(language).messages, language, {level: "act", aside: false, ...item}, id => names[id], limits));

const lines = told => told.plan.map(line => [line.name, line.from, line.to, line.state].filter(Boolean).map(spaces).join(" | "));
const home = [{name: "Thread", channel: 15, state: "freed"}, {name: "Zigbee ZHA", channel: 25, state: "clear"}];
const wide = {kind: "plan", why: "wide", band_ghz: 2.4, width: 20, utilization: [31, 55], home, places: [
  {radios: [{node_id: "box"}], from: {channel: 6, width: 20}}, {radios: [{node_id: "router"}, {node_id: "hall"}], from: {channel: 1, width: 40}, to: {channel: 1, width: 20}, neighbours: 0}]};
const shared = {kind: "plan", why: "shared", level: "info", band_ghz: 5, width: 80, apart: true, utilization: [18, 27], places: [
  {radios: [{node_id: "box"}], from: {channel: 100, width: 160}, to: {channel: 52, width: 80}, neighbours: 3, radar: true}, {radios: [{node_id: "router", index: 2}], from: {channel: 100, width: 160}}]};

test("a band is one arrangement: what changes first, what does not, then Zigbee and Thread", () => {
  const told = say(wide);
  assert.equal(spaces(told.title), "2,4 GHz : tout en 20 MHz");
  assert.equal(told.text, "En 40 MHz, une borne prend la place de deux canaux et gêne ses voisines.");
  assert.deepEqual(lines(told), ["Routeur et Hall | canal 1 · 40 MHz | canal 1 · 20 MHz", "Passerelle | canal 6 · 20 MHz", "Thread | canal 15 | sera dégagé", "Zigbee ZHA | canal 25 | déjà dégagé"]);
  assert.deepEqual([told.plan.map(line => line.good), told.notes, told.todo], [[false, false, true, true], "", ""]);
});

test("without an analysis the neighbours are said not to be counted, with one they are", () => {
  const [box, main] = wide.places, notes = neighbours => spaces(say({...wide, places: [box, {...main, neighbours}]}).notes);
  assert.match(notes(undefined), /^Les réseaux voisins ne sont pas comptés/);
  assert.equal(notes(2), "Réseaux voisins entendus sur le canal 1 : 2.");
});

test("two networks in one place: a narrower channel each, useful only once it slows down", () => {
  const told = say(shared);
  assert.equal(spaces(told.title), "5 GHz : passer en 80 MHz");
  assert.equal(spaces(told.text), "En 160 MHz, des réseaux se partagent la même place. En 80 MHz, chacun a la sienne. Canal occupé 18 % – 27 % du temps, sous le seuil de 70 %. Utile seulement si ça ralentit.");
  assert.deepEqual(lines(told), ["Passerelle | canal 100 · 160 MHz | canal 52 · 80 MHz", "Routeur (5 GHz – 2) | canal 100 · 160 MHz"]);
  assert.match(spaces(told.notes), /^Réseaux voisins entendus sur le canal 52 : 3\..*radars/);
  const busy = say({...shared, level: "act", utilization: [82, 82], apart: undefined});
  assert.equal(spaces(busy.text), "Des réseaux utilisent les mêmes fréquences et parlent chacun leur tour. Canal occupé 82 % du temps, au-dessus du seuil de 70 %.");
  const stuck = say({...shared, width: undefined, places: shared.places.map(({radios, from}) => ({radios, from}))});
  assert.match(spaces(stuck.title), /plusieurs réseaux au même endroit/);
  assert.match(stuck.text, /Aucune autre place ne convient mieux pour l’instant\.$/);
  assert.equal(stuck.notes, "", "nothing changes: nothing is left to say of a channel to take");
});

test("Zigbee and Thread under the Wi-Fi: which side moves", () => {
  const stays = [{radios: [{node_id: "router"}], from: {channel: 1, width: 20}}];
  const told = say({kind: "plan", why: "near", level: "info", band_ghz: 2.4, places: stays, home: [{name: "Thread", channel: 12, to: 25}, {name: "Zigbee2MQTT", channel: 20, state: "under"}]});
  assert.equal(told.title, "Sous votre Wi-Fi : Thread (canal 12)");
  assert.match(told.text, /^Votre Wi-Fi recouvre Thread \(canal 12\)\./);
  assert.deepEqual(lines(told), ["Routeur | canal 1 · 20 MHz", "Thread | canal 12 | canal 25", "Zigbee2MQTT | canal 20 | sous votre Wi-Fi"]);
  assert.match(told.notes, /^Quand un réseau Zigbee ou Thread change de canal/);
  const wifi = say({kind: "plan", why: "near", band_ghz: 2.4, home: [{name: "Thread", channel: 12, state: "freed"}], places: [{...stays[0], to: {channel: 6, width: 20}, neighbours: 0}]});
  assert.equal(spaces(wifi.title), "2,4 GHz : mieux répartir vos réseaux");
  assert.match(wifi.text, /recouvre Thread \(canal 12\)/);
  assert.deepEqual(lines(say({...wide, home: [{name: "Thread", channel: 22}]})).at(-1), "Thread | canal 22", "nothing is said of what is not known");
});

test("a busy channel says whose traffic it is, and sends to 5 GHz the devices that can", () => {
  const item = {kind: "loaded", level: "info", band_ghz: 2.4, radios: [{node_id: "box"}], channel: 6, utilization: [80, 80]};
  assert.match(say({...item, own: true}).text, /C’est surtout le trafic de vos appareils/);
  assert.match(say({...item, unknown: true}).text, /rien ne dit si ce trafic est le vôtre/);
  assert.match(say(item).text, / Aucun autre canal n’est nettement plus calme\.$/);
  assert.deepEqual([say(item).todo, say({...item, faster: true}).todo, say({...item, faster: true}).lead], ["", "Connectez au 5 GHz les appareils qui le peuvent.", ""]);
});

test("a weak signal is said to drop only far under the fair level, and names a network only when it has its own", () => {
  const clients = [{node_id: "speaker", signal_dbm: -91, band_ghz: 5}];
  const told = say({kind: "weak", clients, network: "Demo-2G"});
  assert.deepEqual([told.title, told.text], ["1 appareil capte mal", "Sous −80 dBm, des coupures sont probables."]);
  assert.match(told.todo, /^le connecter au réseau Demo-2G, en 2,4 GHz/);
  assert.match(say({kind: "weak", clients: [...clients, ...clients], network: "Demo-2G"}).todo, /^les connecter au réseau/);
  assert.deepEqual([clients, [...clients, ...clients]].map(list => say({kind: "weak", clients: list}).todo), ["le rapprocher d’une borne, ou rapprocher une borne de lui.", "les rapprocher d’une borne, ou rapprocher une borne d’eux."]);
  assert.deepEqual([say({kind: "weak", level: "info", clients}).text, /réseau/.test(say({kind: "weak", clients}).todo)], ["", false]);
});

test("every kind reads whole in every language", () => {
  const radios = [{node_id: "router"}], place = {radios, from: {channel: 6, width: 20}}, moved = {...place, to: {channel: 11, width: 20}};
  const plan = {kind: "plan", band_ghz: 2.4, places: [moved, place], home: [...home, {name: "A", channel: 12, to: 20}, {name: "B", channel: 13, state: "under"}, {name: "C", channel: 14}]};
  const kinds = [wide, shared, {...shared, apart: undefined}, {...shared, width: undefined, places: [place]}, ...["overlap", "crowded", "near", "load"].map(why => ({...plan, why})),
    {...plan, why: "near", places: [place]}, {...plan, why: "crowded", level: "info", places: [{...moved, neighbours: 4, radar: true}]},
    ...[{own: true}, {unknown: true}, {}, {faster: true}].map(whose => ({kind: "loaded", band_ghz: 2.4, radios, channel: 1, utilization: [80, 80], ...whose})),
    {kind: "idle", band_ghz: 2.4, radios, channel: 6, utilization: [55, 55]},
    ...[1, 3, 5].map(count => ({kind: "weak", clients: Array(count).fill({node_id: "speaker", signal_dbm: -90}), network: "Demo"}))];
  for (const language of languages) for (const item of kinds) {
    const told = say(item, language), text = JSON.stringify(told);
    assert.ok(told.title && !/\{\w+\}|undefined/.test(text), language + " " + item.kind + ": " + text);
  }
});

test("only what asks for something is counted", () => {
  assert.equal(adviceToDo({advice: [{level: "act", aside: false}, {level: "act", aside: true}, {level: "info", aside: false}]}), 1);
  assert.equal(adviceToDo(undefined), 0);
});

test("the radios of one network on one channel make one line, marked while some advice is about it", () => {
  const radio = (node_id, network, channel, low, high, more = {}) => ({node_id, band_ghz: 2.4, channel, width: high - low, low, high, network, ...more});
  const answer = {home: [{name: "Thread", channel: 20, low: 2449, high: 2451}], radios: [radio("box", 0, 6, 2427, 2447), radio("router", 1, 1, 2402, 2442, {utilization: 30}), radio("hall", 1, 1, 2402, 2442, {utilization: 35})],
    advice: [{kind: "plan", band_ghz: 2.4, aside: false, radios: [{node_id: "router"}], home: [{name: "Thread", channel: 20, state: "freed"}]}]};
  const bars = plain(channelBars(answer, 2.4, id => names[id]));
  assert.deepEqual(bars.map(bar => [bar.name, bar.utilization ?? null, bar.told]), [["Routeur + 1", 35, true], ["Passerelle", null, false], ["Thread", null, true]]);
  assert.equal(bars[2].nodeId, undefined, "Thread opens no record");
  answer.advice[0].home[0].state = "clear";
  assert.equal(channelBars(answer, 2.4, id => names[id])[2].told, false, "out of the Wi-Fi, nothing is about it");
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

test("a load and a state never ask again, a channel, a width or a signal that falls do", () => {
  const signature = (heard = {}, link = {}) => adviceSignature({thresholds: limits, nodes: [{node_id: "a", heard_radios: [{bssid: "b", channel: 1, utilization: 41, stations: 2, ...heard}],
    link_quality: {signal_level: "weak", signal_dbm: -81, ...link}, effective_status: "online"}]});
  assert.equal(signature({utilization: 87, stations: 3}, {signal_dbm: -80}), signature(), "the loads are averages over ten minutes: the time of the reading follows them");
  assert.notEqual(signature({channel_width_mhz: 40}), signature());
  assert.notEqual(signature({channel: 6}), signature());
  assert.notEqual(signature({stations: 0}), signature());
  assert.notEqual(signature({}, {signal_level: "fair"}), signature());
});
