// Overview: network summary at the top of every view.

interface LanTopologyView {
  renderOverview: typeof lanTopologyRenderOverview;
  elapsed: typeof lanTopologyElapsed;
}

LanTopologyView.prototype.renderOverview = lanTopologyRenderOverview;
LanTopologyView.prototype.elapsed = lanTopologyElapsed;

// Header shared by every view: the network health as an icon and a sentence,
// then the Internet connection and its measurements as small tiles.
function lanTopologyRenderOverview(this: LanTopologyView) {
  const lan = this.snapshot?.lan;
  const lanStatus: Record<string, string> = this.messages.lan_status;
  // A healthy network with open incidents (on a device outside the supervised tree,
  // or of normal importance) is shown as needing attention, never as all clear.
  const openIncidents = this.snapshot?.incidents?.length ?? 0;
  const health = lan?.status === "ok" && openIncidents ? "degraded" : lan?.status ?? "unknown";
  this.cardHeader.dataset.health = health;
  const icons: Record<string, string> = {ok:"mdi:check", degraded:"mdi:exclamation", down:"mdi:close",
    maintenance:"mdi:wrench", unknown:"mdi:help"};
  this.cardSignal.querySelector("ha-icon")?.setAttribute("icon", icons[health] ?? icons.unknown);
  const wan = this.snapshot?.wan;
  const wanStatus: Record<string, string> = this.messages.wan_status;
  const metricLabels: Record<string, string> = this.messages.metric_labels;
  const shown = this.config.show_network_status ?? !this.soberHeader;
  this.headerSummary.hidden = !shown || !lan;
  if (lan && shown) {
    // Online equipment out of every supervised one, intended states included, so that the
    // header, the phone line, the filters and the Journal give the same total; those that
    // do not answer, then the intended states, follow. A known offline state is never
    // counted as answering.
    const {online = 0, offline = 0, unreachable = 0, sleeping = 0, maintenance = 0, powered_off = 0, unknown = 0} = lan.counts ?? {};
    const intended = sleeping + maintenance + powered_off;
    const supervised = (lan.counts?.supervised ?? 0) + intended;
    const plural = new Intl.PluralRules(this.locale.language);
    const forms = this.messages.network_health;
    const status = lan.status === "ok" && openIncidents ? this.messages.lan_watch : lanStatus[health] ?? this.messages.unknown;
    const down = offline + unreachable;
    const parts = [status, this.format(plural.select(supervised) === "one" ? forms.one : forms.other, {
      online: online.toLocaleString(this.locale.language), supervised: supervised.toLocaleString(this.locale.language)})];
    if (down) parts.push(this.format(plural.select(down) === "one" ? this.messages.network_down.one : this.messages.network_down.other,
      {count: down.toLocaleString(this.locale.language)}));
    // Equipment without news is counted apart, never among those that do not answer.
    const silent = unknown ? this.format(plural.select(unknown) === "one" ? this.messages.silent.header_one
      : this.messages.silent.header_other, {count: unknown.toLocaleString(this.locale.language)}) : "";
    if (silent) parts.push(silent);
    // Sleeping, maintained and powered-off equipment is named apart: the parts add up to the total.
    if (intended) parts.push(this.format(plural.select(intended) === "one" ? this.messages.network_intended.one
      : this.messages.network_intended.other, {count: intended.toLocaleString(this.locale.language)}));
    const incidentForms = this.messages.incidents_in_progress;
    const incidents = openIncidents ? this.format(new Intl.PluralRules(this.locale.language).select(openIncidents) === "one"
      ? incidentForms.one : incidentForms.other, {count: openIncidents.toLocaleString(this.locale.language)}) : "";
    // On a phone the same counts read in one short line (the Incidents tab carries its own count):
    // "À surveiller · 36/41 en ligne · 3 hors ligne · 2 en veille".
    const short = [status, this.format(this.messages.network_compact, {
      online: online.toLocaleString(this.locale.language), supervised: supervised.toLocaleString(this.locale.language)})];
    if (down) short.push(parts[2]);
    if (silent) short.push(silent);
    if (intended) short.push(intended === sleeping
      ? this.format(plural.select(sleeping) === "one" ? this.messages.network_sleeping.one : this.messages.network_sleeping.other,
        {count: sleeping.toLocaleString(this.locale.language)})
      : parts[parts.length - 1]);
    // The count without news stands out in the warning colour, in both forms of the line.
    const line = (className: string, items: string[]) => {
      const span = document.createElement("span");
      span.className = className;
      items.forEach((item, index) => {
        if (index) span.append(" · ");
        if (item !== silent) { span.append(item); return; }
        const mark = document.createElement("span");
        mark.className = "summary-silent";
        mark.textContent = item;
        span.append(mark);
      });
      return span;
    };
    const full = line("summary-full", incidents ? [...parts, incidents] : parts);
    const compact = line("summary-short", short);
    this.headerSummary.replaceChildren(full, compact);
  } else this.headerSummary.replaceChildren();
  if (this.snapshot?.paused_since) {
    this.cardHeader.dataset.health = "unknown";
    this.cardSignal.querySelector("ha-icon")?.setAttribute("icon", "mdi:pause");
    this.headerSummary.hidden = false;
    this.headerSummary.textContent = this.messages.inventory.paused + " · " +
      new Date(this.snapshot.paused_since * 1000).toLocaleString(this.locale.language);
  }
  this.overview.replaceChildren();
  this.overview.hidden = !shown || !wan || wan.status === "not_configured";
  if (this.overview.hidden || !wan) return;
  const tile = (label: string, value: string, unit?: string, state?: string) => {
    const item = document.createElement("span");
    item.className = "header-tile";
    if (state) item.dataset.health = state;
    const name = document.createElement("small");
    name.textContent = label;
    const reading = document.createElement("strong");
    reading.textContent = value;
    if (unit) {
      const suffix = document.createElement("small");
      suffix.textContent = " " + unit;
      reading.append(suffix);
    }
    item.append(name, reading);
    return item;
  };
  const access = this.accessLabel(wan.access);
  this.overview.append(tile("Internet", (wanStatus[wan.status] ?? this.messages.unknown) + (access ? " · " + access : ""),
    undefined, wan.status));
  if (this.config.compact) return;
  // The header shows the traffic of the moment, named so it is not read as the line capacity.
  const headerLabels: Record<string, string> = this.messages.header_metrics;
  for (const [role, label] of Object.entries(metricLabels)) {
    if (!wan.quality[role] || wan.quality[role] === "not_configured") continue;
    const metric = wan.metrics[role];
    const name = headerLabels[role] ?? label;
    // A reading the integration rejects as a failed measurement (a latency over ten seconds)
    // says so rather than showing the probe's timeout as a round trip.
    const reading = metric
      ? tile(name, metric.value.toLocaleString(this.locale.language), metric.unit)
      : tile(name, wan.quality[role] === "failed_measurement" ? this.messages.failed_measurement : this.messages.no_measurement);
    const hint = headerLabels[role + "_hint"];
    if (hint) reading.title = hint;
    this.overview.append(reading);
  }
}

// One filter chip: a pressed state, a name and a count. Pressing it runs the action.
// Elapsed time as days and hours (or hours and minutes under a day), in the reader's language.
function lanTopologyElapsed(this: LanTopologyView, seconds: number) {
  // The same units and spacing as the quality report, to the minute.
  const minutes = Math.max(0, Math.floor(seconds / 60));
  return minutes ? formatQualityDuration(minutes * 60, this.locale.language)
    : (0).toLocaleString(this.locale.language, {style: "unit", unit: "minute", unitDisplay: "short"});
}
