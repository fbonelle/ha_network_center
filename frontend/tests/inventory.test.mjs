import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";
const {formerAnswer, inventoryAddress, inventoryEntries, inventoryMaker, inventoryProbeLine, topologyMessagesEn, NetworkInventory} = runInNewContext(
  bundle+"\n({formerAnswer,inventoryAddress,inventoryEntries,inventoryMaker,inventoryProbeLine,topologyMessagesEn,NetworkInventory})", {
  HTMLElement: class {}, customElements:{get(){},define(){}}, console:{debug(){},info(){},warn(){}}, document:{createElement: () => ({})}
});

test("An inventory record shows its IP address, else a MAC address it is not already named by",()=>{
  assert.equal(inventoryAddress({name:"Sensor",ips:["192.0.2.10"],macs:["02:00:00:00:00:10"]}),"192.0.2.10");
  assert.equal(inventoryAddress({name:"Sensor",ips:[],macs:["02:00:00:00:00:10"]}),"02:00:00:00:00:10");
  // Named by its MAC address, whatever its case or separators: nothing is repeated beside it.
  assert.equal(inventoryAddress({name:"02-00-00-00-00-1A",ips:[],macs:["02:00:00:00:00:1a"]}),"");
  assert.equal(inventoryAddress({name:"Sensor",ips:[],macs:[]}),"");
});

test("A name a probe obtained is proposed with its probe for a device known by its MAC address only",()=>{
  const line = item => inventoryProbeLine(item, "Nom proposé : {name} ({source})", key => ({mdns:"mDNS"})[key] ?? key);
  assert.equal(line({name:"02:00:00:00:00:10", probe_name:{value:"nas-salon", source:"mdns"}}), "Nom proposé : nas-salon (mDNS)");
  assert.equal(line({name:"NAS", probe_name:{value:"nas-salon", source:"mdns"}}), "", "a device a source names is not offered another name");
  assert.equal(line({name:"02:00:00:00:00:10"}), "");
});

test("What waits for an answer takes one line per question, as the list counts them",()=>{
  const report = (key, name, review) => ({key, name, ...(review ? {report_review:{owner:"nas", status:review}} : {})});
  const nas = {key:"nas", name:"NAS", node:"nas", reports:[report("lan2","nas-lan2"), report("dlna","nas-dlna"), report("old","nas-old","confirmed")]};
  const radio = {key:"radio", name:"Hall 5G", suggested_owner:"hall"}, hall = {key:"hall", name:"Hall", node:"hall"};
  const phone = {key:"new", name:"Android", known_as:"nas"};
  const lines = inventoryEntries([nas, radio, phone], [nas, radio, hall, phone], topologyMessagesEn);
  // A report shows itself, and its name opens the equipment it concerns.
  assert.deepEqual([...lines].map(({item, shown, question}) => [item.key, shown.name, question]), [
    ["nas", "nas-lan2", "The same device as “NAS”?"], ["nas", "nas-dlna", "The same device as “NAS”?"],
    ["radio", "Hall 5G", "Probably an interface of “Hall”"], ["new", "Android", "Perhaps “NAS” under a new address"]]);
  // A device that asks nothing has no line of its own here: the list gives it the question of a new device.
  assert.deepEqual(inventoryEntries([hall], [nas, hall], topologyMessagesEn), []);
});

test("A manufacturer no source reports names where it comes from",()=>{
  const maker = row => ({...inventoryMaker(row, topologyMessagesEn)});
  assert.deepEqual(maker({identity:[{field:"manufacturer", value:"Synthetic Co.", source:"registry"}], vendor:"Other"}), {name:"Synthetic Co.", origin:""});
  assert.deepEqual(maker({identity:[{field:"manufacturer", value:"Synthetic Co.", source:"snmp"}]}), {name:"Synthetic Co.", origin:"SNMP"});
  assert.deepEqual(maker({vendor:"Synthetic Networks"}), {name:"Synthetic Networks", origin:"MAC prefix"});
  assert.deepEqual(maker({}), {name:"", origin:""});
});

