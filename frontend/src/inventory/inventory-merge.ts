interface EquipmentMergePreview {
  token:string; ready:boolean; conflicts:Record<string,[unknown,unknown]>;
  rule_scopes?:string[]; moved:string[]; services:string[]; retired_entities:string[];
}

interface MergeFormCatalog {
  node: Record<string,string>;
  rule: Record<string,string>;
  values: Record<string,string>;
}
declare const mergeFormCatalogs: Record<string,MergeFormCatalog>;

/** The sources of a record by the name their field carries in the equipment form, each once. */
function sourceFieldNames(language:string|undefined, fields:unknown[]) {
  const catalog=mergeFormCatalogs[topologyCatalogLanguage(topologyLocale(language).language) ?? "en"] ?? mergeFormCatalogs.en;
  // The tracker adopted with a record's device has no field of its own in the form: it reads as the router tracker.
  const label=(field:string) => catalog.node[field==="inventory_tracker" ? "router_tracker" : field] ?? field;
  return [...new Set(fields.map(field => label(String(field))))];
}

function mergePresentation(language:string|undefined, m:TopologyMessages) {
  const locale=topologyLocale(language).language;
  const catalog=mergeFormCatalogs[topologyCatalogLanguage(locale) ?? "en"];
  const fields:Record<string,string>={...catalog.node,...m.merge_fields,hostname:m.insights.hostname,
    wifi_radios:m.radios.title,wifi_networks:m.wifi_networks.title_many,mesh_role:m.radios.mesh_role,backhaul:m.radios.backhaul,...m.ports.fields,...m.plan.fields,
    device_alert_rule:m.quality.rules+" · "+m.inventory.device,network_alert_rule:m.quality.rules+" · "+m.alert_rules.kinds.network};
  const ruleFields:Record<string,string>={...catalog.rule,minutes:m.merge_fields.absence_alert_minutes};
  const numbers=new Intl.NumberFormat(locale);
  function value(field:string, raw:unknown):string {
    if (typeof raw==="boolean") return raw ? m.enabled : m.panel_tasks.off;
    if (typeof raw==="number") return numbers.format(raw);
    if (raw==null) return m.unknown;
    if ((field==="device_alert_rule" || field==="network_alert_rule") && typeof raw==="object") {
      return Object.entries(raw).map(([key,v])=>(ruleFields[key] ?? m.unknown)+" · "+value(key,v)).join(", ");
    }
    // The radios of a record: one line per radio, its band, its standard and its networks.
    if (field==="wifi_radios" && Array.isArray(raw)) {
      return (raw as WifiRadio[]).map(radio=>[radio.band_ghz==null ? m.radios.band_unknown : bandText(locale,radio.band_ghz),
        radio.standard ? m.radios.standards[radio.standard] : "",
        radio.networks.map(network=>network.ssid ?? network.bssid ?? "").filter(Boolean).join(", ")].filter(Boolean).join(" · ")).join(" ; ");
    }
    // Address ranges: each as its two addresses.
    if (field==="wifi_networks" && Array.isArray(raw)) return (raw as Pick<WifiNetworkUse,"ssid"|"purpose"|"label">[])
      .map(network=>network.ssid+" ("+(networkUseText(m,network)||m.radios.unspecified)+")").join(" ; ");
    if (field==="dhcp_range" && Array.isArray(raw)) return raw.join(" – ");
    if (field==="static_ranges" && Array.isArray(raw)) return (raw as string[][]).map(span=>span.join(" – ")).join(" ; ");
    const text=String(raw);
    if (field==="ip_assignment") return (m.plan.assignments as Record<string,string>)[text] ?? text;
    if (field==="mesh_role") return (m.radios.mesh_roles as Record<string,string>)[text] ?? text;
    if (field==="backhaul") return (m.radios.backhauls as Record<string,string>)[text] ?? text;
    if (["node_type","link","state_source","importance","kuma_mode"].includes(field)) return catalog.values[text] ?? text;
    return text;
  }
  return {fields,ruleFields,value};
}

function inventoryButton(label:string, action:()=>void) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  button.onclick = action;
  return button;
}

/**
 * Merging two records, in two steps within one dialog: choose the record to absorb, then
 * read what the merge does. Each difference is an explicit choice with no default; what
 * is carried over without a choice is listed before the button. A device that is not yet
 * configured is attached as a report instead of being merged. `rows` gives the inventory read
 * last; `decide` sends an answer made on the two devices it is given, as this window shows them.
 */
