/**
 * The Wi-Fi networks of the home and what each is for, said once for all the access points that
 * broadcast it: the **Networks** view of the Wi-Fi tab, and the window that says it.
 *
 * The backend tells the networks (`wifi_networks`): which access points make one, its use, and what
 * is not settled. Uses declared on each access point, the older way, are told as they stand; the
 * window brings them together, filled in where they agree and left to the reader where they differ.
 * Saving only changes what Network Center says: nothing is sent to an access point.
 */

const wifiUses: readonly WifiUse[] = ["main", "secondary", "iot", "guest", "custom"];
const wifiGoals: readonly WifiGoal[] = ["stability", "mobility", "throughput", "compatibility"];

/** What a network is for, in the reader's words: the word of the administrator for a custom use; empty while nobody says it. */
function networkUseText(m: TopologyMessages, network: Pick<WifiNetworkUse, "purpose" | "label">): string {
  return network.purpose === "custom" && network.label ? network.label : network.purpose ? m.radios.purposes[network.purpose] : "";
}

/** The network a name of an access point is, or nothing for a name the backend does not know yet. */
function networkOn(networks: readonly WifiNetworkUse[] | undefined, nodeId: string, ssid: string): WifiNetworkUse | undefined {
  return networks?.find(item => item.ssid === ssid && item.access_points.some(point => point.node_id === nodeId));
}

/** Whether the uses of a network still stand on the radios of its access points. */
const unsettled = (network: WifiNetworkUse) => ["agreed", "partial", "conflict", "differs"].includes(network.state);

/** The networks that wait for a choice only the reader can make. */
function networksToSettle(networks: readonly WifiNetworkUse[] | undefined): number {
  return (networks ?? []).filter(network => network.state === "conflict" || network.state === "differs").length;
}

/** The networks in the order they are read: the main one first, then by use, then by name; within the order the routers stand in. */
function orderedNetworks(networks: readonly WifiNetworkUse[], language: string): WifiNetworkUse[] {
  const compare = new Intl.Collator(language, {numeric: true, sensitivity: "base"}).compare;
  const rank = (network: WifiNetworkUse) => network.purpose ? wifiUses.indexOf(network.purpose) : wifiUses.length;
  return [...networks].sort((a, b) => rank(a) - rank(b) || compare(a.ssid, b.ssid) || a.ssid.localeCompare(b.ssid));
}

interface NetworksWindowHost {
  root: ShadowRoot;
  hass: TopologyHass;
  locale: ReturnType<typeof topologyLocale>;
  snapshot(): Snapshot | undefined;
  showToast(text: string, follow?: {label: string; onClick: () => void}): void;
  /** The networks as they are once an answer is saved, or taken back. */
  saved?(networks: readonly WifiNetworkUse[]): void;
}

/** What each access point says of a network, the older way: "Hall: Main · Upstairs: Connected devices". */
function networkSaid(m: TopologyMessages, language: string, network: WifiNetworkUse, name: (id: string) => string): string {
  return network.access_points.filter(point => point.said?.length)
    .map(point => formatTopologyMessage(m.wifi_networks.says, language, {name: name(point.node_id), use: listText(language, wifiUses.filter(use => (point.said as readonly WifiUse[]).includes(use)).map(use => m.radios.purposes[use]))})).join(" · ");
}

/** The access points that broadcast a network, each with its bands. */
function networkPoints(language: string, network: WifiNetworkUse, name: (id: string) => string): string {
  const number = new Intl.NumberFormat(language);
  return listText(language, network.access_points.map(point => name(point.node_id)
    + (point.bands.length ? " (" + point.bands.map(band => number.format(band)).join(" / ") + " GHz)" : "")));
}

