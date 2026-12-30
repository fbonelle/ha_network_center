// The network on paper: in what order to restart it, what is plugged where, the Wi-Fi networks,
// the addresses and every equipment, for the day when Home Assistant is not there to tell. It is
// made from the declared tree in the browser, printed or downloaded, and stored nowhere. A part
// nothing is known of is left out, so that it holds for a small network as for a large one.

interface NetworkFileInput {
  nodes: TopologyNode[];
  /** The equipment the network is watched from, on which Home Assistant runs, when it is set. */
  observer?: string | null;
  plans?: AddressPlan[] | null;
  now: Date;
  timeZone?: string;
}

/** One step of a restart: its sentence, and the names it is about. */
interface RestartStep {
  step: "box" | "router" | "others" | "points" | "home";
  names: string[];
  parent?: string;
}

/** How deep each equipment stands under the top of its network; a loop two readings make ends where it closes. */
function networkDepths(nodes: TopologyNode[]): Map<string, number> {
  const byId = new Map(nodes.map(node => [node.node_id, node])), depths = new Map<string, number>();
  for (const node of nodes) {
    const seen = new Set<string>();
    let parent = node.parent_id ? byId.get(node.parent_id) : undefined;
    while (parent && !seen.has(parent.node_id)) {
      seen.add(parent.node_id);
      parent = parent.parent_id ? byId.get(parent.parent_id) : undefined;
    }
    depths.set(node.node_id, seen.size);
  }
  return depths;
}

/**
 * The order in which to restart a network, from the declared tree alone: what gives the Internet
 * access, the routers under it, what else carries network equipment, the access points nothing
 * hangs from, then the equipment Home Assistant runs on. A step nobody stands in is left out.
 */
function restartOrder(nodes: TopologyNode[], observer: string | null | undefined, language: string): RestartStep[] {
  const children = topologyChildren(nodes), byId = new Map(nodes.map(node => [node.node_id, node])), depths = networkDepths(nodes);
  const compare = new Intl.Collator(language, {numeric: true, sensitivity: "base"}).compare;
  const carried = nodes.filter(node => node.node_id !== observer && isInfrastructure(node, children))
    .sort((a, b) => depths.get(a.node_id)! - depths.get(b.node_id)! || compare(a.name, b.name));
  const routes = (node: TopologyNode) => node.node_type === "gateway" || node.node_type === "router";
  // An access point other network equipment hangs from is restarted with what carries the network.
  const point = (node: TopologyNode) => node.node_type === "access_point"
    && !(children.get(node.node_id) ?? []).some(child => child.node_id === observer || isInfrastructure(child, children));
  const steps: RestartStep[] = carried.filter(routes).map(node => {
    const parent = node.parent_id ? byId.get(node.parent_id) : undefined;
    return parent ? {step: "router", names: [node.name], parent: parent.name} : {step: "box", names: [node.name]};
  });
  const others = carried.filter(node => !routes(node) && !point(node)), points = carried.filter(point), home = observer ? byId.get(observer) : undefined;
  if (others.length) steps.push({step: "others", names: others.map(node => node.name)});
  if (points.length) steps.push({step: "points", names: points.map(node => node.name)});
  // A network of one piece of equipment, where Home Assistant runs too, has no order to give.
  if (home && steps.length) steps.push({step: "home", names: [home.name]});
  return steps;
}

/** The declared Wi-Fi networks by name: what each is for, and the equipment that broadcasts it. */
function broadcastNetworks(nodes: TopologyNode[], language: string): {name: string; purpose?: WifiPurpose; by: string[]}[] {
  const compare = new Intl.Collator(language, {numeric: true, sensitivity: "base"}).compare;
  const found = new Map<string, {name: string; purpose?: WifiPurpose; by: string[]}>();
  for (const node of [...nodes].sort((a, b) => compare(a.name, b.name))) {
    for (const network of (node.wifi_radios ?? []).flatMap(radio => radio.networks)) {
      if (!network.ssid) continue;
      const entry = found.get(network.ssid) ?? {name: network.ssid, by: []};
      entry.purpose ??= network.purpose;
      if (!entry.by.includes(node.name)) entry.by.push(node.name);
      found.set(network.ssid, entry);
    }
  }
  const rank = (purpose?: WifiPurpose) => purpose ? ["main", "iot", "guest"].indexOf(purpose) : 3;
  return [...found.values()].sort((a, b) => rank(a.purpose) - rank(b.purpose) || compare(a.name, b.name));
}

/** A text as HTML: what a name holds is never read as a tag. */
function escapeHtml(text: string): string {
  return text.replace(/[&<>"']/g, sign => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"})[sign]!);
}

