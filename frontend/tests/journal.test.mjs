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
    document:{createElement:()=>({append(){}, setAttribute(){}, replaceChildren(){}, dataset:{}, children:[]})},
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
  assert.equal(duration(125,"en"),"2 min 5 sec");
  assert.equal(duration(4312,"en"),"1 hr 12 min","4,312 seconds say nothing; an hour and twelve minutes do");
  assert.equal(duration(3900,"en"),"1 hr 5 min");
  assert.equal(duration(90061,"en"),"1 day 1 hr");
});

test("a router's burst reads as one line: the count of clients, then what they are reported on",()=>{
  const {JournalWording,topologyMessagesEn}=runInNewContext(bundle+"\n({JournalWording,topologyMessagesEn})",{
    HTMLElement:class {},customElements:{get(){},define(){}}
  });
  const wording=new JournalWording(topologyMessagesEn,{language:"en",states:{}},"Europe/Paris");
  const line=detail=>({id:"x",at:0,family:"wifi",kind:"clients_reassigned",node_id:"router",name:"Synthetic router",detail,routine:false});
  assert.equal(wording.action(line({count:21,field:"access_point",after:"Synthetic router"})),"21 clients reported at once under Synthetic router");
  assert.equal(wording.action(line({count:7,field:"band",after:2.4})),"7 clients reported at once on 2.4 GHz");
  assert.equal(wording.action(line({count:3,field:"medium",after:"wifi"})),"3 clients reported at once as Wi-Fi");
  assert.equal(wording.action(line({count:9,field:"medium",after:"wired"})),"9 clients reported at once as wired", "a link reads as a link, never as a place");
  assert.equal(wording.action(line({count:4,field:"medium",after:"mesh"})),"4 clients reported at once on "+topologyMessagesEn.link_options.mesh);
  // The router is the subject of the line: no list of its clients' trackers follows.
  assert.equal(wording.details(line({count:21,field:"access_point",after:"Synthetic router"}),0),"");
  assert.equal(wording.subject(line({})).label,"Synthetic router");
});

test("a burst reads as in progress, then as ended with its duration and what its clients did",()=>{
  const {JournalWording,topologyMessagesEn,topologyMessagesFr}=runInNewContext(bundle+"\n({JournalWording,topologyMessagesEn,topologyMessagesFr:typeof topologyMessagesFr === 'undefined' ? undefined : topologyMessagesFr})",{
    HTMLElement:class {},customElements:{get(){},define(){}}
  });
  const wording=new JournalWording(topologyMessagesEn,{language:"en",states:{}},"UTC");
  const start={id:"s",at:1000,family:"wifi",kind:"clients_reassigned",node_id:"router",name:"Synthetic router",routine:false,
    detail:{count:20,field:"access_point",after:"Synthetic router",open:true,remaining:14}};
  const future=Date.now()/1000+3600;
  // In progress now: a label of its own says so, and the detail keeps the count.
  assert.equal(wording.inProgress(start,future),"In progress");
  assert.equal(wording.details(start,future),"14 of 20 still reported that way");
  // On a past day the burst was still in progress at the end of that day: no label, the detail says it.
  assert.equal(wording.inProgress(start,1),"");
  assert.equal(wording.details(start,1),"still in progress at the end of the day · 14 of 20 still reported that way");
  const end={id:"e",at:190000,family:"wifi",kind:"clients_reassigned_ended",node_id:"router",name:"Synthetic router",routine:false,
    detail:{count:20,field:"access_point",after:"Synthetic router",started:2800,returned:18,moved:1}};
  assert.equal(wording.inProgress(end,future),"");
  assert.equal(wording.action(end),"End of the group report: no client reported any more under Synthetic router");
  assert.equal(wording.details(end,0),"lasted 2 days 4 hr · 20 clients · 18 back on their access point, 1 on another · 1 no longer reported");
  assert.equal(wording.details({...end,detail:{...end.detail,field:"band",after:5,returned:19}},0),
    "lasted 2 days 4 hr · 20 clients · 19 back as before, 1 otherwise");
  // Already in progress at midnight: the day opens with it.
  const context=wording.context({kind:"clients_reassigned",node_id:"router",name:"Synthetic router",since:0,field:"band",after:2.4,count:20,remaining:14});
  assert.equal(context.subject,"Synthetic router");
  assert.match(context.text,/^20 clients reported at once on 2\.4 GHz · since .* · 14 of 20 still reported that way$/);
  // One client left: the words that agree with it are in the singular where the language has one.
  assert.equal(wording.details({...start,detail:{...start.detail,remaining:1}},future),"1 of 20 still reported that way");
  assert.equal(topologyMessagesFr,undefined,"the bundle carries English alone: the other languages are tested with their catalogs below");
});

