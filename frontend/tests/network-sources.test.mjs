// The information sources: where each one stands in the drawing, what is counted, and every
// sentence a source says of itself, in the panel and in the Journal.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle, languages } from "./bundle-source.mjs";

const panel = runInNewContext(bundle + `\n({sourceGroups, sourceCounts, sourceTrouble, sourceBrings, failingSources, sourceVictims,
  selectsSources, selectsEquipment, topologyLocale, JournalWording})`,
{HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date});
const {sourceGroups, sourceCounts, sourceTrouble, sourceBrings, failingSources, topologyLocale, JournalWording} = panel;
const fr = topologyLocale("fr").messages, hass = {language: "fr"};
const plain = value => JSON.parse(JSON.stringify(value));
const spaces = text => text.replace(/[\u00a0\u202f]/g, " ");
const row = (key, provides, more = {}) => ({key, name: key, native: false, provides, state: "active", ...more});
const controls = {address_sweep: true, reverse_dns: true, probe_mdns: true, probe_netbios: true, probe_snmp: false};
const snapshot = (sources, more = {}) => ({sources, nodes: [], network_controls: controls, address_sweep: {state: "ok"}, reverse_dns: {state: "ok"},
  identity_probes: {mdns: {state: "ok"}, netbios: {state: "ok"}, snmp: {state: "off"}}, ...more});
const placed = groups => Object.fromEntries(groups.map(group => [group.key, plain(group.items.map(item => item.key))]));

test("a source stands where what it provides puts it, never by its name", () => {
  const groups = sourceGroups(fr, hass, snapshot([
    {...row("arp", ["arp"]), native: true}, {...row("oui", ["oui"]), native: true},
    row("some_router", ["mac", "tracker"]), row("some_probe", ["services"]), row("some_line", ["wan"]), row("box", ["tracker", "wan"]),
    row("meter", ["power"]), row("speaker", ["mac"]), row("pinger", ["reachability", "power"])]));
  assert.deepEqual(placed(groups), {
    presence: ["box", "pinger", "some_probe", "some_router"], addresses: ["arp", "address_sweep"],
    names: ["probe_snmp", "oui", "probe_mdns", "probe_netbios", "reverse_dns"], internet: ["box", "some_line"],
    measures: ["meter"], records: ["speaker"]});
  // A source of two groups counts once; the question that is turned off is counted apart.
  assert.deepEqual(plain(sourceCounts(groups)), {active: 13, failing: 0, silent: 0, off: 1, total: 14});
});

test("nothing is drawn before the sources were read, nor for a group without any", () => {
  assert.deepEqual(plain(sourceGroups(fr, hass, undefined)), []);
  assert.deepEqual(plain(sourceGroups(fr, hass, snapshot(null))), []);
  assert.deepEqual(Object.keys(placed(sourceGroups(fr, hass, snapshot([row("speaker", ["mac"])], {network_controls: undefined})))), ["records"]);
});

test("what needs a look stands first, and a failing source of two groups is told once", () => {
  const groups = sourceGroups(fr, hass, snapshot([row("a", ["tracker"]), row("b", ["tracker"], {state: "off"}),
    row("c", ["tracker"], {state: "silent", reason: "unused"}), row("d", ["tracker", "wan"], {state: "failing", reason: "setup", since: 1}),
    row("e", ["tracker"], {state: "partial", failing: 1, total: 2, since: 1})]));
  assert.deepEqual(placed(groups).presence, ["d", "e", "c", "b", "a"]);
  assert.deepEqual(plain(failingSources(groups).map(({item, group}) => [item.key, group])), [["d", "presence"], ["e", "presence"]]);
  assert.equal(sourceCounts(groups).failing, 2);
  assert.deepEqual(plain(panel.sourceVictims([{node_id: "1", silent: {cause: "stale", source: "d"}}, {node_id: "2", silent: {cause: "stale"}}, {node_id: "3"}], "d")
    .map(node => node.node_id)), ["1"]);
});

test("a question that cannot be asked says why, and one that is turned off says so", () => {
  const item = (key, more) => sourceGroups(fr, hass, snapshot([], more)).flatMap(group => group.items).find(found => found.key === key);
  const said = (key, more) => { const found = item(key, more); return [found.state, sourceTrouble(fr, "fr", found)]; };
  assert.deepEqual(said("address_sweep", {address_sweep: {state: "too_large"}}), ["silent", fr.addresses.sweep_too_large]);
  assert.deepEqual(said("reverse_dns", {reverse_dns: {state: "unavailable"}}), ["silent", fr.addresses.reverse_unavailable]);
  assert.deepEqual(said("probe_mdns", {identity_probes: {mdns: {state: "unavailable"}}}), ["silent", fr.addresses.probe_unavailable]);
  assert.deepEqual(said("probe_snmp"), ["off", "Désactivée."]);
  assert.deepEqual(said("probe_mdns"), ["active", ""]);
  // Such a question says what it does, whatever was counted for the sources.
  assert.equal(sourceBrings(fr, "fr", item("probe_mdns"), undefined), fr.network_control_hints.probe_mdns);
});

