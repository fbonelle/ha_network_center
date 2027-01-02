// Wi-Fi advice: the sentences of each kind, for each of the two things a band may be for, in every language, the lines of a band and its scale,
// and what makes the answer of the backend out of date.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle, languages } from "./bundle-source.mjs";

const panel = runInNewContext(bundle + "\n({adviceWords, adviceToDo, adviceSignature, bandNotes, unheardNotes, channelBars, channelScale, topologyLocale})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date});
const {adviceWords, adviceToDo, adviceSignature, bandNotes, unheardNotes, channelBars, channelScale, topologyLocale} = panel;
const plain = value => JSON.parse(JSON.stringify(value));
const spaces = text => text.replace(/[\u00a0\u202f]/g, " ");
const names = {box: "Passerelle", router: "Routeur", hall: "Hall", speaker: "Enceinte"}, limits = {radio_loaded_percent: 70, signal_fair_dbm: -70};
const say = (item, language = "fr") => plain(adviceWords(topologyLocale(language).messages, language, {level: "act", aside: false, ...item}, id => names[id], limits));

const lines = told => told.plan.map(line => [line.name, line.from, line.to, line.state].filter(Boolean).map(spaces).join(" | "));
const home = [{name: "Thread", channel: 15, state: "freed"}, {name: "Zigbee ZHA", channel: 25, state: "clear"}];
const compatible = {mode: "compatibility"}, fast = {mode: "performance"};
const box = {radios: [{node_id: "box"}], from: {channel: 6, width: 20}}, main = {radios: [{node_id: "router"}, {node_id: "hall"}], main: true, from: {channel: 1, width: 40}};
const wide = {kind: "plan", why: "wide", band_ghz: 2.4, ...compatible, width: 20, each: true, utilization: [31, 55], home, places: [box, {...main, to: {channel: 1, width: 20}, neighbours: 0}]};
const fiveBox = {radios: [{node_id: "box"}], from: {channel: 100, width: 160}}, fiveMain = {radios: [{node_id: "router", index: 2}], main: true, from: {channel: 100, width: 160}};
const shared = {kind: "plan", why: "shared", level: "info", band_ghz: 5, ...fast, width: 80, each: true, apart: true, utilization: [18, 27], places: [
  {...fiveBox, to: {channel: 52, width: 80}, neighbours: 3, radar: true}, fiveMain]};
const read = item => { const words = say(item); return [words.title, words.text, words.notes].map(spaces); };

test("a band is one arrangement: what changes first, what does not, then Zigbee and Thread", () => {
  const words = say(wide);
  assert.equal(spaces(words.title), "Tout en 20 MHz, chacun son canal");
  assert.equal(spaces(words.text), "Tous les appareils savent utiliser 20 MHz, et beaucoup rien d’autre en 2,4 GHz. En 40 MHz, une borne prend la place de deux canaux et gêne ses voisines.");
  assert.deepEqual(lines(words), ["Routeur et Hall | canal 1 · 40 MHz | canal 1 · 20 MHz", "Passerelle | canal 6 · 20 MHz", "Thread | canal 15 | sera dégagé", "Zigbee ZHA | canal 25 | déjà dégagé"]);
  assert.deepEqual([words.plan.map(line => line.good), spaces(words.notes), words.todo], [[false, false, true, true], "Zigbee et Thread ne bougent pas : c’est le Wi-Fi qui leur laisse la place.", ""]);
  assert.equal(say({...wide, home: [...home, {name: "C", channel: 12, covered: true, state: "under"}]}).notes, "", "the Wi-Fi does not leave the place to all of them");
  assert.equal(spaces(say({...wide, each: undefined}).title), "Tout en 20 MHz", "two networks still share a channel: each is not said to have its own");
});

test("without an analysis the neighbours are said not to be counted, with one they are", () => {
  const notes = place => spaces(say({...wide, home: [], places: [box, {...main, ...place}]}).notes);
  assert.match(notes({to: {channel: 11, width: 20}}), /^Les réseaux voisins ne sont pas comptés/);
  assert.equal(notes({to: {channel: 11, width: 20}, neighbours: 2}), "Réseaux voisins entendus sur le canal 11 : 2.");
  assert.equal(notes({to: {channel: 1, width: 20}, neighbours: 2}), "", "it stays on its channel: its neighbours are no news");
});

test("2.4 GHz at the most speed: 40 MHz stays when the others can leave the place, or goes when its channels are busy", () => {
  const keep = {...wide, ...fast, why: "keep", width: undefined, each: undefined, home: [{name: "Thread", channel: 15, to: 20}, home[1]],
    places: [{...box, to: {channel: 11, width: 20}, neighbours: 2}, main]};
  const words = say(keep);
  assert.deepEqual([words.title, words.text].map(spaces), ["Garder 40 MHz, en déplaçant les autres", "Votre réseau principal garde ses 40 MHz si les autres lui laissent la place."]);
  assert.deepEqual(lines(words), ["Passerelle | canal 6 · 20 MHz | canal 11 · 20 MHz", "Routeur et Hall | canal 1 · 40 MHz", "Thread | canal 15 | canal 20", "Zigbee ZHA | canal 25 | déjà dégagé"]);
  assert.equal(spaces(words.notes), "Réseaux voisins entendus sur le canal 11 : 2. Seuls les appareils qui savent utiliser 40 MHz y gagnent."
    + " Quand un réseau Zigbee ou Thread change de canal, certains de ses appareils doivent parfois être associés de nouveau.");
  // A main network that moves itself does not keep its width by moving the others.
  assert.equal(spaces(say({...keep, places: [box, {...main, to: {channel: 11, width: 40}}]}).title), "Garder 40 MHz, sur un autre canal");
  const [title, text, notes] = read({...wide, ...fast});
  assert.deepEqual([title, notes], ["Passer en 20 MHz", ""], "Zigbee and Thread are not said to stay where they are: in this mode they may be asked to move");
  assert.match(text, /^Les canaux que recouvre le 40 MHz sont trop occupés/);
});

test("5 GHz for every device: 80 MHz at most, the main network away from the radars", () => {
  const narrow = {...shared, ...compatible, why: "narrow", no_radar: true};
  const [title, text, notes] = read(narrow);
  assert.deepEqual([title, text], ["80 MHz au plus, chacun sa place", "Beaucoup d’appareils ne vont pas au-delà de 80 MHz. En 160 MHz, des réseaux se partagent la même place. En 80 MHz, chacun a la sienne."]);
  assert.match(notes, /^Réseaux voisins entendus sur le canal 52 : 3\. Votre réseau principal est bien placé : tous les appareils voient les canaux 36 à 48.*radars/);
  // Asked to leave a channel a radar can stop, it is not said to stand well: the reason is told.
  assert.match(read({...narrow, no_radar: undefined, off_radar: true})[2], /^Réseaux voisins entendus sur le canal 52 : 3\. Certains appareils ne voient pas les canaux 52 à 144, et un radar/);
  assert.deepEqual(read({...narrow, each: undefined, apart: undefined}).slice(0, 2), ["80 MHz au plus", "Beaucoup d’appareils ne vont pas au-delà de 80 MHz."]);
  const radar = read({...narrow, why: "radar", no_radar: undefined, off_radar: true, width: undefined, apart: undefined, places: [{...fiveMain, from: {channel: 100, width: 80}, to: {channel: 36, width: 80}, neighbours: 0}]});
  assert.deepEqual(radar, ["Votre réseau principal, à l’abri des radars", "Certains appareils ne voient pas les canaux 52 à 144, et un radar peut y couper le Wi-Fi.", ""], "the reason is not repeated under it");
  // Channel 149 is stopped by no radar, and some devices do not see it either.
  const from149 = {...narrow, no_radar: undefined, less_seen: 149, places: [{...fiveMain, from: {channel: 149, width: 80}, to: {channel: 36, width: 80}, neighbours: 0}]};
  assert.deepEqual(read({...from149, why: "seen", width: undefined, apart: undefined}),
    ["Votre réseau principal, vu de tous les appareils", "Certains appareils ne voient pas le canal 149. Tous voient les canaux 36 à 48.", ""]);
  assert.match(read(from149)[2], /Certains appareils ne voient pas le canal 149\. Tous voient les canaux 36 à 48\./, "told under another reason");
});

test("5 GHz at the most speed: a wider channel where there is room", () => {
  const room = {...shared, why: "room", width: undefined, apart: undefined, each: undefined, wider: 160,
    places: [{...fiveMain, from: {channel: 48, width: 80}, to: {channel: 48, width: 160}, neighbours: 2, radar: true}, fiveBox]};
  const [title, text, notes] = read(room);
  assert.deepEqual([title, text], ["Votre réseau principal peut passer en 160 MHz", "La place est libre à côté : presque rien n’y est entendu."]);
  assert.equal(notes, "Possible si votre borne le propose. Les appareils limités à 80 MHz gardent leur vitesse. Sur ces fréquences, une borne écoute d’abord les radars : elle peut mettre quelques minutes à revenir.");
  assert.equal(read({...room, places: [{...room.places[0], main: undefined}, fiveBox]})[0], "De la place pour 160 MHz");
});

test("two networks in one place: a narrower channel each, useful only once it slows down", () => {
  const words = say(shared);
  assert.equal(spaces(words.title), "Passer en 80 MHz");
  assert.equal(spaces(words.text), "En 160 MHz, des réseaux se partagent la même place. En 80 MHz, chacun a la sienne. Canal occupé 18 % – 27 % du temps, sous le seuil de 70 %. Utile seulement si ça ralentit.");
  assert.deepEqual(lines(words), ["Passerelle | canal 100 · 160 MHz | canal 52 · 80 MHz", "Routeur (5 GHz – 2) | canal 100 · 160 MHz"]);
  assert.match(spaces(words.notes), /^Réseaux voisins entendus sur le canal 52 : 3\..*radars/);
  const busy = say({...shared, level: "act", utilization: [82, 82], apart: undefined});
  assert.equal(spaces(busy.text), "Des réseaux utilisent les mêmes fréquences et parlent chacun leur tour. Canal occupé 82 % du temps, au-dessus du seuil de 70 %.");
  assert.equal(spaces(say({...shared, width: undefined, places: [{...fiveBox, to: {channel: 36, width: 160}}, fiveMain]}).title), "Mieux répartir vos réseaux", "as wide elsewhere");
});

test("what a band leaves as it is: a place shared, what stays under the Wi-Fi, and what 40 MHz depends on", () => {
  const notes = (band, language = "fr") => plain(bandNotes(topologyLocale(language).messages, language, {band_ghz: 5, ...fast, ...band}, id => names[id] ?? id)).map(spaces);
  const place = {radios: [{node_id: "box"}, {node_id: "router", index: 2}], groups: [{networks: [[{node_id: "box"}], [{node_id: "router", index: 2}]], channels: [100, 128]}], utilization: [18, 27]}, under = [{name: "Thread", channel: 15}], covered = "Sous votre Wi-Fi, qui n’a pas d’autre place : Thread (canal 15).";
  assert.deepEqual(notes({}), []);
  assert.deepEqual(notes({shared: place}), ["Passerelle et Routeur (5 GHz – 2) se partagent les canaux 100 à 128 : chacun son tour.",
    "Cette place est occupée 27 % du temps au plus. Moins large, chaque réseau perdrait la moitié de son débit maximal : rien ne dit qu’il y gagnerait."], "neither a low load nor a narrower channel proves a gain");
  // Half of the width costs half of the speed, which a busy place shared may cost too; nor is it said without a load, for every device, or at 20 MHz.
  for (const band of [{shared: {...place, utilization: [18, 60]}}, {shared: {radios: place.radios, groups: place.groups}}, {...compatible, shared: place}, {band_ghz: 2.4, shared: place}])
    assert.match(notes(band).join(" "), /chacun son tour\. Aucune autre place ne convient mieux/);
  // Who shares what, on one channel or astride; an arrangement says it line by line, and a backend of an earlier version does not know it.
  const group = more => notes({band_ghz: 2.4, shared: {radios: [], groups: [{networks: [[{node_id: "box"}, {node_id: "hall"}], [{node_id: "router"}]], ...more}]}})[0];
  assert.equal(group({channels: [11, 11]}), "Passerelle, Hall et Routeur se partagent le canal 11 : chacun son tour.");
  assert.equal(group({channels: [1, 3], astride: true}), "Passerelle, Hall et Routeur se chevauchent : ils se gênent.");
  assert.deepEqual(plain(bandNotes(topologyLocale("fr").messages, "fr", {band_ghz: 2.4, ...compatible, shared: place}, id => names[id], true)).map(spaces), ["Aucune autre place ne convient mieux pour l’instant."]);
  assert.deepEqual(notes({...compatible, shared: {radios: place.radios}}), ["Aucune autre place ne convient mieux pour l’instant."]);
  assert.deepEqual(notes({band_ghz: 2.4, ...compatible, under}), [covered, "Si ces appareils répondent tard, le mode Performance cherche un canal à leur donner."]);
  assert.deepEqual(notes({band_ghz: 2.4, under}), [covered], "this mode has looked already");
  assert.deepEqual(notes({...compatible, radar: true}), ["Certains appareils ne voient pas les canaux 52 à 144, et un radar peut y couper le Wi-Fi."], "the main network finds no place off the radars");
  assert.deepEqual(notes({band_ghz: 2.4, wide: true}), ["Si votre borne entend un réseau voisin tout près, elle peut repasser d’elle-même en 20 MHz."], "nobody listened to its channels");
  assert.deepEqual(notes({band_ghz: 2.4, wide: true, reach: 0}), []);
  assert.deepEqual(notes({band_ghz: 2.4, wide: true, reach: 3}), ["Réseaux voisins entendus à portée du 40 MHz : 3. Une borne qui suit la norme repasse alors d’elle-même en 20 MHz."]);
  assert.deepEqual(notes({band_ghz: 2.4, main_unsaid: [{node_id: "router"}, {node_id: "router"}]}), ["Aucun réseau n’est indiqué comme le principal : celui de Routeur est pris pour tel. Dites lequel c’est dans Réseaux."]);
  for (const language of languages) for (const mode of [compatible, fast]) {
    const text = [...notes({...mode, shared: place, under, wide: true, reach: 2, main_unsaid: [{node_id: "router"}]}, language), ...notes({band_ghz: 2.4, ...mode, shared: place, wide: true}, language)].join(" ");
    assert.ok(text && !/\{\w+\}|undefined/.test(text), language + ": " + text);
  }
});

test("each change says what it brings by itself and what stays shared, then the networks its radio carries", () => {
  const [hall, garage, attic] = ["hall", "box", "router"].map(node_id => ({radios: [{node_id}]}));
  const places = [
    {...hall, from: {channel: 11, width: 40}, to: {channel: 11, width: 20}, networks: [{ssid: "Objets", purpose: "iot"}, {ssid: "Atelier", purpose: "custom", label: "Labo"}, {ssid: "Sans usage"}],
      gains: {apart: [{place: 2}], home: [{name: "Thread", channel: 20}, {name: "Zigbee ZHA", channel: 20}], quieter: [45, 12]}, left: {same: [1]}},
    {...garage, from: {channel: 11, width: 20}, left: {same: [0], astride: [2], home: [{name: "A", channel: 22}]}},
    {...attic, from: {channel: 1, width: 40}, to: {channel: 1, width: 20}, neighbours: 0}];
  const told = mode => say({...wide, ...mode, home: [], places}).plan.map(line => [line.name, line.networks, line.gains, line.left].map(part => Array.isArray(part) ? part.map(spaces) : spaces(part)));
  assert.deepEqual(told(compatible), [
    ["Hall", "Objets (Objets connectés), Atelier (Labo) et Sans usage", ["Ne partage plus aucune fréquence avec Routeur", "Ne recouvre plus Thread et Zigbee ZHA (canal 20)", "Mesuré sur 24 h : les autres y prennent 12 % du temps, au lieu de 45 %"], ["Même canal que Passerelle : chacun son tour"]],
    ["Routeur", "", ["Seulement pour les appareils limités à 20 MHz"], []],
    ["Passerelle", "", [], ["Même canal que Hall : chacun son tour", "À cheval sur Routeur : ils se gênent", "Recouvre encore A (canal 22)"]]]);
  assert.deepEqual(told(fast)[1][2], [], "for the most speed, no reason is made up");
  assert.match(spaces(say({...wide, places}).notes), /^Déduit des canaux et des largeurs\. Le gain de débit, lui, n’est pas mesuré\./);
  assert.doesNotMatch(spaces(say(wide).notes), /Déduit/, "a backend of an earlier version says nothing of it");
  const block = say({...shared, places: [{...hall, from: {channel: 48, width: 160, block: [36, 64]}, to: {channel: 48, width: 80, block: [36, 48]}, gains: {apart: [{place: 1, both: true}], seen: true}, left: {block: [1]}}, {...garage, from: {channel: 36, width: 80, block: [36, 48]}}]});
  assert.deepEqual(lines(block), ["Hall | canal 48 · 160 MHz (canaux 36 à 64) | canal 48 · 80 MHz (canaux 36 à 48)", "Passerelle | canal 36 · 80 MHz (canaux 36 à 48)"]);
  assert.deepEqual([block.plan[0].gains, block.plan[0].left].map(part => plain(part).map(spaces)), [["Ne partage plus aucune fréquence avec Passerelle, une fois les deux modifiés", "Tous les appareils voient ce canal"], ["Partage des fréquences avec Passerelle : chacun son tour"]]);
  for (const language of languages) for (const item of [{...wide, places}, {...shared, places: [{...hall, from: {channel: 48, width: 160, block: [36, 64]}, to: {channel: 48, width: 80}, gains: {apart: [{place: 1, both: true}], seen: true}, left: {block: [1]}}, garage && {...garage, from: {channel: 36, width: 80}}]}]) {
    const text = JSON.stringify(say(item, language));
    assert.ok(!/\{\w+\}|undefined/.test(text), language + ": " + text);
  }
});

test("a declared radio nobody hears is said to be unknown, with why when something explains it", () => {
  const notes = (unheard, language = "fr") => plain(unheardNotes(topologyLocale(language).messages, language, unheard, id => names[id])).map(spaces);
  const radio = (node_id, more = {}) => ({node_id, band_ghz: 6, ...more});
  assert.deepEqual(notes([radio("router", {width: 320, reason: "band"}), radio("hall", {reason: "band"})]), ["Aucun de vos écouteurs Wi-Fi n’entend le 6 GHz. Aucun conseil pour : Routeur (déclaré en 320 MHz) et Hall."]);
  assert.deepEqual(notes([radio("box", {reason: "bssid"}), radio("hall", {index: 2, width: 160})]), ["Non entendu, donc aucun conseil pour : Hall (6 GHz – 2) (déclaré en 160 MHz).", "Aucun BSSID déclaré, donc impossible à reconnaître : Passerelle."]);
  assert.deepEqual(notes([]), []);
  for (const language of languages) assert.ok(!/\{\w+\}|undefined/.test(notes([radio("router", {width: 320, reason: "band"}), radio("box", {reason: "bssid"}), radio("hall", {width: 160})], language).join()), language);
});

test("a network on 6 GHz alone is told as one, or as several", () => {
  const words = networks => { const item = say({kind: "unseen", level: "info", band_ghz: 6, networks}); return [item.title, item.text, item.lead + " " + item.todo].map(spaces); };
  assert.deepEqual(words(["Demo-6"]), ["Un nom en 6 GHz seulement", "Le réseau Demo-6 n’est diffusé qu’en 6 GHz : la plupart des appareils ne le voient pas.", "À faire : diffuser aussi le même nom en 5 GHz ou en 2,4 GHz."]);
  assert.match(words(["A", "B"])[1], /^Les réseaux A et B ne sont diffusés qu’en 6 GHz/);
});

test("Zigbee and Thread under the Wi-Fi: which side moves", () => {
  const stays = [{radios: [{node_id: "router"}], from: {channel: 1, width: 20}}];
  const words = say({kind: "plan", why: "near", level: "info", band_ghz: 2.4, ...fast, places: stays, home: [{name: "Thread", channel: 12, covered: true, to: 25}, {name: "Zigbee2MQTT", channel: 20, state: "under"}]});
  assert.equal(spaces(words.title), "Sous votre Wi-Fi : Thread (canal 12)");
  assert.match(words.text, /^Votre Wi-Fi recouvre Thread \(canal 12\)\./);
  assert.deepEqual(lines(words), ["Routeur | canal 1 · 20 MHz", "Thread | canal 12 | canal 25", "Zigbee2MQTT | canal 20 | sous votre Wi-Fi"]);
  assert.match(words.notes, /^Quand un réseau Zigbee ou Thread change de canal/);
  const wifi = say({kind: "plan", why: "near", band_ghz: 2.4, ...compatible, home: [{name: "Thread", channel: 12, covered: true, state: "freed"}, {name: "Zigbee", channel: 20, state: "freed"}], places: [{...stays[0], to: {channel: 6, width: 20}, neighbours: 0}]});
  assert.equal(spaces(wifi.title), "Mieux répartir vos réseaux");
  assert.match(spaces(wifi.notes), /c’est le Wi-Fi qui leur laisse la place\.$/);
  assert.match(wifi.text, /recouvre Thread \(canal 12\)/);
  assert.deepEqual(lines(say({...wide, home: [{name: "Thread", channel: 22}]})).at(-1), "Thread | canal 22", "nothing is said of what is not known");
  const away = say({...wide, home: [{name: "Thread", channel: 12, covered: true, state: "under", silent: true}]});
  assert.deepEqual([lines(away).at(-1), away.plan.at(-1).good], ["Thread | canal 12 | ne répond pas, dernier canal connu", false]);
  const slimmer = say({kind: "plan", why: "near", level: "info", band_ghz: 2.4, ...fast, width: 20, home: [{name: "Thread", channel: 20, covered: true, state: "freed"}], places: [{radios: [{node_id: "router"}], from: {channel: 11, width: 40}, to: {channel: 11, width: 20}}]});
  assert.equal(spaces(slimmer.title), "Passer en 20 MHz", "a network that stays on its channel is not spread elsewhere");
});

test("a Zigbee or Thread network without a confirmed channel is left where it is, and the card says so", () => {
  const stays = [{radios: [{node_id: "router"}], from: {channel: 1, width: 20}}];
  const plan = home => spaces(say({kind: "plan", why: "near", level: "info", band_ghz: 2.4, ...fast, places: stays, home}).notes);
  const band = (under, language = "fr") => plain(bandNotes(topologyLocale(language).messages, language, {band_ghz: 2.4, ...fast, under}, id => id)).map(spaces);
  const none = "Zigbee ZHA (canal 12) : aucun canal n’est dégagé à la fois de votre Wi-Fi et de vos autres réseaux. Mieux vaut garder le canal actuel.";
  assert.ok(plan([{name: "Thread", channel: 12, covered: true, to: 25}, {name: "Zigbee ZHA", channel: 12, covered: true, state: "under", none: true}]).endsWith(none));
  assert.deepEqual(band([{name: "Zigbee ZHA", channel: 12, none: true}]), ["Sous votre Wi-Fi, qui n’a pas d’autre place : Zigbee ZHA (canal 12).", none]);
  assert.match(band([{name: "Thread", channel: 12, none: true, check: 26}]).at(-1), /^Thread \(canal 12\) autorise le canal 26, mais .* : vérifiez-les tous avant d’y penser\.$/);
  const together = plan([{name: "Thread", channel: 12, covered: true, to: 25, shared: true}, {name: "Zigbee ZHA", channel: 12, covered: true, to: 25, shared: true}]);
  assert.match(together, /Thread et Zigbee ZHA \(canal 12\) : une même radio fait fonctionner les deux/);
  for (const language of languages) for (const text of band([{name: "A", channel: 12, none: true}, {name: "B", channel: 12, none: true, check: 26}], language)) assert.ok(text && !/\{\w+\}|undefined/.test(text), language + ": " + text);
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
  assert.match(told.todo, /^l’essayer sur le réseau Demo-2G, en 2,4 GHz/);
  assert.match(say({kind: "weak", clients: [...clients, ...clients], network: "Demo-2G"}).todo, /^les essayer sur le réseau/);
  assert.deepEqual([clients, [...clients, ...clients]].map(list => say({kind: "weak", clients: list}).todo), ["le rapprocher d’une borne, ou rapprocher une borne de lui.", "les rapprocher d’une borne, ou rapprocher une borne d’eux."]);
  assert.deepEqual([say({kind: "weak", level: "info", clients}).text, /réseau/.test(say({kind: "weak", clients}).todo)], ["", false]);
});

test("every kind reads whole in every language", () => {
  const radios = [{node_id: "router"}], place = {radios, from: {channel: 6, width: 20}}, moved = {...place, to: {channel: 11, width: 20}};
  const plan = {kind: "plan", band_ghz: 2.4, ...fast, places: [moved, place], home: [...home, {name: "A", channel: 12, to: 20}, {name: "B", channel: 13, state: "under", none: true, check: 26}, {name: "C", channel: 14}, {name: "D", channel: 15, to: 20, shared: true}, {name: "E", channel: 16, state: "under", silent: true}]};
  const whys = ["wide", "keep", "overlap", "crowded", "near", "load", "shared", "narrow", "room", "radar"];
  const kinds = [wide, shared, ...[compatible, fast].flatMap(mode => whys.flatMap(why => [{...plan, ...mode, why}, {...shared, ...mode, why, wider: 160, each: undefined, apart: undefined}])),
    ...[["A"], ["A", "B"], ["A", "B", "C", "D", "E"]].map(networks => ({kind: "unseen", band_ghz: 6, networks})),
    {...plan, why: "near", places: [place]}, {...plan, why: "crowded", level: "info", places: [{...moved, neighbours: 4, radar: true}]},
    ...[{own: true}, {unknown: true}, {}, {faster: true}].map(whose => ({kind: "loaded", band_ghz: 2.4, radios, channel: 1, utilization: [80, 80], ...whose})),
    {kind: "idle", band_ghz: 2.4, radios, channel: 6, utilization: [55, 55]},
    ...[1, 3, 5].map(count => ({kind: "weak", clients: Array(count).fill({node_id: "speaker", signal_dbm: -90}), network: "Demo"}))];
  for (const language of languages) for (const item of kinds) {
    const words = say(item, language), text = JSON.stringify(words);
    assert.ok(words.title && (item.kind !== "plan" || words.text) && !/\{\w+\}|undefined/.test(text), language + " " + item.kind + ": " + text);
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
  assert.notEqual(adviceSignature({nodes: [], wifi_modes: {"2.4": "performance"}}), adviceSignature({nodes: [], wifi_modes: {"2.4": "compatibility"}}), "what a band is for was chosen on another page");
  assert.notEqual(signature({channel_width_mhz: 40}), signature());
  assert.notEqual(signature({channel: 6}), signature());
  assert.notEqual(signature({stations: 0}), signature());
  assert.notEqual(signature({}, {signal_level: "fair"}), signature());
  // What a weak device may be tried on: the line where its signal drops, the network it is on, where it is attached, the bands it knows, what each network is for.
  const weak = (node = {}, dbm = -79) => adviceSignature({thresholds: limits, nodes: [{node_id: "a", link_quality: {signal_level: "weak", signal_dbm: dbm}, effective_status: "online", observed_ssid: "Demo", ...node},
    {node_id: "point", wifi_radios: [{band_ghz: 2.4, networks: [{ssid: "Demo-2G", purpose: node.purpose ?? "main"}]}]}]});
  assert.notEqual(weak({}, -80), weak({}, -79));
  for (const node of [{observed_ssid: "Demo-Objects"}, {estimated_wifi_parent_id: "point"}, {heard_wifi_parent_id: "point"}, {wifi_capabilities: {bands: [5]}}, {purpose: "iot"}])
    assert.notEqual(weak(node), weak(), JSON.stringify(node));
});
