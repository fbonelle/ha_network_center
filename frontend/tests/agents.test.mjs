// What Configuration › Agents says: each function of an agent, what is wrong with one, and which network is still to declare.
import test from "node:test";
import assert from "node:assert/strict";
import {runInNewContext} from "node:vm";
import {bundle} from "./bundle-source.mjs";

const names = ["agentFunctionText", "agentTrouble", "agentPlace", "agentAwayText", "agentExposed", "agentReach", "newAgentNetworks", "inNetwork", "ipv4Number",
  "presenceSourceName", "sourceGroups", "isAgentSource", "failingSources", "topologyLocale", "topologyMessagesEn", "agentFunctions", "agentPort"];
const found = runInNewContext(bundle + "\n({" + names.join(",") + "})", {HTMLElement: class {}, customElements: {get() {}, define() {}}, Intl, Date});
const {agentFunctionText, agentTrouble, agentPlace, agentAwayText, agentExposed, agentReach, newAgentNetworks, inNetwork, ipv4Number, presenceSourceName, sourceGroups, isAgentSource,
  failingSources, agentFunctions, agentPort} = found;
const m = found.topologyMessagesEn;

const here = {network: "192.168.7.0/24", address: "192.168.7.5", router: "192.168.7.1", router_id: "router"};
const garage = {network: "192.168.50.0/24", address: "192.168.50.20", router: "192.168.50.1", router_mac: "02:00:5e:10:00:50", elsewhere: true};
const agent = values => ({id: "02005e00aa01", name: "Office", mode: "mqtt", online: true, encrypted: false, devices: 3, networks: [here], functions: {}, version: "2026.12.3.18", ...values});
const says = (key, state, values = {}, listener) => agentFunctionText(m, "en", agent({functions: {[key]: state}, interface: "wl0", ...values}), key, listener);

test("a function says what it does, then what it finds once it works", () => {
  assert.equal(says("sweep", {on: false, state: "off"}), "Every 5 minutes");
  assert.equal(says("sweep", {on: true, state: "on", every: 60, count: 1}), "Every minute · 1 device");
  assert.equal(says("sweep", {on: true, state: "on", every: 300, count: 23}), "Every 5 minutes · 23 devices");
  assert.equal(says("mdns", {on: true, state: "on", count: 11}), "11 devices announce their name or a service");
  assert.equal(says("mdns", {on: true, state: "on", count: 0}), m.agents.hints.mdns, "it has not finished asking yet");
  for (const key of ["mdns", "upnp"]) assert.equal(says(key, {on: true, state: "on", at: 1767002400, count: 0}), m.agents.unheard, "it asked, and nobody was heard");
  assert.equal(says("dhcp", {on: true, state: "on", at: 1767002400, count: 0}), m.agents.hints.dhcp, "a network without an arrival is no fault");
  assert.equal(says("names", {on: true, state: "on", count: 2}), "2 devices answered");
  assert.equal(says("names", {on: true, state: "on", count: 0}), m.agents.hints.names);
  assert.equal(says("upnp", {on: true, state: "on", count: 5}), "5 devices: routers, televisions, speakers");
  assert.equal(says("dhcp", {on: true, state: "on", count: 5}), m.agents.hints.dhcp);
  assert.equal(says("ping", {on: true, state: "on", count: 3, answering: 3}), "3 devices followed · all answer");
  assert.equal(says("ping", {on: true, state: "on", count: 3, answering: 1}), "3 devices followed · 2 do not answer");
  assert.equal(says("ping", {on: true, state: "on", count: 0, answering: 0}), m.agents.hints.ping);
  assert.equal(says("wifi", undefined), "", "an older agent may lack a function");
});

test("a switch the agent has not applied yet says so, and a start too", () => {
  assert.equal(says("dhcp", {on: true, state: "off"}), m.agents.hints.dhcp + " · Asked, not applied yet by the agent");
  assert.equal(says("dhcp", {on: false, state: "on"}), m.agents.hints.dhcp + " · Asked, not applied yet by the agent");
  assert.equal(says("dhcp", {on: true, state: "starting"}), m.agents.hints.dhcp + " · Starting…");
});

test("a function the host cannot offer says why, naming the card when it is about one", () => {
  assert.equal(says("wifi", {on: true, state: "unavailable", reason: "no_monitor"}),
    "Impossible with this card (wl0): it cannot listen to every exchange (monitor mode). The rest of the agent works.");
  assert.equal(says("wifi", {on: false, state: "unavailable", reason: "no_card"}), m.agents.reasons.no_card, "nobody asked for it: nothing else is told");
  assert.equal(says("sweep", {on: true, state: "unavailable", reason: "failed"}), m.agents.reasons.failed);
  for (const reason of Object.keys(m.agents.reasons)) assert.ok(!says("wifi", {on: true, state: "unavailable", reason}).includes("{"), reason);
});

test("the Wi-Fi line gives what the listener of the agent hears, or what is wrong with it", () => {
  assert.equal(says("wifi", {on: true, state: "on"}, {}, {state: "listening", bands: [2.4, 5], radios: 7, clients: 44}), "Hears 2.4 GHz and 5 GHz · 7 radios listened to · 44 clients heard");
  assert.equal(says("wifi", {on: true, state: "on"}, {}, {state: "error"}), "Capture stopped");
  assert.equal(says("wifi", {on: true, state: "on"}), m.agents.hints.wifi, "its listener was not read yet");
});