test("An answer about a report is undone to what stood before it", () => {
  const review = (status, auto) => ({report_review: {owner: "nas", status, ...(auto ? {auto} : {})}});
  assert.equal(formerAnswer(review("confirmed")), "confirm", "confirmed by hand, it is confirmed again");
  // Accepted without an answer, waiting for one, or unknown: no answer is what stood.
  for (const report of [review("confirmed", true), {}, undefined]) assert.equal(formerAnswer(report), "clear");
});

test("The undo of the list gives back what stood before the answer, and says when it cannot", async () => {
  const report = {key: "lan2", report_review: {owner: "nas", status: "confirmed"}}, rows = [{key: "nas", node: "nas", reports: [report]}];
  const sent = [], status = {textContent: "", append(_space, button) { this.button = button; }};
  let undo, refused = false;
  const view = Object.assign(Object.create(NetworkInventory.prototype), {data: {token: "t", rows}, status, body: {}, record: {}, messages: topologyMessagesEn,
    includeOptional: false, generation: 0, reading: 0, draw() {}, hass: () => ({callWS: async message => {
      sent.push(message);
      if (refused && message.token) throw {code: "settings_changed"};
      return {token: "next", rows, undo};
    }})});
  const answer = async (action, key) => { await view.load({report_action: action, key, owner: "nas", token: "t"}); return status.button.onclick(); };
  await answer("reject", "lan2");
  assert.equal(sent.at(-1).decision.report_action, "confirm", "taken apart, a report confirmed by hand is confirmed again");
  await answer("confirm", "dlna");
  assert.equal(sent.at(-1).decision.report_action, "clear", "one that waited waits again");
  // A device that joined an equipment is given back by its token, which can come too late.
  undo = "back";
  await answer("attach", "phone");
  assert.deepEqual(sent.slice(-2).map(message => message.token ?? message.type.split("/")[1]), ["back", "network_inventory"]);
  assert.equal(status.textContent, "", "and the inventory is read again");
  refused = true;
  await answer("attach", "phone");
  assert.equal(status.textContent, topologyMessagesEn.record.not_undone);
});

// An inventory whose token changes with whatever it holds, as the one of the integration: an answer
// made on another one is refused. `moves` runs before each answer, as a network at work does.
const strictInventory = (rows, moves = () => {}) => {
  const server = {rows, version: 0, sent: [], answered: [], unreadable: false};
  const view = Object.assign(Object.create(NetworkInventory.prototype), {data: {token: "0", rows}, status: {textContent: "", append() {}}, body: {}, record: {}, messages: topologyMessagesEn,
    includeOptional: false, generation: 0, reading: 0, revision: 1, draw() {}, hass: () => ({callWS: async ({decision}) => {
      if (decision) {
        moves(server);
        server.sent.push(decision);
        if (decision.token !== String(server.version)) throw {code: "inventory_changed"};
        server.answered.push(decision.key);
        server.rows = server.rows.map(row => row.key === decision.key ? {...row, node: row.key, policy: decision.policy} : row);
        server.version++;
      } else if (server.unreadable) throw {code: "unavailable"};
      return {token: String(server.version), rows: server.rows};
    }})});
  return {server, view};
};
const newcomer = (key, more) => ({key, node: null, device: null, policy: "review", publish: [], macs: ["02:00:00:00:00:" + key], ips: ["192.0.2." + key], conflict: false, reports: [], ...more});
const adding = key => ({key, policy: "observe", publish: []});

test("Several devices are added one after the other while the network goes on changing", async () => {
  let turns = 0;
  const {server, view} = strictInventory([newcomer("10"), newcomer("11"), newcomer("12")], server => {
    // Every other answer finds an inventory that moved: the address of a device is another one.
    if (turns++ % 2) return;
    server.version++;
    server.rows = server.rows.map(row => ({...row, ips: ["192.0.2." + (100 + turns)]}));
  });
  for (const key of ["10", "11", "12"]) assert.equal(await view.decide(adding(key)), undefined, key + " is added");
  assert.deepEqual(server.answered, ["10", "11", "12"], "each one once");
  assert.equal(server.sent.length, 6, "each answer went again once, on the inventory read again");
  assert.equal(view.status.textContent, topologyMessagesEn.supervision_saved);
});

