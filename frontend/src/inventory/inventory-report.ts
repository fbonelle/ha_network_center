// Daily observations come from explicit or scheduled discovery, independently of panel visits.
interface ReportDevice {
  name:string; ips:string[]; sources:string[]; router:string|null; ap:string|null;
  status:string|null; identity:{field:string;value:string;source:string}[];
}
/** A change between two days. A loss of visibility names its sources in `before`, else in `gone` what is no longer known. */
interface ReportChange {kind:string; key:string; name:string; before:string; after:string; sources:string[];
  gone?:("inventory"|"ap"|"router"|"status")[]}
interface DailyInventory {
  live_host?:{gateway?:string;dhcp_server?:string};
  infrastructure?:{observed?:{gateway?:string;dhcp_server?:string};radios?:Record<string,string[]>};
  days:string[]; start:string; end:string; from_at:string|null; to_at:string|null; current:boolean;
  inventory:Record<string,ReportDevice>; changes:ReportChange[]|null;
  coverage:Record<string,{name:string;subnets:string;sources:Record<string,number|null>;missing?:string[]}>;
  findings:{kind:string;key:string;value:string;sources:string[];id:string;recognized:boolean}[];
}
function downloadInventoryCsv(name:string,rows:string[][]) {
  const csv=rows.map(row=>row.map(raw=>{
    const value=/^\s*[=+@-]|^[\t\r\n]/.test(raw) ? "'"+raw : raw;
    return '"'+value.replaceAll('"','""')+'"';
  }).join(",")).join("\r\n");
  downloadFile("\uFEFF"+csv,"text/csv;charset=utf-8",name);
}
function reportText(m:TopologyMessages,key:string):string {
  const text=(m.insights as Record<string,unknown>)[key];
  return typeof text==="string" ? text : key;
}
/** What changed between two days, the gravest first; a kind this version does not know comes last. */
const reportKinds = ["incident", "absence", "gateway_mac", "shared_ip", "unknown_radio", "new_device", "ip", "ap", "router", "visibility"];

/** A day written YYYY-MM-DD, as the reader writes it: "dim. 27 décembre". */
function reportDay(language:string,day:string) {
  return new Date(day+"T12:00:00Z").toLocaleDateString(language,{timeZone:"UTC",weekday:"short",day:"numeric",month:"long"});
}

/**
 * The comparison of two days of the inventory, a view of the Journal: the two days, what changed
 * between them by kind, what each router covers, and the findings to review.
 */
