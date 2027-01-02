/** The time of a period: what was available, an outage, and neither; `paused` is the part of the last one an equipment was asleep, under maintenance or off on purpose. */
interface QualityTime {
  available:number; down:number; unknown:number; paused?:number;
}
interface QualitySummary extends QualityTime {
  degraded:number; outages:[number,number][];
}
interface QualityReport {
  patterns?:{kind:"lan"|"wan"|"latency"|"degraded";hour:number;dates:string[];count:number;median?:number;baseline?:number}[];
  networks:Record<"lan"|"wan",QualitySummary>;
  // The chosen equipment's own availability: the time its own status was online or offline, and its absences.
  device?:QualitySummary;
  metric_sources?:Partial<Record<"latency"|"download"|"upload",string>>;
  correlation?:{start:number;online:number;offline:number;unknown:number}[];
  metrics:Partial<Record<"latency"|"download"|"upload",{mean?:number;median?:number;unit:string;count:number;discarded?:number}>>;
  buckets?:QualityBucket[];
  // The rates read from Home Assistant's hourly statistics: their sample count is a count of hours.
  hourly_metrics?:("download"|"upload")[];
}
/** What a strip or a key figure describes: one of the two networks, or the equipment chosen to compare. */
type QualityRole = "lan" | "wan" | "device";
interface QualityBucket {
  start:number; end:number;
  networks:Partial<Record<QualityRole,QualityTime & {degraded:number;outages:number}>>;
  metrics:Partial<Record<"latency"|"download"|"upload",{value:number|null;count:number;discarded?:number}>>;
}

// The ECharts drawing module, served beside this bundle and loaded once, on first use.
interface QualityChartsModule {
  drawQualityCharts(host:HTMLElement, model:unknown, select:(index:number)=>void):QualityDrawing;
}
interface QualityDrawing { select(index:number):void; layout(gutter:number):void; dispose():void }
let qualityChartsModule: Promise<QualityChartsModule> | undefined;
function loadQualityCharts() {
  if (!qualityChartsModule) {
    const script = [...document.querySelectorAll<HTMLScriptElement>("script[src]")]
      .find(element => /\/ha_network_center\.js(\?|$)/.test(element.src));
    const url = script ? new URL("quality-charts.js", script.src).href
      : "/ha_network_center/" + LanTopologyView.integrationVersion + "/quality-charts.js";
    qualityChartsModule = import(url) as Promise<QualityChartsModule>;
    // A failed load is retried at the next drawing instead of being cached.
    qualityChartsModule.catch(() => { qualityChartsModule = undefined; });
  }
  return qualityChartsModule;
}

function formatQualityDuration(seconds:number, language:string) {
  // Whole seconds: an outage is read from recorded states, which carry no finer time.
  return durationText(language,Math.round(Math.max(0,seconds)));
}

/** A restart of Home Assistant takes a minute or two: from this many seconds a period reads as partly unmeasured. */
const PARTLY_MEASURED_SECONDS = 600;

/** The time nothing is known of: what an equipment does on purpose is known, and no measurement is missing then. */
const unmeasuredTime = (told?:QualityTime) => Math.max(0, (told?.unknown ?? 0)-(told?.paused ?? 0));

/** Whether a part of a period that was measured is missing, whatever happened in the other part; `least` is the share of the period from which it counts. */
const partlyMeasured = (told?:QualityTime, least=0) => !!told && told.available+told.down+(told.paused ?? 0)>0
  && unmeasuredTime(told)>=Math.max(PARTLY_MEASURED_SECONDS,(told.available+told.down+told.unknown)*least);
/** The share of several days a figure about all of them leaves out without a word: a hundredth. */
const LEFT_UNSAID = .01;

/**
 * The state a period is drawn with: unknown without a recorded interval, down after any outage,
 * paused when the equipment did nothing but sleep, or was under maintenance or off on purpose.
 * `degradedSeconds` is the degradation from which a period reads as degraded (a threshold of
 * Configuration): a few seconds of a degraded local network in an hour or a day would otherwise
 * colour the whole period.
 */
function qualityState(network: QualityBucket["networks"]["wan"], degradedSeconds: number): "unknown" | "paused" | "down" | "degraded" | "available" {
  if (!network || network.available + network.down === 0) return network?.paused ? "paused" : "unknown";
  if (network.down) return "down";
  return network.degraded >= degradedSeconds ? "degraded" : "available";
}


// Quality reports read during this session, by period and equipment, with when they were read.
const QUALITY_SESSION_SECONDS = 300;
const recentQualityReports = new Map<string, {at: number; report: QualityReport}>();
// Which set of thresholds those reports were read with: one still awaited when they change is shown to nobody and not kept.
let qualityReading = 0;

function qualityElement<K extends keyof HTMLElementTagNameMap>(tag:K, className?:string, text?:string) {
  const element=document.createElement(tag);
  if (className) element.className=className;
  if (text!==undefined) element.textContent=text;
  return element;
}

/** The share of observed time a network was available, never rounded up to a figure it did not reach. */
function qualityShare(network?:{available:number;down:number}) {
  const measured=network ? network.available+network.down : 0;
  return measured ? Math.floor(network!.available/measured*10000)/10000 : undefined;
}

