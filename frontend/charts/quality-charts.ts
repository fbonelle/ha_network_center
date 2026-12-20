// Quality charts of the Network Center panel, drawn with Apache ECharts.
//
// This module is bundled on its own (build.mjs) and loaded by the panel only when the
// Quality tab opens, so the cards and the other tabs never download the library. It
// receives a ready-made model: localized labels, resolved theme colours and one entry per
// period, and draws the measurements only: the availability strips above them are the
// panel's own buttons. The plots line up with them: the same left gutter, and one column of
// equal width per period, so the first and last periods, cut by the start and the end of the
// report, are as easy to read and to select as the others.
// qualityChartOptions() is pure, so it can be tested without a browser.
import { use, init, type ComposeOption, type ECharts } from "echarts/core";
import { LineChart, type LineSeriesOption } from "echarts/charts";
import {
  AriaComponent, DataZoomComponent, GraphicComponent, GridComponent, LegendComponent, MarkAreaComponent, TooltipComponent,
  type AriaComponentOption, type DataZoomComponentOption, type GraphicComponentOption, type GridComponentOption,
  type LegendComponentOption, type TooltipComponentOption,
} from "echarts/components";
import { SVGRenderer } from "echarts/renderers";

use([LineChart, AriaComponent, DataZoomComponent, GraphicComponent, GridComponent, LegendComponent, MarkAreaComponent, TooltipComponent, SVGRenderer]);

type QualityOption = ComposeOption<LineSeriesOption | AriaComponentOption | DataZoomComponentOption
  | GraphicComponentOption | GridComponentOption | LegendComponentOption | TooltipComponentOption>;

export interface QualityChartPeriod {
  // When the period starts, in seconds: it names the period on the axis.
  start: number;
  // Median latency and mean rates; null when the period has no valid reading.
  latency?: number | null; download?: number | null; upload?: number | null;
  // Localized text of the period, shown in the tooltip and read by assistive technology.
  text: string;
}

export interface QualityChartModel {
  days: number; language: string; timeZone?: string;
  // The 12 or 24 hours of the reader's Home Assistant profile; undefined follows the language.
  hour12?: boolean;
  periods: QualityChartPeriod[];
  // Pixels kept at the left of the plots: the width of the labels beside the availability strips.
  gutter: number;
  labels: {latency: string; download: string; upload: string;
    summary: string; latencyUnit: string; rateUnit: string};
  colors: {text: string; surface: string; secondary: string; divider: string;
    latency: string; download: string; upload: string; font: string};
  reducedMotion: boolean;
}

// Vertical layout in pixels: each plot under the line that names it, the time axis under the last one.
const NAME = 24, PLOT = 104, GAP = 14, AXIS = 26, ZOOM_HEIGHT = 22, RIGHT = 4;

function plots(model: QualityChartModel) {
  const latency = model.periods.some(p => p.latency != null);
  const rates = model.periods.some(p => p.download != null || p.upload != null);
  return {latency, rates, latencyTop: NAME, ratesTop: latency ? NAME + PLOT + GAP + NAME : NAME,
    count: Number(latency) + Number(rates)};
}

export function qualityChartHeight(model: QualityChartModel) {
  const {count} = plots(model);
  return count * (NAME + PLOT) + Math.max(0, count - 1) * GAP + AXIS + (model.days > 1 ? ZOOM_HEIGHT + 12 : 0);
}

