// The selection of a view (view-selection.ts): which record is open, whether an answer still
// belongs to it, and how a selection made elsewhere is taken.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";

const {ViewSelection} = runInNewContext(bundle + "\n({ViewSelection})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date, document: {createElement: () => ({})}});

test("an answer belongs to the record it was read for, until another opens or it closes", () => {
  const selection = new ViewSelection();
  assert.equal(selection.id, undefined);
  const first = selection.choose("a");
  assert.equal(selection.id, "a");
  assert.ok(selection.isCurrent(first));
  assert.ok(selection.isCurrent(first, "a"));
  assert.ok(!selection.isCurrent(first, "b"), "an answer for another equipment is not this record's");
  const second = selection.choose("b");
  assert.ok(!selection.isCurrent(first), "a record opened since makes the earlier answer stale");
  assert.ok(selection.isCurrent(second, "b"));
  selection.clear();
  assert.equal(selection.id, undefined);
  assert.ok(!selection.isCurrent(second), "a closed record keeps no answer");
  assert.ok(!selection.isCurrent(selection.choose("b") - 1), "opening the same equipment again starts a new record");
});

test("a selection from another view is opened, waits for the first revision, or is ignored", () => {
  const selection = new ViewSelection();
  assert.equal(selection.adopt(undefined, true), "none");
  assert.equal(selection.adopt("a", false), "waiting", "before the first revision the selection waits");
  assert.equal(selection.id, undefined, "waiting opens nothing");
  assert.equal(selection.takePending(), "a");
  assert.equal(selection.takePending(), undefined, "a waiting selection is handed once");
  assert.equal(selection.adopt("a", true), "select");
  selection.choose("a");
  assert.equal(selection.adopt("a", true), "none", "the equipment already open asks nothing");
});

test("a selection carried to another view opens no record here", () => {
  const selection = new ViewSelection();
  const ticket = selection.choose("a");
  selection.carry("b");
  assert.equal(selection.id, "b", "the tab reads the equipment to carry");
  assert.equal(selection.ticket, ticket, "carrying is not opening a record");
  assert.ok(!selection.isCurrent(ticket, "a"), "an answer for the former equipment is no longer shown");
});

test("a browser that knows no popover still leaves the whole screen", () => {
  // An iPhone before iOS 17: no showPopover, and the selector itself is a syntax error.
  const listeners = new Map(), attributes = new Map();
  const host = {isConnected: true, addEventListener() {}, setAttribute: (name, value) => attributes.set(name, value),
    removeAttribute: name => attributes.delete(name), toggleAttribute: (name, on) => on ? attributes.set(name, "") : attributes.delete(name),
    matches(selector) { if (selector === ":popover-open") throw new SyntaxError("unknown pseudo-class"); return false; }};
  const window = {addEventListener: (type, listener) => listeners.set(type, listener), removeEventListener: type => listeners.delete(type)};
  const {FullView} = runInNewContext(bundle + "\n({FullView})",
    {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date, window, document: {createElement: () => ({}), fullscreenEnabled: false},
      console: {debug() {}}});
  let changes = 0;
  const view = new FullView(host, () => { changes++; });
  return view.toggle().then(() => {
    assert.ok(view.shown, "the element covers the page where the browser gives no full screen");
    assert.equal(attributes.get("popover"), "manual");
    view.leave();
    assert.ok(!view.shown, "leaving does not fail on the selector the browser does not know");
    assert.ok(!attributes.has("popover") && !attributes.has("data-covering"));
    assert.ok(!listeners.has("keydown"), "Escape is given back to the page");
    assert.equal(changes, 2);
  });
});