class NetworkQuality {
  readonly element = document.createElement("details");
  private title = document.createElement("summary");
  private heading = qualityElement("h2","quality-title");
  private read = qualityElement("span","quality-read");
  private periods = qualityElement("div","quality-periods");
  private equipment = document.createElement("select");
  private inspect = document.createElement("button");
  private choices = "";
  private output = qualityElement("div","quality-output");
  private days = 1;
  private request = 0;
  private drawing?: QualityDrawing;
  private watcher?: ResizeObserver;
  private locale?: ReturnType<typeof topologyLocale>;
  // The thresholds in force: the colours of an availability, a degraded period, a failed latency.
  /** The thresholds in force, as the snapshot publishes them: given before any report is read. */
  private limits: ThresholdValues = {};

  constructor(private hass:()=>TopologyHass|undefined) {
    this.element.className = "overview-block quality";
    const head=qualityElement("div","quality-head"), heading=qualityElement("div","quality-heading"), tools=qualityElement("div","quality-tools");
    heading.append(this.heading, this.read);
    tools.append(this.equipment, this.inspect, this.periods);
    head.append(heading, tools);
    this.element.append(this.title, head, this.output);
    this.inspect.type = "button";
    this.equipment.onchange = () => {this.inspect.hidden = !this.equipment.value; void this.load();};
    this.output.setAttribute("role","status");
    this.element.ontoggle = () => {
      if (this.element.open) void this.load();
      else { this.request++; this.dispose(); }
    };
  }
  update(locale:ReturnType<typeof topologyLocale>, nodes:TopologyNode[], inspect:(id:string)=>void, limits?:ThresholdValues) {
    const changed = !!limits && JSON.stringify(limits) !== JSON.stringify(this.limits);
    if (limits) this.limits = limits;
    // The integration reads its reports again when a threshold changes: so does the report in view.
    if (changed && this.locale?.language === locale.language && this.element.open) {
      recentQualityReports.clear();
      qualityReading++;
      void this.load();
    }
    this.inspect.textContent = locale.messages.diagnosis.title;
    this.inspect.onclick = () => inspect(this.equipment.value);
    this.equipment.setAttribute("aria-label",locale.messages.quality.compare);
    const choices = JSON.stringify([locale.language,nodes.map(n=>[n.node_id,n.name])]);
    if (choices !== this.choices) {
      this.choices = choices;
      const previous = this.equipment.value;
      this.equipment.replaceChildren(new Option(locale.messages.quality.compare,""),
        ...[...nodes].sort((a,b)=>a.name.localeCompare(b.name,locale.language)).map(n=>new Option(n.name,n.node_id)));
      this.equipment.value = previous;
      this.inspect.hidden = !this.equipment.value;
      if (previous && !this.equipment.value && this.element.open) void this.load();
    }
    if (this.locale?.language === locale.language) return;
    this.locale = locale;
    this.title.textContent = this.heading.textContent = locale.messages.quality.title;
    const group = shellSegmented(locale.messages.duration,
      [1,7,30].map(days=>({value:String(days),label:this.periodLabel(days,locale.language)})), String(this.days), value=>{
        this.days = Number(value);
        void this.load();
      });
    group.classList.add("quality-period");
    this.periods.replaceChildren(group);
    if (this.element.open) void this.load();
  }
  private periodLabel(days:number, language:string) {
    return days===1 ? periodText(language,24,"hour","short") : periodText(language,days,"day");
  }
  private dispose() {
    this.watcher?.disconnect();
    this.watcher = undefined;
    this.drawing?.dispose();
    this.drawing = undefined;
  }
  private async load() {
    const hass=this.hass(), locale=this.locale, request=++this.request;
    if (!hass || !locale) return;
    const m=locale.messages;
    // The report in view stays while the next one is read.
    this.output.setAttribute("aria-busy","true");
    if (!this.output.childElementCount) this.output.textContent=m.loading;
    try {
      const days=this.days, node=this.equipment.value;
      // A report read in the last five minutes of this session is shown again at once, as the
      // backend would answer it; a longer absence reads it again.
      const cacheKey=days+"|"+node, cached=recentQualityReports.get(cacheKey);
      const fresh=cached && Date.now()-cached.at<QUALITY_SESSION_SECONDS*1000 ? cached : undefined, reading=qualityReading;
      const report=fresh?.report
        ?? await hass.callWS<QualityReport>({type:"ha_network_center/network_quality",days,...(node ? {node_id:node} : {})});
      const at=fresh?.at ?? Date.now();
      if (!fresh && reading===qualityReading) recentQualityReports.set(cacheKey,{at,report});
      if (request!==this.request) return;
      this.dispose();
      this.draw(report,at,hass,locale,days,request);
    } catch {
      if (request===this.request) {
        this.read.textContent="";
        this.output.textContent=m.diagnosis.unavailable;
      }
    } finally {
      if (request===this.request) this.output.removeAttribute("aria-busy");
    }
  }

  // Readings left out of the figures because they cannot be a round trip (over 10 s).
  private discarded(count:number|undefined, locale:ReturnType<typeof topologyLocale>) {
    if (!count) return "";
    const m=locale.messages.quality;
    // The latency that counts as failed, as "5 s" or "800 ms".
    const failed=this.limits.latency_failed_ms;
    if (!failed) return "";
    const limit=durationText(locale.language,failed/1000,{exact:true});
    return formatTopologyMessage(pluralText(pluralForms(m, "discarded"), locale.language, count),
      locale.language,{count,limit});
  }

