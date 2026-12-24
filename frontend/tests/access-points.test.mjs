import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle, languages as LANGUAGES } from "./bundle-source.mjs";

const quiet = {info() {}, debug() {}, warn() {}, error() {}, log() {}};
const {isWaitingPlacement, countUnplaced, accessPointsToIdentify, unknownAccessPointsByRouter, unknownAccessPointText, accessPointCorrections,
  topologyLocale, JournalWording, adviceOption} = runInNewContext(bundle + `\n({isWaitingPlacement,countUnplaced,accessPointsToIdentify,unknownAccessPointsByRouter,
  unknownAccessPointText,accessPointCorrections,topologyLocale,JournalWording,adviceOption})`,
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date, console: quiet});
const plain = value => JSON.parse(JSON.stringify(value));

const client = (id, more = {}) => ({node_id: id, name: id, link: "wifi", mapAssociation: "network", network_router_id: "box", effective_status: "online", ...more});
const question = (reported, ids, more = {}) => ({router_id: "box", reported, by: "name", integration: "Demo", node_ids: ids, state: "ask", ...more});

test("the clients of an access point the router names are not asked about one by one, present or absent", () => {
  const nodes = [client("phone"), client("tablet", {unknown_access_point: "demo.box"}), client("watch", {unknown_access_point: "demo.box", effective_status: "offline"})];
  assert.deepEqual(nodes.map(isWaitingPlacement), [true, false, false]);
  assert.deepEqual(plain(countUnplaced(nodes)), {waiting: 1, offline: 0, resting: 0});
});

test("only what is to ask is listed, router by router; a backend that predates the question lists nothing", () => {
  const items = [question("a", ["1"]), question("b", ["2"], {state: "certain"}), question("c", ["3"], {state: "left"}), question("d", ["4"], {router_id: "attic"}), question("e", ["5"])];
  assert.deepEqual(plain([...unknownAccessPointsByRouter(accessPointsToIdentify({unknown_access_points: items}))].map(([router, found]) => [router, found.map(item => item.reported)])),
    [["box", ["a", "e"]], ["attic", ["d"]]]);
  assert.deepEqual(plain(accessPointsToIdentify({})), []);
  assert.deepEqual(plain(accessPointsToIdentify(undefined)), []);
});

test("one sentence says how many devices hang from an access point, or which access points a router names", () => {
  const locale = topologyLocale("fr");
  const text = (...items) => unknownAccessPointText(locale.messages, "fr", "Ma box", items).replace(/[\u00a0\u202f]/g, " ");
  assert.equal(text(question("demo.box", ["1", "2"])), "Ma box relie 2 appareils à la borne « demo.box ». Aucune fiche ne lui correspond.");
  assert.equal(text(question("02:00:5e:10:00:61", ["1"], {by: "mac", label: "U6 Garage"})), "Ma box relie 1 appareil à la borne « U6 Garage ». Aucune fiche ne lui correspond.");
  assert.equal(text(question("a", ["1"]), question("b", ["2"])), "Ma box nomme 2 bornes qu’aucune fiche ne porte : a, b.");
  for (const language of LANGUAGES) {
    const messages = topologyLocale(language).messages;
    for (const count of [1, 2, 5, 21]) {
      const told = unknownAccessPointText(messages, language, "Box", [question("demo.box", Array.from({length: count}, String))]);
      assert.ok(told.includes("demo.box") && told.includes("Box") && told.includes(String(count)) && !told.includes("{"), `${language} ${count}: ${told}`);
    }
  }
});

test("a name to correct is asked with who holds it, below the router its clients are on", () => {
  const nodes = [{node_id: "box", name: "Box", node_type: "router"}, {node_id: "switch", name: "Switch", node_type: "switch", parent_id: "box"},
    {node_id: "ap", name: "Hall", node_type: "access_point", parent_id: "switch", reported_ap_names: ["hall", "*hall"]},
    client("phone", {observed_wifi_parent_id: "ap", network_router_id: "main"})];
  const ask = list => plain(accessPointCorrections({nodes: list}, nodes[2])).map(({router_id, reported, by, node_ids, holder}) => [router_id, reported, by, node_ids, holder]);
  assert.deepEqual(ask(nodes), [["main", "hall", "name", ["phone"], "ap"], ["main", "*hall", "name", ["phone"], "ap"]]);
  assert.deepEqual(ask(nodes.slice(0, 3))[0], ["box", "hall", "name", [], "ap"], "without a client, the nearest router above");
  assert.equal(plain(accessPointCorrections({nodes}, {node_id: "box", node_type: "router", reported_ap_names: ["demo.box"]}))[0].router_id, "box", "else itself");
});

test("the Journal says who recognised an access point, and how many devices it placed", () => {
  const locale = topologyLocale("fr");
  const wording = new JournalWording(locale.messages, {language: "fr", states: {}}, "Europe/Paris");
  const told = detail => wording.action({kind: "access_point_identified", detail}).replace(/[\u00a0\u202f]/g, " ");
  assert.equal(told({after: "demo.box", count: 9}), "Reconnue comme la borne « demo.box » · 9 appareils placés");
  assert.equal(told({after: "demo.box", count: 1, by: "mac"}), "Reconnue par son adresse MAC comme la borne « demo.box » · 1 appareil placé");
  assert.equal(told({before: "demo.box"}), "N’est plus reconnue comme la borne « demo.box »");
});

test("the advice about an integration's option reads in the reader's language, and holds with the former backend", () => {
  const advice = {integration: "Demo Router", option: {en: "Collect names", fr: "Collecter les noms"}};
  assert.deepEqual(["fr", "de"].map(language => adviceOption(advice, language)), ["Collecter les noms", "Collect names"]);
  assert.equal(adviceOption({integration: "Demo Router"}, "fr"), "Demo Router");
});
