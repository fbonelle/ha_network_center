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

// A page address that records the history steps it is given, each with the place of its address among them.
function page(href, step) {
  const steps = [], gone = [];
  return {steps, gone, address: {
    href: () => href,
    step: () => step,
    replace: (next, at) => { steps.push(["replace", next, at]); href = next; step = at; },
    push: (next, at) => { steps.push(["push", next, at]); href = next; step = at; },
    go: count => gone.push(count),
  }, go: (next, at) => { href = next; step = at; }};
}
const namedOf = href => ["view", "section", "category", "equipment"].map(key => new URL(href).searchParams.get(key) ?? "").join("/");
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
  assert.equal(new ViewNavigation("overview", views, page("https://ha.example/p?view=quality").address).fromAddress().view, "quality");
  assert.equal(new ViewNavigation("overview", views, page("https://ha.example/p?view=network_map").address).fromAddress().view, "network_map");
  const {address, steps} = page("https://ha.example/p?view=nowhere&section=alerts");
  const navigation = new ViewNavigation("overview", views, address);
  assert.equal(navigation.fromAddress(), undefined);
  assert.equal(navigation.takeNotice(), false, "nothing is said before the address is written");
  navigation.writeAddress();
  assert.equal(namedOf(steps[0][1]), "overview///", "the default view takes the address");
  assert.equal(navigation.takeNotice(), true);
  assert.equal(navigation.takeNotice(), false, "the notice is said once");
  assert.ok(warnings.some(line => line.includes("Unknown panel view")));
});

test("every form of the address of the devices to sort names the same place", () => {
  const read = query => ({...new ViewNavigation("overview", views, page("https://ha.example/p?" + query).address).fromAddress()});
  const devices = {view: "administration", section: "equipment", category: "new_devices"};
  for (const query of ["view=inventory&category=new_devices", "view=administration&category=new_devices", "view=administration&section=equipment&category=new_devices"])
    assert.deepEqual(read(query), devices, query);
  assert.deepEqual(read("view=inventory&equipment=mac%3A02%3A00%3A00%3A00%3A00%3A30"), {...devices, category: undefined}, "the former view of the list, with a device");
  assert.deepEqual(read("view=administration"), {view: "administration", section: undefined, category: undefined}, "Administration by its own name says nothing of its section");
  assert.deepEqual(read("view=configuration&section=alerts"), {view: "configuration", section: "alerts", category: undefined});
});

test("the first writing keeps the device of the opening address and names its place in full", () => {
  const {address, steps} = page("https://ha.example/p?view=inventory&category=new_devices&equipment=n1");
  const navigation = new ViewNavigation("overview", views, address), place = {section: "equipment", category: "new_devices"};
  navigation.go("administration");
  assert.equal(navigation.writeAddress(place), false, "the opening address is no step");
  assert.equal(namedOf(steps[0][1]), "administration/equipment/new_devices/n1");
  assert.equal(navigation.takeNotice(), false, "the former view is no unknown view");
  // The record the address names is found in another state of the list: the address follows it and keeps the device.
  navigation.writeAddress({section: "equipment", category: "ignored"}, {keep: true});
  assert.equal(namedOf(steps[1][1]), "administration/equipment/ignored/n1");
  navigation.writeAddress({section: "equipment"});
  assert.equal(namedOf(steps[2][1]), "administration/equipment//", "a change the reader makes leaves it out");
  assert.deepEqual(steps.map(step => step[0]), ["replace", "replace", "replace"], "a state of a list is no step");
});

test("a section a command opens is a step; what the keyboard moves through is none", () => {
  const {address, steps} = page("https://ha.example/p?view=configuration");
  const navigation = new ViewNavigation("configuration", views, address);
  navigation.writeAddress({section: "supervision"});
  assert.equal(navigation.writeAddress({section: "discovery"}, {step: true}), true);
  assert.equal(navigation.writeAddress({section: "sources"}), false);
  assert.equal(navigation.writeAddress({section: "sources"}, {step: true}), false, "the place shown writes nothing");
  assert.deepEqual(steps.map(([kind, href, step]) => [kind, new URL(href).searchParams.get("section"), step]),
    [["replace", "supervision", 0], ["push", "discovery", 1], ["replace", "sources", 1]]);
  navigation.go("wifi");
  assert.equal(navigation.writeAddress(), true, "another view always is");
  assert.equal(namedOf(steps[3][1]), "wifi///");
});

test("Back and Forward open the place the restored address names, without a new step", () => {
  const {address, steps, go} = page("https://ha.example/p?view=overview");
  const navigation = new ViewNavigation("overview", views, address);
  navigation.writeAddress();
  navigation.go("administration");
  navigation.writeAddress({section: "todo"});
  navigation.writeAddress({section: "equipment", category: "new_devices"}, {step: true});
  assert.equal(navigation.addressed(), undefined, "the place shown is not opened again");
  go(steps[1][1], 1);
  assert.deepEqual({...navigation.addressed()}, {view: "administration", section: "todo", category: undefined}, "another section of the view shown");
  assert.equal(navigation.follow(), false, "a step the panel made");
  assert.equal(navigation.step, 1);
  navigation.writeAddress({section: "todo"});
  go(steps[0][1], 0);
  assert.equal(navigation.addressed().view, "overview");
  navigation.follow();
  navigation.go("overview");
  navigation.writeAddress();
  assert.deepEqual(steps.slice(3).map(step => step[0]), ["replace", "replace"], "following the address adds no step");
  go("https://ha.example/p?view=nowhere", 0);
  assert.equal(navigation.addressed(), undefined, "an unknown view opens nothing");
  // Home Assistant went to an address of the panel: a step the panel did not make takes its number.
  go("https://ha.example/p?view=inventory&category=new_devices", undefined);
  assert.equal(navigation.follow(), true);
  assert.equal(navigation.step, 1);
  navigation.go("administration");
  navigation.writeAddress({section: "equipment", category: "new_devices"});
  assert.deepEqual([steps.at(-1)[0], namedOf(steps.at(-1)[1]), steps.at(-1)[2]], ["replace", "administration/equipment/new_devices/", 1]);
});

test("an address that is not followed gives way to the one of the place in view", () => {
  const {address, steps, gone, go} = page("https://ha.example/p?view=overview", 4);
  const navigation = new ViewNavigation("overview", views, address);
  navigation.writeAddress();
  assert.equal(navigation.step, 4, "a page loaded again goes on from its step");
  navigation.go("wifi");
  navigation.writeAddress();
  go(steps[0][1], 4);
  assert.equal(navigation.stay(), true);
  assert.deepEqual(gone, [1], "Back is undone by going forward");
  go(steps[1][1], 5);
  assert.equal(navigation.stay(), false, "nothing to go back to once there");
  go("https://ha.example/p?view=overview", undefined);
  assert.equal(navigation.stay(), false, "a step the panel did not make has no place to go back from");
});

test("a panel back on the page writes its address as a first one again", () => {
  const {address, steps} = page("https://ha.example/p?view=wifi");
  const navigation = new ViewNavigation("wifi", views, address);
  navigation.writeAddress();
  navigation.forgetAddress();
  navigation.writeAddress();
  assert.deepEqual(steps.map(step => step[0]), ["replace", "replace"]);
});