/** The networks, router by router, each with its use, its access points, what is not settled and the way to say it. */
function drawWifiNetworks(snapshot: Snapshot, locale: ReturnType<typeof topologyLocale>, edit: (networks: WifiNetworkUse[]) => void): HTMLElement {
  const m = locale.messages, w = m.wifi_networks, language = locale.language, networks = snapshot.wifi_networks ?? [];
  const names = new Map(snapshot.nodes.map(node => [node.node_id, node.name])), name = (id: string) => names.get(id) ?? "";
  const format = (text: string, values: Record<string, string | number>) => formatTopologyMessage(text, language, values);
  const plural = (forms: PluralForms, count: number) => format(pluralText(forms, language, count), {count: count.toLocaleString(language)});
  const page = document.createElement("div"), paragraph = (text: string, className: string) => {
    const line = document.createElement("p");
    line.className = className;
    line.textContent = text;
    return line;
  };
  page.className = "wifi-networks";
  const waiting = networks.filter(unsettled);
  if (waiting.length) {
    const strip = document.createElement("div"), gather = document.createElement("button");
    strip.className = "wifi-networks-gather";
    gather.type = "button";
    gather.className = "secondary-action";
    gather.dataset.kept = "networks:gather";
    gather.textContent = w.gather;
    gather.onclick = () => edit(waiting);
    strip.append(paragraph(plural(pluralForms(w, "waiting"), waiting.length), ""), gather);
    page.append(strip);
  }
  // A network of an access point alone is told beside those of its router.
  const head = (network: WifiNetworkUse) => network.own ? snapshot.nodes.find(node => node.node_id === network.router_id)?.parent_id ?? network.router_id : network.router_id;
  const routers = [...new Set(networks.filter(network => !network.own).map(network => network.router_id))];
  const groups = new Map<string, WifiNetworkUse[]>();
  for (const network of networks) {
    const key = network.own && !routers.includes(head(network)) ? routers[0] ?? network.router_id : head(network);
    groups.set(key, [...groups.get(key) ?? [], network]);
  }
  for (const [router, found] of groups) {
    if (groups.size > 1) {
      const title = document.createElement("h3");
      title.className = "wifi-station-heading";
      title.textContent = format(m.home.network_tile, {router: name(router)});
      page.append(title);
    }
    const list = document.createElement("ul");
    list.className = "wifi-networks-list";
    for (const network of orderedNetworks(found, language)) {
      const line = document.createElement("li"), title = document.createElement("strong"), use = document.createElement("span"), edits = document.createElement("button");
      line.dataset.state = network.state;
      writeName(title, network.ssid);
      title.className = "wifi-network-name";
      use.className = "wifi-network-use";
      use.textContent = [networkUseText(m, network) || m.radios.unspecified, network.goal ? w.goals[network.goal] : ""].filter(Boolean).join(" · ");
      use.toggleAttribute("data-empty", !network.purpose);
      const points = paragraph(network.own ? format(w.own, {name: name(network.router_id)})
        : network.access_points.length ? networkPoints(language, network, name) : w.nobody, "wifi-network-points");
      edits.type = "button";
      edits.className = "nc-link";
      edits.dataset.kept = "network:" + network.router_id + "|" + network.ssid;
      edits.textContent = w.edit;
      edits.setAttribute("aria-label", w.edit + " " + network.ssid);
      edits.onclick = () => edit([network]);
      line.append(title, use, points, edits);
      const said = network.state === "conflict" ? format(w.conflict, {said: networkSaid(m, language, network, name)})
        : network.state === "differs" ? format(w.differs, {said: networkSaid(m, language, network, name)}) : "";
      if (said) line.append(paragraph(said, "wifi-network-said"));
      list.append(line);
    }
    page.append(list);
  }
  const hidden = snapshot.nodes.flatMap(node => node.wifi_radios ?? []).flatMap(radio => radio.networks).filter(network => network.bssid && !network.ssid).length;
  if (!networks.length) page.append(paragraph(w.none, "wifi-networks-note"));
  if (hidden) page.append(paragraph(plural(pluralForms(w, "hidden"), hidden), "wifi-networks-note"));
  if (networks.length) page.append(paragraph(w.only_advice, "wifi-networks-note"));
  return page;
}

/** What the reader answers about one network; `use` is undefined while a conflict waits for a choice. */
interface NetworkUseAnswer {
  use?: WifiUse | "";
  label: string;
  goal: WifiGoal | "";
  apart: Set<string>;
  join: boolean;
}

/**
 * The window that says what one or several networks are for. Each has its card: who broadcasts it,
 * what its access points say when they differ, its use, a goal, and the access points where the name
 * is another network. Everything is saved by one command, which an undo takes back from the toast.
 */
