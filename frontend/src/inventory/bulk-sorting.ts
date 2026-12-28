// One answer for several new devices, ticked in the devices to sort: add them all with one
// tracking, associate them all with one configured equipment, or ignore them all. Each device is
// still a decision of its own, sent with the inventory read after the one before: what could not
// be saved stays ticked, and the reader is told how many were.

class BulkSorting {
  private shell?: DialogShell;
  private icon = "";
  private title = "";

  /** `answered` unticks a device once its answer is saved. */
  constructor(private host: InventoryRecordHost, private root: () => Node, private answered: (key: string) => void) {}

  /** Adds them to the network, observed unless the reader chooses to supervise them. */
  add(rows: InventoryRow[]) {
    const m = this.host.messages();
    if (!m || !rows.length) return;
    const r = m.record, shell = this.open("mdi:plus-network-outline", r.add, rows);
    let policy: "supervise" | "observe" = "observe";
    const effects = {supervise: r.supervise_effect, observe: r.observe_effect};
    const field = document.createElement("div"), title = document.createElement("span"), effect = document.createElement("p");
    field.className = "nc-field";
    title.className = "nc-section-title";
    title.textContent = r.tracking;
    effect.className = "nc-field-help";
    effect.textContent = effects[policy];
    field.append(title, shellSegmented(r.tracking, [{value: "supervise", label: m.inventory.supervise}, {value: "observe", label: r.observe_short}], policy,
      value => { policy = value as typeof policy; effect.textContent = effects[policy]; }), effect);
    shell.body.replaceChildren(field);
    this.actions(shell, {label: r.add, kind: "primary", onClick: () => void this.answer(rows, row => ({key: row.key, policy, publish: [...row.publish]}),
      name => fillText(r.added, {name}), pluralForms(r, "added_many"), {}, shell)});
    shell.show(this.root());
  }

  /** Gives their addresses to one configured equipment, which keeps its name, its settings and its tracking. */
  associate(rows: InventoryRow[]) {
    const m = this.host.messages();
    if (!m || !rows.length) return;
    const r = m.record, shell = this.open("mdi:link-variant", r.associate, rows);
    const collator = new Intl.Collator(this.host.hass()?.language, {numeric: true});
    const candidates = this.host.rows().filter(row => row.node && row.policy !== "ignore").sort((x, y) => collator.compare(x.name, y.name));
    const select = document.createElement("select"), hint = document.createElement("p");
    select.add(new Option(r.choose, ""));
    // Two equipment of one name are told apart by their address.
    for (const other of candidates) select.add(new Option([other.name, inventoryAddress(other)].filter(Boolean).join(" · "), other.key));
    hint.className = "nc-field-help";
    hint.textContent = r.fate_associate_hint;
    shell.body.replaceChildren(shellField(r.associate_with, select), hint);
    const actions = () => {
      const target = candidates.find(row => row.key === select.value);
      this.actions(shell, {label: r.associate, kind: "primary", disabled: !target, onClick: () => { if (target) void this.answer(rows,
        row => ({key: row.key, target: target.key, policy: target.policy === "review" ? "observe" : target.policy, publish: []}),
        name => fillText(r.associated, {name, target: target.name}), pluralForms(r, "associated_many"), {target: target.name}, shell); }});
    };
    select.onchange = actions;
    actions();
    shell.show(this.root());
  }

  /**
   * Keeps them out of the network, under Ignored. Resolves with the code of a refusal of all of them,
   * or "partial" when some were saved. `quiet` leaves the outcome to the window that asked, but for
   * a partial one, which only this can tell.
   */
  ignore(rows: InventoryRow[], quiet = false) {
    const r = this.host.messages()!.record;
    return this.answer(rows, row => ({key: row.key, policy: "ignore", publish: []}), name => fillText(r.ignored_done, {name}), pluralForms(r, "ignored_many"), {},
      undefined, quiet);
  }

  private open(icon: string, title: string, rows: InventoryRow[]) {
    const m = this.host.messages()!, language = this.host.hass()?.language ?? "en";
    const shell = this.shell ??= new DialogShell("bulk-sorting", m.record.close);
    this.icon = icon;
    this.title = title;
    shell.setHeader({icon, title, subtitle: firstNames(rows.map(row => row.name), language)});
    shell.clearBanner();
    return shell;
  }

  private actions(shell: DialogShell, action: ShellAction) {
    shell.setActions([{label: this.host.messages()!.placement.close, kind: "secondary", onClick: () => shell.requestClose()}, action]);
  }

  /**
   * Sends the answer device by device, then tells what was saved, over the list or in the window
   * that still waits. A device answered leaves `rows`: asked again, the window sends the others only.
   */
  private async answer(rows: InventoryRow[], decision: (row: InventoryRow) => Record<string, unknown>, one: (name: string) => string,
                       many: PluralForms, values: Record<string, string>, shell?: DialogShell, quiet = false) {
    const r = this.host.messages()!.record, language = this.host.hass()?.language ?? "en";
    const total = rows.length, saved: string[] = [];
    let refused: string | undefined;
    shell?.clearBanner();
    shell?.setBusy(true);
    for (const row of [...rows]) {
      let code = await this.host.decide(decision(row));
      // Something else changed the inventory: it is read again, and the device asked once more.
      if (code === "inventory_changed" && await this.host.read()) code = await this.host.decide(decision(row));
      if (code === undefined) {
        saved.push(row.name);
        rows.splice(rows.indexOf(row), 1);
        this.answered(row.key);
        continue;
      }
      refused ??= code;
      // What is refused for one device alone leaves the others their chance; anything else would be the same for each.
      if (!["invalid_association", "invalid_topology", "existing_tracker"].includes(code)) break;
    }
    shell?.setBusy(false);
    const done = saved.length;
    console.info("[ha_network_center] Answered several new devices: devices=%d, saved=%d, code=%s", total, done, refused ?? "none");
    if (refused === undefined) {
      shell?.dialog.close();
      if (!quiet) this.host.told(done === 1 ? one(macLike(saved[0]) ? r.unidentified : saved[0])
        : fillText(pluralText(many, language, done), {count: done.toLocaleString(language), ...values}));
      return undefined;
    }
    const text = refused === "existing_tracker" ? r.existing_tracker_text : refused === "invalid_association" ? r.invalid_association_text
      : done ? "" : r.failed_text;
    const left = done ? fillText(r.some_left, {done: done.toLocaleString(language), total: total.toLocaleString(language)}) : r.conflict_title;
    if (shell) {
      // The window goes on with the devices that are left, named under its title.
      if (done) shell.setHeader({icon: this.icon, title: this.title, subtitle: firstNames(rows.map(row => row.name), language)});
      shell.showBanner("warning", left, text);
    } else if (done || !quiet) this.host.told([left, text].filter(Boolean).join(" "));
    return done ? "partial" : refused;
  }
}
