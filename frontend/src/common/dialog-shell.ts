// One shell for every dialog of the panel and the cards: a header with the icon of the
// subject, a readable name, one line of context and its status chips; a body that scrolls;
// a footer that always stays in view, with the navigation on the left and the actions on
// the right. Results of an action appear inside the dialog, above the footer, never behind
// it. Below 600 px the dialog becomes a bottom sheet with a handle.

type ShellTone = "info" | "positive" | "warning" | "critical" | "neutral";
interface ShellBanner {tone: ShellTone; title: string; text: string; action?: {label: string; onClick: () => void}}

interface ShellChip { text: string; tone?: ShellTone }

interface ShellAction {
  label: string;
  kind?: "primary" | "secondary" | "quiet" | "danger" | "destructive";
  onClick: () => void;
  disabled?: boolean;
  /** An icon placed after the label, such as the chevron of "Add, then next". */
  trailingIcon?: string;
}

interface ShellNavigation {
  /** "3 of 62", already worded in the reader's language. */
  position: string;
  /** "2 handled", or empty. */
  detail?: string;
  previousLabel: string;
  nextLabel: string;
  onPrevious?: () => void;
  onNext?: () => void;
}

/**
 * How a block of settings or a window saves what is changed in it: at once, or with its Save
 * button. The same label stands on the blocks of Configuration and under the title of a window.
 */
function saveModeLabel(mode: "now" | "staged" | "rule", text: string) {
  const label = document.createElement("span");
  label.className = "nc-save-mode";
  label.dataset.mode = mode;
  const mark = document.createElement("span");
  mark.setAttribute("aria-hidden", "true");
  mark.textContent = mode === "staged" ? "◷" : "✓";
  label.append(mark, text);
  return label;
}

/** What a surface holds that nothing saved yet. */
interface ShellDraft {
  /** Whether what is typed or chosen differs from what is saved: original values put back are no change. */
  changed: () => boolean;
  /** Gives it up. */
  discard?: () => void;
  /** Brings it into view before asking, when something else stands in its place. */
  reveal?: () => void;
  words: () => TopologyMessages["record"];
}

/**
 * Where settings are shown and saved: a body, a banner above it, and under it a short result,
 * what saving will do and the actions. A window is one, with a header and a way to close; a tab
 * of a record is one too, drawn in the place the record gives it.
 */
class ShellSurface {
  readonly body = document.createElement("div");
  protected readonly banner = document.createElement("div");
  protected readonly result = document.createElement("div");
  protected readonly effect = document.createElement("div");
  protected readonly footer = document.createElement("footer");
  protected readonly note = document.createElement("span");
  protected readonly actions = document.createElement("div");
  private resultTimer?: number;
  /** Given by what is edited here, so that leaving never loses it without an answer. */
  draft?: ShellDraft;
  // The question about unsaved changes is in the banner; where the reader was in the body before it.
  private asking = false;
  private place?: HTMLElement;
  // What the banner said before the question, which an answer brings back.
  private former?: {said: Node[]; tone?: string; role: string | null};

  /** `frame` holds the parts and says, while a save is under way, that the surface is busy. */
  constructor(readonly frame: HTMLElement) {
    this.body.className = "nc-dialog-body";
    this.banner.className = "nc-dialog-banner";
    this.banner.hidden = true;
    this.result.className = "nc-dialog-result";
    this.result.setAttribute("role", "status");
    this.result.hidden = true;
    this.effect.className = "nc-dialog-effect";
    this.effect.setAttribute("role", "status");
    this.effect.hidden = true;
    this.note.className = "nc-dialog-note";
    this.actions.className = "nc-dialog-actions";
    this.footer.className = "nc-dialog-footer";
    this.footer.append(this.note, this.actions);
    this.body.addEventListener("focusin", event => { if (event.target instanceof HTMLElement) this.place = event.target; });
    // The reader went on editing: an answer is always about what is there now, never about an earlier state.
    for (const type of ["input", "change", "click", "value-changed"]) this.body.addEventListener(type, () => this.withdraw());
  }

  /**
   * Goes on when nothing waits to be saved; else asks, each time, what becomes of it. Returns
   * whether it went on at once.
   */
  leave(onward: () => void) {
    if (this.frame.hasAttribute("aria-busy")) return false;
    if (!this.draft?.changed()) { onward(); return true; }
    this.draft.reveal?.();
    this.ask(this.draft.words(), () => { this.draft?.discard?.(); onward(); });
    return false;
  }

  /** Asks whether unsaved changes are given up; `onward` runs once they are. */
  ask(words: TopologyMessages["record"], onward: () => void) {
    const former = this.asking ? this.former : this.banner.hidden ? undefined
      : {said: [...this.banner.childNodes], tone: this.banner.dataset.tone, role: this.banner.getAttribute("role")};
    this.showBanner("warning", words.unsaved_title, words.unsaved_text,
      {label: words.keep_editing, onClick: () => {
        this.withdraw();
        (this.place?.isConnected ? this.place : this.body.querySelector<HTMLElement>(focusableControls))?.focus({preventScroll: true});
      }},
      {label: words.discard_changes, onClick: () => { this.withdraw(); onward(); }});
    this.asking = true;
    this.former = former;
    this.focusQuestion();
  }

  /** Whether the question stands in the banner: a page drawn again meanwhile leaves it there. */
  get questioned() { return this.asking; }

  /** Gives the focus to the answer that loses nothing. */
  focusQuestion() { if (this.asking) this.focusBanner(); }

  private withdraw() {
    if (!this.asking) return;
    const former = this.former;
    this.clearBanner();
    if (!former) return;
    this.banner.replaceChildren(...former.said);
    this.banner.dataset.tone = former.tone;
    this.banner.setAttribute("role", former.role ?? "status");
    this.banner.hidden = false;
  }

  /** The parts in the order they are read: the banner, the body, the result, the effect, the actions. */
  get parts() { return [this.banner, this.body, this.result, this.effect, this.footer]; }

  /** The actions of the footer, the primary one last. `note` is a short line before them. */
  setActions(actions: ShellAction[], note = "") {
    this.note.textContent = note;
    this.note.hidden = !note;
    // The actions are drawn again: one that had the focus hands it to its successor of the same
    // kind, or to the first that still answers, so a save never leaves the focus on nothing.
    const focused = (this.frame.getRootNode() as Document | ShadowRoot).activeElement;
    const kind = focused instanceof HTMLElement && this.actions.contains(focused) ? focused.dataset.kind ?? "" : null;
    this.actions.replaceChildren(...actions.map(action => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "nc-button";
      button.dataset.kind = action.kind ?? "secondary";
      button.textContent = action.label;
      if (action.trailingIcon) button.append(shellIcon(action.trailingIcon));
      button.disabled = !!action.disabled;
      // While a save is under way the actions are drawn as busy and answer nothing, so a second
      // press never sends the same answers twice.
      button.onclick = () => {
        if (this.frame.hasAttribute("aria-busy")) return;
        action.onClick();
      };
      return button;
    }));
    // Drawn again under a save, they stay drawn as busy until it ends.
    if (this.frame.hasAttribute("aria-busy")) this.setBusy(true);
    if (kind !== null) {
      const buttons = [...this.actions.querySelectorAll<HTMLButtonElement>("button")].filter(button => !button.disabled);
      (buttons.find(button => (button.dataset.kind ?? "") === kind) ?? buttons[0])?.focus({preventScroll: true});
    }
  }

  /** Gives the focus to the control the note of the footer is about, and ties the two until the next edit. */
  point(control: HTMLElement) {
    this.note.id ||= "nc-dialog-note-" + Math.random().toString(36).slice(2, 9);
    control.setAttribute("aria-invalid", "true");
    control.setAttribute("aria-describedby", this.note.id);
    const settle = () => {
      control.removeAttribute("aria-invalid");
      control.removeAttribute("aria-describedby");
      this.body.removeEventListener("input", settle);
      this.body.removeEventListener("change", settle);
    };
    this.body.addEventListener("input", settle);
    this.body.addEventListener("change", settle);
    control.scrollIntoView({block: "nearest", inline: "nearest"});
    control.focus({preventScroll: true});
  }

  /** A short result, kept for ten seconds, with an optional follow-up such as Undo. */
  showResult(text: string, follow?: {label: string; onClick: () => void}) {
    window.clearTimeout(this.resultTimer);
    const message = document.createElement("span");
    message.textContent = text;
    this.result.replaceChildren(shellIcon("mdi:check"), message);
    if (follow) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = follow.label;
      button.onclick = () => { this.result.hidden = true; follow.onClick(); };
      this.result.append(button);
    }
    this.result.hidden = false;
    this.resultTimer = window.setTimeout(() => { this.result.hidden = true; }, 10000);
  }

  /** The result is told no more: the surface closed, or shows something else. */
  clearResult() {
    window.clearTimeout(this.resultTimer);
    this.result.hidden = true;
  }

  /** A banner at the top of the body: nothing applied, a refused write, a failure. */
  showBanner(tone: ShellTone, title: string, text: string, ...commands: {label: string; onClick: () => void}[]) {
    this.asking = false;
    const heading = document.createElement("strong");
    heading.textContent = title;
    const detail = document.createElement("span");
    detail.textContent = text;
    this.banner.replaceChildren(heading, ...(text ? [detail] : []));
    for (const action of commands) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "nc-button";
      button.dataset.kind = "quiet";
      button.textContent = action.label;
      button.onclick = action.onClick;
      this.banner.append(button);
    }
    this.banner.dataset.tone = tone;
    this.banner.setAttribute("role", tone === "critical" || tone === "warning" ? "alert" : "status");
    this.banner.hidden = false;
  }

  clearBanner() { this.asking = false; this.former = undefined; this.banner.hidden = true; this.banner.replaceChildren(); }

  /** Gives the focus to the first answer the banner offers. */
  focusBanner() { this.banner.querySelector<HTMLElement>("button")?.focus({preventScroll: true}); }

  /** What saving will do, just above the actions; no block, nothing shown. */
  setEffect(blocks: HTMLElement[]) {
    this.effect.replaceChildren(...blocks);
    this.effect.hidden = !blocks.length;
  }

  setBusy(busy: boolean) {
    if (busy) this.withdraw();
    this.frame.toggleAttribute("aria-busy", busy);
    this.body.inert = busy;
    for (const button of this.actions.querySelectorAll("button")) {
      button.toggleAttribute("data-busy", busy);
      if (busy) button.setAttribute("aria-disabled", "true");
      else button.removeAttribute("aria-disabled");
    }
  }
}

