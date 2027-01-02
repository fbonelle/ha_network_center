// The network on paper: the order of a restart for networks of every shape, the Wi-Fi networks,
// and a page that holds what is known, leaves out what is not and never reads a name as a tag.
import assert from "node:assert/strict";
import test from "node:test";
import { runInNewContext } from "node:vm";

import { bundle, languages } from "./bundle-source.mjs";

const {restartOrder, broadcastNetworks, networkDepths, networkFileHtml, topologyLocale} = runInNewContext(
  bundle + "\n({restartOrder, broadcastNetworks, networkDepths, networkFileHtml, topologyLocale})", {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date});
const plain = value => JSON.parse(JSON.stringify(value));
const node = (node_id, node_type, parent_id = null, more = {}) => ({node_id, name: node_id, node_type, parent_id, ip: null, effective_status: "online", ...more});
const order = (nodes, observer = null) => plain(restartOrder(nodes, observer, "en")).map(({step, names, parent}) => [step, names.join("+"), ...(parent ? [parent] : [])]);
const home = [node("Box", "gateway"), node("Router", "router", "Box", {link: "wired", speed_mbps: 10000}), node("Office switch", "switch", "Router", {link: "wired", speed_mbps: 2500}),
  node("Cellar switch", "switch", "Office switch", {link: "wired", parent_port: 4}), node("Hall", "access_point", "Office switch", {link: "wired"}),
  node("Assistant", "server", "Office switch", {link: "wired", ip: "192.0.2.9"}), node("Lamp", "device", "Hall", {link: "wifi", mac_addresses: ["02:00:5e:00:00:07"], ip: "192.0.2.40"})];

test("a restart goes from the Internet access down, Home Assistant last", () => {
  assert.deepEqual(order(home, "Assistant"), [["box", "Box"], ["router", "Router", "Box"], ["others", "Office switch+Cellar switch"], ["points", "Hall"], ["home", "Assistant"]]);
  assert.deepEqual(order(home).at(-1), ["points", "Hall"], "nobody says where Home Assistant runs");
});

test("networks of another shape have their own order", () => {
  // Two ways to the Internet, Home Assistant on a storage server that carries others, a switch behind an access point.
  assert.deepEqual(order([node("Fibre", "gateway"), node("Mobile", "gateway"), node("NAS", "server", "Fibre"), node("Camera", "device", "NAS")], "NAS"),
    [["box", "Fibre"], ["box", "Mobile"], ["home", "NAS"]]);
  assert.deepEqual(order([node("Router", "router"), node("Relay", "access_point", "Router"), node("TV switch", "switch", "Relay"), node("Attic", "access_point", "Router")]),
    [["box", "Router"], ["others", "Relay+TV switch"], ["points", "Attic"]]);
  assert.deepEqual(order([node("Router", "router"), node("Relay", "access_point", "Router"), node("Pi", "server", "Relay")], "Pi"),
    [["box", "Router"], ["others", "Relay"], ["home", "Pi"]], "Home Assistant hangs from that access point");
  assert.deepEqual(order([node("Switch", "switch")]), [["others", "Switch"]], "no router is declared");
  assert.deepEqual(order([node("Pi", "server")], "Pi"), []);
  assert.deepEqual(order([]), []);
});

test("two readings that place equipment under each other end somewhere", () => {
  const loop = [node("a", "switch", "b"), node("b", "switch", "a")];
  assert.equal(networkDepths(loop).size, 2);
  assert.deepEqual(order(loop), [["others", "a+b"]]);
  assert.match(networkFileHtml(topologyLocale("en").messages, "en", {nodes: loop, now: new Date(0)}), /<table>/);
});

test("a Wi-Fi network is told once, with its use and who broadcasts it", () => {
  const nodes = [node("Hall", "access_point", "Box"), node("Box", "gateway")], m = topologyLocale("en").messages;
  const network = (ssid, points, more = {}) => ({router_id: "Box", ssid, state: "set", token: "0".repeat(16), access_points: points.map(node_id => ({node_id, bands: [2.4]})), ...more});
  const networks = [network("Demo-Lab", ["Hall"]), network("Demo-IoT", ["Hall"], {purpose: "custom", label: "Lamps"}), network("Demo-Old", [], {purpose: "guest"}), network("Demo", ["Hall", "Box"], {purpose: "main"})];
  assert.deepEqual(plain(broadcastNetworks(networks, nodes, m, "en")),
    [{name: "Demo", use: "Main", by: ["Box", "Hall"]}, {name: "Demo-IoT", use: "Lamps", by: ["Hall"]}, {name: "Demo-Lab", use: "", by: ["Hall"]}]);
  const html = networkFileHtml(m, "en", {nodes, networks, plans: [], now: new Date(0)});
  assert.ok(html.includes("Lamps") && !html.includes("Demo-Old"), "a network nobody broadcasts any more is not on paper");
});

