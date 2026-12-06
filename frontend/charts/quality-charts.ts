// Quality charts of the Network Center panel, drawn with Apache ECharts.
//
// This module is bundled on its own (build.mjs) and loaded by the panel only when the
// Quality tab opens, so the cards and the other tabs never download the library. It
// receives a ready-made model: localized labels, resolved theme colours and one entry per
// period. qualityChartOptions() is pure, so it can be tested without a browser.
import { use, init, type ComposeOption, type ECharts } from "echarts/core";
import { CustomChart, LineChart, type CustomSeriesOption, type LineSeriesOption } from "echarts/charts";
import {
  AriaComponent, DataZoomComponent, GridComponent, LegendComponent, MarkAreaComponent, TooltipComponent,
  type AriaComponentOption, type DataZoomComponentOption, type GridComponentOption,
  type LegendComponentOption, type TooltipComponentOption,
} from "echarts/components";
import { SVGRenderer } from "echarts/renderers";

use([CustomChart, LineChart, AriaComponent, DataZoomComponent, GridComponent, LegendComponent, MarkAreaComponent, TooltipComponent, SVGRenderer]);

type QualityOption = ComposeOption<CustomSeriesOption | LineSeriesOption | AriaComponentOption | DataZoomComponentOption
  | GridComponentOption | LegendComponentOption | TooltipComponentOption>;

export type PeriodState = "available" | "degraded" | "down" | "unknown";

export interface QualityChartPeriod {
  start: number; end: number;
  // Availability state per network; absent when the network has no source.
  wan?: PeriodState; lan?: PeriodState;
  // Median latency and mean rates; null when the period has no valid reading.
  latency?: number | null; download?: number | null; upload?: number | null;
  // Localized text of the period, shown in the tooltip and read by assistive technology.
  text: string;
}

export interface QualityChartModel {
  days: number; language: string; timeZone?: string;
  periods: QualityChartPeriod[];
  labels: {internet: string; local: string; latency: string; rates: string; download: string; upload: string;
    summary: string; latencyUnit: string; rateUnit: string};
  colors: {text: string; surface: string; secondary: string; divider: string; available: string; degraded: string; down: string;
    unknown: string; latency: string; download: string; upload: string; font: string};
  reducedMotion: boolean;
}

// Vertical layout in pixels: availability rows, then the latency and the rate charts.
const AVAILABILITY_TOP = 8, ROW = 18, LATENCY_TOP = 78, LINE_HEIGHT = 84, RATES_TOP = 196, ZOOM_HEIGHT = 22;

export function qualityChartHeight(model: QualityChartModel) {
  const rates = model.periods.some(p => p.download != null || p.upload != null);
  const latency = model.periods.some(p => p.latency != null);
  const bottom = (rates ? RATES_TOP + LINE_HEIGHT : latency ? LATENCY_TOP + LINE_HEIGHT : AVAILABILITY_TOP + 2 * ROW + 24) + 28;
  return bottom + (model.days > 1 ? ZOOM_HEIGHT + 12 : 0);
}

