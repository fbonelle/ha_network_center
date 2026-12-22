/**
 * Declares where clients are attached: one device from its record, or a pasted list.
 * Choosing the destination previews the change at once; the rows that match are checked
 * and only the checked rows are applied. In a pasted list each row can take its own
 * destination. The rows are saved through the common circuit of attachments, one destination
 * at a time, each with a preview of its own and the attachment the window showed, so every
 * write carries the token of what it changes and is refused if a row changed meanwhile.
 * Each row is then told on its own: saved or already in place, it is locked; skipped or
 * refused, it stays checked with why, and saving again sends only the rows still pending.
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
  mode.setAttribute("aria-label",m.links.label);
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
  // Each list carries its own name: the kind of link, then where the clients go.
  const selects = document.createElement("div");
  selects.className = "nc-placement-selects";
  selects.append(shellField(m.links.label, mode), shellField(labels.target, target));
  target.setAttribute("aria-label", labels.target);
  destination.append(selects);
  const results = document.createElement("div");
  results.className = "placement-rows";
  results.setAttribute("aria-live", "polite");
  shell.setHeader({icon: mode.value === "wired" ? "mdi:ethernet" : "mdi:access-point",
    title: id ? labels.edit + " · " + (names.get(id) ?? m.unknown) : labels.paste,
    subtitle: id ? "" : labels.subtitle});
  shell.body.replaceChildren(destination, ...(id ? [] : [shellField(labels.hint, text)]), results);
  // `sequence` numbers the previews: a newer one, or a change of destination or list, makes the
  // answer of an older one stale. `latest` is the preview whose answer releases the window.
  let sequence = 0, latest = 0, token = "", timer = 0, saving = false;
  const picked = new Set<string>();
  // The rows the saves of the list in view already did: they are locked, and counted in the banner.
  const done = new Set<string>();
  // Rows sent somewhere other than the shared destination, by client.
  const rowTargets = new Map<string, string>();
  // The attachment each previewed client had, as the window shows it, sent back with the write.
  const seen = new Map<string, AttachmentSeen>();
  // The controls and the outcome line of each previewed client, to tell and lock it after a save.
  const rowParts = new Map<string, {label: HTMLLabelElement; controls: (HTMLInputElement | HTMLSelectElement)[]; detail: HTMLElement}>();
  const footer = () => {
    const count = picked.size;
    const word = (new Intl.PluralRules(locale.language).select(count) === "one" ? labels.apply_one : labels.apply_other)
      .replace("{count}", count.toLocaleString(locale.language));
    shell.setActions([
      {label: labels.close, kind: "secondary", onClick: () => shell.requestClose()},
      {label: count ? word : labels.apply, kind: "primary", disabled: !count || !token, onClick: () => void apply()},
    ], labels.declared);
  };
  const invalidate = () => {
    sequence++; token = ""; picked.clear(); done.clear(); rowTargets.clear(); seen.clear(); rowParts.clear(); results.replaceChildren();
    shell.clearBanner();
    footer();
  };
  // A new destination or a new list previews again after a short pause.
  const schedule = () => {
    invalidate();
    window.clearTimeout(timer);
    if (!target.value || (!id && !text.value.trim())) return;
    timer = window.setTimeout(() => void preview(), id ? 0 : 400);
  };
  mode.onchange = () => {
    targets();
    shell.setHeader({icon: mode.value === "wired" ? "mdi:ethernet" : "mdi:access-point",
      title: id ? labels.edit + " · " + (names.get(id) ?? m.unknown) : labels.paste, subtitle: id ? "" : labels.subtitle});
    schedule();
  };
  target.onchange = text.oninput = schedule;
  // Save the checked rows, each destination with a preview of its own, then tell each row.
  // The window is released however the save ends; a second press while it runs sends nothing.
  const apply = async () => {
    if (saving || !picked.size) return;
    saving = true;
    shell.setBusy(true);
    try {
      const groups = new Map<string, string[]>();
      for (const node of picked) {
        const destination = rowTargets.get(node) ?? target.value;
        groups.set(destination, [...(groups.get(destination) ?? []), node]);
      }
      const source = id ? {mode: mode.value, node: id} : {mode: mode.value, text: text.value};
      // What the earlier saves of this window already did, for the banner of this one.
      const earlier = done.size;
      const outcomes = await commitPlacements(hass, source, groups, seen);
      logAttachmentOutcomes(outcomes);
      for (const outcome of outcomes) {
        const parts = rowParts.get(outcome.node);
        if (!parts) continue;
        parts.detail.querySelector(".nc-waiting-outcome")?.remove();
        const line = document.createElement("small");
        line.className = "nc-waiting-outcome";
        const told = attachmentOutcomeLine(outcome, m.attachment_outcome);
        line.textContent = told.text;
        if (told.warning) line.dataset.tone = "warning";
        parts.detail.append(line);
        if (outcome.result === "saved" || outcome.result === "already") {
          // Done: the row is locked and the next save leaves it alone.
          picked.delete(outcome.node);
          done.add(outcome.node);
          for (const control of parts.controls) control.disabled = true;
          parts.label.toggleAttribute("data-unavailable", true);
        }
      }
      showAttachmentOutcome(shell, outcomes, locale, labels.saved, earlier);
    } finally {
      saving = false;
      shell.setBusy(false);
      footer();
    }
  };
  const preview = async () => {
    const generation = latest = ++sequence;
    const body = {type:"ha_network_center/place_clients",mode:mode.value,target:target.value,...(id ? {node:id} : {text:text.value})};
    shell.setBusy(true);
    try {
      const data = await hass.callWS<{rows:PlacementRow[];confirmation:string}>(body);
      if (generation !== sequence) return;
      picked.clear(); done.clear(); seen.clear(); rowParts.clear(); results.replaceChildren(); token = data.confirmation;
      console.debug("[ha_network_center] Previewed a declared placement: rows=%d", data.rows.length);
      const lines = text.value.split(/\r\n|[\r\n]/);
      for (const row of data.rows) {
        const label = document.createElement("label"), check = document.createElement("input");
        check.type = "checkbox"; check.disabled = row.status !== "matched";
        check.checked = !check.disabled;
        if (row.node && row.seen) seen.set(row.node, row.seen);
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
        const controls: (HTMLInputElement | HTMLSelectElement)[] = [check];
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
          controls.push(own);
        }
        if (row.node && row.status === "matched") rowParts.set(row.node, {label, controls, detail});
        results.append(label);
      }
      if (!data.rows.length) shell.showBanner("info", labels.unknown, "");
      footer();
    } catch (error) {
      if (generation !== sequence) return;
      invalidate();
      console.warn("[ha_network_center] Declared placement preview failed: code=%s", requestErrorCode(error));
      shell.showBanner("warning", m.record.conflict_title, labels.failed);
    } finally {
      // Only the latest preview releases the window: an older answer leaves it to the newer one.
      if (generation === latest) shell.setBusy(false);
    }
  };
  shell.onClosed = () => { sequence++; window.clearTimeout(timer); shell.dialog.remove(); };
  footer();
  shell.show(root);
  if (target.value && (id || text.value.trim())) void preview();
}
