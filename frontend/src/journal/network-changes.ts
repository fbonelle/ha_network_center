// Calendar days and Recorder instants are different types. Find the first instant
// of the requested civil day even when a zone changes offset at midnight.
function journalDayBounds(day:string, zone:string) {
  const format = new Intl.DateTimeFormat("sv-SE",{timeZone:zone,year:"numeric",month:"2-digit",day:"2-digit"});
  function boundary(key:string) {
    const utc = Date.parse(key+"T00:00:00Z");
    let lo = utc-86400000, hi = utc+86400000;
    while (hi-lo>1) {
      const mid = Math.floor((lo+hi)/2);
      if (format.format(mid)<key) lo=mid; else hi=mid;
    }
    return new Date(hi);
  }
  return [boundary(day),boundary(shiftJournalDay(day,1))];
}
function shiftJournalDay(day:string,offset:number) {
  const d = new Date(day+"T12:00:00Z");
  d.setUTCDate(d.getUTCDate()+offset);
  return d.toISOString().slice(0,10);
}

/** Search text without case or accents, so "evenement" finds "Événement". */
function journalSearchText(text:string) {
  return text.normalize("NFD").replace(/\p{Diacritic}/gu,"").toLocaleLowerCase();
}

/**
 * The Journal tab: one calendar day of the configured Home Assistant time zone, assembled by
 * the backend. The day opens with what was already open at midnight, summarizes its families
 * in tiles that filter the list, hides its routine until asked, and says when nothing happened.
 * Its other view is the last seven days in a page (`WeekSummaryView`).
 */
class NetworkChanges {
  readonly element = document.createElement("section");
  private title = document.createElement("h3");
  private header = document.createElement("header");
  private controls = document.createElement("div");
  private date = document.createElement("time");
  private older = inventoryButton("‹",()=>this.move(-1));
  private newer = inventoryButton("›",()=>this.move(1));
  private today = inventoryButton("",()=>{this.day=undefined;void this.load();});
  private refresh = inventoryButton("↻",()=>void this.load());
  private pending = inventoryButton("",()=>void this.load());
  private status = document.createElement("p");
  private notices = document.createElement("div");
  private summary = document.createElement("div");
  private search = document.createElement("input");
  // The equipment whose lines alone are shown, among those the day names; empty for all.
  private equipment = document.createElement("select");
  private filters = document.createElement("div");
  // On a phone the families and the equipment fold behind one button that counts the filters in use;
  // a line then says what the list shows, with the way back to every line.
  private filterToggle = inventoryButton("",()=>{this.filtersOpen=!this.filtersOpen;this.apply();});
  private active = document.createElement("p");
  private showAll = inventoryButton("",()=>{
    this.family="";
    this.equipment.value="";
    this.search.value="";
    console.debug("[ha_network_center] Cleared the journal filters");
    this.apply();
  });
  private activeText = document.createElement("span");
  private filtersOpen = false;
  private context = document.createElement("section");
  private quiet = document.createElement("p");
  private list = document.createElement("ol");
  private routine = inventoryButton("",()=>{this.showRoutine=!this.showRoutine;this.apply();});
  private filtered = document.createElement("p");
  private family = "";
  private showRoutine = false;
  // The words the list was last filtered by: a new search alone unfolds the changes a line holds.
  private searched = "";
  private request = 0;
  private visible = false;
  private day?:string;
  private displayed = "";
  private zone = "";
  private localZone?:string;
  private lastEvent?:string;
  private watchingEvents=false;
  private midnight?:number;
  private result?:JournalDay;
  private messages?: TopologyMessages;
  // The day, the week that ends now, or what changed between two days; the choice holds while the panel is open.
  private mode: JournalMode = "day";
  private modes = document.createElement("div");
  private week: WeekSummaryView;
  // The comparison of two days keeps the days chosen while it is in view.
  private compared = document.createElement("div");
  private comparedStatus = document.createElement("p");
  private comparison?: HTMLDetailsElement;
  constructor(private hass: () => TopologyHass | undefined, private entity: () => string | null | undefined,
              private inTopology: (id?:string|null) => boolean,
              private open: (subject:JournalSubject) => Promise<boolean>,
              alerts: () => AlertValues | undefined, save: WeekHost["save"]) {
    this.week = new WeekSummaryView({hass:this.hass,zone:()=>this.zone,alerts,save,link:(subject,label)=>this.subjectLink(subject,label)});
    this.modes.className = "view-switch";
    this.modes.setAttribute("role","group");
    for (const mode of ["day","week","compare"] as const) {
      const choice=inventoryButton("",()=>this.show(mode));
      choice.dataset.journalMode=mode;
      this.modes.append(choice);
    }
    this.element.className = "network-changes";
    this.controls.className = "change-controls";
    this.controls.append(this.older,this.date,this.newer,this.today);
    this.header.className = "network-changes-head";
    this.header.append(this.title,this.modes,this.refresh,this.controls);
    this.status.setAttribute("role","status");
    this.pending.hidden = true;
    this.summary.className = "journal-summary";
    this.summary.setAttribute("role","group");
    this.search.type = "search";
    this.search.className = "journal-search";
    this.search.oninput = () => this.apply();
    this.equipment.className = "journal-equipment";
    this.equipment.onchange = () => {
      console.debug("[ha_network_center] Filtered the journal by equipment: selected=%s", Boolean(this.equipment.value));
      this.apply();
    };
    this.filters.className = "journal-filters";
    this.summary.id = "journal-summary-" + Math.random().toString(36).slice(2, 9);
    this.filterToggle.className = "journal-filter-toggle";
    this.filterToggle.setAttribute("aria-controls", this.summary.id);
    this.filters.append(this.search, this.filterToggle, this.equipment);
    this.active.className = "journal-active";
    this.showAll.className = "journal-show-all";
    this.active.append(this.activeText, this.showAll);
    this.context.className = "journal-context";
    this.quiet.className = "journal-quiet";
    this.notices.className = "journal-notices";
    this.routine.className = "journal-routine";
    this.filtered.setAttribute("role","status");
    this.element.append(this.header,this.pending,this.notices,this.summary,this.filters,this.active,this.context,this.quiet,
      this.status,this.list,this.filtered,this.routine,this.week.element,this.compared);
    this.compared.className = "journal-comparison";
    this.compared.hidden = true;
    this.comparedStatus.setAttribute("role","status");
  }

