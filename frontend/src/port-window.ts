/**
 * The ports of a switch, and the declared capacity of the path to an equipment.
 *
 * An unmanaged switch says nothing about its ports. The window declares how many it has,
 * their speed, how many are faster, and, when the administrator wants to, which port each
 * plugged equipment and the uplink use. The record of the switch then shows its ports: the
 * ones in use are deduced from the equipment declared under it.
 *
 * Nothing is written before Save: one command replaces the declaration, and is refused when
 * it changed since the window was opened.
 */
interface SwitchPortsPayload { count: number; speed_mbps?: number; fast?: {count: number; speed_mbps: number}; uplink_port?: number }
interface PortForm { count: string; speed: string; fastCount: string; fastSpeed: string; uplink: string; assigned: Map<string, string> }

const maxSwitchPorts = 256;
const maxPortSpeed = 10000000;

/** Whether a link takes a port: every link that is not a radio link. */
function takesPort(node: TopologyNode): boolean {
  return node.link !== "wifi" && node.link !== "mesh";
}

/** The equipment declared under a switch that take one of its ports, by name. */
function switchPlugged(snapshot: Snapshot, switchId: string, language: string): TopologyNode[] {
  return snapshot.nodes.filter(node => node.parent_id === switchId && takesPort(node))
    .sort((a, b) => a.name.localeCompare(b.name, language) || a.node_id.localeCompare(b.node_id));
}

/** What the switch declares now, as the command compares it: its ports and every port number given on it. */
function switchPortsDeclared(snapshot: Snapshot, node: TopologyNode): {ports: SwitchPortsPayload | null; assignments: Record<string, number>} {
  const declared = node.ports;
  const assignments: Record<string, number> = {};
  for (const child of snapshot.nodes) if (child.parent_id === node.node_id && child.parent_port != null) assignments[child.node_id] = child.parent_port;
  return {ports: declared ? {count: declared.count, ...(declared.speed_mbps ? {speed_mbps: declared.speed_mbps} : {}),
    ...(declared.fast ? {fast: {...declared.fast}} : {}), ...(declared.uplink_port ? {uplink_port: declared.uplink_port} : {})} : null, assignments};
}

const wholeNumber = (text: string, low: number, high: number) => /^\d+$/.test(text.trim()) && Number(text) >= low && Number(text) <= high;

/** What keeps the form from being saved: the first problem found, as a message key with the port it names, or nothing. */
function portProblem(form: PortForm): {key: "err_count" | "err_speed" | "err_fast" | "err_fast_count" | "err_port" | "err_shared"; number?: number} | null {
  if (!wholeNumber(form.count, 1, maxSwitchPorts)) return {key: "err_count"};
  const count = Number(form.count);
  for (const speed of [form.speed, form.fastSpeed]) if (speed.trim() && !wholeNumber(speed, 1, maxPortSpeed)) return {key: "err_speed"};
  if (!!form.fastCount.trim() !== !!form.fastSpeed.trim()) return {key: "err_fast"};
  if (form.fastCount.trim()) {
    if (!wholeNumber(form.fastCount, 1, maxSwitchPorts)) return {key: "err_fast"};
    if (Number(form.fastCount) > count) return {key: "err_fast_count"};
    if (form.speed.trim() && Number(form.fastSpeed) <= Number(form.speed)) return {key: "err_fast"};
  }
  const seen = new Set<number>();
  for (const text of [form.uplink, ...form.assigned.values()]) {
    if (!text) continue;
    const port = Number(text);
    if (port > count) return {key: "err_port", number: port};
    if (seen.has(port)) return {key: "err_shared", number: port};
    seen.add(port);
  }
  return null;
}

