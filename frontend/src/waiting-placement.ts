/**
 * Places the clients that answer while no source names their access point, or their switch
 * for a client the router sees on a cable.
 *
 * Each client shows what is known about its connection (radio band, network name, the
 * radios that network sets aside) and offers the radios of its router's tree that may serve
 * it, another radio, or "I don't know, stop asking". Nothing is chosen in advance. Saving
 * places each client under its access point with the token of its own preview, then marks
 * the clients left unknown in one write, so a refusal never applies a choice to another
 * client. A client without a declared link that the router sees on a cable is asked about the
 * router or a switch instead, never about an access point, and is attached with a wired link.
 */
function showWaitingPlacement(root: ShadowRoot, hass: TopologyHass, nodes: TopologyNode[],
                              locale: ReturnType<typeof topologyLocale>, ids: string[]) {
  const m = locale.messages, words = m.waiting_placement;
  const language = locale.language;
  const byId = new Map(nodes.map(node => [node.node_id, node]));
  const clients = ids.map(id => byId.get(id)).filter((node): node is TopologyNode => !!node);
  const radios = nodes.filter(node => ["access_point", "router", "gateway"].includes(node.node_type ?? ""))
    .sort((a, b) => a.name.localeCompare(b.name, language, {numeric: true}));
  // Where a cable can end: the routers, gateways and switches.
  const wiredHosts = nodes.filter(node => ["switch", "router", "gateway"].includes(node.node_type ?? ""))
    .sort((a, b) => a.name.localeCompare(b.name, language, {numeric: true}));
  // The declared tree a host belongs to, to offer first the switches of the client's own router.
  const under = (node: TopologyNode, ancestor: string) => {
    for (let current: TopologyNode | undefined = node, depth = 0; current && depth < 64; depth++) {
      if (current.node_id === ancestor) return true;
      current = current.parent_id ? byId.get(current.parent_id) : undefined;
    }
    return false;
  };
  const wiredClients = new Set(clients.filter(seenWired).map(client => client.node_id));
  const format = (text: string, values: Record<string, string | number>) => formatTopologyMessage(text, language, values);
  const plural = (one: string, other: string, count: number) =>
    format(new Intl.PluralRules(language).select(count) === "one" ? one : other, {count: count.toLocaleString(language)});
  const shell = new DialogShell("waiting-placement", m.record.close);
  // Only cables to place: the dialog is named after that question. A mixed dialog counts
  // apart the clients whose access point is unknown and those seen on a cable.
  const cablesOnly = clients.length > 0 && wiredClients.size === clients.length;
  const wireless = clients.length - wiredClients.size;
  shell.setHeader(cablesOnly ? {icon: "mdi:ethernet-cable", title: words.choose_wired}
    : {icon: "mdi:access-point", title: words.title, subtitle: plural(words.subtitle_one, words.subtitle_other, wireless)
      + (wiredClients.size ? " " + plural(words.subtitle_wired_one, words.subtitle_wired_other, wiredClients.size) : "")});
  // The choice per client: an access point, or "unknown"; absent until the reader picks one.
  const choices = new Map<string, string>();
  // Per client, how to select a given access point from outside its own questions.
  const appliers: ((value: string) => void)[] = [];
  const sections = clients.map(client => clientSection(client));
  shell.body.replaceChildren(...(clients.length - wiredClients.size > 1 ? [sameForAll()] : []), ...sections);

  // Several clients often share one access point: one choice fills every question, each
  // client still showing its answer and staying editable before saving.
  function sameForAll() {
    const box = document.createElement("div");
    box.className = "nc-waiting-all";
    const label = document.createElement("label");
    label.textContent = words.same_for_all;
    const select = document.createElement("select");
    select.className = "nc-waiting-all-select";
    select.add(new Option(m.placement.target, ""));
    // The radios proposed to these clients first, then every other one.
    const proposed = clients.filter(client => !wiredClients.has(client.node_id)).flatMap(client => client.access_point_candidates ?? [])
      .map(id => byId.get(id)).filter((node): node is TopologyNode => !!node)
      .sort((a, b) => a.name.localeCompare(b.name, language, {numeric: true}));
    for (const radio of new Set([...proposed, ...radios])) select.add(new Option(radio.name, radio.node_id));
    select.onchange = () => {
      if (!select.value) return;
      for (const apply of appliers) apply(select.value);
      footer();
      console.debug("[ha_network_center] Applied one access point to every waiting client: clients=%d", appliers.length);
    };
    label.append(select);
    box.append(label);
    return box;
  }

  function clientSection(client: TopologyNode) {
    const section = document.createElement("fieldset");
    section.className = "nc-waiting-client";
    const legend = document.createElement("legend");
    legend.textContent = client.name;
    section.append(legend);
    // What is known: the band and the network name the client reports, then the radios
    // that network name sets aside.
    const known = document.createElement("p");
    known.className = "nc-waiting-known";
    const wired = wiredClients.has(client.node_id);
    const band = client.wifi_band_ghz == null ? "" : client.wifi_band_ghz.toLocaleString(language) + " GHz";
    const facts = wired ? [words.known_wired] : [band ? format(words.known_band, {band}) : words.known_no_band];
    if (!wired && client.observed_ssid) facts.push(format(words.known_ssid, {ssid: client.observed_ssid}));
    const excluded = wired ? [] : (client.access_point_excluded ?? []).map(id => byId.get(id)?.name).filter(Boolean);
    if (excluded.length) facts.push(format(words.excluded, {names: excluded.join(", ")}));
    known.textContent = facts.join(" · ");
    section.append(known);
    // On a cable: the client's router and the switches declared under it; otherwise the
    // radios the backend proposes.
    const router = client.network_router_id ?? "";
    const candidates = (wired ? wiredHosts.filter(host => router && under(host, router))
      : (client.access_point_candidates ?? []).map(id => byId.get(id)).filter((node): node is TopologyNode => !!node))
      .sort((a, b) => a.name.localeCompare(b.name, language, {numeric: true}));
    const hosts = wired ? wiredHosts : radios;
    const group = document.createElement("div");
    group.className = "nc-waiting-choices";
    group.setAttribute("role", "radiogroup");
    group.setAttribute("aria-label", format(wired ? words.wired_group : words.choice_group, {name: client.name}));
    const name = "waiting-" + client.node_id;
    const option = (value: string, title: string, effect = "") => {
      const label = document.createElement("label");
      label.className = "nc-waiting-choice";
      const input = document.createElement("input");
      input.type = "radio";
      input.name = name;
      input.value = value;
      input.onchange = () => { choices.set(client.node_id, value); other.hidden = true; footer(); };
      const text = document.createElement("span");
      text.className = "nc-choice-text";
      const strong = document.createElement("strong");
      strong.textContent = title;
      text.append(strong);
      if (effect) {
        const small = document.createElement("small");
        small.textContent = effect;
        text.append(small);
      }
      label.append(input, text);
      return label;
    };
    // Another radio, for a client whose access point is not among the candidates.
    const other = document.createElement("select");
    other.className = "nc-waiting-other";
    other.setAttribute("aria-label", format(wired ? words.other_wired_label : words.other_label, {name: client.name}));
    other.add(new Option(m.placement.target, ""));
    for (const host of hosts) if (!candidates.includes(host) && host.node_id !== client.node_id) other.add(new Option(host.name, host.node_id));
    // Shown once "Another access point" is chosen.
    other.hidden = true;
    other.onchange = () => {
      if (other.value) choices.set(client.node_id, other.value);
      else choices.delete(client.node_id);
      footer();
    };
    const otherChoice = option("", wired ? words.other_wired : words.other);
    const otherInput = otherChoice.querySelector("input")!;
    otherInput.onchange = () => {
      other.hidden = false;
      if (other.value) choices.set(client.node_id, other.value);
      else choices.delete(client.node_id);
      other.focus();
      footer();
    };
    otherChoice.append(other);
    group.append(...candidates.map(radio => option(radio.node_id, radio.name)));
    if (other.options.length > 1) group.append(otherChoice);
    group.append(option("unknown", words.unknown, words.unknown_effect));
    section.append(group);
    // One access point for every client does not answer where a cable ends.
    if (!wired) appliers.push(value => {
      const direct = group.querySelector<HTMLInputElement>(`input[value="${CSS.escape(value)}"]`);
      if (direct) {
        direct.checked = true;
        other.hidden = true;
      } else if ([...other.options].some(item => item.value === value)) {
        otherInput.checked = true;
        other.hidden = false;
        other.value = value;
      } else return;
      choices.set(client.node_id, value);
    });
    return section;
  }

  function footer() {
    const count = choices.size;
    shell.setActions([
      {label: m.record.close, kind: "secondary", onClick: () => shell.requestClose()},
      {label: count ? plural(words.save_one, words.save_other, count) : words.save, kind: "primary",
        disabled: !count, onClick: () => void save()},
    ]);
  }

  async function save() {
    shell.setBusy(true);
    shell.clearBanner();
    let placed = 0, failed = 0;
    const unknown: string[] = [];
    for (const [node, target] of choices) {
      if (target === "unknown") {
        unknown.push(node);
        continue;
      }
      if (wiredClients.has(node)) {
        // A cable is declared as it is: the client under its switch or router, wired.
        try {
          await hass.callWS({type: "ha_network_center/update_nodes", node_ids: [node], parent_id: target, link: "wired"});
          placed++;
        } catch {
          failed++;
        }
        continue;
      }
      try {
        const request = {type: "ha_network_center/place_clients", mode: "wifi", target, node};
        const preview = await hass.callWS<{rows: PlacementRow[]; confirmation: string}>(request);
        if (!preview.rows.some(row => row.node === node && row.status === "matched")) {
          failed++;
          continue;
        }
        await hass.callWS({...request, confirmation: preview.confirmation, selected: [node]});
        placed++;
      } catch {
        failed++;
      }
    }
    if (unknown.length) {
      try {
        await hass.callWS({type: "ha_network_center/update_nodes", node_ids: unknown, access_point_unknown: true});
      } catch {
        failed += unknown.length;
        unknown.length = 0;
      }
    }
    console.info("[ha_network_center] Saved waiting placement choices: placed=%d, unknown=%d, failed=%d",
      placed, unknown.length, failed);
    shell.setBusy(false);
    choices.clear();
    if (failed) {
      shell.showBanner("warning", m.record.conflict_title, words.failed);
      footer();
      return;
    }
    shell.showResult(words.saved);
    shell.setActions([{label: m.record.close, kind: "primary", onClick: () => shell.requestClose()}]);
    for (const input of shell.body.querySelectorAll<HTMLInputElement | HTMLSelectElement>("input, select")) input.disabled = true;
  }

  shell.onClosed = () => shell.dialog.remove();
  footer();
  shell.show(root);
  console.debug("[ha_network_center] Opened waiting placement: clients=%d", clients.length);
}
