// The navigation of a view (view-navigation.ts): the view shown, the view a tab opens again,
// and the page address with the history steps it makes.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle } from "./bundle-source.mjs";

const warnings = [];
const {ViewNavigation} = runInNewContext(bundle + "\n({ViewNavigation})",
  {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date, URL,
   console: {debug() {}, info() {}, error() {}, warn: (...args) => warnings.push(args.join(" "))},
   document: {createElement: () => ({})}});

const views = ["overview", "infrastructure", "topology", "diagram", "explorer", "network_map", "wifi", "incidents", "conflicts"];

// A page address that records the history steps it is given.
function page(href) {
  const steps = [];
  return {steps, address: {
    href: () => href,
    replace: next => { steps.push(["replace", next]); href = next; },
    push: next => { steps.push(["push", next]); href = next; },
  }, go: next => { href = next; }};
}
const viewOf = href => new URL(href).searchParams.get("view");

test("a change of view is told, and the tab of several views opens the last one shown", () => {
  const navigation = new ViewNavigation("overview", views, page("https://ha.example/ha_network_center").address);
  assert.equal(navigation.view, "overview");
  assert.equal(navigation.go("overview"), false, "the view shown is no change");
  assert.equal(navigation.tabTarget("topology"), "topology");
  assert.equal(navigation.go("diagram"), true);
  assert.equal(navigation.view, "diagram");
  navigation.go("journal");
  assert.equal(navigation.tabTarget("topology"), "diagram", "the Network tab opens its last view again");
  assert.equal(navigation.tabTarget("wifi"), "wifi", "a tab of one view opens it");
});

test("the first writing rewrites the opening address, each later change is one history step", () => {
  const {address, steps} = page("https://ha.example/ha_network_center?equipment=n1&category=new_devices");
  const navigation = new ViewNavigation("overview", views, address);
  navigation.writeAddress();
  assert.equal(steps.length, 1);
  assert.equal(steps[0][0], "replace", "Back from the first view leaves the panel");
  assert.equal(new URL(steps[0][1]).searchParams.get("equipment"), "n1", "the opening equipment is read first");
  navigation.writeAddress();
  assert.equal(steps.length, 1, "the same view writes nothing");
  navigation.go("wifi");
  navigation.writeAddress();
  assert.equal(steps[1][0], "push");
  assert.equal(viewOf(steps[1][1]), "wifi");
  assert.equal(new URL(steps[1][1]).searchParams.get("equipment"), null, "the equipment leaves at the first change");
  assert.equal(new URL(steps[1][1]).searchParams.get("category"), null, "so does the category of the inventory");
});

test("an address naming a view the panel has opens it; an unknown one is said once", () => {
  assert.equal(new ViewNavigation("overview", views, page("https://ha.example/p?view=quality").address).fromAddress(), "quality");
  assert.equal(new ViewNavigation("overview", views, page("https://ha.example/p?view=network_map").address).fromAddress(), "network_map");
  const {address, steps} = page("https://ha.example/p?view=nowhere");
  const navigation = new ViewNavigation("overview", views, address);
  assert.equal(navigation.fromAddress(), undefined);
  assert.equal(navigation.takeNotice(), false, "nothing is said before the address is written");
  navigation.writeAddress();
  assert.equal(viewOf(steps[0][1]), "overview", "the default view takes the address");
  assert.equal(navigation.takeNotice(), true);
  assert.equal(navigation.takeNotice(), false, "the notice is said once");
  assert.ok(warnings.some(line => line.includes("Unknown panel view")));
});

test("an address that names the list of devices by its former view opens Administration, and says so once", () => {
  const {address, steps, go} = page("https://ha.example/p?view=inventory&equipment=mac%3A02%3A00%3A00%3A00%3A00%3A30");
  const navigation = new ViewNavigation("overview", views, address);
  assert.equal(navigation.fromAddress(), "administration");
  navigation.go("administration");
  assert.equal(navigation.takeDevices(), true, "the panel is told to open the list of devices");
  assert.equal(navigation.takeDevices(), false, "once");
  navigation.writeAddress();
  assert.equal(viewOf(steps[0][1]), "administration", "the address takes the view shown");
  assert.equal(new URL(steps[0][1]).searchParams.get("equipment"), "mac:02:00:00:00:00:30", "and keeps the device it names");
  assert.equal(navigation.takeNotice(), false, "the former view is no unknown view");
  assert.equal(navigation.takeDevices(), false, "writing the address reads nothing again");
  // The link of a notification followed while the panel is open, then an address of another view.
  go("https://ha.example/p?view=inventory&category=new_devices");
  assert.equal(navigation.followAddress(), undefined, "Administration is already shown");
  assert.equal(navigation.takeDevices(), true);
  go("https://ha.example/p?view=administration");
  navigation.fromAddress();
  assert.equal(navigation.takeDevices(), false, "Administration by its own name opens the section it was left on");
});

test("Back and Forward open the view the restored address names, without a new step", () => {
  const {address, steps, go} = page("https://ha.example/p?view=overview");
  const navigation = new ViewNavigation("overview", views, address);
  navigation.writeAddress();
  navigation.go("journal");
  navigation.writeAddress();
  go("https://ha.example/p?view=overview");
  assert.equal(navigation.followAddress(), "overview");
  navigation.go("overview");
  navigation.writeAddress();
  assert.equal(steps.length, 2, "following the address adds no step");
  assert.equal(navigation.followAddress(), undefined, "the view shown is not opened again");
  go("https://ha.example/p?view=nowhere");
  assert.equal(navigation.followAddress(), undefined, "an unknown view opens nothing");
});

test("a panel back on the page writes its address as a first one again", () => {
  const {address, steps} = page("https://ha.example/p?view=wifi");
  const navigation = new ViewNavigation("wifi", views, address);
  navigation.writeAddress();
  navigation.forgetAddress();
  navigation.writeAddress();
  assert.deepEqual(steps.map(step => step[0]), ["replace", "replace"]);
});
