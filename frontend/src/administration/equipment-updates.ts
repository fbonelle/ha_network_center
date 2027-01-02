// The updates of the equipment, in Administration → Equipment, as Home Assistant's own update
// entities tell them (`equipment_updates`). Nothing is installed from here, and what Home
// Assistant does not say is told as not known, with the version when there is one.

interface EquipmentUpdate {
  entity_id: string;
  state: "available" | "installing" | "current" | "skipped" | "unknown";
  title?: string;
  installed?: string;
  latest?: string;
  auto?: boolean;
}
interface EquipmentVersions {
  node_id: string;
  updates: EquipmentUpdate[];
  version?: string;
}
interface UpdateGroups {
  /** What is to install, or being installed: one line per update. */
  ready: {node: TopologyNode; update: EquipmentUpdate; several: boolean}[];
  /** The equipment whose updates are all installed, with the version somebody skipped. */
  current: {node: TopologyNode; skipped?: string}[];
  /** The equipment Home Assistant says nothing about, those with a known version first. */
  unknown: {node: TopologyNode; version?: string}[];
}

/** Sorts the equipment by what is known of its updates. */
function updateGroups(answers: EquipmentVersions[], nodes: TopologyNode[], language: string): UpdateGroups {
  const known = new Map(answers.map(answer => [answer.node_id, answer]));
  const groups: UpdateGroups = {ready: [], current: [], unknown: []};
  for (const node of [...nodes].sort((left, right) => left.name.localeCompare(right.name, language, {numeric: true}))) {
    const {updates = [], version} = known.get(node.node_id) ?? {};
    const ready = updates.filter(update => update.state === "available" || update.state === "installing");
    const told = updates.filter(update => update.state === "current" || update.state === "skipped");
    if (ready.length) groups.ready.push(...ready.map(update => ({node, update, several: updates.length > 1})));
    else if (told.length) groups.current.push({node, skipped: told.find(update => update.state === "skipped")?.latest});
    else groups.unknown.push({node, version: version ?? updates.find(update => update.installed)?.installed});
  }
  groups.unknown.sort((left, right) => Number(!left.version) - Number(!right.version));
  return groups;
}

/** What Home Assistant shows of an update entity: a download that goes on changes nothing here. */
function updateSignature(states: TopologyHass["states"], ids: string[]): string {
  return JSON.stringify(ids.map(id => {
    const held = states?.[id], values = held?.attributes ?? {}, running = values.in_progress;
    return [held?.state, values.installed_version, values.latest_version, values.skipped_version, running != null && running !== false];
  }));
}

// An answer is asked again after this time, so that an update found since is not missed.
const UPDATES_KEPT_MS = 60_000;
// The names of a group shown before the reader asks for all of them.
const UPDATE_NAMES = 12;

interface EquipmentUpdatesHost {
  hass(): TopologyHass | undefined;
  snapshot(): Snapshot | undefined;
  messages(): TopologyMessages;
  language(): string;
  plural(forms: PluralForms, count: number): string;
  openNode(nodeId: string): void;
}

class EquipmentUpdates {
  private answer?: EquipmentVersions[];
  private failed = false;
  private asked = {key: "", at: 0};
  private seen = "";
  private expanded = false;

  constructor(private readonly host: EquipmentUpdatesHost, private readonly changed: () => void) {}

  /** How many updates wait to be installed on these equipment, once they were read. */
  waiting(named: ReadonlySet<string>) {
    return this.answer?.filter(item => named.has(item.node_id)).flatMap(item => item.updates).filter(update => update.state === "available").length ?? 0;
  }

  private followed() { return this.answer?.flatMap(item => item.updates.map(update => update.entity_id)) ?? []; }

