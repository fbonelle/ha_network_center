// What a maintenance may last (maintenanceChoices, panel-actions.ts): "until 8:00" is the next time the
// clock of the reader's profile shows it, whatever the clock of the device.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";

const context = {HTMLElement: class {}, customElements: {get() {}, define() {}}, console: {debug() {}}, Intl, Date, document: {createElement: () => ({})}};
const {choices, moment, messages, follow} = runInNewContext(
  bundle + "\n({choices: maintenanceChoices, moment: civilMoment, messages: topologyLocale('en').messages, follow: followTopologyTimeZone})", context);
const plain = text => text.replace(/[\u00a0\u202f]/g, " ");
const morning = now => { const {label, until, seconds} = choices("en", messages, Date.parse(now)).at(-2); return [plain(label), new Date(until).toISOString(), seconds]; };
const server = zone => follow({locale: {time_zone: "server"}, config: {time_zone: zone}});

test("until 8:00 follows the time zone of the profile, not the clock of the device", () => {
  const device = process.env.TZ;
  try {
    for (const away of ["America/New_York", "Asia/Tokyo", "Europe/Paris"]) {
      process.env.TZ = away;
      server("Europe/Paris");
      assert.deepEqual(morning("2026-12-29T15:00:00Z"), ["Until tomorrow 08:00 AM", "2026-12-30T07:00:00.000Z", 57600], away);
      assert.deepEqual(morning("2026-12-29T05:30:00Z"), ["Until 08:00 AM", "2026-12-29T07:00:00.000Z", 5400], away);
      // Past midnight in the zone of the profile, still the day before in New York.
      assert.deepEqual(morning("2026-12-29T23:30:00Z"), ["Until 08:00 AM", "2026-12-30T07:00:00.000Z", 27000], away);
      assert.equal(morning("2026-12-29T07:00:00Z")[1], "2026-12-30T07:00:00.000Z", "at 8:00 sharp, the next one");
    }
    // A profile that asks for the time of the device gets it.
    process.env.TZ = "America/New_York";
    follow({locale: {time_zone: "local"}, config: {time_zone: "Europe/Paris"}});
    assert.equal(morning("2026-12-29T15:00:00Z")[1], "2026-12-30T13:00:00.000Z");
  } finally {
    if (device === undefined) delete process.env.TZ; else process.env.TZ = device;
  }
});

test("the night the clocks change, 8:00 stays 8:00", () => {
  server("Europe/Paris");
  assert.deepEqual(morning("2026-03-28T20:00:00Z").slice(1), ["2026-03-29T06:00:00.000Z", 36000]);
  assert.deepEqual(morning("2026-10-24T20:00:00Z").slice(1), ["2026-10-25T07:00:00.000Z", 39600]);
});

test("a time that a change of offset skips is the moment right after it", () => {
  assert.equal(moment("2026-03-29 02:30", "Europe/Paris").toISOString(), "2026-03-29T01:00:00.000Z");
  assert.equal(moment("2026-07-01 08:00", "Pacific/Kiritimati").toISOString(), "2026-06-30T18:00:00.000Z");
  assert.equal(moment("2026-07-01 08:00", "Pacific/Pago_Pago").toISOString(), "2026-07-01T19:00:00.000Z");
});
