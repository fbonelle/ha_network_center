// What the panel says of the Wi-Fi listeners: the origin of a placement, and each listener's block.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";

const {estimatedLabel, listenerFacts, listenerHint, listenerNeedsAttention, listenersToCheck, lanTopologySourcesSummary,
  lanTopologySourcesNeedAttention, formatTopologyMessage, followableRadios, followHint, radioName, topologyMessagesEn} = runInNewContext(
  bundle + "\n({estimatedLabel,listenerFacts,listenerHint,listenerNeedsAttention,listenersToCheck,lanTopologySourcesSummary,"
    + "lanTopologySourcesNeedAttention,formatTopologyMessage,followableRadios,followHint,radioName,topologyMessagesEn})",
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

// A router with two 5 GHz radios, an access point and a client, as the snapshot rows carry them.
const HOUSE = [
  {name: "Router", wifi_radios: [
    {band_ghz: 2.4, networks: [{ssid: "home", bssid: "02:00:00:00:00:0a"}]},
    {band_ghz: 5, networks: [{ssid: "home", bssid: "02:00:00:00:00:0c"}, {ssid: "guests", bssid: "02:00:00:00:00:0b"}]},
    {band_ghz: 5, networks: [{ssid: "home", bssid: "02:00:00:00:00:0d"}]},
    {band_ghz: 6, networks: [{ssid: "home", bssid: "02:00:00:00:00:0e"}]},
    {networks: [{ssid: "loose", bssid: "02:00:00:00:00:0f"}]}],
   heard_radios: [{bssid: "02:00:00:00:00:0d", band_ghz: 5, channel: 100}, {bssid: "02:00:00:00:00:0a", band_ghz: 2.4}]},
  {name: "Attic", wifi_radios: [{band_ghz: 5, networks: [{ssid: "home"}]}, {band_ghz: 2.4, networks: [{ssid: "home", bssid: "02:00:00:00:00:1a"}]}]},
  {name: "Tablet"}];

test("the radios a listener may follow are those of its bands, named by equipment, band, place and channel", () => {
  const m = topologyMessagesEn;
  assert.deepEqual(JSON.parse(JSON.stringify(followableRadios(m, "en", HOUSE, [2.4, 5]))), [
    {bssid: "02:00:00:00:00:0a", node: "Router", label: "Router · 2.4 GHz"},
    {bssid: "02:00:00:00:00:0b", node: "Router", label: "Router · 5 GHz – 1"},
    {bssid: "02:00:00:00:00:0d", node: "Router", label: "Router · 5 GHz – 2 (channel 100)"},
    {bssid: "02:00:00:00:00:1a", node: "Attic", label: "Attic · 2.4 GHz"}],
  "a radio without a BSSID, the names without a band and a band the listener does not hear are left out");
  assert.equal(followableRadios(m, "en", HOUSE, [2.4, 5, 6]).map(radio => radio.label).filter(label => label.includes("6 GHz")).join(),
    "Router · 6 GHz", "a 6 GHz radio is offered to a listener that hears 6 GHz");
  assert.equal(followableRadios(m, "en", HOUSE, []).length, 0);
  assert.equal(radioName("fr", "Routeur", 2.4), "Routeur · 2,4 GHz");
  assert.equal(radioName("fr", "Routeur", 5, 2), "Routeur · 5 GHz – 2");
});

test("a listener says what it does with the radio it follows, and is to check once it no longer hears it", () => {
  const m = topologyMessagesEn;
  assert.equal(followHint(m, {state: "listening"}), m.listeners.hint_auto);
  assert.equal(followHint(m, {state: "listening", follow: "02:00:00:00:00:0d"}), m.listeners.hint_follow, "a choice not applied yet reads as followed");
  assert.equal(followHint(m, {state: "listening", follow: "02:00:00:00:00:0d", follow_state: "tuned"}), m.listeners.hint_follow);
  assert.equal(followHint(m, {state: "listening", follow: "02:00:00:00:00:0d", follow_state: "searching"}), m.listeners.hint_searching);
  assert.equal(followHint(m, {state: "listening", follow: "02:00:00:00:00:0d", follow_state: "silent"}), "", "said above, in the warning tone");
  const silent = {state: "listening", follow: "02:00:00:00:00:0d", follow_state: "silent", follow_since: "2020-03-04T05:06:00+00:00"};
  assert.equal(listenerNeedsAttention(silent), true);
  assert.equal(listenerNeedsAttention({state: "listening", follow_state: "searching"}), false, "a search that just began is no alarm");
  assert.match(listenerHint(m, "en", silent, "Router · 5 GHz – 2"),
    /^Router · 5 GHz – 2 has been silent since .*2020.*\. The listener is looking for it on the other channels\.$/);
  assert.equal(listenerHint(m, "en", {...silent, follow_since: undefined}, "Router · 5 GHz – 2"),
    "Router · 5 GHz – 2 is silent. The listener is looking for it on the other channels.");
  assert.equal(listenersToCheck(m, "en", [silent, {state: "listening"}]), "1 listener to check");
});