  /** Asks for the updates when the equipment changed or the last answer is no longer recent; it stays in view meanwhile. */
  read() {
    const hass = this.host.hass(), nodes = this.host.snapshot()?.nodes;
    if (!hass || !nodes) return;
    const key = JSON.stringify(nodes.map(node => [node.node_id, node.mac_addresses]));
    if (this.asked.key === key && Date.now() - this.asked.at < UPDATES_KEPT_MS) return;
    const asked = this.asked = {key, at: Date.now()};
    hass.callWS<{equipment: EquipmentVersions[]}>({type: "ha_network_center/equipment_updates"}).then(({equipment}) => {
      if (this.asked !== asked) return;
      const same = !this.failed && JSON.stringify(this.answer) === JSON.stringify(equipment);
      this.answer = equipment;
      this.failed = false;
      this.seen = updateSignature(this.host.hass()?.states, this.followed());
      if (!same) this.changed();
    }).catch((error: unknown) => {
      console.debug("[ha_network_center] Equipment updates unavailable: code=%s", requestErrorCode(error));
      if (this.asked !== asked) return;
      this.answer = undefined;
      this.failed = true;
      this.changed();
    });
  }

  /** A followed entity says something else, such as an installation that ended: the updates are asked again, once for what it says. */
  follow() {
    const says = updateSignature(this.host.hass()?.states, this.followed());
    if (!this.answer || this.seen === says) return;
    this.seen = says;
    this.asked = {key: "", at: 0};
    this.read();
  }

  /** A device of a group: its name opens its record, with what is known beside it. */
  private chip(node: TopologyNode, detail?: string) {
    const line = document.createElement("li"), open = document.createElement("button");
    open.type = "button";
    open.className = "update-device";
    open.dataset.kept = "device-" + node.node_id;
    const name = document.createElement("span");
    writeName(name, node.name);
    open.append(name);
    if (detail) {
      const small = document.createElement("small");
      small.textContent = detail;
      open.append(small);
    }
    open.onclick = () => this.host.openNode(node.node_id);
    line.append(open);
    return line;
  }

  private group(tone: "warning" | "good" | "neutral", title: string, ...content: (HTMLElement | undefined)[]) {
    const box = document.createElement("div"), heading = document.createElement("h4");
    box.className = "update-group";
    box.dataset.tone = tone;
    heading.textContent = title;
    box.append(heading, ...content.filter((part): part is HTMLElement => !!part));
    return box;
  }

  private line(text: string) {
    const line = document.createElement("p");
    line.textContent = text;
    return line;
  }

  /** One line per update to install, with its versions and the way to it in Home Assistant. */
  private table(ready: UpdateGroups["ready"]) {
    const m = this.host.messages(), words = m.updates, language = this.host.language();
    const table = document.createElement("div");
    table.className = "update-table";
    table.setAttribute("role", "table");
    table.setAttribute("aria-label", words.title);
    const row = (role: string, ...cells: (string | HTMLElement)[]) => {
      const line = document.createElement("div");
      line.setAttribute("role", "row");
      line.className = role === "cell" ? "update-row" : "update-row update-head";
      for (const content of cells) {
        const cell = document.createElement("div");
        cell.setAttribute("role", role);
        cell.append(content);
        line.append(cell);
      }
      return line;
    };
    table.append(row("columnheader", m.inventory_list.device, words.installed, words.latest, ""));
    for (const {node, update, several} of ready) {
      const device = document.createElement("span"), name = document.createElement("button");
      device.className = "update-name";
      name.type = "button";
      name.className = "nc-link";
      name.dataset.kept = "name-" + update.entity_id;
      writeName(name, node.name);
      name.onclick = () => this.host.openNode(node.node_id);
      device.append(name);
      // Several updates on one equipment are told apart by what Home Assistant calls them.
      const more = [several ? update.title : undefined, update.auto ? words.auto : undefined].filter(Boolean).join(" · ");
      if (more) {
        const small = document.createElement("small");
        small.textContent = more;
        device.append(small);
      }
      const value = (label: string, version: string | undefined) => {
        const cell = document.createElement("span"), told = document.createElement("small");
        cell.className = "update-version";
        // The head of the table says it where there is room for columns.
        told.textContent = label;
        told.setAttribute("aria-hidden", "true");
        cell.append(told, version ?? "—");
        return cell;
      };
      const open = document.createElement("button");
      open.type = "button";
      open.className = "nc-button";
      open.dataset.kind = "quiet";
      open.dataset.kept = "open-" + update.entity_id;
      open.textContent = words.open;
      open.setAttribute("aria-label", formatTopologyMessage(words.open_name, language, {name: node.name}));
      open.onclick = () => open.dispatchEvent(new CustomEvent("hass-more-info", {detail: {entityId: update.entity_id}, bubbles: true, composed: true}));
      const action = document.createElement("span");
      action.className = "update-action";
      if (update.state === "installing") {
        const running = document.createElement("span");
        running.className = "nc-chip";
        running.textContent = words.installing;
        action.append(running);
      }
      action.append(open);
      table.append(row("cell", device, value(words.installed, update.installed), value(words.latest, update.latest), action));
    }
    return table;
  }

