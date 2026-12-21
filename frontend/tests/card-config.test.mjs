import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";
const {cardConfigError, tapFields, tapActionOf} = runInNewContext(bundle + "\n({cardConfigError,tapFields,tapActionOf})",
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

test("a choice is one of its values and a navigation needs a destination, on every card (#45)", () => {
  assert.equal(cardConfigError({status: "offline", severity: "critical", labels: "ip"}), undefined);
  assert.equal(cardConfigError({status: "", severity: ""}), undefined, "an empty filter filters nothing");
  assert.equal(cardConfigError({status: "broken"}), "status");
  assert.equal(cardConfigError({severity: "major"}), "severity");
  assert.equal(cardConfigError({labels: "mac"}), "labels");
  assert.equal(cardConfigError({labels: ""}), "labels", "the labels of a drawing are a choice, not a filter");
  assert.equal(cardConfigError({tap_action: {action: "navigate", navigation_path: "   "}}), "tap_action");
  assert.equal(cardConfigError({tap_action: {action: "navigate", navigation_path: ""}}), "tap_action");
  assert.equal(cardConfigError({tap_action: {action: "navigate"}}), "tap_action");
  // A key the cards do not know is neither checked nor refused: card-mod and the layouts keep theirs.
  assert.equal(cardConfigError({card_mod: {style: "ha-card {}"}, grid_options: {rows: 4}, view_layout: {position: "main"}}), undefined);
});

test("the editor's three tap choices make the stored tap action, a stored none kept as the details (#47)", () => {
  const plain = value => JSON.parse(JSON.stringify(value ?? null));
  assert.deepEqual(plain(tapFields(undefined)), {tap_action: "details"});
  assert.deepEqual(plain(tapFields({action: "none"})), {tap_action: "details"});
  assert.deepEqual(plain(tapFields({action: "more-info"})), {tap_action: "more-info"});
  assert.deepEqual(plain(tapFields({action: "navigate", navigation_path: "#reseau"})),
    {tap_action: "navigate", navigation_path: "#reseau", navigation_replace: false});
  assert.deepEqual(plain(tapActionOf({tap_action: "details"}, {action: "none"})), {action: "none"}, "a stored none is not rewritten");
  assert.equal(tapActionOf({tap_action: "details"}, undefined), undefined, "an absent action stays absent");
  assert.deepEqual(plain(tapActionOf({tap_action: "details"}, {action: "more-info"})), {action: "details"});
  assert.deepEqual(plain(tapActionOf({tap_action: "more-info"}, undefined)), {action: "more-info"});
  assert.deepEqual(plain(tapActionOf({tap_action: "navigate", navigation_path: "/lovelace/0", navigation_replace: false}, undefined)),
    {action: "navigate", navigation_path: "/lovelace/0"});
  assert.deepEqual(plain(tapActionOf({tap_action: "navigate", navigation_path: "#reseau", navigation_replace: true}, undefined)),
    {action: "navigate", navigation_path: "#reseau", navigation_replace: true});
});
