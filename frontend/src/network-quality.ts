interface QualitySummary {
  available:number; down:number; unknown:number; degraded:number; outages:[number,number][];
}
interface QualityReport {
  patterns?:{kind:"lan"|"wan"|"latency"|"degraded";hour:number;dates:string[];count:number;median?:number;baseline?:number}[];
  networks:Record<"lan"|"wan",QualitySummary>;
  metric_sources?:Partial<Record<"latency"|"download"|"upload",string>>;
  correlation?:{start:number;online:number;offline:number;unknown:number}[];
  metrics:Partial<Record<"latency"|"download"|"upload",{mean?:number;median?:number;unit:string;count:number;discarded?:number}>>;
  buckets?:QualityBucket[];
}
interface QualityBucket {
  start:number; end:number;
  networks:Partial<Record<"lan"|"wan",{available:number;down:number;degraded:number;unknown:number;outages:number}>>;
  metrics:Partial<Record<"latency"|"download"|"upload",{value:number|null;count:number;discarded?:number}>>;
}

// The ECharts drawing module, served beside this bundle and loaded once, on first use.
interface QualityChartsModule {
  drawQualityCharts(host:HTMLElement, model:unknown, select:(index:number)=>void):{select(index:number):void; dispose():void};
}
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
  const format=(value:number,unit:string)=>value.toLocaleString(language,{style:"unit",unit,maximumFractionDigits:0});
  const total=Math.round(Math.max(0,seconds));
  if (total<60) return format(total,"second");
  const parts:[number,string][] = [[Math.floor(total/86400),"day"],[Math.floor(total/3600)%24,"hour"],
    [Math.floor(total/60)%60,"minute"],[total%60,"second"]];
  return parts.filter(([n])=>n>0).slice(0,2).map(([n,unit])=>format(n,unit)).join(" ");
}


// Seconds of degradation from which a period reads as degraded: a few seconds of a
// degraded local network in an hour or a day would otherwise colour the whole period.
const DEGRADED_PERIOD_SECONDS = 300;

/** The state a period is drawn with: unknown without a recorded interval, down after any outage. */
function qualityState(network?: QualityBucket["networks"]["wan"]): "unknown" | "down" | "degraded" | "available" {
  if (!network || network.available + network.down === 0) return "unknown";
  if (network.down) return "down";
  return network.degraded >= DEGRADED_PERIOD_SECONDS ? "degraded" : "available";
}


// Quality reports read during this session, by period and equipment, with when they were read.
const QUALITY_SESSION_SECONDS = 300;
const recentQualityReports = new Map<string, {at: number; report: QualityReport}>();

class NetworkQuality {
  readonly element = document.createElement("details");
  private title = document.createElement("summary");
  private period = document.createElement("select");
  private equipment = document.createElement("select");
  private inspect = document.createElement("button");
  private choices = "";
  private output = document.createElement("div");
  private request = 0;
  private drawing?: {select(index:number):void; dispose():void};
  private locale?: ReturnType<typeof topologyLocale>;

