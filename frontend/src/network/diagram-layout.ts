interface DiagramNode {
  node_id: string;
  parent_id: string | null;
  link?: string | null;
}

interface DiagramPosition { x: number; y: number }

function topologyContext(nodes: DiagramNode[], matching: ReadonlySet<string>): Set<string> {
  const parents = new Map(nodes.map((node) => [node.node_id, node.parent_id]));
  const visible = new Set<string>();
  for (const id of matching) {
    let current: string | null | undefined = id;
    while (current != null && parents.has(current) && !visible.has(current)) {
      visible.add(current);
      current = parents.get(current);
    }
  }
  return visible;
}

// In the horizontal layout, Wi-Fi clients of one parent are packed into a grid of
// chips from this count upward, and any other leaves from the larger count, so a
// router or an access point uses the width of the page instead of one long column.
const diagramClusterMinimum = 3;
const diagramLeafClusterMinimum = 7;
// Packed leaves are drawn as one-line chips: rows of a block are this far apart
// across the page, instead of a full node slot.
const diagramChipPitch = 44;

// A group of end devices keeps, folded, a slot this share of a regular one: it is a
// one-line handle, not a device with its name under it.
const diagramGroupSlot = 0.52;
// Alone under its parent, it shares its row with that parent, which needs the room of a
// device with its name: a little less than a regular slot.
const diagramLoneGroupSlot = 0.8;

/**
 * Lays the tree out. `grouping` carries the end-device groups of a drawing too tall for its
 * stage: `slots` gives the leaves that take less than a regular slot, and `packed` the
 * parents whose leaves are always packed, in at most three columns.
 */
function layoutTopology(nodes: DiagramNode[], horizontal = false, verticalColumn = 120, horizontalRow = 145,
                        grouping?: {slots: ReadonlyMap<string, number>; packed: ReadonlySet<string>}, horizontalColumn = 100) {
  const column = horizontal ? horizontalColumn : verticalColumn;
  const row = horizontal ? horizontalRow : 108;
  const byId = new Map(nodes.map((node) => [node.node_id, node]));
  const children = new Map<string, string[]>();
  const roots: string[] = [];
  for (const node of nodes) {
    if (node.parent_id == null || !byId.has(node.parent_id)) {
      roots.push(node.node_id);
    } else {
      const siblings = children.get(node.parent_id) ?? [];
      siblings.push(node.node_id);
      children.set(node.parent_id, siblings);
    }
  }
  // Packed leaves keep their sibling order and are read column by column.
  const clusters = new Map<string, string[]>();
  if (horizontal) {
    for (const [parent, ids] of children) {
      const leaves = ids.filter((id) => !children.has(id));
      const wireless = leaves.filter((id) => ["wifi", "mesh"].includes(byId.get(id)?.link ?? ""));
      if (grouping?.packed.has(parent)) {
        if (leaves.length) clusters.set(parent, leaves);
      } else if (leaves.length >= diagramLeafClusterMinimum) clusters.set(parent, leaves);
      else if (wireless.length >= diagramClusterMinimum) clusters.set(parent, wireless);
    }
  }

  const order: string[] = [];
  const positions = new Map<string, DiagramPosition>();
  let cursor = 0;
  let maxDepth = 0;
  for (const root of roots) {
    // A block entry is popped after the branches of its parent, which places the
    // packed leaves below every sibling subtree.
    const pending: { id: string; depth: number; block?: true }[] = [{ id: root, depth: 0 }];
    while (pending.length) {
      const { id, depth, block } = pending.pop()!;
      if (block) {
        const leaves = clusters.get(id)!;
        const columns = grouping?.packed.has(id) ? Math.min(3, leaves.length) : Math.min(4, Math.max(2, Math.ceil(leaves.length / 8)));
        const rows = Math.ceil(leaves.length / columns);
        leaves.forEach((leaf, index) => {
          const depthOffset = Math.floor(index / rows);
          // The first chip sits where a regular node of this slot would, so the block
          // never starts above the drawing.
          positions.set(leaf, { x: (cursor + 0.5) * column + (index % rows) * diagramChipPitch, y: 20 + (depth + 1 + depthOffset) * row });
        });
        cursor += Math.ceil(((rows - 1) * diagramChipPitch + column) / column);
        maxDepth = Math.max(maxDepth, depth + columns);
        continue;
      }
      order.push(id);
      maxDepth = Math.max(maxDepth, depth);
      const packed = new Set(clusters.get(id));
      const descendants = (children.get(id) ?? []).filter((child) => !packed.has(child));
      const slot = grouping?.slots.get(id) ?? 1;
      positions.set(id, { x: children.has(id) ? 0 : ((cursor += slot) - slot / 2) * column, y: 20 + depth * row });
      if (packed.size) pending.push({ id, depth, block: true });
      for (let index = descendants.length - 1; index >= 0; index--) {
        pending.push({ id: descendants[index], depth: depth + 1 });
      }
    }
  }
  for (const id of order.reverse()) {
    const descendants = children.get(id);
    if (descendants) {
      const packed = new Set(clusters.get(id));
      const anchors = descendants.filter((child) => !packed.has(child));
      if (packed.size) anchors.push(clusters.get(id)![0]);
      const first = positions.get(anchors[0])!;
      const last = positions.get(anchors[anchors.length - 1])!;
      positions.get(id)!.x = (first.x + last.x) / 2;
    }
  }
  if (horizontal) {
    for (const point of positions.values()) {
      [point.x, point.y] = [point.y + 43, point.x - column / 2 + 14];
    }
    // A first leaf smaller than a regular slot would start above the drawing: the whole
    // drawing moves down so that it starts where a regular first leaf does.
    const rise = Math.max(0, 14 - Math.min(14, ...[...positions.values()].map(point => point.y)));
    if (rise) for (const point of positions.values()) point.y += rise;
    return { positions, width: 126 + maxDepth * row, height: cursor * column + rise, clusters, row };
  }
  return { positions, width: cursor * column, height: 108 + maxDepth * row, clusters, row };
}

