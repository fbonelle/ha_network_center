// What the panel says of the Wi-Fi listeners: the origin of a placement, and each listener's block.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle, languages } from "./bundle-source.mjs";

const {estimatedLabel, listenerFacts, listenerHint, listenerNeedsAttention, AgentSettings, lanTopologyMissingAccessPoints, lanTopologyAgentsNeedAttention, lanTopologySourcesSummary,
  lanTopologySourcesNeedAttention, formatTopologyMessage, followableRadios, followHint, radioName, topologyMessagesEn,
  listenerReception, listenerWeakHint, listenerFrames, topologyLocale, originLabel, inventorySourceLabel, learnIntegrationNames,
  journalOrigins, evidenceLabel, listenersOff, listenerVersionText, listenerVersionLine, listenerUpdateGuide} = runInNewContext(
  bundle + "\n({estimatedLabel,listenerFacts,listenerHint,listenerNeedsAttention,AgentSettings,lanTopologyMissingAccessPoints,lanTopologyAgentsNeedAttention,lanTopologySourcesSummary,"
    + "lanTopologySourcesNeedAttention,formatTopologyMessage,followableRadios,followHint,radioName,topologyMessagesEn,"
    + "listenerReception,listenerWeakHint,listenerFrames,topologyLocale,originLabel,inventorySourceLabel,learnIntegrationNames,journalOrigins,evidenceLabel,"
    + "listenersOff,listenerVersionText,listenerVersionLine,listenerUpdateGuide})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date, console: {debug() {}}});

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
  assert.equal(listenerHint(m, "en", {state: "error"}), "Its Wi-Fi card no longer listens. The listener tries again by itself; restart it if this lasts.");
  assert.equal(listenerHint(m, "en", {state: "offline"}), "Its clients are no longer read; the other listeners carry on.");
  assert.match(listenerHint(m, "en", {state: "offline", since: "2020-03-04T05:06:00+00:00"}),
    /^Since .*2020.*\. Its clients are no longer read; the other listeners carry on\.$/, "since when, as the panel writes a moment");
  assert.equal(listenerHint(m, "en", {state: "offline", since: "soon"}), m.listeners.offline_hint, "a date that cannot be read is left out");
});

test("a listener to check makes the agents need attention, a router without access points the network sources", () => {
  const m = topologyMessagesEn;
  const view = snapshot => ({snapshot, messages: m, locale: {language: "en"}, format: (text, values) => formatTopologyMessage(text, "en", values),
    agentSettings: settings(snapshot), missingAccessPoints: lanTopologyMissingAccessPoints});
  const settings = snapshot => Object.assign(Object.create(AgentSettings.prototype), {host: {messages: () => m, language: () => "en", hass: () => undefined, snapshot: () => snapshot}});
  const agents = snapshot => settings(snapshot).summary();
  const quiet = {nodes: [], listener_attention: [], sources: [{key: "wifi_listener", state: "active", provides: ["listener"], name: ""}]};
  assert.equal(lanTopologySourcesNeedAttention.call(view(quiet)), false);
  assert.equal(lanTopologySourcesSummary.call(view(quiet)), m.admin_summary.sources_ok);
  assert.deepEqual([lanTopologyAgentsNeedAttention.call(view(quiet)), agents(quiet)], [false, "Listening"]);
  const noisy = {...quiet, nodes: [{node_id: "router", name: "Router"}], sources: [{...quiet.sources[0], state: "partial", failing: 1, total: 2}],
    access_point_detail_missing: [{router_id: "router", cause: "option_off", domain: "demo_router", integration: "Demo Router", option: {en: "Report the access points", fr: "Indiquer les bornes"}}],
    listener_attention: [{name: "Attic", state: "offline"}, {name: null, state: "error"}]};
  const unnamed = formatTopologyMessage(m.admin_summary.sources_option_off, "en", {router: "Router"});
  assert.deepEqual([lanTopologySourcesNeedAttention.call(view(noisy)), lanTopologySourcesSummary.call(view(noisy))], [true, unnamed],
    "a listener that fails is told by the agents, not by the sources");
  assert.deepEqual([lanTopologyAgentsNeedAttention.call(view(noisy)), agents(noisy)], [true, "2 to check"]);
  assert.deepEqual([...settings(noisy).troubles()], ["Attic: offline", "Wi-Fi listener: capture stopped"], "each by its name");
  assert.equal(lanTopologySourcesNeedAttention.call(view({...noisy, access_point_detail_missing: []})), false);
  // A router is told on the line of the integration that reads it.
  assert.equal(lanTopologyMissingAccessPoints.call(view(noisy), "demo_router"), unnamed);
  assert.equal(lanTopologyMissingAccessPoints.call(view(noisy), "another"), undefined);
  // Turned off, not installed, not read yet.
  assert.equal(agents({...quiet, sources: [{...quiet.sources[0], state: "off"}]}), m.source_map.turned_off);
  assert.equal(agents({...quiet, sources: []}), m.agents.none_title);
  assert.equal(agents({...quiet, sources: null}), "");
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
});

