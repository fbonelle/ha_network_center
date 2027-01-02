// The backbone of the network as a table: gateways, routers, switches, access points and any
// equipment others hang from, indented under its parent, each with its MAC address, its IP
// address, its uplink and what it carries. The search covers every equipment, end devices
// included, by name, MAC or IP address. An equipment that answers without a known address
// says so on its row; one declared without an address (an unmanaged switch) is not asked for one.
// Selecting a row hands the equipment to the host, which shows its record beside the table.

interface InfrastructureHandlers {
  // Opens an equipment's record beside the table.
  inspect(id: string): void;
  // Link label of an equipment's uplink (medium and speed).
  link(node: TopologyNode): string;
  // The equipment whose record the host shows, marked in the table.
  selected?: string;
  // The address plans and what the reader may do with them; absent where the plan is not offered.
  plans?: AddressPlan[] | null;
  planHandlers?: AddressPlanHandlers;
  // What stops with each equipment, read when it is asked for, and the record opened on it; offered beside the plan.
  weakPoints?(): ImpactReading<WeakPoints>;
  inspectImpact?(id: string): void;
}

class NetworkInfrastructure {
  private query = "";
  private onlyMissing = false;
  // The Infrastructure tab shows the backbone, the address plan or the weak points; the choice stays while the panel is open.
  private mode: "backbone" | "plan" | "weak" = "backbone";
  private readonly search = document.createElement("input");

  constructor() {
    this.search.type = "search";
    this.search.className = "overview-search infrastructure-search";
  }

