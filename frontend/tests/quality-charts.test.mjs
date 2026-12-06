import assert from "node:assert/strict";
import test from "node:test";

// The module the panel loads for its Quality tab, as built and served.
const { qualityChartOptions, qualityChartHeight } = await import(new URL(
  "../../custom_components/ha_network_center/frontend/quality-charts.js", import.meta.url));

const day = 86400;
const model = (days, periods) => ({
  days, language: "fr", timeZone: "Europe/Paris", periods, reducedMotion: true,
  labels: {internet: "Internet", local: "Réseau local", latency: "Latence médiane", rates: "Débits moyens",
    download: "Réception", upload: "Émission", summary: "Qualité du réseau", latencyUnit: "ms", rateUnit: "Mbit/s"},
  colors: {text: "#111", surface: "#fff", secondary: "#555", divider: "#ddd", available: "#0a0", degraded: "#fa0",
    down: "#d00", unknown: "#999", latency: "#06c", download: "#06c", upload: "#f80", font: "sans-serif"},
});
const periods = [0, 1, 2].map(index => ({start: index * day, end: (index + 1) * day,
  wan: ["available", "down", "unknown"][index], lan: "available",
  latency: index === 1 ? null : 12 + index, download: 900, upload: 600, text: `Jour ${index} <b>`}));

test("draws one cell per period and network, and one line per measurement", () => {
  const options = qualityChartOptions(model(7, periods));
  assert.equal(options.grid.length, 3);
  const [cells, latency, download, upload] = options.series;
  assert.equal(cells.type, "custom");
  assert.equal(cells.data.length, 6);
  assert.deepEqual(cells.data.map(cell => cell.itemStyle.color).slice(0, 4), ["#0a0", "#0a0", "#0a0", "#d00"]);
  // A period without a valid latency breaks the line instead of joining its neighbours.
  assert.deepEqual(latency.data.map(point => point[1]), [12, null, 14]);
  assert.equal(latency.connectNulls, false);
  assert.equal(upload.lineStyle.type, "dashed");
  assert.equal(download.lineStyle.type, "solid");
  assert.equal(options.dataZoom.length, 2);
  assert.equal(options.animation, false);
});

test("the tooltip reads the period's own text, escaped", () => {
  const options = qualityChartOptions(model(7, periods));
  const text = options.tooltip.formatter([{axisValue: 1.5 * day * 1000}]);
  assert.equal(text, "Jour 1 &lt;b&gt;");
});

test("one day keeps the zoom inside the chart and only availability without measurements", () => {
  const bare = periods.map(({latency, download, upload, ...rest}) => rest);
  const options = qualityChartOptions(model(1, bare));
  assert.equal(options.grid.length, 1);
  assert.equal(options.dataZoom.length, 1);
  assert.ok(qualityChartHeight(model(1, bare)) < qualityChartHeight(model(7, periods)));
});

test("the selected period is shaded on every chart", async () => {
  const { selectionOptions } = await import(new URL(
    "../../custom_components/ha_network_center/frontend/quality-charts.js", import.meta.url));
  const shaded = selectionOptions(model(7, periods), 1);
  assert.equal(shaded.series.length, 4);
  assert.deepEqual(shaded.series[0].markArea.data, [[{xAxis: day * 1000}, {xAxis: 2 * day * 1000}]]);
  assert.deepEqual(shaded.series[3].markArea.data, [], "The rate chart is shaded once, not once per series");
  assert.deepEqual(selectionOptions(model(7, periods), null).series[2].markArea.data, []);
});
