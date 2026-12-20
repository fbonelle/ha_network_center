import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";
const {inventoryAddress, inventoryProbeLine} = runInNewContext(bundle+"\n({inventoryAddress,inventoryProbeLine})", {
  HTMLElement: class {}, customElements:{get(){},define(){}}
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
