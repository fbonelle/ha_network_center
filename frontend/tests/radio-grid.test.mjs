// The grid of the radio window: what it reads, what it sends, and what it refuses to send.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle, languages } from "./bundle-source.mjs";

const {radioGrid, radioPayload, radioProblem, radioRowLacks, radioRowUse, topologyLocale} = runInNewContext(
  bundle + "\n({radioGrid,radioPayload,radioProblem,radioRowLacks,radioRowUse,topologyLocale})", {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date, TextEncoder});
const plain = value => JSON.parse(JSON.stringify(value ?? null));
const columns = [{id: 0, band: 2.4, rate: ""}, {id: 1, band: 5, rate: ""}];
const row = (ssid, cells = {}) => ({ssid, proposed: false,
  cells: new Map(Object.entries(cells).map(([id, bssid]) => [Number(id), {bssid, proposed: false}]))});
const problem = rows => { const found = radioProblem(columns, rows); return found && [found.kind, rows.indexOf(found.row), found.column?.id]; };

test("a name on no radio is found wherever it stands, and is in nothing that is sent", () => {
  const rows = [row("Demo", {0: "", 1: ""}), row("Demo-Lab")];
  assert.deepEqual(problem(rows), ["no_radio", 1, undefined]);
  assert.ok(!JSON.stringify(radioPayload(columns, rows)).includes("Demo-Lab"), "the payload alone would drop it without a word");
  rows[1].cells.set(1, {bssid: "", proposed: false});
  assert.equal(problem(rows), undefined, "one radio is enough");
  const sent = plain(radioPayload(columns, rows));
  assert.deepEqual(sent[1].networks, [{ssid: "Demo"}, {ssid: "Demo-Lab"}]);
  const again = radioGrid(sent);
  assert.deepEqual(plain(radioPayload(again.columns, again.rows)), sent, "what is saved reads back as the same grid");
});

test("a declared network whose last radio is unticked is asked about, and a removed one is not", () => {
  const {columns: read, rows} = radioGrid([{band_ghz: 5, networks: [{ssid: "Demo", bssid: "02:00:00:00:00:51", purpose: "main"}, {ssid: "Demo-Guests"}]}]);
  assert.equal(radioProblem(read, rows), undefined);
  rows[1].cells.clear();
  assert.equal(radioProblem(read, rows).kind, "no_radio");
  rows.splice(1, 1);
  assert.equal(radioProblem(read, rows), undefined);
  assert.deepEqual(plain(radioPayload(read, rows)), [{band_ghz: 5, networks: [{ssid: "Demo", bssid: "02:00:00:00:00:51", purpose: "main"}]}]);
});

test("a blank row holds nothing, and a BSSID without a name is a declaration of its own", () => {
  assert.equal(radioRowLacks(row("")), undefined);
  assert.equal(problem([row("")]), undefined);
  const alone = [row("", {0: "02:00:00:00:00:24"})];
  assert.equal(problem(alone), undefined);
  assert.deepEqual(plain(radioPayload(columns, alone)[0].networks), [{bssid: "02:00:00:00:00:24"}]);
  // A ticked radio that would leave without a word.
  assert.deepEqual(problem([row("", {0: ""})]), ["unnamed", 0, undefined]);
  assert.deepEqual(problem([row("", {0: "02:00:00:00:00:24", 1: ""})]), ["unnamed", 0, undefined]);
  assert.equal(problem([row(" ", {0: ""})]), undefined, "a space is a name");
});

test("what a radio said of a use goes back as it was, each radio with its own", () => {
  // The window no longer asks for the use of a network: until it is said for all its access points, no radio may lose or change its word.
  const radios = [{band_ghz: 2.4, networks: [{ssid: "Demo", purpose: "main"}, {ssid: "Demo-IoT", purpose: "iot"}]}, {band_ghz: 5, networks: [{ssid: "Demo"}, {ssid: "Demo-IoT", purpose: "iot"}]}];
  const {columns: read, rows} = radioGrid(radios);
  assert.deepEqual(plain(radioPayload(read, rows)), radios);
  assert.deepEqual([radioRowUse(rows[0]), radioRowUse(rows[1])], [undefined, "iot"], "one more radio takes the use all the others say, and none when they differ");
});

test("each other problem names its place", () => {
  assert.deepEqual(problem([row("Demo", {0: ""}), row("é".repeat(17), {0: ""})]), ["name_long", 1, undefined]);
  assert.deepEqual(problem([row("Demo", {0: ""}), row("Demo", {1: ""})]), ["name_twice", 1, undefined]);
  assert.deepEqual(problem([row("Demo", {0: "", 1: "03:00:00:00:00:51"})]), ["bssid", 0, 1]);
  assert.deepEqual(problem([row("Demo", {0: "02-00-00-00-00-51", 1: "02:00:00:00:00:51"})]), ["bssid_twice", 0, 1]);
  const found = radioProblem([{id: 4, band: 5, rate: "fast"}], []);
  assert.deepEqual([found.kind, found.column.id], ["rate", 4]);
});

test("every problem is worded in every language, with the name of the network where it is one's own", () => {
  for (const language of languages) {
    const problems = topologyLocale(language).messages.radios.problems;
    assert.deepEqual(Object.keys(problems).sort(), ["bssid", "bssid_twice", "name_long", "name_twice", "no_radio", "rate", "unnamed"], language);
    assert.ok(problems.no_radio.includes("{network}"), language);
  }
});
