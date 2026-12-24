// The explorer follows the card's selection: selecting a branch opens its column,
// selecting a device highlights it in its column. Up to three levels stay open as
// columns; the levels above fold into narrow rails, and the path above the columns
// leads back to any ancestor.
type ExplorerLevel = {depth: number, owner?: TopologyNode, members: TopologyNode[]};

const explorerNarrowWidth = 520;
// Column and rail sizes used to decide how many levels stay open.
const explorerColumnWidth = 236;
const explorerRailWidth = 64;
const explorerGap = 8;

class NetworkExplorer {
  private path: string[] = [];
  // The card's selection. A selected branch opens its column; a selected leaf is
  // highlighted in its column and never extends the path.
  selected?: string;
  private drawnPath = "";
  private travel?: "back" | "forward";
  private start?: string;
  private expanded = new Set<string>();
  private detailScroll = 0;
  private drawnDepth = 0;
  // When set, the path is drawn here (the panel's sub-view bar) instead of above the columns.
  pathHost?: HTMLElement;

  restorePosition(host: HTMLElement) { host.scrollTop = this.detailScroll; }

  draw(host: HTMLElement, nodes: TopologyNode[], config: CardOptions, locale: ReturnType<typeof topologyLocale>,
       link: (node: TopologyNode) => string, inspect: (id:string) => void, navigate: () => void) {
    const m = locale.messages;
    if (!nodes.length) { this.pathHost?.replaceChildren(); host.textContent = m.no_devices_to_display; return; }
    const byId = new Map(nodes.map(node => [node.node_id,node]));
    const children = topologyChildren(nodes);
    const order = topologyOrder(children,locale.language,config.sort_by);
    const roots = [...children.get(null) ?? []].sort(order);

    if (this.start !== config.root) {
      this.start = config.root;
      this.expanded.clear();
      this.path = config.root && byId.has(config.root) ? this.lineage(config.root,byId) : [];
      this.selected = undefined;
      console.debug("[ha_network_center] Explorer path reset: depth=%d", this.path.length);
    }
    if (this.selected && !byId.has(this.selected)) this.selected = undefined;
    const anchor = this.selected ? (children.has(this.selected) ? this.selected : byId.get(this.selected)?.parent_id)
      : [...this.path].reverse().find(id => byId.has(id));
    const path = anchor ? this.lineage(anchor,byId) : [];
    if (path.length !== this.path.length || path.some((id,i) => id !== this.path[i])) {
      this.path = path;
      console.debug("[ha_network_center] Explorer ancestry updated: depth=%d", path.length);
    }
    if (!this.path.length && roots.length === 1) this.path = [roots[0].node_id];

    const totals = new Map<string,number>();
    const total = (id: string): number => {
      const known = totals.get(id);
      if (known !== undefined) return known;
      totals.set(id,0);
      const count = (children.get(id) ?? []).reduce((sum,child) => sum + 1 + total(child.node_id),0);
      totals.set(id,count);
      return count;
    };
    const span = (id: string) => {
      const direct = children.get(id)?.length ?? 0, all = total(id);
      const counts = m.explorer_counts;
      const first = formatTopologyMessage(pluralText(pluralForms(counts, "direct"), locale.language, direct),
        locale.language,{count:direct});
      return all > direct ? first + " · " + formatTopologyMessage(counts.total,locale.language,{count:all}) : first;
    };

    // One level per column: the top level, then the children of each branch on the path.
    const levels: ExplorerLevel[] = [{depth:0,members:roots}];
    this.path.forEach((id,index) => {
      const members = children.get(id);
      if (members?.length) levels.push({depth:index + 1,owner:byId.get(id),members:[...members].sort(order)});
    });
    // A lone top node is already named by the first column header and the path.
    if (roots.length === 1 && levels.length > 1) levels.shift();

    // As many open columns as fit (at most three), leaving room for the rails of the folded levels.
    const width = (host.clientWidth || 720) - 12;
    const narrow = width < explorerNarrowWidth;
    // Columns come first: rails shrink to one before a column is given up.
    const fits = (columns: number, rails: number) =>
      columns * explorerColumnWidth + (columns - 1 + rails) * explorerGap + rails * explorerRailWidth <= width;
    let open = 1, maxRails = 1;
    if (!narrow) {
      for (let candidate = Math.min(3, levels.length); candidate >= 1; candidate--) {
        let rails = Math.min(levels.length - candidate, 3);
        while (rails > 1 && !fits(candidate, rails)) rails--;
        if (fits(candidate, Math.min(rails, levels.length - candidate))) { open = candidate; maxRails = rails; break; }
      }
    }
    const folded = levels.length - open;

    // Every row, column title and path step selects its device: the card opens
    // its details and the columns follow the selection.
    const choose = (id: string) => {
      this.detailScroll = host.scrollTop;
      console.debug("[ha_network_center] Explorer selection changed");
      inspect(id);
    };

    const fragment = document.createDocumentFragment();
    const crumbs = document.createElement("div");
    crumbs.className = "explorer-path";
    crumbs.setAttribute("role","navigation");
    crumbs.setAttribute("aria-label",m.explorer_path);
    if (roots.length > 1) {
      const all = document.createElement("button");
      all.type = "button";
      all.append(Object.assign(document.createElement("span"),{textContent:m.local_network}));
      all.onclick = () => { this.path = []; navigate(); };
      if (!this.path.length) all.setAttribute("aria-current","page");
      crumbs.append(all);
    }
    this.path.forEach((id,index) => {
      const button = document.createElement("button");
      button.type = "button";
      const label = document.createElement("span");
      label.textContent = byId.get(id)?.name ?? id;
      button.append(label);
      button.onclick = () => choose(id);
      if (id === this.selected) button.setAttribute("aria-current","page");
      crumbs.append(button);
    });
    if (this.pathHost) this.pathHost.replaceChildren(crumbs);
    else fragment.append(crumbs);

    const columns = document.createElement("div");
    columns.className = "explorer-columns";
    columns.dataset.current = this.path.at(-1) ?? "";
    const unassigned = isUnassigned;
    const row = (node: TopologyNode, level: ExplorerLevel) => {
      const item = document.createElement("button");
      item.type = "button";
      item.className = "explorer-row";
      item.dataset.explorerNode = item.dataset.liveNode = node.node_id;
      item.dataset.health = node.effective_status;
      item.dataset.kind = node.node_type ?? "device";
      item.toggleAttribute("data-active-link",(node.traffic_mbps ?? 0) > 0);
      const onPath = this.path[level.depth] === node.node_id;
      item.toggleAttribute("data-on-path",onPath);
      if (this.selected === node.node_id) item.setAttribute("aria-current","true");
      const icon = document.createElement("span");
      icon.className = "explorer-icon";
      icon.append(equipmentIcon(node.node_type,node.icon));
      const text = document.createElement("span");
      text.className = "explorer-text";
      const name = document.createElement("span");
      name.className = "explorer-name";
      name.textContent = node.name;
      // Under the name: the IP address (the MAC address when no IP is known), then the link medium
      // and speed. A state other than online comes first on that line, so the name keeps the whole
      // width; the link is then left to the record.
      const meta = document.createElement("span");
      meta.className = "explorer-meta";
      const status = m.statuses[node.effective_status as keyof typeof m.statuses] ?? m.unknown;
      const about = [equipmentAddress(m, node), node.parent_id || node.link && node.link !== "unknown" ? link(node) : "",
        node.mapAssociation === "estimated" ? estimatedLabel(m, node)
          : node.mapAssociation === "last_known" ? m.wifi_last_known : ""].filter(Boolean).join(" · ");
      // Both are drawn, and the style sheet shows the one that suits the state: a live change of
      // state only changes the flag.
      const words = document.createElement("span"), address = document.createElement("span");
      words.className = "explorer-about";
      writeParts(words, about);
      address.className = "explorer-address";
      address.textContent = equipmentAddress(m, node);
      const flag = statusPill(node.effective_status,status);
      flag.classList.add("explorer-flag");
      meta.append(flag,words,address);
      text.append(name,meta);
      item.append(icon,text);
      const branch = children.has(node.node_id);
      if (branch) {
        item.setAttribute("aria-expanded",String(onPath));
        const count = document.createElement("span");
        count.className = "explorer-count";
        count.textContent = total(node.node_id).toLocaleString(locale.language);
        count.append(equipmentIcon("switch","mdi:chevron-right"));
        item.append(count);
        item.setAttribute("aria-label",[node.name,status,about,span(node.node_id)].filter(Boolean).join(" · "));
      } else item.setAttribute("aria-label",[node.name,status,about].filter(Boolean).join(" · "));
      item.onclick = () => choose(node.node_id);
      return item;
    };

    // Folded levels become rails: the owner's icon and its name written vertically.
    // A rail selects its level's owner, which reopens that level as a column.
    for (const level of levels.slice(Math.max(0, folded - maxRails), folded)) {
      const rail = document.createElement("button");
      rail.type = "button";
      rail.className = "explorer-rail";
      const owner = level.owner;
      rail.dataset.kind = owner?.node_type ?? "device";
      rail.dataset.health = owner?.effective_status ?? "online";
      rail.dataset.explorerRail = owner?.node_id ?? "";
      const label = owner?.name ?? m.local_network;
      rail.setAttribute("aria-label", formatTopologyMessage(m.explorer_rail, locale.language, {name: label}));
      const badge = document.createElement("span");
      badge.className = "explorer-icon";
      badge.append(equipmentIcon(owner?.node_type ?? "switch", owner?.icon));
      const caption = document.createElement("span");
      caption.className = "explorer-rail-label";
      caption.textContent = label;
      rail.append(badge, caption);
      rail.onclick = () => {
        if (owner) choose(owner.node_id);
        else { this.path = []; navigate(); }
      };
      columns.append(rail);
    }

    for (const level of levels.slice(folded)) {
      const column = document.createElement("section");
      column.className = "explorer-column";
      const owner = level.owner;
      column.dataset.explorerOwner = owner?.node_id ?? "";
      column.setAttribute("aria-label",owner?.name ?? m.local_network);
      const head = document.createElement("div");
      head.className = "explorer-column-head";
      head.tabIndex = -1;
      // The column title selects its equipment, like its row in the previous column.
      const title = document.createElement(owner ? "button" : "strong");
      if (title instanceof HTMLButtonElement && owner) {
        title.type = "button";
        title.className = "explorer-owner";
        title.dataset.liveNode = owner.node_id;
        if (owner.node_id === this.selected) title.setAttribute("aria-current","true");
        title.onclick = () => choose(owner.node_id);
      }
      title.textContent = owner?.name ?? m.local_network;
      const summary = document.createElement("span");
      summary.className = "node-role";
      summary.textContent = owner ? span(owner.node_id) : roots.length.toLocaleString(locale.language);
      head.append(title,summary);
      column.append(head);
      const key = owner?.node_id ?? "";
      const limited = !!config.max_neighbors && !this.expanded.has(key) && level.members.length > config.max_neighbors;
      const shown = limited ? level.members.slice(0,config.max_neighbors) : level.members;
      for (const grouped of [false,true]) {
        const members = shown.filter(node => unassigned(node) === grouped);
        if (!members.length) continue;
        if (grouped) {
          const heading = document.createElement("h3");
          heading.className = "explorer-group";
          heading.textContent = m.explorer_unassigned + " · " + level.members.filter(unassigned).length.toLocaleString(locale.language);
          column.append(heading);
        }
        for (const node of members) column.append(row(node,level));
      }
      if (config.max_neighbors && level.members.length > config.max_neighbors) {
        const more = document.createElement("button");
        more.type = "button";
        more.className = "explorer-more";
        more.textContent = this.expanded.has(key) ? m.previous
          : m.card_controls.show_all + " (+" + (level.members.length - shown.length).toLocaleString(locale.language) + ")";
        more.onclick = () => {
          if (this.expanded.has(key)) this.expanded.delete(key); else this.expanded.add(key);
          this.draw(host,nodes,config,locale,link,inspect,navigate);
        };
        column.append(more);
      }
      columns.append(column);
    }
    fragment.append(columns);

    // Slide the columns in the direction of travel when the path changes.
    // A redraw of the same path keeps its direction, so the slide does not replay.
    const drawnPath = this.path.join("/");
    const moved = this.drawnPath !== drawnPath;
    if (this.drawnPath && moved) this.travel = this.path.length < this.drawnPath.split("/").length ? "back" : "forward";
    if (this.travel) columns.dataset.travel = this.travel;
    if (!moved) columns.dataset.settled = "";
    this.drawnPath = drawnPath;
    const scroll = moved ? 0 : host.scrollTop;
    const active = (host.getRootNode() as ShadowRoot).activeElement as HTMLElement | null;
    const focusedId = active?.dataset.explorerNode;
    host.replaceChildren(fragment);
    host.scrollTop = scroll;
    crumbs.scrollLeft = crumbs.scrollWidth;
    if (focusedId) host.querySelector<HTMLElement>(`[data-explorer-node="${CSS.escape(focusedId)}"]`)?.focus({preventScroll:true});
    if (this.drawnDepth !== levels.length) console.debug("[ha_network_center] Explorer drawn: levels=%d, open=%d", levels.length, open);
    this.drawnDepth = levels.length;
  }

  // Ancestors of a node, top first, without looping on a malformed tree.
  private lineage(id: string, byId: Map<string,TopologyNode>) {
    const path: string[] = [];
    const visited = new Set<string>();
    for (let node = byId.get(id); node && !visited.has(node.node_id); node = byId.get(node.parent_id ?? "")) {
      path.unshift(node.node_id);
      visited.add(node.node_id);
    }
    return path;
  }
}
