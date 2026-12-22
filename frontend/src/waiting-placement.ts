/**
 * Says where devices are attached, in one window: **Place the devices**.
 *
 * The window opens three ways and shows the same cards each time:
 * - on the devices that answer while nothing says where they are attached (To do, the
 *   overview, the Wi-Fi tab, the constellation, a record);
 * - on one device, from its record or dropped on a hub of a drawing, which is then proposed;
 * - on a pasted list, read first: each line names a configured device, or is listed apart
 *   with why it names none. Reading the list places nothing.
 *
 * Each device gets the question that fits what is known of it:
 * - a Wi-Fi client its router places on its network without an access point shows what is
 *   known (radio band, network name, the radios that network sets aside) and offers the radios
 *   of its router's tree that may serve it, another radio, a cable, or "I don't know, stop asking";
 * - a client without a declared link that the router sees on a cable is asked about the router
 *   or a switch, or told on Wi-Fi after all;
 * - equipment whose link no source tells is asked for that link: Wi-Fi, a cable (and where it
 *   is plugged in, its router and the switches declared under it first), or "I don't know";
 * - any other device, which a pasted list or a record may name, is asked where it goes: under
 *   an access point, on a cable, or on a router's network alone.
 * Nothing is chosen in advance, and a device left without an answer is left as it is: not
 * answering is not "I don't know", which sets the flag of the question asked
 * (`access_point_unknown` for an access point, `link_unknown` for a link). With several
 * devices, one answer can be given to all those still without one, each staying editable.
 * Saving goes through the common circuit (`attachment-commit.ts`): each device is saved on
 * its own, a saved answer is locked and a refused one stays chosen with why it was refused,
 * so saving again sends only the answers still pending.
 */

/** How the window was opened, beside the devices to ask about: a pasted list, or one device with a proposed destination. */
interface PlacementEntry { paste?: boolean; suggested?: string }

/** A way of attaching a device that one answer can give to several of them. */
type PlacementMode = "wifi" | "wired" | "network";

/** One choice of a device's card: an answer by itself, or one that names its destination in a list. */
interface PlacementChoice {
  value: string;
  title: string;
  effect?: string;
  mode?: PlacementMode;
  answer?: AttachmentAnswer;
  targets?: TopologyNode[];
  pickLabel?: string;
  make?: (target: string) => AttachmentAnswer;
}