export function qualityChartOptions(model: QualityChartModel): QualityOption {
  const {colors, labels, periods} = model;
  const layout = plots(model);
  const number = new Intl.NumberFormat(model.language, {maximumFractionDigits: 1});
  const time = new Intl.DateTimeFormat(model.language, model.days === 1
    ? {hour: "2-digit", minute: "2-digit", timeZone: model.timeZone, ...(model.hour12 === undefined ? {} : {hour12: model.hour12})}
    : {day: "numeric", month: "short", timeZone: model.timeZone});
  // The horizontal axis counts periods: period n spans n to n + 1 and is named by its start.
  const named = (value: number) => {
    const period = Number.isInteger(value) ? periods[value] : undefined;
    return period ? time.format(period.start * 1000) : "";
  };
  const axisText = {color: colors.secondary, fontFamily: colors.font, fontSize: 12};
  const grids: GridComponentOption[] = [];
  const xAxes: QualityOption["xAxis"] = [];
  const yAxes: QualityOption["yAxis"] = [];
  const series: LineSeriesOption[] = [];
  const names: GraphicComponentOption[] = [];
  const line = (role: "latency" | "download" | "upload", gridIndex: number, color: string, dashed = false): LineSeriesOption => ({
    type: "line", name: role === "latency" ? labels.latency : labels[role], xAxisIndex: gridIndex, yAxisIndex: gridIndex,
    showSymbol: periods.length <= 31, showAllSymbol: true, symbolSize: 5, connectNulls: false, color,
    lineStyle: {width: 2, type: dashed ? "dashed" : "solid"},
    data: periods.map((p, index) => [index + .5, p[role] ?? null]),
  });
  // One plot: its name and unit start at the left edge, above it; only the last plot labels the time axis.
  const plot = (top: number, name: string, labelled: boolean) => {
    const index = grids.length;
    grids.push({top, height: PLOT, left: model.gutter, right: RIGHT});
    xAxes.push({type: "value", gridIndex: index, min: 0, max: periods.length, minInterval: 1,
      interval: Math.ceil(periods.length / 6),
      axisLine: {lineStyle: {color: colors.divider}}, axisTick: {show: false}, splitLine: {show: false}, axisPointer: {label: {show: false}},
      // A period is named at its left edge, like under the strips.
      axisLabel: {...axisText, show: labelled, hideOverlap: true, align: "left", formatter: named}});
    yAxes.push({type: "value", gridIndex: index, axisLine: {show: false}, axisTick: {show: false}, axisLabel: {...axisText, formatter: (value: number) => number.format(value)},
      splitLine: {lineStyle: {color: colors.divider, opacity: .6}}, splitNumber: 3});
    names.push({type: "text", left: 0, top: top - NAME + 4, silent: true,
      style: {text: name, fill: colors.secondary, font: "12px " + colors.font}});
    return index;
  };
  if (layout.latency) series.push(line("latency", plot(layout.latencyTop, labels.latency + " · " + labels.latencyUnit, !layout.rates), colors.latency));
  if (layout.rates) {
    // The legend names the two rates on the same line: the plot itself is named by its unit, which fits a phone.
    const index = plot(layout.ratesTop, labels.rateUnit, true);
    series.push(line("download", index, colors.download), line("upload", index, colors.upload, true));
  }
  const axes = grids.map((_, index) => index);
  const find = (position: number) => periods[Math.min(periods.length - 1, Math.max(0, Math.floor(position)))];
  return {
    animation: !model.reducedMotion,
    aria: {enabled: true, label: {description: labels.summary}},
    textStyle: {fontFamily: colors.font, color: colors.text},
    grid: grids, xAxis: xAxes, yAxis: yAxes, series, graphic: names,
    // The two rates are told apart on the line that carries their unit, at its right end.
    legend: layout.rates ? {top: layout.ratesTop - NAME, right: RIGHT, itemWidth: 18, itemHeight: 8, itemGap: 8,
      textStyle: axisText, data: [labels.download, labels.upload]} : undefined,
    axisPointer: {link: [{xAxisIndex: "all"}], lineStyle: {color: colors.secondary}},
    tooltip: {trigger: "axis", confine: true, axisPointer: {type: "line"},
      backgroundColor: colors.surface, borderColor: colors.divider, textStyle: {color: colors.text, fontSize: 12},
      extraCssText: "max-width:min(28rem,80vw);white-space:normal",
      formatter: (params: unknown) => {
        const item = (Array.isArray(params) ? params[0] : params) as {axisValue?: number; value?: unknown[]};
        const position = Number(item?.axisValue ?? (item?.value as number[] | undefined)?.[0]);
        const text = find(position)?.text ?? "";
        // The text is built by the panel from its own catalogs and numbers; escape it anyway.
        return text.replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"})[c]!);
      }},
    dataZoom: model.days > 1 ? [
      {type: "inside", xAxisIndex: axes, filterMode: "none"},
      {type: "slider", xAxisIndex: axes, filterMode: "none", height: ZOOM_HEIGHT, bottom: 6, left: model.gutter, right: RIGHT,
        borderColor: colors.divider, textStyle: axisText, labelFormatter: (value: number) => named(Math.min(periods.length - 1, Math.round(value)))},
    ] : [{type: "inside", xAxisIndex: axes, filterMode: "none"}],
  };
}

// Shades the selected period across every plot; null clears the shading.
export function selectionOptions(model: QualityChartModel, index: number | null) {
  const options = qualityChartOptions(model);
  const markArea = index !== null && model.periods[index] ? {silent: true, itemStyle: {color: model.colors.secondary, opacity: .16},
    data: [[{xAxis: index}, {xAxis: index + 1}]]} : {data: []};
  // One shading per plot: a second series on the same axis would darken it twice.
  const seen = new Set<number>();
  return {series: (options.series as {xAxisIndex?: number}[]).map(series => {
    const axis = series.xAxisIndex ?? 0;
    if (seen.has(axis)) return {markArea: {data: []}};
    seen.add(axis);
    return {markArea};
  })};
}

// Draws the plots in `host` and reports the period selected with a click or a tap anywhere on a plot.
export function drawQualityCharts(host: HTMLElement, model: QualityChartModel, select: (index: number) => void) {
  let current = model, selected: number | null = null;
  host.style.height = qualityChartHeight(current) + "px";
  const chart: ECharts = init(host, undefined, {renderer: "svg", locale: model.language.startsWith("fr") ? "FR" : "EN"});
  chart.setOption(qualityChartOptions(current));
  chart.getZr().on("click", event => {
    const point = [event.offsetX, event.offsetY];
    const grid = (chart.getOption().grid as unknown[]).findIndex((_, gridIndex) => chart.containPixel({gridIndex}, point));
    if (grid < 0) return;
    const index = Math.floor(Number(chart.convertFromPixel({xAxisIndex: grid}, point[0])));
    if (current.periods[index]) select(index);
  });
  const resize = new ResizeObserver(() => chart.resize());
  resize.observe(host);
  return {
    // Shows which period the figures beside the plots belong to.
    select(index: number) { selected = index; chart.setOption(selectionOptions(current, index)); },
    // Follows the gutter of the availability strips when the page changes width.
    layout(gutter: number) {
      if (gutter === current.gutter) return;
      current = {...current, gutter};
      chart.setOption(qualityChartOptions(current));
      if (selected !== null) chart.setOption(selectionOptions(current, selected));
    },
    dispose() { resize.disconnect(); chart.dispose(); },
  };
}
