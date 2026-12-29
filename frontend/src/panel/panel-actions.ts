// Quick actions on one device, offered from an incident and from the device record.
// A reversible action applies at once and offers Undo in a strip at the bottom of the
// view; only what cannot be undone asks for confirmation.

interface LanTopologyView {
  pageToast?: HTMLDivElement;
  toastTimer?: number;
  maintenanceMenu?: DialogShell;
  showToast: typeof lanTopologyShowToast;
  quickMaintenance: typeof lanTopologyQuickMaintenance;
  quickSwitchedOff: typeof lanTopologyQuickSwitchedOff;
  descendants: typeof lanTopologyDescendants;
}
LanTopologyView.prototype.showToast = lanTopologyShowToast;
LanTopologyView.prototype.quickMaintenance = lanTopologyQuickMaintenance;
LanTopologyView.prototype.quickSwitchedOff = lanTopologyQuickSwitchedOff;
LanTopologyView.prototype.descendants = lanTopologyDescendants;

/** The window in front of the page: the open one that holds the focus, else the last one opened over the panel. */
function windowInFront(root: ShadowRoot): HTMLDialogElement | undefined {
  let focused: Element | null = root.activeElement, front: HTMLDialogElement | null = null;
  while (focused) {
    front = focused.closest<HTMLDialogElement>("dialog[open]") ?? front;
    focused = focused.shadowRoot?.activeElement ?? null;
  }
  return front ?? [...root.querySelectorAll<HTMLDialogElement>("dialog[open]:not([inert])")].at(-1);
}

/**
 * Puts the strip where it is seen and read. An open window hides and silences the page behind it:
 * the strip then joins that window, above it and at the top of the screen, clear of the actions of
 * the window, and goes back to the page when the window closes.
 */
function placeToast(toast: HTMLDivElement, root: ShadowRoot) {
  const front = windowInFront(root);
  toast.toggleAttribute("data-over", !!front);
  if (!front) {
    toast.removeAttribute("popover");
    root.append(toast);
    return;
  }
  toast.setAttribute("popover", "manual");
  front.append(toast);
  // A browser without popovers draws the strip inside the window, where it is read all the same.
  toast.showPopover?.();
  front.addEventListener("close", () => { if (toast.parentNode === front) placeToast(toast, root); }, {once: true});
}

/** A strip at the bottom of the view, or over the window in front, read by assistive technology, kept ten seconds. */
function lanTopologyShowToast(this: LanTopologyView, text: string, follow?: {label: string; onClick: () => void}) {
  if (!this.pageToast) {
    this.pageToast = document.createElement("div");
    this.pageToast.className = "nc-toast";
    this.pageToast.setAttribute("role", "status");
  }
  const toast = this.pageToast;
  window.clearTimeout(this.toastTimer);
  const message = document.createElement("span");
  message.textContent = text;
  toast.replaceChildren(message);
  if (follow) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = follow.label;
    button.onclick = () => { toast.hidden = true; follow.onClick(); };
    toast.append(button);
  }
  toast.hidden = false;
  placeToast(toast, this.shadowRoot!);
  this.toastTimer = window.setTimeout(() => { toast.hidden = true; }, 10000);
}

/** The devices placed below one device, which its maintenance also covers. */
function lanTopologyDescendants(this: LanTopologyView, nodeId: string) {
  const nodes = this.snapshot?.nodes ?? [];
  const children = new Map<string, string[]>();
  for (const node of nodes) if (node.parent_id) children.set(node.parent_id, [...children.get(node.parent_id) ?? [], node.node_id]);
  const found: string[] = [];
  const stack = [...children.get(nodeId) ?? []];
  while (stack.length) {
    const id = stack.pop()!;
    if (found.includes(id)) continue;
    found.push(id);
    stack.push(...children.get(id) ?? []);
  }
  return found;
}

/** What a maintenance may last: a number of seconds, 0 for one without an end, or until a moment. */
interface MaintenanceChoice {label: string; seconds: number; until?: number}

/**
 * Durations offered from an incident or a record. "Until 8:00" is the next time the clock shows 8:00
 * in the time zone every moment of the panel is told in.
 */
function maintenanceChoices(language: string, m: TopologyMessages, now = Date.now()): MaintenanceChoice[] {
  const unit = (value: number, kind: "minute" | "hour") => durationText(language, value * (kind === "hour" ? 3600 : 60), {exact: true});
  const today = new Date(now).toLocaleDateString("sv-SE", momentOptions({}));
  const morning = (day: string) => civilMoment(day + " 08:00", topologyTimeZone).getTime();
  const tomorrow = morning(today) <= now, until = morning(tomorrow ? shiftJournalDay(today, 1) : today);
  return [
    {label: unit(15, "minute"), seconds: 900},
    {label: unit(1, "hour"), seconds: 3600},
    {label: unit(4, "hour"), seconds: 14400},
    {label: fillText(tomorrow ? m.actions.until_tomorrow : m.actions.until_today, {time: clockText(language, "08:00")}),
      seconds: Math.round((until - now) / 1000), until},
    {label: m.no_time_limit, seconds: 0},
  ];
}

