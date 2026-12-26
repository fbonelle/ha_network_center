/**
 * Asks which record is the access point a router names: **Which one is the access point …?**
 *
 * A router tells the access point of each client by a name, or by a MAC address, that no record
 * answers to. One answer places all the clients linked to it. The window opens on every such
 * access point of a router (To do, the overview, the Wi-Fi tab), on the one a client is linked
 * to (its record), or on the names a record already holds, to correct them.
 *
 * Each access point is asked with the clients linked to it, then: the record most probably
 * meant, with why; another record; one that does not exist yet, which opens a blank record with
 * what is known already filled in; or "I don't know, stop asking". Nothing is chosen in
 * advance. A plain device can be chosen: its choice says that its record becomes an access
 * point, and one that hangs from nothing that it is placed under the router.
 * Each answer is saved on its own (`identify_access_point`) and can be undone from the toast.
 */

/** An access point asked about; `holder` is the record that has the name today, when it is to correct. */
type AccessPointQuestion = UnknownAccessPoint & {holder?: string};

interface AccessPointWindowHost {
  root: ShadowRoot;
  hass: TopologyHass;
  locale: ReturnType<typeof topologyLocale>;
  snapshot(): Snapshot | undefined;
  showToast(text: string, follow?: {label: string; onClick: () => void}): void;
  /** Opens a blank record with what is known of the access point already filled in. */
  create(known: Record<string, unknown>): void;
}

/** What a record changes to serve clients below a router: nothing, its role, its place, both; undefined when it cannot. */
type AccessPointChange = "" | "becomes" | "placed" | "becomes_placed" | undefined;

const accessPointTypes = ["access_point", "router", "gateway"];

/** The access points to ask about: those the administrator neither answered nor left. */
function accessPointsToIdentify(snapshot: Snapshot | undefined): UnknownAccessPoint[] {
  return (snapshot?.unknown_access_points ?? []).filter(item => item.state === "ask");
}

/** The name of an access point as it reads: the one Home Assistant knows for an address, else what the router writes. */
function accessPointLabel(item: UnknownAccessPoint): string {
  return item.label ?? item.reported;
}

/** The access points to ask about, router by router. */
function unknownAccessPointsByRouter(items: UnknownAccessPoint[]): Map<string, UnknownAccessPoint[]> {
  const found = new Map<string, UnknownAccessPoint[]>();
  for (const item of items) found.set(item.router_id, [...found.get(item.router_id) ?? [], item]);
  return found;
}

/** One sentence for the access points one router names: how many devices hang from it, or which ones they are. */
function unknownAccessPointText(m: TopologyMessages, language: string, router: string, items: UnknownAccessPoint[]): string {
  const [first] = items, several = items.length > 1, count = several ? items.length : first.node_ids.length;
  return formatTopologyMessage(pluralText(pluralForms(m.unknown_ap, several ? "todo_several" : "todo"), language, count), language,
    {router, count, name: accessPointLabel(first), names: items.map(accessPointLabel).join(", ")});
}

/** The names a record holds as given by its router, asked again to correct them. */
function accessPointCorrections(snapshot: Snapshot, node: TopologyNode): AccessPointQuestion[] {
  const byId = new Map(snapshot.nodes.map(item => [item.node_id, item]));
  const clients = snapshot.nodes.filter(item => item.observed_wifi_parent_id === node.node_id);
  // The router that names it is the one its clients are on, else the nearest one above it, else itself.
  let router = clients.find(item => item.network_router_id)?.network_router_id ?? undefined;
  for (let above = node.parent_id ? byId.get(node.parent_id) : undefined, depth = 0; !router && above && depth < 64; depth++) {
    if (above.node_type === "router" || above.node_type === "gateway") router = above.node_id;
    above = above.parent_id ? byId.get(above.parent_id) : undefined;
  }
  return (node.reported_ap_names ?? []).map(reported => ({router_id: router ?? node.node_id, reported, by: "name" as const,
    integration: "", node_ids: clients.map(item => item.node_id), state: "ask" as const, holder: node.node_id}));
}