  // The report as a page: key figures, what the observation covers, then the availability of each
  // period and the measurements on one time axis, with the facts of the selected period, the
  // outages and the recurring patterns beside them.
  private draw(report:QualityReport, readAt:number, hass:TopologyHass, locale:ReturnType<typeof topologyLocale>, days:number, request:number) {
    const m=locale.messages, q=m.quality, language=locale.language, buckets=report.buckets ?? [];
    const zone=hass.locale?.time_zone==="local" ? undefined : hass.config?.time_zone;
    const counted=(count:number, forms:PluralForms)=>formatTopologyMessage(pluralText(forms, language, count),language,{count});
    const duration=(seconds:number)=>formatQualityDuration(seconds,language);
    const amount=(value:number)=>measureText(language,value);
    const percent=(share:number)=>share.toLocaleString(language,{style:"percent",maximumFractionDigits:2});
    const equipmentName=this.equipment.selectedOptions[0]?.textContent || "";
    const networkName=(role:QualityRole)=>role==="wan" ? m.internet : role==="device" ? equipmentName : q.local_network;
    const roles=(["wan","lan"] as const).filter(role=>!buckets.length || buckets.some(bucket=>bucket.networks[role]));
    // The chosen equipment is read like a network: a key figure, then its own strip under the two networks.
    const strips:QualityRole[]=[...roles,...(report.device ? ["device" as const] : [])];
    const summary=(role:QualityRole)=>role==="device" ? report.device! : report.networks[role];
    const limits=this.limits;
    const state=(network:QualityBucket["networks"]["wan"])=>qualityState(network,limits.degraded_minutes*60);
    // Degraded for less than the threshold: the period keeps its colour, and a mark at its foot says so.
    const brief=(network:QualityBucket["networks"]["wan"])=>state(network)==="available" && Math.round(network?.degraded ?? 0)>0;
    const tone=(share:number)=>share*100>=limits.availability_good_percent ? "ok"
      : share*100>=limits.availability_fair_percent ? "warn" : "down";
    const samples=(role:"latency"|"download"|"upload", count:number)=>role!=="latency" && report.hourly_metrics?.includes(role)
      ? counted(count,pluralForms(q, "hourly")) : counted(count,pluralForms(q, "sample"));
    this.read.textContent=this.periodLabel(days,language)+" · "+formatTopologyMessage(q.read_at,language,{
      time:new Date(readAt).toLocaleTimeString(language,timeOptions({hour:"2-digit",minute:"2-digit",timeZone:zone}))});

    // Key figures. A sparkline follows the periods of the charts below; a period without a reading breaks it.
    const spark=(role:"latency"|"download")=>{
      const values=buckets.map(bucket=>bucket.metrics[role]?.value ?? null);
      const known=values.filter((value):value is number=>value!==null);
      if (known.length<2) return undefined;
      const top=Math.max(...known) || 1, width=120, height=28, step=width/(values.length-1 || 1);
      const ns="http://www.w3.org/2000/svg", svg=document.createElementNS(ns,"svg"), path=document.createElementNS(ns,"path");
      let d="", open=false;
      values.forEach((value,position)=>{
        if (value===null) { open=false; return; }
        d+=(open ? "L" : "M")+(position*step).toFixed(1)+" "+(height-1-value/top*(height-2)).toFixed(1);
        open=true;
      });
      svg.setAttribute("viewBox",`0 0 ${width} ${height}`);
      svg.setAttribute("preserveAspectRatio","none");
      svg.setAttribute("aria-hidden","true");
      svg.setAttribute("class","quality-spark");
      path.setAttribute("d",d);
      path.setAttribute("vector-effect","non-scaling-stroke");
      svg.append(path);
      return svg;
    };
    const tile=(name:string, value:string, unit:string, lines:string[], tone?:string, drawing?:SVGElement)=>{
      const box=qualityElement("div","quality-tile"), figure=qualityElement("p","quality-figure");
      if (tone) box.dataset.tone=tone;
      figure.append(qualityElement("span","",value));
      if (unit) figure.append(" ",qualityElement("small","",unit));
      box.append(qualityElement("span","quality-tile-name",name),figure,...lines.filter(Boolean).map(text=>qualityElement("small","",text)));
      if (drawing) box.append(drawing);
      return box;
    };
    const tiles=qualityElement("div","quality-tiles");
    // What a figure rests on, when a part of the period was not measured.
    const covered=(role:QualityRole)=>{
      const r=summary(role), measured=r.available+r.down;
      return formatTopologyMessage(q.coverage,language,{observed:duration(measured),
        period:days===1 && !r.paused ? this.periodLabel(1,language) : duration(measured+r.unknown)});
    };
    for (const role of strips) {
      const r=summary(role), share=qualityShare(r);
      const lines=share===undefined ? [q.unmeasured] : role==="device" ? [
        // An equipment has absences, not outages: how many, and how long in all.
        r.outages.length ? formatTopologyMessage(pluralText(pluralForms(q, "absences"), language, r.outages.length),language,
          {count:r.outages.length,duration:duration(r.down)}) : q.absences_none] : [
        counted(r.outages.length,pluralForms(q, "bucket_outages"))+(r.down ? " · "+duration(r.down) : ""),
        // Degraded time is part of the availability above: say so next to its duration.
        Math.round(r.degraded) ? m.lan_status.degraded+" "+duration(r.degraded)+" · "+q.degraded_available : ""];
      if (share!==undefined && partlyMeasured(r,LEFT_UNSAID)) lines.push(covered(role));
      if (r.paused) lines.push(q.paused+" "+duration(r.paused));
      const box=tile(networkName(role)+" · "+q.availability, share===undefined ? "—" : (share*100).toLocaleString(language,{maximumFractionDigits:2}), share===undefined ? "" : "%",
        lines, share===undefined ? undefined : tone(share));
      if (role==="device") box.dataset.role="device";
      tiles.append(box);
    }
    if (report.device) {
      // What the equipment did during the Internet outages; without an outage, that there is nothing to compare.
      const compared=report.correlation ?? [];
      const online=compared.reduce((sum,item)=>sum+item.online,0), offline=compared.reduce((sum,item)=>sum+item.offline,0);
      const box=qualityShare(report.networks.wan)===undefined ? tile(q.during_outages, "—", "", [q.unmeasured]) : compared.length ? tile(q.during_outages, String(compared.length), "", [
        formatTopologyMessage(pluralText(pluralForms(q, "compared"), language, compared.length),language,
          {count:compared.length,online:duration(online),offline:duration(offline)})])
        : tile(q.during_outages, q.no_outage_short, "", [formatTopologyMessage(q.nothing_to_compare,language,{period:this.periodLabel(days,language)})]);
      box.dataset.role="compare";
      tiles.append(box);
    }
    const latency=report.metrics.latency;
    tiles.append(tile(q.median_latency, latency?.median===undefined ? "—" : amount(latency.median), latency?.median===undefined ? "" : latency.unit,
      latency?.median===undefined ? [q.unmeasured, this.discarded(latency?.discarded,locale)]
        : [samples("latency",latency.count), this.discarded(latency.discarded,locale)], undefined, spark("latency")));
    // Rates are means over the period, unlike the header's last reading: the tile says so in its name.
    const down=report.metrics.download, up=report.metrics.upload;
    const lead=down?.mean!==undefined ? down : up?.mean!==undefined ? up : undefined;
    tiles.append(tile(q.rates, !lead ? "—" : (lead===down ? "↓ " : "↑ ")+amount(lead.mean!), lead?.unit ?? "",
      !lead ? [q.unmeasured] : [lead===down && up?.mean!==undefined ? "↑ "+amount(up.mean)+" "+up.unit : "",
        samples(lead===down ? "download" : "upload",lead.count)], undefined, spark("download")));

    // What the figures rest on: the time observed, unless a key figure above says it already, and
    // the single stretch without a measurement when there is one.
    const coverage=qualityElement("p","quality-coverage"), partial=roles.some(role=>partlyMeasured(report.networks[role],LEFT_UNSAID));
    const coverages=roles.map(covered);
    // Abbreviated durations end with a full stop in some languages: the sentence does not add a second one.
    const observed=partial ? "" : (new Set(coverages).size===1 ? coverages.slice(0,1)
      : roles.map((role,index)=>networkName(role)+" · "+coverages[index])).join(" · ");
    if (observed) coverage.append(qualityElement("strong","",observed.endsWith(".") ? observed : observed+"."));
    const blank=buckets.map(bucket=>roles.every(role=>state(bucket.networks[role])==="unknown"));
    const runs=blank.filter((value,index)=>value && !blank[index-1]).length;
    if (runs===1) {
      const first=blank.indexOf(true), last=blank.lastIndexOf(true);
      const range=new Intl.DateTimeFormat(language,timeOptions(days===1 ? {hour:"2-digit",minute:"2-digit",timeZone:zone}
        : {day:"numeric",month:"short",timeZone:zone})).formatRange(buckets[first].start*1000,buckets[last].end*1000-1000);
      // A month written short ends with its own full stop in some languages: the sentence takes no second one.
      coverage.append(" ",formatTopologyMessage(q.unmeasured_span,language,{range}).replace(/\.\.$/,"."));
    }
    if (roles.some(role=>report.networks[role].unknown>0)) coverage.append(" ",q.unmeasured_reason);
    coverage.append(" ",q.observed_basis);

    // Outages of both networks, newest first; one chosen with equipment shows what that equipment did meanwhile.
    const outages=roles.flatMap(role=>report.networks[role].outages.slice(-10).map(([from,to])=>({role,from,to})))
      .sort((a,b)=>b.from-a.from);
    const outageCard=qualityElement("section","quality-card");
    outageCard.append(qualityElement("h3","",q.outages));
    // Nothing seen is no outage of the time that was measured alone.
    if (!outages.length) outageCard.append(qualityElement("p","quality-empty",roles.every(role=>qualityShare(report.networks[role])===undefined) ? q.unmeasured
      : partial ? q.no_outage_measured : q.no_outage));
    const outageList=qualityElement("ul","quality-list");
    if (outages.length) outageCard.append(outageList);

    // Recurring patterns of the period.
    const patternCard=qualityElement("section","quality-card");
    patternCard.append(qualityElement("h3","",m.patterns.title));
    if (!report.patterns?.length) patternCard.append(qualityElement("p","quality-empty",days===1 ? m.patterns.longer : m.patterns.empty));
    else {
      const list=qualityElement("ul","quality-list");
      const date=new Intl.DateTimeFormat(language,{day:"numeric",month:"short",timeZone:"UTC"});
      for (const pattern of report.patterns) {
        const item=qualityElement("li","quality-pattern"), head=qualityElement("span","quality-pattern-head");
        const label={latency:q.median_latency,wan:m.internet,lan:q.local_network,degraded:q.local_network+" · "+m.lan_status.degraded}[pattern.kind];
        head.append(qualityElement("strong","",label),
          // The four hours of the pattern, in the reader's 12 or 24 hours; the last ones end at midnight, never at "24:00".
          qualityElement("span","quality-chip",[pattern.hour,pattern.hour+4].map(hour=>clockText(language,String(hour%24).padStart(2,"0")+":00")).join("–")));
        const facts=pattern.median!==undefined && pattern.baseline!==undefined
          ? [amount(pattern.median)+" "+m.thresholds.units.ms,m.patterns.baseline+" "+amount(pattern.baseline)+" "+m.thresholds.units.ms,counted(pattern.count,pluralForms(q, "sample"))]
          : [counted(pattern.count,pluralForms(q, "bucket_outages"))];
        // Calendar dates are written in the reader's language; one the browser cannot read stays as it came.
        const dates=pattern.dates.map(day=>{
          const stamp=Date.parse(day+"T12:00:00Z");
          return Number.isFinite(stamp) ? date.format(stamp) : day;
        });
        item.append(head,qualityElement("small","",[...facts,dates.join(", ")].join(" · ")));
        list.append(item);
      }
      patternCard.append(list);
    }

    // The sources of the measurements open their Home Assistant entity.
    const sources=qualityElement("div","quality-sources");
    for (const role of ["latency","download","upload"] as const) {
      const entity=report.metric_sources?.[role];
      if (!entity) continue;
      const friendly=hass.states?.[entity]?.attributes?.friendly_name;
      const source=qualityElement("button","quality-source");
      source.type="button";
      source.title=entity;
      source.append(qualityElement("span","",m.metric_labels[role]+" · "),typeof friendly === "string" && friendly ? friendly : entity);
      source.onclick=()=>source.dispatchEvent(new CustomEvent("hass-more-info",{detail:{entityId:entity},bubbles:true,composed:true}));
      sources.append(source);
    }
    if (sources.childElementCount) sources.prepend(qualityElement("span","quality-sources-name",m.sources));

    const layout=qualityElement("div","quality-layout"), main=qualityElement("div","quality-main"), side=qualityElement("div","quality-side");
    layout.append(main,side);
    this.output.replaceChildren(tiles,coverage,layout,...(sources.childElementCount ? [sources] : []));
    if (!buckets.length) {
      side.append(outageCard,patternCard);
      this.outageItems(outageList,outages,report,hass,locale);
      return;
    }

    const when=new Intl.DateTimeFormat(language, timeOptions(days===1 ? {hour:"2-digit",minute:"2-digit",timeZone:zone}
      : {weekday:"short",day:"numeric",month:"short",timeZone:zone}));
    // A period's figures: its date first, then one item per network and per measurement.
    const describeParts=(bucket:QualityBucket)=>{
      const parts:[string,string][]=[];
      for (const role of strips) {
        const n=bucket.networks[role];
        if (!n) continue;
        const share=qualityShare(n);
        parts.push([networkName(role),[share!==undefined ? percent(share) : n.paused ? "" : m.unknown,
          n.outages ? counted(n.outages,pluralForms(q, "bucket_outages"))+" ("+duration(n.down)+")" : "",
          Math.round(n.degraded ?? 0) ? m.lan_status.degraded+" "+duration(n.degraded) : "",
          n.paused ? q.paused+" "+duration(n.paused) : "",
          unmeasuredTime(n) ? q.unmeasured+" "+duration(unmeasuredTime(n)) : ""].filter(Boolean).join(" · ")]);
      }
      for (const role of ["latency","download","upload"] as const) {
        const metric=bucket.metrics[role], unit=report.metrics[role]?.unit;
        if (!metric || !unit) continue;
        const reading=metric.value===null ? q.unmeasured : amount(metric.value)+" "+unit;
        parts.push([role==="latency" ? q.median_latency : m.metric_labels[role],
          reading+" ("+[samples(role,metric.count),this.discarded(metric.discarded,locale)].filter(Boolean).join(", ")+")"]);
      }
      return parts;
    };
    const describe=(bucket:QualityBucket)=>[when.format(bucket.start*1000),...describeParts(bucket).map(([name,value])=>name+" "+value)].join(" · ");

    // The selected period: its facts and a step to its neighbours with full-size targets.
    const selectedCard=qualityElement("section","quality-card quality-selected");
    const selectedHead=qualityElement("header"), selectedTitle=qualityElement("h3","",q.bucket_hint);
    const selectedNote=qualityElement("small","",q.selected_period), steps=qualityElement("span","quality-steps");
    const step=(label:string, glyph:string, offset:number)=>{
      const button=qualityElement("button","",glyph);
      button.type="button";
      button.setAttribute("aria-label",label);
      button.title=label;
      button.onclick=()=>select(Math.min(buckets.length-1,Math.max(0,(selected<0 ? buckets.length : selected)+offset)),true);
      return button;
    };
    const earlier=step(q.previous_period,"‹",-1), later=step(q.next_period,"›",1);
    steps.append(earlier,later);
    const selectedName=qualityElement("div");
    selectedName.append(selectedTitle,selectedNote);
    selectedHead.append(selectedName,steps);
    const facts=qualityElement("dl","quality-facts"), reason=qualityElement("small","quality-reason",q.unmeasured_reason);
    selectedNote.hidden=facts.hidden=reason.hidden=true;
    selectedCard.setAttribute("aria-live","polite");
    selectedCard.append(selectedHead,facts,reason);
    const title=new Intl.DateTimeFormat(language,timeOptions({weekday:"long",day:"numeric",month:"long",timeZone:zone,
      ...(days===1 ? {hour:"2-digit",minute:"2-digit"} : {})}));
    const cells:HTMLButtonElement[]=[];
    let selected=-1;
    const select=(index:number, announce:boolean)=>{
      const bucket=buckets[index];
      if (!bucket) return;
      selected=index;
      for (const cell of cells) cell.setAttribute("aria-pressed",String(Number(cell.dataset.index)===index));
      selectedTitle.textContent=title.format(bucket.start*1000);
      facts.replaceChildren(...describeParts(bucket).flatMap(([name,value])=>[qualityElement("dt","",name),qualityElement("dd","",value)]));
      selectedNote.hidden=facts.hidden=false;
      reason.hidden=!roles.some(role=>(bucket.networks[role]?.unknown ?? 0)>0);
      earlier.disabled=index===0;
      later.disabled=index===buckets.length-1;
      this.drawing?.select(index);
      if (announce) console.debug("[ha_network_center] Opened a quality period: days=%d",days);
    };

    // Availability: one strip per network, a cell per hour or per day, on the time axis of the charts below.
    const availability=qualityElement("section","quality-card");
    const rows=qualityElement("div","quality-rows");
    rows.style.setProperty("--buckets",String(buckets.length));
    for (const role of strips) {
      const strip=qualityElement("div","quality-strip");
      strip.setAttribute("role","group");
      strip.setAttribute("aria-label",networkName(role)+" · "+q.availability);
      const own=buckets.map((bucket,index)=>{
        const cell=qualityElement("button");
        cell.type="button";
        cell.dataset.state=state(bucket.networks[role]);
        cell.toggleAttribute("data-brief",brief(bucket.networks[role]));
        cell.toggleAttribute("data-partial",partlyMeasured(bucket.networks[role]));
        cell.dataset.index=String(index);
        cell.setAttribute("aria-label",describe(bucket));
        cell.setAttribute("aria-pressed","false");
        cell.title=when.format(bucket.start*1000);
        // One stop in the tab order per strip: the arrow keys move along it.
        cell.tabIndex=index===buckets.length-1 ? 0 : -1;
        cell.onclick=()=>select(index,true);
        return cell;
      });
      strip.addEventListener("keydown",event=>{
        const current=own.indexOf(event.target as HTMLButtonElement);
        const next=event.key==="ArrowLeft" ? current-1 : event.key==="ArrowRight" ? current+1
          : event.key==="Home" ? 0 : event.key==="End" ? own.length-1 : -1;
        if (current<0 || next<0 || next>=own.length || !["ArrowLeft","ArrowRight","Home","End"].includes(event.key)) return;
        event.preventDefault();
        own[current].tabIndex=-1;
        own[next].tabIndex=0;
        own[next].focus();
      });
      strip.append(...own);
      cells.push(...own);
      rows.append(qualityElement("span","quality-row-label",networkName(role)),strip);
    }
    const axis=qualityElement("div","quality-axis"), every=Math.ceil(buckets.length/6);
    const tick=new Intl.DateTimeFormat(language,timeOptions(days===1 ? {hour:"2-digit",minute:"2-digit",timeZone:zone} : {day:"numeric",month:"short",timeZone:zone}));
    for (let index=0; index<buckets.length; index+=every) {
      const label=qualityElement("span","",tick.format(buckets[index].start*1000));
      label.style.gridColumn=(index+1)+" / span "+Math.min(every,buckets.length-index);
      axis.append(label);
    }
    rows.append(axis);
    const legend=qualityElement("div","quality-legend");
    const drawn=buckets.flatMap(bucket=>strips.map(role=>bucket.networks[role]));
    for (const [state,text] of [["available",q.state_available],["degraded",m.lan_status.degraded],["down",q.state_down],
      ...(drawn.some(network=>qualityState(network,0)==="paused") ? [["paused",q.paused]] : []),
      ...(drawn.some(told=>partlyMeasured(told)) ? [["partial",q.partial]] : []),["unknown",q.unmeasured]]) {
      const swatch=qualityElement("i");
      swatch.dataset.state=state==="partial" ? "available" : state;
      swatch.toggleAttribute("data-partial",state==="partial");
      const item=qualityElement("span");
      item.append(swatch,text);
      legend.append(item);
      if (state!=="degraded" || !buckets.some(bucket=>strips.some(role=>brief(bucket.networks[role])))) continue;
      const mark=qualityElement("i"), under=qualityElement("span");
      mark.dataset.state="available";
      mark.toggleAttribute("data-brief",true);
      under.append(mark,formatTopologyMessage(q.degraded_brief,language,{duration:durationText(language,limits.degraded_minutes*60,{exact:true})}));
      legend.append(under);
    }
    availability.append(qualityElement("h3","",days===1 ? q.availability_by_hour : q.availability_by_day),rows,legend);
    main.append(availability);

    // Measurements: simple lines at once, replaced by the ECharts plots when their module has loaded.
    const charts=qualityElement("div","quality-charts");
    const line=(name:string, series:{role:"latency"|"download"|"upload";name:string}[])=>{
      const present=series.filter(item=>buckets.some(bucket=>bucket.metrics[item.role]?.value!=null));
      if (!present.length) return;
      const values=present.flatMap(item=>buckets.map(bucket=>bucket.metrics[item.role]?.value ?? NaN)).filter(Number.isFinite);
      const top=Math.max(...values) || 1, width=300, height=60, stride=buckets.length>1 ? width/(buckets.length-1) : 0;
      const ns="http://www.w3.org/2000/svg", svg=document.createElementNS(ns,"svg");
      svg.setAttribute("viewBox",`0 0 ${width} ${height+2}`);
      svg.setAttribute("preserveAspectRatio","none");
      svg.setAttribute("role","img");
      const unit=report.metrics[present[0].role]?.unit ?? "";
      svg.setAttribute("aria-label",name+" · "+present.map(item=>item.name).join(", ")+" · "+fillText(m.chart_max,{value:amount(top)+" "+unit}));
      present.forEach((item,index)=>{
        // A bucket without samples breaks the line instead of joining its neighbours.
        let path="", open=false;
        buckets.forEach((bucket,position)=>{
          const metric=bucket.metrics[item.role];
          if (metric?.value==null) { open=false; return; }
          const x=(buckets.length>1 ? position*stride : width/2).toFixed(1), y=(height+1-metric.value/top*height).toFixed(1);
          path+=(open ? "L" : "M")+x+" "+y;
          open=true;
        });
        const stroke=document.createElementNS(ns,"path");
        stroke.setAttribute("d",path);
        stroke.setAttribute("class","quality-line quality-line-"+index);
        stroke.setAttribute("vector-effect","non-scaling-stroke");
        svg.append(stroke);
      });
      // A single series is named by the chart title; two series name themselves.
      charts.append(qualityElement("span","quality-caption",(present.length>1 ? name+" · "+present.map(item=>item.name).join(" / ") : name)
        +" ("+unit+") · "+fillText(m.chart_max,{value:amount(top)})),svg);
    };
    line(q.median_latency,[{role:"latency",name:q.median_latency}]);
    line(q.rates,[{role:"download",name:m.metric_labels.download},{role:"upload",name:m.metric_labels.upload}]);
    if (charts.childElementCount) {
      const measures=qualityElement("section","quality-card"), head=qualityElement("header");
      const hint=qualityElement("small","",q.zoom_hint);
      hint.hidden=true;
      head.append(qualityElement("h3","",q.measures),hint);
      // What each chart shows, in words: read without hovering, and the description of the chart itself.
      const said=this.chartSummaries(report,buckets,locale,days,zone,samples,amount);
      const summaries=qualityElement("div","quality-summaries");
      summaries.id="quality-summaries-"+request;
      summaries.append(...said.map(text=>qualityElement("p","",text)));
      for (const svg of charts.querySelectorAll("svg")) svg.setAttribute("aria-describedby",summaries.id);
      measures.append(head,charts,summaries);
      main.append(measures);
      this.enhance(charts,rows,hint,report,hass,locale,days,request,describe,index=>select(index,true),()=>selected,said.join(" "));
    }
    side.append(selectedCard,outageCard,patternCard);
    this.outageItems(outageList,outages,report,hass,locale,from=>{
      const index=buckets.findIndex(bucket=>from>=bucket.start && from<bucket.end);
      if (index>=0) select(index,true);
    });
    // The page opens on the most recent period with an outage; without one it waits for a choice.
    let recent=buckets.length-1;
    while (recent>=0 && !roles.some(role=>(buckets[recent].networks[role]?.outages ?? 0)>0)) recent--;
    if (recent>=0) select(recent,false);
    else earlier.disabled=later.disabled=false;
  }