  constructor(private hass:()=>TopologyHass|undefined) {
    this.element.className = "overview-block";
    this.element.append(this.title, this.period, this.equipment, this.inspect, this.output);
    this.inspect.type = "button";
    this.equipment.onchange = () => {this.inspect.hidden = !this.equipment.value; void this.load();};
    this.output.setAttribute("role","status");
    this.period.onchange = () => void this.load();
    this.element.ontoggle = () => {
      if (this.element.open) void this.load();
      else { this.request++; this.dispose(); }
    };
  }
  update(locale:ReturnType<typeof topologyLocale>, nodes:TopologyNode[], inspect:(id:string)=>void) {
    this.inspect.textContent = locale.messages.diagnosis.title;
    this.inspect.onclick = () => inspect(this.equipment.value);
    this.equipment.setAttribute("aria-label",locale.messages.inventory.device);
    const choices = JSON.stringify([locale.language,nodes.map(n=>[n.node_id,n.name])]);
    if (choices !== this.choices) {
      this.choices = choices;
      const previous = this.equipment.value;
      this.equipment.replaceChildren(new Option(locale.messages.inventory.device,""),
        ...[...nodes].sort((a,b)=>a.name.localeCompare(b.name,locale.language)).map(n=>new Option(n.name,n.node_id)));
      this.equipment.value = previous;
      this.inspect.hidden = !this.equipment.value;
      if (previous && !this.equipment.value && this.element.open) void this.load();
    }
    if (this.locale?.language === locale.language) return;
    this.locale = locale;
    this.title.textContent = locale.messages.quality.title;
    this.period.setAttribute("aria-label",locale.messages.duration);
    const previous = this.period.value || "1";
    this.period.replaceChildren(...[1,7,30].map(days=>{
      const option = document.createElement("option");
      option.value = String(days);
      option.textContent = (days===1 ? 24 : days).toLocaleString(locale.language,{
        style:"unit",unit:days===1 ? "hour" : "day",unitDisplay:"long"});
      return option;
    }));
    this.period.value = previous;
    if (this.element.open) void this.load();
  }
  private dispose() {
    this.drawing?.dispose();
    this.drawing = undefined;
  }
  private async load() {
    const hass=this.hass(), locale=this.locale, request=++this.request;
    if (!hass || !locale) return;
    const m=locale.messages;
    this.output.textContent=m.loading;
    try {
      const days=Number(this.period.value), node=this.equipment.value;
      // A report read in the last five minutes of this session is shown again at once, as the
      // backend would answer it; a longer absence reads it again.
      const cacheKey=days+"|"+node, cached=recentQualityReports.get(cacheKey);
      const report=cached && Date.now()-cached.at<QUALITY_SESSION_SECONDS*1000 ? cached.report
        : await hass.callWS<QualityReport>({type:"ha_network_center/network_quality",days,...(node ? {node_id:node} : {})});
      if (!cached || cached.report!==report) recentQualityReports.set(cacheKey,{at:Date.now(),report});
      if (request!==this.request) return;
      this.dispose();
      this.output.replaceChildren();
      const line=(name:string,value:string,entity?:string)=>{
        const p=document.createElement("p"),strong=document.createElement("strong");
        strong.textContent=name;
        p.append(strong," · ",value);
        if (entity) {
          const source=document.createElement("button");
          source.type="button";
          const friendly=hass.states?.[entity]?.attributes?.friendly_name;
          source.textContent=typeof friendly === "string" && friendly ? friendly : entity;
          source.title=entity;
          source.onclick=()=>source.dispatchEvent(new CustomEvent("hass-more-info",{
            detail:{entityId:entity},bubbles:true,composed:true,
          }));
          p.append(" · ",source);
        }
        this.output.append(p);
      };
      const duration=(seconds:number)=>formatQualityDuration(seconds,locale.language);
      if (report.buckets?.length) this.output.append(this.charts(report,hass,locale,Number(this.period.value),request));
      for (const role of ["lan","wan"] as const) {
        const r=report.networks[role], measured=r.available+r.down;
        const availability = measured ? (r.available/measured).toLocaleString(locale.language,
          {style:"percent",maximumFractionDigits:2}) : m.unknown;
        const coverage=formatTopologyMessage(m.quality.coverage,locale.language,{
          observed:duration(measured),period:duration(measured+r.unknown),
        });
        line(role==="lan" ? m.quality.local_network : "Internet",availability+" · "+coverage);
        line(m.quality.outages,r.outages.length.toLocaleString(locale.language)+" · "+duration(r.down));
        // Degraded time is part of the availability above: say so next to its duration.
        if (r.degraded) line(m.lan_status.degraded,duration(r.degraded)+" · "+m.quality.degraded_available);
        line(m.quality.unmeasured,duration(r.unknown));
        for (const [from,to] of r.outages.slice(-10).reverse()) {
          const time = new Date(from*1000).toLocaleString(locale.language,{timeZone:hass.locale?.time_zone==="local" ? undefined : hass.config?.time_zone});
          line(time,duration(to-from));
          const sample = role === "wan" && report.correlation?.find(item=>item.start===from);
          if (sample) line(this.equipment.selectedOptions[0].textContent || "",[
            m.statuses.online+" "+duration(sample.online),m.statuses.offline+" "+duration(sample.offline),
            m.quality.unmeasured+" "+duration(sample.unknown)].join(" · "));
        }
      }
      for (const role of ["latency","download","upload"] as const) {
        const metric=report.metrics[role];
        const value = role === "latency" ? metric?.median : metric?.mean;
        const label = role === "latency" ? m.quality.median_latency : m.metric_labels[role];
        const count=metric?.count ?? 0;
        const samples=formatTopologyMessage(new Intl.PluralRules(locale.language).select(count)==="one"
          ? m.quality.sample_one : m.quality.sample_other, locale.language,{count});
        // Rates are means over the period, unlike the header's last reading: say so.
        const amount=value===undefined || !metric ? "" : value.toLocaleString(locale.language,{maximumFractionDigits:2})+" "+metric.unit;
        const reading=!amount ? m.quality.unmeasured : role === "latency" ? amount
          : formatTopologyMessage(m.quality.mean,locale.language,{value:amount});
        line(label,[reading,samples,this.discarded(metric?.discarded,locale)].filter(Boolean).join(" · "),report.metric_sources?.[role]);
      }
      if (!report.patterns?.length) line(m.patterns.title,this.period.value==="1" ? m.patterns.longer : m.patterns.empty);
      for (const pattern of report.patterns ?? []) {
        const label={latency:m.quality.median_latency,wan:"Internet",lan:m.quality.local_network,degraded:m.lan_status.degraded}[pattern.kind];
        const interval=String(pattern.hour).padStart(2,"0")+":00–"+String(pattern.hour+4).padStart(2,"0")+":00";
        const detail=[label,interval,pattern.dates.join(", ")];
        if (pattern.median!==undefined && pattern.baseline!==undefined) {
          detail.push(pattern.median.toLocaleString(locale.language)+" ms",m.patterns.baseline+" "+pattern.baseline.toLocaleString(locale.language)+" ms",
            formatTopologyMessage(m.quality.sample_other,locale.language,{count:pattern.count}));
        } else detail.push(m.quality.outages+" · "+pattern.count.toLocaleString(locale.language));
        line(m.patterns.title,detail.join(" · "),pattern.kind==="latency" ? report.metric_sources?.latency : undefined);
      }
    } catch {
      if (request===this.request) this.output.textContent=m.diagnosis.unavailable;
    }
  }

