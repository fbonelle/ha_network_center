import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";
const {maintenancePauses, lanTopologyLinkMedium, formatTopologyMoment, JournalWording, topologyLocale, displayNode,
  lanTopologyRecordLinkFact, lanTopologyRecordTrackerFacts, lanTopologyRecordHardwareFacts, suggestedNameNote, formatTopologyMessage,
  seenWired, measureText, rateText, lanTopologyRecordStateFacts} = runInNewContext(
  bundle + "\n({maintenancePauses,lanTopologyLinkMedium,formatTopologyMoment,JournalWording,topologyLocale,displayNode,"
    + "lanTopologyRecordLinkFact,lanTopologyRecordTrackerFacts,lanTopologyRecordHardwareFacts,suggestedNameNote,"
    + "formatTopologyMessage,seenWired,measureText,rateText,lanTopologyRecordStateFacts})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date});

test("a maintenance pauses something where supervised equipment stands at or below the record", () => {
  const nodes = [
    {node_id: "root", parent_id: null, setup: {tracking: "observe"}},
    {node_id: "switch", parent_id: "root", setup: {tracking: "observe"}},
    {node_id: "nas", parent_id: "switch", setup: {tracking: "supervise"}},
    {node_id: "lamp", parent_id: "root", setup: {tracking: "observe"}},
    {node_id: "legacy", parent_id: "lamp"},
    {node_id: "alone", parent_id: null, setup: {tracking: "observe"}},
  ];
  assert.deepEqual(nodes.map(node => maintenancePauses(nodes, node.node_id)), [true, true, true, true, true, false]);
  assert.equal(maintenancePauses(nodes, "missing"), false);
  // A record without a stated tracking is supervised; a changed node list is worked out again.
  const observed = nodes.map(node => node.node_id === "nas" ? {...node, setup: {tracking: "observe"}} : node);
  assert.equal(maintenancePauses(observed, "switch"), false);
  assert.equal(maintenancePauses(nodes, "switch"), true);
  // A declared loop ends the walk instead of running forever.
  const loop = [{node_id: "a", parent_id: "b"}, {node_id: "b", parent_id: "a", setup: {tracking: "observe"}}];
  assert.deepEqual(loop.map(node => maintenancePauses(loop, node.node_id)), [true, true]);
});

test("a client seen on Wi-Fi without a declared link counts as Wi-Fi in the link filter", () => {
  const medium = node => lanTopologyLinkMedium.call({}, node);
  assert.equal(medium({link: "unknown", wifi_band_ghz: 5}), "wifi");
  assert.equal(medium({observed_wifi_parent_id: "ap"}), "wifi");
  assert.equal(medium({link: "unknown", reported_medium: "wifi"}), "wifi");
  assert.equal(medium({link: "unknown", reported_medium: "wired"}), "unknown");
  assert.equal(medium({link: "unknown"}), "unknown");
  assert.equal(medium({link: "wired", wifi_band_ghz: 5}), "wired", "a declared link is kept");
  assert.equal(medium({is_root: true, parent_id: null}), "internet");
  assert.equal(medium({link: "unknown", detected_link: "wired"}), "wired", "a link detected by the backend counts");
});

test("a declared link wins; without one the views use the detected link, the last known one included", () => {
  const link = node => displayNode({node_id: "n", parent_id: null, ...node}).link;
  assert.equal(link({link: "wired", detected_link: "wifi"}), "wired");
  assert.equal(link({link: "unknown", detected_link: "wifi", detected_link_source: "last_known"}), "wifi",
    "a client away for a moment stays on the Wi-Fi ring");
  assert.equal(link({link: "unknown", detected_link: "wired"}), "wired");
  assert.equal(link({link: "unknown"}), "unknown");
  // An access point that goes on without its cable hangs by a radio, at no speed of a cable, until it is back.
  const cableless = displayNode({node_id: "n", parent_id: "p", link: "wired", speed_mbps: 2500, uplink_lost_at: 5});
  assert.deepEqual([cableless.link, cableless.speed_mbps, cableless.parent_id], ["mesh", null, "p"]);
  // A client the router sees on a cable is still to place under its switch: the drawn link is not declared.
  assert.equal(seenWired(displayNode({node_id: "n", parent_id: null, link: "unknown", detected_link: "wired", reported_medium: "wired"})), true);
  assert.equal(seenWired(displayNode({node_id: "n", parent_id: null, link: "wired", detected_link: "wired", reported_medium: "wired"})), false);
});

// What a record shows, collected as label, value and note rather than drawn.
function collect(view, draw, ...args) {
  const rows = [];
  draw.call(view, ...args, {add: (label, value, note = "") => value != null && rows.push([label, String(value), note]),
    last: () => null});
  return rows;
}
const french = topologyLocale("fr");
const view = (extra = {}) => ({messages: french.messages, locale: french, config: {}, manage: false, busy: false,
  bandLabel: node => node.wifi_band_ghz == null ? "" : node.wifi_band_ghz.toLocaleString("fr") + " GHz",
  format: (text, values) => formatTopologyMessage(text, "fr", values), ...extra});

test("the record names the link and where it comes from", () => {
  const row = node => collect(view(), lanTopologyRecordLinkFact, {node_id: "n", parent_id: null, ...node})[0];
  assert.deepEqual(row({link: "wired"}), ["Liaison", "Filaire", "déclarée"]);
  assert.deepEqual(row({link: "wired", wifi_issues: ["medium_difference"]}),
    ["Liaison", "Filaire", "déclarée · le routeur la voit en Wi-Fi"]);
  const lost = row({link: "wired", uplink_lost_at: Date.now() / 1000 - 2 * 86400});
  assert.deepEqual([lost[0], lost[1]], ["Liaison", "Wi-Fi au lieu du câble"]);
  assert.match(lost[2], /^déclarée en filaire · depuis .*\d\d:\d\d$/);
  assert.deepEqual(row({link: "unknown", detected_link: "wifi", detected_link_source: "radio", wifi_band_ghz: 5}),
    ["Liaison", "Wi-Fi · 5 GHz", "détectée par la radio"]);
  const [, value, note] = row({link: "unknown", detected_link: "wifi", detected_link_source: "last_known",
    detected_link_at: Date.now() / 1000 - 3 * 3600, detected_band_ghz: 2.4});
  assert.equal(value, "Wi-Fi · 2,4 GHz");
  assert.match(note, /^dernière connue · il y a 3 heures$/);
  assert.deepEqual(row({link: "unknown"}), ["Liaison", "Inconnue", "aucune source ne la donne"]);
  assert.deepEqual(row({link: "unknown", link_unknown: true}), ["Liaison", "Inconnue", "personne ne la connaît · la question ne sera plus posée"]);
  assert.equal(row({is_root: true, link: "unknown"}), undefined, "the root is the Internet access");
});

test("the record says which tracker decided the presence and what the others say", () => {
  const now = Date.now() / 1000;
  const details = {source_diagnostics: {connectivity: {quality: "not_configured"}, trackers: [
    {entity_id: "device_tracker.router", kind: "router", quality: "stale", at: now - 14 * 60},
    {entity_id: "device_tracker.nmap", kind: "scan", quality: "observed", at: now - 60, home: true, decides: true},
    {entity_id: "device_tracker.phone", kind: "gps", quality: "observed", at: now - 180, home: true},
  ]}};
  const states = {"device_tracker.phone": {attributes: {friendly_name: "Téléphone"}}};
  const rows = collect(view({record: {details}, current: {states}}), lanTopologyRecordTrackerFacts);
  assert.deepEqual(rows, [
    ["Présence", "présent", "décidée par le balayage du réseau · il y a 1 minute"],
    ["Tracker du routeur", "périmé", "device_tracker.router · depuis 14 minutes"],
    ["Position (GPS)", "présent", "Téléphone · il y a 3 minutes"],
  ]);
  assert.deepEqual(collect(view({record: {}}), lanTopologyRecordTrackerFacts), [], "no tracker read, nothing shown");
});

test("a moment reads as the time today, the day and month this year, the full date otherwise", () => {
  const now = Date.now();
  const today = formatTopologyMoment("fr", now, "UTC");
  assert.match(today, /^\d{2}:\d{2}$/);
  const earlier = new Date(Date.UTC(new Date(now).getUTCFullYear(), 0, 2, 12, 5));
  if (new Date(now).getUTCMonth() > 0) assert.equal(formatTopologyMoment("fr", earlier.getTime(), "UTC"), "2 janv., 12:05");
  assert.match(formatTopologyMoment("fr", Date.UTC(2020, 10, 29, 12, 5), "UTC"), /^29 nov\. 2020,? 12:05$/);
  // The day is told in the given time zone: 23:30 UTC is already tomorrow in Paris.
  const late = Date.UTC(2020, 10, 29, 23, 30);
  assert.match(formatTopologyMoment("fr", late, "Europe/Paris"), /^30 nov\. 2020,? 00:30$/);
});

test("a range of the last 24 hours that crosses midnight names its days", () => {
  const wording = new JournalWording(topologyLocale("fr").messages, {language: "fr", states: {}}, "UTC");
  const entry = (first, last) => ({kind: "ha_started", name: "", node_id: null, family: "system",
    detail: {count: 2, first: first / 1000, last: last / 1000}});
  const sameDay = wording.details(entry(Date.UTC(2020, 10, 29, 8, 5), Date.UTC(2020, 10, 29, 11, 2)), 0);
  assert.equal(sameDay, "de 08:05 à 11:02");
  const across = wording.details(entry(Date.UTC(2020, 10, 28, 11, 18), Date.UTC(2020, 10, 29, 11, 2)), 0);
  assert.match(across, /^de 28 nov\. 2020,? 11:18 à 29 nov\. 2020,? 11:02$/);
});

test("what SNMP reads is filled at its rank and shown with its origin; its description is shown as read", () => {
  const rows = [];
  lanTopologyRecordHardwareFacts.call(view({linkQualityFacts() {}}), {node_id: "n",
    identity: {manufacturer: "Exemplar", manufacturer_source: "snmp", model: "EP-1", model_source: "snmp"},
    snmp_description: "Exemplar EP-1, firmware 1.4"},
  {group() {}, rows: [], add: (label, value, note = "") => value != null && rows.push([label, String(value), note])});
  assert.deepEqual(rows.find(row => row[1] === "Exemplar · EP-1"), ["Fabricant / modèle", "Exemplar · EP-1", "rempli automatiquement · SNMP"]);
  assert.deepEqual(rows.find(row => row[0] === "Description SNMP"), ["Description SNMP", "Exemplar EP-1, firmware 1.4", "lue, non utilisée"]);
  // A proposed name says which probe obtained it; a name from a source says nothing more.
  assert.equal(suggestedNameNote(french.messages, "netbios"), "obtenu par NetBIOS");
  assert.equal(suggestedNameNote(french.messages, "reverse_dns"), "obtenu par DNS inverse");
  assert.equal(suggestedNameNote(french.messages, undefined), "");
});

test("a measured figure shows one decimal at most, two under 1", () => {
  const read = text => text.replace(/\s/g, " ");
  assert.equal(read(measureText("fr", 138.678, "Mbit/s")), "138,7 Mbit/s");
  assert.equal(measureText("en", 2.674, "ms"), "2.7 ms");
  assert.equal(measureText("en", 0.043, "Mbit/s"), "0.04 Mbit/s", "a small traffic does not read as none");
  assert.deepEqual([12, 0, -0.256].map(value => measureText("en", value)), ["12", "0", "-0.26"]);
  assert.equal(read(measureText("fr", 1234.567)), "1 234,6");
  assert.deepEqual([866.667, 1000, 2500, 1234].map(rate => rateText("en", rate)),
    ["866.7 Mbit/s", "1 Gbit/s", "2.5 Gbit/s", "1.23 Gbit/s"]);
  const told = (facts, node, extra) => {
    const rows = [];
    facts.call(view(extra), {node_id: "n", ...node},
      {group() {}, rows: [], add: (label, value) => value != null && rows.push(read(String(value)))}, []);
    return rows;
  };
  assert.ok(told(lanTopologyRecordHardwareFacts, {power_watts: 41.237}, {linkQualityFacts() {}}).includes("41,2 W"));
  assert.ok(told(lanTopologyRecordStateFacts, {traffic_mbps: 7.125}, {recordAlertFact() {}, recordTrackerFacts() {}, record: {}}).includes("7,1 Mbit/s"));
});

test("no rate, power nor Internet reading is written beside the one function that limits its decimals", () => {
  const root = new URL("../src/", import.meta.url), found = [];
  for (const file of readdirSync(root, {recursive: true}).filter(name => name.endsWith(".ts"))) {
    readFileSync(new URL(file, root), "utf8").split("\n").forEach((line, index) => {
      if (/toLocaleString\([^{]*$/.test(line) && /[ "`](?:[MG]bit\/s|W)["`]|metric\.(?:value|unit)/.test(line)) found.push(file + ":" + (index + 1));
    });
  }
  assert.deepEqual(found, []);
});
