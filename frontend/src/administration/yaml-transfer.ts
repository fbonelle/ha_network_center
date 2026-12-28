// Administration › YAML import and export: download the configuration or the last automatic
// backup, then preview and apply a pasted document. The panel owns the connection and the
// shared busy state; this section owns its form, its preview and its status line.
/** The largest document the integration reads: a tree of a thousand equipment, whatever each declares. */
const maximumDocumentBytes = 2 * 1024 * 1024;

interface YamlTransferHost {
  hass(): TopologyHass | undefined;
  // The connection the panel follows; an answer from another connection is ignored.
  connection(): unknown;
  busy(): boolean;
  setBusy(busy: boolean): void;
  render(): void;
  format(message: string, values: Record<string, string | number>): string;
}

class YamlTransfer {
  readonly element = document.createElement("details");
  private title = document.createElement("summary");
  private importTitle = document.createElement("h4");
  private yaml = document.createElement("textarea");
  private mode = document.createElement("select");
  private exportButton = document.createElement("button");
  private backupButton = document.createElement("button");
  private previewButton = document.createElement("button");
  private applyButton = document.createElement("button");
  private status = document.createElement("p");
  private changes = document.createElement("ul");
  private confirm?: DialogShell;
  private preview?: ImportPreview;
  private messages?: TopologyMessages;

  constructor(private host: YamlTransferHost) {
    this.mode.add(new Option("", "merge"));
    this.mode.add(new Option("", "replace"));
    this.yaml.maxLength = maximumDocumentBytes;
    this.status.setAttribute("role", "status");
    for (const button of [this.exportButton, this.backupButton, this.previewButton, this.applyButton]) {
      button.type = "button";
      button.className = "nc-button";
      button.dataset.kind = "secondary";
    }
    this.backupButton.dataset.kind = "quiet";
    this.yaml.addEventListener("input", () => this.resetPreview());
    this.mode.addEventListener("change", () => this.resetPreview());
    this.exportButton.addEventListener("click", () => void this.download());
    this.backupButton.addEventListener("click", () => void this.download(true));
    this.previewButton.addEventListener("click", () => void this.sendImport(false));
    this.applyButton.addEventListener("click", () => this.apply());
    this.changes.className = "yaml-changes";
    // What leaves, then what comes in, each with its commands on a line.
    const commands = (...buttons: HTMLElement[]) => {
      const row = document.createElement("div");
      row.className = "nc-todo-actions";
      row.append(...buttons);
      return row;
    };
    this.importTitle.className = "yaml-import";
    this.element.append(this.title, commands(this.exportButton, this.backupButton), this.importTitle, this.yaml,
      commands(this.mode, this.previewButton, this.applyButton), this.status, this.changes);
  }

  /** A file chosen in Import and backup: its text replaces the pasted one and is previewed. */
  loadText(text: string) {
    this.yaml.value = text;
    this.resetPreview();
    void this.sendImport(false);
  }

  // A new connection starts without a pending preview.
  reset() {
    this.preview = undefined;
  }

  update(messages: TopologyMessages, snapshot: Snapshot | undefined, language: string, timeZone: string | undefined) {
    this.messages = messages;
    this.element.hidden = !snapshot;
    // Closed, the section says when the configuration was last saved outside Home Assistant.
    const exported = snapshot?.last_export;
    summarize(this.title, messages.yaml_import_and_export, exported
      ? fillText(messages.admin_summary.last_export, {date: new Intl.DateTimeFormat(language,
        {dateStyle: "medium", timeZone}).format(new Date(exported * 1000))})
      : messages.admin_summary.never_exported, false);
    this.importTitle.textContent = messages.panel_tasks.import_data;
    const paste = messages.paste_yaml;
    this.yaml.placeholder = paste;
    this.yaml.setAttribute("aria-label", paste);
    this.mode.setAttribute("aria-label", messages.import_mode);
    this.mode.options[0].textContent = messages.merge;
    this.mode.options[1].textContent = messages.replace;
    this.exportButton.textContent = messages.panel_tasks.export_tree;
    this.backupButton.textContent = messages.panel_tasks.backup;
    this.previewButton.textContent = messages.preview;
    this.applyButton.textContent = messages.apply_import;
    const busy = this.host.busy();
    this.yaml.disabled = this.mode.disabled = this.exportButton.disabled = this.backupButton.disabled = busy;
    this.previewButton.disabled = busy || !this.yaml.value.trim();
    this.applyButton.disabled = busy || !this.preview;
  }

  private resetPreview() {
    this.preview = undefined;
    this.status.textContent = "";
    this.changes.replaceChildren();
    this.host.render();
  }

  /** The records a previewed document changes, each with the fields it touches. */
  private listChanges(preview: ImportPreview, messages: TopologyMessages) {
    const hass = this.host.hass();
    const fields = mergePresentation(hass?.language, messages).fields;
    const words = {added: messages.yaml.added, updated: messages.yaml.updated, removed: messages.yaml.removed};
    const rows = preview.diff.changes ?? [];
    this.changes.replaceChildren(...rows.map(change => {
      const item = document.createElement("li");
      item.dataset.kind = change.kind;
      const kind = document.createElement("span");
      kind.textContent = words[change.kind];
      const name = document.createElement("strong");
      name.textContent = change.name;
      item.append(kind, name);
      if (change.fields?.length) {
        const detail = document.createElement("small");
        detail.textContent = change.fields.map(field => fields[field] ?? field).join(", ");
        item.append(detail);
      }
      return item;
    }));
    const total = preview.diff.added + preview.diff.updated + preview.diff.removed;
    if (total > rows.length) {
      const more = document.createElement("li");
      more.textContent = this.host.format(messages.yaml.more, {count: total - rows.length});
      this.changes.append(more);
    }
  }

