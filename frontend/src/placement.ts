interface PlacementRow {
  line:number; evidence:string; node:string|null; before?:string; before_mode?:string;
  status:"matched"|"duplicate"|"ambiguous"|"invalid"|"unknown"|"unchanged";
}

/**
 * Declares where clients are attached: one device from its record, or a pasted list.
 * Choosing the destination previews the change at once; the rows that match are checked
 * and only the checked rows are applied, with the confirmation token of that preview.
 * In a pasted list each row can take its own destination: the rows are applied one
 * destination at a time, the shared one first with its preview, each other one after a
 * preview of its own, so every write carries the token of what it changes.
 */
function showPlacement(root: ShadowRoot, hass: TopologyHass, nodes: TopologyNode[],
                       locale: ReturnType<typeof topologyLocale>, id?:string, suggested?:string) {
  const m = locale.messages, labels = m.placement;
  const names = new Map(nodes.map(n => [n.node_id,n.name]));
  const shell = new DialogShell("placement", m.record.close);
  const media:Record<string,string> = {...m.link_options,network:labels.network};
  const mode = document.createElement("select"), target = document.createElement("select");
  for (const k of ["network","wifi","wired"]) mode.add(new Option(media[k],k));
  const initial = nodes.find(n => n.node_id === suggested);
  if (initial) mode.value = initial.node_type === "access_point" ? "wifi" : initial.node_type === "switch" ? "wired" : "network";
  mode.setAttribute("aria-label",m.filter_device_link);
  const targets = () => {
    const previous = target.value || suggested;
    const kinds = mode.value === "wired" ? ["router","gateway","switch","access_point"]
      : mode.value === "wifi" ? ["router","gateway","access_point"] : ["router","gateway"];
    target.replaceChildren(new Option(labels.target,""));
    for (const n of nodes.filter(n=>n.node_id !== id && kinds.includes(n.node_type ?? ""))
      .sort((a,b)=>a.name.localeCompare(b.name,locale.language,{numeric:true}))) target.add(new Option(n.name,n.node_id));
    target.value = previous ?? "";
  };
  targets();
  const text = document.createElement("textarea");
  text.maxLength = 32768;
  text.rows = 4;
  text.placeholder = labels.hint;
  const destination = document.createElement("div");
  destination.className = "nc-placement-target";
  const destinationTitle = document.createElement("span");
  destinationTitle.className = "nc-subtitle";
  destinationTitle.textContent = labels.target;
  const selects = document.createElement("div");
  selects.className = "nc-placement-selects";
  selects.append(mode, target);
  target.setAttribute("aria-label", labels.target);
  destination.append(destinationTitle, selects);
  const results = document.createElement("div");
  results.className = "placement-rows";
  results.setAttribute("aria-live", "polite");
  shell.setHeader({icon: mode.value === "wired" ? "mdi:ethernet" : "mdi:access-point",
    title: id ? labels.edit + " · " + (names.get(id) ?? m.unknown) : labels.paste,
    subtitle: id ? "" : labels.subtitle});
  shell.body.replaceChildren(destination, ...(id ? [] : [shellField(labels.hint, text)]), results);
  let sequence = 0, token = "", timer = 0;
  const picked = new Set<string>();
  // Rows sent somewhere other than the shared destination, by client.
  const rowTargets = new Map<string, string>();
  const footer = () => {
    const count = picked.size;
    const word = (new Intl.PluralRules(locale.language).select(count) === "one" ? labels.apply_one : labels.apply_other)
      .replace("{count}", count.toLocaleString(locale.language));
    shell.setActions([
      {label: labels.close, kind: "secondary", onClick: () => shell.requestClose()},
      {label: count ? word : labels.apply, kind: "primary", disabled: !count || !token, onClick: () => void send(true)},
    ], labels.declared);
  };
  const invalidate = () => {
    sequence++; token = ""; picked.clear(); rowTargets.clear(); results.replaceChildren();
    shell.clearBanner();
    footer();
  };
  // A new destination or a new list previews again after a short pause.
  const schedule = () => {
    invalidate();
    window.clearTimeout(timer);
    if (!target.value || (!id && !text.value.trim())) return;
    timer = window.setTimeout(() => void send(false), id ? 0 : 400);
  };
  mode.onchange = () => {
    targets();
    shell.setHeader({icon: mode.value === "wired" ? "mdi:ethernet" : "mdi:access-point",
      title: id ? labels.edit + " · " + (names.get(id) ?? m.unknown) : labels.paste, subtitle: id ? "" : labels.subtitle});
    schedule();
  };
  target.onchange = text.oninput = schedule;
  const send = async (commit:boolean) => {
    const generation = ++sequence;
    const body = {type:"ha_network_center/place_clients",mode:mode.value,target:target.value,...(id ? {node:id} : {text:text.value})};
    shell.setBusy(true);
    try {
      if (commit) {
        const groups = new Map<string, string[]>();
        for (const node of picked) {
          const destination = rowTargets.get(node) ?? target.value;
          groups.set(destination, [...(groups.get(destination) ?? []), node]);
        }
        let applied = 0;
        // The shared destination first, with the token of the preview on screen.
        const shared = groups.get(target.value);
        if (shared?.length) {
          await hass.callWS({...body,confirmation:token,selected:shared});
          applied += shared.length;
        }
        for (const [destination, members] of groups) {
          if (destination === target.value) continue;
          const own = {...body, target:destination};
          const preview = await hass.callWS<{rows:PlacementRow[];confirmation:string}>(own);
          const ready = members.filter(node => preview.rows.some(row => row.node === node && row.status === "matched"));
          if (!ready.length) continue;
          await hass.callWS({...own,confirmation:preview.confirmation,selected:ready});
          applied += ready.length;
        }
        if (generation !== sequence) return;
        console.info("[ha_network_center] Applied a declared placement: clients=%d, destinations=%d, mode=%s",
          applied, groups.size, mode.value);
        invalidate();
        shell.showResult(labels.saved);
        return;
      }
      const data = await hass.callWS<{rows:PlacementRow[];confirmation:string}>(body);
      if (generation !== sequence) return;
      picked.clear(); results.replaceChildren(); token = data.confirmation;
      console.debug("[ha_network_center] Previewed a declared placement: rows=%d", data.rows.length);
      const lines = text.value.split(/\r\n|[\r\n]/);
      for (const row of data.rows) {
        const label = document.createElement("label"), check = document.createElement("input");
        check.type = "checkbox"; check.disabled = row.status !== "matched";
        check.checked = !check.disabled;
        const toggle = () => {
          if (row.node && check.checked) picked.add(row.node);
          else if (row.node) picked.delete(row.node);
          footer();
        };
        check.onchange = toggle;
        if (check.checked) toggle();
        const before = row.before ? names.get(row.before) + " · " + (media[row.before_mode ?? "unknown"] ?? m.unknown) : m.unknown;
        const detail = document.createElement("span"), name = document.createElement("strong");
        detail.className = "nc-choice-text";
        name.textContent = row.node ? names.get(row.node) ?? m.unknown : labels[row.status];
        detail.append(name);
        if (!id) {
          const input = document.createElement("small");
          input.textContent = [row.line.toLocaleString(locale.language), lines[row.line - 1]?.trim(),row.evidence].join(" · ");
          detail.append(input);
        }
        const change = document.createElement("small");
        const describe = () => {
          const destination = (row.node && rowTargets.get(row.node)) || target.value;
          change.textContent = row.status === "matched" ? before + " → " + names.get(destination) + " · " + media[mode.value] : labels[row.status];
        };
        describe();
        detail.append(change);
        label.toggleAttribute("data-unavailable", check.disabled);
        label.append(check, detail);
        // A pasted list lets each matched row choose its own destination; the shared one is the default.
        if (!id && row.node && row.status === "matched") {
          const own = document.createElement("select");
          own.className = "nc-placement-row-target";
          own.setAttribute("aria-label", labels.row_target.replace("{name}", names.get(row.node) ?? m.unknown));
          for (const option of target.options) if (option.value) own.add(new Option(option.text, option.value));
          own.value = target.value;
          own.onchange = () => {
            if (own.value === target.value) rowTargets.delete(row.node!);
            else rowTargets.set(row.node!, own.value);
            describe();
          };
          // The choice is a control of its own, not a click on the row's checkbox.
          own.onclick = event => event.stopPropagation();
          label.append(own);
        }
        results.append(label);
      }
      if (!data.rows.length) shell.showBanner("info", labels.unknown, "");
      footer();
    } catch (error) {
      if (generation !== sequence) return;
      invalidate();
      const conflict = (error as {code?:string})?.code === "revision_conflict";
      console.warn("[ha_network_center] Declared placement request failed: conflict=%s, code=%s", conflict, requestErrorCode(error));
      shell.showBanner("warning", m.record.conflict_title, conflict ? m.import_revision_conflict : labels.failed);
    } finally { if (generation === sequence) shell.setBusy(false); }
  };
  shell.onClosed = () => { sequence++; window.clearTimeout(timer); shell.dialog.remove(); };
  footer();
  shell.show(root);
  if (target.value && (id || text.value.trim())) void send(false);
}
