// The topology feed of a view (view-feed.ts): which answers still belong to the connection
// followed, how a failed subscription is tried again, and what stopping ends.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";

const warnings = [];
// Warnings as the console prints them: each %s takes the next argument.
const quiet = {debug() {}, info() {}, error() {}, warn: (format, ...args) => warnings.push(String(format).replace(/%s/g, () => String(args.shift())))};
const {ViewFeed} = runInNewContext(bundle + "\n({ViewFeed})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date, console: quiet,
   document: {createElement: () => ({})}});

const revision = (number) => ({revision: number, nodes: [], incidents: []});
const settle = () => new Promise(resolve => setImmediate(resolve));

// A feed whose subscriptions, timers and handlers are recorded instead of reaching Home Assistant.
function harness(view = {}) {
  const calls = {reset: 0, revisions: [], failures: 0, subscriptions: [], timers: [], cleared: []};
  const subscribe = (hass, listener) => new Promise((resolve, reject) => {
    const subscription = {hass, listener, closed: 0, resolve: () => resolve(() => subscription.closed++), reject};
    calls.subscriptions.push(subscription);
  });
  const timers = {
    set(callback, delay) { calls.timers.push({callback, delay}); return calls.timers.length; },
    clear(handle) { if (handle !== undefined) calls.cleared.push(handle); },
  };
  const feed = new ViewFeed({
    reset: () => { calls.reset++; view.reset?.(); },
    revision: (snapshot, previous, delta) => calls.revisions.push({snapshot, previous, delta}),
    failure: () => { calls.failures++; view.failure?.(); },
  }, {subscribe, timers});
  return {feed, calls};
}
const hassOn = (connection) => ({connection});

test("a connection is followed once, and a new one starts from nothing", () => {
  const {feed, calls} = harness();
  const first = hassOn({});
  assert.equal(feed.follow(undefined), false, "nothing to follow without Home Assistant");
  assert.equal(feed.follow({}), false, "nothing to follow without a connection");
  assert.equal(feed.follow(first), true);
  assert.equal(feed.follow({...first}), false, "the same connection is not followed twice");
  calls.subscriptions[0].listener(revision(1));
  assert.equal(feed.snapshot.revision, 1);
  const epoch = feed.epoch;
  assert.equal(feed.follow(hassOn({})), true);
  assert.equal(feed.snapshot, undefined, "a new connection forgets the revision of the previous one");
  assert.notEqual(feed.epoch, epoch, "answers started under the previous connection are told apart");
  assert.equal(calls.reset, 2, "the view forgets what it read at each new connection");
});

test("each revision is handed with the one before it and its delta", () => {
  const {feed, calls} = harness();
  feed.follow(hassOn({}));
  const {listener} = calls.subscriptions[0];
  listener(revision(1));
  const delta = {revision: 2, node_changes: {}, changes: {}};
  listener(revision(2), delta);
  assert.equal(calls.revisions[0].previous, undefined);
  assert.equal(calls.revisions[1].previous.revision, 1);
  assert.equal(calls.revisions[1].delta, delta);
});

test("what arrives for a connection no longer followed is ignored, and its subscription closed", async () => {
  const {feed, calls} = harness();
  feed.follow(hassOn({}));
  const stale = calls.subscriptions[0];
  feed.follow(hassOn({}));
  stale.listener(revision(7));
  assert.equal(calls.revisions.length, 0, "a revision of the previous connection draws nothing");
  stale.resolve();
  await settle();
  assert.equal(stale.closed, 1, "a subscription that opens late is closed at once");
  calls.subscriptions[1].resolve();
  await settle();
  assert.equal(calls.subscriptions[1].closed, 0, "the current subscription stays open");
});

test("a failed subscription is tried again, a little later each time, up to 30 seconds", async () => {
  const {feed, calls} = harness();
  feed.follow(hassOn({}));
  const delays = [];
  for (let attempt = 0; attempt < 7; attempt++) {
    calls.subscriptions.at(-1).reject({code: "unknown_error"});
    await settle();
    assert.equal(feed.failed, true);
    delays.push(calls.timers.at(-1).delay);
    calls.timers.at(-1).callback();
  }
  assert.deepEqual(delays, [1000, 2000, 4000, 8000, 16000, 30000, 30000]);
  assert.equal(calls.failures, 7);
  assert.equal(calls.subscriptions.length, 8, "each retry opens a new subscription on the same connection");
  calls.subscriptions.at(-1).listener(revision(3));
  assert.equal(feed.failed, false, "a revision ends the failure");
  calls.subscriptions.at(-1).reject({code: "unknown_error"});
  await settle();
  assert.equal(calls.timers.at(-1).delay, 1000, "a revision brings the wait back to its first delay");
});

test("an account that may not read the network is not asked again", async () => {
  const {feed, calls} = harness();
  feed.follow(hassOn({}));
  calls.subscriptions[0].reject({code: "unauthorized"});
  await settle();
  assert.equal(feed.failed, true);
  assert.equal(calls.failures, 1);
  assert.equal(calls.timers.length, 0);
});

test("stopping ends the subscription and the retry, and keeps the last revision readable", async () => {
  const {feed, calls} = harness();
  const hass = hassOn({});
  feed.follow(hass);
  calls.subscriptions[0].listener(revision(4));
  calls.subscriptions[0].resolve();
  await settle();
  feed.stop();
  assert.equal(calls.subscriptions[0].closed, 1);
  assert.equal(feed.connection, undefined);
  assert.equal(feed.snapshot.revision, 4);
  assert.equal(feed.follow(hass), true, "the same connection is followed again after a stop");

  calls.subscriptions[1].reject({code: "unknown_error"});
  await settle();
  const retry = calls.timers.at(-1);
  feed.stop();
  assert.ok(calls.cleared.includes(calls.timers.length), "the pending retry is cancelled");
  retry.callback();
  assert.equal(calls.subscriptions.length, 2, "a retry that fires after a stop opens nothing");
  calls.subscriptions[1].listener(revision(9));
  assert.equal(calls.revisions.length, 1, "nothing arrives once stopped");
});

test("a retry subscribes with the newest state Home Assistant gave on the same connection", async () => {
  const {feed, calls} = harness();
  const connection = {};
  feed.follow({connection, version: 1});
  assert.equal(feed.follow({connection, version: 2}), false, "a new state on the same connection opens nothing");
  calls.subscriptions[0].reject({code: "unknown_error"});
  await settle();
  calls.timers.at(-1).callback();
  assert.equal(calls.subscriptions[1].hass.version, 2);
});

test("a view that fails to forget or to say a failure still keeps its feed going", async () => {
  const {feed, calls} = harness({
    reset() { throw new TypeError("broken view"); },
    failure() { throw new RangeError("broken drawing"); },
  });
  warnings.length = 0;
  assert.equal(feed.follow(hassOn({})), true);
  assert.equal(calls.subscriptions.length, 1, "the subscription opens despite the failed reset");
  calls.subscriptions[0].reject({code: "unknown_error"});
  await settle();
  assert.equal(calls.timers.length, 1, "the retry is scheduled despite the failed drawing");
  assert.ok(warnings.some(line => line.includes("handler=reset") && line.includes("error=TypeError")));
  assert.ok(warnings.some(line => line.includes("handler=failure") && line.includes("error=RangeError")));
  assert.ok(!warnings.some(line => line.includes("broken")), "the text of the error is not logged");
});