/**
 * The steps, along and across, that spread a left-to-right drawing over a stage with room to
 * spare, and the scale it is then drawn at: the devices keep their proportions, grow by a quarter
 * at most, and stand up to one and a half times as far apart. A drawing without room to spare
 * keeps its own steps and its natural size.
 */
function diagramSpread(size: {width: number; height: number}, stage: {width: number; height: number}, row = 145, column = 100) {
  // What the last devices, wider than a step, and the names under them take beyond the layout.
  const beyond = 76, room = {width: stage.width - beyond, height: stage.height - 12};
  const scale = Math.min(1.25, room.width / size.width, room.height / size.height);
  if (!(scale > 1)) return {row, column, scale: 1};
  // The first device and the last one keep their margins: only the steps between them grow.
  const ends = 126, along = (room.width / scale - ends) / Math.max(1, size.width - ends), across = room.height / scale / size.height;
  return {row: row * Math.min(1.5, Math.max(1, along)), column: column * Math.min(1.5, Math.max(1, across)), scale};
}

function observerPath(nodes: DiagramNode[], observer: string, target: string): Set<string> | null {
  const parents = new Map(nodes.map((node) => [node.node_id, node.parent_id]));
  const ancestors = (id: string) => {
    const chain = new Map<string, number>();
    let cursor: string | null | undefined = id;
    while (cursor != null && parents.has(cursor) && !chain.has(cursor)) {
      chain.set(cursor, chain.size);
      cursor = parents.get(cursor);
    }
    return chain;
  };
  const origin = ancestors(observer);
  const destination = [...ancestors(target).keys()];
  const meeting = destination.findIndex((id) => origin.has(id));
  if (meeting < 0) return null;
  const common = destination[meeting];
  return new Set([...Array.from(origin.keys()).slice(0, origin.get(common)), ...destination.slice(0, meeting)]);
}

function diagramBranches(nodes: DiagramNode[], collapsed: ReadonlySet<string>) {
  const children = new Map<string, string[]>();
  const ids = new Set(nodes.map(node => node.node_id));
  const roots: string[] = [];
  for (const node of nodes) {
    if (!node.parent_id || !ids.has(node.parent_id)) roots.push(node.node_id);
    else {
      const siblings = children.get(node.parent_id) ?? [];
      siblings.push(node.node_id);
      children.set(node.parent_id, siblings);
    }
  }
  const descendants = new Map<string, number>();
  const visible = new Set<string>();
  const order = roots.map(id => ({id, hidden: false}));
  for (const {id, hidden} of order) {
    if (!hidden) visible.add(id);
    for (const child of children.get(id) ?? []) order.push({id: child, hidden: hidden || collapsed.has(id)});
  }
  for (const {id} of order.reverse()) {
    descendants.set(id, (children.get(id) ?? []).reduce((n, child) => n + 1 + descendants.get(child)!, 0));
  }
  return {visible, descendants};
}

const diagramInfrastructure = new Set(["internet", "gateway", "router", "switch", "access_point"]);

interface DiagramGroup {
  /** The identifier of the handle drawn for the group. */
  id: string;
  parent: string;
  /** How its members are linked: all on Wi-Fi, all on a cable, or neither told for all. */
  medium: "wifi" | "wired" | "mixed";
  members: string[];
}

