// What the radios announce and a Wi-Fi listener hears: load, protection, aids to roaming, and their Journal lines.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle, languages } from "./bundle-source.mjs";

const names = "radioHeardLoad,networkHeardSecurity,heardRoaming,inconsistencyCount,percentText,listText,JournalWording,"
  + "topologyMessagesEn,topologyLocale,thresholdGroups";
const {radioHeardLoad, networkHeardSecurity, heardRoaming, inconsistencyCount, percentText, listText, JournalWording,
  topologyMessagesEn, topologyLocale, thresholdGroups} = runInNewContext(
  bundle + "\n({" + names + "})", {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date});

const MAIN_24 = "02:00:5e:20:00:11", MAIN_5 = "02:00:5e:20:00:12", GUEST_5 = "02:00:5e:20:00:32", MAIN_6 = "02:00:5e:20:00:14";
const radios = [
  {band_ghz: 2.4, networks: [{ssid: "Demo", bssid: MAIN_24}]},
  {band_ghz: 5, networks: [{ssid: "Demo", bssid: MAIN_5}, {ssid: "Demo-Guests", bssid: GUEST_5}]},
  {band_ghz: 6, networks: [{ssid: "Demo", bssid: MAIN_6}]},
  {networks: [{ssid: "Demo-Lab"}]}];
const plain = value => JSON.parse(JSON.stringify(value ?? null));

test("a radio's load adds the clients of its networks and takes the occupancy of its channel", () => {
  const heard = [
    {bssid: MAIN_5, band_ghz: 5, stations: 9, utilization: 78, loaded: true},
    {bssid: GUEST_5, band_ghz: 5, stations: 5, utilization: 76},
    {bssid: MAIN_24, band_ghz: 2.4, channel: 1}];
  assert.deepEqual(plain(radioHeardLoad(radios[1], heard)), {stations: 14, utilization: 78, loaded: true});
  assert.equal(radioHeardLoad(radios[0], heard), undefined, "a radio heard without its load has none");
  assert.equal(radioHeardLoad(radios[2], heard), undefined);
  assert.equal(radioHeardLoad(radios[1], undefined), undefined);
  assert.deepEqual(plain(radioHeardLoad(radios[1], [{bssid: MAIN_5, band_ghz: 5, utilization: 12}])), {utilization: 12, loaded: false});
  assert.deepEqual(plain(radioHeardLoad(radios[1], [{bssid: MAIN_5, band_ghz: 5, stations: 0}])), {stations: 0, loaded: false});
});

test("the protection of a network is read over its BSSIDs, from none to the newest", () => {
  const heard = [{bssid: MAIN_24, band_ghz: 2.4, security: "wpa2_wpa3"}, {bssid: MAIN_5, band_ghz: 5, security: "wpa2"},
    {bssid: GUEST_5, band_ghz: 5, security: "open"}, {bssid: MAIN_6, band_ghz: 6}];
  assert.deepEqual(plain(networkHeardSecurity(radios, "Demo", heard)), ["wpa2", "wpa2_wpa3"]);
  assert.deepEqual(plain(networkHeardSecurity(radios, "Demo-Guests", heard)), ["open"]);
  assert.deepEqual(plain(networkHeardSecurity(radios, "Demo-Lab", heard)), [], "a name without a BSSID is heard nowhere");
  assert.deepEqual(plain(networkHeardSecurity(radios, "Demo", undefined)), []);
});

test("the aids to roaming are those any radio announces, and none when no listener heard them say", () => {
  assert.equal(heardRoaming(undefined), undefined);
  assert.equal(heardRoaming([{bssid: MAIN_5, band_ghz: 5}]), undefined);
  assert.deepEqual(plain(heardRoaming([{bssid: MAIN_5, band_ghz: 5, roaming: []}])), [], "said, and announced none");
  assert.deepEqual(plain(heardRoaming([{bssid: MAIN_5, band_ghz: 5, roaming: ["v"]}, {bssid: MAIN_24, band_ghz: 2.4, roaming: ["r", "k"]}])),
    ["k", "v", "r"]);
});

test("the inconsistencies count the findings nobody marked as seen", () => {
  const snapshot = {nodes: [{wifi_issues: ["port_unknown"]}, {}], wifi_security: [
    {kind: "open", ssid: "Demo-Guests", token: "a", seen: false}, {kind: "mismatch", ssid: "Demo", token: "b", seen: true}]};
  assert.equal(inconsistencyCount(snapshot), 2);
  assert.equal(inconsistencyCount({nodes: []}), 0);
  assert.equal(inconsistencyCount(undefined), 0);
});

test("a share and a list read in the reader's language", () => {
  assert.equal(percentText("en", 41), "41%");
  assert.equal(percentText("fr", 41).replace(/\s/g, " "), "41 %");
  assert.equal(listText("en", ["Hall", "Cellar"]), "Hall and Cellar");
  assert.equal(listText("fr", ["802.11k", "802.11v", "802.11r"]), "802.11k, 802.11v et 802.11r");
});