  /**
   * One sentence per chart, from the periods of the report: the median latency or the mean
   * rates, the lowest and highest periods with their dates, the samples, and where nothing was
   * measured (the longest stretch, then how many others).
   */
  private chartSummaries(report:QualityReport, buckets:QualityBucket[], locale:ReturnType<typeof topologyLocale>, days:number,
                         zone:string|undefined, samples:(role:"latency"|"download"|"upload",count:number)=>string,
                         amount:(value:number,digits?:number)=>string) {
    const q=locale.messages.quality, m=locale.messages, language=locale.language;
    const when=new Intl.DateTimeFormat(language, timeOptions(days===1 ? {hour:"2-digit",minute:"2-digit",timeZone:zone}
      : {weekday:"short",day:"numeric",month:"short",timeZone:zone}));
    const span=new Intl.DateTimeFormat(language, timeOptions(days===1 ? {hour:"2-digit",minute:"2-digit",timeZone:zone}
      : {day:"numeric",month:"short",timeZone:zone}));
    const gaps=(role:"latency"|"download"|"upload")=>{
      const runs:[number,number][]=[];
      buckets.forEach((bucket,index)=>{
        if (bucket.metrics[role]?.value!=null) return;
        const last=runs.at(-1);
        if (last && last[1]===index-1) last[1]=index;
        else runs.push([index,index]);
      });
      if (!runs.length) return q.chart_gap_none;
      const [first,last]=runs.reduce((best,run)=>run[1]-run[0]>best[1]-best[0] ? run : best);
      const range=span.formatRange(buckets[first].start*1000,buckets[last].end*1000-1000);
      const more=runs.length-1;
      return formatTopologyMessage(q.chart_gap,language,{range})
        +(more ? " "+formatTopologyMessage(pluralText(pluralForms(q, "chart_gap_more"), language, more),language,{count:more}) : "");
    };
    const said:string[]=[];
    const latency=report.metrics.latency;
    if (latency) {
      const known=buckets.map((bucket,index)=>({index,value:bucket.metrics.latency?.value})).filter(item=>item.value!=null) as {index:number;value:number}[];
      if (latency.median==null || !known.length) said.push(formatTopologyMessage(q.chart_empty,language,{name:q.median_latency}));
      else {
        const low=known.reduce((a,b)=>b.value<a.value ? b : a), high=known.reduce((a,b)=>b.value>a.value ? b : a);
        said.push(formatTopologyMessage(q.chart_latency,language,{name:q.median_latency,value:amount(latency.median)+" "+latency.unit,
          min:amount(low.value)+" "+latency.unit,min_when:when.format(buckets[low.index].start*1000),
          max:amount(high.value)+" "+latency.unit,max_when:when.format(buckets[high.index].start*1000),
          samples:samples("latency",latency.count)+", "+gaps("latency")}));
      }
    }
    const down=report.metrics.download, up=report.metrics.upload, rate=down ?? up;
    if (rate) {
      const rateRole=down ? "download" as const : "upload" as const;
      if (down?.mean==null && up?.mean==null) said.push(formatTopologyMessage(q.chart_empty,language,{name:q.rates}));
      else said.push(formatTopologyMessage(q.chart_rates,language,{name:q.rates,
        down:down?.mean!=null ? amount(down.mean)+" "+down.unit : m.unknown,
        up:up?.mean!=null ? amount(up.mean)+" "+up.unit : m.unknown,
        samples:samples(rateRole,rate.count)+", "+gaps(rateRole)}));
    }
    return said;
  }

