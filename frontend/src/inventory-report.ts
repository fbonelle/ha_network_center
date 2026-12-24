// Daily observations come from explicit or scheduled discovery, independently of panel visits.
interface ReportDevice {
  name:string; ips:string[]; sources:string[]; router:string|null; ap:string|null;
  status:string|null; identity:{field:string;value:string;source:string}[];
}
interface ReportChange {kind:string; key:string; name:string; before:string; after:string; sources:string[]}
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
  const url=URL.createObjectURL(new Blob(["\uFEFF",csv],{type:"text/csv;charset=utf-8"}));
  const a=document.createElement("a"); a.href=url; a.download=name; a.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}
function reportText(m:TopologyMessages,key:string) {
  return m.insights[key as keyof typeof m.insights] ?? key;
}
function inventoryReport(hass:TopologyHass,m:TopologyMessages,open:(key:string)=>void) {
  const fold=document.createElement("details"), title=document.createElement("summary"), body=document.createElement("div");
  fold.className="inventory-report";title.textContent=m.insights.report;
  fold.append(title,body);
  let generation=0,start:string|undefined,end:string|undefined;
  const paragraph=(parent:HTMLElement,text:string)=>{const p=document.createElement("p");p.textContent=text;parent.append(p);};
  const subsection=(text:string)=>{
    const section=document.createElement("details"),heading=document.createElement("summary");
    heading.textContent=text;section.append(heading);body.append(section);return section;
  };
  const time=(stamp:string|number)=>new Date(stamp).toLocaleString(hass.language,{timeZone:hass.config?.time_zone});
  async function load(review?:{id:string;recognized:boolean}) {
    const current=++generation;
    body.inert=true;
    try {
      const report=await hass.callWS<DailyInventory>({type:"ha_network_center/inventory_report",start,end,review});
      await learnIntegrationNames(hass,m,[...report.changes ?? [],...report.findings ?? []].flatMap(item=>item.sources));
      if (current!==generation || !fold.isConnected) return;
      body.replaceChildren();
      for (const [label,value,isStart] of [[m.insights.from,report.start,true],[m.insights.to,report.end,false]] as const) {
        const wrapper=document.createElement("label"),select=document.createElement("select");
        for (const day of [...new Set([value,...report.days])].sort()) {
          const option=document.createElement("option");option.value=option.textContent=day;
          option.selected=day===value;select.append(option);
        }
        wrapper.append(label+" ",select);body.append(wrapper);
        select.onchange=()=>{
          start=isStart?select.value:report.start;end=isStart?report.end:select.value;
          if(start>end){if(isStart)end=start;else start=end;}
          void load();
        };
      }
      body.append(inventoryButton(m.insights.yesterday,()=>{start=end=undefined;void load();}));
      paragraph(body,[report.from_at,report.to_at].map(at=>at?time(at):m.insights.no_sample).join(" → "));
      if (report.changes===null) paragraph(body,m.insights.incomplete);
      else {
        const changes=report.changes;
        if(!changes.length) paragraph(body,m.insights.no_change);
        const list=document.createElement("ul");
        for(const c of changes) {
          const li=document.createElement("li");li.append(inventoryButton(c.name,()=>open(c.key)),
            " · "+[reportText(m,c.kind),[c.before,c.after].filter(Boolean).join(" → "),c.sources.map(o=>originLabel(m,hass,o)).join(", ")].filter(Boolean).join(" · "));
          list.append(li);
        }
        body.append(list,inventoryButton(m.insights.csv_changes,()=>downloadInventoryCsv("inventory-changes-"+report.end+".csv",[
          [m.inventory.title,m.changes.title,m.insights.from,m.insights.to,m.sources],
          ...changes.map(c=>[c.name,reportText(m,c.kind),c.before,c.after,c.sources.map(o=>originLabel(m,hass,o)).join(", ")])])));
      }
      if (report.live_host || report.infrastructure) {
        const section=subsection(m.patterns.host);
        const host=report.live_host ?? report.infrastructure?.observed;
        for (const key of ["gateway","dhcp_server"] as const) paragraph(section,m.patterns[key]+" · "+(host?.[key] ?? m.on_demand.unavailable));
        for (const [ssid,radios] of Object.entries(report.infrastructure?.radios ?? {}))
          paragraph(section,m.patterns.radios.replace("{ssid}",ssid).replace("{count}",radios.length.toLocaleString(hass.language)));
      }
      if (!report.to_at) return;
      const scope=subsection(m.insights.coverage);
      paragraph(scope,m.insights.limits);
      for (const network of Object.values(report.coverage)) {
        const sources=Object.entries(network.sources).map(([source,stamp])=>
          source+" · "+(stamp===null?m.insights.cached:time(stamp*1000))+(network.missing?.includes(source)?" · "+m.insights.visibility:""));
        paragraph(scope,[network.name,network.subnets,...(sources.length?sources:[m.insights.no_source])].filter(Boolean).join(" · "));
      }
      const issues=subsection(m.insights.findings+" ("+report.findings.length+")");
      if(!report.findings.length) paragraph(issues,m.insights.no_change);
      for(const f of report.findings) {
        const p=document.createElement("p");p.append(inventoryButton(report.inventory[f.key]?.name ?? f.key,()=>open(f.key)),
          " · "+[reportText(m,f.kind),f.value,f.sources.map(o=>originLabel(m,hass,o)).join(", ")].filter(Boolean).join(" · "));
        if(report.current)p.append(" ",inventoryButton(f.recognized?m.insights.reopen:m.insights.recognize,
          ()=>void load({id:f.id,recognized:!f.recognized})));
        issues.append(p);
      }
      body.append(inventoryButton(m.insights.csv_inventory,()=>downloadInventoryCsv("inventory-"+report.end+".csv",[
        [m.inventory.title,"IP",m.network_router,m.inventory.access_point,m.sources,m.hardware_model],
        ...Object.values(report.inventory).map(d=>[d.name,d.ips.join(", "),report.inventory[d.router ?? ""]?.name ?? "",
          report.inventory[d.ap ?? ""]?.name ?? "",d.sources.join(", "),d.identity.map(f=>f.value).join(", ")])])));
    } catch {if(current===generation){body.replaceChildren(m.inventory.failed," ",inventoryButton(m.panel_tasks.retry,()=>void load()));}}
    finally {if(current===generation)body.inert=false;}
  }
  fold.ontoggle=()=>{if(fold.open)void load();else generation++;};
  return fold;
}