test("the clients a burst still holds agree in number in every language",async()=>{
  const {catalogs,languages}=await import("./bundle-source.mjs");
  const context={HTMLElement:class {},customElements:{get(){},define(){}}};
  const {JournalWording,topologyLocale}=runInNewContext(bundle+"\n({JournalWording,topologyLocale})",context);
  for (const script of Object.values(catalogs)) runInNewContext(script,context);
  // What follows "N of 20" for one client left and for several, as each language writes it.
  const expected={
    en:["1 of 20 still reported that way","14 of 20 still reported that way"],
    fr:["1 sur 20 encore indiqué ainsi","14 sur 20 encore indiqués ainsi"],
    es:["1 de 20 aún indicado así","14 de 20 aún indicados así"],
    it:["1 su 20 ancora indicato così","14 su 20 ancora indicati così"],
    de:["1 von 20 noch so gemeldet","14 von 20 noch so gemeldet"],
    ca:["1 de 20 encara indicat així","14 de 20 encara indicats així"],
    nl:["1 van 20 nog zo gemeld","14 van 20 nog zo gemeld"],
    pl:["nadal tak zgłaszanych: 1 z 20","nadal tak zgłaszanych: 14 z 20"],
    "pt-BR":["1 de 20 ainda informado assim","14 de 20 ainda informados assim"],
    hu:["20 közül 1 még mindig így van jelentve","20 közül 14 még mindig így van jelentve"],
    ro:["1 din 20 încă raportat așa","14 din 20 încă raportați așa"],
    sv:["1 av 20 rapporteras fortfarande så","14 av 20 rapporteras fortfarande så"],
    cs:["takto stále hlášeno 1 z 20","takto stále hlášeno 14 z 20"],
    da:["1 af 20 meldes stadig sådan","14 af 20 meldes stadig sådan"],
    nb:["1 av 20 meldes fortsatt slik","14 av 20 meldes fortsatt slik"],
    fi:["yhä näin ilmoitettuna 1/20","yhä näin ilmoitettuna 14/20"],
    uk:["досі так повідомляється 1 з 20","досі так повідомляється 14 з 20"],
  };
  assert.deepEqual(Object.keys(expected).sort(),[...languages].sort());
  const future=Date.now()/1000+3600;
  for (const [language,[one,several]] of Object.entries(expected)) {
    const found=topologyLocale(language);
    assert.equal(found.language,language,"the catalog of "+language+" is loaded");
    const wording=new JournalWording(found.messages,{language,states:{}},"UTC");
    const line=remaining=>({id:"s",at:1000,family:"wifi",kind:"clients_reassigned",node_id:"router",name:"Synthetic router",routine:false,
      detail:{count:20,field:"band",after:5,open:true,remaining}});
    // In progress now, still in progress at the end of a past day, and already in progress when the day opens.
    assert.equal(wording.details(line(1),future),one,language);
    assert.equal(wording.details(line(14),future),several,language);
    assert.ok(wording.details(line(1),1).endsWith(" · "+one),language+": "+wording.details(line(1),1));
    assert.ok(wording.details(line(14),1).endsWith(" · "+several),language);
    const context=remaining=>wording.context({kind:"clients_reassigned",node_id:"router",name:"Synthetic router",since:0,field:"band",after:5,count:20,remaining}).text;
    assert.ok(context(1).endsWith(" · "+one),language+": "+context(1));
    assert.ok(context(14).endsWith(" · "+several),language);
    assert.ok(context(1).startsWith("20 "),language+": the clients of the burst stay in the plural");
  }
});

