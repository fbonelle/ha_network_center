// What waits for somebody on the overview (waiting-work.ts): the problems of To do that nothing else tells, and the devices to sort, those seen last first.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle, languages } from "./bundle-source.mjs";

const console = {debug() {}, info() {}, warn() {}};
const {inventoryEntries, NetworkInventory, sortingLines, sortingLineText, toldElsewhere, topologyLocale, topologyMessagesEn, waitingFindings, WaitingWork} = runInNewContext(
  bundle + "\n({inventoryEntries,NetworkInventory,sortingLines,sortingLineText,toldElsewhere,topologyLocale,topologyMessagesEn,waitingFindings,WaitingWork})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date, console, setTimeout, clearTimeout, window: {setTimeout: () => 1, clearTimeout() {}}});
const m = topologyMessagesEn;

const device = (key, values = {}) => ({key, name: key, node: null, policy: "review", macs: ["00:00:5e:00:53:01"], ips: [], sources: [], trackers: [], reports: [], ...values});
const fresh = (key, values) => { const item = device(key, values); return {item, shown: item, question: "?", fresh: true}; };
const keys = lines => [...lines].map(line => [...line.entries].map(entry => entry.shown.key));

test("the devices to sort come with the one seen last first, and those nothing dates last, in their order", () => {
  assert.deepEqual(keys(sortingLines([fresh("undated"), fresh("old", {located_at: 10}), fresh("new", {located_at: 30}), fresh("blank")])), [["new"], ["old"], ["undated"], ["blank"]]);
  // One of the reports of a device can be the one that saw it.
  assert.equal(sortingLines([fresh("tv", {located_at: 5, reports: [{located_at: 40}]})])[0].seenAt, 40);
  assert.deepEqual(keys(sortingLines([])), []);
});

test("the made-up addresses of one name hold in one line, the one seen last in front, and nothing else does", () => {
  const made = (key, at, name = "Phone") => fresh(key, {name, macs: ["02:00:00:00:00:0" + at], located_at: at});
  assert.deepEqual(keys(sortingLines([made("a", 1), fresh("tv", {located_at: 5}), made("b", 9, "phone "), made("c", 3)])), [["b", "c", "a"], ["tv"]]);
  // Two devices of one name whose addresses their makers gave are two devices.
  assert.deepEqual(keys(sortingLines([fresh("x", {name: "Plug"}), fresh("y", {name: "Plug"})])), [["x"], ["y"]]);
  // A question about a report keeps its own line: it is answered alone.
  const report = {key: "r", name: "Phone", macs: ["02:00:00:00:00:0a"]}, nas = {key: "nas", name: "NAS", node: "nas", reports: [report]};
  assert.deepEqual(keys(sortingLines([...inventoryEntries([nas], [nas], m), made("a", 1)])), [["a"], ["r"]]);
});

test("a line says what is asked, when the device was seen and its address", () => {
  const text = (line, zone = "UTC") => sortingLineText(m, "en", line, zone);
  const noon = new Date();
  noon.setUTCHours(12, 5, 0, 0);
  assert.equal(text({entries: [fresh("tv", {ips: ["192.0.2.10"]})], seenAt: noon.getTime() / 1000}).replace(/\s/g, " "), "New device · seen today at 12:05 PM · 192.0.2.10");
  assert.equal(text({entries: [fresh("tv", {ips: ["192.0.2.10"]})], seenAt: 0}), "New device · 192.0.2.10", "nothing dates it: no time is made up");
  const item = device("lan");
  assert.equal(text({entries: [{item, shown: {...item, ips: ["192.0.2.11"]}, question: "The same device as “NAS”?"}], seenAt: 0}), "The same device as “NAS”? · 192.0.2.11");
  assert.equal(text({entries: [fresh("a"), fresh("b")], seenAt: 0}), "2 private addresses", "several addresses are no address to give");
});

test("what another group tells is not said again, and what only To do says stays", () => {
  const finding = (key, tone) => ({key, tone});
  const all = [finding("place", "info"), finding("stale", "critical"), finding("sources", "warning"), finding("agents", "warning"), finding("unreached", "critical")];
  const left = (snapshot, failing) => [...waitingFindings(all, toldElsewhere(m, snapshot, failing))].map(item => item.key);
  // The equipment that does not answer for days is among that which does not answer.
  assert.deepEqual(left({}, []), ["unreached", "sources", "agents", "place"], "the most serious first");
  assert.deepEqual(left({}, ["demo_router"]), ["unreached", "agents", "place"]);
  assert.deepEqual(left({access_point_detail_missing: [{router_id: "box"}]}, ["demo_router"]), ["unreached", "sources", "agents", "place"],
    "a router that names no access point fails nothing: only To do says it");
  // An agent that is away is a source that fails; one that is there and lacks something is told here alone.
  const away = {id: "a", online: false, functions: {}}, here = {id: "b", online: true, functions: {}};
  assert.deepEqual(left({agents: [away, here]}, ["agent:a"]), ["unreached", "sources", "place"]);
  const lacking = {...here, listener: "l", functions: {ping: {on: true, state: "unavailable", reason: "permission"}}};
  assert.deepEqual(left({agents: [away, lacking]}, ["agent:a"]), ["unreached", "sources", "agents", "place"]);
  assert.deepEqual(left({agents: [away, {...here, listener: "l"}], listener_attention: [{id: "l", state: "silent"}]}, ["agent:a"]), ["unreached", "sources", "agents", "place"],
    "a listener that looks for its radio fails nothing");
  assert.deepEqual(left({agents: [{...away, listener: "l"}], listener_attention: [{id: "l", state: "offline"}]}, ["agent:a"]), ["unreached", "sources", "place"]);
});

test("the inventory is read for the overview once, then when it is old or when the configuration changed, never over an answer", async () => {
  const asked = [], answers = [];
  const view = Object.assign(Object.create(NetworkInventory.prototype), {messages: m, readAt: 0, reading: 0, generation: 0, body: {}, status: {}, record: {}, includeOptional: false, draw() {},
    hass: () => ({callWS: message => { asked.push(message.decision ? "decision" : "read"); return new Promise((done, fail) => answers.push({done, fail})); }})});
  const settle = () => new Promise(done => setTimeout(done, 5)), answer = async (result = {rows: []}) => { answers.shift().done(result); await settle(); };
  view.follow(1);
  view.follow(1);
  assert.deepEqual(asked, ["read"], "one reading at a time");
  assert.equal(view.asked, false, "the next visit of Administration makes its own reading");
  await answer();
  view.follow(1);
  assert.deepEqual(asked, ["read"], "nothing changed since");
  view.follow(2);
  await answer();
  assert.equal(asked.length, 2, "another configuration");
  view.readAt -= 299000;
  view.follow(2);
  assert.equal(asked.length, 2);
  view.readAt -= 2000;
  view.follow(2);
  await answer();
  assert.equal(asked.length, 3, "five minutes later");
  // The configuration an answer writes is published before the answer comes back: nothing is read meanwhile, nor after it.
  const decided = view.load({key: "tv", policy: "ignore"});
  view.follow(3);
  await answer({rows: [], undo: "back"});
  assert.equal((await decided).undo, "back", "what undoes the answer is not lost to another reading");
  view.follow(3);
  assert.deepEqual(asked, ["read", "read", "read", "decision"]);
  // One that cannot be read is not asked again at each revision.
  view.follow(4);
  answers.shift().fail({code: "failed"});
  await settle();
  view.follow(4);
  assert.equal(asked.length, 5);
});

test("the overview is drawn again only when what waits says something else, and no more once it is left", () => {
  let findings = [{key: "names", tone: "info", title: "Names", text: "One", actions: []}], drawn = 0, followed = 0;
  const work = new WaitingWork({snapshot: () => ({nodes: []}), messages: () => m, hass: () => undefined, language: () => "en", timeZone: () => "UTC",
    workshop: () => ({findings: () => findings, drawFinding() { followed++; }}), devices: () => ({localize() {}, follow() {}, toSort: () => []}),
    draw: () => { drawn++; work.lines(); }});
  work.lines();
  work.follow();
  assert.deepEqual([drawn, followed], [0, 1], "nothing new to say, and the open window follows");
  findings = [{...findings[0], text: "Two"}];
  work.follow();
  work.refresh();
  assert.equal(drawn, 1);
  work.stop();
  findings = [];
  work.refresh();
  assert.equal(drawn, 1, "a reading that ends after the overview was left draws nothing");
});

test("every language has the words of the devices to sort", () => {
  for (const language of languages) {
    const words = topologyLocale(language).messages.waiting_lines;
    assert.ok(words.sorting && words.new_device && words.less, language);
    assert.ok(words.seen.includes("{when}"), language);
    for (const key of Object.keys(words).filter(key => key.startsWith("more_"))) assert.ok(words[key].includes("{count}"), `${language} ${key}`);
  }
});