/** The controls of a page the reader can reach, in their order. */
const shownControls = (root: Document | ShadowRoot) =>
  [...root.querySelectorAll<HTMLElement>(focusableControls)].filter(control => control.getClientRects().length > 0);

/** What has the focus, down to the view it stands in: each view of the panel is a root of its own. */
function focusedElement(): Element | null {
  let active = document.activeElement;
  while (active?.shadowRoot?.activeElement) active = active.shadowRoot.activeElement;
  return active;
}

/** A control of a page, by what names it: the page may be drawn again before the focus comes back to it. */
interface ControlMark {root: Document | ShadowRoot; element: HTMLElement; key: string; place: number; position: number}

/** What has the focus now, out of `aside`; nothing when the page itself has it. */
function markFocus(aside?: Node): ControlMark | undefined {
  const active = focusedElement() as HTMLElement | null, root = active?.getRootNode();
  if (!active || active === document.body || aside?.contains(active) || !(root instanceof ShadowRoot || root instanceof Document)) return undefined;
  const key = controlKey(active), controls: Element[] = shownControls(root);
  const alike = controls.filter(control => controlKey(control) === key);
  return {root, element: active, key, place: Math.max(0, alike.indexOf(active)), position: Math.max(0, controls.indexOf(active))};
}

/** The control that now stands for a marked one: itself, the one of its name at its place, else the one at its position when `nearest` asks for it. */
function markedControl(mark: ControlMark, nearest: boolean): HTMLElement | undefined {
  if (mark.element.isConnected && mark.element.getClientRects().length) return mark.element;
  const controls = shownControls(mark.root), alike = controls.filter(control => controlKey(control) === mark.key);
  return alike[mark.place] ?? alike[alike.length - 1] ?? (nearest ? controls[Math.min(mark.position, controls.length - 1)] : undefined);
}

class DialogShell extends ShellSurface {
  readonly dialog: HTMLDialogElement;
  private readonly header = document.createElement("header");
  private readonly icon = document.createElement("span");
  private readonly eyebrow = document.createElement("span");
  private readonly title = document.createElement("h2");
  private readonly subtitle = document.createElement("p");
  private readonly chips = document.createElement("span");
  // How the window saves what is changed in it, under its title; empty for a window that saves nothing.
  private readonly saveModeSlot = document.createElement("span");
  private readonly close = document.createElement("button");
  private readonly navigation = document.createElement("div");
  // The command the window was opened from, with what names it: the browser gives it the focus back
  // once the window closes, unless the page behind was drawn again meanwhile.
  private opener?: ControlMark;
  /** Runs once the dialog has closed, by its button, Escape or the code. */
  onClosed?: () => void;

  constructor(className: string, closeLabel: string) {
    super(document.createElement("dialog"));
    this.dialog = this.frame as HTMLDialogElement;
    this.dialog.className = "nc-dialog " + className;
    const handle = document.createElement("span");
    handle.className = "nc-dialog-handle";
    handle.setAttribute("aria-hidden", "true");
    this.icon.className = "nc-dialog-icon";
    this.icon.setAttribute("aria-hidden", "true");
    this.title.className = "nc-dialog-title";
    this.title.tabIndex = -1;
    this.title.id = "nc-dialog-title-" + Math.random().toString(36).slice(2, 9);
    this.dialog.setAttribute("aria-labelledby", this.title.id);
    this.subtitle.className = "nc-dialog-subtitle";
    this.chips.className = "nc-dialog-chips";
    const heading = document.createElement("div");
    heading.className = "nc-dialog-heading";
    const line = document.createElement("div");
    line.className = "nc-dialog-title-line";
    line.append(this.title, this.chips);
    this.eyebrow.className = "nc-dialog-eyebrow";
    this.eyebrow.hidden = true;
    this.saveModeSlot.className = "nc-dialog-save-mode";
    this.saveModeSlot.hidden = true;
    heading.append(this.eyebrow, line, this.subtitle, this.saveModeSlot);
    this.close.type = "button";
    this.close.className = "nc-dialog-close";
    this.close.setAttribute("aria-label", closeLabel);
    this.close.title = closeLabel;
    this.close.append(shellIcon("mdi:close"));
    this.close.onclick = () => this.requestClose();
    this.header.className = "nc-dialog-header";
    this.header.append(this.icon, heading, this.close);
    this.navigation.className = "nc-dialog-nav";
    this.footer.prepend(this.navigation);
    this.dialog.append(handle, this.header, ...this.parts);
    // Escape asks the same question as the close button.
    this.dialog.addEventListener("cancel", event => {
      event.preventDefault();
      this.requestClose();
    });
    this.dialog.addEventListener("close", () => {
      this.clearResult();
      const opener = this.opener;
      this.opener = undefined;
      this.onClosed?.();
      // The page behind was drawn again while the window was open, and its command with it: the one
      // that now stands for it takes the focus, else the one that stands at its place, unless closing
      // gave it to something else, so that the keyboard does not start again from the top of the page.
      // What had it in the window has it still, out of sight, until the page is drawn.
      const held = focusedElement();
      if (opener && !opener.element.isConnected && (!held || held === document.body || this.dialog.contains(held))) {
        markedControl(opener, true)?.focus({preventScroll: true});
      }
    });
  }

  get open() { return this.dialog.open; }

  /** `eyebrow` is a short line above the title: what the window is about, when the title is a name. */
  /** Says under the title how the window saves: at once, or with its Save button; nothing for an empty text. */
  setSaveMode(mode: "now" | "staged", text: string) {
    this.saveModeSlot.replaceChildren(...(text ? [saveModeLabel(mode, text)] : []));
    this.saveModeSlot.hidden = !text;
  }

  setHeader(header: {icon?: string; title: string; subtitle?: string; chips?: ShellChip[]; tone?: ShellTone; eyebrow?: string}) {
    this.eyebrow.textContent = header.eyebrow ?? "";
    this.eyebrow.hidden = !header.eyebrow;
    this.icon.replaceChildren(shellIcon(header.icon || "mdi:lan"));
    this.icon.dataset.tone = header.tone ?? "info";
    this.title.textContent = header.title;
    this.subtitle.textContent = header.subtitle ?? "";
    this.subtitle.hidden = !header.subtitle;
    this.chips.replaceChildren(...(header.chips ?? []).map(chip => {
      const element = document.createElement("span");
      element.className = "nc-chip";
      element.dataset.tone = chip.tone ?? "neutral";
      element.textContent = chip.text;
      return element;
    }));
  }

  setNavigation(navigation?: ShellNavigation) {
    this.navigation.replaceChildren();
    this.navigation.hidden = !navigation;
    if (!navigation) return;
    const step = (label: string, icon: string, action?: () => void) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "nc-icon-button";
      button.setAttribute("aria-label", label);
      button.title = label;
      button.disabled = !action;
      button.append(shellIcon(icon));
      if (action) button.onclick = action;
      return button;
    };
    const position = document.createElement("span");
    position.className = "nc-dialog-position";
    const count = document.createElement("span");
    count.textContent = navigation.position;
    position.append(count);
    if (navigation.detail) {
      const detail = document.createElement("small");
      detail.textContent = navigation.detail;
      position.append(detail);
    }
    this.navigation.append(step(navigation.previousLabel, "mdi:chevron-left", navigation.onPrevious), position,
      step(navigation.nextLabel, "mdi:chevron-right", navigation.onNext));
  }

  show(parent: Node) {
    if (!this.dialog.isConnected) parent.appendChild(this.dialog);
    if (this.dialog.open) return;
    this.opener = markFocus(this.dialog);
    this.dialog.showModal();
  }

  focusTitle() { this.title.focus({preventScroll: true}); }

  /** Closes as its own button does, then goes on: not while a save is under way, nor before unsaved changes got an answer. */
  requestClose(onward?: () => void) {
    this.leave(() => { this.dialog.close(); onward?.(); });
  }
}

/** A command drawn as those of a window are: its look follows its kind. */
function actionButton(label: string, kind: ShellAction["kind"], onClick: () => void) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "nc-button";
  button.dataset.kind = kind ?? "secondary";
  button.textContent = label;
  button.onclick = onClick;
  return button;
}