  private currentDay() {
    return new Intl.DateTimeFormat("sv-SE",{timeZone:this.zone,year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date());
  }
  /** The day, the week or the comparison, without leaving the tab: the choice just made keeps the focus. */
  private show(mode:JournalMode) {
    if (this.mode===mode) return;
    // A comparison that leaves the view forgets its days: it opens on yesterday and today again.
    if (this.mode==="compare") this.dropComparison();
    this.mode=mode;
    console.debug("[ha_network_center] Journal view changed: mode=%s",mode);
    void this.load();
  }
  private dropComparison() {
    this.comparison=undefined;
    this.compared.replaceChildren();
  }
  private move(offset:number) {
    const next = shiftJournalDay(this.displayed,offset);
    this.day = next>=this.currentDay() ? undefined : next;
    void this.load();
  }
  observe() {
    if (!this.visible) return;
    if (this.mode==="week") this.week.drawSend();
    const hass=this.hass(), entity=this.entity();
    const stamp=entity && hass?.states?.[entity]?.state;
    if (!this.day && this.watchingEvents && stamp && Number.isFinite(Date.parse(stamp)) && stamp!==this.lastEvent) this.pending.hidden=false;
    this.lastEvent=stamp || undefined;
    this.watchingEvents=true;
  }
  update(messages:TopologyMessages, visible:boolean) {
    if (!visible && !this.visible) return;
    this.localZone ??= Intl.DateTimeFormat().resolvedOptions().timeZone;
    const hass=this.hass();
    const zone=hass?.locale?.time_zone==="local" ? this.localZone : hass?.config?.time_zone || this.localZone;
    const changed=this.messages!==messages || this.zone!==zone;
    if (visible && this.mode==="week") this.week.drawSend();
    if (!changed && this.visible===visible) return;
    this.visible=visible;
    this.zone=zone;
    // In another language the comparison is drawn again, from its first days.
    if (this.messages!==messages) this.dropComparison();
    this.messages=messages;
    clearTimeout(this.midnight);
    if (!visible) {this.request++;this.week.cancel();return;}
    this.title.textContent=messages.changes.title;
    this.older.setAttribute("aria-label",messages.changes.older);
    this.newer.setAttribute("aria-label",messages.changes.newer);
    this.refresh.setAttribute("aria-label",messages.refresh);
    this.refresh.title=messages.refresh;
    this.today.textContent=messages.panel_tasks.today;
    this.pending.textContent=messages.panel_tasks.newer_entries;
    // A short placeholder fits beside the filters on a phone; the field keeps its full name.
    this.search.placeholder=messages.journal.search_short;
    this.search.setAttribute("aria-label",messages.journal.search);
    this.equipment.setAttribute("aria-label",messages.journal.equipment_label);
    this.summary.setAttribute("aria-label",messages.journal.summary);
    this.modes.setAttribute("aria-label",messages.plan.mode_label);
    for (const choice of Array.from(this.modes.children) as HTMLButtonElement[])
      choice.textContent=choice.dataset.journalMode==="week" ? messages.week.mode
        : choice.dataset.journalMode==="compare" ? messages.workflow.comparison : messages.week.mode_day;
    this.observe();
    void this.load();
  }
  private scheduleMidnight() {
    clearTimeout(this.midnight);
    if (!this.day && this.visible) {
      const [,end]=journalDayBounds(this.currentDay(),this.zone);
      this.midnight=window.setTimeout(()=>void this.load(),Math.max(1,+end-Date.now()+1));
    }
  }
  reset() {
    this.visible=false;
    this.request++;
    this.week.cancel();
    // The comparison was read through the connection that is gone: it is drawn again on the next one.
    this.dropComparison();
    clearTimeout(this.midnight);
    this.day=this.lastEvent=this.result=undefined;
    this.watchingEvents=false;
    this.list.replaceChildren();
  }
  private async offerLastDay(hass: TopologyHass, entity: string, before: Date, generation: number) {
    const m = this.messages;
    if (!m) return;
    const since = new Date(+before - 31 * 86400000);
    try {
      const result = await hass.callWS<Record<string,{s?:string; state?:string}[]>>({type:"history/history_during_period",
        start_time:since.toISOString(),end_time:before.toISOString(),entity_ids:[entity],include_start_time_state:false,
        significant_changes_only:false,minimal_response:true,no_attributes:true});
      if (generation !== this.request) return;
      // The event entity's state is the time of its last event; lifecycle states are not events.
      const stamps = (result[entity] ?? []).map(item => item.s ?? item.state ?? "")
        .filter(value => Number.isFinite(Date.parse(value)) && Date.parse(value) < +before);
      const last = stamps.length ? stamps.reduce((a, b) => Date.parse(a) > Date.parse(b) ? a : b) : "";
      if (!last) return;
      const day = new Intl.DateTimeFormat("sv-SE",{timeZone:this.zone,year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date(last));
      const label = new Date(last).toLocaleDateString(hass.language,{timeZone:this.zone,weekday:"long",day:"numeric",month:"long"});
      const go = inventoryButton(fillText(m.changes.go_to_day, {date: label}), () => {
        console.debug("[ha_network_center] Moved the journal to the last day with changes");
        this.day = day;
        void this.load();
      });
      go.className = "primary-action";
      this.status.append(" ", fillText(m.changes.last_day, {date: label}), " ", go);
    } catch {
      console.debug("[ha_network_center] Last journal day unavailable");
    }
  }

  /** Family tiles, routine and search together decide which lines show. */
  private apply() {
    const m=this.messages, result=this.result;
    if (!m || !result) return;
    const query=journalSearchText(this.search.value.trim());
    // A device that reads by its present name is still found by the one it was recorded under.
    const words=(li:HTMLElement)=>journalSearchText([li.textContent ?? "",...Array.from(li.querySelectorAll<HTMLElement>("a[title]"),link=>link.title)].join(" "));
    let shown=0, routineCount=0;
    for (const li of Array.from(this.list.children) as HTMLElement[]) {
      const routine=li.dataset.routine==="true";
      if (routine) routineCount++;
      const visible=(!this.family || li.dataset.family===this.family) && (!routine || this.showRoutine || !!query)
        && (!query || words(li).includes(query))
        && (!this.equipment.value || li.dataset.node===this.equipment.value);
      li.hidden=!visible;
      if (visible) shown++;
      // Words found in the changes a line holds unfold them; the line folds again with the search.
      const more=li.querySelector<HTMLDetailsElement>("details.journal-more");
      if (more && query!==this.searched) more.open=!!query && journalSearchText(more.querySelector("ul")?.textContent ?? "").includes(query);
    }
    this.searched=query;
    for (const tile of Array.from(this.summary.children) as HTMLButtonElement[])
      tile.setAttribute("aria-pressed",String((tile.dataset.family ?? "")===this.family));
    // The filters in use: a family, an equipment. The button counts them; the line names them.
    const language=this.hass()?.language ?? "en";
    const used=[this.family ? m.journal.families[this.family as keyof typeof m.journal.families] : "",
      this.equipment.value ? this.equipment.selectedOptions[0]?.textContent ?? "" : ""].filter(Boolean);
    this.filterToggle.textContent=(used.length ? formatTopologyMessage(m.journal.filters_count,language,{count:used.length}) : m.journal.filters)
      +(this.filtersOpen ? " ▴" : " ▾");
    this.filterToggle.setAttribute("aria-expanded",String(this.filtersOpen));
    this.element.toggleAttribute("data-filters-open",this.filtersOpen);
    this.active.hidden=!used.length && !query;
    this.activeText.textContent=[...used,formatTopologyMessage(pluralText(pluralForms(m.journal, "shown_of"), language, shown),
      language,{shown,total:this.list.children.length})].join(" · ")+" · ";
    this.showAll.textContent=m.journal.show_all;
    this.routine.hidden=!routineCount || !!query;
    this.routine.setAttribute("aria-expanded",String(this.showRoutine));
    this.routine.textContent=this.showRoutine ? m.journal.routine_hide
      : formatTopologyMessage(pluralText(pluralForms(m.journal, "routine_show"), this.hass()?.language ?? "en", routineCount), this.hass()?.language ?? "en", {count:routineCount});
    this.filtered.textContent=query && !shown && this.list.children.length
      ? formatTopologyMessage(m.journal.search_empty,this.hass()?.language ?? "en",{query:this.search.value.trim()}) : "";
  }

  /** The equipment the day names, by name; a choice the new day no longer names returns to all. */
  private drawEquipment(m:TopologyMessages, result:JournalDay, language:string) {
    const chosen=this.equipment.value, names=new Map<string,string>();
    for (const entry of result.entries) if (entry.node_id) names.set(entry.node_id, listedName(entry.name));
    const options=[...names].sort((a,b)=>a[1].localeCompare(b[1],language,{numeric:true}));
    this.equipment.replaceChildren(new Option(m.journal.equipment_all,""), ...options.map(([id,name])=>new Option(name,id)));
    this.equipment.value=names.has(chosen) ? chosen : "";
    this.equipment.hidden=options.length<2;
  }

  private drawSummary(m:TopologyMessages, result:JournalDay, language:string) {
    if (this.family && !result.counts[this.family]) this.family="";
    const tile=(family:string,label:string,count:number)=>{
      const button=document.createElement("button");
      button.type="button";
      button.className="journal-tile";
      button.dataset.family=family;
      if (family) button.dataset.tone=family;
      const value=document.createElement("strong"), name=document.createElement("span");
      value.textContent=count.toLocaleString(language);
      name.textContent=label;
      button.append(value,name);
      button.onclick=()=>{
        this.family=this.family===family ? "" : family;
        console.debug("[ha_network_center] Filtered the journal by family", this.family || "all");
        this.apply();
      };
      return button;
    };
    const families=journalFamilies.filter(family=>result.counts[family]);
    const total=families.reduce((sum,family)=>sum+result.counts[family],0);
    this.summary.replaceChildren(...(families.length ? [tile("",m.filter_all,total),
      ...families.map(family=>tile(family,m.journal.families[family],result.counts[family]))] : []));
  }

  private drawContext(m:TopologyMessages, result:JournalDay, wording:JournalWording) {
    this.context.replaceChildren();
    if (!result.context.length) return;
    const heading=document.createElement("h4"), list=document.createElement("ul");
    heading.textContent=m.journal.at_start;
    for (const item of result.context) {
      const li=document.createElement("li"), {subject,text}=wording.context(item);
      li.dataset.kind=item.kind;
      const name=item.node_id ? this.subjectLink({node_id:item.node_id,key:item.node_id,name:subject},subject)
        : Object.assign(document.createElement("strong"),{textContent:subject});
      const what=document.createElement("span");
      what.textContent=text;
      li.append(name,what);
      list.append(li);
    }
    this.context.append(heading,list);
  }

  /**
   * A subject opens its record; one the inventory holds no more keeps its recorded name, with a mark
   * unless the line itself tells its removal. A device found by its address alone reads by the name
   * it has now, the recorded one staying in its tooltip: the address says nothing to the reader.
   */
  private subjectLink(subject:JournalSubject, label:string, inventory?:NetworkInventoryResult, removal=false) {
    const m=this.messages!;
    const topology=this.inTopology(subject.node_id);
    const owner=!topology && inventory && subject.key ? inventoryOwner(inventory,subject.key) : undefined;
    if (!topology && inventory && !owner) {
      const strong=document.createElement("strong");
      strong.textContent=removal ? label : label+" · "+m.insights.gone.inventory;
      return strong;
    }
    const link=document.createElement("a");
    if (owner?.name && !removal && subject.key?.startsWith("mac:") && listedName(owner.name)!==label) {
      link.title=label;
      label=listedName(owner.name);
    }
    const query=new URLSearchParams({view:topology ? "topology" : "administration",
      equipment:topology ? subject.node_id! : subject.key ?? ""});
    link.href="/ha_network_center?"+query;
    link.textContent=label;
    link.onclick=async event=>{
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      if (!await this.open(subject)) {
        link.replaceWith(document.createTextNode(label+" · "+m.panel_tasks.removed));
      }
    };
    return link;
  }

  private async load() {
    const hass = this.hass(), entity = this.entity(), m = this.messages;
    if (!m || !hass) return;
    const generation = ++this.request;
    this.element.dataset.mode=this.mode;
    this.week.element.hidden=this.mode!=="week";
    for (const choice of Array.from(this.modes.children) as HTMLButtonElement[])
      choice.setAttribute("aria-pressed",String(choice.dataset.journalMode===this.mode));
    this.compared.hidden=this.mode!=="compare";
    if (this.mode==="week") {
      clearTimeout(this.midnight);
      this.pending.hidden=true;
      this.title.textContent=m.week.title;
      await this.week.load(m);
      return;
    }
    this.week.cancel();
    if (this.mode==="compare") {
      // What changed between two days, yesterday and today at first: read by its own command, with its own days.
      clearTimeout(this.midnight);
      this.pending.hidden=true;
      this.title.textContent=m.insights.report;
      if (!this.comparison) {
        this.comparedStatus.textContent="";
        // A device opens over the Journal like the subject of a line: the record of a configured
        // equipment, whose key is its identifier, else its inventory record.
        this.comparison=inventoryReport(hass,m,key=>void this.open({key,node_id:key,name:""}).then(found=>{
          if (!found) this.comparedStatus.textContent=m.panel_tasks.removed;
        }));
        this.compared.replaceChildren(this.comparison,this.comparedStatus);
        this.comparison.open=true;
      }
      return;
    }
    this.displayed=this.day ?? this.currentDay();
    const [start]=journalDayBounds(this.displayed,this.zone);
    this.scheduleMidnight();
    this.pending.hidden=true;
    const fullDate=start.toLocaleDateString(hass.language,{timeZone:this.zone,dateStyle:"full"});
    const offset=this.displayed===this.currentDay()?0:this.displayed===shiftJournalDay(this.currentDay(),-1)?-1:undefined;
    this.title.textContent=offset===undefined ? m.changes.title : m.changes.title+" · "+new Intl.RelativeTimeFormat(hass.language,{numeric:"auto"}).format(offset,"day");
    this.date.title=fullDate;
    this.date.dateTime=this.displayed;
    // The day reads in full ("Samedi 5 décembre 2026"); a phone drops the weekday to keep one line.
    const long=document.createElement("span");
    long.className="date-long";
    long.textContent=fullDate.charAt(0).toLocaleUpperCase(hass.language)+fullDate.slice(1);
    const medium=document.createElement("span");
    medium.className="date-medium";
    medium.textContent=start.toLocaleDateString(hass.language,{timeZone:this.zone,day:"numeric",month:"long",year:"numeric"});
    this.date.replaceChildren(long,medium);
    this.newer.disabled=this.today.disabled=!this.day;
    const status=this.status;
    status.textContent=m.loading;
    this.list.replaceChildren();
    this.summary.replaceChildren();
    this.context.replaceChildren();
    this.notices.replaceChildren();
    this.quiet.textContent=this.filtered.textContent="";
    this.routine.hidden=true;
    this.result=undefined;
    // The lines are drawn anew: the words still searched unfold them again.
    this.searched="";
    try {
      const result = await hass.callWS<JournalDay>({type:"ha_network_center/journal_day",date:this.displayed,roaming:true});
      await learnIntegrationNames(hass, m, journalOrigins(hass, result.entries));
      if (generation !== this.request) return;
      console.debug("[ha_network_center] Loaded journal lines:", result.entries.length, "routine:", result.counts.routine ?? 0);
      const wording=new JournalWording(m,hass,this.zone);
      // The inventory is read once per day shown, hidden optional reports included, when a line names a
      // device without a record in view. One that cannot be read is no evidence that a device is gone.
      let inventory:NetworkInventoryResult|undefined;
      const named=(entry:JournalEntry):{node_id?:string|null}[]=>Array.isArray(entry.detail.items) ? entry.detail.items : wording.subject(entry).link ? [entry] : [];
      if (result.entries.some(entry=>named(entry).some(item=>!this.inTopology(item.node_id)))) {
        try {
          inventory=await hass.callWS<NetworkInventoryResult>({type:"ha_network_center/network_inventory",scan:false,include_optional:true});
        } catch { console.debug("[ha_network_center] Journal record availability unknown"); }
        if (generation!==this.request) return;
      }
      this.result=result;
      for (const notice of [result.partial ? formatTopologyMessage(m.journal.partial,hass.language,{
          date:new Date(result.retention_start*1000).toLocaleDateString(hass.language,{timeZone:this.zone,day:"numeric",month:"long"})}) : "",
        result.malformed ? m.journal.malformed : ""].filter(Boolean)) {
        const p=document.createElement("p");
        p.className="journal-notice";
        p.textContent=notice;
        this.notices.append(p);
      }
      this.drawSummary(m,result,hass.language);
      this.drawEquipment(m,result,hass.language);
      this.drawContext(m,result,wording);
      for (const entry of result.entries)
        this.list.append(journalLine(entry,wording,result.end,(subject,label)=>this.subjectLink(subject,label,inventory,entry.kind==="equipment_removed")));
      if (result.quiet) {
        // The equipment that slept is counted apart: without a word, it would read as if something had happened to it.
        const asleep=result.quiet.asleep ?? 0;
        this.quiet.textContent=[formatTopologyMessage(m.journal.quiet,hass.language,{online:result.quiet.online_all_day,supervised:result.quiet.supervised}),
          asleep ? formatTopologyMessage(pluralText(pluralForms(m.journal,"quiet_asleep"),hass.language,asleep),hass.language,{count:asleep}) : "",
          m.journal.quiet_internet[result.quiet.internet]].filter(Boolean).join(" ");
      }
      status.textContent = result.entries.length ? "" : m.panel_tasks.no_entries+" "+fullDate+".";
      // An empty day points to the last earlier day that has changes, within a month.
      if (!result.entries.length && entity) await this.offerLastDay(hass, entity, start, generation);
      this.apply();
    } catch (error) {
      if (generation === this.request) {
        console.warn("[ha_network_center] Network journal unavailable: code=%s", requestErrorCode(error));
        status.textContent = m.journal.unavailable;
      }
    }
  }
}