export function qualityChartOptions(model: QualityChartModel): QualityOption {
  const {colors, labels, periods} = model;
  const networks = (["lan", "wan"] as const).filter(key => periods.some(p => p[key]));
  const hasLatency = periods.some(p => p.latency != null);
  const hasRates = periods.some(p => p.download != null || p.upload != null);
  const number = new Intl.NumberFormat(model.language, {maximumFractionDigits: 1});
  const time = new Intl.DateTimeFormat(model.language, model.days === 1
    ? {hour: "2-digit", minute: "2-digit", timeZone: model.timeZone}
    : {day: "numeric", month: "short", timeZone: model.timeZone});
  const first = periods[0]?.start ?? 0, last = periods.at(-1)?.end ?? 1;
  const middle = (p: QualityChartPeriod) => (p.start + p.end) / 2 * 1000;
  const stateColor = (state?: PeriodState) => state ? colors[state] : colors.unknown;
  const axisText = {color: colors.secondary, fontFamily: colors.font, fontSize: 12};
  const grids: GridComponentOption[] = [{top: AVAILABILITY_TOP, height: networks.length * ROW, left: 96, right: 16}];
  const xAxes: QualityOption["xAxis"] = [];
  const yAxes: QualityOption["yAxis"] = [];
  const series: (CustomSeriesOption | LineSeriesOption)[] = [];
  const timeAxis = (gridIndex: number, labelled: boolean) => ({
    type: "time" as const, gridIndex, min: first * 1000, max: last * 1000,
    axisLine: {lineStyle: {color: colors.divider}}, axisTick: {show: false}, splitLine: {show: false},
    axisLabel: {...axisText, show: labelled, hideOverlap: true, formatter: (value: number) => time.format(value)},
  });
  xAxes.push(timeAxis(0, !hasLatency && !hasRates));
  yAxes.push({type: "category", gridIndex: 0, data: networks.map(key => key === "wan" ? labels.internet : labels.local),
    axisLine: {show: false}, axisTick: {show: false}, axisLabel: axisText});
  // One rectangle per period and network, spanning the period on the shared time axis.
  series.push({
    type: "custom", xAxisIndex: 0, yAxisIndex: 0, name: labels.summary,
    encode: {x: [0, 1], y: 2},
    data: periods.flatMap((p, index) => networks.map((key, row) => ({value: [p.start * 1000, p.end * 1000, row, index],
      itemStyle: {color: stateColor(p[key])}}))),
    renderItem: (params, api) => {
      const start = api.coord([api.value(0), api.value(2)]), end = api.coord([api.value(1), api.value(2)]);
      const size = api.size?.([0, 1]) as number[];
      const height = size[1] * 0.78;
      return {type: "rect", shape: {x: start[0] + 1, y: start[1] - height / 2, width: Math.max(1, end[0] - start[0] - 2), height, r: 3},
        style: api.style(), emphasis: {style: {stroke: colors.text, lineWidth: 1.5}}};
    },
  } as CustomSeriesOption);
  const line = (role: "latency" | "download" | "upload", gridIndex: number, color: string, dashed = false): LineSeriesOption => ({
    type: "line", name: role === "latency" ? labels.latency : labels[role], xAxisIndex: gridIndex, yAxisIndex: gridIndex,
    showSymbol: periods.length <= 31, symbolSize: 5, connectNulls: false, color,
    lineStyle: {width: 2, type: dashed ? "dashed" : "solid"},
    data: periods.map(p => [middle(p), p[role] ?? null]),
  });
  // The unit ends at the axis line, in the left margin, so the legend on the right never covers it on a phone.
  const valueAxis = (gridIndex: number, unit: string) => ({type: "value" as const, gridIndex, name: unit,
    nameTextStyle: {...axisText, align: "right" as const, padding: [0, 6, 0, 0]}, axisLabel: {...axisText, formatter: (value: number) => number.format(value)},
    splitLine: {lineStyle: {color: colors.divider, opacity: .6}}, splitNumber: 3});
  if (hasLatency) {
    grids.push({top: LATENCY_TOP, height: LINE_HEIGHT, left: 96, right: 16});
    xAxes.push(timeAxis(grids.length - 1, !hasRates));
    yAxes.push(valueAxis(grids.length - 1, labels.latencyUnit));
    series.push(line("latency", grids.length - 1, colors.latency));
  }
  if (hasRates) {
    grids.push({top: hasLatency ? RATES_TOP : LATENCY_TOP, height: LINE_HEIGHT, left: 96, right: 16});
    xAxes.push(timeAxis(grids.length - 1, true));
    yAxes.push(valueAxis(grids.length - 1, labels.rateUnit));
    series.push(line("download", grids.length - 1, colors.download), line("upload", grids.length - 1, colors.upload, true));
  }
  const axes = grids.map((_, index) => index);
  const find = (stamp: number) => periods.find(p => stamp >= p.start * 1000 && stamp < p.end * 1000) ?? periods.at(-1);
  return {
    animation: !model.reducedMotion,
    aria: {enabled: true, label: {description: labels.summary}},
    textStyle: {fontFamily: colors.font, color: colors.text},
    grid: grids, xAxis: xAxes, yAxis: yAxes, series,
    legend: hasRates ? {top: (hasLatency ? RATES_TOP : LATENCY_TOP) - 22, right: 16, itemWidth: 18, itemHeight: 8, itemGap: 8,
      textStyle: axisText, data: [labels.download, labels.upload]} : undefined,
    axisPointer: {link: [{xAxisIndex: "all"}], lineStyle: {color: colors.secondary}},
    tooltip: {trigger: "axis", confine: true, axisPointer: {type: "line"},
      backgroundColor: colors.surface, borderColor: colors.divider, textStyle: {color: colors.text, fontSize: 12},
      extraCssText: "max-width:min(28rem,80vw);white-space:normal",
      formatter: (params: unknown) => {
        const item = (Array.isArray(params) ? params[0] : params) as {axisValue?: number; value?: unknown[]};
        const stamp = Number(item?.axisValue ?? (item?.value as number[] | undefined)?.[0]);
        const text = find(stamp)?.text ?? "";
        // The text is built by the panel from its own catalogs and numbers; escape it anyway.
        return text.replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"})[c]!);
      }},
    dataZoom: model.days > 1 ? [
      {type: "inside", xAxisIndex: axes, filterMode: "none"},
      {type: "slider", xAxisIndex: axes, filterMode: "none", height: ZOOM_HEIGHT, bottom: 6,
        borderColor: colors.divider, textStyle: axisText, labelFormatter: (value: number) => time.format(value)},
    ] : [{type: "inside", xAxisIndex: axes, filterMode: "none"}],
  };
}

// Shades the selected period across every chart; null clears the shading.
export function selectionOptions(model: QualityChartModel, index: number | null) {
  const period = index === null ? undefined : model.periods[index];
  const options = qualityChartOptions(model);
  const markArea = period ? {silent: true, itemStyle: {color: model.colors.secondary, opacity: .16},
    data: [[{xAxis: period.start * 1000}, {xAxis: period.end * 1000}]]} : {data: []};
  // One shading per chart: a second series on the same axis would darken it twice.
  const seen = new Set<number>();
  return {series: (options.series as {xAxisIndex?: number}[]).map(series => {
    const axis = series.xAxisIndex ?? 0;
    if (seen.has(axis)) return {markArea: {data: []}};
    seen.add(axis);
    return {markArea};
  })};
}

// Draws the charts in `host` and reports the period selected with a click or a tap.
export function drawQualityCharts(host: HTMLElement, model: QualityChartModel, select: (index: number) => void) {
  host.style.height = qualityChartHeight(model) + "px";
  const chart: ECharts = init(host, undefined, {renderer: "svg", locale: model.language.startsWith("fr") ? "FR" : "EN"});
  chart.setOption(qualityChartOptions(model));
  chart.on("click", event => {
    const stamp = Array.isArray(event.value) ? Number(event.value[0]) : NaN;
    const index = model.periods.findIndex(p => stamp >= p.start * 1000 && stamp <= p.end * 1000);
    if (index >= 0) select(index);
  });
  const resize = new ResizeObserver(() => chart.resize());
  resize.observe(host);
  return {
    // Shows which period the figures below the charts belong to.
    select(index: number) { chart.setOption(selectionOptions(model, index)); },
    dispose() { resize.disconnect(); chart.dispose(); },
  };
}
