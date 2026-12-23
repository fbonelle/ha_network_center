import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle, languages as LANGUAGES } from "./bundle-source.mjs";

const quiet = {info() {}, debug() {}, warn() {}, error() {}, log() {}};
const {commitAttachments, attachmentSeen, attachmentOutcomeLine, showAttachmentOutcome, topologyLocale} = runInNewContext(
  bundle + "\n({commitAttachments,attachmentSeen,attachmentOutcomeLine,showAttachmentOutcome,topologyLocale})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date, console: quiet});

// Values built inside the bundle's context, compared as plain data.
const plain = value => JSON.parse(JSON.stringify(value));

/**
 * A Home Assistant connection that answers placement previews and writes like the backend:
 * `rows` gives each client's preview status, `refuse` the clients whose write is refused.
 */
function fakeHass({rows = {}, refuse = {}, unreachable = false, deny = ""} = {}) {
  const calls = [];
  return {
    calls,
    async callWS(message) {
      calls.push(message);
      if (unreachable) throw {code: "unknown_error"};
      // `deny` refuses every write, whatever it holds, as a reader without the right to write is.
      if (deny && (message.type === "ha_network_center/update_nodes" || message.confirmation)) throw {code: deny};
      if (message.type === "ha_network_center/update_nodes") {
        const code = message.node_ids.map(id => refuse[id]).find(Boolean);
        if (code) throw {code};
        return {updated: message.node_ids.length};
      }
      const names = message.node ? [message.node] : Object.keys(rows);
      if (!message.confirmation) {
        return {rows: names.map((node, index) => ({line: index + 1, node, evidence: "—", status: rows[node] ?? "matched"})),
          confirmation: "token-" + message.target};
      }
      const code = message.selected.map(id => refuse[id]).find(Boolean);
      if (code) throw {code};
      return {applied: message.selected.length};
    },
  };
}

const seen = new Map([["a", {parent_id: "router", link: "wifi"}], ["b", {parent_id: null, link: null}]]);

const told = outcomes => plain(outcomes.map(outcome => [outcome.node, outcome.result, outcome.code ?? null]));
test("what a window saw of a device names its parent, its declared link and its router network", () => {
  assert.deepEqual(plain(attachmentSeen({node_id: "a", parent_id: "ap", link: "wifi"})), {parent_id: "ap", link: "wifi", router_id: null});
  // Moved to another router's network, a device keeps its parent and its link: the router tells the change.
  assert.deepEqual(plain(attachmentSeen({node_id: "b", parent_id: null, link: "unknown", assigned_router_id: "router", network_router_id: "other"})),
    {parent_id: null, link: null, router_id: "router"});
});

const placed = (mode, target, ...nodes) => new Map(nodes.map(node => [node, {kind: "placement", mode, target}]));

test("the devices of a pasted list are placed one by one: saved, already in place, skipped or refused", async () => {
  const hass = fakeHass({rows: {a: "matched", b: "unchanged", c: "invalid", d: "matched"}, refuse: {d: "settings_changed"}});
  const outcomes = await commitAttachments(hass, placed("wired", "switch", "a", "b", "c", "d"), seen);
  assert.deepEqual(plain(outcomes.map(outcome => [outcome.node, outcome.result, outcome.code ?? null])),
    [["a", "saved", null], ["b", "already", null], ["c", "skipped", null], ["d", "refused", "settings_changed"]]);
  const previews = hass.calls.filter(call => !call.confirmation), writes = hass.calls.filter(call => call.confirmation);
  assert.deepEqual(plain(previews.map(call => [call.node, call.mode, call.target])),
    [["a", "wired", "switch"], ["b", "wired", "switch"], ["c", "wired", "switch"], ["d", "wired", "switch"]],
    "each device has a preview of its own, by the link and the destination of its answer");
  assert.deepEqual(plain(writes.map(write => [write.node, write.selected.join(), write.confirmation])),
    [["a", "a", "token-switch"], ["d", "d", "token-switch"]], "a device the preview no longer offers is not written");
  assert.deepEqual(plain(writes[0].previous), {a: {parent_id: "router", link: "wifi"}},
    "the write carries the attachment the window showed");
});

test("a router's network alone and an access point are placements like the others", async () => {
  const hass = fakeHass();
  const answers = new Map([["a", {kind: "placement", mode: "network", target: "router"}], ["b", {kind: "placement", mode: "wifi", target: "ap"}]]);
  assert.deepEqual(told(await commitAttachments(hass, answers, seen)), [["a", "saved", null], ["b", "saved", null]]);
  assert.deepEqual(plain(hass.calls.filter(call => call.confirmation).map(call => [call.node, call.mode, call.target])),
    [["a", "network", "router"], ["b", "wifi", "ap"]]);
});

test("a preview that cannot be read refuses its device, and ends the save when no device could be read", async () => {
  const hass = fakeHass({unreachable: true});
  const outcomes = await commitAttachments(hass, placed("wifi", "ap", "a", "b"), seen);
  assert.deepEqual(plain(outcomes.map(outcome => [outcome.result, outcome.code])), [["refused", "unknown_error"], ["refused", "unknown_error"]]);
  assert.equal(hass.calls.length, 1, "the second device is not asked: the whole request is refused");
});

test("a Wi-Fi answer of the placement window carries the attachment seen at opening", async () => {
  const hass = fakeHass({refuse: {b: "settings_changed"}});
  const answers = new Map([["a", {kind: "access_point", target: "ap"}], ["b", {kind: "link_wifi"}]]);
  const outcomes = await commitAttachments(hass, answers, seen);
  assert.deepEqual(plain(outcomes.map(outcome => [outcome.node, outcome.result])), [["a", "saved"], ["b", "refused"]]);
  const placement = hass.calls.find(call => call.type === "ha_network_center/place_clients" && call.confirmation);
  assert.deepEqual(plain(placement.previous), {a: {parent_id: "router", link: "wifi"}});
});

const wifi = (...nodes) => new Map(nodes.map(node => [node, {kind: "link_wifi"}]));

test("a denial of the whole request is one write, whatever the number of devices", async () => {
  // The guided window: the same answer for three devices, refused because the reader may not write.
  const hass = fakeHass({deny: "unauthorized"});
  const outcomes = await commitAttachments(hass, wifi("a", "b", "c"), seen);
  assert.deepEqual(told(outcomes), [["a", "refused", "unauthorized"], ["b", "refused", "unauthorized"], ["c", "refused", "unauthorized"]]);
  assert.deepEqual(plain(hass.calls.map(call => call.node_ids)), [["a", "b", "c"]], "nothing is sent again device by device");
});

test("a denial ends the save: the answers not yet sent are not sent", async () => {
  const hass = fakeHass({deny: "unauthorized"});
  const answers = new Map([["a", {kind: "access_point", target: "ap"}], ["b", {kind: "link_wifi"}], ["c", {kind: "link_unknown"}],
    ["d", {kind: "access_point", target: "ap"}]]);
  const outcomes = await commitAttachments(hass, answers, seen);
  assert.deepEqual(told(outcomes).map(([node, result, code]) => [node, code]),
    [["a", "unauthorized"], ["b", "unauthorized"], ["c", "unauthorized"], ["d", "unauthorized"]]);
  assert.equal(hass.calls.length, 2, "the preview and the write of the first answer, then nothing");
});

test("a request that got no answer is not replayed device by device either", async () => {
  for (const code of ["timeout", "not_loaded", "unknown_error", undefined]) {
    const hass = fakeHass({deny: code ?? "a code the panel does not know"});
    const outcomes = await commitAttachments(hass, wifi("a", "b"), seen);
    assert.deepEqual(told(outcomes), [["a", "refused", code ?? "failed"], ["b", "refused", code ?? "failed"]]);
    assert.equal(hass.calls.length, 1, String(code));
  }
});

test("a refusal because of one device still lets the others through", async () => {
  for (const code of ["settings_changed", "in_use", "invalid_topology", "not_found", "invalid_format"]) {
    const hass = fakeHass({refuse: {b: code}});
    const outcomes = await commitAttachments(hass, wifi("a", "b", "c"), seen);
    assert.deepEqual(told(outcomes), [["a", "saved", null], ["b", "refused", code], ["c", "saved", null]], code);
    assert.deepEqual(plain(hass.calls.map(call => call.node_ids)), [["a", "b", "c"], ["a"], ["b"], ["c"]], code);
  }
});

test("a denial met while the devices are tried one by one stops there", async () => {
  // The group is refused for one device, then the reader loses the right to write.
  const calls = [];
  const hass = {calls, async callWS(message) {
    calls.push(message.node_ids);
    throw {code: calls.length === 1 ? "settings_changed" : "unauthorized"};
  }};
  const outcomes = await commitAttachments(hass, wifi("a", "b", "c"), seen);
  assert.deepEqual(told(outcomes), [["a", "refused", "unauthorized"], ["b", "refused", "unauthorized"], ["c", "refused", "unauthorized"]]);
  assert.deepEqual(plain(calls), [["a", "b", "c"], ["a"]]);
});

test("a pasted list refused as a whole is one preview and one write", async () => {
  const hass = fakeHass({deny: "unauthorized"});
  const outcomes = await commitAttachments(hass, placed("wifi", "ap", "a", "b", "c"), seen);
  assert.deepEqual(told(outcomes), [["a", "refused", "unauthorized"], ["b", "refused", "unauthorized"], ["c", "refused", "unauthorized"]]);
  assert.deepEqual(plain(hass.calls.map(call => [call.node, !!call.confirmation])), [["a", false], ["a", true]],
    "the devices that follow are neither previewed nor written");
});

test("a pasted list refused for one device still places the others", async () => {
  const hass = fakeHass({refuse: {b: "settings_changed"}});
  const outcomes = await commitAttachments(hass, placed("wifi", "ap", "a", "b", "c"), seen);
  assert.deepEqual(told(outcomes), [["a", "saved", null], ["b", "refused", "settings_changed"], ["c", "saved", null]]);
});

test("an answer the device already holds is told in place and not written again", async () => {
  // A write whose reply was lost was applied all the same: the panel now shows the device that way.
  const lost = {async callWS() { throw new Error("connection lost"); }};
  assert.deepEqual(told(await commitAttachments(lost, wifi("a", "b"), seen)), [["a", "refused", "failed"], ["b", "refused", "failed"]]);
  const hass = fakeHass();
  const latest = () => [{node_id: "a", name: "A", link: "wifi", parent_id: "router"}, {node_id: "b", name: "B", parent_id: null},
    {node_id: "c", name: "C", parent_id: "switch", link: "wired"}, {node_id: "d", name: "D", link_unknown: true},
    {node_id: "e", name: "E", access_point_unknown: true}, {node_id: "f", name: "F", parent_id: "switch", link: "wifi"}];
  const answers = new Map([["a", {kind: "link_wifi"}], ["b", {kind: "link_wifi"}], ["c", {kind: "host", target: "switch"}],
    ["d", {kind: "link_unknown"}], ["e", {kind: "access_point_unknown"}], ["f", {kind: "host", target: "switch"}]]);
  const outcomes = await commitAttachments(hass, answers, seen, latest);
  assert.deepEqual(told(outcomes).sort(), [["a", "already", null], ["b", "saved", null], ["c", "already", null], ["d", "already", null],
    ["e", "already", null], ["f", "saved", null]]);
  assert.deepEqual(plain(hass.calls.map(call => call.node_ids)), [["b"], ["f"]], "only what is still to do is written");
});

/** A dialog shell that keeps what it was asked to show. */
function fakeShell() {
  return {
    shown: null,
    clearBanner() { this.shown = null; },
    showResult(text) { this.shown = {result: text}; },
    showBanner(tone, title, text) { this.shown = {tone, title, text}; },
  };
}

test("the banner tells a complete success, a partial one and a total refusal in every language", () => {
  const saved = [{node: "a", result: "saved"}, {node: "b", result: "already"}];
  const refused = [{node: "c", result: "refused", code: "failed"}, {node: "d", result: "skipped"}];
  const changed = [{node: "c", result: "refused", code: "settings_changed"}, {node: "d", result: "skipped"}];
  for (const language of LANGUAGES) {
    const locale = topologyLocale(language);
    const words = locale.messages.attachment_outcome;
    const shell = fakeShell();
    assert.equal(showAttachmentOutcome(shell, saved, locale, "OK"), true);
    assert.deepEqual(shell.shown, {result: "OK"}, language);
    assert.equal(showAttachmentOutcome(shell, [...saved, refused[0]], locale, "OK"), false);
    assert.equal(shell.shown.title, words.partial_title, language);
    assert.notEqual(shell.shown.title, locale.messages.record.conflict_title, language + ": a partial save is not a total refusal");
    assert.match(shell.shown.text, /2/, language);
    assert.match(shell.shown.text, /1/, language);
    assert.doesNotMatch(shell.shown.text, /\{/, language + ": every placeholder is filled");
    assert.equal(showAttachmentOutcome(shell, changed, locale, "OK"), false);
    assert.deepEqual(shell.shown, {tone: "warning", title: locale.messages.record.conflict_title, text: words.none_text}, language);
    assert.equal(showAttachmentOutcome(shell, refused, locale, "OK"), false);
    assert.deepEqual(shell.shown, {tone: "warning", title: locale.messages.record.conflict_title, text: words.unanswered_text}, language);
    for (const code of ["unauthorized", "not_allowed"]) {
      showAttachmentOutcome(shell, [{node: "c", result: "refused", code}], locale, "OK");
      assert.deepEqual(shell.shown, {tone: "warning", title: locale.messages.record.conflict_title, text: words.denied_text}, language);
    }
  }
  const french = fakeShell();
  showAttachmentOutcome(french, [{node: "a", result: "saved"}, ...refused], topologyLocale("fr"), "OK");
  assert.equal(french.shown.text, "1 enregistré, 2 non enregistrés. Les appareils non enregistrés restent sélectionnés.");
});

test("a retry that fails says so, and counts what the window already saved", () => {
  const retry = [{node: "c", result: "refused", code: "settings_changed"}];
  for (const language of LANGUAGES) {
    const locale = topologyLocale(language);
    const words = locale.messages.attachment_outcome;
    const shell = fakeShell();
    showAttachmentOutcome(shell, retry, locale, "OK", 2);
    assert.equal(shell.shown.title, words.attempt_failed_title, language);
    assert.notEqual(shell.shown.title, locale.messages.record.conflict_title, language + ": two devices are saved, so something was");
    // Hungarian says the whole before the part.
    assert.match(shell.shown.text, /2\D+3|3\D+2/, language + ": two of the three answers of the window");
    assert.ok(shell.shown.text.endsWith(words.none_text), language);
    assert.doesNotMatch(shell.shown.text, /\{/, language);
    showAttachmentOutcome(shell, [{node: "c", result: "refused", code: "unauthorized"}], locale, "OK", 1);
    assert.ok(shell.shown.text.endsWith(words.denied_text), language);
    // A retry that saves some of what was left counts the whole window, and the last one is a plain success.
    showAttachmentOutcome(shell, [{node: "c", result: "saved"}, {node: "d", result: "refused", code: "in_use"}], locale, "OK", 2);
    assert.equal(shell.shown.title, words.partial_title, language);
    assert.match(shell.shown.text, /3/, language + ": the two saved earlier and the one saved now");
    assert.equal(showAttachmentOutcome(shell, [{node: "d", result: "saved"}], locale, "OK", 3), true);
    assert.deepEqual(shell.shown, {result: "OK"}, language);
  }
  const french = fakeShell();
  showAttachmentOutcome(french, retry, topologyLocale("fr"), "OK", 2);
  assert.deepEqual(french.shown, {tone: "warning", title: "Cette tentative a échoué",
    text: "2 sur 3 déjà enregistrés. Chaque appareil dit pourquoi ; les appareils non enregistrés restent sélectionnés."});
  showAttachmentOutcome(french, [...retry, {node: "d", result: "skipped"}], topologyLocale("fr"), "OK", 1);
  assert.match(french.shown.text, /^1 sur 3 déjà enregistré\. /);
});

test("each outcome has its own line, and only a pending one calls for attention", () => {
  const words = topologyLocale("fr").messages.attachment_outcome;
  const line = outcome => attachmentOutcomeLine(outcome, words);
  assert.deepEqual(plain(line({node: "a", result: "saved"})), {text: "Enregistré.", warning: false});
  assert.deepEqual(plain(line({node: "a", result: "already"})), {text: "Déjà rattaché ici.", warning: false});
  assert.equal(line({node: "a", result: "skipped"}).warning, true);
  assert.equal(line({node: "a", result: "refused", code: "revision_conflict"}).text, words.row_changed);
  assert.equal(line({node: "a", result: "refused", code: "settings_changed"}).text, words.row_changed);
  assert.equal(line({node: "a", result: "refused", code: "unknown_error"}).text, words.row_failed);
  assert.equal(line({node: "a", result: "refused", code: "unauthorized"}).text, words.row_denied);
  for (const language of LANGUAGES) {
    const each = topologyLocale(language).messages.attachment_outcome;
    assert.notEqual(each.row_denied, each.row_failed, language + ": trying again would not help a reader who may not write");
  }
});
