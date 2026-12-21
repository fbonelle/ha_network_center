import assert from "node:assert/strict";
import test from "node:test";

// The module the panel loads for its Quality tab, as built and served.
const { qualityChartOptions, qualityChartHeight } = await import(new URL(
  "../../custom_components/ha_network_center/frontend/quality-charts.js", import.meta.url));

const day = 86400;
const model = (days, periods) => ({
  days, language: "fr", timeZone: "Europe/Paris", periods, gutter: 104, reducedMotion: true,
  labels: {latency: "Latence médiane",
    download: "Trafic ↓", upload: "Trafic ↑", summary: "Qualité du réseau", latencyUnit: "ms", rateUnit: "Mbit/s"},
  colors: {text: "#111", surface: "#fff", secondary: "#555", divider: "#ddd",
    latency: "#06c", download: "#06c", upload: "#f80", font: "sans-serif"},
});
const periods = [0, 1, 2].map(index => ({start: index * day,
  latency: index === 1 ? null : 12 + index, download: 900, upload: 600, text: `Jour ${index} <b>`}));

test("draws one plot per kind of measurement, on the gutter of the availability strips", () => {
  const options = qualityChartOptions(model(7, periods));
  assert.equal(options.grid.length, 2);
  assert.deepEqual(options.grid.map(grid => grid.left), [104, 104]);
  const [latency, download, upload] = options.series;
  // A period without a valid latency breaks the line instead of joining its neighbours.
  assert.deepEqual(latency.data, [[.5, 12], [1.5, null], [2.5, 14]]);
  // One column per period, named at its left edge by its start.
  assert.deepEqual([options.xAxis[1].min, options.xAxis[1].max], [0, 3]);
  assert.deepEqual([0, 1, 3, .5].map(options.xAxis[1].axisLabel.formatter), ["1 janv.", "2 janv.", "", ""]);
  assert.equal(latency.connectNulls, false);
  assert.equal(upload.lineStyle.type, "dashed");
  assert.equal(download.lineStyle.type, "solid");
  assert.equal(download.xAxisIndex, upload.xAxisIndex);
  // The latency plot is named with its unit at the left edge and the rates, which the legend names, by their unit; only the last one labels the time axis.
  assert.deepEqual(options.graphic.map(name => name.style.text), ["Latence médiane · ms", "Mbit/s"]);
  assert.deepEqual(options.xAxis.map(axis => axis.axisLabel.show), [false, true]);
  assert.equal(options.dataZoom.length, 2);
  assert.equal(options.dataZoom[1].left, 104);
  assert.equal(options.animation, false);
});

test("the tooltip reads the period's own text, escaped", () => {
  const options = qualityChartOptions(model(7, periods));
  const text = options.tooltip.formatter([{axisValue: 1.5}]);
  assert.equal(text, "Jour 1 &lt;b&gt;");
});

test("one day keeps the zoom inside the plot, and a single measurement draws a single plot", () => {
  const bare = periods.map(({download, upload, ...rest}) => rest);
  const options = qualityChartOptions(model(1, bare));
  assert.equal(options.grid.length, 1);
  assert.equal(options.legend, undefined);
  assert.equal(options.xAxis[0].axisLabel.show, true);
  assert.equal(options.dataZoom.length, 1);
  assert.ok(qualityChartHeight(model(1, bare)) < qualityChartHeight(model(7, periods)));
});

test("the selected period is shaded once on each plot", async () => {
  const { selectionOptions } = await import(new URL(
    "../../custom_components/ha_network_center/frontend/quality-charts.js", import.meta.url));
  const shaded = selectionOptions(model(7, periods), 1);
  assert.equal(shaded.series.length, 3);
  assert.deepEqual(shaded.series[0].markArea.data, [[{xAxis: 1}, {xAxis: 2}]]);
  assert.deepEqual(shaded.series[1].markArea.data, [[{xAxis: 1}, {xAxis: 2}]]);
  assert.deepEqual(shaded.series[2].markArea.data, [], "The rate plot is shaded once, not once per series");
  assert.deepEqual(selectionOptions(model(7, periods), null).series[1].markArea.data, []);
});