/** A Home Assistant icon element; the panel and the cards load them with the frontend. */
function shellIcon(name: string) {
  const icon = document.createElement("ha-icon");
  icon.setAttribute("icon", name);
  icon.setAttribute("aria-hidden", "true");
  return icon;
}

/** A field: label above, the control, then one line of help or of error. */
function shellField(label: string, control: HTMLElement, help = "", error = "") {
  const wrapper = document.createElement("div");
  wrapper.className = "nc-field";
  const id = control.id || "nc-field-" + Math.random().toString(36).slice(2, 9);
  control.id = id;
  const caption = document.createElement("label");
  caption.htmlFor = id;
  caption.textContent = label;
  wrapper.append(caption, control);
  const line = document.createElement("p");
  line.className = error ? "nc-field-error" : "nc-field-help";
  line.textContent = error || help;
  line.hidden = !(error || help);
  line.id = id + "-help";
  control.setAttribute("aria-describedby", line.id);
  if (error) control.setAttribute("aria-invalid", "true");
  wrapper.append(line);
  return wrapper;
}

/** A row with a title, its effect on a second line and a switch on the right. */
function shellSwitchRow(title: string, effect: string, checked: boolean, onChange: (value: boolean) => void,
  unavailable = "") {
  const row = document.createElement("div");
  row.className = "nc-switch-row";
  const text = document.createElement("span");
  text.className = "nc-switch-text";
  const name = document.createElement("span");
  name.textContent = title;
  const line = document.createElement("small");
  line.textContent = unavailable || effect;
  text.append(name, line);
  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "nc-switch";
  toggle.setAttribute("role", "switch");
  toggle.setAttribute("aria-label", title);
  toggle.setAttribute("aria-checked", String(checked && !unavailable));
  toggle.disabled = !!unavailable;
  toggle.onclick = () => {
    const value = toggle.getAttribute("aria-checked") !== "true";
    toggle.setAttribute("aria-checked", String(value));
    onChange(value);
  };
  row.toggleAttribute("data-unavailable", !!unavailable);
  row.append(text, toggle);
  return row;
}

/** A short exclusive choice drawn as segments; each option may carry a line of effect. */
function shellSegmented(label: string, options: {value: string; label: string; effect?: string; unavailable?: boolean}[],
  value: string, onChange: (value: string) => void) {
  const group = document.createElement("div");
  group.className = "nc-segmented";
  group.setAttribute("role", "radiogroup");
  group.setAttribute("aria-label", label);
  group.style.setProperty("--segments", String(options.length));
  const buttons = options.map(option => {
    const button = document.createElement("button");
    button.type = "button";
    button.setAttribute("role", "radio");
    button.dataset.value = option.value;
    const name = document.createElement("span");
    name.textContent = option.label;
    button.append(name);
    if (option.effect) {
      const effect = document.createElement("small");
      effect.textContent = option.effect;
      button.append(effect);
    }
    button.disabled = !!option.unavailable;
    button.onclick = () => select(option.value, true);
    return button;
  });
  const select = (chosen: string, notify: boolean) => {
    for (const button of buttons) {
      const selected = button.dataset.value === chosen;
      button.setAttribute("aria-checked", String(selected));
      button.tabIndex = selected ? 0 : -1;
    }
    if (notify) onChange(chosen);
  };
  // Arrow keys move the choice within the group, as for native radio buttons.
  group.addEventListener("keydown", event => {
    if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)) return;
    const enabled = buttons.filter(button => !button.disabled);
    const current = enabled.findIndex(button => button.getAttribute("aria-checked") === "true");
    const step = event.key === "ArrowLeft" || event.key === "ArrowUp" ? -1 : 1;
    const next = enabled[(current + step + enabled.length) % enabled.length];
    if (!next) return;
    event.preventDefault();
    select(next.dataset.value!, true);
    next.focus();
  });
  group.append(...buttons);
  select(value, false);
  return group;
}

/** A fold that opens over the page closes as a menu does: with a press elsewhere, or with Escape. */
function bindFoldAsMenu(fold: HTMLDetailsElement, asMenu: () => boolean) {
  const elsewhere = (event: Event) => { if (!event.composedPath().includes(fold)) fold.open = false; };
  fold.addEventListener("toggle", () => {
    if (fold.open && asMenu()) document.addEventListener("pointerdown", elsewhere, true);
    else document.removeEventListener("pointerdown", elsewhere, true);
  });
  fold.addEventListener("keydown", event => {
    if (event.key !== "Escape" || !fold.open || !asMenu()) return;
    event.stopPropagation();
    fold.open = false;
    fold.querySelector("summary")?.focus();
  });
}

