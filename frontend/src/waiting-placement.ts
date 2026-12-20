/**
 * Places the devices that answer while nothing says where they are attached, in one window:
 * **Place the devices**.
 *
 * Each device gets the question that fits what is known of it:
 * - a Wi-Fi client its router places on its network without an access point shows what is
 *   known (radio band, network name, the radios that network sets aside) and offers the radios
 *   of its router's tree that may serve it, another radio, or "I don't know, stop asking";
 * - a client without a declared link that the router sees on a cable is asked about the router
 *   or a switch instead, never about an access point, and is attached with a wired link;
 * - equipment whose link no source tells is asked for that link: Wi-Fi, a cable (and where it
 *   is plugged in, its router and the switches declared under it first), or "I don't know".
 * Nothing is chosen in advance, and a device left without an answer waits for the next time.
 * Saving places each Wi-Fi client under its access point with the token of its own preview,
 * then writes the other answers, so a refusal never applies a choice to another device.
 * "I don't know" sets the flag of the question asked: `access_point_unknown` for an access
 * point, `link_unknown` for a link.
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
  // Each device is classed as the views draw it: its detected link stands for a missing declaration.
  const shown = new Map(clients.map(client => [client.node_id, displayNode(client)]));
  const wiredClients = new Set(clients.filter(client => seenWired(shown.get(client.node_id)!)).map(client => client.node_id));
  // Equipment whose link nobody knows: asked for its link rather than for an access point.
  const linkClients = new Set(clients.filter(client => !wiredClients.has(client.node_id) && !isUnassigned(shown.get(client.node_id)!))
    .map(client => client.node_id));
  const format = (text: string, values: Record<string, string | number>) => formatTopologyMessage(text, language, values);
  const plural = (one: string, other: string, count: number) =>
    format(new Intl.PluralRules(language).select(count) === "one" ? one : other, {count: count.toLocaleString(language)});
  const shell = new DialogShell("waiting-placement", m.record.close);
  // The window counts the devices, then each kind of question apart.
  const wireless = clients.length - wiredClients.size - linkClients.size;
  shell.setHeader({icon: "mdi:lan-pending", title: words.title,
    subtitle: [plural(words.devices_one, words.devices_other, clients.length),
      wireless ? plural(words.part_ap_one, words.part_ap_other, wireless) : "",
      wiredClients.size ? plural(words.part_wired_one, words.part_wired_other, wiredClients.size) : "",
      linkClients.size ? plural(words.part_link_one, words.part_link_other, linkClients.size) : ""].filter(Boolean).join(" · ")});
  // The choice per device, absent until the reader picks one: an access point or "unknown" for
  // a Wi-Fi client, a host for a cable, and for a link "wifi", "unknown" or the host of a cable.
  const choices = new Map<string, string>();
  // Per client, how to select a given access point from outside its own questions.
  const appliers: ((value: string) => void)[] = [];
  const sections = clients.map(client => linkClients.has(client.node_id) ? linkSection(client) : clientSection(client));
  shell.body.replaceChildren(...(wireless > 1 ? [sameForAll()] : []), ...sections);

  // Several clients often share one access point: one choice fills every question, each
  // client still showing its answer and staying editable before saving.
  function sameForAll() {
    const box = document.createElement("div");
    box.className = "nc-waiting-all";
    const label = document.createElement("label");
    label.textContent = words.same_for_all;
    const select = document.createElement("select");
    select.className = "nc-waiting-all-select";
    select.add(new Option(m.placement.choose, ""));
    // The radios proposed to these clients first, then every other one.
    const proposed = clients.filter(client => !wiredClients.has(client.node_id) && !linkClients.has(client.node_id))
      .flatMap(client => client.access_point_candidates ?? [])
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
    other.add(new Option(m.placement.choose, ""));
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

  // Equipment whose link no source tells: Wi-Fi, a cable and where it is plugged in, or "I don't know".
  function linkSection(client: TopologyNode) {
    const l = m.links;
    const section = document.createElement("fieldset");
    section.className = "nc-waiting-client";
    const legend = document.createElement("legend");
    legend.textContent = client.name;
    const known = document.createElement("p");
    known.className = "nc-waiting-known";
    known.textContent = l.question_known;
    const group = document.createElement("div");
    group.className = "nc-waiting-choices";
    group.setAttribute("role", "radiogroup");
    group.setAttribute("aria-label", format(l.question_title, {name: client.name}));
    // On a cable: the equipment's router and the switches declared under it, then the others.
    const router = client.network_router_id ?? "";
    const own = wiredHosts.filter(host => router && under(host, router) && host.node_id !== client.node_id);
    const select = document.createElement("select");
    select.className = "nc-waiting-other";
    select.setAttribute("aria-label", format(words.other_wired_label, {name: client.name}));
    select.add(new Option(m.placement.choose, ""));
    for (const host of [...own, ...wiredHosts.filter(other => !own.includes(other) && other.node_id !== client.node_id)]) {
      select.add(new Option(host.name, host.node_id));
    }
    select.hidden = true;
    select.onchange = () => {
      if (select.value) choices.set(client.node_id, select.value);
      else choices.delete(client.node_id);
      footer();
    };
    const option = (value: "wifi" | "wired" | "unknown", title: string, effect: string) => {
      const label = document.createElement("label");
      label.className = "nc-waiting-choice";
      const input = document.createElement("input");
      input.type = "radio";
      input.name = "link-" + client.node_id;
      input.value = value;
      input.onchange = () => {
        select.hidden = value !== "wired";
        // A cable counts as an answer once the reader says where it is plugged in.
        if (value === "wired") {
          if (select.value) choices.set(client.node_id, select.value);
          else choices.delete(client.node_id);
          select.focus();
        } else choices.set(client.node_id, value);
        footer();
      };
      const text = document.createElement("span");
      text.className = "nc-choice-text";
      const strong = document.createElement("strong");
      strong.textContent = title;
      const small = document.createElement("small");
      small.textContent = effect;
      text.append(strong, small);
      label.append(input, text);
      return label;
    };
    const wired = option("wired", words.link_wired, l.wired_label);
    wired.append(select);
    group.append(option("wifi", words.link_wifi, l.wifi_effect), wired, option("unknown", l.unknown_choice, l.unknown_effect));
    section.append(legend, known, group);
    return section;
  }

  function footer() {
    const count = choices.size;
    // A cable chosen without its host is not an answer yet: the note says what is missing.
    const hostMissing = [...linkClients].some(node => !choices.has(node) &&
      shell.body.querySelector<HTMLInputElement>(`input[name="link-${CSS.escape(node)}"][value="wired"]`)?.checked);
    const note = hostMissing ? m.links.choose_host
      : count && count < clients.length ? format(new Intl.PluralRules(language).select(count) === "one" ? words.answers_note_one : words.answers_note_other,
        {answered: count.toLocaleString(language), total: clients.length.toLocaleString(language)}) : "";
    shell.setActions([
      {label: m.record.close, kind: "secondary", onClick: () => shell.requestClose()},
      {label: count ? plural(words.save_one, words.save_other, count) : words.save, kind: "primary",
        disabled: !count, onClick: () => void save()},
    ], note);
  }

  async function save() {
    shell.setBusy(true);
    shell.clearBanner();
    let placed = 0, failed = 0;
    const unknown: string[] = [];
    // The answers about a link: Wi-Fi and "I don't know" are written in one call each.
    const linkWifi: string[] = [], linkUnknown: string[] = [];
    for (const [node, target] of choices) {
      if (linkClients.has(node) && (target === "wifi" || target === "unknown")) {
        (target === "wifi" ? linkWifi : linkUnknown).push(node);
        continue;
      }
      if (target === "unknown") {
        unknown.push(node);
        continue;
      }
      if (wiredClients.has(node) || linkClients.has(node)) {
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
    for (const [ids, change] of [[linkWifi, {link: "wifi"}], [linkUnknown, {link_unknown: true}]] as const) {
      if (!ids.length) continue;
      try {
        await hass.callWS({type: "ha_network_center/update_nodes", node_ids: ids, ...change});
        placed += ids.length;
      } catch {
        failed += ids.length;
      }
    }
    console.info("[ha_network_center] Saved placement answers: placed=%d, unknown=%d, failed=%d",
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
