import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";
const context = {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date, URL};
const {cardConfigError, cardConfigMessage, navigationTarget, tapFields, tapActionOf, topologyLocale} = runInNewContext(
  bundle + "\n({cardConfigError,cardConfigMessage,navigationTarget,tapFields,tapActionOf,topologyLocale})", context);
// The same bundle on a dashboard page: the address of the page decides what stays inside Home Assistant.
const onPage = href => runInNewContext(bundle + "\n({cardConfigError,navigationTarget})", {...context, location: new URL(href)});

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

test("the household summary's entities are checked like any option (#45)", () => {
  assert.equal(cardConfigError({root: "router", lan_entity: "sensor.lan", wan_entity: "sensor.wan"}), undefined);
  assert.equal(cardConfigError({root: 42}), "root");
  assert.equal(cardConfigError({lan_entity: false}), "lan_entity");
  assert.equal(cardConfigError({wan_entity: ["test"]}), "wan_entity");
  assert.equal(cardConfigError({lan_entity: null, card_mod: {style: ""}}), undefined, "an option left empty and a third-party key");
});

test("a navigation stays inside Home Assistant (#97)", () => {
  const navigate = path => ({tap_action: {action: "navigate", navigation_path: path}});
  for (const page of ["http://homeassistant.local:8123/lovelace/0?edit=1", "https://ha.example.org/dashboard-home/network"]) {
    const card = onPage(page);
    const here = new URL(page);
    for (const inside of ["/lovelace/0", "/dashboard-home/network?kiosk", "/lovelace/0#popup", "?edit=1", "lovelace/1", here.origin + "/config"]) {
      assert.equal(card.cardConfigError(navigate(inside)), undefined, inside);
      assert.equal(card.navigationTarget(" " + inside + " "), inside, "the path goes to the History API as it was written");
    }
    assert.equal(card.navigationTarget("#reseau"), here.pathname + here.search + "#reseau", "a hash alone keeps the dashboard in view");
    for (const outside of ["https://example.invalid/page", "http://example.invalid", "//example.invalid/page", "/\\example.invalid",
      "javascript:alert(1)", "mailto:someone@example.invalid", "data:text/html,page", "http://", "https://exa mple.invalid/"]) {
      assert.equal(card.cardConfigError(navigate(outside)), "navigation_path", outside);
      assert.equal(card.navigationTarget(outside), undefined, outside);
    }
  }
  // The option named is the path, in a sentence of its own, in every language.
  for (const language of ["en", "fr", "es", "it", "de", "ca", "nl"]) {
    const messages = topologyLocale(language).messages;
    assert.match(cardConfigMessage(messages, "navigation_path"), /navigation_path.*Home Assistant.*\/lovelace\/0.*#/, language);
    assert.equal(cardConfigMessage(messages, "root"), messages.card_config_invalid.replace("{option}", "root"), language);
    assert.match(messages.card_editor.navigation_outside, /Home Assistant.*\/lovelace\/0/, language);
  }
  // A blank path is still the tap action's own fault: there is no page to judge.
  assert.equal(cardConfigError(navigate("  ")), "tap_action");
});

test("doing nothing is a tap choice of its own, stored apart from the former none (#47)", () => {
  const plain = value => JSON.parse(JSON.stringify(value ?? null));
  assert.equal(cardConfigError({tap_action: {action: "nothing"}}), undefined);
  assert.deepEqual(plain(tapFields({action: "nothing"})), {tap_action: "nothing"});
  assert.deepEqual(plain(tapActionOf({tap_action: "nothing"}, {action: "none"})), {action: "nothing"});
  assert.deepEqual(plain(tapActionOf({tap_action: "details"}, {action: "nothing"})), {action: "details"},
    "the details chosen back are written: nothing does not mean the details");
  // The four choices survive a round trip through the editor's fields.
  for (const action of [{action: "details"}, {action: "more-info"}, {action: "nothing"},
    {action: "navigate", navigation_path: "/lovelace/0", navigation_replace: true}]) {
    assert.deepEqual(plain(tapActionOf(tapFields(action), action)), action);
  }
  for (const language of ["en", "fr", "es", "it", "de", "ca", "nl"]) {
    const words = topologyLocale(language).messages.card_interactions;
    assert.ok(words.tap_nothing && new Set([words.tap_details, words.tap_more_info, words.tap_navigate, words.tap_nothing]).size === 4, language);
  }
});

test("the editor's tap choices make the stored tap action, a stored none kept as the details (#47)", () => {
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