/** Maintenance for one device or for several selected ones, with a choice of durations. */
function lanTopologyQuickMaintenance(this: LanTopologyView, nodeIds?: string | string[]) {
  const hass = this.current, m = this.messages, a = m.actions;
  // Without equipment named, the whole network is meant.
  const network = nodeIds === undefined;
  const ids = (Array.isArray(nodeIds) ? nodeIds : network ? [] : [nodeIds]).filter(id => this.snapshot?.nodes.some(item => item.node_id === id));
  const node = this.snapshot?.nodes.find(item => item.node_id === ids[0]);
  if (!hass || this.busy || !network && !node) return;
  const below = new Set(ids.flatMap(id => this.descendants(id)).filter(id => !ids.includes(id))).size;
  const menu = this.maintenanceMenu ??= new DialogShell("maintenance-menu", m.record.close);
  menu.setHeader({
    icon: "mdi:wrench-clock",
    title: !node ? m.workshop.start_network : ids.length > 1 ? this.plural(pluralForms(a, "maintenance_many"), ids.length)
      : fillText(a.maintenance_title, {name: node.name}),
    subtitle: network ? m.workshop.whole_hint : below ? this.plural(pluralForms(a, "covers"), below) : a.covers_none,
  });
  // One command for all of them: every one is paused, or none is.
  const ask = (change: Record<string, unknown>) => hass.callWS<{undo: string}>({type: "ha_network_center/set_maintenance", ...change, ...(network ? {} : {node_ids: ids})});
  // Each equipment goes back to what it was, a maintenance it already had included.
  const takeBack = async (token: string) => {
    try {
      await hass.callWS({type: "ha_network_center/undo_maintenance", token});
      console.info("[ha_network_center] Took back a maintenance: scope=%s, selected=%d", network ? "network" : "device", ids.length);
    } catch (error) {
      const code = requestErrorCode(error);
      console.warn("[ha_network_center] Maintenance not taken back: code=%s", code);
      this.showToast(code === "settings_changed" || code === "not_found" ? a.maintenance_not_undone : m.setting_save_failed);
    }
  };
  const list = document.createElement("div");
  list.className = "nc-menu-list";
  for (const choice of maintenanceChoices(this.locale.language, m)) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "nc-menu-item";
    button.textContent = choice.label;
    button.onclick = async () => {
      menu.setBusy(true);
      // The window may have stayed open for a while: what is left until a moment is counted now.
      const seconds = choice.until === undefined ? choice.seconds : Math.max(1, Math.round((choice.until - Date.now()) / 1000));
      try {
        const {undo} = await ask({enabled: true, ...(seconds ? {duration_seconds: seconds} : {})});
        console.info("[ha_network_center] Started maintenance from a quick action: scope=%s, duration=%s, selected=%d, covered=%d",
          network ? "network" : "device", seconds || "none", ids.length, below + ids.length);
        menu.dialog.close();
        const until = seconds
          ? new Date(Date.now() + seconds * 1000).toLocaleTimeString(this.locale.language, momentOptions({hour: "2-digit", minute: "2-digit"}))
          : "";
        const subject = !node ? m.workshop.whole : ids.length > 1 ? this.plural(pluralForms(a, "devices"), ids.length) : node.name;
        this.showToast(fillText(until ? a.maintenance_until : a.maintenance_open, {name: subject, time: until}), {
          label: m.record.undo, onClick: () => void takeBack(undo),
        });
      } catch (error) {
        console.warn("[ha_network_center] Quick maintenance request failed: code=%s", requestErrorCode(error));
        menu.showBanner("critical", m.record.conflict_title, m.maintenance_change_failed);
      } finally { menu.setBusy(false); }
    };
    list.append(button);
  }
  menu.clearBanner();
  menu.body.replaceChildren(list);
  menu.setActions([{label: m.placement.close, kind: "secondary", onClick: () => menu.dialog.close()}]);
  menu.show(this.shadowRoot!);
}

async function lanTopologyQuickSwitchedOff(this: LanTopologyView, nodeId: string) {
  const node = this.snapshot?.nodes.find(item => item.node_id === nodeId);
  await this.setSwitchedOff(nodeId, true);
  if (!node || this.switchedOffError) return;
  const m = this.messages;
  this.showToast(fillText(m.actions.switched_off_done, {name: node.name}), {
    label: m.record.undo, onClick: () => void this.setSwitchedOff(nodeId, false),
  });
}
