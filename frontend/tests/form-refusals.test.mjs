import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";

// What a form of the panel is refused for: each refusal with the place of its field, in the order
// the form is read, whether the form itself refused it or Home Assistant before it.
const {formRefusals, placedFields, typedValues, valueAt} = runInNewContext(
  bundle + "\n({formRefusals,placedFields,typedValues,valueAt})", {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date, TextEncoder});
const plain = value => JSON.parse(JSON.stringify(value));
const schema = [
  {name: "position", type: "expandable", schema: [{name: "link"}, {name: "speed_mbps"}]},
  {name: "presence", type: "expandable", schema: [{name: "mac_addresses"}, {name: "connectivity_max_age"}]},
  {name: "minutes"},
];
const said = errors => plain(formRefusals(schema, errors)).map(({path, code}) => `${path.join(".")}=${code}`);

test("each refusal is placed in the section of its field, in the order the form is read", () => {
  assert.deepEqual(plain(placedFields(schema).map(item => item.path.join("."))), ["position.link", "position.speed_mbps", "presence.mac_addresses", "presence.connectivity_max_age", "minutes"]);
  assert.deepEqual(said({minutes: "invalid_value", mac_addresses: "invalid_mac", presence: "invalid_mac", speed_mbps: "invalid_speed", position: "invalid_speed"}),
    ["position.speed_mbps=invalid_speed", "presence.mac_addresses=invalid_mac", "minutes=invalid_value"]);
  // What concerns the whole form comes first, and a field nobody asked for is said of the form.
  assert.deepEqual(said({mac_addresses: "invalid_mac", base: "invalid_topology"}), ["=invalid_topology", "presence.mac_addresses=invalid_mac"]);
  assert.deepEqual(said({elsewhere: "invalid_value"}), ["=invalid_value"]);
  assert.deepEqual(said({}), []);
});

test("what Home Assistant refuses by itself is found by the place its sentence names", () => {
  assert.deepEqual(said({base: ["value must be at most 604800 at 'presence.connectivity_max_age'", "expected int for dictionary value @ data['position']['speed_mbps']", "Value 9.0 is too large at 'minutes'"]}),
    ["position.speed_mbps=invalid_value", "presence.connectivity_max_age=invalid_value", "minutes=invalid_value"]);
  assert.deepEqual(said({base: ["something else entirely"]}), ["=invalid_value"]);
  assert.deepEqual(said({minutes: "value must be at least 0"}), ["minutes=invalid_value"], "its sentences are in English: the panel has its own");
});

test("a value is compared as it is kept, whatever the form writes for it", () => {
  const same = [[undefined, ""], [null, []], [{days: 0, hours: 0, minutes: 5, seconds: 0}, {minutes: 5}], [{a: {b: ""}}, {}]];
  for (const [one, other] of same) assert.equal(typedValues(one), typedValues(other), JSON.stringify([one, other]));
  for (const [one, other] of [[false, undefined], [0, ""], [{minutes: 5}, {minutes: 6}], [["a"], ["b"]]]) assert.notEqual(typedValues(one), typedValues(other), JSON.stringify([one, other]));
  assert.equal(valueAt({presence: {mac_addresses: 1}}, ["presence", "mac_addresses"]), 1);
  assert.equal(valueAt({}, ["presence", "mac_addresses"]), undefined);
});