  // One strip per network (a bucket per hour or per day) and two line charts for the
  // measurements. Selecting a bucket shows its figures below the charts.
  // Readings left out of the figures because they cannot be a round trip (over 10 s).
  private discarded(count:number|undefined, locale:ReturnType<typeof topologyLocale>) {
    if (!count) return "";
    const m=locale.messages.quality;
    return formatTopologyMessage(new Intl.PluralRules(locale.language).select(count)==="one" ? m.discarded_one : m.discarded_other,
      locale.language,{count});
  }
  private charts(report:QualityReport, hass:TopologyHass, locale:ReturnType<typeof topologyLocale>, days:number, request:number) {
    const m=locale.messages, buckets=report.buckets ?? [];
    const zone=hass.locale?.time_zone==="local" ? undefined : hass.config?.time_zone;
    const when=new Intl.DateTimeFormat(locale.language, days===1 ? {hour:"2-digit",minute:"2-digit",timeZone:zone}
      : {weekday:"short",day:"numeric",month:"short",timeZone:zone});
    const percent=(value:number)=>value.toLocaleString(locale.language,{style:"percent",maximumFractionDigits:1});
    const duration=(seconds:number)=>formatQualityDuration(seconds,locale.language);
    const box=document.createElement("div");
    box.className="quality-charts";
    const detail=document.createElement("div");
    detail.className="quality-bucket";
    detail.setAttribute("aria-live","polite");
    detail.textContent=m.quality.bucket_hint;
    // A period's figures: its date first, then one item per network and per measurement.
    const describeParts=(bucket:QualityBucket)=>{
      const parts=[when.format(bucket.start*1000)];
      for (const role of ["wan","lan"] as const) {
        const n=bucket.networks[role];
        if (!n) continue;
        const measured=n.available+n.down;
        parts.push((role==="wan" ? "Internet" : m.quality.local_network)+" "+(measured ? percent(n.available/measured) : m.unknown)
          +(n.outages ? " · "+formatTopologyMessage(new Intl.PluralRules(locale.language).select(n.outages)==="one" ? m.quality.bucket_outages_one : m.quality.bucket_outages_other,locale.language,{count:n.outages})+" ("+duration(n.down)+")" : "")
          +(n.unknown ? " · "+m.quality.unmeasured+" "+duration(n.unknown) : ""));
      }
      for (const role of ["latency","download","upload"] as const) {
        const metric=bucket.metrics[role], unit=report.metrics[role]?.unit;
        if (!metric || !unit) continue;
        const samples=formatTopologyMessage(new Intl.PluralRules(locale.language).select(metric.count)==="one"
          ? m.quality.sample_one : m.quality.sample_other, locale.language,{count:metric.count});
        const reading=metric.value===null ? m.quality.unmeasured
          : metric.value.toLocaleString(locale.language,{maximumFractionDigits:1})+" "+unit;
        parts.push((role==="latency" ? m.quality.median_latency : m.metric_labels[role])+" "+reading
          +" ("+[samples,this.discarded(metric.discarded,locale)].filter(Boolean).join(", ")+")");
      }
      return parts;
    };
    const describe=(bucket:QualityBucket)=>describeParts(bucket).join(" · ");
    // The selected period reads as a short list, easier to scan than one line on a phone; time
    // without a measurement says where it comes from.
    const show=(bucket:QualityBucket)=>{
      const [date,...items]=describeParts(bucket), title=document.createElement("strong"), list=document.createElement("ul");
      title.textContent=date;
      list.className="quality-bucket-items";
      for (const text of items) list.append(Object.assign(document.createElement("li"),{textContent:text}));
      const unmeasured=(["wan","lan"] as const).some(role=>(bucket.networks[role]?.unknown ?? 0)>0);
      detail.replaceChildren(title,list,...(unmeasured ? [Object.assign(document.createElement("small"),{textContent:m.quality.unmeasured_reason})] : []));
    };
    for (const role of ["wan","lan"] as const) {
      if (!buckets.some(bucket=>bucket.networks[role])) continue;
      const caption=document.createElement("span");
      caption.className="quality-caption";
      caption.textContent=(role==="wan" ? "Internet" : m.quality.local_network)+" · "+m.quality.availability;
      const strip=document.createElement("div");
      strip.className="quality-strip";
      strip.style.setProperty("--buckets",String(buckets.length));
      for (const bucket of buckets) {
        const n=bucket.networks[role], cell=document.createElement("button");
        cell.type="button";
        const state=qualityState(n);
        cell.dataset.state=state;
        cell.setAttribute("aria-label",describe(bucket));
        cell.title=when.format(bucket.start*1000);
        cell.onclick=()=>{
          show(bucket);
          for (const other of box.querySelectorAll<HTMLElement>("[aria-pressed=true]")) other.setAttribute("aria-pressed","false");
          cell.setAttribute("aria-pressed","true");
          console.debug("[ha_network_center] Opened a quality period: days=%d",days);
        };
        cell.setAttribute("aria-pressed","false");
        strip.append(cell);
      }
      box.append(caption,strip);
    }
    const line=(title:string, series:{role:"latency"|"download"|"upload";name:string}[])=>{
      const present=series.filter(item=>buckets.some(bucket=>bucket.metrics[item.role]?.value!=null));
      if (!present.length) return;
      const values=present.flatMap(item=>buckets.map(bucket=>bucket.metrics[item.role]?.value ?? NaN)).filter(Number.isFinite);
      const top=Math.max(...values) || 1, width=300, height=60, step=buckets.length>1 ? width/(buckets.length-1) : 0;
      const ns="http://www.w3.org/2000/svg", svg=document.createElementNS(ns,"svg");
      svg.setAttribute("viewBox",`0 0 ${width} ${height+2}`);
      svg.setAttribute("preserveAspectRatio","none");
      svg.setAttribute("role","img");
      const unit=report.metrics[present[0].role]?.unit ?? "";
      svg.setAttribute("aria-label",title+" · "+present.map(item=>item.name).join(", ")+" · max "
        +top.toLocaleString(locale.language,{maximumFractionDigits:1})+" "+unit);
      present.forEach((item,index)=>{
        // A bucket without samples breaks the line instead of joining its neighbours.
        let path="", open=false;
        buckets.forEach((bucket,position)=>{
          const metric=bucket.metrics[item.role];
          if (metric?.value==null) { open=false; return; }
          const x=(buckets.length>1 ? position*step : width/2).toFixed(1), y=(height+1-metric.value/top*height).toFixed(1);
          path+=(open ? "L" : "M")+x+" "+y;
          open=true;
        });
        const stroke=document.createElementNS(ns,"path");
        stroke.setAttribute("d",path);
        stroke.setAttribute("class","quality-line quality-line-"+index);
        stroke.setAttribute("vector-effect","non-scaling-stroke");
        svg.append(stroke);
      });
      const caption=document.createElement("span");
      caption.className="quality-caption";
      // A single series is named by the chart title; two series name themselves.
      caption.textContent=(present.length>1 ? title+" · "+present.map(item=>item.name).join(" / ") : title)+" ("+unit+")"
        +" · max "+top.toLocaleString(locale.language,{maximumFractionDigits:1});
      box.append(caption,svg);
    };
    line(m.quality.median_latency,[{role:"latency",name:m.quality.median_latency}]);
    line(m.quality.rates,[{role:"download",name:m.metric_labels.download},{role:"upload",name:m.metric_labels.upload}]);
    const bounds=document.createElement("span");
    bounds.className="quality-caption quality-bounds";
    bounds.textContent=when.format(buckets[0].start*1000)+" – "+when.format(buckets[buckets.length-1].start*1000);
    box.append(bounds,detail);
    this.enhance(box,report,hass,locale,days,request,describe,buckets.map((_,index)=>index));
    return box;
  }

