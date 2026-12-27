// List view: the equipment tree with its branches, and the path of the branch being read.

interface LanTopologyView {
  renderTreeList: typeof lanTopologyRenderTreeList;
}

LanTopologyView.prototype.renderTreeList = lanTopologyRenderTreeList;

function lanTopologyRenderTreeList(this: LanTopologyView, snapshot: Snapshot, statuses: Record<string, string>, query: string, nodes: TopologyNode[], matching: Set<string> | null,
  visible: ReturnType<typeof topologyContext> | null): void {
  const children = topologyChildren(nodes);
  for (const id of this.collapsedBranches) {
    if (!children.has(id)) this.collapsedBranches.delete(id);
  }

  const focused = (this.shadowRoot?.activeElement as HTMLElement | null)?.dataset.treeControl;
  const controls = new Map<string, HTMLButtonElement>();
  const registerControl = (button: HTMLButtonElement, key: string) => {
    button.dataset.treeControl = key;
    controls.set(key, button);
  };
  const countDescendants = (id: string) => {
    const pending = [...(children.get(id) ?? [])];
    for (let i = 0; i < pending.length; i++) {
      const descendants = children.get(pending[i].node_id);
      if (descendants) pending.push(...descendants);
    }
    return pending.length;
  };

  const groups = new Map<string,string>();
  for (const node of snapshot.nodes) {
    if (node.parent_id || node.is_root || node.node_id === this.config.root) continue;
    if (node.observed_wifi_parent_id || diagramInfrastructure.has(node.node_type ?? "")) continue;
    const label = node.estimated_wifi_parent_id ? estimatedLabel(this.messages, node)
      : node.last_wifi_parent_id && node.link !== "wired" ? this.messages.wifi_last_known
      : node.network_router_id ? (node.link === "wifi" ? this.messages.network_only : seenWired(node) ? this.messages.wired_to_place : "")
      : node.is_root === false ? this.messages.unattached : "";
    if (label) groups.set(node.node_id,label);
  }
  const compare = this.alphabetical();
  const compareNodes = topologyOrder(children,this.locale.language);
  const branch = (parent: string | null): HTMLUListElement => {
    const list = document.createElement("ul");
    if (parent === null) list.className = "card-tree";
    const grouped = new Map<string,{members:HTMLUListElement;summary:HTMLElement}>();
    const entries: {item:HTMLElement; name:string; rank:number; key:string}[] = [];
    for (const node of [...(children.get(parent) ?? [])].sort(compareNodes)) {
      const id = node.node_id;
      if (visible && !visible.has(id)) continue;
      const item = document.createElement("li");
      const row = document.createElement("div");
      row.className = "device-row";
      row.dataset.health = node.effective_status;
      row.dataset.kind = node.node_type ?? "device";
      item.append(row);
      row.classList.toggle("filter-context", matching !== null && !matching.has(id));
      const hasChildren = children.has(id);
      const collapsed = !matching && this.collapsedBranches.has(id);
      if (hasChildren && !matching) {
        const toggle = document.createElement("button");
        toggle.type = "button";
        toggle.textContent = collapsed ? "+" : "−";
        toggle.setAttribute("aria-expanded", String(!collapsed));
        const action = collapsed ? this.messages.expand_device : this.messages.collapse_device;
        toggle.setAttribute("aria-label", this.format(action, { name: node.name }));
        toggle.addEventListener("click", () => {
          if (collapsed) this.collapsedBranches.delete(id);
          else this.collapsedBranches.add(id);
          console.debug("[ha_network_center] Branch display changed", collapsed ? "expanded" : "collapsed");
          this.render();
        });
        registerControl(toggle, `branch:${id}`);
        row.append(toggle, " ");
      }
      const label = document.createElement("button");
      label.type = "button";
      label.className = "device-label";
      const title = document.createElement("span");
      title.className = "device-label-text";
      const name = document.createElement("span");
      name.className = "device-label-name";
      name.textContent = node.name;
      title.append(name);
      // Second line, as in the overview: the IP address, or the MAC address when no IP is
      // known. The link stays in the badge on the right.
      const subtitle = equipmentAddress(this.messages, node);
      if (subtitle) {
        const sub = document.createElement("small");
        sub.className = "device-label-sub";
        sub.textContent = subtitle;
        title.append(sub);
      }
      label.append(equipmentIcon(node.node_type, node.icon), title);
      label.setAttribute("aria-pressed", String(this.selection === id));
      label.addEventListener("click", () => void this.selectNode(id));
      if (query && matching?.has(id)) label.classList.add("search-match");
      registerControl(label, `node:${id}`);
      const stateLabel = statuses[node.effective_status] ?? this.messages.unknown;
      // The accessible name starts with what the row shows (its name, then its address), so a
      // reader who speaks the visible words to a voice control finds the row; the state follows.
      // What the row says before its state, kept for the state that changes in place (see ``panel-feed.ts``).
      label.dataset.name = [node.name, subtitle].filter(Boolean).join(" ");
      label.setAttribute("aria-label", label.dataset.name + " · " + stateLabel);
      row.append(label);
      this.appendBand(row, node);
      row.append(statusPill(node.effective_status, stateLabel));
      if (collapsed) {
        const hidden = document.createElement("small");
        const count = countDescendants(id);
        hidden.textContent = ` · ${this.format(pluralText(this.messages.hidden_devices, this.locale.language, count), { count })}`;
        row.append(hidden);
      } else if (hasChildren) {
        const subtree = branch(id);
        if (subtree.childElementCount) item.append(subtree);
      }
      const groupName = groups.get(id);
      if (!groupName) {
        entries.push({item,name:node.name,rank:topologyRank(node,children),key:id});
        continue;
      }
      let group = grouped.get(groupName);
      if (!group) {
        group = {members:document.createElement("ul"), summary:document.createElement("summary")};
        grouped.set(groupName,group);
        const container = document.createElement("li");
        container.className = "network-group";
        const details = document.createElement("details");
        const key = JSON.stringify([parent,groupName]);
        details.open = !!matching || !this.collapsedNetworkGroups.has(key);
        details.ontoggle = () => {
          if (matching || !details.isConnected) return;
          if (details.open) this.collapsedNetworkGroups.delete(key);
          else this.collapsedNetworkGroups.add(key);
        };
        details.append(group.summary,group.members);
        container.append(details);
        entries.push({item:container,name:groupName,rank:groupName === this.messages.wifi_estimated_by_ip ? 3 : 4,key});
      }
      group.members.append(item);
    }
    for (const [name, group] of grouped) {
      // The group reads as a row of the tree: its name, then the number of devices it holds.
      const title = document.createElement("span");
      title.textContent = name;
      const total = document.createElement("small");
      total.textContent = group.members.childElementCount.toLocaleString(this.locale.language);
      group.summary.replaceChildren(title, total);
    }
    entries.sort((a,b) => a.rank - b.rank ||
      compare(a.name,b.name) || a.key.localeCompare(b.key));
    list.append(...entries.map(entry => entry.item));
    return list;
  };
  const tree = branch(null);
  if (tree.childElementCount) {
    const scroll = this.list.scrollTop;
    const path = document.createElement("div");
    path.setAttribute("role","navigation");
    path.className = "list-path";
    path.setAttribute("aria-label",this.messages.explorer_path);
    this.list.replaceChildren(path,tree);
    const rows = [...tree.querySelectorAll<HTMLButtonElement>('[data-tree-control^="node:"]')];
    const byId = new Map(nodes.map(node=>[node.node_id,node]));
    let last = "";
    const updatePath = () => {
      const top = this.list.getBoundingClientRect().top + path.offsetHeight;
      let lo = 0, hi = rows.length;
      while (lo < hi) {
        const mid = (lo + hi) >>> 1;
        if (rows[mid].getBoundingClientRect().bottom < top) lo = mid + 1;
        else hi = mid;
      }
      const id = rows[lo]?.dataset.treeControl?.slice(5);
      const parent = this.list.scrollTop > 4 && id ? byId.get(id)?.parent_id ?? "" : "";
      if (parent === last) return;
      last = parent;
      path.replaceChildren();
      const seen = new Set<string>();
      for (let key = parent; key && !seen.has(key); key = byId.get(key)?.parent_id ?? "") {
        seen.add(key);
        const target = controls.get("node:" + key);
        if (!target) continue;
        const crumb = document.createElement("button");
        crumb.textContent = byId.get(key)?.name ?? "";
        crumb.onclick = () => {
          this.list.scrollTop += target.getBoundingClientRect().top - this.list.getBoundingClientRect().top - path.offsetHeight;
          target.focus({preventScroll:true});
        };
        path.prepend(crumb);
      }
    };
    this.list.onscroll = updatePath;
    this.list.scrollTop = scroll;
    updatePath();
    if (focused) (controls.get(focused) ?? this.search).focus({preventScroll:true});
  } else {
    this.list.textContent = this.messages.no_devices_to_display;
  }
}