function inventoryReport(hass:TopologyHass,m:TopologyMessages,open:(key:string)=>void) {
  const fold=document.createElement("details"), title=document.createElement("summary"), body=document.createElement("div");
  fold.className="inventory-report";title.textContent=m.insights.report;
  fold.append(title,body);
  let generation=0,start:string|undefined,end:string|undefined;
  const paragraph=(parent:HTMLElement,text:string)=>{const p=document.createElement("p");p.textContent=text;parent.append(p);return p;};
  const time=(stamp:string|number)=>formatTopologyMoment(hass.language,new Date(stamp).getTime());
  // The record of an equipment is no source: only what sees the device is named.
  const sourceNames=(sources:string[])=>[...new Set(sources.filter(source=>source!=="topology").map(source=>evidenceLabel(m,hass,source)))].join(", ");
  /** A part that folds, with its count when it has one: a long one waits folded, so that the others stay in view. */
  const subsection=(text:string,count?:number,unfolded=false)=>{
    const section=document.createElement("details"),heading=document.createElement("summary");
    heading.textContent=text;
    if(count!==undefined){const total=document.createElement("small");total.textContent=count.toLocaleString(hass.language);heading.append(" ",total);}
    section.open=unfolded;
    section.append(heading);body.append(section);return section;
  };
  /** One device of a list: its name, which opens it, what is said of it, then who says it. */
  const line=(list:HTMLElement,name:string,key:string,said:string,sources:string)=>{
    const li=document.createElement("li"),subject=inventoryButton(listedName(name),()=>open(key));
    subject.className="report-name";
    li.append(subject);
    if(said){const text=document.createElement("span");text.textContent=said;li.append(text);}
    if(sources){const by=document.createElement("small");by.textContent=sources;li.append(by);}
    list.append(li);
    return li;
  };
  /** What a change says: the sources that no longer see a device, else what is no longer known of it; or what was and what is. */
  const said=(change:ReportChange)=>change.kind==="visibility"
    ? change.before ? fillText(m.insights.lost_to,{sources:sourceNames(change.before.split(", "))})
      : (change.gone ?? []).map(field=>field==="status" ? m.silent.group : m.insights.gone[field]).join(" · ")
    : [change.before,change.after].filter(Boolean).map(listedName).join(" → ");
  async function load(review?:{id:string;recognized:boolean}) {
    const current=++generation;
    body.inert=true;
    try {
      const report=await hass.callWS<DailyInventory>({type:"ha_network_center/inventory_report",start,end,review});
      const changes=report.changes ?? [];
      await learnIntegrationNames(hass,m,[...[...changes,...report.findings ?? []].flatMap(item=>item.sources),
        ...changes.filter(change=>change.kind==="visibility").flatMap(change=>change.before.split(", ")),
        ...Object.values(report.coverage ?? {}).flatMap(network=>Object.keys(network.sources))].map(source=>evidenceKey(hass,source)));
      if (current!==generation || !fold.isConnected) return;
      body.replaceChildren();
      const days=document.createElement("div");
      days.className="report-days";
      for (const [label,value,isStart] of [[m.insights.from,report.start,true],[m.insights.to,report.end,false]] as const) {
        const wrapper=document.createElement("label"),select=document.createElement("select");
        for (const day of [...new Set([value,...report.days])].sort()) {
          const option=document.createElement("option");option.value=day;option.textContent=reportDay(hass.language,day);
          option.selected=day===value;select.append(option);
        }
        wrapper.append(label+" ",select);days.append(wrapper);
        select.onchange=()=>{
          start=isStart?select.value:report.start;end=isStart?report.end:select.value;
          if(start>end){if(isStart)end=start;else start=end;}
          void load();
        };
      }
      days.append(inventoryButton(m.insights.yesterday,()=>{start=end=undefined;void load();}));
      const read=document.createElement("small");
      read.textContent=[report.from_at,report.to_at].map(at=>at?time(at):m.insights.no_sample).join(" → ");
      days.append(read);
      body.append(days);
      const exports=document.createElement("div");
      exports.className="report-exports";
      if (report.changes===null) paragraph(body,m.insights.incomplete);
      else {
        if(!changes.length) paragraph(body,m.insights.no_change);
        const kinds=[...new Set([...reportKinds,...changes.map(change=>change.kind)])];
        for (const kind of kinds) {
          const found=changes.filter(change=>change.kind===kind);
          if(!found.length) continue;
          const list=document.createElement("ul");
          for(const change of found) line(list,change.name,change.key,said(change),change.kind==="visibility" ? "" : sourceNames(change.sources));
          subsection(reportText(m,kind),found.length,found.length<=10).append(list);
        }
        exports.append(inventoryButton(m.insights.csv_changes,()=>downloadInventoryCsv("inventory-changes-"+report.end+".csv",[
          [m.inventory.title,m.changes.title,m.insights.from,m.insights.to,m.sources],
          ...changes.map(c=>[c.name,reportText(m,c.kind),c.kind==="visibility" ? said(c) : c.before,c.after,sourceNames(c.sources)])])));
      }
      if (report.live_host || report.infrastructure) {
        const section=subsection(m.patterns.host);
        const host=report.live_host ?? report.infrastructure?.observed;
        for (const key of ["gateway","dhcp_server"] as const) {
          const by=document.createElement("small");
          by.textContent=evidenceLabel(m,hass,"NetworkManager");
          paragraph(section,m.patterns[key]+" · "+(host?.[key] ?? m.on_demand.unavailable)).append(" ",by);
        }
        for (const [ssid,radios] of Object.entries(report.infrastructure?.radios ?? {}))
          paragraph(section,fillText(m.patterns.radios, {ssid, count: radios.length.toLocaleString(hass.language)}));
      }
      if (!report.to_at) return;
      const scope=subsection(m.insights.coverage);
      paragraph(scope,m.insights.limits);
      for (const network of Object.values(report.coverage)) {
        const name=document.createElement("strong");
        name.textContent=network.name;
        const heading=paragraph(scope,"");
        heading.append(name,...(network.subnets ? [" · "+network.subnets] : []));
        const list=document.createElement("ul");
        const sources=Object.entries(network.sources).map(([source,stamp])=>
          evidenceLabel(m,hass,source)+" · "+(stamp===null?m.insights.cached:time(stamp*1000))+(network.missing?.includes(source)?" · "+m.insights.visibility:""));
        for (const text of sources.length ? sources : [m.insights.no_source]) {
          const li=document.createElement("li");li.textContent=text;list.append(li);
        }
        scope.append(list);
      }
      // Without a finding the part is left out, like a kind of change nothing happened of.
      if(report.findings.length) {
        const issues=subsection(m.insights.findings,report.findings.length);
        const list=document.createElement("ul");
        for(const f of report.findings) {
          const li=line(list,report.inventory[f.key]?.name ?? f.key,f.key,[reportText(m,f.kind),listedName(f.value)].filter(Boolean).join(" · "),sourceNames(f.sources));
          if(report.current)li.append(inventoryButton(f.recognized?m.insights.reopen:m.insights.recognize,
            ()=>void load({id:f.id,recognized:!f.recognized})));
        }
        issues.append(list);
      }
      exports.append(inventoryButton(m.insights.csv_inventory,()=>downloadInventoryCsv("inventory-"+report.end+".csv",[
        [m.inventory.title,"IP",m.network_router,m.inventory.access_point,m.sources,m.hardware_model],
        ...Object.values(report.inventory).map(d=>[d.name,d.ips.join(", "),report.inventory[d.router ?? ""]?.name ?? "",
          report.inventory[d.ap ?? ""]?.name ?? "",sourceNames(d.sources),d.identity.map(f=>f.value).join(", ")])])));
      body.append(exports);
    } catch {if(current===generation){body.replaceChildren(m.inventory.failed," ",inventoryButton(m.panel_tasks.retry,()=>void load()));}}
    finally {if(current===generation)body.inert=false;}
  }
  fold.ontoggle=()=>{if(fold.open)void load();else generation++;};
  return fold;
}

