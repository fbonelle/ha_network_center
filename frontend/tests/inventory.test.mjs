import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const bundle = readFileSync(new URL("../../custom_components/ha_network_center/frontend/ha_network_center.js", import.meta.url), "utf8");
const {inventoryAddress} = runInNewContext(bundle+"\n({inventoryAddress})", {
  HTMLElement: class {}, customElements:{get(){},define(){}}
});

test("An inventory record shows its IP address, else a MAC address it is not already named by",()=>{
  assert.equal(inventoryAddress({name:"Sensor",ips:["192.0.2.10"],macs:["02:00:00:00:00:10"]}),"192.0.2.10");
  assert.equal(inventoryAddress({name:"Sensor",ips:[],macs:["02:00:00:00:00:10"]}),"02:00:00:00:00:10");
  // Named by its MAC address, whatever its case or separators: nothing is repeated beside it.
  assert.equal(inventoryAddress({name:"02-00-00-00-00-1A",ips:[],macs:["02:00:00:00:00:1a"]}),"");
  assert.equal(inventoryAddress({name:"Sensor",ips:[],macs:[]}),"");
});