  draw(host: HTMLElement, nodes: TopologyNode[], locale: ReturnType<typeof topologyLocale>, handlers: InfrastructureHandlers) {
    // Read the focus before the field moves into the new page: moving it drops the focus.
    const typing = (host.getRootNode() as ShadowRoot).activeElement === this.search;
    const m = locale.messages, a = m.addresses;
    const count = (forms: PluralForms, value: number) =>
      formatTopologyMessage(pluralText(forms, locale.language, value), locale.language, {count: value});
    const children = topologyChildren(nodes);
    const order = topologyOrder(children, locale.language, "name");
    const names = new Map(nodes.map(node => [node.node_id, node.name]));

    const top = host.querySelector(".infrastructure-rows")?.scrollTop ?? 0;
    const page = document.createElement("section");
    page.className = "overview-block infrastructure";
    const head = document.createElement("div");
    head.className = "overview-head";
    const title = document.createElement("h3");
    title.textContent = m.infrastructure;
    this.search.placeholder = a.search_placeholder;
    this.search.setAttribute("aria-label", a.search);
    head.append(title);
    if (handlers.plans !== undefined && handlers.planHandlers) {
      const modes = document.createElement("div");
      modes.className = "view-switch plan-switch";
      modes.setAttribute("role", "group");
      modes.setAttribute("aria-label", m.plan.mode_label);
      for (const [mode, label] of [["backbone", m.plan.mode_backbone], ["plan", m.plan.mode_plan], ["weak", m.impact.mode]] as const) {
        const choice = document.createElement("button");
        choice.type = "button";
        choice.dataset.planMode = mode;
        choice.textContent = label;
        choice.setAttribute("aria-pressed", String(this.mode === mode));
        choice.onclick = () => {
          if (this.mode === mode) return;
          this.mode = mode;
          console.debug("[ha_network_center] Infrastructure view changed: mode=%s", mode);
          this.draw(host, nodes, locale, handlers);
          host.querySelector<HTMLElement>('[data-plan-mode="' + mode + '"]')?.focus();
        };
        modes.append(choice);
      }
      head.append(modes);
    } else this.mode = "backbone";
    if (this.mode === "plan") {
      page.append(head);
      page.classList.add("address-plan");
      drawAddressPlans(page, handlers.plans!, nodes, locale, {...handlers.planHandlers!, selected: handlers.selected});
      host.replaceChildren(page);
      fitColumn(host);
      return;
    }
    if (this.mode === "weak" && handlers.weakPoints) {
      page.append(head);
      page.classList.add("weak-points");
      drawWeakPoints(page, handlers.weakPoints(), nodes, locale, {inspect: id => handlers.inspectImpact?.(id), selected: handlers.selected});
      replaceInPlace(host, page, ".infrastructure-rows", top);
      return;
    }
    head.append(this.search);
    page.append(head);

    // Offered only while an equipment of the backbone lacks an address.
    const lacking = nodes.filter(node => node.address_missing?.length && isInfrastructure(node, children)).length;
    if (!lacking) this.onlyMissing = false;
    const chips = document.createElement("div");
    chips.className = "filter-chip-group infrastructure-chips";
    chips.setAttribute("role", "group");
    chips.setAttribute("aria-label", a.filter);
    chips.hidden = !lacking;
    for (const [missing, label] of [[false, a.all], [true, a.missing + " (" + lacking.toLocaleString(locale.language) + ")"]] as const) {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "filter-chip";
      chip.textContent = label;
      chip.setAttribute("aria-pressed", String(this.onlyMissing === missing));
      chip.onclick = () => {
        this.onlyMissing = missing;
        this.draw(host, nodes, locale, handlers);
      };
      chips.append(chip);
    }
    page.append(chips);

    // A typed MAC address matches whatever separates its pairs.
    const digits = (text: string) => text.replace(/[^0-9a-f]/gi, "").toLowerCase();
    const matches = (node: TopologyNode) => {
      if (!this.query) return true;
      if (searchable([node.name, node.ip ?? "", macText(node)].join(" ")).includes(this.query)) return true;
      const typed = digits(this.query);
      return typed.length >= 4 && /^[0-9a-f:.\s-]+$/i.test(this.query)
        && (node.mac_addresses ?? []).some(mac => digits(mac).includes(typed));
    };

    const buildTable = () => {
      const table = document.createElement("table");
      table.className = "infrastructure-table";
      const header = table.createTHead().insertRow();
      for (const label of [a.equipment, a.mac, a.ip, a.uplink, a.carries]) {
        const cell = document.createElement("th");
        cell.scope = "col";
        cell.textContent = label;
        header.append(cell);
      }
      const body = table.createTBody();
      // A search looks in the whole network: what it finds out of the backbone comes after, under its own line.
      const elsewhere: TopologyNode[] = [], add = (node: TopologyNode, depth: number) => body.append(this.row(node, depth, children, names, locale, handlers, count));
      const walk = (parent: string | null, depth: number, seen: Set<string>) => {
        for (const node of [...children.get(parent) ?? []].sort(order)) {
          if (seen.has(node.node_id)) continue;
          seen.add(node.node_id);
          const backbone = isInfrastructure(node, children);
          if (matches(node) && (backbone || this.query) && (!this.onlyMissing || node.address_missing?.length)) {
            if (backbone) add(node, this.query || this.onlyMissing ? 0 : depth);
            else elsewhere.push(node);
          }
          walk(node.node_id, depth + 1, seen);
        }
      };
      walk(null, 0, new Set());
      if (elsewhere.length) {
        const line = body.insertRow(), cell = document.createElement("th");
        line.className = "infrastructure-elsewhere";
        cell.colSpan = 5;
        cell.scope = "rowgroup";
        cell.textContent = fillText(m.panel_tasks.elsewhere, {count: elsewhere.length.toLocaleString(locale.language)});
        line.append(cell);
        for (const node of elsewhere) add(node, 0);
      }
      if (!body.rows.length) {
        const cell = body.insertRow().insertCell();
        cell.colSpan = 5;
        cell.className = "overview-empty";
        cell.textContent = m.no_devices_to_display;
      }
      const scroller = document.createElement("div");
      scroller.className = "infrastructure-rows";
      scroller.append(table);
      return scroller;
    };
    let rows = buildTable();
    // Typing only rebuilds the table: the field stays in place and keeps the focus,
    // so the following keys never reach Home Assistant's keyboard shortcuts.
    this.search.oninput = () => {
      this.query = searchable(this.search.value.trim());
      const fresh = buildTable();
      rows.replaceWith(fresh);
      rows = fresh;
    };
    page.append(rows);
    replaceInPlace(host, page, ".infrastructure-rows", top);
    if (typing) this.search.focus({preventScroll: true});
  }