const dialogShellStyles = `
  .nc-record-links {display:flex;flex-wrap:wrap;gap:8px;align-items:center}
  .nc-record-links .nc-link {min-height:24px;padding:0;border:0;background:transparent;font:inherit;font-size:var(--nc-font-m);font-weight:500;text-align:start;
    color:var(--lt-accent-ink,var(--topology-accent));text-decoration:underline;text-decoration-style:dotted;text-underline-offset:3px;cursor:pointer}
  .nc-record-links .nc-link:hover {text-decoration-style:solid}
  .nc-record-links .nc-link:focus-visible {outline:2px solid var(--primary-color);outline-offset:2px;border-radius:4px}
  .nc-dialog {box-sizing:border-box;width:min(45rem,calc(100vw - 2rem));max-height:min(92dvh,56rem);padding:0;display:none;
    flex-direction:column;overflow:hidden;color:var(--primary-text-color);background:var(--card-background-color,Canvas);
    border:1px solid var(--divider-color);border-radius:24px;box-shadow:0 24px 64px rgba(0,0,0,.35)}
  .nc-dialog[open] {display:flex}
  /* A band, note or help line without content stays out of the layout, whatever its own display. */
  .nc-dialog [hidden] {display:none!important}
  .nc-dialog::backdrop {background:rgba(0,0,0,.5)}
  .nc-dialog-handle {display:none}
  .nc-dialog-header {display:flex;align-items:flex-start;gap:16px;padding:24px 16px 16px 24px}
  .nc-dialog-icon {flex:none;width:48px;height:48px;border-radius:14px;display:flex;align-items:center;justify-content:center;
    color:var(--topology-accent);background:color-mix(in srgb,var(--topology-accent) 16%,var(--card-background-color,Canvas));--mdc-icon-size:24px}
  .nc-dialog-icon[data-tone=warning] {color:var(--topology-warning);background:color-mix(in srgb,var(--topology-warning) 16%,var(--card-background-color,Canvas))}
  .nc-dialog-icon[data-tone=critical] {color:var(--topology-critical);background:color-mix(in srgb,var(--topology-critical) 16%,var(--card-background-color,Canvas))}
  .nc-dialog-heading {flex:1;min-width:0;display:flex;flex-direction:column;gap:6px}
  .nc-dialog-title-line {display:flex;align-items:center;gap:8px;flex-wrap:wrap}
  .nc-dialog-eyebrow {font-size:var(--nc-font-s);line-height:16px;color:var(--secondary-text-color)}
  .nc-dialog-title {margin:0;font-size:var(--nc-font-xl);font-weight:500;line-height:28px;overflow-wrap:anywhere;outline:none}
  /* The record of a device to sort, or of an ignored one, reads like the record of an equipment: its name, then its state, its address and who sees it. */
  .inventory-record .nc-dialog-header {margin-bottom:20px;padding-bottom:16px;background:color-mix(in srgb,var(--primary-color) 6%,transparent)}
  .inventory-record .nc-dialog-icon {width:40px;height:40px;border-radius:12px}
  .inventory-record .nc-dialog-chips {flex-basis:100%}
  .inventory-record .nc-chip {overflow-wrap:anywhere}
  .inventory-record .nc-chip:not([data-tone=info],[data-tone=warning]) {background:none;box-shadow:inset 0 0 0 1px var(--divider-color)}
  .nc-seen-sources {display:grid;gap:4px}
  .nc-seen-sources p {margin:0;font-size:var(--nc-font-m);line-height:20px;overflow-wrap:anywhere}
  .nc-dialog-subtitle {margin:0;font-size:var(--nc-font-m);line-height:20px;color:var(--secondary-text-color);overflow-wrap:anywhere}
  .nc-dialog-chips {display:inline-flex;gap:6px;flex-wrap:wrap}
  .nc-dialog-save-mode {display:flex;margin-top:6px}
  .settings-window :is(.discovery-settings legend,.source-block) .nc-save-mode {display:none}
  :is(legend,h4,.nc-subtitle,.display-hint,.source-block > p) > .nc-save-mode {margin-inline-start:4px;vertical-align:middle;font-weight:500}
  .nc-save-mode {display:inline-flex;align-items:center;gap:4px;min-height:24px;padding:2px 10px;border-radius:999px;box-sizing:border-box;
    font-size:var(--nc-font-s,12px);font-weight:500;line-height:16px;color:var(--primary-text-color);border:1px solid var(--divider-color)}
  .nc-save-mode[data-mode=now],.nc-save-mode[data-mode=rule] {background:color-mix(in srgb,var(--success-color,#43a047) 14%,transparent);
    border-color:color-mix(in srgb,var(--success-color,#43a047) 45%,transparent)}
  .nc-save-mode[data-mode=staged] {background:color-mix(in srgb,var(--warning-color,#b17822) 14%,transparent);
    border-color:color-mix(in srgb,var(--warning-color,#b17822) 45%,transparent)}
  .nc-chip {font-size:var(--nc-font-s);font-weight:500;line-height:16px;padding:4px 10px;border-radius:999px;
    color:var(--primary-text-color);background:color-mix(in srgb,var(--primary-text-color) 10%,transparent)}
  .nc-chip[data-tone=info] {color:var(--lt-accent-ink,var(--topology-accent));background:color-mix(in srgb,var(--info-color,#039be5) 18%,transparent)}
  .nc-chip[data-tone=positive] {background:color-mix(in srgb,var(--topology-positive) 22%,transparent)}
  .nc-chip[data-tone=warning] {background:color-mix(in srgb,var(--topology-warning) 24%,transparent)}
  .nc-chip[data-tone=critical] {background:color-mix(in srgb,var(--topology-critical) 24%,transparent)}
  .nc-dialog-close,.nc-icon-button {flex:none;width:44px;height:44px;border:0;border-radius:12px;display:inline-flex;align-items:center;
    justify-content:center;color:inherit;background:transparent;cursor:pointer;--mdc-icon-size:20px}
  .nc-icon-button {background:color-mix(in srgb,var(--primary-text-color) 7%,transparent)}
  .nc-icon-button:disabled {opacity:.4;cursor:default}
  .nc-dialog-close:hover,.nc-icon-button:enabled:hover {background:color-mix(in srgb,var(--primary-text-color) 12%,transparent)}
  .nc-dialog-banner {margin:0 24px 16px;padding:14px 16px;border-radius:14px;display:flex;flex-direction:column;gap:6px;
    background:color-mix(in srgb,var(--topology-warning) 18%,var(--card-background-color,Canvas))}
  .nc-dialog-banner[data-tone=critical] {background:color-mix(in srgb,var(--topology-critical) 18%,var(--card-background-color,Canvas))}
  .nc-dialog-banner[data-tone=info] {background:color-mix(in srgb,var(--topology-accent) 12%,var(--card-background-color,Canvas))}
  .nc-dialog-banner strong {font-size:var(--nc-font-m);font-weight:500}
  .nc-dialog-banner span {font-size:var(--nc-font-m);line-height:20px}
  .nc-dialog-banner button {align-self:flex-start;text-align:start}
  .nc-dialog-body {flex:1;min-height:0;overflow:auto;overscroll-behavior:contain;padding:0 24px 24px;display:flex;flex-direction:column;gap:24px}
  .nc-dialog-body > :is(h3,legend) {margin:0}
  .nc-section-title {margin:0;font-size:var(--nc-font-l);font-weight:500;line-height:24px}
  .nc-dialog-result {margin:0 24px 16px;padding:12px 12px 12px 16px;border-radius:12px;display:flex;align-items:center;gap:12px;
    color:var(--card-background-color,Canvas);background:var(--primary-text-color);--mdc-icon-size:20px}
  .nc-dialog-effect {margin:0 24px 16px;display:grid;gap:8px;max-height:40%;overflow-y:auto;flex:none}
  .nc-effect {--tone:var(--topology-accent,var(--primary-color));display:grid;gap:6px;padding:12px 14px;border-radius:12px;
    border:1px solid color-mix(in srgb,var(--tone) 45%,transparent);background:color-mix(in srgb,var(--tone) 10%,var(--card-background-color,Canvas))}
  .nc-effect[data-tone=warning] {--tone:var(--topology-warning,var(--warning-color,#b17822))}
  .nc-effect strong {font-size:var(--nc-font-s);line-height:16px;font-weight:500;letter-spacing:.04em;text-transform:uppercase;
    color:color-mix(in srgb,var(--tone) 60%,var(--primary-text-color))}
  .nc-effect p {margin:0;font-size:var(--nc-font-m);line-height:22px;overflow-wrap:anywhere}
  .nc-effect p.nc-effect-more {font-size:var(--nc-font-s);line-height:18px;color:var(--secondary-text-color)}
  .nc-effect .status-pill {vertical-align:baseline}
  .nc-dialog-result span {flex:1;font-size:var(--nc-font-m);line-height:20px}
  .nc-dialog-result button {min-height:36px;border:0;border-radius:8px;padding:0 10px;font:inherit;font-weight:500;cursor:pointer;
    color:var(--card-background-color,Canvas);background:color-mix(in srgb,var(--card-background-color,Canvas) 18%,transparent)}
  /* Merge: the kept record outlined in the accent colour, the absorbed one plain. */
  .nc-merge-sides {display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
  .nc-merge-side {display:grid;gap:2px;padding:14px 16px;border:1px solid var(--divider-color);border-radius:16px;overflow-wrap:anywhere}
  .nc-merge-side[data-kept] {border:2px solid var(--primary-color)}
  .nc-merge-side[data-kept] > small:first-child {color:var(--primary-color)}
  .nc-merge-side strong {font-size:var(--nc-font-l);font-weight:500}
  .nc-merge-side small {color:var(--secondary-text-color);font-size:var(--nc-font-s)}
  .nc-merge-carried {margin:0;padding-inline-start:20px;display:grid;gap:4px;overflow-wrap:anywhere}
  .inventory-compare input[type=search] {box-sizing:border-box;width:100%;min-height:44px;padding:0 12px;border:1px solid var(--divider-color);
    border-radius:12px;font:inherit;color:inherit;background:transparent}
  @container (max-width:520px) {.nc-merge-sides {grid-template-columns:minmax(0,1fr)}}
  .nc-dialog :is(select,textarea) {box-sizing:border-box;width:100%;min-height:44px;padding:8px 12px;border:1px solid var(--divider-color);
    border-radius:12px;font:inherit;color:var(--primary-text-color);background:var(--card-background-color,Canvas)}
  .nc-dialog textarea {resize:vertical}
  /* The placement window: a pasted list read first, one answer for all, then one block per device. */
  .nc-waiting-paste {display:grid;gap:8px;padding:12px 16px;border-radius:16px;
    background:color-mix(in srgb,var(--primary-text-color) 5%,transparent)}
  .nc-waiting-read {display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px}
  .nc-waiting-read .nc-waiting-count {flex:1 1 12rem;min-width:0}
  .nc-waiting-unmatched summary {cursor:pointer;min-height:24px;font-size:var(--nc-font-s)}
  .nc-waiting-unmatched ul {margin:6px 0 0;padding-inline-start:18px;color:var(--secondary-text-color);font-size:var(--nc-font-s);
    overflow-wrap:anywhere}
  /* A device's block: what is known of it, then its choices. */
  .nc-waiting-client {display:grid;gap:8px;margin:0;padding:0;border:0;min-width:0}
  .nc-waiting-client + .nc-waiting-client {margin-top:16px}
  .nc-waiting-client legend {padding:0;font-size:var(--nc-font-l);font-weight:500;overflow-wrap:anywhere}
  :is(.nc-waiting-known,.nc-waiting-all-note,.nc-waiting-count) {margin:0;color:var(--secondary-text-color);font-size:var(--nc-font-s);overflow-wrap:anywhere}
  /* The devices linked to the access point asked about, above its choices. */
  .nc-ap-clients {display:grid;gap:2px;padding:12px 16px;border-radius:16px;overflow-wrap:anywhere;
    background:color-mix(in srgb,var(--primary-text-color) 5%,transparent)}
  .nc-ap-clients span {font-size:var(--nc-font-m);line-height:20px}
  .nc-ap-clients small {color:var(--secondary-text-color);font-size:var(--nc-font-s)}
  .nc-waiting-choice .nc-ap-effect {flex:1 1 100%;margin-inline-start:34px}
  .nc-waiting-pending {margin:0;color:var(--secondary-text-color);font-size:var(--nc-font-s)}
  /* What became of a device's answer once saved: the warning tone when it was refused. */
  .nc-waiting-outcome {margin:0;font-size:var(--nc-font-s);color:var(--secondary-text-color);overflow-wrap:anywhere}
  /* The text keeps the body colour for its contrast; the warning colour marks its edge. */
  .nc-waiting-outcome[data-tone="warning"] {color:var(--primary-text-color);font-weight:500;
    border-inline-start:3px solid var(--topology-warning,var(--warning-color,#b17822));padding-inline-start:8px}
  .nc-waiting-choices {display:grid;border:1px solid var(--divider-color);border-radius:16px;overflow:hidden}
  .nc-waiting-choice {display:flex;flex-wrap:wrap;align-items:center;gap:8px 14px;min-height:48px;padding:8px 16px;cursor:pointer;
    overflow-wrap:anywhere}
  .nc-waiting-choice + .nc-waiting-choice {border-top:1px solid var(--divider-color)}
  .nc-waiting-choice input {width:20px;height:20px;margin:0;flex:none;accent-color:var(--primary-color)}
  .nc-waiting-choice .nc-choice-text {flex:1;min-width:0;display:grid;gap:2px}
  .nc-waiting-choice small {color:var(--secondary-text-color);font-size:var(--nc-font-s)}
  .nc-dialog .nc-waiting-other {flex:1 1 100%;margin-inline-start:34px;width:calc(100% - 34px)}
  /* One answer for every device still without one, above their questions. */
  .nc-waiting-all {display:grid;gap:8px;justify-items:start;padding:12px 16px;border-radius:16px;
    background:var(--secondary-background-color)}
  .nc-waiting-all > strong {font-weight:500}
  .nc-waiting-all-selects {display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.6fr);gap:8px;width:100%}
  @container (max-width:520px) {.nc-waiting-all-selects {grid-template-columns:minmax(0,1fr)}}
  /* A previewed import: one line per record, its kind first. */
  .yaml-changes {display:grid;gap:4px;margin:8px 0;padding:0;list-style:none;max-height:40dvh;overflow:auto;overflow-wrap:anywhere}
  .yaml-changes li {display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 8px;font-size:var(--nc-font-m)}
  .yaml-changes li > span {min-width:6.5em;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .yaml-changes li[data-kind=removed] > span {color:color-mix(in srgb,var(--error-color,#b94444) 70%,var(--primary-text-color,#212121))}
  .yaml-changes small {flex-basis:100%;padding-inline-start:calc(6.5em + 8px);color:var(--secondary-text-color);font-size:var(--nc-font-s)}
  /* In its own window the list scrolls with the window. */
  .yaml-confirm .yaml-changes {max-height:none;overflow:visible}
  .yaml-confirm .yaml-changes li {display:list-item;margin-inline-start:20px;list-style:disc}
  /* The page toast: the same strip as a dialog result, fixed at the bottom of the view. */
  .nc-toast {position:fixed;z-index:8;inset-inline:16px;bottom:16px;margin-inline:auto;max-width:560px;padding:12px 12px 12px 16px;
    border-radius:12px;display:flex;align-items:center;gap:12px;color:var(--card-background-color,Canvas);
    background:var(--primary-text-color);box-shadow:0 6px 24px rgb(0 0 0 / 24%)}
  .nc-toast[hidden] {display:none}
  /* Over an open window: at the top, clear of the actions in its footer. */
  .nc-toast[data-over] {top:16px;bottom:auto;width:auto;border:0}
  .nc-toast span {flex:1;font-size:var(--nc-font-m);line-height:20px}
  .nc-toast button {min-height:36px;border:0;border-radius:8px;padding:0 10px;font:inherit;font-weight:500;cursor:pointer;
    color:var(--card-background-color,Canvas);background:color-mix(in srgb,var(--card-background-color,Canvas) 18%,transparent)}
  /* A menu of choices in a dialog: one 48 px row per choice. */
  .nc-menu-list {display:grid;gap:4px}
  .nc-menu-item {min-height:48px;padding:0 16px;border:1px solid var(--divider-color);border-radius:12px;text-align:start;
    font:inherit;font-size:var(--nc-font-m);color:var(--primary-text-color);background:transparent;cursor:pointer}
  a.nc-menu-item {display:flex;align-items:center;box-sizing:border-box;text-decoration:none}
  .nc-menu-item:hover {background:color-mix(in srgb,var(--primary-color) 8%,transparent)}
  .nc-menu-item:focus-visible,.nc-toast button:focus-visible {outline:2px solid var(--primary-color);outline-offset:2px}
  .nc-dialog-footer {display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:16px 24px;border-top:1px solid var(--divider-color);
    background:color-mix(in srgb,var(--primary-text-color) 3%,var(--card-background-color,Canvas))}
  /* A window that saves as it goes has no command: nothing stands under its body. */
  .nc-dialog-footer:not(:has(button)) {display:none}
  .nc-dialog-nav {display:flex;align-items:center;gap:8px}
  .nc-dialog-position {display:flex;flex-direction:column;align-items:center;min-width:88px;font-size:var(--nc-font-m);
    font-variant-numeric:tabular-nums}
  .nc-dialog-position small {font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .nc-dialog-note {flex:1;min-width:0;text-align:end;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .nc-dialog-note[hidden] + .nc-dialog-actions {margin-inline-start:auto}
  .nc-dialog-actions {display:flex;gap:8px;flex-wrap:wrap;justify-content:flex-end}
  .nc-button {min-height:44px;padding:0 20px;border:0;border-radius:12px;font:inherit;font-size:var(--nc-font-m);font-weight:500;
    display:inline-flex;align-items:center;justify-content:center;gap:8px;cursor:pointer;--mdc-icon-size:18px}
  .nc-button[data-kind=primary] {color:var(--nc-on-accent,var(--text-primary-color,#fff));background:var(--topology-accent)}
  .nc-button[data-kind=secondary] {color:inherit;background:color-mix(in srgb,var(--primary-text-color) 9%,transparent)}
  .nc-button[data-kind=quiet] {color:var(--lt-accent-ink,var(--topology-accent));background:transparent;padding:0 12px}
  /* The one action that cannot be undone, filled in the critical colour. */
  /* Darkened, so that its white text reads in every theme. */
  .nc-button[data-kind=destructive] {color:#fff;background:color-mix(in srgb,var(--topology-critical) 68%,#000)}
  /* The critical colour mixed with the body text: it reads at 4.5:1 on every theme. */
  .nc-button[data-kind=danger] {color:color-mix(in srgb,var(--topology-critical) 60%,var(--primary-text-color,CanvasText));background:transparent;padding:0 12px}
  .nc-button:disabled,.nc-button[data-busy] {opacity:.5;cursor:default}
  .nc-button:focus-visible,.nc-icon-button:focus-visible,.nc-dialog-close:focus-visible,.nc-switch:focus-visible,
    .nc-segmented button:focus-visible,.nc-choice:focus-within {outline:2px solid var(--topology-accent);outline-offset:2px}
  .nc-field {display:flex;flex-direction:column;gap:6px}
  .nc-field > label {font-size:var(--nc-font-m);font-weight:500;line-height:20px}
  .nc-field :is(select,input,textarea) {box-sizing:border-box;width:100%;min-height:48px;padding:0 14px;border:1px solid var(--divider-color);
    border-radius:12px;font:inherit;font-size:var(--nc-font-l);color:inherit;background:var(--card-background-color,Canvas)}
  .nc-field textarea {padding:12px 14px;min-height:120px}
  .nc-field :is(select,input,textarea):focus-visible {outline:2px solid var(--topology-accent);outline-offset:0;border-color:transparent}
  .nc-field [aria-invalid=true] {border:2px solid var(--topology-critical)}
  .nc-dialog-body input[type=checkbox][aria-invalid=true],.nc-dialog-body td [aria-invalid=true],.nc-radio-rate [aria-invalid=true] {outline:2px solid var(--topology-critical);outline-offset:2px}
  .nc-step-description {white-space:pre-line}
  .nc-field-help,.nc-field-error {margin:0;font-size:var(--nc-font-s);line-height:16px;color:var(--secondary-text-color)}
  .nc-field-error {color:color-mix(in srgb,var(--topology-critical) 60%,var(--primary-text-color,CanvasText))}
  .nc-switch-row {display:flex;align-items:center;gap:16px;padding:10px 0;border-bottom:1px solid var(--divider-color)}
  .nc-switch-row:last-child {border-bottom:0}
  .nc-switch-text {flex:1;min-width:0;display:flex;flex-direction:column;gap:2px;font-size:var(--nc-font-m);line-height:20px}
  .nc-switch-text small {font-size:var(--nc-font-s);line-height:16px;color:var(--secondary-text-color)}
  .nc-switch-row[data-unavailable] .nc-switch-text > span {color:var(--secondary-text-color)}
  .nc-switch {flex:none;position:relative;width:44px;height:28px;border:0;border-radius:14px;cursor:pointer;
    background:color-mix(in srgb,var(--primary-text-color) 22%,transparent)}
  .nc-switch::after {content:"";position:absolute;top:4px;inset-inline-start:4px;width:20px;height:20px;border-radius:10px;
    background:var(--card-background-color,Canvas);transition:inset-inline-start .15s}
  .nc-switch[aria-checked=true] {background:var(--topology-accent)}
  .nc-switch[aria-checked=true]::after {inset-inline-start:20px;background:var(--nc-on-accent,#fff)}
  .nc-switch:disabled {opacity:.45;cursor:default}
  .nc-segmented {display:grid;grid-template-columns:repeat(var(--segments,3),minmax(0,1fr));gap:4px;padding:4px;border-radius:14px;
    background:color-mix(in srgb,var(--primary-text-color) 6%,transparent)}
  .nc-segmented button {min-height:44px;padding:6px 8px;border:0;border-radius:10px;font:inherit;font-size:var(--nc-font-m);
    display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px;color:inherit;background:transparent;cursor:pointer}
  .nc-segmented button small {font-size:var(--nc-font-s);line-height:16px;color:color-mix(in srgb,var(--primary-text-color,CanvasText) 72%,transparent)}
  .nc-segmented button[aria-checked=true] {color:var(--nc-on-accent,#fff);background:var(--topology-accent)}
  .nc-segmented button[aria-checked=true] small {color:inherit}
  .nc-segmented button:disabled {opacity:.45;cursor:default}
  .nc-choices {margin:0;padding:0;border:0;display:flex;flex-direction:column;gap:8px}
  .nc-choices > legend {padding:0;margin-bottom:12px;font-size:var(--nc-font-l);font-weight:500;line-height:24px}
  .nc-choice {border:1px solid var(--divider-color);border-radius:16px}
  .nc-choice:has(> label input:checked) {border:2px solid var(--topology-accent);
    background:color-mix(in srgb,var(--topology-accent) 7%,var(--card-background-color,Canvas))}
  .nc-choice > label {display:flex;align-items:flex-start;gap:12px;padding:14px 16px;cursor:pointer}
  .nc-choice input[type=radio] {width:20px;height:20px;margin:2px 0 0;accent-color:var(--topology-accent);flex:none}
  /* Touch: check boxes and radio buttons keep a target of at least 24 px. */
  /* Ignored records offered for removal: one ticked line each. */
  .nc-stale-list {margin:0;padding:0;border:0;list-style:none;display:grid;gap:2px}
  .nc-stale-list label {display:flex;flex-wrap:wrap;align-items:center;gap:2px 10px;min-height:44px;cursor:pointer;overflow-wrap:anywhere}
  .nc-stale-list input {flex:none;width:20px;height:20px;accent-color:var(--topology-accent)}
  .nc-stale-list small {flex-basis:100%;padding-inline-start:30px;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  /* The ticked lines a search hides, named before a command reaches them. */
  .nc-selection-window .nc-dialog-body > p {margin:0}
  .nc-selection-hidden {margin:0;padding:0;border:0;list-style:none;display:grid;gap:8px;overflow-wrap:anywhere}
  .nc-selection-hidden li {display:grid}
  .nc-selection-hidden small {font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  /* The removal window: what goes, then each device below, indented by its level. */
  .nc-menu-item[data-danger] {margin-top:8px;color:color-mix(in srgb,var(--topology-critical) 65%,var(--primary-text-color))}
  .nc-dialog.nc-removal-window {width:min(36rem,calc(100vw - 2rem))}
  .nc-removal-window .nc-dialog-body {gap:18px}
  .nc-removal-window .nc-dialog-body > p {margin:0;font-size:var(--nc-font-m);line-height:20px}
  .nc-removal-window .nc-dialog-body > p a {display:inline-block;min-height:24px;line-height:24px;color:var(--lt-accent-ink,var(--topology-accent))}
  .nc-removal-part {display:grid;gap:8px}
  .nc-removal-part > h3 {margin:0}
  .nc-removal-goes {margin:0;border:0;padding:0;padding-inline-start:18px;display:grid;gap:4px;font-size:var(--nc-font-m);line-height:20px;overflow-wrap:anywhere}
  .nc-removal-list {margin:0;padding:0;list-style:none;border:1px solid var(--divider-color);border-radius:12px;max-height:16rem;overflow:auto;
    overscroll-behavior:contain}
  .nc-removal-list:focus-visible {outline:2px solid var(--topology-accent);outline-offset:2px}
  .nc-removal-list li {display:flex;flex-wrap:wrap;align-items:flex-start;gap:4px 10px;padding:8px 12px;padding-inline-start:calc(12px + var(--depth,0) * 20px)}
  .nc-removal-list li + li {border-top:1px solid var(--divider-color)}
  .nc-removal-list li > span:not(.nc-chip) {flex:1 1 9em;min-width:0;display:grid;font-size:var(--nc-font-m);line-height:20px;overflow-wrap:anywhere}
  .nc-removal-list small {font-size:var(--nc-font-s);line-height:16px;color:var(--secondary-text-color)}
  .nc-removal-dot {flex:none;width:8px;height:8px;margin-top:6px;border-radius:50%;background:var(--secondary-text-color)}
  .nc-removal-dot[data-status=online] {background:var(--topology-positive)}
  .nc-removal-dot:is([data-status=offline],[data-status=unreachable]) {background:var(--topology-critical)}
  .nc-removal-dot[data-status=unknown] {background:var(--topology-warning)}
  @media (max-width:600px) {
    .nc-removal-list {max-height:13rem}
    .nc-removal-list li {padding-inline-start:calc(12px + var(--depth,0) * 14px)}
    .nc-removal-window [data-waiting] {display:none}
  }
  /* Radios and networks of an access point: one card per radio, then a grid of names by radio. */
  .nc-dialog.nc-radio-window {width:min(72rem,calc(100vw - 2rem));max-height:min(92dvh,64rem)}
  .nc-radio-window .nc-dialog-body {container-type:inline-size}
  .nc-dialog:is(.nc-port-window,.nc-range-window) {width:min(40rem,calc(100vw - 2rem))}
  /* The choices of an agent's window stand in one frame, a line between two of them. */
  .agent-window .nc-assign-choices {gap:0;padding:0 14px;border:1px solid var(--divider-color);border-radius:12px}
  .agent-window .nc-assign-choices legend {float:inline-start;width:100%;box-sizing:border-box;padding:12px 0 4px;margin:0}
  .agent-window .nc-assign-choices label {clear:both;display:grid;grid-template-columns:auto minmax(0,1fr);padding:10px 0;box-sizing:border-box}
  .agent-window .nc-assign-choices small {grid-column:2;padding:0}
  .agent-window .nc-stale-list label {display:grid;grid-template-columns:auto minmax(0,1fr) auto;align-items:center;gap:2px 12px;min-height:40px;cursor:pointer}
  .agent-window .nc-stale-list small {padding:0;margin:0;font-size:var(--nc-font-s);color:var(--secondary-text-color);font-variant-numeric:tabular-nums}
  .agent-window .nc-assign-choices :is(label,select) + label {border-block-start:1px solid var(--divider-color)}
  .agent-window-facts {display:grid;gap:2px;margin:0 0 12px;padding:12px 14px;border-radius:12px;background:color-mix(in srgb,var(--primary-text-color,#212121) 6%,transparent);overflow-wrap:anywhere}
  .agent-window-facts :is(small,span) {font-size:var(--nc-font-s)}
  .agent-window-facts small {color:var(--secondary-text-color)}
  .agent-window-list {margin:0 0 8px 30px;min-height:40px;min-width:0;max-width:calc(100% - 30px);padding:4px 8px;font:inherit;color:var(--primary-text-color);
    background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:8px}
  :is(.agent-window-list,.agent-link-form,.agent-settings-group)[hidden] {display:none}
  .agent-settings-group {margin:0;padding:0 14px;border:1px solid var(--divider-color);border-radius:12px}
  .agent-settings-group > h4 {margin:0;padding:12px 0 4px;font-size:var(--nc-font-m);font-weight:500;line-height:20px}
  .agent-setting {display:grid;grid-template-columns:minmax(0,1fr) minmax(0,15.5rem);align-items:center;gap:6px 16px;padding:10px 0;overflow-wrap:anywhere}
  .agent-setting + :is(.agent-setting,.agent-loud-note) {border-block-start:1px solid var(--divider-color)}
  .agent-setting b {display:block;font-size:var(--nc-font-m);font-weight:400;line-height:20px}
  .agent-setting small {display:block;margin-top:2px;font-size:var(--nc-font-s);line-height:1.4;color:var(--secondary-text-color)}
  .agent-setting :is(select,input[type=text]) {box-sizing:border-box;width:100%;min-width:0;min-height:40px;margin:0;padding:4px 10px;font:inherit;font-size:var(--nc-font-m);
    color:var(--primary-text-color);background:var(--card-background-color,#fff);border:1px solid var(--divider-color);border-radius:8px}
  .agent-setting :is(select,input):focus-visible {outline:2px solid var(--topology-accent);outline-offset:0;border-color:transparent}
  .agent-setting-fixed {justify-self:end;font-size:var(--nc-font-m);color:var(--secondary-text-color)}
  .agent-setting + .agent-loud-note {margin:0 0 12px;padding:8px 12px;font-size:var(--nc-font-s);line-height:1.45;color:var(--primary-text-color);
    background:var(--lt-warning-bg,rgba(240,180,41,.14));border:1px solid color-mix(in srgb,var(--warning-color,#f0b429) 60%,transparent);border-radius:8px}
  .agent-link-form {display:grid;gap:14px}
  .agent-link-address {display:grid;grid-template-columns:minmax(0,1fr) 8rem;gap:12px}
  .agent-link-address label {display:grid;gap:6px;min-width:0}
  :is(.agent-link-address span,.agent-link-key > span) {font-size:var(--nc-font-s)}
  .agent-link-address input {box-sizing:border-box;width:100%;min-width:0;min-height:44px;padding:0 14px;font:inherit;color:var(--primary-text-color);
    background:transparent;border:1px solid var(--divider-color);border-radius:10px}
  .agent-link-key {display:grid;grid-template-columns:minmax(0,1fr);gap:6px}
  .agent-link-key small {color:var(--secondary-text-color);font-size:var(--nc-font-s)}
  .agent-link-secret {display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:4px 12px;min-height:44px;padding:0 14px;border:1px solid var(--divider-color);border-radius:10px;overflow-wrap:anywhere}
  .agent-link-note {display:flex;gap:12px;margin:0;padding:12px 14px;border-radius:12px;font-size:var(--nc-font-s);line-height:1.45;
    background:color-mix(in srgb,var(--primary-text-color,#212121) 6%,transparent)}
  .agent-link-note ha-icon {flex:none;--mdc-icon-size:20px;color:var(--success-color,#43a047)}
  @media (max-width:420px) {
    .agent-link-address {grid-template-columns:minmax(0,1fr)}
    .agent-window .nc-stale-list label {grid-template-columns:auto minmax(0,1fr)}
    .agent-setting {grid-template-columns:minmax(0,1fr)}
    .agent-setting-fixed {justify-self:start}
    .agent-window .nc-stale-list small {grid-column:2}
  }
  /* A new agent: what is given of it on one side, the steps that install it on the other, one under the other on a narrow window. */
  @media (min-width:601px) {.nc-dialog.agent-install-window {width:min(68rem,calc(100vw - 2rem));max-height:min(94dvh,60rem)}}
  .agent-install-window .nc-dialog-body {container-type:inline-size}
  .agent-install {display:grid;grid-template-columns:minmax(0,21rem) minmax(0,1fr);align-items:start;gap:24px}
  .agent-answers {display:grid;gap:14px;min-width:0}
  .agent-answers .nc-assign-choices {margin:0}
  .agent-answers .agent-link-address {grid-template-columns:minmax(0,1fr) min(6rem,30%)}
  .agent-field {display:grid;gap:6px;min-width:0}
  .agent-field > span {font-size:var(--nc-font-s)}
  .agent-install small {font-size:var(--nc-font-s);line-height:1.45;color:var(--secondary-text-color);overflow-wrap:anywhere}
  .agent-link-address + small {margin-top:-8px}
  .agent-field input {box-sizing:border-box;width:100%;min-width:0;min-height:44px;margin:0;padding:0 14px;font:inherit;color:var(--primary-text-color);
    background:transparent;border:1px solid var(--divider-color);border-radius:10px}
  .agent-install :is(input,pre):focus-visible {outline:2px solid var(--topology-accent);outline-offset:1px}
  .agent-listening {display:grid;gap:10px;padding:12px 14px;border:1px solid var(--divider-color);border-radius:12px}
  .agent-listening > label:first-child {display:grid;grid-template-columns:auto minmax(0,1fr);align-items:center;gap:2px 10px;cursor:pointer}
  .agent-listening input[type=checkbox] {width:20px;height:20px;margin:2px;accent-color:var(--topology-accent)}
  .agent-listening > label > small {grid-column:2}
  .agent-listening > .agent-field {margin-inline-start:34px}
  .agent-steps {display:grid;gap:18px;min-width:0;margin:0;padding:0;list-style:none;counter-reset:agent-step}
  .agent-steps > li {display:grid;grid-template-columns:28px minmax(0,1fr);gap:0 12px;counter-increment:agent-step}
  .agent-steps > li::before {content:counter(agent-step);display:grid;place-items:center;width:28px;height:28px;border-radius:50%;font-size:var(--nc-font-m);font-weight:500;
    color:var(--lt-accent-ink,var(--topology-accent));background:color-mix(in srgb,var(--topology-accent) 16%,transparent)}
  .agent-steps > li > div {display:grid;gap:8px;min-width:0}
  .agent-step-title {display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:4px 12px;min-height:28px}
  .agent-step-title h3 {margin:0;font-size:var(--nc-font-m);font-weight:500;line-height:20px;overflow-wrap:anywhere}
  .agent-steps :is(code,pre) {font-family:var(--ha-font-family-code,ui-monospace,monospace)}
  .agent-steps small code {color:var(--primary-text-color)}
  .agent-steps a {justify-self:start;display:inline-flex;align-items:center;min-height:32px;font-size:var(--nc-font-m);color:var(--lt-accent-ink,var(--topology-accent))}
  .agent-steps .agent-link-secret {flex-wrap:nowrap}
  .agent-steps .agent-link-secret output {flex:0 1 auto;min-width:0;overflow:hidden;white-space:nowrap}
  .agent-steps .agent-link-secret output[data-clear] {overflow-wrap:anywhere;white-space:normal}
  .agent-steps .agent-link-secret button {flex:none}
  .agent-file {box-sizing:border-box;margin:0;padding:12px 14px;overflow-x:auto;border:1px solid var(--divider-color);border-radius:12px;font-size:var(--nc-font-s);line-height:18px;
    background:color-mix(in srgb,var(--primary-text-color,#212121) 5%,transparent)}
  .agent-file i {font-style:normal;color:var(--secondary-text-color)}
  .agent-file b {font-weight:600;color:var(--lt-accent-ink,var(--topology-accent))}
  .agent-command:disabled {opacity:.5;cursor:default;text-decoration:none}
  @container (max-width:720px) {
    .agent-install {grid-template-columns:minmax(0,1fr)}
    .agent-steps > li > div > :not(.agent-step-title) {margin-inline-start:-40px}
  }
  .nc-assign-choices {display:grid;gap:2px;margin:0 0 12px;padding:0;border:0}
  .nc-assign-choices legend {padding:0;margin-block-end:4px;font-weight:500}
  .nc-assign-choices label {display:flex;flex-wrap:wrap;align-items:center;gap:2px 10px;min-height:44px;cursor:pointer}
  .nc-assign-choices input {flex:none;width:20px;height:20px;margin:0;accent-color:var(--topology-accent)}
  .nc-assign-choices small {flex-basis:100%;padding-inline-start:30px;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .nc-plan-window .plan-findings {margin-block-end:16px}
  .nc-range-row {display:flex;align-items:flex-end;gap:12px;margin-block-end:8px}
  .nc-range-row .nc-port-field {flex:1 1 0;min-width:0}
  .nc-range-list {display:flex;flex-direction:column;align-items:flex-start}
  .nc-range-list .nc-range-row {align-self:stretch}
  /* A column is never wider than the window, however large the text. */
  .nc-port-fields {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(13rem,100%),1fr));gap:12px}
  .nc-port-field,.nc-port-assignment {display:flex;flex-direction:column;gap:4px;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .nc-port-assignments {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(13rem,100%),1fr));gap:12px}
  .nc-port-assignment > span {overflow-wrap:anywhere}
  .nc-port-heading {margin:8px 0 0;font-size:var(--nc-font-m);font-weight:500}
  :is(.nc-port-window,.nc-range-window) :is(select,input[type=text]) {box-sizing:border-box;width:100%;min-height:40px;padding:0 10px;border:1px solid var(--divider-color);
    border-radius:10px;font:inherit;color:var(--primary-text-color);background:var(--card-background-color)}
  :is(.nc-port-window,.nc-range-window) :is(select,input):focus-visible {outline:2px solid var(--topology-accent);outline-offset:0;border-color:transparent}
  .nc-radio-section {display:flex;flex-direction:column;gap:8px;min-width:0}
  .nc-radio-section > .nc-button {align-self:flex-start}
  .nc-radio-cards {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(15rem,100%),1fr));gap:12px}
  .nc-radio-card {display:flex;flex-direction:column;gap:8px;padding:12px 14px;border:1px solid var(--divider-color);border-radius:16px;min-width:0}
  .nc-radio-heard {display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:4px 8px}
  .nc-radio-heard p {margin:0;flex:1 1 12rem}
  .nc-radio-card-head {display:flex;align-items:center;gap:8px;min-height:40px;font-size:var(--nc-font-l)}
  .nc-radio-card-head strong {flex:1;min-width:0;font-weight:500}
  .nc-radio-card-head small {font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  /* A choice goes under its name when one line cannot hold both. */
  .nc-radio-field {display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:4px 12px;min-width:0;font-size:var(--nc-font-m);
    color:var(--secondary-text-color)}
  :is(.nc-radio-window,.nc-networks-window) :is(select,input[type=text]) {box-sizing:border-box;min-height:40px;padding:0 10px;border:1px solid var(--divider-color);
    border-radius:10px;font:inherit;font-size:var(--nc-font-m);color:var(--primary-text-color);background:var(--card-background-color,Canvas)}
  :is(.nc-radio-window,.nc-networks-window) :is(select,input):focus-visible {outline:2px solid var(--topology-accent);outline-offset:0;border-color:transparent}
  .nc-radio-field select {width:9.5rem;max-width:100%}
  .nc-networks-window .nc-radio-field :is(select,input) {width:15rem;max-width:100%}
  .nc-networks-window .nc-network-card {display:flex;flex-direction:column;gap:10px;min-width:0;margin:0}
  .nc-network-card .nc-network-apart {margin:0}
  .nc-network-card .nc-section-title {overflow-wrap:anywhere}
  .nc-network-fields {display:flex;flex-direction:column;gap:8px}
  .nc-network-said {margin:0;padding:8px 12px;border-inline-start:3px solid var(--warning-color,#b17822);font-size:var(--nc-font-s);line-height:18px;
    color:var(--primary-text-color);overflow-wrap:anywhere}
  .nc-network-apart > summary {min-height:32px;display:flex;align-items:center;cursor:pointer;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .nc-network-tick {display:flex;align-items:center;gap:10px;min-height:36px;font-size:var(--nc-font-m);cursor:pointer}
  .nc-network-tick input {width:20px;height:20px;margin:0;flex:none;accent-color:var(--topology-accent)}
  .nc-network-tick span {min-width:0;overflow-wrap:anywhere}
  .nc-radio-uses {display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px}
  .nc-radio-grid td.nc-radio-use {font-size:var(--nc-font-m);line-height:40px;overflow-wrap:anywhere}
  .nc-radio-rate {display:flex;flex-wrap:wrap;align-items:center;gap:6px;min-width:0}
  .nc-radio-rate input {width:min(7.5rem,100%);text-align:end}
  .nc-radio-grid-box {overflow-x:auto}
  .nc-radio-grid {width:100%;border-collapse:separate;border-spacing:0;border:1px solid var(--divider-color);border-radius:16px;overflow:hidden}
  .nc-radio-grid .nc-icon-button:focus-visible {outline-offset:-2px}
  .nc-radio-grid th {padding:8px 10px;text-align:start;font-size:var(--nc-font-s);font-weight:500;color:var(--secondary-text-color);
    background:color-mix(in srgb,var(--primary-text-color) 5%,transparent)}
  .nc-radio-grid td {padding:8px 10px;border-top:1px solid var(--divider-color);vertical-align:top}
  .nc-radio-grid td:first-child input {width:100%;min-width:min(8rem,100%)}
  .nc-radio-grid td:last-child {width:44px;padding-inline:0}
  .nc-radio-grid td select {min-width:min(11rem,100%);max-width:100%}
  .nc-radio-cell {display:flex;align-items:center;gap:8px;min-height:40px;font-size:var(--nc-font-m)}
  .nc-radio-cell input {width:20px;height:20px;accent-color:var(--topology-accent)}
  .nc-radio-cell-band {display:none}
  .nc-radio-bssid {width:100%;min-width:min(9rem,100%);font-family:var(--ha-font-family-code,ui-monospace,monospace);font-size:var(--nc-font-s)!important}
  .nc-radio-grid [data-proposed] :is(input[type=text],select) {border-style:dashed;border-color:var(--topology-accent)}
  .nc-radio-place {display:flex;flex-wrap:wrap;gap:12px 24px}
  .nc-radio-place select {width:13rem;max-width:100%}
  .nc-radio-proposals {display:flex;flex-direction:column;gap:8px;padding:12px 16px;border:1px dashed var(--topology-accent);border-radius:16px;
    background:color-mix(in srgb,var(--topology-accent) 8%,transparent)}
  .nc-radio-proposals p {margin:0;font-size:var(--nc-font-m);line-height:20px}
  .nc-radio-proposals ul {margin:0;padding:0;list-style:none;display:flex;flex-direction:column;gap:4px}
  /* The network and its BSSID may break anywhere; the action keeps its word whole and goes under them when the line is short. */
  .nc-radio-proposals li {display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:4px 12px;font-size:var(--nc-font-m)}
  .nc-radio-proposals li > :first-child {flex:1 1 10rem;min-width:0;overflow-wrap:anywhere}
  .nc-radio-refusals {border-style:solid;border-color:var(--divider-color);color:var(--secondary-text-color)}
  .nc-radio-proposals li > .nc-button {flex:none}
  .nc-radio-proposals > .nc-button {align-self:flex-start}
  @container (max-width:640px) {
    /* Each network becomes a block: its name, one line per radio, its purpose. */
    .nc-radio-grid,.nc-radio-grid tbody,.nc-radio-grid tr,.nc-radio-grid td {display:block}
    .nc-radio-grid thead {display:none}
    .nc-radio-grid {border:0;border-radius:0;overflow:visible}
    .nc-radio-grid tr {position:relative;margin-bottom:12px;padding:10px 12px;border:1px solid var(--divider-color);border-radius:16px}
    .nc-radio-grid tr[data-proposed] {border-style:dashed;border-color:var(--topology-accent)}
    .nc-radio-grid td {padding:4px 0;border:0}
    .nc-radio-grid td:first-child {padding-inline-end:44px}
    .nc-radio-grid td:last-child {position:absolute;top:8px;inset-inline-end:4px;width:auto}
    .nc-radio-cell-band {display:inline}
    .nc-radio-grid td[data-label]:not(:has(.nc-radio-cell))::before {content:attr(data-label);display:block;font-size:var(--nc-font-s);
      color:var(--secondary-text-color)}
    .nc-radio-field select,.nc-radio-place select {width:auto;flex:1;min-width:0}
    .nc-networks-window .nc-radio-field :is(select,input) {width:auto;flex:1 1 12rem;min-width:0}
    .nc-radio-grid td.nc-radio-use {line-height:20px}
    .nc-radio-place label {flex:1 1 100%}
  }
  @media (pointer:coarse),(max-width:600px) {
    input:is([type=checkbox]:not([role=switch]),[type=radio]) {min-width:24px;min-height:24px}
  }
  .nc-choice-text {display:flex;flex-direction:column;gap:2px}
  .nc-choice-text :is(span,strong) {font-size:var(--nc-font-m);font-weight:500;line-height:20px}
  .nc-choice-text small {font-size:var(--nc-font-s);line-height:16px;color:var(--secondary-text-color)}
  .nc-choice-detail {padding:0 16px 16px 48px;display:flex;flex-direction:column;gap:16px}
  .nc-subtitle {font-size:var(--nc-font-s);font-weight:500;line-height:16px;color:var(--secondary-text-color)}
  .nc-fold {border:1px solid var(--divider-color);border-radius:12px}
  .nc-fold > summary {min-height:48px;padding:0 16px;display:flex;align-items:center;gap:12px;cursor:pointer;list-style:none;
    font-size:var(--nc-font-m)}
  .nc-fold > summary::-webkit-details-marker {display:none}
  .nc-fold > summary small {margin-inline-start:auto;font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .nc-fold > summary::after {content:"";width:8px;height:8px;border:solid var(--secondary-text-color);border-width:0 2px 2px 0;
    transform:rotate(45deg) translateY(-2px);flex:none}
  .nc-fold[open] > summary::after {transform:rotate(-135deg)}
  .nc-fold > :not(summary) {margin:0 16px 16px}
  .nc-evidence {flex:none;border:1px solid var(--divider-color);border-radius:16px;overflow:hidden}
  .nc-evidence-sides {display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}
  .nc-evidence-sides > div {padding:14px 16px;display:flex;flex-direction:column;gap:4px;
    background:color-mix(in srgb,var(--primary-text-color) 5%,var(--card-background-color,Canvas))}
  .nc-evidence-sides > div + div {border-inline-start:1px solid var(--divider-color)}
  .nc-evidence-sides small {font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .nc-evidence-sides strong {font-size:var(--nc-font-l);font-weight:500}
  .nc-evidence-row {display:flex;align-items:center;gap:12px;padding:12px 16px;border-top:1px solid var(--divider-color);font-size:var(--nc-font-m)}
  .nc-evidence-row span:first-of-type {flex:1}
  .nc-evidence-row :last-child {color:var(--secondary-text-color);font-variant-numeric:tabular-nums}
  .nc-evidence-row ha-icon {--mdc-icon-size:18px;color:var(--topology-positive)}
  .nc-evidence-row[data-match=false] ha-icon {color:var(--secondary-text-color)}
  .nc-consequences {display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin:0;
    font-size:var(--nc-font-s);line-height:16px;color:var(--secondary-text-color)}
  .nc-consequences strong {color:var(--primary-text-color);font-weight:500}
  .nc-report-row {display:flex;align-items:center;gap:12px;padding:10px 0;border-bottom:1px solid var(--divider-color)}
  .nc-report-row:last-child {border-bottom:0}
  .nc-report-row > span {flex:1;min-width:0;display:flex;flex-direction:column;gap:2px;font-size:var(--nc-font-m)}
  .nc-report-row small {font-size:var(--nc-font-s);color:var(--secondary-text-color)}
  .nc-separation {margin-top:10px;padding:14px 16px;border:1px solid var(--divider-color);border-radius:12px;font-size:var(--nc-font-m)}
  .nc-separation strong {font-weight:500}
  .nc-separation p {margin:4px 0 0;font-size:var(--nc-font-s);line-height:18px;color:var(--secondary-text-color);overflow-wrap:anywhere}
  .nc-separation > div {display:flex;flex-wrap:wrap;gap:8px;justify-content:flex-end;margin-top:12px}
  @media (max-width:600px) {
    .nc-dialog {margin:auto 0 0;width:100vw;max-width:100vw;max-height:92dvh;border-radius:24px 24px 0 0;border-bottom:0}
    .nc-dialog-handle {display:block;align-self:center;width:36px;height:4px;margin:10px 0 0;border-radius:2px;
      background:color-mix(in srgb,var(--primary-text-color) 30%,transparent)}
    .nc-dialog-header {padding:12px 8px 12px 16px;gap:12px}
    .nc-dialog-icon {width:40px;height:40px;border-radius:12px;--mdc-icon-size:20px}
    .nc-dialog-title {font-size:var(--nc-font-l);line-height:24px}
    .nc-dialog-body {padding:4px 16px 16px;gap:20px}
    .nc-dialog-banner,.nc-dialog-result,.nc-dialog-effect {margin-inline:16px}
    .nc-dialog-footer {padding:12px 16px calc(12px + env(safe-area-inset-bottom))}
    .nc-dialog:not(:has(.nc-dialog-footer button)) .nc-dialog-body {padding-bottom:calc(16px + env(safe-area-inset-bottom))}
    /* The reason a button stays greyed keeps its own line above the buttons. */
    .nc-dialog-note {flex-basis:100%;text-align:start}
    .nc-dialog-actions {flex:1}
    .nc-dialog-actions .nc-button[data-kind=primary] {flex:1}
    /* The removal of a device stands beside the count of the queue: the answers keep a line of their own. */
    .nc-dialog-nav:not([hidden]) ~ .nc-dialog-actions:has(> [data-kind=danger]) {display:contents}
    .nc-dialog-nav:not([hidden]) ~ .nc-dialog-actions > [data-kind=danger] {margin-inline-start:auto}
    .nc-dialog-position {min-width:44px}
    .nc-choice-detail {padding-inline-start:16px}
    .nc-evidence-sides {grid-template-columns:minmax(0,1fr)}
    .nc-evidence-sides > div + div {border-inline-start:0;border-top:1px solid var(--divider-color)}
  }
  @media (prefers-reduced-motion:reduce) {.nc-switch::after {transition:none}}
`;