test("a listener says how well it hears the radios, which ones weakly, and what to do", () => {
  const m = topologyMessagesEn, fr = topologyLocale("fr").messages;
  const listener = {state: "listening", reception: {good: 11, weak: 2, silent: 1,
    weak_radios: [{name: "Cellar", band_ghz: 2.4}, {name: "Router", band_ghz: 5, index: 1}]}};
  assert.equal(listenerReception(m, "en", listener), "Reception of the radios: 11 heard well, 2 weak, 1 not heard");
  assert.equal(listenerReception(fr, "fr", listener), "Réception des radios : 11 bien entendues, 2 faibles, 1 non entendue");
  assert.equal(listenerReception(fr, "fr", {state: "listening", reception: {good: 1, fair: 3}}), "Réception des radios : 1 bien entendue, 3 moyennement");
  assert.equal(listenerWeakHint(m, "en", listener),
    "Weak: Cellar · 2.4 GHz and Router · 5 GHz – 1. Move the listener closer to these access points, or add a second one.");
  assert.equal(listenerWeakHint(fr, "fr", listener),
    "Faibles : Cellar · 2,4 GHz et Router · 5 GHz – 1. Rapprochez l’écouteur de ces bornes, ou ajoutez-en un second.");
  for (const quiet of [{state: "listening"}, {state: "listening", reception: {}}, {state: "listening", reception: {good: 3}}]) {
    assert.equal(listenerWeakHint(m, "en", quiet), "");
  }
  assert.equal(listenerReception(m, "en", {state: "listening"}), "", "a card that reports no signal says nothing of its reception");
  assert.equal(listenerReception(m, "en", {state: "listening", reception: {}}), "");
});

test("a listener that stays on the radio it follows says so, instead of counting the others as not heard", () => {
  const m = topologyMessagesEn, fr = topologyLocale("fr").messages;
  const tuned = {state: "listening", follow_state: "tuned", reception: {good: 1, silent: 5, followed: "good"}};
  assert.equal(listenerReception(m, "en", tuned), "Followed radio: heard well. The 5 others are not listened to while it follows it.");
  assert.equal(listenerReception(fr, "fr", tuned), "Radio suivie : bien entendue. Les 5 autres ne sont pas écoutées tant qu’il la suit.");
  assert.equal(listenerReception(fr, "fr", {...tuned, reception: {weak: 1, silent: 1, followed: "weak"}}),
    "Radio suivie : faiblement entendue. L’autre n’est pas écoutée tant qu’il la suit.");
  assert.equal(listenerReception(m, "en", {...tuned, reception: {fair: 1, followed: "fair"}}), "Followed radio: heard fairly.",
    "a listener given one radio has no other to name");
  // While it searches its radio it goes through every channel again: the usual counts stand.
  for (const state of ["searching", "silent", undefined]) {
    assert.equal(listenerReception(m, "en", {...tuned, follow_state: state}), "Reception of the radios: 1 heard well, 5 not heard");
  }
  assert.equal(listenerReception(m, "en", {...tuned, reception: {silent: 6}}), "Reception of the radios: 6 not heard",
    "a followed radio that gives no signal is told by the usual counts");
});

