// The one way the panel writes a duration (durationText, topology-model.ts): its largest unit and
// the next one, exactly what was set, and no number of seconds a reader would have to divide.
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";

const {text, period, unit, typed} = runInNewContext(
  bundle + "\n({text: durationText, period: periodText, unit: timeUnitName, typed: typedAmount})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date, document: {createElement: () => ({})}});
// The spaces a language puts between a number and its unit are not what is checked here.
const plain = value => value.replace(/[\u00a0\u202f]/g, " ");
const read = (seconds, options) => plain(text("en", seconds, options));

test("what was observed reads in two units at most, the second one rounded", () => {
  assert.equal(read(0), "0 sec");
  assert.equal(read(0.25), "250 ms", "under a second, milliseconds");
  assert.equal(read(0.0004), "1 ms", "never a wait of nothing for something that took time");
  assert.equal(read(1.24), "1.2 sec", "a tenth of a second under ten seconds");
  assert.equal(read(4), "4 sec");
  assert.equal(read(42.4), "42 sec");
  assert.equal(read(90), "1 min 30 sec");
  assert.equal(read(300), "5 min");
  assert.equal(read(3599), "59 min 59 sec");
  assert.equal(read(3601), "1 hr", "an hour and a second is an hour");
  assert.equal(read(3725), "1 hr 2 min");
  assert.equal(read(4312), "1 hr 12 min", "4,312 seconds say nothing; an hour and twelve minutes do");
  assert.equal(read(86399), "1 day", "what the second unit rounds up to is carried");
  assert.equal(read(100000), "1 day 4 hr");
  assert.equal(read(604800), "7 days");
  assert.equal(read(-5), "0 sec");
  assert.equal(read(Number.NaN), "0 sec");
});

test("what somebody set is written exactly, whatever its units", () => {
  const exact = seconds => read(seconds, {exact: true});
  assert.equal(exact(90), "1 min 30 sec");
  assert.equal(exact(120), "2 min");
  assert.equal(exact(3601), "1 hr 1 sec", "never rounded");
  assert.equal(exact(86400), "1 day");
  assert.equal(exact(90061), "1 day 1 hr 1 min 1 sec");
  assert.equal(exact(604800), "7 days");
  assert.equal(exact(0.25), "250 ms");
  assert.equal(exact(5.5), "5 sec 500 ms");
  assert.equal(exact(0), "0 sec");
  assert.equal(plain(text("fr", 5400, {exact: true, unitDisplay: "long"})), "1 heure 30 minutes");
  assert.equal(plain(text("fr", 1440 * 60, {exact: true})), "1 j", "1,440 minutes are a day");
});

test("a time that still runs is told to the minute", () => {
  assert.equal(read(0, {least: "minute"}), "0 min");
  assert.equal(read(59, {least: "minute"}), "0 min");
  assert.equal(read(125, {least: "minute"}), "2 min");
  assert.equal(read(7260, {least: "minute"}), "2 hr 1 min");
});

test("a period, the name of a unit and a value in the unit of its field", () => {
  assert.equal(plain(period("en", 7, "day")), "7 days");
  assert.equal(plain(period("fr", 24, "hour", "short")), "24 h");
  assert.equal(unit("fr", "minute"), "min");
  assert.equal(unit("en", "day", "long"), "days");
  assert.equal(plain(typed("fr", 1440, "minute")), "1 440 min");
});

test("no view writes a time with its unit by itself", () => {
  const sources = new URL("../src/", import.meta.url), found = [];
  for (const name of readdirSync(sources, {recursive: true}).filter(file => file.endsWith(".ts") && !file.startsWith("i18n") && file !== "common/topology-model.ts")) {
    readFileSync(new URL(name, sources), "utf8").split("\n").forEach((line, index) => {
      // A number formatted with a unit of time, or a unit of time written after a value in a sentence of the code.
      // A number formatted with a unit by the view itself, or a unit of time written after a value in the code
      // (a unit without a space before it is a duration of the styles, which no reader reads).
      if (/style:\s*"unit"/.test(line)) found.push(name + ":" + (index + 1));
      if (/\+\s*"\s(s|ms|min|sec|seconds?|minutes?|h|hours?)\b[",]/.test(line) && !/console\./.test(line)) found.push(name + ":" + (index + 1) + " (a unit written in the code)");
    });
  }
  assert.deepEqual(found, []);
});

test("a duration typed in a native form is asked about in seconds, as it is kept", () => {
  const {seconds} = runInNewContext(bundle + "\n({seconds: typedDurationSeconds})",
    {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date, document: {createElement: () => ({})}});
  assert.equal(seconds({days: 7}), 604800);
  assert.equal(seconds({days: 0, hours: 1, minutes: 2, seconds: 3}), 3723);
  assert.equal(seconds({hours: "1", minutes: undefined}), 3600, "a field left empty counts for nothing");
  assert.equal(seconds({}), 0);
});
