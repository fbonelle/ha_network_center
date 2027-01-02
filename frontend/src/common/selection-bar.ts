// The bar of what several ticked lines of a list can do together. A wide panel shows its commands;
// a phone keeps one line, a cross that clears the selection, its count and one button that lists
// the same commands, each with a word on what it does. A search keeps the lines ticked before it:
// the bar counts those it hides, its count opens the whole selection, and a command that would
// reach a hidden line asks first which ones it is for.

/** A ticked line: its name, its address, and whether the search leaves it out of the list. */
interface SelectedLine {id: string; name: string; address?: string; hidden: boolean}

/**
 * A command of the selection, as the bar shows it and as the menu of a phone lists it. `ids` names
 * the ticked lines it concerns, all of them when left out; `run` is given those the reader meant.
 */
interface SelectionCommand {label: string; hint?: string; danger?: boolean; ids?: string[]; run: (ids: string[]) => void}

class SelectionBar {
  private menu?: DialogShell;
  private window?: DialogShell;

  /** `root` is where the windows of the selection stand, over the page. */
  constructor(private messages: () => TopologyMessages, private language: () => string, private root: () => Node) {}

  /** The bar of the lines ticked now; `keep` is given the lines that stay ticked. Without any it is drawn out of sight. */
  draw(lines: SelectedLine[], commands: SelectionCommand[], keep: (ids: string[]) => void) {
    const m = this.messages(), w = m.workshop, clear = () => keep([]);
    const bar = document.createElement("div"), count = document.createElement("span"), wide = document.createElement("span");
    bar.className = "nc-selection-bar";
    bar.hidden = !lines.length;
    const review = document.createElement("button");
    review.type = "button";
    review.className = "nc-link";
    review.textContent = this.count(lines);
    review.dataset.kept = "selection";
    review.setAttribute("aria-label", m.selection.review + ": " + this.count(lines));
    review.setAttribute("aria-haspopup", "dialog");
    review.onclick = () => this.review(lines, keep);
    count.append(review);
    wide.className = "nc-selection-commands";
    wide.append(...commands.map(command => actionButton(command.label, command.danger ? "danger" : "secondary", () => this.ask(command, lines))),
      actionButton(w.clear, "quiet", clear));
    const cross = actionButton("✕", "quiet", clear);
    cross.classList.add("nc-selection-clear");
    cross.setAttribute("aria-label", w.clear);
    const actions = actionButton(m.selection.actions, "primary", () => this.list(lines, commands));
    actions.classList.add("nc-selection-actions");
    actions.setAttribute("aria-haspopup", "dialog");
    bar.append(cross, count, wide, actions);
    return bar;
  }

  private plural(forms: PluralForms, count: number) {
    return fillText(pluralText(forms, this.language(), count), {count: count.toLocaleString(this.language())});
  }

  /** How many lines are ticked, and how many of them the search hides. */
  private count(lines: SelectedLine[]) {
    const m = this.messages(), hidden = lines.filter(line => line.hidden).length;
    return [this.plural(pluralForms(m.workshop, "selected"), lines.length), hidden ? this.plural(pluralForms(m.selection, "hidden"), hidden) : ""]
      .filter(Boolean).join(" · ");
  }

  /** Runs a command on the lines it concerns. When the search hides one of them, the reader says first which ones are meant. */
  private ask(command: SelectionCommand, lines: SelectedLine[]) {
    const s = this.messages().selection, language = this.language();
    const concerned = command.ids ? lines.filter(line => command.ids!.includes(line.id)) : lines;
    const hidden = concerned.filter(line => line.hidden), shown = concerned.filter(line => !line.hidden);
    if (!hidden.length) {
      command.run(shown.map(line => line.id));
      return;
    }
    const shell = this.open("mdi:eye-off-outline", command.label.replace(/…$/, ""), this.count(concerned));
    const list = document.createElement("ul");
    list.className = "nc-selection-hidden";
    list.append(...hidden.map(line => {
      const item = document.createElement("li");
      item.append(...this.named(line));
      return item;
    }));
    shell.body.replaceChildren(this.hiddenNote(hidden.length), list);
    const run = (meant: SelectedLine[]) => {
      console.debug("[ha_network_center] Selection command: meant=%d, hidden=%d", meant.length, hidden.length);
      shell.dialog.close();
      command.run(meant.map(line => line.id));
    };
    const label = (text: string, count: number) => fillText(text, {count: count.toLocaleString(language)});
    shell.setActions([{label: this.messages().placement.close, kind: "secondary", onClick: () => shell.requestClose()},
      {label: label(s.every, concerned.length), kind: "secondary", onClick: () => run(concerned)},
      ...(shown.length ? [{label: label(s.only_shown, shown.length), kind: "primary" as const, onClick: () => run(shown)}] : [])]);
    shell.show(this.root());
  }