test("a source of the inventory carries one name, in the list and in the comparison of two days", () => {
  const m = topologyMessagesEn;
  assert.deepEqual(["arp", "dhcp", "registry", "wifi_listener", "topology", "tplink_router"].map(key => inventorySourceLabel(m, key)),
    ["ARP", "DHCP", "Home Assistant", m.listeners.name, undefined, undefined]);
  // The comparison never falls back on the title Home Assistant gives an integration of the same name.
  const hass = {localize: key => key === "component.dhcp.title" ? "DHCP Discovery" : key === "component.tplink_router.title" ? "TP-Link Router" : ""};
  assert.deepEqual(["dhcp", "arp", "registry", "wifi_listener", "tplink_router", "panel", "unknown_key"].map(key => originLabel(m, hass, key)),
    ["DHCP", "ARP", "Home Assistant", m.listeners.name, "TP-Link Router", m.changes.origins.panel, "unknown key"]);
  // An integration whose title Home Assistant has not loaded keeps the name its makers use, everywhere.
  assert.equal(originLabel(m, {}, "tplink_router"), "TP-Link Router");
});

test("a listener says the frames it hears a minute, and those it drops", () => {
  const m = topologyMessagesEn, fr = topologyLocale("fr").messages;
  assert.equal(listenerFrames(m, "en", {state: "listening", frames_per_minute: 1240, dropped_per_minute: 0}), "1,240 frames heard a minute, none dropped");
  assert.equal(listenerFrames(fr, "fr", {state: "listening", frames_per_minute: 1240, dropped_per_minute: 0}).replace(/\s/g, " "),
    "1 240 trames entendues par minute, aucune perdue");
  assert.equal(listenerFrames(fr, "fr", {state: "listening", frames_per_minute: 1, dropped_per_minute: 12}), "1 trame entendue par minute, 12 perdues par minute");
  assert.equal(listenerFrames(m, "en", {state: "listening", frames_per_minute: 30}), "30 frames heard a minute", "without the count of drops");
  assert.equal(listenerFrames(m, "en", {state: "listening"}), "");
  for (const language of languages) {
    const words = topologyLocale(language).messages.listeners;
    for (const key of ["reception", "heard_good_other", "heard_fair_one", "heard_weak_other", "heard_silent_one", "weak_hint", "frames_other",
      "dropped_none", "dropped_other", "frames_line"]) assert.ok(words[key], language + " " + key);
  }
});

test("an integration without a title in Home Assistant is named by its manifest, asked once", async () => {
  const m = topologyMessagesEn, asked = [];
  const hass = {config: {components: ["demo_box", "demo_mesh", "arp"]}, localize: () => "", callWS: async message => {
    asked.push(message);
    return [{domain: "demo_box", name: "Demo Box"}, {domain: "demo_mesh", name: "Demo Mesh"}];
  }};
  assert.equal(originLabel(m, hass, "demo_box"), "demo box", "until its manifest is read, its key in words");
  // What the catalogs name, an entity and an integration that is no longer loaded ask nothing.
  await learnIntegrationNames(hass, m, ["demo_box", "arp", "wifi_listener", "device_tracker.phone", "removed_box", "demo_box", "demo_mesh"]);
  assert.deepEqual(JSON.parse(JSON.stringify(asked)), [{type: "manifest/list", integrations: ["demo_box", "demo_mesh"]}]);
  assert.equal(originLabel(m, hass, "demo_box"), "Demo Box");
  assert.equal(originLabel(m, {...hass, localize: () => "Boîte de démo"}, "demo_box"), "Boîte de démo", "the title in the reader's language comes first");
  assert.equal(originLabel(m, hass, "removed_box"), "removed box");
  await learnIntegrationNames(hass, m, ["demo_box", "demo_mesh"]);
  assert.equal(asked.length, 1, "a name already known is not asked again");
  // A refusal leaves the key in words and is asked again the next time.
  const refused = {config: {components: ["demo_late"]}, callWS: async () => { throw new Error("refused"); }};
  await learnIntegrationNames(refused, m, ["demo_late"]);
  assert.equal(originLabel(m, refused, "demo_late"), "demo late");
});

