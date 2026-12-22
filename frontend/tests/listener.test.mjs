// What the panel says of the Wi-Fi listeners: the origin of a placement, and each listener's block.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";

const {estimatedLabel, listenerFacts, listenerHint, listenerNeedsAttention, listenersToCheck, lanTopologySourcesSummary,
  lanTopologySourcesNeedAttention, formatTopologyMessage, topologyMessagesEn} = runInNewContext(
  bundle + "\n({estimatedLabel,listenerFacts,listenerHint,listenerNeedsAttention,listenersToCheck,lanTopologySourcesSummary,"
    + "lanTopologySourcesNeedAttention,formatTopologyMessage,topologyMessagesEn})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date});

test("an access point a listener places a client under names the listener", () => {
  const m = topologyMessagesEn;
  assert.equal(estimatedLabel(m, {estimated_wifi_source: "listener"}), "Access point heard by the Wi-Fi listener");
  assert.equal(estimatedLabel(m, {estimated_wifi_source: "ssid"}), m.radios.deduced_ap);
  assert.equal(estimatedLabel(m, {estimated_wifi_source: "subnet"}), m.wifi_estimated_by_ip);
});

test("a listener says the bands it hears, the radios it listens to and the clients it hears", () => {
  const m = topologyMessagesEn;
  assert.equal(listenerFacts(m, "en", {name: "Garage listener", state: "listening", bands: [5, 2.4], radios: 1, clients: 12}),
    "Hears 2.4 GHz and 5 GHz · 1 radio listened to · 12 clients heard");
  assert.equal(listenerFacts(m, "en", {state: "listening", bands: [2.4, 5, 6], radios: 13, clients: 1}),
    "Hears 2.4 GHz, 5 GHz, and 6 GHz · 13 radios listened to · 1 client heard", "a listener that hears 6 GHz says so");
  assert.equal(listenerFacts(m, "fr", {state: "idle", bands: [2.4], clients: 2}), "Hears 2,4 GHz · 2 clients heard",
    "figures follow the reader's language");
  assert.equal(listenerFacts(m, "en", {name: null, state: "offline"}), "", "an offline listener says nothing of what it heard");
});

test("a listener that is offline or whose capture stopped needs attention and says why", () => {
  const m = topologyMessagesEn;
  assert.equal(listenerNeedsAttention({state: "listening"}), false);
  assert.equal(listenerNeedsAttention({state: "idle"}), false, "a listener with nothing to listen to is fine");
  assert.equal(listenerNeedsAttention({state: "offline"}), true);
  assert.equal(listenerNeedsAttention({state: "error"}), true);
  assert.equal(listenerHint(m, "en", {state: "listening"}), "");
  assert.equal(listenerHint(m, "en", {state: "error"}), "Its Wi-Fi card no longer listens. Restart the listener.");
  assert.equal(listenerHint(m, "en", {state: "offline"}), "Its clients are no longer read; the other listeners carry on.");
  assert.match(listenerHint(m, "en", {state: "offline", since: "2020-03-04T05:06:00+00:00"}),
    /^Since .*2020.*\. Its clients are no longer read; the other listeners carry on\.$/, "since when, as the panel writes a moment");
  assert.equal(listenerHint(m, "en", {state: "offline", since: "soon"}), m.listeners.offline_hint, "a date that cannot be read is left out");
});

test("the source says how many of its listeners need attention", () => {
  const m = topologyMessagesEn;
  assert.equal(listenersToCheck(m, "en", [{state: "listening"}, {state: "idle"}]), "");
  assert.equal(listenersToCheck(m, "en", [{state: "listening"}, {state: "offline"}]), "1 listener to check");
  assert.equal(listenersToCheck(m, "en", [{state: "error"}, {state: "offline"}]), "2 listeners to check");
});

test("a listener to check makes the network sources need attention, and is named in their summary", () => {
  const m = topologyMessagesEn;
  const view = snapshot => ({snapshot, messages: m, format: (text, values) => formatTopologyMessage(text, "en", values)});
  const quiet = view({nodes: [], listener_attention: []});
  assert.equal(lanTopologySourcesNeedAttention.call(quiet), false);
  assert.equal(lanTopologySourcesSummary.call(quiet), m.admin_summary.sources_ok);
  const noisy = view({nodes: [{node_id: "router", name: "Router"}],
    access_point_detail_missing: [{router_id: "router", cause: "option_off"}],
    listener_attention: [{name: "Attic", state: "offline"}, {name: null, state: "error"}]});
  assert.equal(lanTopologySourcesNeedAttention.call(noisy), true);
  assert.equal(lanTopologySourcesSummary.call(noisy),
    formatTopologyMessage(m.admin_summary.sources_option_off, "en", {router: "Router"}) + " ; Attic: offline ; Wi-Fi listener: capture stopped");
  assert.equal(lanTopologySourcesNeedAttention.call(view({nodes: [], listener_attention: [{name: "Attic", state: "error"}]})), true,
    "a listener alone is enough");
});