function showNetworksWindow(host: NetworksWindowHost, asked: readonly WifiNetworkUse[]) {
  const {hass, locale} = host, m = locale.messages, w = m.wifi_networks, language = locale.language, snapshot = host.snapshot();
  if (!snapshot || !asked.length) return;
  const networks = orderedNetworks(asked, language), names = new Map(snapshot.nodes.map(node => [node.node_id, node.name])), name = (id: string) => names.get(id) ?? "";
  const format = (text: string, values: Record<string, string | number>) => formatTopologyMessage(text, language, values);
  const plural = (forms: PluralForms, count: number) => format(pluralText(forms, language, count), {count: count.toLocaleString(language)});
  const several = new Set((snapshot.wifi_networks ?? []).filter(network => !network.own).map(network => network.router_id)).size > 1;
  const answers = new Map(networks.map((network): [WifiNetworkUse, NetworkUseAnswer] => [network, {
    use: network.state === "conflict" ? undefined : network.purpose ?? "", label: network.label ?? "", goal: network.goal ?? "", apart: new Set(), join: false}]));
  const opened = new Map(networks.map(network => [network, told(answers.get(network)!)]));
  // What the reader unfolds stays so through every drawing; a disagreement opens on its access points.
  const unfolded = new Set(networks.filter(network => network.state === "conflict"));
  const declaration = new DeclarationWindow("nc-networks-window", networks.length === 1
    ? {icon: "mdi:wifi", title: w.title_one, eyebrow: networks[0].ssid} : {icon: "mdi:wifi", title: w.title_many}, m,
    () => JSON.stringify([...answers.values()].map(told)));
  const shell = declaration.shell;

  /** An answer as text: what tells whether the reader changed it. */
  function told(answer: NetworkUseAnswer) {
    return JSON.stringify([answer.use ?? null, answer.use === "custom" ? answer.label.trim() : "", answer.goal, [...answer.apart].sort(), answer.join]);
  }

  /** What is sent: a network whose use still stands on the radios as soon as it has an answer, any other one once it changed. */
  const sent = () => networks.filter(network => answers.get(network)!.use !== undefined
    && (unsettled(network) && networks.length > 1 || network.state === "differs" || told(answers.get(network)!) !== opened.get(network)));

  function choice<Value extends string>(label: string, options: [Value, string][], value: Value | undefined, change: (value: Value) => void) {
    const line = document.createElement("label"), caption = document.createElement("span"), control = document.createElement("select");
    line.className = "nc-radio-field";
    caption.textContent = label;
    if (value === undefined) {
      // Nothing is chosen in the place of the reader.
      const empty = new Option(w.choose, "?", true, true);
      empty.disabled = true;
      control.add(empty);
    }
    for (const [key, text] of options) control.add(new Option(text, key, false, key === value));
    control.onchange = () => { change(control.value as Value); render(); };
    line.append(caption, control);
    return line;
  }

  function tick(text: string, on: boolean, change: (on: boolean) => void) {
    const line = document.createElement("label"), box = document.createElement("input"), caption = document.createElement("span");
    line.className = "nc-network-tick";
    box.type = "checkbox";
    box.checked = on;
    caption.textContent = text;
    box.onchange = () => { change(box.checked); footer(); };
    line.append(box, caption);
    return line;
  }

  const help = (text: string, className = "nc-field-help") => {
    const line = document.createElement("p");
    line.className = className;
    line.textContent = text;
    return line;
  };

  function card(network: WifiNetworkUse) {
    const answer = answers.get(network)!, box = document.createElement("section"), title = document.createElement("h3");
    box.className = "nc-network-card";
    box.dataset.state = network.state;
    title.className = "nc-section-title";
    writeName(title, network.ssid + (several && !network.own ? " · " + name(network.router_id) : ""));
    if (networks.length > 1) box.append(title);
    box.append(help(network.own ? format(w.own, {name: name(network.router_id)})
      : network.access_points.length ? format(w.broadcast_by, {names: networkPoints(language, network, name)}) : w.nobody));
    if (network.state === "conflict" || network.state === "differs")
      box.append(help(format(network.state === "conflict" ? w.conflict : w.differs, {said: networkSaid(m, language, network, name)}), "nc-network-said"));
    else if (network.state === "partial") box.append(help(format(w.partial, {names: listText(language, network.access_points.filter(point => point.silent).map(point => name(point.node_id)))})));
    if (!network.access_points.length) return box;
    const fields = document.createElement("div");
    fields.className = "nc-network-fields";
    fields.append(choice<WifiUse | "">(m.radios.purpose, [["", m.radios.unspecified], ...wifiUses.map((use): [WifiUse, string] => [use, m.radios.purposes[use]])], answer.use, value => { answer.use = value; }));
    if (answer.use === "custom") {
      const line = document.createElement("label"), caption = document.createElement("span"), input = document.createElement("input");
      line.className = "nc-radio-field";
      caption.textContent = w.label;
      input.type = "text";
      input.maxLength = 40;
      input.value = answer.label;
      input.placeholder = w.label_example;
      input.oninput = () => { answer.label = input.value; footer(); };
      line.append(caption, input);
      fields.append(line);
    }
    fields.append(choice<WifiGoal | "">(w.goal, [["", w.no_goal], ...wifiGoals.map((goal): [WifiGoal, string] => [goal, w.goals[goal]])], answer.goal, value => { answer.goal = value; }));
    box.append(fields);
    if (answer.goal) box.append(help(w.goal_hints[answer.goal]));
    if (network.own) {
      box.append(tick(w.join, answer.join, on => { answer.join = on; }));
    } else if (network.access_points.length > 1) {
      const fold = document.createElement("details"), label = document.createElement("summary");
      fold.className = "nc-network-apart";
      fold.open = unfolded.has(network);
      fold.ontoggle = () => { if (fold.open) unfolded.add(network); else unfolded.delete(network); };
      label.textContent = w.apart;
      // The access point that holds the networks of its router cannot be set apart from itself.
      fold.append(label, help(format(w.apart_hint, {network: network.ssid})), ...network.access_points.filter(point => point.node_id !== network.router_id)
        .map(point => tick(name(point.node_id), answer.apart.has(point.node_id), on => { if (on) answer.apart.add(point.node_id); else answer.apart.delete(point.node_id); })));
      box.append(fold);
    }
    return box;
  }

  function footer() {
    const ready = sent().length, left = networks.filter(network => answers.get(network)!.use === undefined).length;
    const everywhere = networks.find(network => network.access_points.length > 1 && answers.get(network)!.apart.size === network.access_points.length);
    const before: ShellAction[] = networks.length === 1 && !networks[0].access_points.length ? []
      : networks.some(unsettled) ? [{label: m.yaml.export_first, kind: "quiet", onClick: () => void exported()}] : [];
    declaration.footer(networks.length === 1 && !networks[0].access_points.length
      ? [{label: w.forget, kind: "danger", onClick: () => void save([{...named(networks[0]), purpose: null, forget: true}])}]
      : [{label: m.record.save, kind: "primary", disabled: !ready || !!everywhere, onClick: () => void save(sent().map(answered))}],
      everywhere ? format(w.apart_all, {network: everywhere.ssid}) : left ? plural(pluralForms(w, "left"), left) : w.only_advice, before);
  }

  const named = (network: WifiNetworkUse) => ({router_id: network.router_id, ssid: network.ssid, token: network.token});
  const answered = (network: WifiNetworkUse) => {
    const answer = answers.get(network)!, label = answer.use === "custom" ? answer.label.trim() : "";
    return {...named(network), purpose: answer.use || null, label: label || null, goal: answer.goal || null,
      ...(answer.apart.size ? {apart: [...answer.apart]} : {}), ...(answer.join ? {join: true} : {})};
  };

  /** The tree as it is, kept in a file before the uses leave the radios. */
  async function exported() {
    try {
      const result = await hass.callWS<{yaml: string}>({type: "ha_network_center/export_topology", backup: false});
      downloadFile(result.yaml, "application/yaml", "network-center.yaml");
      console.debug("[ha_network_center] Started YAML download before the Wi-Fi networks are settled");
    } catch (error) {
      console.warn("[ha_network_center] YAML export failed: code=%s", requestErrorCode(error));
      shell.showBanner("warning", m.export_failed, "");
    }
  }

  async function save(answersSent: object[]) {
    let result: {undo: string; networks: WifiNetworkUse[]} | undefined;
    await declaration.send({callWS: async (message: object) => { result = await hass.callWS(message); return result; }} as TopologyHass,
      {type: "ha_network_center/set_wifi_networks", networks: answersSent}, "Wi-Fi networks",
      code => code === "settings_changed" || code === "not_found" ? w.changed : w.failed, () => {
        console.info("[ha_network_center] Settled Wi-Fi networks: networks=%d", answersSent.length);
        const {undo, networks: now} = result!;
        host.saved?.(now);
        host.showToast(plural(pluralForms(w, "saved"), answersSent.length), {label: m.record.undo, onClick: () => void (async () => {
          try {
            await hass.callWS({type: "ha_network_center/undo_wifi_networks", token: undo});
            host.saved?.(snapshot!.wifi_networks ?? []);
            console.info("[ha_network_center] Took back the answer about Wi-Fi networks");
          } catch (error) {
            console.warn("[ha_network_center] Answer about Wi-Fi networks not undone: code=%s", requestErrorCode(error));
            host.showToast(w.undo_failed);
          }
        })()});
      });
  }

  function render() {
    replaceShown(shell.body, [...networks.length > 1 ? [help(w.gather_hint)] : [], ...networks.map(card)]);
    footer();
  }

  render();
  declaration.open(host.root);
}