const networkFileStyle = `
  @page {margin: 13mm 13mm 15mm; @bottom-right {content: counter(page) " / " counter(pages); font: 9pt system-ui, sans-serif; color: #435362}}
  * {box-sizing: border-box}
  body {margin: 0 auto; max-width: 184mm; padding: 1px 0; font: 10pt/1.4 system-ui, sans-serif; color: #17212b; background: #fff; overflow-wrap: break-word}
  header {display: flex; justify-content: space-between; align-items: end; gap: 16px; border-bottom: 2px solid #15698e; padding-bottom: 8px}
  h1 {margin: 0; font-size: 18pt; font-weight: 600}
  h2 {margin: 14px 0 5px; font-size: 12pt; font-weight: 600; color: #15698e; break-after: avoid}
  h3 {margin: 8px 0 2px; font-size: 10pt; font-weight: 600; break-after: avoid}
  p {margin: 4px 0}
  small, th, .quiet {color: #435362}
  small {font-size: inherit}
  ol {margin: 0; padding: 8px 12px; list-style: none; border: 1px solid #b9c5ce; border-radius: 8px; break-inside: avoid}
  ol li {display: grid; grid-template-columns: 20px 1fr; margin: 3px 0}
  b {font-weight: 600}
  table {width: 100%; border-collapse: collapse}
  th, td {padding: 3px 10px 3px 0; border-bottom: 1px solid #d3dce3; text-align: start; vertical-align: top; font-weight: 400}
  /* A name without a space, however long, stays inside its column. */
  td {overflow-wrap: anywhere}
  tr {break-inside: avoid}
  /* An address is read in one piece. */
  .address {white-space: nowrap}
  .page {font-size: 9pt}
  .page h2 {margin-top: 0}
  .columns {display: grid; grid-template-columns: 1fr 1fr; gap: 0 28px}
  .tree, .tree ul {margin: 0; padding: 0; list-style: none}
  .tree ul {margin-inline-start: 7px; padding-inline-start: 11px; border-inline-start: 1px solid #b9c5ce}
  .page {break-before: page}
  footer {margin-top: 20px; padding-top: 6px; border-top: 1px solid #d3dce3; color: #435362}
  @media screen {body:not([data-paper]) {padding: 24px 16px} body:not([data-paper]) .page h2 {margin-top: 28px}}
  @media screen and (max-width: 640px) {.columns {grid-template-columns: 1fr}}`;

