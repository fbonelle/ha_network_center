import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";
const {journalDayBounds,shiftJournalDay} = runInNewContext(bundle+"\n({journalDayBounds,shiftJournalDay})", {
  HTMLElement: class {}, customElements:{get(){},define(){}}
});

test("Journal uses the Home Assistant civil day across both DST transitions",()=>{
  for (const [day,start,end] of [
    ["2026-03-29","2026-03-28T23:00:00.000Z","2026-03-29T22:00:00.000Z"],
    ["2026-10-25","2026-10-24T22:00:00.000Z","2026-10-25T23:00:00.000Z"],
  ]) {
    const bounds=journalDayBounds(day,"Europe/Paris");
    assert.equal(bounds[0].toISOString(),start);
    assert.equal(bounds[1].toISOString(),end);
  }
  assert.equal(shiftJournalDay("2027-01-01",-1),"2026-12-31");
});

test("Today rolls over at HA midnight while a manually selected day stays fixed", async () => {
  let now = Date.parse("2026-03-28T22:59:00Z");
  let onMidnight;
  class Clock extends Date {
    constructor(...args) { super(...(args.length ? args : [now])); }
    static now() { return now; }
  }
  const query = [];
  const hass = {
    language: "fr", config: {time_zone: "Europe/Paris"}, states: {},
    callWS: async message => { query.push(message); return {entries:[],context:[],counts:{}}; }
  };
  const {NetworkChanges, topologyMessagesEn} = runInNewContext(bundle+"\n({NetworkChanges,topologyMessagesEn})", {
    HTMLElement: class {}, customElements:{get(){},define(){}}, Date:Clock,
    document:{createElement:()=>({append(){}, setAttribute(){}, replaceChildren(){}})},
    window:{setTimeout(action) { onMidnight = action; return 1; }},
    clearTimeout() { onMidnight = undefined; }
  });
  const journal = new NetworkChanges(()=>hass,()=>"event.network_change",()=>false,()=>false);
  journal.update(topologyMessagesEn,true);
  const days = () => query.filter(item => item.type === "ha_network_center/journal_day").map(item => item.date);
  assert.equal(days().at(-1),"2026-03-28");
  now = Date.parse("2026-03-28T23:00:01Z");
  onMidnight();
  assert.equal(days().at(-1),"2026-03-29");
  journal.older.onclick();
  assert.equal(onMidnight,undefined);
  now = Date.parse("2026-03-31T12:00:00Z");
  journal.refresh.onclick();
  assert.equal(days().at(-1),"2026-03-28");
  journal.today.onclick();
  assert.equal(days().at(-1),"2026-03-31");
  journal.reset();
  assert.equal(onMidnight,undefined);
});

test("durations read in their two largest units",()=>{
  const duration=runInNewContext(bundle+"\njournalDuration",{HTMLElement:class {},customElements:{get(){},define(){}}});
  assert.equal(duration(40,"en"),"40 sec");
  assert.equal(duration(125,"en"),"2 min");
  assert.equal(duration(3900,"en"),"1 hr 5 min");
  assert.equal(duration(90061,"en"),"1 day 1 hr");
});

test("a router's burst reads as one line: the count of clients, then what they are reported on",()=>{
  const {JournalWording,topologyMessagesEn}=runInNewContext(bundle+"\n({JournalWording,topologyMessagesEn})",{
    HTMLElement:class {},customElements:{get(){},define(){}}
  });
  const wording=new JournalWording(topologyMessagesEn,{language:"en",states:{}},"Europe/Paris");
  const line=detail=>({id:"x",at:0,family:"wifi",kind:"clients_reassigned",node_id:"router",name:"Synthetic router",detail,routine:false});
  assert.equal(wording.action(line({count:21,field:"access_point",after:"Synthetic router"})),"21 clients reported at once on Synthetic router");
  assert.equal(wording.action(line({count:7,field:"band",after:2.4})),"7 clients reported at once on 2.4 GHz");
  assert.equal(wording.action(line({count:3,field:"medium",after:"wifi"})),"3 clients reported at once on "+topologyMessagesEn.link_options.wifi);
  // The router is the subject of the line: no list of its clients' trackers follows.
  assert.equal(wording.details(line({count:21,field:"access_point",after:"Synthetic router"}),0),"");
  assert.equal(wording.subject(line({})).label,"Synthetic router");
});
