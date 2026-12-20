import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";
const {cardConfigError} = runInNewContext(bundle + "\n({cardConfigError})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date});

test("a card configuration of the wrong type names the first option it cannot read", () => {
  assert.equal(cardConfigError({root: "router", show_header: false, max_neighbors: 12, tap_action: {action: "none"}}), undefined);
  assert.equal(cardConfigError({tap_action: {action: "navigate", navigation_path: "#reseau", navigation_replace: true}}), undefined);
  assert.equal(cardConfigError({accent_color: 3}), "accent_color");
  assert.equal(cardConfigError({show_header: "false"}), "show_header");
  assert.equal(cardConfigError({max_neighbors: -2}), "max_neighbors");
  assert.equal(cardConfigError({max_neighbors: 2.5}), "max_neighbors");
  assert.equal(cardConfigError({density: "tight"}), "density");
  assert.equal(cardConfigError({areas: ["kitchen", 4]}), "areas");
  assert.equal(cardConfigError({tap_action: {action: "navigate", navigation_path: 12}}), "tap_action");
  assert.equal(cardConfigError({tap_action: {action: "toggle"}}), "tap_action");
  assert.equal(cardConfigError(["root"]), "type");
});
