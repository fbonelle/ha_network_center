import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";

const quiet = {info() {}, debug() {}, warn() {}, error() {}, log() {}};
const {commitPlacement, commitAttachments, attachmentOutcomeLine, showAttachmentOutcome, topologyLocale} = runInNewContext(
  bundle + "\n({commitPlacement,commitAttachments,attachmentOutcomeLine,showAttachmentOutcome,topologyLocale})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date, console: quiet});

const LANGUAGES = ["en", "fr", "es", "it", "de", "ca", "nl"];
// Values built inside the bundle's context, compared as plain data.
const plain = value => JSON.parse(JSON.stringify(value));

/**
 * A Home Assistant connection that answers placement previews and writes like the backend:
 * `rows` gives each client's preview status, `refuse` the clients whose write is refused.
 */
function fakeHass({rows = {}, refuse = {}, unreachable = false} = {}) {
  const calls = [];
  return {
    calls,
    async callWS(message) {
      calls.push(message);
      if (unreachable) throw {code: "unknown_error"};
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

test("a pasted placement tells each row: saved, already in place, skipped or refused", async () => {
  const hass = fakeHass({rows: {a: "matched", b: "unchanged", c: "invalid", d: "matched"}, refuse: {d: "settings_changed"}});
  const outcomes = await commitPlacement(hass, {mode: "wifi", text: "a\nb\nc\nd"}, "ap", ["a", "b", "c", "d"], seen);
  assert.deepEqual(plain(outcomes.map(outcome => [outcome.node, outcome.result, outcome.code ?? null]).sort()),
    [["a", "saved", null], ["b", "already", null], ["c", "skipped", null], ["d", "refused", "settings_changed"]]);
  const writes = hass.calls.filter(call => call.confirmation);
  // The group was refused whole for one client: each client was then tried alone, with a preview of its own.
  assert.deepEqual(writes.map(write => write.selected.join()), ["a,d", "a", "d"]);
  assert.deepEqual(plain(writes[0].previous), {a: {parent_id: "router", link: "wifi"}},
    "the write carries the attachment the window showed, for the clients it saw");
  assert.equal(writes[1].node, "a", "a client tried alone is placed by itself, not through the pasted list");
});

test("a batch entirely skipped writes nothing", async () => {
  const hass = fakeHass({rows: {a: "invalid", b: "unchanged"}});
  const outcomes = await commitPlacement(hass, {mode: "wifi", text: "a\nb"}, "ap", ["a", "b"], seen);
  assert.deepEqual(plain(outcomes.map(outcome => outcome.result)), ["skipped", "already"]);
  assert.equal(hass.calls.filter(call => call.confirmation).length, 0);
});

test("a preview that cannot be read refuses every row of its destination", async () => {
  const outcomes = await commitPlacement(fakeHass({unreachable: true}), {mode: "wifi", text: "a"}, "ap", ["a", "b"], seen);
  assert.deepEqual(plain(outcomes.map(outcome => [outcome.result, outcome.code])), [["refused", "unknown_error"], ["refused", "unknown_error"]]);
});

test("a Wi-Fi answer of the placement window carries the attachment seen at opening", async () => {
  const hass = fakeHass({refuse: {b: "settings_changed"}});
  const answers = new Map([["a", {kind: "access_point", target: "ap"}], ["b", {kind: "link_wifi"}]]);
  const outcomes = await commitAttachments(hass, answers, seen);
  assert.deepEqual(plain(outcomes.map(outcome => [outcome.node, outcome.result])), [["a", "saved"], ["b", "refused"]]);
  const placement = hass.calls.find(call => call.type === "ha_network_center/place_clients" && call.confirmation);
  assert.deepEqual(plain(placement.previous), {a: {parent_id: "router", link: "wifi"}});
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
    assert.equal(showAttachmentOutcome(shell, refused, locale, "OK"), false);
    assert.deepEqual(shell.shown, {tone: "warning", title: locale.messages.record.conflict_title, text: words.none_text}, language);
  }
  const french = fakeShell();
  showAttachmentOutcome(french, [{node: "a", result: "saved"}, ...refused], topologyLocale("fr"), "OK");
  assert.equal(french.shown.text, "1 enregistré, 2 non enregistrés. Les appareils non enregistrés restent sélectionnés.");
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
});
