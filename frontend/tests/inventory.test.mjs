import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";
const {inventoryAddress, inventoryEntries, inventoryMaker, inventoryProbeLine, topologyMessagesEn, NetworkInventory} = runInNewContext(
  bundle+"\n({inventoryAddress,inventoryEntries,inventoryMaker,inventoryProbeLine,topologyMessagesEn,NetworkInventory})", {
  HTMLElement: class {}, customElements:{get(){},define(){}}, console:{info(){},warn(){}}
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

test("What waits for an answer takes one line per question, as its category counts them",()=>{
  const report = (key, name, review) => ({key, name, ...(review ? {report_review:{owner:"nas", status:review}} : {})});
  const nas = {key:"nas", name:"NAS", node:"nas", reports:[report("lan2","nas-lan2"), report("dlna","nas-dlna"), report("old","nas-old","confirmed")]};
  const radio = {key:"radio", name:"Hall 5G", suggested_owner:"hall"}, hall = {key:"hall", name:"Hall", node:"hall"};
  const phone = {key:"new", name:"Android", known_as:"nas"};
  const lines = inventoryEntries([nas, radio, phone], "duplicates", [nas, radio, hall, phone], topologyMessagesEn);
  // A report shows itself, and its name opens the equipment it concerns.
  assert.deepEqual([...lines].map(({item, shown, question}) => [item.key, shown.name, question]), [
    ["nas", "nas-lan2", "The same device as “NAS”?"], ["nas", "nas-dlna", "The same device as “NAS”?"],
    ["radio", "Hall 5G", "Probably an interface of “Hall”"], ["new", "Android", "Perhaps “NAS” under a new address"]]);
  // The other categories list the records themselves.
  assert.deepEqual([...inventoryEntries([nas, hall], "known", [nas, hall], topologyMessagesEn)].map(({item, shown, question}) => [item.key, shown.key, question]),
    [["nas", "nas", undefined], ["hall", "hall", undefined]]);
});

test("A manufacturer no source reports names where it comes from",()=>{
  const maker = row => ({...inventoryMaker(row, topologyMessagesEn)});
  assert.deepEqual(maker({identity:[{field:"manufacturer", value:"Synthetic Co.", source:"registry"}], vendor:"Other"}), {name:"Synthetic Co.", origin:""});
  assert.deepEqual(maker({identity:[{field:"manufacturer", value:"Synthetic Co.", source:"snmp"}]}), {name:"Synthetic Co.", origin:"SNMP"});
  assert.deepEqual(maker({vendor:"Synthetic Networks"}), {name:"Synthetic Networks", origin:"MAC prefix"});
  assert.deepEqual(maker({}), {name:"", origin:""});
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
