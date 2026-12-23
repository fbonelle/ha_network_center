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

/** Durations offered from an incident or a record; "until 8:00" is the next 8:00. */
function maintenanceChoices(language: string, m: TopologyMessages) {
  const unit = (value: number, kind: "minute" | "hour") =>
    value.toLocaleString(language, {style: "unit", unit: kind, unitDisplay: "short"});
  const next = new Date();
  next.setHours(8, 0, 0, 0);
  if (next.getTime() <= Date.now()) next.setDate(next.getDate() + 1);
  const morning = next.toLocaleTimeString(language, timeOptions({hour: "2-digit", minute: "2-digit"}));
  const tomorrow = next.getDate() !== new Date().getDate();
  return [
    {label: unit(15, "minute"), seconds: 900},
    {label: unit(1, "hour"), seconds: 3600},
    {label: unit(4, "hour"), seconds: 14400},
    {label: (tomorrow ? m.actions.until_tomorrow : m.actions.until_today).replace("{time}", morning),
      seconds: Math.round((next.getTime() - Date.now()) / 1000)},
    {label: m.no_time_limit, seconds: 0},
  ];
}

/** Maintenance for one device or for several selected ones, with a choice of durations. */
function lanTopologyQuickMaintenance(this: LanTopologyView, nodeIds: string | string[]) {
  const hass = this.current;
  const ids = (Array.isArray(nodeIds) ? nodeIds : [nodeIds]).filter(id => this.snapshot?.nodes.some(item => item.node_id === id));
  const node = this.snapshot?.nodes.find(item => item.node_id === ids[0]);
  if (!hass || !node || this.busy) return;
  const nodeId = node.node_id;
  const m = this.messages;
  const a = m.actions;
  const below = new Set(ids.flatMap(id => this.descendants(id)).filter(id => !ids.includes(id))).size;
  const menu = this.maintenanceMenu ??= new DialogShell("maintenance-menu", m.record.close);
  menu.setHeader({
    icon: "mdi:wrench-clock",
    title: ids.length > 1 ? this.plural(a.maintenance_many_one, a.maintenance_many_other, ids.length)
      : a.maintenance_title.replace("{name}", node.name),
    subtitle: below ? this.plural(a.covers_one, a.covers_other, below) : a.covers_none,
  });
  const list = document.createElement("div");
  list.className = "nc-menu-list";
  for (const choice of maintenanceChoices(this.locale.language, m)) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "nc-menu-item";
    button.textContent = choice.label;
    button.onclick = async () => {
      menu.setBusy(true);
      try {
        for (const id of ids) {
          await hass.callWS({type: "ha_network_center/set_maintenance", enabled: true, node_id: id,
            ...(choice.seconds ? {duration_seconds: Math.min(choice.seconds, 604800)} : {})});
        }
        console.info("[ha_network_center] Started maintenance from a quick action: duration=%s, selected=%d, covered=%d",
          choice.seconds || "none", ids.length, below + ids.length);
        menu.dialog.close();
        const until = choice.seconds
          ? new Date(Date.now() + choice.seconds * 1000).toLocaleTimeString(this.locale.language, timeOptions({hour: "2-digit", minute: "2-digit"}))
          : "";
        const subject = ids.length > 1 ? this.plural(a.devices_one, a.devices_other, ids.length) : node.name;
        this.showToast((until ? a.maintenance_until : a.maintenance_open).replace("{name}", subject).replace("{time}", until), {
          label: m.record.undo, onClick: () => void (async () => {
            for (const id of ids) await hass.callWS({type: "ha_network_center/set_maintenance", enabled: false, node_id: id});
          })().catch(() => this.showToast(m.setting_save_failed)),
        });
      } catch (error) {
        console.warn("[ha_network_center] Quick maintenance request failed: code=%s", requestErrorCode(error));
        menu.showBanner("critical", m.record.failed_title, m.record.failed_text);
      } finally { menu.setBusy(false); }
    };
    list.append(button);
  }
  const more = document.createElement("button");
  more.type = "button";
  more.className = "nc-button";
  more.dataset.kind = "quiet";
  more.textContent = a.maintenance_more;
  more.onclick = () => { menu.dialog.close(); this.openAdministration(nodeId); };
  menu.clearBanner();
  menu.body.replaceChildren(list, ...(this.view === "administration" ? [] : [more]));
  menu.setActions([{label: m.placement.close, kind: "secondary", onClick: () => menu.dialog.close()}]);
  menu.show(this.shadowRoot!);
}

async function lanTopologyQuickSwitchedOff(this: LanTopologyView, nodeId: string) {
  const node = this.snapshot?.nodes.find(item => item.node_id === nodeId);
  await this.setSwitchedOff(nodeId, true);
  if (!node || this.switchedOffError) return;
  const m = this.messages;
  this.showToast(m.actions.switched_off_done.replace("{name}", node.name), {
    label: m.record.undo, onClick: () => void this.setSwitchedOff(nodeId, false),
  });
}