test("what a setting did is told as a setting, and a scan's devices as one line",()=>{
  const {JournalWording,topologyMessagesEn}=runInNewContext(bundle+"\n({JournalWording,topologyMessagesEn})",{
    HTMLElement:class {},customElements:{get(){},define(){}}
  });
  const wording=new JournalWording(topologyMessagesEn,{language:"en",states:{}},"UTC");
  const line=(kind,detail,name="Synthetic screen")=>({id:kind,at:0,family:"interventions",kind,node_id:"n",name,detail,routine:false});
  const applied=line("setting_applied",{before:"offline",after:"sleeping",setting:["sleepy","checkin_tolerance","unknown_field"]});
  assert.equal(wording.action(applied),"State following a setting · Offline → Sleeping");
  assert.equal(wording.details(applied,0),"setting: intermittent connection");
  assert.equal(wording.action(line("setting_applied",{before:"online",after:"unknown",setting:["state_entity"]})),
    "State following a setting · Online → "+topologyMessagesEn.statuses.unknown);
  assert.equal(topologyMessagesEn.statuses.unknown,"No news");
  // A fault a setting closed did not end by an answer; one it opened says so.
  assert.equal(wording.action(line("fault_resolved",{resolution:"setting_changed"})),"Fault closed following a setting");
  assert.equal(wording.action(line("fault_resolved",{resolution:"reachable"})),topologyMessagesEn.journal.lines.fault_resolved);
  assert.equal(wording.details(line("fault",{after_setting:true,duration:60,resolution:"setting_changed"}),0),
    "opened following a setting · closed following a setting · for 1 min");
  // A rule removed with its record has no name left; a network rule says why it went.
  const removed=line("alert_rule_removed",{scope:"device"},"");
  assert.equal(wording.subject(removed).label,"Removed equipment");
  assert.equal(wording.subject(removed).link,undefined);
  assert.equal(wording.action(removed),"Alert rule removed with its record");
  // A device named by its MAC address is written as everywhere else, in the lines and in what a scan found.
  assert.equal(wording.subject(line("equipment_removed",{},"02:00:5e:00:00:4d")).label,"02:00:5E:00:00:4D");
  assert.equal(wording.context({kind:"fault",node_id:"n",name:"02:00:5e:00:00:4d",since:0}).subject,"02:00:5E:00:00:4D");
  assert.equal(wording.action(line("alert_rule_removed",{scope:"network"})),"Network alert rule removed: no longer a router");
  assert.equal(wording.action(line("entities_withdrawn",{entities:["band","access_point"]})),
    "Entities withdrawn: nothing to measure · "+topologyMessagesEn.inventory.band+", "+topologyMessagesEn.inventory.access_point);
  // A branch that supervises nothing loses its sensor; a source Home Assistant deleted is told lost, then read again.
  assert.equal(wording.action(line("entities_withdrawn",{entities:["branch"]})),"Entities withdrawn: nothing to measure · Branch");
  assert.equal(wording.action(line("source_lost",{fields:["state_entity","power_sensor"]})),
    "Source not found in Home Assistant: no longer read · Connectivity source, Power sensor");
  assert.equal(wording.action(line("source_relinked",{fields:["router_tracker","inventory_tracker"]})),
    "Source created again in Home Assistant: read again · Client tracker reported by the router");
  assert.equal(wording.action(line("device_relinked",{})),"Linked again to its Home Assistant device");
  const scan=line("devices_discovered",{count:3,items:[{key:"mac:1",name:"Synthetic plug"}]});
  assert.equal(wording.subject(scan).label,"Discovery");
  assert.equal(wording.action(scan),"3 devices discovered");
  // The identities one reading updated together make one line, the reading as its subject.
  const read=line("identities_updated",{count:2,items:[{key:"a",name:"Synthetic switch"},{key:"b",name:"Synthetic printer"}]});
  assert.equal(wording.subject(read).label,"Identification");
  assert.equal(wording.action(read),"Manufacturer or model updated · 2 equipment:");
  assert.equal(wording.action({...read,detail:{...read.detail,sources:["snmp"]}}),"Manufacturer or model set by SNMP · 2 equipment:");
  // A name a device announces differently: alone with its former and new name, or one line for a reading.
  assert.equal(wording.action(line("announced_name_changed",{before:"printer.local",after:"android-7f3a.local"})),
    "Announced name changed · printer.local → android-7f3a.local");
  const names=line("announced_names_changed",{count:2,items:[{key:"a",name:"Synthetic NAS",before:"OLD",after:"NEW"}]});
  assert.equal(wording.subject(names).label,"Identification");
  assert.equal(wording.action(names),"Announced names changed · 2 equipment:");
});