/** The identity an administrator types for a device, folded under its record, and whether something typed there waits to be saved. */
interface IdentityBlock {element: HTMLElement; waiting: () => boolean}

function inventoryIdentity(hass:TopologyHass,m:TopologyMessages,key:string): IdentityBlock {
  const fold=document.createElement("details"),heading=document.createElement("summary"),body=document.createElement("div");
  fold.className="inventory-identity";heading.textContent=m.insights.identity;fold.append(heading,body);
  type Field="type"|"manufacturer"|"model";
  type Profile=Partial<Record<Field,string>>;
  // Whether something typed waits to be saved: the block folded and unfolded again keeps it.
  let waiting=()=>false;
  fold.ontoggle=async()=>{
    if(!fold.open || waiting())return;
    try {
      const data=await hass.callWS<{profile:Profile;candidates:{field:Field;value:string;sources:string[]}[];facts:{field:string;value:string;source:string;report?:string;at?:number}[];read_at:string;
        router:string|null;ap:string|null;band:number|null;link:string|null;observations:Record<string,number>}>({
        type:"ha_network_center/inventory_identity",key});
      await learnIntegrationNames(hass,m,[...data.facts.map(f=>f.source),...Object.keys(data.observations),...data.candidates.flatMap(item=>item.sources)]);
      if(!fold.isConnected)return;
      const lines=[m.insights.read+" · "+formatTopologyMoment(hass.language,new Date(data.read_at).getTime()),
        ...data.facts.map(f=>[reportText(m,f.field),f.value,originLabel(m,hass,f.source),f.report,f.at ? formatTopologyMoment(hass.language,f.at*1000):null].filter(Boolean).join(" · ")),
        m.network_router+" · "+(data.router ?? m.unknown)];
      if(data.link==="wifi" || data.ap || data.band) lines.push(m.inventory.access_point+" · "+(data.ap ?? m.unknown_access_point),
        m.wifi_band+" · "+(data.band?data.band.toLocaleString(hass.language)+" GHz":m.unknown));
      for(const [source,stamp] of Object.entries(data.observations))lines.push(originLabel(m,hass,source)+" · "+formatTopologyMoment(hass.language,stamp*1000));
      body.replaceChildren(...lines.map(text=>{const p=document.createElement("p");p.textContent=text;return p;}));
      const form=document.createElement("form"),title=document.createElement("h4"),help=document.createElement("p");
      title.textContent=m.on_demand.assisted;
      help.textContent=m.on_demand.instruction;
      form.append(title,help);
      const edits:Partial<Record<Field,HTMLInputElement>>={};
      let saved=data.profile ?? {};
      for (const field of ["manufacturer","model","type"] as const) {
        const label=document.createElement("label"),input=document.createElement("input"),group=document.createElement("p");
        label.textContent=reportText(m,field)+" ";
        input.maxLength=160;
        input.value=saved[field] ?? "";
        edits[field]=input;
        label.append(input);
        group.append(label);
        for (const item of (data.candidates ?? []).filter(c=>c.field===field)) {
          const choice=document.createElement("button");
          choice.type="button";
          choice.textContent=item.value+" · "+item.sources.map(o=>originLabel(m,hass,o)).join(", ");
          choice.onclick=()=>{input.value=item.value;input.focus();};
          group.append(" ",choice);
        }
        form.append(group);
      }
      const save=document.createElement("button"),feedback=document.createElement("p");
      save.type="submit";save.textContent=m.record.save_identity;feedback.setAttribute("role","status");
      form.append(save,feedback);body.prepend(form);
      const fields=Object.entries(edits) as [Field,HTMLInputElement][];
      waiting=()=>fields.some(([field,input])=>input.value.trim()!==(saved[field] ?? ""));
      const send=async()=>{
        const profile=Object.fromEntries(fields.map(([field,input])=>[field,input.value.trim()]));
        saved=(await hass.callWS<{profile:Profile}>({type:"ha_network_center/inventory_identity",key,profile,expected:saved})).profile;
      };
      form.onsubmit=async event=>{
        event.preventDefault();
        if (save.disabled) return;
        save.disabled=true;
        try {
          let said=m.supervision_saved;
          try {await send();} catch(error) {
            if(requestErrorCode(error)!=="stale")throw error;
            // The device changed since the block was read. The answer goes once more when nobody saved another
            // identity; else the fields left alone take the one saved, and the reader decides.
            const former=saved;
            saved=(await hass.callWS<{profile:Profile}>({type:"ha_network_center/inventory_identity",key})).profile ?? {};
            for(const [field,input] of fields)if(input.value.trim()===(former[field] ?? ""))input.value=saved[field] ?? "";
            if(fields.some(([field])=>(former[field] ?? "")!==(saved[field] ?? "")))said=m.record.conflict_text;
            else await send();
          }
          feedback.textContent=said;
        } catch(error) {
          console.warn("[ha_network_center] An assisted identity was not saved: code=%s",requestErrorCode(error));
          feedback.textContent=m.setting_save_failed;
        }
        finally {save.disabled=false;}
      };
    } catch {body.textContent=m.inventory.failed;}
  };
  return {element:fold,waiting:()=>waiting()};
}