  // One line per outage: its network, when it started and how long it lasted. With equipment
  // chosen, an Internet outage says what that equipment's own status was meanwhile.
  private outageItems(list:HTMLElement, outages:{role:"lan"|"wan";from:number;to:number}[], report:QualityReport, hass:TopologyHass,
                      locale:ReturnType<typeof topologyLocale>, open?:(from:number)=>void) {
    const m=locale.messages, q=m.quality;
    const zone=hass.locale?.time_zone==="local" ? undefined : hass.config?.time_zone;
    const duration=(seconds:number)=>formatQualityDuration(seconds,locale.language);
    for (const outage of outages) {
      const item=qualityElement("li"), row=qualityElement(open ? "button" : "div","quality-outage");
      if (row instanceof HTMLButtonElement) {
        row.type="button";
        row.onclick=()=>open?.(outage.from);
      }
      const network=qualityElement("span","quality-chip",outage.role==="wan" ? m.internet : q.local_network);
      network.dataset.role=outage.role;
      const moment=qualityElement("span","quality-outage-when",formatTopologyMoment(locale.language,outage.from*1000,zone));
      row.append(network,moment,qualityElement("strong","",duration(outage.to-outage.from)));
      item.append(row);
      const sample=outage.role==="wan" && report.correlation?.find(entry=>entry.start===outage.from);
      if (sample) item.append(qualityElement("small","",(this.equipment.selectedOptions[0]?.textContent || "")+" · "+[
        m.statuses.online+" "+duration(sample.online),m.statuses.offline+" "+duration(sample.offline),
        q.unmeasured+" "+duration(sample.unknown)].join(" · ")));
      list.append(item);
    }
  }