function showPortWindow(root: ShadowRoot, hass: TopologyHass, snapshot: Snapshot, locale: ReturnType<typeof topologyLocale>,
                        nodeId: string, saved?: (text: string) => void) {
  const node = snapshot.nodes.find(item => item.node_id === nodeId);
  if (!node) return;
  const m = locale.messages, words = m.ports, language = locale.language;
  const format = (text: string, values: Record<string, string | number>) => formatTopologyMessage(text, language, values);
  const previous = switchPortsDeclared(snapshot, node);
  const plugged = switchPlugged(snapshot, nodeId, language);
  const parent = node.parent_id && takesPort(node) ? snapshot.nodes.find(item => item.node_id === node.parent_id) : undefined;
  const form: PortForm = {
    count: previous.ports?.count.toString() ?? "", speed: previous.ports?.speed_mbps?.toString() ?? "",
    fastCount: previous.ports?.fast?.count.toString() ?? "", fastSpeed: previous.ports?.fast?.speed_mbps.toString() ?? "",
    uplink: parent ? previous.ports?.uplink_port?.toString() ?? "" : "",
    assigned: new Map(plugged.map(child => [child.node_id, child.parent_port?.toString() ?? ""])),
  };
  const payload = () => {
    const ports: SwitchPortsPayload = {count: Number(form.count), ...(form.speed.trim() ? {speed_mbps: Number(form.speed)} : {}),
      ...(form.fastCount.trim() ? {fast: {count: Number(form.fastCount), speed_mbps: Number(form.fastSpeed)}} : {}),
      ...(form.uplink ? {uplink_port: Number(form.uplink)} : {})};
    const assignments: Record<string, number | null> = {};
    for (const [key, text] of form.assigned) assignments[key] = text ? Number(text) : null;
    return {ports, assignments};
  };
  const state = () => JSON.stringify([form.count, form.speed, form.fastCount, form.fastSpeed, form.uplink, [...form.assigned]]);
  const initial = state();
  const shell = new DialogShell("nc-port-window", m.record.close);
  shell.setHeader({icon: "mdi:ethernet", title: words.window_title, eyebrow: node.name});
  let warned = false;
  shell.beforeClose = () => {
    if (state() === initial || warned) return true;
    warned = true;
    shell.showBanner("warning", m.record.unsaved_title, m.record.unsaved_text);
    return false;
  };

  const field = (label: string, key: "count" | "speed" | "fastCount" | "fastSpeed", optional: boolean) => {
    const line = document.createElement("label");
    line.className = "nc-port-field";
    const caption = document.createElement("span");
    caption.textContent = label;
    const input = document.createElement("input");
    input.type = "text";
    input.inputMode = "numeric";
    input.value = form[key];
    if (optional) input.placeholder = words.not_specified;
    input.oninput = () => {
      form[key] = input.value;
      // The choice of ports follows the count; the fields keep the focus.
      if (key === "count") renderPorts();
      footer();
    };
    line.append(caption, input);
    return line;
  };
  const portSelect = (label: string, value: string, onChange: (value: string) => void) => {
    const line = document.createElement("label");
    line.className = "nc-port-assignment";
    const caption = document.createElement("span");
    caption.textContent = label;
    const control = document.createElement("select");
    const count = wholeNumber(form.count, 1, maxSwitchPorts) ? Number(form.count) : 0;
    control.add(new Option(words.not_specified, "", false, !value));
    for (let port = 1; port <= count; port++) control.add(new Option(format(words.port, {number: port}), String(port), false, String(port) === value));
    // A port the count no longer holds stays shown, so that the footer can name it.
    if (value && Number(value) > count) control.add(new Option(format(words.port, {number: Number(value)}), value, false, true));
    control.onchange = () => { onChange(control.value); footer(); };
    line.append(caption, control);
    return line;
  };
  const assignments = document.createElement("div");
  assignments.className = "nc-port-assignments";
  function renderPorts() {
    const lines = plugged.map(child => portSelect(child.name, form.assigned.get(child.node_id) ?? "", value => form.assigned.set(child.node_id, value)));
    if (parent) lines.unshift(portSelect(format(words.uplink_to, {parent: parent.name}), form.uplink, value => { form.uplink = value; }));
    assignments.replaceChildren(...lines);
  }
  const fields = document.createElement("div");
  fields.className = "nc-port-fields";
  fields.append(field(words.count, "count", false), field(words.speed, "speed", true),
    field(words.fast_count, "fastCount", true), field(words.fast_speed, "fastSpeed", true));
  const hint = document.createElement("p");
  hint.className = "nc-field-help";
  hint.textContent = words.hint;
  const heading = document.createElement("h3");
  heading.className = "nc-port-heading";
  heading.textContent = words.assignments;
  heading.hidden = !plugged.length && !parent;
  shell.body.replaceChildren(fields, hint, heading, assignments);

  function footer() {
    const problem = portProblem(form);
    shell.setActions([
      ...(previous.ports ? [{label: words.withdraw, kind: "quiet" as const, onClick: () => void send(null)}] : []),
      {label: m.placement.close, kind: "secondary", onClick: () => shell.requestClose()},
      {label: words.save, kind: "primary", disabled: state() === initial || !!problem, onClick: () => void send(payload())},
    ], problem ? format(words[problem.key], {number: problem.number ?? 0}) : "");
  }

  async function send(change: ReturnType<typeof payload> | null) {
    shell.setBusy(true);
    shell.clearBanner();
    try {
      await hass.callWS({type: "ha_network_center/set_switch_ports", node_id: nodeId, previous,
        ports: change?.ports ?? null, ...(change ? {assignments: change.assignments} : {})});
      console.info("[ha_network_center] Declared the ports of a switch: declared=%s, ports=%d", !!change, change?.ports.count ?? 0);
      warned = true;
      shell.dialog.close();
      saved?.(change ? words.saved : words.withdrawn);
    } catch (error) {
      const code = requestErrorCode(error);
      console.warn("[ha_network_center] Port declaration refused: code=%s", code);
      shell.showBanner("warning", m.record.conflict_title, code === "settings_changed" ? words.changed : words.refused);
    } finally { shell.setBusy(false); }
  }

  renderPorts();
  footer();
  shell.show(root);
  shell.focusTitle();
}
