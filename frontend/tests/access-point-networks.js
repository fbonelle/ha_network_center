// Networks of every shape, with invented names: what the block of the access points has to draw
// anywhere. The tests of the grouping read them, and so do the pages of the Chrome bench.
globalThis.demoAccessPoints = (() => {
  const row = {effective_status: "online", own_status: "online", wifi_issues: []};
  const radios = [{band_ghz: 2.4, networks: []}, {band_ghz: 5, networks: []}];
  const router = (id, name, parent, more = {}) => ({...row, node_id: id, name, parent_id: parent, node_type: parent ? "router" : "gateway",
    link: parent ? "wired" : "unknown", is_root: !parent, ...more});
  const point = (id, name, parent, more = {}) => ({...row, node_id: id, name, parent_id: parent, node_type: "access_point", link: "wired", speed_mbps: 1000, ...more});
  const down = {effective_status: "offline", own_status: "offline"}, air = {link: "mesh", speed_mbps: null}, unsaid = {link: "unknown", speed_mbps: null};
  // The clients of an equipment, so many per band; band 0 is one no source reports.
  const clients = (id, bands) => Object.entries(bands).flatMap(([band, count]) => Array.from({length: count}, (_, index) =>
    ({...row, node_id: id + "-" + band + "-" + index, name: "Client " + id + " " + band + " " + index, node_type: "device", parent_id: id, link: "wifi", ...(+band ? {wifi_band_ghz: +band} : {})})));
  const network = (...equipment) => equipment.flatMap(([node, bands = {}]) => [node, ...clients(node.node_id, bands)]);
  const varied = (index, limit) => (index * 7919 + 13) % limit;
  return {
    // One box and nothing else.
    box: network([router("box", "Demo box", null, {wifi_radios: radios}), {2.4: 6, 5: 8}]),
    // A mesh with one satellite behind another.
    mesh: network([router("box", "Mesh router", null, {wifi_radios: radios}), {2.4: 5, 5: 9, 6: 2}], [point("floor", "Upstairs", "box", air), {2.4: 3, 5: 6}],
      [point("garden", "Garden", "floor", air), {2.4: 4}], [point("office", "Office", "box"), {2.4: 1, 5: 4, 6: 1}]),
    // The box of an operator, with its repeaters, and a router of one's own behind it.
    home: network([router("box", "Operator box", null, {wifi_radios: radios}), {0: 1}], [point("hall", "Hall repeater", "box", {speed_mbps: null}), {2.4: 5, 5: 1, 0: 1}],
      [point("cellar", "Cellar repeater", "box", air)], [router("own", "Own router", "box", {speed_mbps: 10000, heard_radios: [{bssid: "02:00:5e:10:00:01", band_ghz: 2.4, loaded: true}]}), {2.4: 4, 5: 2, 0: 3}],
      [{...row, node_id: "switch", name: "Office switch", node_type: "switch", parent_id: "own", link: "wired"}],
      [point("ground", "Ground floor", "switch", {speed_mbps: 2500}), {2.4: 9, 5: 5, 6: 2, 0: 1}], [point("second", "2nd floor", "switch", {speed_mbps: 2500}), {2.4: 6, 5: 1, 0: 2}],
      [point("things", "Things", "switch"), {2.4: 3}], [point("attic", "Attic", "switch"), {2.4: 1, 0: 1}]),
    // Three routers, one of them a gateway that serves Wi-Fi too.
    three: network([router("box", "Operator box", null, {wifi_radios: radios}), {2.4: 2, 5: 1}], [router("main", "Main router", "box"), {2.4: 7, 5: 11}],
      [point("floor", "Upstairs", "main"), {2.4: 4, 5: 5}], [point("terrace", "Terrace", "main"), {2.4: 2}], [router("barn", "Barn router", "box"), {2.4: 6, 5: 2}], [point("loft", "Loft repeater", "barn", air), {2.4: 3}]),
    // A gateway without Wi-Fi and twelve access points behind a switch: one is down, one has a loaded channel.
    office: network([router("gate", "Gateway", null)], [{...row, node_id: "switch", name: "Core switch", node_type: "switch", parent_id: "gate", link: "wired"}],
      ...["Accounts", "Canteen", "Car park", "Lobby", "Management", "Meeting room", "North store", "Open space 1", "Open space 2", "Server room", "South store", "Workshop"].map((name, index) =>
        [point("ap" + index, name, "switch", {...(index === 2 ? down : {}), ...(index === 7 ? {heard_radios: [{bssid: "02:00:5e:10:00:02", band_ghz: 5, loaded: true}]} : {})}),
          index === 2 ? {} : {2.4: varied(index, 6) + 1, 5: varied(index + 3, 12) + 2, ...(index % 3 ? {} : {6: 2})}])),
    // Forty access points, one of them down.
    hotel: network([router("gate", "Gateway", null)], ...Array.from({length: 40}, (_, index) =>
      [point("room" + index, "Room " + (100 * (1 + Math.floor(index / 10)) + index % 10 + 1), "gate", index === 26 ? down : {}), index === 26 ? {} : {2.4: varied(index, 3), 5: varied(index + 2, 5)}])),
    // An integration that reports neither a band nor a link, and an access point nobody attached.
    bare: network([router("box", "Router", null), {0: 11}], [point("lounge", "Lounge", "box", unsaid), {0: 6}], [point("bedroom", "Bedroom", "box", unsaid), {0: 3}], [point("garage", "Garage", null, unsaid), {0: 2}]),
    // Chains of repeaters, one of which is down in the middle of its chain.
    chain: network([router("box", "Router", null), {5: 2}], ...Array.from({length: 11}, (_, index) =>
      [point("relay" + index, "Relay " + (index + 1), index % 6 ? "relay" + (index - 1) : "box", {...air, ...(index === 8 ? down : {})}), index === 8 ? {} : {5: index % 3}])),
    // An access point alone on the page, then several that nothing attaches.
    alone: network([point("only", "Only one", null, unsaid), {5: 4}]),
    lost: network([point("one", "One", null, unsaid), {5: 4}], [point("two", "Two", null, unsaid), {5: 1}]),
  };
})();
