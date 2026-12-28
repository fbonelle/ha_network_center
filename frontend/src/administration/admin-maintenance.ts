// Administration › Devices: what is paused on purpose, as a state of the list. An equipment under a
// maintenance of its own, or declared switched off, says so in its tracking with its end; the
// selection extends a maintenance, ends it or withdraws a switch-off; the maintenance of the
// whole network stands under the list.

interface AdminWorkshop {
  pauseLine: typeof adminWorkshopPauseLine;
  pauseCommands: typeof adminWorkshopPauseCommands;
  changePause: typeof adminWorkshopChangePause;
  networkPause: typeof adminWorkshopNetworkPause;
}

AdminWorkshop.prototype.pauseLine = adminWorkshopPauseLine;
AdminWorkshop.prototype.pauseCommands = adminWorkshopPauseCommands;
AdminWorkshop.prototype.changePause = adminWorkshopChangePause;
AdminWorkshop.prototype.networkPause = adminWorkshopNetworkPause;

/** What pauses an equipment on purpose: a maintenance of its own, not one it inherits, or its declared switch-off. */
function equipmentPause(node: TopologyNode): "maintenance" | "off" | undefined {
  return node.maintenance && !node.maintenance_inherited ? "maintenance" : node.switched_off ? "off" : undefined;
}

/** How long a maintenance still lasts and when it ends, or that nothing ends it. */
function maintenanceEnd(workshop: AdminWorkshop, until: number | null | undefined) {
  const w = workshop.host.messages().workshop, language = workshop.host.language();
  if (!until) return w.open_ended;
  const minutes = Math.max(1, Math.round((until - Date.now() / 1000) / 60));
  return fillText(w.until, {
    time: new Intl.DateTimeFormat(language, timeOptions({hour: "2-digit", minute: "2-digit", timeZone: workshop.host.timeZone()})).format(new Date(until * 1000)),
    // To the hour from two hours on: the list is drawn again only when what it says changes.
    left: durationText(language, (minutes >= 120 ? Math.round(minutes / 60) * 60 : minutes) * 60, {least: "minute"}),
  });
}

/** Until when an equipment is paused and how many equipment its maintenance covers below it, or since when it is switched off. */
function adminWorkshopPauseLine(this: AdminWorkshop, node: TopologyNode, nodes: TopologyNode[]) {
  const w = this.host.messages().workshop;
  if (equipmentPause(node) === "off") {
    const date = node.switched_off_since ? new Intl.DateTimeFormat(this.host.language(), {day: "numeric", month: "short", timeZone: this.host.timeZone()})
      .format(new Date(node.switched_off_since * 1000)) : "";
    return fillText(w.off_since, {date});
  }
  const covered = this.blockedParents(nodes, new Set([node.node_id])).size - 1;
  return [maintenanceEnd(this, node.maintenance_until), covered ? this.host.plural(pluralForms(w, "behind"), covered) : ""].filter(Boolean).join(" · ");
}

/** What the paused equipment of a selection offer: one hour more, the end now, a switch-off withdrawn. */
function adminWorkshopPauseCommands(this: AdminWorkshop, nodes: TopologyNode[]): SelectionCommand[] {
  const w = this.host.messages().workshop;
  const held = nodes.filter(node => equipmentPause(node) === "maintenance"), timed = held.filter(node => node.maintenance_until);
  const off = nodes.filter(node => node.switched_off);
  return [
    ...(timed.length ? [{label: w.extend, run: () => void this.changePause("extend", timed)}] : []),
    ...(held.length ? [{label: w.end, run: () => void this.changePause("end", held)}] : []),
    ...(off.length ? [{label: w.withdraw, run: () => void (async () => {
      for (const node of off) if (!await this.host.setSwitchedOff(node.node_id, false)) return;
      this.host.showToast(w.withdrawn);
    })()}] : []),
  ];
}

/** One hour more, or the end now, of the maintenance of these equipment, or of the whole network when none is named. */
async function adminWorkshopChangePause(this: AdminWorkshop, change: "extend" | "end", nodes?: TopologyNode[]) {
  const hass = this.host.hass(), snapshot = this.host.snapshot(), m = this.host.messages();
  if (!hass || !snapshot) return;
  const now = Date.now() / 1000;
  const held = nodes ? nodes.map(node => ({id: node.node_id, until: node.maintenance_until})) : [{id: undefined, until: snapshot.global_maintenance_until}];
  try {
    for (const {id, until} of held) {
      await hass.callWS({type: "ha_network_center/set_maintenance", enabled: change === "extend", ...(id ? {node_id: id} : {}),
        ...(change === "extend" ? {duration_seconds: Math.min(604800, Math.round(Math.max(until ?? now, now) + 3600 - now))} : {})});
    }
    console.info("[ha_network_center] Maintenance changed from the list of devices: change=%s, scope=%s, count=%d", change, nodes ? "device" : "network", held.length);
    this.host.showToast(change === "extend" ? m.workshop.extended_hour : m.workshop.ended);
  } catch (error) {
    console.warn("[ha_network_center] Maintenance change failed: code=%s", requestErrorCode(error));
    this.host.showToast(m.maintenance_change_failed);
  }
}

/** The maintenance of the whole network, under the paused equipment: what holds, with its end, or the way to start one. */
function adminWorkshopNetworkPause(this: AdminWorkshop, snapshot: Snapshot) {
  const m = this.host.messages(), w = m.workshop;
  const line = document.createElement("div"), said = document.createElement("p");
  line.className = "nc-network-pause";
  line.append(said);
  if (snapshot.global_maintenance) {
    const name = document.createElement("strong");
    name.textContent = w.whole;
    said.append(name, " ", deviceState("maintenance", m), " " + maintenanceEnd(this, snapshot.global_maintenance_until));
    line.append(...(snapshot.global_maintenance_until ? [actionButton(w.extend, "secondary", () => void this.changePause("extend"))] : []),
      actionButton(w.end, "quiet", () => void this.changePause("end")));
  } else {
    said.textContent = w.network_idle;
    const start = actionButton(w.start_network, "quiet", () => this.host.quickMaintenance());
    start.setAttribute("aria-haspopup", "dialog");
    line.append(start);
  }
  return line;
}
