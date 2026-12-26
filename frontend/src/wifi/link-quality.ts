/**
 * The quality of one equipment's link, as Home Assistant already holds it: the Wi-Fi signal
 * its router or the device itself reports, the rate its radio negotiated, and the response
 * time of the Uptime Kuma monitor bound to the record. Nothing is measured from here; the
 * figures come with the snapshot, and only the response time has a history to draw.
 */
type SignalLevel = "good" | "fair" | "weak";
interface LinkQuality {
  signal_dbm?: number; signal_level?: SignalLevel; signal_source?: "router" | "device";
  // An old measurement says so, with the time it was taken; a fresh one gives its time in the record's details.
  signal_stale?: boolean; signal_at?: number;
  rate_down_mbps?: number; rate_up_mbps?: number;
  response_ms?: number; response_entity?: string; response_level?: "fast" | "fair" | "slow";
}
interface LinkHistory { entity_id: string; start: number; end: number; bucket_seconds: number; samples: number; points: [number, number | null][] }

/** A signal in dBm, with a true minus sign. */
const dbmText = (language: string, dbm: number) => (dbm < 0 ? "−" : "") + Math.abs(Math.round(dbm)).toLocaleString(language);

/** Three bars, filled according to the level: the picture of a signal beside its figure. */
function signalBars(level: SignalLevel) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 14 12");
  svg.setAttribute("class", "signal-bars");
  svg.setAttribute("aria-hidden", "true");
  svg.dataset.level = level;
  const filled = level === "good" ? 3 : level === "fair" ? 2 : 1;
  for (let index = 0; index < 3; index++) {
    const bar = document.createElementNS("http://www.w3.org/2000/svg", "rect");
    const height = 4 + index * 4;
    bar.setAttribute("x", String(index * 5));
    bar.setAttribute("y", String(12 - height));
    bar.setAttribute("width", "4");
    bar.setAttribute("height", String(height));
    bar.setAttribute("rx", "1");
    if (index >= filled) bar.setAttribute("class", "signal-bar-empty");
    svg.append(bar);
  }
  return svg;
}

/** The negotiated rates of a link, towards the client then from it; empty when the router gives neither. */
function negotiatedText(language: string, quality: LinkQuality) {
  return [quality.rate_down_mbps == null ? "" : "↓ " + rateText(language, quality.rate_down_mbps),
    quality.rate_up_mbps == null ? "" : "↑ " + rateText(language, quality.rate_up_mbps)].filter(Boolean).join(" · ");
}

/** The last 24 hours of a response time as one line; a half hour without a value breaks it. */
function responseSparkline(history: LinkHistory, label: string) {
  const values = history.points.map(point => point[1]).filter((value): value is number => value != null);
  if (values.length < 2) return null;
  const width = 160, height = 28, top = Math.max(...values), bottom = Math.min(...values), span = Math.max(top - bottom, 1);
  const step = width / Math.max(history.points.length - 1, 1);
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.setAttribute("class", "response-sparkline");
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", label);
  svg.setAttribute("preserveAspectRatio", "none");
  let path = "", open = false;
  history.points.forEach(([, value], index) => {
    if (value == null) { open = false; return; }
    const x = (index * step).toFixed(1), y = (height - 3 - (value - bottom) / span * (height - 6)).toFixed(1);
    path += (open ? "L" : "M") + x + " " + y;
    open = true;
  });
  const line = document.createElementNS("http://www.w3.org/2000/svg", "path");
  line.setAttribute("d", path);
  svg.append(line);
  return svg;
}