function inventoryIdentity(hass:TopologyHass,m:TopologyMessages,key:string) {
  const fold=document.createElement("details"),heading=document.createElement("summary"),body=document.createElement("div");
  fold.className="inventory-identity";heading.textContent=m.insights.identity;fold.append(heading,body);
  fold.ontoggle=async()=>{
    if(!fold.open)return;
    try {
      type Field="type"|"manufacturer"|"model";
      type Profile=Partial<Record<Field,string>>;
      const data=await hass.callWS<{profile:Profile;candidates:{field:Field;value:string;sources:string[]}[];facts:{field:string;value:string;source:string;report?:string;at?:number}[];read_at:string;
        router:string|null;ap:string|null;band:number|null;link:string|null;observations:Record<string,number>}>({
        type:"ha_network_center/inventory_identity",key});
      await learnIntegrationNames(hass,m,[...data.facts.map(f=>f.source),...Object.keys(data.observations),...data.candidates.flatMap(item=>item.sources)]);
      if(!fold.isConnected)return;
      const lines=[m.insights.read+" · "+new Date(data.read_at).toLocaleString(hass.language,{timeZone:hass.config?.time_zone}),
        ...data.facts.map(f=>[reportText(m,f.field),f.value,originLabel(m,hass,f.source),f.report,f.at ? new Date(f.at*1000).toLocaleString(hass.language):null].filter(Boolean).join(" · ")),
        m.network_router+" · "+(data.router ?? m.unknown)];
      if(data.link==="wifi" || data.ap || data.band) lines.push(m.inventory.access_point+" · "+(data.ap ?? m.unknown_access_point),
        m.wifi_band+" · "+(data.band?data.band.toLocaleString(hass.language)+" GHz":m.unknown));
      for(const [source,stamp] of Object.entries(data.observations))lines.push(originLabel(m,hass,source)+" · "+new Date(stamp*1000).toLocaleString(hass.language));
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
      save.type="submit";save.textContent=m.supervision_save;feedback.setAttribute("role","status");
      form.append(save,feedback);body.prepend(form);
      form.onsubmit=async event=>{
        event.preventDefault();
        if (save.disabled) return;
        save.disabled=true;
        const profile=Object.fromEntries(Object.entries(edits).map(([field,input])=>[field,input.value.trim()]));
        try {
          const result=await hass.callWS<{profile:Profile}>({type:"ha_network_center/inventory_identity",key,profile,expected:saved});
          saved=result.profile;
          feedback.textContent=m.supervision_saved;
        } catch {feedback.textContent=m.setting_save_failed;}
        finally {save.disabled=false;}
      };
    } catch {body.textContent=m.inventory.failed;}
  };
  return fold;
}
