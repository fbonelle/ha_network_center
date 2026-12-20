// What the staged settings forms of Configuration share (the supervision delays and the
// thresholds): the row of one setting, the note under a value that differs from its default
// with the way to restore it, and the bar that counts the edits, with Discard and Save.

/** One setting of a staged form, as its form reads and writes it. */
interface StagedSetting {
  // The field the value is typed or chosen in.
  input: HTMLInputElement | HTMLSelectElement;
  state: HTMLElement;
  /** The value typed, in the unit it is stored in; NaN while the field holds no number. */
  value: number;
  /** The value in force, and the default it falls back to once known. */
  published: number | undefined;
  fallback: number | undefined;
  /** The default as the note names it, and what restoring it writes in the field. */
  describe(fallback: number): string;
  restore(fallback: number): void;
}

/** The row of one setting: its label on the left, its field and the note under it on the right. */
function stagedRow(labelId: string, edited: () => void) {
  const row = document.createElement("div");
  row.className = "nc-setting-row";
  const text = document.createElement("div");
  text.className = "nc-setting-text";
  const label = document.createElement("span");
  label.id = labelId;
  text.append(label);
  const control = document.createElement("div");
  control.className = "nc-setting-control";
  const value = document.createElement("div");
  value.className = "nc-setting-value";
  const input = document.createElement("input");
  input.type = "number";
  input.required = true;
  input.setAttribute("aria-labelledby", label.id);
  input.addEventListener("input", edited);
  value.append(input);
  const state = document.createElement("small");
  state.className = "nc-setting-state";
  control.append(value, state);
  row.append(text, control);
  return {row, text, label, value, input, state};
}

/** The bar of a staged form and the line that tells a result or a refusal. */
class StagedBar {
  readonly element = document.createElement("div");
  readonly status = document.createElement("p");
  readonly save = document.createElement("button");
  private text = document.createElement("span");
  private discard = document.createElement("button");

  constructor(onDiscard: () => void, onSave: () => void) {
    this.discard.type = this.save.type = "button";
    this.discard.className = this.save.className = "nc-button";
    this.discard.dataset.kind = "quiet";
    this.save.dataset.kind = "primary";
    this.discard.onclick = () => { this.status.textContent = ""; onDiscard(); };
    this.save.onclick = onSave;
    this.element.className = "nc-save-bar";
    this.element.hidden = true;
    this.element.append(this.text, this.discard, this.save);
    this.status.className = "display-hint";
    this.status.setAttribute("role", "status");
  }

  label(messages: TopologyMessages) {
    this.discard.textContent = messages.record.discard;
    this.save.textContent = messages.record.save;
  }

  /**
   * Writes "Changed · 2 min by default · restore" under each value that differs from its
   * default, shows the bar with the count of edits, and returns that count.
   */
  refresh(settings: Iterable<StagedSetting>, m: TopologyMessages, language: string | undefined, edited: () => void) {
    let changes = 0;
    for (const setting of settings) {
      const {value, fallback, state, input} = setting;
      if (setting.published !== undefined && value !== setting.published) changes++;
      state.replaceChildren();
      input.parentElement!.toggleAttribute("data-modified", fallback !== undefined && value !== fallback);
      if (fallback === undefined || value === fallback || Number.isNaN(value)) continue;
      const restore = document.createElement("button");
      restore.type = "button";
      restore.className = "nc-link";
      restore.textContent = m.settings.restore;
      restore.onclick = () => {
        setting.restore(fallback);
        edited();
      };
      state.append(m.settings.modified.replace("{default}", setting.describe(fallback)) + " ", restore);
    }
    showSaveBar(this.element, changes > 0);
    this.text.textContent = (new Intl.PluralRules(language).select(changes) === "one" ? m.settings.unsaved_one : m.settings.unsaved_other)
      .replace("{count}", changes.toLocaleString(language));
    return changes;
  }
}
