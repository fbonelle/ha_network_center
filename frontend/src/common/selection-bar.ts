// The bar of what several ticked lines of a list can do together. A wide panel shows its commands;
// a phone keeps one line, a cross that clears the selection, its count and one button that lists
// the same commands, each with a word on what it does.

/** A command of the selection, as the bar shows it and as the menu of a phone lists it. */
interface SelectionCommand {label: string; hint?: string; danger?: boolean; run: () => void}

class SelectionBar {
  private menu?: DialogShell;

  /** `root` is where the menu of a phone stands, over the page. */
  constructor(private messages: () => TopologyMessages, private language: () => string, private root: () => Node) {}

  /** The bar of the lines ticked now, by their names; `clear` unticks them. Without any it is drawn out of sight. */
  draw(names: string[], commands: SelectionCommand[], clear: () => void) {
    const m = this.messages(), w = m.workshop, language = this.language();
    const bar = document.createElement("div"), count = document.createElement("span"), wide = document.createElement("span");
    bar.className = "nc-selection-bar";
    bar.hidden = !names.length;
    count.textContent = fillText(pluralText(pluralForms(w, "selected"), language, names.length), {count: names.length.toLocaleString(language)});
    wide.className = "nc-selection-commands";
    wide.append(...commands.map(command => actionButton(command.label, command.danger ? "danger" : "secondary", command.run)),
      actionButton(w.clear, "quiet", clear));
    const cross = actionButton("✕", "quiet", clear);
    cross.classList.add("nc-selection-clear");
    cross.setAttribute("aria-label", w.clear);
    const actions = actionButton(m.selection.actions, "primary", () => this.list(names, commands, count.textContent ?? ""));
    actions.classList.add("nc-selection-actions");
    actions.setAttribute("aria-haspopup", "dialog");
    bar.append(cross, count, wide, actions);
    return bar;
  }

  /** What the selection can do, on a phone: the commands of the wide bar, the removal last and apart. */
  private list(names: string[], commands: SelectionCommand[], count: string) {
    const m = this.messages();
    const shell = this.menu ??= new DialogShell("selection-menu", m.record.close);
    shell.setHeader({icon: "mdi:checkbox-multiple-marked-outline", title: count, subtitle: firstNames(names, this.language())});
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
      entry.onclick = () => { shell.dialog.close(); command.run(); };
      list.append(entry);
    }
    shell.body.replaceChildren(list);
    shell.setActions([{label: m.placement.close, kind: "secondary", onClick: () => shell.requestClose()}]);
    shell.show(this.root());
  }
}