function showWaitingPlacement(root: ShadowRoot, hass: TopologyHass, nodes: TopologyNode[],
                              locale: ReturnType<typeof topologyLocale>, ids: string[], latest?: () => TopologyNode[],
                              entry?: PlacementEntry) {
  const m = locale.messages, words = m.waiting_placement;
  const language = locale.language;
  const byId = new Map(nodes.map(node => [node.node_id, node]));
  const byName = (a: TopologyNode, b: TopologyNode) => a.name.localeCompare(b.name, language, {numeric: true});
  const ofType = (...types: string[]) => nodes.filter(node => types.includes(node.node_type ?? "")).sort(byName);
  const radios = ofType("access_point", "router", "gateway");
  // Where a cable can end: the routers, gateways and switches; a device placed anew may also hang from an access point.
  const wiredHosts = ofType("switch", "router", "gateway");
  const hubs = ofType("switch", "router", "gateway", "access_point");
  const routers = ofType("router", "gateway");
  // The declared tree a host belongs to, to offer first the switches of the client's own router.
  const under = (node: TopologyNode, ancestor: string) => {
    for (let current: TopologyNode | undefined = node, depth = 0; current && depth < 64; depth++) {
      if (current.node_id === ancestor) return true;
      current = current.parent_id ? byId.get(current.parent_id) : undefined;
    }
    return false;
  };
  const format = (text: string, values: Record<string, string | number>) => formatTopologyMessage(text, language, values);
  const plural = (one: string, other: string, count: number) =>
    format(new Intl.PluralRules(language).select(count) === "one" ? one : other, {count: count.toLocaleString(language)});
  const shell = new DialogShell("waiting-placement", m.record.close);

  // The devices asked about, and what the window keeps for each. A pasted list fills them once it is read.
  let clients: TopologyNode[] = [];
  const kinds = new Map<string, "ap" | "wired" | "link" | "any">();
  // The line of the pasted list that named a device.
  const lineOf = new Map<string, number>();
  // The answer per device, absent until the reader gives one.
  const choices = new Map<string, AttachmentAnswer>();
  // Per device, how to give it an answer from outside its own card; false when its card does not offer it.
  const appliers = new Map<string, (mode: PlacementMode, target: string) => boolean>();
  // The devices whose answer was saved: locked, and left alone by the answer for all.
  const saved = new Set<string>();
  // The attachment each device had when the window read it: a save refuses what changed since.
  const seen = new Map<string, AttachmentSeen>();
  const sectionOf = new Map<string, HTMLElement>();
  // Per device, what writes again the line of what is known of it: a list read again can move its line.
  const retell = new Map<string, () => void>();
  // The reading of a pasted list still to come, withdrawn when the window closes.
  let pasteTimer = 0;
  const cards = document.createElement("div");
  cards.className = "nc-waiting-cards";
  const shared = document.createElement("div");

  // Each device is classed as the views draw it: its detected link stands for a missing declaration.
  // A guided entry only brings devices that wait for an answer; a pasted list or a record may name any device.
  function kindOf(client: TopologyNode): "ap" | "wired" | "link" | "any" {
    const drawn = displayNode(client);
    if (seenWired(drawn)) return "wired";
    if (isUnassigned(drawn)) return "ap";
    return !entry || client.link_to_specify ? "link" : "any";
  }

  // A list read again keeps the cards, the answers and the outcomes of the devices it still names.
  function populate(list: TopologyNode[]) {
    const named = new Set(list.map(client => client.node_id));
    for (const id of [...sectionOf.keys()]) {
      if (named.has(id)) continue;
      for (const kept of [sectionOf, kinds, choices, appliers, seen, retell]) kept.delete(id);
      saved.delete(id);
    }
    clients = list;
    for (const client of clients) {
      if (sectionOf.has(client.node_id)) { retell.get(client.node_id)?.(); continue; }
      kinds.set(client.node_id, kindOf(client));
      seen.set(client.node_id, attachmentSeen(client));
      sectionOf.set(client.node_id, section(client));
    }
    cards.replaceChildren(...clients.map(client => sectionOf.get(client.node_id)!));
    shared.replaceChildren(...(clients.length > 1 ? [sameForAll()] : []));
    // An empty block would still take its place between the others.
    shared.hidden = clients.length < 2;
    cards.hidden = !clients.length;
    header();
    footer();
  }

  // The window counts the devices, then each kind of question apart.
  function header() {
    const count = (kind: string) => [...kinds.values()].filter(value => value === kind).length;
    const parts = clients.length ? [plural(words.devices_one, words.devices_other, clients.length),
      count("ap") ? plural(words.part_ap_one, words.part_ap_other, count("ap")) : "",
      count("wired") ? plural(words.part_wired_one, words.part_wired_other, count("wired")) : "",
      count("link") ? plural(words.part_link_one, words.part_link_other, count("link")) : ""] : [entry?.paste ? m.placement.paste : ""];
    shell.setHeader({icon: "mdi:lan-pending", title: words.title, subtitle: parts.filter(Boolean).join(" · ")});
  }

  // One answer for every device still without one: a kind of link, then where; each device
  // shows the answer it took and stays editable before saving.
  function sameForAll() {
    const box = document.createElement("div");
    box.className = "nc-waiting-all";
    const title = document.createElement("strong");
    title.textContent = words.all_title;
    const mode = document.createElement("select"), target = document.createElement("select");
    mode.className = "nc-waiting-all-mode";
    target.className = "nc-waiting-all-select";
    const offered: [PlacementMode, string, TopologyNode[]][] = [["wifi", words.under_radio, radios], ["wired", words.on_cable, hubs]];
    // A router's network alone is an answer for the devices placed anew only.
    if ([...kinds.values()].includes("any")) offered.push(["network", m.placement.network, routers]);
    for (const [value, label] of offered) mode.add(new Option(label, value));
    const note = document.createElement("p");
    note.className = "nc-waiting-all-note";
    note.setAttribute("role", "status");
    const pending = () => clients.filter(client => !saved.has(client.node_id) && !choices.has(client.node_id));
    const fill = () => {
      const previous = target.value;
      target.replaceChildren(new Option(m.placement.choose, ""));
      // The radios proposed to these devices first, then every other destination of that kind.
      const proposed = mode.value === "wifi" ? clients.flatMap(client => client.access_point_candidates ?? [])
        .map(id => byId.get(id)).filter((node): node is TopologyNode => !!node).sort(byName) : [];
      const list = offered.find(([value]) => value === mode.value)?.[2] ?? [];
      for (const node of new Set([...proposed, ...list])) target.add(new Option(node.name, node.node_id));
      target.value = [...target.options].some(option => option.value === previous) ? previous : "";
      apply.disabled = !target.value;
    };
    const apply = document.createElement("button");
    apply.type = "button";
    apply.className = "nc-button";
    apply.dataset.kind = "secondary";
    apply.textContent = words.all_apply;
    const say = () => { note.textContent = plural(words.all_note_one, words.all_note_other, pending().length); };
    mode.onchange = () => { fill(); say(); };
    target.onchange = () => { apply.disabled = !target.value; };
    apply.onclick = () => {
      let filled = 0;
      for (const client of pending()) if (appliers.get(client.node_id)?.(mode.value as PlacementMode, target.value)) filled++;
      note.textContent = filled ? plural(words.all_done_one, words.all_done_other, filled) : words.all_none;
      footer();
      console.debug("[ha_network_center] Applied one answer to the devices without one: filled=%d", filled);
    };
    fill();
    say();
    const selects = document.createElement("div");
    selects.className = "nc-waiting-all-selects";
    selects.append(shellField(m.links.label, mode), shellField(m.placement.target, target));
    box.append(title, selects, note, apply);
    return box;
  }

  /** The card of one device: what is known of it, then its choices. */
  function card(client: TopologyNode, known: string, groupLabel: string, radioName: string, options: PlacementChoice[]) {
    const fieldset = document.createElement("fieldset");
    fieldset.className = "nc-waiting-client";
    const legend = document.createElement("legend");
    legend.textContent = client.name;
    const facts = document.createElement("p");
    facts.className = "nc-waiting-known";
    // A device a pasted list names says by which address and on which line.
    const tell = () => {
      const line = lineOf.get(client.node_id);
      facts.textContent = [...(line ? [client.ip || client.mac_addresses?.[0],
        format(words.paste_line, {line: line.toLocaleString(language)})] : []), known].filter(Boolean).join(" · ");
    };
    tell();
    retell.set(client.node_id, tell);
    const group = document.createElement("div");
    group.className = "nc-waiting-choices";
    group.setAttribute("role", "radiogroup");
    group.setAttribute("aria-label", format(groupLabel, {name: client.name}));
    const picks: HTMLSelectElement[] = [];
    const built = options.map(option => {
      const label = document.createElement("label");
      label.className = "nc-waiting-choice";
      const input = document.createElement("input");
      input.type = "radio";
      input.name = radioName + "-" + client.node_id;
      input.value = option.value;
      if (option.mode === "wired" && option.targets) input.dataset.cable = "";
      const text = document.createElement("span");
      text.className = "nc-choice-text";
      const strong = document.createElement("strong");
      strong.textContent = option.title;
      text.append(strong);
      if (option.effect) {
        const small = document.createElement("small");
        small.textContent = option.effect;
        text.append(small);
      }
      label.append(input, text);
      let pick: HTMLSelectElement | undefined;
      if (option.targets) {
        // The destination of that choice, shown once the choice is taken.
        pick = document.createElement("select");
        pick.className = "nc-waiting-other";
        pick.setAttribute("aria-label", format(option.pickLabel ?? words.destination_label, {name: client.name}));
        pick.add(new Option(m.placement.choose, ""));
        for (const node of option.targets) if (!under(node, client.node_id)) pick.add(new Option(node.name, node.node_id));
        pick.hidden = true;
        picks.push(pick);
        label.append(pick);
      }
      const answered = () => {
        const answer = pick ? (pick.value ? option.make!(pick.value) : undefined) : option.answer;
        if (answer) choices.set(client.node_id, answer);
        else choices.delete(client.node_id);
        footer();
      };
      const take = (focus: boolean) => {
        input.checked = true;
        for (const other of picks) other.hidden = other !== pick;
        if (pick && focus) pick.focus();
        answered();
      };
      input.onchange = () => take(true);
      if (pick) pick.onchange = answered;
      return {option, input, pick, take, label};
    });
    // A choice with a destination that has none to offer is left out; a device left without any
    // choice says that the network declares nothing to attach it to.
    const offered = built.filter(({pick}) => !pick || pick.options.length > 1).map(({label}) => label);
    group.append(...offered);
    group.hidden = !offered.length;
    appliers.set(client.node_id, (mode, target) => {
      const direct = built.find(({option}) => option.mode === mode && option.answer && "target" in option.answer && option.answer.target === target);
      const listed = built.find(({option, pick}) => option.mode === mode && pick && [...pick.options].some(item => item.value === target));
      const found = direct ?? listed;
      if (!found) return false;
      if (found.pick) found.pick.value = target;
      found.take(false);
      return true;
    });
    // Not answering is not "I don't know": the device is then left as it is.
    const pending = document.createElement("p");
    pending.className = "nc-waiting-pending";
    pending.textContent = offered.length ? words.unanswered : words.no_choice;
    pending.hidden = !!offered.length;
    fieldset.append(legend, facts, group, pending);
    return fieldset;
  }

  function section(client: TopologyNode): HTMLElement {
    const l = m.links;
    const kind = kinds.get(client.node_id);
    const node = (id: string) => byId.get(id);
    const router = client.network_router_id ?? "";
    // On a cable: the device's router and the switches declared under it first, then the others.
    const own = wiredHosts.filter(host => router && under(host, router) && host.node_id !== client.node_id);
    const hostsInOrder = [...own, ...wiredHosts.filter(host => !own.includes(host))];
    const cable = (target: string): AttachmentAnswer => ({kind: "host", target});
    if (kind === "link") {
      return card(client, l.question_known, l.question_title, "link", [
        {value: "wifi", title: words.link_wifi, effect: l.wifi_effect, answer: {kind: "link_wifi"}},
        {value: "wired", title: words.link_wired, effect: l.wired_label, mode: "wired", targets: hostsInOrder,
          pickLabel: words.other_wired_label, make: cable},
        {value: "unknown", title: l.unknown_choice, effect: l.unknown_effect, answer: {kind: "link_unknown"}},
      ]);
    }
    if (kind === "wired") {
      return card(client, words.known_wired, words.wired_group, "waiting", [
        ...own.map(host => ({value: host.node_id, title: host.name, mode: "wired" as const, answer: cable(host.node_id)})),
        {value: "", title: words.other_wired, mode: "wired", targets: wiredHosts.filter(host => !own.includes(host)),
          pickLabel: words.other_wired_label, make: cable},
        {value: "wifi", title: words.link_wifi, effect: l.wifi_effect, answer: {kind: "link_wifi"}},
        {value: "unknown", title: words.unknown, effect: words.unknown_effect, answer: {kind: "access_point_unknown"}},
      ]);
    }
    if (kind === "ap") {
      // What is known: the band and the network name the client reports, then the radios that name sets aside.
      const band = client.wifi_band_ghz == null ? "" : client.wifi_band_ghz.toLocaleString(language) + " GHz";
      const facts = [band ? format(words.known_band, {band}) : words.known_no_band];
      if (client.observed_ssid) facts.push(format(words.known_ssid, {ssid: client.observed_ssid}));
      const excluded = (client.access_point_excluded ?? []).map(id => node(id)?.name).filter(Boolean);
      if (excluded.length) facts.push(format(words.excluded, {names: excluded.join(", ")}));
      const candidates = (client.access_point_candidates ?? []).map(node).filter((item): item is TopologyNode => !!item).sort(byName);
      const radio = (target: string): AttachmentAnswer => ({kind: "access_point", target});
      return card(client, facts.join(" · "), words.choice_group, "waiting", [
        ...candidates.map(item => ({value: item.node_id, title: item.name, mode: "wifi" as const, answer: radio(item.node_id)})),
        {value: "", title: words.other, mode: "wifi", targets: radios.filter(item => !candidates.includes(item)),
          pickLabel: words.other_label, make: radio},
        {value: "wired", title: words.on_cable, mode: "wired", targets: hostsInOrder, pickLabel: words.other_wired_label, make: cable},
        {value: "unknown", title: words.unknown, effect: words.unknown_effect, answer: {kind: "access_point_unknown"}},
      ]);
    }
    // Any other device: where it stands today, then where it goes.
    const parent = client.parent_id ? node(client.parent_id)?.name : undefined;
    const today = parent ? format(words.any_known, {where: parent}) : words.any_unplaced;
    const placed = (mode: PlacementMode) => (target: string): AttachmentAnswer => ({kind: "placement", mode, target});
    // Equipment that carries others cannot be a mere member of a router's network.
    const carries = nodes.some(other => other.parent_id === client.node_id);
    return card(client, today, words.any_group, "place", [
      {value: "wifi", title: words.under_radio, mode: "wifi", targets: radios, make: placed("wifi")},
      {value: "wired", title: words.on_cable, mode: "wired", targets: hubs, pickLabel: words.other_wired_label, make: placed("wired")},
      ...(carries ? [] : [{value: "network", title: m.placement.network, effect: words.network_effect, mode: "network" as const,
        targets: routers, make: placed("network")}]),
    ]);
  }

  // The pasted list, read before anything is asked: a line names a configured device or is listed apart.
  function pasteStep() {
    const box = document.createElement("div");
    box.className = "nc-waiting-paste";
    const text = document.createElement("textarea");
    text.maxLength = 32768;
    text.rows = 3;
    text.placeholder = m.placement.hint;
    const count = document.createElement("p");
    count.className = "nc-waiting-count";
    count.setAttribute("role", "status");
    const unmatched = document.createElement("details");
    unmatched.className = "nc-waiting-unmatched";
    unmatched.hidden = true;
    let sequence = 0;
    const read = async () => {
      const generation = ++sequence;
      if (!text.value.trim()) { lineOf.clear(); populate([]); count.textContent = ""; unmatched.hidden = true; return; }
      // The window stays as it is while the list is read: only this step is told busy.
      box.setAttribute("aria-busy", "true");
      shell.clearBanner();
      try {
        const {rows} = await hass.callWS<{rows: PlacementRow[]}>({type: "ha_network_center/match_clients", text: text.value});
        if (generation !== sequence) return;
        const lines = text.value.split(/\r\n|[\r\n]/);
        const matched = rows.filter(row => row.status === "matched" && row.node && byId.has(row.node));
        const others = rows.filter(row => !matched.includes(row));
        lineOf.clear();
        for (const row of matched) lineOf.set(row.node!, row.line);
        populate(matched.map(row => byId.get(row.node!)!));
        count.textContent = format(words.paste_count, {lines: rows.length, matched: matched.length, unmatched: others.length});
        // The lines that name no device, each with why.
        const summary = document.createElement("summary");
        summary.textContent = plural(words.paste_unmatched_one, words.paste_unmatched_other, others.length);
        const list = document.createElement("ul");
        const reasons: Record<string, string> = {unknown: m.placement.unknown, ambiguous: m.placement.ambiguous, duplicate: m.placement.duplicate};
        for (const row of others) {
          const item = document.createElement("li");
          item.textContent = [format(words.paste_line, {line: row.line.toLocaleString(language)}), lines[row.line - 1]?.trim(),
            reasons[row.status] ?? m.placement.unknown].filter(Boolean).join(" · ");
          list.append(item);
        }
        unmatched.replaceChildren(summary, list);
        unmatched.hidden = !others.length;
        console.debug("[ha_network_center] Read a pasted client list: rows=%d, matched=%d", rows.length, matched.length);
      } catch (error) {
        if (generation !== sequence) return;
        console.warn("[ha_network_center] Pasted client list could not be read: code=%s", requestErrorCode(error));
        shell.showBanner("warning", m.record.conflict_title, words.paste_failed);
      } finally {
        if (generation === sequence) box.removeAttribute("aria-busy");
      }
    };
    // The list is read a moment after the last keystroke, or at once with its button.
    const again = document.createElement("button");
    again.type = "button";
    again.className = "nc-button";
    again.dataset.kind = "secondary";
    again.textContent = words.paste_read;
    again.disabled = true;
    again.onclick = () => { window.clearTimeout(pasteTimer); void read(); };
    text.oninput = () => {
      again.disabled = !text.value.trim();
      window.clearTimeout(pasteTimer);
      pasteTimer = window.setTimeout(() => void read(), 400);
    };
    const told = document.createElement("div");
    told.className = "nc-waiting-read";
    told.append(count, again);
    box.append(shellField(m.placement.hint, text, m.placement.subtitle), told, unmatched);
    return box;
  }

  function footer() {
    const count = choices.size;
    // A cable chosen without its host is not an answer yet: the note says what is missing.
    const hostMissing = clients.some(client => !choices.has(client.node_id) && !saved.has(client.node_id) &&
      sectionOf.get(client.node_id)?.querySelector<HTMLInputElement>("input[data-cable]:checked"));
    const open = clients.length - saved.size;
    // With several devices, each one still without an answer says that nothing changes for it.
    for (const client of clients) {
      const pending = sectionOf.get(client.node_id)?.querySelector<HTMLElement>(".nc-waiting-pending");
      const asked = !sectionOf.get(client.node_id)?.querySelector<HTMLElement>(".nc-waiting-choices")?.hidden;
      if (pending && asked) pending.hidden = clients.length < 2 || choices.has(client.node_id) || saved.has(client.node_id);
    }
    const note = hostMissing ? m.links.choose_host
      : count && count < open ? format(new Intl.PluralRules(language).select(count) === "one" ? words.answers_note_one : words.answers_note_other,
        {answered: count.toLocaleString(language), total: open.toLocaleString(language)}) : "";
    shell.setActions([
      {label: m.record.close, kind: "secondary", onClick: () => shell.requestClose()},
      {label: count ? plural(words.save_one, words.save_other, count) : words.save, kind: "primary",
        disabled: !count, onClick: () => void save()},
    ], note);
  }

  async function save() {
    shell.setBusy(true);
    shell.clearBanner();
    let outcomes: AttachmentOutcome[] = [];
    // What the earlier saves of this window already did, for the banner of this one.
    const earlier = saved.size;
    try {
      // `latest` is the network as the panel shows it now: an answer whose write got no reply
      // and was applied all the same is then told in place, not sent again.
      outcomes = await commitAttachments(hass, new Map(choices), seen, latest);
    } finally {
      shell.setBusy(false);
    }
    for (const outcome of outcomes) {
      const fieldset = sectionOf.get(outcome.node);
      fieldset?.querySelector(".nc-waiting-outcome")?.remove();
      const line = document.createElement("p");
      line.className = "nc-waiting-outcome";
      const told = attachmentOutcomeLine(outcome, m.attachment_outcome);
      line.textContent = told.text;
      if (told.warning) line.dataset.tone = "warning";
      if (outcome.result === "saved" || outcome.result === "already") {
        // A saved answer is locked: it is no longer pending, and the next save leaves it alone.
        choices.delete(outcome.node);
        saved.add(outcome.node);
        if (fieldset) for (const input of fieldset.querySelectorAll<HTMLInputElement | HTMLSelectElement>("input, select")) input.disabled = true;
      }
      // A refused or skipped answer stays chosen and editable, with what kept it from being saved.
      fieldset?.append(line);
    }
    if (!showAttachmentOutcome(shell, outcomes, locale, words.saved, earlier) || saved.size < clients.length) {
      footer();
      return;
    }
    shell.setActions([{label: m.record.close, kind: "primary", onClick: () => shell.requestClose()}]);
    for (const control of shell.body.querySelectorAll<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement | HTMLButtonElement>(
      "input, select, textarea, button")) control.disabled = true;
  }

  shell.onClosed = () => { window.clearTimeout(pasteTimer); shell.dialog.remove(); };
  shell.body.replaceChildren(...(entry?.paste ? [pasteStep()] : []), shared, cards);
  populate(ids.map(id => byId.get(id)).filter((node): node is TopologyNode => !!node));
  // A device dropped on a hub is proposed that hub, by the link the hub carries.
  // An access point by a radio, a switch by a cable, a router by its network alone; else the next
  // link the device's own question offers towards that hub.
  const proposed = entry?.suggested ? byId.get(entry.suggested) : undefined;
  if (proposed && clients.length === 1) {
    const modes: PlacementMode[] = proposed.node_type === "access_point" ? ["wifi", "wired"]
      : proposed.node_type === "switch" ? ["wired"] : ["network", "wifi", "wired"];
    modes.some(mode => appliers.get(clients[0].node_id)?.(mode, proposed.node_id));
    footer();
  }
  shell.show(root);
  console.debug("[ha_network_center] Opened the placement window: clients=%d, pasted=%s", clients.length, !!entry?.paste);
}
