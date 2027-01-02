// The Wi-Fi networks of the invented homes, read from their access points by the rule of the backend
// (`model/wifi_networks.py`): one name within the network of one router, or of one access point that
// says it is another network there. `settled` holds what an administrator said, by "holder|name".
const fixtureNetworks = (nodes, settled = {}) => {
  const byId = new Map(nodes.map(node => [node.node_id, node])), routes = node => ["router", "gateway"].includes(node?.node_type), found = new Map();
  const head = node => { for (let item = node, seen = new Set(); item && !seen.has(item); seen.add(item), item = byId.get(item.parent_id)) if (routes(item)) return item.node_id; return node.node_id; };
  for (const node of nodes) for (const radio of node.wifi_radios ?? []) for (const network of radio.networks) {
    if (!network.ssid) continue;
    const own = settled[node.node_id + "|" + network.ssid] && head(node) !== node.node_id, holder = own ? node.node_id : head(node), key = holder + "|" + network.ssid;
    if (!found.has(key)) found.set(key, {router_id: holder, ssid: network.ssid, ...(own ? {own: true} : {}), points: new Map()});
    const point = found.get(key).points.get(node.node_id) ?? {bands: new Set(), said: new Set()};
    if (radio.band_ghz) point.bands.add(radio.band_ghz); else point.no_band = true;
    point.said.add(network.purpose);
    found.get(key).points.set(node.node_id, point);
  }
  return [...found.values()].map(({points, ...network}) => {
    const held = settled[network.router_id + "|" + network.ssid], said = new Set([...points.values()].flatMap(point => [...point.said]).filter(Boolean));
    const state = held ? "set" : said.size > 1 ? "conflict" : !said.size ? "unset" : [...points.values()].some(point => point.said.has(undefined)) ? "partial" : "agreed";
    const told = held ?? (said.size === 1 ? {purpose: [...said][0]} : {});
    return {...network, state, ...told, access_points: [...points].map(([id, point]) => ({node_id: id, bands: [...point.bands].sort((a, b) => a - b), ...(point.no_band ? {no_band: true} : {}),
      ...(state !== "set" && point.said.size && [...point.said].some(Boolean) ? {said: [...point.said].filter(Boolean).sort()} : {}), ...(state === "partial" && point.said.has(undefined) ? {silent: true} : {})})),
      token: [...JSON.stringify([network.router_id, network.ssid, state, told, points.size])].reduce((sum, char) => (sum * 31 + char.codePointAt(0)) % 0xffffffff, 7).toString(16).padStart(16, "0")};
  });
};
// What the backend answers to `set_wifi_networks`: the uses said are kept, and leave the radios.
const settleFixtureNetworks = (nodes, settled, networks) => {
  const now = {...settled};
  for (const {router_id, ssid, purpose, label, goal, apart = [], join, forget} of networks) {
    const key = router_id + "|" + ssid;
    if (join || forget) { delete now[key]; continue; }
    now[key] = {...(purpose ? {purpose} : {}), ...(label ? {label} : {}), ...(goal ? {goal} : {})};
    for (const id of apart) now[id + "|" + ssid] = {};
  }
  return now;
};