test("the Journal tells a radio's new channel and a network's new protection", () => {
  const line = (kind, detail) => ({id: kind, at: 0, family: "wifi", kind, node_id: "n", name: "Router", detail, routine: false});
  const english = new JournalWording(topologyMessagesEn, {language: "en", states: {}}, "UTC");
  const french = new JournalWording(topologyLocale("fr").messages, {language: "fr", states: {}}, "UTC");
  const single = line("radio_channel_changed", {before: 100, after: 116, band_ghz: 5, index: 2, count: 1, field: "channel"});
  assert.equal(english.action(single), "The 5 GHz – 2 radio moved from channel 100 to channel 116");
  assert.equal(french.action(single), "La radio 5 GHz – 2 est passée du canal 100 au canal 116");
  const mesh = line("radio_channel_changed", {before: 1, after: 6, band_ghz: 2.4, count: 3, others: ["Cellar", "Hall"]});
  assert.equal(english.action(mesh), "The 2.4 GHz radios moved from channel 1 to channel 6 (also on Cellar and Hall)");
  assert.equal(french.action(mesh), "Les radios 2,4 GHz sont passées du canal 1 au canal 6 (aussi sur Cellar et Hall)");
  const security = line("network_security_changed", {before: "wpa2", after: "wpa2_wpa3", ssid: "Demo-IoT", count: 1});
  assert.equal(english.action(security), "The network Demo-IoT went from WPA2 to WPA2 and WPA3");
  assert.equal(french.action(security), "Le réseau Demo-IoT est passé de WPA2 à WPA2 et WPA3");
  const several = line("network_security_changed", {before: "wpa2", after: "wpa2+wpa2_wpa3", ssid: "Demo", count: 1});
  assert.equal(english.action(several), "The network Demo went from WPA2 to WPA2 / WPA2 and WPA3");
  assert.equal(english.action(line("radio_channel_changed", {before: null, after: "x", band_ghz: 5})),
    "The 5 GHz radio moved from channel — to channel —", "a value that is not a channel is not written");
  // The listeners are named as the source, like any other line names its own.
  assert.match(french.details({...single, detail: {...single.detail, sources: ["wifi_listener"]}}, 0), /Écouteurs Wi-Fi/);
});

test("the Journal gives one line to a radio that kept changing channel, with its count and its channels", () => {
  const line = detail => ({id: "u", at: 0, family: "wifi", kind: "radio_channel_unstable", node_id: "n", name: "Router", detail, routine: false});
  const wording = language => new JournalWording(topologyLocale(language).messages, {language, states: {}}, "UTC");
  const moved = line({count: 37, band_ghz: 5, index: 2, channels: [100, 116, 132]});
  assert.equal(wording("en").action(moved), "The 5 GHz – 2 radio changed channel 37 times without settling on one (channels 100, 116, and 132)");
  assert.equal(wording("fr").action(moved), "La radio 5 GHz – 2 a changé de canal 37 fois sans se fixer (canaux 100, 116 et 132)");
  // The words agree with the count, in the forms each language has.
  const polish = count => wording("pl").action(line({count, band_ghz: 2.4, channels: []}));
  assert.match(polish(3), /3 razy/);
  assert.match(polish(22), /22 razy/);
  assert.match(wording("uk").action(line({count: 6, band_ghz: 2.4, channels: []})), /6 разів/);
  assert.match(wording("ro").action(line({count: 20, band_ghz: 2.4, channels: []})), /de 20 de ori/);
  // Without a channel kept, or with something that is no channel, the line stops at the count.
  assert.equal(wording("en").action(line({count: 6, band_ghz: 2.4, channels: ["x", null]})), "The 2.4 GHz radio changed channel 6 times without settling on one");
  for (const language of languages)
    assert.ok(wording(language).action(moved).includes("37"), language);
});

test("the threshold of a loaded radio is offered with the link quality, in percent", () => {
  const link = thresholdGroups.find(group => group.group === "link");
  assert.ok(link.fields.some(([field, unit]) => field === "radio_loaded_percent" && unit === "percent"));
  for (const language of languages)
    assert.ok(topologyLocale(language).messages.thresholds.fields.radio_loaded_percent, language);
});

test("what a device said it can do reads as its generation and its bands", () => {
  const {deviceWifiText} = runInNewContext(bundle + "\n({deviceWifiText})", {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date});
  const fr = topologyLocale("fr").messages;
  assert.equal(deviceWifiText(fr, "fr", {standard: "wifi4", bands: [2.4], at: 0}), "Wi-Fi 4 · 2,4 GHz seulement");
  assert.equal(deviceWifiText(topologyMessagesEn, "en", {standard: "wifi6e", bands: [6, 2.4, 5], at: 0}), "Wi-Fi 6E · 2.4 / 5 / 6 GHz");
  assert.equal(deviceWifiText(topologyMessagesEn, "en", {standard: "wifi5", bands: [], at: 0}), "Wi-Fi 5", "a device that listed no band");
  assert.equal(deviceWifiText(topologyMessagesEn, "en", {bands: [5], at: 0}), "5 GHz only", "a device that announced no generation");
  assert.equal(deviceWifiText(topologyMessagesEn, "en", {bands: [], at: 0}), "");
  assert.equal(deviceWifiText(topologyMessagesEn, "en", undefined), "");
  for (const language of languages) {
    const words = topologyLocale(language).messages.radios;
    assert.ok(words.device_wifi && words.only_band.includes("{band}") && words.device_wifi_note.includes("{ago}"), language);
  }
});
