// Use the physical parent first, then progressively less precise attachment evidence: the
// access point observed now, the one estimated from the address, the last one observed.
function displayNode(node: TopologyNode): TopologyNode {
  const observed = node.link !== "wired" && node.observed_wifi_parent_id;
  const estimated = node.link !== "wired" && node.estimated_wifi_parent_id;
  const last = node.link !== "wired" && node.last_wifi_parent_id;
  const parent = node.parent_id || observed || estimated || last || node.network_router_id;
  const mapAssociation = node.parent_id || observed ? undefined
    : estimated ? "estimated" : last ? "last_known" : node.network_router_id ? "network" : undefined;
  // A declared link wins; without one, the link the sources show now or last showed.
  const declared = node.link && node.link !== "unknown";
  const link = node.link === "wired" ? "wired" : node.observed_wifi_parent_id ||
    (node.wifi_band_ghz != null && !declared) ? "wifi" : declared ? node.link : node.detected_link ?? node.link;
  return {...node, parent_id:parent ?? null, mapAssociation, link, linkDetected: !declared && link === node.detected_link,
    // An access point that goes on without its cable hangs by a radio, at no declared speed, until the cable is back.
    ...(node.uplink_lost_at ? {link: "mesh", speed_mbps: null} : {})};
}

// Every equipment as the views draw it. A declared tree holds no loop, but a reading may place an equipment under
// one that hangs from it (an access point attached below the client that was last seen with it): that reading is
// then no attachment, and is left out. Followed, the loop would take both out of every view and never end.
function displayNodes(nodes: TopologyNode[]): TopologyNode[] {
  const shown = nodes.map(displayNode);
  const byId = new Map(shown.map(node => [node.node_id, node]));
  nodes.forEach((source, index) => {
    const node = shown[index];
    if (!node.parent_id || node.parent_id === source.parent_id) return;
    const seen = new Set([node.node_id]);
    for (let above = byId.get(node.parent_id); above; above = byId.get(above.parent_id ?? "")) {
      if (above.node_id === node.node_id) {
        node.parent_id = null;
        node.mapAssociation = undefined;
        break;
      }
      // A loop further up is cut where its own reading stands.
      if (seen.has(above.node_id)) break;
      seen.add(above.node_id);
    }
  });
  return shown;
}

function topologyChildren(nodes: TopologyNode[]) {
  const ids = new Set(nodes.map(node => node.node_id));
  const children = new Map<string | null, TopologyNode[]>();
  for (const node of nodes) {
    const parent = node.parent_id && ids.has(node.parent_id) ? node.parent_id : null;
    const siblings = children.get(parent) ?? [];
    siblings.push(node);
    children.set(parent,siblings);
  }
  return children;
}

function branchNodes(nodes: TopologyNode[], root?: string, preserveParent = false) {
  if (!root) return nodes;
  const first = nodes.find(node => node.node_id === root);
  if (!first) return [];
  const result = [preserveParent ? first : {...first,parent_id:null}];
  const children = topologyChildren(nodes);
  const seen = new Set([root]);
  for (const node of result) {
    for (const child of children.get(node.node_id) ?? []) {
      if (seen.has(child.node_id)) continue;
      seen.add(child.node_id);
      result.push(child);
    }
  }
  return result;
}

function topologyRank(node: TopologyNode, children: Map<string | null,TopologyNode[]>) {
  if (diagramInfrastructure.has(node.node_type ?? "")) return 0;
  return children.has(node.node_id) ? 1 : 2;
}

function topologyOrder(children: Map<string | null,TopologyNode[]>, language: string, sort?:string) {
  const compare = new Intl.Collator(language,{numeric:true,sensitivity:"base"}).compare;
  const order = ["offline","unreachable","unknown","maintenance","sleeping","powered_off","away","online"];
  return (a:TopologyNode,b:TopologyNode) => topologyRank(a,children) - topologyRank(b,children)
    || (sort === "status" ? order.indexOf(a.effective_status)-order.indexOf(b.effective_status) : 0)
    || compare(a.name,b.name) || a.node_id.localeCompare(b.node_id);
}