  // Replaces the simple lines with the ECharts plots once their module has loaded, on the time
  // axis of the availability strips: the plots keep the same left gutter as the strips' labels.
  private enhance(box:HTMLElement, rows:HTMLElement, hint:HTMLElement, report:QualityReport, hass:TopologyHass,
                  locale:ReturnType<typeof topologyLocale>, days:number, request:number,
                  describe:(bucket:QualityBucket)=>string, select:(index:number)=>void, selected:()=>number, summary:string) {
    const buckets=report.buckets ?? [], m=locale.messages;
    void loadQualityCharts().then(module=>{
      if (request!==this.request || !box.isConnected) return;
      const style=getComputedStyle(this.element);
      const css=(name:string,fallback:string)=>style.getPropertyValue(name).trim() || fallback;
      const gutter=()=>parseFloat(getComputedStyle(rows).getPropertyValue("--quality-gutter")) || 0;
      const model={days,language:locale.language,hour12:topologyHour12,gutter:gutter(),
        timeZone:hass.locale?.time_zone==="local" ? undefined : hass.config?.time_zone,
        periods:buckets.map(bucket=>({start:bucket.start,
          latency:bucket.metrics.latency?.value ?? null,download:bucket.metrics.download?.value ?? null,
          upload:bucket.metrics.upload?.value ?? null,text:describe(bucket)})),
        labels:{latency:m.quality.median_latency,
          download:m.metric_labels.download,upload:m.metric_labels.upload,summary:summary || m.quality.title,
          latencyUnit:report.metrics.latency?.unit ?? "ms",rateUnit:report.metrics.download?.unit ?? report.metrics.upload?.unit ?? ""},
        colors:{text:css("--primary-text-color","#212121"),surface:css("--card-background-color","#fff"),
          secondary:css("--secondary-text-color","#727272"),divider:css("--divider-color","#e0e0e0"),
          latency:css("--info-color","#039be5"),download:css("--info-color","#039be5"),
          upload:css("--accent-color","#ff9800"),font:style.fontFamily},
        reducedMotion:matchMedia("(prefers-reduced-motion: reduce)").matches};
      const host=qualityElement("div","quality-echarts");
      box.prepend(host);
      box.classList.add("quality-charts-enhanced");
      const drawing=module.drawQualityCharts(host,model,select);
      this.drawing=drawing;
      hint.hidden=days===1;
      if (selected()>=0) drawing.select(selected());
      this.watcher=new ResizeObserver(()=>drawing.layout(gutter()));
      this.watcher.observe(rows);
      console.debug("[ha_network_center] Drew the quality charts: periods=%d",buckets.length);
    },()=>{
      console.warn("[ha_network_center] Quality charts unavailable: simple drawing kept");
    });
  }
}