/** The whole file as one HTML page that loads nothing. */
function networkFileHtml(m: TopologyMessages, language: string, input: NetworkFileInput): string {
  const w = m.network_file, a = m.addresses, nodes = input.nodes, text = escapeHtml;
  const children = topologyChildren(nodes), byId = new Map(nodes.map(node => [node.node_id, node])), order = topologyOrder(children, language, "name");
  const compare = new Intl.Collator(language, {numeric: true, sensitivity: "base"}).compare;
  const day = new Intl.DateTimeFormat(language, {dateStyle: "long", timeZone: input.timeZone}).format(input.now);
  // The names of a sentence stand out; the sentence and the names are both written as text.
  const fill = (sentence: string, values: Record<string, string>) =>
    text(sentence).replace(/\{([a-z_]+)\}/g, (whole, key: string) => Object.hasOwn(values, key) ? values[key] : whole);
  const bold = (name: string) => "<b>" + text(name) + "</b>";
  // A column nothing is known in is left out.
  const table = (titles: string[], lines: string[][]) => {
    const kept = lines.length ? lines[0].map((_, place) => lines.some(line => line[place] !== "–")) : [];
    const head = titles.filter((_, place) => kept[place]), rows = lines.map(line => line.filter((_, place) => kept[place]));
    return "<table>" + (head.length ? "<thead><tr>" + head.map(cell => '<th scope="col">' + text(cell) + "</th>").join("") + "</tr></thead>" : "")
    + "<tbody>" + rows.map(row => "<tr>" + row.map(cell => (/^[0-9a-f.:/ –]{7,}$/i.test(cell) ? '<td class="address">' : "<td>") + text(cell) + "</td>").join("") + "</tr>").join("") + "</tbody></table>";
  };
  const section = (title: string, body: string, page = false) => body && `<section${page ? ' class="page"' : ""}><h2>${text(title)}</h2>${body}</section>`;
  const room = (node: TopologyNode) => [node.organization?.area, node.organization?.floor].filter(Boolean).join(" · ") || "–";
  const parentOf = (node: TopologyNode) => (node.parent_id ? byId.get(node.parent_id)?.name : undefined) ?? "–";
  const plugged = (node: TopologyNode) => parentOf(node) + (node.parent_port ? " · " + formatTopologyMessage(m.ports.port, language, {number: node.parent_port}) : "");
  const link = (node: TopologyNode) => node.link === "wifi" || node.link === "mesh" ? m.wifi : node.speed_mbps ? rateText(language, node.speed_mbps) : "–";
  const address = (node: TopologyNode) => node.ip ?? (node.unmanaged ? a.no_address : "–");

  const steps = restartOrder(nodes, input.observer, language).map(({step, names, parent}, place) => "<li><span>" + (place + 1).toLocaleString(language) + ".</span><span>"
    + fill(w[step], {name: bold(names[0]), names: names.map(bold).join(", "), parent: text(parent ?? "")}) + "</span></li>");
  const carriers = nodes.filter(node => isInfrastructure(node, children) || node.node_type === "server" || node.node_id === input.observer);
  const shown = new Set(carriers.map(node => node.node_id));
  // What carries the network, from the top down; an equipment two readings place under each other is drawn once.
  const drawn = new Set<string>();
  const branch = (parent: string | null): string => {
    const items = [...children.get(parent) ?? []].filter(node => shown.has(node.node_id) && !drawn.has(node.node_id)).sort(order).map(node => {
      drawn.add(node.node_id);
      const by = parent === null ? "" : link(node);
      return "<li>" + text(node.name) + (by && by !== "–" ? " <small>· " + text(by) + "</small>" : "") + branch(node.node_id) + "</li>";
    });
    return items.length ? "<ul" + (parent === null ? ' class="tree"' : "") + ">" + items.join("") + "</ul>" : "";
  };
  const networks = broadcastNetworks(nodes, language);
  const wifi = networks.length ? table([w.wifi_name, m.radios.purpose, w.wifi_by],
    networks.map(item => [item.name, item.purpose ? m.radios.purposes[item.purpose] : "–", item.by.join(", ")])) + '<p class="quiet">' + text(w.no_passwords) + "</p>" : "";
  const plans = input.plans ?? [], several = plans.length > 1, ranges = (plan: AddressPlan) => [
    ...(plan.dhcp_range ? [[m.plan.dhcp_range, plan.dhcp_range.join(" – ")]] : []), ...plan.static_ranges.map(range => [m.plan.static_range, range.join(" – ")])];
  const figures = plans.map(plan => {
    const counts = plan.counts, rows: [string, number][] = [[w.reserved, counts.reserved ?? 0], [w.static, counts.static ?? 0],
      [w.dynamic, (counts.dynamic ?? 0) + (counts.unreserved ?? 0)], [w.unknown, counts.unknown ?? 0], [w.free, freeAddresses(plan)]];
    return (several ? "<h3>" + text(plan.network) + "</h3>" : "") + table([], rows.filter(row => row[1]).map(([label, value]) => [label, value.toLocaleString(language)]));
  }).join("");
  const kinds: Record<AddressKind | "kept", string> = {router: m.plan.kind_router, reserved: m.plan.kind_reserved, kept: m.plan.kind_kept, static: m.plan.kind_static, dynamic: m.plan.kind_dynamic,
    unreserved: m.plan.kind_dynamic, unknown: m.plan.kind_unknown, ignored: m.plan.kind_ignored};
  const everything = [...nodes].sort((left, right) => compare(left.name, right.name));

  const [tree, middle] = [section(w.tree, branch(null)), section(w.wifi, wifi) + section(w.addresses, figures)];
  return `<!doctype html><html lang="${text(language)}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>${text(w.title)} · ${text(day)}</title>`
    + `<style>${networkFileStyle}</style></head><body><header><div><h1>${text(w.title)}</h1><p class="quiet">${fill(w.lead, {date: text(day)}).replace(/\.\.$/, ".")}</p></div>`
    + `<p class="quiet">${text(formatTopologyMessage(pluralText(pluralForms(m.actions, "devices"), language, nodes.length), language, {count: nodes.length}))}</p></header>`
    + section(w.order, steps.length ? "<ol>" + steps.join("") + "</ol>" : "")
    + (tree && middle ? `<div class="columns"><div>${tree}</div><div>${middle}</div></div>` : tree + middle)
    // In the order of the tree above; what it could not draw, held by a loop, comes last.
    + section(w.carriers, carriers.length ? table([a.equipment, w.room, a.ip, w.plugged, w.speed],
      [...drawn].map(id => byId.get(id)!).concat(carriers.filter(node => !drawn.has(node.node_id))).map(node => [node.name, room(node), address(node), plugged(node), link(node)])) : "")
    + section(w.all, table([a.equipment, w.room, a.ip, a.mac, w.plugged], everything.map(node => [node.name, room(node), address(node), macText(node) || "–", plugged(node)])), true)
    + section(w.plan, plans.map(plan => "<h3>" + text(plan.network) + "</h3>"
      + ranges(plan).map(([label, range]) => "<p>" + text(label) + " <small>" + text(range) + "</small></p>").join("") + table([a.ip, a.equipment, ""],
      planCells(plan).map(item => [item.ip, (item.node_id ? byId.get(item.node_id)?.name : item.name) || m.plan.unknown_name, kinds[item.kind]]))).join(""), true)
    + `<footer>${text(w.foot)}</footer></body></html>`;
}