  /** The whole view for the equipment the search names: what is to install, what is up to date, and what Home Assistant does not say. */
  draw(named: ReadonlySet<string>): HTMLElement {
    const m = this.host.messages(), words = m.updates, language = this.host.language();
    const nodes = (this.host.snapshot()?.nodes ?? []).filter(node => named.has(node.node_id));
    const page = document.createElement("div"), head = document.createElement("div"), title = document.createElement("h3");
    page.className = "nc-workshop-box equipment-updates";
    head.className = "update-header";
    title.textContent = words.title;
    head.append(title);
    page.append(head);
    if (this.failed) {
      const failed = this.line(words.failed);
      failed.setAttribute("role", "status");
      page.append(failed);
      return page;
    }
    if (!this.answer) {
      page.setAttribute("aria-busy", "true");
      page.append(this.line(m.loading));
      return page;
    }
    const groups = updateGroups(this.answer, nodes, language);
    const number = (count: number) => count.toLocaleString(language);
    const followed = nodes.length - groups.unknown.length;
    head.append(this.line(formatTopologyMessage(pluralText(pluralForms(words, "followed"), language, followed), language, {count: followed, total: nodes.length})));
    if (groups.ready.length) {
      const waiting = groups.ready.filter(({update}) => update.state === "available").length;
      page.append(this.group("warning", waiting ? this.host.plural(pluralForms(words, "available"), waiting) : words.installing,
        this.table(groups.ready), this.line(words.hint)));
    } else if (followed) page.append(this.group("good", words.nothing));
    const list = (...items: HTMLElement[]) => {
      const names = document.createElement("ul");
      names.className = "update-devices";
      names.append(...items);
      return names;
    };
    if (groups.current.length) {
      page.append(this.group("good", words.current + " · " + number(groups.current.length), list(...groups.current.map(({node, skipped}) =>
        this.chip(node, skipped && formatTopologyMessage(words.skipped, language, {version: skipped}))))));
    }
    if (groups.unknown.length) {
      // One hidden device takes the place of the command that would show it.
      const all = this.expanded || groups.unknown.length <= UPDATE_NAMES + 1;
      const shown = all ? groups.unknown : groups.unknown.slice(0, UPDATE_NAMES);
      const names = list(...shown.map(({node, version}) => this.chip(node, version)));
      if (!all) {
        const line = document.createElement("li"), more = document.createElement("button");
        more.type = "button";
        more.className = "update-device";
        more.dataset.updateMore = "";
        more.textContent = "+ " + number(groups.unknown.length - UPDATE_NAMES);
        more.setAttribute("aria-label", m.journal.show_all + " (" + number(groups.unknown.length) + ")");
        more.onclick = () => {
          this.expanded = true;
          this.changed();
          // The command that is gone leaves the focus to the first device it brought into view.
          this.focusDevice?.(UPDATE_NAMES);
        };
        line.append(more);
        names.append(line);
      }
      names.dataset.group = "unknown";
      page.append(this.group("neutral", words.unknown + " · " + number(groups.unknown.length), this.line(words.unknown_text), names));
    }
    return page;
  }

  /** Set by the section that holds the view: gives the focus to a device of the last group. */
  focusDevice?: (index: number) => void;
}