test("An answer is not sent again for a device that changed, and the next one is made on what it is now", async () => {
  let changed = false;
  const {server, view} = strictInventory([newcomer("10"), newcomer("11", {node: "nas", policy: "supervise"})], server => {
    if (changed) return;
    changed = true;
    server.version++;
    // It turns out to be the equipment beside it, under another address.
    server.rows = [newcomer("10", {known_as: "11"}), server.rows[1]];
  });
  assert.equal(await view.decide(adding("10")), "inventory_changed");
  assert.equal(server.sent.length, 1, "the reader has not seen what the device is now");
  assert.equal(view.data.rows[0].known_as, "11", "the record shows it, read again");
  assert.equal(await view.decide(adding("10")), undefined, "the answer made on it is taken");
  // One that left the inventory, and one whose owner is no longer what it was, are not answered either.
  for (const next of [[], [newcomer("10"), newcomer("11", {node: "nas", policy: "ignore"})]]) {
    const other = strictInventory([newcomer("10"), newcomer("11", {node: "nas", policy: "supervise"})], server => { server.version++; server.rows = next; });
    assert.equal(await other.view.decide({...adding("10"), target: "11"}), "inventory_changed");
    assert.equal(other.server.sent.length, 1);
  }
});

test("An inventory that keeps changing, or cannot be read again, ends in a refusal that is told", async () => {
  const restless = strictInventory([newcomer("10")], server => { server.version++; });
  assert.equal(await restless.view.decide(adding("10")), "inventory_changed");
  assert.equal(restless.server.sent.length, 2, "asked twice, never without end");
  const cut = strictInventory([newcomer("10")], server => { server.version++; server.unreadable = true; });
  assert.equal(await cut.view.decide(adding("10")), "unavailable");
  assert.equal(cut.server.sent.length, 1);
});

test("A refused answer leaves the inventory as old as it was, and is told whatever was read meanwhile", async () => {
  const {server, view} = strictInventory([newcomer("10")]);
  Object.assign(view, {readAt: 5, readRevision: 0});
  const callWS = view.hass().callWS;
  let release;
  view.hass = () => ({callWS: async message => {
    if (!message.decision) return callWS(message);
    await new Promise(resolve => { release = resolve; });
    throw {code: "existing_tracker"};
  }});
  const refused = view.decide(adding("10"));
  release();
  assert.equal(await refused, "existing_tracker");
  assert.deepEqual([view.readAt, view.readRevision], [5, 0], "nothing was read: the next reading is still due");
  const overtaken = view.decide(adding("10"));
  await view.load();
  release();
  assert.equal(await overtaken, "existing_tracker", "a reading that overtakes an answer does not make it a success");
  assert.equal(server.answered.length, 0);
});

test("An answer about a device is sent, whether or not something waits for what it gives back", async () => {
  const sent = [], read = [];
  const view = Object.assign(Object.create(NetworkInventory.prototype), {data: {token: "t"}, load: async () => { read.push(sent.length); return {}; },
    hass: () => ({callWS: async message => { sent.push(message); if (message.token === "old") throw {code: "not_found"}; return {undo: "back"}; }})});
  assert.equal(await view.answerKnown({key: "phone", known_as: "nas"}, true), undefined);
  assert.equal(await view.undoAnswer("a"), undefined);
  assert.equal(await view.separate({node: "nas"}, {macs: ["02:00:00:00:00:10"]}), undefined);
  assert.equal(view.undoToken, "back", "what undoes it is kept");
  assert.deepEqual(sent.map(message => message.type.split("/")[1]), ["known_device", "undo_inventory_answer", "separate_device"]);
  assert.deepEqual(read, [1, 2, 3], "the inventory is read again after each answer");
  assert.equal(await view.undoAnswer("old"), "not_found", "a refusal is said");
  assert.equal(read.length, 3);
});