test("a source says why it fails and since when, or why it says nothing", () => {
  const since = Date.now() / 1000 - 2 * 3600 - 60;
  const said = health => spaces(sourceTrouble(fr, "fr", {key: "x", name: "x", state: health.state, row: row("x", ["tracker"], health)}));
  assert.equal(said({state: "failing", reason: "unavailable", since}), "Ne répond plus depuis 2 heures.");
  assert.equal(said({state: "failing", reason: "setup", since}), "Home Assistant ne parvient pas à la démarrer depuis 2 heures.");
  assert.equal(said({state: "failing", reason: "sign_in", since}), "Elle demande de vous reconnecter dans Home Assistant depuis 2 heures.");
  assert.equal(said({state: "failing", reason: "listener", since}), "N’écoute plus depuis 2 heures.");
  assert.equal(said({state: "partial", reason: "setup", since, failing: 1, total: 2}), "1 connexion sur 2 ne répond plus depuis 2 heures.");
  assert.equal(said({state: "silent", reason: "trackers_off", count: 72}),
    "Connaît 72 appareils, mais ne dit pas s’ils sont là : leurs trackers sont désactivés dans Home Assistant.");
  assert.equal(said({state: "silent", reason: "unused"}), "Disponible, mais aucun équipement ne l’utilise.");
  assert.equal(said({state: "silent", reason: "not_loaded"}), "Home Assistant ne l’a pas chargée.");
  assert.equal(said({state: "active", reason: "device_away"}), "Son appareil ne répond pas : il est peut-être éteint.");
  assert.equal(said({state: "active"}), "");
});

test("a source says what it brings, by its counts, else by what it can say", () => {
  const item = {key: "x", name: "x", state: "active", row: row("x", ["tracker"])};
  assert.equal(sourceBrings(fr, "fr", item, new Map([["x", {address: 1, present: 54}]])), "54 appareils présents · donne l’adresse d’un appareil");
  assert.equal(sourceBrings(fr, "fr", item, new Map()), fr.source_capabilities.tracker);
  assert.equal(sourceBrings(fr, "fr", item, undefined), fr.source_capabilities.tracker);
});

test("every language has every sentence, without a value left unwritten", () => {
  const since = Date.now() / 1000 - 7200;
  const states = [...["setup", "sign_in", "unavailable", "listener"].map(reason => ({state: "failing", reason, since})),
    ...[1, 3, 5].map(failing => ({state: "partial", reason: "setup", since, failing, total: 6})),
    ...[1, 3, 5].map(count => ({state: "silent", reason: "trackers_off", count})), {state: "silent", reason: "unused"},
    {state: "silent", reason: "not_loaded"}, {state: "active", reason: "device_away"}, {state: "off"}];
  for (const language of languages) {
    const m = topologyLocale(language).messages;
    for (const health of states) {
      const text = sourceTrouble(m, language, {key: "x", name: "x", state: health.state, row: row("x", ["tracker"], health)});
      assert.ok(text && !/[{}]|undefined/.test(text), `${language}: ${health.state} ${health.reason}`);
    }
    for (const what of ["present", "internet", "address", "tested", "services", "measured", "described", "announced", "maker"]) for (const count of [1, 3, 5]) {
      const text = sourceBrings(m, language, {key: "x", name: "x", state: "active", row: row("x", ["tracker"])}, new Map([["x", {[what]: count}]]));
      assert.ok((count === 1 || text.includes(String(count))) && text && !/[{}]|undefined/.test(text), `${language}: ${what} ${count}`);
    }
  }
});

test("the detail of the sources is a selection of its own, never an equipment", () => {
  for (const selection of ["sources", "sources:presence"]) {
    assert.equal(panel.selectsSources(selection), true);
    assert.equal(panel.selectsEquipment(selection), false);
  }
  assert.equal(panel.selectsEquipment("wan"), false);
  assert.equal(panel.selectsEquipment(undefined), false);
  assert.equal(panel.selectsEquipment("8f0d5f6e-0000-4000-8000-000000000001"), true);
});

test("the Journal tells a source that fails and its return, without a link nor the source twice", () => {
  const wording = new JournalWording(fr, {language: "fr", states: {}}, "Europe/Paris");
  const line = (kind, detail, at = 10_000) => ({id: "x", at, family: "system", kind, node_id: null, name: "Demo router", routine: false,
    detail: {key: "source:demo", sources: ["demo"], ...detail}});
  const read = entry => [wording.subject(entry).label, spaces(wording.action(entry)), spaces(wording.details(entry, 0))];
  assert.equal(wording.subject(line("source_failed", {})).link, undefined);
  assert.deepEqual(read(line("source_failed", {reason: "setup"})), ["Source Demo router", "Ne répond plus", ""]);
  assert.deepEqual(read(line("source_failed", {reason: "setup", failing: 1, total: 2})), ["Source Demo router", "1 connexion sur 2 ne répond plus", ""]);
  // Every connection of a source fails: the source itself does.
  assert.deepEqual(read(line("source_failed", {reason: "setup", failing: 2, total: 2})), ["Source Demo router", "Ne répond plus", ""]);
  assert.deepEqual(read(line("source_recovered", {since: 1000})), ["Source Demo router", "Répond de nouveau", "après 2 h 30 min sans réponse · début : 1 janv. 1970, 01:16"]);
  // Failed and back the same day: one line, at the moment it began, that says how long it lasted.
  assert.deepEqual(read(line("source_failed", {reason: "setup", duration: 639})), ["Source Demo router", "N’a pas répondu", "pendant 10 min 39 s"]);
  assert.deepEqual(read(line("source_failed", {reason: "setup", failing: 1, total: 2, duration: 639})),
    ["Source Demo router", "1 connexion sur 2 n’a pas répondu", "pendant 10 min 39 s"]);
});