// The end devices of each parent, by the kind of their link: the clients on Wi-Fi, and the
// others. Two devices or more make a group; a single one stays a device of its own.
function diagramEndGroups(nodes: (DiagramNode & {node_type?: string})[]): DiagramGroup[] {
  const ids = new Set(nodes.map(node => node.node_id));
  const parents = new Set(nodes.map(node => node.parent_id));
  const byParent = new Map<string, {wifi: string[]; other: string[]; wired: boolean}>();
  for (const node of nodes) {
    const parent = node.parent_id;
    if (!parent || !ids.has(parent) || parents.has(node.node_id) || diagramInfrastructure.has(node.node_type ?? "")) continue;
    const entry = byParent.get(parent) ?? {wifi: [], other: [], wired: true};
    if (node.link === "wifi" || node.link === "mesh") entry.wifi.push(node.node_id);
    else {
      entry.other.push(node.node_id);
      entry.wired &&= node.link === "wired";
    }
    byParent.set(parent, entry);
  }
  const groups: DiagramGroup[] = [];
  for (const [parent, entry] of byParent) {
    if (entry.wifi.length > 1) groups.push({id: `group:${parent}:wifi`, parent, medium: "wifi", members: entry.wifi});
    if (entry.other.length > 1) groups.push({id: `group:${parent}:other`, parent, medium: entry.wired ? "wired" : "mixed", members: entry.other});
  }
  return groups;
}

// The drawn tree with its groups: each group has a handle where its first member stood;
// a folded group hides its members, an unfolded one carries them, packed, under its handle.
function diagramWithGroups<T extends DiagramNode>(nodes: T[], groups: DiagramGroup[], unfolded: (group: DiagramGroup) => boolean,
                                                   handle: (group: DiagramGroup, members: T[]) => T, order: (members: T[]) => T[]) {
  const groupOf = new Map<string, DiagramGroup>();
  for (const group of groups) for (const member of group.members) groupOf.set(member, group);
  const members = new Map<string, T[]>();
  for (const node of nodes) {
    const group = groupOf.get(node.node_id);
    if (group) members.set(group.id, [...members.get(group.id) ?? [], node]);
  }
  const drawn: T[] = [], carried: T[] = [];
  const slots = new Map<string, number>(), packed = new Set<string>(), handled = new Set<string>();
  for (const node of nodes) {
    const group = groupOf.get(node.node_id);
    if (!group) { drawn.push(node); continue; }
    if (handled.has(group.id)) continue;
    handled.add(group.id);
    const own = members.get(group.id)!;
    drawn.push(handle(group, own));
    if (unfolded(group)) {
      packed.add(group.id);
      carried.push(...order(own).map(member => ({...member, parent_id: group.id})));
    }
  }
  const siblings = new Map<string | null, number>();
  for (const node of drawn) siblings.set(node.parent_id, (siblings.get(node.parent_id) ?? 0) + 1);
  for (const group of groups) {
    if (handled.has(group.id) && !packed.has(group.id))
      slots.set(group.id, (siblings.get(group.parent) ?? 0) > 1 ? diagramGroupSlot : diagramLoneGroupSlot);
  }
  return {nodes: [...drawn, ...carried], slots, packed};
}

function mobileDiagramBranches(nodes: (DiagramNode & {node_type?: string})[], expanded: ReadonlySet<string>) {
  const ids = new Set(nodes.map(node => node.node_id));
  const parents = new Set(nodes.map(node => node.parent_id));
  const visible = new Set<string>();
  const descendants = new Map<string, number>();
  for (const node of nodes) {
    const parent = node.parent_id;
    if (parent && ids.has(parent) && !parents.has(node.node_id) && !diagramInfrastructure.has(node.node_type ?? "")) {
      descendants.set(parent, (descendants.get(parent) ?? 0) + 1);
      if (!expanded.has(parent)) continue;
    }
    visible.add(node.node_id);
  }
  return {visible, descendants};
}

// Lay out an expanded narrow tree in reading order, keeping room for names at every depth.
function layoutMobileRows(nodes: DiagramNode[], width: number) {
  const ids = new Set(nodes.map(node => node.node_id));
  const children = new Map<string | null, string[]>();
  for (const node of nodes) {
    const parent = node.parent_id && ids.has(node.parent_id) ? node.parent_id : null;
    const siblings = children.get(parent) ?? [];
    siblings.push(node.node_id);
    children.set(parent, siblings);
  }
  const pending = (children.get(null) ?? []).map(id => ({id, depth:0})).reverse();
  const positions = new Map<string, DiagramPosition>();
  while (pending.length) {
    const {id, depth} = pending.pop()!;
    positions.set(id, {x:6 + Math.min(depth * 12, width * .18), y:4 + positions.size * 58});
    const branch = children.get(id) ?? [];
    for (let i = branch.length - 1; i >= 0; i--) pending.push({id:branch[i], depth:depth + 1});
  }
  return {positions, width, height:8 + positions.size * 58, clusters: new Map<string, string[]>(), row: 0};
}
