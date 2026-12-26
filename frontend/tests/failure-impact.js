// What the backend answers to `failure_impact`, for the synthetic networks of the browser pages:
// the same groups as `model/impact.py`, which holds the rules and their tests.
window.demoFailureImpact = (nodes, observer, nodeId) => {
  const byId = new Map(nodes.map(node => [node.node_id, node])), owners = ["gateway", "router"], radios = [...owners, "access_point"];
  const above = node => node.parent_id || (node.link !== "wired" && (node.observed_wifi_parent_id || node.estimated_wifi_parent_id
    || node.last_wifi_parent_id)) || node.network_router_id || null;
  const chain = id => { const found = []; for (let at = above(byId.get(id)); byId.has(at) && !found.includes(at); at = above(byId.get(at))) found.push(at); return found; };
  const owner = id => [id, ...chain(id)].find(item => owners.includes(byId.get(item).node_type));
  const names = node => (node.wifi_radios ?? []).flatMap(radio => radio.networks.map(network => [network.ssid, radio.band_ghz]));
  const wireless = node => node.link !== "wired" && (!!node.observed_wifi_parent_id || node.link === "wifi" || node.detected_link === "wifi");
  const path = observer && byId.has(observer) ? chain(observer) : null;
  const shortcut = () => {
    const until = path.findIndex(id => !["switch", "access_point"].includes(byId.get(id).node_type));
    return until > 0 && owners.includes(byId.get(path[until]).node_type) ? {shortcut: {node_id: path[until], spares: path.slice(0, until)}} : {};
  };
  const way = path && {node_id: observer, path, ...shortcut()};
  const stop = id => {
    const below = nodes.filter(node => node.node_id !== id && chain(node.node_id).includes(id)).map(node => node.node_id);
    const local = below.filter(item => [item, ...chain(item).slice(0, chain(item).indexOf(id))].some(key => owners.includes(byId.get(key).node_type)));
    const stopped = new Set([id, ...below.filter(item => !local.includes(item))]), others = new Set();
    const movable = [...stopped].filter(item => {
      const node = byId.get(item), serving = byId.get(above(node));
      if (item === id || !wireless(node) || radios.includes(node.node_type) || !radios.includes(serving?.node_type)) return false;
      const needed = names(serving).filter(([ssid, band]) => (!node.observed_ssid || ssid === node.observed_ssid) && (!node.wifi_band_ghz || band === node.wifi_band_ghz));
      const takers = needed.map(([ssid, band]) => nodes.filter(other => !stopped.has(other.node_id) && owner(other.node_id) === owner(serving.node_id)
        && names(other).some(([name, on]) => name === ssid && on === band)).map(other => other.node_id));
      if (!takers.length || takers.some(list => !list.length)) return false;
      takers.flat().forEach(taker => others.add(taker));
      return true;
    });
    return {node_id: id, cut: [...stopped].filter(item => item !== id && !movable.includes(item)), movable, local, others: [...others],
      silences: !!path && (id === observer || path.includes(id)), home_assistant: way};
  };
  if (nodeId) return stop(nodeId);
  const carriers = nodes.filter(node => nodes.some(other => above(other) === node.node_id)).map(node => stop(node.node_id))
    .map(({cut, movable, local, others, silences, node_id}) => ({node_id, carries: cut.length + movable.length + local.length, cut: cut.length,
      movable: movable.length, local: local.length, others: others.length, silences}))
    .sort((left, right) => right.silences - left.silences || right.carries - left.carries);
  return {home_assistant: way, carriers, unplaced: nodes.filter(node => !byId.has(above(node)) && !node.is_root && !owners.includes(node.node_type)
    && !carriers.some(item => item.node_id === node.node_id)).length,
    network_only: nodes.filter(node => wireless(node) && !node.parent_id && !node.observed_wifi_parent_id && !node.estimated_wifi_parent_id
      && !node.last_wifi_parent_id && node.network_router_id).length};
};
