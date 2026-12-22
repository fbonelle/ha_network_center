// The name of a radio, what a Wi-Fi listener can fill in of it, and the radio that serves a client.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";

const {radioBandName, radioPlace, radioHeardChannel, radioHeardFill, radiosHeardToFill, lanTopologyClientRadio} = runInNewContext(
  bundle + "\n({radioBandName,radioPlace,radioHeardChannel,radioHeardFill,radiosHeardToFill,lanTopologyClientRadio})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date});

const LOW = "02:00:00:00:00:05", HIGH = "02:00:00:00:00:06";
const radios = [
  {band_ghz: 2.4, networks: [{ssid: "Demo", bssid: "02:00:00:00:00:04"}]},
  {band_ghz: 5, standard: "wifi6", networks: [{ssid: "Demo", bssid: LOW}]},
  {band_ghz: 5, networks: [{ssid: "Demo", bssid: HIGH}]},
  {networks: [{ssid: "Demo-Guests"}]}];
const band = radio => radio.band_ghz;

test("two radios of one band are named by their place, a single one by its band", () => {
  assert.equal(radioBandName("fr", 2.4, radioPlace(radios, radios[0], band)), "2,4 GHz");
  assert.equal(radioBandName("fr", 5, radioPlace(radios, radios[1], band)), "5 GHz – 1");
  assert.equal(radioBandName("en", 5, radioPlace(radios, radios[2], band)), "5 GHz – 2");
  assert.equal(radioPlace(radios, radios[3], band), undefined, "the names without a band are no radio to number");
});

test("the channel of a radio is the one a listener hears one of its BSSIDs on", () => {
  const heard = [{bssid: HIGH, band_ghz: 5, channel: 100}, {bssid: LOW, band_ghz: 5}];
  assert.equal(radioHeardChannel(radios[2], heard), 100);
  assert.equal(radioHeardChannel(radios[1], heard), undefined, "a BSSID heard without its channel gives none");
  assert.equal(radioHeardChannel(radios[0], heard), undefined);
  assert.equal(radioHeardChannel(radios[0], undefined), undefined);
});

test("a listener fills in only what a radio does not specify and its band allows", () => {
  const heard = {bssid: LOW, band_ghz: 5, channel: 36, channel_width_mhz: 80, standard: "wifi6"};
  assert.equal(JSON.stringify(radioHeardFill(5, undefined, undefined, heard)), JSON.stringify({standard: "wifi6", width: 80}));
  assert.equal(JSON.stringify(radioHeardFill(5, "wifi5", undefined, heard)), JSON.stringify({width: 80}), "a declared standard is kept");
  assert.equal(JSON.stringify(radioHeardFill(5, "wifi6", 160, heard)), "{}", "nothing is left to fill in");
  assert.equal(JSON.stringify(radioHeardFill(5, undefined, undefined, {...heard, standard: "wifi6e", channel_width_mhz: 320})), "{}",
    "a standard the band does not have, and a width its standard does not allow, are not offered");
});

test("an equipment is to complete while a listener hears something one of its radios leaves unspecified", () => {
  const heard = [{bssid: LOW, band_ghz: 5, channel: 36, channel_width_mhz: 80, standard: "wifi6"}];
  assert.equal(radiosHeardToFill({wifi_radios: radios, heard_radios: heard}), true, "the width of the first 5 GHz radio is heard");
  assert.equal(radiosHeardToFill({wifi_radios: [{...radios[1], channel_width_mhz: 80}], heard_radios: heard}), false);
  assert.equal(radiosHeardToFill({wifi_radios: radios, heard_radios: [{bssid: LOW, band_ghz: 5, channel: 36}]}), false,
    "a channel alone fills nothing in");
  assert.equal(radiosHeardToFill({wifi_radios: radios}), false);
  assert.equal(radiosHeardToFill({heard_radios: heard}), false);
});

test("a client's radio is the one its place names, else the only radio of its band", () => {
  const point = {node_id: "ap", wifi_radios: radios, heard_radios: [{bssid: HIGH, band_ghz: 5, channel: 100},
    {bssid: "02:00:00:00:00:04", band_ghz: 2.4, channel: 6}]};
  const client = fields => ({node_id: "c", observed_wifi_parent_id: "ap", ...fields});
  assert.equal(lanTopologyClientRadio([point], client({wifi_band_ghz: 5, wifi_radio_index: 2})).channel, 100);
  assert.equal(lanTopologyClientRadio([point], client({wifi_band_ghz: 5, wifi_radio_index: 1})).channel, undefined,
    "the first radio is not heard");
  assert.equal(lanTopologyClientRadio([point], client({wifi_band_ghz: 5})).channel, undefined,
    "two radios of the band and no place: the radio is not known");
  assert.equal(lanTopologyClientRadio([point], client({wifi_band_ghz: 2.4})).channel, 6, "the only radio of its band needs no place");
  assert.equal(lanTopologyClientRadio([], client({wifi_band_ghz: 5, wifi_radio_index: 2})).channel, undefined);
  assert.equal(lanTopologyClientRadio([point], {node_id: "c", estimated_wifi_parent_id: "ap", wifi_band_ghz: 2.4}).channel, 6,
    "an estimated access point is read the same way");
});
