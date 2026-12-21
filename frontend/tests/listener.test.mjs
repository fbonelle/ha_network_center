// What the panel says of the Wi-Fi listeners: the origin of a placement, and each listener's line.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";

const {estimatedLabel, listenerLine, topologyMessagesEn} = runInNewContext(
  bundle + "\n({estimatedLabel,listenerLine,topologyMessagesEn})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date});

test("an access point a listener places a client under names the listener", () => {
  const m = topologyMessagesEn;
  assert.equal(estimatedLabel(m, {estimated_wifi_source: "listener"}), "Access point heard by the Wi-Fi listener");
  assert.equal(estimatedLabel(m, {estimated_wifi_source: "ssid"}), m.radios.deduced_ap);
  assert.equal(estimatedLabel(m, {estimated_wifi_source: "subnet"}), m.wifi_estimated_by_ip);
});

test("a listener's line says its state, the BSSIDs it listens to and the clients it hears", () => {
  const m = topologyMessagesEn;
  assert.equal(listenerLine(m, "en", {name: "Garage listener", state: "listening", declared: 1, clients: 12}),
    "Garage listener · listening · 1 BSSID listened to · 12 clients heard");
  assert.equal(listenerLine(m, "en", {name: null, state: "offline"}), "Wi-Fi listener · offline",
    "an offline listener has no counts, and an unnamed one takes the source's name");
  assert.equal(listenerLine(m, "en", {name: "Attic", state: "idle", declared: 0, clients: 0}),
    "Attic · idle: no BSSID to listen to · 0 BSSIDs listened to · 0 clients heard");
});