test("the System family tells each saved setting, a discovery asked by hand, a failed pass and the day's passes",()=>{
  const {JournalWording,topologyLocale}=runInNewContext(bundle+"\n({JournalWording,topologyLocale})",{
    HTMLElement:class {},customElements:{get(){},define(){}}
  });
  const topologyMessagesFr=topologyLocale("fr").messages;
  const hass={language:"fr",states:{"sensor.synthetic_ping":{attributes:{friendly_name:"Ping synthétique"}}}};
  const wording=new JournalWording(topologyMessagesFr,hass,"UTC");
  const line=(kind,detail)=>({id:kind,at:0,family:"system",kind,node_id:null,name:"",detail,routine:kind==="runs"});
  // One setting: its name as Configuration shows it, before and after, and where the change came from.
  // The interrogation cycle: an interval written exactly, an hour in the reader's notation, none when cleared.
  const cycle=line("settings_changed",{count:2,sources:["panel"],settings:[
    {key:"probe_interval_hours",before:24,after:6},{key:"probe_start_hour",before:null,after:3}]});
  assert.equal(wording.action(cycle),"Sources réseau");
  assert.equal(wording.details(cycle,0).replace(/\s/g," "),
    "Interroger les appareils tous les : 1 j → 6 h · Heure d’ouverture du cycle d’interrogation : aucun → 03:00 · depuis le panneau");
  const one=line("settings_changed",{count:1,sources:["panel"],settings:[{key:"address_sweep",before:false,after:true}]});
  assert.equal(wording.subject(one).label,"Réglage modifié");
  assert.equal(wording.subject(one).link,undefined);
  assert.equal(wording.action(one),"Balayage des adresses : désactivé → activé");
  assert.equal(wording.details(one,0),"depuis le panneau");
  // A save of one section is named after it and lists each change; thresholds keep their unit, a default reads as such.
  const thresholds=line("settings_changed",{count:2,sources:["options"],settings:[
    {key:"thresholds.signal_fair_dbm",before:-70,after:-72},{key:"thresholds.link_unknown_days",before:5,after:null}]});
  assert.equal(wording.subject(thresholds).label,"Réglages enregistrés");
  assert.equal(wording.action(thresholds),"Seuils");
  assert.match(wording.details(thresholds,0).replace(/\s/g," "),/^Signal Wi-Fi faible en dessous de : −70 dBm → −72 dBm · .+ : 5 jours → par défaut · depuis les options de l’intégration$/);
  // A save across sections counts its settings; entities read by their name, a duration in its units.
  const mixed=line("settings_changed",{count:2,sources:["switch"],settings:[
    {key:"wan_latency_entity",before:null,after:"sensor.synthetic_ping"},{key:"failure_grace_seconds",before:120,after:90}]});
  assert.equal(wording.action(mixed),"2 réglages");
  assert.match(wording.details(mixed,0).replace(/\s/g," "),/Source de latence : aucun → Ping synthétique · Délai avant d’ouvrir un incident : 2 min → 1 min 30 s · depuis un interrupteur de Home Assistant/);
  assert.equal(wording.action(line("settings_changed",{count:1,settings:[{key:"alert_rules",before:{count:1},after:{count:2}}]})),
    "Règles d’alerte : 1 règle → 2 règles");
  // The radio a listener follows: named with its listener, the radio as the list names it, automatic without one.
  const followed=line("settings_changed",{count:1,sources:["panel"],settings:[{key:"listener_radio.020000000001",subject:"Écouteur salon",
    before:null,after:{name:"Routeur",band_ghz:5,index:2}}]});
  assert.equal(wording.action(followed).replace(/\s/g," "),"Radio à suivre · Écouteur salon : automatique → Routeur · 5 GHz – 2");
  const freed=line("settings_changed",{count:2,sources:["panel"],settings:[
    {key:"listener_radio.020000000001",before:{name:"Routeur",band_ghz:2.4},after:null},{key:"channel_analysis_hourly",before:false,after:true}]});
  assert.equal(wording.action(freed),"Agents","the radio to follow belongs to the agents");
  assert.match(wording.details(freed,0).replace(/\s/g," "),/^Radio à suivre : Routeur · 2,4 GHz → automatique · .+ : désactivé → activé · depuis le panneau$/);
  // What an agent is asked is named with that agent: a function on or off, a setting with its unit, what it takes back as its own.
  const agentSet=line("settings_changed",{count:6,sources:["panel"],settings:[
    {key:"agent.02005e00aa01.upnp",subject:"Garage",before:false,after:true},{key:"agent.02005e00aa01.followed",subject:"Garage",before:0,after:3},
    {key:"agent.02005e00aa01.log_level",subject:"Garage",before:null,after:"DEBUG"},{key:"agent.02005e00aa01.wifi_dwell_ms",subject:"Garage",before:250,after:null},
    {key:"agent.02005e00aa01.ping_every",subject:"Garage",before:30,after:120},{key:"agent.02005e00aa01.name",subject:"Garage",before:null,after:"Garage"}]});
  assert.equal(wording.action(agentSet),"Agents");
  assert.equal(wording.details(agentSet,0).replace(/\s/g," "),"UPnP · Garage : désactivé → activé · Équipements suivis par le ping · Garage : 0 → 3 · "
    +"Niveau de journal · Garage : par défaut → Détaillé (recherche de panne) · Temps passé sur chaque canal · Garage : 250 millisecondes → par défaut · "
    +"Ping des équipements choisis · Garage : 30 secondes → 2 minutes · Nom · Garage : par défaut → Garage · depuis le panneau");
  // A line an earlier version wrote lists the functions together.
  const agentAsked=line("settings_changed",{count:2,sources:["panel"],settings:[{key:"agent_functions.02005e00aa01",subject:"Garage",before:null,after:["sweep","mdns"]},
    {key:"agent_followed.02005e00aa01",subject:"Garage",before:0,after:3}]});
  assert.equal(wording.action(agentAsked),"Agents");
  assert.equal(wording.details(agentAsked,0).replace(/\s/g," "),"Fonctions · Garage : aucun → Balayage des adresses, Bonjour (mDNS) · "
    +"Équipements suivis par le ping · Garage : 0 → 3 · depuis le panneau");
  const muted=line("settings_changed",{count:1,sources:["panel"],settings:[{key:"disabled_network_sources",before:null,after:["wifi_listener"]}]});
  assert.match(wording.action(muted),/ : aucun → Écouteurs Wi-Fi$/);
  // A discovery asked by hand counts what it read and found; a failed pass names its step, never an error text.
  const run=line("discovery_run",{count:41,found:2,sources:["arp","dhcp"]});
  assert.equal(wording.subject(run).label,"Découverte lancée à la main");
  assert.equal(wording.action(run),"41 appareils lus, 2 nouveaux");
  // An interrogation asked by hand names what will ask.
  const asked=line("interrogation_requested",{probes:["mdns","netbios","reverse_dns"]});
  assert.equal(wording.subject(asked).label,"Interrogation lancée à la main");
  assert.equal(wording.action(asked),"mDNS, NetBIOS, DNS inverse");
  const failed=line("discovery_failed",{mechanism:"addresses",stage:"arp",automatic:true});
  assert.equal(wording.subject(failed).label,"Lecture des adresses en échec");
  assert.equal(wording.action(failed),"la table ARP n’a pas pu être lue");
  assert.equal(wording.details(failed,0),"les adresses gardent leur dernière valeur ; nouvel essai au passage suivant");
  assert.equal(wording.subject(line("discovery_failed",{mechanism:"discovery",stage:"other",automatic:false})).label,"Découverte en échec");
  // The automatic passes: one routine line per mechanism, the day in the time column.
  const discovery=line("runs",{mechanism:"discovery",counts:{runs:287,new:1}});
  assert.equal(wording.timeLabel(discovery),"jour");
  assert.equal(wording.subject(discovery).label,"Découverte automatique");
  assert.equal(wording.action(discovery),"287 passages");
  assert.equal(wording.details(discovery,0),"1 nouvel appareil · dernier passage 00:00");
  const addresses=line("runs",{mechanism:"addresses",counts:{runs:287,failed:2,replaced:2,sweep_addresses:254,sweep_answered:38}});
  assert.equal(wording.action(addresses),"287 passages, 2 en échec");
  assert.equal(wording.details(addresses,0),"balayage : 254 adresses, 38 réponses au dernier passage · 2 adresses remplacées");
  const probes=line("runs",{mechanism:"probes",counts:{runs:3,mdns_asked:12,mdns_answered:9,snmp_asked:14,snmp_answered:2}});
  assert.equal(wording.action(probes),"3 passages qui ont interrogé");
  assert.equal(wording.details(probes,0),"mDNS : 12 appareils, 9 réponses · SNMP : 14 appareils, 2 réponses");
  assert.equal(wording.details(line("runs",{mechanism:"reverse_dns",counts:{runs:1,asked:5,named:3}}),0),"5 questions, 3 noms obtenus");
});