  // Replaces the simple drawing with the ECharts one once its module has loaded. The period
  // buttons stay in the page for the keyboard and screen readers, and show while focused.
  private enhance(box:HTMLElement, report:QualityReport, hass:TopologyHass, locale:ReturnType<typeof topologyLocale>,
                  days:number, request:number, describe:(bucket:QualityBucket)=>string, indexes:number[]) {
    const buckets=report.buckets ?? [], m=locale.messages;
    void loadQualityCharts().then(module=>{
      if (request!==this.request || !box.isConnected) return;
      const style=getComputedStyle(this.element);
      const css=(name:string,fallback:string)=>style.getPropertyValue(name).trim() || fallback;
      const state=qualityState;
      const model={days,language:locale.language,
        timeZone:hass.locale?.time_zone==="local" ? undefined : hass.config?.time_zone,
        periods:buckets.map(bucket=>({start:bucket.start,end:bucket.end,
          wan:bucket.networks.wan ? state(bucket.networks.wan) : undefined,
          lan:bucket.networks.lan ? state(bucket.networks.lan) : undefined,
          latency:bucket.metrics.latency?.value ?? null,download:bucket.metrics.download?.value ?? null,
          upload:bucket.metrics.upload?.value ?? null,text:describe(bucket)})),
        labels:{internet:"Internet",local:m.quality.local_network,latency:m.quality.median_latency,rates:m.quality.rates,
          download:m.metric_labels.download,upload:m.metric_labels.upload,summary:m.quality.title,
          latencyUnit:report.metrics.latency?.unit ?? "ms",rateUnit:report.metrics.download?.unit ?? report.metrics.upload?.unit ?? ""},
        colors:{text:css("--primary-text-color","#212121"),surface:css("--card-background-color","#fff"),
          secondary:css("--secondary-text-color","#727272"),divider:css("--divider-color","#e0e0e0"),
          available:css("--success-color","#43a047"),degraded:css("--warning-color","#ffa600"),down:css("--error-color","#db4437"),
          unknown:css("--disabled-color","#bdbdbd"),latency:css("--info-color","#039be5"),download:css("--info-color","#039be5"),
          upload:css("--accent-color","#ff9800"),font:style.fontFamily},
        reducedMotion:matchMedia("(prefers-reduced-motion: reduce)").matches};
      const host=document.createElement("div");
      host.className="quality-echarts";
      box.prepend(host);
      box.classList.add("quality-charts-enhanced");
      const cells=[...box.querySelectorAll<HTMLButtonElement>(".quality-strip button")];
      const drawing=module.drawQualityCharts(host,model,index=>cells[indexes.indexOf(index)]?.click());
      this.drawing=drawing;
      // Selecting a period, from the chart or from its button, shades it on the charts.
      cells.forEach((cell,position)=>cell.addEventListener("click",()=>drawing.select(indexes[position])));
      const pressed=cells.findIndex(cell=>cell.getAttribute("aria-pressed")==="true");
      if (pressed>=0) drawing.select(indexes[pressed]);
      console.debug("[ha_network_center] Drew the quality charts: periods=%d",buckets.length);
    },()=>{
      console.warn("[ha_network_center] Quality charts unavailable: simple drawing kept");
    });
  }
}