test("the Journal names the integrations its lines and its settings cite", () => {
  const entries = [{detail: {sources: ["demo_box", "device_tracker.phone"]}}, {detail: {}},
    {detail: {settings: [{key: "disabled_network_sources", before: [], after: ["demo_mesh"]}, {key: "alert_targets", after: ["notify.phone"]}]}}];
  assert.deepEqual([...journalOrigins({}, entries)], ["demo_box", "device_tracker.phone", "demo_mesh"], "a tracker nobody registered keeps its name");
  assert.deepEqual([...journalOrigins({entities: {"device_tracker.phone": {platform: "demo_box"}}}, entries)], ["demo_box", "demo_box", "demo_mesh"]);
});

test("a tracker reads as the integration that publishes it, any other entity by its name", () => {
  const m = topologyMessagesEn, hass = {localize: key => key === "component.demo_box.title" ? "Demo Box" : "",
    entities: {"device_tracker.phone": {platform: "demo_box"}},
    states: {"device_tracker.phone": {attributes: {friendly_name: "Phone of the hall"}}, "sensor.phone_bssid": {attributes: {friendly_name: "Phone BSSID"}},
      "device_tracker.gone": {attributes: {friendly_name: "Gone"}}}};
  assert.equal(evidenceLabel(m, hass, "device_tracker.phone"), "Demo Box", "its own name is that of the device it follows");
  assert.equal(evidenceLabel(m, hass, "device_tracker.hnc_listener_02005e00aa01_client_02005e100001"), m.listeners.name);
  assert.equal(evidenceLabel(m, hass, "sensor.phone_bssid"), "Phone BSSID");
  assert.equal(evidenceLabel(m, hass, "device_tracker.gone"), "Gone", "a tracker nobody registered keeps its name");
  assert.equal(evidenceLabel(m, hass, "sensor.removed"), "sensor.removed");
  assert.equal(evidenceLabel(m, hass, "arp"), "ARP");
  assert.equal(evidenceLabel(m, hass, "manual"), originLabel(m, hass, "manual"));
});

test("the listeners on another version are told by version, and the network sources show each one's", () => {
  const m = topologyMessagesEn, listener = (id, name, version, gap) => ({id, name, version, gap});
  const versions = [listener("2", "Hall", "2026.12.3.15", "older"), listener("1", "Attic", "2026.12.3.15", "older"),
    listener("3", null, "2026.12.3.9", "older"), listener("4", "Cellar", "2026.12.3.17", "newer")];
  const older = listenersOff({listener_versions: versions}, "older", "en");
  assert.equal(listenerVersionText(m, "en", older, "2026.12.3.16"),
    "Wi-Fi listener is on 2026.12.3.9, Network Center on 2026.12.3.16. Attic and Hall are on 2026.12.3.15, Network Center on 2026.12.3.16.");
  assert.equal(listenersOff({listener_versions: versions}, "newer", "en").map(item => item.name).join(), "Cellar");
  assert.equal(listenersOff({}, "older", "en").length, 0, "a snapshot of an earlier version lists none");
  assert.equal(listenerVersionText(m, "en", [listener("1", "$& {version}", "2026.12.3.15", "older")], "2026.12.3.16"),
    "$& {version} is on 2026.12.3.15, Network Center on 2026.12.3.16.", "a name is written as it is");
  assert.equal(listenerVersionLine(m, "2026.12.3.16", undefined, "2026.12.3.16"), "Version 2026.12.3.16");
  assert.equal(listenerVersionLine(m, "2026.12.3.15", "older", "2026.12.3.16"), "Version 2026.12.3.15 · update advised: 2026.12.3.16");
  assert.equal(listenerVersionLine(m, "2026.12.3.17", "newer", "2026.12.3.16"), "Version 2026.12.3.17, newer than Network Center (2026.12.3.16)");
  assert.equal(listenerVersionLine(m, undefined, undefined, "2026.12.3.16"), "");
});
