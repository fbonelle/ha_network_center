import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const bundle = readFileSync(new URL("../../custom_components/ha_network_center/frontend/ha_network_center.js", import.meta.url), "utf8");
const {maintenancePauses, lanTopologyLinkMedium, formatTopologyMoment, JournalWording, topologyLocale} = runInNewContext(
  bundle + "\n({maintenancePauses,lanTopologyLinkMedium,formatTopologyMoment,JournalWording,topologyLocale})",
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
