// Overview of the panel › To watch: what waits for somebody, under what does not answer. The
// problems of Administration › To do take a line each, and so do the devices to sort, those seen
// last first. Nothing is decided nor counted here: the lines are made of the findings and of the
// list of devices of Administration, and each opens the very window that opens there, over the
// overview. What stands in two places is therefore the same thing seen twice.

/** One line of what waits: a problem to settle, or a device to sort. */
interface WaitingLine {
  /** What tells the line from the others, from one drawing to the next. */
  key: string;
  icon: string;
  /** A problem is told in the tone of its card; a device to sort is for information. */
  tone: ShellTone;
  title: string;
  text: string;
  /** How many devices the line stands for: the made-up addresses of one phone hold in one line. */
  devices: number;
  open(): void;
}

/** What waits: the problems to settle, then the devices to sort. */
interface WaitingLines {
  todo: WaitingLine[];
  sorting: WaitingLine[];
}

interface WaitingWorkHost {
  snapshot(): Snapshot | undefined;
  messages(): TopologyMessages;
  hass(): TopologyHass | undefined;
  language(): string;
  timeZone(): string | undefined;
  workshop(): AdminWorkshop;
  devices(): NetworkInventory;
  /** Draws the overview again. */
  draw(): void;
}

/** The icon of a problem, by its tone. */
const waitingIcons: Partial<Record<ShellTone, string>> = {critical: "mdi:alert-circle-outline", warning: "mdi:alert-outline"};

/**
 * The problems another group of To watch already tells, which the overview does not repeat under
 * To do: the equipment that has not answered for days heads that list, and each source or agent
 * that fails is a line of its own. A router that names no access point for its clients, an agent
 * that is there and lacks something, or a listener that looks for its radio, fails nothing: only
 * To do says it.
 */
function toldElsewhere(m: TopologyMessages, snapshot: Snapshot, failing: string[]): Set<TodoKey> {
  const told = new Set<TodoKey>(["stale"]), agents = snapshot.agents ?? [];
  if (failing.some(key => !isAgentSource(key)) && !snapshot.access_point_detail_missing?.length) told.add("sources");
  const untold = agents.some(agent => agent.online && agentTrouble(m, agent)) || !failing.includes("wifi_listener")
    && (snapshot.listener_attention ?? []).some(item => agents.find(agent => !!item.id && agent.listener === item.id)?.online !== false);
  if (failing.some(isAgentSource) && !untold) told.add("agents");
  return told;
}

/** The problems the overview gives a line to, the most serious first, in the order of their cards. */
function waitingFindings(findings: TodoFinding[], told: Set<TodoKey>): TodoFinding[] {
  const rank = (finding: TodoFinding) => ["critical", "warning"].indexOf(finding.tone) + 1 || 3;
  return findings.filter(finding => !told.has(finding.key)).sort((x, y) => rank(x) - rank(y));
}

/** The line of devices to sort: what is asked of it, when it was last seen and its address. */
function sortingLineText(m: TopologyMessages, language: string, {entries, seenAt}: SortingLine, timeZone: string | undefined): string {
  const [{shown, question, fresh}] = entries, words = m.waiting_lines;
  return [entries.length > 1 ? fillText(m.panel_tasks.private_addresses, {count: entries.length.toLocaleString(language)})
    : fresh ? words.new_device : question ?? "",
  seenAt ? fillText(words.seen, {when: formatTopologyNearMoment(language, seenAt * 1000, m.addresses.moment_at, timeZone)}) : "",
  entries.length > 1 ? "" : inventoryAddress(shown)].filter(Boolean).join(" · ");
}

class WaitingWork {
  // The overview is in view: the inventory is read again from time to time, whether or not the network changes.
  private timer?: number;
  // What the overview last drew, so that it is drawn again only when it would say something else.
  private drawn = "";

  constructor(private readonly host: WaitingWorkHost) {}

  /** What waits as the network and the inventory stand, for the overview that draws it. */
  lines(): WaitingLines {
    const lines = this.read();
    this.drawn = JSON.stringify(lines);
    return lines;
  }

  /** The overview comes into view, or the network changed under it: what waits is read again, and the open window of a problem follows. */
  follow() {
    const snapshot = this.host.snapshot();
    if (!snapshot) return;
    const devices = this.host.devices();
    devices.localize(this.host.messages());
    devices.follow(snapshot.configuration_revision, this.timer === undefined);
    this.host.workshop().drawFinding(snapshot);
    this.update();
  }

  /** The inventory was read again, and once more when the configuration changed while it was. */
  refresh() {
    if (this.timer === undefined) return;
    this.host.devices().follow(this.host.snapshot()?.configuration_revision);
    this.update();
  }

  /** Waits for the inventory to be old, the whole time while a reading is on its way, and draws what says something else. */
  private update() {
    window.clearTimeout(this.timer);
    this.timer = window.setTimeout(() => this.follow(), this.host.devices().dueIn || inventoryAge);
    if (JSON.stringify(this.read()) !== this.drawn) this.host.draw();
  }

  /** The overview is no longer in view. */
  stop() {
    window.clearTimeout(this.timer);
    this.timer = undefined;
  }

  private read(): WaitingLines {
    const snapshot = this.host.snapshot();
    if (!snapshot) return {todo: [], sorting: []};
    const m = this.host.messages(), language = this.host.language(), workshop = this.host.workshop(), devices = this.host.devices();
    const failing = failingSources(sourceGroups(m, this.host.hass(), snapshot)).map(({item}) => item.key);
    return {
      todo: waitingFindings(workshop.findings(snapshot), toldElsewhere(m, snapshot, failing)).map(({key, about, tone, title, text}) => ({
        key: key + ":" + (about ?? ""), icon: waitingIcons[tone] ?? "mdi:clipboard-text-outline", tone, title, text, devices: 0,
        open: () => workshop.settleFinding(key, about)})),
      sorting: devices.toSort().map(line => {
        const [entry] = line.entries;
        return {key: inventoryLineKey(entry), icon: entry.fresh ? "mdi:devices" : "mdi:help-network-outline", tone: "info" as const,
          title: listedName(entry.shown.name), text: sortingLineText(m, language, line, this.host.timeZone()), devices: line.entries.length,
          open: () => devices.openSorting(entry)};
      }),
    };
  }
}
