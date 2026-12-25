// The last days of an equipment in its record: how a day is drawn, the figures and their words.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle, languages } from "./bundle-source.mjs";

const {lifeDayState, lifeFigures, lifeMoves, lifePeriod, lifeShare, topologyLocale} = runInNewContext(
  bundle + "\n({lifeDayState, lifeFigures, lifeMoves, lifePeriod, lifeShare, topologyLocale})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date});
const spaces = text => text.replace(/[\u00a0\u202f]/g, " "), words = language => topologyLocale(language).messages;
const day = (available, down = 0, unknown = 0) => ({at: 0, available, down, unknown, outages: 0});

test("a day reads by what was measured of it", () => {
  assert.equal(lifeDayState(day(86400)), "available");
  assert.equal(lifeDayState(day(86300, 0, 100)), "available", "the restart of Home Assistant takes a minute or two");
  assert.equal(lifeDayState(day(80000, 0, 6400)), "partial");
  assert.equal(lifeDayState(day(0, 0, 86400)), "unknown");
  assert.equal(lifeDayState(day(1000, 1, 85399)), "down", "an outage shows whatever else is not known");
});

test("the figures never claim more than what was measured", () => {
  const read = (availability, more = {}, language = "fr") => JSON.parse(JSON.stringify(lifeFigures(words(language), language, {days: 30, availability, ...more})))
    .map(item => [item.key, spaces(item.value), spaces(item.text), item.tone].join("|"));
  assert.deepEqual(read({available: 100, down: 0, unknown: 50, outages: 0}), ["online|100 %|en ligne, sur le temps mesuré|good", "outages|0|coupure en 30 jours|good"]);
  assert.deepEqual(read({available: 999999, down: 1, unknown: 0, outages: 2}), ["online|99,99 %|en ligne, sur le temps mesuré|warn", "outages|2|coupures en 30 jours|warn"]);
  assert.equal(read({available: 0, down: 0, unknown: 9, outages: 0})[0], "online|—|en ligne, sur le temps mesuré|");
  assert.equal(read({available: 1, down: 0, unknown: 0, outages: 0}, {kept_days: 10})[1], "outages|0|coupure en 10 jours|good", "the period is the one that is known");
  assert.deepEqual(read(undefined), []);
});

test("the moves say whether the device hesitates", () => {
  const moves = (count, days = 30, language = "fr") => spaces(lifeMoves(words(language), language, count, days));
  assert.equal(moves(0), "Toujours sur la même borne.");
  assert.equal(moves(1), "1 passage d’une borne à l’autre · c’est stable");
  assert.equal(moves(10), "10 passages d’une borne à l’autre · c’est stable");
  assert.equal(moves(11), "11 passages d’une borne à l’autre");
  assert.equal(moves(3, 7), "3 passages d’une borne à l’autre");
  assert.ok(moves(2, 30, "pl").startsWith("2 zmiany"));
});

test("a share is never rounded to all or nothing between several access points", () => {
  assert.deepEqual([[.999, false], [.001, false], [.42, false], [1, true]].map(([share, alone]) => spaces(lifeShare("fr", share, alone))), ["99 %", "1 %", "42 %", "100 %"]);
});

test("every language names the period and leaves no placeholder", () => {
  for (const language of languages) {
    const m = words(language), life = {days: 7, availability: {available: 1, down: 0, unknown: 0, outages: 3}};
    assert.ok(/7/.test(lifePeriod(language, 7)), language);
    for (const text of [...lifeFigures(m, language, life).map(item => item.text), lifeMoves(m, language, 4, 7)]) assert.ok(text && !text.includes("{"), language + ": " + text);
  }
});
