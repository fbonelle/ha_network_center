/** A single read-only inspector. Recorder owns the timeline and its retention. */
class EquipmentDiagnostic {
  readonly element = document.createElement("details");
  private label = document.createElement("summary");
  private present = document.createElement("div");
  private heading = document.createElement("h4");
  private status = document.createElement("p");
  private list = document.createElement("ol");
  private context?: {node:TopologyNode; detail:NodeDetails; event?:string|null; messages:TopologyMessages};
  private run = document.createElement("button");
  private results = document.createElement("div");
  private runId = 0;
  private request = 0;
  private factsKey = "";
  constructor(private hass:()=>TopologyHass|undefined) {
    this.element.className="equipment-diagnostic diagnostic-fold";
    this.status.setAttribute("role","status");
    this.run.type="button";
    this.run.onclick=()=>void this.diagnose();
    this.results.setAttribute("role","status");
    this.element.append(this.label,this.run,this.results,this.present,this.heading,this.status,this.list);
    this.element.ontoggle=()=>{
      if (this.element.open) void this.load();
      else this.request++;
    };
  }
  reset() {
    this.request++;
    this.element.open=false;
    this.runId++;
    this.run.disabled=false;
    this.results.replaceChildren();
    this.context=undefined;
    this.factsKey="";
    this.list.replaceChildren();
  }
  update(node:TopologyNode,detail:NodeDetails|undefined,snapshot:Snapshot,m:TopologyMessages) {
    const prior=this.context;
    this.element.hidden=!detail;
    if (!detail) return;
    if (prior?.node.node_id !== node.node_id) {
      this.runId++;
      this.run.disabled=false;
      this.results.replaceChildren();
    }
    this.run.textContent=m.on_demand.run;
    this.context={node,detail,event:snapshot.change_entity_id,messages:m};
    this.label.textContent=m.diagnosis.title;
    this.heading.textContent=m.diagnosis.history;
    const sources = detail.diagnostic_sources ?? {};
    // Facts read in three groups: the state, the path and its sources, the alerts.
    type Group="state"|"path"|"alerts";
    const facts: {group:Group;name:string;value:string;entity?:string}[]=[];
    let group:Group="state";
    const fact=(name:string,value:string,entity?:string)=>{
      facts.push({group,name,value,entity});
    };
    const status=(s?:string)=>m.statuses[s as keyof typeof m.statuses] ?? m.unknown;
    fact(m.effective_status,status(node.effective_status));
    if (node.reason) fact(m.reason,m.reasons[node.reason as keyof typeof m.reasons] ?? node.reason);
    if (detail.last_evidence!=null) fact(m.last_evidence,this.formatTime(detail.last_evidence*1000));
    for (const incident of snapshot.incidents.filter(i=>i.cause===node.node_id || i.affected?.includes(node.node_id))) {
      const cause=snapshot.nodes.find(n=>n.node_id===incident.cause);
      fact(m.incidents,[cause?.name,incident.opened_at ? this.formatTime(incident.opened_at*1000) : ""].filter(Boolean).join(" · ") || m.unknown);
    }
    group="alerts";
    if (detail.absence_alert_minutes !== undefined) fact(m.diagnosis.absence_alert, detail.absence_alert_minutes
      ? detail.absence_alert_minutes.toLocaleString(this.hass()?.language,{style:"unit",unit:"minute"}) : m.panel_tasks.off);
    if (detail.alert_scope) fact(m.quality.rules, detail.alert_scope);
    const episode=node.absence;
    if (episode) {
      fact(m.diagnosis.absent_since,this.formatTime(episode.started*1000));
      if (episode.due!=null) fact(m.diagnosis.alert_due,this.formatTime(episode.due*1000));
      if (episode.notified!=null) fact(m.diagnosis.alert_sent,this.formatTime(episode.notified*1000));
    }
    if (detail.absence_alert_minutes && (episode?.waiting || (!episode && !snapshot.paused_since &&
        (node.reason==="insufficient_evidence" || (node.own_status==="sleeping" && !node.source))))) {
      fact(m.diagnosis.absence_alert,m.diagnosis.alert_wait);
    }
    group="path";
    const nodes = new Map(snapshot.nodes.map(item => [item.node_id, item]));
    const seen = new Set([node.node_id]);
    const path: string[] = [];
    let current = node;
    while (true) {
      const parentId = current.observed_wifi_parent_id || current.parent_id || current.network_router_id;
      if (!parentId || seen.has(parentId)) break;
      const parent = nodes.get(parentId);
      if (!parent) break;
      seen.add(parentId);
      const at = detail.hop_times?.[parentId];
      const evidence = at ? " · " + this.formatTime(at*1000) : "";
      path.push(parent.name + " · " + status(parent.effective_status) + evidence);
      current = parent;
    }
    const wan = snapshot.wan?.status;
    if (wan) {
      const at = detail.hop_times?.wan;
      path.push("Internet · " + (m.wan_status[wan as keyof typeof m.wan_status] ?? m.unknown) +
        (at ? " · " + this.formatTime(at*1000) : ""));
    }
    if (path.length) fact(m.diagnosis.path,path.join(" → "));
    if (detail.state_entity) fact(m.connectivity_source,detail.state_entity,detail.state_entity);
    // Without a presence entity of its own, the equipment's presence comes from its trackers.
    const trackers = detail.source_diagnostics?.trackers ?? [];
    if (!detail.state_entity && trackers.length) fact(m.connectivity_source, m.trackers.by_trackers);
    for (const service of node.services ?? []) {
      const quality = service.quality === "online" ? status("online") :
        m.source_quality[service.quality as keyof typeof m.source_quality] ?? m.unknown;
      const time = (sources[service.entity_id]?.at ?? NaN)*1000;
      fact(service.name, Number.isFinite(time) ? quality + " · " + this.formatTime(time) : quality, service.entity_id);
    }
    const key=JSON.stringify([facts,sources,trackers]);
    if (key!==this.factsKey) {
      this.factsKey=key;
      const paragraph=({name,value,entity}:{name:string;value:string;entity?:string})=>{
        const p=document.createElement("p"),strong=document.createElement("strong");
        strong.textContent=name;
        if (entity && this.hass()?.states?.[entity]) {
          const button = document.createElement("button");
          button.type = "button";
          button.textContent = value;
          button.onclick = () => button.dispatchEvent(new CustomEvent("hass-more-info", {
            detail: {entityId: entity}, bubbles: true, composed: true,
          }));
          p.append(strong, " · ", button);
          if (sources[entity]?.poll) {
            const refresh = document.createElement("button");
            refresh.type = "button";
            refresh.textContent = m.refresh;
            refresh.onclick = async () => {
              refresh.disabled = true;
              try {
                await this.hass()?.callWS({type:"call_service",domain:"homeassistant",service:"update_entity",
                  target:{entity_id:entity}});
              } catch {
                refresh.title = m.diagnosis.unavailable;
                refresh.textContent = m.panel_tasks.retry;
              } finally {
                refresh.disabled = false;
              }
            };
            p.append(" ",refresh);
          }
        } else p.append(strong, " · ", value);
        return p;
      };
      this.present.replaceChildren(...(["state","path","alerts"] as const).filter(name=>facts.some(item=>item.group===name)).map(name=>{
        const section=document.createElement("section"), heading=document.createElement("h5");
        section.className="diagnostic-group";
        heading.textContent=m.journal.groups[name];
        section.append(heading,...facts.filter(item=>item.group===name).map(paragraph));
        if (name==="path" && trackers.length) section.append(this.trackerTable(trackers,m));
        return section;
      }));
    }
    if (this.element.open && (prior?.node.node_id!==node.node_id || prior.detail.status_entity!==detail.status_entity ||
        prior.event!==snapshot.change_entity_id || prior.messages!==m)) void this.load();
  }
  /**
   * Every tracker read for the presence, as one table: its name, which opens the entity, and
   * its kind; what it says and when it reported; its part (it decides, it is in reserve, or it
   * is set aside because it is stale, unavailable or turned off).
   */
  private trackerTable(trackers:NonNullable<NonNullable<NodeDetails["source_diagnostics"]>["trackers"]>,m:TopologyMessages) {
    const t=m.trackers, qualities:Record<string,string>=t.qualities, hass=this.hass();
    const table=document.createElement("table"), caption=document.createElement("caption"), head=document.createElement("tr");
    table.className="diagnostic-trackers";
    caption.textContent=t.caption;
    for (const label of [t.col_tracker,t.col_says,t.col_role]) {
      const th=document.createElement("th");
      th.scope="col";
      th.textContent=label;
      head.append(th);
    }
    const body=document.createElement("tbody");
    for (const item of trackers) {
      const row=document.createElement("tr");
      if (item.decides) row.dataset.decides="";
      const name=document.createElement("th"), says=document.createElement("td"), role=document.createElement("td");
      name.scope="row";
      const friendly=hass?.states?.[item.entity_id]?.attributes?.friendly_name;
      const label=typeof friendly==="string" ? friendly : item.entity_id;
      if (hass?.states?.[item.entity_id]) {
        const open=document.createElement("button");
        open.type="button";
        open.textContent=label;
        open.onclick=()=>open.dispatchEvent(new CustomEvent("hass-more-info",{detail:{entityId:item.entity_id},bubbles:true,composed:true}));
        name.append(open);
      } else name.append(label);
      name.append(Object.assign(document.createElement("small"),{textContent:t.kind_labels[item.kind]}));
      says.textContent=item.home===undefined ? qualities[item.quality] ?? m.unknown : item.home ? t.home : t.away;
      // A listener's report holds while it listens: its age is how long the client has been there.
      if (item.at!=null) says.append(Object.assign(document.createElement("small"),{textContent:item.current
        ? formatTopologyMessage(t.held,hass?.language ?? "en",{age:agoText(hass?.language ?? "en",item.at,true)}) : this.formatTime(item.at*1000)}));
      role.textContent=item.decides ? t.roles.decides : item.home!==undefined ? t.roles.reserve : t.roles.ignored;
      row.append(name,says,role);
      body.append(row);
    }
    const thead=document.createElement("thead");
    thead.append(head);
    table.append(caption,thead,body);
    return table;
  }
  private async diagnose() {
    const context=this.context,hass=this.hass();
    if (!context || !hass || this.run.disabled) return;
    const generation=++this.runId,m=context.messages;
    this.run.disabled=true;
    this.results.textContent=m.loading;
    try {
      type Check={check:"device"|"gateway"|"dns"|"internet";target:string|null;
        result:"ok"|"no_reply"|"unavailable"|"refused"|"invalid_certificate"|"dns_failed"|"timeout";at:string;duration_ms:number};
      const {checks}=await hass.callWS<{checks:Check[]}>({type:"ha_network_center/diagnose",node_id:context.node.node_id});
      if (generation!==this.runId) return;
      this.results.replaceChildren(m.on_demand.from,...checks.map(check=>{
        const row=document.createElement("p");
        row.textContent=[m.on_demand[check.check],check.target,m.on_demand[check.result],
          this.formatTime(Date.parse(check.at)),check.target ? check.duration_ms.toLocaleString(hass.language,{style:"unit",unit:"millisecond",unitDisplay:"short"}) : null]
          .filter(Boolean).join(" · ");
        return row;
      }));
    } catch {
      if (generation===this.runId) this.results.textContent=m.diagnosis.unavailable;
    } finally {
      if (generation===this.runId) this.run.disabled=false;
    }
  }
  private formatTime(ms:number) {
    const hass=this.hass();
    // The panel's way to write a moment, as the incidents and the Journal do.
    return formatTopologyMoment(hass?.language ?? "en", ms,
      hass?.locale?.time_zone==="local" ? undefined : hass?.config?.time_zone);
  }
  /** The last 24 hours of this equipment, from the same Journal lines as the Journal tab. */
  private async load() {
    const context=this.context,hass=this.hass(),request=++this.request;
    if (!context || !hass) return;
    const {node,messages:m}=context;
    this.list.replaceChildren();
    this.status.textContent=m.loading;
    try {
      const result=await hass.callWS<JournalDay>({type:"ha_network_center/journal_day",node_id:node.node_id});
      await learnIntegrationNames(hass,m,journalOrigins(result.entries));
      if (request!==this.request) return;
      const zone=hass.locale?.time_zone==="local" ? undefined : hass.config?.time_zone;
      const wording=new JournalWording(m,hass,zone);
      for (const item of result.context) {
        const li=document.createElement("li"), {subject,text}=wording.context(item);
        li.dataset.kind=item.kind;
        li.textContent=m.journal.at_start_24h+" · "+(item.node_id===node.node_id ? text : subject+" · "+text);
        this.list.append(li);
      }
      // The record's own lines leave out its name; network lines keep their subject.
      for (const entry of result.entries) this.list.append(journalLine(entry,wording,result.end,(subject,label)=>
        subject.node_id===node.node_id ? null : Object.assign(document.createElement("strong"),{textContent:label})));
      const notes=[result.malformed ? m.journal.malformed : "", result.partial ? formatTopologyMessage(m.journal.partial,hass.language,
        {date:new Date(result.retention_start*1000).toLocaleDateString(hass.language,{timeZone:zone,day:"numeric",month:"long"})}) : ""];
      this.status.textContent=[...notes,this.list.childElementCount ? "" : m.diagnosis.empty].filter(Boolean).join(" ");
      console.debug("[ha_network_center] Equipment history loaded:",result.entries.length);
    } catch (error) {
      if (request!==this.request) return;
      this.status.textContent=m.diagnosis.unavailable;
      console.warn("[ha_network_center] Equipment history unavailable: code=%s", requestErrorCode(error));
    }
  }
}