function showAccessPointWindow(host: AccessPointWindowHost, questions: AccessPointQuestion[]) {
  const snapshot = host.snapshot();
  if (!snapshot || !questions.length) return;
  const {hass, locale} = host, m = locale.messages, words = m.unknown_ap, shared = m.waiting_placement, language = locale.language;
  const nodes = snapshot.nodes;
  const byId = new Map(nodes.map(node => [node.node_id, node]));
  const byName = (a: TopologyNode, b: TopologyNode) => a.name.localeCompare(b.name, language, {numeric: true});
  const format = (text: string, values: Record<string, string | number>) => formatTopologyMessage(text, language, values);
  const plural = (forms: PluralForms, count: number, values: Record<string, string> = {}) =>
    format(pluralText(forms, language, count), {...values, count});
  const nameOf = (id: string) => byId.get(id)?.name ?? m.unknown;
  const shell = new DialogShell("access-point", m.record.close);
  const single = questions.length === 1;

  // The answer of each access point: a record, "" when nobody knows, "new" for one without a record yet.
  const answers = new Map<AccessPointQuestion, string>();
  const saved = new Set<AccessPointQuestion>();
  const sections = new Map<AccessPointQuestion, HTMLElement>();

  const under = (node: TopologyNode, router: string) => {
    for (let current: TopologyNode | undefined = node, depth = 0; current && depth < 64; depth++) {
      if (current.node_id === router) return true;
      current = current.parent_id ? byId.get(current.parent_id) : undefined;
    }
    return false;
  };
  // The rule of the backend (`serves_below`), so that a record it would refuse is not offered.
  const changeOf = (node: TopologyNode, item: AccessPointQuestion): AccessPointChange => {
    const type = node.node_type ?? "device", serves = accessPointTypes.includes(type), below = under(node, item.router_id);
    if (!serves && type !== "device") return undefined;
    if (!below && (node.parent_id || node.is_root || !["access_point", "device"].includes(type))) return undefined;
    return serves ? (below ? "" : "placed") : below ? "becomes" : "becomes_placed";
  };
  const changeText = (node: TopologyNode, item: AccessPointQuestion) => {
    const change = changeOf(node, item);
    return change ? format(words[change], {router: nameOf(item.router_id)}) : "";
  };
  const reason = (suggestion: NonNullable<UnknownAccessPoint["suggestion"]>) => {
    const told = suggestion.reason === "declared" || suggestion.reason === "heard"
      ? plural(pluralForms(words, `reason_${suggestion.reason}`), suggestion.count ?? 0) : words[`reason_${suggestion.reason}`];
    return format(words.proposed, {reason: told});
  };
  const linked = (item: AccessPointQuestion) => {
    const names = item.node_ids.map(id => byId.get(id)).filter((node): node is TopologyNode => !!node).sort(byName).map(node => node.name);
    const shown = names.slice(0, 4).join(", ");
    return {count: plural(pluralForms(words, "clients"), item.node_ids.length),
      names: names.length > 4 ? plural(pluralForms(words, "names_more"), names.length - 4, {names: shown}) : shown};
  };

  function section(item: AccessPointQuestion, index: number) {
    const fieldset = document.createElement("fieldset");
    fieldset.className = "nc-waiting-client";
    const known = linked(item);
    if (single) {
      const box = document.createElement("div"), count = document.createElement("small"), names = document.createElement("span");
      box.className = "nc-ap-clients";
      count.textContent = known.count;
      names.textContent = known.names;
      box.append(count, ...(known.names ? [names] : []));
      fieldset.append(box);
    } else {
      const legend = document.createElement("legend"), facts = document.createElement("p");
      legend.textContent = accessPointLabel(item);
      facts.className = "nc-waiting-known";
      facts.textContent = [item.label ? item.reported.toUpperCase() : "", known.count, known.names].filter(Boolean).join(" · ");
      fieldset.append(legend, facts);
    }
    const group = document.createElement("div");
    group.className = "nc-waiting-choices";
    group.setAttribute("role", "radiogroup");
    group.setAttribute("aria-label", format(words.group, {name: accessPointLabel(item)}));
    let pick: HTMLSelectElement | undefined, pickEffect: HTMLElement | undefined;
    const answer = (value: string | undefined) => {
      if (value === undefined) answers.delete(item);
      else answers.set(item, value);
      footer();
    };
    const choice = (title: string, effect: string, take: () => void) => {
      const label = document.createElement("label"), input = document.createElement("input"), text = document.createElement("span");
      label.className = "nc-waiting-choice";
      input.type = "radio";
      input.name = "access-point-" + index;
      text.className = "nc-choice-text";
      const strong = document.createElement("strong"), small = document.createElement("small");
      strong.textContent = title;
      small.textContent = effect;
      text.append(strong, ...(effect ? [small] : []));
      label.append(input, text);
      input.onchange = () => { if (pick) pick.hidden = true; if (pickEffect) pickEffect.hidden = true; take(); };
      group.append(label);
      return label;
    };
    const offered = new Set<string>();
    const direct = (id: string | undefined, note: string) => {
      const node = id ? byId.get(id) : undefined;
      if (!node || changeOf(node, item) === undefined || offered.has(node.node_id)) return;
      offered.add(node.node_id);
      choice(node.name, [node.ip ?? macText(node), note, changeText(node, item)].filter(Boolean).join(" · "), () => answer(node.node_id));
    };
    direct(item.holder, words.current);
    if (item.suggestion) direct(item.suggestion.node_id, reason(item.suggestion));
    // Every other record that can be it: the access points first, then the plain devices.
    const others = nodes.filter(node => !offered.has(node.node_id) && !item.node_ids.includes(node.node_id)
      && node.setup?.tracking !== "ignore" && changeOf(node, item) !== undefined).sort(byName);
    if (others.length) {
      const radios = others.filter(node => accessPointTypes.includes(node.node_type ?? "")), devices = others.filter(node => !radios.includes(node));
      const label = choice(shared.other, radios.slice(0, 3).map(node => node.name).join(", ") + (radios.length > 3 ? "…" : ""), () => {
        pick!.hidden = false;
        pick!.focus();
        picked();
      });
      pick = document.createElement("select");
      pick.className = "nc-waiting-other";
      pick.hidden = true;
      pick.setAttribute("aria-label", format(words.group, {name: accessPointLabel(item)}));
      pick.add(new Option(m.placement.choose, ""));
      for (const node of radios) pick.add(new Option(node.name, node.node_id));
      if (devices.length) {
        const plain = document.createElement("optgroup");
        plain.label = words.other_devices;
        plain.append(...devices.map(node => new Option([node.name, node.ip ?? macText(node)].filter(Boolean).join(" · "), node.node_id)));
        pick.append(plain);
      }
      pickEffect = document.createElement("small");
      pickEffect.className = "nc-ap-effect";
      pickEffect.hidden = true;
      const picked = () => {
        const node = byId.get(pick!.value), effect = node ? changeText(node, item) : "";
        pickEffect!.textContent = effect;
        pickEffect!.hidden = !effect;
        answer(node?.node_id);
      };
      pick.onchange = picked;
      label.append(pick, pickEffect);
    }
    choice(words.new, words.new_effect, () => answer("new"));
    choice(shared.unknown, format(words.unknown_effect, {router: nameOf(item.router_id)}), () => answer(""));
    fieldset.append(group);
    if (single) {
      const note = document.createElement("p");
      note.className = "nc-waiting-known";
      note.textContent = item.by === "mac" ? words.note_mac : words.note_name;
      fieldset.append(note);
    }
    return fieldset;
  }

  function header() {
    const [first] = questions, routers = [...new Set(questions.map(item => nameOf(item.router_id)))].join(", ");
    shell.setHeader({icon: "mdi:access-point-network", title: single ? format(words.title, {name: accessPointLabel(first)}) : words.title_several,
      subtitle: !single ? plural(pluralForms(words, "several"), questions.length, {router: routers})
        : format(first.by === "mac" ? words.addressed_by : words.named_by, {router: routers, mac: first.reported.toUpperCase()})});
  }

  function footer() {
    const chosen = answers.size, open = questions.length - saved.size;
    const [value] = answers.values();
    const note = single ? (value && value !== "new" ? plural(pluralForms(words, "result"), questions[0].node_ids.length, {name: nameOf(value)}) : "")
      : chosen && chosen < open ? format(pluralText(pluralForms(shared, "answers_note"), language, chosen),
        {answered: chosen.toLocaleString(language), total: open.toLocaleString(language)}) : "";
    shell.setActions([
      {label: single && !questions[0].holder ? m.known.later : m.record.close, kind: "secondary", onClick: () => shell.requestClose()},
      {label: single && value === "new" ? m.next_step : single || !chosen ? shared.save : plural(pluralForms(shared, "save"), chosen),
        kind: "primary", disabled: !chosen, onClick: () => void save()},
    ], note);
  }

  function outcome(item: AccessPointQuestion, text: string, warning: boolean) {
    const fieldset = sections.get(item)!, line = document.createElement("p");
    fieldset.querySelector(".nc-waiting-outcome")?.remove();
    line.className = "nc-waiting-outcome";
    line.textContent = text;
    if (warning) line.dataset.tone = "warning";
    fieldset.append(line);
  }

  async function save() {
    shell.setBusy(true);
    shell.clearBanner();
    const created = [...answers].find(([, value]) => value === "new")?.[0];
    const done: {item: AccessPointQuestion; record: string; undo: string}[] = [];
    let refused = 0;
    for (const [item, value] of [...answers]) {
      if (value === "new") continue;
      try {
        const result = await hass.callWS<{clients: number; undo: string}>({type: "ha_network_center/identify_access_point",
          router_id: item.router_id, reported: item.reported, by: item.by, node_id: value || null,
          ...(item.by === "name" ? {previous: item.holder ?? null} : {})});
        done.push({item, record: value, undo: result.undo});
        saved.add(item);
        answers.delete(item);
        for (const input of sections.get(item)!.querySelectorAll<HTMLInputElement | HTMLSelectElement>("input, select")) input.disabled = true;
        outcome(item, m.attachment_outcome.row_saved, false);
      } catch (error) {
        refused++;
        const code = requestErrorCode(error);
        console.warn("[ha_network_center] Access point answer refused: code=%s", code);
        outcome(item, code === "in_use" ? words.in_use : ["settings_changed", "not_found", "invalid_placement"].includes(code)
          ? words.conflict : m.workshop.failed, true);
      }
    }
    shell.setBusy(false);
    console.info("[ha_network_center] Answered which access points the router names: saved=%d, refused=%d", saved.size, refused);
    if (done.length) told(done);
    if (refused) { footer(); return; }
    if (created) {
      answers.clear();
      shell.dialog.close();
      // The record starts from what is known: its name, its role, its place, and what the router calls it.
      host.create({name: accessPointLabel(created), node_type: "access_point", parent_id: created.router_id,
        ...(created.by === "mac" ? {mac_addresses: [created.reported]} : {reported_ap_name: created.reported})});
      return;
    }
    // With several access points, those left without an answer stay in view.
    if (saved.size < questions.length) { footer(); return; }
    shell.dialog.close();
  }

  // What was done, with the way back: every answer of this save, the last one first.
  function told(done: {item: AccessPointQuestion; record: string; undo: string}[]) {
    const [{item, record}] = done;
    const text = done.length > 1 || (record && !item.node_ids.length) ? plural(pluralForms(words, "identified"), done.length)
      : record ? plural(pluralForms(words, "saved"), item.node_ids.length, {name: nameOf(record)})
      : format(words.left, {name: accessPointLabel(item)});
    const tokens = done.map(answer => answer.undo).reverse();
    host.showToast(text, {label: m.record.undo, onClick: () => void (async () => {
      try {
        for (const token of tokens) await hass.callWS({type: "ha_network_center/undo_access_point", token});
        console.info("[ha_network_center] Took back the answers about access points: count=%d", tokens.length);
      } catch (error) {
        console.warn("[ha_network_center] Access point answer not undone: code=%s", requestErrorCode(error));
        host.showToast(words.undo_failed);
      }
    })()});
  }

  shell.onClosed = () => shell.dialog.remove();
  questions.forEach((item, index) => sections.set(item, section(item, index)));
  shell.body.replaceChildren(...sections.values());
  header();
  footer();
  shell.show(host.root);
  console.debug("[ha_network_center] Opened the access point window: count=%d, correcting=%s", questions.length, questions.some(item => item.holder));
}