  /** Every ticked line, those the search hides included, each free to be unticked. */
  private review(lines: SelectedLine[], keep: (ids: string[]) => void) {
    const m = this.messages(), s = m.selection, kept = new Set(lines.map(line => line.id));
    const shell = this.open("mdi:checkbox-multiple-marked-outline", s.review, this.count(lines));
    const hint = document.createElement("p");
    hint.className = "nc-field-help";
    hint.textContent = s.review_hint;
    const now = () => lines.filter(line => kept.has(line.id));
    const box = (line: SelectedLine) => {
      const item = document.createElement("li"), label = document.createElement("label"), tick = document.createElement("input");
      tick.type = "checkbox";
      tick.checked = true;
      tick.onchange = () => {
        if (tick.checked) kept.add(line.id); else kept.delete(line.id);
        keep([...kept]);
        shell.setHeader({icon: "mdi:checkbox-multiple-marked-outline", title: s.review, subtitle: this.count(now())});
      };
      label.append(tick, ...this.named(line));
      item.append(label);
      return item;
    };
    const boxes = (group: SelectedLine[]) => {
      const list = document.createElement("ul");
      list.className = "nc-stale-list";
      list.append(...group.map(box));
      return list;
    };
    const shown = lines.filter(line => !line.hidden), hidden = lines.filter(line => line.hidden);
    shell.body.replaceChildren(hint, ...(shown.length ? [boxes(shown)] : []), ...(hidden.length ? [this.hiddenNote(hidden.length), boxes(hidden)] : []));
    shell.setActions([{label: m.placement.close, kind: "secondary", onClick: () => shell.requestClose()},
      ...(hidden.length ? [{label: s.keep_shown, kind: "primary" as const, onClick: () => {
        shell.dialog.close();
        keep(shown.filter(line => kept.has(line.id)).map(line => line.id));
      }}] : [])]);
    shell.show(this.root());
  }

  private hiddenNote(count: number) {
    const note = document.createElement("p");
    note.textContent = this.plural(pluralForms(this.messages().selection, "hidden_note"), count);
    return note;
  }

  /** A line by its name, then its address unless it is named by it. */
  private named(line: SelectedLine) {
    const name = document.createElement("span"), address = document.createElement("small");
    name.textContent = listedName(line.name);
    address.textContent = line.address ?? "";
    return line.address && line.address !== name.textContent ? [name, address] : [name];
  }

  private open(icon: string, title: string, subtitle: string) {
    const shell = this.window ??= new DialogShell("selection-window", this.messages().record.close);
    shell.setHeader({icon, title, subtitle});
    return shell;
  }

  /** What the selection can do, on a phone: the commands of the wide bar, the removal last and apart. */
  private list(lines: SelectedLine[], commands: SelectionCommand[]) {
    const m = this.messages();
    const shell = this.menu ??= new DialogShell("selection-menu", m.record.close);
    shell.setHeader({icon: "mdi:checkbox-multiple-marked-outline", title: this.count(lines), subtitle: firstNames(lines.map(line => line.name), this.language())});
    const list = document.createElement("div");
    list.className = "nc-menu-list";
    for (const command of commands) {
      // A choice closes the menu, then runs.
      const entry = document.createElement("button"), name = document.createElement("span"), hint = document.createElement("small");
      entry.type = "button";
      entry.className = "nc-menu-item nc-menu-rich";
      entry.toggleAttribute("data-danger", !!command.danger);
      name.textContent = command.label;
      hint.textContent = command.hint ?? "";
      entry.append(name, ...(command.hint ? [hint] : []));
      entry.onclick = () => { shell.dialog.close(); this.ask(command, lines); };
      list.append(entry);
    }
    shell.body.replaceChildren(list);
    shell.setActions([{label: m.placement.close, kind: "secondary", onClick: () => shell.requestClose()}]);
    shell.show(this.root());
  }
}