  private row(node: TopologyNode, depth: number, children: Map<string | null, TopologyNode[]>, names: Map<string, string>,
              locale: ReturnType<typeof topologyLocale>, handlers: InfrastructureHandlers,
              count: (forms: PluralForms, value: number) => string) {
    const m = locale.messages, a = m.addresses;
    const statuses: Record<string, string> = m.statuses;
    const row = document.createElement("tr");
    row.dataset.liveNode = node.node_id;
    row.dataset.health = node.effective_status;
    row.dataset.kind = node.node_type ?? "device";
    if (node.node_id === handlers.selected) row.setAttribute("aria-current", "true");
    const missing = new Set(node.address_missing ?? []);
    const mac = macText(node), status = statuses[node.effective_status] ?? m.unknown;

    // The name opens the record: it is the row's one control, so the keyboard reaches each row once.
    const first = document.createElement("div");
    first.className = "infrastructure-first";
    first.style.setProperty("--depth", String(depth));
    row.insertCell().append(first);
    const open = document.createElement("button");
    open.type = "button";
    open.className = "infrastructure-name";
    const icon = document.createElement("span");
    icon.className = "explorer-icon";
    icon.append(equipmentIcon(node.node_type ?? "device", node.icon));
    const text = document.createElement("span");
    text.className = "explorer-text";
    const name = document.createElement("span");
    name.className = "explorer-name";
    writeName(name, node.name);
    // On a narrow view the address columns fold under the name.
    const folded = document.createElement("span");
    folded.className = "overview-meta infrastructure-folded";
    folded.textContent = [mac || (missing.has("mac") ? a.missing_mac : ""), node.ip ?? (missing.has("ip") ? a.missing_ip : node.ip_off_link ? a.ip_off_link : "")]
      .filter(Boolean).join(" · ") || (node.unmanaged ? a.no_address : "");
    text.append(name, folded);
    open.append(icon, text);
    open.onclick = () => handlers.inspect(node.node_id);
    first.append(open);
    // Online is the norm: only other states get a visible word.
    if (node.effective_status !== "online") first.append(statusPill(node.effective_status, status));

    const address = (value: string | null | undefined, lacks: boolean) => {
      const cell = row.insertCell();
      cell.className = "infrastructure-address";
      if (value) cell.textContent = value;
      else if (lacks) {
        cell.dataset.missing = "";
        cell.textContent = a.unknown;
      } else cell.textContent = "—";
      return cell;
    };
    if (node.unmanaged && !mac && !node.ip) {
      // No address is expected: the MAC column says so, and nothing is flagged.
      const cell = address(a.no_address, false);
      cell.title = a.none_expected;
      address(null, false);
    } else {
      address(mac, missing.has("mac"));
      const cell = address(node.ip ?? (node.ip_off_link ? a.ip_off_link : null), missing.has("ip"));
      const router = node.ip ? undefined : names.get(node.ip_off_link ?? "");
      if (router) cell.title = formatTopologyMessage(a.ip_off_link_note, locale.language, {name: router});
    }

    const uplink = row.insertCell();
    uplink.className = "infrastructure-uplink";
    writeParts(uplink, [node.parent_id ? names.get(node.parent_id) : "", handlers.link(node)].filter(Boolean).join(" · ") || "—");

    const attached = children.get(node.node_id) ?? [];
    // A router's Wi-Fi clients whose access point is unknown are counted apart: they are
    // on its network, not necessarily on its own radio.
    const wireless = attached.filter(child => child.link === "wifi" && child.mapAssociation !== "network").length;
    const unknownAp = attached.filter(child => child.link === "wifi" && child.mapAssociation === "network").length;
    const network = attached.filter(child => child.link !== "wifi" && isInfrastructure(child, children)).length;
    const wired = attached.filter(child => child.link !== "wifi" && !isInfrastructure(child, children)).length;
    const carries = row.insertCell();
    carries.className = "infrastructure-carries";
    // A radio equipment first says its newest Wi-Fi standard and its bands.
    writeParts(carries, [radioSummary(m, locale.language, node), network ? count(pluralForms(m.addresses, "equipment"), network) : "",
      wireless ? count(pluralForms(m.home, "wifi_clients"), wireless) : "",
      unknownAp ? count(pluralForms(m.home, "unknown_ap_clients"), unknownAp) : "",
      wired ? count(pluralForms(m.home, "wired_clients"), wired) : ""]
      .filter(Boolean).join(" · ") || a.nothing_below);

    open.setAttribute("aria-label", [node.name, status, missingAddressLabel(m, node)].filter(Boolean).join(" · "));
    // A click anywhere on the row opens the record too.
    row.onclick = event => { if (!(event.target as Element).closest("button")) handlers.inspect(node.node_id); };
    return row;
  }
}