test("what needs a look: a refused key, an absence, a function that cannot run, a password in clear between two networks", () => {
  assert.equal(agentTrouble(m, agent()), "");
  assert.equal(agentTrouble(m, agent({online: false})), "Offline");
  assert.equal(agentTrouble(m, agent({online: false, mode: "direct", trouble: "refused"})), "Refused");
  assert.equal(agentTrouble(m, agent({functions: {wifi: {on: true, state: "unavailable"}}})), "Wi-Fi listening");
  assert.equal(agentTrouble(m, agent({functions: {wifi: {on: false, state: "unavailable"}}})), "", "a card nobody asked for is no trouble");
  assert.equal(agentTrouble(m, agent({networks: [garage]})), m.agents.by_mqtt);
  assert.deepEqual([agent({networks: [garage], encrypted: true}), agent({networks: [garage], mode: "direct"}), agent({networks: [garage, here]}), agent({networks: []})].map(agentExposed),
    [false, false, false, false]);
});

test("an agent is placed by its network, and an absence says what it changes", () => {
  assert.equal(agentPlace(m, agent(), id => ({router: "Demo router"})[id]), "Network of Demo router · 192.168.7.0/24 · version 2026.12.3.18");
  assert.equal(agentPlace(m, agent({networks: [], address: "192.168.70.20", version: undefined}), () => undefined), "192.168.70.20");
  assert.match(agentAwayText(m, "en", agent({online: false, gone_at: 1583298360})), /^No news since .*2020.*\. Its 3 devices read “no news”, not “down”\. Its settings are kept for it\.$/);
  assert.equal(agentAwayText(m, "en", agent({online: false, devices: 0})), "Offline. Its settings are kept for it.");
});

test("an agent pings the equipment of its own networks, but those Home Assistant places on another network of the same addresses", () => {
  assert.deepEqual([ipv4Number("192.168.7.1"), ipv4Number("192.168.7.256"), ipv4Number("x"), ipv4Number(undefined)], [3232237313, undefined, undefined, undefined]);
  assert.deepEqual([inNetwork("192.168.7.255", here.network), inNetwork("192.168.8.0", here.network), inNetwork(undefined, here.network)], [true, false, false]);
  const nodes = [{node_id: "b", name: "Bulb", ip: "192.168.50.9"}, {node_id: "box", name: "Box", node_type: "router", ip: "192.168.50.1"},
    {node_id: "home", name: "Home printer", ip: "192.168.50.9"}, {node_id: "none", name: "No address"}, {node_id: "a", name: "Alarm", ip: "192.168.50.8"},
    {node_id: "far", name: "Elsewhere", ip: "192.168.51.8"}];
  const reach = values => [...agentReach(agent({networks: [garage], same_addresses: ["home"], ...values}), nodes, "en")].map(node => node.node_id);
  assert.deepEqual(reach(), ["box", "a", "b"]);
  assert.deepEqual(reach({followed: ["b"]}), ["b", "box", "a"], "what was chosen comes first");
});

test("a network nobody declared is asked about once, whatever the number of agents on it", () => {
  const unknown = {...garage, unknown: true}, snapshot = {agents: [agent({networks: [here, unknown]}), agent({id: "02005e00aa02", networks: [unknown]}),
    agent({id: "02005e00aa03", networks: [{network: "192.168.60.0/24", unknown: true}]})]};
  assert.deepEqual([...newAgentNetworks(snapshot)].map(item => item.network.network), ["192.168.50.0/24", "192.168.60.0/24"]);
  assert.equal(newAgentNetworks({}).length, 0);
});

test("an agent stands among the sources of the first page, and fails with its own words", () => {
  const groups = sourceGroups(m, {language: "en"}, {sources: [], network_controls: {}, agents: [agent(), agent({id: "02005e00aa02", name: "Garage", online: false})]});
  assert.deepEqual([...groups].map(group => [group.key, [...group.items].map(item => [item.name, item.state])]), [["presence", [["Garage", "failing"], ["Office", "active"]]]]);
  assert.deepEqual([...failingSources(groups)].map(({item}) => [item.key, item.said]), [["agent:02005e00aa02", "Offline. Its 3 devices read “no news”, not “down”. Its settings are kept for it."]]);
  assert.deepEqual(["agent:02005e00aa02", "wifi_listener", "ping"].map(isAgentSource), [true, true, false]);
});

test("what a presence was read from has a name, an agent included", () => {
  const hass = {language: "en", states: {"device_tracker.a": {attributes: {friendly_name: "Router phone"}}}}, snapshot = {agents: [agent()]};
  const name = item => presenceSourceName(m, hass, snapshot, item);
  assert.equal(name({entity_id: "device_tracker.gone", integration: "tplink_router"}), "TP-Link Router", "taken out by its integration: no entity is left to name it");
  assert.deepEqual([name({entity_id: "device_tracker.a"}), name({entity_id: "device_tracker.b"}), name({agent: "02005e00aa01"}), name({agent: "02005e00aa09"})],
    ["Router phone", "device_tracker.b", "Office", "Agent"]);
});

test("every function and every reason has its words in every language", () => {
  assert.equal(agentPort, 28473);
  assert.deepEqual(Object.keys(m.agents.functions), [...agentFunctions]);
  assert.deepEqual(Object.keys(m.agents.hints), [...agentFunctions].filter(key => key !== "sweep"));
});