  /** Replacing a topology that loses records asks first; anything else applies at once. */
  private apply() {
    const messages = this.messages;
    const preview = this.preview;
    if (!messages || !preview) return;
    const removed = preview.diff.removed;
    if (this.mode.value !== "replace" || !removed) { void this.sendImport(true); return; }
    const y = messages.yaml;
    const shell = this.confirm ??= new DialogShell("yaml-confirm", messages.record.close);
    const language = this.host.hass()?.language;
    shell.setHeader({icon: "mdi:file-replace-outline", tone: "critical", title: y.confirm_title,
      subtitle: fillText(pluralText(pluralForms(y, "confirm"), language, removed),
        {count: removed.toLocaleString(language)})});
    const list = document.createElement("ul");
    list.className = "yaml-changes";
    for (const change of preview.diff.changes ?? []) {
      if (change.kind !== "removed") continue;
      const item = document.createElement("li");
      item.textContent = change.name;
      list.append(item);
    }
    const note = document.createElement("p");
    note.className = "nc-field-help";
    note.textContent = y.confirm_backup;
    shell.body.replaceChildren(list, note);
    shell.setActions([
      {label: y.export_first, kind: "quiet", onClick: () => void this.download()},
      {label: messages.placement.close, kind: "secondary", onClick: () => shell.requestClose()},
      {label: y.confirm_action, kind: "destructive", onClick: () => { shell.dialog.close(); void this.sendImport(true); }},
    ]);
    shell.show(this.element.getRootNode() as Node);
  }

  private async download(backup = false) {
    const hass = this.host.hass();
    if (!hass || this.host.busy()) return;
    this.host.setBusy(true);
    this.host.render();
    try {
      const result = await hass.callWS<{ yaml: string }>({ type: "ha_network_center/export_topology", backup });
      if (hass.connection !== this.host.connection()) return;
      downloadFile(result.yaml, "application/yaml", backup ? "network-center-backup.yaml" : "network-center.yaml");
      console.debug("[ha_network_center] Started YAML download", backup ? "backup" : "active configuration");
    } catch (error) {
      const missing = (error as { code?: string } | null)?.code === "not_found";
      if (missing) console.debug("[ha_network_center] Backup is unavailable");
      else console.warn("[ha_network_center] YAML export failed: code=%s", requestErrorCode(error));
      this.status.textContent = (missing ? this.messages?.no_import_backup : this.messages?.export_failed) ?? "";
    } finally {
      this.host.setBusy(false);
      this.host.render();
    }
  }

  private async sendImport(apply: boolean) {
    const hass = this.host.hass();
    const messages = this.messages;
    if (!hass || !messages || this.host.busy() || (apply && !this.preview)) return;
    const message = {
      type: "ha_network_center/import_topology", yaml: this.yaml.value, mode: this.mode.value,
      ...(apply ? { confirmation: this.preview?.confirmation } : {}),
    };
    this.host.setBusy(true);
    this.resetPreview();
    try {
      const result = await hass.callWS<ImportPreview>(message);
      if (hass.connection !== this.host.connection()) return;
      const { added, removed, updated, observer_changed } = result.diff;
      const status = [];
      if (apply) status.push(messages.import_applied);
      status.push(this.host.format(messages.import_summary, { added, updated, removed }));
      for (const [key, fields] of Object.entries(result.cleared_fields ?? {})) {
        status.push(messages.fields_cleared + " · " + key + " · " + fields.join(", "));
      }
      if (observer_changed) status.push(messages.observer_changes);
      this.status.textContent = status.join(" ");
      console.debug("[ha_network_center] YAML import", apply ? "applied" : "previewed",
        message.mode, { added, removed, updated, observerChanged: observer_changed });
      if (!apply) {
        this.preview = result;
        this.listChanges(result, messages);
      } else this.changes.replaceChildren();
    } catch (error) {
      const conflict = (error as { code?: string } | null)?.code === "revision_conflict";
      if (conflict) console.debug("[ha_network_center] YAML import preview expired");
      else console.warn("[ha_network_center] YAML import request failed: step=%s, code=%s", apply ? "apply" : "preview", requestErrorCode(error));
      // A refusal arrives as a reason, optionally followed by its place in the document
      // ("invalid_value:nodes.nas.uplink.speed_mbps"): both are shown in the reader's language.
      const [reason, location] = ((error as {code?:string; message?:string} | null)?.code === "invalid_topology"
        ? (error as {message?:string}).message ?? "" : "").split(/:(.*)/s);
      const reasons: Record<string, string> = messages.import_reasons;
      this.status.textContent = conflict
        ? messages.import_revision_conflict
        : [messages.import_failed, reasons[reason] ?? "", location ? this.host.format(reasons.at, {location}) : ""]
          .filter(Boolean).join(" ");
    } finally {
      this.host.setBusy(false);
      this.host.render();
    }
  }
}