test("the page holds the network, and nothing it does not know", () => {
  const plan = {node_id: "Router", network: "192.0.2.0/24", first: "192.0.2.1", size: 254, grid: true, dhcp_range: ["192.0.2.100", "192.0.2.200"], static_ranges: [], all_dhcp: false,
    counts: {occupied: 2, free: 252, reserved: 1, unreserved: 1}, addresses: [{ip: "192.0.2.9", kind: "reserved", node_id: "Assistant"}, {ip: "192.0.2.77", kind: "unknown", name: ""}], findings: {}};
  const html = networkFileHtml(topologyLocale("en").messages, "en", {nodes: home, observer: "Assistant", plans: [plan], now: new Date(Date.UTC(2026, 11, 25, 12)), timeZone: "UTC"});
  for (const text of ["December 25, 2026", "<b>Box</b>: unplug", "<b>Office switch</b>, <b>Cellar switch</b>", "10 Gbit/s", "Office switch · Port 4", "192.0.2.100 – 192.0.2.200", "02:00:5E:00:00:07", "unknown", "7 "])
    assert.ok(html.includes(text), text);
  assert.ok(!/<script|src=|href=|url\(/.test(html), "it loads nothing");
  assert.ok(!html.includes("Wi-Fi networks"), "no network is declared");
  const kept = networkFileHtml(topologyLocale("en").messages, "en", {nodes: home, plans: [{...plan, kept: [{ip: "192.0.2.12", name: "Old box"}, {ip: "192.0.2.10", node_id: "Assistant"}]}], now: new Date(0)});
  const rows = ["192.0.2.9", "192.0.2.10", "192.0.2.12", "192.0.2.77"].map(ip => kept.lastIndexOf(">" + ip + "<"));
  assert.ok(rows.every((at, index) => at > 0 && at > (rows[index - 1] ?? 0)), "the addresses the router keeps stand among the others, in order");
  assert.ok(kept.includes("Old box") && kept.includes("reserved, not in use"));
  assert.ok(kept.includes(">250<") && !kept.includes(">252<"), "an address the router keeps is not free");
  const bare = networkFileHtml(topologyLocale("en").messages, "en", {nodes: [node("Pi", "server")], observer: "Pi", plans: null, now: new Date(0)});
  assert.ok(!/<ol>|Address plan|Wi-Fi networks/.test(bare) && bare.includes("All equipment"));
});

test("a name is a text wherever it stands", () => {
  const nasty = '<img src=x onerror=alert(1)>{names}&"', nodes = [node("a", "gateway", null, {name: nasty, organization: {area: "<b>Hall"}, })];
  const networks = [{router_id: "a", ssid: "</td><script>", label: "<script>", purpose: "custom", state: "set", token: "", access_points: [{node_id: "a", bands: [5]}]}];
  const html = networkFileHtml(topologyLocale("en").messages, "en", {nodes, networks, plans: [], now: new Date(0)});
  assert.ok(!/<img|<script|<b>Hall/.test(html));
  assert.ok(html.includes("<b>&lt;img src=x onerror=alert(1)&gt;{names}&amp;&quot;</b>: unplug"));
});

test("the page reads in every language", () => {
  for (const language of languages) {
    const html = networkFileHtml(topologyLocale(language).messages, language, {nodes: home, observer: "Assistant", plans: [], now: new Date(0)});
    assert.ok(!/undefined|\{(name|names|parent|date|count)\}/.test(html), language);
    // Some languages write a date with a full stop of its own.
    assert.ok(!html.includes("..</p>"), language);
    assert.ok(html.includes(`<html lang="${language}">`) && html.includes("<b>Assistant</b>"), language);
  }
});