function compareInventoryEquipment(host:Node, hass:TopologyHass, m:TopologyMessages,
    kept:InventoryRow, rows:()=>InventoryRow[], decide:(decision:Record<string,unknown>,shown:InventoryRow[])=>Promise<string|undefined>, onComplete:()=>void) {
  const labels=mergePresentation(hass.language,m);
  const g=m.merge_dialog;
  const language=hass.language;
  const plural=(count:number, forms:PluralForms)=>
    fillText(pluralText(forms, language, count), {count: count.toLocaleString(language)});
  const shell=new DialogShell("inventory-compare",m.record.close);
  shell.dialog.setAttribute("aria-label",m.workflow.compare);
  let selection=0;
  const side=(caption:string, row:InventoryRow, chosen:boolean)=>{
    const box=document.createElement("div");
    box.className="nc-merge-side";
    box.toggleAttribute("data-kept",chosen);
    const small=document.createElement("small");
    small.textContent=caption;
    const name=document.createElement("strong");
    name.textContent=row.name;
    const detail=document.createElement("small");
    const sources=row.sources.length+(row.providers?.length ?? 0);
    detail.textContent=[row.ips[0] ?? "",plural(sources,pluralForms(g, "sources"))].filter(Boolean).join(" · ");
    box.append(small,name,detail);
    return box;
  };
  // A configured record can be merged; a device nobody answered about yet can be attached.
  const eligible=(row:InventoryRow)=>Boolean(row.node || (row.device && !row.conflict && !row.report_review && row.policy==="review"))
    && row.key!==kept.key && row.policy!=="ignore";
  function search() {
    selection++;
    shell.clearBanner();
    shell.setHeader({icon:"mdi:call-merge",title:g.title,subtitle:fillText(g.choose, {kept: kept.name})});
    const input=document.createElement("input");
    input.type="search";
    input.placeholder=m.find_a_device;
    input.setAttribute("aria-label",m.find_a_device);
    const list=document.createElement("div");
    list.className="nc-menu-list";
    const filter=()=>{
      const term=input.value.toLocaleLowerCase(language);
      const matches=rows().filter(row=>eligible(row) && row.name.toLocaleLowerCase(language).includes(term));
      list.replaceChildren(...matches.map(row=>{
        const button=document.createElement("button");
        button.type="button";
        button.className="nc-menu-item";
        button.textContent=row.name;
        button.onclick=()=>choose(row);
        return button;
      }));
      if (!matches.length) list.textContent=m.workflow.empty;
    };
    input.oninput=filter;
    filter();
    shell.body.replaceChildren(input,list);
    shell.setActions([{label:m.placement.close,kind:"secondary",onClick:()=>shell.requestClose()}]);
    input.focus();
  }
  function choose(candidate:InventoryRow) {
    console.debug("[ha_network_center] Opened an equipment comparison");
    const selected=++selection;
    const back:ShellAction={label:m.panel_tasks.choose_another,kind:"quiet",onClick:()=>{
      console.debug("[ha_network_center] Returned to the equipment comparison search");
      search();
    }};
    // A device that is not configured joins the record as a report: nothing is merged.
    if (!candidate.node) {
      shell.setHeader({icon:"mdi:link-variant",title:g.attach_title,
        subtitle:fillText(g.attach_text, {name: candidate.name, kept: kept.name})});
      const sides=document.createElement("div");
      sides.className="nc-merge-sides";
      sides.append(side(g.kept,kept,true),side(g.reported,candidate,false));
      const evidence=document.createElement("p");
      evidence.className="nc-field-help";
      evidence.textContent=[...(candidate.providers ?? []),...candidate.macs.map(macLabel)].join(", ");
      shell.body.replaceChildren(sides,evidence);
      shell.setActions([back,{label:m.workflow.same+" "+kept.name,kind:"primary",onClick:async()=>{
        shell.setBusy(true);
        // The answer gives the inventory back: there is nothing left to read after it.
        const code=await decide({report_action:"attach",owner:kept.key,key:candidate.key},[kept,candidate]);
        shell.setBusy(false);
        if (code===undefined) {
          console.info("[ha_network_center] Attached a device as a report from the merge dialog");
          shell.dialog.close();
          return;
        }
        console.warn("[ha_network_center] Attaching a report from the merge dialog failed: code=%s", code);
        if (code!=="inventory_changed") { shell.showBanner("critical",m.record.failed_title,m.inventory.failed); return; }
        // One of the two changed since it was shown: they are shown as they are now, and the reader answers again.
        const now=rows().find(row=>row.key===candidate.key);
        kept=rows().find(row=>row.key===kept.key) ?? kept;
        if (now && eligible(now)) choose(now); else search();
        shell.showBanner("warning",m.record.conflict_title,m.record.conflict_text);
      }}]);
      return;
    }
    const choices:Record<string,string>={};
    let seq=0;
    const command=()=>({type:"ha_network_center/merge_equipment",keep:kept.key,remove:candidate.key,choices:{...choices}});
    shell.setHeader({icon:"mdi:call-merge",title:g.title,
      subtitle:fillText(g.subtitle, {removed: candidate.name, kept: kept.name})});
    // The differences in view: a choice holds while the values it was made on do.
    let shown:EquipmentMergePreview["conflicts"]={};
    /** The two records changed under the confirmation: they are shown as they are now, with the choices that still hold. */
    async function changed() {
      const now=(await hass.callWS<EquipmentMergePreview>({...command(),choices:{}})).conflicts;
      for (const field of Object.keys(choices)) if (JSON.stringify(now[field])!==JSON.stringify(shown[field])) delete choices[field];
      if (await preview()) shell.showBanner("warning",m.record.conflict_title,m.record.conflict_text);
    }
    /** Draws what the merge does; resolves with true once it is in view. */
    async function preview() {
      const current=++seq;
      shell.setBusy(true);
      try {
        const plan=await hass.callWS<EquipmentMergePreview>(command());
        if (!shell.open || selected!==selection || current!==seq) return;
        shell.clearBanner();
        const sides=document.createElement("div");
        sides.className="nc-merge-sides";
        sides.append(side(g.kept,kept,true),side(g.removed,candidate,false));
        const parts:HTMLElement[]=[sides];
        shown=plan.conflicts;
        const conflicts=Object.entries(plan.conflicts);
        const open=conflicts.filter(([field])=>!choices[field]).length;
        if (conflicts.length) {
          const heading=document.createElement("h3");
          heading.className="nc-section-title";
          heading.textContent=plural(conflicts.length,pluralForms(g, "differences"));
          parts.push(heading);
        }
        for (const [field,values] of conflicts) {
          const group=document.createElement("fieldset");
          group.className="nc-choices nc-merge-choice";
          const legend=document.createElement("legend");
          legend.textContent=labels.fields[field] ?? m.unknown;
          group.append(legend);
          for (const [index,sideName] of ["primary","secondary"].entries()) {
            const value=values[index];
            const named=["parent_id","assigned_router_id","tracker_router_id"].includes(field)
              ? rows().find(row=>row.key===value)?.name : undefined;
            const label=document.createElement("label");
            const input=document.createElement("input");
            input.type="radio";
            input.name="merge-"+field;
            input.value=sideName;
            input.checked=choices[field]===sideName;
            input.onchange=()=>{ choices[field]=sideName; void preview(); };
            const text=document.createElement("span");
            text.className="nc-choice-text";
            const shown=document.createElement("span");
            shown.textContent=named ?? labels.value(field,value);
            const origin=document.createElement("small");
            origin.textContent=index ? g.removed_side : g.kept_side;
            text.append(shown,origin);
            label.append(input,text);
            const box=document.createElement("div");
            box.className="nc-choice";
            box.append(label);
            group.append(box);
          }
          parts.push(group);
        }
        // Carried over without a choice: alert scopes, connections, services and entities.
        const carried=document.createElement("ul");
        carried.className="nc-merge-carried";
        const item=(text:string)=>{ const li=document.createElement("li"); li.textContent=text; carried.append(li); };
        if (plan.rule_scopes?.length) item(m.quality.rules+" · "+plan.rule_scopes.map(scope=>scope==="device" ? m.inventory.device : m.alert_rules.kinds.network).join(", "));
        for (const [label,items] of [[m.workflow.redirect,plan.moved],[m.service_monitors,plan.services],
            [m.workflow.retire,plan.retired_entities]] as const) if (items.length) item(label+" · "+items.join(", "));
        item(g.history);
        const carriedTitle=document.createElement("h3");
        carriedTitle.className="nc-section-title";
        carriedTitle.textContent=g.carried;
        parts.push(carriedTitle,carried);
        shell.body.replaceChildren(...parts);
        shell.setActions([back,{label:m.workflow.merge,kind:"primary",disabled:!plan.ready,onClick:async()=>{
          shell.setBusy(true);
          try {
            await hass.callWS({...command(),confirmation:plan.token});
            console.info("[ha_network_center] Merged two configured records: choices=%d",Object.keys(choices).length);
            shell.dialog.close(); onComplete();
          } catch (error) {
            console.warn("[ha_network_center] Merging two configured records failed: code=%s", requestErrorCode(error));
            if (requestErrorCode(error)==="inventory_changed") { await changed().catch(()=>preview()); return; }
            shell.showBanner("critical",m.record.failed_title,m.inventory.failed,{label:m.record.retry,onClick:()=>void preview()});
          } finally { shell.setBusy(false); }
        }}],open ? plural(open,pluralForms(g, "open")) : g.note);
        return true;
      } catch (error) {
        if (selected===selection && current===seq) {
          console.warn("[ha_network_center] Merge preview failed: code=%s", requestErrorCode(error));
          shell.showBanner("critical",m.record.failed_title,m.inventory.failed,{label:m.record.retry,onClick:()=>void preview()});
        }
      } finally { if (selected===selection && current===seq) shell.setBusy(false); }
    }
    shell.body.replaceChildren(document.createTextNode(m.loading));
    shell.setActions([back]);
    void preview();
  }
  shell.onClosed=()=>shell.dialog.remove();
  search();
  shell.show(host);
}
